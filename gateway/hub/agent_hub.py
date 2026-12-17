"""AgentHub — bağlı telefon ajanları ve istek/yanıt RPC.

Lot `src/api/agent_hub.py` temel alındı; eklenenler:
- E2 canlılık: `last_seen_monotonic`, `stale_serials()`; sessiz bağlantı `drop()` ile düşürülür.
- E3 yeniden bağlanma: aynı serial tekrar `attach` olursa eski bağlantı kapatılır, bekleyen istekler hata ile biter.
- E4 son geçerlilik: her komut `deadline_ms` taşır; süre geçmişse gönderilmez.
- Komutlar cihaz başına sırayla (asyncio.Lock) gönderilir.

Taşıma soyutlanmıştır (`AgentConnection` protokolü) → testler gerçek WebSocket olmadan çalışır.
"""

from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from gateway.hub.protocol import CLOSE_REPLACED, cmd_message


class AgentConnection(Protocol):
    async def send_json(self, data: dict[str, Any]) -> None: ...
    async def close(self, code: int = 1000, reason: str = "") -> None: ...


class DeviceOffline(RuntimeError):
    """Cihaz bağlı değil veya bağlantı komut sırasında koptu."""


class CommandTimeout(TimeoutError):
    """Ajan süre içinde yanıt vermedi."""


class CommandFailed(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message


def _now_ms() -> int:
    return int(time.time() * 1000)


@dataclass
class ConnectedAgent:
    serial: str
    conn: AgentConnection
    model: str = "Android"
    agent_version: str = "0.0.0"
    battery: Optional[int] = None
    connected_at_ms: int = field(default_factory=_now_ms)
    last_seen_monotonic: float = field(default_factory=time.monotonic)
    pending: dict[str, asyncio.Future] = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class AgentHub:
    def __init__(self, command_timeout_s: float = 20.0) -> None:
        self._agents: dict[str, ConnectedAgent] = {}
        self._command_timeout_s = command_timeout_s

    # ---- durum ----
    def is_online(self, serial: str) -> bool:
        return serial in self._agents

    def get(self, serial: str) -> Optional[ConnectedAgent]:
        return self._agents.get(serial)

    def list_agents(self) -> list[dict[str, Any]]:
        now = time.monotonic()
        return [
            {
                "serial": a.serial,
                "model": a.model,
                "agent_version": a.agent_version,
                "battery": a.battery,
                "connected_at_ms": a.connected_at_ms,
                "idle_s": round(now - a.last_seen_monotonic, 1),
                "pending": len(a.pending),
            }
            for a in self._agents.values()
        ]

    # ---- bağlantı yaşam döngüsü ----
    async def attach(
        self,
        serial: str,
        conn: AgentConnection,
        *,
        model: str = "Android",
        agent_version: str = "0.0.0",
        battery: Optional[int] = None,
    ) -> ConnectedAgent:
        old = self._agents.get(serial)
        if old is not None and old.conn is not conn:
            self._fail_pending(old, DeviceOffline(f"{serial}: yeni bağlantı ile değiştirildi"))
            try:
                await old.conn.close(code=CLOSE_REPLACED, reason="replaced")
            except Exception:
                pass
        agent = ConnectedAgent(serial=serial, conn=conn, model=model, agent_version=agent_version, battery=battery)
        self._agents[serial] = agent
        return agent

    def detach(self, serial: str, conn: AgentConnection, reason: str = "disconnected") -> bool:
        """Yalnız hâlâ aynı bağlantıysa kaldırır (yeni bağlantıyı yanlışlıkla silmez)."""
        agent = self._agents.get(serial)
        if agent is None or agent.conn is not conn:
            return False
        del self._agents[serial]
        self._fail_pending(agent, DeviceOffline(f"{serial}: {reason}"))
        return True

    async def drop(self, serial: str, reason: str = "device_lost", code: int = 1001) -> bool:
        agent = self._agents.get(serial)
        if agent is None:
            return False
        self.detach(serial, agent.conn, reason)
        try:
            await agent.conn.close(code=code, reason=reason)
        except Exception:
            pass
        return True

    def stale_serials(self, timeout_s: float) -> list[str]:
        now = time.monotonic()
        return [s for s, a in self._agents.items() if now - a.last_seen_monotonic > timeout_s]

    # ---- gelen mesajlar ----
    def touch(self, serial: str, *, battery: Optional[int] = None) -> None:
        agent = self._agents.get(serial)
        if agent is None:
            return
        agent.last_seen_monotonic = time.monotonic()
        if battery is not None:
            agent.battery = int(battery)

    def resolve(self, serial: str, result: dict[str, Any]) -> bool:
        """`type:result` mesajını bekleyen isteğe bağlar. Bilinmeyen id → False (geç yanıt yok sayılır)."""
        agent = self._agents.get(serial)
        if agent is None:
            return False
        agent.last_seen_monotonic = time.monotonic()
        fut = agent.pending.pop(str(result.get("id", "")), None)
        if fut is None or fut.done():
            return False
        fut.set_result(result)
        return True

    # ---- komut gönderme ----
    async def send_command(
        self,
        serial: str,
        action: str,
        params: Optional[dict[str, Any]] = None,
        *,
        timeout_s: Optional[float] = None,
        deadline_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        """Komutu gönderir, `result.data` döner. Hata: DeviceOffline / CommandTimeout / CommandFailed."""
        agent = self._agents.get(serial)
        if agent is None:
            raise DeviceOffline(f"Cihaz çevrimdışı: {serial}")
        timeout = self._command_timeout_s if timeout_s is None else timeout_s
        async with agent.lock:
            if self._agents.get(serial) is not agent:
                raise DeviceOffline(f"Cihaz çevrimdışı: {serial}")
            deadline = deadline_ms if deadline_ms is not None else _now_ms() + int(timeout * 1000)
            if deadline <= _now_ms():
                raise CommandFailed("deadline_passed", "komut süresi gönderilmeden doldu")
            cmd_id = "c-" + secrets.token_hex(6)
            fut: asyncio.Future = asyncio.get_running_loop().create_future()
            agent.pending[cmd_id] = fut
            try:
                await agent.conn.send_json(cmd_message(cmd_id, action, params or {}, deadline))
                remaining = max(0.0, (deadline - _now_ms()) / 1000.0)
                result = await asyncio.wait_for(fut, timeout=min(timeout, remaining) if remaining else timeout)
            except asyncio.TimeoutError as exc:
                raise CommandTimeout(f"{serial}: {action} yanıt yok ({timeout:.0f} sn)") from exc
            finally:
                agent.pending.pop(cmd_id, None)
        if not result.get("ok"):
            err = result.get("error") or {}
            raise CommandFailed(str(err.get("code", "agent_error")), str(err.get("message", "")))
        return dict(result.get("data") or {})

    @staticmethod
    def _fail_pending(agent: ConnectedAgent, exc: Exception) -> None:
        for fut in agent.pending.values():
            if not fut.done():
                fut.set_exception(exc)
        agent.pending.clear()
