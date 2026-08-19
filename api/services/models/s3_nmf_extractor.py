"""Native Python extraction of the seven Macintyre ovarian CN signatures.

Implements the published six segment-feature families, canonical mixture-model
posterior components, and fixed-basis non-negative projection. No R runtime or
subprocess is used in inference.
"""
from __future__ import annotations
import hashlib, json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import norm, poisson
from sklearn.decomposition import non_negative_factorization

REF=Path(__file__).parents[1]/'resistance_prophet'/'research'/'reference'/'macintyre2018'
REQUIRED=('sample_id','chromosome','start','end','seg_value')
FEATURE_ORDER=('segsize','bp10MB','osCN','changepoint','copynumber','bpchrarm')

class S3ExtractionError(ValueError): pass

class MacintyreS3NMFExtractor:
    METHOD='macintyre_2018_cn_signature_exposure.python_native.v1'
    GENOME_BUILD='hg19'
    def __init__(self, reference_dir=REF):
        self.reference_dir=Path(reference_dir)
        manifest=json.loads((self.reference_dir/'MANIFEST.json').read_text())
        for name,meta in manifest.items():
            p=self.reference_dir/name
            if hashlib.sha256(p.read_bytes()).hexdigest()!=meta['sha256']:
                raise S3ExtractionError(f'reference checksum mismatch:{name}')
        sig=pd.read_csv(self.reference_dir/'signatures_normalised.csv',index_col=0)
        self.component_names=sig.index.tolist(); self.signature_names=sig.columns.tolist()
        self.H=sig.to_numpy(float).T  # 7 signatures x 36 components
        self.models=json.loads((self.reference_dir/'mixture_models.json').read_text())
        chrom=pd.read_csv(self.reference_dir/'hg19_chrom_sizes.csv')
        self.chrom_len={str(r.V1).replace('chr',''):int(r.V2) for r in chrom.itertuples()}
        gap=pd.read_csv(self.reference_dir/'gap_hg19.csv')
        cen=gap[gap.V8.eq('centromere')]
        self.centromere={str(r.V2).replace('chr',''):(float(r.V3),float(r.V4)) for r in cen.itertuples()}

    @staticmethod
    def _chrom(x):
        s=str(x).replace('chr',''); return s.upper()

    def validate_segments(self,segments):
        d=pd.DataFrame(segments).copy()
        missing=[c for c in REQUIRED if c not in d]
        if missing: raise S3ExtractionError(f'missing columns:{missing}')
        if d.empty: raise S3ExtractionError('no segments')
        for c in ('start','end','seg_value'): d[c]=pd.to_numeric(d[c],errors='raise')
        if not np.isfinite(d[['start','end','seg_value']].to_numpy()).all(): raise S3ExtractionError('non-finite segment value')
        if (d.end<=d.start).any(): raise S3ExtractionError('end must exceed start')
        d['chromosome']=d.chromosome.map(self._chrom)
        if not set(d.chromosome).issubset(self.chrom_len): raise S3ExtractionError('unsupported chromosome/build')
        return d.sort_values(['sample_id','chromosome','start','end']).reset_index(drop=True)

    def _raw_features(self,d):
        vals={k:[] for k in FEATURE_ORDER}
        for sample,g in d.groupby('sample_id',sort=True,observed=True):
            cn=np.maximum(g.seg_value.to_numpy(float),0)
            vals['segsize'].extend((g.end-g.start).to_numpy(float))
            vals['copynumber'].extend(cn)
            cps=[]; osc=[]; arms=[]; bp10=[]
            for chrom,c in g.groupby('chromosome',sort=False,observed=True):
                c=c.sort_values('start'); cv=np.maximum(c.seg_value.to_numpy(float),0)
                if len(cv)>1: cps.extend(np.abs(np.diff(cv)))
                ends=c.end.to_numpy(float)[:-1]
                bins=np.arange(0,self.chrom_len[chrom]+10_000_000,10_000_000)
                bp10.extend(np.histogram(ends,bins=bins)[0].tolist())
                rounded=np.rint(cv).astype(int); count=0
                for j in range(2,len(rounded)):
                    if rounded[j]==rounded[j-2] and rounded[j]!=rounded[j-1]: count+=1
                    else: osc.append(count); count=0
                if chrom in self.centromere and len(c)>1:
                    cs,ce=self.centromere[chrom]
                    starts=c.start.to_numpy(float)[1:]; ends2=c.end.to_numpy(float)[:-1]
                    p=sum((starts<=cs)&(ends2<=cs)); q=sum((starts>=ce)&(ends2>=ce))
                    arms.extend([p,q])
            vals['changepoint'].extend(cps or [0.0]); vals['osCN'].extend(osc or [0.0])
            vals['bpchrarm'].extend(arms or [0.0]); vals['bp10MB'].extend(bp10 or [0.0])
        return vals

    def _component_vector(self,raw):
        out=[]; names=[]
        for feat in FEATURE_ORDER:
            model=sorted(self.models[feat],key=lambda x:x['Mean']); x=np.asarray(raw[feat],float)
            likelihood=[]
            for m in model:
                if 'SD' in m: z=norm.pdf(x,loc=m['Mean'],scale=m['SD'])
                else: z=poisson.pmf(np.rint(np.maximum(x,0)).astype(int),mu=m['Mean'])
                likelihood.append(z*m['Weight'])
            L=np.column_stack(likelihood); den=L.sum(1,keepdims=True)
            post=np.divide(L,den,out=np.zeros_like(L),where=den>0).sum(0)
            out.extend(post); names.extend(f'{feat}{i+1}' for i in range(len(model)))
        if names!=self.component_names: raise S3ExtractionError('canonical component order mismatch')
        return np.asarray(out,float)

    def extract(self,segments):
        d=self.validate_segments(segments); rows=[]
        for sample,g in d.groupby('sample_id',sort=True,observed=True):
            v=self._component_vector(self._raw_features(g))[None,:]
            w0=np.full((1,7),max(v.mean()/7,1e-3))
            W,_,n_iter=non_negative_factorization(v,H=self.H,W=w0,n_components=7,init='custom',update_H=False,
                solver='mu',beta_loss='frobenius',max_iter=5000,tol=1e-8,random_state=0)
            exposure=W[0]; total=exposure.sum()
            if not np.isfinite(total) or total<=0: raise S3ExtractionError('non-negative projection failed')
            exposure=exposure/total; exposure[exposure<0.01]=0; exposure=exposure/exposure.sum()
            row={'sample_id':str(sample),'method':self.METHOD,'genome_build':self.GENOME_BUILD,'n_iter':int(n_iter)}
            row.update({k:float(v) for k,v in zip(self.signature_names,exposure)}); rows.append(row)
        return pd.DataFrame(rows)

    def extract_and_score_s3(self,segments,specimen_timing='diagnosis'):
        from api.services.resistance_prophet.research.s3_precomputed import evaluate
        exposures=self.extract(segments); results=[]
        source_sha=hashlib.sha256(pd.DataFrame(segments).to_csv(index=False).encode()).hexdigest()
        for r in exposures.to_dict('records'):
            score=evaluate({'sample_id':r['sample_id'],'value':r['s3'],'units':'exposure_fraction','specimen_timing':specimen_timing,
                'calculation_method':self.METHOD,'source_artifact_sha256':source_sha,'assay':'QDNAseq hg19 segmented CN'})
            results.append({'exposures':r,'s3_research_score':score})
        return results
