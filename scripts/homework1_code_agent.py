from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.schemas import CodeAgentResponse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Homework 1: Python Code Review Agent")
    parser.add_argument("--task", choices=("review", "explain", "refactor"), default="review")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, help="Python source file to inspect")
    source.add_argument("--code", help="Inline Python source")
    parser.add_argument("--session", default="homework-cli")
    parser.add_argument("--memory", type=Path, default=Path(".homework1/memory.json"))
    parser.add_argument("--format", choices=("text", "markdown", "json"), default="text")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Shortcut for --format json")
    parser.add_argument("--output", type=Path, help="Optional file path to save the rendered report")
    return parser


def render_markdown(response: CodeAgentResponse) -> str:
    lines = [
        f"# Code Review Agent Report (`{response.task}`)",
        "",
        response.answer,
        "",
    ]
    if response.metrics.get("syntax_valid"):
        lines += [
            "## 代码结构摘要",
            "",
            f"- 行数：{response.metrics.get('line_count', 0)}",
            f"- 函数数：{response.metrics.get('function_count', 0)}（最高圈复杂度：{response.metrics.get('max_complexity', 0)}）",
            f"- 类数量：{response.metrics.get('class_count', 0)}",
            f"- 导入模块：{', '.join(response.metrics.get('imports', [])) or '无'}",
            "",
        ]
    lines.append("## 静态检查问题列表")
    lines.append("")
    if response.issues:
        lines.append("| 严重度 | 规则 | 位置 | 问题描述 | 修复建议 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for issue in response.issues:
            loc = f"L{issue.line}" if issue.line else "file"
            lines.append(f"| `{issue.severity}` | `{issue.rule_id}` | {loc} | {issue.message} | {issue.suggestion} |")
    else:
        lines.append("- 未发现规则覆盖的静态问题。")
    lines.append("")
    lines.append(f"- Trace 事件数：{len(response.trace)}")
    if response.degraded_mode:
        lines.append(f"- 运行模式：离线降级（`{', '.join(response.degraded_mode)}`）")
    return "\n".join(lines) + "\n"


def render_text(response: CodeAgentResponse) -> str:
    lines = [response.answer]
    for issue in response.issues:
        location = f"line {issue.line}" if issue.line else "file"
        lines.append(f"- [{issue.severity}] {issue.rule_id} ({location}): {issue.message}")
        lines.append(f"  suggestion: {issue.suggestion}")
    lines.append(f"\ntrace events: {len(response.trace)}")
    if response.degraded_mode:
        lines.append(f"mode: degraded ({', '.join(response.degraded_mode)})")
    return "\n".join(lines)


async def run(args: argparse.Namespace) -> int:
    code = args.code
    if args.file is not None:
        if not args.file.exists():
            print(f"Error: file not found: {args.file}", file=sys.stderr)
            return 2
        try:
            code = args.file.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            print(f"Error: failed to read {args.file}: {exc}", file=sys.stderr)
            return 2

    request = CodeAgentRequest(task=args.task, code=code or "", session_id=args.session)
    agent = CodeReviewAgent(memory=ConversationMemory(args.memory))
    response = await agent.run(request)

    fmt = "json" if args.as_json else args.format
    if fmt == "json":
        rendered = response.model_dump_json(indent=2)
    elif fmt == "markdown":
        rendered = render_markdown(response)
    else:
        rendered = render_text(response)

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


def main() -> int:
    return asyncio.run(run(build_parser().parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
