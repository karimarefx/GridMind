# Wind LSTM ensemble: fixed seeds, equal weights

Protected version: `h1-v3-wind-checkpoint`, commit `32f05c2`. Model defaults and all v3 assets remain unchanged.

Use the successful v3 configuration with fixed seeds **42, 7, 19**. Average each member's individually reconstructed and physically clipped MW forecast with weight 1/3. No learned weights, seed selection or subset search. Reuse checksum-verified seed42/seed7 primary fits and seed42 2023-fold predictions; train primary seed19 and, only if the primary guard passes, fold seed7/seed19. At most three new full fits.

The original 90/5/5 validation and matched 2021–22-train/2023-validation fold must both show at least 0.5% lower wind MAE and no higher RMSE than protected v3. A failed primary check stops before fold training. There is no extra seed selection: every declared seed contributes to the ensemble. Test data is excluded from fitting and selection.

From `forecasting_h1/`:

```powershell
python tuning/run_wind_ensemble_study.py --smoke
python tuning/run_wind_ensemble_study.py
```

A fresh run folder is required; do not rerun into partial/completed folders. Outputs: `tuning/runs/wind_ensemble_v1/`. The current launched run's training log is `tuning/wind_ensemble_training.log`. Inputs and source/checkpoint hashes are recorded. Primary/fold member predictions and aggregate scores are retained. A completed `summary.json` is the completion marker.

Only a candidate passing both validation guards gets a separate assembled bundle and historical test report, after the choice and all artifact hashes are frozen. Historical test dates were previously inspected; comparison remains retrospective. Keep all wind/net-load metric tradeoffs explicit. Failure retains v3 without scoring a new candidate on test. No automatic replacement, package-default change or main merge.

The explicit experimental inference API, if a candidate passes, is:

```python
from gridmind_h1.wind_ensemble import H1WindEnsemble
model = H1WindEnsemble('tuning/runs/wind_ensemble_v1/assembled_candidate')
result = model.forecast_next(history)  # same 168 observed hourly rows
```

The single-model loader intentionally rejects ensemble manifests rather than silently running only seed42. The dedicated loader verifies hashes for every member and preserves demand/solar models unchanged. The smoke run verifies saved/reloaded members, average-MW equivalence, single-hour inference, and wrong-loader rejection without test scoring.
