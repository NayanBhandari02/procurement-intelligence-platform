"""Incremental results must equal a full rebuild, including after corrections."""

import copy

import pytest

from procure.replay import Sandbox


@pytest.fixture(scope="module")
def box(tmp_path_factory):
    box = Sandbox(tmp_path_factory.mktemp("incremental"))
    early = [r for r in box.rows if box.period(r) == "start"]
    box.publish(early)
    box.run("ingest")
    box.run("preprocess")
    return box


def test_new_and_corrected_rows_match_a_full_rebuild(box):
    col = {name: i for i, name in enumerate(box.header)}
    by_id = {r[0]: r for r in box.rows}
    fixes = {}

    def fix(line, **values):
        row = fixes.setdefault(line, copy.copy(by_id[line]))
        for name, value in values.items():
            row[col[name.replace("_", " ")]] = value

    early = [r for r in box.rows if box.period(r) == "start"]
    ordinary = [r[0] for r in early if r[col["Freight Cost (USD)"]].replace(".", "").isdigit()]
    pointers = [r[0] for r in early if "ID#:" in r[col["Freight Cost (USD)"]]]
    fix(ordinary[100], Vendor="CIPLA LIMITED")
    fix(ordinary[500], Pack_Price="99", Scheduled_Delivery_Date="5-Mar-10")
    fix(ordinary[900], Item_Description=by_id[ordinary[1500]][col["Item Description"]])  # moves price group
    fixes.setdefault(pointers[0], copy.copy(by_id[pointers[0]]))[col["Freight Cost (USD)"]] = "250.5"  # leaves shipment
    anchor = by_id[pointers[50]][col["Freight Cost (USD)"]].split("ID#:")[1].rstrip(")")
    fixes.setdefault(anchor, copy.copy(by_id[anchor]))[col["Freight Cost (USD)"]] = "12345.67"  # changes a shared total

    new = [r for r in box.rows if box.period(r) == "2015Q1"]
    box.arrive("a_corrections_and_q1", [*fixes.values(), *new, by_id[ordinary[7]]])
    before = len(box.fact())
    box.run("ingest")
    counts = box.query("select inserted, updated, unchanged from raw.load_audit order by loaded_at desc limit 1")
    assert counts == [(len(new), len(fixes), 1)]

    box.run("preprocess")
    incremental = box.fact()
    assert len(incremental) == before + len(new)
    box.run("preprocess", "--full-refresh")
    assert incremental == box.fact()


def test_rerun_changes_nothing(box):
    loads = box.query("select count(*) from raw.load_audit")
    before = box.fact()
    box.run("ingest")
    box.run("preprocess")
    assert box.query("select count(*) from raw.load_audit") == loads
    assert box.fact() == before


def test_bad_file_is_refused_and_leaves_no_trace(box):
    before = box.query("select count(*), max(_loaded_at) from raw.scms_delivery_history")
    box.arrive("z_bad", [box.rows[0], box.rows[0]])
    with pytest.raises(RuntimeError, match="unique"):
        box.run("ingest")
    (box.incoming / "scms_delivery_history__z_bad.csv").unlink()
    assert box.query("select count(*), max(_loaded_at) from raw.scms_delivery_history") == before
