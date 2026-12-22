"""Prove that incremental loading works: python -m procure.replay

Replays the real history as if it had arrived in batches: everything before 2015 first, then one file per
quarter. The result is compared, row by row, with a full rebuild. Runs in a temporary folder.
"""

import csv
import hashlib
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import duckdb
import yaml

from .config import SOURCE_DIR

NAME = "scms_delivery_history"


class Sandbox:
    """A separate copy of the pipeline's inputs and outputs."""

    def __init__(self, folder: Path):
        self.source, self.incoming, self.build = folder / "source", folder / "incoming", folder / "build"
        self.source.mkdir()
        self.incoming.mkdir()
        with (SOURCE_DIR / f"{NAME}.csv").open(encoding="utf-8-sig", newline="") as fh:
            self.header, *self.rows = list(csv.reader(fh))
        self.due = self.header.index("Scheduled Delivery Date")

    def period(self, row: list[str]) -> str:
        day = datetime.strptime(row[self.due], "%d-%b-%y")
        return "start" if day.year < 2015 else f"{day.year}Q{(day.month - 1) // 3 + 1}"

    def _write(self, path: Path, rows: list[list[str]]) -> None:
        with path.open("w", encoding="utf-8", newline="") as fh:
            csv.writer(fh).writerows([self.header, *rows])

    def publish(self, rows: list[list[str]]) -> None:
        """Write the starting file and a manifest that matches it."""
        path = self.source / f"{NAME}.csv"
        self._write(path, rows)
        doc = yaml.safe_load((SOURCE_DIR / "MANIFEST.yml").read_text())
        for entry in doc["sources"]:
            if entry["name"] == NAME:
                entry |= {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "expected_rows": len(rows)}
            else:
                (self.source / entry["file"]).write_bytes((SOURCE_DIR / entry["file"]).read_bytes())
        (self.source / "MANIFEST.yml").write_text(yaml.safe_dump(doc))

    def arrive(self, label: str, rows: list[list[str]]) -> None:
        self._write(self.incoming / f"{NAME}__{label}.csv", rows)

    def run(self, step: str, *flags: str) -> None:
        env = os.environ | {
            "PROCURE_SOURCE_DIR": str(self.source),
            "PROCURE_INCOMING_DIR": str(self.incoming),
            "PROCURE_BUILD_DIR": str(self.build),
            "PROCURE_DB": str(self.build / "procurement.duckdb"),
        }
        command = [sys.executable, "-m", "procure.pipeline", step, *flags]
        done = subprocess.run(command, env=env, capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)

    def query(self, sql: str) -> list[tuple]:
        with duckdb.connect(str(self.build / "procurement.duckdb"), read_only=True) as con:
            return con.execute(sql).fetchall()

    def fact(self) -> list[tuple]:
        """The fact table, rounded so the order of adding decimals does not count as a difference."""
        return self.query("""
            select columns(* exclude (freight_usd, benchmark_price_usd, price_vs_benchmark_pct, above_benchmark_usd)),
                round(freight_usd, 6), round(benchmark_price_usd, 6), round(price_vs_benchmark_pct, 9),
                round(above_benchmark_usd, 4)
            from marts.fct_shipment_lines order by line_id""")


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        box = Sandbox(Path(folder))
        batches: dict[str, list] = {}
        for row in box.rows:
            batches.setdefault(box.period(row), []).append(row)
        before: dict = {}
        for label in ["start", *sorted(k for k in batches if k != "start")]:
            box.publish(batches[label]) if label == "start" else box.arrive(label, batches[label])
            box.run("ingest")
            box.run("preprocess")
            after = {row[0]: row for row in box.fact()}
            touched = sum(before.get(k) != v for k, v in after.items())
            print(
                f"{label:<7} {len(batches[label]):>6,} rows arrived, {touched:>6,} of {len(after):,} new or different"
            )
            before = after
        incremental = box.fact()
        box.run("preprocess", "--full-refresh")
        same = incremental == box.fact()
        print("Matches a full rebuild." if same else "DOES NOT match a full rebuild.")
        sys.exit(0 if same else 1)


if __name__ == "__main__":
    main()
