"""Channel & channel-group response schemas."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field


class ChannelResponse(BaseModel):
    """A single channel with its tags and metric types."""

    id: str
    dataset_id: str
    name: str
    tags: dict[str, str] = Field(default_factory=dict)
    metric_types: List[str] = Field(default_factory=list)
    is_derived: bool = False
    is_active: bool = True
    source_channel_id: Optional[str] = None
    transformations: List[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime


class ChannelGroupResponse(BaseModel):
    """A saved tag-based filter over the channel catalog."""

    id: str
    dataset_id: str
    name: str
    description: Optional[str] = None
    filter: dict[str, Any] = Field(default_factory=dict)
    explicit_channel_ids: Optional[List[str]] = None
    created_at: datetime


class ChannelGroupCreate(BaseModel):
    """Request body for creating a channel group."""

    name: str
    description: Optional[str] = None
    explicit_channel_ids: List[str] = Field(default_factory=list)
