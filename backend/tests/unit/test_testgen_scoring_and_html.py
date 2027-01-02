from __future__ import annotations

import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.reporter import render_html_report
from app.code_agent.schemas import CodeIssue
from app.code_agent.scoring import ProjectRuleConfig, compute_quality_scorecard, filter_issues
from app.code_agent.testgen import generate_unittest_suite, run_generated_tests
from app.code_agent.tools import generate_unit_tests


@pytest.mark.parametrize(
    ("sig", "expected_snippet"),
    [
        ("def f(flag: bool):\n    return flag\n", "target.f(True)"),
        ("def f(name: str):\n    return len(name)\n", "target.f('sample')"),
        ("def f(items: list):\n    return len(items)\n", "target.f([1, 2, 3])"),
        ("def f(cfg: dict):\n    return cfg\n", "target.f({})"),
        ("def f(rate: float):\n    return rate * 2\n", "target.f(1.0)"),
        ("def f(count: int):\n    return count + 1\n", "target.f(1)"),
        ("def f(is_valid):\n    return is_valid\n", "target.f(True)"),
        ("def f(text):\n    return text.upper()\n", "target.f('sample')"),
        ("def f(values):\n    return sum(values)\n", "target.f([1, 2, 3])"),
        ("def f(opts):\n    return opts\n", "target.f({})"),
        ("def f(price):\n    return price\n", "target.f(1.0)"),
        ("def f(a, b=10):\n    return a + b\n", "target.f(1)"),
    ],
)
def test_generate_unittest_suite_infers_arg_samples(sig: str, expected_snippet: str) -> None:
    suite = generate_unittest_suite(sig)
    assert suite["function_count"] == 1
    assert expected_snippet in suite["test_code"]


def test_generate_unittest_suite_handles_no_public_functions() -> None:
    suite = generate_unittest_suite("def _private():\n    return 1\nX = 42\n")
    assert suite["function_count"] == 0
    assert "test_module_imports" in suite["test_code"]


def test_run_generated_tests_passes_in_isolated_subprocess() -> None:
    code = "def add(a: int, b: int) -> int:\n    return a + b\n\ndef is_even(n: int) -> bool:\n    return n % 2 == 0\n"
    suite = generate_unittest_suite(code)
    receipt = run_generated_tests(code, suite["test_code"])
    assert receipt["executed"] is True
    assert receipt["ok"] is True
    assert receipt["exit_code"] == 0


@pytest.mark.parametrize(
    "unsafe_code",
    [
        "def bad(s):\n    return eval(s)\n",
        "def bad(s):\n    exec(s)\n",
        "import subprocess\ndef bad(c):\n    return subprocess.run(c, shell=True)\n",
        "import os\ndef bad(c):\n    return os.system(c)\n",
    ],
)
def test_run_generated_tests_blocks_unsafe_code(unsafe_code: str) -> None:
    suite = generate_unittest_suite(unsafe_code)
    receipt = run_generated_tests(unsafe_code, suite["test_code"])
    assert receipt["executed"] is False
    assert receipt["reason"] == "blocked_by_safety_guard"


def test_generate_unit_tests_tool_with_verify() -> None:
    res = generate_unit_tests({"code": "def double(x: int) -> int:\n    return x * 2\n", "verify": True})
    assert res.success is True
    assert res.data["verification"]["executed"] is True
    assert res.data["verification"]["ok"] is True


@pytest.mark.parametrize(
    ("issues", "expected_grade"),
    [
        ([], "A"),
        ([CodeIssue(rule_id="PY011", severity="warning", line=1, message="m", suggestion="s")], "A"),
        (
            [
                CodeIssue(rule_id="PY004", severity="error", line=1, message="m", suggestion="s"),
                CodeIssue(rule_id="PY005", severity="error", line=2, message="m", suggestion="s"),
            ],
            "B",
        ),
        (
            [
                CodeIssue(rule_id="PY004", severity="error", line=1, message="m", suggestion="s"),
                CodeIssue(rule_id="PY009", severity="error", line=2, message="m", suggestion="s"),
                CodeIssue(rule_id="PY005", severity="error", line=3, message="m", suggestion="s"),
                CodeIssue(rule_id="PY002", severity="warning", line=4, message="m", suggestion="s"),
            ],
            "C",
        ),
        (
            [
                CodeIssue(rule_id="PY004", severity="error", line=1, message="m", suggestion="s"),
                CodeIssue(rule_id="PY009", severity="error", line=2, message="m", suggestion="s"),
                CodeIssue(rule_id="PY009", severity="error", line=3, message="m", suggestion="s"),
                CodeIssue(rule_id="PY009", severity="error", line=4, message="m", suggestion="s"),
                CodeIssue(rule_id="PY005", severity="error", line=5, message="m", suggestion="s"),
                CodeIssue(rule_id="PY005", severity="error", line=6, message="m", suggestion="s"),
                CodeIssue(rule_id="PY005", severity="error", line=7, message="m", suggestion="s"),
                CodeIssue(rule_id="PY005", severity="error", line=8, message="m", suggestion="s"),
            ],
            "D",
        ),
    ],
)
def test_quality_scorecard_grades(issues: list[CodeIssue], expected_grade: str) -> None:
    card = compute_quality_scorecard(issues)
    assert card["grade"] == expected_grade
    assert 0.0 <= card["overall"] <= 100.0


def test_project_rule_config_load_and_filter(tmp_path: Path) -> None:
    (tmp_path / ".codelens.json").write_text(
        json.dumps({"ignore_rules": ["py011", "PY014"], "max_complexity": 10, "max_function_lines": 60}),
        encoding="utf-8",
    )
    cfg = ProjectRuleConfig.load(tmp_path)
    assert cfg.ignore_rules == ("PY011", "PY014")
    assert cfg.max_complexity == 10
    assert cfg.max_function_lines == 60

    issues = [
        CodeIssue(rule_id="PY004", severity="error", line=1, message="m", suggestion="s"),
        CodeIssue(rule_id="PY011", severity="warning", line=2, message="m", suggestion="s"),
        CodeIssue(rule_id="PY014", severity="info", line=3, message="m", suggestion="s"),
    ]
    filtered = filter_issues(issues, cfg)
    assert [i.rule_id for i in filtered] == ["PY004"]


def test_project_rule_config_handles_missing_and_corrupt_file(tmp_path: Path) -> None:
    assert ProjectRuleConfig.load(tmp_path).ignore_rules == ()
    (tmp_path / ".codelens.json").write_text("{invalid json", encoding="utf-8")
    assert ProjectRuleConfig.load(tmp_path).ignore_rules == ()


@pytest.mark.asyncio
async def test_agent_testgen_task_and_html_report_escaping(tmp_path: Path) -> None:
    agent = CodeReviewAgent(memory=ConversationMemory(tmp_path / "mem.json"))
    resp = await agent.run(
        CodeAgentRequest(task="testgen", code="def compute(x: int) -> int:\n    return x == None\n")
    )
    assert resp.task == "testgen"
    assert "compute" in resp.answer

    html_doc = render_html_report(resp, filename="<script>alert(1)</script>.py")
    assert "<!doctype html>" in html_doc
    assert "<script>alert(1)</script>" not in html_doc
    assert "&lt;script&gt;alert(1)&lt;/script&gt;.py" in html_doc
    assert "PY012" in html_doc


def test_cli_testgen_and_html_export(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    out_html = tmp_path / "report.html"
    proc = subprocess.run(
        [
            sys.executable,
            str(root / "scripts/homework1_code_agent.py"),
            "--task",
            "testgen",
            "--code",
            "def f(x):\n    return x == None\n",
            "--export-format",
            "html",
            "--out",
            str(out_html),
        ],
        cwd=root,
        env={"PYTHONPATH": "backend", "CODE_AGENT_PROVIDER": "offline", "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    text = out_html.read_text(encoding="utf-8")
    assert "CodeLens" in text and "PY012" in text


def test_web_server_endpoints_and_security_headers() -> None:
    root = Path(__file__).resolve().parents[3]
    sys.path.insert(0, str(root / "scripts"))
    import review_web

    server = ThreadingHTTPServer(("127.0.0.1", 0), review_web.ReviewHandler)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        # GET /
        with urllib.request.urlopen(base + "/") as resp:
            assert resp.status == 200
            assert resp.headers.get("X-Frame-Options") == "DENY"

        # POST /call-graph
        req = urllib.request.Request(
            base + "/call-graph",
            data=json.dumps({"code": "def a():\n    return b()\ndef b():\n    return 1\n"}).encode(),
            headers={"Content-Type": "application/json", "Origin": base},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            payload = json.loads(resp.read().decode())
            assert payload["internal_edge_count"] == 1

        # POST /call-graph with syntax error returns 400
        bad_req = urllib.request.Request(
            base + "/call-graph",
            data=json.dumps({"code": "def broken(:"}).encode(),
            headers={"Content-Type": "application/json", "Origin": base},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(bad_req)
        assert exc_info.value.code == 400

        # POST /export html
        exp_req = urllib.request.Request(
            base + "/export",
            data=json.dumps({"code": "def f(x):\n    return x == None\n", "format": "html", "filename": "a.py"}).encode(),
            headers={"Content-Type": "application/json", "Origin": base},
            method="POST",
        )
        with urllib.request.urlopen(exp_req) as resp:
            body = resp.read().decode()
            assert "<!doctype html>" in body and "PY012" in body

        # POST with bad Origin returns 403
        forged = urllib.request.Request(
            base + "/review",
            data=json.dumps({"code": "x = 1"}).encode(),
            headers={"Content-Type": "application/json", "Origin": "http://evil.example"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(forged)
        assert exc_info.value.code == 403
    finally:
        server.shutdown()
        server.server_close()
