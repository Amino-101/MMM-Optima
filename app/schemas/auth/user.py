"""User-related schemas (registration, login, response)."""

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class UserCreate(BaseModel):
    """Payload for registering a new user."""

    email: EmailStr
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    full_name: Optional[str] = None


class UserUpdate(BaseModel):
    """Payload for updating name or email."""

    full_name: Optional[str] = None
    email: Optional[EmailStr] = None


class PasswordChange(BaseModel):
    """Payload for changing the authenticated user's password."""

    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class UserLogin(BaseModel):
    """Payload for username/password login."""

    email: EmailStr
    password: str


class UserResponse(BaseModel):
    """User information returned by the API (never includes the password)."""

    id: str
    email: EmailStr
    username: str
    full_name: Optional[str] = None
    is_active: bool = True
    created_at: datetime
