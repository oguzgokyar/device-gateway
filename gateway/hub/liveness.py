"""Tek izinli arka plan döngüsü: ajan canlılık (ping/pong) ve sessiz bağlantı temizliği (E2)."""

from __future__ import annotations

import asyncio
import time
from typing import Callable, Optional

from gateway.hub.agent_hub import AgentHub
from gateway.hub.protocol import ping_message
from gateway.storage.db import Database


async def run_liveness_once(
    hub: AgentHub,
    db: Database,
    liveness_timeout_s: float,
    on_tick: Optional[Callable[[], None]] = None,
) -> list[str]:
    """Sessiz ajanları düşürür, kalanlara ping yollar. Düşürülen serial listesini döner."""
    dropped: list[str] = []

    for serial in hub.stale_serials(liveness_timeout_s):
        if await hub.drop(serial, reason="device_lost"):
            db.set_device_offline(serial)
            db.add_audit(
                "system:liveness",
                "agent.device_lost",
                device_serial=serial,
                ok=False,
                error="device_lost",
            )
            dropped.append(serial)

    now_ms = int(time.time() * 1000)
    ping_payload = ping_message(now_ms)
    for info in list(hub.list_agents()):
        serial = info["serial"]
        agent = hub.get(serial)
        if agent is None:
            continue
        try:
            await agent.conn.send_json(ping_payload)
        except Exception:
            if await hub.drop(serial, reason="device_lost"):
                db.set_device_offline(serial)
                db.add_audit(
                    "system:liveness",
                    "agent.device_lost",
                    device_serial=serial,
                    ok=False,
                    error="ping_send_failed",
                )
                dropped.append(serial)

    if on_tick is not None:
        try:
            on_tick()
        except Exception:
            pass

    return dropped


async def liveness_loop(
    hub: AgentHub,
    db: Database,
    *,
    ping_interval_s: float = 20.0,
    liveness_timeout_s: float = 45.0,
    on_tick: Optional[Callable[[], None]] = None,
) -> None:
    try:
        while True:
            await asyncio.sleep(ping_interval_s)
            await run_liveness_once(hub, db, liveness_timeout_s, on_tick=on_tick)
    except asyncio.CancelledError:
        return
