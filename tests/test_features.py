import pandas as pd

from procure.config import PREDICTION_LEAD_DAYS
from procure.ml.features import FEATURES, build_features, load_features, load_lines


def test_features_do_not_see_the_future():
    """Flip every outcome delivered after a cutoff. Features for lines scored at that cutoff must not move."""
    lines = load_lines()
    day = pd.Timestamp("2013-06-01")
    changed = lines.copy()
    later = changed["delivered_date"] >= day - pd.Timedelta(days=PREDICTION_LEAD_DAYS)
    changed.loc[later, "is_late"] = ~changed.loc[later, "is_late"].astype(bool)
    before, after = build_features(lines), build_features(changed)
    scored = before["scheduled_date"] <= day
    pd.testing.assert_frame_equal(before.loc[scored, FEATURES], after.loc[scored, FEATURES])


def test_no_post_shipment_fields():
    assert not {"weight_kg_reported", "freight_usd", "delivered_date", "days_late"} & set(FEATURES)


def test_saved_features_match_a_fresh_build():
    """Training reads the saved table, so saving must not change values or order."""
    fresh = build_features(load_lines())
    pd.testing.assert_frame_equal(load_features()[FEATURES], fresh[FEATURES], check_dtype=False)
