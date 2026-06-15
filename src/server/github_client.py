"""All GitHub-specific plumbing for the webhook server.

Keeps GitHub App auth, diff fetching, and review posting out of core/. The server
module imports these helpers; core/ never does.
"""

from __future__ import annotations

import logging
import os
import urllib.request

from github import Auth, Github, GithubIntegration
from github.GithubException import GithubException

from core.models import ReviewResult, Severity

logger = logging.getLogger(__name__)

_API_ROOT = "https://api.github.com"

# Emoji-free severity tags keep comments readable in any client.
_TAG = {Severity.BUG: "🐛 BUG", Severity.RISK: "⚠️ RISK", Severity.NIT: "💡 NIT"}


def _private_key() -> str:
    """Load the GitHub App private key from env (inline PEM or a file path)."""
    inline = os.environ.get("GITHUB_APP_PRIVATE_KEY")
    if inline:
        return inline.replace("\\n", "\n")  # tolerate escaped newlines in env
    path = os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH")
    if path:
        return open(path, encoding="utf-8").read()
    raise RuntimeError(
        "Set GITHUB_APP_PRIVATE_KEY (PEM contents) or GITHUB_APP_PRIVATE_KEY_PATH."
    )


def installation_client(installation_id: int) -> Github:
    """Return a Github client authenticated as the given App installation."""
    app_id = os.environ["GITHUB_APP_ID"]
    auth = Auth.AppAuth(app_id, _private_key())
    integration = GithubIntegration(auth=auth)
    token = integration.get_access_token(installation_id).token
    return Github(auth=Auth.Token(token))


def fetch_pr_diff(installation_id: int, repo_full_name: str, pr_number: int) -> str:
    """Fetch a PR's unified diff using the installation token."""
    app_id = os.environ["GITHUB_APP_ID"]
    auth = Auth.AppAuth(app_id, _private_key())
    token = GithubIntegration(auth=auth).get_access_token(installation_id).token

    url = f"{_API_ROOT}/repos/{repo_full_name}/pulls/{pr_number}"
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github.diff")
    req.add_header("User-Agent", "pr-review-agent")
    with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - api.github.com
        return resp.read().decode("utf-8", errors="replace")


def post_review(
    gh: Github, repo_full_name: str, pr_number: int, result: ReviewResult
) -> None:
    """Post findings as inline review comments and the summary as a review body.

    Inline comments are anchored to file+line on the PR head commit. A finding
    whose line isn't part of the diff can't be commented inline — those are rolled
    into the summary so nothing is silently dropped.
    """
    repo = gh.get_repo(repo_full_name)
    pr = repo.get_pull(pr_number)
    head_commit = repo.get_commit(pr.head.sha)

    orphaned: list[str] = []
    for finding in result.findings:
        body = f"**{_TAG[finding.severity]}** ({finding.source.value}): {finding.message}"
        try:
            pr.create_review_comment(
                body=body,
                commit=head_commit,
                path=finding.file,
                line=finding.line,
                side="RIGHT",
            )
        except GithubException as exc:
            logger.info(
                "could not place inline comment on %s:%s (%s); rolling into summary",
                finding.file,
                finding.line,
                exc.status,
            )
            orphaned.append(f"- {body} (`{finding.file}:{finding.line}`)")

    summary = f"## 🤖 PR review agent\n\n{result.summary}"
    if orphaned:
        summary += "\n\n### Additional findings (outside the diff hunks)\n" + "\n".join(orphaned)

    pr.create_review(body=summary, event="COMMENT")
