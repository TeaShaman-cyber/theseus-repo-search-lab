# #435 — bounded Semdup historical function slice replay
This is separate from L0 and Semgrep, and respects theseus-research #116
(disable automatic per-PR Semdup, preserve manual advisory). Reuse original
profile from theseus-research b1d45814cd4d2ba88277873abcc11c7eb262cc7a.
Existing prepare_toolchain verified pinned artifact10614095162 metadata,
inner tar SHA, source/model build receipt; glibc2.39/x86_64 compatible.
Status READY / STALE_AVAILABLE (age80d, expiry2026-12-19, upstream git
pin still equal); setup11952ms. semdup0.2.0, model
nomic-ai/CodeRankEmbed@cpu-nbits-int4-asym. No cold Cargo build, no new
dependency on Repo Search, no automatic CI activation.

Actual repo revision4b367af (shared fingerprint research), exact nine
top-level function slices selected using Python AST line spans, unchanged
source text, hashes and source line bounds in protocol.json. Three known
intentional research copies/rewrites, three related distinct functions.
This detects duplication, NOT the original performance defect (two calls
to the same fingerprint function). The known copies were intentionally
used as an independent experiment; no new defect claim. No source
execution. No full repo index. Native extraction finds11 units including
two nested counted_edges,10 unique texts. Exact CPU all-pairs scan at
threshold0.5, report threshold0.5/0.7/0.8, no chosen policy threshold.
Two passes: initial and fresh embedding DB with timings; model package
cache reused. Existing profile min_lines8 leaves6 units; compare min_lines1.
The initial file-pair counter included the nested counted_edges in the
known file pairs; corrected top_level_counts distinguishes function
identity and reports only the three predeclared pairs. Raw pair scores
retained.

| effective min lines | pairs >=0.5 | pairs >=0.7 | pairs >=0.8 | predeclared top-level pairs >=0.8 |
|---|---:|---:|---:|---:|
|8|12|5|2|2/3|
|1|19|7|4|3/3|

_inspect/_inspect_pair .9586178; verify_split_projection/verify_pair
.8650148 (excluded by min8); _fingerprint_rows/fingerprint_pair .83692497.
Additional nested counted_edges pair1.0000002 is float rounding, not
a score above theoretical1. At .7 there are also nonduplicate related
signals (fingerprint/context, inspect/paired fingerprint). Small selected
panel, intentionally close copies and domain controls, no representative
precision/recall, no threshold promotion or proof of equivalence.

Timed fresh embedding database with packaged model: extract36.83ms,
embed29104.56ms, repeated embed3.84ms, exact scan min8 3.75ms/min1
4.82ms. Largest child max RSS1457520KiB across phases (not simultaneous
aggregate). Toolchain setup excluded from those times. One sample per
phase, no latency distribution. Expensive embeddings dominate even
on nine selected functions; warm exact cache is cheap. Retain manual
only; if future practical use, scope to newly modified units and reuse
verified embeddings keyed to model/content, and test actual independent
historical defect candidates rather than broad semantic gate.
Original full PR cost problem not solved, no production changes.
