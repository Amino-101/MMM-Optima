"""Business logic for ingesting, generating and visualizing datasets."""

import json
import math
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import ValidationError

from app.controllers.common import (
    ensure_user_owns_dataset,
    ensure_user_owns_project,
    parse_object_id,
)
from app.models.data_management import (
    CHANNEL_GROUPS_COLLECTION,
    CHANNELS_COLLECTION,
    CONTROLS_COLLECTION,
    DATA_POINTS_COLLECTION,
    DATASETS_COLLECTION,
    KPI_POINTS_COLLECTION,
    Frequency,
    KpiType,
)
from app.schemas.data_management import (
    ChannelGroupCreate,
    ChannelGroupResponse,
    ChannelResponse,
    DataQueryParams,
    DatasetResponse,
    DatasetStatsResponse,
    DatasetSummary,
    DataVisualizationResponse,
    DummyDataRequest,
    EnrichRequest,
    ValidationReport,
)
from app.schemas.data_management.mapping import ColumnMapping, SourcePreview
from app.schemas.data_management.enrich import (
    TransformPreview,
    TransformPreviewRequest,
)
from app.services.data_management import (
    CsvImportService,
    CsvParseError,
    DataQualityService,
    DummyDataService,
    ExportService,
    SchemaInspectionService,
    StatsService,
)
from app.services.data_management.csv_import_service import read_header
from app.services.data_management.transform_service import (
    TRANSFORM_VERSION,
    TRANSFORMS,
    TransformContext,
    TransformError,
    TransformService,
)


# --------------------------------------------------------------------------- #
# Mongo doc → response shape converters                                       #
# --------------------------------------------------------------------------- #

def _dataset_to_response(doc: dict) -> DatasetResponse:
    return DatasetResponse(
        id=str(doc["_id"]),
        name=doc["name"],
        project_id=doc["project_id"],
        description=doc.get("description"),
        frequency=doc["frequency"],
        time_start=doc.get("time_start"),
        time_end=doc.get("time_end"),
        geos=doc.get("geos", []),
        populations=doc.get("populations", {}),
        kpi_name=doc.get("kpi_name", "revenue"),
        kpi_type=doc.get("kpi_type", "revenue"),
        currency=doc.get("currency"),
        n_channels=doc.get("n_channels", 0),
        n_derived_channels=doc.get("n_derived_channels", 0),
        n_data_points=doc.get("n_data_points", 0),
        raw_source=doc.get("raw_source"),
        schema_version=doc.get("schema_version", 1),
        created_at=doc["created_at"],
        updated_at=doc.get("updated_at"),
    )


def _dataset_to_summary(doc: dict) -> DatasetSummary:
    return DatasetSummary(
        id=str(doc["_id"]),
        name=doc["name"],
        project_id=doc["project_id"],
        frequency=doc["frequency"],
        time_start=doc.get("time_start"),
        time_end=doc.get("time_end"),
        n_channels=doc.get("n_channels", 0),
        n_derived_channels=doc.get("n_derived_channels", 0),
        n_data_points=doc.get("n_data_points", 0),
        created_at=doc["created_at"],
    )


def _channel_to_response(doc: dict) -> ChannelResponse:
    return ChannelResponse(
        id=str(doc["_id"]),
        dataset_id=doc["dataset_id"],
        name=doc["name"],
        tags=doc.get("tags", {}),
        metric_types=doc.get("metric_types", []),
        is_derived=doc.get("is_derived", False),
        is_active=doc.get("is_active", True),
        source_channel_id=doc.get("source_channel_id"),
        transformations=doc.get("transformations", []),
        created_at=doc["created_at"],
    )


def _group_to_response(doc: dict) -> ChannelGroupResponse:
    return ChannelGroupResponse(
        id=str(doc["_id"]),
        dataset_id=doc["dataset_id"],
        name=doc["name"],
        description=doc.get("description"),
        filter=doc.get("filter", {}),
        explicit_channel_ids=doc.get("explicit_channel_ids"),
        created_at=doc["created_at"],
    )


# --------------------------------------------------------------------------- #
# Dummy data generation                                                       #
# --------------------------------------------------------------------------- #

async def generate_dummy_data(
    project_id: str,
    payload: DummyDataRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    """Generate a synthetic dataset and persist it across five collections."""
    await ensure_user_owns_project(project_id, user_id, db)

    service = DummyDataService(seed=payload.seed)
    result = service.generate(
        dataset_name=payload.name,
        description=payload.description,
        n_periods=payload.n_periods,
        frequency=payload.frequency,
        start_date=payload.start_date,
        geos=payload.geos,
        kpi_name=payload.kpi_name,
        currency=payload.currency,
        noise=payload.noise,
    )

    now = datetime.utcnow()

    # 1) dataset
    dataset_doc = {**result.dataset, "project_id": project_id,
                   "created_at": now, "updated_at": None}
    ds_result = await db[DATASETS_COLLECTION].insert_one(dataset_doc)
    dataset_id = str(ds_result.inserted_id)

    # 2) channels — capture name→id map so we can stamp data points
    channel_docs = [
        {**c, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
        for c in result.channels
    ]
    if channel_docs:
        ch_result = await db[CHANNELS_COLLECTION].insert_many(channel_docs)
        channel_id_by_name = {
            doc["name"]: str(oid)
            for doc, oid in zip(channel_docs, ch_result.inserted_ids)
        }
    else:
        channel_id_by_name = {}

    # 3) channel groups
    group_docs = [
        {**g, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
        for g in result.channel_groups
    ]
    if group_docs:
        await db[CHANNEL_GROUPS_COLLECTION].insert_many(group_docs)

    # 4) data points — swap channel_name for channel_id
    if result.data_points:
        data_point_docs = []
        for dp in result.data_points:
            ch_name = dp.pop("channel_name")
            data_point_docs.append({
                **dp,
                "dataset_id": dataset_id,
                "channel_id": channel_id_by_name[ch_name],
                "created_at": now,
                "updated_at": None,
            })
        # bulk insert in chunks to keep individual ops bounded
        await _bulk_insert(db[DATA_POINTS_COLLECTION], data_point_docs)

    # 5) controls
    if result.controls:
        control_docs = [
            {**c, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
            for c in result.controls
        ]
        await _bulk_insert(db[CONTROLS_COLLECTION], control_docs)

    # 6) kpi points
    if result.kpi_points:
        kpi_docs = [
            {**k, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
            for k in result.kpi_points
        ]
        await _bulk_insert(db[KPI_POINTS_COLLECTION], kpi_docs)

    final = await db[DATASETS_COLLECTION].find_one({"_id": ds_result.inserted_id})
    return _dataset_to_response(final)


async def _bulk_insert(collection, docs: List[dict], chunk: int = 1000) -> None:
    """Insert many documents in fixed-size chunks for stability."""
    for i in range(0, len(docs), chunk):
        await collection.insert_many(docs[i : i + chunk])


# --------------------------------------------------------------------------- #
# Read paths                                                                  #
# --------------------------------------------------------------------------- #

async def get_dataset(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    """Return one dataset by id, scoped to the requesting user."""
    doc = await ensure_user_owns_dataset(dataset_id, user_id, db)
    return _dataset_to_response(doc)


async def list_datasets_in_project(
    project_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    *,
    skip: int = 0,
    limit: int = 50,
) -> List[DatasetSummary]:
    """List the datasets attached to a given project."""
    await ensure_user_owns_project(project_id, user_id, db)
    cursor = (
        db[DATASETS_COLLECTION]
        .find({"project_id": project_id})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )
    docs = await cursor.to_list(length=limit)
    return [_dataset_to_summary(d) for d in docs]


async def list_channels(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> List[ChannelResponse]:
    """List the channels declared in a dataset."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)
    cursor = db[CHANNELS_COLLECTION].find({"dataset_id": dataset_id}).sort("name", 1)
    docs = await cursor.to_list(length=None)
    return [_channel_to_response(d) for d in docs]


async def list_channel_groups(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> List[ChannelGroupResponse]:
    """List the saved tag-based groups for a dataset."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)
    cursor = db[CHANNEL_GROUPS_COLLECTION].find({"dataset_id": dataset_id}).sort("name", 1)
    docs = await cursor.to_list(length=None)
    return [_group_to_response(d) for d in docs]


# --------------------------------------------------------------------------- #
# Channel active toggle / delete / create group                               #
# --------------------------------------------------------------------------- #

async def toggle_channel_active(
    channel_id: str,
    is_active: bool,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ChannelResponse:
    """Set a channel's is_active flag without deleting it."""
    oid = parse_object_id(channel_id, "Channel")
    doc = await db[CHANNELS_COLLECTION].find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Channel not found")
    await ensure_user_owns_dataset(doc["dataset_id"], user_id, db)
    await db[CHANNELS_COLLECTION].update_one(
        {"_id": oid},
        {"$set": {"is_active": is_active, "updated_at": datetime.utcnow()}},
    )
    doc["is_active"] = is_active
    return _channel_to_response(doc)


async def delete_channel(
    channel_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> None:
    """Delete a derived channel and its data points, then refresh dataset counters."""
    oid = parse_object_id(channel_id, "Channel")
    doc = await db[CHANNELS_COLLECTION].find_one({"_id": oid})
    if not doc:
        raise HTTPException(status_code=404, detail="Channel not found")

    await ensure_user_owns_dataset(doc["dataset_id"], user_id, db)

    if not doc.get("is_derived", False):
        raise HTTPException(
            status_code=400,
            detail="Only derived channels can be deleted individually",
        )

    await db[DATA_POINTS_COLLECTION].delete_many({"channel_id": channel_id})
    await db[CHANNELS_COLLECTION].delete_one({"_id": oid})

    # One refresher, shared with `enrich_dataset`. Recounting inline here is what
    # re-contaminated `n_channels`: this counted every channel including the
    # derived ones, undoing the split the moment a derived channel was deleted.
    await _refresh_dataset_counts(doc["dataset_id"], datetime.utcnow(), db)


async def create_channel_group(
    dataset_id: str,
    user_id: str,
    body: ChannelGroupCreate,
    db: AsyncIOMotorDatabase,
) -> ChannelGroupResponse:
    """Create a named group of channels for a dataset."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)

    for ch_id in body.explicit_channel_ids:
        oid = parse_object_id(ch_id, "Channel")
        if not await db[CHANNELS_COLLECTION].find_one({"_id": oid, "dataset_id": dataset_id}):
            raise HTTPException(status_code=404, detail=f"Channel {ch_id} not found in dataset")

    now = datetime.utcnow()
    doc: Dict[str, Any] = {
        "dataset_id": dataset_id,
        "name": body.name.strip(),
        "description": body.description,
        "filter": {},
        "explicit_channel_ids": list(body.explicit_channel_ids),
        "created_at": now,
        "updated_at": now,
    }
    result = await db[CHANNEL_GROUPS_COLLECTION].insert_one(doc)
    doc["_id"] = result.inserted_id
    return _group_to_response(doc)


# --------------------------------------------------------------------------- #
# Delete (cascade)                                                            #
# --------------------------------------------------------------------------- #

async def delete_dataset(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> None:
    """Delete a dataset and every document that hangs off of it."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)
    oid = parse_object_id(dataset_id, "Dataset")

    await db[DATA_POINTS_COLLECTION].delete_many({"dataset_id": dataset_id})
    await db[CONTROLS_COLLECTION].delete_many({"dataset_id": dataset_id})
    await db[KPI_POINTS_COLLECTION].delete_many({"dataset_id": dataset_id})
    await db[CHANNEL_GROUPS_COLLECTION].delete_many({"dataset_id": dataset_id})
    await db[CHANNELS_COLLECTION].delete_many({"dataset_id": dataset_id})
    await db[DATASETS_COLLECTION].delete_one({"_id": oid})


# --------------------------------------------------------------------------- #
# CSV import                                                                  #
# --------------------------------------------------------------------------- #


def inspect_source(file_content: bytes) -> SourcePreview:
    """Describe a source's columns so the user can map them by picking.

    Deliberately takes bytes and nothing else: the upload route and the
    provider route both already hold the same CSV the importer would consume,
    so neither needs a project, a user, or the database to ask what is in it.
    """
    try:
        return SchemaInspectionService().inspect(file_content)
    except CsvParseError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc),
        ) from exc


def _mapping_error(exc: Exception) -> str:
    """Pydantic wraps a validator's message in a lot of scaffolding; the
    message itself is what the user needs to read."""
    if isinstance(exc, ValidationError):
        parts = [e.get("msg", "").removeprefix("Value error, ") for e in exc.errors()]
        return " ".join(p for p in parts if p) or str(exc)
    return str(exc)

async def import_data(
    project_id: str,
    name: str,
    file_type: str,
    frequency: str,
    kpi_name: str,
    currency: str,
    description: Optional[str],
    column_mapping: Optional[Dict[str, Any]],
    file_content: bytes,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    """Parse a CSV upload and persist it as a full dataset.

    file_type="media"    — long format (date, geo, channel, metric_type, value)
    file_type="combined" — wide format, column_mapping required
    """
    await ensure_user_owns_project(project_id, user_id, db)

    service = CsvImportService()
    try:
        if file_type == "combined":
            if not column_mapping:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="column_mapping is required for file_type='combined'.",
                )
            # Check the mapping against the real header *before* parsing. The
            # parser skips columns it cannot find, so a typo'd channel used to
            # import nothing at all and still return 201.
            try:
                mapping = ColumnMapping.from_payload(column_mapping)
                mapping.validate_against_header(read_header(file_content))
            except (ValidationError, ValueError) as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=_mapping_error(exc),
                ) from exc
            channels, data_points, controls, kpi_points = service.parse_combined_wide(
                file_content, mapping.to_parser_mapping()
            )
        elif file_type == "media":
            channels, data_points = service.parse_media_long(file_content)
            controls, kpi_points = [], []
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Unsupported file_type '{file_type}'. Use 'media' or 'combined'.",
            )
    except CsvParseError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    if not channels:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No channels found in CSV. Check column names or column_mapping.",
        )

    dates = [dp["date"] for dp in data_points]
    time_start = min(dates) if dates else None
    time_end = max(dates) if dates else None
    geos = sorted({dp["geo"] for dp in data_points})

    try:
        freq_val = Frequency(frequency).value
    except ValueError:
        freq_val = Frequency.WEEKLY.value

    now = datetime.utcnow()

    dataset_doc = {
        "name": name,
        "description": description,
        "project_id": project_id,
        "frequency": freq_val,
        "time_start": time_start,
        "time_end": time_end,
        "geos": geos,
        "populations": {},
        "kpi_name": kpi_name,
        "kpi_type": KpiType.REVENUE.value,
        "currency": currency,
        "n_channels": len(channels),
        "n_data_points": len(data_points),
        "raw_source": {"kind": "csv_upload", "file_type": file_type},
        "schema_version": 1,
        "created_at": now,
        "updated_at": None,
    }
    ds_result = await db[DATASETS_COLLECTION].insert_one(dataset_doc)
    dataset_id = str(ds_result.inserted_id)

    channel_docs = [
        {**c, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
        for c in channels
    ]
    ch_result = await db[CHANNELS_COLLECTION].insert_many(channel_docs)
    channel_id_by_name = {
        doc["name"]: str(oid)
        for doc, oid in zip(channel_docs, ch_result.inserted_ids)
    }

    if data_points:
        dp_docs = []
        for dp in data_points:
            ch_name = dp.pop("channel_name")
            dp_docs.append(
                {
                    **dp,
                    "dataset_id": dataset_id,
                    "channel_id": channel_id_by_name[ch_name],
                    "created_at": now,
                    "updated_at": None,
                }
            )
        await _bulk_insert(db[DATA_POINTS_COLLECTION], dp_docs)

    if controls:
        control_docs = [
            {**c, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
            for c in controls
        ]
        await _bulk_insert(db[CONTROLS_COLLECTION], control_docs)

    if kpi_points:
        kpi_docs = [
            {**k, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
            for k in kpi_points
        ]
        await _bulk_insert(db[KPI_POINTS_COLLECTION], kpi_docs)

    final = await db[DATASETS_COLLECTION].find_one({"_id": ds_result.inserted_id})
    return _dataset_to_response(final)


# --------------------------------------------------------------------------- #
# Visualization                                                                #
# --------------------------------------------------------------------------- #

async def get_data_for_visualization(
    dataset_id: str,
    params: DataQueryParams,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DataVisualizationResponse:
    """Return a chart-ready payload shaped by the requested axes and filters."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)

    # Resolve group → explicit channel_ids when requested
    channel_ids: Optional[List[str]] = None
    if params.group_id:
        group_doc = await db[CHANNEL_GROUPS_COLLECTION].find_one(
            {
                "_id": parse_object_id(params.group_id, "ChannelGroup"),
                "dataset_id": dataset_id,
            }
        )
        if not group_doc:
            raise HTTPException(status_code=404, detail="ChannelGroup not found.")
        if group_doc.get("explicit_channel_ids"):
            channel_ids = group_doc["explicit_channel_ids"]
        else:
            tag_filter = {**group_doc.get("filter", {}), "dataset_id": dataset_id}
            chs = (
                await db[CHANNELS_COLLECTION]
                .find(tag_filter, {"_id": 1})
                .to_list(length=None)
            )
            channel_ids = [str(c["_id"]) for c in chs]
    elif params.channel_id:
        channel_ids = [params.channel_id]

    # Build base filter for data_points
    dp_filter: Dict[str, Any] = {"dataset_id": dataset_id}
    if channel_ids is not None:
        dp_filter["channel_id"] = {"$in": channel_ids}
    if params.geo:
        dp_filter["geo"] = params.geo
    if params.metric_type:
        dp_filter["metric_type"] = params.metric_type
    date_range: Dict[str, Any] = {}
    if params.start_date:
        date_range["$gte"] = params.start_date
    if params.end_date:
        date_range["$lte"] = params.end_date
    if date_range:
        dp_filter["date"] = date_range

    # channel_id → name lookup
    all_channels = await db[CHANNELS_COLLECTION].find(
        {"dataset_id": dataset_id}, {"_id": 1, "name": 1, "is_derived": 1}
    ).to_list(length=None)
    ch_name_by_id: Dict[str, str] = {str(c["_id"]): c["name"] for c in all_channels}

    # Derived channels stay out of the dataset's own chart, for the same reason
    # they stay out of `total_spend`, the stats and the export: a transformed
    # copy is not additional spend, and drawing it beside its own source implies
    # money that was never spent. It also overran the 6-colour series palette,
    # so the extra series rendered with no colour at all.
    #
    # An explicit `channel_id` or group is honoured as asked -- if a caller names
    # a derived channel it wants that channel.
    if channel_ids is None:
        dp_filter["channel_id"] = {
            "$in": [
                str(c["_id"]) for c in all_channels if not c.get("is_derived")
            ]
        }

    axes = params.axes or ["time"]
    series: Dict[str, Any] = {}
    summary: Dict[str, Any] = {}

    if "time" in axes and "geo" in axes:
        # time series split by geo: media[channel][metric][geo] = [{date, value}]
        pipeline = [
            {"$match": dp_filter},
            {
                "$group": {
                    "_id": {
                        "channel_id": "$channel_id",
                        "metric_type": "$metric_type",
                        "geo": "$geo",
                        "date": "$date",
                    },
                    "value": {"$sum": "$value"},
                }
            },
            {"$sort": {"_id.date": 1}},
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        media: Dict[str, Any] = {}
        for row in rows:
            ch = ch_name_by_id.get(
                row["_id"]["channel_id"], f"(deleted channel {row['_id']['channel_id'][:8]})"
            )
            mt = row["_id"]["metric_type"]
            geo = row["_id"]["geo"]
            media.setdefault(ch, {}).setdefault(mt, {}).setdefault(geo, []).append(
                {"date": row["_id"]["date"].isoformat(), "value": row["value"]}
            )
        series["media"] = media

    elif "time" in axes:
        # time series summed across geos: media[channel][metric] = [{date, value}]
        pipeline = [
            {"$match": dp_filter},
            {
                "$group": {
                    "_id": {
                        "channel_id": "$channel_id",
                        "metric_type": "$metric_type",
                        "date": "$date",
                    },
                    "value": {"$sum": "$value"},
                }
            },
            {"$sort": {"_id.date": 1}},
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        media = {}
        for row in rows:
            ch = ch_name_by_id.get(
                row["_id"]["channel_id"], f"(deleted channel {row['_id']['channel_id'][:8]})"
            )
            mt = row["_id"]["metric_type"]
            media.setdefault(ch, {}).setdefault(mt, []).append(
                {"date": row["_id"]["date"].isoformat(), "value": row["value"]}
            )
        series["media"] = media

        # KPI time series (summed across geos unless filtered)
        kpi_filter: Dict[str, Any] = {"dataset_id": dataset_id}
        if params.geo:
            kpi_filter["geo"] = params.geo
        if date_range:
            kpi_filter["date"] = date_range
        kpi_pipeline = [
            {"$match": kpi_filter},
            {"$group": {"_id": "$date", "value": {"$sum": "$value"}}},
            {"$sort": {"_id": 1}},
        ]
        kpi_rows = await db[KPI_POINTS_COLLECTION].aggregate(kpi_pipeline).to_list(length=None)
        series["kpi"] = [
            {"date": r["_id"].isoformat(), "value": r["value"]} for r in kpi_rows
        ]

        # Controls time series
        ctrl_filter: Dict[str, Any] = {"dataset_id": dataset_id}
        if params.geo:
            ctrl_filter["geo"] = params.geo
        if date_range:
            ctrl_filter["date"] = date_range
        ctrl_pipeline = [
            {"$match": ctrl_filter},
            {
                "$group": {
                    "_id": {"name": "$name", "date": "$date"},
                    "value": {"$avg": "$value"},
                }
            },
            {"$sort": {"_id.date": 1}},
        ]
        ctrl_rows = await db[CONTROLS_COLLECTION].aggregate(ctrl_pipeline).to_list(length=None)
        controls_out: Dict[str, Any] = {}
        for row in ctrl_rows:
            controls_out.setdefault(row["_id"]["name"], []).append(
                {"date": row["_id"]["date"].isoformat(), "value": row["value"]}
            )
        series["controls"] = controls_out

    elif "channel" in axes:
        # channel totals: media[channel][metric] = total
        pipeline = [
            {"$match": dp_filter},
            {
                "$group": {
                    "_id": {"channel_id": "$channel_id", "metric_type": "$metric_type"},
                    "total": {"$sum": "$value"},
                }
            },
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        media = {}
        total_spend = 0.0
        for row in rows:
            ch = ch_name_by_id.get(
                row["_id"]["channel_id"], f"(deleted channel {row['_id']['channel_id'][:8]})"
            )
            mt = row["_id"]["metric_type"]
            media.setdefault(ch, {})[mt] = row["total"]
            if mt == "spend":
                total_spend += row["total"]
        series["media"] = media
        summary["total_spend"] = round(total_spend, 2)

    elif "geo" in axes:
        # geo breakdown: media[geo][channel][metric] = total
        pipeline = [
            {"$match": dp_filter},
            {
                "$group": {
                    "_id": {
                        "geo": "$geo",
                        "channel_id": "$channel_id",
                        "metric_type": "$metric_type",
                    },
                    "total": {"$sum": "$value"},
                }
            },
        ]
        rows = await db[DATA_POINTS_COLLECTION].aggregate(pipeline).to_list(length=None)
        media = {}
        for row in rows:
            ch = ch_name_by_id.get(
                row["_id"]["channel_id"], f"(deleted channel {row['_id']['channel_id'][:8]})"
            )
            geo = row["_id"]["geo"]
            mt = row["_id"]["metric_type"]
            media.setdefault(geo, {}).setdefault(ch, {})[mt] = row["total"]
        series["media"] = media

    # Always add a lightweight summary when not already set
    if not summary:
        real_channel_ids = [
            str(d["_id"])
            for d in await db[CHANNELS_COLLECTION]
            .find({"dataset_id": dataset_id, "is_derived": {"$ne": True}}, {"_id": 1})
            .to_list(length=None)
        ]
        count_pipeline = [
            {"$match": dp_filter},
            {
                "$group": {
                    "_id": None,
                    "n_points": {"$sum": 1},
                    # Only real channels: a derived channel is a transformed
                    # copy, and counting it reported more spend than existed.
                    "total_spend": {
                        "$sum": {
                            "$cond": [
                                {"$and": [
                                    {"$eq": ["$metric_type", "spend"]},
                                    {"$in": ["$channel_id", real_channel_ids]},
                                ]},
                                "$value",
                                0,
                            ]
                        }
                    },
                }
            },
        ]
        count_rows = await db[DATA_POINTS_COLLECTION].aggregate(count_pipeline).to_list(length=None)
        if count_rows:
            summary["n_points"] = count_rows[0]["n_points"]
            summary["total_spend"] = round(count_rows[0]["total_spend"], 2)

    return DataVisualizationResponse(
        dataset_id=dataset_id,
        axes=axes,
        series=series,
        summary=summary,
    )


# --------------------------------------------------------------------------- #
# Dataset enrichment (derived channels)                                       #
# --------------------------------------------------------------------------- #

async def enrich_dataset(
    dataset_id: str,
    payload: EnrichRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    """Add derived channels to an existing dataset.

    Each spec picks a source channel and metric, applies a transformation from
    `TransformService`, and persists the result as a channel with
    `is_derived=True`.

    Two deliberate properties:

    * **Everything is validated before anything is written.** The previous
      version wrote each enrichment as it went, so a failure on the third of
      five left the first two committed while the request returned an error --
      the caller could not tell what had happened without re-reading the
      dataset.
    * **A derived channel is created inactive.** It is an analytical artefact,
      not new spend, so it is opted into rather than silently joining every
      model run and every dataset total.
    """
    await ensure_user_owns_dataset(dataset_id, user_id, db)
    now = datetime.utcnow()
    service = TransformService()

    # ---- validate the whole batch before writing any of it ------------- #
    existing_names = {
        d["name"].casefold()
        for d in await db[CHANNELS_COLLECTION]
        .find({"dataset_id": dataset_id}, {"name": 1})
        .to_list(length=None)
    }

    prepared: List[Dict[str, Any]] = []
    for spec in payload.enrichments:
        src_oid = parse_object_id(spec.source_channel_id, "Channel")
        src_ch = await db[CHANNELS_COLLECTION].find_one(
            {"_id": src_oid, "dataset_id": dataset_id}
        )
        if not src_ch:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Channel '{spec.source_channel_id}' not found in this dataset.",
            )
        # Transforming a transform compounds the effect: adstock of adstock is
        # not adstock at any alpha, and the lineage stops being interpretable.
        if src_ch.get("is_derived"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"'{src_ch['name']}' is itself a derived channel. Transform the "
                    "original instead - chaining transformations compounds them into "
                    "something that cannot be interpreted."
                ),
            )
        if spec.derived_name.casefold() in existing_names:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A channel named '{spec.derived_name}' already exists.",
            )
        existing_names.add(spec.derived_name.casefold())

        dp_docs = (
            await db[DATA_POINTS_COLLECTION]
            .find({
                "dataset_id": dataset_id,
                "channel_id": spec.source_channel_id,
                "metric_type": spec.metric_type,
            })
            .sort([("geo", 1), ("date", 1)])
            .to_list(length=None)
        )
        if not dp_docs:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"No data found for channel '{src_ch['name']}' with "
                    f"metric_type='{spec.metric_type}'."
                ),
            )
        prepared.append({"spec": spec, "source": src_ch, "points": dp_docs})

    # ---- transform, still without writing ------------------------------ #
    for item in prepared:
        spec = item["spec"]
        geo_buckets: Dict[str, List[Any]] = {}
        for dp in item["points"]:
            geo_buckets.setdefault(dp["geo"], []).append(dp)

        # `share` needs what every other channel did in the same period.
        totals = await _period_totals(dataset_id, spec.metric_type, db)

        transformed: List[Dict[str, Any]] = []
        for geo, points in geo_buckets.items():
            points.sort(key=lambda x: x["date"])
            try:
                values = _apply_chain(
                    [p["value"] for p in points],
                    spec.steps,
                    TransformContext(
                        totals_by_index=[
                            totals.get((geo, p["date"]), 0.0) for p in points
                        ]
                    ),
                    service,
                )
            except TransformError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc),
                ) from exc
            transformed.extend(
                {
                    "geo": geo, "date": p["date"], "metric_type": spec.metric_type,
                    "value": round(v, 6),
                }
                for p, v in zip(points, values)
            )
        item["transformed"] = transformed

    # ---- write ---------------------------------------------------------- #
    for item in prepared:
        spec, src_ch = item["spec"], item["source"]
        ch_result = await db[CHANNELS_COLLECTION].insert_one({
            "dataset_id": dataset_id,
            "name": spec.derived_name,
            "tags": dict(src_ch.get("tags", {})),
            "metric_types": [spec.metric_type],
            "is_derived": True,
            # Opt-in: an artefact must not join runs or totals unasked.
            "is_active": False,
            "source_channel_id": spec.source_channel_id,
            # The whole chain, in order. This field was always a list; until
            # chains existed it only ever held one entry.
            "transformations": [
                {
                    "type": st.transformation,
                    "params": st.params,
                    # The maths changed - adstock is normalised and truncated
                    # now - so values stored before this are not comparable.
                    "version": TRANSFORM_VERSION,
                }
                for st in spec.steps
            ],
            "created_at": now,
            "updated_at": None,
        })
        derived_id = str(ch_result.inserted_id)
        dp_insert = [
            {
                "dataset_id": dataset_id, "channel_id": derived_id,
                "geo": p["geo"], "date": p["date"], "metric_type": p["metric_type"],
                "value": p["value"], "created_at": now, "updated_at": None,
            }
            for p in item["transformed"]
        ]
        if dp_insert:
            await _bulk_insert(db[DATA_POINTS_COLLECTION], dp_insert)

    await _refresh_dataset_counts(dataset_id, now, db)
    final = await db[DATASETS_COLLECTION].find_one(
        {"_id": parse_object_id(dataset_id, "Dataset")}
    )
    return _dataset_to_response(final)


#: `model_fit` from safest to least safe. A chain is only as safe as its least
#: safe link — one adstock in the middle makes the whole chain duplicate what the
#: model already fits, however innocuous the other steps are.
_FIT_SEVERITY = {"control_ready": 0, "collinear_with_source": 1, "duplicates_model": 2}


def _describe_step(step) -> str:
    """`moving_avg(window=4)` — how a chain reads back to a person."""
    args = ", ".join(f"{k}={v}" for k, v in sorted((step.params or {}).items()))
    return f"{step.transformation}({args})" if args else step.transformation


def _apply_chain(
    values: List[float], steps, ctx: TransformContext, service: TransformService
) -> List[float]:
    """Run each step on the previous one's output.

    Note the context is passed unchanged to every step. `share` divides by the
    period totals of the *original* channels, which is what it means at any point
    in a chain — dividing by a total that had itself been transformed would be a
    ratio of two different things.
    """
    out = list(values)
    for step in steps:
        out = service.apply(out, step.transformation, step.params, ctx)
    return out


def _chain_verdict(steps) -> tuple:
    """(model_fit, reason, use_instead) for a whole chain."""
    specs = [TRANSFORMS[st.transformation] for st in steps]
    worst = max(specs, key=lambda sp: _FIT_SEVERITY[sp.model_fit.value])
    if len(specs) == 1:
        return worst.model_fit.value, worst.model_fit_reason, worst.use_instead
    return (
        worst.model_fit.value,
        f"This chain is judged by its least safe step, '{worst.id}': "
        f"{worst.model_fit_reason}",
        worst.use_instead,
    )


async def preview_transform(
    dataset_id: str,
    payload: TransformPreviewRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> TransformPreview:
    """Show what a transform would do, without creating anything.

    This is the honest home for the transforms that duplicate what the model
    fits. Seeing adstock at alpha=0.6 against the raw series is genuinely
    useful; storing it as a channel and feeding it back in is not.

    The correlation with the source is **measured here rather than assumed by
    the registry**. Whether a moving average is too close to its own channel
    depends on the window and on the data, so the number is computed on the
    real series and reported.
    """
    await ensure_user_owns_dataset(dataset_id, user_id, db)

    src_oid = parse_object_id(payload.source_channel_id, "Channel")
    src_ch = await db[CHANNELS_COLLECTION].find_one(
        {"_id": src_oid, "dataset_id": dataset_id}
    )
    if not src_ch:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Channel '{payload.source_channel_id}' not found in this dataset.",
        )

    # One geo at a time: a preview is a picture, and averaging geos would show
    # a series that exists nowhere. The first geo alphabetically is stable.
    rows = await db[DATA_POINTS_COLLECTION].aggregate([
        {"$match": {
            "dataset_id": dataset_id,
            "channel_id": payload.source_channel_id,
            "metric_type": payload.metric_type,
        }},
        {"$group": {"_id": "$date", "value": {"$sum": "$value"}}},
        {"$sort": {"_id": 1}},
    ]).to_list(length=None)
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"No data for channel '{src_ch['name']}' with "
                f"metric_type='{payload.metric_type}'."
            ),
        )

    dates = [r["_id"] for r in rows]
    source = [float(r["value"]) for r in rows]

    totals_map = await _period_totals(dataset_id, payload.metric_type, db)
    # `_period_totals` is keyed per geo; the preview is aggregated, so sum the
    # geos back up to match the series being shown.
    totals: List[float] = []
    for d in dates:
        totals.append(sum(v for (_geo, dt), v in totals_map.items() if dt == d))

    try:
        transformed = _apply_chain(
            source, payload.steps,
            TransformContext(totals_by_index=totals),
            TransformService(),
        )
    except TransformError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc),
        ) from exc

    model_fit, fit_reason, use_instead = _chain_verdict(payload.steps)
    src_total, out_total = sum(source), sum(transformed)
    correlation = _pearson(source, transformed)

    notes: List[str] = []
    if correlation is not None and abs(correlation) > 0.99:
        notes.append(
            f"This is {abs(correlation):.3f} correlated with '{src_ch['name']}' — "
            "close enough that it carries almost no information the source does "
            "not already carry."
        )
    if len(payload.steps) > 1:
        notes.append(
            "Each step runs on the previous one's output, in the order listed — "
            "reordering them generally gives a different series."
        )
    if src_total > 0:
        drift = out_total / src_total
        if drift < 0.95 or drift > 1.05:
            notes.append(
                f"The total changes by {(drift - 1) * 100:+.0f}% versus the source, "
                "so this is no longer measured in spend."
            )

    return TransformPreview(
        dates=[d.isoformat() if hasattr(d, "isoformat") else str(d) for d in dates],
        source_values=[round(v, 6) for v in source],
        transformed_values=[round(v, 6) for v in transformed],
        source_total=round(src_total, 4),
        transformed_total=round(out_total, 4),
        total_ratio=round(out_total / src_total, 6) if src_total else None,
        correlation_with_source=round(correlation, 4) if correlation is not None else None,
        model_fit=model_fit,
        model_fit_reason=fit_reason,
        use_instead=use_instead,
        notes=notes,
        steps_applied=[_describe_step(st) for st in payload.steps],
    )


def _pearson(a: List[float], b: List[float]) -> Optional[float]:
    """Correlation, or None when either series is constant (undefined, not 0)."""
    n = len(a)
    if n < 2:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va == 0 or vb == 0:
        return None
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return cov / math.sqrt(va * vb)


async def _period_totals(
    dataset_id: str, metric_type: str, db: AsyncIOMotorDatabase
) -> Dict[tuple, float]:
    """Total across real channels per (geo, date) -- what `share` divides by.

    Derived channels are excluded: a share of a total that already contains
    derivatives of itself is not a share of anything.
    """
    real_ids = [
        str(d["_id"])
        for d in await db[CHANNELS_COLLECTION]
        .find({"dataset_id": dataset_id, "is_derived": {"$ne": True}}, {"_id": 1})
        .to_list(length=None)
    ]
    rows = await db[DATA_POINTS_COLLECTION].aggregate([
        {"$match": {
            "dataset_id": dataset_id, "metric_type": metric_type,
            "channel_id": {"$in": real_ids},
        }},
        {"$group": {
            "_id": {"geo": "$geo", "date": "$date"}, "total": {"$sum": "$value"},
        }},
    ]).to_list(length=None)
    return {(r["_id"]["geo"], r["_id"]["date"]): r["total"] for r in rows}


async def _refresh_dataset_counts(
    dataset_id: str, now: datetime, db: AsyncIOMotorDatabase
) -> None:
    """Keep the dataset's headline counts honest.

    `n_channels` counts **real** channels only. A derived channel is an
    analytical artefact, not another media channel, and counting it made an
    enriched dataset report more channels than it has.
    """
    n_channels = await db[CHANNELS_COLLECTION].count_documents(
        {"dataset_id": dataset_id, "is_derived": {"$ne": True}}
    )
    n_derived = await db[CHANNELS_COLLECTION].count_documents(
        {"dataset_id": dataset_id, "is_derived": True}
    )
    n_data_points = await db[DATA_POINTS_COLLECTION].count_documents(
        {"dataset_id": dataset_id}
    )
    await db[DATASETS_COLLECTION].update_one(
        {"_id": parse_object_id(dataset_id, "Dataset")},
        {"$set": {
            "n_channels": n_channels,
            "n_derived_channels": n_derived,
            "n_data_points": n_data_points,
            "updated_at": now,
        }},
    )


# --------------------------------------------------------------------------- #
# Data quality validation                                                      #
# --------------------------------------------------------------------------- #

async def validate_dataset(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ValidationReport:
    """Run 10 pre-modelling quality checks and return a structured report."""
    dataset_doc = await ensure_user_owns_dataset(dataset_id, user_id, db)
    service = DataQualityService()
    return await service.validate(dataset_id, dataset_doc, db)


# --------------------------------------------------------------------------- #
# Summary statistics                                                           #
# --------------------------------------------------------------------------- #

async def get_dataset_stats(
    dataset_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetStatsResponse:
    """Compute per-channel / KPI / controls summary statistics + correlation."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)
    service = StatsService()
    return await service.compute(dataset_id, db)


# --------------------------------------------------------------------------- #
# Append KPI to an existing dataset                                           #
# --------------------------------------------------------------------------- #

async def append_kpi(
    dataset_id: str,
    file_content: bytes,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    """Parse a long-format KPI CSV and upsert into an existing dataset.

    Existing kpi_points for the same (geo, date) are replaced; new ones
    are inserted.  Dataset metadata (time_start/end, updated_at) is refreshed.
    """
    await ensure_user_owns_dataset(dataset_id, user_id, db)

    try:
        kpi_points = CsvImportService().parse_kpi_long(file_content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    if not kpi_points:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No KPI rows found in CSV.",
        )

    now = datetime.utcnow()

    # Delete existing docs for the same (geo, date) pairs
    pairs = [{"dataset_id": dataset_id, "geo": p["geo"], "date": p["date"]} for p in kpi_points]
    for pair in pairs:
        await db[KPI_POINTS_COLLECTION].delete_one(pair)

    kpi_docs = [
        {**p, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
        for p in kpi_points
    ]
    await _bulk_insert(db[KPI_POINTS_COLLECTION], kpi_docs)

    await _refresh_dataset_metadata(dataset_id, now, db)
    final = await db[DATASETS_COLLECTION].find_one(
        {"_id": parse_object_id(dataset_id, "Dataset")}
    )
    return _dataset_to_response(final)


# --------------------------------------------------------------------------- #
# Append controls to an existing dataset                                       #
# --------------------------------------------------------------------------- #

async def append_controls(
    dataset_id: str,
    file_content: bytes,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> DatasetResponse:
    """Parse a long-format controls CSV and upsert into an existing dataset.

    Existing controls for the same (name, geo, date) are replaced.
    """
    await ensure_user_owns_dataset(dataset_id, user_id, db)

    try:
        controls = CsvImportService().parse_controls_long(file_content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc

    if not controls:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No control rows found in CSV.",
        )

    now = datetime.utcnow()

    for ctrl in controls:
        await db[CONTROLS_COLLECTION].delete_one(
            {
                "dataset_id": dataset_id,
                "name": ctrl["name"],
                "geo": ctrl["geo"],
                "date": ctrl["date"],
            }
        )

    ctrl_docs = [
        {**c, "dataset_id": dataset_id, "created_at": now, "updated_at": None}
        for c in controls
    ]
    await _bulk_insert(db[CONTROLS_COLLECTION], ctrl_docs)

    await _refresh_dataset_metadata(dataset_id, now, db)
    final = await db[DATASETS_COLLECTION].find_one(
        {"_id": parse_object_id(dataset_id, "Dataset")}
    )
    return _dataset_to_response(final)


# --------------------------------------------------------------------------- #
# Export                                                                       #
# --------------------------------------------------------------------------- #

async def export_dataset(
    dataset_id: str,
    fmt: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    geo: Optional[str] = None,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
) -> Any:
    """Return the dataset as a wide-format CSV (bytes) or JSON dict."""
    await ensure_user_owns_dataset(dataset_id, user_id, db)
    service = ExportService()

    if fmt == "csv":
        filename, csv_bytes = await service.export_csv(
            dataset_id, db, geo=geo, start_date=start_date, end_date=end_date
        )
        return filename, csv_bytes

    return await service.export_json(
        dataset_id, db, geo=geo, start_date=start_date, end_date=end_date
    )


# --------------------------------------------------------------------------- #
# Internal helpers                                                             #
# --------------------------------------------------------------------------- #

async def _refresh_dataset_metadata(
    dataset_id: str, now: datetime, db: AsyncIOMotorDatabase
) -> None:
    """Recompute n_data_points, time_start, time_end from DB state."""
    n_dp = await db[DATA_POINTS_COLLECTION].count_documents({"dataset_id": dataset_id})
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

    update: Dict[str, Any] = {"n_data_points": n_dp, "updated_at": now}
    if date_agg:
        update["time_start"] = date_agg[0]["min_date"]
        update["time_end"] = date_agg[0]["max_date"]

    await db[DATASETS_COLLECTION].update_one(
        {"_id": parse_object_id(dataset_id, "Dataset")},
        {"$set": update},
    )
