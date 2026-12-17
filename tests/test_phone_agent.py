from __future__ import annotations

import importlib.util
import time
from pathlib import Path

AGENT_PATH = Path(__file__).resolve().parents[1] / "agent" / "phone_agent.py"


def _load_agent_module():
    spec = importlib.util.spec_from_file_location("phone_agent", AGENT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_escape_adb_text():
    agent = _load_agent_module()
    assert agent._escape_adb_text("hello world") == "hello%sworld"
    assert agent._escape_adb_text("0.01") == "0.01"


def test_handle_cmd_rejects_expired_deadline(monkeypatch):
    agent = _load_agent_module()
    called = []
    monkeypatch.setattr(agent, "_execute_action", lambda *a, **kw: called.append(a))

    res = agent.handle_cmd("127.0.0.1:5555", {"type": "cmd", "id": "c-1", "action": "TAP", "params": {"x": 1, "y": 2}, "deadline_ms": 1})
    assert res["type"] == "result"
    assert res["id"] == "c-1"
    assert res["ok"] is False
    assert res["error"]["code"] == "deadline_passed"
    assert called == []


def test_handle_cmd_executes_and_wraps_result(monkeypatch):
    agent = _load_agent_module()
    monkeypatch.setattr(agent, "_execute_action", lambda target, action, params: {"battery": 91, "target": target})

    future_ms = int(time.time() * 1000) + 10_000
    res = agent.handle_cmd("127.0.0.1:5555", {"type": "cmd", "id": "c-2", "action": "PING", "params": {}, "deadline_ms": future_ms})
    assert res["type"] == "result"
    assert res["id"] == "c-2"
    assert res["ok"] is True
    assert res["data"]["battery"] == 91
    assert isinstance(res["duration_ms"], int)


def test_batch_executes_steps_in_order(monkeypatch):
    agent = _load_agent_module()
    seen = []

    def fake_adb(target, *args, binary=False):
        seen.append(args)
        return 0, ""

    monkeypatch.setattr(agent, "_detect_adb_target", lambda preferred: preferred)
    monkeypatch.setattr(agent, "_adb", fake_adb)

    data = agent._execute_action(
        "127.0.0.1:5555",
        "BATCH",
        {
            "steps": [
                {"action": "TAP", "params": {"x": 10, "y": 20}},
                {"action": "TYPE", "params": {"text": "0.10"}},
            ]
        },
    )
    assert data["steps_ok"] == 2
    assert any("tap" in a for a in seen)
    assert any("text" in a for a in seen)


def test_launch_app_generic_package(monkeypatch):
    agent = _load_agent_module()
    seen = []

    def fake_adb(target, *args, binary=False):
        seen.append(args)
        return 0, ""

    monkeypatch.setattr(agent, "_detect_adb_target", lambda preferred: preferred)
    monkeypatch.setattr(agent, "_adb", fake_adb)

    data = agent._execute_action("127.0.0.1:5555", "LAUNCH_APP", {"package": "com.example.app"})
    assert data["package"] == "com.example.app"
    assert any("com.example.app" in a for a in seen)


def test_detect_adb_target_falls_back_to_mdns(monkeypatch):
    agent = _load_agent_module()

    class FakeRes:
        def __init__(self, stdout: str) -> None:
            self.stdout = stdout

    def fake_run(cmd, **kwargs):
        if cmd[:2] == ["adb", "devices"]:
            return FakeRes("List of devices attached\n\n")
        if cmd[:2] == ["adb", "connect"] and cmd[2] == "127.0.0.1:5555":
            return FakeRes("failed to connect to 127.0.0.1:5555")
        if cmd[:2] == ["adb", "mdns"]:
            return FakeRes("List of discovered mdns services\nadb-123\t_adb-tls-connect._tcp\t192.168.1.42:41235\n")
        if cmd[:2] == ["adb", "connect"] and cmd[2] == "192.168.1.42:41235":
            return FakeRes("connected to 192.168.1.42:41235")
        return FakeRes("")

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    assert agent._detect_adb_target("127.0.0.1:5555") == "192.168.1.42:41235"
