#!/bin/sh
# Agent Notch Claude Code hook. Fail-open: never blocks Claude, always exits 0.
# Reads the hook JSON on stdin and forwards it to the localhost bridge.
TOKEN_FILE="${AGENT_NOTCH_STATE_DIR:-/root/.local/state/agent-notch}/hook_token"
PORT="${AGENT_NOTCH_PORT:-49376}"
[ -r "$TOKEN_FILE" ] || exit 0
TOKEN=$(cat "$TOKEN_FILE" 2>/dev/null) || exit 0
[ -n "$TOKEN" ] || exit 0
INPUT=$(cat 2>/dev/null) || exit 0
[ -n "$INPUT" ] || exit 0
curl -sS --connect-timeout 0.2 --max-time 0.6 -o /dev/null \
  -X POST "http://127.0.0.1:${PORT}/hooks/claude" \
  -H "Content-Type: application/json" \
  -H "X-Agent-Notch-Hook: ${TOKEN}" \
  --data-binary "$INPUT" >/dev/null 2>&1 || true
exit 0
