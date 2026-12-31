# Agent Notch

Open-source Android floating notch for **Claude Code** and **OpenCode** agents running inside Ubuntu proot on Termux.

- Draggable frosted-glass notch that snaps to any screen edge (top, bottom, left, right, or floating).
- Pinch with two fingers to resize (72%–136%), plus Compact / Regular / Large presets.
- Live thinking/activity, waiting, finished and error states: green · steady yellow · blinking yellow · red · offline.
- 10-session layout: attention rows pinned first, compact scrollable rows, count badge widens to fit.
- **v0.4.0:** inline expandable row details (current command/tool, last assistant message, thinking, user prompt, subagent tree, tokens, session cost, Open Termux button); swipe left = dismiss/ack with red reveal, swipe right = pin/unpin with green reveal (pinned rows first, persisted); Agents | Cost tabs with today/session/per-agent/per-model spend, daily budget (₹) and a progress bar; filters Needs you / Running / Done / All + search + mute agent; notification actions Mark seen / Open Termux / Mute.
- Empty state with an in-panel **Close notch** action.
- Tapping a session row opens **Termux** and resumes that exact Claude/OpenCode session (`RUN_COMMAND`, shell-name focusing).
- Background reliability: `specialUse` foreground service, boot receiver, wake lock, notification permission onboarding.
- Bridge: Python 3.12 + aiohttp inside Ubuntu; OpenCode REST+SSE and Claude Code hooks + incremental JSONL tailing.

**Design prototype:** [`design/artifact/index.html`](design/artifact/index.html) (also published as an Artifact Server review).

**Build:** GitHub Actions only — no local Gradle. Every push builds the debug APK (`agent-notch-debug-apk` artifact) and runs bridge tests. Tags `v*` attach the APK to a GitHub Release.

## Repository layout

```text
app/                 Kotlin Android app (Views/Canvas, no Compose dependency)
backend/             Python bridge + Claude hooks + install/supervisor scripts + tests
contract/            State schema / API contract
design/              Interactive HTML prototype, mockups, vendored liquid-glass kit (MIT)
docs/PLAN.md         Deep architecture + research decisions
.github/workflows/   CI: bridge tests, Android APK build, tagged release
```

## Install the bridge (inside Ubuntu proot)

```bash
cd /root/agent-notch-app/backend
python3 -m pip install -r requirements.txt     # aiohttp (already present on this device)
bash scripts/install.sh                        # installs hooks, merges settings with backup
./scripts/run-bridge.sh                        # supervisor loop; log in state dir
cat /root/.local/state/agent-notch/app_token   # paste into the app
```

## Termux setup for session launch

```bash
echo 'allow-external-apps=true' >> ~/.termux/termux.properties
termux-reload-settings
```

Grant the app **Run commands in Termux environment** (`com.termux.permission.RUN_COMMAND`). Termux 0.119+ supports `RUN_COMMAND_SHELL_NAME` + `no-shell-with-name`, so tapping the same row again focuses the existing Termux session instead of starting a second resume. If the session was started manually outside the overlay, opening Termux is the safe fallback.

## Install the app

**Latest APK:** https://github.com/Suydev/agent-notch/releases/latest (`app-debug.apk`)

1. Download `app-debug.apk` from the latest GitHub Actions run or Release.
2. Allow **Display over other apps**, **Notifications**, **Run commands in Termux environment**, and set battery usage to **Unrestricted**.
3. On ColorOS/OPPO also enable **Auto launch**, **Allow foreground activity**, **Allow background activity**, and lock the app in Recents.
4. Paste `app_token`, keep port `49376`, tap **Save & Start**.

## Status rules

`offline > red > blinking yellow > steady yellow > green`

- Green: healthy working/idle.
- Steady yellow: soft attention (finished since last viewed, warning).
- Blinking yellow: blocked waiting on approval/input.
- Red: unresolved error.
- Offline: bridge unreachable; cached state is shown stale, never as green.

## Security

- Bridge binds `0.0.0.0:49376` (LAN access requires the app token); loopback is the default client path.
- App token + hook token are generated locally (0600), never committed.
- No reasoning text is stored in SQLite; only bounded in-memory snippets.
- Hooks are fail-open and always exit 0.

## License

MIT. Glass research and vendored design kit credits are in `docs/PLAN.md` and `design/artifact/vendor/charles-liquid-glass/README.md`.
