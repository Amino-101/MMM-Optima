"""Signal transformations for derived channels.

Every transform is a registry entry that declares three things: how to compute
it, what parameters it takes and within what bounds, and — the part that makes
this more than a bag of formulas — **how the result interacts with the model**.

That last part matters because the app already fits carry-over and saturation
itself. `ChannelPrior.adstock` and `ChannelPrior.saturation`
(`app/schemas/mmm_model/parameters.py`) are bounded, validated and consumed by
both runners as the model's own curves. So pre-applying adstock or Hill to a
channel does not add information — it competes with a parameter the model is
already estimating, and the posterior for that parameter stops meaning
anything. A transform that does this is still worth *looking* at, which is what
the preview endpoint is for; it is not worth feeding back in as data.

The `ModelFit` classification records which is which, with the reason in prose,
so the UI can explain the trade-off rather than silently allowing or forbidding
it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Sequence


#: Bumped when the maths changes in a way that makes stored derived values
#: incomparable with newly computed ones. v2 normalised and truncated adstock.
TRANSFORM_VERSION = 2


class TransformError(ValueError):
    """Raised when a transform cannot be applied to the series it was given."""


class ModelFit(str, Enum):
    """Whether a derived series is worth adding to a run as a control.

    A derived channel enters a fit as a **control regressor**, never as a media
    channel: media carries an ROI, a response curve and a place in budget
    optimisation, all of which need the column to be dollars actually spent. A
    transformed series is not dollars.

    These three values state only what can be argued from first principles.
    Everything else is *measured* — the preview reports the real correlation
    between the derived series and its source, because whether a moving average
    is too close to its own channel depends on the data, not on the transform.
    """

    #: No structural objection. Judge it on the measured correlation.
    CONTROL_READY = "control_ready"
    #: Competes with a curve the runners already fit. A fact about the model.
    DUPLICATES_MODEL = "duplicates_model"
    #: An affine rescale of its source, so r = 1.0 exactly — a theorem, not a
    #: guess. Carries no information the source does not already carry.
    COLLINEAR_WITH_SOURCE = "collinear_with_source"


@dataclass(frozen=True)
class ParamSpec:
    """One transform parameter, with the bounds the schema will enforce."""

    name: str
    kind: str  # "float" | "int" | "bool"
    default: float | int | bool
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    label: str = ""
    help: str = ""


@dataclass(frozen=True)
class TransformContext:
    """Everything a transform may need beyond its own series.

    Only `share` uses `totals_by_index` — the per-period total across every
    channel — but threading a context is cheaper than a second `apply`
    signature, and it leaves room for transforms that need the date index.
    """

    totals_by_index: Sequence[float] = field(default_factory=tuple)


@dataclass(frozen=True)
class Transform:
    id: str
    label: str
    family: str
    description: str
    model_fit: ModelFit
    #: Why it carries that classification, shown verbatim in the UI.
    model_fit_reason: str
    params: tuple[ParamSpec, ...]
    fn: Callable[[List[float], Dict[str, float], TransformContext], List[float]]
    #: For DUPLICATES_MODEL, the config field that should be used instead.
    use_instead: Optional[str] = None


# --------------------------------------------------------------------------- #
# The maths                                                                     #
# --------------------------------------------------------------------------- #


def _adstock(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    """Geometric carry-over, normalised, truncated at `max_lag`.

    Two deliberate differences from the previous implementation:

    * It is **truncated** (FIR) rather than an unbounded recursion, matching
      `bayesian_runner.apply_adstock` — so "adstock" means one thing here.
    * It is **normalised by the sum of the weights**, so carry-over changes the
      *shape* of the series and not its level. Unnormalised, alpha=0.9 returned
      a series totalling 4.6x its own source, and a derived channel is stored
      data that a person reads as spend.

    The runner's copy is deliberately left unnormalised: inside the fit the
    level is absorbed by beta and ROI is computed against raw spend, so it
    makes no difference there.
    """
    alpha = float(p["alpha"])
    max_lag = int(p["max_lag"])
    weights = [alpha ** k for k in range(max_lag + 1)]
    out: List[float] = []
    for t in range(len(values)):
        # Renormalise over the weights actually available. At t=0 there is no
        # history to carry, so dividing by the full window would depress the
        # first max_lag periods -- 15% at alpha=0.95 -- which reads as a bug on
        # the chart. The alternative convention (assume zero spend before the
        # series starts, as the runner does) invents data; this one assumes the
        # unobserved past resembled the observed present, and keeps the level
        # honest at every point rather than only asymptotically.
        span = min(max_lag, t)
        norm = sum(weights[: span + 1])
        acc = sum(weights[k] * values[t - k] for k in range(span + 1))
        out.append(acc / norm)
    return out


def _hill(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    """x^s / (x^s + k^s) — the saturation curve both runners fit internally.

    `half_saturation` is a fraction of the channel's own mean, matching how
    `bayesian_runner` reads `SaturationConfig.ec`, so the number means the same
    thing in both places.
    """
    slope = float(p["slope"])
    mean = sum(values) / len(values) if values else 0.0
    k = float(p["half_saturation"]) * mean
    if k <= 0:
        return [0.0] * len(values)
    out = []
    for v in values:
        x = max(v, 0.0)
        xs = x ** slope
        out.append(xs / (xs + k ** slope))
    return out


def _power(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    exponent = float(p["exponent"])
    return [max(v, 0.0) ** exponent for v in values]


def _neg_exponential(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    theta = float(p["theta"])
    mean = sum(values) / len(values) if values else 0.0
    scale = theta * mean
    if scale <= 0:
        return [0.0] * len(values)
    return [1.0 - math.exp(-max(v, 0.0) / scale) for v in values]


def _log(values: List[float], _p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    return [math.log1p(max(v, 0.0)) for v in values]


def _lag(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    """Shift forward by k periods.

    The last k observations fall out of the window — they have nowhere to go —
    so a lagged series totals less than its source. That is inherent to lagging,
    not a defect, but it is why `lag` is not unit-preserving.
    """
    k = int(p["periods"])
    return ([0.0] * k + list(values))[: len(values)]


def _moving_avg(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    window = int(p["window"])
    centred = bool(p.get("centred", False))
    out = []
    for i in range(len(values)):
        if centred:
            half = window // 2
            lo, hi = max(0, i - half), min(len(values), i + half + 1)
        else:
            lo, hi = max(0, i - window + 1), i + 1
        chunk = values[lo:hi]
        out.append(sum(chunk) / len(chunk) if chunk else 0.0)
    return out


def _diff(values: List[float], p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    k = int(p["periods"])
    return [0.0] * k + [values[i] - values[i - k] for i in range(k, len(values))]


def _zscore(values: List[float], _p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    n = len(values)
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / n
    sd = math.sqrt(var)
    if sd == 0:
        return [0.0] * n
    return [(v - mean) / sd for v in values]


def _normalize(values: List[float], _p: Dict[str, float], _ctx: TransformContext) -> List[float]:
    lo, hi = min(values), max(values)
    span = hi - lo
    if span == 0:
        return [0.0] * len(values)
    return [(v - lo) / span for v in values]


def _share(values: List[float], _p: Dict[str, float], ctx: TransformContext) -> List[float]:
    """This channel as a fraction of all channel spend in the same period."""
    totals = ctx.totals_by_index
    if len(totals) != len(values):
        raise TransformError(
            "Share-of-total needs the per-period total across every channel, "
            "which was not supplied."
        )
    return [v / t if t else 0.0 for v, t in zip(values, totals)]


# --------------------------------------------------------------------------- #
# The registry                                                                  #
# --------------------------------------------------------------------------- #

_FITS_ITSELF = (
    "Both model backends estimate carry-over and saturation themselves, so "
    "pre-applying this competes with a parameter the model is already fitting "
    "and makes its posterior meaningless. Set it on the channel's model config "
    "instead, where the model can reason about it."
)
_AFFINE = (
    "This is an affine rescale of its source, so it correlates with it at "
    "exactly 1.0 — it carries no information the source does not already "
    "carry. Useful for putting channels on one axis in a chart; pointless as a "
    "regressor alongside the channel it came from."
)

TRANSFORMS: Dict[str, Transform] = {
    t.id: t
    for t in (
        Transform(
            id="adstock", label="Adstock — geometric carry-over", family="Carry-over",
            description=(
                "Each period keeps a share of the previous periods' value. Normalised, "
                "so the level is unchanged and only the shape carries over."
            ),
            model_fit=ModelFit.DUPLICATES_MODEL, model_fit_reason=_FITS_ITSELF,
            use_instead="channel_priors[].adstock",
            params=(
                ParamSpec("alpha", "float", 0.5, 0.0, 0.95, "Carry-over rate (α)",
                          "Share carried to the next period. Capped below 1 — at 1.0 the "
                          "series never decays and becomes a running total."),
                ParamSpec("max_lag", "int", 8, 1, 52, "Carry-over window",
                          "How many periods the effect persists. Matches the model's own max_lag."),
            ),
            fn=_adstock,
        ),
        Transform(
            id="hill", label="Hill — saturation curve", family="Saturation",
            description="Diminishing returns: x^s / (x^s + k^s), the curve the model fits internally.",
            model_fit=ModelFit.DUPLICATES_MODEL, model_fit_reason=_FITS_ITSELF,
            use_instead="channel_priors[].saturation",
            params=(
                ParamSpec("half_saturation", "float", 0.5, 0.01, 10.0, "Half-saturation point",
                          "As a fraction of this channel's mean spend — the same units as the model's ec."),
                ParamSpec("slope", "float", 1.0, 0.1, 5.0, "Slope", "1.0 is Michaelis-Menten."),
            ),
            fn=_hill,
        ),
        Transform(
            id="power", label="Power — x^p", family="Saturation",
            description="Compresses large values. p below 1 gives diminishing returns.",
            model_fit=ModelFit.DUPLICATES_MODEL, model_fit_reason=_FITS_ITSELF,
            use_instead="channel_priors[].saturation",
            params=(ParamSpec("exponent", "float", 0.5, 0.1, 1.0, "Exponent (p)", ""),),
            fn=_power,
        ),
        Transform(
            id="neg_exponential", label="Negative exponential", family="Saturation",
            description="1 − exp(−x/θ): approaches a ceiling as spend grows.",
            model_fit=ModelFit.DUPLICATES_MODEL, model_fit_reason=_FITS_ITSELF,
            use_instead="channel_priors[].saturation",
            params=(ParamSpec("theta", "float", 1.0, 0.01, 10.0, "Scale (θ)",
                              "As a fraction of this channel's mean spend."),),
            fn=_neg_exponential,
        ),
        Transform(
            id="log", label="Log — ln(1 + x)", family="Saturation",
            description="Compresses large values and captures diminishing returns.",
            model_fit=ModelFit.DUPLICATES_MODEL, model_fit_reason=_FITS_ITSELF,
            use_instead="channel_priors[].saturation",
            params=(), fn=_log,
        ),
        Transform(
            id="lag", label="Lag — delayed effect", family="Timing",
            description="Shifts the series forward, modelling a delayed response.",
            model_fit=ModelFit.CONTROL_READY,
            model_fit_reason=(
                "The model fits no lag term, so a shifted series carries information it "
                "cannot derive. Note the last periods shift out of the window, so the "
                "total is lower than the source — which is why this belongs in a control "
                "slot rather than a spend one."
            ),
            params=(ParamSpec("periods", "int", 1, 1, 52, "Lag periods", ""),),
            fn=_lag,
        ),
        Transform(
            id="moving_avg", label="Moving average", family="Timing",
            description="Rolling mean — smooths noisy spend.",
            model_fit=ModelFit.CONTROL_READY,
            model_fit_reason=(
                "The model fits no smoothing term. A wide window stays close to its own "
                "channel though — check the measured correlation before using it."
            ),
            params=(
                ParamSpec("window", "int", 4, 2, 52, "Window", ""),
                ParamSpec("centred", "bool", False, None, None, "Centred",
                          "Off = trailing, which never looks into the future."),
            ),
            fn=_moving_avg,
        ),
        Transform(
            id="share", label="Share of total spend", family="Timing",
            description="This channel as a fraction of all channel spend that period.",
            model_fit=ModelFit.CONTROL_READY,
            model_fit_reason=(
                "A competitive-pressure feature the model cannot derive itself: it "
                "depends on what every other channel did in the same period."
            ),
            params=(), fn=_share,
        ),
        Transform(
            id="diff", label="Difference — period over period", family="Change",
            description="Change since k periods ago.",
            model_fit=ModelFit.CONTROL_READY,
            model_fit_reason=(
                "Change rather than level, so it is close to uncorrelated with its own "
                "source — the most informative thing here. Negative values are fine for "
                "a control; the runner standardises controls anyway."
            ),
            params=(ParamSpec("periods", "int", 1, 1, 52, "Periods", ""),),
            fn=_diff,
        ),
        Transform(
            id="zscore", label="Standardise (z-score)", family="Change",
            description="(x − mean) / standard deviation.",
            model_fit=ModelFit.COLLINEAR_WITH_SOURCE,
            model_fit_reason=_AFFINE,
            params=(), fn=_zscore,
        ),
        Transform(
            id="normalize", label="Normalise to [0, 1]", family="Change",
            description="Min-max scales the series onto a common axis.",
            model_fit=ModelFit.COLLINEAR_WITH_SOURCE,
            model_fit_reason=_AFFINE,
            params=(), fn=_normalize,
        ),
    )
}


class TransformService:
    """Apply a registered transform to one series."""

    def apply(
        self,
        values: Sequence[float],
        transformation: str,
        params: Optional[Dict[str, float]] = None,
        context: Optional[TransformContext] = None,
    ) -> List[float]:
        spec = TRANSFORMS.get(transformation)
        if spec is None:
            # Never silently return the input: an unknown transform used to
            # produce a "derived" channel identical to its source.
            raise TransformError(
                f"Unknown transformation '{transformation}'. "
                f"Available: {sorted(TRANSFORMS)}"
            )
        if not values:
            raise TransformError("Cannot transform an empty series.")

        resolved = self.resolve_params(transformation, params or {})
        out = spec.fn(list(values), resolved, context or TransformContext())

        # A transform that returns inf or nan would be stored and then break
        # every chart and aggregate downstream.
        for v in out:
            if math.isinf(v) or math.isnan(v):
                raise TransformError(
                    f"'{transformation}' produced a non-finite value with these "
                    "parameters. Narrow the range and try again."
                )
        return out

    @staticmethod
    def resolve_params(transformation: str, params: Dict[str, float]) -> Dict[str, float]:
        """Fill defaults and clamp to the declared bounds.

        The schema validates first, so this is a second line of defence for
        callers inside the app rather than the primary gate.
        """
        spec = TRANSFORMS[transformation]
        out: Dict[str, float] = {}
        for p in spec.params:
            raw = params.get(p.name, p.default)
            try:
                value = bool(raw) if p.kind == "bool" else (
                    int(raw) if p.kind == "int" else float(raw)
                )
            except (TypeError, ValueError):
                raise TransformError(
                    f"'{p.name}' must be a {p.kind}, got {raw!r}."
                ) from None
            if p.minimum is not None:
                value = max(value, p.minimum if p.kind != "int" else int(p.minimum))
            if p.maximum is not None:
                value = min(value, p.maximum if p.kind != "int" else int(p.maximum))
            out[p.name] = value
        return out
