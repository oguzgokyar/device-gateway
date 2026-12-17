"""Device inventory, USB scan, live capture, AOA test, and click-to-calibrate routes."""

import cv2
from typing import Optional
from fastapi import APIRouter, HTTPException, Request, Response
from api.db import RecordInUseError
from api.schemas import CalibrationUpdate, DeviceCreate, DeviceOut, DeviceScanItem

router = APIRouter(prefix="/api/devices", tags=["devices"])


@router.get("", response_model=list[DeviceOut])
async def list_devices(request: Request):
    return request.app.state.db.list_devices()


@router.post("/scan", response_model=list[DeviceScanItem])
async def scan_devices(request: Request):
    return request.app.state.dm.scan_usb()


@router.post("", response_model=DeviceOut)
async def create_device(request: Request, body: DeviceCreate):
    db = request.app.state.db
    ws = request.app.state.ws
    dev = db.create_device(body.model_dump())
    db.add_log(f"Device registered: {dev['name']} ({dev['usb_vid']}:{dev['usb_pid']})", device_id=dev["id"])
    await ws.broadcast("devices_changed", db.list_devices())
    return dev


@router.delete("/{device_id}")
async def delete_device(request: Request, device_id: int):
    db = request.app.state.db
    ws = request.app.state.ws
    try:
        deleted = db.delete_device(device_id)
    except RecordInUseError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if not deleted:
        raise HTTPException(status_code=404, detail="Device not found")
    await ws.broadcast("devices_changed", db.list_devices())
    return {"deleted": True}


@router.get("/{device_id}/screenshot")
async def get_device_screenshot(request: Request, device_id: int):
    try:
        frame, _ = await request.app.state.dm.capture_screen(device_id)
        ok, buf = cv2.imencode(".png", frame)
        if not ok:
            raise RuntimeError("PNG encode failed")
        return Response(content=buf.tobytes(), media_type="image/png")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/{device_id}/test-aoa")
async def test_device_aoa(request: Request, device_id: int):
    try:
        res = await request.app.state.dm.test_aoa(device_id)
        await request.app.state.ws.broadcast("devices_changed", request.app.state.db.list_devices())
        return res
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/{device_id}/calibrate")
async def calibrate_device(request: Request, device_id: int, body: CalibrationUpdate):
    try:
        res = request.app.state.dm.update_calibration(device_id, body.key, body.x, body.y)
        request.app.state.db.add_log(
            f"Calibrated {body.key} -> ({body.x}, {body.y})", device_id=device_id
        )
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{device_id}/sync-positions")
async def sync_device_positions(request: Request, device_id: int):
    try:
        res = await request.app.state.dm.sync_live_positions(device_id)
        return res
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc


@router.get("/{device_id}/live-positions")
async def get_device_live_positions(request: Request, device_id: int):
    try:
        res = await request.app.state.dm.sync_live_positions(device_id)
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{device_id}/close-position")
async def close_device_position(
    request: Request,
    device_id: int,
    symbol: Optional[str] = None,
    lot: Optional[float] = None,
    side: Optional[str] = None,
):
    try:
        if request.headers.get("content-type") == "application/json":
            try:
                body = await request.json()
                symbol = body.get("symbol", symbol)
                lot = body.get("lot", lot)
                side = body.get("side", side)
            except Exception:
                pass
        res = await request.app.state.dm.close_position_async(device_id, symbol=symbol, lot=lot, side=side)
        return res
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc


@router.post("/{device_id}/tap")
async def tap_device(request: Request, device_id: int, x: int = 540, y: int = 1435, dwell_ms: int = 90):
    try:
        dm = request.app.state.dm
        dev = dm.db.get_device(device_id)
        if not dev:
            raise HTTPException(status_code=404, detail="Device not found")
        serial = dev.get("serial")
        if dm._is_remote_agent(dev) and dm.agent_hub:
            res = await dm.agent_hub.send_command(serial, "TAP", {"x": x, "y": y, "dwell_ms": dwell_ms}, timeout=5.0)
            return res
        drv, _ = dm._get_touch_driver(dev)
        drv.tap(x, y, dwell_ms=dwell_ms)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{device_id}/type")
async def type_device(request: Request, device_id: int, text: str):
    try:
        dm = request.app.state.dm
        dev = dm.db.get_device(device_id)
        if not dev:
            raise HTTPException(status_code=404, detail="Device not found")
        serial = dev.get("serial")
        if dm._is_remote_agent(dev) and dm.agent_hub:
            res = await dm.agent_hub.send_command(serial, "TYPE", {"text": text}, timeout=5.0)
            return res
        drv, _ = dm._get_touch_driver(dev)
        drv.type_text(text)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/{device_id}/profile")
async def get_device_profile(request: Request, device_id: int):
    try:
        return request.app.state.dm.get_profile(device_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/{device_id}/profile")
async def update_device_profile(request: Request, device_id: int):
    try:
        body = await request.json()
        res = request.app.state.dm.save_profile(device_id, body)
        request.app.state.db.add_log(f"Cihaz #{device_id} profili güncellendi", device_id=device_id)
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{device_id}/calibrate-keyboard")
async def calibrate_device_keyboard(request: Request, device_id: int):
    try:
        res = await request.app.state.dm.calibrate_keyboard_async(device_id)
        return res
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}") from exc


@router.post("/{device_id}/test-keypad")
async def test_device_keypad(request: Request, device_id: int, sample_text: str = "3550.00"):
    try:
        res = await request.app.state.dm.test_keypad_async(device_id, sample_text=sample_text)
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/{device_id}/dry-run-test")
async def run_device_dry_run_test(request: Request, device_id: int):
    try:
        res = await request.app.state.dm.run_dry_run_diagnostics(device_id)
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
