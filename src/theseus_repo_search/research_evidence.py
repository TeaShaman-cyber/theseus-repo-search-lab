"""Offline selection of declarations, not proof verification or corpus admission.

The caller supplies observations authenticated independently of producer claims.
Constructing an observation or matching a digest does not authenticate execution.
No serialized claim is promoted to an observation by this module.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum

from .evidence_class import _is_sorry_axiom

POLICY_VERSION = "declaration-research-selection.v1"


class ProofSystem(str, Enum):
    LEAN4 = "LEAN4"
    METAMATH = "METAMATH"


class Completeness(str, Enum):
    UNKNOWN = "UNKNOWN"
    STATEMENT = "STATEMENT"
    ADMITTED = "ADMITTED"
    COMPLETE = "COMPLETE_RELATIVE_TO_DEPENDENCIES"


class Provenance(str, Enum):
    UNKNOWN = "UNKNOWN"
    HUMAN = "HUMAN"
    AI = "AI"
    HYBRID = "HYBRID"


class Profile(str, Enum):
    STRICT = "STRICT"
    CONDITIONAL = "CONDITIONAL"


class Disposition(str, Enum):
    INCLUDE = "INCLUDE"
    EXCLUDE = "EXCLUDE"
    UNKNOWN = "UNKNOWN"


def _digest(value: str) -> None:
    if re.fullmatch(r"[a-f0-9]{64}", value) is None:
        raise ValueError("expected exact SHA-256 pin")


def _names(values: tuple[str, ...]) -> None:
    if (not isinstance(values, tuple) or len(set(values)) != len(values)
            or any(not name or name.strip() != name for name in values)):
        raise ValueError("invalid axiom names")


@dataclass(frozen=True)
class DeclarationPin:
    artifact_identity: str
    source_revision: str
    declaration: str
    proof_system: ProofSystem
    environment_sha256: str

    def __post_init__(self) -> None:
        _digest(self.artifact_identity)
        _digest(self.environment_sha256)
        if not self.source_revision or not self.declaration or not isinstance(self.proof_system, ProofSystem):
            raise ValueError("incomplete declaration identity")


@dataclass(frozen=True)
class Claim:
    """Descriptive producer claim, never a proof check."""
    completeness: Completeness
    provenance: Provenance
    reference: str | None = None
    reported_checked: bool | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.completeness, Completeness) or not isinstance(self.provenance, Provenance):
            raise TypeError("invalid producer claim")
        if self.reported_checked is not None and type(self.reported_checked) is not bool:
            raise TypeError("invalid reported check")


@dataclass(frozen=True)
class AuditObservation:
    """Caller-authenticated check at exact pin; unknown dependency scope is None.

    Evidence digest identifies an external receipt, not its authenticity.
    Independent reproduction and statement fidelity are separate observations.
    """
    pin: DeclarationPin
    checked: bool
    proof_present: bool | None
    transitive_axioms: tuple[str, ...] | None
    receipt_sha256: str
    independently_reproduced: bool = False
    statement_fidelity_reviewed: bool = False

    def __post_init__(self) -> None:
        _digest(self.receipt_sha256)
        if (type(self.checked) is not bool
                or (self.proof_present is not None and type(self.proof_present) is not bool)
                or type(self.independently_reproduced) is not bool
                or type(self.statement_fidelity_reviewed) is not bool):
            raise ValueError("invalid observation flags")
        if self.transitive_axioms is not None:
            _names(self.transitive_axioms)


@dataclass(frozen=True)
class Policy:
    proof_system: ProofSystem
    profile: Profile
    baseline_axioms: tuple[str, ...] = ()
    extra_axioms: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.proof_system, ProofSystem) or not isinstance(self.profile, Profile):
            raise TypeError("invalid selection profile")
        _names(self.baseline_axioms)
        _names(self.extra_axioms)
        if self.profile == Profile.STRICT and self.extra_axioms:
            raise ValueError("strict profile cannot allow extra axioms")
        if set(self.baseline_axioms) & set(self.extra_axioms):
            raise ValueError("baseline and extra axioms must be disjoint")


@dataclass(frozen=True)
class Decision:
    pin: DeclarationPin
    disposition: Disposition
    reason: str
    claim: Claim | None
    observation: AuditObservation | None


@dataclass(frozen=True)
class Selection:
    policy_version: str
    policy: Policy
    decisions: tuple[Decision, ...]

    @property
    def selected(self) -> tuple[DeclarationPin, ...]:
        return tuple(d.pin for d in self.decisions if d.disposition == Disposition.INCLUDE)

    @property
    def counts(self) -> dict[str, int]:
        return {state.value: sum(d.disposition == state for d in self.decisions) for state in Disposition}


def _verdict(pin: DeclarationPin, claim: Claim | None, audit: AuditObservation | None,
             policy: Policy) -> tuple[Disposition, str]:
    if pin.proof_system != policy.proof_system:
        return Disposition.UNKNOWN, "PROOF_SYSTEM_MISMATCH"
    negative_claim = claim is not None and claim.completeness in (Completeness.STATEMENT, Completeness.ADMITTED)
    if audit is None:
        if negative_claim:
            return Disposition.EXCLUDE, "REPORTED_INCOMPLETE"
        return Disposition.UNKNOWN, "MISSING_OBSERVATION"
    if audit.pin != pin:
        return Disposition.UNKNOWN, "OBSERVATION_PIN_MISMATCH"
    if not audit.checked:
        return Disposition.EXCLUDE, "CHECK_FAILED"
    if audit.proof_present is False:
        return Disposition.EXCLUDE, "NO_PROOF"
    if audit.transitive_axioms is None:
        return Disposition.UNKNOWN, "AXIOM_SCOPE_UNKNOWN"
    if pin.proof_system == ProofSystem.LEAN4 and any(_is_sorry_axiom(x) for x in audit.transitive_axioms):
        return Disposition.EXCLUDE, "ADMITTED_DEPENDENCY"
    if audit.proof_present is None:
        return Disposition.UNKNOWN, "PROOF_PRESENCE_UNKNOWN"
    if negative_claim:
        return Disposition.UNKNOWN, "CLAIM_OBSERVATION_CONFLICT"
    extra = set(audit.transitive_axioms) - set(policy.baseline_axioms)
    if extra:
        if policy.profile != Profile.CONDITIONAL or not extra.issubset(policy.extra_axioms):
            return Disposition.EXCLUDE, "EXTRA_AXIOM"
        return Disposition.INCLUDE, "CONDITIONAL_AXIOMS"
    return Disposition.INCLUDE, "BASELINE_AXIOMS"


def select_declarations(
    population: Sequence[DeclarationPin],
    claims: Mapping[DeclarationPin, Claim],
    observations: Mapping[DeclarationPin, AuditObservation],
    policy: Policy,
) -> Selection:
    """Select a fixed population under explicit policy; never alter search results.

    Observations must originate from a separate authenticated verifier path.
    Legacy claims alone are insufficient. Preserve input order for replay.
    """
    if len(set(population)) != len(population):
        raise ValueError("duplicate declaration in population")
    return Selection(POLICY_VERSION, policy, tuple(
        Decision(pin, *_verdict(pin, claims.get(pin), observations.get(pin), policy),
                 claims.get(pin), observations.get(pin))
        for pin in population
    ))
