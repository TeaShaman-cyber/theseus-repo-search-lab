# Evidence-budget method repertoire (#265)

Research-only. The accepted helper `rank-branches` and `evidence-packet`
remain unchanged. The researcher chooses the objective; there is no
automatic selector or universal relevance score.

## Methods and limits

| Method | Objective | Evidence boundary |
| --- | --- | --- |
| Rank prefix | retain the closest witnessed candidates first | rank is distance, not scientific merit |
| Edge coverage | maximize distinct exact edge objects retained | no claim about unobserved graph |
| Path coverage | maximize number of complete candidate paths | not number of distinct proofs |
| Entrance coverage | maximize distinct final edges entering the target | structural diversity, not independence |
| Exhaustive oracle | optimum for each explicit objective at a fixed byte limit | only the enumerated candidate set, at most 12 paths |
| Pareto frontier | retain nondominated (bytes, edges, paths, entrances) vectors | one deterministic representative per equal vector, not all equivalent subsets |

Greedy selection uses positive marginal gain per added canonical envelope
byte, exact rational comparison, and deterministic ties. It does not need
the full enumeration. The oracle uses the selected objective, then minimizes
bytes, then uses the mask as a deterministic tie-break. No weighted sum of
incommensurable objectives. The frontier includes cost as an objective, so
it includes cheaper tradeoffs even under the same budget ceiling.

Every candidate choice includes whole paths, exact target context and
provenance, original retrieval statuses, unwitnessed candidates, and
explicit omitted-candidate identities. The outer research envelope records
selection partialness independently of retrieval partialness. The measured
limit covers this entire canonical JSON envelope; the inner packet has a
constant maximum of 262144 bytes. This is not yet a production selection API
or a model-specific token budget.

## Reproducibility

Base accepted implementation: ae324ac56161819aa7b0ab030e7c1812eb778b27.
Run with the ordinary authorized Repo Search query environment:

```sh
PYTHONPATH=src python3 -B research/evidence-budget/pilot.py
PYTHONPATH=src python3 -B research/evidence-budget/repertoire.py
PYTHONPATH=src python3 -B -m unittest discover -s tests -p test_evidence_budget_research.py
```

The original four-case pilot is preserved as `265-live-pilot.jsonl`.
The extended run `265-repertoire.jsonl` compares separate objectives on
these four development cases and three prospective additional coverage
witnesses (Zeta23, FLT regular, Provenance). The fixed holdouts were
recorded before querying in #265 comment 7266388486. These are structural
holdouts, not independent statistical draws or semantic model tests.
Source IDs, exact artifact and catalog hashes, candidate inventory,
original query statuses, and canonical input hashes are recorded.
No theorem text is saved by these scripts.

Each case uses at most 12 sorted distinct reverse value-edge sources,
depth 3–5, at most 500 graph edges, and 25/50/75% of the difference between
empty-selection and full-selection envelope sizes. All subsets were
serialized and round-trip verified. No model calls.

## Observed results

Seven targets, 21 budget conditions, 12,346 enumerated subsets.
All four development input hashes match the earlier pilot. The
combined greedy methods and prefix required 512 distinct subset
evaluations before the exhaustive oracle (shared memoization).
This is an evaluation count, not a measured speedup.

| Objective | Prefix development | Objective-specific greedy development | Prefix additional | Objective-specific greedy additional |
| --- | ---: | ---: | ---: | ---: |
| Edges | 10/12 | 12/12 | 8/9 | 9/9 |
| Paths | 11/12 | 12/12 | 8/9 | 9/9 |
| Entrances | 12/12 | 12/12 | 8/9 | 9/9 |

Entries count equality with the oracle's **primary objective value**, not
equal cost, identical subset, or proof of greedy optimality generally.
Four scenarios cannot fit any path (three CLRS topological cases and one
FLT case), retained as explicit zero-coverage controls. Zeta23 retrieval
is DEGRADED, so all its comparisons concern only witnessed candidates.
Other six graph and source results FOUND.

At CLRS Union-Find's 3843-byte budget, maximizing edges gives four
distinct edges with one path, while maximizing paths gives three paths.
At Fixpoint's 6082-byte budget, path-specific greedy keeps ten paths,
versus eight from prefix. The methods solve different questions. Neither
edge count nor entrance count measures semantic relevance.

## Methodological transfer from Observatory

- [C12](https://github.com/TeaShaman-cyber/theseus-public-observatory/issues/80):
  separate estimator and preprocessing effects; failed predictions remain evidence.
- [C14](https://github.com/TeaShaman-cyber/theseus-public-observatory/issues/84):
  qualify a method against fixed controls, not just the development case.
- [C15](https://github.com/TeaShaman-cyber/theseus-public-observatory/issues/91):
  global error can hide local errors; report the different objectives separately.

No numerical estimator is transplanted from physical time series into
graph search. Bayesian updating is a possible later method only for
explicit hypotheses with defensible observation models and calibration;
a graph count is not a posterior probability.

Next: expose explicit objective-specific whole-path selection in the
helper after specification and QA, keeping exact small-set enumeration
as a reference and never silently replacing one objective by another.
Semantic relevance and actual model-token/accuracy evaluation remain
unqualified. No new service, paid model, or authority change.
