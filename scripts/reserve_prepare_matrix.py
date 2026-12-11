"""Plan the explicitly authorized accepted-corpus migration wave."""
import json
import os
import re
from pathlib import Path

ALREADY_PREPARED = frozenset({
    "openai-euler", "leanprover-community-riemann-readable", "poincare-proof-endpoints",
})


def select_sources(rows: list[dict[str, object]], request: str) -> list[str]:
    sources: set[str] = set()
    for row in rows:
        source, pin = row.get("source_id"), row.get("split_projection_sha256")
        if (not isinstance(source, str) or re.fullmatch(r"[a-z0-9][a-z0-9-]*", source) is None
                or source in sources or not isinstance(pin, str) or re.fullmatch(r"[a-f0-9]{64}", pin) is None):
            raise ValueError("invalid or duplicate accepted split source")
        sources.add(source)
    if request == "remaining":
        selected = sorted(sources - ALREADY_PREPARED)
    elif request in sources:
        selected = [request]
    else:
        raise ValueError("source not accepted")
    if not 1 <= len(selected) <= 256:
        raise ValueError("invalid matrix size")
    return selected


if __name__ == "__main__":
    catalog = json.loads(Path("producer/accepted-corpora.json").read_text())
    selected = select_sources(catalog["corpora"], os.environ["PREPARE_REQUEST"])
    print("sources=" + json.dumps(selected, separators=(",", ":")))
