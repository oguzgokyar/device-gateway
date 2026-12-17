#!/usr/bin/env bash
# ==============================================================================
# Cihaz Köprüsü (device-gateway) — VPS Tek-Komut GitHub Güncelleme Betiği
# Kullanım: ./scripts/update-vps.sh [dal_adi]
# ==============================================================================
set -euo pipefail

BRANCH="${1:-master}"
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "[1/4] GitHub'dan güncel sürüm çekiliyor (origin/$BRANCH)..."
git fetch origin "$BRANCH"
git pull --ff-only origin "$BRANCH"

COMMIT_SHA="$(git rev-parse --short HEAD)"
echo "[2/4] Yeni sürüm derleniyor ve başlatılıyor (commit: $COMMIT_SHA)..."
if [ ! -f .env ]; then
    cp .env.example .env
    echo "⚠️  .env oluşturuldu — DG_PUBLIC_URL değerini kontrol edin."
fi

APP_COMMIT="$COMMIT_SHA" docker compose up -d --build --remove-orphans

echo "[3/4] Sağlık kontrolü bekleniyor (/healthz)..."
PORT="${DG_BIND_PORT:-8600}"
for i in $(seq 1 20); do
    if curl -fsS "http://127.0.0.1:${PORT}/healthz" >/dev/null 2>&1; then
        echo "[4/4] Güncelleme başarılı!"
        curl -sS "http://127.0.0.1:${PORT}/healthz"
        echo ""
        docker image prune -f >/dev/null 2>&1 || true
        exit 0
    fi
    sleep 1
done

echo "❌ /healthz yanıt vermedi! Loglar:"
docker compose logs --tail=40
exit 1
