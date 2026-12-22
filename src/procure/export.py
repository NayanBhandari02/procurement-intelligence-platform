"""Write the star schema as Parquet and CSV for Power BI, Tableau or Excel."""

from .config import EXPORT_DIR
from .db import connect

TABLES = [
    "marts.fct_shipment_lines",
    "marts.dim_supplier",
    "marts.dim_item",
    "marts.dim_date",
    "marts.mart_data_quality",
    "ml.late_risk_scores",
    "ml.spend_forecast",
]


def run() -> list[str]:
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    names = []
    with connect() as con:
        for table in TABLES:
            name = table.split(".")[1]
            con.execute(f"copy {table} to '{EXPORT_DIR / name}.parquet' (format parquet)")
            con.execute(f"copy {table} to '{EXPORT_DIR / name}.csv' (header)")
            names.append(name)
    return names
