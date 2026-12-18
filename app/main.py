"""FastAPI application entrypoint for MMM-Optima."""

# Must run before any TF / protobuf import so the C++ runtime and Python
# logging levels are set before those libraries initialise.
import logging
import os
import warnings

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")   # silence TF C++ info/warnings
os.environ.setdefault("TF_ENABLE_ONEDNN_OPTS", "0")  # silence oneDNN fusion notice

# protobuf 6.x runtime + TF 5.x gencode: one-major-version gap is supported
# but protobuf emits a UserWarning for every generated .proto file at import time.
warnings.filterwarnings("ignore", category=UserWarning, module="google.protobuf")

# tfp-nightly calls deprecated tf.* aliases during its numpy-backend import.
logging.getLogger("tensorflow").setLevel(logging.ERROR)

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.database import (
    close_mongo_connection,
    connect_to_mongo,
    ensure_indexes,
)
from app.routes import api_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage the MongoDB connection lifecycle for the application."""
    await connect_to_mongo()
    await ensure_indexes()
    yield
    await close_mongo_connection()


app = FastAPI(
    title=settings.APP_NAME,
    version="0.1.0",
    description="Marketing Mix Modeling SaaS platform powered by Meridian.",
    openapi_url=f"{settings.API_V1_PREFIX}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all: log the traceback, return a sanitized 500 (no stack trace to clients)."""
    logging.getLogger(__name__).exception(
        "Unhandled exception on %s %s", request.method, request.url.path
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected error occurred. Please try again or contact support."},
    )


@app.get("/", tags=["root"])
async def root() -> dict:
    """Health check / landing endpoint."""
    return {
        "app": settings.APP_NAME,
        "version": "0.1.0",
        "status": "ok",
    }


app.include_router(api_router, prefix=settings.API_V1_PREFIX)
