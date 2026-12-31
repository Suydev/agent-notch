"""Shared data shapes for Agent Notch's bridge (schemaVersion 1)."""
from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1


def now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class Agent:
    id: str
    source: str                      # "claude" | "opencode"
    session_id: str
    parent_id: str | None = None
    name: str = ""
    project: str = ""
    role: str = "main"               # "main" | "subagent"
    model: str = ""
    model_provider: str = ""
    state: str = "working"           # working|thinking|tool|waiting|done|error|idle|warning
    attention: str = "none"          # none|blocked|soft|error
    attention_seq: int = 0
    acked_attention_seq: int = 0
    headline: str = ""
    thinking: str = ""
    activity: dict[str, Any] = field(default_factory=lambda: {"kind": "thinking", "tool": "", "preview": ""})
    current_command: str = ""
    current_tool: str = ""
    last_message: str = ""
    usage: dict[str, Any] = field(default_factory=lambda: {
        "inputTokens": 0, "outputTokens": 0, "cacheReadTokens": 0,
        "cacheWriteTokens": 0, "costInr": 0.0, "estimated": False,
    })
    pinned: bool = False
    muted: bool = False
    user_prompt: str = ""
    cwd: str = ""
    launch: dict[str, Any] = field(default_factory=dict)  # {source, sessionId, cwd, resumeCommand}
    started_at: int = field(default_factory=now_ms)
    updated_at: int = field(default_factory=now_ms)
    completed_at: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "sessionId": self.session_id,
            "parentId": self.parent_id,
            "name": self.name,
            "project": self.project,
            "role": self.role,
            "model": self.model,
            "modelProvider": self.model_provider,
            "state": self.state,
            "attention": self.attention,
            "attentionSeq": self.attention_seq,
            "ackedAttentionSeq": self.acked_attention_seq,
            "headline": self.headline,
            "thinking": self.thinking,
            "activity": self.activity,
            "currentCommand": self.current_command,
            "currentTool": self.current_tool,
            "lastMessage": self.last_message,
            "lastPrompt": self.user_prompt,
            "usage": self.usage,
            "pinned": self.pinned,
            "muted": self.muted,
            "userPrompt": self.user_prompt,
            "cwd": self.cwd,
            "launch": self.launch,
            "startedAt": self.started_at,
            "updatedAt": self.updated_at,
            "completedAt": self.completed_at,
        }


@dataclass
class SourceHealth:
    status: str = "ok"               # ok|degraded|offline|connected
    last_event_at: int | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "lastEventAt": self.last_event_at, "detail": self.detail}


@dataclass
class BridgeState:
    boot_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    revision: int = 0
    generated_at: int = field(default_factory=now_ms)
    overall: str = "green"
    counts: dict[str, int] = field(default_factory=dict)
    sources: dict[str, SourceHealth] = field(default_factory=dict)
    agents: list[Agent] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    budget: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": SCHEMA_VERSION,
            "bootId": self.boot_id,
            "revision": self.revision,
            "generatedAt": self.generated_at,
            "overall": self.overall,
            "counts": self.counts,
            "sources": {k: v.to_dict() for k, v in self.sources.items()},
            "agents": [a.to_dict() for a in self.agents],
            "usage": self.usage,
            "budget": self.budget,
        }
