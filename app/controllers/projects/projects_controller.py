"""CRUD business logic for projects."""

from datetime import datetime
from typing import List

from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import ReturnDocument

from app.controllers.common import ensure_user_owns_project, parse_object_id
from app.models.projects import COLLECTION_NAME, ProjectStatus
from app.schemas.projects import ProjectCreate, ProjectResponse, ProjectUpdate


def _to_project_response(doc: dict) -> ProjectResponse:
    """Convert a raw Mongo project document into the public schema."""
    return ProjectResponse(
        id=str(doc["_id"]),
        name=doc["name"],
        description=doc.get("description"),
        user_id=doc["user_id"],
        status=doc.get("status", ProjectStatus.DRAFT.value),
        config=doc.get("config", {}),
        created_at=doc["created_at"],
        updated_at=doc.get("updated_at"),
    )


async def create_project(
    payload: ProjectCreate,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ProjectResponse:
    """Create a new project owned by the given user."""
    document = {
        "name": payload.name,
        "description": payload.description,
        "user_id": user_id,
        "status": ProjectStatus.DRAFT.value,
        "config": payload.config,
        "created_at": datetime.utcnow(),
        "updated_at": None,
    }
    result = await db[COLLECTION_NAME].insert_one(document)
    document["_id"] = result.inserted_id
    return _to_project_response(document)


async def get_project(
    project_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ProjectResponse:
    """Return a project by id, ensuring it belongs to the requesting user."""
    doc = await ensure_user_owns_project(project_id, user_id, db)
    return _to_project_response(doc)


async def list_projects(
    user_id: str,
    db: AsyncIOMotorDatabase,
    *,
    skip: int = 0,
    limit: int = 50,
) -> List[ProjectResponse]:
    """List the projects owned by the given user, newest first."""
    cursor = (
        db[COLLECTION_NAME]
        .find({"user_id": user_id})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )
    docs = await cursor.to_list(length=limit)
    return [_to_project_response(d) for d in docs]


async def update_project(
    project_id: str,
    payload: ProjectUpdate,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ProjectResponse:
    """Apply a partial update to an existing project."""
    oid = parse_object_id(project_id, "Project")

    update_data = payload.model_dump(exclude_unset=True)
    if "status" in update_data and update_data["status"] is not None:
        update_data["status"] = ProjectStatus(update_data["status"]).value
    update_data["updated_at"] = datetime.utcnow()

    updated = await db[COLLECTION_NAME].find_one_and_update(
        {"_id": oid, "user_id": user_id},
        {"$set": update_data},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
    return _to_project_response(updated)


async def delete_project(
    project_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> None:
    """Delete a project owned by the given user."""
    oid = parse_object_id(project_id, "Project")
    result = await db[COLLECTION_NAME].delete_one(
        {"_id": oid, "user_id": user_id}
    )
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Project not found.",
        )
