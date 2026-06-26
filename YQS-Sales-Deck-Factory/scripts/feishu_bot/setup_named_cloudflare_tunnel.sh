#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TUNNEL_NAME="${TUNNEL_NAME:-yqs-feishu-bot}"
HOSTNAME="${1:-${FEISHU_BOT_HOSTNAME:-}}"
PORT="${PORT:-5053}"
CLOUDFLARED_DIR="$HOME/.cloudflared"
CONFIG_FILE="$CLOUDFLARED_DIR/config.yml"

if [[ -z "$HOSTNAME" ]]; then
  echo "Usage:"
  echo "  $0 <your-fixed-hostname>"
  echo
  echo "Example:"
  echo "  $0 feishu-bot.example.com"
  exit 1
fi

if ! command -v cloudflared >/dev/null 2>&1; then
  echo "Missing command: cloudflared"
  exit 1
fi

mkdir -p "$CLOUDFLARED_DIR"

if [[ ! -f "$CLOUDFLARED_DIR/cert.pem" ]]; then
  echo "Opening Cloudflare login. Select the domain that owns: $HOSTNAME"
  cloudflared tunnel login
fi

if ! cloudflared tunnel list 2>/dev/null | grep -q "[[:space:]]$TUNNEL_NAME[[:space:]]"; then
  cloudflared tunnel create "$TUNNEL_NAME"
fi

TUNNEL_ID="$(cloudflared tunnel list | awk -v name="$TUNNEL_NAME" '$2 == name { print $1; exit }')"
if [[ -z "$TUNNEL_ID" ]]; then
  echo "Could not resolve tunnel UUID for $TUNNEL_NAME"
  exit 1
fi

cat > "$CONFIG_FILE" <<EOF
tunnel: $TUNNEL_ID
credentials-file: $CLOUDFLARED_DIR/$TUNNEL_ID.json
protocol: http2

ingress:
  - hostname: $HOSTNAME
    service: http://127.0.0.1:$PORT
  - service: http_status:404
EOF

cloudflared tunnel route dns "$TUNNEL_NAME" "$HOSTNAME"
cloudflared tunnel ingress validate

cat > "$ROOT_DIR/.feishu-bot-public-url" <<EOF
https://$HOSTNAME
EOF

echo
echo "Named tunnel is ready."
echo "Feishu callback URL:"
echo "  https://$HOSTNAME/feishu/events"
echo
echo "Next start it with:"
echo "  ./scripts/feishu_bot/start_named_cloudflare.sh"
