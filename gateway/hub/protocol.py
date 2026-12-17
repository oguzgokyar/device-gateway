"""Ajan protokolü v1 mesaj şemaları (bkz. docs/PROTOCOL.md)."""

from __future__ import annotations

from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field, TypeAdapter

PROTO_VERSION = 1
MIN_SUPPORTED_PROTO = 1

# WebSocket kapanış kodları
CLOSE_AUTH_FAILED = 4401
CLOSE_REPLACED = 4409
CLOSE_UPGRADE_REQUIRED = 4426

ACTIONS = frozenset(
    {
        "PING", "WAKE", "LAUNCH_APP", "LAUNCH_MT5", "TAP", "SWIPE", "LONG_PRESS", "TYPE",
        "CLEAR_AND_TYPE", "DISMISS_KEYBOARD", "KEYEVENT", "KEY_BACK", "KEY_HOME", "SCREENCAP", "BATCH",
    }
)


class Hello(BaseModel):
    type: Literal["hello"]
    proto: int
    device_serial: str = Field(min_length=1, max_length=64)
    token: str = Field(min_length=16, max_length=256)
    agent_version: str = "0.0.0"
    model: str = "Android"
    battery: Optional[int] = None


class Pong(BaseModel):
    type: Literal["pong"]
    t: int


class Heartbeat(BaseModel):
    type: Literal["heartbeat"]
    battery: Optional[int] = None
    charging: Optional[bool] = None


class ResultError(BaseModel):
    code: str
    message: str = ""


class Result(BaseModel):
    type: Literal["result"]
    id: str
    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: Optional[ResultError] = None
    duration_ms: Optional[int] = None


class AgentEvent(BaseModel):
    type: Literal["event"]
    name: str
    data: dict[str, Any] = Field(default_factory=dict)


AgentMessage = Annotated[Union[Hello, Pong, Heartbeat, Result, AgentEvent], Field(discriminator="type")]
_agent_adapter: TypeAdapter[AgentMessage] = TypeAdapter(AgentMessage)


def parse_agent_message(raw: dict[str, Any]) -> AgentMessage:
    """Ajan mesajını doğrular; geçersizse pydantic.ValidationError fırlatır."""
    return _agent_adapter.validate_python(raw)


def cmd_message(cmd_id: str, action: str, params: dict[str, Any], deadline_ms: int) -> dict[str, Any]:
    if action not in ACTIONS:
        raise ValueError(f"bilinmeyen action: {action}")
    return {"type": "cmd", "id": cmd_id, "action": action, "params": params, "deadline_ms": deadline_ms}


def welcome_message(server_time_iso: str, ping_interval_s: float) -> dict[str, Any]:
    return {"type": "welcome", "proto": PROTO_VERSION, "server_time": server_time_iso, "ping_interval_s": ping_interval_s}


def ping_message(t_ms: int) -> dict[str, Any]:
    return {"type": "ping", "t": t_ms}


def upgrade_required_message(agent_url: str) -> dict[str, Any]:
    return {"type": "upgrade_required", "min_proto": MIN_SUPPORTED_PROTO, "agent_url": agent_url}
