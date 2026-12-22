from dataclasses import replace
from datetime import date

import pandas as pd
import pytest

from procure.db import query
from procure.ml.features import load_lines
from procure.ml.predict import DIRECT, Order, allowed_dates, predict


@pytest.fixture(scope="module")
def history():
    return load_lines()


def as_order(line) -> Order:
    return Order(
        fulfill_via=line.fulfill_via,
        supplier_parent=line.supplier_parent,
        country=line.country,
        product_group=line.product_group,
        shipment_mode=line.shipment_mode,
        inco_term=None if pd.isna(line.inco_term) else line.inco_term,
        scheduled_date=line.scheduled_date.date(),
        planned_lead_days=None if pd.isna(line.planned_lead_days) else int(line.planned_lead_days),
        line_value_usd=line.line_value_usd,
        quantity_packs=line.quantity_packs,
        is_first_line=line.is_first_line,
    )


def test_entering_a_past_shipment_gives_its_published_score(history):
    scores = query("select line_id, late_risk from ml.late_risk_scores where quarter = ?", [allowed_dates()[0]])
    lines = history.merge(scores, on="line_id").sample(20, random_state=1)
    assert lines["fulfill_via"].nunique() == 2
    for line in lines.itertuples():
        assert predict(as_order(line), history).risk == pytest.approx(line.late_risk, abs=1e-9)


def test_reasons_and_bad_input(history):
    line = next(history[history["fulfill_via"] == DIRECT].tail(1).itertuples())
    order = replace(as_order(line), scheduled_date=allowed_dates()[0])
    result = predict(order, history)
    assert 0 <= result.risk <= 1
    assert result.reasons["effect"].abs().is_monotonic_decreasing
    with pytest.raises(ValueError, match="scheduled date"):
        predict(replace(order, scheduled_date=date(2026, 1, 1)), history)
    with pytest.raises(ValueError, match="not a known"):
        predict(replace(order, country="Atlantis"), history)
