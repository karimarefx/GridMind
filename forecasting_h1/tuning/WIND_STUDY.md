# Wind-only study after the recoverable H1 v2 checkpoint

Protected checkpoint: Git tag `h1-v2-demand-checkpoint`, commit `02dda54`. Its model bundle is `gridmind_h1/models/h1-v2-demand/`. That version has demand MAE 391.11 MW, solar 246.60 MW, wind 568.84 MW and net load 698.71 MW on the existing full historical test. Both it and the original v1 remain recoverable.

This study runs on `codex/h1-wind-tuning`. It changes only the wind predictor. Demand checkpoint, solar checkpoint and solar scaler must retain identical hashes.

## Candidates and acceptance

`wind_study_design.json` declares three candidates before fitting: capacity-factor level, capacity-factor change with recent ramps, and a smaller LSTM for the change target. Continuous variables are scaled only on valid training rows. Calendar vocabulary comes only from training. Capacity reconstruction always uses the latest observed capacity, never target-hour measured capacity.

All three candidates first train with seed 42 on the original 90/5/5 development and validation periods. At most two candidates passing both MAE/RMSE guards advance to a matched 2023 validation fold. Eligible configurations then require seed-7 confirmation. The fixed seed-42 fit supplies a final candidate. Failed checks retain v2 wind.

The final configuration and all asset hashes are frozen before a single descriptive historical test report. The original test dates have already been inspected and are not independent future confirmation. Reference improvement is a target, not a promised result. There is no automatic merge to `main`.

## Commands

From `forecasting_h1/`, using the package environment:

```powershell
python tuning/run_wind_study.py --smoke
python tuning/run_wind_study.py
```

An optional `--baseline-2023-predictions PATH` can reuse the earlier matched baseline wind validation predictions. The runner verifies their exact timestamps, actual values, training count, seed, mode and recorded errors, and records their file hash. Without that option, it trains the baseline 2023 fold itself.

Do not launch duplicate runs while `tuning/runs/wind_targets_v1/running.lock` belongs to an active process. Source hashes and declared configurations protect cache reuse. A partial/incompatible run stops for investigation rather than overwriting evidence.

## Outputs

The runner writes `primary_validation_comparison.csv`, `two_fold_validation_comparison.csv` when applicable, `validation_selection.json`, `frozen_selection.json`, a separate `assembled_candidate/`, `candidate_test_metrics.csv`, `comparison_vs_v2_and_reference.csv`, `comparison_report.md` and `summary.json` under `tuning/runs/wind_targets_v1/`.

Only call the study complete after `summary.json` reports completed and the comparison report exists. A smoke result is only an implementation check and is not a model-performance result.
