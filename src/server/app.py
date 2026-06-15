"""FastAPI webhook server — the GitHub delivery layer.

Receives GitHub `pull_request` events, verifies the webhook signature, runs the
core agent on the PR diff, and posts the findings back. This module is the only
place that knows about GitHub or HTTP; it calls core.review_diff() and nothing
in core/ calls back into here.

Run locally:
    uvicorn server.app:app --reload --port 8000
Expose it to GitHub with smee.io or ngrok during development.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os

from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request

from core import review_diff
from server import github_client

load_dotenv()  # read GITHUB_* / ANTHROPIC_API_KEY from a local .env if present
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="PR Review Agent")

_REVIEWABLE_ACTIONS = {"opened", "synchronize", "reopened"}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _verify_signature(body: bytes, signature: str | None) -> None:
    """Reject the request unless the HMAC-SHA256 signature matches our secret."""
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(status_code=500, detail="GITHUB_WEBHOOK_SECRET not configured")
    if not signature or not signature.startswith("sha256="):
        raise HTTPException(status_code=401, detail="missing or malformed signature")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=401, detail="invalid signature")


@app.post("/webhook")
async def webhook(
    request: Request,
    x_github_event: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
) -> dict[str, object]:
    body = await request.body()
    _verify_signature(body, x_hub_signature_256)

    if x_github_event == "ping":
        return {"status": "pong"}
    if x_github_event != "pull_request":
        return {"status": "ignored", "reason": f"event {x_github_event!r} not handled"}

    payload = await request.json()
    action = payload.get("action")
    if action not in _REVIEWABLE_ACTIONS:
        return {"status": "ignored", "reason": f"action {action!r} not reviewable"}

    try:
        installation_id = payload["installation"]["id"]
        repo_full_name = payload["repository"]["full_name"]
        pr_number = payload["pull_request"]["number"]
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=f"malformed payload: missing {exc}")

    logger.info("reviewing %s#%s (action=%s)", repo_full_name, pr_number, action)

    diff = github_client.fetch_pr_diff(installation_id, repo_full_name, pr_number)
    result = review_diff(diff)

    gh = github_client.installation_client(installation_id)
    github_client.post_review(gh, repo_full_name, pr_number, result)

    logger.info("posted review for %s#%s: %s", repo_full_name, pr_number, result.summary)
    return {
        "status": "reviewed",
        "pr": f"{repo_full_name}#{pr_number}",
        "findings": len(result.findings),
        "counts": result.counts(),
    }
