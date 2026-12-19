"""Seam 7: Kill-chain bridge into Therapy Fit v4."""
from __future__ import annotations

from api.services.kill_chain.policy import KillChainPolicy, SIGNAL_REPAIR_SHIFT
from api.services.therapy_fit_v4 import TherapyFitV4Request, Tier1GenomicInput, score_therapy_fit_v4


def test_seam_7_kill_chain_add_repair_shift_bridges_therapy_fit() -> None:
    """Seam 7: add_repair_shift works with hrd_score=None and bridges into score_therapy_fit_v4."""
    kc = KillChainPolicy(patient_id="AK-REPAIR-NO-HRD")
    r1 = kc.add_repair_shift(repair_capacity=0.80, date="2026-01-10")
    assert r1["baseline_set"] is True
    r2 = kc.add_repair_shift(repair_capacity=0.50, date="2026-02-10")
    assert r2["repair_flag"] is True
    assert kc._active_signals[SIGNAL_REPAIR_SHIFT] is True
    assert kc.hrd_history[0].hrd_score is None

    bridge = kc.export_therapy_fit_bridge()
    assert bridge["active_signals"][SIGNAL_REPAIR_SHIFT] is True

    res = score_therapy_fit_v4(
        TherapyFitV4Request(
            patient_id="AK-REPAIR-NO-HRD",
            cancer_type="ovarian",
            stage="IVB",
            tier1_dna=Tier1GenomicInput(mutations=[{"gene": "TP53", "hgvs_p": "p.R175H"}]),
        ),
        kill_chain=kc,
    )
    assert res.kill_chain_bridge is not None
    assert res.kill_chain_bridge["active_signals"][SIGNAL_REPAIR_SHIFT] is True