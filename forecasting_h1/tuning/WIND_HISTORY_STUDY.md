# Third wind study: longer history and variability

Protected version: `h1-v3-wind-checkpoint` (`32f05c2`). Its full model bundle stays at `gridmind_h1/models/h1-v3-wind`. Wind historical test MAE/RMSE are 550.58/765.36 MW. The preceding loss/architecture study failed the 2023 validation check and retained v3; its negative results are archived in `results/wind-loss-study/`.

Three predefined feature ablations keep the v3 small LSTM architecture and training settings fixed:

1. Longer capacity-factor history: lags 24/48/72/120/144 hours plus 6/12/48-hour changes.
2. Variability: rolling mean/std/range over 6/48/144 hours, ramp std over 6/24 hours, and short-versus-long trend.
3. Both sets together.

The existing 24-hour sequence uses only past observations. The deepest feature reaches exactly 168 observed hours before the target, preserving the v3 input contract and identical eligible targets. Scalers and calendar vocabulary are fit on training only. Demand and solar assets remain unchanged.

Run from `forecasting_h1/`:

```powershell
python tuning/run_wind_history_study.py --smoke
python tuning/run_wind_history_study.py
```

All three primary candidates use seed42. At most two passing candidates advance to the matched 2023 validation fold. Each fold requires at least 0.5% lower MAE and no higher RMSE versus v3. Rank passing candidates by mean fold MAE, then pooled RMSE; require seed7 primary confirmation. Selection and model hashes are frozen before the historical test report. Maximum seven new candidate fits. If all fail, retain v3 wind.

Every experimental model stays separate. Do not overwrite v3, switch the default, merge main, or describe improvement as guaranteed. Report all wind and net-load metric tradeoffs. Historical test comparisons remain retrospective because those dates have already been inspected.

Outputs and log: `tuning/runs/wind_history_v1/`. A completed `summary.json` marks study completion. Do not launch duplicate processes while its lock belongs to an active run.
