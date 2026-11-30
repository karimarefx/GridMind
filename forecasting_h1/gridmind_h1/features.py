"""Frozen H1 feature construction and physical output constraints.

Preserved from the evaluated GridMind baseline. No experiment runners are imported.
"""
from __future__ import annotations
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
TARGETS = {'demand': 'total_load', 'solar': 'solar_generation', 'wind': 'wind_generation'}


def validate(frame: pd.DataFrame) -> None:
    required = ['wind_generation', 'wind_installed', 'total_load', 'solar_generation',
                'solar_installed', 'net_load', 'clear_sky_proxy']
    if not isinstance(frame.index, pd.DatetimeIndex) or frame.index.tz is None:
        raise ValueError('Expected timezone-aware UTC hourly timestamps')
    if len(frame) < 2 or not frame.index.is_monotonic_increasing or frame.index.has_duplicates:
        raise ValueError('History must be ordered and unique')
    if not np.all(np.diff(frame.index.as_unit('ns').asi8) == 3_600_000_000_000):
        raise ValueError('Hourly gaps are unsupported; no interpolation is performed')
    values = frame[required].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError('Missing, nonfinite, or negative data')
    for kind in ['solar', 'wind']:
        if (frame[f'{kind}_installed'] <= 0).any():
            raise ValueError('Capacity must be positive')
        if (frame[f'{kind}_generation'] > 1.05 * frame[f'{kind}_installed']).any():
            raise ValueError('Generation exceeds capacity allowance')
    if not np.allclose(frame.net_load, frame.total_load-frame.solar_generation-frame.wind_generation, atol=1e-5):
        raise ValueError('Inconsistent net-load arithmetic')
    local = frame.index.tz_convert('America/Chicago')
    proxy = np.maximum(np.sin(np.pi * (local.hour.to_numpy()-6)/12), 0)
    if not np.allclose(frame.clear_sky_proxy, proxy, atol=1e-6):
        raise ValueError('Proxy differs from the documented local-hour formula')

def calendar(index: pd.DatetimeIndex) -> pd.DataFrame:
    local = index.tz_convert('America/Chicago')
    # Fixed calendar vocabulary, not fitted on held-out observations.
    out = {}
    for name, values, vocabulary in [('hour', local.hour, range(24)),
                                     ('day', local.day, range(1, 32)),
                                     ('month', local.month, range(1, 13)),
                                     ('year', local.year, range(2021, 2025))]:
        for value in vocabulary:
            out[f'{name}_{value}'] = (values == value).astype('float32')
    return pd.DataFrame(out, index=index)

def features(frame: pd.DataFrame, kind: str) -> pd.DataFrame:
    """Rows indexed by target time; every measured input is at target-1 or older.

    Also accepts a final placeholder target row for inference. The placeholder's
    observations are never consumed by that row's feature vector.
    """
    cal = calendar(frame.index)
    if kind == 'solar':
        cf = frame.solar_generation / frame.solar_installed
        base = pd.DataFrame({'cf': cf, 'proxy': frame.clear_sky_proxy}, index=frame.index)
        for lag in [1, 2, 24, 48]:
            base[f'cf_lag{lag}'] = cf.shift(lag)
            base[f'proxy_lag{lag}'] = frame.clear_sky_proxy.shift(lag)
        local = frame.index.tz_convert('America/Chicago')
        base['hour_sin'] = np.sin(2*np.pi*local.hour/24)
        base['hour_cos'] = np.cos(2*np.pi*local.hour/24)
        base['doy_sin'] = np.sin(2*np.pi*local.dayofyear/366)
        base['doy_cos'] = np.cos(2*np.pi*local.dayofyear/366)
        base['daylight'] = (frame.clear_sky_proxy > 1e-6).astype(float)
    else:
        cols = [TARGETS[kind]] + (['wind_installed'] if kind == 'wind' else [])
        base = pd.concat([frame[cols], cal], axis=1)
    return pd.concat([base.shift(lag).add_suffix(f'_tminus{lag}')
                      for lag in range(24, 0, -1)], axis=1).astype('float32')

def postprocess(raw, frame: pd.DataFrame, kind: str):
    if kind == 'demand':
        return np.maximum(raw, 0)
    cap = frame[f'{kind}_installed'].shift(1).to_numpy()
    if kind == 'solar':
        daily_cf = (frame.solar_generation/frame.solar_installed).shift(24).to_numpy()
        return np.clip(daily_cf + raw, 0, 1.05) * cap
    return np.clip(raw, 0, 1.05*cap)

def scores(actual, predicted):
    return {'mae_mw': float(mean_absolute_error(actual, predicted)),
            'rmse_mw': float(np.sqrt(mean_squared_error(actual, predicted))),
            'r2': float(r2_score(actual, predicted)) if len(actual) > 1 else None,
            'n': len(actual)}
