FULL <- file.path(Sys.getenv("TRACK_B_DATA", "/workspace/tb_out"), "full_package")
esets <- sub("_exprs.rds$", "", list.files(FULL, pattern = "_exprs.rds$"))
for (e in esets) {
  m <- readRDS(file.path(FULL, paste0(e, "_exprs.rds")))
  cat(sprintf("%-22s dim=%5dx%-6d colnames=%s rownames=%s NA=%d dup_colnames=%d dup_rownames=%d\n",
      e, nrow(m), ncol(m), !is.null(colnames(m)), !is.null(rownames(m)),
      sum(is.na(m)), sum(duplicated(colnames(m))), sum(duplicated(rownames(m)))))
}
