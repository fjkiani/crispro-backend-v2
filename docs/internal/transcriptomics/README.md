## Transcriptomics / RNA-seq (in-repo index)

This folder exists so backend-only agents (working in `crispro-backend-v2`) can see the RNA-seq inventory and the **product wiring truth** without relying on chat history.

- **Product wiring + brokenness report**: `PRODUCT_USAGE.md`
- **Inventory (source of truth)**: `RNASEQ_INVENTORY.yaml`

If you are hardening Therapy Fit, start from:
- `docs/audits/DECISION_LOG.md`
- `docs/audits/ISSUE_REGISTER.yaml`
- `tests/audit/test_ovarian_resistance_stack_contracts.py` (P0 closures pinned as xfail → flip to green)

