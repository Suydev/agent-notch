"""Claude Code adapter: hooks for transitions, incremental transcripts for content, /proc for liveness."""
from __future__ import annotations

import asyncio
import json
import os
import shlex
from pathlib import Path
from typing import Any, Callable

from .config import Config
from .models import now_ms
from .tail import FileTailer
from .usage import cost_inr, provider_for

ACTIVE = {"working", "thinking", "tool"}


class ClaudeAdapter:
    def __init__(self, config: Config, reducer, apply_event: Callable[[dict[str, Any]], bool]):
        self.config = config
        self.reducer = reducer
        self.apply_event = apply_event
        self.meta: dict[str, dict[str, Any]] = {}          # session_id -> registry info
        self.tailers: dict[str, FileTailer] = {}           # agent_id -> tailer
        self.paths: dict[str, Path] = {}                   # agent_id -> transcript path
        self.agent_pid: dict[str, int] = {}
        self.dead_counts: dict[str, int] = {}
        self.session_agent: dict[str, str] = {}            # session_id -> main agent id
        self.seen_usage: dict[str, dict[str, Any]] = {}    # message_id -> usage totals (dedupe streamed records)

    # ── helpers ────────────────────────────────────────────────────
    @staticmethod
    def _short(text: Any, limit: int = 180) -> str:
        return " ".join(str(text or "").split())[:limit]

    @staticmethod
    def _tool_preview(tool_input: Any) -> str:
        if not isinstance(tool_input, dict):
            return ""
        for key in ("command", "file_path", "path", "pattern", "query", "url", "description"):
            if tool_input.get(key):
                return ClaudeAdapter._short(tool_input[key], 200)
        return ClaudeAdapter._short(json.dumps(tool_input, ensure_ascii=False), 200)

    def launch(self, session_id: str, cwd: str) -> dict[str, Any]:
        cwd = cwd or "/root"
        # The Android app turns this into a Termux RUN_COMMAND with shell-name focusing.
        return {
            "source": "claude", "sessionId": session_id, "cwd": cwd,
            "shellName": f"agent-notch-claude-{session_id}",
            "ubuntuBinary": "/root/.local/bin/claude",
            "args": ["--resume", session_id],
            "resumeCommand": f"proot-distro login --work-dir {shlex.quote(cwd)} ubuntu -- /root/.local/bin/claude --resume {shlex.quote(session_id)}",
        }

    def _main_id(self, session_id: str) -> str:
        return f"claude:{session_id}"

    def _sub_id(self, session_id: str, agent_id: str) -> str:
        return f"claude:{session_id}:{agent_id}"

    def _upsert(self, agent_id: str, session_id: str, cwd: str, *, parent_id: str | None = None,
                role: str = "main", name: str = "", model: str = "", state: str | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "agentId": agent_id, "source": "claude", "sessionId": session_id,
            "parentId": parent_id, "role": role, "cwd": cwd or "/root",
            "project": Path(cwd).name if cwd else "",
            "launch": self.launch(session_id, cwd or "/root"),
        }
        if name:
            data["name"] = name
        if model:
            data["model"] = model
            data["modelProvider"] = provider_for(model)
        if state:
            data["state"] = state
        return {"type": "agent.upsert", "at": now_ms(), "data": data}

    # ── hooks ──────────────────────────────────────────────────────
    def handle_hook(self, payload: dict[str, Any]) -> list[dict[str, Any]]:
        ev = payload.get("hook_event_name") or payload.get("event") or ""
        sid = str(payload.get("session_id") or payload.get("sessionId") or "")
        if not sid:
            return []
        cwd = str(payload.get("cwd") or self.meta.get(sid, {}).get("cwd") or "/root")
        sub_id = str(payload.get("agent_id") or "")
        main_id = self._main_id(sid)
        self.session_agent[sid] = main_id
        aid = self._sub_id(sid, sub_id) if sub_id else main_id
        role = "subagent" if sub_id else "main"
        parent = main_id if sub_id else None
        events: list[dict[str, Any]] = []
        now = now_ms()

        # remember transcript paths when hooks provide them
        tpath = payload.get("agent_transcript_path") if sub_id else payload.get("transcript_path")
        if tpath:
            self._register_tailer(aid, Path(str(tpath)))

        if ev == "SessionStart":
            events.append(self._upsert(main_id, sid, cwd, state="idle"))
        elif ev == "UserPromptSubmit":
            events.append(self._upsert(main_id, sid, cwd, state="working"))
            events.append({"type": "turn.started", "at": now, "data": {
                "agentId": main_id, "prompt": self._short(payload.get("prompt"), 400),
            }})
        elif ev == "SubagentStart":
            if sub_id:
                events.append(self._upsert(aid, sid, cwd, parent_id=parent, role="subagent", state="working"))
        elif ev == "SubagentStop":
            if sub_id:
                events.append(self._upsert(aid, sid, cwd, parent_id=parent, role="subagent"))
                events.append({"type": "turn.finished", "at": now, "data": {
                    "agentId": aid, "outcome": "succeeded", "headline": self._short(payload.get("last_assistant_message") or "Subagent finished"),
                }})
        elif ev == "PreToolUse":
            events.append(self._upsert(aid, sid, cwd, parent_id=parent, role=role, state="tool" if role == "main" else None))
            events.append({"type": "tool.started", "at": now, "data": {
                "agentId": aid, "tool": str(payload.get("tool_name") or "Tool"),
                "preview": self._tool_preview(payload.get("tool_input")),
            }})
        elif ev == "PostToolUse":
            events.append({"type": "tool.finished", "at": now, "data": {"agentId": aid, "ok": True}})
        elif ev == "PostToolUseFailure":
            events.append({"type": "tool.finished", "at": now, "data": {
                "agentId": aid, "ok": False,
                "error": self._short(payload.get("error") or payload.get("message") or payload.get("tool_name") or "Tool failed"),
            }})
        elif ev == "Notification":
            msg = self._short(payload.get("message") or payload.get("title") or "Needs your attention", 240)
            ntype = str(payload.get("notification_type") or "").lower()
            low = msg.lower()
            blocked = ntype in ("permission_prompt", "elicitation_dialog") or any(
                w in low for w in ("permission", "approve", "approval", "allow", "waiting for", "input", "elicitation")
            )
            if blocked:
                events.append({"type": "attention.requested", "at": now, "data": {
                    "agentId": main_id, "headline": msg, "detail": msg,
                }})
            else:
                events.append({"type": "warning.raised", "at": now, "data": {"agentId": main_id, "headline": msg}})
        elif ev == "PermissionRequest":
            tool = self._short(payload.get("tool_name") or "a tool", 60)
            events.append({"type": "attention.requested", "at": now, "data": {
                "agentId": main_id, "headline": "Waiting for your approval", "detail": f"Allow {tool}?",
            }})
        elif ev == "Interrupt":
            events.append({"type": "turn.finished", "at": now, "data": {
                "agentId": main_id, "outcome": "interrupted", "headline": "Interrupted",
            }})
        elif ev == "StopFailure":
            err = self._short(payload.get("error") or payload.get("message") or "Stop failed", 200)
            events.append({"type": "turn.finished", "at": now, "data": {
                "agentId": main_id, "outcome": "failed", "headline": err,
            }})
        elif ev == "Stop":
            headline = self._short(payload.get("last_assistant_message") or "Finished", 180)
            events.append({"type": "turn.finished", "at": now, "data": {
                "agentId": main_id, "outcome": "succeeded", "headline": headline,
            }})
            if payload.get("last_assistant_message"):
                events.append({"type": "agent.upsert", "at": now, "data": {
                    "agentId": main_id, "lastMessage": self._short(payload.get("last_assistant_message"), 4000),
                }})
        elif ev == "SessionEnd":
            events.append({"type": "session.ended", "at": now, "data": {"agentId": main_id}})
        return events

    # ── transcript tailing ─────────────────────────────────────────
    def _register_tailer(self, agent_id: str, path: Path) -> None:
        if agent_id in self.tailers:
            return
        if not path.exists() or not path.is_file():
            return
        tailer = FileTailer(path)
        lines = tailer.hydrate()
        self.tailers[agent_id] = tailer
        self.paths[agent_id] = path
        self._apply_lines(agent_id, lines, hydrate=True)

    def _apply_lines(self, agent_id: str, lines: list[str], hydrate: bool = False) -> None:
        if not lines:
            return
        session_id = agent_id.split(":")[1] if agent_id.startswith("claude:") else ""
        cwd = str(self.meta.get(session_id, {}).get("cwd") or "/root")
        model = ""
        events: list[dict[str, Any]] = []
        usage_events: list[dict[str, Any]] = []
        seen_usage = self.seen_usage.setdefault(agent_id, {})
        for line in lines:
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if not isinstance(rec, dict):
                continue
            msg = rec.get("message")
            if not isinstance(msg, dict):
                continue
            if msg.get("model"):
                model = str(msg.get("model"))
            if rec.get("type") == "user":
                content = msg.get("content")
                if isinstance(content, str) and content.strip():
                    prompt = self._short(content, 400)
                    if prompt:
                        events.append({"type": "agent.upsert", "at": now_ms(), "data": {
                            "agentId": agent_id, "source": "claude", "sessionId": session_id, "userPrompt": prompt,
                        }})
                continue
            if rec.get("type") != "assistant":
                continue
            # Usage: dedupe streamed assistant records by message id, keep the max snapshot.
            u = msg.get("usage")
            if isinstance(u, dict) and u:
                mid = str(msg.get("id") or f"{agent_id}:{rec.get('uuid') or len(seen_usage)}")
                snap = {
                    "inputTokens": int(u.get("input_tokens") or 0),
                    "outputTokens": int(u.get("output_tokens") or 0),
                    "cacheReadTokens": int(u.get("cache_read_input_tokens") or 0),
                    "cacheWriteTokens": int(u.get("cache_creation_input_tokens") or 0),
                }
                prev = seen_usage.get(mid)
                if prev is None or (snap["outputTokens"], snap["inputTokens"]) > (prev["outputTokens"], prev["inputTokens"]):
                    seen_usage[mid] = snap
                    m = model or (self.reducer.agents[agent_id].model if agent_id in self.reducer.agents else "")
                    total, est = cost_inr(m, "anthropic", snap["inputTokens"], snap["outputTokens"],
                                          snap["cacheReadTokens"], snap["cacheWriteTokens"])
                    usage_events = [{"type": "usage.set", "at": now_ms(), "data": {
                        "agentId": agent_id, "source": "claude", "sessionId": session_id,
                        "model": m, "modelProvider": "anthropic",
                        "inputTokens": sum(x["inputTokens"] for x in seen_usage.values()),
                        "outputTokens": sum(x["outputTokens"] for x in seen_usage.values()),
                        "cacheReadTokens": sum(x["cacheReadTokens"] for x in seen_usage.values()),
                        "cacheWriteTokens": sum(x["cacheWriteTokens"] for x in seen_usage.values()),
                        "costInr": round(sum(cost_inr(m, "anthropic", x["inputTokens"], x["outputTokens"], x["cacheReadTokens"], x["cacheWriteTokens"])[0] for x in seen_usage.values()), 6),
                        "estimated": est or any(cost_inr(m, "anthropic", x["inputTokens"], x["outputTokens"], x["cacheReadTokens"], x["cacheWriteTokens"])[1] for x in seen_usage.values()),
                    }}]
            content = msg.get("content")
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "thinking":
                    text = self._short(block.get("thinking"), 1800)
                    if text:
                        events.append({"type": "thinking.updated", "at": now_ms(), "data": {"agentId": agent_id, "text": text}})
                elif btype == "text":
                    text = self._short(block.get("text"), 1800)
                    if text:
                        events.append({"type": "text.updated", "at": now_ms(), "data": {"agentId": agent_id, "text": text}})
        if model and agent_id in self.reducer.agents:
            events.insert(0, {"type": "agent.upsert", "at": now_ms(), "data": {
                "agentId": agent_id, "source": "claude", "sessionId": session_id, "model": model,
                "modelProvider": provider_for(model),
            }})
        if hydrate:
            # Hydration only fills content/usage, never transitions or attention.
            for e in events:
                if e["type"] in ("thinking.updated", "text.updated", "agent.upsert"):
                    self.apply_event(e)
            for e in usage_events:
                e["data"]["noDay"] = True
                self.apply_event(e)
            return
        for e in events:
            self.apply_event(e)
        for e in usage_events:
            self.apply_event(e)

    async def _tail_loop(self) -> None:
        while True:
            await asyncio.sleep(self.config.tail_poll_seconds)
            for agent_id, tailer in list(self.tailers.items()):
                lines = tailer.poll()
                if lines:
                    self._apply_lines(agent_id, lines, hydrate=False)

    # ── registry / liveness ────────────────────────────────────────
    @staticmethod
    def _proc_starttime(pid: int) -> str | None:
        try:
            raw = Path(f"/proc/{pid}/stat").read_text()
            rest = raw[raw.rfind(")") + 2:].split()
            return rest[19] if len(rest) > 19 else None
        except Exception:
            return None

    @staticmethod
    def _is_claude(pid: int) -> bool:
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            return "claude" in cmd.lower()
        except Exception:
            return False

    def _find_transcript(self, session_id: str) -> Path | None:
        direct = self.paths.get(self._main_id(session_id))
        if direct and direct.exists():
            return direct
        try:
            for p in self.config.projects_dir.glob(f"*/{session_id}.jsonl"):
                return p
        except OSError:
            pass
        return None

    def _poll_registry(self) -> None:
        sessions_dir = self.config.claude_dir / "sessions"
        live_ids: set[str] = set()
        try:
            files = list(sessions_dir.glob("*.json"))
        except OSError:
            files = []
        for f in files:
            try:
                info = json.loads(f.read_text())
            except Exception:
                continue
            sid = str(info.get("sessionId") or "")
            pid = int(info.get("pid") or 0)
            if not sid or pid <= 0:
                continue
            start = self._proc_starttime(pid)
            proc_start = str(info.get("procStart") or "")
            if start is None or not self._is_claude(pid) or (proc_start and start != proc_start):
                continue
            live_ids.add(sid)
            self.meta[sid] = info
            aid = self._main_id(sid)
            self.session_agent[sid] = aid
            self.agent_pid[aid] = pid
            self.dead_counts[aid] = 0
            cwd = str(info.get("cwd") or "/root")
            name = str(info.get("name") or Path(cwd).name or "Claude Code")
            existing = self.reducer.agents.get(aid)
            status = str(info.get("status") or "idle").lower()
            state = None
            if existing is None:
                # A process already sitting idle must not start as "working"/"thinking".
                state = "working" if status == "busy" else "idle"
            elif status == "busy" and existing.state == "idle" and existing.attention == "none":
                state = "working"
            self.apply_event(self._upsert(aid, sid, cwd, name=name, state=state))
            if aid not in self.paths:
                p = self._find_transcript(sid)
                if p:
                    self._register_tailer(aid, p)
        # process death fallback (hooks are primary; this catches hard exits)
        for sid, aid in list(self.session_agent.items()):
            if sid in live_ids:
                continue
            a = self.reducer.agents.get(aid)
            if not a or aid not in self.agent_pid:
                continue
            if a.state in ACTIVE:
                self.dead_counts[aid] = self.dead_counts.get(aid, 0) + 1
                if self.dead_counts[aid] >= 2:
                    self.apply_event({"type": "turn.finished", "at": now_ms(), "data": {
                        "agentId": aid, "outcome": "interrupted", "headline": "Process ended",
                    }})
                    self.dead_counts[aid] = 0

    async def _registry_loop(self) -> None:
        while True:
            await asyncio.sleep(self.config.registry_poll_seconds)
            try:
                self._poll_registry()
            except Exception:
                pass

    async def run(self) -> None:
        await asyncio.gather(self._tail_loop(), self._registry_loop())
