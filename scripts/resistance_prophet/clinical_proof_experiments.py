from __future__ import annotations
import argparse, hashlib, json, zipfile
from pathlib import Path
import numpy as np, pandas as pd
from scipy.stats import fisher_exact
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss
from sklearn.model_selection import RepeatedStratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
ARCHIVE_SHA256='2f7f15417e3a5076633dd75abbad75a26285d94ec1e26f8f22ebf10d337a0a3f'

def metric(y,p):
 prev=float(np.mean(y)); return {'auc':float(roc_auc_score(y,p)),'auprc':float(average_precision_score(y,p)),
 'brier':float(brier_score_loss(y,p)),'prevalence_brier':prev*(1-prev),'brier_skill':float(1-brier_score_loss(y,p)/(prev*(1-prev)))}
def oof(X,y,seed=314159):
 cv=RepeatedStratifiedKFold(n_splits=5,n_repeats=20,random_state=seed); pred=np.zeros((len(y),20)); count=np.zeros(len(y),int)
 for tr,te in cv.split(X,y):
  m=make_pipeline(SimpleImputer(strategy='median',add_indicator=True),StandardScaler(),LogisticRegression(C=1,max_iter=5000,class_weight='balanced'))
  m.fit(X[tr],y[tr]); col=count[te]; pred[te,col]=m.predict_proba(X[te])[:,1]; count[te]+=1
 assert np.all(count==20); return pred.mean(1)
def run(archive,out):
 archive=Path(archive); digest=hashlib.sha256(archive.read_bytes()).hexdigest()
 if digest!=ARCHIVE_SHA256: raise ValueError(f'archive checksum mismatch:{digest}')
 with zipfile.ZipFile(archive) as z:
  def read(name): return pd.read_csv(z.open('source_data/'+name),sep='\t')
  f1,f2,f4=read('figure_1B_layer_1.tsv'),read('figure_2.tsv'),read('figure_4A.tsv')
 clinical=f1.groupby('britroc_number',as_index=False).first()[['britroc_number','pt_sensitivity_at_reg']]
 cov=f2.groupby('britroc_number',as_index=False).first()[['britroc_number','age','tumour_stage_at_diagnosis','num_lines']]
 cov['covariate_source_present']=1.0
 cov['advanced_stage']=(pd.to_numeric(cov.tumour_stage_at_diagnosis,errors='coerce')>=3).astype(float)
 cov.loc[cov.tumour_stage_at_diagnosis.isna(),'advanced_stage']=np.nan
 cov['prior_lines']=pd.to_numeric(cov.num_lines,errors='coerce')
 f4['britroc_number']=f4.PATIENT_ID.str.extract(r'(\d+)').astype(int)
 sig=f4[f4.group.eq('arx')].pivot_table(index=['britroc_number','SAMPLE_ID'],columns='signature',values='value').groupby('britroc_number').mean().reset_index()
 d=clinical.merge(sig,on='britroc_number',how='left').merge(cov,on='britroc_number',how='left')
 d=d.dropna(subset=['s3']).copy(); y=d.pt_sensitivity_at_reg.eq('resistant').astype(int).to_numpy()
 features=['age','advanced_stage','prior_lines']; Xc=d[features].to_numpy(float); Xs=d[['s3']].to_numpy(float); Xcs=d[features+['s3']].to_numpy(float)
 pred={'clinical':oof(Xc,y),'s3':oof(Xs,y),'clinical_plus_s3':oof(Xcs,y)}
 metrics={k:metric(y,v) for k,v in pred.items()}
 complete=d['covariate_source_present'].eq(1).to_numpy() & np.isfinite(d['age']).to_numpy() & np.isfinite(d['advanced_stage']).to_numpy(); yc=y[complete]
 complete_metrics={k:metric(yc,oof(X[complete],yc)) for k,X in {'clinical':Xc,'s3':Xs,'clinical_plus_s3':Xcs}.items()}
 rng=np.random.default_rng(20260819); deltas=[]
 for _ in range(5000):
  idx=rng.integers(0,len(y),len(y))
  if len(np.unique(y[idx]))<2: continue
  deltas.append(roc_auc_score(y[idx],pred['clinical_plus_s3'][idx])-roc_auc_score(y[idx],pred['clinical'][idx]))
 dropped=~complete; table=[[int(y[complete].sum()),int((1-y[complete]).sum())],[int(y[dropped].sum()),int((1-y[dropped]).sum())]]
 odds,pval=fisher_exact(table)
 result={'experiment':'NFE-3_SELECTION_BIAS_SENSITIVITY','source_archive':{'sha256':digest,'bytes':archive.stat().st_size},
 'primary_set':{'n':len(d),'events':int(y.sum()),'raw_s3_protective_auc':float(1-roc_auc_score(y,d.s3)),'models':metrics},
 'complete_case_set':{'n':int(complete.sum()),'events':int(yc.sum()),'models':complete_metrics},
 'selection_test':{'table':table,'fisher_odds_ratio':float(odds),'p':float(pval)},
 'delta_auc_clinical_to_plus_s3_imputed':{'estimate':metrics['clinical_plus_s3']['auc']-metrics['clinical']['auc'],'bootstrap_95ci':[float(np.quantile(deltas,.025)),float(np.quantile(deltas,.975))]},
 'imputation':'median + missing indicators fitted inside each repeated-CV training fold','folds':'5-fold x 20 repeats; identical indices','probability_claim_authorized':False}
 Path(out).write_text(json.dumps(result,indent=2,sort_keys=True)+'\n'); print(json.dumps(result,indent=2))
if __name__=='__main__':
 a=argparse.ArgumentParser(); a.add_argument('archive'); a.add_argument('--out',required=True); x=a.parse_args(); run(x.archive,x.out)
