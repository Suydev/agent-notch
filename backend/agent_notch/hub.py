"""Snapshot hub: coalesces updates and fans out latest-wins snapshots to SSE clients."""
from __future__ import annotations

import asyncio
from typing import Any


class Hub:
    def __init__(self, max_hz: float = 5.0):
        self.min_interval = 1.0 / max(1.0, max_hz)
        self.subscribers: set[asyncio.Queue] = set()
        self.wake = asyncio.Event()
        self.last_revision = -1
        self.snapshot_provider = None

    @property
    def subscriber_count(self) -> int:
        return len(self.subscribers)

    def notify(self) -> None:
        self.wake.set()

    def broadcast(self, snapshot: dict[str, Any]) -> None:
        for q in list(self.subscribers):
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(snapshot)
            except Exception:
                self.subscribers.discard(q)

    async def flush_loop(self) -> None:
        while True:
            await self.wake.wait()
            self.wake.clear()
            await asyncio.sleep(0.04)
            if self.snapshot_provider is None:
                continue
            snap = self.snapshot_provider()
            if snap["revision"] != self.last_revision or self.subscribers:
                self.last_revision = snap["revision"]
                self.broadcast(snap)
            # If events arrived during the coalescing window, flush once more after min interval.
            await asyncio.sleep(self.min_interval)
            if self.snapshot_provider is not None:
                snap2 = self.snapshot_provider()
                if snap2["revision"] != self.last_revision:
                    self.last_revision = snap2["revision"]
                    self.broadcast(snap2)
