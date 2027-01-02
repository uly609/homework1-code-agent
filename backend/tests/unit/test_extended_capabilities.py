from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.callgraph import extract_call_graph, extract_workspace_call_graph
from app.code_agent.memory import ConversationMemory
from app.code_agent.provider import ProviderReply
from app.code_agent.reporter import render_markdown_report, render_sarif_report
from app.code_agent.tools import analyze_python, build_call_graph, check_complexity, run_doctest


@pytest.mark.parametrize(
    ("code", "expected_rule"),
    [
        ("def f(a,b,c,d,e,f,g,h):\n    return 1 if a else 2 if b else 3 if c else 4 if d else 5 if e else 6 if f else 7 if g else 8 if h else 0\n", "PY008"),
        ("exec('x = 1')", "PY009"),
        ("import subprocess\nsubprocess.run('ls', shell=True)", "PY009"),
        ("import pickle\npickle.loads(b'abc')", "PY009"),
        ("import os\nos.system('echo hi')", "PY009"),
        ("API_TOKEN = 'secret-value-123456'", "PY010"),
        ("import math\nx = 1", "PY011"),
        ("def f(x):\n    return x == None", "PY012"),
        ("def f(p):\n    fh = open(p)\n    return fh.read()", "PY013"),
        ("try:\n    int('a')\nexcept ValueError:\n    pass", "PY014"),
    ],
)
def test_extended_ast_rules_detect_expected_defects(code: str, expected_rule: str) -> None:
    res = analyze_python({"code": code})
    assert res.success
    rule_ids = {item["rule_id"] for item in res.data["issues"]}
    assert expected_rule in rule_ids


@pytest.mark.parametrize(
    "clean_code",
    [
        "with open('a.txt') as fh:\n    data = fh.read()\n",
        "def f(x):\n    return x is None\n",
        "API_KEY = 'changeme'\nprint(API_KEY)\n",
        "from __future__ import annotations\ndef f(x: int) -> int:\n    return x\n",
    ],
)
def test_extended_ast_rules_avoid_false_positives(clean_code: str) -> None:
    res = analyze_python({"code": clean_code})
    assert res.success
    assert res.data["issues"] == []


def test_call_graph_and_workspace_call_graph() -> None:
    code = (
        "import math\n"
        "def helper(x):\n"
        "    return math.sqrt(x)\n"
        "def compute(n):\n"
        "    return helper(n) + 1\n"
    )
    graph = extract_call_graph(code)
    assert len(graph["nodes"]) == 2
    assert graph["internal_edge_count"] == 1
    assert "flowchart LR" in graph["mermaid"]
    assert "compute" in graph["mermaid"]

    ws = extract_workspace_call_graph(
        {
            "a.py": "def helper(x):\n    return x * 2\n",
            "b.py": "def entry(v):\n    return helper(v)\n",
        }
    )
    assert ws["files"] == 2
    assert ws["cross_file_edges"] == 1


def test_complexity_and_doctest_tools() -> None:
    code = (
        'def double(x):\n'
        '    """\n'
        '    >>> double(3)\n'
        '    6\n'
        '    """\n'
        '    if x > 0:\n'
        '        return x * 2\n'
        '    return 0\n'
    )
    comp = check_complexity({"code": code})
    assert comp.success and comp.data["function_count"] == 1 and comp.data["max_complexity"] == 2

    dt = run_doctest({"code": code})
    assert dt.success and dt.data["executed"] is True and dt.data["ok"] is True

    blocked = run_doctest({"code": 'def bad(s):\n    """\n    >>> bad("1")\n    1\n    """\n    return eval(s)\n'})
    assert blocked.success and blocked.data["executed"] is False
    assert blocked.data["reason"] == "blocked_by_safety_guard"


class _MultiToolProvider:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(self, prompt: str) -> ProviderReply:
        self.calls += 1
        if self.calls == 1:
            return ProviderReply(provider="stub", degraded=False, content=json.dumps({"tool": "build_call_graph"}))
        if self.calls == 2:
            return ProviderReply(provider="stub", degraded=False, content=json.dumps({"tool": "check_complexity"}))
        return ProviderReply(provider="stub", degraded=False, content=json.dumps({"answer": "已核对调用图与复杂度。"}))


@pytest.mark.asyncio
async def test_agent_can_invoke_new_no_arg_tools(tmp_path: Path) -> None:
    agent = CodeReviewAgent(provider=_MultiToolProvider(), memory=ConversationMemory(tmp_path / "m.json"))
    resp = await agent.run(CodeAgentRequest(code="def a():\n    return b()\ndef b():\n    return 1\n"))
    tool_names = [t.tool_name for t in resp.tool_results]
    assert "build_call_graph" in tool_names
    assert "check_complexity" in tool_names
    assert "已核对调用图与复杂度。" in resp.answer


@pytest.mark.asyncio
async def test_markdown_and_sarif_reporters(tmp_path: Path) -> None:
    agent = CodeReviewAgent(memory=ConversationMemory(tmp_path / "m.json"))
    code = "def f(x):\n    return x == None\n"
    resp = await agent.run(CodeAgentRequest(code=code))

    md = render_markdown_report(resp, filename="sample.py", call_graph=build_call_graph({"code": code}).data)
    assert "# CodeLens 代码审查报告：`sample.py`" in md
    assert "PY012" in md
    assert "```mermaid" in md

    sarif = render_sarif_report(resp, filename="sample.py")
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["results"][0]["ruleId"] == "PY012"
    assert sarif["runs"][0]["results"][0]["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] == "sample.py"


def test_cli_call_graph_and_sarif_export(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    out_sarif = tmp_path / "report.sarif"
    proc = subprocess.run(
        [
            sys.executable,
            str(root / "scripts/homework1_code_agent.py"),
            "--code",
            "def f(x):\n    return x == None\n",
            "--export-format",
            "sarif",
            "--out",
            str(out_sarif),
        ],
        cwd=root,
        env={"PYTHONPATH": "backend", "CODE_AGENT_PROVIDER": "offline", "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(out_sarif.read_text(encoding="utf-8"))
    assert payload["version"] == "2.1.0"
    assert payload["runs"][0]["results"][0]["ruleId"] == "PY012"

    proc_cg = subprocess.run(
        [
            sys.executable,
            str(root / "scripts/homework1_code_agent.py"),
            "--code",
            "def a():\n    return b()\ndef b():\n    return 1\n",
            "--call-graph",
        ],
        cwd=root,
        env={"PYTHONPATH": "backend", "CODE_AGENT_PROVIDER": "offline", "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_cg.returncode == 0, proc_cg.stderr
    assert "flowchart LR" in proc_cg.stdout
