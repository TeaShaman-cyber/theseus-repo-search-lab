import OAI.LinearAlgebra.MatrixExponent.Network
import Lean
import ReadDeclarationRanges
open Lean Elab Command

private def span (r : DeclarationRange) : Json := Json.mkObj [
  ("start_line", toJson r.pos.line), ("start_column", toJson r.pos.column),
  ("end_line", toJson r.endPos.line), ("end_column", toJson r.endPos.column)]

run_cmd do
  let env ← getEnv
  let owner := `OAI.LinearAlgebra.MatrixExponent.Network
  let parent := `OAI.LinearAlgebra.MatrixExponent.Wire
  let name := `OAI.LinearAlgebra.MatrixExponent.Wire.bit
  let some (.ctorInfo ctor) := env.find? name
    | throwError "accepted exact constructor absent"
  unless ctor.induct == parent do
    throwError "unexpected constructor parent"
  let .ok (some r) ← Theseus.directDeclarationRange owner name
    | throwError "missing direct constructor range"
  unless r.range.pos.line == 15 && r.range.endPos.line == 15 do
    throwError "unexpected direct constructor range: {reprStr r}"
  if (← Theseus.directDeclarationRange owner `OAI.LinearAlgebra.MatrixExponent.Wire.doesNotExist).isOk then
    throwError "accepted nonexistent constructor"
  liftIO <| IO.println <| "MATRIX_RANGE " ++ (Json.compress <| Json.mkObj [
    ("name", toJson name.toString), ("module", toJson owner.toString),
    ("parent", toJson parent.toString), ("range", span r.range),
    ("selection", span r.selectionRange)])
  logInfo "MATRIX_DIRECT_RANGE_WITNESS_PASS 1"
