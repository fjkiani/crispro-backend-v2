#!/usr/bin/env python3
"""Honest assessment of what value weighted pathway scores actually provide."""

import json
import pandas as pd

with open('biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features.json') as f:
    data = json.load(f)

patients = data['cohort']['patients']

# Extract features and outcomes
rows = []
for p in patients:
    rows.append({
        'patient_id': p['patient_id'],
        'ddr_any_mut': p['pathway_burden']['ddr']['any_mut'],
        'ddr_pathway_score': p['pathway_burden']['ddr']['pathway_score'],
        'ddr_mut_count': p['pathway_burden']['ddr']['mut_count'],
        'pi3k_any_mut': p['pathway_burden']['pi3k']['any_mut'],
        'pi3k_pathway_score': p['pathway_burden']['pi3k']['pathway_score'],
        'pfs_days': p.get('pfs_days'),
        'pfs_event': p.get('pfs_event'),
        'platinum_resistant': 1 if p.get('pfs_days', 999) < 180 else 0
    })

df = pd.DataFrame(rows)

print("=" * 80)
print("HONEST VALUE ASSESSMENT: What Do Weighted Scores Actually Provide?")
print("=" * 80)

# Key question: Do truncating mutations predict resistance differently than missense?
print("\n🔬 BIOLOGICAL QUESTION:")
print("   For platinum RESISTANCE prediction:")
print("   - Truncating DDR mutations (BRCA1, BRCA2) → cause HR deficiency")
print("   - HR deficiency → predicts SENSITIVITY (not resistance)")
print("   - So truncating mutations should predict LESS resistance")
print("   - But our heuristic assigns 1.0 (HIGH) to truncating mutations")
print("   - ⚠️  POTENTIAL ISSUE: Scores might be backwards for resistance prediction")

# Compare binary vs weighted for resistance prediction
print("\n📊 EMPIRICAL TEST: Do Scores Add Information?")
print("-" * 80)

# DDR analysis
ddr_mutated = df[df['ddr_any_mut'] == 1].copy()
if len(ddr_mutated) > 0:
    print(f"\nDDR Mutations (n={len(ddr_mutated)}):")
    
    # Compare truncating (1.0) vs missense (0.5) resistance rates
    truncating = ddr_mutated[ddr_mutated['ddr_pathway_score'] == 1.0]
    missense = ddr_mutated[ddr_mutated['ddr_pathway_score'] == 0.5]
    mixed = ddr_mutated[(ddr_mutated['ddr_pathway_score'] > 0.5) & 
                        (ddr_mutated['ddr_pathway_score'] < 1.0)]
    
    if len(truncating) > 0:
        trunc_resist_rate = truncating['platinum_resistant'].mean()
        print(f"  Truncating/hotspot (score=1.0, n={len(truncating)}):")
        print(f"    Resistance rate: {trunc_resist_rate:.1%}")
    
    if len(missense) > 0:
        miss_resist_rate = missense['platinum_resistant'].mean()
        print(f"  Missense (score=0.5, n={len(missense)}):")
        print(f"    Resistance rate: {miss_resist_rate:.1%}")
    
    if len(mixed) > 0:
        mixed_resist_rate = mixed['platinum_resistant'].mean()
        print(f"  Mixed (score=0.5-1.0, n={len(mixed)}):")
        print(f"    Resistance rate: {mixed_resist_rate:.1%}")
    
    # Correlation test
    if len(ddr_mutated) >= 5:
        corr = ddr_mutated['ddr_pathway_score'].corr(ddr_mutated['platinum_resistant'])
        print(f"\n  Correlation (score vs resistance): {corr:.3f}")
        if corr > 0:
            print("    → Positive correlation: Higher scores = MORE resistance")
            print("    ⚠️  This contradicts biology (truncating should predict LESS resistance)")
        elif corr < 0:
            print("    → Negative correlation: Higher scores = LESS resistance")
            print("    ✅ This aligns with biology (truncating predicts sensitivity)")
        else:
            print("    → No correlation: Scores don't predict resistance")
            print("    ⚠️  Binary flags sufficient (no value in weighted scores)")

# Overall resistance rates
print("\n📈 OVERALL RESISTANCE RATES:")
print("-" * 80)
print(f"  All patients: {df['platinum_resistant'].mean():.1%} (n={len(df)})")
print(f"  DDR mutated: {df[df['ddr_any_mut']==1]['platinum_resistant'].mean():.1%} (n={df['ddr_any_mut'].sum()})")
print(f"  DDR wild-type: {df[df['ddr_any_mut']==0]['platinum_resistant'].mean():.1%} (n={len(df)-df['ddr_any_mut'].sum()})")

# Value assessment
print("\n" + "=" * 80)
print("🎯 HONEST VALUE ASSESSMENT")
print("=" * 80)

print("\n❌ LIKELY NO VALUE IF:")
print("  1. Truncating and missense mutations predict resistance similarly")
print("  2. Binary flags capture all predictive signal")
print("  3. Scores are backwards (truncating = high score, but predicts sensitivity)")

print("\n✅ VALUE IF:")
print("  1. Truncating mutations predict resistance DIFFERENTLY than missense")
print("  2. Multi-hit effects (mixed scores) are more predictive than single mutations")
print("  3. Model performance improves (AUROC/PR-AUC) with weighted scores")

print("\n⚠️  CRITICAL ISSUE:")
print("  Our heuristic assigns 1.0 to truncating mutations (high impact)")
print("  But truncating DDR mutations should predict SENSITIVITY (not resistance)")
print("  → Scores might be BACKWARDS for resistance prediction")
print("  → Need to test if truncating mutations actually predict LESS resistance")

print("\n📝 RECOMMENDATION:")
print("  Test empirically: Do weighted scores improve model performance?")
print("  If yes → include (but document the biological rationale)")
print("  If no → exclude (binary flags sufficient, simpler is better)")

print("\n" + "=" * 80)















