# Local SQLite fleet pilot (#465)

Research-only preparation of disposable, inactive search projections for the
existing GCE e2-micro. No catalog, graph, reader, permission or deployment
changes. The 13 already-prepared exact accepted splits were verified in issue
#465 comment 7662186616. The PR workflow prepares the remaining 43 on standard
GitHub-hosted runners, no Lean builds, no cloud credentials, one-day artifact
retention. Each indexed copy must retain the accepted logical search fingerprint
and pass eight baseline parity controls. Extra physical indexes are not an
accepted canonical split schema; the original accepted artifacts remain the
recovery authority. The GCE experiment must independently check file hashes,
current catalog and generation pins, and compare the entire federated result.
This branch is experimental and must not be merged as a production route.
