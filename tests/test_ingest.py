import pytest
import yaml

from procure.config import SOURCE_DIR
from procure.ingest import SourceContractError, read_source, run, snake

ENTRY = yaml.safe_load((SOURCE_DIR / "MANIFEST.yml").read_text())["sources"][0]


def test_column_names():
    assert snake("PO / SO #") == "po_so_number"
    assert snake("Unit of Measure (Per Pack)") == "unit_of_measure_per_pack"


def test_reload_is_skipped():
    assert {r["status"] for r in run()} == {"skipped"}


def test_changed_file_is_refused(tmp_path):
    (tmp_path / ENTRY["file"]).write_bytes((SOURCE_DIR / ENTRY["file"]).read_bytes() + b"\n")
    with pytest.raises(SourceContractError, match="checksum"):
        read_source(ENTRY, tmp_path)


def test_wrong_row_count_is_refused():
    with pytest.raises(SourceContractError, match="rows"):
        read_source({**ENTRY, "expected_rows": 1})
