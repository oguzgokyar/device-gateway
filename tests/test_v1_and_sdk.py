from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from gateway.api.events import sign_webhook_payload
from gateway.config import Settings
from gateway.main import create_app

SDK_PATH = Path(__file__).resolve().parents[1] / "sdk" / "python" / "device_gateway_client.py"


def _load_sdk():
    spec = importlib.util.spec_from_file_location("device_gateway_client", SDK_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sdk_end_to_end_lease_idempotency_and_conflict(tmp_path: Path):
    sdk = _load_sdk()
    app = create_app(Settings(data_dir=str(tmp_path), ping_interval_s=60.0))

    with TestClient(app) as tc:
        # Admin kurulum + cihaz + 2 istemci proje
        tc.post("/admin/auth/setup", json={"password": "admin-parola-2026"})
        tc.post("/admin/devices", json={"serial": "galaxy_a11", "model": "Galaxy-A11"})

        c1_key = tc.post(
            "/admin/clients",
            json={"name": "mumcu", "scopes": ["devices:view", "devices:control", "tasks:echo"], "allowed_devices": ["galaxy_a11"]},
        ).json()["api_key"]
        c2_key = tc.post(
            "/admin/clients",
            json={"name": "lot", "scopes": ["devices:view", "devices:control", "tasks:echo"], "allowed_devices": ["galaxy_a11"]},
        ).json()["api_key"]

        mumcu = sdk.DeviceGatewayClient("http://testserver", c1_key, client=tc)
        lot = sdk.DeviceGatewayClient("http://testserver", c2_key, client=tc)

        # Dinamik skill keşfi ve tek-dosya SDK indirme ucu
        assert tc.get("/v1/sdk/python").status_code == 200
        assert "class DeviceGatewayClient" in tc.get("/v1/sdk/python").text
        skills = mumcu.skills()
        assert any(s["name"] == "echo" for s in skills)

        # Kirasız görev -> 409 lease_required
        with pytest.raises(sdk.GatewayError) as exc:
            mumcu.create_task("galaxy_a11", "echo", "ping", {"message": "hi"})
        assert exc.value.status_code == 409 and exc.value.code == "lease_required"

        # Kira al
        lease = mumcu.lease("galaxy_a11", ttl_s=120)
        assert lease["device_serial"] == "galaxy_a11"

        # Başka proje aynı cihazı kiralayamaz -> 409 lease_conflict
        with pytest.raises(sdk.GatewayError) as exc2:
            lot.lease("galaxy_a11", ttl_s=60)
        assert exc2.value.status_code == 409 and exc2.value.code == "lease_conflict"

        # İdempotent görev gönder + bekle
        t1 = mumcu.create_task("galaxy_a11", "echo", "ping", {"message": "merhaba"}, idempotency_key="req-1")
        t2 = mumcu.create_task("galaxy_a11", "echo", "ping", {"message": "merhaba"}, idempotency_key="req-1")
        assert t1["task_id"] == t2["task_id"]

        done = mumcu.wait_task(t1["task_id"], poll_s=0.02, timeout_s=5.0)
        assert done["status"] == "succeeded"
        assert done["result"]["echo"] == "merhaba"

        # Kill-switch aktifken yeni görev rejected olmalı
        mumcu.kill_switch(True)
        rej = mumcu.create_task("galaxy_a11", "echo", "ping", {"message": "blocked"})
        assert rej["status"] == "rejected"
        assert rej["error"]["code"] == "kill_switch"
        mumcu.kill_switch(False)

        # Kirayı bırak -> lot artık kiralayabilir
        mumcu.release_lease("galaxy_a11")
        lease2 = lot.lease("galaxy_a11", ttl_s=60)
        assert lease2["device_serial"] == "galaxy_a11"


def test_webhook_signature_verification():
    sdk = _load_sdk()
    body = b'{"event":"task.updated"}'
    sig = sign_webhook_payload("gizli-anahtar", body)
    assert sdk.verify_webhook("gizli-anahtar", body, sig) is True
    assert sdk.verify_webhook("yanlis", body, sig) is False
    assert sdk.verify_webhook("gizli-anahtar", body + b"x", sig) is False
