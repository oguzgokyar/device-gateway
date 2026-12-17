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

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS device_profiles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_serial TEXT NOT NULL,
                skill_name TEXT NOT NULL,
                data_json TEXT NOT NULL DEFAULT '{}',
                updated_at TEXT NOT NULL,
                UNIQUE(device_serial, skill_name)
            );

            CREATE TABLE IF NOT EXISTS clients (
                id TEXT PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                api_key_hash TEXT UNIQUE NOT NULL,
                scopes_json TEXT NOT NULL DEFAULT '[]',
                allowed_devices_json TEXT NOT NULL DEFAULT '["*"]',
                webhook_url TEXT NOT NULL DEFAULT '',
                webhook_secret TEXT NOT NULL DEFAULT '',
                kill_switch INTEGER NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS leases (
                device_serial TEXT PRIMARY KEY,
                lease_id TEXT UNIQUE NOT NULL,
                client_id TEXT NOT NULL,
                expires_at_epoch REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                client_id TEXT NOT NULL,
                device_serial TEXT NOT NULL,
                skill TEXT NOT NULL,
                action TEXT NOT NULL,
                params_json TEXT NOT NULL DEFAULT '{}',
                idempotency_key TEXT,
                status TEXT NOT NULL,
                dry_run INTEGER NOT NULL DEFAULT 0,
                expires_at_ms INTEGER,
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT,
                result_json TEXT,
                error_json TEXT,
                evidence_json TEXT NOT NULL DEFAULT '[]',
                UNIQUE(client_id, idempotency_key)
            );

            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY,
                device_serial TEXT NOT NULL,
                label TEXT NOT NULL,
                login TEXT NOT NULL,
                server TEXT NOT NULL DEFAULT '',
                max_lot REAL NOT NULL DEFAULT 0.1,
                daily_max_orders INTEGER NOT NULL DEFAULT 10,
                orders_today INTEGER NOT NULL DEFAULT 0,
                orders_date TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_device_status ON tasks(device_serial, status);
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

    # ---- settings ----

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
            self._conn.commit()

    # ---- device_profiles (device_serial + skill_name) ----

    def upsert_profile(self, device_serial: str, skill_name: str, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        raw = json.dumps(data, ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO device_profiles (device_serial, skill_name, data_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(device_serial, skill_name)
                DO UPDATE SET data_json = excluded.data_json, updated_at = excluded.updated_at
                """,
                (device_serial, skill_name, raw, now),
            )
            self._conn.commit()
            return self.get_profile(device_serial, skill_name) or {}

    def get_profile(self, device_serial: str, skill_name: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM device_profiles WHERE device_serial = ? AND skill_name = ?",
                (device_serial, skill_name),
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["data"] = json.loads(d.pop("data_json") or "{}")
            return d

    def list_profiles(self, *, device_serial: Optional[str] = None, skill_name: Optional[str] = None) -> list[dict[str, Any]]:
        clauses: list[str] = []
        vals: list[Any] = []
        if device_serial:
            clauses.append("device_serial = ?")
            vals.append(device_serial)
        if skill_name:
            clauses.append("skill_name = ?")
            vals.append(skill_name)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM device_profiles {where} ORDER BY device_serial, skill_name",
                tuple(vals),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["data"] = json.loads(d.pop("data_json") or "{}")
                out.append(d)
            return out

    def delete_profile(self, device_serial: str, skill_name: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM device_profiles WHERE device_serial = ? AND skill_name = ?",
                (device_serial, skill_name),
            )
            self._conn.commit()
            return cur.rowcount > 0

    # ---- clients ----

    @staticmethod
    def _decode_client(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["scopes"] = json.loads(d.pop("scopes_json") or "[]")
        d["allowed_devices"] = json.loads(d.pop("allowed_devices_json") or '["*"]')
        d["kill_switch"] = bool(d["kill_switch"])
        d["active"] = bool(d["active"])
        return d

    def create_client(
        self,
        client_id: str,
        name: str,
        api_key_hash: str,
        *,
        scopes: list[str],
        allowed_devices: Optional[list[str]] = None,
        webhook_url: str = "",
        webhook_secret: str = "",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO clients (id, name, api_key_hash, scopes_json, allowed_devices_json, webhook_url, webhook_secret, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    client_id,
                    name,
                    api_key_hash,
                    json.dumps(scopes),
                    json.dumps(allowed_devices if allowed_devices is not None else ["*"]),
                    webhook_url,
                    webhook_secret,
                    now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
            return self._decode_client(row)

    def get_client_by_key_hash(self, api_key_hash: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM clients WHERE api_key_hash = ? AND active = 1",
                (api_key_hash,),
            ).fetchone()
            return self._decode_client(row) if row else None

    def get_client(self, client_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
            return self._decode_client(row) if row else None

    def list_clients(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM clients ORDER BY created_at ASC").fetchall()
            return [self._decode_client(r) for r in rows]

    def set_client_kill_switch(self, client_id: str, active: bool) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE clients SET kill_switch = ? WHERE id = ?",
                (1 if active else 0, client_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def delete_client(self, client_id: str) -> bool:
        with self._lock:
            self._conn.execute("DELETE FROM leases WHERE client_id = ?", (client_id,))
            cur = self._conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---- leases ----

    def get_lease(self, device_serial: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM leases WHERE device_serial = ?", (device_serial,)).fetchone()
            return dict(row) if row else None

    def upsert_lease(self, device_serial: str, lease_id: str, client_id: str, expires_at_epoch: float) -> dict[str, Any]:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO leases (device_serial, lease_id, client_id, expires_at_epoch)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(device_serial) DO UPDATE
                SET lease_id = excluded.lease_id, client_id = excluded.client_id, expires_at_epoch = excluded.expires_at_epoch
                """,
                (device_serial, lease_id, client_id, expires_at_epoch),
            )
            self._conn.commit()
            return self.get_lease(device_serial) or {}

    def delete_lease(self, device_serial: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM leases WHERE device_serial = ?", (device_serial,))
            self._conn.commit()
            return cur.rowcount > 0

    def purge_expired_leases(self, now_epoch: float) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM leases WHERE expires_at_epoch <= ?",
                (now_epoch,),
            ).fetchall()
            expired = [dict(r) for r in rows]
            if expired:
                self._conn.execute("DELETE FROM leases WHERE expires_at_epoch <= ?", (now_epoch,))
                self._conn.commit()
            return expired

    # ---- tasks ----

    @staticmethod
    def _decode_task(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["params"] = json.loads(d.pop("params_json") or "{}")
        d["dry_run"] = bool(d["dry_run"])
        r_raw = d.pop("result_json")
        e_raw = d.pop("error_json")
        d["result"] = json.loads(r_raw) if r_raw else None
        d["error"] = json.loads(e_raw) if e_raw else None
        d["evidence"] = json.loads(d.pop("evidence_json") or "[]")
        return d

    def create_task(
        self,
        *,
        task_id: str,
        client_id: str,
        device_serial: str,
        skill: str,
        action: str,
        params: dict[str, Any],
        idempotency_key: Optional[str],
        status: str,
        dry_run: bool,
        expires_at_ms: Optional[int],
        error: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO tasks (
                    id, client_id, device_serial, skill, action, params_json,
                    idempotency_key, status, dry_run, expires_at_ms, created_at,
                    finished_at, error_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    client_id,
                    device_serial,
                    skill,
                    action,
                    json.dumps(params, ensure_ascii=False),
                    idempotency_key,
                    status,
                    1 if dry_run else 0,
                    expires_at_ms,
                    now,
                    now if status in ("rejected", "expired") else None,
                    json.dumps(error, ensure_ascii=False) if error else None,
                ),
            )
            self._conn.commit()
            return self.get_task(task_id) or {}

    def get_task(self, task_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return self._decode_task(row) if row else None

    def get_task_by_idempotency(self, client_id: str, idempotency_key: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tasks WHERE client_id = ? AND idempotency_key = ?",
                (client_id, idempotency_key),
            ).fetchone()
            return self._decode_task(row) if row else None

    def update_task(
        self,
        task_id: str,
        *,
        status: str,
        started_at: Optional[str] = None,
        finished_at: Optional[str] = None,
        result: Optional[dict[str, Any]] = None,
        error: Optional[dict[str, Any]] = None,
        evidence: Optional[list[dict[str, Any]]] = None,
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._conn.execute(
                """
                UPDATE tasks
                SET status = ?,
                    started_at = COALESCE(?, started_at),
                    finished_at = COALESCE(?, finished_at),
                    result_json = COALESCE(?, result_json),
                    error_json = COALESCE(?, error_json),
                    evidence_json = COALESCE(?, evidence_json)
                WHERE id = ?
                """,
                (
                    status,
                    started_at,
                    finished_at,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    json.dumps(error, ensure_ascii=False) if error is not None else None,
                    json.dumps(evidence, ensure_ascii=False) if evidence is not None else None,
                    task_id,
                ),
            )
            self._conn.commit()
            return self.get_task(task_id)

    def list_tasks(
        self,
        *,
        client_id: Optional[str] = None,
        device_serial: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        vals: list[Any] = []
        if client_id:
            clauses.append("client_id = ?")
            vals.append(client_id)
        if device_serial:
            clauses.append("device_serial = ?")
            vals.append(device_serial)
        if status:
            clauses.append("status = ?")
            vals.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        vals.append(limit)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT * FROM tasks {where} ORDER BY created_at DESC LIMIT ?",
                tuple(vals),
            ).fetchall()
            return [self._decode_task(r) for r in rows]

    def mark_running_tasks_failed_restart(self) -> int:
        now = utc_now_iso()
        err = json.dumps({"code": "restart", "message": "Servis yeniden başlatıldı"})
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status = 'failed', finished_at = ?, error_json = ? WHERE status IN ('queued', 'running')",
                (now, err),
            )
            self._conn.commit()
            return cur.rowcount

    # ---- accounts (manuel kayıt; otomatik/sahte hesap yok, E6) ----

    def create_account(
        self,
        account_id: str,
        device_serial: str,
        *,
        label: str,
        login: str,
        server: str = "",
        max_lot: float = 0.1,
        daily_max_orders: int = 10,
        enabled: bool = True,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO accounts (id, device_serial, label, login, server, max_lot, daily_max_orders, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (account_id, device_serial, label, login, server, float(max_lot), int(daily_max_orders), 1 if enabled else 0, now),
            )
            self._conn.commit()
            return self.get_account(account_id) or {}

    def get_account(self, account_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["enabled"] = bool(d["enabled"])
            return d

    def list_accounts(self, *, device_serial: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock:
            if device_serial:
                rows = self._conn.execute("SELECT * FROM accounts WHERE device_serial = ? ORDER BY created_at ASC", (device_serial,)).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM accounts ORDER BY created_at ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["enabled"] = bool(d["enabled"])
                out.append(d)
            return out

    def increment_account_orders(self, account_id: str, today_iso: str) -> int:
        with self._lock:
            row = self._conn.execute("SELECT orders_today, orders_date FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if not row:
                return 0
            count = int(row["orders_today"]) + 1 if row["orders_date"] == today_iso else 1
            self._conn.execute(
                "UPDATE accounts SET orders_today = ?, orders_date = ? WHERE id = ?",
                (count, today_iso, account_id),
            )
            self._conn.commit()
            return count

    def delete_account(self, account_id: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            self._conn.commit()
            return cur.rowcount > 0
