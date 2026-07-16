"""
Root pytest configuration (W3).

The repo contains many standalone operational scripts named ``test_*.py`` under
non-suite directories (``scripts/``, ``cohort_validation/``, ``*_validation/``,
top-level demos, ``.venv``). Several execute logic at import time and call
``sys.exit(...)``, which crashes pytest **collection** with INTERNALERROR and
blocks the entire regression gate (observed in W1).

These are NOT part of the pytest suite. We confine collection to the real test
tree (``tests/``) plus any in-package unit tests under ``api/``, and ignore the
operational-script directories. This changes NO production or test logic — it
only makes the gate collectable and deterministic.
"""
import os

# Directories/paths that contain non-suite ``test_*.py`` scripts (many call
# sys.exit at import). Globs are relative to this conftest's directory.
collect_ignore_glob = [
    ".venv/*",
    "scripts/*",
    "cohort_validation/*",
    "dosing_guidance_validation/*",
    "biomarker_enriched_cohorts/*",
    "therapy_fit_validation/*",
    "resistance_validation/*",
    "brenus_diligence/*",
    # top-level standalone demos (not suite tests)
    "test_doctor_portal.py",
    "test_holistic_ayesha.py",
    "test_pet_scan_parse.py",
    # standalone API-key diagnostic that sys.exit(1)s at import when COHERE_API_KEY
    # is absent (always absent in CI/sandbox) — not a pytest module.
    "tests/test_cohere_with_key.py",
]

# Make the repo root importable for the `api` package during collection.
os.environ.setdefault("PYTHONHASHSEED", "0")
