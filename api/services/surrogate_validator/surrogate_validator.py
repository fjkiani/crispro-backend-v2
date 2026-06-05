"""
Unified Surrogate Validator Service

Wires together:
- Literature validation (Research Intelligence)
- Cohort extraction (cBioPortal, existing cohorts)
- Surrogate formula computation
- Statistical validation (LogReg, AUROC, bootstrap CIs)
- Survival analysis (KM, Cox)
- Model comparison (DeLong test)
- Publication package generation
"""

import asyncio
import json
import logging

logger = logging.getLogger(__name__)
import os
import sys
from pathlib import Path
from typing import Dict, Any, Optional, List

import numpy as np
import pandas as pd

# Add biomarker_enriched_cohorts scripts to path
# REPO_ROOT: walk up to the repo root safely.
# In Railway the file is at /app/api/services/surrogate_validator/surrogate_validator.py
# (parents[3] == /app).  In the legacy monorepo it was 5 levels deep.
# We try the deepest index first and fall back gracefully so the import
# never crashes — the SCRIPTS_DIR modules are already wrapped in try/except.
_this_file = Path(__file__).resolve()
_parents = _this_file.parents
REPO_ROOT = _parents[min(5, len(_parents) - 1)]
SCRIPTS_DIR = REPO_ROOT / "oncology-coPilot" / "oncology-backend-minimal" / "biomarker_enriched_cohorts" / "scripts"
if SCRIPTS_DIR.exists() and str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

# Import our new modules
try:
    import importlib.util
    
    # Load modules using importlib to handle path issues
    def load_module(module_name, file_path):
        spec = importlib.util.spec_from_file_location(module_name, file_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    
    surrogate_formula_module = load_module("surrogate_formula", SCRIPTS_DIR / "surrogate_formula.py")
    logistic_validation_module = load_module("logistic_validation", SCRIPTS_DIR / "logistic_validation.py")
    model_comparison_module = load_module("model_comparison", SCRIPTS_DIR / "model_comparison.py")
    validation_utils_module = load_module("_validation_utils", SCRIPTS_DIR / "_validation_utils.py")
    baseline_comparison_module = load_module("baseline_comparison_io", SCRIPTS_DIR / "baseline_comparison_io.py")
    
    compute_surrogate_biomarker = surrogate_formula_module.compute_surrogate_biomarker
    compute_ecw_tbw_surrogate = surrogate_formula_module.compute_ecw_tbw_surrogate
    logistic_auroc_cv = logistic_validation_module.logistic_auroc_cv
    compare_models = model_comparison_module.compare_models
    delong_test = model_comparison_module.delong_test
    km_and_logrank = validation_utils_module.km_and_logrank
    cox_hr_util = baseline_comparison_module.cox_hr
    
except Exception as e:
    logger.warning(f"Could not import validation modules: {e}")
    # Will handle gracefully - set to None and check before use
    compute_surrogate_biomarker = None
    compute_ecw_tbw_surrogate = None
    logistic_auroc_cv = None
    compare_models = None
    delong_test = None
    km_and_logrank = None
    cox_hr_util = None

# Import Research Intelligence
try:
    from api.services.research_intelligence import ResearchIntelligenceOrchestrator
    from api.services.research_intelligence.portals.pubmed_enhanced import EnhancedPubMedPortal
except ImportError:
    ResearchIntelligenceOrchestrator = None
    EnhancedPubMedPortal = None

# Import cBioPortal client
try:
    sys.path.insert(0, str(REPO_ROOT / "scripts" / "data_acquisition" / "utils"))
    from cbioportal_client import CBioportalClient
except ImportError:
    CBioportalClient = None

from .models import (
    SurrogateValidationRequest,
    SurrogateValidationResponse,
    LiteratureEvidence,
    SurvivalAnalysisResult,
    ModelMetrics,
    ModelComparison,
)



class SurrogateValidator:
    """
    Unified API for validating surrogate biomarker hypotheses.
    
    Example:
        validator = SurrogateValidator()
        result = await validator.validate_surrogate_hypothesis(
            biomarker={
                "name": "ECW/TBW Surrogate",
                "formula": "(BMI / albumin) * (1 + (age - 60) * 0.01)",
                "threshold": 0.42,
                "threshold_direction": "greater",
            },
            endpoint={
                "name": "Platinum Resistance",
                "field": "pfs_days",
                "threshold": 180,
                "operator": "<",
            },
            disease="ovarian_cancer",
            cohort_source="tcga_ov_pan_can_atlas_2018",
        )
    """
    
    def __init__(self):
        """Initialize SurrogateValidator with available services."""
        # Research Intelligence
        try:
            self.research_intelligence = ResearchIntelligenceOrchestrator()
        except Exception as e:
            logger.warning(f"Research Intelligence not available: {e}")
            self.research_intelligence = None
        
        # PubMed Portal (for keyword analysis)
        try:
            pubmed_email = os.getenv("NCBI_USER_EMAIL", "fahad@crispro.ai")
            pubmed_api_key = os.getenv("NCBI_API_KEY")
            self.pubmed_portal = EnhancedPubMedPortal(email=pubmed_email, api_key=pubmed_api_key)
        except Exception as e:
            logger.warning(f"PubMed portal not available: {e}")
            self.pubmed_portal = None
        
        # cBioPortal Client
        try:
            self.cbioportal_client = CBioportalClient()
        except Exception:
            self.cbioportal_client = None
    
    async def validate_surrogate_hypothesis(
        self,
        request: SurrogateValidationRequest,
    ) -> SurrogateValidationResponse:
        """
        Validate a surrogate biomarker hypothesis end-to-end.
        
        Args:
            request: SurrogateValidationRequest with biomarker, endpoint, disease, etc.
        
        Returns:
            SurrogateValidationResponse with all validation results
        """
        output_files = {}
        status = "complete"
        
        try:
            # Step 1: Literature Validation
            literature_evidence = None
            if self.research_intelligence or self.pubmed_portal:
                try:
                    literature_evidence = await self._validate_literature(
                        request.biomarker,
                        request.endpoint,
                        request.disease,
                    )
                except Exception as e:
                    logger.warning(f"Literature validation failed: {e}")
                    status = "partial"
            
            # Step 2: Cohort Extraction
            cohort_df, cohort_info = await self._extract_cohort(
                request.cohort_source,
                request.biomarker,
                request.endpoint,
            )
            
            if cohort_df is None or cohort_df.empty:
                return SurrogateValidationResponse(
                    hypothesis=f"{request.biomarker.name} predicts {request.endpoint.name}",
                    cohort={"error": "Failed to extract cohort"},
                    status="failed",
                )
            
            # Step 3: Compute Surrogate Biomarker
            cohort_df = self._compute_surrogate(cohort_df, request.biomarker)
            
            # Step 4: Create Endpoint Labels
            cohort_df = self._label_endpoint(cohort_df, request.endpoint)
            
            # Step 5: Survival Analysis
            survival_result = None
            try:
                survival_result = self._analyze_survival(
                    cohort_df,
                    request.endpoint,
                    request.biomarker,
                )
            except Exception as e:
                logger.warning(f"Survival analysis failed: {e}")
                status = "partial"
            
            # Step 6: Statistical Validation
            baseline_metrics = None
            surrogate_metrics = None
            model_comparison = None
            
            if request.comparator:
                try:
                    baseline_metrics, surrogate_metrics, model_comparison = self._validate_statistically(
                        cohort_df,
                        request.biomarker,
                        request.endpoint,
                        request.comparator,
                    )
                except Exception as e:
                    logger.warning(f"Statistical validation failed: {e}")
                    status = "partial"
            
            # Step 7: Generate Publication Package (if output_dir specified)
            if request.output_dir:
                try:
                    output_files = await self._generate_publication_package(
                        request,
                        cohort_df,
                        literature_evidence,
                        survival_result,
                        baseline_metrics,
                        surrogate_metrics,
                        model_comparison,
                        request.output_dir,
                    )
                except Exception as e:
                    logger.warning(f"Publication package generation failed: {e}")
            
            return SurrogateValidationResponse(
                hypothesis=f"{request.biomarker.name} predicts {request.endpoint.name}",
                cohort=cohort_info,
                literature_evidence=literature_evidence,
                survival_analysis=survival_result,
                baseline_model=baseline_metrics,
                surrogate_model=surrogate_metrics,
                model_comparison=model_comparison,
                output_files=output_files,
                status=status,
            )
        
        except Exception as e:
            logger.error(f"Surrogate validation failed: {e}", exc_info=True)
            return SurrogateValidationResponse(
                hypothesis=f"{request.biomarker.name} predicts {request.endpoint.name}",
                cohort={"error": str(e)},
                status="failed",
            )
    
    async def _validate_literature(
        self,
        biomarker: Any,
        endpoint: Any,
        disease: str,
    ) -> Optional[LiteratureEvidence]:
        """Validate hypothesis using literature (Research Intelligence)."""
        if not self.research_intelligence and not self.pubmed_portal:
            return None
        
        query = f'"{biomarker.name}" AND "{endpoint.name}" AND "{disease}"'
        
        # Search PubMed
        articles = []
        keyword_frequencies = {}
        
        if self.pubmed_portal:
            try:
                result = await self.pubmed_portal.search_with_analysis(
                    query=query,
                    max_results=100,
                    analyze_keywords=True,
                )
                articles = result.get("articles", [])
                keyword_analysis = result.get("keyword_analysis", {})
                keyword_frequencies = {
                    kw: count
                    for kw, count in keyword_analysis.get("top_keywords", [])[:20]
                }
            except Exception as e:
                logger.warning(f"PubMed search failed: {e}")
        
        # LLM Synthesis (if Research Intelligence available)
        mechanism_synthesis = None
        if self.research_intelligence:
            try:
                research_result = await self.research_intelligence.research_question(
                    question=f"Does {biomarker.name} predict {endpoint.name} in {disease}?",
                    context={"disease": disease, "biomarker": biomarker.name, "endpoint": endpoint.name},
                )
                mechanism_synthesis = research_result.get("synthesized_findings", {}).get("summary")
            except Exception as e:
                logger.warning(f"LLM synthesis failed: {e}")
        
        # Classify evidence tier (simplified)
        evidence_tier = "Insufficient"
        if len(articles) > 10:
            evidence_tier = "Consider"
        if len(articles) > 50 and mechanism_synthesis:
            evidence_tier = "Supported"
        
        return LiteratureEvidence(
            papers_found=len(articles),
            key_papers=articles[:5],  # Top 5 papers
            keyword_ground_truth=keyword_frequencies,
            mechanism_synthesis=mechanism_synthesis,
            evidence_tier=evidence_tier,
        )
    
    async def _extract_cohort(
        self,
        cohort_source: str,
        biomarker: Any,
        endpoint: Any,
    ) -> tuple[Optional[pd.DataFrame], Dict[str, Any]]:
        """
        Extract cohort data for validation.
        
        Supports:
        - cBioPortal study IDs (e.g., "ov_tcga_pan_can_atlas_2018")
        - Paths to existing JSON files
        """
        cohort_info = {"source": cohort_source}
        
        # Check if it's a file path
        if Path(cohort_source).exists():
            try:
                with open(cohort_source) as f:
                    data = json.load(f)
                patients = data.get("cohort", {}).get("patients", [])
                df = pd.DataFrame(patients)
                cohort_info["n_patients"] = len(df)
                return df, cohort_info
            except Exception as e:
                logger.error(f"Failed to load cohort from file: {e}")
                return None, cohort_info
        
        # Try cBioPortal
        if self.cbioportal_client and cohort_source:
            try:
                # Use existing build_cbioportal_enriched_cohort.py logic
                # For now, return None and suggest using the script
                logger.warning(f"cBioPortal extraction not yet implemented in API. Use build_cbioportal_enriched_cohort.py script.")
                return None, cohort_info
            except Exception as e:
                logger.error(f"cBioPortal extraction failed: {e}")
                return None, cohort_info
        
        return None, cohort_info
    
    def _compute_surrogate(
        self,
        df: pd.DataFrame,
        biomarker: Any,
    ) -> pd.DataFrame:
        """Compute surrogate biomarker using formula."""
        if compute_surrogate_biomarker is None:
            logger.error("compute_surrogate_biomarker not available")
            return df
        try:
            return compute_surrogate_biomarker(
                cohort_df=df,
                formula=biomarker.formula,
                threshold=biomarker.threshold,
                threshold_direction=biomarker.threshold_direction,
                surrogate_name=f"{biomarker.name.lower().replace('/', '_').replace(' ', '_')}_surrogate",
                group_name=f"{biomarker.name.lower().replace('/', '_').replace(' ', '_')}_group",
            )
        except Exception as e:
            logger.error(f"Surrogate computation failed: {e}")
            return df
    
    def _label_endpoint(
        self,
        df: pd.DataFrame,
        endpoint: Any,
    ) -> pd.DataFrame:
        """Label endpoint based on threshold and operator."""
        df = df.copy()
        
        field_values = pd.to_numeric(df[endpoint.field], errors="coerce")
        
        if endpoint.operator == "<":
            df["endpoint_label"] = (field_values < endpoint.threshold).astype(int)
        elif endpoint.operator == ">":
            df["endpoint_label"] = (field_values > endpoint.threshold).astype(int)
        elif endpoint.operator == "<=":
            df["endpoint_label"] = (field_values <= endpoint.threshold).astype(int)
        elif endpoint.operator == ">=":
            df["endpoint_label"] = (field_values >= endpoint.threshold).astype(int)
        else:
            raise ValueError(f"Unsupported operator: {endpoint.operator}")
        
        # Set NaN for missing values
        df.loc[pd.isna(field_values), "endpoint_label"] = np.nan
        
        return df
    
    def _analyze_survival(
        self,
        df: pd.DataFrame,
        endpoint: Any,
        biomarker: Any,
    ) -> Optional[SurvivalAnalysisResult]:
        """Run survival analysis (KM + Cox)."""
        group_col = f"{biomarker.name.lower().replace('/', '_').replace(' ', '_')}_group"
        time_col = endpoint.field
        
        # Determine event column (assume it exists or derive from endpoint)
        event_col = endpoint.field.replace("_days", "_event")
        if event_col not in df.columns:
            # Try to infer
            if "pfs_days" in endpoint.field:
                event_col = "pfs_event"
            elif "os_days" in endpoint.field:
                event_col = "os_event"
            else:
                logger.warning(f"Could not determine event column for {endpoint.field}")
                return None
        
        # Filter to valid data
        survival_df = df[
            df[[time_col, event_col, group_col]].notna().all(axis=1)
        ].copy()
        survival_df = survival_df[survival_df[group_col].isin(["High", "Low"])]
        
        if len(survival_df) < 20:
            logger.warning(f"Insufficient data for survival analysis (n={len(survival_df)})")
            return None
        
        # Kaplan-Meier
        if km_and_logrank is None:
            logger.error("km_and_logrank not available")
            return None
        try:
            km_stats = km_and_logrank(
                df=survival_df,
                time_col=time_col,
                event_col=event_col,
                group_col=group_col,
                group_a="Low",
                group_b="High",
            )
        except Exception as e:
            logger.error(f"KM analysis failed: {e}")
            return None
        
        # Cox Proportional Hazards
        if cox_hr_util is None:
            logger.error("cox_hr_util not available")
            hr, hr_lo, hr_hi, cox_p = None, None, None, None
        else:
            try:
                hr, (hr_lo, hr_hi), cox_p = cox_hr_util(
                sub=survival_df,
                time_col=time_col,
                event_col=event_col,
                group_col=group_col,
                pos_label="High",
            )
            except Exception as e:
                logger.error(f"Cox regression failed: {e}")
                hr, hr_lo, hr_hi, cox_p = None, None, None, None
        
        return SurvivalAnalysisResult(
            logrank_p_value=km_stats.get("p_value"),
            logrank_statistic=km_stats.get("test_statistic"),
            median_survival_high=km_stats.get("median_days_b"),
            median_survival_low=km_stats.get("median_days_a"),
            cox_hr=hr,
            cox_hr_ci=[hr_lo, hr_hi] if hr is not None else None,
            cox_p_value=cox_p,
        )
    
    def _validate_statistically(
        self,
        df: pd.DataFrame,
        biomarker: Any,
        endpoint: Any,
        comparator: Any,
    ) -> tuple[Optional[ModelMetrics], Optional[ModelMetrics], Optional[ModelComparison]]:
        """Run statistical validation (LogReg + AUROC + DeLong test)."""
        # Filter to valid data
        valid_df = df[
            df[["endpoint_label"] + comparator.predictors].notna().all(axis=1)
        ].copy()
        
        if len(valid_df) < 20:
            logger.warning(f"Insufficient data for classification (n={len(valid_df)})")
            return None, None, None
        
        y = valid_df["endpoint_label"].values
        
        # Baseline model
        if logistic_auroc_cv is None:
            logger.error("logistic_auroc_cv not available")
            return None, None, None
        try:
            X_baseline = valid_df[comparator.predictors].values
            baseline_result = logistic_auroc_cv(X_baseline, y, cv=5)
            baseline_metrics = ModelMetrics(
                auroc=baseline_result["auroc"],
                auroc_ci=[baseline_result["ci_lower"], baseline_result["ci_upper"]],
                sensitivity=baseline_result["sensitivity"],
                specificity=baseline_result["specificity"],
                ppv=baseline_result["ppv"],
                npv=baseline_result["npv"],
            )
        except Exception as e:
            logger.error(f"Baseline model validation failed: {e}")
            baseline_metrics = None
        
        # Surrogate model
        surrogate_name = f"{biomarker.name.lower().replace('/', '_').replace(' ', '_')}_surrogate"
        surrogate_predictors = [surrogate_name] + comparator.predictors
        
        try:
            X_surrogate = valid_df[surrogate_predictors].values
            surrogate_result = logistic_auroc_cv(X_surrogate, y, cv=5)
            surrogate_metrics = ModelMetrics(
                auroc=surrogate_result["auroc"],
                auroc_ci=[surrogate_result["ci_lower"], surrogate_result["ci_upper"]],
                sensitivity=surrogate_result["sensitivity"],
                specificity=surrogate_result["specificity"],
                ppv=surrogate_result["ppv"],
                npv=surrogate_result["npv"],
            )
        except Exception as e:
            logger.error(f"Surrogate model validation failed: {e}")
            surrogate_metrics = None
        
        # Model comparison (DeLong test)
        model_comparison = None
        if baseline_metrics and surrogate_metrics and compare_models is not None:
            try:
                from sklearn.linear_model import LogisticRegression
                from sklearn.model_selection import cross_val_predict
                
                baseline_model = LogisticRegression(max_iter=1000, random_state=42)
                surrogate_model = LogisticRegression(max_iter=1000, random_state=42)
                
                baseline_scores = cross_val_predict(
                    baseline_model, X_baseline, y, cv=5, method='predict_proba'
                )[:, 1]
                surrogate_scores = cross_val_predict(
                    surrogate_model, X_surrogate, y, cv=5, method='predict_proba'
                )[:, 1]
                
                comparison_result = compare_models(
                    y,
                    baseline_scores,
                    surrogate_scores,
                    baseline_name=comparator.name,
                    surrogate_name=f"{biomarker.name} + {comparator.name}",
                )
                
                model_comparison = ModelComparison(
                    improvement=comparison_result["comparison"]["improvement"],
                    improvement_pct=comparison_result["comparison"]["improvement_pct"],
                    is_significant=comparison_result["comparison"]["is_significant"],
                    delong_p_value=comparison_result["delong_test"]["p_value"],
                )
            except Exception as e:
                logger.error(f"Model comparison failed: {e}")
        
        return baseline_metrics, surrogate_metrics, model_comparison
    
    async def _generate_publication_package(
        self,
        request: SurrogateValidationRequest,
        cohort_df: pd.DataFrame,
        literature_evidence: Optional[LiteratureEvidence],
        survival_result: Optional[SurvivalAnalysisResult],
        baseline_metrics: Optional[ModelMetrics],
        surrogate_metrics: Optional[ModelMetrics],
        model_comparison: Optional[ModelComparison],
        output_dir: str,
    ) -> Dict[str, str]:
        """Generate publication package (figures, tables, manuscript draft)."""
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        
        output_files = {}
        
        # Save cohort data
        cohort_file = output_path / "cohort_for_validation.json"
        cohort_data = {
            "cohort": {
                "patients": cohort_df.to_dict("records"),
            },
        }
        cohort_file.write_text(json.dumps(cohort_data, indent=2))
        output_files["cohort"] = str(cohort_file)
        
        # Save validation results
        results_file = output_path / "validation_results.json"
        results = {
            "hypothesis": f"{request.biomarker.name} predicts {request.endpoint.name}",
            "literature_evidence": literature_evidence.dict() if literature_evidence else None,
            "survival_analysis": survival_result.dict() if survival_result else None,
            "baseline_model": baseline_metrics.dict() if baseline_metrics else None,
            "surrogate_model": surrogate_metrics.dict() if surrogate_metrics else None,
            "model_comparison": model_comparison.dict() if model_comparison else None,
        }
        results_file.write_text(json.dumps(results, indent=2))
        output_files["results"] = str(results_file)
        
        # Generate markdown summary
        summary_file = output_path / "VALIDATION_SUMMARY.md"
        summary_lines = [
            f"# Surrogate Validation: {request.biomarker.name}",
            "",
            f"**Hypothesis:** {request.biomarker.name} predicts {request.endpoint.name}",
            f"**Disease:** {request.disease}",
            f"**Cohort:** {request.cohort_source}",
            "",
        ]
        
        if literature_evidence:
            summary_lines.extend([
                "## Literature Evidence",
                f"- **Papers Found:** {literature_evidence.papers_found}",
                f"- **Evidence Tier:** {literature_evidence.evidence_tier}",
                "",
            ])
        
        if survival_result:
            summary_lines.extend([
                "## Survival Analysis",
                f"- **Log-rank p-value:** {survival_result.logrank_p_value:.4f}",
                f"- **Cox HR:** {survival_result.cox_hr:.2f} ({survival_result.cox_hr_ci[0]:.2f}-{survival_result.cox_hr_ci[1]:.2f})",
                "",
            ])
        
        if baseline_metrics and surrogate_metrics:
            summary_lines.extend([
                "## Model Comparison",
                f"- **Baseline AUROC:** {baseline_metrics.auroc:.3f}",
                f"- **Surrogate AUROC:** {surrogate_metrics.auroc:.3f}",
                "",
            ])
            if model_comparison:
                summary_lines.append(f"- **Improvement:** {model_comparison.improvement:+.3f} ({model_comparison.improvement_pct:+.1f}%), p={model_comparison.delong_p_value:.4f}")
        
        summary_file.write_text("\n".join(summary_lines))
        output_files["summary"] = str(summary_file)
        
        return output_files

