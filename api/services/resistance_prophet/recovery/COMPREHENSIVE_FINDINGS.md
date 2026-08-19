# Track B comprehensive validation audit

## Direct conclusions

1. **518/52 does not reproduce.** No exact sample list or generating filter exists in accessible history; none of 18 prespecified populations reproduces both counts.
2. **The reported five-gene AUC does not reproduce.** Frozen-five LOCO AUC is 0.5363; the new full 14-gene model reaches 0.6357 but is not Track B v3.
3. **No candidate beats prevalence for probability prediction.** Full-14 Brier skill is -0.026; frozen-five is -0.013.
4. **The frozen five are unstable.** Fold-contained selection retains KEAP1, NF1 and TP53 in 5/5 folds; MFAP4 in 4/5; only MFAP4 and NF1 overlap the reported frozen five consistently.
5. **No deployable single-patient contract exists.** Platform can be predicted from five expression PCs with accuracy 0.935; held-out-cohort normalization cannot be reproduced from one patient.

## Clinical and biological findings

- Clinical-only LOCO AUC is 0.6716, higher than the 14-gene-only model, although its Brier skill is also negative.
- Clinical plus 14 genes reaches AUC 0.7034, but Brier skill worsens to -0.128.
- Strict-platinum full-14 AUC falls to 0.5605; Brier skill is -1.988.
- NF1 has the largest pooled expression difference; MFAP4 is heterogeneous; KRAS, CCNE1 and PTEN are not stable five-fold selections.
- The first expression PC explains 93.440% of variance, dominated by cohort/platform structure.

## Disposition

`TRACK_B_V3_RETIRED_IRREPRODUCIBLE`; `SUCCESSOR_MODEL_NOT_EARNED`; `CLINICAL_VALIDATION_NOT_ESTABLISHED`.
