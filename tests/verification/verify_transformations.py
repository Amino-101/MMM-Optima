"""Live check of the transformation work against the running backend.

The integration suite proves these against an isolated test DB; this proves the
*wired* app agrees — which is the check that has repeatedly earned its keep in
this repo (four dead-config bugs in the Create Model Run modal, the Optimizer
assumptions panel, the cross-project BigQuery job).

What it pins, in order of how badly each mattered:

  1. adstock returns the same *level* as its source. Unnormalised, the ratio
     tends to 1/(1-alpha) -- 4.62x at alpha=0.9 on this dataset -- so every
     derived channel claimed several times its own spend.
  2. creating a derived channel does not change the dataset's `total_spend`.
     It is an analytical artefact, not new money.
  3. a bad parameter is refused, with the bound named, before any maths runs.
  4. a failing batch writes none of itself.

Run: PYTHONPATH=. .venv/Scripts/python tests/verification/verify_transformations.py
"""
import sys

import requests

BASE = "http://127.0.0.1:8000/api/v1"

failures: list[str] = []


def check(resp, label):
    if not resp.ok:
        print(f"FAIL [{label}] {resp.status_code}: {resp.text[:400]}")
        sys.exit(1)
    print(f"  ok   {label}")
    return resp


def expect(cond, label, detail=""):
    if cond:
        print(f"  PASS {label}")
    else:
        print(f"  FAIL {label} {detail}")
        failures.append(label)


def main() -> int:
    email, password = "verify_transforms@example.com", "StrongPass123!"
    requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_transforms", "password": password,
    })
    token = check(
        requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}),
        "login",
    ).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    project_id = check(
        requests.post(f"{BASE}/projects", json={"name": "Transform Verify"}, headers=h),
        "create project",
    ).json()["id"]
    dataset_id = None

    try:
        dataset = check(
            requests.post(f"{BASE}/projects/{project_id}/dummy",
                          json={"n_periods": 52}, headers=h),
            "generate dataset",
        ).json()
        dataset_id = dataset["id"]

        channels = check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "list channels",
        ).json()
        source = next(c for c in channels if not c["is_derived"])
        print(f"  source channel: {source['name']}")

        # ---------------------------------------------------------------- 1
        print("\n[1] catalog")
        catalog = check(requests.get(f"{BASE}/transformations", headers=h), "GET /transformations").json()
        expect(len(catalog) >= 11, "at least 11 transforms", f"got {len(catalog)}")
        expect(
            all(t["model_fit_reason"] and t["label"] and t["family"] for t in catalog),
            "every transform is self-describing",
        )
        alpha = next(p for p in next(t for t in catalog if t["id"] == "adstock")["params"]
                     if p["name"] == "alpha")
        expect(alpha["maximum"] == 0.95, "alpha is capped at 0.95",
               f"got {alpha['maximum']} (1.0 is a running total, not carry-over)")

        # ---------------------------------------------------------------- 2
        print("\n[2] adstock preserves the level (unnormalised: ~1/(1-alpha))")
        for a in (0.5, 0.9):
            body = check(requests.post(
                f"{BASE}/datasets/{dataset_id}/transform/preview",
                json={"source_channel_id": source["id"], "transformation": "adstock",
                      "params": {"alpha": a}},
                headers=h,
            ), f"preview adstock alpha={a}").json()
            ratio = body["total_ratio"]
            expect(0.95 <= ratio <= 1.05, f"alpha={a} level ratio {ratio:.4f} is ~1.0")
            expect(len(body["source_values"]) == len(body["transformed_values"]) > 0,
                   f"alpha={a} returns both series")

        print("\n[2b] correlation is measured, not assumed")
        for tf, params, pred, label in [
            ("normalize", {}, lambda c: abs(c) > 0.999, "normalize is an affine copy (r=1)"),
            ("diff", {"periods": 1}, lambda c: abs(c) < 0.9, "diff carries new information"),
        ]:
            body = check(requests.post(
                f"{BASE}/datasets/{dataset_id}/transform/preview",
                json={"source_channel_id": source["id"], "transformation": tf, "params": params},
                headers=h,
            ), f"preview {tf}").json()
            expect(pred(body["correlation_with_source"]), label,
                   f"r={body['correlation_with_source']}")

        # ---------------------------------------------------------------- 3
        print("\n[3] bad parameters are refused with the bound named")
        for params, needle, label in [
            ({"alpha": 1.5}, "0.95", "alpha=1.5 rejected, bound named"),
            ({"alpha": "abc"}, "alpha", "non-numeric alpha is a 422 not a 500"),
            ({"alfa": 0.5}, "alfa", "a mistyped parameter is refused, not ignored"),
        ]:
            r = requests.post(
                f"{BASE}/datasets/{dataset_id}/transform/preview",
                json={"source_channel_id": source["id"], "transformation": "adstock",
                      "params": params},
                headers=h,
            )
            expect(r.status_code == 422 and needle in r.text, label,
                   f"status={r.status_code} body={r.text[:160]}")

        # ---------------------------------------------------------------- 4
        print("\n[4] preview creates nothing")
        before = check(requests.get(f"{BASE}/datasets/{dataset_id}", headers=h), "dataset before").json()
        n_ch_before = len(check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "channels before",
        ).json())
        expect(before["n_channels"] == n_ch_before, "no channel created by any preview above")

        viz_before = check(
            requests.get(f"{BASE}/datasets/{dataset_id}/visualize", headers=h), "visualize before",
        ).json()
        spend_before = viz_before.get("summary", {}).get("total_spend")

        # ---------------------------------------------------------------- 5
        print("\n[5] enrich creates an artefact, not a channel")
        check(requests.post(
            f"{BASE}/datasets/{dataset_id}/enrich",
            json={"enrichments": [{
                "source_channel_id": source["id"], "derived_name": "VerifyLagged",
                "transformation": "lag", "metric_type": "spend", "params": {"periods": 2},
            }]},
            headers=h,
        ), "enrich (lag)")

        after = check(requests.get(f"{BASE}/datasets/{dataset_id}", headers=h), "dataset after").json()
        derived = next(c for c in check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "channels after",
        ).json() if c["is_derived"])

        expect(after["n_channels"] == before["n_channels"],
               "n_channels unchanged", f"{before['n_channels']} -> {after['n_channels']}")
        expect(after.get("n_derived_channels") == 1, "n_derived_channels is 1",
               f"got {after.get('n_derived_channels')}")
        expect(derived["is_active"] is False, "derived channel starts inactive (opt-in)")
        expect(derived.get("source_channel_id") == source["id"], "lineage records its source")
        entry = (derived.get("transformations") or [{}])[0]
        expect(entry.get("type") == "lag" and entry.get("params") == {"periods": 2},
               "lineage records the transform and its params", str(entry))
        expect(entry.get("version", 0) >= 2, "lineage is versioned", str(entry))

        # The finding-2 regression, live.
        viz_after = check(
            requests.get(f"{BASE}/datasets/{dataset_id}/visualize", headers=h), "visualize after",
        ).json()
        spend_after = viz_after.get("summary", {}).get("total_spend")
        expect(
            spend_before is not None and abs(spend_before - spend_after) < 0.01,
            "total_spend unchanged by creating a derived channel",
            f"{spend_before} -> {spend_after}",
        )

        # ---------------------------------------------------------------- 6
        print("\n[6] the two things enrich must refuse")
        r = requests.post(
            f"{BASE}/datasets/{dataset_id}/enrich",
            json={"enrichments": [{
                "source_channel_id": derived["id"], "derived_name": "Chained",
                "transformation": "lag", "metric_type": "spend", "params": {"periods": 1},
            }]},
            headers=h,
        )
        expect(r.status_code == 422 and "chaining" in r.text.lower(),
               "deriving from a derived channel is refused", f"status={r.status_code}")

        n_before_atomic = len(check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "channels pre-batch",
        ).json())
        r = requests.post(
            f"{BASE}/datasets/{dataset_id}/enrich",
            json={"enrichments": [
                {"source_channel_id": source["id"], "derived_name": "AtomicFirst",
                 "transformation": "log", "params": {}},
                {"source_channel_id": "0" * 24, "derived_name": "AtomicSecond",
                 "transformation": "log", "params": {}},
            ]},
            headers=h,
        )
        names_after = [c["name"] for c in check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "channels post-batch",
        ).json()]
        expect(not r.ok, "a batch with a bad source fails", f"status={r.status_code}")
        expect(
            len(names_after) == n_before_atomic and "AtomicFirst" not in names_after,
            "a failing batch writes none of itself",
            f"{names_after}",
        )

        # ---------------------------------------------------------------- 7
        print("[7] chains: several transforms in order, one derived channel")
        chain = [
            {"transformation": "lag", "params": {"periods": 2}},
            {"transformation": "moving_avg", "params": {"window": 4}},
        ]
        body = check(requests.post(
            f"{BASE}/datasets/{dataset_id}/transform/preview",
            json={"source_channel_id": source["id"], "steps": chain},
            headers=h,
        ), "preview a 2-step chain").json()
        expect(body["steps_applied"] == ["lag(periods=2)", "moving_avg(window=4)"],
               "the response reports each step in order", str(body.get("steps_applied")))
        expect(any("order" in n for n in body["notes"]),
               "and warns that order matters")

        # A chain is only as safe as its least safe link.
        mixed = check(requests.post(
            f"{BASE}/datasets/{dataset_id}/transform/preview",
            json={"source_channel_id": source["id"], "steps": [
                {"transformation": "lag", "params": {"periods": 1}},
                {"transformation": "adstock", "params": {"alpha": 0.5}},
            ]},
            headers=h,
        ), "preview lag then adstock").json()
        expect(mixed["model_fit"] == "duplicates_model",
               "one unsafe step makes the whole chain unsafe", mixed["model_fit"])

        check(requests.post(
            f"{BASE}/datasets/{dataset_id}/enrich",
            json={"enrichments": [{
                "source_channel_id": source["id"], "derived_name": "VerifyChained",
                "metric_type": "spend", "steps": chain,
            }]},
            headers=h,
        ), "create a chained derived channel")
        chained = next(c for c in check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "channels",
        ).json() if c["name"] == "VerifyChained")
        expect([t["type"] for t in chained["transformations"]] == ["lag", "moving_avg"],
               "the whole chain is stored as lineage",
               str([t["type"] for t in chained["transformations"]]))

        # ---------------------------------------------------------------- 8
        print("[8] derived channels stay out of the dataset's own chart")
        # They are not additional spend, and they overran the 6-colour series
        # palette, so the extra series rendered with no colour at all.
        viz = check(
            requests.get(f"{BASE}/datasets/{dataset_id}/visualize", headers=h), "visualize",
        ).json()
        names = set(viz["series"]["media"].keys())
        expect("VerifyChained" not in names and "VerifyLagged" not in names,
               "no derived series in the media chart", str(sorted(names)))
        expect(all(not n.startswith("(deleted") for n in names),
               "no raw ids leaking into the legend", str(sorted(names)))

    finally:
        # `delete_project` does not cascade, so the dataset must go first or it
        # is orphaned in the dev DB. (Learned the hard way — four leftovers.)
        if dataset_id:
            requests.delete(f"{BASE}/datasets/{dataset_id}", headers=h)
        requests.delete(f"{BASE}/projects/{project_id}", headers=h)
        print("\n  cleaned up dataset + project")

    print("\n=== RESULT ===")
    if failures:
        print(f"{len(failures)} FAILED: " + "; ".join(failures))
        return 1
    print("PASS — every check above held against the live app.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
