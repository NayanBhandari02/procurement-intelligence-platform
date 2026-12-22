"""Load source files into the `raw` schema, one row at a time where it matters.

The published file is the starting point. After that, drop a file named `<source>__<anything>.csv` into
data/incoming and only its new or changed rows are written. Each file is loaded once, in name order, inside a
transaction, so a bad file leaves the warehouse untouched. Every column stays as text, exactly as published.
"""

import csv
import hashlib
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import yaml

from .config import INCOMING_DIR, SOURCE_DIR
from .db import connect

log = logging.getLogger(__name__)


class SourceContractError(ValueError):
    """A source file does not match what is expected of it."""


def snake(name: str) -> str:
    out = "".join(ch.lower() if ch.isalnum() else "_" for ch in name.replace("#", "number"))
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")


def manifest(source_dir: Path = SOURCE_DIR) -> list[dict]:
    return yaml.safe_load((source_dir / "MANIFEST.yml").read_text())["sources"]


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_file(path: Path, key: str) -> pd.DataFrame:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    if len(rows) < 2:
        raise SourceContractError(f"{path.name}: no data rows")
    header = [snake(c) for c in rows[0]]
    if key not in header:
        raise SourceContractError(f"{path.name}: key column {key} is missing")
    if any(len(r) != len(header) for r in rows[1:]):
        raise SourceContractError(f"{path.name}: some rows have the wrong number of columns")
    frame = pd.DataFrame(rows[1:], columns=header, dtype="string")
    if frame[key].str.strip().eq("").any() or frame[key].duplicated().any():
        raise SourceContractError(f"{path.name}: {key} must be filled in and unique")
    return frame


def read_source(entry: dict, source_dir: Path = SOURCE_DIR) -> pd.DataFrame:
    """Read the published file and check it against the manifest."""
    path = source_dir / entry["file"]
    if (digest := file_hash(path)) != entry["sha256"]:
        raise SourceContractError(f"{entry['name']}: checksum mismatch, got {digest}")
    frame = read_file(path, entry["key"])
    if len(frame.columns) != entry["expected_columns"]:
        raise SourceContractError(f"{entry['name']}: expected {entry['expected_columns']} columns")
    if "expected_rows" in entry and len(frame) != entry["expected_rows"]:
        raise SourceContractError(f"{entry['name']}: expected {entry['expected_rows']} rows, got {len(frame)}")
    return frame


def merge(con, name: str, key: str, frame: pd.DataFrame, path: Path) -> dict:
    """Insert new keys, replace rows whose content changed, leave the rest alone."""
    columns = list(frame.columns)
    table = f"raw.{name}"
    exists = con.execute(
        "select count(*) from information_schema.tables where table_schema = 'raw' and table_name = ?", [name]
    ).fetchall()[0][0]
    if exists:
        current = [c[0] for c in con.execute(f"describe {table}").fetchall() if not c[0].startswith("_")]
        if set(current) != set(columns):
            odd = sorted(set(current) ^ set(columns))
            raise SourceContractError(f"{path.name}: columns differ from {name}: {', '.join(odd)}")

    frame = frame.assign(_row_hash=pd.util.hash_pandas_object(frame[sorted(columns)], index=False).astype(str))
    # Later loads always get a later time, even if the clock steps back, because dbt uses it to spot new rows.
    previous = con.execute("select max(loaded_at) from raw.load_audit").fetchall()[0][0]
    now = datetime.now(UTC).replace(tzinfo=None)
    if previous and now <= previous:
        now = previous + timedelta(microseconds=1)

    con.register("frame_in", frame)
    con.execute("begin")
    try:
        if not exists:
            con.execute(
                f"create table {table} as select *, cast(null as varchar) as _source_file, "
                "cast(null as timestamp) as _loaded_at from frame_in limit 0"
            )
        updated = con.execute(
            f"select count(*) from frame_in f join {table} t using ({key}) where f._row_hash <> t._row_hash"
        ).fetchall()[0][0]
        unchanged = con.execute(
            f"select count(*) from frame_in f join {table} t using ({key}) where f._row_hash = t._row_hash"
        ).fetchall()[0][0]
        con.execute(f"delete from {table} t using frame_in f where t.{key} = f.{key} and t._row_hash <> f._row_hash")
        con.execute(
            f"insert into {table} by name select f.*, ? as _source_file, cast(? as timestamp) as _loaded_at "
            f"from frame_in f where f.{key} not in (select {key} from {table})",
            [path.name, now],
        )
        counts = {"inserted": len(frame) - updated - unchanged, "updated": updated, "unchanged": unchanged}
        con.execute(
            "insert into raw.load_audit values (?, ?, ?, ?, ?, ?, ?, ?)",
            [name, path.name, file_hash(path), len(frame), *counts.values(), now],
        )
        con.execute("commit")
    except Exception:
        con.execute("rollback")
        raise
    finally:
        con.unregister("frame_in")
    return counts


def run() -> list[dict]:
    results = []
    with connect(read_only=False) as con:
        con.execute("create schema if not exists raw")
        con.execute(
            "create table if not exists raw.load_audit (source varchar, file varchar, sha256 varchar, "
            "row_count bigint, inserted bigint, updated bigint, unchanged bigint, loaded_at timestamp)"
        )
        entries = manifest()
        known = {e["name"] for e in entries}
        for path in sorted(INCOMING_DIR.glob("*.csv")) if INCOMING_DIR.exists() else []:
            if path.name.split("__")[0] not in known or "__" not in path.name:
                raise SourceContractError(f"{path.name}: name it <source>__<label>.csv, for {', '.join(sorted(known))}")
        for entry in entries:
            name = entry["name"]
            for path in [SOURCE_DIR / entry["file"], *sorted(INCOMING_DIR.glob(f"{name}__*.csv"))]:
                seen = con.execute(
                    "select count(*) from raw.load_audit where source = ? and sha256 = ?", [name, file_hash(path)]
                ).fetchall()[0][0]
                if seen:
                    results.append({"source": name, "file": path.name, "status": "skipped"})
                    continue
                published = path.parent == SOURCE_DIR
                frame = read_source(entry) if published else read_file(path, entry["key"])
                counts = merge(con, name, entry["key"], frame, path)
                log.info("%s: %s", path.name, ", ".join(f"{v:,} {k}" for k, v in counts.items()))
                results.append({"source": name, "file": path.name, "status": "loaded", **counts})
    return results
