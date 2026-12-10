namespace ResearchSelection

theorem ordinaryHypothesis (p : Prop) (h : p) : p := h

theorem admitted : True := by sorry

theorem transitive : True := admitted

axiom additional : True

theorem conditional : True := additional

#print axioms ordinaryHypothesis
#print axioms admitted
#print axioms transitive
#print axioms conditional

end ResearchSelection
