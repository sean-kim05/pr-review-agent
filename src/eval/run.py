"""Evaluation harness — the resume line.

Loads a labeled PR dataset, runs the SAME core.review_diff() that the webhook
server uses on each entry, decides whether the agent "flagged" the PR (produced a
BUG-severity finding), and reports precision / recall / F1 against the labels.

Dataset format — a JSON list (or JSONL) of entries:
    {"pr_id": "...", "raw_diff": "<unified diff>", "label": "buggy" | "clean",
     "bug_line": 42}   # bug_line optional, for buggy entries

Run it:
    python -m eval.run                      # uses data/seed_dataset.json
    python -m eval.run path/to/dataset.json
    python -m eval.run path/to/dataset.jsonl --verbose
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from core import review_diff
from eval.metrics import format_report, score

load_dotenv()  # pick up ANTHROPIC_API_KEY from a local .env if present

DEFAULT_DATASET = Path(__file__).resolve().parents[2] / "data" / "seed_dataset.json"


def load_dataset(path: Path) -> list[dict]:
    """Load a dataset from .json (a list) or .jsonl (one object per line)."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError(f"{path} must contain a JSON list of entries")
    return data


def evaluate(
    entries: list[dict],
    *,
    verbose: bool = False,
    min_precision: float = 0.0,
    min_recall: float = 0.0,
    min_f1: float = 0.0,
) -> int:
    """Run the agent over every entry, print per-PR results and the metrics.

    Returns a process exit code: 0 if all configured thresholds are met, 1 if any
    metric falls below its floor (used by CI to gate merges on quality).
    """
    predictions: list[tuple[bool, bool]] = []

    for entry in entries:
        pr_id = entry.get("pr_id", "?")
        label = entry.get("label", "").lower()
        if label not in {"buggy", "clean"}:
            print(f"  ! skipping {pr_id}: label must be 'buggy' or 'clean', got {label!r}")
            continue
        is_buggy = label == "buggy"

        result = review_diff(entry["raw_diff"])
        flagged = result.has_bug
        predictions.append((is_buggy, flagged))

        mark = _outcome_mark(is_buggy, flagged)
        print(f"  {mark} {pr_id:<24} label={label:<6} flagged={flagged}")
        if verbose:
            for f in result.findings:
                print(f"        [{f.severity.value}] {f.file}:{f.line} "
                      f"({f.source.value}) {f.message[:70]}")

    cm = score(predictions)
    print("\n" + format_report(cm))

    failures = []
    if cm.precision < min_precision:
        failures.append(f"precision {cm.precision:.3f} < {min_precision:.3f}")
    if cm.recall < min_recall:
        failures.append(f"recall {cm.recall:.3f} < {min_recall:.3f}")
    if cm.f1 < min_f1:
        failures.append(f"F1 {cm.f1:.3f} < {min_f1:.3f}")
    if failures:
        print("\nFAILED quality gate: " + "; ".join(failures))
        return 1
    return 0


def _outcome_mark(is_buggy: bool, flagged: bool) -> str:
    correct = is_buggy == flagged
    return "PASS" if correct else "FAIL"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the PR-review agent.")
    parser.add_argument(
        "dataset",
        nargs="?",
        default=str(DEFAULT_DATASET),
        help="Path to a .json or .jsonl labeled dataset (default: data/seed_dataset.json)",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Print every finding per PR."
    )
    parser.add_argument("--min-precision", type=float, default=0.0,
                        help="Fail (exit 1) if precision is below this.")
    parser.add_argument("--min-recall", type=float, default=0.0,
                        help="Fail (exit 1) if recall is below this.")
    parser.add_argument("--min-f1", type=float, default=0.0,
                        help="Fail (exit 1) if F1 is below this.")
    args = parser.parse_args(argv)

    path = Path(args.dataset)
    if not path.exists():
        print(f"Dataset not found: {path}", file=sys.stderr)
        return 1

    entries = load_dataset(path)
    print(f"Evaluating {len(entries)} PR(s) from {path.name}\n")
    return evaluate(
        entries,
        verbose=args.verbose,
        min_precision=args.min_precision,
        min_recall=args.min_recall,
        min_f1=args.min_f1,
    )


if __name__ == "__main__":
    raise SystemExit(main())
