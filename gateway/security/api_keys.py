"""İstemci proje API anahtarları, kapsam (scope) ve cihaz erişim denetimi."""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Optional

from fastapi import HTTPException, Request

from gateway.security.device_tokens import hash_token


def new_api_key() -> tuple[str, str]:
    """(düz_api_key, sha256_hex) üretir."""
    plain = "dgk_" + secrets.token_urlsafe(32)
    return plain, hash_token(plain)


@dataclass(frozen=True)
class ClientPrincipal:
    id: str
    name: str
    scopes: frozenset[str]
    allowed_devices: frozenset[str]
    webhook_url: str
    webhook_secret: str
    kill_switch: bool

    def has_scope(self, scope: str) -> bool:
        return "*" in self.scopes or scope in self.scopes

    def can_access_device(self, serial: str) -> bool:
        return "*" in self.allowed_devices or serial in self.allowed_devices


def authenticate_bearer(request: Request) -> ClientPrincipal:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "Bearer API anahtarı gerekli"})
    raw_key = auth.split(" ", 1)[1].strip()
    if not raw_key:
        raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "API anahtarı boş"})
    row = request.app.state.db.get_client_by_key_hash(hash_token(raw_key))
    if row is None:
        raise HTTPException(status_code=401, detail={"code": "invalid_api_key", "message": "Geçersiz API anahtarı"})
    return ClientPrincipal(
        id=row["id"],
        name=row["name"],
        scopes=frozenset(row["scopes"]),
        allowed_devices=frozenset(row["allowed_devices"]),
        webhook_url=row["webhook_url"],
        webhook_secret=row["webhook_secret"],
        kill_switch=row["kill_switch"],
    )


def check_access(client: ClientPrincipal, *, scope: Optional[str] = None, device_serial: Optional[str] = None) -> None:
    if scope and not client.has_scope(scope):
        raise HTTPException(status_code=403, detail={"code": "forbidden_scope", "message": f"Gerekli kapsam eksik: {scope}"})
    if device_serial and not client.can_access_device(device_serial):
        raise HTTPException(status_code=403, detail={"code": "forbidden_device", "message": f"Cihaza erişim izni yok: {device_serial}"})
