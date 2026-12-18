"""Password hashing, JWT issuance/verification, and current-user dependency."""

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import bcrypt
from bson import ObjectId
from bson.errors import InvalidId
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.config import settings
from app.core.database import get_database
from app.models.auth import COLLECTION_NAME as USERS_COLLECTION

bearer_scheme = HTTPBearer(auto_error=True)


def hash_password(password: str) -> str:
    """Return a bcrypt hash for the given plaintext password."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a bcrypt hash."""
    return bcrypt.checkpw(
        plain_password.encode("utf-8"),
        hashed_password.encode("utf-8"),
    )


# Token "purpose" claim. Every JWT this app issues is signed with the same
# SECRET_KEY, so without an explicit purpose any token is interchangeable with
# any other — notably, an OAuth `state` value (which travels through a
# third-party redirect, browser history and access logs) would be replayable as
# an API bearer token. Tokens are only accepted where their purpose matches.
PURPOSE_ACCESS = "access"
PURPOSE_OAUTH_STATE = "oauth_state"


def create_access_token(
    subject: str | int,
    expires_delta: Optional[timedelta] = None,
    purpose: str = PURPOSE_ACCESS,
) -> str:
    """Encode a JWT for the given subject (typically user id).

    ``purpose`` scopes what the token may be used for; it defaults to a normal
    API access token. Use :data:`PURPOSE_OAUTH_STATE` for values that leave our
    control (OAuth redirects) so they can never authenticate an API call.
    """
    expire = datetime.now(timezone.utc) + (
        expires_delta
        or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "exp": expire,
        "purpose": purpose,
    }
    return jwt.encode(
        payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token, returning its claims."""
    return jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> dict:
    """FastAPI dependency that resolves the authenticated user from the token."""
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = payload.get("sub")
        if not user_id:
            raise credentials_exc
        # Only genuine access tokens authenticate an API call. Tokens minted
        # for another purpose (e.g. an OAuth state nonce) are rejected here
        # even though they carry a valid signature and subject. Tokens issued
        # before the claim existed are treated as access tokens.
        if payload.get("purpose", PURPOSE_ACCESS) != PURPOSE_ACCESS:
            raise credentials_exc
    except JWTError:
        raise credentials_exc

    try:
        oid = ObjectId(user_id)
    except (InvalidId, TypeError):
        raise credentials_exc

    user = await db[USERS_COLLECTION].find_one({"_id": oid})
    if user is None:
        raise credentials_exc
    if not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user.",
        )

    return {
        "id": str(user["_id"]),
        "email": user["email"],
        "username": user["username"],
        "full_name": user.get("full_name"),
        "is_active": user.get("is_active", True),
        "created_at": user["created_at"],
    }
