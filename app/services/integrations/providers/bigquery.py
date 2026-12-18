"""Google BigQuery connector — the second OAuthConnector, and the first
provider whose resources are *tables* rather than files.

Reuses the same Google OAuth client as Drive (see _google_oauth.py); only the
scope and callback path differ. Everything downstream is identical because
`fetch_resource_csv` normalises query results to CSV bytes — the dataset
import pipeline never learns BigQuery exists.

Two ways in, both landing on the same query path:
  - pick a table  -> SELECT * FROM `p.d.t` LIMIT n
  - write SQL     -> run it as-is (SELECT/WITH only, see _assert_read_only)

On the scope: this asks for `.../auth/bigquery` rather than the narrower
`bigquery.readonly`, because BigQuery's jobs.query API requires the former to
create a query job *even for a plain SELECT*. The connector never issues DML
or DDL — `_assert_read_only` rejects anything that isn't a SELECT/WITH before
it reaches Google.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import settings
from app.services.integrations.base import (
    BrowsableConnector,
    ConnectorResult,
    RemoteResource,
)
from app.services.integrations.providers._google_oauth import GoogleOAuthConnector

log = logging.getLogger(__name__)

BIGQUERY_API = "https://bigquery.googleapis.com/bigquery/v2"

# jobs.query needs the full scope; see the module docstring.
SCOPES = "openid email https://www.googleapis.com/auth/bigquery"

#: Safety cap on a table preview/import. BigQuery bills by bytes scanned and
#: the whole result is buffered in memory as CSV, so this is both a cost and a
#: footgun guard. A user who genuinely needs more should pre-aggregate in SQL.
MAX_ROWS = 100_000

#: How much of the tree to walk when listing. Listing every table in every
#: dataset is an N+1 against the API, so it's bounded — search narrows it.
MAX_DATASETS = 50
MAX_TABLES_PER_DATASET = 200

_READ_ONLY_START = re.compile(r"^\s*(?:--[^\n]*\n|/\*.*?\*/|\s)*(select|with)\b", re.I | re.S)
_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|truncate|alter|create|grant|revoke)\b", re.I
)


class BigQueryConnector(GoogleOAuthConnector, BrowsableConnector):
    provider = "google_bigquery"
    display_name = "Google BigQuery"
    resource_noun = "table"
    supports_sql = True
    scopes = SCOPES

    @property
    def redirect_uri(self) -> str:
        return settings.GOOGLE_BIGQUERY_OAUTH_REDIRECT_URI

    # ------------------------------------------------------------------
    # Connect
    # ------------------------------------------------------------------

    async def handle_callback(self, code: str) -> ConnectorResult:
        tokens = await self._exchange_code_for_tokens(code)
        access_token = tokens["access_token"]
        userinfo = await self._fetch_userinfo(access_token)

        # Resolve the GCP projects this user can query now, so the UI has a
        # project picker immediately instead of asking them to type an id.
        try:
            projects = await self._list_projects(access_token)
        except httpx.HTTPError:
            log.warning("BigQuery connected but project list failed; UI will ask for one.", exc_info=True)
            projects = []

        return ConnectorResult(
            secret=tokens.get("refresh_token"),
            display_metadata={
                "account_email": userinfo.get("email"),
                "scopes": (tokens.get("scope") or "").split(),
                "projects": projects,
                # Default selection; overridable per request via options.
                "project_id": projects[0]["id"] if projects else None,
            },
        )

    async def _list_projects(self, access_token: str) -> List[Dict[str, str]]:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get(
                f"{BIGQUERY_API}/projects",
                params={"maxResults": 200},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            resp.raise_for_status()
            return [
                {"id": p["id"], "name": p.get("friendlyName") or p["id"]}
                for p in resp.json().get("projects", [])
            ]

    # ------------------------------------------------------------------
    # BrowsableConnector
    # ------------------------------------------------------------------

    async def list_resources(
        self,
        secret: str,
        search: Optional[str] = None,
        options: Optional[Dict[str, Any]] = None,
    ) -> List[RemoteResource]:
        """Every table/view in the selected project, as `dataset.table`.

        BigQuery has no "list all tables in a project" call, so this walks
        datasets then tables — bounded by MAX_DATASETS / MAX_TABLES_PER_DATASET.
        ``search`` is applied client-side (the API has no name filter here).
        """
        project = (options or {}).get("project")
        if not project:
            raise ValueError("No BigQuery project selected.")

        access_token = await self.refresh_access_token(secret)
        needle = (search or "").strip().lower()
        out: List[RemoteResource] = []

        async with httpx.AsyncClient(timeout=30.0) as client:
            headers = {"Authorization": f"Bearer {access_token}"}
            ds_resp = await client.get(
                f"{BIGQUERY_API}/projects/{project}/datasets",
                params={"maxResults": MAX_DATASETS, "all": "false"},
                headers=headers,
            )
            ds_resp.raise_for_status()
            datasets = ds_resp.json().get("datasets", [])

            for ds in datasets:
                ds_id = ds["datasetReference"]["datasetId"]
                tbl_resp = await client.get(
                    f"{BIGQUERY_API}/projects/{project}/datasets/{ds_id}/tables",
                    params={"maxResults": MAX_TABLES_PER_DATASET},
                    headers=headers,
                )
                if tbl_resp.status_code != 200:
                    log.debug("Skipping dataset %s: HTTP %s", ds_id, tbl_resp.status_code)
                    continue

                for t in tbl_resp.json().get("tables", []):
                    tbl_id = t["tableReference"]["tableId"]
                    qualified = f"{ds_id}.{tbl_id}"
                    if needle and needle not in qualified.lower():
                        continue
                    out.append(RemoteResource(
                        id=f"{project}:{ds_id}.{tbl_id}",
                        name=tbl_id,
                        kind="view" if t.get("type") == "VIEW" else "table",
                        group=ds_id,
                        modified_at=_ms_to_iso(t.get("creationTime")),
                    ))

        out.sort(key=lambda r: (r.group or "", r.name))
        return out

    async def fetch_resource_csv(
        self,
        secret: str,
        resource_id: str,
        options: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bytes, str]:
        opts = options or {}
        sql = (opts.get("sql") or "").strip()
        access_token = await self.refresh_access_token(secret)

        if sql:
            self._assert_read_only(sql)
            project = opts.get("project")
            if not project:
                raise ValueError("No BigQuery project selected.")
            query, filename = sql, "bigquery-query.csv"
        else:
            table_project, dataset, table = self._parse_resource_id(resource_id)
            # Run the job in the *connection's* project, not the table's. A
            # query job is billed to whoever creates it, and the user only has
            # bigquery.jobs.create on their own project -- reading a table that
            # lives elsewhere (a public dataset, another team's shared data)
            # 403s otherwise. The FROM clause stays fully qualified, so the
            # table still resolves wherever it actually lives.
            project = opts.get("project") or table_project
            # Backticks are BigQuery's identifier quoting; the parser below
            # has already rejected anything that could break out of them.
            # A preview only needs enough rows to type the columns. Without
            # this an inspect would re-scan the whole table and bill for it,
            # immediately before the import scans it again.
            limit = min(int(opts.get("preview_rows") or MAX_ROWS), MAX_ROWS)
            query = f"SELECT * FROM `{table_project}.{dataset}.{table}` LIMIT {limit}"
            filename = f"{dataset}.{table}.csv"

        fields, rows = await self._run_query(access_token, project, query)
        return _rows_to_csv(fields, rows), filename

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_resource_id(resource_id: str) -> Tuple[str, str, str]:
        """`project:dataset.table` -> parts, validating each against
        BigQuery's identifier rules so they can be safely interpolated."""
        try:
            project, rest = resource_id.split(":", 1)
            dataset, table = rest.split(".", 1)
        except ValueError as exc:
            raise ValueError(f"Malformed BigQuery table id: {resource_id!r}") from exc

        for part, label in ((project, "project"), (dataset, "dataset"), (table, "table")):
            if not re.fullmatch(r"[A-Za-z0-9_\-]{1,1024}", part):
                raise ValueError(f"Invalid BigQuery {label} name: {part!r}")
        return project, dataset, table

    @staticmethod
    def _assert_read_only(sql: str) -> None:
        """Reject anything that isn't a plain SELECT/WITH.

        The granted scope technically permits writes, so this is the thing
        actually keeping a typo (or a pasted script) from mutating someone's
        warehouse. Conservative on purpose: it refuses rather than tries to
        sanitise.
        """
        if ";" in sql.rstrip().rstrip(";"):
            raise ValueError("Only a single SQL statement is allowed.")
        if not _READ_ONLY_START.match(sql):
            raise ValueError("Only SELECT (or WITH ... SELECT) queries are allowed.")
        if _FORBIDDEN.search(_strip_strings(sql)):
            raise ValueError("Only read-only queries are allowed — no DML or DDL.")

    async def _run_query(
        self, access_token: str, project: str, query: str,
    ) -> Tuple[List[str], List[List[Optional[str]]]]:
        """Run a synchronous query and page through the whole result set."""
        headers = {"Authorization": f"Bearer {access_token}"}
        body = {
            "query": query,
            "useLegacySql": False,
            "maxResults": 20_000,
            "timeoutMs": 60_000,
        }

        fields: List[str] = []
        rows: List[List[Optional[str]]] = []

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(
                f"{BIGQUERY_API}/projects/{project}/queries", json=body, headers=headers,
            )
            resp.raise_for_status()
            payload = resp.json()

            if not payload.get("jobComplete", False):
                raise ValueError(
                    "The BigQuery query didn't finish in time. Narrow it down "
                    "(fewer rows or columns) and try again."
                )

            fields = [f["name"] for f in payload.get("schema", {}).get("fields", [])]
            rows.extend(_extract_rows(payload))

            job_ref = payload.get("jobReference", {})
            page_token = payload.get("pageToken")
            while page_token and len(rows) < MAX_ROWS:
                page = await client.get(
                    f"{BIGQUERY_API}/projects/{project}/queries/{job_ref.get('jobId')}",
                    params={
                        "pageToken": page_token,
                        "maxResults": 20_000,
                        "location": job_ref.get("location") or None,
                    },
                    headers=headers,
                )
                page.raise_for_status()
                page_payload = page.json()
                rows.extend(_extract_rows(page_payload))
                page_token = page_payload.get("pageToken")

        return fields, rows[:MAX_ROWS]


# ---------------------------------------------------------------------------
# Module helpers
# ---------------------------------------------------------------------------

def _strip_strings(sql: str) -> str:
    """Blank out string literals so a keyword inside one ('...delete...')
    doesn't trip the DML check."""
    return re.sub(r"'([^'\\]|\\.)*'|\"([^\"\\]|\\.)*\"", "''", sql)


def _extract_rows(payload: Dict[str, Any]) -> List[List[Optional[str]]]:
    """BigQuery returns rows as {"f": [{"v": ...}, ...]}. Scalars come back as
    strings; NULL as None. Nested/repeated values arrive as dict/list, which
    CSV can't represent — those are stringified rather than silently dropped."""
    out: List[List[Optional[str]]] = []
    for row in payload.get("rows", []):
        out.append([_cell(c.get("v")) for c in row.get("f", [])])
    return out


def _cell(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return str(value)
    return str(value)


def _rows_to_csv(fields: List[str], rows: List[List[Optional[str]]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(fields)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8")


def _ms_to_iso(ms: Optional[str]) -> Optional[str]:
    if not ms:
        return None
    try:
        from datetime import datetime, timezone
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None
