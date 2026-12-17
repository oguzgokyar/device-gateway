from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from gateway.config import Settings
from gateway.hub.protocol import CLOSE_AUTH_FAILED, CLOSE_REPLACED, CLOSE_UPGRADE_REQUIRED
from gateway.main import create_app
from gateway.security.device_tokens import new_token


def _make_app(tmp_path: Path, **overrides):
    cfg = Settings(
        data_dir=str(tmp_path),
        ping_interval_s=overrides.get("ping_interval_s", 60.0),
        liveness_timeout_s=overrides.get("liveness_timeout_s", 120.0),
        hello_timeout_s=overrides.get("hello_timeout_s", 0.3),
        command_timeout_s=overrides.get("command_timeout_s", 5.0),
    )
    return create_app(cfg)


def test_ws_rejects_wrong_token(tmp_path: Path):
    app = _make_app(tmp_path)
    _, token_hash = new_token()
    app.state.db.create_device("galaxy_a11", token_hash)

    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json(
                {
                    "type": "hello",
                    "proto": 1,
                    "device_serial": "galaxy_a11",
                    "token": "wrong_token_1234567890",
                    "agent_version": "1.0.0",
                }
            )
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == CLOSE_AUTH_FAILED
        assert not app.state.hub.is_online("galaxy_a11")


def test_ws_rejects_unknown_device(tmp_path: Path):
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json(
                {
                    "type": "hello",
                    "proto": 1,
                    "device_serial": "bilinmeyen",
                    "token": "x" * 32,
                }
            )
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == CLOSE_AUTH_FAILED


def test_ws_closes_on_hello_timeout(tmp_path: Path):
    app = _make_app(tmp_path, hello_timeout_s=0.1)
    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws:
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == CLOSE_AUTH_FAILED


def test_ws_upgrade_required_for_old_proto(tmp_path: Path):
    app = _make_app(tmp_path)
    plain, token_hash = new_token()
    app.state.db.create_device("galaxy_a11", token_hash)

    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json(
                {
                    "type": "hello",
                    "proto": 0,
                    "device_serial": "galaxy_a11",
                    "token": plain,
                }
            )
            msg = ws.receive_json()
            assert msg["type"] == "upgrade_required"
            assert msg["min_proto"] == 1
            assert msg["agent_url"].endswith("/agent/v1/phone_agent.py")
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_json()
            assert exc.value.code == CLOSE_UPGRADE_REQUIRED


def test_ws_handshake_heartbeat_and_disconnect(tmp_path: Path):
    app = _make_app(tmp_path)
    plain, token_hash = new_token()
    app.state.db.create_device("galaxy_a11", token_hash)

    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws:
            ws.send_json(
                {
                    "type": "hello",
                    "proto": 1,
                    "device_serial": "galaxy_a11",
                    "token": plain,
                    "agent_version": "1.0.0",
                    "model": "Galaxy-A11",
                    "battery": 88,
                }
            )
            welcome = ws.receive_json()
            assert welcome["type"] == "welcome"
            assert welcome["proto"] == 1
            assert app.state.hub.is_online("galaxy_a11")
            assert app.state.db.get_device_by_serial("galaxy_a11")["status"] == "online"

            ws.send_json({"type": "heartbeat", "battery": 84, "charging": False})
            ws.send_json({"type": "pong", "t": 12345})

        # Bağlantı kapanınca offline olmalı
        assert not app.state.hub.is_online("galaxy_a11")
        dev = app.state.db.get_device_by_serial("galaxy_a11")
        assert dev["status"] == "offline"
        assert dev["battery"] == 84


def test_ws_second_connection_replaces_first(tmp_path: Path):
    app = _make_app(tmp_path)
    plain, token_hash = new_token()
    app.state.db.create_device("galaxy_a11", token_hash)

    with TestClient(app) as client:
        with client.websocket_connect("/agent/v1/connect") as ws1:
            ws1.send_json({"type": "hello", "proto": 1, "device_serial": "galaxy_a11", "token": plain})
            assert ws1.receive_json()["type"] == "welcome"

            with client.websocket_connect("/agent/v1/connect") as ws2:
                ws2.send_json({"type": "hello", "proto": 1, "device_serial": "galaxy_a11", "token": plain})
                assert ws2.receive_json()["type"] == "welcome"

                # Eski bağlantı 4409 ile kapatılmış olmalı
                with pytest.raises(WebSocketDisconnect) as exc:
                    ws1.receive_json()
                assert exc.value.code == CLOSE_REPLACED

                # Yeni bağlantı hâlâ çevrimiçi
                assert app.state.hub.is_online("galaxy_a11")
                assert app.state.db.get_device_by_serial("galaxy_a11")["status"] == "online"
