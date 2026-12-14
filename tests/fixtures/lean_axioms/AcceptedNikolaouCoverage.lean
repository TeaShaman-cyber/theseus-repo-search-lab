import Lean
import ProofDist.Gauss
import ProofDist.Primes
import ProofDist.Sqrt2

/-! Observe theorem kind and axiom closure on exact accepted declarations. -/

open Lean Elab Command in
run_cmd do
  let env ← getEnv
  for n in [`PD.Gauss.Aux.step,
            `PD.Gauss.B,
            `PD.Gauss.Gp,
            `PD.Gauss.H,
            `PD.Gauss.I,
            `PD.Gauss.I',
            `PD.Gauss.Ialpha,
            `PD.Gauss.Iplus,
            `PD.Primes.Aux.missingPrime,
            `PD.Primes.E,
            `PD.Primes.E',
            `PD.Primes.Ealpha,
            `PD.Primes.Eplus,
            `PD.Primes.Eu,
            `PD.Primes.F,
            `PD.Primes.Furst.infinite_of_open,
            `PD.Primes.Furst.isClosed_multiples,
            `PD.Primes.Furst.union_multiples,
            `PD.Primes.G,
            `PD.Primes.M,
            `PD.Sqrt2.Aux.descent,
            `PD.Sqrt2.Aux.two_dvd_of_two_dvd_sq,
            `PD.Sqrt2.Aux.two_dvd_of_two_dvd_sq',
            `PD.Sqrt2.P,
            `PD.Sqrt2.P',
            `PD.Sqrt2.Palpha,
            `PD.Sqrt2.Pplus,
            `PD.Sqrt2.R,
            `PD.Sqrt2.T,
            `PD.Sqrt2.V] do
    match env.find? n with
    | some (.thmInfo _) => pure ()
    | _ => throwError "expected theorem constant: {n}"

#print axioms PD.Gauss.Aux.step
#print axioms PD.Gauss.B
#print axioms PD.Gauss.Gp
#print axioms PD.Gauss.H
#print axioms PD.Gauss.I
#print axioms PD.Gauss.I'
#print axioms PD.Gauss.Ialpha
#print axioms PD.Gauss.Iplus
#print axioms PD.Primes.Aux.missingPrime
#print axioms PD.Primes.E
#print axioms PD.Primes.E'
#print axioms PD.Primes.Ealpha
#print axioms PD.Primes.Eplus
#print axioms PD.Primes.Eu
#print axioms PD.Primes.F
#print axioms PD.Primes.Furst.infinite_of_open
#print axioms PD.Primes.Furst.isClosed_multiples
#print axioms PD.Primes.Furst.union_multiples
#print axioms PD.Primes.G
#print axioms PD.Primes.M
#print axioms PD.Sqrt2.Aux.descent
#print axioms PD.Sqrt2.Aux.two_dvd_of_two_dvd_sq
#print axioms PD.Sqrt2.Aux.two_dvd_of_two_dvd_sq'
#print axioms PD.Sqrt2.P
#print axioms PD.Sqrt2.P'
#print axioms PD.Sqrt2.Palpha
#print axioms PD.Sqrt2.Pplus
#print axioms PD.Sqrt2.R
#print axioms PD.Sqrt2.T
#print axioms PD.Sqrt2.V
