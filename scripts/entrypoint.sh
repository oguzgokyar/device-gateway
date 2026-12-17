#!/usr/bin/env bash
set -e

# Olası yarım kalmış artık klasörleri temizle
rm -rf /data/app.staging /data/app.bak 2>/dev/null || true

if [ -f "/data/app/gateway/main.py" ]; then
    echo "[entrypoint] Kalıcı güncel sürüm başlatılıyor (/data/app)..."
    export PYTHONPATH="/data/app"
    cd /data/app
else
    echo "[entrypoint] İmaj sürümü başlatılıyor (/app)..."
    export PYTHONPATH="/app"
    cd /app
fi

exec uvicorn gateway.main:app --host 0.0.0.0 --port 8600 --proxy-headers --forwarded-allow-ips="*"
