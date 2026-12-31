# Build from the repository root: docker build -f apps/api/Dockerfile .
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS deps
WORKDIR /srv/apps/api
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv sync --frozen --no-dev --group local

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr libgomp1 \
  && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 10001 app
# The layout matches the repository, because settings are resolved relative to its root.
WORKDIR /srv/apps/api
COPY --from=deps /srv/apps/api/.venv .venv
COPY apps/api/alembic.ini ./
COPY apps/api/alembic alembic
COPY apps/api/app app
COPY data/syllabus /srv/data/syllabus
COPY Syllabus /srv/Syllabus
RUN mkdir -p /data && chown app:app /data
ENV PATH="/srv/apps/api/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONUTF8=1 DATA_DIR=/data TESSERACT_CMD=/usr/bin/tesseract
USER app
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=10s --start-period=120s --retries=5 \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=8)"]
# uvicorn starts WEB_CONCURRENCY processes (1 if it is not set); see "Many students at once" in docs/DEPLOYMENT.md.
# Idle connections stay open longer than the web server keeps them, so it never sends a request down one that is closing.
CMD ["sh", "-c", "python -m app.cli migrate && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-server-header --timeout-keep-alive 75"]
