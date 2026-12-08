module
import all Mathlib.Order.Hom.Basic
import all Mathlib.Order.CompleteLattice.Defs
meta import ReadDeclarationRanges
open Lean Elab Command

private def kernelNames (env : Environment) : Array Name := Id.run do
  let mut names := #[]
  for (n, _) in env.constants do
    names := names.push n
  return names.qsort Name.quickLt

private def span (r : DeclarationRange) : Json := Json.mkObj [
  ("start_line", toJson r.pos.line), ("start_column", toJson r.pos.column),
  ("end_line", toJson r.endPos.line), ("end_column", toJson r.endPos.column)]

run_cmd do
  let before := kernelNames (← getEnv)
  -- Source windows were inspected at the exact accepted Mathlib revision.
  let cases : List (Name × Name × Nat × Nat) := [
    (`Mathlib.Order.Hom.Basic, `OrderHom.mk, 81, 86),
    (`Mathlib.Order.Hom.Basic, `OrderHom.instFunLike, 228, 231),
    (`Mathlib.Order.Hom.Basic, `OrderHom.instPreorder, 301, 303),
    (`Mathlib.Order.CompleteLattice.Defs, `CompleteSemilatticeInf.toInfSet, 64, 72),
    (`Mathlib.Order.CompleteLattice.Defs, `CompleteLattice.toCompleteSemilatticeInf, 136, 138)]
  for (owner, name, first, last) in cases do
    let .ok (some r) ← Theseus.directDeclarationRange owner name
      | throwError "no registered range for exact owned name {name}"
    let line := r.range.pos.line
    let endLine := r.range.endPos.line
    unless first ≤ line && line ≤ endLine && endLine ≤ last do
      throwError "range outside pinned source window for {name}: {line}-{endLine}"
    liftIO <| IO.println <| "MATHLIB_RANGE " ++ (Json.compress <| Json.mkObj [
      ("name", toJson name.toString), ("module", toJson owner.toString),
      ("range", span r.range), ("selection", span r.selectionRange)])
  for (owner, name) in [(`Mathlib.Order.Hom.Basic, `CompleteSemilatticeInf.toInfSet),
                        (`Mathlib.Order.CompleteLattice.Defs, `OrderHom.mk),
                        (`Mathlib.Order.Hom.Basic, `OrderHom.doesNotExist)] do
    if (← Theseus.directDeclarationRange owner name).isOk then
      throwError "accepted foreign or missing declaration {name}"
  unless before == kernelNames (← getEnv) do
    throwError "kernel names changed during range extraction"
  logInfo "MATHLIB_DIRECT_RANGE_WITNESS_PASS 5"
