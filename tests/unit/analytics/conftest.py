"""Shared synthetic fixtures for ScenarioEngine / analytics unit tests.

Builds a fake ``mmm_model.results`` document by hand (the same shape
``mmm_controller._fit_model_background`` persists to MongoDB) so
ScenarioEngine can be exercised with zero I/O and a fully known ground
truth — no live model training, no database.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pytest


N_HIST = 120  # ~2.3 years weekly — enough for trend+seasonal extrapolation


def _build_decomposition(start: datetime, n: int) -> list[dict]:
    rows = []
    for t in range(n):
        d = start + timedelta(weeks=t)
        trend = 1000.0 + 2.0 * t
        seasonal = 200.0 * np.sin(2 * np.pi * (d.isocalendar()[1] / 52.0))
        rows.append({
            "date": d.strftime("%Y-%m-%d"),
            "kpi_actual": 0.0, "kpi_predicted": 0.0,
            "baseline": 5000.0 + seasonal,
            "trend": trend,
            "channels": {}, "residual": 0.0,
        })
    return rows


@pytest.fixture
def hist_start() -> datetime:
    return datetime(2023, 1, 2)


@pytest.fixture
def model_results(hist_start) -> dict:
    """Two channels, alpha=0.7 saturation, real decay/seasonality — the
    fixture every ScenarioEngine test builds on."""
    decomp = _build_decomposition(hist_start, N_HIST)

    response_curves = [
        {
            "channel_id": "ch1", "channel_name": "TV",
            "points": [
                {"spend": s, "response": 3000 * s ** 0.7 / (s ** 0.7 + 5000 ** 0.7), "marginal_response": 0}
                for s in np.linspace(0, 20000, 30)
            ],
            "current_spend_mean": 8000, "current_response": 1500, "saturation_pct": 50,
        },
        {
            "channel_id": "ch2", "channel_name": "Search",
            "points": [
                {"spend": s, "response": 2000 * s ** 1.0 / (s ** 1.0 + 3000 ** 1.0), "marginal_response": 0}
                for s in np.linspace(0, 15000, 30)
            ],
            "current_spend_mean": 4000, "current_response": 900, "saturation_pct": 40,
        },
    ]
    channel_roi = [
        {"channel_id": "ch1", "channel_name": "TV", "roi_mean": 1.8, "roi_std": 0.3,
         "roi_p5": 1.3, "roi_p25": 1.6, "roi_p75": 2.0, "roi_p95": 2.4, "mroi": 1.0,
         "total_spend": 100000, "total_contribution": 180000, "contribution_pct": 30},
        {"channel_id": "ch2", "channel_name": "Search", "roi_mean": 2.5, "roi_std": 0.4,
         "roi_p5": 1.8, "roi_p25": 2.2, "roi_p75": 2.8, "roi_p95": 3.2, "mroi": 1.5,
         "total_spend": 50000, "total_contribution": 125000, "contribution_pct": 20},
    ]
    adstock_params = [
        {"channel_id": "ch1", "channel_name": "TV", "alpha": 0.6, "max_lag": 6},
        {"channel_id": "ch2", "channel_name": "Search", "alpha": 0.2, "max_lag": 2},
    ]
    return {
        "response_curves": response_curves,
        "channel_roi": channel_roi,
        "baseline": {"mean": 5000 * N_HIST, "std": 100, "contribution_pct": 40},
        "decomposition": decomp,
        "adstock_params": adstock_params,
    }


@pytest.fixture
def scenario_start(hist_start) -> datetime:
    return hist_start + timedelta(weeks=N_HIST)
