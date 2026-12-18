"""Business logic for training, inspecting, and querying MMM model runs."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from bson import ObjectId

log = logging.getLogger(__name__)

# Trained model files land here; keyed by run_id with a format-specific extension.
_MODEL_STORE = Path(__file__).resolve().parent.parent.parent.parent / "model_store"
from fastapi import BackgroundTasks, HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.common import (
    ensure_user_owns_project,
    parse_object_id,
)
from app.models.data_management import (
    CHANNELS_COLLECTION,
    CONTROLS_COLLECTION,
    DATA_POINTS_COLLECTION,
    DATASETS_COLLECTION,
    KPI_POINTS_COLLECTION,
)
from app.models.mmm_model import MODELS_COLLECTION
from app.models.mmm_model.enums import ModelStatus
from app.schemas.mmm_model import (
    ModelCreate,
    ModelIterateRequest,
    ModelResultResponse,
    ModelRunCreate,
    ModelRunIterateRequest,
    ModelRunResponse,
    ModelRunSummary,
    PredictRequest,
)
from app.services.mmm_model import MeridianService


# ---------------------------------------------------------------------------
# Doc → schema converters
# ---------------------------------------------------------------------------

def _doc_to_summary(doc: dict) -> ModelRunSummary:
    results = doc.get("results") or {}
    fit = results.get("fit_metrics") or {}
    diagnostics = results.get("diagnostics") or {}
    return ModelRunSummary(
        id=str(doc["_id"]),
        name=doc["name"],
        project_id=doc["project_id"],
        dataset_id=doc.get("dataset_id", ""),
        status=doc.get("status", ModelStatus.PENDING),
        profile=(doc.get("config") or {}).get("profile"),
        r_squared=fit.get("r_squared"),
        n_channels=results.get("n_channels"),
        converged=diagnostics.get("converged"),
        created_at=doc["created_at"],
        trained_at=doc.get("trained_at"),
    )


def _doc_to_response(doc: dict) -> ModelRunResponse:
    from app.schemas.mmm_model.results import (
        AdstockParamSummary,
        BaselineStats,
        ChannelResponseCurve,
        ChannelROI,
        FitMetrics,
        McmcDiagnostics,
        ResponseCurvePoint,
    )

    results = doc.get("results") or {}

    fit_m = FitMetrics(**results["fit_metrics"]) if results.get("fit_metrics") else None
    diag = McmcDiagnostics(**results["diagnostics"]) if results.get("diagnostics") else None
    channel_roi = [ChannelROI(**r) for r in results.get("channel_roi", [])]
    baseline = BaselineStats(**results["baseline"]) if results.get("baseline") else None

    curves = []
    for c in results.get("response_curves", []):
        pts = [ResponseCurvePoint(**p) for p in c.get("points", [])]
        curves.append(ChannelResponseCurve(
            channel_id=c["channel_id"],
            channel_name=c["channel_name"],
            points=pts,
            current_spend_mean=c["current_spend_mean"],
            current_response=c["current_response"],
            saturation_pct=c["saturation_pct"],
        ))

    return ModelRunResponse(
        id=str(doc["_id"]),
        name=doc["name"],
        project_id=doc["project_id"],
        dataset_id=doc.get("dataset_id", ""),
        status=doc.get("status", ModelStatus.PENDING),
        config=doc.get("config") or {},
        fit_metrics=fit_m,
        diagnostics=diag,
        channel_roi=channel_roi,
        baseline=baseline,
        response_curves=curves,
        adstock_params=[AdstockParamSummary(**a) for a in results.get("adstock_params", [])],
        created_at=doc["created_at"],
        trained_at=doc.get("trained_at"),
        error_message=doc.get("error_message"),
    )


def _doc_to_result_response(doc: dict) -> ModelResultResponse:
    results = doc.get("results") or {}
    return ModelResultResponse(
        id=str(doc["_id"]),
        name=doc["name"],
        project_id=doc["project_id"],
        status=doc.get("status", ModelStatus.PENDING),
        is_active=doc.get("is_active", False),
        parameters=doc.get("config") or {},
        training_metrics=results.get("fit_metrics") or {},
        coefficients={r["channel_name"]: r["roi_mean"] for r in results.get("channel_roi", [])},
        contributions={r["channel_name"]: r["contribution_pct"] for r in results.get("channel_roi", [])},
        created_at=doc["created_at"],
        trained_at=doc.get("trained_at"),
    )


# ---------------------------------------------------------------------------
# Authorization helper
# ---------------------------------------------------------------------------

async def _ensure_user_owns_run(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> dict:
    oid = parse_object_id(run_id, "Model run")
    doc = await db[MODELS_COLLECTION].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model run not found.")
    from app.models.projects import COLLECTION_NAME as PROJECTS_COLLECTION
    project_oid = parse_object_id(doc["project_id"], "Project")
    project = await db[PROJECTS_COLLECTION].find_one({"_id": project_oid, "user_id": user_id})
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model run not found.")
    return doc


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def resolve_derived_controls(
    channel_docs: List[Dict[str, Any]],
    config: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Which derived channels this run carries, as `{channel_id: name}`.

    Three decisions are encoded here, and they are the point of the function.

    **A derived channel enters a run as a control regressor, never as media.**
    A media channel carries a spend-to-outcome relationship: it gets an ROI, a
    response curve, a saturation point, and it feeds budget optimisation. Every
    one of those needs the column to be dollars actually spent, and no transform
    in the registry preserves spend units -- `lag(k)` discards the final k
    periods' spend outright, which is 2% of a flat 60-period series and 17% of a
    short back-loaded one. The share varies; "no longer dollars" does not.
    Put a transformed series in the media slot and the optimiser will recommend
    allocating real money against adstocked units. Controls have no ROI prior,
    no adstock, no Hill, and permit negatives, which is exactly what a derived
    series is.

    **Inclusion must be explicit.** For a real media channel `include` is
    absent-means-true, so reusing that default here would have swept every
    derived channel of every already-saved config into every re-fit the moment
    this shipped -- silently, because `start_fitting` and `iterate_run` replay a
    stored config without revalidating it. The key must be present and true.

    Pure and separate from the loader so the rule can be tested directly: five
    call sites reach `_fit_model_background`, and this must hold at all of them.
    """
    priors = (config or {}).get("channel_priors") or {}
    chosen: Dict[str, str] = {}
    for c in channel_docs:
        if not c.get("is_derived"):
            continue
        # Both gates, and they mean the same thing here as they do for a real
        # media channel: `is_active` is the dataset-level "this column is
        # available to modelling", `include` is the run-level "use it in this
        # fit". Skipping the first would leave the eye toggle in the dataset
        # view visibly doing nothing to a derived channel -- a control that
        # lies, which is the failure mode this repo keeps rediscovering.
        if not c.get("is_active", True):
            continue
        cid, name = str(c["_id"]), c["name"]
        entry = priors.get(cid) or priors.get(name) or {}
        if entry.get("include") is True:
            chosen[cid] = name
    return chosen


async def _load_dataset_arrays(
    dataset_id: str,
    db: AsyncIOMotorDatabase,
    config: Optional[Dict[str, Any]] = None,
) -> tuple[np.ndarray, Dict[str, np.ndarray], Dict[str, np.ndarray], List[str], Dict[str, str]]:
    dates_agg = await db[DATA_POINTS_COLLECTION].aggregate([
        {"$match": {"dataset_id": dataset_id}},
        {"$group": {"_id": "$date"}},
        {"$sort": {"_id": 1}},
    ]).to_list(length=None)
    dates_raw = [r["_id"] for r in dates_agg]
    date_index = {d: i for i, d in enumerate(dates_raw)}
    T = len(dates_raw)

    if T == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Dataset has no media data points.",
        )

    channels_docs = await db[CHANNELS_COLLECTION].find(
        {"dataset_id": dataset_id},
        {"_id": 1, "name": 1, "is_derived": 1, "is_active": 1, "source_channel_id": 1},
    ).to_list(length=None)
    ch_id_to_name = {
        str(c["_id"]): c["name"]
        for c in channels_docs
        if not c.get("is_derived") and c.get("is_active", True)
    }

    # Per-run `channel_priors[...].include = False` excludes a channel from
    # this specific fit, independent of the dataset-level is_active flag.
    # Same id-then-name lookup order the runners use for prior resolution,
    # so "include" and prior overrides always agree on which channel they mean.
    if config:
        channel_priors = config.get("channel_priors") or {}
        ch_id_to_name = {
            cid: name
            for cid, name in ch_id_to_name.items()
            if (channel_priors.get(cid) or channel_priors.get(name) or {}).get("include", True)
        }

    kpi_agg = await db[KPI_POINTS_COLLECTION].aggregate([
        {"$match": {"dataset_id": dataset_id}},
        {"$group": {"_id": "$date", "value": {"$sum": "$value"}}},
    ]).to_list(length=None)
    kpi = np.zeros(T)
    for r in kpi_agg:
        if r["_id"] in date_index:
            kpi[date_index[r["_id"]]] = r["value"]

    if kpi.sum() == 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Dataset has no KPI data. Upload KPI data before fitting.",
        )

    spend_agg = await db[DATA_POINTS_COLLECTION].aggregate([
        {"$match": {"dataset_id": dataset_id, "metric_type": "spend"}},
        {"$group": {
            "_id": {"channel_id": "$channel_id", "date": "$date"},
            "value": {"$sum": "$value"},
        }},
    ]).to_list(length=None)
    media_data: Dict[str, np.ndarray] = {ch_id: np.zeros(T) for ch_id in ch_id_to_name}
    for r in spend_agg:
        ch_id = str(r["_id"]["channel_id"])
        date = r["_id"]["date"]
        if ch_id in media_data and date in date_index:
            media_data[ch_id][date_index[date]] = r["value"]
    media_data = {k: v for k, v in media_data.items() if v.sum() > 0}

    ctrl_agg = await db[CONTROLS_COLLECTION].aggregate([
        {"$match": {"dataset_id": dataset_id}},
        {"$group": {
            "_id": {"name": "$name", "date": "$date"},
            "value": {"$avg": "$value"},
        }},
    ]).to_list(length=None)
    ctrl_names_set: set[str] = {r["_id"]["name"] for r in ctrl_agg}
    control_data: Dict[str, np.ndarray] = {n: np.zeros(T) for n in ctrl_names_set}
    for r in ctrl_agg:
        nm = r["_id"]["name"]
        date = r["_id"]["date"]
        if date in date_index:
            control_data[nm][date_index[date]] = r["value"]

    # Derived channels ride in as controls (see `resolve_derived_controls`).
    derived = resolve_derived_controls(channels_docs, config)
    if derived:
        clash = sorted(set(derived.values()) & set(control_data))
        if clash:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Derived channel(s) {clash} share a name with an existing "
                    "control variable. Rename one -- control_data is keyed by "
                    "name, so the run would silently model only one of them."
                ),
            )
        derived_agg = await db[DATA_POINTS_COLLECTION].aggregate([
            {"$match": {"dataset_id": dataset_id, "channel_id": {"$in": list(derived)}}},
            {"$group": {
                "_id": {"channel_id": "$channel_id", "date": "$date"},
                "value": {"$sum": "$value"},
            }},
        ]).to_list(length=None)
        for cid, name in derived.items():
            control_data[name] = np.zeros(T)
        for r in derived_agg:
            cid = str(r["_id"]["channel_id"])
            date = r["_id"]["date"]
            if cid in derived and date in date_index:
                control_data[derived[cid]][date_index[date]] = r["value"]
        # A control that never varies explains nothing and is collinear with the
        # intercept; both runners would fit it a meaningless coefficient.
        flat = sorted(n for n in derived.values() if float(np.ptp(control_data[n])) == 0.0)
        if flat:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Derived channel(s) {flat} are constant across every period, "
                    "so they carry no information for the model to use."
                ),
            )

    date_strings = [d.isoformat() if isinstance(d, datetime) else str(d) for d in dates_raw]
    return kpi, media_data, control_data, date_strings, ch_id_to_name


# ---------------------------------------------------------------------------
# Background fitting
# ---------------------------------------------------------------------------

async def _fit_model_background(run_id: str, db: AsyncIOMotorDatabase) -> None:
    oid = ObjectId(run_id)
    try:
        doc = await db[MODELS_COLLECTION].find_one({"_id": oid})
        if doc is None:
            return

        await db[MODELS_COLLECTION].update_one(
            {"_id": oid},
            {"$set": {"status": ModelStatus.TRAINING, "updated_at": datetime.now(timezone.utc)}},
        )

        dataset_id = doc["dataset_id"]
        config = doc.get("config") or {}
        kpi, media_data, control_data, dates, ch_id_to_name = await _load_dataset_arrays(dataset_id, db, config)

        service = MeridianService(config=config)
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(
            None, service.prepare_and_fit, kpi, media_data, control_data, dates, ch_id_to_name,
        )

        mcmc_cfg = config.get("mcmc") or {}
        results = {
            "fit_metrics": service.get_fit_metrics(),
            "diagnostics": service.get_diagnostics(
                int(mcmc_cfg.get("num_chains", 4)),
                int(mcmc_cfg.get("num_samples", 1000)),
            ),
            "channel_roi": service.get_channel_roi(),
            "baseline": service.get_baseline_stats(),
            "response_curves": service.get_response_curves(),
            "decomposition": service.get_decomposition(),   # stored to avoid re-fitting
            "adstock_params": service.get_adstock_params(), # stored so scenarios can model carryover without re-fitting
            "n_channels": len(media_data),
        }

        # Persist the fitted model object to disk so it can be downloaded later.
        # This is non-critical: a failure here must not mark the run as FAILED.
        model_file_path: str | None = None
        model_save_error: str | None = None
        try:
            _MODEL_STORE.mkdir(parents=True, exist_ok=True)
            base = str(_MODEL_STORE / run_id)
            model_file_path = service.save_model(base)
        except Exception as save_exc:
            # Still non-fatal — a run that trained is a run that trained. But the
            # reason is now stored, because a warning in a server log is
            # invisible to the person clicking Download and getting nothing.
            log.warning("Model file save failed for run %s: %s", run_id, save_exc)
            model_save_error = f"{type(save_exc).__name__}: {save_exc}"

        update_fields: Dict[str, Any] = {
            "status": ModelStatus.TRAINED,
            "results": results,
            "trained_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
            "error_message": None,
        }
        if model_file_path:
            update_fields["model_file_path"] = model_file_path
            update_fields["model_save_error"] = None
        elif model_save_error:
            update_fields["model_save_error"] = model_save_error

        await db[MODELS_COLLECTION].update_one({"_id": oid}, {"$set": update_fields})

    except Exception as exc:
        await db[MODELS_COLLECTION].update_one(
            {"_id": oid},
            {"$set": {
                "status": ModelStatus.FAILED,
                "error_message": str(exc),
                "updated_at": datetime.now(timezone.utc),
            }},
        )


# ---------------------------------------------------------------------------
# Run-based API (new endpoints)
# ---------------------------------------------------------------------------

async def create_run(
    payload: ModelRunCreate,
    user_id: str,
    db: AsyncIOMotorDatabase,
    background_tasks: BackgroundTasks,
) -> ModelRunSummary:
    await ensure_user_owns_project(payload.project_id, user_id, db)
    ds_oid = parse_object_id(payload.dataset_id, "Dataset")
    if not await db[DATASETS_COLLECTION].find_one({"_id": ds_oid}):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found.")

    now = datetime.now(timezone.utc)
    doc: Dict[str, Any] = {
        "name": payload.name,
        "project_id": payload.project_id,
        "dataset_id": payload.dataset_id,
        "model_type": "bayesian_mmm",
        "config": payload.config.model_dump(),
        "status": ModelStatus.PENDING,
        "results": None,
        "error_message": None,
        "is_active": False,
        "created_at": now,
        "updated_at": now,
        "trained_at": None,
    }
    result = await db[MODELS_COLLECTION].insert_one(doc)
    run_id = str(result.inserted_id)

    if payload.auto_fit:
        background_tasks.add_task(_fit_model_background, run_id, db)

    doc["_id"] = result.inserted_id
    return _doc_to_summary(doc)


async def list_runs(
    project_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    skip: int = 0,
    limit: int = 50,
) -> List[ModelRunSummary]:
    await ensure_user_owns_project(project_id, user_id, db)
    cursor = db[MODELS_COLLECTION].find(
        {"project_id": project_id},
        {"results.channel_roi": 0, "results.response_curves": 0},
    ).sort("created_at", -1).skip(skip).limit(limit)
    docs = await cursor.to_list(length=limit)
    return [_doc_to_summary(d) for d in docs]


async def get_run(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> ModelRunResponse:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    return _doc_to_response(doc)


async def start_fitting(
    run_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    background_tasks: BackgroundTasks,
) -> ModelRunSummary:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    if doc.get("status") == ModelStatus.TRAINING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Model is already training.")
    background_tasks.add_task(_fit_model_background, run_id, db)
    doc["status"] = ModelStatus.PENDING
    return _doc_to_summary(doc)


async def get_run_results(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> ModelRunResponse:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    if doc.get("status") != ModelStatus.TRAINED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Model is not trained yet (status: {doc.get('status')}).",
        )
    return _doc_to_response(doc)


async def get_diagnostics(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> dict:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    if doc.get("status") != ModelStatus.TRAINED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Model not trained yet.")
    return (doc.get("results") or {}).get("diagnostics") or {}


async def get_contributions(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> List[dict]:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    if doc.get("status") != ModelStatus.TRAINED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Model not trained yet.")

    # Serve from stored results if available (avoids re-fitting)
    stored = (doc.get("results") or {}).get("decomposition")
    if stored:
        return stored

    # Fallback: re-fit (only for old runs that pre-date decomposition storage)
    dataset_id = doc["dataset_id"]
    config = doc.get("config") or {}
    kpi, media_data, control_data, dates, ch_id_to_name = await _load_dataset_arrays(dataset_id, db, config)
    service = MeridianService(config=config)
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(
        None, service.prepare_and_fit, kpi, media_data, control_data, dates, ch_id_to_name,
    )
    return service.get_decomposition()


async def get_response_curves(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> List[dict]:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    if doc.get("status") != ModelStatus.TRAINED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Model not trained yet.")
    return (doc.get("results") or {}).get("response_curves") or []


async def predict_kpi(
    run_id: str,
    payload: PredictRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> dict:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    if doc.get("status") != ModelStatus.TRAINED:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Model not trained yet.")

    results = doc.get("results") or {}
    channel_roi = results.get("channel_roi") or []

    # Fast path: use stored ROI means — contribution = spend × roi
    if channel_roi:
        periods = payload.periods
        roi_by_name = {r["channel_name"]: r for r in channel_roi}
        roi_by_id = {r["channel_id"]: r for r in channel_roi}
        predictions = []
        total_pred = 0.0
        baseline = sum(r.get("total_contribution", 0) for r in channel_roi) * 0.4 / max(periods, 1)
        for p in range(periods):
            channels: Dict[str, float] = {}
            for r in channel_roi:
                ch_name = r["channel_name"]
                ch_id = r["channel_id"]
                spend = float(
                    payload.channel_spend.get(ch_id, payload.channel_spend.get(ch_name, 0.0))
                )
                channels[ch_name] = round(spend * r.get("roi_mean", 0.0), 4)
            kpi_pred = baseline + sum(channels.values())
            total_pred += kpi_pred
            predictions.append({"period": p + 1, "kpi_predicted": round(kpi_pred, 4),
                                 "baseline": round(baseline, 4), "channels": channels})
        return {"periods": periods, "total_predicted_kpi": round(total_pred, 2), "predictions": predictions}

    # Fallback: re-fit (slow — only for missing stored data)
    dataset_id = doc["dataset_id"]
    config = doc.get("config") or {}
    kpi, media_data, control_data, dates, ch_id_to_name = await _load_dataset_arrays(dataset_id, db, config)
    service = MeridianService(config=config)
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, service.prepare_and_fit, kpi, media_data, control_data, dates, ch_id_to_name)
    return service.predict(payload.periods, payload.channel_spend, payload.control_values)


async def iterate_run(
    run_id: str,
    payload: ModelRunIterateRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
    background_tasks: BackgroundTasks,
) -> ModelRunSummary:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    updates: Dict[str, Any] = {"updated_at": datetime.now(timezone.utc)}
    if payload.config is not None:
        updates["config"] = payload.config.model_dump()
    if payload.dataset_id is not None:
        ds_oid = parse_object_id(payload.dataset_id, "Dataset")
        if not await db[DATASETS_COLLECTION].find_one({"_id": ds_oid}):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found.")
        updates["dataset_id"] = payload.dataset_id
    updates.update({"status": ModelStatus.PENDING, "results": None, "error_message": None})
    await db[MODELS_COLLECTION].update_one({"_id": ObjectId(run_id)}, {"$set": updates})
    background_tasks.add_task(_fit_model_background, run_id, db)
    doc.update(updates)
    return _doc_to_summary(doc)


async def delete_run(run_id: str, user_id: str, db: AsyncIOMotorDatabase) -> None:
    doc = await _ensure_user_owns_run(run_id, user_id, db)
    model_path = doc.get("model_file_path")
    if model_path:
        try:
            Path(model_path).unlink(missing_ok=True)
        except Exception as exc:
            log.warning("Could not delete model file %s: %s", model_path, exc)
    await db[MODELS_COLLECTION].delete_one({"_id": ObjectId(run_id)})


# ---------------------------------------------------------------------------
# Legacy endpoints (backward compat with old /models/ routes)
# ---------------------------------------------------------------------------

async def train_model(
    payload: ModelCreate,
    user_id: str,
    db: AsyncIOMotorDatabase,
    background_tasks: Optional[BackgroundTasks] = None,
) -> ModelResultResponse:
    if not payload.datasets:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one dataset binding is required.",
        )
    dataset_id = payload.datasets[0].dataset_id
    config = payload.parameters.to_model_config().model_dump()

    now = datetime.now(timezone.utc)
    doc: Dict[str, Any] = {
        "name": payload.name,
        "project_id": payload.project_id,
        "dataset_id": dataset_id,
        "model_type": "bayesian_mmm",
        "config": config,
        "status": ModelStatus.PENDING,
        "results": None,
        "error_message": None,
        "is_active": False,
        "created_at": now,
        "updated_at": now,
        "trained_at": None,
    }
    result = await db[MODELS_COLLECTION].insert_one(doc)
    run_id = str(result.inserted_id)
    if background_tasks is not None:
        background_tasks.add_task(_fit_model_background, run_id, db)
    doc["_id"] = result.inserted_id
    return _doc_to_result_response(doc)


async def iterate_model(
    model_id: str,
    payload: ModelIterateRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
    background_tasks: Optional[BackgroundTasks] = None,
) -> ModelResultResponse:
    doc = await _ensure_user_owns_run(model_id, user_id, db)
    updates: Dict[str, Any] = {
        "status": ModelStatus.PENDING, "results": None,
        "updated_at": datetime.now(timezone.utc),
    }
    if payload.parameters:
        updates["config"] = payload.parameters.to_model_config().model_dump()
    await db[MODELS_COLLECTION].update_one({"_id": ObjectId(model_id)}, {"$set": updates})
    if background_tasks is not None:
        background_tasks.add_task(_fit_model_background, model_id, db)
    doc.update(updates)
    return _doc_to_result_response(doc)


async def get_model_results(
    model_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ModelResultResponse:
    doc = await _ensure_user_owns_run(model_id, user_id, db)
    return _doc_to_result_response(doc)


async def list_models(
    user_id: str,
    db: AsyncIOMotorDatabase,
    *,
    project_id: Optional[str] = None,
    skip: int = 0,
    limit: int = 50,
) -> List[ModelResultResponse]:
    query: Dict[str, Any] = {}
    if project_id:
        query["project_id"] = project_id
    cursor = db[MODELS_COLLECTION].find(
        query, {"results.response_curves": 0}
    ).sort("created_at", -1).skip(skip).limit(limit)
    docs = await cursor.to_list(length=limit)
    return [_doc_to_result_response(d) for d in docs]


async def get_model_download_path(
    run_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> Path:
    """Return the on-disk path to the exported model file for a run.

    Raises HTTP 404 when the file isn't available (run predates the export
    feature, or the save failed during training).
    """
    doc = await _ensure_user_owns_run(run_id, user_id, db)

    raw_path = doc.get("model_file_path")
    if not raw_path:
        # Saving is deliberately non-fatal, so a run can be TRAINED with no file.
        # When we know *why*, say so — "retrain to generate one" is actively
        # misleading advice if retraining will hit the same missing dependency.
        save_error = doc.get("model_save_error")
        if save_error:
            detail = (
                f"This run trained, but saving its model file failed: {save_error}. "
                "Retraining will hit the same error until that is resolved."
            )
        else:
            # Deliberately does not name a cause. Two produce this state — the
            # run predates model export, or its save failed before the reason
            # was being recorded — and we cannot tell them apart after the fact.
            # Claiming the wrong one sends people looking in the wrong place;
            # every Meridian run was in the second category, not the first.
            detail = (
                "No model file was saved for this run. Retrain it to generate one — "
                "runs trained from now on save their model automatically."
            )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)

    file_path = Path(raw_path)
    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Model file has been removed from disk. Retrain the run to regenerate it.",
        )

    return file_path
