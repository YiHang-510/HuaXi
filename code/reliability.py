#!/usr/bin/env python3
"""
X-ray tube reliability engineering pipeline (stdlib-only).

What it does:
1. Learn robust feature baselines (P05/P95) from the CSV data.
2. Compute event-level stress scores from thermal/electrical/mechanical/load/anomaly factors.
3. Aggregate tube-level and daily reliability indices.
4. Export machine-readable artifacts (CSV/JSON) and a markdown summary.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple


# Features used to build robust baselines.
BASELINE_FEATURES = [
    "calc_temp_anode",
    "calc_temp_oil",
    "motor_temp",
    "oil_temp_end",
    "current_max",
    "anode_freq",
    "motor_curr",
    "dose_max",
    "rot_time",
    "current_jitter",
    "voltage_dev",
    "scan_time_over",
    "oil_rise",
]


FAULT_REASONS = {"MAS", "XGRA", "PHS"}


@dataclass
class EventScore:
    dt: datetime
    day: str
    tube_ser_no: str
    stress: float
    thermal: float
    electrical: float
    mechanical: float
    load: float
    anomaly: float
    anomaly_flag: int


@dataclass
class TubeSummary:
    tube_ser_no: str
    event_count: int
    first_time: datetime
    last_time: datetime
    mean_stress: float
    recent_stress: float
    trend_delta: float
    anomaly_rate: float
    reliability_score: float
    reliability_level: str
    main_driver: str


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build tube reliability engineering outputs from CSV logs.")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/SIEMCT_000000944.csv"),
        help="Input CSV path.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("output/reliability"),
        help="Output directory for reports.",
    )
    return parser.parse_args()


def to_float(value: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    raw = value.strip().strip('"')
    if raw == "":
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def parse_dt(value: str) -> datetime:
    # Example: 2023-12-07T16:34:28.000Z
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def quantile(sorted_values: List[float], q: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = (len(sorted_values) - 1) * q
    left = int(pos)
    right = min(left + 1, len(sorted_values) - 1)
    frac = pos - left
    return sorted_values[left] * (1.0 - frac) + sorted_values[right] * frac


def mean(values: Iterable[float]) -> float:
    total = 0.0
    count = 0
    for val in values:
        total += val
        count += 1
    return total / count if count else 0.0


def robust_scale(value: Optional[float], p05: float, p95: float) -> float:
    if value is None:
        return 0.0
    if p95 <= p05:
        return 0.0
    return clamp((value - p05) / (p95 - p05))


def reliability_level(score: float) -> str:
    if score >= 85.0:
        return "excellent"
    if score >= 70.0:
        return "stable"
    if score >= 55.0:
        return "watch"
    return "high_risk"


def row_features(row: Dict[str, str]) -> Dict[str, float]:
    current_max = to_float(row.get("current_max"))
    current_min = to_float(row.get("current_min"))
    current_nom = to_float(row.get("current_nom"))

    voltage_act = to_float(row.get("voltage_act"))
    voltage_nom = to_float(row.get("voltage_nom"))

    scan_time_act = to_float(row.get("scan_time_act"))
    scan_time_nom = to_float(row.get("scan_time_nom"))

    oil_temp_begin = to_float(row.get("oil_temp_begin"))
    oil_temp_end = to_float(row.get("oil_temp_end"))

    arcings_one = to_float(row.get("arcings_one")) or 0.0
    arcings_both = to_float(row.get("arcings_both")) or 0.0

    xc_drops = to_float(row.get("xc_drops"))

    reason = (row.get("reason") or "").strip()
    reason_fault = 1.0 if reason in FAULT_REASONS else 0.0

    features: Dict[str, float] = {
        "calc_temp_anode": to_float(row.get("calc_temp_anode")) or 0.0,
        "calc_temp_oil": to_float(row.get("calc_temp_oil")) or 0.0,
        "motor_temp": to_float(row.get("motor_temp")) or 0.0,
        "oil_temp_end": oil_temp_end or 0.0,
        "current_max": current_max or 0.0,
        "anode_freq": to_float(row.get("anode_freq")) or 0.0,
        "motor_curr": to_float(row.get("motor_curr")) or 0.0,
        "dose_max": to_float(row.get("dose_max")) or 0.0,
        "rot_time": to_float(row.get("rot_time")) or 0.0,
        "current_jitter": safe_div(max(0.0, (current_max or 0.0) - (current_min or 0.0)), current_nom or 0.0),
        "voltage_dev": safe_div(abs((voltage_act or 0.0) - (voltage_nom or 0.0)), voltage_nom or 0.0),
        "scan_time_over": safe_div(max(0.0, (scan_time_act or 0.0) - (scan_time_nom or 0.0)), scan_time_nom or 0.0),
        "oil_rise": max(0.0, (oil_temp_end or 0.0) - (oil_temp_begin or 0.0)),
        "arcings_total": arcings_one + arcings_both,
        "xc_drop_risk": max(0.0, 1.0 - (xc_drops if xc_drops is not None else 1.0)),
        "reason_fault": reason_fault,
    }
    return features


def compute_baselines(input_path: Path) -> Dict[str, Dict[str, float]]:
    values: Dict[str, List[float]] = {name: [] for name in BASELINE_FEATURES}

    with input_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            feats = row_features(row)
            for name in BASELINE_FEATURES:
                values[name].append(feats[name])

    baselines: Dict[str, Dict[str, float]] = {}
    for name, arr in values.items():
        arr.sort()
        baselines[name] = {
            "p05": quantile(arr, 0.05),
            "p50": quantile(arr, 0.50),
            "p95": quantile(arr, 0.95),
            "p99": quantile(arr, 0.99),
        }
    return baselines


def score_event(feats: Dict[str, float], baselines: Dict[str, Dict[str, float]]) -> Tuple[float, float, float, float, float, float, int]:
    n = {}
    for name in BASELINE_FEATURES:
        b = baselines[name]
        n[name] = robust_scale(feats[name], b["p05"], b["p95"])

    thermal = (
        0.45 * n["calc_temp_anode"]
        + 0.25 * n["calc_temp_oil"]
        + 0.15 * n["oil_temp_end"]
        + 0.15 * n["motor_temp"]
    )

    electrical = (
        0.45 * n["current_max"]
        + 0.35 * n["current_jitter"]
        + 0.20 * n["voltage_dev"]
    )

    mechanical = (
        0.40 * n["motor_curr"]
        + 0.35 * n["anode_freq"]
        + 0.25 * n["rot_time"]
    )

    load = 0.70 * n["dose_max"] + 0.20 * n["scan_time_over"] + 0.10 * n["oil_rise"]

    arc_score = clamp(feats["arcings_total"] / 2.0)
    xc_score = 1.0 if feats["xc_drop_risk"] > 0 else 0.0
    reason_score = feats["reason_fault"]

    anomaly = 0.50 * arc_score + 0.35 * xc_score + 0.15 * reason_score
    anomaly_flag = 1 if anomaly > 0 else 0

    base_stress = 0.33 * thermal + 0.24 * electrical + 0.20 * mechanical + 0.18 * load + 0.05 * anomaly

    # Escalate risk on explicit anomaly events.
    if anomaly_flag:
        base_stress = min(1.0, base_stress + 0.25 * anomaly)

    stress = clamp(base_stress)
    return stress, thermal, electrical, mechanical, load, anomaly, anomaly_flag


def main_driver(scores: List[EventScore]) -> str:
    if not scores:
        return "unknown"
    avg_thermal = mean(s.thermal for s in scores)
    avg_electrical = mean(s.electrical for s in scores)
    avg_mechanical = mean(s.mechanical for s in scores)
    avg_load = mean(s.load for s in scores)
    avg_anomaly = mean(s.anomaly for s in scores)

    drivers = {
        "thermal": avg_thermal,
        "electrical": avg_electrical,
        "mechanical": avg_mechanical,
        "load": avg_load,
        "anomaly": avg_anomaly,
    }
    return max(drivers, key=drivers.get)


def summarize_tube(tube_ser_no: str, events: List[EventScore]) -> TubeSummary:
    events.sort(key=lambda x: x.dt)
    stresses = [x.stress for x in events]
    n = len(stresses)

    window = max(200, min(2000, n // 5 if n >= 5 else n))
    recent_stress = mean(stresses[-window:])
    early_stress = mean(stresses[:window])
    mean_stress = mean(stresses)

    trend_delta = max(0.0, recent_stress - early_stress)
    trend_index = clamp(trend_delta / 0.20)

    anomaly_rate = safe_div(sum(x.anomaly_flag for x in events), float(n))
    anomaly_index = clamp(anomaly_rate / 0.01)

    raw_penalty = 0.52 * mean_stress + 0.25 * recent_stress + 0.13 * trend_index + 0.10 * anomaly_index
    reliability = clamp(1.0 - raw_penalty, 0.0, 1.0) * 100.0

    return TubeSummary(
        tube_ser_no=tube_ser_no,
        event_count=n,
        first_time=events[0].dt,
        last_time=events[-1].dt,
        mean_stress=mean_stress,
        recent_stress=recent_stress,
        trend_delta=trend_delta,
        anomaly_rate=anomaly_rate,
        reliability_score=reliability,
        reliability_level=reliability_level(reliability),
        main_driver=main_driver(events),
    )


def write_baselines(path: Path, baselines: Dict[str, Dict[str, float]]) -> None:
    payload = {"features": baselines}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def write_tube_csv(path: Path, summaries: List[TubeSummary]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "tube_ser_no",
                "event_count",
                "first_time_utc",
                "last_time_utc",
                "mean_stress",
                "recent_stress",
                "trend_delta",
                "anomaly_rate",
                "reliability_score",
                "reliability_level",
                "main_driver",
            ]
        )
        for s in summaries:
            writer.writerow(
                [
                    s.tube_ser_no,
                    s.event_count,
                    s.first_time.isoformat(),
                    s.last_time.isoformat(),
                    f"{s.mean_stress:.6f}",
                    f"{s.recent_stress:.6f}",
                    f"{s.trend_delta:.6f}",
                    f"{s.anomaly_rate:.6f}",
                    f"{s.reliability_score:.2f}",
                    s.reliability_level,
                    s.main_driver,
                ]
            )


def write_daily_csv(path: Path, tube_events: Dict[str, List[EventScore]]) -> None:
    # Per-tube daily stats with EWMA reliability trend.
    rows: List[List[str]] = []

    for tube, events in tube_events.items():
        per_day: Dict[str, Dict[str, float]] = defaultdict(lambda: {"count": 0.0, "sum_stress": 0.0, "sum_anomaly": 0.0})
        for e in events:
            bucket = per_day[e.day]
            bucket["count"] += 1.0
            bucket["sum_stress"] += e.stress
            bucket["sum_anomaly"] += e.anomaly_flag

        sorted_days = sorted(per_day.keys())
        ewma_stress: Optional[float] = None

        for day in sorted_days:
            info = per_day[day]
            count = int(info["count"])
            mean_stress = safe_div(info["sum_stress"], info["count"])
            anomaly_rate = safe_div(info["sum_anomaly"], info["count"])

            if ewma_stress is None:
                ewma_stress = mean_stress
            else:
                ewma_stress = 0.25 * mean_stress + 0.75 * ewma_stress

            day_reliability = clamp(1.0 - ewma_stress, 0.0, 1.0) * 100.0
            rows.append(
                [
                    tube,
                    day,
                    str(count),
                    f"{mean_stress:.6f}",
                    f"{anomaly_rate:.6f}",
                    f"{day_reliability:.2f}",
                ]
            )

    rows.sort(key=lambda x: (x[0], x[1]))

    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["tube_ser_no", "day_utc", "event_count", "mean_stress", "anomaly_rate", "reliability_ewma"])
        writer.writerows(rows)


def write_top_risk_events_csv(path: Path, tube_events: Dict[str, List[EventScore]], top_n: int = 300) -> None:
    flattened: List[EventScore] = []
    for events in tube_events.values():
        flattened.extend(events)

    flattened.sort(key=lambda x: x.stress, reverse=True)
    top_events = flattened[:top_n]

    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "datetime_utc",
                "tube_ser_no",
                "stress",
                "thermal",
                "electrical",
                "mechanical",
                "load",
                "anomaly",
                "anomaly_flag",
            ]
        )
        for e in top_events:
            writer.writerow(
                [
                    e.dt.isoformat(),
                    e.tube_ser_no,
                    f"{e.stress:.6f}",
                    f"{e.thermal:.6f}",
                    f"{e.electrical:.6f}",
                    f"{e.mechanical:.6f}",
                    f"{e.load:.6f}",
                    f"{e.anomaly:.6f}",
                    str(e.anomaly_flag),
                ]
            )


def write_summary_md(path: Path, input_path: Path, summaries: List[TubeSummary], total_rows: int, baselines: Dict[str, Dict[str, float]]) -> None:
    best = max(summaries, key=lambda x: x.reliability_score) if summaries else None
    worst = min(summaries, key=lambda x: x.reliability_score) if summaries else None

    lines: List[str] = []
    lines.append("# Tube Reliability Report")
    lines.append("")
    lines.append(f"- input_file: `{input_path}`")
    lines.append(f"- total_events: `{total_rows}`")
    lines.append(f"- tube_count: `{len(summaries)}`")
    lines.append("")
    lines.append("## Tube Scores")
    lines.append("")
    lines.append("| tube_ser_no | events | reliability | level | main_driver | anomaly_rate |")
    lines.append("|---|---:|---:|---|---|---:|")
    for s in sorted(summaries, key=lambda x: x.reliability_score, reverse=True):
        lines.append(
            f"| {s.tube_ser_no} | {s.event_count} | {s.reliability_score:.2f} | {s.reliability_level} | {s.main_driver} | {s.anomaly_rate:.4f} |"
        )

    lines.append("")
    lines.append("## Key Observations")
    lines.append("")
    if best:
        lines.append(f"- Best score tube: `{best.tube_ser_no}` ({best.reliability_score:.2f}, {best.reliability_level})")
    if worst:
        lines.append(f"- Highest risk tube: `{worst.tube_ser_no}` ({worst.reliability_score:.2f}, {worst.reliability_level})")

    lines.append("- Scoring uses thermal/electrical/mechanical/load/anomaly factors with robust P05-P95 normalization.")
    lines.append("- Daily EWMA reliability is exported for trend monitoring and alarm thresholding.")

    lines.append("")
    lines.append("## Feature Baseline (P05/P95)")
    lines.append("")
    lines.append("| feature | p05 | p95 |")
    lines.append("|---|---:|---:|")
    for name in sorted(baselines.keys()):
        b = baselines[name]
        lines.append(f"| {name} | {b['p05']:.6f} | {b['p95']:.6f} |")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_pipeline(input_path: Path, output_dir: Path) -> Dict[str, object]:
    if not input_path.exists():
        raise FileNotFoundError(f"Input CSV not found: {input_path}")

    output_dir.mkdir(parents=True, exist_ok=True)

    baselines = compute_baselines(input_path)

    tube_events: Dict[str, List[EventScore]] = defaultdict(list)
    total_rows = 0

    with input_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total_rows += 1
            feats = row_features(row)

            stress, thermal, electrical, mechanical, load, anomaly, anomaly_flag = score_event(feats, baselines)

            dt = parse_dt(row["datetime"])
            tube = (row.get("tube_ser_no") or "unknown").strip() or "unknown"

            tube_events[tube].append(
                EventScore(
                    dt=dt,
                    day=dt.date().isoformat(),
                    tube_ser_no=tube,
                    stress=stress,
                    thermal=thermal,
                    electrical=electrical,
                    mechanical=mechanical,
                    load=load,
                    anomaly=anomaly,
                    anomaly_flag=anomaly_flag,
                )
            )

    for events in tube_events.values():
        events.sort(key=lambda x: x.dt)

    summaries = [summarize_tube(tube, events) for tube, events in tube_events.items()]
    summaries.sort(key=lambda x: x.reliability_score, reverse=True)

    write_baselines(output_dir / "feature_baseline.json", baselines)
    write_tube_csv(output_dir / "tube_reliability.csv", summaries)
    write_daily_csv(output_dir / "daily_reliability.csv", tube_events)
    write_top_risk_events_csv(output_dir / "top_risk_events.csv", tube_events, top_n=300)
    write_summary_md(output_dir / "report.md", input_path, summaries, total_rows, baselines)

    top_score = summaries[0].reliability_score if summaries else 0.0
    low_score = summaries[-1].reliability_score if summaries else 0.0

    summary_json = {
        "input_file": str(input_path),
        "total_events": total_rows,
        "tube_count": len(summaries),
        "max_reliability": round(top_score, 2),
        "min_reliability": round(low_score, 2),
        "outputs": {
            "feature_baseline": str(output_dir / "feature_baseline.json"),
            "tube_reliability": str(output_dir / "tube_reliability.csv"),
            "daily_reliability": str(output_dir / "daily_reliability.csv"),
            "top_risk_events": str(output_dir / "top_risk_events.csv"),
            "report": str(output_dir / "report.md"),
        },
    }

    (output_dir / "summary.json").write_text(json.dumps(summary_json, indent=2), encoding="utf-8")

    return summary_json


def main() -> None:
    args = parse_args()
    summary = run_pipeline(args.input, args.output_dir)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
