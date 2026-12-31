"""Small SQLite store for acks, tail offsets, and history. No reasoning text stored."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS acks (agent_id TEXT PRIMARY KEY, attention_seq INTEGER NOT NULL, acked_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS offsets (
  path TEXT PRIMARY KEY, dev INTEGER, ino INTEGER, offset INTEGER,
  size INTEGER, mtime_ns INTEGER, session_id TEXT
);
CREATE TABLE IF NOT EXISTS history (
  revision INTEGER PRIMARY KEY, ts INTEGER, type TEXT, agent_id TEXT, payload_json TEXT
);
CREATE TABLE IF NOT EXISTS pins (agent_id TEXT PRIMARY KEY, pinned_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS mutes (agent_id TEXT PRIMARY KEY, muted_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS daily_usage (day TEXT PRIMARY KEY, payload_json TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.path.parent.chmod(0o700)
        except OSError:
            pass
        self.db = sqlite3.connect(str(self.path))
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.commit()
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def get_meta(self, key: str, default: str = "") -> str:
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
        self.db.commit()

    def load_acks(self) -> dict[str, int]:
        return {r[0]: int(r[1]) for r in self.db.execute("SELECT agent_id, attention_seq FROM acks")}

    def save_ack(self, agent_id: str, attention_seq: int, at: int) -> None:
        self.db.execute(
            "INSERT INTO acks(agent_id,attention_seq,acked_at) VALUES(?,?,?) "
            "ON CONFLICT(agent_id) DO UPDATE SET attention_seq=excluded.attention_seq, acked_at=excluded.acked_at "
            "WHERE excluded.attention_seq > acks.attention_seq",
            (agent_id, attention_seq, at),
        )
        self.db.commit()

    def load_pins(self) -> dict[str, int]:
        return {r[0]: int(r[1]) for r in self.db.execute("SELECT agent_id, pinned_at FROM pins")}

    def save_pin(self, agent_id: str, pinned: bool, at: int) -> None:
        if pinned:
            self.db.execute("INSERT INTO pins(agent_id,pinned_at) VALUES(?,?) ON CONFLICT(agent_id) DO UPDATE SET pinned_at=excluded.pinned_at", (agent_id, at))
        else:
            self.db.execute("DELETE FROM pins WHERE agent_id=?", (agent_id,))
        self.db.commit()

    def load_mutes(self) -> dict[str, int]:
        return {r[0]: int(r[1]) for r in self.db.execute("SELECT agent_id, muted_at FROM mutes")}

    def save_mute(self, agent_id: str, muted: bool, at: int) -> None:
        if muted:
            self.db.execute("INSERT INTO mutes(agent_id,muted_at) VALUES(?,?) ON CONFLICT(agent_id) DO UPDATE SET muted_at=excluded.muted_at", (agent_id, at))
        else:
            self.db.execute("DELETE FROM mutes WHERE agent_id=?", (agent_id,))
        self.db.commit()

    def save_day(self, day: str, payload: dict[str, Any]) -> None:
        import json
        self.db.execute("INSERT INTO daily_usage(day,payload_json) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET payload_json=excluded.payload_json",
                        (day, json.dumps(payload, separators=(",", ":"))))
        self.db.execute("DELETE FROM daily_usage WHERE day < ?", (day,))
        self.db.commit()

    def load_day(self, day: str) -> dict[str, Any] | None:
        import json
        row = self.db.execute("SELECT payload_json FROM daily_usage WHERE day=?", (day,)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0])
        except Exception:
            return None

    def load_offsets(self) -> dict[str, dict[str, Any]]:
        cols = ["path", "dev", "ino", "offset", "size", "mtime_ns", "session_id"]
        return {r[0]: dict(zip(cols, r)) for r in self.db.execute("SELECT * FROM offsets")}

    def save_offset(self, path: str, dev: int, ino: int, offset: int, size: int, mtime_ns: int, session_id: str = "") -> None:
        self.db.execute(
            "INSERT INTO offsets(path,dev,ino,offset,size,mtime_ns,session_id) VALUES(?,?,?,?,?,?,?) "
            "ON CONFLICT(path) DO UPDATE SET dev=excluded.dev, ino=excluded.ino, offset=excluded.offset, "
            "size=excluded.size, mtime_ns=excluded.mtime_ns, session_id=excluded.session_id",
            (path, dev, ino, offset, size, mtime_ns, session_id),
        )
        self.db.commit()

    def add_history(self, revision: int, ts: int, etype: str, agent_id: str | None, payload_json: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO history(revision,ts,type,agent_id,payload_json) VALUES(?,?,?,?,?)",
                        (revision, ts, etype, agent_id, payload_json))
        self.db.execute("DELETE FROM history WHERE revision < (SELECT COALESCE(MAX(revision),0) - 500 FROM history)")
        self.db.commit()

    def history_since(self, revision: int, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT revision, ts, type, agent_id, payload_json FROM history WHERE revision > ? ORDER BY revision ASC LIMIT ?",
            (revision, limit),
        )
        return [{"revision": r[0], "ts": r[1], "type": r[2], "agentId": r[3], "payload": r[4]} for r in rows]

    def close(self) -> None:
        try:
            self.db.close()
        except Exception:
            pass
