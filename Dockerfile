# Playwright image with all browsers pre-installed
FROM mcr.microsoft.com/playwright/python:v1.57.0-noble AS builder

ARG ENVIRONMENT=production
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
ENV UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# Install UV for fast dependency management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Install dependencies
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project $([ "$ENVIRONMENT" = "local" ] && echo "" || echo "--no-dev")

FROM mcr.microsoft.com/playwright/python:v1.57.0-noble

ARG ENVIRONMENT=production
# Set environment
ENV ENVIRONMENT=${ENVIRONMENT} \
    HOME="/home/non-root" \
    PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Create directories
RUN addgroup --system non-root \
  && adduser --system --ingroup non-root --home /home/non-root non-root \
  && mkdir -p /home/non-root /app/recordings /app/data \
  && chown -R non-root:non-root /home/non-root /app

COPY --from=builder --chown=non-root:non-root /app/.venv /app/.venv
# Copy application code
COPY --chown=non-root:non-root . .

USER non-root

# Expose port
EXPOSE 8000

# Run the application
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
