"""
Ayesha CA-125 Service

Wraps the existing CA-125 intelligence service.
Threads serial CA-125 data (ca125_series) + chemo dates through to
the kinetics engine and KELIM API for full Signal 3 (trajectory-aware).
"""

import logging
from typing import Dict, Any, Optional, List, Tuple

from api.services.ca125_intelligence import get_ca125_service

logger = logging.getLogger(__name__)


class AyeshaCA125Service:
    """Service for CA-125 intelligence — supports single-point and serial kinetics."""

    def __init__(self):
        self._ca125_service = get_ca125_service()

    def get_ca125_intelligence(
        self,
        ca125_value: Optional[float] = None,
        baseline_value: Optional[float] = None,
        cycle: Optional[int] = None,
        treatment_ongoing: bool = False,
        ca125_series: Optional[List[List[float]]] = None,
        chemo_dates: Optional[List[str]] = None,
        histotype: str = "HGSOC",
    ) -> Dict[str, Any]:
        """
        Get CA-125 intelligence analysis.

        Args:
            ca125_value: Current CA-125 value in U/mL
            baseline_value: Baseline CA-125 before treatment
            cycle: Treatment cycle number
            treatment_ongoing: Whether treatment is ongoing
            ca125_series: [[value_u_ml, timestamp_days], ...] — activates kinetics engine
            chemo_dates: ISO 8601 chemo cycle dates — activates KELIM API
            histotype: HGSOC (default) — applies MUC16 confidence discount

        Returns:
            CA-125 intelligence dict including resistance_rule (Signal 3)
        """
        # Convert [[v, t], ...] → List[Tuple[float, float]] for kinetics engine
        series_tuples: Optional[List[Tuple[float, float]]] = None
        if ca125_series and len(ca125_series) >= 2:
            try:
                series_tuples = [(float(r[0]), float(r[1])) for r in ca125_series]
                logger.info(
                    f"CA-125 kinetics engine ARMED: {len(series_tuples)} readings, "
                    f"histotype={histotype}, kelim_dates={'yes' if chemo_dates else 'no'}"
                )
            except (IndexError, TypeError, ValueError) as e:
                logger.warning(f"CA-125 series parse failed, falling back to single-point: {e}")
                series_tuples = None

        # Use first series value as current if ca125_value not explicitly set
        effective_current = ca125_value
        if effective_current is None and series_tuples:
            effective_current = series_tuples[-1][0]
        effective_current = effective_current or 2842.0  # AK baseline fallback

        return self._ca125_service.analyze_ca125(
            current_value=effective_current,
            baseline_value=baseline_value,
            cycle=cycle,
            treatment_ongoing=treatment_ongoing,
            ca125_series=series_tuples,
            histotype=histotype,
            chemo_dates=chemo_dates,
        )


def get_ayesha_ca125_service() -> AyeshaCA125Service:
    """Get singleton instance of Ayesha CA-125 service"""
    global _ca125_service_instance
    if _ca125_service_instance is None:
        _ca125_service_instance = AyeshaCA125Service()
    return _ca125_service_instance


_ca125_service_instance: Optional[AyeshaCA125Service] = None

