"""Run the pipeline: python -m procure.pipeline [step]. No step runs them all, in order.

Each step lives in its own file, listed in STEPS. When one fails, the log names the step and the file.

Runs are incremental. Files already loaded are skipped, only affected shipment lines are rewritten, and the model
steps run again only when their data or code changed. --full-refresh rebuilds everything from the raw tables.
"""

import argparse
import logging
import time
from importlib import import_module

from . import state
from .config import BUILD_DIR
from .db import query

log = logging.getLogger("procure.pipeline")

# Step name -> module. Airflow and CI run the same names in the same order; tests/test_pipeline.py checks that.
STEPS = {
    "ingest": "ingest",
    "preprocess": "preprocess",
    "catalog": "catalog_check",
    "eda": "eda",
    "features": "ml.features",
    "train": "ml.train",
    "evaluate": "ml.evaluate",
    "forecast": "ml.forecast",
    "export": "export",
}
# Model steps are skipped when nothing changed. Each may need an earlier one to be up to date.
MODEL_STEPS = {"features": None, "train": "features", "evaluate": "train", "forecast": None}


def model_version() -> str:
    newest = str(query("select max(loaded_at) as v from marts.fct_shipment_lines")["v"][0])
    return f"{newest}|{state.warehouse_code()}|{state.fingerprint(state.CODE_DIR / 'ml')}"


def run_step(name: str, full_refresh: bool = False) -> None:
    module = import_module(f".{STEPS[name]}", __package__)
    if name == "preprocess":
        module.run(full_refresh)
    elif name in MODEL_STEPS:
        version, needs = model_version(), MODEL_STEPS[name]
        if needs and state.get(f"{needs}_version") != version:
            raise RuntimeError(f"{needs} is missing or out of date. Run: python -m procure.pipeline {needs}")
        if not full_refresh and state.get(f"{name}_version") == version:
            log.info("%s skipped, data and model code unchanged", name)
            return
        module.run()
        state.put(f"{name}_version", version)
    else:
        module.run()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", nargs="?", choices=STEPS)
    parser.add_argument("--full-refresh", action="store_true", help="rebuild and retrain even if nothing changed")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("alembic").setLevel(logging.WARNING)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    inputs = state.everything()
    for name in [args.step] if args.step else STEPS:
        started = time.perf_counter()
        try:
            run_step(name, args.full_refresh)
        except (Exception, SystemExit):
            log.error("step '%s' FAILED, see src/procure/%s.py", name, STEPS[name].replace(".", "/"))
            raise
        log.info("%s finished in %.1fs", name, time.perf_counter() - started)
    if not args.step:
        state.put("complete", inputs)


if __name__ == "__main__":
    main()
