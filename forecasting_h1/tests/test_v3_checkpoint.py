from pathlib import Path
import json
import numpy as np
import pandas as pd
from gridmind_h1.pipeline import H1Forecaster, load_release, split_90, read_history


def test_v3_checkpoint_replay_and_fixed_assets():
    package=Path(__file__).resolve().parents[1]
    bundle=package/'gridmind_h1/models/h1-v3-wind'
    engine=H1Forecaster(bundle)
    frame=load_release(package.parent/'data/raw/ercot_2021_2024_hourly.csv')
    split=split_90(frame.index);index=split[split.eq('test')].index
    pred=engine.predict_targets(frame,index)
    recorded=pd.read_csv(package/'results/v3-wind/candidate_test_predictions.csv',index_col=0,parse_dates=True)
    np.testing.assert_allclose(pred,recorded[pred.columns],rtol=0,atol=.01)
    one=engine.forecast_next(read_history(package/'example_history.csv'))
    for kind in pred.columns:
        np.testing.assert_allclose(one[kind+'_mw'],pred.iloc[0][kind],rtol=0,atol=.05)
    old=json.loads((package/'gridmind_h1/models/h1-v2-demand/manifest.json').read_text())
    new=json.loads((bundle/'manifest.json').read_text())
    for name in ['demand.json','solar.keras','solar_scalers.joblib']:
        assert old['files_sha256'][name]==new['files_sha256'][name]
