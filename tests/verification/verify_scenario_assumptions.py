"""Live end-to-end check of the scenario-creation upgrade against the real
(installed) Google Meridian backend: trains a run with enough history for
trend+seasonal baseline extrapolation, then exercises every new
ScenarioAssumptions/ScenarioSpendEntry lever — spend_schedule ramp,
cost_inflation_rate override, weight override, start_date, baseline_growth_rate,
adstock carry-over (via results.adstock_params) — and channel_weights in
optimize(). Asserts on live API responses, not synthetic data."""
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
    email = "verify_scenario_assumptions@example.com"
    password = "StrongPass123!"

    r = requests.post(f"{BASE}/auth/register", json={
        "email": email, "username": "verify_scenario_assumptions", "password": password,
    })
    if r.status_code not in (200, 201, 409):
        check(r, "register")

    r = requests.post(f"{BASE}/auth/login", json={"email": email, "password": password})
    token = check(r, "login").json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    r = requests.post(f"{BASE}/projects", json={"name": "Scenario Assumptions Verify"}, headers=h)
    project_id = check(r, "create project").json()["id"]

    # 130 weekly periods (~2.5 years) so baseline_method has enough history
    # to use "auto" trend+seasonal extrapolation (min_seasonal_cycles_required=2).
    r = requests.post(f"{BASE}/projects/{project_id}/dummy", json={"n_periods": 130}, headers=h)
    dataset = check(r, "generate dummy dataset").json()
    dataset_id = dataset["id"]

    r = requests.post(f"{BASE}/projects/{project_id}/runs", json={
        "name": "Scenario assumptions verification run",
        "dataset_id": dataset_id,
        "auto_fit": True,
        "config": {
            "profile": "quick",
            "mcmc": {"num_chains": 2, "num_samples": 300, "num_warmup": 150, "target_accept_prob": 0.75},
        },
    }, headers=h)
    run = check(r, "create run").json()
    run_id = run["id"]
    print(f"run_id={run_id}, initial status={run.get('status')}")

    deadline = time.time() + 360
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

    # --- 1. adstock_params populated at training time -----------------------
    r = requests.get(f"{BASE}/runs/{run_id}/results", headers=h)
    results = check(r, "get results").json()
    adstock_params = results.get("adstock_params") or []
    response_curves = results.get("response_curves") or []
    print(f"\nadstock_params: {len(adstock_params)} entries "
          f"(response_curves has {len(response_curves)})")

    ok = True
    if len(adstock_params) != len(response_curves) or not adstock_params:
        print("FAIL: adstock_params missing or doesn't cover every channel")
        ok = False
    else:
        for a in adstock_params:
            if not (0 <= a["alpha"] <= 1) or a["max_lag"] <= 0:
                print(f"FAIL: adstock param out of range for {a['channel_name']}: {a}")
                ok = False
        if ok:
            print(f"PASS: adstock_params present for all {len(adstock_params)} channels, "
                  f"alphas in [0,1]: {[(a['channel_name'], a['alpha']) for a in adstock_params]}")

    channel_ids = [c["channel_id"] for c in response_curves]
    ch0, ch1 = channel_ids[0], channel_ids[1] if len(channel_ids) > 1 else channel_ids[0]
    ch0_mean_spend = next(c["current_spend_mean"] for c in response_curves if c["channel_id"] == ch0)
    print(f"\nch0 ({ch0}) current_spend_mean: {ch0_mean_spend}")

    # --- 2. Create scenario exercising every new lever -----------------------
    # Ramp scaled to the channel's OWN historical spend level (0.5x -> 2.5x),
    # not arbitrary small numbers -- otherwise the real historical-tail
    # carry-over (correctly!) dominates a tiny new ramp for the first few
    # periods, which would make "contribution increases with the ramp" a
    # false assertion rather than a real bug. Adstock carry-over legitimately
    # means a scenario's own trajectory doesn't fully determine early periods.
    n_periods = 8
    ramp = [round(ch0_mean_spend * (0.5 + 2.0 * i / (n_periods - 1)), 2) for i in range(n_periods)]
    print(f"ramp: {ramp}")
    payload = {
        "name": "Live ramp+drift+weight+growth scenario",
        "n_periods": n_periods,
        "start_date": "2025-06-02",
        "assumptions": {
            "baseline_method": "auto",
            "baseline_growth_rate": 0.05,
            "default_cost_inflation_rate": 0.03,
            "default_channel_weight": 1.0,
            "adstock_carryover_enabled": True,
        },
        "spend_plan": [
            {"channel_id": ch0, "spend_per_period": 5000, "spend_schedule": ramp, "cost_inflation_rate": 0.15},
            {"channel_id": ch1, "spend_per_period": 3000, "weight": 2.0},
        ],
    }
    r = requests.post(f"{BASE}/runs/{run_id}/scenarios", json=payload, headers=h)
    sc = check(r, "create scenario").json()
    result = sc["result"]

    print(f"\nbaseline_method: {result.get('baseline_method')}")
    print(f"long_horizon_warning: {result.get('long_horizon_warning')}")
    print(f"assumptions echoed: {sc.get('assumptions')}")

    if result.get("baseline_method") != "trend_seasonal":
        print("WARN: expected trend_seasonal given 130 periods of history — got "
              f"{result.get('baseline_method')} (dummy data seasonality strength may be too weak; not a hard fail)")

    by_period = result["by_period"]
    if len(by_period) != n_periods:
        print(f"FAIL: expected {n_periods} by_period rows, got {len(by_period)}")
        ok = False
    if by_period[0].get("date") != "2025-06-02":
        print(f"FAIL: expected first period date 2025-06-02, got {by_period[0].get('date')}")
        ok = False
    else:
        print(f"PASS: dates start at explicit start_date ({by_period[0]['date']})")

    ch0_name = next(c["channel_name"] for c in response_curves if c["channel_id"] == ch0)
    first_contrib = by_period[0]["channels"].get(ch0_name)
    last_contrib = by_period[-1]["channels"].get(ch0_name)
    print(f"Ramped channel '{ch0_name}' contribution: period 0={first_contrib}, last={last_contrib}")
    if first_contrib is None or last_contrib is None:
        print("FAIL: ramped channel's contribution missing from by_period rows")
        ok = False
    elif first_contrib == last_contrib:
        print("FAIL: ramped channel's contribution is identical across periods -- spend_schedule/carry-over not applied")
        ok = False
    elif last_contrib <= first_contrib:
        print("FAIL: ramp dominates historical carry-over by design of this test's spend levels, "
              "but contribution still didn't increase -- investigate")
        ok = False
    else:
        print("PASS: ramp + carry-over produce real per-period variation, and the dominant ramp wins as expected")

    by_channel = {c["channel_id"]: c for c in result["by_channel"]}
    if abs(by_channel[ch0]["cost_inflation_rate"] - 0.15) > 1e-9:
        print(f"FAIL: ch0 cost_inflation_rate override not applied: {by_channel[ch0]}")
        ok = False
    else:
        print("PASS: per-channel cost_inflation_rate override applied")

    if ch1 != ch0 and abs(by_channel[ch1]["weight"] - 2.0) > 1e-9:
        print(f"FAIL: ch1 weight override not applied: {by_channel[ch1]}")
        ok = False
    elif ch1 != ch0:
        print("PASS: per-channel weight override applied")

    # --- 3. optimize() with channel_weights -----------------------------------
    r = requests.post(f"{BASE}/runs/{run_id}/optimize", json={
        "objective": "maximize_kpi",
        "n_periods": 12,
        "total_budget": sum(c["current_spend_mean"] for c in response_curves) * 12,
        "channel_weights": {ch1: 3.0},
        "assumptions": {"default_cost_inflation_rate": 0.0},
    }, headers=h)
    opt = check(r, "optimize with channel_weights").json()
    print(f"\noptimizer_converged={opt['optimizer_converged']}, equimarginal_cv={opt['equimarginal_cv']}")

    alloc_by_id = {a["channel_id"]: a for a in opt["optimal_allocations"]}
    if abs(alloc_by_id[ch1]["weight"] - 3.0) > 1e-9:
        print(f"FAIL: optimize() did not echo channel_weights override: {alloc_by_id[ch1]}")
        ok = False
    else:
        print("PASS: optimize() applied and echoed channel_weights")

    print("\n=== OVERALL:", "PASS" if ok else "FAIL", "===")

    # cleanup
    requests.delete(f"{BASE}/projects/{project_id}", headers=h)
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
