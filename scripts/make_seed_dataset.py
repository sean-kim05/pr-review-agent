"""Generate data/seed_dataset.json — a tiny hand-labeled set so the eval harness
runs end-to-end immediately.

Each entry is a *new file* PR (the easiest valid diff to synthesize). The diffs
are built here rather than hand-written so the hunk headers are always correct.

Mix:
- Two buggy PRs caught by deterministic tools alone (mutable defaults) — so the
  harness produces non-trivial metrics even without an ANTHROPIC_API_KEY.
- One buggy PR with a logic bug only the LLM layer catches (an IndexError).
- Two clean PRs (one of which uses the correct `None` default sentinel).
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "seed_dataset.json"


def new_file_diff(path: str, content: str) -> str:
    """Build a valid git unified diff that adds `path` with `content`."""
    body_lines = content.splitlines()
    header = (
        f"diff --git a/{path} b/{path}\n"
        "new file mode 100644\n"
        "index 0000000..1111111\n"
        "--- /dev/null\n"
        f"+++ b/{path}\n"
        f"@@ -0,0 +1,{len(body_lines)} @@\n"
    )
    body = "".join(f"+{line}\n" for line in body_lines)
    return header + body


ENTRIES = [
    {
        "pr_id": "seed-buggy-mutable-list",
        "label": "buggy",
        "bug_line": 1,
        "raw_diff": new_file_diff(
            "cart.py",
            "def add_item(item, bucket=[]):\n"
            "    bucket.append(item)\n"
            "    return bucket\n",
        ),
    },
    {
        "pr_id": "seed-buggy-mutable-dict",
        "label": "buggy",
        "bug_line": 1,
        "raw_diff": new_file_diff(
            "registry.py",
            "def register(name, store={}):\n"
            "    store[name] = True\n"
            "    return store\n",
        ),
    },
    {
        "pr_id": "seed-buggy-index-error",
        "label": "buggy",
        "bug_line": 3,
        "raw_diff": new_file_diff(
            "stats.py",
            "def average(nums):\n"
            "    total = 0\n"
            "    for i in range(len(nums) + 1):\n"
            "        total += nums[i]\n"
            "    return total / len(nums)\n",
        ),
    },
    {
        "pr_id": "seed-clean-add",
        "label": "clean",
        "raw_diff": new_file_diff(
            "mathutil.py",
            "def add(a, b):\n"
            "    return a + b\n",
        ),
    },
    {
        "pr_id": "seed-clean-default-none",
        "label": "clean",
        "raw_diff": new_file_diff(
            "basket.py",
            "def add_item(item, bucket=None):\n"
            "    if bucket is None:\n"
            "        bucket = []\n"
            "    bucket.append(item)\n"
            "    return bucket\n",
        ),
    },
]


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(ENTRIES, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(ENTRIES)} entries to {OUT}")


if __name__ == "__main__":
    main()
