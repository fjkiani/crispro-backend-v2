#!/usr/bin/env python3
"""
W1 runtime trace: prove which patient inputs causally affect the LIVE pathway->score path.
READ-ONLY: imports and calls the real production callables; writes NO tracked files.
Isolates the P (pathway) component by feeding a controlled primary seq_score so results
are not confounded by the offline Evo2 fallback (api_base 127.0.0.1:8000 not live here).
"""
import sys, os, json, asyncio, csv
sys.path.insert(0, '.')
from api.services.efficacy_orchestrator.helpers.sequence_scorer import score_sequences_and_pathways
from api.services.pathway import get_pathway_weights_for_drug

# --- Real production formula, lifted verbatim from drug_scorer.score_drug (P + final lob) ---
def path_pct_from(pathway_scores, drug_weights):
    s_path = sum(pathway_scores.get(p, 0.0) * w for p, w in drug_weights.items())
    return (min(1.0, max(0.0, s_path / 0.005)) if s_path > 0 else 0.0), s_path

# Drugs to probe: one representative per MoA axis + the class-name/atezo edge cases
PROBE_DRUGS = [
    ("olaparib", "PARP"), ("carboplatin", "platinum"), ("ceralasertib", "ATR"),
    ("adavosertib", "WEE1"), ("pembrolizumab", "PD-1"), ("nivolumab", "PD-1"),
    ("atezolizumab", "PD-L1"), ("PD-1 inhibitor", "IO-classname"),
    ("bevacizumab", "VEGF-ab"), ("trastuzumab", "HER2-ab"),
    ("MEK inhibitor", "MAPK"), ("BRAF inhibitor", "MAPK"),
]

# Single-biomarker tumor_context probes: isolate each input's causal effect
PROBES = {
    "baseline_empty":            {},
    "HRD_high":                  {"hrd_status": "HIGH"},
    "HRD_score_45":              {"hrd_score": 45},
    "MSI_high":                  {"msi_status": "MSI-H"},
    "dMMR":                      {"mmr_status": "dMMR"},
    "TMB_high":                  {"tmb_status": "HIGH"},
    "PDL1_CPS10_lung":           {"pd_l1_status": "positive", "pd_l1_cps": 10},  # disease set below
    "PDL1_CPS10_ovarian":        {"pd_l1_status": "positive", "pd_l1_cps": 10},
    "PDL1_neg":                  {"pd_l1_status": "negative", "pd_l1_cps": 0},
    "VEGFA_expr_high":           {"expression": {"VEGFA": 12.0}},
    "CCNE1_expr_high":           {"expression": {"CCNE1": 12.0}},
    "MSI_high_ovarian":          {"msi_status": "MSI-H", "pd_l1_status": "positive", "pd_l1_cps": 10},
}
PROBE_DISEASE = {
    "PDL1_CPS10_lung": "lung_cancer",
    "PDL1_CPS10_ovarian": "ovarian_cancer",
    "MSI_high_ovarian": "ovarian_cancer",
}

class _Req:
    def __init__(self, tc, disease): self.tumor_context = tc; self.disease = disease

class _SeqProc:
    async def score_sequences(self, request, ff): return [], {}
class _DrugScorerStub:
    def seq_score_to_dict(self, s): return s

async def main():
    dsstub = _DrugScorerStub(); spstub = _SeqProc()
    rows = []; trace = {}
    for probe, tc in PROBES.items():
        disease = PROBE_DISEASE.get(probe)
        req = _Req(tc, disease)
        seq_scores, pathway_scores, prov = await score_sequences_and_pathways(spstub, dsstub, req, {})
        # nonzero pathway keys produced by this input
        nz = {k: round(v, 6) for k, v in pathway_scores.items() if v and v > 0}
        trace[probe] = {"disease": disease, "tumor_context": tc, "pathway_scores_nonzero": nz,
                        "biomarker_gates": prov.get("biomarker_gates")}
        for drug, moa in PROBE_DRUGS:
            w = get_pathway_weights_for_drug(drug, disease=disease or "")
            pp, s_path = path_pct_from(pathway_scores, w)
            # final efficacy contribution from P alone (seq_pct=0, s_evd=0): lob_P = 0.4*path_pct
            rows.append({
                "probe": probe, "disease": disease or "", "drug": drug, "moa": moa,
                "drug_weight_keys": ";".join(w.keys()) or "(EMPTY)",
                "pathway_scores_nonzero": ";".join(f"{k}={v}" for k, v in nz.items()) or "(none)",
                "s_path": round(s_path, 6), "path_pct": round(pp, 4),
                "lob_P_contribution": round(0.4 * pp, 4),
                "input_reaches_drug": "YES" if s_path > 0 else "NO",
            })
    # write receipts (untracked scratch dir; copied to results by caller)
    os.makedirs("/mnt/results/moa_spe_audit/W1", exist_ok=True)
    with open("/mnt/results/moa_spe_audit/W1/W1_input_to_score_matrix.csv", "w", newline="") as f:
        wtr = csv.DictWriter(f, fieldnames=list(rows[0].keys())); wtr.writeheader(); wtr.writerows(rows)
    with open("/mnt/results/moa_spe_audit/W1/W1_runtime_trace_baseline.json", "w") as f:
        json.dump(trace, f, indent=2)
    # --- SILENT-DROP DETECTION ---
    print("=== SILENT INPUT DROPS (input populated a pathway key but NO probed drug reads it) ===")
    for probe, t in trace.items():
        produced = set(t["pathway_scores_nonzero"].keys())
        if not produced:
            continue
        read_by_any = set()
        for drug, moa in PROBE_DRUGS:
            w = get_pathway_weights_for_drug(drug, disease=t["disease"] or "")
            read_by_any |= (produced & set(w.keys()))
        dropped = produced - read_by_any
        if dropped:
            print(f"  {probe:22s}: produced {sorted(produced)}  ->  UNREAD keys: {sorted(dropped)}")
    print("\n=== IO drugs with EMPTY weights (score-zero regardless of biomarker) ===")
    for drug, moa in PROBE_DRUGS:
        w = get_pathway_weights_for_drug(drug, disease="lung_cancer")
        if not w:
            print(f"  {drug:22s} ({moa}) -> EMPTY weights")
    print("\nReceipts: W1_input_to_score_matrix.csv, W1_runtime_trace_baseline.json")

asyncio.run(main())
