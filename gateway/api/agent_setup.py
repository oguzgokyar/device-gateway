"""Telefon ajanı indirme ve tek-satır Termux kurulum betiği uçları."""

from __future__ import annotations

import pathlib
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse

from gateway.config import resolve_public_url
from gateway.security.device_tokens import verify_token

router = APIRouter(tags=["agent-setup"])

_ROOT_DIR = pathlib.Path(__file__).resolve().parents[2]
_AGENT_FILE = _ROOT_DIR / "agent" / "phone_agent.py"
_INSTALL_TEMPLATE = _ROOT_DIR / "agent" / "install.sh"


def _ws_url_from_public(public_url: str) -> str:
    clean = public_url.rstrip("/")
    if clean.startswith("https://"):
        return "wss://" + clean[len("https://") :] + "/agent/v1/connect"
    if clean.startswith("http://"):
        return "ws://" + clean[len("http://") :] + "/agent/v1/connect"
    return clean + "/agent/v1/connect"


@router.get("/agent/v1/phone_agent.py")
async def download_phone_agent() -> FileResponse:
    if not _AGENT_FILE.exists():
        raise HTTPException(status_code=404, detail="phone_agent.py bulunamadı")
    return FileResponse(str(_AGENT_FILE), media_type="text/x-python", filename="phone_agent.py")


@router.get("/admin/agent/install.sh")
async def get_install_script(
    request: Request,
    device: str,
    token: str = "",
    model: str = "",
) -> Response:
    """Cihaza özel token dosyası (`chmod 600`) içeren tek-satır kurulum betiği."""
    db = request.app.state.db
    cfg = request.app.state.settings

    dev = db.get_device_by_serial(device)
    if dev is None or not verify_token(token, dev["token_hash"]):
        raise HTTPException(status_code=401, detail="Geçersiz cihaz veya token")

    if not _INSTALL_TEMPLATE.exists():
        raise HTTPException(status_code=500, detail="install.sh şablonu bulunamadı")

    http_url = resolve_public_url(db, cfg)
    ws_url = _ws_url_from_public(http_url)
    device_model = model or dev.get("model") or "Android"

    script = (
        _INSTALL_TEMPLATE.read_text(encoding="utf-8")
        .replace("__HTTP_URL__", http_url)
        .replace("__WS_URL__", ws_url)
        .replace("__DEVICE_SERIAL__", device)
        .replace("__DEVICE_MODEL__", device_model)
        .replace("__DEVICE_TOKEN__", token)
    )
    return Response(content=script, media_type="text/plain; charset=utf-8")
