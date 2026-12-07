"""Instrument the exact failing extractor, without changing accepted producer pins."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

PIN = "2ca3df9e080bafe8b6a8572e5440314870f32df17471e9f33a896428a4890ae7"


def instrument(source: bytes) -> bytes:
    if hashlib.sha256(source).hexdigest() != PIN:
        raise ValueError("unexpected extractor bytes")
    text = source.decode("utf-8")

    def edit(old: str, new: str) -> None:
        nonlocal text
        if text.count(old) != 1:
            raise ValueError(f"unexpected instrumentation anchor: {old}")
        text = text.replace(old, new, 1)

    edit("private def gatherNode (env : Environment) (name : Name) (ci : ConstantInfo) : Node × Array Edge :=\n  let typeUses := usedConsts ci.type",
         """private def diagnosticMark (message : String) : IO Unit := do
  let stderr ← IO.getStderr
  stderr.putStrLn message
  stderr.flush

private def gatherNode (env : Environment) (name : Name) (ci : ConstantInfo) : IO (Node × Array Edge) := do
  diagnosticMark s!"TYPE_START {name}"
  let typeUses := usedConsts ci.type
  diagnosticMark s!"TYPE_DONE {name} {typeUses.size}"
  diagnosticMark s!"VALUE_START {name}"
""")
    edit("  let hasSorry :=\n", '  diagnosticMark s!"VALUE_DONE {name} {valueUses.size}"\n  diagnosticMark s!"SORRY_START {name}"\n  let hasSorry :=\n')
    edit("  let axiomsSet :=\n", '  diagnosticMark s!"SORRY_DONE {name} {hasSorry}"\n  diagnosticMark s!"AXIOMS_START {name}"\n  let axiomsSet :=\n')
    edit("  let node : Node := {\n", '  diagnosticMark s!"AXIOMS_DONE {name} {allAxioms.size}"\n  diagnosticMark s!"NONCOMP_START {name}"\n  let noncomp := noncompLike env ci\n  diagnosticMark s!"NONCOMP_DONE {name} {noncomp}"\n  let node : Node := {\n')
    edit("    noncomp := noncompLike env ci", "    noncomp := noncomp")
    edit("  (node, edges)\n\nprivate def buildGraph (env : Environment) : Graph :=\n  Id.run do", '  diagnosticMark s!"NODE_DONE {name} {edges.size}"\n  pure (node, edges)\n\nprivate def buildGraph (env : Environment) : IO Graph := do')
    edit("        let (node, es) := gatherNode env name info", '        diagnosticMark s!"NODE_START {name}"\n        let (node, es) ← gatherNode env name info')
    edit("  let env ← Lean.importModules imports {} 0\n  let graph := filterGraph (buildGraph env) opts", """  diagnosticMark "IMPORT_START"
  let env ← Lean.importModules imports {} 0
  diagnosticMark "IMPORT_DONE"
  diagnosticMark "ENUM_START"
  let mut count := 0
  for (name, _) in env.constants.map₁ do
    if !name.isInternalDetail then count := count + 1
  diagnosticMark s!"ENUM_DONE {count}"
  diagnosticMark "BUILD_START"
  let raw ← buildGraph env
  diagnosticMark s!"BUILD_DONE {raw.nodes.size} {raw.edges.size}"
  diagnosticMark "FILTER_START"
  let graph := filterGraph raw opts
  diagnosticMark s!"FILTER_DONE {graph.nodes.size} {graph.edges.size}"
""")
    edit("    let json := graphToJson graph\n    IO.FS.writeFile jsonPath json", """    diagnosticMark "JSON_START"
    let json := graphToJson graph
    diagnosticMark s!"JSON_DONE {json.utf8ByteSize}"
    IO.FS.writeFile jsonPath json
    diagnosticMark "WRITE_DONE"
""")
    return text.encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_bytes(instrument(args.input.read_bytes()))
