"""Generate realistic synthetic MMM datasets with known ground truth.

The output is shaped so it round-trips cleanly into Meridian's
``InputData`` tensors: per-geo, per-week media + controls + revenue
KPI, all aligned on the same time index. The dataset bakes in known
adstock, saturation and ROI per channel so downstream tests can
compare Meridian's fitted parameters against the true ones.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from app.models.data_management.enums import (
    ControlCategory,
    Frequency,
    KpiType,
    MetricType,
)
from app.services.common.base import BaseService


# --------------------------------------------------------------------------- #
# Catalog of channels + geos used as defaults                                 #
# --------------------------------------------------------------------------- #

DEFAULT_CHANNELS: List[Dict[str, Any]] = [
    {
        "name": "TV_Brand",
        "tags": {"type": "TV", "funnel": "Upper", "brand_or_perf": "Brand"},
        "base_spend": 50_000.0, "spend_seasonality": 0.30,
        "adstock_alpha": 0.50, "saturation_ec": 100_000.0, "true_roi": 1.5,
        "cpm": 12.0,
    },
    {
        "name": "TV_DR",
        "tags": {"type": "TV", "funnel": "Lower", "brand_or_perf": "Performance"},
        "base_spend": 30_000.0, "spend_seasonality": 0.40,
        "adstock_alpha": 0.30, "saturation_ec": 60_000.0, "true_roi": 2.0,
        "cpm": 12.0,
    },
    {
        "name": "Meta_Awareness",
        "tags": {"type": "Social", "funnel": "Upper",
                 "brand_or_perf": "Brand", "partner": "Meta"},
        "base_spend": 25_000.0, "spend_seasonality": 0.35,
        "adstock_alpha": 0.20, "saturation_ec": 50_000.0, "true_roi": 1.8,
        "cpm": 8.0,
    },
    {
        "name": "Meta_Performance",
        "tags": {"type": "Social", "funnel": "Lower",
                 "brand_or_perf": "Performance", "partner": "Meta"},
        "base_spend": 40_000.0, "spend_seasonality": 0.45,
        "adstock_alpha": 0.10, "saturation_ec": 70_000.0, "true_roi": 2.5,
        "cpm": 5.0,
    },
    {
        "name": "Google_Search",
        "tags": {"type": "Search", "funnel": "Lower",
                 "brand_or_perf": "Performance", "partner": "Google"},
        "base_spend": 35_000.0, "spend_seasonality": 0.25,
        "adstock_alpha": 0.05, "saturation_ec": 80_000.0, "true_roi": 3.0,
        "cpm": 3.0,
    },
    {
        "name": "Programmatic_Display",
        "tags": {"type": "Display", "funnel": "Mid", "brand_or_perf": "Brand"},
        "base_spend": 15_000.0, "spend_seasonality": 0.30,
        "adstock_alpha": 0.25, "saturation_ec": 30_000.0, "true_roi": 1.2,
        "cpm": 4.0,
    },
]


DEFAULT_GEOS: List[Dict[str, Any]] = [
    {"code": "US-East", "population": 50_000_000, "scale": 1.0},
    {"code": "US-West", "population": 30_000_000, "scale": 0.65},
]


DEFAULT_GROUPS: List[Dict[str, Any]] = [
    {"name": "Upper Funnel",
     "description": "Awareness & consideration drivers.",
     "filter": {"tags.funnel": "Upper"}},
    {"name": "Lower Funnel",
     "description": "Conversion-oriented channels.",
     "filter": {"tags.funnel": "Lower"}},
    {"name": "Social",
     "description": "All paid social channels.",
     "filter": {"tags.type": "Social"}},
    {"name": "TV",
     "description": "Linear + streaming TV.",
     "filter": {"tags.type": "TV"}},
    {"name": "Brand Building",
     "description": "Brand-oriented investments.",
     "filter": {"tags.brand_or_perf": "Brand"}},
    {"name": "Performance",
     "description": "Direct-response / performance channels.",
     "filter": {"tags.brand_or_perf": "Performance"}},
]


# --------------------------------------------------------------------------- #
# Output container                                                            #
# --------------------------------------------------------------------------- #

@dataclass
class GeneratedDataset:
    """In-memory result of the generator before persistence.

    ``data_points``, ``controls`` and ``kpi_points`` reference channels
    by **name** (not by id) — the controller remaps to ObjectIds at
    persist time after the channel documents have been inserted.
    """

    dataset: Dict[str, Any]
    channels: List[Dict[str, Any]]
    channel_groups: List[Dict[str, Any]]
    data_points: List[Dict[str, Any]]
    controls: List[Dict[str, Any]]
    kpi_points: List[Dict[str, Any]]
    ground_truth: Dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# The service                                                                 #
# --------------------------------------------------------------------------- #

class DummyDataService(BaseService):
    """Produce a realistic, Meridian-ready synthetic dataset."""

    def __init__(self, seed: Optional[int] = None) -> None:
        super().__init__(seed=seed)
        self.seed = seed
        self.rng = random.Random(seed)

    # ----- public API --------------------------------------------------- #

    def generate(
        self,
        *,
        dataset_name: str = "Dummy MMM Dataset",
        description: Optional[str] = None,
        n_periods: int = 104,
        frequency: Frequency = Frequency.WEEKLY,
        start_date: Optional[datetime] = None,
        geos: Optional[List[str]] = None,
        kpi_name: str = "revenue",
        currency: str = "USD",
        base_kpi: float = 1_000_000.0,
        noise: float = 0.05,
    ) -> GeneratedDataset:
        """Build a synthetic dataset and return it in memory."""

        geo_specs = self._resolve_geos(geos)
        channels_spec = DEFAULT_CHANNELS

        if start_date is None:
            start_date = datetime.utcnow() - timedelta(weeks=n_periods)
        dates = self._build_date_index(start_date, n_periods, frequency)

        # ----- channels + media data points ----- #
        channels_out: List[Dict[str, Any]] = []
        data_points: List[Dict[str, Any]] = []
        contributions: Dict[tuple, List[float]] = {}

        for ch in channels_spec:
            channels_out.append({
                "name": ch["name"],
                "tags": dict(ch["tags"]),
                "metric_types": [MetricType.SPEND.value, MetricType.IMPRESSIONS.value],
                "is_derived": False,
                "transformations": [],
            })

            for geo in geo_specs:
                spend = self._channel_spend(ch, dates, geo)
                impressions = [s * 1000.0 / max(ch["cpm"], 0.01) for s in spend]

                for d, s, imp in zip(dates, spend, impressions):
                    data_points.append({
                        "channel_name": ch["name"],
                        "geo": geo["code"],
                        "date": d,
                        "metric_type": MetricType.SPEND.value,
                        "value": round(s, 2),
                    })
                    data_points.append({
                        "channel_name": ch["name"],
                        "geo": geo["code"],
                        "date": d,
                        "metric_type": MetricType.IMPRESSIONS.value,
                        "value": round(imp, 0),
                    })

                adstocked = self._adstock(spend, ch["adstock_alpha"])
                saturated = [self._hill(x, ch["saturation_ec"]) for x in adstocked]
                contrib = [
                    ch["true_roi"] * geo["scale"] * 100_000.0 * s
                    for s in saturated
                ]
                contributions[(ch["name"], geo["code"])] = contrib

        # ----- controls ----- #
        controls: List[Dict[str, Any]] = []
        price = self._price_series(dates)
        holiday = self._holiday_series(dates)
        weather = self._weather_series(dates)
        for geo in geo_specs:
            for d, v in zip(dates, price):
                controls.append({
                    "name": "price_index", "category": ControlCategory.PRICE.value,
                    "geo": geo["code"], "date": d, "value": round(v, 4),
                })
            for d, v in zip(dates, holiday):
                controls.append({
                    "name": "holiday", "category": ControlCategory.HOLIDAY.value,
                    "geo": geo["code"], "date": d, "value": v,
                })
            for d, v in zip(dates, weather):
                controls.append({
                    "name": "weather_temp_f", "category": ControlCategory.WEATHER.value,
                    "geo": geo["code"], "date": d, "value": round(v, 1),
                })

        # ----- KPI = base + media + controls + noise ----- #
        kpi_points: List[Dict[str, Any]] = []
        for geo in geo_specs:
            base = base_kpi * geo["scale"]
            for i, d in enumerate(dates):
                media_contrib = sum(
                    contributions[(ch["name"], geo["code"])][i]
                    for ch in channels_spec
                )
                price_effect = (1.0 - price[i]) * 80_000.0 * geo["scale"]
                holiday_effect = holiday[i] * 120_000.0 * geo["scale"]
                noise_val = self.rng.gauss(0, base * noise)
                kpi = base + media_contrib + price_effect + holiday_effect + noise_val
                kpi_points.append({
                    "geo": geo["code"],
                    "date": d,
                    "value": round(max(kpi, 0.0), 2),
                })

        # ----- channel groups ----- #
        groups = [
            {
                "name": g["name"],
                "description": g["description"],
                "filter": dict(g["filter"]),
                "explicit_channel_ids": None,
            }
            for g in DEFAULT_GROUPS
        ]

        # ----- dataset metadata ----- #
        dataset = {
            "name": dataset_name,
            "description": description,
            "frequency": frequency.value,
            "time_start": dates[0],
            "time_end": dates[-1],
            "geos": [g["code"] for g in geo_specs],
            "populations": {g["code"]: float(g["population"]) for g in geo_specs},
            "kpi_name": kpi_name,
            "kpi_type": KpiType.REVENUE.value,
            "currency": currency,
            "n_channels": len(channels_out),
            "n_data_points": len(data_points),
            "raw_source": {"kind": "dummy", "seed": self.seed},
            "schema_version": 1,
        }

        ground_truth = {
            "base_kpi": base_kpi,
            "channels": [
                {
                    "name": ch["name"],
                    "adstock_alpha": ch["adstock_alpha"],
                    "saturation_ec": ch["saturation_ec"],
                    "true_roi": ch["true_roi"],
                }
                for ch in channels_spec
            ],
        }

        return GeneratedDataset(
            dataset=dataset,
            channels=channels_out,
            channel_groups=groups,
            data_points=data_points,
            controls=controls,
            kpi_points=kpi_points,
            ground_truth=ground_truth,
        )

    # ----- internal helpers --------------------------------------------- #

    def _resolve_geos(self, geos: Optional[List[str]]) -> List[Dict[str, Any]]:
        if not geos:
            return DEFAULT_GEOS
        return [
            {"code": code, "population": 10_000_000, "scale": 1.0}
            for code in geos
        ]

    def _build_date_index(
        self,
        start: datetime,
        n: int,
        freq: Frequency,
    ) -> List[datetime]:
        if freq == Frequency.WEEKLY:
            step = timedelta(weeks=1)
            start = start - timedelta(days=start.weekday())
        elif freq == Frequency.DAILY:
            step = timedelta(days=1)
        else:
            step = timedelta(days=30)
        return [start + step * i for i in range(n)]

    def _channel_spend(
        self,
        spec: Dict[str, Any],
        dates: List[datetime],
        geo: Dict[str, Any],
    ) -> List[float]:
        """Trend + yearly seasonality + occasional campaign pulses."""
        base = spec["base_spend"] * geo["scale"]
        season_amp = spec["spend_seasonality"]
        out: List[float] = []
        for i, d in enumerate(dates):
            week = d.isocalendar()[1]
            seasonal = 1.0 + season_amp * math.sin(2 * math.pi * (week - 10) / 52)
            trend = 1.0 + 0.0015 * i
            pulse = 1.5 if self.rng.random() < 0.05 else 1.0
            spend = base * seasonal * trend * pulse
            spend *= 1 + self.rng.gauss(0, 0.05)
            out.append(max(spend, 0.0))
        return out

    @staticmethod
    def _adstock(series: List[float], alpha: float) -> List[float]:
        """Geometric adstock: x'_t = x_t + alpha * x'_{t-1}."""
        out = [series[0]]
        for x in series[1:]:
            out.append(x + alpha * out[-1])
        return out

    @staticmethod
    def _hill(x: float, ec: float, slope: float = 2.0) -> float:
        """Hill saturation: x^s / (x^s + ec^s)."""
        if x <= 0:
            return 0.0
        return (x ** slope) / ((x ** slope) + (ec ** slope))

    def _price_series(self, dates: List[datetime]) -> List[float]:
        out: List[float] = []
        current = 1.0
        for _ in dates:
            if self.rng.random() < 0.02:
                current = max(0.85, min(1.15, current + self.rng.gauss(0, 0.05)))
            out.append(current + self.rng.gauss(0, 0.005))
        return out

    def _holiday_series(self, dates: List[datetime]) -> List[float]:
        out: List[float] = []
        for d in dates:
            week = d.isocalendar()[1]
            out.append(1.0 if (47 <= week <= 52 or week == 1) else 0.0)
        return out

    def _weather_series(self, dates: List[datetime]) -> List[float]:
        out: List[float] = []
        for d in dates:
            week = d.isocalendar()[1]
            t = 60.0 + 25.0 * math.sin(2 * math.pi * (week - 12) / 52)
            out.append(t + self.rng.gauss(0, 3))
        return out
