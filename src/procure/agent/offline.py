"""A rule-based stand-in for the language model, used when AGENT_MODEL is not set.

It keeps the demo and the tests free, repeatable and offline. It recognizes a fixed set of questions; anything else
gets an honest "I can't answer that without a model". It returns the same message types as a chat model, so the
graph, tools, guardrails and approval step are identical in both modes.
"""

import json
import re
import uuid

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

QUERIES = {
    "late_suppliers": """select supplier_parent, lines, late_rate, avg_days_late_when_late, spend_usd
        from marts.mart_supplier_scorecard where has_enough_history order by late_rate desc limit 5""",
    "top_suppliers": """select supplier_parent, spend_usd, spend_share, late_rate
        from marts.mart_supplier_scorecard order by spend_usd desc limit 5""",
    "price": """select item_description, brand, price_gap_type, spend_usd, opportunity_usd
        from marts.mart_price_opportunities order by opportunity_usd desc limit 5""",
    "risk": """select f.line_id, d.supplier_parent, f.country, f.scheduled_date, f.line_value_usd, r.late_risk
        from ml.late_risk_scores r join marts.fct_shipment_lines f using (line_id)
        join marts.dim_supplier d using (supplier_key)
        where r.quarter = (select max(quarter) from ml.late_risk_scores)
        order by r.late_risk desc limit 5""",
    "forecast": "select * from ml.spend_forecast order by month_start",
    "quality": "select * from marts.mart_data_quality order by affected_pct desc limit 5",
    "country": """select country, count(*) as lines, avg(is_late::int) as late_rate, sum(line_value_usd) as spend_usd
        from marts.fct_shipment_lines group by country having count(*) >= 100 order by late_rate desc limit 5""",
}
# Checked in order; the first match wins.
RULES = [
    ("forecast", r"forecast|next (month|quarter)|predict.*spend"),
    ("risk", r"\brisk|likely to be late|at risk"),
    ("quality", r"data quality|missing|data gaps?|trust the data"),
    ("price", r"sav(e|ing)|overpa|price|benchmark"),
    ("country", r"countr(y|ies)"),
    ("late_suppliers", r"late|delay|on.time|worst supplier"),
    ("top_suppliers", r"(top|biggest|largest|most).*(supplier|vendor|spend)|spend.*supplier"),
]
PROPOSE = re.compile(
    r"(?:propose|draft|open|schedule) .*?(price review|performance meeting|expedite).*? "
    r"(?:with|for) (?P<supplier>.+?)[.?!]*$",
    re.I,
)
REVIEW = re.compile(
    r"(?:how is|review|tell me about|scorecard for) (?P<supplier>.+?)(?: doing| performing)?[.?!]*$", re.I
)


def usd(value) -> str:
    value = float(value or 0)
    return f"${value / 1e6:,.1f}M" if abs(value) >= 1e6 else f"${value / 1e3:,.0f}K"


def _call(name: str, **args) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": uuid.uuid4().hex}])


class OfflinePlanner:
    def invoke(self, messages) -> AIMessage:
        last = messages[-1]
        if isinstance(last, ToolMessage):
            question = next(m.content for m in reversed(messages) if isinstance(m, HumanMessage))
            return AIMessage(content=self._answer(question, last))
        return self._plan(last.content)

    def _plan(self, question: str) -> AIMessage:
        if match := PROPOSE.search(question):
            return _call(
                "propose_action",
                supplier=match["supplier"].strip(),
                action=match[1].lower().replace(" ", "_"),
                reason=f"Requested by user: {question}",
            )
        intent = self._intent(question)
        if intent:
            return _call("run_sql", sql=QUERIES[intent])
        if match := REVIEW.search(question):
            return _call("supplier_review", supplier=match["supplier"].strip())
        return AIMessage(
            content=(
                "I can't answer that in offline mode. Try late suppliers, top suppliers, prices, delivery risk, "
                "countries, the forecast or data quality, or set AGENT_MODEL to use a language model."
            )
        )

    @staticmethod
    def _intent(question: str) -> str | None:
        return next((name for name, rule in RULES if re.search(rule, question, re.I)), None)

    def _answer(self, question: str, result: ToolMessage) -> str:
        data = json.loads(result.content)
        if result.name == "propose_action":
            state = "recorded" if data["status"] == "recorded" else "not recorded because it was declined"
            return f"The {data['action'].replace('_', ' ')} for {data['supplier']} was {state}."
        if isinstance(data, dict) and "error" in data:
            return f"The query was rejected: {data['error']}"
        if not data:
            return "I found no matching records."
        first = data[0]
        if result.name == "supplier_review":
            return (
                f"{first['supplier_parent']}: {usd(first['spend_usd'])} spend over {first['lines']:,} lines, "
                f"{first['late_rate']:.1%} late, {usd(first['above_benchmark_usd'])} above benchmark price. "
                f"Status: {first['status']}."
            )
        return getattr(self, f"_say_{self._intent(question)}")(data)

    @staticmethod
    def _say_late_suppliers(d):
        rows = "; ".join(f"{r['supplier_parent']} {r['late_rate']:.1%}" for r in d)
        return f"Highest late rates among suppliers with 30 or more lines: {rows}."

    @staticmethod
    def _say_top_suppliers(d):
        rows = "; ".join(f"{r['supplier_parent']} {usd(r['spend_usd'])}" for r in d)
        return f"Largest direct suppliers by spend: {rows}. Together they hold {sum(r['spend_share'] for r in d):.0%}."

    @staticmethod
    def _say_price(d):
        rows = "; ".join(
            f"{r['item_description']} ({r['brand']}, {r['price_gap_type'].lower()}) {usd(r['opportunity_usd'])}"
            for r in d
        )
        return f"Largest amounts paid above benchmark: {rows}. These are upper bounds, not confirmed savings."

    @staticmethod
    def _say_risk(d):
        rows = "; ".join(
            f"line {r['line_id']} from {r['supplier_parent']} to {r['country']} {r['late_risk']:.0%}" for r in d
        )
        return f"Lines most likely to be late in the latest scored quarter: {rows}."

    @staticmethod
    def _say_forecast(d):
        rows = "; ".join(
            f"{r['month_start'][:7]} {usd(r['forecast_usd'])} ({usd(r['low_usd'])} to {usd(r['high_usd'])})" for r in d
        )
        return f"Spend forecast with 80% range: {rows}."

    @staticmethod
    def _say_quality(d):
        rows = "; ".join(f"{r['check_name']} {r['affected_pct']:.1%}" for r in d)
        return f"Largest known gaps in the source: {rows}."

    @staticmethod
    def _say_country(d):
        rows = "; ".join(f"{r['country']} {r['late_rate']:.1%}" for r in d)
        return f"Highest late rates among countries with 100 or more lines: {rows}."
