"""MMM service layer — uses real Google Meridian (HMC) when available,
falls back to BayesianMMM (MAP+Laplace) otherwise."""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from app.services.common.base import BaseService
from app.services.mmm_model.bayesian_runner import BayesianMMM

log = logging.getLogger(__name__)

try:
    from app.services.mmm_model.meridian_runner import MeridianRunner
    _MERIDIAN_AVAILABLE = True
    log.info("Google Meridian available — using real HMC backend.")
except ImportError:
    _MERIDIAN_AVAILABLE = False
    log.info("Google Meridian not available — using MAP+Laplace fallback.")


class MeridianService(BaseService):
    """Adapter bridging the application data model and the fitting backend.

    When google-meridian is installed MeridianRunner (full HMC) is used.
    Otherwise BayesianMMM (adstock + Hill + MAP+Laplace) is the fallback.
    """

    def __init__(self, config: Dict[str, Any] | None = None) -> None:
        super().__init__(**(config or {}))
        self.config: Dict[str, Any] = config or {}
        self._runner: BayesianMMM | MeridianRunner | None = None  # type: ignore[valid-type]

    def prepare_and_fit(
        self,
        kpi: Any,
        media_data: Dict[str, Any],
        control_data: Dict[str, Any],
        dates: List[str],
        channel_id_to_name: Dict[str, str],
    ) -> "MeridianService":
        """Fit the model synchronously (designed to run in a thread-pool executor)."""
        if _MERIDIAN_AVAILABLE:
            log.info("Fitting with real Meridian HMC runner.")
            self._runner = MeridianRunner(self.config, channel_id_to_name)
        else:
            log.info("Fitting with MAP+Laplace fallback runner.")
            self._runner = BayesianMMM(self.config, channel_id_to_name)

        self._runner.fit(kpi, media_data, control_data, dates)
        return self

    @property
    def backend(self) -> str:
        """Which backend is in use: 'meridian_hmc' or 'map_laplace'."""
        if isinstance(self._runner, MeridianRunner if _MERIDIAN_AVAILABLE else type(None)):
            return "meridian_hmc"
        return "map_laplace"

    def get_fit_metrics(self) -> Dict[str, Any]:
        self._check_runner()
        return self._runner.get_fit_metrics()  # type: ignore[union-attr]

    def get_diagnostics(self, num_chains: int, num_samples: int) -> Dict[str, Any]:
        self._check_runner()
        return self._runner.get_diagnostics(num_chains, num_samples)  # type: ignore[union-attr]

    def get_channel_roi(self) -> List[Dict[str, Any]]:
        self._check_runner()
        return self._runner.get_channel_roi()  # type: ignore[union-attr]

    def get_response_curves(self, n_points: int = 50) -> List[Dict[str, Any]]:
        self._check_runner()
        return self._runner.get_response_curves(n_points)  # type: ignore[union-attr]

    def get_decomposition(self) -> List[Dict[str, Any]]:
        self._check_runner()
        return self._runner.get_decomposition()  # type: ignore[union-attr]

    def get_adstock_params(self) -> List[Dict[str, Any]]:
        self._check_runner()
        return self._runner.get_adstock_params()  # type: ignore[union-attr]

    def predict(
        self,
        periods: int,
        channel_spend: Dict[str, float],
        control_values: Dict[str, float],
    ) -> Dict[str, Any]:
        self._check_runner()
        return self._runner.predict(periods, channel_spend, control_values)  # type: ignore[union-attr]

    def get_baseline_stats(self) -> Dict[str, Any]:
        self._check_runner()
        return self._runner.get_baseline_stats()  # type: ignore[union-attr]

    def save_model(self, base_path: str) -> str:
        """Save the fitted model to disk and return the full path (with extension).

        Meridian models are saved as ``.binpb`` (proto wire-format).
        BayesianMMM models are saved as ``.joblib`` (joblib pickle).
        """
        self._check_runner()
        if _MERIDIAN_AVAILABLE and isinstance(self._runner, MeridianRunner):
            # Ask the runner rather than assuming `.binpb`: the proto writer
            # lives behind meridian's optional `[schema]` extra, and assuming it
            # meant every real Meridian run failed to save, silently.
            path = base_path + MeridianRunner.preferred_extension()
        else:
            path = base_path + ".joblib"
        self._runner.save(path)  # type: ignore[union-attr]
        return path

    def _check_runner(self) -> None:
        if self._runner is None:
            raise RuntimeError("Model not fitted. Call prepare_and_fit() first.")
