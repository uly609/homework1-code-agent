from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.provider import CodeAgentProvider, CodeAgentProviderError, ProviderReply
from app.code_agent.tools import build_registry


class StaticPlanProvider(CodeAgentProvider):
    def __init__(self, plan_content: str, synth_content: str = "模型建议：请修复所有问题。") -> None:
        self.plan_content = plan_content
        self.synth_content = synth_content
        self.calls = 0

    async def complete(self, prompt: str) -> ProviderReply:
        self.calls += 1
        if "You are the planning step" in prompt:
            return ProviderReply(content=self.plan_content, degraded=False, provider="mock_llm")
        return ProviderReply(content=self.synth_content, degraded=False, provider="mock_llm")


class FailingProvider(CodeAgentProvider):
    async def complete(self, prompt: str) -> ProviderReply:
        del prompt
        raise CodeAgentProviderError("upstream timeout")


@pytest.mark.asyncio
async def test_code_review_agent_runs_plan_tools_and_fake_provider(tmp_path) -> None:
    agent = CodeReviewAgent(memory=ConversationMemory(tmp_path / "memory.json"))
    response = await agent.run(
        CodeAgentRequest(
            task="review",
            code="def f(value=[]):\n    try:\n        return eval(value[0])\n    except:\n        return None\n",
        )
    )

    assert {item.tool_name for item in response.tool_results} == {
        "read_source",
        "summarize_structure",
        "analyze_python",
    }
    assert {item.rule_id for item in response.issues} == {"PY002", "PY003", "PY004"}
    assert response.metrics["syntax_valid"] is True
    assert response.metrics["function_count"] == 1
    assert "fake_code_agent_provider" in response.degraded_mode
    assert [item.event for item in response.trace] == [
        "input_received",
        "memory_loaded",
        "plan_created",
        "tool_executed",
        "tool_executed",
        "tool_executed",
        "answer_synthesized",
        "memory_saved",
    ]


@pytest.mark.asyncio
async def test_detects_security_unused_imports_and_complexity_rules(tmp_path) -> None:
    code = (
        "import os\n"
        "import pickle\n"
        "import subprocess\n"
        "\n"
        "API_KEY = 'sk-hardcoded-secret-12345'\n"
        "\n"
        "def complex_handler(a, b, c, d, e, f, g, h):\n"
        "    if a and b:\n"
        "        exec('print(1)')\n"
        "    if c:\n"
        "        subprocess.run('ls', shell=True)\n"
        "    if d:\n"
        "        pickle.loads(b'data')\n"
        "    if e or f:\n"
        "        return 1\n"
        "    if g and h:\n"
        "        return 2\n"
        "    return 0\n"
    )
    agent = CodeReviewAgent(memory=ConversationMemory(tmp_path / "memory.json"))
    response = await agent.run(CodeAgentRequest(task="review", code=code))
    rule_ids = {issue.rule_id for issue in response.issues}
    assert {"PY005", "PY006", "PY007", "PY008"}.issubset(rule_ids)
    # Errors must be sorted before warnings and info
    severities = [issue.severity for issue in response.issues]
    order = {"error": 0, "warning": 1, "info": 2}
    assert [order[s] for s in severities] == sorted(order[s] for s in severities)


@pytest.mark.asyncio
async def test_syntax_error_reports_py001_gracefully(tmp_path) -> None:
    agent = CodeReviewAgent(memory=ConversationMemory(tmp_path / "memory.json"))
    response = await agent.run(CodeAgentRequest(task="review", code="def broken(:\n    pass\n"))
    assert len(response.issues) == 1
    assert response.issues[0].rule_id == "PY001"
    assert response.issues[0].severity == "error"
    assert response.metrics["syntax_valid"] is False


@pytest.mark.asyncio
async def test_explain_and_refactor_tasks_produce_tailored_answers(tmp_path) -> None:
    agent = CodeReviewAgent(memory=ConversationMemory(tmp_path / "memory.json"))
    code = "def add(x: int, y: int) -> int:\n    return x + y\n"
    explain_resp = await agent.run(CodeAgentRequest(task="explain", code=code, session_id="s1"))
    refactor_resp = await agent.run(CodeAgentRequest(task="refactor", code=code, session_id="s1"))

    assert "结构解读" in explain_resp.answer
    assert "重构评估" in refactor_resp.answer
    assert refactor_resp.memory_used == ["explain: 0 issues"]


@pytest.mark.asyncio
async def test_model_plan_validation_and_fallback_on_invalid_tool(tmp_path) -> None:
    bad_plan = json.dumps({"tool_calls": [{"tool_name": "run_shell_command", "arguments": {}}]})
    provider = StaticPlanProvider(plan_content=bad_plan)
    agent = CodeReviewAgent(provider=provider, memory=ConversationMemory(tmp_path / "memory.json"))
    response = await agent.run(CodeAgentRequest(task="review", code="x = 1\n"))

    plan_event = next(e for e in response.trace if e.event == "plan_created")
    assert plan_event.detail["source"] == "deterministic_fallback_invalid_plan"
    assert response.degraded_mode == []
    assert "模型建议" in response.answer


@pytest.mark.asyncio
async def test_provider_error_falls_back_to_fake_provider(tmp_path) -> None:
    agent = CodeReviewAgent(provider=FailingProvider(), memory=ConversationMemory(tmp_path / "memory.json"))
    response = await agent.run(CodeAgentRequest(task="review", code="x = 1\n"))

    assert any(e.event == "provider_fallback" for e in response.trace)
    assert "fake_code_agent_provider" in response.degraded_mode


@pytest.mark.asyncio
async def test_code_review_agent_reuses_session_memory_and_recovers_corrupt_file(tmp_path) -> None:
    mem_path = tmp_path / "memory.json"
    mem_path.write_text("{not-valid-json", encoding="utf-8")
    memory = ConversationMemory(mem_path)
    agent = CodeReviewAgent(memory=memory)
    request = CodeAgentRequest(code="print('ok')", session_id="same")
    first = await agent.run(request)
    assert first.memory_used == []
    second = await agent.run(request)
    assert second.memory_used == ["review: 0 issues"]


def test_tool_registry_rejects_unregistered_and_empty_inputs() -> None:
    registry = build_registry()
    missing = registry.call("unknown_tool", {})
    assert missing.success is False
    assert missing.error_code == "TOOL_NOT_REGISTERED"

    empty = registry.call("read_source", {"code": "   "})
    assert empty.success is False
    assert empty.error_code == "SOURCE_EMPTY"


def test_code_agent_request_rejects_unknown_fields() -> None:
    with pytest.raises(ValueError):
        CodeAgentRequest(code="print('ok')", unexpected="value")


def test_cli_markdown_and_missing_file_handling(tmp_path) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "scripts" / "homework1_code_agent.py"
    env = {"PYTHONPATH": str(repo_root / "backend")}

    out_md = tmp_path / "report.md"
    ok_proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--file",
            str(repo_root / "examples" / "vulnerable_sample.py"),
            "--format",
            "markdown",
            "--output",
            str(out_md),
            "--memory",
            str(tmp_path / "cli-mem.json"),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert ok_proc.returncode == 0
    assert out_md.exists()
    content = out_md.read_text(encoding="utf-8")
    assert "PY004" in content and "PY005" in content and "PY006" in content

    err_proc = subprocess.run(
        [sys.executable, str(script), "--file", str(tmp_path / "nonexistent.py")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert err_proc.returncode == 2
    assert "file not found" in err_proc.stderr.lower()
