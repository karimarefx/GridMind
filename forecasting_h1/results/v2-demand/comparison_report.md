# H1 reference-preprocessing study

The baseline is published separately at commit 167ed51. Solar weights and scaler are unchanged. All candidates remain XGBoost demand plus LSTM solar/wind. No FCNN or new split search was run.

## Selection

Demand: augmented_delta_d6. Wind: baseline. Solar: frozen H1 v1.

Demand selection used matched chronological 2023 and primary validation folds. Wind changes required a primary validation gain, a second seed and a matched 2023-fold confirmation. A failed check retained the baseline target. The candidate bundle and asset hashes were frozen before any candidate test scoring.

## Existing historical test, after selection freeze

| Target | V1 MAE | Candidate MAE | Reference MAE | V1 RMSE | Candidate RMSE | Reference RMSE |
|---|---:|---:|---:|---:|---:|---:|
| demand | 501.12 | 391.11 | 459.41 | 659.76 | 538.84 | 603.58 |
| solar | 246.60 | 246.60 | 254.99 | 521.69 | 521.69 | 530.40 |
| wind | 568.84 | 568.84 | 537.86 | 766.67 | 766.67 | 741.15 |
| net_load | 756.66 | 698.71 | 695.46 | 1002.64 | 947.11 | 938.10 |

Candidate net-load MAPE: 2.505858%, RMSPE: 3.697962%, R2: 0.986840.

All errors above use the same complete 1,754-hour paper90 test period. The authors' reference values come from their released predictions on matching timestamps; their models were not retrained here. These historical dates were already inspected, so final scores remain descriptive, not an independent new test.

This first bounded study does not establish universal superiority or production readiness. Do not change the frozen choices after viewing this table. Later data and downstream integration remain necessary.

## Files

- `demand_validation_comparison.csv`: all declared demand candidates and both validation folds.
- `wind_selection.json`: primary/seed/fold checks and the retained wind choice.
- `frozen_selection.json`: choices and model hashes before test evaluation.
- `assembled_candidate/`: separate loadable candidate checkpoints.
- `candidate_test_metrics.csv`: MAE/RMSE/R2 and percentage metrics with masks/counts.
- `comparison_vs_v1_and_reference.csv`: full target metrics and measured changes.
- `summary.json`: status and verified one-hour example.
