"""Research-only replay of externally reported edge cases using our own gates.

Fixture pins are not accepted corpus identities or execution attestations.
The caller must independently verify actual runner and source provenance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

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


def check_panel(panel: str, raw: bytes, stdout_pin: str, source_pin: str,
                environment_pin: str) -> dict[str, Any]:
    expected = FIXTURE if panel == "fixture" else {
        name: "EXTRA_AXIOM" if count else "BASELINE_AXIOMS" for name, count in UPSTREAM.items()
    }
    reports = extract_exact_axiom_reports(
        raw, expected_declarations=tuple(expected), exit_code=0,
        expected_stdout_sha256=stdout_pin,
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
    ).decisions[0].reason
    rows = []
    for decision in selected.decisions:
        name = decision.pin.declaration
        ax = observations[decision.pin].transitive_axioms
        assert ax is not None
        rows.append({"declaration":name, "axioms":list(ax),
                     "reason":decision.reason, "disposition":decision.disposition.value,
                     "matches_expected":decision.reason == expected[name],
                     "extra_count":len(set(ax)-set(BASELINE)),
                     "reported_extra_count":UPSTREAM.get(name)})
    return {"panel":panel,"scope":"REFERENCE_ONLY_NOT_ACCEPTED_CORPUS",
            "stdout_sha256":stdout_pin,"source_sha256":source_pin,
            "environment_sha256":environment_pin,"counts":selected.counts,
            "claim_only_counts":claim_only.counts,"contradictory_clean_observation":contradictory,
            "rows":rows}


def check_fixture_graph(facts: list[dict[str, Any]]) -> dict[str, bool]:
    by_name = {r["full_name"]:r for r in facts}
    if len(by_name)!=len(facts) or any(r["schema"]!="theseus.lean-semantic-fact.v1"
                                     for r in facts):
        raise ValueError("unexpected fact inventory")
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


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--panel",choices=("fixture","upstream"),required=True)
    p.add_argument("--stdout",type=Path,required=True)
    p.add_argument("--stdout-pin",required=True)
    p.add_argument("--source-pin",required=True)
    p.add_argument("--environment-pin",required=True)
    p.add_argument("--facts",type=Path)
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    if a.stdout.stat().st_size>1024*1024:
        raise ValueError("oversized report")
    result = check_panel(a.panel,a.stdout.read_bytes(),a.stdout_pin,a.source_pin,a.environment_pin)
    if a.facts is not None:
        result["graph"] = check_fixture_graph([json.loads(line) for line in a.facts.read_text().splitlines()])
        result["facts_sha256"] = hashlib.sha256(a.facts.read_bytes()).hexdigest()
    a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    for row in result["rows"]:
        print(row["declaration"],row["reason"],"extra",row["extra_count"],"expected",row["matches_expected"])
    print(result["counts"],result["claim_only_counts"],result["contradictory_clean_observation"])
    if not all(row["matches_expected"] for row in result["rows"]):
        raise ValueError("reference expectation differs; retain raw observation")


if __name__ == "__main__":
    main()
