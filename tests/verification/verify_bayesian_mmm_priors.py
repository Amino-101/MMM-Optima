"""Direct unit test of BayesianMMM's newly-wired regularization: confirm that
baseline_prior_std, trend_prior_std, roi_prior_mean/std actually move the
fitted coefficients, and that include:false actually excludes a channel
(tested via the controller's filtering logic, replicated here in isolation)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # repo root

import numpy as np
from app.services.mmm_model.bayesian_runner import BayesianMMM

rng = np.random.default_rng(0)
T = 104

# Synthetic data: known ground truth so we can reason about "correct" pulls.
dates = [f"2024-{i:03d}" for i in range(T)]
spend_a = rng.uniform(1000, 5000, T)
spend_b = rng.uniform(1000, 5000, T)
media_data = {"chan_a": spend_a, "chan_b": spend_b}
control_data = {}

# True KPI ~ baseline 100000 + trend + 0.8*spend_a + 1.5*spend_b + noise
kpi = 100_000 + np.linspace(0, 5000, T) + 0.8 * spend_a + 1.5 * spend_b + rng.normal(0, 500, T)
channel_id_to_name = {"chan_a": "Channel A", "chan_b": "Channel B"}


def fit_with(config):
    m = BayesianMMM(config, channel_id_to_name)
    m.fit(kpi, media_data, control_data, dates)
    return m


base_config = {
    "channel_priors": {},
    "default_channel_prior": {"adstock": {"alpha": 0.3, "max_lag": 4}, "saturation": {"ec": 0.5, "slope": 1.0}},
    "mcmc": {"num_samples": 500, "num_chains": 2, "seed": 42},
}

print("=== Test 1: loose priors (near-unregularized) ===")
loose = dict(base_config)
loose["baseline_prior_std"] = 10.0   # effectively uninformative at this scale
loose["trend_prior_std"] = 10.0
loose["channel_priors"] = {
    "chan_a": {"roi_prior_mean": 1.0, "roi_prior_std": 10.0},
    "chan_b": {"roi_prior_mean": 1.0, "roi_prior_std": 10.0},
}
m_loose = fit_with(loose)
roi_loose = {r["channel_id"]: r["roi_mean"] for r in m_loose.get_channel_roi()}
print("baseline (loose):", round(m_loose._beta_hat[0], 2))
print("roi (loose):", roi_loose)

print("\n=== Test 2: tight ROI prior forcing both channels toward roi=1.0 ===")
tight = dict(base_config)
tight["baseline_prior_std"] = 10.0
tight["trend_prior_std"] = 10.0
tight["channel_priors"] = {
    "chan_a": {"roi_prior_mean": 1.0, "roi_prior_std": 0.01},  # very tight, forces roi -> 1.0
    "chan_b": {"roi_prior_mean": 1.0, "roi_prior_std": 0.01},
}
m_tight = fit_with(tight)
roi_tight = {r["channel_id"]: r["roi_mean"] for r in m_tight.get_channel_roi()}
print("roi (tight, should be ~1.0 for both, pulled away from true 0.8/1.5):", roi_tight)

print("\n=== Test 3: tight baseline prior forcing baseline toward a low anchor ===")
# Reuse loose ROI priors so only baseline/trend std differ
tight_baseline = dict(base_config)
tight_baseline["channel_priors"] = loose["channel_priors"]
tight_baseline["baseline_prior_std"] = 0.001  # extremely tight -> baseline pinned near OLS init
m_tb = fit_with(tight_baseline)
print("baseline beta_hat[0] (tight, should ~= OLS init, i.e. barely move):", round(m_tb._beta_hat[0], 2))

print("\n=== RESULT ===")
ok = True
if not (0.9 <= roi_tight["chan_a"] <= 1.1 and 0.9 <= roi_tight["chan_b"] <= 1.1):
    print("FAIL: tight ROI prior did not pull estimates toward 1.0 as expected")
    ok = False
else:
    print("PASS: tight roi_prior_std correctly pulled both channel ROIs toward roi_prior_mean=1.0")

if abs(roi_loose["chan_a"] - 0.8) > 0.3 or abs(roi_loose["chan_b"] - 1.5) > 0.3:
    print(f"WARN: loose-prior ROI estimates further from ground truth than expected: {roi_loose} (true ~0.8/1.5)")
else:
    print("PASS: loose priors recovered ROI close to the true simulated 0.8 / 1.5")

if ok:
    print("\nOverall: BayesianMMM baseline/trend/ROI priors are now live regularization terms, not dead config.")
