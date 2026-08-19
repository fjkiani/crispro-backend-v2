"""RNA proxy for a T-cell-inflamed Immunoscore-IC-like state (research only)."""
from __future__ import annotations
import numpy as np

IMMUNOSCORE_GENES=("CD8A","CD3E","GZMB","PRF1","CXCL9")

class ImmunoscoreProxyError(ValueError): pass

class ImmunoscoreTranscriptomicProxy:
    """Locked equal-weight proxy; requires all five genes and training references."""
    def fit(self, expression, feature_names):
        names=list(feature_names); missing=[g for g in IMMUNOSCORE_GENES if g not in names]
        if missing: raise ImmunoscoreProxyError(f'NOT_EVALUABLE_MISSING_IMMUNOSCORE_GENES:{missing}')
        X=np.asarray(expression,float)[:,[names.index(g) for g in IMMUNOSCORE_GENES]]
        if not np.isfinite(X).all(): raise ImmunoscoreProxyError('non-finite expression')
        self.mean_=X.mean(0); self.sd_=np.where(X.std(0,ddof=1)>1e-8,X.std(0,ddof=1),1.0); return self
    def transform(self,expression,feature_names):
        names=list(feature_names); missing=[g for g in IMMUNOSCORE_GENES if g not in names]
        if missing: raise ImmunoscoreProxyError(f'NOT_EVALUABLE_MISSING_IMMUNOSCORE_GENES:{missing}')
        X=np.asarray(expression,float)[:,[names.index(g) for g in IMMUNOSCORE_GENES]]
        return ((X-self.mean_)/self.sd_).mean(1)

def identify_primed_mss(msi_status,proxy_score,quantile=0.80):
    """Identify high-proxy MSS samples; threshold must come from a locked reference set."""
    status=np.asarray(msi_status,dtype=str); score=np.asarray(proxy_score,float)
    mss=np.isin(np.char.upper(status),["MSS","MSI-STABLE","MICROSATELLITE_STABLE"])
    if not mss.any(): raise ImmunoscoreProxyError('NOT_EVALUABLE_NO_MSS_LABELS')
    cut=float(np.quantile(score[mss],quantile))
    return {'threshold':cut,'primed_mss':mss & (score>=cut),'research_only':True}
