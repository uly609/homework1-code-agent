from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.code_agent.schemas import CodeIssue

_SECURITY_RULES = frozenset({"PY004", "PY009", "PY010"})
_RELIABILITY_RULES = frozenset({"PY001", "PY002", "PY003", "PY005", "PY006", "PY007", "PY012", "PY013", "PY014"})
_MAINTAINABILITY_RULES = frozenset({"PY008", "PY011"})

_PENALTY = {
    "error": 25,
    "warning": 10,
    "info": 4,
}


@dataclass(frozen=True)
class ProjectRuleConfig:
    """Optional project-level rule configuration loaded from .codelens.json."""

    ignore_rules: tuple[str, ...] = field(default_factory=tuple)
    max_complexity: int = 8
    max_function_lines: int = 45

    @classmethod
    def load(cls, directory: Path | None) -> ProjectRuleConfig:
        if directory is None:
            return cls()
        cfg_path = directory / ".codelens.json"
        if not cfg_path.is_file():
            return cls()
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        ignore = raw.get("ignore_rules", [])
        try:
            max_cc = max(2, int(raw.get("max_complexity", 8)))
        except (TypeError, ValueError):
            max_cc = 8
        try:
            max_lines = max(10, int(raw.get("max_function_lines", 45)))
        except (TypeError, ValueError):
            max_lines = 45
        return cls(
            ignore_rules=tuple(str(r).upper() for r in ignore) if isinstance(ignore, list) else (),
            max_complexity=max_cc,
            max_function_lines=max_lines,
        )


def filter_issues(issues: list[CodeIssue], config: ProjectRuleConfig | None = None) -> list[CodeIssue]:
    if config is None or not config.ignore_rules:
        return list(issues)
    ignored = set(config.ignore_rules)
    return [i for i in issues if i.rule_id not in ignored]


def compute_quality_scorecard(issues: list[CodeIssue]) -> dict[str, Any]:
    """Compute transparent 0-100 quality scores across security, reliability, and maintainability."""
    sec_penalty = 0
    rel_penalty = 0
    mnt_penalty = 0

    for issue in issues:
        p = _PENALTY.get(issue.severity, 5)
        if issue.rule_id in _SECURITY_RULES:
            sec_penalty += p
        elif issue.rule_id in _MAINTAINABILITY_RULES:
            mnt_penalty += p
        else:
            rel_penalty += p

    security = max(0, 100 - sec_penalty)
    reliability = max(0, 100 - rel_penalty)
    maintainability = max(0, 100 - mnt_penalty)
    overall = round(security * 0.4 + reliability * 0.4 + maintainability * 0.2, 1)

    if overall >= 90:
        grade = "A"
    elif overall >= 75:
        grade = "B"
    elif overall >= 60:
        grade = "C"
    else:
        grade = "D"

    return {
        "overall": overall,
        "grade": grade,
        "dimensions": {
            "security": security,
            "reliability": reliability,
            "maintainability": maintainability,
        },
        "issue_count": len(issues),
    }
