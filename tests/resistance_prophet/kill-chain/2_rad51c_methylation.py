#!/usr/bin/env python3
"""
TARGET: Stok et al. 2021 Cancer Res (GEO: GSE65820)
PAYLOAD: 450K methylation array — RAD51C promoter probes
PROBES:  cg05214530, cg27221688
RULE:    Beta < 0.2 on either probe → RAD51C_METHYLATION_LOSS → PARPi RESISTANCE
"""
import GEOparse
import pandas as pd

PROBES = ["cg05214530", "cg27221688"]
THRESHOLD = 0.2

print("[ZETA] Fetching GSE65820 from GEO...")
gse = GEOparse.get_GEO(geo="GSE65820", destdir="./geo_data/", silent=True)

results = []
for gsm_name, gsm in gse.gsms.items():
    sample_data = gsm.table
    if "VALUE" in sample_data.columns and "ID_REF" in sample_data.columns:
        probe_data = sample_data[sample_data["ID_REF"].isin(PROBES)]
        probe_dict = dict(zip(probe_data["ID_REF"], probe_data["VALUE"].astype(float)))

        escape = any(probe_dict.get(p, 1.0) < THRESHOLD for p in PROBES)
        results.append({
            "sample": gsm_name,
            "cg05214530_beta": probe_dict.get("cg05214530", None),
            "cg27221688_beta": probe_dict.get("cg27221688", None),
            "RAD51C_METHYLATION_LOSS": escape,
            "PARP_RESISTANCE_FLAG": escape
        })

df = pd.DataFrame(results)
df.to_csv("rad51c_methylation_escape.csv", index=False)
print(f"[ZETA] {len(df)} samples processed")
print(f"[ZETA] ESCAPE events: {df['RAD51C_METHYLATION_LOSS'].sum()}")
print("[ZETA] OUTPUT: rad51c_methylation_escape.csv")
