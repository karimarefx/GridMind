"""Issue-time-safe H1 candidate features; the frozen v1 path is unchanged."""
import numpy as np
import pandas as pd
from .features import calendar, features


def demand_features(frame: pd.DataFrame, mode='baseline') -> pd.DataFrame:
    base = features(frame, 'demand')
    if mode == 'baseline':
        return base
    if mode != 'augmented':
        raise ValueError('Unknown demand feature mode')
    y = frame.total_load
    previous = y.shift(1)
    extra = {}
    for lag in [24, 48, 72, 168]:
        extra[f'load_lag_{lag}'] = y.shift(lag)
    for hours in [6, 24, 168]:
        extra[f'load_mean_{hours}'] = previous.rolling(hours).mean()
        extra[f'load_std_{hours}'] = previous.rolling(hours).std(ddof=0)
        extra[f'load_min_{hours}'] = previous.rolling(hours).min()
        extra[f'load_max_{hours}'] = previous.rolling(hours).max()
    extra['last_hour_ramp'] = y.shift(1) - y.shift(2)
    extra['last_day_change'] = y.shift(1) - y.shift(25)
    local = frame.index.tz_convert('America/Chicago')
    # Target calendar is known at issuance and contains no target measurements.
    for day in range(7):
        extra[f'target_weekday_{day}'] = (local.dayofweek == day).astype(float)
    extra['target_hour_sin'] = np.sin(2 * np.pi * local.hour / 24)
    extra['target_hour_cos'] = np.cos(2 * np.pi * local.hour / 24)
    extra['target_doy_sin'] = np.sin(2 * np.pi * local.dayofyear / 365.25)
    extra['target_doy_cos'] = np.cos(2 * np.pi * local.dayofyear / 365.25)
    return pd.concat([base, pd.DataFrame(extra, index=frame.index)], axis=1).astype('float32')


def wind_reference_features(frame: pd.DataFrame, scalers: dict) -> pd.DataFrame:
    columns = ['wind_generation', 'wind_installed']
    numeric = pd.DataFrame(scalers['numeric_scaler'].transform(frame[columns]),
                           index=frame.index, columns=columns)
    # The reference fits one-hot vocabulary on its raw training rows. All these
    # hour/day/month/year values are present there in this frozen 2021-24 release.
    # The explicit vocabulary prevents learning categories from held-out rows.
    cal = calendar(frame.index)
    if 'calendar_columns' in scalers:
        cal = cal[scalers['calendar_columns']]
    base = pd.concat([cal, numeric], axis=1).astype('float32')
    return pd.concat([base.shift(lag).add_suffix(f'_tminus{lag}')
                      for lag in range(24, 0, -1)], axis=1).astype('float32')
