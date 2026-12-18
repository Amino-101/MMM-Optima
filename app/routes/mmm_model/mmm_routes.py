"""HTTP routes for the MMM model module."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from fastapi.responses import FileResponse
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.mmm_model import mmm_controller
from app.core.database import get_database
from app.core.security import get_current_user
from app.schemas.mmm_model import (
    ModelCreate,
    ModelIterateRequest,
    ModelResultResponse,
    ModelRunCreate,
    ModelRunIterateRequest,
    ModelRunResponse,
    ModelRunSummary,
    PRESET_PROFILES,
    PredictRequest,
)

router = APIRouter(tags=["mmm-models"])


# ---------------------------------------------------------------------------
# Config reference
# ---------------------------------------------------------------------------

@router.get("/mmm/profiles", tags=["mmm-models"])
async def list_profiles() -> Dict[str, Any]:
    """Return all built-in model configuration profiles with descriptions.

    Profiles: **quick**, **default**, **big_company**, **expert**.
    Pass the profile name in `config.profile` when creating a run.
    """
    return {
        name: {"description": cfg["description"]}
        for name, cfg in PRESET_PROFILES.items()
    }


# ---------------------------------------------------------------------------
# Project-scoped run management
# ---------------------------------------------------------------------------

@router.post(
    "/projects/{project_id}/runs",
    response_model=ModelRunSummary,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["mmm-models"],
)
async def create_run(
    project_id: str,
    payload: ModelRunCreate,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelRunSummary:
    """Create a new MMM model run and (optionally) start fitting immediately.

    Set `auto_fit: false` to create the run in PENDING state and trigger
    fitting later via `POST /runs/{run_id}/fit`.

    **Profiles** (set `config.profile`):
    - `quick` — fast iteration, 2 chains × 300 samples
    - `default` — balanced (4 × 1000)
    - `big_company` — production-grade with TV/digital channel priors (4 × 2000)
    - `expert` — maximum quality, 8 chains × 4000 samples

    The run is associated with `project_id` from the path; the `project_id`
    field in the request body must match (or be omitted — it is set
    automatically).
    """
    payload.project_id = project_id
    return await mmm_controller.create_run(payload, current_user["id"], db, background_tasks)


@router.get(
    "/projects/{project_id}/runs",
    response_model=List[ModelRunSummary],
    tags=["mmm-models"],
)
async def list_project_runs(
    project_id: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[ModelRunSummary]:
    """List all MMM runs for a project, newest first."""
    return await mmm_controller.list_runs(project_id, current_user["id"], db, skip=skip, limit=limit)


# ---------------------------------------------------------------------------
# Run lifecycle
# ---------------------------------------------------------------------------

@router.get("/runs/{run_id}", response_model=ModelRunResponse, tags=["mmm-models"])
async def get_run(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelRunResponse:
    """Get a run's status, config, and results (when trained)."""
    return await mmm_controller.get_run(run_id, current_user["id"], db)


@router.post(
    "/runs/{run_id}/fit",
    response_model=ModelRunSummary,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["mmm-models"],
)
async def fit_run(
    run_id: str,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelRunSummary:
    """(Re-)start model fitting for an existing run.

    Use this to trigger fitting when `auto_fit=false` was passed at creation,
    or to re-fit after calling `PUT /runs/{run_id}` to update the config.
    Returns 409 if the run is already training.
    """
    return await mmm_controller.start_fitting(run_id, current_user["id"], db, background_tasks)


@router.put("/runs/{run_id}", response_model=ModelRunSummary, tags=["mmm-models"])
async def iterate_run(
    run_id: str,
    payload: ModelRunIterateRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelRunSummary:
    """Update a run's config and/or dataset, then re-fit.

    Resets results and status to PENDING and queues a new fitting job.
    """
    return await mmm_controller.iterate_run(run_id, payload, current_user["id"], db, background_tasks)


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["mmm-models"])
async def delete_run(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> None:
    """Permanently delete a model run and all its stored results."""
    await mmm_controller.delete_run(run_id, current_user["id"], db)


# ---------------------------------------------------------------------------
# Results & analytics
# ---------------------------------------------------------------------------

@router.get("/runs/{run_id}/results", response_model=ModelRunResponse, tags=["mmm-models"])
async def get_results(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelRunResponse:
    """Return full model results: ROI per channel, fit metrics, response curves.

    Returns 409 if the model is not yet trained.

    Key fields in the response:
    - `channel_roi` — mean/std/p5-p95 ROI and contribution % per channel
    - `fit_metrics` — R², MAPE, RMSE
    - `diagnostics` — Rhat, ESS, divergences (convergence check)
    - `baseline` — share of KPI explained by non-media factors
    - `response_curves` — saturation curve per channel
    """
    return await mmm_controller.get_run_results(run_id, current_user["id"], db)


@router.get("/runs/{run_id}/diagnostics", tags=["mmm-models"])
async def get_diagnostics(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> dict:
    """Return MCMC convergence diagnostics.

    - `rhat_max` — max Rhat (good: < 1.01)
    - `ess_bulk_min` — min bulk ESS (good: > 400)
    - `n_divergences` — divergent transitions (good: 0)
    - `converged` — True when all thresholds pass
    """
    return await mmm_controller.get_diagnostics(run_id, current_user["id"], db)


@router.get("/runs/{run_id}/contributions", tags=["mmm-models"])
async def get_contributions(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[dict]:
    """Return the full time-series contribution decomposition.

    Each row contains: `date`, `kpi_actual`, `kpi_predicted`, `baseline`,
    `trend`, per-channel contributions, and `residual`.

    This endpoint re-runs the model fit (fast, deterministic) so it is
    slightly heavier than the other analytics endpoints.
    """
    return await mmm_controller.get_contributions(run_id, current_user["id"], db)


@router.get("/runs/{run_id}/response-curves", tags=["mmm-models"])
async def get_response_curves(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[dict]:
    """Return the spend-response (saturation) curves for every channel.

    Each curve has 50 evenly-spaced points from $0 to 3× the channel's
    historical mean spend. Includes `saturation_pct` — how saturated the
    channel is at its current spend level.
    """
    return await mmm_controller.get_response_curves(run_id, current_user["id"], db)


@router.get(
    "/runs/{run_id}/download",
    tags=["mmm-models"],
    summary="Download the trained model file",
    description=(
        "Returns the serialised trained model. Meridian runs save as ``.binpb`` "
        "when meridian's optional ``[schema]`` extra is installed and ``.pkl`` "
        "otherwise; BayesianMMM runs save as ``.joblib``. "
        "or a joblib-pickled BayesianMMM object (``.joblib``) depending on which "
        "backend was used. The file is generated once during training and stored "
        "on the server; it can be reloaded with "
        "``meridian.schema.serde.meridian_serde.load_meridian(path)`` "
        "(Meridian) or ``joblib.load(path)`` (BayesianMMM fallback). "
        "Returns HTTP 404 if the run predates the export feature — retrain to generate the file."
    ),
)
async def download_run_model(
    run_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> FileResponse:
    file_path = await mmm_controller.get_model_download_path(run_id, current_user["id"], db)
    return FileResponse(
        path=str(file_path),
        media_type="application/octet-stream",
        filename=file_path.name,
        # This URL is stable but the file behind it is not: retraining a run
        # replaces the model, and can even change its format (.pkl -> .binpb once
        # meridian's [schema] extra is installed). Without this the browser
        # happily re-serves the previous download from cache — which looks
        # exactly like the retrain having done nothing.
        headers={"Cache-Control": "no-store, must-revalidate"},
    )


@router.post("/runs/{run_id}/predict", tags=["mmm-models"])
async def predict(
    run_id: str,
    payload: PredictRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> dict:
    """Predict KPI for a future media spend scenario.

    Pass per-channel spend per period in `channel_spend`. Channels not listed
    default to their historical mean spend. Returns total predicted KPI and a
    per-period breakdown with channel contributions.
    """
    return await mmm_controller.predict_kpi(run_id, payload, current_user["id"], db)


# ---------------------------------------------------------------------------
# Legacy routes (backward compatibility)
# ---------------------------------------------------------------------------
#
# Budget optimisation for a run now lives solely under
# POST /runs/{run_id}/optimize in the forecasting module (saturation-aware
# Hill-curve SLSQP). A duplicate linear-ROI route used to be registered here
# too; since this router is included before the forecasting router, it
# silently shadowed the richer implementation for every request. Removed.

@router.post(
    "/models/train",
    response_model=ModelResultResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["mmm-models-legacy"],
    deprecated=True,
)
async def train_legacy(
    payload: ModelCreate,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelResultResponse:
    """[Deprecated] Use POST /projects/{project_id}/runs instead."""
    return await mmm_controller.train_model(payload, current_user["id"], db, background_tasks)


@router.get(
    "/models",
    response_model=List[ModelResultResponse],
    tags=["mmm-models-legacy"],
    deprecated=True,
)
async def list_all_legacy(
    project_id: Optional[str] = Query(default=None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[ModelResultResponse]:
    """[Deprecated] Use GET /projects/{project_id}/runs instead."""
    return await mmm_controller.list_models(
        current_user["id"], db, project_id=project_id, skip=skip, limit=limit
    )


@router.get(
    "/models/{model_id}/results",
    response_model=ModelResultResponse,
    tags=["mmm-models-legacy"],
    deprecated=True,
)
async def results_legacy(
    model_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelResultResponse:
    """[Deprecated] Use GET /runs/{run_id}/results instead."""
    return await mmm_controller.get_model_results(model_id, current_user["id"], db)


@router.put(
    "/models/{model_id}/iterate",
    response_model=ModelResultResponse,
    tags=["mmm-models-legacy"],
    deprecated=True,
)
async def iterate_legacy(
    model_id: str,
    payload: ModelIterateRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ModelResultResponse:
    """[Deprecated] Use PUT /runs/{run_id} instead."""
    return await mmm_controller.iterate_model(model_id, payload, current_user["id"], db, background_tasks)
