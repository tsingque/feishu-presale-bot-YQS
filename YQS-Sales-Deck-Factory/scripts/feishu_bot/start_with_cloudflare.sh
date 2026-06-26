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
STATUS_INTERVAL="${STATUS_INTERVAL:-3}"

mkdir -p "$LOG_DIR"

cleanup() {
  echo
  echo "Stopping Feishu bot and Cloudflare Tunnel..."
  if [[ -f "$TUNNEL_PID_FILE" ]]; then
    kill "$(cat "$TUNNEL_PID_FILE")" 2>/dev/null || true
    rm -f "$TUNNEL_PID_FILE"
  fi
  if [[ -f "$BOT_PID_FILE" ]]; then
    kill "$(cat "$BOT_PID_FILE")" 2>/dev/null || true
    rm -f "$BOT_PID_FILE"
  fi
}

require_command() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "Missing command: $1"
    exit 1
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

wait_for_tunnel_url() {
  for _ in {1..60}; do
    local url
    url="$(grep -Eo 'https://[-a-z0-9]+\.trycloudflare\.com' "$TUNNEL_LOG" | tail -n 1 || true)"
    if [[ -n "$url" ]]; then
      echo "$url"
      return 0
    fi
    sleep 0.5
  done
  echo "Cloudflare Tunnel did not print a public URL. Last log lines:"
  tail -n 100 "$TUNNEL_LOG" || true
  exit 1
}

is_running() {
  local pid="$1"
  [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null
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

health_summary() {
  curl -fsS "http://$HOST:$PORT/healthz" 2>/dev/null || true
}

dashboard() {
  local bot_pid="$1"
  local tunnel_pid="$2"
  local public_url="$3"

  while true; do
    local bot_running="no"
    local tunnel_running="no"
    local bot_port="no"
    local health_json
    local health_ok="no"
    local public_health_json
    local public_health_ok="no"

    if is_running "$bot_pid"; then
      bot_running="yes"
    fi
    if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
      bot_port="yes"
    fi
    if is_running "$tunnel_pid"; then
      tunnel_running="yes"
    fi
    health_json="$(health_summary)"
    if [[ -n "$health_json" ]]; then
      health_ok="yes"
    fi
    public_health_json="$(curl -fsS "$public_url/healthz" 2>/dev/null || true)"
    if [[ -n "$public_health_json" ]]; then
      public_health_ok="yes"
    fi

    clear
    echo "YQS Feishu Bot Status"
    echo "====================="
    echo "Time: $(date '+%Y-%m-%d %H:%M:%S')"
    echo
    status_line "Bot process" "$bot_running" "pid=$bot_pid"
    status_line "Bot port" "$bot_port" "$HOST:$PORT"
    status_line "Bot healthz" "$health_ok" "${health_json:-no response from http://$HOST:$PORT/healthz}"
    status_line "Cloudflare tunnel" "$tunnel_running" "pid=$tunnel_pid"
    status_line "Public healthz" "$public_health_ok" "${public_health_json:-no response from $public_url/healthz}"
    echo
    echo "Feishu callback URL:"
    echo "  $public_url/feishu/events"
    echo
    echo "Health check:"
    echo "  $public_url/healthz"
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

    if [[ "$bot_running" != "yes" || "$tunnel_running" != "yes" ]]; then
      echo
      echo "One process stopped. Leaving script running so you can read the logs; press Ctrl+C to exit."
    fi
    sleep "$STATUS_INTERVAL"
  done
}

cd "$ROOT_DIR"
require_command python3
require_command curl
require_command cloudflared

if [[ ! -f "scripts/feishu_bot/.env" && ! -f ".env" ]]; then
  echo "Missing .env. Create one first:"
  echo "  cp scripts/feishu_bot/.env.example scripts/feishu_bot/.env"
  echo "  open scripts/feishu_bot/.env"
  exit 1
fi

if lsof -tiTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Port $PORT is already in use. Stop the existing process first, or run with another port:"
  echo "  PORT=5054 $0"
  exit 1
fi

trap cleanup INT TERM EXIT

: > "$BOT_LOG"
: > "$TUNNEL_LOG"

echo "Starting Feishu bot on http://$HOST:$PORT ..."
python3 scripts/feishu_bot/server.py --host "$HOST" --port "$PORT" >>"$BOT_LOG" 2>&1 &
echo "$!" > "$BOT_PID_FILE"
wait_for_health
echo "Bot is healthy."

echo "Starting Cloudflare quick Tunnel ..."
cloudflared tunnel --protocol http2 --url "http://$HOST:$PORT" >>"$TUNNEL_LOG" 2>&1 &
echo "$!" > "$TUNNEL_PID_FILE"

PUBLIC_URL="$(wait_for_tunnel_url)"

echo
echo "Ready."
echo "Health check:"
echo "  $PUBLIC_URL/healthz"
echo
echo "Feishu callback URL:"
echo "  $PUBLIC_URL/feishu/events"
echo
echo "Logs:"
echo "  Bot:       $BOT_LOG"
echo "  Tunnel:    $TUNNEL_LOG"
echo
echo "Keep this terminal open. Press Ctrl+C to stop both processes."

dashboard "$(cat "$BOT_PID_FILE")" "$(cat "$TUNNEL_PID_FILE")" "$PUBLIC_URL"
