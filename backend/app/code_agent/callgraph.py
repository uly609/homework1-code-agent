from __future__ import annotations

import ast
from typing import Any


def cyclomatic_complexity(node: ast.AST) -> int:
    """Compute McCabe cyclomatic complexity for a function or module AST node."""
    complexity = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.With, ast.AsyncWith),
        ):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            complexity += max(0, len(child.values) - 1)
        elif isinstance(child, ast.comprehension):
            complexity += 1 + len(child.ifs)
    return complexity


def max_nesting_depth(node: ast.AST) -> int:
    """Compute maximum control-flow nesting depth inside a function."""
    branch_types = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith)

    def _walk(curr: ast.AST, depth: int) -> int:
        best = depth
        for child in ast.iter_child_nodes(curr):
            next_depth = depth + 1 if isinstance(child, branch_types) else depth
            best = max(best, _walk(child, next_depth))
        return best

    return _walk(node, 0)


def _call_target_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        if isinstance(call.func.value, ast.Name):
            if call.func.value.id in {"self", "cls"}:
                return call.func.attr
            return f"{call.func.value.id}.{call.func.attr}"
        return call.func.attr
    return None


def extract_call_graph(code: str) -> dict[str, Any]:
    """Build an AST-based call graph and Mermaid flowchart for a single Python module."""
    tree = ast.parse(code)
    nodes: list[dict[str, Any]] = []
    defined_names: set[str] = set()
    method_by_short: dict[str, list[str]] = {}
    imports: list[str] = []

    for stmt in tree.body:
        if isinstance(stmt, ast.Import):
            imports.extend(alias.name for alias in stmt.names)
        elif isinstance(stmt, ast.ImportFrom) and stmt.module:
            imports.append(stmt.module)

    func_nodes: list[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef]] = []

    def _collect_defs(body: list[ast.stmt], prefix: str = "") -> None:
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qual = f"{prefix}{stmt.name}"
                defined_names.add(qual)
                method_by_short.setdefault(stmt.name, []).append(qual)
                end_line = getattr(stmt, "end_lineno", stmt.lineno) or stmt.lineno
                nodes.append(
                    {
                        "name": qual,
                        "kind": "async_function" if isinstance(stmt, ast.AsyncFunctionDef) else "function",
                        "line": stmt.lineno,
                        "end_line": end_line,
                        "lines": max(1, end_line - stmt.lineno + 1),
                        "complexity": cyclomatic_complexity(stmt),
                        "max_depth": max_nesting_depth(stmt),
                    }
                )
                func_nodes.append((qual, stmt))
            elif isinstance(stmt, ast.ClassDef):
                _collect_defs(stmt.body, prefix=f"{prefix}{stmt.name}.")

    _collect_defs(tree.body)

    edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, bool]] = set()
    external_calls: set[str] = set()

    for caller, fn_node in func_nodes:
        caller_prefix = caller.rsplit(".", 1)[0] + "." if "." in caller else ""
        for child in ast.walk(fn_node):
            if not isinstance(child, ast.Call):
                continue
            target = _call_target_name(child)
            if not target:
                continue
            resolved = target
            internal = False
            if target in defined_names:
                internal = True
            elif caller_prefix and f"{caller_prefix}{target}" in defined_names:
                resolved = f"{caller_prefix}{target}"
                internal = True
            elif target in method_by_short and len(method_by_short[target]) == 1:
                resolved = method_by_short[target][0]
                internal = True
            else:
                external_calls.add(target)

            edge_key = (caller, resolved, internal)
            if edge_key not in seen_edges:
                seen_edges.add(edge_key)
                edges.append(
                    {
                        "caller": caller,
                        "callee": resolved,
                        "internal": internal,
                        "line": child.lineno,
                    }
                )

    mermaid_lines = ["flowchart LR"]
    id_map = {n["name"]: f"N{i}" for i, n in enumerate(nodes, 1)}
    for n in nodes:
        nid = id_map[n["name"]]
        mermaid_lines.append(f'    {nid}["{n["name"]} (L{n["line"]}, CC={n["complexity"]})"]')
    internal_edges = [e for e in edges if e["internal"]]
    for e in internal_edges:
        if e["caller"] in id_map and e["callee"] in id_map:
            mermaid_lines.append(f"    {id_map[e['caller']]} --> {id_map[e['callee']]}")
    if not nodes:
        mermaid_lines.append('    EMPTY["无函数或方法定义"]')

    return {
        "nodes": nodes,
        "edges": edges,
        "internal_edge_count": len(internal_edges),
        "external_calls": sorted(external_calls)[:40],
        "imports": sorted(set(imports)),
        "mermaid": "\n".join(mermaid_lines),
    }


def extract_workspace_call_graph(sources: dict[str, str]) -> dict[str, Any]:
    """Aggregate AST call graphs across multiple files in a workspace."""
    all_nodes: list[dict[str, Any]] = []
    short_to_full: dict[str, list[str]] = {}
    per_file: dict[str, dict[str, Any]] = {}
    unparsed: list[str] = []

    for rel_path, code in sorted(sources.items()):
        try:
            graph = extract_call_graph(code)
        except SyntaxError:
            unparsed.append(rel_path)
            continue
        per_file[rel_path] = graph
        for node in graph["nodes"]:
            full_id = f"{rel_path}::{node['name']}"
            all_nodes.append({"file": rel_path, "id": full_id, **node})
            short_name = node["name"].rsplit(".", 1)[-1]
            short_to_full.setdefault(short_name, []).append(full_id)

    cross_edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for rel_path, graph in per_file.items():
        for edge in graph["edges"]:
            caller_id = f"{rel_path}::{edge['caller']}"
            if edge["internal"]:
                callee_id = f"{rel_path}::{edge['callee']}"
                if (caller_id, callee_id) not in seen:
                    seen.add((caller_id, callee_id))
                    cross_edges.append(
                        {"caller": caller_id, "callee": callee_id, "cross_file": False, "line": edge["line"]}
                    )
            else:
                callee_short = edge["callee"].rsplit(".", 1)[-1]
                for cand in short_to_full.get(callee_short, []):
                    if not cand.startswith(f"{rel_path}::") and (caller_id, cand) not in seen:
                        seen.add((caller_id, cand))
                        cross_edges.append(
                            {"caller": caller_id, "callee": cand, "cross_file": True, "line": edge["line"]}
                        )

    return {
        "files": len(per_file),
        "unparsed": unparsed,
        "nodes": all_nodes,
        "edges": cross_edges,
        "cross_file_edges": sum(1 for e in cross_edges if e["cross_file"]),
    }
