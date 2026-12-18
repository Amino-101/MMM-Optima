"""Symmetric encryption for stored OAuth refresh tokens.

Derives a Fernet key from the app's existing SECRET_KEY rather than
requiring a second secret to generate and keep in sync — SECRET_KEY is
already required to be a strong random value (see app/core/config.py's
validator), so this piggybacks on that guarantee instead of adding one.
"""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet

from app.core.config import settings


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_token(raw_token: str) -> str:
    """Encrypt a plaintext OAuth token for storage."""
    return _fernet().encrypt(raw_token.encode("utf-8")).decode("utf-8")


def decrypt_token(encrypted_token: str) -> str:
    """Decrypt a token previously produced by encrypt_token()."""
    return _fernet().decrypt(encrypted_token.encode("utf-8")).decode("utf-8")
