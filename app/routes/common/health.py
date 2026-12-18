"""Liveness / readiness endpoint."""

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    """Return a minimal payload confirming the API is up."""
    return {"status": "ok"}
