from procure.config import EDA_DIR, TEST_START
from procure.eda import by_year, column_profile, late_rate_by_group, load


def test_profile_counts_every_line_and_gap():
    frame = load()
    profile = column_profile(frame).set_index("column")
    assert set(profile.index) == set(frame.columns)
    assert profile.loc["freight_usd", "missing"] == frame["freight_usd"].isna().mean()
    assert by_year(frame)["lines"].sum() == len(frame)


def test_late_rates_ignore_the_test_period():
    frame = load()
    changed = frame.copy()
    later = changed["scheduled_date"] >= TEST_START
    changed.loc[later, "is_late"] = ~changed.loc[later, "is_late"].astype(bool)
    assert late_rate_by_group(frame).equals(late_rate_by_group(changed))


def test_report_is_written():
    assert "Late rate by group" in (EDA_DIR / "report.html").read_text(encoding="utf-8")
