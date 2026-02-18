#!/usr/bin/env python3
"""Quick analysis of heuristic pathway scores."""

import json
import sys

with open('biomarker_enriched_cohorts/data/tcga_ov_hypoxia_genomics_features_heuristic.json') as f:
    data = json.load(f)

# Find patients with pathway mutations
patients_with_mutations = [p for p in data['cohort']['patients'] 
                          if p['pathway_burden']['ddr']['any_mut'] == 1 or 
                             p['pathway_burden']['pi3k']['any_mut'] == 1]

print(f'📊 Heuristic Pathway Score Analysis (n={len(patients_with_mutations)} patients with mutations)\n')

# Group by pathway score ranges
ddr_scores = [p['pathway_burden']['ddr']['pathway_score'] 
              for p in patients_with_mutations 
              if p['pathway_burden']['ddr']['any_mut'] == 1]
pi3k_scores = [p['pathway_burden']['pi3k']['pathway_score'] 
               for p in patients_with_mutations 
               if p['pathway_burden']['pi3k']['any_mut'] == 1]

print('DDR Pathway Scores:')
if ddr_scores:
    print(f'  Mean: {sum(ddr_scores)/len(ddr_scores):.3f}')
    print(f'  Range: [{min(ddr_scores):.3f}, {max(ddr_scores):.3f}]')
    print(f'  Distribution:')
    print(f'    - {len([s for s in ddr_scores if s == 1.0])} truncating/hotspot (1.0)')
    print(f'    - {len([s for s in ddr_scores if s == 0.5])} missense (0.5)')
    print(f'    - {len([s for s in ddr_scores if 0.5 < s < 1.0])} mixed (0.5-1.0)')

print('\nPI3K Pathway Scores:')
if pi3k_scores:
    print(f'  Mean: {sum(pi3k_scores)/len(pi3k_scores):.3f}')
    print(f'  Range: [{min(pi3k_scores):.3f}, {max(pi3k_scores):.3f}]')
    print(f'  Distribution:')
    print(f'    - {len([s for s in pi3k_scores if s == 1.0])} truncating/hotspot (1.0)')
    print(f'    - {len([s for s in pi3k_scores if s == 0.5])} missense (0.5)')
    print(f'    - {len([s for s in pi3k_scores if 0.5 < s < 1.0])} mixed (0.5-1.0)')

print('\n📋 Example Patients (showing mutation types → pathway scores):\n')
for p in patients_with_mutations[:5]:
    ddr = p['pathway_burden']['ddr']
    pi3k = p['pathway_burden']['pi3k']
    
    if ddr['any_mut'] == 1:
        print(f"Patient {p['patient_id']}: DDR")
        print(f"  Mutations: {', '.join(ddr['mutated_genes'])}")
        print(f"  Count: {ddr['mut_count']}")
        if ddr['pathway_score'] == 1.0:
            score_type = 'truncating/hotspot'
        elif ddr['pathway_score'] == 0.5:
            score_type = 'missense'
        else:
            score_type = 'mixed'
        print(f"  Pathway Score: {ddr['pathway_score']:.3f} (heuristic: {score_type})")
    
    if pi3k['any_mut'] == 1:
        print(f"Patient {p['patient_id']}: PI3K")
        print(f"  Mutations: {', '.join(pi3k['mutated_genes'])}")
        print(f"  Count: {pi3k['mut_count']}")
        if pi3k['pathway_score'] == 1.0:
            score_type = 'truncating/hotspot'
        elif pi3k['pathway_score'] == 0.5:
            score_type = 'missense'
        else:
            score_type = 'mixed'
        print(f"  Pathway Score: {pi3k['pathway_score']:.3f} (heuristic: {score_type})")
    print()

print('\n✅ Key Insights:')
print('   - Heuristic distinguishes truncating/hotspot (1.0) from missense (0.5)')
print('   - Mixed scores (0.5-1.0) occur when patients have multiple mutations')
print('   - Pathway scores = mean of individual mutation sequence proxies')
print('   - This is a simplified S/P/E approach (no Evo2 delta scores)')















