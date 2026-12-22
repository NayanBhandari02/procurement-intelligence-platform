"""Only let the agent read approved tables.

Three layers: the query is parsed and checked here, the connection is read-only, and file and network access is off.
"""

from threading import Lock

import pandas as pd
import sqlglot
from sqlglot import exp

from ..db import connect

ALLOWED_SCHEMAS = {"marts", "ml"}
MAX_ROWS = 200
_locking = Lock()


class UnsafeQuery(ValueError):
    pass


def check(sql: str) -> str:
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except sqlglot.errors.SqlglotError as err:
        raise UnsafeQuery(f"Could not parse the query: {err}") from err
    if len(statements) != 1:
        raise UnsafeQuery("Exactly one statement is allowed.")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise UnsafeQuery("Only SELECT queries are allowed.")
    if tree.find(exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Command, exp.Into):
        raise UnsafeQuery("Only SELECT queries are allowed.")
    ctes = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise UnsafeQuery("Table functions such as read_csv are not allowed.")
        if not table.db and table.name.lower() in ctes:
            continue
        if table.catalog or table.db.lower() not in ALLOWED_SCHEMAS:
            raise UnsafeQuery(f"Table {table.sql()} is not approved. Use schema marts or ml.")
    return tree.sql(dialect="duckdb")


def _lock_down(con) -> None:
    """Turn off file and network access, then lock the settings.

    DuckDB shares settings between open connections to the same file, so a query running at the same time may have
    locked them already. That is fine as long as access really is off.
    """
    with _locking:
        locked, access = con.execute(
            "select current_setting('lock_configuration'), current_setting('enable_external_access')"
        ).fetchone()
        if not locked:
            con.execute("set enable_external_access = false")
            con.execute("set lock_configuration = true")
        elif access:
            raise UnsafeQuery("File access could not be turned off.")


def run(sql: str) -> pd.DataFrame:
    safe = check(sql)
    with connect(read_only=True) as con:
        _lock_down(con)
        return con.execute(f"select * from ({safe}) as q limit {MAX_ROWS}").df()
