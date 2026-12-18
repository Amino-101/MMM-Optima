"""Saturation-aware scenario simulation and budget optimisation engine.

Works entirely from stored model results (response_curves, channel_roi,
baseline, decomposition, adstock_params) — no re-fitting. Key math:

  Hill(x; K, alpha, ec50)  =  K * x^alpha / (x^alpha + ec50^alpha)

  - K      = asymptotic maximum response
  - alpha  = shape / slope of the saturation curve
  - ec50   = half-saturation spend

We fit these three parameters per channel from the (spend, response) points
already stored in MongoDB after model training, then use them as the
objective function for SLSQP budget optimisation.

Prediction intervals are derived from the posterior ROI percentiles
(roi_p5 / roi_p95) stored alongside each channel's ROI stats, scaled
to the new spend level via the Hill ratio.

On top of the base Hill saturation model, `simulate()` also models:
  - trend + seasonality-extrapolated baseline (falls back to a flat
    historical average when there isn't enough history for it)
  - geometric adstock carry-over between periods, seeded from real
    historical spend when the caller supplies it
  - per-channel media cost/price drift (discounts effective spend)
  - explicit per-period spend schedules (ramps), not just one flat number

`optimize()` treats allocation as a steady-state policy (one spend number
per channel repeated every period), so carry-over is applied via the
closed-form geometric-series multiplier instead of needing history, and
cost drift is evaluated at the horizon midpoint.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import optimize as sopt
from scipy.optimize import curve_fit

from app.models.forecasting.enums import OptimizationType

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Hill function helpers
# ---------------------------------------------------------------------------

def _hill(x: np.ndarray, K: float, alpha: float, ec50: float) -> np.ndarray:
    """Hill saturation curve: K * x^alpha / (x^alpha + ec50^alpha)."""
    xa = np.power(np.maximum(x, 0.0), alpha)
    ec50a = max(ec50, 1e-12) ** alpha
    return K * xa / (xa + ec50a + 1e-12)


def fit_hill(
    spend: np.ndarray,
    response: np.ndarray,
) -> Tuple[float, float, float]:
    """Fit Hill(K, alpha, ec50) to stored (spend, response) pairs.

    Falls back to a quasi-linear proxy (very large ec50) if scipy.curve_fit
    fails to converge — keeps the engine running in all edge cases.

    Returns (K, alpha, ec50).
    """
    K0 = float(np.max(response)) * 1.5 or 1.0
    alpha0 = 1.0
    pos = spend[spend > 0]
    ec50_0 = float(np.median(pos)) if len(pos) > 0 else 1.0

    try:
        popt, _ = curve_fit(
            _hill,
            spend,
            response,
            p0=[K0, alpha0, ec50_0],
            bounds=([1e-12, 0.05, 1e-12], [np.inf, 5.0, np.inf]),
            maxfev=8000,
        )
        return float(popt[0]), float(popt[1]), float(popt[2])
    except Exception:
        # Linear proxy: ec50 >> spend → Hill ≈ (K / ec50) * x
        return K0, 1.0, ec50_0 * 1e4


# ---------------------------------------------------------------------------
# Per-channel metadata
# ---------------------------------------------------------------------------

@dataclass
class _ChannelMeta:
    channel_id: str
    channel_name: str
    K: float
    alpha: float
    ec50: float
    current_spend: float   # mean historical spend per period
    roi_mean: float
    roi_p5: float          # posterior 5th percentile (lower uncertainty bound)
    roi_p95: float         # posterior 95th percentile (upper uncertainty bound)
    adstock_alpha: float = 0.0   # geometric decay per period (0 = no carry-over)
    adstock_max_lag: int = 0     # carry-over window in periods


@dataclass
class _HistDecompRow:
    date: datetime
    baseline: float   # trend-free (both runners subtract trend before storing)
    trend: float


# ---------------------------------------------------------------------------
# ScenarioEngine
# ---------------------------------------------------------------------------

class ScenarioEngine:
    """Drives scenario simulation and budget optimisation from stored results.

    Parameters
    ----------
    model_results:
        The ``results`` sub-document from an mmm_model MongoDB document.
        Requires ``response_curves``, ``channel_roi``, and ``baseline``.
        ``decomposition`` and ``adstock_params`` are optional — when absent,
        baseline extrapolation falls back to flat and carry-over is disabled
        for the affected channels (older runs trained before those fields
        existed).
    settings:
        Optional ``ScenarioAssumptions`` (see ``app.schemas.forecasting.scenario``)
        — the scenario's own non-spend assumptions (baseline method, organic
        growth rate, cost drift default, channel weight default, carry-over
        toggle, ...), passed straight through from the request that created
        this scenario/optimisation. Deliberately scenario-scoped, not
        account-level state — two scenarios should only differ by what their
        spend plans actually test. When omitted, the schema's own hard
        defaults (no cost drift, no growth, weight 1.0, carry-over on, 2
        seasonal cycles required) are used.
    """

    def __init__(self, model_results: Dict[str, Any], settings: Optional[Any] = None) -> None:
        self._results = model_results
        self._settings = settings
        self._channels: List[_ChannelMeta] = []
        self._baseline_per_period = 0.0
        self._n_periods_hist = 1
        self._decomp: List[_HistDecompRow] = []
        self._parse_results()

    # ------------------------------------------------------------------
    # Initialisation
    # ------------------------------------------------------------------

    def _parse_results(self) -> None:
        curves = self._results.get("response_curves") or []
        roi_index = {r["channel_id"]: r for r in (self._results.get("channel_roi") or [])}
        adstock_index = {a["channel_id"]: a for a in (self._results.get("adstock_params") or [])}
        baseline = self._results.get("baseline") or {}
        decomp = self._results.get("decomposition") or []

        self._n_periods_hist = max(len(decomp), 1)
        self._baseline_per_period = float(baseline.get("mean", 0.0)) / self._n_periods_hist

        for row in decomp:
            try:
                self._decomp.append(_HistDecompRow(
                    date=datetime.strptime(row["date"][:10], "%Y-%m-%d"),
                    baseline=float(row.get("baseline", 0.0)),
                    trend=float(row.get("trend", 0.0)),
                ))
            except (KeyError, ValueError):
                continue

        for c in curves:
            ch_id = c["channel_id"]
            pts = c.get("points") or []
            if not pts:
                continue
            spend_arr = np.array([p["spend"] for p in pts], dtype=float)
            resp_arr = np.array([p["response"] for p in pts], dtype=float)
            K, alpha, ec50 = fit_hill(spend_arr, resp_arr)

            roi_data = roi_index.get(ch_id, {})
            roi_mean = float(roi_data.get("roi_mean", 0.0))
            adst = adstock_index.get(ch_id, {})
            # Default uncertainty: ±30 % if percentiles are missing
            self._channels.append(_ChannelMeta(
                channel_id=ch_id,
                channel_name=c["channel_name"],
                K=K, alpha=alpha, ec50=ec50,
                current_spend=float(c.get("current_spend_mean", 0.0)),
                roi_mean=roi_mean,
                roi_p5=float(roi_data.get("roi_p5", roi_mean * 0.7)),
                roi_p95=float(roi_data.get("roi_p95", roi_mean * 1.3)),
                adstock_alpha=float(adst.get("alpha", 0.0)),
                adstock_max_lag=int(adst.get("max_lag", 0)),
            ))

        log.debug("ScenarioEngine: %d channels loaded.", len(self._channels))

    @property
    def channel_ids(self) -> List[str]:
        return [c.channel_id for c in self._channels]

    # ------------------------------------------------------------------
    # Core Hill evaluation
    # ------------------------------------------------------------------

    def _contrib(self, meta: _ChannelMeta, spend: float) -> float:
        """Saturation-aware contribution for one channel at a given (already
        carry-over/drift-adjusted) effective spend."""
        return float(_hill(np.array([spend]), meta.K, meta.alpha, meta.ec50)[0])

    def _marginal_roi(self, meta: _ChannelMeta, spend: float, chain_scale: float = 1.0) -> float:
        """Marginal KPI per unit of raw channel spend = d(Hill)/d(spend).

        ``spend`` is the effective (already-scaled) spend fed to Hill();
        ``chain_scale`` is d(effective_spend)/d(raw_spend) — 1.0 unless a
        constant carry-over/drift multiplier is in play (see optimize()),
        in which case the chain rule requires multiplying through by it.

        Derived analytically:
            Hill'(x) = K * alpha * ec50^alpha * x^(alpha-1) / (x^alpha + ec50^alpha)^2

        At the optimal budget-constrained allocation, this value should be equal
        across all channels not pinned against a bound — this is the KKT
        equimarginal condition (the last dollar spent on any channel yields the
        same incremental KPI). Reporting it lets practitioners verify optimality
        and explain reallocation decisions to clients.
        """
        x = max(spend, 1e-9)
        xa = x ** meta.alpha
        ec50a = meta.ec50 ** meta.alpha
        hill_prime = meta.K * meta.alpha * ec50a * (x ** (meta.alpha - 1)) / ((xa + ec50a) ** 2 + 1e-24)
        return float(hill_prime) * chain_scale

    def _resolve_spend(self, spend_plan: Dict[str, float]) -> Dict[str, float]:
        """Resolve spend values accepting either channel_id or channel_name.

        Falls back to current historical spend for unmapped channels.
        """
        resolved: Dict[str, float] = {}
        for m in self._channels:
            resolved[m.channel_id] = float(
                spend_plan.get(m.channel_id,
                spend_plan.get(m.channel_name, m.current_spend))
            )
        return resolved

    def _resolve_channel_scalar(
        self,
        overrides: Optional[Dict[str, Dict[str, Any]]],
        key: str,
        default: float,
    ) -> Dict[str, float]:
        """Pull a per-channel scalar (weight, cost_inflation_rate, ...) out of
        an overrides dict keyed by channel_id or channel_name, falling back to
        ``default`` (typically the account setting) when absent."""
        out: Dict[str, float] = {}
        for m in self._channels:
            entry = None
            if overrides:
                entry = overrides.get(m.channel_id) or overrides.get(m.channel_name)
            value = entry.get(key) if entry else None
            out[m.channel_id] = float(value) if value is not None else default
        return out

    # ------------------------------------------------------------------
    # Carry-over / cost-drift helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _carryover_factor(alpha: float, max_lag: int) -> float:
        """Steady-state geometric-series multiplier: Σ alpha^k for k=0..max_lag."""
        if alpha <= 0 or max_lag <= 0:
            return 1.0
        a = min(alpha, 0.999999)
        return float((1 - a ** (max_lag + 1)) / (1 - a))

    @staticmethod
    def _cost_drift_multiplier(rate: float, period_index: float, periods_per_year: float) -> float:
        """Effective-spend discount from cumulative media cost/price inflation.

        Rising cost-per-unit means the same nominal dollar buys less, which we
        model as shrinking effective spend before it hits the Hill curve.
        """
        if rate == 0.0 or periods_per_year <= 0:
            return 1.0
        # rate <= -1 would mean cost falling to zero or below. Guard the base
        # away from 0 so the exponentiation can't divide by zero or go complex
        # (schemas clamp this too — this keeps the maths total either way).
        base = max(1.0 + rate, 1e-9)
        return float(1.0 / (base ** (period_index / periods_per_year)))

    def _build_adstocked_series(
        self,
        meta: _ChannelMeta,
        drift_adjusted_series: List[float],
        historical_tail: Optional[List[float]],
    ) -> List[float]:
        """Apply geometric adstock carry-over across a period-by-period series.

        ``historical_tail`` is real (non-drift-adjusted) spend for the periods
        immediately preceding the scenario, chronological with the most
        recent period last. Periods further back than the supplied tail are
        treated as zero spend — a documented approximation, not a hard
        failure.

        **Normalised by the steady-state factor** ``Σ alpha^k``. This is
        essential, not cosmetic: the stored response curves are indexed by
        *raw per-period spend* and already carry the fitted model's adstock
        in their level (see `_parse_results`), so feeding them the raw
        adstock sum would count carry-over a second time and inflate every
        result by ~2-2.5x at typical decay rates. Dividing by the
        steady-state sum makes carry-over a pure *shape* effect: a flat
        schedule returns exactly its own spend (reproducing the curve, and
        hence the fitted model), while ramps and other non-flat schedules
        correctly lag spend across periods.
        """
        alpha = meta.adstock_alpha
        max_lag = meta.adstock_max_lag
        if alpha <= 0 or max_lag <= 0:
            return list(drift_adjusted_series)

        carry = self._carryover_factor(alpha, max_lag)
        if carry <= 0:
            return list(drift_adjusted_series)

        tail = list(historical_tail or [])
        combined = tail + list(drift_adjusted_series)
        offset = len(tail)  # index in `combined` where the scenario's period 0 sits

        out = []
        for t in range(len(drift_adjusted_series)):
            idx = offset + t
            total = 0.0
            for k in range(0, max_lag + 1):
                j = idx - k
                if j < 0:
                    continue
                total += (alpha ** k) * combined[j]
            out.append(total / carry)
        return out

    @staticmethod
    def _seasonal_bucket(d: datetime, period_delta_days: float) -> int:
        """Calendar bucket used to group historical periods for seasonality."""
        if period_delta_days <= 1.5:
            return d.timetuple().tm_yday       # day of year
        if period_delta_days <= 10:
            return d.isocalendar()[1]          # ISO week
        if period_delta_days <= 45:
            return d.month
        return (d.month - 1) // 3 + 1          # quarter

    def _extrapolate_baseline(
        self,
        n_periods: int,
        start_date: Optional[datetime],
        period_delta_days: float,
    ) -> Tuple[List[float], str]:
        """Per-period baseline (trend + seasonality when possible, else flat),
        with the scenario's organic/macro `baseline_growth_rate` layered on
        top either way — that's a forward-looking business assumption
        ("the category grows 3%/yr"), independent of whether there's enough
        history to also extrapolate trend + seasonality from the fit.

        Returns (baseline_per_period_list, method) where method is
        'trend_seasonal' or 'flat'.
        """
        min_cycles = float(getattr(self._settings, "min_seasonal_cycles_required", 2)) if self._settings else 2.0
        baseline_method_setting = getattr(self._settings, "baseline_method", "auto") if self._settings else "auto"
        growth_rate = float(getattr(self._settings, "baseline_growth_rate", 0.0)) if self._settings else 0.0
        periods_per_year = 365.25 / period_delta_days if period_delta_days > 0 else 0

        def _growth_multiplier(t: int) -> float:
            if growth_rate == 0.0 or start_date is None or periods_per_year <= 0:
                return 1.0
            return float((1.0 + growth_rate) ** (t / periods_per_year))

        if (
            baseline_method_setting == "flat"
            or start_date is None
            or period_delta_days <= 0
            or periods_per_year <= 0
            or len(self._decomp) < min_cycles * periods_per_year
        ):
            flat = [self._baseline_per_period * _growth_multiplier(t) for t in range(n_periods)]
            return flat, "flat"

        trend_vals = np.array([r.trend for r in self._decomp], dtype=float)
        idx = np.arange(len(trend_vals), dtype=float)
        try:
            slope, intercept = np.polyfit(idx, trend_vals, 1)
        except Exception:
            flat = [self._baseline_per_period * _growth_multiplier(t) for t in range(n_periods)]
            return flat, "flat"

        baseline_vals = np.array([r.baseline for r in self._decomp], dtype=float)
        mean_baseline = float(baseline_vals.mean())
        seasonal_resid = baseline_vals - mean_baseline

        buckets: Dict[int, List[float]] = defaultdict(list)
        for row, resid in zip(self._decomp, seasonal_resid):
            buckets[self._seasonal_bucket(row.date, period_delta_days)].append(float(resid))
        seasonal_index = {k: float(np.mean(v)) for k, v in buckets.items()}

        last_idx = len(trend_vals) - 1
        out = []
        for t in range(n_periods):
            future_idx = last_idx + 1 + t
            trend_t = float(slope * future_idx + intercept)
            date_t = start_date + timedelta(days=period_delta_days * t)
            seasonal_t = seasonal_index.get(self._seasonal_bucket(date_t, period_delta_days), 0.0)
            out.append((trend_t + mean_baseline + seasonal_t) * _growth_multiplier(t))
        return out, "trend_seasonal"

    # ------------------------------------------------------------------
    # Scenario simulation
    # ------------------------------------------------------------------

    def simulate(
        self,
        spend_plan: Dict[str, float],
        n_periods: int,
        interval_levels: Optional[List[float]] = None,
        *,
        start_date: Optional[datetime] = None,
        period_delta_days: float = 7.0,
        channel_overrides: Optional[Dict[str, Dict[str, Any]]] = None,
        historical_tail_spend: Optional[Dict[str, List[float]]] = None,
    ) -> Dict[str, Any]:
        """Simulate a spend plan over *n_periods* equal periods.

        ``spend_plan`` gives the flat per-period spend for each channel
        (backward compatible — this alone reproduces the original engine's
        behavior). ``channel_overrides`` optionally layers on richer,
        per-channel settings keyed by channel_id or channel_name:
        ``spend_schedule`` (explicit per-period list, overrides the flat
        value), ``cost_inflation_rate``, and ``weight``.
        ``historical_tail_spend`` (channel -> chronological real spend just
        before the scenario) seeds adstock carry-over; omit it to treat
        carry-over as starting from zero pre-scenario spend.

        Returns a rich dict with:
        - ``total_predicted_kpi``  — aggregate KPI over the horizon
        - ``total_spend``          — total media budget used
        - ``roi``                  — blended media return (media KPI / spend)
        - ``baseline_contribution``— non-media component
        - ``media_contribution``   — total paid-media contribution
        - ``baseline_method``      — 'trend_seasonal' or 'flat'
        - ``long_horizon_warning`` — set when n_periods is unusually long
                                     relative to available history
        - ``by_period``            — period-by-period KPI rows (with real
                                     calendar ``date`` when start_date is given)
        - ``by_channel``           — per-channel spend / contribution / ROI
        - ``prediction_intervals`` — Bayesian credible intervals keyed by
                                     coverage level (e.g. ``"80"``, ``"95"``)
        """
        interval_levels = interval_levels or [0.8, 0.95]
        n_periods = max(1, n_periods)
        resolved = self._resolve_spend(spend_plan)
        periods_per_year = 365.25 / period_delta_days if period_delta_days > 0 else 0
        carryover_enabled = bool(getattr(self._settings, "adstock_carryover_enabled", True)) if self._settings else True
        default_inflation = float(getattr(self._settings, "default_cost_inflation_rate", 0.0)) if self._settings else 0.0
        default_weight = float(getattr(self._settings, "default_channel_weight", 1.0)) if self._settings else 1.0

        baseline_series, baseline_method = self._extrapolate_baseline(n_periods, start_date, period_delta_days)

        by_channel: List[Dict[str, Any]] = []
        # channel_id -> per-period contribution arrays, for by_period assembly
        contrib_series_by_channel: Dict[str, List[float]] = {}
        nominal_series_by_channel: Dict[str, List[float]] = {}
        total_media = 0.0
        total_media_p5 = 0.0
        total_media_p95 = 0.0
        total_spend = 0.0

        for m in self._channels:
            override = None
            if channel_overrides:
                override = channel_overrides.get(m.channel_id) or channel_overrides.get(m.channel_name)

            schedule = override.get("spend_schedule") if override else None
            if schedule:
                nominal_series = [float(v) for v in schedule]
            else:
                nominal_series = [resolved[m.channel_id]] * n_periods

            rate = override.get("cost_inflation_rate") if override and override.get("cost_inflation_rate") is not None else default_inflation
            weight = override.get("weight") if override and override.get("weight") is not None else default_weight

            drift_adjusted = [
                nominal_series[t] * self._cost_drift_multiplier(rate, t, periods_per_year)
                for t in range(n_periods)
            ]

            if carryover_enabled:
                tail = None
                if historical_tail_spend:
                    tail = historical_tail_spend.get(m.channel_id) or historical_tail_spend.get(m.channel_name)
                effective_series = self._build_adstocked_series(m, drift_adjusted, tail)
            else:
                effective_series = drift_adjusted

            contrib_series = [self._contrib(m, x) for x in effective_series]
            contrib_series_by_channel[m.channel_id] = contrib_series
            nominal_series_by_channel[m.channel_id] = nominal_series

            # Scale posterior ROI uncertainty to this spend level.
            # The coefficient of variation from the posterior is assumed stable
            # across spend levels; we multiply the point estimate by the
            # low/high roi ratio relative to roi_mean.
            if m.roi_mean > 0:
                cv_low = m.roi_p5 / m.roi_mean
                cv_high = m.roi_p95 / m.roi_mean
            else:
                cv_low, cv_high = 0.7, 1.3

            channel_contrib_total = float(sum(contrib_series))
            channel_spend_total = float(sum(nominal_series))

            total_media += channel_contrib_total
            total_media_p5 += channel_contrib_total * cv_low
            total_media_p95 += channel_contrib_total * cv_high
            total_spend += channel_spend_total

            mean_spend = channel_spend_total / n_periods
            roi = channel_contrib_total / channel_spend_total if channel_spend_total > 0 else 0.0
            change_pct = (
                (mean_spend - m.current_spend) / m.current_spend * 100
                if m.current_spend > 0 else 0.0
            )

            by_channel.append({
                "channel_id": m.channel_id,
                "channel_name": m.channel_name,
                "spend_per_period": round(mean_spend, 2),
                "total_spend": round(channel_spend_total, 2),
                "contribution_per_period": round(channel_contrib_total / n_periods, 4),
                "total_contribution": round(channel_contrib_total, 4),
                "roi": round(roi, 4),
                "vs_current_spend_pct": round(change_pct, 1),
                "weight": round(float(weight), 4),
                "cost_inflation_rate": round(float(rate), 4),
            })

        baseline_total = float(sum(baseline_series))
        total_kpi = baseline_total + total_media
        roi = total_media / total_spend if total_spend > 0 else 0.0

        # Period rows — real per-period values now, not a repeated constant
        by_period: List[Dict[str, Any]] = []
        for p in range(n_periods):
            period_channels = {
                m.channel_name: round(contrib_series_by_channel[m.channel_id][p], 4)
                for m in self._channels
            }
            media_total_p = sum(period_channels.values())
            row: Dict[str, Any] = {
                "period": p + 1,
                "baseline": round(baseline_series[p], 4),
                "media_total": round(media_total_p, 4),
                "total_kpi": round(baseline_series[p] + media_total_p, 4),
                "channels": period_channels,
            }
            if start_date is not None:
                row["date"] = (start_date + timedelta(days=period_delta_days * p)).strftime("%Y-%m-%d")
            by_period.append(row)

        # Credible intervals — sum lower / upper bounds across channels
        # (conservative approximation; assumes channels are independent)
        prediction_intervals: Dict[str, Any] = {}
        for level in interval_levels:
            prediction_intervals[str(int(level * 100))] = {
                "lower": round(baseline_total + total_media_p5, 2),
                "upper": round(baseline_total + total_media_p95, 2),
            }

        long_horizon_warning = None
        if self._settings is not None:
            multiplier = float(getattr(self._settings, "long_horizon_warning_multiplier", 2.0))
            if n_periods > multiplier * self._n_periods_hist:
                long_horizon_warning = (
                    f"{n_periods} periods is more than {multiplier:g}x the "
                    f"{self._n_periods_hist} periods of historical data the model was "
                    "trained on — treat this horizon's results as indicative, not precise."
                )

        return {
            "total_predicted_kpi": round(total_kpi, 2),
            "total_spend": round(total_spend, 2),
            "baseline_contribution": round(baseline_total, 2),
            "media_contribution": round(total_media, 2),
            "roi": round(roi, 4),
            "n_periods": n_periods,
            "baseline_method": baseline_method,
            "long_horizon_warning": long_horizon_warning,
            "by_period": by_period,
            "by_channel": by_channel,
            "prediction_intervals": prediction_intervals,
        }

    # ------------------------------------------------------------------
    # Budget optimisation
    # ------------------------------------------------------------------

    def optimize(
        self,
        objective: OptimizationType,
        n_periods: int,
        total_budget: Optional[float] = None,
        target_kpi: Optional[float] = None,
        min_spend: Optional[Dict[str, float]] = None,
        max_spend: Optional[Dict[str, float]] = None,
        *,
        channel_weights: Optional[Dict[str, float]] = None,
        cost_inflation_rates: Optional[Dict[str, float]] = None,
        period_delta_days: float = 7.0,
        start_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Saturation-aware budget optimisation using SLSQP.

        Objectives
        ----------
        maximize_kpi   : given *total_budget*, maximise KPI over *n_periods*
        minimize_spend : minimise total spend to reach *target_kpi*
        target_kpi     : alias for minimize_spend

        The Hill function (fitted from stored response curves) is the
        objective/constraint, so diminishing returns are respected — unlike
        a naive linear ROI proxy. Allocation is treated as a steady-state
        policy (one spend number per channel, repeated every period), so
        cost drift is evaluated once per channel at the horizon midpoint and
        adstock carry-over drops out entirely (under a flat schedule it is
        level-neutral — see `effective_scale` below).

        ``channel_weights`` tilts the *maximize_kpi* objective toward
        strategically-favoured channels beyond what raw ROI would pick
        (constraints and reported totals still use the true, unweighted
        KPI). Missing channels default to the account's
        ``default_channel_weight`` setting, else 1.0.
        """
        n = len(self._channels)
        if n == 0:
            raise ValueError("No channels available for optimisation.")

        n_periods = max(1, n_periods)
        min_spend = min_spend or {}
        max_spend = max_spend or {}
        default_weight = float(getattr(self._settings, "default_channel_weight", 1.0)) if self._settings else 1.0
        default_inflation = float(getattr(self._settings, "default_cost_inflation_rate", 0.0)) if self._settings else 0.0

        weights_by_id = self._resolve_channel_scalar(
            {k: {"weight": v} for k, v in (channel_weights or {}).items()}, "weight", default_weight,
        )
        rates_by_id = self._resolve_channel_scalar(
            {k: {"rate": v} for k, v in (cost_inflation_rates or {}).items()}, "rate", default_inflation,
        )
        periods_per_year = 365.25 / period_delta_days if period_delta_days > 0 else 0
        midpoint = (n_periods - 1) / 2.0

        # effective_scale[i] = cost-drift multiplier at the horizon midpoint —
        # a constant per channel for this steady-state allocation problem.
        #
        # Carry-over is deliberately NOT a factor here. Allocation is a
        # steady-state policy (one spend number repeated every period), and
        # under a flat schedule normalised adstock returns exactly the input
        # spend (see `_build_adstocked_series`) — the response curves already
        # carry the fitted model's carry-over in their level. Applying a
        # Σalpha^k multiplier on top would inflate the objective and make
        # `optimal_total_kpi` disagree with the `optimized` scenario that
        # `simulate()` reports below.
        effective_scale = np.array([
            self._cost_drift_multiplier(rates_by_id[c.channel_id], midpoint, periods_per_year)
            for c in self._channels
        ])
        weight_arr = np.array([weights_by_id[c.channel_id] for c in self._channels])

        # Per-period spend bounds
        lb = np.array([
            float(min_spend.get(c.channel_id, min_spend.get(c.channel_name, 0.0)))
            for c in self._channels
        ])
        # Default upper bound: 3× historical spend per channel.
        # Using a hard $1M floor is wrong — it lets the optimizer push spend
        # far into unmeasured territory for low-spend channels. 3× is the
        # standard "exploration headroom" used in commercial MMM tools.
        ub = np.array([
            float(max_spend.get(c.channel_id, max_spend.get(
                c.channel_name, max(c.current_spend * 3.0, c.current_spend + 1.0)
            )))
            for c in self._channels
        ])
        bounds = list(zip(lb.tolist(), ub.tolist()))

        current_alloc = np.array([c.current_spend for c in self._channels])

        # Honour the scenario's baseline assumptions (method / organic growth /
        # seasonality) here too, not just in the reported simulations. The
        # baseline is additive and allocation-independent, so it never changes
        # the argmax — but using the flat historical average while simulate()
        # uses the extrapolated one made `optimal_total_kpi` disagree with the
        # `optimized` scenario in the same response.
        opt_baseline_series, _ = self._extrapolate_baseline(n_periods, start_date, period_delta_days)
        baseline_pp = float(np.mean(opt_baseline_series)) if opt_baseline_series else self._baseline_per_period

        def kpi_per_period(alloc: np.ndarray) -> float:
            return baseline_pp + sum(
                self._contrib(self._channels[i], float(alloc[i]) * effective_scale[i]) for i in range(n)
            )

        def weighted_kpi_per_period(alloc: np.ndarray) -> float:
            return baseline_pp + sum(
                weight_arr[i] * self._contrib(self._channels[i], float(alloc[i]) * effective_scale[i])
                for i in range(n)
            )

        # ---- maximize_kpi -----------------------------------------------
        if objective == OptimizationType.MAXIMIZE_KPI:
            if total_budget is None:
                raise ValueError("total_budget is required for maximize_kpi.")
            budget_pp = total_budget / n_periods

            # Pre-flight feasibility: minimum constraints must fit inside budget.
            if lb.sum() > budget_pp + 1e-6:
                raise ValueError(
                    f"Channel minimum constraints total ${lb.sum():,.2f}/period but the "
                    f"per-period budget is only ${budget_pp:,.2f}/period — constraints are "
                    "infeasible. Lower the minimum spend floors or increase the total budget."
                )

            constraints = [{"type": "eq", "fun": lambda x: float(x.sum()) - budget_pp}]
            init = np.clip(
                current_alloc / (current_alloc.sum() + 1e-9) * budget_pp, lb, ub
            )

            def objective_fn(alloc: np.ndarray) -> float:
                return -weighted_kpi_per_period(alloc)

        # ---- minimize_spend / target_kpi --------------------------------
        else:
            if target_kpi is None:
                raise ValueError("target_kpi is required for minimize_spend / target_kpi.")
            target_pp = target_kpi / n_periods

            constraints = [{"type": "ineq", "fun": lambda x: kpi_per_period(x) - target_pp}]
            if total_budget is not None:
                bp = total_budget / n_periods
                constraints.append({"type": "ineq", "fun": lambda x: bp - float(x.sum())})

            def objective_fn(alloc: np.ndarray) -> float:
                return float(alloc.sum())

            init = np.clip(current_alloc, lb, ub)

        # Multi-start SLSQP when any channel has alpha > 1 (S-shaped saturation
        # curve). For alpha < 1 every Hill is concave, making the sum concave
        # and the problem globally convex — a single start is guaranteed to find
        # the global optimum. For alpha > 1 the initial convex region can create
        # local optima, so we seed from three diverse starting points.
        _slsqp_opts = {"maxiter": 1000, "ftol": 1e-9}

        def _run(x0: np.ndarray) -> sopt.OptimizeResult:
            return sopt.minimize(objective_fn, x0, method="SLSQP", bounds=bounds,
                                 constraints=constraints, options=_slsqp_opts)

        result = _run(init)

        if any(m.alpha > 1.0 for m in self._channels):
            # Start 2: uniform budget or current allocation
            if objective == OptimizationType.MAXIMIZE_KPI:
                uniform = np.clip(np.full(n, budget_pp / n), lb, ub)
                # Renormalise so the equality constraint is satisfied
                s = uniform.sum()
                uniform = uniform / s * budget_pp if s > 0 else uniform
                alt2 = _run(uniform)
                if alt2.success and alt2.fun < result.fun:
                    result = alt2

            # Start 3: ROI-weighted allocation
            roi_w = np.array([max(m.roi_mean, 1e-9) for m in self._channels])
            if objective == OptimizationType.MAXIMIZE_KPI:
                roi_init = np.clip(roi_w / roi_w.sum() * budget_pp, lb, ub)
            else:
                roi_init = np.clip(current_alloc * (roi_w / roi_w.mean()), lb, ub)
            alt3 = _run(roi_init)
            if alt3.success and alt3.fun < result.fun:
                result = alt3

        opt_alloc = np.clip(result.x, lb, ub)
        current_kpi_total = kpi_per_period(current_alloc) * n_periods
        opt_kpi_total = kpi_per_period(opt_alloc) * n_periods
        opt_spend_total = float(opt_alloc.sum()) * n_periods
        cur_spend_total = float(current_alloc.sum()) * n_periods

        uplift_pct = (
            (opt_kpi_total - current_kpi_total) / current_kpi_total * 100
            if current_kpi_total > 0 else 0.0
        )
        spend_delta_pct = (
            (opt_spend_total - cur_spend_total) / cur_spend_total * 100
            if cur_spend_total > 0 else 0.0
        )

        allocations = []
        marginal_rois_at_opt: list[float] = []
        weighted_marginals: list[float] = []
        for i, m in enumerate(self._channels):
            opt_s = float(opt_alloc[i])
            cur_s = float(current_alloc[i])
            contrib = self._contrib(m, opt_s * effective_scale[i])
            roi = contrib / opt_s if opt_s > 0 else 0.0
            change_pct = (opt_s - cur_s) / cur_s * 100 if cur_s > 0 else 0.0
            # Raw $-marginal-return (chain-rule adjusted for carry-over/drift,
            # but NOT for strategic weight — kept interpretable in real dollars).
            marginal = self._marginal_roi(m, opt_s * effective_scale[i], chain_scale=effective_scale[i])
            marginal_rois_at_opt.append(marginal)
            weighted_marginals.append(marginal * weight_arr[i])
            allocations.append({
                "channel_id": m.channel_id,
                "channel_name": m.channel_name,
                "optimal_spend_per_period": round(opt_s, 2),
                "optimal_spend_total": round(opt_s * n_periods, 2),
                "current_spend_per_period": round(cur_s, 2),
                "current_spend_total": round(cur_s * n_periods, 2),
                "change_pct": round(change_pct, 1),
                "expected_contribution_per_period": round(contrib, 4),
                "expected_contribution_total": round(contrib * n_periods, 4),
                "expected_roi": round(roi, 4),
                "weight": round(float(weight_arr[i]), 4),
                # Marginal KPI per additional dollar at optimal spend.
                # For unconstrained channels at the optimum this should be equal
                # across all channels (equimarginal principle / KKT condition).
                "marginal_roi_at_optimum": round(marginal, 6),
            })

        # Equimarginal balance score: CV of the *weighted* marginal ROI across
        # channels that are NOT pinned to a bound — that's the quantity the
        # optimizer actually equalises when channel_weights != 1. CV ≈ 0 means
        # perfect balance (optimality verified); CV > 0.1 usually indicates a
        # binding constraint or that the optimizer did not fully converge.
        free_mask = (opt_alloc > lb + 1e-4) & (opt_alloc < ub - 1e-4)
        free_marginals = [weighted_marginals[i] for i in range(n) if free_mask[i]]
        if len(free_marginals) > 1:
            mean_m = float(np.mean(free_marginals))
            equimarginal_cv = float(np.std(free_marginals) / (mean_m + 1e-12))
        else:
            equimarginal_cv = 0.0

        # Reported "current"/"optimized" scenarios should reflect the same
        # steady-state assumption the optimizer itself used — so seed
        # simulate()'s carry-over with a constant pre-scenario tail at each
        # allocation's own spend level, and pass through the same per-channel
        # weight/cost-drift overrides, instead of silently falling back to
        # a cold-start (zero pre-history) simulation.
        common_overrides = {
            c.channel_id: {
                "cost_inflation_rate": rates_by_id[c.channel_id],
                "weight": weights_by_id[c.channel_id],
            }
            for c in self._channels
        }
        tail_at = lambda spend_by_id: {
            c.channel_id: [spend_by_id[c.channel_id]] * max(c.adstock_max_lag, 1)
            for c in self._channels
        }

        current_spend_by_id = {c.channel_id: c.current_spend for c in self._channels}
        opt_spend_by_id = {self._channels[i].channel_id: float(opt_alloc[i]) for i in range(n)}

        current_sim = self.simulate(
            current_spend_by_id, n_periods,
            start_date=start_date,
            period_delta_days=period_delta_days,
            channel_overrides=common_overrides,
            historical_tail_spend=tail_at(current_spend_by_id),
        )
        opt_sim = self.simulate(
            opt_spend_by_id, n_periods,
            start_date=start_date,
            period_delta_days=period_delta_days,
            channel_overrides=common_overrides,
            historical_tail_spend=tail_at(opt_spend_by_id),
        )

        return {
            "objective": objective.value,
            "optimizer_converged": bool(result.success),
            "n_periods": n_periods,
            "current_total_spend": round(cur_spend_total, 2),
            "optimal_total_spend": round(opt_spend_total, 2),
            "spend_delta_pct": round(spend_delta_pct, 1),
            "current_total_kpi": round(current_kpi_total, 2),
            "optimal_total_kpi": round(opt_kpi_total, 2),
            "uplift_pct": round(uplift_pct, 2),
            # CV of weighted marginal ROI across free channels at optimum.
            # Near 0 → budget is well-balanced (KKT equimarginal condition holds).
            # >0.05 → some channels are constrained or convergence was partial.
            "equimarginal_cv": round(equimarginal_cv, 4),
            "optimal_allocations": allocations,
            "scenarios": [
                {"name": "current", **current_sim},
                {"name": "optimized", **opt_sim},
            ],
        }

    # ------------------------------------------------------------------
    # Scenario comparison helper (static — no model needed)
    # ------------------------------------------------------------------

    @staticmethod
    def compare(scenario_docs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Rank N scenario documents by KPI and ROI side-by-side.

        Each entry in *scenario_docs* must have ``name`` and a ``result``
        key containing the output of ``simulate()``.
        """
        entries = []
        for s in scenario_docs:
            r = s.get("result") or s
            entries.append({
                "scenario_id": str(s.get("_id") or s.get("id", "")),
                "name": s.get("name", "unnamed"),
                "total_predicted_kpi": float(r.get("total_predicted_kpi", 0.0)),
                "total_spend": float(r.get("total_spend", 0.0)),
                "roi": float(r.get("roi", 0.0)),
                "media_contribution": float(r.get("media_contribution", 0.0)),
                "baseline_contribution": float(r.get("baseline_contribution", 0.0)),
            })

        entries.sort(key=lambda x: x["total_predicted_kpi"], reverse=True)
        best_kpi = entries[0]["total_predicted_kpi"] if entries else 0.0

        for e in entries:
            e["uplift_vs_best_pct"] = round(
                (e["total_predicted_kpi"] - best_kpi) / best_kpi * 100
                if best_kpi > 0 else 0.0,
                2,
            )

        return {
            "ranked_scenarios": entries,
            "best_kpi_scenario_id": entries[0]["scenario_id"] if entries else None,
            "best_roi_scenario_id": (
                max(entries, key=lambda x: x["roi"])["scenario_id"] if entries else None
            ),
        }
