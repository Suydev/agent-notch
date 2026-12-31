"""OpenCode adapter: REST hydration + /api/event SSE + reconnect/reconcile."""
from __future__ import annotations

import asyncio
import base64
import json
import random
import shlex
from pathlib import Path
from typing import Any, Callable

import aiohttp

from .config import Config
from .models import now_ms
from .usage import cost_inr

ACTIVE_STATES = {"working", "thinking", "tool"}


class OpenCodeAdapter:
    def __init__(self, config: Config, reducer, apply_event: Callable[[dict[str, Any]], bool],
                 name: str = "ubuntu", service_path: Path | None = None, default_url: str = "",
                 mode: str = "ubuntu", include_recent_ms: int = 0):
        self.config = config
        self.reducer = reducer
        self.apply_event = apply_event
        self.name = name
        self.service_path = service_path or config.opencode_service
        self.default_url = default_url
        self.mode = mode
        self.include_recent_ms = include_recent_ms
        self.source_key = f"opencode-{name}"
        self.session: aiohttp.ClientSession | None = None
        self.base: str = ""
        self.auth: str = ""
        self.session_meta: dict[str, dict[str, Any]] = {}
        self.reasoning_buf: dict[str, str] = {}
        self.text_buf: dict[str, str] = {}
        self.pending_sid: dict[str, str] = {}       # request/form id -> session id
        self.pending_request: dict[str, str] = {}   # session id -> latest permission request id
        self.tool_call_sid: dict[str, str] = {}     # tool call id -> session id
        self.usage_seen: dict[str, tuple[int, int, int, int, float]] = {}  # sid -> last emitted totals
        self._stop = False

    # ── service auth ───────────────────────────────────────────────
    def _read_service(self) -> bool:
        try:
            data = json.loads(self.service_path.read_text())
            url = str(data.get("url") or self.default_url or "").rstrip("/")
            password = str(data.get("password") or "")
            if not url or not password:
                return False
            self.base = url
            self.auth = "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
            return True
        except Exception:
            return False

    def _headers(self) -> dict[str, str]:
        return {"Authorization": self.auth, "Accept": "application/json"}

    async def _get(self, path: str, params: dict[str, str] | None = None) -> Any:
        if self.session is None:
            self.session = aiohttp.ClientSession()
        for attempt in range(2):
            if not self.base and not self._read_service():
                raise RuntimeError("opencode service.json unavailable")
            try:
                async with self.session.get(self.base + path, params=params, headers=self._headers(),
                                            timeout=aiohttp.ClientTimeout(total=15)) as r:
                    if r.status == 401 and attempt == 0:
                        self._read_service()
                        continue
                    r.raise_for_status()
                    return await r.json()
            except aiohttp.ClientResponseError as exc:
                if exc.status == 401 and attempt == 0:
                    self._read_service()
                    continue
                raise
        raise RuntimeError("opencode request failed")

    def _agent_id(self, sid: str) -> str:
        return f"opencode:{self.name}:{sid}"

    def _launch(self, sid: str, cwd: str) -> dict[str, Any]:
        cwd = cwd or ("/data/data/com.termux/files/home" if self.mode == "termux" else "/root")
        if self.mode == "termux":
            binary = "/data/data/com.termux/files/usr/bin/opencode"
            return {
                "source": "opencode", "sessionId": sid, "cwd": cwd, "runner": "termux",
                "shellName": f"agent-notch-opencode-termux-{sid}", "termuxBinary": binary,
                "args": ["--session", sid],
                "resumeCommand": f"cd {shlex.quote(cwd)} && {binary} --session {shlex.quote(sid)}",
            }
        return {
            "source": "opencode", "sessionId": sid, "cwd": cwd, "runner": "ubuntu",
            "shellName": f"agent-notch-opencode-{sid}",
            "ubuntuBinary": "/root/.opencode/bin/opencode",
            "args": ["--session", sid],
            "resumeCommand": f"proot-distro login --work-dir {shlex.quote(cwd)} ubuntu -- /root/.opencode/bin/opencode --session {shlex.quote(sid)}",
        }

    def _short(self, text: Any, limit: int = 180) -> str:
        return " ".join(str(text or "").split())[:limit]

    def _emit_usage(self, sid: str, tokens: Any, model_name: str, provider: str, now: int) -> None:
        """Emit session-level usage delta; first observation is baseline-only (noDay)."""
        if not isinstance(tokens, dict):
            return
        cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
        snap = (
            int(tokens.get("input") or 0),
            int(tokens.get("output") or 0) + int(tokens.get("reasoning") or 0),
            int(cache.get("read") or 0),
            int(cache.get("write") or 0),
        )
        prev = self.usage_seen.get(sid)
        if prev is None:
            self.usage_seen[sid] = snap
            cost, est = cost_inr(model_name, provider, *snap)
            self.apply_event({"type": "usage.set", "at": now, "data": {
                "agentId": self._agent_id(sid), "source": "opencode", "sessionId": sid,
                "model": model_name, "modelProvider": provider, "noDay": True,
                "inputTokens": snap[0], "outputTokens": snap[1], "cacheReadTokens": snap[2],
                "cacheWriteTokens": snap[3], "costInr": cost, "estimated": est,
            }})
            return
        if snap == prev:
            return
        delta = tuple(max(0, snap[i] - prev[i]) for i in range(4))
        if not any(delta):
            return
        self.usage_seen[sid] = snap
        cost, est = cost_inr(model_name, provider, *delta)
        self.apply_event({"type": "usage.add", "at": now, "data": {
            "agentId": self._agent_id(sid), "source": "opencode", "sessionId": sid,
            "model": model_name, "modelProvider": provider,
            "inputTokens": delta[0], "outputTokens": delta[1], "cacheReadTokens": delta[2],
            "cacheWriteTokens": delta[3], "costInr": cost, "estimated": est,
        }})

    def _ensure_agent(self, sid: str, *, name: str = "", state: str | None = None) -> str:
        aid = self._agent_id(sid)
        meta = self.session_meta.get(sid, {})
        cwd = str(meta.get("cwd") or "/root")
        data: dict[str, Any] = {
            "agentId": aid, "source": "opencode", "sessionId": sid,
            "name": name or str(meta.get("title") or sid[:8]),
            "project": Path(cwd).name, "cwd": cwd, "role": "main",
            "model": str(meta.get("model") or ""), "modelProvider": str(meta.get("provider") or ""),
            "launch": self._launch(sid, cwd),
        }
        if state:
            data["state"] = state
        if meta.get("parentID"):
            data["parentId"] = self._agent_id(str(meta["parentID"]))
        self.apply_event({"type": "agent.upsert", "at": now_ms(), "data": data})
        return aid

    # ── hydration / reconcile ──────────────────────────────────────
    async def reconcile(self) -> None:
        sessions_resp = await self._get("/api/session", {"order": "desc", "limit": "50"})
        sessions = sessions_resp.get("data", []) if isinstance(sessions_resp, dict) else []
        active_resp = await self._get("/api/session/active")
        active = active_resp.get("data", {}) if isinstance(active_resp, dict) else {}
        if not isinstance(active, dict):
            active = {}

        # pending permissions/forms are location-scoped: fan out over unique directories
        dirs = set()
        for s in sessions:
            d = (s.get("location") or {}).get("directory")
            if d:
                dirs.add(str(d))
        if not dirs:
            dirs.add("/root")
        pending_sids: set[str] = set()
        for d in dirs:
            for endpoint in ("/api/permission/request", "/api/form"):
                try:
                    resp = await self._get(endpoint, {"location[directory]": d})
                except Exception:
                    continue
                items = resp.get("data", []) if isinstance(resp, dict) else []
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    sid = item.get("sessionID") or item.get("sessionId") or (item.get("form") or {}).get("sessionID")
                    if sid:
                        pending_sids.add(str(sid))
                        for key in ("id", "requestID", "formID"):
                            if item.get(key):
                                self.pending_sid[str(item[key])] = str(sid)
                                if endpoint == "/api/permission/request":
                                    self.pending_request[str(sid)] = str(item[key])

        now = now_ms()
        seen_sids: set[str] = set()
        for s in sessions:
            sid = str(s.get("id") or "")
            if not sid:
                continue
            loc = (s.get("location") or {}).get("directory") or "/root"
            updated = int(((s.get("time") or {}).get("updated")) or 0)
            is_active = sid in active
            is_pending = sid in pending_sids
            # Historical sessions older than recent_ms are not resurrected as attention.
            if not is_active and not is_pending:
                if self.include_recent_ms <= 0 or (updated and now - updated > self.include_recent_ms):
                    continue
            seen_sids.add(sid)
            model = s.get("model") or {}
            model_name = ""
            provider_name = ""
            if isinstance(model, dict):
                model_name = str(model.get("id") or "")
                provider_name = str(model.get("providerID") or "")
                if not model_name and provider_name:
                    model_name = f"{provider_name}/{model.get('id', '')}"
            elif isinstance(model, str):
                model_name = model
            self.session_meta[sid] = {
                "title": s.get("title") or "", "cwd": str(loc), "parentID": s.get("parentID"),
                "model": model_name, "provider": provider_name, "updated": updated,
            }
            self._emit_usage(sid, s.get("tokens"), model_name, provider_name, now)
            aid = self._agent_id(sid)
            existing = self.reducer.agents.get(aid)
            state = None
            if existing is None:
                state = "working" if is_active else "idle"
            elif is_active and existing.state in ("idle", "done", "error"):
                state = "working"
            elif not is_active and existing.state in ACTIVE_STATES and not is_pending:
                state = "idle"
            self._ensure_agent(sid, state=state)

            # hydrate latest content
            try:
                msgs_resp = await self._get(f"/api/session/{sid}/message", {"order": "desc", "limit": "20"})
            except Exception:
                msgs_resp = {}
            msgs = msgs_resp.get("data", []) if isinstance(msgs_resp, dict) else []
            user_prompt = ""
            reasoning = ""
            text = ""
            tool_name = ""
            tool_preview = ""
            for m in msgs:
                if not isinstance(m, dict):
                    continue
                mtype = m.get("type")
                if mtype == "user" and not user_prompt:
                    user_prompt = self._short(m.get("text"), 400)
                elif mtype == "assistant" and not (reasoning or text or tool_name):
                    content = m.get("content")
                    if isinstance(content, list):
                        for b in content:
                            if not isinstance(b, dict):
                                continue
                            bt = b.get("type")
                            if bt == "reasoning" and not reasoning:
                                reasoning = self._short(b.get("text"), 1800)
                            elif bt == "text" and not text:
                                text = self._short(b.get("text"), 1800)
                            elif bt == "tool" and not tool_name:
                                tool_name = str(b.get("name") or "Tool")
                                st = b.get("state")
                                if isinstance(st, dict):
                                    tool_preview = self._short(st.get("title") or st.get("input") or "", 200)
                                else:
                                    tool_preview = self._short(st, 200)
            if user_prompt:
                self.apply_event({"type": "agent.upsert", "at": now, "data": {
                    "agentId": aid, "source": "opencode", "sessionId": sid, "userPrompt": user_prompt,
                }})
            if text:
                self.apply_event({"type": "agent.upsert", "at": now, "data": {
                    "agentId": aid, "source": "opencode", "sessionId": sid, "lastMessage": text,
                }})
            if is_active and aid in self.reducer.agents:
                if reasoning:
                    self.apply_event({"type": "thinking.updated", "at": now, "data": {"agentId": aid, "text": reasoning}})
                if tool_name:
                    self.apply_event({"type": "tool.started", "at": now, "data": {
                        "agentId": aid, "tool": tool_name, "preview": tool_preview,
                    }})
                elif text and not reasoning:
                    self.apply_event({"type": "text.updated", "at": now, "data": {"agentId": aid, "text": text}})
            if is_pending:
                self.apply_event({"type": "attention.requested", "at": now, "data": {
                    "agentId": aid, "headline": "Waiting for your approval", "detail": "OpenCode is waiting on you",
                }})
        # Remove tracked OpenCode agents that disappeared from recent sessions.
        for a in list(self.reducer.agents.values()):
            if a.id.startswith(f"opencode:{self.name}:") and a.session_id not in seen_sids:
                if a.state in ("done", "idle"):
                    self.apply_event({"type": "agent.remove", "at": now, "data": {"agentId": a.id}})
        self.apply_event({"type": "source.status", "at": now, "data": {"source": self.source_key, "status": "connected"}})

    # ── SSE events ─────────────────────────────────────────────────
    def _dispatch(self, event: dict[str, Any]) -> None:
        etype = str(event.get("type") or "")
        data = event.get("data") or {}
        if not isinstance(data, dict):
            return
        now = now_ms()
        sid = str(data.get("sessionID") or data.get("sessionId") or "")
        form = data.get("form") if isinstance(data.get("form"), dict) else None
        if not sid and form:
            sid = str(form.get("sessionID") or "")
        if not sid and etype.startswith(("permission.", "form.")):
            sid = self.pending_sid.get(str(data.get("requestID") or data.get("id") or ""), "")
        if not sid:
            return
        aid = self._ensure_agent(sid)

        def emit(t: str, payload: dict[str, Any]) -> None:
            self.apply_event({"type": t, "at": now, "data": {"agentId": aid, **payload}})

        if etype == "session.execution.started":
            emit("turn.started", {"prompt": self._short(data.get("prompt") or data.get("text"), 400)})
        elif etype == "session.reasoning.started":
            self.reasoning_buf[sid] = self._short(data.get("text"), 2000)
            if self.reasoning_buf[sid]:
                emit("thinking.updated", {"text": self.reasoning_buf[sid]})
        elif etype == "session.reasoning.delta":
            delta = str(data.get("delta") or data.get("text") or "")
            self.reasoning_buf[sid] = (self.reasoning_buf.get(sid, "") + delta)[-2000:]
            if self.reasoning_buf[sid]:
                emit("thinking.updated", {"text": self.reasoning_buf[sid]})
        elif etype == "session.reasoning.ended":
            text = self._short(data.get("text") or self.reasoning_buf.get(sid, ""), 2000)
            self.reasoning_buf.pop(sid, None)
            if text:
                emit("thinking.updated", {"text": text})
        elif etype in ("session.text.started", "session.text.delta", "session.text.ended"):
            if etype == "session.text.started":
                self.text_buf[sid] = self._short(data.get("text"), 2000)
            elif etype == "session.text.delta":
                delta = str(data.get("delta") or data.get("text") or "")
                self.text_buf[sid] = (self.text_buf.get(sid, "") + delta)[-2000:]
            else:
                self.text_buf[sid] = self._short(data.get("text") or self.text_buf.get(sid, ""), 2000)
            if self.text_buf.get(sid):
                emit("text.updated", {"text": self.text_buf[sid]})
        elif etype in ("session.tool.input.started", "session.tool.called", "session.tool.progress"):
            if etype == "session.tool.progress":
                return
            tool = str(data.get("name") or data.get("tool") or data.get("title") or "Tool")
            preview = self._short(data.get("preview") or data.get("title") or data.get("input") or data.get("args") or "", 200)
            if data.get("id"):
                self.tool_call_sid[str(data["id"])] = sid
            emit("tool.started", {"tool": tool, "preview": preview})
        elif etype == "session.tool.success":
            emit("tool.finished", {"ok": True})
        elif etype == "session.tool.failed":
            emit("tool.finished", {"ok": False, "error": self._short(data.get("error") or data.get("message") or "Tool failed")})
        elif etype == "permission.asked":
            rid = str(data.get("id") or data.get("requestID") or "")
            if rid:
                self.pending_sid[rid] = sid
                self.pending_request[sid] = rid
            emit("attention.requested", {
                "headline": self._short(data.get("title") or data.get("permission") or data.get("message") or "Waiting for your approval"),
                "detail": self._short(data.get("pattern") or data.get("command") or data.get("description") or data.get("message") or "OpenCode is waiting on you"),
            })
        elif etype in ("permission.replied", "permission.rejected"):
            rid = str(data.get("requestID") or data.get("id") or "")
            self.pending_sid.pop(rid, None)
            if self.pending_request.get(sid) == rid:
                self.pending_request.pop(sid, None)
            emit("attention.resolved", {})
        elif etype == "form.created":
            fid = str(data.get("id") or (form or {}).get("id") or "")
            if fid:
                self.pending_sid[fid] = sid
            emit("attention.requested", {
                "headline": "Waiting for your input",
                "detail": self._short((form or {}).get("title") or data.get("title") or data.get("message") or "OpenCode has a question"),
            })
        elif etype in ("form.replied", "form.cancelled"):
            fid = str(data.get("id") or data.get("formID") or "")
            self.pending_sid.pop(fid, None)
            emit("attention.resolved", {})
        elif etype == "session.retry.scheduled":
            emit("warning.raised", {"headline": self._short(data.get("message") or "Retrying…")})
        elif etype == "session.execution.succeeded":
            emit("turn.finished", {"outcome": "succeeded", "headline": self._short(data.get("text") or data.get("headline") or "Finished")})
            if data.get("text"):
                emit("agent.upsert", {"lastMessage": self._short(data.get("text"), 4000)})
            if data.get("tokens"):
                meta = self.session_meta.get(sid, {})
                self._emit_usage(sid, data.get("tokens"), str(meta.get("model") or ""), str(meta.get("provider") or ""), now)
        elif etype == "session.execution.failed":
            err = data.get("error")
            if isinstance(err, dict):
                err = err.get("message") or err.get("type") or "Execution failed"
            emit("turn.finished", {"outcome": "failed", "headline": self._short(err or data.get("message") or "Execution failed")})
        elif etype == "session.execution.interrupted":
            emit("turn.finished", {"outcome": "interrupted", "headline": "Interrupted"})

    # ── direct controls (OpenCode only) ───────────────────────────
    async def _post(self, path: str, payload: dict[str, Any] | None = None) -> int:
        if self.session is None:
            self.session = aiohttp.ClientSession()
        if not self.base and not self._read_service():
            return 0
        for attempt in range(2):
            try:
                async with self.session.post(self.base + path, json=payload, headers=self._headers(),
                                             timeout=aiohttp.ClientTimeout(total=10)) as r:
                    if r.status == 401 and attempt == 0:
                        self._read_service()
                        continue
                    return r.status
            except Exception:
                return 0
        return 0

    async def interrupt(self, sid: str) -> bool:
        status = await self._post(f"/api/session/{sid}/interrupt")
        return 200 <= status < 300

    async def reply_permission(self, sid: str, decision: str) -> bool:
        if decision not in ("once", "always", "reject"):
            return False
        rid = self.pending_request.get(sid)
        if not rid:
            try:
                await self.reconcile()
            except Exception:
                pass
            rid = self.pending_request.get(sid)
        if not rid:
            return False
        status = await self._post(f"/api/session/{sid}/permission/{rid}/reply", {"decision": decision})
        if 200 <= status < 300:
            self.pending_sid.pop(rid, None)
            self.pending_request.pop(sid, None)
            return True
        return False

    async def _sse_loop(self) -> None:
        backoff = 0.5
        while not self._stop:
            if self.session is None:
                self.session = aiohttp.ClientSession()
            if not self.base and not self._read_service():
                await asyncio.sleep(2)
                continue
            try:
                headers = {"Authorization": self.auth, "Accept": "text/event-stream"}
                timeout = aiohttp.ClientTimeout(total=None, sock_connect=8, sock_read=60)
                async with self.session.get(self.base + "/api/event", headers=headers, timeout=timeout) as resp:
                    if resp.status == 401:
                        self._read_service()
                        raise RuntimeError("unauthorized")
                    resp.raise_for_status()
                    backoff = 0.5
                    self.apply_event({"type": "source.status", "at": now_ms(), "data": {"source": self.source_key, "status": "connected"}})
                    async for raw in resp.content:
                        line = raw.decode("utf-8", "replace").strip()
                        if not line or line.startswith(":") or not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if not payload or payload == "[DONE]":
                            continue
                        try:
                            ev = json.loads(payload)
                        except Exception:
                            continue
                        if isinstance(ev, dict):
                            self._dispatch(ev)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.apply_event({"type": "source.status", "at": now_ms(), "data": {
                    "source": self.source_key, "status": "degraded", "detail": type(exc).__name__,
                }})
                self._read_service()
                await asyncio.sleep(backoff + random.random() * 0.3)
                backoff = min(10.0, backoff * 2)
                try:
                    await self.reconcile()
                except Exception:
                    pass

    async def _reconcile_loop(self) -> None:
        while not self._stop:
            await asyncio.sleep(self.config.reconcile_seconds)
            try:
                await self.reconcile()
            except Exception:
                self.apply_event({"type": "source.status", "at": now_ms(), "data": {
                    "source": self.source_key, "status": "degraded", "detail": "reconcile failed",
                }})

    async def run(self) -> None:
        self._read_service()
        try:
            await self.reconcile()
        except Exception:
            self.apply_event({"type": "source.status", "at": now_ms(), "data": {
                "source": self.source_key, "status": "degraded", "detail": "initial reconcile failed",
            }})
        await asyncio.gather(self._sse_loop(), self._reconcile_loop())

    async def close(self) -> None:
        self._stop = True
        if self.session is not None:
            await self.session.close()
