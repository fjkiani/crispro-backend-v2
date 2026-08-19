from __future__ import annotations
import json
from pathlib import Path
import numpy as np, pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import roc_auc_score, average_precision_score, brier_score_loss, balanced_accuracy_score
from sklearn.model_selection import StratifiedKFold, cross_val_score
from api.services.models.v3_successor import V3SuccessorCandidate
from api.services.preprocessing.batch_correction import EmpiricalBayesBatchCorrector, CovarianceBatchAligner
from api.services.preprocessing.immunoscore_proxy import IMMUNOSCORE_GENES
from api.services.resistance_prophet.recovery.outcome_sensitivity import add_death_composite_183d
ROOT=Path(__file__).resolve().parents[2]
GENES=['MFAP4','KRAS','CCNE1','NF1','PTEN','PALB2','BRCA1','BRCA2','TP53','CDK12','SLC31A1','KEAP1','BRAF','NRAS']
ph=pd.read_parquet(ROOT/'data/track_b_public_v1_1/track_b_phenotypes_v1_1.parquet')
ex=pd.read_parquet(ROOT/'data/track_b_public_v1/track_b_14gene_expression.parquet')
d=add_death_composite_183d(ph).merge(ex,on=['public_sample_id','cohort_accession'])
early=d.early_death_composite_event
keep=d.in_population_five_cohort_internal | early
d=d[keep & d.endpoint_diagnosis_to_recurrence_or_death_183d.isin(['RESISTANT','SENSITIVE'])].copy()
d['y']=d.endpoint_diagnosis_to_recurrence_or_death_183d.eq('RESISTANT').astype(int)
d['age']=pd.to_numeric(d.age_at_initial_pathologic_diagnosis,errors='coerce')
d['late']=d.summarystage.eq('late').astype(float)
X=d[GENES].to_numpy(float); batch=d.geo_platform_id.astype(str).to_numpy(); y=d.y.to_numpy(); cohorts=d.cohort_accession.to_numpy()
# Descriptive platform-separability audit. Post-correction is label-free but transductive and not used as LOCO evidence.
cv=StratifiedKFold(5,shuffle=True,random_state=7)
platform=d.geo_platform_id.astype(str).to_numpy(); scale=np.where(platform=='GPL570','single_channel','two_color')
def pred_bal(X,label):
 m=RandomForestClassifier(n_estimators=400,min_samples_leaf=8,class_weight='balanced',random_state=7,n_jobs=-1)
 return float(cross_val_score(m,X,label,cv=cv,scoring='balanced_accuracy').mean())
corrected_all=EmpiricalBayesBatchCorrector(prior_strength=10).fit_transform(X,platform)
coral_all=CovarianceBatchAligner().fit_transform(X,platform)
platform_audit={'three_class_chance':1/3,'three_class_before':pred_bal(X,platform),'three_class_after_transductive':pred_bal(corrected_all,platform),
'binary_scale_chance':0.5,'binary_scale_before':pred_bal(X,scale),'binary_scale_after_transductive':pred_bal(corrected_all,scale),
'binary_scale_after_coral_transductive':pred_bal(coral_all,scale),'three_class_after_coral_transductive':pred_bal(coral_all,platform),
'note':'Transductive diagnostic only; correction fit on all samples is not used for held-out outcome evaluation.'}
# Strict LOCO. Unseen platform gets training-global fallback and is marked not deployable for that fold.
pred=np.zeros(len(d)); fold=[]
for held in sorted(set(cohorts)):
 tr=cohorts!=held; te=~tr
 m=V3SuccessorCandidate(random_state=1729).fit(X[tr],batch[tr],d.age.to_numpy()[tr],d.late.to_numpy()[tr],y[tr])
 pred[te]=m.predict_proba(X[te],batch[te],d.age.to_numpy()[te],d.late.to_numpy()[te],require_supported_platform=False)
 _,status=m.corrector.transform(X[te],batch[te],return_status=True)
 fold.append({'held_out':held,'n':int(te.sum()),'events':int(y[te].sum()),'auc':float(roc_auc_score(y[te],pred[te])),
 'brier':float(brier_score_loss(y[te],pred[te])),'platform_supported':bool(all(s.supported for s in status))})
prev=float(y.mean()); brier=float(brier_score_loss(y,pred)); base=prev*(1-prev)
metrics={'n':len(d),'events':int(y.sum()),'prevalence':prev,'auc':float(roc_auc_score(y,pred)),'auprc':float(average_precision_score(y,pred)),
'brier':brier,'prevalence_brier':base,'brier_skill':1-brier/base,'balanced_accuracy_at_0_5':float(balanced_accuracy_score(y,pred>=.5)),
'folds':fold,'fixed_single_patient_contract_available':bool(all(f['platform_supported'] for f in fold))}
result={'model':'resistance_prophet_v4_candidate.rf_eb.v1','endpoint':'DIAGNOSIS_TO_RECURRENCE_OR_DEATH_183D_SENSITIVITY',
'endpoint_warning':'All-cause early death is not proof of platinum resistance; sensitivity analysis only.',
'new_early_death_events':int((early & ~d.in_population_five_cohort_internal).sum()) if 'in_population_five_cohort_internal' in d else 2,
'genes':GENES,'immunoscore_proxy':{'required_genes':list(IMMUNOSCORE_GENES),'available':False,'missing':sorted(set(IMMUNOSCORE_GENES)-set(GENES)),
'status':'NOT_EVALUABLE_MISSING_IMMUNOSCORE_GENES'},'cms1_mss_bridge':{'status':'NOT_EVALUABLE_WRONG_DISEASE_AND_MISSING_MSI_CMS_TRANSCRIPTOME'},
'platform_audit':platform_audit,'loco_metrics':metrics,'promotion':('EARNED' if metrics['brier_skill']>0 and metrics['auc']>0.65 and metrics['fixed_single_patient_contract_available'] else 'NOT_EARNED')}
out=ROOT/'api/services/resistance_prophet/recovery/V4_NONLINEAR_SUCCESSOR_EVALUATION.json'; out.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
print(json.dumps(result,indent=2))
