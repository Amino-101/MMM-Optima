"""Data quality validation service.

Runs 10 checks against a persisted dataset and returns a structured report.
All DB-heavy work is done via aggregation pipelines to avoid loading raw
documents into Python memory.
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
    DATASETS_COLLECTION,
    KPI_POINTS_COLLECTION,
)
from app.schemas.data_management.quality import (
    CheckResult,
    Severity,
    ValidationReport,
    ValidationSummary,
)
from app.services.common.base import BaseService


# Expected period length in days per declared frequency
_PERIOD_DAYS: Dict[str, int] = {"daily": 1, "weekly": 7, "monthly": 30}

# Thresholds
_MIN_PERIODS = 52       # absolute minimum — error below
_REC_PERIODS = 104      # recommended 2 years — warning below
_MAX_ZERO_STREAK = 4    # consecutive zero-spend weeks before WARNING
_HIGH_CORR = 0.95       # channel correlation threshold for WARNING
_OUTLIER_Z = 3.0        # z-score above which a spend value is an outlier


class DataQualityService(BaseService):
    """Run a battery of pre-modelling quality checks on a dataset."""

    async def validate(
        self,
        dataset_id: str,
        dataset_doc: Dict[str, Any],
        db: AsyncIOMotorDatabase,
    ) -> ValidationReport:
        """Execute all checks and return a combined report."""

        # Pre-fetch shared resources used by multiple checks
        ch_name_by_id = await self._channel_names(dataset_id, db)
        declared_freq: str = dataset_doc.get("frequency", "weekly")
        sorted_dates = await self._unique_dates(dataset_id, db)

        checks: List[CheckResult] = []
        checks.append(await self._check_kpi_present(dataset_id, db))
        checks.append(self._check_minimum_periods(sorted_dates))
        checks.append(self._check_frequency_match(sorted_dates, declared_freq))
        checks.append(self._check_time_gaps(sorted_dates, declared_freq))
        checks.append(await self._check_channel_geo_coverage(dataset_id, ch_name_by_id, db))
        checks.append(await self._check_zero_spend_streaks(dataset_id, ch_name_by_id, db))
        checks.append(await self._check_kpi_alignment(dataset_id, db))
        checks.append(await self._check_outliers(dataset_id, ch_name_by_id, db))
        checks.append(await self._check_controls_present(dataset_id, db))
        checks.append(await self._check_multicollinearity(dataset_id, ch_name_by_id, db))

        severities = [c.severity for c in checks]
        if Severity.ERROR in severities:
            overall = Severity.ERROR
        elif Severity.WARNING in severities:
            overall = Severity.WARNING
        else:
            overall = Severity.OK

        summary = ValidationSummary(
            total_checks=len(checks),
            ok=sum(1 for c in checks if c.severity == Severity.OK),
            warnings=sum(1 for c in checks if c.severity == Severity.WARNING),
            errors=sum(1 for c in checks if c.severity == Severity.ERROR),
        )

        return ValidationReport(
            dataset_id=dataset_id,
            status=overall,
            checks=checks,
            summary=summary,
            validated_at=datetime.utcnow(),
        )

    # ------------------------------------------------------------------ #
    # Individual checks                                                    #
    # ------------------------------------------------------------------ #

    async def _check_kpi_present(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> CheckResult:
        count = await db[KPI_POINTS_COLLECTION].count_documents(
            {"dataset_id": dataset_id}
        )
        if count == 0:
            return CheckResult(
                check="kpi_present",
                severity=Severity.ERROR,
                message="No KPI data found. The model cannot run without a target variable.",
                details={"kpi_count": 0},
            )
        return CheckResult(
            check="kpi_present",
            severity=Severity.OK,
            message=f"{count} KPI observations found.",
            details={"kpi_count": count},
        )

    def _check_minimum_periods(self, dates: List[datetime]) -> CheckResult:
        n = len(dates)
        if n < _MIN_PERIODS:
            return CheckResult(
                check="minimum_periods",
                severity=Severity.ERROR,
                message=(
                    f"Only {n} periods found. Meridian requires at least "
                    f"{_MIN_PERIODS} (1 year). Results will be unreliable."
                ),
                details={"n_periods": n, "minimum": _MIN_PERIODS, "recommended": _REC_PERIODS},
            )
        if n < _REC_PERIODS:
            return CheckResult(
                check="minimum_periods",
                severity=Severity.WARNING,
                message=(
                    f"{n} periods found — below the recommended {_REC_PERIODS} "
                    f"(2 years). Consider extending the training window."
                ),
                details={"n_periods": n, "minimum": _MIN_PERIODS, "recommended": _REC_PERIODS},
            )
        return CheckResult(
            check="minimum_periods",
            severity=Severity.OK,
            message=f"{n} periods found — meets the 2-year recommendation.",
            details={"n_periods": n, "minimum": _MIN_PERIODS, "recommended": _REC_PERIODS},
        )

    def _check_frequency_match(
        self, dates: List[datetime], declared_freq: str
    ) -> CheckResult:
        if len(dates) < 2:
            return CheckResult(
                check="frequency_match",
                severity=Severity.OK,
                message="Insufficient data to detect frequency.",
                details={},
            )
        gaps = sorted([(dates[i + 1] - dates[i]).days for i in range(len(dates) - 1)])
        median_gap = gaps[len(gaps) // 2]
        expected = _PERIOD_DAYS.get(declared_freq, 7)

        if abs(median_gap - expected) <= 2:
            return CheckResult(
                check="frequency_match",
                severity=Severity.OK,
                message=f"Detected frequency matches declared '{declared_freq}' (median gap {median_gap}d).",
                details={"declared": declared_freq, "median_gap_days": median_gap},
            )
        detected = (
            "daily" if median_gap <= 2
            else "weekly" if median_gap <= 10
            else "monthly"
        )
        return CheckResult(
            check="frequency_match",
            severity=Severity.ERROR,
            message=(
                f"Declared frequency is '{declared_freq}' (expected ~{expected}d gap) "
                f"but detected median gap is {median_gap}d (~{detected}). "
                "Re-import with the correct frequency setting."
            ),
            details={
                "declared": declared_freq,
                "detected": detected,
                "median_gap_days": median_gap,
            },
        )

    def _check_time_gaps(
        self, dates: List[datetime], declared_freq: str
    ) -> CheckResult:
        if len(dates) < 2:
            return CheckResult(
                check="time_gaps",
                severity=Severity.OK,
                message="Insufficient data to check for gaps.",
                details={},
            )
        expected = _PERIOD_DAYS.get(declared_freq, 7)
        threshold = expected * 1.6  # allow 60% slack (e.g. 11d for weekly)
        gaps_found = []
        for i in range(len(dates) - 1):
            gap = (dates[i + 1] - dates[i]).days
            if gap > threshold:
                n_missing = round(gap / expected) - 1
                gaps_found.append(
                    {
                        "after_date": dates[i].date().isoformat(),
                        "before_date": dates[i + 1].date().isoformat(),
                        "gap_days": gap,
                        "estimated_missing_periods": n_missing,
                    }
                )
        if gaps_found:
            return CheckResult(
                check="time_gaps",
                severity=Severity.ERROR,
                message=(
                    f"{len(gaps_found)} gap(s) detected in the time series. "
                    "Missing periods break Meridian's contiguous-time assumption."
                ),
                details={"gaps": gaps_found},
            )
        return CheckResult(
            check="time_gaps",
            severity=Severity.OK,
            message="No gaps detected — time series is contiguous.",
            details={"gaps": []},
        )

    async def _check_channel_geo_coverage(
        self,
        dataset_id: str,
        ch_name_by_id: Dict[str, str],
        db: AsyncIOMotorDatabase,
    ) -> CheckResult:
        pipeline = [
            {"$match": {
                "dataset_id": dataset_id,
                "metric_type": "spend",
                "channel_id": {"$in": list(ch_name_by_id.keys())},
            }},
            {"$group": {"_id": {"channel_id": "$channel_id", "geo": "$geo"}}},
        ]
        combos = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)

        all_channels = {c["_id"]["channel_id"] for c in combos}
        all_geos = {c["_id"]["geo"] for c in combos}
        present = {(c["_id"]["channel_id"], c["_id"]["geo"]) for c in combos}
        expected = {(ch, g) for ch in all_channels for g in all_geos}
        missing = expected - present

        if missing:
            missing_display = sorted(
                [
                    {"channel": ch_name_by_id.get(ch, ch), "geo": geo}
                    for ch, geo in missing
                ],
                key=lambda x: (x["channel"], x["geo"]),
            )
            return CheckResult(
                check="channel_geo_coverage",
                severity=Severity.WARNING,
                message=(
                    f"{len(missing)} channel × geo combination(s) have no spend data. "
                    "Meridian requires balanced panel data across all geos."
                ),
                details={"missing_combinations": missing_display, "n_missing": len(missing)},
            )
        return CheckResult(
            check="channel_geo_coverage",
            severity=Severity.OK,
            message=f"All {len(all_channels)} channel(s) × {len(all_geos)} geo(s) fully covered.",
            details={"n_channels": len(all_channels), "n_geos": len(all_geos)},
        )

    async def _check_zero_spend_streaks(
        self,
        dataset_id: str,
        ch_name_by_id: Dict[str, str],
        db: AsyncIOMotorDatabase,
    ) -> CheckResult:
        pipeline = [
            {"$match": {
                "dataset_id": dataset_id,
                "metric_type": "spend",
                "channel_id": {"$in": list(ch_name_by_id.keys())},
            }},
            {"$sort": {"channel_id": 1, "geo": 1, "date": 1}},
            {"$project": {"channel_id": 1, "geo": 1, "date": 1, "value": 1}},
        ]
        docs = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)

        buckets: Dict[tuple, List[tuple]] = defaultdict(list)
        for doc in docs:
            buckets[(doc["channel_id"], doc["geo"])].append((doc["date"], doc["value"]))

        streaks = []
        for (ch_id, geo), points in buckets.items():
            streak_len = 0
            streak_start: Optional[datetime] = None
            for date, val in points:
                if val == 0:
                    if streak_len == 0:
                        streak_start = date
                    streak_len += 1
                else:
                    if streak_len > _MAX_ZERO_STREAK:
                        streaks.append(
                            {
                                "channel": ch_name_by_id.get(ch_id, ch_id),
                                "geo": geo,
                                "streak_start": streak_start.date().isoformat(),
                                "consecutive_zeros": streak_len,
                            }
                        )
                    streak_len = 0
            if streak_len > _MAX_ZERO_STREAK:
                streaks.append(
                    {
                        "channel": ch_name_by_id.get(ch_id, ch_id),
                        "geo": geo,
                        "streak_start": streak_start.date().isoformat(),
                        "consecutive_zeros": streak_len,
                    }
                )

        if streaks:
            return CheckResult(
                check="zero_spend_streaks",
                severity=Severity.WARNING,
                message=(
                    f"{len(streaks)} channel × geo series have >{_MAX_ZERO_STREAK} "
                    "consecutive zero-spend periods. Verify this is a campaign pause, "
                    "not missing data."
                ),
                details={"streaks": streaks},
            )
        return CheckResult(
            check="zero_spend_streaks",
            severity=Severity.OK,
            message=f"No long zero-spend streaks (>{_MAX_ZERO_STREAK} consecutive) detected.",
            details={},
        )

    async def _check_kpi_alignment(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> CheckResult:
        media_agg = await db[DATA_POINTS_COLLECTION].aggregate(
            [
                {"$match": {"dataset_id": dataset_id}},
                {"$group": {"_id": None, "min": {"$min": "$date"}, "max": {"$max": "$date"}}},
            ]
        ).to_list(length=1)
        kpi_agg = await db[KPI_POINTS_COLLECTION].aggregate(
            [
                {"$match": {"dataset_id": dataset_id}},
                {"$group": {"_id": None, "min": {"$min": "$date"}, "max": {"$max": "$date"}}},
            ]
        ).to_list(length=1)

        if not media_agg or not kpi_agg:
            return CheckResult(
                check="kpi_alignment",
                severity=Severity.OK,
                message="Skipped — insufficient data for alignment check.",
                details={},
            )

        issues = []
        media_min, media_max = media_agg[0]["min"], media_agg[0]["max"]
        kpi_min, kpi_max = kpi_agg[0]["min"], kpi_agg[0]["max"]

        if kpi_min > media_min:
            days = (kpi_min - media_min).days
            issues.append(f"KPI starts {days}d after media ({kpi_min.date()} vs {media_min.date()}).")
        if kpi_max < media_max:
            days = (media_max - kpi_max).days
            issues.append(f"KPI ends {days}d before media ({kpi_max.date()} vs {media_max.date()}).")

        if issues:
            return CheckResult(
                check="kpi_alignment",
                severity=Severity.WARNING,
                message="KPI date range does not fully cover media date range. " + " ".join(issues),
                details={
                    "media_start": media_min.date().isoformat(),
                    "media_end": media_max.date().isoformat(),
                    "kpi_start": kpi_min.date().isoformat(),
                    "kpi_end": kpi_max.date().isoformat(),
                    "issues": issues,
                },
            )
        return CheckResult(
            check="kpi_alignment",
            severity=Severity.OK,
            message="KPI date range fully covers the media date range.",
            details={
                "media_start": media_min.date().isoformat(),
                "media_end": media_max.date().isoformat(),
                "kpi_start": kpi_min.date().isoformat(),
                "kpi_end": kpi_max.date().isoformat(),
            },
        )

    async def _check_outliers(
        self,
        dataset_id: str,
        ch_name_by_id: Dict[str, str],
        db: AsyncIOMotorDatabase,
    ) -> CheckResult:
        pipeline = [
            {"$match": {
                "dataset_id": dataset_id,
                "metric_type": "spend",
                "channel_id": {"$in": list(ch_name_by_id.keys())},
            }},
            {
                "$group": {
                    "_id": {"channel_id": "$channel_id", "geo": "$geo"},
                    "mean": {"$avg": "$value"},
                    "std": {"$stdDevPop": "$value"},
                    "max_val": {"$max": "$value"},
                }
            },
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)

        flagged = []
        for row in rows:
            mean = row["mean"]
            std = row.get("std") or 0.0
            max_val = row["max_val"]
            if std > 0 and (max_val - mean) / std > _OUTLIER_Z:
                flagged.append(
                    {
                        "channel": ch_name_by_id.get(row["_id"]["channel_id"], row["_id"]["channel_id"]),
                        "geo": row["_id"]["geo"],
                        "max_spend": round(max_val, 2),
                        "mean_spend": round(mean, 2),
                        "z_score": round((max_val - mean) / std, 1),
                    }
                )

        if flagged:
            return CheckResult(
                check="outlier_detection",
                severity=Severity.WARNING,
                message=(
                    f"{len(flagged)} channel × geo series contain spend values "
                    f">{_OUTLIER_Z}σ above their mean. Review for data errors or campaign spikes."
                ),
                details={"outliers": flagged, "z_threshold": _OUTLIER_Z},
            )
        return CheckResult(
            check="outlier_detection",
            severity=Severity.OK,
            message=f"No extreme spend outliers detected (threshold: {_OUTLIER_Z}σ).",
            details={"z_threshold": _OUTLIER_Z},
        )

    async def _check_controls_present(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> CheckResult:
        count = await db[CONTROLS_COLLECTION].count_documents({"dataset_id": dataset_id})
        if count == 0:
            return CheckResult(
                check="controls_present",
                severity=Severity.WARNING,
                message=(
                    "No control variables found. Controls (price, promotions, seasonality, holidays) "
                    "significantly improve model accuracy and reduce media attribution bias."
                ),
                details={"controls_count": 0},
            )
        names = await db[CONTROLS_COLLECTION].distinct("name", {"dataset_id": dataset_id})
        return CheckResult(
            check="controls_present",
            severity=Severity.OK,
            message=f"{len(names)} control variable(s) found: {', '.join(sorted(names))}.",
            details={"controls_count": count, "control_names": sorted(names)},
        )

    async def _check_multicollinearity(
        self,
        dataset_id: str,
        ch_name_by_id: Dict[str, str],
        db: AsyncIOMotorDatabase,
    ) -> CheckResult:
        # Aggregate spend per (channel, date), summed across geos
        pipeline = [
            {"$match": {
                "dataset_id": dataset_id,
                "metric_type": "spend",
                "channel_id": {"$in": list(ch_name_by_id.keys())},
            }},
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
            return CheckResult(
                check="multicollinearity",
                severity=Severity.OK,
                message="No spend data to check.",
                details={},
            )

        # Build channel → {date → value} mapping
        ch_series: Dict[str, Dict[datetime, float]] = defaultdict(dict)
        all_dates = set()
        for row in rows:
            ch_id = row["_id"]["channel_id"]
            date = row["_id"]["date"]
            ch_series[ch_id][date] = row["value"]
            all_dates.add(date)

        ch_ids = list(ch_series.keys())
        if len(ch_ids) < 2:
            return CheckResult(
                check="multicollinearity",
                severity=Severity.OK,
                message="Only one channel — correlation check skipped.",
                details={},
            )

        sorted_dates = sorted(all_dates)
        matrix = np.array(
            [[ch_series[ch_id].get(d, 0.0) for d in sorted_dates] for ch_id in ch_ids],
            dtype=float,
        )

        # Skip channels with zero variance
        std_devs = matrix.std(axis=1)
        valid_mask = std_devs > 0
        valid_ids = [ch_ids[i] for i in range(len(ch_ids)) if valid_mask[i]]
        valid_matrix = matrix[valid_mask]

        if valid_matrix.shape[0] < 2:
            return CheckResult(
                check="multicollinearity",
                severity=Severity.OK,
                message="Insufficient channel variance to compute correlation.",
                details={},
            )

        corr = np.corrcoef(valid_matrix)
        high_pairs = []
        for i in range(len(valid_ids)):
            for j in range(i + 1, len(valid_ids)):
                r = float(corr[i, j])
                if not math.isnan(r) and abs(r) >= _HIGH_CORR:
                    high_pairs.append(
                        {
                            "channel_a": ch_name_by_id.get(valid_ids[i], valid_ids[i]),
                            "channel_b": ch_name_by_id.get(valid_ids[j], valid_ids[j]),
                            "correlation": round(r, 3),
                        }
                    )

        if high_pairs:
            return CheckResult(
                check="multicollinearity",
                severity=Severity.WARNING,
                message=(
                    f"{len(high_pairs)} channel pair(s) have spend correlation ≥ {_HIGH_CORR}. "
                    "High collinearity makes it difficult for the model to separate their effects."
                ),
                details={"high_correlation_pairs": high_pairs, "threshold": _HIGH_CORR},
            )
        return CheckResult(
            check="multicollinearity",
            severity=Severity.OK,
            message=f"No channel pairs exceed the {_HIGH_CORR} collinearity threshold.",
            details={"threshold": _HIGH_CORR},
        )

    # ------------------------------------------------------------------ #
    # Shared helpers                                                       #
    # ------------------------------------------------------------------ #

    async def _unique_dates(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> List[datetime]:
        """Return sorted list of unique dates present in data_points."""
        pipeline = [
            {"$match": {"dataset_id": dataset_id}},
            {"$group": {"_id": "$date"}},
            {"$sort": {"_id": 1}},
        ]
        docs = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        return [d["_id"] for d in docs]

    async def _channel_names(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> Dict[str, str]:
        """Active channels only — these are what actually feeds the model.

        Excluded channels (and the raw channels a derived one was built from,
        once excluded) must not affect data-quality checks like collinearity:
        a derived channel is often near-identical to its excluded source, and
        including both would flag a false collinearity warning for a pairing
        that will never coexist in the model.
        """
        docs = await db[CHANNELS_COLLECTION].find(
            {"dataset_id": dataset_id, "is_active": {"$ne": False}}, {"_id": 1, "name": 1}
        ).to_list(length=None)
        return {str(d["_id"]): d["name"] for d in docs}
