FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DG_DATA_DIR=/data

COPY pyproject.toml README.md ./
COPY gateway ./gateway
COPY agent ./agent

RUN pip install --no-cache-dir . && mkdir -p /data

EXPOSE 8600
VOLUME ["/data"]

CMD ["uvicorn", "gateway.main:app", "--host", "0.0.0.0", "--port", "8600"]
