"""Wind-only, validation-selected target/feature study from the frozen H1 v3."""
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

PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE))
from gridmind_h1.features import calendar, scores
from gridmind_h1.pipeline import H1Forecaster, configure_tensorflow, load_release, metric_table, split_90
from gridmind_h1.train import ARTIFACT_FILES, complete_manifest
from gridmind_h1.wind_adapters import wind_numeric, wind_candidate_features, wind_target, decode_wind
from run_preprocessing_study import write, metric, completed, fit_wind

DESIGN=Path(__file__).with_name('wind_history_study_design.json')
CHECKPOINT=PACKAGE/'gridmind_h1/models/h1-v3-wind'


def fit_candidate(frame,train,val,config,seed,directory,design_hash,smoke=False):
    if old:=completed(directory,design_hash):
        return old
    directory.mkdir(parents=True)
    write(directory/'run.json',{'status':'running','design_sha256':design_hash,'test_scored':False})
    tf=configure_tensorflow();tf.keras.backend.clear_session();tf.keras.utils.set_random_seed(seed)
    tf.config.experimental.enable_op_determinism()
    numeric=wind_numeric(frame,config['features'])
    training_rows=frame.index<=train[-1]
    target=wind_target(frame,config['target'])
    sc={'numeric_scaler':StandardScaler().fit(numeric.loc[training_rows].dropna()),
        'y_scaler':StandardScaler().fit(target.loc[train].to_numpy()[:,None]),
        'calendar_columns':list(calendar(frame.index[training_rows]).loc[:,lambda x:x.any()].columns),
        'feature_mode':config['features'],'target_mode':config['target'],'pre_scaled_inputs':True}
    flat=wind_candidate_features(frame,sc);channels=flat.shape[1]//24;sc['channels']=channels
    xt,xv=[flat.loc[i].to_numpy().reshape(-1,24,channels).astype('float32') for i in [train,val]]
    yt,yv=[sc['y_scaler'].transform(target.loc[i].to_numpy()[:,None]).astype('float32') for i in [train,val]]
    assert all(np.isfinite(x).all() for x in [xt,xv,yt,yv])
    u=config['units'];keras=tf.keras
    model=keras.Sequential([keras.layers.Input((24,channels)),keras.layers.LSTM(u[0],return_sequences=True),
                            keras.layers.Dropout(config['dropout']),keras.layers.LSTM(u[1]),keras.layers.Dense(u[2],activation='relu'),
                            keras.layers.Dropout(config['dropout']),keras.layers.Dense(1)])
    loss=keras.losses.MeanSquaredError() if config['loss']=='mse' else keras.losses.Huber(delta=config['huber_delta'])
    model.compile(optimizer=keras.optimizers.Adam(config['learning_rate']),loss=loss)
    joblib.dump(sc,directory/'wind_scalers.joblib')
    callbacks=[keras.callbacks.EarlyStopping(monitor='val_loss',patience=10,restore_best_weights=True),
               keras.callbacks.ReduceLROnPlateau(monitor='val_loss',factor=.5,patience=4,min_lr=1e-6),
               keras.callbacks.ModelCheckpoint(directory/'best.keras',monitor='val_loss',save_best_only=True)]
    history=model.fit(xt,yt,validation_data=(xv,yv),epochs=1 if smoke else 100,batch_size=64,shuffle=False,
                      callbacks=callbacks,verbose=2)
    scaled=model.predict(xv,batch_size=256,verbose=0)
    raw=sc['y_scaler'].inverse_transform(scaled).ravel()
    pred=np.clip(decode_wind(raw,frame,val,config['target']),0,1.05*frame.wind_installed.shift(1).loc[val])
    model.save(directory/'wind.keras')
    loaded=keras.models.load_model(directory/'wind.keras',compile=False)
    np.testing.assert_allclose(scaled,loaded.predict(xv,batch_size=256,verbose=0),rtol=1e-5,atol=1e-6)
    pd.DataFrame(history.history).to_csv(directory/'history.csv',index=False)
    pd.DataFrame({'actual':frame.loc[val,'wind_generation'],'predict':pred},index=val).to_csv(directory/'validation_predictions.csv')
    result={'status':'completed','design_sha256':design_hash,'config':config,'seed':seed,'features':list(flat.columns),
            'train_n':len(train),'validation_n':len(val),'best_epoch':int(np.argmin(history.history['val_loss'])),
            'test_scored':False,**metric(frame.loc[val,'wind_generation'],pred)}
    write(directory/'run.json',result)
    del model,loaded;tf.keras.backend.clear_session();gc.collect()
    print('Wind candidate complete:',directory.name,result['mae_mw'],result['rmse_mw'],flush=True)
    return result


def passes(a,b):
    return a['mae_mw']<=.995*b['mae_mw'] and a['rmse_mw']<=b['rmse_mw']


def assemble(run,choice,primary,checkpoint_manifest):
    out=run/'assembled_candidate'
    if out.exists():return out
    out.mkdir()
    for name in ARTIFACT_FILES:shutil.copy2(CHECKPOINT/name,out/name)
    manifest=json.loads(json.dumps(checkpoint_manifest))
    manifest.update(model_version='h1-v4-wind-history-candidate' if choice else checkpoint_manifest['model_version'],wind_study_choice=choice['id'] if choice else 'baseline',
                    checkpoint_tag='h1-v3-wind-checkpoint',selected_on='chronological validation folds and seed guard')
    if choice:
        source=run/('primary_'+choice['id']+'_seed42')
        for name in ['wind.keras','wind_scalers.joblib']:shutil.copy2(source/name,out/name)
        manifest['features']['wind']=primary[choice['id']]['features']
        manifest['feature_modes']['wind']=choice['features'];manifest['target_modes']['wind']=choice['target']
    complete_manifest(out,manifest)
    return out


def report(run,summary,frame):
    test=split_90(frame.index);index=test[test.eq('test')].index
    base=pd.read_csv(PACKAGE/'results/v3-wind/candidate_test_predictions.csv',index_col=0,parse_dates=True)
    bm=metric_table(base[['demand','solar','wind','net_load']],frame).set_index('target')
    cm=pd.DataFrame(summary['test_metrics']).set_index('target')
    ref=pd.read_csv(PACKAGE/'results/baseline/reference_comparison.csv').set_index('target')
    rows=[]
    for k in ['demand','solar','wind','net_load']:
        b,c,r=bm.loc[k],cm.loc[k],ref.loc[k]
        rows.append({'target':k,'v3_mae_mw':float(b.mae_mw),'candidate_mae_mw':float(c.mae_mw),'reference_mae_mw':float(r.reference_mae_mw),
                     'v3_rmse_mw':float(b.rmse_mw),'candidate_rmse_mw':float(c.rmse_mw),'reference_rmse_mw':float(r.reference_rmse_mw),
                     'v3_r2':float(b.r2),'candidate_r2':float(c.r2),'reference_r2':float(r.reference_r2)})
    pd.DataFrame(rows).to_csv(run/'comparison_vs_v3_and_reference.csv',index=False)
    lines=['# H1 wind-only longer-history and variability study','',
           'Recoverable input checkpoint: h1-v3-wind-checkpoint, commit 32f05c2. Demand, solar and their preprocessing stayed frozen.','',
           f"Validation-selected wind choice: {summary['wind_choice']}.",'',
           'Three candidates tested longer CF lags, rolling variability and their combination, holding the v3 LSTM architecture, optimizer and target fixed. '
           'Acceptance required the declared primary validation, 2023-fold and second-seed guards. No test score selected the configuration.','',
           '| Output | V3 MAE | Candidate MAE | Reference MAE | V3 RMSE | Candidate RMSE | Reference RMSE |',
           '|---|---:|---:|---:|---:|---:|---:|']
    for r in rows:lines.append('| '+r['target']+' | '+' | '.join(f"{r[c]:.2f}" for c in ['v3_mae_mw','candidate_mae_mw','reference_mae_mw','v3_rmse_mw','candidate_rmse_mw','reference_rmse_mw'])+' |')
    n=cm.loc['net_load']
    lines+=['',f"Net-load MAPE {n.mape_percent:.6f}%, RMSPE {n.rmspe_percent:.6f}%, R2 {n.r2:.6f}.",'',
            'These are retrospective results on the already-inspected full 1,754-hour historical test. '
            'The reference scores were recalculated from authors\' released predictions on matching timestamps. '
            'Do not reselect after seeing this report. New later data is required for independent confirmation.','',
            'The candidate is a separate artifact. V3 checkpoints and main remain unchanged. '
            'No production-readiness or universal-superiority claim follows from this study.']
    (run/'comparison_report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def main(smoke=False,baseline_2023_predictions=None):
    design=json.loads(DESIGN.read_text());dh=hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    run=DESIGN.parent/('smoke_wind_history' if smoke else 'runs/wind_history_v1');run.mkdir(parents=True,exist_ok=True)
    if (run/'summary.json').exists():print('Already completed:',run/'summary.json');return
    lock=run/'running.lock';fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY);os.write(fd,str(os.getpid()).encode());os.close(fd)
    try:
        tracked=[Path(__file__),PACKAGE/'tuning/run_preprocessing_study.py']+[PACKAGE/'gridmind_h1'/n for n in ['features.py','adapters.py','wind_adapters.py','pipeline.py','train.py']]
        provenance={'design_sha256':dh,'code_sha256':{str(p.relative_to(PACKAGE)):hashlib.sha256(p.read_bytes()).hexdigest() for p in tracked}}
        pp=run/'study_provenance.json'
        if pp.exists():assert json.loads(pp.read_text())==provenance,'Study source changed; use a new run folder'
        else:write(pp,provenance)
        source=PACKAGE.parent/'data/raw/ercot_2021_2024_hourly.csv'
        full=load_release(source);split=split_90(full.index)
        train=split[split.eq('train')].index;val=split[split.eq('validation')].index
        frame=full.loc[full.index<=val[-1]].copy();del full
        year=(frame.index-pd.Timedelta(hours=1)).tz_convert('America/Chicago').year
        eligible=frame.index[168:];ft=eligible[np.isin(year[168:],[2021,2022])];fv=eligible[year[168:]==2023]
        manifest=json.loads((CHECKPOINT/'manifest.json').read_text())
        if smoke:
            train,val=train[:336],val[:24];config=design['candidates'][2]
            r=fit_candidate(frame,train,val,config,42,run/('primary_'+config['id']+'_seed42'),dh,True)
            bundle=assemble(run,config,{config['id']:r},manifest)
            mm=json.loads((bundle/'manifest.json').read_text());mm.update(smoke_only=True,model_version='smoke-wind-only-not-selected');write(bundle/'manifest.json',mm)
            e=H1Forecaster(bundle);pred=e.predict_targets(frame,val)
            stored=pd.read_csv(run/('primary_'+config['id']+'_seed42')/'validation_predictions.csv',index_col=0)
            np.testing.assert_allclose(pred.wind,stored.predict,rtol=0,atol=.05)
            one=e.forecast_next(frame.loc[frame.index<val[0]].iloc[-168:])
            for k in pred.columns:np.testing.assert_allclose(one[k+'_mw'],pred.iloc[0][k],rtol=0,atol=.05)
            write(run/'summary.json',{'smoke_only':True,'test_scored':False,'serialization_and_inference_verified':True})
            print('Wind smoke passed; no test evaluated.',flush=True);return
        engine=H1Forecaster(CHECKPOINT);bp=engine.predict_targets(frame,val)
        baseline=metric(frame.loc[val,'wind_generation'],bp.wind)
        bp.to_csv(run/'checkpoint_validation_predictions.csv',index_label='target_time_utc')
        write(run/'baseline_primary.json',baseline);del engine;gc.collect()
        primary={}
        for config in design['candidates']:
            primary[config['id']]=fit_candidate(frame,train,val,config,42,run/('primary_'+config['id']+'_seed42'),dh)
        pd.DataFrame([{'id':c['id'],'mae_mw':primary[c['id']]['mae_mw'],'rmse_mw':primary[c['id']]['rmse_mw'],
                       'passes_primary':passes(primary[c['id']],baseline)} for c in design['candidates']]).to_csv(run/'primary_validation_comparison.csv',index=False)
        shortlist=sorted([c for c in design['candidates'] if passes(primary[c['id']],baseline)],key=lambda c:(primary[c['id']]['mae_mw'],primary[c['id']]['rmse_mw']))[:2]
        comparisons=[];eligible_choices=[];base_fold=None
        if shortlist:
            if baseline_2023_predictions:
                path=Path(baseline_2023_predictions)
                assert hashlib.sha256(path.read_text().encode()).hexdigest()==design['baseline_fold_prediction_sha256']
                metadata=path.with_name('fold2023_run.json')
                assert hashlib.sha256(metadata.read_text().encode()).hexdigest()==design['baseline_fold_metadata_sha256']
                a=pd.read_csv(path,index_col=0,parse_dates=True)
                pd.testing.assert_index_equal(a.index,fv,check_names=False)
                np.testing.assert_allclose(a.actual,frame.loc[fv,'wind_generation'],rtol=0,atol=1e-6)
                info=json.loads(metadata.read_text())
                assert info['status']=='completed' and info['config']['id']=='cf_delta_small' and info['seed']==42 and info['train_n']==len(ft)
                base_fold=metric(a.actual,a.predict)
                for k in ['mae_mw','rmse_mw']:np.testing.assert_allclose(base_fold[k],info[k],rtol=0,atol=1e-6)
                write(run/'baseline_2023_reuse.json',{'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'metrics':base_fold})
            else:
                raise ValueError('This study requires the archived v3 baseline fold predictions')
        for config in shortlist:
            f=fit_candidate(frame,ft,fv,config,42,run/('fold2023_'+config['id']+'_seed42'),dh)
            ok=passes(f,base_fold)
            comparison={'id':config['id'],'primary_mae_mw':primary[config['id']]['mae_mw'],'primary_rmse_mw':primary[config['id']]['rmse_mw'],
                        'fold2023_mae_mw':f['mae_mw'],'fold2023_rmse_mw':f['rmse_mw'],'passes_fold':ok,
                        'mean_fold_mae':(primary[config['id']]['mae_mw']+f['mae_mw'])/2,
                        'pooled_fold_rmse':float(np.sqrt((primary[config['id']]['rmse_mw']**2*len(val)+f['rmse_mw']**2*len(fv))/(len(val)+len(fv))))}
            comparisons.append(comparison)
            if ok:eligible_choices.append((config,comparison))
        if comparisons:pd.DataFrame(comparisons).to_csv(run/'two_fold_validation_comparison.csv',index=False)
        choice=None;seed_checks=[]
        for config,c in sorted(eligible_choices,key=lambda pair:(pair[1]['mean_fold_mae'],pair[1]['pooled_fold_rmse'])):
            seven=fit_candidate(frame,train,val,config,7,run/('primary_'+config['id']+'_seed7'),dh)
            ok=passes(seven,baseline);seed_checks.append({'id':config['id'],'seed7_mae_mw':seven['mae_mw'],'seed7_rmse_mw':seven['rmse_mw'],'passes':ok})
            if ok:choice=config;break
        write(run/'validation_selection.json',{'choice':choice,'primary_baseline':baseline,'baseline_2023':base_fold,
                                               'shortlist':[c['id'] for c in shortlist],'two_fold_checks':comparisons,'seed_checks':seed_checks})
        bundle=assemble(run,choice,primary,manifest);candidate=json.loads((bundle/'manifest.json').read_text())
        for name in ['demand.json','solar.keras','solar_scalers.joblib']:
            assert candidate['files_sha256'][name]==manifest['files_sha256'][name]
        write(run/'frozen_selection.json',{'wind_choice':choice,'selection_data':'validation only','test_scored_before_freeze':False,
                                           'bundle_sha256':candidate['files_sha256'],'checkpoint_tag':design['checkpoint_tag'],'design_sha256':dh})
        final_frame=load_release(source);test=split[split.eq('test')].index
        engine=H1Forecaster(bundle);pred=engine.predict_targets(final_frame,test);metrics=metric_table(pred,final_frame)
        old=pd.read_csv(PACKAGE/'results/v3-wind/candidate_test_predictions.csv',index_col=0,parse_dates=True)
        for k in ['demand','solar']:np.testing.assert_allclose(pred[k],old[k],rtol=0,atol=.01)
        pred.to_csv(run/'candidate_test_predictions.csv',index_label='target_time_utc');metrics.to_csv(run/'candidate_test_metrics.csv',index=False)
        example=engine.forecast_next(final_frame.loc[final_frame.index<test[0]].iloc[-168:])
        for k in pred.columns:np.testing.assert_allclose(example[k+'_mw'],pred.iloc[0][k],rtol=0,atol=.05)
        for name,digest in manifest['files_sha256'].items():assert hashlib.sha256((CHECKPOINT/name).read_bytes()).hexdigest()==digest
        summary={'status':'completed','wind_choice':choice['id'] if choice else 'baseline','checkpoint_unchanged':True,
                 'demand_solar_unchanged':True,'test_metrics':metrics.to_dict('records'),'example':example,
                 'independent_future_evidence':False,'selection':'validation-only folds and seed guard; no reselection from test'}
        report(run,summary,final_frame);write(run/'summary.json',summary)
        print('Wind study completed:',run/'summary.json',flush=True);print(metrics.to_string(index=False),flush=True)
    finally:lock.unlink(missing_ok=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--smoke',action='store_true')
    parser.add_argument('--baseline-2023-predictions',type=Path,default=PACKAGE/'results/v3-wind/fold2023_validation_predictions.csv')
    args=parser.parse_args();main(args.smoke,args.baseline_2023_predictions)
