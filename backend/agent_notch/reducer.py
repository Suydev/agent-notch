"""Pure state reducer. Adapters emit events; only this module mutates state."""
from __future__ import annotations

import time
from collections import deque
from typing import Any

from .models import Agent, BridgeState, SourceHealth, now_ms
from .usage import USD_INR, empty_usage

ACTIVE_STATES = {"working", "thinking", "tool", "waiting"}
SIGNIFICANT = {
    "turn.started", "turn.finished", "attention.requested", "attention.resolved",
    "error.raised", "warning.raised", "tool.failed", "ack", "session.ended",
}


class Reducer:
    def __init__(self, boot_id: str | None = None):
        self.state = BridgeState()
        if boot_id:
            self.state.boot_id = boot_id
        self.agents: dict[str, Agent] = {}
        self.sources: dict[str, SourceHealth] = {
            "claude": SourceHealth(status="ok"),
        }
        self.history: deque[dict[str, Any]] = deque(maxlen=500)
        self.revision = 0
        self.overall = "green"
        self.counts: dict[str, int] = {}
        self._dirty = True
        self.pins: set[str] = set()
        self.mutes: set[str] = set()
        self.daily_budget_inr: float = 0.0
        self.day_key: str = self._today_key()
        self.day: dict[str, Any] = self._empty_day()
        self.by_model: dict[str, dict[str, Any]] = {}

    @staticmethod
    def _today_key() -> str:
        return time.strftime("%Y-%m-%d", time.localtime())

    @staticmethod
    def _empty_day() -> dict[str, Any]:
        return {"inputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0,
                "cacheWriteTokens": 0, "costInr": 0.0}

    def _roll_day(self) -> None:
        key = self._today_key()
        if key != self.day_key:
            self.day_key = key
            self.day = self._empty_day()

    def set_usage_state(self, pins: list[str] | set[str], mutes: list[str] | set[str],
                        budget_inr: float, day: dict[str, Any] | None, by_model: dict[str, Any] | None) -> None:
        self.pins = set(pins)
        self.mutes = set(mutes)
        self.daily_budget_inr = float(budget_inr or 0)
        if day and day.get("date") == self._today_key():
            self.day = {k: day.get(k, 0) for k in self._empty_day()}
        if by_model:
            self.by_model = {k: dict(v) for k, v in by_model.items() if isinstance(v, dict)}
        for a in self.agents.values():
            if a.id in self.pins:
                a.pinned = True
            if a.id in self.mutes:
                a.muted = True

    def day_payload(self) -> dict[str, Any]:
        self._roll_day()
        return {"date": self.day_key, **self.day}

    def _add_day(self, usage: dict[str, Any], model: str) -> None:
        self._roll_day()
        for k in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"):
            self.day[k] += int(usage.get(k) or 0)
        self.day["costInr"] = round(self.day["costInr"] + float(usage.get("costInr") or 0), 6)
        key = model or "unknown"
        m = self.by_model.setdefault(key, {"inputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0,
                                           "cacheWriteTokens": 0, "costInr": 0.0, "calls": 0})
        for k in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"):
            m[k] += int(usage.get(k) or 0)
        m["costInr"] = round(m["costInr"] + float(usage.get("costInr") or 0), 6)
        m["calls"] += 1

    def _apply_usage(self, a: Agent, data: dict[str, Any], mode: str, now: int) -> bool:
        prev = a.usage or empty_usage()
        if mode == "set":
            cur = empty_usage()
            for k in cur:
                if k in data and data[k] is not None:
                    cur[k] = data[k]
            delta = {k: max(0, (float(cur[k]) - float(prev.get(k) or 0)) if k == "costInr" else (int(cur[k]) - int(prev.get(k) or 0))) for k in cur if k != "estimated"}
            delta["costInr"] = round(max(0.0, float(cur.get("costInr") or 0) - float(prev.get("costInr") or 0)), 6)
            if all(v <= 0 for v in delta.values()):
                cur["estimated"] = bool(data.get("estimated", prev.get("estimated", False)))
                if cur == prev:
                    return False
                a.usage = cur
                self._touch(a, now)
                return True
            cur["estimated"] = bool(data.get("estimated", False))
            a.usage = cur
            if not data.get("noDay"):
                self._add_day(delta, a.model or str(data.get("model") or ""))
            self._touch(a, now)
            return True
        # add: delta event
        cur = dict(prev)
        for k in ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"):
            cur[k] = int(cur.get(k) or 0) + int(data.get(k) or 0)
        cur["costInr"] = round(float(cur.get("costInr") or 0) + float(data.get("costInr") or 0), 6)
        cur["estimated"] = bool(prev.get("estimated") or data.get("estimated"))
        a.usage = cur
        self._add_day(data, a.model or str(data.get("model") or ""))
        self._touch(a, now)
        return True

    # ── helpers ────────────────────────────────────────────────────
    def _touch(self, agent: Agent, now: int) -> None:
        agent.updated_at = now

    def _bump_attention(self, agent: Agent, attention: str, now: int) -> None:
        if agent.attention != attention or attention in ("blocked", "error", "soft"):
            if attention in ("blocked", "error", "soft"):
                agent.attention_seq += 1
        agent.attention = attention
        if attention in ("blocked", "error", "soft"):
            agent.completed_at = now

    def _record(self, etype: str, agent_id: str | None, data: dict[str, Any] | None = None) -> None:
        if etype in SIGNIFICANT:
            self.history.append({
                "ts": now_ms(), "type": etype, "agentId": agent_id, "data": data or {},
            })

    def _compute(self) -> None:
        visible = [a for a in self.agents.values() if not (a.state == "idle" and a.attention == "none")]
        counts = {"total": len(visible), "working": 0, "waiting": 0, "error": 0,
                  "unviewedDone": 0, "idle": 0, "blocked": 0}
        overall = "green"
        for a in visible:
            if a.state in ("working", "thinking", "tool"):
                counts["working"] += 1
            if a.state == "waiting" or a.attention == "blocked":
                counts["waiting"] += 1
                counts["blocked"] += 1
            if a.attention == "error":
                counts["error"] += 1
            if a.attention == "soft":
                counts["unviewedDone"] += 1
            if a.state in ("done", "idle") and a.attention == "none":
                counts["idle"] += 1
        if counts["error"] > 0:
            overall = "error"
        elif counts["blocked"] > 0:
            overall = "waiting"
        elif counts["unviewedDone"] > 0:
            overall = "attention"
        # A degraded/offline source (OpenCode API down, Claude hooks/tail broken) is a soft
        # attention state, never green. Cached agents remain readable.
        degraded = any(h.status in ("offline", "degraded", "failed") for h in self.sources.values())
        if overall == "green" and degraded:
            overall = "attention"
        self.counts = counts
        self.overall = overall

    # ── event application ──────────────────────────────────────────
    def apply(self, event: dict[str, Any]) -> bool:
        """Apply one normalized event. Returns True when visible state changed."""
        etype = event.get("type", "")
        data = event.get("data") or {}
        now = int(event.get("at") or now_ms())
        changed = False
        aid = data.get("agentId") or data.get("agent_id") or event.get("agentId")

        if etype == "source.status":
            src = data.get("source")
            if src:
                health = self.sources.setdefault(src, SourceHealth())
                new_status = data.get("status", health.status)
                if health.status != new_status or data.get("detail"):
                    health.status = new_status
                    health.detail = data.get("detail", "")
                    health.last_event_at = now
                    changed = True
        elif etype == "agent.upsert":
            agent = self.agents.get(aid)
            if agent is None:
                agent = Agent(
                    id=aid, source=data.get("source", "claude"),
                    session_id=data.get("sessionId") or data.get("session_id") or aid,
                    state=data.get("state") or "idle",
                )
                self.agents[aid] = agent
                changed = True
            for key, attr in (
                ("parentId", "parent_id"), ("name", "name"), ("project", "project"),
                ("role", "role"), ("model", "model"), ("modelProvider", "model_provider"),
                ("cwd", "cwd"), ("userPrompt", "user_prompt"),
            ):
                if key in data and data[key] is not None and getattr(agent, attr) != data[key]:
                    setattr(agent, attr, data[key])
                    changed = True
            if "pinned" in data and agent.pinned != bool(data["pinned"]):
                agent.pinned = bool(data["pinned"])
                changed = True
            if "muted" in data and agent.muted != bool(data["muted"]):
                agent.muted = bool(data["muted"])
                changed = True
            if data.get("lastMessage") is not None and agent.last_message != str(data["lastMessage"])[:4000]:
                agent.last_message = str(data["lastMessage"])[:4000]
                changed = True
            if data.get("currentCommand") is not None and agent.current_command != str(data["currentCommand"])[:400]:
                agent.current_command = str(data["currentCommand"])[:400]
                changed = True
            if data.get("currentTool") is not None and agent.current_tool != str(data["currentTool"])[:80]:
                agent.current_tool = str(data["currentTool"])[:80]
                changed = True
            if data.get("launch"):
                launch = dict(data["launch"])
                if agent.launch != launch:
                    agent.launch = launch
                    changed = True
            if data.get("state") and agent.state != data["state"]:
                agent.state = data["state"]
                if data["state"] == "working" and agent.attention == "soft":
                    agent.attention = "none"
                    agent.completed_at = None
                changed = True
            if data.get("headline") and agent.headline != data["headline"]:
                agent.headline = data["headline"]
                changed = True
            if changed:
                self._touch(agent, now)
        elif etype in ("usage.add", "usage.set"):
            a = self.agents.get(aid)
            if a:
                if data.get("model") and not a.model:
                    a.model = str(data["model"])
                if data.get("modelProvider") and not a.model_provider:
                    a.model_provider = str(data["modelProvider"])
                changed = self._apply_usage(a, data, "set" if etype == "usage.set" else "add", now)
        elif etype == "agent.remove":
            if aid in self.agents:
                del self.agents[aid]
                changed = True
        elif etype == "turn.started":
            a = self.agents.get(aid)
            if a:
                a.state = "working"
                a.attention = "none"
                a.completed_at = None
                a.headline = data.get("headline", "Working")
                a.thinking = ""
                a.activity = {"kind": "thinking", "tool": "", "preview": ""}
                a.current_command = ""
                a.current_tool = ""
                if data.get("prompt"):
                    a.user_prompt = data["prompt"]
                self._touch(a, now)
                changed = True
        elif etype in ("thinking.updated", "text.updated"):
            a = self.agents.get(aid)
            if a:
                text = str(data.get("text", ""))[:2000]
                # Content from transcripts/SSE can arrive late (after Stop). It must never
                # resurrect an idle/done/waiting/error agent into a "thinking" state.
                active = a.state in ("working", "thinking", "tool") and a.attention == "none"
                if a.thinking != text:
                    a.thinking = text
                    changed = True
                if etype == "text.updated" and a.last_message != text:
                    a.last_message = text
                    changed = True
                kind = "thinking" if etype == "thinking.updated" else "text"
                activity = {"kind": kind, "tool": "", "preview": text[:160]}
                if a.activity != activity:
                    a.activity = activity
                    changed = True
                if active:
                    new_state = "thinking"
                    if a.state != new_state:
                        a.state = new_state
                        changed = True
                    headline = data.get("headline") or ("Thinking" if etype == "thinking.updated" else "Writing")
                    if a.headline != headline:
                        a.headline = headline
                        changed = True
                if changed:
                    self._touch(a, now)
        elif etype == "tool.started":
            a = self.agents.get(aid)
            if a:
                tool = data.get("tool", "Tool")
                preview = str(data.get("preview", ""))[:240]
                activity = {"kind": "tool", "tool": tool, "preview": preview}
                if a.current_tool != tool:
                    a.current_tool = tool[:80]
                    changed = True
                if a.current_command != preview:
                    a.current_command = preview[:400]
                    changed = True
                active = a.state in ("working", "thinking", "tool") and a.attention == "none"
                if a.activity != activity:
                    a.activity = activity
                    changed = True
                if active:
                    a.state = "tool"
                    headline = f"Running {tool}"
                    if a.headline != headline:
                        a.headline = headline
                        changed = True
                if changed:
                    self._touch(a, now)
        elif etype == "tool.finished":
            a = self.agents.get(aid)
            if a:
                if a.current_command or a.current_tool:
                    a.current_command = ""
                    a.current_tool = ""
                    changed = True
                if data.get("ok", True):
                    if a.attention == "error" and a.activity.get("kind") == "tool":
                        a.attention = "none"
                        a.state = "working"
                    elif a.attention == "none":
                        a.state = "working"
                    a.headline = "Working"
                    a.activity = {"kind": "thinking", "tool": "", "preview": ""}
                else:
                    self._error(a, data.get("error") or data.get("headline") or "Tool failed", now)
                self._touch(a, now)
                changed = True
        elif etype == "attention.requested":
            a = self.agents.get(aid)
            if a:
                if a.attention != "blocked":
                    a.state = "waiting"
                    self._bump_attention(a, "blocked", now)
                a.headline = data.get("headline", "Waiting for you")
                if data.get("detail"):
                    a.activity = {"kind": "waiting", "tool": "", "preview": str(data["detail"])[:240]}
                self._touch(a, now)
                changed = True
        elif etype == "attention.resolved":
            a = self.agents.get(aid)
            if a and a.attention == "blocked":
                a.attention = "none"
                a.state = "working"
                a.completed_at = None
                a.headline = data.get("headline", "Working")
                self._touch(a, now)
                changed = True
        elif etype == "warning.raised":
            a = self.agents.get(aid)
            if a and a.attention not in ("blocked", "error"):
                a.attention = "soft"
                a.state = "warning"
                a.headline = data.get("headline", "Needs attention")
                self._touch(a, now)
                changed = True
        elif etype == "error.raised":
            a = self.agents.get(aid)
            if a:
                self._error(a, data.get("headline") or data.get("error") or "Error", now)
                self._touch(a, now)
                changed = True
        elif etype == "turn.finished":
            a = self.agents.get(aid)
            if a:
                outcome = data.get("outcome", "succeeded")
                if outcome == "failed":
                    self._error(a, data.get("headline") or "Turn failed", now)
                elif outcome == "interrupted":
                    a.state = "done"
                    if a.parent_id is None:
                        self._bump_attention(a, "soft", now)
                    else:
                        a.attention = "none"
                    a.headline = data.get("headline", "Interrupted")
                    a.completed_at = now
                else:
                    a.state = "done"
                    if a.parent_id is None:
                        self._bump_attention(a, "soft", now)
                    else:
                        a.attention = "none"
                        a.completed_at = now
                    a.headline = data.get("headline") or (a.thinking[:120] if a.thinking else "Finished")
                if a.thinking and not a.last_message:
                    a.last_message = a.thinking
                a.current_command = ""
                a.current_tool = ""
                self._touch(a, now)
                changed = True
        elif etype == "session.ended":
            a = self.agents.get(aid)
            if a:
                if a.attention in ("none", "blocked"):
                    a.attention = "none"
                a.state = "idle" if a.attention == "none" else a.state
                self._touch(a, now)
                changed = True
        elif etype == "ack":
            changed = self.ack(aid, int(data.get("attentionSeq") or 0), now)

        if changed:
            self.revision += 1
            self._compute()
            if etype in SIGNIFICANT:
                self._record(etype, aid, data)
        return changed

    def _error(self, agent: Agent, headline: str, now: int) -> None:
        agent.state = "error"
        self._bump_attention(agent, "error", now)
        agent.headline = headline[:240]
        agent.completed_at = now

    def ack(self, agent_id: str | None, attention_seq: int = 0, now: int | None = None) -> bool:
        """Acknowledge a soft/error attention. Blocked rows need a real reply, not ack."""
        now = now or now_ms()
        targets = [self.agents[agent_id]] if agent_id and agent_id in self.agents else list(self.agents.values())
        changed = False
        for a in targets:
            if attention_seq and a.attention_seq != attention_seq:
                continue
            if a.attention == "blocked":
                continue
            if a.attention_seq > a.acked_attention_seq:
                a.acked_attention_seq = a.attention_seq
                if a.attention in ("soft", "error"):
                    a.attention = "none"
                    if a.state in ("done", "error"):
                        a.state = "idle"
                    a.completed_at = None
                changed = True
        if changed:
            self.revision += 1
            self._compute()
            self._record("ack", agent_id, {"attentionSeq": attention_seq})
        return changed

    def set_pinned(self, agent_id: str, pinned: bool, now: int | None = None) -> bool:
        a = self.agents.get(agent_id)
        if not a or a.pinned == pinned:
            return False
        a.pinned = pinned
        if pinned:
            self.pins.add(agent_id)
        else:
            self.pins.discard(agent_id)
        self._touch(a, now or now_ms())
        self.revision += 1
        return True

    def set_muted(self, agent_id: str, muted: bool, now: int | None = None) -> bool:
        a = self.agents.get(agent_id)
        if not a or a.muted == muted:
            return False
        a.muted = muted
        if muted:
            self.mutes.add(agent_id)
        else:
            self.mutes.discard(agent_id)
        self._touch(a, now or now_ms())
        self.revision += 1
        return True

    def set_budget(self, daily_inr: float) -> None:
        self.daily_budget_inr = max(0.0, float(daily_inr or 0))
        self.revision += 1

    def set_ack_from_store(self, agent_id: str, attention_seq: int) -> None:
        a = self.agents.get(agent_id)
        if a and attention_seq > a.acked_attention_seq:
            a.acked_attention_seq = attention_seq
            if a.attention_seq <= attention_seq and a.attention in ("soft", "error"):
                a.attention = "none"
                if a.state in ("done", "error"):
                    a.state = "idle"
        self._compute()

    def snapshot(self) -> dict[str, Any]:
        priority = {"error": 0, "blocked": 1, "soft": 2, "none": 3}
        visible = [a for a in self.agents.values() if not (a.state == "idle" and a.attention == "none")]
        def _rank(a):
            # Pinned first; then running agents, then waiting/error, then finished/done at the bottom.
            pin = 0 if a.pinned else 1
            if a.state in ACTIVE_STATES:
                bucket = 0
            elif a.attention in ("blocked", "error"):
                bucket = 1
            elif a.attention == "soft" or a.state in ("done", "warning", "error"):
                bucket = 2
            else:
                bucket = 3
            return (pin, bucket, priority.get(a.attention, 3), -(a.updated_at or 0))

        agents = sorted(visible, key=_rank)
        self._roll_day()
        day = self.day
        spent = float(day.get("costInr") or 0)
        budget = float(self.daily_budget_inr or 0)
        usage = {
            "currency": "INR",
            "usdInr": USD_INR,
            "today": {
                **day,
                "date": self.day_key,
                "byModel": {k: dict(v) for k, v in self.by_model.items()},
                "byAgent": {
                    a.id: {"name": a.name or a.session_id[:8], "source": a.source,
                           "model": a.model, **{k: a.usage.get(k, 0) for k in empty_usage()}}
                    for a in visible
                },
            },
            "budget": {
                "dailyInr": budget, "spentInr": spent,
                "remainingInr": round(max(0.0, budget - spent), 6),
                "percent": round((spent / budget * 100.0) if budget > 0 else 0.0, 1),
            },
        }
        st = self.state
        st.revision = self.revision
        st.generated_at = now_ms()
        st.overall = self.overall
        st.counts = self.counts
        st.sources = self.sources
        st.agents = agents
        st.usage = usage
        st.budget = usage["budget"]
        return st.to_dict()
