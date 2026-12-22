"""Evaluation: how good the late-risk scores are on 2014-2015, beside ranking lines by the supplier's late rate.

Reads the scores, features, model and selection results left by the train step, and trains nothing.
Writes ml.late_risk_metrics, ml.late_risk_drivers and late_risk_report.json.
"""

import json
import logging

import joblib
import mlflow
import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.pipeline import Pipeline

from ..config import MLFLOW_URI, MODEL_DIR
from ..db import query, write_table
from .features import FEATURES, load_features
from .models import TEST_QUARTERS

log = logging.getLogger(__name__)
EXPERIMENT = "late_delivery_risk"
MODEL_FILE = MODEL_DIR / "late_risk.joblib"
SELECTION_FILE = MODEL_DIR / "late_risk_selection.json"
REPORT_FILE = MODEL_DIR / "late_risk_report.json"
REVIEW_SHARE = 0.10  # the team can chase about one line in ten


def measure(scored: pd.DataFrame, column: str) -> dict[str, float]:
    y, score = scored["is_late"].astype(int).to_numpy(), scored[column].to_numpy()
    # The review list is drawn up each quarter, so the top 10% is taken within each quarter.
    picked = scored.groupby("quarter")[column].rank(pct=True, ascending=False, method="first") <= REVIEW_SHARE
    precision = float(y[picked].mean())
    return {
        "pr_auc": float(average_precision_score(y, score)),
        "roc_auc": float(roc_auc_score(y, score)),
        "brier": float(brier_score_loss(y, score)),
        "late_rate": float(y.mean()),
        "lines": int(len(y)),
        "precision_top10": precision,
        "recall_top10": float(y[picked].sum() / y.sum()),
        "lift_top10": precision / float(y.mean()),
    }


def gain_interval(scored: pd.DataFrame, repeats: int = 500) -> dict[str, list[float]]:
    """95% interval for model minus baseline. Resamples whole shipments, because lines in one arrive together."""
    rng = np.random.default_rng(7)
    groups = list(scored.groupby("shipment_number").indices.values())
    gains = {"precision_top10": [], "pr_auc": []}
    for _ in range(repeats):
        rows = np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))])
        sample = scored.iloc[rows].reset_index(drop=True)
        model, rule = measure(sample, "late_risk"), measure(sample, "supplier_late_rate")
        for metric in gains:
            gains[metric].append(model[metric] - rule[metric])
    return {m: [float(v) for v in np.percentile(g, [2.5, 97.5])] for m, g in gains.items()}


def importance(model: Pipeline, frame: pd.DataFrame, repeats: int = 5) -> pd.DataFrame:
    """How much ranking quality drops when one feature is scrambled, on lines the model has not seen."""
    rng = np.random.default_rng(7)
    y = frame["is_late"].astype(int)
    base = average_precision_score(y, model.predict_proba(frame[FEATURES])[:, 1])
    rows = []
    for col in FEATURES:
        drops = []
        for _ in range(repeats):
            shuffled = frame[FEATURES].copy()
            shuffled[col] = rng.permutation(shuffled[col].to_numpy())
            drops.append(base - average_precision_score(y, model.predict_proba(shuffled)[:, 1]))
        rows.append({"feature": col, "pr_auc_drop": float(np.mean(drops))})
    return pd.DataFrame(rows).sort_values("pr_auc_drop", ascending=False, ignore_index=True)


def load_scored() -> pd.DataFrame:
    """Published scores with the features and outcome of each line, in the order they were trained."""
    scores = query("select line_id, quarter, late_risk from ml.late_risk_scores")
    return load_features().merge(scores, on="line_id", validate="one_to_one")


def run() -> dict:
    scored = load_scored()
    tested = scored[scored["quarter"].isin(TEST_QUARTERS)]
    test, rule = measure(tested, "late_risk"), measure(tested, "supplier_late_rate")
    chosen = json.loads(SELECTION_FILE.read_text())
    report = {
        **chosen,
        "test_2014_2015": test,
        "baseline_supplier_rate": rule,
        "gain_over_baseline_95pct": gain_interval(tested),
        "test_by_year": {
            str(y): {"model": measure(g, "late_risk"), "baseline": measure(g, "supplier_late_rate")}
            for y, g in tested.groupby(tested["scheduled_date"].dt.year)
        },
    }
    REPORT_FILE.write_text(json.dumps(report, indent=2))

    mlflow.set_tracking_uri(MLFLOW_URI)
    mlflow.set_experiment(EXPERIMENT)
    name, label = chosen["selected"]["model"], chosen["selected"]["training_window"]
    with mlflow.start_run(run_name=f"test_{name}_{label}"):
        mlflow.log_params({"candidate": name, "window": label, "stage": "test"})
        mlflow.log_metrics({f"test_{k}": v for k, v in test.items()})
        mlflow.log_metrics({f"baseline_{k}": v for k, v in rule.items()})

    last = scored[scored["quarter"] == scored["quarter"].max()]
    write_table("ml.late_risk_drivers", importance(joblib.load(MODEL_FILE), last))
    write_table(
        "ml.late_risk_metrics",
        pd.DataFrame([{"approach": "Model", **test}, {"approach": "Supplier late rate only", **rule}]),
    )
    log.info("riskiest 10%%: %.1f%% late, simple ranking %.1f%%", *(100 * m["precision_top10"] for m in (test, rule)))
    return report
