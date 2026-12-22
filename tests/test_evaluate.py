import json

import pandas as pd
import pytest

from procure.db import query
from procure.ml.evaluate import REPORT_FILE, load_scored, measure
from procure.ml.models import TEST_QUARTERS


def test_metrics_on_a_known_ranking():
    """Ten lines, one late. Ranking it first is perfect, ranking it last finds nothing."""
    frame = pd.DataFrame({"quarter": "q", "is_late": [True] + [False] * 9, "good": range(10, 0, -1), "bad": range(10)})
    frame[["good", "bad"]] /= 10
    assert measure(frame, "good")["precision_top10"] == 1
    assert measure(frame, "bad")["precision_top10"] == 0


def test_published_metrics_cover_only_the_test_period():
    scored = load_scored()
    tested = scored[scored["quarter"].isin(TEST_QUARTERS)]
    published = query("select * from ml.late_risk_metrics").set_index("approach").loc["Model"]
    assert published["lines"] == len(tested)
    assert published["precision_top10"] == pytest.approx(measure(tested, "late_risk")["precision_top10"])
    assert json.loads(REPORT_FILE.read_text())["test_2014_2015"]["lines"] == len(tested)
