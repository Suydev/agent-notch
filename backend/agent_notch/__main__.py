"""Entry point: python3 -m agent_notch (run inside Ubuntu proot)."""
from __future__ import annotations

import asyncio
import json
import logging
import signal
import sys

from aiohttp import web

from .claude import ClaudeAdapter
from .config import Config
from .http_api import create_app
from .hub import Hub
from .models import now_ms
from .notify import Notifier
from .opencode import OpenCodeAdapter
from .reducer import Reducer, SIGNIFICANT
from .store import Store

log = logging.getLogger("agent_notch")


async def amain() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = Config.from_env()
    config.state_dir.mkdir(parents=True, exist_ok=True)
    store = Store(config.db_path)
    reducer = Reducer(boot_id=store.get_meta("boot_id") or None)
    store.set_meta("boot_id", reducer.state.boot_id)
    hub = Hub(max_hz=config.snapshot_hz)
    hub.snapshot_provider = reducer.snapshot
    acks = store.load_acks()
    pins = store.load_pins()
    mutes = store.load_mutes()
    try:
        budget = float(store.get_meta("daily_budget_inr", "0") or 0)
    except ValueError:
        budget = 0.0
    reducer.set_usage_state(list(pins.keys()), list(mutes.keys()), budget, store.load_day(reducer.day_key), None)

    def apply_event(event: dict) -> bool:
        changed = reducer.apply(event)
        if changed:
            aid = (event.get("data") or {}).get("agentId")
            if aid and aid in acks:
                reducer.set_ack_from_store(aid, acks[aid])
            if aid and aid in pins:
                reducer.set_pinned(aid, True)
            if aid and aid in mutes:
                reducer.set_muted(aid, True)
            if event.get("type") in SIGNIFICANT and reducer.history:
                last = reducer.history[-1]
                store.add_history(reducer.revision, last["ts"], last["type"], last.get("agentId"),
                                  json.dumps(last.get("data") or {}, separators=(",", ":"))[:4000])
            if event.get("type") in ("usage.add", "usage.set"):
                reducer._roll_day()
                store.save_day(reducer.day_key, {**reducer.day, "byModel": reducer.by_model})
            hub.notify()
        return changed

    claude = ClaudeAdapter(config, reducer, apply_event)
    opencode = OpenCodeAdapter(config, reducer, apply_event, name="ubuntu", service_path=config.opencode_service,
                               mode="ubuntu", include_recent_ms=0)
    termux_opencode = OpenCodeAdapter(config, reducer, apply_event, name="termux", service_path=config.termux_opencode_service,
                                      default_url="http://127.0.0.1:49374", mode="termux", include_recent_ms=120000)
    opencode_adapters = {"ubuntu": opencode, "termux": termux_opencode}
    notifier = Notifier(config, reducer, hub)
    runner = None
    bound_port = 0
    for port in config.ports:
        app = create_app(config, reducer, hub, store, claude, opencode_adapters, apply_event,
                         pins=pins, mutes=mutes)
        candidate = web.AppRunner(app, access_log=None)
        try:
            await candidate.setup()
            site = web.TCPSite(candidate, config.host, port)
            await site.start()
            runner = candidate
            bound_port = port
            break
        except OSError as exc:
            log.warning("port %d unavailable (%s); trying backup port", port, exc)
            try:
                await candidate.cleanup()
            except Exception:
                pass
    if runner is None:
        log.error("no free port among %s", config.ports)
        store.close()
        return
    (config.state_dir / "port").write_text(str(bound_port) + "\n")
    log.info("bridge listening on http://%s:%d (state %s, candidates %s)", config.host, bound_port, config.state_dir, config.ports)

    tasks = [
        asyncio.create_task(hub.flush_loop()),
        asyncio.create_task(notifier.run()),
        asyncio.create_task(claude.run()),
        asyncio.create_task(opencode.run()),
        asyncio.create_task(termux_opencode.run()),
    ]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass
    try:
        await stop.wait()
    finally:
        for t in tasks:
            t.cancel()
        await opencode.close()
        await termux_opencode.close()
        await runner.cleanup()
        store.close()


def main() -> None:
    try:
        asyncio.run(amain())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
