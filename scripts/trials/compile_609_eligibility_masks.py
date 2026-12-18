#!/usr/bin/env python3
"""Compile structured organ lineage, exact allele, excluded mutation, surface antigen,
and organ-toxicity eligibility masks directly into compiled_609_trials_bilinear_8d_v2.json.

Strictly data-driven from CT.gov conditions, title, interventions, and ctgov_609_metadata_locked.json
eligibility text — ZERO hardcoded NCT IDs.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set

REPO_ROOT = Path(__file__).resolve().parents[4]
PRIMARY_PATH = (
    REPO_ROOT
    / "oncology-coPilot"
    / "oncology-backend-minimal"
    / "api"
    / "resources"
    / "compiled_609_trials_bilinear_8d_v2.json"
)
MIRROR_PATH = (
    REPO_ROOT
    / "publications"
    / "02-trial-matching"
    / "artifacts"
    / "compiled_609_trials_bilinear_8d_v2.json"
)
CTGOV_LOCKED_PATH = (
    REPO_ROOT
    / "oncology-coPilot"
    / "oncology-backend-minimal"
    / "api"
    / "resources"
    / "ctgov_609_metadata_locked.json"
)

LINEAGE_REGEXES: Dict[str, re.Pattern[str]] = {
    "ovarian": re.compile(
        r"\bovar(?:ian|y)\b|\bhgsoc\b|\bfallopian\s+tube\b|\bprimary\s+peritoneal\b|\bperitoneal\s+cancer\b|\bgynecolog",
        re.I,
    ),
    "breast": re.compile(r"\bbreast\b|\btnbc\b|\btriple.?negative\s+breast\b|\bher2\+?\s+breast\b", re.I),
    "lung": re.compile(
        r"\bnsclc\b|\bsclc\b|\bnon.?small\s+cell\s+lung\b|\bsmall\s+cell\s+lung\b|\blung\s+(?:cancer|carcinoma|adenocarcinoma|neoplasm)\b|\bluad\b|\blusc\b",
        re.I,
    ),
    "crc": re.compile(r"\bcolorectal\b|\bcolon\s+cancer\b|\brectal\s+cancer\b|\bmcrc\b|\bcrc\b", re.I),
    "pancreatic": re.compile(r"\bpancrea(?:tic|s)\b|\bpdac\b", re.I),
    "melanoma": re.compile(r"\bmelanoma\b", re.I),
    "glioblastoma": re.compile(r"\bglioblastoma\b|\bgbm\b|\bglioma\b|\bbrain\s+tumor\b", re.I),
    "prostate": re.compile(r"\bprostat(?:e|ic)\b|\bmcrpc\b|\bcrpc\b", re.I),
    "endometrial": re.compile(r"\bendometri(?:al|um)\b|\buterin(?:e|us)\b", re.I),
    "cervical": re.compile(r"\bcervic(?:al|x)\b", re.I),
    "gastric": re.compile(r"\bgastric\b|\bstomach\s+cancer\b|\bgastroesophageal\b|\besophageal\b", re.I),
    "bladder": re.compile(r"\bbladder\b|\burothelial\b", re.I),
    "renal": re.compile(r"\brenal\s+cell\b|\bkidney\s+cancer\b|\brcc\b", re.I),
    "liver": re.compile(r"\bhepatocellular\b|\bhcc\b|\bliver\s+cancer\b|\bcholangiocarcinoma\b|\bbiliary\b", re.I),
    "head_and_neck": re.compile(r"\bhead\s+and\s+neck\b|\bhnscc\b|\boropharyng\b|\bnasopharyng\b", re.I),
    "hematologic": re.compile(
        r"\baml\b|\bacute\s+myeloid\b|\bleukemia\b|\blymphoma\b|\bmyeloma\b|\bmds\b|\bmyelodysplastic\b",
        re.I,
    ),
    "sarcoma": re.compile(r"\bsarcoma\b|\bosteosarcoma\b|\bleiomyosarcoma\b", re.I),
    "thyroid": re.compile(r"\bthyroid\b", re.I),
}

SOLID_TUMOR_RE = re.compile(
    r"\bsolid\s+tumor|\bsolid\s+malignan|\badvanced\s+cancer|\bmetastatic\s+cancer|\bbasket\b|\bpan.?tumor\b",
    re.I,
)

# Exact allele extraction patterns from title/brief_title/conditions/eligibility inclusion
EXACT_ALLELE_PATTERNS: List[tuple[re.Pattern[str], List[str]]] = [
    (re.compile(r"\bkras[\s\-_]*g12c\b", re.I), ["KRAS:G12C"]),
    (re.compile(r"\bkras[\s\-_]*g12d\b", re.I), ["KRAS:G12D"]),
    (re.compile(r"\bkras[\s\-_]*g12v\b", re.I), ["KRAS:G12V"]),
    (re.compile(r"\bkras[\s\-_]*g12r\b", re.I), ["KRAS:G12R"]),
    (re.compile(r"\bbraf[\s\-_]*v600e\b", re.I), ["BRAF:V600E"]),
    (re.compile(r"\bbraf[\s\-_]*v600(?:e/k|\b)", re.I), ["BRAF:V600E", "BRAF:V600K"]),
    (re.compile(r"\btp53[\s\-_]*y220c\b", re.I), ["TP53:Y220C"]),
    (re.compile(r"\begfr[\s\-_]*t790m\b", re.I), ["EGFR:T790M"]),
    (re.compile(r"\begfr[\s\-_]*c797s\b", re.I), ["EGFR:C797S"]),
    (re.compile(r"\begfr[\s\-_]*l858r\b", re.I), ["EGFR:L858R"]),
    (re.compile(r"\bidh1[\s\-_]*r132\w*\b", re.I), ["IDH1:R132H", "IDH1:R132C"]),
    (re.compile(r"\bpik3ca[\s\-_]*h1047r\b", re.I), ["PIK3CA:H1047R"]),
]

# Gene-level driver requirement patterns in title/brief_title
REQUIRED_GENE_PATTERNS: List[tuple[re.Pattern[str], List[str]]] = [
    (re.compile(r"\bkras[\s\-]*(?:muta|positive|altered)\b", re.I), ["KRAS"]),
    (re.compile(r"\bnras[\s\-]*(?:muta|positive|altered)\b", re.I), ["NRAS"]),
    (re.compile(r"\bbraf[\s\-]*(?:muta|positive|altered)\b", re.I), ["BRAF"]),
    (re.compile(r"\begfr[\s\-]*(?:muta|positive|activating)\b", re.I), ["EGFR"]),
    (re.compile(r"\b(?:brca1/2|brca1|brca2|brca)[\s\-]*(?:muta|deficient|positive)\b", re.I), ["BRCA1", "BRCA2"]),
    (re.compile(r"\bccne1[\s\-]*(?:amp|overexpress|high)\b", re.I), ["CCNE1"]),
    (re.compile(r"\bmtap[\s\-]*(?:del|loss|deficien)\b", re.I), ["MTAP"]),
    (re.compile(r"\barid1a[\s\-]*(?:muta|loss|deficien)\b", re.I), ["ARID1A"]),
    (re.compile(r"\bher2[\s\-]*(?:positive|amplif|overexpress|muta)\b|\berbb2[\s\-]*(?:amp|muta)\b", re.I), ["ERBB2"]),
    (re.compile(r"\bmet[\s\-]*(?:exon\s*14|amp|muta)\b", re.I), ["MET"]),
    (re.compile(r"\balk[\s\-]*(?:positive|fusion|rearrang)\b", re.I), ["ALK"]),
    (re.compile(r"\bros1[\s\-]*(?:positive|fusion|rearrang)\b", re.I), ["ROS1"]),
]

EXCLUDED_MUTATION_PATTERNS: List[tuple[re.Pattern[str], List[str]]] = [
    (re.compile(r"\b(?:kras|ras)[\s\-]*wild[\s\-]*type\b|\bwithout\s+(?:kras|ras)\s+muta", re.I), ["KRAS", "NRAS", "HRAS"]),
    (re.compile(r"\bbraf[\s\-]*wild[\s\-]*type\b", re.I), ["BRAF"]),
    (re.compile(r"\begfr[\s\-]*wild[\s\-]*type\b|\bwithout\s+egfr\b|\bno\s+egfr\b", re.I), ["EGFR"]),
    (re.compile(r"\balk[\s\-]*negative\b|\bno\s+alk\b|\bwithout\s+alk\b", re.I), ["ALK"]),
]

ANTI_VEGF_INTERVENTION_RE = re.compile(
    r"\bbevacizumab\b|\bavastin\b|\bmvasi\b|\bzirabev\b|\bramucirumab\b|\baflibercept\b|\bcediranib\b",
    re.I,
)

FOLR1_INTERVENTION_RE = re.compile(
    r"\bmirvetuximab\b|\bimng853\b|\bimgn853\b|\belahere\b|\bluveltamab\b|\bstro-002\b|"
    r"\bfarletuzumab\b|\bmorab-202\b|\bsofetabart\b|\bly4170156\b|\brinatabart\b|\bpro1184\b|"
    r"\bzw191\b|\bazi?d5335\b|\bfolr1\b|\bfr[\s\-]*alpha\b|\bfrα\b",
    re.I,
)
CDH6_INTERVENTION_RE = re.compile(r"\braludotatug\b|\bds-6000\b|\bds6000\b|\bcdh6\b", re.I)
CEACAM5_INTERVENTION_RE = re.compile(r"\btusamitamab\b|\bprecemtabart\b|\bm9140\b|\bceacam5\b", re.I)
TROP2_INTERVENTION_RE = re.compile(r"\bsacituzumab\b|\bdatopotamab\b|\btrop.?2\b|\btacstd2\b", re.I)
ERBB2_ADC_RE = re.compile(r"\btrastuzumab\s+deruxtecan\b|\bt-dxd\b|\bds-8201\b|\bdisitamab\b", re.I)


ELIG_LOC_PATH = (
    REPO_ROOT / "oncology-coPilot" / "oncology-backend-minimal" / "api" / "resources" / "ctgov_609_eligibility_locations_v1.json"
)
VOCAB_PATH = (
    REPO_ROOT / "oncology-coPilot" / "oncology-backend-minimal" / "api" / "resources" / "trial_eligibility_geography_vocab_v1.json"
)

# "Breast Cancer Susceptibility Gene" / "Breast Cancer gene 1" names BRCA, not the breast organ.
BRCA_GENE_PHRASE_RE = re.compile(
    r"\bbreast\s+cancer\s+(?:susceptibility\s+)?genes?\b(?:\s*(?:type\s*)?[12])?|\bbreast\s+cancer\s+(?:type\s+)?[12]\b",
    re.I,
)

HRR_MENTION_RE = re.compile(
    r"\bbrca\b|\bbrca[12]\b|\bbrca1/2\b|\bgbrca\b|\bsbrca\b|\btbrca\b|homologous\s+recombination(?:\s+repair)?\s+(?:deficien|defect)|"
    r"\bhrd\b|\bhrr\b|\bhr\s+(?:pathway|deficien)|deficiency\s+in\s+the\s+hr\b|breast\s+cancer\s+susceptibility\s+gene",
    re.I,
)
REQUIREMENT_RE = re.compile(
    r"\bmust\b|\brequired?\b|\bdocumented\b|\bconfirmed\b|\bharbou?r|\bpositive\s+for\b|\bpresence\s+of\b|"
    r"\bdeleterious\b|\bpathogenic\b|\bto\s+detect\b|\bcarr(?:y|ier)",
    re.I,
)
NOT_REQUIRED_RE = re.compile(
    r"prefer|optional|if\s+available|regardless|irrespective|not\s+required|or\s+without|with\s+or\s+without|"
    r"wild[\s\-]*type|\bnon[\s\-]*brca\b|\bnegative\b|\bmay\b|exploratory|enrich|"
    r"must\s+have\s+(?:received|progressed|been\s+treated|had\s+prior)|prior\s+parp|\bif\s+(?:known|applicable|present)\b",
    re.I,
)
BULLET_SPLIT_RE = re.compile(r"\n\s*(?:[\*\-•]|\d+[\.\)])\s+|\n\s*\n")

BREAST_SUBTYPE_PATTERNS: List[tuple[str, re.Pattern[str]]] = [
    ("TNBC", re.compile(r"triple[\s\-]*negative|\btnbc\b", re.I)),
    ("HER2_POSITIVE", re.compile(r"her2[\s\-]*(?:positive|\+|amplif|overexpress)|erbb2[\s\-]*(?:amplif|positive)", re.I)),
    (
        "HR_POSITIVE_HER2_NEGATIVE",
        re.compile(r"\bhr[\s\-]*(?:\+|positive)|hormone[\s\-]*receptor[\s\-]*positive|\ber[\s\-]*(?:\+|positive)|her2[\s\-]*(?:negative|\-)(?!\s*low)", re.I),
    ),
]


def _strip_brca_gene_phrases(text: str) -> str:
    return BRCA_GENE_PHRASE_RE.sub(" BRCA ", text or "")


def inclusion_bullets(inclusion_text: str) -> List[str]:
    return [b.strip() for b in BULLET_SPLIT_RE.split("\n" + (inclusion_text or "")) if b and b.strip()]


def _required_bullets(bullets: List[str], mention_re: re.Pattern[str]) -> List[str]:
    return [b for b in bullets if mention_re.search(b) and REQUIREMENT_RE.search(b) and not NOT_REQUIRED_RE.search(b)]


HRR_POSITIVE_RE = re.compile(
    r"(?:deleterious|pathogenic|likely\s+pathogenic)\s+(?:or\s+suspected\s+deleterious\s+)?(?:(?:germline|somatic|and|or|/|,)\s+)*(?:brca|hrr|mutation)|"
    r"\bbrca[12]?(?:\s*/\s*[12])?[\s\-]*(?:gene\s+)?(?:mutat|mutant|carrier|positive|deficien|alteration)|"
    r"\b(?:g|s|t)brca(?:m|[\s\-]*mut)|"
    r"\bhrd[\s\-]*(?:\+|positive|high|status\s+positive)|\bhrd\b\s*/|\bbrca\b\s*/\s*hrd|"
    r"homologous\s+recombination\s+(?:repair\s+)?deficien(?:t|cy)(?!\s+(?:test|assay|status\s+(?:test|unknown)))|"
    r"\bhrr\s+(?:gene\s+)?(?:mutation|alteration|deficien)|"
    r"harbou?r(?:s|ing)?\b[^.;]{0,80}\b(?:brca|hrr|homologous)|carr(?:y|ies|ying)\b[^.;]{0,80}\b(?:brca|hrr)",
    re.I,
)
HRR_NEGATED_RE = re.compile(
    r"\bno\s+(?:known\s+)?(?:documented\s+)?(?:deleterious|pathogenic|germline|somatic|brca|hrr|hrd)|absence\s+of|"
    r"must\s+not\s+(?:have|carry|harbou?r)|without\s+(?:a\s+|any\s+)?(?:known\s+)?(?:brca|hrd|hrr|homologous|deleterious|pathogenic)|"
    r"wild[\s\-]*type|\bbrca[\s\-]*wt\b|\bnon[\s\-]*(?:brca|hrd|mutated)|\bnot\s+(?:be\s+)?(?:allowed|eligible|permitted)|"
    r"\bhrd[\s\-]*negative|\bhr[\s\-]*proficien|\bhrp\b|\bexclud",
    re.I,
)
HRR_SOFT_RE = re.compile(
    r"prefer|optional|if\s+available|regardless|irrespective|not\s+required|with\s+or\s+without|\bmay\b|enrich|"
    r"should\s+have\s+received|prior\s+parp|previously\s+treated\s+with\s+(?:a\s+)?parp|\bif\s+(?:known|applicable|present)\b|"
    r"\bor\s+(?:have\s+)?(?:an?\s+)?(?:hrd|brca)\s+test|either\b|"
    # Conditional sub-requirements on BRCA/HRD carriers (prior-PARP rules), not trial-wide gates.
    r"must\s+have\s+(?:been\s+treated|received|progressed|had)|will\s+need\s+to|who\s+achieved|\bunless\b|"
    r"prior\s+(?:line|treatment|therapy|regimen)|also\s+eligible|provided\s+that|"
    r"hrd\s*\+\s*/\s*[\-−]|positive\s+or\s+negative|\+/-",
    re.I,
)
COHORT_SCOPED_RE = re.compile(
    r"\bcohorts?\s+[A-Z0-9]|\barms?\s+[A-Z0-9]|\bpart\s+[A-Z]?\d*[A-Z]?\b|\bmodule\s+\d|\bphase\s+i[ab]\b|\bsub[\s\-]*study\b|\bexpansion\b",
    re.I,
)
HRR_TESTING_ONLY_RE = re.compile(r"\btest(?:ing)?\s+results?\b|\bresults?\s+available\b|\btissue\b|\bsamples?\b|\bwilling\b|\bagree\b", re.I)
HRR_RESULT_POSITIVE_RE = re.compile(r"positive|mutat|mutant|deleterious|pathogenic|carr(?:y|ies|ier)", re.I)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.;])\s+(?=[A-Z\(])")


def _hrr_clauses(inclusion_text: str) -> List[str]:
    out: List[str] = []
    for b in inclusion_bullets(inclusion_text):
        out.extend(s.strip() for s in SENTENCE_SPLIT_RE.split(b) if HRR_MENTION_RE.search(s))
    return out


def extract_hrr_requirement(title_blob: str, conditions: List[str], inclusion_text: str) -> Dict[str, Any]:
    """Trial-level BRCA/HRR/HRD gate from the title, biomarker-named conditions and inclusion clauses.

    Positive gate (`required_hrr_deficiency`) needs explicit mutation/deficiency wording; testing-only,
    cohort-scoped, preference and negated clauses never gate. `excludes_hrr_deficiency` captures BRCA-WT /
    HR-proficient-only trials.
    """
    title = _strip_brca_gene_phrases(title_blob)
    clauses = [_strip_brca_gene_phrases(c) for c in _hrr_clauses(inclusion_text)]
    negated = [
        c for c in clauses
        if HRR_NEGATED_RE.search(c) and not HRR_SOFT_RE.search(c) and not COHORT_SCOPED_RE.search(c)
    ]
    soft = [c for c in clauses if HRR_SOFT_RE.search(c)]
    positive = [
        c for c in clauses
        if HRR_POSITIVE_RE.search(c) and not HRR_NEGATED_RE.search(c) and not HRR_SOFT_RE.search(c)
        and not COHORT_SCOPED_RE.search(c)
        and not (HRR_TESTING_ONLY_RE.search(c) and not HRR_RESULT_POSITIVE_RE.search(c))
    ]
    title_hrr = bool(HRR_MENTION_RE.search(title)) and not HRR_SOFT_RE.search(title)
    title_negated = title_hrr and bool(HRR_NEGATED_RE.search(title))
    title_positive = title_hrr and bool(HRR_POSITIVE_RE.search(title)) and not title_negated

    evidence: List[str] = []
    if title_positive:
        evidence.append(f"title:{title[:160]}")
    biomarker_conds = [
        str(c) for c in (conditions or [])
        if HRR_POSITIVE_RE.search(_strip_brca_gene_phrases(str(c))) and not HRR_NEGATED_RE.search(str(c))
        and not any(p.search(_strip_brca_gene_phrases(str(c))) for p in LINEAGE_REGEXES.values())
    ]
    if biomarker_conds and not soft and not negated:
        evidence.append(f"conditions:{biomarker_conds}")
    evidence.extend(f"inclusion:{c[:200]}" for c in positive)
    if negated and not title_positive:
        evidence = []

    excludes = bool(negated or title_negated) and not evidence
    return {
        "required_hrr_deficiency": bool(evidence),
        "hrr_requirement_evidence": evidence[:3],
        "excludes_hrr_deficiency": excludes,
        "hrr_exclusion_evidence": ([f"title:{title[:160]}"] if title_negated else []) + [f"inclusion:{c[:200]}" for c in negated[:2]],
    }


def extract_breast_subtype_restriction(title_blob: str, conditions: List[str]) -> List[str]:
    """Breast subtypes a trial is restricted to; [] when breast mentions are generic or absent."""
    mentions = [str(c) for c in conditions or [] if LINEAGE_REGEXES["breast"].search(_strip_brca_gene_phrases(str(c)))]
    if LINEAGE_REGEXES["breast"].search(_strip_brca_gene_phrases(title_blob)):
        mentions.append(title_blob)
    if not mentions:
        return []
    subtypes: Set[str] = set()
    for m in mentions:
        hits = [name for name, pat in BREAST_SUBTYPE_PATTERNS if pat.search(m)]
        if not hits:
            return []
        subtypes.update(hits)
    return sorted(subtypes)


def extract_geography(row: Dict[str, Any], vocab: Dict[str, Any]) -> Dict[str, Any]:
    locs = [l for l in (row.get("locations") or []) if isinstance(l, dict)]
    us_sites = [
        {"city": l.get("city", ""), "state": l.get("state", ""), "status": l.get("status", ""), "facility": l.get("facility", "")}
        for l in locs
        if l.get("country") == "United States"
    ]
    out: Dict[str, Any] = {
        "countries": list(row.get("countries") or []),
        "us_states": list(row.get("us_states") or []),
        "has_us_site": bool(row.get("has_us_site")),
        "us_sites": us_sites,
        "n_sites": len(locs),
        "geography_known": bool(locs),
    }
    for region_name, reg in (vocab.get("regions") or {}).items():
        key = "has_" + re.sub(r"[^a-z0-9]+", "_", region_name.lower()).strip("_") + "_site"
        cities = {c.lower() for c in reg.get("cities") or []}
        states = set(reg.get("states") or [])
        out[key] = any(
            s["state"] in states and s["city"].lower() in cities for s in us_sites
        ) if reg.get("country") == "United States" else False
    return out


def _extract_allowed_lineages(title: str, brief_title: str, conditions: List[str]) -> List[str]:
    title_blob = _strip_brca_gene_phrases(f"{title} {brief_title}".strip())
    cond_blob = _strip_brca_gene_phrases(" ".join(str(c) for c in (conditions or [])))

    title_organs: List[str] = []
    for lin, pat in LINEAGE_REGEXES.items():
        if pat.search(title_blob):
            title_organs.append(lin)
    title_is_solid_basket = bool(SOLID_TUMOR_RE.search(title_blob))

    cond_organs: List[str] = []
    for lin, pat in LINEAGE_REGEXES.items():
        if pat.search(cond_blob):
            cond_organs.append(lin)
    cond_is_solid = bool(SOLID_TUMOR_RE.search(cond_blob))

    # Critical organ-mask invariant:
    # When the trial title explicitly names specific organ(s) WITHOUT pan-solid-tumor language
    # (e.g. "A Study of ZN-c3 in Patients With Ovarian Cancer" whose CT.gov conditions also include
    # boilerplate "Solid Tumor"), lock allowed_cancer_lineages strictly to the named organ(s)!
    if title_organs and not title_is_solid_basket:
        merged = list(dict.fromkeys(title_organs + cond_organs))
        return merged

    # Organ-listed basket ("NSCLC, HNSCC and Other Solid Tumors"): enrolment is the listed organ
    # cohorts, so boilerplate "Solid Tumor" must not open a blanket wildcard to every lineage.
    if title_is_solid_basket and title_organs:
        return list(dict.fromkeys(title_organs + cond_organs))

    if title_is_solid_basket:
        return list(dict.fromkeys(["solid_tumor"] + title_organs + cond_organs))

    if cond_organs:
        if cond_is_solid and len(cond_organs) >= 3:
            return list(dict.fromkeys(["solid_tumor"] + cond_organs))
        return list(dict.fromkeys(cond_organs))

    if cond_is_solid:
        return ["solid_tumor"]

    return ["solid_tumor"]


def _extract_alleles_and_genes(title: str, brief_title: str, conditions: List[str], elig_text: str) -> Dict[str, List[str]]:
    header_blob = f"{title} {brief_title} {' '.join(str(c) for c in (conditions or []))}"
    req_alleles: Set[str] = set()
    req_genes: Set[str] = set()
    excl_muts: Set[str] = set()

    # Multi-allele "or" guard: if title says "pan-KRAS" or "KRAS/NRAS/BRAF" do not lock to a single allele.
    is_pan_ras_title = bool(re.search(r"\bpan.?k?ras\b|\bras.?mutant\b|\bkras\s+or\s+nras\b", header_blob, re.I))
    for pat, alleles in EXACT_ALLELE_PATTERNS:
        if pat.search(header_blob):
            # Ignore negated allele mentions like "non-G12C"
            if alleles == ["KRAS:G12C"] and re.search(r"\bnon[\s\-]*g12c\b", header_blob, re.I):
                continue
            if is_pan_ras_title and any(a.startswith("KRAS:") for a in alleles):
                continue
            req_alleles.update(alleles)

    # If no exact allele locked, check explicit gene-level mutation requirement in title/conditions
    if not req_alleles:
        for pat, genes in REQUIRED_GENE_PATTERNS:
            if pat.search(header_blob):
                req_genes.update(genes)
    else:
        # Also populate implied gene(s) for clarity
        for al in req_alleles:
            req_genes.add(al.split(":")[0])

    # Excluded mutations from title/conditions (and explicit wild-type header criteria)
    for pat, genes in EXCLUDED_MUTATION_PATTERNS:
        if pat.search(header_blob):
            excl_muts.update(genes)

    return {
        "required_exact_alleles": sorted(req_alleles),
        "required_driver_genes": sorted(req_genes),
        "excluded_mutations": sorted(excl_muts),
    }


def _extract_antigens_and_tox(trial: Dict[str, Any]) -> Dict[str, List[str]]:
    title_blob = f"{trial.get('title') or ''} {trial.get('brief_title') or ''}"
    interv_names = " ".join(
        str(x.get("name") if isinstance(x, dict) else x)
        for x in (trial.get("interventions_list") or [])
    )
    combined = f"{title_blob} {interv_names}"
    w24 = trial.get("moa_24d_weights") or {}

    antigens: List[str] = []
    if FOLR1_INTERVENTION_RE.search(combined) or float(w24.get("FOLR1_ADC", 0.0)) > 0.0:
        antigens.append("FOLR1")
    if CDH6_INTERVENTION_RE.search(combined) or float(w24.get("CDH6_ADC", 0.0)) > 0.0:
        antigens.append("CDH6")
    if CEACAM5_INTERVENTION_RE.search(combined) or float(w24.get("CEACAM5_TOP1_ADC", 0.0)) > 0.0:
        antigens.append("CEACAM5")
    if TROP2_INTERVENTION_RE.search(combined):
        antigens.append("TACSTD2")
    if ERBB2_ADC_RE.search(combined):
        antigens.append("ERBB2")

    tox_classes: List[str] = []
    # Tag anti-VEGF toxicity strictly from actual trial interventions (never from inferred W_MoA projections)
    if ANTI_VEGF_INTERVENTION_RE.search(interv_names) or ANTI_VEGF_INTERVENTION_RE.search(title_blob):
        tox_classes.append("anti_vegf_proteinuria")

    return {
        "required_target_antigens": list(dict.fromkeys(antigens)),
        "organ_toxicity_classes": list(dict.fromkeys(tox_classes)),
    }


def main() -> None:
    payload = json.loads(PRIMARY_PATH.read_text(encoding="utf-8"))
    ctgov: Dict[str, Any] = {}
    if CTGOV_LOCKED_PATH.is_file():
        raw_c = json.loads(CTGOV_LOCKED_PATH.read_text(encoding="utf-8"))
        ctgov = raw_c.get("by_nct") or raw_c.get("trials") or raw_c

    elig_loc: Dict[str, Any] = json.loads(ELIG_LOC_PATH.read_text(encoding="utf-8"))["by_nct"]
    vocab: Dict[str, Any] = json.loads(VOCAB_PATH.read_text(encoding="utf-8"))

    trials: Dict[str, Dict[str, Any]] = payload.get("trials") or {}
    missing_elig = sorted(n for n in trials if n not in elig_loc)
    if missing_elig:
        raise SystemExit(f"ctgov eligibility/location hydration missing {len(missing_elig)} trials: {missing_elig[:5]}")
    n_hrr = 0
    n_subtype = 0
    n_us = 0
    n_allele = 0
    n_gene = 0
    n_excl = 0
    n_ag = 0
    n_vegf = 0

    for nct_id, trial in trials.items():
        crow = ctgov.get(nct_id) if isinstance(ctgov, dict) else None
        title = str(trial.get("title") or "")
        brief = str(trial.get("brief_title") or (crow.get("brief_title") if isinstance(crow, dict) else "") or "")
        conds = list(trial.get("conditions") or (crow.get("conditions") if isinstance(crow, dict) else []) or [])
        erow = elig_loc[nct_id]
        elig = str(erow.get("inclusion_text") or "")
        title_blob = f"{title} {brief}"

        allowed_lineages = _extract_allowed_lineages(title, brief, conds)
        mol_masks = _extract_alleles_and_genes(title, brief, conds, elig)
        ag_tox = _extract_antigens_and_tox(trial)
        hrr = extract_hrr_requirement(title_blob, conds, elig)
        subtypes = extract_breast_subtype_restriction(title_blob, conds) if "breast" in allowed_lineages else []
        geo = extract_geography(erow, vocab)

        trial["required_hrr_deficiency"] = hrr["required_hrr_deficiency"]
        trial["hrr_requirement_evidence"] = hrr["hrr_requirement_evidence"]
        trial["excludes_hrr_deficiency"] = hrr["excludes_hrr_deficiency"]
        trial["hrr_exclusion_evidence"] = hrr["hrr_exclusion_evidence"]
        trial["breast_subtype_restriction"] = subtypes
        trial["eligibility_criteria_sha256"] = erow.get("eligibility_criteria_sha256")
        trial.update(geo)
        n_hrr += int(hrr["required_hrr_deficiency"])
        n_subtype += int(bool(subtypes))
        n_us += int(geo["has_us_site"])

        trial["allowed_cancer_lineages"] = allowed_lineages
        trial["required_exact_alleles"] = mol_masks["required_exact_alleles"]
        trial["required_driver_genes"] = mol_masks["required_driver_genes"]
        trial["excluded_mutations"] = mol_masks["excluded_mutations"]
        trial["required_target_antigens"] = ag_tox["required_target_antigens"]
        trial["organ_toxicity_classes"] = ag_tox["organ_toxicity_classes"]

        if mol_masks["required_exact_alleles"]:
            n_allele += 1
        if mol_masks["required_driver_genes"]:
            n_gene += 1
        if mol_masks["excluded_mutations"]:
            n_excl += 1
        if ag_tox["required_target_antigens"]:
            n_ag += 1
        if ag_tox["organ_toxicity_classes"]:
            n_vegf += 1

    payload["eligibility_mask_schema_version"] = "trial_eligibility_masks_v2"
    payload["hrr_deficiency_gene_set"] = list(vocab["hrr_deficiency"]["gene_set"])
    payload["hrd_score_positive_threshold"] = float(vocab["hrr_deficiency"]["hrd_score_positive_threshold"])
    payload["eligibility_locations_source_sha256"] = json.loads(ELIG_LOC_PATH.read_text(encoding="utf-8")).get(
        "canonical_by_nct_sha256"
    )
    out_text = json.dumps(payload, indent=2) + "\n"
    PRIMARY_PATH.write_text(out_text, encoding="utf-8")
    if MIRROR_PATH.parent.is_dir():
        MIRROR_PATH.write_text(out_text, encoding="utf-8")

    print(f"Compiled eligibility masks across {len(trials)} trials:")
    print(f"  required_exact_alleles : {n_allele}")
    print(f"  required_driver_genes  : {n_gene}")
    print(f"  excluded_mutations     : {n_excl}")
    print(f"  required_target_antigens: {n_ag}")
    print(f"  organ_toxicity_classes : {n_vegf}")
    print(f"  required_hrr_deficiency: {n_hrr}")
    print(f"  breast_subtype_restrict: {n_subtype}")
    print(f"  has_us_site            : {n_us}")
    for chk in ("NCT04516447", "NCT06128551", "NCT06964009", "NCT05445778", "NCT06666270",
                "NCT06856499", "NCT05005403", "NCT06395519", "NCT06014190", "NCT05263479"):
        tr = trials.get(chk) or {}
        print(
            f"  CHECK {chk}: lineages={tr.get('allowed_cancer_lineages')} "
            f"alleles={tr.get('required_exact_alleles')} "
            f"genes={tr.get('required_driver_genes')} "
            f"antigens={tr.get('required_target_antigens')} "
            f"tox={tr.get('organ_toxicity_classes')} hrr={tr.get('required_hrr_deficiency')} "
            f"subtype={tr.get('breast_subtype_restriction')} countries={tr.get('countries')} "
            f"us={tr.get('has_us_site')} nyc={tr.get('has_nyc_metro_site')}"
        )


if __name__ == "__main__":
    main()
