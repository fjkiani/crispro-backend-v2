# Workstream E: full curatedOvarianData extraction (ALL esets, not just the five).
# Purpose: package-wide duplicate-pair investigation for the 26 blacklisted
# GSE17260 samples. Per eset: full expression (RDS, exact doubles), full pheno
# (TSV verbatim), feature names, and an inventory record.
#
# Design rules (match scripts/track_b_data/02_extract_cohorts.R):
#   * no normalisation/centring/scaling/batch adjustment;
#   * no probe collapsing (package ships one row per HGNC symbol already);
#   * expression saved as RDS to preserve IEEE-754 doubles exactly;
#   * pheno exported verbatim (every column).
suppressMessages(library(curatedOvarianData))
suppressMessages(library(Biobase))
suppressMessages(library(jsonlite))

OUT <- Sys.getenv("OUT_DIR", "/workspace/tb_out")
DEST <- file.path(OUT, "full_package")
dir.create(DEST, recursive = TRUE, showWarnings = FALSE)

# Enumerate every eset the pinned package ships.
pkg_data <- data(package = "curatedOvarianData")$results
esets <- grep("_eset$", pkg_data[, "Item"], value = TRUE)
esets <- sort(unique(esets))
cat("N_ESETS:", length(esets), "\n")

num17 <- function(x) ifelse(is.na(x), "", sprintf("%.17g", x))
inventory <- list()

for (obj in esets) {
  acc <- sub("_eset$", "", obj)
  ok <- tryCatch({
    data(list = obj, package = "curatedOvarianData", envir = environment())
    es <- get(obj, envir = environment())
    pd <- pData(es)
    fn <- featureNames(es)
    ed <- experimentData(es)

    # full expression matrix as RDS (doubles preserved exactly)
    saveRDS(exprs(es), file.path(DEST, paste0(acc, "_exprs.rds")),
            compress = "xz")

    # full phenotype verbatim
    pd_out <- cbind(data.frame(package_sample_id = rownames(pd),
                               stringsAsFactors = FALSE), pd)
    pd_out[] <- lapply(pd_out, function(col) {
      if (is.numeric(col)) num17(col) else as.character(col)
    })
    write.table(pd_out, file.path(DEST, paste0(acc, "_phenotype.tsv")),
                sep = "\t", quote = TRUE, row.names = FALSE, na = "")

    writeLines(fn, file.path(DEST, paste0(acc, "_feature_names.txt")))

    inventory[[acc]] <- list(
      accession = acc,
      package_object = obj,
      n_features = nrow(es),
      n_samples = ncol(es),
      annotation_platform = annotation(es),
      pubmed_id = as.character(pubMedIds(ed)),
      experiment_title = ed@title,
      phenotype_columns = colnames(pd),
      sample_ids = rownames(pd)
    )
    rm(es, pd, em)
    gc(verbose = FALSE)
    TRUE
  }, error = function(e) {
    inventory[[acc]] <<- list(accession = acc, package_object = obj,
                              error = conditionMessage(e))
    FALSE
  })
  cat(sprintf("%-22s %s\n", acc, ifelse(ok, "OK", "ERROR")))
}

write_json(inventory, file.path(DEST, "full_package_inventory.json"),
           pretty = TRUE, auto_unbox = TRUE, digits = NA)
cat("DONE\n")
