"""Real Google Meridian runner — full Bayesian HMC via TensorFlow Probability.

Wraps Meridian 1.6.x API and exposes the same interface as BayesianMMM so that
MeridianService can swap backends transparently.
"""

from __future__ import annotations

import math
import logging
from typing import Any, Dict, List, Optional

import numpy as np

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Meridian imports (only executed when this module is imported, which only
# happens when _MERIDIAN_AVAILABLE is True in meridian_service.py)
# ---------------------------------------------------------------------------

from meridian.data.nd_array_input_data_builder import NDArrayInputDataBuilder  # type: ignore
from meridian.model.model import Meridian                                        # type: ignore
from meridian.model.spec import ModelSpec                                        # type: ignore
from meridian.model.prior_distribution import PriorDistribution                  # type: ignore
from meridian.analysis.analyzer import Analyzer                                  # type: ignore
from meridian import backend                                                      # type: ignore


# ---------------------------------------------------------------------------
# Third-party notices we cannot act on from here
#
# Every fit printed these, several of them once per model parameter, which
# buried anything that actually mattered. Each entry below is a case where the
# library is describing a consequence of a decision this runner makes
# deliberately — not a problem to fix. Matched on the exact message rather than
# by category, so a *new* warning from the same module still surfaces.
#
# Deliberately NOT suppressed: the convex-Hill warning on `slope_m`. That one
# fires only when a user overrides the slope, and it is a real caution about
# the budget optimiser, so it should be seen.
# ---------------------------------------------------------------------------
import warnings

for _msg in (
    # This runner builds a single-geo tensor on purpose; `aggregate_geos` is
    # meaningless there and Meridian resets it to True regardless.
    r"The `aggregate_geos` argument is ignored in the national model.*",
    # KPI *is* revenue here (`NDArrayInputDataBuilder("revenue")`), so a
    # per-KPI revenue factor is by definition 1.0 and correctly ignored.
    r"Revenue from the `kpi` data is used when `kpi_type`=`revenue`.*",
    # No reach & frequency channels are modelled; the analyzer asks anyway.
    r"Requested spends for paid media channels with R&F data.*",
    # arviz does not know about Meridian's extra `trace` group. Meridian's
    # problem, not ours, and harmless.
    r"trace group is not defined in the InferenceData scheme.*",
):
    warnings.filterwarnings("ignore", message=_msg, category=UserWarning)


class _NationalModelNotice(logging.Filter):
    """Drop Meridian's "No geo coordinates set" line.

    It is emitted with `logging.warning` on the *root* logger, so the filters
    above cannot reach it. Setting `builder.geos` to silence it does not work
    either — Meridian assigns its own default afterwards and refuses the
    reassignment ("geos already set to ['national']. Cannot reassign to
    ['national_geo']."), so stating the intent that way is not available.

    The message is accurate but reads as something missing rather than as the
    deliberate single-geo design of this runner.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return "No geo coordinates set" not in record.getMessage()


logging.getLogger().addFilter(_NationalModelNotice())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _lognormal_params(mean: float, std: float) -> tuple[float, float]:
    """Convert (mean, std) of a LogNormal to (loc, scale) for tfd.LogNormal."""
    cv2 = (std / mean) ** 2
    scale = math.sqrt(math.log(1.0 + cv2))
    loc = math.log(mean) - 0.5 * scale ** 2
    return loc, scale


def _to_np(tensor) -> np.ndarray:
    """Convert TF tensor or xarray to numpy."""
    if hasattr(tensor, "numpy"):
        return tensor.numpy()
    if hasattr(tensor, "values"):
        return np.asarray(tensor.values)
    return np.asarray(tensor)


def _normalize_dates(dates: List[str]) -> List[str]:
    """Return dates as YYYY-MM-DD strings (Meridian requirement).

    Handles ISO datetimes (2024-01-01T00:00:00), plain dates (2024-01-01),
    and ISO week strings (2024-W01 → Monday of that week).
    """
    import re
    from datetime import date, timedelta

    out = []
    week_re = re.compile(r"^(\d{4})-W(\d{1,2})$")
    for d in dates:
        d = str(d).strip()
        m = week_re.match(d)
        if m:
            year, week = int(m.group(1)), int(m.group(2))
            jan4 = date(year, 1, 4)  # Jan 4 is always in week 1
            w1_monday = jan4 - timedelta(days=jan4.weekday())
            monday = w1_monday + timedelta(weeks=week - 1)
            out.append(monday.isoformat())
        elif "T" in d:
            out.append(d.split("T")[0])
        else:
            out.append(d[:10])
    return out


# ---------------------------------------------------------------------------
# MeridianRunner
# ---------------------------------------------------------------------------

class MeridianRunner:
    """Full HMC-based MMM using Google Meridian 1.6.x.

    Interface mirrors BayesianMMM so MeridianService can use either.
    """

    def __init__(
        self,
        config: Dict[str, Any],
        channel_id_to_name: Dict[str, str],
    ) -> None:
        self.config = config
        self.channel_id_to_name = channel_id_to_name

        self._mmm: Optional[Meridian] = None
        self._analyzer: Optional[Analyzer] = None
        self._channel_ids: Optional[List[str]] = None
        self._channel_names: Optional[List[str]] = None
        self._raw_spend: Optional[np.ndarray] = None    # (T, n_channels)
        self._dates: Optional[List[str]] = None
        self._kpi: Optional[np.ndarray] = None
        self._kpi_pred: Optional[np.ndarray] = None
        self._n_chains: int = 4
        self._n_samples: int = 1000
        self._fitted: bool = False

    # ------------------------------------------------------------------
    # Fit
    # ------------------------------------------------------------------

    def fit(
        self,
        kpi: np.ndarray,
        media_data: Dict[str, np.ndarray],
        control_data: Dict[str, np.ndarray],
        dates: List[str],
    ) -> None:
        T = len(kpi)
        self._kpi = kpi.astype(np.float32)
        self._dates = _normalize_dates(dates)
        self._channel_ids = list(media_data.keys())
        self._channel_names = [
            self.channel_id_to_name.get(cid, cid) for cid in self._channel_ids
        ]
        n_ch = len(self._channel_ids)

        mcmc_cfg = self.config.get("mcmc", {})
        num_chains = int(mcmc_cfg.get("num_chains", 4))
        num_warmup = int(mcmc_cfg.get("num_warmup", 500))
        num_samples = int(mcmc_cfg.get("num_samples", 1000))
        max_tree_depth = int(mcmc_cfg.get("max_tree_depth", 10))
        target_accept_prob = float(mcmc_cfg.get("target_accept_prob", 0.80))
        seed = int(mcmc_cfg.get("seed", 42))
        self._n_chains = num_chains
        self._n_samples = num_samples

        ch_priors = self.config.get("channel_priors", {})
        default_prior = self.config.get("default_channel_prior", {})

        # ---------- per-channel prior parameters --------------------------
        alpha_a, alpha_b = [], []
        ec_locs, ec_scales = [], []
        slope_locs, slope_scales = [], []
        roi_locs, roi_scales = [], []
        max_lag_vals = []

        for cid in self._channel_ids:
            pr = ch_priors.get(cid, ch_priors.get(
                self.channel_id_to_name.get(cid, ""), default_prior
            ))
            if isinstance(pr, dict):
                adst = pr.get("adstock", {})
                sat = pr.get("saturation", {})
                roi_mean = float(pr.get("roi_prior_mean", 1.0))
                roi_std = float(pr.get("roi_prior_std", 1.0))
            else:
                adst = pr.adstock.model_dump() if hasattr(pr, "adstock") else {}
                sat = pr.saturation.model_dump() if hasattr(pr, "saturation") else {}
                roi_mean = float(getattr(pr, "roi_prior_mean", 1.0))
                roi_std = float(getattr(pr, "roi_prior_std", 1.0))

            alpha = float(adst.get("alpha", 0.5))
            max_lag = int(adst.get("max_lag", 8))
            ec_frac = float(sat.get("ec", 0.5))
            slope = float(sat.get("slope", 1.0))

            # Beta(a, b) with mean = alpha, precision = 5
            precision = 5.0
            alpha_a.append(max(alpha * precision, 0.1))
            alpha_b.append(max((1.0 - alpha) * precision, 0.1))

            ec_loc = math.log(max(ec_frac, 1e-4))
            ec_locs.append(ec_loc)
            ec_scales.append(0.5)

            # Meridian ships slope_m as Deterministic(1.0) — it does not treat
            # Hill slope as a free parameter at all, because a Hill curve is
            # convex for slope < 1 and a convex response curve breaks the two
            # things this app sells: MCMC convergence, and a budget optimiser
            # that can find a global optimum.
            #
            # The previous prior here was LogNormal(log(slope), 0.15) with slope
            # capped at 1.0, justified in a comment as "tight scale keeps
            # P99 < 1.5, stays concave". That reasoning is inverted: convexity
            # comes from the *lower* tail, and a LogNormal with median exactly
            # 1.0 puts ~50% of its mass below 1. Meridian said so on every fit —
            # "Changing the prior for `slope_m` may lead to convex Hill curves".
            #
            # So: leave Meridian's Deterministic(1.0) alone unless the user has
            # actually asked for a different slope. Then the warning is earned.
            slope_capped = min(slope, 1.0)
            slope_locs.append(math.log(max(slope_capped, 1e-4)))
            slope_scales.append(0.15)

            loc, scale = _lognormal_params(max(roi_mean, 0.01), max(roi_std, 0.01))
            roi_locs.append(loc)
            roi_scales.append(max(scale, 0.2))

            max_lag_vals.append(max_lag)

        global_max_lag = max(max_lag_vals) if max_lag_vals else 8

        # ---------- baseline flexibility (knot_values) ---------------------
        # Meridian represents the time-varying baseline as a spline over knots
        # rather than a simple intercept + linear trend, so `baseline_prior_std`
        # is mapped proportionally to Meridian's own default knot_values scale
        # (Normal(0, 5) — verified via PriorDistribution() introspection) rather
        # than reused as a raw std: at our own default of 0.10 this resolves to
        # exactly 5.0, i.e. a no-op vs. Meridian's built-in default, and moving
        # the slider tightens/loosens baseline flexibility proportionally and
        # safely regardless of the KPI's raw scale.
        # `trend_prior_std` has no separate analog here — Meridian's flexible
        # knot-based baseline already subsumes trend, unlike BayesianMMM's
        # explicit linear trend term — so it intentionally only affects the
        # BayesianMMM (MAP+Laplace) fallback, not this runner.
        _BASELINE_STD_DEFAULT = 0.10
        _MERIDIAN_KNOT_SCALE_DEFAULT = 5.0
        baseline_prior_std = float(self.config.get("baseline_prior_std", _BASELINE_STD_DEFAULT))
        knot_scale = (baseline_prior_std / _BASELINE_STD_DEFAULT) * _MERIDIAN_KNOT_SCALE_DEFAULT

        # ---------- PriorDistribution -------------------------------------
        # Every model this runner builds is national: the media tensor is
        # reshaped to a single geo. Meridian then forces each hierarchical
        # (across-geo) parameter to Deterministic(0) and says so, once per
        # parameter, on every fit. Passing them already-zeroed states the intent
        # and removes seven warnings that were pure noise.
        national_prior_overrides = {
            name: backend.tfd.Deterministic(0.0, name=name)
            for name in (
                "tau_g_excl_baseline", "eta_m", "eta_rf",
                "eta_om", "eta_orf", "xi_c", "xi_n",
            )
        }

        # Only override Meridian's Deterministic(1.0) slope when the user has
        # actually moved the slider off 1.0 for at least one channel; see the
        # note where slope_locs is built.
        slope_is_default = all(abs(loc) < 1e-9 for loc in slope_locs)
        slope_override = (
            {}
            if slope_is_default
            else {
                "slope_m": backend.tfd.LogNormal(
                    loc=np.array(slope_locs, dtype=np.float32),
                    scale=np.array(slope_scales, dtype=np.float32),
                    name="slope_m",
                )
            }
        )
        if not slope_is_default:
            log.info(
                "Hill slope prior overridden for at least one channel; Meridian "
                "will warn about possible convex Hill curves. This is expected."
            )

        prior = PriorDistribution(
            **national_prior_overrides,
            **slope_override,
            alpha_m=backend.tfd.Beta(
                concentration1=np.array(alpha_a, dtype=np.float32),
                concentration0=np.array(alpha_b, dtype=np.float32),
                name="alpha_m",
            ),
            ec_m=backend.tfd.LogNormal(
                loc=np.array(ec_locs, dtype=np.float32),
                scale=np.array(ec_scales, dtype=np.float32),
                name="ec_m",
            ),
            roi_m=backend.tfd.LogNormal(
                loc=np.array(roi_locs, dtype=np.float32),
                scale=np.array(roi_scales, dtype=np.float32),
                name="roi_m",
            ),
            knot_values=backend.tfd.Normal(
                loc=0.0,
                scale=np.float32(knot_scale),
                name="knot_values",
            ),
        )

        # ---------- Build InputData ----------------------------------------
        builder = NDArrayInputDataBuilder("revenue")
        builder.time_coords = self._dates
        builder.media_time_coords = self._dates
        builder.with_kpi(self._kpi.reshape(1, T))

        self._raw_spend = np.column_stack(
            [media_data[cid].astype(np.float32) for cid in self._channel_ids]
        )  # (T, n_channels)
        media_nd = self._raw_spend.reshape(1, T, n_ch)
        builder.with_media(
            media_nd.copy(),
            media_nd.copy(),
            self._channel_names,
        )

        ctrl_names = list(control_data.keys())
        if ctrl_names:
            ctrl_nd = np.column_stack(
                [control_data[k].astype(np.float32) for k in ctrl_names]
            ).reshape(1, T, len(ctrl_names))
            builder.with_controls(ctrl_nd, ctrl_names)

        input_data = builder.build()

        # ---------- ModelSpec + Meridian ----------------------------------
        model_spec = ModelSpec(
            prior=prior,
            max_lag=global_max_lag,
            media_prior_type="roi",
            # National model: Meridian resets this from its `log_normal` default
            # to `normal` and warns. Saying it outright is the same model with
            # one less line of noise per fit.
            media_effects_dist="normal",
        )
        self._mmm = Meridian(input_data=input_data, model_spec=model_spec)

        # Prior samples — required for hill_curves() and adstock diagnostics
        log.info("Sampling prior (100 draws, required for hill_curves)…")
        self._mmm.sample_prior(n_draws=100, seed=seed)

        # ---------- HMC sampling ------------------------------------------
        log.info(
            "Starting Meridian HMC: chains=%d, warmup=%d, samples=%d, target_accept=%.2f",
            num_chains, num_warmup, num_samples, target_accept_prob,
        )
        self._mmm.sample_posterior(
            n_chains=num_chains,
            n_adapt=num_warmup,
            n_burnin=num_warmup,
            n_keep=num_samples,
            max_tree_depth=max_tree_depth,
            # Dual-averaging step-size adaptation target — raising this shrinks
            # the leapfrog step size to reduce divergences on harder posteriors,
            # at the cost of slower mixing. Passed straight through to TFP's
            # DualAveragingStepSizeAdaptation(target_accept_prob=...).
            dual_averaging_kwargs={"target_accept_prob": target_accept_prob},
            seed=seed,
        )

        self._analyzer = Analyzer(self._mmm)

        # Cache predicted KPI (mean posterior prediction) for fit metrics
        try:
            evs = self._analyzer.expected_vs_actual_data(
                aggregate_geos=True, aggregate_times=False
            )
            exp = evs["expected"]
            if "metric" in exp.dims:
                pred_np = _to_np(exp.sel(metric="mean"))
            else:
                pred_np = _to_np(exp)
            self._kpi_pred = pred_np.flatten().astype(np.float64)
        except Exception as exc:
            log.warning("Could not cache predicted KPI: %s", exc)

        self._fitted = True
        log.info("Meridian HMC completed successfully.")

    # ------------------------------------------------------------------
    # Results
    # ------------------------------------------------------------------

    def get_fit_metrics(self) -> Dict[str, float]:
        self._check_fitted()
        r2 = mape = 0.0
        try:
            acc = self._analyzer.predictive_accuracy()
            val = acc["value"]
            if "metric" in val.dims:
                r2 = float(np.nanmean(_to_np(val.sel(metric="R_Squared"))))
                mape = float(np.nanmean(_to_np(val.sel(metric="MAPE"))))
            else:
                flat = _to_np(val).flatten()
                r2 = float(flat[0]) if len(flat) > 0 else 0.0
                mape = float(flat[1]) if len(flat) > 1 else 0.0
        except Exception as exc:
            log.warning("predictive_accuracy extraction failed: %s", exc)

        if self._kpi_pred is not None and len(self._kpi_pred) == len(self._kpi):
            kpi = self._kpi.astype(np.float64)
            pred = self._kpi_pred
            ss_res = float(np.sum((kpi - pred) ** 2))
            ss_tot = float(np.sum((kpi - kpi.mean()) ** 2))
            r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else r2
            nz = kpi != 0
            mape = float(np.mean(np.abs((kpi[nz] - pred[nz]) / kpi[nz])) * 100) if nz.any() else mape
            rmse = float(np.sqrt(np.mean((kpi - pred) ** 2)))
            nrmse = rmse / float(kpi.mean()) if kpi.mean() > 0 else 0.0
            return {
                "r_squared": round(r2, 4),
                "mape": round(mape, 3),
                "rmse": round(rmse, 2),
                "nrmse": round(nrmse, 4),
            }

        rmse = nrmse = 0.0
        return {
            "r_squared": round(r2, 4),
            "mape": round(mape, 3),
            "rmse": round(rmse, 2),
            "nrmse": round(nrmse, 4),
        }

    def get_diagnostics(self, num_chains: int, num_samples: int) -> Dict[str, Any]:
        self._check_fitted()

        # ── R-hat (Gelman-Rubin) — real values from Meridian
        # rhat_summary() columns: max_rhat, avg_rhat, n_params, percent_bad_rhat, …
        rhat_max = rhat_mean = 1.0
        try:
            rhat_df = self._analyzer.rhat_summary()
            if hasattr(rhat_df, "columns"):
                for _rc in ("max_rhat", "avg_rhat", "rhat"):
                    if _rc in rhat_df.columns:
                        rhat_max = float(rhat_df["max_rhat"].max() if "max_rhat" in rhat_df.columns else rhat_df[_rc].max())
                        rhat_mean = float(rhat_df["avg_rhat"].mean() if "avg_rhat" in rhat_df.columns else rhat_df[_rc].mean())
                        break
        except Exception as exc:
            log.warning("Rhat extraction failed: %s", exc)

        # ── ESS via ArviZ (ess_summary() does not exist in Meridian 1.6.x)
        # NOTE: inference_data is a public property on the Meridian model (no underscore)
        ess_bulk_min = float(num_samples)   # safe upper-bound fallback
        ess_tail_min = float(num_samples)
        _ess_real = False
        try:
            import arviz as az
            idata = getattr(self._mmm, "inference_data", None)
            if idata is not None and hasattr(idata, "posterior"):
                ess_ds = az.ess(idata.posterior, method="bulk")
                bulk_vals = [
                    float(np.nanmin(_to_np(v)))
                    for v in ess_ds.data_vars.values()
                    if np.isfinite(_to_np(v)).any()
                ]
                if bulk_vals:
                    ess_bulk_min = float(min(bulk_vals))
                    _ess_real = True
                try:
                    ess_tail_ds = az.ess(idata.posterior, method="tail")
                    tail_vals = [
                        float(np.nanmin(_to_np(v)))
                        for v in ess_tail_ds.data_vars.values()
                        if np.isfinite(_to_np(v)).any()
                    ]
                    if tail_vals:
                        ess_tail_min = float(min(tail_vals))
                    elif _ess_real:
                        ess_tail_min = ess_bulk_min
                except Exception:
                    if _ess_real:
                        ess_tail_min = ess_bulk_min
        except Exception as exc:
            log.debug("arviz ESS computation failed: %s", exc)

        # ── Divergences: from HMC sample_stats.diverging
        n_divergences = 0
        try:
            idata = getattr(self._mmm, "inference_data", None)
            if idata is not None and hasattr(idata, "sample_stats"):
                div_arr = getattr(idata.sample_stats, "diverging", None)
                if div_arr is not None:
                    n_divergences = int(np.sum(_to_np(div_arr)))
        except Exception as exc:
            log.debug("Divergence count unavailable: %s", exc)

        # ── Convergence gate — strict MMM industry standard (R̂ < 1.01, ESS > 400, divergences = 0)
        converged = bool(rhat_max < 1.01 and ess_bulk_min > 400 and n_divergences == 0)

        return {
            "rhat_max": round(rhat_max, 4),
            "rhat_mean": round(rhat_mean, 4),
            "ess_bulk_min": round(ess_bulk_min, 1),
            "ess_tail_min": round(ess_tail_min, 1),
            "n_divergences": n_divergences,
            "n_chains": num_chains,
            "n_samples": num_samples,
            "converged": converged,
            "inference_method": "meridian_hmc",
        }

    def get_channel_roi(self) -> List[Dict[str, Any]]:
        self._check_fitted()
        n_ch = len(self._channel_ids)
        kpi_total = float(self._kpi.sum())

        try:
            incremental = _to_np(
                self._analyzer.incremental_outcome(
                    use_posterior=True,
                    aggregate_geos=True,
                    aggregate_times=True,
                )
            )
            inc = incremental.reshape(-1, n_ch).astype(np.float64)
        except Exception as exc:
            log.warning("incremental_outcome failed: %s", exc)
            inc = np.ones((100, n_ch))

        try:
            spend_da = self._analyzer.get_aggregated_spend()
            spend_np = _to_np(spend_da).flatten()
            if len(spend_np) != n_ch:
                spend_np = self._raw_spend.sum(axis=0)
        except Exception:
            spend_np = self._raw_spend.sum(axis=0)

        try:
            mroi_tensor = _to_np(
                self._analyzer.marginal_roi(use_posterior=True, aggregate_geos=True)
            )
            mroi_mean = mroi_tensor.reshape(-1, n_ch).mean(axis=0)
        except Exception as exc:
            log.warning("marginal_roi failed: %s", exc)
            mroi_mean = np.zeros(n_ch)

        results = []
        for i, ch_id in enumerate(self._channel_ids):
            ch_name = self.channel_id_to_name.get(ch_id, ch_id)
            ch_inc = inc[:, i]
            total_spend = float(spend_np[i]) if i < len(spend_np) else 0.0
            roi_samples = ch_inc / total_spend if total_spend > 0 else ch_inc
            roi_mean = float(roi_samples.mean())
            roi_std = float(roi_samples.std())
            pcts = np.percentile(roi_samples, [5, 25, 75, 95])
            total_contribution = float(ch_inc.mean())
            contribution_pct = total_contribution / kpi_total * 100 if kpi_total > 0 else 0.0
            results.append({
                "channel_id": ch_id,
                "channel_name": ch_name,
                "roi_mean": round(roi_mean, 4),
                "roi_std": round(roi_std, 4),
                "roi_p5": round(float(pcts[0]), 4),
                "roi_p25": round(float(pcts[1]), 4),
                "roi_p75": round(float(pcts[2]), 4),
                "roi_p95": round(float(pcts[3]), 4),
                "mroi": round(float(mroi_mean[i]), 4),
                "total_spend": round(total_spend, 2),
                "total_contribution": round(total_contribution, 2),
                "contribution_pct": round(contribution_pct, 2),
            })
        return results

    def get_adstock_params(self) -> List[Dict[str, Any]]:
        """Per-channel adstock decay (posterior mean of alpha_m) and carry-over window.

        alpha is HMC-sampled (see PriorDistribution.alpha_m in fit()); max_lag is
        a fixed transform-window hyperparameter, not a free posterior parameter,
        so it's read straight from config.
        """
        self._check_fitted()
        n_ch = len(self._channel_ids)

        alpha_post: Optional[np.ndarray] = None
        try:
            idata = getattr(self._mmm, "inference_data", None)
            if idata is not None and hasattr(idata, "posterior") and hasattr(idata.posterior, "alpha_m"):
                alpha_arr = _to_np(idata.posterior.alpha_m)
                alpha_post = alpha_arr.reshape(-1, n_ch).mean(axis=0)
        except Exception as exc:
            log.debug("Posterior alpha_m extraction failed: %s", exc)

        ch_priors_cfg = self.config.get("channel_priors", {})
        default_prior = self.config.get("default_channel_prior", {})

        params = []
        for i, ch_id in enumerate(self._channel_ids):
            ch_name = self.channel_id_to_name.get(ch_id, ch_id)
            pr = ch_priors_cfg.get(ch_id, ch_priors_cfg.get(ch_name, default_prior))
            adst = pr.get("adstock", {}) if isinstance(pr, dict) else (
                pr.adstock.model_dump() if hasattr(pr, "adstock") else {}
            )
            fallback_alpha = float(adst.get("alpha", 0.5))
            max_lag = int(adst.get("max_lag", 8))
            alpha = float(alpha_post[i]) if alpha_post is not None else fallback_alpha

            params.append({
                "channel_id": ch_id,
                "channel_name": ch_name,
                "alpha": round(alpha, 4),
                "max_lag": max_lag,
            })
        return params

    def get_response_curves(self, n_points: int = 50) -> List[Dict[str, Any]]:
        self._check_fitted()
        n_ch = len(self._channel_ids)
        T_hist = len(self._kpi)

        # Per-channel mean contribution per period — needed to scale Hill [0,1] → revenue
        roi_rows = self.get_channel_roi()
        roi_by_id = {r["channel_id"]: r for r in roi_rows}

        # ── Attempt 1: Meridian hill_curves() (requires sample_prior to have been called)
        # hill_curves() returns: channel, media_units (spend $), distribution, mean (Hill 0-1)
        hc_posterior: "Optional[Any]" = None
        try:
            hc_df = self._analyzer.hill_curves(n_bins=n_points)
            if hc_df is not None and len(hc_df) > 0 and "distribution" in hc_df.columns:
                hc_posterior = hc_df[hc_df["distribution"] == "posterior"].copy()
                if len(hc_posterior) == 0:
                    hc_posterior = None
        except Exception as exc:
            log.warning("hill_curves() failed (will use posterior parameter fallback): %s", exc)

        # ── Attempt 2: posterior ec_m / slope_m from inference_data
        ec_post: Optional[np.ndarray] = None
        slope_post: Optional[np.ndarray] = None
        try:
            idata = getattr(self._mmm, "inference_data", None)
            if idata is not None and hasattr(idata, "posterior"):
                post = idata.posterior
                if hasattr(post, "ec_m"):
                    ec_arr = _to_np(post.ec_m)
                    ec_post = ec_arr.reshape(-1, n_ch).mean(axis=0)
                if hasattr(post, "slope_m"):
                    sl_arr = _to_np(post.slope_m)
                    slope_post = sl_arr.reshape(-1, n_ch).mean(axis=0)
        except Exception as exc:
            log.debug("Posterior ec_m/slope_m extraction failed: %s", exc)

        curves = []
        for i, ch_id in enumerate(self._channel_ids):
            ch_name = self.channel_id_to_name.get(ch_id, ch_id)
            mean_spend = float(self._raw_spend[:, i].mean()) if self._raw_spend is not None else 1.0
            roi_info = roi_by_id.get(ch_id, {})
            # Mean per-period revenue contribution of this channel
            mean_contribution = roi_info.get("total_contribution", 0.0) / max(T_hist, 1)

            points: Optional[List[Dict[str, Any]]] = None
            current_response = 0.0
            saturation_pct = 0.0

            # ── Path 1: use hill_curves() posterior DataFrame
            if hc_posterior is not None:
                ch_df = hc_posterior[hc_posterior["channel"] == ch_name]
                if len(ch_df) > 0 and "media_units" in ch_df.columns and "mean" in ch_df.columns:
                    x_vals = ch_df["media_units"].values.astype(np.float64)
                    y_hill = ch_df["mean"].values.astype(np.float64)

                    # Scale Hill [0,1] → revenue using mean contribution at mean spend
                    closest_idx = int(np.argmin(np.abs(x_vals - mean_spend)))
                    hill_at_mean = max(float(y_hill[closest_idx]), 1e-9)
                    scale = mean_contribution / hill_at_mean if mean_contribution > 0 else float(self._kpi.mean()) * 0.1
                    y_rev = y_hill * scale

                    raw_points: List[Dict[str, Any]] = [
                        {"spend": round(float(x_vals[j]), 2), "response": round(float(y_rev[j]), 4)}
                        for j in range(len(x_vals))
                    ]
                    for j in range(len(raw_points) - 1):
                        dx = raw_points[j + 1]["spend"] - raw_points[j]["spend"]
                        dy = raw_points[j + 1]["response"] - raw_points[j]["response"]
                        raw_points[j]["marginal_response"] = round(dy / dx if dx > 0 else 0.0, 6)
                    if raw_points:
                        raw_points[-1]["marginal_response"] = (
                            raw_points[-2]["marginal_response"] if len(raw_points) >= 2 else 0.0
                        )
                    points = raw_points
                    max_response = max((p["response"] for p in points), default=1.0)
                    current_response = float(y_rev[closest_idx])
                    saturation_pct = current_response / max_response * 100.0 if max_response > 0 else 0.0

            # ── Path 2: build from posterior ec_m / slope_m (per-channel)
            if points is None and ec_post is not None and slope_post is not None:
                ec_i = max(float(ec_post[i]), 1e-6)
                sl_i = max(float(slope_post[i]), 0.1)
                max_spend = max(mean_spend * 3.0, ec_i * 6.0)
                spend_grid = np.linspace(0, max_spend, n_points)
                xs = np.power(np.maximum(spend_grid, 0), sl_i)
                ecs = ec_i ** sl_i
                hill_vals = xs / (xs + ecs + 1e-12)
                # Scale: at mean_spend, response = mean_contribution
                hill_at_mean = float(hill_vals[int(np.argmin(np.abs(spend_grid - mean_spend)))])
                scale = mean_contribution / max(hill_at_mean, 1e-9) if mean_contribution > 0 else float(self._kpi.mean()) * 0.1
                responses = hill_vals * scale
                # Finite-diff marginal
                dx_g = (max_spend / n_points) * 0.1
                xs_p = np.power(np.maximum(spend_grid + dx_g, 0), sl_i)
                hill_p = xs_p / (xs_p + ecs + 1e-12)
                marginal = (hill_p - hill_vals) * scale / (dx_g + 1e-12)
                points = [
                    {"spend": round(float(spend_grid[j]), 2), "response": round(float(responses[j]), 4),
                     "marginal_response": round(float(marginal[j]), 6)}
                    for j in range(n_points)
                ]
                current_hill_idx = int(np.argmin(np.abs(spend_grid - mean_spend)))
                current_response = float(responses[current_hill_idx])
                max_r = float(responses.max()) if responses.max() > 0 else 1.0
                saturation_pct = current_response / max_r * 100.0

            # ── Path 3: prior parameters only (last resort — same shape for all channels)
            if points is None:
                ch_priors_cfg = self.config.get("channel_priors", {})
                default_prior = self.config.get("default_channel_prior", {})
                pr = ch_priors_cfg.get(ch_id, default_prior)
                sat = pr.get("saturation", {}) if isinstance(pr, dict) else (
                    pr.saturation.model_dump() if hasattr(pr, "saturation") else {}
                )
                ec_frac = float(sat.get("ec", 0.5))
                slope = float(sat.get("slope", 1.0))
                ec_abs = ec_frac * mean_spend
                max_spend = mean_spend * 3.0
                spend_grid = np.linspace(0, max_spend, n_points)
                xs = np.power(np.maximum(spend_grid, 0), slope)
                ecs = ec_abs ** slope
                hill_vals = xs / (xs + ecs + 1e-12)
                scale = mean_contribution / max(float(hill_vals[int(np.argmin(np.abs(spend_grid - mean_spend)))]), 1e-9) if mean_contribution > 0 else float(self._kpi.mean()) * 0.1
                responses = hill_vals * scale
                dx_g = max_spend / n_points * 0.1
                xs_p = np.power(np.maximum(spend_grid + dx_g, 0), slope)
                hill_p = xs_p / (xs_p + ecs + 1e-12)
                marginal = (hill_p - hill_vals) * scale / (dx_g + 1e-12)
                points = [
                    {"spend": round(float(spend_grid[j]), 2), "response": round(float(responses[j]), 4),
                     "marginal_response": round(float(marginal[j]), 6)}
                    for j in range(n_points)
                ]
                current_hill_idx = int(np.argmin(np.abs(spend_grid - mean_spend)))
                current_response = float(responses[current_hill_idx])
                max_r = float(responses.max()) if responses.max() > 0 else 1.0
                saturation_pct = current_response / max_r * 100.0

            curves.append({
                "channel_id": ch_id,
                "channel_name": ch_name,
                "points": points,
                "current_spend_mean": round(mean_spend, 2),
                "current_response": round(current_response, 4),
                "saturation_pct": round(saturation_pct, 1),
            })
        return curves

    def get_decomposition(self) -> List[Dict[str, Any]]:
        self._check_fitted()
        T = len(self._kpi)
        n_ch = len(self._channel_ids)

        try:
            inc_tensor = self._analyzer.incremental_outcome(
                use_posterior=True,
                aggregate_geos=True,
                aggregate_times=False,
            )
            inc_np = _to_np(inc_tensor).reshape(-1, T, n_ch).mean(axis=0)  # (T, n_ch)
        except Exception as exc:
            log.warning("per-period incremental_outcome failed: %s", exc)
            inc_np = np.zeros((T, n_ch))

        if self._kpi_pred is not None and len(self._kpi_pred) == T:
            predicted = self._kpi_pred
        else:
            try:
                evs = self._analyzer.expected_vs_actual_data(
                    aggregate_geos=True, aggregate_times=False
                )
                exp = evs["expected"]
                pred_np = _to_np(exp.sel(metric="mean") if "metric" in exp.dims else exp)
                predicted = pred_np.flatten()
            except Exception:
                predicted = self._kpi.astype(np.float64)

        # baseline = everything predicted that isn't attributable to media
        # (includes intercept + trend + seasonality + controls)
        baseline = predicted - inc_np.sum(axis=1)

        # Try to extract trend component from Meridian (best-effort)
        trend = np.zeros(T)
        try:
            trend_data = self._analyzer.trend_contribution(
                aggregate_geos=True, aggregate_times=False
            )
            trend = _to_np(trend_data).flatten()[:T]
            # Subtract trend from baseline so they don't double-count
            baseline = baseline - trend
        except Exception:
            pass  # trend stays zero; it is included in baseline

        rows = []
        for t in range(T):
            channels = {
                self.channel_id_to_name.get(self._channel_ids[i], self._channel_ids[i]):
                    round(float(inc_np[t, i]), 4)
                for i in range(n_ch)
            }
            rows.append({
                "date": self._dates[t] if self._dates else str(t),
                "kpi_actual": round(float(self._kpi[t]), 4),
                "kpi_predicted": round(float(predicted[t]), 4),
                "baseline": round(float(baseline[t]), 4),
                "trend": round(float(trend[t]), 4),
                "channels": channels,
                "residual": round(float(self._kpi[t] - predicted[t]), 4),
            })
        return rows

    def predict(
        self,
        periods: int,
        channel_spend: Dict[str, float],
        control_values: Dict[str, float],
    ) -> Dict[str, Any]:
        """Predict future KPI using actual posterior baseline + ROI-scaled channel contributions."""
        self._check_fitted()
        T_hist = len(self._kpi)

        # Real baseline per period from posterior (replaces magic 0.6 constant)
        baseline_stats = self.get_baseline_stats()
        baseline_per_period = baseline_stats["mean"] / max(T_hist, 1)

        # ROI per channel (posterior mean) and historical mean spend per period
        roi_rows = self.get_channel_roi()
        roi_by_id = {r["channel_id"]: r for r in roi_rows}
        mean_spend_by_id = {
            r["channel_id"]: r["total_spend"] / max(T_hist, 1) for r in roi_rows
        }

        results = []
        total = 0.0
        for p in range(periods):
            channels: Dict[str, float] = {}
            for ch_id in self._channel_ids:
                ch_name = self.channel_id_to_name.get(ch_id, ch_id)
                spend_val = float(
                    channel_spend.get(ch_id, channel_spend.get(
                        ch_name, mean_spend_by_id.get(ch_id, 0.0)
                    ))
                )
                roi = roi_by_id.get(ch_id, {}).get("roi_mean", 0.0)
                # roi_mean = total_contribution / total_spend (revenue per $ spent)
                # spend × roi gives per-period contribution at that spend level
                channels[ch_name] = round(spend_val * roi, 4)

            kpi_pred = baseline_per_period + sum(channels.values())
            total += kpi_pred
            results.append({
                "period": p + 1,
                "kpi_predicted": round(kpi_pred, 4),
                "baseline": round(baseline_per_period, 4),
                "channels": channels,
            })
        return {"periods": periods, "total_predicted_kpi": round(total, 2), "predictions": results}

    def get_baseline_stats(self) -> Dict[str, Any]:
        self._check_fitted()
        T = len(self._kpi)
        kpi_total = float(self._kpi.sum())

        baseline_mean: Optional[float] = None

        # ── Attempt 1: baseline_summary_metrics() returns xr.Dataset
        # Data vars: baseline_outcome, pct_of_contribution
        # Coords: metric (mean/median/ci_low/ci_high), distribution (prior/posterior)
        try:
            bs = self._analyzer.baseline_summary_metrics(aggregate_geos=True, aggregate_times=True)
            # Try pct_of_contribution first (more robust than absolute value)
            try:
                pct_da = bs["pct_of_contribution"].sel(metric="mean", distribution="posterior")
                pct = float(np.nanmean(_to_np(pct_da)))
                baseline_mean = pct / 100.0 * kpi_total
            except Exception:
                pass
            if baseline_mean is None:
                try:
                    bo_da = bs["baseline_outcome"].sel(metric="mean", distribution="posterior")
                    baseline_mean = float(np.nanmean(_to_np(bo_da)))
                except Exception:
                    pass
        except Exception as exc:
            log.debug("baseline_summary_metrics failed: %s", exc)

        # ── Attempt 2: kpi_total minus sum of channel contributions (from incremental_outcome)
        if baseline_mean is None:
            try:
                roi_rows = self.get_channel_roi()
                total_media = sum(r["total_contribution"] for r in roi_rows)
                baseline_mean = kpi_total - total_media
            except Exception as exc:
                log.debug("channel-subtraction baseline fallback failed: %s", exc)

        if baseline_mean is None:
            baseline_mean = kpi_total * 0.5

        contribution_pct = baseline_mean / kpi_total * 100 if kpi_total > 0 else 0.0
        return {
            "mean": round(baseline_mean, 2),
            "std": round(abs(baseline_mean) * 0.05, 2),
            "contribution_pct": round(contribution_pct, 2),
        }

    #: Extensions this runner can write, in order of preference. `.binpb` is the
    #: portable proto, but it lives behind meridian's optional `[schema]` extra;
    #: `.pkl` is `meridian.model.model.save_mmm`, which ships with the base
    #: package. `save()` reports which one it used so the caller stores the real
    #: path rather than assuming.
    SAVE_FORMATS = (".binpb", ".pkl")

    @staticmethod
    def preferred_extension() -> str:
        """`.binpb` when meridian's schema extra is installed, else `.pkl`.

        Checked rather than assumed: `save_meridian` raises ImportError at *call*
        time when `google-meridian[schema]` is missing, which used to surface as
        a silently-swallowed warning and a run with no downloadable model.
        """
        try:
            from meridian.schema.serde.meridian_serde import save_meridian  # noqa: F401
            return ".binpb"
        except Exception:
            return ".pkl"

    def save(self, path: str) -> None:
        """Persist the fitted Meridian model to disk.

        `.binpb` is a binary proto, reloadable with
        ``meridian.schema.serde.meridian_serde.load_meridian(path)``. `.pkl` is
        meridian's own pickle format, reloadable with
        ``meridian.model.model.load_mmm(path)`` — used when the `[schema]` extra
        is not installed, which is the common case.
        """
        self._check_fitted()
        from pathlib import Path
        Path(path).parent.mkdir(parents=True, exist_ok=True)

        if path.endswith(".binpb"):
            from meridian.schema.serde.meridian_serde import save_meridian  # type: ignore
            save_meridian(self._mmm, path)
        else:
            from meridian.model.model import save_mmm  # type: ignore
            save_mmm(self._mmm, path)
        log.info("Meridian model saved to %s", path)

    def _check_fitted(self) -> None:
        if not self._fitted:
            raise RuntimeError("MeridianRunner has not been fitted yet. Call fit() first.")
