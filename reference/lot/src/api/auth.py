"""Admin authentication: one scrypt-hashed admin password, HMAC-signed HttpOnly session cookie.

Fail-closed: when no password hash is configured every protected endpoint answers 401.
Tests (and only tests) may bypass auth with ``SINYALCI_AUTH_DISABLED=1``.

Set or reset the password inside the container (reads the new password from stdin):
    python -m api.auth set-password --db /app/data/treader.db
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sys
import time
from collections import defaultdict, deque
from typing import Any, Optional

COOKIE_NAME = "sinyalci_session"
SESSION_TTL_S = 7 * 24 * 3600
MIN_PASSWORD_LEN = 12
_HASH_KEY = "auth_admin_hash"
_SECRET_KEY = "auth_session_secret"
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}

# Paths reachable without a session. Everything else under /api, /ws, /docs is protected.
PUBLIC_PATHS = {
    "/api/auth/login",
    "/api/auth/status",
    "/api/agent/phone_agent.py",  # agent source code only, contains no secret
    "/api/agent/install.sh",      # checks the agent token itself (see agent_setup)
}


def auth_disabled() -> bool:
    return os.environ.get("SINYALCI_AUTH_DISABLED") == "1"


def is_protected(path: str) -> bool:
    if path in PUBLIC_PATHS or path.startswith("/ws/agent/"):
        return False
    return path.startswith(("/api", "/ws", "/docs", "/redoc", "/openapi.json"))


# --- password hashing -------------------------------------------------------
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt_b64), **_SCRYPT)
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False


def password_configured(db: Any) -> bool:
    return bool(db.get_setting(_HASH_KEY, ""))


def set_password(db: Any, password: str) -> None:
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Parola en az {MIN_PASSWORD_LEN} karakter olmalı.")
    db.set_setting(_HASH_KEY, hash_password(password))
    # rotating the session secret logs out every existing session
    db.set_setting(_SECRET_KEY, secrets.token_hex(32))


def check_password(db: Any, password: str) -> bool:
    stored = db.get_setting(_HASH_KEY, "")
    return bool(stored) and verify_password(password, stored)


# --- session cookie ---------------------------------------------------------
def _session_secret(db: Any) -> bytes:
    secret = db.get_setting(_SECRET_KEY, "")
    if not secret:
        secret = secrets.token_hex(32)
        db.set_setting(_SECRET_KEY, secret)
    return secret.encode()


def issue_session(db: Any, now: Optional[float] = None) -> str:
    exp = int((now or time.time()) + SESSION_TTL_S)
    nonce = secrets.token_hex(8)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(_session_secret(db), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def valid_session(db: Any, cookie: Optional[str], now: Optional[float] = None) -> bool:
    if not cookie or not password_configured(db):
        return False
    try:
        exp_s, nonce, sig = cookie.split(".")
        expected = hmac.new(_session_secret(db), f"{exp_s}.{nonce}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected) and int(exp_s) > (now or time.time())
    except Exception:
        return False


def request_authenticated(db: Any, cookies: dict[str, str]) -> bool:
    return auth_disabled() or valid_session(db, cookies.get(COOKIE_NAME))


def mask_secret(value: Optional[str], visible: int = 4) -> str:
    """Display form of a secret: only the last ``visible`` characters (nothing of a short secret); '' when unset."""
    value = (value or "").strip()
    if not value:
        return ""
    tail = value[-visible:] if len(value) >= 4 * visible else ""
    return "••••••••" + tail


# --- login throttling -------------------------------------------------------
class LoginThrottle:
    """At most ``max_fails`` failed logins per client within ``window_s`` seconds."""

    def __init__(self, max_fails: int = 5, window_s: float = 300.0) -> None:
        self.max_fails = max_fails
        self.window_s = window_s
        self._fails: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> deque[float]:
        q = self._fails[key]
        while q and now - q[0] > self.window_s:
            q.popleft()
        return q

    def blocked(self, key: str, now: Optional[float] = None) -> bool:
        return len(self._prune(key, now or time.time())) >= self.max_fails

    def fail(self, key: str, now: Optional[float] = None) -> None:
        now = now or time.time()
        self._prune(key, now).append(now)

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)


def _cli(argv: list[str]) -> int:
    import argparse
    import getpass

    parser = argparse.ArgumentParser(prog="python -m api.auth")
    parser.add_argument("command", choices=["set-password"])
    parser.add_argument("--db", default="data/treader.db")
    args = parser.parse_args(argv)

    from api.db import Database

    pw = sys.stdin.readline().rstrip("\n") if not sys.stdin.isatty() else getpass.getpass("Yeni parola: ")
    db = Database(args.db)
    set_password(db, pw)
    db.add_log("Yönetici parolası ayarlandı; tüm oturumlar sonlandırıldı.", level="WARN")
    print("ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli(sys.argv[1:]))
