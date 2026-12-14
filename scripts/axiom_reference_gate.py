"""Research-only replay of externally reported edge cases using our own gates.

Fixture pins are not accepted corpus identities or execution attestations.
The caller must independently verify actual runner and source provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from typing import Any, BinaryIO, TextIO

from theseus_repo_search.lean_axioms_output import extract_exact_axiom_reports
from theseus_repo_search.proof_evidence_sidecar import _axioms_from_exact_report
from theseus_repo_search.research_evidence import (
    AuditObservation,
    Claim,
    Completeness,
    DeclarationPin,
    Policy,
    Profile,
    ProofSystem,
    Provenance,
    select_declarations,
)

BASELINE = ("propext", "Classical.choice", "Quot.sound")
FIXTURE = {
    "EdgeControls.ordinaryHypothesis": "BASELINE_AXIOMS",
    "EdgeControls.admitted": "ADMITTED_DEPENDENCY",
    "EdgeControls.typeOnly": "BASELINE_AXIOMS",
    "EdgeControls.valueUse": "ADMITTED_DEPENDENCY",
    "EdgeControls.extraUse": "EXTRA_AXIOM",
    "EdgeControls.nativeDirect": "EXTRA_AXIOM",
    "EdgeControls.nativeIndirect": "EXTRA_AXIOM",
    "EdgeControls.nativeExplicit": "EXTRA_AXIOM",
}
UPSTREAM = {
    "Arxiv.«2507.17780».tx_graffiti_conjecture_4": 2,
    "Erdos394.erdos_394.variants.factorial_gap_10": 6,
    "Erdos686.erdos_686.variants.non_square": 2,
    "Erdos340.erdos_340.variants._22_mem_sub": 1,
    "SteinerSystems.steiner_system_5_6_12": 2,
    "WrittenOnTheWallII.GraphConjecture103.conjecture103": 2,
    "WrittenOnTheWallII.GraphConjecture36.conjecture36": 129,
    "Selfridge.selfridge_seq_conjecture.variants.sufficient_condition": 0,
}


def normalize_reference_stdout(raw: bytes, pin: str) -> bytes:
    """Only unwrap the observed Lean list layout; never discard diagnostics."""
    if not raw or len(raw)>1024*1024 or hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError("invalid raw reference stdout pin or size")
    text = raw.decode("utf-8")
    if not text.endswith("\n") or "\r" in text or "\x00" in text:
        raise ValueError("invalid reference stdout framing")
    result: list[str] = []
    pending = ""
    for line in text.splitlines():
        if pending:
            if re.fullmatch(r" [^\s,\[\]]+[,\]]",line) is None:
                raise ValueError("unexpected wrapped axiom line")
            pending += line
            if line.endswith("]"):
                result.append(pending)
                pending = ""
        elif line.startswith(" "):
            raise ValueError("orphan continuation")
        elif re.fullmatch(r"'.+' depends on axioms: \[[^\[\]]+,",line):
            pending = line
        else:
            result.append(line)
    if pending:
        raise ValueError("truncated axiom list")
    return ("\n".join(result)+"\n").encode()


def check_panel(panel: str, raw: bytes, stdout_pin: str, source_pin: str,
                environment_pin: str) -> dict[str, Any]:
    if panel not in ("fixture","upstream"):
        raise ValueError("unknown reference panel")
    canonical = normalize_reference_stdout(raw,stdout_pin)
    canonical_pin = hashlib.sha256(canonical).hexdigest()
    expected = FIXTURE if panel == "fixture" else {
        name: "EXTRA_AXIOM" if count else "BASELINE_AXIOMS" for name, count in UPSTREAM.items()
    }
    reports = extract_exact_axiom_reports(
        canonical, expected_declarations=tuple(expected), exit_code=0,
        expected_stdout_sha256=canonical_pin,
    )
    pins = tuple(DeclarationPin(source_pin, "reference-only:"+source_pin, name,
                                ProofSystem.LEAN4, environment_pin) for name in expected)
    # This tests the decision function, not an authenticated accepted-artifact
    # resolver. Every observation is explicitly a reference-run input.
    observations = {
        pin: AuditObservation(pin, True, True,
                              _axioms_from_exact_report(reports[pin.declaration], pin.declaration),
                              stdout_pin) for pin in pins
    }
    policy = Policy(ProofSystem.LEAN4, Profile.STRICT, BASELINE)
    claims = {pin: Claim(Completeness.COMPLETE, Provenance.UNKNOWN, reported_checked=True)
              for pin in pins}
    selected = select_declarations(pins, claims, observations, policy)
    claim_only = select_declarations(pins, claims, {}, policy)
    clean = next(pin for pin in pins if expected[pin.declaration] == "BASELINE_AXIOMS")
    contradictory = select_declarations(
        (clean,), {clean: Claim(Completeness.ADMITTED, Provenance.UNKNOWN)}, observations, policy,
    ).decisions[0]
    rows = []
    for decision in selected.decisions:
        name = decision.pin.declaration
        ax = observations[decision.pin].transitive_axioms
        assert ax is not None
        rows.append({"declaration":name, "axioms":list(ax),
                     "reason":decision.reason, "disposition":decision.disposition.value,
                     "matches_expected":(decision.reason == expected[name]
                                         and decision.disposition.value == ("INCLUDE" if expected[name]=="BASELINE_AXIOMS" else "EXCLUDE")
                                         and (panel!="upstream" or len(set(ax)-set(BASELINE))==UPSTREAM[name])),
                     "extra_count":len(set(ax)-set(BASELINE)),
                     "reported_extra_count":UPSTREAM.get(name)})
    return {"panel":panel,"scope":"REFERENCE_ONLY_NOT_ACCEPTED_CORPUS",
            "stdout_sha256":stdout_pin,"canonical_stdout_sha256":canonical_pin,"source_sha256":source_pin,
            "environment_sha256":environment_pin,"counts":selected.counts,
            "claim_only_counts":claim_only.counts,"contradictory_clean_observation":contradictory.reason,
            "contradictory_disposition":contradictory.disposition.value,
            "rows":rows}


def check_fixture_graph(facts: list[dict[str, Any]]) -> dict[str, bool]:
    by_name = {r["full_name"]:r for r in facts}
    if len(by_name)!=len(facts) or any(r["schema"]!="theseus.lean-semantic-fact.v1"
                                     for r in facts):
        raise ValueError("unexpected fact inventory")
    if not {"EdgeControls.typeOnly","EdgeControls.valueUse","EdgeControls.nativeIndirect"}.issubset(by_name):
        raise ValueError("missing fixture graph declaration")
    admitted = "EdgeControls.admitted"
    typed = by_name["EdgeControls.typeOnly"]
    used = by_name["EdgeControls.valueUse"]
    indirect = by_name["EdgeControls.nativeIndirect"]
    checks = {
        "type_only_not_dependency": admitted not in typed["type_dependencies"] + typed["value_dependencies"],
        "value_use_dependency": admitted in used["value_dependencies"],
        "native_helper_dependency": "EdgeControls.nativeDirect" in indirect["value_dependencies"],
    }
    if not all(checks.values()):
        raise ValueError(f"compiled dependency boundary differs: {checks}")
    return checks


def run_gate(argv: list[str], stream: BinaryIO, output: TextIO) -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--panel",choices=("fixture","upstream","graph"),required=True)
    p.add_argument("--stdout-pin")
    p.add_argument("--source-pin")
    p.add_argument("--environment-pin")
    p.add_argument("--exit-code",type=int)
    a = p.parse_args(argv)
    raw = stream.read(1024*1024+1)
    if not raw or len(raw)>1024*1024:
        raise ValueError("invalid reference stream length")
    result: dict[str, Any]
    if a.panel == "graph":
        result = {"graph":check_fixture_graph([json.loads(line) for line in raw.splitlines()]),
                  "facts_sha256":hashlib.sha256(raw).hexdigest()}
    else:
        if a.exit_code!=0 or not all((a.stdout_pin,a.source_pin,a.environment_pin)):
            raise ValueError("missing successful execution or pin")
        result = check_panel(a.panel,raw,a.stdout_pin,a.source_pin,a.environment_pin)
    output.write(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    if a.panel!="graph":
        expected_includes = 2 if a.panel=="fixture" else 1
        if (result["counts"]!={"INCLUDE":expected_includes,"EXCLUDE":8-expected_includes,"UNKNOWN":0}
                or result["claim_only_counts"]!={"INCLUDE":0,"EXCLUDE":0,"UNKNOWN":8}
                or result["contradictory_clean_observation"]!="CLAIM_OBSERVATION_CONFLICT"
                or result["contradictory_disposition"]!="UNKNOWN"
                or len(result["rows"])!=8
                or not all(row["matches_expected"] for row in result["rows"])):
            raise ValueError("reference expectation differs; retain raw observation")


def main() -> None:
    run_gate(sys.argv[1:],sys.stdin.buffer,sys.stdout)


if __name__ == "__main__":
    main()
