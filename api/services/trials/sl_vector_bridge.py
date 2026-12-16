"""Synthetic lethality → MoA pathway → clinical trial vector bridge."""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from api.services.rag_pipeline import (
    SL_VECTOR_COLLECTION,
    TRIAL_VECTOR_COLLECTION,
    _qdrant_search,
    build_payload_filter,
    get_pipeline,
)
from api.services.trials.moa_609_ranker import SIGNED_AXIS_ORDER
from api.services.trials.moa_drug_mapper import MOA_24_CLASSES, map_drugs_to_moa24, project_signed_8d
from api.services.trials.vector_trial_search import (
    deterministic_embedder_768,
    upsert_compiled_trials,
    vector_search_trials,
)


def _load_w_moa() -> List[List[float]]:
    import json
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[3]
        / "api"
        / "services"
        / "trials"
        / "models"
        / "crispro_8d_bilinear_decoder_v2.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    return data["W_MoA_matrix"]


def _memory_sl_client():
    from qdrant_client import QdrantClient
    from scripts.qdrant.build_crispro_sl_pathway_vectors import upsert_sl_units

    client = QdrantClient(":memory:", check_compatibility=False)
    upsert_sl_units(client, embedder=deterministic_embedder_768)
    return client


def _resolve_client():
    url = os.getenv("QDRANT_URL") or ""
    key = os.getenv("QDRANT_API_KEY") or ""
    if url and key and url != ":memory:":
        pipeline = get_pipeline()
        client = pipeline._ensure_qdrant()
        if client is not None:
            return client, False, pipeline
    return _memory_sl_client(), True, None


def sl_vector_search(
    *,
    genes: Optional[List[str]] = None,
    query: Optional[str] = None,
    disease: Optional[str] = None,
    limit_sl: int = 10,
    limit_trials: int = 10,
    chain_trials: bool = True,
) -> Dict[str, Any]:
    """Query crispro_sl_pathway_units_v1 and optionally chain into trial multivec search."""
    genes = [g.strip().upper() for g in (genes or []) if g and str(g).strip()]
    client, memory_mode, pipeline = _resolve_client()

    filters: Dict[str, Any] = {"corpus": "crispro_sl_v1", "indexable": True}
    if genes:
        filters["gene_a"] = genes
    query_filter = build_payload_filter(filters)

    hits = []
    embedder = deterministic_embedder_768 if memory_mode else None
    if query:
        if memory_mode:
            qvec = deterministic_embedder_768(query)
        else:
            assert pipeline is not None
            qvec = pipeline._embed(query)
            embedder = pipeline._embed
        hits = list(
            _qdrant_search(
                client,
                collection_name=SL_VECTOR_COLLECTION,
                query_vector=qvec,
                limit=max(limit_sl, 1),
                query_filter=query_filter,
            )
        )
    else:
        # Payload-only retrieval via dummy dense query over seeded collection
        # (scroll avoided for gene filters: use a neutral query vector).
        qvec = deterministic_embedder_768("synthetic lethality pathway unit")
        hits = list(
            _qdrant_search(
                client,
                collection_name=SL_VECTOR_COLLECTION,
                query_vector=qvec,
                limit=max(limit_sl * 5, 20),
                query_filter=query_filter,
            )
        )
        if genes:
            hits = [
                h
                for h in hits
                if str((getattr(h, "payload", None) or {}).get("gene_a") or "").upper() in set(genes)
            ][:limit_sl]
        else:
            hits = hits[:limit_sl]

    sl_mechan: List[Dict[str, Any]] = []
    moa_weights: Dict[str, float] = {c: 0.0 for c in MOA_24_CLASSES}
    for h in hits:
        payload = getattr(h, "payload", None) or {}
        slot = payload.get("moa_24d_slot") or payload.get("moa_class")
        if slot in moa_weights:
            moa_weights[slot] = max(moa_weights[slot], 1.0)
        # Also map partner drugs when present
        for pid in payload.get("partner_ids") or []:
            drug = str(pid).split("__")[0]
            try:
                w, _e, _m = map_drugs_to_moa24(drug)
                for cls, val in w.items():
                    if float(val) > 0:
                        moa_weights[cls] = max(moa_weights[cls], float(val))
            except Exception:
                continue
        sl_mechan.append(
            {
                "score": float(getattr(h, "score", 0.0) or 0.0),
                "unit_kind": payload.get("unit_kind"),
                "gene_a": payload.get("gene_a"),
                "moa_class": payload.get("moa_class"),
                "moa_24d_slot": payload.get("moa_24d_slot"),
                "text": (payload.get("text") or "")[:400],
            }
        )

    subgate_24d = [float(moa_weights[c]) for c in MOA_24_CLASSES]
    w_moa = _load_w_moa()
    derived_patient = project_signed_8d(
        {c: moa_weights[c] for c in MOA_24_CLASSES if moa_weights[c] > 0},
        w_moa,
    )
    # Ensure all axes present
    patient_8d = {ax: float(derived_patient.get(ax, 0.0)) for ax in SIGNED_AXIS_ORDER}

    trial_result = None
    if chain_trials:
        if memory_mode:
            # Ensure trials collection exists on same memory client when possible;
            # otherwise seed a dedicated memory trials client.
            try:
                client.get_collection(TRIAL_VECTOR_COLLECTION)
                trials_client = client
            except Exception:
                from qdrant_client import QdrantClient

                trials_client = QdrantClient(":memory:", check_compatibility=False)
                upsert_compiled_trials(trials_client, embedder=deterministic_embedder_768)
            trial_embedder = deterministic_embedder_768
        else:
            trials_client = client
            trial_embedder = embedder
        trial_result = vector_search_trials(
            trials_client,
            patient_8d=patient_8d,
            subgate_24d=subgate_24d,
            disease=disease,
            top_k=limit_trials,
            embedder=trial_embedder,
            exclude_non_therapeutic=True,
            exclude_hard_blocked=True,
        )

    return {
        "status": "ok",
        "mode": "memory" if memory_mode else "cloud",
        "genes": genes,
        "query": query,
        "sl_hits": sl_mechan,
        "derived_subgate_24d": subgate_24d,
        "derived_patient_8d": patient_8d,
        "vector_trials": trial_result,
        "collection": SL_VECTOR_COLLECTION,
    }
