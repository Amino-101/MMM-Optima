"""Integration tests for scenario creation, optimization, comparison, and
export -- the forecasting module built/upgraded this session."""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


def _first_two_channel_ids(trained_run: dict) -> list[str]:
    return [c["channel_id"] for c in trained_run["response_curves"]][:2]


class TestCreateScenario:
    async def test_flat_spend_plan_totals_are_internally_consistent(self, client, auth_headers, trained_run):
        # Channels omitted from spend_plan default to their historical mean
        # spend (ScenarioEngine._resolve_spend) -- specify every channel so
        # total_spend is fully determined by this request, not by history.
        channel_ids = [c["channel_id"] for c in trained_run["response_curves"]]
        per_channel_spend = 1000.0
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={
                "name": "Flat scenario", "n_periods": 6,
                "spend_plan": [{"channel_id": cid, "spend_per_period": per_channel_spend} for cid in channel_ids],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        result = body["result"]
        assert result["total_spend"] == pytest.approx(per_channel_spend * len(channel_ids) * 6)
        assert len(result["by_period"]) == 6
        assert result["baseline_method"] in ("flat", "trend_seasonal")
        assert isinstance(body["assumptions"], dict)  # echoed back, scenario-scoped

    async def test_channels_omitted_from_spend_plan_default_to_historical_mean(self, client, auth_headers, trained_run):
        ch1, ch2 = _first_two_channel_ids(trained_run)
        current_by_id = {c["channel_id"]: c["current_spend_mean"] for c in trained_run["response_curves"]}
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={"name": "Partial plan", "n_periods": 1, "spend_plan": [{"channel_id": ch1, "spend_per_period": 0}]},
            headers=auth_headers,
        )
        by_channel = {c["channel_id"]: c for c in resp.json()["result"]["by_channel"]}
        # ch1 was pinned to 0; ch2 (and every other omitted channel) should
        # continue at its historical mean, not silently drop to zero.
        assert by_channel[ch1]["spend_per_period"] == pytest.approx(0.0)
        assert by_channel[ch2]["spend_per_period"] == pytest.approx(current_by_id[ch2], rel=1e-3)

    async def test_assumptions_are_persisted_and_returned_on_get(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={
                "name": "Assumptions scenario", "n_periods": 4,
                "assumptions": {"baseline_growth_rate": 0.07, "default_cost_inflation_rate": 0.02},
                "spend_plan": [{"channel_id": ch1, "spend_per_period": 4000}],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        scenario_id = resp.json()["id"]
        assert resp.json()["assumptions"]["baseline_growth_rate"] == pytest.approx(0.07)

        resp = await client.get(f"/scenarios/{scenario_id}", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["assumptions"]["default_cost_inflation_rate"] == pytest.approx(0.02)

    async def test_spend_schedule_ramp_produces_varying_contribution(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        n = 6
        ramp = [1000, 2000, 3000, 4000, 5000, 6000]
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={
                "name": "Ramp scenario", "n_periods": n,
                "spend_plan": [{"channel_id": ch1, "spend_per_period": 3500, "spend_schedule": ramp}],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 201, resp.text
        by_period = resp.json()["result"]["by_period"]
        ch1_name = trained_run["response_curves"][0]["channel_name"] if trained_run["response_curves"][0]["channel_id"] == ch1 else trained_run["response_curves"][1]["channel_name"]
        contribs = [row["channels"][ch1_name] for row in by_period]
        assert len(set(contribs)) > 1  # not a flat repeat

    async def test_spend_schedule_length_mismatch_rejected(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={
                "name": "Bad ramp", "n_periods": 6,
                "spend_plan": [{"channel_id": ch1, "spend_per_period": 1000, "spend_schedule": [1, 2, 3]}],
            },
            headers=auth_headers,
        )
        assert resp.status_code == 422

    async def test_explicit_start_date_drives_by_period_dates(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={
                "name": "Dated scenario", "n_periods": 3, "start_date": "2025-01-06",
                "spend_plan": [{"channel_id": ch1, "spend_per_period": 1000}],
            },
            headers=auth_headers,
        )
        by_period = resp.json()["result"]["by_period"]
        assert by_period[0]["date"] == "2025-01-06"
        assert by_period[1]["date"] == "2025-01-13"  # weekly dataset -> +7 days

    async def test_scenario_creation_requires_a_trained_run(self, client, auth_headers, project, dataset):
        resp = await client.post(
            f"/projects/{project['id']}/runs",
            json={"name": "Untrained", "dataset_id": dataset["id"], "auto_fit": False},
            headers=auth_headers,
        )
        run_id = resp.json()["id"]
        resp = await client.post(
            f"/runs/{run_id}/scenarios",
            json={"name": "Should fail", "n_periods": 4, "spend_plan": [{"channel_id": "x", "spend_per_period": 100}]},
            headers=auth_headers,
        )
        assert resp.status_code == 409


class TestListGetDelete:
    async def test_list_scenarios_for_a_run(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        for name in ("A", "B"):
            await client.post(
                f"/runs/{trained_run['id']}/scenarios",
                json={"name": name, "n_periods": 4, "spend_plan": [{"channel_id": ch1, "spend_per_period": 1000}]},
                headers=auth_headers,
            )
        resp = await client.get(f"/runs/{trained_run['id']}/scenarios", headers=auth_headers)
        assert resp.status_code == 200
        names = {s["name"] for s in resp.json()}
        assert {"A", "B"}.issubset(names)

    async def test_delete_then_get_404s(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={"name": "To delete", "n_periods": 4, "spend_plan": [{"channel_id": ch1, "spend_per_period": 1000}]},
            headers=auth_headers,
        )
        scenario_id = resp.json()["id"]
        resp = await client.delete(f"/scenarios/{scenario_id}", headers=auth_headers)
        assert resp.status_code == 204
        resp = await client.get(f"/scenarios/{scenario_id}", headers=auth_headers)
        assert resp.status_code == 404

    async def test_other_user_cannot_read_scenario(self, client, auth_headers, other_auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={"name": "Private", "n_periods": 4, "spend_plan": [{"channel_id": ch1, "spend_per_period": 1000}]},
            headers=auth_headers,
        )
        scenario_id = resp.json()["id"]
        resp = await client.get(f"/scenarios/{scenario_id}", headers=other_auth_headers)
        assert resp.status_code == 404


class TestCompare:
    async def test_ranks_two_scenarios_and_flags_the_winner(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        low = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={"name": "Low spend", "n_periods": 6, "spend_plan": [{"channel_id": ch1, "spend_per_period": 500}]},
            headers=auth_headers,
        )
        high = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={"name": "High spend", "n_periods": 6, "spend_plan": [{"channel_id": ch1, "spend_per_period": 50000}]},
            headers=auth_headers,
        )
        low_id, high_id = low.json()["id"], high.json()["id"]

        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios/compare",
            json={"scenario_ids": [low_id, high_id]},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        # Higher spend against a saturating Hill curve should never yield
        # *less* predicted KPI than a much lower spend plan.
        assert body["best_kpi_scenario_id"] == high_id


class TestExport:
    async def test_export_returns_a_csv_with_one_row_per_period(self, client, auth_headers, trained_run):
        ch1, _ = _first_two_channel_ids(trained_run)
        resp = await client.post(
            f"/runs/{trained_run['id']}/scenarios",
            json={"name": "Export me", "n_periods": 5, "spend_plan": [{"channel_id": ch1, "spend_per_period": 1000}]},
            headers=auth_headers,
        )
        scenario_id = resp.json()["id"]

        resp = await client.get(f"/scenarios/{scenario_id}/export", headers=auth_headers)
        assert resp.status_code == 200
        assert "text/csv" in resp.headers["content-type"]
        lines = [l for l in resp.text.split("\n") if l.strip()]
        assert len(lines) == 1 + 5  # header + 5 periods
        assert lines[0].startswith("﻿week") or lines[0].startswith("week")


class TestOptimize:
    async def test_maximize_kpi_stays_within_budget(self, client, auth_headers, trained_run):
        total_current_spend = sum(c["current_spend_mean"] for c in trained_run["response_curves"])
        budget = total_current_spend * 12
        resp = await client.post(
            f"/runs/{trained_run['id']}/optimize",
            json={"objective": "maximize_kpi", "n_periods": 12, "total_budget": budget},
            headers=auth_headers,
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["optimizer_converged"] is True
        assert body["optimal_total_spend"] == pytest.approx(budget, rel=1e-2)
        assert body["optimal_total_kpi"] >= body["current_total_kpi"]

    async def test_channel_weights_shift_allocation(self, client, auth_headers, trained_run):
        ch1, ch2 = _first_two_channel_ids(trained_run)
        total_current_spend = sum(c["current_spend_mean"] for c in trained_run["response_curves"])
        budget = total_current_spend * 12

        unweighted = await client.post(
            f"/runs/{trained_run['id']}/optimize",
            json={"objective": "maximize_kpi", "n_periods": 12, "total_budget": budget},
            headers=auth_headers,
        )
        weighted = await client.post(
            f"/runs/{trained_run['id']}/optimize",
            json={"objective": "maximize_kpi", "n_periods": 12, "total_budget": budget,
                  "channel_weights": {ch2: 5.0}},
            headers=auth_headers,
        )
        alloc_unweighted = next(a for a in unweighted.json()["optimal_allocations"] if a["channel_id"] == ch2)
        alloc_weighted = next(a for a in weighted.json()["optimal_allocations"] if a["channel_id"] == ch2)
        assert alloc_weighted["optimal_spend_per_period"] > alloc_unweighted["optimal_spend_per_period"]
        assert alloc_weighted["weight"] == pytest.approx(5.0)

    async def test_infeasible_min_spend_returns_422_not_500(self, client, auth_headers, trained_run):
        total_current_spend = sum(c["current_spend_mean"] for c in trained_run["response_curves"])
        channel_ids = [c["channel_id"] for c in trained_run["response_curves"]]
        resp = await client.post(
            f"/runs/{trained_run['id']}/optimize",
            json={
                "objective": "maximize_kpi", "n_periods": 1, "total_budget": 1.0,
                "min_spend": {cid: total_current_spend for cid in channel_ids},
            },
            headers=auth_headers,
        )
        # ScenarioEngine.optimize()'s infeasibility pre-check raises a plain
        # ValueError -- this must be translated to a 422 client error by
        # forecasting_controller._run_optimize(), not leak through as a 500.
        assert resp.status_code == 422
        assert "infeasible" in resp.json()["detail"].lower()
