#!/usr/bin/env bash
# Track B public cohort acquisition, step 1: fetch and install the pinned
# official Bioconductor source tarball for curatedOvarianData.
#
# Pinned deliberately to the Bioconductor release that matches the R runtime
# (R 4.4.3 -> Bioconductor 3.20 -> curatedOvarianData 1.44.0). Installing the
# current-release build (1.50.0) would require R 4.6 and would silently change
# the data snapshot, so the version is not floated.
#
# Nothing here reaches GEO. GEO is used only as an independent cross-check in
# step 3; the expression values come exclusively from the package.
set -euo pipefail

PKG_VERSION="${PKG_VERSION:-1.44.0}"
BIOC_VERSION="${BIOC_VERSION:-3.20}"
TARBALL="curatedOvarianData_${PKG_VERSION}.tar.gz"
URL="https://bioconductor.org/packages/${BIOC_VERSION}/data/experiment/src/contrib/${TARBALL}"

SRC_DIR="${SRC_DIR:-/workspace/tb_src}"
R_LIB="${R_LIB:-/workspace/.Rlib}"
OUT_DIR="${OUT_DIR:-/workspace/tb_out}"

mkdir -p "$SRC_DIR" "$R_LIB" "$OUT_DIR"
export R_LIBS_USER="$R_LIB"

echo "[1/4] HEAD $URL"
curl -sSL -I --max-time 120 "$URL" \
  | grep -Ei '^HTTP|content-length|last-modified' \
  | tee "$OUT_DIR/package_http_headers.txt"

echo "[2/4] download"
if [ ! -f "$SRC_DIR/$TARBALL" ]; then
  curl -sSL --fail --max-time 3600 -o "$SRC_DIR/$TARBALL" "$URL"
fi

echo "[3/4] checksum"
SIZE=$(stat -c '%s' "$SRC_DIR/$TARBALL")
SHA=$(sha256sum "$SRC_DIR/$TARBALL" | awk '{print $1}')
FETCHED_AT=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '%s  %s\n' "$SHA" "$TARBALL" > "$OUT_DIR/package_source.sha256"
cat > "$OUT_DIR/package_source.json" <<JSON
{
  "package": "curatedOvarianData",
  "package_version": "${PKG_VERSION}",
  "bioconductor_version": "${BIOC_VERSION}",
  "source_url": "${URL}",
  "tarball": "${TARBALL}",
  "bytes": ${SIZE},
  "sha256": "${SHA}",
  "downloaded_at_utc": "${FETCHED_AT}",
  "install_from": "official Bioconductor source contrib (no mirror, no GitHub fork)"
}
JSON
cat "$OUT_DIR/package_source.json"

echo "[4/4] install into $R_LIB"
if ! Rscript -e 'quit(status = !("curatedOvarianData" %in% rownames(installed.packages())))' >/dev/null 2>&1; then
  R CMD INSTALL --library="$R_LIB" --no-byte-compile "$SRC_DIR/$TARBALL"
fi
Rscript -e 'cat("installed curatedOvarianData", as.character(packageVersion("curatedOvarianData")), "\n")'
