# MoA Registry Rebuild Log
- Pre-fix: `/Users/fahadkiani/Desktop/development/crispro-backend-v2/api/resources/trial_moa_vectors.json`
- Pre-fix sha256: `8574e88168712239ba9a50cd1fce1ba6a2f68aba442b82b9e0372b9e6a7a709c`
- CLEAN: `/Users/fahadkiani/Desktop/development/crispro-backend-v2/api/resources/trial_moa_vectors.CLEAN.json` sha256 `c7d904652c3c5abae80ad501e9c0a4297f265f9d10bebc99c1103891dc9d4c49`
- KEEP (hard_real): **13**
- Quarantined NCT count: 596

## Counts
- hard_real: 13
- soft_real: 153
- keyword_42: 42
- empty: 346
- non_oncology: 55
- total: 609
- nct_suffix_79_fraction: 379/609 = 0.6223

## KEEP NCT + source provenance
### NCT01000259
- source: `manual_intelligence_report`
- title: Study of Tumor Tissue Samples From Patients Who Have Undergone Surgery for Advanced Stage III or Stage IV Ovarian Epithelial Cancer
- reviewed_by: Zo
- tagged_at: 2025-01-13T12:00:00Z
- provenance.intelligence_report: .cursor/ayesha/zo_intelligence_reports/INTELLIGENCE_NCT01000259_TOP_TIER.md
- provenance.extraction_method: manual_review
- provenance.primary_moa: VEGF Angiogenesis Inhibition (Bevacizumab)
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.9}`

### NCT02595892
- source: `retroactive_validation`
- title: Gemcitabine Hydrochloride Alone or With M6620 in Treating Patients With Recurrent Ovarian, Primary Peritoneal, or Fallopian Tube Cancer
- reviewed_by: Zo/CrisPRO
- tagged_at: 2026-02-22T19:11:00Z
- provenance.primary_moa: ATR inhibitor (berzosertib/M6620) + gemcitabine
- moa_vector: `{"ddr": 0.9, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.75, "vegf": 0.0}`

### NCT02655016
- source: `manual_intelligence_report`
- title: A Study of Niraparib (GSK3985771) Maintenance Treatment in Participants With Advanced Ovarian Cancer Following Response on Front-Line Platinum-Based Chemotherapy
- reviewed_by: Zo
- tagged_at: 2025-01-13T12:00:00Z
- provenance.intelligence_report: .cursor/ayesha/zo_intelligence_reports/INTELLIGENCE_NCT02655016_TOP_TIER.md
- provenance.extraction_method: manual_review
- provenance.primary_moa: DNA Damage Repair (PARP + Ceralasertib ATR inhibitor)
- moa_vector: `{"ddr": 0.95, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT04001023
- source: `manual_intelligence_report`
- title: None
- reviewed_by: Zo
- tagged_at: 2025-01-13T12:00:00Z
- provenance.intelligence_report: .cursor/ayesha/zo_intelligence_reports/INTELLIGENCE_NCT04001023_TOP_TIER.md
- provenance.extraction_method: manual_review
- provenance.primary_moa: DNA Damage Repair (PARP inhibitor Olaparib)
- moa_vector: `{"ddr": 0.9, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT04284969
- source: `manual_intelligence_report`
- title: PROADAPT-ovary/EWOC-2
- reviewed_by: Zo
- tagged_at: 2025-01-13T12:00:00Z
- provenance.intelligence_report: .cursor/ayesha/zo_intelligence_reports/INTELLIGENCE_NCT04284969_TOP_TIER.md
- provenance.extraction_method: manual_review
- provenance.primary_moa: DNA Damage Repair (PARP + ATR inhibitors)
- moa_vector: `{"ddr": 0.95, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT05239143
- source: `manual_zo_addition`
- title: P-MUC1C-ALLO1 Allogeneic CAR-T Cells in the Treatment of Subjects With Advanced or Metastatic Solid Tumors
- reviewed_by: None
- tagged_at: 2026-02-23T06:42:57.811870Z
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.3, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT05445778
- source: `manual_zo_update`
- title: Mirvetuximab Soravtansine With Bevacizumab Versus Bevacizumab as Maintenance in Platinum-sensitive Epithelial Ovarian, Fallopian Tube, or Peritoneal Cancer
- reviewed_by: None
- tagged_at: 2026-02-23T06:42:57.811870Z
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 1.0}`

### NCT05450692
- source: `retroactive_validation`
- title: A Phase III Study of Ceralasertib Plus Durvalumab Versus Docetaxel in Patients With Non Small Cell Lung Cancer (NSCLC) Whose Disease Progressed On or After Prior Anti PD (L)1 Therapy And Platinum Based Chemotherapy
- reviewed_by: Zo/CrisPRO
- tagged_at: 2026-02-22T19:11:00Z
- provenance.primary_moa: ATR inhibitor (ceralasertib) + IO (durvalumab)
- moa_vector: `{"ddr": 0.85, "efflux": 0.0, "her2": 0.0, "io": 0.75, "mapk": 0.1, "pi3k": 0.0, "rss": 0.75, "vegf": 0.0}`

### NCT06331130
- source: `manual_intelligence_report`
- title: Mesenteric Infiltration in Ovarian Cancer
- reviewed_by: Zo
- tagged_at: 2025-01-13T12:00:00Z
- provenance.intelligence_report: .cursor/ayesha/zo_intelligence_reports/INTELLIGENCE_NCT06331130_TOP_TIER.md
- provenance.extraction_method: manual_review
- provenance.primary_moa: HER2-targeted therapy (Trastuzumab deruxtecan with Zanidatamab)
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.95, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT06342986
- source: `manual_zo_addition`
- title: Intraperitoneal FT536 in Recurrent Ovarian, Fallopian Tube, and Primary Peritoneal Cancer
- reviewed_by: None
- tagged_at: 2026-02-23T06:42:57.811870Z
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.3, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT06619236
- source: `manual_zo_addition`
- title: Study to Assess the Efficacy of Rina-S Compared to Treatment of Investigator's Choice in Participants With Platinum Resistant Ovarian Cancer
- reviewed_by: None
- tagged_at: 2026-02-23T06:42:57.811870Z
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT06843447
- source: `manual_zo_correction`
- title: A Clinical Study of Raludotatug Deruxtecan in People With Ovarian Cancer (MK-5909-003)
- reviewed_by: None
- tagged_at: 2026-02-23T06:42:57.811870Z
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

### NCT07213804
- source: `manual_zo_correction`
- title: A Two-Part Phase 3 Study of Sofetabart Mipitecan (LY4170156) in Participants With Platinum-Resistant (Part A) and Platinum-Sensitive (Part B) Ovarian Cancer
- reviewed_by: None
- tagged_at: 2026-02-23T06:42:57.811870Z
- moa_vector: `{"ddr": 0.0, "efflux": 0.0, "her2": 0.0, "io": 0.0, "mapk": 0.0, "pi3k": 0.0, "rss": 0.0, "vegf": 0.0}`

## Forbidden practices
- Never keyword-bulk invent MoA vectors (`manual_keyword_matching`).
- Never Cohere/Gemini/OpenAI bulk-tag on unfiltered SQLite/dump corpora.
- Never overwrite `manual_zo_*` / `manual_intelligence_report` / `retroactive_validation` vectors.
- Never assert `len(trials) >= 500` or claim "609 tagged" as success.
- Never count soft-real batch LLM tags as CLEAN KEEP.
- Never claim LIFT/PATH-A success without CLEAN hash + PC-02 evidence.
- Production polluted file left untouched; CLEAN is sidecar only.
