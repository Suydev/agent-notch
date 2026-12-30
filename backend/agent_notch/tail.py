"""Incremental JSONL tailer. Never reads a whole transcript at once."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TailerState:
    dev: int = 0
    ino: int = 0
    offset: int = 0
    mtime_ns: int = 0
    partial: bytes = b""


@dataclass
class FileTailer:
    path: Path
    chunk: int = 256 * 1024
    initial_tail: int = 512 * 1024
    max_line: int = 2 * 1024 * 1024
    state: TailerState = field(default_factory=TailerState)

    def hydrate(self) -> list[str]:
        """Start at the tail of an existing file. Returns complete JSONL lines."""
        try:
            st = self.path.stat()
        except OSError:
            return []
        start = max(0, st.st_size - self.initial_tail)
        try:
            with self.path.open("rb") as fh:
                fh.seek(start)
                data = fh.read()
        except OSError:
            return []
        if start > 0:
            nl = data.find(b"\n")
            data = data[nl + 1:] if nl >= 0 else b""
        self.state = TailerState(dev=st.st_dev, ino=st.st_ino, offset=st.st_size, mtime_ns=st.st_mtime_ns)
        return self._lines(data, initial=True)

    def poll(self) -> list[str]:
        """Return new complete lines since the last poll. Handles truncation/rotation."""
        try:
            st = self.path.stat()
        except OSError:
            return []
        if self.state.ino == 0:
            return self.hydrate()
        if st.st_dev != self.state.dev or st.st_ino != self.state.ino or st.st_size < self.state.offset:
            self.state = TailerState()
            return self.hydrate()
        if st.st_size == self.state.offset and st.st_mtime_ns == self.state.mtime_ns:
            return []
        try:
            with self.path.open("rb") as fh:
                fh.seek(self.state.offset)
                data = fh.read(self.chunk)
        except OSError:
            return []
        if not data:
            return []
        self.state.offset += len(data)
        self.state.mtime_ns = st.st_mtime_ns
        data = self.state.partial + data
        self.state.partial = b""
        return self._lines(data, initial=False)

    def _lines(self, data: bytes, initial: bool) -> list[str]:
        parts = data.split(b"\n")
        if parts and parts[-1] and len(parts[-1]) <= self.max_line:
            self.state.partial = parts.pop()
        elif parts and len(parts[-1]) > self.max_line:
            parts.pop()
        out: list[str] = []
        for raw in parts:
            if not raw.strip() or len(raw) > self.max_line:
                continue
            out.append(raw.decode("utf-8", errors="replace"))
        return out
