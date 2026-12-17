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


def test_admin_auth_and_device_crud(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0))
    with TestClient(app) as client:
        assert client.get("/admin/auth/status").json() == {"configured": False, "authenticated": False}
        assert client.get("/admin/devices").status_code == 401

        r = client.post("/admin/auth/setup", json={"password": "admin-parola-2026"})
        assert r.status_code == 200
        assert client.get("/admin/auth/status").json() == {"configured": True, "authenticated": True}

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
