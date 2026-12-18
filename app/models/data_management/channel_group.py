"""MongoDB document model for channel groups (saved tag-based views)."""

from typing import Any, List, Optional

from pydantic import Field

from app.models.common.base import MongoDocument


CHANNEL_GROUPS_COLLECTION = "channel_groups"


class ChannelGroupModel(MongoDocument):
    """A named, reusable filter over channels.

    The ``filter`` field is a tag-based query (e.g. ``{"tags.funnel": "Upper"}``)
    resolved at read time. ``explicit_channel_ids`` is an optional override
    for ad-hoc / hand-picked groups.
    """

    dataset_id: str
    name: str
    description: Optional[str] = None
    filter: dict[str, Any] = Field(default_factory=dict)
    explicit_channel_ids: Optional[List[str]] = None
