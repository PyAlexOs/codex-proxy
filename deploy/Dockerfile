FROM python:3.12-slim

# curl: container healthcheck; ca-certificates: TLS to chatgpt.com/auth.openai.com.
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

RUN groupadd -g 1000 appuser && \
    useradd -u 1000 -g 1000 -m -s /bin/bash appuser

RUN mkdir /venv && chown appuser:appuser /venv

WORKDIR /app
RUN chown -R appuser:appuser /app
USER appuser

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_CACHE_DIR=/tmp/uv-cache \
    UV_PROJECT_ENVIRONMENT=/venv

COPY --chown=appuser:appuser pyproject.toml uv.lock README.md ./

# Two-step sync: dependencies first, then the project itself — so the heavy
# dependency layer stays cached across source-only changes.
RUN --mount=type=cache,target=/tmp/uv-cache,uid=1000,gid=1000 \
    uv sync --frozen --no-dev --no-install-project

COPY --chown=appuser:appuser src ./src

RUN --mount=type=cache,target=/tmp/uv-cache,uid=1000,gid=1000 \
    uv sync --frozen --no-dev

ENV PATH="/venv/bin:$PATH"

EXPOSE 8787

# OAuth credentials are read from $HOME/.codex-proxy (mount it at runtime).
CMD ["codex-proxy", "serve", "--host", "0.0.0.0", "--port", "8787"]
