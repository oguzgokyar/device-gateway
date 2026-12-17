from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import BaseModel

from gateway.config import Settings
from gateway.main import create_app
from gateway.skills.base import ActionSpec, DeviceContext, Skill, TaskResult
from gateway.skills.mt5.limits import check_order_limits, is_forex_market_closed


def test_forex_market_weekend_rules():
    # Cumartesi -> kapalı
    assert is_forex_market_closed(datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)) is True
    # Cuma 22:00 UTC -> kapalı
    assert is_forex_market_closed(datetime(2026, 12, 18, 22, 0, tzinfo=timezone.utc)) is True
    # Pazar 21:59 UTC -> kapalı
    assert is_forex_market_closed(datetime(2026, 12, 20, 21, 59, tzinfo=timezone.utc)) is True
    # Pazar 22:00 UTC -> açık
    assert is_forex_market_closed(datetime(2026, 12, 20, 22, 0, tzinfo=timezone.utc)) is False
    # Çarşamba -> açık
    assert is_forex_market_closed(datetime(2026, 12, 16, 14, 0, tzinfo=timezone.utc)) is False


def test_order_limit_gates():
    acc = {
        "device_serial": "p1",
        "enabled": True,
        "max_lot": 0.5,
        "daily_max_orders": 2,
        "orders_today": 1,
        "orders_date": "2026-12-16",
    }
    wed = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

    # Canlı emir kapalıyken dry_run=False -> live_orders_disabled
    assert check_order_limits(acc, device_serial="p1", lot=0.1, dry_run=False, allow_live_orders=False, now_utc=wed)[0] == "live_orders_disabled"

    # Lot üst sınırı aşımı -> dry_run olsa bile reddedilir
    assert check_order_limits(acc, device_serial="p1", lot=0.6, dry_run=True, allow_live_orders=False, now_utc=wed)[0] == "max_lot_exceeded"

    # Günlük emir limiti dolduğunda reddedilir
    acc_full = {**acc, "orders_today": 2}
    assert check_order_limits(acc_full, device_serial="p1", lot=0.1, dry_run=True, allow_live_orders=False, now_utc=wed)[0] == "daily_max_orders_exceeded"

    # Geçerli dry-run -> None (izinli)
    assert check_order_limits(acc, device_serial="p1", lot=0.2, dry_run=True, allow_live_orders=False, now_utc=wed) is None


def test_mt5_skill_diagnostic_and_dry_run_order_and_rejections(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0, allow_live_orders=False))
    with TestClient(app) as client:
        client.post("/admin/auth/setup", json={"password": "admin-parola-2026"})
        client.post("/admin/devices", json={"serial": "galaxy_a11", "model": "Galaxy-A11"})
        client.put("/admin/profiles/galaxy_a11/mt5", json={"data": {"coords": {"lot_input": {"x": 360, "y": 400}, "buy_btn": {"x": 500, "y": 1400}}}})
        acc_id = client.post(
            "/admin/accounts",
            json={"device_serial": "galaxy_a11", "label": "Demo", "login": "12345", "max_lot": 0.2, "daily_max_orders": 5},
        ).json()["id"]

        api_key = client.post(
            "/admin/clients",
            json={"name": "mumcu", "scopes": ["devices:view", "devices:control", "tasks:mt5"], "allowed_devices": ["galaxy_a11"]},
        ).json()["api_key"]
        hdr = {"Authorization": f"Bearer {api_key}"}

        client.post("/v1/devices/galaxy_a11/lease", json={"ttl_s": 120}, headers=hdr)

        # 1. Diagnostic 8/8 (dry_run)
        diag = client.post("/v1/devices/galaxy_a11/tasks", json={"skill": "mt5", "action": "diagnostic", "dry_run": True}, headers=hdr).json()
        import time

        for _ in range(40):
            st = client.get(f"/v1/tasks/{diag['task_id']}", headers=hdr).json()
            if st["status"] != "queued" and st["status"] != "running":
                break
            time.sleep(0.02)
        assert st["status"] == "succeeded"
        assert st["result"]["passed"] == 8 and st["result"]["total"] == 8

        # 2. Canlı emir (dry_run=False) varsayılan kapalı -> rejected: live_orders_disabled
        live_rej = client.post(
            "/v1/devices/galaxy_a11/tasks",
            json={"skill": "mt5", "action": "open_order", "params": {"account_id": acc_id, "symbol": "XAUUSD", "side": "BUY", "lot": 0.1}, "dry_run": False},
            headers=hdr,
        ).json()
        assert live_rej["status"] == "rejected"
        assert live_rej["error"]["code"] == "live_orders_disabled"

        # 3. Limit aşımı -> rejected: max_lot_exceeded
        lot_rej = client.post(
            "/v1/devices/galaxy_a11/tasks",
            json={"skill": "mt5", "action": "open_order", "params": {"account_id": acc_id, "symbol": "XAUUSD", "side": "BUY", "lot": 1.0}, "dry_run": True},
            headers=hdr,
        ).json()
        assert lot_rej["status"] == "rejected"
        assert lot_rej["error"]["code"] == "max_lot_exceeded"

        # 4. Geçerli dry-run emir -> cihaza dokunmadan succeeded
        ok_order = client.post(
            "/v1/devices/galaxy_a11/tasks",
            json={"skill": "mt5", "action": "open_order", "params": {"account_id": acc_id, "symbol": "XAUUSD", "side": "BUY", "lot": 0.1}, "dry_run": True},
            headers=hdr,
        ).json()
        for _ in range(40):
            st2 = client.get(f"/v1/tasks/{ok_order['task_id']}", headers=hdr).json()
            if st2["status"] not in ("queued", "running"):
                break
            time.sleep(0.02)
        assert st2["status"] == "succeeded"
        assert st2["result"]["dry_run"] is True


def test_pluggable_second_app_skill_without_core_changes(tmp_path: Path):
    """MT5 dışında ikinci bir mobil uygulama becerisinin çekirdek değişmeden çalıştığını doğrular."""

    class NotifyParams(BaseModel):
        to: str
        body: str

    class CustomAppSkill(Skill):
        name = "custom_messenger"
        version = "1.0.0"
        package_name = "com.example.messenger"
        description = "İkinci mobil uygulama örneği"
        actions = {"send": ActionSpec("send", NotifyParams, "Mesaj gönder", supports_dry_run=True)}

        async def run(self, ctx: DeviceContext, action: str, params: BaseModel) -> TaskResult:
            assert isinstance(params, NotifyParams)
            return TaskResult(ok=True, data={"delivered_to": params.to, "profile_loaded": bool(ctx.profile())})

    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0))
    app.state.skills.register(CustomAppSkill())

    with TestClient(app) as client:
        client.post("/admin/auth/setup", json={"password": "admin-parola-2026"})
        client.post("/admin/devices", json={"serial": "galaxy_a11"})
        client.put("/admin/profiles/galaxy_a11/custom_messenger", json={"data": {"send_btn": {"x": 650, "y": 1450}}})

        api_key = client.post(
            "/admin/clients",
            json={"name": "bot2", "scopes": ["devices:view", "devices:control", "tasks:custom_messenger"], "allowed_devices": ["galaxy_a11"]},
        ).json()["api_key"]
        hdr = {"Authorization": f"Bearer {api_key}"}

        # /v1/skills yeni uygulamayı otomatik listelemeli
        names = [s["name"] for s in client.get("/v1/skills", headers=hdr).json()]
        assert {"echo", "mt5", "custom_messenger"}.issubset(set(names))

        client.post("/v1/devices/galaxy_a11/lease", json={"ttl_s": 60}, headers=hdr)
        t = client.post(
            "/v1/devices/galaxy_a11/tasks",
            json={"skill": "custom_messenger", "action": "send", "params": {"to": "ali", "body": "selam"}},
            headers=hdr,
        ).json()

        import time

        for _ in range(40):
            st = client.get(f"/v1/tasks/{t['task_id']}", headers=hdr).json()
            if st["status"] not in ("queued", "running"):
                break
            time.sleep(0.02)
        assert st["status"] == "succeeded"
        assert st["result"] == {"delivered_to": "ali", "profile_loaded": True}
