# Behavioral Diff: Resistance Prophet v2.0 (Deployment Gate)

**Date:** 2026-01-28  
**Internal Service:** `api.services.resistance_prophet_service.ResistanceProphetService`  
**Gate Status:** ⚠️ **PASSED (Internal Logic) / ACTION REQUIRED (Legacy Shim)**  
**Evidence Source:** `fixtures/resistance_prophet/verification_output_20260128.json`

## 1. Executive Summary
The Resistance Prophet has been successfully refactored to modular architecture, resolving critical Logic Inversions and Ovarian Blindness. However, the new internal data model uses `snake_case` field names and underscored Enum values, while the **Legacy Contract** relies on `concatenatedstring` field names and Enums. **A Serialization Shim is required.**

## 2. Invariants Checklist (Internal Logic)
These invariants verify the biological correctness of the new engine.

| Invariant | Configured Value | Status | Source of Truth |
| :--- | :--- | :--- | :--- |
| **DNA Repair Threshold** | `0.15` (Delta > 0.15) | ✅ Verified | `constants.py` |
| **Pathway Escape Threshold** | `0.15` (Drop > 0.15) | ✅ Verified | `constants.py` |
| **Pathway Order** | `[DDR, MAPK, PI3K, VEGF, HER2, IO, Efflux]` | ✅ Verified | `constants.py` |
| **Baseline Strategy** | Missing → Population Avg + Penalty | ✅ Verified | `baseline.py` |
| **Polarity Safety** | Sensitivity Genes (MBD4) = 0.0 Risk | ✅ Verified | `signals/ovarian.py` |
| **Legacy Risk Capping** | If no CA-125 & 2 Signals -> Cap HIGH to MEDIUM | ❌ **Regression** | `aggregation.py` (Rule Missing) |

## 3. Legacy Contract Compatibility (Shim Requirements)
The following mapping **MUST** be implemented in the Service Wrapper to restore backward compatibility.

### Top Level Fields (Concatenated Lower-Case)
| Field | New Internal Name | Legacy Public Name |
| :--- | :--- | :--- |
| Risk Level | `risk_level` | `risklevel` |
| Detected Signals | `signals_detected` | `signalsdetected` |
| Signal Count | `signal_count` | `signalcount` |
| Probability | `probability` | `probability` |
| Confidence | `confidence` | `confidence` |
| Urgency | `urgency` | `urgency` |
| Recommended Actions | `recommended_actions` | `recommendedactions` |
| Next Line Options | `next_line_options` | `nextlineoptions` |
| Rationale | `rationale` | `rationale` |
| Provenance | `provenance` | `provenance` |
| Warnings | `warnings` | `warnings` |
| Baseline Source | `baseline_source` | `baselinesource` |
| Baseline Penalty | `baseline_penalty_applied` | `baselinepenaltyapplied` |
| Confidence Cap | `confidence_cap` | `confidencecap` |

### Signal Data Fields (Concatenated)
Inside `signalsdetected`:
| Field | New Internal Name | Legacy Public Name |
| :--- | :--- | :--- |
| Signal Type | `signal_type` | `signaltype` |
| Detected | `detected` | `detected` |
| Probability | `probability` | `probability` |
| Mechanism Breakdown | `mechanism_breakdown` | `mechanismbreakdown` |
| Escaped Pathways | `escaped_pathways` | `escapedpathways` |
| Mechanism Alignment | `mechanism_alignment` | `mechanismalignment` |

### Enums (Concatenated Values)
| Concept | New Internal Value | Legacy Public Value |
| :--- | :--- | :--- |
| Restoration Signal | `"DNA_REPAIR_RESTORATION"` | `"DNAREPAIRRESTORATION"` |
| Escape Signal | `"PATHWAY_ESCAPE"` | `"PATHWAYESCAPE"` |
| CA125 Signal | `"CA125_KINETICS"` | `"CA125KINETICS"` |
| Gene Signal | `"GENE_LEVEL_RESISTANCE"` | **EXCLUDED** (To prevent Enum Crash) |

### Provenance Mapping (Pathway Escape)
Legacy expects concatenated keys.

| Legacy Key | Source / Calculation in Shim |
| :--- | :--- |
| `targetedpathways` | Map from Drug Class -> Targets (e.g. `["VEGF"]`) |
| `escapedpathways` | Map from `escaped_pathways` |
| `mechanismalignment` | Map from `mechanism_alignment` |
| `threshold` | Map from `provenance.threshold` |

## 4. Evidence Snapshots (Internal Output)
The following JSON reflects the **Current Internal State** (Snake Case).

### Case 04: "Escape Inversion Fixed"
**Scenario:** VEGF Baseline 0.50 -> Current 0.34 (0.16 Drop).
**Status:** Correctly Identified as Escape.

```json
{
  "risk_level": "MEDIUM",
  "probability": 0.82,
  "confidence": 0.8,
  "signals_detected": [
    {
      "signal_type": "PATHWAY_ESCAPE",
      "detected": true,
      "probability": 0.82,
      "rationale": "Target pathway analysis: 1 escaped. ESCAPE DETECTED: VEGF. Max drop: 0.16.",
      "provenance": {
        "escaped_targets": ["VEGF"],
        "max_drop": 0.15999999999999998,
        "threshold": 0.15
      },
      "escaped_pathways": ["VEGF"]
    }
  ]
}
```

### Case 06: "Ayesha Safety / Polarity"
**Scenario:** MBD4 (Sensitivity) + Restoration (Risk).
**Status:** Correctly filters MBD4 from Risk Calculation.

```json
{
  "risk_level": "MEDIUM",
  "probability": 0.9500000000000001,
  "signals_detected": [
    {
      "signal_type": "DNA_REPAIR_RESTORATION",
      "detected": true,
      "rationale": "DNA repair capacity change: +0.60 (Restoration detected). Baseline: Patient-specific."
    },
    {
      "signal_type": "GENE_LEVEL_RESISTANCE",
      "detected": false,
      "probability": 0.0,
      "rationale": "Sensitivity marker(s) detected: MBD4 (Positive Prognosis).",
      "provenance": {
        "sensitivity_genes": [
          {
            "gene": "MBD4",
            "effect": "SENSITIVITY",
            "mechanism": "BER deficiency → PARP trapping"
          }
        ]
      }
    }
  ]
}
```

## 5. Deployment Actions
1.  **Implement Shim**: Update `ResistanceProphetService` to return a `Dict` matching the Legacy Schema.
2.  **Restore Risk Capping**: Re-implement the "Missing CA-125 Cap" logic (High->Medium) in the aggregation or wrapper layer.
3.  **Restore Confidence Capping**: Re-implement the "Confidence Cap to 0.60" logic.
