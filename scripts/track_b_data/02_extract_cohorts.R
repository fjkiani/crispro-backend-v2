# Track B public cohort acquisition, step 2: extract the five cohorts from the
# pinned curatedOvarianData install.
#
# Design rules enforced here:
#   * expression values are written with %.17g, which round-trips an IEEE-754
#     double exactly, so the package values are preserved bit-for-bit;
#   * NO cross-cohort normalisation, centring, scaling or batch adjustment;
#   * NO probe collapsing is performed by this script. curatedOvarianData ships
#     one row per HGNC symbol; that collapse was done upstream by the package
#     authors and is recorded, not repeated or hidden;
#   * every phenotype column the package provides is exported verbatim, so a
#     different endpoint rule can be re-derived by anyone without re-running R.
suppressMessages(library(curatedOvarianData))
suppressMessages(library(Biobase))
suppressMessages(library(jsonlite))

OUT <- Sys.getenv("OUT_DIR", "/workspace/tb_out")
RAW <- file.path(OUT, "raw")
dir.create(RAW, recursive = TRUE, showWarnings = FALSE)

ACCESSIONS <- c("GSE17260", "GSE26193", "GSE30161", "GSE49997", "GSE9891")

# Prespecified 14-gene panel (Track B v2 feature set). Frozen five first.
FROZEN_FIVE <- c("MFAP4", "KRAS", "CCNE1", "NF1", "PTEN")
PANEL_14 <- c(FROZEN_FIVE,
              "PALB2", "BRCA1", "BRCA2", "TP53", "CDK12",
              "SLC31A1", "KEAP1", "BRAF", "NRAS")
stopifnot(length(PANEL_14) == 14, !any(duplicated(PANEL_14)))

num17 <- function(x) ifelse(is.na(x), "", sprintf("%.17g", x))

inventory <- list()

for (acc in ACCESSIONS) {
  obj <- paste0(acc, "_eset")
  data(list = obj, package = "curatedOvarianData", envir = environment())
  es <- get(obj, envir = environment())

  ed <- experimentData(es)
  ann <- annotation(es)
  pd <- pData(es)
  fn <- featureNames(es)

  # ---- expression for the panel, exact values, one row per gene symbol -------
  present <- PANEL_14[PANEL_14 %in% fn]
  missing <- setdiff(PANEL_14, fn)
  em <- exprs(es)[present, , drop = FALSE]

  expr_df <- data.frame(gene_symbol = rownames(em), stringsAsFactors = FALSE)
  for (s in colnames(em)) expr_df[[s]] <- num17(em[, s])
  write.table(expr_df, file.path(RAW, paste0(acc, "_panel_expression.tsv")),
              sep = "\t", quote = FALSE, row.names = FALSE, na = "")

  # ---- phenotype, every column verbatim -------------------------------------
  pd_out <- cbind(data.frame(package_sample_id = rownames(pd),
                             stringsAsFactors = FALSE), pd)
  pd_out[] <- lapply(pd_out, function(col) {
    if (is.numeric(col)) num17(col) else as.character(col)
  })
  write.table(pd_out, file.path(RAW, paste0(acc, "_phenotype.tsv")),
              sep = "\t", quote = TRUE, row.names = FALSE, na = "")

  # ---- cross-cohort duplicate fingerprint basis -----------------------------
  # Full symbol list per cohort; the common intersection is computed later so
  # the fingerprint gene set is identical for every cohort.
  writeLines(fn, file.path(RAW, paste0(acc, "_feature_names.txt")))

  inventory[[acc]] <- list(
    accession = acc,
    package_object = obj,
    n_features = nrow(es),
    n_samples = ncol(es),
    annotation_platform = ann,
    pubmed_id = as.character(pubMedIds(ed)),
    experiment_title = ed@title,
    experiment_lab = ed@lab,
    phenotype_columns = colnames(pd),
    n_phenotype_columns = ncol(pd),
    panel_genes_present = present,
    panel_genes_missing = missing,
    frozen_five_present = FROZEN_FIVE[FROZEN_FIVE %in% fn],
    frozen_five_missing = setdiff(FROZEN_FIVE, fn),
    expression_value_range = c(min(exprs(es), na.rm = TRUE),
                               max(exprs(es), na.rm = TRUE)),
    duplicated_feature_names = sum(duplicated(fn)),
    sample_ids_head = head(colnames(es), 3)
  )
  cat(sprintf("%-10s %-16s features=%-6d samples=%-4d panel_present=%d/14 frozen=%d/5\n",
              acc, obj, nrow(es), ncol(es), length(present),
              length(FROZEN_FIVE[FROZEN_FIVE %in% fn])))
  rm(es); gc(verbose = FALSE)
}

# ---- fingerprint matrix on the common gene set (duplicate audit input) -------
common <- Reduce(intersect, lapply(ACCESSIONS, function(a)
  readLines(file.path(RAW, paste0(a, "_feature_names.txt")))))
common <- sort(common)
cat("common gene symbols across all five cohorts:", length(common), "\n")
writeLines(common, file.path(RAW, "common_gene_symbols.txt"))

for (acc in ACCESSIONS) {
  obj <- paste0(acc, "_eset")
  data(list = obj, package = "curatedOvarianData", envir = environment())
  es <- get(obj, envir = environment())
  em <- exprs(es)[common, , drop = FALSE]
  fp <- data.frame(gene_symbol = rownames(em), stringsAsFactors = FALSE)
  for (s in colnames(em)) fp[[s]] <- num17(em[, s])
  write.table(fp, file.path(RAW, paste0(acc, "_common_expression.tsv")),
              sep = "\t", quote = FALSE, row.names = FALSE, na = "")
  rm(es); gc(verbose = FALSE)
}

si <- sessionInfo()
env <- list(
  r_version = R.version.string,
  r_platform = R.version$platform,
  bioconductor_version = as.character(BiocManager::version()),
  package_versions = list(
    curatedOvarianData = as.character(packageVersion("curatedOvarianData")),
    Biobase = as.character(packageVersion("Biobase")),
    BiocGenerics = as.character(packageVersion("BiocGenerics")),
    jsonlite = as.character(packageVersion("jsonlite"))
  ),
  extracted_at_utc = format(Sys.time(), "%Y-%m-%dT%H:%M:%SZ", tz = "UTC"),
  panel_14 = PANEL_14,
  frozen_five = FROZEN_FIVE,
  common_gene_symbols_n = length(common),
  normalisation_applied = "NONE. Package values exported verbatim (%.17g round-trip).",
  probe_collapse = paste("Performed upstream by curatedOvarianData (one row per",
                         "HGNC symbol). Not repeated, not re-collapsed here.")
)

write_json(list(environment = env, objects = inventory),
           file.path(OUT, "object_inventory_raw.json"),
           auto_unbox = TRUE, pretty = TRUE, digits = NA)
cat("wrote", file.path(OUT, "object_inventory_raw.json"), "\n")
