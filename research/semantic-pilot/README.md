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
