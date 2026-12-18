"""Correctness tests for password hashing and JWT issuance/verification."""
from __future__ import annotations

from datetime import timedelta

import pytest
from jose import jwt as jose_jwt

from app.core import security
from app.core.config import settings

pytestmark = pytest.mark.unit


class TestPasswordHashing:
    def test_hash_is_not_the_plaintext_and_verifies_correctly(self):
        hashed = security.hash_password("correct horse battery staple")
        assert hashed != "correct horse battery staple"
        assert security.verify_password("correct horse battery staple", hashed) is True

    def test_wrong_password_fails_verification(self):
        hashed = security.hash_password("correct horse battery staple")
        assert security.verify_password("wrong password", hashed) is False

    def test_same_password_hashes_differently_each_time(self):
        # bcrypt salts per-hash -- two hashes of the same password must differ,
        # otherwise a leaked hash table would reveal duplicate passwords.
        h1 = security.hash_password("same-password")
        h2 = security.hash_password("same-password")
        assert h1 != h2
        assert security.verify_password("same-password", h1)
        assert security.verify_password("same-password", h2)


class TestJWT:
    def test_roundtrip(self):
        token = security.create_access_token(subject="user123")
        payload = security.decode_access_token(token)
        assert payload["sub"] == "user123"

    def test_expired_token_fails_to_decode(self):
        token = security.create_access_token(subject="user123", expires_delta=timedelta(seconds=-1))
        with pytest.raises(Exception):  # jose.JWTError
            security.decode_access_token(token)

    def test_tampered_signature_is_rejected(self):
        token = security.create_access_token(subject="user123")
        tampered = token[:-4] + ("A" * 4 if not token.endswith("AAAA") else "BBBB")
        with pytest.raises(Exception):
            security.decode_access_token(tampered)

    def test_token_signed_with_a_different_key_is_rejected(self):
        forged = jose_jwt.encode({"sub": "user123"}, "a-completely-different-secret", algorithm=settings.JWT_ALGORITHM)
        with pytest.raises(Exception):
            security.decode_access_token(forged)


class TestTokenPurpose:
    """Every token this app issues is signed with the same key, so the
    ``purpose`` claim is the only thing stopping one kind from being replayed
    as another — notably an OAuth ``state`` value, which travels through a
    third party's servers, the browser's history and both sides' access logs.
    """

    def test_access_tokens_are_marked_as_such_by_default(self):
        payload = security.decode_access_token(security.create_access_token(subject="user123"))
        assert payload["purpose"] == security.PURPOSE_ACCESS

    def test_oauth_state_token_is_not_an_access_token(self):
        state = security.create_access_token(
            subject="user123", purpose=security.PURPOSE_OAUTH_STATE,
        )
        payload = security.decode_access_token(state)
        # It still decodes and still carries the subject -- the callback needs
        # both -- but it must not read as an access token.
        assert payload["sub"] == "user123"
        assert payload["purpose"] != security.PURPOSE_ACCESS
