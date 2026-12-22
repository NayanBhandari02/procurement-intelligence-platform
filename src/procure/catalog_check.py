"""Governance gate: every published table needs an owner and classification, every column a description."""

import yaml

from .config import WAREHOUSE_DIR
from .db import query


def problems() -> list[str]:
    doc = yaml.safe_load((WAREHOUSE_DIR / "models" / "marts" / "_marts.yml").read_text())
    listed = {m["name"]: m for m in doc["models"]}
    actual = query("select table_name, column_name from information_schema.columns where table_schema = 'marts'")
    found = []
    for table, group in actual.groupby("table_name"):
        model = listed.get(table)
        if model is None:
            found.append(f"{table}: not in the catalog")
            continue
        found += [f"{table}: no {key}" for key in ("owner", "classification") if not model.get("meta", {}).get(key)]
        described = {c["name"] for c in model["columns"] if c.get("description")}
        found += [f"{table}.{col}: no description" for col in group["column_name"] if col not in described]
        found += [f"{table}.{col}: in the catalog but not the table" for col in described - set(group["column_name"])]
    return found


def run() -> None:
    if found := problems():
        raise SystemExit("Catalog check failed:\n" + "\n".join(found))
