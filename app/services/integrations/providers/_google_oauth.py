"""Shared Google OAuth plumbing.

Every Google provider (Drive, BigQuery, and any future Sheets/Ads connector)
runs the identical three-legged flow against the same endpoints and the same
`GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` — only the scopes, the redirect URI
and what they do afterwards differ. That common part lives here so a new
Google provider is a scope list plus its own data methods.

Deliberately not in base.py: this is Google-specific, not something every
OAuth provider shares.
"""

from __future__ import annotations

from typing import Any, Dict
from urllib.parse import urlencode

import httpx

from app.core.config import settings
from app.services.integrations.base import OAuthConnector

AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
USERINFO_ENDPOINT = "https://www.googleapis.com/oauth2/v2/userinfo"


class GoogleOAuthConnector(OAuthConnector):
    """Base for Google providers. Subclasses set ``scopes`` and
    ``redirect_uri``, and may extend ``handle_callback`` to record extra
    provider-specific metadata."""

    #: Space-separated OAuth scopes this provider needs.
    scopes: str = "openid email"

    @property
    def redirect_uri(self) -> str:
        """Where Google sends the browser back. Each provider needs its own
        callback path, and every one must be registered in the Cloud Console."""
        raise NotImplementedError

    def is_configured(self) -> bool:
        return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)

    def build_authorization_url(self, state: str) -> str:
        """access_type=offline + prompt=consent guarantee a refresh_token
        comes back — Google only returns one on the *first* consent
        otherwise."""
        params = {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "scope": self.scopes,
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
        return f"{AUTHORIZATION_ENDPOINT}?{urlencode(params)}"

    async def _exchange_code_for_tokens(self, code: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(TOKEN_ENDPOINT, data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": self.redirect_uri,
                "grant_type": "authorization_code",
            })
            resp.raise_for_status()
            return resp.json()

    async def _fetch_userinfo(self, access_token: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                USERINFO_ENDPOINT, headers={"Authorization": f"Bearer {access_token}"},
            )
            resp.raise_for_status()
            return resp.json()

    async def refresh_access_token(self, refresh_token: str) -> str:
        """Mint a fresh (short-lived) access token from the stored
        (long-lived) refresh token. Every data API call needs this first."""
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(TOKEN_ENDPOINT, data={
                "refresh_token": refresh_token,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "grant_type": "refresh_token",
            })
            resp.raise_for_status()
            return resp.json()["access_token"]
