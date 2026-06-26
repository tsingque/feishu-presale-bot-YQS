#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TUNNEL_NAME="${TUNNEL_NAME:-yqs-feishu-bot}"
PORT="${PORT:-5053}"
HOST="${HOST:-127.0.0.1}"
LOG_DIR="$ROOT_DIR/.logs/feishu_bot"
BOT_LOG="$LOG_DIR/bot.log"
TUNNEL_LOG="$LOG_DIR/cloudflared.log"
BOT_PID_FILE="$LOG_DIR/bot.pid"
TUNNEL_PID_FILE="$LOG_DIR/cloudflared.pid"
PUBLIC_URL_FILE="$ROOT_DIR/.feishu-bot-public-url"
STATUS_INTERVAL="${STATUS_INTERVAL:-3}"

mkdir -p "$LOG_DIR"

cleanup() {
  echo
  echo "Stopping Feishu bot and Cloudflare named tunnel..."
  if [[ -f "$TUNNEL_PID_FILE" ]]; then
    kill "$(cat "$TUNNEL_PID_FILE")" 2>/dev/null || true
    rm -f "$TUNNEL_PID_FILE"
  fi
  if [[ -f "$BOT_PID_FILE" ]]; then
    kill "$(cat "$BOT_PID_FILE")" 2>/dev/null || true
    rm -f "$BOT_PID_FILE"
  fi
}

wait_for_health() {
  for _ in {1..30}; do
    if curl -fsS "http://$HOST:$PORT/healthz" >/dev/null 2>&1; then
      return 0
    fi
    sleep 0.5
  done
  echo "Bot did not become healthy. Last log lines:"
  tail -n 80 "$BOT_LOG" || true
  exit 1
}

status_line() {
  local name="$1"
  local ok="$2"
  local detail="$3"
  if [[ "$ok" == "yes" ]]; then
    printf "%-18s OK    %s\n" "$name" "$detail"
  else
    printf "%-18s FAIL  %s\n" "$name" "$detail"
  fi
}

dashboard() {
  local public_url="$1"
  while true; do
    local local_health public_health
    local local_ok="no"
    local public_ok="no"
    local_health="$(curl -fsS "http://$HOST:$PORT/healthz" 2>/dev/null || true)"
    public_health="$(curl -fsS "$public_url/healthz" 2>/dev/null || true)"
    [[ -n "$local_health" ]] && local_ok="yes"
    [[ -n "$public_health" ]] && public_ok="yes"

    clear
    echo "YQS Feishu Bot Stable Tunnel"
    echo "============================"
    echo "Time: $(date '+%Y-%m-%d %H:%M:%S')"
    echo
    status_line "Bot healthz" "$local_ok" "${local_health:-no response from http://$HOST:$PORT/healthz}"
    status_line "Public healthz" "$public_ok" "${public_health:-no response from $public_url/healthz}"
    echo
    echo "Feishu callback URL:"
    echo "  $public_url/feishu/events"
    echo
    echo "Logs:"
    echo "  Bot:    $BOT_LOG"
    echo "  Tunnel: $TUNNEL_LOG"
    echo
    echo "Recent bot log:"
    tail -n 12 "$BOT_LOG" 2>/dev/null || true
    echo
    echo "Recent Cloudflare log:"
    tail -n 12 "$TUNNEL_LOG" 2>/dev/null || true
    echo
    echo "Press Ctrl+C to stop both processes. Refreshes every ${STATUS_INTERVAL}s."
    sleep "$STATUS_INTERVAL"
  done
}

cd "$ROOT_DIR"

if [[ ! -f "$HOME/.cloudflared/config.yml" ]]; then
  echo "Missing ~/.cloudflared/config.yml"
  echo "Run:"
  echo "  ./scripts/feishu_bot/setup_named_cloudflare_tunnel.sh <your-fixed-hostname>"
  exit 1
fi

if [[ ! -f "$PUBLIC_URL_FILE" ]]; then
  echo "Missing $PUBLIC_URL_FILE"
  echo "Run setup_named_cloudflare_tunnel.sh first."
  exit 1
fi

PUBLIC_URL="$(cat "$PUBLIC_URL_FILE")"

if lsof -tiTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use. Stop the existing process first."
  exit 1
fi

trap cleanup INT TERM EXIT

: > "$BOT_LOG"
: > "$TUNNEL_LOG"

echo "Starting Feishu bot on http://$HOST:$PORT ..."
python3 scripts/feishu_bot/server.py --host "$HOST" --port "$PORT" >>"$BOT_LOG" 2>&1 &
echo "$!" > "$BOT_PID_FILE"
wait_for_health

echo "Starting Cloudflare named tunnel: $TUNNEL_NAME ..."
cloudflared tunnel run "$TUNNEL_NAME" >>"$TUNNEL_LOG" 2>&1 &
echo "$!" > "$TUNNEL_PID_FILE"

dashboard "$PUBLIC_URL"
