"""RS features → MultiModal RSFeatureSet validation."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


def parse_rs_features_for_multimodal(raw: Optional[Dict[str, Any]]) -> Any:
    """Build RSFeatureSet for MultiModalQueryInput; warn and return None on failure."""
    if not raw:
        return None
    try:
        from ..v3.multimodal.replication_stress import RSFeatureSet

        return RSFeatureSet.model_validate(raw)
    except Exception:
        try:
            from sl_agent.multimodal.replication_stress import RSFeatureSet

            return RSFeatureSet.model_validate(raw)
        except Exception as exc:
            logger.warning("SL v3 rs_features could not be validated; continuing without RS: %s", exc)
            return None


_parse_rs_features_for_multimodal = parse_rs_features_for_multimodal
