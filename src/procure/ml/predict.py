"""Prediction: score one new order with the trained late-risk model, and say what moved the score.

Used by the dashboard. It is not a pipeline step and changes nothing. A new order goes through the same feature code
as the training data, so entering a past shipment gives its published score.
"""

from dataclasses import asdict, dataclass
from datetime import date

import joblib
import pandas as pd

from ..db import query
from .evaluate import MODEL_FILE
from .features import CATEGORICAL, FEATURES, build_features, load_lines

DIRECT, FROM_RDC = "Direct Drop", "From RDC"
# Features that describe one thing are explained together.
REASONS = {
    "Supplier": ["supplier_parent", "supplier_late_rate", "supplier_recent_rate"],
    "Country": ["country", "country_late_rate", "country_recent_rate"],
    "Shipment mode": ["shipment_mode"],
    "Product group": ["product_group"],
    "Delivery terms": ["inco_term"],
    "Order size": ["log_value", "log_quantity"],
    "Lead time": ["planned_lead_days"],
    "Time of year": ["scheduled_month"],
}


@dataclass(frozen=True)
class Order:
    fulfill_via: str
    supplier_parent: str
    country: str
    product_group: str
    shipment_mode: str
    inco_term: str | None  # None for distribution center orders
    scheduled_date: date
    planned_lead_days: int | None  # purchase order to scheduled delivery, None if there is no order date
    line_value_usd: float
    quantity_packs: int
    is_first_line: bool = True


@dataclass(frozen=True)
class Prediction:
    risk: float
    band: str
    riskier_than: float  # share of the latest quarter's lines with a lower score
    supplier_lines: int
    country_lines: int
    reasons: pd.DataFrame  # reason, effect


def allowed_dates() -> tuple[date, date]:
    """The saved model was trained for the latest scored quarter, so earlier dates would not be a fair prediction."""
    row = query("""select (select max(quarter) from ml.late_risk_scores) as first,
                   (select max(scheduled_date) from marts.fct_shipment_lines) as last""").iloc[0]
    return pd.Timestamp(row["first"]).date(), pd.Timestamp(row["last"]).date()


def _features(order: Order, history: pd.DataFrame) -> pd.DataFrame:
    """Features for every past line, with the new order as the last row."""
    due = pd.Timestamp(order.scheduled_date)
    # The outcome is unknown. Features only count lines delivered 30 days earlier, so this placeholder is never used.
    row = asdict(order) | {"scheduled_date": due, "delivered_date": due, "is_late": False}
    row |= {"line_id": -1, "shipment_number": "new order"}
    new = pd.DataFrame([row]).astype({c: history[c].dtype for c in row})
    return build_features(pd.concat([history[list(row)], new], ignore_index=True))


def explain(model, new: pd.DataFrame, typical: pd.DataFrame, risk: float) -> pd.DataFrame:
    """Change in risk compared with giving this order the values of other recent orders, one reason at a time."""
    rows = []
    for reason, columns in REASONS.items():
        swapped = pd.concat([new] * len(typical), ignore_index=True)
        swapped[columns] = typical[columns].to_numpy()
        swapped = swapped.astype(new.dtypes)
        rows.append({"reason": reason, "effect": risk - float(model.predict_proba(swapped)[:, 1].mean())})
    out = pd.DataFrame(rows)
    return out.sort_values("effect", key=abs, ascending=False, ignore_index=True)


def predict(order: Order, history: pd.DataFrame | None = None) -> Prediction:
    first, last = allowed_dates()
    if not first <= order.scheduled_date <= last:
        raise ValueError(f"The scheduled date must be between {first} and {last}.")
    history = load_lines() if history is None else history
    for name in CATEGORICAL:
        value = getattr(order, name)
        if value is not None and value not in set(history[name].dropna()):
            raise ValueError(f"{value} is not a known {name}.")

    model = joblib.load(MODEL_FILE)
    data = _features(order, history)
    new = data.iloc[[-1]][FEATURES]
    risk = float(model.predict_proba(new)[:, 1][0])

    due, when = pd.Timestamp(order.scheduled_date), data["scheduled_date"]
    recent = data[(data["fulfill_via"] == order.fulfill_via) & (when < due) & (when >= due - pd.Timedelta(days=365))]
    typical = recent.sample(min(len(recent), 400), random_state=7)[FEATURES]

    latest = query("select late_risk from ml.late_risk_scores where quarter = ?", [first])["late_risk"]
    riskier_than = float((latest < risk).mean())
    return Prediction(
        risk=risk,
        band="High" if riskier_than >= 0.90 else "Medium" if riskier_than >= 0.70 else "Low",
        riskier_than=riskier_than,
        supplier_lines=int((history["supplier_parent"] == order.supplier_parent).sum()),
        country_lines=int((history["country"] == order.country).sum()),
        reasons=explain(model, new, typical, risk),
    )
