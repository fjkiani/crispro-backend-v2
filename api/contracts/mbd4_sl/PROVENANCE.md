# MBD4-LOF SL Evidence Pack — Provenance

**Framework version:** 1.0.0 · RUO (Research Use Only)
**Anchor module:** `github.com/fjkiani/Synthetic-Lethality` :: `00-mbd4-manuscript/mbd4_parp_response`

## Regenerate this pack

```
python3 build_mbd4_sl_framework.py \
  --module-root <path-to>/00-mbd4-manuscript/mbd4_parp_response \
  --out <out-dir>
```

`build_mbd4_sl_framework.py` is self-contained (no hardcoded paths) and
self-validating (`validate()` raises on drift). `test_mbd4_sl_framework.py`
carries 13 tests (all pass).

## Committed pack MD5 (frozen snapshot)

| File | MD5 |
|---|---|
| `mbd4_sl_evidence.json` | `9501ee5d26e4f5e0a0578b0206737f0b` |
| `MBD4_AXIS_DRUG_SL_MAP.csv` | `70f0493c7216f4ed41524f06c5df6cdf` |
| `mbd4_sl_evidence.csv` | `ff510acf1c0094f83cebf1343b30a443` |
| `MBD4_ARCHETYPE_AXIS_MAP.csv` | `0ce6434337dbe98d2ab2b6e1d95031bf` |

**Reproducibility note:** the 3 CSVs regenerate byte-identical. The JSON
regenerates byte-identical **except** the `generated_utc` field (a wall-clock
timestamp), by design; all substantive content is stable. Verify with a
timestamp-excluded JSON compare, not a raw MD5, when re-running.

## Source receipts (MD5-pinned, read from the anchor module)

| Receipt | MD5 |
|---|---|
| `canonical_atr_wee1_rerun.json` | `70e1c5e428e61af462addeb1f73176e3` |
| `parp_axis_expression_MANUSCRIPT_RECEIPT.json` | `f7772eaa5db67183cdc385b62b4bcd87` |
| `parp1_parpi_spearman_MANUSCRIPT_RECEIPT.json` | `9e941010112cb90d66d69547d8ed91c9` |
| `sl_agent_mbd4_lof_standalone.json` | `e906890054be6658d677f24f02cc8353` |

*RUO — Not cleared for clinical decision-making.*
