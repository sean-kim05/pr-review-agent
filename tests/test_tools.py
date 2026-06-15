"""Tests for the deterministic tool runners (Prompt 4).

semgrep has no native Windows build, so its runner is expected to return [] there;
the test asserts it degrades gracefully rather than asserting it finds anything.
"""

import pytest

from core.models import Source
from core.tools import run_ruff, run_semgrep, _which

MESSY = """\
import os
import sys


def bad( ):
    x = 1
    unused_local = 99
    return x
"""


@pytest.fixture()
def messy_file(tmp_path):
    p = tmp_path / "messy.py"
    p.write_text(MESSY, encoding="utf-8")
    return str(p)


@pytest.mark.skipif(_which("ruff") is None, reason="ruff not installed")
def test_ruff_finds_unused_imports(messy_file):
    findings = run_ruff(messy_file)
    assert findings, "ruff should report the unused imports"
    assert all(f.source is Source.RUFF for f in findings)
    # F401 = imported but unused
    assert any(f.rule == "F401" for f in findings)


def test_ruff_missing_tool_returns_empty(monkeypatch, messy_file):
    monkeypatch.setattr("core.tools._which", lambda name: None)
    assert run_ruff(messy_file) == []


def test_semgrep_never_crashes(messy_file):
    # On Windows semgrep is absent → []. On Linux/CI it may return findings.
    result = run_semgrep(messy_file)
    assert isinstance(result, list)
    assert all(f.source is Source.SEMGREP for f in result)
