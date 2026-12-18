"""Authorization helpers reused across modules.

These small functions centralize the "does this user own / have access to
this resource?" checks so we don't repeat them in every controller.
"""

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.models.data_management import DATASETS_COLLECTION
from app.models.projects import COLLECTION_NAME as PROJECTS_COLLECTION


def parse_object_id(id_str: str, label: str = "Resource") -> ObjectId:
    """Parse a string into an ObjectId, or raise 404 if malformed."""
    try:
        return ObjectId(id_str)
    except (InvalidId, TypeError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{label} not found.",
        )


async def ensure_user_owns_project(
    project_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> dict:
    """Return the project document, or raise 404 if missing or not owned.

    We deliberately return 404 (not 403) for unauthorized access so we
    don't leak which project IDs exist.
    """
    oid = parse_object_id(project_id, "Project")
    project = await db[PROJECTS_COLLECTION].find_one(
        {"_id": oid, "user_id": user_id}
    )
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return project


async def ensure_user_owns_dataset(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> dict:
    """Return the dataset doc; 404 if missing or its project isn't the user's."""
    oid = parse_object_id(dataset_id, "Dataset")
    dataset = await db[DATASETS_COLLECTION].find_one({"_id": oid})
    if dataset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset not found.",
        )

    # walk up to the project to verify the chain of ownership
    project_oid = parse_object_id(dataset["project_id"], "Dataset")
    project = await db[PROJECTS_COLLECTION].find_one(
        {"_id": project_oid, "user_id": user_id}
    )
    if project is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Dataset not found.",
        )
    return dataset
