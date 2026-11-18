"""Colon query must not rank ovarian-only trials #1."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from api.services.trials.moa_609_ranker import clear_trials_cache, rank_trials_609_signed8d
from api.services.trials.moa_drug_mapper import map_drugs_to_moa15, narrative_patient_8d_priors


def test_colon_query_excludes_ovarian_top():
    clear_trials_cache()
    q = "how to cure colon cancer based on recent work"
    out = rank_trials_609_signed8d(narrative_patient_8d_priors(q), top_k=5, disease_query=q)
    assert out.get("status") == "ok"
    assert out.get("disease") == "colorectal"
    for row in out.get("ranked") or []:
        title = (row.get("title") or "").lower()
        assert "ovarian" not in title
        assert "germ cell" not in title


def test_abemaciclib_not_atr():
    w, extra, _ = map_drugs_to_moa15("Abemaciclib plus Olaparib for Ovarian Cancer")
    assert w["ATR_WEE1_Inhibitor"] == 0.0
    assert extra.get("CDK4_6_Inhibitor") == 1.0
    assert w["PARP_Inhibitor"] == 1.0


def test_ovarian_default_excludes_germ_cell_and_local_anaesthetic():
    clear_trials_cache()
    q = "ovarian cancer hgsoc"
    out = rank_trials_609_signed8d(narrative_patient_8d_priors(q), top_k=25, disease_query=q)
    assert out.get("status") == "ok"
    ncts = {r.get("nct_id") for r in (out.get("ranked") or [])}
    assert "NCT03067181" not in ncts
    assert "NCT04065009" not in ncts


def test_mirvetuximab_not_ceacam5_top1():
    w, extra, _ = map_drugs_to_moa15("Mirvetuximab Soravtansine and Olaparib")
    assert w["CEACAM5_TOP1_ADC"] == 0.0
    assert extra.get("FOLR1_DM4_ADC") == 1.0
