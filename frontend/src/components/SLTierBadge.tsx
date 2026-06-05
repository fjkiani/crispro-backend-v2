"use client";

/**
 * SLTierBadge — renders a recommendation tier badge for a synthetic lethality axis.
 *
 * Tier vocabulary (must stay in sync with modality_fuser.py):
 *   "Validated SL therapeutic lever"   → green  (multi-modal + clinical confirmation)
 *   "Strong candidate dependency axis" → blue   (CRISPR/pharma + mechanism)
 *   "Mechanistic candidate only"       → amber  (literature inference, no functional screen)
 *   "Not supported / negative"         → gray   (flat or conflicting evidence)
 *
 * IMPORTANT: "Mechanistic candidate only" is a hypothesis tier, not a recommendation.
 * It must never be styled as a positive drug recommendation in the UI.
 */

import React from "react";

export type SLTier =
  | "Validated SL therapeutic lever"
  | "Strong candidate dependency axis"
  | "Mechanistic candidate only"
  | "Not supported / negative"
  | string;

interface SLTierBadgeProps {
  tier: SLTier;
  compact?: boolean;
}

const TIER_CONFIG: Record<
  string,
  { bg: string; border: string; text: string; dot: string; label: string }
> = {
  "Validated SL therapeutic lever": {
    bg: "#75A02515",
    border: "#75A025",
    text: "#75A025",
    dot: "#75A025",
    label: "Validated",
  },
  "Strong candidate dependency axis": {
    bg: "#0279EE15",
    border: "#0279EE",
    text: "#0279EE",
    dot: "#0279EE",
    label: "Strong",
  },
  "Mechanistic candidate only": {
    bg: "#FF940015",
    border: "#FF9400",
    text: "#FF9400",
    dot: "#FF9400",
    label: "Mechanistic",
  },
  "Not supported / negative": {
    bg: "#6b728015",
    border: "#6b7280",
    text: "#6b7280",
    dot: "#6b7280",
    label: "Negative",
  },
};

const FALLBACK = {
  bg: "#6b728015",
  border: "#6b7280",
  text: "#6b7280",
  dot: "#6b7280",
  label: "Unknown",
};

export function SLTierBadge({ tier, compact = false }: SLTierBadgeProps) {
  const cfg = TIER_CONFIG[tier] ?? FALLBACK;

  return (
    <span
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 5,
        padding: compact ? "2px 7px" : "3px 10px",
        borderRadius: 20,
        border: `1px solid ${cfg.border}`,
        background: cfg.bg,
        fontSize: compact ? 10 : 11,
        fontWeight: 600,
        color: cfg.text,
        letterSpacing: "0.04em",
        textTransform: "uppercase",
        whiteSpace: "nowrap",
      }}
    >
      <span
        style={{
          width: 6,
          height: 6,
          borderRadius: "50%",
          background: cfg.dot,
          flexShrink: 0,
        }}
      />
      {compact ? cfg.label : tier}
    </span>
  );
}

/**
 * SLAxisRow — one row in the SL evidence panel.
 */
export interface SLAxisResult {
  axis_label: string;
  recommendation_tier: SLTier;
  overall_evidence_level: string;
  positive_modalities: string[];
  interpretation?: string;
  is_primary?: boolean;
}

interface SLAxisRowProps {
  result: SLAxisResult;
}

export function SLAxisRow({ result }: SLAxisRowProps) {
  const C = {
    surface: "#12121a",
    border: "#1e1e2e",
    text: "#ECE9E2",
    muted: "#6b7280",
    accent: "#E9ED4C",
  };

  const isMechanistic = result.recommendation_tier === "Mechanistic candidate only";
  const isNegative = result.recommendation_tier === "Not supported / negative";

  return (
    <div
      style={{
        padding: "12px 16px",
        borderRadius: 8,
        border: `1px solid ${result.is_primary ? C.accent + "40" : C.border}`,
        background: result.is_primary ? `${C.accent}08` : C.surface,
        marginBottom: 8,
      }}
    >
      <div
        style={{
          display: "flex",
          alignItems: "flex-start",
          justifyContent: "space-between",
          gap: 12,
          marginBottom: 6,
        }}
      >
        <div>
          <span
            style={{
              fontSize: 13,
              fontWeight: 600,
              color: result.is_primary ? C.accent : C.text,
            }}
          >
            {result.axis_label}
          </span>
          {result.is_primary && (
            <span
              style={{
                marginLeft: 8,
                fontSize: 9,
                background: C.accent,
                color: "#000",
                padding: "1px 5px",
                borderRadius: 3,
                fontWeight: 700,
                letterSpacing: "0.06em",
              }}
            >
              PRIMARY
            </span>
          )}
        </div>
        <SLTierBadge tier={result.recommendation_tier} compact />
      </div>

      {result.positive_modalities.length > 0 && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: 4,
            marginBottom: isMechanistic || isNegative ? 6 : 0,
          }}
        >
          {result.positive_modalities.map((m) => (
            <span
              key={m}
              style={{
                fontSize: 10,
                padding: "1px 6px",
                borderRadius: 3,
                background: "#1e1e2e",
                color: "#6b7280",
                border: "1px solid #2a2a3e",
              }}
            >
              {m}
            </span>
          ))}
        </div>
      )}

      {isMechanistic && (
        <p
          style={{
            fontSize: 11,
            color: "#FF9400",
            margin: 0,
            fontStyle: "italic",
          }}
        >
          Hypothesis only — no CRISPR or pharmacologic screen receipt. Not a drug recommendation.
        </p>
      )}

      {isNegative && (
        <p
          style={{
            fontSize: 11,
            color: "#6b7280",
            margin: 0,
            fontStyle: "italic",
          }}
        >
          Insufficient or conflicting evidence. Excluded from recommended drugs.
        </p>
      )}
    </div>
  );
}
