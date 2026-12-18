"""Strike 6 — live-engine regressions for the 16-defect surgical strikes.

Every assertion runs against the on-disk artifacts and the real Therapy Fit v4
engine / 609-trial signed-8D ranker. No mocks.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from api.services.therapy_fit_v4.engine import compute_v14_orthogonal_subgates, score_therapy_fit_v4
from api.services.therapy_fit_v4.schemas import (
    TherapyFitV4Request,
    Tier1GenomicInput,
    Tier2TranscriptomicInput,
    Tier3KineticsInput,
)
from api.services.therapy_fit_v4.v14_evo2_tier1_dosage import _extract_tier1_alterations_with_dosage
from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER, rank_trials_609_signed8d

BACKEND_ROOT = Path(__file__).resolve().parents[1]
HYDRATE_SCRIPT = BACKEND_ROOT / "scripts" / "models" / "hydrate_evo2_sae_dosage_cache.py"
DOSAGE_ARTIFACT = BACKEND_ROOT / "api" / "resources" / "models" / "evo2_sae_variant_dosage_v1.json"
GATE_CATALOG = BACKEND_ROOT / "api" / "resources" / "models" / "therapy_fit_v4_clinical_gate_catalog_v1.json"

DISEASE_MAP = {"hgsoc": "ovarian", "crc": "colorectal", "nsclc": "lung", "breast": "breast", "melanoma": "melanoma"}
WEE1_MARKERS = ("Adavosertib", "APR-1051")


def _ak_tier1(**overrides) -> Tier1GenomicInput:
    fields = dict(
        brca_wt=True,
        tp53_mut=True,
        germline_homozygous_mans=True,
        pdl1_cps=10.0,
        pdl1_status="POSITIVE",
        folr1_ihc_status="NEGATIVE",
        folr1_ihc_pct=0.5,
        mutations=[
            {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "consequence": "frameshift_variant", "zygosity": "homozygous", "vaf": 0.92},
            {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic",
             "chrom": "17", "pos": 7675088, "ref": "C", "alt": "T", "build": "GRCh38", "vaf": 0.78},
            {"gene": "PDGFRA", "hgvs_p": "p.S755P", "consequence": "missense_variant", "classification": "VUS", "vaf": 0.42},
        ],
    )
    fields.update(overrides)
    return Tier1GenomicInput(**fields)


def _ak_request(**t1_overrides) -> TherapyFitV4Request:
    return TherapyFitV4Request(
        patient_id="STRIKE6_AK",
        cancer_type="hgsoc",
        stage="IVB",
        tier1_dna=_ak_tier1(**t1_overrides),
        tier3_kinetics=Tier3KineticsInput(
            kelim_k=0.87,
            kelim_category="unfavorable",
            bevacizumab_contraindicated_reason="PROTEINURIA_CYCLE_4",
        ),
    )


def _rank_trials(req: TherapyFitV4Request, resp, *, top_k: int = 3, country=None, location=None) -> dict:
    t2 = req.tier2_rna or Tier2TranscriptomicInput()
    t3 = req.tier3_kinetics or Tier3KineticsInput()
    p8 = getattr(resp, "patient_8d_vector", None) or {ax: 0.0 for ax in SIGNED_AXIS_ORDER}
    return rank_trials_609_signed8d(
        p8,
        top_k=top_k,
        disease=DISEASE_MAP.get(req.cancer_type, req.cancer_type),
        active_door=getattr(resp, "active_door", None),
        contraindicated_blacklist=list(resp.blacklisted_drugs or []),
        parp_falsified=bool(getattr(getattr(resp, "parp_falsification_gate", None), "falsified", False)),
        v14_subgates=compute_v14_orthogonal_subgates(req.tier1_dna, t2, t3),
        patient_country=country,
        patient_location=location,
    )


def _blacklisted_names(resp) -> set:
    names = set()
    for b in resp.blacklisted_drugs or []:
        n = b.get("drug_name") if isinstance(b, dict) else getattr(b, "drug_name", None)
        if n:
            names.add(n)
    return names


def _tier(drug) -> str | None:
    rec = getattr(drug, "statistical_receipts", None) or {}
    return rec.get("clinical_translation_tier") if isinstance(rec, dict) else None


@pytest.fixture(scope="module")
def ak():
    req = _ak_request()
    return req, score_therapy_fit_v4(req)


@pytest.fixture(scope="module")
def pan_cancer():
    T1, T2 = Tier1GenomicInput, Tier2TranscriptomicInput
    profiles = {
        "crc_BRAF_V600E": ("crc", T1(braf_mut=True, mutations=[{"gene": "BRAF", "hgvs_p": "p.V600E"}], msi_status="MSS"), T2(hobit_gnly_score=-0.75)),
        "nsclc_EGFR": ("nsclc", T1(egfr_activating_mut=True), T2(timepoint="pre_treatment")),
        "breast_BRCA1": ("breast", T1(brca1_mut=True, tp53_mut=True), T2()),
        "breast_HER2": ("breast", T1(erbb2_amp_or_mut=True), T2()),
        "melanoma_BRAF": ("melanoma", T1(braf_mut=True, mutations=[{"gene": "BRAF", "hgvs_p": "p.V600E"}]), T2()),
    }
    out = {}
    for name, (ct, t1, t2) in profiles.items():
        req = TherapyFitV4Request(patient_id=f"STRIKE6_{name}", cancer_type=ct, tier1_dna=t1, tier2_rna=t2)
        out[name] = (req, score_therapy_fit_v4(req))
    return out


# --- Strike 1: SAE cache honesty ------------------------------------------------

def test_cache_builder_never_reads_truth_class():
    src = HYDRATE_SCRIPT.read_text()
    code_lines = [ln for ln in src.splitlines() if not ln.lstrip().startswith("#")]
    code = "\n".join(code_lines)
    assert '"truth_class"' not in code and "'truth_class'" not in code
    assert not re.search(r"truth\s*==\s*['\"]pathogenic", code)
    assert not re.search(r"\[['\"]truth['\"]\]|\.get\(['\"]truth['\"]", code)


def test_atm_nonsense_beats_benign_control_on_protocol_normalized_scale():
    loci = json.loads(DOSAGE_ARTIFACT.read_text())["cached_layer26_sae_loci"]

    def peak(key):
        rec = loci[key]
        return float(rec["protocol_normalized_sae_peak"])

    r23ter, s49c = peak("chr11:108227691:C>T"), peak("chr11:108227851:A>G")
    w1279ter, h448r = peak("chr11:108284316:G>A"), peak("chr11:108250808:A>G")
    assert r23ter > s49c
    assert w1279ter > h448r


def test_brca1_c44y_offline_biophysical_dosage_above_070(monkeypatch):
    monkeypatch.setenv("EVO2_RUNTIME_ENRICH_ENABLED", "0")
    table = json.loads(DOSAGE_ARTIFACT.read_text())["biophysical_fallback_table"]
    assert float(table["BRCA1:p.C44Y"]["biophysical_dosage_d_v"]) > 0.70
    t1 = Tier1GenomicInput(
        brca1_mut=True,
        brca_wt=False,
        mutations=[{"gene": "BRCA1", "hgvs_p": "p.C44Y", "consequence": "missense_variant", "zygosity": "homozygous", "vaf": 0.9}],
    )
    _, _, weights = _extract_tier1_alterations_with_dosage(t1)
    assert weights.get("BRCA1", 0.0) > 0.70


# --- Strike 2/3: ADC gating + catalog split ------------------------------------

def _folr1_synthetic_request(pct: float, status) -> TherapyFitV4Request:
    return TherapyFitV4Request(
        patient_id="STRIKE6_FOLR1_SYNTHETIC",
        cancer_type="hgsoc",
        tier1_dna=Tier1GenomicInput(
            brca_wt=True,
            tp53_mut=True,
            folr1_ihc_status=status,
            folr1_ihc_pct=pct,
            mutations=[
                {"gene": "MBD4", "hgvs_p": "p.K431Nfs*54", "zygosity": "homozygous"},
                {"gene": "TP53", "hgvs_p": "p.R273H"},
            ],
        ),
        tier2_rna=Tier2TranscriptomicInput(z_FOLR1=2.10, z_TOP1=1.40, z_SLFN11=1.20, z_ABCB1=1.85, z_TUBB3=1.40),
        tier3_kinetics=Tier3KineticsInput(kelim_k=0.87),
    )


def test_mirvetuximab_blocked_at_folr1_ihc_15pct():
    positive = score_therapy_fit_v4(_folr1_synthetic_request(80.0, "POSITIVE"))
    assert any("Mirvetuximab" in d.drug_name for d in positive.ranked_drugs)

    for status in (None, "POSITIVE"):
        resp = score_therapy_fit_v4(_folr1_synthetic_request(15.0, status))
        assert not any("Mirvetuximab" in d.drug_name for d in resp.ranked_drugs)
        assert any("Mirvetuximab" in n for n in _blacklisted_names(resp))

    ak_resp = score_therapy_fit_v4(_ak_request(folr1_ihc_status=None, folr1_ihc_pct=15.0))
    assert not any("Mirvetuximab" in d.drug_name for d in ak_resp.ranked_drugs)


def test_sofetabart_and_raludotatug_are_separate_entries():
    catalog_text = GATE_CATALOG.read_text()
    names = set(re.findall(r'"drug_name":\s*"([^"]+)"', catalog_text))
    sofe = [n for n in names if "Sofetabart" in n]
    ralu = [n for n in names if "Raludotatug" in n]
    assert sofe and ralu
    assert not any("Sofetabart" in n and "Raludotatug" in n for n in names)

    reversion = TherapyFitV4Request(
        patient_id="STRIKE6_REVERSION",
        cancer_type="hgsoc",
        tier1_dna=Tier1GenomicInput(
            brca_wt=False, brca1_mut=True, tp53_mut=True,
            mutations=[
                {"gene": "BRCA1", "hgvs_p": "p.E23Vfs*17", "hgvs_c": "c.68_69delAG", "consequence": "frameshift_variant", "vaf": 0.84},
                {"gene": "BRCA1", "hgvs_p": "p.E23_V24delinsV", "hgvs_c": "c.70delC", "consequence": "inframe_deletion",
                 "reversion": True, "restores_reading_frame": True, "vaf": 0.34},
                {"gene": "TP53", "hgvs_p": "p.R175H", "consequence": "missense_variant", "classification": "pathogenic", "vaf": 0.80},
            ],
        ),
        tier2_rna=Tier2TranscriptomicInput(z_CHEK1=1.6, z_CDH6=2.2, z_TOP1=1.3),
    )
    ranked = [d.drug_name for d in score_therapy_fit_v4(reversion).ranked_drugs]
    assert any("Raludotatug" in n for n in ranked)
    assert not any("Sofetabart" in n and "Raludotatug" in n for n in ranked)


# --- Strike 4: Ayesha drug ordering + top-3 hygiene -----------------------------

def test_ak_ceralasertib_in_top3_above_every_wee1(ak):
    _, resp = ak
    top3 = resp.ranked_drugs[:3]
    cera = [d for d in top3 if "Ceralasertib" in d.drug_name]
    assert cera, [d.drug_name for d in top3]
    wee1 = [d for d in resp.ranked_drugs if any(m in d.drug_name for m in WEE1_MARKERS)]
    for d in wee1:
        assert cera[0].composite_score > d.composite_score, (d.drug_name, d.composite_score)


def test_no_zero_or_blacklisted_drug_in_any_top3(ak, pan_cancer):
    for req, resp in [ak, *pan_cancer.values()]:
        black = _blacklisted_names(resp)
        for d in resp.ranked_drugs[:3]:
            assert (d.composite_score or 0.0) > 0.0, (req.patient_id, d.drug_name)
            assert d.drug_name not in black, (req.patient_id, d.drug_name)


def test_on_label_fda_tier_on_standard_of_care(ak, pan_cancer):
    expectations = [
        (ak[1], "Gemcitabine + Carboplatin"),
        (pan_cancer["breast_BRCA1"][1], "Olaparib"),
        (pan_cancer["nsclc_EGFR"][1], "Osimertinib"),
        (pan_cancer["breast_HER2"][1], "T-DXd"),
        (pan_cancer["melanoma_BRAF"][1], "Dabrafenib + Trametinib"),
    ]
    for resp, needle in expectations:
        hits = [d for d in resp.ranked_drugs if needle in d.drug_name]
        assert hits, needle
        assert _tier(hits[0]) == "ON_LABEL_FDA", (needle, _tier(hits[0]))


# --- Strike 5: trial geography + disease/door gates -----------------------------

def test_ak_us_nyc_top3_has_no_china_only_trials(ak):
    req, resp = ak
    trials = _rank_trials(req, resp, top_k=3, country="United States", location="NYC Metro, NY")
    ranked = trials.get("ranked") or []
    assert ranked
    for t in ranked:
        countries = t.get("countries") or []
        assert "United States" in countries, (t.get("nct_id"), countries)
        assert t.get("nct_id") != "NCT06666270"

    international = trials.get("international_only_trials") or []
    assert international
    ranked_ids = {t.get("nct_id") for t in ranked}
    for t in international:
        assert t.get("nct_id") not in ranked_ids
        assert "United States" not in (t.get("countries") or [])


def test_breast_brca1_excludes_ovarian_nct06856499(pan_cancer):
    req, resp = pan_cancer["breast_BRCA1"]
    ids = [t.get("nct_id") for t in (_rank_trials(req, resp, top_k=10).get("ranked") or [])]
    assert "NCT06856499" not in ids


def test_crc_braf_v600e_d1_zero_has_no_parg_trial(pan_cancer):
    req, resp = pan_cancer["crc_BRAF_V600E"]
    ranked = _rank_trials(req, resp, top_k=3).get("ranked") or []
    for t in ranked:
        assert t.get("nct_id") != "NCT06395519"
        assert "PARG" not in (t.get("title") or "").upper()
