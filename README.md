# CodeLens · Python 代码审查助手

[![CI](https://github.com/uly609/homework1-code-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/uly609/homework1-code-agent/actions/workflows/ci.yml) · [▶ 45 秒全功能实操演示（CLI 评测 + 评分卡 + SVG 调用图 + 修改复查 + testgen + 多文件 + HTML 报告）](demo-codelens.mp4)

在编辑器里修改 Python 源码并重新检查，逐条对比新增、仍存在和已消除的问题，点击卡片直接定位行号。默认跑本地 14 条 AST 静态规则与 8 工具注册表（`read_source`、`analyze_python`、`search_source`、`find_symbol`、`build_call_graph`、`check_complexity`、`run_doctest`、`generate_unit_tests`），支持导出 Markdown / SARIF 2.1.0 / HTML 报告，也支持通过本机 Codex CLI、Antigravity CLI 或 OpenAI 兼容接口做多轮推理与追问。

![CodeLens 本机界面](docs/images/webui-review.png)

## 评分点对照

| 评分项 | 实现 | 查看位置 |
|---|---|---|
| 功能完整性 40% | 单文件、多文件、目录和 Git 变更审查，14 条 AST 规则，`review`/`explain`/`refactor`/`testgen` 四类任务，调用图与质量评分卡，Markdown/SARIF/HTML 导出，修改后复查与连续追问 | [快速运行](#快速运行)、[命令行和测试](#命令行和测试)、[`run_demo.sh`](run_demo.sh) |
| Agent 架构 30% | 最多 4 轮推理与工具循环、8 工具注册表（含 `build_call_graph`、`check_complexity`、`run_doctest`、`generate_unit_tests`）、可替换模型、会话摘要、失败降级 | [`agent.py`](backend/app/code_agent/agent.py)、[`tools.py`](backend/app/code_agent/tools.py)、[`testgen.py`](backend/app/code_agent/testgen.py) |
| 代码质量 20% | Pydantic 校验、类型标注、128 个离线测试（9 个文件）、22 例自动化 Benchmark、Dockerfile 与双 Python 版本 CI | [`backend/tests`](backend/tests/unit)、[评测报告](docs/benchmark.md)、[CI](.github/workflows/ci.yml) |
| 文档 10% | 架构图、循环图、14 条规则表、API 契约、质量评分模型与实测复盘 | [设计文档](docs/homework1-design.md)、[架构与 API](docs/architecture-and-api.md)、[评测报告](docs/benchmark.md) |

```mermaid
flowchart LR
    A[源码] --> B[AST 静态检查] --> C[模型推理]
    C -->|需要证据| D[搜索源码或跨文件符号]
    D --> C
    C -->|得出结论| E[问题卡片与说明]
    B -->|无模型或调用失败| E
    E -->|修改后复查| A
```

## 快速运行

需要 Python 3.10+。先运行 `python3 --version`，macOS 自带版本可能是 3.9。版本过低时，把下面的 `python3` 换成已安装的新版本，例如 `python3.12`。以下命令适用于 macOS 和 Linux。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r homework1/requirements.txt
export PYTHONPATH=backend
python scripts/review_web.py
```

打开 http://127.0.0.1:8765 ，点击「开始分析」。选择错误卡片，修改对应行并重新分析。打开新文件或恢复示例会清除比较基线。服务只监听本机，按 Ctrl+C 停止。

## 网页多文件审查

在网页点击「折扣计算示例」，或选择 2–8 个不同名的 Python 文件。下拉框选择当前文件，点击「开始分析」。展开「跨文件同名定义」查看调用行和其他文件的定义片段。切换文件时保留编辑内容，清空复查基线和问答。重新选文件、载入示例或刷新会丢弃未保存的编辑。

当前文件单独统计静态问题。其他文件只供查证，遇到多个同名定义会保留候选，不假定调用归属。在线 Agent 可自主选择工具调用，先通过 find_symbol 核实跨文件定义，再解释触发条件与修复方式。离线也可展开候选定义，但不会生成模型意见。

文件由浏览器发往本机服务，单文件最多 10 万字符，合计最多 20 万字符。在线服务可能收到当前源码、查到的其他文件片段及追问记录。请勿选择包含密钥的文件。网页不会写回原文件。

## 跨文件审查示例

示例中的定价函数返回 0.2，结算函数又除以 100。金额 100 应付 80，错误代码算出 99.8。安装依赖后可在根目录运行：

```bash
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir examples/order_review --find-symbol discount_rate
CODE_AGENT_PROVIDER=codex PYTHONPATH=backend python scripts/homework1_code_agent.py --dir examples/order_review --json
```

第一条只在本机列出定义、导入和调用。第二条需要已登录的 Codex CLI，会将选中目录中的源码和相关片段发送给模型，按文件消耗额度。先确认目录中没有敏感信息。查看 files 中的 tools、evidence、answer 和 degraded_mode。静态计数只统计规则命中，模型单独判断跨文件逻辑。实际回复可能不同。

整目录批量扫描和 Git 增量检查通过命令行使用。

## 用半分钟验证一次复查

1. 将示例替换为下方函数，点击开始分析，查看非空元组断言和零除数两个问题。
2. 把分母改为 count，重新分析。展开「查看源码改动」，检查未再检出的 PY005。
3. 把断言替换成显式的非正数检查，再次分析。趋势应从 2 降到 1 再降到 0。静态检查无法证明函数完全正确。

```python
def average(total, count):
    assert (count > 0, "empty")
    return total / 0
```

可以在问题下写明理由并标记误报，标记可撤销，仍计入总数。点击「导出摘要」保存不含源码和备注的 JSON。网页复查数据仅保留在当前页面，刷新、清空记录、换文件或恢复示例都会重置。

## 命令行和测试

在同一环境中运行以下命令。

```bash
PYTHONPATH=backend python scripts/homework1_code_agent.py --file examples/demo_review_target.py
PYTHONPATH=backend python scripts/homework1_code_agent.py --file examples/demo_review_target.py --call-graph
PYTHONPATH=backend python scripts/homework1_code_agent.py --file examples/demo_review_target.py --export-format sarif --out review.sarif
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir backend/app --json
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir backend/app --call-graph
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir . --git-diff
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir backend/app --find-symbol CodeReviewAgent
PYTHONPATH=backend python scripts/homework1_code_agent.py --task explain --code 'def square(x): return x*x' --json
PYTHONPATH=backend python scripts/run_benchmark.py --markdown-out docs/benchmark.md
python -m pytest -q
```

任务支持 review、explain、refactor、testgen；也支持 `--dir` 目录批量扫描、`--git-diff` 只审 Git 变更文件、`--call-graph` 调用图提取、`--export-format markdown|sarif|html` 报告导出，以及 `--find-symbol` 跨文件追踪符号引用。用 --session 区分会话，--memory 设置本地摘要文件。静态规则命中时程序仍正常退出，输入或工具异常返回 2。

## 通过本机 Codex CLI / Antigravity CLI 调用模型

已安装并登录本机 Codex CLI 或 Antigravity CLI（`agy`）时，在项目根目录激活 Python 环境后运行以下命令：

```bash
# Codex CLI
codex login status
CODE_AGENT_PROVIDER=codex PYTHONPATH=backend python scripts/homework1_code_agent.py --code 'def mean(values): return sum(values)/len(values)' --json
CODE_AGENT_PROVIDER=codex PYTHONPATH=backend python scripts/review_web.py --port 8766

# Antigravity CLI (agy)
CODE_AGENT_PROVIDER=agy PYTHONPATH=backend python scripts/homework1_code_agent.py --code 'def mean(values): return sum(values)/len(values)' --json
CODE_AGENT_PROVIDER=agy PYTHONPATH=backend python scripts/review_web.py --port 8766
```

打开 http://127.0.0.1:8766 。此模式使用本机登录的云端服务和相应额度，不需要 DeepSeek 密钥。分析会把源码发给模型，请先去除敏感内容。查看执行轨迹中的 model_replied 和 codex_cli，并确认 degraded_mode 为空。若没有安装 CLI、登录失效、请求超时或返回格式错误，程序保留静态分析结果。设置 CODE_AGENT_PROVIDER=offline 可强制离线。

## 针对审查结果追问

收到在线分析结果后，在「追问这次分析」中输入问题。快捷按钮会填入问题，确认后点击追问。示例见[24 秒实测演示](demo-followup.mp4)，演示缩短了模型等待时间。

```python
def mean(values):
    return sum(values) / len(values)

def report(rows):
    return mean([x for x in rows if x > 0])
```

1. 先分析上述代码。静态规则不能推断过滤后的列表长度，模型可以结合上下文指出空列表风险。
2. 追问「约定没有正数时返回 None。请只写两行验证这个约定的断言。」
3. 继续问「按刚才的约定，给出最小修改，只展示修改的函数。」

每次追问会将源码、原分析和最近三轮问答交给当前模型，消耗相应额度。切勿输入密钥或敏感数据。网页端修改代码、切换任务、重新分析或刷新都会清空对话。追问不会添加复查次数或改动源码。离线模式只提供静态检查。

## 可选 API 模型

默认无需密钥。启动前在环境中配置 CODE_AGENT_API_URL（例如服务的 /v1 基地址）、CODE_AGENT_API_KEY 和 CODE_AGENT_MODEL。程序不自动读取 .env。配置后完整源码、静态发现和近期摘要会发送到指定服务，请先移除敏感信息。模型不可用时界面显示本地结果。离线解释只列出结构，离线重构只提供规则建议。

## 仓库说明

- `backend/app/code_agent`：Agent、工具、模型接口和符号索引
- `scripts`：命令行与本机网页
- `homework1/homework1-code-agent.zip`：10 月 7 日的初版归档，当前版本以仓库源码为准
- `registration-page`：第一次课后练习，与 CodeLens 无关

[全功能实操演示（45 秒）](demo-codelens.mp4) · [设计文档](docs/homework1-design.md) · [架构与 API](docs/architecture-and-api.md) · [基准评测](docs/benchmark.md) · [踩坑与实测复盘](docs/eval-notes.md) · [复查演示](demo-recheck.mp4) · [追问演示](demo-followup.mp4)
