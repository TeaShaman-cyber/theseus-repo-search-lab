# Task-oriented retrieval comparison (#265)

Research only. The development panel was frozen at 9229660 before the new
comparisons. It contains five known target declarations from the accepted
EditDistance corpus and four other Brain CLI intents without judged gold
evidence. The latter are deliberately not scored as misses or as proof of
corpus absence.

Known target statements were read from openai/math at
3344da59991ed94f9ba711217b29c1d760badfa6 (EditDistance Metric and
EditApproximation Definitions); they cover the unit-cost edit script
definition and triangle, symmetry, zero-iff and length-bound properties.
The reference is mathematical retrieval, not validation of the Go algorithm.

The fixed vocabulary is a deliberately small, manually curated, source-specific
development baseline. It matches complete normalized alias/facet phrases,
requires an explicit corpus, and abstains for unrelated or unsupported queries.
It does not contain theorem IDs, but was selected after examining this corpus.
It is not a general synonym dictionary, an independently trained model, or
an installed query route. Gold-ID lookup is a ceiling, not a practical
query method for unknown declarations.

## Reproduce

From the repository root with the governed query profile, an existing verified
EditDistance split, and the same catalog43 as the panel:

```sh
export PYTHONPATH=.:src:research/module-discovery
python3 research/task-relevance/task_relevance.py
python3 research/task-relevance/live_replay.py --scope scoped
python3 research/task-relevance/live_replay.py --scope federation
python3 -O -m unittest discover -s tests -p test_task_relevance_research.py
```

Compare outputs to 265-replay.json, 265-live-scoped.json and
265-live-federation.json respectively. Local evaluation uses the verified
split fingerprint and existing search_connection. Live evaluation checks
catalog coverage and artifact identity for every returned hit, preserves rank
and source identity, and obtains ordinary live context for the scoped targets.
The live context root text hash must equal the lexical source text hash.
No proof or new graph edge is inferred. No credential, provider, schema or
production retrieval change is required.

## Observations

Same catalog, top 5, five known development witnesses. A hit requires the
expected declaration identity and source row/path/text. Unjudged tasks are
excluded from the denominator.

| Method | Hit@5 | MRR@5 |
|---|---:|---:|
| Original evidence | 0/5 | 0 |
| Normalized evidence | 0/5 | 0 |
| Original discovery | 2/5 | 0.3 |
| Normalized discovery | 1/5 | 0.2 |
| Natural reformulation evidence | 0/5 | 0 |
| Natural reformulation discovery | 3/5 | 0.333333 |
| Controlled vocabulary, scoped evidence | 5/5 | 0.9 |
| Known ID ceiling | 5/5 | 1 |

All five controlled vocabulary results were reproduced through the installed
Turso route scoped to EditDistance (ranks 2,1,1,1,1) and the existing
DuckDB-backed context route (all FOUND, no omitted chunks). In contrast,
the same rewritten queries across all 43 available corpora find only two
expected witnesses in top5 (ranks 3,4; other three absent from top5). All five
federated queries returned FOUND: status alone is not relevance.

This isolates an observed interaction between source selection and wording:
even useful terminology is insufficient when competing corpora occupy the
result slots. It does not establish that an automatic router can select
the known source, that other hits are all irrelevant, or that the vocabulary
generalizes. The prior module pilot provides complementary routing hints but
declared roots are incomplete. A future holdout should freeze gold labels
and evaluate automatic source routing without feeding it the answer. Compare
against the strongest direct discovery/reformulation baseline; evaluate
embeddings only with a pinned model, same tasks, scope and evidence budget.
No neural embedding experiment was run here.

The local and both live receipts were replayed with exact output equality;
the live runs used optimized Python with explicit checks still active.
