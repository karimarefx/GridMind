from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from gridmind_h1.features import calendar
from gridmind_h1.pipeline import load_release
from gridmind_h1.wind_adapters import wind_numeric, wind_candidate_features, wind_target, decode_wind

SOURCE=Path(__file__).resolve().parents[2]/'data/raw/ercot_2021_2024_hourly.csv'


def test_wind_candidate_inputs_are_causal():
    frame=load_release(SOURCE).iloc[:400].copy()
    raw=wind_numeric(frame,'wind_cf_ramps')
    scalers={'feature_mode':'wind_cf_ramps',
             'numeric_scaler':StandardScaler().fit(raw.iloc[:250].dropna()),
             'calendar_columns':list(calendar(frame.index[:250]).loc[:,lambda x:x.any()].columns)}
    expected=wind_candidate_features(frame,scalers).iloc[300].to_numpy()
    frame.iloc[300:,frame.columns.get_loc('wind_generation')]+=1000
    frame.iloc[300:,frame.columns.get_loc('wind_installed')]+=5000
    actual=wind_candidate_features(frame,scalers).iloc[300].to_numpy()
    assert np.isfinite(expected).all()
    np.testing.assert_array_equal(expected,actual)


def test_wind_reconstruction_uses_last_observed_capacity():
    index=pd.date_range('2024-01-01',periods=3,freq='h',tz='UTC')
    frame=pd.DataFrame({'wind_generation':[40.,40.,999.], 'wind_installed':[100.,100.,1000.]},index=index)
    target=index[-1:]
    np.testing.assert_allclose(decode_wind([.1],frame,target,'cf_delta_last'),[50.])
    np.testing.assert_allclose(decode_wind([.5],frame,target,'capacity_factor'),[50.])
    assert wind_target(frame,'cf_delta_last').iloc[1]==0
