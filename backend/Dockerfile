# AI-E-Book backend — Cloud Run image.
# Build context: backend/ (see .dockerignore — .env and tokens are excluded).
FROM ghcr.io/astral-sh/uv:python3.14-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=0 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Install dependencies first (cached unless pyproject/uv.lock change).
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Install the project itself.
COPY src ./src
RUN uv sync --frozen --no-dev

# Cloud Run injects $PORT (default 8080); the app must listen on 0.0.0.0:$PORT.
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn ai_ebook.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
