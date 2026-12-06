module
public import Lean
public section

namespace RangeFixture

structure Probe where
  field : Nat

class Child extends Probe where
  value : Nat

instance : Inhabited Probe where
  default := ⟨0⟩

def compute (n : Nat) : Nat :=
  match n with
  | 0 => 0
  | n + 1 => n

-- Force the equation declaration to be present in the compiled environment.
theorem zero : compute 0 = 0 := by rw [compute.eq_def]

end RangeFixture
