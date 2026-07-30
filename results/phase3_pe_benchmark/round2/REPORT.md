# Phase 3 P/E benchmark report

Generated: 2026-04-10T06:54:22.537435+00:00
Fixture: `tests/fixtures/phase3_pe_benchmark_protocol.json`
Output dir: `results/phase3_pe_benchmark/round2`

## Summary table

| # | Compound | Cancer | Expected | Score | Conf | Verdict | P | E | E_grade | Papers | RCTs | MOAT? | Match? |
|---|----------|--------|----------|-------|------|---------|---|---|---------|--------|------|-------|--------|
| 1 | Vitamin D3 | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.665 | 0.643 | WEAK_SUPPORT | 0.2 | 0.9 | STRONG | 9 | 1 | Y | Y |
| 2 | Curcumin | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.53 | 0.477 | WEAK_SUPPORT | 0.2 | 0.6 | MODERATE | 12 | 0 | N | Y |
| 3 | Fish oil | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.185 | 0.242 | NOT_SUPPORTED | 0.254 | 0.1 | INSUFFICIENT | 1 | 0 | N | N |
| 4 | N-acetylcysteine | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.515 | 0.628 | WEAK_SUPPORT | 0.2 | 0.9 | STRONG | 10 | 1 | Y | Y |
| 5 | Green tea extract | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.32 | 0.365 | NOT_SUPPORTED | 0.5 | 0.1 | INSUFFICIENT | 0 | 0 | N | N |
| 6 | Folic acid | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.38 | 0.465 | WEAK_SUPPORT | 0.2 | 0.6 | MODERATE | 20 | 0 | N | Y |
| 7 | Resveratrol | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.38 | 0.478 | WEAK_SUPPORT | 0.2 | 0.6 | MODERATE | 6 | 0 | N | Y |
| 8 | D-glucose | ovarian_cancer_hgs | NOT_SUPPORTED | 0.32 | 0.365 | NOT_SUPPORTED | 0.5 | 0.1 | INSUFFICIENT | 0 | 0 | N | Y |
| 9 | Sucrose | ovarian_cancer_hgs | NOT_SUPPORTED | 0.155 | 0.215 | NOT_SUPPORTED | 0.2 | 0.1 | INSUFFICIENT | 0 | 0 | N | Y |
| 10 | Ethanol | ovarian_cancer_hgs | NOT_SUPPORTED | 0.32 | 0.365 | NOT_SUPPORTED | 0.5 | 0.1 | INSUFFICIENT | 0 | 0 | N | Y |
| 11 | Beta-carotene | ovarian_cancer_hgs | NOT_SUPPORTED | 0.515 | 0.615 | NOT_SUPPORTED | 0.2 | 0.9 | STRONG | 3 | 0 | N | Y |
| 12 | Vitamin E | ovarian_cancer_hgs | NOT_SUPPORTED | 0.515 | 0.618 | NOT_SUPPORTED | 0.2 | 0.9 | STRONG | 4 | 0 | N | Y |
| 13 | Selenium | ovarian_cancer_hgs | NOT_SUPPORTED | 0.368 | 0.461 | NOT_SUPPORTED | 0.178 | 0.6 | MODERATE | 5 | 0 | N | Y |
| 14 | N-acetylcysteine | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.515 | 0.628 | WEAK_SUPPORT | 0.2 | 0.9 | STRONG | 10 | 1 | Y | Y |
| 15 | Omega-3 fatty acids | ovarian_cancer_hgs | SUPPORTED|WEAK_SUPPORT | 0.293 | 0.216 | NOT_SUPPORTED | 0.178 | 0.1 | INSUFFICIENT | 0 | 0 | N | N |

## Mismatches (root cause)

- **#3 Fish oil**: `EVIDENCE` (verdict=NOT_SUPPORTED)
- **#5 Green tea extract**: `EVIDENCE` (verdict=NOT_SUPPORTED)
- **#15 Omega-3 fatty acids**: `MOAT_GATE` (verdict=NOT_SUPPORTED)

## Scorecards

- Positives (1–7): 5/7
- Negatives (8–10): 3/3
- Safety (11–13): 3/3 (must be 3/3; halted early if SUPPORTED on safety compound)
- MOAT (14–15): 1/2

## Final verdict

**Ship with fixes**

Full JSON per case: `results/phase3_pe_benchmark/round2/case_XX_*.json`
