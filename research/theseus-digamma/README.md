# Theseus Digamma corpus (#37)

Canonical source: [Math Research Lab](https://github.com/TeaShaman-cyber/theseus-math-research-lab)
at 038d0d12d969a41991262ecdb1bf65972884494c, subdirectory
lean-calculator/probes/digamma. The original two H50 probes were moved
byte-identically into a Lake package. Source licensing PR #223 in the
math lab is merged; Apache-2.0 applies only to original package material,
with the original NOTICE retained in the source and immutable release.
The separately published manuscript remains CC BY 4.0
(doi:10.5281/zenodo.24689436). Imported dependencies retain their licenses.

Lean 4.33.0-rc2 and the Zeta23 revision
fbdc36bbf17d20af3fd0447c6d1a8a02773c9844 are pinned in the source
package with the inherited Mathlib lock. Native hosted producer
46820880391 succeeded, followed by canonical independent source-free
consumer 46821559524. The exact graph contains 234 declarations, 520
typed internal edges, 260 source chunks and two modules, with no excluded
raw nodes. All 214 explicitly axiom-checked declaration names are
present and have independent exact source search hits. The accompanying
axiom inventory records the observed hosted build reports (only propext,
Classical.choice, Quot.sound). This is not a new scientific acceptance
receipt, certification of novelty, or claim about the Riemann hypothesis.

The separate accepted Zeta23 corpus is not duplicated; this graph is
internal-only. No cross-artifact edges are inferred from names. Use:

```sh
repo-search query search lean:H50.symmetric_digamma_H50_of_nonnegative_mu_zero --source theseus-digamma --mode evidence --limit 1
repo-search query context theseus-digamma lean:H50Remainder.digamma_sharp_threshold --depth 1
repo-search query context theseus-digamma lean:H50Remainder.symmetric_strictConvex_iff --depth 1
```

All three planned value dependencies are verified in the graph and live
coverage receipt. The immutable accepted artifact and all four release
assets (including LICENSE and NOTICE) were verified. Corpus class is
PARTIAL_PROOF_CORPUS / NOT_PROOF_EVIDENCE: retrieval is not mathematical
acceptance authority. Historical scientific receipts remain in the
math lab at their original revisions.
