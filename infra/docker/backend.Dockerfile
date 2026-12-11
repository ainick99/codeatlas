# syntax=docker/dockerfile:1
# Backend image: API, worker and Python tooling (tests, type checks, OpenAPI export).
#
# Development: the repository is bind-mounted over /workspace, so code changes apply without a
# rebuild; rebuild only when dependencies (uv.lock) change. Production images are derived from
# this in Milestone 13 (without dev dependencies, with a read-only root filesystem).
FROM python:3.14.11-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /uvx /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:${PATH}"

WORKDIR /workspace

# Third-party dependencies first, so this layer is reused until uv.lock changes.
COPY pyproject.toml uv.lock .python-version ./
COPY apps/backend/pyproject.toml apps/backend/pyproject.toml
COPY analysis/pyproject.toml analysis/pyproject.toml
RUN uv sync --locked --no-install-workspace

# Workspace packages, installed in editable mode so the bind mount replaces them live.
COPY apps/backend apps/backend
COPY analysis analysis
RUN uv sync --locked

RUN useradd --create-home --uid 10001 --user-group app
USER app

EXPOSE 8000
CMD ["python", "-m", "codeatlas.api"]
