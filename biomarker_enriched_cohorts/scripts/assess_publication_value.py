#!/usr/bin/env python3
"""Assess publication value of heuristic pathway scores vs binary flags."""

import json
import numpy as np

with open('biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json') as f:
    data = json.load(f)

patients = data['cohort']['patients']
n_total = len(patients)

print("=" * 80)
print("PUBLICATION VALUE ASSESSMENT: Heuristic Pathway Scores vs Binary Flags")
print("=" * 80)

# Extract pathway features
ddr_any = [p['pathway_burden']['ddr']['any_mut'] for p in patients]
ddr_scores = [p['pathway_burden']['ddr']['pathway_score'] for p in patients]
ddr_counts = [p['pathway_burden']['ddr']['mut_count'] for p in patients]

mapk_any = [p['pathway_burden']['mapk']['any_mut'] for p in patients]
mapk_scores = [p['pathway_burden']['mapk']['pathway_score'] for p in patients]
mapk_counts = [p['pathway_burden']['mapk']['mut_count'] for p in patients]

pi3k_any = [p['pathway_burden']['pi3k']['any_mut'] for p in patients]
pi3k_scores = [p['pathway_burden']['pi3k']['pathway_score'] for p in patients]
pi3k_counts = [p['pathway_burden']['pi3k']['mut_count'] for p in patients]

print(f"\n📊 Dataset: {n_total} TCGA-OV patients\n")

# Compare binary flags vs weighted scores
print("1️⃣  INFORMATION CONTENT: Binary Flags vs Weighted Scores")
print("-" * 80)

# DDR
ddr_mutated = [i for i, x in enumerate(ddr_any) if x == 1]
ddr_binary_variance = np.var(ddr_any)
ddr_score_variance = np.var([ddr_scores[i] for i in ddr_mutated]) if ddr_mutated else 0

print(f"\nDDR Pathway:")
print(f"  Binary flags: {sum(ddr_any)}/{n_total} mutated ({sum(ddr_any)/n_total*100:.1f}%)")
print(f"  Variance (binary): {ddr_binary_variance:.4f}")
if ddr_mutated:
    print(f"  Variance (scores, mutated only): {ddr_score_variance:.4f}")
    print(f"  Score range: [{min([ddr_scores[i] for i in ddr_mutated]):.3f}, {max([ddr_scores[i] for i in ddr_mutated]):.3f}]")
    print(f"  Score distribution:")
    scores_mutated = [ddr_scores[i] for i in ddr_mutated]
    print(f"    - 1.0 (truncating/hotspot): {sum(1 for s in scores_mutated if s == 1.0)}")
    print(f"    - 0.5 (missense): {sum(1 for s in scores_mutated if s == 0.5)}")
    print(f"    - Mixed (0.5-1.0): {sum(1 for s in scores_mutated if 0.5 < s < 1.0)}")

# MAPK
mapk_mutated = [i for i, x in enumerate(mapk_any) if x == 1]
mapk_binary_variance = np.var(mapk_any)
mapk_score_variance = np.var([mapk_scores[i] for i in mapk_mutated]) if mapk_mutated else 0

print(f"\nMAPK Pathway:")
print(f"  Binary flags: {sum(mapk_any)}/{n_total} mutated ({sum(mapk_any)/n_total*100:.1f}%)")
print(f"  Variance (binary): {mapk_binary_variance:.4f}")
if mapk_mutated:
    print(f"  Variance (scores, mutated only): {mapk_score_variance:.4f}")
    print(f"  Score range: [{min([mapk_scores[i] for i in mapk_mutated]):.3f}, {max([mapk_scores[i] for i in mapk_mutated]):.3f}]")

# PI3K
pi3k_mutated = [i for i, x in enumerate(pi3k_any) if x == 1]
pi3k_binary_variance = np.var(pi3k_any)
pi3k_score_variance = np.var([pi3k_scores[i] for i in pi3k_mutated]) if pi3k_mutated else 0

print(f"\nPI3K Pathway:")
print(f"  Binary flags: {sum(pi3k_any)}/{n_total} mutated ({sum(pi3k_any)/n_total*100:.1f}%)")
print(f"  Variance (binary): {pi3k_binary_variance:.4f}")
if pi3k_mutated:
    print(f"  Variance (scores, mutated only): {pi3k_score_variance:.4f}")
    print(f"  Score range: [{min([pi3k_scores[i] for i in pi3k_mutated]):.3f}, {max([pi3k_scores[i] for i in pi3k_mutated]):.3f}]")

# Assess value
print("\n" + "=" * 80)
print("2️⃣  PUBLICATION VALUE ASSESSMENT")
print("=" * 80)

print("\n✅ STRENGTHS:")
print("  1. Differentiates mutation impact: truncating/hotspot (1.0) vs missense (0.5)")
print("  2. Captures multi-hit effects: mixed scores (0.5-1.0) for patients with multiple mutations")
print("  3. Aligns with S/P/E framework: weighted aggregation at pathway level")
print("  4. Reproducible: deterministic heuristic based on HGVS_p")
print("  5. Computationally efficient: no Evo2 API calls needed")

print("\n⚠️  LIMITATIONS:")
print("  1. Heuristic-based: not Evo2 delta scores (simplified S/P/E)")
print("  2. Binary classification: truncating/hotspot (1.0) vs missense (0.5) only")
print("  3. No gene-specific calibration: all truncating mutations get 1.0")
print("  4. No pathway weights: unweighted mean (not disease-specific weights)")

print("\n📊 STATISTICAL VALUE:")
total_variance_binary = ddr_binary_variance + mapk_binary_variance + pi3k_binary_variance
total_variance_scores = ddr_score_variance + mapk_score_variance + pi3k_score_variance

if total_variance_scores > total_variance_binary:
    print(f"  ✅ Weighted scores add information: {total_variance_scores:.4f} vs {total_variance_binary:.4f}")
    print("  → Scores capture more variance than binary flags alone")
else:
    print(f"  ⚠️  Binary flags sufficient: {total_variance_binary:.4f} vs {total_variance_scores:.4f}")
    print("  → Consider if scores add predictive value in modeling")

print("\n🎯 RECOMMENDATION FOR PUBLICATION:")
print("  ✅ INCLUDE heuristic pathway scores IF:")
print("     - They improve model performance (AUROC/PR-AUC) vs binary flags")
print("     - They provide interpretable signal (e.g., truncating vs missense)")
print("     - They align with S/P/E framework narrative")
print("  ⚠️  EXCLUDE IF:")
print("     - No performance improvement over binary flags")
print("     - Adds complexity without benefit")
print("     - Conflicts with full S/P/E framework (Evo2) narrative")

print("\n📝 SUGGESTED PUBLICATION LANGUAGE:")
print("  'We computed pathway burden scores using a simplified S/P/E approach:")
print("   sequence proxies (1.0 for truncating/hotspot, 0.5 for missense) aggregated")
print("   as pathway-level means. This heuristic distinguishes high-impact mutations")
print("   from moderate-impact variants, enabling pathway-level risk stratification.'")

print("\n" + "=" * 80)















