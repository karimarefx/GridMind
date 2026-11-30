# Step 2, after publishing H1 v1

Status: first bounded preprocessing study running on `codex/h1-tuning`. H1 v1 is published separately on `codex/h1-baseline`. Preserve its checkpoints and recorded results. Do not mix experimental weights into the release bundle. See `tuning/study_design.json` and `tuning/README.md` for the declared candidates, validation guards and automatic report workflow.

## Target

Improve demand and wind errors relative to the baseline, while preserving solar quality and checking derived net load. The authors' released indirect LSTM is an external benchmark, not a set of scores to tune the historical test against.

| Target | H1 MAE MW | Reference MAE MW | H1 RMSE MW | Reference RMSE MW |
|---|---:|---:|---:|---:|
| Demand | 501.12 | 459.41 | 659.76 | 603.58 |
| Solar | 246.60 | 254.99 | 521.69 | 530.40 |
| Wind | 568.84 | 537.86 | 766.67 | 741.15 |
| Net load | 756.66 | 695.46 | 1,002.64 | 938.10 |

## Development procedure

1. Audit prediction bias, peak/ramp errors and scaling on development/validation windows. Keep the selected historical test separate from tuning.
2. Declare expanding chronological validation folds within the development period, with shared dates for candidate comparisons. Use the same feature availability and forecast horizon in every candidate.
3. Test one change at a time. For demand XGBoost, consider issue-time-safe daily/weekly lags, recent ramps and residual forecasting against the latest observed load. For wind LSTM, consider capacity-factor targets and scaling continuous channels without rescaling binary calendar indicators. These are hypotheses, not assumed improvements.
4. Apply a bounded validation-based hyperparameter budget. Repeat finalists with several seeds to measure training sensitivity. Do not search all 243 family/split combinations again as the default workflow.
5. Rank by demand and wind MAE/RMSE with explicit solar and net-load regression checks. Report MAE, RMSE, R2, MAPE/RMSPE with defined masks, bias and seasonal/peak/ramp diagnostics. Persistence remains supporting baseline evidence.
6. Freeze the proposed improved bundle, evaluate the known historical test descriptively, and use later uninspected data for independent confirmation when available. Matching or beating a released reference on already-viewed dates alone does not establish future reliability.
7. Version successful candidates separately (`h1-v2-candidate`), verify native save/reload and repeated inference, and run downstream GridMind integration checks before replacing v1.

Improvement over the authors' demand/wind models is a research objective. It cannot be guaranteed before the experiments are completed.
