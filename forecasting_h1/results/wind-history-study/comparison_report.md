# H1 wind-only longer-history and variability study

Recoverable input checkpoint: h1-v3-wind-checkpoint, commit 32f05c2. Demand, solar and their preprocessing stayed frozen.

Validation-selected wind choice: baseline.

Three candidates tested longer CF lags, rolling variability and their combination, holding the v3 LSTM architecture, optimizer and target fixed. Acceptance required the declared primary validation, 2023-fold and second-seed guards. No test score selected the configuration.

| Output | V3 MAE | Candidate MAE | Reference MAE | V3 RMSE | Candidate RMSE | Reference RMSE |
|---|---:|---:|---:|---:|---:|---:|
| demand | 391.11 | 391.11 | 459.41 | 538.84 | 538.84 | 603.58 |
| solar | 246.60 | 246.60 | 254.99 | 521.69 | 521.69 | 530.40 |
| wind | 550.58 | 550.58 | 537.86 | 765.36 | 765.36 | 741.15 |
| net_load | 687.30 | 687.30 | 695.46 | 949.34 | 949.34 | 938.10 |

Net-load MAPE 2.434600%, RMSPE 3.654501%, R2 0.986778.

These are retrospective results on the already-inspected full 1,754-hour historical test. The reference scores were recalculated from authors' released predictions on matching timestamps. Do not reselect after seeing this report. New later data is required for independent confirmation.

The candidate is a separate artifact. V3 checkpoints and main remain unchanged. No production-readiness or universal-superiority claim follows from this study.
