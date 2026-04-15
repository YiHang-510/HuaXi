# Tube Reliability Report

- input_file: `data\SIEMCT_000000944.csv`
- total_events: `165520`
- tube_count: `3`

## Tube Scores

| tube_ser_no | events | reliability | level | main_driver | anomaly_rate |
|---|---:|---:|---|---|---:|
| 604142371 | 54356 | 71.00 | stable | thermal | 0.0013 |
| 620412073 | 9573 | 69.86 | watch | thermal | 0.0368 |
| 667432172 | 101591 | 67.23 | watch | thermal | 0.0037 |

## Key Observations

- Best score tube: `604142371` (71.00, stable)
- Highest risk tube: `667432172` (67.23, watch)
- Scoring uses thermal/electrical/mechanical/load/anomaly factors with robust P05-P95 normalization.
- Daily EWMA reliability is exported for trend monitoring and alarm thresholding.

## Feature Baseline (P05/P95)

| feature | p05 | p95 |
|---|---:|---:|
| anode_freq | 120.000000 | 160.000000 |
| calc_temp_anode | 46.000000 | 316.000000 |
| calc_temp_oil | 28.000000 | 55.000000 |
| current_jitter | 0.030000 | 0.820724 |
| current_max | 20.000000 | 740.000000 |
| dose_max | 372.000000 | 22623.000000 |
| motor_curr | 11700.000000 | 19000.000000 |
| motor_temp | 33.000000 | 63.000000 |
| oil_rise | 0.000000 | 3.000000 |
| oil_temp_end | 31.000000 | 60.000000 |
| rot_time | 0.285000 | 1.000000 |
| scan_time_over | 0.000000 | 0.040000 |
| voltage_dev | 0.000000 | 0.002500 |
