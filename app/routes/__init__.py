"""Aggregate every module's router into a single ``api_router``.

``main.py`` mounts this one router under the global API prefix, so adding a
new module only requires editing this file (and creating its sub-package).
"""

from fastapi import APIRouter

from app.routes.auth.auth_routes import router as auth_router
from app.routes.common.health import router as health_router
from app.routes.data_management.data_routes import router as data_router
from app.routes.forecasting.forecasting_routes import router as forecasting_router
from app.routes.integrations.integrations_routes import router as integrations_router
from app.routes.mmm_model.mmm_routes import router as mmm_router
from app.routes.projects.projects_routes import router as projects_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(projects_router)
api_router.include_router(data_router)
api_router.include_router(mmm_router)
api_router.include_router(forecasting_router)
api_router.include_router(integrations_router)

__all__ = ["api_router"]
