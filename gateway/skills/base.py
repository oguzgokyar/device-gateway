"""Modüler uygulama becerisi (Skill) sözleşmesi — çekirdek ↔ eklenti sınırı.

Yeni bir mobil uygulama eklemek için `gateway/skills/<app>/` altında bu `Skill`
taban sınıfını uygulayıp `SkillRegistry`'ye kaydetmek yeterlidir; çekirdek değişmez.
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from pydantic import BaseModel

from gateway.devices.driver import DeviceDriver
from gateway.storage.db import Database


class TaskAborted(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


@dataclass(frozen=True)
class ActionSpec:
    name: str
    params_model: type[BaseModel]
    description: str = ""
    timeout_s: float = 30.0
    supports_dry_run: bool = False


@dataclass
class TaskResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: str = ""
    evidence: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class DeviceContext:
    device_serial: str
    skill_name: str
    client_id: str
    task_id: str
    driver: DeviceDriver
    db: Database
    dry_run: bool = False
    deadline_ms: Optional[int] = None
    kill_switch_check: Optional[Callable[[str], bool]] = None

    def profile(self) -> dict[str, Any]:
        """Bu (cihaz, beceri) çiftine ait JSON kalibrasyon profilini döner."""
        row = self.db.get_profile(self.device_serial, self.skill_name)
        return dict(row["data"]) if row else {}

    def is_expired(self) -> bool:
        return self.deadline_ms is not None and int(time.time() * 1000) >= self.deadline_ms

    def is_kill_switch_active(self) -> bool:
        if self.kill_switch_check is None:
            return False
        return bool(self.kill_switch_check(self.client_id))

    def check_abort(self) -> None:
        if self.is_kill_switch_active():
            raise TaskAborted("kill_switch", "Acil durdurma (kill-switch) aktif")
        if self.is_expired():
            raise TaskAborted("expired", "Görev son geçerlilik süresi doldu")


class Skill(ABC):
    """Tüm uygulama becerilerinin (echo, mt5, gelecekteki mobil uygulamalar) taban sınıfı."""

    name: str = ""
    version: str = "1.0.0"
    package_name: str = ""
    description: str = ""
    actions: dict[str, ActionSpec] = {}

    async def pre_check(self, ctx: DeviceContext, action: str, params: BaseModel) -> Optional[tuple[str, str]]:
        """Uygulamaya özel ön güvenlik kapısı. Reddedilecekse (code, message) döner."""
        return None

    @abstractmethod
    async def run(self, ctx: DeviceContext, action: str, params: BaseModel) -> TaskResult:
        """Aksiyonu yürütür ve doğrulanmış TaskResult döner."""

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "package_name": self.package_name,
            "description": self.description,
            "actions": {
                k: {
                    "description": spec.description,
                    "timeout_s": spec.timeout_s,
                    "supports_dry_run": spec.supports_dry_run,
                    "params_schema": spec.params_model.model_json_schema(),
                }
                for k, spec in self.actions.items()
            },
        }
