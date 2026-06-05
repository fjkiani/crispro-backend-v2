/**
 * CrisPRO 8D Trial Simulator — Demo API client
 * Research Use Only — Not for Clinical Decision Making
 */

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "https://crispro-backend-v2-production.up.railway.app";

export const AXES = ["ddr", "mapk", "pi3k", "vegf", "her2", "io", "efflux", "rss"] as const;
export type Axis = (typeof AXES)[number];

export const AXIS_LABELS: Record<Axis, string> = {
  ddr:    "DNA Damage Repair",
  mapk:   "MAPK / RAS",
  pi3k:   "PI3K / AKT",
  vegf:   "VEGF / Angiogenesis",
  her2:   "HER2",
  io:     "Immune Oncology",
  efflux: "Drug Efflux",
  rss:    "Replication Stress",
};

export type PatientVector = Record<Axis, number>;

export interface DemoScenario {
  id: string;
  cancer_type: string;
  cancer_label: string;
  title: string;
  subtitle: string;
  narrative: string;
  published_result: string;
  published_doi: string;
  target_nct_id: string;
  target_trial_name: string;
  evasion_axis: Axis;
  evasion_label: string;
  evasion_description: string;
  responder_vector: PatientVector;
  non_responder_vector: PatientVector;
  responder_label: string;
  non_responder_label: string;
}

export interface RankedTrial {
  rank: number;
  nct_id: string;
  title: string;
  score: number;
  is_target: boolean;
}

export interface SimulateResponse {
  total_scored: number;
  top_trials: RankedTrial[];
  target_trial: RankedTrial | null;
  delta_to_top: number | null;
  ruo_disclaimer: string;
}

export interface ScenariosResponse {
  scenarios: DemoScenario[];
  axis_labels: Record<Axis, string>;
  axes: Axis[];
  ruo_disclaimer: string;
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...options.headers },
    ...options,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `API error ${res.status}`);
  }
  return res.json();
}

export async function getScenarios(): Promise<ScenariosResponse> {
  return apiFetch("/api/demo/scenarios");
}

export async function simulate(
  patient_vector: PatientVector,
  target_nct_id?: string,
  top_k = 10
): Promise<SimulateResponse> {
  return apiFetch("/api/demo/simulate", {
    method: "POST",
    body: JSON.stringify({ patient_vector, target_nct_id, top_k }),
  });
}

export async function demoHealth(): Promise<{ status: string; trials_loaded: number }> {
  return apiFetch("/api/demo/health");
}
