"""Always-on internal RUO endpoint for native S3 extraction.

This endpoint is production-grade software, not clinically validated decision support.
It never emits an absolute platinum-resistance probability because the S3 logit failed
calibration against prevalence and the available endpoint is not genuine PFI-6.
"""
from typing import List, Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from api.services.models.s3_nmf_extractor import MacintyreS3NMFExtractor, S3ExtractionError

router=APIRouter(prefix='/v1/resistance',tags=['Resistance Prediction RUO'])

class CNSegment(BaseModel):
    sample_id:str
    chromosome:str|int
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
    return {
      'status':'S3_RUO_STRATIFICATION_OPERATIONAL',
      'model_version':engine.METHOD,
      'results':result,
      'primary_platinum_resistant_probability':None,
      'probability_suppressed_reason':'Calibration failed and AUROC is not patient-level confidence.',
      'endpoint_contract':'DIAGNOSIS_TO_RECURRENCE_183D_RESEARCH_NOT_PFI6',
      'intended_use':'INTERNAL_RUO_STRATIFICATION',
      'clinical_decision_use':'NOT_AUTHORIZED',
      'influences_routing':False,
    }
