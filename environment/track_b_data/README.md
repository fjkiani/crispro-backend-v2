# Environment pins - Track B public-cohort acquisition

Machine-readable pins live in `versions.json`. Captured `sessionInfo()` output lives in
`R_sessionInfo.txt` (base R) and `R_sessionInfo_with_package.txt` (with `curatedOvarianData`
attached, which is the state used for extraction).

## Summary

| Component | Pin |
|---|---|
| R | 4.4.3 (2025-02-28), `x86_64-conda-linux-gnu` |
| Bioconductor | 3.20 (BiocManager 1.30.27) |
| curatedOvarianData | 1.44.0 |
| Biobase | 2.66.0 |
| BiocGenerics | 0.52.0 |
| jsonlite | 1.8.9 |
| digest | 0.6.39 |
| Python | 3.11.13 |
| pandas | 3.0.5 |
| pyarrow | 21.0.0 |

## Upstream source

```
https://bioconductor.org/packages/3.20/data/experiment/src/contrib/curatedOvarianData_1.44.0.tar.gz
bytes           400072625
sha256          692394c66d501b0630678ce9a1ea54e4a6d0c5e8947efa807f65d61876d88036
Last-Modified   Thu, 24 Apr 2025 17:22:05 GMT
downloaded_at   2026-08-14T18:56:35Z
```

The tarball itself is **not committed** (400 MB, not Git-safe). Its checksum is pinned in
`versions.json` and in `data/track_b_public_v1/SOURCE_CHECKSUMS.sha256`, so a re-download can be
verified byte-for-byte before use.

Bioconductor 3.20 was chosen because it is the release whose `curatedOvarianData` build matches
R 4.4.3. The version was pinned, not floated: Bioconductor 3.23 ships curatedOvarianData 1.50.0
but requires R 4.6, which would change the extracted values' provenance.

`curl` against Bioconductor redirects (HTTP 302); use `-L`.

## Regeneration

```bash
export R_LIBS_USER=/workspace/.Rlib OUT_DIR=/workspace/tb_out
bash    scripts/track_b_data/01_acquire_package.sh
Rscript scripts/track_b_data/02_extract_cohorts.R
python3 scripts/track_b_data/03_geo_crosscheck.py
python3 scripts/track_b_data/04_build_derived.py
python3 scripts/track_b_data/05_validate.py
```

Step 03 requires outbound network access to NCBI GEO. Steps 04 and 05 are offline and
deterministic given the step 02 outputs.
