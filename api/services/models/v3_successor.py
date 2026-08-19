"""Nonlinear RUO successor candidate: clinical covariates + corrected 14-gene panel."""
from __future__ import annotations
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from api.services.preprocessing.batch_correction import EmpiricalBayesBatchCorrector


class V3SuccessorCandidate:
    MODEL_VERSION='resistance_prophet_v4_candidate.rf_eb.v1'
    def __init__(self, random_state=1729):
        self.corrector=EmpiricalBayesBatchCorrector(prior_strength=10.0)
        self.model=RandomForestClassifier(n_estimators=600,max_depth=4,min_samples_leaf=10,
            max_features='sqrt',class_weight='balanced_subsample',random_state=random_state,n_jobs=-1)

    @staticmethod
    def _clinical(age,late,age_median):
        age=np.asarray(age,dtype=float); late=np.asarray(late,dtype=float)
        missing=~np.isfinite(age); age=age.copy(); age[missing]=age_median
        return np.column_stack([(age-age_median)/10.0,missing.astype(float),late])

    def fit(self,X_genes,platform,age,late,y):
        X=np.asarray(X_genes,dtype=float); y=np.asarray(y,dtype=int)
        self.age_median_=float(np.nanmedian(np.asarray(age,dtype=float)))
        Xc=self.corrector.fit_transform(X,platform)
        self.model.fit(np.column_stack([Xc,self._clinical(age,late,self.age_median_)]),y)
        return self

    def predict_proba(self,X_genes,platform,age,late,require_supported_platform=True):
        Xc,status=self.corrector.transform(X_genes,platform,return_status=True)
        if require_supported_platform and not all(s.supported for s in status):
            unseen=sorted({s.batch for s in status if not s.supported})
            raise ValueError(f'NOT_EVALUABLE_UNSUPPORTED_ASSAY_OR_NORMALIZATION:{unseen}')
        Z=np.column_stack([Xc,self._clinical(age,late,self.age_median_)])
        return self.model.predict_proba(Z)[:,1]
