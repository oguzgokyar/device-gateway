from __future__ import annotations

import pytest
from pydantic import ValidationError

from gateway.hub.protocol import Hello, Result, cmd_message, parse_agent_message


def test_hello_parses():
    msg = parse_agent_message(
        {"type": "hello", "proto": 1, "device_serial": "galaxy_a11", "token": "x" * 32, "agent_version": "1.0.0", "battery": 90}
    )
    assert isinstance(msg, Hello) and msg.device_serial == "galaxy_a11"


def test_hello_rejects_short_token():
    with pytest.raises(ValidationError):
        parse_agent_message({"type": "hello", "proto": 1, "device_serial": "p", "token": "short"})


def test_result_parses_error():
    msg = parse_agent_message({"type": "result", "id": "c-1", "ok": False, "error": {"code": "deadline_passed"}})
    assert isinstance(msg, Result) and msg.error is not None and msg.error.code == "deadline_passed"


def test_unknown_type_rejected():
    with pytest.raises(ValidationError):
        parse_agent_message({"type": "exec_shell", "cmd": "rm"})


def test_cmd_message_shape():
    m = cmd_message("c-1", "TAP", {"x": 1, "y": 2}, 123)
    assert m == {"type": "cmd", "id": "c-1", "action": "TAP", "params": {"x": 1, "y": 2}, "deadline_ms": 123}


def test_lot_alias_launch_mt5_allowed():
    assert cmd_message("c", "LAUNCH_MT5", {}, 1)["action"] == "LAUNCH_MT5"
