from __future__ import annotations

import time

import pytest

from gateway.security.admin_auth import (
    LoginThrottle,
    check_password,
    hash_password,
    issue_session,
    password_configured,
    set_password,
    valid_session,
    verify_password,
)
from gateway.storage.db import Database


def test_scrypt_hash_and_verify():
    h = hash_password("guclu-parola-2026")
    assert h.startswith("scrypt$")
    assert verify_password("guclu-parola-2026", h) is True
    assert verify_password("yanlis", h) is False


def test_set_password_and_session_lifecycle():
    db = Database(":memory:")
    try:
        assert password_configured(db) is False
        with pytest.raises(ValueError):
            set_password(db, "kisa")

        set_password(db, "super-gizli-parola")
        assert password_configured(db) is True
        assert check_password(db, "super-gizli-parola") is True
        assert check_password(db, "yanlis-parola") is False

        token = issue_session(db)
        assert valid_session(db, token) is True
        assert valid_session(db, token + "x") is False

        # Parola değişince eski oturumlar düşmeli
        set_password(db, "yeni-gizli-parola")
        assert valid_session(db, token) is False
    finally:
        db.close()


def test_login_throttle():
    th = LoginThrottle(max_fails=3, window_s=60.0)
    t0 = time.time()
    for _ in range(2):
        th.fail("1.2.3.4", now=t0)
    assert th.blocked("1.2.3.4", now=t0) is False
    th.fail("1.2.3.4", now=t0)
    assert th.blocked("1.2.3.4", now=t0) is True
    assert th.blocked("1.2.3.4", now=t0 + 61.0) is False
