# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    YESNO_HOST=0.0.0.0 \
    YESNO_PORT=8765 \
    YESNO_AUDIT_LOG=/data/audit.jsonl

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src/ ./src/

RUN pip install --no-cache-dir --no-deps . \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin yesno \
    && mkdir -p /data \
    && chown -R yesno:yesno /app /data

USER yesno

EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=2).read()"]

ENTRYPOINT ["yesno"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8765", "--no-session-file"]
