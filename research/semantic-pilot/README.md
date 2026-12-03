# Matched-pool semantic retrieval, pilot 001 (#303)

Research only. The panel was frozen at 9cd403ae4e2365ecc2aa09c384d2e6fccf9c3498 before inference. Four complete selected modules contain 240 source rows; this is not a full-catalog or independent relevance benchmark. Exact known witnesses are checked against the existing source-bound lexical API and accepted split receipts before encoding; projection identity and source rows are rechecked afterwards. The gold labels identify one known witness per task, not all relevant results. All rows (including unbound lexical rows) are retained.

## Reproduce

Use the existing pinned offline CPU runtime from Session Search #405/#412. The public model is deepvk/USER2-small at revision 23f65b34cf7632032061f5cc66c14714e6d4cee4. Obtain session_search/local_user2.py from TeaShaman-cyber/theseus-session-search-lab at 8f5c405f28e9a166f42e854f42436368a7de2528 in a separate scratch directory. Adapter SHA256: 605ba0f9310ef24c412019fb6ac527eca592fbe64bf3bbe613f77cda7524c0d0. Its own checks pin the five public model files and runtime versions. See that repository's docs/local-semantic-cli.md for environment setup. Do not copy private Session Search data.

From this repository root, with the verified accepted split cache present, set ADAPTER_DIR and MODEL_DIR to the existing adapter and public model directories, and PYTHON to the pinned CPU environment interpreter.

    PYTHONPATH=src:. "$PYTHON" -B -m unittest discover -s research/semantic-pilot -p 'test_*.py'
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/pilot.py --model "$MODEL_DIR" --receipt /tmp/rs303-replay.json

The receipt stores public source IDs/hashes and ranking identities, not raw vectors or private history. Timing and numeric precision may vary; compare identity, known-witness ranks and score tolerance, not whole receipt bytes. Native-style closed-pool FTS5 includes path, hint and text, deliberately giving the same representation to lexical and dense arms; production FTS uses hint and text and an exact identifier fast path. No production parity is claimed. Exact identifier lookup is separately checked during gold binding.

## Observations

13 English known-witness tasks, hit@5/hit@10/MRR@10: strict 0/0/0, discovery 5/5/0.346154, dense 3/7/0.266758, fixed RRF 6/7/0.358333. Dense helps length, claim and minimum at top10 but loses triangle; RRF loses length at top10. Two Russian diagnostics: discovery 0/2 and dense/RRF 1/2 at top5. Exact identifier control resolves through the ordinary existing exact path; embedding and token matching are not substitutes. The impossible sentinel returns 0 lexical hits, 10 dense and hybrid candidates with top cosine 0.747. No abstention threshold is qualified. Many positive queries also fail. Known-witness retrieval metrics cannot adjudicate all off-target results.

240 vectors, 368640 bytes, 36 chunks truncated at 512 model tokens. Model load 8.446 s, encoding 43.706 s, peak RSS 605912 KiB. Median local lexical 0.3255 ms; query encoding plus dense/RRF ranking 20.542 ms; no network or full-catalog timing implied. Independent rank audit of saved top-10 IDs and content digests matched all reported hit counts/MRR. Source capture unchanged. No new cloud resources, inference API or MCP changes.

Disposition: informative pilot, no model selection. Keep the current exact/lexical route. Next compare a pinned lightweight English encoder and statement-oriented representation against the same panel, then freeze independent tasks and a wider pool before claiming general benefit. A multilingual diagnostic is not evidence that mandatory translation is needed. No generated informalization, proof certification or graph-equivalence assertion. Graph-assisted reranking and grouping remain separate ablations.

## Pilot 002 — model and source-prefix ablation

Preregistered at 5877fe00acc37147bde0793eea547e5cd9ffa884. Same source roster,
gold, query text and full-chunk FTS baseline as 001. The prefix experiment
retains source bytes before a conservative lexical theorem/lemma tactic-body
boundary and leading documentation; ambiguous or other forms remain full.
It is NOT a Lean parser, authoritative declaration type or proof checker.
159/240 rows shortened, 152092 -> 72913 input UTF-8 bytes (52.1% reduction).
Original source evidence remains unchanged. Model-specific tokenizers differ.

| Encoder / representation | Dense hit@5 / @10 | Dense MRR10 | RRF hit@5 / @10 | RRF MRR10 | Truncated | Encode s |
|---|---:|---:|---:|---:|---:|---:|
| USER2 full (001) | 3/7 | .266758 | 6/7 | .358333 | 36 | 43.706 |
| USER2 prefix | 6/8 | .263126 | 7/8 | .407051 | 1 | 22.930 |
| BGE-small full | 6/8 | .276374 | 7/8 | .376923 | 19 | 40.618 |
| BGE-small prefix | 7/8 | .339744 | 6/9 | .386752 | 0 | 20.230 |

All counts are out of 13 authored English known-witness tasks. Both encoders
benefit from the prefix representation in retrieval at selected k and encoding
cost, but not every rank improves (USER2 dense top1 3 -> 2, MRR decreases
slightly; BGE hybrid top5 7 -> 6). No uniform dominance. USER2 prefix restores
the descent witness to hybrid rank2; BGE prefix retrieves length at rank9,
which USER2 hybrid misses at top10. Four EN queries still miss with BGE prefix
hybrid, including both fixed-point definition paraphrases, map_lfp and edit
symmetry. The two RU tasks are diagnostics only: USER2 prefix 1/2 at top1,
BGE 0/2 at top10. Absent sentinel top cosine USER2 prefix .7458 and BGE prefix
.5591; neither is calibrated for rejection. Different model scores cannot be
compared as a common confidence scale. Exact identifier lookup remains separate.

Existing offline CPU venv reused; BGE public safetensors/config downloaded
once into disposable scratch (129 MiB), all six identities verified against
immutable HF revision in 002-plan.json, no new dependencies or remote model
inference. FP32 CPU, 2 threads, max512. USER2 peak RSS 579684 KiB, BGE 665472
KiB (two arms in one process); timings are observed, not controlled throughput
or SLA. All rankings and source digests independently audited. No raw vectors
stored. No held-out quality, full-catalog or production claim.

Reproduce with the pinned adapter/venv from 001 and separate BGE model directory:

    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/ablation.py --model bge --model-dir "$BGE_DIR" --fetch-only
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/ablation.py --model bge --model-dir "$BGE_DIR" --receipt /tmp/rs303-bge.json
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/ablation.py --model user2 --model-dir "$MODEL_DIR" --receipt /tmp/rs303-user2.json

The fetch command requires a nonexistent target directory. Inference is offline.
Next: freeze wider independent tasks and corpus pool before model selection;
compare strongest existing lexical reformulation and exact name routes. Keep
structural graph evidence independent; test typed graph-assisted discovery as
a separate ablation, not a proof or equivalence claim.

## Pilot 003 — new modules and typed dependency ranking

Frozen at 730d68a; expected row-count arithmetic corrected to 423 at
d2fe9a841a96782b4e8aab50a9e4e8005d9d8616 before inference, without changing
queries, modules or ranking. Six modules disjoint from 001/002, four accepted
artifacts, 17 English known-witness tasks, two proof-structure controls,
two absent controls. Authored development holdout, not independent human gold.
335/423 rows uniquely bind to declaration nodes; all 19 gold witnesses bind.
88 unbound rows in Provenance remain eligible for text ranking but not graph
expansion. Verified CSV graph projections: 603 distinct elaborated value
edges and 201 elaborated type edges with both endpoints in this pool. No
cross-artifact joins, no global graph coverage or proof certification.
Forward means uses; reverse means is used by. Distinct in-pool neighbors
receive reciprocal seed rank / degree votes; use five seeds, top20 graph
and base candidates, fixed RRF k60. Same final k and source identities.

| Method | BGE @1/@5/@10 | BGE MRR10 | USER2 @1/@5/@10 | USER2 MRR10 |
|---|---:|---:|---:|---:|
| lexical OR | 2/7/10 | .262885 | 2/7/10 | .262885 |
| prefix dense | 5/10/11 | .425070 | 4/9/10 | .372549 |
| RRF | 5/10/11 | .418301 | 5/10/10 | .403922 |
| RRF + forward | 2/8/11 | .257423 | 1/8/10 | .215266 |
| RRF + reverse | 8/10/11 | .517647 | 5/9/11 | .404062 |

Counts out of 17. Forward expansion worsens rank for both encoders and
adds no known witnesses at k10. Reverse improves BGE rank but not total
k10 coverage; it loses one k5 witness and adds another. USER2 reverse
adds one k10 witness but loses two k5 witnesses while adding one. Neither
direction is a qualified default. Both absent controls still produce ten
dense and graph candidates; graph is not an abstention gate.

Structural controls, base RRF -> reverse: Gauss I' 2->1 in both models;
Euclid E' BGE 14->6 and USER2 15->5. Both have real reverse value-dependency
witnesses to top-five seeds; Euclid also has a type-dependency witness.
This is a small positive demonstration of proof-structure retrieval, not
mathematical equivalence. Detailed row identities and typed witness records
are in the two receipts. Independent top10 identity-based scoring audit
matches all counts and MRRs; both runs reverified unchanged source/graph
projections and identical witnesses.

Initial BGE monolithic invocation returned no diagnostic; follow-up
explicit timeout exit124 after 408/423 encoded. Split into three bounded
141-row foreground batches; every part stores the model/panel/representation
identity, contiguous bounds and normalized finite FP32 vectors. The pinned
adapter verifies model/runtime on each encode. Scratch is trusted disposable
local state, not a durable or adversarially secure vector store. No raw vectors
committed. Total observed encode + query compute across three batches:
BGE 51.948s, USER2 47.818s (excludes separate model loading and capture).
No controlled throughput comparison with 002.

Reproduce with the pinned venv, adapter and model directories from 001/002.
Use a fresh scratch directory per experiment (part files must not exist).
For each model, run part 0,1,2 then evaluate without --part:

    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/graph_pilot.py --model bge --model-dir "$BGE_DIR" --cache "$PART_DIR" --part 0
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/graph_pilot.py --model bge --model-dir "$BGE_DIR" --cache "$PART_DIR" --part 1
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/graph_pilot.py --model bge --model-dir "$BGE_DIR" --cache "$PART_DIR" --part 2
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/graph_pilot.py --model bge --model-dir "$BGE_DIR" --cache "$PART_DIR" --receipt /tmp/rs303-003-bge.json

For USER2 substitute --model user2 and its model directory. Keep both
receipts. No cloud calls, new model or deployment. Next: independently
label task intent, compare bounded graph-aware candidate selection with
the strongest existing lexical reformulation, and measure abstention.
Treat expansion as optional evidence retrieval until wider controls
qualify automatic ranking; retain exact/lexical routes.

## Pilot 004 — explicit intent and rejection controls

Frozen panel at ad73a01f277bed0804cd26ef0144aabe38782538 before fresh query
encoding. Reuses the verified 003 pool and locally cached model vectors,
checks the same panel and representation identity, contiguous parts and
normalization. 20 known source-row witnesses (12 statements, four forward
and four reverse tasks), four designed out-of-scope controls and four
unjudged near-misses. Queries are new; the corpus is not an independent
holdout. Reformulated lexical terms are authored with source knowledge and
constitute an optimistic control, not a deployable automatic rewriter.
Exact anchors are explicit additional input; no inferred anchor claim.

| Method | BGE @1/@5/@10 | USER2 @1/@5/@10 |
|---|---:|---:|
| Original lexical | 4/7/10 | 4/7/10 |
| Source-informed reformulation | 18/20/20 | 18/20/20 |
| Dense | 8/13/15 | 8/12/14 |
| RRF | 6/13/14 | 6/11/14 |
| Always reverse | 8/11/13 | 8/12/13 |
| Explicit cue routing | 11/14/14 | 10/12/14 |

Counts out of 20. Cue routing only recognizes the preregistered leading
phrases, otherwise retains RRF; this is not general intent classification.
On eight explicit graph tasks, BGE routed finds 8/8 at rank1 vs RRF 3/8;
USER2 routed finds 7/8 vs RRF 3/8. Explicit anchor-constrained cosine
ranking finds 8/8 at rank1 in both models, with in-pool degrees 1,1,1,1,2,2,5,6.
All eight gold-anchor pairs have actual elaborated value-dependency edges.
Four singleton neighborhoods make half these controls trivial once anchored.
No claim of solving unanchored retrieval or global graph reachability.

Rejection: threshold is max top1 score of two 003 absent controls, no
tuning on 004. Counts of queries accepted, not relevant candidate counts:

| Gate | BGE positive/absent | USER2 positive/absent |
|---|---:|---:|
| Cosine only | 20/20 and 3/4 | 19/20 and 1/4 |
| Lexical nonempty | 20/20 and 2/4 | 20/20 and 2/4 |
| Both | 20/20 and 2/4 | 19/20 and 1/4 |

Thresholds 0.6150641441 and 0.7605199218 respectively. USER2 rejects one
positive query whose witness was already outside routed top10. All four
unjudged, close-but-different mathematical claims pass every gate in both
models. Neither the negative controls nor high cosine establish mathematical
absence or truth. Do not deploy the rejection rule. Return candidate/unknown
and source evidence, preserve rejected-query diagnostics. Need independent
judgments of confusable hypotheses, plus wider candidate pool.

Reproduce with prior pinned venv, adapter and model directories, and the
verified 003 parts. The exact model/runtime pins and scratch cache policy
remain those in 001-003. For example:

    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/intent_pilot.py --model bge --model-dir "$BGE_DIR" --cache "$PART_DIR" --receipt /tmp/rs303-004-bge.json

For USER2 substitute its model and directory. Receipts store source
identities, top10 rankings and gate decisions. Independent identity-based
score and gate audit passed. Both runs reverified unchanged source/graph
capture. No new cloud resources, inference services or model downloads.
Next: evaluate a source-blind reformulator against fresh tasks, not the
source-informed ceiling, and use explicit graph intent/anchor metadata in
a bounded opt-in experiment before any production change.

## Pilot 005 — deterministic query-only reformulation

Fresh tasks frozen at 5a9dbee, algorithm frozen at
65d8223b8fb23fec7780e7ec33d671367d06526c before ranking. Same verified
423-row pool and BGE prefix vectors as 003, 19 new known source-row
witness tasks, three designed out-of-scope controls and two unjudged
near-misses. The task author knew the source; the deterministic query
rewriter receives only the natural-language query, no gold labels,
source IDs, previous source-informed rewrites or retrieved examples.
This is a query-label-blind algorithm, not an independently blind
benchmark or a corpus-independent generalization test.

The fixed stopword list preserves explicit negation. Generic mathematical
word groups add lexical alternatives (not logically equivalent terms),
without generating declaration identifiers. An independent index arm
adds the split camelCase/underscore declaration-name words as an FTS
column, keeping original path, hint and full source. Same top20 per
lexical/dense arm and final top10; RRF k60. The normalized index changes
BM25 field contents and lengths; this is a retrieval ablation, not an
exact production parity claim. No learned ranking, paid API, new weights,
new infrastructure or automatic production change.

| Method | @1/@5/@10 (19) | MRR10 |
|---|---:|---:|
| Raw lexical OR | 3/5/7 | .197368 |
| Cleanup only | 3/5/8 | .209211 |
| Generic synonym expansion | 3/8/12 | .245301 |
| Normalized names + cleanup | 3/7/8 | .254386 |
| Normalized names + expansion | 5/11/13 | .366291 |
| BGE prefix | 3/11/15 | .341437 |
| Raw lexical + dense RRF | 3/8/12 | .287051 |
| Normalized expanded lexical + dense RRF | 5/11/17 | .407957 |

Normalized expansion plus dense improves k10 by five known witnesses
over original RRF (12 -> 17). Both still miss the constant-stream
and initial-segment agreement witnesses at k10; the latter was at dense
rank8 and is demoted to hybrid rank20. No arm uniformly dominates.
Inflection and domain-specific terminology remain gaps; do not tune the
frozen dictionary against these misses and call the result held out.
Three absent controls: every lexical arm emits candidates for one of
three; dense and both RRF variants emit candidates for all three.
Both unjudged near-misses get candidates in every arm. No evidence that
the expansion verifies hypotheses, determines truth, or solves abstention.

Reproduce with prior pinned venv, adapter, public BGE model and 003 parts:

    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/rewrite_pilot.py --model-dir "$BGE_DIR" --cache "$PART_DIR" --receipt /tmp/rs303-005-bge.json

Receipt holds panel and algorithm hashes, exact source-row identities
and top10, raw/cleaned/expanded query, and aggregate counts. Independent
identity-based score audit matched all k and MRR values. Source roster
unchanged. Next: use a distinct module/corpus pool and externally authored
or source-independent task panel, with explicit anchor-aware graph
retrieval as a separate arm; compare raw, normalized and expanded lexical
before accepting an embedding-backed serving design.

## Pilot 006 — disjoint-corpus transfer

Frozen panel eb48ef3, harness 0484d81. Two complete accepted artifacts
not used in 001-005: decreasing-diagrams-complete (229 rows) and
openai-long-gaps (322 rows), 551 total, 517 uniquely graph-bound rows,
3062 distinct typed edges. CLRS recovery timed out (exit124), leaving
an incomplete staging index; substituted the smaller long-gaps artifact
before freezing tasks or running inference. Both selected artifacts
restored via the existing accepted-release route, verified against catalog
pins. No upstream or cloud projection changes. Research capture corrected
to support exactly one of source_revision/source_commit (two regression
tests); original 005 rewrite code SHA256 unchanged.

19 new known-witness queries, three designed out-of-scope controls,
five explicitly anchored subcases. Tasks authored with source knowledge;
not an independent blind benchmark. Frozen 005 query-only dictionary,
cleanup, identifier normalization and BGE prefix/RRF unchanged.
Four bounded offline encoding batches, total encode/query time 89.98s,
excluding model loading/capture. Same top20 retrieval and final top10.

| Method | @1/@5/@10 (19) | MRR10 |
|---|---:|---:|
| Raw lexical OR | 2/10/10 | .258772 |
| Cleanup | 4/8/10 | .320175 |
| Expansion | 3/10/13 | .341374 |
| Normalized cleanup | 4/10/13 | .336466 |
| Normalized expansion | 3/12/13 | .350439 |
| BGE prefix | 4/11/13 | .383041 |
| Raw RRF | 7/12/13 | .478571 |
| Expanded normalized RRF | 8/12/13 | .510526 |

Both hybrids recover the same 13 known witnesses at k10 and same 12 at
k5; expanded hybrid gains two top1 tasks (mean, square), loses totient.
Per-corpus k10 raw/normalized-expanded/dense/raw-RRF/expanded-RRF:
decreasing diagrams 2/3/3/4/4 of 6; long gaps 8/10/10/9/9 of 13.
No uniform dominance. Normalized expanded lexical matches hybrid count
but differs in witness identities. Three designed absent controls: raw
lexical emits candidates for one, all other lexical arms zero; dense and
both hybrids emit candidates for all three. No absence certification.

Explicit anchored arm finds 5/5 rank1 vs expanded hybrid 1/5 rank1,
3/5 k10. Typed value edges verified; in-pool degrees 1,2,2,3,2
(one singleton). Extra anchor/direction input was specified in the panel,
not inferred by the algorithm. This is constrained neighborhood retrieval,
not evidence that unanchored queries automatically find the correct anchor.
All scores independently recalculated from saved identities; source
capture unchanged.

Reproduce with prior pinned venv, adapter and BGE public model, restore
the two selected accepted split artifacts using docs/split-projection.md,
then use a fresh scratch directory PART_DIR. For parts 0 through 3:

    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/transfer_pilot.py --model-dir "$BGE_DIR" --cache "$PART_DIR" --part 0

Substitute each part index. Evaluate only after all four validated parts:

    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/transfer_pilot.py --model-dir "$BGE_DIR" --cache "$PART_DIR" --receipt /tmp/rs303-006-bge.json

No new model or service. Disposition: deterministic lexical expansion is
a promising inexpensive retrieval candidate; dense and constrained graph
arms contribute complementary evidence. Do not select automatic fusion or
abstention yet. Next use real research request feedback or independently
authored questions, preserve per-route candidates, and qualify a bounded
opt-in lexical prototype before considering new serving infrastructure.

## Pilot 008 — federated ranking on a common candidate pool

Prerecorded in #303 comment 7368301404; harness frozen at 8119dd3 before
measurement. Reuse verified 003 and 006 captures: six distinct corpus
slices, 974 source rows, 36 English known-witness statement queries,
two structural controls, five designed absent controls. Panels and 005
rewriter hash pinned; no inference or new service. Existing authored
tasks, not independent gold or full federation. In-memory FTS5 hint/text
indexes use unicode61, same indexed fields as existing production FTS;
ties in local/pooled indexes use row index rather than production source
path/line. This is a matched-pool simulation, not production replay.
Raw OR and unchanged 005 expansion use identical query for each arm.
Normalized-name field is not included in this comparison.

Each shard supplies at most 5 or 20 lexical candidates. Baseline orders
by local rank then source identity. Coverage counts distinct matching
query terms (FTS phrase matching); weighted coverage sums shared
log((N+1)/(df+1)) over those terms; both retain baseline tie order.
Pooled restricted orders exactly the same candidates by BM25 in one
in-memory union index; pooled oracle ignores local truncation. No raw
cross-shard BM25 score comparison. Exact identifier lookup and grouping
are not exercised in this lexical-only simulation; production routes
unchanged. Candidate membership equality checked for every restricted
arm before measurement.

| Query / per-shard budget | Baseline @1/5/10 | Coverage | IDF coverage | Pooled restricted | Pooled oracle |
|---|---:|---:|---:|---:|---:|
| Raw / 5 | 2/5/10 | 3/10/13 | 7/13/14 | 5/14/15 | 5/16/18 |
| Raw / 20 | 2/5/10 | 3/11/16 | 7/14/16 | 5/16/18 | 5/16/18 |
| Expanded / 5 | 1/5/13 | 5/15/19 | 6/18/19 | 4/17/20 | 4/19/23 |
| Expanded / 20 | 1/5/13 | 4/16/22 | 6/18/20 | 4/19/23 | 4/19/23 |

Counts out of 36. Local candidate recall raw 16/36 at budget5 and
26/36 at budget20; expanded 20/36 and 27/36. Even unrestricted pooled
BM25 misses 13 of 36 expanded queries at k10. At budget20 expanded
coverage gains ten and loses one k10 witness versus expanded baseline;
IDF gains nine and loses two; pooled gains eleven and loses one.
The trap-cofinal witness is lost by every reranker in both query modes.
No uniform dominance. Both structural controls miss top10 throughout.
Raw lexical emits candidates for one of five designed absent controls;
expanded emits zero for all five. Not absence certification. All
172 task/mode/budget combinations scored, identity-based independent
metric audit PASS; source and graph capture unchanged before/after.
Measured ranking loop 0.4971s excludes capture and index construction
and does not establish network latency or full catalog cost.

Reproduce with existing verified split cache:

    PYTHONPATH=src:. python3 -B research/semantic-pilot/federation_pilot.py --receipt /tmp/rs303-008.json

Disposition: global ordering is a high-priority improvement; shared
statistics would need catalog/version binding, real cost measurement
and independent labels before promotion. Coverage is a simpler
statistics-free candidate worth testing in a bounded opt-in path;
do not introduce a central full-text service merely to copy the oracle.
Test exact/grouped/unavailable semantics, candidate recall and real
research feedback before changing the deployed default.

## 011 — dependency-based candidate expansion on full local projections (#263/#303)

Separate applied retrieval experiment, not the proof-distance H1–H3 study.
Frozen harness 6017b78f179d714c3ffbb7dbaa1a24d0ff1c1801.
Uses existing 003/006 source-informed statement witnesses (33 known, five
designed-absent controls), excluding the proof-space corpus; reused tasks,
not a new blind benchmark. Five full accepted local projections, 8143 nodes,
56591 distinct non-self elaborated value edges, 4916 uniquely source-bound
graph candidates. These are scoped graphs, not full Mathlib environments.
Production lexical and coverage federation implementation from ce298b29
(PR308; retrieval/multicorpus/turso_query identical to main 901d57a2).
Top20 per corpus, global coverage, distinct source-scoped candidate IDs,
first20 baseline. No live cloud reads in the benchmark. Graph expansion
uses only bound first-five lexical seeds (missing bindings skipped),
same-artifact direct/closure Jaccard, directed seed containment,
smoothed IDF-weighted closure Jaccard, and reverse direct edges.
IDF document population is every uniquely source-bound node of each
local projection, including empty cones; not the joint-study sample.
Root excluded from transitive closure even in cycles. Empty feature
sets do not score, self-match excluded per seed. Within-seed scores
ranked locally; rank fusion k60 with reciprocal seed rank and baseline,
not raw scores compared across artifacts. No proof-equivalence claim.
Exact source lookup and content digest checked for every graph-added
top10 result, projection receipts reverified after run.

Results: coverage @1/5/10 = 2/6/9; direct = 1/4/10;
closure = 0/5/9; containment = 2/5/7; IDF = 0/6/9;
reverse = 1/5/7. Every hybrid reduces MRR@10 relative to baseline.
Direct rescues 3 known targets into top10 from outside lexical top20,
loses 2 old top10 hits. Closure and IDF rescue two into top10, lose two.
Three of five designed-absent queries return candidates in all arms.
No evidence to make a global reranker default. Graph expansion adds
new relevant candidates, so a separate related-results channel merits
a fresh bounded test. A retrospective union of lexical top10 and
hybrid top10 is descriptive only, with at most20 results, not a
predeclared production policy. Dominators not implemented in 011.
Setup17.70s (includes verification and feature calculation),
evaluation7.05s (38 queries with six arms and exact checks), not
production service latency or billed resource usage.

Reproduce from research checkout with pinned production worktree
and existing verified accepted cache:

    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/structural_retrieval.py /tmp/011-replay.json

Use a checkout of ce298b29 instead of the named worktree if needed;
verify source identity first. Receipt: 011-structural-receipt.json.
Native MCP cross-check for the rescued trapezoid identity and its
lexical seed: request 28b4db9f756c426ba3ab4f92cf24b6d1 and
4eefec25cf9f4547b0dc5ce8490a036d, both FOUND at source revision
038d0d12d969a41991262ecdb1bf65972884494c. No deployment, private
correspondence or joint-study outcomes published.

## 012 — candidate depth versus display pagination (#159/#263)

Frozen probe 1d2b272ac6d79ddf63dfe19250918bded7d1bb98.
Same accepted catalog, five full local projections, 33 previously authored
known-witness queries and five designed-absent controls as 011.
Uses actual accepted coverage ranking code at ce298b29, with fixed
per-corpus candidate budgets 20 and 50 and global limits sufficient to
return the entire bounded federation roster. Deduplicates by source-scoped
candidate identity for this measurement, not exact-text grouping.
Slices the fixed roster into pages of ten in memory; checks concatenation
and uniqueness. No implemented server cursor or persistence mechanism.
Coverage @10/20/50/100/all: budget20 9/10/17/19/19;
budget50 8/10/14/17/21. Total distinct candidate slots across 33 known
queries: 3300 and 8249, respectively. Prefix20 changes in 32 of 33 when
budget increases: raising limit is not stable continuation. Source
receipts unchanged. Evaluation 1.93s locally, excludes verification,
not production latency or cost. No new cloud calls.
Independent audit recomputes ranks from complete rosters, checks page
counts, unique identities and equality of old baseline top10 to 011.
Design implication: separate candidate budget from page size; bind
continuation to the same query, ranking and verified roster identity.
Session Search's generation-bound browse contract is a donor for
continuation semantics, not an already implemented ranked search cursor.
Full bounded roster exhaustion is not corpus/theorem completeness.
Preserve partial/unavailable corpus status and exact-text occurrences
when designing production pages; do not silently repeat federation
for every page. No serving changes or H1–H3 computation.

Reproduce with the pinned production checkout as in 011:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/paging_probe.py /tmp/012-replay.json

Receipt: 012-paging-receipt.json.

## 013 — proper internal dominators as a retrieval feature (#263)

Algorithm frozen at d3d080688f619ee52fcf440c183a0cda910632cc.
Same five verified full scoped value-dependency projections, frozen 011/012
task panel and budget20 lexical roster. No proof-space corpus, new H1–H3
scores, or private correspondence. Reused source-informed witnesses are
exploratory, not held out. Compute immediate dominators via iterative reverse
postorder over each source-bound root's reachable graph. Represent each
profile by (target, proper dominator) pairs excluding root and target;
unreachable targets and empty profiles do not establish similarity.
Jaccard over pairs uses the existing local per-seed rank aggregation;
this is an applied feature, not the joint-study fixed target-domain metric.
Independent vertex-removal oracle agrees on 600 deterministic random
graphs and 63 deterministic sampled real roots, including nonempty profiles.
4916 source-bound roots, 3177 nonempty profiles, 283874 pairs in aggregate;
27/33 known-witness queries have at least one nonempty seed profile.
Preserve the first10 lexical results; append up to10 distinct related
results from the top20 graph-only roster, skipping already shown IDs.
This is an at-most20 display comparison, not an equal number of returned
slots: lexical660, direct/closure/containment/IDF640 each, dominator600.
Known targets found: lexical10/33, direct12, closure11, containment11,
IDF11, dominator10. Direct gains trapezoid, cancellation, tail; all
structural policies lose the lexical power target (rank11..20). Dominator
gains tail alone. Trapezoid lexical rank23/29 at per-corpus20/50;
cancellation absent/178; tail absent from both complete bounded lexical
rosters. Tail ranks12/12/16/11/19 in direct/closure/containment/IDF/dominator
separate pages respectively. All graph-added identities and text digests
checked with exact retrieval. Three of five designed-absent queries
return candidates in every arm; no relevance claim for unjudged hits.
Source receipts unchanged. Setup18.71s, evaluation7.52s, local only.
Independent roster/rank audit PASS. No default ranking change warranted.
Prefer testing complementary continuation without displacing existing
lexical pages; independent task panel still required for generalization.

Reproduce with pinned production checkout ce298b29 as in 011:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/dominator_retrieval.py /tmp/013-replay.json

Receipt: 013-dominator-receipt.json.

## 015 — transfer to order theory and edit distance (#263)

Independent branch research/263-transfer-015 from accepted 013 research
head. Parallel 014 work on research/303-semantic-pilot is separate;
accidental overlapping panel edit was reverted (581dc54 restores 014
file exactly to 6d571e8). This experiment's frozen panel is 090f315,
algorithm b06e53f; negative primary result and post-hoc diagnostic code
committed at 39d8dcd before diagnostic scoring.

24 previously unused source-informed witnesses, 12 each from mathlib-order
and openai-edit-distance, deterministically chosen from unique bound
theorem/lemma rows using SHA256('014:'+ID) order. Two designed-absent
controls. Paraphrases authored from source before scores, not independent
human judgments. Seven full verified accepted projections; five previous
corpora remain competitors. No Nikolaou proof corpus or H1–H3 scoring.
Actual production lexical and coverage code pinned ce298b29.
Same graph-ranking algorithms as 011/013, first five bound lexical seeds,
top20 graph roster. Compare lexical first30 vs lexical first20 plus up to
10 distinct graph results, backfill from lexical continuation. Also
compare entire bounded lexical roster plus up to10 new graph results
without displacement. Exact witness lookup and newly added text hashes
checked; projection digests reverified. At both per-corpus20 and50,
all arms find 0/24 targets among first30 (720 displayed slots each).
Full lexical roster finds 1/24 at budget20 and 2/24 at budget50; no
structural arm adds a target. Correct-corpus graph seed in only 2/24
queries at either budget, one query lacks bound seeds entirely. All
24 exact witness lookups succeed. Scoped raw retrieval at50 contains
2/24 target source rows, both bound; no observed gold row present
unbound in full roster. Structural feature computation and retrieval
setup22.96s, evaluation12.76s locally. Not production latency.
The failure is at seed retrieval on this test, not evidence that
graph similarity is intrinsically useless.

Separate post-hoc diagnostic reuses existing 005 cleanup/rewrite
functions unchanged and applies actual coverage retrieval at budget50,
same graph direct expansion. Cleanup raises correct-corpus seed queries
from2 to8; rewrite to4. Each finds3/24 in full bounded roster; still
0/24 at30; direct expansion adds no gold. Do not tune from this result.
No new model or index, server or deployment change.
Native example outside benchmark: scoped evidence query "indel edit"
returns indel_le_two_edit first (c4ada8540d74497ba499f6571fd84b7e).
Context confirms exact statement (2b87bffbc9b947968fbde2482c9690dc).
Reverse lookup of Script.indel_simulation (7f59f0cd313447b0a88bfd96c70afe70)
and structural packet (389a654ef7cb4fbfbba9b5ca6619576b, journal revision
1ac72e91ddbc0e17fcbf5991c344d17c443ff2c2, FOUND,790ms) confirm the
direct value-dependency witness. This scoped, source-informed probe
is not a blind retrieval result and does not change benchmark scores.

Receipts: 015-transfer-receipt.json, 015-diagnostic-receipt.json.
Reproduce with pinned ce298b29 checkout and verified projection cache:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/transfer_015.py /tmp/015-transfer.json
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/diagnose_015.py /tmp/015-diagnostic.json
Diagnostic reads committed primary receipt, not the /tmp replay.

## 016 — full-projection identifier normalization and pooling (#303)

Frozen diagnostic code 16b59b1; same 015 panel (24 known witnesses,
two designed-absent queries), not independent or prospective. All 16,610
source rows of the seven accepted projections, including unbound fragments;
original row and content hashes validated. Reuse 005 cleanup, rewrite and
identifier_words unchanged. Raw pooled FTS5 (hint/text), normalized pooled
FTS5 (adds segmented hint aliases), normalized per-shard FTS5 with common
literal coverage across 50 candidates per corpus. Pooled cap350; this is
an oracle for common corpus statistics, not a deployed backend. Stable
row order by source/path/line/id. Row retrieval rank, not graph-bound seed
recall: known target source row linked by an exact accepted declaration
lookup. Correct-corpus first5 counts include unbound rows.
At raw/clean/expanded query modes all arms find0/24 at30.
Full capped pooled raw:1/4/3; normalized pooled:2/5/5;
normalized shard coverage:2/3/3. Correct-corpus first5 for normalized
coverage:8/14/15 (row-level, cannot compare directly with 015 bound-seed
metric). Scoped normalized per-shard50 target count2/3/3.
One designed-absent query has candidates in each arm. Not relevance
judgments, no certified absence. Build and verification25.06s, evaluation
2.46s, peak RSS160004KiB. SQLite logical page bytes19,111,936 raw pooled
and19,243,008 normalized pooled (+131,072, +0.69%); normalized shards
19,566,592. No actual provider storage or query billing estimate.
Three focused tests and independent rank/count audit PASS.
Name segmentation and pooled statistics alone do not bridge the
natural language to Lean terminology gap. No serving changes.

Reproduce with pinned ce298b29 and existing verified projection cache:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/normalized_transfer.py /tmp/016-replay.json

Receipt: 016-normalized-compact-receipt.json. Losslessly packed into a
shared row-reference table to respect existing 4 MiB QA limit;
original verbose JSON remains in commit 001bafe. Use
`python3 research/semantic-pilot/compact_receipt.py unpack research/semantic-pilot/016-normalized-compact-receipt.json /tmp/016-unpacked.json`
to reconstruct the complete result and verify its canonical SHA256.

## 017 — mathematical vocabulary development probe (#303)

Frozen glossary and algorithm at f4c9f6d. Same 015 known-witness
panel and seven complete projections as 016. Post-hoc development,
NOT a held-out evaluation: glossary was authored after inspecting 015
tasks and failures. Forty-five fixed phrase groups translate common
English mathematical vocabulary into short formal retrieval terms,
no full target declaration or source ID injected. These are search
hints, not meaning-preserving logical transformations. Match whole
words/phrases; no-match uses existing cleanup. Reuse 016 segmented
hint indexes. Pooled BM25 cap350, per-shard50 normalized coverage,
and per-shard50 distinct concept coverage (one vote for any matching
synonym in each group). Exact accepted source-row identity is gold.
All 24 known queries match glossary groups; scoped candidate recall
22/24. At10/30/50/100/full capped roster: pooled15/20/21/23/24,
literal coverage14/18/20/22/22, concept coverage13/20/22/22/22.
Correct-corpus source row in first5 for all24 in each variant,
not necessarily graph bound. One of two designed-absent queries
returns candidates. Setup34.48s includes projection verification
and index construction, evaluation0.90s local. No production changes.
Independent receipt rank/count audit and three focused tests PASS.
Freeze the vocabulary before selecting new prospective tasks;
do not generalize the post-hoc gain or promote to production yet.

Reproduce with pinned ce298b29 and verified projections:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/formal_vocabulary.py /tmp/017-replay.json

Receipt: 017-glossary-receipt.json.

## 018 — prospective vocabulary transfer (#303)

Glossary frozen in 017 at f4c9f6d before selecting new targets;
SHA256 ff4880d136bcdb966c528fbd1834960c8d6c6a0672d6038085d67c24a6aec35e.
Panel cfd2817, runner e0b1498, both before scoring. Twenty new
source-informed English queries, ten each in order and edit distance,
deterministically selected by hash from uniquely bound source rows
excluding earlier panel IDs; two designed-absent controls. Same 16,610
rows and seven verified complete accepted projections as 016/017.
No corpus hints, full target IDs or changes to glossary during scoring.
Not independently blinded or expert-adjudicated. Compare actual pinned
ce298b29 raw production coverage, normalized cleaned coverage,
normalized glossary literal and distinct-concept coverage (50 per
corpus), and glossary pooled BM25 (350 cap). Exact source-row
identity is the known target, not a claim of graph binding for all
retrieved candidates. All 20 exact lookups and all source hashes verified.
17/20 match at least one glossary group; others fall back to cleanup.
Results @10/30/50/100/full:
raw 0/0/0/1/7;
clean 1/2/2/4/8;
formal coverage 3/6/6/7/8;
formal concept coverage 2/4/4/8/8;
formal pooled 5/8/8/10/14.
Correct-corpus source row in first5: raw7, clean12, all formal20.
At30 by source (order/edit): formal coverage2/4, concepts2/2,
pooled2/6. Full-roster comparison vs raw: formal shard coverage
gains4 loses3, pooled gains8 loses1. Thus keep raw retrieval as
complementary route; synonym-group counting is not uniformly better
than literal coverage. One of two designed-absent queries returns
candidates in each variant. Setup23.10s, evaluation1.73s local,
not production latency or billed storage. Independent receipt audit
PASS. Source receipts unchanged. This establishes some transfer within
the same two mathematical domains, not broad semantic generalization.
No serving or default ranking change. Next evaluate bounded union
of original and formal candidates, with exact binding coverage and
new tasks outside these two domains before production promotion.

Reproduce with pinned ce298b29 and verified projection cache:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/prospective_vocabulary.py /tmp/018-replay.json

Receipt: 018-prospective-receipt.json.

## 019 — fixed dual-route retrieval across three further domains (#303)

Alternating unique merge frozen b096807 before target selection; panel
2a6cb4b, runner 46625a5 before scoring. Glossary and normalization
unchanged from 017/018 (SHA256 pins in runner). Eighteen source-informed
queries (six each digamma, decreasing diagrams, long gaps) selected
deterministically from uniquely location/hint-bound theorem/lemma rows,
excluding previous panels including parallel 014; two designed-absent
controls. Same seven verified projections and 16,610 original rows.
Production raw coverage at ce298b29 and normalized literal glossary
coverage, each at most50 candidates per corpus. No corpus hints or full
gold IDs in retrieval queries. Compare alternate unique cap350, a
simulated25+25 per-corpus extraction-slot allocation (prefixes of the
already retrieved per-route50 local lists, reranked separately), and
raw-full plus novel formal-full continuation. The equal output cap is
not an equal number of returned rows or backend reads: the 50+50
routes can retrieve twice as many candidates before merging. The
25+25 replay measures candidate allocation only, not reduced provider
cost. Full union has up to700 rows and preserves the entire raw roster.

Known targets @5/10/30/50/100/full:
raw 6/9/10/10/12/16;
formal 3/3/4/4/7/10;
dual350 7/7/9/10/11/16;
dual25x2 7/8/10/10/14/16;
uncapped raw-first union 6/9/10/10/12/17.
Total known-query returned slots 6267/5694/6300/5542/10598.
Both dual policies recover digamma-06 but lose digamma-02 compared
with complete raw roster. Full union recovers digamma-06 (rank432)
without loss; digamma-01 absent from both routes. Verified exact-bound
seed from correct corpus among first5: raw15, formal14, both dual16,
raw-first union15 of18. Exact source binding requires a unique
location/hint match and accepted exact retrieval with matching source
row/hash; no claim all remaining rows are unbindable. 14/18 queries
match glossary groups; no-match uses cleanup. One designed-absent
query returns candidates in every variant. Setup30.62s and evaluation
2.47s locally, including verification and multiple replay arms, not
production latency or cost. No cloud requests or source mutations.

Retrospective replay of frozen 018 rosters (20 targets, no new
retrieval): raw/formal/dual350/union @30 = 0/6/4/0, complete
roster counts 7/8/11/11. Union preserves raw, and dual350 gains four
without losses in this panel. These are different source-informed
domains, not a population-wide generalization. Cross-domain evidence
does not justify replacing raw retrieval or default ordering.
Independent rank/roster/union/seed-count audit passed for both panels.
Receipt contains all candidate rosters in lossless reference-table
encoding (compact_receipt.py); nested retrospective stays explicit.
No production changes or H1-H3 scoring.

Reproduce with pinned ce298b29 and verified local projections:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/cross_domain_dual.py /tmp/019-replay.json

Receipt: 019-dual-receipt.json.

## 020 — additive structural continuation from verified dual-route seeds (#303)

Post-hoc diagnostic on the frozen 019 panel, not a new held-out test.
Runner frozen b73df88 before scoring. Reuse 015 graph features and
011 direct/closure Jaccard ranking, exact accepted graph and source
bindings. Use previously verified bound seeds in first5 raw or
alternating dual350 rows. Generate up to20 ranked graph candidates;
verify each source identity and text SHA256 by exact retrieval. Append
up to10 previously unseen source rows after the entire 019 raw-first
lexical+formal union, preserving all prior rows and order. The union
finds17/18 known targets; raw direct, raw closure, dual direct and
dual closure each remain17/18, no losses and no extra known target.
Novel candidate counts across known queries149/161/154/146; queries
with additions17/18/16/16 respectively. These new candidates have no
independent relevance labels. The remaining digamma-01 target is not
recovered. Exact source binding is not evidence that a seed is
mathematically relevant. Setup26.48s, evaluation4.06s locally, including
source verification; no provider cost measurement. Independent audit
of prefix preservation, seed identity, ranks and added rows passed.
All source receipts unchanged. No production changes, no H1-H3 scoring.
Keep separate continuation routes, and investigate better query-specific
seed selection before promoting graph reranking.

Reproduce with pinned ce298b29 and verified local projections:
    PYTHONPATH="$HOME/worktrees/rs-307-batch-binding/src:$HOME/worktrees/rs-307-batch-binding:research/semantic-pilot" python3 -B research/semantic-pilot/graph_continuation_020.py /tmp/020-replay.json

Receipt: 020-graph-continuation-receipt.json.
