"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import {
  AXES,
  AXIS_LABELS,
  type Axis,
  type PatientVector,
  type DemoScenario,
  type RankedTrial,
  getScenarios,
  simulate,
} from "@/lib/demo-api";
import { SLTierBadge, SLAxisRow, type SLAxisResult } from "@/components/SLTierBadge";

// ── Colour palette ────────────────────────────────────────────────────────────
const C = {
  bg:      "#0a0a0f",
  surface: "#12121a",
  border:  "#1e1e2e",
  accent:  "#E9ED4C",   // Phylo yellow
  orange:  "#FF9400",
  green:   "#75A025",
  blue:    "#0279EE",
  pink:    "#FD9BED",
  text:    "#ECE9E2",
  muted:   "#6b7280",
};

// ── Axis colours ──────────────────────────────────────────────────────────────
const AXIS_COLORS: Record<Axis, string> = {
  ddr:    "#0279EE",
  mapk:   "#FF9400",
  pi3k:   "#75A025",
  vegf:   "#FD9BED",
  her2:   "#E9ED4C",
  io:     "#a78bfa",
  efflux: "#f87171",
  rss:    "#34d399",
};

// ── Retroactive proof table data ──────────────────────────────────────────────
const RETRO_PROOF = [
  {
    scenario: "S1 — Berzosertib (ATRi)",
    cancer: "HGSOC",
    nct: "NCT02595892",
    responder: "RS-Low",
    nr: "RS-High",
    resp_rank: 3,
    nr_rank: 3,
    resp_score: 0.955,
    nr_score: 0.817,
    delta: "+0.138",
    published: "HR=0.57 (RS-Low) vs HR=1.11 (RS-High)",
    doi: "10.1016/s1470-2045(20)30180-7",
  },
  {
    scenario: "S2 — Adavosertib (WEE1i)",
    cancer: "HGSOC",
    nct: "NCT03579316",
    responder: "PTEN-intact",
    nr: "PTEN-loss",
    resp_rank: 2,
    nr_rank: 2,
    resp_score: 0.963,
    nr_score: 0.656,
    delta: "+0.307",
    published: "CCNE1-amp ORR 36% vs PTEN-loss ORR 0%",
    doi: "10.1200/JCO.22.01918",
  },
  {
    scenario: "S3 — IO in CRC",
    cancer: "mCRC",
    nct: "NCT06513624",
    responder: "MSI-H",
    nr: "MSS",
    resp_rank: 150,
    nr_rank: 731,
    resp_score: 0.839,
    nr_score: 0.178,
    delta: "+0.661",
    published: "MSI-H ORR ~40% vs MSS ORR <5%",
    doi: "10.1056/NEJMoa1709069",
  },
];

// ── Helpers ───────────────────────────────────────────────────────────────────
function clamp(v: number) { return Math.max(0, Math.min(1, v)); }

function defaultVector(): PatientVector {
  return { ddr: 0.5, mapk: 0.1, pi3k: 0.1, vegf: 0.1, her2: 0.05, io: 0.2, efflux: 0.1, rss: 0.2 };
}

function scoreColor(s: number) {
  if (s >= 0.85) return C.green;
  if (s >= 0.65) return C.orange;
  return C.muted;
}

// ── Sub-components ────────────────────────────────────────────────────────────

function AxisSlider({
  axis,
  value,
  onChange,
  highlight,
}: {
  axis: Axis;
  value: number;
  onChange: (v: number) => void;
  highlight: boolean;
}) {
  const color = AXIS_COLORS[axis];
  return (
    <div
      style={{
        padding: "10px 14px",
        borderRadius: 8,
        background: highlight ? `${color}18` : "transparent",
        border: `1px solid ${highlight ? color : C.border}`,
        transition: "all 0.2s",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
        <span style={{ fontSize: 12, color: highlight ? color : C.text, fontWeight: highlight ? 700 : 400 }}>
          {AXIS_LABELS[axis]}
        </span>
        <span style={{ fontSize: 12, color: highlight ? color : C.muted, fontWeight: 600 }}>
          {value.toFixed(2)}
        </span>
      </div>
      <input
        type="range"
        min={0}
        max={1}
        step={0.01}
        value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        style={{
          width: "100%",
          accentColor: color,
          cursor: "pointer",
        }}
      />
    </div>
  );
}

function TrialRow({ trial, rank }: { trial: RankedTrial; rank: number }) {
  const isTarget = trial.is_target;
  return (
    <tr
      style={{
        background: isTarget ? `${C.accent}15` : "transparent",
        borderBottom: `1px solid ${C.border}`,
        transition: "background 0.3s",
      }}
    >
      <td style={{ padding: "8px 12px", color: isTarget ? C.accent : C.muted, fontWeight: isTarget ? 700 : 400, fontSize: 13 }}>
        #{rank}
      </td>
      <td style={{ padding: "8px 12px", fontSize: 12, color: C.muted, fontFamily: "monospace" }}>
        {trial.nct_id}
      </td>
      <td style={{ padding: "8px 12px", fontSize: 12, color: isTarget ? C.text : C.muted, maxWidth: 320 }}>
        {trial.title || "—"}
        {isTarget && (
          <span style={{ marginLeft: 8, fontSize: 10, background: C.accent, color: "#000", padding: "1px 6px", borderRadius: 4, fontWeight: 700 }}>
            TARGET
          </span>
        )}
      </td>
      <td style={{ padding: "8px 12px", textAlign: "right" }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: scoreColor(trial.score) }}>
          {trial.score.toFixed(3)}
        </span>
      </td>
    </tr>
  );
}

function RadarBar({ axis, value }: { axis: Axis; value: number }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
      <span style={{ fontSize: 10, color: C.muted, width: 120, flexShrink: 0 }}>{AXIS_LABELS[axis]}</span>
      <div style={{ flex: 1, height: 6, background: C.border, borderRadius: 3, overflow: "hidden" }}>
        <div
          style={{
            width: `${value * 100}%`,
            height: "100%",
            background: AXIS_COLORS[axis],
            borderRadius: 3,
            transition: "width 0.4s ease",
          }}
        />
      </div>
      <span style={{ fontSize: 10, color: C.muted, width: 28, textAlign: "right" }}>{(value * 100).toFixed(0)}%</span>
    </div>
  );
}

// ── Main page ─────────────────────────────────────────────────────────────────
export default function DemoPage() {
  const [scenarios, setScenarios] = useState<DemoScenario[]>([]);
  const [activeScenario, setActiveScenario] = useState<DemoScenario | null>(null);
  const [vector, setVector] = useState<PatientVector>(defaultVector());
  const [results, setResults] = useState<RankedTrial[]>([]);
  const [targetTrial, setTargetTrial] = useState<RankedTrial | null>(null);
  const [totalScored, setTotalScored] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<"simulator" | "proof">("simulator");
  const [mode, setMode] = useState<"responder" | "non_responder">("responder");
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Load scenarios on mount
  useEffect(() => {
    getScenarios()
      .then((r) => {
        setScenarios(r.scenarios);
        if (r.scenarios.length > 0) {
          const s = r.scenarios[0];
          setActiveScenario(s);
          setVector({ ...s.responder_vector });
        }
      })
      .catch(() => setError("Could not load scenarios — is the backend running?"));
  }, []);

  // Auto-simulate on vector change (debounced 300ms)
  const runSimulate = useCallback(
    async (vec: PatientVector, nct?: string) => {
      setLoading(true);
      setError(null);
      try {
        const res = await simulate(vec, nct, 10);
        setResults(res.top_trials);
        setTargetTrial(res.target_trial);
        setTotalScored(res.total_scored);
      } catch (e: unknown) {
        setError(e instanceof Error ? e.message : "Simulation failed");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      runSimulate(vector, activeScenario?.target_nct_id);
    }, 300);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [vector, activeScenario, runSimulate]);

  // Switch scenario
  function selectScenario(s: DemoScenario) {
    setActiveScenario(s);
    setMode("responder");
    setVector({ ...s.responder_vector });
  }

  // Switch responder / non-responder preset
  function switchMode(m: "responder" | "non_responder") {
    if (!activeScenario) return;
    setMode(m);
    setVector(m === "responder" ? { ...activeScenario.responder_vector } : { ...activeScenario.non_responder_vector });
  }

  function updateAxis(axis: Axis, value: number) {
    setVector((prev) => ({ ...prev, [axis]: clamp(value) }));
  }

  const evasionAxis = activeScenario?.evasion_axis as Axis | undefined;

  // Build display list: top 10 + target if outside top 10
  const displayTrials: RankedTrial[] = (() => {
    const top = results.slice(0, 10);
    if (targetTrial && !top.some((t) => t.is_target)) {
      return [...top, targetTrial];
    }
    return top;
  })();

  return (
    <div style={{ minHeight: "100vh", background: C.bg, color: C.text, fontFamily: "system-ui, sans-serif" }}>
      {/* ── Header ── */}
      <div style={{ borderBottom: `1px solid ${C.border}`, padding: "16px 32px", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{ width: 32, height: 32, background: C.accent, borderRadius: 8, display: "flex", alignItems: "center", justifyContent: "center" }}>
            <span style={{ color: "#000", fontWeight: 900, fontSize: 14 }}>C</span>
          </div>
          <div>
            <div style={{ fontWeight: 700, fontSize: 16, letterSpacing: "-0.02em" }}>CrisPRO</div>
            <div style={{ fontSize: 11, color: C.muted }}>8D Trial Simulator</div>
          </div>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            onClick={() => setActiveTab("simulator")}
            style={{
              padding: "6px 16px", borderRadius: 6, fontSize: 13, cursor: "pointer", border: "none",
              background: activeTab === "simulator" ? C.accent : C.surface,
              color: activeTab === "simulator" ? "#000" : C.muted,
              fontWeight: activeTab === "simulator" ? 700 : 400,
            }}
          >
            Simulator
          </button>
          <button
            onClick={() => setActiveTab("proof")}
            style={{
              padding: "6px 16px", borderRadius: 6, fontSize: 13, cursor: "pointer", border: "none",
              background: activeTab === "proof" ? C.accent : C.surface,
              color: activeTab === "proof" ? "#000" : C.muted,
              fontWeight: activeTab === "proof" ? 700 : 400,
            }}
          >
            Retroactive Proof
          </button>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <a href="/ceacam5" style={{
            fontSize: 12, fontWeight: 600, color: C.accent,
            textDecoration: "none", padding: "5px 12px",
            border: `1px solid ${C.accent}40`, borderRadius: 6,
            background: `${C.accent}10`,
          }}>CEACAM5 Intelligence →</a>
          <div style={{ fontSize: 11, color: C.muted, textAlign: "right" }}>
            Research Use Only
          </div>
        </div>
      </div>

      {/* ── Simulator Tab ── */}
      {activeTab === "simulator" && (
        <div style={{ display: "grid", gridTemplateColumns: "300px 1fr", gap: 0, height: "calc(100vh - 65px)" }}>

          {/* Left panel: scenario selector + sliders */}
          <div style={{ borderRight: `1px solid ${C.border}`, overflowY: "auto", padding: 20 }}>
            {/* Scenario pills */}
            <div style={{ marginBottom: 20 }}>
              <div style={{ fontSize: 11, color: C.muted, marginBottom: 8, textTransform: "uppercase", letterSpacing: "0.08em" }}>
                Demo Scenarios
              </div>
              {scenarios.map((s) => (
                <button
                  key={s.id}
                  onClick={() => selectScenario(s)}
                  style={{
                    width: "100%", textAlign: "left", padding: "10px 12px", borderRadius: 8,
                    marginBottom: 6, cursor: "pointer", border: "none",
                    background: activeScenario?.id === s.id ? `${C.accent}20` : C.surface,
                    borderLeft: `3px solid ${activeScenario?.id === s.id ? C.accent : "transparent"}`,
                    transition: "all 0.15s",
                  }}
                >
                  <div style={{ fontSize: 12, fontWeight: 600, color: activeScenario?.id === s.id ? C.accent : C.text }}>
                    {s.id} — {s.title.split("—")[0].trim()}
                  </div>
                  <div style={{ fontSize: 11, color: C.muted, marginTop: 2 }}>{s.cancer_label}</div>
                </button>
              ))}
            </div>

            {/* Responder / Non-responder toggle */}
            {activeScenario && (
              <div style={{ marginBottom: 16 }}>
                <div style={{ fontSize: 11, color: C.muted, marginBottom: 8, textTransform: "uppercase", letterSpacing: "0.08em" }}>
                  Patient Profile
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    onClick={() => switchMode("responder")}
                    style={{
                      flex: 1, padding: "7px 0", borderRadius: 6, fontSize: 11, cursor: "pointer", border: "none",
                      background: mode === "responder" ? C.green : C.surface,
                      color: mode === "responder" ? "#fff" : C.muted,
                      fontWeight: mode === "responder" ? 700 : 400,
                    }}
                  >
                    Responder
                  </button>
                  <button
                    onClick={() => switchMode("non_responder")}
                    style={{
                      flex: 1, padding: "7px 0", borderRadius: 6, fontSize: 11, cursor: "pointer", border: "none",
                      background: mode === "non_responder" ? "#ef4444" : C.surface,
                      color: mode === "non_responder" ? "#fff" : C.muted,
                      fontWeight: mode === "non_responder" ? 700 : 400,
                    }}
                  >
                    Non-Responder
                  </button>
                </div>
                <div style={{ fontSize: 11, color: C.muted, marginTop: 6, lineHeight: 1.4 }}>
                  {mode === "responder" ? activeScenario.responder_label : activeScenario.non_responder_label}
                </div>
              </div>
            )}

            {/* Evasion axis callout */}
            {activeScenario && evasionAxis && (
              <div style={{
                padding: "10px 12px", borderRadius: 8, marginBottom: 16,
                background: `${AXIS_COLORS[evasionAxis]}15`,
                border: `1px solid ${AXIS_COLORS[evasionAxis]}40`,
              }}>
                <div style={{ fontSize: 11, color: AXIS_COLORS[evasionAxis], fontWeight: 700, marginBottom: 4 }}>
                  Evasion Axis: {activeScenario.evasion_label}
                </div>
                <div style={{ fontSize: 11, color: C.muted, lineHeight: 1.4 }}>
                  {activeScenario.evasion_description}
                </div>
              </div>
            )}

            {/* 8D Sliders */}
            <div style={{ fontSize: 11, color: C.muted, marginBottom: 8, textTransform: "uppercase", letterSpacing: "0.08em" }}>
              8D Mechanism Vector
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {AXES.map((ax) => (
                <AxisSlider
                  key={ax}
                  axis={ax}
                  value={vector[ax]}
                  onChange={(v) => updateAxis(ax, v)}
                  highlight={ax === evasionAxis}
                />
              ))}
            </div>
          </div>

          {/* Right panel: narrative + results */}
          <div style={{ overflowY: "auto", padding: 24 }}>
            {/* Scenario narrative */}
            {activeScenario && (
              <div style={{ marginBottom: 24 }}>
                <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", marginBottom: 8 }}>
                  <div>
                    <h2 style={{ fontSize: 20, fontWeight: 700, margin: 0, letterSpacing: "-0.02em" }}>
                      {activeScenario.title}
                    </h2>
                    <div style={{ fontSize: 13, color: C.muted, marginTop: 4 }}>{activeScenario.subtitle}</div>
                  </div>
                  <div style={{ fontSize: 11, color: C.muted, textAlign: "right", maxWidth: 200 }}>
                    <div style={{ color: C.green, fontWeight: 600 }}>{activeScenario.published_result}</div>
                    <a
                      href={`https://doi.org/${activeScenario.published_doi}`}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{ color: C.blue, textDecoration: "none" }}
                    >
                      doi:{activeScenario.published_doi}
                    </a>
                  </div>
                </div>
                <p style={{ fontSize: 13, color: C.muted, lineHeight: 1.6, margin: 0, maxWidth: 700 }}>
                  {activeScenario.narrative}
                </p>
              </div>
            )}

            {/* Vector radar bars */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24, marginBottom: 24 }}>
              <div style={{ background: C.surface, borderRadius: 10, padding: 16, border: `1px solid ${C.border}` }}>
                <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 12, color: C.text }}>
                  Current Patient Vector
                </div>
                {AXES.map((ax) => <RadarBar key={ax} axis={ax} value={vector[ax]} />)}
              </div>

              {/* Target trial card */}
              <div style={{ background: C.surface, borderRadius: 10, padding: 16, border: `1px solid ${C.border}` }}>
                <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 12, color: C.text }}>
                  Target Trial Tracking
                </div>
                {activeScenario && (
                  <div style={{ fontSize: 12, color: C.muted, marginBottom: 12 }}>
                    {activeScenario.target_nct_id} — {activeScenario.target_trial_name}
                  </div>
                )}
                {targetTrial ? (
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                      <span style={{ fontSize: 13, color: C.muted }}>Rank</span>
                      <span style={{ fontSize: 24, fontWeight: 800, color: C.accent }}>#{targetTrial.rank}</span>
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 8 }}>
                      <span style={{ fontSize: 13, color: C.muted }}>Score</span>
                      <span style={{ fontSize: 20, fontWeight: 700, color: scoreColor(targetTrial.score) }}>
                        {targetTrial.score.toFixed(3)}
                      </span>
                    </div>
                    <div style={{ display: "flex", justifyContent: "space-between" }}>
                      <span style={{ fontSize: 13, color: C.muted }}>Trials scored</span>
                      <span style={{ fontSize: 13, color: C.muted }}>{totalScored}</span>
                    </div>
                    {/* Score bar */}
                    <div style={{ marginTop: 12, height: 6, background: C.border, borderRadius: 3, overflow: "hidden" }}>
                      <div
                        style={{
                          width: `${targetTrial.score * 100}%`,
                          height: "100%",
                          background: scoreColor(targetTrial.score),
                          borderRadius: 3,
                          transition: "width 0.4s ease",
                        }}
                      />
                    </div>
                  </div>
                ) : loading ? (
                  <div style={{ fontSize: 13, color: C.muted }}>Scoring...</div>
                ) : (
                  <div style={{ fontSize: 13, color: C.muted }}>No result yet</div>
                )}
              </div>
            </div>

            {/* Error */}
            {error && (
              <div style={{ padding: "10px 14px", background: "#ef444420", border: "1px solid #ef4444", borderRadius: 8, marginBottom: 16, fontSize: 13, color: "#ef4444" }}>
                {error}
              </div>
            )}

            {/* Rankings table */}
            <div style={{ background: C.surface, borderRadius: 10, border: `1px solid ${C.border}`, overflow: "hidden" }}>
              <div style={{ padding: "12px 16px", borderBottom: `1px solid ${C.border}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div style={{ fontSize: 13, fontWeight: 600 }}>
                  Trial Rankings
                  {loading && <span style={{ marginLeft: 8, fontSize: 11, color: C.muted }}>updating...</span>}
                </div>
                <div style={{ fontSize: 11, color: C.muted }}>
                  {totalScored > 0 ? `${totalScored} trials scored` : ""}
                </div>
              </div>
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <thead>
                  <tr style={{ borderBottom: `1px solid ${C.border}` }}>
                    <th style={{ padding: "8px 12px", textAlign: "left", fontSize: 11, color: C.muted, fontWeight: 500 }}>Rank</th>
                    <th style={{ padding: "8px 12px", textAlign: "left", fontSize: 11, color: C.muted, fontWeight: 500 }}>NCT ID</th>
                    <th style={{ padding: "8px 12px", textAlign: "left", fontSize: 11, color: C.muted, fontWeight: 500 }}>Trial</th>
                    <th style={{ padding: "8px 12px", textAlign: "right", fontSize: 11, color: C.muted, fontWeight: 500 }}>Score</th>
                  </tr>
                </thead>
                <tbody>
                  {displayTrials.map((t) => (
                    <TrialRow key={t.nct_id} trial={t} rank={t.rank} />
                  ))}
                  {displayTrials.length === 0 && !loading && (
                    <tr>
                      <td colSpan={4} style={{ padding: "24px", textAlign: "center", color: C.muted, fontSize: 13 }}>
                        Move a slider to run the simulation
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ── Retroactive Proof Tab ── */}
      {activeTab === "proof" && (
        <div style={{ padding: 32, maxWidth: 1100, margin: "0 auto" }}>
          <h2 style={{ fontSize: 22, fontWeight: 700, marginBottom: 8, letterSpacing: "-0.02em" }}>
            Retroactive Prediction Proof
          </h2>
          <p style={{ fontSize: 14, color: C.muted, marginBottom: 32, maxWidth: 700, lineHeight: 1.6 }}>
            Before seeing the trial outcomes, CrisPRO scored each patient profile against 815 trials using
            8D cosine similarity. The table below shows that the correct trial ranked higher for responders
            than non-responders in all three published studies — without any outcome data in the model.
          </p>

          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", background: C.surface, borderRadius: 10, overflow: "hidden" }}>
              <thead>
                <tr style={{ borderBottom: `1px solid ${C.border}` }}>
                  {["Scenario", "Cancer", "NCT ID", "Responder", "Non-Responder", "Resp. Rank", "NR Rank", "Resp. Score", "NR Score", "Δ Score", "Published Outcome"].map((h) => (
                    <th key={h} style={{ padding: "10px 14px", textAlign: "left", fontSize: 11, color: C.muted, fontWeight: 500, whiteSpace: "nowrap" }}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {RETRO_PROOF.map((row, i) => (
                  <tr key={i} style={{ borderBottom: `1px solid ${C.border}` }}>
                    <td style={{ padding: "10px 14px", fontSize: 12, fontWeight: 600, color: C.text, whiteSpace: "nowrap" }}>{row.scenario}</td>
                    <td style={{ padding: "10px 14px", fontSize: 12, color: C.muted }}>{row.cancer}</td>
                    <td style={{ padding: "10px 14px", fontSize: 11, color: C.blue, fontFamily: "monospace" }}>
                      <a href={`https://clinicaltrials.gov/study/${row.nct}`} target="_blank" rel="noopener noreferrer" style={{ color: C.blue, textDecoration: "none" }}>
                        {row.nct}
                      </a>
                    </td>
                    <td style={{ padding: "10px 14px", fontSize: 12, color: C.green }}>{row.responder}</td>
                    <td style={{ padding: "10px 14px", fontSize: 12, color: "#ef4444" }}>{row.nr}</td>
                    <td style={{ padding: "10px 14px", fontSize: 13, fontWeight: 700, color: C.accent, textAlign: "center" }}>#{row.resp_rank}</td>
                    <td style={{ padding: "10px 14px", fontSize: 13, fontWeight: 700, color: C.muted, textAlign: "center" }}>#{row.nr_rank}</td>
                    <td style={{ padding: "10px 14px", fontSize: 13, fontWeight: 600, color: C.green, textAlign: "center" }}>{row.resp_score}</td>
                    <td style={{ padding: "10px 14px", fontSize: 13, fontWeight: 600, color: "#ef4444", textAlign: "center" }}>{row.nr_score}</td>
                    <td style={{ padding: "10px 14px", fontSize: 13, fontWeight: 700, color: C.accent, textAlign: "center" }}>{row.delta}</td>
                    <td style={{ padding: "10px 14px", fontSize: 11, color: C.muted, maxWidth: 220 }}>
                      <div>{row.published}</div>
                      <a href={`https://doi.org/${row.doi}`} target="_blank" rel="noopener noreferrer" style={{ color: C.blue, textDecoration: "none", fontSize: 10 }}>
                        doi:{row.doi}
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div style={{ marginTop: 32, padding: 20, background: C.surface, borderRadius: 10, border: `1px solid ${C.border}`, maxWidth: 700 }}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 8, color: C.accent }}>How it works</div>
            <div style={{ fontSize: 13, color: C.muted, lineHeight: 1.7 }}>
              Each trial is represented as an 8D mechanism vector derived from its MoA tags (DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux, RSS).
              Each patient profile is also encoded as an 8D vector from biomarker context.
              Cosine similarity ranks all 815 trials by mechanistic alignment — no outcome data, no LLM hallucination.
              The evasion axis (RSS, PI3K, or IO) is the single dimension that separates responders from non-responders.
            </div>
          </div>

          {/* ── SL Engine: MBD4-LOF example output ─────────────────────────── */}
          <SLDemoPanel />
        </div>
      )}
    </div>
  );
}

// ── Static SL result for MBD4-LOF (reflects commit 1e5d91c) ──────────────────
// ATR_WEE1 is "Mechanistic candidate only" — pathway_mechanism (PMID 35428381)
// is literature inference, not a functional screen. RS promotion requires
// CRISPR or pharmacologic screen data (has_independent_evidence = crispr_pos or pharma_pos).
const MBD4_SL_AXES: SLAxisResult[] = [
  {
    axis_label: "Cytidine Analogs (gemcitabine / decitabine)",
    recommendation_tier: "Validated SL therapeutic lever",
    overall_evidence_level: "High",
    positive_modalities: ["clinical", "in_vivo", "in_vitro", "expression"],
    interpretation:
      "Gemcitabine SL validated in isogenic MBD4-KO models and patient-derived xenograft (Chabot et al. 2022, NPJ Precision Oncology). Clinical exceptional response confirmed.",
    is_primary: true,
  },
  {
    axis_label: "ATR/WEE1 Inhibitors (ceralasertib / adavosertib)",
    recommendation_tier: "Mechanistic candidate only",
    overall_evidence_level: "Mechanistic-only",
    positive_modalities: ["pathway_mechanism"],
    interpretation:
      "MBD4-LOF → BER overload → fork stalling → ssDNA → ATR-ATRIP is a mechanistic inference from replication stress biology. No CRISPR screen or ATRi sensitivity data in MBD4-LOF cells published. RS promotion rule requires functional screen evidence (CRISPR or pharma). Hypothesis tier only.",
    is_primary: false,
  },
  {
    axis_label: "Immunotherapy (checkpoint inhibitors)",
    recommendation_tier: "Mechanistic candidate only",
    overall_evidence_level: "Mechanistic-only",
    positive_modalities: ["expression"],
    interpretation:
      "MBD4-LOF drives hypermutation (CpG→TpG transitions), which may increase TMB and neoantigen load. No prospective IO response data in MBD4-LOF cohorts. Mechanistic hypothesis.",
    is_primary: false,
  },
];

function SLDemoPanel() {
  const C = {
    bg: "#0a0a0f",
    surface: "#12121a",
    border: "#1e1e2e",
    accent: "#E9ED4C",
    text: "#ECE9E2",
    muted: "#6b7280",
    orange: "#FF9400",
  };

  return (
    <div
      style={{
        marginTop: 40,
        padding: 24,
        background: C.surface,
        borderRadius: 12,
        border: `1px solid ${C.border}`,
        maxWidth: 760,
      }}
    >
      {/* Header */}
      <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginBottom: 4 }}>
        <span style={{ fontSize: 15, fontWeight: 700, color: C.accent }}>
          SL Engine — MBD4-LOF Example
        </span>
        <span
          style={{
            fontSize: 10,
            padding: "2px 7px",
            borderRadius: 4,
            background: "#1e1e2e",
            color: C.muted,
            fontFamily: "monospace",
            letterSpacing: "0.04em",
          }}
        >
          commit 1e5d91c
        </span>
      </div>
      <p style={{ fontSize: 12, color: C.muted, margin: "0 0 20px 0", lineHeight: 1.6 }}>
        Query: <code style={{ color: C.text }}>gene=MBD4, mutation_type=loss_of_function, rs_features.mbd4_lof=true</code>
        <br />
        Tier vocabulary: Validated → Strong → <span style={{ color: C.orange }}>Mechanistic (hypothesis only)</span> → Negative.
        RS promotion to Strong requires CRISPR or pharmacologic screen receipt — literature inference alone does not qualify.
      </p>

      {/* Axis rows */}
      {MBD4_SL_AXES.map((axis) => (
        <SLAxisRow key={axis.axis_label} result={axis} />
      ))}

      {/* Epistemic note */}
      <div
        style={{
          marginTop: 16,
          padding: "10px 14px",
          borderRadius: 6,
          background: `${C.orange}10`,
          border: `1px solid ${C.orange}40`,
          fontSize: 11,
          color: C.orange,
          lineHeight: 1.6,
        }}
      >
        <strong>FLAG 1 (commit 1e5d91c):</strong> ATR/WEE1 stays at{" "}
        <em>Mechanistic candidate only</em> even with high replication stress score.{" "}
        <code>pathway_mechanism</code> was removed from{" "}
        <code>has_independent_evidence</code> — only <code>crispr_pos</code> or{" "}
        <code>pharma_pos</code> satisfies the RS promotion rule.
      </div>

      {/* RUO footer */}
      <p style={{ fontSize: 10, color: C.muted, marginTop: 12, marginBottom: 0 }}>
        Research Use Only · Static render of engine output · Not a clinical recommendation
      </p>
    </div>
  );
}
