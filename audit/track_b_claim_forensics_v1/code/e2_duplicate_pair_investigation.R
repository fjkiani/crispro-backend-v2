#!/usr/bin/env Rscript
## Workstream E — package-wide duplicate-pair investigation for the 26
## blacklisted GSE17260 samples (audit/track-b-claim-forensics-v1).
##
## Channels:
##  1. public-ID aliasing (GSM / alt_sample_name / unique_patient_ID cross-eset)
##  3. expression fingerprints: Spearman over common HGNC symbols per study pair
##  4. cross-study null: max-correlation distribution of the 84 NON-blacklisted
##     GSE17260 samples against the same target eset (empirical p per query)
##  5. PMID overlap (from full_package_inventory.json; handled in Python)
## (Channel 2 metadata matching runs in the Python assembler.)
##
## Outputs TSVs to /workspace/tb_out/forensics_e/ ; Python assembles final JSON/MD.
## RESEARCH USE ONLY.

FULL <- file.path(Sys.getenv("TRACK_B_DATA", "/workspace/tb_out"), "full_package")
OUT <- file.path(Sys.getenv("TRACK_B_DATA", "/workspace/tb_out"), "forensics_e")
dir.create(OUT, showWarnings = FALSE, recursive = TRUE)

## ---- parse the package canonical blacklist (patientselection.config) -------
cfg <- readLines(file.path("/workspace/.Rlib/curatedOvarianData/extdata",
                           "patientselection.config"), warn = FALSE)
i0 <- grep("^duplicates <-", cfg)
blk <- cfg[i0:length(cfg)]
end <- grep("^[)]", blk)[1]
dup_entries <- gsub("\"", "", unlist(regmatches(blk[1:(end - 1)],
                    gregexpr("\"[^\"]+\"", blk[1:(end - 1)]))))
dup_df <- data.frame(eset = sub("_eset:.*", "", dup_entries),
                     sample = sub(".*_eset:", "", dup_entries),
                     stringsAsFactors = FALSE)
bl_gse17260 <- dup_df$sample[dup_df$eset == "GSE17260"]
cat("blacklist total:", nrow(dup_df), "| GSE17260:", length(bl_gse17260), "\n")
stopifnot(length(bl_gse17260) == 26)

## ---- load all esets ---------------------------------------------------------
esets <- sub("_exprs\\.rds$", "", list.files(FULL, pattern = "_exprs\\.rds$"))
cat("esets:", length(esets), "\n")
exprs <- setNames(vector("list", length(esets)), esets)
pheno <- setNames(vector("list", length(esets)), esets)
for (e in esets) {
  m <- readRDS(file.path(FULL, paste0(e, "_exprs.rds")))
  exprs[[e]] <- m
  ph <- read.delim(file.path(FULL, paste0(e, "_phenotype.tsv")),
                   check.names = FALSE, stringsAsFactors = FALSE,
                   colClasses = "character")
  pheno[[e]] <- ph
}
stopifnot(all(colnames(exprs[["GSE17260"]]) %in% pheno[["GSE17260"]][["package_sample_id"]]))

## ---- channel 1: ID aliasing -------------------------------------------------
alias_rows <- list()
id_fields <- c("package_sample_id", "alt_sample_name", "unique_patient_ID")
for (q in bl_gse17260) {
  qrow <- pheno[["GSE17260"]][pheno[["GSE17260"]][["package_sample_id"]] == q, , drop = FALSE]
  for (e in setdiff(esets, "GSE17260")) {
    ph <- pheno[[e]]
    for (f in id_fields) {
      if (!f %in% names(ph)) next
      qv <- if (f %in% names(qrow)) qrow[[f]] else NA
      if (length(qv) == 0 || is.na(qv) || qv == "") next
      hit <- which(!is.na(ph[[f]]) & ph[[f]] == qv)
      for (h in hit) {
        alias_rows[[length(alias_rows) + 1]] <- data.frame(
          query = q, target_eset = e, field = f, value = qv,
          target_sample = ph[["package_sample_id"]][h], stringsAsFactors = FALSE)
      }
    }
  }
}
alias_df <- if (length(alias_rows)) do.call(rbind, alias_rows) else
  data.frame(query = character(), target_eset = character(), field = character(),
             value = character(), target_sample = character())
write.table(alias_df, file.path(OUT, "e_channel1_id_aliasing.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
cat("channel1 aliasing hits:", nrow(alias_df), "\n")

## ---- channels 3+4: expression fingerprints + null ---------------------------
## rank-based Spearman via crossprod on ranked columns
rank_mat <- function(m) apply(m, 2, rank, ties.method = "average", na.last = "keep")
spearman_xcorr <- function(qm, tm) {
  ## qm: genes x n_query ranked; tm: genes x n_target ranked (same gene order)
  qs <- scale(qm, center = TRUE, scale = TRUE)
  ts <- scale(tm, center = TRUE, scale = TRUE)
  crossprod(qs, ts) / (nrow(qm) - 1)
}

g17260 <- exprs[["GSE17260"]]
all_g17260 <- colnames(g17260)
nonbl <- setdiff(all_g17260, bl_gse17260)

pair_rows <- list()   # per query x eset: max r, argmax, null summary
best_rows <- list()   # per query: global best
null_detail <- list() # per eset: null maxima distribution (84 values)

for (e in setdiff(esets, "GSE17260")) {
  tm_full <- exprs[[e]]
  common <- intersect(rownames(g17260), rownames(tm_full))
  if (length(common) >= 1000) {
    ## complete-case gene filter for the pair: drop genes with any NA on either side
    ok <- rowSums(is.na(g17260[common, , drop = FALSE])) == 0 &
          rowSums(is.na(tm_full[common, , drop = FALSE])) == 0
    common <- common[ok]
  }
  if (length(common) < 1000) {
    pair_rows[[length(pair_rows) + 1]] <- data.frame(
      target_eset = e, n_common_genes = length(common), status = "SKIPPED_TOO_FEW_COMMON_GENES")
    next
  }
  qm <- rank_mat(g17260[common, , drop = FALSE])          # all 110 queries
  tm <- rank_mat(tm_full[common, , drop = FALSE])
  xc <- spearman_xcorr(qm, tm)                            # 110 x n_target
  rownames(xc) <- all_g17260; colnames(xc) <- colnames(tm_full)
  maxima <- vapply(seq_len(nrow(xc)), function(i) max(xc[i, ]), numeric(1))
  argmax <- vapply(seq_len(nrow(xc)), function(i) colnames(xc)[which.max(xc[i, ])],
                   character(1))
  names(maxima) <- rownames(xc); names(argmax) <- rownames(xc)
  null_maxima <- maxima[nonbl]
  null_detail[[e]] <- data.frame(target_eset = e, n_common_genes = length(common),
                                 null_max = sort(null_maxima), stringsAsFactors = FALSE)
  for (q in bl_gse17260) {
    emp_p <- (1 + sum(null_maxima >= maxima[[q]])) / (1 + length(null_maxima))
    pair_rows[[length(pair_rows) + 1]] <- data.frame(
      query = q, target_eset = e, n_common_genes = length(common),
      max_spearman = maxima[[q]], argmax_sample = argmax[[q]],
      null_max_median = median(null_maxima), null_max_max = max(null_maxima),
      null_max_q95 = as.numeric(quantile(null_maxima, 0.95)),
      empirical_p = emp_p, stringsAsFactors = FALSE)
  }
  cat("pair done:", e, "| common genes:", length(common),
      "| null max median:", round(median(null_maxima), 3),
      "| best query max:", round(max(maxima[bl_gse17260]), 3), "\n")
}
pair_df <- do.call(rbind, pair_rows[!sapply(pair_rows, function(x) "status" %in% names(x))])
write.table(pair_df, file.path(OUT, "e_channel34_pair_matrix.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
null_df <- do.call(rbind, null_detail)
write.table(null_df, file.path(OUT, "e_channel4_null_maxima.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)

## per-query global best across esets
for (q in bl_gse17260) {
  sub <- pair_df[pair_df$query == q, ]
  sub <- sub[order(-sub$max_spearman), ]
  best_rows[[length(best_rows) + 1]] <- data.frame(
    query = q,
    best_eset = sub$target_eset[1], best_sample = sub$argmax_sample[1],
    best_r = sub$max_spearman[1], best_empirical_p = sub$empirical_p[1],
    second_eset = sub$target_eset[2], second_r = sub$max_spearman[2],
    gap_best_minus_second = sub$max_spearman[1] - sub$max_spearman[2],
    stringsAsFactors = FALSE)
}
best_df <- do.call(rbind, best_rows)
write.table(best_df, file.path(OUT, "e_per_query_global_best.tsv"),
            sep = "\t", quote = FALSE, row.names = FALSE)
cat("wrote channel outputs to", OUT, "\n")
print(best_df[order(-best_df$best_r), ], row.names = FALSE)
