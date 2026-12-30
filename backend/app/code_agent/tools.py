from __future__ import annotations

import ast
import hashlib
from collections.abc import Callable
from typing import Any

from app.code_agent.schemas import CodeIssue, ToolResult

ToolFunction = Callable[[dict[str, Any]], ToolResult]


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
    """Perform deterministic AST checks that remain useful without an LLM key."""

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
    for node in ast.walk(tree):
        scope = scopes[node]
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope += "." + node.name
        for child in ast.iter_child_nodes(node):
            scopes[child] = scope
        start = len(issues)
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
        if isinstance(node, ast.Compare) and any(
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

        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append(
                {"name": node.name, "kind": type(node).__name__, "line": node.lineno}
            )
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

        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append(
                CodeIssue(
                    rule_id="PY002",
                    severity="warning",
                    line=node.lineno,
                    message="捕获了所有异常，可能会隐藏真正的错误。",
                    suggestion="捕获具体异常，并保留结构化日志或错误码。",
                )
            )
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
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "eval"
        ):
            issues.append(
                CodeIssue(
                    rule_id="PY004",
                    severity="error",
                    line=node.lineno,
                    message="动态执行 eval 会引入代码注入风险。",
                    suggestion="使用显式解析器或白名单映射替代 eval。",
                )
            )

        # Match structure across line moves without retaining source in issue IDs.
        for issue in issues[start:]:
            issue.scope = scope
            signature = issue.fingerprint or ast.dump(node)
            key = (issue.rule_id, scope, signature)
            issue.fingerprint = hashlib.sha256(repr(key).encode()).hexdigest()[:24]

    issues.sort(key=lambda i: i.line or 0)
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


def build_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register("read_source", read_source)
    registry.register("analyze_python", analyze_python)
    registry.register("search_source", search_source)
    return registry
