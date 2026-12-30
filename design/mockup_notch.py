#!/usr/bin/env python3
"""Render Agent Notch mockups — v2, terminal-instrument direction.

Direction: a mission-control readout that lives on the edge of the screen.
The notch is a compact signal tab; expanded, that same surface grows into one
continuous slab. Agents sit on a single signal spine instead of inside cards.

Run inside Ubuntu:
    python3 /root/agent-notch/design/mockup_notch.py \
        --source /root/agent-notch/design/mockups/source-screenshot.png \
        --out /root/agent-notch/design/mockups
"""
from __future__ import annotations

import argparse
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

S = 2  # supersampling for overlay drawing
K = 1.6  # design-unit → device-pixel scale (screen density ≈ 2.25x; 1 unit ≈ 0.71 dp)

FONT_REG = "/system/fonts/Roboto-Regular.ttf"
FONT_BOLD = "/system/fonts/DroidSans-Bold.ttf"
FONT_MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

# Cool graphite neutrals, one family. Status hues are tuned to the terminal
# world: phosphor mint, amber, coral — not stock UI green/yellow/red.
TEXT = (238, 243, 248)
TEXT_2 = (152, 166, 181)
TEXT_3 = (100, 114, 130)
HAIR = (35, 44, 56)
SPINE = (37, 48, 62)
TREE = (62, 76, 93)

GREEN = (61, 220, 151)
GREEN_TXT = (126, 232, 188)
GREEN_DIM = (18, 39, 31)
YELLOW = (245, 196, 81)
YELLOW_TXT = (247, 215, 131)
YELLOW_DIM = (43, 36, 18)
YELLOW_BORDER = (122, 101, 30)
RED = (255, 107, 94)
RED_TXT = (255, 158, 148)
RED_DIM = (46, 22, 21)
GREY = (120, 134, 150)
GREY_TXT = (152, 166, 181)
GREY_DIM = (28, 36, 46)

CLAUDE = (232, 149, 117)
OPENCODE = (125, 183, 255)

NOTCH_BG = (5, 8, 11)
NOTCH_BORDER = (30, 39, 50)
PANEL_TINT = (8, 12, 17)
PANEL_BORDER = (36, 46, 59)


@lru_cache(maxsize=None)
def font(size: float, bold: bool = False, mono: bool = False):
    if mono:
        path = FONT_MONO_BOLD if bold else FONT_MONO
    else:
        path = FONT_BOLD if bold else FONT_REG
    return ImageFont.truetype(path, int(round(size * S)))


def state_colors(state: str):
    return {
        "green": (GREEN, GREEN_DIM, GREEN_TXT),
        "attention": (YELLOW, YELLOW_DIM, YELLOW_TXT),
        "waiting": (YELLOW, YELLOW_DIM, YELLOW_TXT),
        "error": (RED, RED_DIM, RED_TXT),
        "offline": (GREY, GREY_DIM, GREY_TXT),
    }[state]


class Overlay:
    """Draws in native-pixel coordinates onto a 2x RGBA layer."""

    def __init__(self, w: int, h: int, k: float = 1.0):
        self.w, self.h, self.k = w, h, k
        self.img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.img)

    def _p(self, v):
        return v * S * self.k

    def rr(self, box, r, fill=None, outline=None, width=1.0):
        x0, y0, x1, y1 = [self._p(v) for v in box]
        self.d.rounded_rectangle(
            [x0, y0, x1, y1], radius=self._p(r), fill=fill, outline=outline,
            width=max(1, int(round(self._p(width)))) if outline else 0,
        )

    def rect(self, box, fill):
        x0, y0, x1, y1 = [self._p(v) for v in box]
        self.d.rectangle([x0, y0, x1, y1], fill=fill)

    def ellipse(self, box, fill=None, outline=None, width=1.0):
        x0, y0, x1, y1 = [self._p(v) for v in box]
        self.d.ellipse(
            [x0, y0, x1, y1], fill=fill, outline=outline,
            width=max(1, int(round(self._p(width)))) if outline else 0,
        )

    def line(self, pts, fill, width=1.0):
        self.d.line([(self._p(x), self._p(y)) for x, y in pts], fill=fill, width=max(1, int(round(self._p(width)))))

    def text(self, x, y, s, size, fill=TEXT, bold=False, mono=False, anchor="lm"):
        self.d.text((self._p(x), self._p(y)), s, font=font(size * self.k, bold, mono), fill=fill, anchor=anchor)

    def tw(self, s, size, bold=False, mono=False):
        return self.d.textlength(s, font=font(size * self.k, bold, mono)) / (S * self.k)

    def caps(self, x, y, s, size, fill=TEXT_3, tracking=1.3):
        """Mono caps with tracking; returns end x."""
        cx = x
        for ch in s:
            self.text(cx, y, ch, size, fill, bold=True, mono=True)
            cx += self.tw(ch, size, bold=True, mono=True) + tracking
        return cx - tracking

    def fit(self, s, size, max_w, bold=False, mono=False):
        if self.tw(s, size, bold, mono) <= max_w:
            return s
        ell = "…"
        lo, hi = 0, len(s)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.tw(s[:mid] + ell, size, bold, mono) <= max_w:
                lo = mid
            else:
                hi = mid - 1
        return s[:lo].rstrip() + ell

    def rich(self, x, y, parts, max_w=None, gap=0.0):
        """parts: [(text, size, fill, bold, mono)]"""
        cx = x
        for i, (t, sz, f, b, m) in enumerate(parts):
            if i and gap:
                cx += gap
            if max_w is not None:
                remaining = max_w - (cx - x)
                if remaining <= 4:
                    break
                t = self.fit(t, sz, remaining, b, m)
            self.text(cx, y, t, sz, f, b, m)
            cx += self.tw(t, sz, b, m)
        return cx


def rounded_mask(w: int, h: int, r: int) -> Image.Image:
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * 2 - 1, h * 2 - 1], radius=r * 2, fill=255)
    return m.resize((w, h), Image.Resampling.LANCZOS)


def add_shadow(base: Image.Image, box, radius: float, blur: int, dy: int, strength: int):
    w, h = base.size
    layer = Image.new("L", (w, h), 0)
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    ImageDraw.Draw(layer).rounded_rectangle([x0, y0 + dy, x1, y1 + dy], radius=int(radius), fill=strength)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow.putalpha(layer)
    base.alpha_composite(shadow)


def add_glow(base: Image.Image, center, radius: float, color, blur: int, strength: int):
    w, h = base.size
    layer = Image.new("L", (w, h), 0)
    cx, cy = center
    ImageDraw.Draw(layer).ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=strength)
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    glow = Image.new("RGBA", (w, h), color + (0,))
    glow.putalpha(layer)
    base.alpha_composite(glow)


def glass_panel(base: Image.Image, box, radius: float):
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    w, h = x1 - x0, y1 - y0
    crop = base.crop((x0, y0, x1, y1)).convert("RGB")
    blurred = crop.filter(ImageFilter.GaussianBlur(26))
    tinted = Image.blend(blurred, Image.new("RGB", (w, h), PANEL_TINT), 0.89)
    base.paste(tinted, (x0, y0), rounded_mask(w, h, int(radius)))


def draw_bars(o: Overlay, x_center, y_center, color, size=1.0, paused=False):
    if paused:
        bw, bh, gap = 4.5 * size, 17 * size, 5.5 * size
        o.rr([x_center - gap / 2 - bw, y_center - bh / 2, x_center - gap / 2, y_center + bh / 2], 1.8 * size, fill=color)
        o.rr([x_center + gap / 2, y_center - bh / 2, x_center + gap / 2 + bw, y_center + bh / 2], 1.8 * size, fill=color)
        return
    heights = [8, 18, 12, 22]
    gap = 4.2 * size
    bw = 3.2 * size
    total = len(heights) * bw + (len(heights) - 1) * gap
    x = x_center - total / 2
    for hgt in heights:
        hh = hgt * size
        o.rr([x, y_center - hh / 2, x + bw, y_center + hh / 2], bw / 2, fill=color)
        x += bw + gap


def draw_signal_icon(o: Overlay, x_center, y_center, state, color, size=1.0):
    if state == "green":
        draw_bars(o, x_center, y_center, color, size)
    elif state == "waiting":
        draw_bars(o, x_center, y_center, color, size, paused=True)
    elif state in ("attention", "error"):
        o.text(x_center, y_center - 1, "!", 22 * size, color, bold=True, mono=True, anchor="mm")
    else:
        o.rr([x_center - 11 * size, y_center - 2 * size, x_center + 11 * size, y_center + 2 * size], 2 * size, fill=color)


def notch_shape(o: Overlay, cx: float, top: float, w: float, h: float, attached: bool):
    """Square top when attached to a screen edge; capsule otherwise."""
    x0, x1 = cx - w / 2, cx + w / 2
    r = h / 2
    if attached:
        o.rr([x0, top, x1, top + h], r, fill=NOTCH_BG)
        o.rect([x0, top, x1, top + r], NOTCH_BG)
        o.line([(x0, top), (x0, top + h - r)], NOTCH_BORDER, 1.4)
        o.line([(x1, top), (x1, top + h - r)], NOTCH_BORDER, 1.4)
        # bottom arc outline
        o.d.arc([(x0) * S, (top + r) * S, (x1) * S, (top + h) * S], 0, 180, fill=NOTCH_BORDER, width=int(1.4 * S))
    else:
        o.rr([x0, top, x1, top + h], r, fill=NOTCH_BG, outline=NOTCH_BORDER, width=1.4)


def draw_notch(o: Overlay, cx: float, top: float, w: float, h: float, count: str, sub: str,
               state: str, attached: bool = True):
    color, dark, text_color = state_colors(state)
    notch_shape(o, cx, top, w, h, attached)
    x0, x1 = cx - w / 2, cx + w / 2
    cy = top + h / 2

    count_size = h * 0.47
    cw = o.tw(count, count_size, bold=True)
    count_x = x0 + 28
    o.text(count_x, cy - 1, count, count_size, TEXT, bold=True)

    lx = count_x + cw + 14
    caps_size = max(11.0, h * 0.165)
    sub_size = max(12.5, h * 0.195)
    o.caps(lx, cy - h * 0.16, "AGENTS", caps_size, TEXT_3, tracking=1.25)
    o.text(lx, cy + h * 0.17, o.fit(sub, sub_size, x1 - 62 - lx), sub_size, text_color)

    draw_signal_icon(o, x1 - 42, cy, state, color, size=h / 74)


def draw_panel_slab(o: Overlay, box, radius=34):
    x0, y0, x1, y1 = box
    # one continuous surface attached to the top edge
    o.rr([x0, y0 - radius, x1, y1], radius, outline=PANEL_BORDER, width=1.2)
    o.rect([x0 + 1, y0 - radius, x1 - 1, y0 + 1], (0, 0, 0, 0))  # keep top border off-screen


def draw_header(o: Overlay, x0, x1, top, count, summary_parts):
    cy = top + 46
    count_size = 34
    cw = o.tw(count, count_size, bold=True)
    o.text(x0 + 36, cy - 1, count, count_size, TEXT, bold=True)
    lx = x0 + 36 + cw + 15
    o.caps(lx, cy - 11, "AGENTS", 12, TEXT_3, tracking=1.45)
    o.rich(lx, cy + 10, summary_parts, max_w=x1 - 90 - lx)
    # collapse chevron
    cxx = x1 - 48
    o.line([(cxx - 8, cy + 4), (cxx, cy - 5), (cxx + 8, cy + 4)], TEXT_2, 2.2)
    # top hairline under header? spacing replaces it. Keep a short signal tick instead.
    o.rr([x0 + 36, top + 96, x0 + 36 + 28, top + 98.5], 1.2, fill=(48, 60, 76))


def draw_pulse(o: Overlay, x, y, color):
    for i, hh in enumerate([6, 13, 8]):
        bx = x + i * 5
        o.rr([bx, y - hh / 2, bx + 3, y + hh / 2], 1.5, fill=color)


def draw_node(o: Overlay, x, y, state, waiting=False):
    color = state_colors(state)[0]
    if state == "waiting":
        o.ellipse([x - 9.5, y - 9.5, x + 9.5, y + 9.5], outline=color, width=1.6)
    o.ellipse([x - 5, y - 5, x + 5, y + 5], fill=color)


def session_line(o: Overlay, x0, x1, yc, source, source_color, title, subtitle, model, state):
    sx = x0 + 66
    o.text(sx, yc - 1, source, 13, source_color, bold=True, mono=True)
    tx = x0 + 98
    o.text(tx, yc, title, 20, TEXT, bold=True)
    tw = o.tw(title, 20, bold=True)
    mw = o.tw(model, 13, mono=True)
    o.text(x1 - 36, yc, model, 13, TEXT_3, mono=True, anchor="rm")
    avail = (x1 - 36 - mw - 22) - (tx + tw + 9)
    if avail > 20:
        o.text(tx + tw + 9, yc + 1, o.fit(subtitle, 16, avail), 16, TEXT_2)


def sub_line(o: Overlay, x0, x1, y, glyph, agent_id, state_word, state_color, snippet, elapsed):
    o.text(x0 + 98, y, glyph, 13, TREE, mono=True)
    ix = x0 + 124
    o.text(ix, y, agent_id, 13, (203, 213, 225), mono=True)
    stx = ix + o.tw(agent_id, 13, mono=True) + 11
    o.text(stx, y, state_word, 13, state_color, bold=True)
    tx = stx + o.tw(state_word, 13, bold=True) + 10
    ew = o.tw(elapsed, 12.5, mono=True)
    o.text(x1 - 36, y, elapsed, 12.5, TEXT_3, mono=True, anchor="rm")
    avail = (x1 - 36 - ew - 14) - tx
    if avail > 20:
        o.text(tx, y, o.fit(snippet, 15, avail), 15, TEXT_2)


def render_expanded(source: Image.Image) -> Image.Image:
    W, H = source.size
    base = source.convert("RGBA")
    cx = (W / K) / 2
    pw = 900
    px0, px1 = cx - pw / 2, cx + pw / 2
    py0, py1 = 0, 640
    dev = lambda b: [v * K for v in b]

    add_shadow(base, dev([px0, py0, px1, py1]), 34 * K, int(10 * K), int(5 * K), 150)
    add_shadow(base, dev([px0, py0, px1, py1]), 34 * K, int(40 * K), int(24 * K), 170)
    add_glow(base, (cx * K, 28 * K), 70 * K, YELLOW, int(44 * K), 70)
    glass_panel(base, dev([px0, py0, px1, py1]), 34 * K)

    o = Overlay(W, H, K)
    draw_panel_slab(o, (px0, py0, px1, py1), 34)
    draw_header(
        o, px0, px1, py0, "3",
        [("2 running", 14.5, TEXT_2, False, False), ("  ·  ", 14.5, TEXT_3, False, False),
         ("1 waiting", 14.5, YELLOW_TXT, False, False)],
    )

    rows_start = py0 + 118
    gap = 30
    spine_x = px0 + 40
    # row positions
    r1 = rows_start
    r2 = r1 + 176 + gap
    r3 = r2 + 126 + gap
    o.line([(spine_x, r1 + 13), (spine_x, r3 + 13)], SPINE, 1.3)

    # ── Row 1: Claude Code, thinking, 2 subagents ────────────────────────
    yc = r1 + 13
    draw_node(o, spine_x, yc, "green")
    session_line(o, px0, px1, yc, "CC", CLAUDE, "Claude Code", "one-bolt-left-b2", "deepseek-v4.1", "green")
    o.text(px0 + 98, r1 + 40, "Fix the camera solve and verify renders", 18, TEXT, bold=True)
    draw_pulse(o, px0 + 100, r1 + 77, GREEN)
    o.text(px0 + 118, r1 + 77, "Thinking", 15.5, GREEN_TXT, bold=True)
    tx = px0 + 118 + o.tw("Thinking", 15.5, bold=True) + 10
    o.text(tx, r1 + 77, o.fit("Checking the camera solve against the wall-top landmarks…", 15.5, px1 - 36 - tx), 15.5, TEXT_2)
    # subagents: plain tree, no container
    o.caps(px0 + 98, r1 + 108, "SUBAGENTS · 2", 11.5, TEXT_3, tracking=1.2)
    sub_line(o, px0, px1, r1 + 132, "├─", "agent-a8cc00d", "Bash", GREEN_TXT, "Running camera-solve checks", "1m 12s")
    sub_line(o, px0, px1, r1 + 158, "└─", "agent-af233d", "Thinking", GREEN_TXT, "Matching wall-top landmarks", "42s")

    # ── Row 2: OpenCode, running a tool, 1 subagent ──────────────────────
    yc = r2 + 13
    draw_node(o, spine_x, yc, "green")
    session_line(o, px0, px1, yc, "OC", OPENCODE, "OpenCode", "Agent Notch bridge", "glm-5.3", "green")
    o.text(px0 + 98, r2 + 40, "Build the Termux bridge for the notch app", 18, TEXT, bold=True)
    draw_pulse(o, px0 + 100, r2 + 77, GREEN)
    o.text(px0 + 118, r2 + 77, "Running tool", 15.5, GREEN_TXT, bold=True)
    tx = px0 + 118 + o.tw("Running tool", 15.5, bold=True) + 10
    o.text(tx, r2 + 77, "Bash", 13.5, (203, 213, 225), mono=True)
    bx = tx + o.tw("Bash", 13.5, mono=True) + 10
    o.text(bx, r2 + 77, o.fit("python3 tools/test_bridge.py", 15.5, px1 - 36 - bx), 15.5, TEXT_2)
    sub_line(o, px0, px1, r2 + 106, "└─", "agent-c41f9e2", "thinking", GREEN_TXT, "one subagent", "")

    # ── Row 3: OpenCode, waiting for approval ────────────────────────────
    yc = r3 + 13
    draw_node(o, spine_x, yc, "waiting")
    session_line(o, px0, px1, yc, "OC", OPENCODE, "OpenCode", "YouTube Short transcript", "kimi-k3", "waiting")
    o.text(px0 + 98, r3 + 40, "Attach the Blood browser MCP globally", 18, TEXT, bold=True)
    # waiting block: a rule, two lines, one primary control
    bx = px0 + 98
    by = r3 + 70
    o.rr([bx, by, bx + 2.5, by + 50], 1.2, fill=YELLOW)
    o.text(bx + 16, by + 12, "Waiting for your approval", 16, YELLOW_TXT, bold=True)
    o.text(bx + 16, by + 36, "Bash  ·  git push origin main", 13.5, TEXT_2, mono=True)
    rw, rh = 86, 36
    rx1 = px1 - 36
    o.rr([rx1 - rw, by + 25 - rh / 2, rx1, by + 25 + rh / 2], 18, fill=YELLOW_DIM, outline=YELLOW_BORDER, width=1.2)
    o.text(rx1 - rw / 2, by + 24, "Review", 14, YELLOW_TXT, bold=True, anchor="mm")

    base.alpha_composite(o.img.resize((W, H), Image.Resampling.LANCZOS))
    return base.convert("RGB")


def render_collapsed(source: Image.Image) -> Image.Image:
    W, H = source.size
    base = source.convert("RGBA")
    cx = (W / K) / 2
    w, h = 320, 74
    dev = lambda b: [v * K for v in b]
    add_shadow(base, dev([cx - w / 2, 0, cx + w / 2, h]), 37 * K, int(8 * K), int(4 * K), 140)
    add_shadow(base, dev([cx - w / 2, 0, cx + w / 2, h]), 37 * K, int(26 * K), int(16 * K), 160)
    add_glow(base, (cx * K, 18 * K), 62 * K, GREEN, int(40 * K), 55)
    o = Overlay(W, H, K)
    draw_notch(o, cx, 0, w, h, "3", "2 running · 1 idle", "green", attached=True)
    base.alpha_composite(o.img.resize((W, H), Image.Resampling.LANCZOS))
    return base.convert("RGB")


def wrap(o: Overlay, text: str, size: float, max_w: float, bold=False):
    words = text.split()
    lines, cur = [], ""
    for word in words:
        test = (cur + " " + word).strip()
        if o.tw(test, size, bold) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def render_states() -> Image.Image:
    W, H = 1800, 700
    grad = Image.new("RGBA", (1, H))
    for yy in range(H):
        t = yy / (H - 1)
        grad.putpixel((0, yy), (int(8 + 7 * t), int(11 + 9 * t), int(16 + 11 * t), 255))
    base = grad.resize((W, H))
    add_glow(base, (W / 2, -120), 720, (54, 82, 112), 170, 54)

    o = Overlay(W, H)
    o.text(74, 70, "Agent Notch", 46, TEXT, bold=True)
    o.text(74, 122, "One signal tab, five states.", 20, TEXT_2)
    spec = "STATIC SPEC"
    spec_w = sum(o.tw(ch, 11.5, bold=True, mono=True) + 1.5 for ch in spec) - 1.5
    o.caps(W - 74 - spec_w, 78, spec, 11.5, TEXT_3, tracking=1.5)

    # One screen-edge surface, not five cards.
    sx0, sx1, sy0, sy1 = 64, W - 64, 186, 548
    add_shadow(base, [sx0, sy0, sx1, sy1], 32, 10, 4, 130)
    add_shadow(base, [sx0, sy0, sx1, sy1], 32, 38, 20, 150)
    glass_panel(base, [sx0, sy0, sx1, sy1], 32)
    o.rr([sx0, sy0, sx1, sy1], 32, outline=(35, 45, 58), width=1.2)

    states = [
        ("green", "GREEN", "All healthy", "Working normally. Nothing needs you.", "3", "2 running · 1 idle"),
        ("attention", "STEADY YELLOW", "Needs you", "Not blocked — e.g. a finished agent you have not viewed.", "3", "1 done · unviewed"),
        ("waiting", "BLINKING YELLOW", "Waiting on you", "Blocked on your approval or input. The tab pulses.", "3", "1 waiting on you"),
        ("error", "RED", "Error", "An unresolved failure. Clears when fixed or acknowledged.", "3", "1 error · 1 running"),
        ("offline", "OFFLINE", "Bridge offline", "Grey while the Ubuntu bridge is unreachable. Never false green.", "–", "bridge offline"),
    ]
    inner_pad = 46
    col_w = 300
    gap = (sx1 - sx0 - 2 * inner_pad - 5 * col_w) / 4
    nw, nh = 268, 68
    for i, (state, label, title, desc, count, sub) in enumerate(states):
        color, dark, text_color = state_colors(state)
        cx = sx0 + inner_pad + col_w / 2 + i * (col_w + gap)
        ny = sy0
        if state == "waiting":
            add_glow(base, (cx, ny + 16), 56, YELLOW, 36, 62)
        draw_notch(o, cx, ny, nw, nh, count, sub, state, attached=True)
        # state label + title + description, left aligned in the column
        tx0 = cx - col_w / 2 + 8
        ly = ny + 118
        o.caps(tx0, ly, label, 11.5, color, tracking=1.35)
        o.text(tx0, ly + 34, title, 23, TEXT, bold=True)
        ty = ly + 68
        for line in wrap(o, desc, 15.5, col_w - 18):
            o.text(tx0, ty, line, 15.5, TEXT_2)
            ty += 23
        # tiny motion note
        note = {
            "green": "waveform 1.1s loop",
            "attention": "steady · no pulse",
            "waiting": "pulse 1.2s ease-in-out",
            "error": "holds until resolved",
            "offline": "no false green",
        }[state]
        o.text(tx0, sy1 - 34, note, 12, TEXT_3, mono=True)

    # priority line
    fy = 626
    o.caps(74, fy, "PRIORITY", 11.5, TEXT_3, tracking=1.4)
    parts = [("Red", RED), ("Blinking yellow", YELLOW), ("Steady yellow", YELLOW), ("Green", GREEN)]
    fx = 190
    for i, (name, col) in enumerate(parts):
        o.ellipse([fx, fy - 4.5, fx + 9, fy + 4.5], fill=col)
        o.text(fx + 17, fy, name, 16, TEXT_2)
        fx += 17 + o.tw(name, 16) + 18
        if i < len(parts) - 1:
            o.text(fx, fy, "›", 17, TEXT_3, bold=True)
            fx += 22
    o.text(W - 74, fy, "Offline is separate", 14, TEXT_3, anchor="rm")

    base.alpha_composite(o.img.resize((W, H), Image.Resampling.LANCZOS))
    return base.convert("RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    src = Image.open(args.source).convert("RGB")
    src.save(out / "source-screenshot.png")
    render_collapsed(src).save(out / "agent-notch-collapsed.png")
    render_expanded(src).save(out / "agent-notch-expanded.png")
    render_states().save(out / "agent-notch-states.png")
    print("wrote:", *(str(p) for p in sorted(out.glob("*.png"))), sep="\n  ")


if __name__ == "__main__":
    main()
