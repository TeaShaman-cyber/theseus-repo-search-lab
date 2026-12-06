module
import all CLRSLean.FourthEdition.Chapter_02.Section_02_3_Designing_Algorithms.MergeSort.Cost
import Lean
meta import ReadDeclarationRanges
open Lean Elab Command

private def span (r : DeclarationRange) : Json := Json.mkObj [
  ("start_line", toJson r.pos.line), ("start_column", toJson r.pos.column),
  ("end_line", toJson r.endPos.line), ("end_column", toJson r.endPos.column)]

private def kernelNames (env : Environment) : Array Name := Id.run do
  let mut names := #[]
  for (n, _) in env.constants do
    names := names.push n
  return names.qsort Name.quickLt

run_cmd do
  let env ← getEnv
  let before := kernelNames env
  let owner := `CLRSLean.FourthEdition.Chapter_02.Section_02_3_Designing_Algorithms.MergeSort.Definitions
  for (name, line) in [(`CLRS.Chapter02.MergeSortExecution.mk, 16),
                       (`CLRS.Chapter02.MergeSortExecution.work, 22)] do
    let .ok (some r) ← Theseus.directDeclarationRange owner name
      | throwError "missing direct range for {name}"
    unless r.range.pos.line == line && r.range.endPos.line == line do
      throwError "unexpected range for {name}: {reprStr r}"
    liftIO <| IO.println <| "CLRS_RANGE " ++ (Json.compress <| Json.mkObj [
      ("name", toJson name.toString), ("module", toJson owner.toString),
      ("range", span r.range), ("selection", span r.selectionRange)])
  let name := `CLRS.Chapter02.mergeSortWithCost.eq_def
  let parent := `CLRS.Chapter02.mergeSortWithCost
  let some (.thmInfo thm) := env.find? name
    | throwError "accepted exact equation absent from imported kernel environment"
  let .ok none ← Theseus.directDeclarationRange owner name
    | throwError "equation owner or direct range differs from hypothesis"
  let some (candidate, suffix) := Lean.Meta.declFromEqLikeName env name
    | throwError "missing native candidate for equation"
  unless candidate == parent && suffix == "eq_def" do
    throwError "unexpected equation candidate {candidate}"
  let body := thm.type.getForallBody
  let #[_, lhs, _] := body.getAppArgs
    | throwError "equation is not the expected equality"
  unless body.getAppFn.isConstOf `Eq && lhs.getAppFn.isConstOf parent do
    throwError "equation type does not reference exact parent"
  let .ok (some r) ← Theseus.directDeclarationRange owner parent
    | throwError "missing direct parent range"
  unless 25 ≤ r.range.pos.line && r.range.endPos.line ≤ 49 do
    throwError "parent range outside pinned source window"
  liftIO <| IO.println <| "CLRS_EQUATION " ++ (Json.compress <| Json.mkObj [
    ("name", toJson name.toString), ("module", toJson owner.toString),
    ("parent", toJson parent.toString), ("direct_range", Json.null),
    ("parent_range", span r.range), ("parent_selection", span r.selectionRange)])
  if (← Theseus.directDeclarationRange owner `CLRS.Chapter02.mergeSortWithCost.doesNotExist).isOk then
    throwError "accepted nonexistent equation"
  unless before == kernelNames (← getEnv) do
    throwError "kernel name set changed"
  logInfo "CLRS_DIRECT_RANGE_WITNESS_PASS 2"
  logInfo "CLRS_EXISTING_EQUATION_WITNESS_PASS 1"
