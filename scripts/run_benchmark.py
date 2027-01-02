from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

if sys.version_info < (3, 10):
    sys.exit("需要 Python 3.10 或更高版本。")

from app.code_agent import CodeAgentRequest, CodeReviewAgent
from app.code_agent.memory import ConversationMemory
from app.code_agent.provider import FakeCodeAgentProvider


async def evaluate(cases_path: Path) -> dict:
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    agent = CodeReviewAgent(provider=FakeCodeAgentProvider(), memory=ConversationMemory(None))

    tp = fp = fn = 0
    neg_total = neg_clean = 0
    exact_matches = 0
    latencies_ms: list[float] = []
    details: list[dict] = []

    for case in cases:
        t0 = time.perf_counter()
        resp = await agent.run(CodeAgentRequest(task="review", code=case["code"], session_id=case["id"]))
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies_ms.append(elapsed_ms)

        expected = set(case["expected_rules"])
        actual = {issue.rule_id for issue in resp.issues}
        case_tp = len(expected & actual)
        case_fp = len(actual - expected)
        case_fn = len(expected - actual)
        tp += case_tp
        fp += case_fp
        fn += case_fn
        exact = expected == actual
        if exact:
            exact_matches += 1
        if case["category"] == "negative":
            neg_total += 1
            if not actual:
                neg_clean += 1

        details.append(
            {
                "id": case["id"],
                "category": case["category"],
                "expected": sorted(expected),
                "actual": sorted(actual),
                "exact_match": exact,
                "latency_ms": elapsed_ms,
            }
        )

    precision = round(tp / (tp + fp), 4) if (tp + fp) else 1.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) else 1.0
    f1 = round(2 * precision * recall / (precision + recall), 4) if (precision + recall) else 0.0
    avg_ms = round(sum(latencies_ms) / len(latencies_ms), 2) if latencies_ms else 0.0

    return {
        "dataset": str(cases_path),
        "total_cases": len(cases),
        "exact_matches": exact_matches,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "negative_cases": neg_total,
        "negative_zero_fp": neg_clean,
        "avg_latency_ms": avg_ms,
        "details": details,
    }


def render_markdown(report: dict) -> str:
    lines = [
        "# HW1 CodeLens 离线基准评测结果",
        "",
        f"- 样本集：`{report['dataset']}`（共 `{report['total_cases']}` 例，其中负样本 `{report['negative_cases']}` 例）",
        f"- 完全匹配：`{report['exact_matches']}/{report['total_cases']}` · 负样本零误报：`{report['negative_zero_fp']}/{report['negative_cases']}`",
        f"- 规则级指标：TP=`{report['tp']}`, FP=`{report['fp']}`, FN=`{report['fn']}`, Precision=`{report['precision']}`, Recall=`{report['recall']}`, F1=`{report['f1']}`",
        f"- 平均单样本耗时：`{report['avg_latency_ms']} ms`",
        "",
        "| 样本 ID | 类别 | 预期规则 | 实际命中 | 匹配 | 耗时 (ms) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["details"]:
        exp = ", ".join(row["expected"]) or "-"
        act = ", ".join(row["actual"]) or "-"
        ok = "PASS" if row["exact_match"] else "FAIL"
        lines.append(f"| `{row['id']}` | {row['category']} | `{exp}` | `{act}` | {ok} | {row['latency_ms']} |")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run HW1 static analysis benchmark")
    parser.add_argument("--cases", type=Path, default=Path("benchmarks/hw1_cases.json"))
    parser.add_argument("--json", action="store_true", dest="as_json")
    parser.add_argument("--markdown-out", type=Path)
    args = parser.parse_args()

    report = asyncio.run(evaluate(args.cases))
    if args.markdown_out is not None:
        args.markdown_out.write_text(render_markdown(report), encoding="utf-8")
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
