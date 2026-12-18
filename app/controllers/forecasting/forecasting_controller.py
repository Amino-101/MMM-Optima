"""Business logic for forecasting, optimisation, and scenario management."""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.controllers.common import parse_object_id
from app.models.data_management import DATA_POINTS_COLLECTION
from app.models.data_management.dataset import DATASETS_COLLECTION
from app.models.forecasting import FORECASTS_COLLECTION, OPTIMIZATIONS_COLLECTION
from app.models.forecasting.scenario import SCENARIOS_COLLECTION
from app.models.mmm_model import MODELS_COLLECTION
from app.models.mmm_model.enums import ModelStatus
from app.models.projects import COLLECTION_NAME as PROJECTS_COLLECTION
from app.schemas.forecasting import (
    ForecastRequest,
    ForecastResponse,
    OptimizationRequest,
    OptimizationResponse,
    RunOptimizeRequest,
)
from app.schemas.forecasting.scenario import (
    ScenarioAssumptions,
    ScenarioCompareRequest,
    ScenarioCompareResponse,
    ScenarioCreateRequest,
    ScenarioResponse,
    ScenarioSpendEntry,
    ScenarioSummary,
)
from app.services.forecasting.scenario_engine import ScenarioEngine


# ---------------------------------------------------------------------------
# Auth & validation helpers
# ---------------------------------------------------------------------------

async def _load_trained_run(
    model_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> dict:
    """Load a model run, verify ownership, and assert it is trained."""
    oid = parse_object_id(model_id, "Model run")
    doc = await db[MODELS_COLLECTION].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model run not found.")

    proj_oid = parse_object_id(doc["project_id"], "Project")
    project = await db[PROJECTS_COLLECTION].find_one({"_id": proj_oid, "user_id": user_id})
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Model run not found.")

    if doc.get("status") != ModelStatus.TRAINED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Model is not trained yet (status: {doc.get('status')}). "
                   "Fit it before running forecasts.",
        )
    if not doc.get("results"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Model has no stored results. Re-fit the model.",
        )
    return doc


async def _load_scenario(
    scenario_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> dict:
    """Load a scenario and verify the calling user owns the parent run."""
    oid = parse_object_id(scenario_id, "Scenario")
    doc = await db[SCENARIOS_COLLECTION].find_one({"_id": oid})
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scenario not found.")

    run_oid = parse_object_id(doc["run_id"], "Model run")
    run = await db[MODELS_COLLECTION].find_one({"_id": run_oid})
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scenario not found.")

    proj_oid = parse_object_id(run["project_id"], "Project")
    project = await db[PROJECTS_COLLECTION].find_one({"_id": proj_oid, "user_id": user_id})
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scenario not found.")
    return doc


def _infer_n_periods(start: datetime, end: datetime, default: int = 52) -> int:
    """Estimate number of (weekly) periods between two datetimes."""
    days = (end.replace(tzinfo=None) - start.replace(tzinfo=None)).days
    return max(1, round(days / 7)) if days > 0 else default


# Mean calendar length of one period. These are now used to *generate* future
# period dates, not just to label an export, so the monthly/quarterly entries
# are the true averages (365.25/12, 365.25/4) rather than a round 30/91 — the
# latter drifts ~5 days per year, which eventually shifts a period into the
# wrong calendar month and makes it read the wrong seasonal index.
_FREQ_DELTA_DAYS: Dict[str, float] = {
    "WEEKLY": 7.0,
    "DAILY": 1.0,
    "MONTHLY": 365.25 / 12,
    "QUARTERLY": 365.25 / 4,
}


async def _resolve_period_delta_days(dataset_id: str, db: AsyncIOMotorDatabase) -> float:
    """Approximate calendar days per period, from the dataset's frequency."""
    if not dataset_id:
        return 7.0
    ds_oid = parse_object_id(dataset_id, "Dataset")
    ds_doc = await db[DATASETS_COLLECTION].find_one({"_id": ds_oid}, {"frequency": 1})
    freq_raw = str((ds_doc or {}).get("frequency", "WEEKLY")).upper()
    return float(_FREQ_DELTA_DAYS.get(freq_raw, 7))


def _resolve_scenario_start_date(
    model_doc: dict,
    period_delta_days: float,
    explicit_start_date: Optional[date] = None,
) -> Optional[datetime]:
    """First simulated period's date: an explicit override, else the period
    right after the model's last historical decomposition entry."""
    if explicit_start_date is not None:
        return datetime.combine(explicit_start_date, datetime.min.time())
    decomp: List[Dict[str, Any]] = (model_doc.get("results") or {}).get("decomposition") or []
    if not decomp:
        return None
    try:
        last_date = datetime.strptime(decomp[-1]["date"][:10], "%Y-%m-%d")
        return last_date + timedelta(days=period_delta_days)
    except (KeyError, ValueError, IndexError):
        return None


def _run_optimize(engine: ScenarioEngine, **kwargs: Any) -> Dict[str, Any]:
    """Call ScenarioEngine.optimize(), translating its input-validation
    ValueErrors (infeasible constraints, missing budget/target, no channels)
    into a 422 instead of letting them fall through to the generic 500
    handler — these are client errors, not server failures."""
    try:
        return engine.optimize(**kwargs)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc


async def _load_historical_tail_spend(
    dataset_id: str,
    channel_ids: List[str],
    max_lag_periods: int,
    db: AsyncIOMotorDatabase,
) -> Dict[str, List[float]]:
    """Real per-channel spend for the last *max_lag_periods* dates in the
    dataset, chronological (oldest first) — used to seed adstock carry-over
    at the start of a scenario. Mirrors the aggregation shape used in
    mmm_controller._load_dataset_arrays (channel_id's stored type varies, so
    we group first and match/convert in Python rather than in the query).
    """
    if max_lag_periods <= 0 or not channel_ids or not dataset_id:
        return {}

    dates_agg = await db[DATA_POINTS_COLLECTION].aggregate([
        {"$match": {"dataset_id": dataset_id, "metric_type": "spend"}},
        {"$group": {"_id": "$date"}},
        {"$sort": {"_id": -1}},
        {"$limit": max_lag_periods},
    ]).to_list(length=max_lag_periods)
    tail_dates = sorted(r["_id"] for r in dates_agg)
    if not tail_dates:
        return {}
    date_index = {d: i for i, d in enumerate(tail_dates)}

    spend_agg = await db[DATA_POINTS_COLLECTION].aggregate([
        {"$match": {"dataset_id": dataset_id, "metric_type": "spend", "date": {"$in": tail_dates}}},
        {"$group": {
            "_id": {"channel_id": "$channel_id", "date": "$date"},
            "value": {"$sum": "$value"},
        }},
    ]).to_list(length=None)

    channel_id_set = set(channel_ids)
    out: Dict[str, List[float]] = {cid: [0.0] * len(tail_dates) for cid in channel_ids}
    for r in spend_agg:
        cid = str(r["_id"]["channel_id"])
        d = r["_id"]["date"]
        if cid in channel_id_set and d in date_index:
            out[cid][date_index[d]] = float(r["value"])
    return out


# ---------------------------------------------------------------------------
# Legacy endpoints — POST /models/{model_id}/forecast  &  /optimize
# ---------------------------------------------------------------------------

async def predict_future(
    model_id: str,
    payload: ForecastRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ForecastResponse:
    """Simulate a future spend scenario and persist it as a forecast document."""
    doc = await _load_trained_run(model_id, user_id, db)
    engine = ScenarioEngine(doc["results"])

    # Build per-channel mean spend from the supplied per-period lists.
    # If no future_media is given, fall back to current historical spend.
    spend_plan: Dict[str, float] = {}
    n_periods = _infer_n_periods(payload.forecast_start, payload.forecast_end)

    for ch_id, values in (payload.future_media or {}).items():
        if values:
            spend_plan[ch_id] = float(sum(values) / len(values))
            n_periods = max(n_periods, len(values))

    result = engine.simulate(spend_plan, n_periods, payload.interval_levels)

    now = datetime.now(timezone.utc)
    fc_doc: Dict[str, Any] = {
        "model_id": model_id,
        "forecast_start": payload.forecast_start,
        "forecast_end": payload.forecast_end,
        "forecast_data": result["by_period"],
        "prediction_intervals": result["prediction_intervals"],
        "summary": {k: v for k, v in result.items() if k != "by_period"},
        "created_at": now,
    }
    inserted = await db[FORECASTS_COLLECTION].insert_one(fc_doc)

    return ForecastResponse(
        id=str(inserted.inserted_id),
        model_id=model_id,
        forecast_start=payload.forecast_start,
        forecast_end=payload.forecast_end,
        forecast_data=result["by_period"],
        prediction_intervals=result["prediction_intervals"],
        created_at=now,
    )


async def optimize_budget_allocation(
    model_id: str,
    payload: OptimizationRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> OptimizationResponse:
    """Run saturation-aware budget optimisation and persist the result."""
    doc = await _load_trained_run(model_id, user_id, db)
    n_periods = _infer_n_periods(payload.horizon_start, payload.horizon_end)
    c = payload.constraints
    engine = ScenarioEngine(doc["results"], settings=c.assumptions)
    period_delta_days = await _resolve_period_delta_days(doc.get("dataset_id", ""), db)

    opt_result = _run_optimize(
        engine,
        objective=payload.optimization_type,
        n_periods=n_periods,
        total_budget=c.total_budget,
        target_kpi=c.target_kpi,
        min_spend=c.min_spend,
        max_spend=c.max_spend,
        channel_weights=c.channel_weights or None,
        period_delta_days=period_delta_days,
        start_date=_resolve_scenario_start_date(doc, period_delta_days),
    )

    now = datetime.now(timezone.utc)
    opt_doc: Dict[str, Any] = {
        "model_id": model_id,
        "optimization_type": payload.optimization_type,
        "constraints": c.model_dump(),
        "results": opt_result,
        "created_at": now,
    }
    inserted = await db[OPTIMIZATIONS_COLLECTION].insert_one(opt_doc)

    allocation = {
        a["channel_name"]: a["optimal_spend_total"]
        for a in opt_result.get("optimal_allocations", [])
    }

    return OptimizationResponse(
        id=str(inserted.inserted_id),
        model_id=model_id,
        optimization_type=payload.optimization_type,
        constraints=c.model_dump(),
        allocation=allocation,
        expected_kpi=opt_result.get("optimal_total_kpi"),
        scenarios=opt_result.get("scenarios", []),
        created_at=now,
    )


# ---------------------------------------------------------------------------
# Scenario management  — /runs/{run_id}/scenarios
# ---------------------------------------------------------------------------

async def run_optimize(
    run_id: str,
    payload: RunOptimizeRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> Dict[str, Any]:
    """Run SLSQP budget optimisation and return the full ScenarioEngine result."""
    doc = await _load_trained_run(run_id, user_id, db)
    engine = ScenarioEngine(doc["results"], settings=payload.assumptions)
    period_delta_days = await _resolve_period_delta_days(doc.get("dataset_id", ""), db)

    result = _run_optimize(
        engine,
        objective=payload.objective,
        n_periods=payload.n_periods,
        total_budget=payload.total_budget,
        target_kpi=payload.target_kpi,
        min_spend=payload.min_spend,
        max_spend=payload.max_spend,
        channel_weights=payload.channel_weights or None,
        period_delta_days=period_delta_days,
        start_date=_resolve_scenario_start_date(doc, period_delta_days),
    )
    return result


async def create_scenario(
    run_id: str,
    payload: ScenarioCreateRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ScenarioResponse:
    """Create and immediately simulate a named scenario, persist to MongoDB."""
    doc = await _load_trained_run(run_id, user_id, db)
    settings = payload.assumptions
    engine = ScenarioEngine(doc["results"], settings=settings)

    dataset_id = doc.get("dataset_id", "")
    period_delta_days = await _resolve_period_delta_days(dataset_id, db)
    start_date = _resolve_scenario_start_date(doc, period_delta_days, payload.start_date)

    spend_plan = {e.channel_id: e.spend_per_period for e in payload.spend_plan}
    channel_overrides = {
        e.channel_id: {
            "spend_schedule": e.spend_schedule,
            "cost_inflation_rate": e.cost_inflation_rate,
            "weight": e.weight,
        }
        for e in payload.spend_plan
        if e.spend_schedule is not None or e.cost_inflation_rate is not None or e.weight is not None
    }

    historical_tail_spend: Dict[str, List[float]] = {}
    if settings.adstock_carryover_enabled:
        adstock_params = (doc["results"].get("adstock_params") or [])
        max_lag_needed = max((int(a.get("max_lag", 0)) for a in adstock_params), default=0)
        if max_lag_needed > 0:
            channel_ids = [e.channel_id for e in payload.spend_plan]
            historical_tail_spend = await _load_historical_tail_spend(
                dataset_id, channel_ids, max_lag_needed, db,
            )

    result = engine.simulate(
        spend_plan, payload.n_periods, payload.interval_levels,
        start_date=start_date,
        period_delta_days=period_delta_days,
        channel_overrides=channel_overrides or None,
        historical_tail_spend=historical_tail_spend or None,
    )

    now = datetime.now(timezone.utc)
    sc_doc: Dict[str, Any] = {
        "run_id": run_id,
        "name": payload.name,
        "description": payload.description,
        "n_periods": payload.n_periods,
        "spend_plan": spend_plan,
        "spend_plan_detail": [e.model_dump() for e in payload.spend_plan],
        "start_date": start_date.strftime("%Y-%m-%d") if start_date else None,
        "assumptions": settings.model_dump(),
        "result": result,
        "created_at": now,
    }
    inserted = await db[SCENARIOS_COLLECTION].insert_one(sc_doc)

    return ScenarioResponse(
        id=str(inserted.inserted_id),
        run_id=run_id,
        name=payload.name,
        description=payload.description,
        n_periods=payload.n_periods,
        spend_plan=payload.spend_plan,
        assumptions=settings,
        result=result,
        created_at=now,
    )


async def list_scenarios(
    run_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
    skip: int = 0,
    limit: int = 50,
) -> List[ScenarioSummary]:
    """List all scenarios for a model run, newest first."""
    await _load_trained_run(run_id, user_id, db)

    cursor = (
        db[SCENARIOS_COLLECTION]
        .find({"run_id": run_id}, {"result.by_period": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(limit)
    )
    docs = await cursor.to_list(length=limit)

    summaries = []
    for d in docs:
        r = d.get("result") or {}
        summaries.append(ScenarioSummary(
            id=str(d["_id"]),
            run_id=run_id,
            name=d["name"],
            description=d.get("description"),
            n_periods=d.get("n_periods", 0),
            total_predicted_kpi=r.get("total_predicted_kpi"),
            total_spend=r.get("total_spend"),
            roi=r.get("roi"),
            created_at=d["created_at"],
        ))
    return summaries


async def get_scenario(
    scenario_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ScenarioResponse:
    """Fetch a full scenario document including simulation results."""
    doc = await _load_scenario(scenario_id, user_id, db)
    detail = doc.get("spend_plan_detail")
    if detail:
        spend_entries = [ScenarioSpendEntry(**d) for d in detail]
    else:
        spend_entries = [
            ScenarioSpendEntry(channel_id=ch_id, spend_per_period=spend)
            for ch_id, spend in (doc.get("spend_plan") or {}).items()
        ]
    return ScenarioResponse(
        id=str(doc["_id"]),
        run_id=doc["run_id"],
        name=doc["name"],
        description=doc.get("description"),
        n_periods=doc.get("n_periods", 0),
        spend_plan=spend_entries,
        assumptions=ScenarioAssumptions(**(doc.get("assumptions") or {})),
        result=doc.get("result") or {},
        created_at=doc["created_at"],
    )


async def delete_scenario(
    scenario_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> None:
    """Delete a scenario document."""
    doc = await _load_scenario(scenario_id, user_id, db)
    await db[SCENARIOS_COLLECTION].delete_one({"_id": doc["_id"]})


async def compare_scenarios(
    run_id: str,
    payload: ScenarioCompareRequest,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> ScenarioCompareResponse:
    """Compare N scenarios from the same run, ranked by KPI and ROI."""
    await _load_trained_run(run_id, user_id, db)

    oids = [parse_object_id(sid, "Scenario") for sid in payload.scenario_ids]
    docs = await db[SCENARIOS_COLLECTION].find(
        {"_id": {"$in": oids}, "run_id": run_id},
        {"result.by_period": 0},
    ).to_list(length=len(oids))

    if len(docs) != len(payload.scenario_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more scenario IDs not found or not linked to this run.",
        )

    comparison = ScenarioEngine.compare(docs)
    return ScenarioCompareResponse(**comparison)


# ---------------------------------------------------------------------------
# Scenario export
# ---------------------------------------------------------------------------

async def export_scenario_data(
    scenario_id: str,
    user_id: str,
    db: AsyncIOMotorDatabase,
) -> tuple:
    """Build a CSV export of a scenario's full simulation data.

    Returns (csv_bytes, filename).  Dates are derived from the model's last
    historical decomposition entry so they align with the actual training data.
    """
    # 1. Load scenario (also verifies the calling user owns it)
    sc_doc = await _load_scenario(scenario_id, user_id, db)
    result: Dict[str, Any] = sc_doc.get("result") or {}
    n_periods: int = sc_doc.get("n_periods", 0)
    scenario_name: str = sc_doc.get("name", "scenario")

    # 2. Load the linked model run to get real historical dates
    run_oid = parse_object_id(sc_doc["run_id"], "Model run")
    model_doc = await db[MODELS_COLLECTION].find_one({"_id": run_oid})

    # 3. Load the dataset for KPI name, currency, and frequency
    kpi_name = "kpi"
    currency = "USD"
    period_delta_days = 7  # default: weekly

    if model_doc and model_doc.get("dataset_id"):
        ds_oid = parse_object_id(model_doc["dataset_id"], "Dataset")
        ds_doc = await db[DATASETS_COLLECTION].find_one(
            {"_id": ds_oid},
            {"kpi_name": 1, "currency": 1, "frequency": 1},
        )
        if ds_doc:
            kpi_name = (ds_doc.get("kpi_name") or "kpi").lower().replace(" ", "_")
            currency = ds_doc.get("currency") or "USD"
            freq_raw = str(ds_doc.get("frequency", "WEEKLY")).upper()
            period_delta_days = _FREQ_DELTA_DAYS.get(freq_raw, 7)

    # 4. Forecast start date — prefer what was actually used at scenario
    # creation time (stable even if the model has since been retrained);
    # fall back to recomputing from the model's current decomposition tail
    # for scenarios created before start_date was persisted.
    forecast_start: datetime | None = None
    stored_start = sc_doc.get("start_date")
    if stored_start:
        try:
            forecast_start = datetime.strptime(str(stored_start)[:10], "%Y-%m-%d")
        except ValueError:
            forecast_start = None
    if forecast_start is None and model_doc and model_doc.get("results"):
        decomp: List[Dict[str, Any]] = model_doc["results"].get("decomposition") or []
        if decomp:
            try:
                last_date = datetime.strptime(decomp[-1]["date"][:10], "%Y-%m-%d")
                forecast_start = last_date + timedelta(days=period_delta_days)
            except (KeyError, ValueError, IndexError):
                pass

    # 5. Build channel list sorted by contribution descending
    by_channel: List[Dict[str, Any]] = result.get("by_channel") or []
    by_period: List[Dict[str, Any]] = result.get("by_period") or []
    prediction_intervals: Dict[str, Any] = result.get("prediction_intervals") or {}

    channels = sorted(by_channel, key=lambda c: c.get("total_contribution", 0), reverse=True)

    # Fallback: construct a minimal channel list from spend_plan when by_channel is absent
    if not channels:
        spend_plan = sc_doc.get("spend_plan") or {}
        if isinstance(spend_plan, dict):
            channels = [
                {"channel_name": k, "spend_per_period": v,
                 "contribution_per_period": 0.0, "total_contribution": 0.0}
                for k, v in spend_plan.items()
            ]

    ch_names = [c["channel_name"] for c in channels]
    spend_map = {c["channel_name"]: float(c.get("spend_per_period", 0)) for c in channels}
    contrib_map = {c["channel_name"]: float(c.get("contribution_per_period", 0)) for c in channels}

    # 6. Build CSV headers
    headers = ["week"]
    if forecast_start is not None:
        headers.append("date")
    for ch in ch_names:
        headers.append(f"{ch} spend")
    headers.append("total_spend")
    headers.append("baseline")
    for ch in ch_names:
        headers.append(f"{ch} contrib")
    headers.append("media_total")
    headers.append(f"total_{kpi_name}")

    # Prediction-interval columns — sorted by CI level ascending (e.g. "80", "95")
    ci_levels = sorted(
        prediction_intervals.keys(),
        key=lambda x: int(x) if x.isdigit() else 0,
    )
    for level in ci_levels:
        headers.append(f"ci_{level}_lower")
        headers.append(f"ci_{level}_upper")

    # 7. Build one row per simulated period
    total_spend_pp = sum(spend_map.values())
    baseline_pp = result.get("baseline_contribution", 0.0) / max(n_periods, 1)
    media_pp = result.get("media_contribution", 0.0) / max(n_periods, 1)

    rows: List[Dict[str, Any]] = []
    for i in range(n_periods):
        period_data: Dict[str, Any] = by_period[i] if i < len(by_period) else {}
        row: Dict[str, Any] = {"week": i + 1}

        if forecast_start is not None:
            period_date = forecast_start + timedelta(days=period_delta_days * i)
            row["date"] = period_date.strftime("%Y-%m-%d")

        for ch in ch_names:
            row[f"{ch} spend"] = round(spend_map.get(ch, 0.0), 2)
        row["total_spend"] = round(total_spend_pp, 2)

        baseline = period_data.get("baseline", baseline_pp)
        row["baseline"] = round(float(baseline), 4)

        period_channels: Dict[str, float] = period_data.get("channels") or {}
        for ch in ch_names:
            contrib = period_channels.get(ch, contrib_map.get(ch, 0.0))
            row[f"{ch} contrib"] = round(float(contrib), 4)

        media_total = period_data.get("media_total", media_pp)
        row["media_total"] = round(float(media_total), 4)

        total_kpi = period_data.get("total_kpi", baseline_pp + media_pp)
        row[f"total_{kpi_name}"] = round(float(total_kpi), 4)

        # Prediction intervals are scenario-level (not per-period); repeat on every row
        for level in ci_levels:
            iv: Dict[str, Any] = prediction_intervals.get(level) or {}
            row[f"ci_{level}_lower"] = iv.get("lower", "")
            row[f"ci_{level}_upper"] = iv.get("upper", "")

        rows.append(row)

    # 8. Serialise to CSV (UTF-8 with BOM so Excel auto-detects encoding)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    csv_bytes = ("﻿" + buf.getvalue()).encode("utf-8")

    slug = re.sub(r"[^a-z0-9]+", "-", scenario_name.lower()).strip("-") or "scenario"
    filename = f"{slug}.csv"
    return csv_bytes, filename
