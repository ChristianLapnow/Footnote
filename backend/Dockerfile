# One Dockerfile, two targets:
#   dev   used by docker compose: auto-reload plus the test and lint tools
#   prod  used on Azure: runtime dependencies only, runs as a non-root user
# "prod" is the last stage, so a plain `docker build` produces it.

FROM python:3.12-slim AS base

# uv installs exactly the versions pinned in uv.lock, so every build is the same.
COPY --from=ghcr.io/astral-sh/uv:0.11.0 /uv /bin/uv

# The virtualenv lives outside /app so that mounting the source code over /app
# during development does not hide the installed packages.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Copy only the dependency files first: Docker caches this layer, so
# dependencies are reinstalled only when they change, not on every code edit.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY . .

EXPOSE 8000


FROM base AS dev
RUN uv sync --frozen
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"]


FROM base AS prod
RUN useradd --create-home appuser
USER appuser
# Apply any new database migrations, then start the server.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
