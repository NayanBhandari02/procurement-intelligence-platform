"""Forecast monthly spend three months ahead.

Method chosen on 2012-2013, checked on 2014 to September 2015. If the chosen method does not beat "same month last
year" there, the simple method is published instead. The range comes from the size of past misses.
"""

import json
import logging
import warnings

import mlflow
import numpy as np
import pandas as pd
from statsmodels.tsa.holtwinters import ExponentialSmoothing

from ..config import LAST_COMPLETE_MONTH, MLFLOW_URI, MODEL_DIR
from ..db import query, write_table

log = logging.getLogger(__name__)
HORIZON = 3
SELECT_ORIGINS = pd.date_range("2012-01-01", "2013-10-01", freq="MS")
TEST_ORIGINS = pd.date_range("2014-01-01", "2015-07-01", freq="MS")


def same_month_last_year(history: pd.Series, steps: int) -> np.ndarray:
    return history.to_numpy()[-12:][:steps]


def average_12m(history: pd.Series, steps: int) -> np.ndarray:
    return np.repeat(history.iloc[-12:].mean(), steps)


def smoothed_level(history: pd.Series, steps: int) -> np.ndarray:
    return _ets(history, steps, trend=None, seasonal=None)


def smoothed_trend(history: pd.Series, steps: int) -> np.ndarray:
    return _ets(history, steps, trend="add", damped_trend=True, seasonal=None)


def smoothed_seasonal(history: pd.Series, steps: int) -> np.ndarray:
    return _ets(history, steps, trend=None, seasonal="add", seasonal_periods=12)


def _ets(history: pd.Series, steps: int, **settings) -> np.ndarray:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ExponentialSmoothing(history.to_numpy(), initialization_method="estimated", **settings).fit()
    return np.maximum(fit.forecast(steps), 0)


METHODS = {
    f.__name__: f for f in (same_month_last_year, average_12m, smoothed_level, smoothed_trend, smoothed_seasonal)
}


def backtest(series: pd.Series, method, origins) -> pd.DataFrame:
    rows = []
    for origin in origins:
        history = series[series.index < origin]
        actual = series[series.index >= origin].iloc[:HORIZON]
        for step, (month, value, guess) in enumerate(
            zip(actual.index, actual, method(history, len(actual)), strict=True), start=1
        ):
            rows.append({"origin": origin, "month_start": month, "step": step, "actual": value, "forecast": guess})
    return pd.DataFrame(rows)


def score(result: pd.DataFrame) -> dict[str, float]:
    miss = result["forecast"] - result["actual"]
    quarter = result.groupby("origin")[["actual", "forecast"]].sum()
    return {
        "monthly_wape": float(miss.abs().sum() / result["actual"].sum()),
        "quarter_wape": float((quarter["forecast"] - quarter["actual"]).abs().sum() / quarter["actual"].sum()),
        "bias": float(miss.sum() / result["actual"].sum()),
    }


def run() -> dict:
    frame = query(
        "select month_start, spend_usd from marts.mart_monthly_spend where month_start <= cast(? as date) order by 1",
        [LAST_COMPLETE_MONTH],
    )
    series = pd.Series(frame["spend_usd"].astype(float).to_numpy(), index=pd.to_datetime(frame["month_start"]))

    mlflow.set_tracking_uri(MLFLOW_URI)
    mlflow.set_experiment("spend_forecast")
    selection = {}
    for name, method in METHODS.items():
        with mlflow.start_run(run_name=f"select_{name}"):
            selection[name] = score(backtest(series, method, SELECT_ORIGINS))
            mlflow.log_params({"method": name, "stage": "selection"})
            mlflow.log_metrics(selection[name])
        log.info(
            "%-22s quarter WAPE %.3f  month WAPE %.3f",
            name,
            selection[name]["quarter_wape"],
            selection[name]["monthly_wape"],
        )
    best = min(selection, key=lambda n: selection[n]["quarter_wape"])

    tested = backtest(series, METHODS[best], TEST_ORIGINS)
    simple = backtest(series, same_month_last_year, TEST_ORIGINS)
    report = {
        "selected": best,
        "selection_2012_2013": selection,
        "test_2014_2015": score(tested),
        "baseline_same_month_last_year": score(simple),
    }
    beats_simple = report["test_2014_2015"]["quarter_wape"] < score(simple)["quarter_wape"]
    published = best if beats_simple else same_month_last_year.__name__
    report["published"] = published
    with mlflow.start_run(run_name=f"test_{best}"):
        mlflow.log_params({"method": best, "stage": "test"})
        mlflow.log_metrics(report["test_2014_2015"])

    used = tested if beats_simple else simple
    # 80% range: forecast scaled by the 10th and 90th percentile of past actual-to-forecast ratios.
    low, high = np.percentile(used["actual"] / used["forecast"], [10, 90])
    point = METHODS[published](series, HORIZON)
    months = pd.date_range(series.index[-1] + pd.DateOffset(months=1), periods=HORIZON, freq="MS")
    write_table(
        "ml.spend_forecast",
        pd.DataFrame(
            {
                "month_start": months.date,
                "forecast_usd": point,
                "low_usd": point * low,
                "high_usd": point * high,
                "method": published,
            }
        ),
    )
    write_table(
        "ml.spend_forecast_metrics",
        pd.DataFrame(
            [
                {"approach": best, **report["test_2014_2015"]},
                {"approach": "same_month_last_year (simple)", **report["baseline_same_month_last_year"]},
            ]
        ),
    )
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    (MODEL_DIR / "spend_forecast_report.json").write_text(json.dumps(report, indent=2))
    return report
