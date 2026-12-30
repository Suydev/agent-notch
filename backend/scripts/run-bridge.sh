#!/usr/bin/env bash
# Tiny supervisor for the Agent Notch bridge inside Ubuntu proot (no systemd).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="${AGENT_NOTCH_STATE_DIR:-/root/.local/state/agent-notch}"
LOG="$STATE_DIR/bridge.log"
PIDFILE="$STATE_DIR/bridge.pid"
mkdir -p "$STATE_DIR"
cd "$HERE"
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE" 2>/dev/null)" 2>/dev/null; then
  echo "bridge already running (pid $(cat "$PIDFILE"))"; exit 0
fi
(
  while true; do
    echo $$ > "$PIDFILE"
    python3 -m agent_notch >>"$LOG" 2>&1
    sleep 1
  done
) >/dev/null 2>&1 &
echo "bridge supervisor started; log: $LOG"
