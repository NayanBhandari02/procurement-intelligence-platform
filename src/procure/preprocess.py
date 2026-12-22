"""Preprocessing: clean, type, join and test the raw tables with dbt. The SQL is in warehouse/models.

staging fixes types and names, intermediate shares freight and builds price benchmarks, marts is the star schema.
"""

import json
import logging
import os
import subprocess
import sys

from . import state
from .config import BUILD_DIR, DB_PATH, LAST_COMPLETE_MONTH, WAREHOUSE_DIR

log = logging.getLogger(__name__)


def run(full_refresh: bool = False) -> None:
    """dbt build runs seeds, models and tests together, and stops on the first broken dependency."""
    code = state.warehouse_code()
    # Old rows were written by the old SQL, so a change to it needs a full rebuild.
    rebuild = full_refresh or state.get("warehouse_code") != code
    log.info("mode: %s", "full rebuild" if rebuild else "incremental")
    command = [sys.executable, "-c", "import sys; from dbt.cli.main import cli; sys.exit(cli())", "build"]
    command += ["--project-dir", str(WAREHOUSE_DIR), "--profiles-dir", str(WAREHOUSE_DIR), "--quiet"]
    command += ["--target-path", str(BUILD_DIR / "dbt_target"), "--log-path", str(BUILD_DIR / "logs")]
    command += ["--vars", json.dumps({"last_complete_month": LAST_COMPLETE_MONTH})]
    command += ["--full-refresh"] if rebuild else []
    subprocess.run(command, check=True, env=os.environ | {"PROCURE_DB": str(DB_PATH)})
    state.put("warehouse_code", code)
