"""
Eligibility Extractor Service
Regex-based extraction of binary eligibility gates from trial text.
"""

import re
from typing import Dict, List, Any

# Regex Patterns for Critical Gates
PATTERNS = {
    "requires_folr1": [
        r"folr1[- ]positive",
        r"folate receptor[- ]alpha[- ]positive",
        r"fra[- ]positive",
        r"expressing folr1",
        r"high folr1",
        r"high folate receptor",
        r"high fra",
        r"high frα",
        r"folr1[- ]high"
    ],
    "requires_hrd": [
        r"hrd[- ]positive",
        r"homologous recombination deficient",
        r"brca[- ]mutated",
        r"brca1/2 mutation",
        r"germline brca",
        r"somatic brca"
    ],
    "requires_platinum_resistant": [
        r"platinum[- ]resistant",
        r"platinum[- ]refractory",
        r"progression within 6 months",
        r"< 6 months of platinum",
        r"recurrence within 6 months"
    ],
    "requires_platinum_sensitive": [
        r"platinum[- ]sensitive",
        r"response to platinum",
        r"> 6 months of platinum",
        r"progression after 6 months"
    ],
    "requires_p53_y220c": [
        r"y220c",
        r"p53 y220c",
        r"tp53 y220c"
    ]
}

def extract_eligibility_requirements(trial: Dict[str, Any]) -> Dict[str, bool]:
    """
    Scans trial title, conditions, and criteria for eligibility keywords.
    Returns a dict of boolean flags (e.g. {"requires_folr1": True}).
    """
    # 1. Aggregate Text
    text_corpus = (
        (trial.get("title") or "") + " " + 
        (trial.get("conditions") or "") + " " + 
        (trial.get("inclusion_criteria") or "") + " " +
        (trial.get("summary") or "")
    ).lower()

    # 2. Scan Patterns
    requirements = {}
    
    for key, patterns in PATTERNS.items():
        matched = False
        for pat in patterns:
            if re.search(pat, text_corpus):
                matched = True
                break
        requirements[key] = matched

    return requirements
