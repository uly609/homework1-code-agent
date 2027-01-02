# CodeLens 架构契约与 API 参考

本文档补充说明 CodeLens 的模块边界、工具契约、质量评分模型、配置文件格式与本机 HTTP API，与 [`docs/homework1-design.md`](homework1-design.md) 配套阅读。

## 1. 模块分层与职责

| 层级 | 文件 | 核心职责 |
|---|---|---|
| 数据契约层 | `backend/app/code_agent/schemas.py` | Pydantic 严格校验输入/输出模型（`extra="forbid"`），支持 `review` / `explain` / `refactor` / `testgen` 四类任务 |
| 静态分析层 | `backend/app/code_agent/tools.py` | 14 条确定性 AST 规则（`PY001`–`PY014`）、工具注册表（`ToolRegistry`）及安全守卫 |
| 结构洞察层 | `backend/app/code_agent/callgraph.py`、`symbols.py` | 单文件/跨文件调用图（Mermaid）、McCabe 圈复杂度、最大嵌套深度、跨文件符号引用 |
| 测试与评分层 | `backend/app/code_agent/testgen.py`、`scoring.py` | AST 驱动的 `unittest` 骨架生成与隔离子进程实测、`.codelens.json` 规则过滤、三维质量评分卡 |
| 推理编排层 | `backend/app/code_agent/agent.py`、`provider.py`、`memory.py` | 有界 4 轮推理-工具循环、OpenAI 兼容接口 / Codex CLI / Antigravity CLI / 离线替身、会话摘要持久化 |
| 报告导出层 | `backend/app/code_agent/reporter.py` | Markdown、SARIF 2.1.0（兼容 GitHub Code Scanning）与独立防 XSS HTML 报告导出 |
| 交互入口层 | `scripts/homework1_code_agent.py`、`scripts/review_web.py` | CLI 工具与仅监听 `127.0.0.1` 的本机 Web 工作台 |

## 2. 工具注册表契约（8 个工具）

| 工具名 | 必需参数 | 触发方 | 安全约束 |
|---|---|---|---|
| `read_source` | `code` | 引擎固定调用 | 仅返回行数元数据，不回显敏感源码 |
| `analyze_python` | `code` | 引擎固定调用 | 纯 AST 解析，不导入、不执行代码 |
| `search_source` | `code`, `query` | 模型按需调用 | `query` 限 1–100 字符，最多返回 30 行 |
| `find_symbol` | `code`, `query` | 模型按需调用（多文件） | 仅搜索本次扫描范围内文件，不越界读盘 |
| `build_call_graph` | `code` | 模型 / CLI / API | 纯 AST 解析，输出节点、边与 Mermaid |
| `check_complexity` | `code` | 模型按需调用 | 统计每个函数的圈复杂度与最大嵌套深度 |
| `run_doctest` | `code` | 模型按需调用 | 命中 `PY001`/`PY004`/`PY009` 时由安全守卫拒绝执行；2s 超时 |
| `generate_unit_tests` | `code` (可选 `verify`) | 模型按需调用 | `verify=true` 时同样受安全守卫与 2s 隔离子进程超时保护 |

## 3. 质量评分卡模型（`scoring.py`）

将命中的静态问题映射到三个工程维度（初始各 100 分，按 `error=-25`、`warning=-10`、`info=-4` 扣分，下限 0）：

- **安全性（权重 40%）**：`PY004`、`PY009`、`PY010`
- **可靠性（权重 40%）**：`PY001`、`PY002`、`PY003`、`PY005`、`PY006`、`PY007`、`PY012`、`PY013`、`PY014`
- **可维护性（权重 20%）**：`PY008`、`PY011`

综合分 `overall = 0.4 * security + 0.4 * reliability + 0.2 * maintainability`，等级划分：`>=90` 为 A，`>=75` 为 B，`>=60` 为 C，其余为 D。

## 4. 项目级配置（`.codelens.json`）

可在待审查目录根路径放置 `.codelens.json`：

```json
{
  "ignore_rules": ["PY011", "PY014"],
  "max_complexity": 10,
  "max_function_lines": 60
}
```

## 5. 本机 HTTP API（`scripts/review_web.py`）

所有 `POST` 接口均强制校验 `Host`、`Origin`（防跨站请求伪造）、`Content-Type: application/json` 与请求体大小上限（1.4 MB）：

| 路由 | 方法 | 说明 |
|---|---|---|
| `/` | `GET` | 返回本机审查工作台页面（带 `X-Frame-Options: DENY`） |
| `/review` | `POST` | 单文件审查/解释/重构/测试生成及多轮追问 |
| `/project` | `POST` | 2–8 个文件的内存多文件联合审查 |
| `/call-graph` | `POST` | 提取当前源码的 AST 调用图与 Mermaid 文本（语法错误返回 400） |
| `/export` | `POST` | 导出 `markdown` / `sarif` / `html` 格式审查报告 |
