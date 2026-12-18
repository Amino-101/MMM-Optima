"""Base class for stateful services.

Concrete services (Meridian, dummy data, optimization) inherit from this
to share configuration, logging, and lifecycle conventions.
"""

from typing import Any, Dict


class BaseService:
    """Common parent for module services."""

    def __init__(self, **config: Any) -> None:
        """Store arbitrary configuration on the instance."""
        self.config: Dict[str, Any] = dict(config)
