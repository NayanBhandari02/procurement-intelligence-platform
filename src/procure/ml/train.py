"""Modelling, part 2: choose a late-risk design, train it and score shipment lines.

Late rates drift from quarter to quarter, so a model trained once goes stale. This one is run the way it would be
used: retrained at the start of each quarter on deliveries completed by then, scoring that quarter only.

Reads ml.late_risk_features. Writes ml.late_risk_scores, the model and the selection results.
"""

import json
import logging

import joblib
import mlflow
import numpy as np
import pandas as pd
from sklearn.pipeline import Pipeline

from ..config import MLFLOW_URI, MODEL_DIR, PREDICTION_LEAD_DAYS
from ..db import write_table
from .evaluate import EXPERIMENT, MODEL_FILE, SELECTION_FILE, measure
from .features import FEATURES, load_features
from .models import CANDIDATES, SELECTION_QUARTERS, TEST_QUARTERS, WINDOWS, make_model

log = logging.getLogger(__name__)


def training_rows(data: pd.DataFrame, quarter: pd.Timestamp, window_years: int | None) -> pd.Series:
    """Lines whose outcome was known when the quarter's first predictions were due."""
    known_by = quarter - pd.Timedelta(days=PREDICTION_LEAD_DAYS)
    mask = data["delivered_date"] < known_by
    if window_years:
        mask &= data["scheduled_date"] >= known_by - pd.DateOffset(years=window_years)
    return mask


def walk_forward(data: pd.DataFrame, name: str, window_years: int | None, quarters) -> tuple[pd.DataFrame, Pipeline]:
    parts, model = [], None
    for quarter in quarters:
        when = data["scheduled_date"]
        target = data[(when >= quarter) & (when < quarter + pd.DateOffset(months=3))]
        fit = data[training_rows(data, quarter, window_years)]
        model = make_model(name).fit(fit[FEATURES], fit["is_late"].astype(int))
        parts.append(target.assign(late_risk=model.predict_proba(target[FEATURES])[:, 1], quarter=quarter))
    return pd.concat(parts), model


def later_quarters(data: pd.DataFrame, minimum: int = 30) -> list[pd.Timestamp]:
    """Quarters after the test period with enough lines to rank."""
    counts = data["scheduled_date"].dt.to_period("Q").dt.start_time.value_counts()
    return sorted(q for q, n in counts.items() if q > TEST_QUARTERS[-1] and n >= minimum)


def select(data: pd.DataFrame) -> tuple[str, str, dict]:
    """Try every candidate and window on 2012-2013. Returns the best name, its window and all results."""
    results = {}
    for name in CANDIDATES:
        for label, years in WINDOWS.items():
            with mlflow.start_run(run_name=f"select_{name}_{label}"):
                scored, _ = walk_forward(data, name, years, SELECTION_QUARTERS)
                result = measure(scored, "late_risk")
                mlflow.log_params({"candidate": name, "window": label, "stage": "selection"})
                mlflow.log_metrics(result)
            results[f"{name}|{label}"] = result
            log.info(
                "%-15s window %-3s  PR-AUC %.3f  top-10%% precision %.3f",
                name,
                label,
                result["pr_auc"],
                result["precision_top10"],
            )
    name, label = max(results, key=lambda key: results[key]["pr_auc"]).split("|")
    return name, label, results


def add_bands(scored: pd.DataFrame) -> pd.DataFrame:
    """Rank lines within their quarter: riskiest 10% are High, the next 20% Medium."""
    rank = scored.groupby("quarter")["late_risk"].rank(pct=True, ascending=False, method="first")
    return scored.assign(
        risk_rank_pct=rank, risk_band=np.select([rank <= 0.10, rank <= 0.30], ["High", "Medium"], "Low")
    )


def run() -> None:
    data = load_features()
    mlflow.set_tracking_uri(MLFLOW_URI)
    mlflow.set_experiment(EXPERIMENT)
    name, label, results = select(data)

    # Every published score comes from a model that had not seen the line's outcome. Quarters after the test
    # period are scored too, but the evaluate step never counts them.
    quarters = [*TEST_QUARTERS, *later_quarters(data)]
    scored, model = walk_forward(data, name, WINDOWS[label], quarters)
    scored = add_bands(scored)
    write_table("ml.late_risk_scores", scored[["line_id", "quarter", "late_risk", "risk_rank_pct", "risk_band"]])

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODEL_FILE)
    chosen = {"selected": {"model": name, "training_window": label}, "selection_2012_2013": results}
    SELECTION_FILE.write_text(json.dumps(chosen, indent=2))
