import asyncio
import pandas as pd
from pathlib import Path
from api.routers.s3_resistance_ruo import CNSegment,S3ResistanceRequest,predict_s3_resistance_ruo,router,_research_stratification
from api.services.resistance_prophet.research.shadow import build_research_shadow

REF=Path(__file__).parents[1]/'research'/'reference'/'macintyre2018'

def request_for_first_fixture():
    d=pd.read_csv(REF/'official_parity_segments.csv'); d=d[d.sample_id==d.sample_id.iloc[0]]
    return S3ResistanceRequest(segments=[CNSegment(**r) for r in d.to_dict('records')])

def test_raw_segments_run_through_always_on_ruo_endpoint():
    out=asyncio.run(predict_s3_resistance_ruo(request_for_first_fixture()))
    assert out['status']=='S3_RUO_STRATIFICATION_OPERATIONAL'
    assert out['results'][0]['s3_research_score']['status']=='EVALUATED_SHADOW_RUO'
    assert out['primary_platinum_resistant_probability'] is None
    assert out['influences_routing'] is False
    assert out['clinical_decision_use']=='NOT_AUTHORIZED'
    strat=out['results'][0]['candidate_stratification']
    assert strat['clinical_triage_stratum']=='NOT_AUTHORIZED'
    assert strat['influences_clinical_routing'] is False
    assert strat['cutpoint_locked'] is False

def test_track_b_is_deprecated_and_inactive():
    block=build_research_shadow(expression={'MFAP4':1,'KRAS':1,'CCNE1':1,'NF1':1,'PTEN':1},env={'ZETA_S3_RESEARCH_ENABLED':'1'})
    tb=block['models']['track_b_v3']
    assert tb['lifecycle']=='DEPRECATED_FAILED_VALIDATION'
    assert tb['active_scoring'] is False

def test_versioned_route_is_registered_on_router():
    assert any(r.path=='/v1/resistance/predict' and 'POST' in r.methods for r in router.routes)

def test_candidate_cutpoint_boundary_is_explicit_and_nonclinical():
    low=_research_stratification(0.075); high=_research_stratification(0.0750001)
    assert low['research_triage_stratum']=='S3_LOW__RESISTANCE_ENRICHED_RESEARCH'
    assert low['research_review_queue_eligible'] is True
    assert high['research_triage_stratum']=='S3_HIGH__PLATINUM_SENSITIVE_LEANING_RESEARCH'
    assert high['research_review_queue_eligible'] is False
    assert low['influences_clinical_routing'] is False
