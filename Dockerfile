# syntax=docker/dockerfile:1
# One image for every process of the project: the API, the worker, the migrations and both bots
# (docker-compose.prod.yml gives each of them its own command).
# Target: linux/arm64 (Oracle VM.Standard.A1.Flex). Built in GitHub Actions on a native arm64
# runner (see .github/workflows/ci.yml); it can also be built on the VM: `docker compose build`.

# ---- builder: installs the locked runtime dependencies into /app/.venv -----------------------
FROM python:3.12-slim AS builder

# uv is copied from its official image (a pinned version; it is not a dependency of the project).
COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /usr/local/bin/uv

# COMPILE_BYTECODE: faster start. LINK_MODE=copy: the venv must not point into uv's cache.
# PYTHON_DOWNLOADS=never: use the Python of this image, the one the runtime stage has too.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Only the files that define the dependencies: this layer stays cached until they change.
COPY pyproject.toml uv.lock ./
# --locked: fail if uv.lock does not match pyproject.toml. --no-dev: no pytest, ruff, mypy.
RUN uv sync --locked --no-dev --no-install-project

# ---- runtime ---------------------------------------------------------------------------------
FROM python:3.12-slim

# tzdata: the worker schedule uses the local time of the machine (TZ is set in the compose file).
RUN apt-get update \
    && apt-get install --yes --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

# A fixed non-root user: a bug in the app must not mean root in the container.
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY --from=builder /app/.venv /app/.venv

# No .env here: all settings come from environment variables set by compose. Secrets never
# enter the image.
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations
COPY scripts ./scripts

# The weekly audit writes here (a volume in compose). The image directory gives a new volume
# its owner.
RUN mkdir reports && chown app:app reports

# The code is owned by root and read-only for the app user, so the bytecode is compiled now.
RUN python -m compileall -q app migrations scripts

USER app

# The default process is the API; compose overrides the command for the other services.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
