"""Reusable pagination request/response schemas."""

from typing import Generic, List, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PaginationParams(BaseModel):
    """Standard skip/limit pagination parameters."""

    skip: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=200)


class PaginatedResponse(BaseModel, Generic[T]):
    """Envelope returned by endpoints that paginate a collection."""

    items: List[T]
    total: int
    skip: int
    limit: int
