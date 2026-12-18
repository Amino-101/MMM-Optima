"""The connector interface every third-party data-source integration
implements. Two shapes, because not every provider authenticates the same
way:

- OAuthConnector    — redirect-based (Google Drive/BigQuery, Databricks
                       OAuth). User is bounced to the provider's own consent
                       screen and back.
- CredentialConnector — form-based (Snowflake account/user/password,
                        AWS access keys, Databricks personal access token).
                        User fills in fields directly, no redirect.

Both converge on the same generic storage (app/models/integrations),
controller, and routes — adding a provider means writing one new file under
providers/ and registering it in registry.py, not touching the generic
plumbing.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class ConnectionAuthType(str, Enum):
    OAUTH = "oauth"
    CREDENTIALS = "credentials"


@dataclass
class ConnectorResult:
    """What a connector hands back after a successful connect (or
    reconnect) — the secret material to encrypt and store, plus safe,
    non-secret metadata to show in the UI (account email, warehouse name,
    region, ...).

    ``secret`` is None when a reconnect legitimately produced no new secret
    to store (e.g. Google only returns a refresh_token on the *first*
    consent) — the caller keeps whatever was already stored rather than
    overwriting it with nothing. This is generic, provider-agnostic
    behavior, not something each connector re-implements.
    """

    secret: Optional[str]
    display_metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CredentialField:
    """One field a CredentialConnector's connect form should render.

    ``placeholder`` and ``help`` exist because a credential form is the one
    place a user is asked to type something they can only get from another
    system's console. Guidance has to travel with the field definition -- the
    frontend renders these generically and cannot know what a valid AWS region
    or Snowflake account identifier looks like.
    """

    name: str
    label: str
    type: str = "text"       # "text" | "password"
    required: bool = True
    placeholder: str = ""
    help: str = ""


@dataclass
class RemoteResource:
    """One importable thing sitting in a provider — a Drive file, a BigQuery
    table, an S3 object. Deliberately flat: providers with a hierarchy
    (BigQuery's dataset.table, a Drive folder) express it through ``group``
    rather than forcing the UI to walk a tree per provider.

    ``id`` is opaque to everything above the connector — whatever that
    provider needs to fetch the thing again. Never parse it outside its own
    connector.
    """

    id: str
    name: str
    kind: str = "file"              # "file" | "table" | "view"
    group: Optional[str] = None     # folder / dataset / bucket
    modified_at: Optional[str] = None
    size: Optional[str] = None


class BaseConnector(ABC):
    """Shared identity every connector has, regardless of auth shape."""

    provider: str
    display_name: str
    auth_type: ConnectionAuthType

    def is_configured(self) -> bool:
        """Whether this server has what it needs (env vars, etc.) to offer
        this integration at all. Default True; override when a provider
        needs its own credentials (e.g. an OAuth client id/secret)."""
        return True


class OAuthConnector(BaseConnector):
    auth_type = ConnectionAuthType.OAUTH

    @abstractmethod
    def build_authorization_url(self, state: str) -> str:
        """Where to send the browser to start this provider's consent flow."""
        ...

    @abstractmethod
    async def handle_callback(self, code: str) -> ConnectorResult:
        """Exchange the authorization code for whatever should be stored."""
        ...


class BrowsableConnector(ABC):
    """Mixin for providers whose data can be listed and pulled as CSV.

    Orthogonal to how a provider *authenticates* — a connector inherits one
    auth shape (OAuth/Credential) and optionally this. That keeps Interface
    Segregation intact: a write-only or push-based provider never has to stub
    these out, and the generic browse/import routes can serve any provider
    that declares it via a single isinstance check.

    Both methods take the decrypted ``secret`` for the connection, and
    ``options`` — a free-form dict of provider-specific knobs passed straight
    through from the request (BigQuery's project/sql, a future provider's
    region). Connectors ignore what they don't recognise.
    """

    #: Human-readable noun for one resource, e.g. "file", "table". UI copy only.
    resource_noun: str = "file"

    #: Whether this provider accepts a raw query via ``options["sql"]`` as an
    #: alternative to naming a resource. A real capability, not inferable from
    #: resource_noun — a provider could list tables and still not be queryable.
    supports_sql: bool = False

    @abstractmethod
    async def list_resources(
        self,
        secret: str,
        search: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> List[RemoteResource]:
        """Importable resources, most relevant first. ``search`` filters by
        name where the provider supports it."""
        ...

    @abstractmethod
    async def fetch_resource_csv(
        self,
        secret: str,
        resource_id: str,
        options: Optional[Dict[str, Any]] = None,
    ) -> tuple[bytes, str]:
        """Return (csv_bytes, suggested_filename) for one resource.

        Normalising to CSV here is what lets every provider reuse the exact
        same dataset import pipeline — the parser never learns that BigQuery
        or Drive exist.
        """
        ...


class CredentialConnector(BaseConnector):
    auth_type = ConnectionAuthType.CREDENTIALS

    @property
    @abstractmethod
    def credential_fields(self) -> List[CredentialField]:
        """Form field descriptors the frontend renders for this provider."""
        ...

    @abstractmethod
    async def validate_and_connect(self, fields: Dict[str, Any]) -> ConnectorResult:
        """Verify the submitted fields actually work against the provider,
        raising ValueError with a user-facing message if not."""
        ...
