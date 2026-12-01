# Wind XGBoost CF-change screening: retain v3

All four predefined candidates failed the primary validation MAE/RMSE gate. None advanced to the 2023 fold or seed confirmation. No test predictions or metrics were evaluated for these candidates. Protected v3 assets were checksum-verified unchanged.

| Model | Validation MAE MW | Validation RMSE MW |
|---|---:|---:|
| Protected v3 LSTM | 482.18 | 661.35 |
| delta_d2 | 519.78 | 723.29 |
| delta_d3 | 506.64 | 701.31 |
| delta_d4 | 496.34 | 685.16 |
| delta_l1_d3 | 513.65 | 716.22 |

These are the original 1,753-hour validation-period scores, not the 1,754-hour historical test scores or the paper comparison. No changes to demand, solar, package defaults or main. The frozen v3 test scores remain wind MAE 550.58 MW and RMSE 765.36 MW.

Validation-only screening does not establish universal model superiority. The bounded four-configuration tree family did not improve over protected v3 under the declared rules.
