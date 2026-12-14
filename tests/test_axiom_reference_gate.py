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
        self.assertEqual(receipt["scope"],"REFERENCE_ONLY_NOT_ACCEPTED_CORPUS")
        self.assertEqual(receipt["stdout_sha256"],digest(raw))
        self.assertEqual(receipt["source_sha256"],"a"*64)
        self.assertEqual(receipt["environment_sha256"],"b"*64)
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
        self.assertEqual(result["scope"],"REFERENCE_ONLY_NOT_ACCEPTED_CORPUS")
        self.assertEqual(result["stdout_sha256"],digest(raw))
        self.assertEqual(result["source_sha256"],"a"*64)
        self.assertEqual(result["environment_sha256"],"b"*64)
        self.assertEqual(result["counts"],{"INCLUDE":1,"EXCLUDE":7,"UNKNOWN":0})
        self.assertEqual([x["extra_count"] for x in result["rows"]],list(UPSTREAM.values()))
        self.assertNotEqual(result["canonical_stdout_sha256"],result["stdout_sha256"])
        bad = raw + b"unexpected diagnostic\n"
        with self.assertRaises(ValueError):
            run_gate(["--panel","upstream","--exit-code","0","--stdout-pin",digest(bad),
                      "--source-pin","a"*64,"--environment-pin","b"*64],BytesIO(bad),StringIO())

    def test_hosted_gate_rejects_wrong_disposition_and_negative_controls(self):
        import json
        from io import BytesIO, StringIO
        from unittest.mock import patch

        from scripts.axiom_reference_gate import run_gate

        good = {"scope":"REFERENCE_ONLY_NOT_ACCEPTED_CORPUS",
                "counts":{"INCLUDE":1,"EXCLUDE":7,"UNKNOWN":0},
                "claim_only_counts":{"INCLUDE":0,"EXCLUDE":0,"UNKNOWN":8},
                "contradictory_clean_observation":"CLAIM_OBSERVATION_CONFLICT",
                "contradictory_disposition":"UNKNOWN",
                "rows":[{"matches_expected":True} for _ in range(8)]}
        args = ["--panel","upstream","--exit-code","0","--stdout-pin","a"*64,
                "--source-pin","b"*64,"--environment-pin","c"*64]
        for key,value in (
            ("counts",{"INCLUDE":8,"EXCLUDE":0,"UNKNOWN":0}),
            ("claim_only_counts",{"INCLUDE":8,"EXCLUDE":0,"UNKNOWN":0}),
            ("contradictory_disposition","INCLUDE"),
            ("contradictory_clean_observation","BASELINE_AXIOMS"),
        ):
            wrong = dict(good, **{key:value})
            out = StringIO()
            with patch("scripts.axiom_reference_gate.check_panel",return_value=wrong), self.assertRaises(ValueError):
                run_gate(args,BytesIO(b"report\n"),out)
            self.assertEqual(json.loads(out.getvalue()),wrong)

    def test_stream_bounds_and_required_pins(self):
        from io import BytesIO, StringIO

        from scripts.axiom_reference_gate import normalize_reference_stdout, run_gate

        oversized = b"x"*(1024*1024+1)
        with self.assertRaises(ValueError):
            normalize_reference_stdout(oversized,digest(oversized))
        for raw in (b"",oversized):
            with self.assertRaises(ValueError):
                run_gate(["--panel","graph"],BytesIO(raw),StringIO())
        for panel in ("fixture","upstream"):
            for flag in ("--source-pin","--environment-pin"):
                args = ["--panel",panel,"--exit-code","0","--stdout-pin",digest(b"report\n"),
                        "--source-pin","a"*64,"--environment-pin","b"*64]
                index = args.index(flag)
                for bad in (args[:index]+args[index+2:],[*args[:index+1],"",*args[index+2:]]):
                    with self.assertRaises(ValueError):
                        run_gate(bad,BytesIO(b"report\n"),StringIO())

    def test_graph_stream_and_inventory_rejections(self):
        import json
        from io import BytesIO, StringIO

        from scripts.axiom_reference_gate import run_gate

        facts = [{"schema":"theseus.lean-semantic-fact.v1","full_name":"EdgeControls."+name,
                  "type_dependencies":["True"],"value_dependencies":values}
                 for name,values in (("typeOnly",[]),("valueUse",["EdgeControls.admitted"]),
                                     ("nativeIndirect",["EdgeControls.nativeDirect"]))]
        raw = "".join(json.dumps(r)+"\n" for r in facts).encode()
        out = StringIO()
        run_gate(["--panel","graph"],BytesIO(raw),out)
        self.assertEqual(json.loads(out.getvalue()),{"graph":check_fixture_graph(facts),
                                                    "facts_sha256":digest(raw)})
        for bad in (facts+facts[:1],facts[:-1],[dict(facts[0],schema="wrong"),*facts[1:]]):
            with self.assertRaises(ValueError):
                check_fixture_graph(bad)

    def test_reference_workflow_preserves_execution_and_receipt_contract(self):
        from pathlib import Path

        workflow = (Path(__file__).resolve().parents[1] /
                    ".github/workflows/lean-axiom-reference.yml").read_text()
        self.assertLess(workflow.index("sha256sum --check"),workflow.index("tar --zstd"))
        self.assertIn('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"',workflow)
        self.assertIn('commit=599cfdfc8758de33186b134b3da34563305b7e9c',workflow)
        self.assertIn('producer_guard.py verify --repo-dir "$src" --expected "$commit"',workflow)
        self.assertIn('["0df444a360eaa60ab8c11dca51a86af692955474"]',workflow)
        self.assertIn('if: always()',workflow)
        self.assertEqual(workflow.count('--exit-code 0 --stdout-pin "$stdout_pin" --source-pin "$source_pin" --environment-pin "$LEAN_ARCHIVE_SHA256"'),2)
        for path in ("scripts/materialize_archive_source.py","src/theseus_repo_search/artifact.py",
                     "src/theseus_repo_search/evidence_class.py","scripts/producer_guard.py"):
            self.assertIn("- '"+path+"'",workflow)
