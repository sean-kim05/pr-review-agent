"""The top-level orchestrator — the "agent".

`review_diff(raw_diff)` is the single public entry point of the whole project.
Both the webhook server and the eval harness call it, and neither knows about
the other. It contains no GitHub or web-server code.

Pipeline:
  1. parse the diff
  2. reconstruct each changed Python file's post-change content
  3. run ruff + semgrep + ast on each, keeping only findings on changed lines
  4. hand the diff + deterministic findings to the Claude reasoning layer
  5. merge, de-duplicate, and summarize into a ReviewResult
"""

from __future__ import annotations

import ast
import dataclasses
import logging
import os
import tempfile

from core.ast_analyzer import analyze_ast
from core.diff_parser import parse_diff, reconstruct_new_files
from core.llm import reason_about_diff
from core.models import Finding, ReviewResult, Severity
from core.tools import run_ruff, run_semgrep

logger = logging.getLogger(__name__)


def review_diff(raw_diff: str) -> ReviewResult:
    """Review a unified PR diff and return findings plus a summary."""
    diff = parse_diff(raw_diff)
    contents = reconstruct_new_files(raw_diff)

    deterministic: list[Finding] = []
    for file_diff in diff.python_files:
        content = contents.get(file_diff.path, "")
        changed = file_diff.changed_lines
        if not content or not changed:
            continue
        deterministic.extend(
            _analyze_file(file_diff.path, content, changed, is_new=file_diff.is_new)
        )

    llm_findings = reason_about_diff(diff, deterministic)

    merged = _dedup(deterministic + llm_findings)
    return ReviewResult(findings=merged, summary=_summarize(merged, diff))


def _analyze_file(
    path: str, content: str, changed: set[int], *, is_new: bool
) -> list[Finding]:
    """Run all deterministic analyzers on one file, scoped to changed lines.

    We only have the diff, so for a *modified* file the reconstructed content is
    partial — context lines that lived inside a function end up orphaned at module
    level and the snippet won't parse. Running ruff/semgrep/ast on that produces
    spurious syntax errors, so we gate the deterministic tools on the
    reconstruction actually parsing. A new file has complete content, so it always
    parses (and a genuine syntax error in it is worth reporting). When the
    reconstruction doesn't parse, we defer entirely to the LLM layer, which reads
    the raw diff and isn't fooled by missing scope.
    """
    parses = _parses(content)
    if not parses:
        if is_new:
            # Complete content that doesn't parse → a real syntax error.
            return analyze_ast(content, changed)
        logger.debug("partial reconstruction of %s did not parse; skipping tools", path)
        return []

    findings: list[Finding] = []

    # ruff and semgrep need a real file on disk.
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".py", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(content)
        tmp_path = tmp.name
    try:
        for finding in run_ruff(tmp_path) + run_semgrep(tmp_path):
            if finding.line in changed:
                findings.append(dataclasses.replace(finding, file=path))
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:  # pragma: no cover - best-effort cleanup
            pass

    # ast works on the source text directly and already filters to changed lines.
    for finding in analyze_ast(content, changed):
        findings.append(dataclasses.replace(finding, file=path))

    return findings


def _parses(content: str) -> bool:
    try:
        ast.parse(content)
        return True
    except SyntaxError:
        return False


def _dedup(findings: list[Finding]) -> list[Finding]:
    """Drop duplicate findings (same file/line/message), keeping the first seen.

    Findings are sorted worst-severity-first so the kept duplicate is the most
    severe, and the output reads top-down by importance.
    """
    findings = sorted(findings, key=lambda f: (f.severity.rank, f.file, f.line))
    seen: set[tuple[str, int, str]] = set()
    unique: list[Finding] = []
    for f in findings:
        if f.key() in seen:
            continue
        seen.add(f.key())
        unique.append(f)
    return unique


def _summarize(findings: list[Finding], diff) -> str:
    if not findings:
        n = len(diff.python_files)
        return f"Reviewed {n} changed Python file(s); no issues found."
    counts = {s: 0 for s in Severity}
    for f in findings:
        counts[f.severity] += 1
    bits = [f"{counts[s]} {s.value}" for s in Severity if counts[s]]
    return (
        f"Found {len(findings)} issue(s) across "
        f"{len(diff.python_files)} changed Python file(s): " + ", ".join(bits) + "."
    )
