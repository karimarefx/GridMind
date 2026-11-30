import numpy as np
from sklearn.preprocessing import StandardScaler
from sklearn.preprocessing import OneHotEncoder
from sklearn.compose import ColumnTransformer
from gridmind_h1.adapters import demand_features, wind_reference_features
from gridmind_h1.features import calendar
from gridmind_h1.pipeline import load_release
from pathlib import Path

SOURCE=Path(__file__).resolve().parents[2]/'data/raw/ercot_2021_2024_hourly.csv'


def test_augmented_demand_features_do_not_use_target_or_future_values():
    frame=load_release(SOURCE).iloc[:400].copy()
    target=frame.index[300]
    a=demand_features(frame,'augmented').loc[target]
    frame.loc[target:,'total_load']+=10000
    b=demand_features(frame,'augmented').loc[target]
    np.testing.assert_array_equal(a,b)
    assert np.isfinite(a).all()


def test_reference_wind_binary_calendar_and_causal_windows():
    frame=load_release(SOURCE).iloc[:400].copy()
    training=frame.iloc[:250]
    scalers={'numeric_scaler':StandardScaler().fit(training[['wind_generation','wind_installed']]),
             'calendar_columns':list(calendar(training.index).loc[:,lambda x:x.any()].columns)}
    target=frame.index[300]
    a=wind_reference_features(frame,scalers).loc[target]
    frame.loc[target:,'wind_generation']+=10000
    b=wind_reference_features(frame,scalers).loc[target]
    np.testing.assert_array_equal(a,b)
    binary=a[[c for c in a.index if c.startswith(('hour_','day_','month_','year_'))]]
    assert set(binary.unique()).issubset({0.,1.})
    assert not any(c.startswith('year_2024') for c in a.index)


def test_reference_adapter_matches_authors_column_transformer_values():
    frame=load_release(SOURCE).iloc[:400].copy()
    training=frame.iloc[:250]
    local=frame.index.tz_convert('America/Chicago')
    source=frame.assign(hour=local.hour,day=local.day,month=local.month,year=local.year)
    transforms=[(name,OneHotEncoder(handle_unknown='ignore',sparse_output=False),[name])
                for name in ['hour','day','month','year']]
    transforms += [(name+'_scale',StandardScaler(),[name]) for name in ['wind_generation','wind_installed']]
    reference=ColumnTransformer(transforms,remainder='drop').fit(source.iloc[:250])
    expected=reference.transform(source).astype('float32')[276:300].ravel()
    sc={'numeric_scaler':StandardScaler().fit(training[['wind_generation','wind_installed']]),
        'calendar_columns':list(calendar(training.index).loc[:,lambda x:x.any()].columns)}
    actual=wind_reference_features(frame,sc).iloc[300].to_numpy()
    np.testing.assert_allclose(actual,expected,rtol=0,atol=1e-6)
