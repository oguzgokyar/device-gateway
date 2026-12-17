from __future__ import annotations

import base64
from pathlib import Path

from fastapi.testclient import TestClient

from gateway.config import Settings
from gateway.main import create_app


def _setup_client(tmp_path: Path) -> TestClient:
    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0))
    client = TestClient(app)
    return client


def test_admin_auth_disabled_by_default(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0))
    with TestClient(app) as client:
        st = client.get("/admin/auth/status").json()
        assert st["auth_enabled"] is False and st["authenticated"] is True
        assert client.get("/admin/devices").status_code == 200


def test_admin_auth_and_device_crud(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), admin_auth_enabled=True, ping_interval_s=60.0))
    with TestClient(app) as client:
        assert client.get("/admin/auth/status").json() == {"auth_enabled": True, "configured": False, "authenticated": False}
        assert client.get("/admin/devices").status_code == 401

        r = client.post("/admin/auth/setup", json={"password": "admin-parola-2026"})
        assert r.status_code == 200
        assert client.get("/admin/auth/status").json() == {"auth_enabled": True, "configured": True, "authenticated": True}

        # Tekrar setup reddedilmeli
        assert client.post("/admin/auth/setup", json={"password": "baska-parola-2026"}).status_code == 409

        # Cihaz oluşturma
        created = client.post("/admin/devices", json={"serial": "galaxy_a11", "model": "Galaxy-A11"})
        assert created.status_code == 201
        body = created.json()
        assert body["device"]["serial"] == "galaxy_a11"
        assert "token_hash" not in body["device"]
        assert len(body["token"]) >= 32
        assert "install.sh" in body["install_command"]

        # Listeleme
        devs = client.get("/admin/devices").json()
        assert len(devs) == 1 and devs[0]["serial"] == "galaxy_a11"

        # Profil CRUD (device + skill bazlı)
        p_put = client.put("/admin/profiles/galaxy_a11/mt5", json={"data": {"screen": {"w": 720, "h": 1560}}})
        assert p_put.status_code == 200
        profs = client.get("/admin/profiles?device=galaxy_a11").json()
        assert len(profs) == 1 and profs[0]["skill_name"] == "mt5"

        # Denetim kaydı
        audit = client.get("/admin/audit").json()
        actions = [e["action"] for e in audit]
        assert "device.create" in actions and "profile.upsert" in actions

        # Logout -> 401
        client.post("/admin/auth/logout")
        assert client.get("/admin/devices").status_code == 401

        # Login -> 200
        assert client.post("/admin/auth/login", json={"password": "admin-parola-2026"}).status_code == 200
        assert client.get("/admin/devices").status_code == 200

        # Parola değiştirme
        assert client.post("/admin/auth/change-password", json={"current_password": "yanlis", "new_password": "yeni-parola-2026"}).status_code == 401
        assert client.post("/admin/auth/change-password", json={"current_password": "admin-parola-2026", "new_password": "kisa"}).status_code == 400
        assert client.post("/admin/auth/change-password", json={"current_password": "admin-parola-2026", "new_password": "yeni-parola-2026"}).status_code == 200
        # Yeni oturum geçerli, eski parola artık çalışmaz
        assert client.get("/admin/devices").status_code == 200
        client.post("/admin/auth/logout")
        assert client.post("/admin/auth/login", json={"password": "admin-parola-2026"}).status_code == 401
        assert client.post("/admin/auth/login", json={"password": "yeni-parola-2026"}).status_code == 200


def test_admin_can_change_password_even_when_env_hash_set(tmp_path: Path):
    from gateway.security.admin_auth import hash_password

    app = create_app(
        Settings(
            data_dir=str(tmp_path),
            admin_auth_enabled=True,
            admin_password_hash=hash_password("ilk-env-parola"),
            ping_interval_s=60.0,
        )
    )
    with TestClient(app) as client:
        assert client.post("/admin/auth/login", json={"password": "ilk-env-parola"}).status_code == 200
        r = client.post("/admin/auth/change-password", json={"current_password": "ilk-env-parola", "new_password": "yeni-db-parola"})
        assert r.status_code == 200
        client.post("/admin/auth/logout")
        assert client.post("/admin/auth/login", json={"password": "ilk-env-parola"}).status_code == 401
        assert client.post("/admin/auth/login", json={"password": "yeni-db-parola"}).status_code == 200


def test_admin_command_and_screenshot_over_ws(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0))
    with TestClient(app) as client:
        client.post("/admin/auth/setup", json={"password": "admin-parola-2026"})
        token = client.post("/admin/devices", json={"serial": "p1"}).json()["token"]

        # Çevrimdışı cihaz -> 503
        assert client.post("/admin/devices/p1/command", json={"action": "PING"}).status_code == 503

        # WS bağlantısı açıp panelden PING gönderelim
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json({"type": "hello", "proto": 1, "device_serial": "p1", "token": token})
            assert ws.receive_json()["type"] == "welcome"

            import threading

            resp_holder = {}

            def send_cmd():
                resp_holder["r"] = client.post("/admin/devices/p1/command", json={"action": "TAP", "params": {"x": 100, "y": 200}})

            t = threading.Thread(target=send_cmd)
            t.start()
            cmd = ws.receive_json()
            assert cmd["type"] == "cmd" and cmd["action"] == "TAP"
            ws.send_json({"type": "result", "id": cmd["id"], "ok": True, "data": {}})
            t.join(timeout=5)
            assert resp_holder["r"].status_code == 200

            # Screenshot testi
            def get_shot():
                resp_holder["s"] = client.get("/admin/devices/p1/screenshot")

            t2 = threading.Thread(target=get_shot)
            t2.start()
            cmd2 = ws.receive_json()
            assert cmd2["action"] == "SCREENCAP"
            fake_png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
            ws.send_json(
                {
                    "type": "result",
                    "id": cmd2["id"],
                    "ok": True,
                    "data": {"image_b64": base64.b64encode(fake_png).decode(), "format": "png"},
                }
            )
            t2.join(timeout=5)
            assert resp_holder["s"].status_code == 200
            assert resp_holder["s"].headers["content-type"] == "image/png"
            assert resp_holder["s"].content == fake_png


def test_admin_settings_public_url_propagates_everywhere(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), public_url="http://127.0.0.1:8600", ping_interval_s=60.0))
    with TestClient(app) as client:
        client.post("/admin/auth/setup", json={"password": "admin-parola-2026"})

        # Geçersiz URL reddedilir
        assert client.put("/admin/settings", json={"public_url": "ftp://bad"}).status_code == 400

        # Yeni VPS alan adını kaydet
        upd = client.put("/admin/settings", json={"public_url": "https://cihaz.atolyehanem.com/"})
        assert upd.status_code == 200
        assert upd.json()["public_url"] == "https://cihaz.atolyehanem.com"
        assert upd.json()["ws_url"] == "wss://cihaz.atolyehanem.com/agent/v1/connect"

        # 1. Yeni cihaz oluşturmada install_command yeni URL ile üretilmeli
        created = client.post("/admin/devices", json={"serial": "galaxy_a11"}).json()
        token = created["token"]
        assert "https://cihaz.atolyehanem.com/admin/agent/install.sh" in created["install_command"]

        # 2. install.sh içeriğindeki hem HTTP hem WSS adresleri yeni URL olmalı
        script = client.get(f"/admin/agent/install.sh?device=galaxy_a11&token={token}").text
        assert "https://cihaz.atolyehanem.com/agent/v1/phone_agent.py" in script
        assert "wss://cihaz.atolyehanem.com/agent/v1/connect" in script

        # 3. WS upgrade_required mesajındaki agent_url yeni URL olmalı
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json({"type": "hello", "proto": 0, "device_serial": "galaxy_a11", "token": token})
            msg = ws.receive_json()
            assert msg["type"] == "upgrade_required"
            assert msg["agent_url"] == "https://cihaz.atolyehanem.com/agent/v1/phone_agent.py"

        # 4. Admin tek tık diagnostic (dry_run)
        client.put("/admin/profiles/galaxy_a11/mt5", json={"data": {"coords": {"buy_btn": {"x": 10, "y": 20}}}})
        client.post("/admin/accounts", json={"device_serial": "galaxy_a11", "label": "Demo", "login": "1001"})
        diag = client.post("/admin/devices/galaxy_a11/diagnostic?dry_run=true")
        assert diag.status_code == 200
        assert diag.json()["passed"] == 8 and diag.json()["total"] == 8

        # 5. Coolify webhook ayarlı değilken deploy -> 400; kaydedince configured=True
        assert client.post("/admin/update/deploy").status_code == 400
        upd2 = client.put(
            "/admin/settings",
            json={
                "github_repo": "oguzgokyar/device-gateway",
                "deploy_webhook_url": "https://coolify.example.com/api/v1/deploy?uuid=abc&force=false",
                "deploy_webhook_token": "tok_test_123",
            },
        )
        assert upd2.status_code == 200
        assert upd2.json()["deploy_webhook_configured"] is True
        assert upd2.json()["deploy_token_configured"] is True
