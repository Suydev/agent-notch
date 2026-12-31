"""Pure state reducer. Adapters emit events; only this module mutates state."""
from __future__ import annotations

from collections import deque
from typing import Any

from .models import Agent, BridgeState, SourceHealth, now_ms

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
                ("role", "role"), ("model", "model"), ("cwd", "cwd"),
                ("userPrompt", "user_prompt"),
            ):
                if key in data and data[key] is not None and getattr(agent, attr) != data[key]:
                    setattr(agent, attr, data[key])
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
            # Running agents first, then waiting/error, then finished/done at the bottom.
            if a.state in ACTIVE_STATES:
                bucket = 0
            elif a.attention in ("blocked", "error"):
                bucket = 1
            elif a.attention == "soft" or a.state in ("done", "warning", "error"):
                bucket = 2
            else:
                bucket = 3
            return (bucket, priority.get(a.attention, 3), -(a.updated_at or 0))

        agents = sorted(visible, key=_rank)
        st = self.state
        st.revision = self.revision
        st.generated_at = now_ms()
        st.overall = self.overall
        st.counts = self.counts
        st.sources = self.sources
        st.agents = agents
        return st.to_dict()
