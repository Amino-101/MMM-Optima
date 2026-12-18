"""Which derived channels a run picks up, and as what.

`resolve_derived_controls` is pure and tested directly because five call sites
reach `_fit_model_background` (`create_run`, `start_fitting`, `iterate_run` and
their legacy twins). Two of them replay a *stored* config without revalidating
it, so a rule enforced at run-create would not hold; enforcing it here means
these tests cover every path.
"""

from __future__ import annotations

import pytest

from app.controllers.mmm_model.mmm_controller import resolve_derived_controls

pytestmark = pytest.mark.unit


def _ch(cid: str, name: str, *, derived: bool = False, active: bool = True) -> dict:
    return {"_id": cid, "name": name, "is_derived": derived, "is_active": active}


REAL = _ch("aaa", "TV")
DERIVED = _ch("bbb", "TV_lagged", derived=True)


class TestOptingIn:
    def test_a_derived_channel_is_left_out_by_default(self):
        # The headline guarantee. `include` is absent-means-true for real media,
        # so if that default were reused here, every derived channel of every
        # already-saved config would have joined every re-fit the day this
        # shipped -- and two call sites replay stored configs unattended.
        assert resolve_derived_controls([REAL, DERIVED], {}) == {}
        assert resolve_derived_controls([REAL, DERIVED], None) == {}

    def test_a_prior_entry_without_include_is_not_opting_in(self):
        # Setting a prior on a derived channel says nothing about wanting it in.
        config = {"channel_priors": {"bbb": {"adstock": {"alpha": 0.5}}}}
        assert resolve_derived_controls([REAL, DERIVED], config) == {}

    def test_include_must_be_true_not_merely_truthy(self):
        for value in (1, "yes", "true"):
            config = {"channel_priors": {"bbb": {"include": value}}}
            assert resolve_derived_controls([REAL, DERIVED], config) == {}, value

    def test_an_explicit_include_brings_it_in_by_name(self):
        config = {"channel_priors": {"bbb": {"include": True}}}
        assert resolve_derived_controls([REAL, DERIVED], config) == {"bbb": "TV_lagged"}

    def test_it_can_be_named_by_id_or_by_name(self):
        # The same id-then-name lookup order the runners use for priors, so
        # "include" and a prior override always agree on which channel they mean.
        by_name = {"channel_priors": {"TV_lagged": {"include": True}}}
        assert resolve_derived_controls([REAL, DERIVED], by_name) == {"bbb": "TV_lagged"}


class TestItNeverTouchesMedia:
    def test_a_real_channel_is_never_returned(self):
        # Real channels go through the media path; returning one here would put
        # the same column in the design matrix twice.
        config = {"channel_priors": {"aaa": {"include": True}}}
        assert resolve_derived_controls([REAL, DERIVED], config) == {}

    def test_excluding_a_real_channel_does_not_leak_it_into_controls(self):
        config = {"channel_priors": {"aaa": {"include": False}}}
        assert resolve_derived_controls([REAL], config) == {}


class TestTheDatasetLevelGate:
    def test_an_inactive_derived_channel_is_excluded(self):
        # Same meaning as for a real media channel: is_active is the
        # dataset-level "available to modelling", include is the run-level
        # "use it in this fit". Both must hold.
        inactive = _ch("bbb", "TV_lagged", derived=True, active=False)
        config = {"channel_priors": {"bbb": {"include": True}}}
        assert resolve_derived_controls([REAL, inactive], config) == {}

    def test_a_legacy_document_without_the_field_is_treated_as_active(self):
        # Channels enriched before `is_active` was written carry no such field.
        # They default to active, exactly as real channels do at
        # `mmm_controller.py:225` — inclusion is still gated by `include`.
        legacy = {"_id": "bbb", "name": "TV_lagged", "is_derived": True}
        assert resolve_derived_controls([legacy], {"channel_priors": {}}) == {}
        assert resolve_derived_controls(
            [legacy], {"channel_priors": {"bbb": {"include": True}}}
        ) == {"bbb": "TV_lagged"}


class TestShape:
    def test_no_channels_is_not_an_error(self):
        assert resolve_derived_controls([], {"channel_priors": {}}) == {}

    def test_several_derived_channels_all_come_through(self):
        second = _ch("ccc", "Radio_ma", derived=True)
        config = {"channel_priors": {"bbb": {"include": True}, "ccc": {"include": True}}}
        assert resolve_derived_controls([REAL, DERIVED, second], config) == {
            "bbb": "TV_lagged",
            "ccc": "Radio_ma",
        }

    def test_a_malformed_priors_block_does_not_raise(self):
        # Configs are stored documents; a null here must not fail a re-fit.
        for priors in (None, {}, {"bbb": None}):
            assert resolve_derived_controls([DERIVED], {"channel_priors": priors}) == {}
