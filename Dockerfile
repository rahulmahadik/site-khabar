FROM ghcr.io/astral-sh/uv:0.13.5 AS uv

FROM python:3.15-slim
WORKDIR /srv
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_PYTHON_DOWNLOADS=never PATH=/srv/.venv/bin:$PATH
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv uv sync --locked --no-dev --no-cache --compile-bytecode
COPY app app
COPY docs/*.md docs/
RUN python -m compileall -q app \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin khabar \
    && install -d -o khabar -g khabar -m 700 /data /backups
USER khabar
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
