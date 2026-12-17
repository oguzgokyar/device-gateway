"""Asenkron görev kuyruğu (TaskManager) — cihaz başına seri yürütme, TTL, idempotency."""

from __future__ import annotations

import asyncio
import secrets
import time
from typing import Any, Optional

from gateway.api.events import EventBus
from gateway.devices.audit import record_audit
from gateway.devices.driver import DeviceDriver
from gateway.hub.agent_hub import AgentHub
from gateway.skills.base import DeviceContext, TaskAborted, TaskResult
from gateway.skills.registry import SkillRegistry
from gateway.storage.db import Database, utc_now_iso


class TaskManager:
    def __init__(
        self,
        db: Database,
        hub: AgentHub,
        skills: SkillRegistry,
        events: EventBus,
    ) -> None:
        self._db = db
        self._hub = hub
        self._skills = skills
        self._events = events
        self._device_locks: dict[str, asyncio.Lock] = {}
        self._bg_tasks: set[asyncio.Task[Any]] = set()

    def _lock_for(self, serial: str) -> asyncio.Lock:
        lock = self._device_locks.get(serial)
        if lock is None:
            lock = asyncio.Lock()
            self._device_locks[serial] = lock
        return lock

    def is_kill_switch_active(self, client_id: str) -> bool:
        if self._db.get_setting("global_kill_switch", "0") == "1":
            return True
        c = self._db.get_client(client_id)
        return bool(c and c.get("kill_switch"))

    async def enqueue(
        self,
        *,
        client_id: str,
        device_serial: str,
        skill_name: str,
        action: str,
        raw_params: dict[str, Any],
        idempotency_key: Optional[str] = None,
        expires_at_ms: Optional[int] = None,
        dry_run: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        """Görevi kuyruğa alır. (task_dict, created_new) döner."""
        if idempotency_key:
            existing = self._db.get_task_by_idempotency(client_id, idempotency_key)
            if existing is not None:
                return existing, False

        skill, spec, parsed_params = self._skills.validate(skill_name, action, raw_params)
        task_id = "t-" + secrets.token_hex(8)
        now_ms = int(time.time() * 1000)

        # Süresi şimdiden dolmuşsa rejected/expired kaydet
        if expires_at_ms is not None and expires_at_ms <= now_ms:
            task = self._db.create_task(
                task_id=task_id,
                client_id=client_id,
                device_serial=device_serial,
                skill=skill_name,
                action=action,
                params=parsed_params.model_dump(),
                idempotency_key=idempotency_key,
                status="expired",
                dry_run=dry_run,
                expires_at_ms=expires_at_ms,
                error={"code": "expired", "message": "expires_at geçmiş"},
            )
            return task, True

        # Kill-switch kapısı
        if self.is_kill_switch_active(client_id):
            task = self._db.create_task(
                task_id=task_id,
                client_id=client_id,
                device_serial=device_serial,
                skill=skill_name,
                action=action,
                params=parsed_params.model_dump(),
                idempotency_key=idempotency_key,
                status="rejected",
                dry_run=dry_run,
                expires_at_ms=expires_at_ms,
                error={"code": "kill_switch", "message": "Acil durdurma aktif"},
            )
            record_audit(self._db, f"client:{client_id}", f"task.{skill_name}.{action}", device_serial=device_serial, ok=False, error="kill_switch")
            return task, True

        driver = DeviceDriver(self._hub, self._db, device_serial, actor=f"client:{client_id}")
        ctx = DeviceContext(
            device_serial=device_serial,
            skill_name=skill_name,
            client_id=client_id,
            task_id=task_id,
            driver=driver,
            db=self._db,
            dry_run=dry_run,
            deadline_ms=expires_at_ms,
            kill_switch_check=self.is_kill_switch_active,
        )

        # Beceriye özel ön güvenlik kapısı (ör. max_lot, daily_max_orders, piyasa kapalı)
        rejection = await skill.pre_check(ctx, action, parsed_params)
        if rejection is not None:
            code, msg = rejection
            task = self._db.create_task(
                task_id=task_id,
                client_id=client_id,
                device_serial=device_serial,
                skill=skill_name,
                action=action,
                params=parsed_params.model_dump(),
                idempotency_key=idempotency_key,
                status="rejected",
                dry_run=dry_run,
                expires_at_ms=expires_at_ms,
                error={"code": code, "message": msg},
            )
            record_audit(self._db, f"client:{client_id}", f"task.{skill_name}.{action}", device_serial=device_serial, ok=False, error=code)
            self._events.publish("task.updated", task, client_id=client_id)
            return task, True

        task = self._db.create_task(
            task_id=task_id,
            client_id=client_id,
            device_serial=device_serial,
            skill=skill_name,
            action=action,
            params=parsed_params.model_dump(),
            idempotency_key=idempotency_key,
            status="queued",
            dry_run=dry_run,
            expires_at_ms=expires_at_ms,
        )
        self._events.publish("task.updated", task, client_id=client_id)

        bg = asyncio.create_task(self._run_task(task_id, skill, ctx, action, parsed_params, spec.timeout_s))
        self._bg_tasks.add(bg)
        bg.add_done_callback(self._bg_tasks.discard)
        return task, True

    async def _run_task(
        self,
        task_id: str,
        skill: Any,
        ctx: DeviceContext,
        action: str,
        parsed_params: Any,
        timeout_s: float,
    ) -> None:
        lock = self._lock_for(ctx.device_serial)
        async with lock:
            current = self._db.get_task(task_id)
            if current is None or current["status"] != "queued":
                return

            if ctx.is_kill_switch_active():
                updated = self._db.update_task(
                    task_id,
                    status="rejected",
                    finished_at=utc_now_iso(),
                    error={"code": "kill_switch", "message": "Acil durdurma aktif"},
                )
                if updated:
                    self._events.publish("task.updated", updated, client_id=ctx.client_id)
                return

            if ctx.is_expired():
                updated = self._db.update_task(
                    task_id,
                    status="expired",
                    finished_at=utc_now_iso(),
                    error={"code": "expired", "message": "Görev kuyrukta beklerken süresi doldu"},
                )
                if updated:
                    self._events.publish("task.updated", updated, client_id=ctx.client_id)
                return

            t0 = time.monotonic()
            running = self._db.update_task(task_id, status="running", started_at=utc_now_iso())
            if running:
                self._events.publish("task.updated", running, client_id=ctx.client_id)

            try:
                res: TaskResult = await asyncio.wait_for(skill.run(ctx, action, parsed_params), timeout=timeout_s)
                dur = int((time.monotonic() - t0) * 1000)
                if res.ok:
                    done = self._db.update_task(
                        task_id,
                        status="succeeded",
                        finished_at=utc_now_iso(),
                        result=res.data,
                        evidence=res.evidence,
                    )
                    record_audit(self._db, f"client:{ctx.client_id}", f"task.{ctx.skill_name}.{action}", device_serial=ctx.device_serial, ok=True, duration_ms=dur)
                else:
                    done = self._db.update_task(
                        task_id,
                        status="failed",
                        finished_at=utc_now_iso(),
                        error={"code": res.error_code or "skill_error", "message": res.error_message},
                        evidence=res.evidence,
                    )
                    record_audit(self._db, f"client:{ctx.client_id}", f"task.{ctx.skill_name}.{action}", device_serial=ctx.device_serial, ok=False, duration_ms=dur, error=res.error_code or "skill_error")
            except TaskAborted as exc:
                status = "rejected" if exc.code == "kill_switch" else "expired"
                done = self._db.update_task(
                    task_id,
                    status=status,
                    finished_at=utc_now_iso(),
                    error={"code": exc.code, "message": exc.message},
                )
            except asyncio.TimeoutError:
                done = self._db.update_task(
                    task_id,
                    status="failed",
                    finished_at=utc_now_iso(),
                    error={"code": "timeout", "message": f"Görev zaman aşımı ({timeout_s:.0f}s)"},
                )
            except Exception as exc:
                done = self._db.update_task(
                    task_id,
                    status="failed",
                    finished_at=utc_now_iso(),
                    error={"code": "execution_error", "message": str(exc)},
                )

            if done:
                self._events.publish("task.updated", done, client_id=ctx.client_id)

    def cancel(self, task_id: str, client_id: str) -> Optional[dict[str, Any]]:
        task = self._db.get_task(task_id)
        if task is None or task["client_id"] != client_id:
            return None
        if task["status"] != "queued":
            return task
        updated = self._db.update_task(task_id, status="cancelled", finished_at=utc_now_iso())
        if updated:
            self._events.publish("task.updated", updated, client_id=client_id)
        return updated
