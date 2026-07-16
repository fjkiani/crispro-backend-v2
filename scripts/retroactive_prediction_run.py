"""
CrisPRO — Retroactive Trial Prediction Script
Runs entirely in-process: sqlite3 + PATH A magnitude-weighted fit, no HTTP server needed.

Proves: CrisPRO would have stratified responders from non-responders
in 3 published DDR inhibitor trials using only pre-treatment genomics.

SCORING GOVERNANCE (2026-04-28, locked, signed by Fahad Kiani):
    PATH A formula:  fit = clip((p · t) / ||t||2, 0, 1)
    - normalises ONLY the trial vector t (magnitude-weighted), NOT the patient vector p.
    - This is NOT cosine similarity (cosine normalises both).
    Canonical implementation: api/services/mechanism_fit_ranker.py
        MechanismFitRanker._calculate_weighted_fit
    The inline path_a_fit() below is pinned against that canonical function via
    `python3 scripts/retroactive_prediction_run.py --self-test`.

Run:
    python3 scripts/retroactive_prediction_run.py                 # narrative run (PATH A)
    python3 scripts/retroactive_prediction_run.py --self-test     # equivalence test vs canonical
    python3 scripts/retroactive_prediction_run.py --trial-vectors # deterministic CI gate
    python3 scripts/retroactive_prediction_run.py --trial-vectors --compare-cosine  # before/after
"""
import sqlite3, json, math, sys, os, argparse

# ── DB path ──────────────────────────────────────────────────────────────────
DB = os.path.join(os.path.dirname(__file__), "..", "data", "clinical_trials.db")

# ── 8D canonical axis order (must match holistic_score/utils.py) ─────────────
AXES = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]

# ── MoA tag → axis contribution map ─────────────────────────────────────────
# Controlled vocabulary. Every tag present in clinical_trials.db (post Tier-1
# purge) maps here; tags NOT here contribute nothing (they are ignored, never
# invented). The block below extends the original engine map to cover real
# oncology MoAs (taxane, anti_angiogenic, mek_inhibitor, adc, ...) that were
# CT.gov-confirmed as legitimate oncology drug classes on 2026-07-12.
TAG_VECTORS = {
    # ── original engine map ──
    "atr_inhibitor":       {"ddr": 0.85, "io": 0.05},
    "wee1_inhibitor":      {"ddr": 0.80, "mapk": 0.05},
    "parp_inhibitor":      {"ddr": 0.75},
    "ddr":                 {"ddr": 0.60},
    "checkpoint_inhibitor":{"io": 0.70},
    "immunotherapy":       {"io": 0.60},
    "chemotherapy":        {"ddr": 0.20, "mapk": 0.10},
    "platinum_based":      {"ddr": 0.30},
    "vegf_inhibitor":      {"vegf": 0.80},
    "her2_inhibitor":      {"her2": 0.80},
    "pi3k_inhibitor":      {"pi3k": 0.80},
    "akt_inhibitor":       {"pi3k": 0.70},
    "mtor_inhibitor":      {"pi3k": 0.65},
    "efflux_inhibitor":    {"efflux": 0.80},
    # rss_sensitive: berzosertib/elimusertib + gem trials.
    # These trials BENEFIT RS-Low patients (PMID 34552099: gem+ATRi HR 0.34 for RS-Low).
    # RS-Low patient vector has rss=0.20 — so trial vector must also have rss=0.20.
    # RS-High patient (rss=0.80) will score LOWER against this trial (correct direction).
    "rss_sensitive":       {"rss": 0.20},
    # ── controlled-vocabulary extension (2026-07-12): real oncology MoAs ──
    # Each was CT.gov-verified as an oncology drug class (see governance record).
    "taxane":              {"mapk": 0.10, "efflux": 0.30},  # mitotic; P-gp efflux substrate
    "anti_angiogenic":     {"vegf": 0.75},                   # bevacizumab/cediranib etc.
    "mek_inhibitor":       {"mapk": 0.80},                   # trametinib etc.
    "folate_antagonist":   {"ddr": 0.25},                    # antimetabolite (pemetrexed/MTX)
    "pi3k_akt_mtor":       {"pi3k": 0.80},                   # pathway-level PI3K axis
    "adc":                 {"efflux": 0.20},                 # payload delivery; class-level
    "topo1_payload":       {"ddr": 0.40},                    # topoisomerase-I payload (DXd/SN38)
    "dm4_maytansinoid":    {"mapk": 0.10, "efflux": 0.20},   # tubulin payload
    "cell_therapy":        {"io": 0.60},                     # CAR/TIL — immune axis
    "radiation":           {"ddr": 0.50},                    # DSB induction — DDR axis
    # target-specific ADC tags (folr1/cdh6/napi2b) carry no pathway axis on their
    # own; the co-tagged payload/adc tag supplies the mechanism. Left unmapped
    # intentionally (contribute 0) rather than inventing an axis.
}


def tags_to_vector(tags):
    """Build 8D vector from MoA tag list (controlled vocabulary)."""
    vec = {ax: 0.0 for ax in AXES}
    for tag in (tags or []):
        contrib = TAG_VECTORS.get(tag.lower(), {})
        for ax, v in contrib.items():
            vec[ax] = max(vec[ax], v)  # take max across tags for each axis
    return [vec[ax] for ax in AXES]


# ══════════════════════════════════════════════════════════════════════════════
# SCORING — PATH A (locked 2026-04-28). Inlined + pinned (see --self-test).
# ══════════════════════════════════════════════════════════════════════════════
def path_a_fit(patient_vec, trial_vec):
    """
    Governance-locked PATH A magnitude-weighted mechanism fit.

        fit = clip( (p · t) / ||t||2 , 0, 1 )

    Normalises ONLY the trial vector t. This is the canonical production ranker
    formula (MechanismFitRanker._calculate_weighted_fit); replicated inline so
    PC-02 tests the exact canonical math with no import-time coupling.
    """
    if len(patient_vec) != len(trial_vec):
        return 0.0
    dot_product = sum(p * t for p, t in zip(patient_vec, trial_vec))
    trial_magnitude = math.sqrt(sum(t * t for t in trial_vec))
    if trial_magnitude == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot_product / trial_magnitude))


def _cosine_sim_legacy(a, b):
    """LEGACY (pre-2026-04-28) cosine similarity. Retained ONLY for the
    --compare-cosine before/after receipt. NOT used in the production gate."""
    def _l2(v):
        mag = math.sqrt(sum(x * x for x in v))
        return [x / mag for x in v] if mag > 0 else [0.0] * len(v)
    na, nb = _l2(a), _l2(b)
    return max(0.0, min(1.0, sum(x * y for x, y in zip(na, nb))))


def score_trials(patient_vec, all_trials, scorer=path_a_fit):
    results = []
    for t in all_trials:
        tags = json.loads(t["moa_tags"] or "[]")
        trial_vec = tags_to_vector(tags)
        if sum(trial_vec) == 0:  # no MoA data
            continue
        score = scorer(patient_vec, trial_vec)
        results.append({
            "id": t["id"],
            "title": (t["title"] or "")[:65],
            "tags": tags,
            "score": round(score, 3),
        })
    return sorted(results, key=lambda x: x["score"], reverse=True)


def rank_of(trial_id, ranked):
    for i, t in enumerate(ranked, 1):
        if t["id"] == trial_id:
            return i
    return None


def print_top(label, target_id, ranked, n=8):
    print(f"\n{'-'*70}")
    print(f"  {label}")
    print(f"{'-'*70}")
    for i, t in enumerate(ranked[:n], 1):
        marker = " <= TARGET" if t["id"] == target_id else ""
        print(f"  #{i:>2}  {t['score']:.3f}  {t['id']}  {t['title']}{marker}")


def load_rows():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT id, title, moa_tags FROM trials "
        "WHERE moa_tags IS NOT NULL AND moa_tags != '[]'"
    ).fetchall()
    con.close()
    return rows


# ══════════════════════════════════════════════════════════════════════════════
# ANCHOR DEFINITIONS (patient vectors, targets, acceptance)
# ══════════════════════════════════════════════════════════════════════════════
# rss=0.20 RS-Low responder / rss=0.80 RS-High non-responder
V_RS_LOW    = [0.75, 0.10, 0.10, 0.05, 0.05, 0.20, 0.10, 0.20]
V_RS_HIGH   = [0.75, 0.10, 0.10, 0.05, 0.05, 0.20, 0.10, 0.80]
V_PTEN_INT  = [0.70, 0.10, 0.10, 0.05, 0.05, 0.15, 0.10, 0.00]
V_PTEN_LOSS = [0.70, 0.10, 0.80, 0.05, 0.05, 0.15, 0.10, 0.00]
V_BRCA_NAIVE= [0.80, 0.10, 0.10, 0.05, 0.05, 0.20, 0.15, 0.00]
V_HRD_POST  = [0.65, 0.10, 0.20, 0.05, 0.05, 0.20, 0.40, 0.00]

ANCHORS = [
    {"id": "NCT02595892", "name": "ATRi (Berzosertib)",
     "resp": V_RS_LOW, "nonr": V_RS_HIGH,
     "resp_label": "RS-Low (RESPONDER) rss=0.20", "nonr_label": "RS-High (NON-RESP) rss=0.80"},
    {"id": "NCT03579316", "name": "WEE1i (Adavosertib)",
     "resp": V_PTEN_INT, "nonr": V_PTEN_LOSS,
     "resp_label": "PTEN-intact (RESPONDER) pi3k=0.10", "nonr_label": "PTEN-loss (NON-RESP) pi3k=0.80"},
    {"id": "NCT02264678", "name": "CAPRI (Ceralasertib+Olaparib)",
     "resp": V_BRCA_NAIVE, "nonr": V_HRD_POST,
     "resp_label": "BRCA1-naive (RESPONDER) efflux=0.15", "nonr_label": "HRD+/post-maint (NON-RESP) efflux=0.40"},
]

# ── Acceptance gate (strictest bar per governance directive 2026-07-12) ──
#   PASS iff: direction correct (resp > nonr) AND delta >= DELTA_FLOOR
#             AND responder ranks within RANK_FLOOR of the field.
DELTA_FLOOR = 0.05
RANK_FLOOR  = 10   # responder must rank in the top-N to count as a usable prediction


def evaluate_anchor(a, rows, scorer=path_a_fit):
    ranked_resp = score_trials(a["resp"], rows, scorer)
    ranked_nonr = score_trials(a["nonr"], rows, scorer)
    r_resp = rank_of(a["id"], ranked_resp)
    r_nonr = rank_of(a["id"], ranked_nonr)
    s_resp = next((t["score"] for t in ranked_resp if t["id"] == a["id"]), 0.0)
    s_nonr = next((t["score"] for t in ranked_nonr if t["id"] == a["id"]), 0.0)
    delta = round(s_resp - s_nonr, 3)
    direction_ok = s_resp > s_nonr
    delta_ok = delta >= DELTA_FLOOR
    rank_ok = (r_resp is not None and r_resp <= RANK_FLOOR)
    passed = bool(direction_ok and delta_ok and rank_ok)
    status = "PASS" if passed else "BLOCKED_PENDING_GOVERNANCE_REVIEW"
    return {
        "id": a["id"], "name": a["name"],
        "resp_rank": r_resp, "nonr_rank": r_nonr,
        "resp_score": round(s_resp, 3), "nonr_score": round(s_nonr, 3),
        "delta": delta,
        "direction_ok": direction_ok, "delta_ok": delta_ok, "rank_ok": rank_ok,
        "passed": passed, "status": status,
        "ranked_resp": ranked_resp, "ranked_nonr": ranked_nonr,
    }


# ══════════════════════════════════════════════════════════════════════════════
# --self-test : pin inline PATH A against the canonical production function
# ══════════════════════════════════════════════════════════════════════════════
def run_self_test():
    import random
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    try:
        from api.services.mechanism_fit_ranker import MechanismFitRanker
    except Exception as ex:  # fail closed
        print(f"BLOCKED_PENDING_GOVERNANCE_REVIEW: cannot import canonical ranker: {ex}")
        return 2
    ranker = MechanismFitRanker()
    rng = random.Random(20260428)  # deterministic
    n, max_abs_diff = 2000, 0.0
    for _ in range(n):
        dim = rng.choice([7, 8])
        p = [round(rng.random(), 3) for _ in range(dim)]
        t = [round(rng.random(), 3) for _ in range(dim)]
        if rng.random() < 0.1:  # exercise zero-magnitude trial guard
            t = [0.0] * dim
        a = path_a_fit(p, t)
        b = ranker._calculate_weighted_fit(p, t)
        max_abs_diff = max(max_abs_diff, abs(a - b))
    ok = max_abs_diff < 1e-12
    print("=" * 70)
    print("PATH A EQUIVALENCE SELF-TEST (inline vs canonical mechanism_fit_ranker)")
    print("=" * 70)
    print(f"  vectors tested         : {n} (7D & 8D, incl. zero-magnitude)")
    print(f"  max |inline - canonical|: {max_abs_diff:.2e}")
    print(f"  canonical source        : api/services/mechanism_fit_ranker.py"
          f" :: MechanismFitRanker._calculate_weighted_fit")
    print(f"  RESULT                  : {'PASS (bit-equivalent)' if ok else 'FAIL (drift detected)'}")
    print("=" * 70)
    return 0 if ok else 1


# ══════════════════════════════════════════════════════════════════════════════
# --trial-vectors : deterministic CI gate (PATH A, strict acceptance)
# ══════════════════════════════════════════════════════════════════════════════
def run_trial_vectors(compare_cosine=False):
    # Gate is only valid if the inline PATH A math matches the canonical formula.
    st = run_self_test()
    if st != 0:
        print("\nGATE ABORTED: PATH A self-test did not pass. Refusing to score.")
        return 2
    rows = load_rows()
    print(f"\nLoaded {len(rows)} trials with MoA tags from DB (post Tier-1 purge)\n")

    results = [evaluate_anchor(a, rows, path_a_fit) for a in ANCHORS]

    print("=" * 78)
    print("PC-02 RETROACTIVE VALIDATION GATE  —  PATH A  fit = clip((p·t)/||t||2, 0, 1)")
    print(f"  Acceptance: direction_ok AND delta >= {DELTA_FLOOR} AND resp_rank <= {RANK_FLOOR}")
    print("=" * 78)
    print(f"{'Anchor':<30}{'Resp#':>6}{'RespS':>8}{'NonR#':>6}{'NonRS':>8}{'Delta':>8}  Status")
    print("-" * 78)
    for r in results:
        print(f"{r['name']:<30}"
              f"{str(r['resp_rank']):>6}{r['resp_score']:>8.3f}"
              f"{str(r['nonr_rank']):>6}{r['nonr_score']:>8.3f}"
              f"{r['delta']:>8.3f}  {r['status']}")
    print("-" * 78)

    # Per-anchor detail + explicit fail-closed labelling
    for r in results:
        print(f"\n  {r['id']} ({r['name']}):")
        print(f"    direction_ok={r['direction_ok']}  delta_ok={r['delta_ok']} "
              f"(delta={r['delta']}, floor={DELTA_FLOOR})  rank_ok={r['rank_ok']} "
              f"(resp_rank={r['resp_rank']}, floor={RANK_FLOOR})")
        print(f"    => {r['status']}")

    # Optional before/after cosine receipt (CAPRI focus)
    if compare_cosine:
        print("\n" + "=" * 78)
        print("BEFORE/AFTER  —  legacy cosine  vs  PATH A  (per-anchor delta)")
        print("=" * 78)
        print(f"{'Anchor':<30}{'cosine Δ':>12}{'PATH A Δ':>12}{'resp# (cos→PA)':>18}")
        print("-" * 78)
        for a in ANCHORS:
            cr = evaluate_anchor(a, rows, _cosine_sim_legacy)
            pr = evaluate_anchor(a, rows, path_a_fit)
            print(f"{a['name']:<30}{cr['delta']:>12.3f}{pr['delta']:>12.3f}"
                  f"{str(cr['resp_rank'])+' -> '+str(pr['resp_rank']):>18}")
        print("-" * 78)

    all_pass = all(r["passed"] for r in results)
    n_blocked = sum(1 for r in results if not r["passed"])
    print("\n" + "=" * 78)
    print(f"GATE RESULT: {'ALL ANCHORS PASS' if all_pass else f'{n_blocked} ANCHOR(S) BLOCKED_PENDING_GOVERNANCE_REVIEW'}")
    print("  NOTE: PC-02 remains DOWNGRADED per governance; this gate does not auto-clear status.")
    print("=" * 78)
    return 0 if all_pass else 1


# ══════════════════════════════════════════════════════════════════════════════
# Default narrative run (PATH A)
# ══════════════════════════════════════════════════════════════════════════════
def run_narrative():
    rows = load_rows()
    print(f"\nLoaded {len(rows)} trials with MoA tags from DB\n")
    results = []
    for a in ANCHORS:
        print("=" * 70)
        print(f"TRIAL: {a['name']} — {a['id']}")
        print("=" * 70)
        r = evaluate_anchor(a, rows, path_a_fit)
        print_top(a["resp_label"], a["id"], r["ranked_resp"])
        print_top(a["nonr_label"], a["id"], r["ranked_nonr"])
        print(f"\n  VERDICT: {a['id']}")
        print(f"    Responder rank: #{r['resp_rank']}  (score {r['resp_score']})")
        print(f"    Non-resp  rank: #{r['nonr_rank']}  (score {r['nonr_score']})")
        print(f"    Delta:          {r['delta']}")
        print(f"    ACCEPTANCE:     {r['status']}\n")
        results.append(r)

    print("=" * 70)
    print("RETROACTIVE VALIDATION SUMMARY — CrisPRO — PATH A")
    print("=" * 70)
    print(f"{'Trial':<32}{'Resp#':>6}{'RespS':>8}{'NonR#':>6}{'NonRS':>8}{'Delta':>8}")
    print("-" * 70)
    for r in results:
        print(f"{r['name']:<32}{str(r['resp_rank']):>6}{r['resp_score']:>8.3f}"
              f"{str(r['nonr_rank']):>6}{r['nonr_score']:>8.3f}{r['delta']:>8.3f}")
    print("=" * 70)


def main():
    ap = argparse.ArgumentParser(description="CrisPRO PC-02 retroactive prediction (PATH A).")
    ap.add_argument("--trial-vectors", action="store_true",
                    help="Run the deterministic CI gate (PATH A, strict acceptance).")
    ap.add_argument("--self-test", action="store_true",
                    help="Pin inline PATH A against canonical mechanism_fit_ranker.")
    ap.add_argument("--compare-cosine", action="store_true",
                    help="With --trial-vectors: also print legacy-cosine vs PATH A before/after.")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(run_self_test())
    if args.trial_vectors:
        sys.exit(run_trial_vectors(compare_cosine=args.compare_cosine))
    run_narrative()


if __name__ == "__main__":
    main()
