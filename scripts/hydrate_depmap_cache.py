#!/usr/bin/env python3
"""
Pre-download DepMap matrices into the local parquet cache.

Use on Render (shell) or locally when cache is corrupt / empty
("No columns to parse from file").

  cd oncology-coPilot/oncology-backend-minimal
  PYTHONPATH=. python3 scripts/hydrate_depmap_cache.py

Optional: set SL_DEPMAP_FORCE_REFRESH=1 before starting the API so the first
SL request clears *.parquet under depmap_cache_dir and re-downloads.
"""
from __future__ import annotations

import sys
from pathlib import Path

# Repo root: oncology-backend-minimal
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def main() -> int:
    from api.services.synthetic_lethality.v3.data.depmap_loader import (
        clear_depmap_cache_files,
        collect_depmap_cache_status,
        load_crispr_gene_effect,
        load_mutations,
        load_sample_info,
        write_depmap_hydration_meta,
    )

    n = clear_depmap_cache_files()
    print(f"Cleared {n} DepMap *.parquet file(s) under cache dir")
    print("Downloading CRISPR gene effect …")
    load_crispr_gene_effect()
    print("Downloading somatic mutations …")
    load_mutations()
    print("Downloading sample info …")
    load_sample_info()
    status = collect_depmap_cache_status()
    write_depmap_hydration_meta(
        trigger="scripts/hydrate_depmap_cache.py",
        files_summary=status.get("files"),
        extra={"overall_status": status.get("overall_status")},
    )
    print(
        f"DepMap hydration OK (CRISPR + mutations + sample_info). "
        f"depmap-status={status.get('overall_status')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
