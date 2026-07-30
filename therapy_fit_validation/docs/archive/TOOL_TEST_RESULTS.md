# Tool Testing Results: cBioPortal API for RNA Expression Data

## Test Date: 2026-01-25

### ✅ TEST PASSED: cBioPortal API Works

**Test**: Direct API call to cBioPortal for TCGA-OV expression data

**Results**:
1. **Study Found**: `ov_tcga` (TCGA Ovarian Cancer)
2. **RNA-seq Profile Found**: `ov_tcga_rna_seq_v2_mrna` (RNA Seq V2 RSEM)
3. **Expression Data Retrievable**: ✅ Successfully fetched expression values for BRCA1

**API Endpoints Used**:
```python
# 1. List molecular profiles
GET /api/studies/ov_tcga/molecular-profiles

# 2. Get samples
GET /api/studies/ov_tcga/samples

# 3. Fetch expression data
POST /api/molecular-profiles/ov_tcga_rna_seq_v2_mrna/molecular-data/fetch
{
  "sampleIds": ["TCGA-04-1331-01", ...],
  "entrezGeneIds": [672, 675, ...]  # BRCA1=672, BRCA2=675
}
```

**Sample Response**:
```json
{
  "sampleId": "TCGA-04-1331-01",
  "patientId": "TCGA-04-1331",
  "entrezGeneId": 672,
  "value": 0.6708,
  "molecularProfileId": "ov_tcga_rna_seq_v2_mrna"
}
```

### Available Expression Profiles

1. **RNA-seq (Recommended)**: `ov_tcga_rna_seq_v2_mrna` - RNA Seq V2 RSEM
2. **Microarray**: `ov_tcga_mrna` - mRNA expression (microarray)
3. **Z-scores**: Multiple z-score normalized versions available

### Next Steps for Agent

1. **Map Patient IDs**: Match TCGA patient IDs in cohort to sample IDs
2. **Get Gene IDs**: Map HUGO symbols → Entrez Gene IDs for ~100 genes
3. **Batch Fetch**: Fetch expression for all genes × all patients
4. **Format Output**: Convert to `{patient_id: {gene: value, ...}}` format

### Code Example

```python
import httpx

# 1. Get all samples for study
samples = client.get('/api/studies/ov_tcga/samples').json()

# 2. Get Entrez IDs for genes
genes = ['BRCA1', 'BRCA2', 'PIK3CA', ...]  # ~100 genes
entrez_ids = []
for gene in genes:
    r = client.get('/api/genes', params={'geneId': gene})
    if r.json():
        entrez_ids.append(r.json()[0]['entrezGeneId'])

# 3. Fetch expression for all samples × all genes
payload = {
    'sampleIds': [s['sampleId'] for s in samples],
    'entrezGeneIds': entrez_ids
}
expr_data = client.post(
    '/api/molecular-profiles/ov_tcga_rna_seq_v2_mrna/molecular-data/fetch',
    json=payload
).json()

# 4. Transform to patient_id → {gene: value} format
expression_by_patient = {}
for row in expr_data:
    patient_id = row['patientId']
    gene_id = row['entrezGeneId']
    value = row['value']
    # Map Entrez ID back to gene symbol
    gene_symbol = entrez_to_symbol[gene_id]
    if patient_id not in expression_by_patient:
        expression_by_patient[patient_id] = {}
    expression_by_patient[patient_id][gene_symbol] = value
```

### Notes

- **Units**: RSEM values (already normalized, may need log2 transform)
- **Missing Data**: Some genes/samples may be missing - code handles gracefully
- **Rate Limits**: May need pagination for large batches
- **Patient ID Mapping**: Need to match `TCGA-XX-XXXX` format in cohort
