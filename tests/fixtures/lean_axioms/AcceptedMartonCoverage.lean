import Lean
import AnnalsChallenge.AnnalsOfMathematics.«2025-201-2-ConjectureOfMarton»

/-! Observe theorem kind and axiom closure on exact accepted declarations. -/

open Lean Elab Command in
run_cmd do
  let env ← getEnv
  for n in [`ConjectureOfMarton.theorem_1_2] do
    match env.find? n with
    | some (.thmInfo _) => pure ()
    | _ => throwError "expected theorem constant: {n}"

#print axioms ConjectureOfMarton.theorem_1_2
