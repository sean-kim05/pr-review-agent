"""The Claude reasoning layer.

Takes the parsed diff plus the deterministic findings already gathered, and asks
Claude to reason about correctness issues the tools can't catch: logic bugs,
broken contracts, off-by-one errors, missing test coverage for the change.

The model is constrained to emit JSON via structured outputs, and the result is
parsed defensively — a parse failure logs and returns [] rather than crashing
the pipeline.
"""

from __future__ import annotations

import json
import logging
import os

import anthropic

from core.models import Diff, Finding, Severity, Source

logger = logging.getLogger(__name__)

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 8000

_warned_no_key = False

# Structured-output schema: forces the model to return a JSON object with a
# `findings` list, so we never have to wrestle with prose or markdown fences.
_FINDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["BUG", "RISK", "NIT"]},
                    "file": {"type": "string"},
                    "line": {"type": "integer"},
                    "message": {"type": "string"},
                },
                "required": ["severity", "file", "line", "message"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["findings"],
    "additionalProperties": False,
}

_SYSTEM = (
    "You are a senior Python code reviewer reviewing a pull request diff. "
    "Deterministic tools (ruff, semgrep, an AST analyzer) have already run and "
    "their findings are given to you. Your job is to find correctness problems "
    "those tools cannot catch: logic bugs, off-by-one errors, broken or violated "
    "contracts between functions, incorrect error handling, race conditions, and "
    "changes that lack test coverage. "
    "Only report issues on lines that the diff actually changed. Do not repeat "
    "findings the tools already reported. Do not report pure style nits. "
    "Prefer precision over recall: report a BUG only when you are confident the "
    "code is wrong. Use RISK for plausible-but-uncertain hazards and NIT sparingly."
)


def _build_user_prompt(diff: Diff, existing: list[Finding]) -> str:
    """Render the diff and existing findings into the user turn."""
    parts: list[str] = ["## Pull request diff\n"]
    for f in diff.files:
        flag = " (new file)" if f.is_new else " (removed)" if f.is_removed else ""
        parts.append(f"### {f.path}{flag}")
        changed = sorted(f.changed_lines)
        parts.append(f"Changed (new-file) lines: {changed}\n")

    if existing:
        parts.append("\n## Findings already reported by deterministic tools")
        for f in existing:
            parts.append(
                f"- [{f.severity.value}] {f.file}:{f.line} ({f.source.value}"
                f"{'/' + f.rule if f.rule else ''}) {f.message}"
            )
    else:
        parts.append("\n## Deterministic tools reported no findings.")

    parts.append(
        "\nReturn JSON matching the schema: a `findings` list of "
        "{severity, file, line, message}. Return an empty list if you find nothing."
    )
    return "\n".join(parts)


def reason_about_diff(
    diff: Diff,
    existing: list[Finding],
    *,
    client: anthropic.Anthropic | None = None,
) -> list[Finding]:
    """Ask Claude for correctness findings beyond what the tools caught.

    Returns Findings tagged source=llm. On any API or parse error, logs and
    returns [] — the pipeline must never crash because the model misbehaved.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        global _warned_no_key
        if not _warned_no_key:
            _warned_no_key = True
            logger.warning("ANTHROPIC_API_KEY not set; skipping LLM reasoning layer")
        return []

    client = client or anthropic.Anthropic()
    prompt = _build_user_prompt(diff, existing)

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            thinking={"type": "adaptive"},
            system=_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": _FINDINGS_SCHEMA}},
        )
    except anthropic.APIError as exc:
        logger.warning("LLM reasoning call failed: %s", exc)
        return []

    if response.stop_reason == "refusal":
        logger.warning("LLM reasoning request was refused; returning no findings")
        return []

    text = next((b.text for b in response.content if b.type == "text"), "")
    payload = _parse_json(text)
    if payload is None:
        logger.warning("could not parse LLM JSON output; returning no findings")
        return []

    return _to_findings(payload)


def _parse_json(text: str) -> dict | None:
    """Parse JSON, tolerating stray markdown fences if structured output slipped."""
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        # strip a leading ```json / ``` fence and the trailing ```
        cleaned = cleaned.split("\n", 1)[-1] if "\n" in cleaned else cleaned
        cleaned = cleaned.rsplit("```", 1)[0]
    try:
        return json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        return None


def _to_findings(payload: dict) -> list[Finding]:
    findings: list[Finding] = []
    for item in payload.get("findings", []):
        try:
            severity = Severity(item["severity"])
        except (KeyError, ValueError):
            continue
        findings.append(
            Finding(
                severity=severity,
                file=str(item.get("file", "")),
                line=int(item.get("line", 1)),
                message=str(item.get("message", "")).strip(),
                source=Source.LLM,
            )
        )
    return findings
