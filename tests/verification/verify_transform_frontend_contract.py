"""Does the backend support every scenario the frontend can now produce?

The enrich UI is catalog-driven: it renders a control for whatever the registry
declares and posts whatever the user sets. So the contract is no longer "the
four transforms someone remembered to wire" -- it is *every* transform in the
catalog, at its declared defaults and at both ends of its declared bounds, plus
whatever metric a channel actually carries.

This walks that contract exhaustively rather than spot-checking, because a
catalog-driven UI means an untested transform is a shipped transform.

Run: PYTHONPATH=. .venv/Scripts/python tests/verification/verify_transform_frontend_contract.py
"""
import sys

import requests

BASE = "http://127.0.0.1:8000/api/v1"

failures: list[str] = []


def check(resp, label):
    if not resp.ok:
        print(f"FAIL [{label}] {resp.status_code}: {resp.text[:400]}")
        sys.exit(1)
    return resp


def expect(cond, label, detail=""):
    if cond:
        print(f"  PASS {label}")
    else:
        print(f"  FAIL {label} {detail}")
        failures.append(label)


def main() -> int:
    email, password = "verify_tf_contract@example.com", "StrongPass123!"
    requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_tf_contract", "password": password,
    })
    token = check(
        requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}),
        "login",
    ).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    project_id = check(
        requests.post(f"{BASE}/projects", json={"name": "TF Contract"}, headers=h),
        "create project",
    ).json()["id"]
    dataset_id = None

    try:
        dataset_id = check(
            requests.post(f"{BASE}/projects/{project_id}/dummy",
                          json={"n_periods": 52}, headers=h),
            "generate dataset",
        ).json()["id"]
        channels = check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "channels",
        ).json()
        source = next(c for c in channels if not c["is_derived"])
        catalog = check(requests.get(f"{BASE}/transformations", headers=h), "catalog").json()

        def preview(transformation, params, metric="spend"):
            return requests.post(
                f"{BASE}/datasets/{dataset_id}/transform/preview",
                json={"source_channel_id": source["id"], "transformation": transformation,
                      "metric_type": metric, "params": params},
                headers=h,
            )

        # ------------------------------------------------------------------ 1
        print(f"\n[1] every transform previews at its declared defaults ({len(catalog)})")
        for t in catalog:
            params = {p["name"]: p["default"] for p in t["params"]}
            r = preview(t["id"], params)
            ok = r.ok and len(r.json().get("transformed_values", [])) > 0
            expect(ok, f"{t['id']:16} defaults", f"{r.status_code} {r.text[:140]}")

        # ------------------------------------------------------------------ 2
        print("\n[2] every parameter is accepted at BOTH ends of its declared range")
        # The UI slider reaches its bounds, so the bounds must be inclusive on
        # the backend. An exclusive bound (gt/lt) would 422 at a value the
        # control lets the user select — a dead end with no explanation.
        for t in catalog:
            for p in t["params"]:
                if p["kind"] == "bool":
                    for val in (True, False):
                        params = {q["name"]: q["default"] for q in t["params"]}
                        params[p["name"]] = val
                        r = preview(t["id"], params)
                        expect(r.ok, f"{t['id']}.{p['name']}={val}", r.text[:140])
                    continue
                for edge, val in (("min", p["minimum"]), ("max", p["maximum"])):
                    if val is None:
                        continue
                    params = {q["name"]: q["default"] for q in t["params"]}
                    params[p["name"]] = int(val) if p["kind"] == "int" else val
                    r = preview(t["id"], params)
                    expect(r.ok, f"{t['id']}.{p['name']} at {edge}={val}",
                           f"{r.status_code} {r.text[:140]}")

        # ------------------------------------------------------------------ 3
        print("\n[3] every transform can actually be created, not just previewed")
        # Preview and enrich validate through the same schema, but they are
        # separate code paths — enrich also writes data points and refreshes
        # counts, and `share` needs cross-channel totals it computes itself.
        specs = [
            {
                "source_channel_id": source["id"],
                "derived_name": f"probe_{t['id']}",
                "transformation": t["id"],
                "metric_type": "spend",
                "params": {p["name"]: p["default"] for p in t["params"]},
            }
            for t in catalog
        ]
        r = requests.post(
            f"{BASE}/datasets/{dataset_id}/enrich",
            json={"enrichments": specs}, headers=h,
        )
        expect(r.ok, f"all {len(catalog)} transforms create in one batch",
               f"{r.status_code} {r.text[:300]}")
        if r.ok:
            after = check(requests.get(f"{BASE}/datasets/{dataset_id}", headers=h), "dataset").json()
            expect(after["n_derived_channels"] == len(catalog),
                   f"all {len(catalog)} derived channels persisted",
                   f"got {after['n_derived_channels']}")

        # ------------------------------------------------------------------ 4
        print("\n[4] the metric the UI sends matches the metric the channel has")
        metrics = sorted({m for c in channels if not c["is_derived"] for m in c["metric_types"]})
        print(f"  channel metric_types present in this dataset: {metrics}")
        expect("spend" in source["metric_types"],
               "the source channel carries 'spend'", f"metric_types={source['metric_types']}")

        # Every metric the channel declares must be previewable, because the
        # picker offers each one. This is the check that caught the modal
        # hardcoding 'spend' while these channels also carry impressions --
        # the backend supported a scenario the UI could not reach.
        for m in source["metric_types"]:
            r = preview("log", {}, metric=m)
            expect(r.ok and len(r.json().get("transformed_values", [])) > 0,
                   f"metric_type='{m}' previews", f"{r.status_code} {r.text[:140]}")

        # And a metric the channel genuinely lacks fails clearly rather than
        # returning an empty series or a 500.
        r = preview("log", {}, metric="clicks")
        expect(
            r.status_code == 422 and "clicks" in r.text,
            "a metric the channel lacks is a clear 422 naming it",
            f"{r.status_code} {r.text[:200]}",
        )

        # Preview is not enough: the picker feeds the same metric to enrich, and
        # that is a separate path which also writes data points.
        non_spend = [m for m in source["metric_types"] if m != "spend"]
        if non_spend:
            metric = non_spend[0]
            r = requests.post(
                f"{BASE}/datasets/{dataset_id}/enrich",
                json={"enrichments": [{
                    "source_channel_id": source["id"],
                    "derived_name": f"probe_metric_{metric}",
                    "transformation": "lag",
                    "metric_type": metric,
                    "params": {"periods": 1},
                }]},
                headers=h,
            )
            expect(r.ok, f"enrich with metric_type='{metric}' creates a channel",
                   f"{r.status_code} {r.text[:200]}")
            if r.ok:
                created = next(
                    (c for c in check(
                        requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h),
                        "channels",
                    ).json() if c["name"] == f"probe_metric_{metric}"),
                    None,
                )
                expect(created is not None and created["metric_types"] == [metric],
                       f"the derived channel records metric_types=['{metric}']",
                       f"got {created and created['metric_types']}")

    finally:
        if dataset_id:
            requests.delete(f"{BASE}/datasets/{dataset_id}", headers=h)
        requests.delete(f"{BASE}/projects/{project_id}", headers=h)
        print("\n  cleaned up")

    print("\n=== RESULT ===")
    if failures:
        print(f"{len(failures)} FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASS - the backend supports every scenario the catalog-driven UI can produce.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
