from __future__ import annotations

import asyncio
from typing import Any

import pytest

from gateway.hub.agent_hub import AgentHub, CommandFailed, CommandTimeout, DeviceOffline
from gateway.hub.protocol import CLOSE_REPLACED


class FakeConn:
    """Gönderilen komutları kaydeder; isteğe bağlı otomatik yanıtlayıcı."""

    def __init__(self, hub: AgentHub | None = None, serial: str = "", reply: Any = None) -> None:
        self.sent: list[dict[str, Any]] = []
        self.closed: tuple[int, str] | None = None
        self._hub, self._serial, self._reply = hub, serial, reply

    async def send_json(self, data: dict[str, Any]) -> None:
        self.sent.append(data)
        if self._reply is not None and self._hub is not None:
            result = self._reply(data)
            if result is not None:
                asyncio.get_running_loop().call_soon(self._hub.resolve, self._serial, result)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = (code, reason)


def ok_reply(data: dict[str, Any] | None = None):
    return lambda cmd: {"type": "result", "id": cmd["id"], "ok": True, "data": data or {}}


async def test_send_command_roundtrip_returns_data():
    hub = AgentHub()
    conn = FakeConn(hub, "p1", ok_reply({"battery": 80}))
    await hub.attach("p1", conn)
    data = await hub.send_command("p1", "PING")
    assert data == {"battery": 80}
    cmd = conn.sent[0]
    assert cmd["type"] == "cmd" and cmd["action"] == "PING" and cmd["deadline_ms"] > 0
    assert hub.get("p1").pending == {}


async def test_offline_device_raises():
    with pytest.raises(DeviceOffline):
        await AgentHub().send_command("yok", "PING")


async def test_unknown_action_rejected():
    hub = AgentHub()
    await hub.attach("p1", FakeConn())
    with pytest.raises(ValueError):
        await hub.send_command("p1", "RM_RF")


async def test_timeout_raises_and_cleans_pending():
    hub = AgentHub()
    await hub.attach("p1", FakeConn())
    with pytest.raises(CommandTimeout):
        await hub.send_command("p1", "PING", timeout_s=0.05)
    assert hub.get("p1").pending == {}


async def test_agent_error_maps_to_command_failed():
    hub = AgentHub()
    reply = lambda cmd: {"type": "result", "id": cmd["id"], "ok": False, "error": {"code": "adb_unreachable", "message": "x"}}
    await hub.attach("p1", FakeConn(hub, "p1", reply))
    with pytest.raises(CommandFailed) as ei:
        await hub.send_command("p1", "TAP", {"x": 1, "y": 2})
    assert ei.value.code == "adb_unreachable"


async def test_expired_deadline_is_not_sent():
    hub = AgentHub()
    conn = FakeConn()
    await hub.attach("p1", conn)
    with pytest.raises(CommandFailed) as ei:
        await hub.send_command("p1", "TAP", {"x": 1, "y": 1}, deadline_ms=1)
    assert ei.value.code == "deadline_passed"
    assert conn.sent == []


async def test_reattach_closes_old_connection_and_fails_pending():
    hub = AgentHub()
    old = FakeConn()
    await hub.attach("p1", old)
    task = asyncio.create_task(hub.send_command("p1", "PING", timeout_s=5))
    await asyncio.sleep(0.01)
    new = FakeConn()
    await hub.attach("p1", new)
    with pytest.raises(DeviceOffline):
        await task
    assert old.closed is not None and old.closed[0] == CLOSE_REPLACED
    assert hub.get("p1").conn is new


async def test_detach_ignores_stale_connection():
    hub = AgentHub()
    old, new = FakeConn(), FakeConn()
    await hub.attach("p1", old)
    await hub.attach("p1", new)
    assert hub.detach("p1", old) is False
    assert hub.is_online("p1")
    assert hub.detach("p1", new) is True
    assert not hub.is_online("p1")


async def test_late_result_is_ignored():
    hub = AgentHub()
    await hub.attach("p1", FakeConn())
    assert hub.resolve("p1", {"type": "result", "id": "c-unknown", "ok": True}) is False


async def test_stale_detection_and_drop():
    hub = AgentHub()
    conn = FakeConn()
    await hub.attach("p1", conn)
    hub.get("p1").last_seen_monotonic -= 100
    assert hub.stale_serials(45) == ["p1"]
    assert await hub.drop("p1") is True
    assert conn.closed is not None and not hub.is_online("p1")


async def test_touch_updates_battery_and_liveness():
    hub = AgentHub()
    await hub.attach("p1", FakeConn())
    hub.get("p1").last_seen_monotonic -= 100
    hub.touch("p1", battery=42)
    assert hub.get("p1").battery == 42
    assert hub.stale_serials(45) == []


async def test_commands_are_serialized_per_device():
    hub = AgentHub()
    order: list[str] = []

    def reply(cmd):
        order.append(cmd["params"]["n"])
        return {"type": "result", "id": cmd["id"], "ok": True}

    await hub.attach("p1", FakeConn(hub, "p1", reply))
    await asyncio.gather(*(hub.send_command("p1", "TAP", {"x": 0, "y": 0, "n": str(i)}) for i in range(5)))
    assert order == [str(i) for i in range(5)]
