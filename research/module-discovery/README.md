# Module metadata discovery (#265)

Research-only pilot, not installed query CLI. The existing FTS indexes declaration
hints and text, not module names; unicode61 does not segment camelCase. A lexical
miss or unbound text hit can therefore conceal useful exact graph nodes. This
pilot reads already present, verified split projections, matches contiguous
normalized identifier tokens in module names, and optionally filters actual
declaration names by an explicit phrase. It returns metadata candidates grouped
by module, with exact IDs, source path (possibly null), identity pins and omitted
counts. Results are ordered by exact module/ID, not semantic relevance. No
source/edge evidence is fabricated; retrieve it through the ordinary query
interface. No graph edges, aliases, embeddings, provider calls or index changes
are introduced by the metadata matcher.

From the repository root, using the existing governed cache:

```sh
PYTHONPATH=.:src python3 research/module-discovery/module_discovery.py editDistance --source openai-edit-distance --name triangle
PYTHONPATH=.:src python3 research/module-discovery/module_discovery.py resourceAnalysis --source fixing-the-fixpoint
PYTHONPATH=.:src python3 research/module-discovery/replay.py
PYTHONPATH=.:src python3 -m unittest discover -s tests -p test_module_discovery_research.py
```

Both scripts honor REPO_SEARCH_GRAPH_CACHE (the normal default is
~/.cache/theseus-repo-search). The cache must contain one existing split projection for the selected corpus;
the pilot independently verifies its split fingerprint against the current
catalog. Missing/ambiguous cache is UNAVAILABLE; corrupt or mismatched evidence
fails rather than being searched. It does not recover absent caches or contact
cloud providers. The replay additionally calls the installed, configured CLI
once to obtain actual context for the selected EditDistance candidate, checking
catalog, artifact and revision identity and the required graph edge. It requires
the same catalog in that installed CLI. Results can be compared to 265-replay.json
(ignore the stored base revision field).

## Observed comparison

Base 133898e3, 43 accepted corpora, three selected verified local splits (not a
federation test). Existing search_connection, evidence mode, top 5, uses the
same lexical implementation as Turso. Compare original and normalized query
before attributing any gain to metadata. A known exact-name control is included.

| Query | Existing exact graph IDs in top 5 | Module result |
| --- | ---: | --- |
| editDistance | 0 | 2 modules, 49 declarations |
| edit distance | 0 (3 lexical-only hits) | same 2 modules |
| editDistance + explicit triangle filter | 0 (normalized words also 0) | 1 exact candidate, cost_triangle |
| Levenshtein | 0 | UNKNOWN |
| resourceAnalysis (DBSP) | 0 | 3 modules, 56 declarations |
| aggQueryRewriting (Provenance) | 0 | 2 modules, 22 declarations |
| fixed point (DBSP) | 3 | UNKNOWN |
| edit distance (DBSP negative scope) | 0 | UNKNOWN |

The module results for broad queries exceed the output budget: DEGRADED and
explicit omitted counts, not a relevance ranking. The exact metric candidate
context is FOUND, with cost_triangle -> cost_spec in the ordinary graph
response. Direct known name cost_triangle also succeeds. The task-informed
triangle filter is supplied by the experimenter, not inferred by the system.
The two additional module-name controls are held-out identifiers, not independent
agent tasks. No agent success rate, latency or semantic gain is established.

## Next gate

Do not replace FTS or automatically weaken evidence mode. A module orientation
route is a possible complementary discovery operation; evaluation must include
unseen real tasks with known desired evidence, existing strongest direct
retrieval, explicit reformulations and failure/omission accounting. Levenshtein
and fixed-point controls show why token segmentation and metadata alone do not
solve semantic recall. Compare caller-supplied query reformulation, a small
versioned term vocabulary and embeddings on the same held-out panel before
choosing additional machinery. No silent synonym expansion or new service.
