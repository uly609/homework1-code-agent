#!/usr/bin/env bash
set -euo pipefail

PY="${PYTHON:-python3}"
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "需要 Python 3.10+，请设置 PYTHON=python3.12 后重试。" >&2
  exit 1
fi

export PYTHONPATH=backend
export CODE_AGENT_PROVIDER="${CODE_AGENT_PROVIDER:-offline}"

echo "== 1) 运行示例文件代码审查并导出 HTML 报告 =="
"$PY" scripts/homework1_code_agent.py --file examples/demo_review_target.py --export-format html --out /tmp/codelens-demo-report.html
echo "已生成 /tmp/codelens-demo-report.html"

echo "== 2) 输出工作区跨文件调用图 =="
"$PY" scripts/homework1_code_agent.py --dir examples/order_review --call-graph

echo "== 3) 运行离线 22 例基准评测 =="
"$PY" scripts/run_benchmark.py
