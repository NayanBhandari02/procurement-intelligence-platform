from fastapi.testclient import TestClient

from procure.agent.graph import DailyLimitReached
from procure.api import app

client = TestClient(app)


def test_health_and_reads():
    assert client.get("/health").json()["status"] == "ok"
    assert len(client.get("/suppliers?limit=5").json()) == 5
    assert client.get("/price-opportunities").status_code == 200
    assert client.get("/suppliers?limit=9999").status_code == 422


def test_late_risk_lookup():
    from procure.db import query

    line = int(query("select min(line_id) v from ml.late_risk_scores")["v"][0])
    assert 0 <= client.get(f"/late-risk/{line}").json()["late_risk"] <= 1
    assert client.get("/late-risk/-1").status_code == 404


def test_agent_approval_over_http(agent, monkeypatch):
    monkeypatch.setattr("procure.api.agent", lambda: agent)
    reply = client.post("/agent/ask", json={"question": "Schedule a performance meeting with Cipla"}).json()
    assert reply["needs_approval"]["action"] == "performance_meeting"
    body = {"thread_id": reply["thread_id"], "approved": False, "approved_by": "tester"}
    assert "declined" in client.post("/agent/decide", json=body).json()["answer"]
    assert client.post("/agent/decide", json=body).status_code == 404


def test_agent_errors_are_clean(monkeypatch):
    class Broken:
        def __init__(self, error):
            self.error = error

        def ask(self, *_):
            raise self.error

    for error, status in ((DailyLimitReached("limit reached"), 429), (RuntimeError("secret detail"), 502)):
        monkeypatch.setattr("procure.api.agent", lambda error=error: Broken(error))
        response = client.post("/agent/ask", json={"question": "Anything"})
        assert response.status_code == status and "secret" not in response.text
