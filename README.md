# CodeLens · Python 代码审查助手

在编辑器里修改源码并重新检查，逐条查看新增、仍存在和未再检出的问题。点击问题卡片可定位源码。支持本地静态检查，也可连接兼容 OpenAI Chat Completions 的模型。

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
