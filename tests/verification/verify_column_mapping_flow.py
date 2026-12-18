"""Walk the new import flow against a live server, the way the UI does.

The in-process integration tests already cover this logic; what this adds is
the real HTTP surface -- multipart encoding, the form-vs-query mapping field,
and the actual bytes of the project's own sample files. Those are exactly the
things that pass in ASGI and still fail behind uvicorn.

Read-only apart from a throwaway user and project, which it deletes.

Run from the project root with the server up:
    PYTHONPATH=. .venv/Scripts/python tests/verification/verify_column_mapping_flow.py

Set MMM_BASE to point at another port if 8000 is busy.
"""
from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

import httpx


BASE = os.environ.get("MMM_BASE", "http://localhost:8000/api/v1")
REPO = Path(__file__).resolve().parents[2]
OK, BAD = "[ok]", "[!!]"


def main() -> int:
    email = f"verify-{uuid.uuid4().hex[:8]}@example.com"
    with httpx.Client(base_url=BASE, timeout=60.0) as c:
        c.post("/auth/register", json={
            "email": email, "username": email.split("@")[0], "password": "StrongPass123!",
        }).raise_for_status()
        token = c.post("/auth/login", json={
            "email": email, "password": "StrongPass123!",
        }).json()["access_token"]
        h = {"Authorization": f"Bearer {token}"}

        project = c.post("/projects", json={"name": "Mapping verification"}, headers=h).json()
        created: list[str] = []
        print(f"{OK} throwaway user + project")

        # (file, the mapping a user would select, expected channels)
        cases = (
            (
                REPO / "sample-data" / "mmm_3years_6channels_weekly_bigquery.csv",
                {
                    "date_col": "week_start_date",
                    "kpi_col": "revenue",
                    "media_cols": {
                        n.title(): {"spend": f"{n}_spend"} for n in (
                            "tv_brand", "tv_dr", "meta_awareness",
                            "meta_performance", "google_search",
                            "programmatic_display",
                        )
                    },
                    "control_cols": {
                        "price": {"col": "avg_price_index", "category": "price"},
                        "holiday": {"col": "holiday_flag", "category": "holiday"},
                    },
                },
                6,
            ),
            (
                REPO / "bruno" / "samples" / "combined_wide.csv",
                {
                    "date_col": "date", "geo_col": "region", "kpi_col": "revenue",
                    "media_cols": {
                        "TV": {"spend": "tv_spend"},
                        "Meta": {"spend": "meta_spend"},
                        "Google": {"spend": "google_spend"},
                    },
                    "control_cols": {
                        "price": {"col": "priceidx", "category": "price"},
                    },
                },
                3,
            ),
        )
        for path, mapping, expect_channels in cases:
            raw = path.read_bytes()
            files = {"file": (path.name, raw, "text/csv")}

            resp = c.post("/datasets/inspect", files=files, headers=h)
            if resp.status_code != 200:
                print(f"{BAD} inspect failed: {resp.status_code} {resp.text[:300]}")
                return 1
            preview = resp.json()
            print(f"\n--- {path.name}")
            print(f"{OK} {len(preview['columns'])} columns, {preview['row_count']} rows")

            # The endpoint must describe and nothing more; a role it invented
            # would be a modelling decision nobody reviewed.
            for banned in ("suggested_mapping", "detected_frequency"):
                if banned in preview:
                    print(f"{BAD} inspect returned {banned!r} -- it must propose nothing")
                    return 1
            reported = {c["name"] for c in preview["columns"]}
            print(f"     columns: {sorted(reported)}")

            # Every column the mapping names must be one inspect reported,
            # or the picker would offer names the importer rejects.
            referenced = {mapping["date_col"], mapping.get("kpi_col"), mapping.get("geo_col")}
            referenced |= {c for m in mapping["media_cols"].values() for c in m.values()}
            referenced |= {c["col"] for c in mapping["control_cols"].values()}
            missing = {r for r in referenced if r} - reported
            if missing:
                print(f"{BAD} mapping names columns inspect never reported: {missing}")
                return 1
            print(f"{OK} the selected mapping only names reported columns")

            resp = c.post(
                f"/projects/{project['id']}/import",
                files={"file": (path.name, raw, "text/csv")},
                data={
                    "name": f"verify {path.stem}", "file_type": "combined",
                    "kpi_name": "revenue", "frequency": "weekly",
                    "column_mapping": json.dumps(mapping),
                },
                headers=h,
            )
            if resp.status_code != 201:
                print(f"{BAD} import of the suggested mapping failed: "
                      f"{resp.status_code} {resp.text[:300]}")
                return 1
            ds = resp.json()
            created.append(ds["id"])
            if ds["n_channels"] != expect_channels:
                print(f"{BAD} expected {expect_channels} channels, got {ds['n_channels']}")
                return 1
            print(f"{OK} imported as selected: {ds['n_channels']} channels, "
                  f"{ds['n_data_points']} points, geos={ds['geos']}")

        # The failure this whole feature exists to stop being silent.
        raw = (REPO / "bruno" / "samples" / "combined_wide.csv").read_bytes()
        resp = c.post(
            f"/projects/{project['id']}/import",
            files={"file": ("x.csv", raw, "text/csv")},
            data={
                "name": "should not exist", "file_type": "combined", "kpi_name": "revenue",
                "column_mapping": json.dumps({
                    "date_col": "date", "kpi_col": "revenue",
                    "media_cols": {"TV": {"spend": "tv_spnd"}}, "control_cols": {},
                }),
            },
            headers=h,
        )
        if resp.status_code != 422 or "tv_spnd" not in resp.text:
            print(f"{BAD} a typo'd column should be a 422 naming it; got "
                  f"{resp.status_code} {resp.text[:200]}")
            return 1
        print(f"\n{OK} a typo'd column is refused and named (was a silent 201)")

        # Deleting a project does NOT cascade to its datasets (see
        # projects_controller.delete_project), so each one has to go
        # explicitly or this script leaves residue in the dev database.
        for ds_id in created:
            c.delete(f"/datasets/{ds_id}", headers=h)
        c.delete(f"/projects/{project['id']}", headers=h)
        print(f"{OK} cleaned up {len(created)} dataset(s) + project")
        print("\nAll checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
