import json
from pathlib import Path
ROOT=Path(__file__).parent

def test_nfe3_closes_selection_sensitivity_without_probability_claim():
 r=json.loads((ROOT/'NFE3_SELECTION_BIAS_RESULT.json').read_text())
 assert r['primary_set']['n']==98 and r['primary_set']['events']==20
 assert abs(r['primary_set']['raw_s3_protective_auc']-0.728525641025641)<1e-12
 ci=r['delta_auc_clinical_to_plus_s3_imputed']['bootstrap_95ci']
 assert ci[0]>0
 assert r['primary_set']['models']['clinical_plus_s3']['brier_skill']<0
 assert r['probability_claim_authorized'] is False

def test_source_manifest_is_pinned():
 m=json.loads((ROOT/'CLINICAL_PROOF_SOURCE_MANIFEST.json').read_text())
 assert m['archive_sha256']=='2f7f15417e3a5076633dd75abbad75a26285d94ec1e26f8f22ebf10d337a0a3f'
 assert len(m['members'])==3

def test_remaining_external_gates_are_operation_specific():
    s=json.loads((ROOT/'CLINICAL_PROOF_EXECUTION_STATUS.json').read_text())
    assert s['executed']['NFE3_selection_bias_sensitivity']['status']=='COMPLETE'
    assert s['executed']['NFE1_framework_crosswalk']['status']=='COMPLETE'
    assert s['executed']['NFE2_purity_ploidy']['status']=='COMPLETE'
    assert s['unblocked_sources']['segmented_cn_member']['sha256_verified_download']=='eb750082781495f4b548d907525be18dd368a2e43cc772574100e36254f0159f'
    assert s['claim_boundary']=={'ranking_only':True,'absolute_probability':False,'threshold_locked':False,'clinical_validation':False}

def test_nfe1_and_nfe2_receipt_parity_and_confounder_survival():
    r=json.loads((ROOT/'NFE1_NFE2_RECEIPT.json').read_text())
    assert r['sample_level_parity']['n']==126
    assert r['patient_level']['n']==98
    assert r['sample_level_parity']['spearman_rho']>0.998
    assert r['sample_level_parity']['icc_2_1_absolute']>0.999
    assert r['sample_level_parity']['call_concordance_at_0_075']==1.0
    assert r['adjusted_logistic']['native_s3']['s3_or_per_sd']<0.5
    assert r['adjusted_logistic']['native_s3']['p']<0.05

def test_track_b_postchemo_calendar_sensitivity_proxy_boundary():
    t=json.loads((ROOT/'TRACK_B_POSTCHEMO_CALENDAR_SENSITIVITY.json').read_text())
    assert 'last-platinum dates unavailable' in t['calendar_assumption']
    assert t['results']['strict_platinum']['postchemo_330_vs_540']['within_cohort_z']['within_cohort_event_weighted_loco_auc']>0.64

def test_candidate_cutpoint_is_enrichment_not_clinical_lock():
    c=json.loads((ROOT/'S3_CANDIDATE_CUTPOINT_CONTRACT.json').read_text())
    assert c['value']==0.075 and c['locked'] is False
    assert c['operating_point']=={'fn':6,'fp':19,'npv':0.9076923076923077,'ppv':0.42424242424242425,'sensitivity':0.7,'specificity':0.7564102564102564,'tn':59,'tp':14}
    assert c['clinical_triage_authorized'] is False
