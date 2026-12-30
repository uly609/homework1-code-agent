# Homework 1: Code Review Agent

本作业实现了一个基于 **Planner → Tool Executor → Synthesis** 显式循环的 Python 代码审查 Agent（支持 `review` / `explain` / `refactor` 三类任务）。项目核心源码在 `backend/app/code_agent/`，命令行入口在 `scripts/homework1_code_agent.py`。

## 核心能力

- **显式 Agent 循环**：`输入校验 → 历史记忆加载 → 工具调用规划 → 白名单工具执行 → 综合建议生成 → 会话记忆持久化`。
- **受控工具注册表（`ToolRegistry`）**：仅允许调用已注册工具 `read_source`、`summarize_structure`、`analyze_python`，**绝不执行用户提交的源码**。
- **8 项确定性 AST 静态检查规则（`PY001`–`PY008`）**：
  | 规则 | 严重度 | 检查内容 |
  | :---: | :---: | :--- |
  | `PY001` | `error` | Python 语法错误（定位精确行号） |
  | `PY002` | `warning` | 裸 `except:` 吞掉异常风险 |
  | `PY003` | `warning` | 可变默认参数（`[]` / `{}` / `set()`）跨调用污染 |
  | `PY004` | `error` | `eval()` 动态执行注入风险 |
  | `PY005` | `error` | `exec()`、`subprocess(..., shell=True)`、`pickle.load/loads` 高危执行风险 |
  | `PY006` | `warning` | 硬编码敏感凭据（`API_KEY` / `PASSWORD` / `SECRET` 等） |
  | `PY007` | `warning` | 未使用的顶层导入（排除 `__future__`） |
  | `PY008` | `info` | 高圈复杂度（`>= 8`）或超长函数（`> 45` 行）维护预警 |
- **结构摘要与多格式输出**：输出代码行数、函数/类清单、最高圈复杂度，支持 `text` / `markdown` / `json` 三种格式及 `--output` 落盘。
- **安全降级与上下文记忆**：无密钥或外部模型不可用时自动降级到 `fake_code_agent_provider`（显式标注 `degraded_mode`）；会话记忆仅保存问题数摘要（`.homework1/memory.json`），不落盘用户源码。

## 快速开始

需要 Python 3.9+。

```bash
python3 -m pip install -r requirements.txt

# 1) 审查内置漏洞示例并输出 Markdown 报告
PYTHONPATH=backend python3 scripts/homework1_code_agent.py \
  --file examples/vulnerable_sample.py --format markdown

# 2) 内联代码检查并输出 JSON
PYTHONPATH=backend python3 scripts/homework1_code_agent.py \
  --code $'def f(value=[]):\n    try:\n        return eval(value[0])\n    except:\n        return None' --json

# 3) 代码解读 / 重构评估
PYTHONPATH=backend python3 scripts/homework1_code_agent.py \
  --task explain --file examples/clean_sample.py
```

配置真实 OpenAI-compatible 模型服务（可选）：

```bash
export CODE_AGENT_API_URL=https://your-openai-compatible-endpoint/v1
export CODE_AGENT_API_KEY=your-key
export CODE_AGENT_MODEL=qwen-plus
```

## 测试验证

```bash
PYTHONPATH=backend python3 -m pytest backend/tests/unit/test_homework1_code_agent.py -v
```

## 作业提交物

- 源代码：`backend/app/code_agent/`、`scripts/homework1_code_agent.py`
- 示例样例：`examples/vulnerable_sample.py`、`examples/clean_sample.py`、`examples/syntax_error_sample.py`
- 设计文档：[`docs/homework1-design.md`](docs/homework1-design.md)
- 演示视频：[`demo-video.mov`](demo-video.mov)
- 单元测试：`backend/tests/unit/test_homework1_code_agent.py`（10 项测试覆盖全部规则、降级、记忆与 CLI）
