from __future__ import annotations

import json
from typing import Any

from app.code_agent.schemas import CodeAgentResponse
from app.code_agent.tools import RULE_CATALOG

_SARIF_LEVEL = {
    "error": "error",
    "warning": "warning",
    "info": "note",
}


def render_markdown_report(
    response: CodeAgentResponse,
    *,
    filename: str = "input.py",
    call_graph: dict[str, Any] | None = None,
) -> str:
    """Render a self-contained Markdown code-review report."""
    errors = sum(1 for i in response.issues if i.severity == "error")
    warnings = sum(1 for i in response.issues if i.severity == "warning")
    infos = sum(1 for i in response.issues if i.severity == "info")
    mode = "offline" if response.degraded_mode else "model"

    lines = [
        f"# CodeLens 代码审查报告：`{filename}`",
        "",
        f"- **任务类型**：`{response.task}` · **执行模式**：`{mode}`",
        f"- **问题统计**：总计 `{len(response.issues)}` 项（error `{errors}` / warning `{warnings}` / info `{infos}`）",
        f"- **工具调用次数**：`{len(response.tool_results)}` · **轨迹事件**：`{len(response.trace)}`",
        "",
        "## 审查结论",
        "",
        response.answer.strip(),
        "",
        "## 静态规则命中清单",
        "",
    ]

    if response.issues:
        lines.append("| 严重度 | 规则 | 行号 | 作用域 | 说明 | 修复建议 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for issue in response.issues:
            loc = f"L{issue.line}" if issue.line else "file"
            lines.append(
                f"| `{issue.severity}` | `{issue.rule_id}` | {loc} | `{issue.scope}` | {issue.message} | {issue.suggestion} |"
            )
    else:
        lines.append("- 未命中静态规则问题。")

    if call_graph and call_graph.get("mermaid"):
        lines += [
            "",
            "## AST 函数调用图",
            "",
            "```mermaid",
            str(call_graph["mermaid"]),
            "```",
        ]

    lines += [
        "",
        "## Agent 执行轨迹",
        "",
    ]
    for idx, ev in enumerate(response.trace, 1):
        detail = json.dumps(ev.detail, ensure_ascii=False) if ev.detail else "{}"
        lines.append(f"{idx}. `{ev.event}` — `{detail}`")

    return "\n".join(lines) + "\n"


def render_sarif_report(
    response: CodeAgentResponse,
    *,
    filename: str = "input.py",
) -> dict[str, Any]:
    """Render a SARIF 2.1.0 report compatible with GitHub Code Scanning and IDE viewers."""
    seen_rules: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for issue in response.issues:
        if issue.rule_id not in seen_rules:
            meta = RULE_CATALOG.get(issue.rule_id, {})
            seen_rules[issue.rule_id] = {
                "id": issue.rule_id,
                "name": meta.get("name", issue.rule_id),
                "shortDescription": {"text": meta.get("title", issue.message)},
                "defaultConfiguration": {"level": _SARIF_LEVEL.get(issue.severity, "warning")},
            }
        results.append(
            {
                "ruleId": issue.rule_id,
                "level": _SARIF_LEVEL.get(issue.severity, "warning"),
                "message": {"text": f"{issue.message} 建议：{issue.suggestion}"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": filename},
                            "region": {"startLine": issue.line or 1},
                        }
                    }
                ],
                "partialFingerprints": {"primaryLocationLineHash": issue.fingerprint} if issue.fingerprint else {},
            }
        )

    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "CodeLens",
                        "informationUri": "https://github.com/uly609/homework1-code-agent",
                        "version": "1.1.0",
                        "rules": list(seen_rules.values()),
                    }
                },
                "results": results,
            }
        ],
    }
