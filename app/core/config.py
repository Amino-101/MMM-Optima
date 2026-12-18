"""Application settings loaded from environment variables."""

import warnings
from typing import List

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULTS = {"change-me", "", "secret", "changeme", "your-secret-key"}


class Settings(BaseSettings):
    """Centralized configuration for the MMM-Optima backend."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ----- Application -----
    APP_NAME: str = "MMM-Optima"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"

    # ----- Security -----
    SECRET_KEY: str = Field(default="change-me")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    @model_validator(mode="after")
    def _validate_secret_key(self) -> "Settings":
        key = self.SECRET_KEY
        insecure = key in _INSECURE_DEFAULTS or len(key) < 32
        if insecure:
            if self.APP_ENV == "production":
                raise ValueError(
                    "SECRET_KEY must be a secure random string (≥32 chars). "
                    "Generate one with:  openssl rand -hex 32"
                )
            warnings.warn(
                "\n\n  ⚠️  SECRET_KEY is insecure (using default 'change-me' or too short).\n"
                "  Set SECRET_KEY in your .env before any demo or deployment.\n"
                "  Generate one with:  openssl rand -hex 32\n",
                stacklevel=2,
            )
        return self

    # ----- Database -----
    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "mmm_optima"

    # ----- CORS -----
    BACKEND_CORS_ORIGINS: List[str] = ["*"]

    # ----- Third-party integrations (Google Drive OAuth) -----
    # Empty by default so the app runs fine without this feature configured —
    # the connect endpoint returns a clear 501 rather than the app refusing
    # to start. Create these in Google Cloud Console (OAuth 2.0 Web
    # application Client ID) and register GOOGLE_OAUTH_REDIRECT_URI as an
    # authorized redirect URI there.
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_OAUTH_REDIRECT_URI: str = "http://127.0.0.1:8000/api/v1/integrations/google_drive/callback"
    # BigQuery reuses the same OAuth client but needs its own callback path,
    # and Google requires every redirect URI to be registered exactly.
    GOOGLE_BIGQUERY_OAUTH_REDIRECT_URI: str = (
        "http://127.0.0.1:8000/api/v1/integrations/google_bigquery/callback"
    )
    # Where to send the browser back to after the OAuth round-trip completes.
    FRONTEND_URL: str = "http://localhost:5173"


settings = Settings()
