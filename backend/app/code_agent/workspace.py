from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path
from typing import Any

from app.code_agent.agent import CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.schemas import CodeAgentRequest

SKIP_DIRS = {
    ".git",
    ".venv",
    ".venv-review",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "submission",
}


def list_python_files(root: Path, max_files: int = 60) -> list[Path]:
    """List Python files under root in deterministic order, skipping cache/venv dirs."""
    base = root.resolve()
    found: list[Path] = []
    for path in sorted(base.rglob("*.py")):
        rel_parts = path.relative_to(base).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if path.is_file():
            found.append(path)
            if len(found) >= max_files:
                break
    return found


def git_changed_python_files(root: Path) -> list[Path]:
    """Return modified or untracked Python files from `git status --porcelain`."""
    base = root.resolve()
    proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=base,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"当前目录不是有效的 Git 仓库：{base}")
    changed: list[Path] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip()
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        rel = rel.strip('"')
        if not rel.endswith(".py"):
            continue
        candidate = (base / rel).resolve()
        if candidate.is_file() and str(candidate).startswith(str(base)):
            changed.append(candidate)
    return sorted(set(changed))


def find_symbol_references(root: Path, symbol: str, max_hits: int = 40) -> list[dict[str, Any]]:
    """Find cross-file word-boundary occurrences of a symbol across workspace Python files."""
    name = symbol.strip()
    if not name or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", name):
        raise ValueError(f"无效的 Python 符号名：{symbol!r}")
    base = root.resolve()
    pattern = re.compile(rf"\b{re.escape(name)}\b")
    hits: list[dict[str, Any]] = []
    for py_file in list_python_files(base, max_files=120):
        try:
            text = py_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        rel = str(py_file.relative_to(base))
        for lineno, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                hits.append({"file": rel, "line": lineno, "text": line.strip()[:160]})
                if len(hits) >= max_hits:
                    return hits
    return hits


async def review_workspace(
    root: Path,
    *,
    task: str = "review",
    git_diff_only: bool = False,
    max_files: int = 40,
    memory_path: Path | None = None,
) -> dict[str, Any]:
    """Run CodeReviewAgent across multiple Python files in a directory without executing user code."""
    base = root.resolve()
    files = git_changed_python_files(base)[:max_files] if git_diff_only else list_python_files(base, max_files=max_files)
    agent = CodeReviewAgent(memory=ConversationMemory(memory_path) if memory_path else ConversationMemory(None))

    file_reports: list[dict[str, Any]] = []
    total_issues = 0
    severity_counts = {"error": 0, "warning": 0, "info": 0}

    for py_file in files:
        rel = str(py_file.relative_to(base))
        try:
            code = py_file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if not code.strip() or len(code) > 100_000:
            continue
        resp = await agent.run(CodeAgentRequest(task=task, code=code, session_id=f"ws:{rel[:80]}"))
        for iss in resp.issues:
            severity_counts[iss.severity] = severity_counts.get(iss.severity, 0) + 1
        total_issues += len(resp.issues)
        file_reports.append(
            {
                "file": rel,
                "issue_count": len(resp.issues),
                "issues": [iss.model_dump(mode="json") for iss in resp.issues],
                "degraded_mode": resp.degraded_mode,
            }
        )

    return {
        "workspace": str(base),
        "mode": "git_diff" if git_diff_only else "directory",
        "files_scanned": len(file_reports),
        "total_issues": total_issues,
        "severity_counts": severity_counts,
        "files": file_reports,
    }


def review_workspace_sync(root: Path, **kwargs: Any) -> dict[str, Any]:
    return asyncio.run(review_workspace(root, **kwargs))
