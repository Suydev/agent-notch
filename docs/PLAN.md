# Agent Notch — deep plan & stack decisions

Research done before implementation (four parallel research tracks + local device inspection). This is the source of truth for the v0.1 MVP and the path beyond it.

## 1. Product

Android floating notch + panel for Claude Code and OpenCode agents running inside Ubuntu proot on Termux.

- Collapsed frosted-glass notch: count, state, summary, waveform/pause/!/dash signal.
- Expanded panel: attention rows pinned first, compact scrollable rows, per-row Claude/OpenCode logo, model, prompt, current thinking/tool/waiting/error, elapsed time.
- Green / steady yellow / blinking yellow / red / offline, priority `offline > red > blinking yellow > steady yellow > green`.
- Tap a row → resume that exact session in Termux. Empty panel → **Close notch** stops the overlay and its foreground service.
- Draggable anywhere; snap within 72dp to top / bottom / left / right; vertical tabs on sides, upside-down on bottom; pinch to resize 72%–136%.
- Runs in background as an Android 14 `specialUse` foreground service with boot receiver, wake lock and notification onboarding.

## 2. Language & runtime decisions

| Layer | Choice | Why |
|---|---|---|
| Android app | **Kotlin**, custom `View`/`Canvas` (no Compose dependency in v0.1) | Small APK, full control of overlay window, drag/pinch/edge snapping, no Compose-in-Service lifecycle plumbing. GitHub Actions builds it. |
| Bridge | **Python 3.12 + asyncio + aiohttp 3.14.5** (already installed in Ubuntu) + stdlib `sqlite3` | I/O-bound workload (10–30 sessions); mature SSE client/server; ~40–70MB RSS vs 120–250MB for JVM; no JDK/Gradle on device; fastest iteration. Kotlin/JVM (Ktor) rejected because JDK/Kotlin/Gradle are absent locally and only DTOs would be shared. Bun 1.5 is the runner-up; Go only if a static binary becomes necessary. |
| Contract | JSON Schema / OpenAPI + hand-written `kotlinx.serialization` models | Share the contract, not a runtime. |
| Build | **GitHub Actions only**, no local Gradle | `ubuntu-latest` + JDK 17 + preinstalled Android SDK + Gradle 8.9; APK uploaded as artifact; tags create Releases. |

## 3. Glass research (GitHub, 2026-12-30)

| Library | License | Stars | What it does | Overlay backdrop? |
|---|---|---:|---|---|
| [chrisbanes/haze](https://github.com/chrisbanes/haze) 2.3.0 | Apache-2.0 | 2.8k | Compose blur/glass for content in your own composition | No (needs a hazeSource; requires compileSdk 37.1) |
| [Kyant0/AndroidLiquidGlass](https://github.com/Kyant0/AndroidLiquidGlass) (Backdrop) 2.0.2 | Apache-2.0 | 5.4k | Best in-panel lens/vibrancy/AGSL optics on Compose | No (own composition only) |
| [skydoves/Cloudy](https://github.com/skydoves/Cloudy) | Apache-2.0 | 1.3k | Compose blur + liquid glass | No |
| [QWEA0/Liquid-Glass-Android](https://github.com/QWEA0/Liquid-Glass-Android) 2.0.11 | MIT | 452 | Views liquid glass lens (AGSL + C++ fallback) | No |
| [Dimezis/BlurView](https://github.com/Dimezis/BlurView) 4.0.0 | Apache-2.0 | 4.1k | Views blur of same-hierarchy content | No |
| [timkrest/Underlay](https://github.com/timkrest/Underlay) | Apache-2.0 | 13 | System blur / PixelCopy for own Activity dialogs | Own Activity only |

**Platform truth (API 34):**
- `RenderEffect` / Compose `Modifier.blur` blur only your own RenderNode, not other apps.
- `FLAG_BLUR_BEHIND` + `setBlurBehindRadius` blurs the **whole screen**, not the notch; avoid.
- **Real shaped backdrop blur** is possible with a panel-sized `Dialog` of type `TYPE_APPLICATION_OVERLAY` + `Window.setBackgroundBlurRadius()` (Compose 1.13 `DialogProperties(backgroundBlurRadius, windowShape, windowType)`), only when `isCrossWindowBlurEnabled` is true. It is optional at OS/OEM level.
- True **liquid-glass refraction of other apps** needs MediaProjection + overlay exclusion (hidden `SurfaceControl.setSkipCapture`) — expensive, permission-heavy, optional showcase mode only.
- Apple-like look without blur: high-opacity tinted "solid glass" with white rim, two inner lips, specular top highlight, soft layered shadow, noise/grain and spring motion.

**v0.1 implementation:** custom Canvas glass in `NotchView` using the measured frost formula (rim + inner lips + dark tinted translucency + soft shadow) so it works on every device and overlay window. No `FLAG_BLUR_BEHIND`.
**v0.2 upgrade path:** move the panel to a panel-sized Compose `Dialog` overlay (`windowType = TYPE_APPLICATION_OVERLAY`, `backgroundBlurRadius ≈ 30dp`, `windowShape`, scrim 0) when cross-window blur is enabled; keep the Canvas material as fallback. Evaluate Kyant Backdrop/Haze only for glass layers inside the panel. The design prototype (`design/artifact`) already vendors `LemonFace0309/charles-skills` liquid-glass + frost kit (MIT).

## 4. Android stack & background lifecycle

- `compileSdk 34`, `targetSdk 34`, `minSdk 26`, Kotlin 2.0.21, AGP 8.7.3, Gradle 8.9, JDK 17.
- Dependencies: `core-ktx`, `kotlinx-coroutines-android`, `kotlinx-serialization-json`, OkHttp + okhttp-sse.
- Service: `AgentOverlayService`, `foregroundServiceType="specialUse"` + `FOREGROUND_SERVICE_SPECIAL_USE` + `PROPERTY_SPECIAL_USE_FGS_SUBTYPE`. `startForeground()` first, before any work. `START_STICKY`; sticky restart checks persisted `overlay_enabled`. `stopWithTask=false`.
- Overlay: `TYPE_APPLICATION_OVERLAY`, `FLAG_NOT_FOCUSABLE | FLAG_NOT_TOUCH_MODAL | FLAG_LAYOUT_IN_SCREEN | FLAG_LAYOUT_NO_LIMITS | FLAG_SPLIT_TOUCH`, window context from `createDisplayContext(...).createWindowContext(...)`, content-sized window (no full-screen transparent window).
- Notifications: `POST_NOTIFICATIONS` runtime permission; channels `agent_notch_service` (low) and `agent_notch_alerts` (high). Alert notifications are posted by the app while SSE is connected; bridge falls back to `termux-notification` only when no SSE client is connected.
- Wake lock: `PARTIAL_WAKE_LOCK` while overlay enabled (10-minute timeout, reacquired on restart).
- Boot: `BootReceiver` on `BOOT_COMPLETED` / `MY_PACKAGE_REPLACED` starts FGS only if `overlay_enabled` and overlay permission still granted.
- **Close notch:** in-panel button when no agents are running (and notification action path): sets `overlay_enabled=false`, removes overlay, stops SSE, releases wake lock, `stopForeground(STOP_FOREGROUND_REMOVE)`, `stopSelf()`. No way to keep a long-running FGS without its notification on Android 14.
- ColorOS/OPPO: manual checklist — Auto launch, Allow foreground activity, Allow background activity, Don't optimize battery, lock in Recents. Vendor toggles are not readable via public APIs.
- Termux launch: direct `startActivity(TermuxActivity)` from overlay tap (SAW permits background activity start); notifications use `PendingIntent.getActivity`.

## 5. Termux session launch

Installed Termux: `0.119.0-beta.3` (supports `RUN_COMMAND_SHELL_NAME` + `no-shell-with-name`). `allow-external-apps` was commented out in `~/.termux/termux.properties`; must be enabled and Termux reloaded/restarted.

- Permission: `com.termux.permission.RUN_COMMAND` + `<queries><package android:name="com.termux"/></queries>`.
- Service: `com.termux/com.termux.app.RunCommandService`, action `com.termux.RUN_COMMAND`.
- Args: `RUN_COMMAND_PATH=/data/data/com.termux/files/usr/bin/proot-distro`, `RUN_COMMAND_ARGUMENTS=[login,--work-dir,<cwd>,ubuntu,--,<binary>,...args]`, `WORKDIR=/data/data/com.termux/files/home`, `BACKGROUND=false`, `SESSION_ACTION=2` (switch session, do not open activity), then the overlay app calls `startActivity(TermuxActivity)` itself. `SHELL_NAME=agent-notch-<source>-<sessionId>`, `SHELL_CREATE_MODE=no-shell-with-name`: if the overlay-created Termux tab is alive, Termux focuses it and skips the command; otherwise it starts the resume.
- Claude: `/root/.local/bin/claude --resume <uuid>` with `--work-dir <original cwd>`. Use the wrapper, not `claude.real`, so services are checked.
- OpenCode: `/root/.opencode/bin/opencode --session <ses_id>` with `--work-dir <directory>`. Must use the absolute Ubuntu binary; bare `opencode` in non-interactive Ubuntu shell resolves to Termux-native OpenCode (different DB/service 49374).
- Conflict rule: resuming a manually-started live Claude session creates a divergent copy. Overlay cannot select arbitrary existing Termux tabs; it focuses only tabs it launched via shell-name. Fallback opens Termux and shows a message.
- Fallbacks: missing Termux → message; missing permission → open app details; missing `allow-external-apps` → Termux policy error + open Termux UI. `termux-am`, Termux:API, broadcasts are not usable command APIs from a third-party app.

## 6. Bridge architecture (Python)

```text
OpenCode 49375 ──REST hydrate + SSE /api/event──┐
Claude hooks POST /hooks/claude ────────────────┼─> normalized events -> Reducer
Claude JSONL tails + /proc liveness ────────────┘         │
                                              SnapshotHub -> GET /state, GET /events (SSE)
                                                           └─> Notifier (termux-notification fallback)
```

- Single `asyncio` event loop; reducer is the only state writer; snapshot coalescing ≤5Hz; full snapshots over SSE (small at 10–30 agents).
- OpenCode: Basic auth from `/root/.local/state/opencode/service.json` (re-read on 401/restart); hydrate `/api/session`, `/api/session/active`, `/api/session/{id}/message`; pending permissions/forms are **location-scoped** so fan out over unique `location.directory`; SSE events mapped to turn/thinking/text/tool/permission/form/execution events; ignore `session.idle` (execution events drive terminal transitions); recent-session window 30min so old sessions are not resurrected as attention.
- Claude: hooks (`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PermissionRequest`, `Notification` with `notification_type`, `Stop`, `StopFailure`, `Interrupt`, `SubagentStart`, `SubagentStop`, `SessionEnd`) per the official hooks reference at code.claude.com/docs/en/hooks, merged into `settings.json` with backup; old `termux-notifier.sh` Stop/Notification entries removed to avoid duplicate alerts. Hook script is POSIX `sh` + `curl` with 0.2s connect / 0.6s total timeout and always exits 0. Transcripts tailed incrementally (512KB initial tail, 256KB chunks, partial line buffer, inode/truncation reset); only `thinking`/`text` content is hydrated from transcripts (no historical transition replay). Registry PIDs validated via `/proc/<pid>/stat` starttime + cmdline; stale entries ignored; two dead polls finalize active sessions as interrupted.
- SQLite (WAL): acks, tail offsets, 500-event history; no reasoning text persisted. Tokens: `app_token` and `hook_token` files (0600) under `/root/.local/state/agent-notch`.
- HTTP: `GET /state`, `GET /events` (Bearer app token), `POST /ack`, `POST /hooks/claude` (hook token), `GET /history`, `GET /health`; bind `127.0.0.1:49376`; 1MB body limit.
- Persistence in proot: no systemd. Run via `proot-distro login -d ubuntu -- ...` (detached session) or from `claude-chain.sh`; `run-bridge.sh` provides a supervisor loop for interactive use. A bridge started from a non-detached `proot-distro login` dies when that login exits (proot `--kill-on-exit`).

## 7. State & edge cases

- Agent: `id, source, sessionId, parentId, name, project, role, model, state, attention, attentionSeq, ackedAttentionSeq, headline, thinking, activity, userPrompt, cwd, launch, startedAt, updatedAt, completedAt`.
- Snapshot: `schemaVersion, bootId, revision, generatedAt, overall, counts, sources, agents`.
- Reducer rules: new turn clears terminal attention; completion increments `attentionSeq`; ack only clears if it matches current seq; blocked rows need a real reply, not ack; subagent completion never creates root unviewed-done attention; errors clear on ack or next successful turn; **content events (`thinking.updated`/`text.updated`/`tool.started`) never resurrect an idle/done/waiting/error agent into thinking** — late transcript writes after `Stop` cannot clear done attention; Claude registry-created agents start `idle` unless the registry says `busy`; OpenCode tracks recent sessions (24h) including idle ones so it is detected even when no turn is active; overall priority offline > error > waiting > attention > green; snapshot sorted error → blocked → soft → active → idle.
- UI edge cases: 0 agents → empty state + Close notch; 10 agents → attention pinned first, compact rows, scroll, wider count badge; long strings ellipsized; offline → grey, cached state stale, never green; tap after pinch suppressed; pinch cancels drag; scroll resets on collapse; stale cache rendered until first snapshot; duplicate alerts prevented by `(agentId, attentionSeq)`; >99 shown as 99+ (planned); >30 rows virtualized (planned); bridge reconnect uses capped exponential backoff with jitter and full snapshot on connect (no replay alerts).

## 8. Security & privacy

- Loopback only; separate app/hook tokens; constant-time compare; no tokens in logs or query strings; no reasoning text in SQLite; hook script never blocks Claude; install script backs up settings before merging; `allow-external-apps=true` is powerful — grant `RUN_COMMAND` only to Agent Notch.

## 9. Verification

- Bridge: 10 unit tests (reducer transitions, ack sequence, subagent rule, stale ack, tail partial/rotation/hydrate) + live integration against Ubuntu OpenCode 49375 and Claude registry: 3 real agents hydrated, SSE snapshot served; simulated Claude hooks verified working → attention → ack → green; fake test agent removed by bridge restart.
- Android: GitHub Actions `assembleDebug` green; APK artifact `agent-notch-debug-apk`; on-device install/overlay test requires Shizuku server running (not running at build time — `rish` returned "Server is not running"; pending when user reconnects Shizuku).
- Design artifact: Playwright interaction checks (drag to all four edges, floating, pinch, 10/3/0 sessions, Review ack, replay animation, liquid-glass canvas, no console errors) passed.

## 10. v0.4.0 — shipped

- **Backend enrichment:** `Agent` now carries `modelProvider`, `currentCommand`, `currentTool`, `lastMessage`, `lastPrompt`, `usage {inputTokens, outputTokens, cacheReadTokens, cacheWriteTokens, costInr, estimated}`, `pinned`, `muted`; snapshot adds `usage.today {byModel, byAgent, costInr, tokens}` and `budget {dailyInr, spentInr, remainingInr, percent}`.
- **Pricing (`usage.py`):** researched via Monid free endpoints on 2026-12-31 — Sarvam Token Factory (INR/1M, e.g. deepseekv4.1-flash-1214 ₹14 in / ₹0.25 cached / ₹55 out) and Anthropic docs (USD/1M, converted at ₹88/$). Unknown models are costed at a Sonnet-class fallback and flagged `estimated`.
- **Claude usage:** transcript `assistant.message.usage` deduped by message id (max snapshot per id), summed per agent; streamed records never double-count. Local Sarvam bridge reports `input_tokens` inclusive of `cache_read` while real Anthropic reports it exclusive; `uncached_input()` detects this by size.
- **OpenCode usage:** session-level `tokens` from `/api/session`; first observation is a baseline (`noDay`), later growth emits `usage.add` deltas. Per-turn messages carry no cost/tokens in the API, so session totals are the reliable source.
- **Reducer:** pin/mute persisted in SQLite (`pins`, `mutes`), daily budget in `meta`, daily usage in `daily_usage`; pinned rows sort before running; `POST /pin`, `POST /mute`, `POST /budget`.
- **Android:** `NotchView` rewritten for row expansion, swipe reveals, filter chips, search, Agents|Cost tabs, budget ± stepper, cost breakdown; service wires `onAck/onPin/onMute/onBudget`; alert notifications get Mark seen / Open Termux / Mute actions.
- **Tests:** `backend/tests/test_v04.py` (11 new tests: cost math, inclusive-cache handling, usage add/set, budget, pin sort, mute, enrichment, tool/text fields).

## 11. Roadmap

1. **v0.1 (this build):** Canvas glass overlay, bridge, Termux RUN_COMMAND launch, background service, close-notch empty state, CI APK.
2. **v0.2:** panel-sized Compose Dialog overlay with real `backgroundBlurRadius` where supported + Canvas fallback; Kyant Backdrop/Haze only for in-panel glass; squircle corners, grain, spring snap physics; 99+ badge, >30 row virtualization, row detail expansion.
3. **v0.3:** optional MediaProjection "Live Glass" showcase mode; Play Store policy notes; release signing via GitHub secrets.
