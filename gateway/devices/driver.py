"""Düşük düzey cihaz sürücüsü (async + worker-thread güvenli senkron sarmalayıcı)."""

from __future__ import annotations

import asyncio
import base64
import time
from typing import Any, Optional

from gateway.devices.audit import record_audit
from gateway.hub.agent_hub import AgentHub
from gateway.storage.db import Database


class DeviceDriver:
    """Bağlı cihaza AgentHub üzerinden düşük düzey ADB komutları gönderir ve denetler."""

    def __init__(
        self,
        hub: AgentHub,
        db: Optional[Database],
        serial: str,
        *,
        actor: str = "system",
        screen_width: int = 720,
        screen_height: int = 1560,
    ) -> None:
        self.hub = hub
        self.db = db
        self.serial = serial
        self.actor = actor
        self.screen_width = screen_width
        self.screen_height = screen_height

    async def execute(
        self,
        action: str,
        params: Optional[dict[str, Any]] = None,
        *,
        timeout_s: Optional[float] = None,
        deadline_ms: Optional[int] = None,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        try:
            data = await self.hub.send_command(
                self.serial,
                action,
                params or {},
                timeout_s=timeout_s,
                deadline_ms=deadline_ms,
            )
            if self.db is not None:
                record_audit(
                    self.db,
                    self.actor,
                    f"cmd.{action}",
                    device_serial=self.serial,
                    params=params,
                    ok=True,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
            return data
        except Exception as exc:
            if self.db is not None:
                record_audit(
                    self.db,
                    self.actor,
                    f"cmd.{action}",
                    device_serial=self.serial,
                    params=params,
                    ok=False,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                    error=str(exc),
                )
            raise

    async def ping(self) -> dict[str, Any]:
        return await self.execute("PING")

    async def wake(self) -> dict[str, Any]:
        return await self.execute("WAKE")

    async def launch_app(self, package: str) -> dict[str, Any]:
        return await self.execute("LAUNCH_APP", {"package": package})

    async def tap(self, x: int, y: int, dwell_ms: int = 100) -> dict[str, Any]:
        cx = max(0, min(self.screen_width - 1, int(x)))
        cy = max(0, min(self.screen_height - 1, int(y)))
        return await self.execute("TAP", {"x": cx, "y": cy, "dwell_ms": max(40, int(dwell_ms))})

    async def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 250) -> dict[str, Any]:
        return await self.execute(
            "SWIPE",
            {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2), "duration_ms": int(duration_ms)},
        )

    async def long_press(self, x: int, y: int, duration_ms: int = 900) -> dict[str, Any]:
        cx = max(0, min(self.screen_width - 1, int(x)))
        cy = max(0, min(self.screen_height - 1, int(y)))
        return await self.execute("LONG_PRESS", {"x": cx, "y": cy, "duration_ms": int(duration_ms)})

    async def type_text(self, text: str) -> dict[str, Any]:
        return await self.execute("TYPE", {"text": text})

    async def clear_and_type(self, text: str) -> dict[str, Any]:
        return await self.execute("CLEAR_AND_TYPE", {"text": text})

    async def dismiss_keyboard(self) -> dict[str, Any]:
        return await self.execute("DISMISS_KEYBOARD")

    async def keyevent(self, code: int | str) -> dict[str, Any]:
        return await self.execute("KEYEVENT", {"code": str(code)})

    async def key_back(self) -> dict[str, Any]:
        return await self.execute("KEY_BACK")

    async def key_home(self) -> dict[str, Any]:
        return await self.execute("KEY_HOME")

    async def screencap_bytes(self) -> bytes:
        data = await self.execute("SCREENCAP")
        b64 = data.get("image_b64", "")
        return base64.b64decode(b64) if b64 else b""

    async def batch(self, steps: list[dict[str, Any]], *, timeout_s: Optional[float] = None) -> dict[str, Any]:
        return await self.execute("BATCH", {"steps": steps}, timeout_s=timeout_s)


class SyncDeviceDriver:
    """Yalnız worker thread'den çağrılabilen senkron köprü (olay döngüsünde çağrılırsa hata verir)."""

    def __init__(self, async_driver: DeviceDriver, loop: asyncio.AbstractEventLoop) -> None:
        self._driver = async_driver
        self._loop = loop

    def _run(self, coro: Any, timeout: float = 25.0) -> Any:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            coro.close()
            raise RuntimeError("SyncDeviceDriver olay döngüsü içinde çağrılamaz; async sürümü kullanın")
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    def tap(self, x: int, y: int, dwell_ms: int = 100) -> dict[str, Any]:
        return self._run(self._driver.tap(x, y, dwell_ms))

    def swipe(self, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 250) -> dict[str, Any]:
        return self._run(self._driver.swipe(x1, y1, x2, y2, duration_ms))

    def type_text(self, text: str) -> dict[str, Any]:
        return self._run(self._driver.type_text(text))

    def clear_and_type(self, text: str) -> dict[str, Any]:
        return self._run(self._driver.clear_and_type(text))

    def screencap_bytes(self) -> bytes:
        return self._run(self._driver.screencap_bytes())
