# H1 preprocessing improvement study

The published v1 baseline stays on `codex/h1-baseline`, commit `167ed51`. This branch adds candidate adapters and a bounded study for the same XGBoost-demand / LSTM-solar / LSTM-wind routing. There is no FCNN or split-matrix search.

## Reference inspection

The current reference `main` is still `a0c8d526a2d39280b5604bd8fa3bc23198367f1e`. All three inspected indirect-LSTM notebooks were verified byte-for-byte against the public Git tree. See `reference_audit.json` for paths and hashes.

The wind notebook fits one-hot calendar encoding on training rows and leaves those indicators unscaled. It scales only wind generation/capacity on raw training rows before creating windows. H1 v1 instead scales every historical channel, including indicators, over training windows. Its target scaler also uses eligible supervised targets rather than all raw training rows.

Our reference-style adapter preserves common H1 168-hour supervised eligibility and last-observed-capacity clipping. It reproduces the reference input scaling/order and training-only category behavior, but is explicitly not an unchanged full-workflow reproduction. Solar v1 remains frozen because its current errors are already lower than the released reference.

## Declared experiment

`study_design.json` fixes the candidates and acceptance rules before full fitting:

- Five new demand XGBoost configurations separate level/residual targets, causal added history/calendar features and a small depth variation. A sixth configuration is the matched baseline.
- Demand candidates use the original development validation period and a matched 2023 validation fold. Both MAE and RMSE must satisfy the declared guards.
- Wind first tests numeric-only scaling with the reference-like feature order. A primary validation improvement triggers a second seed and a matched 2023-fold comparison. A failed guard retains the baseline wind model.
- Solar checkpoint and scaler remain byte-for-byte identical to v1.
- The code receives no test rows during candidate fitting/selection. It freezes selected configurations and checkpoint hashes before scoring the assembled candidate once on the already-inspected historical test period.

This is a validation-driven development study on previously inspected history. Test scores are descriptive, not independent future confirmation. No improvement over the original reference is guaranteed.

## Run

From `forecasting_h1/`, with its Python environment:

```powershell
python tuning/run_preprocessing_study.py --smoke
python tuning/run_preprocessing_study.py
```

Do not launch another full process while `tuning/runs/preprocessing_v1/running.lock` exists and its process is active. Completed matching runs can be reused. Incomplete runs or source changes stop execution for investigation instead of silently replacing evidence.

## Results

The full runner is currently active. It automatically saves validation comparisons, freezes a separate candidate, performs the final historical replay and writes:

- `runs/preprocessing_v1/demand_validation_comparison.csv`
- `runs/preprocessing_v1/wind_selection.json`
- `runs/preprocessing_v1/frozen_selection.json`
- `runs/preprocessing_v1/assembled_candidate/`
- `runs/preprocessing_v1/candidate_test_metrics.csv`
- `runs/preprocessing_v1/comparison_vs_v1_and_reference.csv`
- `runs/preprocessing_v1/comparison_report.md`
- `runs/preprocessing_v1/summary.json`

Only treat the study as complete when `summary.json` reports `status: completed` and the comparison report exists. No baseline files are overwritten and no merge to `main` occurs automatically.
