"""JWT token schema returned by the login endpoint."""

from typing import Optional

from pydantic import BaseModel


class Token(BaseModel):
    """JWT access token returned after a successful login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: Optional[int] = None
