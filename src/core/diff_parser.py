"""Parse a unified git diff string into the `Diff` model.

We lean on the `unidiff` library rather than hand-rolling diff parsing — it handles
the fiddly edge cases (renames, new/removed files, multiple hunks, \\ No newline).
"""

from __future__ import annotations

import logging

from unidiff import PatchSet
from unidiff.errors import UnidiffParseError

from core.models import Diff, FileDiff, Hunk

logger = logging.getLogger(__name__)


def parse_diff(raw_diff: str) -> Diff:
    """Parse a unified diff into a `Diff`.

    Args:
        raw_diff: the unified diff text (e.g. output of `git diff` or a GitHub PR diff).

    Returns:
        A `Diff` with one `FileDiff` per changed file. Line numbers in hunks are
        1-based and refer to the new (post-change) file.
    """
    if not raw_diff or not raw_diff.strip():
        return Diff(files=[])

    raw_diff = raw_diff.lstrip("﻿")  # strip a UTF-8 BOM if present
    try:
        patch = PatchSet(raw_diff)
    except UnidiffParseError as exc:
        logger.warning("failed to parse diff: %s", exc)
        return Diff(files=[])
    files: list[FileDiff] = []

    for patched_file in patch:
        # `target_file` looks like "b/path/to/file.py"; strip the b/ prefix.
        path = patched_file.path
        file_diff = FileDiff(
            path=path,
            is_new=patched_file.is_added_file,
            is_removed=patched_file.is_removed_file,
        )

        for hunk in patched_file:
            added: list[int] = []
            removed: list[int] = []
            for line in hunk:
                if line.is_added and line.target_line_no is not None:
                    added.append(line.target_line_no)
                elif line.is_removed and line.source_line_no is not None:
                    removed.append(line.source_line_no)

            file_diff.hunks.append(
                Hunk(
                    old_start=hunk.source_start,
                    old_count=hunk.source_length,
                    new_start=hunk.target_start,
                    new_count=hunk.target_length,
                    added_lines=added,
                    removed_lines=removed,
                )
            )

        files.append(file_diff)

    return Diff(files=files)


def reconstruct_new_files(raw_diff: str) -> dict[str, str]:
    """Reconstruct the post-change content of each file from the diff.

    A unified diff only carries the changed hunks plus a few context lines, not
    the whole file — so this is a *partial* reconstruction: every line that
    appears on the target side of a hunk (context + additions) is placed at its
    true line number, and gaps between hunks are filled with blank lines so line
    numbers stay exact. That lets ruff/semgrep/ast report at line numbers that
    match the diff, at the cost of some false positives where unseen code is
    blanked out (callers filter findings to changed lines to compensate).

    Returns a mapping of file path -> reconstructed source. Removed files are
    skipped.
    """
    if not raw_diff or not raw_diff.strip():
        return {}

    raw_diff = raw_diff.lstrip("﻿")  # strip a UTF-8 BOM if present
    try:
        patch = PatchSet(raw_diff)
    except UnidiffParseError as exc:
        logger.warning("failed to parse diff for reconstruction: %s", exc)
        return {}
    result: dict[str, str] = {}

    for patched_file in patch:
        if patched_file.is_removed_file:
            continue
        line_map: dict[int, str] = {}
        for hunk in patched_file:
            for line in hunk:
                if line.target_line_no is None:  # a removed line — not on target side
                    continue
                line_map[line.target_line_no] = line.value.rstrip("\n")
        if not line_map:
            result[patched_file.path] = ""
            continue
        max_line = max(line_map)
        content = "\n".join(line_map.get(n, "") for n in range(1, max_line + 1))
        # A file may legitimately start with a UTF-8 BOM (valid to the interpreter),
        # but ast.parse() of a *string* rejects it — drop it for analysis.
        result[patched_file.path] = content.lstrip("﻿")

    return result
