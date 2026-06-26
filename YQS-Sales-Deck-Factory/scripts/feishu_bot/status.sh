#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PORT="${PORT:-5053}"
HOST="${HOST:-127.0.0.1}"
LOG_DIR="$ROOT_DIR/.logs/feishu_bot"
BOT_LOG="$LOG_DIR/bot.log"
TUNNEL_LOG="$LOG_DIR/cloudflared.log"
BOT_PID_FILE="$LOG_DIR/bot.pid"
TUNNEL_PID_FILE="$LOG_DIR/cloudflared.pid"

is_running() {
  local pid="${1:-}"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
}

print_status() {
  local label="$1"
  local pid_file="$2"
  local pid=""
  [[ -f "$pid_file" ]] && pid="$(cat "$pid_file")"
  if is_running "$pid"; then
    printf "%-20s OK    pid=%s\n" "$label" "$pid"
  else
    printf "%-20s STOP  pid=%s\n" "$label" "${pid:-none}"
  fi
}

print_port_status() {
  if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
    printf "%-20s OK    port=%s\n" "Bot port" "$PORT"
  else
    printf "%-20s STOP  port=%s\n" "Bot port" "$PORT"
  fi
}

cd "$ROOT_DIR"

echo "YQS Feishu Bot Status"
echo "====================="
echo "Time: $(date '+%Y-%m-%d %H:%M:%S')"
echo
print_status "Bot process" "$BOT_PID_FILE"
print_status "Cloudflare tunnel" "$TUNNEL_PID_FILE"
print_port_status
echo

if curl -fsS "http://$HOST:$PORT/healthz" >/tmp/yqs-feishu-healthz.json 2>/dev/null; then
  echo "Local healthz:"
  cat /tmp/yqs-feishu-healthz.json
  echo
else
  echo "Local healthz: no response from http://$HOST:$PORT/healthz"
fi

PUBLIC_URL="$(grep -Eo 'https://[-a-z0-9]+\.trycloudflare\.com' "$TUNNEL_LOG" 2>/dev/null | tail -n 1 || true)"
if [[ -n "$PUBLIC_URL" ]]; then
  echo
  echo "Feishu callback URL:"
  echo "  $PUBLIC_URL/feishu/events"
  if curl -fsS "$PUBLIC_URL/healthz" >/tmp/yqs-feishu-public-healthz.json 2>/dev/null; then
    echo
    echo "Public healthz:"
    cat /tmp/yqs-feishu-public-healthz.json
    echo
  else
    echo
    echo "Public healthz: no response from $PUBLIC_URL/healthz"
  fi
fi

echo
echo "Recent bot log:"
tail -n 20 "$BOT_LOG" 2>/dev/null || echo "No bot log yet."
echo
echo "Recent Cloudflare log:"
tail -n 20 "$TUNNEL_LOG" 2>/dev/null || echo "No Cloudflare log yet."
