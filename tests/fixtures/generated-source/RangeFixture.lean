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

-- Request the equation during elaboration; inspect its actual imported name.
theorem zero : compute 0 = 0 := by rw [compute.eq_def]

@[expose] def exposedBody (n : Nat) : Nat := n + 1
private def privateBody (n : Nat) : Nat := n + 1

theorem exposedUse : exposedBody 0 = 1 := by rw [exposedBody.eq_def]
private theorem privateUse : privateBody 0 = 1 := by rw [privateBody.eq_def]

end RangeFixture
