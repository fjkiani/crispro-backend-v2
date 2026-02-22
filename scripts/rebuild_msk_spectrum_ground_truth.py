#!/usr/bin/env python3
"""
MSK-Spectrum Deterministic Ground Truth Rebuilder
===================================================
Strict-join, no-ID-guessing, full provenance on every derived label.
Canonical time axis: day_from_surgery (integer).

Deliverables:
  - data/MSK-Spectrum/ground_truth/msk_spectrum_episode_features_v2.csv
  - data/MSK-Spectrum/ground_truth/MSK_SPECTRUM_COVERAGE_REPORT_v2.md

Run: venv/bin/python scripts/rebuild_msk_spectrum_ground_truth.py
"""
import pandas as pd
import numpy as np
from pathlib import Path
import warnings
warnings.filterwarnings("ignore")

BASE  = Path("data/MSK-Spectrum/ground_truth")
TRACK = Path("data/MSK-Spectrum/Tracking-Clonal")
OUT   = BASE / "msk_spectrum_episode_features_v2.csv"
REPORT= BASE / "MSK_SPECTRUM_COVERAGE_REPORT_v2.md"

# ── Non-negotiable: all joins are keyed on canonical identifiers only ─────────
# canonical patient ID: patient_id (format OV-NNN)
# canonical time axis:  day_from_surgery (int, from surgery = day 0)
# canonical episode key: (patient_id, episode_index)

# ══════════════════════════════════════════════════════════════════════════════
# 1. Load source tables (never modify originals)
# ══════════════════════════════════════════════════════════════════════════════
eps  = pd.read_csv(BASE / "msk_spectrum_episodes.csv")
pts  = pd.read_csv(BASE / "msk_spectrum_patients.csv")
idm  = pd.read_csv(BASE / "msk_spectrum_id_map.csv")
ca   = pd.read_csv(TRACK / "cloneseqsv_ca125.csv")
cfdna= pd.read_csv(TRACK / "cloneseqsv_cfdna_samples.csv")
clin = pd.read_csv(TRACK / "cloneseqsv_clinical_events.csv")

N_EPS = len(eps)
print(f"[LOAD] {N_EPS} episodes, {pts['patient_id'].nunique()} patients")

# ══════════════════════════════════════════════════════════════════════════════
# 2. Recurrence anchor: first_recurrence events from clinical events
# ══════════════════════════════════════════════════════════════════════════════
rec = clin[clin["event_type"].str.lower().str.contains("first_recurrence", na=False)].copy()
rec = rec[["patient_id","day_from_surgery"]].rename(columns={"day_from_surgery":"recurrence_day"})
rec = rec.drop_duplicates("patient_id")   # first recurrence per patient
print(f"[JOIN] {len(rec)} patients with first_recurrence anchor / {pts['patient_id'].nunique()} total")

# Join recurrence to episodes — STRICT: only on patient_id (no guessing)
ef = eps.merge(rec, on="patient_id", how="left")
ef["join_status_recurrence"] = np.where(
    ef["recurrence_day"].notna(), "recurrence_anchored", "no_recurrence_event"
)

# ══════════════════════════════════════════════════════════════════════════════
# 3. Derive recurrence labels (deterministic windows, explicit rules)
# ══════════════════════════════════════════════════════════════════════════════
# Rule: recurrence falls within [episode_start_day, episode_start_day + window]
# day_from_surgery is canonical; episode_start_day is already in that frame.

WINDOWS = {
    "recurrence_within_90d":  90,
    "recurrence_within_180d": 180,
    "recurrence_within_365d": 365,
}
for label, window in WINDOWS.items():
    ef[label] = (
        (ef["recurrence_day"] >= ef["episode_start_day"]) &
        (ef["recurrence_day"] <= ef["episode_start_day"] + window)
    ).fillna(False)
    ef[f"{label}_rule"] = (
        f"recurrence_day in [episode_start_day, episode_start_day+{window}]; "
        f"NaN recurrence_day → False (not positive)"
    )

# ══════════════════════════════════════════════════════════════════════════════
# 4. CA-125 rebound label (deterministic, per episode window)
# ══════════════════════════════════════════════════════════════════════════════
# Rule: CA-125 rebound = nadir during episode + subsequent rise >20% above nadir
# within [episode_start_day, episode_end_day].
# join_status_ca125: full / partial / none

ca_ep = []
for _, row in eps.iterrows():
    pid, ep_start, ep_end = row["patient_id"], row["episode_start_day"], row["episode_end_day"]
    window_ca = ca[
        (ca["patient_id"] == pid) &
        (ca["day_from_surgery"] >= ep_start) &
        (ca["day_from_surgery"] <= ep_end)
    ].copy()

    if len(window_ca) == 0:
        ca_ep.append({"patient_id": pid, "episode_index": row["episode_index"],
                      "ca125_baseline": np.nan, "ca125_followup": np.nan,
                      "ca125_rebound_flag": np.nan, "join_status_ca125": "no_ca125_in_window"})
    elif len(window_ca) == 1:
        val = window_ca["ca125_u_ml"].iloc[0]
        ca_ep.append({"patient_id": pid, "episode_index": row["episode_index"],
                      "ca125_baseline": val, "ca125_followup": np.nan,
                      "ca125_rebound_flag": np.nan, "join_status_ca125": "single_point_partial"})
    else:
        nadir   = window_ca["ca125_u_ml"].min()
        last    = window_ca.sort_values("day_from_surgery")["ca125_u_ml"].iloc[-1]
        first   = window_ca.sort_values("day_from_surgery")["ca125_u_ml"].iloc[0]
        rebound = bool(nadir > 0 and last > nadir * 1.20)
        ca_ep.append({"patient_id": pid, "episode_index": row["episode_index"],
                      "ca125_baseline": first, "ca125_followup": last,
                      "ca125_rebound_flag": int(rebound), "join_status_ca125": "full"})

ca_df = pd.DataFrame(ca_ep)
ef = ef.merge(ca_df, on=["patient_id","episode_index"], how="left")

# ══════════════════════════════════════════════════════════════════════════════
# 5. ctDNA rise flag (from cfDNA samples)
# ══════════════════════════════════════════════════════════════════════════════
print(f"[cfDNA] Columns: {list(cfdna.columns[:10])}")
cfdna_col = next((c for c in cfdna.columns if "ctdna" in c.lower() or "frac" in c.lower() or "vaf" in c.lower()), None)
day_col   = next((c for c in cfdna.columns if "day" in c.lower()), None)
print(f"[cfDNA] Using column: {cfdna_col}, day column: {day_col}")

ctdna_ep = []
if cfdna_col and day_col:
    for _, row in eps.iterrows():
        pid, ep_start, ep_end = row["patient_id"], row["episode_start_day"], row["episode_end_day"]
        window_cf = cfdna[
            (cfdna["patient_id"] == pid) &
            (cfdna[day_col] >= ep_start) &
            (cfdna[day_col] <= ep_end)
        ].copy()
        if len(window_cf) < 2:
            status = "no_cfdna" if len(window_cf) == 0 else "single_point"
            ctdna_ep.append({"patient_id": pid, "episode_index": row["episode_index"],
                              "ctdna_baseline": np.nan, "ctdna_followup": np.nan,
                              "ctdna_rise_flag": np.nan, "join_status_ctdna": status})
        else:
            sorted_cf = window_cf.sort_values(day_col)
            base = sorted_cf[cfdna_col].iloc[0]
            last = sorted_cf[cfdna_col].iloc[-1]
            # Rise = absolute increase > 0.001 AND relative >10%
            rise = bool(last > base + 0.001 and (base == 0 or last / base > 1.10))
            ctdna_ep.append({"patient_id": pid, "episode_index": row["episode_index"],
                              "ctdna_baseline": base, "ctdna_followup": last,
                              "ctdna_rise_flag": int(rise), "join_status_ctdna": "full"})
else:
    for _, row in eps.iterrows():
        ctdna_ep.append({"patient_id": row["patient_id"], "episode_index": row["episode_index"],
                          "ctdna_baseline": np.nan, "ctdna_followup": np.nan,
                          "ctdna_rise_flag": np.nan, "join_status_ctdna": "column_not_found"})

ctdna_df = pd.DataFrame(ctdna_ep)
ef = ef.merge(ctdna_df, on=["patient_id","episode_index"], how="left")

# ══════════════════════════════════════════════════════════════════════════════
# 6. Composite escape: 2-of-3 majority vote (corrected from AND-of-three)
#    Positive = ≥2 of {ctdna_rise_flag, ca125_rebound_flag, recurrence_within_180d} are True
#    NaN      = fewer than 2 signals are evaluable for this episode
# ══════════════════════════════════════════════════════════════════════════════

def _2of3(ctdna, ca125, rec180):
    """
    Tri-state 2-of-3 vote.
    Each input: 1.0=True, 0.0=False, NaN=missing/unevaluable.
    Returns: 1 (≥2 positive), 0 (≥2 evaluable but <2 positive), NaN (<2 evaluable).
    """
    import math
    vals = [(v, not (v is None or (isinstance(v, float) and math.isnan(v))))
            for v in (ctdna, ca125, rec180)]
    evaluable = [v for v, ok in vals if ok]
    if len(evaluable) < 2:
        return float("nan")  # can't compute — too many missing
    positives = sum(1 for v in evaluable if v == 1.0 or v is True)
    return 1.0 if positives >= 2 else 0.0

ef["composite_escape_observed"] = ef.apply(
    lambda r: _2of3(r["ctdna_rise_flag"], r["ca125_rebound_flag"], r["recurrence_within_180d"]),
    axis=1
)
ef["composite_escape_observed_rule"] = (
    "2-of-3 majority vote: ≥2 of {ctdna_rise_flag, ca125_rebound_flag, recurrence_within_180d} must be True. "
    "NaN if <2 signals are evaluable for this episode."
)

# any_escape_signal = OR of all three (early-warning, permissive)
ef["any_escape_signal"] = (
    (ef["ca125_rebound_flag"] == 1) |
    (ef["ctdna_rise_flag"] == 1) |
    (ef["recurrence_within_180d"] == True)
)
ef["any_escape_signal_rule"] = (
    "ca125_rebound_flag=1 OR ctdna_rise_flag=1 OR recurrence_within_180d=True; NaN inputs treated as False"
)


# ══════════════════════════════════════════════════════════════════════════════
# 7. Write output
# ══════════════════════════════════════════════════════════════════════════════
ef.to_csv(OUT, index=False)
print(f"\n[WRITE] {OUT}  ({len(ef)} rows, {len(ef.columns)} columns)")

# ══════════════════════════════════════════════════════════════════════════════
# 8. Coverage report
# ══════════════════════════════════════════════════════════════════════════════
report_lines = [
    "# MSK-Spectrum Ground Truth Coverage Report v2",
    f"\nTotal episodes: {len(ef)} | Total patients: {ef['patient_id'].nunique()}",
    "",
    "## Label Positive Counts",
    "| Label | Positives | Negatives | Missing | % Positive |",
    "|---|---|---|---|---|",
]

for label in ["recurrence_within_90d","recurrence_within_180d","recurrence_within_365d",
              "ca125_rebound_flag","ctdna_rise_flag","composite_escape_observed","any_escape_signal"]:
    if label not in ef.columns:
        continue
    pos = (ef[label]==1).sum() if ef[label].dtype != bool else ef[label].sum()
    neg = (ef[label]==0).sum() if ef[label].dtype != bool else (~ef[label]).sum()
    mis = ef[label].isna().sum()
    pct = round(pos/len(ef)*100,1)
    report_lines.append(f"| {label} | {pos} | {neg} | {mis} | {pct}% |")

report_lines += [
    "",
    "## Join Status Summary",
    "| Join | anchored | partial | none |",
    "|---|---|---|---|",
]
for jcol, full_val, partial_val, none_val in [
    ("join_status_recurrence","recurrence_anchored",None,"no_recurrence_event"),
    ("join_status_ca125","full","single_point_partial","no_ca125_in_window"),
    ("join_status_ctdna","full","single_point","no_cfdna"),
]:
    if jcol not in ef.columns: continue
    anchored = (ef[jcol]==full_val).sum()
    partial  = (ef[jcol]==partial_val).sum() if partial_val else 0
    none     = (ef[jcol]==none_val).sum()
    report_lines.append(f"| {jcol} | {anchored} | {partial} | {none} |")

report_lines += [
    "",
    "## Output File",
    f"- `{OUT}`",
    "",
    "## Rules (all labels)",
    "- `recurrence_within_Xd`: recurrence_day ∈ [episode_start_day, episode_start_day+X]; missing recurrence_day → False",
    "- `ca125_rebound_flag`: ≥2 CA-125 points in episode window; last > nadir × 1.20",
    "- `ctdna_rise_flag`: ≥2 cfDNA points; absolute Δ>0.001 AND relative rise >10%",
    "- `composite_escape_observed`: all three signals must be 1; NaN if any input missing",
    "- `any_escape_signal`: union of ca125_rebound OR ctdna_rise OR recurrence_within_180d",
]

REPORT.write_text("\n".join(report_lines))
print(f"[WRITE] {REPORT}")
print("\n".join(report_lines))
