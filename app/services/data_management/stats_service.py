"""Summary statistics service for pre-modelling data exploration.

Uses MongoDB 7.0 aggregation operators ($percentile, $stdDevPop) and
numpy for the spend correlation matrix.
"""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.models.data_management import (
    CHANNELS_COLLECTION,
    CONTROLS_COLLECTION,
    DATA_POINTS_COLLECTION,
    KPI_POINTS_COLLECTION,
)
from app.schemas.data_management.stats import (
    ChannelStats,
    ControlStats,
    DatasetStatsResponse,
    KpiStats,
)
from app.services.common.base import BaseService


class StatsService(BaseService):
    """Compute comprehensive summary statistics for a dataset."""

    async def compute(
        self,
        dataset_id: str,
        db: AsyncIOMotorDatabase,
    ) -> DatasetStatsResponse:

        ch_name_by_id = await self._channel_names(dataset_id, db)

        channels_stats = await self._channel_stats(dataset_id, ch_name_by_id, db)
        kpi_stat = await self._kpi_stats(dataset_id, db)
        controls_stats = await self._controls_stats(dataset_id, db)
        correlation = await self._spend_correlation(dataset_id, ch_name_by_id, db)

        # date range + distinct counts
        date_agg = await db[DATA_POINTS_COLLECTION].aggregate(
            [
                {"$match": {"dataset_id": dataset_id}},
                {
                    "$group": {
                        "_id": None,
                        "min_date": {"$min": "$date"},
                        "max_date": {"$max": "$date"},
                    }
                },
            ]
        ).to_list(length=1)

        n_periods_agg = await db[DATA_POINTS_COLLECTION].aggregate(
            [
                {"$match": {"dataset_id": dataset_id}},
                {"$group": {"_id": "$date"}},
                {"$count": "n"},
            ]
        ).to_list(length=1)

        n_geos_agg = await db[DATA_POINTS_COLLECTION].aggregate(
            [
                {"$match": {"dataset_id": dataset_id}},
                {"$group": {"_id": "$geo"}},
                {"$count": "n"},
            ]
        ).to_list(length=1)

        return DatasetStatsResponse(
            dataset_id=dataset_id,
            n_periods=n_periods_agg[0]["n"] if n_periods_agg else 0,
            n_geos=n_geos_agg[0]["n"] if n_geos_agg else 0,
            n_channels=len(ch_name_by_id),
            date_start=date_agg[0]["min_date"] if date_agg else None,
            date_end=date_agg[0]["max_date"] if date_agg else None,
            channels=channels_stats,
            kpi=kpi_stat,
            controls=controls_stats,
            spend_correlation=correlation,
            computed_at=datetime.utcnow(),
        )

    # ------------------------------------------------------------------ #
    # Per-channel statistics                                               #
    # ------------------------------------------------------------------ #

    async def _channel_stats(
        self,
        dataset_id: str,
        ch_name_by_id: Dict[str, str],
        db: AsyncIOMotorDatabase,
    ) -> List[ChannelStats]:
        # Collect all values per (channel, metric_type) for numpy-based percentiles
        # (avoids the $percentile operator which requires MongoDB 7.0+)
        pipeline = [
            {"$match": {"dataset_id": dataset_id}},
            {
                "$group": {
                    "_id": {"channel_id": "$channel_id", "metric_type": "$metric_type"},
                    "n": {"$sum": 1},
                    "n_zeros": {
                        "$sum": {"$cond": [{"$eq": ["$value", 0]}, 1, 0]}
                    },
                    "mean": {"$avg": "$value"},
                    "std": {"$stdDevPop": "$value"},
                    "min": {"$min": "$value"},
                    "max": {"$max": "$value"},
                    "total": {"$sum": "$value"},
                    "values": {"$push": "$value"},
                }
            },
            {"$sort": {"_id.channel_id": 1, "_id.metric_type": 1}},
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)

        stats = []
        for row in rows:
            ch_id = row["_id"]["channel_id"]
            n = row["n"]
            mean = row["mean"]
            std = row.get("std") or 0.0
            cv = (std / mean) if mean and mean > 0 else 0.0
            arr = np.array(row["values"], dtype=float)
            p25 = float(np.percentile(arr, 25)) if len(arr) else 0.0
            p75 = float(np.percentile(arr, 75)) if len(arr) else 0.0
            stats.append(
                ChannelStats(
                    channel_id=ch_id,
                    channel_name=ch_name_by_id.get(ch_id, ch_id),
                    metric_type=row["_id"]["metric_type"],
                    n_observations=n,
                    n_zeros=row["n_zeros"],
                    zero_pct=round(row["n_zeros"] / n * 100, 2) if n else 0.0,
                    mean=round(mean, 4),
                    std=round(std, 4),
                    cv=round(cv, 4),
                    min=round(row["min"], 4),
                    p25=round(p25, 4),
                    p75=round(p75, 4),
                    max=round(row["max"], 4),
                    total=round(row["total"], 2),
                )
            )
        return stats

    # ------------------------------------------------------------------ #
    # KPI statistics                                                       #
    # ------------------------------------------------------------------ #

    async def _kpi_stats(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> Optional[KpiStats]:
        pipeline = [
            {"$match": {"dataset_id": dataset_id}},
            {
                "$group": {
                    "_id": "$date",
                    "value": {"$sum": "$value"},
                }
            },
            {"$sort": {"_id": 1}},
        ]
        rows = await db[KPI_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        if not rows:
            return None

        values = [r["value"] for r in rows]
        arr = np.array(values, dtype=float)
        n = len(arr)

        # Linear trend via least-squares
        if n >= 2:
            x = np.arange(n, dtype=float)
            coeffs = np.polyfit(x, arr, 1)
            slope, intercept = float(coeffs[0]), float(coeffs[1])
            fitted_first = intercept
            fitted_last = slope * (n - 1) + intercept
            trend_pct = (
                round((fitted_last - fitted_first) / fitted_first * 100, 2)
                if fitted_first > 0
                else 0.0
            )
        else:
            trend_pct = 0.0

        sorted_vals = sorted(values)
        p25 = float(np.percentile(arr, 25))
        p75 = float(np.percentile(arr, 75))

        return KpiStats(
            n_observations=n,
            mean=round(float(arr.mean()), 2),
            std=round(float(arr.std()), 2),
            min=round(float(arr.min()), 2),
            p25=round(p25, 2),
            p75=round(p75, 2),
            max=round(float(arr.max()), 2),
            total=round(float(arr.sum()), 2),
            trend_pct=trend_pct,
        )

    # ------------------------------------------------------------------ #
    # Controls statistics                                                  #
    # ------------------------------------------------------------------ #

    async def _controls_stats(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> List[ControlStats]:
        pipeline = [
            {"$match": {"dataset_id": dataset_id}},
            {
                "$group": {
                    "_id": {"name": "$name", "category": "$category"},
                    "n": {"$sum": 1},
                    "mean": {"$avg": "$value"},
                    "std": {"$stdDevPop": "$value"},
                    "min": {"$min": "$value"},
                    "max": {"$max": "$value"},
                }
            },
            {"$sort": {"_id.name": 1}},
        ]
        rows = await db[CONTROLS_COLLECTION].aggregate(pipeline).to_list(length=None)
        return [
            ControlStats(
                name=r["_id"]["name"],
                category=r["_id"]["category"],
                n_observations=r["n"],
                mean=round(r["mean"], 4),
                std=round(r.get("std") or 0.0, 4),
                min=round(r["min"], 4),
                max=round(r["max"], 4),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------ #
    # Spend correlation matrix                                             #
    # ------------------------------------------------------------------ #

    async def _spend_correlation(
        self,
        dataset_id: str,
        ch_name_by_id: Dict[str, str],
        db: AsyncIOMotorDatabase,
    ) -> Dict[str, Dict[str, float]]:
        pipeline = [
            {"$match": {"dataset_id": dataset_id, "metric_type": "spend"}},
            {
                "$group": {
                    "_id": {"channel_id": "$channel_id", "date": "$date"},
                    "value": {"$sum": "$value"},
                }
            },
            {"$sort": {"_id.date": 1}},
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        if not rows:
            return {}

        ch_series: Dict[str, Dict[datetime, float]] = defaultdict(dict)
        all_dates: set = set()
        for row in rows:
            ch_id = row["_id"]["channel_id"]
            date = row["_id"]["date"]
            ch_series[ch_id][date] = row["value"]
            all_dates.add(date)

        ch_ids = sorted(ch_series.keys())
        if len(ch_ids) < 2:
            return {}

        sorted_dates = sorted(all_dates)
        matrix = np.array(
            [[ch_series[ch_id].get(d, 0.0) for d in sorted_dates] for ch_id in ch_ids],
            dtype=float,
        )

        # Drop zero-variance rows
        std_devs = matrix.std(axis=1)
        valid = std_devs > 0
        valid_ids = [ch_ids[i] for i in range(len(ch_ids)) if valid[i]]
        valid_matrix = matrix[valid]

        if valid_matrix.shape[0] < 2:
            return {}

        corr_matrix = np.corrcoef(valid_matrix)

        result: Dict[str, Dict[str, float]] = {}
        for i, ch_id_a in enumerate(valid_ids):
            name_a = ch_name_by_id.get(ch_id_a, ch_id_a)
            result[name_a] = {}
            for j, ch_id_b in enumerate(valid_ids):
                name_b = ch_name_by_id.get(ch_id_b, ch_id_b)
                v = float(corr_matrix[i, j])
                result[name_a][name_b] = round(v, 3) if not math.isnan(v) else 0.0
        return result

    # ------------------------------------------------------------------ #
    # Helpers                                                              #
    # ------------------------------------------------------------------ #

    async def _channel_names(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> Dict[str, str]:
        """Real channels only.

        A derived channel is a transformed copy of one of these, so including
        it double-counted spend in the totals and put a ~1.0 cell in the
        correlation matrix against the very channel it came from -- a
        "finding" that is arithmetic, not insight.
        """
        docs = await db[CHANNELS_COLLECTION].find(
            {"dataset_id": dataset_id, "is_derived": {"$ne": True}},
            {"_id": 1, "name": 1},
        ).to_list(length=None)
        return {str(d["_id"]): d["name"] for d in docs}
