# Data generations, not server deployments (#341)

Status: local seam verified; external delivery and protected activation not yet qualified.

## Observed failure

The real ChatGPT MCP searched 46 corpora while canonical main contained 48.
Lentil and Veil were accepted and verified through native queries but their MCP
calls failed. The preview stages catalog and graph bytes inside the deployment.
The current reader binds that catalog when the process starts.

## Invariant and migration

One request uses one validated catalog and its graph manifest. Graph objects
are immutable and addressed by their uncompressed SHA-256; a graph must match
the selected artifact identity, split projection pin, size and digest.
Turso and Kusto retain their existing query responsibilities. No caller chooses
a storage path or supplies credentials. The Git catalog and accepted immutable
artifacts retain their authority. Graph serving objects remain disposable
derivatives. No Lean compilation or full-corpus normalization in a request.

1. Extract the graph metadata/byte-delivery seam without changing the existing
   packaged runtime. The local adapter remains supported. Construct federation
   from a complete validated generation before executing a query.
2. Qualify external read-only delivery using existing infrastructure. Preferred
   candidate: a single versioned serving-generation document derived from the
   canonical catalog, referencing immutable content-addressed graph objects.
   Publish graph objects before the Git change exposing their generation.
   The generation document must match the accepted catalog in CI. Existing
   immutable accepted releases cannot be edited; qualify separately stored
   serving derivatives and retention before publishing any. Compare actual
   request latency, storage and operational limits before choosing the transport.
3. Bind a generation at the tool-call boundary, with a measured bounded refresh
   interval; no refresh between discovery and context within the same request.
   A failed or invalid refresh must not silently report the old catalog as
   current. Preserve structured unavailable/integrity errors and generation
   digest. Keep initialization and tool discovery independent of data availability.
4. Verify a protected candidate against old and new exact corpus witnesses,
   cold/warm latency, incomplete generation, corruption, missing blob, timeout,
   restart and concurrent transition. Only then consider separately authorized
   live activation. The final gate is two real ChatGPT MCP observations across
   a data-only change with identical server revision, URL and authorization.

The first offline experiment uses the existing HTTP MCP app and actual SQLite
retrieval over synthetic corpus projections with a local data-plane adapter.
It moves from one to two accepted entries without changing the HTTP entrypoint.
Separate graph tests cover overlapping snapshots, a changed manifest,
incomplete roster, corrupted bytes and unavailable blob delivery. These are
not measurements of a deployed refresh mechanism or proof of live availability.
