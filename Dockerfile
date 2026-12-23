# - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
# BUILD STAGE: Create a virtual environment with dependencies
# - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
FROM mcr.microsoft.com/playwright/python:v1.57.0-noble AS builder

ARG ENVIRONMENT=production
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
ENV UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Install UV for fast dependency management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Install the production dependency set from the lockfile
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project $([ "$ENVIRONMENT" = "local" ] && echo "" || echo "--no-dev")


# - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
# RUNTIME STAGE: Copy venv and app, then run as non-root
# - - - - - - - - - - - - - - - - - - - - - - - - - - - - -
FROM mcr.microsoft.com/playwright/python:v1.57.0-noble

ARG ENVIRONMENT=production
ENV ENVIRONMENT=${ENVIRONMENT} \
    HOME="/home/non-root" \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN addgroup --system non-root \
  && adduser --system --ingroup non-root --home /home/non-root non-root \
  && mkdir -p /home/non-root /app/recordings /app/data \
  && chown -R non-root:non-root /home/non-root /app

COPY --from=builder --chown=non-root:non-root /app/.venv /app/.venv
COPY --chown=non-root:non-root app ./app

USER non-root

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
