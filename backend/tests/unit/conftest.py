import pytest


@pytest.fixture(autouse=True)
def offline_by_default(monkeypatch):
    monkeypatch.delenv("CODE_AGENT_PROVIDER", raising=False)
    monkeypatch.delenv("CODE_AGENT_API_URL", raising=False)
    monkeypatch.delenv("CODE_AGENT_API_KEY", raising=False)
