#!/usr/bin/env python3
import json
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score, brier_score_loss
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data/track_b_public_v1"
CORR = ROOT / "data/track_b_public_v1_1"
GENES5 = ["MFAP4", "KRAS", "CCNE1", "NF1", "PTEN"]

expr = pd.read_parquet(DATA / "track_b_14gene_expression.parquet")
pheno = pd.read_parquet(CORR / "track_b_phenotypes_v1_1.parquet")
genes = [c for c in expr if c not in ["public_sample_id", "cohort_accession"]]
df = pheno.merge(expr, on=["public_sample_id", "cohort_accession"], validate="one_to_one")
df = df[df.included_in_analysis_set & df.endpoint_class_d183.isin(["RESISTANT", "SENSITIVE"])].copy()
df["y"] = (df.endpoint_class_d183 == "RESISTANT").astype(int)

def loco(features):
    out=[]
    for held in sorted(df.cohort_accession.unique()):
        tr=df[df.cohort_accession!=held]; te=df[df.cohort_accession==held]
        scale=StandardScaler().fit(tr[features])
        model=LogisticRegression(C=1.0,solver="liblinear",max_iter=5000).fit(scale.transform(tr[features]),tr.y)
        p=model.predict_proba(scale.transform(te[features]))[:,1]
        out.append({"cohort":held,"events":int(te.y.sum()),"auc":roc_auc_score(te.y,p),"brier":brier_score_loss(te.y,p),"baseline":brier_score_loss(te.y,np.repeat(tr.y.mean(),len(te)))})
    return out

payload={"frozen_five":loco(GENES5),"full_14":loco(genes)}
print(json.dumps(payload,indent=2,sort_keys=True))
