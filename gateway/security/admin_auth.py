"""Yönetici kimlik doğrulaması: scrypt parola + HMAC imzalı HttpOnly oturum çerezi."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time
from collections import defaultdict, deque
from typing import Any, Optional

from fastapi import HTTPException, Request

COOKIE_NAME = "dg_session"
SESSION_TTL_S = 7 * 24 * 3600
MIN_PASSWORD_LEN = 8
_HASH_KEY = "auth_admin_hash"
_SECRET_KEY = "auth_session_secret"
_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt_b64, dk_b64 = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode("utf-8"), salt=base64.b64decode(salt_b64), **_SCRYPT)
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False


def _configured_hash(db: Any, cfg: Any) -> str:
    """Önce DB'de (panelden) kaydedilmiş parola hash'ini, yoksa DG_ADMIN_PASSWORD_HASH env'ini okur."""
    return db.get_setting(_HASH_KEY, "").strip() or (getattr(cfg, "admin_password_hash", "") or "").strip()


def _session_secret(db: Any, cfg: Any) -> bytes:
    secret = (getattr(cfg, "session_secret", "") or "").strip() or db.get_setting(_SECRET_KEY, "")
    if not secret:
        secret = secrets.token_hex(32)
        db.set_setting(_SECRET_KEY, secret)
    return secret.encode("utf-8")


def password_configured(db: Any, cfg: Any = None) -> bool:
    return bool(_configured_hash(db, cfg))


def set_password(db: Any, password: str) -> None:
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Parola en az {MIN_PASSWORD_LEN} karakter olmalı")
    db.set_setting(_HASH_KEY, hash_password(password))
    db.set_setting(_SECRET_KEY, secrets.token_hex(32))


def check_password(db: Any, password: str, cfg: Any = None) -> bool:
    stored = _configured_hash(db, cfg)
    return bool(stored) and verify_password(password, stored)


def issue_session(db: Any, cfg: Any = None, now: Optional[float] = None) -> str:
    exp = int((now or time.time()) + SESSION_TTL_S)
    nonce = secrets.token_hex(8)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(_session_secret(db, cfg), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def valid_session(db: Any, cookie: Optional[str], cfg: Any = None, now: Optional[float] = None) -> bool:
    if not cookie or not password_configured(db, cfg):
        return False
    try:
        exp_s, nonce, sig = cookie.split(".")
        expected = hmac.new(_session_secret(db, cfg), f"{exp_s}.{nonce}".encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected) and int(exp_s) > (now or time.time())
    except Exception:
        return False


def is_admin_authenticated(request: Request) -> bool:
    cfg = request.app.state.settings
    if not getattr(cfg, "admin_auth_enabled", False):
        return True
    return valid_session(request.app.state.db, request.cookies.get(COOKIE_NAME), cfg)


def require_admin(request: Request) -> str:
    if not is_admin_authenticated(request):
        raise HTTPException(status_code=401, detail={"code": "unauthorized", "message": "Yönetici oturumu gerekli"})
    return "admin"


class LoginThrottle:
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
        self._prune(key, now or time.time()).append(now or time.time())

    def reset(self, key: str) -> None:
        self._fails.pop(key, None)
