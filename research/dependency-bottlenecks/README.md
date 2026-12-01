# Shared dependencies and bounded vertex-removal reachability (#265)

Research-only extension of the symbolic method repertoire. The accepted
helper CLI is unchanged. No external model calls or new service.

## Two distinct questions

1. Shared witnesses: how many explicit candidates' deterministic shortest
   witnessed paths contain a given intermediate declaration?
2. Bounded vertex-removal reachability: after excluding that declaration
   and its incident edges, can a candidate still reach the target within
   the same depth limit?

A shared intermediate is not necessarily a bottleneck. One counterexample
path is sufficient to establish a bypass in the observed graph. When the
reverse traversal is truncated, failure to find a bypass is UNKNOWN, not
a cut. When complete, a cut is qualified by the indexed corpus boundary,
value-edge evidence, selected endpoints and maximum path length. A longer
path or an unindexed dependency may still exist. Neither a bypass nor a cut
establishes dispensability/necessity of a theorem, independent proofs,
semantic equivalence or causal importance: dependency edges encode references,
not alternative inference rules.

Only elaborated value dependencies participate; type/static/preview edges
are excluded. Parallel references between the same declarations are collapsed
to vertex adjacency for these particular structural methods, not for the
existing evidence packet. Endpoints are never removed for their own pair.
A target equal to a candidate has a zero-edge witness.

## Algorithm and independent checks

One reverse breadth-first traversal builds shortest witnesses. Only interior
vertices on a witnessed path need deletion tests: deleting any other vertex
cannot invalidate that witness. For each distinct interior vertex, repeat
bounded reverse BFS with that vertex excluded. Report which candidates share
the witness, which retain a bypass (including its vertex sequence), which
are bounded cuts, and which remain unknown. Ties use sorted exact vertex IDs.
This is exact for reachability in the supplied finite graph and bound, not an
optimization of mathematical usefulness. At most 32 candidates, 500 edges and
depth 5. Cycles terminate.

Independent forward layer expansion checks all candidate/vertex pairs, even
vertices absent from the chosen paths, against the same graph. For complete
retrieval cases, recursive SQL also tests each reported intermediate/candidate
pair against the full verified local serving graph, independently of the
returned reverse neighborhood. SQL uses the same depth, typed edge predicate
and deleted vertex. The synthetic tests include a chain, diamond, longer
bypass outside the depth limit, cycle, truncated graph with positive bypass,
order/duplicate invariance, and all 64 loop-free directed graphs on three
vertices at depths 0–3 with both completeness states.

## Reproduction

Base accepted implementation: 5816c1f81258ac74ab49092bebe2cdc1c9b98286.
Use the normal authorized query profile and warm verified local graph cache.

```sh
PYTHONPATH=.:src python3 -B research/dependency-bottlenecks/run_bottlenecks.py
PYTHONPATH=.:src python3 -B research/dependency-bottlenecks/verify_sql.py
PYTHONPATH=.:src python3 -B -m unittest discover -s tests -p test_dependency_bottleneck_research.py
```

Seven fixed targets and candidate inventories from the accepted #280
experiment, no post-result target substitution. The reverse graph and
accepted identity are verified by the existing rank_branches contract.
Receipts bind graph SHA-256, catalog and artifact, target, depth, candidate
inventory, query completeness and results. Only declaration IDs and path
vertices are stored, no theorem text. The SQL verifier reads the checked-in
control receipt; it deliberately skips the incomplete Zeta23 case.
The two scripts use assertions as research checks and must not run with
Python optimization that disables assertions.

## Observations

| Target | Witnessed candidates | Shared intermediates (2+ candidates) | Bounded cut pairs | Bypass pairs | Unknown pairs |
| --- | ---: | ---: | ---: | ---: | ---: |
| Poincare m75SmoothPoincare | 4 | 1 | 3 | 0 | 0 |
| CLRS inverse Ackermann | 5 | 2 | 7 | 0 | 0 |
| CLRS topological sort | 1 | 0 | 0 | 0 | 0 |
| Fixpoint incremental | 12 | 1 | 6 | 0 | 0 |
| Zeta23 frobSq | 12 | 1 | 0 | 0 | 2 |
| FLT regular | 3 | 0 | 0 | 1 | 0 |
| Provenance toComposite | 12 | 0 | 1 | 1 | 0 |
| Total | 49 | 5 | 17 | 2 | 2 |

A pair is a candidate and an intermediate on that candidate's chosen witness.
The total shared count is across cases, not global node uniqueness. Six
complete reverse traversals, one DEGRADED. 3,087 independent forward
reachability checks matched. Full serving-graph SQL independently confirms
all 19 complete-case intermediate observations: 17 bounded cuts and 2
bypasses. The Zeta23 pair negatives remain unknown.

Examples:
- CLRS `costedFind_amortized_le` lies on four candidate witnesses toward
  `root_height_le_inverseAckermann`. All four lose bounded reachability
  after its exclusion. This is a scoped structural bottleneck.
- Poincare `m90EndpointPackageFromMilestones` is shared by two candidates,
  both bounded cuts under this test.
- FLT `FLT_small` has a chosen two-step reference path via
  `fermatLastTheoremFive` toward `flt_regular`; removing that intermediate
  still leaves a two-step path via `fermatLastTheoremSeven`. These are
  different graph routes, NOT alternate proofs of FLT.
- Provenance `gammaRew_valid` has a bypass via `rewriting_provRel` after
  excluding `gammaRewOf_valid`.
- Zeta23 `frobSq_specMap` occurs on two shortest witnesses. A 500-edge
  truncation prevents claiming that either is an indexed cut.

The controls are small and selected by prior research, not a statistical
sample. No new semantic or cross-corpus bridge inference. Next product
increment: expose shared-witness and bounded-bypass methods with explicit
provenance and omissions, after specification and QA. Do not combine them
into a universal relevance score.

## Exploratory weighted anchored reduction (#263)

Separate from bounded bottleneck search, a read-only pilot on the accepted
ETH value-dependency projection (graph SHA256
`a3956cc42d542908dc4b22b3ef7d8d7bd87249d146a05161eb5c98505270be90`)
reduces the union of two reflexive cones. Original edges have unit cost.
Keep both roots, all their direct successors and 24 further vertices selected
by stable SHA256 order before reduction. Repeatedly eliminate an unprotected
vertex with at most one incoming or outgoing neighbor, adding local summed-cost
shortcuts and keeping the cheapest parallel alternative. This heuristic does
not increase edge count at any step. It is not a minimality theorem.

The original 6,210 vertices and 44,937 edges reduce to 66 vertices and 193 edges.
Compare independent BFS on the original to Dijkstra on the reduced graph:
1,156 ordered anchor-pair comparisons (including unreachable/reflexive pairs)
and 580 root-to-anchor comparisons under nine retained-vertex deletion
scenarios, zero mismatches. Replayed twice with byte-identical receipt.
The deterministic anchor rule is exploratory, not a held-out evaluation.
The formal natural-cost single-step invariants are tracked separately in
math-research-lab #219; no proof certification is a query prerequisite.

Reproduce with the exact accepted graph cache at the fixed path in the script (read-only; no raw graph output or caller-supplied path):

```sh
python3 -B research/dependency-bottlenecks/weighted_reduction_pilot.py
python3 -B -m unittest discover -s tests -p test_anchored_reduction_research.py
```

Compare stdout to `263-weighted-reduction-receipt.json`. Python optimization
must be off; assertions are research checks. Synthetic controls include all
4,096 loop-free four-vertex digraphs. Preserve only the specified shortest-cost
and reachability observations. This does not preserve path multiplicities,
unselected vertices, edge provenance, raw dependency-set similarity, or
arbitrary deletion of suppressed vertices. No runtime, cache or corpus
acceptance change; no claim of semantic proof similarity or speedup.

## Replay certificate for the anchored reduction (#263)

A compact **recipe**, not a list of all paths: the certificate consists of
the ordered eliminated vertices and the claimed final vertex/weighted-edge
relation, bound to the exact original graph and protected anchor set.
The independent checker replays every local elimination using a flat
relation scan and constructs original-edge witness walks. For each endpoint
pair it selects the least total cost among the surviving edge and local
two-segment alternatives. It compares the complete final relation, including
isolated retained vertices, with the claimed result. A witness alone only
establishes an upper bound; checking all alternatives prevents a missing
cheaper edge from passing. Each recovered witness has only eliminated
vertices in its interior, so it avoids any permitted deletion of other
retained vertices. The abstract single-step invariants compose along the
order. Unit original edge costs, positive shortcut lengths, no signed
weights, provenance of one cheapest alternative only; this does not
preserve multiplicity, all exact walk costs, or source-level proof identity.

```sh
python3 -B research/dependency-bottlenecks/anchored_replay_certificate.py
python3 -B -m unittest discover -s tests -p test_reduction_certificate_research.py
```

The pinned ETH pilot produces 6,144 elimination steps, 66 retained vertices
and 193 verified final edges. Original-edge witnesses total 859 edge
occurrences (maximum cost 13). Two executions agree byte for byte.
The public receipt contains hashes, not the actual declaration inventory or
graph. Reconstruct the certificate and witnesses deterministically from the
exact accepted local projection. The checker is deliberately independent and
simple, not a linear-time or minimal-size certificate theorem: it scans the
current relation at each step. No production query changes, speedup claim,
or semantic equivalence claim. Synthetic controls include all 4,096 directed
four-vertex graphs without loops and deliberately corrupted certificates.
