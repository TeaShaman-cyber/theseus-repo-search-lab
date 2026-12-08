"""Diagnostic-only streaming serialization for the pinned LeanDepViz extractor."""
from __future__ import annotations

import hashlib
import sys

from scripts.diagnose_leandepviz_stack import PIN, instrument


def replace_serializer(text: str) -> str:
    start = text.index("private def graphToJson (g : Graph) : String :=")
    end = text.index("\nstructure Options where", start)
    original = text[start:end]
    # Reuse the exact existing per-row field mappings, not an independent schema.
    node_start = original.index("    { name := nodeShortName n.name")
    node_end = original.index(" : NodeJson }", node_start) + len(" : NodeJson }")
    edge_start = original.index("    { source := ppName e.source")
    edge_end = original.index(" : EdgeJson }", edge_start) + len(" : EdgeJson }")
    node = original[node_start:node_end]
    edge = original[edge_start:edge_end]
    replacement = (
        "private def nodeJson (n : Node) : NodeJson :=\n" + node + "\n\n"
        "private def edgeJson (e : Edge) : EdgeJson :=\n" + edge + "\n\n"
        "private def writeGraphJson (g : Graph) (path : System.FilePath) : IO Unit := do\n"
        "  IO.FS.withFile path .write fun handle => do\n"
        '    handle.putStr "{\\"nodes\\":["\n'
        "    let mut first := true\n"
        "    for n in g.nodes do\n"
        '      if !first then handle.putStr ","\n'
        "      first := false\n"
        "      handle.putStr (Json.compress (toJson (nodeJson n)))\n"
        '    handle.putStr "],\\"edges\\":["\n'
        "    first := true\n"
        "    for e in g.edges do\n"
        '      if !first then handle.putStr ","\n'
        "      first := false\n"
        "      handle.putStr (Json.compress (toJson (edgeJson e)))\n"
        '    handle.putStr "]}"\n'
        "    handle.flush\n"
    )
    return text[:start] + replacement + text[end:]


def streaming(source: bytes) -> bytes:
    text = replace_serializer(instrument(source).decode("utf-8"))
    old = '    diagnosticMark "JSON_START"\n    let json := graphToJson graph\n    diagnosticMark s!"JSON_DONE {json.utf8ByteSize}"\n    IO.FS.writeFile jsonPath json\n    diagnosticMark "WRITE_DONE"'
    if text.count(old) != 1:
        raise ValueError("unexpected JSON serialization anchor")
    return text.replace(old, '    diagnosticMark "STREAM_JSON_START"\n    writeGraphJson graph jsonPath\n    diagnosticMark "STREAM_JSON_DONE"\n    diagnosticMark "WRITE_DONE"', 1).encode("utf-8")


def producer_candidate(source: bytes) -> bytes:
    """Change only JSON serialization, without diagnostic traversal or new authority."""
    if hashlib.sha256(source).hexdigest() != PIN:
        raise ValueError("unexpected extractor bytes")
    text = replace_serializer(source.decode("utf-8"))
    old = "    let json := graphToJson graph\n    IO.FS.writeFile jsonPath json"
    if text.count(old) != 1:
        raise ValueError("unexpected producer serialization anchor")
    return text.replace(old, "    writeGraphJson graph jsonPath", 1).encode("utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("read exact extractor from stdin; write candidate to stdout")
    sys.stdout.buffer.write(streaming(sys.stdin.buffer.read(1024 * 1024 + 1)))
