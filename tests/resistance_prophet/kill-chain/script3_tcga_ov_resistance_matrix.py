"""
Script 3 — TCGA-OV Resistance Matrix (CDK12 / CCNE1 / TP53)
=============================================================
Source: cBioPortal REST API — no auth required
Study: ov_tcga_pan_can_atlas_2018
Genes: CDK12, CCNE1, TP53, BRCA1, BRCA2

Kill Chain rules applied:
  CDK12_LOF          → TDP_POSITIVE_ICI_PREFERRED_PARP_AMBIGUOUS
  CCNE1_AMP + TP53_MUT  → WEE1i_SENSITIVE_LETHAL
  CCNE1_AMP + TP53_WT   → WEE1i_PREDICTED_NON_RESPONDER

FIX v2: Uses POST with sampleListId for mutation/CNA fetch (cBioPortal v5 API).

Outputs:
  - tcga_ov_resistance_matrix.csv
  - resistance_rule_validation.json
"""

import requests
import json
import pandas as pd
from pathlib import Path

OUTPUT_DIR = Path(__file__).parent / "outputs"
OUTPUT_DIR.mkdir(exist_ok=True)

CBIOPORTAL_BASE = "https://www.cbioportal.org/api"
STUDY_ID        = "ov_tcga_pan_can_atlas_2018"
GENES_OF_INTEREST = ["CDK12", "CCNE1", "TP53", "BRCA1", "BRCA2"]

GENE_IDS = {
    "CDK12":  51755,
    "CCNE1":  898,
    "TP53":   7157,
    "BRCA1":  672,
    "BRCA2":  675,
}

# Reverse lookup: entrezGeneId → hugo symbol
ENTREZ_TO_HUGO = {v: k for k, v in GENE_IDS.items()}


def get_molecular_profiles(study_id: str) -> list:
    url = f"{CBIOPORTAL_BASE}/studies/{study_id}/molecular-profiles"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    profiles = r.json()
    for p in profiles:
        print(f"  Profile: {p['molecularProfileId']} ({p.get('molecularAlterationType','?')}) — {p.get('name','')}")
    return profiles


def get_sample_list_id(study_id: str) -> str:
    """Get the default 'all' sample list for the study."""
    url = f"{CBIOPORTAL_BASE}/studies/{study_id}/sample-lists"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    lists = r.json()
    # Prefer the 'all' list, fall back to first
    for sl in lists:
        if "all" in sl.get("sampleListId", "").lower():
            return sl["sampleListId"]
    return lists[0]["sampleListId"] if lists else f"{study_id}_all"


def get_all_samples(study_id: str) -> list:
    url = f"{CBIOPORTAL_BASE}/studies/{study_id}/samples"
    r = requests.get(url, params={"projection": "SUMMARY", "pageSize": 2000}, timeout=60)
    r.raise_for_status()
    return [s["sampleId"] for s in r.json()]


def _extract_gene_symbol(record: dict) -> str:
    """Extract hugo gene symbol from a cBioPortal mutation/CNA record.
    Tries multiple strategies because API response format varies."""
    # Strategy 1: top-level hugoGeneSymbol
    if "hugoGeneSymbol" in record:
        return str(record["hugoGeneSymbol"])
    # Strategy 2: nested gene dict
    gene_info = record.get("gene", {})
    if isinstance(gene_info, dict):
        if "hugoGeneSymbol" in gene_info:
            return str(gene_info["hugoGeneSymbol"])
    # Strategy 3: entrezGeneId reverse lookup
    entrez = record.get("entrezGeneId") or (gene_info.get("entrezGeneId") if isinstance(gene_info, dict) else None)
    if entrez and int(entrez) in ENTREZ_TO_HUGO:
        return ENTREZ_TO_HUGO[int(entrez)]
    return ""


def fetch_mutations_post(profile_id: str, sample_list_id: str, entrez_ids: list) -> pd.DataFrame:
    """
    cBioPortal v5 API: POST /molecular-profiles/{id}/mutations/fetch
    Must POST with sampleListId + entrezGeneIds in JSON body.
    """
    url = f"{CBIOPORTAL_BASE}/molecular-profiles/{profile_id}/mutations/fetch"
    payload = {
        "sampleListId": sample_list_id,
        "entrezGeneIds": entrez_ids,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    print(f"  POST {url}")
    r = requests.post(url, json=payload, headers=headers, timeout=60)
    if r.status_code != 200:
        print(f"  ⚠️ Mutations POST returned {r.status_code}: {r.text[:200]}")
        return pd.DataFrame()
    data = r.json()
    if not data:
        print(f"  No mutation data returned")
        return pd.DataFrame()

    # DEBUG: print first record's keys to understand structure
    print(f"  [DEBUG] First mutation record keys: {list(data[0].keys())}")
    first_gene = data[0].get("gene", "MISSING")
    print(f"  [DEBUG] First record 'gene' field: {first_gene} (type={type(first_gene).__name__})")
    print(f"  [DEBUG] First record top-level sample: {data[0].get('sampleId', 'MISSING')}")
    if 'hugoGeneSymbol' in data[0]:
        print(f"  [DEBUG] hugoGeneSymbol at top level: {data[0]['hugoGeneSymbol']}")
    if 'entrezGeneId' in data[0]:
        print(f"  [DEBUG] entrezGeneId at top level: {data[0]['entrezGeneId']}")

    rows = []
    for m in data:
        gene = _extract_gene_symbol(m)
        rows.append({
            "sample_id":          m.get("sampleId", ""),
            "patient_id":         m.get("patientId", ""),
            "gene":               gene,
            "mutation_type":      m.get("mutationType", ""),
            "protein_change":     m.get("proteinChange", ""),
            "functional_impact":  m.get("functionalImpactScore", ""),
        })
    return pd.DataFrame(rows)


def fetch_cna_post(profile_id: str, sample_list_id: str, entrez_ids: list) -> pd.DataFrame:
    """
    cBioPortal v5 API: POST /molecular-profiles/{id}/discrete-copy-number/fetch
    """
    url = f"{CBIOPORTAL_BASE}/molecular-profiles/{profile_id}/discrete-copy-number/fetch"
    payload = {
        "sampleListId": sample_list_id,
        "entrezGeneIds": entrez_ids,
    }
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    params = {"discreteCopyNumberEventType": "ALL", "projection": "DETAILED"}
    print(f"  POST {url}")
    r = requests.post(url, json=payload, headers=headers, params=params, timeout=60)
    if r.status_code != 200:
        print(f"  ⚠️ CNA POST returned {r.status_code}: {r.text[:200]}")
        return pd.DataFrame()
    data = r.json()
    if not data:
        print(f"  No CNA data returned")
        return pd.DataFrame()
    rows = []
    for c in data:
        gene_info = c.get("gene", {})
        rows.append({
            "sample_id":  c.get("sampleId", ""),
            "gene":       gene_info.get("hugoGeneSymbol", "") if isinstance(gene_info, dict) else str(gene_info),
            "cna_value":  c.get("alteration", 0),
        })
    return pd.DataFrame(rows)


def apply_kill_chain_rules(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()

    def classify(row):
        cdk12_lof  = row.get("CDK12_lof", False)
        ccne1_amp  = row.get("CCNE1_amp", False)
        tp53_mut   = row.get("TP53_mut", False)
        brca_lof   = row.get("BRCA1_lof", False) or row.get("BRCA2_lof", False)

        if cdk12_lof:
            return {
                "kill_chain_class":   "CDK12_TDP",
                "treatment_signal":   "TDP_POSITIVE_ICI_PREFERRED_PARP_AMBIGUOUS",
                "parp_direction":     "DEPRIORITIZE_PARP",
                "io_direction":       "PRIORITIZE_IO",
                "evidence_tier":      "TIER_1",
                "confidence":         0.75,
            }
        if ccne1_amp and tp53_mut:
            return {
                "kill_chain_class":   "CCNE1_AMPLIFICATION",
                "treatment_signal":   "WEE1i_SENSITIVE_LETHAL",
                "parp_direction":     "LOW_PRIORITY",
                "io_direction":       "NEUTRAL",
                "evidence_tier":      "TIER_2",
                "confidence":         0.80,
            }
        if ccne1_amp and not tp53_mut:
            return {
                "kill_chain_class":   "CCNE1_AMPLIFICATION",
                "treatment_signal":   "WEE1i_PREDICTED_NON_RESPONDER",
                "parp_direction":     "LOW_PRIORITY",
                "io_direction":       "NEUTRAL",
                "evidence_tier":      "TIER_1",
                "confidence":         0.60,
            }
        if brca_lof:
            return {
                "kill_chain_class":   "BRCA_REVERSION_WATCHLIST",
                "treatment_signal":   "PARP_SENSITIVE_REVERSION_WATCH",
                "parp_direction":     "HIGH_PRIORITY",
                "io_direction":       "SECONDARY",
                "evidence_tier":      "TIER_2",
                "confidence":         0.85,
            }
        return {
            "kill_chain_class":   "UNKNOWN",
            "treatment_signal":   "STANDARD_ASSESSMENT",
            "parp_direction":     "NEUTRAL",
            "io_direction":       "NEUTRAL",
            "evidence_tier":      "TIER_0",
            "confidence":         0.50,
        }

    classified = df.apply(classify, axis=1, result_type="expand")
    return pd.concat([df, classified], axis=1)


def main():
    print(f"[SCRIPT3] Querying cBioPortal: {STUDY_ID}...")

    # 1. Discover profiles
    profiles = get_molecular_profiles(STUDY_ID)

    # Find mutation profile (type=MUTATION_EXTENDED)
    mutation_profile = None
    cna_profile = None
    for p in profiles:
        pid = p["molecularProfileId"]
        atype = p.get("molecularAlterationType", "")
        if atype == "MUTATION_EXTENDED":
            mutation_profile = pid
        elif atype == "COPY_NUMBER_ALTERATION" and "gistic" in pid.lower():
            cna_profile = pid
        elif atype == "COPY_NUMBER_ALTERATION" and cna_profile is None and "cna" in pid.lower():
            cna_profile = pid

    print(f"\n[SCRIPT3] Selected mutation profile: {mutation_profile}")
    print(f"[SCRIPT3] Selected CNA profile: {cna_profile}")

    # 2. Get sample list
    sample_list_id = get_sample_list_id(STUDY_ID)
    print(f"[SCRIPT3] Sample list: {sample_list_id}")

    # 3. Get all samples
    all_samples = get_all_samples(STUDY_ID)
    print(f"[SCRIPT3] Total samples: {len(all_samples)}")

    entrez_ids = list(GENE_IDS.values())

    # 4. Fetch mutations via POST
    df_muts = pd.DataFrame()
    if mutation_profile:
        print(f"\n[SCRIPT3] Fetching mutations...")
        df_muts = fetch_mutations_post(mutation_profile, sample_list_id, entrez_ids)
        print(f"[SCRIPT3] Mutations fetched: {len(df_muts)} rows")
        if not df_muts.empty:
            print(f"[SCRIPT3] Gene breakdown:")
            for gene in GENES_OF_INTEREST:
                count = (df_muts["gene"] == gene).sum()
                print(f"  {gene}: {count} mutations")

    # 5. Fetch CNA via POST
    df_cna = pd.DataFrame()
    if cna_profile:
        print(f"\n[SCRIPT3] Fetching CNA...")
        df_cna = fetch_cna_post(cna_profile, sample_list_id, entrez_ids)
        print(f"[SCRIPT3] CNA rows: {len(df_cna)}")
        if not df_cna.empty:
            print(f"[SCRIPT3] CNA breakdown:")
            for gene in GENES_OF_INTEREST:
                gene_cna = df_cna[df_cna["gene"] == gene]
                if not gene_cna.empty:
                    vals = gene_cna["cna_value"].value_counts().to_dict()
                    print(f"  {gene}: {vals}")

    # 6. Build per-sample matrix
    sample_matrix = {}
    for sid in all_samples:
        sample_matrix[sid] = {
            "sample_id":  sid,
            "CDK12_lof":  False,
            "CCNE1_amp":  False,
            "TP53_mut":   False,
            "BRCA1_lof":  False,
            "BRCA2_lof":  False,
            "BRCA1_amp":  False,
            "BRCA2_amp":  False,
        }

    LOF_TYPES = {"nonsense", "frameshift_ins", "frameshift_del", "splice_site",
                 "truncating", "nonsense_mutation", "frame_shift_del", "frame_shift_ins",
                 "splice_site_snp", "Nonsense_Mutation", "Frame_Shift_Del", "Frame_Shift_Ins",
                 "Splice_Site"}

    for _, row in df_muts.iterrows():
        sid  = row["sample_id"]
        gene = str(row["gene"]).upper()
        mtype = str(row["mutation_type"])
        if sid not in sample_matrix:
            sample_matrix[sid] = {"sample_id": sid, "CDK12_lof": False, "CCNE1_amp": False,
                                  "TP53_mut": False, "BRCA1_lof": False, "BRCA2_lof": False,
                                  "BRCA1_amp": False, "BRCA2_amp": False}

        is_lof = any(t.lower() in mtype.lower() for t in LOF_TYPES)

        if gene == "CDK12" and is_lof:
            sample_matrix[sid]["CDK12_lof"] = True
        elif gene == "TP53":
            sample_matrix[sid]["TP53_mut"] = True
        elif gene == "BRCA1" and is_lof:
            sample_matrix[sid]["BRCA1_lof"] = True
        elif gene == "BRCA2" and is_lof:
            sample_matrix[sid]["BRCA2_lof"] = True

    for _, row in df_cna.iterrows():
        sid  = row["sample_id"]
        gene = str(row["gene"]).upper()
        cna  = int(row.get("cna_value", 0))
        if sid not in sample_matrix:
            continue
        if gene == "CCNE1" and cna >= 2:   # 2 = high-level amplification
            sample_matrix[sid]["CCNE1_amp"] = True

    df_matrix = pd.DataFrame(list(sample_matrix.values()))

    # 7. Apply Kill Chain rules
    df_classified = apply_kill_chain_rules(df_matrix)

    # Summary
    print(f"\n[SCRIPT3] === Kill Chain Classification Summary ===")
    for klass in sorted(df_classified["kill_chain_class"].value_counts().index):
        count = (df_classified["kill_chain_class"] == klass).sum()
        pct = 100.0 * count / len(df_classified)
        print(f"  {klass}: {count} ({pct:.1f}%)")

    cdk12_count = (df_classified["kill_chain_class"] == "CDK12_TDP").sum()
    total = len(df_classified)
    print(f"\n[SCRIPT3] 🎯 CDK12_TDP prevalence: {cdk12_count}/{total} ({100.0*cdk12_count/max(total,1):.1f}%)")

    tp53_count = df_classified["TP53_mut"].sum()
    ccne1_count = df_classified["CCNE1_amp"].sum()
    brca_count = (df_classified["BRCA1_lof"] | df_classified["BRCA2_lof"]).sum()
    print(f"[SCRIPT3] TP53 mutated: {tp53_count}/{total} ({100*tp53_count/total:.1f}%)")
    print(f"[SCRIPT3] CCNE1 amplified: {ccne1_count}/{total} ({100*ccne1_count/total:.1f}%)")
    print(f"[SCRIPT3] BRCA1/2 LOF: {brca_count}/{total} ({100*brca_count/total:.1f}%)")

    # Save
    csv_path = OUTPUT_DIR / "tcga_ov_resistance_matrix.csv"
    df_classified.to_csv(csv_path, index=False)
    print(f"\n[SCRIPT3] ✅ CSV saved → {csv_path}")

    val_json = {
        "study":       STUDY_ID,
        "n_samples":   total,
        "gene_panel":  GENES_OF_INTEREST,
        "kill_chain_distribution": df_classified["kill_chain_class"].value_counts().to_dict(),
        "gene_level_stats": {
            "TP53_mut":    int(tp53_count),
            "CCNE1_amp":   int(ccne1_count),
            "CDK12_lof":   int(cdk12_count),
            "BRCA1_2_lof": int(brca_count),
        },
        "critical_p0_gap": {
            "class":        "CDK12_TDP",
            "count":        int(cdk12_count),
            "prevalence_pct": round(100.0 * cdk12_count / max(total, 1), 2),
            "risk":         "These patients score as DDR-high in current engine → wrongly recommended PARPi",
        },
        "rules_applied": [
            "CDK12_LOF → TDP_POSITIVE_ICI_PREFERRED_PARP_AMBIGUOUS",
            "CCNE1_AMP + TP53_MUT → WEE1i_SENSITIVE_LETHAL",
            "CCNE1_AMP + TP53_WT  → WEE1i_PREDICTED_NON_RESPONDER",
        ],
    }
    json_path = OUTPUT_DIR / "resistance_rule_validation.json"
    json_path.write_text(json.dumps(val_json, indent=2))
    print(f"[SCRIPT3] ✅ Validation JSON saved → {json_path}")
    print(f"[SCRIPT3] 🔱 TCGA-OV Resistance Matrix complete.")


if __name__ == "__main__":
    main()
