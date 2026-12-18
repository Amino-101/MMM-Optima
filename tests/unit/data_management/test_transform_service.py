"""The signal transformations behind derived channels.

The previous implementation lived in a controller with no tests, and had three
defects that only showed up by running it: adstock inflated a series 4.6x at
alpha=0.9, a non-numeric parameter escaped as a 500, and an unrecognised
transformation silently returned the input unchanged — producing a "derived"
channel identical to its source. Each of those has a test here.

The classification tests matter as much as the maths. `model_fit` is what stops
someone pre-applying a curve the model is already fitting, so it needs to stay
correct as transforms are added.
"""

from __future__ import annotations

import math

import pytest

from app.services.data_management.transform_service import (
    TRANSFORMS,
    ModelFit,
    TransformContext,
    TransformError,
    TransformService,
)

pytestmark = pytest.mark.unit

FLAT = [100.0] * 24
VARIED = [100.0, 120.0, 90.0, 140.0, 80.0, 110.0, 130.0, 95.0]


@pytest.fixture
def svc() -> TransformService:
    return TransformService()


class TestAdstock:
    """Carry-over must change the shape of a series, not its level."""

    @pytest.mark.parametrize("alpha", [0.0, 0.3, 0.5, 0.7, 0.95])
    def test_it_no_longer_inflates_the_series(self, svc, alpha):
        # Before normalisation the ratio tended to 1/(1-alpha): 1.97x at 0.5
        # and 8.50x at 0.9 on this flat series,
        # so a "derived" channel claimed several times its source's spend.
        # Per-period renormalisation makes it exact, not merely close.
        out = svc.apply(FLAT, "adstock", {"alpha": alpha})
        assert sum(out) / sum(FLAT) == pytest.approx(1.0)

    def test_the_first_period_is_untouched(self, svc):
        # Nothing has been carried into it yet, so weighting it against a
        # window that does not exist would depress the start of every series.
        out = svc.apply(VARIED, "adstock", {"alpha": 0.9})
        assert out[0] == pytest.approx(VARIED[0])

    def test_alpha_zero_is_the_identity(self, svc):
        assert svc.apply(VARIED, "adstock", {"alpha": 0.0}) == pytest.approx(VARIED)

    def test_carry_over_smooths_a_spike(self, svc):
        spike = [0.0] * 5 + [100.0] + [0.0] * 5
        out = svc.apply(spike, "adstock", {"alpha": 0.6})
        assert out[5] < 100.0          # the peak is spread...
        assert out[6] > 0.0            # ...into the periods after it
        assert out[4] == 0.0           # and never backwards

    def test_the_window_is_truncated_not_infinite(self, svc):
        # The old version was an unbounded recursion; this matches the model's
        # own max_lag so "adstock" means one thing in this codebase.
        spike = [100.0] + [0.0] * 20
        out = svc.apply(spike, "adstock", {"alpha": 0.9, "max_lag": 3})
        assert out[4] == 0.0

    def test_alpha_is_capped_below_one(self, svc):
        # alpha = 1.0 never decays: the series becomes a running total.
        out = svc.apply(FLAT, "adstock", {"alpha": 1.0})
        assert sum(out) / sum(FLAT) < 1.2


class TestSaturation:
    @pytest.mark.parametrize("name", ["hill", "power", "neg_exponential", "log"])
    def test_output_is_monotonic_and_non_negative(self, svc, name):
        rising = [float(v) for v in range(0, 200, 10)]
        out = svc.apply(rising, name)
        assert all(b >= a - 1e-9 for a, b in zip(out, out[1:]))
        assert min(out) >= 0.0

    def test_hill_is_bounded_by_one(self, svc):
        out = svc.apply([1.0, 10.0, 1e6], "hill")
        assert max(out) <= 1.0

    def test_hill_half_saturation_sits_at_one_half(self, svc):
        # At x = k the curve is exactly 0.5, whatever the slope.
        flat = [100.0] * 10
        out = svc.apply(flat, "hill", {"half_saturation": 1.0, "slope": 2.0})
        assert out[0] == pytest.approx(0.5)

    def test_a_degenerate_series_does_not_divide_by_zero(self, svc):
        assert svc.apply([0.0] * 8, "hill") == [0.0] * 8
        assert svc.apply([0.0] * 8, "neg_exponential") == [0.0] * 8


class TestTiming:
    def test_lag_shifts_forward(self, svc):
        assert svc.apply(VARIED, "lag", {"periods": 2})[:2] == [0.0, 0.0]
        assert svc.apply(VARIED, "lag", {"periods": 2})[2] == VARIED[0]

    def test_lag_loses_the_tail_and_says_so(self, svc):
        # Inherent: shifted values fall out of the window. It is why lag is
        # not unit-preserving, which the classification reason states.
        out = svc.apply(VARIED, "lag", {"periods": 2})
        assert sum(out) < sum(VARIED)
        assert "total is lower than the source" in TRANSFORMS["lag"].model_fit_reason

    def test_trailing_moving_average_never_sees_the_future(self, svc):
        out = svc.apply(VARIED, "moving_avg", {"window": 3})
        assert out[0] == VARIED[0]
        assert out[2] == pytest.approx(sum(VARIED[:3]) / 3)

    def test_centred_moving_average_is_symmetric(self, svc):
        out = svc.apply(VARIED, "moving_avg", {"window": 3, "centred": True})
        assert out[1] == pytest.approx(sum(VARIED[0:3]) / 3)

    def test_share_uses_the_cross_channel_total(self, svc):
        ctx = TransformContext(totals_by_index=[v * 4 for v in VARIED])
        assert svc.apply(VARIED, "share", context=ctx) == pytest.approx([0.25] * len(VARIED))

    def test_share_without_totals_is_an_error_not_a_wrong_answer(self, svc):
        with pytest.raises(TransformError, match="per-period total"):
            svc.apply(VARIED, "share")

    def test_share_survives_a_zero_total_period(self, svc):
        ctx = TransformContext(totals_by_index=[0.0] * len(VARIED))
        assert svc.apply(VARIED, "share", context=ctx) == [0.0] * len(VARIED)


class TestChange:
    def test_diff_is_period_over_period(self, svc):
        out = svc.apply(VARIED, "diff", {"periods": 1})
        assert out[0] == 0.0
        assert out[1] == pytest.approx(VARIED[1] - VARIED[0])

    def test_zscore_is_centred_and_unit_variance(self, svc):
        out = svc.apply(VARIED, "zscore")
        assert sum(out) / len(out) == pytest.approx(0.0, abs=1e-9)
        assert math.sqrt(sum(v * v for v in out) / len(out)) == pytest.approx(1.0)

    def test_zscore_of_a_constant_series_is_zero_not_nan(self, svc):
        assert svc.apply(FLAT, "zscore") == [0.0] * len(FLAT)

    def test_normalize_spans_zero_to_one(self, svc):
        out = svc.apply(VARIED, "normalize")
        assert min(out) == 0.0 and max(out) == 1.0

    def test_normalize_of_a_constant_series_does_not_divide_by_zero(self, svc):
        assert svc.apply(FLAT, "normalize") == [0.0] * len(FLAT)


class TestModelFitClassification:
    """The classification claims only what can be argued from first principles.

    A derived series enters a run as a *control*, never as a media channel, so
    negative values and lost scale are no longer disqualifying. What remains is
    two structural objections: competing with a curve the model already fits,
    and being an affine copy of the very channel it sits beside.
    """

    def test_the_curves_the_runners_fit_are_flagged(self):
        for name in ("adstock", "hill", "power", "neg_exponential", "log"):
            assert TRANSFORMS[name].model_fit is ModelFit.DUPLICATES_MODEL

    def test_each_duplicating_transform_names_its_replacement(self):
        # Otherwise the warning tells the user "no" without telling them where
        # to go — the model config is where carry-over and saturation belong.
        for t in TRANSFORMS.values():
            if t.model_fit is ModelFit.DUPLICATES_MODEL:
                assert t.use_instead and t.use_instead.startswith("channel_priors")

    @pytest.mark.parametrize("name", ["zscore", "normalize"])
    def test_affine_transforms_correlate_with_their_source_at_exactly_one(self, svc, name):
        # This is the whole justification for COLLINEAR_WITH_SOURCE, and it is
        # a theorem rather than a heuristic: an affine map cannot change
        # Pearson correlation, so the derived series carries nothing new.
        out = svc.apply(VARIED, name)
        n = len(VARIED)
        mx, my = sum(VARIED) / n, sum(out) / n
        cov = sum((a - mx) * (b - my) for a, b in zip(VARIED, out))
        sx = math.sqrt(sum((a - mx) ** 2 for a in VARIED))
        sy = math.sqrt(sum((b - my) ** 2 for b in out))
        assert abs(cov / (sx * sy)) == pytest.approx(1.0)
        assert TRANSFORMS[name].model_fit is ModelFit.COLLINEAR_WITH_SOURCE

    @pytest.mark.parametrize("name", ["lag", "moving_avg", "share", "diff"])
    def test_control_ready_transforms_have_no_structural_objection(self, svc, name):
        # Whether one of these is actually too close to its source depends on
        # the data, so the preview measures it rather than the registry
        # guessing — hence no correlation assertion here.
        assert TRANSFORMS[name].model_fit is ModelFit.CONTROL_READY

    def test_negative_output_is_no_longer_disqualifying(self, svc):
        # It was, while derived channels were headed for the media tensor.
        # As controls, `diff` is the most informative transform in the set.
        assert min(svc.apply(VARIED, "diff")) < 0
        assert TRANSFORMS["diff"].model_fit is ModelFit.CONTROL_READY

    def test_every_transform_carries_a_reason(self):
        for t in TRANSFORMS.values():
            assert len(t.model_fit_reason) > 30, f"{t.id} needs a real explanation"


class TestParameterHandling:
    def test_a_non_numeric_parameter_is_an_error_not_a_500(self, svc):
        # `float(params["alpha"])` used to raise ValueError straight out of a
        # controller with no handler.
        with pytest.raises(TransformError, match="must be a float"):
            svc.apply(FLAT, "adstock", {"alpha": "abc"})

    @pytest.mark.parametrize(
        "params,expected",
        [({"alpha": 5.0}, 0.95), ({"alpha": -3.0}, 0.0), ({}, 0.5)],
    )
    def test_out_of_range_values_are_clamped_to_the_declared_bounds(self, params, expected):
        assert TransformService.resolve_params("adstock", params)["alpha"] == expected

    def test_no_transform_can_return_a_non_finite_value(self, svc):
        # inf or nan would be stored in Mongo and break every chart downstream.
        for name, spec in TRANSFORMS.items():
            ctx = TransformContext(totals_by_index=[v * 2 for v in VARIED])
            out = svc.apply(VARIED, name, context=ctx)
            assert all(math.isfinite(v) for v in out), name

    def test_an_unknown_transform_is_refused(self, svc):
        # It used to return the input unchanged, creating a derived channel
        # identical to its source with no error at all.
        with pytest.raises(TransformError, match="Unknown transformation"):
            svc.apply(FLAT, "bogus")

    def test_an_empty_series_is_refused(self, svc):
        with pytest.raises(TransformError, match="empty series"):
            svc.apply([], "log")
