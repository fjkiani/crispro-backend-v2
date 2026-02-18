"""
BriTROC-1 ETL Pipeline on Modal
================================
Cloud-native pipeline to:
1. Download from EGA Outbox → GCS
2. Decrypt Crypt4GH files
3. Process shallow WGS with ichorCNA
4. Extract pathway scores

Author: CrisPRO.ai
Date: January 2026
"""

import modal
import subprocess
import os
from pathlib import Path

# Modal app configuration
app = modal.App("britroC-1-etl")

# Container image with required tools
image = (
    modal.Image.debian_slim()
    .apt_install(
        "openssh-client",  # For SFTP
        "python3-pip",
        "samtools",
        "wget",
        "curl",
    )
    .pip_install(
        "crypt4gh",  # EGA decryption
        "google-cloud-storage",
        "pandas",
        "numpy",
    )
    .run_commands(
        # Install ichorCNA dependencies
        "apt-get update && apt-get install -y r-base",
        "R -e 'install.packages(c(\"HMMcopy\", \"optparse\"), repos=\"https://cloud.r-project.org/\")'",
    )
)

# Secrets for EGA and GCS access
ega_secret = modal.Secret.from_name("ega-credentials")
gcs_secret = modal.Secret.from_name("gcs-service-account")

# Volumes for persistent storage
britroC_volume = modal.Volume.from_name("britroC-1-data", create_if_missing=True)


@app.function(
    image=image,
    secrets=[ega_secret],
    volumes={"/data": britroC_volume},
    timeout=3600,  # 1 hour per file
)
def download_from_ega(file_path: str, ega_username: str) -> str:
    """
    Download a single file from EGA Outbox to Modal volume
    
    Args:
        file_path: Path within EGA outbox
        ega_username: EGA username (from secret)
    
    Returns:
        Local path to downloaded file
    """
    import os
    
    output_dir = Path("/data/encrypted")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    output_file = output_dir / Path(file_path).name
    
    # SFTP command (key-based auth via secret)
    sftp_commands = f"""
cd /
get {file_path} {output_file}
bye
"""
    
    # Write batch commands
    with open("/tmp/sftp_batch.txt", "w") as f:
        f.write(sftp_commands)
    
    # Execute SFTP
    result = subprocess.run(
        [
            "sftp",
            "-i", "/run/secrets/ega_private_key",
            "-b", "/tmp/sftp_batch.txt",
            "-o", "StrictHostKeyChecking=no",
            f"{ega_username}@outbox.ega-archive.org"
        ],
        capture_output=True,
        text=True
    )
    
    if result.returncode != 0:
        raise Exception(f"SFTP failed: {result.stderr}")
    
    britroC_volume.commit()
    return str(output_file)


@app.function(
    image=image,
    secrets=[ega_secret],
    volumes={"/data": britroC_volume},
    timeout=1800,
)
def decrypt_file(encrypted_path: str) -> str:
    """
    Decrypt a Crypt4GH encrypted file
    
    Args:
        encrypted_path: Path to .c4gh file
    
    Returns:
        Path to decrypted file
    """
    import subprocess
    
    output_dir = Path("/data/decrypted")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Remove .c4gh extension for output
    input_path = Path(encrypted_path)
    output_path = output_dir / input_path.stem
    
    # Decrypt using crypt4gh
    with open(encrypted_path, "rb") as infile:
        with open(output_path, "wb") as outfile:
            result = subprocess.run(
                [
                    "crypt4gh", "decrypt",
                    "--sk", "/run/secrets/ega_private_key"
                ],
                stdin=infile,
                stdout=outfile,
                stderr=subprocess.PIPE,
            )
    
    if result.returncode != 0:
        raise Exception(f"Decryption failed: {result.stderr.decode()}")
    
    britroC_volume.commit()
    return str(output_path)


@app.function(
    image=image,
    volumes={"/data": britroC_volume},
    cpu=4,
    memory=16384,  # 16 GB
    timeout=7200,  # 2 hours
)
def run_ichorcna(bam_path: str, sample_id: str) -> dict:
    """
    Run ichorCNA on shallow WGS BAM to get copy number profile
    
    Args:
        bam_path: Path to BAM file
        sample_id: Sample identifier
    
    Returns:
        dict with copy number results
    """
    import subprocess
    import pandas as pd
    
    output_dir = Path(f"/data/ichorcna/{sample_id}")
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Run ichorCNA (R script)
    # This assumes ichorCNA is installed
    result = subprocess.run(
        [
            "Rscript", "/opt/ichorCNA/scripts/runIchorCNA.R",
            "--id", sample_id,
            "--WIG", str(output_dir / f"{sample_id}.wig"),
            "--ploidy", "c(2,3)",
            "--normal", "c(0.5, 0.6, 0.7, 0.8, 0.9)",
            "--maxCN", "5",
            "--gcWig", "/opt/ichorCNA/inst/extdata/gc_hg19_1000kb.wig",
            "--mapWig", "/opt/ichorCNA/inst/extdata/map_hg19_1000kb.wig",
            "--centromere", "/opt/ichorCNA/inst/extdata/GRCh37.p13_centromere_UCSC-gapTable.txt",
            "--normalPanel", "/opt/ichorCNA/inst/extdata/HD_ULP_PoN_1Mb_median_normAutosome_mapScoreFiltered_median.rds",
            "--outDir", str(output_dir),
        ],
        capture_output=True,
        text=True
    )
    
    # Parse results
    cna_file = output_dir / f"{sample_id}.cna.seg"
    if cna_file.exists():
        cna_df = pd.read_csv(cna_file, sep="\t")
        
        britroC_volume.commit()
        return {
            "sample_id": sample_id,
            "status": "success",
            "cna_segments": len(cna_df),
            "output_dir": str(output_dir)
        }
    else:
        return {
            "sample_id": sample_id,
            "status": "failed",
            "error": result.stderr
        }


@app.function(
    image=image,
    volumes={"/data": britroC_volume},
)
def compute_pathway_scores(sample_id: str, cna_results: dict) -> dict:
    """
    Compute DDR/PI3K/VEGF pathway scores from copy number data
    
    Args:
        sample_id: Sample identifier
        cna_results: Output from ichorCNA
    
    Returns:
        dict with pathway scores
    """
    import pandas as pd
    import numpy as np
    
    # Pathway gene definitions
    PATHWAYS = {
        "DDR": ["BRCA1", "BRCA2", "PALB2", "RAD51", "ATM", "ATR", "CHEK1", "CHEK2", 
                "TP53", "XRCC1", "PARP1", "FANCA", "FANCC", "FANCD2"],
        "PI3K": ["PIK3CA", "PIK3CB", "PIK3CD", "AKT1", "AKT2", "AKT3", 
                 "MTOR", "PTEN", "TSC1", "TSC2"],
        "VEGF": ["VEGFA", "VEGFB", "VEGFC", "KDR", "FLT1", "FLT4", "ANGPT1", "ANGPT2"],
    }
    
    # Gene coordinates (GRCh37)
    # In practice, load from annotation file
    GENE_COORDS = {
        "BRCA1": ("17", 41196312, 41277500),
        "BRCA2": ("13", 32889617, 32973809),
        "TP53": ("17", 7571720, 7590868),
        "PIK3CA": ("3", 178866311, 178952497),
        "PTEN": ("10", 89623195, 89728532),
        "VEGFA": ("6", 43737946, 43754224),
        # ... add rest
    }
    
    # Load CNA segments
    cna_file = Path(cna_results["output_dir"]) / f"{sample_id}.cna.seg"
    if not cna_file.exists():
        return {"sample_id": sample_id, "error": "CNA file not found"}
    
    cna_df = pd.read_csv(cna_file, sep="\t")
    
    # Compute pathway scores
    scores = {}
    for pathway, genes in PATHWAYS.items():
        gene_cns = []
        for gene in genes:
            if gene in GENE_COORDS:
                chrom, start, end = GENE_COORDS[gene]
                # Find overlapping segment
                overlap = cna_df[
                    (cna_df["chrom"] == chrom) &
                    (cna_df["loc.start"] <= end) &
                    (cna_df["loc.end"] >= start)
                ]
                if len(overlap) > 0:
                    gene_cns.append(overlap["copy.number"].mean())
        
        if gene_cns:
            scores[f"{pathway}_score"] = np.mean(gene_cns)
            scores[f"{pathway}_n_genes"] = len(gene_cns)
        else:
            scores[f"{pathway}_score"] = None
            scores[f"{pathway}_n_genes"] = 0
    
    return {
        "sample_id": sample_id,
        **scores
    }


@app.function(
    image=image,
    volumes={"/data": britroC_volume},
)
def process_sample(file_info: dict, ega_username: str) -> dict:
    """
    Full ETL pipeline for a single sample
    
    Args:
        file_info: dict with file path and sample metadata
        ega_username: EGA username
    
    Returns:
        dict with processing results
    """
    sample_id = file_info["sample_id"]
    file_path = file_info["file_path"]
    
    try:
        # Step 1: Download
        encrypted_path = download_from_ega.remote(file_path, ega_username)
        
        # Step 2: Decrypt
        decrypted_path = decrypt_file.remote(encrypted_path)
        
        # Step 3: Run ichorCNA
        cna_results = run_ichorcna.remote(decrypted_path, sample_id)
        
        # Step 4: Compute pathway scores
        if cna_results["status"] == "success":
            pathway_scores = compute_pathway_scores.remote(sample_id, cna_results)
        else:
            pathway_scores = {"error": cna_results.get("error")}
        
        return {
            "sample_id": sample_id,
            "status": "complete",
            "pathway_scores": pathway_scores
        }
    
    except Exception as e:
        return {
            "sample_id": sample_id,
            "status": "failed",
            "error": str(e)
        }


@app.local_entrypoint()
def main():
    """
    Main entry point - process all BriTROC-1 samples
    """
    import json
    
    # Load sample manifest
    # This would come from the metadata JSON you downloaded
    SAMPLE_MANIFEST = [
        {"sample_id": "BRITROC_001", "file_path": "/path/to/file1.c4gh"},
        {"sample_id": "BRITROC_002", "file_path": "/path/to/file2.c4gh"},
        # ... load from metadata
    ]
    
    EGA_USERNAME = os.environ.get("EGA_USERNAME")
    
    print(f"Processing {len(SAMPLE_MANIFEST)} samples...")
    
    # Process in parallel
    results = list(
        process_sample.map(
            SAMPLE_MANIFEST,
            kwargs={"ega_username": EGA_USERNAME}
        )
    )
    
    # Save results
    with open("/tmp/britroC_results.json", "w") as f:
        json.dump(results, f, indent=2)
    
    print(f"Processed {len(results)} samples")
    
    # Summary
    successful = sum(1 for r in results if r["status"] == "complete")
    failed = sum(1 for r in results if r["status"] == "failed")
    print(f"Success: {successful}, Failed: {failed}")


if __name__ == "__main__":
    main()
