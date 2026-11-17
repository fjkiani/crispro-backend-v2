"""
Synthetic / unverified patient tables quarantined from Prophet ML ingest.

See: data/validation/ovarian_hibernation/quarantined_synthetic/MANIFEST.md
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

QUARANTINE_DIR_REL = (
    "data/validation/ovarian_hibernation/quarantined_synthetic"
)

SYNTHETIC_QUARANTINED_BASENAMES = frozenset(
    {
        "GSE131978_ARIEL2_PARP_Dormancy_Table.csv",
        "TCGA_OV_Master_Door_Senolytic_Table.csv",
    }
)


class SyntheticPatientTableQuarantinedError(ValueError):
    """Raised when code attempts to load a quarantined synthetic patient table."""


def quarantine_dir(backend_root: Optional[Path] = None) -> Path:
    root = backend_root or Path(__file__).resolve().parents[3]
    return root / QUARANTINE_DIR_REL


def is_quarantined_synthetic_basename(name: str) -> bool:
    return Path(name).name in SYNTHETIC_QUARANTINED_BASENAMES


def assert_path_not_quarantined_for_ingest(path: Path) -> None:
    if is_quarantined_synthetic_basename(path.name):
        raise SyntheticPatientTableQuarantinedError(
            f"{path.name} is quarantined (RNG/synthetic or unverified). "
            f"Do not ingest. See {QUARANTINE_DIR_REL}/MANIFEST.md"
        )


def filter_ingest_candidate_paths(paths: Iterable[Path]) -> list[Path]:
    """Drop quarantined basenames; never return Downloads hits for these files."""
    out: list[Path] = []
    for p in paths:
        if is_quarantined_synthetic_basename(p.name):
            continue
        out.append(p)
    return out