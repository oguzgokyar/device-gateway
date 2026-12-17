from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from gateway.security.device_tokens import new_token
from gateway.storage.db import Database


def test_db_creates_tables_and_wal_mode(tmp_path: Path):
    db_file = tmp_path / "gateway.db"
    db = Database(str(db_file))
    try:
        mode = db._conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert mode.lower() == "wal"
        tables = {r[0] for r in db._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        assert {"devices", "audit_events"}.issubset(tables)
    finally:
        db.close()


def test_device_crud_and_status_lifecycle():
    db = Database(":memory:")
    try:
        _, token_hash = new_token()
        dev = db.create_device("galaxy_a11", token_hash, name="Galaxy A11", model="SM-A115F")
        assert dev["serial"] == "galaxy_a11"
        assert dev["status"] == "offline"
        assert dev["token_hash"] == token_hash

        # Aynı serial tekrar eklenemez (E7: UNIQUE serial)
        with pytest.raises(sqlite3.IntegrityError):
            db.create_device("galaxy_a11", token_hash)

        db.set_device_online("galaxy_a11", model="Galaxy-A11", agent_version="1.0.0", battery=85)
        got = db.get_device_by_serial("galaxy_a11")
        assert got is not None
        assert got["status"] == "online"
        assert got["battery"] == 85
        assert got["agent_version"] == "1.0.0"
        assert got["last_seen"] is not None

        db.touch_device("galaxy_a11", battery=80)
        assert db.get_device_by_serial("galaxy_a11")["battery"] == 80

        db.set_device_offline("galaxy_a11")
        assert db.get_device_by_serial("galaxy_a11")["status"] == "offline"

        _, new_hash = new_token()
        assert db.update_device_token("galaxy_a11", new_hash) is True
        assert db.get_device_by_serial("galaxy_a11")["token_hash"] == new_hash

        assert db.delete_device("galaxy_a11") is True
        assert db.get_device_by_serial("galaxy_a11") is None
    finally:
        db.close()


def test_mark_all_offline():
    db = Database(":memory:")
    try:
        _, h = new_token()
        db.create_device("d1", h)
        db.create_device("d2", h)
        db.set_device_online("d1")
        db.set_device_online("d2")
        db.mark_all_offline()
        assert all(d["status"] == "offline" for d in db.list_devices())
    finally:
        db.close()


def test_audit_events():
    db = Database(":memory:")
    try:
        ev_id = db.add_audit("agent:d1", "connect", device_serial="d1", params={"model": "A11"}, ok=True, duration_ms=12)
        assert ev_id > 0
        db.add_audit("admin", "rotate_token", device_serial="d2", ok=True)

        all_events = db.list_audit()
        assert len(all_events) == 2
        assert all_events[0]["action"] == "rotate_token"  # en yeni önce

        d1_events = db.list_audit(device_serial="d1")
        assert len(d1_events) == 1
        assert d1_events[0]["params"] == {"model": "A11"}
    finally:
        db.close()
