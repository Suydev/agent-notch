"""Model pricing + cost math. All costs are normalized to INR.

Pricing researched via Monid free endpoints on 2026-12-31:
- Sarvam Token Factory (INR / 1M tokens, excl GST, introductory through end of 2026)
  https://docs.sarvam.ai/api/getting-started/pricing
- Anthropic (USD / 1M tokens) https://docs.anthropic.com/en/docs/about-claude/pricing
"""
from __future__ import annotations

import os
from typing import Any

USD_INR = float(os.environ.get("AGENT_NOTCH_USD_INR", "88.0"))

# name -> (input, output, cache_read, cache_write) in the currency below
SARVAM_INR: dict[str, tuple[float, float, float, float]] = {
    "deepseekv4.1-flash-1214": (14.0, 55.0, 0.25, 14.0),
    "deepseekv4.1-flash-1017": (14.0, 55.0, 0.25, 14.0),
    "deepseekv4.1-flash-1017-interactive": (25.0, 105.0, 0.5, 25.0),
    "sarvam-105b": (10.0, 25.0, 0.25, 10.0),
    "sarvam-105b-conversations": (10.0, 25.0, 0.25, 10.0),
    "glm5.3-flash": (13.5, 45.0, 2.5, 13.5),
    "glm5.3": (126.0, 390.0, 20.0, 126.0),
    "gemma4": (35.0, 90.0, 10.0, 35.0),
    "deepseekv4-pro": (115.0, 350.0, 4.0, 115.0),
    "kimi-k3.1-pro": (200.0, 950.0, 20.0, 200.0),
    "qwen38-27b": (18.0, 230.0, 5.0, 18.0),
}

# USD per 1M tokens: input, output, cache read, cache write
ANTHROPIC_USD: dict[str, tuple[float, float, float, float]] = {
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0),
    "claude-fable-5-1": (10.0, 50.0, 0.25, 12.5),
    "claude-fable-5": (10.0, 50.0, 0.25, 12.5),
    "claude-mythos-5-2": (8.0, 40.0, 0.20, 10.0),
    "claude-opus-5-6": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-8": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-7": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-6": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-5": (5.0, 25.0, 0.50, 6.25),
    "claude-opus-4-1": (15.0, 75.0, 1.50, 18.75),
    "claude-opus-4": (15.0, 75.0, 1.50, 18.75),
    "claude-sonnet-5-6": (2.0, 10.0, 0.10, 2.5),
    "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5),
    "claude-sonnet-5": (2.0, 10.0, 0.20, 2.5),
    "claude-sonnet-4-6": (3.0, 15.0, 0.30, 3.75),
    "claude-sonnet-4-5": (3.0, 15.0, 0.30, 3.75),
    "claude-sonnet-4": (3.0, 15.0, 0.30, 3.75),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-haiku-4-5": (1.0, 5.0, 0.10, 1.25),
}
# Unknown models: conservative Sonnet-class fallback, flagged as estimated.
FALLBACK_USD = (3.0, 15.0, 0.30, 3.75)


def normalize_model(model: str) -> str:
    m = (model or "").strip().lower()
    if "/" in m:
        m = m.rsplit("/", 1)[1]
    return m.replace("_", "-")


def provider_for(model: str, provider: str = "") -> str:
    if provider:
        return provider.lower()
    m = normalize_model(model)
    if m.startswith(("deepseek", "sarvam", "glm", "gemma", "kimi", "qwen", "clef")):
        return "sarvam"
    if m.startswith("claude") or m.startswith("fable") or m.startswith("mythos"):
        return "anthropic"
    return "other"


def _lookup(model: str, provider: str) -> tuple[tuple[float, float, float, float], float, bool]:
    """Return (rates in native currency, currency multiplier to INR, estimated)."""
    m = normalize_model(model)
    prov = provider_for(m, provider)
    table = SARVAM_INR if prov == "sarvam" else ANTHROPIC_USD
    if m in table:
        return table[m], (1.0 if prov == "sarvam" else USD_INR), False
    for key in sorted(table, key=len, reverse=True):
        if m.startswith(key) or key in m:
            return table[key], (1.0 if prov == "sarvam" else USD_INR), False
    # try the other table (model name is a stronger signal than a stale provider tag)
    other = ANTHROPIC_USD if prov == "sarvam" else SARVAM_INR
    for key in sorted(other, key=len, reverse=True):
        if m.startswith(key) or key in m:
            return other[key], (USD_INR if other is ANTHROPIC_USD else 1.0), False
    return FALLBACK_USD, USD_INR, True


def uncached_input(input_tokens: int, cache_read: int) -> int:
    """Claude Code through the local Sarvam bridge reports input_tokens inclusive of
    cache_read (message_start estimate), while the real Anthropic API reports them
    exclusive (input_tokens is tiny next to cache_read). Tell them apart by size."""
    inp = max(0, int(input_tokens or 0))
    cr = max(0, int(cache_read or 0))
    if cr > 0 and inp >= cr:
        return inp - cr
    return inp


def cost_inr(model: str, provider: str, input_tokens: int, output_tokens: int,
             cache_read: int = 0, cache_write: int = 0, usd_inr: float | None = None) -> tuple[float, bool]:
    """Compute cost in INR. Returns (cost_inr, estimated)."""
    rates, mult, estimated = _lookup(model, provider)
    if usd_inr:
        mult = usd_inr if mult == USD_INR or mult > 1 else mult
    inp = max(0, int(input_tokens or 0))
    out = max(0, int(output_tokens or 0))
    cr = max(0, int(cache_read or 0))
    cw = max(0, int(cache_write or 0))
    uncached = uncached_input(inp, cr)
    native = (uncached * rates[0] + out * rates[1] + cr * rates[2] + cw * rates[3]) / 1_000_000.0
    return round(native * mult, 6), estimated


def cost_from_explicit(amount: float, currency: str = "INR") -> float:
    cur = (currency or "INR").upper()
    if cur in ("USD", "$"):
        return round(float(amount) * USD_INR, 6)
    return round(float(amount), 6)


def empty_usage() -> dict[str, Any]:
    return {
        "inputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0,
        "cacheWriteTokens": 0, "costInr": 0.0, "estimated": False,
    }
