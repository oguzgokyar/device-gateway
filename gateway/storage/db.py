"""Minimalist SQLite (WAL) kalıcılık katmanı — sıfır ORM, hafif şema göçü."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class Database:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                serial TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                model TEXT NOT NULL DEFAULT 'Android',
                status TEXT NOT NULL DEFAULT 'offline',
                battery INTEGER,
                last_seen TEXT,
                agent_version TEXT NOT NULL DEFAULT '',
                token_hash TEXT NOT NULL,
                profile_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                actor TEXT NOT NULL,
                device_serial TEXT,
                action TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                ok INTEGER NOT NULL DEFAULT 1,
                duration_ms INTEGER,
                error TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_audit_device_ts ON audit_events(device_serial, id DESC);
            """
        )
        self._conn.commit()

    def _ensure_columns(self, table: str, columns: dict[str, str]) -> None:
        existing = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
        for col, ddl in columns.items():
            if col not in existing:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ---- devices ----

    def create_device(
        self,
        serial: str,
        token_hash: str,
        *,
        name: Optional[str] = None,
        model: str = "Android",
        profile_id: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO devices (serial, name, model, status, token_hash, profile_id, created_at, updated_at)
                VALUES (?, ?, ?, 'offline', ?, ?, ?, ?)
                """,
                (serial, name or serial, model, token_hash, profile_id, now, now),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM devices WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def get_device_by_serial(self, serial: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM devices WHERE serial = ?", (serial,)).fetchone()
            return dict(row) if row else None

    def get_device(self, device_id: int) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
            return dict(row) if row else None

    def list_devices(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM devices ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]

    def update_device_token(self, serial: str, token_hash: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE devices SET token_hash = ?, updated_at = ? WHERE serial = ?",
                (token_hash, utc_now_iso(), serial),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def set_device_online(
        self,
        serial: str,
        *,
        model: Optional[str] = None,
        agent_version: Optional[str] = None,
        battery: Optional[int] = None,
    ) -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE devices
                SET status = 'online',
                    model = COALESCE(?, model),
                    agent_version = COALESCE(?, agent_version),
                    battery = COALESCE(?, battery),
                    last_seen = ?,
                    updated_at = ?
                WHERE serial = ?
                """,
                (model, agent_version, battery, now, now, serial),
            )
            self._conn.commit()

    def set_device_offline(self, serial: str) -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                "UPDATE devices SET status = 'offline', updated_at = ? WHERE serial = ?",
                (now, serial),
            )
            self._conn.commit()

    def touch_device(self, serial: str, *, battery: Optional[int] = None) -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                UPDATE devices
                SET battery = COALESCE(?, battery),
                    last_seen = ?,
                    updated_at = ?
                WHERE serial = ?
                """,
                (battery, now, now, serial),
            )
            self._conn.commit()

    def mark_all_offline(self) -> None:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute("UPDATE devices SET status = 'offline', updated_at = ?", (now,))
            self._conn.commit()

    def delete_device(self, serial: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM devices WHERE serial = ?", (serial,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---- audit_events ----

    def add_audit(
        self,
        actor: str,
        action: str,
        *,
        device_serial: Optional[str] = None,
        params: Optional[dict[str, Any]] = None,
        ok: bool = True,
        duration_ms: Optional[int] = None,
        error: Optional[str] = None,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO audit_events (ts, actor, device_serial, action, params_json, ok, duration_ms, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    utc_now_iso(),
                    actor,
                    device_serial,
                    action,
                    json.dumps(params or {}, ensure_ascii=False),
                    1 if ok else 0,
                    duration_ms,
                    error,
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_audit(self, *, device_serial: Optional[str] = None, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            if device_serial:
                rows = self._conn.execute(
                    "SELECT * FROM audit_events WHERE device_serial = ? ORDER BY id DESC LIMIT ?",
                    (device_serial, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM audit_events ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["ok"] = bool(d["ok"])
                d["params"] = json.loads(d.pop("params_json") or "{}")
                out.append(d)
            return out
