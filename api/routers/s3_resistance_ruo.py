"""Always-on internal RUO endpoint for native S3 extraction.

This endpoint is production-grade software, not clinically validated decision support.
It never emits an absolute platinum-resistance probability because the S3 logit failed
calibration against prevalence and the available endpoint is not genuine PFI-6.
"""
from typing import List, Literal, Union
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from api.services.models.s3_nmf_extractor import MacintyreS3NMFExtractor, S3ExtractionError

router=APIRouter(prefix='/v1/resistance',tags=['Resistance Prediction RUO'])

S3_CANDIDATE_CUTPOINT=0.075
S3_CUTPOINT_VERSION='s3_candidate_cutpoint.n98.v1'

def _research_stratification(s3:float):
    low=float(s3)<=S3_CANDIDATE_CUTPOINT
    return {
      'research_triage_stratum':('S3_LOW__RESISTANCE_ENRICHED_RESEARCH' if low else 'S3_HIGH__PLATINUM_SENSITIVE_LEANING_RESEARCH'),
      'candidate_cutpoint':S3_CANDIDATE_CUTPOINT,
      'cutpoint_version':S3_CUTPOINT_VERSION,
      'cutpoint_locked':False,
      'research_review_queue_eligible':low,
      'clinical_triage_stratum':'NOT_AUTHORIZED',
      'influences_clinical_routing':False,
      'operating_point':{'development_n':98,'events':20,'sensitivity':0.70,'specificity':0.7564102564102564,'ppv':0.42424242424242425,'npv':0.9076923076923077},
      'warning':'Development-cohort enrichment cut only; PPV 0.424 means most flagged patients were not resistant. No therapy override.'
    }

class CNSegment(BaseModel):
    sample_id:str
    chromosome:Union[str, int]
    start:int=Field(ge=0)
    end:int=Field(gt=0)
    seg_value:float=Field(ge=0)

class S3ResistanceRequest(BaseModel):
    segments:List[CNSegment]=Field(min_length=1)
    genome_build:Literal['hg19']='hg19'
    source_bin_size:int=Field(default=30000,ge=1)
    copy_number_caller:Literal['QDNAseq']='QDNAseq'
    specimen_timing:Literal['diagnosis']='diagnosis'

@router.post('/predict')
async def predict_s3_resistance_ruo(request:S3ResistanceRequest):
    if request.source_bin_size!=30000:
        raise HTTPException(422,'S3 contract requires QDNAseq hg19 30kb source bins')
    try:
        engine=MacintyreS3NMFExtractor()
        result=await run_in_threadpool(engine.extract_and_score_s3,[s.model_dump() for s in request.segments],request.specimen_timing)
    except S3ExtractionError as exc:
        raise HTTPException(422,str(exc)) from exc
    for item in result:
        item['candidate_stratification']=_research_stratification(item['exposures']['s3'])
    return {
      'status':'S3_RUO_STRATIFICATION_OPERATIONAL',
      'model_version':engine.METHOD,
      'results':result,
      'primary_platinum_resistant_probability':None,
      'probability_suppressed_reason':'Calibration failed and AUROC is not patient-level confidence.',
      'endpoint_contract':'DIAGNOSIS_TO_RECURRENCE_183D_RESEARCH_NOT_PFI6',
      'intended_use':'INTERNAL_RUO_STRATIFICATION',
      'clinical_decision_use':'NOT_AUTHORIZED',
      'research_routing':'LOW_S3_CASES_MAY_ENTER_NON_CLINICAL_REVIEW_QUEUE',
      'influences_routing':False,
    }
