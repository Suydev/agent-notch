# Device test (Shizuku / rish)

Run from Ubuntu proot. APK is also copied to `/sdcard/Download/agent-notch/app-debug.apk`.

```bash
RISH=/root/.local/bin/rish

# 1. Install
$RISH -c 'pm install -r /sdcard/Download/agent-notch/app-debug.apk'

# 2. Grant permissions (shell via Shizuku)
$RISH -c 'pm grant dev.suydev.agentnotch android.permission.POST_NOTIFICATIONS'
$RISH -c 'pm grant dev.suydev.agentnotch com.termux.permission.RUN_COMMAND'
$RISH -c 'cmd appops set dev.suydev.agentnotch SYSTEM_ALERT_WINDOW allow'
$RISH -c 'dumpsys deviceidle whitelist +dev.suydev.agentnotch' || true

# 3. Launch the onboarding Activity
$RISH -c 'am start -n dev.suydev.agentnotch/.MainActivity'

# 4. Bridge must be running detached inside Ubuntu (proot --kill-on-exit kills normal backgrounds)
proot-distro login -d ubuntu -- bash -lc \
  'cd /root/agent-notch-app/backend && exec python3 -m agent_notch >> /root/.local/state/agent-notch/bridge.log 2>&1'
curl -s http://127.0.0.1:49376/health

# 5. In the app: paste token from Ubuntu, port 49376, Save & Start
cat /root/.local/state/agent-notch/app_token
```

Notes:
- `proot-distro login` kills child processes on exit. A persistent bridge must be started with `-d/--detach` (or kept alive by `claude-chain.sh --hold`). The bridge was running detached during testing.
- Shizuku server stops when its process is killed by the OS/ColorOS; if `rish` says `Server is not running`, reopen Shizuku and start it again.
- Tapping a session row uses `RUN_COMMAND` with `SESSION_ACTION=2` and then opens `TermuxActivity`; `allow-external-apps=true` must be active in Termux.
