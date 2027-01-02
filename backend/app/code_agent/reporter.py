from __future__ import annotations

import html
import json
from typing import Any

from app.code_agent.schemas import CodeAgentResponse
from app.code_agent.scoring import compute_quality_scorecard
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
    scorecard = compute_quality_scorecard(response.issues)

    lines = [
        f"# CodeLens 代码审查报告：`{filename}`",
        "",
        f"- **任务类型**：`{response.task}` · **执行模式**：`{mode}`",
        f"- **质量评分**：`{scorecard['overall']}/100`（等级 `{scorecard['grade']}`｜安全 `{scorecard['dimensions']['security']}` · 可靠 `{scorecard['dimensions']['reliability']}` · 可维护 `{scorecard['dimensions']['maintainability']}`）",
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
                        "version": "1.2.0",
                        "rules": list(seen_rules.values()),
                    }
                },
                "results": results,
            }
        ],
    }


def render_html_report(
    response: CodeAgentResponse,
    *,
    filename: str = "input.py",
) -> str:
    """Render a standalone, XSS-escaped HTML code review report with quality scorecard."""
    scorecard = compute_quality_scorecard(response.issues)
    esc = html.escape
    rows = []
    for issue in response.issues:
        loc = f"L{issue.line}" if issue.line else "file"
        rows.append(
            "<tr>"
            f"<td><span class='badge {esc(issue.severity)}'>{esc(issue.severity)}</span></td>"
            f"<td><code>{esc(issue.rule_id)}</code></td>"
            f"<td>{esc(loc)}</td>"
            f"<td>{esc(issue.message)}</td>"
            f"<td>{esc(issue.suggestion)}</td>"
            "</tr>"
        )
    table_body = "\n".join(rows) if rows else "<tr><td colspan='5'>未命中静态规则问题。</td></tr>"
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>CodeLens Report - {esc(filename)}</title>
<style>
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#1f2937;background:#f9fafb}}
.card{{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:18px;margin-bottom:16px}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}}
.kpi{{background:#f3f4f6;border-radius:8px;padding:12px;text-align:center}}
.kpi strong{{display:block;font-size:22px}}
table{{width:100%;border-collapse:collapse;font-size:14px}}
th,td{{border-bottom:1px solid #e5e7eb;padding:8px 10px;text-align:left;vertical-align:top}}
.badge{{padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600}}
.badge.error{{background:#fee2e2;color:#991b1b}}
.badge.warning{{background:#fef3c7;color:#92400e}}
.badge.info{{background:#e0f2fe;color:#075985}}
pre{{background:#111827;color:#f3f4f6;padding:12px;border-radius:8px;overflow:auto;white-space:pre-wrap}}
</style>
</head>
<body>
<div class="card">
  <h1>CodeLens 代码审查报告：<code>{esc(filename)}</code></h1>
  <div class="kpis">
    <div class="kpi"><span>综合评分</span><strong>{scorecard['overall']} ({esc(scorecard['grade'])})</strong></div>
    <div class="kpi"><span>安全性</span><strong>{scorecard['dimensions']['security']}</strong></div>
    <div class="kpi"><span>可靠性</span><strong>{scorecard['dimensions']['reliability']}</strong></div>
    <div class="kpi"><span>可维护性</span><strong>{scorecard['dimensions']['maintainability']}</strong></div>
  </div>
</div>
<div class="card">
  <h2>审查结论</h2>
  <pre>{esc(response.answer.strip())}</pre>
</div>
<div class="card">
  <h2>静态规则命中清单（{len(response.issues)} 项）</h2>
  <table>
    <thead><tr><th>严重度</th><th>规则</th><th>位置</th><th>说明</th><th>修复建议</th></tr></thead>
    <tbody>{table_body}</tbody>
  </table>
</div>
</body>
</html>
"""
