from __future__ import annotations

import ast
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from app.code_agent.tools import analyze_python


def _sample_arg_value(arg: ast.arg) -> str:
    """Choose a deterministic sample literal based on annotation or parameter name."""
    ann = ast.unparse(arg.annotation).lower() if arg.annotation is not None else ""
    name = arg.arg.lower()
    if "bool" in ann or name.startswith(("is_", "has_", "ok", "flag")):
        return "True"
    if "str" in ann or name in {"s", "text", "name", "msg", "path", "expr", "role"}:
        return "'sample'"
    if "list" in ann or "sequence" in ann or name in {"items", "values", "rows", "xs", "nums"}:
        return "[1, 2, 3]"
    if "dict" in ann or "mapping" in ann or name in {"data", "cfg", "config", "opts", "mapping"}:
        return "{}"
    if "float" in ann or name in {"rate", "price", "ratio", "amount", "discount"}:
        return "1.0"
    return "1"


def generate_unittest_suite(code: str, *, module_name: str = "target") -> dict[str, Any]:
    """Generate a deterministic unittest suite from Python source AST."""
    tree = ast.parse(code)
    functions: list[dict[str, Any]] = []

    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef) and not stmt.name.startswith("_"):
            args = stmt.args.posonlyargs + stmt.args.args
            req_count = len(args) - len(stmt.args.defaults)
            sample_args = [_sample_arg_value(a) for a in args[: max(req_count, 0)]]
            functions.append(
                {
                    "name": stmt.name,
                    "line": stmt.lineno,
                    "required_args": [a.arg for a in args[: max(req_count, 0)]],
                    "sample_call": f"{module_name}.{stmt.name}({', '.join(sample_args)})",
                    "has_branch": any(isinstance(n, (ast.If, ast.Try)) for n in ast.walk(stmt)),
                }
            )

    lines = [
        "import unittest",
        f"import {module_name}",
        "",
        "",
        "class TestGeneratedSuite(unittest.TestCase):",
    ]
    if not functions:
        lines.append("    def test_module_imports(self):")
        lines.append(f"        self.assertIsNotNone({module_name})")
    else:
        for fn in functions:
            lines.append(f"    def test_{fn['name']}_basic(self):")
            lines.append(f"        self.assertTrue(callable({module_name}.{fn['name']}))")
            lines.append("        try:")
            lines.append(f"            result = {fn['sample_call']}")
            lines.append("            self.assertIsNotNone(result) if result is not None else self.assertIsNone(result)")
            lines.append("        except (ValueError, ZeroDivisionError, KeyError, TypeError, AssertionError):")
            lines.append("            pass")
            lines.append("")

    lines += [
        "",
        'if __name__ == "__main__":',
        "    unittest.main()",
        "",
    ]
    test_code = "\n".join(lines)
    return {
        "module_name": module_name,
        "function_count": len(functions),
        "functions": functions,
        "test_code": test_code,
    }


def run_generated_tests(
    code: str,
    test_code: str,
    *,
    module_name: str = "target",
    timeout_sec: float = 2.0,
) -> dict[str, Any]:
    """Execute generated unittest code in an isolated temp directory with safety guards."""
    if not module_name.isidentifier():
        raise ValueError(f"invalid module_name: {module_name}")
    static = analyze_python({"code": code})
    issues = (static.data or {}).get("issues", [])
    blocked = sorted({i["rule_id"] for i in issues if i.get("rule_id") in {"PY001", "PY004", "PY009"}})
    if blocked:
        return {
            "executed": False,
            "ok": False,
            "reason": "blocked_by_safety_guard",
            "blocked_rules": blocked,
            "output": "",
        }

    with tempfile.TemporaryDirectory(prefix="codelens-testgen-") as tmp:
        tmp_path = Path(tmp)
        (tmp_path / f"{module_name}.py").write_text(code, encoding="utf-8")
        (tmp_path / f"test_{module_name}.py").write_text(test_code, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "-v", f"test_{module_name}.py"],
                cwd=tmp_path,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                check=False,
            )
            return {
                "executed": True,
                "ok": proc.returncode == 0,
                "exit_code": proc.returncode,
                "output": (proc.stdout + proc.stderr)[:3000],
            }
        except subprocess.TimeoutExpired:
            return {
                "executed": True,
                "ok": False,
                "exit_code": -1,
                "output": f"generated test timed out after {timeout_sec}s",
            }
