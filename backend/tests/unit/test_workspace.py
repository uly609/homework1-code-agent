from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.code_agent.workspace import (
    find_symbol_references,
    git_changed_python_files,
    list_python_files,
    review_workspace,
)


def _make_sample_project(root: Path) -> Path:
    (root / "pkg").mkdir(parents=True)
    (root / ".venv" / "lib").mkdir(parents=True)
    (root / "pkg" / "calc.py").write_text(
        "def mean(values):\n    return sum(values) / len(values)\n",
        encoding="utf-8",
    )
    (root / "pkg" / "risky.py").write_text(
        "from pkg.calc import mean\n\n"
        "def run_eval(items=[], expr='1+1'):\n"
        "    try:\n"
        "        items.append(eval(expr))\n"
        "        return mean(items)\n"
        "    except:\n"
        "        return 0\n",
        encoding="utf-8",
    )
    # Should be skipped automatically
    (root / ".venv" / "lib" / "ignored.py").write_text("eval('x')\n", encoding="utf-8")
    return root


def test_list_python_files_skips_venv_and_caches(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    files = list_python_files(proj)
    rels = [str(f.relative_to(proj)) for f in files]
    assert rels == ["pkg/calc.py", "pkg/risky.py"]


def test_find_symbol_references_tracks_cross_file_calls(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    hits = find_symbol_references(proj, "mean")
    assert len(hits) == 3
    assert {h["file"] for h in hits} == {"pkg/calc.py", "pkg/risky.py"}

    with pytest.raises(ValueError):
        find_symbol_references(proj, "bad symbol!")


@pytest.mark.asyncio
async def test_review_workspace_aggregates_multi_file_issues(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    summary = await review_workspace(proj)
    assert summary["mode"] == "directory"
    assert summary["files_scanned"] == 2
    assert summary["total_issues"] == 3
    assert summary["severity_counts"]["error"] == 1
    assert summary["severity_counts"]["warning"] == 2


@pytest.mark.asyncio
async def test_git_diff_mode_only_scans_modified_files(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    subprocess.run(["git", "init"], cwd=proj, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "Tester"], cwd=proj, check=True)
    subprocess.run(["git", "config", "user.email", "test@local"], cwd=proj, check=True)
    subprocess.run(["git", "add", "pkg/calc.py", "pkg/risky.py"], cwd=proj, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=proj, check=True, capture_output=True)

    # Modify only calc.py
    (proj / "pkg" / "calc.py").write_text(
        "def mean(values):\n    return sum(values) / 0\n",
        encoding="utf-8",
    )
    changed = git_changed_python_files(proj)
    assert [str(p.relative_to(proj)) for p in changed] == ["pkg/calc.py"]

    summary = await review_workspace(proj, git_diff_only=True)
    assert summary["mode"] == "git_diff"
    assert summary["files_scanned"] == 1
    assert summary["files"][0]["file"] == "pkg/calc.py"
    assert summary["files"][0]["issues"][0]["rule_id"] == "PY005"


def test_cli_dir_and_find_symbol_json(tmp_path: Path) -> None:
    proj = _make_sample_project(tmp_path)
    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "scripts" / "homework1_code_agent.py"
    env = {"PYTHONPATH": str(repo_root / "backend"), "CODE_AGENT_PROVIDER": "offline"}

    p_dir = subprocess.run(
        [sys.executable, str(script), "--dir", str(proj), "--json"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_dir.returncode == 0
    payload = json.loads(p_dir.stdout)
    assert payload["files_scanned"] == 2
    assert payload["total_issues"] == 3

    p_sym = subprocess.run(
        [sys.executable, str(script), "--dir", str(proj), "--find-symbol", "mean", "--json"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_sym.returncode == 0
    sym_payload = json.loads(p_sym.stdout)
    assert len(sym_payload["hits"]) == 3
