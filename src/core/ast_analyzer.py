"""Structural analysis with the stdlib `ast` module.

Catches a few classes of issue that a line-oriented linter can miss or under-rate,
and — crucially — only reports findings that land on lines actually changed in the
PR, so the agent comments on the diff rather than the whole file.

Checks:
- mutable default arguments (def f(x=[]))
- bare `except:` clauses
- a function whose body has a `return <value>` on some paths but a bare `return`
  or fall-through on others (inconsistent returns)
- obviously unused function parameters (never referenced in the body)
"""

from __future__ import annotations

import ast
import logging

from core.models import Finding, Severity, Source

logger = logging.getLogger(__name__)


def analyze_ast(file_content: str, changed_lines: set[int]) -> list[Finding]:
    """Analyze source for structural issues on changed lines.

    Args:
        file_content: full text of the (post-change) Python file.
        changed_lines: set of 1-based line numbers added/modified in the PR.

    Returns:
        Findings whose line is in `changed_lines`. If the file does not parse,
        returns a single BUG finding for the syntax error (if it falls on a
        changed line) else an empty list.
    """
    try:
        tree = ast.parse(file_content)
    except SyntaxError as exc:
        line = exc.lineno or 1
        if line in changed_lines:
            return [
                Finding(
                    severity=Severity.BUG,
                    file="<ast>",
                    line=line,
                    message=f"Syntax error: {exc.msg}",
                    source=Source.AST,
                    rule="syntax-error",
                )
            ]
        return []

    visitor = _StructuralVisitor()
    visitor.visit(tree)
    return [f for f in visitor.findings if f.line in changed_lines]


class _StructuralVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def _add(self, severity: Severity, line: int, message: str, rule: str) -> None:
        self.findings.append(
            Finding(
                severity=severity,
                file="<ast>",
                line=line,
                message=message,
                source=Source.AST,
                rule=rule,
            )
        )

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self._add(
                Severity.RISK,
                node.lineno,
                "Bare 'except:' swallows all exceptions, including KeyboardInterrupt "
                "and SystemExit. Catch a specific exception type.",
                "bare-except",
            )
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._check_function(node)
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._check_function(node)
        self.generic_visit(node)

    def _check_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self._check_mutable_defaults(node)
        self._check_inconsistent_returns(node)
        self._check_unused_params(node)

    def _check_mutable_defaults(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        defaults = list(node.args.defaults) + [d for d in node.args.kw_defaults if d is not None]
        for default in defaults:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                kind = type(default).__name__.lower()
                self._add(
                    Severity.BUG,
                    default.lineno,
                    f"Mutable default argument ({kind}) is shared across calls and "
                    "persists state between them. Use None and create it in the body.",
                    "mutable-default",
                )

    def _check_inconsistent_returns(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef
    ) -> None:
        returns = [
            n
            for n in ast.walk(node)
            if isinstance(n, ast.Return) and _enclosing_func(n, node)
        ]
        has_value = [r for r in returns if r.value is not None]
        bare = [r for r in returns if r.value is None]
        if has_value and bare:
            self._add(
                Severity.RISK,
                bare[0].lineno,
                "Function returns a value on some paths but returns nothing on "
                "others; callers may receive an unexpected None.",
                "inconsistent-return",
            )

    def _check_unused_params(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        params = [a.arg for a in node.args.args + node.args.kwonlyargs]
        # Skip self/cls and conventionally-ignored names.
        params = [p for p in params if p not in {"self", "cls"} and not p.startswith("_")]
        if not params:
            return
        used: set[str] = {
            n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)
        }
        for name in params:
            if name not in used:
                self._add(
                    Severity.NIT,
                    node.lineno,
                    f"Parameter '{name}' is never used in the function body.",
                    "unused-param",
                )


def _enclosing_func(node: ast.AST, func: ast.AST) -> bool:
    """True if `node`'s nearest function ancestor is `func` (not a nested def)."""
    for child in ast.walk(func):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child is not func:
            if any(n is node for n in ast.walk(child)):
                return False
    return True
