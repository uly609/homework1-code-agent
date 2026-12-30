import pytest
from app.code_agent.project_review import ProjectReview, review_buffers
from pydantic import ValidationError


def make(context, source="from prices import rate as pct\nprice=pct(100)"):
    return ProjectReview(active="cart.py", context=context, request={"code": source})


@pytest.mark.asyncio
async def test_link_alias_to_definition():
    result = await review_buffers(make({"prices.py": "def rate(n): return 0.2"}))
    assert result["links"] == [
        {
            "symbol": "rate",
            "file": "prices.py",
            "line": 1,
            "caller_line": 2,
            "count": 1,
            "snippet": "def rate(n): return 0.2",
        }
    ]


@pytest.mark.asyncio
async def test_context_findings_not_counted_as_active():
    result = await review_buffers(make({"prices.py": "x=1/0"}))
    assert not result["issues"] and not result["links"]


@pytest.mark.asyncio
async def test_broken_dependency_is_visible():
    result = await review_buffers(make({"prices.py": "def rate(:"}))
    assert result["unparsed"] == ["prices.py"]


@pytest.mark.asyncio
async def test_same_name_shows_all_candidates():
    result = await review_buffers(
        make({"one.py": "def rate(): pass", "two.py": "def rate(): pass"})
    )
    assert {item["file"] for item in result["links"]} == {"one.py", "two.py"}


@pytest.mark.parametrize(
    "context",
    [
        {},
        {"cart.py": "x"},
        {"../foo.py": "pass"},
        {"notes.txt": "pass"},
        {f"m{i}.py": "pass" for i in range(8)},
        {"a.py": "x" * 200000},
    ],
)
def test_project_input_limits(context):
    with pytest.raises(ValidationError):
        make(context)
