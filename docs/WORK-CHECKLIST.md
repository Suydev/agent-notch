# Agent Notch — Work Checklist (source of truth)

Update this file every build loop. A feature is DONE only when: code committed + pushed + GitHub Actions APK green + tested (bridge tests / ADB device when available).

## Live now (v0.4.0)
- [x] Dual OpenCode sources: Termux 49374 + Ubuntu 49375, live-only snapshot
- [x] Claude hooks + registry + transcript tail; idle can't flip to thinking
- [x] Bridge on 0.0.0.0, ports 49376–49379 with app rotation
- [x] Live/Stale/Connecting/Offline header + per-row elapsed timer
- [x] OpenCode Approve / Deny / Stop controls
- [x] Termux launch routing (Termux-native vs proot-distro)
- [x] Edge-anchored notch with straight sides, snap hint, haptics
- [x] Mouse wheel scroll, keyboard arrows/Enter/Esc, outside-tap close
- [x] Termux:Boot + .bashrc + JobScheduler auto-start
- [x] Monid MCP connected in Termux OpenCode

## v0.4.0 — TODO (must ship together)
- [x] List order: running agents at top, waiting/error next, finished/done at bottom (`a48215c`)
- [x] Latency: transcript tail 0.25s, registry poll 1.0s (`72560d5`)
- [x] Inline expandable row details inside panel: current command/tool, last assistant message, thinking, user prompt, subagent tree, tokens, session cost; "Open" button launches Termux for that session
- [x] Swipe left = dismiss/ack with red reveal; swipe right = pin/unpin with green reveal; pinned rows first + persisted
- [x] Cost dashboard: Sarvam/model pricing researched via Monid free endpoints; Agents | Cost tabs; today / session / per-agent / per-model; daily budget
- [x] Filters: Needs you / Running / Done / All; search; mute agent
- [x] Notification actions: Mark seen, Open Termux, Mute
- [x] Latency: transcript tail 0.25s, registry poll 1.0s, hooks immediate, SSE snapshot push <=5Hz (hub coalesce 40ms + 200ms min interval), heartbeat 12s
- [x] Backend enrich snapshot: currentCommand, currentTool, lastMessage, lastPrompt, subagents[], usage tokens, cost, model/provider
- [x] Unit tests for new reducer/usage logic (24 tests pass locally); GitHub Actions green (`52959447469`)
- [ ] ADB install + device test: swipe, expand, pin, cost, Termux open, outside close, background restart (no device attached in this session)
- [x] Update README + docs/PLAN.md + release notes v0.4.0

## v0.5 ideas (later)
- [ ] Native real backdrop blur via panel-sized Compose Dialog (`backgroundBlurRadius`) + Canvas fallback
- [ ] Themes/presets, auto-hide in fullscreen, battery saver mode
- [ ] Row detail sheet with tool timeline + files changed
- [ ] Quick prompt presets / new session in project
- [ ] In-app update check + signed release keystore
- [ ] Widget / Quick Settings tile

## Rules
- Do not overpromise: only report items checked above.
- Research through Monid free endpoints first (balance ~$0.0007, no paid calls).
- ADB address changes; reconnect only with user's current address.
- Commit + push milestones; tag releases v0.x.y; GitHub Actions only (no local Gradle).

## Monid rule (user order)
- ANY doubt — even the smallest coding/API/design/pricing question — goes to Monid first (discover -> inspect -> run, free endpoints first, maxCost 0 unless user approves). Record findings before deciding.
