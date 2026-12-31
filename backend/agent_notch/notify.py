"""Fallback Termux:API notifications when the Android app is not connected."""
from __future__ import annotations

import asyncio
import hashlib
import time
from pathlib import Path

from .config import Config
from .hub import Hub
from .reducer import Reducer


class Notifier:
    def __init__(self, config: Config, reducer: Reducer, hub: Hub):
        self.config = config
        self.reducer = reducer
        self.hub = hub
        self.seen: set[tuple[str, int, str]] = set()
        self.primed = False
        self.app_last_seen: float = 0.0

    def _notify_id(self, agent_id: str) -> str:
        return str(8000 + int(hashlib.sha1(agent_id.encode()).hexdigest()[:4], 16) % 1000)

    async def _send(self, agent_id: str, title: str, content: str, urgent: bool) -> None:
        binary = self.config.termux_notify
        if not binary.exists():
            return
        args = [str(binary), "--id", self._notify_id(agent_id), "--title", title, "--content", content[:180]]
        if urgent:
            args += ["--priority", "high", "--vibrate", "250,150,250"]
        else:
            args += ["--priority", "default"]
        try:
            proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            await asyncio.wait_for(proc.wait(), timeout=3.0)
        except Exception:
            pass

    async def run(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            if self.config.disable_notifications:
                continue
            now = time.monotonic()
            if self.hub.subscriber_count > 0:
                self.app_last_seen = now
                # App is connected: it owns notifications. Mark current attention as seen.
                for a in self.reducer.agents.values():
                    if a.attention in ("blocked", "error", "soft"):
                        self.seen.add((a.id, a.attention_seq, a.attention))
                self.primed = True
                continue
            if now - self.app_last_seen < self.config.notification_grace_seconds and self.primed:
                continue
            for a in self.reducer.agents.values():
                if a.attention not in ("blocked", "error", "soft") or a.muted:
                    continue
                key = (a.id, a.attention_seq, a.attention)
                if key in self.seen:
                    continue
                self.seen.add(key)
                if not self.primed:
                    continue  # do not alert for pre-existing state on bridge startup
                name = a.name or a.session_id[:8]
                if a.attention == "blocked":
                    await self._send(a.id, "Agent needs you", f"{name}: {a.headline or 'Waiting for approval'}", True)
                elif a.attention == "error":
                    await self._send(a.id, "Agent error", f"{name}: {a.headline or 'Error'}", True)
                else:
                    await self._send(a.id, "Agent finished", f"{name}: {a.headline or 'Turn complete'}", False)
            self.primed = True
