"""Expert-level MMM model configuration and prior schemas."""

from __future__ import annotations

from typing import Any, Dict, Literal

from pydantic import BaseModel, Field


class AdstockConfig(BaseModel):
    """Geometric adstock (carry-over) parameters for one channel."""

    alpha: float = Field(default=0.5, ge=0.0, le=1.0, description="Decay factor per period")
    max_lag: int = Field(default=8, ge=1, le=52, description="Max carry-over window in periods")


class SaturationConfig(BaseModel):
    """Hill saturation curve parameters for one channel."""

    ec: float = Field(default=0.5, gt=0.0, description="Half-saturation as fraction of channel mean spend")
    slope: float = Field(default=1.0, gt=0.0, description="Hill slope / shape (1.0 = Michaelis-Menten)")


class ChannelPrior(BaseModel):
    """Per-channel transformation config and prior distributions."""

    adstock: AdstockConfig = Field(default_factory=AdstockConfig)
    saturation: SaturationConfig = Field(default_factory=SaturationConfig)
    roi_prior_mean: float = Field(default=1.0, gt=0.0, description="Prior mean ROI (revenue per $)")
    roi_prior_std: float = Field(default=1.0, gt=0.0, description="Prior std for ROI (HalfNormal)")
    include: bool = Field(default=True, description="Include this channel in the model")


class McmcConfig(BaseModel):
    """Sampler configuration (MCMC or MAP+Laplace approximation)."""

    num_chains: int = Field(default=4, ge=1, le=16)
    num_samples: int = Field(default=1000, ge=100, le=10000, description="Posterior draws to retain")
    num_warmup: int = Field(default=500, ge=50, le=5000, description="Warm-up / burn-in steps")
    target_accept_prob: float = Field(default=0.80, ge=0.5, le=0.99)
    max_tree_depth: int = Field(default=10, ge=5, le=15)
    seed: int = Field(default=42)


PRESET_PROFILES: Dict[str, Dict[str, Any]] = {
    "quick": {
        "description": "Fast exploration — fewer samples, good for data checks",
        "mcmc": {"num_chains": 2, "num_samples": 300, "num_warmup": 150, "target_accept_prob": 0.75},
        "channel_defaults": {"adstock": {"alpha": 0.4, "max_lag": 6}, "saturation": {"ec": 0.5, "slope": 1.0}},
    },
    "default": {
        "description": "Balanced settings for most use cases",
        "mcmc": {"num_chains": 4, "num_samples": 1000, "num_warmup": 500, "target_accept_prob": 0.80},
        "channel_defaults": {"adstock": {"alpha": 0.5, "max_lag": 8}, "saturation": {"ec": 0.5, "slope": 1.0}},
    },
    "big_company": {
        "description": (
            "Production-grade settings for large brands: multi-channel, multi-geo, TV-heavy. "
            "Longer carry-over for offline media, sharper saturation for digital."
        ),
        "mcmc": {"num_chains": 4, "num_samples": 2000, "num_warmup": 1000, "target_accept_prob": 0.85},
        "channel_defaults": {"adstock": {"alpha": 0.6, "max_lag": 13}, "saturation": {"ec": 0.5, "slope": 0.9}},
        # Slope capped at 1.0: Meridian's own shipped default fixes slope_m at
        # exactly 1.0 (Deterministic, not a free parameter). Values above 1.0
        # would be silently re-centered by meridian_runner.py, so these hints
        # must never exceed it.
        "channel_type_hints": {
            "tv": {"adstock": {"alpha": 0.7, "max_lag": 13}, "saturation": {"ec": 0.6, "slope": 0.8}},
            "ooh": {"adstock": {"alpha": 0.65, "max_lag": 10}, "saturation": {"ec": 0.55, "slope": 0.85}},
            "radio": {"adstock": {"alpha": 0.6, "max_lag": 8}, "saturation": {"ec": 0.5, "slope": 0.9}},
            "digital": {"adstock": {"alpha": 0.3, "max_lag": 4}, "saturation": {"ec": 0.4, "slope": 1.0}},
            "search": {"adstock": {"alpha": 0.2, "max_lag": 2}, "saturation": {"ec": 0.35, "slope": 1.0}},
            "social": {"adstock": {"alpha": 0.35, "max_lag": 5}, "saturation": {"ec": 0.45, "slope": 1.0}},
        },
    },
    "expert": {
        "description": (
            "Expert MMM modelling — maximum samples, tight diagnostics, full posterior. "
            "Use when model quality is paramount and runtime is acceptable."
        ),
        "mcmc": {
            "num_chains": 8, "num_samples": 4000, "num_warmup": 2000,
            "target_accept_prob": 0.90, "max_tree_depth": 12,
        },
        "channel_defaults": {"adstock": {"alpha": 0.5, "max_lag": 8}, "saturation": {"ec": 0.5, "slope": 1.0}},
    },
}


class ModelConfig(BaseModel):
    """Complete expert-level model configuration."""

    profile: Literal["quick", "default", "big_company", "expert"] = "default"
    mcmc: McmcConfig = Field(default_factory=McmcConfig)
    channel_priors: Dict[str, ChannelPrior] = Field(
        default_factory=dict,
        description="Per-channel config keyed by channel_id or name. Overrides default_channel_prior.",
    )
    default_channel_prior: ChannelPrior = Field(
        default_factory=ChannelPrior,
        description="Fallback prior for channels not in channel_priors.",
    )
    baseline_prior_std: float = Field(default=0.1, gt=0.0)
    trend_prior_std: float = Field(default=0.05, gt=0.0)
    extra: Dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def from_profile(cls, profile: str) -> "ModelConfig":
        resolved_profile = profile if profile in PRESET_PROFILES else "default"
        preset = PRESET_PROFILES[resolved_profile]
        mcmc_cfg = McmcConfig(**preset.get("mcmc", {}))
        ch_defs = preset.get("channel_defaults", {})
        default_prior = ChannelPrior(
            adstock=AdstockConfig(**ch_defs.get("adstock", {})),
            saturation=SaturationConfig(**ch_defs.get("saturation", {})),
        )
        return cls(
            profile=resolved_profile,  # type: ignore[arg-type]
            mcmc=mcmc_cfg,
            default_channel_prior=default_prior,
        )


# Backward-compatible alias
class ModelParameters(BaseModel):
    """Legacy hyperparameters schema — prefer ModelConfig for new endpoints."""

    n_chains: int = Field(default=4, ge=1, le=16)
    n_adapt: int = Field(default=500, ge=0)
    n_burnin: int = Field(default=500, ge=0)
    n_keep: int = Field(default=1000, ge=10)
    media_priors: Dict[str, Any] = Field(default_factory=dict)
    adstock: Dict[str, Any] = Field(default_factory=dict)
    saturation: Dict[str, Any] = Field(default_factory=dict)
    extra: Dict[str, Any] = Field(default_factory=dict)

    def to_model_config(self) -> ModelConfig:
        return ModelConfig(
            mcmc=McmcConfig(
                num_chains=self.n_chains,
                num_samples=self.n_keep,
                num_warmup=self.n_burnin,
            ),
        )
