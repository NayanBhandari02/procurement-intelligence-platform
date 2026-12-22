from procure.catalog_check import problems
from procure.config import SOURCE_DIR
from procure.db import query


def test_catalog_is_complete():
    assert problems() == []


def test_spend_matches_the_file_independently_of_dbt():
    import csv
    from decimal import Decimal

    with (SOURCE_DIR / "scms_delivery_history.csv").open(encoding="utf-8-sig", newline="") as fh:
        expected = sum(Decimal(r["Line Item Value"]) for r in csv.DictReader(fh))
    actual = query("select cast(sum(line_value_usd) as varchar) v from marts.fct_shipment_lines")["v"][0]
    assert Decimal(actual) == expected


def test_shared_freight_example():
    """Every group's shares must add up to the one total reported for the shipment."""
    bad = query("""
        select a.anchor_line_id from intermediate.int_freight_allocated a
        join staging.stg_shipment_lines s using (line_id)
        group by 1 having abs(sum(a.freight_usd) - sum(s.freight_usd_reported)) > 0.01""")
    assert bad.empty


def test_benchmark_uses_only_earlier_lines():
    """Recompute one item's benchmark by hand in pandas."""
    import pandas as pd

    frame = query("""
        select f.line_id, f.scheduled_date, f.pack_price_usd::double price, f.benchmark_price_usd::double bench
        from marts.fct_shipment_lines f join marts.dim_item i using (item_key)
        where i.item_description = 'Nevirapine 200mg, tablets, 60 Tabs' and f.brand = 'Generic'
          and f.fulfill_via = 'Direct Drop' and f.pack_price_usd >= 0.5""")
    frame["scheduled_date"] = pd.to_datetime(frame["scheduled_date"])
    for row in frame.dropna().sample(25, random_state=1).itertuples():
        gap = (row.scheduled_date - frame["scheduled_date"]).dt.days
        assert frame.loc[gap.between(1, 365), "price"].median() == row.bench


def test_every_mapped_supplier_exists():
    unused = query("""
        select m.vendor_name from reference.supplier_parent_map m
        left join marts.dim_supplier d using (vendor_name) where d.vendor_name is null""")
    assert unused.empty
