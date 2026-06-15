"""Core PR-review logic: diff parsing, deterministic analysis, LLM reasoning, orchestration.

This package knows nothing about GitHub or web servers. Its single public entry point
is `review_diff(raw_diff) -> ReviewResult`, exercised identically by the webhook server
and the eval harness.
"""

from core.models import Diff, Finding, Hunk, ReviewResult, Severity, Source
from core.orchestrator import review_diff

__all__ = [
    "Diff",
    "Hunk",
    "Finding",
    "ReviewResult",
    "Severity",
    "Source",
    "review_diff",
]
