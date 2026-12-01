from pathlib import Path
import numpy as np
from gridmind_h1.pipeline import load_release
from gridmind_h1.wind_tree_features import wind_tree_features


def test_tree_features_are_causal_and_need_only_168_hours():
    package=Path(__file__).resolve().parents[1]
    frame=load_release(package.parent/'data/raw/ercot_2021_2024_hourly.csv').iloc[:400].copy()
    expected=wind_tree_features(frame).iloc[300]
    assert np.isfinite(expected).all()
    frame.iloc[300:,frame.columns.get_loc('wind_generation')]+=1000
    frame.iloc[300:,frame.columns.get_loc('wind_installed')]+=5000
    np.testing.assert_array_equal(wind_tree_features(frame).iloc[300],expected)
    np.testing.assert_allclose(wind_tree_features(frame.iloc[132:301]).iloc[-1],expected,rtol=0,atol=1e-6)
