## RNA-seq in CrisPRO (product wiring + truth status)

### Executive truth (today)

- **We have “RNA models” in production code**:
  - **IO pathway model**: `api/services/efficacy_orchestrator/io_pathway_model.py`
  - **IO safety gates**: `api/services/efficacy_orchestrator/io_pathway_safety.py`
  - **IO profile card** (percentiles vs reference pops): `api/services/io_engine/profile_card.py`
  - **IO risk/benefit policy gate** (optionally enriched with SPE): `api/services/io_engine/io_risk_benefit_gate.py`
  - **SPE subgroup engine** (HGSOC “ARTISTRY-7 style” deterministic scorer): `api/services/spe_engine/scorer.py`
- **But most of this is NOT reliably wired into the canonical Therapy Fit `/bundle` runtime** because the request field `BundleRequest.expression_data` is **not** merged into the `profile` key that downstream code reads (`profile["expression_data"]`) nor into the `tumor_context["expression"]` key used for completeness/tests-needed.
- Result: **RNA-seq is mostly “offline scripts + model code” right now**, except for one narrow kill-chain hook (SLC31A1) that reads the request directly.

### Where RNA-seq is currently “hooked up” (backend)

#### 1) Minimal ingest endpoint (stores JSON; not consumed)

- **Endpoint**: `POST /api/expression/ingest`
- **Code**: `api/routers/expression.py`
- **Behavior**: writes payloads under `data/expression/`
- **Status**: **RUO storage only**. No retrieval. Not used by Therapy Fit.

#### 2) Therapy Fit `/bundle` intended hooks (currently broken wiring)

- **Contract declares** expression input:

```110:143:api/routers/ayesha_therapy_fit.py
    # Gene expression log2FC values (from RNA-seq or expression panel)
    expression_data: Optional[Dict[str, float]] = Field(
        default=None,
        description="Gene expression log2FC values: {SLC31A1: float, ...}",
    )
```

- **Kill-chain reads expression directly from request** (this part works if you send it):

```379:387:api/routers/ayesha_therapy_fit.py
                        # ── SLC31A1 expression (drug uptake loss) ──
                        if body.expression_data and "SLC31A1" in body.expression_data:
                            try:
                                kill_chain.add_slc31a1_signal(
                                    log2fc=float(body.expression_data["SLC31A1"]),
                                )
                            except (TypeError, ValueError) as _e:
                                logger.warning(f"[Bundle/KillChain] SLC31A1 expression skipped: {_e}")
```

- **But SPE + IO profile card read `profile["expression_data"]`** (not the request field):

```973:1043:api/routers/ayesha_therapy_fit.py
                # Expression data for SPE scoring
                expr_data = profile.get("expression_data")
                if expr_data and isinstance(expr_data, dict):
                    spe_result = _spe_score_patient(
                        expr=expr_data,
                        ccne1_amp=ccne1_amp,
                        mbd4_silent=mbd4_silent,
                    )
                else:
                    spe_result = _spe_score_patient(
                        expr=None,
                        ccne1_amp=ccne1_amp,
                        mbd4_silent=mbd4_silent,
                    )
...
    # Generate IO profile card if profile_card module is loaded
    io_profile = None
    expression_data = profile.get("expression_data")
    if _io_profile_card and expression_data and isinstance(expression_data, dict):
        try:
            ct_label = tumor_ctx.get("cancer_type", "Unknown")
            io_profile = _io_profile_card(
                expr_data=expression_data,
                cancer_type=ct_label,
            )
        except Exception as e:
            logger.warning(f"[IO/ProfileCard] generate_io_profile_card failed: {e}")
```

- **Status**: unless something upstream sets `profile["expression_data"]`, **SPE and IO profile card do not run**, even if the request sends `expression_data`.

#### 3) Completeness + tests-needed use `tumor_context["expression"]` (different key)

- **Completeness/tests-needed logic** checks `tumor_context.expression`:

```133:160:api/services/ayesha_fit/builder.py
    has_expression = bool(tumor_context.get("expression"))
...
    if not has_expression:
        missing.append("RNA expression data")
```

- **Status**: `BundleRequest.expression_data` does not populate `tumor_context["expression"]` today → the system will often claim “RNA missing” even when you sent expression.

### What we can analyze today (truth)

#### A) Inside the product (API/runtime)

- **Kill-chain single-gene expression hooks** (example: SLC31A1) if you pass `BundleRequest.expression_data["SLC31A1"]`
  - **Scope**: narrow “signal plumbing”, not general transcriptomics.
- **IO risk/benefit gate** runs, but:
  - Its **p_resp input is not driven by RNA-seq today** (it’s currently sourced from `efficacy` pathway scores, not `expression_data`).
  - SPE enrichment + IO profile card require `profile["expression_data"]` (currently not reliably populated).

#### B) In the repo (offline analysis that’s real)

- **GSE91061 / GSE168204**: pathway scoring + external validation scaffolds (see `RNASEQ_INVENTORY.yaml`).
- **SPE subgroup engine**: deterministic scoring functions exist and can be run if you provide expression dicts.

### What we cannot analyze today (without productionization work)

- **Reliable per-patient pathway activation in `/bundle`** from uploaded RNA-seq (wiring mismatch: request vs profile vs tumor_context keys).
- **Consistent units/transform**:
  - `/bundle` describes `expression_data` as **log2FC**
  - IO pathway model computes `log2(TPM+1)` internally from raw TPM/counts
  - SPE engine expects “log2 TPM or z-scored”
  - This is a **semantic mismatch** and must be made explicit in the contract before production use.
- **scRNA cohorts** in-product: need pseudobulk aggregation first (documented in inventory).
- **Persistence**: we can ingest JSON to disk, but there’s no canonical retrieval-by-patient and no session linkage.

### How broken is it? (severity map)

- **P0 broken wiring**: `BundleRequest.expression_data` not mapped into the keys consumers use (`profile["expression_data"]` and/or `tumor_context["expression"]`).
- **P0 semantic mismatch**: “log2FC” vs “TPM/counts” vs “log2(TPM+1)” expectations across components.
- **P1 missing QC**: no required gene coverage checks before using IO/SPE engines in product.
- **P1 missing provenance**: response doesn’t clearly say what expression format was used / whether it was usable.
- **P1 persistence gap**: `/api/expression/ingest` is storage-only; Therapy Fit never loads it.

### “Bring RNA-seq into production” checklist (non-negotiable)

#### 1) Lock a single expression contract (don’t guess)

- Pick **one canonical payload** to support IO/SPE:
  - `tumor_context.expression`: `{ gene_symbol: TPM }` (or normalized counts) **+**
  - `tumor_context.expression_units`: `"TPM" | "COUNTS" | "LOG2_TPM_PLUS1" | ...`
  - `tumor_context.expression_transform`: `"raw" | "log2p1" | "zscore"`
- Keep `BundleRequest.expression_data` only as a **small “panel/log2FC” side-channel** for kill-chain signals (rename later), or formally deprecate it.

#### 2) Wire input once, at the canonical surface

- In `POST /api/ayesha/therapy-fit/bundle`, map request expression into:
  - `profile["expression_data"]` (for SPE + IO profile card), and/or
  - `profile["tumor_context"]["expression"]` (for completeness/tests-needed)
- Emit explicit response honesty:
  - `expression_status`: `LOCKED_NO_EXPRESSION | PRESENT_UNUSABLE_UNITS | PRESENT_LOW_COVERAGE | OK`
  - `expression_provenance`: units/transform/gene_id_kind/gene_count

#### 3) Add QC + refusal logic (no silent “use anyway”)

- Reuse / align with `validate_expression_data_quality()` from `api/services/efficacy_orchestrator/io_pathway_safety.py`
- If QC fails, do not compute IO/SPE; return `*_status` with reasons.

#### 4) Persistence + retrieval

- Either:
  - (A) add a retrieval endpoint + load-by-patient from the ingest store, or
  - (B) store expression in sessions (Supabase) and hydrate during bundle/analyze.

#### 5) Proof harness

- Add deterministic tests asserting:
  - expression in request → ends up in `profile["expression_data"]` and/or `tumor_context["expression"]`
  - units mismatch produces `expression_status=PRESENT_UNUSABLE_UNITS` (not “0.0” behavior)
  - SPE returns `gate_status=LOCKED_NO_EXPRESSION` when absent (already in `spe_engine`)

**Canonical closure tests (already pinned in backend audit harness):**
- `tests/audit/test_ovarian_resistance_stack_contracts.py::test_closure_rnaseq_p0_001_expression_contract_markers_present_and_mismatch_is_explicit` (xfail → must go green to close `RNASEQ-P0-001`)
- `docs/audits/ISSUE_REGISTER.yaml` entries:
  - `RNASEQ-P0-001`
  - `RES-OV-P0-001`

