"""Business logic for authentication: register, login, current-user resolution."""

from datetime import datetime

from bson import ObjectId
from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo.errors import DuplicateKeyError

from app.core.config import settings
from app.core.security import (
    create_access_token,
    hash_password,
    verify_password,
)
from app.models.auth import COLLECTION_NAME
from app.schemas.auth import Token, UserCreate, UserLogin, UserResponse, UserUpdate, PasswordChange


def _to_user_response(user_doc: dict) -> UserResponse:
    """Convert a raw Mongo user document into the public UserResponse schema."""
    return UserResponse(
        id=str(user_doc["_id"]),
        email=user_doc["email"],
        username=user_doc["username"],
        full_name=user_doc.get("full_name"),
        is_active=user_doc.get("is_active", True),
        created_at=user_doc["created_at"],
    )


async def register_user(
    payload: UserCreate,
    db: AsyncIOMotorDatabase,
) -> UserResponse:
    """Create a new user account with a hashed password and return it."""
    document = {
        "email": payload.email,
        "username": payload.username,
        "hashed_password": hash_password(payload.password),
        "full_name": payload.full_name,
        "is_active": True,
        "created_at": datetime.utcnow(),
        "updated_at": None,
    }
    try:
        result = await db[COLLECTION_NAME].insert_one(document)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email or username already exists.",
        )
    document["_id"] = result.inserted_id
    return _to_user_response(document)


async def login_user(
    payload: UserLogin,
    db: AsyncIOMotorDatabase,
) -> Token:
    """Validate credentials and return a signed JWT access token."""
    user = await db[COLLECTION_NAME].find_one({"email": payload.email})
    if user is None or not verify_password(
        payload.password, user["hashed_password"]
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user.",
        )

    token = create_access_token(subject=str(user["_id"]))
    return Token(
        access_token=token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


async def get_current_user_profile(
    user: dict,
    db: AsyncIOMotorDatabase,
) -> UserResponse:
    """Return the authenticated user's profile information."""
    return UserResponse(
        id=user["id"],
        email=user["email"],
        username=user["username"],
        full_name=user.get("full_name"),
        is_active=user.get("is_active", True),
        created_at=user["created_at"],
    )


async def update_profile(
    user: dict,
    payload: UserUpdate,
    db: AsyncIOMotorDatabase,
) -> UserResponse:
    """Update the authenticated user's display name and/or email."""
    updates: dict = {}
    if payload.full_name is not None:
        updates["full_name"] = payload.full_name
    if payload.email is not None:
        conflict = await db[COLLECTION_NAME].find_one(
            {"email": payload.email, "_id": {"$ne": ObjectId(user["id"])}}
        )
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email is already in use by another account.",
            )
        updates["email"] = payload.email
    if not updates:
        return UserResponse(
            id=user["id"],
            email=user["email"],
            username=user["username"],
            full_name=user.get("full_name"),
            is_active=user.get("is_active", True),
            created_at=user["created_at"],
        )
    updates["updated_at"] = datetime.utcnow()
    await db[COLLECTION_NAME].update_one({"_id": ObjectId(user["id"])}, {"$set": updates})
    updated = await db[COLLECTION_NAME].find_one({"_id": ObjectId(user["id"])})
    return _to_user_response(updated)


async def change_password(
    user: dict,
    payload: PasswordChange,
    db: AsyncIOMotorDatabase,
) -> dict:
    """Verify the current password and set a new one."""
    doc = await db[COLLECTION_NAME].find_one({"_id": ObjectId(user["id"])})
    if doc is None or not verify_password(payload.current_password, doc["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )
    await db[COLLECTION_NAME].update_one(
        {"_id": ObjectId(user["id"])},
        {"$set": {
            "hashed_password": hash_password(payload.new_password),
            "updated_at": datetime.utcnow(),
        }},
    )
    return {"message": "Password changed successfully."}
