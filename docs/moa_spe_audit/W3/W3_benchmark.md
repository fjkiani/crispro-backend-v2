# W3 — Benchmark Fixtures, Counterfactuals, Negative Controls, Determinism

Branch: `W3_benchmark`  ·  Worker: worker-2  ·  Scope: **tests + conftest only, ZERO production code modified**

## 1. Pytest collection repaired (pre-existing INTERNALERROR)

**Before:** the repo could not be collected by pytest at all — `sys.exit(...)` at module import in standalone scripts named `test_*.py` (under `scripts/`, `cohort_validation/`, and `tests/test_cohere_with_key.py`) crashed collection with `INTERNALERROR> SystemExit`. This is the same class of defect first seen in W1 (`tests/trials/` scripts).

**Fix (no logic changed):**
- Converted the two `tests/trials/` harness scripts from print/`sys.exit` into **real pytest modules** (assertions preserved 1:1). Added `tests/trials/__init__.py`.
- Added a root `conftest.py` with `collect_ignore_glob` confining collection to the real suite and excluding operational-script directories + the single in-`tests/` API-key diagnostic (`test_cohere_with_key.py`, which `sys.exit(1)`s when `COHERE_API_KEY` is absent).

**After:** `pytest tests/ --collect-only` → **0 INTERNALERROR**, 917 tests collected (3 unrelated pre-existing collection errors from missing files/deps in 3 specific modules).

Receipt: `evidence/collection_repair_receipt.txt`.

## 2. `tests/trials/` conversion (29 tests)

Precise identification of the true collection killers was done by importing every `tests/**/test_*.py` in isolation and catching `SystemExit` — only 1 file inside `tests/` actually exits at import; the broad `grep sys.exit` was misleading (most are guarded by `if __name__=="__main__"`).

- `test_patient_vector_translator.py` (21 tests): single-axis mutation/biomarker mappings; IO/immune biomarker logic (MSI-H→io≥0.9, MSS→io=0, PD-L1<1%→io=0, PD-L1 50%→io≥0.8, PD-L1 20%→io≈0.4); unknown/empty conservatism; canonical CRC MSS profile (mapk≥0.9, rss>0, io=0).
- `test_mechanism_matcher.py` (8 tests): PATH A math == the SIGNED ranker `_calculate_weighted_fit` (max diff <1e-9 over seeded random vectors); **PATH A ≠ cosine**; elite registry loads exactly 144; canonical MSS profile ranks mapk/rss NOT io; MSI-H profile ranks io.

Both scripts **passed as scripts before conversion** (exit 0) — no failing test was silently converted to passing.

## 3. Predeclared benchmark (`test_w3_moa_spe_benchmark.py`, 28 tests)

Drives the **real production scoring path** on two surfaces:
- **Surface A** — `mechanism_matcher.match_patient_to_trials()` (PATH A over the 144-trial elite registry).
- **Surface B** — `MechanismFitRanker.rank_trials()` (production ranker: `combined = 0.7·eligibility + 0.3·mechanism_fit`, eligibility gate ≥0.60, fit gate ≥0.30).

Patient vectors come from the real `translate_profile()` — fixtures are declared as **clinical profiles**, not hand-built vectors.

### 3.1 Predeclared fixtures + measured top-3 (receipt: `evidence/benchmark_fixtures_receipt.json`)

| Fixture | Profile | Patient vector (nonzero) | Top-3 (trial : fit : axis) | IO invariant |
|---------|---------|--------------------------|----------------------------|--------------|
| crc_mss | KRAS G12D + TP53, MSS, PD-L1<1% | mapk=1.0, rss=0.8 | NCT03785249:1.0:mapk · NCT04616183:1.0:mapk · NCT05009836:1.0:mapk | io absent ✔ |
| msi_high | TP53, MSI-H, PD-L1 60% | io=0.9, rss=0.8 | NCT07405086:0.9:io · NCT03771651:0.9:io · NCT03113487:0.9:io | io present ✔ |
| brca_hrd | BRCA1, MSS, PD-L1<1% | ddr=1.0 | NCT02659241:1.0:ddr · NCT03579316:1.0:ddr · NCT03943173:1.0:ddr | io absent ✔ |
| her2_amp | HER2 amplified, MSS, PD-L1<1% | her2=0.9 | NCT04274426:0.9:her2 · NCT04928261:0.9:her2 · NCT05346224:0.9:her2 | io absent ✔ |

`fixtures_sha256 = fcc8f5168fbda94de1e0f09634fa951b5b7b9785d917ecf885f43babcaa757cc` (determinism anchor).

### 3.2 Counterfactuals (flip exactly one input)
- **MSS→MSI-H** (mutations fixed): io absent → io present. ✔
- **PD-L1 dose-response**: io(<1%)=0 ≤ io(20%)=0.4 ≤ io(50%) — monotonic non-decreasing. ✔
- **Add KRAS to TP53**: mapk strictly increases. ✔

### 3.3 Negative controls (scorer must NOT fabricate signal)
- Empty profile → zero vector (`is_zero`). ✔
- Zero patient vector → all matches fit=0.0 (no fabricated high-fit). ✔
- All-zero trial vector → PATH A fit = 0.0 (divide-by-zero guarded). ✔
- Unknown gene → zero + tracked in `unmapped_tokens`. ✔

### 3.4 Determinism
- Repeated runs identical per fixture. ✔
- **Invariant to registry insertion order** (shuffle → identical (trial,score) set). ✔
- Production ranker invariant to input trial ordering. ✔
- Identical across **process restarts** (fresh interpreters, `PYTHONHASHSEED=0`). ✔

### 3.5 Benchmark discriminating-power (mutation test)
Verified the benchmark is **not theater**:
- If PATH A were replaced by cosine, the "PATH A ≠ cosine" assertion would fail (`|patha−cos|`→0). Real gap measured: path_a=1.0000 vs cosine=0.9331.
- The io-suppression negative controls are **non-vacuous**: a pure-io patient DOES return io matches (io axis reachable), so io's *absence* in io-negative fixtures is a meaningful negative.

## 4. Consolidated W3 gate

`pytest tests/trials/ tests/test_clinical_convergence.py` → **68 passed** (29 converted + 28 benchmark + 11 clinical convergence), no network.

## 5. Notes handed forward
- 3 modules still error at collection for unrelated reasons (missing fixture files / optional deps): `tests/integration/test_sporadic_gates_full_suite.py`, `tests/agent_2_refresh/test_endpoint.py`, `tests/design/test_spacer_efficacy.py`. Environmental, not sys.exit — left for env provisioning, not a scoring defect.
- Network-dependent integration tests (`ConnectError` when no live server) remain out of the logic gate by design.
