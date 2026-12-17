from __future__ import annotations

from gateway.security.device_tokens import hash_token, new_token, verify_token


def test_new_token_returns_plain_and_sha256():
    plain, digest = new_token()
    assert len(plain) >= 32
    assert len(digest) == 64
    assert digest == hash_token(plain)
    assert verify_token(plain, digest) is True


def test_verify_token_rejects_wrong_or_empty():
    plain, digest = new_token()
    assert verify_token(plain + "x", digest) is False
    assert verify_token("", digest) is False
    assert verify_token(plain, "") is False


def test_tokens_are_unique():
    t1, h1 = new_token()
    t2, h2 = new_token()
    assert t1 != t2 and h1 != h2
