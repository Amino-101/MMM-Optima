"""MongoDB document model for the channel catalog.

A channel is the **atomic** media unit (e.g. ``TV_Brand``, ``Meta_Awareness``).
``tags`` is a free-form dictionary used to drive flexible grouping —
channels are filtered into groups by tag values rather than by foreign keys,
so the same channel can appear in many groups without copies.
"""

from typing import Any, List, Optional

from pydantic import Field

from app.models.common.base import MongoDocument


CHANNELS_COLLECTION = "channels"


class ChannelModel(MongoDocument):
    """Atomic media channel with tags and (optional) transformation history."""

    dataset_id: str
    name: str
    tags: dict[str, str] = Field(default_factory=dict)
    metric_types: List[str] = Field(default_factory=list)

    is_derived: bool = False
    source_channel_id: Optional[str] = None
    transformations: List[dict[str, Any]] = Field(default_factory=list)
