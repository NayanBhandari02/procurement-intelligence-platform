from procure.db import query


def test_forecast_range_contains_forecast():
    f = query("select * from ml.spend_forecast")
    assert len(f) == 3
    assert ((f["low_usd"] <= f["forecast_usd"]) & (f["forecast_usd"] <= f["high_usd"])).all()
