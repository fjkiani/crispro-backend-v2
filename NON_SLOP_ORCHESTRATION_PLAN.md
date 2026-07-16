# Non-Slop Orchestration Modularization Plan

## 🚨 Threat Identification
The following components in `ayesha_orchestrator.py` have been identified as "AI Slop" or risks to clinical integrity:

1.  **Hallucinated Mutations (`_get_default_mutations_for_disease`)**
    *   **Risk**: If patient data is missing, the system injects fake mutations (TP53 R273H, PIK3CA E545K). This leads to dangerous false positive treatment recommendations.
    *   **Action**: PURGE immediately.

2.  **Hardcoded Food Heuristics (`call_food_validator`)**
    *   **Risk**: Uses static lists and outdated mapping logic instead of the dynamic knowledge base.
    *   **Action**: Remove hardcoded fallbacks. Rely on `call_drug_efficacy` outputs or return empty state.

3.  **Missing Holistic Integration**
    *   **Risk**: Silos the orchestration from the new "Holistic Score" mission, leading to divergence.
    *   **Action**: Plan integration with `HolisticScoreService`.

## 🛠 Execution Plan

### Phase 1: Immediate Purge (Executed Now)
*   **Remove** `_get_default_mutations_for_disease`.
*   **Update** `call_drug_efficacy` to handle empty/missing mutations by returning an "awaiting_ngs" status or generic disease data without personalization, explicitly flagged.
*   **Update** `call_food_validator` to remove hardcoded compound lists.

### Phase 2: Modularization Strategy
*   Refactor `ayesha_orchestrator.py` to be a lightweight coordinator that calls:
    *   `HolisticScoreService` (for trial ranking)
    *   `ResistanceProphet` (for resistance prediction)
    *   `FoodValidator` (via dynamic endpoint)

### Phase 3: Verification
*   Run `scripts/verify_orchestrator_purge.py` to ensure:
    *   Empty input -> No fake mutations used.
    *   Output accurately reflects "Insufficient Data".
