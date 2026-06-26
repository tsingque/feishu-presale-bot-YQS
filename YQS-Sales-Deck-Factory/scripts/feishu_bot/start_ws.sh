#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
LOG_DIR="$ROOT_DIR/.logs/feishu_bot"
WS_LOG="$LOG_DIR/ws_client.log"
WS_PID_FILE="$LOG_DIR/ws_client.pid"

mkdir -p "$LOG_DIR"

cleanup() {
  echo
  echo "Stopping Feishu WebSocket client..."
  if [[ -f "$WS_PID_FILE" ]]; then
    kill "$(cat "$WS_PID_FILE")" 2>/dev/null || true
    rm -f "$WS_PID_FILE"
  fi
}

cd "$ROOT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Missing command: python3"
  exit 1
fi

if [[ ! -f "scripts/feishu_bot/.env" && ! -f ".env" ]]; then
  echo "Missing .env. Create one first:"
  echo "  cp scripts/feishu_bot/.env.example scripts/feishu_bot/.env"
  echo "  open scripts/feishu_bot/.env"
  exit 1
fi

trap cleanup INT TERM EXIT

echo "Starting Feishu WebSocket long connection..."
echo "Logs: $WS_LOG"
echo "No cloudflared or public URL needed."
echo "Press Ctrl+C to stop."

: > "$WS_LOG"

cd scripts/feishu_bot
python3 ws_client.py >>"$WS_LOG" 2>&1 &
echo "$!" > "$WS_PID_FILE"

# Follow the log
tail -f "$WS_LOG"
