import pandas as pd
import numpy as np
from scipy.stats import norm

df = pd.read_excel('data/TCGA-OV/ds_cci.17.00096-1.xlsx', sheet_name='Master clinical dataset')
pfi = pd.to_numeric(df['Days off platinum prior to recurrence 1st line'], errors='coerce')
valid_pfi = pfi[pfi.notna() & (pfi >= 0)]
platinum_sensitive = valid_pfi[valid_pfi >= 180]
n_12plus = int((platinum_sensitive >= 365).sum())
n_tcga = int(len(platinum_sensitive))
p_tcga = n_12plus / n_tcga
p_ariel = 224/375
diff = p_tcga - p_ariel
se = np.sqrt(p_tcga*(1-p_tcga)/n_tcga + p_ariel*(1-p_ariel)/375)
margin = 0.10
z_lower = (diff - (-margin)) / se
z_upper = (margin - diff) / se
p_lower = 1 - norm.cdf(z_lower)
p_upper = 1 - norm.cdf(z_upper)
ci_l = diff - 1.645*se
ci_u = diff + 1.645*se

print(f'TCGA n={n_tcga}, >12m={n_12plus} ({100*p_tcga:.1f}%)')
print(f'ARIEL n=375, >12m=224 ({100*p_ariel:.1f}%)')
print(f'Diff: {100*diff:+.1f}pp')
print(f'90% CI: ({100*ci_l:.1f}pp, {100*ci_u:.1f}pp)')
print(f'TOST lower: z={z_lower:.2f}, p={p_lower:.4f}')
print(f'TOST upper: z={z_upper:.2f}, p={p_upper:.4f}')
print(f'TOST max p: {max(p_lower, p_upper):.4f}')
equiv = 'YES' if max(p_lower, p_upper) < 0.05 else 'NO'
print(f'Equivalence established: {equiv}')
