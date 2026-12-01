# Second wind study: training loss and architecture

Protected input: Git tag `h1-v3-wind-checkpoint`, commit `32f05c2`, bundle `gridmind_h1/models/h1-v3-wind`. The model weights and full historical test report are committed. V3 wind MAE is 550.58 MW and RMSE is 765.36 MW. The reference remains better for wind (537.86 / 741.15 MW). Combined net-load MAE improved over v2, but net-load RMSE increased slightly; do not describe v3 as winning every metric.

The three predefined candidates keep v3 causal capacity-factor-change features and test: (1) MSE with the small LSTM; (2) Huber delta 0.5 with lower dropout and learning rate; (3) MSE with a medium LSTM and lower dropout. MSE places more weight on larger errors, but improvement must be measured, not assumed.

Run from `forecasting_h1/` with the package environment:

```powershell
python tuning/run_wind_loss_study.py --smoke
python tuning/run_wind_loss_study.py
```

Candidates receive only training and validation data. At most two primary validation finalists advance to the matched 2023 validation fold, compared against archived v3-configuration fold predictions. Their hashes, actuals, dates and metadata are checked. Both folds require at least 0.5% MAE improvement without worse RMSE than v3. Rank passing candidates by mean fold MAE then pooled RMSE; require seed-7 primary confirmation, using the fixed seed-42 model for final inference. At most seven new candidate fits are allowed. Demand and solar assets must remain byte-identical.

Freeze the selection before the final historical test report. If every candidate fails, preserve v3 wind. The already inspected 2024 test period provides retrospective comparison, not fresh independent evidence. No automatic main merge or promise of paper superiority.

Outputs: `tuning/runs/wind_loss_v1/`, including training log, validation comparisons, frozen selection, assembled candidate, full test predictions and metrics, reference comparison and final summary. Do not start a duplicate process while its lock belongs to an active run.
