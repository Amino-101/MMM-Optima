"""Live end-to-end model download, over the REAL Meridian path.

This is the check the pytest suite structurally cannot do. Every integration
test runs under `force_bayesian_backend`, which pins the MAP+Laplace runner — so
`TestDownload` exercised the `.joblib` writer and passed for months while the
Meridian writer raised ImportError on every single save:

    from meridian.schema.serde.meridian_serde import save_meridian
    ImportError: Schema dependencies not found.

Saving is non-fatal by design, so the run still finished as TRAINED with
`model_file_path = None`, the download 404'd, and the frontend swallowed it.
A green suite, a broken feature, and nothing pointing at the gap.

So this trains a real run through the live API and downloads the bytes.

Run: PYTHONPATH=. .venv/Scripts/python tests/verification/verify_model_download.py
"""
import sys
import time

import requests

BASE = "http://127.0.0.1:8000/api/v1"
FIT_TIMEOUT_S = 900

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
    email, password = "verify_download@example.com", "StrongPass123!"
    requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_download", "password": password,
    })
    token = check(
        requests.post(f"{BASE}/auth/login", json={"email": email, "password": password}),
        "login",
    ).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    project_id = check(
        requests.post(f"{BASE}/projects", json={"name": "Download Verify"}, headers=h),
        "create project",
    ).json()["id"]
    dataset_id = None

    try:
        dataset_id = check(
            requests.post(f"{BASE}/projects/{project_id}/dummy",
                          json={"n_periods": 40}, headers=h),
            "generate dataset",
        ).json()["id"]

        # ---------------------------------------------------------------- 1
        print("\n[1] an untrained run offers nothing to download")
        run_id = check(requests.post(
            f"{BASE}/projects/{project_id}/runs",
            json={
                "name": "download-verify", "dataset_id": dataset_id, "auto_fit": False,
                # The smallest sampler the schema allows (num_samples >= 100,
                # num_warmup >= 50). Still the real Meridian HMC path — the
                # point is which writer runs, not the quality of the posterior.
                "config": {"mcmc": {"num_chains": 1, "num_samples": 100, "num_warmup": 50}},
            },
            headers=h,
        ), "create run (auto_fit=false)").json()["id"]

        r = requests.get(f"{BASE}/runs/{run_id}/download", headers=h)
        expect(r.status_code == 404, "untrained run 404s", str(r.status_code))
        expect(bool((r.json() or {}).get("detail")),
               "and the 404 carries a detail message the UI can show")

        # ---------------------------------------------------------------- 2
        print(f"\n[2] train it for real (Meridian HMC; up to {FIT_TIMEOUT_S}s)")
        check(requests.post(f"{BASE}/runs/{run_id}/fit", headers=h), "start fitting")

        deadline = time.time() + FIT_TIMEOUT_S
        status = "pending"
        while time.time() < deadline:
            time.sleep(10)
            doc = check(requests.get(f"{BASE}/runs/{run_id}", headers=h), "poll").json()
            status = doc.get("status")
            if status in ("trained", "failed"):
                break
            print(f"       … {status}", flush=True)

        expect(status == "trained", "the run trained", f"status={status}")
        if status != "trained":
            return 1

        # ---------------------------------------------------------------- 3
        print("\n[3] the trained run has a model file")
        doc = check(requests.get(f"{BASE}/runs/{run_id}", headers=h), "read run").json()
        # `model_save_error` is the field that would have made the original bug
        # visible instead of silent.
        expect(not doc.get("model_save_error"),
               "no save error recorded", str(doc.get("model_save_error")))

        # ---------------------------------------------------------------- 4
        print("\n[4] download it")
        r = requests.get(f"{BASE}/runs/{run_id}/download", headers=h)
        expect(r.status_code == 200, "download returns 200",
               f"{r.status_code} {r.text[:300]}")
        if r.status_code == 200:
            cd = r.headers.get("content-disposition", "")
            expect(r.headers.get("content-type") == "application/octet-stream",
                   "content-type is octet-stream", r.headers.get("content-type", ""))
            expect("attachment" in cd, "served as an attachment", cd)
            expect(run_id in cd, "filename carries the run id", cd)
            ext = next((e for e in (".binpb", ".pkl", ".joblib") if e in cd), None)
            expect(ext is not None, "filename has a known extension", cd)
            expect(len(r.content) > 0, f"body is non-empty ({len(r.content)} bytes)")
            print(f"       downloaded {len(r.content)} bytes as {ext}")

        # ---------------------------------------------------------------- 5
        print("\n[5] someone else cannot download it")
        other = "verify_download_other@example.com"
        requests.post(f"{BASE}/auth/register", json={
            "email": other, "username": "verify_dl_other", "password": password,
        })
        otok = requests.post(
            f"{BASE}/auth/login", json={"email": other, "password": password},
        ).json()["access_token"]
        r = requests.get(
            f"{BASE}/runs/{run_id}/download",
            headers={"Authorization": f"Bearer {otok}"},
        )
        expect(r.status_code == 404, "another user gets 404", str(r.status_code))

    finally:
        if dataset_id:
            requests.delete(f"{BASE}/datasets/{dataset_id}", headers=h)
        requests.delete(f"{BASE}/projects/{project_id}", headers=h)
        print("\n  cleaned up dataset + project")

    print("\n=== RESULT ===")
    if failures:
        print(f"{len(failures)} FAILED:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASS - a real Meridian run saves a model file and downloads it end to end.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
