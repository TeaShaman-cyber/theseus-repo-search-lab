import Lean
import ProofDist.Gauss

/-! Observe theorem kind and axiom closure for the seven accepted Gauss variants. -/

open Lean Elab Command in
run_cmd do
  let env ← getEnv
  for n in [`PD.Gauss.I, `PD.Gauss.I', `PD.Gauss.Iplus, `PD.Gauss.Ialpha,
            `PD.Gauss.Gp, `PD.Gauss.H, `PD.Gauss.B, `PD.Gauss.Aux.step] do
    match env.find? n with
    | some (.thmInfo _) => pure ()
    | _ => throwError "expected theorem constant: {n}"

#print axioms PD.Gauss.I
#print axioms PD.Gauss.I'
#print axioms PD.Gauss.Iplus
#print axioms PD.Gauss.Ialpha
#print axioms PD.Gauss.Gp
#print axioms PD.Gauss.H
#print axioms PD.Gauss.B
#print axioms PD.Gauss.Aux.step
