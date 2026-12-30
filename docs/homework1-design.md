# Homework 1 设计文档：Python Code Review Agent

## 1. 目标与边界

本作业实现一个职责清晰、可离线复现、支持外部 LLM 接入的 Python 代码审查 Agent：
- 支持三类任务：`review`（代码审查）、`explain`（结构解读）、`refactor`（重构建议）。
- 所有分析均基于 Python `ast` 静态解析，**绝不执行用户提交的代码**。
- 当未配置 API Key 或外部模型服务异常时，系统显式降级到 `fake_code_agent_provider`，所有静态检查与工具轨迹仍完整产出。

## 2. 系统架构

```mermaid
flowchart TD
    A[CodeAgentRequest\ntask / code / session_id] --> B[ConversationMemory.load]
    B --> C[Planner\nLLM 或确定性规划]
    C --> D[ToolRegistry 白名单校验]
    D --> E1[read_source]
    D --> E2[summarize_structure]
    D --> E3[analyze_python\nPY001-PY008]
    E1 & E2 & E3 --> F[Provider 综合建议\nOpenAI-compatible / Fake Fallback]
    F --> G[ConversationMemory.append\n仅存摘要不存源码]
    G --> H[CodeAgentResponse\nanswer / issues / metrics / trace]
```

## 3. 模块划分

- `backend/app/code_agent/schemas.py`：使用 Pydantic v2（`extra="forbid"`）定义请求、工具调用、工具结果、缺陷条目、Trace 事件与最终响应模型。
- `backend/app/code_agent/tools.py`：实现 `ToolRegistry` 白名单执行器及三个纯静态工具：
  - `read_source`：校验非空源码并统计行数；
  - `summarize_structure`：提取函数列表、类列表、导入模块与圈复杂度；
  - `analyze_python`：执行 `PY001`–`PY008` 静态检查并按 `error > warning > info` 确定性排序。
- `backend/app/code_agent/provider.py`：支持 OpenAI-compatible `/chat/completions`（带超时和有限重试）以及任务感知的离线 `FakeCodeAgentProvider`。
- `backend/app/code_agent/memory.py`：按 `session_id` 持久化最近 12 条摘要，损坏 JSON 自动容错恢复。
- `backend/app/code_agent/agent.py`：编排 Planner → Tool Executor → Synthesis 完整循环，并对模型输出的非法工具名进行拦截和确定性回退。
- `scripts/homework1_code_agent.py`：提供 `text` / `markdown` / `json` 渲染、报告落盘（`--output`）与文件读取错误处理。

## 4. 安全与容错设计

1. **提示词注入隔离**：将用户源码视为不可信数据，规划阶段不把源码当作指令，且工具调用前强制校验 `tool_name in registry.names` 与调用数量上限（最多 4 次）。
2. **结构化错误码**：未注册工具返回 `TOOL_NOT_REGISTERED`，空源码返回 `SOURCE_EMPTY`，参数异常返回 `TOOL_INPUT_INVALID`。
3. **不泄露源码**：会话记忆仅记录 `"review: 3 issues"` 级别摘要，不保存源码正文。

## 5. 验证方式

```bash
PYTHONPATH=backend python3 -m pytest backend/tests/unit/test_homework1_code_agent.py -v
```
