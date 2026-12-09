# #425 — reduce redundant split-graph metadata reads

First narrow warm-path change, not the cold-recovery optimization. Base
fe13e75afc219f01dd2380435965ede70c8182d7, catalog
29cd27ac02c263c328c719aecdbfe7aaf8fa6b3813745dbd95fb0c80bc48d67c
(56 accepted split entries). Installed workbench reported CURRENT before
the live measurements. No change to graph database, catalog, token lifetime,
backend selection or authority.

- `graph._metadata` passes its already-read metadata to the same
  provenance validator instead of querying the table twice; both revision
  column checks and all provenance validation remain.
- Split `verify_corpus_connection` reads the three identity keys in one
  ordered query. Exact expected tuple list required, duplicate/missing/wrong
  identity fails closed with the identity error; profile/pin mismatch keeps
  projection-integrity error. Legacy non-split route unchanged.
- No cross-request caching. Existing SHA checks and NativeGraphSession unchanged.

## Live pilot

`live-pairs.json`: five paired warm dependency queries, randomized order
(seed425), existing installed launcher for baseline and explicit development
checkout for candidate, same governed Turso profile and local accepted cache,
stage observations enabled with REPO_SEARCH_STAGE_EVENTS=1.
Reproduce by running `query deps SOURCE NAME --depth 2 --max-edges 30`
for each source/name in the receipt in each exact checkout, with the same
authorized workbench configuration; compare complete parsed JSON, including
edge order, status, scope and provenance. The candidate uses its own
tools/repo-search only for deliberate exact-revision development QA.
No new services, credentials, corpus builds or writes to graph stores.
All five pairs FOUND and exactly equal; all reduced turso.query calls from
7 to 5; same graph cache and two native graph calls. CLRS three-pair median
980.430 -> 699.138 ms; zeta23 single pair 771.449 -> 829.980 ms; Riemann
single pair 739.204 -> 997.043 ms. Five pairs are not a latency distribution
or general improvement proof. Inclusive telemetry overlaps, not additive.
No peak RSS or cold recovery measurement for this first warm-path change.

## QA and scope
New tests first failed on baseline, then passed on candidate. Exact graph
fixture parity, one metadata read, both revision-column checks retained,
split identity/profile/pin failure and duplicate/extra-row controls.
Existing split reader mock expectations updated, not removed.
Full unit run 1203 tests PASS; first dev/check blocked by absent local
SpecD link, existing pinned shared-cache installer resolved it. First
complete dev/check run then hit one concurrent cache-repair test failure
(OSError39 Directory not empty). Ten isolated repetitions at base and
ten at candidate all passed; root cause remains UNKNOWN, not attributed
to this change or asserted pre-existing. Subsequent full dev/check PASS,
1203 tests, six specs and SpecD graph checks. No change to cache repair.
Hosted exact-head QA/review and broader cold/operation/resource qualification
remain separate; do not close #425 on this first slice alone.
