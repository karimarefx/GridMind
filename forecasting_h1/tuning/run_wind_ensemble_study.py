"""Fixed-seed mean ensemble; validation guards precede any historical test replay."""
import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import numpy as np
import pandas as pd

PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE))
from gridmind_h1.pipeline import load_release,split_90,metric_table,H1Forecaster,configure_tensorflow
from gridmind_h1.features import scores
from gridmind_h1.wind_ensemble import H1WindEnsemble,mean_wind_members
from gridmind_h1.train import ARTIFACT_FILES,complete_manifest
from run_wind_study import fit_candidate

DESIGN=Path(__file__).with_name('wind_ensemble_study_design.json')
CHECKPOINT=PACKAGE/'gridmind_h1/models/h1-v3-wind'


def write(path,data):path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def passes(result,baseline):
    return result['mae_mw']<=.995*baseline['mae_mw'] and result['rmse_mw']<=baseline['rmse_mw']


def recorded(path,index,actual,column='predict'):
    data=pd.read_csv(path,index_col=0,parse_dates=True)
    pd.testing.assert_index_equal(data.index,index,check_names=False)
    if 'actual' in data:np.testing.assert_allclose(data.actual,actual,rtol=0,atol=1e-6)
    assert np.isfinite(data[column]).all()
    return data[column].to_numpy()


def verify_checkpoint(manifest):
    for name,expected in manifest['files_sha256'].items():
        assert hashlib.sha256((CHECKPOINT/name).read_bytes()).hexdigest()==expected


def assemble(run,primary19,manifest,smoke=False):
    bundle=run/'assembled_candidate';bundle.mkdir()
    for name in ARTIFACT_FILES:shutil.copy2(CHECKPOINT/name,bundle/name)
    members=[{'seed':42,'model':'wind.keras','scaler':'wind_scalers.joblib'}]
    extras=[]
    for seed,source in [(7,PACKAGE/'tuning/ensemble_inputs/primary_seed7'),(19,primary19)]:
        model=f'wind_seed{seed}.keras';scaler=f'wind_seed{seed}_scalers.joblib'
        shutil.copy2(source/'wind.keras',bundle/model);shutil.copy2(source/'wind_scalers.joblib',bundle/scaler)
        extras.extend([model,scaler]);members.append({'seed':seed,'model':model,'scaler':scaler})
    m=json.loads(json.dumps(manifest))
    m.update(model_version='h1-v4-wind-seed-ensemble' if not smoke else 'smoke-only-wind-ensemble',wind_ensemble=members,
             aggregation='Equal mean of three individually clipped MW predictions',smoke_only=smoke,checkpoint_tag='h1-v3-wind-checkpoint')
    complete_manifest(bundle,m)
    for name in extras:m['files_sha256'][name]=hashlib.sha256((bundle/name).read_bytes()).hexdigest()
    write(bundle/'manifest.json',m)
    for name in ['demand.json','solar.keras','solar_scalers.joblib']:
        assert m['files_sha256'][name]==manifest['files_sha256'][name]
    return bundle,m


def main(smoke=False):
    d=json.loads(DESIGN.read_text());dh=hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    run=DESIGN.parent/('smoke_wind_ensemble' if smoke else 'runs/wind_ensemble_v1')
    run.mkdir(parents=True,exist_ok=False);lock=run/'running.lock';lock.write_text(str(os.getpid()))
    try:
        manifest=json.loads((CHECKPOINT/'manifest.json').read_text());verify_checkpoint(manifest)
        for name,expected in d['inputs'].items():
            f=PACKAGE/name;value=f.read_bytes() if f.suffix in ['.keras','.joblib'] else f.read_text().encode()
            assert hashlib.sha256(value).hexdigest()==expected
        sources=[Path(__file__),DESIGN.parent/'run_wind_study.py',DESIGN.parent/'run_preprocessing_study.py']+[PACKAGE/'gridmind_h1'/name for name in ['wind_ensemble.py','wind_adapters.py','pipeline.py','features.py','train.py']]
        write(run/'study_provenance.json',{'design_sha256':dh,'code_sha256':{str(f.relative_to(PACKAGE)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sources},'checkpoint_assets':manifest['files_sha256']})
        source=PACKAGE.parent/'data/raw/ercot_2021_2024_hourly.csv';full=load_release(source);split=split_90(full.index)
        train=split[split.eq('train')].index;val=split[split.eq('validation')].index
        frame=full.loc[:val[-1]].copy();del full
        raw7=json.loads((PACKAGE/'tuning/ensemble_inputs/primary_seed7/run.json').read_text())
        assert raw7['status']=='completed' and raw7['seed']==7 and raw7['config']==d['config'] and raw7['train_n']==len(train) and raw7['validation_n']==len(val)
        if smoke:
            small=val[:24]
            fit_candidate(frame,train[:336],small,d['config'],19,run/'primary_seed19',dh,True)
            bundle,m=assemble(run,run/'primary_seed19',manifest,True)
            engine=H1WindEnsemble(bundle);pred=engine.predict_targets(frame,small)
            p42=pd.read_csv(PACKAGE/'results/v3-wind/validation_predictions.csv',index_col=0,parse_dates=True).loc[small,'wind']
            p7=pd.read_csv(PACKAGE/'tuning/ensemble_inputs/primary_seed7/validation_predictions.csv',index_col=0,parse_dates=True).loc[small,'predict']
            p19=pd.read_csv(run/'primary_seed19/validation_predictions.csv',index_col=0).predict
            np.testing.assert_allclose(pred.wind,mean_wind_members([p42,p7,p19]),rtol=0,atol=.05)
            one=engine.forecast_next(frame.loc[frame.index<small[0]].iloc[-168:])
            for kind in pred.columns:np.testing.assert_allclose(one[kind+'_mw'],pred.iloc[0][kind],rtol=0,atol=.05)
            try:H1Forecaster(bundle)
            except ValueError as e:assert 'H1WindEnsemble' in str(e)
            else:raise AssertionError('Single-model loader silently accepted an ensemble')
            write(run/'summary.json',{'smoke_only':True,'test_scored':False,'member_mean_reload_and_inference_verified':True})
            print('Ensemble smoke passed; no test evaluated.',flush=True);return
        # Primary seed42 and seed7 are verified prior fits of exactly this configuration.
        a=frame.loc[val,'wind_generation']
        p42=recorded(PACKAGE/'results/v3-wind/validation_predictions.csv',val,a,'wind')
        p7=recorded(PACKAGE/'tuning/ensemble_inputs/primary_seed7/validation_predictions.csv',val,a)
        fit_candidate(frame,train,val,d['config'],19,run/'primary_seed19',dh)
        p19=recorded(run/'primary_seed19/validation_predictions.csv',val,a)
        primary_mean=mean_wind_members([p42,p7,p19]);baseline=scores(a,p42);primary=scores(a,primary_mean)
        pd.DataFrame({'actual':a,'seed42':p42,'seed7':p7,'seed19':p19,'ensemble':primary_mean},index=val).to_csv(run/'primary_validation_predictions.csv')
        year=(frame.index-pd.Timedelta(hours=1)).tz_convert('America/Chicago').year
        eligible=frame.index[168:];ft=eligible[np.isin(year[168:],[2021,2022])];fv=eligible[year[168:]==2023]
        info=json.loads((PACKAGE/'results/v3-wind/fold2023_run.json').read_text())
        assert info['status']=='completed' and info['seed']==42 and info['config']==d['config'] and info['train_n']==len(ft)
        fold_mean_metrics=None;baseline_fold=None;passed=False
        # A failed primary guard ends the trial without spending more training time.
        if passes(primary,baseline):
            fa=frame.loc[fv,'wind_generation'];f42=recorded(PACKAGE/'results/v3-wind/fold2023_validation_predictions.csv',fv,fa)
            baseline_fold=scores(fa,f42)
            for key in ['mae_mw','rmse_mw']:np.testing.assert_allclose(baseline_fold[key],info[key],rtol=0,atol=1e-6)
            fold_predictions=[f42]
            for seed in [7,19]:
                out=run/f'fold2023_seed{seed}';fit_candidate(frame,ft,fv,d['config'],seed,out,dh)
                fold_predictions.append(recorded(out/'validation_predictions.csv',fv,fa))
            mean=mean_wind_members(fold_predictions);fold_mean_metrics=scores(fa,mean)
            pd.DataFrame({'actual':fa,'seed42':fold_predictions[0],'seed7':fold_predictions[1],'seed19':fold_predictions[2],'ensemble':mean},index=fv).to_csv(run/'fold2023_validation_predictions.csv')
            passed=passes(fold_mean_metrics,baseline_fold)
        selection={'seeds':d['seeds'],'weights':d['weights'],'primary_baseline':baseline,'primary_ensemble':primary,'passes_primary':passes(primary,baseline),
                   'fold2023_baseline':baseline_fold,'fold2023_ensemble':fold_mean_metrics,'passes_both':passed,'test_scored_before_freeze':False,'checkpoint_tag':d['checkpoint_tag']}
        write(run/'validation_selection.json',selection)
        summary={'status':'completed','wind_choice':'fixed_three_seed_ensemble' if passed else 'retain_v3','checkpoint_unchanged':True,
                 'demand_solar_unchanged':True,'validation':selection,'test_scored':False}
        if passed:
            bundle,m=assemble(run,run/'primary_seed19',manifest)
            write(run/'frozen_selection.json',{**selection,'bundle_sha256':m['files_sha256']})
            # Only now load and replay the full historical test, with no reselection.
            frame=load_release(source);test=split[split.eq('test')].index
            tf=configure_tensorflow();tf.keras.backend.clear_session();gc.collect()
            engine=H1WindEnsemble(bundle);pred=engine.predict_targets(frame,test)
            old=pd.read_csv(PACKAGE/'results/v3-wind/candidate_test_predictions.csv',index_col=0,parse_dates=True)
            for kind in ['demand','solar']:np.testing.assert_allclose(pred[kind],old[kind],rtol=0,atol=.01)
            one=engine.forecast_next(frame.loc[frame.index<test[0]].iloc[-168:])
            for kind in pred.columns:np.testing.assert_allclose(one[kind+'_mw'],pred.iloc[0][kind],rtol=0,atol=.05)
            metrics=metric_table(pred,frame);metrics.to_csv(run/'candidate_test_metrics.csv',index=False)
            pred.to_csv(run/'candidate_test_predictions.csv',index_label='target_time_utc')
            summary.update(test_scored=True,test_metrics=metrics.to_dict('records'),independent_future_evidence=False)
            reference=pd.read_csv(PACKAGE/'results/baseline/reference_comparison.csv').set_index('target')
            bm=metric_table(old[['demand','solar','wind','net_load']],frame).set_index('target')
            comparison=[]
            for row in metrics.to_dict('records'):
                k=row['target'];comparison.append({'target':k,'v3_mae_mw':float(bm.loc[k,'mae_mw']),'ensemble_mae_mw':row['mae_mw'],'reference_mae_mw':float(reference.loc[k,'reference_mae_mw']),
                    'v3_rmse_mw':float(bm.loc[k,'rmse_mw']),'ensemble_rmse_mw':row['rmse_mw'],'reference_rmse_mw':float(reference.loc[k,'reference_rmse_mw']),'ensemble_r2':row['r2']})
            pd.DataFrame(comparison).to_csv(run/'comparison_vs_v3_and_reference.csv',index=False)
        else:write(run/'frozen_selection.json',selection)
        verify_checkpoint(manifest);write(run/'summary.json',summary)
        print(json.dumps(summary,indent=2),flush=True)
    finally:lock.unlink(missing_ok=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--smoke',action='store_true');args=parser.parse_args();main(args.smoke)
