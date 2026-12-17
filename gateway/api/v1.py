"""İstemci REST API v1 (/v1/*) ve olay akışı (WS /v1/events)."""

from __future__ import annotations

import pathlib
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from gateway.devices.driver import DeviceDriver
from gateway.devices.leases import LeaseConflict
from gateway.hub.agent_hub import CommandFailed, CommandTimeout, DeviceOffline
from gateway.security.api_keys import ClientPrincipal, authenticate_bearer, check_access
from gateway.security.device_tokens import hash_token
from gateway.skills.registry import ActionNotFound, SkillNotFound

router = APIRouter(prefix="/v1", tags=["v1"])


class LeaseRequest(BaseModel):
    ttl_s: int = Field(default=300, ge=10, le=3600)


class LowLevelCommandRequest(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


class CreateTaskRequest(BaseModel):
    skill: str
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    expires_at: Optional[str] = None
    dry_run: bool = False


class KillSwitchRequest(BaseModel):
    active: bool
    scope: str = Field(default="client", pattern="^(client|global)$")


def _parse_iso_to_ms(value: Optional[str]) -> Optional[int]:
    if not value:
        return None
    s = value.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    return int(dt.timestamp() * 1000)


def _format_device(row: dict[str, Any], request: Request) -> dict[str, Any]:
    hub = request.app.state.hub
    leases = request.app.state.leases
    skills = request.app.state.skills
    lease = leases.current(row["serial"])
    return {
        "id": row["id"],
        "serial": row["serial"],
        "name": row["name"],
        "model": row["model"],
        "status": "online" if hub.is_online(row["serial"]) else "offline",
        "battery": row["battery"],
        "last_seen": row["last_seen"],
        "agent_version": row["agent_version"],
        "lease": {"client": lease["client_id"], "expires_at": lease["expires_at"]} if lease else None,
        "skills": skills.names(),
    }


# ---- Skills (Dinamik Modüler Keşif) & SDK İndirme ----

_SDK_FILE = pathlib.Path(__file__).resolve().parents[2] / "sdk" / "python" / "device_gateway_client.py"


@router.get("/sdk/python")
async def download_python_sdk() -> FileResponse:
    """İstemci projeler (mumcu, lot vb.) için tek dosyalık Python SDK indirme ucu (gizli bilgi içermez)."""
    if not _SDK_FILE.exists():
        raise HTTPException(status_code=404, detail={"code": "sdk_not_found", "message": "SDK dosyası bulunamadı"})
    return FileResponse(str(_SDK_FILE), media_type="text/x-python", filename="device_gateway_client.py")


@router.get("/skills")
async def list_skills(request: Request, client: ClientPrincipal = Depends(authenticate_bearer)) -> list[dict[str, Any]]:
    check_access(client, scope="devices:view")
    return request.app.state.skills.list_skills()


# ---- Devices ----

@router.get("/devices")
async def list_devices(request: Request, client: ClientPrincipal = Depends(authenticate_bearer)) -> list[dict[str, Any]]:
    check_access(client, scope="devices:view")
    return [
        _format_device(row, request)
        for row in request.app.state.db.list_devices()
        if client.can_access_device(row["serial"])
    ]


@router.get("/devices/{serial}")
async def get_device(serial: str, request: Request, client: ClientPrincipal = Depends(authenticate_bearer)) -> dict[str, Any]:
    check_access(client, scope="devices:view", device_serial=serial)
    row = request.app.state.db.get_device_by_serial(serial)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "device_not_found", "message": "Cihaz bulunamadı"})
    return _format_device(row, request)


@router.get("/devices/{serial}/screenshot")
async def get_screenshot(serial: str, request: Request, client: ClientPrincipal = Depends(authenticate_bearer)) -> Response:
    check_access(client, scope="devices:view", device_serial=serial)
    drv = DeviceDriver(request.app.state.hub, request.app.state.db, serial, actor=f"client:{client.id}")
    try:
        png = await drv.screencap_bytes()
    except DeviceOffline as exc:
        raise HTTPException(status_code=503, detail={"code": "device_offline", "message": str(exc)}) from exc
    except (CommandTimeout, CommandFailed) as exc:
        raise HTTPException(status_code=502, detail={"code": "command_failed", "message": str(exc)}) from exc
    return Response(content=png, media_type="image/png")


# ---- Leases ----

@router.post("/devices/{serial}/lease")
async def acquire_lease(
    serial: str,
    body: LeaseRequest,
    request: Request,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> dict[str, Any]:
    check_access(client, scope="devices:control", device_serial=serial)
    if request.app.state.db.get_device_by_serial(serial) is None:
        raise HTTPException(status_code=404, detail={"code": "device_not_found", "message": "Cihaz bulunamadı"})
    try:
        return request.app.state.leases.acquire(serial, client.id, ttl_s=body.ttl_s)
    except LeaseConflict as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc


@router.post("/devices/{serial}/lease/renew")
async def renew_lease(
    serial: str,
    body: LeaseRequest,
    request: Request,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> dict[str, Any]:
    check_access(client, scope="devices:control", device_serial=serial)
    try:
        return request.app.state.leases.renew(serial, client.id, ttl_s=body.ttl_s)
    except LeaseConflict as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc


@router.delete("/devices/{serial}/lease")
async def release_lease(
    serial: str,
    request: Request,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> dict[str, Any]:
    check_access(client, scope="devices:control", device_serial=serial)
    try:
        released = request.app.state.leases.release(serial, client.id)
    except LeaseConflict as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc
    return {"ok": True, "released": released}


# ---- Low-level Commands (kira zorunlu) ----

@router.post("/devices/{serial}/commands")
async def send_low_level_command(
    serial: str,
    body: LowLevelCommandRequest,
    request: Request,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> dict[str, Any]:
    check_access(client, scope="devices:control", device_serial=serial)
    try:
        request.app.state.leases.assert_owner(serial, client.id)
    except LeaseConflict as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc

    drv = DeviceDriver(request.app.state.hub, request.app.state.db, serial, actor=f"client:{client.id}")
    try:
        data = await drv.execute(body.action, body.params)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_action", "message": str(exc)}) from exc
    except DeviceOffline as exc:
        raise HTTPException(status_code=503, detail={"code": "device_offline", "message": str(exc)}) from exc
    except CommandTimeout as exc:
        raise HTTPException(status_code=504, detail={"code": "command_timeout", "message": str(exc)}) from exc
    except CommandFailed as exc:
        raise HTTPException(status_code=502, detail={"code": exc.code, "message": exc.message}) from exc
    return {"ok": True, "data": data}


# ---- Tasks (asenkron, kira + tasks:<skill> kapsamı zorunlu) ----

@router.post("/devices/{serial}/tasks", status_code=202)
async def create_task(
    serial: str,
    body: CreateTaskRequest,
    request: Request,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> dict[str, Any]:
    check_access(client, scope=f"tasks:{body.skill}", device_serial=serial)
    try:
        request.app.state.leases.assert_owner(serial, client.id)
    except LeaseConflict as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "message": exc.message}) from exc

    try:
        expires_ms = _parse_iso_to_ms(body.expires_at)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_expires_at", "message": str(exc)}) from exc

    try:
        task, _ = await request.app.state.tasks.enqueue(
            client_id=client.id,
            device_serial=serial,
            skill_name=body.skill,
            action=body.action,
            raw_params=body.params,
            idempotency_key=body.idempotency_key,
            expires_at_ms=expires_ms,
            dry_run=body.dry_run,
        )
    except (SkillNotFound, ActionNotFound) as exc:
        raise HTTPException(status_code=404, detail={"code": "skill_or_action_not_found", "message": str(exc)}) from exc
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_params", "message": str(exc)}) from exc

    return {"task_id": task["id"], "status": task["status"], "error": task["error"]}


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, request: Request, client: ClientPrincipal = Depends(authenticate_bearer)) -> dict[str, Any]:
    task = request.app.state.db.get_task(task_id)
    if task is None or task["client_id"] != client.id:
        raise HTTPException(status_code=404, detail={"code": "task_not_found", "message": "Görev bulunamadı"})
    return {
        "task_id": task["id"],
        "device_serial": task["device_serial"],
        "status": task["status"],
        "skill": task["skill"],
        "action": task["action"],
        "dry_run": task["dry_run"],
        "created_at": task["created_at"],
        "started_at": task["started_at"],
        "finished_at": task["finished_at"],
        "result": task["result"],
        "error": task["error"],
        "evidence": task["evidence"],
    }


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request, client: ClientPrincipal = Depends(authenticate_bearer)) -> dict[str, Any]:
    task = request.app.state.tasks.cancel(task_id, client.id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "task_not_found", "message": "Görev bulunamadı"})
    return {"task_id": task["id"], "status": task["status"]}


@router.get("/tasks")
async def list_tasks(
    request: Request,
    device_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 50,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> list[dict[str, Any]]:
    return request.app.state.db.list_tasks(
        client_id=client.id,
        device_serial=device_id,
        status=status,
        limit=max(1, min(200, limit)),
    )


# ---- Kill-Switch ----

@router.post("/kill-switch")
async def set_kill_switch(
    body: KillSwitchRequest,
    request: Request,
    client: ClientPrincipal = Depends(authenticate_bearer),
) -> dict[str, Any]:
    if body.scope == "global":
        raise HTTPException(status_code=403, detail={"code": "admin_only", "message": "Global kill-switch yalnız admin içindir"})
    request.app.state.db.set_client_kill_switch(client.id, body.active)
    return {"ok": True, "scope": "client", "active": body.active}


# ---- WSS Events ----

@router.websocket("/events")
async def ws_events(ws: WebSocket) -> None:
    auth = ws.headers.get("authorization", "")
    raw_key = auth.split(" ", 1)[1].strip() if auth.lower().startswith("bearer ") else ws.query_params.get("api_key", "")
    client_row = ws.app.state.db.get_client_by_key_hash(hash_token(raw_key)) if raw_key else None
    if client_row is None:
        await ws.close(code=4401, reason="unauthorized")
        return
    await ws.accept()
    bus = ws.app.state.events
    bus.subscribe(ws, client_row["id"])
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        bus.unsubscribe(ws)
