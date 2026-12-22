"""REST API over the warehouse, model scores and agent. Run: uvicorn procure.api:app"""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from .agent.graph import DailyLimitReached, ProcurementAgent
from .config import AGENT_MODEL
from .db import query

log = logging.getLogger(__name__)
app = FastAPI(title="Procurement Intelligence API", version="1.0.0")
Limit = Annotated[int, Query(ge=1, le=200)]


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    thread_id: str | None = None


class Decision(BaseModel):
    thread_id: str
    approved: bool
    approved_by: str = Field(min_length=1, max_length=100)


@lru_cache
def agent() -> ProcurementAgent:
    return ProcurementAgent()


def rows(sql: str, params: list | None = None) -> list[dict]:
    frame = query(sql, params)
    return frame.astype(object).where(frame.notna(), None).to_dict("records")


@app.get("/health")
def health():
    loaded = rows("select source, row_count, loaded_at from raw.load_audit order by loaded_at desc limit 5")
    return {"status": "ok", "agent": AGENT_MODEL or "offline rules", "loads": loaded}


@app.get("/suppliers")
def suppliers(limit: Limit = 20):
    return rows("select * from marts.mart_supplier_scorecard order by spend_usd desc limit ?", [limit])


@app.get("/price-opportunities")
def price_opportunities(limit: Limit = 20):
    return rows("select * from marts.mart_price_opportunities order by opportunity_usd desc limit ?", [limit])


@app.get("/late-risk/{line_id}")
def late_risk(line_id: int):
    found = rows("select * from ml.late_risk_scores where line_id = ?", [line_id])
    if not found:
        raise HTTPException(
            404, "No score for this line. Scores start in January 2014 and skip quarters under 30 lines."
        )
    return found[0]


@app.post("/agent/ask")
def ask(body: Question):
    try:
        return agent().ask(body.question, body.thread_id)
    except DailyLimitReached as err:
        raise HTTPException(429, str(err)) from None
    except Exception as err:
        log.exception("agent failed")
        raise HTTPException(502, "The agent could not answer. The server log has the details.") from err


@app.post("/agent/decide")
def decide(body: Decision):
    try:
        return agent().decide(body.thread_id, body.approved, body.approved_by)
    except KeyError:
        raise HTTPException(404, "Nothing is waiting for approval on this thread.") from None
