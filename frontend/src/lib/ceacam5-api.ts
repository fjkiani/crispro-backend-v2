/**
 * CrisPRO CEACAM5 Intelligence Demo — API client
 * Brenus Pharma / STC-1010 program
 * Research Use Only — Not for Clinical Decision Making
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "https://crispro-backend-v2-production.up.railway.app";

// ── Types ─────────────────────────────────────────────────────────────────────

export type Asset = "SAR445877" | "SAR445953" | "tusamitamab" | "STC-1010";
export type PersonaId = "bd" | "cmo" | "cfo" | "scientist";

export interface GateSimulateRequest {
  asset: Asset;
  ceacam5_threshold: number;   // 0.0–1.0 (0=none, 0.5=≥50%, 0.8=≥80%)
  io_stringency: number;       // 0.0–1.0 (0=none, 1.0=strict pTMB≥28)
  liver_met: boolean;
  anti_correlated: boolean;
}

export interface GateBreakdown {
  ceacam5: { label: string; claim_type: string };
  io: { label: string; claim_type: string };
  correlation: { label: string; claim_type: string };
  liver_met: { label: string; claim_type: string };
}

export interface EnrollmentPool {
  n_per_year: number;
  viability: string;
  viability_color: "green" | "amber" | "red";
  gate_breakdown: GateBreakdown;
  claim_type: string;
}

export interface ORRProjection {
  low: number;
  high: number;
  label: string;
  claim_type: string;
}

export interface CostPerResponder {
  low: number | null;
  high: number | null;
  label: string;
  claim_type: string;
}

export interface FitScore {
  fit_A: number;
  archetype: string;
  claim_type: string;
}

export interface StructuralContradiction {
  active: boolean;
  message: string | null;
}

export interface Narrative {
  headline: string;
  pool_sentence: string;
  orr_sentence: string;
  cost_sentence: string;
  fit_sentence: string;
  risk_sentence: string | null;
  bottom_line: string;
}

export interface GateSimulateResponse {
  asset: Asset;
  archetype: string;
  enrollment_pool: EnrollmentPool;
  orr_projection: ORRProjection;
  cost_per_responder: CostPerResponder;
  fit_score: FitScore;
  structural_contradiction: StructuralContradiction;
  eu_hold_warning: string | null;
  narrative: Narrative;
  ruo_disclaimer: string;
}

export interface BremusScenario {
  id: string;
  title: string;
  subtitle: string;
  cancer_label: string;
  narrative: string;
  published_result: string;
  published_doi: string;
  pmcid: string;
  responder_profile: string;
  non_responder_profile: string;
  responder_fit: number;
  non_responder_fit: number;
  delta: string;
  verdict: string;
  claim_type: string;
}

export interface Comparator {
  core_id: string;
  trial_name: string;
  nct_id: string;
  t_vector: Record<string, number>;
  mechanism_validity: string;
  evidence_tier: string;
  fit_A: number;
  rank: number;
}

export interface ComparatorsResponse {
  p_vector: Record<string, number>;
  p_norm: number;
  p_vector_source: string;
  comparators: Comparator[];
  claim_type: string;
  ruo_disclaimer: string;
}

export interface KeyNumber {
  label: string;
  value: string;
  context: string;
  claim_type: string;
}

export interface WeakestLink {
  attack: string;
  our_number: string;
  fix: string;
}

export interface GateEconomicsScenario {
  gate: string;
  n_per_year: number;
  orr: string;
  cost_per_responder?: string;
  reduction?: string;
  note?: string;
  claim_type: string;
}

export interface PersonaData {
  id: PersonaId;
  label: string;
  their_question: string;
  primary_concern: string;
  highlighted_metrics: string[];
  key_numbers: KeyNumber[];
  questions: string[];
  // BD only
  deal_structure?: Record<string, unknown>[];
  // CMO only
  weakest_links?: WeakestLink[];
  // CFO only
  gate_economics?: Record<string, GateEconomicsScenario>;
  // Scientist only
  biomarker_dependency_map?: Record<string, unknown>;
}

export interface ArchetypeRow {
  id: string;
  trial: string;
  biomarker: string;
  observed_hr: string;
  zone: string;
  gate_2: string;
}

export interface GateEconomicsSummary {
  gates: Array<{
    gate: string;
    n_per_year: number;
    orr: string;
    cost_per_responder?: string;
    reduction?: string;
    caveat?: string;
    note?: string;
  }>;
}

export interface SanofiPayloadResponse {
  personas: Record<PersonaId, PersonaData>;
  archetype_table: ArchetypeRow[];
  gate_economics_summary: GateEconomicsSummary;
}

// ── API helpers ───────────────────────────────────────────────────────────────

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error((err as { detail: string }).detail || `API error ${res.status}`);
  }
  return res.json();
}

// ── Exported functions ────────────────────────────────────────────────────────

export async function getCeacam5Scenarios(): Promise<{ scenarios: BremusScenario[]; ruo_disclaimer: string }> {
  return apiFetch("/api/ceacam5/scenarios");
}

export async function gateSimulate(request: GateSimulateRequest): Promise<GateSimulateResponse> {
  return apiFetch("/api/ceacam5/gate-simulate", {
    method: "POST",
    body: JSON.stringify(request),
  });
}

export async function getComparators(): Promise<ComparatorsResponse> {
  return apiFetch("/api/ceacam5/comparators");
}

export async function getSanofiPayload(): Promise<SanofiPayloadResponse> {
  return apiFetch("/api/ceacam5/sanofi-payload");
}

export async function getCeacam5Health(): Promise<{ status: string; router: string }> {
  return apiFetch("/api/ceacam5/health");
}

// ── Static data (no API call needed) ─────────────────────────────────────────

export const ASSET_LABELS: Record<Asset, string> = {
  "SAR445877": "SAR445877 (PD1×IL-15)",
  "SAR445953": "SAR445953 (CEACAM5×CD3)",
  "tusamitamab": "Tusamitamab (ADC)",
  "STC-1010": "STC-1010 / BreAK CRC-001",
};

export const ASSET_DESCRIPTIONS: Record<Asset, string> = {
  "SAR445877": "IO-activating bispecific. Requires IO-permissive TME. Collapses in liver-met patients (EC-07).",
  "SAR445953": "CEACAM5×CD3 T-cell engager. Requires CEACAM5 expression. More robust to liver mets.",
  "tusamitamab": "CEACAM5-targeting ADC. EU clinical hold (France, Spain, Sweden, Netherlands) as of Mar 2026.",
  "STC-1010": "Haptenated whole-cell vaccine. IO-dominant mechanism. BreAK CRC-001 Phase Ia ongoing.",
};

export const PERSONA_LABELS: Record<PersonaId, string> = {
  bd: "Business Dev",
  cmo: "CMO",
  cfo: "CFO / Investor",
  scientist: "Scientist",
};

export const PERSONA_COLORS: Record<PersonaId, string> = {
  bd: "#0279EE",
  cmo: "#16a34a",
  cfo: "#9333ea",
  scientist: "#ea580c",
};

export const ASSAY_MARKERS = [
  {
    id: "gzmb",
    name: "GzmB (Granzyme B)",
    axis: "Effector Function",
    what_it_detects: "Active cytotoxic T-cell killing. GzmB+ = T-cells are engaged and killing.",
    current_status: "MISSING from BreAK CRC-001",
    positive_scenario: "GzmB+ with low ORR → priming works, killing works, bottleneck is elsewhere (trafficking, TME suppression).",
    negative_scenario: "GzmB- with low ORR → T-cells are not activated. Haptenation failed to prime effectors, or Tregs are suppressing.",
    color: "#0279EE",
  },
  {
    id: "tox",
    name: "TOX",
    axis: "Exhaustion Status",
    what_it_detects: "T-cell exhaustion master regulator. TOX+ = T-cells are present but exhausted.",
    current_status: "MISSING from BreAK CRC-001",
    positive_scenario: "TOX+ with low ORR → T-cells reached the tumor but became exhausted. Next experiment: anti-exhaustion combination (anti-LAG3, anti-TIM3).",
    negative_scenario: "TOX- with low ORR → T-cells are not exhausted but not killing. Suggests trafficking failure or MHC-I loss.",
    color: "#ea580c",
  },
  {
    id: "mhci",
    name: "MHC-I",
    axis: "Antigen Presentation",
    what_it_detects: "Tumor antigen presentation to CD8 T-cells. MHC-I loss = immune evasion.",
    current_status: "MISSING from BreAK CRC-001",
    positive_scenario: "MHC-I+ with low ORR → tumor is presenting antigen; T-cells are not recognizing or killing. Suggests exhaustion or trafficking failure.",
    negative_scenario: "MHC-I- with low ORR → tumor has lost antigen presentation. T-cells cannot see the target. Next experiment: MHC-I restoration (epigenetic agents).",
    color: "#16a34a",
  },
  {
    id: "tls",
    name: "TLS (Tertiary Lymphoid Structures)",
    axis: "Immune Architecture",
    what_it_detects: "Organized immune aggregates in tumor. TLS+ = sustained anti-tumor immune response.",
    current_status: "MISSING from BreAK CRC-001",
    positive_scenario: "TLS+ with low ORR → immune architecture is forming; response may be delayed. Consider extended follow-up or combination.",
    negative_scenario: "TLS- with low ORR → no organized immune response. Tumor microenvironment is fully suppressive. Most challenging scenario.",
    color: "#9333ea",
  },
];

export const LIQUID_BIOPSY_FALLBACK = [
  {
    label: "Tier 1 (Preferred)",
    method: "Paired tumor biopsies (on-treatment, Cycle 2)",
    markers: "GzmB, TOX, MHC-I, TLS — full panel",
    limitation: "40–60% dropout rate (patient refusal, necrotic/inaccessible lesions)",
    color: "#16a34a",
  },
  {
    label: "Tier 2 (If biopsies fail)",
    method: "ctDNA clearance + peripheral blood immunophenotyping",
    markers: "ctDNA at Cycle 2; peripheral GzmB+/TOX+ CD8 T-cells by flow cytometry",
    limitation: "Peripheral ≠ intratumoral. ctDNA measures burden reduction, not effector function.",
    color: "#0279EE",
  },
  {
    label: "Tier 3 (Minimum viable)",
    method: "ctDNA clearance alone",
    markers: "ctDNA at Cycle 2",
    limitation: "No immune mechanism data. Provides pharmacodynamic signal only.",
    color: "#d97706",
  },
];
