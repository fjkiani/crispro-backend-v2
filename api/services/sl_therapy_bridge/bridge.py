from __future__ import annotations

from typing import Any, Dict, List, Optional, Set, Tuple

from .models import GapSummary, PolicyOverlay, SLIndicatedDrug, SLTherapyBridgeResult
from .policy_engine import SLPolicyEngine, SL_THERAPY_MAP, engine_provenance, _norm_gene
from .armor_targeting import moa_for_therapy_class

BRIDGE_VERSION = "v3.1"


def _safe_list(x: Any) -> List[Any]:
    return x if isinstance(x, list) else []


def _sl_recommended_drug_names(sl_bundle: Dict[str, Any]) -> List[str]:
    # SyntheticLethalityResult recommended_drugs is a list[DrugRecommendation] (dicts after _as_dict)
    out: List[str] = []
    for d in _safe_list((sl_bundle or {}).get("recommended_drugs")):
        if isinstance(d, dict):
            name = d.get("drug_name") or d.get("name") or d.get("drug")
            if name:
                out.append(str(name))
        elif isinstance(d, str):
            out.append(d)
    return out


def _sl_rationale_for_drug(sl_bundle: Dict[str, Any], drug_name: str) -> Optional[str]:
    for d in _safe_list((sl_bundle or {}).get("recommended_drugs")):
        if not isinstance(d, dict):
            continue
        dn = str(d.get("drug_name") or d.get("name") or d.get("drug") or "").strip().lower()
        if dn and dn == str(drug_name).strip().lower():
            mech = d.get("mechanism") or d.get("clinical_context")
            rationale = d.get("rationale") or []
            if isinstance(rationale, list) and rationale:
                # Keep it short (1 line)
                return str(rationale[0])
            if mech:
                return str(mech)
    return None


def _detect_vulnerability_genes(profile: Dict[str, Any], sl_bundle: Dict[str, Any]) -> List[str]:
    # Conservative: only surface genes we can map.
    candidates: Set[str] = set()

    # From SL essentiality scores
    for s in _safe_list((sl_bundle or {}).get("essentiality_scores")):
        if isinstance(s, dict):
            g = _norm_gene(s.get("gene"))
            if g in SL_THERAPY_MAP:
                candidates.add(g)

    # From SL pathways (genes_affected)
    for p in _safe_list((sl_bundle or {}).get("broken_pathways")) + _safe_list((sl_bundle or {}).get("essential_pathways")):
        if not isinstance(p, dict):
            continue
        for g in _safe_list(p.get("genes_affected")):
            gg = _norm_gene(g)
            if gg in SL_THERAPY_MAP:
                candidates.add(gg)

    # Fallback: profile mutations (somatic + germline)
    if not candidates:
        for key in ("somatic_mutations", "mutations", "variant_genes"):
            for m in _safe_list(profile.get(key)):
                if isinstance(m, dict):
                    g = _norm_gene(m.get("gene"))
                    if g in SL_THERAPY_MAP:
                        candidates.add(g)
        germline = profile.get("germline") or {}
        if isinstance(germline, dict):
            for m in _safe_list(germline.get("mutations")):
                if isinstance(m, dict):
                    g = _norm_gene(m.get("gene"))
                    if g in SL_THERAPY_MAP:
                        candidates.add(g)

    return sorted(candidates)


class SLTherapyBridge:
    def __init__(self) -> None:
        self.policy = SLPolicyEngine()

    def compute(
        self,
        *,
        sl_bundle: Dict[str, Any],
        ranked_drugs: List[Dict[str, Any]],
        profile: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Bridge SL bundle output with therapy-fit ranked drug list.
        Additive-only: does not modify efficacy_score/final_score ordering.
        """
        ranked_drugs = ranked_drugs if isinstance(ranked_drugs, list) else []

        # Per-ranked-drug overlays
        overlays: List[PolicyOverlay] = []
        for d in ranked_drugs:
            if not isinstance(d, dict):
                continue
            name = d.get("name") or d.get("drug") or d.get("drug_name") or ""
            if not name:
                continue
            overlays.append(self.policy.evaluate(drug_name=str(name), profile=profile, drug_obj=d))

        # Build SL-indicated drugs (from SL map + optional SL recommended_drugs)
        vuln_genes = _detect_vulnerability_genes(profile, sl_bundle or {})

        sl_indicated: List[SLIndicatedDrug] = []
        route_around_targets: Set[str] = set()

        # Start with SL_THERAPY_MAP entries for detected vulnerability genes
        for g in vuln_genes:
            for entry in SL_THERAPY_MAP.get(g, []):
                therapy_class = str(entry.get("therapy_class") or "UNKNOWN")
                actionability = str(entry.get("actionability") or "HYPOTHESIS")
                for t in _safe_list(entry.get("route_around_targets")):
                    if t:
                        route_around_targets.add(str(t))
                entry_moa = entry.get("moa") or moa_for_therapy_class(therapy_class)
                for drug in _safe_list(entry.get("drugs")):
                    if not drug:
                        continue
                    dname = str(drug)
                    overlay = self.policy.evaluate(drug_name=dname, profile=profile, drug_obj={"therapy_class": therapy_class})
                    sl_indicated.append(
                        SLIndicatedDrug(
                            drug_name=dname,
                            moa=entry_moa,
                            therapy_class=therapy_class,
                            sl_rationale=f"{g} vulnerability → {therapy_class} (actionability={actionability})",
                            vulnerability_gene=g,
                            actionability_tier=actionability,
                            policy_decision=overlay.policy_decision,
                            policy_flags=list(overlay.policy_flags or []),
                            policy_rationale_short=overlay.policy_rationale_short,
                        )
                    )

        # Enrich any explicit SL recommended drugs (attach rationale if present)
        for dname in _sl_recommended_drug_names(sl_bundle or {}):
            overlay = self.policy.evaluate(drug_name=dname, profile=profile)
            sl_indicated.append(
                SLIndicatedDrug(
                    drug_name=str(dname),
                    moa=moa_for_therapy_class(overlay.therapy_class),
                    therapy_class=overlay.therapy_class,
                    sl_rationale=_sl_rationale_for_drug(sl_bundle or {}, dname),
                    vulnerability_gene=(vuln_genes[0] if vuln_genes else None),
                    actionability_tier="HYPOTHESIS",
                    policy_decision=overlay.policy_decision,
                    policy_flags=list(overlay.policy_flags or []),
                    policy_rationale_short=overlay.policy_rationale_short,
                )
            )

        # De-dup SL-indicated drugs by name+therapy_class
        seen = set()
        deduped: List[SLIndicatedDrug] = []
        for s in sl_indicated:
            key = (str(s.drug_name or "").strip().lower(), str(s.therapy_class or "").strip().upper())
            if key in seen:
                continue
            seen.add(key)
            deduped.append(s)

        # Gap summary
        top_n = 3  # deterministic window for "top fit"
        disallow_in_top = 0
        best_allow_rank: Optional[int] = None
        for idx, d in enumerate(ranked_drugs):
            name = (d.get("name") or d.get("drug") or "").strip()
            if not name:
                continue
            overlay = self.policy.evaluate(drug_name=name, profile=profile, drug_obj=d)
            if idx < top_n and overlay.policy_decision == "DISALLOW":
                disallow_in_top += 1
            if best_allow_rank is None and overlay.policy_decision == "ALLOW":
                best_allow_rank = idx + 1

        gap = GapSummary(
            top_fit_blocked_count=disallow_in_top,
            best_actionable_rank=best_allow_rank,
            route_around_targets=sorted(route_around_targets),
        )

        prov = engine_provenance()
        prov.update(
            {
                "bridge_version": BRIDGE_VERSION,
                "gap_summary_top_n_window": top_n,
                "vulnerability_genes": vuln_genes,
            }
        )

        result = SLTherapyBridgeResult(
            sl_indicated_drugs=deduped,
            policy_overlays=overlays,
            gap_summary=gap,
            bridge_version=BRIDGE_VERSION,
            provenance=prov,
        )
        return result.to_dict()

