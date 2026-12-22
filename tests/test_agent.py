import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from langchain_core.messages import AIMessage

from procure.agent import sql_guard, tools
from procure.agent.check import GOLDEN
from procure.agent.graph import DailyLimit, DailyLimitReached, ProcurementAgent
from procure.db import query

BLOCKED = [
    "delete from marts.dim_item",
    "drop table marts.dim_item",
    "select 1; select 2",
    "select * from raw.scms_delivery_history",
    "select * from read_csv('/etc/passwd')",
    "select * from '/etc/passwd'",
    "select * from information_schema.tables",
    "copy marts.dim_item to '/tmp/x.csv'",
    "attach '/tmp/x.db'",
    "pragma database_list",
    "with x as (select * from raw.load_audit) select * from x",
    "select (select count(*) from raw.load_audit)",
    "with raw_data as (select 1) select * from raw.raw_data",
    "not sql at all (",
]


@pytest.mark.parametrize("sql", BLOCKED)
def test_unsafe_sql_is_blocked(sql):
    with pytest.raises(sql_guard.UnsafeQuery):
        sql_guard.check(sql)


def test_file_functions_fail_even_if_the_parser_misses_them():
    with pytest.raises(Exception):  # noqa: B017
        sql_guard.run("select content from (select read_text('/etc/passwd') as content)")


def test_safe_sql_runs_and_is_capped():
    assert len(sql_guard.run("with a as (select * from marts.fct_shipment_lines) select line_id from a")) == 200


@pytest.mark.parametrize("question,truth", GOLDEN)
def test_answers_match_the_warehouse(agent, question, truth):
    answer = agent.ask(question)["answer"]
    for expected in query(truth)["v"]:
        assert expected in answer


def test_unknown_question_is_not_guessed(agent):
    assert "can't answer" in agent.ask("What is the weather in Dallas?")["answer"]


@pytest.mark.parametrize("approved", [True, False])
def test_action_waits_for_a_person(agent, approved):
    reply = agent.ask("Schedule a performance meeting with Aurobindo Pharma")
    assert reply["answer"] is None and reply["needs_approval"]["supplier"] == "Aurobindo Pharma"
    assert not tools.ACTION_LOG.exists()
    done = agent.decide(reply["thread_id"], approved, "tester")
    assert done["needs_approval"] is None
    assert tools.ACTION_LOG.exists() is approved


def test_cannot_decide_twice(agent):
    reply = agent.ask("Schedule a performance meeting with Cipla")
    agent.decide(reply["thread_id"], True, "tester")
    with pytest.raises(KeyError):
        agent.decide(reply["thread_id"], True, "tester")


class ScriptedModel:
    """Plays back a language model that tries a forbidden query, reads the error, then corrects itself."""

    def __init__(self):
        call = lambda sql, i: AIMessage(  # noqa: E731
            content="", tool_calls=[{"name": "run_sql", "args": {"sql": sql}, "id": str(i)}]
        )
        self.replies = iter(
            [call("select * from raw.load_audit", 1), call("select count(*) as n from marts.fct_shipment_lines", 2)]
        )
        self.seen = []

    def invoke(self, messages):
        self.seen.append(messages[-1].content)
        return next(self.replies, AIMessage(content="There are 10,324 lines."))


def test_model_sees_rejection_and_recovers(agent):
    model = ScriptedModel()
    result = ProcurementAgent(model).ask("How many lines?")
    assert "not approved" in model.seen[1]
    assert json.loads(model.seen[2]) == [{"n": 10324}]
    assert result["answer"] == "There are 10,324 lines."
    assert len(tools.AUDIT_LOG.read_text().splitlines()) == 2


def test_queries_can_run_at_the_same_time():
    """Models often ask for several queries at once, and so do several visitors."""
    with ThreadPoolExecutor(8) as pool:
        frames = list(pool.map(sql_guard.run, ["select line_id from marts.fct_shipment_lines"] * 40))
    assert {len(f) for f in frames} == {200}


class FixedModel:
    def __init__(self, reply):
        self.reply = reply

    def invoke(self, messages):
        return self.reply.model_copy(update={"id": None})  # LangGraph would treat a repeated ID as an edit


@pytest.mark.parametrize(
    "stop_reason,text,expected",
    [("refusal", "", "declined"), ("max_tokens", "The top", "cut off"), ("end_turn", "", "no answer")],
)
def test_incomplete_replies_are_explained(stop_reason, text, expected):
    reply = AIMessage(content=text, response_metadata={"stop_reason": stop_reason})
    assert expected in ProcurementAgent(FixedModel(reply)).ask("Anything")["answer"]


def test_a_model_that_never_finishes_is_stopped(agent):
    call = {"name": "run_sql", "args": {"sql": "select 1 as n from marts.dim_date limit 1"}, "id": "1"}
    result = ProcurementAgent(FixedModel(AIMessage(content="", tool_calls=[call]))).ask("Anything")
    assert "ran out of steps" in result["answer"]


def test_daily_limit_applies_to_language_models_only(agent):
    limited = ProcurementAgent(FixedModel(AIMessage(content="Hello")))
    limited.limit = DailyLimit(2)
    limited.ask("One"), limited.ask("Two")
    with pytest.raises(DailyLimitReached):
        limited.ask("Three")
    assert agent.limit is None
