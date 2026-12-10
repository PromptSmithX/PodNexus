FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && uv sync --frozen --no-dev --no-install-project \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
# Code last: a code change never re-downloads OS packages or browsers.
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
COPY tests/fixtures ./tests/fixtures
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
