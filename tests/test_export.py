import duckdb
import pytest

from procure.config import EXPORT_DIR
from procure.db import query
from procure.export import TABLES


@pytest.mark.parametrize("table", TABLES)
def test_exported_files_match_the_warehouse(table):
    expected = query(f"select count(*) as n from {table}")["n"][0]
    columns = list(query(f"select * from {table} limit 0").columns)
    for kind in ("parquet", "csv"):
        path = EXPORT_DIR / f"{table.split('.')[1]}.{kind}"
        exported = duckdb.sql(f"select * from read_{kind}('{path}')")
        assert exported.columns == columns
        assert len(exported) == expected
