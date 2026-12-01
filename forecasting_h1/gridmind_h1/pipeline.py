"""Load H1 once, forecast observed history, and replay frozen held-out targets."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from xgboost import XGBRegressor

from .features import TARGETS, features, postprocess, scores, validate

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = Path(__file__).resolve().parent / 'models/h1-v1'
SOURCE_SHA256 = 'de3486a1795551ccbee47f09d69545d974dde38ea7a763601fefe2b42ee642f7'


def read_history(path: str | Path) -> pd.DataFrame:
    """CSV time is an ISO-8601 timestamp; labels without offsets mean UTC."""
    frame = pd.read_csv(path)
    frame['time'] = pd.to_datetime(frame.time, utc=True, errors='raise')
    return frame.set_index('time')


def split_90(index: pd.DatetimeIndex) -> pd.Series:
    """Frozen raw-timeline 90/5/5 cutpoints, followed by 168-hour warmup."""
    labels = np.full(len(index), 'test', dtype=object)
    labels[:int(len(index) * .9)] = 'train'
    labels[int(len(index) * .9):int(len(index) * .95)] = 'validation'
    return pd.Series(labels, index=index, name='split').iloc[168:]


def load_release(path: str | Path) -> pd.DataFrame:
    path = Path(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError('This frozen baseline evaluation requires the unchanged ERCOT release')
    frame = read_history(path)
    validate(frame)
    if len(frame) != 35065:
        raise ValueError('Expected the complete 35,065-row release')
    return frame


def configure_tensorflow():
    import tensorflow as tf
    try:
        tf.config.threading.set_intra_op_parallelism_threads(4)
        tf.config.threading.set_inter_op_parallelism_threads(2)
    except RuntimeError:
        pass
    return tf


class H1Forecaster:
    """The selected three predictors remain loaded for repeated inference calls."""

    def __init__(self, bundle: str | Path = DEFAULT_BUNDLE, *, _allow_wind_ensemble=False):
        self.bundle = Path(bundle)
        self.manifest = json.loads((self.bundle / 'manifest.json').read_text(encoding='utf-8'))
        if self.manifest.get('wind_ensemble') and not _allow_wind_ensemble:
            raise ValueError('Use H1WindEnsemble to load an ensemble bundle')
        if self.manifest.get('status') != 'completed' or self.manifest.get('routing') != {
                'demand': 'xgboost', 'solar': 'lstm', 'wind': 'lstm'}:
            raise ValueError('A completed H1 bundle is required')
        for name, expected in self.manifest['files_sha256'].items():
            if hashlib.sha256((self.bundle / name).read_bytes()).hexdigest() != expected:
                raise ValueError(f'Model or scaler checksum mismatch: {name}')
        self.models = {}; self.scalers = {}
        self.models['demand'] = XGBRegressor()
        self.models['demand'].load_model(self.bundle / 'demand.json')
        tf = configure_tensorflow()
        for kind in ['solar', 'wind']:
            self.models[kind] = tf.keras.models.load_model(self.bundle / f'{kind}.keras', compile=False)
            self.scalers[kind] = joblib.load(self.bundle / f'{kind}_scalers.joblib')

    def _raw(self, flat: pd.DataFrame, kind: str) -> np.ndarray:
        if list(flat.columns) != self.manifest['features'][kind] or not np.isfinite(flat.to_numpy()).all():
            raise ValueError(f'Invalid ordered {kind} feature schema or incomplete history')
        x = flat.to_numpy()
        if kind == 'demand':
            return self.models[kind].predict(x)
        sc = self.scalers[kind]; channels = sc['channels']
        sequence = (x.reshape(-1, 24, channels).astype('float32') if sc.get('pre_scaled_inputs') else
                    sc['x_scaler'].transform(x.reshape(-1, channels)).reshape(-1, 24, channels).astype('float32'))
        scaled = self.models[kind].predict(sequence, batch_size=256, verbose=0)
        return sc['y_scaler'].inverse_transform(scaled).ravel()

    def _features(self, frame, kind):
        mode = self.manifest.get('feature_modes', {}).get(kind, 'baseline')
        if kind == 'demand' and mode == 'augmented':
            from .adapters import demand_features
            return demand_features(frame, mode)
        if kind == 'wind' and mode == 'reference_numeric_only':
            from .adapters import wind_reference_features
            return wind_reference_features(frame, self.scalers['wind'])
        if kind == 'wind' and mode in ['wind_cf_level', 'wind_cf_ramps', 'wind_cf_history',
                                       'wind_cf_variability', 'wind_cf_history_variability']:
            from .wind_adapters import wind_candidate_features
            return wind_candidate_features(frame, self.scalers['wind'])
        return features(frame, kind)

    def predict_targets(self, frame: pd.DataFrame, target_index: pd.DatetimeIndex) -> pd.DataFrame:
        """Rolling one-hour replay: previous-hour observations must be available.

        This is not a 24-hour open-loop forecast. Every target uses measurements
        at target-1 or earlier, never that target's measured demand/generation.
        """
        validate(frame)
        if not len(target_index) or not target_index.isin(frame.index).all():
            raise ValueError('Targets must be present and nonempty')
        pred = pd.DataFrame(index=target_index)
        for kind in TARGETS:
            raw = self._raw(self._features(frame, kind).loc[target_index], kind)
            if kind == 'demand' and self.manifest.get('target_modes', {}).get(kind) == 'delta_last':
                raw = raw + frame.total_load.shift(1).loc[target_index].to_numpy()
            if kind == 'wind' and self.manifest.get('target_modes', {}).get(kind) in ['capacity_factor', 'cf_delta_last']:
                from .wind_adapters import decode_wind
                raw = decode_wind(raw, frame, target_index, self.manifest['target_modes'][kind])
            aligned = pd.Series(raw, index=target_index).reindex(frame.index).to_numpy()
            pred[kind] = pd.Series(postprocess(aligned, frame, kind), index=frame.index).loc[target_index]
        pred['net_load'] = pred.demand - pred.solar - pred.wind
        return pred

    def forecast_next(self, history: pd.DataFrame) -> dict:
        validate(history)
        needed = self.manifest.get('minimum_history_hours', 168 if self.manifest.get('feature_modes', {}).get('demand') == 'augmented' else 72)
        if len(history) < needed:
            raise ValueError(f'At least {needed} consecutive hourly observations are required')
        history = history.copy(deep=False)
        history.index = history.index.tz_convert('UTC')
        target = history.index[-1] + pd.Timedelta(hours=1)
        extended = history.reindex(history.index.append(pd.DatetimeIndex([target])))
        result = {'issued_at_utc': history.index[-1].isoformat(), 'target_time_utc': target.isoformat(),
                  'horizon_hours': 1, 'region_id': 'ERCOT', 'model_version': self.manifest['model_version'],
                  'data_quality_status': 'complete', 'target_families': self.manifest['routing']}
        for kind in TARGETS:
            raw = float(self._raw(self._features(extended, kind).iloc[[-1]], kind)[0])
            if kind == 'demand':
                if self.manifest.get('target_modes', {}).get(kind) == 'delta_last':
                    raw += history.total_load.iloc[-1]
                value = max(raw, 0)
            elif kind == 'solar':
                cf = history.solar_generation.iloc[-24] / history.solar_installed.iloc[-24]
                value = np.clip(cf + raw, 0, 1.05) * history.solar_installed.iloc[-1]
            else:
                if self.manifest.get('target_modes', {}).get(kind) in ['capacity_factor', 'cf_delta_last']:
                    from .wind_adapters import decode_wind
                    raw = float(decode_wind([raw], extended, pd.DatetimeIndex([target]), self.manifest['target_modes'][kind])[0])
                value = np.clip(raw, 0, 1.05 * history.wind_installed.iloc[-1])
            result[kind + '_mw'] = float(value)
        result['net_load_mw'] = result['demand_mw'] - result['solar_mw'] - result['wind_mw']
        return result


def metric_table(pred: pd.DataFrame, frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for kind, column in {**TARGETS, 'net_load': 'net_load'}.items():
        actual = frame.loc[pred.index, column]
        row = {'target': kind, **scores(actual, pred[kind])}
        threshold = {'demand': 1., 'solar': 50., 'wind': 50., 'net_load': 0.}[kind]
        mask = actual > threshold
        relative = (pred.loc[mask, kind] - actual[mask]) / actual[mask]
        row.update(percentage_actual_mw_exclusive=threshold, percentage_n=int(mask.sum()),
                   mape_percent=float(100 * relative.abs().mean()),
                   rmspe_percent=float(100 * np.sqrt(np.mean(relative ** 2))))
        rows.append(row)
    return pd.DataFrame(rows)


def evaluate(data: str | Path, output: str | Path, bundle: str | Path = DEFAULT_BUNDLE,
             partition: str = 'test') -> pd.DataFrame:
    output = Path(output)
    if output.exists():
        raise FileExistsError('Choose a new output folder; frozen results are never overwritten')
    if partition not in ['validation', 'test']:
        raise ValueError('Choose validation or test')
    frame = load_release(data)
    split = split_90(frame.index); index = split[split.eq(partition)].index
    forecaster = H1Forecaster(bundle)
    pred = forecaster.predict_targets(frame, index)
    metrics = metric_table(pred, frame)
    output.mkdir(parents=True)
    pred.to_csv(output / 'predictions.csv', index_label='target_time_utc')
    metrics.to_csv(output / 'metrics.csv', index=False)
    (output / 'evaluation.json').write_text(json.dumps({
        'model_version': forecaster.manifest['model_version'], 'partition': partition, 'n': len(index),
        'weights_updated': False, 'scalers_refitted': False, 'source_sha256': SOURCE_SHA256,
        'evaluation_type': 'retrospective rolling one-hour replay; previously inspected dates',
    }, indent=2), encoding='utf-8')
    return metrics
