"""HTTP routes for the auth module."""

from fastapi import APIRouter, Depends, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.auth import auth_controller
from app.core.database import get_database
from app.core.security import get_current_user
from app.schemas.auth import Token, UserCreate, UserLogin, UserResponse, UserUpdate, PasswordChange

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: UserCreate,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> UserResponse:
    """Register a new user account."""
    return await auth_controller.register_user(payload, db)


@router.post("/login", response_model=Token)
async def login(
    payload: UserLogin,
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> Token:
    """Authenticate a user and return a JWT access token."""
    return await auth_controller.login_user(payload, db)


@router.get("/me", response_model=UserResponse)
async def me(
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> UserResponse:
    """Return the profile of the currently authenticated user."""
    return await auth_controller.get_current_user_profile(current_user, db)


@router.put("/me", response_model=UserResponse)
async def update_me(
    payload: UserUpdate,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> UserResponse:
    """Update the authenticated user's display name or email."""
    return await auth_controller.update_profile(current_user, payload, db)


@router.post("/password", status_code=status.HTTP_200_OK)
async def change_password(
    payload: PasswordChange,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> dict:
    """Change the authenticated user's password."""
    return await auth_controller.change_password(current_user, payload, db)
