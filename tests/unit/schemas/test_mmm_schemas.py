"""Correctness tests for MMM model configuration schemas — profile presets
and the prior bounds that keep an expert config physically sensible."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.mmm_model.parameters import (
    AdstockConfig,
    ChannelPrior,
    ModelConfig,
    SaturationConfig,
)

pytestmark = pytest.mark.unit


class TestProfilePresets:
    @pytest.mark.parametrize("profile,chains,samples,warmup", [
        ("quick", 2, 300, 150),
        ("default", 4, 1000, 500),
        ("big_company", 4, 2000, 1000),
        ("expert", 8, 4000, 2000),
    ])
    def test_mcmc_settings_match_documented_presets(self, profile, chains, samples, warmup):
        cfg = ModelConfig.from_profile(profile)
        assert cfg.mcmc.num_chains == chains
        assert cfg.mcmc.num_samples == samples
        assert cfg.mcmc.num_warmup == warmup

    def test_unknown_profile_falls_back_to_default(self):
        cfg = ModelConfig.from_profile("not-a-real-profile")
        default_cfg = ModelConfig.from_profile("default")
        assert cfg.mcmc.num_chains == default_cfg.mcmc.num_chains
        assert cfg.mcmc.num_samples == default_cfg.mcmc.num_samples

    def test_expert_profile_uses_the_most_samples(self):
        # Sanity-check the profiles are actually ordered the way their names imply.
        quick = ModelConfig.from_profile("quick")
        expert = ModelConfig.from_profile("expert")
        assert expert.mcmc.num_samples > quick.mcmc.num_samples
        assert expert.mcmc.num_chains > quick.mcmc.num_chains

    def test_big_company_slope_never_exceeds_meridians_fixed_default(self):
        # meridian_runner.py silently re-centers slope > 1.0 (Meridian fixes
        # slope_m at exactly 1.0) -- the big_company preset must stay <= 1.0
        # or its channel_type_hints would be quietly ignored in production.
        cfg = ModelConfig.from_profile("big_company")
        assert cfg.default_channel_prior.saturation.slope <= 1.0


class TestAdstockConfig:
    def test_default_values(self):
        cfg = AdstockConfig()
        assert cfg.alpha == 0.5
        assert cfg.max_lag == 8

    @pytest.mark.parametrize("alpha", [-0.1, 1.1])
    def test_alpha_out_of_unit_interval_rejected(self, alpha):
        with pytest.raises(ValidationError):
            AdstockConfig(alpha=alpha)

    def test_max_lag_must_be_at_least_one(self):
        with pytest.raises(ValidationError):
            AdstockConfig(max_lag=0)


class TestSaturationConfig:
    def test_ec_must_be_positive(self):
        with pytest.raises(ValidationError):
            SaturationConfig(ec=0)

    def test_slope_must_be_positive(self):
        with pytest.raises(ValidationError):
            SaturationConfig(slope=0)


class TestChannelPrior:
    def test_defaults_are_included_and_positive_roi_priors(self):
        prior = ChannelPrior()
        assert prior.include is True
        assert prior.roi_prior_mean > 0
        assert prior.roi_prior_std > 0

    def test_include_false_can_be_set_explicitly(self):
        prior = ChannelPrior(include=False)
        assert prior.include is False
