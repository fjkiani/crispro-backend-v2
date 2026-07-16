from __future__ import annotations

import json
from pathlib import Path

try:
    # Preferred when executed as a module: python -m scripts.literature_mbd4.run_all
    from .extract import extract_all
    from .harvest import harvest_all
    from .normalize import normalize_all
except Exception:
    # Support direct execution: python scripts/literature_mbd4/run_all.py
    import sys

    here = Path(__file__).resolve()
    backend_root = here.parents[2]
    if str(backend_root) not in sys.path:
        sys.path.insert(0, str(backend_root))
    from scripts.literature_mbd4.extract import extract_all  # type: ignore
    from scripts.literature_mbd4.harvest import harvest_all  # type: ignore
    from scripts.literature_mbd4.normalize import normalize_all  # type: ignore


def main() -> None:
    backend_root = Path(__file__).resolve().parents[2]
    seed_yaml = backend_root / "scripts" / "literature_mbd4" / "seed_sources.yaml"
    out_root = backend_root / "data" / "literature_mbd4"
    out_root.mkdir(parents=True, exist_ok=True)

    run_manifest = harvest_all(seed_yaml_path=seed_yaml, out_root=out_root)
    extraction = extract_all(backend_root=backend_root, seed_yaml_path=seed_yaml, data_root=out_root)
    normalization = normalize_all(data_root=out_root)

    print(
        json.dumps(
            {
                "harvest": run_manifest,
                "extraction": {"table_count": extraction.get("table_count")},
                "normalization": normalization,
            },
            indent=2,
            sort_keys=True,
        )
    )
    print(f"\nDownloaded into: {out_root / 'raw'}")
    print(f"Parsed tables into: {out_root / 'parsed'}")
    print(f"Harvest manifest: {out_root / 'out' / 'harvest_run_manifest.json'}")
    print(f"Extraction index: {out_root / 'out' / 'extraction_index.json'}")
    print("\nUnified outputs written under: data/literature_mbd4/out/")


if __name__ == "__main__":
    main()

