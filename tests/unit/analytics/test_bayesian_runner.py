"""Correctness tests for the BayesianMMM (MAP+Laplace) fitting engine —
the fallback modeling backend used whenever google-meridian isn't
installed, and the fastest way to unit-test "does fitting actually recover
real signal" without needing HMC or a live server.

The centerpiece (`TestSyntheticRecovery`) generates KPI data from KNOWN
adstock/saturation/ROI parameters using the runner's own transform
functions, fits the model back on it, and asserts the recovered values are
directionally and quantitatively correct — not just "some numbers came
back". That's the actual bar for "delivers real values".
"""
from __future__ import annotations

import numpy as np
import pytest

from app.services.mmm_model.bayesian_runner import BayesianMMM, apply_adstock, apply_hill

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Pure transform functions
# ---------------------------------------------------------------------------

class TestApplyAdstock:
    def test_hand_computed_geometric_decay(self):
        spend = np.array([100.0, 0.0, 0.0, 0.0])
        out = apply_adstock(spend, alpha=0.5, max_lag=3)
        # t=0: 100; t=1: 0.5*100=50; t=2: 0.25*100=25; t=3: 0.125*100=12.5
        assert out == pytest.approx([100.0, 50.0, 25.0, 12.5])

    def test_max_lag_zero_is_a_no_op(self):
        spend = np.array([10.0, 20.0, 30.0])
        out = apply_adstock(spend, alpha=0.9, max_lag=0)
        assert out == pytest.approx(spend)

    def test_zero_alpha_is_a_no_op(self):
        spend = np.array([10.0, 20.0, 30.0])
        out = apply_adstock(spend, alpha=0.0, max_lag=5)
        assert out == pytest.approx(spend)


class TestApplyHill:
    def test_at_ec_response_is_half_max(self):
        # By definition of the half-saturation point: hill(ec) = ec/(ec+ec) = 0.5
        out = apply_hill(np.array([1000.0]), ec_abs=1000.0, slope=1.0)
        assert out[0] == pytest.approx(0.5, abs=1e-6)

    def test_monotonically_increasing_in_spend(self):
        x = np.linspace(0, 10000, 50)
        out = apply_hill(x, ec_abs=3000.0, slope=1.2)
        assert np.all(np.diff(out) >= 0)

    def test_bounded_in_zero_one(self):
        out = apply_hill(np.array([0, 1e9]), ec_abs=500.0, slope=1.0)
        assert out[0] == pytest.approx(0.0, abs=1e-9)
        assert 0.99 < out[1] < 1.0


# ---------------------------------------------------------------------------
# Synthetic ground-truth recovery — the real correctness test
# ---------------------------------------------------------------------------

def _generate_synthetic_dataset(seed: int = 42):
    """KPI generated from KNOWN adstock/saturation/ROI using the runner's
    own transform functions. Returns (kpi, media_data, dates, truth)."""
    rng = np.random.default_rng(seed)
    T = 150
    t = np.arange(T)

    alpha, ec_frac, slope = 0.3, 0.5, 1.0
    max_lag = 8
    true_roi = {"ch_hi": 3.0, "ch_lo": 1.0}  # deliberately far apart -> easy to rank

    spend_hi = np.clip(40000 + 8000 * np.sin(2 * np.pi * t / 52) + rng.normal(0, 3000, T), 5000, None)
    spend_lo = np.clip(20000 + 4000 * np.sin(2 * np.pi * (t + 10) / 52) + rng.normal(0, 2000, T), 2000, None)

    def contribution(spend: np.ndarray, roi: float) -> np.ndarray:
        ec_abs = ec_frac * spend.mean()
        h = apply_hill(apply_adstock(spend, alpha, max_lag), ec_abs, slope)
        # Scale so contribution at the channel's mean spend equals roi * mean_spend
        # -- ties the synthetic beta to a known, checkable ROI.
        h_at_mean = apply_hill(np.array([spend.mean()]), ec_abs, slope)[0]
        beta = roi * spend.mean() / h_at_mean
        return beta * h

    baseline0, trend_total = 20000.0, 6000.0
    noise = rng.normal(0, 400, T)
    kpi = (
        baseline0 + trend_total * (t / T)
        + contribution(spend_hi, true_roi["ch_hi"])
        + contribution(spend_lo, true_roi["ch_lo"])
        + noise
    )
    kpi = np.maximum(kpi, 1.0)

    media_data = {"ch_hi": spend_hi, "ch_lo": spend_lo}
    dates = [f"2023-{(i % 52) + 1:02d}-01" for i in range(T)]
    return kpi, media_data, dates, {
        "alpha": alpha, "ec_frac": ec_frac, "slope": slope,
        "max_lag": max_lag, "true_roi": true_roi,
    }


@pytest.fixture(scope="module")
def fitted_model():
    kpi, media_data, dates, truth = _generate_synthetic_dataset()
    config = {
        "channel_priors": {},
        "default_channel_prior": {
            "adstock": {"alpha": truth["alpha"], "max_lag": truth["max_lag"]},
            "saturation": {"ec": truth["ec_frac"], "slope": truth["slope"]},
            "roi_prior_mean": 2.0,  # deliberately in between the two true ROIs -- loose, uninformative-ish
            "roi_prior_std": 5.0,
        },
        "mcmc": {"num_samples": 200, "num_chains": 1, "seed": 42},
        "baseline_prior_std": 0.2,
        "trend_prior_std": 0.2,
    }
    model = BayesianMMM(config, {"ch_hi": "High ROI Channel", "ch_lo": "Low ROI Channel"})
    model.fit(kpi, media_data, {}, dates)
    return model, truth


class TestSyntheticRecovery:
    def test_fit_explains_most_of_the_generated_signal(self, fitted_model):
        model, _ = fitted_model
        metrics = model.get_fit_metrics()
        # Data was generated from the exact same functional form the model
        # assumes (plus small noise) -- a correct fitting procedure should
        # explain the overwhelming majority of variance.
        assert metrics["r_squared"] > 0.85
        assert metrics["mape"] < 20.0

    def test_recovers_correct_roi_rank_order(self, fitted_model):
        model, truth = fitted_model
        roi_rows = {r["channel_id"]: r for r in model.get_channel_roi()}
        assert roi_rows["ch_hi"]["roi_mean"] > roi_rows["ch_lo"]["roi_mean"]

    def test_recovered_roi_is_in_the_right_ballpark(self, fitted_model):
        model, truth = fitted_model
        roi_rows = {r["channel_id"]: r for r in model.get_channel_roi()}
        for ch_id, true_roi in truth["true_roi"].items():
            recovered = roi_rows[ch_id]["roi_mean"]
            assert recovered == pytest.approx(true_roi, rel=0.5), (
                f"{ch_id}: recovered ROI {recovered} too far from true {true_roi}"
            )

    def test_roi_credible_interval_is_ordered_and_contains_the_mean(self, fitted_model):
        model, _ = fitted_model
        for row in model.get_channel_roi():
            assert row["roi_p5"] <= row["roi_p25"] <= row["roi_mean"] <= row["roi_p75"] <= row["roi_p95"]

    def test_contribution_shares_sum_to_at_most_total_kpi(self, fitted_model):
        model, _ = fitted_model
        roi_rows = model.get_channel_roi()
        total_contribution = sum(r["total_contribution"] for r in roi_rows)
        assert total_contribution <= float(model._kpi.sum()) * 1.01  # media can't explain more than total KPI

    def test_diagnostics_are_honest_about_map_laplace_not_being_hmc(self, fitted_model):
        model, _ = fitted_model
        diag = model.get_diagnostics(num_chains=4, num_samples=1000)
        assert diag["inference_method"] == "map_laplace"
        # MAP+Laplace has no MCMC chains -- these must NOT be fabricated.
        for key in ("rhat_max", "ess_bulk_min", "n_divergences", "converged"):
            assert diag[key] is None

    def test_adstock_params_echo_the_config_actually_used(self, fitted_model):
        model, truth = fitted_model
        params = {p["channel_id"]: p for p in model.get_adstock_params()}
        assert params["ch_hi"]["alpha"] == pytest.approx(truth["alpha"])
        assert params["ch_hi"]["max_lag"] == truth["max_lag"]

    def test_response_curves_are_monotonically_increasing(self, fitted_model):
        model, _ = fitted_model
        for curve in model.get_response_curves(n_points=25):
            responses = [p["response"] for p in curve["points"]]
            assert all(b >= a - 1e-9 for a, b in zip(responses, responses[1:]))

    def test_baseline_stats_are_non_negative_and_bounded_by_kpi(self, fitted_model):
        model, _ = fitted_model
        baseline = model.get_baseline_stats()
        assert 0 <= baseline["mean"] <= float(model._kpi.sum())
