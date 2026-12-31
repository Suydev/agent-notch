#!/usr/bin/env python3
"""Minimal MCP stdio -> Monid Streamable HTTP bridge (stdlib only).

Reads JSON-RPC lines from stdin, forwards to https://mcp.monid.ai/v1 using the
existing Claude Code OAuth token, and writes JSON-RPC responses to stdout.
Works from Termux and Ubuntu; never prints the token.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MCP_URL = "https://mcp.monid.ai/v1"
TOKEN_ENDPOINT = "https://clerk.app.monid.ai/oauth/token"
CANDIDATES = [
    Path(os.environ.get("AGENT_NOTCH_MONID_CREDENTIALS", "")) if os.environ.get("AGENT_NOTCH_MONID_CREDENTIALS") else None,
    Path("/root/.claude/.credentials.json"),
    Path("/data/data/com.termux/files/usr/var/lib/proot-distro/containers/ubuntu/rootfs/root/.claude/.credentials.json"),
]


def credentials_path() -> Path:
    for p in CANDIDATES:
        if p and p.exists():
            return p
    raise SystemExit("monid proxy: Claude credentials not found")


def refresh(entry: dict) -> dict:
    data = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": entry["refreshToken"],
        "client_id": entry["clientId"],
    }).encode()
    req = urllib.request.Request(TOKEN_ENDPOINT, data=data, headers={
        "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=25) as resp:
        payload = json.loads(resp.read())
    entry["accessToken"] = payload["access_token"]
    if payload.get("refresh_token"):
        entry["refreshToken"] = payload["refresh_token"]
    if payload.get("expires_in"):
        entry["expiresAt"] = int(time.time() * 1000) + int(payload["expires_in"]) * 1000
    return entry


def token() -> str:
    path = credentials_path()
    creds = json.loads(path.read_text())
    for key, entry in (creds.get("mcpOAuth") or {}).items():
        if key.startswith("monid|") and isinstance(entry, dict):
            if not entry.get("accessToken") or int(entry.get("expiresAt") or 0) <= int(time.time() * 1000) + 60_000:
                entry = refresh(entry)
                creds["mcpOAuth"][key] = entry
                try:
                    tmp = path.with_name(path.name + ".tmp-monid-proxy")
                    tmp.write_text(json.dumps(creds, indent=2))
                    os.chmod(tmp, 0o600)
                    os.replace(tmp, path)
                except OSError:
                    pass
            return entry["accessToken"]
    raise RuntimeError("monid OAuth entry not found")


def rpc(payload: dict) -> dict | None:
    body = json.dumps(payload, separators=(",", ":")).encode()
    req = urllib.request.Request(MCP_URL, data=body, headers={
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": "Bearer " + token(),
    })
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        return {"jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32000, "message": f"Monid HTTP {exc.code}: {detail}"}}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32000, "message": f"Monid request failed: {exc}"}}
    for line in raw.splitlines():
        if line.startswith("data:"):
            data = line[5:].strip()
            if not data or data == "[DONE]":
                continue
            try:
                msg = json.loads(data)
            except Exception:
                continue
            if isinstance(msg, dict) and (msg.get("id") == payload.get("id") or "error" in msg or "result" in msg):
                return msg
    try:
        return json.loads(raw)
    except Exception:
        return {"jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32000, "message": "Monid returned no JSON-RPC response"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except Exception:
            continue
        if "id" not in payload:
            # notification (initialized/cancelled): nothing to return
            continue
        try:
            response = rpc(payload)
        except SystemExit as exc:
            response = {"jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32000, "message": str(exc)}}
        except Exception as exc:
            response = {"jsonrpc": "2.0", "id": payload.get("id"), "error": {"code": -32000, "message": str(exc)}}
        if response is not None:
            sys.stdout.write(json.dumps(response, separators=(",", ":")) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
