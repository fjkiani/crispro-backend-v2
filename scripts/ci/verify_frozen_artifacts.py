#!/usr/bin/env python3
"""Verify every frozen Zeta-Core v4 artifact before any test is allowed to run.

Required CI gate. Exits non-zero on any mismatch, missing file or unusable
artifact, so a corrupted or substituted reference artifact can never reach the
test phase and be reported as a pass.

Checks performed:
  1. the reference CDF file exists at the module-declared path;
  2. its raw file digest matches the committed ``.sha256`` sidecar;
  3. its raw file digest matches the constant pinned in the runtime module;
  4. its recomputed content digest matches the pinned content constant and the
     digest recorded inside the artifact itself;
  5. the artifact loads through the production loader with full checksum
     enforcement enabled.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.services.tumor_marker_kinetics import reference_cdf as rc  # noqa: E402


def _fail(message: str) -> None:
    print(f"ARTIFACT_INTEGRITY_FAIL: {message}")
    sys.exit(1)


def main() -> int:
    path = pathlib.Path(rc.artifact_path())
    if not path.is_file():
        _fail(f"reference artifact missing at {path}")

    raw = path.read_bytes()
    actual_file_digest = hashlib.sha256(raw).hexdigest()

    sidecar = path.with_suffix(path.suffix + ".sha256")
    if not sidecar.is_file():
        _fail(f"committed checksum sidecar missing at {sidecar}")
    sidecar_digest = sidecar.read_text().split()[0].strip()
    if sidecar_digest != actual_file_digest:
        _fail(
            "file digest disagrees with committed sidecar: "
            f"{actual_file_digest} != {sidecar_digest}"
        )

    pinned_file = rc.VENICE_PSA_REFERENCE_CDF_FILE_SHA256
    if actual_file_digest != pinned_file:
        _fail(
            "file digest disagrees with the pinned runtime constant: "
            f"{actual_file_digest} != {pinned_file}"
        )

    payload = json.loads(raw)
    recomputed_content = rc.content_digest(payload)
    pinned_content = rc.VENICE_PSA_REFERENCE_CDF_CONTENT_SHA256
    if recomputed_content != pinned_content:
        _fail(
            "recomputed content digest disagrees with the pinned constant: "
            f"{recomputed_content} != {pinned_content}"
        )
    recorded_content = payload.get("content_sha256")
    if recorded_content != recomputed_content:
        _fail(
            "content digest recorded inside the artifact disagrees with the "
            f"recomputation: {recorded_content} != {recomputed_content}"
        )

    try:
        loaded = rc.load_reference_cdf()
    except Exception as exc:  # noqa: BLE001 - CI must report the reason verbatim
        _fail(f"production loader refused the artifact: {type(exc).__name__}: {exc}")

    print(
        json.dumps(
            {
                "artifact": str(path.relative_to(REPO_ROOT)),
                "file_sha256": actual_file_digest,
                "content_sha256": recomputed_content,
                "n_reference": getattr(loaded, "n_reference", None),
                "loader": "load_reference_cdf() accepted the artifact",
                "status": "ARTIFACT_INTEGRITY_PASS",
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
