#!/usr/bin/env python3
"""
TARGET: MSK-SPECTRUM (Synapse: syn25569736 / GitHub: shahcompbio/spectrum-tme)
PAYLOAD: Paired pre/post-episode genomic samples → escape mutation detection
ACCESS:  pip install synapseclient → synapse login → syn.get("syn25569736")

SETUP:
  pip install synapseclient pandas
  synapse login --username YOUR_EMAIL --password YOUR_PW
  (or use: synapse login --authToken YOUR_SYNAPSE_PAT)
"""
import synapseclient
import pandas as pd
from datetime import timedelta

syn = synapseclient.Synapse()
syn.login()  # Uses ~/.synapseConfig or prompts for credentials

# ── Download clinical metadata ──
print("[ZETA] Pulling MSK-SPECTRUM clinical metadata...")
clinical_file = syn.get("syn26642505")  # clinical_metadata.csv in syn25569736
clinical = pd.read_csv(clinical_file.path)

# ── Download sample manifest ──
print("[ZETA] Pulling sample manifest...")
manifest_file = syn.get("syn26642506")  # sample_manifest.csv
manifest = pd.read_csv(manifest_file.path)
manifest["collection_date"] = pd.to_datetime(manifest["collection_date"])

# ── Download mutation calls (MSK-IMPACT MAF) ──
print("[ZETA] Pulling mutation MAF...")
maf_file = syn.get("syn33521770")  # WGS somatic mutations
maf = pd.read_csv(maf_file.path, sep="\t", comment="#", low_memory=False)

# ── DETERMINISTIC EPISODE-TO-GENOMIC JOIN ──
RESISTANCE_MUTATIONS = [
    "BRCA1", "BRCA2",   # reversion candidates
    "CDK12",             # TDP / ICI pivot
    "CCNE1",             # WEE1i axis
    "TP53",              # checkpoint loss
    "RB1",               # lineage plasticity
    "KRAS", "MET"        # RTK reactivation
]

results = []
for _, episode in clinical.iterrows():
    pid = episode["patient_id"]
    ep_start = pd.to_datetime(episode["episode_start"])
    ep_end   = pd.to_datetime(episode["episode_end"])
    ep_type  = episode.get("episode_type", "unknown")

    pt_samples = manifest[manifest["patient_id"] == pid].copy()
    if pt_samples.empty:
        continue

    # Pre-episode: latest sample before episode_start
    pre = pt_samples[pt_samples["collection_date"] < ep_start]
    pre_sample = pre.nlargest(1, "collection_date")

    # Post-episode: earliest sample after episode_end
    post = pt_samples[pt_samples["collection_date"] > ep_end]
    post_sample = post.nsmallest(1, "collection_date")

    if pre_sample.empty or post_sample.empty:
        continue

    pre_id  = pre_sample.iloc[0]["sample_id"]
    post_id = post_sample.iloc[0]["sample_id"]

    # Pull mutations per sample
    def get_muts(sample_id):
        s = maf[maf["Tumor_Sample_Barcode"] == sample_id]
        return set(s[s["Hugo_Symbol"].isin(RESISTANCE_MUTATIONS)]["Hugo_Symbol"].tolist())

    pre_muts  = get_muts(pre_id)
    post_muts = get_muts(post_id)
    new_muts  = post_muts - pre_muts   # mutations GAINED at progression

    escape_label = len(new_muts) > 0

    results.append({
        "patient_id":    pid,
        "episode_type":  ep_type,
        "episode_start": ep_start,
        "pre_sample":    pre_id,
        "post_sample":   post_id,
        "pre_mutations": "|".join(sorted(pre_muts)),
        "post_mutations": "|".join(sorted(post_muts)),
        "NEW_ESCAPE_MUTATIONS": "|".join(sorted(new_muts)),
        "ESCAPE_LABEL": escape_label
    })

df = pd.DataFrame(results)
df.to_csv("msk_spectrum_escape_pairs.csv", index=False)
print(f"[ZETA] {len(df)} episode pairs generated")
print(f"[ZETA] Escape events detected: {df['ESCAPE_LABEL'].sum()}")
print("[ZETA] OUTPUT: msk_spectrum_escape_pairs.csv")
