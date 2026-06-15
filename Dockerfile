# PR Review Agent — webhook server image.
# Python 3.12 (the project's target runtime) on a slim Debian base where semgrep
# and ruff both install and run natively (unlike Windows dev machines).
FROM python:3.12-slim

# git is handy for semgrep's repo-aware features; build-essential covers any
# source builds in the dependency tree.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install dependencies first for better layer caching.
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir .

# Confirm the deterministic tools are present in the image.
RUN ruff --version && semgrep --version

ENV PYTHONUNBUFFERED=1
EXPOSE 8000

# Railway/Fly inject $PORT; default to 8000 locally.
CMD ["sh", "-c", "uvicorn server.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
