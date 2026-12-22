from contextlib import contextmanager

import duckdb
import pandas as pd

from .config import DB_PATH


@contextmanager
def connect(read_only: bool = True):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=read_only)
    try:
        yield con
    finally:
        con.close()


def query(sql: str, params: list | None = None) -> pd.DataFrame:
    with connect() as con:
        return con.execute(sql, params or []).df()


def write_table(name: str, frame: pd.DataFrame) -> None:
    """Replace `schema.table` with the contents of a DataFrame."""
    schema = name.split(".")[0]
    with connect(read_only=False) as con:
        con.execute(f"create schema if not exists {schema}")
        con.register("frame_in", frame)
        con.execute(f"create or replace table {name} as select * from frame_in")
