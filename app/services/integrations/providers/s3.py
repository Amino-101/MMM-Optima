"""Amazon S3 connector — the first CredentialConnector, and the proof that
the auth shape and the browse shape really are orthogonal.

Where Drive and BigQuery bounce the user through Google's consent screen,
this one takes an access key pair in a form. It still implements the same
BrowsableConnector, so it reaches the generic listing and import routes with
no controller, route or frontend change: the credential form renders itself
from ``credential_fields``, which the catalog already ships.

On not using boto3
------------------
boto3/botocore is a large dependency whose client is synchronous, and this
codebase talks to every other provider with raw ``httpx`` already. Two
operations are needed (ListObjectsV2 and GetObject), so the SigV4 signing is
implemented here instead — ~60 lines, no new dependency, no thread-pool
wrapper around blocking I/O. The signer is covered by AWS's own published
test vectors in tests/unit/integrations/test_s3_connector.py.

On what is stored
-----------------
``ConnectorResult.secret`` is a single opaque string by design, so the whole
credential set is stored as one encrypted JSON blob. That keeps
``fetch_resource_csv`` self-contained (it receives everything it needs to
sign a request) and means the secret access key is never split across an
encrypted and an unencrypted field. Only non-secret identifiers -- bucket,
region, prefix, access key id -- are mirrored into display_metadata for the
UI.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import json
import logging
import posixpath
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx

from app.services.integrations.base import (
    BrowsableConnector,
    ConnectorResult,
    CredentialConnector,
    CredentialField,
    RemoteResource,
)

log = logging.getLogger(__name__)

_S3_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}

#: Extensions the dataset import pipeline can actually parse. Anything else in
#: the bucket is noise for this purpose and is filtered out of the listing --
#: the same reasoning as Drive listing only CSV and native Sheets.
IMPORTABLE_SUFFIXES = (".csv", ".tsv", ".txt")

#: Objects are buffered in memory before parsing, so cap what will be pulled.
#: A marketing dataset is kilobytes; anything near this is a mistake.
MAX_OBJECT_BYTES = 100 * 1024 * 1024

#: Listing is bounded the same way BigQuery's dataset walk is.
MAX_KEYS_PER_PAGE = 1000
MAX_OBJECTS = 5000

_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


class S3Connector(CredentialConnector, BrowsableConnector):
    provider = "aws_s3"
    display_name = "Amazon S3"
    resource_noun = "file"
    supports_sql = False

    # ------------------------------------------------------------------
    # CredentialConnector
    # ------------------------------------------------------------------

    @property
    def credential_fields(self) -> List[CredentialField]:
        return [
            CredentialField(
                name="access_key_id", label="Access key ID", type="text",
                placeholder="AKIA...",
                help="From an IAM user with s3:ListBucket and s3:GetObject on this bucket.",
            ),
            CredentialField(
                name="secret_access_key", label="Secret access key", type="password",
                placeholder="wJalrXUtnFEMI/K7MDENG/...",
                help="Stored encrypted. AWS shows this once — create a new key pair if you lost it.",
            ),
            CredentialField(
                name="bucket", label="Bucket name", type="text",
                placeholder="my-marketing-data",
                help="Just the name. Pasting a full s3://bucket/folder URI also works.",
            ),
            CredentialField(
                name="region", label="Region", type="text",
                placeholder="eu-west-1",
                help="The bucket's own region. Get it wrong and we'll tell you the right one.",
            ),
            CredentialField(
                name="prefix", label="Folder prefix", type="text", required=False,
                placeholder="mmm/exports/",
                help="Optional. Limits browsing to one folder instead of the whole bucket.",
            ),
        ]

    async def validate_and_connect(self, fields: Dict[str, Any]) -> ConnectorResult:
        """Prove the keys actually work before storing them.

        Storing unverified credentials just moves the failure to the first
        import, by which point the user has left Settings and lost the
        context to fix it.
        """
        creds = _clean_credentials(fields)

        try:
            await self._list_objects(creds, max_keys=1)
        except httpx.HTTPStatusError as exc:
            raise ValueError(_explain_s3_error(exc, creds)) from exc
        except httpx.RequestError as exc:
            raise ValueError(
                "Couldn't reach Amazon S3. Check the region and your network, then try again."
            ) from exc

        return ConnectorResult(
            secret=json.dumps(creds),
            display_metadata={
                # summarize() in the Settings UI reads account_identifier.
                "account_identifier": f"s3://{creds['bucket']}",
                "bucket": creds["bucket"],
                "region": creds["region"],
                "prefix": creds["prefix"],
                # Safe to show: an access key id is an identifier, not a secret.
                "access_key_id": creds["access_key_id"],
            },
        )

    # ------------------------------------------------------------------
    # BrowsableConnector
    # ------------------------------------------------------------------

    async def list_resources(
        self,
        secret: str,
        search: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> List[RemoteResource]:
        """Importable objects under the connection's prefix, newest first.

        ``options["prefix"]`` narrows further than the stored prefix, letting
        the UI drill into a folder without reconnecting.
        """
        creds = _load_credentials(secret)
        prefix = (options or {}).get("prefix") or creds["prefix"]
        needle = (search or "").strip().lower()

        objects = await self._list_objects(creds, prefix=prefix)

        out: List[RemoteResource] = []
        for key, size, modified in objects:
            if not key.lower().endswith(IMPORTABLE_SUFFIXES):
                continue
            if key.endswith("/"):  # folder placeholder object
                continue
            name = posixpath.basename(key)
            if needle and needle not in key.lower():
                continue
            folder = posixpath.dirname(key)
            out.append(RemoteResource(
                id=key,
                name=name,
                kind="file",
                # Mirrors BigQuery's dataset grouping: a flat resource with a
                # `group` rather than a tree the UI has to walk.
                group=folder or None,
                modified_at=modified,
                size=_human_size(size),
            ))

        out.sort(key=lambda r: (r.modified_at or ""), reverse=True)
        return out

    async def fetch_resource_csv(
        self,
        secret: str,
        resource_id: str,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bytes, str]:
        creds = _load_credentials(secret)
        key = (resource_id or "").lstrip("/")
        if not key:
            raise ValueError("No S3 object selected.")

        host, base_path = _endpoint(creds["bucket"], creds["region"])
        path = base_path + "/".join(quote(seg, safe="~") for seg in key.split("/"))

        async with httpx.AsyncClient(timeout=120.0) as client:
            headers = _sign("GET", host, path, {}, creds, _EMPTY_SHA256)
            async with client.stream("GET", f"https://{host}{path}", headers=headers) as resp:
                if resp.status_code != 200:
                    # Read the body before raising: a streamed response has no
                    # .text until it is consumed, and browse_controller needs
                    # it to translate S3's error into an actionable 4xx.
                    await resp.aread()
                    resp.raise_for_status()

                declared = resp.headers.get("content-length")
                if declared and int(declared) > MAX_OBJECT_BYTES:
                    raise ValueError(
                        f"That object is {_human_size(int(declared))}, over the "
                        f"{_human_size(MAX_OBJECT_BYTES)} import limit. Pre-aggregate it first."
                    )

                chunks: List[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    # Re-check while streaming: content-length can be absent
                    # (chunked responses), so the declared check above is not
                    # sufficient on its own.
                    if total > MAX_OBJECT_BYTES:
                        raise ValueError(
                            f"That object exceeds the {_human_size(MAX_OBJECT_BYTES)} "
                            "import limit. Pre-aggregate it first."
                        )
                    chunks.append(chunk)

        return b"".join(chunks), posixpath.basename(key)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _list_objects(
        self,
        creds: Dict[str, str],
        prefix: str = "",
        max_keys: int = MAX_KEYS_PER_PAGE,
    ) -> List[Tuple[str, int, Optional[str]]]:
        """Page through ListObjectsV2, returning (key, size, last_modified)."""
        host, base_path = _endpoint(creds["bucket"], creds["region"])
        out: List[Tuple[str, int, Optional[str]]] = []
        token: Optional[str] = None

        async with httpx.AsyncClient(timeout=30.0) as client:
            while True:
                query: Dict[str, str] = {"list-type": "2", "max-keys": str(max_keys)}
                if prefix:
                    query["prefix"] = prefix
                if token:
                    query["continuation-token"] = token

                headers = _sign("GET", host, base_path, query, creds, _EMPTY_SHA256)
                resp = await client.get(f"https://{host}{base_path}", params=query, headers=headers)
                resp.raise_for_status()

                root = ET.fromstring(resp.text)
                for node in root.findall("s3:Contents", _S3_NS):
                    key = node.findtext("s3:Key", default="", namespaces=_S3_NS)
                    size = int(node.findtext("s3:Size", default="0", namespaces=_S3_NS) or 0)
                    modified = node.findtext("s3:LastModified", namespaces=_S3_NS)
                    out.append((key, size, modified))

                truncated = (root.findtext("s3:IsTruncated", default="false", namespaces=_S3_NS) or "").lower()
                token = root.findtext("s3:NextContinuationToken", namespaces=_S3_NS)
                if truncated != "true" or not token or len(out) >= MAX_OBJECTS:
                    break

        return out[:MAX_OBJECTS]


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------

def _clean_credentials(fields: Dict[str, Any]) -> Dict[str, str]:
    """Normalise and validate the submitted form, with messages that name the
    field at fault rather than failing generically at request-signing time."""
    def get(name: str) -> str:
        return str(fields.get(name) or "").strip()

    creds = {
        "access_key_id": get("access_key_id"),
        "secret_access_key": get("secret_access_key"),
        "bucket": get("bucket"),
        "region": get("region") or "us-east-1",
        # A prefix is a path, so normalise the leading slash users habitually
        # add; a trailing slash is meaningful to S3 and is left alone.
        "prefix": get("prefix").lstrip("/"),
    }

    missing = [n for n in ("access_key_id", "secret_access_key", "bucket") if not creds[n]]
    if missing:
        labels = {"access_key_id": "Access key ID", "secret_access_key": "Secret access key", "bucket": "Bucket name"}
        raise ValueError(f"Missing required field(s): {', '.join(labels[m] for m in missing)}.")

    # s3://my-bucket/some/path pasted into the bucket field is a common slip;
    # accept it rather than signing a request against a nonsense hostname.
    if creds["bucket"].startswith("s3://"):
        rest = creds["bucket"][len("s3://"):]
        creds["bucket"], _, trailing = rest.partition("/")
        if trailing and not creds["prefix"]:
            creds["prefix"] = trailing

    return creds


def _load_credentials(secret: str) -> Dict[str, str]:
    try:
        creds = json.loads(secret)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "Your Amazon S3 credentials could not be read. Reconnect it in Settings."
        ) from exc
    if not isinstance(creds, dict) or "secret_access_key" not in creds:
        raise ValueError("Your Amazon S3 connection is incomplete. Reconnect it in Settings.")
    creds.setdefault("prefix", "")
    creds.setdefault("region", "us-east-1")
    return creds


# ---------------------------------------------------------------------------
# Endpoint + SigV4
# ---------------------------------------------------------------------------

def _endpoint(bucket: str, region: str) -> Tuple[str, str]:
    """Return (host, base_path).

    Virtual-hosted style is the modern form, but a bucket whose name contains
    a dot breaks TLS certificate matching against ``*.s3.region.amazonaws.com``
    -- those fall back to path style, which still works for existing buckets.
    """
    if "." in bucket:
        return f"s3.{region}.amazonaws.com", f"/{quote(bucket, safe='~')}/"
    return f"{bucket}.s3.{region}.amazonaws.com", "/"


def _sign(
    method: str,
    host: str,
    path: str,
    query: Dict[str, str],
    creds: Dict[str, str],
    payload_hash: str,
    now: Optional[_dt.datetime] = None,
) -> Dict[str, str]:
    """AWS Signature Version 4 for S3.

    S3 is the one service that does *not* double-encode the canonical URI, so
    the path is percent-encoded exactly once, with '/' preserved.

    ``now`` is injectable so the signature can be checked against AWS's own
    published test vectors, which are pinned to a fixed timestamp.
    """
    now = now or _dt.datetime.now(_dt.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")
    region = creds["region"]

    canonical_query = "&".join(
        f"{quote(k, safe='-_.~')}={quote(v, safe='-_.~')}"
        for k, v in sorted(query.items())
    )
    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"

    canonical_request = "\n".join([
        method, path, canonical_query, canonical_headers, signed_headers, payload_hash,
    ])
    scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join([
        "AWS4-HMAC-SHA256",
        amz_date,
        scope,
        hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
    ])

    signing_key = _signing_key(creds["secret_access_key"], date_stamp, region, "s3")
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    return {
        "Authorization": (
            f"AWS4-HMAC-SHA256 Credential={creds['access_key_id']}/{scope}, "
            f"SignedHeaders={signed_headers}, Signature={signature}"
        ),
        "x-amz-content-sha256": payload_hash,
        "x-amz-date": amz_date,
    }


def _signing_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    def _h(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    k_date = _h(f"AWS4{secret_key}".encode("utf-8"), date_stamp)
    k_region = _h(k_date, region)
    k_service = _h(k_region, service)
    return _h(k_service, "aws4_request")


# ---------------------------------------------------------------------------
# Errors + formatting
# ---------------------------------------------------------------------------

def _explain_s3_error(exc: httpx.HTTPStatusError, creds: Dict[str, str]) -> str:
    """Turn S3's XML errors into something a user can act on.

    The region mismatch is worth special handling: S3 answers with a redirect
    and names the correct region in a header, so the message can tell the user
    exactly what to put in the field instead of "access denied".
    """
    code = exc.response.status_code
    body = exc.response.text or ""
    actual_region = exc.response.headers.get("x-amz-bucket-region")

    if actual_region and actual_region != creds["region"]:
        return (
            f"Bucket '{creds['bucket']}' lives in {actual_region}, not "
            f"{creds['region']}. Change the region to {actual_region} and try again."
        )
    if code == 404 or "NoSuchBucket" in body:
        return f"No bucket named '{creds['bucket']}' is visible to those credentials."
    if code == 403:
        if "SignatureDoesNotMatch" in body:
            return "That secret access key doesn't match the access key ID. Check both and try again."
        if "InvalidAccessKeyId" in body:
            return "That access key ID doesn't exist. Check it and try again."
        return (
            f"Those credentials can't list '{creds['bucket']}'. They need "
            "s3:ListBucket on the bucket and s3:GetObject on its objects."
        )
    if code == 400 and "AuthorizationHeaderMalformed" in body:
        return f"'{creds['region']}' doesn't look like a valid AWS region."
    return _s3_message(body, f"Amazon S3 returned an error (HTTP {code}).")


def _s3_message(body: str, fallback: str) -> str:
    """Pull the human-readable <Message> out of an S3 error document."""
    try:
        return ET.fromstring(body).findtext("Message") or fallback
    except ET.ParseError:
        return fallback


def _human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"
