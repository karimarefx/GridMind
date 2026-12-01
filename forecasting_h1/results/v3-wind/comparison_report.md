# H1 wind-only target and feature study

Recoverable input checkpoint: h1-v2-demand-checkpoint, commit 02dda54. Demand, solar and their preprocessing stayed frozen.

Validation-selected wind choice: cf_delta_small.

Three candidates tested capacity-factor level/change targets, causal wind ramps, and a smaller recurrent architecture. Acceptance required the declared primary validation, 2023-fold and second-seed guards. No test score selected the configuration.

| Output | V2 MAE | Candidate MAE | Reference MAE | V2 RMSE | Candidate RMSE | Reference RMSE |
|---|---:|---:|---:|---:|---:|---:|
| demand | 391.11 | 391.11 | 459.41 | 538.84 | 538.84 | 603.58 |
| solar | 246.60 | 246.60 | 254.99 | 521.69 | 521.69 | 530.40 |
| wind | 568.84 | 550.58 | 537.86 | 766.67 | 765.36 | 741.15 |
| net_load | 698.71 | 687.30 | 695.46 | 947.11 | 949.34 | 938.10 |

Net-load MAPE 2.434600%, RMSPE 3.654501%, R2 0.986778.

These are retrospective results on the already-inspected full 1,754-hour historical test. The reference scores were recalculated from authors' released predictions on matching timestamps. Do not reselect after seeing this report. New later data is required for independent confirmation.

The candidate is a separate artifact. V2 checkpoints and main remain unchanged. No production-readiness or universal-superiority claim follows from this study.
