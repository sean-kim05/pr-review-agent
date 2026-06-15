"""Runners that shell out to deterministic static-analysis tools and map their
output into `Finding` objects.

Design rules:
- Each runner takes a path to a single Python file.
- Tool-not-found, timeouts, and unparseable output never crash the pipeline:
  they log and return an empty list.
- A tool exiting non-zero is normal (ruff/semgrep return non-zero when they find
  issues), so we parse stdout regardless of the exit code.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from typing import Any

from core.models import Finding, Severity, Source

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 60

# Tools we've already warned about being missing — keeps the eval loop quiet.
_warned_missing: set[str] = set()

# ruff codes we consider real defects rather than style nits.
_RUFF_BUG_PREFIXES = ("E9",)  # syntax errors
_RUFF_BUG_CODES = {"F821", "F822", "F811", "F706", "F707"}  # undefined/redefined/control-flow
_RUFF_RISK_PREFIX = "F"  # pyflakes: unused imports/vars, f-string issues, etc.


def _which(name: str) -> str | None:
    """Resolve an executable, also checking the active Python env's bin/Scripts dir.

    Console scripts (ruff, semgrep) install next to the interpreter, which isn't
    necessarily on PATH when the venv isn't activated — so look there too.
    """
    found = shutil.which(name)
    if found:
        return found
    env_dir = os.path.dirname(sys.executable)
    for candidate in (os.path.join(env_dir, name), os.path.join(env_dir, name + ".exe")):
        if os.path.isfile(candidate):
            return candidate
    return None


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str] | None:
    """Run a subprocess, returning None if the executable is missing or times out."""
    exe = _which(cmd[0])
    if exe is None:
        if cmd[0] not in _warned_missing:
            _warned_missing.add(cmd[0])
            logger.warning("tool not found on PATH: %s (skipping)", cmd[0])
        return None
    try:
        return subprocess.run(
            [exe, *cmd[1:]],
            capture_output=True,
            text=True,
            timeout=_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        logger.warning("tool timed out: %s", cmd[0])
        return None
    except OSError as exc:  # pragma: no cover - defensive
        logger.warning("tool failed to start: %s (%s)", cmd[0], exc)
        return None


def _ruff_severity(code: str) -> Severity:
    if code.startswith(_RUFF_BUG_PREFIXES) or code in _RUFF_BUG_CODES:
        return Severity.BUG
    if code.startswith(_RUFF_RISK_PREFIX):
        return Severity.RISK
    return Severity.NIT


def run_ruff(file_path: str) -> list[Finding]:
    """Run `ruff check` on a file and map its JSON output to Findings."""
    proc = _run(["ruff", "check", "--output-format=json", "--force-exclude", file_path])
    if proc is None or not proc.stdout.strip():
        return []

    try:
        items: list[dict[str, Any]] = json.loads(proc.stdout)
    except json.JSONDecodeError:
        logger.warning("could not parse ruff JSON for %s", file_path)
        return []

    findings: list[Finding] = []
    for item in items:
        code = item.get("code") or "RUFF"
        location = item.get("location") or {}
        line = int(location.get("row") or 1)
        findings.append(
            Finding(
                severity=_ruff_severity(code),
                file=file_path,
                line=line,
                message=item.get("message", "").strip(),
                source=Source.RUFF,
                rule=code,
            )
        )
    return findings


def _semgrep_severity(level: str) -> Severity:
    return {
        "ERROR": Severity.BUG,
        "WARNING": Severity.RISK,
        "INFO": Severity.NIT,
    }.get((level or "").upper(), Severity.RISK)


def run_semgrep(file_path: str) -> list[Finding]:
    """Run semgrep with its auto ruleset on a file and map results to Findings.

    Note: semgrep has no native Windows build, so on Windows this returns [] (the
    `_run` helper reports the missing executable). It runs fully inside the Linux
    Docker image used for deployment.
    """
    proc = _run(["semgrep", "scan", "--json", "--quiet", "--config", "auto", file_path])
    if proc is None or not proc.stdout.strip():
        return []

    try:
        payload: dict[str, Any] = json.loads(proc.stdout)
    except json.JSONDecodeError:
        logger.warning("could not parse semgrep JSON for %s", file_path)
        return []

    findings: list[Finding] = []
    for result in payload.get("results", []):
        extra = result.get("extra") or {}
        start = result.get("start") or {}
        findings.append(
            Finding(
                severity=_semgrep_severity(extra.get("severity", "")),
                file=result.get("path", file_path),
                line=int(start.get("line") or 1),
                message=(extra.get("message") or "").strip(),
                source=Source.SEMGREP,
                rule=result.get("check_id"),
            )
        )
    return findings
