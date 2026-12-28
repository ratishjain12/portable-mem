# The self-hosted server: MCP, dashboard and API on one port (8765).
# Embeddings come from an API (PORTABLE_MEM_EMBEDDER=openai:<model>); no model
# is downloaded into the image or at runtime.

FROM node:24-slim AS web
RUN corepack enable
WORKDIR /web
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/ ./
RUN pnpm build


FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1
ARG EXTRAS="--extra http --extra postgres --extra qdrant --extra openai"

WORKDIR /app
# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project $EXTRAS
COPY src ./src
RUN uv sync --locked $EXTRAS
# api.py serves the UI from <repo>/web/dist, relative to src/.
COPY --from=web /web/dist ./web/dist

RUN useradd --system --uid 10001 --home-dir /data --create-home mem
USER mem
# Only used with the sqlite store; the compose stack uses Postgres.
ENV PORTABLE_MEM_STORE_URL=/data/memory.db
VOLUME /data

EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=4)"
CMD ["portable-mem", "http", "--host", "0.0.0.0", "--port", "8765"]
