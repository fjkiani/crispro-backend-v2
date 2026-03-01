# MRD Signal Contract

> **Discriminator**: `data_modality` (stable key — do NOT rename)  
> **Location**: `/api/ayesha/resistance/simulate` response → `mrd` field  
> **Default**: `{ detected: false, ... }` when no ctDNA data provided  

---

## Backward Compatibility Rules

1. **Optional new fields**: `mrd` is always present but safe to ignore. Older clients that don't read it are unaffected.
2. **No "0 means missing"**: Use `null` (or field absence) for unavailable data. Never default numeric fields to 0.
3. **Deterministic discriminator**: The union is discriminated by `mrd_record.data_modality` ∈ `{"panel_proxy", "sWGS"}`. This key will NOT be renamed.
4. **Null means not evaluated**: If `mrd_record` is `null`, the MRD layer had no input data. Do not render as "MRD: 0%" or "MRD: NEGATIVE".

---

## Field Inventory by Modality

| Field | `panel_proxy` | `sWGS` | Notes |
|-------|:---:|:---:|-------|
| `data_modality` | ✅ | ✅ | Discriminator |
| `patient_id` | ✅ | ✅ | |
| `timepoint` | ✅ | ✅ | B1/B2/B3 |
| `panel_proxy_value` | ✅ | ❌ | VAF (0–1 scale) |
| `variant_count` | ✅ | ❌ | |
| `trend` | ✅ | ❌ | rising/stable/declining |
| `tumor_fraction_pct` | ❌ | ✅ **required** | ichorCNA TF (0–100%) |
| `proportion_fragments` | ❌ | ✅ optional | PF = short/mono ratio |
| `MRD_group` | ❌ | ✅ optional | 0/1/2 |
| `MRD_tier` | ❌ | ✅ optional | LOW/INTERMEDIATE/HIGH |
| `CNV_events` | ❌ | ✅ optional | Array of cytoband-keyed events |
| `provenance_assay` | ✅ | ✅ | Assay identifier |
| `provenance_label` | ✅ | ✅ | Human-readable for UI toggle |
| `actionability` | ✅ | ✅ | v1_prognostic / v2_multimodal |

---

## UI Rendering Rules

1. **PF**: Structurally absent from rendered card unless `data_modality === "sWGS"`.
2. **Provenance toggle**: Maps to assay — `"sWGS MRD (TF/PF/CNV)"` vs `"Panel ctDNA Proxy (VAF)"`.
3. **B1 emphasis**: Present B1 as the high-leverage MRD snapshot. B2/B3 are longitudinal context.
4. **Field absence**: If a field is `null` or not present, do NOT render it. Do NOT show "N/A" or "0".

---

## JSON Example: No MRD Data (Default)

```json
{
  "mrd": {
    "signal_type": "MRD_CTDNA",
    "detected": false,
    "severity": "INFO",
    "tier": null,
    "confidence": 0.0,
    "rationale": "No ctDNA data available for this patient.",
    "mrd_record": null,
    "provenance": {
      "module": "ovarian.detect_mrd_signal",
      "version": "v1.0"
    }
  }
}
```

---

## JSON Example: Panel Proxy (v1)

```json
{
  "mrd": {
    "signal_type": "MRD_CTDNA",
    "detected": true,
    "severity": "WARNING",
    "tier": "INTERMEDIATE",
    "confidence": 0.50,
    "rationale": "Panel ctDNA proxy detected (VAF=0.0300, variants=2, trend=rising). Labeled as Panel ctDNA Proxy — NOT sWGS Tumor Fraction. Prognostic/monitoring only (v1).",
    "mrd_record": {
      "data_modality": "panel_proxy",
      "patient_id": "P-0012345",
      "timepoint": "B1",
      "sample_date": null,
      "panel_proxy_value": 0.03,
      "variant_count": 2,
      "trend": "rising",
      "provenance_assay": "targeted_panel",
      "provenance_label": "Panel ctDNA Proxy (VAF)",
      "actionability": "v1_prognostic"
    },
    "provenance": {
      "module": "ovarian.detect_mrd_signal",
      "modality": "panel_proxy",
      "assay": "targeted_panel",
      "actionability": "v1_prognostic",
      "version": "v1.0"
    }
  }
}
```

---

## JSON Example: sWGS Full MRD (v2)

```json
{
  "mrd": {
    "signal_type": "MRD_CTDNA",
    "detected": true,
    "severity": "CRITICAL",
    "tier": "HIGH",
    "confidence": 0.70,
    "rationale": "sWGS MRD: TF=22.40%, PF=0.1900. MRD Group 2 (HIGH). Cutoffs: TF≥15.08%, PF≥0.1659 (Leandersson et al. 2026, exploratory — NOT locked clinical thresholds).",
    "mrd_record": {
      "data_modality": "sWGS",
      "patient_id": "P-0012345",
      "timepoint": "B1",
      "sample_date": null,
      "tumor_fraction_pct": 22.4,
      "proportion_fragments": 0.19,
      "MRD_group": 2,
      "MRD_tier": "HIGH",
      "CNV_events": [
        {
          "cytoband": "19q12",
          "copy_state": "amplification",
          "genes": ["CCNE1"],
          "timepoint": null,
          "is_recurrent": false
        },
        {
          "cytoband": "19q13.42",
          "copy_state": "amplification",
          "genes": ["ZNF331", "ZNF544"],
          "timepoint": "B2",
          "is_recurrent": true
        }
      ],
      "provenance_assay": "sWGS_ichorCNA",
      "provenance_label": "sWGS MRD (TF/PF/CNV)",
      "actionability": "v2_multimodal"
    },
    "provenance": {
      "module": "ovarian.detect_mrd_signal",
      "modality": "sWGS",
      "assay": "sWGS_ichorCNA",
      "actionability": "v2_multimodal",
      "cutoff_source": "Leandersson et al. 2026 (exploratory)",
      "version": "v1.0"
    }
  }
}
```
