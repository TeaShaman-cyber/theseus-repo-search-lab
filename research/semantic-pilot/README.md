# Matched-pool semantic retrieval, pilot 001 (#303)

Research only. The panel was frozen at 9cd403ae4e2365ecc2aa09c384d2e6fccf9c3498 before inference. Four complete selected modules contain 240 source rows; this is not a full-catalog or independent relevance benchmark. Exact known witnesses are checked against the existing source-bound lexical API and accepted split receipts before encoding; projection identity and source rows are rechecked afterwards. The gold labels identify one known witness per task, not all relevant results. All rows (including unbound lexical rows) are retained.

## Reproduce

Use the existing pinned offline CPU runtime from Session Search #405/#412. The public model is deepvk/USER2-small at revision 23f65b34cf7632032061f5cc66c14714e6d4cee4. Obtain session_search/local_user2.py from TeaShaman-cyber/theseus-session-search-lab at 8f5c405f28e9a166f42e854f42436368a7de2528 in a separate scratch directory. Adapter SHA256: 605ba0f9310ef24c412019fb6ac527eca592fbe64bf3bbe613f77cda7524c0d0. Its own checks pin the five public model files and runtime versions. See that repository's docs/local-semantic-cli.md for environment setup. Do not copy private Session Search data.

From this repository root, with the verified accepted split cache present, set ADAPTER_DIR and MODEL_DIR to the existing adapter and public model directories, and PYTHON to the pinned CPU environment interpreter.

    PYTHONPATH=src:. "$PYTHON" -B -m unittest discover -s research/semantic-pilot -p 'test_*.py'
    PYTHONPATH="src:.:$ADAPTER_DIR" "$PYTHON" -B research/semantic-pilot/pilot.py --model "$MODEL_DIR" --receipt /tmp/rs303-replay.json

The receipt stores public source IDs/hashes and ranking identities, not raw vectors or private history. Timing and numeric precision may vary; compare identity, known-witness ranks and score tolerance, not whole receipt bytes. Native-style closed-pool FTS5 includes path, hint and text, deliberately giving the same representation to lexical and dense arms; production FTS uses hint and text and an exact identifier fast path. No production parity is claimed. Exact identifier lookup is separately checked during gold binding.

## Observations

13 English known-witness tasks, hit@5/hit@10/MRR@10: strict 0/0/0, discovery 5/5/0.346154, dense 3/7/0.266758, fixed RRF 6/7/0.358333. Dense helps length, claim and minimum at top10 but loses triangle; RRF loses length at top10. Two Russian diagnostics: discovery 0/2 and dense/RRF 1/2 at top5. Exact identifier control resolves through the ordinary existing exact path; embedding and token matching are not substitutes. The impossible sentinel returns 0 lexical hits, 10 dense and hybrid candidates with top cosine 0.747. No abstention threshold is qualified. Many positive queries also fail. Known-witness retrieval metrics cannot adjudicate all off-target results.

240 vectors, 368640 bytes, 36 chunks truncated at 512 model tokens. Model load 8.446 s, encoding 43.706 s, peak RSS 605912 KiB. Median local lexical 0.3255 ms; query encoding plus dense/RRF ranking 20.542 ms; no network or full-catalog timing implied. Independent rank audit of saved top-10 IDs and content digests matched all reported hit counts/MRR. Source capture unchanged. No new cloud resources, inference API or MCP changes.

Disposition: informative pilot, no model selection. Keep the current exact/lexical route. Next compare a pinned lightweight English encoder and statement-oriented representation against the same panel, then freeze independent tasks and a wider pool before claiming general benefit. A multilingual diagnostic is not evidence that mandatory translation is needed. No generated informalization, proof certification or graph-equivalence assertion. Graph-assisted reranking and grouping remain separate ablations.
