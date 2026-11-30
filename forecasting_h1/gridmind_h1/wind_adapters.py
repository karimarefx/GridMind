"""Wind-only capacity-factor candidate inputs and issue-time reconstruction."""
import numpy as np
import pandas as pd
from .features import calendar


def wind_numeric(frame: pd.DataFrame, mode: str) -> pd.DataFrame:
    cf=frame.wind_generation/frame.wind_installed
    out=pd.DataFrame({'wind_cf':cf,'wind_installed':frame.wind_installed},index=frame.index)
    if mode == 'wind_cf_ramps':
        out['cf_ramp_1']=cf.diff()
        out['cf_ramp_3']=cf-cf.shift(3)
        out['cf_change_24']=cf-cf.shift(24)
        out['cf_mean_6']=cf.rolling(6).mean()
        out['cf_mean_24']=cf.rolling(24).mean()
        out['cf_std_24']=cf.rolling(24).std(ddof=0)
    elif mode != 'wind_cf_level':
        raise ValueError('Unknown wind candidate features')
    return out


def wind_candidate_features(frame: pd.DataFrame, scalers: dict) -> pd.DataFrame:
    numeric=wind_numeric(frame,scalers['feature_mode'])
    scaled=pd.DataFrame(scalers['numeric_scaler'].transform(numeric),index=frame.index,columns=numeric.columns)
    base=pd.concat([calendar(frame.index)[scalers['calendar_columns']],scaled],axis=1).astype('float32')
    return pd.concat([base.shift(lag).add_suffix(f'_tminus{lag}') for lag in range(24,0,-1)],axis=1).astype('float32')


def wind_target(frame, mode):
    cf=frame.wind_generation/frame.wind_installed
    if mode=='capacity_factor':
        return cf
    if mode=='cf_delta_last':
        return cf-cf.shift(1)
    raise ValueError('Unknown wind candidate target')


def decode_wind(raw, frame, target_index, mode):
    raw=np.asarray(raw,dtype=float)
    cap=frame.wind_installed.shift(1).loc[target_index].to_numpy()
    if mode=='capacity_factor':
        return raw*cap
    if mode=='cf_delta_last':
        previous=frame.wind_generation.shift(1).loc[target_index].to_numpy()/cap
        return (previous+raw)*cap
    return raw
