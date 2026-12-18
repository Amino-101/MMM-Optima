"""HTTP routes for the data management module."""

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from typing import List

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.data_management import data_controller
from app.controllers.integrations import browse_controller, google_drive_controller
from app.core.database import get_database
from app.core.security import get_current_user
from app.schemas.data_management import (
    SourcePreview,
    TransformationSchema,
    TransformPreview,
    TransformPreviewRequest,
    transformation_catalog,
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
from app.schemas.integrations import DriveImportRequest, ResourceImportRequest

router = APIRouter(tags=["data"])


# --------------------------------------------------------------------------- #
# Ingest / generate                                                           #
# --------------------------------------------------------------------------- #

@router.post(
    "/projects/{project_id}/import",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_dataset(
    project_id: str,
    file: UploadFile = File(..., description="CSV file to import"),
    name: str = Form(...),
    file_type: str = Form(
        default="combined",
        description=(
            "'media' — long format (date, geo, channel, metric_type, value); "
            "'combined' — wide format, column_mapping required."
        ),
    ),
    frequency: str = Form(default="weekly"),
    kpi_name: str = Form(default="revenue"),
    currency: str = Form(default="USD"),
    description: Optional[str] = Form(default=None),
    column_mapping: Optional[str] = Form(
        default=None,
        description=(
            "JSON string describing column layout — required for file_type='combined'. "
            "Shape: {date_col, geo_col, kpi_col, media_cols, control_cols}"
        ),
    ),
    # The mapping used to travel only as a query parameter. A real mapping with
    # forty channels and their display names is a JSON blob that does not
    # belong in a URL, so the form field above is now preferred; this stays so
    # existing clients keep working.
    column_mapping_query: Optional[str] = Query(
        default=None,
        alias="column_mapping",
        deprecated=True,
        description="Deprecated — send column_mapping as a form field instead.",
    ),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Import a CSV dataset into the given project.

    **file_type=media** (long format)
    Upload a single CSV with columns: `date, geo, channel, metric_type, value`.
    The `geo` column is optional (defaults to "national").

    **file_type=combined** (wide format)
    Upload a single CSV where each row is a (date × geo) observation and every
    channel metric is its own column.  Pass `column_mapping` as a JSON string:
    ```json
    {
      "date_col": "date",
      "geo_col": "region",
      "kpi_col": "revenue",
      "media_cols": {
        "TV_Brand": {"spend": "tv_spend"},
        "Meta":     {"spend": "meta_spend", "impressions": "meta_imp"}
      },
      "control_cols": {
        "price_index": {"col": "priceidx", "category": "price"},
        "holiday":     {"col": "isholiday", "category": "holiday"}
      }
    }
    ```

    Column names in the mapping are matched against *normalised* headers:
    lowercased, outer whitespace stripped. `POST /datasets/inspect` returns them
    ready to use, which is why hand-writing this is no longer necessary.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only .csv files are accepted.",
        )

    raw_mapping = column_mapping or column_mapping_query
    mapping_dict = None
    if raw_mapping:
        try:
            mapping_dict = json.loads(raw_mapping)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"column_mapping is not valid JSON: {exc}",
            ) from exc

    file_content = await file.read()
    return await data_controller.import_data(
        project_id=project_id,
        name=name,
        file_type=file_type,
        frequency=frequency,
        kpi_name=kpi_name,
        currency=currency,
        description=description,
        column_mapping=mapping_dict,
        file_content=file_content,
        user_id=current_user["id"],
        db=db,
    )


@router.post(
    "/datasets/inspect",
    response_model=SourcePreview,
    summary="Describe a CSV's columns so a mapping can be built by picking",
)
async def inspect_uploaded_dataset(
    file: UploadFile = File(..., description="CSV file to inspect"),
    current_user: dict = Depends(get_current_user),
) -> SourcePreview:
    """Report a CSV's columns, their inferred types, and a suggested mapping.

    Reads nothing and writes nothing — it exists so the import UI can offer the
    real column names instead of asking the user to type them. No project is
    involved because nothing is created.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only .csv files are accepted.",
        )
    return data_controller.inspect_source(await file.read())


@router.post(
    "/projects/{project_id}/import/provider/{provider}",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_dataset_from_provider(
    project_id: str,
    provider: str,
    payload: ResourceImportRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Import a dataset from any connected, browsable provider.

    Same parsing pipeline as the regular multipart import (file_type,
    column_mapping, etc. all mean the same thing) — the only difference is
    that the CSV bytes are fetched server-side from the provider rather than
    uploaded. ``resource_id`` is whatever that provider's listing returned;
    ``options`` carries provider-specific knobs (BigQuery: project / sql).
    Requires the provider to be connected first (Settings → Connections).
    """
    return await browse_controller.import_dataset_from_provider(
        provider, project_id, payload, current_user["id"], db,
    )


@router.post(
    "/projects/{project_id}/import/google-drive",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
    deprecated=True,
    description="Superseded by POST /projects/{project_id}/import/provider/{provider}.",
)
async def import_dataset_from_google_drive(
    project_id: str,
    payload: DriveImportRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Import a dataset from a file already picked in Google Drive.

    Same parsing pipeline as the regular multipart import (file_type,
    column_mapping, etc. all mean the same thing) — the only difference is
    the file's bytes are fetched server-side from Drive via ``file_id``
    instead of uploaded directly. Requires Google Drive to be connected
    first (Settings → Connections).
    """
    return await google_drive_controller.import_dataset_from_drive(
        project_id, payload, current_user["id"], db,
    )


@router.post(
    "/projects/{project_id}/dummy",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_dummy_dataset(
    project_id: str,
    payload: DummyDataRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Generate a Meridian-ready synthetic dataset under a project."""
    return await data_controller.generate_dummy_data(
        project_id, payload, current_user["id"], db
    )


# --------------------------------------------------------------------------- #
# Read                                                                        #
# --------------------------------------------------------------------------- #

@router.get(
    "/projects/{project_id}/datasets",
    response_model=List[DatasetSummary],
)
async def list_datasets(
    project_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[DatasetSummary]:
    """List datasets attached to a given project."""
    return await data_controller.list_datasets_in_project(
        project_id, current_user["id"], db, skip=skip, limit=limit
    )


@router.get(
    "/datasets/{dataset_id}",
    response_model=DatasetResponse,
)
async def get_dataset(
    dataset_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Return the metadata for one dataset."""
    return await data_controller.get_dataset(dataset_id, current_user["id"], db)


@router.get(
    "/datasets/{dataset_id}/channels",
    response_model=List[ChannelResponse],
)
async def list_channels(
    dataset_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[ChannelResponse]:
    """List the channels (atomic media units) defined for a dataset."""
    return await data_controller.list_channels(
        dataset_id, current_user["id"], db
    )


@router.get(
    "/datasets/{dataset_id}/groups",
    response_model=List[ChannelGroupResponse],
)
async def list_groups(
    dataset_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[ChannelGroupResponse]:
    """List the saved tag-based groups for a dataset."""
    return await data_controller.list_channel_groups(
        dataset_id, current_user["id"], db
    )


@router.post(
    "/datasets/{dataset_id}/groups",
    response_model=ChannelGroupResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_group(
    dataset_id: str,
    body: ChannelGroupCreate,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ChannelGroupResponse:
    """Create a named channel group with explicit channel membership."""
    return await data_controller.create_channel_group(
        dataset_id, current_user["id"], body, db
    )


@router.delete(
    "/channels/{channel_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_channel(
    channel_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> None:
    """Delete a derived channel and its data points."""
    await data_controller.delete_channel(
        channel_id, current_user["id"], db
    )


@router.patch(
    "/channels/{channel_id}/active",
    response_model=ChannelResponse,
)
async def set_channel_active(
    channel_id: str,
    is_active: bool = Query(..., description="True to include channel in modelling, false to exclude it."),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ChannelResponse:
    """Activate or deactivate a channel.

    Deactivated channels are excluded from model training and budget
    optimisation while their data is preserved in the dataset.
    Useful for removing multicollinear or low-quality channels without
    permanently deleting them.
    """
    return await data_controller.toggle_channel_active(
        channel_id, is_active, current_user["id"], db
    )


@router.get(
    "/datasets/{dataset_id}/visualize",
    response_model=DataVisualizationResponse,
)
async def visualize_dataset(
    dataset_id: str,
    axes: List[str] = Query(default=["time"], description="Any of: time, channel, geo. Combinable: time+geo."),
    channel_id: Optional[str] = Query(default=None),
    group_id: Optional[str] = Query(default=None),
    geo: Optional[str] = Query(default=None),
    metric_type: Optional[str] = Query(default=None),
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DataVisualizationResponse:
    """Chart-friendly sliced payload.

    `axes` can be repeated: `?axes=time&axes=geo` gives a time series broken out
    by geo; `?axes=channel` gives per-channel totals.
    """
    params = DataQueryParams(
        channel_id=channel_id,
        group_id=group_id,
        geo=geo,
        metric_type=metric_type,
        start_date=start_date,
        end_date=end_date,
        axes=axes,
    )
    return await data_controller.get_data_for_visualization(
        dataset_id, params, current_user["id"], db
    )


# --------------------------------------------------------------------------- #
# Edit / delete                                                               #
# --------------------------------------------------------------------------- #

@router.get(
    "/transformations",
    response_model=List[TransformationSchema],
    summary="Every available transformation, with its parameters and model advice",
)
async def list_transformations(
    current_user: dict = Depends(get_current_user),
) -> List[TransformationSchema]:
    """The catalog the transformation UI renders itself from.

    Each entry carries its own parameters and bounds, so a transform added to
    the registry appears in the picker with working controls and no frontend
    change — the same contract that lets a new connector appear in Settings.
    """
    return transformation_catalog()


@router.post(
    "/datasets/{dataset_id}/transform/preview",
    response_model=TransformPreview,
    summary="Show what a transformation would do, without creating a channel",
)
async def preview_dataset_transform(
    dataset_id: str,
    payload: TransformPreviewRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> TransformPreview:
    """Return the source series beside the transformed one, plus the measured
    correlation between them and any note worth reading before committing.

    Creates nothing. This is where the transforms that duplicate the model's
    own carry-over and saturation belong: worth looking at, not worth storing.
    """
    return await data_controller.preview_transform(
        dataset_id, payload, current_user["id"], db,
    )


@router.post(
    "/datasets/{dataset_id}/enrich",
    response_model=DatasetResponse,
)
async def enrich(
    dataset_id: str,
    payload: EnrichRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Add derived channels to a dataset.

    Each entry in `enrichments` picks a source channel + metric_type,
    applies a named signal transformation, and saves the result as a new
    channel with `is_derived=True`.

    Supported transformations
    -------------------------
    - **adstock** `{alpha: 0.0-1.0}` — geometric carry-over
    - **log**     `{}`               — log(1 + x)
    - **lag**     `{periods: N}`     — shift forward by N periods
    - **normalize** `{}`             — min-max scale to [0, 1]
    """
    return await data_controller.enrich_dataset(
        dataset_id, payload, current_user["id"], db
    )


@router.delete(
    "/datasets/{dataset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_dataset(
    dataset_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> None:
    """Delete a dataset and cascade to channels, groups, data points, controls, KPI."""
    await data_controller.delete_dataset(
        dataset_id, current_user["id"], db
    )


# --------------------------------------------------------------------------- #
# Data quality validation                                                      #
# --------------------------------------------------------------------------- #

@router.get(
    "/datasets/{dataset_id}/validate",
    response_model=ValidationReport,
)
async def validate_dataset(
    dataset_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ValidationReport:
    """Run 10 pre-modelling quality checks and return a structured report.

    Checks performed
    ----------------
    1. **kpi_present** — KPI data exists (ERROR if missing)
    2. **minimum_periods** — ≥52 periods (ERROR) / ≥104 recommended (WARNING)
    3. **frequency_match** — detected period gap matches declared frequency
    4. **time_gaps** — no missing periods in the time series
    5. **channel_geo_coverage** — all channels present in all geos
    6. **zero_spend_streaks** — no channel with >4 consecutive zero-spend weeks
    7. **kpi_alignment** — KPI date range covers media date range
    8. **outlier_detection** — no spend values >3σ above channel mean
    9. **controls_present** — at least one control variable found (WARNING if absent)
    10. **multicollinearity** — no channel pair with spend correlation ≥0.95
    """
    return await data_controller.validate_dataset(dataset_id, current_user["id"], db)


# --------------------------------------------------------------------------- #
# Summary statistics                                                           #
# --------------------------------------------------------------------------- #

@router.get(
    "/datasets/{dataset_id}/stats",
    response_model=DatasetStatsResponse,
)
async def get_dataset_stats(
    dataset_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetStatsResponse:
    """Return comprehensive pre-modelling summary statistics.

    Includes per-channel descriptive stats (mean, std, CV, p25/p75, zero%),
    KPI stats with linear trend, controls stats, and a full spend correlation
    matrix between every channel pair.
    """
    return await data_controller.get_dataset_stats(dataset_id, current_user["id"], db)


# --------------------------------------------------------------------------- #
# Append KPI / controls to an existing dataset                                #
# --------------------------------------------------------------------------- #

@router.post(
    "/datasets/{dataset_id}/kpi",
    response_model=DatasetResponse,
)
async def append_kpi(
    dataset_id: str,
    file: UploadFile = File(..., description="Long-format KPI CSV"),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Append or replace KPI data in an existing dataset from a CSV file.

    Expected CSV columns: `date`, `[geo]`, `value`
    - `geo` is optional — defaults to "national" when absent.
    - Existing KPI rows for the same (geo, date) are replaced; new rows are inserted.
    - Dataset metadata (time_start, time_end, updated_at) is refreshed automatically.

    Use this when you imported media data first and want to add the revenue/KPI file
    separately (common when data comes from different source systems).
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only .csv files are accepted.",
        )
    content = await file.read()
    return await data_controller.append_kpi(dataset_id, content, current_user["id"], db)


@router.post(
    "/datasets/{dataset_id}/controls",
    response_model=DatasetResponse,
)
async def append_controls(
    dataset_id: str,
    file: UploadFile = File(..., description="Long-format controls CSV"),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> DatasetResponse:
    """Append or replace control variables in an existing dataset from a CSV file.

    Expected CSV columns: `date`, `[geo]`, `name`, `[category]`, `value`
    - `geo` defaults to "national"; `category` defaults to "other".
    - Existing controls for the same (name, geo, date) are replaced.

    Control categories: price, promo, distribution, weather, holiday,
    competition, seasonality, other.
    """
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only .csv files are accepted.",
        )
    content = await file.read()
    return await data_controller.append_controls(
        dataset_id, content, current_user["id"], db
    )


# --------------------------------------------------------------------------- #
# Export                                                                       #
# --------------------------------------------------------------------------- #

@router.get("/datasets/{dataset_id}/export")
async def export_dataset(
    dataset_id: str,
    fmt: str = Query(default="csv", description="'csv' or 'json'"),
    geo: Optional[str] = Query(default=None, description="Filter to a single geo."),
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
):
    """Export dataset as a Meridian-ready wide-format file.

    The output table has one row per (date × geo) with every channel metric,
    KPI, and control variable as individual columns.

    **format=csv** (default)
    Returns a downloadable CSV file.  Column order:
    `date, geo, {channel}_{metric_type}..., kpi, {control_name}...`

    **format=json**
    Returns a JSON object with `columns`, `n_rows`, and `rows` arrays.
    Useful for programmatic consumption or frontend charting.

    Optional filters: `geo`, `start_date`, `end_date`.
    """
    result = await data_controller.export_dataset(
        dataset_id=dataset_id,
        fmt=fmt,
        user_id=current_user["id"],
        db=db,
        geo=geo,
        start_date=start_date,
        end_date=end_date,
    )

    if fmt == "csv":
        filename, csv_bytes = result
        return StreamingResponse(
            iter([csv_bytes]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    from fastapi.responses import JSONResponse
    return JSONResponse(content=result)
