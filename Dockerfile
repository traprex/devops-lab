# syntax=docker/dockerfile:1
FROM python:3.12-slim

ARG APP_VERSION=1.0.0
ARG GIT_SHA=local
LABEL org.opencontainers.image.title="TrapRex DevOps Lab" \
      org.opencontainers.image.version="${APP_VERSION}" \
      org.opencontainers.image.revision="${GIT_SHA}" \
      org.opencontainers.image.source="https://github.com/traprex/devops-lab"

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 PORT=8080 DB_PATH=/data/lab.sqlite3 \
    APP_VERSION=${APP_VERSION} APP_COMMIT=${GIT_SHA}

# Runtime sem root; apenas /data deve ser gravável.
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin app \
    && mkdir -p /app /data \
    && chown -R 10001:10001 /app /data

WORKDIR /app
COPY --chown=10001:10001 server.py index.html styles.css app.js ./
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=2).read()"]
CMD ["python", "server.py"]
