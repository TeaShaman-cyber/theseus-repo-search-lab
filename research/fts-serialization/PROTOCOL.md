# #278 #425 posting serialization
Use existing accepted full + split pairs, exact full logical preflight,
same canonical ordered postings digest in every hashing mode. Compare
current batch256, batch1024/4096, SQLite json_array per row with Python
bounded join, ordered cursor drain, unordered drain. Drains count only,
not verification candidates. Differences are approximate costs, not
additive attribution due to query plans/cache interaction. One pinned
CPU, one warmup each, four random/reverse paired samples small and two
large. Three byte equality controls incl Unicode, control chars, NULL,
integer bounds, empty and batch boundaries. No new dependency, no
accepted DB writes; file SHA before/after. Research only; keep all
existing integrity checks, no full recovery claim. Freeze before timing.
