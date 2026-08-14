"""Machine-readable evidence gates for the research-only resistance scorers.

Each gate records a piece of evidence that is *missing*, so that the deficiency is
queryable rather than living in prose. A gate being BLOCKED/PENDING must never
disable the independent shadow integrations - it constrains what may be *claimed*,
not whether the shadow block is computed.

RESEARCH USE ONLY.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional

SCHEMA_VERSION = "resistance_prophet.research.gates.v1"


class GateState:
    BLOCKED = "BLOCKED"
    PENDING = "PENDING"
    FAILED = "FAILED"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    PASSED = "PASSED"


@dataclass(frozen=True)
class Gate:
    gate_id: str
    state: str
    scope: str
    blocks_claim: str
    unblock_requires: str
    disables_shadow: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


#: Ordered registry. ``disables_shadow`` is False everywhere by design.
GATES: List[Gate] = [
    Gate(
        gate_id="TRACK_B_REPRODUCTION_BLOCKED_SOURCE_COHORTS_UNAVAILABLE",
        state=GateState.BLOCKED,
        scope="track_b_v3",
        blocks_claim="Any independent reproduction of the Track B v3 OOF AUROC 0.6438.",
        unblock_requires=(
            "Restore the 5 source expression cohorts listed in "
            "manifests/track_b_cohorts.json, then run selection_audit_track_b.py."
        ),
    ),
    Gate(
        gate_id="TRACK_B_SELECTION_AUDIT_PENDING",
        state=GateState.PENDING,
        scope="track_b_v3",
        blocks_claim=(
            "Any claim that the v2(14-feature)->v3(5-feature) AUROC gain "
            "0.597->0.6438 is not feature-selection optimism."
        ),
        unblock_requires=(
            "select-within-fold vs select-then-CV comparison under "
            "leave-one-cohort-out; requires the source cohorts."
        ),
    ),
    Gate(
        gate_id="TRACK_B_CALIBRATION_FAILED",
        state=GateState.FAILED,
        scope="track_b_v3",
        blocks_claim=(
            "Any CALIBRATED_* grade, absolute-risk output, or probability "
            "threshold interpretation for Track B v3."
        ),
        unblock_requires=(
            "Refit or recalibrate so OOF Brier < prevalence-only Brier "
            "(0.0903 at 52/518), then re-assess."
        ),
    ),
    Gate(
        gate_id="S3_BAM_SCORING_NOT_IMPLEMENTED",
        state=GateState.NOT_IMPLEMENTED,
        scope="s3",
        blocks_claim="Any claim that s3 can be computed from a BAM / raw CN features.",
        unblock_requires=(
            "Implement Macintyre-style CN signature fitting; "
            "score_from_cn_features() raises NotImplementedError by design."
        ),
    ),
    Gate(
        gate_id="S3_EXTERNAL_VALIDATION_PENDING",
        state=GateState.PENDING,
        scope="s3",
        blocks_claim="Any generalization claim beyond the internal n=67 BriTROC cohort.",
        unblock_requires="An independent external cohort with diagnostic s3 and platinum outcome.",
    ),
    Gate(
        gate_id="S3_TRACK_B_INCREMENTAL_VALIDATION_BLOCKED_NO_OVERLAP_COHORT",
        state=GateState.BLOCKED,
        scope="combined",
        blocks_claim=(
            "Any combined or incremental-value claim for Track B + S3 "
            "(Delta-AUROC, NRI, joint model)."
        ),
        unblock_requires=(
            "A single cohort with BOTH 5-gene expression and diagnostic s3. "
            "Track B is GEO expression; S3 is BriTROC copy-number. No overlap exists."
        ),
    ),
]

GATES_BY_ID: Dict[str, Gate] = {g.gate_id: g for g in GATES}


def gate_report(scope: Optional[str] = None) -> dict:
    """Serializable gate report, optionally filtered by scope."""
    sel = [g for g in GATES if scope is None or g.scope == scope]
    return {
        "schema_version": SCHEMA_VERSION,
        "gates": [g.to_dict() for g in sel],
        "n_gates": len(sel),
        "any_disables_shadow": any(g.disables_shadow for g in sel),
    }


def assert_gates_do_not_disable_shadow() -> None:
    """Structural invariant: no evidence gate may switch off a shadow integration."""
    offenders = [g.gate_id for g in GATES if g.disables_shadow]
    if offenders:
        raise AssertionError(
            "gates must not disable shadow integrations: %r" % (offenders,)
        )
