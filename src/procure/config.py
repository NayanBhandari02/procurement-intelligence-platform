"""Paths and settings. Everything can be overridden with environment variables."""

import os
from pathlib import Path

os.environ.setdefault("MLFLOW_DISABLE_TELEMETRY", "true")
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

ROOT = Path(os.getenv("PROCURE_ROOT", Path(__file__).resolve().parents[2]))
SOURCE_DIR = Path(os.getenv("PROCURE_SOURCE_DIR", ROOT / "data" / "source"))
INCOMING_DIR = Path(os.getenv("PROCURE_INCOMING_DIR", ROOT / "data" / "incoming"))
BUILD_DIR = Path(os.getenv("PROCURE_BUILD_DIR", ROOT / "build"))
DB_PATH = Path(os.getenv("PROCURE_DB", BUILD_DIR / "procurement.duckdb"))
MODEL_DIR = BUILD_DIR / "models"
EXPORT_DIR = BUILD_DIR / "bi_exports"
EDA_DIR = BUILD_DIR / "eda"
AUDIT_LOG = BUILD_DIR / "agent_audit.jsonl"
WAREHOUSE_DIR = ROOT / "warehouse"
MLFLOW_URI = os.getenv("MLFLOW_TRACKING_URI", f"sqlite:///{BUILD_DIR / 'mlflow.db'}")

# "anthropic:claude-sonnet-5-6", "azure_openai:<deployment>", ... Unset = built-in rule-based planner.
AGENT_MODEL = os.getenv("AGENT_MODEL", "")
# Every question to a language model costs money, and a public dashboard lets anyone ask. Counted per running app.
AGENT_DAILY_LIMIT = int(os.getenv("AGENT_DAILY_LIMIT") or 100)

# Late-risk scores must be usable this many days before the scheduled delivery.
PREDICTION_LEAD_DAYS = 30
# Models are chosen on earlier data only. Nothing from this date on may guide a design choice.
TEST_START = "2014-01-01"
# Later months are treated as incomplete. In the published file, deliveries fall away sharply after this one.
# Move it forward when newer data has been loaded.
LAST_COMPLETE_MONTH = os.getenv("PROCURE_LAST_COMPLETE_MONTH", "2015-09-01")
