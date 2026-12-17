"""Cihaz Köprüsü (device-gateway) Termux + ADB Loopback Telefon Ajanı (Protokol v1).

Android Termux üzerinde root gerekmeden çalışır; giden WSS bağlantısı açar (NAT/4.5G uyumlu).
Yalnız 127.0.0.1 ADB loopback kullanır; dosya/SMS erişimi yoktur.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PROTO_VERSION = 1
AGENT_VERSION = "1.0.0"

_ADB_ESCAPE_CHARS = set(" ()<>|;&*\\~\"'`$")


class ActionError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message or code


def _now_ms() -> int:
    return int(time.time() * 1000)


def _escape_adb_text(text: str) -> str:
    """ADB `input text` için boşluk ve özel kabuk karakterlerini kaçırır."""
    out: list[str] = []
    for ch in text:
        if ch == " ":
            out.append("%s")
        elif ch in _ADB_ESCAPE_CHARS:
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


def _adb(adb_target: str, *args: str, binary: bool = False) -> tuple[int, bytes | str]:
    cmd = ["adb"]
    if adb_target:
        cmd.extend(["-s", adb_target])
    cmd.extend(args)
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        if binary:
            return res.returncode, res.stdout
        return res.returncode, res.stdout.decode("utf-8", errors="replace").strip()
    except Exception as exc:
        if binary:
            return 1, b""
        return 1, str(exc)


def _discover_mdns_adb_target() -> str:
    """Android 11+ Kablosuz Hata Ayıklama (mDNS _adb-tls-connect._tcp) portunu otomatik bulur."""
    try:
        res = subprocess.run(["adb", "mdns", "services"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
        for line in res.stdout.splitlines():
            if "_adb-tls-connect._tcp" in line:
                parts = line.split()
                for part in reversed(parts):
                    if ":" in part:
                        return part.strip()
    except Exception:
        pass
    return ""


def _detect_adb_target(preferred: str = "127.0.0.1:5555") -> str:
    try:
        res = subprocess.run(["adb", "devices"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=4)
        lines = [line.strip().split() for line in res.stdout.splitlines()[1:] if line.strip()]
        active = [parts[0] for parts in lines if len(parts) >= 2 and parts[1] == "device"]
        if preferred in active:
            return preferred
        if active:
            return active[0]
        # 1. Önce standart loopback (5555) dene
        c_res = subprocess.run(["adb", "connect", preferred], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3)
        if "connected" in c_res.stdout.lower():
            return preferred
        # 2. Android 11+ mDNS üzerinden aktif Kablosuz Hata Ayıklama portunu otomatik bul ve bağlan
        mdns_addr = _discover_mdns_adb_target()
        if mdns_addr:
            m_res = subprocess.run(["adb", "connect", mdns_addr], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=3)
            if "connected" in m_res.stdout.lower():
                return mdns_addr
    except Exception:
        pass
    return preferred


def _find_mt5_package(target: str, default: str = "net.metaquotes.metatrader5") -> str:
    rc, out = _adb(target, "shell", "pm", "list", "packages")
    if rc == 0 and isinstance(out, str):
        candidates = []
        for line in out.splitlines():
            p = line.replace("package:", "").strip()
            if "metatrader" in p.lower() or "metaquotes" in p.lower():
                candidates.append(p)
        if default in candidates:
            return default
        if candidates:
            return candidates[0]
    return default


def _read_battery(adb_target: str) -> int | None:
    rc, out = _adb(adb_target, "shell", "dumpsys", "battery")
    if rc == 0 and isinstance(out, str):
        for line in out.splitlines():
            if "level:" in line:
                try:
                    return int(line.split(":")[1].strip())
                except ValueError:
                    return None
    rc2, out2 = _adb(adb_target, "shell", "cat", "/sys/class/power_supply/battery/capacity")
    if rc2 == 0 and isinstance(out2, str) and out2.strip().isdigit():
        return int(out2.strip())
    return None


def _execute_single(target: str, action: str, params: dict[str, Any]) -> dict[str, Any]:
    if action == "PING":
        return {"battery": _read_battery(target), "target": target}

    if action == "WAKE":
        _adb(target, "shell", "input", "keyevent", "224")
        _adb(target, "shell", "input", "keyevent", "82")
        _adb(target, "shell", "input", "swipe", "360", "1200", "360", "400", "250")
        return {}

    if action == "LAUNCH_APP":
        pkg = str(params.get("package", "")).strip()
        if not pkg:
            raise ActionError("invalid_params", "LAUNCH_APP için 'package' gerekli")
        _adb(target, "shell", "monkey", "-p", pkg, "-c", "android.intent.category.LAUNCHER", "1")
        _adb(target, "shell", "am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", "-p", pkg)
        return {"package": pkg}

    if action == "LAUNCH_MT5":
        requested_pkg = str(params.get("package", "net.metaquotes.metatrader5"))
        actual_pkg = _find_mt5_package(target, default=requested_pkg)
        _adb(target, "shell", "monkey", "-p", actual_pkg, "-c", "android.intent.category.LAUNCHER", "1")
        _adb(target, "shell", "monkey", "-p", actual_pkg, "1")
        _adb(target, "shell", "am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", "-p", actual_pkg)
        _adb(target, "shell", "am", "start", "-n", f"{actual_pkg}/net.metaquotes.metatrader.ui.MainActivity")
        return {"package": actual_pkg}

    if action == "TAP":
        x, y, dwell = int(params["x"]), int(params["y"]), int(params.get("dwell_ms", 100))
        if dwell <= 140:
            _adb(target, "shell", "input", "tap", str(x), str(y))
        else:
            _adb(target, "shell", "input", "swipe", str(x), str(y), str(x), str(y), str(dwell))
        return {}

    if action == "SWIPE":
        x1, y1 = int(params.get("x1", 360)), int(params.get("y1", 1000))
        x2, y2 = int(params.get("x2", 360)), int(params.get("y2", 400))
        dur = int(params.get("duration_ms", 300))
        _adb(target, "shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(dur))
        return {}

    if action == "LONG_PRESS":
        x, y, dur = int(params["x"]), int(params["y"]), int(params.get("duration_ms", 900))
        _adb(target, "shell", "input", "swipe", str(x), str(y), str(x), str(y), str(dur))
        return {}

    if action == "TYPE":
        text = _escape_adb_text(str(params.get("text", "")))
        _adb(target, "shell", "input", "text", text)
        return {}

    if action == "CLEAR_AND_TYPE":
        text = _escape_adb_text(str(params.get("text", "")))
        _adb(target, "shell", "input", "keyevent", "123")
        _adb(target, "shell", "input", "keyevent", *(["67"] * 12))
        _adb(target, "shell", "input", "text", text)
        _adb(target, "shell", "input", "keyevent", "111")
        return {}

    if action == "DISMISS_KEYBOARD":
        _adb(target, "shell", "input", "keyevent", "111")
        return {}

    if action == "KEYEVENT":
        code = str(params.get("code", "4"))
        _adb(target, "shell", "input", "keyevent", code)
        return {}

    if action == "KEY_BACK":
        _adb(target, "shell", "input", "keyevent", "4")
        return {}

    if action == "KEY_HOME":
        _adb(target, "shell", "input", "keyevent", "3")
        return {}

    if action == "SCREENCAP":
        rc, raw = _adb(target, "exec-out", "screencap", "-p", binary=True)
        if rc != 0 or not raw or len(raw) < 100:
            _adb(target, "shell", "screencap", "-p", "/data/local/tmp/.dg.png")
            rc2, raw2 = _adb(target, "exec-out", "cat", "/data/local/tmp/.dg.png", binary=True)
            _adb(target, "shell", "rm", "-f", "/data/local/tmp/.dg.png")
            if rc2 == 0 and raw2 and len(raw2) > 100:
                raw = raw2
                rc = 0
        if rc != 0 or not raw or len(raw) < 100:
            err_text = raw.decode("utf-8", errors="replace").strip() if isinstance(raw, bytes) else str(raw)
            if not err_text:
                err_text = f"ADB hedefi yanıt vermedi ({target}). Telefonda 'adb devices' kontrol edin."
            raise ActionError("adb_unreachable", err_text)
        b64 = base64.b64encode(raw if isinstance(raw, bytes) else raw.encode()).decode("ascii")
        return {"image_b64": b64, "format": "png", "battery": _read_battery(target)}

    raise ActionError("unknown_action", f"Bilinmeyen action: {action}")


def _execute_action(adb_target: str, action: str, params: dict[str, Any]) -> dict[str, Any]:
    target = _detect_adb_target(adb_target)
    if action == "BATCH":
        steps = params.get("steps") or []
        results: list[dict[str, Any]] = []
        for step in steps:
            step_action = str(step.get("action", ""))
            step_params = step.get("params") or {}
            delay_ms = int(step.get("delay_ms", 0))
            if step_action == "BATCH":
                raise ActionError("invalid_params", "İç içe BATCH desteklenmez")
            results.append(_execute_single(target, step_action, step_params))
            if delay_ms > 0:
                time.sleep(delay_ms / 1000.0)
        return {"steps_ok": len(results), "results": results}
    return _execute_single(target, action, params)


def handle_cmd(adb_target: str, msg: dict[str, Any]) -> dict[str, Any]:
    """`type:cmd` mesajını işler ve protokol v1 `type:result` zarfı döner."""
    cmd_id = str(msg.get("id", ""))
    action = str(msg.get("action", ""))
    params = msg.get("params") or {}
    deadline_ms = msg.get("deadline_ms")

    if deadline_ms is not None and int(deadline_ms) <= _now_ms():
        return {
            "type": "result",
            "id": cmd_id,
            "ok": False,
            "error": {"code": "deadline_passed", "message": "komut süresi doldu"},
            "duration_ms": 0,
        }

    t0 = time.monotonic()
    try:
        data = _execute_action(adb_target, action, params)
        return {
            "type": "result",
            "id": cmd_id,
            "ok": True,
            "data": data,
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
    except ActionError as exc:
        return {
            "type": "result",
            "id": cmd_id,
            "ok": False,
            "error": {"code": exc.code, "message": exc.message},
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }
    except Exception as exc:
        return {
            "type": "result",
            "id": cmd_id,
            "ok": False,
            "error": {"code": "agent_error", "message": str(exc)},
            "duration_ms": int((time.monotonic() - t0) * 1000),
        }


async def _heartbeat_worker(ws: Any, adb_target: str) -> None:
    while True:
        try:
            await asyncio.sleep(15)
            target = _detect_adb_target(adb_target)
            bat = await asyncio.to_thread(_read_battery, target)
            await ws.send(json.dumps({"type": "heartbeat", "battery": bat}))
        except asyncio.CancelledError:
            break
        except Exception:
            break


async def run_agent(server_url: str, serial: str, token: str, adb_target: str, model: str) -> None:
    import websockets

    backoff = 2
    while True:
        target = _detect_adb_target(adb_target)
        try:
            print(f"[DG-AGENT] Bağlanılıyor: {server_url} (serial={serial}, ADB={target})")
            async with websockets.connect(server_url, ping_interval=None, ping_timeout=None) as ws:
                bat = await asyncio.to_thread(_read_battery, target)
                await ws.send(
                    json.dumps(
                        {
                            "type": "hello",
                            "proto": PROTO_VERSION,
                            "device_serial": serial,
                            "token": token,
                            "agent_version": AGENT_VERSION,
                            "model": model,
                            "battery": bat,
                        }
                    )
                )

                raw_first = await asyncio.wait_for(ws.recv(), timeout=15)
                first = json.loads(raw_first)
                if first.get("type") == "upgrade_required":
                    print(
                        f"[DG-AGENT] Güncelleme gerekli (min_proto={first.get('min_proto')}): "
                        f"{first.get('agent_url')}"
                    )
                    await asyncio.sleep(30)
                    continue
                if first.get("type") != "welcome":
                    print(f"[DG-AGENT] Beklenmeyen el sıkışma yanıtı: {first}")
                    await asyncio.sleep(backoff)
                    continue

                print(f"[DG-AGENT] Bağlandı! proto={first.get('proto')} ping={first.get('ping_interval_s')}s")
                backoff = 2
                hb_task = asyncio.create_task(_heartbeat_worker(ws, adb_target))
                try:
                    async for raw_msg in ws:
                        msg = json.loads(raw_msg)
                        mtype = msg.get("type")
                        if mtype == "ping":
                            await ws.send(json.dumps({"type": "pong", "t": msg.get("t", _now_ms())}))
                        elif mtype == "cmd":
                            res = await asyncio.to_thread(handle_cmd, adb_target, msg)
                            await ws.send(json.dumps(res))
                finally:
                    hb_task.cancel()
        except Exception as exc:
            print(f"[DG-AGENT] Bağlantı kesildi ({exc}). {backoff} sn sonra yeniden denenecek...")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 30)


def main() -> None:
    parser = argparse.ArgumentParser(description="Cihaz Köprüsü (device-gateway) Termux Telefon Ajanı")
    parser.add_argument("--server", required=True, help="Örn: wss://cihaz.atolyehanem.com/agent/v1/connect")
    parser.add_argument("--serial", required=True, help="Cihaz benzersiz seri adı (ör. galaxy_a11)")
    parser.add_argument("--token-file", default="", help="Cihaz token dosyası (chmod 600 önerilir)")
    parser.add_argument("--token", default="", help="Doğrudan token (tercihen --token-file kullanın)")
    parser.add_argument("--adb-target", default="127.0.0.1:5555", help="Yerel ADB loopback adresi")
    parser.add_argument("--model", default="Android", help="Cihaz modeli")
    args = parser.parse_args()

    token = args.token.strip()
    if args.token_file:
        token = Path(args.token_file).read_text(encoding="utf-8").strip()
    if not token:
        print("[DG-AGENT] Hata: --token-file veya --token gerekli.", file=sys.stderr)
        sys.exit(2)

    try:
        asyncio.run(run_agent(args.server, args.serial, token, args.adb_target, args.model))
    except KeyboardInterrupt:
        print("[DG-AGENT] Çıkış yapıldı.")
        sys.exit(0)


if __name__ == "__main__":
    main()
