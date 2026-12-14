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

    def test_wrapped_native_report_preserves_complete_axiom_inventory(self):
        from scripts.axiom_reference_gate import normalize_reference_stdout
        raw = ("'Example.long' depends on axioms: [propext,\n"
               " Classical.choice,\n Example._native.decide.ax_1_1✝]\n").encode()
        canonical = ("'Example.long' depends on axioms: [propext, "
                     "Classical.choice, Example._native.decide.ax_1_1✝]\n").encode()
        self.assertEqual(normalize_reference_stdout(raw,digest(raw)),canonical)
        for bad in (raw[:-2], raw.replace(b" Classical",b" error: Classical"),
                    raw+b" extra\n", raw.replace(b",\n",b"\n",1)):
            with self.assertRaises(ValueError):
                normalize_reference_stdout(bad,digest(bad))
        with self.assertRaises(ValueError):
            normalize_reference_stdout(raw,"0"*64)

    def test_stream_cli_has_no_file_arguments_and_preserves_nonzero_exit(self):
        from io import BytesIO, StringIO

        from scripts.axiom_reference_gate import run_gate
        for args in (["--panel","fixture","--exit-code","1","--stdout-pin","a"*64,
                      "--source-pin","b"*64,"--environment-pin","c"*64],
                     ["--panel","graph"]):
            with self.assertRaises(ValueError):
                run_gate(args,BytesIO(b"invalid\n"),StringIO())

    def test_upstream_long_list_and_stream_output(self):
        import json
        from io import BytesIO, StringIO

        from scripts.axiom_reference_gate import UPSTREAM, run_gate

        raw = "".join(
            f"'{name}' depends on axioms: [" +
            ",\n ".join(["propext", "Classical.choice", "Quot.sound"] +
                          [f"Native.ax_{i}✝" for i in range(count)]) + "]\n"
            for name,count in UPSTREAM.items()
        ).encode()
        out = StringIO()
        run_gate(["--panel","upstream","--exit-code","0","--stdout-pin",digest(raw),
                  "--source-pin","a"*64,"--environment-pin","b"*64],BytesIO(raw),out)
        result = json.loads(out.getvalue())
        self.assertEqual(result["counts"],{"INCLUDE":1,"EXCLUDE":7,"UNKNOWN":0})
        self.assertEqual([x["extra_count"] for x in result["rows"]],list(UPSTREAM.values()))
        self.assertNotEqual(result["canonical_stdout_sha256"],result["stdout_sha256"])
        bad = raw + b"unexpected diagnostic\n"
        with self.assertRaises(ValueError):
            run_gate(["--panel","upstream","--exit-code","0","--stdout-pin",digest(bad),
                      "--source-pin","a"*64,"--environment-pin","b"*64],BytesIO(bad),StringIO())
