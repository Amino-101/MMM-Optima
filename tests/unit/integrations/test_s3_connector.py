"""Unit tests for the Amazon S3 connector.

The centrepiece is the SigV4 signer, checked against AWS's **own published
test vectors** from the "Signature Calculations for the Authorization Header"
documentation. That matters more than usual here: the alternative to
hand-rolling the signature was pulling in botocore, and this suite is what
justifies not doing that. A signature bug is invisible in review and shows up
only as an opaque 403 from AWS.

Everything else covers the parts that are easy to get subtly wrong: the
virtual-hosted vs path-style endpoint split, credential normalisation, and
the error messages that turn an S3 XML fault into something actionable.
"""
from __future__ import annotations

import datetime as dt
import json

import httpx
import pytest

from app.services.integrations.base import BrowsableConnector, CredentialConnector
from app.services.integrations.providers.s3 import (
    IMPORTABLE_SUFFIXES,
    S3Connector,
    _clean_credentials,
    _endpoint,
    _explain_s3_error,
    _human_size,
    _load_credentials,
    _sign,
    _signing_key,
)

pytestmark = pytest.mark.unit

# The credentials AWS uses throughout its SigV4 documentation. Not secret --
# they are published examples and work only against the documented vectors.
AWS_DOC_CREDS = {
    "access_key_id": "AKIAIOSFODNN7EXAMPLE",
    "secret_access_key": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
    "region": "us-east-1",
    "bucket": "examplebucket",
    "prefix": "",
}
AWS_DOC_DATE = dt.datetime(2013, 5, 24, tzinfo=dt.timezone.utc)
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


@pytest.fixture
def connector() -> S3Connector:
    return S3Connector()


def _signature_from(headers: dict) -> str:
    """Pull just the Signature= value out of an Authorization header."""
    return headers["Authorization"].split("Signature=")[1].strip()


class TestSigV4AgainstAwsVectors:
    """https://docs.aws.amazon.com/AmazonS3/latest/API/sig-v4-header-based-auth.html"""

    def test_get_bucket_list_objects_vector(self):
        # AWS "Example: GET Bucket (List Objects)" -- the exact shape
        # _list_objects sends: a GET with sorted query parameters.
        headers = _sign(
            "GET", "examplebucket.s3.amazonaws.com", "/",
            {"max-keys": "2", "prefix": "J"},
            AWS_DOC_CREDS, EMPTY_SHA, now=AWS_DOC_DATE,
        )
        assert _signature_from(headers) == (
            "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"
        )

    def test_get_bucket_lifecycle_vector(self):
        # AWS "Example: GET Bucket Lifecycle" -- a query parameter with an
        # empty value, which canonicalises to "lifecycle=" and is easy to
        # drop by accident.
        headers = _sign(
            "GET", "examplebucket.s3.amazonaws.com", "/",
            {"lifecycle": ""},
            AWS_DOC_CREDS, EMPTY_SHA, now=AWS_DOC_DATE,
        )
        assert _signature_from(headers) == (
            "fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543"
        )

    def test_signing_key_derivation_vector(self):
        # The four-step HMAC chain, checked independently of the request so a
        # failure localises to the key rather than the canonical request.
        key = _signing_key(
            "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "20130524", "us-east-1", "s3",
        )
        assert key.hex() == "dbb893acc010964918f1fd433add87c70e8b0db6be30c1fbeafefa5ec6ba8378"

    def test_authorization_header_shape(self):
        headers = _sign(
            "GET", "examplebucket.s3.amazonaws.com", "/", {},
            AWS_DOC_CREDS, EMPTY_SHA, now=AWS_DOC_DATE,
        )
        auth = headers["Authorization"]
        assert auth.startswith("AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request")
        assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in auth
        assert headers["x-amz-date"] == "20130524T000000Z"
        assert headers["x-amz-content-sha256"] == EMPTY_SHA

    def test_signature_changes_with_the_timestamp(self):
        # Guards against accidentally hard-coding or caching the date.
        a = _sign("GET", "h", "/", {}, AWS_DOC_CREDS, EMPTY_SHA, now=AWS_DOC_DATE)
        b = _sign("GET", "h", "/", {}, AWS_DOC_CREDS, EMPTY_SHA,
                  now=AWS_DOC_DATE + dt.timedelta(days=1))
        assert _signature_from(a) != _signature_from(b)


class TestEndpoint:
    def test_plain_bucket_uses_virtual_hosted_style(self):
        assert _endpoint("my-bucket", "eu-west-1") == (
            "my-bucket.s3.eu-west-1.amazonaws.com", "/",
        )

    def test_dotted_bucket_falls_back_to_path_style(self):
        # A dot in the bucket breaks TLS against *.s3.region.amazonaws.com,
        # so the bucket has to move into the path instead of the host.
        host, path = _endpoint("my.data.lake", "us-east-1")
        assert host == "s3.us-east-1.amazonaws.com"
        assert path == "/my.data.lake/"


class TestCredentialCleaning:
    def test_requires_the_three_mandatory_fields(self):
        with pytest.raises(ValueError) as exc:
            _clean_credentials({"access_key_id": "AKIA"})
        assert "Secret access key" in str(exc.value)
        assert "Bucket name" in str(exc.value)

    def test_region_defaults_when_blank(self):
        creds = _clean_credentials(
            {"access_key_id": "A", "secret_access_key": "S", "bucket": "b", "region": ""}
        )
        assert creds["region"] == "us-east-1"

    def test_pasted_s3_uri_is_split_into_bucket_and_prefix(self):
        # Pasting the console's s3:// URI into the bucket field is a common
        # slip; accept it rather than signing against a nonsense hostname.
        creds = _clean_credentials(
            {"access_key_id": "A", "secret_access_key": "S", "bucket": "s3://my-bucket/mmm/raw"}
        )
        assert creds["bucket"] == "my-bucket"
        assert creds["prefix"] == "mmm/raw"

    def test_explicit_prefix_wins_over_one_in_the_pasted_uri(self):
        creds = _clean_credentials({
            "access_key_id": "A", "secret_access_key": "S",
            "bucket": "s3://my-bucket/ignored", "prefix": "chosen/",
        })
        assert creds["prefix"] == "chosen/"

    def test_leading_slash_is_stripped_from_prefix_but_trailing_kept(self):
        # A trailing slash is meaningful to S3 (it scopes to the folder);
        # a leading one is always a user habit and never valid.
        creds = _clean_credentials({
            "access_key_id": "A", "secret_access_key": "S", "bucket": "b", "prefix": "/mmm/raw/",
        })
        assert creds["prefix"] == "mmm/raw/"

    def test_whitespace_is_trimmed(self):
        creds = _clean_credentials({
            "access_key_id": "  AKIA  ", "secret_access_key": " S ", "bucket": " b ",
        })
        assert creds["access_key_id"] == "AKIA"
        assert creds["bucket"] == "b"


class TestStoredSecret:
    def test_round_trips_through_json(self):
        creds = _clean_credentials(
            {"access_key_id": "A", "secret_access_key": "S", "bucket": "b", "region": "eu-west-1"}
        )
        assert _load_credentials(json.dumps(creds))["secret_access_key"] == "S"

    def test_unreadable_secret_asks_for_a_reconnect(self):
        # What a rotated SECRET_KEY looks like by the time it reaches here.
        with pytest.raises(ValueError, match="[Rr]econnect"):
            _load_credentials("not json at all")

    def test_secret_missing_its_key_is_treated_as_incomplete(self):
        with pytest.raises(ValueError, match="[Rr]econnect"):
            _load_credentials(json.dumps({"bucket": "b"}))


class TestErrorMessages:
    @staticmethod
    def _err(status: int, body: str = "", headers: dict | None = None) -> httpx.HTTPStatusError:
        resp = httpx.Response(status, text=body, headers=headers or {},
                              request=httpx.Request("GET", "https://s3.amazonaws.com"))
        return httpx.HTTPStatusError("boom", request=resp.request, response=resp)

    def test_region_mismatch_names_the_correct_region(self):
        # S3 hands back the real region in a header; the message should use it
        # instead of reporting a generic permissions problem.
        msg = _explain_s3_error(
            self._err(301, headers={"x-amz-bucket-region": "eu-west-3"}),
            {"bucket": "b", "region": "us-east-1"},
        )
        assert "eu-west-3" in msg and "us-east-1" in msg

    def test_missing_bucket(self):
        msg = _explain_s3_error(
            self._err(404, "<Error><Code>NoSuchBucket</Code></Error>"),
            {"bucket": "nope", "region": "us-east-1"},
        )
        assert "nope" in msg

    def test_bad_secret_key_is_distinguished_from_bad_key_id(self):
        creds = {"bucket": "b", "region": "us-east-1"}
        sig = _explain_s3_error(
            self._err(403, "<Error><Code>SignatureDoesNotMatch</Code></Error>"), creds)
        bad_id = _explain_s3_error(
            self._err(403, "<Error><Code>InvalidAccessKeyId</Code></Error>"), creds)
        assert "secret access key" in sig.lower()
        assert "access key id" in bad_id.lower()
        assert sig != bad_id

    def test_plain_403_explains_the_iam_permissions_needed(self):
        msg = _explain_s3_error(self._err(403, "<Error><Code>AccessDenied</Code></Error>"),
                                {"bucket": "b", "region": "us-east-1"})
        assert "s3:ListBucket" in msg and "s3:GetObject" in msg

    def test_malformed_region_is_called_out(self):
        msg = _explain_s3_error(
            self._err(400, "<Error><Code>AuthorizationHeaderMalformed</Code></Error>"),
            {"bucket": "b", "region": "not-a-region"},
        )
        assert "not-a-region" in msg


class TestListingShape:
    """list_resources filtering, driven through a stubbed _list_objects so the
    shaping logic is tested without a network."""

    @staticmethod
    def _with_objects(connector, objects):
        async def fake(creds, prefix="", max_keys=1000):
            return objects
        connector._list_objects = fake
        return json.dumps({
            "access_key_id": "A", "secret_access_key": "S",
            "bucket": "b", "region": "us-east-1", "prefix": "",
        })

    @pytest.mark.asyncio
    async def test_only_parseable_files_are_listed(self, connector):
        secret = self._with_objects(connector, [
            ("mmm/weekly.csv", 1024, "2026-01-02T00:00:00.000Z"),
            ("mmm/model.parquet", 999, "2026-01-03T00:00:00.000Z"),
            ("mmm/photo.png", 10, "2026-01-04T00:00:00.000Z"),
        ])
        names = [r.name for r in await connector.list_resources(secret)]
        assert names == ["weekly.csv"]

    @pytest.mark.asyncio
    async def test_folder_placeholder_objects_are_skipped(self, connector):
        # The console creates zero-byte "folder/" keys; they are not files.
        secret = self._with_objects(connector, [("mmm/", 0, None), ("mmm/a.csv", 5, None)])
        assert [r.name for r in await connector.list_resources(secret)] == ["a.csv"]

    @pytest.mark.asyncio
    async def test_folder_becomes_the_group_like_bigquery_datasets(self, connector):
        secret = self._with_objects(connector, [("mmm/raw/weekly.csv", 5, None)])
        resource = (await connector.list_resources(secret))[0]
        assert resource.group == "mmm/raw"
        assert resource.name == "weekly.csv"
        assert resource.id == "mmm/raw/weekly.csv"

    @pytest.mark.asyncio
    async def test_top_level_object_has_no_group(self, connector):
        # An empty string group would render as a blank header in the UI.
        secret = self._with_objects(connector, [("weekly.csv", 5, None)])
        assert (await connector.list_resources(secret))[0].group is None

    @pytest.mark.asyncio
    async def test_newest_first(self, connector):
        secret = self._with_objects(connector, [
            ("old.csv", 1, "2024-01-01T00:00:00.000Z"),
            ("new.csv", 1, "2026-01-01T00:00:00.000Z"),
        ])
        assert [r.name for r in await connector.list_resources(secret)] == ["new.csv", "old.csv"]

    @pytest.mark.asyncio
    async def test_search_matches_the_full_key_not_just_the_basename(self, connector):
        secret = self._with_objects(connector, [
            ("mmm/weekly.csv", 1, None), ("other/daily.csv", 1, None),
        ])
        assert [r.name for r in await connector.list_resources(secret, search="mmm")] == ["weekly.csv"]

    @pytest.mark.asyncio
    async def test_empty_resource_id_is_refused_rather_than_fetching_the_bucket(self, connector):
        secret = self._with_objects(connector, [])
        with pytest.raises(ValueError, match="No S3 object selected"):
            await connector.fetch_resource_csv(secret, "")


class TestCatalogContract:
    def test_is_a_credential_provider_that_is_also_browsable(self, connector):
        # The whole point of the mixin split: auth shape and browse shape are
        # independent, so a non-OAuth provider still reaches the generic routes.
        assert isinstance(connector, CredentialConnector)
        assert isinstance(connector, BrowsableConnector)

    def test_declares_no_sql_support(self, connector):
        assert connector.supports_sql is False

    def test_needs_no_server_side_configuration(self, connector):
        # Unlike the Google providers, the credentials come from the user, so
        # this must never gate itself on env vars.
        assert connector.is_configured() is True

    def test_credential_fields_cover_what_signing_needs(self, connector):
        names = {f.name for f in connector.credential_fields}
        assert {"access_key_id", "secret_access_key", "bucket", "region"} <= names

    def test_the_secret_is_the_only_password_field(self, connector):
        secret_fields = [f.name for f in connector.credential_fields if f.type == "password"]
        assert secret_fields == ["secret_access_key"]

    def test_prefix_is_optional(self, connector):
        prefix = next(f for f in connector.credential_fields if f.name == "prefix")
        assert prefix.required is False

    def test_importable_suffixes_are_what_the_csv_parser_accepts(self):
        assert ".csv" in IMPORTABLE_SUFFIXES


class TestHumanSize:
    @pytest.mark.parametrize("num,expected", [(512, "512 B"), (2048, "2.0 KB"), (5 * 1024 * 1024, "5.0 MB")])
    def test_formats(self, num, expected):
        assert _human_size(num) == expected
