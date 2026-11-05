"""Treatment-ranking projection (Projection Contract v1).

Separate from raw ``levels.*.efficacy.drugs``. Product policies are explicit;
this package does not claim the efficacy route already enforces them.
"""

from .projection import build_treatment_ranking

__all__ = ["build_treatment_ranking"]
