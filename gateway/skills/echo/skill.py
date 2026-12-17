"""Yerleşik test becerisi (`echo`) — cihazsız veya canlı cihazla uçtan uca akış testi için."""

from __future__ import annotations

import base64
from pydantic import BaseModel

from gateway.skills.base import ActionSpec, DeviceContext, Skill, TaskResult


class PingParams(BaseModel):
    message: str = "ok"


class ScreencapParams(BaseModel):
    pass


class EchoSkill(Skill):
    name = "echo"
    version = "1.0.0"
    package_name = ""
    description = "Uçtan uca test ve ekran doğrulama becerisi"
    actions = {
        "ping": ActionSpec("ping", PingParams, description="Cihazsız yankı testi", timeout_s=10.0, supports_dry_run=True),
        "screencap": ActionSpec("screencap", ScreencapParams, description="Cihazdan anlık ekran görüntüsü", timeout_s=20.0, supports_dry_run=True),
    }

    async def run(self, ctx: DeviceContext, action: str, params: BaseModel) -> TaskResult:
        ctx.check_abort()
        if action == "ping":
            assert isinstance(params, PingParams)
            return TaskResult(
                ok=True,
                data={"echo": params.message, "serial": ctx.device_serial, "dry_run": ctx.dry_run},
            )
        if action == "screencap":
            if ctx.dry_run:
                return TaskResult(ok=True, data={"dry_run": True, "bytes": 0})
            png = await ctx.driver.screencap_bytes()
            return TaskResult(
                ok=True,
                data={"bytes": len(png), "image_b64": base64.b64encode(png).decode("ascii")},
                evidence=[{"kind": "screenshot", "bytes": len(png)}],
            )
        return TaskResult(ok=False, error_code="unknown_action", error_message=action)
