"""Research-only gate replay: no promotion of upstream labels."""
import hashlib
import unittest

from scripts.axiom_reference_gate import check_fixture_graph, check_panel


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class AxiomReferenceGateTests(unittest.TestCase):
    def test_native_axiom_and_type_reference_are_not_conflated(self):
        axioms = {
            "EdgeControls.ordinaryHypothesis": (),
            "EdgeControls.admitted": ("sorryAx",),
            "EdgeControls.typeOnly": (),
            "EdgeControls.valueUse": ("sorryAx",),
            "EdgeControls.extraUse": ("EdgeControls.extra",),
            "EdgeControls.nativeDirect": ("EdgeControls.nativeDirect._native.native_decide.ax_1_1",),
            "EdgeControls.nativeIndirect": ("EdgeControls.nativeDirect._native.native_decide.ax_1_1",),
            "EdgeControls.nativeExplicit": ("EdgeControls.nativeExplicit._native.decide.ax_1_1",),
        }
        raw = "".join(
            f"'{name}' depends on axioms: [{', '.join(names)}]\n" if names
            else f"'{name}' does not depend on any axioms\n"
            for name, names in axioms.items()
        ).encode()
        receipt = check_panel("fixture",raw,digest(raw),"a"*64,"b"*64)
        self.assertEqual(receipt["counts"],{"INCLUDE":2,"EXCLUDE":6,"UNKNOWN":0})
        self.assertEqual(receipt["claim_only_counts"],{"INCLUDE":0,"EXCLUDE":0,"UNKNOWN":8})
        self.assertEqual(receipt["contradictory_clean_observation"],"CLAIM_OBSERVATION_CONFLICT")
        with self.assertRaises(ValueError):
            check_panel("fixture",raw,"0"*64,"a"*64,"b"*64)

    def test_reference_graph_distinguishes_type_and_value(self):
        def row(name, values=()):
            return {"schema":"theseus.lean-semantic-fact.v1","module":"EdgeControls",
                    "full_name":"EdgeControls."+name,"kind":"theorem",
                    "type_dependencies":["True"],"value_dependencies":list(values)}
        facts = [row("typeOnly"),row("valueUse",("EdgeControls.admitted",)),
                 row("nativeIndirect",("EdgeControls.nativeDirect",))]
        self.assertEqual(check_fixture_graph(facts)["value_use_dependency"],True)
        facts[0]["type_dependencies"].append("EdgeControls.admitted")
        with self.assertRaises(ValueError):
            check_fixture_graph(facts)
