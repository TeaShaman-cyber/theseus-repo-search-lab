# Offline Poincare lexical pilot recovery (#341)

The immutable accepted release is the authority, not Layerbase or an
intermediate SQLite copy. The historical pilot layout can be reconstructed
from that release alone, without a Lean build, network calls, or provider
credentials. This is an experiment-specific recovery tool, not a general
migration engine or a production split projection.

## Reproduce

From the repository root, obtain the two relevant identities:

- Immutable release tag: `accepted-artifact/poincare-proof-endpoints/18cfe03363dbed559`
- Asset: `poincare-proof-endpoints-accepted.tar.gz`
- Archive SHA256: `bf806a3d91e773016101a4a1c91628e719548057f01aef6085b7ab754cf83bfd`

Use the existing governed GitHub route to download that exact asset into an
operator-selected, private scratch directory (reserve at least 700 MiB). The
input must be a regular file, not a symlink, with the exact asset name above.
The fixed output pilot.sqlite must not exist, including as a dangling symlink.
The CLI accepts no path arguments; it operates only in its working directory.
Python 3.11 or later is required; the example uses Python 3.12.

```sh
repo="$PWD"
cd /path/to/owned/private/scratch
PYTHONPATH="$repo/src:$repo" python3.12 -B "$repo/scripts/rebuild_poincare_pilot.py"
```

The script verifies the complete archive digest, streams only the required
members, and reconstructs the original logical rowid order (every fourth
source in archive order first, then the remaining sources in archive order).
It uses the existing v1 lexical schema and one FTS5 index. It restores the
pilot-specific metadata and node dictionary, checks counts and all nine
historical row digests, performs FTS external-content integrity and SQLite
quick checks, then publishes the local candidate without overwriting a file.

The expected receipt is LOCAL_PILOT_REPLAY_PASS: 84754 sources, 112 nodes,
125478405 text characters, nine matched historical ranges, and
release_authority NONE. No production split projection pin is asserted.
The 2026-12-05 all-row independent Layerbase witness is
[issue evidence](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/341#issuecomment-7444150116).
The original [Turso FTS controls](https://github.com/TeaShaman-cyber/theseus-repo-search-lab/issues/341#issuecomment-7443602597)
provide the independent ordered-result and BM25 comparison.

Full local replay measured 12.44 seconds, peak RSS 26952 KiB, output about
248 MiB; all nine historical range digests matched, all four FTS controls
matched (0/20/20/0 hits, exact ordered IDs and BM25). Timing is a single
workbench observation, not a performance guarantee.

No database is contacted or modified. This reconstruction establishes
logical historical pilot replay, not byte-for-byte SQLite equivalence,
current remote state, native migration acceptance, or failover authority.
Retire the reproducible local output after retaining the verification receipt.
