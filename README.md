# CodeLens · Python 代码审查助手

[![CI](https://github.com/uly609/homework1-code-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/uly609/homework1-code-agent/actions/workflows/ci.yml)

在编辑器里修改源码并重新检查，逐条查看新增、仍存在和未再检出的问题。点击问题卡片可定位源码。底层通过受控工具注册表（`read_source`、`analyze_python`、`search_source`、`find_symbol`）完成工具调用与 AST 静态检查，支持本地离线运行、本机 Codex CLI 或兼容 OpenAI Chat Completions 的在线模型；输入非法或模型异常时自动降级并保留静态审查结果。

[设计与验证](docs/homework1-design.md) · [踩坑与实测复盘](docs/eval-notes.md) · [复查演示（23s）](demo-recheck.mp4) · [真实模型追问演示（24s）](demo-followup.mp4)

![CodeLens 本机 Web 审查界面](docs/images/webui-review.png)

## 架构与核心能力

```mermaid
flowchart LR
    A[单文件 / 多文件 / Git Diff 输入] --> B[Pydantic 校验]
    B --> C[ToolRegistry 受控工具调用]
    C --> C1[read_source & analyze_python]
    C --> C2[search_source & find_symbol]
    C1 & C2 --> D{在线模型 / Codex CLI?}
    D -- 是 --> E[多轮工具推理 + 审查追问]
    D -- 否/异常 --> F[离线静态结果降级]
    E & F --> G[复查指纹对比 + 12 次趋势 + 误报标记]
```

| 维度 | 实现说明 | 验证方式 |
| :--- | :--- | :--- |
| **静态规则（AST）** | `PY001`–`PY007`（语法错误、裸 `except`、可变默认参数、`eval`、零除数、非空元组 `assert`、字面量 `is` 比较） | `pytest`（79 项全过） |
| **修改复查闭环** | 按 AST 结构指纹匹配问题，区分新增/仍存在/未再检出，记录最近 12 次趋势并支持误报标记与撤销 | Web 端实机 + `test_recheck.py` |
| **跨文件与目录扫描** | 网页支持 2–8 文件跨文件同名定义查证；CLI 支持 `--dir` 目录扫描、`--git-diff` 增量审查、`--find-symbol` | `test_workspace.py` / `test_project_review.py` |
| **真实模型与追问** | 支持本机 Codex CLI 与 OpenAI 兼容 API；最多 4 轮工具调用，网页支持最近 3 轮追问 | `test_cli_provider.py` + `demo-followup.mp4` |

## 快速运行

在项目根目录用 Python 3.10+ 运行。以下命令适用于 macOS 和 Linux。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r homework1/requirements.txt
export PYTHONPATH=backend
python scripts/review_web.py
```

打开 http://127.0.0.1:8765 ，点击「开始分析」。选择错误卡片，修改对应行并重新分析。打开新文件或恢复示例会清除比较基线。服务只监听本机，按 Ctrl+C 停止。

## V6 网页多文件审查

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
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir backend/app --json
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir . --git-diff
PYTHONPATH=backend python scripts/homework1_code_agent.py --dir backend/app --find-symbol CodeReviewAgent
PYTHONPATH=backend python scripts/homework1_code_agent.py --task explain --code 'def square(x): return x*x' --json
python -m pytest -q
```

任务支持 review、explain、refactor；也支持 `--dir` 目录批量扫描、`--git-diff` 只审 Git 变更文件，以及 `--find-symbol` 跨文件追踪符号引用。用 --session 区分会话，--memory 设置本地摘要文件。静态规则命中时程序仍正常退出，输入或工具异常返回 2。

## 通过本机 Codex CLI 调用模型

已安装并登录 Codex CLI 时，在项目根目录激活 Python 环境后运行以下命令。第一条检查登录，第二条验证单次审查，第三条启动网页。

```bash
codex login status
CODE_AGENT_PROVIDER=codex PYTHONPATH=backend python scripts/homework1_code_agent.py --code 'def mean(values): return sum(values)/len(values)' --json
CODE_AGENT_PROVIDER=codex PYTHONPATH=backend python scripts/review_web.py --port 8766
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

[设计与验证](docs/homework1-design.md) · [踩坑与实测复盘](docs/eval-notes.md) · [本地演示](demo-recheck.mp4)
