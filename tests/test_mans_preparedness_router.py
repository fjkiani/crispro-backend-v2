"""MANS preparedness receipt endpoint — manifest fail-closed."""
from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.mans_preparedness import router as mans_router
from api.services import mans_preparedness_receipts as receipts

MANS_DIR = Path(__file__).resolve().parents[1] / "api" / "resources" / "receipts" / "mans"
PEDIATRIC = {
    "NCT04726241",
    "NCT07012044",
    "NCT05849662",
    "NCT06177067",
    "NCT07566377",
    "NCT04644016",
    "NCT06247787",
}
PROCEDURE_SNIPPETS = (
    "Biospecimen Collection",
    "Bone Marrow Aspiration",
    "Echocardiogram",
)


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(mans_router)
    return TestClient(app)


def test_mans_preparedness_200_and_counts() -> None:
    r = _client().get("/api/v1/patients/ak-test/mans-preparedness")
    assert r.status_code == 200
    body = r.json()
    assert "manifest_sha256" in body and body["manifest_sha256"]
    trials = body["nyc_adult_trials"]["trials"]
    assert len(trials) == 49
    assert body["nyc_adult_trials"]["adult_trial_count"] == 49
    counts = body["nyc_adult_trials"]["counts"]
    for facet in ("fork_bucket", "disease_line", "prior_malignancy_tier", "t_mn_status"):
        assert sum(counts[facet].values()) == 49
    assert not (PEDIATRIC & {t["nct_id"] for t in trials})
    for t in trials:
        for drug in t.get("clean_drugs") or []:
            for bad in PROCEDURE_SNIPPETS:
                assert bad.lower() not in drug.lower()
    guard = body["beataml_priming"]["scope_guardrails"]
    assert guard["clinical_hma_ven_os_validated"] is False
    assert len(body["world_mbd4_aml_dossier"]["paywalled_pmids"]) == 4
    tcga = body["tcga_mbd4"]
    assert tcga["entrez_gene_id"] == 8930
    assert tcga["hugo_symbol"] == "MBD4"
    assert tcga["hugo_symbol"] != "MAGEB4"
    rna = tcga["mbd4_rna_nmd_drop"]
    assert isinstance(rna, str)
    assert "MEASURABLE" in rna
    metrics = tcga["mbd4_rna_nmd_drop_metrics"]
    assert isinstance(metrics, dict)
    assert metrics["zero_rna_artifact"] is False
    assert metrics["status"] == "MEASURABLE"
    assert float(metrics["rsem_all_min"]) > 0
    assert int(metrics["rsem_n_zero"]) == 0
    raw = (MANS_DIR / "tcga_pancan2018_mbd4_receipt.json").read_text(encoding="utf-8")
    assert "NOT_MEASURABLE - raw rna_seq_v2_mrna values for MBD4 are 0" not in raw
    assert '"hugo_symbol": "MAGEB4"' not in raw
    assert '"entrez_gene_id": 4115' not in raw
    # Existing live keys stay present and typed; beataml_v2 is additive only.
    assert isinstance(body["beataml_priming"], dict)
    assert isinstance(body["tcga_mbd4"], dict)
    assert isinstance(body["world_mbd4_aml_dossier"], dict)
    assert isinstance(body["cooper2026_variants"], list)
    assert isinstance(body["nyc_adult_trials"], dict)
    beataml_v2 = body["beataml_v2"]
    assert isinstance(beataml_v2, dict)
    assert beataml_v2["lane1c_closeout"]["clinical_hma_ven_os_validated"] is False
    tmn = beataml_v2["task2"]["tmn_partition"]
    assert tmn["n_all"] == 108
    assert tmn["n_tp53wt"] + tmn["n_tp53mut"] == 108
    assert len(beataml_v2["task2"]["screen_B_low_vs_high_priming"]["tp53_conflicts"]) == 9


def test_lane1c_blocklist_and_live_tcga_receipt_untouched() -> None:
    assert not (MANS_DIR / "priming_subgroup_ven.csv").exists()
    assert not (MANS_DIR / "hsct_sensitivity_landmark_bounds.csv").exists()
    assert not (MANS_DIR / "beataml_tp53_dnmt3a_variants_for_evo2.csv").exists()
    assert not (MANS_DIR / "beataml_tp53_dnmt3a_grch38_verified (1).csv").exists()
    tcga_path = MANS_DIR / "tcga_pancan2018_mbd4_receipt.json"
    got = hashlib.sha256(tcga_path.read_bytes()).hexdigest()
    assert got == "f60bf316815d761a5071da58c319a81964ad732a76c2735c22ffde5f635a51ef"
    body = _client().get("/api/v1/patients/ak-test/mans-preparedness").json()
    tcga = body["tcga_mbd4"]
    assert tcga["entrez_gene_id"] == 8930
    assert tcga["hugo_symbol"] == "MBD4"
    assert isinstance(tcga["mbd4_rna_nmd_drop"], str)
    # Historical beataml_v2 note cites 0d395f48 / MAGEB4; live receipt is newer
    # and must stay served rather than quarantined.
    historical = body["beataml_v2"]["task3"]["v1_tcga_contamination_audit"]
    assert historical["live_receipt_contaminated_WITH_MAGEB4"] is True
    assert "0d395f48" in historical["live_receipt"]
    assert body["tcga_mbd4"]["entrez_gene_id"] == 8930
    assert got == "f60bf316815d761a5071da58c319a81964ad732a76c2735c22ffde5f635a51ef"


def test_mans_preparedness_503_on_tamper(monkeypatch, tmp_path: Path) -> None:
    manifest = MANS_DIR / "MANIFEST.sha256"
    original = manifest.read_text(encoding="utf-8")
    try:
        manifest.write_text("deadbeef  ./nyc_adult_heme_trials_clean.json\n", encoding="utf-8")
        r = _client().get("/api/v1/patients/ak-test/mans-preparedness")
        assert r.status_code == 503
        assert r.json()["detail"]["error"] == "RECEIPT_INTEGRITY_ERROR"
    finally:
        manifest.write_text(original, encoding="utf-8")
        # restore manifest covering all files
        lines = []
        for path in sorted(MANS_DIR.iterdir(), key=lambda p: p.name):
            if path.is_file() and path.name != "MANIFEST.sha256":
                h = hashlib.sha256(path.read_bytes()).hexdigest()
                lines.append(f"{h}  ./{path.name}")
        manifest.write_text("\n".join(lines) + "\n", encoding="utf-8")