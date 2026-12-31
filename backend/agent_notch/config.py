"""Runtime configuration and token files."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


def _token(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        value = path.read_text().strip()
        if value:
            return value
    value = secrets.token_urlsafe(32)
    path.write_text(value + "\n")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return value


BACKUP_PORTS = (49376, 49377, 49378, 49379)


@dataclass
class Config:
    # 0.0.0.0 so the app (and other devices on the LAN with the token) can reach the bridge.
    host: str = "0.0.0.0"
    port: int = 49376
    state_dir: Path = Path("/root/.local/state/agent-notch")
    opencode_service: Path = Path("/root/.local/state/opencode/service.json")
    termux_opencode_service: Path = Path("/data/data/com.termux/files/home/.config/opencode/service.json")
    claude_dir: Path = Path("/root/.claude")
    projects_dir: Path = Path("/root/.claude/projects")
    termux_notify: Path = Path("/data/data/com.termux/files/usr/bin/termux-notification")
    recent_ms: int = 24 * 60 * 60 * 1000
    reconcile_seconds: float = 7.0
    tail_poll_seconds: float = 0.25
    registry_poll_seconds: float = 1.0
    snapshot_hz: float = 5.0
    notification_grace_seconds: float = 10.0
    disable_notifications: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        state = Path(os.environ.get("AGENT_NOTCH_STATE_DIR", "/root/.local/state/agent-notch"))
        return cls(
            host=os.environ.get("AGENT_NOTCH_HOST", "0.0.0.0"),
            port=int(os.environ.get("AGENT_NOTCH_PORT", "49376")),
            state_dir=state,
            opencode_service=Path(os.environ.get("AGENT_NOTCH_OPENCODE_SERVICE", "/root/.local/state/opencode/service.json")),
            termux_opencode_service=Path(os.environ.get("AGENT_NOTCH_TERMUX_OPENCODE_SERVICE", "/data/data/com.termux/files/home/.config/opencode/service.json")),
            claude_dir=Path(os.environ.get("AGENT_NOTCH_CLAUDE_DIR", "/root/.claude")),
            projects_dir=Path(os.environ.get("AGENT_NOTCH_PROJECTS_DIR", "/root/.claude/projects")),
            termux_notify=Path(os.environ.get("AGENT_NOTCH_TERMUX_NOTIFY", "/data/data/com.termux/files/usr/bin/termux-notification")),
            disable_notifications=os.environ.get("AGENT_NOTCH_NO_NOTIFY", "") == "1",
        )

    @property
    def ports(self) -> list[int]:
        """Primary port first, then backup ports; 4 candidates total."""
        return list(dict.fromkeys([self.port, *BACKUP_PORTS]))[:4]

    @property
    def app_token(self) -> str:
        return _token(self.state_dir / "app_token")

    @property
    def hook_token(self) -> str:
        return _token(self.state_dir / "hook_token")

    @property
    def db_path(self) -> Path:
        return self.state_dir / "state.db"
