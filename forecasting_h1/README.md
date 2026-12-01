# GridMind H1 baseline

## Recoverable demand-improved checkpoint

`gridmind_h1/models/h1-v2-demand/` preserves the first improved H1 version separately from v1. It uses augmented residual XGBoost demand and the unchanged v1 solar/wind predictors. All four full-test results are saved in `results/v2-demand/`.

| Output | V2 MAE MW | V2 RMSE MW |
|---|---:|---:|
| Demand | 391.11 | 538.84 |
| Solar | 246.60 | 521.69 |
| Wind | 568.84 | 766.67 |
| Net load | 698.71 | 947.11 |

Net-load MAPE is 2.505858%, RMSPE 3.697962%, R2 0.986840. These remain retrospective historical test scores. Demand and solar beat the released reference, but wind and net load do not yet. Wind-only development must keep this checkpoint untouched.

Select v2 explicitly; the default remains v1 for backwards compatibility:

```powershell
python -m gridmind_h1 predict --bundle gridmind_h1/models/h1-v2-demand --history example_history.csv
python -m gridmind_h1 evaluate --bundle gridmind_h1/models/h1-v2-demand --data ../data/raw/ercot_2021_2024_hourly.csv --output outputs/v2_replay
```

V2 requires at least **168** observed hours because it uses weekly demand features. V1 requires 72. Both are rolling one-hour forecasts. The latest checkpoint's model/scaler bytes and selected feature/target modes are stored in its manifest.

## Original frozen v1

This folder is the standalone selected forecasting module. It contains **only H1**:

- Demand: one XGBoost predictor.
- Solar: one LSTM predictor.
- Wind: one LSTM predictor.
- Net load: demand prediction minus solar prediction minus wind prediction.

The included native checkpoints are the original evaluated **90/5/5, seed-42** predictors. Packaging does not retrain or alter them. Their checksums are verified before inference. The runtime has no dependency on the 243-combination study or FCNN code. The full experiment archive remains outside this release.

## Recorded test results

| Output | MAE MW | RMSE MW | R2 |
|---|---:|---:|---:|
| Demand | 501.12 | 659.76 | 0.985030 |
| Solar | 246.60 | 521.69 | 0.993484 |
| Wind | 568.84 | 766.67 | 0.988158 |
| Derived net load | 756.66 | 1,002.64 | 0.985252 |

Net-load MAPE: **2.703584%**. RMSPE: **3.863868%**. These are prediction-versus-actual metrics on all **1,754** test hours, not persistence-relative scores.

Source: unchanged ERCOT 2021-2024 hourly release, 35,065 raw rows. Chronological cutpoints are assigned before the 168-hour common history warmup: **31,390 train / 1,753 validation / 1,754 test**. Test targets run from `2024-10-20 05:00 UTC` to `2025-01-01 06:00 UTC`. This is rolling **one-hour-ahead** evaluation, using each prior hour's observed measurements as they become available. It does not generate the next 24 hours from one fixed issue time.

These dates were inspected while selecting the configuration. Treat the recorded metrics as retrospective evidence, not a pristine independent confirmation or a production performance guarantee. H1 has the strongest observed aggregate MW errors among our tested configurations, but does not lead every metric. A later frozen evaluation and downstream integration checks remain necessary.

## Install locally

Use Python **3.12**. From this folder in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

These are the versions used by the baseline. Select `.venv` as the VS Code notebook interpreter. For the results notebook/tests, also install `requirements-dev.txt`.

## Run the included example

```powershell
.\.venv\Scripts\python.exe -m gridmind_h1 predict --history example_history.csv
```

This uses the packaged three-model bundle and prints a JSON forecast. The example history ends immediately before the first baseline test target.

For repeated inference in another GridMind module, load the models once:

```python
from gridmind_h1 import H1Forecaster, read_history

forecaster = H1Forecaster()
result = forecaster.forecast_next(read_history("example_history.csv"))
print(result["demand_mw"], result["solar_mw"], result["wind_mw"])
```

Outputs include issue/target timestamps, one-hour horizon, ERCOT region, model version, routing and four predicted MW values. No network-specific/bus-level mapping is implied.

## Reproduce test evaluation without training

From this folder inside the GridMind repository:

```powershell
.\.venv\Scripts\python.exe -m gridmind_h1 evaluate --data ..\data\raw\ercot_2021_2024_hourly.csv --output outputs\test_replay
```

Use a new output folder on each run. Evaluation verifies the unchanged raw source checksum and the checkpoints, writes predictions/metrics, and never updates weights or scalers. `results/baseline/` preserves the original batch predictions and the verified replay metrics. `notebooks/01_h1_forecasting.ipynb` is an H1-only walkthrough, with no automatic training.

Run the package checks with `.\.venv\Scripts\python.exe -m pytest tests -q`. They verify the full held-out replay, causal features, invalid-history rejection, repeated loaded-model inference and equivalent timezone handling.

For component percentage metrics, demand uses actual >1 MW, solar/wind actual >50 MW. Thresholds and counts are explicit. MAE/RMSE/R2 use every test hour. Net-load percentage metrics use every positive-actual test hour; all 1,754 baseline net-load actuals are positive.

## Train only H1 from scratch

Training is optional and can take substantial CPU time. It is unnecessary to run the saved baseline. To reproduce the fixed architecture and preprocessing:

```powershell
.\.venv\Scripts\python.exe -m gridmind_h1 train --data ..\data\raw\ercot_2021_2024_hourly.csv --output retrained_models\h1_run_01
```

The command trains one demand XGBoost and two LSTMs, fits preprocessing only on training windows, and uses validation for early stopping. It scores validation only. It never overwrites the included checkpoints. Pass the new folder with `--bundle` to evaluate or forecast with the retrained bundle. Numerical results may differ across devices/dependency builds even with a fixed seed. Retraining on the same split does not make the old test dates unseen again.

## Input contract and limits

History requires at least **72 consecutive observed hourly rows**, sorted and unique, with timezone-aware timestamps. CSV `time` accepts UTC ISO timestamps; timestamps without offsets are interpreted as UTC. Columns: `total_load`, `solar_generation`, `wind_generation`, `solar_installed`, `wind_installed`, `net_load`, `clear_sky_proxy`.

All power/capacity columns are MW. `net_load` must equal total load minus solar minus wind. `clear_sky_proxy` must follow the documented America/Chicago local-hour clock formula in `features.py`; it is a clock proxy, not measured irradiance. Invalid values, gaps and inconsistent arithmetic are rejected. This frozen source-domain baseline expects nonnegative observations and net load. Renewable predictions use the last observed capacity, with the evaluated 1.05 allowance.

The fixed calendar vocabulary covers 2021-2024. Later-year indicators fall outside that vocabulary. Validate future-period behavior and real capacity publication timing before operational use. There are no weather forecasts, uncertainty intervals or missing-history interpolation in this baseline.

## Why solar differs from the reference

Both use LSTM architecture, but our solar run uses a shared capacity-factor residual target, uniform sample weights, our calendar/clock features and training-only scaling. The authors' released solar notebook uses enhanced sample weights and different preprocessing. Our predictors learned new weights from scratch; they are not the authors' checkpoints. On matching observations our solar MAE is 246.60 MW versus 254.99 MW in the released reference. Controlled ablations have not established which change caused that improvement.

## Reference and step 2

Architectural reference: Bolusteve, Fang and Li, *Net Load Forecasting with Renewable Capacity Features: A Comparison of Direct and Indirect Neural Network Methods*. Public repository: https://github.com/rpglab/ML_ERCOT-NetLoad_Forecasting, commit `a0c8d526a2d39280b5604bd8fa3bc23198367f1e`, CC BY 4.0. Our implementation adapts that work and does not claim exact training reproduction. `results/baseline/reference_comparison.csv` separates our results from metrics recalculated from the authors' released predictions.

Current reference MAEs: demand 459.41 MW, solar 254.99 MW, wind 537.86 MW, net load 695.46 MW. The reference still outperforms our demand, wind and net-load forecasts. Solar is the exception.

Freeze and publish this baseline before step 2. Improvements should use chronological development/validation data, investigate preprocessing/calibration first, test a bounded configuration budget and multiple seeds, and protect solar performance. Do not tune to beat the already-viewed test scores or promise to beat the reference before verification. Keep future improved versions in separate bundles with separate reports.

## GitHub scope

For a forecasting-only contribution, add **this folder**, not every untracked experiment file:

```powershell
git add forecasting_h1
git diff --cached --stat
```

Run those two commands from the repository root after bringing your branch up to date with the team's remote. No push is performed by this package. Preserve unrelated team files. A separate clean release ZIP includes this folder and the required raw CSV for standalone replay.


## Improved wind checkpoint: v3

The recoverable bundle `gridmind_h1/models/h1-v3-wind` combines improved demand XGBoost, unchanged solar LSTM, and the validation-selected smaller wind LSTM. It predicts changes in wind capacity factor with causal ramp features. Minimum history: 168 hours. Pass `--bundle gridmind_h1/models/h1-v3-wind` explicitly; the original default stays v1 for reproducibility.

Full 1,754-hour historical test: wind MAE 550.58 MW, RMSE 765.36 MW; net-load MAE 687.30 MW, RMSE 949.34 MW. Wind improves over v2 in both errors, while combined net-load RMSE rises from 947.11 MW. Demand and solar assets are unchanged. Wind has not yet beaten the reference (537.86 / 741.15 MW). These are retrospective historical results. See `results/v3-wind/` for exact metrics, predictions and validation decisions. The earlier v1/v2 bundles remain intact.
