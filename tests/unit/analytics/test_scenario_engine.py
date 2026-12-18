"""Correctness tests for ScenarioEngine — the core budget-planning math.

Every test here asserts on actual computed values (not just "did it return
200" / "does the key exist"), because this is the engine that produces the
numbers a real marketer would act on. See tests/unit/analytics/conftest.py
for the shared synthetic model_results fixture.
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from app.models.forecasting.enums import OptimizationType
from app.schemas.forecasting.scenario import ScenarioAssumptions
from app.services.forecasting.scenario_engine import ScenarioEngine, fit_hill

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# fit_hill
# ---------------------------------------------------------------------------

class TestFitHill:
    def test_recovers_monotonic_increasing_curve(self):
        spend = np.linspace(0, 20000, 40)
        true_K, true_alpha, true_ec50 = 5000.0, 1.2, 8000.0
        response = true_K * spend ** true_alpha / (spend ** true_alpha + true_ec50 ** true_alpha)

        K, alpha, ec50 = fit_hill(spend, response)

        # Refit curve must itself be monotonically non-decreasing in spend —
        # this is the property ScenarioEngine's whole optimizer relies on.
        refit = K * spend ** alpha / (spend ** alpha + ec50 ** alpha + 1e-12)
        assert np.all(np.diff(refit) >= -1e-6)
        # And it should closely match the actual data it was fit to.
        assert np.allclose(refit, response, rtol=0.05, atol=1.0)

    def test_degenerate_input_falls_back_without_crashing(self):
        spend = np.array([0.0, 0.0, 0.0])
        response = np.array([0.0, 0.0, 0.0])
        K, alpha, ec50 = fit_hill(spend, response)
        assert np.isfinite([K, alpha, ec50]).all()


# ---------------------------------------------------------------------------
# ScenarioEngine construction
# ---------------------------------------------------------------------------

class TestConstruction:
    def test_parses_channels_and_adstock(self, model_results):
        engine = ScenarioEngine(model_results)
        assert set(engine.channel_ids) == {"ch1", "ch2"}

    def test_missing_adstock_params_defaults_to_no_carryover(self, model_results):
        stripped = {**model_results, "adstock_params": []}
        engine = ScenarioEngine(stripped)
        # Simulate with a ramp — with no carry-over, contribution should track
        # the ramp exactly (Hill(spend) each period, no cross-period memory).
        result = engine.simulate(
            {"ch1": 8000, "ch2": 4000}, 4,
            channel_overrides={"ch1": {"spend_schedule": [1000, 1000, 1000, 1000]}},
        )
        contribs = [row["channels"]["TV"] for row in result["by_period"]]
        assert len(set(contribs)) == 1  # flat spend, no carry-over -> flat contribution


# ---------------------------------------------------------------------------
# simulate() — baseline extrapolation
# ---------------------------------------------------------------------------

class TestBaselineExtrapolation:
    def test_no_start_date_falls_back_to_flat(self, model_results):
        engine = ScenarioEngine(model_results)
        result = engine.simulate({"ch1": 8000, "ch2": 4000}, 10)
        assert result["baseline_method"] == "flat"
        baselines = [row["baseline"] for row in result["by_period"]]
        assert len(set(baselines)) == 1

    def test_enough_history_uses_trend_seasonal(self, model_results, scenario_start):
        engine = ScenarioEngine(model_results)
        result = engine.simulate(
            {"ch1": 8000, "ch2": 4000}, 12, start_date=scenario_start, period_delta_days=7.0,
        )
        assert result["baseline_method"] == "trend_seasonal"

    def test_short_history_falls_back_to_flat_even_with_dates(self, model_results, scenario_start):
        short = {**model_results, "decomposition": model_results["decomposition"][:20]}
        engine = ScenarioEngine(short)
        result = engine.simulate(
            {"ch1": 8000, "ch2": 4000}, 12, start_date=scenario_start, period_delta_days=7.0,
        )
        assert result["baseline_method"] == "flat"

    def test_flat_assumption_forces_flat_even_with_history(self, model_results, scenario_start):
        engine = ScenarioEngine(model_results, settings=ScenarioAssumptions(baseline_method="flat"))
        result = engine.simulate(
            {"ch1": 8000, "ch2": 4000}, 12, start_date=scenario_start, period_delta_days=7.0,
        )
        assert result["baseline_method"] == "flat"

    def test_baseline_growth_rate_compounds_upward(self, model_results, scenario_start):
        grown = ScenarioEngine(model_results, settings=ScenarioAssumptions(baseline_growth_rate=0.10))
        flat_growth = ScenarioEngine(model_results, settings=ScenarioAssumptions(baseline_growth_rate=0.0))

        r_grown = grown.simulate({"ch1": 8000, "ch2": 4000}, 12, start_date=scenario_start, period_delta_days=7.0)
        r_flat = flat_growth.simulate({"ch1": 8000, "ch2": 4000}, 12, start_date=scenario_start, period_delta_days=7.0)

        b_grown = [row["baseline"] for row in r_grown["by_period"]]
        b_flat = [row["baseline"] for row in r_flat["by_period"]]
        # period 0: multiplier is (1+r)^0 = 1 -> identical
        assert b_grown[0] == pytest.approx(b_flat[0])
        # last period: growth should have pulled ahead of the no-growth case
        assert b_grown[-1] > b_flat[-1]


# ---------------------------------------------------------------------------
# simulate() — spend schedules, carry-over, cost drift, weight
# ---------------------------------------------------------------------------

class TestSpendDynamics:
    def test_ramp_dominates_carryover_and_increases_contribution(self, model_results, scenario_start):
        engine = ScenarioEngine(model_results)
        n = 8
        # Ramp scaled well above the channel's historical mean (8000) so the
        # new trajectory dominates any carry-over from the (zero, since no
        # tail supplied) pre-scenario history.
        ramp = list(np.linspace(4000, 40000, n))
        result = engine.simulate(
            {"ch1": 8000, "ch2": 4000}, n,
            start_date=scenario_start, period_delta_days=7.0,
            channel_overrides={"ch1": {"spend_schedule": ramp}},
        )
        contribs = [row["channels"]["TV"] for row in result["by_period"]]
        assert contribs[-1] > contribs[0]
        assert len(set(contribs)) == n  # every period distinct, not a flat repeat

    def test_historical_tail_seeds_carryover_boost(self, model_results, scenario_start):
        """A channel that goes quiet after a period of heavy spend should
        still show elevated contribution in the first period or two — the
        carry-over 'hangover' — even though its OWN new spend is $0."""
        engine = ScenarioEngine(model_results)
        heavy_tail = {"ch1": [30000.0] * 6}  # matches TV's max_lag=6

        with_tail = engine.simulate(
            {"ch1": 0, "ch2": 4000}, 4,
            start_date=scenario_start, period_delta_days=7.0,
            historical_tail_spend=heavy_tail,
        )
        without_tail = engine.simulate(
            {"ch1": 0, "ch2": 4000}, 4,
            start_date=scenario_start, period_delta_days=7.0,
        )
        c_with = with_tail["by_period"][0]["channels"]["TV"]
        c_without = without_tail["by_period"][0]["channels"]["TV"]
        assert c_with > c_without > 0 - 1e-9
        assert c_without == pytest.approx(0.0, abs=1e-6)  # zero spend, zero history -> zero contribution

    def test_cost_inflation_discounts_contribution_at_same_nominal_spend(self, model_results, scenario_start):
        engine = ScenarioEngine(model_results)
        spend_plan = {"ch1": 8000, "ch2": 4000}

        no_drift = engine.simulate({**spend_plan}, 8, start_date=scenario_start, period_delta_days=7.0)
        with_drift = engine.simulate(
            {**spend_plan}, 8, start_date=scenario_start, period_delta_days=7.0,
            channel_overrides={"ch1": {"cost_inflation_rate": 0.20}},
        )
        # Same nominal $ spend every period, but rising cost/unit -> less
        # effective reach -> strictly lower contribution from period 1 onward.
        no_drift_ch1 = [row["channels"]["TV"] for row in no_drift["by_period"]]
        with_drift_ch1 = [row["channels"]["TV"] for row in with_drift["by_period"]]
        assert with_drift_ch1[0] == pytest.approx(no_drift_ch1[0])  # t=0 multiplier is 1
        for later in range(1, 8):
            assert with_drift_ch1[later] < no_drift_ch1[later]

    def test_weight_is_reported_but_does_not_change_simulate_totals(self, model_results):
        engine = ScenarioEngine(model_results)
        spend_plan = {"ch1": 8000, "ch2": 4000}
        unweighted = engine.simulate(spend_plan, 8)
        weighted = engine.simulate(spend_plan, 8, channel_overrides={"ch1": {"weight": 5.0}})

        assert unweighted["total_predicted_kpi"] == pytest.approx(weighted["total_predicted_kpi"])
        ch1_weighted = next(c for c in weighted["by_channel"] if c["channel_id"] == "ch1")
        assert ch1_weighted["weight"] == pytest.approx(5.0)

    def test_flat_spend_reproduces_the_response_curve_level(self, model_results, scenario_start):
        """Carry-over must be level-neutral for a flat schedule.

        The stored response curves are indexed by *raw* per-period spend and
        already carry the fitted model's adstock in their level, so simulating
        a channel at spend S must return the curve's own value at S. Before
        adstock was normalised by the steady-state sum, this returned
        Hill(S * sum(alpha^k)) -- roughly a 2x overstatement of contribution,
        ROI and total KPI on every scenario and optimiser run.
        """
        engine = ScenarioEngine(model_results)
        spend = 8000.0
        meta = next(c for c in engine._channels if c.channel_id == "ch1")
        assert meta.adstock_alpha > 0 and meta.adstock_max_lag > 0  # guard the guard

        expected = engine._contrib(meta, spend)
        # A steady-state history means carry-over is fully "charged" — the
        # realistic case, and the one the response curve represents.
        result = engine.simulate(
            {"ch1": spend, "ch2": 4000}, 6,
            start_date=scenario_start, period_delta_days=7.0,
            historical_tail_spend={"ch1": [spend] * meta.adstock_max_lag},
        )
        for row in result["by_period"]:
            assert row["channels"]["TV"] == pytest.approx(expected, rel=1e-6)

    def test_optimizer_kpi_agrees_with_the_scenario_it_reports(self, model_results):
        """optimal_total_kpi and the 'optimized' scenario are two paths to the
        same number; they must not disagree. They did when the objective
        applied a carry-over multiplier that simulate() did not."""
        engine = ScenarioEngine(model_results)
        result = engine.optimize(
            OptimizationType.MAXIMIZE_KPI, n_periods=8, total_budget=8 * 12000.0,
        )
        optimized = next(s for s in result["scenarios"] if s["name"] == "optimized")
        assert result["optimal_total_kpi"] == pytest.approx(
            optimized["total_predicted_kpi"], rel=1e-3
        )

    def test_extreme_cost_deflation_does_not_crash(self, model_results, scenario_start):
        """rate <= -1 used to raise ZeroDivisionError/TypeError out of the
        engine as an opaque 500."""
        engine = ScenarioEngine(model_results)
        for rate in (-1.0, -1.5):
            out = engine.simulate(
                {"ch1": 8000, "ch2": 4000}, 4,
                start_date=scenario_start, period_delta_days=7.0,
                channel_overrides={"ch1": {"cost_inflation_rate": rate}},
            )
            assert np.isfinite(out["total_predicted_kpi"])

    def test_spend_schedule_length_mismatch_is_caller_responsibility(self, model_results):
        # ScenarioEngine itself doesn't validate length (the API schema does,
        # see test_forecasting_schemas.py) -- document the raw behavior:
        # extra n_periods beyond the schedule crash cleanly via IndexError,
        # not a silent wrong answer.
        engine = ScenarioEngine(model_results)
        with pytest.raises(IndexError):
            engine.simulate({"ch1": 8000, "ch2": 4000}, 10, channel_overrides={"ch1": {"spend_schedule": [1, 2, 3]}})


# ---------------------------------------------------------------------------
# simulate() — prediction intervals & warnings
# ---------------------------------------------------------------------------

class TestIntervalsAndWarnings:
    def test_prediction_intervals_use_stored_roi_percentiles(self, model_results):
        engine = ScenarioEngine(model_results)
        result = engine.simulate({"ch1": 8000, "ch2": 4000}, 1, interval_levels=[0.8])
        pi = result["prediction_intervals"]["80"]
        # lower must be below the point estimate's media contribution, upper above
        assert pi["lower"] < result["total_predicted_kpi"] < pi["upper"]

    def test_long_horizon_warning_fires_past_the_multiplier(self, model_results):
        settings = ScenarioAssumptions(long_horizon_warning_multiplier=2.0)
        engine = ScenarioEngine(model_results, settings=settings)
        # N_HIST = 120 historical periods; 2x = 240
        short = engine.simulate({"ch1": 8000, "ch2": 4000}, 100, )
        long = engine.simulate({"ch1": 8000, "ch2": 4000}, 300)
        assert short["long_horizon_warning"] is None
        assert long["long_horizon_warning"] is not None


# ---------------------------------------------------------------------------
# optimize()
# ---------------------------------------------------------------------------

class TestOptimize:
    def test_maximize_kpi_respects_budget_and_improves_kpi(self, model_results):
        engine = ScenarioEngine(model_results)
        budget = 12000 * 12
        result = engine.optimize(OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=budget)

        assert result["optimizer_converged"] is True
        assert result["optimal_total_spend"] == pytest.approx(budget, rel=1e-3)
        assert result["optimal_total_kpi"] >= result["current_total_kpi"]
        assert result["uplift_pct"] >= -1e-6

    def test_minimize_spend_hits_target_kpi(self, model_results):
        engine = ScenarioEngine(model_results)
        baseline_run = engine.optimize(OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=12000 * 12)
        target = baseline_run["optimal_total_kpi"] * 0.9

        result = engine.optimize(OptimizationType.MINIMIZE_SPEND, n_periods=12, target_kpi=target)
        assert result["optimizer_converged"] is True
        assert result["optimal_total_kpi"] >= target * 0.99  # constraint satisfied within solver tolerance

    def test_infeasible_min_spend_raises(self, model_results):
        engine = ScenarioEngine(model_results)
        with pytest.raises(ValueError, match="infeasible"):
            engine.optimize(
                OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=1000,
                min_spend={"ch1": 5000, "ch2": 5000},  # floors alone exceed the tiny budget
            )

    def test_channel_weights_shift_allocation_toward_upweighted_channel(self, model_results):
        engine = ScenarioEngine(model_results)
        budget = 12000 * 12
        unweighted = engine.optimize(OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=budget)
        weighted = engine.optimize(
            OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=budget,
            channel_weights={"ch2": 4.0},
        )
        ch2_unweighted = next(a for a in unweighted["optimal_allocations"] if a["channel_id"] == "ch2")
        ch2_weighted = next(a for a in weighted["optimal_allocations"] if a["channel_id"] == "ch2")
        assert ch2_weighted["optimal_spend_per_period"] > ch2_unweighted["optimal_spend_per_period"]

    def test_equimarginal_cv_near_zero_at_unconstrained_optimum(self, model_results):
        engine = ScenarioEngine(model_results)
        # Wide bounds so neither channel is pinned -> true interior optimum,
        # where the KKT equimarginal condition should hold tightly.
        result = engine.optimize(
            OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=12000 * 12,
            max_spend={"ch1": 100000, "ch2": 100000},
        )
        assert result["equimarginal_cv"] < 0.05

    def test_no_channels_raises(self):
        empty_results = {"response_curves": [], "channel_roi": [], "baseline": {"mean": 0}, "decomposition": []}
        engine = ScenarioEngine(empty_results)
        with pytest.raises(ValueError):
            engine.optimize(OptimizationType.MAXIMIZE_KPI, n_periods=12, total_budget=1000)


# ---------------------------------------------------------------------------
# compare()
# ---------------------------------------------------------------------------

class TestCompare:
    def test_ranks_by_kpi_descending_and_flags_the_best(self):
        docs = [
            {"_id": "a", "name": "Low", "result": {"total_predicted_kpi": 100, "total_spend": 50, "roi": 1.0}},
            {"_id": "b", "name": "High", "result": {"total_predicted_kpi": 300, "total_spend": 80, "roi": 2.0}},
            {"_id": "c", "name": "Mid", "result": {"total_predicted_kpi": 200, "total_spend": 60, "roi": 1.5}},
        ]
        cmp = ScenarioEngine.compare(docs)
        ranked_ids = [e["scenario_id"] for e in cmp["ranked_scenarios"]]
        assert ranked_ids == ["b", "c", "a"]
        assert cmp["best_kpi_scenario_id"] == "b"
        assert cmp["best_roi_scenario_id"] == "b"
        best_entry = next(e for e in cmp["ranked_scenarios"] if e["scenario_id"] == "b")
        assert best_entry["uplift_vs_best_pct"] == 0.0
        worst_entry = next(e for e in cmp["ranked_scenarios"] if e["scenario_id"] == "a")
        assert worst_entry["uplift_vs_best_pct"] < 0
