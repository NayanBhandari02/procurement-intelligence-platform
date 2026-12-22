import numpy as np
import pandas as pd

from procure.config import PREDICTION_LEAD_DAYS
from procure.db import query
from procure.ml.features import load_features
from procure.ml.models import SELECTION_QUARTERS, TEST_QUARTERS
from procure.ml.train import training_rows


def test_training_rows_have_known_outcomes():
    data = load_features()
    for quarter in TEST_QUARTERS:
        used = data[training_rows(data, quarter, None)]
        assert used["delivered_date"].max() < quarter - pd.Timedelta(days=PREDICTION_LEAD_DAYS)


def test_design_is_chosen_before_the_test_period():
    assert SELECTION_QUARTERS[-1] + pd.DateOffset(months=3) <= TEST_QUARTERS[0]


def test_scores_are_complete_and_valid():
    scores = query("select * from ml.late_risk_scores")
    assert scores["line_id"].is_unique
    assert scores["late_risk"].between(0, 1).all()
    share = (scores["risk_band"] == "High").groupby(scores["quarter"]).mean()
    assert np.allclose(share, 0.10, atol=0.01)
