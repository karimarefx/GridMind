from pathlib import Path
import json

import numpy as np
import pandas as pd
import pytest

from gridmind_h1 import H1Forecaster, read_history
from gridmind_h1.features import TARGETS, features
from gridmind_h1.pipeline import DEFAULT_BUNDLE, load_release, metric_table, split_90

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='session')
def frame():
    return load_release(ROOT.parent / 'data/raw/ercot_2021_2024_hourly.csv')


@pytest.fixture(scope='session')
def forecaster():
    return H1Forecaster()


def test_fixed_split_and_model_scope(frame):
    split = split_90(frame.index)
    assert split.value_counts().to_dict() == {'train': 31390, 'test': 1754, 'validation': 1753}
    manifest = json.loads((DEFAULT_BUNDLE / 'manifest.json').read_text())
    assert manifest['routing'] == {'demand': 'xgboost', 'solar': 'lstm', 'wind': 'lstm'}
    assert set(manifest['files_sha256']) == {'demand.json', 'solar.keras', 'solar_scalers.joblib',
                                           'wind.keras', 'wind_scalers.joblib'}


@pytest.mark.parametrize('kind', TARGETS)
def test_target_and_future_observations_do_not_enter_features(frame, kind):
    sample = frame.iloc[:200].copy()
    target = sample.index[100]
    expected = features(sample, kind).loc[target]
    sample.loc[target:, ['total_load', 'solar_generation', 'wind_generation']] += 1000
    np.testing.assert_array_equal(expected, features(sample, kind).loc[target])


def test_complete_h1_replay_matches_frozen_predictions(frame, forecaster):
    split = split_90(frame.index); index = split[split.eq('test')].index
    actual = forecaster.predict_targets(frame, index)
    recorded = pd.read_csv(ROOT / 'results/baseline/test_predictions.csv', index_col=0, parse_dates=True)
    pd.testing.assert_index_equal(actual.index, recorded.index, check_names=False)
    np.testing.assert_allclose(actual[list(TARGETS) + ['net_load']], recorded[list(TARGETS) + ['net_load']], rtol=0, atol=.01)
    metrics = metric_table(actual, frame).set_index('target')
    expected = {'demand': (501.119805, 659.756008), 'solar': (246.599883, 521.690763),
                'wind': (568.844670, 766.673466), 'net_load': (756.655419, 1002.638748)}
    for kind, values in expected.items():
        np.testing.assert_allclose(metrics.loc[kind, ['mae_mw', 'rmse_mw']].to_numpy(dtype=float), values, rtol=0, atol=.01)


def test_repeated_inference_loads_once_and_matches_batch(frame, forecaster):
    recorded = pd.read_csv(ROOT / 'results/baseline/test_predictions.csv', index_col=0, parse_dates=True)
    identities = {k: id(v) for k, v in forecaster.models.items()}
    for target in [recorded.index[0], recorded.index[-1]]:
        history = frame.loc[frame.index < target].iloc[-168:]
        value = forecaster.forecast_next(history)
        assert pd.Timestamp(value['target_time_utc']) == target
        for kind in [*TARGETS, 'net_load']:
            np.testing.assert_allclose(value[kind + '_mw'], recorded.loc[target, kind], rtol=0, atol=.05)
        assert value['net_load_mw'] == value['demand_mw'] - value['solar_mw'] - value['wind_mw']
    assert identities == {k: id(v) for k, v in forecaster.models.items()}


def test_invalid_history_is_rejected(frame, forecaster):
    with pytest.raises(ValueError, match='72'):
        forecaster.forecast_next(frame.iloc[:71])
    with pytest.raises(ValueError, match='gaps'):
        forecaster.forecast_next(frame.iloc[:168].drop(frame.index[90]))
    broken = frame.iloc[:168].copy(); broken.iloc[0, broken.columns.get_loc('total_load')] = np.nan
    with pytest.raises(ValueError):
        forecaster.forecast_next(broken)


def test_timezone_equivalent_history_has_same_forecast(forecaster):
    history = read_history(ROOT / 'example_history.csv')
    local = history.copy(); local.index = local.index.tz_convert('America/Chicago')
    a = forecaster.forecast_next(history); b = forecaster.forecast_next(local)
    assert a == b
