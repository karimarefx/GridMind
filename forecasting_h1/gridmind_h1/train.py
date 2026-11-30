"""Reproducible H1 training only. No family/split search and no test scoring."""
import hashlib
import importlib.metadata
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

from .features import TARGETS, features, postprocess
from .pipeline import SOURCE_SHA256, configure_tensorflow, load_release, metric_table, split_90

ARTIFACT_FILES = ['demand.json', 'solar.keras', 'solar_scalers.joblib', 'wind.keras', 'wind_scalers.joblib']


def complete_manifest(folder: Path, manifest: dict):
    manifest['status'] = 'completed'
    manifest['files_sha256'] = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest() for name in ARTIFACT_FILES}
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')


def lstm_model(kind: str, channels: int, tf, seed=42):
    tf.keras.backend.clear_session()
    tf.keras.utils.set_random_seed(seed)
    tf.config.experimental.enable_op_determinism()
    keras = tf.keras
    units = (64, 32, 32) if kind == 'solar' else (128, 64, 64)
    model = keras.Sequential([
        keras.layers.Input((24, channels)), keras.layers.LSTM(units[0], return_sequences=True),
        keras.layers.Dropout(.15 if kind == 'solar' else .2), keras.layers.LSTM(units[1]),
        keras.layers.Dense(units[2], activation='relu'), keras.layers.Dropout(.1 if kind == 'solar' else .2),
        keras.layers.Dense(1),
    ])
    model.compile(optimizer=keras.optimizers.Adam(.001 if kind == 'solar' else .0002), loss=keras.losses.Huber())
    return model


def train_h1(data: Path, output: Path):
    output = Path(output)
    if output.exists():
        raise FileExistsError('Fresh training requires a new folder; baseline checkpoints stay frozen')
    frame = load_release(data); split = split_90(frame.index)
    train_index = split[split.eq('train')].index
    val_index = split[split.eq('validation')].index
    assert (len(train_index), len(val_index), int(split.eq('test').sum())) == (31390, 1753, 1754)
    output.mkdir(parents=True)
    tf = configure_tensorflow()
    manifest = {
        'status': 'running', 'model_version': 'h1-ercot-90-5-5-seed42-retrained',
        'routing': {'demand': 'xgboost', 'solar': 'lstm', 'wind': 'lstm'}, 'source_sha256': SOURCE_SHA256,
        'seed': 42, 'features': {}, 'training_details': {}, 'uniform_solar_weights': True,
        'partitions': {name: {'n': int(split.eq(name).sum()),
                              'first_target_utc': str(split[split.eq(name)].index[0]),
                              'last_target_utc': str(split[split.eq(name)].index[-1])}
                       for name in ['train', 'validation', 'test']},
        'versions': {name: importlib.metadata.version(name) for name in
                     ['numpy', 'pandas', 'scikit-learn', 'xgboost', 'tensorflow', 'joblib']},
        'test_scored_during_training': False,
        'evaluation_caveat': 'Same historical split is previously inspected; retraining does not create a pristine test',
        'reference_revision': 'a0c8d526a2d39280b5604bd8fa3bc23198367f1e',
    }
    pred = pd.DataFrame(index=val_index)
    for kind, column in TARGETS.items():
        print('Training H1/' + kind, flush=True)
        flat = features(frame, kind)
        manifest['features'][kind] = list(flat.columns)
        x_train, x_val = [flat.loc[index].to_numpy() for index in [train_index, val_index]]
        del flat
        if not np.isfinite(x_train).all() or not np.isfinite(x_val).all():
            raise ValueError('Invalid historical training windows')
        y = frame[column]
        if kind == 'solar':
            cf = frame.solar_generation / frame.solar_installed
            y = cf - cf.shift(24)
        y_train, y_val = y.loc[train_index].to_numpy(), y.loc[val_index].to_numpy()
        if kind == 'demand':
            model = XGBRegressor(n_estimators=500, max_depth=4, learning_rate=.05,
                                 subsample=.8, colsample_bytree=.8, objective='reg:squarederror',
                                 eval_metric='rmse', early_stopping_rounds=30, tree_method='hist', n_jobs=4, random_state=42)
            model.fit(x_train, y_train, eval_set=[(x_val, y_val)], verbose=False)
            raw = model.predict(x_val)
            model.save_model(output / 'demand.json')
            best = int(model.best_iteration)
        else:
            channels = x_train.shape[1] // 24
            sx = StandardScaler().fit(x_train.reshape(-1, channels))
            sy = StandardScaler().fit(y_train[:, None])
            def transform(x):
                return sx.transform(x.reshape(-1, channels)).reshape(-1, 24, channels).astype('float32')
            model = lstm_model(kind, channels, tf)
            callbacks = [tf.keras.callbacks.EarlyStopping(monitor='val_loss', patience=10, restore_best_weights=True),
                         tf.keras.callbacks.ReduceLROnPlateau(monitor='val_loss', factor=.5, patience=4, min_lr=1e-6)]
            history = model.fit(transform(x_train), sy.transform(y_train[:, None]),
                                validation_data=(transform(x_val), sy.transform(y_val[:, None])),
                                batch_size=64, epochs=80 if kind == 'solar' else 100,
                                shuffle=False, callbacks=callbacks, verbose=2)
            raw = sy.inverse_transform(model.predict(transform(x_val), batch_size=256, verbose=0)).ravel()
            model.save(output / f'{kind}.keras')
            joblib.dump({'x_scaler': sx, 'y_scaler': sy, 'channels': channels}, output / f'{kind}_scalers.joblib')
            pd.DataFrame(history.history).to_csv(output / f'{kind}_training_history.csv', index=False)
            best = int(np.argmin(history.history['val_loss']))
        aligned = pd.Series(raw, index=val_index).reindex(frame.index).to_numpy()
        pred[kind] = pd.Series(postprocess(aligned, frame, kind), index=frame.index).loc[val_index]
        manifest['training_details'][kind] = {'best_zero_based_iteration_or_epoch': best,
                                             'train_n': len(train_index), 'validation_n': len(val_index)}
        (output / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    pred['net_load'] = pred.demand - pred.solar - pred.wind
    pred.to_csv(output / 'validation_predictions.csv', index_label='target_time_utc')
    metric_table(pred, frame).to_csv(output / 'validation_metrics.csv', index=False)
    complete_manifest(output, manifest)
    print('H1 training completed. Test has not been scored.', flush=True)
