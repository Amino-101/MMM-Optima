"""HTTP routes for the projects module."""

from typing import List

from fastapi import APIRouter, Depends, Query, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.projects import projects_controller
from app.core.database import get_database
from app.core.security import get_current_user
from app.schemas.projects import ProjectCreate, ProjectResponse, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create(
    payload: ProjectCreate,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ProjectResponse:
    """Create a new project owned by the current user."""
    return await projects_controller.create_project(
        payload, current_user["id"], db
    )


@router.get("", response_model=List[ProjectResponse])
async def list_all(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[ProjectResponse]:
    """List the current user's projects."""
    return await projects_controller.list_projects(
        current_user["id"], db, skip=skip, limit=limit
    )


@router.get("/{project_id}", response_model=ProjectResponse)
async def retrieve(
    project_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ProjectResponse:
    """Retrieve a single project by id."""
    return await projects_controller.get_project(
        project_id, current_user["id"], db
    )


@router.put("/{project_id}", response_model=ProjectResponse)
async def update(
    project_id: str,
    payload: ProjectUpdate,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ProjectResponse:
    """Update an existing project."""
    return await projects_controller.update_project(
        project_id, payload, current_user["id"], db
    )


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    project_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> None:
    """Delete a project."""
    await projects_controller.delete_project(
        project_id, current_user["id"], db
    )
