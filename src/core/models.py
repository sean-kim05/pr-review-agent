"""Core data contracts passed around the system.

These types are the boundary between the layers: the diff parser produces a `Diff`,
every analyzer produces `Finding`s, and the orchestrator returns a `ReviewResult`.
No analysis logic lives here — just the shapes and small helpers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Severity(str, Enum):
    """How serious a finding is. Ordered worst-first for sorting."""

    BUG = "BUG"      # a likely defect: wrong behavior, crash, broken contract
    RISK = "RISK"    # smells / hazards that may bite later
    NIT = "NIT"      # style / minor cleanliness

    @property
    def rank(self) -> int:
        return {Severity.BUG: 0, Severity.RISK: 1, Severity.NIT: 2}[self]


class Source(str, Enum):
    """Which analyzer produced a finding."""

    RUFF = "ruff"
    SEMGREP = "semgrep"
    AST = "ast"
    LLM = "llm"


@dataclass(frozen=True)
class Hunk:
    """A single changed region within a file.

    Line numbers are 1-based and refer to the *new* (post-change) file, which is
    what review comments anchor to.
    """

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    added_lines: list[int] = field(default_factory=list)
    removed_lines: list[int] = field(default_factory=list)


@dataclass
class Diff:
    """A parsed unified diff for a single PR (possibly many files)."""

    files: list[FileDiff] = field(default_factory=list)

    @property
    def python_files(self) -> list[FileDiff]:
        return [f for f in self.files if f.is_python and not f.is_removed]

    def changed_lines(self, path: str) -> set[int]:
        for f in self.files:
            if f.path == path:
                return f.changed_lines
        return set()


@dataclass
class FileDiff:
    """The changes to one file within a `Diff`."""

    path: str
    hunks: list[Hunk] = field(default_factory=list)
    is_new: bool = False
    is_removed: bool = False

    @property
    def is_python(self) -> bool:
        return self.path.endswith(".py")

    @property
    def changed_lines(self) -> set[int]:
        """Set of new-file line numbers that were added/modified in this PR."""
        lines: set[int] = set()
        for h in self.hunks:
            lines.update(h.added_lines)
        return lines


@dataclass(frozen=True)
class Finding:
    """A single issue flagged by an analyzer."""

    severity: Severity
    file: str
    line: int
    message: str
    source: Source
    rule: str | None = None  # e.g. ruff code "F841" or semgrep check id

    def key(self) -> tuple[str, int, str]:
        """Identity used for de-duplication across analyzers."""
        return (self.file, self.line, self.message.strip().lower())


@dataclass
class ReviewResult:
    """The full output of a review: findings plus a human summary."""

    findings: list[Finding] = field(default_factory=list)
    summary: str = ""

    def by_severity(self) -> dict[Severity, list[Finding]]:
        grouped: dict[Severity, list[Finding]] = {s: [] for s in Severity}
        for f in self.findings:
            grouped[f.severity].append(f)
        return grouped

    @property
    def has_bug(self) -> bool:
        """True if any BUG-severity finding exists — the eval's 'flagged' signal."""
        return any(f.severity is Severity.BUG for f in self.findings)

    def counts(self) -> dict[str, int]:
        grouped = self.by_severity()
        return {s.value: len(grouped[s]) for s in Severity}
