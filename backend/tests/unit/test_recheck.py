import pytest
from app.code_agent.tools import analyze_python


def inspect_code(source):
    return analyze_python({"code": source}).data["issues"]


@pytest.mark.parametrize(
    "code,rule",
    [
        ("assert (ok, 'bad')", "PY006"),
        ("assert ok, 'bad'", None),
        ("assert (*args,)", None),
        ("if version is 2: pass", "PY007"),
        ("if tag is not 'ok': pass", "PY007"),
        ("if state is None: pass", None),
        ("if state is False: pass", None),
        ("if state == 5: pass", None),
    ],
)
def test_comparison_and_assert(code, rule):
    assert [i["rule_id"] for i in inspect_code(code)] == ([rule] if rule else [])


def test_moving_and_reformatting():
    (a,) = inspect_code("def f(): return eval(value)")
    (b,) = inspect_code("# moved\n\ndef f():\n    return eval( value )")
    assert a["line"] != b["line"]
    assert a["fingerprint"] == b["fingerprint"]


def test_same_rule_new_expression():
    a, b, c = inspect_code("def f():\n eval(x)\n eval(y)\ndef g(): eval(x)")
    assert len({i["fingerprint"] for i in [a, b, c]}) == 3


def test_parameter_identity():
    a, b = inspect_code("def f(x=[], *,\n y=[]): pass")
    assert a["fingerprint"] != b["fingerprint"]
    assert b["line"] == 2
    (remaining,) = inspect_code("def f(x=None, *, y=[]): return 1")
    assert b["fingerprint"] == remaining["fingerprint"]
