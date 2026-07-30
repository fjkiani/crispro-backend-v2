# Cohort Acquisition Outcome — authorized Synapse + Project Data Sphere sweep

**Date:** 2026-07-20
**Goal:** acquire an *independent, treatment/platinum-labeled* ovarian (HGSOC) cohort to serve as a
**fresh validation holdout** for the quarantined S / Evo2 platinum candidate (and, secondarily, the
transcriptomic and genomic-resistance axes), using the user's own authorized credentials.
**Sources swept:** Synapse (PAT, authenticated as `fjkiani`), Project Data Sphere (SAS/CAS), open GEO.

## Verdict (honest negative)
**No independent, platinum/treatment-labeled ovarian cohort is reachable through these credential
sources.** Every candidate fails at least one hard gate — independence, disease, datatype, labels, or
access. No cohort was substituted, and the frozen OV-PLATINUM-01 harness was **not** re-run. Acquiring
data would not, in any case, equal validation; validation still requires running the frozen harness on a
genuinely independent labeled cohort and clearing the pre-registered gate
(AUROC≥0.70, CI_lower>0.60, cal_slope∈[0.8,1.2], ECE≤0.10).

## What each source yielded

### Project Data Sphere (PDS) — no ovarian disease present
102 caslibs enumerated. Tumor types: Prostate, Breast, Colorectal, Lung (NSCLC/SCLC), Pancreatic,
Gastric, Head & Neck, Glioma, Kidney, Liver, Lymphoma, Melanoma, Myelodysplastic, Multiple myeloma.
**No gynecologic/ovarian caslib exists.** → The CA-125/KELIM axis cannot be validated via PDS; the
disease is simply absent. (Full caslib list archived in the recon findings.)

### Synapse — 5 uncharacterized ovarian candidates, all rejected
| Entity | Why rejected |
|---|---|
| `syn58610837` "WGS" | **Wrong disease** — project root is the *AD Knowledge Portal* (Alzheimer's / AMP-AD). Samples `5721-EC-NNN` are raw paired-end FASTQ, ~200+, neuro — not ovarian. Surfaced only via keyword noise. |
| `syn52658402` "Pre-ovarian cancer" | RNA-seq but **no labels reachable**; project-root annotations return HTTP 403 (access-restricted at project level). |
| `syn72380119` Perez-Villatoro 2026 | Datatype not usable as an as-is holdout (no variant/expression matrix found in bounded walk). |
| `syn53283672` chemo/myeloid spatial | Wrong datatype (spatial), no platinum-response labels. |
| `syn37910913` tissue section | Wrong datatype (imaging/tissue). |

The two "HGSOC survivor" projects already on file (`syn34616347`, `syn65463502`) were re-confirmed to be
**AOCS** (all WGS samples `AOCS-###`) — the observed/quarantined cohort — and remain excluded.

### Open GEO — one prototype-grade set; a contamination trap identified
| GSE | n | Verdict |
|---|---|---|
| `GSE160626` | 25 | **KEEP as transcriptomic PROTOTYPE only.** Verified sha256 `8cf85f888ac7efeb803261f5266c08993e09e22556a91e1717a1a25c4f4ad5be`, 59,609 genes × 25 cols, labels `Normal`/`Resistance`/`Sensitive` in column names. Genuinely independent **patient** ovarian tissue (GEO record: `tissue: Ovary`, `phenotype: Platinum resistant/sensitive patient`, `disease: Ovarian cancer`/`Normal ovary`; no cell lines). The disqualifier is **sample size, not sample type**: ~9 resistant / 10 sensitive / 6 normal (25 total) is far below the n≥200 transcriptomic gate — so it is a prototype substrate, not a validation cohort. |
| `GSE326132` | 51 | REJECT — cell lines (IGROV-1/PEO4/A2780CP USP18 KD/KO), not a patient cohort. |
| `GSE318308` | 75 | REJECT for platinum axis — patient tumors from NCT02484404, but endpoint is clinical benefit to durvalumab±olaparib±cediranib, explicitly *"independent of prior platinum response"*; no platinum-response field. |
| `GSE292142` | 23 (+77+53) | **REJECT — CONTAMINATED.** Composed from `GSE209964` + `GSE211669`. |
| `GSE209964` | 81+ | **IS AOCS** — sample titles `AOCS_###`, case IDs `AOCS-###`, contributors Bowtell / Christie / Garsed, raw data `EGAD00001000877` (the AOCS/ICGC accession). |

**⚠ Contamination trap for future analysts:** `GSE209964` (and therefore any cohort built on it, e.g.
`GSE292142` "Beyond BRCA deficiency") is the **AOCS cohort under a different accession**. Do not treat
these GEO IDs as independent — re-testing S on them is circular/overfit and is prohibited under the
standing integrity constraints.

## Forward path to a genuine independent holdout (already scripted)
Reaching bar (B) requires a controlled-access cohort obtained through proper authorization — this task
confirms there is no shortcut via the two provided credentials. The ready infrastructure:

1. **dbGaP `phs003152` — CPTAC HGSOC (n=242, WGS+RNA-seq, refractory-enriched).** Best independent
   expansion cohort for the S/Evo2 + genomic axes. Authenticated pull scripted at
   `scripts/pulls/pull_phs003152_cptac.sh` (runs after DAR approval; deliberately does not bypass
   authorization). **Action: submit the dbGaP DAR for phs003152.**
2. **EGA `EGAD00001000877` (AOCS/ICGC WGS+RNA-seq, 93 donors) — via ICGC DACO.** NOTE: this *is* AOCS;
   usable to formalize provenance / expand variant calls, **not** as a fresh holdout. Script:
   `scripts/pulls/pull_ega_aocs_icgc.sh`.
3. **CA-125/KELIM (DEFICIT-03):** trial-derived; no single public accession. Paths (PDS has no ovarian,
   so): Vivli or a GOG/NRG dbGaP phenotype set with serial CA-125. See
   `scripts/pulls/README_ca125_acquisition.md`.

## Integrity statement
- AOCS (incl. GEO/Synapse aliases `GSE209964`, `syn34616347`, `syn65463502`) and TCGA-OV are OBSERVED →
  excluded from any validation holdout.
- Authenticated access used only the user's own authorized credentials; no authorization was bypassed.
- No fabricated validated/predictive/clinical claim is made or implied by this acquisition.
- **Credential hygiene:** the credentials transited the working session and should be **rotated** by the
  user now that the sweep is complete.
