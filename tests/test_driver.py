from __future__ import annotations

import asyncio
import base64
from typing import Any

import pytest

from gateway.devices.audit import redact_params
from gateway.devices.driver import DeviceDriver, SyncDeviceDriver
from gateway.hub.agent_hub import AgentHub
from gateway.storage.db import Database


class AutoConn:
    def __init__(self, hub: AgentHub, serial: str) -> None:
        self.hub = hub
        self.serial = serial
        self.sent: list[dict[str, Any]] = []

    async def send_json(self, data: dict[str, Any]) -> None:
        self.sent.append(data)
        if data.get("action") == "SCREENCAP":
            payload = {"image_b64": base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode(), "format": "png"}
        else:
            payload = {"echo": data.get("action")}
        asyncio.get_running_loop().call_soon(
            self.hub.resolve,
            self.serial,
            {"type": "result", "id": data["id"], "ok": True, "data": payload},
        )

    async def close(self, code: int = 1000, reason: str = "") -> None:
        pass


def test_redact_params_masks_secrets():
    out = redact_params({"x": 1, "token": "abc", "nested": {"api_key": "xyz", "ok": True}})
    assert out == {"x": 1, "token": "***", "nested": {"api_key": "***", "ok": True}}


async def test_driver_records_audit_and_clamps_coords():
    db = Database(":memory:")
    hub = AgentHub()
    try:
        conn = AutoConn(hub, "p1")
        await hub.attach("p1", conn)
        drv = DeviceDriver(hub, db, "p1", actor="admin", screen_width=720, screen_height=1560)

        await drv.tap(9999, -5)
        assert conn.sent[0]["params"] == {"x": 719, "y": 0, "dwell_ms": 100}

        png = await drv.screencap_bytes()
        assert png.startswith(b"\x89PNG")

        events = db.list_audit(device_serial="p1")
        assert len(events) == 2
        assert events[0]["action"] == "cmd.SCREENCAP"
        assert events[1]["action"] == "cmd.TAP"
    finally:
        db.close()


async def test_sync_driver_blocks_event_loop_call_and_works_in_thread():
    hub = AgentHub()
    await hub.attach("p1", AutoConn(hub, "p1"))
    loop = asyncio.get_running_loop()
    sync_drv = SyncDeviceDriver(DeviceDriver(hub, None, "p1"), loop)

    # Olay döngüsünde doğrudan çağrı kilitlenmeyi önlemek için hata fırlatmalı
    with pytest.raises(RuntimeError):
        sync_drv.tap(10, 20)

    # Worker thread içinden sorunsuz çalışmalı
    res = await asyncio.to_thread(sync_drv.tap, 10, 20)
    assert res == {"echo": "TAP"}
