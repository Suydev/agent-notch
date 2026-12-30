# Agent Notch — design notes (v2)

Direction pass after `charles-design-principles`, `charles-unslop`, `charles-polish`, `charles-design-tips`, `charles-design-laws`, `charles-ux-animation`, `charles-liquid-glass`, `charles-color-analysis`, `charles-unreasonable-craft`.

## Direction

- **Product:** a live control surface for coding agents running in Ubuntu on a phone/tablet.
- **Character:** terminal-native, exact, alive.
- **World:** an oscilloscope / mission-control readout on the edge of the screen.
- **Moment:** the notch and panel are one continuous surface; it grows out of the top edge instead of opening a second floating card.
- **Signature:** a single signal spine. Agents are nodes on it; subagents are a tree under their parent; model names are plain mono, not pills.
- **Concept:** “One signal tab that opens into the whole mission.”

## What was wrong with v1

- Three equal rounded cards, each with a fill, border and pill badge: generic dashboard, heavy chrome.
- Notch and panel were two disconnected widgets with duplicate summaries.
- Too many labels repeating the same fact (`LIVE`, status dot, badge, model pill, footer help).
- Text was sized in device pixels, not density-aware (too small at 360 dpi).
- Static only: no motion or interaction shown.

## Before → After

| Before | After | Why |
| --- | --- | --- |
| Notch tab + separate floating panel | One surface morphs from notch to slab | One object, shared-element transition |
| Three bordered cards | One spine + tree rows, no cards | Proximity and connectedness replace containers |
| Coloured square badges + pills | Mono source codes (`CC`/`OC`), plain model text | One less shape per row; fewer containers |
| `LIVE` pill, status dots, footer hint | Removed | Delete what repeats the state or explains the obvious |
| Stock green/yellow/red | Phosphor mint `#3DDC97`, amber `#F5C451`, coral `#FF6B5E` | Status hues tuned to the terminal world; still read as green/yellow/red |
| 20px title in 2408px screenshot | Density-aware scale (`K=1.6`) | Real 360 dpi screen ≈ 2.25×; text now reads at real size |
| Only `Review` was an action among equal pills | `Review` is the one filled/outlined control | One primary action per view |
| Centered five-card state board | One screen-edge strip with five attached tabs | Shows the same surface in every state, no card grid |

## Motion spec (in the interactive artifact)

- **Expand:** 260 ms `cubic-bezier(.2,.8,.2,1)`; width, height, radius and header padding animate on the same surface; interruptible by tapping again.
- **Collapse:** 180 ms ease-in; rows leave in 120 ms with no delay before the slab closes.
- **Rows:** 180 ms enter, 50 ms stagger after an 80 ms lead; first three rows only.
- **Waiting pulse:** 1.2 s ease-in-out loop on the node ring and surface glow.
- **Waveform:** 1.1 s alternate loop, 80 ms stagger per bar; pause bars when waiting.
- **Acknowledge:** `Review` / `Mark seen` / `Details` clears the row to green on the same frame; no spinner because it is local and optimistic.
- **Press:** 120 ms scale to `.97` on controls; hover only under `(hover: hover) and (pointer: fine)`.
- **Reduced motion:** all movement and loops stop; fades remain.

## v3 — drag, edges, size, glass

- **Drag anywhere:** the collapsed notch follows the pointer 1:1. Within 78 stage px of an edge, a white edge hint appears and release snaps it there in 300 ms.
- **Edge-aware shape:** top and bottom stay horizontal; left and right become vertical tabs, with the status line reading bottom-to-top. The expanded slab anchors to the edge it lives on (or expands in place when floating).
- **Size setting:** Compact `.86` · Regular `1.0` · Large `1.16`, scaled around the anchored edge so the notch grows inward.
- **Glass materials from GitHub:** `vendor/charles-liquid-glass/` (MIT, `LemonFace0309/charles-skills`):
  - `liquid-glass.js` runs a real WebGL 2 **clear crystal** tile over the state board — drag it; press/lift/tilt/squash are the kit's measured values.
  - `frost.css` powers the live **frost veil** card.
  - The notch and slab adopt the kit's measured frost formula: 4.1% blur, white rim, two inner lips, two soft shadows (darkened with brightness for readable live text).

## v4 — brand logos, 10-session load, pinch, open/close motion

- **Brand logos:** Claude (terracotta spark) and OpenCode (white mark) lead every session row; icons from Simple Icons, colour-tinted to the terminal palette.
- **Pinch to resize:** two pointers on the collapsed notch scale live between 72% and 136%; trackpad `ctrl + wheel` does the same. The percentage readout turns amber when the size is custom; presets snap back to Compact / Regular / Large. Scale is anchored on the active edge.
- **Open / close motion:** 340 ms expo-out morph on open, 200 ms ease-in fold on close, glass sheen sweep, panel scale-in, rows arriving on a 60 ms stagger (first six only), and a `Replay open / close` control. Reduced motion keeps fades only.
- **10 sessions at once:**
  - The waiting/error row is pinned first, then rich working rows, then compact rows (88u) for the rest.
  - The list scrolls inside the 544u panel body; scroll masks fade only the edges that have hidden content; scrollbar is hidden; `overscroll-behavior: contain` stops the page from scrolling.
  - Header count grows to `10`; the collapsed notch widens from 320u to 380u so `7 running · 1 waiting · 2 done` fits without truncation.
  - Rows carry `--i` stagger index, capped at 5, so extra rows arrive with the sixth.
- **Empty state:** `0` agents shows a calm empty panel ("No agents running" + where to start), notch count `0`, `no agents running`, green signal; clicking a non-green state chip loads the 3-session scenario.
- **Other edge cases designed:** long names/prompts truncate with ellipsis; model tags stay right-aligned; offline dims the list and never shows green; clicking outside collapses; scroll resets on collapse; pinch cancels an in-flight drag; tapping after pinch is suppressed for 280 ms to avoid accidental expand.

## Files

- `design/artifact/` — interactive HTML prototype published to Artifact Server.
- `design/artifact/vendor/charles-liquid-glass/` — vendored glass engine and frost CSS (MIT).
- `design/mockup_notch.py` — renderer for the three static stills.
- `design/mockups/` — collapsed, expanded and state-board PNGs over the real screenshot.
