# syntax=docker/dockerfile:1

FROM python:3.12-slim AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.9.16 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

RUN groupadd --system app && useradd --system --gid app --home-dir /app app

# dependency layer, cached until pyproject.toml or uv.lock change
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev

COPY --chown=app:app app ./app
COPY --chown=app:app dashboard ./dashboard
COPY --chown=app:app queries ./queries

USER app

# One image, two roles: compose overrides the command for the dashboard
# (streamlit run ...) while the worker runs python -m app.worker.
CMD ["python", "-m", "app.worker"]

# --- test: dev dependencies + the suite. Built on demand by `make test-analytics`;
# compose always uses the runtime target, so pytest never ships to production.
FROM runtime AS test
USER root
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --group dev
COPY --chown=app:app tests ./tests
USER app
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
