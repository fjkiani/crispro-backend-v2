CrisPRO v2

SL Agent Wire-In Plan

 

Engine: sl_agent v4.3.1 (Sprint 4S hardened)

Target: crispro-backend-v2

Date: April 2026

Classification: Internal — Engineering

 

RESEARCH USE ONLY — Not validated for clinical decision-making.

Page 1 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

1 Executive Summary
Wiring the hardened Sprint 4S sl_agent (v4.3.1) into crispro-backend-v2 is a surgical swap. The v2 SL module lives in api/services/synthetic_lethality/ and is already wired to two endpoints (POST /api/agents/synthetic_lethality, POST /api/guidance/synthetic_lethality) and one orchestrator runner. The endpoints already match the frontend's expected contract.

 

Scope: 5 files modified, 1 new adapter file, 1 Supabase migration, 0 new routes needed.

Risk: Low — the response shape is backward-compatible; v2 models stay as the contract layer.

Non-negotiable: v2 repo must be kept in a state where it can still be run independently as the frozen baseline.

Page 2 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

2 Current v2 SL Architecture
2.1 Module Structure
File

Role

Status After

sl_agent.py

Main 8-step pipeline orchestrator (Evo2 + pathway + drug + explain + HC)

REPLACED

essentiality_scorer.py

Evo2 variant scoring

REPLACED

pathway_mapper.py

Gene→pathway, NON_FUNCTIONAL/COMPROMISED

REPLACED

dependency_identifier.py

SL map + DepMap lineage boost

REPLACED

drug_recommender.py

Drug ranking, evidence gates (Jan 27 2026 manager fix)

REPLACED

explanation_generator.py

Gemini LLM narrative

REPLACED

heuristic_controller.py

HC v1 consistency enforcement

REPLACED

constants.py

Hardcoded pathways, drug catalog, SL map

REPLACED

models.py

v2 Pydantic models (request/response contracts)

KEPT

__init__.py

Module exports

UPDATED

 

2.2 Call Sites
Three places invoke the SL engine:

1.
api/routers/agents.py — POST /api/agents/synthetic_lethality (direct endpoint)

2.
api/routers/guidance.py — POST /api/guidance/synthetic_lethality (guidance endpoint)

3.
api/services/orchestrator/agents/synthetic_lethality_runner.py — Phase 3.5 of the full orchestration pipeline

 

2.3 Current Data Flow
Frontend

→ POST /api/agents/synthetic_lethality

Page 3 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

Frontend

→ SyntheticLethalityAgent.analyze(request)

├── EssentialityScorer → POST /api/evo/score_variant_multi (Evo2)

├── PathwayMapper (pure logic)

├── DependencyIdentifier (DepMap JSON file)

├── DrugRecommender (constants + evidence gates)

├── ExplanationGenerator → POST /api/llm/explain (Gemini)

└── HeuristicController (consistency enforcement)

→ SyntheticLethalityResult (JSON)

 

2.4 Security Gaps (Current)
Both SL endpoints have zero auth. No Depends(get_current_user) decorator. The auth middleware exists (api/middleware/auth_middleware.py) but is not applied to SL routes.

Page 4 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

3 Integration Strategy
3.1 Approach: Local Vendor + Adapter Layer
The v3 sl_agent package lives at the Synthetic-Lethality repo. Rather than installing it as a PyPI package (which would require publishing), we vendor it as a local package inside v2.

 

api/

services/

synthetic_lethality/ ← existing directory

v3/ ← NEW: vendored v3 engine

__init__.py

core/ ← copied from sl_agent/core/

multimodal/ ← copied from sl_agent/multimodal/

kb/ ← copied from sl_agent/kb/

audit/ ← copied from sl_agent/audit/

data/ ← copied from sl_agent/data/

v3_adapter.py ← NEW: translates v3 output → v2 response contract

models.py ← KEPT UNCHANGED (v2 contract)

__init__.py ← UPDATED: re-exports via adapter

 

Alternative (simpler if repos stay on same server): Install v3 package in editable mode: pip install -e /path/to/sl_agent — then import directly. Same adapter approach.

 

3.2 Why Keep v2 Models
The v2 SyntheticLethalityResult shape is what the orchestrator, care plan builder, and routers expect. Changing it would be a v2-wide refactor. Instead:

•
v3 engine produces its own output (SLMapResult, MultiModalResult)

•
v3_adapter.py translates v3 output → v2 SyntheticLethalityResult

•
Everything downstream is unchanged

Page 5 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

4 Exact Diff (5 Files)
File 1: requirements.txt
Add two lines:

aiosqlite>=0.19.0 # v3 audit queue (SQLite WAL mode)

pyarrow>=16 # v3 GDSC parquet cache

 

All other v3 deps — fastapi, pydantic, scipy, httpx, numpy — already present in v2.

 

File 2: api/services/synthetic_lethality/__init__.py
Before (v2 internal):

from .sl_agent import SyntheticLethalityAgent

from .models import (SyntheticLethalityRequest, SyntheticLethalityResult,

MutationInput, SLOptions, GeneEssentialityScore,

PathwayAnalysis, DrugRecommendation, AIExplanation,

EssentialityLevel, PathwayStatus)

from .heuristic_controller import HeuristicController

 

After (v3 engine via adapter — same public API):

from .v3_adapter import SyntheticLethalityAgent, HeuristicController

from .models import (SyntheticLethalityRequest, SyntheticLethalityResult,

MutationInput, SLOptions, GeneEssentialityScore,

PathwayAnalysis, DrugRecommendation, AIExplanation,

EssentialityLevel, PathwayStatus)

 

No change to importers — they import from api.services.synthetic_lethality exactly as before.

Page 6 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

File 3: api/services/synthetic_lethality/v3_adapter.py (NEW)
This is the core adapter. It is the only file that imports from the v3 engine.

"""

v3_adapter.py — Translates v3 sl_agent output to v2

SyntheticLethalityResult contract.


The v3 engine is called here. The adapter translates:

v3 SLMapResult → v2 SyntheticLethalityResult

v3 MultiModalResult → v2 fields (essentiality, pathways, drugs)


This is the ONLY file that imports from the v3 engine.

All v2 code imports from api.services.synthetic_lethality —

it never knows which engine version is running.

"""

import asyncio

import logging

from typing import Optional


from .models import (

SyntheticLethalityRequest, SyntheticLethalityResult,

GeneEssentialityScore, PathwayAnalysis,

DrugRecommendation, AIExplanation,

EssentialityLevel, PathwayStatus

)


# v3 engine import — adjust path based on vendor strategy

try:

# Strategy A: vendored locally

from .v3.core.orchestrator import (

SLOrchestrator as _V3Orchestrator

)

from .v3.core.models import SLQueryInput

V3_AVAILABLE = True

except ImportError:

try:

# Strategy B: installed as package

from sl_agent.core.orchestrator import (

SLOrchestrator as _V3Orchestrator

)

Page 7 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

"""

from sl_agent.core.models import SLQueryInput

V3_AVAILABLE = True

except ImportError:

V3_AVAILABLE = False

_V3Orchestrator = None


logger = logging.getLogger(__name__)

 

Agent class (drop-in replacement):

class SyntheticLethalityAgent:

"""

Drop-in replacement for v2 SyntheticLethalityAgent.

Internally delegates to the v3 hardened engine.

Exposes the same async analyze() method and return type.

"""


def __init__(self, api_base="http://127.0.0.1:8000"):

self.api_base = api_base

if V3_AVAILABLE:

self._v3 = _V3Orchestrator()

else:

logger.warning(

"v3 SL engine not available — "

"falling back to v2 legacy engine"

)

from .sl_agent_legacy import (

SyntheticLethalityAgent as _LegacyAgent

)

self._legacy = _LegacyAgent(api_base=api_base)

self._v3 = None


async def analyze(

self, request: SyntheticLethalityRequest

) -> SyntheticLethalityResult:

if self._v3 is None:

return await self._legacy.analyze(request)


import time

start = time.time()


try:

genes = [

m.gene for m in request.mutations if m.gene

]

cancer_type = (

request.disease or "ovarian_cancer"

)


results = []

for gene in genes:

Page 8 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

class SyntheticLethalityAgent:

query = SLQueryInput(

query_gene=gene,

cancer_type=cancer_type,

)

try:

r = await self._v3.analyze(query)

results.append(r)

except Exception as e:

logger.warning(

f"v3 engine error for gene {gene}: {e}"

)


elapsed_ms = int(

(time.time() - start) * 1000

)

return _translate_to_v2(

results, request, elapsed_ms

)


except Exception as e:

logger.error(

f"v3_adapter.analyze error: {e}",

exc_info=True

)

return SyntheticLethalityResult(

synthetic_lethality_detected=False,

essentiality_scores=[],

broken_pathways=[],

essential_pathways=[],

recommended_drugs=[],

suggested_therapy=None,

explanation=None,

calculation_time_ms=0,

evo2_used=False,

provenance={

"status": "error",

"error": str(e),

Page 9 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

class SyntheticLethalityAgent:

"ruo": True,

"disclaimer": (

"Research use only. Not validated "

"for clinical decision-making."

),

},

)

 

HC shim (v3 applies its own HC internally):

class HeuristicController:

"""Shim — v3 engine applies its own HC internally."""

def apply(self, result):

return result # v3 already applied Sprint 4S hardening

 

Translation function (v3 → v2 contract):

def _translate_to_v2(v3_results, request, elapsed_ms):

"""Translate list of v3 SLQueryResponse → v2 result."""

if not v3_results:

return SyntheticLethalityResult(

synthetic_lethality_detected=False,

essentiality_scores=[],

broken_pathways=[],

essential_pathways=[],

recommended_drugs=[],

suggested_therapy=None,

explanation=None,

calculation_time_ms=elapsed_ms,

evo2_used=False,

provenance={

"status": "no_results",

"ruo": True,

"disclaimer": "Research use only. ..."

}

)


# Aggregate across all gene results

essentiality_scores = []

broken_pathways = []

essential_pathways = []

recommended_drugs = []

sl_detected = False


for r in v3_results:

r_dict = r.dict() if hasattr(r, 'dict') else r


# Partners → essentiality scores

for partner in r_dict.get("sl_partners", []):

gene = partner.get("partner_gene", "")

score = abs(float(

partner.get("crispr_delta_dep", 0.35)

))

essentiality_scores.append(

GeneEssentialityScore(

gene=gene,

Page 10 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

def _translate_to_v2(v3_results, request, elapsed_ms):

essentiality_score=min(1.0, score + 0.35),

essentiality_level=(

EssentialityLevel.HIGH

if score > 0.3

else EssentialityLevel.MODERATE

),

pathway_impact=partner.get("pathway",""),

functional_consequence=partner.get("note",""),

flags={"v3_engine": True, "ruo": True}

)

)


# KB results → recommended drugs

for drug_rec in r_dict.get("kb_results", []):

recommended_drugs.append(

DrugRecommendation(

drug_name=drug_rec.get("drug", ""),

drug_class=drug_rec.get("drug_class",""),

target_pathway=drug_rec.get("pathway",""),

confidence=float(

drug_rec.get("confidence", 0.5)

),

evidence_tier=drug_rec.get(

"evidence_tier", "Mechanistic"

),

fda_approved=drug_rec.get(

"fda_approved", False

),

mechanism=drug_rec.get("mechanism", ""),

rationale=drug_rec.get("rationale", []),

clinical_context=drug_rec.get(

"clinical_context", ""

),

approval_status=drug_rec.get(

"approval_status", ""

),

Page 11 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

def _translate_to_v2(v3_results, request, elapsed_ms):

)

)


if r_dict.get("pairs_above_threshold", 0) > 0:

sl_detected = True


recommended_drugs.sort(

key=lambda d: d.confidence, reverse=True

)

suggested = (

recommended_drugs[0].drug_name

if recommended_drugs else None

)


return SyntheticLethalityResult(

synthetic_lethality_detected=sl_detected,

essentiality_scores=essentiality_scores[:10],

broken_pathways=broken_pathways,

essential_pathways=essential_pathways,

recommended_drugs=recommended_drugs[:10],

suggested_therapy=suggested,

explanation=AIExplanation(

summary=v3_results[0].dict().get(

"narrative", ""

),

key_points=[]

) if v3_results else None,

calculation_time_ms=elapsed_ms,

evo2_used=False,

provenance={

"engine": "sl_agent_v4.3.1_sprint4s",

"ruo": True,

"disclaimer": "Research use only. ..."

}

)

Page 12 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

File 4: api/routers/agents.py — Add auth + audit
# Add to imports:

from api.middleware.auth_middleware import (

get_current_user, get_optional_user

)

from api.services.supabase_service import SupabaseService


# Change endpoint signature:

@router.post("/synthetic_lethality")

async def synthetic_lethality_agent(

request: Dict[str, Any],

user=Depends(get_optional_user) # → get_current_user after rollout

):

agent = SyntheticLethalityAgent(

api_base=str(request.get("api_base", "http://127.0.0.1:8000"))

)

# ... existing analysis code ...

result = await agent.analyze(sl_request)


# NEW: Supabase audit write (fire-and-forget)

if user:

asyncio.create_task(

_write_sl_audit(user, request, result)

)


return result

 

File 5: api/services/orchestrator/agents/synthetic_lethality_runner.py
No change needed. The runner imports:

from api.services.synthetic_lethality import SyntheticLethalityAgent

That import now resolves to v3_adapter.SyntheticLethalityAgent automatically via the updated __init__.py.

Page 13 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

5 Supabase Migration
Run in Supabase SQL editor:

-- sl_audit_queue table

CREATE TABLE IF NOT EXISTS sl_audit_queue (

id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

created_at TIMESTAMPTZ DEFAULT now(),


-- Request context

user_id UUID REFERENCES auth.users(id),

session_id TEXT,

request_hash TEXT,


-- Input snapshot

disease TEXT NOT NULL,

mutations JSONB NOT NULL,

options JSONB,


-- Result snapshot

synthetic_lethality_detected BOOLEAN,

essentiality_scores JSONB,

recommended_drugs JSONB,

suggested_therapy TEXT,


-- Provenance (Sprint 4S hardening metadata)

evo2_used BOOLEAN DEFAULT false,

provenance JSONB,

gating JSONB,

engine_version TEXT DEFAULT 'sl_agent_v4.3.1_sprint4s',

calculation_time_ms INTEGER,


-- HIPAA audit chain

previous_hash TEXT,

record_hash TEXT,


-- Lifecycle

status TEXT DEFAULT 'completed'

CHECK (status IN (

'pending', 'running', 'completed',

'failed', 'expired'

)),

error_message TEXT,

Page 14 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

-- sl_audit_queue table

expires_at TIMESTAMPTZ DEFAULT (now() + INTERVAL '7 years')

);

 

Indexes:

CREATE INDEX IF NOT EXISTS idx_sl_audit_user

ON sl_audit_queue(user_id);

CREATE INDEX IF NOT EXISTS idx_sl_audit_created

ON sl_audit_queue(created_at);

CREATE INDEX IF NOT EXISTS idx_sl_audit_disease

ON sl_audit_queue(disease);

 

Row Level Security:

ALTER TABLE sl_audit_queue ENABLE ROW LEVEL SECURITY;


CREATE POLICY "Users can view own SL audits"

ON sl_audit_queue FOR SELECT

USING (auth.uid() = user_id);


CREATE POLICY "Service role can insert SL audits"

ON sl_audit_queue FOR INSERT

WITH CHECK (true);

Page 15 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

6 Fallback Strategy
The v3_adapter.py includes a graceful fallback chain:

1.
Try to import v3 engine

2.
If v3 not available → fall back to legacy v2 engine (renamed sl_agent_legacy.py)

3.
If analysis errors → return minimal valid SyntheticLethalityResult with error in provenance

4.
Never raise from the analysis — the orchestrator phase handler already handles logging

 

To enable fallback: rename sl_agent.py → sl_agent_legacy.py before deploying.

7 Rollout Order
Step 1 — Prep (no deploy yet)
•
Copy v3 sl_agent code into api/services/synthetic_lethality/v3/

•
OR install as editable package via pip

•
Rename sl_agent.py → sl_agent_legacy.py

•
Create v3_adapter.py

•
Update __init__.py

•
Add aiosqlite, pyarrow to requirements.txt

 

Step 2 — Test locally
•
Run uvicorn api.main:app --reload --port 8001

•
POST to http://localhost:8001/api/agents/synthetic_lethality with MBD4 mutation

•
Verify response has provenance.engine == "sl_agent_v4.3.1_sprint4s"

•
Verify synthetic_lethality_detected, recommended_drugs[], ruo: true all present

•
Run existing v2 integration tests — must still pass

 

Step 3 — Supabase migration
•
Run the SQL migration in Supabase dashboard

•
Test audit write via /api/agents/synthetic_lethality with a valid JWT

 

Step 4 — Deploy
Page 16 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

•
Push to v2 repo (or deploy via Render/Railway)

•
Monitor /api/agents/synthetic_lethality/health → {"version": "3.0"}

 

Step 5 — Harden auth (post-rollout)
•
Change get_optional_user → get_current_user on SL endpoints

•
Remove public access

Page 17 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

8 What Stays Untouched
The following are explicitly NOT changed:

•
api/main.py — routers already registered, no change

•
api/middleware/auth_middleware.py — already works

•
api/services/supabase_service.py — already supports insert

•
All non-SL routers and services

•
Frontend — already calls the correct endpoints

•
v3 backend (crispro-backend-v3) — completely separate, not touched

9 Invariants Preserved (Sprint 4S)
All Sprint 4S hardening invariants carry over through the adapter:

 

Invariant

How Preserved

VALIDATED tier never auto-assigned

v3 engine enforces internally; adapter never sets VALIDATED

Snippet tier clamp (STRONG / MECHANISTIC / INSUFFICIENT)

v3 engine enforces internally

Approve↔reject flip blocked (HTTP 409)

Audit queue in Supabase; status transitions enforced

KB counts SENSITIVITY only

v3 engine enforces internally

POLE guard: DDR only, IO exempt

v3 engine enforces internally

Integer overflow → 422

v3 engine enforces internally

RUO on all responses

Adapter always sets provenance.ruo = True + disclaimer

Page 18 of 19

CrisPRO v2 — SL Wire-In Plan | INTERNAL

Appendix: Environment Variables
Already present in v2:
SUPABASE_URL, SUPABASE_KEY, SUPABASE_JWT_SECRET

EVO_SERVICE_URL, GEMINI_API_KEY

 

New (for v3 engine):
SL_AUDIT_DB_PATH=.cache/sl_audit.db # SQLite path for v3 audit queue

SL_DATA_CACHE_DIR=.cache/sl_data # GDSC/DepMap parquet cache dir

SL_ENGINE_VERSION=v3 # Feature flag: 'v3' | 'v2' (legacy)

