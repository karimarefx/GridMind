"""Validation-only screening of wind CF-change XGBoost; never overwrite v3."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import sys
import numpy as np
import pandas as pd
from xgboost import XGBRegressor

PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE))
from gridmind_h1.pipeline import load_release,split_90
from gridmind_h1.features import scores
from gridmind_h1.wind_adapters import wind_target,decode_wind
from gridmind_h1.wind_tree_features import wind_tree_features

DESIGN=Path(__file__).with_name('wind_tree_study_design.json')


def write(path,data):
    path.write_text(json.dumps(data,indent=2)+'\n',encoding='utf-8')


def passes(result,baseline):
    return result['mae_mw']<=.995*baseline['mae_mw'] and result['rmse_mw']<=baseline['rmse_mw']


def fit(frame,x,target,train,val,config,seed,run,design,design_hash,smoke=False):
    out=run/(config['id']+f'_seed{seed}');out.mkdir()
    params=dict(design['common'])
    if smoke:params.update(n_estimators=5,early_stopping_rounds=2)
    model=XGBRegressor(**params,max_depth=config['max_depth'],objective=config['objective'],random_state=seed)
    model.fit(x.loc[train],target.loc[train],eval_set=[(x.loc[val],target.loc[val])],verbose=False)
    raw=model.predict(x.loc[val]);pred=np.clip(decode_wind(raw,frame,val,'cf_delta_last'),0,1.05*frame.wind_installed.shift(1).loc[val])
    model.save_model(out/'wind.json')
    loaded=XGBRegressor();loaded.load_model(out/'wind.json')
    np.testing.assert_allclose(raw,loaded.predict(x.loc[val]),rtol=0,atol=1e-7)
    pd.DataFrame({'actual':frame.loc[val,'wind_generation'],'predict':pred},index=val).to_csv(out/'validation_predictions.csv')
    result={'config':config,'seed':seed,'status':'completed','design_sha256':design_hash,'train_n':len(train),'validation_n':len(val),'best_iteration':int(model.best_iteration),'test_scored':False,**scores(frame.loc[val,'wind_generation'],pred)}
    write(out/'run.json',result)
    print(out.name,result['mae_mw'],result['rmse_mw'],flush=True)
    return result


def main(smoke=False):
    d=json.loads(DESIGN.read_text());dh=hashlib.sha256(DESIGN.read_bytes()).hexdigest()
    run=DESIGN.parent/('smoke_wind_tree' if smoke else 'runs/wind_tree_v1')
    # A new run folder is required; never overwrite a partial or completed study.
    run.mkdir(parents=True,exist_ok=False)
    lock=run/'running.lock';lock.write_text(str(os.getpid()))
    try:
        tracked=[Path(__file__),PACKAGE/'gridmind_h1/wind_tree_features.py',PACKAGE/'gridmind_h1/wind_adapters.py',PACKAGE/'gridmind_h1/pipeline.py',PACKAGE/'gridmind_h1/features.py']
        checkpoint=PACKAGE/'gridmind_h1/models/h1-v3-wind'
        manifest=json.loads((checkpoint/'manifest.json').read_text())
        for name,expected in manifest['files_sha256'].items():assert hashlib.sha256((checkpoint/name).read_bytes()).hexdigest()==expected
        write(run/'study_provenance.json',{'design_sha256':dh,'code_sha256':{str(f.relative_to(PACKAGE)):hashlib.sha256(f.read_bytes()).hexdigest() for f in tracked},'checkpoint_assets':manifest['files_sha256']})
        full=load_release(PACKAGE.parent/'data/raw/ercot_2021_2024_hourly.csv');split=split_90(full.index)
        train=split[split.eq('train')].index;val=split[split.eq('validation')].index
        frame=full.loc[:val[-1]].copy();del full
        x=wind_tree_features(frame);target=wind_target(frame,'cf_delta_last')
        assert np.isfinite(x.loc[train.union(val)]).all().all()
        write(run/'feature_schema.json',list(x.columns))
        if smoke:
            for config in d['candidates']:
                fit(frame,x,target,train[:336],val[:24],config,42,run,d,dh,True)
            write(run/'summary.json',{'status':'completed','smoke_only':True,'test_scored':False})
            return
        year=(frame.index-pd.Timedelta(hours=1)).tz_convert('America/Chicago').year
        eligible=frame.index[168:];ft=eligible[np.isin(year[168:],[2021,2022])];fv=eligible[year[168:]==2023]
        baseline_path=PACKAGE/'results/v3-wind'
        for key,name in [('primary_baseline_sha256','validation_predictions.csv'),('fold_baseline_sha256','fold2023_validation_predictions.csv'),('fold_metadata_sha256','fold2023_run.json')]:
            assert hashlib.sha256((baseline_path/name).read_text().encode()).hexdigest()==d[key]
        bp=pd.read_csv(baseline_path/'validation_predictions.csv',index_col=0,parse_dates=True)
        pd.testing.assert_index_equal(bp.index,val,check_names=False)
        baseline=scores(frame.loc[val,'wind_generation'],bp.wind)
        bf=pd.read_csv(baseline_path/'fold2023_validation_predictions.csv',index_col=0,parse_dates=True)
        pd.testing.assert_index_equal(bf.index,fv,check_names=False)
        np.testing.assert_allclose(bf.actual,frame.loc[fv,'wind_generation'],rtol=0,atol=1e-6)
        info=json.loads((baseline_path/'fold2023_run.json').read_text())
        assert info['status']=='completed' and info['config']['id']=='cf_delta_small' and info['seed']==42 and info['train_n']==len(ft)
        baseline_fold=scores(bf.actual,bf.predict)
        for k in ['mae_mw','rmse_mw']:np.testing.assert_allclose(baseline_fold[k],info[k],rtol=0,atol=1e-6)
        write(run/'baselines.json',{'primary':baseline,'fold2023':baseline_fold})
        primary={c['id']:fit(frame,x,target,train,val,c,42,run,d,dh) for c in d['candidates']}
        rows=[{'id':c['id'],'mae_mw':primary[c['id']]['mae_mw'],'rmse_mw':primary[c['id']]['rmse_mw'],'passes_primary':passes(primary[c['id']],baseline)} for c in d['candidates']]
        pd.DataFrame(rows).to_csv(run/'primary_validation_comparison.csv',index=False)
        shortlist=sorted([c for c in d['candidates'] if passes(primary[c['id']],baseline)],key=lambda c:(primary[c['id']]['mae_mw'],primary[c['id']]['rmse_mw']))[:2]
        folds=[];passing=[]
        foldrun=run/'fold2023';foldrun.mkdir()
        for c in shortlist:
            result=fit(frame,x,target,ft,fv,c,42,foldrun,d,dh)
            row={'id':c['id'],'mae_mw':result['mae_mw'],'rmse_mw':result['rmse_mw'],'passes_fold':passes(result,baseline_fold),'mean_fold_mae':(primary[c['id']]['mae_mw']+result['mae_mw'])/2,'pooled_rmse':float(np.sqrt((primary[c['id']]['rmse_mw']**2*len(val)+result['rmse_mw']**2*len(fv))/(len(val)+len(fv))))}
            folds.append(row)
            if row['passes_fold']:passing.append((c,row))
        if folds:pd.DataFrame(folds).to_csv(run/'two_fold_validation_comparison.csv',index=False)
        choice=None;seed_checks=[];seedrun=run/'seed_confirmation';seedrun.mkdir()
        for c,row in sorted(passing,key=lambda pair:(pair[1]['mean_fold_mae'],pair[1]['pooled_rmse'])):
            result=fit(frame,x,target,train,val,c,7,seedrun,d,dh)
            seed_checks.append({'id':c['id'],'passes':passes(result,baseline),**result})
            if passes(result,baseline):choice=c;break
        frozen={'choice':choice,'primary':rows,'fold2023':folds,'seed_checks':seed_checks,'selection_data':'validation only','test_scored':False,'checkpoint_tag':d['checkpoint_tag']}
        if choice:frozen['selected_model_sha256']=hashlib.sha256((run/(choice['id']+'_seed42')/'wind.json').read_bytes()).hexdigest()
        write(run/'frozen_selection.json',frozen)
        for name,expected in manifest['files_sha256'].items():assert hashlib.sha256((checkpoint/name).read_bytes()).hexdigest()==expected
        summary={'status':'completed','wind_choice':choice['id'] if choice else 'retain_v3','validation_guards_passed':choice is not None,'test_scored':False,'checkpoint_unchanged':True}
        write(run/'summary.json',summary);print(json.dumps(summary),flush=True)
    finally:lock.unlink(missing_ok=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--smoke',action='store_true');args=parser.parse_args();main(args.smoke)
