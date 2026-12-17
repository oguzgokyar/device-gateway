from fastapi.testclient import TestClient

from gateway.main import create_app


def test_healthz():
    client = TestClient(create_app())
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["proto"] == 1 and body["devices_online"] == 0


def test_spa_deep_links_when_web_built():
    from pathlib import Path

    if not (Path(__file__).resolve().parents[1] / "web" / "dist" / "index.html").is_file():
        return
    client = TestClient(create_app())
    for path in ("/api", "/setup", "/devices", "/settings"):
        r = client.get(path)
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
