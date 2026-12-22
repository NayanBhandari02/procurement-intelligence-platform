import pytest

from procure.config import DB_PATH


@pytest.fixture(scope="session", autouse=True)
def built_warehouse():
    if not DB_PATH.exists():
        pytest.exit("Build the warehouse first: python -m procure.pipeline", returncode=2)


@pytest.fixture
def agent(tmp_path, monkeypatch):
    from procure.agent import tools
    from procure.agent.graph import ProcurementAgent
    from procure.agent.offline import OfflinePlanner

    monkeypatch.setattr(tools, "AUDIT_LOG", tmp_path / "audit.jsonl")
    monkeypatch.setattr(tools, "ACTION_LOG", tmp_path / "actions.jsonl")
    return ProcurementAgent(OfflinePlanner())
