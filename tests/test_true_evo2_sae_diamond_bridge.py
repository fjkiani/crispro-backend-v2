"""
End-to-End Verification Suite: True Evo2 7B Goodfire 32K SAE <-> Diamond-9 Bridge
Covers Strikes 1-4 + Focal Pooling, Reference-Subtracted Delta, Biomarker Summary, and Multi-Variant Live Modal Proof:
  1. src/services/sae_service/main.py AST & PyTorch execution of BatchTopKTiedSAE + compute_sae_feature_readouts
  2. normalize_sae_feature_payload() + detect_diamond_features() across all 9 Diamond features and payload formats
  3. /api/sae/biomarker_summary returning HTTP 200 with all 9 Diamond features and Goodfire provenance
  4. Evo2SAEExtractor_RUO.run() + ResistanceProphetService.predict_resistance(..., mode="ruo") + resistance_gate wiring
  5. Real cached Modal SAE responses + Live Modal SAE endpoint probe across MBD4, TP53 R273H, TP53 R175H, and BRCA1
"""
from __future__ import annotations

import ast
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest
import torch

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.append(str(REPO_ROOT))

from api.routers.ayesha_therapy_fit import _compute_resistance_gate
from api.routers.sae import (
    DEFAULT_SAE_SERVICE_URL as ROUTER_DEFAULT_URL,
    get_biomarker_summary,
)
from api.services.ayesha_fit.bundle_resistance_gate import compute_resistance_gate
from api.services.resistance_prophet.constants import (
    DIAMOND_SAE_FEATURES,
    NATURE_2026_SAE_FEATURES,
)
from api.services.resistance_prophet.signals.ovarian import detect_diamond_features
from api.services.resistance_prophet_service import (
    Evo2SAEExtractor_RUO,
    ResistanceProphetService,
)
from api.services.sae_model_service import (
    DEFAULT_SAE_SERVICE_URL,
    DIAMOND_SAE_INDICES,
    NATURE_2026_SAE_INDICES,
    SAEModelService,
    normalize_sae_feature_payload,
)
SAE_MODAL_MAIN = REPO_ROOT / "src" / "services" / "sae_service" / "main.py"
import importlib.util as _ilu
_sae_spec = _ilu.spec_from_file_location("sae_modal_main_root", str(SAE_MODAL_MAIN))
assert _sae_spec is not None and _sae_spec.loader is not None
_sae_mod = _ilu.module_from_spec(_sae_spec)
_sae_spec.loader.exec_module(_sae_mod)
BatchTopKTiedSAE = _sae_mod.BatchTopKTiedSAE
compute_sae_feature_readouts = _sae_mod.compute_sae_feature_readouts
infer_coding_strand = _sae_mod.infer_coding_strand
reverse_complement = _sae_mod.reverse_complement
CACHE_DIR = BACKEND_ROOT / "scripts" / "validation" / "out" / "ov_platinum_sae_extract_v2" / "cache"

EXPECTED_DIAMOND_9 = [27607, 26220, 16337, 12893, 6020, 22868, 1407, 31362, 9738]
EXPECTED_NATURE_8 = [24278, 15680, 1050, 25666, 28339, 28741, 22326, 9449]
EXPECTED_MODAL_URL = (
    "https://crispro-test--sae-service-saeservice-api.us-east.modal.run"
)
EXPECTED_SAE_FALLBACK_URL = "https://fjkiani--sae-service-saeservice-api.us-east.modal.run"


def test_strike1_sae_service_ast_and_pytorch_focal_delta_execution():
    """
    Verify src/services/sae_service/main.py:
    - Defines DIAMOND_SAE_INDICES with all 9 validated feature indices
    - Bans random-init fallback with RuntimeError("FATAL: Goodfire/Evo-2-Layer-26-Mixed weights not loaded — random-init SAE forbidden")
    - Executes BatchTopKTiedSAE and compute_sae_feature_readouts() in PyTorch to verify focal (±64bp) pooling
      and reference-subtracted variant delta prevent 8,192-bp background dilution.
    """
    assert SAE_MODAL_MAIN.is_file(), f"Missing {SAE_MODAL_MAIN}"
    source = SAE_MODAL_MAIN.read_text()
    tree = ast.parse(source)

    found_indices = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "DIAMOND_SAE_INDICES":
                    found_indices = ast.literal_eval(node.value)
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and node.target.id == "DIAMOND_SAE_INDICES":
                found_indices = ast.literal_eval(node.value)

    assert found_indices == EXPECTED_DIAMOND_9, (
        f"Expected DIAMOND_SAE_INDICES={EXPECTED_DIAMOND_9}, got {found_indices}"
    )

    fatal_msg = "FATAL: Goodfire/Evo-2-Layer-26-Mixed weights not loaded — random-init SAE forbidden"
    assert fatal_msg in source, "Missing fatal RuntimeError when Goodfire weights are not loaded"
    assert "Will initialize with random weights" not in source
    assert "Using randomly initialized SAE" not in source
    assert "(random init)" not in source

    # Execute BatchTopKTiedSAE and compute_sae_feature_readouts directly in PyTorch
    torch.manual_seed(42)
    sae = BatchTopKTiedSAE(
        d_in=4096,
        d_hidden=32768,
        k=64,
        device="cpu",
        dtype=torch.float32,
    )
    # Construct synthetic 256-bp window where variant site (idx=128) strongly activates feature 27607
    ref_acts = torch.zeros((1, 256, 4096), dtype=torch.float32)
    alt_acts = torch.zeros((1, 256, 4096), dtype=torch.float32)
    with torch.no_grad():
        # Align alt_acts at center [120:136] with encoder column 27607
        w_col = sae.W[:, 27607].detach().clone()
        alt_acts[0, 120:136, :] = w_col * 50.0

    readout = compute_sae_feature_readouts(
        sae_model=sae,
        activations_tensor=alt_acts,
        ref_activations_tensor=ref_acts,
        variant_center_idx=128,
        d_in_detected=4096,
        model_id="evo2_7b_base",
        sae_repo="Goodfire/Evo-2-Layer-26-Mixed",
        weights_verified=True,
        sae_layer="blocks.26",
    )

    assert readout["weights_verified"] is True
    assert readout["sae_repo"] == "Goodfire/Evo-2-Layer-26-Mixed"
    assert readout["evo_model_id"] == "evo2_7b_base"
    assert readout["sae_layer"] == "blocks.26"
    assert set(readout["diamond_features"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
    assert set(readout["diamond_features_focal"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
    assert set(readout["diamond_features_delta"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
    assert set(readout["diamond_features_pre_topk"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
    assert set(readout["diamond_features_post_topk"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}

    # Focal activation around center (idx=128 ± 64) must be strictly greater than full-window average
    assert readout["diamond_features_focal"]["27607"] > readout["diamond_features_pre_topk"]["27607"] > 0.0
    assert readout["diamond_features_delta"]["27607"] == pytest.approx(
        readout["diamond_features_focal"]["27607"] - readout["diamond_features_ref_focal"]["27607"],
        abs=1e-6,
    )
    assert readout["diamond_features"]["27607"] >= readout["diamond_features_focal"]["27607"]
    assert set(readout["nature_features"].keys()) == {str(i) for i in EXPECTED_NATURE_8}
    assert set(readout["nature_features_downstream_100bp_delta"].keys()) == {str(i) for i in EXPECTED_NATURE_8}
    assert set(readout["diamond_features_downstream_100bp_delta"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
    assert len(readout["top_delta_features"]) == 20
    assert readout["top_delta_features"][0]["index"] == 27607
    assert infer_coding_strand("3", 129430456, gene="MBD4") == -1
    assert infer_coding_strand("17", 7673802, gene="TP53") == -1
    assert infer_coding_strand("4", 54280422, gene="PDGFRA") == 1
    assert reverse_complement("ACGT") == "ACGT"
    assert reverse_complement("AACG") == "CGTT"


def test_strike2_urls_and_evo2_7b_base_defaults():
    """
    Verify Modal URL and evo2_7b_base defaults in sae.py, sae_model_service.py, and validation scripts.
    """
    assert DEFAULT_SAE_SERVICE_URL == EXPECTED_MODAL_URL
    assert ROUTER_DEFAULT_URL == EXPECTED_MODAL_URL

    svc = SAEModelService()
    assert svc.configured is True
    assert svc.service_url == EXPECTED_MODAL_URL
    from api.services.sae_model_service import resolve_sae_candidate_urls

    urls = resolve_sae_candidate_urls()
    assert urls[0] == EXPECTED_MODAL_URL
    assert EXPECTED_SAE_FALLBACK_URL in urls

    import inspect
    sig = inspect.signature(svc.extract_features_from_variant)
    assert sig.parameters["model_id"].default == "evo2_7b_base"

    script1 = (BACKEND_ROOT / "sae_validation" / "scripts" / "extract_ov_platinum_sae.py").read_text()
    script2 = (BACKEND_ROOT / "sae_validation" / "scripts" / "extract_true_sae_cohort_from_cbioportal.py").read_text()
    assert 'default="evo2_7b_base"' in script1
    assert 'default="evo2_7b_base"' in script2


def test_resolve_sae_candidate_urls_skips_legacy_disabled_workspace(monkeypatch):
    """Legacy crispro-- env must not block fallback to crispro-test candidates."""
    legacy = "https://crispro--sae-service-saeservice-api.us-east.modal.run"
    monkeypatch.setenv("SAE_SERVICE_URL", legacy)
    from api.services import sae_model_service as sms

    monkeypatch.setattr(sms, "SAE_SERVICE_URL", sms.normalize_sae_service_url(legacy))
    urls = sms.resolve_sae_candidate_urls()
    assert legacy not in urls
    assert urls[0] == EXPECTED_MODAL_URL
    assert sms.normalize_sae_service_url(legacy) == EXPECTED_MODAL_URL


@pytest.mark.asyncio
async def test_strike2_normalize_and_detect_all_9_diamond_features():
    """
    Test normalize_sae_feature_payload() and detect_diamond_features() across all 9 Diamond features:
      a) Modal top_features list format
      b) Modal diamond_features / diamond_features_focal / diamond_features_delta dict format
      c) Combined features dict format & [{"id": ..., "activation": ...}] format
      d) Direct flat mapping {"27607": 0.72, ...}
    """
    assert DIAMOND_SAE_INDICES == EXPECTED_DIAMOND_9
    assert set(DIAMOND_SAE_FEATURES.keys()) == {str(idx) for idx in EXPECTED_DIAMOND_9}

    # Format A: Modal top_features list with all 9 Diamond features active (>0.1)
    modal_top_features_payload = {
        "top_features": [
            {"index": idx, "value": round(0.25 + 0.05 * i, 3)}
            for i, idx in enumerate(EXPECTED_DIAMOND_9)
        ],
        "layer": "blocks.26",
        "provenance": {"model": "Goodfire/Evo-2-Layer-26-Mixed (trained weights)"},
    }
    norm_a = normalize_sae_feature_payload(modal_top_features_payload)
    assert norm_a["weights_verified"] is True
    assert set(norm_a["diamond_features"].keys()) == {str(idx) for idx in EXPECTED_DIAMOND_9}
    for idx in EXPECTED_DIAMOND_9:
        assert norm_a["features"][str(idx)] > 0.1
        assert norm_a["diamond_features"][str(idx)] == norm_a["features"][str(idx)]

    sig_a = await detect_diamond_features(modal_top_features_payload)
    assert sig_a.detected is True
    active_indices_a = {int(f["index"]) for f in sig_a.provenance["active_features"]}
    assert active_indices_a == set(EXPECTED_DIAMOND_9)

    # Format B: Modal diamond_features_focal & diamond_features_delta dict format
    modal_diamond_dict_payload = {
        "diamond_features": {str(idx): 0.65 for idx in EXPECTED_DIAMOND_9},
        "diamond_features_focal": {str(idx): 0.65 for idx in EXPECTED_DIAMOND_9},
        "diamond_features_delta": {str(idx): 0.12 for idx in EXPECTED_DIAMOND_9},
        "top_features": [{"index": 32710, "value": 7.45}],
        "weights_verified": True,
    }
    norm_b = normalize_sae_feature_payload(modal_diamond_dict_payload)
    assert norm_b["features"]["32710"] == 7.45
    assert norm_b["diamond_features_focal"]["27607"] == 0.65
    assert norm_b["diamond_features_delta"]["27607"] == 0.12
    for idx in EXPECTED_DIAMOND_9:
        assert norm_b["features"][str(idx)] == 0.65
    sig_b = await detect_diamond_features(modal_diamond_dict_payload)
    assert sig_b.detected is True
    assert len(sig_b.provenance["active_features"]) == 9

    # Format C: features list with {"id": ..., "activation": ...}
    alt_list_payload = {
        "features": [{"id": str(idx), "activation": 0.55} for idx in EXPECTED_DIAMOND_9]
    }
    sig_c = await detect_diamond_features(alt_list_payload)
    assert sig_c.detected is True
    assert len(sig_c.provenance["active_features"]) == 9

    # Format D: Direct flat mapping
    flat_payload = {str(idx): 0.80 for idx in EXPECTED_DIAMOND_9}
    sig_d = await detect_diamond_features(flat_payload)
    assert sig_d.detected is True
    assert len(sig_d.provenance["active_features"]) == 9

    # Format E: WT identity control with high background reference activation (>0.1)
    # but exact zero delta (|delta| == 0.0) -> WT-protection gate MUST block false trigger
    wt_zero_delta_payload = {
        "diamond_features": {str(idx): 0.45 for idx in EXPECTED_DIAMOND_9},
        "diamond_features_focal": {str(idx): 0.45 for idx in EXPECTED_DIAMOND_9},
        "diamond_features_abs_delta": {str(idx): 0.0 for idx in EXPECTED_DIAMOND_9},
        "diamond_features_peak_delta": {str(idx): 0.0 for idx in EXPECTED_DIAMOND_9},
        "diamond_features_downstream_100bp_abs_delta": {str(idx): 0.0 for idx in EXPECTED_DIAMOND_9},
        "nature_features": {str(idx): 0.85 for idx in EXPECTED_NATURE_8},
        "nature_features_abs_delta": {str(idx): 0.0 for idx in EXPECTED_NATURE_8},
        "nature_features_downstream_100bp_abs_delta": {str(idx): 0.0 for idx in EXPECTED_NATURE_8},
        "weights_verified": True,
    }
    sig_wt = await detect_diamond_features(wt_zero_delta_payload)
    assert sig_wt.detected is False
    assert len(sig_wt.provenance["active_features"]) == 0
    assert len(sig_wt.provenance["active_nature_2026_features"]) == 0
    assert sig_wt.provenance["delta_perturbation_gated"] is True


@pytest.mark.asyncio
async def test_strike3_biomarker_summary_returns_http_200_with_all_9_diamonds():
    """
    Verify /api/sae/biomarker_summary returns all 9 validated Diamond features,
    all 8 Nature 2026 features, effect sizes (cohens_d), p-values, mechanisms, and Goodfire provenance without 404.
    """
    with patch("api.routers.sae.get_feature_flags", return_value={"enable_true_sae": True}):
        summary = await get_biomarker_summary()

    assert isinstance(summary, dict)
    assert summary.get("weights_verified") is True
    assert summary.get("sae_repo") == "Goodfire/Evo-2-Layer-26-Mixed"
    assert summary.get("evo_model_id") == "evo2_7b_base"
    assert summary.get("nature_2026_feature_indices") == EXPECTED_NATURE_8
    assert len(summary.get("nature_2026_features") or []) == 8
    top_features = summary.get("top_features") or []
    assert len(top_features) == 9
    returned_indices = [int(f["feature_index"]) for f in top_features]
    assert set(returned_indices) == set(EXPECTED_DIAMOND_9)
    for feat in top_features:
        assert feat["cohens_d"] > 0.5
        assert 0.0 < feat["p_value"] < 0.05
        assert feat["mechanism"]


@pytest.mark.asyncio
async def test_strike3_evo2_sae_extractor_ruo_and_prophet_integration():
    """
    Test Evo2SAEExtractor_RUO.run() and ResistanceProphetService.predict_resistance(..., mode="ruo"):
    - Calls SAEModelService.extract_features_from_variant with model_id="evo2_7b_base"
    - Aggregates across multiple coordinate-bearing variants (taking max activation per feature)
    - Triggers detect_diamond_features()
    - Stamps sae_mode="true_goodfire_32k_ruo"
    - Falls back cleanly with sae_mode="heuristic_fallback_only" when Modal fails or no coordinates exist
    """
    mock_resp_var1 = normalize_sae_feature_payload({
        "top_features": [
            {"index": 27607, "value": 0.72},
            {"index": 1407, "value": 0.35},
            {"index": 32710, "value": 5.10},
        ],
        "layer": "blocks.26",
        "provenance": {"model": "Goodfire/Evo-2-Layer-26-Mixed (trained weights)"},
    })
    mock_resp_var2 = normalize_sae_feature_payload({
        "top_features": [
            {"index": 26220, "value": 0.81},
            {"index": 1407, "value": 0.68},  # higher than var1 -> max aggregation should pick 0.68
        ],
        "layer": "blocks.26",
        "provenance": {"model": "Goodfire/Evo-2-Layer-26-Mixed (trained weights)"},
    })

    variants = [
        {"gene": "NF1", "chrom": "chr17", "pos": 31229954, "ref": "C", "alt": "T", "build": "GRCh38"},
        {"gene": "TP53", "chrom": "17", "pos": 7675088, "ref": "C", "alt": "T", "build": "GRCh38"},
    ]

    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        side_effect=[mock_resp_var1, mock_resp_var2],
    ) as mock_extract:
        extractor = Evo2SAEExtractor_RUO()
        ruo_out = await extractor.run(mutations=variants)

        assert mock_extract.call_count == 2
        for call in mock_extract.call_args_list:
            assert call.kwargs["model_id"] == "evo2_7b_base"

        assert ruo_out["status"] == "ok"
        assert ruo_out["sae_mode"] == "true_goodfire_32k_ruo"
        assert ruo_out["diamond_features"]["27607"] == pytest.approx(0.72)
        assert ruo_out["diamond_features"]["26220"] == pytest.approx(0.81)
        assert ruo_out["diamond_features"]["1407"] == pytest.approx(0.68)
        assert ruo_out["diamond_signal"].detected is True
        assert ruo_out["provenance"]["variants_extracted_count"] == 2

    # Test full ResistanceProphetService.predict_resistance(..., mode="ruo")
    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        side_effect=[mock_resp_var1, mock_resp_var2],
    ):
        prophet = ResistanceProphetService()
        pred = await prophet.predict_resistance(
            patient_id="PT-RUO-001",
            disease_type="ovarian_cancer",
            current_sae_features={},
            baseline_sae_features={},
            treatment_history=[{"drug": "carboplatin"}],
            current_drug_class="parp_inhibitor",
            mutations=variants,
            return_object=True,
            mode="ruo",
        )
        assert pred.provenance["sae_mode"] == "true_goodfire_32k_ruo"
        assert pred.provenance["engine"] == "Evo2SAEExtractor_RUO"
        assert pred.provenance["sae_verdict_source"] == "true_goodfire_32k_nested_formula"
        assert pred.provenance["diamond_features"]["27607"] == pytest.approx(0.72)
        assert pred.provenance["diamond_features"]["26220"] == pytest.approx(0.81)
        # Mock extract has no Nature-8 |Δ| readout, so the locked aggregate is
        # unscored. The heuristic verdict must not fill that hole.
        assert pred.probability == 0.0
        assert not any(
            "True SAE Diamond Signal" in (s.rationale or "")
            for s in pred.signals_detected
        )

    # Test compute_resistance_gate / _compute_resistance_gate auto-upgrade on coordinate variants
    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        return_value=mock_resp_var1,
    ):
        gate_profile = {
            "patient_id": "AK-RUO",
            "disease": "ovarian_cancer",
            "current_drug_class": "olaparib",
            "somatic_mutations": [variants[0]],
            "sae_features": {"expression": {"MFAP4": 0.0}},
        }
        gate_res1 = await compute_resistance_gate(gate_profile)
        gate_res2 = await _compute_resistance_gate(gate_profile)
        assert gate_res1["status"] == "EVALUATED"
        assert gate_res1["sae_mode"] == "true_goodfire_32k_ruo"
        assert gate_res2["status"] == "EVALUATED"
        assert gate_res2["sae_mode"] == "true_goodfire_32k_ruo"

    # Test fallback when Modal raises an error -> sae_mode="heuristic_fallback_only"
    with patch.object(
        SAEModelService,
        "extract_features_from_variant",
        new_callable=AsyncMock,
        side_effect=RuntimeError("Modal service unreachable"),
    ):
        prophet = ResistanceProphetService()
        pred_fb = await prophet.predict_resistance(
            patient_id="PT-RUO-FB",
            disease_type="ovarian_cancer",
            current_sae_features={"features": {"27607": 0.72}},
            baseline_sae_features={},
            treatment_history=[],
            current_drug_class="parp_inhibitor",
            mutations=variants,
            return_object=True,
            mode="ruo",
        )
        assert pred_fb.provenance["sae_mode"] == "heuristic_fallback_only"
        assert "Modal service unreachable" in pred_fb.provenance.get("fallback_reason", "")


@pytest.mark.asyncio
async def test_strike4_real_cached_modal_responses_through_diamond_bridge():
    """
    Inspect real cached Modal responses from scripts/validation/out/ov_platinum_sae_extract_v2/cache/
    through normalize_sae_feature_payload() -> detect_diamond_features().
    """
    if not CACHE_DIR.is_dir():
        pytest.skip(f"Cache directory not present: {CACHE_DIR}")

    # 1. Cached file without Diamond features in top-64 (001028f980cdc0cb.json)
    f_non_diamond = CACHE_DIR / "001028f980cdc0cb.json"
    if f_non_diamond.is_file():
        raw_0 = json.loads(f_non_diamond.read_text())
        norm_0 = normalize_sae_feature_payload(raw_0)
        assert len(norm_0["top_features"]) == 64
        assert set(norm_0["diamond_features"].keys()) == {str(idx) for idx in EXPECTED_DIAMOND_9}
        sig_0 = await detect_diamond_features(raw_0)
        assert sig_0.detected is False
        assert sig_0.rationale == "No Diamond SAE features detected."

    # 2. Cached files WITH real active Diamond features in top-64
    for fname, expected_active in [
        ("00ba43c853631a4f.json", {"26220"}),
        ("010c02e75f62cb1b.json", {"1407", "27607"}),
        ("015576b4369574d9.json", {"1407", "12893"}),
    ]:
        fpath = CACHE_DIR / fname
        if fpath.is_file():
            raw_cached = json.loads(fpath.read_text())
            norm_cached = normalize_sae_feature_payload(raw_cached)
            sig_cached = await detect_diamond_features(raw_cached)
            assert sig_cached.detected is True, f"Expected Diamond detection on real cache {fname}"
            found_active = {str(item["index"]) for item in sig_cached.provenance["active_features"]}
            assert expected_active.issubset(found_active), (
                f"Expected {expected_active} in active_features for {fname}, got {found_active}"
            )
            for idx_str in expected_active:
                assert norm_cached["diamond_features"][idx_str] > 0.1


@pytest.mark.asyncio
async def test_strike4_disk_mode_sae_multi_variant_request_dependence():
    """
    Offline disk-mode contract: distinct cached Modal SAE JSON payloads must stay
    request-dependent across MBD4 / TP53 R273H / TP53 R175H / BRCA1 without any
    live HTTP to Modal. Use --live-modal for the network probe.
    """
    cache_files = [
        ("MBD4_c1293delA", CACHE_DIR / "00ba43c853631a4f.json"),
        ("TP53_R273H", CACHE_DIR / "010c02e75f62cb1b.json"),
        ("TP53_R175H", CACHE_DIR / "015576b4369574d9.json"),
    ]
    present = [(label, p) for label, p in cache_files if p.is_file()]
    if len(present) < 2:
        pytest.skip(f"Need ≥2 SAE cache JSONs under {CACHE_DIR} for disk-mode")

    vectors = {}
    for label, path in present:
        raw = json.loads(path.read_text())
        norm = normalize_sae_feature_payload(raw)
        assert set(norm["diamond_features"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
        vectors[label] = [norm["diamond_features"][str(i)] for i in EXPECTED_DIAMOND_9]
        print(f"[DISK-MODE] {label} diamond_features={norm['diamond_features']}")

    labels = list(vectors.keys())
    assert vectors[labels[0]] != vectors[labels[1]], "disk-mode SAE vectors must be request-dependent"


@pytest.mark.asyncio
@pytest.mark.live_modal
async def test_strike4_live_modal_sae_multi_variant_request_dependence():
    """
    Hit the live Modal SAE service https://fjkiani--sae-service-saeservice-api.us-east.modal.run/extract_features
    across 4 distinct oncology variants (MBD4 c.1293delA, TP53 R273H, TP53 R175H, BRCA1 LOF)
    and verify:
      - HTTP 200 with weights_verified=True, sae_repo="Goodfire/Evo-2-Layer-26-Mixed", evo_model_id="evo2_7b_base"
      - Explicit focal, delta, pre_topk, and post_topk Diamond-9 readouts
      - Request-dependence (non-constant activations across distinct genomic variants)
      - Full unmocked ResistanceProphetService.predict_resistance(..., mode="ruo") execution

    Opt-in only: pytest -m live_modal --live-modal
    """
    variants = [
        {"label": "MBD4_c1293delA", "chrom": "3", "pos": 129430456, "ref": "GA", "alt": "G", "model_id": "evo2_7b_base", "assembly": "GRCh38", "window": 8192},
        {"label": "TP53_R273H", "chrom": "17", "pos": 7673802, "ref": "C", "alt": "T", "model_id": "evo2_7b_base", "assembly": "GRCh38", "window": 8192},
        {"label": "TP53_R175H", "chrom": "17", "pos": 7675088, "ref": "C", "alt": "T", "model_id": "evo2_7b_base", "assembly": "GRCh38", "window": 8192},
        {"label": "BRCA1_LOF", "chrom": "17", "pos": 43094464, "ref": "T", "alt": "C", "model_id": "evo2_7b_base", "assembly": "GRCh38", "window": 8192},
    ]

    responses: Dict[str, Dict[str, Any]] = {}
    async with httpx.AsyncClient(timeout=150.0, follow_redirects=True) as client:
        for v in variants:
            payload = {k: val for k, val in v.items() if k != "label"}
            t0 = time.time()
            resp = await client.post(f"{EXPECTED_MODAL_URL}/extract_features", json=payload)
            dt = time.time() - t0
            assert resp.status_code == 200, f"{v['label']} failed HTTP {resp.status_code}: {resp.text[:300]}"
            norm = normalize_sae_feature_payload(resp.json())
            assert norm.get("weights_verified") is True
            assert norm.get("sae_repo") == "Goodfire/Evo-2-Layer-26-Mixed"
            assert norm.get("evo_model_id") == "evo2_7b_base"
            assert set(norm["diamond_features"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
            assert set(norm["diamond_features_focal"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
            assert set(norm["diamond_features_delta"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
            assert set(norm["diamond_features_pre_topk"].keys()) == {str(i) for i in EXPECTED_DIAMOND_9}
            responses[v["label"]] = norm
            print(f"\n[LIVE MODAL] {v['label']} ({dt:.2f}s) -> diamond_features={norm['diamond_features']}")

    # Prove request-dependence: feature vectors across MBD4, TP53_R273H, TP53_R175H, BRCA1 are distinct
    vec_mbd4 = [responses["MBD4_c1293delA"]["diamond_features"][str(i)] for i in EXPECTED_DIAMOND_9]
    vec_r273h = [responses["TP53_R273H"]["diamond_features"][str(i)] for i in EXPECTED_DIAMOND_9]
    vec_r175h = [responses["TP53_R175H"]["diamond_features"][str(i)] for i in EXPECTED_DIAMOND_9]
    vec_brca1 = [responses["BRCA1_LOF"]["diamond_features"][str(i)] for i in EXPECTED_DIAMOND_9]

    assert vec_mbd4 != vec_r273h
    assert vec_r273h != vec_r175h
    assert vec_r175h != vec_brca1
    assert vec_mbd4 != vec_brca1

    # Also verify full unmocked ResistanceProphetService.predict_resistance(..., mode="ruo") live against Modal
    prophet = ResistanceProphetService()
    live_pred = await prophet.predict_resistance(
        patient_id="AK-LIVE-MODAL",
        disease_type="ovarian_cancer",
        current_sae_features={},
        baseline_sae_features={},
        treatment_history=[{"drug": "carboplatin"}],
        current_drug_class="parp_inhibitor",
        mutations=[
            {"gene": "MBD4", "chrom": "3", "pos": 129430456, "ref": "GA", "alt": "G", "build": "GRCh38"},
            {"gene": "TP53", "chrom": "17", "pos": 7675088, "ref": "C", "alt": "T", "build": "GRCh38"},
        ],
        return_object=True,
        mode="ruo",
    )
    assert live_pred.provenance["sae_mode"] == "true_goodfire_32k_ruo"
    assert live_pred.provenance["engine"] == "Evo2SAEExtractor_RUO"
    assert live_pred.provenance["diamond_features"]["1407"] > 0.40
    assert live_pred.provenance["diamond_features"]["22868"] > 0.30
