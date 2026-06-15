"""End-to-end tests for the orchestrator's deterministic path (Prompt 7).

These run with no ANTHROPIC_API_KEY, so the LLM layer is skipped and only the
deterministic analyzers contribute — which is exactly what we want to assert here.
"""

from core import Severity, review_diff


def _new_file_diff(path: str, content: str) -> str:
    body = content.splitlines()
    header = (
        f"diff --git a/{path} b/{path}\n"
        "new file mode 100644\nindex 0000000..1111111\n"
        f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(body)} @@\n"
    )
    return header + "".join(f"+{line}\n" for line in body)


def test_new_file_with_mutable_default_is_flagged(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    diff = _new_file_diff(
        "cart.py",
        "def add_item(item, bucket=[]):\n    bucket.append(item)\n    return bucket\n",
    )
    result = review_diff(diff)
    assert result.has_bug
    assert any(f.severity is Severity.BUG and f.rule == "mutable-default" for f in result.findings)


def test_clean_new_file_has_no_bug(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    diff = _new_file_diff("mathutil.py", "def add(a, b):\n    return a + b\n")
    result = review_diff(diff)
    assert not result.has_bug


def test_empty_diff_is_clean(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = review_diff("")
    assert result.findings == []
    assert "no issues" in result.summary.lower()
