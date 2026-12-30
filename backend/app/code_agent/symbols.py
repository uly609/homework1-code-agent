"""Read-only Python symbol evidence. Matches names, not runtime binding identities."""

from __future__ import annotations

import ast
import keyword
from collections import defaultdict
from typing import Any

from app.code_agent.schemas import ToolResult


class SymbolIndex:
    def __init__(self, sources: dict[str, str]):
        self.entries: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.definitions = {}
        self.unparsed: list[str] = []
        for file, source in sources.items():
            try:
                tree = ast.parse(source)
                visitor = _References(source)
                visitor.visit(tree)
            except (SyntaxError, ValueError, RecursionError):
                self.unparsed.append(file)
                continue
            for line, end in visitor.definitions.items():
                self.definitions[file, line] = "\n".join(
                    visitor.lines[line - 1 : min(end, line + 11)]
                )[:800]
            for line, kind, name, scope in sorted(visitor.events):
                self.entries[name].append(
                    {
                        "file": file,
                        "line": line,
                        "kind": kind,
                        "scope": scope,
                        "text": visitor.lines[line - 1].strip()[:160],
                    }
                )

    def lookup(self, name: str, limit: int = 40) -> dict:
        name = name.strip()
        if not name.isidentifier() or keyword.iskeyword(name):
            raise ValueError("请输入单个有效的 Python 标识符")
        hits = self.entries.get(name, [])
        return {
            "hits": hits[: max(0, limit)],
            "total": len(hits),
            "unparsed": self.unparsed,
        }

    def tool(self, arguments: dict[str, Any]) -> ToolResult:
        name = arguments["query"].strip()
        data = self.lookup(name, 0)
        # Prefer definitions and calls over imports when many files mention a name.
        priority = {"definition": 0, "call": 1}
        ranked = sorted(
            self.entries.get(name, []), key=lambda h: priority.get(h["kind"], 2)
        )
        data["query"] = name
        for hit in ranked[:16]:
            entry = hit.copy()
            if entry["kind"] == "definition":
                entry["excerpt"] = self.definitions[entry["file"], entry["line"]]
            data["hits"].append(entry)
        return ToolResult(
            tool_name="find_symbol",
            success=True,
            data=data,
        )


class _References(ast.NodeVisitor):
    def __init__(self, source: str):
        self.definitions = {}
        self.lines = source.split("\n")
        self.events: list[tuple[int, str, str, str]] = []
        self.scope = ["<module>"]
        self.bindings: list[dict[str, str]] = [{}]
        self.callees: set[ast.expr] = set()

    def record(self, node, kind, name):
        self.events.append((node.lineno, kind, name, ".".join(self.scope)))

    def visit_FunctionDef(self, node):
        self.definitions[node.lineno] = node.end_lineno or node.lineno
        self.record(node, "definition", node.name)
        self.bindings[-1][node.name] = node.name
        self.scope.append(node.name)
        self.bindings.append({})
        self.generic_visit(node)
        self.bindings.pop()
        self.scope.pop()

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_arg(self, node):
        self.bindings[-1][node.arg] = node.arg
        self.generic_visit(node)

    def visit_Import(self, node):
        for alias in node.names:
            if alias.name == "*":
                continue
            name = alias.name.split(".")[0]
            self.record(alias, "import", name)
            self.bindings[-1][alias.asname or name] = name

    visit_ImportFrom = visit_Import

    def visit_Call(self, node):
        self.callees.add(node.func)
        self.generic_visit(node)

    def visit_Name(self, node):
        name = node.id
        if isinstance(node.ctx, ast.Load):
            target = next(
                (env[name] for env in reversed(self.bindings) if name in env), name
            )
            kind = "call" if node in self.callees else "reference"
            self.record(node, kind, target)
            if name != target:
                self.record(node, kind, name)
        elif isinstance(node.ctx, ast.Store):
            self.bindings[-1][name] = name
            self.record(node, "assignment", name)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load):
            self.record(
                node, "call" if node in self.callees else "reference", node.attr
            )
        self.generic_visit(node)
