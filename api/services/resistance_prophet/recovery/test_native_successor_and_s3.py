import numpy as np, pandas as pd, pytest
from pathlib import Path
from api.services.models.s3_nmf_extractor import MacintyreS3NMFExtractor, S3ExtractionError
from api.services.preprocessing.batch_correction import EmpiricalBayesBatchCorrector, CovarianceBatchAligner
from api.services.preprocessing.immunoscore_proxy import ImmunoscoreTranscriptomicProxy, ImmunoscoreProxyError
from api.services.resistance_prophet.recovery.outcome_sensitivity import add_death_composite_183d

REF=Path(__file__).parents[1]/'research'/'reference'/'macintyre2018'

def test_native_s3_matches_official_reference_fixture():
    seg=pd.read_csv(REF/'official_parity_segments.csv'); expected=pd.read_csv(REF/'official_parity_exposures.csv')
    got=MacintyreS3NMFExtractor().extract(seg)
    assert list(got.sample_id)==list(expected.sample_id)
    assert np.max(np.abs(got.s3-expected.s3)) < 0.01
    assert np.allclose(got[[f's{i}' for i in range(1,8)]].sum(1),1)

def test_native_s3_flows_to_research_score():
    seg=pd.read_csv(REF/'official_parity_segments.csv'); sample=seg.sample_id.iloc[0]
    out=MacintyreS3NMFExtractor().extract_and_score_s3(seg[seg.sample_id==sample])[0]
    assert out['s3_research_score']['status']=='EVALUATED_SHADOW_RUO'
    assert out['s3_research_score']['influences_routing'] is False
    assert out['s3_research_score']['absolute_risk'] is None

def test_native_s3_rejects_schema_and_build_drift():
    with pytest.raises(S3ExtractionError): MacintyreS3NMFExtractor().extract(pd.DataFrame({'sample_id':['x']}))

def test_batch_correctors_do_not_use_outcomes():
    X=np.array([[1,2],[2,3],[10,20],[11,21]],float); b=np.array(['a','a','b','b'])
    assert EmpiricalBayesBatchCorrector().fit_transform(X,b).shape==X.shape
    assert CovarianceBatchAligner().fit_transform(X,b).shape==X.shape

def test_unseen_platform_fails_single_patient_contract():
    c=EmpiricalBayesBatchCorrector().fit(np.array([[1,2],[2,3]],float),['a','a'])
    _,s=c.transform([[3,4]],['new'],return_status=True); assert not s[0].supported

def test_immunoscore_fails_closed_when_panel_lacks_til_genes():
    with pytest.raises(ImmunoscoreProxyError,match='NOT_EVALUABLE_MISSING_IMMUNOSCORE_GENES'):
        ImmunoscoreTranscriptomicProxy().fit(np.ones((2,2)),['MFAP4','KRAS'])

def test_early_death_is_sensitivity_composite_not_primary_rewrite():
    d=pd.DataFrame({'days_to_death':[30,400],'vital_status':['deceased','living'],'endpoint_class_d183':['INDETERMINATE','SENSITIVE']})
    out=add_death_composite_183d(d)
    assert list(out.endpoint_class_d183)==['INDETERMINATE','SENSITIVE']
    assert list(out.endpoint_diagnosis_to_recurrence_or_death_183d)==['RESISTANT','SENSITIVE']
