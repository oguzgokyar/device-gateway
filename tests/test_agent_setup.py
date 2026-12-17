from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from gateway.config import Settings
from gateway.main import create_app
from gateway.security.device_tokens import new_token


def test_download_phone_agent_py(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path)))
    with TestClient(app) as client:
        r = client.get("/agent/v1/phone_agent.py")
        assert r.status_code == 200
        assert "PROTO_VERSION = 1" in r.text


def test_install_sh_requires_valid_token(tmp_path: Path):
    app = create_app(Settings(data_dir=str(tmp_path), public_url="https://cihaz.atolyehanem.com"))
    plain, token_hash = new_token()
    app.state.db.create_device("galaxy_a11", token_hash, model="Galaxy-A11")

    with TestClient(app) as client:
        # Token yok -> 401
        assert client.get("/admin/agent/install.sh?device=galaxy_a11").status_code == 401
        # Yanlış token -> 401
        assert client.get("/admin/agent/install.sh?device=galaxy_a11&token=wrong").status_code == 401
        # Doğru token -> 200 ve chmod 600 token dosyası + --serial + --token-file
        r = client.get(f"/admin/agent/install.sh?device=galaxy_a11&token={plain}")
        assert r.status_code == 200
        assert "wss://cihaz.atolyehanem.com/agent/v1/connect" in r.text
        assert "chmod 600" in r.text
        assert "--serial" in r.text
        assert "--token-file" in r.text
