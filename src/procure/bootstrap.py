"""Build the warehouse if it is missing or out of date. Lets a hosted app start from a fresh checkout."""

import subprocess
import sys

from . import state
from .config import DB_PATH


def needs_build() -> bool:
    return not DB_PATH.exists() or state.get("complete") != state.everything()


def ensure_built() -> None:
    if needs_build():
        done = subprocess.run([sys.executable, "-m", "procure.pipeline"], capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError("The pipeline failed:\n" + (done.stdout + done.stderr)[-3000:])
