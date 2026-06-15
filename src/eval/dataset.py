"""Dataset builder — speeds up assembling a REAL labeled dataset from open-source
repos. It does NOT auto-label; it fetches recently merged PRs and their diffs and
writes them to a JSONL file with the `label` field left blank for you to fill in
by hand.

Labeling heuristic (apply it yourself when filling in `label`):
    A PR is "buggy" if a *later* commit or PR fixed a bug that this PR introduced.
    Otherwise it's "clean". The PR title/url are included so you can open each one,
    check whether a follow-up "fix"/"revert"/"hotfix" references it, and label
    accordingly. This after-the-fact signal is the only honest way to label real
    PRs — the model under evaluation must never see the label.

Why manual: auto-labeling with an LLM would leak the thing we're measuring. The
boring hand-labeling is what turns precision/recall from a toy number into a
credible one — see the README.

Usage:
    export GITHUB_TOKEN=ghp_...                 # optional, raises rate limits
    python -m eval.dataset psf/requests --limit 40 --out data/requests.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

from dotenv import load_dotenv
from github import Github

load_dotenv()  # pick up GITHUB_TOKEN from a local .env if present


def fetch_diff(diff_url: str, token: str | None) -> str:
    """Fetch the raw unified diff for a PR from its diff_url."""
    req = urllib.request.Request(diff_url)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    req.add_header("User-Agent", "pr-review-agent-dataset-builder")
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - github.com only
        return resp.read().decode("utf-8", errors="replace")


def build_dataset(
    repo_name: str,
    out_path: Path,
    *,
    limit: int = 20,
    token: str | None = None,
    python_only: bool = True,
) -> int:
    """Write up to `limit` recently-merged PRs from `repo_name` to `out_path`.

    Returns the number of entries written. Each line is a JSON object:
        {pr_id, title, url, raw_diff, label: ""}
    """
    gh = Github(token) if token else Github()
    repo = gh.get_repo(repo_name)
    pulls = repo.get_pulls(state="closed", sort="updated", direction="desc")

    written = 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as out:
        for pr in pulls:
            if written >= limit:
                break
            if pr.merged_at is None:  # closed-but-not-merged → skip
                continue
            try:
                raw_diff = fetch_diff(pr.diff_url, token)
            except Exception as exc:  # network / rate-limit — skip this PR
                print(f"  ! skipping #{pr.number}: {exc}", file=sys.stderr)
                continue

            if python_only and not _touches_python(raw_diff):
                continue

            entry = {
                "pr_id": f"{repo_name}#{pr.number}",
                "title": pr.title,
                "url": pr.html_url,
                "raw_diff": raw_diff,
                "label": "",  # <-- fill in "buggy" or "clean" by hand
            }
            out.write(json.dumps(entry) + "\n")
            written += 1
            print(f"  + {entry['pr_id']}  {pr.title[:60]}")

    return written


def _touches_python(raw_diff: str) -> bool:
    return any(line.startswith("+++ ") and line.rstrip().endswith(".py") for line in raw_diff.splitlines())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build a labeled PR dataset (manual labeling).")
    parser.add_argument("repo", help="GitHub repo, e.g. psf/requests")
    parser.add_argument("--limit", type=int, default=20, help="Max merged PRs to fetch")
    parser.add_argument("--out", default="data/labeled.jsonl", help="Output JSONL path")
    parser.add_argument(
        "--all-languages",
        action="store_true",
        help="Include PRs that don't touch Python files (default: Python-only)",
    )
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("GITHUB_TOKEN not set — using unauthenticated API (low rate limit).",
              file=sys.stderr)

    count = build_dataset(
        args.repo,
        Path(args.out),
        limit=args.limit,
        token=token,
        python_only=not args.all_languages,
    )
    print(f"\nWrote {count} PR(s) to {args.out}. Now fill in the blank `label` field "
          "for each (\"buggy\" or \"clean\").")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
