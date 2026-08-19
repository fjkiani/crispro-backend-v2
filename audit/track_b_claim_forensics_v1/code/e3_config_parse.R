cfg <- readLines(Sys.getenv("TRACK_B_R_CONFIG", "/workspace/.Rlib/curatedOvarianData/extdata/patientselection.config"), warn = FALSE)
i0 <- grep("^duplicates <-", cfg)
blk <- cfg[i0:length(cfg)]
end <- grep("^[)]", blk)[1]
vec_lines <- blk[1:(end - 1)]
entries <- regmatches(vec_lines, gregexpr("\"[^\"]+\"", vec_lines))
entries <- gsub("\"", "", unlist(entries))
cat("duplicates vector entries:", length(entries), "\n")
esets <- sub("_eset:.*", "", entries)
print(table(esets))
cat("entries with hyphen:", sum(grepl("-", entries)), "\n")
cat("lowcor line:", grep("tcga.lowcor", cfg, value = TRUE), "\n")
