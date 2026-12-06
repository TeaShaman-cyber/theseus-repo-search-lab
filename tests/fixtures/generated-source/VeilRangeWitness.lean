module
import all Veil.Core.Tools.ModelChecker.ExecutionOutcome
import Lean
meta import ReadDeclarationRanges
open Lean Elab Command

private def span (r : DeclarationRange) : Json := Json.mkObj [
  ("start_line", toJson r.pos.line), ("start_column", toJson r.pos.column),
  ("end_line", toJson r.endPos.line), ("end_column", toJson r.endPos.column)]

run_cmd do
  let owner := `Veil.Core.Tools.ModelChecker.ExecutionOutcome
  let name := `Veil.Transitions.successes
  let .ok (some r) ← Theseus.directDeclarationRange owner name
    | throwError "missing direct field range"
  unless r.range.pos.line == 110 && r.range.endPos.line == 110 do
    throwError "unexpected direct field range: {reprStr r}"
  if (← Theseus.directDeclarationRange owner `Veil.Transitions.doesNotExist).isOk then
    throwError "accepted nonexistent field"
  liftIO <| IO.println <| "VEIL_RANGE " ++ (Json.compress <| Json.mkObj [
    ("name", toJson name.toString), ("module", toJson owner.toString),
    ("range", span r.range), ("selection", span r.selectionRange)])
  logInfo "VEIL_DIRECT_RANGE_WITNESS_PASS 1"
