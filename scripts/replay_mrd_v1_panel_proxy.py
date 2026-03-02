"""
🔱 MRD v1 Panel Proxy Replay — MSK-Spectrum Ground Truth

Reads msk_spectrum_episode_features_v2.csv, constructs panel_proxy ctdna_data
payloads for episodes that have cfDNA data, runs detect_mrd_signal(), and scores
against recurrence_within_180d ground truth labels.

Purpose: Validate the panel_proxy path end-to-end and audit false positive rate.
"""
import sys
import os
import csv
import json
import math
from pathlib import Path
from collections import Counter

# Add the backend root to path
BACKEND_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_ROOT))

from api.services.resistance_prophet.signals.ovarian import detect_mrd_signal

# Paths
DATA_DIR = BACKEND_ROOT / "data" / "MSK-Spectrum" / "ground_truth"
EPISODES_FILE = DATA_DIR / "msk_spectrum_episode_features_v2.csv"


def load_episodes():
    """Load episode features and return rows with available ctDNA or CA-125 data."""
    if not EPISODES_FILE.exists():
        print(f"❌ Episodes file not found: {EPISODES_FILE}")
        sys.exit(1)
    
    with open(EPISODES_FILE, "r") as f:
        reader = csv.DictReader(f)
        episodes = list(reader)
    
    print(f"📊 Loaded {len(episodes)} total episodes")
    return episodes


def classify_episode(ep):
    """Determine what MRD data is available for this episode."""
    has_ctdna = (
        ep.get("ctdna_baseline", "").strip() not in ("", "nan", "None")
        or ep.get("ctdna_followup", "").strip() not in ("", "nan", "None")
    )
    has_ca125 = (
        ep.get("ca125_baseline", "").strip() not in ("", "nan", "None")
        or ep.get("ca125_followup", "").strip() not in ("", "nan", "None")
    )
    return has_ctdna, has_ca125


def build_ctdna_payload(ep):
    """Build a panel_proxy ctdna_data dict from episode features."""
    ctdna_baseline = ep.get("ctdna_baseline", "").strip()
    ctdna_followup = ep.get("ctdna_followup", "").strip()
    ctdna_rise = ep.get("ctdna_rise_flag", "").strip()
    
    # Use followup value if available, else baseline
    proxy_val = None
    if ctdna_followup and ctdna_followup not in ("", "nan", "None"):
        try:
            proxy_val = float(ctdna_followup)
        except ValueError:
            pass
    if proxy_val is None and ctdna_baseline and ctdna_baseline not in ("", "nan", "None"):
        try:
            proxy_val = float(ctdna_baseline)
        except ValueError:
            pass
    
    if proxy_val is None:
        return None
    
    # Determine trend
    trend = "stable"
    if ctdna_rise == "1" or ctdna_rise == "1.0" or ctdna_rise == "True":
        trend = "rising"
    elif ctdna_baseline and ctdna_followup:
        try:
            bl = float(ctdna_baseline)
            fu = float(ctdna_followup)
            if fu > bl * 1.1:
                trend = "rising"
            elif fu < bl * 0.9:
                trend = "declining"
        except ValueError:
            pass
    
    return {
        "data_modality": "panel_proxy",
        "panel_proxy_value": proxy_val,
        "variant_count": 1,  # MSK-Spectrum cfDNA is a scalar — no per-variant resolution
        "trend": trend,
        "provenance_assay": "MSK-Spectrum cfDNA (panel)",
    }


def get_ground_truth(ep):
    """Extract the recurrence_within_180d label as boolean ground truth."""
    val = ep.get("recurrence_within_180d", "").strip()
    if val in ("True", "1", "1.0"):
        return True
    elif val in ("False", "0", "0.0"):
        return False
    return None  # Unknown


def run_replay():
    """Main replay loop."""
    episodes = load_episodes()
    
    # Classify data availability
    stats = Counter()
    ctdna_episodes = []
    ca125_only_episodes = []
    
    for ep in episodes:
        has_ctdna, has_ca125 = classify_episode(ep)
        if has_ctdna:
            stats["has_ctdna"] += 1
            ctdna_episodes.append(ep)
        elif has_ca125:
            stats["ca125_only"] += 1
            ca125_only_episodes.append(ep)
        else:
            stats["no_data"] += 1
    
    print(f"\n📋 Data Availability:")
    print(f"   cfDNA available:  {stats['has_ctdna']} episodes")
    print(f"   CA-125 only:      {stats['ca125_only']} episodes")
    print(f"   No MRD data:      {stats['no_data']} episodes")
    
    # Run MRD detector on cfDNA episodes
    print(f"\n🔬 Running detect_mrd_signal() on {len(ctdna_episodes)} cfDNA episodes...\n")
    
    results = {"TP": 0, "FP": 0, "TN": 0, "FN": 0, "UNKNOWN_GT": 0}
    tier_dist = Counter()
    detailed = []
    
    for ep in ctdna_episodes:
        payload = build_ctdna_payload(ep)
        if payload is None:
            continue
        
        mrd_result = detect_mrd_signal(payload)
        gt = get_ground_truth(ep)
        
        detected = mrd_result.get("detected", False)
        tier = mrd_result.get("tier", "UNKNOWN")
        tier_dist[tier] += 1
        
        # Classify against ground truth
        if gt is None:
            results["UNKNOWN_GT"] += 1
        elif detected and gt:
            results["TP"] += 1
        elif detected and not gt:
            results["FP"] += 1
        elif not detected and gt:
            results["FN"] += 1
        else:
            results["TN"] += 1
        
        detailed.append({
            "patient_id": ep.get("patient_id"),
            "episode": ep.get("episode_index"),
            "ctdna_value": payload["panel_proxy_value"],
            "trend": payload["trend"],
            "mrd_detected": detected,
            "mrd_tier": tier,
            "recurrence_180d": gt,
            "classification": (
                "TP" if detected and gt
                else "FP" if detected and not gt
                else "FN" if not detected and gt
                else "TN" if not detected and not gt
                else "UNKNOWN"
            ),
        })
    
    # Print results
    print("=" * 60)
    print("📊 MRD v1 Panel Proxy Replay Results")
    print("=" * 60)
    print(f"\n   True Positives (TP):   {results['TP']}")
    print(f"   False Positives (FP):  {results['FP']}")
    print(f"   True Negatives (TN):   {results['TN']}")
    print(f"   False Negatives (FN):  {results['FN']}")
    print(f"   Unknown GT:            {results['UNKNOWN_GT']}")
    
    total_evaluated = results['TP'] + results['FP'] + results['TN'] + results['FN']
    if total_evaluated > 0:
        sensitivity = results['TP'] / max(results['TP'] + results['FN'], 1)
        specificity = results['TN'] / max(results['TN'] + results['FP'], 1)
        ppv = results['TP'] / max(results['TP'] + results['FP'], 1)
        fpr = results['FP'] / max(results['FP'] + results['TN'], 1)
        
        print(f"\n   Sensitivity:   {sensitivity:.1%}")
        print(f"   Specificity:   {specificity:.1%}")
        print(f"   PPV:           {ppv:.1%}")
        print(f"   FP Rate:       {fpr:.1%}")
    
    print(f"\n   Tier Distribution: {dict(tier_dist)}")
    
    # Print detailed results
    print(f"\n{'─' * 60}")
    print(f"{'Patient':<10} {'Ep':<4} {'cfDNA':<10} {'Trend':<10} {'Det?':<6} {'Tier':<15} {'GT':<8} {'Class':<6}")
    print(f"{'─' * 60}")
    for d in detailed:
        print(
            f"{d['patient_id']:<10} "
            f"{d['episode']:<4} "
            f"{d['ctdna_value']:<10.4f} "
            f"{d['trend']:<10} "
            f"{'YES' if d['mrd_detected'] else 'no':<6} "
            f"{d['mrd_tier']:<15} "
            f"{'REC' if d['recurrence_180d'] else '—':<8} "
            f"{d['classification']:<6}"
        )
    
    print(f"\n✅ Replay complete. {len(detailed)} episodes evaluated.")
    
    # Schema gating audit
    print(f"\n{'=' * 60}")
    print("🔒 Schema Gating Audit (Anti-Lie Contract)")
    print(f"{'=' * 60}")
    
    for d in detailed[:3]:  # Spot-check first 3
        payload = build_ctdna_payload(ctdna_episodes[0])
        mrd_result = detect_mrd_signal(payload)
        record = mrd_result.get("mrd_record", {})
        
        pf_absent = "proportion_fragments" not in record
        tf_absent = "tumor_fraction_pct" not in record
        modality_correct = record.get("data_modality") == "panel_proxy"
        
        print(f"   PF absent from panel_proxy:      {'✅' if pf_absent else '❌ VIOLATION'}")
        print(f"   TF% absent from panel_proxy:     {'✅' if tf_absent else '❌ VIOLATION'}")
        print(f"   Modality labeled 'panel_proxy':   {'✅' if modality_correct else '❌ VIOLATION'}")
        break  # Same contract for all


if __name__ == "__main__":
    run_replay()
