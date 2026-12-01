import numpy as np
import pytest
from gridmind_h1.wind_ensemble import mean_wind_members


def test_ensemble_means_already_clipped_member_predictions():
    # Clip each physical output before averaging; clipping the average differs.
    members=np.clip([[-10.,60.],[20.,80.],[50.,200.]],0,100)
    np.testing.assert_allclose(mean_wind_members(members),[70/3,80.])
    with pytest.raises(ValueError):mean_wind_members([[1],[2]])
    with pytest.raises(ValueError):mean_wind_members([[1],[2],[float('nan')]])
