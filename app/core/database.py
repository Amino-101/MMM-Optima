"""Asynchronous MongoDB connection management using Motor."""

from typing import Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from app.core.config import settings


class _MongoState:
    """Holds the singleton Motor client and database handle."""

    client: Optional[AsyncIOMotorClient] = None
    database: Optional[AsyncIOMotorDatabase] = None


_state = _MongoState()


async def connect_to_mongo() -> None:
    """Initialize the Motor client at application startup."""
    _state.client = AsyncIOMotorClient(settings.MONGODB_URL)
    _state.database = _state.client[settings.MONGODB_DB_NAME]


async def close_mongo_connection() -> None:
    """Close the Motor client at application shutdown."""
    if _state.client is not None:
        _state.client.close()
        _state.client = None
        _state.database = None


def get_database() -> AsyncIOMotorDatabase:
    """FastAPI dependency that returns the active database handle."""
    if _state.database is None:
        raise RuntimeError("MongoDB connection has not been initialized.")
    return _state.database


async def ensure_indexes() -> None:
    """Create the indexes the application relies on (idempotent)."""
    db = get_database()
    # users
    await db["users"].create_index("email", unique=True)
    await db["users"].create_index("username", unique=True)
    # projects
    await db["projects"].create_index("user_id")
    # datasets (5-collection layout)
    await db["datasets"].create_index("project_id")
    await db["channels"].create_index(
        [("dataset_id", 1), ("name", 1)], unique=True
    )
    await db["channels"].create_index("dataset_id")
    await db["channel_groups"].create_index(
        [("dataset_id", 1), ("name", 1)], unique=True
    )
    await db["data_points"].create_index(
        [("dataset_id", 1), ("channel_id", 1), ("date", 1), ("metric_type", 1)]
    )
    await db["data_points"].create_index([("dataset_id", 1), ("date", 1)])
    await db["controls"].create_index(
        [("dataset_id", 1), ("name", 1), ("geo", 1), ("date", 1)]
    )
    await db["kpi_points"].create_index(
        [("dataset_id", 1), ("geo", 1), ("date", 1)]
    )
    # mmm
    await db["mmm_models"].create_index("project_id")
    await db["mmm_models"].create_index([("project_id", 1), ("created_at", -1)])
    await db["mmm_models"].create_index("dataset_id")
    await db["mmm_models"].create_index("status")
    # scenarios
    await db["scenarios"].create_index("run_id")
    await db["scenarios"].create_index("dataset_id")
    await db["scenarios"].create_index([("run_id", 1), ("created_at", -1)])
    # third-party integrations
    await db["integration_connections"].create_index([("user_id", 1), ("provider", 1)], unique=True)
