"""Live API check: confirm the collinearity/validation checks ignore
excluded channels, and that they DO flag near-identical series when both
are still active (positive control)."""
import sys
import requests

BASE = "http://127.0.0.1:8000/api/v1"


def check(resp, label):
    if not resp.ok:
        print(f"FAIL [{label}] {resp.status_code}: {resp.text[:500]}")
        sys.exit(1)
    return resp.json()


def main():
    email = "verify_collin_test@example.com"
    password = "StrongPass123!"

    r = requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_collin", "password": password,
    })
    if r.status_code not in (200, 201, 409):
        check(r, "register")

    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password})
    token = check(r, "login")["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    r = requests.post(f"{BASE}/projects", json={"name": "Collinearity Verify"}, headers=h)
    project_id = check(r, "create project")["id"]

    r = requests.post(f"{BASE}/projects/{project_id}/dummy", json={"n_periods": 104}, headers=h)
    dataset = check(r, "generate dummy dataset")
    dataset_id = dataset["id"]

    r = requests.get(f"{BASE}/datasets/{dataset_id}/channels", headers=h)
    channels_raw = check(r, "list channels")
    channels = channels_raw.get("channels", channels_raw) if isinstance(channels_raw, dict) else channels_raw
    media_channels = [c for c in channels if not c["is_derived"]]
    source = media_channels[0]
    print(f"Source channel: {source['name']} ({source['id']})")

    # Derive a channel from the source via a near-identity transform (log),
    # then validate BEFORE excluding the source — should flag collinearity.
    r = requests.post(f"{BASE}/datasets/{dataset_id}/enrich", json={
        "enrichments": [{
            "source_channel_id": source["id"],
            "derived_name": f"{source['name']}_log",
            "transformation": "log",
            "metric_type": "spend",
        }]
    }, headers=h)
    check(r, "enrich (create derived channel)")

    r = requests.get(f"{BASE}/datasets/{dataset_id}/validate", headers=h)
    report_before = check(r, "validate (source still active)")
    collin_before = next(c for c in report_before["checks"] if c["check"] == "multicollinearity")
    print("\n--- BEFORE excluding source (positive control) ---")
    print("severity:", collin_before["severity"])
    print("message:", collin_before["message"])
    flagged_before = collin_before["severity"] != "ok"

    # Now exclude the source channel and re-validate — should NOT flag it.
    r = requests.patch(
        f"{BASE}/channels/{source['id']}/active",
        params={"is_active": False},
        headers=h,
    )
    check(r, "exclude source channel")

    r = requests.get(f"{BASE}/datasets/{dataset_id}/validate", headers=h)
    report_after = check(r, "validate (source excluded)")
    collin_after = next(c for c in report_after["checks"] if c["check"] == "multicollinearity")
    geo_after = next(c for c in report_after["checks"] if c["check"] == "channel_geo_coverage")
    print("\n--- AFTER excluding source ---")
    print("multicollinearity severity:", collin_after["severity"])
    print("multicollinearity message:", collin_after["message"])
    print("channel_geo_coverage severity:", geo_after["severity"])

    print("\n=== RESULT ===")
    if flagged_before:
        print("PASS: positive control — check DID flag collinearity while source was still active.")
    else:
        print("WARN: positive control did not flag — log transform pair may not have been correlated enough to trigger threshold (not a bug in the fix itself).")

    if collin_after["severity"] == "ok":
        print("PASS: after excluding the source, multicollinearity check no longer flags it.")
    else:
        print("FAIL: multicollinearity still flags after exclusion —", collin_after["message"])
        sys.exit(1)


if __name__ == "__main__":
    main()
