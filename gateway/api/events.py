"""Olay yayını: WSS /v1/events aboneleri ve HMAC imzalı Webhook gönderici."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
from typing import Any, Optional

from gateway.storage.db import Database, utc_now_iso


def sign_webhook_payload(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


class EventBus:
    def __init__(self, db: Database, *, retry_delays: tuple[float, ...] = (1.0, 5.0, 30.0)) -> None:
        self._db = db
        self._retry_delays = retry_delays
        self._ws_subs: dict[Any, str] = {}  # ws -> client_id
        self._bg_tasks: set[asyncio.Task[Any]] = set()

    def subscribe(self, ws: Any, client_id: str) -> None:
        self._ws_subs[ws] = client_id

    def unsubscribe(self, ws: Any) -> None:
        self._ws_subs.pop(ws, None)

    def publish(self, event_name: str, payload: dict[str, Any], *, client_id: Optional[str] = None) -> None:
        envelope = {"event": event_name, "time": utc_now_iso(), "data": payload}
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._dispatch(event_name, envelope, client_id=client_id))
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    async def _dispatch(self, event_name: str, envelope: dict[str, Any], *, client_id: Optional[str]) -> None:
        # 1. WSS aboneleri
        dead: list[Any] = []
        for ws, sub_client in list(self._ws_subs.items()):
            if client_id is not None and sub_client != client_id:
                continue
            try:
                await ws.send_json(envelope)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._ws_subs.pop(ws, None)

        # 2. Webhook (yalnız webhook_url tanımlı istemcilere)
        targets = [self._db.get_client(client_id)] if client_id else self._db.list_clients()
        body = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
        for c in targets:
            if not c or not c.get("webhook_url"):
                continue
            await self._deliver_webhook(c["webhook_url"], c.get("webhook_secret", ""), event_name, body)

    async def _deliver_webhook(self, url: str, secret: str, event_name: str, body: bytes) -> None:
        try:
            import httpx
        except ImportError:
            return
        headers = {
            "Content-Type": "application/json",
            "X-DG-Event": event_name,
        }
        if secret:
            headers["X-DG-Signature"] = sign_webhook_payload(secret, body)

        async with httpx.AsyncClient(timeout=10.0) as client:
            for attempt, delay in enumerate((0.0, *self._retry_delays)):
                if delay > 0:
                    await asyncio.sleep(delay)
                try:
                    resp = await client.post(url, content=body, headers=headers)
                    if 200 <= resp.status_code < 300:
                        return
                except Exception:
                    if attempt >= len(self._retry_delays):
                        return
