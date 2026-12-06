module
import all RangeFixture
meta import ReadDeclarationRanges
open Lean Elab Command

run_cmd do
  let env ← getEnv
  let owner := `RangeFixture
  let cases : List (Name × Option (Nat × Nat)) := [
    (`RangeFixture.Probe, some (7, 8)),
    (`RangeFixture.Probe.mk, some (7, 7)),
    (`RangeFixture.Probe.field, some (8, 8)),
    (`RangeFixture.Child.toProbe, some (10, 11)),
    (`RangeFixture.instInhabitedProbe, some (13, 14)),
    (`RangeFixture.compute, some (16, 19)),
    (`RangeFixture.Probe.rec, none)]
  for (name, expected) in cases do
    let .ok result := Theseus.directDeclarationRange env owner name
      | throwError "owned declaration not found: {name}"
    let actual := result.map fun r => (r.range.pos.line, r.range.endPos.line)
    unless actual == expected do
      throwError "unexpected direct range for {name}: {reprStr actual}"
    logInfo m!"DIRECT_RANGE {name} {reprStr actual}"
  let some inherited ← Lean.findDeclarationRanges? `RangeFixture.Probe.rec
    | throwError "expected Lean's inherited recursor range"
  unless inherited.range.pos.line == 7 do
    throwError "unexpected inherited recursor range"
  -- A lazy equation may not be present in the imported kernel environment.
  -- Do not realize it just to manufacture a source witness.
  match Theseus.directDeclarationRange env owner `RangeFixture.compute.eq_def with
  | .ok none => logInfo "EQUATION_NO_DIRECT_RANGE"
  | .ok (some _) => throwError "unexpected direct equation range; investigate"
  | .error e => logInfo m!"EQUATION_UNAVAILABLE {e}"
  for name in [`Nat, `RangeFixture.doesNotExist] do
    if (Theseus.directDeclarationRange env owner name).isOk then
      throwError "accepted foreign or missing declaration: {name}"
  logInfo "LEAN_DIRECT_RANGE_WITNESS_PASS 7"
