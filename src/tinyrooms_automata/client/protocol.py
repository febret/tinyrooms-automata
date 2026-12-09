"""Tinyrooms WebSocket v1 protocol envelopes and command result models."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

PROTOCOL_VERSION = 1
MAX_COMMAND_SIZE = 1024
MAX_CHAT_SIZE = 280


def make_request_id(prefix: str = "cmd") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def encode_command(command: str, request_id: str | None = None) -> tuple[str, dict[str, Any]]:
    req_id = request_id or make_request_id()
    cleaned = command.strip()
    if not cleaned:
        raise ValueError("Command must not be empty.")
    if len(cleaned) > MAX_COMMAND_SIZE:
        cleaned = cleaned[:MAX_COMMAND_SIZE]
    return req_id, {
        "v": PROTOCOL_VERSION,
        "type": "command",
        "request_id": req_id,
        "command": cleaned,
    }


def encode_snapshot_request(
    layout_revision: int | None = None,
    environment_revision: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "v": PROTOCOL_VERSION,
        "type": "snapshot.request",
    }
    if layout_revision is not None:
        payload["layout_revision"] = layout_revision
    if environment_revision is not None:
        payload["environment_revision"] = environment_revision
    return payload


@dataclass(slots=True)
class CommandResult:
    request_id: str
    ok: bool
    code: str | None = None
    message: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    toast: bool = True
    log: bool = True

    @classmethod
    def from_envelope(cls, data: dict[str, Any]) -> CommandResult:
        return cls(
            request_id=str(data.get("request_id", "")),
            ok=bool(data.get("ok", False)),
            code=data.get("code"),
            message=data.get("message"),
            payload=data.get("payload") if isinstance(data.get("payload"), dict) else {},
            events=data.get("events") if isinstance(data.get("events"), list) else [],
            toast=bool(data.get("toast", True)),
            log=bool(data.get("log", True)),
        )
