"""MongoDB document model for the User collection."""

from typing import Optional

from pydantic import EmailStr

from app.models.common.base import MongoDocument


COLLECTION_NAME = "users"


class UserModel(MongoDocument):
    """Persistent representation of a registered user in MongoDB."""

    email: EmailStr
    username: str
    hashed_password: str
    full_name: Optional[str] = None
    is_active: bool = True
