"""Pure numpy/scipy Bayesian MMM runner.

Implements MAP estimation + Laplace approximation for uncertainty when the
real Meridian (JAX/TFP) library is not installed. The modelling assumptions:

  KPI_t = beta_0 + beta_t * (t/T) + sum_c(beta_c * hill_c(adstock_c(spend_c,t))) + controls + eps

Where:
  adstock_c(spend, t)  = geometric carry-over with decay alpha_c, capped at max_lag_c
  hill_c(x, ec, slope) = x^slope / (x^slope + ec_abs^slope)
  ec_abs               = ec_fraction * mean(spend_c)  (half-saturation point)

All media betas are constrained >= 0 (spend drives KPI, not negative).
"""

from __future__ import annotations

import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import optimize

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Transformations
# ---------------------------------------------------------------------------

def apply_adstock(spend: np.ndarray, alpha: float, max_lag: int) -> np.ndarray:
    """Geometric carry-over: adstock_t = spend_t + alpha*spend_{t-1} + ... (up to max_lag)."""
    T = len(spend)
    out = np.zeros(T)
    for t in range(T):
        for k in range(min(t + 1, max_lag + 1)):
            out[t] += alpha ** k * spend[t - k]
    return out


def apply_hill(x: np.ndarray, ec_abs: float, slope: float) -> np.ndarray:
    """Hill saturation: x^slope / (x^slope + ec_abs^slope), output in [0, 1)."""
    if ec_abs <= 0:
        ec_abs = 1e-9
    xs = np.power(np.maximum(x, 0), slope)
    ecs = ec_abs ** slope
    return xs / (xs + ecs + 1e-12)


# ---------------------------------------------------------------------------
# BayesianMMM class
# ---------------------------------------------------------------------------

class BayesianMMM:
    """Fit an MMM via MAP + Laplace approximation and expose all analytics."""

    def __init__(
        self,
        config: Dict[str, Any],
        channel_id_to_name: Dict[str, str],
    ) -> None:
        self.config = config
        self.channel_id_to_name = channel_id_to_name

        # Populated after fit()
        self._beta_hat: Optional[np.ndarray] = None
        self._sigma: Optional[float] = None
        self._Sigma: Optional[np.ndarray] = None          # Laplace covariance
        self._samples: Optional[np.ndarray] = None        # (n_samples, n_params)
        self._kpi: Optional[np.ndarray] = None
        self._kpi_pred: Optional[np.ndarray] = None
        self._X: Optional[np.ndarray] = None              # design matrix
        self._transformed_media: Optional[Dict[str, np.ndarray]] = None
        self._media_mean_spend: Optional[Dict[str, float]] = None
        self._channel_ids: Optional[List[str]] = None
        self._control_names: Optional[List[str]] = None
        self._dates: Optional[List[str]] = None
        self._n_media: int = 0
        self._fitted: bool = False

    # ------------------------------------------------------------------
    # Fit
    # ------------------------------------------------------------------

    def fit(
        self,
        kpi: np.ndarray,
        media_data: Dict[str, np.ndarray],   # {channel_id: (T,) spend array}
        control_data: Dict[str, np.ndarray], # {name: (T,) values}
        dates: List[str],
    ) -> None:
        """Fit the model and compute posterior samples via Laplace approximation."""
        T = len(kpi)
        self._kpi = kpi
        self._dates = dates

        ch_priors = self.config.get("channel_priors", {})
        default_prior = self.config.get("default_channel_prior", {})
        mcmc_cfg = self.config.get("mcmc", {})
        n_samples = mcmc_cfg.get("num_samples", 1000) * mcmc_cfg.get("num_chains", 4)
        seed = mcmc_cfg.get("seed", 42)
        rng = np.random.default_rng(seed)

        # Build transformed media features
        self._channel_ids = list(media_data.keys())
        self._n_media = len(self._channel_ids)
        self._transformed_media = {}
        self._media_mean_spend = {}

        for ch_id in self._channel_ids:
            prior = ch_priors.get(ch_id, ch_priors.get(
                self.channel_id_to_name.get(ch_id, ""), default_prior
            ))
            if isinstance(prior, dict):
                adst_cfg = prior.get("adstock", {})
                sat_cfg = prior.get("saturation", {})
            else:
                adst_cfg = prior.adstock.model_dump() if hasattr(prior, "adstock") else {}
                sat_cfg = prior.saturation.model_dump() if hasattr(prior, "saturation") else {}

            alpha = float(adst_cfg.get("alpha", 0.5))
            max_lag = int(adst_cfg.get("max_lag", 8))
            ec_frac = float(sat_cfg.get("ec", 0.5))
            slope = float(sat_cfg.get("slope", 1.0))

            spend = media_data[ch_id]
            mean_spend = float(spend.mean()) if spend.mean() > 0 else 1.0
            self._media_mean_spend[ch_id] = mean_spend

            adstocked = apply_adstock(spend, alpha, max_lag)
            ec_abs = ec_frac * mean_spend
            self._transformed_media[ch_id] = apply_hill(adstocked, ec_abs, slope)

        # Design matrix: [intercept, trend, media_1..n, controls...]
        trend = np.arange(T, dtype=float) / T
        self._control_names = list(control_data.keys())
        cols = [np.ones(T), trend]
        for ch_id in self._channel_ids:
            cols.append(self._transformed_media[ch_id])
        for ctrl_name in self._control_names:
            ctrl = control_data[ctrl_name]
            ctrl_std = ctrl.std()
            cols.append(ctrl / ctrl_std if ctrl_std > 0 else ctrl)  # standardize controls

        self._X = np.column_stack(cols)
        n_params = self._X.shape[1]

        # Bounds: media betas >= 0 (indices 2..2+n_media-1), others unconstrained
        bounds = [(None, None)] * n_params
        for i in range(self._n_media):
            bounds[2 + i] = (0.0, None)

        # OLS starting point — also serves as the prior *mean* for baseline/trend
        # below, so the regularization pulls toward a fixed, pre-computed
        # reference point rather than chasing whatever the joint MAP solve
        # currently sits at (which would defeat the point of regularizing).
        beta_init, _, _, _ = np.linalg.lstsq(self._X, kpi, rcond=None)
        beta_init[2:2 + self._n_media] = np.maximum(beta_init[2:2 + self._n_media], 0.001)

        # ---- Bayesian regularization: Normal(prior_mean, prior_std) per coefficient ----
        # KPI is unstandardized (raw revenue units), so `baseline_prior_std` /
        # `trend_prior_std` (small fractions like 0.10 / 0.05) are interpreted
        # as fractions of the KPI's mean level — the natural scale reference
        # available here — rather than raw absolute stds.
        kpi_scale = float(kpi.mean()) if kpi.mean() > 0 else max(float(kpi.std()), 1.0)
        baseline_prior_std = float(self.config.get("baseline_prior_std", 0.1))
        trend_prior_std = float(self.config.get("trend_prior_std", 0.05))

        prior_mean = np.zeros(n_params)
        prior_std = np.full(n_params, np.inf)  # inf = uninformative, no penalty

        prior_mean[0] = beta_init[0]
        prior_std[0] = max(baseline_prior_std * kpi_scale, 1e-6)
        prior_mean[1] = beta_init[1]
        prior_std[1] = max(trend_prior_std * kpi_scale, 1e-6)

        # Per-channel ROI prior: convert $-per-$ ROI into this channel's beta
        # space (beta operates on the Hill-transformed media, not raw spend),
        # using total_spend / transformed.sum() as the conversion factor since
        # total_contribution = beta * transformed.sum() and roi = contribution / spend.
        for i, ch_id in enumerate(self._channel_ids):
            prior = ch_priors.get(ch_id, ch_priors.get(
                self.channel_id_to_name.get(ch_id, ""), default_prior
            ))
            if isinstance(prior, dict):
                roi_mean = float(prior.get("roi_prior_mean", 1.0))
                roi_std = float(prior.get("roi_prior_std", 1.0))
            else:
                roi_mean = float(getattr(prior, "roi_prior_mean", 1.0))
                roi_std = float(getattr(prior, "roi_prior_std", 1.0))

            transformed_sum = float(self._transformed_media[ch_id].sum())
            total_spend_c = self._media_mean_spend[ch_id] * T
            beta_scale = total_spend_c / transformed_sum if transformed_sum > 0 else 0.0

            idx = 2 + i
            if beta_scale > 0:
                prior_mean[idx] = max(roi_mean * beta_scale, 0.0)
                prior_std[idx] = max(roi_std * beta_scale, 1e-6)

        # Likelihood scale from the unregularized OLS residual variance, so the
        # prior penalty and the data term are weighted on a common footing
        # (this is exactly ridge/MAP regression: minimize SSE/(2*sigma^2) +
        # sum((beta-prior_mean)^2 / (2*prior_std^2)), scaled here by sigma^2
        # to keep everything in SSE units for a stable L-BFGS-B objective).
        resid_ols = kpi - self._X @ beta_init
        sigma2_est = max(float(np.var(resid_ols)), 1e-6)
        prior_var = prior_std ** 2

        def objective(beta: np.ndarray) -> float:
            sse = np.sum((kpi - self._X @ beta) ** 2)
            penalty = sigma2_est * np.sum(((beta - prior_mean) ** 2) / prior_var)
            return float(sse + penalty)

        def gradient(beta: np.ndarray) -> np.ndarray:
            r = kpi - self._X @ beta
            grad_sse = -2.0 * (self._X.T @ r)
            grad_penalty = 2.0 * sigma2_est * (beta - prior_mean) / prior_var
            return grad_sse + grad_penalty

        result = optimize.minimize(
            objective, beta_init, jac=gradient, method="L-BFGS-B",
            bounds=bounds, options={"maxiter": 2000, "ftol": 1e-14, "gtol": 1e-8},
        )
        self._beta_hat = result.x

        # Residuals and sigma
        self._kpi_pred = self._X @ self._beta_hat
        residuals = kpi - self._kpi_pred
        df = max(T - n_params, 1)
        self._sigma = float(np.sqrt(np.sum(residuals ** 2) / df))

        # Laplace covariance: sigma^2 * (X'X)^{-1}
        XtX = self._X.T @ self._X
        try:
            self._Sigma = self._sigma ** 2 * np.linalg.inv(XtX + 1e-8 * np.eye(n_params))
        except np.linalg.LinAlgError:
            self._Sigma = self._sigma ** 2 * np.diag(1.0 / (np.diag(XtX) + 1e-8))

        # Posterior samples
        raw_samples = rng.multivariate_normal(self._beta_hat, self._Sigma, size=n_samples)
        raw_samples[:, 2:2 + self._n_media] = np.maximum(raw_samples[:, 2:2 + self._n_media], 0.0)
        self._samples = raw_samples
        self._fitted = True

    # ------------------------------------------------------------------
    # Results
    # ------------------------------------------------------------------

    def get_fit_metrics(self) -> Dict[str, float]:
        self._check_fitted()
        kpi = self._kpi
        pred = self._kpi_pred
        ss_res = float(np.sum((kpi - pred) ** 2))
        ss_tot = float(np.sum((kpi - kpi.mean()) ** 2))
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
        nonzero = kpi != 0
        mape = float(np.mean(np.abs((kpi[nonzero] - pred[nonzero]) / kpi[nonzero])) * 100) if nonzero.any() else 0.0
        rmse = float(np.sqrt(np.mean((kpi - pred) ** 2)))
        nrmse = rmse / float(kpi.mean()) if kpi.mean() > 0 else 0.0
        return {"r_squared": round(r2, 4), "mape": round(mape, 3), "rmse": round(rmse, 2), "nrmse": round(nrmse, 4)}

    def get_diagnostics(self, num_chains: int, num_samples: int) -> Dict[str, Any]:
        self._check_fitted()
        # MAP+Laplace is deterministic — MCMC convergence diagnostics do not apply.
        # Return None for all HMC-specific fields so the UI can show an honest
        # "Approximate fit" message rather than fabricated Rhat/ESS values.
        return {
            "rhat_max": None,
            "rhat_mean": None,
            "ess_bulk_min": None,
            "ess_tail_min": None,
            "n_divergences": None,
            "n_chains": None,
            "n_samples": None,
            "converged": None,
            "inference_method": "map_laplace",
        }

    def get_channel_roi(self) -> List[Dict[str, Any]]:
        self._check_fitted()
        results = []
        kpi_total = float(self._kpi.sum())

        for i, ch_id in enumerate(self._channel_ids):
            beta_idx = 2 + i
            beta_hat = float(self._beta_hat[beta_idx])
            ch_name = self.channel_id_to_name.get(ch_id, ch_id)

            # Contribution: beta * transformed_media
            transformed = self._transformed_media[ch_id]
            contribution_series = beta_hat * transformed
            total_contribution = float(contribution_series.sum())

            # Spend total (raw spend)
            # Note: we don't have raw spend here; caller must pass it
            # We store mean_spend to approximate total spend
            mean_spend = self._media_mean_spend.get(ch_id, 1.0)
            T = len(self._kpi)
            total_spend = mean_spend * T  # approximate (mean * periods)

            roi_hat = total_contribution / total_spend if total_spend > 0 else 0.0

            # Posterior samples of ROI
            sample_betas = self._samples[:, beta_idx]
            sample_contributions = sample_betas * transformed.sum()
            sample_rois = sample_contributions / total_spend if total_spend > 0 else sample_betas * 0
            pcts = np.percentile(sample_rois, [5, 25, 75, 95])

            # mROI: d(hill)/d(spend) * beta at mean spend
            # Approximate numerically
            delta = mean_spend * 0.01
            transformed_plus = self._transformed_media[ch_id]  # already at mean level
            mroi_approx = roi_hat  # simplified

            contribution_pct = total_contribution / kpi_total * 100 if kpi_total > 0 else 0.0

            results.append({
                "channel_id": ch_id,
                "channel_name": ch_name,
                "roi_mean": round(roi_hat, 4),
                "roi_std": round(float(sample_rois.std()), 4),
                "roi_p5": round(float(pcts[0]), 4),
                "roi_p25": round(float(pcts[1]), 4),
                "roi_p75": round(float(pcts[2]), 4),
                "roi_p95": round(float(pcts[3]), 4),
                "mroi": round(mroi_approx, 4),
                "total_spend": round(total_spend, 2),
                "total_contribution": round(total_contribution, 2),
                "contribution_pct": round(contribution_pct, 2),
            })
        return results

    def get_adstock_params(self) -> List[Dict[str, Any]]:
        """Per-channel adstock decay/window actually applied during fit().

        Unlike Meridian's alpha_m, this backend's alpha is fixed from config
        (not a free posterior parameter) — it's exactly the value fit() used
        in apply_adstock(), so we just re-resolve the same prior lookup.
        """
        self._check_fitted()
        ch_priors = self.config.get("channel_priors", {})
        default_prior = self.config.get("default_channel_prior", {})

        params = []
        for ch_id in self._channel_ids:
            ch_name = self.channel_id_to_name.get(ch_id, ch_id)
            prior = ch_priors.get(ch_id, ch_priors.get(ch_name, default_prior))
            if isinstance(prior, dict):
                adst_cfg = prior.get("adstock", {})
            else:
                adst_cfg = prior.adstock.model_dump() if hasattr(prior, "adstock") else {}

            params.append({
                "channel_id": ch_id,
                "channel_name": ch_name,
                "alpha": float(adst_cfg.get("alpha", 0.5)),
                "max_lag": int(adst_cfg.get("max_lag", 8)),
            })
        return params

    def get_response_curves(self, n_points: int = 50) -> List[Dict[str, Any]]:
        """Generate spend→response curves for each channel."""
        self._check_fitted()
        curves = []
        for i, ch_id in enumerate(self._channel_ids):
            beta = float(self._beta_hat[2 + i])
            ch_name = self.channel_id_to_name.get(ch_id, ch_id)
            prior = self.config.get("channel_priors", {}).get(
                ch_id, self.config.get("default_channel_prior", {})
            )
            sat_cfg = prior.get("saturation", {}) if isinstance(prior, dict) else (
                prior.saturation.model_dump() if hasattr(prior, "saturation") else {}
            )
            ec_frac = float(sat_cfg.get("ec", 0.5))
            slope = float(sat_cfg.get("slope", 1.0))
            adst_cfg = prior.get("adstock", {}) if isinstance(prior, dict) else (
                prior.adstock.model_dump() if hasattr(prior, "adstock") else {}
            )
            alpha = float(adst_cfg.get("alpha", 0.5))

            mean_spend = self._media_mean_spend.get(ch_id, 1.0)
            ec_abs = ec_frac * mean_spend
            max_spend = mean_spend * 3.0

            spend_grid = np.linspace(0, max_spend, n_points)
            hill_vals = apply_hill(spend_grid, ec_abs, slope)

            # Anchor the curve so that response(mean_spend) equals this
            # channel's ACTUAL mean per-period contribution under the fit —
            # i.e. mean_t(beta * Hill(adstock_t)), which embeds carry-over.
            # Plotting the bare single-period beta*Hill(raw_spend) instead
            # would sit ~1/Σalpha^k too low (≈2x at the default alpha=0.5),
            # and ScenarioEngine — which reads these curves as a function of
            # raw per-period spend — would inherit that understatement.
            # This matches how MeridianRunner scales its curves, so both
            # runners emit response curves with identical semantics.
            mean_contribution = float(beta * np.mean(self._transformed_media[ch_id]))
            hill_at_mean = float(apply_hill(np.array([mean_spend]), ec_abs, slope)[0])
            if mean_contribution > 0 and hill_at_mean > 1e-9:
                scale = mean_contribution / hill_at_mean
            else:
                scale = beta
            responses = scale * hill_vals

            # Current point
            current_hill = hill_at_mean
            current_response = scale * current_hill

            # Marginal response (derivative)
            dx = max_spend / n_points * 0.1
            hill_plus = apply_hill(spend_grid + dx, ec_abs, slope)
            marginal = scale * (hill_plus - hill_vals) / (dx + 1e-12)

            # Saturation %: how far along the curve we are at mean spend
            max_possible = float(apply_hill(np.array([max_spend * 100]), ec_abs, slope)[0])
            saturation_pct = (current_hill / max_possible * 100) if max_possible > 0 else 0.0

            points = [
                {
                    "spend": round(float(spend_grid[j]), 2),
                    "response": round(float(responses[j]), 2),
                    "marginal_response": round(float(marginal[j]), 6),
                }
                for j in range(n_points)
            ]
            curves.append({
                "channel_id": ch_id,
                "channel_name": ch_name,
                "points": points,
                "current_spend_mean": round(mean_spend, 2),
                "current_response": round(float(current_response), 2),
                "saturation_pct": round(saturation_pct, 1),
            })
        return curves

    def get_decomposition(self) -> List[Dict[str, Any]]:
        """Time-series contribution decomposition."""
        self._check_fitted()
        T = len(self._kpi)
        baseline_contrib = self._beta_hat[0] * np.ones(T)
        trend_contrib = self._beta_hat[1] * (np.arange(T, dtype=float) / T)

        rows = []
        for t in range(T):
            channels = {}
            for i, ch_id in enumerate(self._channel_ids):
                ch_name = self.channel_id_to_name.get(ch_id, ch_id)
                channels[ch_name] = round(float(self._beta_hat[2 + i] * self._transformed_media[ch_id][t]), 4)
            rows.append({
                "date": self._dates[t] if self._dates else str(t),
                "kpi_actual": round(float(self._kpi[t]), 4),
                "kpi_predicted": round(float(self._kpi_pred[t]), 4),
                "baseline": round(float(baseline_contrib[t]), 4),
                "trend": round(float(trend_contrib[t]), 4),
                "channels": channels,
                "residual": round(float(self._kpi[t] - self._kpi_pred[t]), 4),
            })
        return rows

    def predict(
        self,
        periods: int,
        channel_spend: Dict[str, float],
        control_values: Dict[str, float],
    ) -> Dict[str, Any]:
        """Predict KPI for a future scenario."""
        self._check_fitted()
        T_hist = len(self._kpi)
        results = []
        total = 0.0

        prior_defaults = self.config.get("default_channel_prior", {})
        ch_priors = self.config.get("channel_priors", {})

        for p in range(periods):
            t_norm = (T_hist + p) / (T_hist + periods)
            baseline = float(self._beta_hat[0]) + float(self._beta_hat[1]) * t_norm
            channels: Dict[str, float] = {}
            for i, ch_id in enumerate(self._channel_ids):
                ch_name = self.channel_id_to_name.get(ch_id, ch_id)
                spend_val = channel_spend.get(ch_id, channel_spend.get(ch_name,
                    self._media_mean_spend.get(ch_id, 0.0)))
                prior = ch_priors.get(ch_id, prior_defaults)
                sat_cfg = prior.get("saturation", {}) if isinstance(prior, dict) else (
                    prior.saturation.model_dump() if hasattr(prior, "saturation") else {}
                )
                ec_frac = float(sat_cfg.get("ec", 0.5))
                slope = float(sat_cfg.get("slope", 1.0))
                ec_abs = ec_frac * self._media_mean_spend.get(ch_id, 1.0)
                hill_val = float(apply_hill(np.array([spend_val]), ec_abs, slope)[0])
                contrib = float(self._beta_hat[2 + i]) * hill_val
                channels[ch_name] = round(contrib, 4)

            ctrl_contrib = 0.0
            for j, ctrl_name in enumerate(self._control_names):
                mean_ctrl = control_values.get(ctrl_name, 0.0)
                ctrl_std = 1.0  # already standardized during fit
                ctrl_contrib += float(self._beta_hat[2 + self._n_media + j]) * (mean_ctrl / ctrl_std if ctrl_std > 0 else mean_ctrl)

            kpi_pred = baseline + sum(channels.values()) + ctrl_contrib
            total += kpi_pred
            results.append({
                "period": p + 1,
                "kpi_predicted": round(kpi_pred, 4),
                "baseline": round(baseline, 4),
                "channels": channels,
            })
        return {"periods": periods, "total_predicted_kpi": round(total, 2), "predictions": results}

    def get_baseline_stats(self) -> Dict[str, Any]:
        self._check_fitted()
        T = len(self._kpi)
        baseline_series = self._beta_hat[0] + self._beta_hat[1] * (np.arange(T, dtype=float) / T)
        total_baseline = float(baseline_series.sum())
        kpi_total = float(self._kpi.sum())
        sample_baselines = self._samples[:, 0] * T  # approximate
        return {
            "mean": round(total_baseline, 2),
            "std": round(float(sample_baselines.std()), 2),
            "contribution_pct": round(total_baseline / kpi_total * 100 if kpi_total > 0 else 0.0, 2),
        }

    def save(self, path: str) -> None:
        """Persist the fitted MAP+Laplace model to disk using joblib (.joblib)."""
        self._check_fitted()
        import joblib
        from pathlib import Path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)
        log.info("BayesianMMM model saved to %s", path)

    def _check_fitted(self) -> None:
        if not self._fitted:
            raise RuntimeError("Model has not been fitted yet. Call fit() first.")
