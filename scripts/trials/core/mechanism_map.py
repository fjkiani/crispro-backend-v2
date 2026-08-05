"""
Step C — Deterministic Mechanism Map
Maps investigational arm drug names → mechanism_class + 7D MoA vector.
No LLM. Pure regex keyword matching. Fast and free.
Priority: manual_zo_v1 > deterministic_v1 > llm_arm_aware_v1
"""
import re
from typing import Dict, Optional, Tuple

# ── Mechanism Map ─────────────────────────────────────────────────────────────
# Format: regex → (mechanism_class, partial_vector_overrides)
# Partial vectors: only specify non-zero dimensions.
# ADCs: ALL dimensions = 0.0 (surface antigen target, not pathway)

_ZERO_VEC = {"ddr": 0.0, "mapk": 0.0, "pi3k": 0.0, "vegf": 0.0, "her2": 0.0, "io": 0.0, "efflux": 0.0}


def _vec(**kwargs) -> Dict[str, float]:
    v = dict(_ZERO_VEC)
    v.update(kwargs)
    return v


MECHANISM_MAP: list = [
    # ── DDR: PARP inhibitors ──────────────────────────────────────────────────
    (r'\bolaparib\b',          'ddr_parp',    _vec(ddr=0.9)),
    (r'\bniraparib\b',         'ddr_parp',    _vec(ddr=0.9)),
    (r'\brucaparib\b',         'ddr_parp',    _vec(ddr=0.9)),
    (r'\btalazoparib\b',       'ddr_parp',    _vec(ddr=0.9)),
    (r'\bveliparib\b',         'ddr_parp',    _vec(ddr=0.8)),
    (r'\bfluzoparib\b',        'ddr_parp',    _vec(ddr=0.9)),
    (r'\bpamiparib\b',         'ddr_parp',    _vec(ddr=0.9)),
    (r'\bseniparib\b',         'ddr_parp',    _vec(ddr=0.9)),
    (r'\bfuzuloparib\b',       'ddr_parp',    _vec(ddr=0.9)),
    (r'\bHS.10502\b',          'ddr_parp',    _vec(ddr=0.8)),
    (r'\bSYN818\b',            'ddr_parp_atr',_vec(ddr=0.85)),
    (r'\bNUV-868\b',           'ddr_a2ar',    _vec(ddr=0.5, io=0.4)),
    # ── DDR: ATR inhibitors ──────────────────────────────────────────────────
    (r'\bceralasertib\b',      'ddr_atr',     _vec(ddr=0.8)),
    (r'\bberzosertib\b',       'ddr_atr',     _vec(ddr=0.8)),
    (r'\belimusertib\b',       'ddr_atr',     _vec(ddr=0.8)),
    (r'\bM4344\b',             'ddr_atr',     _vec(ddr=0.8)),
    (r'\bAZD6738\b',           'ddr_atr',     _vec(ddr=0.8)),
    (r'\bNUV-1511\b',          'ddr_atr',     _vec(ddr=0.8)),
    (r'\bCUSP06\b',            'ddr_atr',     _vec(ddr=0.8)),
    (r'\bIN10018\b',           'ddr_fak',     _vec(ddr=0.5, mapk=0.4)),
    # ── DDR: WEE1 inhibitors ─────────────────────────────────────────────────
    (r'\badavosertib\b',       'ddr_wee1',    _vec(ddr=0.8)),
    (r'\bAZD1775\b',           'ddr_wee1',    _vec(ddr=0.8)),
    (r'\bZN-c3\b',             'ddr_wee1',    _vec(ddr=0.8)),
    # ── DDR: CHK1/2 inhibitors ───────────────────────────────────────────────
    (r'\bprexasertib\b',       'ddr_chk1',    _vec(ddr=0.8)),
    (r'\bSRA737\b',            'ddr_chk1',    _vec(ddr=0.8)),
    # ── DDR: Other ───────────────────────────────────────────────────────────
    (r'\b2X-121\b',            'ddr_parp',    _vec(ddr=0.85)),  # PARP inhibitor
    (r'\bRP-3500\b',           'ddr_atr',     _vec(ddr=0.8)),
    (r'\bCamonsertib\b',       'ddr_atr',     _vec(ddr=0.8)),
    # ── ADC: FOLR1 — all zeros ───────────────────────────────────────────────
    (r'\bmirvetuximab\b',      'adc_folr1',   dict(_ZERO_VEC)),
    (r'\bIMGN853\b',           'adc_folr1',   dict(_ZERO_VEC)),
    (r'\brinatabart\b',        'adc_folr1',   dict(_ZERO_VEC)),
    (r'\brina.s\b',            'adc_folr1',   dict(_ZERO_VEC)),
    (r'\bFRα\b',               'adc_folr1',   dict(_ZERO_VEC)),
    # ── ADC: CDH6 — all zeros ────────────────────────────────────────────────
    (r'\braludotatug\b',       'adc_cdh6',    dict(_ZERO_VEC)),
    (r'\bR-DXd\b',             'adc_cdh6',    dict(_ZERO_VEC)),
    # ── ADC: NaPi2b — all zeros ──────────────────────────────────────────────
    (r'\bsofetabart\b',        'adc_napi2b',  dict(_ZERO_VEC)),
    (r'\bLifastuzumab\b',      'adc_napi2b',  dict(_ZERO_VEC)),
    # ── ADC: Trop2 — all zeros ───────────────────────────────────────────────
    (r'\bsacituzumab\b',       'adc_trop2',   dict(_ZERO_VEC)),
    (r'\bdatopotamab\b',       'adc_trop2',   dict(_ZERO_VEC)),
    (r'\bupifitamab\b',        'adc_ror1',    dict(_ZERO_VEC)),
    (r'\bRC88\b',              'adc_msln',    dict(_ZERO_VEC)),
    # ── ADC: HER2 ────────────────────────────────────────────────────────────
    (r'\bt-dxd\b',             'adc_her2',    _vec(her2=0.6)),
    (r'\btrastuzumab.derux',   'adc_her2',    _vec(her2=0.6)),
    (r'\bBL-B01D1\b',          'adc_egfr_her3',dict(_ZERO_VEC)),
    # ── ADC: Other ───────────────────────────────────────────────────────────
    (r'\bSYNB1811\b',          'adc_folr1',   dict(_ZERO_VEC)),
    (r'\bMRG004A\b',           'adc_trop2',   dict(_ZERO_VEC)),
    # ── VEGF ─────────────────────────────────────────────────────────────────
    (r'\bbevacizumab\b',       'vegf_anti',   _vec(vegf=0.9)),
    (r'\bcediranib\b',         'vegf_tki',    _vec(vegf=0.8)),
    (r'\baflibercept\b',       'vegf_trap',   _vec(vegf=0.8)),
    (r'\bramucirumab\b',       'vegf_anti',   _vec(vegf=0.8)),
    (r'\blenvatinib\b',        'vegf_tki',    _vec(vegf=0.7, mapk=0.3)),
    (r'\bcabozantinib\b',      'vegf_tki',    _vec(vegf=0.7, mapk=0.3)),
    (r'\bpazopanib\b',         'vegf_tki',    _vec(vegf=0.8)),
    (r'\bnintedan\b',          'vegf_tki',    _vec(vegf=0.7)),
    (r'\bregorafenib\b',       'vegf_tki',    _vec(vegf=0.7)),
    (r'\bRadspherin\b',        'rss_ip',      _vec(ddr=0.3, vegf=0.0)),  # IP alpha therapy
    # ── IO: PD-1/PD-L1 ───────────────────────────────────────────────────────
    (r'\bpembrolizumab\b',     'io_pd1',      _vec(io=0.9)),
    (r'\bnivolumab\b',         'io_pd1',      _vec(io=0.9)),
    (r'\batezolizumab\b',      'io_pdl1',     _vec(io=0.9)),
    (r'\bdurvalumab\b',        'io_pdl1',     _vec(io=0.9)),
    (r'\bavelumab\b',          'io_pdl1',     _vec(io=0.9)),
    (r'\bAK112\b',             'io_pd1_vegf', _vec(io=0.7, vegf=0.5)),
    (r'\bIVY940\b',            'io_pd1',      _vec(io=0.8)),
    # ── IO: CTLA-4 ───────────────────────────────────────────────────────────
    (r'\btremelimumab\b',      'io_ctla4',    _vec(io=0.7)),
    (r'\bipilimumab\b',        'io_ctla4',    _vec(io=0.7)),
    # ── IO: Other ────────────────────────────────────────────────────────────
    (r'\bOlvi-Vec\b',          'io_oncolytic',_vec(io=0.7, vegf=0.3)),
    # -- IO: therapeutic cancer vaccines (io_vaccine) ------------------------
    (r'\bPolyPEPI1018\b',      'io_vaccine',  _vec(io=0.6)),
    (r'\bELI-002\b',           'io_vaccine',  _vec(io=0.6)),
    # ── HER2 ─────────────────────────────────────────────────────────────────
    (r'\btrastuzumab\b',       'her2_ab',     _vec(her2=0.9)),
    (r'\bpertuzumab\b',        'her2_ab',     _vec(her2=0.8)),
    (r'\bzanidatamab\b',       'her2_bsab',   _vec(her2=0.9)),
    (r'\blapatinib\b',         'her2_tki',    _vec(her2=0.8)),
    (r'\bneratinib\b',         'her2_tki',    _vec(her2=0.8)),
    (r'\btucatinib\b',         'her2_tki',    _vec(her2=0.8)),
    # ── PI3K/AKT/mTOR ────────────────────────────────────────────────────────
    (r'\balpelisib\b',         'pi3k',        _vec(pi3k=0.9)),
    (r'\biperasertib\b',       'pi3k_akt',    _vec(pi3k=0.8)),
    (r'\bCapivasertib\b',      'pi3k_akt',    _vec(pi3k=0.8)),
    (r'\beverolimus\b',        'pi3k_mtor',   _vec(pi3k=0.7)),
    (r'\btemsirolimus\b',      'pi3k_mtor',   _vec(pi3k=0.7)),
    # ── MAPK ─────────────────────────────────────────────────────────────────
    (r'\bselumetinib\b',       'mapk_mek',    _vec(mapk=0.8)),
    (r'\btrametinib\b',        'mapk_mek',    _vec(mapk=0.8)),
    (r'\bbinimetinib\b',       'mapk_mek',    _vec(mapk=0.8)),
    (r'\bcobimetinib\b',      'mapk_mek',    _vec(mapk=0.8)),
    # ── Cell Therapy ─────────────────────────────────────────────────────────
    (r'\bFT536\b',             'nk_ip',       _vec(io=0.5)),
    (r'\bP-MUC1C\b',           'cart_muc1c',  _vec(io=0.5)),
    (r'\bMUC1C.ALLO\b',        'cart_muc1c',  _vec(io=0.5)),
    (r'\bcar.t\b',             'cart_other',  _vec(io=0.4)),
    (r'\bnk.cell\b',           'nk_other',    _vec(io=0.4)),
    # ── CDK4/6 ───────────────────────────────────────────────────────────────
    (r'\babemaciclib\b',       'cell_cycle_cdk46', _vec(mapk=0.2, pi3k=0.3)),
    (r'\bpalbociclib\b',       'cell_cycle_cdk46', _vec(mapk=0.2, pi3k=0.3)),
    (r'\bribociclib\b',        'cell_cycle_cdk46', _vec(mapk=0.2, pi3k=0.3)),
]

# ── Surface antigen prevalence in HGSOC (for ADC bucket ranking) ─────────────
ADC_SURFACE_ANTIGEN = {
    "adc_folr1":      ("FOLR1",   0.709),
    "adc_cdh6":       ("CDH6",    0.750),
    "adc_napi2b":     ("NaPi2b",  0.695),
    "adc_trop2":      ("Trop2",   0.548),
    "adc_her2":       ("HER2low", 0.350),
    "adc_msln":       ("MSLN",    0.320),
    "adc_ror1":       ("ROR1",    0.290),
    "adc_egfr_her3":  ("EGFR",    0.200),
}

# ── Mechanism class → moa_tags (for DB chips) ─────────────────────────────────
MECHANISM_CLASS_TO_TAGS = {
    "ddr_parp":          ["ddr", "parp_inhibitor"],
    "ddr_atr":           ["ddr", "atr_inhibitor"],
    "ddr_wee1":          ["ddr", "wee1_inhibitor"],
    "ddr_chk1":          ["ddr", "chk1_inhibitor"],
    "ddr_fak":           ["ddr", "fak_inhibitor"],
    "ddr_parp_atr":      ["ddr", "parp_inhibitor", "atr_inhibitor"],
    "ddr_a2ar":          ["ddr", "a2a_receptor"],
    "adc_folr1":         ["adc", "folr1_targeted"],
    "adc_cdh6":          ["adc", "cdh6_targeted"],
    "adc_napi2b":        ["adc", "napi2b_targeted"],
    "adc_trop2":         ["adc", "trop2_targeted"],
    "adc_her2":          ["adc", "her2_targeted"],
    "adc_msln":          ["adc", "mesothelin_targeted"],
    "adc_ror1":          ["adc", "ror1_targeted"],
    "adc_egfr_her3":     ["adc", "egfr_her3_targeted"],
    "vegf_anti":         ["anti_angiogenic", "vegf"],
    "vegf_tki":          ["anti_angiogenic", "vegf_tki"],
    "vegf_trap":         ["anti_angiogenic", "vegf"],
    "io_pd1":            ["io", "checkpoint_inhibitor", "pd1_pdl1"],
    "io_pdl1":           ["io", "checkpoint_inhibitor", "pd1_pdl1"],
    "io_ctla4":          ["io", "checkpoint_inhibitor", "ctla4"],
    "io_oncolytic":      ["io", "oncolytic_virus"],
    "io_vaccine":        ["io", "therapeutic_vaccine"],
    "io_pd1_vegf":       ["io", "checkpoint_inhibitor", "anti_angiogenic"],
    "her2_ab":           ["her2_targeted", "monoclonal_antibody"],
    "her2_bsab":         ["her2_targeted", "bispecific"],
    "her2_tki":          ["her2_targeted", "tki"],
    "pi3k":              ["pi3k_akt_mtor"],
    "pi3k_akt":          ["pi3k_akt_mtor", "akt_inhibitor"],
    "pi3k_mtor":         ["pi3k_akt_mtor", "mtor_inhibitor"],
    "mapk_mek":          ["mapk_ras", "mek_inhibitor"],
    "nk_ip":             ["cell_therapy", "nk_cell", "intraperitoneal"],
    "cart_muc1c":        ["cell_therapy", "car_t", "muc1_targeted"],
    "cart_other":        ["cell_therapy", "car_t"],
    "nk_other":          ["cell_therapy", "nk_cell"],
    "cell_cycle_cdk46":  ["cell_cycle", "cdk4_6_inhibitor"],
    "rss_ip":            ["rss", "intraperitoneal", "radiotherapy"],
}


def classify_by_drug_name(arm_investigational: str) -> Optional[Tuple[str, Dict[str, float], str]]:
    """
    Match investigational arm text against ALL MECHANISM_MAP regexes (max-merge).

    Evaluates every pattern against the input (often concatenated like
    "Nivolumab + Ipilimumab") and returns one tuple:
      (mechanism_class[+joined], max_merged_vector, matched_drugs joined by " + ")
    or None if no match.
    """
    if not arm_investigational:
        return None

    hits: list = []
    seen_drugs = set()
    for pattern, mech_class, vector in MECHANISM_MAP:
        matched = re.search(pattern, arm_investigational, re.IGNORECASE)
        if not matched:
            continue
        drug = matched.group(0)
        key = drug.lower()
        if key in seen_drugs:
            continue
        seen_drugs.add(key)
        hits.append((mech_class, dict(vector), drug))

    if not hits:
        return None

    # Element-wise max across all hits (7D/8D pad-safe)
    axes = set(_ZERO_VEC.keys())
    for _, vec, _ in hits:
        axes.update(vec.keys())
    merged = {k: 0.0 for k in axes}
    # Always expose rss for 8D consumers
    merged.setdefault("rss", 0.0)
    classes: list = []
    drugs: list = []
    for mech_class, vec, drug in hits:
        classes.append(mech_class)
        drugs.append(drug)
        for k, v in vec.items():
            merged[k] = max(float(merged.get(k, 0.0)), float(v))
        if mech_class == "rss_ip":
            merged["rss"] = max(float(merged.get("rss", 0.0)), 0.7)

    mech_joined = "+".join(dict.fromkeys(classes))
    drug_joined = " + ".join(drugs)
    return mech_joined, merged, drug_joined


def get_max_merged_vector(drug_names_list: list) -> Dict[str, float]:
    """
    Max-merge MoA across an explicit list of drug name strings.

    Each name is run through classify_by_drug_name; vectors are element-wise maxed.
    Returns a unified 8D-padded dict (ddr/mapk/pi3k/vegf/her2/io/efflux/rss).
    """
    axes = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]
    out = {k: 0.0 for k in axes}
    if not drug_names_list:
        return out
    for name in drug_names_list:
        hit = classify_by_drug_name(str(name or ""))
        if not hit:
            continue
        _, vec, _ = hit
        for k in axes:
            out[k] = max(out[k], float(vec.get(k, 0.0)))
        for k, v in vec.items():
            if k not in out:
                out[k] = float(v)
            else:
                out[k] = max(out[k], float(v))
    return out


def get_surface_antigen(mechanism_class: str) -> Optional[Tuple[str, float]]:
    """Return (antigen_name, hgsoc_prevalence) for ADC mechanisms, else None."""
    # Support joined classes from max-merge ("adc_folr1+io_pd1")
    for part in str(mechanism_class or "").split("+"):
        hit = ADC_SURFACE_ANTIGEN.get(part)
        if hit:
            return hit
    return None


def get_moa_tags(mechanism_class: str) -> list:
    """Return chip tags list for a mechanism_class (union across joined classes)."""
    tags: list = []
    seen = set()
    for part in str(mechanism_class or "").split("+"):
        for t in MECHANISM_CLASS_TO_TAGS.get(part, []):
            if t not in seen:
                seen.add(t)
                tags.append(t)
    return tags


# ── Multi-drug MAX-MERGE resolver ─────────────────────────────────────────────
# Canonical 8D trial vector is the per-axis MAX over every matched agent.

AXES_8D = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"]


def classify_all_by_drug_name(text: str) -> list:
    """Every MECHANISM_MAP hit in `text`, not just the first.

    Returns a list of (mechanism_class, moa_vector, matched_drug).
    """
    if not text:
        return []
    hits = []
    for pattern, mech_class, vector in MECHANISM_MAP:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            hits.append((mech_class, dict(vector), m.group(0)))
    return hits


def derive_trial_vector_8d(interventions) -> dict:
    """Derive the canonical 8D trial vector by per-axis MAX-MERGE.

    `interventions` is an iterable of CT.gov intervention/arm strings. Axes not
    present in MECHANISM_MAP's 7D vectors (currently `rss`) default to 0.0 and
    must be supplied by an explicit curated override, never inferred here.

    Returns {"vector_8d", "axis_drivers", "matched_drugs", "unmatched",
             "mechanism_classes"}.
    """
    if isinstance(interventions, str):
        interventions = [interventions]
    vec = {a: 0.0 for a in AXES_8D}
    drivers, matched, classes, unmatched = {}, [], [], []
    for text in interventions:
        hits = classify_all_by_drug_name(text)
        if not hits:
            unmatched.append(text)
            continue
        for mech_class, mv, drug in hits:
            if drug not in matched:
                matched.append(drug)
            if mech_class not in classes:
                classes.append(mech_class)
            for axis, val in mv.items():
                if val > vec.get(axis, 0.0):
                    vec[axis] = val
                    drivers[axis] = "%s->%s" % (drug, mech_class)
    return {
        "vector_8d": vec,
        "axis_drivers": drivers,
        "matched_drugs": matched,
        "mechanism_classes": classes,
        "unmatched": unmatched,
    }
