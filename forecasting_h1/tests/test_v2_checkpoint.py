from pathlib import Path
import json
import numpy as np
import pandas as pd
import pytest
from gridmind_h1 import H1Forecaster, read_history
from gridmind_h1.pipeline import DEFAULT_BUNDLE, load_release, split_90, metric_table

PACKAGE=Path(__file__).resolve().parents[1]


def test_v2_checkpoint_replay_and_history_contract():
    bundle=PACKAGE/'gridmind_h1/models/h1-v2-demand'
    engine=H1Forecaster(bundle)
    frame=load_release(PACKAGE.parent/'data/raw/ercot_2021_2024_hourly.csv')
    split=split_90(frame.index);index=split[split.eq('test')].index
    pred=engine.predict_targets(frame,index)
    recorded=pd.read_csv(PACKAGE/'results/v2-demand/test_predictions.csv',index_col=0,parse_dates=True)
    np.testing.assert_allclose(pred.to_numpy(),recorded[pred.columns].to_numpy(),rtol=0,atol=.01)
    metrics=metric_table(pred,frame).set_index('target')
    np.testing.assert_allclose(metrics.loc['demand',['mae_mw','rmse_mw']].to_numpy(dtype=float),[391.111545,538.843171],rtol=0,atol=.01)
    history=read_history(PACKAGE/'example_history.csv')
    with pytest.raises(ValueError,match='168'):
        engine.forecast_next(history.iloc[-100:])
    result=engine.forecast_next(history)
    for kind in pred.columns:
        np.testing.assert_allclose(result[kind+'_mw'],pred.iloc[0][kind],rtol=0,atol=.05)
    old=json.loads((DEFAULT_BUNDLE/'manifest.json').read_text())
    new=json.loads((bundle/'manifest.json').read_text())
    for name in ['solar.keras','solar_scalers.joblib','wind.keras','wind_scalers.joblib']:
        assert old['files_sha256'][name]==new['files_sha256'][name]
