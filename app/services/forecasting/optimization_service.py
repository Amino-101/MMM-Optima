"""OptimizationService — thin wrapper kept for import compatibility.

All real logic lives in ScenarioEngine. This class delegates to it so that
any code that imported OptimizationService continues to work without changes.
"""

from typing import Any, Dict, List, Optional

from app.models.forecasting.enums import OptimizationType
from app.services.common.base import BaseService
from app.services.forecasting.scenario_engine import ScenarioEngine


class OptimizationService(BaseService):
    """Delegates to ScenarioEngine for scenario simulation and budget optimisation."""

    def __init__(self, model_results: Optional[Dict[str, Any]] = None) -> None:
        super().__init__()
        self._engine: Optional[ScenarioEngine] = (
            ScenarioEngine(model_results) if model_results else None
        )

    def _require_engine(self) -> ScenarioEngine:
        if self._engine is None:
            raise RuntimeError(
                "OptimizationService requires model_results. "
                "Pass them to the constructor."
            )
        return self._engine

    def simulate_scenarios(
        self,
        scenarios: List[Dict[str, float]],
        n_periods: int = 52,
    ) -> List[Dict[str, Any]]:
        """Score a list of spend plans against the model's response curves."""
        engine = self._require_engine()
        return [engine.simulate(plan, n_periods) for plan in scenarios]

    def allocate_budget(
        self,
        *,
        total_budget: float,
        n_periods: int = 52,
        min_spend: Optional[Dict[str, float]] = None,
        max_spend: Optional[Dict[str, float]] = None,
        objective: str = "maximize_kpi",
    ) -> Dict[str, Any]:
        """Find the channel mix that optimises the requested objective."""
        engine = self._require_engine()
        obj = OptimizationType(objective)
        return engine.optimize(
            objective=obj,
            n_periods=n_periods,
            total_budget=total_budget,
            min_spend=min_spend,
            max_spend=max_spend,
        )

    def response_curve(self, channel_id: str) -> List[Dict[str, float]]:
        """Return the stored spend→response curve points for a channel."""
        engine = self._require_engine()
        curves = self._engine._results.get("response_curves") or []  # type: ignore[union-attr]
        for c in curves:
            if c["channel_id"] == channel_id or c["channel_name"] == channel_id:
                return c.get("points") or []
        return []
