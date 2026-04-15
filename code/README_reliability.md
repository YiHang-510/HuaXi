# Tube Reliability Engineering

This mini-project reads CT tube operation logs and builds a reliability index for each tube serial number.
It is dependency-free (Python standard library only).

## Inputs

- Default input: `data/SIEMCT_000000944.csv`

## Outputs

Generated under `output/reliability`:

- `feature_baseline.json`: P05/P95 robust baselines for core features
- `tube_reliability.csv`: tube-level reliability score and risk level
- `daily_reliability.csv`: daily EWMA reliability trend per tube
- `top_risk_events.csv`: top high-stress events for troubleshooting
- `report.md`: markdown summary report
- `summary.json`: pipeline run metadata

## Run

```bash
python code/reliability.py --input data/SIEMCT_000000944.csv --output-dir output/reliability
```

## Method Overview

- Build robust normalization baselines using P05-P95 ranges.
- Compute event stress from five dimensions:
  - thermal
  - electrical
  - mechanical
  - load
  - anomaly (arcings / xc_drops / fault reasons)
- Aggregate event stress into:
  - tube reliability score (0-100)
  - daily EWMA reliability trend

## Reliability Level

- `excellent`: score >= 85
- `stable`: 70 <= score < 85
- `watch`: 55 <= score < 70
- `high_risk`: score < 55
