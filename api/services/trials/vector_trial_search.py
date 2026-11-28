"""Named multi-vector clinical trial search over Qdrant (`crispro_trials_multivec_v2`).

Vectors per trial (UUID5 from nct_id):
  - semantic_768d  Cosine  — structured clinical text (injectable embedder)
  - mechanism_8d   Dot     — exact learned_signed_8d in SIGNED_AXIS_ORDER
  - moa_24d        Dot     — exact moa_24d_weights in MOA_24_CLASSES order

Anti-answer-key: patient_8d = [0]*8 → base_dot == 0.0 for all 609 trials.
Pure mechanism mode must match moa_609_ranker base_dot within 1e-6.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from api.services.rag_pipeline import (  # noqa: F401 — re-export for callers/tests
    TRIAL_VECTOR_COLLECTION,
    _qdrant_search,
    build_payload_filter,
)
from api.services.trials.moa_609_ranker import HARD_BLOCK_NCTS, SIGNED_AXIS_ORDER
from api.services.trials.moa_drug_mapper import MOA_24_CLASSES, infer_cancer_types

EXPECTED_BILINEAR_DECODER_SHA256 = (
    "189b112a546c70e0d0c07a6983d41329323ebd57b9ae23e164f563b27139a571"
)

__all__ = [
    "TRIAL_VECTOR_COLLECTION",
    "EXPECTED_BILINEAR_DECODER_SHA256",
    "upsert_compiled_trials",
    "vector_search_trials",
    "assert_mechanism_parity_with_ranker",
    "deterministic_embedder_768",
    "make_qdrant_client",
]


def make_qdrant_client(
    url: Optional[str] = None,
    api_key: Optional[str] = None,
    *,
    memory: bool = False,
    timeout: float = 60.0,
):
    """Construct a Qdrant client with check_compatibility=False (remote + memory)."""
    from qdrant_client import QdrantClient

    if memory or url in (None, "", ":memory:"):
        return QdrantClient(":memory:", check_compatibility=False)
    return QdrantClient(
        url=url,
        api_key=api_key,
        timeout=timeout,
        check_compatibility=False,
    )

EmbedderFn = Callable[[str], List[float]]

_BACKEND_ROOT = Path(__file__).resolve().parents[3]
_TRIALS_NS = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")


def compiled_trials_path() -> Path:
    return _BACKEND_ROOT / "api" / "resources" / "compiled_609_trials_bilinear_8d_v2.json"


def load_compiled_trials() -> Dict[str, Any]:
    path = compiled_trials_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    sha = str(data.get("bilinear_decoder_sha256") or "")
    if sha != EXPECTED_BILINEAR_DECODER_SHA256:
        raise RuntimeError(
            f"compiled_609 bilinear_decoder_sha256 mismatch: expected "
            f"{EXPECTED_BILINEAR_DECODER_SHA256}, got {sha}"
        )
    trials = data.get("trials") or {}
    if len(trials) != 609:
        raise RuntimeError(f"expected 609 trials, got {len(trials)}")
    return data


def nct_point_id(nct_id: str) -> str:
    return str(uuid.uuid5(_TRIALS_NS, nct_id.strip().upper()))


def mechanism_8d_vector(trial: Dict[str, Any]) -> List[float]:
    ls = trial.get("learned_signed_8d") or {}
    return [float(ls.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]


def moa_24d_vector(trial: Dict[str, Any]) -> List[float]:
    w = trial.get("moa_24d_weights") or {}
    return [float(w.get(cls, 0.0)) for cls in MOA_24_CLASSES]


def trial_semantic_text(trial: Dict[str, Any]) -> str:
    interventions = trial.get("interventions_list") or []
    if interventions and isinstance(interventions[0], dict):
        interv = ", ".join(
            str(x.get("name") or "") for x in interventions if isinstance(x, dict)
        )
    else:
        interv = ", ".join(str(x) for x in interventions)
    drivers = trial.get("targeted_driver_cols") or []
    conditions = trial.get("conditions") or []
    phases = trial.get("phases") or []
    parts = [
        f"NCT: {trial.get('nct_id')}",
        f"Title: {trial.get('title') or trial.get('brief_title') or ''}",
        f"Conditions: {', '.join(str(c) for c in conditions)}",
        f"Phases: {', '.join(str(p) for p in phases)}",
        f"Interventions: {interv}",
        f"Targeted drivers: {', '.join(str(d) for d in drivers)}",
        f"Door: {trial.get('door_category') or ''}",
    ]
    return "\n".join(parts)


def deterministic_embedder_768(text: str) -> List[float]:
    """Fast offline embedder for unit tests (deterministic, L2-normalized)."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    # Expand to 768 dims via repeated hashing
    raw = bytearray()
    block = digest
    while len(raw) < 768 * 4:
        raw.extend(block)
        block = hashlib.sha256(block).digest()
    import struct

    vals = [struct.unpack_from("<f", raw, i * 4)[0] for i in range(768)]
    # squash NaN/inf from garbage floats — re-derive from bytes as uint
    vals = [((raw[i] / 255.0) * 2.0 - 1.0) for i in range(768)]
    norm = sum(v * v for v in vals) ** 0.5 or 1.0
    return [v / norm for v in vals]


def default_mpnet_embedder() -> EmbedderFn:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("all-mpnet-base-v2")

    def _embed(text: str) -> List[float]:
        vec = model.encode(text, normalize_embeddings=True)
        return vec.tolist() if hasattr(vec, "tolist") else list(vec)

    return _embed


def build_trial_payload(trial: Dict[str, Any]) -> Dict[str, Any]:
    nct = str(trial.get("nct_id") or "")
    mech = mechanism_8d_vector(trial)
    has_nonzero_8d = any(abs(x) > 0.0 for x in mech)
    title = str(trial.get("title") or trial.get("brief_title") or "")
    interventions = trial.get("interventions_list") or []
    if interventions and isinstance(interventions[0], dict):
        interv_text = " ".join(str(x.get("name") or "") for x in interventions)
    else:
        interv_text = " ".join(str(x) for x in interventions)
    cancer_types = infer_cancer_types(title, interv_text)
    return {
        "nct_id": nct,
        "title": title,
        "text": trial_semantic_text(trial),
        "overall_status": trial.get("overall_status"),
        "hgsoc_eligible": bool(trial.get("hgsoc_eligible")),
        "is_curated_59_ovarian": bool(trial.get("is_curated_59_ovarian")),
        "has_nonzero_8d": has_nonzero_8d,
        "non_therapeutic_intervention": bool(trial.get("non_therapeutic_intervention")),
        "hard_blocked": nct in HARD_BLOCK_NCTS,
        "door_category": trial.get("door_category"),
        "cancer_types": list(cancer_types),
        "corpus": "crispro_trials_v2",
        "indexable": True,
    }


def ensure_multivec_collection(client, collection: str = TRIAL_VECTOR_COLLECTION) -> None:
    from qdrant_client.http import models as qmodels

    try:
        client.get_collection(collection)
        return
    except Exception:
        pass

    client.create_collection(
        collection_name=collection,
        vectors_config={
            "semantic_768d": qmodels.VectorParams(size=768, distance=qmodels.Distance.COSINE),
            "mechanism_8d": qmodels.VectorParams(size=8, distance=qmodels.Distance.DOT),
            "moa_24d": qmodels.VectorParams(size=24, distance=qmodels.Distance.DOT),
        },
    )
    for field_name, schema in (
        ("nct_id", qmodels.PayloadSchemaType.KEYWORD),
        ("overall_status", qmodels.PayloadSchemaType.KEYWORD),
        ("hgsoc_eligible", qmodels.PayloadSchemaType.BOOL),
        ("is_curated_59_ovarian", qmodels.PayloadSchemaType.BOOL),
        ("has_nonzero_8d", qmodels.PayloadSchemaType.BOOL),
        ("non_therapeutic_intervention", qmodels.PayloadSchemaType.BOOL),
        ("hard_blocked", qmodels.PayloadSchemaType.BOOL),
        ("door_category", qmodels.PayloadSchemaType.KEYWORD),
        ("cancer_types", qmodels.PayloadSchemaType.KEYWORD),
    ):
        try:
            client.create_payload_index(
                collection_name=collection,
                field_name=field_name,
                field_schema=schema,
            )
        except Exception:
            pass


def upsert_compiled_trials(
    client,
    *,
    embedder: Optional[EmbedderFn] = None,
    collection: str = TRIAL_VECTOR_COLLECTION,
    batch_size: int = 64,
) -> Dict[str, Any]:
    from qdrant_client.http import models as qmodels

    data = load_compiled_trials()
    trials: Dict[str, Any] = data["trials"]
    embed = embedder or deterministic_embedder_768
    ensure_multivec_collection(client, collection)

    points = []
    zero_8d = 0
    for nct, trial in trials.items():
        mech = mechanism_8d_vector(trial)
        if all(abs(x) < 1e-15 for x in mech):
            zero_8d += 1
        payload = build_trial_payload(trial)
        semantic = embed(payload["text"])
        if len(semantic) != 768:
            raise RuntimeError(f"semantic embedder must return 768 dims, got {len(semantic)}")
        points.append(
            qmodels.PointStruct(
                id=nct_point_id(nct),
                vector={
                    "semantic_768d": semantic,
                    "mechanism_8d": mech,
                    "moa_24d": moa_24d_vector(trial),
                },
                payload=payload,
            )
        )

    for i in range(0, len(points), batch_size):
        client.upsert(collection_name=collection, points=points[i : i + batch_size])

    return {
        "collection": collection,
        "upserted": len(points),
        "zero_8d_count": zero_8d,
        "bilinear_decoder_sha256": data["bilinear_decoder_sha256"],
    }


def _patient_vector(patient_8d: Any) -> List[float]:
    if isinstance(patient_8d, dict):
        return [float(patient_8d.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER]
    seq = list(patient_8d)
    if len(seq) != 8:
        raise ValueError(f"patient_8d must have length 8, got {len(seq)}")
    return [float(x) for x in seq]


def base_dot(patient: Sequence[float], trial_mech: Sequence[float]) -> float:
    return float(sum(a * b for a, b in zip(patient, trial_mech)))


def ranker_base_dot_map(patient_8d: Any) -> Dict[str, float]:
    """Exact moa_609_ranker base_dot for all compiled trials (no bonuses)."""
    from api.services.trials.moa_609_ranker import _load_compiled_trials_cached, _trial_vec

    p = _patient_vector(patient_8d)
    blob = _load_compiled_trials_cached(0) or {}
    trials = blob.get("trials") or {}
    out: Dict[str, float] = {}
    for nct, trial in trials.items():
        t = _trial_vec(trial)
        out[nct] = float(sum(a * b for a, b in zip(p, t)))
    return out


def _disease_match(payload: Dict[str, Any], disease_l: str) -> bool:
    ctypes = [str(c).lower() for c in (payload.get("cancer_types") or [])]
    title = str(payload.get("title") or "").lower()
    if disease_l in " ".join(ctypes) or disease_l in title:
        return True
    if disease_l in {"ovarian", "hgsoc"} and (
        payload.get("hgsoc_eligible") or "ovarian" in ctypes or "ovarian" in title
    ):
        return True
    return False


def _hits_by_nct(hits) -> Dict[str, Tuple[float, Dict[str, Any]]]:
    out: Dict[str, Tuple[float, Dict[str, Any]]] = {}
    for h in hits:
        payload = getattr(h, "payload", None) or {}
        nct = payload.get("nct_id")
        if not nct:
            continue
        out[str(nct)] = (float(getattr(h, "score", 0.0) or 0.0), payload)
    return out


def vector_search_trials(
    client,
    *,
    query: Optional[str] = None,
    patient_8d: Optional[Any] = None,
    subgate_24d: Optional[Sequence[float]] = None,
    candidate_drugs: Optional[List[str]] = None,
    patient_narrative: Optional[str] = None,
    embedder: Optional[EmbedderFn] = None,
    collection: str = TRIAL_VECTOR_COLLECTION,
    top_k: int = 25,
    exclude_non_therapeutic: bool = True,
    exclude_hard_blocked: bool = True,
    disease: Optional[str] = None,
    recruiting_only: bool = False,
    require_nonzero_8d: bool = False,
    limit_scan: int = 609,
) -> Dict[str, Any]:
    """Hybrid / mechanism trial search via native Qdrant named-vector scores.

    - patient_8d → `_qdrant_search(..., using="mechanism_8d")`; `base_dot` = Point.score (DOT)
    - subgate_24d → `_qdrant_search(..., using="moa_24d")`; `orthogonal_subgate_dot` = Point.score
    - query → `_qdrant_search(..., using="semantic_768d")`; `semantic_score` = Point.score
    - candidate_drugs → derive subgate_24d via map_drugs_to_moa24 when subgate omitted
    - patient_narrative → derive patient_8d via narrative_patient_8d_priors when patient omitted
    - Pure mechanism (query=None, subgate=None): match_score == base_dot
    - NEVER scroll + Python-dot for mechanism_8d / moa_24d
    """
    from api.services.trials.moa_drug_mapper import (
        map_drugs_to_moa24,
        narrative_patient_8d_priors,
        normalize_disease_query,
    )

    derived_patient_8d = None
    derived_subgate_24d = None
    derived_disease = None

    if patient_8d is None and patient_narrative:
        derived_patient_8d = narrative_patient_8d_priors(patient_narrative)
        patient_8d = derived_patient_8d
        if not disease:
            derived_disease = normalize_disease_query(patient_narrative)
            disease = derived_disease

    if subgate_24d is None and candidate_drugs:
        moa_w, _extra, _matched = map_drugs_to_moa24(" ".join(candidate_drugs))
        derived_subgate_24d = [float(moa_w.get(c, 0.0)) for c in MOA_24_CLASSES]
        subgate_24d = derived_subgate_24d

    filters: Dict[str, Any] = {}
    if exclude_non_therapeutic:
        filters["non_therapeutic_intervention"] = False
    if exclude_hard_blocked:
        filters["hard_blocked"] = False
    if recruiting_only:
        filters["overall_status"] = ["RECRUITING", "NOT_YET_RECRUITING"]
    if require_nonzero_8d:
        filters["has_nonzero_8d"] = True

    query_filter = build_payload_filter(filters) if filters else None
    limit = int(limit_scan)

    p_vec = _patient_vector(patient_8d) if patient_8d is not None else None
    sg = [float(x) for x in subgate_24d] if subgate_24d is not None else None
    if sg is not None and len(sg) != 24:
        raise ValueError("subgate_24d must have length 24")

    mech_by: Dict[str, Tuple[float, Dict[str, Any]]] = {}
    if p_vec is not None:
        mech_by = _hits_by_nct(
            _qdrant_search(
                client,
                collection_name=collection,
                query_vector=p_vec,
                limit=limit,
                query_filter=query_filter,
                using="mechanism_8d",
            )
        )

    moa_by: Dict[str, Tuple[float, Dict[str, Any]]] = {}
    if sg is not None:
        moa_by = _hits_by_nct(
            _qdrant_search(
                client,
                collection_name=collection,
                query_vector=sg,
                limit=limit,
                query_filter=query_filter,
                using="moa_24d",
            )
        )

    sem_by: Dict[str, Tuple[float, Dict[str, Any]]] = {}
    if query:
        # Cloud / production must never silently fall back to deterministic hashes.
        embed = embedder if embedder is not None else default_mpnet_embedder()
        qvec = embed(query)
        sem_by = _hits_by_nct(
            _qdrant_search(
                client,
                collection_name=collection,
                query_vector=qvec,
                limit=min(limit, top_k * 4 if top_k else limit),
                query_filter=query_filter,
                using="semantic_768d",
            )
        )

    payloads: Dict[str, Dict[str, Any]] = {}
    for src in (mech_by, moa_by, sem_by):
        for nct, (_score, payload) in src.items():
            payloads.setdefault(nct, payload)

    disease_l = (disease or "").strip().lower() or None
    rows: List[Dict[str, Any]] = []
    for nct, payload in payloads.items():
        if disease_l and not _disease_match(payload, disease_l):
            continue
        bd = float(mech_by[nct][0]) if nct in mech_by else 0.0
        sub_dot = float(moa_by[nct][0]) if nct in moa_by else 0.0
        sem = float(sem_by[nct][0]) if nct in sem_by else 0.0

        if p_vec is not None and query is None and sg is None:
            match_score = bd
        elif p_vec is not None:
            match_score = bd + sub_dot + (0.05 * sem if query else 0.0)
        elif query is not None:
            match_score = sem + sub_dot
        else:
            match_score = sub_dot

        rows.append(
            {
                "nct_id": nct,
                "title": payload.get("title"),
                "match_score": float(match_score),
                "base_dot": float(bd),
                "orthogonal_subgate_dot": float(sub_dot),
                "semantic_score": sem,
                "overall_status": payload.get("overall_status"),
                "hgsoc_eligible": payload.get("hgsoc_eligible"),
                "hard_blocked": payload.get("hard_blocked"),
                "non_therapeutic_intervention": payload.get("non_therapeutic_intervention"),
                "has_nonzero_8d": payload.get("has_nonzero_8d"),
                "door_category": payload.get("door_category"),
                "cancer_types": payload.get("cancer_types"),
                "score_source": "qdrant_native_named_vector",
            }
        )

    rows.sort(key=lambda r: (-r["match_score"], r["nct_id"]))
    ranked = rows[: int(top_k)] if top_k else rows

    invariant_ok = True
    if p_vec is not None and all(abs(x) < 1e-15 for x in p_vec):
        invariant_ok = all(abs(r["base_dot"]) < 1e-15 for r in rows)

    return {
        "status": "ok",
        "collection": collection,
        "ranked_count": len(ranked),
        "scanned": len(rows),
        "ranked": ranked,
        "zero_patient_base_dot_invariant_ok": invariant_ok,
        "filters": filters,
        "native_qdrant_dot": True,
        "derived_patient_8d": derived_patient_8d,
        "derived_subgate_24d": derived_subgate_24d,
        "derived_disease": derived_disease,
        "candidate_drugs": list(candidate_drugs) if candidate_drugs else None,
        "patient_narrative": patient_narrative,
    }


def assert_mechanism_parity_with_ranker(
    client,
    patient_8d: Any,
    *,
    collection: str = TRIAL_VECTOR_COLLECTION,
    atol: float = 1e-6,
) -> Dict[str, Any]:
    """Assert native Qdrant `mechanism_8d` DOT Point.score == moa_609_ranker base_dot."""
    p_vec = _patient_vector(patient_8d)
    hits = _qdrant_search(
        client,
        collection_name=collection,
        query_vector=p_vec,
        limit=609,
        query_filter=None,
        using="mechanism_8d",
    )
    ranker = ranker_base_dot_map(patient_8d)
    max_abs = 0.0
    mismatches = []
    compared = 0
    for h in hits:
        payload = getattr(h, "payload", None) or {}
        nct = str(payload.get("nct_id") or "")
        if not nct or nct not in ranker:
            continue
        qdrant_score = float(getattr(h, "score", 0.0) or 0.0)
        expected = float(ranker[nct])
        diff = abs(qdrant_score - expected)
        compared += 1
        if diff > max_abs:
            max_abs = diff
        if diff > atol:
            mismatches.append(
                {"nct_id": nct, "qdrant_score": qdrant_score, "ranker": expected, "diff": diff}
            )
    return {
        "max_abs_diff": max_abs,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:10],
        "parity_ok": max_abs <= atol and not mismatches and compared == 609,
        "n_compared": compared,
        "native_using": "mechanism_8d",
    }
