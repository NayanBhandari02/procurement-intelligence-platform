"""Remember what was last built, so each step can tell whether it has anything to do."""

import hashlib
import json
from pathlib import Path

from .config import BUILD_DIR, INCOMING_DIR, LAST_COMPLETE_MONTH, SOURCE_DIR, WAREHOUSE_DIR

STATE_FILE = BUILD_DIR / "state.json"
CODE_DIR = Path(__file__).parent
KINDS = {".py", ".sql", ".yml", ".csv"}
SKIP = {"target", "logs", "dbt_packages", "__pycache__"}


def fingerprint(*folders: Path) -> str:
    digest = hashlib.sha256(LAST_COMPLETE_MONTH.encode())
    for folder in folders:
        for path in sorted(folder.rglob("*")) if folder.exists() else []:
            inside = path.relative_to(folder)
            if path.is_file() and path.suffix in KINDS and not SKIP & set(inside.parts):
                digest.update(inside.as_posix().encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def warehouse_code() -> str:
    return fingerprint(WAREHOUSE_DIR)


def everything() -> str:
    """Changes when any data file, model or line of pipeline code changes."""
    return fingerprint(SOURCE_DIR, INCOMING_DIR, WAREHOUSE_DIR, CODE_DIR)


def get(key: str) -> str | None:
    return json.loads(STATE_FILE.read_text()).get(key) if STATE_FILE.exists() else None


def put(key: str, value: str) -> None:
    current = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(current | {key: value}, indent=2))
