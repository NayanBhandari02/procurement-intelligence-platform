"""Feature engineering for late-delivery risk. Reads the marts, writes ml.late_risk_features.

Every feature is something a buyer knows 30 days before the scheduled delivery. Track-record features count only
lines that had already been *delivered* by that cutoff. Weight and freight cost are left out on purpose: they are
recorded after shipping, so using them would leak the outcome.
"""

import numpy as np
import pandas as pd

from ..config import PREDICTION_LEAD_DAYS
from ..db import query, write_table

CATEGORICAL = ["fulfill_via", "shipment_mode", "country", "product_group", "supplier_parent", "inco_term"]
NUMERIC = [
    "log_value",
    "log_quantity",
    "planned_lead_days",
    "scheduled_month",
    "is_first_line",
    "supplier_late_rate",
    "supplier_recent_rate",
    "country_late_rate",
    "country_recent_rate",
    "recent_late_rate",
]
FEATURES = CATEGORICAL + NUMERIC
PRIOR_WEIGHT = 20  # pulls thin histories toward the overall late rate


def load_lines() -> pd.DataFrame:
    frame = query("""
        select f.*, d.supplier_parent, i.product_group
        from marts.fct_shipment_lines f
        join marts.dim_supplier d using (supplier_key)
        join marts.dim_item i using (item_key)
        order by scheduled_date, line_id
    """)
    for col in ("scheduled_date", "delivered_date"):
        frame[col] = pd.to_datetime(frame[col])
    return frame


def _history(frame: pd.DataFrame, cutoff: pd.Series, key: str | None, window_days: int | None = None):
    """Late count and total count of lines delivered before each row's cutoff (optionally per key)."""
    late, total = np.zeros(len(frame)), np.zeros(len(frame))
    groups = [frame.index] if key is None else frame.groupby(key, observed=True).groups.values()
    for idx in groups:
        done = frame.loc[idx].sort_values("delivered_date")
        dates = done["delivered_date"].to_numpy()
        cum_late = np.concatenate([[0], done["is_late"].astype(int).cumsum().to_numpy()])
        limits = cutoff.loc[idx].to_numpy()
        end = np.searchsorted(dates, limits, side="left")
        start = np.zeros_like(end)
        if window_days:
            start = np.searchsorted(dates, limits - np.timedelta64(window_days, "D"), side="left")
        late[idx], total[idx] = cum_late[end] - cum_late[start], end - start
    return late, total


def build_features(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.reset_index(drop=True)
    out = frame[["line_id", "scheduled_date", "delivered_date", "is_late", "line_value_usd", "shipment_number"]].copy()
    cutoff = frame["scheduled_date"] - pd.Timedelta(days=PREDICTION_LEAD_DAYS)

    all_late, all_total = _history(frame, cutoff, None)
    overall = (all_late + 1) / (all_total + 20)
    for key, name in (("supplier_parent", "supplier"), ("country", "country")):
        late, total = _history(frame, cutoff, key)
        out[f"{name}_late_rate"] = (late + PRIOR_WEIGHT * overall) / (total + PRIOR_WEIGHT)
        late, total = _history(frame, cutoff, key, window_days=365)
        out[f"{name}_recent_rate"] = (late + PRIOR_WEIGHT * overall) / (total + PRIOR_WEIGHT)
    late, total = _history(frame, cutoff, None, window_days=180)
    out["recent_late_rate"] = (late + PRIOR_WEIGHT * overall) / (total + PRIOR_WEIGHT)

    out["log_value"] = np.log1p(frame["line_value_usd"].astype(float))
    out["log_quantity"] = np.log1p(frame["quantity_packs"].astype(float))
    # A PO sent after the prediction date is not known yet.
    lead = frame["planned_lead_days"].astype(float)
    out["planned_lead_days"] = lead.where(lead >= PREDICTION_LEAD_DAYS)
    out["scheduled_month"] = frame["scheduled_date"].dt.month
    out["is_first_line"] = frame["is_first_line"].astype(int)
    for col in CATEGORICAL:
        out[col] = frame[col].astype("object").where(frame[col].notna(), "Not applicable").astype(str)
    return out


def load_features() -> pd.DataFrame:
    """The saved features, oldest line first."""
    return query("select * from ml.late_risk_features order by scheduled_date, line_id")


def run() -> None:
    write_table("ml.late_risk_features", build_features(load_lines()))
