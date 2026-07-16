# Hypoxia Signature Agreement Report

**Generated:** 2026-01-03T05:42:32.857100Z
**Study:** ov_tcga_pan_can_atlas_2018
**Expression Profile:** ov_tcga_pan_can_atlas_2018_rna_seq_v2_mrna_median_all_sample_Zscores

## Summary

- **Total Patients:** 203
- **Expression Format:** Z-scores (already normalized)

## Signature Definitions

### WINTER
- **Genes:** VEGFA, SLC2A1, PGAM1
- **Formula:** z-score proxy (mean of z-scores) - NOTE: not true log2 mean
- **Computed for:** 300 patients

### OV8
- **Genes:** AKAP12, ALDOC, ANGPTL4, CITED2, ISG20, PPP1R15A, PRDX5, TGFBI
- **Formula:** sum of z-scores (already z-scored)
- **Computed for:** 300 patients

### BUFFA
- **Genes:** ADM, AK3, ALDOA, ALDOC, ANGPTL4, ANKRD37, BNIP3, C4orf14, CDKN3, COL5A1, DDIT4, DUSP1, ENO1, ENO2, FAM162A, GAPDH, GPI, HILPDA, HK1, HK2, IER3, IGFBP1, IGFBP3, JUN, LDHA, LOXL2, MIF, MT1E, MT2A, NDRG1, NDST1, P4HA1, PDK1, PFKFB3, PFKL, PGK1, PGM1, PLOD2, PPFIA4, SLC2A1, SLC2A3, SLC2A5, SRPX, STC1, STC2, TFRC, TPI1, TPST1, VEGFA, VHL, WSB1
- **Formula:** mean of z-scores (ssGSEA proxy)
- **Computed for:** 300 patients
- **Missing Genes:** C4orf14

## Comparisons

### WINTER
- **Patients Compared:** 202
- **Pearson r:** 0.520 (p=0.0000)
- **Spearman r:** 0.495 (p=0.0000)
- **Mean Difference:** -9.039
- **Std Difference:** 14.207

### BUFFA
- **Patients Compared:** 202
- **Pearson r:** 0.660 (p=0.0000)
- **Spearman r:** 0.671 (p=0.0000)
- **Mean Difference:** -10.616
- **Std Difference:** 13.240

## Notes

- Expression data from cBioPortal is already z-scored
- Winter signature uses z-score proxy (not true log2 mean) due to data format
- OV8 and Buffa signatures use z-scores directly
