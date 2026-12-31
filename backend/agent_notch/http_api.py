"""Localhost HTTP + SSE API for the Android app and Claude hooks."""
from __future__ import annotations

import asyncio
import hmac
import json
from typing import Any, Awaitable, Callable

from aiohttp import web

from .config import Config
from .hub import Hub
from .models import now_ms
from .reducer import Reducer
from .store import Store
from .usage import USD_INR


def _bearer(request: web.Request) -> str:
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return ""


def _token_ok(expected: str, supplied: str) -> bool:
    return bool(supplied) and hmac.compare_digest(expected, supplied)


async def _read_json(request: web.Request, limit: int = 1024 * 1024) -> dict[str, Any]:
    if request.content_length and request.content_length > limit:
        raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=request.content_length)
    raw = await request.read()
    if len(raw) > limit:
        raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(raw))
    try:
        data = json.loads(raw or b"{}")
    except Exception as exc:
        raise web.HTTPBadRequest(text="invalid json") from exc
    if not isinstance(data, dict):
        raise web.HTTPBadRequest(text="json object required")
    return data


def create_app(
    config: Config,
    reducer: Reducer,
    hub: Hub,
    store: Store,
    claude_adapter: Any,
    opencode_adapters: dict[str, Any],
    apply_event: Callable[[dict[str, Any]], bool],
    pins: dict[str, int] | None = None,
    mutes: dict[str, int] | None = None,
) -> web.Application:
    pins = pins if pins is not None else {}
    mutes = mutes if mutes is not None else {}
    app = web.Application(client_max_size=1024 * 1024)
    app["config"] = config

    def require_app(request: web.Request) -> None:
        if not _token_ok(config.app_token, _bearer(request)):
            raise web.HTTPUnauthorized(text="unauthorized")

    def require_hook(request: web.Request) -> None:
        supplied = request.headers.get("X-Agent-Notch-Hook", "") or _bearer(request)
        if not _token_ok(config.hook_token, supplied):
            raise web.HTTPUnauthorized(text="unauthorized")

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({
            "ok": True,
            "schemaVersion": 1,
            "revision": reducer.revision,
            "overall": reducer.overall,
            "sseClients": hub.subscriber_count,
            "sources": {k: v.status for k, v in reducer.sources.items()},
        })

    async def state(request: web.Request) -> web.Response:
        require_app(request)
        return web.json_response(reducer.snapshot())

    async def history(request: web.Request) -> web.Response:
        require_app(request)
        try:
            since = int(request.query.get("since", "0"))
            limit = min(500, max(1, int(request.query.get("limit", "100"))))
        except ValueError:
            raise web.HTTPBadRequest(text="bad since/limit")
        return web.json_response({"data": store.history_since(since, limit)})

    async def events(request: web.Request) -> web.StreamResponse:
        require_app(request)
        resp = web.StreamResponse(status=200, reason="OK", headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        })
        await resp.prepare(request)
        queue: asyncio.Queue = asyncio.Queue(maxsize=1)
        hub.subscribers.add(queue)
        try:
            await resp.write(b"retry: 1000\n\n")
            snap = reducer.snapshot()
            payload = json.dumps(snap, separators=(",", ":"))
            await resp.write(f"id: {snap['revision']}\nevent: snapshot\ndata: {payload}\n\n".encode())
            while True:
                try:
                    snap = await asyncio.wait_for(queue.get(), timeout=12.0)
                    payload = json.dumps(snap, separators=(",", ":"))
                    await resp.write(f"id: {snap['revision']}\nevent: snapshot\ndata: {payload}\n\n".encode())
                except asyncio.TimeoutError:
                    await resp.write(b": heartbeat\n\n")
        except (ConnectionResetError, asyncio.CancelledError, BrokenPipeError):
            pass
        finally:
            hub.subscribers.discard(queue)
        return resp

    async def ack(request: web.Request) -> web.Response:
        require_app(request)
        data = await _read_json(request)
        agent_id = data.get("agentId")
        seq = int(data.get("attentionSeq") or 0)
        targets = [agent_id] if agent_id else list(reducer.agents.keys())
        changed = False
        for aid in targets:
            a = reducer.agents.get(aid)
            if not a:
                continue
            if seq and a.attention_seq != seq:
                continue
            before = (a.attention, a.acked_attention_seq, a.state)
            if reducer.ack(aid, seq):
                store.save_ack(aid, reducer.agents[aid].acked_attention_seq, now_ms())
                changed = True
        if changed:
            hub.notify()
        return web.json_response({"ok": True, "changed": changed, "revision": reducer.revision})

    async def control(request: web.Request) -> web.Response:
        require_app(request)
        data = await _read_json(request)
        agent_id = str(data.get("agentId") or "")
        action = str(data.get("action") or "")
        parts = agent_id.split(":", 2)
        if len(parts) != 3 or parts[0] != "opencode" or parts[1] not in opencode_adapters:
            return web.json_response({"ok": False, "error": "Direct control is available for OpenCode; use Termux for Claude Code"}, status=409)
        adapter = opencode_adapters[parts[1]]
        sid = parts[2]
        if action == "interrupt":
            ok = await adapter.interrupt(sid)
        elif action == "permission":
            decision = str(data.get("decision") or "once")
            ok = await adapter.reply_permission(sid, decision)
        else:
            return web.json_response({"ok": False, "error": "unknown action"}, status=400)
        return web.json_response({"ok": ok, "action": action, "agentId": agent_id}, status=200 if ok else 502)

    async def pin(request: web.Request) -> web.Response:
        require_app(request)
        data = await _read_json(request)
        agent_id = str(data.get("agentId") or "")
        pinned = bool(data.get("pinned", True))
        changed = reducer.set_pinned(agent_id, pinned)
        if changed:
            store.save_pin(agent_id, pinned, now_ms())
            if pinned:
                pins[agent_id] = now_ms()
            else:
                pins.pop(agent_id, None)
            hub.notify()
        return web.json_response({"ok": True, "changed": changed, "pinned": pinned})

    async def mute(request: web.Request) -> web.Response:
        require_app(request)
        data = await _read_json(request)
        agent_id = str(data.get("agentId") or "")
        muted = bool(data.get("muted", True))
        changed = reducer.set_muted(agent_id, muted)
        if changed:
            store.save_mute(agent_id, muted, now_ms())
            if muted:
                mutes[agent_id] = now_ms()
            else:
                mutes.pop(agent_id, None)
            hub.notify()
        return web.json_response({"ok": True, "changed": changed, "muted": muted})

    async def budget(request: web.Request) -> web.Response:
        require_app(request)
        data = await _read_json(request)
        try:
            amount = float(data.get("dailyInr", 0) or 0)
        except (TypeError, ValueError):
            raise web.HTTPBadRequest(text="bad dailyInr")
        amount = max(0.0, round(amount, 2))
        reducer.set_budget(amount)
        store.set_meta("daily_budget_inr", str(amount))
        hub.notify()
        return web.json_response({"ok": True, "dailyInr": amount})

    async def hook(request: web.Request) -> web.Response:
        require_hook(request)
        data = await _read_json(request)
        try:
            events = claude_adapter.handle_hook(data)
        except Exception as exc:  # hooks must never break Claude
            return web.json_response({"ok": False, "error": str(exc)[:200]}, status=202)
        for event in events:
            apply_event(event)
        return web.json_response({"ok": True, "events": len(events)}, status=202)

    app.router.add_get("/health", health)
    app.router.add_get("/state", state)
    app.router.add_get("/events", events)
    app.router.add_get("/history", history)
    app.router.add_post("/ack", ack)
    app.router.add_post("/pin", pin)
    app.router.add_post("/mute", mute)
    app.router.add_post("/budget", budget)
    app.router.add_post("/control", control)
    app.router.add_post("/hooks/claude", hook)
    return app
