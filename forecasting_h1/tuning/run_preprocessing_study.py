"""Bounded H1-only study. Selection uses validation; test scoring follows freezing."""
from __future__ import annotations
import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from xgboost import XGBRegressor

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE))
from gridmind_h1.adapters import demand_features, wind_reference_features
from gridmind_h1.features import calendar, features, scores
from gridmind_h1.pipeline import DEFAULT_BUNDLE, H1Forecaster, configure_tensorflow, load_release, metric_table, split_90
from gridmind_h1.train import ARTIFACT_FILES, complete_manifest, lstm_model

DESIGN = Path(__file__).with_name('study_design.json')


def write(path, data):
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')


def metric(y, pred):
    return scores(y, pred) | {'bias_mw': float(np.mean(np.asarray(pred)-np.asarray(y)))}


def completed(directory, design_hash):
    path = directory / 'run.json'
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    if data.get('status') != 'completed' or data.get('design_sha256') != design_hash:
        raise RuntimeError(f'Incomplete/incompatible run; inspect before restarting: {directory}')
    return data


def fit_demand(frame, train, val, config, directory, design_hash, smoke=False):
    if old := completed(directory, design_hash):
        return old
    directory.mkdir(parents=True)
    write(directory/'run.json', {'status': 'running', 'design_sha256': design_hash, 'test_scored': False})
    flat = demand_features(frame, config['features'])
    x_train, x_val = flat.loc[train].to_numpy(), flat.loc[val].to_numpy()
    assert np.isfinite(x_train).all() and np.isfinite(x_val).all()
    y = frame.total_load
    if config['target'] == 'delta_last':
        y = y - y.shift(1)
    model = XGBRegressor(n_estimators=5 if smoke else 500, max_depth=config['depth'], learning_rate=.05,
                         subsample=.8, colsample_bytree=.8, objective='reg:squarederror', eval_metric='rmse',
                         early_stopping_rounds=30, tree_method='hist', n_jobs=4, random_state=42)
    model.fit(x_train, y.loc[train].to_numpy(), eval_set=[(x_val, y.loc[val].to_numpy())], verbose=False)
    raw = model.predict(x_val)
    if config['target'] == 'delta_last':
        raw = raw + frame.total_load.shift(1).loc[val].to_numpy()
    pred = np.maximum(raw, 0)
    model.save_model(directory/'demand.json')
    reloaded = XGBRegressor(); reloaded.load_model(directory/'demand.json')
    np.testing.assert_allclose(model.predict(x_val), reloaded.predict(x_val), rtol=0, atol=0)
    pd.DataFrame({'actual': frame.loc[val, 'total_load'], 'predict': pred}, index=val).to_csv(directory/'validation_predictions.csv')
    result = {'status': 'completed', 'design_sha256': design_hash, 'config': config, 'features': list(flat.columns),
              'train_n': len(train), 'validation_n': len(val), 'test_scored': False,
              'best_iteration': int(model.best_iteration), **metric(frame.loc[val, 'total_load'], pred)}
    write(directory/'run.json', result)
    print('Demand complete:', directory.name, result['mae_mw'], result['rmse_mw'], flush=True)
    return result


def fit_wind(frame, train, val, mode, seed, directory, design_hash, smoke=False):
    if old := completed(directory, design_hash):
        return old
    directory.mkdir(parents=True)
    write(directory/'run.json', {'status': 'running', 'design_sha256': design_hash, 'test_scored': False})
    tf = configure_tensorflow()
    if mode == 'reference_numeric_only':
        training_rows = frame.index <= train[-1]
        sc = {'numeric_scaler': StandardScaler().fit(frame.loc[training_rows, ['wind_generation', 'wind_installed']]),
              'y_scaler': StandardScaler().fit(frame.loc[training_rows, ['wind_generation']]),
              'calendar_columns': list(calendar(frame.index[training_rows]).loc[:, lambda x: x.any()].columns),
              'pre_scaled_inputs': True}
        flat = wind_reference_features(frame, sc)
        channels = flat.shape[1] // 24
        sc['channels'] = channels
        x_train = flat.loc[train].to_numpy().reshape(-1, 24, channels)
        x_val = flat.loc[val].to_numpy().reshape(-1, 24, channels)
    else:
        flat = features(frame, 'wind'); channels = flat.shape[1] // 24
        sx = StandardScaler().fit(flat.loc[train].to_numpy().reshape(-1, channels))
        sc = {'x_scaler': sx, 'y_scaler': StandardScaler().fit(frame.loc[train, ['wind_generation']]), 'channels': channels}
        x_train = sx.transform(flat.loc[train].to_numpy().reshape(-1, channels)).reshape(-1, 24, channels)
        x_val = sx.transform(flat.loc[val].to_numpy().reshape(-1, channels)).reshape(-1, 24, channels)
    x_train, x_val = x_train.astype('float32'), x_val.astype('float32')
    assert np.isfinite(x_train).all() and np.isfinite(x_val).all()
    y_train = sc['y_scaler'].transform(frame.loc[train, ['wind_generation']]).astype('float32')
    y_val = sc['y_scaler'].transform(frame.loc[val, ['wind_generation']]).astype('float32')
    model = lstm_model('wind', channels, tf, seed)
    joblib.dump(sc, directory/'wind_scalers.joblib')
    callbacks = [tf.keras.callbacks.EarlyStopping(monitor='val_loss', patience=10, restore_best_weights=True),
                 tf.keras.callbacks.ReduceLROnPlateau(monitor='val_loss', factor=.5, patience=4, min_lr=1e-6),
                 tf.keras.callbacks.ModelCheckpoint(directory/'best.keras', monitor='val_loss', save_best_only=True)]
    history = model.fit(x_train, y_train, validation_data=(x_val, y_val), batch_size=64,
                        epochs=1 if smoke else 100, shuffle=False, callbacks=callbacks, verbose=2)
    raw = sc['y_scaler'].inverse_transform(model.predict(x_val, batch_size=256, verbose=0)).ravel()
    cap = frame.wind_installed.shift(1).loc[val].to_numpy()
    pred = np.clip(raw, 0, 1.05 * cap)
    model.save(directory/'wind.keras')
    reload = tf.keras.models.load_model(directory/'wind.keras', compile=False)
    np.testing.assert_allclose(model.predict(x_val, batch_size=256, verbose=0),
                               reload.predict(x_val, batch_size=256, verbose=0), rtol=1e-5, atol=1e-6)
    pd.DataFrame(history.history).to_csv(directory/'history.csv', index=False)
    pd.DataFrame({'actual': frame.loc[val, 'wind_generation'], 'predict': pred}, index=val).to_csv(directory/'validation_predictions.csv')
    result = {'status': 'completed', 'design_sha256': design_hash, 'mode': mode, 'seed': seed,
              'features': list(flat.columns), 'train_n': len(train), 'validation_n': len(val),
              'best_epoch': int(np.argmin(history.history['val_loss'])), 'test_scored': False,
              **metric(frame.loc[val, 'wind_generation'], pred)}
    write(directory/'run.json', result)
    del model, reload; tf.keras.backend.clear_session(); gc.collect()
    print('Wind complete:', directory.name, result['mae_mw'], result['rmse_mw'], flush=True)
    return result


def improvement(candidate, baseline):
    return candidate['mae_mw'] <= baseline['mae_mw'] * .995 and candidate['rmse_mw'] <= baseline['rmse_mw']


def assemble(run, baseline, demand_choice, wind_choice, main_results, design_hash):
    out = run/'assembled_candidate'
    if out.exists():
        return out
    out.mkdir()
    manifest = json.loads(json.dumps(baseline))
    for name in ARTIFACT_FILES:
        shutil.copy2(DEFAULT_BUNDLE/name, out/name)
    manifest.update(model_version='h1-v2-preprocessing-candidate', feature_modes={}, target_modes={},
                    tuning_design_sha256=design_hash, selected_on='chronological validation only',
                    selected_demand=demand_choice['id'], selected_wind=wind_choice,
                    baseline_model_version=baseline['model_version'])
    if demand_choice['id'] != 'baseline':
        source = run/('demand_primary_'+demand_choice['id'])
        shutil.copy2(source/'demand.json', out/'demand.json')
        manifest['features']['demand'] = main_results[demand_choice['id']]['features']
        manifest['feature_modes']['demand'] = demand_choice['features']
        manifest['target_modes']['demand'] = demand_choice['target']
    if wind_choice != 'baseline':
        source = run/'wind_primary_reference_seed42'
        for name in ['wind.keras', 'wind_scalers.joblib']:
            shutil.copy2(source/name, out/name)
        manifest['features']['wind'] = json.loads((source/'run.json').read_text())['features']
        manifest['feature_modes']['wind'] = 'reference_numeric_only'
    complete_manifest(out, manifest)
    return out


def write_report(run, summary, frame, index):
    candidate=pd.DataFrame(summary['test_metrics']).set_index('target')
    baseline=pd.read_csv(PACKAGE/'results/baseline/test_predictions.csv',index_col=0,parse_dates=True)
    baseline_metrics=metric_table(baseline[['demand','solar','wind','net_load']],frame).set_index('target')
    reference=pd.read_csv(PACKAGE/'results/baseline/reference_comparison.csv').set_index('target')
    rows=[]
    for kind in ['demand','solar','wind','net_load']:
        a,b,c=candidate.loc[kind],baseline_metrics.loc[kind],reference.loc[kind]
        rows.append({'target':kind,'v1_mae_mw':float(b.mae_mw),'candidate_mae_mw':float(a.mae_mw),
                     'reference_mae_mw':float(c.reference_mae_mw),
                     'v1_rmse_mw':float(b.rmse_mw),'candidate_rmse_mw':float(a.rmse_mw),
                     'reference_rmse_mw':float(c.reference_rmse_mw),
                     'v1_r2':float(b.r2),'candidate_r2':float(a.r2),'reference_r2':float(c.reference_r2),
                     'mae_reduction_vs_v1_percent':float(100*(1-a.mae_mw/b.mae_mw)),
                     'rmse_reduction_vs_v1_percent':float(100*(1-a.rmse_mw/b.rmse_mw))})
    comparison=pd.DataFrame(rows)
    comparison.to_csv(run/'comparison_vs_v1_and_reference.csv',index=False)
    lines=['# H1 reference-preprocessing study','',
           'The baseline is published separately at commit 167ed51. Solar weights and scaler are unchanged. '
           'All candidates remain XGBoost demand plus LSTM solar/wind. No FCNN or new split search was run.','',
           '## Selection','',f"Demand: {summary['demand']['id']}. Wind: {summary['wind']}. Solar: frozen H1 v1.",'',
           'Demand selection used matched chronological 2023 and primary validation folds. Wind changes required a primary validation gain, '
           'a second seed and a matched 2023-fold confirmation. A failed check retained the baseline target. '
           'The candidate bundle and asset hashes were frozen before any candidate test scoring.','',
           '## Existing historical test, after selection freeze','',
           '| Target | V1 MAE | Candidate MAE | Reference MAE | V1 RMSE | Candidate RMSE | Reference RMSE |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for r in rows:
        lines.append('| '+r['target']+' | '+' | '.join(f"{r[k]:.2f}" for k in ['v1_mae_mw','candidate_mae_mw','reference_mae_mw','v1_rmse_mw','candidate_rmse_mw','reference_rmse_mw'])+' |')
    n=candidate.loc['net_load']
    lines+=['',f"Candidate net-load MAPE: {n.mape_percent:.6f}%, RMSPE: {n.rmspe_percent:.6f}%, R2: {n.r2:.6f}.",'',
            'All errors above use the same complete 1,754-hour paper90 test period. The authors\' reference values come from their '
            'released predictions on matching timestamps; their models were not retrained here. '
            'These historical dates were already inspected, so final scores remain descriptive, not an independent new test.','',
            'This first bounded study does not establish universal superiority or production readiness. '
            'Do not change the frozen choices after viewing this table. Later data and downstream integration remain necessary.','',
            '## Files','',
            '- `demand_validation_comparison.csv`: all declared demand candidates and both validation folds.',
            '- `wind_selection.json`: primary/seed/fold checks and the retained wind choice.',
            '- `frozen_selection.json`: choices and model hashes before test evaluation.',
            '- `assembled_candidate/`: separate loadable candidate checkpoints.',
            '- `candidate_test_metrics.csv`: MAE/RMSE/R2 and percentage metrics with masks/counts.',
            '- `comparison_vs_v1_and_reference.csv`: full target metrics and measured changes.',
            '- `summary.json`: status and verified one-hour example.']
    (run/'comparison_report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main(smoke=False):
    design = json.loads(DESIGN.read_text()); design_hash = hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    run = DESIGN.parent/('smoke' if smoke else 'runs/preprocessing_v1')
    run.mkdir(parents=True, exist_ok=True)
    if (run/'summary.json').exists():
        print('Study already complete:', run/'summary.json'); return
    lock = run/'running.lock'
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    os.write(fd, str(os.getpid()).encode()); os.close(fd)
    try:
        code_paths=[PACKAGE/'gridmind_h1'/n for n in ['features.py','pipeline.py','train.py','adapters.py']]+[Path(__file__)]
        code_hashes={str(p.relative_to(PACKAGE)):hashlib.sha256(p.read_bytes()).hexdigest() for p in code_paths}
        provenance={'design_sha256':design_hash,'code_sha256':code_hashes,'reference_revision':design['reference_revision']}
        provenance_path=run/'study_provenance.json'
        if provenance_path.exists():
            assert json.loads(provenance_path.read_text())==provenance,'Study source changed; use a new run folder'
        else:write(provenance_path,provenance)
        source = PACKAGE.parent/'data/raw/ercot_2021_2024_hourly.csv'
        full = load_release(source); split = split_90(full.index)
        train = split[split.eq('train')].index; val = split[split.eq('validation')].index
        # Candidate code receives no rows at or after the frozen test start.
        frame = full.loc[full.index <= val[-1]].copy(); del full
        local_year = (frame.index-pd.Timedelta(hours=1)).tz_convert('America/Chicago').year
        eligible = frame.index[168:]
        fold_train = eligible[np.isin(local_year[168:], [2021, 2022])]
        fold_val = eligible[local_year[168:] == 2023]
        if smoke:
            train, val, fold_train, fold_val = train[:336], val[:24], fold_train[:336], fold_val[:24]
            config=design['demand_candidates'][3]
            d = fit_demand(frame, train, val, config, run/('demand_primary_'+config['id']), design_hash, True)
            w = fit_wind(frame, train, val, 'reference_numeric_only', 42, run/'wind_primary_reference_seed42', design_hash, True)
            baseline=json.loads((DEFAULT_BUNDLE/'manifest.json').read_text())
            bundle=assemble(run,baseline,config,'reference_numeric_only',{config['id']:d},design_hash)
            manifest=json.loads((bundle/'manifest.json').read_text())
            manifest.update(model_version='smoke-only-not-a-selected-candidate',smoke_only=True)
            write(bundle/'manifest.json',manifest)
            engine=H1Forecaster(bundle)
            replay=engine.predict_targets(frame,val)
            for kind,folder in [('demand',run/('demand_primary_'+config['id'])),('wind',run/'wind_primary_reference_seed42')]:
                expected=pd.read_csv(folder/'validation_predictions.csv',index_col=0).predict.to_numpy()
                np.testing.assert_allclose(replay[kind],expected,rtol=0,atol=.05)
            example=engine.forecast_next(frame.loc[frame.index<val[0]].iloc[-168:])
            for kind in ['demand','solar','wind','net_load']:
                np.testing.assert_allclose(example[kind+'_mw'],replay.iloc[0][kind],rtol=0,atol=.05)
            write(run/'summary.json', {'smoke_only': True, 'demand': d, 'wind': w, 'test_scored': False,
                                       'new_bundle_native_reload_and_history_replay_verified':True})
            print('Smoke adapters, serialization and inference passed; no test scored.',flush=True)
            return
        baseline = json.loads((DEFAULT_BUNDLE/'manifest.json').read_text())
        engine = H1Forecaster()
        base_pred = engine.predict_targets(frame, val)
        base_metrics = {k: metric(frame.loc[val, c], base_pred[k]) for k,c in
                        [('demand','total_load'),('wind','wind_generation'),('solar','solar_generation')]}
        base_pred.to_csv(run/'baseline_validation_predictions.csv', index_label='target_time_utc')
        write(run/'baseline_validation_metrics.json', base_metrics)
        del engine; gc.collect()
        primary = {'baseline': base_metrics['demand']}; folds = {}
        for config in design['demand_candidates']:
            if config['id'] != 'baseline':
                primary[config['id']] = fit_demand(frame, train, val, config, run/('demand_primary_'+config['id']), design_hash)
            folds[config['id']] = fit_demand(frame, fold_train, fold_val, config, run/('demand_2023_'+config['id']), design_hash)
        feasible = []
        for config in design['demand_candidates']:
            key = config['id']; a,b = primary[key],folds[key]
            feasible.append({'id':key,'primary_mae':a['mae_mw'],'primary_rmse':a['rmse_mw'],
                             'fold2023_mae':b['mae_mw'],'fold2023_rmse':b['rmse_mw'],
                             'eligible':key=='baseline' or (improvement(a,primary['baseline']) and
                                        b['mae_mw']<=folds['baseline']['mae_mw'] and b['rmse_mw']<=folds['baseline']['rmse_mw']),
                             'mean_fold_mae':(a['mae_mw']+b['mae_mw'])/2,
                             'pooled_fold_rmse':float(np.sqrt((a['rmse_mw']**2*len(val)+b['rmse_mw']**2*len(fold_val))/(len(val)+len(fold_val))))})
        pd.DataFrame(feasible).to_csv(run/'demand_validation_comparison.csv', index=False)
        picked = min([r for r in feasible if r['eligible']], key=lambda r:(r['mean_fold_mae'],r['pooled_fold_rmse']))
        demand_choice = next(c for c in design['demand_candidates'] if c['id']==picked['id'])
        write(run/'demand_selection.json', {'choice':demand_choice, 'criterion':'validation only', 'comparisons':feasible})
        print('Demand choice frozen:', demand_choice['id'], flush=True)
        wind_primary = fit_wind(frame, train, val, 'reference_numeric_only',42,run/'wind_primary_reference_seed42',design_hash)
        wind_choice = 'baseline'; wind_checks = {'primary_reference_seed42':wind_primary,'baseline_primary':base_metrics['wind']}
        if improvement(wind_primary, base_metrics['wind']):
            seed7 = fit_wind(frame,train,val,'reference_numeric_only',7,run/'wind_primary_reference_seed7',design_hash)
            wind_checks['primary_reference_seed7'] = seed7
            if improvement(seed7, base_metrics['wind']):
                old_fold = fit_wind(frame,fold_train,fold_val,'baseline',42,run/'wind_2023_baseline_seed42',design_hash)
                new_fold = fit_wind(frame,fold_train,fold_val,'reference_numeric_only',42,run/'wind_2023_reference_seed42',design_hash)
                wind_checks.update(baseline_2023=old_fold,reference_2023=new_fold)
                if improvement(new_fold, old_fold):
                    wind_choice = 'reference_numeric_only'
        write(run/'wind_selection.json', {'choice':wind_choice,'criterion':'validation only','checks':wind_checks})
        bundle = assemble(run, baseline, demand_choice, wind_choice, primary, design_hash)
        candidate_manifest = json.loads((bundle/'manifest.json').read_text())
        freeze = {'demand':demand_choice,'wind':wind_choice,'solar':'frozen v1',
                  'selection_data':'development/validation only', 'test_scored_before_freeze':False,
                  'bundle_sha256':candidate_manifest['files_sha256'],'design_sha256':design_hash}
        write(run/'frozen_selection.json', freeze)
        # Test is scored only now, once selections and asset fingerprints are fixed.
        final_frame = load_release(source); test = split[split.eq('test')].index
        engine = H1Forecaster(bundle)
        pred = engine.predict_targets(final_frame,test)
        measured = metric_table(pred,final_frame)
        pred.to_csv(run/'candidate_test_predictions.csv',index_label='target_time_utc')
        measured.to_csv(run/'candidate_test_metrics.csv',index=False)
        example = engine.forecast_next(final_frame.loc[final_frame.index < test[0]].iloc[-168:])
        for k in ['demand','solar','wind','net_load']:
            np.testing.assert_allclose(example[k+'_mw'],pred.loc[test[0],k],rtol=0,atol=.05)
        for name,digest in baseline['files_sha256'].items():
            assert hashlib.sha256((DEFAULT_BUNDLE/name).read_bytes()).hexdigest()==digest
        assert candidate_manifest['files_sha256']['solar.keras']==baseline['files_sha256']['solar.keras']
        summary={'status':'completed','demand':demand_choice,'wind':wind_choice,'solar':'frozen v1',
                 'selection':'validation-only; historical test used after freeze for descriptive reporting',
                 'test_metrics':measured.to_dict('records'),'example':example,'baseline_unchanged':True,
                 'independent_future_evidence':False}
        write(run/'summary.json',summary)
        write_report(run,summary,final_frame,test)
        print('Study complete:',run/'summary.json',flush=True)
        print(measured.to_string(index=False),flush=True)
    finally:
        lock.unlink(missing_ok=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--smoke',action='store_true')
    main(parser.parse_args().smoke)
