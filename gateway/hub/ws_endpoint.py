"""Ajan WebSocket ucu: WS /agent/v1/connect (protokol v1)."""

from __future__ import annotations

import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from gateway.config import resolve_public_url
from gateway.hub.protocol import (
    CLOSE_AUTH_FAILED,
    CLOSE_UPGRADE_REQUIRED,
    MIN_SUPPORTED_PROTO,
    AgentEvent,
    Heartbeat,
    Hello,
    Pong,
    Result,
    parse_agent_message,
    upgrade_required_message,
    welcome_message,
)
from gateway.security.device_tokens import verify_token
from gateway.storage.db import utc_now_iso

router = APIRouter()


@router.websocket("/agent/v1/connect")
async def agent_connect(ws: WebSocket) -> None:
    cfg = ws.app.state.settings
    hub = ws.app.state.hub
    db = ws.app.state.db

    await ws.accept()

    # 1. El sıkışma (ilk hello_timeout_s sn içinde geçerli Hello)
    try:
        raw_hello = await asyncio.wait_for(ws.receive_json(), timeout=cfg.hello_timeout_s)
        hello = parse_agent_message(raw_hello)
    except (asyncio.TimeoutError, ValidationError, ValueError, WebSocketDisconnect, RuntimeError):
        try:
            await ws.close(code=CLOSE_AUTH_FAILED, reason="hello_invalid")
        except Exception:
            pass
        return

    if not isinstance(hello, Hello):
        await ws.close(code=CLOSE_AUTH_FAILED, reason="hello_required")
        return

    # 2. Protokol sürüm denetimi (E9)
    if hello.proto < MIN_SUPPORTED_PROTO:
        agent_url = f"{resolve_public_url(db, cfg)}/agent/v1/phone_agent.py"
        await ws.send_json(upgrade_required_message(agent_url))
        await ws.close(code=CLOSE_UPGRADE_REQUIRED, reason="upgrade_required")
        return

    # 3. Cihaz eşleme (yalnızca serial, E7) ve token doğrulama (sha256 + compare_digest, E1)
    dev = db.get_device_by_serial(hello.device_serial)
    if dev is None or not verify_token(hello.token, dev["token_hash"]):
        db.add_audit(
            f"agent:{hello.device_serial}",
            "agent.auth_failed",
            device_serial=hello.device_serial,
            ok=False,
            error="invalid_token_or_device",
        )
        await ws.close(code=CLOSE_AUTH_FAILED, reason="auth_failed")
        return

    serial = hello.device_serial
    await hub.attach(
        serial,
        ws,
        model=hello.model,
        agent_version=hello.agent_version,
        battery=hello.battery,
    )
    db.set_device_online(
        serial,
        model=hello.model,
        agent_version=hello.agent_version,
        battery=hello.battery,
    )
    db.add_audit(
        f"agent:{serial}",
        "agent.connect",
        device_serial=serial,
        params={"model": hello.model, "agent_version": hello.agent_version},
    )
    await ws.send_json(welcome_message(utc_now_iso(), cfg.ping_interval_s))

    # 4. Mesaj döngüsü
    try:
        while True:
            raw = await ws.receive_json()
            try:
                msg = parse_agent_message(raw)
            except (ValidationError, ValueError):
                continue

            if isinstance(msg, Pong):
                hub.touch(serial)
                db.touch_device(serial)
            elif isinstance(msg, Heartbeat):
                hub.touch(serial, battery=msg.battery)
                db.touch_device(serial, battery=msg.battery)
            elif isinstance(msg, Result):
                hub.resolve(serial, raw)
            elif isinstance(msg, AgentEvent):
                hub.touch(serial)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        if hub.detach(serial, ws, reason="disconnected"):
            db.set_device_offline(serial)
            db.add_audit(f"agent:{serial}", "agent.disconnect", device_serial=serial)
