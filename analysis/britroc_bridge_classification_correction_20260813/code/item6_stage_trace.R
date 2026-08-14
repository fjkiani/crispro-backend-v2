#!/usr/bin/env Rscript
# ITEM 6 - stage-instrumented reference chain.
#
# Runs the declared QDNAseq/DNAcopy reference chain on the SAME cached raw bin-count
# vector the custom arm consumed, dumping every intermediate stage so the first
# divergence can be located rather than inferred.
#
# Frozen by item5_gate2_rebuild_freeze.json v2 sha256
#   7971713b67dc242262d591381b3e80534ea957c2d71ee87f2650505c98c6bca9
#
# Main chain      : applyFilters(residual,blacklist) -> estimateCorrection(gc,mappability)
#                   -> correctBins -> normalizeBins -> smoothOutlierBins
#                   -> set.seed(S) -> segmentBins(transformFun="sqrt")
#                   -> normalizeSegmentedBins
# Seed replicates : S in {1729, 2, 3, 4, 5}; 1729 is the scored run (production seed)
# Ablations       : no-GC            estimateCorrection(variables="mappability")
#                   no-mappability   estimateCorrection(variables="gc")
#                   no-residual      applyFilters(residual=FALSE)
#                   no-smoothing     skip smoothOutlierBins
#
# Hashing is NOT done here. R writes vectors; the Python scorer hashes both arms with
# one implementation so the freeze hash rule is applied identically to each.
suppressMessages({
  library(QDNAseq)
  library(QDNAseq.hg19)
  library(Biobase)
  library(DNAcopy)
  library(jsonlite)
})

args   <- commandArgs(trailingOnly = TRUE)
sample <- args[1]
inpath <- args[2]
outdir <- args[3]
dir.create(outdir, showWarnings = FALSE, recursive = TRUE)

SEEDS <- c(1729L, 2L, 3L, 4L, 5L)
t_all <- Sys.time()

bins <- getBinAnnotations(binSize = 30, genome = "hg19")
fd   <- bins@data

raw <- read.csv(inpath, stringsAsFactors = FALSE)
key_bins <- paste0(as.character(fd$chromosome), ":", fd$start)
key_raw  <- paste0(as.character(raw$chrom), ":", raw$start0 + 1L)
if (!identical(key_bins, key_raw)) {
  idx <- match(key_bins, key_raw)
  if (any(is.na(idx))) stop("custom raw bin grid does not cover the QDNAseq grid")
  raw <- raw[idx, ]
  aligned_by <- "reordered by (chromosome,start) match"
} else {
  aligned_by <- "identical order, no reordering needed"
}

make_rc <- function() {
  counts <- matrix(as.numeric(raw$count), ncol = 1,
                   dimnames = list(featureNames(bins), sample))
  ph <- data.frame(name = sample, row.names = sample, stringsAsFactors = FALSE)
  cond <- QDNAseq:::binsToUse(bins)
  ph$total.reads <- sum(counts)
  ph$used.reads  <- sum(counts[cond, 1])
  rc <- new("QDNAseqReadCounts", bins = bins, counts = counts, phenodata = ph)
  rc$expected.variance <- QDNAseq:::expectedVariance(rc)
  rc
}

# QDNAseq copynumber/segmented assays hold RATIOS centred on 1, not log2. The historical
# Gate 2 comparison log2-transformed them - reference_C1 4.912827509745302 for IM_108 is
# exactly log2(30.123709). Every log2-scale readout below therefore transforms explicitly,
# and both scales are published so the convention can never be inferred from context again.
safe_log2 <- function(x) ifelse(is.finite(x) & x > 0, log2(x), NA_real_)

# ---- run-length encode a segmented vector into a segment table -------------------
rle_segments <- function(segvals, usevec) {
  rows <- list()
  for (ch in unique(as.character(fd$chromosome))) {
    m <- which(as.character(fd$chromosome) == ch & !is.na(segvals) & usevec)
    if (length(m) == 0) next
    v <- segvals[m]
    r <- rle(round(v, 10))
    pos <- 1
    for (i in seq_along(r$lengths)) {
      ii <- m[pos:(pos + r$lengths[i] - 1)]
      rows[[length(rows) + 1]] <- data.frame(
        chromosome = ch, start = fd$start[ii[1]], end = fd$end[ii[length(ii)]],
        n_bins = length(ii), value_ratio = r$values[i],
        value_log2 = safe_log2(r$values[i]), stringsAsFactors = FALSE)
      pos <- pos + r$lengths[i]
    }
  }
  if (length(rows) == 0) return(NULL)
  do.call(rbind, rows)
}

# ---- ERBB2 readouts, both conventions, from a segment table ----------------------
ERBB2_C <- "17"; ERBB2_S <- 37844167L; ERBB2_E <- 37886679L
ERBB2_M <- as.integer((ERBB2_S + ERBB2_E) / 2)

erbb2_readouts <- function(segdf) {
  if (is.null(segdf)) return(list(length_weighted = NA_real_, midpoint = NA_real_,
                                  n_overlapping = 0L))
  s <- segdf[as.character(segdf$chromosome) == ERBB2_C, , drop = FALSE]
  if (nrow(s) == 0) return(list(length_weighted = NA_real_, midpoint = NA_real_,
                                n_overlapping = 0L))
  ov <- pmin(s$end, ERBB2_E) - pmax(s$start, ERBB2_S)
  k  <- ov > 0
  # length-weighted on the LOG2 scale, matching bridge_harvest.erbb2_relative_log2
  lw <- if (any(k)) sum(s$value_log2[k] * ov[k]) / sum(ov[k]) else NA_real_
  mp <- s$value_log2[s$start <= ERBB2_M & s$end >= ERBB2_M]
  list(length_weighted = lw,
       midpoint = if (length(mp) >= 1) mp[1] else NA_real_,
       n_overlapping = as.integer(sum(k)))
}

# FGA on the log2 scale: |log2 ratio| > 0.20, over autosomal segments only (freeze F.T2_5)
fga <- function(segdf, thr = 0.20) {
  if (is.null(segdf)) return(NA_real_)
  a <- as.character(segdf$chromosome) %in% as.character(1:22)
  s <- segdf[a, , drop = FALSE]
  if (nrow(s) == 0) return(NA_real_)
  span <- s$end - s$start
  sum(span[abs(s$value_log2) > thr], na.rm = TRUE) / sum(span)
}

# ---- one chain variant ------------------------------------------------------------
run_variant <- function(label, residual, variables, smooth, seed) {
  rc <- make_rc()
  f  <- applyFilters(rc, residual = residual, blacklist = TRUE, verbose = FALSE)
  use_after_filter <- QDNAseq:::binsToUse(f)
  f  <- estimateCorrection(f, variables = variables)
  cn <- correctBins(f)
  cnn <- normalizeBins(cn)
  cns <- if (smooth) smoothOutlierBins(cnn) else cnn
  set.seed(seed, kind = "Mersenne-Twister", normal.kind = "Inversion")
  seg <- segmentBins(cns, transformFun = "sqrt")
  seg <- normalizeSegmentedBins(seg)
  usevec  <- QDNAseq:::binsToUse(seg)
  segvals <- assayDataElement(seg, "segmented")[, 1]
  segdf   <- rle_segments(segvals, usevec)
  e <- erbb2_readouts(segdf)
  list(label = label, seed = seed, residual = residual,
       variables = paste(variables, collapse = "+"), smooth = smooth,
       n_bins_use_after_filter = sum(use_after_filter, na.rm = TRUE),
       n_bins_use_final = sum(usevec, na.rm = TRUE),
       n_segments = if (is.null(segdf)) 0L else nrow(segdf),
       erbb2_length_weighted = e$length_weighted, erbb2_midpoint = e$midpoint,
       erbb2_n_overlapping_segments = e$n_overlapping,
       fga = fga(segdf),
       vec_copynumber_pre_seg = as.numeric(assayDataElement(cns, "copynumber")[, 1]),
       vec_segmented = as.numeric(segvals), vec_use = as.logical(usevec),
       segdf = segdf)
}

# ================= MAIN CHAIN, staged, seed 1729 ==================================
rc <- make_rc()
t0 <- Sys.time()

f_main <- applyFilters(rc, residual = TRUE, blacklist = TRUE, verbose = FALSE)
use_main_filter <- QDNAseq:::binsToUse(f_main)

f_nores <- applyFilters(rc, residual = FALSE, blacklist = TRUE, verbose = FALSE)
use_nores_filter <- QDNAseq:::binsToUse(f_nores)

# S3 gc only, S4 gc+mappability  -> delta isolates the mappability variable
f_gc   <- estimateCorrection(f_main, variables = "gc")
cn_gc  <- as.numeric(assayDataElement(correctBins(f_gc), "copynumber")[, 1])

f_full <- estimateCorrection(f_main, variables = c("gc", "mappability"))
cn_obj <- correctBins(f_full)
cn_full <- as.numeric(assayDataElement(cn_obj, "copynumber")[, 1])

# S5 normalization, S6 centering constant, S7 outlier removal
cnn_obj <- normalizeBins(cn_obj)
cnn <- as.numeric(assayDataElement(cnn_obj, "copynumber")[, 1])
center_constant <- median(cn_full[use_main_filter], na.rm = TRUE)

cns_obj <- smoothOutlierBins(cnn_obj)
cns <- as.numeric(assayDataElement(cns_obj, "copynumber")[, 1])

# S8/S9 CBS in/out at the scored seed
set.seed(1729L, kind = "Mersenne-Twister", normal.kind = "Inversion")
seg_obj <- segmentBins(cns_obj, transformFun = "sqrt")
seg_obj <- normalizeSegmentedBins(seg_obj)
use_final <- QDNAseq:::binsToUse(seg_obj)
segvals   <- as.numeric(assayDataElement(seg_obj, "segmented")[, 1])
segdf_main <- rle_segments(segvals, use_final)
e_main <- erbb2_readouts(segdf_main)
t_main <- as.numeric(difftime(Sys.time(), t0, units = "secs"))

stages <- data.frame(
  chromosome = as.character(fd$chromosome), start = fd$start, end = fd$end,
  gc = as.numeric(fd$gc), mappability = as.numeric(fd$mappability),
  blacklist = as.numeric(fd$blacklist), residual = as.numeric(fd$residual),
  bin_use_annotation = as.logical(QDNAseq:::binsToUse(bins)),
  s1_raw_count = as.numeric(raw$count),
  s2_use_after_filters = as.logical(use_main_filter),
  s2b_use_no_residual_filter = as.logical(use_nores_filter),
  s3_cn_gc_only = cn_gc,
  s4_cn_gc_and_mappability = cn_full,
  s5_normalized = cnn,
  s7_smoothed = cns,
  s8_cbs_input = cns,
  s9_segmented = segvals,
  s9_use_final = as.logical(use_final),
  # log2-scale duplicates of every ratio-scale stage, so the scorer never has to guess
  s3_cn_gc_only_log2 = safe_log2(cn_gc),
  s4_cn_gc_and_mappability_log2 = safe_log2(cn_full),
  s5_normalized_log2 = safe_log2(cnn),
  s7_smoothed_log2 = safe_log2(cns),
  s9_segmented_log2 = safe_log2(segvals),
  stringsAsFactors = FALSE)
write.csv(stages, file.path(outdir, paste0(sample, ".stages.csv")), row.names = FALSE)
write.csv(segdf_main, file.path(outdir, paste0(sample, ".segments.main.seed1729.csv")),
          row.names = FALSE)

# ================= seed replicates (bound the stochastic contribution) ============
seed_rows <- list()
for (s in SEEDS) {
  if (s == 1729L) {
    r <- list(seed = s, n_segments = nrow(segdf_main),
              erbb2_length_weighted = e_main$length_weighted,
              erbb2_midpoint = e_main$midpoint, fga = fga(segdf_main),
              n_bins_use_final = sum(use_final, na.rm = TRUE))
  } else {
    set.seed(s, kind = "Mersenne-Twister", normal.kind = "Inversion")
    sg <- normalizeSegmentedBins(segmentBins(cns_obj, transformFun = "sqrt"))
    uv <- QDNAseq:::binsToUse(sg)
    sv <- as.numeric(assayDataElement(sg, "segmented")[, 1])
    sd_ <- rle_segments(sv, uv)
    ee <- erbb2_readouts(sd_)
    r <- list(seed = s, n_segments = if (is.null(sd_)) 0L else nrow(sd_),
              erbb2_length_weighted = ee$length_weighted,
              erbb2_midpoint = ee$midpoint, fga = fga(sd_),
              n_bins_use_final = sum(uv, na.rm = TRUE))
  }
  seed_rows[[length(seed_rows) + 1]] <- as.data.frame(r)
  cat("  seed", s, "segments", r$n_segments, "erbb2_lw",
      sprintf("%.6f", r$erbb2_length_weighted), "\n")
}
seed_df <- do.call(rbind, seed_rows)
write.csv(seed_df, file.path(outdir, paste0(sample, ".seed_replicates.csv")), row.names = FALSE)

# ================= ablations, all at the scored seed ==============================
abl_specs <- list(
  list(label = "reference_no_gc", residual = TRUE,
       variables = "mappability", smooth = TRUE),
  list(label = "reference_no_mappability_correction", residual = TRUE,
       variables = "gc", smooth = TRUE),
  list(label = "reference_no_residual_filter", residual = FALSE,
       variables = c("gc", "mappability"), smooth = TRUE),
  list(label = "reference_no_outlier_smoothing", residual = TRUE,
       variables = c("gc", "mappability"), smooth = FALSE)
)
abl_rows <- list()
for (sp in abl_specs) {
  t1 <- Sys.time()
  v <- run_variant(sp$label, sp$residual, sp$variables, sp$smooth, 1729L)
  write.csv(v$segdf, file.path(outdir, paste0(sample, ".segments.", sp$label, ".csv")),
            row.names = FALSE)
  abl_rows[[length(abl_rows) + 1]] <- data.frame(
    label = v$label, seed = v$seed, residual = v$residual, variables = v$variables,
    smooth = v$smooth, n_bins_use_after_filter = v$n_bins_use_after_filter,
    n_bins_use_final = v$n_bins_use_final, n_segments = v$n_segments,
    erbb2_length_weighted = v$erbb2_length_weighted, erbb2_midpoint = v$erbb2_midpoint,
    erbb2_n_overlapping_segments = v$erbb2_n_overlapping_segments, fga = v$fga,
    median_abs_delta_cbs_input_vs_main = median(abs(v$vec_copynumber_pre_seg - cns),
                                               na.rm = TRUE),
    secs = as.numeric(difftime(Sys.time(), t1, units = "secs")),
    stringsAsFactors = FALSE)
  cat("  ablation", sp$label, "segments", v$n_segments, "erbb2_lw",
      sprintf("%.6f", v$erbb2_length_weighted), "\n")
}
abl_df <- do.call(rbind, abl_rows)
write.csv(abl_df, file.path(outdir, paste0(sample, ".ablations.csv")), row.names = FALSE)

meta <- list(
  sample = sample,
  artifact = "correction_item6_stage_trace_v1",
  freeze_sha256 = "7971713b67dc242262d591381b3e80534ea957c2d71ee87f2650505c98c6bca9",
  aligned_by = aligned_by,
  n_bins_annotation = nrow(fd),
  n_bins_raw_supplied = nrow(raw),
  total.reads = sum(as.numeric(raw$count)),
  n_bins_use_annotation = sum(QDNAseq:::binsToUse(bins), na.rm = TRUE),
  n_bins_use_after_filters = sum(use_main_filter, na.rm = TRUE),
  n_bins_use_no_residual_filter = sum(use_nores_filter, na.rm = TRUE),
  n_bins_use_final = sum(use_final, na.rm = TRUE),
  center_constant_median_corrected = center_constant,
  n_segments_main = nrow(segdf_main),
  erbb2_length_weighted = e_main$length_weighted,
  erbb2_midpoint = e_main$midpoint,
  erbb2_n_overlapping_segments = e_main$n_overlapping,
  erbb2_conventions_identical = isTRUE(all.equal(e_main$length_weighted, e_main$midpoint)),
  fga_main = fga(segdf_main),
  value_scale = list(
    qdnaseq_assays = "RATIO centred on 1",
    readouts_reported = "LOG2 of the ratio",
    verification = paste0("IM_108 main-chain segmented ratio 30.123709 -> log2 4.912827509 ",
                          "equals the historical reference_C1 4.912827509745302"),
    n_nonpositive_segmented_bins = sum(segvals <= 0, na.rm = TRUE)),
  segmentBins_args_actually_used = list(
    transformFun = "sqrt", alpha = formals(QDNAseq::segmentBins)$alpha,
    undo.splits = as.character(formals(QDNAseq::segmentBins)$undo.splits),
    undo.SD = formals(QDNAseq::segmentBins)$undo.SD,
    smoothBy = formals(QDNAseq::segmentBins)$smoothBy),
  seed_scored = 1729L, seeds_replicated = SEEDS,
  versions = list(R = R.version.string,
                  QDNAseq = as.character(packageVersion("QDNAseq")),
                  QDNAseq.hg19 = as.character(packageVersion("QDNAseq.hg19")),
                  DNAcopy = as.character(packageVersion("DNAcopy")),
                  CGHbase = as.character(packageVersion("CGHbase"))),
  secs_main_chain = t_main,
  secs_total = as.numeric(difftime(Sys.time(), t_all, units = "secs"))
)
write(toJSON(meta, auto_unbox = TRUE, digits = 12, na = "null"),
      file.path(outdir, paste0(sample, ".trace_meta.json")))
cat("TRACE DONE", sample, "bins_use", meta$n_bins_use_final,
    "segments", meta$n_segments_main,
    "erbb2_lw", sprintf("%.6f", meta$erbb2_length_weighted),
    "secs", round(meta$secs_total, 1), "\n")
