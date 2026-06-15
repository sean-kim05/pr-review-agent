# PR Review Agent

An AI agent that reviews **Python** pull requests by combining deterministic
static analysis (`ruff`, `semgrep`, the stdlib `ast`) with LLM reasoning
(Claude), and **measures itself** with an eval harness that reports
precision / recall on labeled PRs.

```
webhook in → ruff / semgrep / ast → Claude reasons over diff + tool output
           → structured findings out → all of it measured by an eval harness
```

The eval metric is the point. Every design decision serves the ability to put a
real, defensible precision/recall number on the agent's output.

## Architecture — three decoupled pieces

The whole project is built around keeping these separate, because that
decoupling is what makes the agent measurable:

1. **Core logic (`src/core/`)** — the "agent". Takes a raw diff, runs the tools,
   calls Claude, returns findings. Knows nothing about GitHub or web servers.
   One public entry point:

   ```python
   from core import review_diff
   result = review_diff(raw_diff)   # -> ReviewResult(findings=[...], summary="...")
   ```

2. **Webhook server (`src/server/`)** — a long-running FastAPI service that GitHub
   calls, which hands the diff to the core logic and posts findings back as PR
   review comments. All GitHub-specific code lives here.

3. **Eval harness (`src/eval/`)** — a script you run by hand (`python -m eval.run`).
   Loads a labeled PR dataset, calls the *same* `core.review_diff()` the webhook
   uses, and computes precision / recall / F1. No GitHub, no server needed.

Because the core is decoupled from the delivery mechanism, the exact same code is
exercised by a live webhook and by the test suite. **That is why it can be
measured.**

```
                         ┌─────────────────────┐
   GitHub webhook ─────▶ │  server/  (FastAPI)  │ ─┐
                         └─────────────────────┘  │
                                                   ├──▶  core.review_diff(raw_diff)
   labeled dataset ───▶  eval/  (python -m ...) ───┘         │
                                                              ▼
                                  parse diff → ruff + semgrep + ast → Claude
                                  → merge/dedup → ReviewResult
```

## How findings are produced

| Source | Catches | Severity examples |
|--------|---------|-------------------|
| `ruff` | lint defects, unused imports/vars, undefined names | F401→RISK, F821→BUG, E722→NIT |
| `semgrep` | security/anti-pattern rules (auto ruleset) | ERROR→BUG, WARNING→RISK |
| `ast` (stdlib) | mutable default args, bare `except`, inconsistent returns, unused params | mutable-default→BUG |
| Claude | logic bugs, broken contracts, off-by-one, missing test coverage | model-judged |

The deterministic analyzers run only on lines the PR changed. Because a webhook
PR diff is *all* the agent receives, the core reconstructs each changed file's
post-change content from the diff. For a **new file** that reconstruction is
complete, so ruff/semgrep/ast run fully. For a **modified file** the diff is
partial (context lines lose their enclosing scope), so the reconstruction may not
parse — in that case the deterministic tools are skipped for that file and the
LLM layer (which reads the raw diff directly) carries the review. This split is
intentional: tools handle what they can verify; Claude handles the rest.

## Quickstart

Requires Python 3.12 (3.11 also works for local dev). `semgrep` has **no native
Windows build** — on Windows it's skipped gracefully and the agent runs with
ruff + ast + Claude; it runs fully inside the Docker image (Linux).

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env                               # add your ANTHROPIC_API_KEY
```

### Run the eval harness (the resume line)

```bash
python -m eval.run                 # uses the seed dataset in data/
python -m eval.run -v              # also print every finding
python -m eval.run path/to/dataset.jsonl --min-precision 0.9 --min-recall 0.6
```

The seed dataset (`data/seed_dataset.json`, 5 hand-written PRs) lets the harness
run end-to-end immediately. Without an API key it scores **precision 1.0 /
recall 0.67** on the seed set using deterministic tools alone; the one missed PR
is a logic bug that only the LLM layer catches — set `ANTHROPIC_API_KEY` to close
that gap.

> ⚠️ The seed set proves the harness works — it is **not** a credible metric.
> A real number comes from a real dataset (see below). The headline metric below
> is reported on N hand-labeled real-world PRs.

### Build a real labeled dataset

The hand-labeling is ~60% of the real work and the part that makes the number
mean anything. The builder fetches recently merged PRs and their diffs; **you**
fill in the labels.

```bash
export GITHUB_TOKEN=ghp_...        # optional, raises the API rate limit
python -m eval.dataset psf/requests --limit 40 --out data/requests.jsonl
# then open each PR and set "label": "buggy" | "clean" by hand
python -m eval.run data/requests.jsonl
```

**Labeling heuristic:** a PR is `buggy` if a *later* commit/PR fixed a bug it
introduced; otherwise `clean`. The label is after-the-fact ground truth — the
agent under evaluation never sees it.

## Headline metrics

Reported on a hand-labeled dataset of **N real-world PRs** (fill in after you
build and run your dataset):

| Metric | Value |
|--------|-------|
| Precision | `X%` |
| Recall | `Y%` |
| F1 | `Z` |
| Dataset size | `N` PRs |

> Seed-set baseline (deterministic tools only, no API key): precision 1.0,
> recall 0.67, F1 0.80 on 5 PRs.

## Run it live (GitHub App + webhook)

1. **Create a GitHub App** (Settings → Developer settings → GitHub Apps):
   - Webhook URL → your server's `/webhook` (use [smee.io](https://smee.io) or
     ngrok in dev).
   - Webhook secret → a random string; put it in `GITHUB_WEBHOOK_SECRET`.
   - Permissions: **Pull requests: Read & write**, **Contents: Read-only**.
   - Subscribe to the **Pull request** event.
   - Generate a private key (`.pem`); set `GITHUB_APP_ID` and either
     `GITHUB_APP_PRIVATE_KEY` (PEM contents) or `GITHUB_APP_PRIVATE_KEY_PATH`.
2. **Install the App** on a repo.
3. **Run the server:**
   ```bash
   uvicorn server.app:app --reload --port 8000
   smee -u https://smee.io/your-channel -t http://localhost:8000/webhook
   ```
4. Open a PR. On `opened` / `synchronize` / `reopened` the agent reviews the diff
   and posts inline comments plus a summary review. Signatures are verified
   (HMAC-SHA256); unsigned/invalid requests are rejected.

`GET /health` returns `{"status": "ok"}` for health checks.

## Deploy

```bash
docker build -t pr-review-agent .
docker run -p 8000:8000 --env-file .env pr-review-agent
```

`railway.json` deploys the container to Railway (health-checked at `/health`).
Set the same env vars in the Railway dashboard.

## CI

`.github/workflows/ci.yml` runs `ruff`, the pytest suite, **and** the eval
harness as a quality gate — the build fails if precision/recall drop below the
configured floors, so a regression in review quality breaks the build like any
other test failure.

## Project layout

```
src/core/      models · diff_parser · tools (ruff/semgrep) · ast_analyzer · llm · orchestrator
src/server/    app (FastAPI webhook) · github_client (App auth, diff fetch, posting)
src/eval/      run (harness) · metrics · dataset (builder)
scripts/       make_seed_dataset.py
tests/         pytest suite (diff parsing, tools, ast, orchestrator, metrics, server)
data/          seed_dataset.json
```

## Scope (deliberate)

- **Python PRs only** — ruff/semgrep/ast are Python-tuned. The architecture is
  language-pluggable; the depth is on one language on purpose.
- **No frontend** — the GitHub PR is the UI.
- **No agent framework** — the "agent" is a structured pipeline you control.
- **No vector DB** — it's diff-in, comments-out; there's no retrieval.
