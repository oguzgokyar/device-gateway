"""Cihaz Köprüsü (device-gateway) tek dosyalık Python SDK.

Yalnız `httpx` bağımlıdır. İstemci projeler (mumcu, lot ve diğerleri) bu dosya
üzerinden cihazları listeler, kiralar, görev gönderir ve webhook imzası doğrular.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Optional

import httpx


class GatewayError(RuntimeError):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"[{status_code}] {code}: {message}")
        self.status_code = status_code
        self.code = code
        self.message = message


def verify_webhook(secret: str, body: bytes, signature_header: str) -> bool:
    """`X-DG-Signature: sha256=<hex>` başlığını sabit zamanlı olarak doğrular."""
    if not secret or not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


class DeviceGatewayClient:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        *,
        timeout: float = 25.0,
        client: Optional[httpx.Client] = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._owns_client = client is None
        self._client = client or httpx.Client(base_url=self._base, headers=self._headers, timeout=timeout)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "DeviceGatewayClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {**self._headers, **kwargs.pop("headers", {})}
        url = path if self._owns_client else f"{self._base}{path}"
        resp = self._client.request(method, url, headers=headers, **kwargs)
        if resp.status_code >= 400:
            try:
                body = resp.json()
                detail = body.get("detail") or body.get("error") or {}
                if isinstance(detail, dict):
                    raise GatewayError(resp.status_code, str(detail.get("code", "error")), str(detail.get("message", resp.text)))
                raise GatewayError(resp.status_code, "http_error", str(detail))
            except GatewayError:
                raise
            except Exception as exc:
                raise GatewayError(resp.status_code, "http_error", resp.text) from exc
        if resp.headers.get("content-type", "").startswith("image/"):
            return resp.content
        return resp.json()

    def skills(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/skills")

    def devices(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/devices")

    def device(self, serial: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/devices/{serial}")

    def screenshot(self, serial: str) -> bytes:
        return self._request("GET", f"/v1/devices/{serial}/screenshot")

    def lease(self, serial: str, ttl_s: int = 300) -> dict[str, Any]:
        return self._request("POST", f"/v1/devices/{serial}/lease", json={"ttl_s": ttl_s})

    def renew_lease(self, serial: str, ttl_s: int = 300) -> dict[str, Any]:
        return self._request("POST", f"/v1/devices/{serial}/lease/renew", json={"ttl_s": ttl_s})

    def release_lease(self, serial: str) -> dict[str, Any]:
        return self._request("DELETE", f"/v1/devices/{serial}/lease")

    def command(self, serial: str, action: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return self._request("POST", f"/v1/devices/{serial}/commands", json={"action": action, "params": params or {}})

    def create_task(
        self,
        serial: str,
        skill: str,
        action: str,
        params: Optional[dict[str, Any]] = None,
        *,
        idempotency_key: Optional[str] = None,
        expires_at: Optional[str] = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/devices/{serial}/tasks",
            json={
                "skill": skill,
                "action": action,
                "params": params or {},
                "idempotency_key": idempotency_key,
                "expires_at": expires_at,
                "dry_run": dry_run,
            },
        )

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/tasks/{task_id}")

    def cancel_task(self, task_id: str) -> dict[str, Any]:
        return self._request("POST", f"/v1/tasks/{task_id}/cancel")

    def wait_task(self, task_id: str, *, poll_s: float = 0.25, timeout_s: float = 60.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        while True:
            t = self.get_task(task_id)
            if t["status"] in ("succeeded", "failed", "expired", "rejected", "cancelled"):
                return t
            if time.monotonic() >= deadline:
                raise TimeoutError(f"Görev tamamlanmadı: {task_id} ({t['status']})")
            time.sleep(poll_s)

    def kill_switch(self, active: bool) -> dict[str, Any]:
        return self._request("POST", "/v1/kill-switch", json={"active": active, "scope": "client"})
