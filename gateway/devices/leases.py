"""Cihaz kiralama (Lease) yönetimi — aynı anda tek proje cihazı kullanabilir (E5)."""

from __future__ import annotations

import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional

from gateway.storage.db import Database


class LeaseConflict(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _epoch_to_iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class LeaseManager:
    def __init__(self, db: Database, *, min_ttl_s: int = 10, max_ttl_s: int = 3600) -> None:
        self._db = db
        self._min_ttl_s = min_ttl_s
        self._max_ttl_s = max_ttl_s

    def _clamp_ttl(self, ttl_s: int) -> int:
        return max(self._min_ttl_s, min(self._max_ttl_s, int(ttl_s)))

    def current(self, device_serial: str, *, now: Optional[float] = None) -> Optional[dict[str, Any]]:
        now_t = time.time() if now is None else now
        row = self._db.get_lease(device_serial)
        if row is None:
            return None
        if row["expires_at_epoch"] <= now_t:
            self._db.delete_lease(device_serial)
            return None
        return {
            "lease_id": row["lease_id"],
            "device_serial": row["device_serial"],
            "client_id": row["client_id"],
            "expires_at": _epoch_to_iso(row["expires_at_epoch"]),
            "expires_at_epoch": row["expires_at_epoch"],
        }

    def acquire(self, device_serial: str, client_id: str, ttl_s: int = 300) -> dict[str, Any]:
        now_t = time.time()
        existing = self.current(device_serial, now=now_t)
        if existing is not None and existing["client_id"] != client_id:
            raise LeaseConflict("lease_conflict", f"Cihaz başka bir proje tarafından kiralı ({existing['client_id']})")
        lease_id = existing["lease_id"] if existing else "ls-" + secrets.token_hex(8)
        exp = now_t + self._clamp_ttl(ttl_s)
        self._db.upsert_lease(device_serial, lease_id, client_id, exp)
        return {
            "lease_id": lease_id,
            "device_serial": device_serial,
            "client_id": client_id,
            "expires_at": _epoch_to_iso(exp),
        }

    def renew(self, device_serial: str, client_id: str, ttl_s: int = 300) -> dict[str, Any]:
        now_t = time.time()
        existing = self.current(device_serial, now=now_t)
        if existing is None:
            raise LeaseConflict("lease_required", "Yenilenecek aktif kira yok")
        if existing["client_id"] != client_id:
            raise LeaseConflict("lease_conflict", "Kira başka bir projeye ait")
        exp = now_t + self._clamp_ttl(ttl_s)
        self._db.upsert_lease(device_serial, existing["lease_id"], client_id, exp)
        return {
            "lease_id": existing["lease_id"],
            "device_serial": device_serial,
            "client_id": client_id,
            "expires_at": _epoch_to_iso(exp),
        }

    def release(self, device_serial: str, client_id: str) -> bool:
        existing = self.current(device_serial)
        if existing is None:
            return False
        if existing["client_id"] != client_id:
            raise LeaseConflict("lease_conflict", "Başka projenin kirası bırakılamaz")
        return self._db.delete_lease(device_serial)

    def assert_owner(self, device_serial: str, client_id: str) -> dict[str, Any]:
        existing = self.current(device_serial)
        if existing is None:
            raise LeaseConflict("lease_required", "Bu cihaz için önce kira (lease) alınmalı")
        if existing["client_id"] != client_id:
            raise LeaseConflict("lease_conflict", "Cihaz başka bir proje tarafından kiralı")
        return existing

    def purge_expired(self) -> list[dict[str, Any]]:
        return self._db.purge_expired_leases(time.time())
