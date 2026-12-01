from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from sklearn.preprocessing import StandardScaler
from gridmind_h1.features import calendar
from gridmind_h1.pipeline import load_release
from gridmind_h1.wind_adapters import wind_numeric, wind_candidate_features, wind_target, decode_wind

SOURCE=Path(__file__).resolve().parents[2]/'data/raw/ercot_2021_2024_hourly.csv'


@pytest.mark.parametrize('mode',['wind_cf_ramps','wind_cf_history','wind_cf_variability','wind_cf_history_variability'])
def test_wind_candidate_inputs_are_causal(mode):
    frame=load_release(SOURCE).iloc[:400].copy()
    raw=wind_numeric(frame,mode)
    scalers={'feature_mode':mode,
             'numeric_scaler':StandardScaler().fit(raw.iloc[:250].dropna()),
             'calendar_columns':list(calendar(frame.index[:250]).loc[:,lambda x:x.any()].columns)}
    expected=wind_candidate_features(frame,scalers).iloc[300].to_numpy()
    frame.iloc[300:,frame.columns.get_loc('wind_generation')]+=1000
    frame.iloc[300:,frame.columns.get_loc('wind_installed')]+=5000
    actual=wind_candidate_features(frame,scalers).iloc[300].to_numpy()
    assert np.isfinite(expected).all()
    np.testing.assert_array_equal(expected,actual)
    # The public 168-hour history contract must cover every long feature.
    recent=frame.iloc[300-168:301]
    np.testing.assert_allclose(wind_candidate_features(recent,scalers).iloc[-1],expected,rtol=0,atol=1e-6)


def test_wind_reconstruction_uses_last_observed_capacity():
    index=pd.date_range('2024-01-01',periods=3,freq='h',tz='UTC')
    frame=pd.DataFrame({'wind_generation':[40.,40.,999.], 'wind_installed':[100.,100.,1000.]},index=index)
    target=index[-1:]
    np.testing.assert_allclose(decode_wind([.1],frame,target,'cf_delta_last'),[50.])
    np.testing.assert_allclose(decode_wind([.5],frame,target,'capacity_factor'),[50.])
    assert wind_target(frame,'cf_delta_last').iloc[1]==0
