"""What the agent can do: look up the catalog, query approved tables, review a supplier, propose an action."""

import json
from datetime import UTC, datetime
from typing import Literal

import yaml
from langchain_core.tools import tool
from langgraph.types import interrupt

from ..config import AUDIT_LOG, BUILD_DIR, WAREHOUSE_DIR
from . import sql_guard

ACTION_LOG = BUILD_DIR / "supplier_actions.jsonl"
ML_TABLES = {
    "ml.late_risk_scores": "Late-delivery risk per line_id from 2014 on: late_risk, risk_rank_pct, risk_band.",
    "ml.late_risk_metrics": "How well the risk model did compared with ranking by supplier late rate.",
    "ml.spend_forecast": "Next three months of spend: month_start, forecast_usd, low_usd, high_usd, method.",
}


def _append(path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as fh:
        fh.write(json.dumps({"at": datetime.now(UTC).isoformat(timespec="seconds"), **record}, default=str) + "\n")


def audit(name: str, args: dict, outcome: str) -> None:
    _append(AUDIT_LOG, {"tool": name, "args": args, "outcome": outcome})


def _records(frame) -> str:
    return frame.to_json(orient="records", date_format="iso", double_precision=4)


@tool
def describe_data() -> str:
    """List the tables and columns available, with what each one means. Call this before writing SQL."""
    doc = yaml.safe_load((WAREHOUSE_DIR / "models" / "marts" / "_marts.yml").read_text())
    lines = []
    for model in doc["models"]:
        lines.append(f"marts.{model['name']}: {model['description']}")
        lines += [f"  - {c['name']}: {c['description']}" for c in model["columns"]]
    lines += [f"{name}: {text}" for name, text in ML_TABLES.items()]
    audit("describe_data", {}, "ok")
    return "\n".join(lines)


@tool
def run_sql(sql: str) -> str:
    """Run one read-only DuckDB SELECT against schemas marts and ml. Returns up to 200 rows as JSON."""
    try:
        frame = sql_guard.run(sql)
    except Exception as err:  # returned to the model so it can correct the query
        audit("run_sql", {"sql": sql}, f"rejected: {err}")
        return json.dumps({"error": str(err)})
    audit("run_sql", {"sql": sql}, f"{len(frame)} rows")
    return _records(frame)


@tool
def supplier_review(supplier: str) -> str:
    """Scorecard for the supplier whose name best matches the text given."""
    from ..db import query

    frame = query(
        "select * from marts.mart_supplier_scorecard where contains(lower(supplier_parent), lower(?)) "
        "order by spend_usd desc limit 1",
        [supplier],
    )
    audit("supplier_review", {"supplier": supplier}, f"{len(frame)} rows")
    return _records(frame)


@tool
def propose_action(
    supplier: str, action: Literal["expedite", "price_review", "performance_meeting"], reason: str
) -> str:
    """Propose a follow-up with a supplier. A person must approve it before it is recorded."""
    proposal = {"supplier": supplier, "action": action, "reason": reason}
    decision = interrupt(proposal)  # pauses the graph until someone answers
    approved = isinstance(decision, dict) and decision.get("approved") is True
    audit("propose_action", proposal, "approved" if approved else "declined")
    if not approved:
        return json.dumps({"status": "declined", **proposal})
    _append(ACTION_LOG, {**proposal, "approved_by": decision.get("approved_by", "unknown")})
    return json.dumps({"status": "recorded", **proposal})


TOOLS = [describe_data, run_sql, supplier_review, propose_action]
