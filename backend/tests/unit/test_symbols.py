import json
import subprocess

import pytest
from app.code_agent.provider import ProviderReply
from app.code_agent.symbols import SymbolIndex
from app.code_agent.workspace import (
    git_changed_python_files,
    list_python_files,
    review_workspace,
)


def test_alias_calls_and_text_noise():
    index = SymbolIndex(
        {
            "a.py": "def mean(xs): return 42",
            "b.py": 'from a import mean as avg\n# mean()\nmsg="mean"\ndef calc(): return avg([])\n',
        }
    )
    hits = index.lookup("mean")["hits"]
    assert [h["kind"] for h in hits] == ["definition", "import", "call"]
    assert hits[-1]["scope"] == "<module>.calc"
    assert index.lookup("avg")["hits"][0]["line"] == 4


def test_shadow_and_method():
    index = SymbolIndex(
        {"a.py": "from x import run as go\ndef f(go): return go()\nservice.run()"}
    )
    assert [h["line"] for h in index.lookup("run")["hits"]] == [1, 3]


def test_skip_invalid_file_keep_valid_unicode():
    index = SymbolIndex(
        {"bad.py": "def f(:", "good.py": "async def 处理(): pass\n处理()"}
    )
    assert index.unparsed == ["bad.py"]
    assert index.lookup("处理", 1)["total"] == 2


@pytest.mark.parametrize("name", ["", "a.b", "../app", "if"])
def test_bad_symbol(name):
    with pytest.raises(ValueError):
        SymbolIndex({}).lookup(name)


def test_evidence_is_bounded():
    index = SymbolIndex(
        {
            "a.py": "run()\n" * 24,
            "b.py": "def run():\n    return '" + ("x" * 1000) + "'",
        }
    )
    info = index.tool({"query": "run"}).data
    assert info["total"] == 25 and len(info["hits"]) == 16
    assert len(info["hits"][0]["excerpt"]) == 800
    assert "excerpt" not in index.lookup("run")["hits"][-1]


def test_skip_file_link(tmp_path):
    root = tmp_path / "src"
    root.mkdir()
    outside = tmp_path / "other.py"
    outside.write_text("print('not included')")
    (root / "link.py").symlink_to(outside)
    assert list_python_files(root) == []


def test_git_subfolder_and_non_ascii(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    folder = tmp_path / "包"
    folder.mkdir()
    changed = folder / "新 文件.py"
    changed.write_text("pass")
    (tmp_path / "other.py").write_text("pass")
    assert git_changed_python_files(folder) == [changed.resolve()]


@pytest.mark.asyncio
async def test_workspace_tool_collects_evidence(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("from b import rate\nprice=rate()/100")
    (tmp_path / "b.py").write_text("def rate():\n    return 0.2")

    class Probe:
        async def complete(self, prompt):
            data = json.loads(prompt.split("\n", 1)[1])
            if data["file"] == "a.py":
                if not data["observations"]:
                    return ProviderReply(
                        '{"tool":"find_symbol","query":"rate"}', False, "test"
                    )
                assert (
                    "return 0.2"
                    in data["observations"][0]["result"]["hits"][0]["excerpt"]
                )
            return ProviderReply('{"answer":"已核对折扣单位"}', False, "test")

    monkeypatch.setattr("app.code_agent.agent.build_provider", Probe)
    review = await review_workspace(tmp_path)
    first = review["files"][0]
    assert first["tools"][-1] == "find_symbol"
    assert first["evidence"][0]["query"] == "rate"
    assert "已核对折扣单位" in first["answer"] and first["issue_count"] == 0
