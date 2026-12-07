FROM python:3.12-slim

# Copy uv binary from the official Astral image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app

# Install dependencies first so Docker caches this layer across code edits
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source
COPY src/ ./src/
RUN mkdir -p /app/data

ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH="/app/src"
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

# Render injects $PORT automatically (defaults to 8000 locally)
CMD ["sh", "-c", "uvicorn repoatlas.main:app --host 0.0.0.0 --port ${PORT:-8000}"]