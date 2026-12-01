# Wind XGBoost with a capacity-factor-change target

The preceding LSTM history-feature study failed the matched 2023 validation guard; its results are archived in `results/wind-history-study/`. Protected v3 remains intact, with wind test MAE/RMSE 550.58/765.36 MW. This study tests a different model family rather than expanding LSTM tuning again.

Four predefined configurations use a compact causal feature table and predict the change in wind capacity factor. Three squared-error models use depths 2/3/4; one absolute-error model uses depth3. Lags, rolling statistics, recent ramps and known target calendar use only observed history. The target/reconstruction is shared with the v3 wind approach. These are not the original raw-MW-target XGBoost runs.

Run `python tuning/run_wind_tree_study.py --smoke`, then `python tuning/run_wind_tree_study.py` from `forecasting_h1/`. All training/scoring in this runner is development/validation only; test rows are removed before candidate fitting. At most two primary-validation finalists advance to the matched 2023 fold. Both folds require at least .5% lower MAE and no worse RMSE than v3; a seed7 primary check confirms the selected configuration, retaining fixed seed42 weights. Maximum eight candidate fits. A fresh output folder is mandatory, so partial/completed runs cannot be overwritten.

The runner freezes a validation selection and hashes, and writes `tuning/runs/wind_tree_v1/summary.json`. A passing candidate requires separate runtime integration and historical test replay before any adoption. No test ranking or automatic v3 replacement occurs. The already inspected historical test is retrospective evidence, not a fresh independent test. Demand, solar, v3 model assets, package defaults and main remain unchanged.

XGBoost API/objectives reference: https://xgboost.readthedocs.io/en/stable/python/python_api.html and https://xgboost.readthedocs.io/en/stable/parameter.html.
