"""
Adjuvant reference strata for the efficacy orchestrator.

WHY THIS MODULE EXISTS
----------------------
The metastatic efficacy predictor (``EfficacyOrchestrator.predict``) is scoped to
the *metastatic* treatment setting (the mFOLFOX6 +/- bevacizumab backbone universe).
Some anchor trials — most importantly N0147 / Alliance-161 (NCT00079274) — are
ADJUVANT (stage III resected colon) trials. Adjuvant and metastatic anti-EGFR
effects REVERSE relative to each other (adjuvant cetuximab is numerically harmful
even in KRAS-WT: DFS HR ~1.21; metastatic RAS-WT anti-EGFR is beneficial: 1L PFS
HR ~0.73). Pooling an adjuvant result into a metastatic prediction would therefore
inject a sign-flipped signal and corrupt the metastatic estimate.

The engine's design choice is to treat a non-metastatic (adjuvant) setting as
OUT OF SCOPE for metastatic prediction (a Gate-1 failure). This module implements
the honest, correct integration the gate report deferred: it surfaces the adjuvant
trial as a **labeled reference stratum** that a caller can read on its own, while
guaranteeing — structurally — that it is NEVER merged into the metastatic
``predict()`` output.

CONTRACT (asserted by tests/audit/test_efficacy_adjuvant_non_pooling.py)
------------------------------------------------------------------------
* ``setting == "ADJUVANT"``
* ``pooled_into_metastatic is False`` (a hard, guarded invariant)
* ``predict()`` output never contains any adjuvant marker string.

This surfaces evidence WITHOUT pooling. It is not vaccine validation and it is not
a metastatic efficacy claim; it is a labeled adjuvant reference stratum.
"""
import json
import os
from typing import Any, Dict, FrozenSet

# --- Invariants ---------------------------------------------------------------
SETTING_ADJUVANT: str = "ADJUVANT"
POOLED_INTO_METASTATIC: bool = False  # HARD INVARIANT — never flip to True.
OUT_OF_SCOPE_REASON: str = (
    "Non-metastatic (adjuvant) setting is out-of-scope for the metastatic efficacy "
    "predictor (Gate-1 fail). Adjuvant vs metastatic anti-EGFR effects reverse sign, "
    "so pooling would corrupt the metastatic estimate."
)

# Directory holding the committed, verified adjuvant source artifacts.
_DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
_N0147_FILE = os.path.join(_DATA_DIR, "n0147_adjuvant_stratum.json")

# Marker strings that identify adjuvant/N0147 provenance. A metastatic prediction
# response must contain NONE of these. Used by the non-pooling leakage scan.
ADJUVANT_MARKERS: FrozenSet[str] = frozenset(
    {
        "N0147",
        "NCT00079274",
        "Alliance-161",
        "Allianc_2004_161",
        "Colorec_Allianc",
        "n0147_adjuvant_stratum",
        "adjuvant_reference_strata",
    }
)


def _load_n0147_source() -> Dict[str, Any]:
    """Load the committed N0147 adjuvant source artifact (verified extraction)."""
    if not os.path.exists(_N0147_FILE):
        raise FileNotFoundError(
            f"N0147 adjuvant stratum data file is missing: {_N0147_FILE}. "
            "The adjuvant reference stratum cannot be surfaced without it."
        )
    with open(_N0147_FILE, "r", encoding="utf-8") as fh:
        return json.load(fh)


def load_adjuvant_reference_strata() -> Dict[str, Any]:
    """
    Return the labeled adjuvant reference strata.

    The payload wraps each source stratum with the explicit, guarded labels
    (``setting``, ``pooled_into_metastatic``, ``out_of_scope_reason``) so that any
    consumer can see — without ambiguity — that this evidence sits OUTSIDE the
    metastatic prediction and must never be pooled into it.

    Returns:
        A dict of the form::

            {
                "setting": "ADJUVANT",
                "pooled_into_metastatic": False,
                "out_of_scope_reason": "...",
                "strata": [ { ...N0147 source payload... } ],
            }
    """
    n0147 = _load_n0147_source()
    payload = {
        "setting": SETTING_ADJUVANT,
        "pooled_into_metastatic": POOLED_INTO_METASTATIC,
        "out_of_scope_reason": OUT_OF_SCOPE_REASON,
        "strata": [n0147],
    }
    # Fail closed: never hand back a payload that violates the non-pooling contract.
    assert_not_pooled(payload)
    return payload


def assert_not_pooled(payload: Dict[str, Any]) -> None:
    """
    Guard the non-pooling invariant.

    Raises:
        ValueError: if the payload is not labeled ADJUVANT, or if it is (or could be
            interpreted as) pooled into the metastatic prediction.
    """
    setting = payload.get("setting")
    if setting != SETTING_ADJUVANT:
        raise ValueError(
            f"Adjuvant reference strata must be labeled setting='{SETTING_ADJUVANT}', "
            f"got {setting!r}."
        )
    pooled = payload.get("pooled_into_metastatic", None)
    if pooled is not False:  # must be exactly False, not just falsy
        raise ValueError(
            "Adjuvant reference strata violate the non-pooling invariant: "
            f"pooled_into_metastatic must be False, got {pooled!r}."
        )


def scan_for_adjuvant_leakage(obj: Any) -> list:
    """
    Recursively scan an arbitrary (JSON-serializable) object for adjuvant marker
    strings. Used to prove a metastatic prediction response carries no adjuvant data.

    Returns:
        A list of the marker strings found (empty list == no leakage).
    """
    found = set()

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            for marker in ADJUVANT_MARKERS:
                if marker in node:
                    found.add(marker)
        elif isinstance(node, dict):
            for k, v in node.items():
                _walk(k)
                _walk(v)
        elif isinstance(node, (list, tuple, set)):
            for item in node:
                _walk(item)

    _walk(obj)
    return sorted(found)
