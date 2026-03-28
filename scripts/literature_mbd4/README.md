## MBD4 literature cohort harvester (RUO)

This folder contains a small, deterministic pipeline that:

- discovers and downloads **all supplementary materials** it can find for a seed list of papers (PMC + publisher pages)
- parses XLS/XLSX/CSV/TSV (and best-effort PDF text/tables)
- normalizes rows into a unified, de-identified schema for MBD4 / RNF144A→PARP1 evidence

### Outputs

Written to `oncology-coPilot/oncology-backend-minimal/data/literature_mbd4/out/`:

- `mbd4_literature_cohort_raw.csv`
- `mbd4_literature_cohort_clean.csv`
- `mbd4_literature_summary.json`
- `rnf144a_parp1_cell_lines_raw.csv`
- `rnf144a_parp1_cell_lines_clean.csv`
- `rnf144a_parp1_summary.json`

### Run

From `oncology-coPilot/oncology-backend-minimal/`:

```bash
python3 -m scripts.literature_mbd4.run_all
```

You can edit seeds in `seed_sources.yaml`.

### Notes

- **RUO**: This is research-only harvesting of published supplementary materials. It stores only paper-local IDs.
- PDF extraction is best-effort. When publisher supplements are PDFs only, the pipeline preserves the PDF and also emits extracted text + any detected table-like blocks.

