"""Live check that ticking a derived channel in Create Model Run actually
changes what the model is fitted on.

This repo's recurring failure is config that reaches the request body and then
does nothing: four dead fields in the Create Model Run modal, three more in the
Optimizer assumptions panel. So this does not stop at "the run stored my
config" -- it takes the config the API actually persisted and feeds it to the
real loader, then asserts the derived series is in `control_data` and its values
are the stored ones.

The run is created with `auto_fit=false`, so the whole chain is verified without
paying for an HMC fit.

Run: PYTHONPATH=. .venv/Scripts/python tests/verification/verify_derived_control_in_run.py
"""
import asyncio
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


async def load_arrays(dataset_id: str, config: dict):
    """Call the real loader the background fitter uses, against the dev DB."""
    from motor.motor_asyncio import AsyncIOMotorClient

    from app.controllers.mmm_model.mmm_controller import _load_dataset_arrays
    from app.core.config import settings

    client = AsyncIOMotorClient(settings.MONGODB_URL)
    try:
        db = client[settings.MONGODB_DB_NAME]
        return await _load_dataset_arrays(dataset_id, db, config)
    finally:
        client.close()


def main() -> int:
    email, password = "verify_derived_run@example.com", "StrongPass123!"
    requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_derived_run", "password": password,
    })
    token = check(
        requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}),
        "login",
    ).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    project_id = check(
        requests.post(f"{BASE}/projects", json={"name": "Derived Control Verify"}, headers=h),
        "create project",
    ).json()["id"]
    dataset_id = None

    try:
        dataset_id = check(
            requests.post(f"{BASE}/projects/{project_id}/dummy",
                          json={"n_periods": 52}, headers=h),
            "generate dataset",
        ).json()["id"]

        source = next(c for c in check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "list channels",
        ).json() if not c["is_derived"])

        # ---------------------------------------------------------------- 1
        print("\n[1] create the derived channel")
        check(requests.post(
            f"{BASE}/datasets/{dataset_id}/enrich",
            json={"enrichments": [{
                "source_channel_id": source["id"], "derived_name": "Search_lagged",
                "transformation": "lag", "metric_type": "spend", "params": {"periods": 2},
            }]},
            headers=h,
        ), "enrich (lag periods=2)")
        derived = next(c for c in check(
            requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h), "list channels",
        ).json() if c["is_derived"])
        expect(derived["is_active"] is False, "created inactive, as designed")

        # ---------------------------------------------------------------- 2
        print("\n[2] the dataset-level gate (the eye toggle) is real")
        config = {"channel_priors": {derived["id"]: {"include": True}}}
        _kpi, _media, controls, _dates, _names = asyncio.run(load_arrays(dataset_id, config))
        expect(
            "Search_lagged" not in controls,
            "inactive + include:true is still excluded",
            "the eye toggle would be a control that does nothing",
        )

        check(requests.patch(
            f"{BASE}/channels/{derived['id']}/active", params={"is_active": True}, headers=h,
        ), "activate the derived channel")

        # ---------------------------------------------------------------- 3
        print("\n[3] create a run with the payload the modal builds")
        run = check(requests.post(
            f"{BASE}/projects/{project_id}/runs",
            json={
                "name": "derived-control-verify",
                "dataset_id": dataset_id,
                "auto_fit": False,          # no HMC needed to prove the wiring
                "config": {
                    "profile": "default",
                    # Exactly what CreateRunModal emits for a ticked derived
                    # channel: `include` only. No adstock / saturation / ROI --
                    # a control has none of those.
                    "channel_priors": {derived["id"]: {"include": True}},
                },
            },
            headers=h,
        ), "create run (auto_fit=false)").json()
        run_id = run["id"]

        stored = check(
            requests.get(f"{BASE}/runs/{run_id}", headers=h), "read the run back",
        ).json()
        stored_config = stored.get("config") or {}
        stored_priors = stored_config.get("channel_priors") or {}
        expect(
            (stored_priors.get(derived["id"]) or {}).get("include") is True,
            "the API persisted include:true for the derived channel",
            f"stored channel_priors = {stored_priors}",
        )

        # ---------------------------------------------------------------- 4
        print("\n[4] the STORED config actually changes what gets fitted")
        # The step that matters. Not "my request was accepted" -- the config the
        # API kept, fed to the loader the background fitter really calls.
        kpi, media, controls, dates, names = asyncio.run(
            load_arrays(dataset_id, stored_config)
        )
        expect("Search_lagged" in controls, "the derived series is in control_data",
               f"controls = {sorted(controls)}")
        expect(derived["id"] not in media,
               "and NOT in the media tensor (no ROI, no response curve, no optimiser)")
        expect("Search_lagged" not in names,
               "and not in the channel-name map the ROI table is built from")

        if "Search_lagged" in controls:
            series = controls["Search_lagged"]
            src = media.get(source["id"])
            expect(len(series) == len(dates), "the control spans every period")
            expect(float(series[0]) == 0.0 and float(series[1]) == 0.0,
                   "lag(2) leaves the first two periods empty")
            if src is not None:
                shifted_ok = all(
                    abs(float(series[i + 2]) - float(src[i])) < 1e-4
                    for i in range(len(src) - 2)
                )
                expect(shifted_ok, "the values ARE the source shifted by two periods")
            expect(
                source["id"] in media,
                "the source channel is still modelled as media alongside it",
            )

        # ---------------------------------------------------------------- 5
        print("\n[5] unticking it removes it again")
        _kpi, _media, controls_off, _dates, _names = asyncio.run(
            load_arrays(dataset_id, {"channel_priors": {}})
        )
        expect("Search_lagged" not in controls_off,
               "an untouched config does not pull the derived channel in")

    finally:
        if dataset_id:
            requests.delete(f"{BASE}/datasets/{dataset_id}", headers=h)
        requests.delete(f"{BASE}/projects/{project_id}", headers=h)
        print("\n  cleaned up dataset + project")

    print("\n=== RESULT ===")
    if failures:
        print(f"{len(failures)} FAILED: " + "; ".join(failures))
        return 1
    print("PASS - ticking a derived channel changes the fit, not just the request body.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
