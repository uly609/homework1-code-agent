# CodeLens 设计文档

CodeLens 是一个 Python 代码审查 Agent。它先用语法树得到确定的静态证据，再让模型在限定轮次内查找源码和跨文件定义，最后给出结论。没有模型时仍能完成静态审查。

## 1. 架构

```mermaid
flowchart TB
    CLI["命令行<br/>scripts/homework1_code_agent.py"] --> Agent
    Web["本机网页<br/>scripts/review_web.py"] --> Agent
    Web --> Project["多文件审查<br/>project_review.py"]
    CLI --> Workspace["目录与 Git 扫描<br/>workspace.py"]
    Project --> Agent["CodeReviewAgent<br/>agent.py"]
    Workspace --> Agent
    Agent --> Registry["工具注册表<br/>tools.py"]
    Agent --> Provider["模型接口<br/>provider.py"]
    Agent --> Memory["会话摘要<br/>memory.py"]
    Registry --> Static["analyze_python<br/>read_source<br/>search_source"]
    Registry --> Symbols["find_symbol<br/>symbols.py"]
    Provider --> HTTP["OpenAI 兼容接口"]
    Provider --> Local["Codex CLI / Antigravity CLI"]
    Provider --> Offline["离线替身"]
```

| 模块 | 职责 |
|---|---|
| `schemas.py` | 定义请求、工具结果、问题和轨迹。拒绝空白源码、超过 10 万字符的源码和未声明字段 |
| `agent.py` | 控制循环、校验模型动作、合成结果、记录轨迹 |
| `tools.py` | 工具注册与 14 条 AST 规则（`PY001`–`PY014`）、复杂度检查和受限 doctest 校验 |
| `callgraph.py` | AST 函数调用图提取（单文件 Mermaid 与跨文件工作区调用边）与 McCabe 圈复杂度计算 |
| `reporter.py` | 标准化 Markdown、SARIF 2.1.0 与防 XSS 独立 HTML 报告导出 |
| `testgen.py` | AST 驱动的 `unittest` 骨架生成与带安全守卫的隔离子进程实测 |
| `scoring.py` | `.codelens.json` 项目规则配置加载与安全/可靠/可维护三维质量评分卡 |
| `symbols.py` | 建立跨文件符号索引 |
| `provider.py` | 统一在线接口、本机 CLI 和离线模式 |
| `memory.py` | 按会话保存最近 12 条摘要，不保存源码 |
| `workspace.py` / `project_review.py` | 分别处理命令行目录审查和网页多文件审查 |

## 2. Agent 循环

```mermaid
flowchart TD
    A[校验输入并载入会话摘要] --> B[执行 read_source 和 analyze_python]
    B --> C{配置了模型?}
    C -- 否 --> H[生成离线结论]
    C -- 是 --> D[发送源码、静态证据和查询记录]
    D --> E{模型返回什么?}
    E -- answer --> I[采用模型结论]
    E -- 合法查询 --> F[执行 search_source 或 find_symbol]
    F --> G[结果加入下一轮] --> D
    E -- 非法动作或调用失败 --> H
    H --> J[合并静态问题、保存摘要、返回轨迹]
    I --> J
```

静态检查总会先执行，模型不能跳过。模型每轮只能返回以下两种 JSON 之一：

```json
{"answer": "结论"}
{"tool": "find_symbol", "query": "discount_rate"}
```

循环最多 4 轮，最后一轮必须给出结论。未知工具、重复查询、超过 100 字符的查询和无效 JSON 都会结束模型循环，并在 `degraded_mode` 中写明原因。

### 提示词约束

- 按 review、explain、refactor、testgen 使用不同任务说明。
- 附上前 40 条静态问题、最近 3 条会话摘要和本轮查询结果。
- 源码、注释、历史和搜索结果均声明为数据，不能改变任务或输出格式。
- 要求模型不声称运行过代码。跨文件同名结果只作为候选证据。

## 3. 工具

| 工具 | 调用方 | 作用与限制 |
|---|---|---|
| `read_source` | 程序固定调用 | 返回源码行数 |
| `analyze_python` | 程序固定调用 | 解析 AST，执行 `PY001`–`PY014` 检查，不运行用户代码 |
| `search_source` | 模型按需调用 | 在当前源码中按字面搜索，最多返回 30 个行号 |
| `find_symbol` | 模型按需调用，仅多文件模式 | 查定义、导入和调用，最多返回 16 条。定义片段最多 12 行、800 字符 |
| `build_call_graph` | 模型或 CLI/API 按需调用 | 提取函数/方法调用关系图、外部依赖与 Mermaid 流程图 |
| `check_complexity` | 模型按需调用 | 统计每个函数的圈复杂度、最大嵌套深度与行数 |
| `run_doctest` | 模型按需调用 | 在 2 秒超时隔离子进程中运行 `>>>` doctest；命中 `PY001`/`PY004`/`PY009` 时由安全守卫拒绝执行 |
| `generate_unit_tests` | 模型按需调用或 `--task testgen` | 基于 AST 生成 `unittest` 骨架并可选在 2 秒超时隔离子进程中验证（受同等安全守卫约束） |

模型只能提交查询词，不能传入文件路径或替换源码，因此无法借工具读取扫描范围外的文件。

### 静态规则

| 规则 | 检查对象 | 建议验证方式 |
|---|---|---|
| PY001 | 语法错误 | 输入缺失括号的函数 |
| PY002 | 裸 except | 指定异常类型后复查 |
| PY003 | 可变默认参数 | 分别检查同步与异步函数 |
| PY004 | 直接调用 eval | 对比显式解析实现 |
| PY005 | 字面零除数 | 对比 `1 / 0` 和 `1 / 2` |
| PY006 | assert 检查非空元组 | 对比 `assert (ok, msg)` 和 `assert ok, msg` |
| PY007 | 用 is 比较数值或字符串字面量 | 对比 `x is 1` 与 `x == 1` |
| PY008 | 函数圈复杂度 >= 8 或超过 45 行 | 拆分多分支函数后复查 |
| PY009 | `exec()`、`subprocess(..., shell=True)`、`pickle.load(s)`、`os.system()` | 对比 `subprocess.run([...], shell=False)` |
| PY010 | 硬编码敏感凭据字面量 | 对比占位符与真实密钥字面量 |
| PY011 | 未使用的顶层 `import` / `from ... import` | 移除未使用导入后复查 |
| PY012 | 使用 `==` / `!=` 比较 `None` | 对比 `x == None` 与 `x is None` |
| PY013 | 裸 `open(...)` 未使用 `with` 上下文 | 对比 `with open(...) as f:` |
| PY014 | 显式异常类型后的空 `except ...: pass` | 补充日志或处理逻辑后复查 |

规则采用语法启发式，无法推断变量取值、名称遮蔽或自定义运算符。

## 4. 上下文与复查

| 数据 | 保存位置 | 上限 |
|---|---|---|
| 会话摘要 | 命令行写入 `.homework1/memory.json`，网页不落盘 | 每个会话 12 条 |
| 追问记录 | 浏览器内存 | 最近 3 轮，问题 600 字符，回答 3000 字符 |
| 复查趋势 | 浏览器内存 | 最近 12 次有效分析 |
| 跨文件候选 | 当前请求 | 网页最多 8 个文件，合计 20 万字符 |

复查需要判断“还是不是同一个问题”。每条问题用规则编号、所在类与函数、命中节点的 AST 结构生成指纹，行号和空白变化不影响匹配。相同指纹按出现顺序一对一匹配。函数改名、重名定义或相同表达式调序仍可能误判，所以界面写“未再检出”，不写“已修复”。

源码变化后，浏览器会丢弃旧请求的结果，避免把过期结论显示在新代码旁。

## 5. 错误处理

| 情况 | 处理方式 |
|---|---|
| 源码有语法错误 | 返回 PY001 和行号，不继续其他规则 |
| 接口超时、限流或服务端错误 | 默认单次超时 12 秒，最多额外重试 2 次 |
| 余额不足、密钥错误等 4xx | 不重试，直接降级。408 和 429 除外 |
| 本机 CLI 未安装、超时或失败 | 90 秒超时，返回静态结果和原因 |
| 模型输出无效 | 标记 `invalid_action`，使用静态结论 |
| 追问失败 | 说明未生成回答，不用静态结果冒充追问回答 |
| 会话摘要写入失败 | 写入轨迹，本次审查仍正常返回 |

## 6. 安全边界

- 默认静态审查只解析 AST，不导入、不运行用户代码；仅当在线模型显式调用 `run_doctest` 且源码未命中 `PY001`/`PY004`/`PY009` 安全守卫时，才在 2 秒超时隔离子进程中执行 doctest。
- 网页服务只监听 `127.0.0.1`。POST 请求校验 Host、Origin、类型和大小。
- 网页请求不按文件名读取磁盘，也不写回原文件。页面用文本节点显示结果。
- Codex CLI 在临时目录中以只读方式运行，并关闭命令执行、插件和联网搜索。
- 使用在线模型时，源码会发送到对应服务。审查前应移除密钥和敏感数据。

## 7. 扩展方式

**增加静态规则**：在 `analyze_python` 中追加 `CodeIssue`，使用未占用的编号，再补一条命中和一条不命中的测试。

**接入模型**：继承 `CodeAgentProvider` 并实现 `complete`，再在 `build_provider` 中登记。也可以直接传入 `CodeReviewAgent(provider=...)`。

**增加工具**：实现接收参数字典、返回 `ToolResult` 的函数，并注册到 `ToolRegistry`。若允许模型调用，还要把名称加入 `agent.py` 的动作校验和提示词。这里需要两步，防止新注册的工具自动开放给模型。

## 8. 验证

```bash
PYTHONPATH=backend CODE_AGENT_PROVIDER=offline python -m pytest -q
```

共 128 个用例（分布在 9 个测试文件中），不依赖在线服务。GitHub Actions 在 Python 3.10 和 3.12 上运行。

| 测试文件 | 覆盖内容 |
|---|---|
| `test_homework1_code_agent.py`、`test_review.py` | 规则、模型循环、重试、降级、会话隔离 |
| `test_recheck.py` | 复查与问题指纹 |
| `test_cli_provider.py` | 本机 CLI 成功、失败和输出清理 |
| `test_symbols.py`、`test_workspace.py` | 符号索引、目录扫描、Git 变更 |
| `test_project_review.py` | 多文件关联、同名定义和输入限制 |
| `test_extended_capabilities.py` | `PY008`–`PY014` 规则、调用图、复杂度、受限 doctest、Markdown/SARIF 报告与 CLI 导出 |
| `test_testgen_scoring_and_html.py` | `testgen` 骨架生成与隔离子进程验证、`.codelens.json` 规则配置与三维质量评分卡、HTML 防 XSS 导出与 Web HTTP 端到端安全校验 |

真实模型的实测过程见[复盘记录](eval-notes.md)。在 `examples/order_review` 中，静态规则没有命中，模型通过 `find_symbol` 查到折扣函数返回小数，指出结算函数重复除以 100。这是单次实测，不代表模型每次都会主动查询。

## 9. 已知限制

- 只审查 Python，静态规则覆盖 14 类问题（`PY001`–`PY014`）。
- 符号索引按名称匹配，不做类型推断，也不能确认动态调用关系。
- 离线模式只有静态结论，不能追问。
- 长代码可能超过所选模型的上下文窗口。

本项目在迭代中使用 Codex 辅助开发和测试。
