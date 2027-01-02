from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit(
        "需要 Python 3.10 或更高版本，当前为 "
        + sys.version.split()[0]
        + "。请用 python3.12 -m venv .venv 重新创建虚拟环境。"
    )

from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.callgraph import extract_call_graph, extract_workspace_call_graph
from app.code_agent.memory import ConversationMemory
from app.code_agent.reporter import render_html_report, render_markdown_report, render_sarif_report
from app.code_agent.symbols import SymbolIndex
from app.code_agent.workspace import (
    git_changed_python_files,
    list_python_files,
    read_sources,
    review_workspace,
)
from pydantic import ValidationError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Homework 1 code-review Agent")
    parser.add_argument(
        "--task", choices=("review", "explain", "refactor", "testgen"), default="review"
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, help="Python source file to inspect")
    source.add_argument("--code", help="Inline Python source")
    source.add_argument(
        "--dir", type=Path, help="Project directory to scan across Python files"
    )
    parser.add_argument(
        "--git-diff",
        action="store_true",
        help="With --dir, only inspect modified or untracked Python files from git status",
    )
    parser.add_argument(
        "--find-symbol",
        help="With --dir, list cross-file references of a Python identifier",
    )
    parser.add_argument(
        "--call-graph",
        action="store_true",
        help="Output AST function call graph (Mermaid or JSON with --json)",
    )
    parser.add_argument(
        "--export-format",
        choices=("markdown", "sarif", "html"),
        help="Export review report in Markdown, SARIF 2.1.0, or standalone HTML format",
    )
    parser.add_argument(
        "--out",
        type=Path,
        help="Optional output file path for exported report",
    )
    parser.add_argument(
        "--max-files", type=int, default=40, help="Max files scanned in --dir mode"
    )
    parser.add_argument("--session", default="homework-cli")
    parser.add_argument("--memory", type=Path, default=Path(".homework1/memory.json"))
    parser.add_argument("--json", action="store_true", dest="as_json")
    return parser


async def run(args: argparse.Namespace) -> int:
    if args.dir is not None:
        if not args.dir.is_dir():
            raise RuntimeError(f"目录不存在：{args.dir}")
        if args.call_graph:
            base = args.dir.resolve()
            limit = max(1, min(100, args.max_files))
            files = (
                git_changed_python_files(base)[:limit]
                if args.git_diff
                else list_python_files(base, limit)
            )
            sources, skipped = read_sources(base, files)
            graph = extract_workspace_call_graph(sources)
            graph["skipped"] = skipped
            if args.as_json:
                print(json.dumps(graph, ensure_ascii=False, indent=2))
            else:
                print(
                    f"工作区调用图：解析 {graph['files']} 个文件，共 {len(graph['nodes'])} 个函数/方法，"
                    f"{len(graph['edges'])} 条调用边（跨文件 {graph['cross_file_edges']} 条）。"
                )
                for edge in graph["edges"][:50]:
                    tag = "[跨文件]" if edge["cross_file"] else "[文件内]"
                    print(f"- {tag} {edge['caller']} -> {edge['callee']} (L{edge['line']})")
            return 0
        if args.find_symbol:
            base = args.dir.resolve()
            limit = max(1, min(100, args.max_files))
            files = (
                git_changed_python_files(base)[:limit]
                if args.git_diff
                else list_python_files(base, limit)
            )
            sources, skipped = read_sources(base, files)
            result = SymbolIndex(sources).lookup(args.find_symbol)
            hits = result["hits"]
            if args.as_json:
                print(
                    json.dumps(
                        {"symbol": args.find_symbol, "skipped": skipped, **result},
                        ensure_ascii=False,
                        indent=2,
                    )
                )
            else:
                print(
                    f"符号 `{args.find_symbol}` 共匹配 {result['total']} 处，显示 {len(hits)} 处："
                )
                if skipped or result["unparsed"]:
                    print("未建立索引：", skipped + result["unparsed"])
                for h in hits:
                    print(
                        f"- {h['file']}:{h['line']}  [{h['kind']}] {h['scope']}  {h['text']}"
                    )
            return 0

        summary = await review_workspace(
            args.dir,
            task=args.task,
            git_diff_only=args.git_diff,
            max_files=max(1, min(100, args.max_files)),
        )
        if args.as_json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print(
                f"目录扫描完成（{summary['mode']}）：共检查 {summary['files_scanned']} 个文件，"
                f"静态检查发现 {summary['total_issues']} 个问题"
                f"（error {summary['severity_counts']['error']}，"
                f"warning {summary['severity_counts']['warning']}，"
                f"info {summary['severity_counts'].get('info', 0)}）。"
            )
            if summary["skipped"]:
                print("已跳过：", summary["skipped"])
            for item in summary["files"]:
                if (
                    not item["issues"]
                    and item["degraded_mode"] == ["fake_code_agent_provider"]
                    and args.task == "review"
                ):
                    continue
                print(f"\n[{item['file']}] ({item['issue_count']} 项)")
                if not item["degraded_mode"] or args.task != "review":
                    print(item["answer"])
                if (
                    item["degraded_mode"]
                    and "fake_code_agent_provider" not in item["degraded_mode"]
                ):
                    print("模型未完成，已降级：", item["degraded_mode"])
                for iss in item["issues"]:
                    loc = f"line {iss['line']}" if iss.get("line") else "file"
                    print(
                        f"  - [{iss['severity']}] {iss['rule_id']} ({loc}): {iss['message']}"
                    )
        return 0

    code = args.code
    filename = "inline.py"
    if args.file is not None:
        code = args.file.read_text(encoding="utf-8")
        filename = args.file.name
    if args.call_graph:
        graph = extract_call_graph(code or "")
        output_text = (
            json.dumps(graph, ensure_ascii=False, indent=2)
            if args.as_json
            else graph["mermaid"]
        )
        if args.out is not None:
            args.out.write_text(output_text + "\n", encoding="utf-8")
        else:
            print(output_text)
        return 0
    request = CodeAgentRequest(task=args.task, code=code or "", session_id=args.session)
    agent = CodeReviewAgent(memory=ConversationMemory(args.memory))
    response = await agent.run(request)
    if args.export_format == "markdown":
        call_graph = None
        try:
            call_graph = extract_call_graph(code or "")
        except SyntaxError:
            call_graph = None
        rendered = render_markdown_report(response, filename=filename, call_graph=call_graph)
        if args.out is not None:
            args.out.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        return 0
    if args.export_format == "sarif":
        sarif = render_sarif_report(response, filename=filename)
        rendered = json.dumps(sarif, ensure_ascii=False, indent=2)
        if args.out is not None:
            args.out.write_text(rendered + "\n", encoding="utf-8")
        else:
            print(rendered)
        return 0
    if args.export_format == "html":
        rendered = render_html_report(response, filename=filename)
        if args.out is not None:
            args.out.write_text(rendered, encoding="utf-8")
        else:
            print(rendered, end="")
        return 0
    if args.as_json:
        print(response.model_dump_json(indent=2))
    else:
        print(response.answer)
        for issue in response.issues:
            location = f"line {issue.line}" if issue.line else "file"
            print(f"- [{issue.severity}] {issue.rule_id} ({location}): {issue.message}")
            print(f"  suggestion: {issue.suggestion}")
        print(f"\ntrace events: {len(response.trace)}")
        if response.degraded_mode:
            print(f"mode: degraded ({', '.join(response.degraded_mode)})")
            if "model_http_402" in response.degraded_mode:
                print("HTTP 402：请检查模型账户余额或额度。本次仅完成本地检查。")
    return 0


def main() -> int:
    args = build_parser().parse_args()
    try:
        return asyncio.run(run(args))
    except (OSError, UnicodeError, ValidationError, RuntimeError, ValueError, SyntaxError) as exc:
        if isinstance(exc, ValidationError):
            message = "请检查源码（非空，最多 100000 字符）和会话名称（1–100 字符）"
        else:
            message = str(exc)
        print(
            json.dumps({"error": message}, ensure_ascii=False)
            if args.as_json
            else f"无法审查：{message}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
