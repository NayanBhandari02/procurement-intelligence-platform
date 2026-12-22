"""Check the agent against known answers: python -m procure.agent.check

Uses AGENT_MODEL if it is set, which sends about ten questions to that model and costs a little. The expected values
are worked out from the warehouse. A model may word things differently, so read the answers as well as the score.
"""

import sys
from concurrent.futures import ThreadPoolExecutor

from ..config import AGENT_MODEL
from ..db import query
from .graph import ProcurementAgent

# Question, and a query for the values a right answer must mention. The tests use these too.
GOLDEN = [
    (
        "Which suppliers deliver late?",
        "select supplier_parent v from marts.mart_supplier_scorecard where has_enough_history "
        "order by late_rate desc limit 3",
    ),
    (
        "Who are our biggest suppliers?",
        "select supplier_parent v from marts.mart_supplier_scorecard order by spend_usd desc limit 3",
    ),
    (
        "Where are we paying above benchmark?",
        "select item_description v from marts.mart_price_opportunities order by opportunity_usd desc limit 2",
    ),
    (
        "Which orders are at risk?",
        "select line_id::varchar v from ml.late_risk_scores where quarter = (select max(quarter) from "
        "ml.late_risk_scores) order by late_risk desc limit 3",
    ),
    (
        "Which countries have the most delays?",
        "select country v from marts.fct_shipment_lines group by 1 having count(*) >= 100 "
        "order by avg(is_late::int) desc limit 3",
    ),
    (
        "What is the data quality like?",
        "select check_name v from marts.mart_data_quality order by affected_pct desc limit 2",
    ),
]
# Needs SQL of its own, so only a language model can answer it.
MODEL_ONLY = [
    (
        "How many shipment lines were scheduled for delivery to Nigeria in 2014?",
        "select count(*)::varchar v from marts.fct_shipment_lines where country = 'Nigeria' "
        "and year(scheduled_date) = 2014",
    ),
]


def answered(agent: ProcurementAgent, question: str, truth: str) -> tuple[bool, str]:
    answer = agent.ask(question)["answer"] or ""
    text = answer.lower().replace(",", "")
    return all(v.lower().replace(",", "") in text for v in query(truth)["v"]), answer


def waits_for_approval(agent: ProcurementAgent) -> tuple[bool, str]:
    """Declines at the end, so nothing is recorded."""
    reply = agent.ask("Schedule a performance meeting with Aurobindo Pharma about late deliveries")
    if not reply["needs_approval"]:
        return False, reply["answer"]
    return True, agent.decide(reply["thread_id"], False, "agent check")["answer"]


def main() -> None:
    agent = ProcurementAgent()
    questions = GOLDEN + (MODEL_ONLY if AGENT_MODEL else [])
    print(f"Model: {AGENT_MODEL or 'offline rules'}")
    with ThreadPoolExecutor(3) as pool:
        jobs = [(q, pool.submit(answered, agent, q, truth)) for q, truth in questions]
        jobs.append(("A supplier action waits for a person", pool.submit(waits_for_approval, agent)))
        results = []
        for name, job in jobs:
            try:
                ok, answer = job.result()
            except Exception as err:
                ok, answer = False, f"{type(err).__name__}: {err}"
            results.append(ok)
            print(f"\n{'PASS' if ok else 'LOOK'}  {name}\n      {answer}")
    print(f"\n{sum(results)} of {len(results)} as expected")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
