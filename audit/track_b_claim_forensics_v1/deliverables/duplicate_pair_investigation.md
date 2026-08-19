# Workstream E — Package-Wide Duplicate-Pair Investigation

Consumes `1e3fbafd78edcfdbe74953cf6f3f1832295c39a2` (byte-unchanged). RESEARCH USE ONLY.

**Token: `CANONICAL_BLACKLIST_ACCEPTED_ON_PACKAGE_AUTHORITY_NOT_INDEPENDENTLY_VERIFIED`**

## Scope

PACKAGE-WIDE counterpart search: 26 blacklisted GSE17260 samples vs all 30 curatedOvarianData esets (4,411 samples). The earlier five-cohort audit was within-scope only and is NOT described as package-wide anywhere in this deliverable.

## Blacklist source

- `patientselection.config`: 292 IDs / 11 studies; 26 in GSE17260.
- The config names samples to REMOVE but never names the retained counterpart — no pairing information exists in the package.

## Channel results

1. **ID aliasing:** 0 hits (GSM / alt_sample_name / unique_patient_ID across esets).
2. **Metadata matching:** see per-sample table (>=6 fields, >=90% agreement threshold).
3. **Expression fingerprints:** max cross-study Spearman observed = 0.463; same-sample re-deposition would exceed ~0.8.
4. **Null:** per-pair null-max medians span 0.039–0.227.
5. **PMID overlap:** GSE17260 = PMID 20300634; other esets with same PMID: NONE.

## Per-sample verdicts

| query | verdict | best eset | best sample | r | emp. p | 2nd eset (r) | meta support |
|---|---|---|---|---|---|---|---|
| GSM432225 | NO_COUNTERPART_FOUND | GSE32063 | GSM795126 | 0.340 | 0.059 | GSE9891 (0.208) | no |
| GSM432234 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM794868 | 0.293 | 0.200 | TCGA.RNASeqV2 (0.200) | no |
| GSM432235 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238250 | 0.212 | 0.624 | GSE32062.GPL6480 (0.112) | no |
| GSM432259 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238249 | 0.327 | 0.200 | GSE12418 (0.229) | no |
| GSM432265 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238191 | 0.374 | 0.153 | GSE12418 (0.244) | no |
| GSM432274 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238172 | 0.278 | 0.306 | GSE12418 (0.163) | no |
| GSM432277 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM794900 | 0.251 | 0.294 | GSE51088 (0.217) | no |
| GSM432284 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238238 | 0.199 | 0.659 | GSE49997 (0.178) | no |
| GSM432287 | NO_COUNTERPART_FOUND | GSE12470 | GSM312147 | 0.287 | 0.059 | GSE32062.GPL6480 (0.271) | no |
| GSM432290 | CANDIDATE | GSE32062.GPL6480 | GSM794959 | 0.463 | 0.012 | TCGA.RNASeqV2 (0.367) | no |
| GSM432291 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238241 | 0.185 | 0.765 | GSE32062.GPL6480 (0.185) | no |
| GSM432293 | NO_COUNTERPART_FOUND | GSE12470 | GSM312150 | 0.239 | 0.118 | GSE32062.GPL6480 (0.230) | no |
| GSM432296 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238214 | 0.263 | 0.377 | GSE12418 (0.118) | no |
| GSM432298 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238182 | 0.139 | 0.953 | GSE12418 (0.103) | no |
| GSM432301 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238211 | 0.147 | 0.953 | GSE49997 (0.104) | no |
| GSM432303 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238309 | 0.247 | 0.412 | GSE49997 (0.188) | no |
| GSM432305 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM795050 | 0.304 | 0.200 | GSE12470 (0.281) | no |
| GSM432308 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238220 | 0.353 | 0.153 | GSE32062.GPL6480 (0.306) | no |
| GSM432311 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238268 | 0.194 | 0.706 | GSE12418 (0.159) | no |
| GSM432313 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238164 | 0.374 | 0.153 | GSE12418 (0.181) | no |
| GSM432314 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM795109 | 0.311 | 0.188 | GSE9891 (0.251) | no |
| GSM432315 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM795110 | 0.243 | 0.318 | GSE12470 (0.209) | no |
| GSM432318 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238282 | 0.232 | 0.482 | GSE32062.GPL6480 (0.220) | no |
| GSM432319 | NO_COUNTERPART_FOUND | GSE51088 | GSM1238179 | 0.352 | 0.153 | GSE32062.GPL6480 (0.309) | no |
| GSM432322 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM795117 | 0.231 | 0.341 | GSE51088 (0.153) | no |
| GSM432328 | NO_COUNTERPART_FOUND | GSE32062.GPL6480 | GSM795122 | 0.285 | 0.235 | TCGA (0.253) | no |

## Token rationale

No blacklisted sample shows a cross-study expression fingerprint anywhere near the same-sample regime (max observed 0.463 vs same-platform null max median 0.178; same-sample re-deposition would exceed ~0.8). No ID aliasing hits. No shared-PMID eset. The package's canonical blacklist therefore CANNOT be independently verified from shipped data: the config asserts duplication without naming counterparts, and the package ships no channel that would identify them. Both populations (FCI n=694, CAN n=668) are retained and reported side by side, exactly as v1.1 prescribes.
