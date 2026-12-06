module
import all RangeFixture
meta import ReadDeclarationRanges
open Lean Elab Command

private def kernelNames (env : Environment) : Array Name := Id.run do
  let mut names := #[]
  for (n, _) in env.constants do
    names := names.push n
  return names.qsort Name.quickLt

run_cmd do
  let env ← getEnv
  let before := kernelNames env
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
    let .ok result := (← Theseus.directDeclarationRange owner name)
      | throwError "owned declaration not found: {name}"
    let actual := result.map fun r => (r.range.pos.line, r.range.endPos.line)
    unless actual == expected do
      throwError "unexpected direct range for {name}: {reprStr actual}"
    logInfo m!"DIRECT_RANGE {name} {reprStr actual}"
  let some inherited ← Lean.findDeclarationRanges? `RangeFixture.Probe.rec
    | throwError "expected Lean's inherited recursor range"
  unless inherited.range.pos.line == 7 do
    throwError "unexpected inherited recursor range"
  -- Never resolve a reserved name or call an equation-realizing API here.
  -- Check the exact existing names, including the compiler's private encoding.
  let equations : List (String × String) := [
    ("_private.RangeFixture.0.RangeFixture.compute.eq_def", "RangeFixture.compute"),
    ("RangeFixture.exposedBody.eq_def", "RangeFixture.exposedBody"),
    ("_private.RangeFixture.0.RangeFixture.privateBody.eq_def",
      "_private.RangeFixture.0.RangeFixture.privateBody")]
  for (exact, expectedParent) in equations do
    let some name := before.find? (fun n => n.toString == exact)
      | throwError "expected existing equation: {exact}"
    let some (.thmInfo thm) := env.find? name
      | throwError "not an existing kernel theorem: {name}"
    let .ok none := (← Theseus.directDeclarationRange owner name)
      | throwError "expected owned equation without a direct range: {name}"
    let some (parent, suffix) := Lean.Meta.declFromEqLikeName env name
      | throwError "missing equation candidate: {name}"
    unless parent.toString == expectedParent && suffix == "eq_def" do
      throwError "wrong candidate for {name}: {parent}"
    let .ok (some _) := (← Theseus.directDeclarationRange owner parent)
      | throwError "missing direct parent range: {parent}"
    let body := thm.type.getForallBody
    let #[_, lhs, _] := body.getAppArgs
      | throwError "unexpected fixture equation type: {name}"
    unless body.getAppFn.isConstOf `Eq && lhs.getAppFn.isConstOf parent do
      throwError "equation type does not reference the expected parent: {name}"
    logInfo m!"EXISTING_EQUATION {name} parent={parent} direct_range=none"
    logInfo m!"IMPORTED_NAME_RECONSTRUCTION {Lean.Meta.mkEqLikeNameFor env parent suffix}"
  -- A public spelling must not silently resolve to the private kernel name.
  if (← Theseus.directDeclarationRange owner `RangeFixture.compute.eq_def).isOk then
    throwError "public spelling incorrectly accepted"
  for name in [`Nat, `RangeFixture.doesNotExist] do
    if ((← Theseus.directDeclarationRange owner name)).isOk then
      throwError "accepted foreign or missing declaration: {name}"
  unless before == kernelNames (← getEnv) do
    throwError "kernel name set changed during range extraction"
  logInfo "KERNEL_NAMES_UNCHANGED"
  logInfo "LEAN_DIRECT_RANGE_WITNESS_PASS 7"
  logInfo "LEAN_EXISTING_EQUATION_WITNESS_PASS 3"
