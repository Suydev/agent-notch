# Agent Notch — Implementation Plan

Status: **planned, not yet implemented**. This repo currently contains the imported Ubuntu OpenCode skills and inventory.

## 1. Product goal

An Android app that acts as a live bridge to coding agents running inside Ubuntu proot on Termux:

- A small **draggable notch/overlay** always visible on the phone.
- Collapsed notch shows the **agent count** and overall status color.
- Tap to expand a panel showing what each agent is doing, including live reasoning/thinking where available.
- Overall colors:
  - **Green** — all tracked agents are healthy.
  - **Steady yellow** — something needs attention, not blocking (for example a finished agent you have not viewed yet).
  - **Blinking yellow** — an agent is blocked waiting for your approval/input.
  - **Red** — an unresolved error occurred.
  - **Grey/offline** — bridge unreachable; never show false green.
- Notification when an agent finishes, plus waiting/error notifications.

**Expanded panel visual reference:** https://github.com/realfishsam/agent-notch

## 2. Verified environment

| Component | Fact |
|---|---|
| Device | Android 14, Termux, Termux:API installed |
| Ubuntu | proot-distro Ubuntu container at `/data/data/com.termux/files/usr/var/lib/proot-distro/containers/ubuntu/rootfs` |
| OpenCode in Ubuntu | v2.7.0, service at `127.0.0.1:49375`; password in `/root/.local/state/opencode/service.json` |
| OpenCode in Termux | Separate service on `49374` — **not** the agent source; bridge targets Ubuntu `49375` |
| Claude Code in Ubuntu | v2.1.358; live process is `/root/.local/bin/claude.real ... --resume <session>` |
| Claude session registry | `/root/.claude/sessions/<pid>.json` — contains stale dead PIDs, must verify liveness |
| Claude transcripts | `/root/.claude/projects/<encoded-cwd>/<session>.jsonl`, plus `<session>/subagents/**/agent-*.jsonl`; some are 50–218 MB |
| Existing Claude hooks | `Stop` and `Notification` → `/root/.claude/hooks/termux-notifier.sh` (Termux notification id `8891`) |
| Build host | Ubuntu has Java 17 JRE, `aapt2`, `adb`; JDK/Android SDK/Gradle need adding |

### Important data limitation

- **OpenCode** session messages contain real `reasoning` blocks (thinking text) and tool calls. SSE exposes `session.reasoning.delta`, tool events, permission/form events, and execution events.
- **Claude Code** transcripts in this setup contain `text`, `tool_use`, and `tool_result`, but **no `thinking` blocks**. For Claude, show the latest assistant text and current tool/action instead. If thinking appears later, the bridge can ingest it automatically.

## 3. Architecture

```text
Ubuntu proot
  Claude Code ──hooks + incremental transcript tail──┐
  OpenCode 49375 ──HTTP API + SSE /api/event──────────┼──> agent-bridge
                                                       │    Python 3 stdlib
                                                       │    127.0.0.1:49376
                                                       │    GET /state, GET /events (SSE)
                                                       │    POST /hooks/claude, POST /ack
                                                       └──> Termux:API fallback notifications
                                                                    │
Android app  <──────────── loopback SSE ────────────────────────────┘
  Foreground service
    ├─ draggable overlay notch (WindowManager TYPE_APPLICATION_OVERLAY)
    ├─ expandable agent panel (custom Canvas view)
    └─ local notifications: done / waiting / error
```

- **Bridge runs inside Ubuntu** because OpenCode auth, Claude PID namespace, transcripts, and MCP/tool paths live there.
- **Termux** runs the Ubuntu bridge (via `claude-chain.sh`), holds `termux-wake-lock`, and provides fallback notifications/vibration through Termux:API.
- **Android app** owns the overlay, panel, and rich notifications. Termux:API cannot draw overlays, so a native app is required.

## 4. Data sources and state mapping

### OpenCode adapter

- Authenticate with HTTP Basic (`opencode:<service password>`) read from Ubuntu `service.json`; never embed this password in the app.
- Enumerate sessions: `GET /api/session?order=desc&limit=...`, children via `parentID`.
- Running set: `GET /api/session/active` (`{data: {sessionID: {type: "running"}}}`) plus SSE.
- Hydrate latest content: `GET /api/session/{id}/message?order=desc&limit=...`; read `reasoning`, `text`, and `tool` blocks.
- Subscribe to `GET /api/event` SSE. Relevant event types:
  - lifecycle: `session.execution.started|succeeded|failed|interrupted`, `session.status`, `session.idle`
  - content: `session.reasoning.started|delta|ended`, `session.text.*`, `session.tool.called|success|failed|progress`
  - attention: `permission.asked|replied`, `form.created|replied|cancelled`, `session.retry.scheduled`
- Pending attention: `GET /api/permission/request`, `GET /api/form`, and per-session permission/form endpoints.
- Mapping:
  - working/thinking → active session + latest reasoning/tool
  - waiting → permission or form pending
  - done → execution succeeded / idle with `outcome: succeeded`
  - error → execution failed, step failed, tool failed (retry may be a warning)
  - interrupted → execution interrupted / idle `outcome: interrupted`

### Claude Code adapter

- **Hooks (primary for transitions):** add a lightweight non-blocking hook script (for example `/root/.claude/hooks/agent-notch-hook.sh`) that posts hook JSON to `POST /hooks/claude`. Merge into existing hook arrays in `/root/.claude/settings.json`; back up first; do not overwrite `termux-notifier.sh`.
  - `Notification` → waiting on user (permission prompt / idle notification)
  - `Stop` → done
  - `PreToolUse` / `PostToolUse` / `PostToolUseFailure` → current tool / error
  - `SubagentStart` / `SubagentStop` → child agent state (confirm exact hook set supported by installed version)
- **Transcripts (primary for content):** incremental tail using stored byte offsets; never re-read whole files. Parse JSONL message blocks:
  - `text` → latest assistant text
  - `tool_use` → current tool and input preview
  - `tool_result` with `is_error: true` → error
  - `stop_reason: end_turn` / `tool_use` → turn state
  - `[Request interrupted by user]` → interrupted
- **Liveness:** check `/proc/<pid>` and process start time inside Ubuntu; ignore stale `sessions/*.json` entries. Do not check PIDs from Termux, because proot exposes a different PID namespace.
- **Subagents:** read `<session>/subagents/agent-*.jsonl` and `subagents/workflows/wf_*/agent-*.jsonl`; use `agentId`, `isSidechain`, parent session, and hook start/stop events.
- **Done/attention:** Stop and Notification hooks; fall back to transcript `end_turn` and session idle state.

### Normalized agent record

```json
{
  "id": "claude:cd220f08:agent-a8cc00d",
  "source": "claude",
  "sessionId": "cd220f08-cd06-4975-a1af-0ca41c2f4688",
  "parentId": null,
  "name": "one-bolt-left-b2",
  "project": "one-bolt-left",
  "role": "main",
  "model": "deepseekv4.1-flash-1214",
  "state": "thinking",
  "needsAttention": false,
  "headline": "Thinking about camera solve",
  "thinking": "latest reasoning/text snippet, trimmed",
  "activity": { "kind": "tool", "tool": "Bash", "preview": "git diff --stat" },
  "userPrompt": "latest user prompt for the session row",
  "startedAt": 0,
  "updatedAt": 0,
  "completedAt": null
}
```

Bridge state snapshot:

```json
{
  "version": 1,
  "generatedAt": 0,
  "overall": "green | attention | waiting | error | offline",
  "counts": { "total": 3, "working": 2, "waiting": 1, "error": 0, "unviewedDone": 0 },
  "agents": []
}
```

## 5. Status rules

Priority: **offline → red → blinking yellow → steady yellow → green**

| Overall | Trigger |
|---|---|
| Red | Any agent has an unresolved error |
| Blinking yellow | Any agent is blocked waiting for approval/input |
| Steady yellow | Any agent needs attention but is not blocked: finished since last viewed, warning, or retry |
| Green | All tracked agents are healthy (working normally or cleanly idle) and nothing needs attention |
| Offline | Bridge unreachable |

Rules to confirm before implementation:

1. A finished agent stays **steady yellow until viewed/acknowledged** (opening the panel or tapping the row), then returns to green if nothing else needs attention. This mirrors Agent Notch's "finished since you last looked" behavior, using yellow instead of green.
2. An error clears automatically on the next successful step or when acknowledged.
3. Badge count = tracked agents (running + waiting + error + unviewed done); panel shows the breakdown, e.g. `2 running · 1 waiting`.
4. Mixed states show the highest-priority overall color; individual rows keep their own colors.

## 6. Android app UX

### Collapsed notch

- Small draggable pill near the screen edge; snaps to edges.
- Shows agent count + colored status ring.
- Steady yellow for attention; blinking/pulsing yellow for waiting; red for error.
- Tap toggles expanded panel; drag moves it (touch slop distinguishes tap vs drag).
- Click-through outside the notch so it does not block apps underneath.

### Expanded panel — modeled on `realfishsam/agent-notch`

Reference behavior to adapt:

- **One row per session**, titled by tool/source (`Claude Code` / `OpenCode`), led by **the user's latest prompt**, not agent chatter.
- Subagents fold under a `▸ N subagents` dropdown; expand to see each subagent's status, current action, and thinking snippet.
- **Model tag** on the right (actual model running the session).
- Running rows show a small activity animation; finished rows get a checkmark; error rows get a red mark; waiting rows get a blinking yellow indicator.
- Tap a row to expand/collapse details; tap outside or the notch to close.

Additions for this product:

- Live **thinking/activity line** under the active row, 1–2 lines, updated at most 4–8 times per second.
- Per-row status dot and elapsed time.
- Waiting rows show the pending question/permission summary when available.
- Error rows show the error headline; tap for details.
- Opening the panel acknowledges unviewed completed agents (clears steady yellow for those rows).
- Offline state shows `Bridge offline` with retry; no stale green.

### Notifications

- Local Android notification on agent done, waiting, and error.
- One notification per agent/session, stable ID so updates replace instead of spam.
- Tap notification → open panel focused on that agent.
- Existing `termux-notifier.sh` already sends Stop/Notification alerts with ID `8891`. Integrate with the bridge and keep a single notification path to avoid duplicates.

## 7. Bridge API and lifecycle

- Language: Python 3 standard library (Ubuntu already has Python 3); no extra packages.
- Bind `127.0.0.1:49376` only.
- Bearer token shared with app (stored in app settings; generated per install), so other local apps cannot read agent activity.
- Endpoints:
  - `GET /state` → latest snapshot
  - `GET /events` → SSE snapshots/deltas to app
  - `POST /hooks/claude` → receive Claude hook JSON
  - `POST /ack` → mark agent/session viewed or error acknowledged
  - `GET /health` → bridge status
- Start from `claude-chain.sh` after OpenCode is healthy; use `termux-wake-lock` to keep proot alive.
- Termux:API fallback: `termux-notification` (separate channel/IDs, e.g. done / needs-you / error), optional `termux-vibrate`. Use only when app is disconnected or as configured fallback.
- Throttle reasoning deltas; keep only bounded snippets; never log full thinking content.

## 8. Android implementation

- Kotlin, single module, custom `Canvas` view for notch and panel (no Compose dependency, low overhead).
- `minSdk 26`, compile/target SDK 34.
- Foreground service (`specialUse` type) keeps bridge connection and overlay alive; ongoing low-priority notification.
- Permissions:
  - `SYSTEM_ALERT_WINDOW` (overlay; special settings screen onboarding)
  - `POST_NOTIFICATIONS` (Android 13+ runtime)
  - `INTERNET` (localhost only; cleartext for `127.0.0.1`)
  - foreground service permissions
- Settings screen: bridge host/port/token, source toggles (Claude/OpenCode), notification toggles, test connection.
- Boot receiver optional; bridge itself is started via Ubuntu `claude-chain.sh`.
- OEM guidance for OPPO/ColorOS: allow autostart, disable battery optimization, lock app in recents.

## 9. Build and install

- Build inside Ubuntu (JDK/Android SDK to be installed there; JRE, `aapt2`, `adb` already present).
- Install APK via wireless ADB or Shizuku `rish`.
- Validate with:
  - mock bridge fixture covering green / steady yellow / blinking yellow / red / offline
  - live OpenCode test session (reasoning, tool, permission/form)
  - live Claude session (Stop/Notification hooks, tool error, subagent)
  - overlay drag/snap, panel expand, notification tap, ack, bridge restart, app process kill

## 10. Milestones and acceptance

1. **Bridge core**
   - OpenCode + Claude adapters, reducer, snapshot/SSE, mock mode, manifest of active agents.
   - Acceptance: state transitions match status rules; transcript reads are incremental; no stale PID shown as live.
2. **Android shell**
   - Foreground service, draggable/snapping notch, count + colors, expandable panel with session rows/subagent dropdown/model tag.
   - Acceptance: overlay works over other apps; panel matches reference structure; offline state visible.
3. **Live events + notifications**
   - Thinking/activity updates, waiting blink, done/error notifications, acknowledgment, Termux:API fallback.
   - Acceptance: done fires once; waiting blinks; error turns red; viewing clears done attention.
4. **Design + polish**
   - Apply remaining visual references, motion/blink timing, dark/light, settings.
5. **Packaging**
   - Build APK, install/test on device, document permissions and ColorOS setup.

## 11. Risks and constraints

- Claude thinking is not currently present in transcripts; only latest text/tool activity is available.
- Proot PID namespace mismatch: liveness checks must run inside Ubuntu.
- Stale Claude session registry files must not be trusted without PID/start-time validation.
- Huge Claude transcripts (50–218 MB) require byte-offset tailing and rotation handling.
- OpenCode SSE reasoning deltas are high volume; throttle UI updates and bound snippet size.
- Android 14 foreground-service/overlay restrictions and ColorOS battery killing.
- Existing Termux notifier can duplicate app notifications unless consolidated.
- Storage is tight (~7.8 GB free on shared storage); avoid copying large Claude plugin caches into this repo.

## 12. Imported assets in this repo

- `.opencode/skills/` — 327 skills imported from Ubuntu OpenCode setup (`~/.config/opencode/skills`, `~/.claude/skills`, `~/.agents/skills`).
- MCP servers remain in the existing Ubuntu OpenCode setup and are **not** configured in this repo.
- OpenCode has no external global plugins; the only project-specific plugin (`one-bolt-left`) is stored inactive under `imports/ubuntu-opencode/plugins/`.
- `imports/ubuntu-opencode/manifest.json` records the import inventory and source statuses.

## 13. Open decisions

1. Confirm steady yellow = finished-unviewed / soft attention, blinking yellow = blocked waiting, red = unresolved error.
2. Confirm badge count = all tracked agents vs only running/waiting agents.
3. App/package name (working title: Agent Notch; package TBD).
4. Whether tapping an agent row should only expand details or also offer “Open in Termux”.
5. Final notch styling/motion references beyond the expanded-panel reference.
