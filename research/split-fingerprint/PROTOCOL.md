# #425/#278 — one row stream, two historical fingerprints
Current research branch ec6c749 base 4c3e450. Compared current main 832601e:
fingerprint and split inspection logic unchanged; provenance helper refactored
but no behavior change claimed. #278 owns full recovery optimization; this
is specifically the split pair's duplicate FTS scan, not full SQLite build.
Research candidate uses exact existing canonical byte encoding and SHA256
ordering, separate edge and metadata sections, common row stream updates both
digests. All existing schema/quick_check/orphan checks, file hashes, receipt
and pin comparison retained; two original logical hashes required, not a new
fingerprint format or a receipt-only shortcut. One logical context instead
of two, one FTS postings scan/sort and one serialization of common rows.
Inputs read-only, independently accepted pinned split files; no claim about
concurrently modified input or cross-request validity. Six focused tests,
including differing streams, rehashed wrong edge/index, wrong receipt/parent.
Benchmark both full verify calls, same corpus, one warmup each, two
random/reverse blocks (four pairs) for Bignum and Fixpoint; one block (two
pairs) for Provenance because original full check has taken seconds and
combined tool call timed out earlier. CPU and wall, one logical CPU. Includes
all file hashes/receipt checks, excludes independent post-run file hashes and
catalog loading, no new DB downloads or provider mutation. Source freeze
before timings. No claim of peak RSS or general speedup. Production unchanged.
