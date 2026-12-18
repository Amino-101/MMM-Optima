"""Export service — produce Meridian-ready wide-format data.

Builds a (date × geo) indexed table with every channel metric, the KPI,
and all controls as individual columns.  Designed for both CSV download
and JSON delivery.
"""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from motor.motor_asyncio import AsyncIOMotorDatabase

from app.models.data_management import (
    CHANNELS_COLLECTION,
    CONTROLS_COLLECTION,
    DATA_POINTS_COLLECTION,
    KPI_POINTS_COLLECTION,
)
from app.services.common.base import BaseService


class ExportService(BaseService):
    """Build a wide-format export of a persisted dataset."""

    async def export_csv(
        self,
        dataset_id: str,
        db: AsyncIOMotorDatabase,
        geo: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Tuple[str, bytes]:
        """Return (filename, csv_bytes) for the dataset export."""
        rows, columns = await self._build_table(
            dataset_id, db, geo=geo, start_date=start_date, end_date=end_date
        )
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        filename = f"dataset_{dataset_id}_export.csv"
        return filename, buf.getvalue().encode("utf-8")

    async def export_json(
        self,
        dataset_id: str,
        db: AsyncIOMotorDatabase,
        geo: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Return a structured dict ready for JSON serialization."""
        rows, columns = await self._build_table(
            dataset_id, db, geo=geo, start_date=start_date, end_date=end_date
        )
        return {
            "dataset_id": dataset_id,
            "columns": columns,
            "n_rows": len(rows),
            "rows": rows,
        }

    # ------------------------------------------------------------------ #
    # Core builder                                                         #
    # ------------------------------------------------------------------ #

    async def _build_table(
        self,
        dataset_id: str,
        db: AsyncIOMotorDatabase,
        geo: Optional[str],
        start_date: Optional[datetime],
        end_date: Optional[datetime],
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        ch_name_by_id = await self._channel_names(dataset_id, db)
        date_filter: Dict[str, Any] = {}
        if start_date:
            date_filter["$gte"] = start_date
        if end_date:
            date_filter["$lte"] = end_date

        # ---- Media data points ----
        dp_match: Dict[str, Any] = {"dataset_id": dataset_id}
        if geo:
            dp_match["geo"] = geo
        if date_filter:
            dp_match["date"] = date_filter

        dp_pipeline = [
            {"$match": dp_match},
            {
                "$group": {
                    "_id": {
                        "date": "$date",
                        "geo": "$geo",
                        "channel_id": "$channel_id",
                        "metric_type": "$metric_type",
                    },
                    "value": {"$sum": "$value"},
                }
            },
            {"$sort": {"_id.date": 1, "_id.geo": 1}},
        ]
        dp_rows = await db[DATA_POINTS_COLLECTION].aggregate(dp_pipeline).to_list(length=None)

        # ---- KPI ----
        kpi_match: Dict[str, Any] = {"dataset_id": dataset_id}
        if geo:
            kpi_match["geo"] = geo
        if date_filter:
            kpi_match["date"] = date_filter

        kpi_pipeline = [
            {"$match": kpi_match},
            {
                "$group": {
                    "_id": {"date": "$date", "geo": "$geo"},
                    "value": {"$sum": "$value"},
                }
            },
        ]
        kpi_rows = await db[KPI_POINTS_COLLECTION].aggregate(kpi_pipeline).to_list(length=None)

        # ---- Controls ----
        ctrl_match: Dict[str, Any] = {"dataset_id": dataset_id}
        if geo:
            ctrl_match["geo"] = geo
        if date_filter:
            ctrl_match["date"] = date_filter

        ctrl_pipeline = [
            {"$match": ctrl_match},
            {
                "$group": {
                    "_id": {"date": "$date", "geo": "$geo", "name": "$name"},
                    "value": {"$avg": "$value"},
                }
            },
        ]
        ctrl_rows = await db[CONTROLS_COLLECTION].aggregate(ctrl_pipeline).to_list(length=None)

        # ---- Assemble wide table ----
        # Key: (date_str, geo)
        table: Dict[Tuple[str, str], Dict[str, Any]] = defaultdict(dict)

        # Collect unique column names (deterministic order)
        media_cols: set = set()
        ctrl_names: set = set()

        for row in dp_rows:
            ch_name = ch_name_by_id.get(row["_id"]["channel_id"], row["_id"]["channel_id"])
            col = f"{ch_name}_{row['_id']['metric_type']}"
            key = (row["_id"]["date"].strftime("%Y-%m-%d"), row["_id"]["geo"])
            table[key][col] = row["value"]
            media_cols.add(col)

        for row in kpi_rows:
            key = (row["_id"]["date"].strftime("%Y-%m-%d"), row["_id"]["geo"])
            table[key]["kpi"] = row["value"]

        for row in ctrl_rows:
            key = (row["_id"]["date"].strftime("%Y-%m-%d"), row["_id"]["geo"])
            table[key][row["_id"]["name"]] = row["value"]
            ctrl_names.add(row["_id"]["name"])

        # Build sorted column order: date, geo, media cols, kpi, controls
        sorted_media = sorted(media_cols)
        sorted_ctrl = sorted(ctrl_names)
        columns = ["date", "geo"] + sorted_media + (["kpi"] if kpi_rows else []) + sorted_ctrl

        # Build rows sorted by date then geo
        sorted_keys = sorted(table.keys())
        output_rows = []
        for date_str, geo_val in sorted_keys:
            row = {"date": date_str, "geo": geo_val}
            row.update(table[(date_str, geo_val)])
            output_rows.append(row)

        return output_rows, columns

    async def _channel_names(
        self, dataset_id: str, db: AsyncIOMotorDatabase
    ) -> Dict[str, str]:
        """Real channels only.

        A derived channel is a transformed copy of one of these, so exporting it
        would put the same money in the file twice under two names. It would
        also make the export disagree with the dataset's own figures, since
        `total_spend`, the stats and the correlation matrix all exclude it.

        The sharper reason: exports get re-imported. A derived column coming
        back in would be indistinguishable from real spend and would be created
        as a **media** channel -- the exact thing the rest of this design works
        to prevent, since the budget optimiser would then allocate real money
        against, say, adstocked units. Derived channels stay reachable through
        `GET /datasets/{id}/channels`, which reports their full lineage.
        """
        docs = await db[CHANNELS_COLLECTION].find(
            {"dataset_id": dataset_id, "is_derived": {"$ne": True}},
            {"_id": 1, "name": 1},
        ).to_list(length=None)
        return {str(d["_id"]): d["name"] for d in docs}
