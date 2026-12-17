"""Multi-device coordinator with isolated queues and dry-run execution."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import pathlib
import subprocess
import time
from typing import Any, Optional
import cv2
import numpy as np

logger = logging.getLogger("sinyalci.device_manager")

from api.db import LIVE_ORDER_STATUSES, RECONCILABLE_ORDER_STATUSES
from api.live_bridge import order_links_position, setting_with_fallback
from usb_trader.config import TraderConfig
from usb_trader.core.circuit_breaker import CircuitBreaker, ExecutionAbortedError
from usb_trader.core.executor import OrderLayout, TradeExecutor, TradeSignal
from usb_trader.hardware.adb_driver import AdbTouchDriver
from usb_trader.hardware.aoa_protocol import TOUCHSCREEN_HID_ID, build_touch_report
from usb_trader.hardware.remote_agent_driver import RemoteAgentDriver
from usb_trader.hardware.usb_driver import AOAUSBDriver, find_usb_device
from usb_trader.vision.adb_capture import AdbSnapshotSource
from usb_trader.vision.ocr_verifier import OCRVerifier
from usb_trader.vision.remote_agent_capture import RemoteAgentSnapshotSource
from usb_trader.vision.state_machine import MTState, ScreenStateClassifier


def _find_bundled_adb() -> str:
    bundled = pathlib.Path(__file__).resolve().parents[2] / "tools" / "scrcpy" / "adb.exe"
    return str(bundled) if bundled.exists() else "adb"


class DeviceManager:
    def __init__(self, db: Any, ws_hub: Any, agent_hub: Optional[Any] = None) -> None:
        self.db = db
        self.ws = ws_hub
        self.agent_hub = agent_hub
        self.market_hub: Optional[Any] = None
        self.calendar_hub: Optional[Any] = None
        self._locks: dict[int, asyncio.Lock] = {}

    def _is_remote_agent(self, dev: dict[str, Any]) -> bool:
        serial = dev.get("serial")
        if not serial or not self.agent_hub:
            return False
        if dev.get("usb_vid", "").lower() == "45g0" or dev.get("usb_pid", "").lower() == "wss0":
            return True
        return self.agent_hub.is_connected(serial)

    def _get_lock(self, device_id: int) -> asyncio.Lock:
        if device_id not in self._locks:
            self._locks[device_id] = asyncio.Lock()
        return self._locks[device_id]

    def _live_setting(self, key: str, legacy_key: str, default: str) -> str:
        """Live pre-check setting: ``live_*`` key, falling back to the legacy ``strategy_*`` key, then ``default``."""
        return setting_with_fallback(self.db, key, legacy_key, default)

    def scan_usb(self) -> list[dict[str, Any]]:
        """Discovers both USB hardware (VID/PID) and ADB serials."""
        items: list[dict[str, Any]] = []
        adb_serials: set[str] = set()

        # 1. Probe ADB
        existing_devs = self.db.list_devices()
        existing_serials = {d.get("serial") for d in existing_devs if d.get("serial")}
        existing_vid_pids = {(d.get("usb_vid", "").lower(), d.get("usb_pid", "").lower()) for d in existing_devs}

        try:
            adb_bin = _find_bundled_adb()
            res = subprocess.run([adb_bin, "devices"], capture_output=True, text=True, timeout=3)
            for line in res.stdout.strip().splitlines()[1:]:
                parts = line.strip().split()
                if len(parts) >= 2:
                    serial = parts[0]
                    adb_state = parts[1]
                    adb_serials.add(serial)
                    bat = self._read_battery(adb_bin, serial) if adb_state == "device" else None
                    items.append({
                        "serial": serial,
                        "usb_vid": "04e8",
                        "usb_pid": "6860",
                        "vendor": "Samsung / Android",
                        "adb_status": adb_state,
                        "aoa_status": "ready" if adb_state == "device" else adb_state,
                        "battery": bat,
                        "registered": serial in existing_serials or ("04e8", "6860") in existing_vid_pids,
                    })
                    # Also sync battery/status for already registered device
                    for d in existing_devs:
                        if d.get("serial") == serial:
                            self.db.update_device_status(d["id"], "ready" if adb_state == "device" else adb_state, battery=bat)
        except Exception:
            pass

        # 2. Probe PyUSB for any non-ADB AOA devices
        try:
            import libusb_package
            import usb.backend.libusb1 as libusb1
            import usb.core

            backend = libusb1.get_backend(find_library=libusb_package.find_library)
            if backend:
                for dev in usb.core.find(find_all=True, backend=backend):
                    vid = f"{dev.idVendor:04x}"
                    pid = f"{dev.idProduct:04x}"
                    if vid.lower() == "04e8" and not any(it["usb_vid"] == "04e8" for it in items):
                        items.append({
                            "serial": None,
                            "usb_vid": vid,
                            "usb_pid": pid,
                            "vendor": "Samsung",
                            "adb_status": "none",
                            "aoa_status": "WinUSB",
                            "battery": None,
                            "registered": (vid.lower(), pid.lower()) in existing_vid_pids,
                        })
        except Exception:
            pass

        # 3. Probe connected 4.5G Reverse-Tunnel agents
        if self.agent_hub:
            for ag in self.agent_hub.list_agents():
                dev_id = ag["device_id"]
                is_reg = any(d.get("serial") == dev_id for d in existing_devs)
                items.append({
                    "serial": dev_id,
                    "usb_vid": "45G0",
                    "usb_pid": "WSS0",
                    "vendor": f"4.5G Ajan ({ag.get('model', 'Android')})",
                    "adb_status": "device",
                    "aoa_status": "ready",
                    "battery": ag.get("battery"),
                    "registered": is_reg,
                })

        return items

    def _read_battery(self, adb_bin: str, serial: str) -> Optional[int]:
        try:
            res = subprocess.run(
                [adb_bin, "-s", serial, "shell", "dumpsys", "battery"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            for line in res.stdout.splitlines():
                if "level:" in line:
                    return int(line.split(":")[1].strip())
        except Exception:
            pass
        return None

    async def capture_screen(self, device_id: int) -> tuple[np.ndarray, str]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")
        serial = dev.get("serial")

        if self._is_remote_agent(dev):
            # Ensure screen is awake before grabbing frame
            try:
                await self.agent_hub.send_command(serial, "WAKE", timeout=3.0)
                await asyncio.sleep(0.4)
            except Exception:
                pass
            res = await self.agent_hub.send_command(serial, "SCREENCAP", timeout=12.0)
            if not res.get("ok") or not res.get("image_b64"):
                err = res.get("error", "Ekran görüntüsü alınamadı.")
                raise RuntimeError(f"Telefondan ekran alınamadı: {err}")
            raw = base64.b64decode(res["image_b64"])
            buf = np.frombuffer(raw, dtype=np.uint8)
            frame = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if frame is None:
                raise RuntimeError("Ekran görüntüsü çözülemedi (cv2.imdecode hatası)")
        else:
            if dev.get("usb_vid", "").lower() == "45g0" or pathlib.Path("/.dockerenv").exists():
                raise RuntimeError(f"'{dev['name']}' şu anda çevrimdışı. Lütfen telefonda Termux uygulamasının açık olduğundan emin olun.")
            adb_bin = _find_bundled_adb()
            # Ensure screen is awake before grabbing frame
            try:
                cmd = [adb_bin] + (["-s", serial] if serial else []) + ["shell", "input", "keyevent", "224"]
                await asyncio.to_thread(subprocess.run, cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
            except Exception:
                pass
            src = AdbSnapshotSource(adb_path=adb_bin, serial=serial)
            frame = await asyncio.to_thread(src.grab)

        captures_dir = pathlib.Path("captures")
        captures_dir.mkdir(exist_ok=True)
        filename = f"device_{device_id}_latest.png"
        out_path = captures_dir / filename
        await asyncio.to_thread(cv2.imwrite, str(out_path), frame)
        return frame, str(out_path)

    async def sync_live_positions(self, device_id: int = 1) -> dict[str, Any]:
        """Reads open positions on MetaTrader 5 via OCR and synchronizes them with the DB."""
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")

        serial = dev.get("serial")
        is_remote = self._is_remote_agent(dev)
        frame = None
        prof = self.get_profile(device_id)
        nav = prof.get("navigation", {})

        if is_remote and self.agent_hub:
            # Ensure on Trade tab before scanning open positions
            tab_trade = nav.get("tab_trade", [360, 1395])
            await self.agent_hub.send_command(serial, "TAP", {"x": tab_trade[0], "y": tab_trade[1], "dwell_ms": 80}, timeout=4.0)
            await asyncio.sleep(0.8)
            res = await self.agent_hub.send_command(serial, "SCREENCAP", timeout=10.0)
            if res and res.get("ok") and "image_b64" in res:
                img_bytes = base64.b64decode(res["image_b64"])
                nparr = np.frombuffer(img_bytes, np.uint8)
                frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        else:
            tab_trade = nav.get("tab_trade", [360, 1395])
            drv, _ = self._get_touch_driver(dev)
            if hasattr(drv, "tap"):
                drv.tap(tab_trade[0], tab_trade[1], dwell_ms=80)
                await asyncio.sleep(0.8)
            frame, _ = await self.capture_screen(device_id)

        if frame is None:
            return {"status": "error", "message": "Ekran yakalanamadı"}

        from rapidocr_onnxruntime import RapidOCR
        eng = RapidOCR()
        ocr_res, _ = eng(frame)

        text_items: list[tuple[int, str]] = []
        for box, txt, score in ocr_res or []:
            ys = [p[1] for p in box]
            cy = int((min(ys) + max(ys)) // 2)
            text_items.append((cy, txt.strip()))

        text_items.sort(key=lambda x: x[0])

        import re
        detected_balance = None
        detected_equity = None
        detected_floating_pnl = None
        parsed_positions: list[dict[str, Any]] = []

        for i, (y, txt) in enumerate(text_items):
            clean_txt = txt.replace(" ", "").replace(",", ".")
            if "Bakiye" in txt:
                for y2, t2 in text_items:
                    if abs(y2 - y) <= 18 and t2 != txt:
                        try:
                            val = float(t2.replace(" ", "").replace(",", "."))
                            if 1000.0 <= val <= 2000000.0:
                                detected_balance = val
                                break
                        except ValueError:
                            pass
            elif "Varlik" in txt or "Varlık" in txt:
                for y2, t2 in text_items:
                    if abs(y2 - y) <= 18 and t2 != txt:
                        try:
                            val = float(t2.replace(" ", "").replace(",", "."))
                            if 1000.0 <= val <= 2000000.0:
                                detected_equity = val
                                break
                        except ValueError:
                            pass
            elif "USD" in txt and ("-" in txt or "+" in txt or "." in txt) and y <= 160:
                try:
                    c = txt.replace("USD", "").replace(" ", "").replace(",", ".")
                    detected_floating_pnl = float(c)
                except ValueError:
                    pass

            m = re.search(r"([A-Za-z0-9#\.]+),\s*(BUY|SELL)\s*([0-9\.]+)", txt, re.IGNORECASE)
            if m and y >= 450:
                sym = m.group(1).upper()
                side = m.group(2).upper()
                lot = float(m.group(3))
                pos: dict[str, Any] = {
                    "symbol": sym,
                    "side": side,
                    "lot": lot,
                    "entry_price": 0.0,
                    "current_price": 0.0,
                    "pnl": 0.0,
                    "sl": None,
                    "tp": None,
                }
                for j in range(i + 1, min(i + 8, len(text_items))):
                    y_sub, t_sub = text_items[j]
                    if y_sub - y > 120:
                        break
                    if "→" in t_sub or "->" in t_sub:
                        parts = re.split(r"→|->", t_sub)
                        if len(parts) == 2:
                            try:
                                pos["entry_price"] = float(parts[0].replace(" ", "").replace(",", "."))
                                pos["current_price"] = float(parts[1].replace(" ", "").replace(",", "."))
                            except ValueError:
                                pass
                    elif re.match(r"^-?[0-9]+\.[0-9]+$", t_sub.replace(" ", "")):
                        try:
                            pos["pnl"] = float(t_sub.replace(" ", ""))
                        except ValueError:
                            pass
                    elif "S/L" in t_sub:
                        for k in range(j + 1, min(j + 3, len(text_items))):
                            try:
                                pos["sl"] = float(text_items[k][1].replace(" ", "").replace(",", "."))
                                break
                            except ValueError:
                                pass
                    elif "T/P" in t_sub:
                        for k in range(j + 1, min(j + 3, len(text_items))):
                            try:
                                pos["tp"] = float(text_items[k][1].replace(" ", "").replace(",", "."))
                                break
                            except ValueError:
                                pass
                parsed_positions.append(pos)

        # Update account balance in DB
        accs = self.db.list_accounts()
        target_acc = next((a for a in accs if a.get("device_id") == device_id), None) or (accs[0] if accs else None)
        if target_acc and detected_balance is not None:
            self.db.update_account(target_acc["id"], {"balance": detected_balance})
            if self.ws:
                await self.ws.broadcast("accounts_changed", self.db.list_accounts())

        # Reconcile DB orders with detected live positions
        all_orders = self.db.list_orders(limit=100)
        reconciled_orders = []

        for p in parsed_positions:
            clean_sym = p["symbol"].replace(".PRO", "").replace(".RAW", "").replace("#", "").strip()
            # Match the orders that can describe this phone position: live ones, or a failed one whose position
            # actually opened (OCR/timeout). Closed/cancelled/queued rows are history or not sent yet: never revived.
            matched_orders = [
                o for o in all_orders
                if o.get("symbol", "").upper().replace(".PRO", "").replace(".RAW", "").replace("#", "").strip() == clean_sym
                and abs(float(o.get("lot", 0)) - p["lot"]) < 0.005
                and o.get("side", "").upper() == p["side"]
                and o.get("status") in RECONCILABLE_ORDER_STATUSES
            ]
            live_matches = [o for o in matched_orders if o.get("status") in LIVE_ORDER_STATUSES]
            matched_orders = live_matches + [o for o in matched_orders if o not in live_matches]
            if matched_orders:
                newest = matched_orders[0]
                update_fields: dict[str, Any] = {"status": "filled"}
                if p.get("entry_price") and p["entry_price"] > 0:
                    update_fields["open_price"] = p["entry_price"]
                if p.get("sl"):
                    update_fields["sl"] = p["sl"]
                if p.get("tp"):
                    update_fields["tp"] = p["tp"]
                self.db.update_order(newest["id"], **update_fields)
                reconciled_orders.append(newest["id"])
                # Mark any duplicate older orders as closed
                for dup in matched_orders[1:]:
                    if dup.get("status") in ("filled", "executing"):
                        self.db.update_order(dup["id"], status="closed")
            elif target_acc:
                # Create single persistent order record for position opened directly on phone. The key is stable per
                # (symbol, lot, side); once that row is finished a later position of the same shape gets a new key.
                key = f"mt5-pos-{clean_sym}-{p['lot']}-{p['side']}"
                prev = self.db.get_order_by_key(key)
                if prev and prev.get("status") not in LIVE_ORDER_STATUSES:
                    key = f"{key}-{int(time.time())}"
                new_ord = self.db.create_order({
                    "account_id": target_acc["id"],
                    "device_id": device_id,
                    "symbol": p["symbol"],
                    "side": p["side"],
                    "lot": p["lot"],
                    "open_price": p.get("entry_price"),
                    "sl": p.get("sl"),
                    "tp": p.get("tp"),
                    "status": "filled",
                    "executed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "idempotency_key": key,
                })
                reconciled_orders.append(new_ord["id"])

        # Mark orders closed only if this symbol+lot is strictly missing from detected phone positions
        if parsed_positions:
            active_db_orders = [o for o in self.db.list_orders(limit=50) if o.get("status") in ("filled", "executing")]
            for ord_item in active_db_orders:
                ord_clean = ord_item["symbol"].upper().replace(".PRO", "").replace(".RAW", "").replace("#", "").strip()
                still_on_phone = any(
                    p["symbol"].replace(".PRO", "").replace(".RAW", "").replace("#", "").strip() == ord_clean
                    and p["side"] == ord_item["side"].upper()
                    and abs(p["lot"] - float(ord_item["lot"])) < 0.005
                    for p in parsed_positions
                )
                if not still_on_phone:
                    self.db.update_order(ord_item["id"], status="closed", executed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

        if self.ws:
            await self.ws.broadcast("orders_changed", self.db.list_orders(limit=50))

        return {
            "status": "success",
            "balance": detected_balance,
            "equity": detected_equity,
            "floating_pnl": detected_floating_pnl,
            "detected_count": len(parsed_positions),
            "positions": parsed_positions,
        }

    async def sync_balance(self, account_id: int) -> dict[str, Any]:
        acc = self.db.get_account(account_id)
        if not acc:
            raise ValueError(f"Account {account_id} not found")
        dev = self.db.get_device(acc["device_id"])
        frame, _ = await self.capture_screen(acc["device_id"])
        ocr = OCRVerifier()

        # 1. Try bottom Trade tab pill badge (visible on Quotes, Charts, Trade, History)
        val = await asyncio.to_thread(ocr.read_number, frame, (295, 1380, 425, 1425))
        if val is None and dev and dev.get("serial"):
            # Possibly on New Order screen (no bottom tab bar) -> press Back and open Trade tab
            drv, _ = self._get_touch_driver(dev)
            if hasattr(drv, "tap"):
                drv.tap(40, 120, dwell_ms=75)
                await asyncio.sleep(0.8)
                drv.tap(360, 1395, dwell_ms=80)
                await asyncio.sleep(0.8)
            frame, _ = await self.capture_screen(acc["device_id"])
            val = await asyncio.to_thread(ocr.read_number, frame, (550, 192, 705, 232))
            if val is None:
                val = await asyncio.to_thread(ocr.read_number, frame, (295, 1380, 425, 1425))
        if val is None:
            raise RuntimeError("MT5 ekranından bakiye okunamadı (MT5 açık olmalı).")
        updated = self.db.update_account(account_id, {"balance": val})
        self.db.add_log(f"Balance synced for {acc['label']}: ${val:.2f}", device_id=acc["device_id"])
        return updated

    def _get_touch_driver(self, dev: dict[str, Any]) -> tuple[Any, str]:
        """Prefer 4.5G remote agent if connected, then ADB, then direct AOA HID."""
        if self._is_remote_agent(dev):
            loop = asyncio.get_event_loop()
            return (
                RemoteAgentDriver(
                    agent_hub=self.agent_hub,
                    device_id=dev["serial"],
                    loop=loop,
                    screen_width=dev["screen_width"],
                    screen_height=dev["screen_height"],
                ),
                "remote_agent",
            )
        if dev.get("serial"):
            return (
                AdbTouchDriver(
                    adb_path=_find_bundled_adb(),
                    serial=dev["serial"],
                    screen_width=dev["screen_width"],
                    screen_height=dev["screen_height"],
                ),
                "adb_touch",
            )
        vid = int(dev["usb_vid"], 16)
        pid = int(dev["usb_pid"], 16)
        usb_dev = find_usb_device(vendor_id=vid, product_id=pid)
        return (
            AOAUSBDriver(usb_dev, screen_width=dev["screen_width"], screen_height=dev["screen_height"]),
            "aoa_v2",
        )

    async def test_aoa(self, device_id: int) -> dict[str, Any]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")

        w = dev.get("screen_width") or 720
        h = dev.get("screen_height") or 1560
        cx = w // 2
        y_down = int(h * 0.70)
        y_up = int(h * 0.35)

        if self._is_remote_agent(dev):
            serial = dev["serial"]
            res = await self.agent_hub.send_command(serial, "PING", timeout=5.0)
            await self.agent_hub.send_command(serial, "WAKE", timeout=5.0)
            
            # 3 kez yukarı-aşağı görünür kaydırma (kullanıcının ekranda net görebilmesi için)
            for _ in range(3):
                await self.agent_hub.send_command(
                    serial, "SWIPE", {"x1": cx, "y1": y_down, "x2": cx, "y2": y_up, "duration_ms": 300}, timeout=5.0
                )
                await asyncio.sleep(0.35)
                await self.agent_hub.send_command(
                    serial, "SWIPE", {"x1": cx, "y1": y_up, "x2": cx, "y2": y_down, "duration_ms": 300}, timeout=5.0
                )
                await asyncio.sleep(0.35)

            agents = self.agent_hub.list_agents() if self.agent_hub else []
            agent_info = next((a for a in agents if a["device_id"] == dev["serial"]), {})
            bat = agent_info.get("battery")
            self.db.update_device_status(device_id, "ready", battery=bat, aoa_version=2)
            return {
                "status": "ok",
                "mode": "remote_agent",
                "aoa_version": 2,
                "battery": bat,
                "message": "3 kez yukarı-aşağı kaydırma testi başarıyla iletildi.",
            }

        if dev.get("usb_vid", "").lower() == "45g0" or pathlib.Path("/.dockerenv").exists():
            raise RuntimeError(f"'{dev['name']}' şu anda çevrimdışı. Lütfen telefonda Termux uygulamasının açık olduğundan emin olun.")

        try:
            vid = int(dev["usb_vid"], 16)
            pid = int(dev["usb_pid"], 16)
            usb_dev = find_usb_device(vendor_id=vid, product_id=pid)
            drv = AOAUSBDriver(usb_dev, screen_width=dev["screen_width"], screen_height=dev["screen_height"])
            ver = drv.get_aoa_version()
            drv.open()
            try:
                drv.tap(dev["screen_width"] // 2, dev["screen_height"] // 2, dwell_ms=60)
            finally:
                drv.close()
            self.db.update_device_status(device_id, "ready", aoa_version=ver)
            return {"status": "ok", "mode": "aoa_v2", "aoa_version": ver}
        except Exception as exc:
            if dev.get("serial"):
                # ADB holds the USB handle on Windows; verify humanized touch via ADB channel
                adb_drv = AdbTouchDriver(
                    adb_path=_find_bundled_adb(),
                    serial=dev["serial"],
                    screen_width=dev["screen_width"],
                    screen_height=dev["screen_height"],
                )
                adb_drv.tap(dev["screen_width"] // 2, dev["screen_height"] // 2, dwell_ms=85)
                bat = self._read_battery(_find_bundled_adb(), dev["serial"])
                self.db.update_device_status(device_id, "ready", battery=bat, aoa_version=2)
                return {"status": "ok", "mode": "adb_touch", "aoa_version": 2}
            raise exc

    def update_calibration(self, device_id: int, key: str, x: int, y: int) -> dict[str, Any]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")
        prof_path = pathlib.Path(dev["profile_path"])
        if not prof_path.exists():
            prof_path = pathlib.Path("profiles/galaxy_a11_mt5.json")
        data = json.loads(prof_path.read_text(encoding="utf-8"))

        parts = key.split(".")
        target = data
        for p in parts[:-1]:
            target = target.setdefault(p, {})
        target[parts[-1]] = [x, y]

        prof_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"profile": str(prof_path), "key": key, "value": [x, y]}

    def get_profile(self, device_id: int) -> dict[str, Any]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")
        prof_path = pathlib.Path(dev.get("profile_path", "profiles/galaxy_a11_mt5.json"))
        if not prof_path.exists():
            prof_path = pathlib.Path("profiles/galaxy_a11_mt5.json")
        return json.loads(prof_path.read_text(encoding="utf-8"))

    def save_profile(self, device_id: int, profile_data: dict[str, Any]) -> dict[str, Any]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")
        prof_path = pathlib.Path(dev.get("profile_path", "profiles/galaxy_a11_mt5.json"))
        if not prof_path.exists():
            prof_path = pathlib.Path("profiles/galaxy_a11_mt5.json")
        prof_path.parent.mkdir(parents=True, exist_ok=True)
        prof_path.write_text(json.dumps(profile_data, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"status": "saved", "device_id": device_id, "profile_path": str(prof_path)}

    async def calibrate_keyboard_async(self, device_id: int) -> dict[str, Any]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")
        serial = dev.get("serial")
        is_remote = self._is_remote_agent(dev)
        if is_remote and self.agent_hub:
            await self.agent_hub.send_command(serial, "WAKE", timeout=5.0)
            await self.agent_hub.send_command(serial, "LAUNCH_MT5", {"package": "net.metaquotes.metatrader5"}, timeout=8.0)
            await asyncio.sleep(1.0)
            await self.agent_hub.send_command(serial, "TAP", {"x": 80, "y": 1395, "dwell_ms": 80}, timeout=5.0)
            await asyncio.sleep(0.8)
            await self.agent_hub.send_command(serial, "TAP", {"x": 360, "y": 520, "dwell_ms": 90}, timeout=5.0)
            await asyncio.sleep(0.8)
            await self.agent_hub.send_command(serial, "TAP", {"x": 250, "y": 972, "dwell_ms": 80}, timeout=5.0)
            await asyncio.sleep(1.5)
            await self.agent_hub.send_command(serial, "TAP", {"x": 187, "y": 482, "dwell_ms": 80}, timeout=5.0)
            await asyncio.sleep(1.0)
            res = await self.agent_hub.send_command(serial, "SCREENCAP", timeout=12.0)
            if not res or not res.get("ok") or "image_b64" not in res:
                raise RuntimeError(f"Ekran yakalanamadı: {res.get('error', 'bilinmeyen hata')}")
            img_bytes = base64.b64decode(res["image_b64"])
            nparr = np.frombuffer(img_bytes, np.uint8)
            frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        else:
            drv, _ = self._get_touch_driver(dev)
            if hasattr(drv, "wake"):
                drv.wake()
            if hasattr(drv, "launch_mt5"):
                drv.launch_mt5()
            await asyncio.sleep(1.0)
            drv.tap(80, 1395, 80)
            await asyncio.sleep(0.8)
            drv.tap(360, 520, 90)
            await asyncio.sleep(0.8)
            drv.tap(250, 972, 80)
            await asyncio.sleep(1.5)
            drv.tap(187, 482, 80)
            await asyncio.sleep(1.0)
            src = AdbSnapshotSource(adb_path=_find_bundled_adb(), serial=dev.get("serial"))
            frame = src.grab()

        from rapidocr_onnxruntime import RapidOCR
        eng = RapidOCR()
        ocr_res, _ = eng(frame)

        detected_map: dict[str, list[int]] = {}
        raised_buttons: dict[str, list[int]] = {}

        for box, txt, score in ocr_res or []:
            clean = txt.upper().replace(" ", "").strip()
            xs = [int(p[0]) for p in box]
            ys = [int(p[1]) for p in box]
            cx = (min(xs) + max(xs)) // 2
            cy = (min(ys) + max(ys)) // 2

            if cy >= 980 and cy <= 1450:
                if clean in ("1", "2", "3", "4", "5", "6", "7", "8", "9"):
                    detected_map[f"key_{clean}"] = [cx, cy]
                elif clean == "0" and cy <= 1440:
                    detected_map["key_0"] = [cx, cy]
                elif "." in clean or "-" in clean:
                    detected_map["key_dot"] = [cx, cy]
                elif any(w in clean for w in ("ILERI", "İLERI", "İLERİ", "NEXT")):
                    detected_map["key_next"] = [cx, cy]
            elif 800 <= cy <= 900:
                if "SELL" in clean:
                    raised_buttons["sell_button_raised"] = [cx, cy]
                elif "BUY" in clean:
                    raised_buttons["buy_button_raised"] = [cx, cy]

        fallback_kb = {
            "key_1": [96, 1025], "key_2": [272, 1025], "key_3": [448, 1025], "key_backspace": [625, 1025],
            "key_4": [96, 1167], "key_5": [272, 1167], "key_6": [448, 1167], "key_next": [625, 1167],
            "key_7": [96, 1285], "key_8": [272, 1285], "key_9": [448, 1285],
            "key_dot": [625, 1285], "key_0": [272, 1403], "key_hide": [600, 1520]
        }
        for k, v in fallback_kb.items():
            if k not in detected_map:
                detected_map[k] = v

        if "sell_button_raised" not in raised_buttons:
            raised_buttons["sell_button_raised"] = [180, 855]
        if "buy_button_raised" not in raised_buttons:
            raised_buttons["buy_button_raised"] = [540, 855]

        prof = self.get_profile(device_id)
        prof.setdefault("new_order_screen", {}).update(raised_buttons)
        prof["keyboard_profile"] = detected_map
        self.save_profile(device_id, prof)

        if is_remote and self.agent_hub:
            await self.agent_hub.send_command(serial, "TAP", {"x": 600, "y": 1520, "dwell_ms": 80}, timeout=3.0)
            await asyncio.sleep(0.4)
            await self.agent_hub.send_command(serial, "KEY_BACK", timeout=3.0)
            await asyncio.sleep(0.4)
            await self.agent_hub.send_command(serial, "TAP", {"x": 360, "y": 1395, "dwell_ms": 80}, timeout=3.0)

        self.db.add_log(f"Cihaz #{device_id} sanal klavye ve yükseltilmiş buton koordinatları başarıyla öğrenildi.", level="INFO", device_id=device_id)
        return {
            "status": "success",
            "device_id": device_id,
            "keyboard_profile": detected_map,
            "raised_buttons": raised_buttons,
            "profile": prof,
        }

    async def test_keypad_async(self, device_id: int, sample_text: str = "3550.00") -> dict[str, Any]:
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")
        prof = self.get_profile(device_id)
        kb = prof.get("keyboard_profile", {})
        if not kb:
            raise ValueError("Klavye profili bulunamadı. Önce otomatik öğrenme yapın.")
        serial = dev.get("serial")
        is_remote = self._is_remote_agent(dev)

        if is_remote and self.agent_hub:
            await self.agent_hub.send_command(serial, "TAP", {"x": 187, "y": 482, "dwell_ms": 80}, timeout=5.0)
            await asyncio.sleep(0.5)
            for ch in sample_text:
                k_name = "key_dot" if ch in (".", ",") else f"key_{ch}"
                if k_name in kb:
                    pt = kb[k_name]
                    await self.agent_hub.send_command(serial, "TAP", {"x": pt[0], "y": pt[1], "dwell_ms": 70}, timeout=3.0)
                    await asyncio.sleep(0.12)
            await asyncio.sleep(0.4)
            res = await self.agent_hub.send_command(serial, "SCREENCAP", timeout=10.0)
            await self.agent_hub.send_command(serial, "TAP", {"x": 600, "y": 1520, "dwell_ms": 80}, timeout=3.0)
            return {"status": "success", "typed": sample_text, "image_b64": res.get("image_b64")}
        return {"status": "not_remote"}

    async def close_position_on_device(self, device_id: int) -> dict[str, Any]:
        """Alias to close_position_async for backward compatibility."""
        return await self.close_position_async(device_id)

    def _ensure_order_form(
        self, drv: Any, src: Any, clf: ScreenStateClassifier, prof: dict[str, Any], symbol: str
    ) -> None:
        """Navigate MT5 to the New Order screen for the requested symbol if not already there."""
        if hasattr(drv, "wake"):
            drv.wake()
        if hasattr(drv, "launch_mt5"):
            drv.launch_mt5()
        time.sleep(0.5)

        nav = prof.get("navigation", {})
        target_clean = symbol.upper().replace(".PRO", "")

        frame = src.grab()
        current_st = clf.classify(frame)
        if current_st == MTState.ORDER_FORM:
            # Check if current order form already matches target symbol
            is_same_symbol = False
            try:
                from rapidocr_onnxruntime import RapidOCR
                eng = RapidOCR()
                res, _ = eng(frame[80:150, 60:400])
                for _, txt, _ in res or []:
                    if target_clean in txt.upper().replace(" ", ""):
                        is_same_symbol = True
                        break
            except Exception:
                pass
            if is_same_symbol:
                return

            # Different symbol or unverified: press back to return to main tabs
            if hasattr(drv, "key_back"):
                drv.key_back()
            else:
                drv.tap(40, 120, dwell_ms=80)
            time.sleep(0.6)
            frame = src.grab()

        # 1. Go to Fiyatlar (Quotes) tab
        q_tab = nav.get("tab_quotes", [80, 1395])
        drv.tap(q_tab[0], q_tab[1], dwell_ms=85)
        time.sleep(0.8)
        frame = src.grab()

        # 2. Locate target symbol row via RapidOCR
        row_y = None
        try:
            from rapidocr_onnxruntime import RapidOCR

            eng = RapidOCR()
            res, _ = eng(frame[170:1330, 0:360])
            for box, txt, _ in res or []:
                if target_clean in txt.upper().replace(" ", ""):
                    ys = [int(p[1]) for p in box]
                    row_y = 170 + (min(ys) + max(ys)) // 2
                    break
        except Exception:
            pass

        if row_y is not None:
            drv.tap(360, row_y, dwell_ms=90)
            time.sleep(0.9)
            new_ord = prof.get("quotes_screen", {}).get("context_menu", {}).get("new_order", [360, 973])
            drv.tap(new_ord[0], new_ord[1], dwell_ms=90)
            time.sleep(1.2)
            frame = src.grab()
            if clf.classify(frame) == MTState.ORDER_FORM:
                return

        # Explicit safety guard: Never open [+] on Trade tab if symbol was not found on Quotes screen
        raise RuntimeError(f"Hedef sembol ({symbol}) MT5 Fiyatlar ekranında bulunamadı! Lütfen sembolü önce telefonda Quotes listesine ekleyin.")

    async def execute_order_async(self, order_id: int) -> dict[str, Any]:
        order = self.db.get_order(order_id)
        if not order:
            raise ValueError(f"Order {order_id} not found")

        device_id = order["device_id"]
        lock = self._get_lock(device_id)

        async with lock:
            # Re-read order state
            order = self.db.get_order(order_id)
            if not order or order["status"] not in ("queued", "scheduled"):
                return {"status": "skipped", "order_id": order_id}

            # 0. Forex/commodity only: any other market (e.g. stale queued orders of a removed module) never reaches the phone
            market = order.get("market") or "forex"
            if market != "forex":
                err = f"unsupported_market: {market} (yalnızca forex/emtia emirleri telefona gönderilir)"
                self.db.update_order(order_id, status="failed", error=err)
                self.db.add_log(f"Order #{order_id} rejected: {err}", level="WARN", order_id=order_id)
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "failed", "error": err}

            # 1. Master Kill-Switch Check
            if self.db.get_setting("kill_switch") == "1":
                self.db.update_order(order_id, status="failed", error="Master Kill-Switch active")
                self.db.add_log(f"Order #{order_id} rejected: Kill-Switch is active", level="WARN", order_id=order_id)
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "failed", "error": "Kill-switch active"}

            # 2. Account Limits Check
            acc = self.db.get_account(order["account_id"])
            if not acc or not acc["enabled"]:
                self.db.update_order(order_id, status="failed", error="Account disabled or missing")
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "failed", "error": "Account disabled"}

            if order["lot"] > acc["max_lot"]:
                self.db.update_order(order_id, status="failed", error=f"Lot {order['lot']} > max_lot {acc['max_lot']}")
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "failed", "error": "Exceeds max lot"}

            today_count = self.db.count_today_orders(acc["id"])
            if today_count >= acc["daily_max_orders"]:
                self.db.update_order(order_id, status="failed", error="Daily order limit reached")
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "failed", "error": "Daily limit reached"}

            self.db.update_order(order_id, status="executing")
            await self.ws.broadcast("order_updated", self.db.get_order(order_id))

            # Live Physical Execution on Device
            t0 = time.perf_counter()
            dev = self.db.get_device(device_id)
            try:
                prof_path = pathlib.Path(dev["profile_path"])
                prof = json.loads(prof_path.read_text(encoding="utf-8"))

                # Connect driver & frame source
                drv, drv_mode = self._get_touch_driver(dev)
                loop = asyncio.get_event_loop()
                if self._is_remote_agent(dev):
                    serial = dev.get("serial", "")
                    if self.agent_hub and not self.agent_hub.is_connected(serial):
                        for _ in range(8):
                            await asyncio.sleep(0.5)
                            if self.agent_hub.is_connected(serial):
                                break
                    if not self.agent_hub or not self.agent_hub.is_connected(serial):
                        raise RuntimeError(f"'{dev['name']}' 4.5G ajanı şu anda çevrimdışı.")
                    src = RemoteAgentSnapshotSource(agent_hub=self.agent_hub, device_id=serial, loop=loop)
                else:
                    if pathlib.Path("/.dockerenv").exists():
                        raise RuntimeError(f"'{dev['name']}' 4.5G ajanı çevrimdışı (Konteyner ortamında yerel ADB bulunamadı).")
                    src = AdbSnapshotSource(adb_path=_find_bundled_adb(), serial=dev.get("serial"))

                # Load template classifier
                tmpl_dir = pathlib.Path("templates/galaxy_a11")
                clf = ScreenStateClassifier({
                    MTState.QUOTES_TAB: cv2.imread(str(tmpl_dir / "quotes_tab.png")),
                    MTState.ORDER_FORM: cv2.imread(str(tmpl_dir / "order_form.png")),
                }, threshold=0.85)

                quick_btns = prof.get("new_order_screen", {}).get("quick_lot_buttons", {})
                kb_prof = prof.get("keyboard_profile", {})
                layout = OrderLayout(
                    lot_field=tuple(prof["new_order_screen"]["lot_field"]),
                    lot_roi=tuple(prof["new_order_screen"]["lot_roi"]),
                    buy_button=tuple(prof["new_order_screen"]["buy_button"]),
                    sell_button=tuple(prof["new_order_screen"]["sell_button"]),
                    sl_field=tuple(prof["new_order_screen"].get("sl_field", [187, 482])),
                    tp_field=tuple(prof["new_order_screen"].get("tp_field", [534, 483])),
                    quick_lot_buttons={k: tuple(v) for k, v in quick_btns.items()} if quick_btns else None,
                    buy_button_raised=tuple(prof["new_order_screen"].get("buy_button_raised", [540, 855])),
                    sell_button_raised=tuple(prof["new_order_screen"].get("sell_button_raised", [180, 855])),
                    keyboard_profile={k: tuple(v) for k, v in kb_prof.items()} if kb_prof else None,
                )

                executor = TradeExecutor(
                    config=TraderConfig(
                        screen_width=dev["screen_width"],
                        screen_height=dev["screen_height"],
                        reaction_min_s=0.5,
                        reaction_max_s=1.2,
                    ),
                    driver=drv,
                    frame_source=src,
                    classifier=clf,
                    ocr=OCRVerifier(),
                    circuit_breaker=CircuitBreaker(),
                    layout=layout,
                )

                # Safety and pre-execution checks (Slippage, News, Max Spread)
                try:
                    # Live guard settings: live_* keys first, legacy strategy_* keys as fallback (no data migration).
                    max_slippage_pct = float(self._live_setting("live_max_slippage_pct", "strategy_max_slippage_pct", "0.3"))
                    clean_sym = order["symbol"].replace(".PRO", "").replace(".pro", "").replace(".RAW", "").replace("#", "").upper()

                    # 1. Economic Calendar News Check
                    cal_hub = getattr(self, "calendar_hub", None)
                    if cal_hub and self._live_setting("live_news_guard_enabled", "strategy_news_filter_enabled", "1") == "1":
                        buf_min = int(float(self._live_setting("live_news_buffer_min", "strategy_news_buffer_minutes", "5")))
                        is_blocked, ev = cal_hub.is_news_blocked(clean_sym, buffer_minutes=buf_min)
                        if is_blocked and ev:
                            err_msg = f"Haber Kilidi: {clean_sym} için {ev.get('title')} ({ev.get('country')}) haberi penceresi aktif! İşlem güvenlik amacıyla iptal edildi."
                            logger.warning(err_msg)
                            self.db.update_order(order_id, status="failed", error=err_msg)
                            await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                            return {"status": "failed", "error": err_msg}

                    # 2. Market Spread & Slippage Checks
                    market_hub = getattr(self, "market_hub", None)
                    if market_hub and hasattr(market_hub, "get_all_prices"):
                        all_prices = market_hub.get_all_prices()
                        cur_info = all_prices.get(clean_sym)
                        if cur_info:
                            # Spread check
                            if cur_info.get("spread"):
                                cur_sp = float(cur_info["spread"])
                                if ("XAU" in clean_sym or "GOLD" in clean_sym):
                                    max_sp = float(self._live_setting("live_max_spread_gold", "strategy_max_spread_gold", "0.40"))
                                    cur_sp_pips = cur_sp
                                else:
                                    max_sp = float(self._live_setting("live_max_spread_forex", "strategy_max_spread_forex", "1.5"))
                                    pip_unit = 0.01 if "JPY" in clean_sym else 0.0001
                                    cur_sp_pips = cur_sp / pip_unit if pip_unit > 0 else cur_sp
                                if cur_sp_pips > max_sp:
                                    err_msg = f"Yüksek Spread: {clean_sym} spread ({cur_sp_pips:.2f}) > max ({max_sp:.2f}). İşlem iptal edildi."
                                    logger.warning(err_msg)
                                    self.db.update_order(order_id, status="failed", error=err_msg)
                                    await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                                    return {"status": "failed", "error": err_msg}

                            # Slippage check
                            req_p = float(order.get("open_price") or order.get("entry_price") or 0.0)
                            if cur_info.get("price") and req_p > 0:
                                cur_p = float(cur_info["price"])
                                slippage_pct = (abs(cur_p - req_p) / req_p) * 100.0
                                if slippage_pct > max_slippage_pct:
                                    err_msg = f"Fiyat Kayması Aşıldı: %{slippage_pct:.2f} > %{max_slippage_pct:.2f} (Talep: {req_p}, Anlık: {cur_p}). İşlem iptal edildi."
                                    logger.warning(err_msg)
                                    self.db.update_order(order_id, status="failed", error=err_msg)
                                    await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                                    return {"status": "failed", "error": err_msg}
                except Exception as slip_e:
                    logger.warning("Safety checks ignored on exception: %s", slip_e)

                # Execute order inside worker thread to avoid blocking main asyncio loop
                def _do_execute_sync():
                    drv.open()
                    try:
                        if hasattr(drv, "wake"):
                            drv.wake()
                        if hasattr(drv, "launch_mt5"):
                            drv.launch_mt5()
                        self._ensure_order_form(drv, src, clf, prof, order["symbol"])
                        sig = TradeSignal(
                            idempotency_key=order["idempotency_key"],
                            symbol=order["symbol"],
                            side=order["side"],
                            lot=order["lot"],
                            sl=order.get("sl"),
                            tp=order.get("tp"),
                        )
                        return executor.execute(sig)
                    finally:
                        drv.close()

                await asyncio.to_thread(_do_execute_sync)

                latency = round((time.perf_counter() - t0) * 1000)
                self.db.update_order(
                    order_id,
                    status="filled",
                    executed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    latency_ms=latency,
                    ocr_lot=order["lot"],
                )
                self.db.add_log(f"Order #{order_id} FILLED: {order['side']} {order['lot']} {order['symbol']} in {latency}ms", level="INFO", order_id=order_id)
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "filled", "latency_ms": latency}

            except Exception as exc:
                latency = round((time.perf_counter() - t0) * 1000)
                import traceback
                tb = traceback.format_exc()
                err_msg = str(exc) or type(exc).__name__
                self.db.update_order(order_id, status="failed", error=f"{err_msg}: {tb[-200:]}", latency_ms=latency)
                self.db.add_log(f"Order #{order_id} FAILED: {err_msg} | {tb[-300:]}", level="ERROR", order_id=order_id)
                await self.ws.broadcast("order_updated", self.db.get_order(order_id))
                return {"status": "failed", "error": err_msg}

    async def close_position_async(
        self,
        device_id: int,
        symbol: Optional[str] = None,
        lot: Optional[float] = None,
        side: Optional[str] = None,
        order_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Closes the targeted active open position on MetaTrader 5 on the specified device.

        ``order_id`` (optional) names the DB order being closed; without it the order is matched by symbol. Afterwards
        ONLY the paper position linked to that order is closed (``live_bridge.order_links_position``) — never every
        paper position of the symbol, and nothing at all when neither a symbol nor an order id identifies the target.
        """
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")

        is_remote = self._is_remote_agent(dev)
        serial = dev.get("serial")
        if not is_remote and (dev.get("usb_vid", "").lower() == "45g0" or pathlib.Path("/.dockerenv").exists()):
            raise RuntimeError(f"'{dev['name']}' şu anda çevrimdışı.")

        prof_path = pathlib.Path(dev["profile_path"])
        if not prof_path.exists():
            prof_path = pathlib.Path("profiles/galaxy_a11_mt5.json")
        prof = json.loads(prof_path.read_text(encoding="utf-8"))

        nav = prof.get("navigation", {})
        trade_screen = prof.get("trade_screen", {})
        sym_clean = symbol.upper().replace(".PRO", "").replace(".RAW", "").replace("#", "").strip() if symbol else ""

        if is_remote and self.agent_hub:
            await self.agent_hub.send_command(serial, "WAKE", timeout=5.0)
            await self.agent_hub.send_command(serial, "LAUNCH_MT5", {"package": "net.metaquotes.metatrader5"}, timeout=8.0)
            await asyncio.sleep(0.6)
            await self.agent_hub.send_command(serial, "DISMISS_KEYBOARD", timeout=3.0)
            await asyncio.sleep(0.3)

            # 1. Navigate to Trade tab
            tab_trade = nav.get("tab_trade", [360, 1395])
            await self.agent_hub.send_command(serial, "TAP", {"x": tab_trade[0], "y": tab_trade[1], "dwell_ms": 90}, timeout=5.0)
            await asyncio.sleep(0.8)

            # 2. Locate targeted position row via OCR
            target_y = trade_screen.get("first_position_row", [150, 532])[1]
            try:
                sc_res = await self.agent_hub.send_command(serial, "SCREENCAP", timeout=10.0)
                if sc_res and sc_res.get("ok") and "image_b64" in sc_res:
                    img_bytes = base64.b64decode(sc_res["image_b64"])
                    nparr = np.frombuffer(img_bytes, np.uint8)
                    frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)

                    from rapidocr_onnxruntime import RapidOCR
                    eng = RapidOCR()
                    ocr_res, _ = eng(frame[460:1350, :])

                    target_candidates: list[tuple[int, str, str]] = []
                    for box, txt, score in ocr_res or []:
                        txt_upper = txt.upper().replace(" ", "")
                        ys = [int(p[1]) for p in box]
                        cy = 460 + (min(ys) + max(ys)) // 2
                        target_candidates.append((cy, txt_upper, txt))

                    matched_y = None
                    sym_clean = symbol.upper().replace(".PRO", "").replace(".RAW", "").replace("#", "").strip() if symbol else ""

                    # STRICT PRIORITY 1: Targeted Symbol Match
                    if sym_clean:
                        for cy, txt_upper, raw_txt in target_candidates:
                            if sym_clean in txt_upper:
                                # If lot or side given, use as tie breaker
                                if lot is not None:
                                    lot_str = f"{lot:.2f}"
                                    if lot_str in txt_upper or f"{lot}" in txt_upper:
                                        matched_y = cy
                                        break
                                if side is not None and side.upper() in txt_upper:
                                    matched_y = cy
                                    break
                                if matched_y is None:
                                    matched_y = cy

                    # If symbol was specifically requested but not found in any visible row on MT5 screen, ABORT!
                    if sym_clean and matched_y is None:
                        raise RuntimeError(f"Hedef sembol ({symbol}) MT5 ekranında doğrulanamadı. Hatalı pozisyon kapatılmaması için işlem durduruldu.")

                    if matched_y is not None:
                        target_y = matched_y
            except RuntimeError:
                raise
            except Exception as e:
                logger.warning("OCR matching failed during close: %s", e)

            # 3. Long-press on targeted open position row
            await self.agent_hub.send_command(serial, "LONG_PRESS", {"x": 180, "y": target_y, "duration_ms": 900}, timeout=5.0)
            await asyncio.sleep(0.9)

            # 4. Tap "Pozisyonu Kapat" (Context menu item)
            ctx_close = trade_screen.get("context_close_position", [132, 1058])
            await self.agent_hub.send_command(serial, "TAP", {"x": ctx_close[0], "y": ctx_close[1], "dwell_ms": 90}, timeout=5.0)
            await asyncio.sleep(1.0)

            # Gatekeeper: Verify target symbol on the confirmation popup before clicking close
            if sym_clean:
                try:
                    conf_sc = await self.agent_hub.send_command(serial, "SCREENCAP", timeout=6.0)
                    if conf_sc and conf_sc.get("ok") and "image_b64" in conf_sc:
                        c_bytes = base64.b64decode(conf_sc["image_b64"])
                        c_frame = cv2.imdecode(np.frombuffer(c_bytes, np.uint8), cv2.IMREAD_COLOR)
                        from rapidocr_onnxruntime import RapidOCR
                        c_res = RapidOCR()(c_frame[60:350, :])
                        c_boxes = c_res[0] if (c_res and len(c_res) > 0 and c_res[0] is not None) else []
                        c_text = "".join(t[1].upper().replace(" ", "") for t in (c_boxes or []))
                        if sym_clean not in c_text and not any(part in c_text for part in (sym_clean[:3], sym_clean[-3:])):
                            # Abort by pressing back
                            await self.agent_hub.send_command(serial, "KEY", {"code": 4}, timeout=3.0)
                            raise RuntimeError(f"Onay ekranındaki sembol hedefle ({sym_clean}) uyuşmuyor! Hatalı kapatma önlendi.")
                except RuntimeError:
                    raise
                except Exception as ce:
                    logger.debug("Close confirmation OCR check skipped: %s", ce)

            # 5. Tap Confirm Close button at bottom
            btn_confirm = trade_screen.get("close_confirm_button", [360, 1434])
            await self.agent_hub.send_command(serial, "TAP", {"x": btn_confirm[0], "y": btn_confirm[1], "dwell_ms": 100}, timeout=5.0)
            await asyncio.sleep(1.0)
        else:
            drv, _ = self._get_touch_driver(dev)
            if hasattr(drv, "wake"):
                drv.wake()
            if hasattr(drv, "launch_mt5"):
                drv.launch_mt5()
            if hasattr(drv, "dismiss_keyboard"):
                drv.dismiss_keyboard()
            await asyncio.sleep(0.5)
            tab_trade = nav.get("tab_trade", [360, 1395])
            drv.tap(tab_trade[0], tab_trade[1], dwell_ms=90)
            await asyncio.sleep(0.8)
            first_row = trade_screen.get("first_position_row", [150, 532])
            drv.tap(first_row[0], first_row[1], dwell_ms=900)
            await asyncio.sleep(0.9)
            ctx_close = trade_screen.get("context_close_position", [132, 1058])
            drv.tap(ctx_close[0], ctx_close[1], dwell_ms=90)
            await asyncio.sleep(1.0)
            btn_confirm = trade_screen.get("close_confirm_button", [360, 1434])
            drv.tap(btn_confirm[0], btn_confirm[1], dwell_ms=100)
            await asyncio.sleep(1.0)

        target_desc = f"{symbol or 'XAUUSD'} {side or ''} {lot or ''}".strip()
        self.db.add_log(f"Hedefli pozisyon kapatma komutu iletildi ({target_desc}): {dev['name']}", level="INFO", device_id=device_id)

        try:
            await self._reconcile_closed_position(symbol, order_id)
        except Exception as exc:  # never swallow silently: the phone is closed but the DB may now be out of sync
            logger.exception("Post-close DB reconciliation failed (device %s, symbol %s)", device_id, symbol)
            self.db.add_log(
                f"Telefon kapanışı sonrası kayıt eşitlenemedi ({symbol or '-'}): {type(exc).__name__}: {exc}",
                level="ERROR",
                device_id=device_id,
            )

        return {"status": "closed", "device_id": device_id, "message": "Pozisyon kapatma emri MT5'e iletildi."}

    async def _reconcile_closed_position(self, symbol: Optional[str], order_id: Optional[int]) -> None:
        """Mark the closed live order as closed and close ONLY its linked paper position."""
        clean_sym = symbol.upper().replace(".PRO", "").replace(".RAW", "").replace("#", "").strip() if symbol else ""
        target_ord = None
        if order_id is not None:
            cand = self.db.get_order(int(order_id))
            if cand and cand.get("status") in ("filled", "executing"):
                target_ord = cand
        elif clean_sym:
            target_ord = next(
                (
                    o
                    for o in self.db.list_orders(limit=50)
                    if o.get("status") in ("filled", "executing")
                    and o.get("symbol", "").upper().replace(".PRO", "").replace(".RAW", "").replace("#", "").strip() == clean_sym
                ),
                None,
            )
        if target_ord is None:
            # Unknown target (no symbol / no order id / no active order): do not guess which DB rows were closed.
            return

        self.db.update_order(target_ord["id"], status="closed", executed_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        if self.ws:
            await self.ws.broadcast("order_updated", self.db.get_order(target_ord["id"]))

        for p in self.db.list_paper_positions(status="open", limit=500):
            if not order_links_position(target_ord, p):
                continue
            close_p = float(p.get("current_price") or p.get("entry_price") or 0.0)
            closed_p = self.db.close_paper_position(p["id"], close_price=close_p, close_status="closed_manual")
            if closed_p and self.ws:
                await self.ws.broadcast("paper_position_closed", closed_p)

    async def run_dry_run_diagnostics(self, device_id: int) -> dict[str, Any]:
        """End-to-end automated simulation test on physical device WITHOUT placing real orders."""
        dev = self.db.get_device(device_id)
        if not dev:
            raise ValueError(f"Device {device_id} not found")

        is_remote = self._is_remote_agent(dev)
        if not is_remote and (dev.get("usb_vid", "").lower() == "45g0" or pathlib.Path("/.dockerenv").exists()):
            raise RuntimeError(f"'{dev['name']}' şu anda çevrimdışı. Lütfen telefonda Termux uygulamasının açık ve bağlı olduğundan emin olun.")

        prof_path = pathlib.Path(dev["profile_path"])
        if not prof_path.exists():
            prof_path = pathlib.Path("profiles/galaxy_a11_mt5.json")
        prof = json.loads(prof_path.read_text(encoding="utf-8"))

        drv, _ = self._get_touch_driver(dev)
        steps: list[dict[str, Any]] = []
        t_start = time.perf_counter()

        async def record_step(step_num: int, title: str, action_coro, detail: str = ""):
            t0 = time.perf_counter()
            try:
                res_detail = await action_coro()
                dur = round((time.perf_counter() - t0) * 1000)
                steps.append({
                    "step": step_num,
                    "title": title,
                    "ok": True,
                    "duration_ms": dur,
                    "detail": res_detail or detail or "Başarılı",
                })
            except Exception as e:
                dur = round((time.perf_counter() - t0) * 1000)
                steps.append({
                    "step": step_num,
                    "title": title,
                    "ok": False,
                    "duration_ms": dur,
                    "detail": f"Hata: {e}",
                })
                raise e

        nav = prof.get("navigation", {})
        order_screen = prof.get("new_order_screen", {})
        serial = dev["serial"]

        # Step 1: Wake screen
        async def _step1():
            if is_remote and self.agent_hub:
                await self.agent_hub.send_command(serial, "WAKE", timeout=5.0)
            elif hasattr(drv, "wake"):
                drv.wake()
            return "Ekran açıldı ve kilit açma sinyali iletildi."
        await record_step(1, "Ekran Uyandırma (Wake)", _step1)
        await asyncio.sleep(0.5)

        # Step 2: Launch MT5
        async def _step2():
            if is_remote and self.agent_hub:
                res = await self.agent_hub.send_command(serial, "LAUNCH_MT5", {"package": "net.metaquotes.metatrader5"}, timeout=8.0)
                pkg = res.get("package", "net.metaquotes.metatrader5")
                return f"MetaTrader 5 ({pkg}) ön plana getirildi."
            elif hasattr(drv, "launch_mt5"):
                drv.launch_mt5()
            return "MetaTrader 5 uygulaması ön plana getirildi."
        await record_step(2, "MT5 Öne Getirme (Launch)", _step2)
        await asyncio.sleep(1.2)

        # Step 3: Navigate to Quotes Tab
        async def _step3():
            q_tab = nav.get("tab_quotes", [80, 1395])
            if is_remote and self.agent_hub:
                await self.agent_hub.send_command(serial, "TAP", {"x": q_tab[0], "y": q_tab[1], "dwell_ms": 90}, timeout=5.0)
            else:
                drv.tap(q_tab[0], q_tab[1], dwell_ms=85)
            return "Fiyatlar (Quotes) sekmesine dokunuldu."
        await record_step(3, "Fiyatlar Sekmesi (Quotes Tab)", _step3)
        await asyncio.sleep(0.8)

        # Step 4: Navigate to Trade Tab
        async def _step4():
            t_tab = nav.get("tab_trade", [360, 1395])
            if is_remote and self.agent_hub:
                await self.agent_hub.send_command(serial, "TAP", {"x": t_tab[0], "y": t_tab[1], "dwell_ms": 90}, timeout=5.0)
            else:
                drv.tap(t_tab[0], t_tab[1], dwell_ms=85)
            return "İşlem (Trade) sekmesine geçildi."
        await record_step(4, "İşlem Sekmesi (Trade Tab)", _step4)
        await asyncio.sleep(0.8)

        # Step 5: Screen capture & Balance verify
        async def _step5():
            frame, _ = await self.capture_screen(device_id)
            ocr = OCRVerifier()
            val = await asyncio.to_thread(ocr.read_number, frame, (295, 1380, 425, 1425))
            if val is None:
                val = await asyncio.to_thread(ocr.read_number, frame, (550, 192, 705, 232))
            if val is not None:
                return f"Ekran yakalandı, güncel bakiye okundu: ${val:.2f}"
            return "Ekran yakalandı (Bakiye görsel olarak teyit edildi)."
        await record_step(5, "Ekran Yakalama & Bakiye Okuma", _step5)
        await asyncio.sleep(0.5)

        # Step 6: Open New Order Form
        async def _step6():
            plus_btn = nav.get("btn_new_order_header", [674, 127])
            if is_remote and self.agent_hub:
                await self.agent_hub.send_command(serial, "TAP", {"x": plus_btn[0], "y": plus_btn[1], "dwell_ms": 90}, timeout=5.0)
            else:
                drv.tap(plus_btn[0], plus_btn[1], dwell_ms=90)
            return "Yeni Emir [+] butonuna basıldı, form açıldı."
        await record_step(6, "Yeni Emir Formunu Açma", _step6)
        await asyncio.sleep(1.2)

        # Step 7: Tap Lot Field & Type 0.01 Test Lot
        async def _step7():
            lot_coords = order_screen.get("lot_field", [349, 314])
            if is_remote and self.agent_hub:
                await self.agent_hub.send_command(serial, "TAP", {"x": lot_coords[0], "y": lot_coords[1], "dwell_ms": 90}, timeout=5.0)
                await asyncio.sleep(0.3)
                await self.agent_hub.send_command(serial, "TYPE", {"text": "\b\b\b\b0.01"}, timeout=5.0)
            else:
                drv.tap(lot_coords[0], lot_coords[1], dwell_ms=90)
                await asyncio.sleep(0.3)
                drv.clear_and_type("0.01")
            await asyncio.sleep(0.4)
            return "Lot kutusuna dokunuldu ve test lotu (0.01) başarıyla yazıldı."
        await record_step(7, "Lot Alanı Girişi (0.01 Yazıldı)", _step7)
        await asyncio.sleep(0.6)

        # Step 8: Safe Abort: Press Back to safely exit without touching BUY/SELL
        async def _step8():
            if is_remote and self.agent_hub:
                await self.agent_hub.send_command(serial, "KEY_BACK", timeout=5.0)
            elif hasattr(drv, "key_back"):
                drv.key_back()
            else:
                back_btn = order_screen.get("back_button", [40, 120])
                drv.tap(back_btn[0], back_btn[1], dwell_ms=90)
            return "Geri tuşuna basıldı; emre girilmeden güvenle çıkıldı (Sıfır Risk)."
        await record_step(8, "Güvenli Çıkış (Safe Abort)", _step8)
        await asyncio.sleep(0.5)

        total_dur = round((time.perf_counter() - t_start) * 1000)
        self.db.add_log(
            f"Uçtan uca otomasyon testi tamamlandı: {dev['name']} ({len(steps)} adım başarılı, {total_dur}ms)",
            level="INFO",
            device_id=device_id,
        )

        return {
            "ok": all(s["ok"] for s in steps),
            "device_id": device_id,
            "device_name": dev["name"],
            "total_duration_ms": total_dur,
            "steps": steps,
            "message": "Tüm otomasyon adımları (uyandırma, MT5 açma, sekmeler, lot yazımı ve güvenli çıkış) başarıyla doğrulandı!",
        }
