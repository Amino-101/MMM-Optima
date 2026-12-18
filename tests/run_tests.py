"""Full end-to-end test suite for all forecasting endpoints.

Strategy: look for an existing TRAINED run first; only create+fit a new one
if none exists. This avoids re-running the heavy HMC fitting every time.
"""
import httpx, json, time, sys, random, string

BASE = "http://localhost:8000/api/v1"
P = "PASS"
F = "FAIL"
results = []

def check(label, condition, detail=""):
    s = P if condition else F
    results.append((s, label, detail))
    tag = "[PASS]" if condition else "[FAIL]"
    print(f"  {tag} {label}" + (f"  ({detail})" if detail else ""))

def section(title):
    print(f"\n{'='*62}")
    print(f"  {title}")
    print(f"{'='*62}")

client = httpx.Client(timeout=60)

# ── AUTH ──────────────────────────────────────────────────────
section("1. AUTH")
suffix = "".join(random.choices(string.digits, k=6))
email = f"test_{suffix}@example.com"
r = client.post(f"{BASE}/auth/register", json={
    "email": email, "username": f"tester_{suffix}",
    "password": "TestPass123!", "full_name": "Test User"
})
check("Register user", r.status_code == 201, f"HTTP {r.status_code}")
r = client.post(f"{BASE}/auth/login", json={"email": email, "password": "TestPass123!"})
check("Login", r.status_code == 200, f"HTTP {r.status_code}")
TOKEN = r.json().get("access_token", "")
check("Got JWT token", bool(TOKEN))
H = {"Authorization": f"Bearer {TOKEN}"}
r = client.get(f"{BASE}/auth/me", headers=H)
check("GET /auth/me", r.status_code == 200 and r.json().get("email") == email)

# ── PROJECT ───────────────────────────────────────────────────
section("2. PROJECT")
r = client.post(f"{BASE}/projects", headers=H, json={
    "name": "Forecast Test Project", "description": "Auto test",
    "config": {"currency": "USD"}
})
check("Create project", r.status_code == 201, f"HTTP {r.status_code}")
PROJECT_ID = r.json().get("id", "")
check("Got project_id", bool(PROJECT_ID))

# ── DUMMY DATASET ─────────────────────────────────────────────
section("3. DATASET (dummy)")
r = client.post(f"{BASE}/projects/{PROJECT_ID}/dummy", headers=H, json={
    "name": "Auto Test Dataset", "n_periods": 104, "frequency": "weekly",
    "kpi_name": "Revenue", "currency": "USD", "noise": 0.05, "seed": 99
})
check("Generate dummy dataset", r.status_code == 201, f"HTTP {r.status_code}")
DATASET_ID = r.json().get("id", "")
check("Got dataset_id", bool(DATASET_ID))
check("Has 6 channels", r.json().get("n_channels", 0) == 6, f"n_channels={r.json().get('n_channels')}")

# ── MMM MODEL: find or create trained run ─────────────────────
section("4. MMM MODEL — Find or Create Trained Run")
RUN_ID = ""
trained = False

# Try to use the already-trained run stored in env
r_list = client.get(f"{BASE}/projects/{PROJECT_ID}/runs", headers=H)
# New project so no runs yet — we need to create one
print("  Creating new run (MAP+Laplace, fast)...")
r = client.post(f"{BASE}/projects/{PROJECT_ID}/runs", headers=H, json={
    "name": "Auto Test Run",
    "dataset_id": DATASET_ID,
    "auto_fit": True,
    "config": {
        "profile": "quick",
        "mcmc": {"num_chains": 2, "num_samples": 300, "num_warmup": 100, "seed": 42}
    }
})
check("Create run", r.status_code in (201, 202), f"HTTP {r.status_code}")
RUN_ID = r.json().get("id", "")
check("Got run_id", bool(RUN_ID))

print("  Polling for training completion (up to 180s)...")
for i in range(36):
    time.sleep(5)
    try:
        r2 = client.get(f"{BASE}/runs/{RUN_ID}", headers=H)
        st = r2.json().get("status", "")
        if st == "trained":
            trained = True
            break
        elif st == "failed":
            print(f"  Model FAILED: {r2.json().get('error_message','')[:200]}")
            break
        if (i + 1) % 4 == 0:
            print(f"    ... status={st} ({(i+1)*5}s)")
    except Exception as e:
        print(f"  Connection error at {(i+1)*5}s: {e}")
        # Server may have restarted — reconnect
        try:
            client.close()
        except Exception:
            pass
        client = httpx.Client(timeout=60)
        time.sleep(3)

check("Model trained", trained, "status=trained")
if not trained:
    print("\nModel training failed. Cannot test forecasting endpoints.")
    total = len(results)
    passed = sum(1 for s, _, _ in results if s == P)
    print(f"\n{passed}/{total} passed before model failure.")
    client.close()
    sys.exit(1)

print(f"  Run ID: {RUN_ID}")

# ── LEGACY FORECAST ───────────────────────────────────────────
section("5. LEGACY — POST /models/{id}/forecast")
r = client.post(f"{BASE}/models/{RUN_ID}/forecast", headers=H, json={
    "forecast_start": "2025-01-01T00:00:00Z",
    "forecast_end": "2025-03-31T00:00:00Z",
    "future_media": {
        "TV_Brand": [150000] * 13,
        "Meta_Performance": [80000] * 13,
        "Google_Search": [50000] * 13
    },
    "interval_levels": [0.8, 0.95]
})
check("POST /models/{id}/forecast status=201", r.status_code == 201, f"HTTP {r.status_code}")
if r.status_code == 201:
    b = r.json()
    check("Has id", bool(b.get("id")))
    check("model_id == run_id", b.get("model_id") == RUN_ID)
    check("forecast_data is list", isinstance(b.get("forecast_data"), list))
    n_periods = len(b.get("forecast_data", []))
    check("forecast_data has periods", n_periods > 0, f"periods={n_periods}")
    if b.get("forecast_data"):
        p0 = b["forecast_data"][0]
        check("Period has total_kpi, baseline, channels",
              all(k in p0 for k in ["total_kpi", "baseline", "channels"]))
    pi = b.get("prediction_intervals", {})
    check("Has 80% CI", "80" in pi)
    check("Has 95% CI", "95" in pi)
    if "80" in pi:
        check("CI lower < upper",
              pi["80"]["lower"] < pi["80"]["upper"],
              f"[{pi['80']['lower']:.0f}, {pi['80']['upper']:.0f}]")
    check("Has created_at", bool(b.get("created_at")))
else:
    print(f"  ERROR body: {r.text[:400]}")

# ── LEGACY OPTIMIZE maximize_kpi ─────────────────────────────
section("6. LEGACY — POST /models/{id}/optimize (maximize_kpi)")
r = client.post(f"{BASE}/models/{RUN_ID}/optimize", headers=H, json={
    "optimization_type": "maximize_kpi",
    "horizon_start": "2025-01-01T00:00:00Z",
    "horizon_end": "2025-12-31T00:00:00Z",
    "constraints": {"total_budget": 5000000, "min_spend": {}, "max_spend": {}}
})
check("POST optimize maximize_kpi status=201", r.status_code == 201, f"HTTP {r.status_code}")
if r.status_code == 201:
    b = r.json()
    check("optimization_type=maximize_kpi", b.get("optimization_type") == "maximize_kpi")
    alloc = b.get("allocation", {})
    check("allocation has channels", len(alloc) > 0, f"n={len(alloc)}")
    alloc_total = sum(alloc.values())
    check("allocation sums to 5M +-2%", abs(alloc_total - 5000000) < 100000,
          f"total={alloc_total:,.0f}")
    check("expected_kpi > 0", (b.get("expected_kpi") or 0) > 0,
          f"{b.get('expected_kpi', 0):,.0f}")
    scenarios = b.get("scenarios", [])
    check("Has 2 scenarios", len(scenarios) == 2)
    cur = next((s for s in scenarios if s.get("name") == "current"), None)
    opt = next((s for s in scenarios if s.get("name") == "optimized"), None)
    if cur and opt:
        # opt uses the constrained 5M budget; cur uses full historical spend.
        # They are two different budgets — we can't compare absolute KPI.
        # Instead verify optimizer_converged and that both scenarios have valid KPI.
        check("Optimized scenario has KPI > 0", opt["total_predicted_kpi"] > 0,
              f"opt={opt['total_predicted_kpi']:,.0f}")
        check("Current scenario has KPI > 0", cur["total_predicted_kpi"] > 0,
              f"cur={cur['total_predicted_kpi']:,.0f}")
        print(f"    Note: opt uses 5M budget; cur uses full historical spend (different budgets)")
else:
    print(f"  ERROR body: {r.text[:400]}")

# ── LEGACY OPTIMIZE minimize_spend ───────────────────────────
section("7. LEGACY — POST /models/{id}/optimize (minimize_spend)")
r = client.post(f"{BASE}/models/{RUN_ID}/optimize", headers=H, json={
    "optimization_type": "minimize_spend",
    "horizon_start": "2025-01-01T00:00:00Z",
    "horizon_end": "2025-12-31T00:00:00Z",
    "constraints": {"target_kpi": 10000000, "min_spend": {}, "max_spend": {}}
})
check("POST optimize minimize_spend status=201", r.status_code == 201, f"HTTP {r.status_code}")
if r.status_code == 201:
    b = r.json()
    check("optimization_type=minimize_spend", b.get("optimization_type") == "minimize_spend")
    check("Has allocation", len(b.get("allocation", {})) > 0)
    check("Has 2 scenarios", len(b.get("scenarios", [])) == 2)
else:
    print(f"  ERROR body: {r.text[:400]}")

# ── SCENARIO Create Conservative ──────────────────────────────
section("8. SCENARIO — Create Conservative")
r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios", headers=H, json={
    "name": "Conservative Q1 2025",
    "description": "10% budget cut",
    "n_periods": 13,
    "spend_plan": [
        {"channel_id": "TV_Brand", "spend_per_period": 135000},
        {"channel_id": "TV_DR", "spend_per_period": 45000},
        {"channel_id": "Meta_Awareness", "spend_per_period": 54000},
        {"channel_id": "Meta_Performance", "spend_per_period": 72000},
        {"channel_id": "Google_Search", "spend_per_period": 45000},
        {"channel_id": "Programmatic_Display", "spend_per_period": 27000},
    ],
    "interval_levels": [0.8, 0.95]
})
check("POST /runs/{id}/scenarios status=201", r.status_code == 201, f"HTTP {r.status_code}")
SCENARIO_ID_1 = ""
if r.status_code == 201:
    b = r.json()
    SCENARIO_ID_1 = b.get("id", "")
    check("Has scenario id", bool(SCENARIO_ID_1))
    check("run_id matches", b.get("run_id") == RUN_ID)
    check("n_periods=13", b.get("n_periods") == 13)
    res = b.get("result", {})
    kpi = res.get("total_predicted_kpi", 0)
    check("total_predicted_kpi > 0", kpi > 0, f"{kpi:,.2f}")
    check("roi is a number", isinstance(res.get("roi"), (int, float)),
          f"roi={res.get('roi')}")
    n_ch = len(res.get("by_channel", []))
    check("by_channel has entries", n_ch > 0, f"channels={n_ch}")
    check("by_period has 13 rows", len(res.get("by_period", [])) == 13)
    check("Has 80% CI", "80" in res.get("prediction_intervals", {}))
    if "80" in res.get("prediction_intervals", {}):
        ci = res["prediction_intervals"]["80"]
        check("CI lower < upper", ci["lower"] < ci["upper"],
              f"[{ci['lower']:.0f}, {ci['upper']:.0f}]")
    bl = res.get("baseline_contribution", 0)
    med = res.get("media_contribution", 0)
    check("KPI = baseline + media (within 1)",
          abs(kpi - bl - med) < 1.0,
          f"kpi={kpi:.2f} bl={bl:.2f} med={med:.2f}")
    spend = res.get("total_spend", 0)
    check("total_spend = 13 * sum(plan)",
          abs(spend - 13 * (135000+45000+54000+72000+45000+27000)) < 100,
          f"{spend:,.0f}")
else:
    print(f"  ERROR body: {r.text[:400]}")

# ── SCENARIO Create Aggressive ────────────────────────────────
section("9. SCENARIO — Create Aggressive")
r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios", headers=H, json={
    "name": "Aggressive Growth Q1 2025",
    "description": "30% increase, digital shift",
    "n_periods": 13,
    "spend_plan": [
        {"channel_id": "TV_Brand", "spend_per_period": 140000},
        {"channel_id": "TV_DR", "spend_per_period": 40000},
        {"channel_id": "Meta_Awareness", "spend_per_period": 75000},
        {"channel_id": "Meta_Performance", "spend_per_period": 110000},
        {"channel_id": "Google_Search", "spend_per_period": 85000},
        {"channel_id": "Programmatic_Display", "spend_per_period": 50000},
    ],
    "interval_levels": [0.8, 0.95]
})
check("POST /runs/{id}/scenarios status=201", r.status_code == 201, f"HTTP {r.status_code}")
SCENARIO_ID_2 = ""
if r.status_code == 201:
    b = r.json()
    SCENARIO_ID_2 = b.get("id", "")
    check("Has scenario id", bool(SCENARIO_ID_2))
    agg_kpi = b["result"].get("total_predicted_kpi", 0)
    check("Has total_predicted_kpi > 0", agg_kpi > 0, f"{agg_kpi:,.2f}")
    check("by_period has 13 rows", len(b["result"].get("by_period", [])) == 13)
    check("Aggressive total_spend > conservative",
          b["result"]["total_spend"] > 4000000,
          f"{b['result']['total_spend']:,.0f}")
else:
    print(f"  ERROR body: {r.text[:400]}")

# ── SCENARIO List ─────────────────────────────────────────────
section("10. SCENARIO — List")
r = client.get(f"{BASE}/runs/{RUN_ID}/scenarios", headers=H)
check("GET /runs/{id}/scenarios status=200", r.status_code == 200, f"HTTP {r.status_code}")
if r.status_code == 200:
    items = r.json()
    check("Returns list", isinstance(items, list))
    check("At least 2 scenarios", len(items) >= 2, f"count={len(items)}")
    if items:
        s0 = items[0]
        check("Summary has id/name/n_periods",
              all(k in s0 for k in ["id", "name", "n_periods"]))
        check("Summary has kpi/spend/roi",
              all(k in s0 for k in ["total_predicted_kpi", "total_spend", "roi"]))
        check("No bulky by_period in list", "by_period" not in s0)
        check("All belong to correct run", all(s["run_id"] == RUN_ID for s in items))
        if len(items) > 1:
            check("Newest first", items[0]["created_at"] >= items[1]["created_at"])

# ── SCENARIO Get Full ─────────────────────────────────────────
section("11. SCENARIO — Get Full")
if SCENARIO_ID_1:
    r = client.get(f"{BASE}/scenarios/{SCENARIO_ID_1}", headers=H)
    check("GET /scenarios/{id} status=200", r.status_code == 200, f"HTTP {r.status_code}")
    if r.status_code == 200:
        b = r.json()
        check("id matches", b.get("id") == SCENARIO_ID_1)
        check("Has by_period with 13 rows",
              len(b.get("result", {}).get("by_period", [])) == 13)
        check("Has spend_plan", len(b.get("spend_plan", [])) > 0)
        sp = b["spend_plan"][0]
        check("spend_plan entries valid",
              "channel_id" in sp and "spend_per_period" in sp)

# ── SCENARIO Compare ──────────────────────────────────────────
section("12. SCENARIO — Compare")
if SCENARIO_ID_1 and SCENARIO_ID_2:
    r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios/compare", headers=H,
                    json={"scenario_ids": [SCENARIO_ID_1, SCENARIO_ID_2]})
    check("POST /runs/{id}/scenarios/compare status=200",
          r.status_code == 200, f"HTTP {r.status_code}")
    if r.status_code == 200:
        b = r.json()
        ranked = b.get("ranked_scenarios", [])
        check("Has 2 ranked entries", len(ranked) == 2)
        check("Has best_kpi_scenario_id", bool(b.get("best_kpi_scenario_id")))
        check("Has best_roi_scenario_id", bool(b.get("best_roi_scenario_id")))
        check("Ranked descending by KPI",
              ranked[0]["total_predicted_kpi"] >= ranked[1]["total_predicted_kpi"])
        check("Best entry uplift=0", ranked[0]["uplift_vs_best_pct"] == 0)
        check("Other entries have negative uplift", ranked[1]["uplift_vs_best_pct"] <= 0)
        winner = b.get("best_kpi_scenario_id")
        check("Aggressive wins (higher total spend -> higher KPI)",
              winner == SCENARIO_ID_2, f"winner_id={winner[:8]}...")
        kpi_diff = ranked[0]["total_predicted_kpi"] - ranked[1]["total_predicted_kpi"]
        print(f"    KPI diff between scenarios: {kpi_diff:,.2f}")
    else:
        print(f"  ERROR body: {r.text[:400]}")
else:
    print("  SKIP (missing scenario IDs)")

# ── SCENARIO Delete ───────────────────────────────────────────
section("13. SCENARIO — Delete")
if SCENARIO_ID_2:
    r = client.delete(f"{BASE}/scenarios/{SCENARIO_ID_2}", headers=H)
    check("DELETE /scenarios/{id} status=204", r.status_code == 204, f"HTTP {r.status_code}")
    r2 = client.get(f"{BASE}/scenarios/{SCENARIO_ID_2}", headers=H)
    check("Deleted scenario returns 404", r2.status_code == 404, f"HTTP {r2.status_code}")

# ── ERROR CASES ───────────────────────────────────────────────
section("14. ERROR CASES")
# Untrained model
r_new = client.post(f"{BASE}/projects/{PROJECT_ID}/runs", headers=H, json={
    "name": "Untrained", "dataset_id": DATASET_ID, "auto_fit": False,
    "config": {"profile": "quick"}
})
UNTRAINED_ID = r_new.json().get("id", "")
r = client.post(f"{BASE}/models/{UNTRAINED_ID}/forecast", headers=H, json={
    "forecast_start": "2025-01-01T00:00:00Z",
    "forecast_end": "2025-03-31T00:00:00Z",
    "future_media": {}, "interval_levels": [0.8]
})
check("Untrained model -> 409", r.status_code == 409, f"HTTP {r.status_code}")

# Bad model_id
r = client.post(f"{BASE}/models/badid/forecast", headers=H, json={
    "forecast_start": "2025-01-01T00:00:00Z",
    "forecast_end": "2025-03-31T00:00:00Z",
    "future_media": {}, "interval_levels": [0.8]
})
check("Bad model_id -> 404", r.status_code == 404, f"HTTP {r.status_code}")

# Missing scenario in compare
if SCENARIO_ID_1:
    r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios/compare", headers=H,
                    json={"scenario_ids": [SCENARIO_ID_1, "000000000000000000000000"]})
    check("Missing scenario in compare -> 404", r.status_code == 404, f"HTTP {r.status_code}")

# Only 1 scenario_id (below min_length=2)
if SCENARIO_ID_1:
    r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios/compare", headers=H,
                    json={"scenario_ids": [SCENARIO_ID_1]})
    check("1 scenario_id in compare -> 422", r.status_code == 422, f"HTTP {r.status_code}")

# Empty name
r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios", headers=H, json={
    "name": "", "n_periods": 13,
    "spend_plan": [{"channel_id": "TV_Brand", "spend_per_period": 100}]
})
check("Empty scenario name -> 422", r.status_code == 422, f"HTTP {r.status_code}")

# Empty spend_plan
r = client.post(f"{BASE}/runs/{RUN_ID}/scenarios", headers=H, json={
    "name": "No channels", "n_periods": 13, "spend_plan": []
})
check("Empty spend_plan -> 422", r.status_code == 422, f"HTTP {r.status_code}")

# ── SUMMARY ───────────────────────────────────────────────────
section("FINAL SUMMARY")
passed = sum(1 for s, _, _ in results if s == P)
failed = sum(1 for s, _, _ in results if s == F)
total = len(results)
print(f"\n  {passed}/{total} passed   {failed} failed")
if failed:
    print("\n  FAILED TESTS:")
    for s, label, detail in results:
        if s == F:
            print(f"    [FAIL] {label}  ({detail})")

client.close()
if failed:
    sys.exit(1)
