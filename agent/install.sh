#!/usr/bin/env bash
# ==============================================================================
# Cihaz Köprüsü (device-gateway) — Termux Telefon Ajanı Kurulum Şablonu
# Cihaz: __DEVICE_SERIAL__ (__DEVICE_MODEL__)
# ==============================================================================
set -e

AGENT_DIR="$HOME/dg_agent"
mkdir -p "$AGENT_DIR"
cd "$AGENT_DIR"

if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock || true
fi

echo "[1/4] Sistem paketleri kontrol ediliyor (python, android-tools, curl)..."
MISSING=""
command -v python >/dev/null 2>&1 || MISSING="$MISSING python"
command -v adb >/dev/null 2>&1 || MISSING="$MISSING android-tools"
command -v curl >/dev/null 2>&1 || MISSING="$MISSING curl"

if [ -n "$MISSING" ]; then
    echo "Eksik paketler kuruluyor:$MISSING"
    if ! pkg update -y; then
        echo ""
        echo "HATA: Termux paket deposu guncellenemedi (Some index files failed to download)."
        echo "Cozum:"
        echo "  1) Termux'ta 'termux-change-repo' yazip baska bir ayna (mirror) secin."
        echo "  2) Hala hata veriyorsa Google Play surumunu kaldirip F-Droid / GitHub APK kurun."
        echo "  3) Ardindan bu kurulum komutunu tekrar calistirin."
        exit 1
    fi
    pkg install -y $MISSING
else
    echo "Tum temel paketler zaten kurulu."
fi

echo "[2/4] Python websockets kutuphanesi kontrol ediliyor..."
if ! python -c "import websockets" >/dev/null 2>&1; then
    pip install --quiet websockets
fi

echo "[3/4] phone_agent.py indiriliyor..."
curl -fsSL "__HTTP_URL__/agent/v1/phone_agent.py" -o phone_agent.py
chmod +x phone_agent.py

printf '%s\n' '__DEVICE_TOKEN__' > "$AGENT_DIR/.token"
chmod 600 "$AGENT_DIR/.token"

cat << 'EOF' > "$AGENT_DIR/start.sh"
#!/usr/bin/env bash
cd "$HOME/dg_agent"
if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock || true
fi
adb start-server >/dev/null 2>&1 || true
adb connect 127.0.0.1:5555 >/dev/null 2>&1 || true

python phone_agent.py \
    --server "__WS_URL__" \
    --serial "__DEVICE_SERIAL__" \
    --token-file "$HOME/dg_agent/.token" \
    --model "__DEVICE_MODEL__" \
    "$@"
EOF
chmod +x "$AGENT_DIR/start.sh"

echo "[4/4] Kurulum tamamlandi! Ajan baslatiliyor..."
echo "Ileride tekrar baslatmak icin: cd ~/dg_agent && ./start.sh"
exec "$AGENT_DIR/start.sh"
