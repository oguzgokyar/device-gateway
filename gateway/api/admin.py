"""Yönetim paneli REST API uçları (/admin/*)."""

from __future__ import annotations

import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from gateway.config import resolve_app_commit, resolve_public_url
from gateway.devices.audit import record_audit
from gateway.devices.driver import DeviceDriver
from gateway.hub.agent_hub import CommandFailed, CommandTimeout, DeviceOffline
from gateway.security.admin_auth import (
    COOKIE_NAME,
    SESSION_TTL_S,
    LoginThrottle,
    check_password,
    is_admin_authenticated,
    issue_session,
    password_configured,
    require_admin,
    set_password,
)
from gateway.security.api_keys import new_api_key
from gateway.security.device_tokens import new_token

router = APIRouter(prefix="/admin", tags=["admin"])
_throttle = LoginThrottle()


def _is_https_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return proto.lower() == "https"


def _sanitize_device(row: dict[str, Any]) -> dict[str, Any]:
    out = dict(row)
    out.pop("token_hash", None)
    return out


class LoginRequest(BaseModel):
    password: str = Field(min_length=1)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=1)


class CreateDeviceRequest(BaseModel):
    serial: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    name: Optional[str] = None
    model: str = "Android"


class CommandRequest(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)


class ProfileRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)


class CreateClientRequest(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    scopes: list[str] = Field(default_factory=lambda: ["devices:view", "devices:control", "tasks:echo"])
    allowed_devices: list[str] = Field(default_factory=lambda: ["*"])
    webhook_url: str = ""
    webhook_secret: str = ""


class GlobalKillSwitchRequest(BaseModel):
    active: bool


class CreateAccountRequest(BaseModel):
    device_serial: str = Field(min_length=1)
    label: str = Field(min_length=1, max_length=64)
    login: str = Field(min_length=1, max_length=64)
    server: str = ""
    max_lot: float = Field(default=0.1, gt=0)
    daily_max_orders: int = Field(default=10, ge=1)
    enabled: bool = True


class UpdateSettingsRequest(BaseModel):
    public_url: Optional[str] = Field(default=None, max_length=256)
    github_repo: Optional[str] = Field(default=None, max_length=128)
    deploy_webhook_url: Optional[str] = Field(default=None, max_length=512)
    deploy_webhook_token: Optional[str] = Field(default=None, max_length=512)


# ---- Auth ----

@router.get("/auth/status")
async def auth_status(request: Request) -> dict[str, Any]:
    cfg = request.app.state.settings
    return {
        "auth_enabled": bool(cfg.admin_auth_enabled),
        "configured": password_configured(request.app.state.db, cfg),
        "authenticated": is_admin_authenticated(request),
    }


@router.post("/auth/setup")
async def auth_setup(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    db = request.app.state.db
    cfg = request.app.state.settings
    if password_configured(db, cfg):
        raise HTTPException(status_code=409, detail={"code": "already_configured", "message": "Parola zaten ayarlı"})
    try:
        set_password(db, body.password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "weak_password", "message": str(exc)}) from exc
    token = issue_session(db, cfg)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
        max_age=SESSION_TTL_S,
    )
    record_audit(db, "admin", "admin.setup")
    return {"ok": True}


@router.post("/auth/login")
async def auth_login(body: LoginRequest, request: Request, response: Response) -> dict[str, Any]:
    client_ip = request.client.host if request.client else "local"
    if _throttle.blocked(client_ip):
        raise HTTPException(status_code=429, detail={"code": "too_many_attempts", "message": "Çok fazla deneme"})
    db = request.app.state.db
    cfg = request.app.state.settings
    if not check_password(db, body.password, cfg):
        _throttle.fail(client_ip)
        raise HTTPException(status_code=401, detail={"code": "invalid_credentials", "message": "Parola hatalı"})
    _throttle.reset(client_ip)
    token = issue_session(db, cfg)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
        max_age=SESSION_TTL_S,
    )
    record_audit(db, "admin", "admin.login")
    return {"ok": True}


@router.post("/auth/logout")
async def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@router.post("/auth/change-password")
async def auth_change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    cfg = request.app.state.settings
    if not check_password(db, body.current_password, cfg):
        raise HTTPException(status_code=401, detail={"code": "invalid_credentials", "message": "Mevcut parola hatalı"})
    try:
        set_password(db, body.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "weak_password", "message": str(exc)}) from exc

    token = issue_session(db, cfg)
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=_is_https_request(request),
        samesite="lax",
        max_age=SESSION_TTL_S,
    )
    record_audit(db, "admin", "admin.change_password")
    return {"ok": True}


# ---- Devices ----

@router.get("/devices")
async def admin_list_devices(request: Request, _admin: str = Depends(require_admin)) -> list[dict[str, Any]]:
    hub = request.app.state.hub
    devices = []
    for row in request.app.state.db.list_devices():
        item = _sanitize_device(row)
        item["online"] = hub.is_online(row["serial"])
        devices.append(item)
    return devices


@router.post("/devices", status_code=201)
async def admin_create_device(
    body: CreateDeviceRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    cfg = request.app.state.settings
    plain, token_hash = new_token()
    try:
        row = db.create_device(body.serial, token_hash, name=body.name or body.serial, model=body.model)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail={"code": "device_exists", "message": "Bu serial zaten kayıtlı"}) from exc
    record_audit(db, "admin", "device.create", device_serial=body.serial, params={"model": body.model})
    base_url = resolve_public_url(db, cfg)
    install_cmd = f"curl -sSL '{base_url}/admin/agent/install.sh?device={body.serial}&token={plain}' | bash"
    return {
        "device": _sanitize_device(row),
        "token": plain,
        "install_command": install_cmd,
    }


@router.post("/devices/{serial}/rotate-token")
async def admin_rotate_token(
    serial: str,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    cfg = request.app.state.settings
    plain, token_hash = new_token()
    if not db.update_device_token(serial, token_hash):
        raise HTTPException(status_code=404, detail={"code": "device_not_found", "message": "Cihaz bulunamadı"})
    await hub.drop(serial, reason="token_rotated")
    db.set_device_offline(serial)
    record_audit(db, "admin", "device.rotate_token", device_serial=serial)
    base_url = resolve_public_url(db, cfg)
    install_cmd = f"curl -sSL '{base_url}/admin/agent/install.sh?device={serial}&token={plain}' | bash"
    return {"serial": serial, "token": plain, "install_command": install_cmd}


@router.delete("/devices/{serial}")
async def admin_delete_device(
    serial: str,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    hub = request.app.state.hub
    await hub.drop(serial, reason="deleted")
    if not db.delete_device(serial):
        raise HTTPException(status_code=404, detail={"code": "device_not_found", "message": "Cihaz bulunamadı"})
    record_audit(db, "admin", "device.delete", device_serial=serial)
    return {"ok": True}


@router.get("/devices/{serial}/screenshot")
async def admin_screenshot(
    serial: str,
    request: Request,
    _admin: str = Depends(require_admin),
) -> Response:
    drv = DeviceDriver(request.app.state.hub, request.app.state.db, serial, actor="admin")
    try:
        png = await drv.screencap_bytes()
    except DeviceOffline as exc:
        raise HTTPException(status_code=503, detail={"code": "device_offline", "message": str(exc)}) from exc
    except (CommandTimeout, CommandFailed) as exc:
        raise HTTPException(status_code=502, detail={"code": "command_failed", "message": str(exc)}) from exc
    if not png or len(png) < 24:
        raise HTTPException(status_code=502, detail={"code": "empty_screenshot", "message": "Cihaz boş ekran görüntüsü döndü (ADB bağlantısını kontrol edin)"})
    return Response(content=png, media_type="image/png")


@router.post("/devices/{serial}/command")
async def admin_send_command(
    serial: str,
    body: CommandRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    drv = DeviceDriver(request.app.state.hub, request.app.state.db, serial, actor="admin")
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


@router.post("/devices/{serial}/diagnostic")
async def admin_run_diagnostic(
    serial: str,
    request: Request,
    dry_run: bool = False,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    """Panelden tek tıkla 8 adımlı emirsiz MT5 deneme testi."""
    from gateway.skills.base import DeviceContext

    skill = request.app.state.skills.get("mt5")
    if skill is None:
        raise HTTPException(status_code=404, detail={"code": "skill_not_found", "message": "MT5 becerisi yüklü değil"})
    drv = DeviceDriver(request.app.state.hub, request.app.state.db, serial, actor="admin")
    ctx = DeviceContext(
        device_serial=serial,
        skill_name="mt5",
        client_id="admin",
        task_id="diag-admin",
        driver=drv,
        db=request.app.state.db,
        dry_run=dry_run,
        kill_switch_check=lambda _cid: request.app.state.db.get_setting("global_kill_switch", "0") == "1",
    )
    _, _, parsed = request.app.state.skills.validate("mt5", "diagnostic", {})
    res = await skill.run(ctx, "diagnostic", parsed)
    record_audit(request.app.state.db, "admin", "mt5.diagnostic", device_serial=serial, ok=res.ok)
    return {"ok": res.ok, **res.data}


# ---- Profiles (device_serial + skill_name) ----

@router.get("/profiles")
async def admin_list_profiles(
    request: Request,
    device: Optional[str] = None,
    skill: Optional[str] = None,
    _admin: str = Depends(require_admin),
) -> list[dict[str, Any]]:
    return request.app.state.db.list_profiles(device_serial=device, skill_name=skill)


@router.put("/profiles/{serial}/{skill}")
async def admin_upsert_profile(
    serial: str,
    skill: str,
    body: ProfileRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    prof = db.upsert_profile(serial, skill, body.data)
    record_audit(db, "admin", "profile.upsert", device_serial=serial, params={"skill": skill})
    return prof


@router.delete("/profiles/{serial}/{skill}")
async def admin_delete_profile(
    serial: str,
    skill: str,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    if not db.delete_profile(serial, skill):
        raise HTTPException(status_code=404, detail={"code": "profile_not_found", "message": "Profil bulunamadı"})
    record_audit(db, "admin", "profile.delete", device_serial=serial, params={"skill": skill})
    return {"ok": True}


# ---- Audit ----

@router.get("/audit")
async def admin_list_audit(
    request: Request,
    device: Optional[str] = None,
    limit: int = 100,
    _admin: str = Depends(require_admin),
) -> list[dict[str, Any]]:
    return request.app.state.db.list_audit(device_serial=device, limit=max(1, min(500, limit)))


# ---- Clients (API Keys) & Global Kill-Switch ----

@router.get("/clients")
async def admin_list_clients(request: Request, _admin: str = Depends(require_admin)) -> list[dict[str, Any]]:
    out = []
    for c in request.app.state.db.list_clients():
        item = dict(c)
        item.pop("api_key_hash", None)
        item.pop("webhook_secret", None)
        out.append(item)
    return out


@router.post("/clients", status_code=201)
async def admin_create_client(
    body: CreateClientRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    import secrets as _secrets

    db = request.app.state.db
    plain_key, key_hash = new_api_key()
    client_id = "cli-" + _secrets.token_hex(6)
    try:
        row = db.create_client(
            client_id,
            body.name,
            key_hash,
            scopes=body.scopes,
            allowed_devices=body.allowed_devices,
            webhook_url=body.webhook_url,
            webhook_secret=body.webhook_secret,
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail={"code": "client_exists", "message": "Bu proje adı zaten kayıtlı"}) from exc
    row.pop("api_key_hash", None)
    record_audit(db, "admin", "client.create", params={"name": body.name, "scopes": body.scopes})
    return {"client": row, "api_key": plain_key}


@router.delete("/clients/{client_id}")
async def admin_delete_client(
    client_id: str,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    if not db.delete_client(client_id):
        raise HTTPException(status_code=404, detail={"code": "client_not_found", "message": "İstemci bulunamadı"})
    record_audit(db, "admin", "client.delete", params={"client_id": client_id})
    return {"ok": True}


@router.post("/kill-switch")
async def admin_global_kill_switch(
    body: GlobalKillSwitchRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    db.set_setting("global_kill_switch", "1" if body.active else "0")
    record_audit(db, "admin", "kill_switch.global", params={"active": body.active})
    return {"ok": True, "scope": "global", "active": body.active}


# ---- Accounts (MT5 / Beceri Hesap Limitleri — manuel kayıt, E6) ----

@router.get("/accounts")
async def admin_list_accounts(
    request: Request,
    device: Optional[str] = None,
    _admin: str = Depends(require_admin),
) -> list[dict[str, Any]]:
    return request.app.state.db.list_accounts(device_serial=device)


@router.post("/accounts", status_code=201)
async def admin_create_account(
    body: CreateAccountRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    import secrets as _secrets

    db = request.app.state.db
    acc_id = "acc-" + _secrets.token_hex(6)
    acc = db.create_account(
        acc_id,
        body.device_serial,
        label=body.label,
        login=body.login,
        server=body.server,
        max_lot=body.max_lot,
        daily_max_orders=body.daily_max_orders,
        enabled=body.enabled,
    )
    record_audit(db, "admin", "account.create", device_serial=body.device_serial, params={"label": body.label, "max_lot": body.max_lot})
    return acc


@router.delete("/accounts/{account_id}")
async def admin_delete_account(
    account_id: str,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    if not db.delete_account(account_id):
        raise HTTPException(status_code=404, detail={"code": "account_not_found", "message": "Hesap bulunamadı"})
    record_audit(db, "admin", "account.delete", params={"account_id": account_id})
    return {"ok": True}


# ---- Settings (Kanonik Public URL + Sistem Durumu) ----

@router.get("/settings")
async def admin_get_settings(request: Request, _admin: str = Depends(require_admin)) -> dict[str, Any]:
    from gateway import __version__

    db = request.app.state.db
    cfg = request.app.state.settings
    public_url = resolve_public_url(db, cfg)
    ws_url = ("wss://" + public_url[8:] if public_url.startswith("https://") else "ws://" + public_url[7:] if public_url.startswith("http://") else public_url) + "/agent/v1/connect"
    repo = db.get_setting("github_repo", "").strip() or cfg.github_repo
    return {
        "public_url": public_url,
        "ws_url": ws_url,
        "global_kill_switch": db.get_setting("global_kill_switch", "0") == "1",
        "allow_live_orders": cfg.allow_live_orders,
        "skills": request.app.state.skills.names(),
        "version": __version__,
        "commit": resolve_app_commit(cfg),
        "github_repo": repo,
        "deploy_webhook_configured": bool(db.get_setting("deploy_webhook_url", "").strip()),
        "deploy_token_configured": bool(db.get_setting("deploy_webhook_token", "").strip()),
    }


@router.put("/settings")
async def admin_update_settings(
    body: UpdateSettingsRequest,
    request: Request,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    db = request.app.state.db
    changed: dict[str, Any] = {}
    if body.public_url is not None:
        url = body.public_url.strip().rstrip("/")
        if not (url.startswith("http://") or url.startswith("https://")):
            raise HTTPException(status_code=400, detail={"code": "invalid_url", "message": "URL http:// veya https:// ile başlamalı"})
        db.set_setting("public_url", url)
        changed["public_url"] = url
    if body.github_repo is not None:
        repo = body.github_repo.strip()
        if repo and "/" not in repo:
            raise HTTPException(status_code=400, detail={"code": "invalid_repo", "message": "Repo 'kullanici/repo' biçiminde olmalı"})
        db.set_setting("github_repo", repo)
        changed["github_repo"] = repo
    if body.deploy_webhook_url is not None:
        wh = body.deploy_webhook_url.strip()
        if wh and not (wh.startswith("http://") or wh.startswith("https://")):
            raise HTTPException(status_code=400, detail={"code": "invalid_webhook", "message": "Coolify Webhook URL http:// veya https:// ile başlamalı"})
        db.set_setting("deploy_webhook_url", wh)
        changed["deploy_webhook_configured"] = bool(wh)
    if body.deploy_webhook_token is not None:
        tok = body.deploy_webhook_token.strip()
        db.set_setting("deploy_webhook_token", tok)
        changed["deploy_token_configured"] = bool(tok)
    record_audit(db, "admin", "settings.update", params=changed)
    return await admin_get_settings(request, _admin)


@router.get("/update/check")
async def admin_check_update(request: Request, _admin: str = Depends(require_admin)) -> dict[str, Any]:
    """GitHub Releases (`latest`) ile çalışan sürümü karşılaştırır."""
    from gateway.updater import check_github_release

    db = request.app.state.db
    cfg = request.app.state.settings
    repo = db.get_setting("github_repo", "").strip() or cfg.github_repo
    try:
        return await check_github_release(repo, resolve_app_commit(cfg), github_token=cfg.github_token)
    except Exception as exc:
        raise HTTPException(status_code=502, detail={"code": "github_error", "message": str(exc)}) from exc


@router.post("/update/apply")
async def admin_apply_github_update(
    request: Request,
    force: bool = False,
    _admin: str = Depends(require_admin),
) -> dict[str, Any]:
    """Webhook olmadan doğrudan GitHub `latest` paketini indirir, eskiyi siler, yenisini kurar."""
    import asyncio
    import os
    from pathlib import Path
    from gateway.updater import apply_github_update

    db = request.app.state.db
    cfg = request.app.state.settings
    repo = db.get_setting("github_repo", "").strip() or cfg.github_repo
    target_dir = Path(cfg.data_dir) / "app" if cfg.data_dir != ":memory:" else Path("./data/app")

    try:
        res = await apply_github_update(
            repo,
            target_dir,
            resolve_app_commit(cfg),
            force=force,
            github_token=cfg.github_token,
        )
    except Exception as exc:
        record_audit(db, "admin", "update.apply", ok=False, error=str(exc))
        raise HTTPException(status_code=502, detail={"code": "update_failed", "message": str(exc)}) from exc

    record_audit(db, "admin", "update.apply", ok=True, params={"updated": res.get("updated"), "latest": res.get("latest_commit")})

    if res.get("updated") and cfg.env == "prod":
        async def _delayed_exit() -> None:
            await asyncio.sleep(1.0)
            os._exit(0)

        asyncio.create_task(_delayed_exit())

    return res


@router.post("/update/deploy")
async def admin_trigger_coolify_deploy(request: Request, _admin: str = Depends(require_admin)) -> dict[str, Any]:
    """Coolify Deploy Webhook URL'sini (varsa Bearer Token ile) tetikler."""
    import httpx

    db = request.app.state.db
    webhook_url = db.get_setting("deploy_webhook_url", "").strip()
    webhook_token = db.get_setting("deploy_webhook_token", "").strip()
    if not webhook_url:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "webhook_not_configured",
                "message": "Önce Ayarlar'dan Coolify Deploy Webhook URL'sini kaydedin.",
            },
        )

    headers: dict[str, str] = {"Accept": "application/json"}
    if webhook_token:
        headers["Authorization"] = f"Bearer {webhook_token}"

    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            # Coolify v4 Deploy Webhook resmi olarak GET kullanır; 405 gelirse POST deneriz
            resp = await client.get(webhook_url, headers=headers)
            if resp.status_code == 405:
                resp = await client.post(webhook_url, headers=headers)
    except Exception as exc:
        record_audit(db, "admin", "update.coolify_deploy", ok=False, error=str(exc))
        raise HTTPException(status_code=502, detail={"code": "coolify_unreachable", "message": f"Coolify'a ulaşılamadı: {exc}"}) from exc

    ok = 200 <= resp.status_code < 300
    body_text = ""
    deployment_uuid = ""
    try:
        body = resp.json()
        if isinstance(body, dict):
            body_text = str(body.get("message") or "")
            deployments = body.get("deployments") or []
            if deployments and isinstance(deployments[0], dict):
                deployment_uuid = str(deployments[0].get("deployment_uuid") or "")
                body_text = str(deployments[0].get("message") or body_text)
    except Exception:
        body_text = resp.text[:160].strip()

    record_audit(db, "admin", "update.coolify_deploy", ok=ok, error=None if ok else f"HTTP {resp.status_code}: {body_text}")
    if not ok:
        hint = " (Coolify API Token — Bearer alanını doldurun)" if resp.status_code == 401 else ""
        raise HTTPException(
            status_code=502,
            detail={
                "code": "coolify_error",
                "message": f"Coolify HTTP {resp.status_code}{': ' + body_text if body_text else ''}{hint}",
            },
        )

    return {
        "ok": True,
        "deployment_uuid": deployment_uuid,
        "previous_commit": resolve_app_commit(request.app.state.settings),
        "message": body_text or "Coolify deploy kuyruğa alındı.",
    }
