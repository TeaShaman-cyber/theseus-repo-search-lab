# Third-party material and corpus licensing

## Scope

The root [Apache-2.0 license](LICENSE) applies to original project-owned
Repo Search software and documentation, to the extent that the contributors
have the rights to license them. It does not replace third-party copyright,
license, attribution or NOTICE requirements. No rights in external mathematics
sources, dependencies, datasets or upstream-derived material are granted by
the root license beyond those available under their applicable terms.

## Source and artifact boundary

The [accepted catalog](producer/accepted-corpora.json) identifies the exact
source descriptor, artifact identity and immutable release for each accepted
corpus/slice. The descriptors under [producer/sources](producer/sources/)
pin Git commits or archive checksums. For redistribution, consult the license
and notices of the exact source revision and any additional applicable terms
for the material actually included in the artifact. Preserve attribution,
license texts and NOTICE files where required. A search result or generated
index is not a blanket grant of rights to the source material.

Existing collected license texts and notices under
[producer/licenses](producer/licenses/) remain unchanged. Absence of a local
license copy in the table is not an assertion that the source has no license,
nor that unrestricted redistribution is permitted. The table is a provenance
index, not a new legal audit or a change to existing corpus acceptance.
Where redistribution rights are unclear, do not infer them from public access.

## Included third-party test fixtures

- [LeanDepViz streaming fixture](tests/fixtures/leandepviz-streaming/README.md):
  exact upstream source from cameronfreer/LeanDepViz at the recorded commit,
  under the [retained MIT license](tests/fixtures/leandepviz-streaming/LICENSE).
- [MartonSourcePinned.lean](tests/fixtures/lean_axioms/MartonSourcePinned.lean):
  copyright (c) 2026 Thomas Browning; original Apache-2.0 header retained.
  Exact upstream [source and provenance](qa/evidence/marton-theorem-1-2-v0/provenance.json)
  are recorded. The [Apache-2.0 text](LICENSE) also supplies the license text
  referenced by that header. This is not a transfer of upstream copyright.

Other third-party excerpts and dependencies remain subject to their own terms.

## Corpus provenance index

Snapshot of the accepted catalog on 2026-12-11, at base revision
`a5c84bf5f42bc6e7f5a0c821693e6191f5ce2846`. The catalog and descriptors,
rather than this snapshot, govern future changes in corpus selection.

| Corpus / exact source descriptor | Upstream source | Collected license / notice |
| --- | --- | --- |
| [annals-challenge-full](producer/sources/annals-challenge-full.json) | [ImperialCollegeLondon/AnnalsChallenge @ `e32eb1411db0`](https://github.com/ImperialCollegeLondon/AnnalsChallenge/tree/e32eb1411db0d700ca874dd695aea92f78699db8) | See pinned source |
| [annals-challenge-marton](producer/sources/annals-challenge-marton.json) | [ImperialCollegeLondon/AnnalsChallenge @ `e32eb1411db0`](https://github.com/ImperialCollegeLondon/AnnalsChallenge/tree/e32eb1411db0d700ca874dd695aea92f78699db8) | See pinned source |
| [anthropic-3sum-apsp](producer/sources/anthropic-3sum-apsp.json) | [anthropics/formal-math @ `e1a4e6508154`](https://github.com/anthropics/formal-math/tree/e1a4e6508154ea59f030480661590a9fe3018011) | See pinned source |
| [anthropic-eth](producer/sources/anthropic-eth.json) | [anthropics/formal-math @ `16a5ce41304f`](https://github.com/anthropics/formal-math/tree/16a5ce41304fcdaea4e0be7c132e1c361dc26da5) | See pinned source |
| [anthropic-fermats-last-theorem](producer/sources/anthropic-fermats-last-theorem.json) | [anthropics/fermats-last-theorem @ `6e837e753555`](https://github.com/anthropics/fermats-last-theorem/tree/6e837e75355538c7f80bab5b956861e86c4eacc2) | See pinned source |
| [anthropic-vp-vnp](producer/sources/anthropic-vp-vnp.json) | [anthropics/formal-math @ `918c8e2778ae`](https://github.com/anthropics/formal-math/tree/918c8e2778aee18b0283dc5a33ed39ab3cd63a96) | See pinned source |
| [bignum-memory](producer/sources/bignum-memory.json) | [cslib-community/bignum @ `1b3952cba643`](https://github.com/cslib-community/bignum/tree/1b3952cba6438a6a03da02ff207deb6c93e7d4eb) | [bignum-memory-Apache-2.0.txt](producer/licenses/bignum-memory-Apache-2.0.txt) |
| [clrs-lean](producer/sources/clrs-lean.json) | [TankTechnology/CLRS-Lean @ `9352a92ba9b1`](https://github.com/TankTechnology/CLRS-Lean/tree/9352a92ba9b1d44ad1349f9e57ac31c858ec81b8) | See pinned source |
| [decreasing-diagrams-complete](producer/sources/decreasing-diagrams-complete.json) | [Pinned archive](https://zenodo.org/records/23160921/files/decreasing-diagrams-lean.zip?download=1) | See pinned source |
| [exchangeability-martingale](producer/sources/exchangeability-martingale.json) | [cameronfreer/exchangeability @ `e0532e59ceff`](https://github.com/cameronfreer/exchangeability/tree/e0532e59ceff23edab44dda9ab0655debbc9cc22) | [exchangeability-martingale-Apache-2.0.txt](producer/licenses/exchangeability-martingale-Apache-2.0.txt) |
| [fixing-the-fixpoint](producer/sources/fixing-the-fixpoint.json) | [Arcadia-Y/fixing-the-fixpoint @ `1375dbbb1660`](https://github.com/Arcadia-Y/fixing-the-fixpoint/tree/1375dbbb16607aaa3b4ae6fdf831b423d3e62902) | See pinned source |
| [formal-conjectures-bsd](producer/sources/formal-conjectures-bsd.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-navier-stokes](producer/sources/formal-conjectures-navier-stokes.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-p-vs-np](producer/sources/formal-conjectures-p-vs-np.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-poincare-statement](producer/sources/formal-conjectures-poincare-statement.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-rh-equivalents](producer/sources/formal-conjectures-rh-equivalents.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-riemann](producer/sources/formal-conjectures-riemann.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-zeta-moments](producer/sources/formal-conjectures-zeta-moments.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [formal-conjectures-zeta-zeros](producer/sources/formal-conjectures-zeta-zeros.json) | [google-deepmind/formal-conjectures @ `ea8e3e198ded`](https://github.com/google-deepmind/formal-conjectures/tree/ea8e3e198ded6fc73efb7f5653b74b28ac4ae1a8) | See pinned source |
| [imperial-flt-partial](producer/sources/imperial-flt-partial.json) | [ImperialCollegeLondon/FLT @ `019805815d7d`](https://github.com/ImperialCollegeLondon/FLT/tree/019805815d7da565ed1e9f427b6fbd0cbc9d00d3) | See pinned source |
| [leanprover-community-con-nf](producer/sources/leanprover-community-con-nf.json) | [leanprover-community/con-nf @ `55b939a3acf9`](https://github.com/leanprover-community/con-nf/tree/55b939a3acf947793e252ff330800bfe968cc172) | See pinned source |
| [leanprover-community-flt-regular](producer/sources/leanprover-community-flt-regular.json) | [leanprover-community/flt-regular @ `faae830a27a7`](https://github.com/leanprover-community/flt-regular/tree/faae830a27a7b39748b61487a9f2aa81a6d14450) | See pinned source |
| [leanprover-community-riemann-readable](producer/sources/leanprover-community-riemann-readable.json) | [leanprover-community/riemann-hypothesis @ `3b68810902c2`](https://github.com/leanprover-community/riemann-hypothesis/tree/3b68810902c2ca244fe047c43032cd110e64d41f) | See pinned source |
| [lentil](producer/sources/lentil.json) | [verse-lab/Lentil @ `8626b0e698f2`](https://github.com/verse-lab/Lentil/tree/8626b0e698f278710d6fdccb42282284381a78d9) | [lentil-Apache-2.0.txt](producer/licenses/lentil-Apache-2.0.txt) |
| [lnsym-memory](producer/sources/lnsym-memory.json) | [leanprover/LNSym @ `9dbef107d4ff`](https://github.com/leanprover/LNSym/tree/9dbef107d4ffc5d1e9b0816c5b3f70d97c4de57e) | [lnsym-memory-Apache-2.0.txt](producer/licenses/lnsym-memory-Apache-2.0.txt) |
| [mathlib-analysis](producer/sources/mathlib-analysis.json) | [leanprover-community/mathlib4 @ `d13f23b723b8`](https://github.com/leanprover-community/mathlib4/tree/d13f23b723b8a846827a245b89c10fc7d3f11612) | [mathlib-analysis-Apache-2.0.txt](producer/licenses/mathlib-analysis-Apache-2.0.txt) |
| [mathlib-foundations](producer/sources/mathlib-foundations.json) | [leanprover-community/mathlib4 @ `d13f23b723b8`](https://github.com/leanprover-community/mathlib4/tree/d13f23b723b8a846827a245b89c10fc7d3f11612) | [mathlib-foundations-Apache-2.0.txt](producer/licenses/mathlib-foundations-Apache-2.0.txt) |
| [mathlib-order](producer/sources/mathlib-order.json) | [leanprover-community/mathlib4 @ `d13f23b723b8`](https://github.com/leanprover-community/mathlib4/tree/d13f23b723b8a846827a245b89c10fc7d3f11612) | See pinned source |
| [nikolaou-proof-space](producer/sources/nikolaou-proof-space.json) | [nnikolaou/Proof-space-similarity @ `c8c2fcf8df47`](https://github.com/nnikolaou/Proof-space-similarity/tree/c8c2fcf8df475c804a4940b0325832962e6f2737) | [nikolaou-proof-space-MIT.txt](producer/licenses/nikolaou-proof-space-MIT.txt) |
| [openai-cdc-lean](producer/sources/openai-cdc-lean.json) | [openai/cdc-lean @ `577e9d9ea326`](https://github.com/openai/cdc-lean/tree/577e9d9ea326d520f80672ee69b830bf1d513df5) | See pinned source |
| [openai-edit-distance](producer/sources/openai-edit-distance.json) | [openai/math @ `3344da59991e`](https://github.com/openai/math/tree/3344da59991ed94f9ba711217b29c1d760badfa6) | See pinned source |
| [openai-euler](producer/sources/openai-euler.json) | [openai/NavierStokesAndEuler @ `f9e8bc5b38b6`](https://github.com/openai/NavierStokesAndEuler/tree/f9e8bc5b38b6e212696e8a30e3e91517af887bbd) | See pinned source |
| [openai-long-gaps](producer/sources/openai-long-gaps.json) | [openai/LongGapsBetweenPrimes @ `03a1190d0bc5`](https://github.com/openai/LongGapsBetweenPrimes/tree/03a1190d0bc5502d9f54eeb60ad3e45e22b0df0b) | See pinned source |
| [openai-matrix-exponent](producer/sources/openai-matrix-exponent.json) | [openai/math @ `3344da59991e`](https://github.com/openai/math/tree/3344da59991ed94f9ba711217b29c1d760badfa6) | See pinned source |
| [openai-navier-stokes](producer/sources/openai-navier-stokes.json) | [openai/NavierStokesAndEuler @ `f9e8bc5b38b6`](https://github.com/openai/NavierStokesAndEuler/tree/f9e8bc5b38b6e212696e8a30e3e91517af887bbd) | See pinned source |
| [openai-prime-gaps-186](producer/sources/openai-prime-gaps-186.json) | [openai/PrimeGaps186 @ `61340d0b7416`](https://github.com/openai/PrimeGaps186/tree/61340d0b74163003b32756bb16e91d9209a5e330) | See pinned source |
| [openai-ten-proofs-compactness-degeneracy](producer/sources/openai-ten-proofs-compactness-degeneracy.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-connes-rigidity](producer/sources/openai-ten-proofs-connes-rigidity.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-ehrhart](producer/sources/openai-ten-proofs-ehrhart.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-gap-cvp](producer/sources/openai-ten-proofs-gap-cvp.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-metric-codes](producer/sources/openai-ten-proofs-metric-codes.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-multicolor](producer/sources/openai-ten-proofs-multicolor.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-non-sofic](producer/sources/openai-ten-proofs-non-sofic.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-permanent](producer/sources/openai-ten-proofs-permanent.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-quantum-repetition](producer/sources/openai-ten-proofs-quantum-repetition.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [openai-ten-proofs-sphere-packing](producer/sources/openai-ten-proofs-sphere-packing.json) | [openai/ten-proofs @ `94bc0feb6a9f`](https://github.com/openai/ten-proofs/tree/94bc0feb6a9ff12c7d31d6de640a725c9d43d2b6) | See pinned source |
| [poincare-proof-endpoints](producer/sources/poincare-proof-endpoints.json) | [frenzymath/PoincareConjecture @ `62db01af9388`](https://github.com/frenzymath/PoincareConjecture/tree/62db01af9388dc1d9b56b66d6674f4c09b2318a2) | See pinned source |
| [provenance-lean](producer/sources/provenance-lean.json) | [PierreSenellart/provenance-lean @ `e129074e768f`](https://github.com/PierreSenellart/provenance-lean/tree/e129074e768f217dda611fda43fb47741d868af1) | See pinned source |
| [radix-memory](producer/sources/radix-memory.json) | [Provenance-Works/Radix @ `9919d308324e`](https://github.com/Provenance-Works/Radix/tree/9919d308324e7c4f895f6b3ffbe1f02b36397745) | [radix-memory-Apache-2.0.txt](producer/licenses/radix-memory-Apache-2.0.txt), [radix-memory-NOTICE.txt](producer/licenses/radix-memory-NOTICE.txt) |
| [sphere-eversion-main](producer/sources/sphere-eversion-main.json) | [leanprover-community/sphere-eversion @ `33ab3d626854`](https://github.com/leanprover-community/sphere-eversion/tree/33ab3d626854a0f0f04ed5772e3102d652e96475) | See pinned source |
| [statlean-conformal](producer/sources/statlean-conformal.json) | [StatLean/Stat-Lean @ `b972a0814e30`](https://github.com/StatLean/Stat-Lean/tree/b972a0814e305fc132179660e3b2f9f1bfaf5b92) | [statlean-conformal-Apache-2.0.txt](producer/licenses/statlean-conformal-Apache-2.0.txt) |
| [statlean-mixing](producer/sources/statlean-mixing.json) | [StatLean/Stat-Lean @ `b972a0814e30`](https://github.com/StatLean/Stat-Lean/tree/b972a0814e305fc132179660e3b2f9f1bfaf5b92) | [statlean-mixing-Apache-2.0.txt](producer/licenses/statlean-mixing-Apache-2.0.txt) |
| [teorth-pfr](producer/sources/teorth-pfr.json) | [teorth/pfr @ `e41b48166c47`](https://github.com/teorth/pfr/tree/e41b48166c47ec1bbd9af95cb500a8f69b7bd7a8) | See pinned source |
| [theseus-digamma](producer/sources/theseus-digamma.json) | [TeaShaman-cyber/theseus-math-research-lab @ `038d0d12d969`](https://github.com/TeaShaman-cyber/theseus-math-research-lab/tree/038d0d12d969a41991262ecdb1bf65972884494c) | [theseus-digamma-Apache-2.0.txt](producer/licenses/theseus-digamma-Apache-2.0.txt), [theseus-digamma-NOTICE.txt](producer/licenses/theseus-digamma-NOTICE.txt) |
| [veil](producer/sources/veil.json) | [verse-lab/veil @ `b1128cc5e0df`](https://github.com/verse-lab/veil/tree/b1128cc5e0df337443b268e3c78dd2aaabf2706e) | See pinned source |
| [zeta23](producer/sources/zeta23.json) | [anthropics/formal-math @ `fbdc36bbf17d`](https://github.com/anthropics/formal-math/tree/fbdc36bbf17d20af3fd0447c6d1a8a02773c9844) | See pinned source |
