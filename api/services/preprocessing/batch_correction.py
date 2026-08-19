"""Fold-contained empirical-Bayes location/scale correction for expression panels."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np


@dataclass(frozen=True)
class CorrectionStatus:
    batch: str
    supported: bool
    mode: str


class EmpiricalBayesBatchCorrector:
    """ComBat-style shrinkage of batch means/variances without outcome labels.

    Fit only on the training partition. A batch absent during fit is never assigned
    parameters estimated from the held-out cohort; it receives global scaling and
    is explicitly marked unsupported for platform-specific correction.
    """
    def __init__(self, prior_strength: float = 10.0, eps: float = 1e-8):
        self.prior_strength = float(prior_strength)
        self.eps = float(eps)

    def fit(self, X, batches):
        X=np.asarray(X,dtype=float); batches=np.asarray(batches,dtype=str)
        if X.ndim != 2 or len(X) != len(batches) or not np.isfinite(X).all():
            raise ValueError('finite 2D X and one batch per row required')
        self.global_mean_=X.mean(0); self.global_sd_=X.std(0,ddof=1)
        self.global_sd_=np.where(self.global_sd_ > self.eps,self.global_sd_,1.0)
        self.params_={}
        for batch in np.unique(batches):
            xb=X[batches==batch]; n=len(xb); w=n/(n+self.prior_strength)
            mean=w*xb.mean(0)+(1-w)*self.global_mean_
            if n>1:
                var=w*xb.var(0,ddof=1)+(1-w)*(self.global_sd_**2)
            else: var=self.global_sd_**2
            self.params_[batch]=(mean,np.sqrt(np.maximum(var,self.eps)))
        return self

    def transform(self, X, batches, return_status: bool=False):
        X=np.asarray(X,dtype=float); batches=np.asarray(batches,dtype=str)
        if X.ndim != 2 or len(X) != len(batches) or not np.isfinite(X).all():
            raise ValueError('finite 2D X and one batch per row required')
        out=np.empty_like(X); statuses=[]
        for i,batch in enumerate(batches):
            if batch in self.params_:
                mean,sd=self.params_[batch]; supported=True; mode='TRAINING_BATCH_EB'
            else:
                mean,sd=self.global_mean_,self.global_sd_; supported=False; mode='UNSEEN_BATCH_GLOBAL_FALLBACK'
            out[i]=(X[i]-mean)/sd
            statuses.append(CorrectionStatus(batch,supported,mode))
        return (out,statuses) if return_status else out

    def fit_transform(self,X,batches):
        return self.fit(X,batches).transform(X,batches)


class CovarianceBatchAligner:
    """Label-free CORAL alignment: batch whitening followed by global recoloring."""
    def __init__(self, ridge=1e-3): self.ridge=float(ridge)
    @staticmethod
    def _root(cov, inverse=False):
        val,vec=np.linalg.eigh(cov); val=np.maximum(val,1e-8)
        power=-0.5 if inverse else 0.5
        return (vec*(val**power))@vec.T
    def fit(self,X,batches):
        X=np.asarray(X,float); batches=np.asarray(batches,str); p=X.shape[1]
        self.global_mean_=X.mean(0); gc=np.cov(X,rowvar=False)+self.ridge*np.eye(p)
        self.global_root_=self._root(gc); self.params_={}
        for b in np.unique(batches):
            xb=X[batches==b]; cov=np.cov(xb,rowvar=False)+self.ridge*np.eye(p)
            self.params_[b]=(xb.mean(0),self._root(cov,inverse=True))
        return self
    def transform(self,X,batches,return_status=False):
        X=np.asarray(X,float); batches=np.asarray(batches,str); out=[]; status=[]
        for x,b in zip(X,batches):
            if b in self.params_:
                mean,invroot=self.params_[b]; z=(x-mean)@invroot@self.global_root_+self.global_mean_; ok=True; mode='TRAINING_BATCH_CORAL'
            else:
                z=x; ok=False; mode='UNSEEN_BATCH_UNCORRECTED'
            out.append(z); status.append(CorrectionStatus(b,ok,mode))
        out=np.asarray(out)
        return (out,status) if return_status else out
    def fit_transform(self,X,batches): return self.fit(X,batches).transform(X,batches)
