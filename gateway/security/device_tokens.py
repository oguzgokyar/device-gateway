"""Cihaz başına kimlik doğrulama token'ları (sha256 + compare_digest)."""

from __future__ import annotations

import hashlib
import hmac
import secrets


def hash_token(plain: str) -> str:
    return hashlib.sha256(plain.encode("utf-8")).hexdigest()


def new_token(nbytes: int = 32) -> tuple[str, str]:
    """(düz_token, sha256_hex) ikilisi üretir. Düz token DB'ye asla yazılmaz."""
    plain = secrets.token_urlsafe(nbytes)
    return plain, hash_token(plain)


def verify_token(plain: str, expected_hash: str) -> bool:
    if not plain or not expected_hash:
        return False
    return hmac.compare_digest(hash_token(plain), expected_hash)
