"""Denetim kaydı yardımcıları (hassas parametreler otomatik maskelenir)."""

from __future__ import annotations

from typing import Any, Optional

from gateway.storage.db import Database

_SENSITIVE_KEYS = frozenset({"token", "password", "secret", "api_key", "authorization", "webhook_secret"})


def redact_params(params: Optional[dict[str, Any]]) -> dict[str, Any]:
    if not params:
        return {}
    clean: dict[str, Any] = {}
    for k, v in params.items():
        if k.lower() in _SENSITIVE_KEYS:
            clean[k] = "***"
        elif isinstance(v, dict):
            clean[k] = redact_params(v)
        elif k == "image_b64" and isinstance(v, str):
            clean[k] = f"<base64:{len(v)}>"
        else:
            clean[k] = v
    return clean


def record_audit(
    db: Database,
    actor: str,
    action: str,
    *,
    device_serial: Optional[str] = None,
    params: Optional[dict[str, Any]] = None,
    ok: bool = True,
    duration_ms: Optional[int] = None,
    error: Optional[str] = None,
) -> int:
    return db.add_audit(
        actor,
        action,
        device_serial=device_serial,
        params=redact_params(params),
        ok=ok,
        duration_ms=duration_ms,
        error=error,
    )
