FROM node:22-alpine AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --silent || npm install --silent
COPY web ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app

ARG SOURCE_COMMIT=unknown
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DG_ENV=prod \
    DG_DATA_DIR=/data \
    SOURCE_COMMIT=${SOURCE_COMMIT}

COPY pyproject.toml README.md ./
COPY gateway ./gateway
COPY agent ./agent
COPY scripts/entrypoint.sh ./scripts/entrypoint.sh
COPY --from=web-build /web/dist ./web/dist

RUN pip install --no-cache-dir . && chmod +x /app/scripts/entrypoint.sh && mkdir -p /data

EXPOSE 8600
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8600/healthz', timeout=3)" || exit 1

CMD ["/app/scripts/entrypoint.sh"]
