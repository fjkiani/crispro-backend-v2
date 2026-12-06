---
name: neuro-asd-biological-truth-gate
description: >-
  Enforce neurodevelopmental and autism (ASD) biological safety guardrails for
  variant interpretation, ion-channel GoF vs LoF polarity gating, ASO/CRISPRa
  dosage-ceiling design, and cortical expression proxies. Use whenever analyzing
  SFARI/ASD genes (SCN2A, SCN1A, SHANK3, SYNGAP1, CHD8, MECP2, PTEN, CREBBP,
  KCNQ2, GRIN2B, UBE3A), designing neuro-therapeutics, or prioritizing ASD
  targets.
---

# Neurodevelopmental & ASD Biological Truth Gate

## Hard Biological Laws (Fail-Closed — Clinical Harm Prevention)

1. **Ban Cancer-Line Cortical Proxies (`BAN_DEPMAP_BRAIN_PROXY`).**
   - **NEVER** use DepMap/CCLE CNS glioma, glioblastoma, medulloblastoma, or neuroblastoma tumor cell lines (`OmicsExpression`, `CRISPRGeneEffect`) as evidence of developing human cortical expression, synaptic essentiality, or postnatal neuronal biology.
   - **REQUIRED:** Cortical expression and isoform usage MUST cite human developing brain datasets: **BrainSpan** (fetal–adult neocortex), **GTEx Brain** (Cortex / Frontal Cortex BA9 / Cerebellum), **PsychENCODE / human cortical scRNA-seq**, or **human iPSC-derived cortical neurons**. DepMap CNS lines may ONLY be cited as an explicit negative/off-target comparison labeled `NON_NEURONAL_TUMOR_PROXY`.

2. **Ion-Channel GoF vs LoF Polarity Gate (`BAN_UNSIGNED_POLARITY`).**
   - Applies to **all** voltage-gated and ligand-gated neurodevelopmental ion channels: `SCN2A`, `SCN1A`, `SCN8A`, `KCNQ2`, `KCNQ3`, `GRIN2A`, `GRIN2B`, `CACNA1C`, `GABRB3`.
   - **NEVER** infer Gain-of-Function (`GoF`) vs Loss-of-Function (`LoF`) from unsigned sequence disruption (`|ΔSAE|`, CADD, REVEL, AlphaMissense magnitude, or phyloP conservation alone). Unsigned magnitude ONLY tells you *damaging*, NOT *direction*.
   - Giving a sodium-channel blocker (or knockdown ASO) to an `SCN2A` **LoF** ASD patient worsens seizures/neurodevelopment; giving a CRISPRa/rescue ASO to an `SCN2A` **GoF** neonatal-epilepsy patient is **clinically dangerous**.
   - **REQUIRED:** Every ion-channel missense variant MUST carry an explicit `polarity_call` (`GoF`, `LoF`, `Mixed`, or `POLARITY_UNCLEAR`) backed by **at least one** directional source:
     - Whole-cell patch-clamp electrophysiology (peak current, V1/2 activation/inactivation, persistent current `I_NaP`, window current) with PMID, OR
     - Validated structural domain mapping (e.g., S4 voltage sensor, DIII-DIV IFM inactivation gate, pore-lining S5-S6 selectivity filter) + clinical seizure-onset age (<3 months DEE = GoF prior; >12 months ASD/late-onset = LoF prior) explicitly flagged as `DOMAIN_CLINICAL_PRIOR_NOT_PATCHCLAMP`.
   - If neither exists → MUST output `POLARITY_UNCLEAR` and **BLOCK** modality recommendation (`THERAPY_MODALITY_BLOCKED_PENDING_POLARITY`).

3. **Dosage-Ceiling & Duplication Toxicity Gate (`BAN_UNCAPPED_CRISPRA`).**
   - Applies to all triplosensitive / duplication-syndrome ASD genes: `MECP2` (MECP2 duplication syndrome), `SHANK3` (22q13.3 duplication), `SYNGAP1`, `UBE3A` (15q11-q13 dup15q), `RAI1`, `PTEN`, `FOXP1`, `CHD8`.
   - **NEVER** recommend a CRISPRa promoter/enhancer activator or poison-exon-skipping ASO without:
     1. Explicit physiological dosage window (`target_fold_change`, e.g., `1.3x–1.8x` WT allele rescue to restore `~1.0x` total protein, NEVER unbounded `>2.0x` overexpression),
     2. Endogenous cis-regulatory feedback or poison-exon self-limiting architecture (e.g., TANGO / unproductive-splicing ASO where ceiling is naturally capped by endogenous transcript level),
     3. Genome-wide off-target count (`<=3` mismatches via Cas-OFFinder / minimap2 / Bowtie) and R-loop / chromatin-accessibility check in human cortical neurons (NOT K562/HepG2 ENCODE alone).

4. **Canonical GRCh38 + Coding Strand + Isoform Lock.**
   - Every ASD gene variant or ASO/sgRNA target MUST specify: GRCh38 chromosome, 1-based position, REF/ALT verified against GRCh38 FASTA, coding strand (`+1` for `SHANK3`, `SCN2A`, `SYNGAP1`, `PTEN`; `-1` for `CHD8`, `MECP2`, `CREBBP`), and **MANE Select** / brain-expressed RefSeq transcript ID (e.g., `SCN2A` adult vs neonatal mutually exclusive **exon 5N vs 5A** must be explicitly disambiguated!).

## Mandatory Execution Steps

### Step 1 — Export Candidate Targets / Variants CSV
Include columns:
`gene,variant_or_target,hg38_coord,strand,mane_transcript,expression_source,polarity_call,polarity_evidence_source,modality_proposed,duplication_ceiling_check,off_target_verified`

### Step 2 — Run the Neuro Biological Truth Validator

```bash
python3 scripts/verify_neuro_biology_gate.py \
  --table /path/to/neuro_candidates.csv \
  --out /path/to/neuro_truth_gate.json
```

- Exit `0` (`PASS`): Zero biological safety violations.
- Exit `1` (`REJECT`): **HARD STOP.** Do not output therapeutic recommendations until every flagged biological violation is fixed or blocked as `POLARITY_UNCLEAR`.

### Step 3 — Forced Biological Safety Table in Final Reply

| Gene | Variant / Locus | Polarity Call + Source | Expression Source | Dosage Ceiling / Safety Gate | Modality Verdict | Conf (H/M/L) |
|---|---|---|---|---|---|---|

## Depth Checklist

| # | Gate | Status |
|---|---|---|
| 1 | Zero DepMap/CCLE tumor lines used as developing cortex proxies | |
| 2 | All ion-channel variants have directional polarity source or `POLARITY_UNCLEAR` + blocked modality | |
| 3 | All dosage-sensitive genes (`MECP2`, `SHANK3`, `SYNGAP1`, `UBE3A`, `PTEN`, `CHD8`) have explicit dosage ceiling check | |
| 4 | GRCh38 coordinates, strand (`+1`/`-1`), and brain MANE/exon isoform locked | |
| 5 | `scripts/verify_neuro_biology_gate.py` exited `0` | |
