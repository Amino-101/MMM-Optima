"""Every connected-data-source provider this app knows about.

To add a new provider: write one adapter under providers/ implementing
either OAuthConnector or CredentialConnector, instantiate it here. Nothing
in the controller/routes/storage layer needs to change.
"""

from __future__ import annotations

from typing import Dict

from app.services.integrations.base import BaseConnector
from app.services.integrations.providers.bigquery import BigQueryConnector
from app.services.integrations.providers.google_drive import GoogleDriveConnector
from app.services.integrations.providers.s3 import S3Connector


class UnknownProviderError(ValueError):
    """Raised when no connector is registered under the given provider id.

    A domain error, deliberately not an HTTPException: nothing under
    app/services/ imports FastAPI, so the service layer stays usable outside
    a request (scripts, tests, workers). The controller layer translates this
    into a 404.
    """


PROVIDERS: Dict[str, BaseConnector] = {
    connector.provider: connector
    for connector in [
        GoogleDriveConnector(),
        BigQueryConnector(),
        S3Connector(),
        # Future: SnowflakeConnector(), DatabricksConnector(), ...
    ]
}


def get_connector(provider: str) -> BaseConnector:
    connector = PROVIDERS.get(provider)
    if connector is None:
        raise UnknownProviderError(f"Unknown integration provider: '{provider}'.")
    return connector
