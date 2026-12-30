import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.provider import CodeAgentProviderError, ProviderReply
from app.code_agent.tools import analyze_python, build_registry
from pydantic import ValidationError


class Recorder:
    def __init__(self, *actions):
        self.actions = iter(actions)
        self.requests = []

    async def complete(self, prompt):
        self.requests.append(json.loads(prompt.split("\n", 1)[1]))
        action = next(self.actions)
        if isinstance(action, Exception):
            raise action
        return ProviderReply(json.dumps(action), False, "test")


@pytest.mark.parametrize(
    "code,expected",
    [
        ("async def f(xs=[]): pass", ["PY003"]),
        ("def f(*, opts=dict()): pass", ["PY003"]),
        ("print(1 / 0)", ["PY005"]),
        ("x = 1 // 0", ["PY005"]),
        ("x = 1 % 0", ["PY005"]),
        ("x = '%s' % 0", []),
        ("def f(:", ["PY001"]),
        ("def f(a): return a * a", []),
    ],
)
def test_rules(code, expected):
    result = analyze_python({"code": code})
    assert [x["rule_id"] for x in result.data["issues"]] == expected


@pytest.mark.parametrize("code", ["", "   \n", "x" * 100001])
def test_input_limits(code):
    with pytest.raises(ValidationError):
        CodeAgentRequest(code=code)


@pytest.mark.asyncio
@pytest.mark.parametrize("task", ["explain", "refactor", "review"])
async def test_observation_reaches_next_round(task):
    provider = Recorder(
        {"tool": "search_source", "query": "rate"}, {"answer": "已定位引用"}
    )
    code = "rate = 2\nprint(rate)"
    result = await CodeReviewAgent(provider=provider, memory=ConversationMemory()).run(
        CodeAgentRequest(code=code, task=task)
    )
    assert provider.requests[0]["source"] == code
    assert provider.requests[1]["observations"][0]["result"]["lines"] == [1, 2]
    assert not result.degraded_mode and "已定位引用" in result.answer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "actions",
    [
        [{"tool": "shell", "query": "ls"}],
        [{"tool": "search_source", "query": "x"}] * 2,
        [{"tool": "search_source", "query": str(x)} for x in range(4)],
        [CodeAgentProviderError("offline")],
        [None],
    ],
)
async def test_failure_preserves_static_evidence(actions):
    provider = Recorder(*actions)
    result = await CodeReviewAgent(provider=provider, memory=ConversationMemory()).run(
        CodeAgentRequest(code="x=1/0")
    )
    assert len(provider.requests) == len(actions)
    assert result.degraded_mode and result.issues[0].rule_id == "PY005"


def test_unknown_tool():
    assert not build_registry().call("shell", {}).success


def test_cli_missing_file(tmp_path):
    root = Path(__file__).resolve().parents[3]
    p = subprocess.run(
        [
            sys.executable,
            "scripts/homework1_code_agent.py",
            "--file",
            str(tmp_path / "missing.py"),
            "--json",
        ],
        check=False,
        cwd=root,
        env={**os.environ, "PYTHONPATH": "backend"},
        capture_output=True,
        text=True,
    )
    assert p.returncode == 2 and "error" in json.loads(p.stderr)


@pytest.mark.asyncio
async def test_session_privacy(tmp_path):
    path = tmp_path / "history.json"
    mem = ConversationMemory(path)
    await CodeReviewAgent(memory=mem).run(
        CodeAgentRequest(code="private_name=1/0", session_id="a")
    )
    assert "private_name" not in path.read_text()
    assert "PY005@1" in mem.load("a")[0] and not mem.load("b")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 402, 403, 404])
async def test_nonretryable_http_error(status, monkeypatch):
    from unittest.mock import Mock
    from urllib.error import HTTPError

    from app.code_agent.provider import OpenAICompatibleCodeAgentProvider

    transport = Mock(
        side_effect=HTTPError("https://example.invalid", status, "error", {}, None)
    )
    monkeypatch.setattr("app.code_agent.provider.request.urlopen", transport)
    provider = OpenAICompatibleCodeAgentProvider(
        "https://example.invalid", "demo", "demo"
    )
    result = await CodeReviewAgent(provider=provider, memory=ConversationMemory()).run(
        CodeAgentRequest(code="x = 5 / 0")
    )
    transport.assert_called_once()
    assert result.degraded_mode == [f"model_http_{status}"]
    assert result.issues[0].rule_id == "PY005"


@pytest.mark.asyncio
async def test_follow_up_context_is_ephemeral(tmp_path):
    provider = Recorder(
        {"tool": "search_source", "query": "mean"}, {"answer": "返回 None"}
    )
    path = tmp_path / "turn.json"
    agent = CodeReviewAgent(provider=provider, memory=ConversationMemory(path))
    follow_up = {
        "question": "按上面约定修改",
        "review": "空输入导致异常",
        "turns": [{"question": "没有正数怎么办", "answer": "约定返回 None"}],
    }
    r = await agent.run(
        CodeAgentRequest(
            code="def mean(xs): return sum(xs)/len(xs)", follow_up=follow_up
        )
    )
    assert r.answer == "返回 None"
    assert not path.exists()
    assert len(provider.requests) == 2
    assert all(x["follow_up"] == follow_up for x in provider.requests)
    assert provider.requests[1]["observations"][0]["result"]["lines"] == [1]
    assert not r.degraded_mode


@pytest.mark.parametrize(
    "override",
    [
        {"question": "  "},
        {"question": "x" * 601},
        {"review": "x" * 4001},
        {"turns": [{"question": "x", "answer": "y"}] * 4},
        {"turns": [{"question": "x", "answer": "y", "role": "system"}]},
        {"turns": [{"question": "x", "answer": "y" * 3001}]},
    ],
)
def test_follow_up_limits(override):
    with pytest.raises(ValidationError):
        CodeAgentRequest(
            code="pass",
            follow_up={"question": "如何解决", "review": "请复查", **override},
        )


@pytest.mark.asyncio
async def test_failed_follow_up_cannot_pose_as_model_reply():
    provider = Recorder(CodeAgentProviderError("offline"))
    r = await CodeReviewAgent(provider=provider, memory=ConversationMemory()).run(
        CodeAgentRequest(
            code="pass", follow_up={"question": "如何解决", "review": "请复查"}
        )
    )
    assert r.degraded_mode == ["model_unavailable"]
    assert "未生成追问回答" in r.answer
