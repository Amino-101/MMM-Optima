"""Live end-to-end check of the MMM run fixes against the real (installed)
Google Meridian backend: create a run with one channel set to include=false
and a non-default target_accept_prob/baseline_prior_std, poll until trained,
then confirm the excluded channel is genuinely absent from the results."""
import sys
import time
import requests

BASE = "http://127.0.0.1:8000/api/v1"


def check(resp, label):
    if not resp.ok:
        print(f"FAIL [{label}] {resp.status_code}: {resp.text[:800]}")
        sys.exit(1)
    print(f"OK   [{label}] {resp.status_code}")
    return resp


def main():
    email = "verify_run_fixes@example.com"
    password = "StrongPass123!"

    r = requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_run_fixes", "password": password,
    })
    if r.status_code not in (200, 201, 409):
        check(r, "register")

    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password})
    token = check(r, "login").json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    r = requests.post(f"{BASE}/projects", json={"name": "Run Fixes Verify"}, headers=h)
    project_id = check(r, "create project").json()["id"]

    r = requests.post(f"{BASE}/projects/{project_id}/dummy", json={"n_periods": 60}, headers=h)
    dataset = check(r, "generate dummy dataset").json()
    dataset_id = dataset["id"]

    r = requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h)
    channels = check(r, "list channels").json()
    channels = channels.get("channels", channels) if isinstance(channels, dict) else channels
    channels = [c for c in channels if not c["is_derived"]]
    excluded = channels[0]
    kept = [c["name"] for c in channels[1:]]
    print(f"Excluding channel: {excluded['name']} ({excluded['id']}); keeping: {kept}")

    config = {
        "profile": "quick",
        "mcmc": {
            "num_chains": 2, "num_samples": 300, "num_warmup": 150,
            "target_accept_prob": 0.92, "max_tree_depth": 10, "seed": 7,
        },
        "channel_priors": {
            excluded["id"]: {
                "adstock": {"alpha": 0.5, "max_lag": 8},
                "saturation": {"ec": 0.5, "slope": 1.0},
                "roi_prior_mean": 1.0, "roi_prior_std": 1.0,
                "include": False,
            }
        },
        "default_channel_prior": {
            "adstock": {"alpha": 0.4, "max_lag": 6},
            "saturation": {"ec": 0.5, "slope": 1.0},
            "roi_prior_mean": 1.0, "roi_prior_std": 1.0,
        },
        "baseline_prior_std": 0.05,   # tighter than the 0.10 default
        "trend_prior_std": 0.05,
    }

    r = requests.post(f"{BASE}/projects/{project_id}/runs", json={
        "name": "Fix verification run",
        "dataset_id": dataset_id,
        "auto_fit": True,
        "config": config,
    }, headers=h)
    run = check(r, "create run").json()
    run_id = run["id"]
    print(f"run_id={run_id}, initial status={run.get('status')}")

    # Poll until trained/failed (up to ~4 minutes for a 'quick' profile HMC fit)
    deadline = time.time() + 240
    status = None
    while time.time() < deadline:
        r = requests.get(f"{BASE}/runs/{run_id}", headers=h)
        run = check(r, "poll run status").json()
        status = run.get("status")
        print(f"  status={status}")
        if status in ("trained", "failed"):
            break
        time.sleep(10)

    if status != "trained":
        print(f"FAIL: run ended in status={status}")
        r = requests.get(f"{BASE}/runs/{run_id}", headers=h)
        print(r.json())
        sys.exit(1)

    r = requests.get(f"{BASE}/runs/{run_id}/results", headers=h)
    results = check(r, "get results").json()
    channel_roi = results.get("results", {}).get("channel_roi") or results.get("channel_roi") or []
    roi_ids = [c["channel_id"] for c in channel_roi]
    roi_names = [c["channel_name"] for c in channel_roi]
    print(f"channel_roi entries: {roi_names}")

    print("\n=== RESULT ===")
    ok = True
    if excluded["id"] in roi_ids or excluded["name"] in roi_names:
        print(f"FAIL: excluded channel '{excluded['name']}' still appears in channel_roi results")
        ok = False
    else:
        print(f"PASS: excluded channel '{excluded['name']}' correctly absent from trained results")

    if set(roi_names) != set(kept):
        print(f"WARN: kept channel set mismatch. Expected {kept}, got {roi_names}")
    else:
        print(f"PASS: all other channels ({kept}) present as expected")

    print(f"\nModel trained successfully end-to-end with target_accept_prob=0.92, "
          f"baseline_prior_std/trend_prior_std=0.05 via the real Meridian backend "
          f"(no errors from the new dual_averaging_kwargs / knot_values wiring).")

    if ok:
        print("\nOverall PASS.")

    # cleanup
    requests.delete(f"{BASE}/projects/{project_id}", headers=h)


if __name__ == "__main__":
    main()
