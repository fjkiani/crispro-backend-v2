"""
Dual-strata CRC early-tumour-shrinkage (ETS30) benchmarks for the efficacy orchestrator.

WHY THIS MODULE EXISTS
----------------------
The 1L metastatic CRC control-arm benchmark is not one number. It is two, because
two different estimands are available and they answer different questions:

  GOLD_KRAS_STRATUM            PRIME 309 control arm, FOLFOX alone, *measured*
                               KRAS exon-2 mutant, Week-8 ETS30. n = 80.
                               This is the biomarker-matched benchmark.

  ALL_COMERS_BACKBONE_STRATUM  HORIZON III (78) and EFC5505 (136), plus the PRIME
                               309 control arm as reference: 1L metastatic,
                               FOLFOX-based backbone, day-56 ETS30, no genotype
                               stratification. n = 638 + 404 + 219.
                               This is the backbone-matched benchmark.

An attempt was made to collapse these into one by imputing KRAS status onto the
1,124 un-genotyped patients in deposits 78 and 136. It failed, and the failure is
recorded in the committed payload rather than hidden:

  * RandomForest AUC 0.5329 and XGBoost AUC 0.4946 against a permutation null of
    0.4991 (p = 0.134) on 866 genotyped PRIME 309 subjects, using a 12-feature
    baseline set richer than either target deposit can supply.
  * Inside PRIME, where truth is known, the imputed mutant subgroup reproduced the
    ALL-COMERS rate (28.75 percent) rather than the true mutant rate
    (the WITHDRAWN single-reader 21.25 percent, msi_matched false, since
    superseded by the reader pair 21.52/26.58 on paired n=79). The bridge
    transports prevalence, not genotype.
  * The mandated Gold-versus-Expanded delta was +16.6877 pp against a 3 pp
    admission threshold, rejecting on 4 of 4 reader x model combinations.

Method note: this was supervised RandomForest / XGBoost classification. MICE was
NOT used; MICE-style and BRAF-based inference were rejected earlier on a
missing-at-random violation and must not be reintroduced.

CONTRACT
--------
* The two strata are NEVER pooled, averaged, or returned as a single benchmark.
* No imputed-KRAS benchmark is ever served by any route.
* The bevacizumab null-signal is never served without its confidence interval.
* Read-level concordance figures that have not been reproduced from the deposit
  are never served.

This surfaces evidence WITHOUT collapsing estimands. It is not vaccine validation
and it is not an efficacy claim for any investigational product.
"""
import json
import os
from typing import Any, Dict, FrozenSet, List, Optional

# --- Invariants ---------------------------------------------------------------
STRATA_NEVER_POOLED: bool = True          # HARD INVARIANT — never flip to False.
IMPUTED_KRAS_NEVER_SERVED: bool = True    # HARD INVARIANT — never flip to False.
BEV_SIGNAL_REQUIRES_INTERVAL: bool = True  # HARD INVARIANT — never flip to False.

GOLD = "GOLD_KRAS_STRATUM"
ALL_COMERS = "ALL_COMERS_BACKBONE_STRATUM"

# Genotype tokens that route to the biomarker-matched stratum.
_MUTANT_TOKENS: FrozenSet[str] = frozenset(
    {"MUTANT", "MUT", "KRAS_MUT", "KRAS_MUTANT", "POSITIVE", "POS"}
)
# Genotype tokens that route to the backbone-matched fallback.
_UNKNOWN_TOKENS: FrozenSet[str] = frozenset(
    {"", "UNKNOWN", "UNK", "NOT_TESTED", "NOTTESTED", "INDETERMINATE",
     "FAILED", "FAILURE", "PENDING", "NA", "N/A", "NONE"}
)
# Wild-type is NOT served from either stratum: the gold stratum is mutant-only and
# the all-comers stratum is a mixture. A WT-specific benchmark exists in the
# frozen baseline artifact but is out of scope for this accessor.
_WILDTYPE_TOKENS: FrozenSet[str] = frozenset(
    {"WT", "WILDTYPE", "WILD_TYPE", "WILD-TYPE", "NEGATIVE", "NEG"}
)

# Any of these substrings in a served payload means an imputed genotype leaked.
IMPUTATION_MARKERS: FrozenSet[str] = frozenset(
    {
        "IMPUTED_hard_mutant_ets30",
        "IMPUTED_soft_weighted_ets30_pct",
        "EXPANDED_gold_plus_imputed",
        "expanded_synthetic",
        "imputed_mutant",
        "imputed_hard",
        "imputed_soft",
        "probabilistically_imputed",
    }
)

# Read-level concordance metrics that must not be served. The PACCE 64.5 percent
# figure is included because it could not be located in this backend or in any
# artifact of the CRC workstream; an unlocatable metric cannot be validated, so it
# is denied rather than silently trusted.
CONCORDANCE_DENYLIST: FrozenSet[str] = frozenset(
    {
        "pacce_concordance_64_5",
        "pacce_central_local_discordance",
        "pacce_64_5",
        "respeval_rstype_concordance",
    }
)

_DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
_STRATA_FILE = os.path.join(_DATA_DIR, "crc_ets_dual_strata.json")

_TARGET_TRIAL_TOKENS: FrozenSet[str] = frozenset(
    {"BREAK CRC-001", "BREAK-CRC-001", "BREAKCRC001", "NCT06934538"}
)


class StrataInvariantError(RuntimeError):
    """Raised when a hard invariant of this module would be violated."""


def _load_source() -> Dict[str, Any]:
    """Load the committed dual-strata payload. Fail loudly if absent."""
    if not os.path.exists(_STRATA_FILE):
        raise StrataInvariantError(
            f"dual-strata source artifact missing: {_STRATA_FILE}. "
            "Regenerate with kras_07_emit_strata_payload.py; do not hand-write it."
        )
    with open(_STRATA_FILE, "r") as fh:
        return json.load(fh)


def _normalise(status: Optional[str]) -> str:
    return str(status or "").strip().upper().replace(" ", "_")


def resolve_ets_benchmark(
    kras_status: Optional[str],
    msi_status: Optional[str] = None,
    disease: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Route a patient to the correct ETS30 control benchmark.

    MUTANT  -> GOLD_KRAS_STRATUM (biomarker-matched, n = 80)
    UNKNOWN -> ALL_COMERS_BACKBONE_STRATUM (backbone-matched, n = 638/404/219)
    WILDTYPE-> served as out-of-scope, with the reason, not silently downgraded.

    The returned payload always carries ``stratum``, ``fallback_applied``,
    ``pooled`` (always False) and the stratum's precision warning. It never
    carries an imputed-genotype estimate.
    """
    src = _load_source()
    status = _normalise(kras_status)

    out: Dict[str, Any] = {
        "schema_version": src["schema_version"],
        "setting": src["setting"],
        "endpoint": src["endpoint"],
        "kras_status_received": kras_status,
        "kras_status_normalised": status or None,
        "msi_status_received": msi_status,
        "pooled": False,
        "imputation_offered": False,
        "imputation_prohibited_reason": src["IMPUTATION_PROHIBITED"]["verdict"],
        "source_adjudication": src["source_adjudication"],
        "delivery_gate": src["delivery_gate"],
    }

    if status in _MUTANT_TOKENS:
        s = src[GOLD]
        out.update({
            "stratum": GOLD,
            "fallback_applied": False,
            "benchmark_ets30_pct": s["ets30_pct"],
            "n": s["n"],
            "ci95_pct": s["ci95_pct"],
            "trial": s["trial"],
            "arm": s["arm"],
            "genotype": s["genotype"],
            "primary_reader": s["primary_reader"],
            "reader_sensitivity": s["reader_sensitivity"],
            "precision_warning": s["precision_warning"],
            "closed_to": s["closed_to"],
        })
    elif status in _UNKNOWN_TOKENS:
        s = src[ALL_COMERS]
        out.update({
            "stratum": ALL_COMERS,
            "fallback_applied": True,
            "fallback_reason": (
                "KRAS status unavailable. The biomarker-matched stratum is not "
                "applicable and genotype cannot be imputed (see "
                "imputation_prohibited_reason). Serving the backbone-matched "
                "benchmark, which is a prevalence-weighted mixture of mutant and "
                "wild-type patients and is NOT an estimate of the mutant stratum."
            ),
            "benchmark_ets30_per_deposit_rows": s["per_deposit_rows"],
            "range_withdrawn": s["range_withdrawn"],
            "between_trial_gap": s["between_trial_gap"],
            "usage": s["usage"],
            "precision_warning": (
                "this stratum is served as named per-deposit rows and has no "
                "interval and no pooled point. The three deposits are not "
                "comparable estimates of one quantity: one is a randomised control "
                "arm, one is a single-arm bevacizumab-containing deposit, and one "
                "is the placebo arm of a neuropathy-prevention trial. Quote a "
                "named deposit row with its own n and its own Wilson interval."
            ),
        })
    elif status in _WILDTYPE_TOKENS:
        out.update({
            "stratum": None,
            "fallback_applied": False,
            "out_of_scope": True,
            "out_of_scope_reason": (
                "KRAS wild-type has no benchmark in this accessor. The gold stratum "
                "is mutant-only by construction and the all-comers stratum is a "
                "mixture, so neither answers a wild-type question. Read the "
                "wild-type rate from the frozen 1L ETS baseline artifact instead."
            ),
        })
    else:
        out.update({
            "stratum": None,
            "fallback_applied": False,
            "out_of_scope": True,
            "out_of_scope_reason": (
                f"unrecognised KRAS status token {kras_status!r}. Refusing to guess. "
                "Send MUTANT, WILDTYPE, or UNKNOWN."
            ),
        })

    assert_not_pooled(out)
    assert_no_imputation(out)
    assert_no_interval(out)
    return out


def bevacizumab_null_signal(target_trial: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Return the bevacizumab null-signal block, but only for the target trial and
    only with its confidence interval attached.

    The point difference is +0.82 pp. The 95 percent interval on that difference
    runs -6.56 to +7.80 pp. Serving the point estimate alone would imply the
    bevacizumab effect on day-56 ETS30 is known to be nil, which these data do not
    establish -- so the interval is structurally inseparable from the estimate.
    """
    if not target_trial:
        return None
    token = _normalise(target_trial).replace("_", "-")
    if token not in {t.replace(" ", "-") for t in _TARGET_TRIAL_TOKENS}:
        return None

    src = _load_source()
    b = dict(src["BEVACIZUMAB_NULL_SIGNAL"])

    if BEV_SIGNAL_REQUIRES_INTERVAL and (
        b.get("diff_ci95_pp") is None or len(b.get("diff_ci95_pp") or []) != 2
    ):
        raise StrataInvariantError(
            "bevacizumab null-signal is missing its confidence interval; refusing "
            "to serve a bare point estimate."
        )
    b["evidence_grade"] = "NON_RANDOMISED_CROSS_TRIAL_CORROBORATION"
    b["pooling_licence"] = False
    return b


def read_level_concordance() -> Dict[str, Any]:
    """
    Return the read-level concordance disposition.

    Nothing is served as a validated number. The PACCE 64.5 percent metric could
    not be located in this backend or in the CRC workstream artifacts.

    STATUS CHANGE. The 262 and 264 figures were reproduced from the deposit table
    a_eendpt (flags ROSCR central x ROSLR investigator) by a parallel agent, whose
    2x2 cells recompute to the reported kappas (0.59846 and 0.71747). Status moved
    from QUARANTINED_UNREPRODUCED to
    REPRODUCED_BY_PARALLEL_AGENT_NOT_INDEPENDENTLY_VERIFIED.

    The status stops there, and served_as_validated stays False, for two reasons:

    1. The 2x2 cells are algebraically forced by the four summary figures they
       were presented to corroborate. Given n, both marginals and the observed
       agreement, exactly one table exists - verified by enumeration for both
       deposits. So the table matching the summaries is a tautology, not
       confirmation. What is genuinely independent is the coding-direction check,
       the SLD direction, the verbatim labels, the on-disk STUDYID identity and
       the stated filter chain.
    2. The reproducing artifact lives on the other agent's filesystem and cannot
       be hashed from here, and the deposit was not re-queried in this session.

    Servable with attribution. Not servable as verified by this service.
    """
    src = _load_source()
    block = dict(src["READ_LEVEL_CONCORDANCE"])
    block["served_as_validated"] = False
    block["denylist"] = sorted(CONCORDANCE_DENYLIST)
    return block


def assert_not_pooled(payload: Dict[str, Any]) -> None:
    """Guard the no-pooling invariant."""
    if not STRATA_NEVER_POOLED:
        raise StrataInvariantError("STRATA_NEVER_POOLED was flipped to False.")
    if payload.get("pooled") is True:
        raise StrataInvariantError(
            "a pooled CRC ETS benchmark was constructed. The gold KRAS stratum and "
            "the all-comers backbone stratum are different estimands and must never "
            "be combined."
        )
    if payload.get("stratum") == GOLD and payload.get("fallback_applied") is True:
        raise StrataInvariantError(
            "the gold stratum was reached through a fallback path; fallback is only "
            "valid into the all-comers stratum."
        )


def assert_no_imputation(payload: Dict[str, Any]) -> None:
    """Guard the no-imputed-genotype and no-denied-metric invariants."""
    if not IMPUTED_KRAS_NEVER_SERVED:
        raise StrataInvariantError("IMPUTED_KRAS_NEVER_SERVED was flipped to False.")
    hits = scan_for_imputation_leakage(payload)
    if hits:
        raise StrataInvariantError(
            f"imputed-genotype markers leaked into a served payload: {hits}"
        )
    denied = scan_for_denied_metric_keys(payload)
    if denied:
        raise StrataInvariantError(
            f"denied read-level concordance metrics leaked into a served payload: {denied}"
        )


def scan_for_imputation_leakage(obj: Any) -> List[str]:
    """
    Recursively scan a payload for imputed-genotype markers.

    Substring semantics are correct here: every IMPUTATION_MARKERS entry is a
    field name from the bridge artifact that only ever appears when an imputed
    estimate is actually being carried.
    """
    found: List[str] = []
    blob = json.dumps(obj, default=str)
    for marker in IMPUTATION_MARKERS:
        if marker in blob:
            found.append(marker)
    return sorted(found)


# Keys whose VALUE is a declaration of the denylist itself, not a served metric.
# Scanning these would make the quarantine notice trip its own guard.
_DENYLIST_DECLARATION_KEYS: FrozenSet[str] = frozenset({"denylist", "denied_keys"})


def scan_for_denied_metric_keys(obj: Any) -> List[str]:
    """
    Recursively scan for denied read-level concordance metrics carried as DICT KEYS.

    Key semantics, not substring semantics. A denied metric leaks when something
    serves ``{"pacce_64_5": 0.645}``. It does not leak when a quarantine notice
    names the metric in prose, or when the guard declares the denylist it enforces
    -- naming a thing you are refusing to serve is the opposite of serving it. The
    earlier substring implementation could not tell those apart and blocked its own
    disclosure.
    """
    found: List[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, val in node.items():
                if str(key) in CONCORDANCE_DENYLIST:
                    found.append(str(key))
                if str(key) in _DENYLIST_DECLARATION_KEYS:
                    continue
                _walk(val)
        elif isinstance(node, list):
            for val in node:
                _walk(val)

    _walk(obj)
    return sorted(set(found))


def load_crc_ets_dual_strata() -> Dict[str, Any]:
    """
    Reference-only accessor: return the whole committed dual-strata payload,
    including the recorded imputation failure and the concordance quarantine.
    """
    src = _load_source()
    src["pooled"] = False
    assert_not_pooled(src)
    return src


# ---------------------------------------------------------------------------
# Panel-disease resolution guard
# ---------------------------------------------------------------------------
#
# WHY THIS EXISTS
#
# api/services/pathway/panel_config.py::get_panel_for_disease() branches on
# ovarian / breast / prostate / melanoma / myeloma / sl_publication. There is no
# colorectal branch. A colorectal request therefore falls through to
# get_default_panel(), whose docstring reads "Get the default MM drug panel
# configuration" and which returns DEFAULT_MM_PANEL verbatim.
#
# Verified by identity comparison, not by reading the source:
#   get_panel_for_disease("colorectal") == DEFAULT_MM_PANEL  ->  True
#
# So a request with disease="colorectal" is scored against
#   ['BRAF inhibitor', 'MEK inhibitor', 'IMiD', 'Proteasome inhibitor', 'Anti-CD38']
# of which IMiD, Proteasome inhibitor and Anti-CD38 are plasma-cell-disorder
# classes with no role in MSS colorectal cancer.
#
# The fallback is SILENT. It emits no warning, and the response continues to
# report panel_disease == "colorectal", which is the request echo, not the panel
# that was served. That is the same failure shape as the CRC benchmark sitting
# below the Evo2 early return: a clean-looking response with a wrong internal.
#
# This function does NOT fix the panel. Inventing a colorectal drug panel here
# would be fabricating therapeutic content, which is worse than the defect. It
# records what was actually served so that a drug list from a colorectal query
# can never be presented as a colorectal ranking.
#
# The correct fix is upstream in panel_config.py and requires a clinically
# sourced MSS CRC panel. Until that exists, DRUG RANKINGS FROM THIS PATH ARE
# NOT DISEASE-SPECIFIC AND MUST NOT BE SERVED AS SUCH.

_MM_PANEL_SIGNATURE = (
    "BRAF inhibitor",
    "MEK inhibitor",
    "IMiD",
    "Proteasome inhibitor",
    "Anti-CD38",
)

_CRC_PANEL_SIGNATURE = (
    "5-fluorouracil",
    "capecitabine",
    "panitumumab",
    "cetuximab",
    "bevacizumab",
    "encorafenib",
)

_PANEL_BRANCHES = (
    "colorectal",
    "colon",
    "rectal",
    "ovarian",
    "breast",
    "prostate",
    "melanoma",
    "myeloma",
    "sl_publication",
)


def _panel_is(signature, names):
    """
    True when every served name belongs to the signature.

    Subset rather than prefix because options.limit_panel truncates from the
    front AND colorectal biomarker gating removes withheld drugs from the
    middle of the list. A prefix test would fail to recognise a gated CRC panel
    and would silently report it as an unidentified panel.
    """
    return bool(names) and all(n in signature for n in names)


def resolve_panel_disease_guard(requested_disease, panel, withheld=None, biomarker_gate_ok=None):
    """
    Record whether the served drug panel is actually specific to the requested
    disease, or a silent fallback.

    Args:
        requested_disease: the disease string the caller asked for.
        panel: the panel list that was actually scored (post biomarker gating).
        withheld: optional list of entries removed by biomarker gating. Included
            in panel identity so a gated panel is still identified as its branch,
            and reported separately so the served list is never confused with the
            branch content.

    Returns a dict for response.provenance["panel_disease_resolution"].
    Never raises: a guard that can break the response is a guard that gets removed.
    """
    try:
        req = str(requested_disease or "").strip()
        req_norm = req.lower().replace(" ", "_")
        names = tuple(str((d or {}).get("name") or "") for d in (panel or []))
        withheld_names = tuple(str((d or {}).get("name") or "") for d in (withheld or []))
        identity_names = names + withheld_names

        matched_branch = None
        for branch in _PANEL_BRANCHES:
            if branch in req_norm:
                matched_branch = branch
                break
        if matched_branch is None and req_norm in {"mm", "sl", "synthetic_lethality"}:
            matched_branch = "myeloma" if req_norm == "mm" else "sl_publication"
        if matched_branch is None and req_norm in {"crc", "mcrc"}:
            matched_branch = "colorectal"

        is_mm_panel = _panel_is(_MM_PANEL_SIGNATURE, identity_names)
        is_crc_panel = _panel_is(_CRC_PANEL_SIGNATURE, identity_names)

        # MM content served against a non-myeloma request is a fallback whether
        # or not the disease string matched a branch name. Matching a branch is
        # not proof the branch was served, so branch match alone is never
        # accepted as evidence of disease specificity.
        fallback = is_mm_panel and matched_branch != "myeloma"
        disease_specific = (matched_branch is not None) and (not fallback)

        if is_mm_panel:
            identity = "DEFAULT_MM_PANEL"
        elif is_crc_panel:
            identity = "DEFAULT_CRC_PANEL"
        elif not identity_names:
            identity = "EMPTY_PANEL"
        else:
            identity = "branch_panel"

        out = {
            "requested_disease": req or None,
            "matched_branch": matched_branch,
            "panel_names_served": list(names),
            "panel_names_withheld_by_biomarker_gate": list(withheld_names),
            "panel_is_disease_specific": bool(disease_specific),
            "silent_fallback_to_mm_panel": bool(fallback),
            "served_panel_identity": identity,
            "drug_ranking_interpretable_as_disease_specific": bool(disease_specific),
        }

        # A disease-specific panel whose biomarker gate did not run is not an
        # interpretable ranking. This is enforced here rather than at the call
        # site so no caller can report a gate-failed ranking as trustworthy.
        if biomarker_gate_ok is False:
            out["biomarker_gate_evaluated"] = False
            out["drug_ranking_interpretable_as_disease_specific"] = False
            out["reason_not_interpretable"] = (
                "the disease panel resolved correctly but the biomarker gate did not "
                "evaluate; eligibility is unproven for any gated agent"
            )
        elif biomarker_gate_ok is True:
            out["biomarker_gate_evaluated"] = True
        if fallback:
            out["reason"] = (
                "get_panel_for_disease() has no branch for this disease; it fell "
                "through to get_default_panel(), which returns DEFAULT_MM_PANEL. "
                "The served classes are multiple myeloma classes."
            )
            out["off_indication_classes"] = [
                n for n in names if n in ("IMiD", "Proteasome inhibitor", "Anti-CD38")
            ]
            out["required_fix"] = (
                "Add a clinically sourced panel branch in "
                "api/services/pathway/panel_config.py. Not fixable from this module "
                "without fabricating therapeutic content."
            )
            out["do_not_serve_as"] = (
                "a %s drug ranking" % (req or "disease-specific")
            )
        return out
    except Exception as exc:  # pragma: no cover - guard must never break a response
        return {
            "requested_disease": None,
            "guard_error": "%s: %s" % (type(exc).__name__, exc),
            "panel_is_disease_specific": False,
            "drug_ranking_interpretable_as_disease_specific": False,
        }


class RangeReintroducedError(RuntimeError):
    """Raised when a benchmark payload tries to serve an interval again."""


_RANGE_TOKENS = ("range", "interval", "span", "lower_upper", "min_max")


def assert_no_interval(payload: Dict[str, Any]) -> None:
    """ORDER 4 structural guard.

    The ALL_COMERS interval was withdrawn because an interval implies two
    comparable estimates of one quantity and invites the top to be quoted. This
    makes reintroducing it a crash rather than a review comment. Confidence
    intervals are exempt by name: they are a statement about one estimate, not a
    span between two deposits.
    """
    allowed = ("ci95", "ci_95", "wilson", "confidence", "diff_ci95_pp",
               "range_withdrawn", "ci_method")
    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                kl = str(k).lower()
                p = f"{path}.{k}" if path else str(k)
                if any(t in kl for t in _RANGE_TOKENS) and not any(
                        a in kl for a in allowed):
                    raise RangeReintroducedError(
                        f"ORDER 4: key {p!r} looks like a withdrawn ALL_COMERS "
                        f"interval. Serve named per-deposit rows.")
                walk(v, p)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                walk(v, f"{path}[{i}]")
    walk(payload)
