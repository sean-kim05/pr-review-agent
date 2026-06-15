"""Tests for the AST structural analyzer (Prompt 5)."""

from core.ast_analyzer import analyze_ast
from core.models import Severity

MUTABLE_DEFAULT = """\
def f(x, items=[]):
    items.append(x)
    return items
"""

BARE_EXCEPT = """\
def g():
    try:
        risky()
    except:
        pass
"""

INCONSISTENT_RETURN = """\
def h(flag):
    if flag:
        return 1
    return
"""

UNUSED_PARAM = """\
def k(a, b):
    return a
"""


def _rules(findings):
    return {f.rule for f in findings}


def test_mutable_default_flagged():
    findings = analyze_ast(MUTABLE_DEFAULT, changed_lines={1})
    assert "mutable-default" in _rules(findings)
    assert any(f.severity is Severity.BUG for f in findings)


def test_bare_except_flagged():
    findings = analyze_ast(BARE_EXCEPT, changed_lines={4})
    assert "bare-except" in _rules(findings)


def test_inconsistent_return_flagged():
    findings = analyze_ast(INCONSISTENT_RETURN, changed_lines={4})
    assert "inconsistent-return" in _rules(findings)


def test_unused_param_flagged():
    findings = analyze_ast(UNUSED_PARAM, changed_lines={1})
    assert "unused-param" in _rules(findings)


def test_only_changed_lines_reported():
    # The mutable default is on line 1; if line 1 wasn't changed, nothing surfaces.
    findings = analyze_ast(MUTABLE_DEFAULT, changed_lines={2, 3})
    assert "mutable-default" not in _rules(findings)


def test_syntax_error_on_changed_line():
    findings = analyze_ast("def broken(:\n    pass\n", changed_lines={1})
    assert any(f.rule == "syntax-error" for f in findings)
