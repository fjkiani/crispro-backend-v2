# BriTROC ERBB2 bridge — split classification correction

Review-only tree. It corrects the classification of the bridge equivalence work. It does not
re-open the pooling decision, does not fit anything at n=140, does not tune a threshold, and
does not reuse the spent holdout. The audited bundle under
`analysis/britroc_subject_level_20260812/` is untouched; corrected copies of two of its files
are published here instead of edited in place.

## Permitted summary claim (verbatim, the only permitted summary claim)

> Pooling remains refused. Raw BAM parsing and bin counting reproduced the reference
> implementation exactly, but the production normalization and segmentation pipeline did not.
> The original bridge run therefore cannot establish that shallow-WGS assay resolution caused
> the holdout failure. The production implementation is non-equivalent to the declared
> QDNAseq/DNAcopy reference, and the biological failure mechanism remains unresolved.

## Eleven-field receipt

`07_verdicts/britroc_bridge_final_classification_receipt.json`

| field | value |
|---|---|
| pooling_decision | FAIL_POOLING_REFUSED |
| bam_reader_equivalence | PASS |
| raw_bin_equivalence | PASS |
| normalization_equivalence | FAIL |
| segmentation_equivalence | FAIL |
| erbb2_target_equivalence | FAIL |
| production_code_provenance | INCOMPLETE |
| execution_record_completeness | INCOMPLETE |
| biological_failure_mechanism | INDETERMINATE |
| n98_current_estimator | 0.7442307692307693 |
| denominator_verifiability | VERIFIED |

Two earlier verdicts are retired as superseded provenance with their original hashes: the
single `IMPLEMENTATION_EQUIVALENCE_INDETERMINATE` label, and the bundle's
`verdicts.IMPLEMENTATION_EQUIVALENCE: PASS`, which applied a pipeline-wide label to
parser-scoped evidence. Both are recorded non-operative; neither file in the bundle is edited.

## Layout

| path | contents |
|---|---|
| `01_extractor_provenance/` | recovered production extractor bytes, committed unmodified, plus its provenance record |
| `02_gate2_freeze/` | Gate 2 rebuild freeze (v2, operative) and the superseded v1, each with a sidecar |
| `03_divergence_and_rescore/` | rescored Gate 2 criteria, stage-of-first-divergence table, stage hashes, cause attribution |
| `04_chronology/` | chronology relabel and the enumerated reasons the execution record is incomplete |
| `05_n98_estimator/` | corrected n=140 refusal receipt and regenerated checksum list |
| `06_denominators/` | keyed-HMAC subject membership table and the identity proofs |
| `07_verdicts/` | eleven-field receipt and the decision table |
| `08_trace/` | per-sample stage metadata, ablations, seed replicates, main segment calls |
| `code/` | every generator in this tree, plus the R stage-trace driver |
| `tests/` | the repository test suite (pytest) and its environment lock |

## Pseudonymization

The 265-subject membership table uses keyed HMAC-SHA256 (256-bit random key) over the ASCII
decimal subject id, truncated to 16 hex characters. The key id is
`britroc-denominator-hmac-2026-08-13-v1`; the key itself is not committed to any repository.
The earlier unsalted SHA-256 table was dictionary-reversible (subject ids are small sequential
integers) and is removed. `06_denominators/item9_denominator_provenance.json` records the
method, the key fingerprint, proof that all 22 membership identities still reconcile, and the
absence scans for raw identifiers and deprecated digests.

## Tests versus validation assertions

The analytical counts quoted in this work — 72 Gate-2 comparisons, 22 denominator identities,
89 ledger lines — are VALIDATION_ASSERTIONS: integrity and consistency measurements over
artifacts, not a software test suite. The executable repository test suite lives in `tests/`
(stdlib + pytest only, pinned in `tests/requirements-lock.txt`) and checks sidecar integrity,
manifest completeness and accuracy, the eleven-field receipt, the permitted claim verbatim,
the supersession pair, denominator reconciliation against the published HMAC table, the freeze
hash, the n=98 supersession language, extractor provenance, and a structural prohibited-claim
scan. Run it from a clean clone with:

```
python3 -m pytest tests/ -v
```

## Verification

- Each primary artifact carries a `.sha256` sidecar: `sha256sum -c <file>.sha256`.
- `CHECKSUM_MANIFEST.txt` covers the whole tree except itself and `item11_delivery_gate.json`,
  which is written after it; both hashes are reported in the delivery message.
- `item11_delivery_gate.json` records the freeze-hash re-verification, sidecar verification,
  receipt integrity check and the forbidden-claim scan. The scan classifies a hit by JSON path
  or Python syntax-tree position, so a string listed as forbidden is not counted as an
  assertion of it.
- Several JSONs embed `generated_utc`, so their checksums are publication-dependent. The
  manifest is the record that fixes them, and it is generated last.
- The per-bin stage dumps are 308 MB and are not published. Their checksums are recorded in
  `08_trace/stages_csv_checksums_not_published.csv`.
