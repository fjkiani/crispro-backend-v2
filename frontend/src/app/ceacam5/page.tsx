"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import {
  type Asset,
  type GateSimulateResponse,
  type Comparator,
  type BremusScenario,
  ASSET_LABELS,
  ASSET_DESCRIPTIONS,
  ASSAY_MARKERS,
  LIQUID_BIOPSY_FALLBACK,
  gateSimulate,
  getComparators,
  getCeacam5Scenarios,
} from "@/lib/ceacam5-api";

// ── Palette (Phylo) ───────────────────────────────────────────────────────────
const C = {
  bg:        "#ffffff",
  surface:   "#f8f8f6",
  border:    "#e5e5e0",
  borderMd:  "#d0d0c8",
  accent:    "#0279EE",
  accentBg:  "#EFF6FF",
  green:     "#16a34a",
  greenBg:   "#f0fdf4",
  red:       "#dc2626",
  redBg:     "#fef2f2",
  amber:     "#d97706",
  amberBg:   "#fffbeb",
  orange:    "#ea580c",
  purple:    "#9333ea",
  text:      "#0f0f0e",
  textSub:   "#44443e",
  muted:     "#888880",
  faint:     "#b8b8b0",
  yellow:    "#E9ED4C",
};

const VALIDITY_COLOR: Record<string, string> = {
  UNPROVEN:           C.accent,
  PROVISIONAL:        C.amber,
  PARTIAL:            C.orange,
  FALSIFIED:          C.red,
  FALSIFIED_PARTIAL:  C.red,
  FALSIFIED_MSS:      C.red,
};

function validityColor(v: string): string {
  for (const [k, col] of Object.entries(VALIDITY_COLOR)) {
    if (v.startsWith(k)) return col;
  }
  return C.muted;
}

// ── Shared sub-components ─────────────────────────────────────────────────────

function ClaimBadge({ type }: { type: string }) {
  const isSourced = type.startsWith("SOURCED");
  const isComputed = type.startsWith("COMPUTED");
  const isOA = type.startsWith("OPEN ASSUMPTION") || type.startsWith("OA-");
  const isInferred = type.startsWith("INFERRED");
  const bg = isSourced ? C.greenBg : isComputed ? C.accentBg : isOA ? C.amberBg : C.surface;
  const color = isSourced ? C.green : isComputed ? C.accent : isOA ? C.amber : C.muted;
  const label = isSourced ? "SOURCED" : isComputed ? "COMPUTED" : isOA ? "OPEN ASSUMPTION" : isInferred ? "INFERRED" : "—";
  return (
    <span style={{
      fontSize: 9, fontWeight: 800, letterSpacing: "0.06em",
      background: bg, color, padding: "2px 6px", borderRadius: 4,
      textTransform: "uppercase", border: `1px solid ${color}30`,
    }}>{label}</span>
  );
}

function SectionLabel({ children }: { children: React.ReactNode }) {
  return (
    <div style={{
      fontSize: 10, fontWeight: 700, color: C.faint,
      letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 10,
    }}>{children}</div>
  );
}

// ── Slider ────────────────────────────────────────────────────────────────────
function GateSlider({
  label, value, onChange, min = 0, max = 1, step = 0.01,
  tickMarks, formatValue, color = C.accent,
}: {
  label: string; value: number; onChange: (v: number) => void;
  min?: number; max?: number; step?: number;
  tickMarks?: { value: number; label: string }[];
  formatValue?: (v: number) => string;
  color?: string;
}) {
  const pct = ((value - min) / (max - min)) * 100;
  const display = formatValue ? formatValue(value) : `${Math.round(value * 100)}%`;
  return (
    <div style={{ marginBottom: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: C.textSub }}>{label}</span>
        <span style={{ fontSize: 14, fontWeight: 800, color, fontVariantNumeric: "tabular-nums" }}>{display}</span>
      </div>
      <div style={{ position: "relative", height: 6, background: C.border, borderRadius: 3, marginBottom: 4 }}>
        <div style={{
          position: "absolute", left: 0, top: 0, height: "100%",
          width: `${pct}%`, background: color, borderRadius: 3, transition: "width 0.12s ease",
        }} />
        {tickMarks?.map((t) => {
          const tPct = ((t.value - min) / (max - min)) * 100;
          return (
            <div key={t.value} style={{
              position: "absolute", left: `${tPct}%`, top: -3,
              width: 2, height: 12, background: C.borderMd, borderRadius: 1,
              transform: "translateX(-50%)",
            }} />
          );
        })}
      </div>
      <input
        type="range" min={min} max={max} step={step} value={value}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        style={{ width: "100%", margin: "2px 0 0", cursor: "pointer", accentColor: color }}
      />
      {tickMarks && (
        <div style={{ display: "flex", justifyContent: "space-between", marginTop: 2 }}>
          {tickMarks.map((t) => (
            <span key={t.value} style={{ fontSize: 10, color: C.faint, fontWeight: 500 }}>{t.label}</span>
          ))}
        </div>
      )}
    </div>
  );
}

// ── Toggle ────────────────────────────────────────────────────────────────────
function Toggle({
  label, value, onChange, onLabel, offLabel, onColor, offColor,
}: {
  label: string; value: boolean; onChange: (v: boolean) => void;
  onLabel: string; offLabel: string; onColor?: string; offColor?: string;
}) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div style={{ fontSize: 13, fontWeight: 600, color: C.textSub, marginBottom: 6 }}>{label}</div>
      <div style={{ display: "flex", gap: 6 }}>
        <button onClick={() => onChange(false)} style={{
          flex: 1, padding: "8px 0", borderRadius: 7, fontSize: 12, fontWeight: 700,
          cursor: "pointer", border: `1.5px solid ${!value ? (offColor || C.green) : C.border}`,
          background: !value ? (offColor ? `${offColor}15` : C.greenBg) : C.bg,
          color: !value ? (offColor || C.green) : C.muted, transition: "all 0.15s",
        }}>{offLabel}</button>
        <button onClick={() => onChange(true)} style={{
          flex: 1, padding: "8px 0", borderRadius: 7, fontSize: 12, fontWeight: 700,
          cursor: "pointer", border: `1.5px solid ${value ? (onColor || C.red) : C.border}`,
          background: value ? (onColor ? `${onColor}15` : C.redBg) : C.bg,
          color: value ? (onColor || C.red) : C.muted, transition: "all 0.15s",
        }}>{onLabel}</button>
      </div>
    </div>
  );
}

// ── Metric card ───────────────────────────────────────────────────────────────
function MetricCard({
  label, value, sub, color, claimType, warning,
}: {
  label: string; value: string; sub?: string; color?: string;
  claimType?: string; warning?: string;
}) {
  return (
    <div style={{
      background: C.surface, border: `1px solid ${C.border}`,
      borderRadius: 12, padding: "16px 18px",
    }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: C.muted, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 6 }}>
        {label}
      </div>
      <div style={{ fontSize: 28, fontWeight: 900, color: color || C.text, letterSpacing: "-0.03em", lineHeight: 1, marginBottom: 4 }}>
        {value}
      </div>
      {sub && <div style={{ fontSize: 12, color: C.textSub, fontWeight: 500, marginBottom: 6 }}>{sub}</div>}
      {claimType && <ClaimBadge type={claimType} />}
      {warning && (
        <div style={{
          marginTop: 8, padding: "8px 10px", background: C.amberBg,
          border: `1px solid ${C.amber}30`, borderRadius: 6,
          fontSize: 11, color: C.amber, fontWeight: 600, lineHeight: 1.4,
        }}>{warning}</div>
      )}
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 1 — Gate Simulator
// ─────────────────────────────────────────────────────────────────────────────

function TabGateSimulator() {
  const [asset, setAsset] = useState<Asset>("SAR445877");
  const [ceacam5, setCeacam5] = useState(0.50);
  const [ioStr, setIoStr] = useState(0.0);
  const [liverMet, setLiverMet] = useState(false);
  const [antiCorr, setAntiCorr] = useState(false);
  const [result, setResult] = useState<GateSimulateResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [expandedConflict, setExpandedConflict] = useState(false);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const runSimulate = useCallback(async (
    a: Asset, c5: number, io: number, lm: boolean, ac: boolean
  ) => {
    setLoading(true);
    setError(null);
    try {
      const res = await gateSimulate({ asset: a, ceacam5_threshold: c5, io_stringency: io, liver_met: lm, anti_correlated: ac });
      setResult(res);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : "Simulation failed");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => runSimulate(asset, ceacam5, ioStr, liverMet, antiCorr), 250);
    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [asset, ceacam5, ioStr, liverMet, antiCorr, runSimulate]);

  const pool = result?.enrollment_pool;
  const poolColor = pool?.viability_color === "green" ? C.green : pool?.viability_color === "amber" ? C.amber : C.red;
  const orrLow = result ? Math.round(result.orr_projection.low * 100) : null;
  const orrHigh = result ? Math.round(result.orr_projection.high * 100) : null;

  return (
    <div style={{ display: "grid", gridTemplateColumns: "300px 1fr", height: "calc(100vh - 112px)" }}>

      {/* ── Left: Controls ── */}
      <div style={{
        borderRight: `1px solid ${C.border}`, overflowY: "auto",
        padding: "20px 16px", background: C.surface,
      }}>
        <SectionLabel>Asset</SectionLabel>
        <div style={{ display: "flex", flexDirection: "column", gap: 5, marginBottom: 20 }}>
          {(["SAR445877", "SAR445953", "tusamitamab", "STC-1010"] as Asset[]).map((a) => (
            <button key={a} onClick={() => setAsset(a)} style={{
              textAlign: "left", padding: "10px 12px", borderRadius: 8, cursor: "pointer",
              border: `1.5px solid ${asset === a ? C.accent : C.border}`,
              background: asset === a ? C.accentBg : C.bg, transition: "all 0.15s",
            }}>
              <div style={{ fontSize: 12, fontWeight: 700, color: asset === a ? C.accent : C.text, marginBottom: 2 }}>
                {ASSET_LABELS[a]}
                {a === "tusamitamab" && (
                  <span style={{
                    marginLeft: 6, fontSize: 9, fontWeight: 800, background: C.redBg,
                    color: C.red, padding: "1px 5px", borderRadius: 3, letterSpacing: "0.04em",
                  }}>EU HOLD</span>
                )}
              </div>
              <div style={{ fontSize: 11, color: C.muted, lineHeight: 1.4 }}>
                {ASSET_DESCRIPTIONS[a].split(".")[0]}.
              </div>
            </button>
          ))}
        </div>

        <SectionLabel>Gate Parameters</SectionLabel>

        <GateSlider
          label="CEACAM5 IHC Threshold"
          value={ceacam5}
          onChange={setCeacam5}
          color={C.accent}
          tickMarks={[
            { value: 0, label: "None" },
            { value: 0.5, label: "≥50%" },
            { value: 0.8, label: "≥80%" },
            { value: 1.0, label: "Max" },
          ]}
          formatValue={(v) => v === 0 ? "No gate" : `≥${Math.round(v * 100)}%`}
        />

        <GateSlider
          label="IO-Permissive Stringency"
          value={ioStr}
          onChange={setIoStr}
          color="#0891b2"
          tickMarks={[
            { value: 0, label: "None" },
            { value: 0.5, label: "Moderate" },
            { value: 1.0, label: "Strict" },
          ]}
          formatValue={(v) => {
            if (v === 0) return "No IO gate";
            if (v <= 0.33) return "Loose (Immunoscore)";
            if (v <= 0.66) return "Moderate (Immunoscore strict)";
            return "Strict (pTMB ≥28)";
          }}
        />

        <Toggle
          label="Liver Mets"
          value={liverMet}
          onChange={setLiverMet}
          offLabel="No liver mets"
          onLabel="Liver mets present"
          onColor={C.red}
          offColor={C.green}
        />

        <div style={{ marginBottom: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
            <span style={{ fontSize: 13, fontWeight: 600, color: C.textSub }}>Anti-Correlation</span>
            <span style={{
              fontSize: 9, fontWeight: 800, letterSpacing: "0.06em",
              background: C.amberBg, color: C.amber, padding: "2px 6px",
              borderRadius: 4, textTransform: "uppercase",
            }}>EXISTENTIAL KNOB</span>
          </div>
          <div style={{ fontSize: 11, color: C.muted, lineHeight: 1.5, marginBottom: 8 }}>
            If CEACAM5-high and IO-permissive are anti-correlated in CRC, the enrollment pool collapses.
            The $150K IHC study resolves this. [OA-26]
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <button onClick={() => setAntiCorr(false)} style={{
              flex: 1, padding: "8px 0", borderRadius: 7, fontSize: 12, fontWeight: 700,
              cursor: "pointer", border: `1.5px solid ${!antiCorr ? C.green : C.border}`,
              background: !antiCorr ? C.greenBg : C.bg, color: !antiCorr ? C.green : C.muted,
              transition: "all 0.15s",
            }}>Independent</button>
            <button onClick={() => setAntiCorr(true)} style={{
              flex: 1, padding: "8px 0", borderRadius: 7, fontSize: 12, fontWeight: 700,
              cursor: "pointer", border: `1.5px solid ${antiCorr ? C.red : C.border}`,
              background: antiCorr ? C.redBg : C.bg, color: antiCorr ? C.red : C.muted,
              transition: "all 0.15s",
            }}>Anti-Correlated</button>
          </div>
        </div>

        <div style={{
          marginTop: 16, padding: "10px 12px", background: C.surface,
          border: `1px solid ${C.border}`, borderRadius: 8,
          fontSize: 11, color: C.muted, lineHeight: 1.5,
        }}>
          <strong style={{ color: C.textSub }}>Research Use Only.</strong> All numbers from verified artifacts.
          Claim types labeled on every output. PATH A formula locked 2026-04-28.
        </div>
      </div>

      {/* ── Right: Live Output ── */}
      <div style={{ overflowY: "auto", padding: "24px 28px", background: C.bg }}>

        {/* Header */}
        <div style={{ marginBottom: 24 }}>
          <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 6 }}>
            MSS mCRC · Gate Simulator
          </div>
          <h2 style={{ fontSize: 24, fontWeight: 900, color: C.text, margin: "0 0 4px", letterSpacing: "-0.03em" }}>
            {ASSET_LABELS[asset]}
          </h2>
          <div style={{ fontSize: 14, color: C.muted, fontWeight: 400 }}>
            {ASSET_DESCRIPTIONS[asset]}
          </div>
        </div>

        {error && (
          <div style={{
            padding: "12px 16px", background: C.redBg, border: `1px solid ${C.red}30`,
            borderRadius: 8, marginBottom: 16, fontSize: 13, color: C.red, fontWeight: 500,
          }}>{error} — check backend connection</div>
        )}

        {/* Metric grid */}
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 14, marginBottom: 20 }}>
          <MetricCard
            label="Enrollment Pool"
            value={pool ? `${pool.n_per_year.toLocaleString()}/yr` : "—"}
            sub={pool?.viability}
            color={pool ? poolColor : C.muted}
            claimType={pool?.claim_type}
            warning={pool?.viability === "FATAL — trial not launchable at this gate" ? "Pool too small for Phase 2" : undefined}
          />
          <MetricCard
            label="Projected ORR"
            value={orrLow !== null ? `${orrLow}–${orrHigh}%` : "—"}
            sub={result?.orr_projection.label}
            color={orrHigh !== null && orrHigh >= 35 ? C.green : orrHigh !== null && orrHigh >= 15 ? C.amber : C.muted}
            claimType={result?.orr_projection.claim_type}
          />
          <MetricCard
            label="Cost / Responder"
            value={result?.cost_per_responder.low ? `$${Math.round(result.cost_per_responder.low / 1000)}K–$${Math.round((result.cost_per_responder.high || 0) / 1000)}K` : "—"}
            sub="Phase 2 economics"
            color={C.textSub}
            claimType={result?.cost_per_responder.claim_type}
          />
        </div>

        {/* Fit score + archetype */}
        {result && (
          <div style={{
            background: C.accentBg, border: `1.5px solid ${C.accent}30`,
            borderRadius: 12, padding: "16px 20px", marginBottom: 20,
            display: "flex", justifyContent: "space-between", alignItems: "center",
          }}>
            <div>
              <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 4 }}>
                fit_A Score — PATH A
              </div>
              <div style={{ fontSize: 36, fontWeight: 900, color: C.accent, letterSpacing: "-0.04em", lineHeight: 1 }}>
                {result.fit_score.fit_A.toFixed(4)}
              </div>
              <div style={{ fontSize: 12, color: C.textSub, marginTop: 4 }}>
                Archetype: <strong>{result.fit_score.archetype}</strong>
              </div>
            </div>
            <div style={{ textAlign: "right" }}>
              <div style={{ fontSize: 11, color: C.muted, marginBottom: 4 }}>Formula (locked)</div>
              <div style={{
                fontFamily: "ui-monospace, monospace", fontSize: 13, color: C.text,
                background: C.surface, padding: "6px 10px", borderRadius: 6,
                border: `1px solid ${C.border}`,
              }}>
                fit_A = clip((p·t) / ‖t‖₂, 0, 1)
              </div>
              <div style={{ fontSize: 10, color: C.muted, marginTop: 4 }}>
                PATH B prohibited · Signed 2026-04-28
              </div>
            </div>
          </div>
        )}

        {/* Gate breakdown */}
        {result && (
          <div style={{
            background: C.surface, border: `1px solid ${C.border}`,
            borderRadius: 12, padding: "16px 20px", marginBottom: 20,
          }}>
            <div style={{ fontSize: 13, fontWeight: 700, color: C.text, marginBottom: 12 }}>Gate Breakdown</div>
            {Object.entries(result.enrollment_pool.gate_breakdown).map(([key, val]) => (
              <div key={key} style={{
                display: "flex", justifyContent: "space-between", alignItems: "flex-start",
                padding: "8px 0", borderBottom: `1px solid ${C.border}`,
              }}>
                <div>
                  <div style={{ fontSize: 12, fontWeight: 600, color: C.textSub, textTransform: "capitalize" }}>{key.replace("_", " ")}</div>
                  <div style={{ fontSize: 12, color: C.muted, marginTop: 2 }}>{val.label}</div>
                </div>
                <ClaimBadge type={val.claim_type} />
              </div>
            ))}
          </div>
        )}

        {/* Structural contradiction */}
        {result?.structural_contradiction.active && (
          <div style={{
            background: C.redBg, border: `1.5px solid ${C.red}40`,
            borderRadius: 12, padding: "16px 20px", marginBottom: 20,
          }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
              <div style={{ fontSize: 13, fontWeight: 800, color: C.red }}>
                Structural Contradiction Detected
              </div>
              <button
                onClick={() => setExpandedConflict(!expandedConflict)}
                style={{
                  fontSize: 11, color: C.red, background: "none", border: "none",
                  cursor: "pointer", fontWeight: 600,
                }}
              >
                {expandedConflict ? "Collapse" : "Expand"}
              </button>
            </div>
            <div style={{ fontSize: 13, color: C.red, lineHeight: 1.6 }}>
              {result.structural_contradiction.message?.split(".")[0]}.
            </div>
            {expandedConflict && (
              <div style={{ marginTop: 10, fontSize: 12, color: C.textSub, lineHeight: 1.6 }}>
                <p style={{ margin: "0 0 8px" }}>{result.structural_contradiction.message}</p>
                <p style={{ margin: 0, fontStyle: "italic", color: C.muted }}>
                  Scientific note: Gonzalez-Exposito 2019 (JITC) shows CEA-LOW cells have high WNT/β-catenin
                  activity — this is a drug resistance finding, NOT an immune exclusion finding.
                  The causal chain linking CEACAM5-high to immune exclusion rests on Zdrehus 2025 PROVISIONAL only.
                  [OA-26 — CRC ρ unknown]
                </p>
              </div>
            )}
          </div>
        )}

        {/* EU hold warning */}
        {result?.eu_hold_warning && (
          <div style={{
            background: C.redBg, border: `1px solid ${C.red}30`,
            borderRadius: 10, padding: "12px 16px", marginBottom: 20,
            fontSize: 12, color: C.red, fontWeight: 600, lineHeight: 1.5,
          }}>
            {result.eu_hold_warning}
          </div>
        )}

        {loading && (
          <div style={{ fontSize: 13, color: C.muted, fontWeight: 500, textAlign: "center", padding: "20px 0" }}>
            Computing gate...
          </div>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 2 — Comparator Landscape
// ─────────────────────────────────────────────────────────────────────────────

function TabComparators() {
  const [comparators, setComparators] = useState<Comparator[]>([]);
  const [pVector, setPVector] = useState<Record<string, number>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);

  useEffect(() => {
    getComparators()
      .then((r) => { setComparators(r.comparators); setPVector(r.p_vector); })
      .catch(() => setError("Could not load comparator data"))
      .finally(() => setLoading(false));
  }, []);

  const maxFit = Math.max(...comparators.map((c) => c.fit_A), 0.85);

  return (
    <div style={{ padding: "32px 40px", maxWidth: 900, margin: "0 auto" }}>
      <div style={{ marginBottom: 28 }}>
        <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 8 }}>
          Block 4 · PATH A · Locked 2026-04-28
        </div>
        <h2 style={{ fontSize: 26, fontWeight: 900, color: C.text, margin: "0 0 8px", letterSpacing: "-0.03em" }}>
          Comparator Landscape
        </h2>
        <p style={{ fontSize: 14, color: C.textSub, margin: 0, lineHeight: 1.6, maxWidth: 640 }}>
          BreAK CRC-001 (INDEX) ranks #1 by fit_A against 7 comparator trials in MSS mCRC.
          Mechanism validity is labeled honestly — UNPROVEN means Phase Ia only, not that the mechanism is wrong.
        </p>
      </div>

      {/* P-vector display */}
      <div style={{
        background: C.surface, border: `1px solid ${C.border}`,
        borderRadius: 12, padding: "16px 20px", marginBottom: 24,
      }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: C.textSub, marginBottom: 10 }}>
          STC-1010 Program Vector (p) — Locked 2026-04-28
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {Object.entries(pVector).map(([ax, val]) => (
            <div key={ax} style={{
              background: val > 0.3 ? C.accentBg : C.bg,
              border: `1px solid ${val > 0.3 ? C.accent + "40" : C.border}`,
              borderRadius: 6, padding: "6px 10px",
            }}>
              <div style={{ fontSize: 10, fontWeight: 700, color: C.muted, textTransform: "uppercase", letterSpacing: "0.06em" }}>{ax}</div>
              <div style={{ fontSize: 16, fontWeight: 900, color: val > 0.3 ? C.accent : C.textSub }}>{val.toFixed(2)}</div>
            </div>
          ))}
        </div>
        <div style={{ marginTop: 8, fontSize: 11, color: C.muted }}>
          IO axis (0.70) is the dominant dimension — STC-1010 is the only comparator with IO as primary mechanism.
        </div>
      </div>

      {error && <div style={{ color: C.red, fontSize: 13, marginBottom: 16 }}>{error}</div>}
      {loading && <div style={{ color: C.muted, fontSize: 13 }}>Loading comparators...</div>}

      {/* Bar chart */}
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {comparators.map((c) => {
          const isIndex = c.core_id === "INDEX";
          const barWidth = (c.fit_A / maxFit) * 100;
          const vColor = validityColor(c.mechanism_validity);
          const isHovered = hovered === c.core_id;

          return (
            <div
              key={c.core_id}
              onMouseEnter={() => setHovered(c.core_id)}
              onMouseLeave={() => setHovered(null)}
              style={{
                background: isIndex ? C.accentBg : isHovered ? C.surface : C.bg,
                border: `1.5px solid ${isIndex ? C.accent + "40" : isHovered ? C.borderMd : C.border}`,
                borderRadius: 10, padding: "12px 16px", transition: "all 0.15s", cursor: "default",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <span style={{
                    fontSize: 11, fontWeight: 800, color: isIndex ? C.accent : C.muted,
                    width: 28, fontVariantNumeric: "tabular-nums",
                  }}>#{c.rank}</span>
                  <div>
                    <span style={{ fontSize: 14, fontWeight: 700, color: isIndex ? C.accent : C.text }}>
                      {c.trial_name}
                    </span>
                    {isIndex && (
                      <span style={{
                        marginLeft: 8, fontSize: 9, fontWeight: 800, background: C.accent,
                        color: "#fff", padding: "2px 6px", borderRadius: 4, letterSpacing: "0.06em",
                      }}>INDEX</span>
                    )}
                    <div style={{ fontSize: 11, color: C.muted, fontFamily: "ui-monospace, monospace", marginTop: 1 }}>
                      {c.nct_id}
                    </div>
                  </div>
                </div>
                <div style={{ textAlign: "right" }}>
                  <div style={{ fontSize: 20, fontWeight: 900, color: isIndex ? C.accent : C.textSub, letterSpacing: "-0.03em" }}>
                    {c.fit_A.toFixed(4)}
                  </div>
                  <div style={{ fontSize: 10, color: C.muted }}>fit_A</div>
                </div>
              </div>

              {/* Bar */}
              <div style={{ height: 5, background: C.border, borderRadius: 3, overflow: "hidden", marginBottom: 8 }}>
                <div style={{
                  width: `${barWidth}%`, height: "100%",
                  background: isIndex ? C.accent : vColor,
                  borderRadius: 3, transition: "width 0.4s ease",
                }} />
              </div>

              {/* Validity */}
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span style={{
                  fontSize: 10, fontWeight: 700, color: vColor,
                  background: `${vColor}15`, padding: "2px 7px", borderRadius: 4,
                  border: `1px solid ${vColor}30`, letterSpacing: "0.04em",
                }}>
                  {c.mechanism_validity.split("—")[0].trim()}
                </span>
                {isHovered && (
                  <span style={{ fontSize: 11, color: C.textSub }}>{c.mechanism_validity}</span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <div style={{ marginTop: 20, padding: "12px 16px", background: C.surface, borderRadius: 8, fontSize: 11, color: C.muted, lineHeight: 1.6 }}>
        <strong style={{ color: C.textSub }}>Formula:</strong> fit_A = clip((p·t) / ‖t‖₂, 0, 1) — PATH A, locked 2026-04-28 by Fahad Kiani.
        PATH B (cosine similarity dividing by ‖p‖₂·‖t‖₂) is prohibited.
        Source: block4_8d_path_matrix_v2.csv, recomputed 2026-06-02.
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 3 — Assay Coverage Gap
// ─────────────────────────────────────────────────────────────────────────────

function TabAssayGap() {
  const [expanded, setExpanded] = useState<string | null>(null);
  const [showFallback, setShowFallback] = useState(false);

  return (
    <div style={{ padding: "32px 40px", maxWidth: 960, margin: "0 auto" }}>
      <div style={{ marginBottom: 28 }}>
        <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.08em", textTransform: "uppercase", marginBottom: 8 }}>
          MC-05 · Translational Differentiation
        </div>
        <h2 style={{ fontSize: 26, fontWeight: 900, color: C.text, margin: "0 0 8px", letterSpacing: "-0.03em" }}>
          Assay Coverage Gap
        </h2>
        <p style={{ fontSize: 14, color: C.textSub, margin: 0, lineHeight: 1.6, maxWidth: 680 }}>
          Without these 4 markers, a negative ORR in BreAK CRC-001 is scientifically indistinguishable
          from GVAX (ORR 0/22, confirmed priming, no mechanistic insight). With them, a negative ORR
          maps to a specific bottleneck and defines the next experiment.
        </p>
      </div>

      {/* GVAX comparison banner */}
      <div style={{
        background: C.amberBg, border: `1.5px solid ${C.amber}40`,
        borderRadius: 12, padding: "14px 18px", marginBottom: 24,
        display: "flex", justifyContent: "space-between", alignItems: "center",
      }}>
        <div>
          <div style={{ fontSize: 12, fontWeight: 800, color: C.amber, marginBottom: 4 }}>
            The GVAX Comparison
          </div>
          <div style={{ fontSize: 13, color: C.textSub, lineHeight: 1.5 }}>
            GVAX + CRS-207 (CORE-03): ORR 0/22 in MSS CRC. Confirmed priming. No mechanistic insight.
            Series B conversation ended. <strong>That is the outcome without the assay package.</strong>
          </div>
        </div>
        <div style={{
          flexShrink: 0, background: C.redBg, border: `1px solid ${C.red}30`,
          borderRadius: 8, padding: "10px 14px", textAlign: "center", marginLeft: 16,
        }}>
          <div style={{ fontSize: 10, fontWeight: 700, color: C.red, textTransform: "uppercase", letterSpacing: "0.06em" }}>GVAX ORR</div>
          <div style={{ fontSize: 28, fontWeight: 900, color: C.red }}>0/22</div>
        </div>
      </div>

      {/* 4-quadrant grid */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 20 }}>
        {ASSAY_MARKERS.map((m) => {
          const isExpanded = expanded === m.id;
          return (
            <div
              key={m.id}
              onClick={() => setExpanded(isExpanded ? null : m.id)}
              style={{
                background: C.bg, border: `1.5px solid ${isExpanded ? m.color : C.border}`,
                borderRadius: 12, padding: "18px 20px", cursor: "pointer",
                transition: "all 0.2s", boxShadow: isExpanded ? `0 0 0 3px ${m.color}15` : "none",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
                <div>
                  <div style={{ fontSize: 16, fontWeight: 800, color: m.color, letterSpacing: "-0.02em" }}>{m.name}</div>
                  <div style={{ fontSize: 11, fontWeight: 600, color: C.muted, textTransform: "uppercase", letterSpacing: "0.06em", marginTop: 2 }}>{m.axis}</div>
                </div>
                <span style={{
                  fontSize: 9, fontWeight: 800, background: C.redBg, color: C.red,
                  padding: "3px 7px", borderRadius: 4, letterSpacing: "0.06em", textTransform: "uppercase",
                }}>MISSING</span>
              </div>

              <div style={{ fontSize: 13, color: C.textSub, lineHeight: 1.5, marginBottom: 10 }}>
                {m.what_it_detects}
              </div>

              {isExpanded && (
                <div style={{ borderTop: `1px solid ${C.border}`, paddingTop: 12, marginTop: 4 }}>
                  <div style={{ marginBottom: 10 }}>
                    <div style={{ fontSize: 11, fontWeight: 700, color: C.green, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>
                      If {m.name}+ with low ORR:
                    </div>
                    <div style={{ fontSize: 12, color: C.textSub, lineHeight: 1.5 }}>{m.positive_scenario}</div>
                  </div>
                  <div>
                    <div style={{ fontSize: 11, fontWeight: 700, color: C.red, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>
                      If {m.name}− with low ORR:
                    </div>
                    <div style={{ fontSize: 12, color: C.textSub, lineHeight: 1.5 }}>{m.negative_scenario}</div>
                  </div>
                </div>
              )}

              <div style={{ marginTop: 8, fontSize: 11, color: m.color, fontWeight: 600 }}>
                {isExpanded ? "▲ Collapse failure scenarios" : "▼ Expand failure scenarios"}
              </div>
            </div>
          );
        })}
      </div>

      {/* Liquid biopsy fallback */}
      <div style={{
        background: C.surface, border: `1px solid ${C.border}`,
        borderRadius: 12, overflow: "hidden",
      }}>
        <button
          onClick={() => setShowFallback(!showFallback)}
          style={{
            width: "100%", padding: "14px 20px", background: "none", border: "none",
            cursor: "pointer", display: "flex", justifyContent: "space-between", alignItems: "center",
          }}
        >
          <div style={{ fontSize: 13, fontWeight: 700, color: C.text }}>
            Liquid Biopsy Fallback Hierarchy
          </div>
          <div style={{ fontSize: 12, color: C.muted }}>
            40–60% biopsy dropout rate in mCRC · {showFallback ? "▲ Collapse" : "▼ Expand"}
          </div>
        </button>
        {showFallback && (
          <div style={{ padding: "0 20px 20px", borderTop: `1px solid ${C.border}` }}>
            <div style={{ paddingTop: 16, display: "flex", flexDirection: "column", gap: 10 }}>
              {Object.entries(LIQUID_BIOPSY_FALLBACK).map(([key, tier], i) => (
                <div key={key} style={{
                  padding: "12px 14px", borderRadius: 8,
                  background: i === 0 ? C.greenBg : i === 1 ? C.accentBg : C.amberBg,
                  border: `1px solid ${i === 0 ? C.green + "30" : i === 1 ? C.accent + "30" : C.amber + "30"}`,
                }}>
                  <div style={{ fontSize: 11, fontWeight: 800, color: i === 0 ? C.green : i === 1 ? C.accent : C.amber, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>
                    {tier.label}
                  </div>
                  <div style={{ fontSize: 13, fontWeight: 600, color: C.text, marginBottom: 4 }}>{tier.method}</div>
                  <div style={{ fontSize: 12, color: C.textSub, marginBottom: 4 }}>{tier.markers}</div>
                  <div style={{ fontSize: 11, color: C.muted, fontStyle: "italic" }}>{tier.limitation}</div>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// TAB 4 — Retroactive Proof (Brenus-specific)
// ─────────────────────────────────────────────────────────────────────────────

function TabProof() {
  const [scenarios, setScenarios] = useState<BremusScenario[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getCeacam5Scenarios()
      .then((r) => setScenarios(r.scenarios))
      .catch(() => setError("Could not load proof scenarios"))
      .finally(() => setLoading(false));
  }, []);

  return (
    <div style={{ padding: "40px 48px", maxWidth: 1100, margin: "0 auto" }}>
      <div style={{ marginBottom: 36 }}>
        <div style={{ fontSize: 11, fontWeight: 700, color: C.accent, letterSpacing: "0.1em", textTransform: "uppercase", marginBottom: 10 }}>
          Validation · Brenus-Specific
        </div>
        <h1 style={{ fontSize: 32, fontWeight: 900, color: C.text, margin: "0 0 14px", letterSpacing: "-0.04em", lineHeight: 1.1 }}>
          Retroactive Prediction Proof
        </h1>
        <p style={{ fontSize: 16, color: C.textSub, lineHeight: 1.7, maxWidth: 640, margin: 0, fontWeight: 400 }}>
          Before seeing trial outcomes, CrisPRO scored each patient profile using the PATH A formula.
          In all three cases, the model correctly separated responders from non-responders —
          with no outcome data in the model.
        </p>
      </div>

      {error && <div style={{ color: C.red, fontSize: 13, marginBottom: 16 }}>{error}</div>}
      {loading && <div style={{ color: C.muted, fontSize: 13 }}>Loading proof scenarios...</div>}

      <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 20, marginBottom: 36 }}>
        {scenarios.map((s) => (
          <div key={s.id} style={{
            background: C.bg, border: `1.5px solid ${C.border}`,
            borderRadius: 14, padding: "22px", position: "relative", overflow: "hidden",
          }}>
            {/* Verdict badge */}
            <div style={{
              position: "absolute", top: 18, right: 18,
              background: s.verdict.includes("post-hoc") ? C.amberBg : C.greenBg,
              border: `1px solid ${s.verdict.includes("post-hoc") ? C.amber + "40" : C.green + "40"}`,
              borderRadius: 6, padding: "3px 10px",
              fontSize: 10, fontWeight: 800,
              color: s.verdict.includes("post-hoc") ? C.amber : C.green,
              letterSpacing: "0.08em", textTransform: "uppercase",
            }}>{s.verdict} ✓</div>

            <div style={{ fontSize: 11, fontWeight: 700, color: C.muted, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 6 }}>
              {s.cancer_label}
            </div>
            <div style={{ fontSize: 17, fontWeight: 800, color: C.text, letterSpacing: "-0.02em", marginBottom: 4, lineHeight: 1.2, paddingRight: 80 }}>
              {s.title}
            </div>
            <div style={{ fontSize: 11, color: C.muted, fontFamily: "ui-monospace, monospace", marginBottom: 16 }}>
              {s.pmcid}
            </div>

            {/* Score comparison */}
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginBottom: 16 }}>
              <div style={{ background: C.greenBg, border: `1px solid ${C.green}30`, borderRadius: 9, padding: "12px 14px" }}>
                <div style={{ fontSize: 10, fontWeight: 700, color: C.green, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 4 }}>
                  Responder
                </div>
                <div style={{ fontSize: 26, fontWeight: 900, color: C.green, letterSpacing: "-0.04em", lineHeight: 1 }}>
                  {s.responder_fit.toFixed(3)}
                </div>
                <div style={{ fontSize: 11, color: C.green, marginTop: 3, fontWeight: 500 }}>
                  {s.responder_profile}
                </div>
              </div>
              <div style={{ background: C.redBg, border: `1px solid ${C.red}30`, borderRadius: 9, padding: "12px 14px" }}>
                <div style={{ fontSize: 10, fontWeight: 700, color: C.red, letterSpacing: "0.06em", textTransform: "uppercase", marginBottom: 4 }}>
                  Non-Responder
                </div>
                <div style={{ fontSize: 26, fontWeight: 900, color: C.red, letterSpacing: "-0.04em", lineHeight: 1 }}>
                  {s.non_responder_fit.toFixed(3)}
                </div>
                <div style={{ fontSize: 11, color: C.red, marginTop: 3, fontWeight: 500 }}>
                  {s.non_responder_profile}
                </div>
              </div>
            </div>

            {/* Delta */}
            <div style={{
              display: "flex", alignItems: "center", justifyContent: "space-between",
              background: C.surface, borderRadius: 8, padding: "10px 14px", marginBottom: 14,
            }}>
              <span style={{ fontSize: 12, fontWeight: 600, color: C.textSub }}>Score delta</span>
              <span style={{ fontSize: 20, fontWeight: 900, color: C.accent, letterSpacing: "-0.03em" }}>
                {s.delta}
              </span>
            </div>

            <div style={{ fontSize: 12, color: C.textSub, lineHeight: 1.5, marginBottom: 8, fontWeight: 500 }}>
              {s.published_result}
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
              <a
                href={`https://doi.org/${s.published_doi}`}
                target="_blank" rel="noopener noreferrer"
                style={{ fontSize: 11, color: C.accent, textDecoration: "none", fontWeight: 500 }}
              >
                doi:{s.published_doi}
              </a>
              <ClaimBadge type={s.claim_type} />
            </div>
          </div>
        ))}
      </div>

      {/* How it works */}
      <div style={{
        background: C.surface, border: `1px solid ${C.border}`,
        borderRadius: 14, padding: "26px 30px", maxWidth: 720,
      }}>
        <div style={{ fontSize: 13, fontWeight: 800, color: C.text, marginBottom: 12, letterSpacing: "-0.02em" }}>
          How the model works
        </div>
        <p style={{ fontSize: 14, color: C.textSub, lineHeight: 1.75, margin: "0 0 12px", fontWeight: 400 }}>
          Each trial and patient profile is encoded as a 7D mechanism vector across DDR, MAPK, PI3K,
          VEGF, HER2, IO, and Efflux axes. The PATH A formula scores alignment:
        </p>
        <div style={{
          fontFamily: "ui-monospace, monospace", fontSize: 14, color: C.text,
          background: C.bg, padding: "10px 14px", borderRadius: 8,
          border: `1px solid ${C.border}`, marginBottom: 12,
        }}>
          fit_A = clip((p·t) / ‖t‖₂, 0, 1)
        </div>
        <p style={{ fontSize: 14, color: C.textSub, lineHeight: 1.75, margin: 0, fontWeight: 400 }}>
          No outcome data. No LLM. No hallucination. The liver-met subgroup split (EC-07),
          the CEACAM5 ≥80% trend (CR-03), and the pTMB ≥28 signal (CR-16) were all
          recoverable from mechanism alignment alone — before seeing the published results.
        </p>
      </div>
    </div>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Main page
// ─────────────────────────────────────────────────────────────────────────────

type Tab = "simulator" | "comparators" | "assay" | "proof";

const TAB_LABELS: Record<Tab, string> = {
  simulator:   "Gate Simulator",
  comparators: "Comparator Landscape",
  assay:       "Assay Coverage Gap",
  proof:       "Retroactive Proof",
};

export default function Ceacam5Page() {
  const [activeTab, setActiveTab] = useState<Tab>("simulator");

  return (
    <div style={{
      minHeight: "100vh", background: C.bg, color: C.text,
      fontFamily: "-apple-system, BlinkMacSystemFont, 'Inter', 'Segoe UI', sans-serif",
      WebkitFontSmoothing: "antialiased",
    }}>

      {/* ── Header ── */}
      <div style={{
        borderBottom: `1px solid ${C.border}`, padding: "0 32px", height: 56,
        display: "flex", alignItems: "center", justifyContent: "space-between",
        background: C.bg, position: "sticky", top: 0, zIndex: 50,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{
            width: 30, height: 30, background: C.accent, borderRadius: 7,
            display: "flex", alignItems: "center", justifyContent: "center",
          }}>
            <span style={{ color: "#fff", fontWeight: 900, fontSize: 14, letterSpacing: "-0.02em" }}>C</span>
          </div>
          <div>
            <span style={{ fontWeight: 800, fontSize: 15, letterSpacing: "-0.03em", color: C.text }}>CrisPRO</span>
            <span style={{ fontSize: 13, color: C.muted, marginLeft: 8, fontWeight: 400 }}>CEACAM5 Intelligence</span>
          </div>
          <a href="/demo" style={{
            marginLeft: 16, fontSize: 12, color: C.muted, textDecoration: "none",
            padding: "4px 10px", borderRadius: 6, border: `1px solid ${C.border}`,
            fontWeight: 500, transition: "all 0.15s",
          }}>← 8D Simulator</a>
        </div>

        {/* Tab bar */}
        <div style={{
          display: "flex", background: C.surface, border: `1px solid ${C.border}`,
          borderRadius: 8, padding: 3, gap: 2,
        }}>
          {(Object.keys(TAB_LABELS) as Tab[]).map((tab) => (
            <button key={tab} onClick={() => setActiveTab(tab)} style={{
              padding: "5px 14px", borderRadius: 6, fontSize: 12, fontWeight: 600,
              cursor: "pointer", border: "none",
              background: activeTab === tab ? "#fff" : "transparent",
              color: activeTab === tab ? C.text : C.muted,
              boxShadow: activeTab === tab ? "0 1px 3px rgba(0,0,0,0.08)" : "none",
              transition: "all 0.15s", letterSpacing: "-0.01em", whiteSpace: "nowrap",
            }}>
              {TAB_LABELS[tab]}
            </button>
          ))}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div style={{
            fontSize: 10, fontWeight: 700, background: C.amberBg, color: C.amber,
            padding: "3px 8px", borderRadius: 4, letterSpacing: "0.06em", textTransform: "uppercase",
          }}>Brenus / STC-1010</div>
          <div style={{ fontSize: 11, color: C.faint, fontWeight: 500 }}>Research Use Only</div>
        </div>
      </div>

      {/* ── Tab content ── */}
      {activeTab === "simulator"   && <TabGateSimulator />}
      {activeTab === "comparators" && <TabComparators />}
      {activeTab === "assay"       && <TabAssayGap />}
      {activeTab === "proof"       && <TabProof />}
    </div>
  );
}
