# Nikolaou typed retrieval corpus (#37, #263)

Original work: Nikolaos Nikolaou, *How Far Apart Are Two Proofs?*,
[nnikolaou/Proof-space-similarity](https://github.com/nnikolaou/Proof-space-similarity)
at c8c2fcf8df475c804a4940b0325832962e6f2737. Source MIT; original copyright and
license retained in producer/licenses and the immutable release. The separate
original H1 data are CC BY 4.0 and are not relabeled as typed dependencies.

Exact graph roots: ProofDist.Primes, ProofDist.Sqrt2 and ProofDist.Gauss.
All six tracked Lean files scanned, four paths with source chunks.
The standard Repo Search artifact contains 35 internal declarations and 37
typed internal edges, including all 22 named proofs. It deliberately does not
include the original combined, locally normalized, transitive H1 graph of
19,291 names. Absence of an imported Mathlib node here does not establish
independence from that node. No H2/H3 or proof certification.

The original source has no tracked Lake lock. The corpus-specific native
worker compares the newly resolved manifest to the independently observed
H1 lock in producer/locks/nikolaou-proof-space.json and verifies actual package
revisions and compiler identity. It checks all 22 exact names before uploading
the checkpoint. Source code is not modified. Hosted producer 46817372514,
canonical independent acceptance 46818257274. The accepted immutable release
contains the original MIT notice, package and receipt.

37-live-identity.json records all 22 live exact declaration/source bindings
against the candidate 45-corpus catalog; reproduce with the accepted CLI:

```sh
repo-search query search "lean:PD.Primes.E'" --source nikolaou-proof-space --mode evidence --limit 1
repo-search query context nikolaou-proof-space "lean:PD.Primes.E'" --depth 1
repo-search query graph-search "lean:PD.Sqrt2.P'" --source nikolaou-proof-space --mode evidence --depth 1
```

All names in producer/pilots/nikolaou-proof-space-required-declarations.json
can be queried the same way. Coverage receipt binds three local elaborated
value dependencies to their exact source and live graph/context. The separate
H1 research results remain in issue #263.
