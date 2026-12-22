"""Modelling, part 1: which late-risk models are tried, and on which periods. Nothing is trained here.

The design (algorithm, settings, training window) is chosen on 2012-2013. The test period starts at TEST_START and
must not be used for tuning.
"""

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from ..config import TEST_START
from .features import CATEGORICAL, NUMERIC

SELECTION_QUARTERS = pd.date_range("2012-01-01", "2013-10-01", freq="QS")
TEST_QUARTERS = pd.date_range(TEST_START, "2015-07-01", freq="QS")
WINDOWS = {"all": None, "3y": 3}
CANDIDATES = ["logistic_1", "logistic_10", "logistic_100", "xgboost_2_150", "xgboost_3_150", "xgboost_4_200"]


def _encoder(scale: bool) -> ColumnTransformer:
    numeric = [("impute", SimpleImputer(strategy="median", add_indicator=True))]
    if scale:
        numeric.append(("scale", StandardScaler()))
    return ColumnTransformer(
        [
            ("cat", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=20), CATEGORICAL),
            ("num", Pipeline(numeric), NUMERIC),
        ]
    )


def make_model(name: str) -> Pipeline:
    kind, *settings = name.split("_")
    if kind == "logistic":
        return Pipeline(
            [("prep", _encoder(True)), ("model", LogisticRegression(alpha=float(settings[0]), max_iter=3000))]
        )
    depth, trees = int(settings[0]), int(settings[1])
    return Pipeline(
        [
            ("prep", _encoder(False)),
            (
                "model",
                XGBClassifier(
                    n_estimators=trees,
                    max_depth=depth,
                    learning_rate=0.05,
                    subsample=0.8,
                    colsample_bytree=0.6,
                    min_child_weight=10,
                    reg_lambda=5,
                    eval_metric="aucpr",
                    random_state=7,
                    n_jobs=2,
                ),
            ),
        ]
    )
