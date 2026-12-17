from fastapi.testclient import TestClient

from gateway.main import create_app


def test_healthz():
    client = TestClient(create_app())
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["proto"] == 1 and body["devices_online"] == 0
