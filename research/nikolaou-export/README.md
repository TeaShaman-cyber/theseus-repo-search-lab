# Nikolaou released-export SQL replay (#263)

Research-only analytical bridge, not an accepted Repo Search corpus, new
evidence grade or proof certificate. Original source and CC BY 4.0 export:
Nikolaos Nikolaou, *How Far Apart Are Two Proofs?*, arXiv:2611.31811,
[nnikolaou/Proof-space-similarity](https://github.com/nnikolaou/Proof-space-similarity)
at c8c2fcf8df475c804a4940b0325832962e6f2737.

Unlike the typed, bounded Repo Search serving graph, the author's exporter
seeds traversal from locally normalized proof terms and combines type, value,
inductive/constructor/recursor references. Edges here are dependent to
dependency, untyped. Their semantics must not be relabeled as elaborated
value dependencies. No cross-version identity bridge is assumed.

Use the exact original public export (SHA-256 pinned in replay.py), native
DuckDB 1.5.5 or compatible CLI, and Python stdlib:

```sh
python3 -B research/nikolaou-export/replay.py /path/to/Proof-space-similarity/export/proofs.json
python3 -B -O -m unittest discover -s tests -p test_nikolaou_sql_research.py
```

Flatten numeric edge occurrences, proof seeds resolved by exact names and
declared nonempty closures into temporary CSV relations. The SQL uses one
thread and a 256 MB engine memory budget, recursive UNION (not UNION ALL),
both EXCEPT directions and exact pair intersection/union counts. Repeated
edge occurrences are counted separately from distinct directed edges.
The proof-by-node relation and all CSV files are disposable; nothing is
published to cloud stores or the accepted catalog. The initial nested JSON
UNNEST experiment on a shared 4 GiB VM exited 137; the bounded flat projection
succeeds without that materialization.

Observed receipt: 19,291 nodes, 446,780 edge entries, 322,005 distinct edges,
132,869 proof/closure memberships; 22/22 closures exactly match in both
directions, 231/231 pair intersection and union counts agree (including alpha
variants). Replayed with optimized Python, exact receipt equality.
Tests include cycles, edge multiplicity, invalid indices and same-size wrong
closure. SQL tests require the local DuckDB CLI; if absent they are skipped,
not a verified SQL result. No fresh Lean extraction is established by this
replay, and no new H2/H3 confirmatory experiment is run.

## Fresh-export H1 result

The project-owned fork independently rebuilt the unchanged original Lean
sources and extracted a new JSON in
[run 46814682538](https://github.com/TeaShaman-cyber/Proof-space-similarity/actions/runs/46814682538)
at 31e22a6bf9bc01205c44c473639eb0a965b0dd84 (fork PR #1). Both jobs
succeeded. The downloaded archive SHA-256 was independently verified; local
recomparison is byte-identical to the hosted comparison receipt. The fresh
export itself is byte-identical to the original released JSON, so there is no
need to retain a second raw data copy in Git. The original source/data are
the durable content authority. The four small observed environment/comparison
files and their binding receipt are retained under h1-receipt/. The Lake
manifest is the actual resolved environment of this fresh run, not an
author-supplied original lock; no original full-transitive-lock equality claim.
H1 fresh extraction and analytical replay are verified for this exact input.
Furstenberg's truncation is preserved; no H2/H3 or mathematical independence
claim.
