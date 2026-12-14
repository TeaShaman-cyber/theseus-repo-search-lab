import Lean

open Lean Elab Term

-- An independently written minimal statement-type elaborator. This is not
-- Mathlib's type_of% implementation; the separate upstream panel uses that.
elab "fixtureTypeOf% " t:term : term => do
  let e ← elabTerm t none
  Meta.inferType e

namespace EdgeControls

theorem ordinaryHypothesis (p : Prop) (h : p) : p := h
theorem admitted : True := by sorry
theorem typeOnly : fixtureTypeOf% admitted := True.intro
theorem valueUse : True := admitted
axiom extra : True
theorem extraUse : True := extra
theorem nativeDirect : (List.range 10).length = 10 := by native_decide
theorem nativeIndirect : (List.range 10).length = 10 := nativeDirect
theorem nativeExplicit : (List.range 11).length = 11 := by decide +native

end EdgeControls
