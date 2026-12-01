"""Explicit experimental ensemble loader; protected single-model defaults stay intact."""
import joblib
import numpy as np
import pandas as pd
from .pipeline import H1Forecaster,configure_tensorflow
from .wind_adapters import wind_candidate_features,decode_wind


def mean_wind_members(predictions):
    values=np.asarray(predictions,dtype=float)
    if values.ndim!=2 or values.shape[0]!=3 or not np.isfinite(values).all():
        raise ValueError('Exactly three finite wind prediction arrays are required')
    return values.mean(axis=0)


class H1WindEnsemble:
    def __init__(self,bundle):
        self.base=H1Forecaster(bundle,_allow_wind_ensemble=True)
        self.bundle=self.base.bundle
        self.manifest=self.base.manifest
        spec=self.manifest['wind_ensemble']
        if [m['seed'] for m in spec]!=[42,7,19]:
            raise ValueError('Expected the fixed seeds 42, 7 and 19')
        tf=configure_tensorflow();self.members=[]
        for member in spec:
            for key in ['model','scaler']:
                if member[key] not in self.manifest['files_sha256']:
                    raise ValueError('Every ensemble artifact must be checksum-verified')
            if member['model']=='wind.keras':
                self.members.append((self.base.models['wind'],self.base.scalers['wind']))
            else:
                self.members.append((tf.keras.models.load_model(self.bundle/member['model'],compile=False),
                                     joblib.load(self.bundle/member['scaler'])))

    def _wind(self,frame,index):
        predictions=[]
        cap=frame.wind_installed.shift(1).loc[index].to_numpy()
        for model,sc in self.members:
            flat=wind_candidate_features(frame,sc).loc[index].to_numpy()
            if not np.isfinite(flat).all():raise ValueError('Incomplete wind ensemble history')
            sequence=flat.reshape(-1,24,sc['channels']).astype('float32')
            raw=sc['y_scaler'].inverse_transform(model.predict(sequence,batch_size=256,verbose=0)).ravel()
            predictions.append(np.clip(decode_wind(raw,frame,index,'cf_delta_last'),0,1.05*cap))
        return mean_wind_members(predictions)

    def predict_targets(self,frame,index):
        pred=self.base.predict_targets(frame,index)
        pred['wind']=self._wind(frame,index)
        pred['net_load']=pred.demand-pred.solar-pred.wind
        return pred

    def forecast_next(self,history):
        result=self.base.forecast_next(history)
        history=history.copy(deep=False);history.index=history.index.tz_convert('UTC')
        target=pd.DatetimeIndex([history.index[-1]+pd.Timedelta(hours=1)])
        frame=history.reindex(history.index.append(target))
        result['wind_mw']=float(self._wind(frame,target)[0])
        result['net_load_mw']=result['demand_mw']-result['solar_mw']-result['wind_mw']
        result['wind_ensemble_seeds']=[42,7,19]
        return result
