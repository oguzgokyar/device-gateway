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
    termux-wake-lock
fi

pkg update -y -q || true
for p in python android-tools curl; do
    if ! command -v "$p" >/dev/null 2>&1; then
        pkg install -y "$p"
    fi
done

if ! python -c "import websockets" >/dev/null 2>&1; then
    pip install --quiet websockets
fi

curl -sSL "__HTTP_URL__/agent/v1/phone_agent.py" -o phone_agent.py
chmod +x phone_agent.py

printf '%s\n' '__DEVICE_TOKEN__' > "$AGENT_DIR/.token"
chmod 600 "$AGENT_DIR/.token"

cat << 'EOF' > "$AGENT_DIR/start.sh"
#!/usr/bin/env bash
cd "$HOME/dg_agent"
if command -v termux-wake-lock >/dev/null 2>&1; then
    termux-wake-lock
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

echo "Kurulum tamamlandı. Başlatmak için: cd ~/dg_agent && ./start.sh"
exec "$AGENT_DIR/start.sh"
