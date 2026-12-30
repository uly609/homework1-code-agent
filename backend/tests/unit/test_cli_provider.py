import subprocess
from unittest.mock import Mock

import pytest
from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.provider import (
    AntigravityCLIProvider,
    CodexCLIProvider,
    FakeCodeAgentProvider,
    build_provider,
)


def test_cli_opt_in(monkeypatch):
    monkeypatch.setenv("CODE_AGENT_PROVIDER", "codex")
    assert isinstance(build_provider(), CodexCLIProvider)
    monkeypatch.setenv("CODE_AGENT_PROVIDER", "agy")
    assert isinstance(build_provider(), AntigravityCLIProvider)
    monkeypatch.setenv("CODE_AGENT_PROVIDER", "antigravity")
    assert isinstance(build_provider(), AntigravityCLIProvider)
    monkeypatch.setenv("CODE_AGENT_PROVIDER", "offline")
    assert isinstance(build_provider(), FakeCodeAgentProvider)


@pytest.mark.asyncio
async def test_cli_transport(monkeypatch):
    monkeypatch.setenv("CODE_AGENT_API_KEY", "dummy-secret")
    monkeypatch.setattr("shutil.which", lambda _: "/bin/codex")
    execute = Mock(return_value=subprocess.CompletedProcess([], 0, '{"answer":"有效"}'))
    monkeypatch.setattr("subprocess.run", execute)
    response = await CodexCLIProvider().complete("sample-code")
    args = execute.call_args.args[0]
    opts = execute.call_args.kwargs
    assert "read-only" in args and "--ephemeral" in args
    assert "sample-code" not in str(args) and "sample-code" in opts["input"]
    assert "CODE_AGENT_API_KEY" not in opts["env"]
    assert response.provider == "codex_cli" and not response.degraded


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["cli_missing", "cli_failed", "cli_timeout"])
async def test_cli_fallback(monkeypatch, reason):
    monkeypatch.setattr(
        "shutil.which", lambda _: None if reason == "cli_missing" else "codex"
    )
    failure = (
        subprocess.TimeoutExpired("codex", 90) if reason == "cli_timeout" else OSError()
    )
    monkeypatch.setattr("subprocess.run", Mock(side_effect=failure))
    agent = CodeReviewAgent(provider=CodexCLIProvider(), memory=ConversationMemory())
    result = await agent.run(CodeAgentRequest(code="x=1/0"))
    assert result.degraded_mode == [reason] and result.issues[0].rule_id == "PY005"


@pytest.mark.asyncio
async def test_antigravity_cli_transport_and_fallback(monkeypatch):
    monkeypatch.setenv("CODE_AGENT_API_KEY", "dummy-secret")
    monkeypatch.setattr(AntigravityCLIProvider, "_resolve_executable", staticmethod(lambda: "/usr/local/bin/agy"))
    execute = Mock(return_value=subprocess.CompletedProcess([], 0, '{"answer":"有效"}'))
    monkeypatch.setattr("subprocess.run", execute)
    response = await AntigravityCLIProvider().complete("sample-agy-code")
    args = execute.call_args.args[0]
    opts = execute.call_args.kwargs
    assert "--print" in args and "--sandbox" in args
    assert "sample-agy-code" not in str(args) and "sample-agy-code" in opts["input"]
    assert "CODE_AGENT_API_KEY" not in opts["env"]
    assert response.provider == "antigravity_cli" and not response.degraded

    # Missing CLI falls back cleanly to static analysis
    monkeypatch.setattr(AntigravityCLIProvider, "_resolve_executable", staticmethod(lambda: None))
    agent = CodeReviewAgent(provider=AntigravityCLIProvider(), memory=ConversationMemory())
    degraded = await agent.run(CodeAgentRequest(code="x=1/0"))
    assert degraded.degraded_mode == ["cli_missing"] and degraded.issues[0].rule_id == "PY005"
