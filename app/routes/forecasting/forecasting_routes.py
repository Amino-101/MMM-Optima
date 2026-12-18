"""HTTP routes for the forecasting & optimisation module."""

from typing import List

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.forecasting import forecasting_controller
from app.core.database import get_database
from app.core.security import get_current_user
from app.schemas.forecasting import (
    ForecastRequest,
    ForecastResponse,
    OptimizationRequest,
    OptimizationResponse,
    RunOptimizeRequest,
)
from app.schemas.forecasting.scenario import (
    ScenarioCompareRequest,
    ScenarioCompareResponse,
    ScenarioCreateRequest,
    ScenarioResponse,
    ScenarioSummary,
)

router = APIRouter(tags=["forecasting"])


# ---------------------------------------------------------------------------
# Legacy routes — kept for backward compatibility
# ---------------------------------------------------------------------------

@router.post(
    "/models/{model_id}/forecast",
    response_model=ForecastResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Legacy] Simulate a future spend scenario",
    description=(
        "Accepts a per-channel spend plan and a forecast horizon, simulates "
        "the expected KPI using the trained model's response curves, and "
        "returns period-by-period predictions with Bayesian credible intervals."
    ),
    deprecated=True,
)
async def forecast(
    model_id: str,
    payload: ForecastRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ForecastResponse:
    return await forecasting_controller.predict_future(
        model_id, payload, current_user["id"], db
    )


@router.post(
    "/models/{model_id}/optimize",
    response_model=OptimizationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="[Legacy] Optimise budget allocation",
    description=(
        "Runs saturation-aware SLSQP optimisation (maximize KPI, minimise spend, "
        "or hit a KPI target) using Hill functions fitted to the model's stored "
        "response curves. Returns optimal per-channel allocations and a "
        "current-vs-optimised scenario comparison."
    ),
    deprecated=True,
)
async def optimize(
    model_id: str,
    payload: OptimizationRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> OptimizationResponse:
    return await forecasting_controller.optimize_budget_allocation(
        model_id, payload, current_user["id"], db
    )


# ---------------------------------------------------------------------------
# Scenario management  — /runs/{run_id}/scenarios
# ---------------------------------------------------------------------------

@router.post(
    "/runs/{run_id}/optimize",
    summary="Optimise budget allocation for a run",
    description=(
        "SLSQP optimisation using Hill-function response curves. "
        "objective='maximize_kpi' requires total_budget; "
        "'minimize_spend'/'target_kpi' require target_kpi."
    ),
)
async def run_optimize(
    run_id: str,
    payload: RunOptimizeRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> dict:
    return await forecasting_controller.run_optimize(
        run_id, payload, current_user["id"], db
    )


@router.post(
    "/runs/{run_id}/scenarios",
    response_model=ScenarioResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create and simulate a named scenario",
    description=(
        "Define a per-channel spend plan and number of periods. The engine "
        "immediately simulates the scenario using the model's Hill-function "
        "response curves, persists the result, and returns it."
    ),
)
async def create_scenario(
    run_id: str,
    payload: ScenarioCreateRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ScenarioResponse:
    return await forecasting_controller.create_scenario(
        run_id, payload, current_user["id"], db
    )


@router.get(
    "/runs/{run_id}/scenarios",
    response_model=List[ScenarioSummary],
    summary="List scenarios for a model run",
)
async def list_scenarios(
    run_id: str,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> List[ScenarioSummary]:
    return await forecasting_controller.list_scenarios(
        run_id, current_user["id"], db, skip=skip, limit=limit
    )


@router.get(
    "/scenarios/{scenario_id}",
    response_model=ScenarioResponse,
    summary="Get full scenario with simulation results",
)
async def get_scenario(
    scenario_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ScenarioResponse:
    return await forecasting_controller.get_scenario(
        scenario_id, current_user["id"], db
    )


@router.delete(
    "/scenarios/{scenario_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a scenario",
)
async def delete_scenario(
    scenario_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> None:
    await forecasting_controller.delete_scenario(
        scenario_id, current_user["id"], db
    )


@router.get(
    "/scenarios/{scenario_id}/export",
    summary="Export scenario simulation data as CSV",
    description=(
        "Returns a downloadable CSV file with one row per simulated period. "
        "Columns: week, date (derived from the model's last historical entry), "
        "per-channel spend, total spend, baseline, per-channel KPI contribution, "
        "media total, total KPI, and Bayesian credible-interval bounds. "
        "Channels are ordered by total contribution descending."
    ),
)
async def export_scenario(
    scenario_id: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> StreamingResponse:
    csv_bytes, filename = await forecasting_controller.export_scenario_data(
        scenario_id, current_user["id"], db
    )
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/runs/{run_id}/scenarios/compare",
    response_model=ScenarioCompareResponse,
    summary="Compare multiple scenarios side-by-side",
    description=(
        "Pass 2–10 scenario IDs belonging to the same run. Returns them ranked "
        "by predicted KPI, plus the scenario with the best ROI."
    ),
)
async def compare_scenarios(
    run_id: str,
    payload: ScenarioCompareRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncIOMotorDatabase = Depends(get_database),
) -> ScenarioCompareResponse:
    return await forecasting_controller.compare_scenarios(
        run_id, payload, current_user["id"], db
    )
