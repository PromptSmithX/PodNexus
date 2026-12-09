FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
COPY app ./app
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && uv sync --frozen --no-dev \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
COPY alembic.ini ./
COPY migrations ./migrations
COPY tests/fixtures ./tests/fixtures
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
