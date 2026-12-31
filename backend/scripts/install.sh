#!/usr/bin/env bash
# Install Agent Notch bridge + Claude hooks inside Ubuntu (proot-distro).
# Usage: bash backend/scripts/install.sh [--keep-old-notifier]
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE_DIR="${AGENT_NOTCH_STATE_DIR:-/root/.local/state/agent-notch}"
SHARE_DIR="/root/.local/share/agent-notch"
HOOK_DST="$SHARE_DIR/hook.sh"
SETTINGS="/root/.claude/settings.json"
KEEP_OLD=0
[ "${1:-}" = "--keep-old-notifier" ] && KEEP_OLD=1

mkdir -p "$STATE_DIR" "$SHARE_DIR"
chmod 700 "$STATE_DIR" "$SHARE_DIR"

# 1. install hook script
install -m 755 "$HERE/hooks/agent-notch-hook.sh" "$HOOK_DST"

# 2. tokens (idempotent, never printed)
python3 - "$STATE_DIR" <<'PY'
import secrets, sys
from pathlib import Path
d = Path(sys.argv[1])
for name in ("app_token", "hook_token"):
    p = d / name
    if not p.exists() or not p.read_text().strip():
        p.write_text(secrets.token_urlsafe(32) + "\n")
    p.chmod(0o600)
print("tokens ready in", d)
PY

# 3. merge Claude hooks into settings.json with a timestamped backup
python3 - "$SETTINGS" "$HOOK_DST" "$KEEP_OLD" <<'PY'
import json, shutil, sys, time
from pathlib import Path
settings = Path(sys.argv[1]); hook = sys.argv[2]; keep_old = sys.argv[3] == "1"
events = ["SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
          "PermissionRequest", "Notification", "Stop", "StopFailure", "Interrupt",
          "SubagentStart", "SubagentStop", "SessionEnd"]
data = {}
if settings.exists():
    try:
        data = json.loads(settings.read_text())
    except Exception:
        print("settings.json is not valid JSON; refusing to edit"); sys.exit(1)
    shutil.copy2(settings, settings.with_name(settings.name + ".bak-agent-notch-" + time.strftime("%Y%m%d-%H%M%S")))
hooks = data.setdefault("hooks", {})
for event in events:
    entries = hooks.setdefault(event, [])
    if not keep_old and event in ("Stop", "Notification"):
        entries[:] = [e for e in entries if "termux-notifier.sh" not in json.dumps(e)]
    if not any(hook in json.dumps(e) for e in entries):
        entries.append({"hooks": [{"type": "command", "command": hook}]})
settings.write_text(json.dumps(data, indent=2) + "\n")
print("merged hooks into", settings, "backup written beside it")
PY

cat <<EOF
Installed.
  hook:    $HOOK_DST
  state:   $STATE_DIR (app_token, hook_token, state.db)
  bridge:  $HERE
Run the bridge (inside Ubuntu):
  cd $HERE && python3 -m agent_notch
Or supervise it:
  $HERE/scripts/run-bridge.sh
App token file (for the Android app's settings screen): $STATE_DIR/app_token
EOF
