"""
Brenus RAG pipeline — thin backend wrapper.

Ported from `brenus_rag_pipeline_v6.py` (Fahad Kiani, 2026-07-07) with:
  - Environment-driven credentials (no hardcoded keys)
  - Async `generate_stream()` for FastAPI SSE / WebSocket
  - Guardrails applied on the FINAL model output
  - Graceful degradation when qdrant/sentence-transformers are absent
  - Phase-1 retrieve filters + AACR / trial / SL collection exposure
  - `query_points` (qdrant-client 1.12+) + legacy `search` compatibility

Public API:
  RAGPipeline() — construct once at import
  await pipeline.answer(question, ...) -> RAGAnswer
  async for chunk in pipeline.stream(question, ...) -> str
  pipeline.retrieve_only(...) -> List[RetrievedChunk]
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence

from .rag_guardrails import apply_guardrails, check_context

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
QDRANT_URL = os.getenv("QDRANT_URL", "")
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "")

GEN_MODEL = os.getenv("RAG_GEN_MODEL", "llama-3.3-70b-versatile")
JUDGE_MODEL = os.getenv("RAG_JUDGE_MODEL", "llama-3.3-70b-versatile")
JUDGE_FAST = os.getenv("RAG_JUDGE_FAST", "llama-3.1-8b-instant")

EMBED_MODEL = os.getenv("RAG_EMBED_MODEL", "all-mpnet-base-v2")

# Default Brenus chat scope — do not silently expand to AACR/trials/SL.
COLLECTIONS = [
    "brenus_p1_benchmarks",
    "brenus_p2_trials_decoded",
    "brenus_p3_gaps",
    "brenus_p4_crispro_offer",
]

AACR_COLLECTIONS = [
    "aacr_2026_units",
]

TRIAL_VECTOR_COLLECTION = "crispro_trials_multivec_v2"
SL_VECTOR_COLLECTION = "crispro_sl_pathway_units_v1"

TOP_K_PER_COLLECTION = int(os.getenv("RAG_TOP_K", "5"))
PASS_THRESHOLD = float(os.getenv("RAG_PASS_THRESHOLD", "0.70"))
JUDGE_CHARS_PER_CHUNK = int(os.getenv("RAG_JUDGE_CHARS", "1500"))
JUDGE_TOTAL_CAP = int(os.getenv("RAG_JUDGE_CAP", "8000"))

RETRIEVE_FILTER_KEYS = frozenset(
    {
        "unit_type",
        "join_status",
        "indexable",
        "priority",
        "tumor_types",
        "opportunity_type",
        "corpus",
        "nct_id",
        "overall_status",
        "hgsoc_eligible",
        "is_curated_59_ovarian",
        "has_nonzero_8d",
        "non_therapeutic_intervention",
        "hard_blocked",
        "door_category",
        "cancer_types",
        "unit_kind",
        "gene_a",
        "gene_b",
        "moa_class",
    }
)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class RetrievedChunk:
    collection: str
    score: float
    text: str
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "collection": self.collection,
            "score": self.score,
            "text": self.text[:1500],
            "metadata": self.metadata,
        }


@dataclass
class RAGAnswer:
    question: str
    answer: str
    citations: List[RetrievedChunk] = field(default_factory=list)
    judge_score: Optional[float] = None
    guardrail_notes: List[str] = field(default_factory=list)
    latency_ms: Optional[int] = None
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "question": self.question,
            "answer": self.answer,
            "citations": [c.to_dict() for c in self.citations],
            "judge_score": self.judge_score,
            "guardrail_notes": self.guardrail_notes,
            "latency_ms": self.latency_ms,
            "warnings": self.warnings,
        }


# ---------------------------------------------------------------------------
# Qdrant helpers
# ---------------------------------------------------------------------------


def build_payload_filter(filters: Optional[Dict[str, Any]]):
    """Build a qdrant Filter from a flat payload dict (allow-listed keys only)."""
    if not filters:
        return None
    try:
        from qdrant_client.http import models as qmodels
    except Exception:
        return None

    conditions = []
    for key, value in filters.items():
        if key not in RETRIEVE_FILTER_KEYS:
            continue
        if value is None:
            continue
        if isinstance(value, (list, tuple, set)):
            conditions.append(
                qmodels.FieldCondition(
                    key=key,
                    match=qmodels.MatchAny(any=list(value)),
                )
            )
        else:
            conditions.append(
                qmodels.FieldCondition(
                    key=key,
                    match=qmodels.MatchValue(value=value),
                )
            )
    if not conditions:
        return None
    return qmodels.Filter(must=conditions)


def _qdrant_search(
    client,
    *,
    collection_name: str,
    query_vector: List[float],
    limit: int,
    query_filter: Any = None,
    using: Optional[str] = None,
):
    """Dense search compatible with qdrant-client 1.7+ and 1.12+ (query_points).

    Older clients expose ``search(query_vector=…)``; newer ones removed it in
    favor of ``query_points(query=…)``. Keep one call site for RAG retrieve.
    """
    search_kwargs: Dict[str, Any] = {
        "collection_name": collection_name,
        "query_vector": query_vector if using is None else (using, query_vector),
        "limit": limit,
        "with_payload": True,
    }
    if query_filter is not None:
        search_kwargs["query_filter"] = query_filter

    if hasattr(client, "search"):
        try:
            return client.search(**search_kwargs)
        except (AttributeError, TypeError, NotImplementedError):
            pass
        except Exception:
            # Fall through to query_points for API-shape mismatches.
            pass

    qp_kwargs: Dict[str, Any] = {
        "collection_name": collection_name,
        "query": query_vector,
        "limit": limit,
        "with_payload": True,
    }
    if query_filter is not None:
        qp_kwargs["query_filter"] = query_filter
    if using is not None:
        qp_kwargs["using"] = using

    response = client.query_points(**qp_kwargs)
    return list(getattr(response, "points", response) or [])


def qdrant_hostname() -> Optional[str]:
    """Return redacted Qdrant host for health/config (never API keys)."""
    url = (QDRANT_URL or "").strip()
    if not url:
        return None
    if "@" in url:
        url = "***@" + url.split("@", 1)[1]
    return url


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class RAGPipeline:
    """Lazy-init RAG pipeline; safe to construct at import time."""

    def __init__(self) -> None:
        self._embed_model = None
        self._qdrant = None
        self._groq = None
        self._ready_error: Optional[str] = None

    # ---- lazy loaders -----------------------------------------------------

    def _ensure_embed(self):
        if self._embed_model is not None:
            return self._embed_model
        try:
            from sentence_transformers import SentenceTransformer

            self._embed_model = SentenceTransformer(EMBED_MODEL)
            logger.info("Loaded embedding model %s", EMBED_MODEL)
        except Exception as exc:
            self._ready_error = f"sentence-transformers unavailable: {exc}"
            logger.warning(self._ready_error)
        return self._embed_model

    def _ensure_qdrant(self):
        if self._qdrant is not None:
            return self._qdrant
        if not QDRANT_URL or not QDRANT_API_KEY:
            self._ready_error = "QDRANT_URL/QDRANT_API_KEY not configured"
            return None
        try:
            from qdrant_client import QdrantClient

            self._qdrant = QdrantClient(
                url=QDRANT_URL,
                api_key=QDRANT_API_KEY,
                timeout=15.0,
                check_compatibility=False,
            )
            logger.info("Connected to Qdrant at %s", qdrant_hostname())
        except Exception as exc:
            self._ready_error = f"qdrant-client init failed: {exc}"
            logger.warning(self._ready_error)
        return self._qdrant

    def _ensure_groq(self):
        if self._groq is not None:
            return self._groq
        if not GROQ_API_KEY:
            self._ready_error = "GROQ_API_KEY not configured"
            return None
        try:
            from groq import Groq

            self._groq = Groq(api_key=GROQ_API_KEY)
            logger.info("Groq client ready (model=%s)", GEN_MODEL)
        except Exception as exc:
            self._ready_error = f"groq init failed: {exc}"
            logger.warning(self._ready_error)
        return self._groq

    # ---- health -----------------------------------------------------------

    def health(self) -> Dict[str, Any]:
        return {
            "status": "healthy" if self.is_ready() else "degraded",
            "gen_model": GEN_MODEL,
            "judge_model": JUDGE_MODEL,
            "embed_model": EMBED_MODEL,
            "collections": COLLECTIONS,
            "aacr_collections": list(AACR_COLLECTIONS),
            "trial_vector_collection": TRIAL_VECTOR_COLLECTION,
            "sl_vector_collection": SL_VECTOR_COLLECTION,
            "top_k": TOP_K_PER_COLLECTION,
            "qdrant_configured": bool(QDRANT_URL and QDRANT_API_KEY),
            "qdrant_host": qdrant_hostname(),
            "qdrant_api_key_present": bool(QDRANT_API_KEY),
            "qdrant_api_key_length": len(QDRANT_API_KEY) if QDRANT_API_KEY else 0,
            "groq_configured": bool(GROQ_API_KEY),
            "retrieve_filter_keys": sorted(RETRIEVE_FILTER_KEYS),
            "error": self._ready_error,
        }

    def is_ready(self) -> bool:
        return bool(GROQ_API_KEY and QDRANT_URL and QDRANT_API_KEY)

    # ---- retrieval --------------------------------------------------------

    def _embed(self, text: str) -> List[float]:
        model = self._ensure_embed()
        if model is None:
            raise RuntimeError("Embedding model unavailable")
        vec = model.encode(text, normalize_embeddings=True)
        return vec.tolist() if hasattr(vec, "tolist") else list(vec)

    def _retrieve(
        self,
        query: str,
        collections: Optional[List[str]] = None,
        filters: Optional[Dict[str, Any]] = None,
        top_k: Optional[int] = None,
        using: Optional[str] = None,
    ) -> List[RetrievedChunk]:
        client = self._ensure_qdrant()
        if client is None:
            return []

        try:
            vector = self._embed(query)
        except Exception as exc:
            logger.error("Embed failed: %s", exc)
            return []

        results: List[RetrievedChunk] = []
        targets = collections or COLLECTIONS
        limit = int(top_k or TOP_K_PER_COLLECTION)
        query_filter = build_payload_filter(filters)

        for coll in targets:
            coll_using = using
            if coll == TRIAL_VECTOR_COLLECTION and coll_using is None:
                coll_using = "semantic_768d"
            try:
                hits = _qdrant_search(
                    client,
                    collection_name=coll,
                    query_vector=vector,
                    limit=limit,
                    query_filter=query_filter,
                    using=coll_using,
                )
            except Exception as exc:
                logger.warning("Qdrant search %s failed: %s", coll, exc)
                continue

            for h in hits:
                payload = getattr(h, "payload", None) or {}
                text = (
                    payload.get("text")
                    or payload.get("content")
                    or payload.get("chunk")
                    or payload.get("title")
                    or ""
                )
                results.append(
                    RetrievedChunk(
                        collection=coll,
                        score=float(getattr(h, "score", 0.0) or 0.0),
                        text=text,
                        metadata={
                            k: v
                            for k, v in payload.items()
                            if k not in {"text", "content", "chunk"}
                        },
                    )
                )

        results.sort(key=lambda r: r.score, reverse=True)
        return results

    def retrieve_only(
        self,
        query: str,
        collections: Optional[List[str]] = None,
        filters: Optional[Dict[str, Any]] = None,
        top_k: Optional[int] = None,
        using: Optional[str] = None,
    ) -> List[RetrievedChunk]:
        """Retrieve-only path (no Groq). Used by POST /api/rag/search."""
        return self._retrieve(
            query,
            collections=collections,
            filters=filters,
            top_k=top_k,
            using=using,
        )

    # ---- generation -------------------------------------------------------

    def _build_context(self, chunks: List[RetrievedChunk]) -> str:
        parts: List[str] = []
        used = 0
        for i, c in enumerate(chunks):
            snippet = c.text[:JUDGE_CHARS_PER_CHUNK]
            entry = f"[Source {i+1} — {c.collection} — score={c.score:.3f}]\n{snippet}\n"
            if used + len(entry) > JUDGE_TOTAL_CAP:
                break
            parts.append(entry)
            used += len(entry)
        return "\n---\n".join(parts)

    def _system_prompt(self, persona: str = "pharma") -> str:
        base = (
            "You are the Brenus intelligence assistant for the CrisPRO platform. "
            "Answer ONLY from the provided context. If the context does not contain "
            "the answer, say so explicitly. Cite sources inline as [Source N]. "
            "Preserve exact numeric values from the context — do NOT round or invent. "
            "The PATH A ranker formula was signed 2026-04-28: fit = clip((p·t)/||t||_2, 0, 1). "
            "PATH B is prohibited."
        )
        if persona == "pharma":
            return (
                base
                + " Speak to a pharma business-development audience: focus on "
                "de-risking asset selection, MoA differentiation, and CrisPRO "
                "positioning versus competitors."
            )
        if persona == "oncologist":
            return (
                base
                + " Speak to a treating oncologist: prioritize clinical actionability "
                "and safety."
            )
        return base

    def _generate(self, question: str, context: str, persona: str) -> str:
        client = self._ensure_groq()
        if client is None:
            raise RuntimeError(f"Groq client unavailable: {self._ready_error}")

        messages = [
            {"role": "system", "content": self._system_prompt(persona)},
            {
                "role": "user",
                "content": (
                    f"CONTEXT:\n{context}\n\nQUESTION:\n{question}\n\n"
                    "Answer with inline [Source N] citations."
                ),
            },
        ]
        completion = client.chat.completions.create(
            model=GEN_MODEL,
            messages=messages,
            temperature=0.2,
            max_tokens=1024,
        )
        return completion.choices[0].message.content or ""

    def _generate_stream(self, question: str, context: str, persona: str) -> AsyncIterator[str]:
        client = self._ensure_groq()
        if client is None:
            raise RuntimeError(f"Groq client unavailable: {self._ready_error}")

        messages = [
            {"role": "system", "content": self._system_prompt(persona)},
            {
                "role": "user",
                "content": (
                    f"CONTEXT:\n{context}\n\nQUESTION:\n{question}\n\n"
                    "Answer with inline [Source N] citations."
                ),
            },
        ]

        async def _iter():
            loop = asyncio.get_running_loop()

            def _open_stream():
                return client.chat.completions.create(
                    model=GEN_MODEL,
                    messages=messages,
                    temperature=0.2,
                    max_tokens=1024,
                    stream=True,
                )

            stream = await loop.run_in_executor(None, _open_stream)

            def _next_chunk(it):
                try:
                    return next(it)
                except StopIteration:
                    return None

            it = iter(stream)
            while True:
                chunk = await loop.run_in_executor(None, _next_chunk, it)
                if chunk is None:
                    return
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta

        return _iter()

    # ---- public API -------------------------------------------------------

    async def answer(
        self,
        question: str,
        persona: str = "pharma",
        collections: Optional[List[str]] = None,
    ) -> RAGAnswer:
        t0 = time.time()

        loop = asyncio.get_running_loop()
        chunks = await loop.run_in_executor(None, self._retrieve, question, collections)

        warnings: List[str] = []
        if not chunks:
            answer = (
                "I don't have relevant Brenus context to answer that question yet. "
                "Please add source documents or refine the question."
            )
            final, notes = apply_guardrails(answer)
            return RAGAnswer(
                question=question,
                answer=final,
                citations=[],
                judge_score=None,
                guardrail_notes=notes,
                latency_ms=int((time.time() - t0) * 1000),
                warnings=["No relevant context retrieved."],
            )

        context_text = self._build_context(chunks)
        warnings.extend(check_context(context_text))

        try:
            raw_answer = await loop.run_in_executor(
                None, self._generate, question, context_text, persona
            )
        except Exception as exc:
            logger.exception("Generation failed")
            return RAGAnswer(
                question=question,
                answer=f"Generation failed: {exc}",
                citations=chunks,
                judge_score=None,
                guardrail_notes=[],
                latency_ms=int((time.time() - t0) * 1000),
                warnings=warnings + [str(exc)],
            )

        final, notes = apply_guardrails(raw_answer)

        return RAGAnswer(
            question=question,
            answer=final,
            citations=chunks,
            judge_score=None,
            guardrail_notes=notes,
            latency_ms=int((time.time() - t0) * 1000),
            warnings=warnings,
        )

    async def stream(
        self,
        question: str,
        persona: str = "pharma",
        collections: Optional[List[str]] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        t0 = time.time()
        loop = asyncio.get_running_loop()
        try:
            chunks = await loop.run_in_executor(None, self._retrieve, question, collections)
        except Exception as exc:
            yield {"type": "error", "message": f"Retrieval failed: {exc}"}
            return

        yield {"type": "meta", "citations": [c.to_dict() for c in chunks]}

        if not chunks:
            fallback = "I don't have relevant Brenus context to answer that question yet."
            final, notes = apply_guardrails(fallback)
            yield {"type": "token", "text": final}
            yield {
                "type": "final",
                "answer": final,
                "guardrail_notes": notes,
                "latency_ms": int((time.time() - t0) * 1000),
            }
            return

        context_text = self._build_context(chunks)

        buffered = []
        try:
            async for tok in self._generate_stream(question, context_text, persona):
                buffered.append(tok)
                yield {"type": "token", "text": tok}
        except Exception as exc:
            yield {"type": "error", "message": f"Generation failed: {exc}"}
            return

        raw = "".join(buffered)
        final, notes = apply_guardrails(raw)

        if final != raw:
            yield {"type": "correction", "answer": final, "guardrail_notes": notes}

        yield {
            "type": "final",
            "answer": final,
            "guardrail_notes": notes,
            "latency_ms": int((time.time() - t0) * 1000),
        }


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_pipeline: Optional[RAGPipeline] = None


def get_pipeline() -> RAGPipeline:
    global _pipeline
    if _pipeline is None:
        _pipeline = RAGPipeline()
    return _pipeline
