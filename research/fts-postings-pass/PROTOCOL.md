# #278/#425 fused posting witness
Only compare the existing orphan-posting scan plus canonical ordered postings
hash against LEFT JOIN retaining a missing-rowid marker. Preserve exact SHA256
and original minimum orphan ID. No production modification; docsize, schema,
other checks and full digest untouched. Actual stable local full SQLite with
independent accepted split pin, verify original full fingerprint first.
Three real SQLite controls: valid Unicode/repeated terms/nullable source ID,
two orphan postings with docsize deleted, empty postings. Same read-only
connection, one CPU, warmup each, four paired samples for Bignum/Fixpoint,
two for Provenance. Include both SQL passes and canonical JSON row hashing,
exclude full preflight, file hashes and setup. One candidate and baseline;
source frozen before timing. No general full recovery claim or RSS measure.
