"""Versioned sensitivity endpoint; does not overwrite recurrence-only ground truth."""
from __future__ import annotations
import pandas as pd

def add_death_composite_183d(df):
    out=df.copy(); death_days=pd.to_numeric(out['days_to_death'],errors='coerce')
    death_event=out['vital_status'].astype(str).str.lower().eq('deceased')
    early=death_event & death_days.lt(183)
    out['endpoint_diagnosis_to_recurrence_or_death_183d']=out['endpoint_class_d183']
    out.loc[early,'endpoint_diagnosis_to_recurrence_or_death_183d']='RESISTANT'
    out['early_death_composite_event']=early
    out['endpoint_contract_note']='Sensitivity composite only: all-cause death is not proof of platinum resistance.'
    return out
