"""Business logic for third-party data-source connections.

Fully generic over provider — every function here takes a ``provider`` id
and dispatches to that provider's connector (see
app/services/integrations/registry.py). Adding a new provider never
requires touching this file.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from fastapi import HTTPException, status
from jose import JWTError
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.config import settings
from app.core.security import PURPOSE_OAUTH_STATE, create_access_token, decode_access_token
from app.models.integrations import INTEGRATIONS_COLLECTION
from app.schemas.integrations import ConnectResponse, CredentialFieldSchema, IntegrationStatus
from app.services.integrations import PROVIDERS, UnknownProviderError, get_connector
from app.services.integrations.base import (
    BrowsableConnector,
    ConnectorResult,
    CredentialConnector,
    OAuthConnector,
)
from app.services.integrations.token_encryption import encrypt_token

log = logging.getLogger(__name__)

_STATE_TTL = timedelta(minutes=10)


def _require_connector(provider: str):
    """Resolve a provider, translating the service layer's domain error into
    the HTTP 404 this layer is responsible for producing."""
    try:
        return get_connector(provider)
    except UnknownProviderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


async def _store_connection(user_id: str, provider: str, result: ConnectorResult, db: AsyncIOMotorDatabase) -> None:
    update: Dict[str, Any] = {
        "user_id": user_id,
        "provider": provider,
        "display_metadata": result.display_metadata,
        "updated_at": datetime.now(timezone.utc),
    }
    # A reconnect that legitimately produced no new secret (e.g. Google
    # only returns a refresh_token on the *first* consent) must not wipe
    # out an already-stored valid one -- generic across every provider.
    if result.secret:
        update["encrypted_secret"] = encrypt_token(result.secret)

    await db[INTEGRATIONS_COLLECTION].update_one(
        {"user_id": user_id, "provider": provider},
        {"$set": update, "$setOnInsert": {"created_at": datetime.now(timezone.utc)}},
        upsert=True,
    )


async def start_connect(provider: str, user_id: str, db: AsyncIOMotorDatabase) -> ConnectResponse:
    """Build the URL to send the browser to for a redirect-based provider."""
    connector = _require_connector(provider)
    if not isinstance(connector, OAuthConnector):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{provider}' connects with credentials, not a redirect — "
                   f"POST to /integrations/{provider}/credentials instead.",
        )
    if not connector.is_configured():
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail=f"{connector.display_name} integration is not configured on this server.",
        )
    # The state param round-trips through the provider unchanged -- reusing
    # the existing signed-JWT helper means no separate state-storage table.
    # It is minted with a non-access purpose so that this value, which passes
    # through Google's servers, the browser's history and both sides' access
    # logs, can never be replayed as an API bearer token.
    state = create_access_token(
        subject=user_id, expires_delta=_STATE_TTL, purpose=PURPOSE_OAUTH_STATE,
    )
    return ConnectResponse(authorization_url=connector.build_authorization_url(state))


async def handle_oauth_callback(provider: str, code: str, state: str, db: AsyncIOMotorDatabase) -> str:
    """Exchange the code, store the connection, and return where to
    redirect the browser. Never raises -- a browser navigation from the
    provider has no client waiting on a JSON error response, so failures
    redirect to an error state instead.
    """
    try:
        connector = get_connector(provider)
        if not isinstance(connector, OAuthConnector):
            raise ValueError(f"'{provider}' is not a redirect-based provider")
    except (HTTPException, ValueError):
        return f"{settings.FRONTEND_URL}/settings?connections={provider}_error"

    try:
        payload = decode_access_token(state)
        # Enforce the purpose in both directions: only a token we minted as
        # OAuth state is accepted here, so a leaked API access token can't be
        # replayed to bind someone else's account to an attacker's provider.
        if payload.get("purpose") != PURPOSE_OAUTH_STATE:
            raise ValueError("state token has the wrong purpose")
        user_id = payload["sub"]
    except (JWTError, KeyError, ValueError):
        log.warning("OAuth callback for '%s' with an invalid/expired state param.", provider)
        return f"{settings.FRONTEND_URL}/settings?connections={provider}_error"

    try:
        result = await connector.handle_callback(code)
        await _store_connection(user_id, provider, result, db)
        return f"{settings.FRONTEND_URL}/settings?connections={provider}_connected"
    except Exception:
        log.exception("OAuth callback failed for provider=%s user_id=%s", provider, user_id)
        return f"{settings.FRONTEND_URL}/settings?connections={provider}_error"


async def connect_with_credentials(
    provider: str, user_id: str, fields: Dict[str, Any], db: AsyncIOMotorDatabase,
) -> IntegrationStatus:
    """Validate and store a credential-based connection (Snowflake, AWS, ...)."""
    connector = _require_connector(provider)
    if not isinstance(connector, CredentialConnector):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{provider}' connects via redirect, not credentials — "
                   f"GET /integrations/{provider}/connect instead.",
        )
    try:
        result = await connector.validate_and_connect(fields)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    await _store_connection(user_id, provider, result, db)
    statuses = await list_integrations(user_id, db)
    return next(s for s in statuses if s.provider == provider)


async def list_integrations(user_id: str, db: AsyncIOMotorDatabase) -> List[IntegrationStatus]:
    """Every registered provider's catalog info + this user's connection
    state — one call renders the whole Connections tab, for any number of
    providers, with no provider-specific frontend code."""
    docs = {
        doc["provider"]: doc
        async for doc in db[INTEGRATIONS_COLLECTION].find({"user_id": user_id})
    }
    out: List[IntegrationStatus] = []
    for provider, connector in PROVIDERS.items():
        doc = docs.get(provider)
        out.append(IntegrationStatus(
            provider=provider,
            display_name=connector.display_name,
            auth_type=connector.auth_type.value,
            configured=connector.is_configured(),
            # A row with no stored secret is not usable — it can happen when a
            # provider returns no refresh token on first consent. Reporting it
            # as connected would strand the user with a tab that looks fine but
            # 500s on every read, with no way to re-trigger consent.
            connected=doc is not None and bool(doc.get("encrypted_secret")),
            display_metadata=(doc or {}).get("display_metadata", {}),
            connected_at=(doc or {}).get("created_at"),
            credential_fields=(
                [CredentialFieldSchema(**vars(f)) for f in connector.credential_fields]
                if isinstance(connector, CredentialConnector) else None
            ),
            browsable=isinstance(connector, BrowsableConnector),
            resource_noun=getattr(connector, "resource_noun", "file"),
            supports_sql=bool(getattr(connector, "supports_sql", False)),
        ))
    return out


async def disconnect(provider: str, user_id: str, db: AsyncIOMotorDatabase) -> None:
    _require_connector(provider)  # 404s if the provider id is unknown
    await db[INTEGRATIONS_COLLECTION].delete_one({"user_id": user_id, "provider": provider})
