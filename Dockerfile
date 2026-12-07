# pkb as a remote MCP server: Streamable HTTP with bearer tokens.
# The vault is mounted at /vault; see docs/remote.md.
FROM python:3.13-slim

# git: one commit per change in the vault's history.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory '*'

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv pip install --system --no-cache .

# FastEmbed downloads its model on first use: keep it in a volume.
ENV FASTEMBED_CACHE_PATH=/cache/fastembed \
    PKB_ACTOR=remote \
    PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 1000 pkb && mkdir -p /cache && chown pkb /cache
USER pkb

EXPOSE 8788
HEALTHCHECK --interval=30s --timeout=5s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8788/health')"
# Tokens: `docker compose run --rm pkb pkb --vault /vault token add <name>`.
# PKB_ALLOWED_HOSTS must name the public host (e.g. kb.example.com).
CMD ["pkb", "--vault", "/vault", "serve", "--transport", "http", "--host", "0.0.0.0", "--port", "8788"]
