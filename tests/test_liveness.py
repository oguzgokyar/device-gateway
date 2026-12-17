from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from gateway.config import Settings
from gateway.hub.agent_hub import AgentHub, DeviceOffline
from gateway.hub.liveness import run_liveness_once
from gateway.main import create_app
from gateway.security.device_tokens import new_token
from gateway.storage.db import Database


class DummyConn:
    def __init__(self, fail_send: bool = False) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: tuple[int, str] | None = None
        self.fail_send = fail_send

    async def send_json(self, data: dict[str, Any]) -> None:
        if self.fail_send:
            raise RuntimeError("broken pipe")
        self.sent.append(data)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


async def test_liveness_pings_healthy_and_drops_stale():
    db = Database(":memory:")
    hub = AgentHub()
    try:
        _, h = new_token()
        db.create_device("alive", h)
        db.create_device("stale", h)
        db.set_device_online("alive")
        db.set_device_online("stale")

        alive_conn, stale_conn = DummyConn(), DummyConn()
        await hub.attach("alive", alive_conn)
        await hub.attach("stale", stale_conn)
        hub.get("stale").last_seen_monotonic -= 60.0

        # Bekleyen komut da device_lost ile düşmeli
        pending_cmd = asyncio.create_task(hub.send_command("stale", "PING", timeout_s=5))
        await asyncio.sleep(0.01)

        dropped = await run_liveness_once(hub, db, liveness_timeout_s=45.0)
        assert dropped == ["stale"]
        assert not hub.is_online("stale")
        assert db.get_device_by_serial("stale")["status"] == "offline"
        assert stale_conn.closed is not None

        with pytest.raises(DeviceOffline):
            await pending_cmd

        # Sağlıklı cihaza ping gitmiş olmalı
        assert hub.is_online("alive")
        assert len(alive_conn.sent) == 1
        assert alive_conn.sent[0]["type"] == "ping"
        assert isinstance(alive_conn.sent[0]["t"], int)
    finally:
        db.close()


async def test_liveness_drops_agent_on_send_error():
    db = Database(":memory:")
    hub = AgentHub()
    try:
        _, h = new_token()
        db.create_device("broken", h)
        db.set_device_online("broken")
        await hub.attach("broken", DummyConn(fail_send=True))

        dropped = await run_liveness_once(hub, db, liveness_timeout_s=45.0)
        assert dropped == ["broken"]
        assert not hub.is_online("broken")
        assert db.get_device_by_serial("broken")["status"] == "offline"
    finally:
        db.close()


def test_liveness_loop_drops_silent_ws_client(tmp_path: Path):
    cfg = Settings(
        data_dir=str(tmp_path),
        ping_interval_s=0.05,
        liveness_timeout_s=0.12,
        hello_timeout_s=1.0,
    )
    app = create_app(cfg)
    plain, token_hash = new_token()
    app.state.db.create_device("silent_dev", token_hash)

    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json({"type": "hello", "proto": 1, "device_serial": "silent_dev", "token": plain})
            assert ws.receive_json()["type"] == "welcome"

            # Pong göndermeden pingleri okuyup zaman aşımına düşmesini bekle
            got_ping = False
            with pytest.raises(WebSocketDisconnect):
                for _ in range(10):
                    msg = ws.receive_json()
                    if msg.get("type") == "ping":
                        got_ping = True
            assert got_ping is True

        assert not app.state.hub.is_online("silent_dev")
        assert app.state.db.get_device_by_serial("silent_dev")["status"] == "offline"
