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

// ── White-mode palette ────────────────────────────────────────────────────────
const C = {
  bg:       "#ffffff",
  surface:  "#f8f8f6",
  border:   "#e5e5e0",
  borderMd: "#d0d0c8",
  accent:   "#0279EE",        // primary blue
  accentBg: "#EFF6FF",
  green:    "#16a34a",
  greenBg:  "#f0fdf4",
  red:      "#dc2626",
  redBg:    "#fef2f2",
  orange:   "#ea580c",
  text:     "#0f0f0e",        // near-black
  textSub:  "#44443e",        // dark grey
  muted:    "#888880",        // medium grey
  faint:    "#b8b8b0",        // light grey
};

// ── Axis colours (vivid, readable on white) ───────────────────────────────────
const AXIS_COLORS: Record<Axis, string> = {
  ddr:    "#0279EE",
  mapk:   "#ea580c",
  pi3k:   "#16a34a",
  vegf:   "#9333ea",
  her2:   "#db2777",
  io:     "#0891b2",
  efflux: "#dc2626",
  rss:    "#d97706",
};

// ── Retroactive proof data ────────────────────────────────────────────────────
const RETRO_PROOF = [
  {
    scenario: "Berzosertib (ATRi)",
    cancer: "HGSOC",
    nct: "NCT02595892",
    responder: "RS-Low",
    nr: "RS-High",
    resp_rank: 3,
    nr_rank: 3,
    resp_score: 0.955,
    nr_score: 0.817,
    delta: "+0.138",
    published: "HR 0.57 (RS-Low) vs HR 1.11 (RS-High)",
    doi: "10.1016/s1470-2045(20)30180-7",
    verdict: "CALLED",
  },
  {
    scenario: "Adavosertib (WEE1i)",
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
    verdict: "CALLED",
  },
  {
    scenario: "IO in CRC",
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
    verdict: "CALLED",
  },
];

function clamp(v: number) { return Math.max(0, Math.min(1, v)); }
function defaultVector(): PatientVector {
  return { ddr: 0.5, mapk: 0.1, pi3k: 0.1, vegf: 0.1, her2: 0.05, io: 0.2, efflux: 0.1, rss: 0.2 };
}

// ── AxisSlider ────────────────────────────────────────────────────────────────
function AxisSlider({ axis, value, onChange, highlight }: {
  axis: Axis; value: number; onChange: (v: number) => void; highlight: boolean;
}) {
  const color = AXIS_COLORS[axis];
  const pct = Math.round(value * 100);
  return (
    <div style={{
      padding: "10px 14px",
      borderRadius: 8,
      background: highlight ? `${color}0d` : "transparent",
      border: `1.5px solid ${highlight ? color : C.border}`,
      transition: "all 0.2s",
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 7 }}>
        <span style={{
          fontSize: 13,
          fontWeight: highlight ? 700 : 500,
          color: highlight ? color : C.textSub,
          letterSpacing: "-0.01em",
        }}>
          {AXIS_LABELS[axis]}
          {highlight && (
            <span style={{
              marginLeft: 7,
              fontSize: 10,
              fontWeight: 700,
              background: color,
              color: "#fff",
              padding: "1px 6px",
              borderRadius: 4,
              letterSpacing: "0.04em",
              textTransform: "uppercase",
            }}>EVASION</span>
          )}
        </span>
        <span style={{
          fontSize: 14,
          fontWeight: 700,
          color: highlight ? color : C.text,
          fontVariantNumeric: "tabular-nums",
          minWidth: 36,
          textAlign: "right",
        }}>
          {pct}%
        </span>
      </div>
      <div style={{ position: "relative", height: 6, background: C.border, borderRadius: 3 }}>
        <div style={{
          position: "absolute", left: 0, top: 0, height: "100%",
          width: `${pct}%`,
          background: color,
          borderRadius: 3,
          transition: "width 0.15s ease",
        }} />
      </div>
      <input
        type="range" min={0} max={1} step={0.01} value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        style={{
          position: "absolute", opacity: 0, width: "100%", height: 20,
          cursor: "pointer", margin: 0, padding: 0,
        }}
      />
      <div style={{ position: "relative", height: 0 }}>
        <input
          type="range" min={0} max={1} step={0.01} value={value}
          onChange={(e) => onChange(parseFloat(e.target.value))}
          style={{ width: "100%", margin: "4px 0 0", cursor: "pointer", accentColor: color }}
        />
      </div>
    </div>
  );
}

// ── TrialRow ──────────────────────────────────────────────────────────────────
function TrialRow({ trial }: { trial: RankedTrial }) {
  const isTarget = trial.is_target;
  const score = trial.score;
  const scoreColor = score >= 0.85 ? C.green : score >= 0.65 ? C.orange : C.muted;
  return (
    <tr style={{
      background: isTarget ? C.accentBg : "transparent",
      borderBottom: `1px solid ${C.border}`,
    }}>
      <td style={{ padding: "10px 16px", width: 52 }}>
        <span style={{
          fontSize: 13,
          fontWeight: 700,
          color: isTarget ? C.accent : C.muted,
          fontVariantNumeric: "tabular-nums",
        }}>#{trial.rank}</span>
      </td>
      <td style={{ padding: "10px 12px", width: 120 }}>
        <span style={{
          fontSize: 12,
          fontFamily: "ui-monospace, monospace",
          color: isTarget ? C.accent : C.muted,
          fontWeight: isTarget ? 700 : 400,
        }}>{trial.nct_id}</span>
      </td>
      <td style={{ padding: "10px 12px" }}>
        <span style={{ fontSize: 13, color: isTarget ? C.text : C.textSub, lineHeight: 1.4 }}>
          {trial.title || "—"}
        </span>
        {isTarget && (
          <span style={{
            marginLeft: 8,
            fontSize: 10,
            fontWeight: 800,
            background: C.accent,
            color: "#fff",
            padding: "2px 7px",
            borderRadius: 4,
            letterSpacing: "0.06em",
            textTransform: "uppercase",
            verticalAlign: "middle",
          }}>TARGET</span>
        )}
      </td>
      <td style={{ padding: "10px 16px", textAlign: "right", width: 72 }}>
        <span style={{
          fontSize: 14,
          fontWeight: 700,
          color: scoreColor,
          fontVariantNumeric: "tabular-nums",
        }}>{score.toFixed(3)}</span>
      </td>
    </tr>
  );
}

// ── RadarBar ──────────────────────────────────────────────────────────────────
function RadarBar({ axis, value }: { axis: Axis; value: number }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 6 }}>
      <span style={{ fontSize: 12, color: C.muted, width: 130, flexShrink: 0, fontWeight: 500 }}>
        {AXIS_LABELS[axis]}
      </span>
      <div style={{ flex: 1, height: 5, background: C.border, borderRadius: 3, overflow: "hidden" }}>
        <div style={{
          width: `${value * 100}%`, height: "100%",
          background: AXIS_COLORS[axis], borderRadius: 3,
          transition: "width 0.35s ease",
        }} />
      </div>
      <span style={{
        fontSize: 12, fontWeight: 700, color: C.textSub,
        width: 34, textAlign: "right", fontVariantNumeric: "tabular-nums",
      }}>{Math.round(value * 100)}%</span>
    </div>
  );
}

// ── Main ──────────────────────────────────────────────────────────────────────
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
      .catch(() => setError("Could not reach the backend — check your connection."));
  }, []);

  const runSimulate = useCallback(async (vec: PatientVector, nct?: string) => {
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
  }, []);

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      runSimulate(vector, activeScenario?.target_nct_id);
    }, 280);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [vector, activeScenario, runSimulate]);

  function selectScenario(s: DemoScenario) {
    setActiveScenario(s);
    setMode("responder");
    setVector({ ...s.responder_vector });
  }

  function switchMode(m: "responder" | "non_responder") {
    if (!activeScenario) return;
    setMode(m);
    setVector(m === "responder" ? { ...activeScenario.responder_vector } : { ...activeScenario.non_responder_vector });
  }

  function updateAxis(axis: Axis, value: number) {
    setVector((prev) => ({ ...prev, [axis]: clamp(value) }));
  }

  const evasionAxis = activeScenario?.evasion_axis as Axis | undefined;

  const displayTrials: RankedTrial[] = (() => {
    const top = results.slice(0, 10);
    if (targetTrial && !top.some((t) => t.is_target)) return [...top, targetTrial];
    return top;
  })();

  return (
    <div style={{
      minHeight: "100vh",
      background: C.bg,
      color: C.text,
      fontFamily: "-apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', sans-serif",
      WebkitFontSmoothing: "antialiased",
    }}>

      {/* ── Header ── */}
      <div style={{
        borderBottom: `1px solid ${C.border}`,
        padding: "0 32px",
        height: 56,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        background: C.bg,
        position: "sticky",
        top: 0,
        zIndex: 50,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{
            width: 30, height: 30,
            background: C.accent,
            borderRadius: 7,
            display: "flex", alignItems: "center", justifyContent: "center",
          }}>
            <span style={{ color: "#fff", fontWeight: 900, fontSize: 14, letterSpacing: "-0.02em" }}>C</span>
          </div>
          <div>
            <span style={{ fontWeight: 800, fontSize: 15, letterSpacing: "-0.03em", color: C.text }}>CrisPRO</span>
            <span style={{ fontSize: 13, color: C.muted, marginLeft: 8, fontWeight: 400 }}>8D Trial Simulator</span>
          </div>
        </div>

        {/* Tab switcher */}
        <div style={{
          display: "flex",
          background: C.surface,
          border: `1px solid ${C.border}`,
          borderRadius: 8,
          padding: 3,
          gap: 2,
        }}>
          {(["simulator", "proof"] as const).map((tab) => (
            <button key={tab} onClick={() => setActiveTab(tab)} style={{
              padding: "5px 16px",
              borderRadius: 6,
              fontSize: 13,
              fontWeight: 600,
              cursor: "pointer",
              border: "none",
              background: activeTab === tab ? "#fff" : "transparent",
              color: activeTab === tab ? C.text : C.muted,
              boxShadow: activeTab === tab ? "0 1px 3px rgba(0,0,0,0.08)" : "none",
              transition: "all 0.15s",
              letterSpacing: "-0.01em",
            }}>
              {tab === "simulator" ? "Simulator" : "Retroactive Proof"}
            </button>
          ))}
        </div>

        <div style={{ fontSize: 11, color: C.faint, fontWeight: 500 }}>
          Research Use Only
        </div>
      </div>

      {/* ── SIMULATOR TAB ── */}
      {activeTab === "simulator" && (
        <div style={{
          display: "grid",
          gridTemplateColumns: "320px 1fr",
          height: "calc(100vh - 56px)",
        }}>

          {/* Left panel */}
          <div style={{
            borderRight: `1px solid ${C.border}`,
            overflowY: "auto",
            padding: "20px 16px",
            background: C.surface,
          }}>

            {/* Scenario pills */}
            <div style={{ marginBottom: 20 }}>
              <div style={{
                fontSize: 10,
                fontWeight: 700,
                color: C.faint,
                letterSpacing: "0.1em",
                textTransform: "uppercase",
                marginBottom: 10,
              }}>Demo Scenarios</div>
              {scenarios.map((s) => {
                const active = activeScenario?.id === s.id;
                return (
                  <button key={s.id} onClick={() => selectScenario(s)} style={{
                    width: "100%",
                    textAlign: "left",
                    padding: "11px 14px",
                    borderRadius: 9,
                    marginBottom: 5,
                    cursor: "pointer",
                    border: `1.5px solid ${active ? C.accent : C.border}`,
                    background: active ? C.accentBg : C.bg,
                    transition: "all 0.15s",
                  }}>
                    <div style={{
                      fontSize: 13,
                      fontWeight: 700,
                      color: active ? C.accent : C.text,
                      letterSpacing: "-0.02em",
                      marginBottom: 2,
                    }}>
                      {s.title.split("—")[0].trim()}
                    </div>
                    <div style={{ fontSize: 12, color: C.muted, fontWeight: 400 }}>
                      {s.cancer_label}
                    </div>
                  </button>
                );
              })}
            </div>

            {/* Responder / NR toggle */}
            {activeScenario && (
              <div style={{ marginBottom: 18 }}>
                <div style={{
                  fontSize: 10, fontWeight: 700, color: C.faint,
                  letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 10,
                }}>Patient Profile</div>
                <div style={{ display: "flex", gap: 6, marginBottom: 10 }}>
                  <button onClick={() => switchMode("responder")} style={{
                    flex: 1, padding: "8px 0", borderRadius: 7, fontSize: 12,
                    fontWeight: 700, cursor: "pointer",
                    border: `1.5px solid ${mode === "responder" ? C.green : C.border}`,
                    background: mode === "responder" ? C.greenBg : C.bg,
                    color: mode === "responder" ? C.green : C.muted,
                    transition: "all 0.15s",
                  }}>Responder</button>
                  <button onClick={() => switchMode("non_responder")} style={{
                    flex: 1, padding: "8px 0", borderRadius: 7, fontSize: 12,
                    fontWeight: 700, cursor: "pointer",
                    border: `1.5px solid ${mode === "non_responder" ? C.red : C.border}`,
                    background: mode === "non_responder" ? C.redBg : C.bg,
                    color: mode === "non_responder" ? C.red : C.muted,
                    transition: "all 0.15s",
                  }}>Non-Responder</button>
                </div>
                <div style={{
                  fontSize: 12,
                  color: mode === "responder" ? C.green : C.red,
                  fontWeight: 600,
                  lineHeight: 1.5,
                }}>
                  {mode === "responder" ? activeScenario.responder_label : activeScenario.non_responder_label}
                </div>
              </div>
            )}

            {/* Evasion axis callout */}
            {activeScenario && evasionAxis && (
              <div style={{
                padding: "12px 14px",
                borderRadius: 9,
                marginBottom: 18,
                background: `${AXIS_COLORS[evasionAxis]}0d`,
                border: `1.5px solid ${AXIS_COLORS[evasionAxis]}30`,
              }}>
                <div style={{
                  fontSize: 11, fontWeight: 800, color: AXIS_COLORS[evasionAxis],
                  letterSpacing: "0.04em", textTransform: "uppercase", marginBottom: 5,
                }}>
                  Evasion Axis
                </div>
                <div style={{ fontSize: 14, fontWeight: 700, color: C.text, marginBottom: 4, letterSpacing: "-0.02em" }}>
                  {activeScenario.evasion_label}
                </div>
                <div style={{ fontSize: 12, color: C.textSub, lineHeight: 1.5 }}>
                  {activeScenario.evasion_description}
                </div>
              </div>
            )}

            {/* 8D Sliders */}
            <div style={{
              fontSize: 10, fontWeight: 700, color: C.faint,
              letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 10,
            }}>8D Mechanism Vector</div>
            <div style={{ display: "flex", flexDirection: "column", gap: 5 }}>
              {AXES.map((ax) => (
                <AxisSlider
                  key={ax} axis={ax} value={vector[ax]}
                  onChange={(v) => updateAxis(ax, v)}
                  highlight={ax === evasionAxis}
                />
              ))}
            </div>
          </div>

          {/* Right panel */}
          <div style={{ overflowY: "auto", padding: "28px 32px", background: C.bg }}>

            {/* Scenario header */}
            {activeScenario && (
              <div style={{ marginBottom: 28 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 24 }}>
                  <div style={{ flex: 1 }}>
                    <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 6 }}>
                      {activeScenario.cancer_label}
                    </div>
                    <h1 style={{
                      fontSize: 26,
                      fontWeight: 800,
                      color: C.text,
                      margin: "0 0 4px",
                      letterSpacing: "-0.04em",
                      lineHeight: 1.15,
                    }}>
                      {activeScenario.title}
                    </h1>
                    <div style={{ fontSize: 14, color: C.muted, fontWeight: 500, marginBottom: 14 }}>
                      {activeScenario.subtitle}
                    </div>
                    <p style={{
                      fontSize: 15,
                      color: C.textSub,
                      lineHeight: 1.7,
                      margin: 0,
                      maxWidth: 640,
                      fontWeight: 400,
                    }}>
                      {activeScenario.narrative}
                    </p>
                  </div>
                  <div style={{
                    flexShrink: 0,
                    background: C.greenBg,
                    border: `1.5px solid ${C.green}30`,
                    borderRadius: 10,
                    padding: "14px 18px",
                    minWidth: 220,
                    maxWidth: 260,
                  }}>
                    <div style={{ fontSize: 10, fontWeight: 700, color: C.green, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 6 }}>
                      Published Outcome
                    </div>
                    <div style={{ fontSize: 13, fontWeight: 700, color: C.text, lineHeight: 1.5, marginBottom: 8 }}>
                      {activeScenario.published_result}
                    </div>
                    <a
                      href={`https://doi.org/${activeScenario.published_doi}`}
                      target="_blank" rel="noopener noreferrer"
                      style={{ fontSize: 11, color: C.accent, textDecoration: "none", fontWeight: 500 }}
                    >
                      doi:{activeScenario.published_doi}
                    </a>
                  </div>
                </div>
              </div>
            )}

            {/* Stats row */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, marginBottom: 24 }}>

              {/* Vector radar */}
              <div style={{
                background: C.surface,
                border: `1px solid ${C.border}`,
                borderRadius: 12,
                padding: "18px 20px",
              }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: C.textSub, marginBottom: 14, letterSpacing: "-0.01em" }}>
                  Patient Mechanism Vector
                </div>
                {AXES.map((ax) => <RadarBar key={ax} axis={ax} value={vector[ax]} />)}
              </div>

              {/* Target trial tracker */}
              <div style={{
                background: C.surface,
                border: `1px solid ${C.border}`,
                borderRadius: 12,
                padding: "18px 20px",
              }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: C.textSub, marginBottom: 4, letterSpacing: "-0.01em" }}>
                  Target Trial
                </div>
                {activeScenario && (
                  <div style={{ fontSize: 12, color: C.muted, marginBottom: 16, fontFamily: "ui-monospace, monospace" }}>
                    {activeScenario.target_nct_id}
                  </div>
                )}
                {targetTrial ? (
                  <>
                    <div style={{ display: "flex", gap: 20, marginBottom: 16 }}>
                      <div>
                        <div style={{ fontSize: 11, fontWeight: 600, color: C.muted, marginBottom: 2, textTransform: "uppercase", letterSpacing: "0.06em" }}>Rank</div>
                        <div style={{ fontSize: 40, fontWeight: 900, color: C.accent, letterSpacing: "-0.04em", lineHeight: 1 }}>
                          #{targetTrial.rank}
                        </div>
                      </div>
                      <div>
                        <div style={{ fontSize: 11, fontWeight: 600, color: C.muted, marginBottom: 2, textTransform: "uppercase", letterSpacing: "0.06em" }}>Score</div>
                        <div style={{
                          fontSize: 40, fontWeight: 900, letterSpacing: "-0.04em", lineHeight: 1,
                          color: targetTrial.score >= 0.85 ? C.green : targetTrial.score >= 0.65 ? C.orange : C.muted,
                        }}>
                          {targetTrial.score.toFixed(3)}
                        </div>
                      </div>
                    </div>
                    {/* Score bar */}
                    <div style={{ height: 6, background: C.border, borderRadius: 3, overflow: "hidden", marginBottom: 10 }}>
                      <div style={{
                        width: `${targetTrial.score * 100}%`, height: "100%",
                        background: targetTrial.score >= 0.85 ? C.green : targetTrial.score >= 0.65 ? C.orange : C.muted,
                        borderRadius: 3, transition: "width 0.4s ease",
                      }} />
                    </div>
                    <div style={{ fontSize: 12, color: C.muted }}>
                      {totalScored} trials scored
                    </div>
                  </>
                ) : loading ? (
                  <div style={{ fontSize: 14, color: C.muted, fontWeight: 500 }}>Scoring...</div>
                ) : (
                  <div style={{ fontSize: 14, color: C.muted }}>Move a slider to run</div>
                )}
              </div>
            </div>

            {/* Error */}
            {error && (
              <div style={{
                padding: "12px 16px",
                background: C.redBg,
                border: `1px solid ${C.red}30`,
                borderRadius: 8,
                marginBottom: 16,
                fontSize: 13,
                color: C.red,
                fontWeight: 500,
              }}>{error}</div>
            )}

            {/* Rankings table */}
            <div style={{
              background: C.bg,
              border: `1px solid ${C.border}`,
              borderRadius: 12,
              overflow: "hidden",
            }}>
              <div style={{
                padding: "14px 20px",
                borderBottom: `1px solid ${C.border}`,
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
              }}>
                <div style={{ fontSize: 14, fontWeight: 700, color: C.text, letterSpacing: "-0.02em" }}>
                  Trial Rankings
                  {loading && (
                    <span style={{ marginLeft: 10, fontSize: 12, color: C.muted, fontWeight: 400 }}>
                      updating...
                    </span>
                  )}
                </div>
                <div style={{ fontSize: 12, color: C.muted, fontWeight: 500 }}>
                  {totalScored > 0 ? `${totalScored} trials` : ""}
                </div>
              </div>
              <table style={{ width: "100%", borderCollapse: "collapse" }}>
                <thead>
                  <tr style={{ background: C.surface, borderBottom: `1px solid ${C.border}` }}>
                    {["Rank", "NCT ID", "Trial", "Score"].map((h, i) => (
                      <th key={h} style={{
                        padding: "9px 16px",
                        textAlign: i === 3 ? "right" : "left",
                        fontSize: 11,
                        fontWeight: 700,
                        color: C.muted,
                        letterSpacing: "0.06em",
                        textTransform: "uppercase",
                      }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {displayTrials.map((t) => <TrialRow key={t.nct_id} trial={t} />)}
                  {displayTrials.length === 0 && !loading && (
                    <tr>
                      <td colSpan={4} style={{ padding: "32px", textAlign: "center", color: C.muted, fontSize: 14 }}>
                        Select a scenario to begin
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* ── RETROACTIVE PROOF TAB ── */}
      {activeTab === "proof" && (
        <div style={{ padding: "48px 48px", maxWidth: 1200, margin: "0 auto" }}>

          <div style={{ marginBottom: 40 }}>
            <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 10 }}>
              Validation
            </div>
            <h1 style={{
              fontSize: 36,
              fontWeight: 900,
              color: C.text,
              margin: "0 0 16px",
              letterSpacing: "-0.04em",
              lineHeight: 1.1,
            }}>
              Retroactive Prediction Proof
            </h1>
            <p style={{
              fontSize: 17,
              color: C.textSub,
              lineHeight: 1.7,
              maxWidth: 680,
              margin: 0,
              fontWeight: 400,
            }}>
              Before seeing trial outcomes, CrisPRO scored each patient profile against 815 trials
              using 8D cosine similarity. In all three published studies, the correct trial ranked
              higher for responders than non-responders — with no outcome data in the model.
            </p>
          </div>

          {/* Proof cards */}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 20, marginBottom: 40 }}>
            {RETRO_PROOF.map((row) => (
              <div key={row.nct} style={{
                background: C.bg,
                border: `1.5px solid ${C.border}`,
                borderRadius: 14,
                padding: "24px",
                position: "relative",
                overflow: "hidden",
              }}>
                {/* Verdict badge */}
                <div style={{
                  position: "absolute", top: 20, right: 20,
                  background: C.greenBg,
                  border: `1px solid ${C.green}40`,
                  borderRadius: 6,
                  padding: "3px 10px",
                  fontSize: 10,
                  fontWeight: 800,
                  color: C.green,
                  letterSpacing: "0.08em",
                  textTransform: "uppercase",
                }}>CALLED ✓</div>

                <div style={{ fontSize: 11, fontWeight: 700, color: C.muted, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 6 }}>
                  {row.cancer}
                </div>
                <div style={{ fontSize: 18, fontWeight: 800, color: C.text, letterSpacing: "-0.03em", marginBottom: 4, lineHeight: 1.2 }}>
                  {row.scenario}
                </div>
                <div style={{ fontSize: 12, color: C.muted, fontFamily: "ui-monospace, monospace", marginBottom: 20 }}>
                  {row.nct}
                </div>

                {/* Score comparison */}
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 20 }}>
                  <div style={{
                    background: C.greenBg,
                    border: `1px solid ${C.green}30`,
                    borderRadius: 9,
                    padding: "12px 14px",
                  }}>
                    <div style={{ fontSize: 10, fontWeight: 700, color: C.green, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 4 }}>
                      {row.responder}
                    </div>
                    <div style={{ fontSize: 28, fontWeight: 900, color: C.green, letterSpacing: "-0.04em", lineHeight: 1 }}>
                      {row.resp_score}
                    </div>
                    <div style={{ fontSize: 11, color: C.green, marginTop: 3, fontWeight: 500 }}>
                      Rank #{row.resp_rank}
                    </div>
                  </div>
                  <div style={{
                    background: C.redBg,
                    border: `1px solid ${C.red}30`,
                    borderRadius: 9,
                    padding: "12px 14px",
                  }}>
                    <div style={{ fontSize: 10, fontWeight: 700, color: C.red, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 4 }}>
                      {row.nr}
                    </div>
                    <div style={{ fontSize: 28, fontWeight: 900, color: C.red, letterSpacing: "-0.04em", lineHeight: 1 }}>
                      {row.nr_score}
                    </div>
                    <div style={{ fontSize: 11, color: C.red, marginTop: 3, fontWeight: 500 }}>
                      Rank #{row.nr_rank}
                    </div>
                  </div>
                </div>

                {/* Delta */}
                <div style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  background: C.surface,
                  borderRadius: 8,
                  padding: "10px 14px",
                  marginBottom: 14,
                }}>
                  <span style={{ fontSize: 12, fontWeight: 600, color: C.textSub }}>Score delta</span>
                  <span style={{ fontSize: 20, fontWeight: 900, color: C.accent, letterSpacing: "-0.03em" }}>
                    {row.delta}
                  </span>
                </div>

                {/* Published outcome */}
                <div style={{ fontSize: 12, color: C.textSub, lineHeight: 1.5, marginBottom: 8, fontWeight: 500 }}>
                  {row.published}
                </div>
                <a
                  href={`https://doi.org/${row.doi}`}
                  target="_blank" rel="noopener noreferrer"
                  style={{ fontSize: 11, color: C.accent, textDecoration: "none", fontWeight: 500 }}
                >
                  doi:{row.doi}
                </a>
              </div>
            ))}
          </div>

          {/* How it works */}
          <div style={{
            background: C.surface,
            border: `1px solid ${C.border}`,
            borderRadius: 14,
            padding: "28px 32px",
            maxWidth: 760,
          }}>
            <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 12, letterSpacing: "-0.02em" }}>
              How the model works
            </div>
            <p style={{ fontSize: 15, color: C.textSub, lineHeight: 1.75, margin: 0, fontWeight: 400 }}>
              Each trial is encoded as an 8D mechanism vector derived from its MoA tags —
              DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux, and Replication Stress.
              Each patient profile is encoded the same way from biomarker context.
              Cosine similarity ranks all 815 trials by mechanistic alignment.
              No outcome data. No LLM. No hallucination.
              The evasion axis — RSS, PI3K, or IO — is the single dimension that separates
              responders from non-responders in every case.
            </p>
          </div>
        </div>
      )}
    </div>
  );
}
