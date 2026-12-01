"""Compact causal capacity-factor features for a wind tree-model experiment."""
import numpy as np
import pandas as pd


def wind_tree_features(frame):
    cf=frame.wind_generation/frame.wind_installed
    previous=cf.shift(1)
    data={f'cf_lag_{lag}':cf.shift(lag) for lag in [*range(1,25),48,72,168]}
    data['last_capacity']=frame.wind_installed.shift(1)
    for hours in [6,24,72,168]:
        rolling=previous.rolling(hours)
        data[f'cf_mean_{hours}']=rolling.mean()
        data[f'cf_std_{hours}']=rolling.std(ddof=0)
        data[f'cf_range_{hours}']=rolling.max()-rolling.min()
    for hours in [1,3,6,24]:
        data[f'cf_ramp_{hours}']=previous-cf.shift(1+hours)
    local=frame.index.tz_convert('America/Chicago')
    for name,values,period in [('hour',local.hour,24),('weekday',local.dayofweek,7),('doy',local.dayofyear,365.25)]:
        data[f'{name}_sin']=np.sin(2*np.pi*values/period)
        data[f'{name}_cos']=np.cos(2*np.pi*values/period)
    return pd.DataFrame(data,index=frame.index).astype('float32')
