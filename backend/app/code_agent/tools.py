from __future__ import annotations

import ast
import hashlib
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.code_agent.callgraph import cyclomatic_complexity, extract_call_graph, max_nesting_depth
from app.code_agent.schemas import CodeIssue, ToolResult

ToolFunction = Callable[[dict[str, Any]], ToolResult]

RULE_CATALOG: dict[str, dict[str, str]] = {
    "PY001": {"name": "SyntaxError", "severity": "error", "title": "Python 语法错误"},
    "PY002": {"name": "BareExcept", "severity": "warning", "title": "裸 except 捕获所有异常"},
    "PY003": {"name": "MutableDefaultArg", "severity": "warning", "title": "可变对象作为函数默认参数"},
    "PY004": {"name": "EvalInjection", "severity": "error", "title": "动态执行 eval 存在代码注入风险"},
    "PY005": {"name": "LiteralZeroDivision", "severity": "error", "title": "字面量除数为零"},
    "PY006": {"name": "AssertNonEmptyTuple", "severity": "warning", "title": "assert 非空元组恒为真"},
    "PY007": {"name": "IdentityCompareLiteral", "severity": "warning", "title": "使用 is/is not 比较字面量"},
    "PY008": {"name": "HighComplexityOrLength", "severity": "info", "title": "函数圈复杂度过高或过长"},
    "PY009": {"name": "DangerousExecution", "severity": "error", "title": "危险执行或反序列化调用"},
    "PY010": {"name": "HardcodedSecret", "severity": "warning", "title": "疑似硬编码敏感凭据"},
    "PY011": {"name": "UnusedTopLevelImport", "severity": "warning", "title": "未使用的顶层导入"},
    "PY012": {"name": "CompareNoneWithEq", "severity": "warning", "title": "使用 ==/!= 比较 None"},
    "PY013": {"name": "UnclosedOpenCall", "severity": "warning", "title": "open() 未使用 with 上下文管理器"},
    "PY014": {"name": "SilentExceptPass", "severity": "info", "title": "异常处理块静默 pass 吞掉错误"},
}

_SUBPROCESS_FUNCS = {"run", "Popen", "call", "check_call", "check_output"}
_SECRET_NAME_RE = re.compile(r"(?i)(?:api_?key|secret|token|password|passwd|private_?key|access_?key)")
_PLACEHOLDER_SECRET_VALUES = {
    "",
    "none",
    "null",
    "changeme",
    "change-me",
    "replace-me",
    "your-api-key",
    "example",
    "placeholder",
    "dummy",
    "test",
    "xxx",
}


class ToolRegistry:
    """Allowlisted tools used by the homework Agent."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolFunction] = {}

    def register(self, name: str, tool: ToolFunction) -> None:
        if not name or name.startswith("_"):
            raise ValueError("tool name must be public")
        self._tools[name] = tool

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

    def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(
                tool_name=name,
                success=False,
                error_code="TOOL_NOT_REGISTERED",
                error_message=f"Tool is not registered: {name}",
            )
        try:
            return tool(arguments)
        except (SyntaxError, TypeError, ValueError, RecursionError) as exc:
            return ToolResult(
                tool_name=name,
                success=False,
                error_code="TOOL_INPUT_INVALID",
                error_message=str(exc),
            )


def _collect_used_names(tree: ast.AST) -> set[str]:
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            used.add(node.value.id)
    return used


def _collect_with_managed_calls(tree: ast.AST) -> set[int]:
    managed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if isinstance(item.context_expr, ast.Call):
                    managed.add(id(item.context_expr))
    return managed


def read_source(arguments: dict[str, Any]) -> ToolResult:
    """Read source metadata without copying source into the report."""

    code = arguments.get("code")
    if not isinstance(code, str) or not code.strip():
        return ToolResult(
            tool_name="read_source",
            success=False,
            error_code="SOURCE_EMPTY",
            error_message="code must be a non-empty string",
        )
    return ToolResult(
        tool_name="read_source",
        success=True,
        data={"line_count": len(code.splitlines())},
    )


def analyze_python(arguments: dict[str, Any]) -> ToolResult:
    """Perform deterministic AST checks (PY001-PY014) that remain useful without an LLM key."""

    code = arguments.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        issue = CodeIssue(
            rule_id="PY001",
            severity="error",
            line=exc.lineno,
            message=f"语法错误：{exc.msg}",
            suggestion="先修复语法错误，再运行测试或继续重构。",
        )
        return ToolResult(
            tool_name="analyze_python",
            success=True,
            data={"issues": [issue.model_dump(mode="json")], "syntax_valid": False},
        )

    issues: list[CodeIssue] = []
    symbols = []
    scopes = {tree: "<module>"}
    used_names = _collect_used_names(tree)
    with_managed_calls = _collect_with_managed_calls(tree)

    for node in ast.walk(tree):
        scope = scopes[node]
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope += "." + node.name
        for child in ast.iter_child_nodes(node):
            scopes[child] = scope
        start = len(issues)

        # PY006: assert on non-empty tuple
        if (
            isinstance(node, ast.Assert)
            and isinstance(node.test, ast.Tuple)
            and node.test.elts
            and any(not isinstance(x, ast.Starred) for x in node.test.elts)
        ):
            issues.append(
                CodeIssue(
                    rule_id="PY006",
                    severity="warning",
                    line=node.lineno,
                    message="assert 检查的是非空元组，条件始终为真。",
                    suggestion="去掉元组外层括号，使用 assert 条件, 提示信息。",
                )
            )

        # PY007: is / is not with literals; PY012: == / != with None
        if isinstance(node, ast.Compare):
            if any(
                isinstance(op, (ast.Is, ast.IsNot))
                and any(
                    isinstance(x, ast.Constant)
                    and type(x.value) in (int, float, str, bytes, complex)
                    for x in (left, right)
                )
                for op, left, right in zip(
                    node.ops, [node.left, *node.comparators], node.comparators
                )
            ):
                issues.append(
                    CodeIssue(
                        rule_id="PY007",
                        severity="warning",
                        line=node.lineno,
                        message="使用对象身份比较数值或字符串字面量，结果可能不符合预期。",
                        suggestion="比较值请用 == 或 !=，比较 None 时保留 is。",
                    )
                )
            if any(
                isinstance(op, (ast.Eq, ast.NotEq))
                and any(isinstance(x, ast.Constant) and x.value is None for x in (left, right))
                for op, left, right in zip(
                    node.ops, [node.left, *node.comparators], node.comparators
                )
            ):
                issues.append(
                    CodeIssue(
                        rule_id="PY012",
                        severity="warning",
                        line=node.lineno,
                        message="使用 == 或 != 与 None 比较，在自定义 __eq__ 对象上可能产生歧义。",
                        suggestion="请改用 is None 或 is not None。",
                    )
                )

        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(
                {"name": node.name, "kind": type(node).__name__, "line": node.lineno}
            )

        # PY005: literal division by zero
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod))
            and isinstance(node.right, ast.Constant)
            and node.right.value == 0
            and not (
                isinstance(node.op, ast.Mod)
                and isinstance(node.left, (ast.Constant, ast.JoinedStr))
                and isinstance(getattr(node.left, "value", ""), (str, bytes))
            )
        ):
            issues.append(
                CodeIssue(
                    rule_id="PY005",
                    severity="error",
                    line=node.lineno,
                    message="除数为零，数值运算将触发异常。",
                    suggestion="检查分母，先处理零值分支。",
                )
            )

        # PY002: bare except; PY014: typed except with silent pass
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                issues.append(
                    CodeIssue(
                        rule_id="PY002",
                        severity="warning",
                        line=node.lineno,
                        message="捕获了所有异常，可能会隐藏真正的错误。",
                        suggestion="捕获具体异常，并保留结构化日志或错误码。",
                    )
                )
            elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                issues.append(
                    CodeIssue(
                        rule_id="PY014",
                        severity="info",
                        line=node.lineno,
                        message="异常处理块仅执行 pass，可能静默吞掉运行期故障。",
                        suggestion="至少记录结构化日志、计数器或明确注释忽略原因。",
                    )
                )

        # PY003: mutable defaults; PY008: high cyclomatic complexity or long function
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            positional = node.args.posonlyargs + node.args.args
            pairs = zip(
                positional[len(positional) - len(node.args.defaults) :],
                node.args.defaults,
            )
            for arg, default in [
                *pairs,
                *zip(node.args.kwonlyargs, node.args.kw_defaults),
            ]:
                if isinstance(
                    default,
                    (
                        ast.List,
                        ast.Dict,
                        ast.Set,
                        ast.ListComp,
                        ast.DictComp,
                        ast.SetComp,
                    ),
                ) or (
                    isinstance(default, ast.Call)
                    and isinstance(default.func, ast.Name)
                    and default.func.id in {"list", "dict", "set"}
                ):
                    issues.append(
                        CodeIssue(
                            rule_id="PY003",
                            severity="warning",
                            line=default.lineno,
                            fingerprint=arg.arg + ":" + ast.dump(default),
                            message=f"参数 {arg.arg} 使用了可变对象作为默认值。",
                            suggestion="改用 None，并在函数体内创建新的列表、字典或集合。",
                        )
                    )
            complexity = cyclomatic_complexity(node)
            end_lineno = getattr(node, "end_lineno", node.lineno) or node.lineno
            func_len = max(1, end_lineno - node.lineno + 1)
            if complexity >= 8 or func_len > 45:
                issues.append(
                    CodeIssue(
                        rule_id="PY008",
                        severity="info",
                        line=node.lineno,
                        fingerprint=f"complexity:{node.name}",
                        message=f"函数 `{node.name}` 圈复杂度为 {complexity}（长度 {func_len} 行），维护与测试成本偏高。",
                        suggestion="将分支逻辑拆分为职责单一的小函数，并为关键分支补充单元测试。",
                    )
                )

        # PY004: eval; PY009: exec / subprocess shell=True / pickle.load(s) / os.system; PY013: bare open()
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                if node.func.id == "eval":
                    issues.append(
                        CodeIssue(
                            rule_id="PY004",
                            severity="error",
                            line=node.lineno,
                            message="动态执行 eval 会引入代码注入风险。",
                            suggestion="使用显式解析器或白名单映射替代 eval。",
                        )
                    )
                elif node.func.id == "exec":
                    issues.append(
                        CodeIssue(
                            rule_id="PY009",
                            severity="error",
                            line=node.lineno,
                            message="动态执行 exec() 会引入严重代码注入风险。",
                            suggestion="移除 exec()，改用显式函数分发或受控配置表。",
                        )
                    )
                elif node.func.id == "open" and id(node) not in with_managed_calls:
                    issues.append(
                        CodeIssue(
                            rule_id="PY013",
                            severity="warning",
                            line=node.lineno,
                            message="调用 open() 未使用 with 上下文管理器，异常时可能造成文件句柄泄漏。",
                            suggestion="改用 `with open(...) as f:` 确保文件句柄自动关闭。",
                        )
                    )
            elif isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                owner = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
                if owner == "subprocess" and attr in _SUBPROCESS_FUNCS:
                    shell_true = any(
                        kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                        for kw in node.keywords
                    )
                    if shell_true:
                        issues.append(
                            CodeIssue(
                                rule_id="PY009",
                                severity="error",
                                line=node.lineno,
                                message=f"subprocess.{attr}(..., shell=True) 存在命令注入风险。",
                                suggestion="改用参数列表传参并设置 shell=False。",
                            )
                        )
                elif owner == "pickle" and attr in {"load", "loads"}:
                    issues.append(
                        CodeIssue(
                            rule_id="PY009",
                            severity="error",
                            line=node.lineno,
                            message=f"pickle.{attr}() 反序列化不可信数据可执行任意代码。",
                            suggestion="改用 JSON 等安全序列化格式，或仅对签名校验通过的数据反序列化。",
                        )
                    )
                elif owner == "os" and attr == "system":
                    issues.append(
                        CodeIssue(
                            rule_id="PY009",
                            severity="error",
                            line=node.lineno,
                            message="os.system() 通过 shell 执行命令，存在命令注入风险。",
                            suggestion="改用 subprocess.run([...], shell=False, check=True)。",
                        )
                    )

        # PY010: hardcoded secret literal
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            val = node.value.value.strip()
            if val and val.lower() not in _PLACEHOLDER_SECRET_VALUES and len(val) >= 6:
                for target in node.targets:
                    if isinstance(target, ast.Name) and _SECRET_NAME_RE.search(target.id):
                        issues.append(
                            CodeIssue(
                                rule_id="PY010",
                                severity="warning",
                                line=node.lineno,
                                fingerprint=f"secret:{target.id}",
                                message=f"疑似在代码中硬编码敏感凭据 `{target.id}`。",
                                suggestion="改为通过环境变量（os.getenv）或密钥管理服务注入凭据。",
                            )
                        )

        # Match structure across line moves without retaining source in issue IDs.
        for issue in issues[start:]:
            issue.scope = scope
            signature = issue.fingerprint or ast.dump(node)
            key = (issue.rule_id, scope, signature)
            issue.fingerprint = hashlib.sha256(repr(key).encode()).hexdigest()[:24]

    # PY011: unused top-level imports
    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            for alias in stmt.names:
                bound = alias.asname or alias.name.split(".")[0]
                if bound not in used_names:
                    sig = f"import:{bound}"
                    issues.append(
                        CodeIssue(
                            rule_id="PY011",
                            severity="warning",
                            line=stmt.lineno,
                            scope="<module>",
                            fingerprint=hashlib.sha256(repr(("PY011", "<module>", sig)).encode()).hexdigest()[:24],
                            message=f"导入的模块 `{bound}` 未在代码中使用。",
                            suggestion=f"移除未使用的导入 `{alias.name}` 以保持代码整洁。",
                        )
                    )
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.module == "__future__":
                continue
            for alias in stmt.names:
                if alias.name == "*":
                    continue
                bound = alias.asname or alias.name
                if bound not in used_names:
                    sig = f"from_import:{bound}"
                    issues.append(
                        CodeIssue(
                            rule_id="PY011",
                            severity="warning",
                            line=stmt.lineno,
                            scope="<module>",
                            fingerprint=hashlib.sha256(repr(("PY011", "<module>", sig)).encode()).hexdigest()[:24],
                            message=f"导入的符号 `{bound}` 未在代码中使用。",
                            suggestion=f"移除未使用的导入 `{bound}`。",
                        )
                    )

    issues.sort(key=lambda i: (i.line or 0, i.rule_id))
    return ToolResult(
        tool_name="analyze_python",
        success=True,
        data={
            "issues": [issue.model_dump(mode="json") for issue in issues],
            "syntax_valid": True,
            "symbols": symbols,
            "line_count": len(code.splitlines()),
        },
    )


def search_source(arguments: dict[str, Any]) -> ToolResult:
    query = arguments.get("query")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 100:
        raise ValueError("请输入 1 到 100 个字符的搜索词")
    lines = arguments["code"].splitlines()
    hits = [i for i, line in enumerate(lines, 1) if query in line]
    return ToolResult(
        tool_name="search_source",
        success=True,
        data={"lines": hits[:30], "total": len(hits)},
    )


def build_call_graph(arguments: dict[str, Any]) -> ToolResult:
    """Extract an AST function call graph and Mermaid diagram for the given source."""
    code = arguments.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")
    graph = extract_call_graph(code)
    return ToolResult(tool_name="build_call_graph", success=True, data=graph)


def check_complexity(arguments: dict[str, Any]) -> ToolResult:
    """Compute per-function cyclomatic complexity, nesting depth, and line counts."""
    code = arguments.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")
    tree = ast.parse(code)
    functions: list[dict[str, Any]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
            cc = cyclomatic_complexity(node)
            depth = max_nesting_depth(node)
            functions.append(
                {
                    "name": node.name,
                    "line": node.lineno,
                    "lines": max(1, end_line - node.lineno + 1),
                    "complexity": cc,
                    "max_depth": depth,
                }
            )
    functions.sort(key=lambda item: (-item["complexity"], item["line"]))
    max_cc = max((f["complexity"] for f in functions), default=0)
    avg_cc = round(sum(f["complexity"] for f in functions) / len(functions), 2) if functions else 0.0
    return ToolResult(
        tool_name="check_complexity",
        success=True,
        data={
            "function_count": len(functions),
            "max_complexity": max_cc,
            "avg_complexity": avg_cc,
            "functions": functions[:40],
        },
    )


def run_doctest(arguments: dict[str, Any]) -> ToolResult:
    """Run doctest examples in an isolated subprocess if no high-risk execution rules are present."""
    code = arguments.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")
    if ">>>" not in code:
        return ToolResult(
            tool_name="run_doctest",
            success=True,
            data={"executed": False, "reason": "no_doctest_examples", "ok": True},
        )
    static = analyze_python({"code": code})
    issues = (static.data or {}).get("issues", [])
    blocked = [i["rule_id"] for i in issues if i.get("rule_id") in {"PY001", "PY004", "PY009"}]
    if blocked:
        return ToolResult(
            tool_name="run_doctest",
            success=True,
            data={
                "executed": False,
                "reason": "blocked_by_safety_guard",
                "blocked_rules": sorted(set(blocked)),
                "ok": False,
            },
        )
    with tempfile.TemporaryDirectory(prefix="codelens-doctest-") as tmp:
        target = Path(tmp) / "snippet.py"
        target.write_text(code, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "doctest", str(target)],
                cwd=tmp,
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            return ToolResult(
                tool_name="run_doctest",
                success=True,
                data={
                    "executed": True,
                    "ok": proc.returncode == 0,
                    "exit_code": proc.returncode,
                    "output": (proc.stdout + proc.stderr)[:2000],
                },
            )
        except subprocess.TimeoutExpired:
            return ToolResult(
                tool_name="run_doctest",
                success=True,
                data={"executed": True, "ok": False, "exit_code": -1, "output": "doctest timed out after 2.0s"},
            )


def generate_unit_tests(arguments: dict[str, Any]) -> ToolResult:
    """Generate a deterministic unittest suite from AST and optionally verify it in isolation."""
    from app.code_agent.testgen import generate_unittest_suite, run_generated_tests

    code = arguments.get("code")
    if not isinstance(code, str) or not code.strip():
        raise ValueError("code must be a non-empty string")
    suite = generate_unittest_suite(code)
    verify = bool(arguments.get("verify", False))
    if verify:
        suite["verification"] = run_generated_tests(code, suite["test_code"])
    return ToolResult(tool_name="generate_unit_tests", success=True, data=suite)


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register("read_source", read_source)
    registry.register("analyze_python", analyze_python)
    registry.register("search_source", search_source)
    registry.register("build_call_graph", build_call_graph)
    registry.register("check_complexity", check_complexity)
    registry.register("run_doctest", run_doctest)
    registry.register("generate_unit_tests", generate_unit_tests)
    return registry
