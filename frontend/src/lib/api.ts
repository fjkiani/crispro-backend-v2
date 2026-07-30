/**
 * VetOnco API client — wraps crispro-backend-v2 canine endpoints
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

async function apiFetch<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
    ...options,
  });

  if (!res.ok) {
    const error = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(error.detail || `API error ${res.status}`);
  }

  return res.json();
}

// ─── TCC Scorer ────────────────────────────────────────────────────────────

export interface TCCScorerRequest {
  pet_id?: string;
  breed: string;
  weight_kg: number;
  braf_status: "BRAF_V595E_positive" | "BRAF_WT" | "unknown";
  msh2_loss?: boolean | null;
  expression_profile?: Record<string, number>;
  subtype?: string;
}

export interface DrugRecommendation {
  rank: number;
  drug: string;
  score: number;
  evidence_tier: string;
  mechanism: string;
  target_genes: string[];
  braf_required: boolean;
  msh2_required: boolean;
  breed_bonus_applied: boolean;
  quarantine_flag: boolean;
}

export interface TCCScorerResponse {
  pet_id?: string;
  breed: string;
  weight_kg: number;
  braf_status: string;
  msh2_loss?: boolean;
  subtype: string;
  subtype_confidence: number;
  recommendations: DrugRecommendation[];
  quarantined_drugs: string[];
  session_id: string;
  scored_at: string;
  ruo: string;
}

export async function scoreTCC(req: TCCScorerRequest): Promise<TCCScorerResponse> {
  return apiFetch("/api/canine/tcc/score", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

// ─── Dosage ────────────────────────────────────────────────────────────────

export interface DosageRequest {
  drug_name: string;
  weight_kg: number;
  braf_status?: string;
  msh2_loss?: boolean;
  creatinine_mg_dl?: number;
  bun_mg_dl?: number;
  alt_u_l?: number;
  ast_u_l?: number;
}

export interface DosageResult {
  drug: string;
  weight_kg: number;
  bsa_m2: number;
  dose_mg: number;
  adjusted_dose_mg: number;
  dose_unit: string;
  dose_per_kg?: number;
  route: string;
  frequency: string;
  with_food: boolean;
  renal_adjustment_factor: number;
  hepatic_adjustment_factor: number;
  monitoring: string[];
  safety_flags: string[];
  contraindications_triggered: string[];
  compounding_note: string;
  evidence_refs: string[];
  tier: string;
  gate_status: "DOSED" | "CONTRAINDICATED" | "PARTIAL";
}

export async function computeDosage(req: DosageRequest): Promise<DosageResult> {
  return apiFetch("/api/canine/tcc/dosage", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export interface PanelDosageRequest {
  weight_kg: number;
  braf_status?: string;
  msh2_loss?: boolean;
  creatinine_mg_dl?: number;
  bun_mg_dl?: number;
  alt_u_l?: number;
  ast_u_l?: number;
  drugs?: string[];
}

export interface PanelDosageResponse {
  weight_kg: number;
  dosages: Record<string, DosageResult>;
  count: number;
}

export async function computePanelDosage(req: PanelDosageRequest): Promise<PanelDosageResponse> {
  return apiFetch("/api/canine/tcc/dosage/panel", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

// ─── Recipe ────────────────────────────────────────────────────────────────

export interface RecipeRequest {
  pet_name: string;
  breed: string;
  weight_kg: number;
  braf_status: string;
  msh2_loss_confirmed: boolean;
  subtype: string;
  session_id?: string;
  recommendations: DrugRecommendation[];
  creatinine_mg_dl?: number;
  bun_mg_dl?: number;
  alt_u_l?: number;
  ast_u_l?: number;
}

export interface RecipeResponse {
  session_id: string;
  recipe_card: Record<string, unknown>;
  printable_text: string;
}

export async function generateRecipe(req: RecipeRequest): Promise<RecipeResponse> {
  return apiFetch("/api/canine/tcc/recipe", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

// ─── Compounds ─────────────────────────────────────────────────────────────

export interface CompoundData {
  drug_name: string;
  chembl_id?: string;
  ic50_nm?: number;
  canine_cmax_nm?: number;
  gap_ratio?: number;
  verdict: "ACHIEVABLE" | "MARGINAL" | "UNACHIEVABLE" | "UNKNOWN_GAP";
  mw_freebase?: number;
  smiles?: string;
  pref_name: string;
  source: string;
}

export async function lookupCompounds(drugNames: string[]): Promise<{ compounds: Record<string, CompoundData> }> {
  return apiFetch("/api/canine/tcc/compounds", {
    method: "POST",
    body: JSON.stringify({ drug_names: drugNames }),
  });
}

// ─── Tests ─────────────────────────────────────────────────────────────────

export interface TestLogRequest {
  pet_id: string;
  owner_id: string;
  test_type: string;
  test_date: string;
  values: Record<string, unknown>;
}

export interface TestAlert {
  severity: "CRITICAL" | "HIGH" | "MODERATE" | "LOW";
  category: string;
  message: string;
  action: string;
  drug_implicated?: string;
}

export interface DrugAdjustmentFlag {
  drug: string;
  action: string;
  reason: string;
  urgency: string;
}

export interface NextTestRec {
  test_type: string;
  priority: string;
  timing: string;
  reason: string;
}

export interface TestAnalysisResult {
  test_type: string;
  test_date: string;
  pet_id: string;
  findings: Array<Record<string, unknown>>;
  alerts: TestAlert[];
  drug_adjustment_flags: DrugAdjustmentFlag[];
  next_test_recommendations: NextTestRec[];
  overall_status: "STABLE" | "CONCERNING" | "CRITICAL" | "RESPONDING" | "PROGRESSING";
  summary: string;
  analyzed_at: string;
}

export async function logTestResults(req: TestLogRequest): Promise<{ record_id: string }> {
  return apiFetch("/api/canine/tcc/tests", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function analyzeTests(req: {
  pet_id: string;
  test_type: string;
  test_date: string;
  values: Record<string, unknown>;
  current_drugs?: string[];
  weight_kg?: number;
  braf_status?: string;
}): Promise<TestAnalysisResult> {
  return apiFetch("/api/canine/tcc/analyze-tests", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export async function getTestHistory(petId: string, testType?: string): Promise<{ records: TestAnalysisResult[] }> {
  const params = testType ? `?test_type=${testType}` : "";
  return apiFetch(`/api/canine/tcc/tests/${petId}${params}`);
}

// ─── Health ────────────────────────────────────────────────────────────────

export async function checkHealth(): Promise<{ status: string; module: string }> {
  return apiFetch("/api/canine/health");
}
