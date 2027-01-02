from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path
from typing import Any

from app.code_agent.agent import CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.schemas import CodeAgentRequest
from app.code_agent.scoring import ProjectRuleConfig, filter_issues
from app.code_agent.symbols import SymbolIndex
from app.code_agent.tools import build_registry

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
    if max_files <= 0:
        return []
    found: list[Path] = []
    for path in sorted(base.rglob("*.py")):
        rel_parts = path.relative_to(base).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if not path.is_symlink() and path.is_file():
            found.append(path)
            if len(found) >= max_files:
                break
    return found


def git_changed_python_files(root: Path) -> list[Path]:
    """Return modified or untracked Python files from `git status --porcelain`."""
    base = root.resolve()
    proc = subprocess.run(
        [
            "git",
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--no-renames",
            "--",
            ".",
        ],
        cwd=base,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"当前目录不是有效的 Git 仓库：{base}")
    repo = Path(
        subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"], cwd=base, text=True
        ).rstrip("\n")
    )
    changed = set()
    for record in proc.stdout.split(b"\0"):
        if not record.endswith(b".py"):
            continue
        path = repo / os.fsdecode(record[3:])
        resolved = path.resolve()
        if (
            resolved != path
            or not resolved.is_relative_to(base)
            or not resolved.is_file()
        ):
            continue
        if not SKIP_DIRS.intersection(resolved.relative_to(base).parts):
            changed.add(resolved)
    return sorted(changed)


def read_sources(base: Path, files: list[Path]) -> tuple[dict[str, str], list[str]]:
    sources = {}
    skipped = []
    for path in files:
        rel = str(path.relative_to(base))
        try:
            if path.resolve() != path or path.stat().st_size > 400_000:
                skipped.append(rel)
                continue
            code = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            skipped.append(rel)
            continue
        if not code.strip() or len(code) > 100_000:
            skipped.append(rel)
            continue
        sources[rel] = code
    return sources, skipped


def find_symbol_references(
    root: Path, symbol: str, max_hits: int = 40
) -> list[dict[str, Any]]:
    sources, _ = read_sources(root.resolve(), list_python_files(root, max_files=120))
    return SymbolIndex(sources).lookup(symbol, max_hits)["hits"]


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
    files = (
        git_changed_python_files(base)[:max_files]
        if git_diff_only
        else list_python_files(base, max_files=max_files)
    )
    sources, skipped = read_sources(base, files)
    index = SymbolIndex(sources)
    registry = build_registry()
    registry.register("find_symbol", index.tool)
    agent = CodeReviewAgent(
        registry=registry,
        memory=ConversationMemory(memory_path)
        if memory_path
        else ConversationMemory(None),
    )

    file_reports: list[dict[str, Any]] = []
    total_issues = 0
    severity_counts = {"error": 0, "warning": 0, "info": 0}
    rule_cfg = ProjectRuleConfig.load(base)

    for rel, code in sources.items():
        resp = await agent.run(
            CodeAgentRequest(task=task, code=code, session_id=f"ws:{rel[:80]}"),
            source_path=rel,
        )
        filtered = filter_issues(resp.issues, rule_cfg)
        for iss in filtered:
            severity_counts[iss.severity] = severity_counts.get(iss.severity, 0) + 1
        total_issues += len(filtered)
        file_reports.append(
            {
                "file": rel,
                "issue_count": len(filtered),
                "answer": resp.answer,
                "tools": [t.tool_name for t in resp.tool_results],
                "evidence": [
                    t.data for t in resp.tool_results if t.tool_name == "find_symbol"
                ],
                "issues": [iss.model_dump(mode="json") for iss in filtered],
                "degraded_mode": resp.degraded_mode,
            }
        )

    return {
        "workspace": str(base),
        "mode": "git_diff" if git_diff_only else "directory",
        "files_scanned": len(file_reports),
        "skipped": skipped,
        "unparsed": index.unparsed,
        "total_issues": total_issues,
        "severity_counts": severity_counts,
        "files": file_reports,
    }


def review_workspace_sync(root: Path, **kwargs: Any) -> dict[str, Any]:
    return asyncio.run(review_workspace(root, **kwargs))
