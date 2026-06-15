"""Precision / recall / F1 for the PR-review agent.

The positive class is "buggy": the agent "flags" a PR when it produces a
BUG-severity finding. These functions are plain Python so the eval harness has no
dependency on the agent internals beyond a boolean prediction per PR.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ConfusionMatrix:
    tp: int = 0  # buggy PRs the agent flagged
    fp: int = 0  # clean PRs the agent wrongly flagged
    fn: int = 0  # buggy PRs the agent missed
    tn: int = 0  # clean PRs the agent correctly left alone

    @property
    def total(self) -> int:
        return self.tp + self.fp + self.fn + self.tn

    @property
    def precision(self) -> float:
        denom = self.tp + self.fp
        return self.tp / denom if denom else 0.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0

    @property
    def accuracy(self) -> float:
        return (self.tp + self.tn) / self.total if self.total else 0.0


def score(predictions: list[tuple[bool, bool]]) -> ConfusionMatrix:
    """Tally a confusion matrix from (is_buggy_label, agent_flagged) pairs."""
    cm = ConfusionMatrix()
    for is_buggy, flagged in predictions:
        if is_buggy and flagged:
            cm.tp += 1
        elif is_buggy and not flagged:
            cm.fn += 1
        elif not is_buggy and flagged:
            cm.fp += 1
        else:
            cm.tn += 1
    return cm


def format_report(cm: ConfusionMatrix) -> str:
    """Render the confusion matrix and headline metrics as a printable block."""
    lines = [
        "Confusion matrix (positive class = buggy)",
        "                 predicted",
        "                 flagged   clean",
        f"  actual buggy    {cm.tp:>5}   {cm.fn:>5}",
        f"  actual clean    {cm.fp:>5}   {cm.tn:>5}",
        "",
        f"  precision : {cm.precision:.3f}",
        f"  recall    : {cm.recall:.3f}",
        f"  F1        : {cm.f1:.3f}",
        f"  accuracy  : {cm.accuracy:.3f}   (n={cm.total})",
    ]
    return "\n".join(lines)
