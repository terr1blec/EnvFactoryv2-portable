"""VesselTrip: emergency-interlock and target-verdict desk for ChemReactorBench.

Fictional offline finite-state bench, session CRB-2026-0720-RX2, vessel RX-2 at
Sable Point Process Works control-room training bench, Buffalo, New York.
Synthetic dimensionless states only: no materials, procedures or operating
parameters.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SESSION = "CRB-2026-0720-RX2"
VESSEL = "RX-2"
ACTOR = "Ilse Brandt"
OPENING_INSTANT = "2026-07-20T14:00:00Z"

InterlockState = Literal["CLEAR", "LATCHED"]
LatchCauseCode = Literal["PRESSURE_FLAG_HIGH", "RELIEF_PATH_OPEN", "OPERATOR_MANUAL"]
ResetReasonCode = Literal["CAUSE_CLEARED", "POST_RELIEF_SETTLE"]
PressureFlag = Literal["LOW", "HIGH"]
ReliefPath = Literal["CLOSED", "OPEN"]
CoolingState = Literal["OFF", "ENGAGED"]
FlowHealth = Literal["FLOW_OK", "FLOW_DEGRADED"]
LatchState = Literal["ACTIVE", "RELEASED", "STALE"]
InletPosition = Literal["SHUT", "OPEN"]

PredicateTerm = Literal[
    "INLET_OPEN",
    "COOLING_FLOW_OK",
    "PRESSURE_FLAG_LOW",
    "RELIEF_PATH_CLOSED",
    "INTERLOCK_CLEAR",
    "LATCH_ACTIVE_IN_SCOPE",
]

ViolationKind = Literal[
    "INLET_POSITION_CHANGED",
    "COOLING_CHANGED",
    "RELIEF_PATH_CHANGED",
    "PRESSURE_FLAG_CHANGED",
    "INTERLOCK_CHANGED",
    "LATCH_CHANGED",
]

HistoryKind = Literal[
    "SEED",
    "LATCH",
    "RESET",
    "LATCH_NOOP",
    "RESET_NOOP",
    "VERIFICATION_FROZEN",
    "NOT_HOLD",
    "POST_TARGET_VIOLATION",
    "POST_TARGET_OBSERVATION",
]

PREDICATE_ORDER: List[str] = [
    "INLET_OPEN",
    "COOLING_FLOW_OK",
    "PRESSURE_FLAG_LOW",
    "RELIEF_PATH_CLOSED",
    "INTERLOCK_CLEAR",
    "LATCH_ACTIVE_IN_SCOPE",
]

VIOLATION_KINDS: List[str] = [
    "INLET_POSITION_CHANGED",
    "COOLING_CHANGED",
    "RELIEF_PATH_CHANGED",
    "PRESSURE_FLAG_CHANGED",
    "INTERLOCK_CHANGED",
    "LATCH_CHANGED",
]

LATCH_CAUSE_CODES: List[str] = [
    "PRESSURE_FLAG_HIGH",
    "RELIEF_PATH_OPEN",
    "OPERATOR_MANUAL",
]

RESET_REASON_CODES: List[str] = ["CAUSE_CLEARED", "POST_RELIEF_SETTLE"]

RECONCILE_KINDS: List[str] = [
    kind for kind in VIOLATION_KINDS if kind != "INTERLOCK_CHANGED"
]

LATCH_STATES: List[str] = ["ACTIVE", "RELEASED", "STALE"]

COOLING_VALUES: List[str] = ["OFF", "ENGAGED/FLOW_OK", "ENGAGED/FLOW_DEGRADED"]

# which frozen evidence value each violation kind is compared against
FROZEN_VALUE_BY_KIND: Dict[str, str] = {
    "INLET_POSITION_CHANGED": "feed.position_after",
    "COOLING_CHANGED": "cooling",
    "RELIEF_PATH_CHANGED": "state.relief_path",
    "PRESSURE_FLAG_CHANGED": "state.pressure_flag",
    "INTERLOCK_CHANGED": "interlock.state",
    "LATCH_CHANGED": "latch",
}

ALLOWED_OBSERVED_VALUES: Dict[str, List[str]] = {
    "INLET_POSITION_CHANGED": ["SHUT", "OPEN"],
    "COOLING_CHANGED": COOLING_VALUES,
    "RELIEF_PATH_CHANGED": ["CLOSED", "OPEN"],
    "PRESSURE_FLAG_CHANGED": ["LOW", "HIGH"],
    "INTERLOCK_CHANGED": ["CLEAR", "LATCHED"],
    "LATCH_CHANGED": LATCH_STATES,
}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


class InterlockRecord(BaseModel):
    """The desk's single mutable interlock fact for the session and vessel."""

    session: str = Field(default=SESSION, description="Always CRB-2026-0720-RX2.")
    vessel: str = Field(default=VESSEL, description="Always RX-2.")
    state: InterlockState = Field(default="CLEAR", description="CLEAR or LATCHED.")
    interlock_revision: str = Field(
        default="RX2-IL-0000",
        description="Stable monotone reference, RX2-IL-0000 upward.",
    )
    interlock_revision_ordinal: int = Field(
        default=0, ge=0, description="Numeric suffix of interlock_revision."
    )
    interlock_state_changed_at: str = Field(
        default=OPENING_INSTANT, description="UTC instant of the last accepted transition."
    )
    last_latch_cause_code: Optional[LatchCauseCode] = Field(
        default=None, description="Cause of the most recent accepted latch."
    )
    current_latch_evidence_reference: Optional[str] = Field(
        default=None, description="notice_reference of the most recent accepted latch."
    )
    history_sequence: int = Field(default=1, ge=1, description="Last history row sequence.")
    last_recorded_at: str = Field(
        default=OPENING_INSTANT, description="UTC instant of the most recent recorded change."
    )
    actor: str = Field(default=ACTOR, description="Signed-in bench operator.")


class InterlockRevision(BaseModel):
    """Immutable snapshot of the interlock at each accepted transition."""

    interlock_revision: str = Field(description="RX2-IL-nnnn.")
    revision_ordinal: int = Field(ge=0, description="Numeric order of the revision.")
    state: InterlockState = Field(description="Interlock state at this revision.")
    changed_at: str = Field(description="UTC instant the revision was minted.")
    history_sequence: int = Field(ge=1, description="History row that produced the revision.")
    causing_action: Literal["SEED", "LATCH", "RESET"] = Field(
        description="Action that minted this revision."
    )
    cause_code: Optional[LatchCauseCode] = Field(
        default=None, description="Latch cause code, null unless LATCH."
    )
    reason_code: Optional[ResetReasonCode] = Field(
        default=None, description="Reset reason code, null unless RESET."
    )


class LatchStalenessNotice(BaseModel):
    """Cross-desk handoff telling VesselInert its latch must go STALE."""

    notice_reference: str = Field(description="RX2-ILN-nnnn presented to VesselInert.")
    session: str = Field(description="CRB-2026-0720-RX2.")
    vessel: str = Field(description="RX-2.")
    interlock_revision: str = Field(description="Revision minted by the issuing latch.")
    latch_reference_expected_stale: Optional[str] = Field(
        default=None, description="Inert latch reference presented at latch time, if any."
    )
    issued_at: str = Field(description="UTC instant of the latch.")
    status: Literal["ISSUED"] = Field(default="ISSUED", description="VesselTrip's own view.")


class PredicateEvaluation(BaseModel):
    """One ordered term of the exact six-term hold predicate."""

    term: PredicateTerm = Field(description="Fixed predicate term code.")
    required_value: str = Field(description="Value the term requires.")
    observed_value: str = Field(description="Value observed in the presented evidence.")
    satisfied: bool = Field(description="Whether the observed value matches the requirement.")
    evidence_reference: str = Field(description="Peer reference supporting the observation.")


class FrozenFeed(BaseModel):
    position_sequence: str = Field(description="Accepted inlet position sequence.")
    position_after: InletPosition = Field(description="Position asserted by that event.")


class FrozenState(BaseModel):
    state_revision: str = Field(description="VesselState revision cited.")
    pressure_flag: PressureFlag = Field(description="Pressure flag at that revision.")
    relief_path: ReliefPath = Field(description="Relief path at that revision.")


class FrozenCooling(BaseModel):
    cooling_revision: str = Field(description="VesselCooling revision cited.")
    cooling_state: CoolingState = Field(description="Loop state at that revision.")
    flow_health: Optional[FlowHealth] = Field(
        default=None, description="Flow health when ENGAGED; null when OFF."
    )


class FrozenLatch(BaseModel):
    latch_reference: str = Field(description="VesselInert latch reference cited.")
    latch_state: LatchState = Field(description="Latch state observed.")
    latch_session: str = Field(description="Session the latch is scoped to.")
    latch_vessel: str = Field(description="Vessel the latch is scoped to.")


class FrozenInterlock(BaseModel):
    interlock_revision: str = Field(description="Own interlock revision at freeze.")
    state: InterlockState = Field(description="Own interlock state at freeze.")


class FrozenEvidence(BaseModel):
    feed: FrozenFeed = Field(description="Pinned feed facts.")
    state: FrozenState = Field(description="Pinned state facts.")
    cooling: FrozenCooling = Field(description="Pinned cooling facts.")
    latch: FrozenLatch = Field(description="Pinned latch facts.")
    interlock: FrozenInterlock = Field(description="Pinned own interlock facts.")
    sample_references: List[str] = Field(
        default_factory=list, description="Sealed telemetry samples cited."
    )


class PostTargetViolation(BaseModel):
    """Append-only evidence that a coupled flag changed after the freeze."""

    violation_sequence: int = Field(ge=1, description="Monotone within the verdict.")
    kind: ViolationKind = Field(description="Which coupled fact changed.")
    occurred_reference: str = Field(description="Peer or own reference evidencing the change.")
    observed_value: str = Field(description="Changed value in the shared code set.")
    frozen_value: str = Field(description="Corresponding value from the frozen evidence.")
    recorded_at: str = Field(description="UTC instant recorded.")
    recorded_against_interlock_revision: str = Field(
        description="Own interlock revision when recorded."
    )
    later_reversed: bool = Field(
        default=False, description="True once a later observation shows the frozen value again."
    )


class TargetVerdict(BaseModel):
    """The single frozen HOLD_VERIFIED record for the case and vessel."""

    verdict_reference: str = Field(description="RX2-TV-0001.")
    session: str = Field(description="CRB-2026-0720-RX2.")
    vessel: str = Field(description="RX-2.")
    verdict: Literal["HOLD_VERIFIED"] = Field(description="Only HOLD_VERIFIED is frozen.")
    status: Literal["FROZEN", "INVALIDATED"] = Field(description="FROZEN or INVALIDATED.")
    frozen_at: str = Field(description="UTC instant the verdict was frozen.")
    invalidated_at: Optional[str] = Field(
        default=None, description="UTC instant of the first violating change."
    )
    frozen_interlock_revision: str = Field(description="Own interlock revision cited at freeze.")
    predicate_evaluations: List[PredicateEvaluation] = Field(
        default_factory=list, description="Ordered six predicate rows."
    )
    frozen_evidence: FrozenEvidence = Field(description="Pinned evidence.")
    violations: List[PostTargetViolation] = Field(
        default_factory=list, description="Ordered violation rows."
    )


class TripHistoryEntry(BaseModel):
    """One ordered append-only row of the desk's log."""

    history_sequence: int = Field(ge=1, description="Increases by one from 1.")
    kind: HistoryKind = Field(description="Row kind.")
    occurred_at: str = Field(description="UTC instant from the bench clock.")
    actor: str = Field(default=ACTOR, description="Ilse Brandt.")
    interlock_revision_before: Optional[str] = Field(
        default=None, description="Revision before the call; null for SEED."
    )
    interlock_revision_after: Optional[str] = Field(
        default=None, description="Revision after the call."
    )
    mutated: bool = Field(description="True only if recorded state actually changed.")
    reason_code: Optional[str] = Field(default=None, description="Machine code for the row.")
    reason_text: str = Field(default="", description="Short English description.")
    evidence_summary: str = Field(default="", description="Compact presented-evidence summary.")
    verdict_reference: Optional[str] = Field(
        default=None, description="Verdict reference on verification and post-target rows."
    )
    failing_predicate_codes: List[str] = Field(
        default_factory=list, description="Ordered failing terms on NOT_HOLD rows."
    )


class PresentedEvidenceLedger(BaseModel):
    """The value asserted for each exact peer reference, so contradictions are refused."""

    peer_kind: Literal["state", "cooling", "feed", "sample"] = Field(
        description="Which peer desk the reference belongs to; only immutable revision-pinned evidence."
    )
    reference: str = Field(description="Exact peer revision, sequence, latch or sample reference.")
    observed_value: str = Field(description="Normalized value asserted for that reference.")
    recorded_at: str = Field(description="UTC instant first seen.")


class MainModel(BaseModel):
    """Complete VesselTrip state for the bench."""

    current_time: str = Field(
        default=OPENING_INSTANT, description="Bench clock as an ISO-8601 UTC instant."
    )
    session: str = Field(default=SESSION, description="Bench session identifier.")
    vessel: str = Field(default=VESSEL, description="Vessel identifier.")
    interlock: InterlockRecord = Field(
        default_factory=InterlockRecord, description="The desk's mutable interlock fact."
    )
    interlock_revisions: Dict[str, InterlockRevision] = Field(
        default_factory=dict, description="Immutable interlock revision snapshots."
    )
    staleness_notices: Dict[str, LatchStalenessNotice] = Field(
        default_factory=dict, description="Issued latch-staleness notices by reference."
    )
    notice_sequence: int = Field(default=0, ge=0, description="Last issued notice number.")
    target_verdict: Optional[TargetVerdict] = Field(
        default=None, description="The single frozen verdict, or null."
    )
    trip_history: List[TripHistoryEntry] = Field(
        default_factory=list, description="Append-only ordered history."
    )
    evidence_ledger: List[PresentedEvidenceLedger] = Field(
        default_factory=list, description="Asserted value per presented peer reference."
    )


def _opening_state() -> dict:
    """The opening world at 2026-07-20T14:00:00Z."""
    seed_row = TripHistoryEntry(
        history_sequence=1,
        kind="SEED",
        occurred_at=OPENING_INSTANT,
        actor=ACTOR,
        interlock_revision_before=None,
        interlock_revision_after="RX2-IL-0000",
        mutated=True,
        reason_code="BENCH_OPENED",
        reason_text="Interlock seeded CLEAR for the opening bench state.",
        evidence_summary=(
            "session CRB-2026-0720-RX2, vessel RX-2, opening instant 2026-07-20T14:00:00Z"
        ),
        verdict_reference=None,
        failing_predicate_codes=[],
    )
    seed_rev = InterlockRevision(
        interlock_revision="RX2-IL-0000",
        revision_ordinal=0,
        state="CLEAR",
        changed_at=OPENING_INSTANT,
        history_sequence=1,
        causing_action="SEED",
        cause_code=None,
        reason_code=None,
    )
    return {
        "current_time": OPENING_INSTANT,
        "session": SESSION,
        "vessel": VESSEL,
        "interlock": InterlockRecord(
            session=SESSION,
            vessel=VESSEL,
            state="CLEAR",
            interlock_revision="RX2-IL-0000",
            interlock_revision_ordinal=0,
            interlock_state_changed_at=OPENING_INSTANT,
            last_latch_cause_code=None,
            current_latch_evidence_reference=None,
            history_sequence=1,
            last_recorded_at=OPENING_INSTANT,
            actor=ACTOR,
        ),
        "interlock_revisions": {"RX2-IL-0000": seed_rev},
        "staleness_notices": {},
        "notice_sequence": 0,
        "target_verdict": None,
        "trip_history": [seed_row],
        "evidence_ledger": [],
    }


AUTHORING_POLICY = {
    "seed": ["/interlock", "/trip_history"],
    "advance": ["/current_time"],
    "protected": [
        "/interlock/interlock_revision",
        "/interlock/interlock_revision_ordinal",
        "/interlock/history_sequence",
        "/interlock_revisions",
        "/staleness_notices",
        "/notice_sequence",
        "/target_verdict",
        "/evidence_ledger",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits."""
    inter = after.get("interlock") or {}
    if inter.get("session") != SESSION or inter.get("vessel") != VESSEL:
        raise ValueError(
            "interlock/session and interlock/vessel must stay "
            f"'{SESSION}' and '{VESSEL}'; got '{inter.get('session')}' / '{inter.get('vessel')}'"
        )
    if inter.get("state") not in ("CLEAR", "LATCHED"):
        raise ValueError(
            f"interlock/state must be CLEAR or LATCHED; got '{inter.get('state')}'"
        )
    if inter.get("actor") != ACTOR:
        raise ValueError(
            f"interlock/actor must stay '{ACTOR}'; got '{inter.get('actor')}'"
        )
    revs = after.get("interlock_revisions") or {}
    current = inter.get("interlock_revision")
    if revs:
        if current not in revs:
            raise ValueError(
                f"interlock/interlock_revision '{current}' has no matching "
                "interlock_revisions entry; add the revision snapshot or cite an existing one"
            )
        if revs[current].get("state") != inter.get("state"):
            raise ValueError(
                f"interlock_revisions/{current}/state '{revs[current].get('state')}' "
                f"disagrees with interlock/state '{inter.get('state')}'; make them equal"
            )
    hist = after.get("trip_history") or []
    seqs = [row.get("history_sequence") for row in hist]
    if seqs != list(range(1, len(seqs) + 1)):
        raise ValueError(
            "trip_history must keep contiguous history_sequence values starting at 1; got "
            f"{seqs}"
        )
    if hist and hist[-1].get("history_sequence") != inter.get("history_sequence"):
        raise ValueError(
            "interlock/history_sequence must equal the last trip_history row; expected "
            f"{hist[-1].get('history_sequence')}, got '{inter.get('history_sequence')}'"
        )
    verdict = after.get("target_verdict")
    if verdict is not None:
        if verdict.get("verdict") != "HOLD_VERIFIED":
            raise ValueError(
                "target_verdict/verdict must be HOLD_VERIFIED; NOT_HOLD is never frozen"
            )
        if verdict.get("status") not in ("FROZEN", "INVALIDATED"):
            raise ValueError(
                "target_verdict/status must be FROZEN or INVALIDATED; got "
                f"'{verdict.get('status')}'"
            )
        if verdict.get("status") == "INVALIDATED" and not verdict.get("invalidated_at"):
            raise ValueError(
                "target_verdict/invalidated_at must be set once status is INVALIDATED"
            )
        if verdict.get("status") == "FROZEN" and verdict.get("violations"):
            raise ValueError(
                "target_verdict/violations must be empty while status is FROZEN; "
                "any violation requires INVALIDATED"
            )
        terms = [row.get("term") for row in verdict.get("predicate_evaluations") or []]
        if terms != PREDICATE_ORDER:
            raise ValueError(
                "target_verdict/predicate_evaluations must list exactly "
                f"{PREDICATE_ORDER}; got {terms}"
            )
        before_verdict = before.get("target_verdict") or {}
        if before_verdict and before_verdict.get("status") == "INVALIDATED":
            if verdict.get("status") != "INVALIDATED":
                raise ValueError(
                    "target_verdict/status cannot return to FROZEN once INVALIDATED"
                )
    notice_seq = after.get("notice_sequence", 0)
    notices = after.get("staleness_notices") or {}
    if notices and len(notices) > notice_seq:
        raise ValueError(
            "notice_sequence must cover every issued staleness notice; expected at least "
            f"{len(notices)}, got '{notice_seq}'"
        )


DATABASE_SCHEMA = [
    InterlockRecord,
    InterlockRevision,
    LatchStalenessNotice,
    PredicateEvaluation,
    FrozenFeed,
    FrozenState,
    FrozenCooling,
    FrozenLatch,
    FrozenInterlock,
    FrozenEvidence,
    PostTargetViolation,
    TargetVerdict,
    TripHistoryEntry,
    PresentedEvidenceLedger,
    MainModel,
]


class VesselTrip:
    """Emergency-interlock and target-verdict desk for bench session CRB-2026-0720-RX2."""

    def __init__(self, config: dict):
        merged = _opening_state()
        merged.update(config or {})
        self.config = MainModel(**merged)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _scope_check(self, session: str, vessel: str):
        if session != SESSION:
            return _err(
                "SCOPE_MISMATCH",
                f"This desk serves session {SESSION} on vessel {VESSEL} only.",
                "session",
            )
        if vessel != VESSEL:
            return _err(
                "SCOPE_MISMATCH",
                f"This desk serves session {SESSION} on vessel {VESSEL} only.",
                "vessel",
            )
        return None

    def _mint_revision(self, state: str, action: str, cause=None, reason=None) -> InterlockRevision:
        ordinal = self.config.interlock.interlock_revision_ordinal + 1
        return InterlockRevision(
            interlock_revision=f"RX2-IL-{ordinal:04d}",
            revision_ordinal=ordinal,
            state=state,  # type: ignore[arg-type]
            changed_at=self.config.current_time,
            history_sequence=1,
            causing_action=action,  # type: ignore[arg-type]
            cause_code=cause,
            reason_code=reason,
        )

    def _store_revision(self, rev: InterlockRevision, history_sequence: int) -> InterlockRevision:
        rev.history_sequence = history_sequence
        self.config.interlock_revisions[rev.interlock_revision] = rev
        inter = self.config.interlock
        inter.state = rev.state
        inter.interlock_revision = rev.interlock_revision
        inter.interlock_revision_ordinal = rev.revision_ordinal
        inter.interlock_state_changed_at = rev.changed_at
        return rev

    def _append_history(
        self,
        kind: str,
        *,
        reason_code: Optional[str] = None,
        reason_text: str = "",
        evidence_summary: str = "",
        mutated: bool = False,
        interlock_revision_before: Optional[str] = None,
        interlock_revision_after: Optional[str] = None,
        verdict_reference: Optional[str] = None,
        failing_predicate_codes: Optional[List[str]] = None,
    ) -> TripHistoryEntry:
        seq = len(self.config.trip_history) + 1
        row = TripHistoryEntry(
            history_sequence=seq,
            kind=kind,  # type: ignore[arg-type]
            occurred_at=self.config.current_time,
            actor=ACTOR,
            interlock_revision_before=interlock_revision_before,
            interlock_revision_after=interlock_revision_after,
            mutated=mutated,
            reason_code=reason_code,
            reason_text=reason_text,
            evidence_summary=evidence_summary,
            verdict_reference=verdict_reference,
            failing_predicate_codes=failing_predicate_codes or [],
        )
        self.config.trip_history.append(row)
        self.config.interlock.history_sequence = seq
        self.config.interlock.last_recorded_at = self.config.current_time
        return row

    def _ledger_conflict(self, entries: List[Tuple[str, str, str]]) -> Optional[dict]:
        """Refuse a reused peer reference that is asserted with a different value."""
        for peer_kind, reference, value in entries:
            for row in self.config.evidence_ledger:
                if (
                    row.peer_kind == peer_kind
                    and row.reference == reference
                    and row.observed_value != value
                ):
                    return _err(
                        "CONTRADICTORY_EVIDENCE",
                        f"{peer_kind} reference '{reference}' was already presented as "
                        f"'{row.observed_value}'; it cannot be re-presented as '{value}'",
                        peer_kind,
                    )
        return None

    def _ledger_write(self, entries: List[Tuple[str, str, str]]) -> None:
        for peer_kind, reference, value in entries:
            seen = any(
                row.peer_kind == peer_kind and row.reference == reference
                for row in self.config.evidence_ledger
            )
            if not seen:
                self.config.evidence_ledger.append(
                    PresentedEvidenceLedger(
                        peer_kind=peer_kind,  # type: ignore[arg-type]
                        reference=reference,
                        observed_value=value,
                        recorded_at=self.config.current_time,
                    )
                )

    def _interlock_readback(self) -> dict:
        inter = self.config.interlock
        verdict = self.config.target_verdict
        latched = inter.state == "LATCHED"
        notice = None
        if inter.current_latch_evidence_reference:
            stored = self.config.staleness_notices.get(inter.current_latch_evidence_reference)
            if stored is not None:
                notice = stored.model_dump(mode="json")
        if latched:
            inlet_perm = {
                "status": "DENIED",
                "allowed": False,
                "reason_code": "INTERLOCK_LATCHED",
                "reason_text": "interlock LATCHED blocks inlet admission",
            }
            cool_perm = {
                "status": "DENIED",
                "allowed": False,
                "reason_code": "INTERLOCK_LATCHED",
                "reason_text": "interlock LATCHED blocks cooling disengagement",
            }
        else:
            inlet_perm = {
                "status": "ADVISORY_CLEAR",
                "allowed": True,
                "reason_code": None,
                "reason_text": (
                    "interlock CLEAR; VesselFeed still re-checks the inert latch and pressure flag"
                ),
            }
            cool_perm = {
                "status": "ALLOWED",
                "allowed": True,
                "reason_code": None,
                "reason_text": "interlock CLEAR",
            }
        return {
            "session": inter.session,
            "vessel": inter.vessel,
            "state": inter.state,
            "interlock_revision": inter.interlock_revision,
            "interlock_state_changed_at": inter.interlock_state_changed_at,
            "last_latch_cause_code": inter.last_latch_cause_code,
            "current_latch_evidence_reference": inter.current_latch_evidence_reference,
            "latest_staleness_notice": notice,
            "inlet_admission_permission": inlet_perm,
            "cooling_disengage_permission": cool_perm,
            "target_verification_available": verdict is None,
            "verdict_status": verdict.status if verdict else None,
            "verdict_reference": verdict.verdict_reference if verdict else None,
            "last_history_sequence": inter.history_sequence,
        }

    def _verdict_dump(self) -> Optional[dict]:
        verdict = self.config.target_verdict
        if verdict is None:
            return None
        return verdict.model_dump(mode="json")

    def _record_own_interlock_violation(self, action: str, revision_before: str):
        """Append revision-keyed INTERLOCK_CHANGED evidence for every own transition after a freeze."""
        verdict = self.config.target_verdict
        if verdict is None:
            return None
        frozen_value = verdict.frozen_evidence.interlock.state
        observed_value = self.config.interlock.state
        current_revision = self.config.interlock.interlock_revision
        reversed_sequence = None
        if frozen_value == observed_value:
            # A transition back to the frozen value is still a post-target change: it stays
            # recorded, and it marks the matching unreversed violation as later_reversed.
            for existing in reversed(verdict.violations):
                if existing.kind == "INTERLOCK_CHANGED" and not existing.later_reversed:
                    reversed_sequence = existing.violation_sequence
                    existing.later_reversed = True
                    break
        seq = len(verdict.violations) + 1
        violation = PostTargetViolation(
            violation_sequence=seq,
            kind="INTERLOCK_CHANGED",
            occurred_reference=current_revision,
            observed_value=observed_value,
            frozen_value=frozen_value,
            recorded_at=self.config.current_time,
            recorded_against_interlock_revision=current_revision,
            later_reversed=False,
        )
        verdict.violations.append(violation)
        if verdict.status == "FROZEN":
            verdict.status = "INVALIDATED"
            verdict.invalidated_at = self.config.current_time
        if reversed_sequence is not None:
            reason_text = (
                f"interlock {action} returned the state to the frozen value {frozen_value} after "
                f"the target verdict was frozen; violation {reversed_sequence} is marked "
                "later_reversed and the verdict stays INVALIDATED"
            )
        else:
            reason_text = (
                f"interlock {action} changed {frozen_value} to {observed_value} after the target "
                "verdict was frozen"
            )
        self._append_history(
            "POST_TARGET_VIOLATION",
            interlock_revision_before=revision_before,
            interlock_revision_after=current_revision,
            mutated=True,
            reason_code="INTERLOCK_CHANGED",
            reason_text=reason_text,
            evidence_summary=f"own interlock revision {current_revision}",
            verdict_reference=verdict.verdict_reference,
            failing_predicate_codes=[],
        )
        return violation.model_dump(mode="json")

    def _issue_notice(self, rev: InterlockRevision, latch_reference: Optional[str]) -> LatchStalenessNotice:
        self.config.notice_sequence += 1
        reference = f"RX2-ILN-{self.config.notice_sequence:04d}"
        notice = LatchStalenessNotice(
            notice_reference=reference,
            session=SESSION,
            vessel=VESSEL,
            interlock_revision=rev.interlock_revision,
            latch_reference_expected_stale=latch_reference,
            issued_at=self.config.current_time,
            status="ISSUED",
        )
        self.config.staleness_notices[reference] = notice
        return notice

    def _parse_state_evidence(self, evidence, field_name: str):
        if not isinstance(evidence, dict):
            return None, _err(
                "MALFORMED_EVIDENCE",
                f"{field_name} must be an object with state_revision, pressure_flag "
                "(LOW or HIGH) and relief_path (CLOSED or OPEN).",
                field_name,
            )
        state_revision = evidence.get("state_revision")
        pressure_flag = evidence.get("pressure_flag")
        relief_path = evidence.get("relief_path")
        flow_health = evidence.get("flow_health")
        if not isinstance(state_revision, str):
            return None, _err(
                "MALFORMED_EVIDENCE",
                f"{field_name}/state_revision must be the VesselState revision string.",
                "state_revision",
            )
        if not isinstance(pressure_flag, str) or pressure_flag not in ("LOW", "HIGH"):
            return None, _err(
                "MALFORMED_EVIDENCE",
                f"{field_name}/pressure_flag must be LOW or HIGH; got {pressure_flag!r}.",
                "pressure_flag",
            )
        if not isinstance(relief_path, str) or relief_path not in ("CLOSED", "OPEN"):
            return None, _err(
                "MALFORMED_EVIDENCE",
                f"{field_name}/relief_path must be CLOSED or OPEN; got {relief_path!r}.",
                "relief_path",
            )
        if flow_health is not None and (
            not isinstance(flow_health, str) or flow_health not in ("FLOW_OK", "FLOW_DEGRADED")
        ):
            return None, _err(
                "MALFORMED_EVIDENCE",
                f"{field_name}/flow_health must be FLOW_OK or FLOW_DEGRADED when supplied; "
                f"got {flow_health!r}.",
                "flow_health",
            )
        return {
            "state_revision": state_revision,
            "pressure_flag": pressure_flag,
            "relief_path": relief_path,
            "flow_health": flow_health,
        }, None

    def _evidence_summary(self, ev: dict) -> str:
        parts = [
            f"state_revision {ev['state_revision']}",
            f"pressure_flag {ev['pressure_flag']}",
            f"relief_path {ev['relief_path']}",
        ]
        if ev.get("flow_health"):
            parts.append(f"flow_health {ev['flow_health']}")
        return ", ".join(parts)

    @tool
    def get_interlock(self, session: str, vessel: str) -> dict:
        """Read the current RX-2 interlock fact and the permissions derived from it.

        Returns the authoritative interlock state and revision that VesselFeed pins as
        trip_revision and VesselCooling pins as interlock_revision, the latest issued
        latch-staleness notice reference, and both action permissions recomputed from
        state on every call. Pure read: no revision, history row or verdict changes.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.

        Returns:
            The interlock readback with state, interlock_revision, last_latch_cause_code,
            latest_staleness_notice, inlet_admission_permission,
            cooling_disengage_permission, target_verification_available and
            verdict_status.
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        return self._interlock_readback()

    @tool
    def latch_interlock(
        self,
        session: str,
        vessel: str,
        cause_code: Literal["PRESSURE_FLAG_HIGH", "RELIEF_PATH_OPEN", "OPERATOR_MANUAL"],
        state_evidence: Dict[str, str],
        latch_reference: Optional[str] = None,
    ) -> dict:
        """Latch the RX-2 interlock from presented VesselState evidence and a cause code.

        Mints one new interlock_revision, issues the staleness notice VesselInert must
        apply, and withdraws both published permissions. Already LATCHED is logged as a
        LATCH_NOOP with mutated false. Presenting evidence that contradicts the cause is
        refused and mutates nothing. If a target verdict is already frozen, an
        INTERLOCK_CHANGED violation is appended and the verdict becomes INVALIDATED.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            cause_code: PRESSURE_FLAG_HIGH, RELIEF_PATH_OPEN or OPERATOR_MANUAL.
            state_evidence: Object with state_revision, pressure_flag (LOW or HIGH),
                relief_path (CLOSED or OPEN) and optional flow_health.
            latch_reference: Optional VesselInert latch reference under which the trip
                occurred; recorded on the notice, never applied to another desk.

        Returns:
            outcome plus the complete interlock readback, the issued staleness_notice
            whose notice_reference goes to VesselInert as interlock_evidence, any
            post_target_violation, history_sequence and the resulting verdict.
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        if not isinstance(cause_code, str) or cause_code not in LATCH_CAUSE_CODES:
            return _err(
                "INVALID_CAUSE_CODE",
                "cause_code must be PRESSURE_FLAG_HIGH, RELIEF_PATH_OPEN, or OPERATOR_MANUAL.",
                "cause_code",
            )
        evidence, bad = self._parse_state_evidence(state_evidence, "state_evidence")
        if bad:
            return bad
        if latch_reference is not None and not isinstance(latch_reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "latch_reference must be the VesselInert latch reference string when supplied.",
                "latch_reference",
            )
        inter = self.config.interlock
        summary = self._evidence_summary(evidence)
        if inter.state == "LATCHED":
            row = self._append_history(
                "LATCH_NOOP",
                reason_code="ALREADY_LATCHED",
                reason_text=(
                    "interlock already LATCHED; no new revision was minted and the outstanding "
                    "staleness notice is unchanged"
                ),
                evidence_summary=summary,
                mutated=False,
                interlock_revision_before=inter.interlock_revision,
                interlock_revision_after=inter.interlock_revision,
            )
            return {
                "outcome": "LATCH_NOOP",
                "mutated": False,
                "interlock": self._interlock_readback(),
                "staleness_notice": (
                    self.config.staleness_notices[
                        inter.current_latch_evidence_reference
                    ].model_dump(mode="json")
                    if inter.current_latch_evidence_reference
                    else None
                ),
                "post_target_violation": None,
                "history_sequence": row.history_sequence,
                "verdict": self._verdict_dump(),
            }
        if cause_code == "PRESSURE_FLAG_HIGH" and evidence["pressure_flag"] != "HIGH":
            return _err(
                "CAUSE_EVIDENCE_MISMATCH",
                "cause PRESSURE_FLAG_HIGH requires presented pressure_flag HIGH; "
                f"{evidence['pressure_flag']} was presented",
                "pressure_flag",
            )
        if cause_code == "RELIEF_PATH_OPEN" and evidence["relief_path"] != "OPEN":
            return _err(
                "CAUSE_EVIDENCE_MISMATCH",
                "cause RELIEF_PATH_OPEN requires presented relief_path OPEN; "
                f"{evidence['relief_path']} was presented",
                "relief_path",
            )
        entries = [
            (
                "state",
                evidence["state_revision"],
                f"{evidence['pressure_flag']}/{evidence['relief_path']}",
            )
        ]
        conflict = self._ledger_conflict(entries)
        if conflict:
            return conflict
        revision_before = inter.interlock_revision
        rev = self._mint_revision("LATCHED", "LATCH", cause=cause_code)
        row = self._append_history(
            "LATCH",
            reason_code=cause_code,
            reason_text=(
                f"interlock latched for cause {cause_code}; inlet admission and cooling "
                "disengagement are withdrawn and the inert latch must go STALE"
            ),
            evidence_summary=summary,
            mutated=True,
            interlock_revision_before=revision_before,
            interlock_revision_after=rev.interlock_revision,
        )
        self._store_revision(rev, row.history_sequence)
        notice = self._issue_notice(rev, latch_reference)
        inter.last_latch_cause_code = cause_code
        inter.current_latch_evidence_reference = notice.notice_reference
        self._ledger_write(entries)
        violation = self._record_own_interlock_violation("LATCH", revision_before)
        return {
            "outcome": "LATCHED",
            "mutated": True,
            "interlock": self._interlock_readback(),
            "staleness_notice": notice.model_dump(mode="json"),
            "post_target_violation": violation,
            "history_sequence": row.history_sequence,
            "verdict": self._verdict_dump(),
        }

    @tool
    def reset_interlock(
        self,
        session: str,
        vessel: str,
        settled_evidence: Dict[str, str],
        reason_code: Literal["CAUSE_CLEARED", "POST_RELIEF_SETTLE"],
    ) -> dict:
        """Reset the RX-2 interlock from LATCHED to CLEAR once the presented cause has settled.

        Refused without any mutation while the presented evidence still shows pressure flag
        HIGH or relief path OPEN; VesselState must settle both first. Already CLEAR is logged
        as a RESET_NOOP with mutated false. Reset restores both permissions but never clears
        the staleness notice or VesselInert's latch, so re-admission needs a fresh latch
        grant. A frozen verdict is invalidated by any accepted reset.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            settled_evidence: Object with state_revision, pressure_flag (LOW or HIGH),
                relief_path (CLOSED or OPEN) and optional cooling_revision / flow_health.
            reason_code: CAUSE_CLEARED or POST_RELIEF_SETTLE.

        Returns:
            outcome plus the complete interlock readback, the reason the reset was accepted,
            history_sequence, any post_target_violation and the resulting verdict.
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        if not isinstance(reason_code, str) or reason_code not in RESET_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "reason_code must be CAUSE_CLEARED or POST_RELIEF_SETTLE.",
                "reason_code",
            )
        if not isinstance(settled_evidence, dict):
            return _err(
                "MALFORMED_EVIDENCE",
                "settled_evidence must be an object with state_revision, pressure_flag and "
                "relief_path.",
                "settled_evidence",
            )
        cooling_revision = settled_evidence.get("cooling_revision")
        if cooling_revision is not None and not isinstance(cooling_revision, str):
            return _err(
                "MALFORMED_EVIDENCE",
                "settled_evidence/cooling_revision must be the VesselCooling revision string "
                "when supplied.",
                "cooling_revision",
            )
        evidence, bad = self._parse_state_evidence(settled_evidence, "settled_evidence")
        if bad:
            return bad
        inter = self.config.interlock
        summary = self._evidence_summary(evidence)
        if cooling_revision:
            summary = f"{summary}, cooling_revision {cooling_revision}"
        if inter.state != "LATCHED":
            row = self._append_history(
                "RESET_NOOP",
                reason_code="ALREADY_CLEAR",
                reason_text=(
                    "interlock already CLEAR; no new revision was minted and the inert latch "
                    "still needs a fresh grant from VesselInert"
                ),
                evidence_summary=summary,
                mutated=False,
                interlock_revision_before=inter.interlock_revision,
                interlock_revision_after=inter.interlock_revision,
            )
            return {
                "outcome": "RESET_NOOP",
                "mutated": False,
                "interlock": self._interlock_readback(),
                "post_target_violation": None,
                "history_sequence": row.history_sequence,
                "verdict": self._verdict_dump(),
            }
        if evidence["pressure_flag"] == "HIGH":
            return _err(
                "RESET_PRESSURE_HIGH",
                "relief evidence shows pressure_flag HIGH; VesselState must return the band to "
                "NOMINAL and the flag to LOW before the interlock can be reset",
                "pressure_flag",
            )
        if evidence["relief_path"] == "OPEN":
            return _err(
                "RESET_RELIEF_OPEN",
                "relief path is OPEN; VesselState must reset it to CLOSED before the interlock "
                "can be reset",
                "relief_path",
            )
        entries = [
            (
                "state",
                evidence["state_revision"],
                f"{evidence['pressure_flag']}/{evidence['relief_path']}",
            )
        ]
        if cooling_revision and evidence.get("flow_health"):
            # Normalize the cooling assertion exactly as verify_target_hold does, so one
            # immutable cooling revision cannot be asserted as 'FLOW_OK' here and as
            # 'ENGAGED/FLOW_OK' there (which would block the one-time verification).
            entries.append(
                ("cooling", cooling_revision, f"ENGAGED/{evidence['flow_health']}")
            )
        conflict = self._ledger_conflict(entries)
        if conflict:
            return conflict
        revision_before = inter.interlock_revision
        rev = self._mint_revision("CLEAR", "RESET", reason=reason_code)
        row = self._append_history(
            "RESET",
            reason_code=reason_code,
            reason_text=(
                f"interlock reset for reason {reason_code}; permissions restored but the inert "
                "latch remains STALE until VesselInert re-establishes it"
            ),
            evidence_summary=summary,
            mutated=True,
            interlock_revision_before=revision_before,
            interlock_revision_after=rev.interlock_revision,
        )
        self._store_revision(rev, row.history_sequence)
        self._ledger_write(entries)
        violation = self._record_own_interlock_violation("RESET", revision_before)
        return {
            "outcome": "RESET",
            "mutated": True,
            "interlock": self._interlock_readback(),
            "post_target_violation": violation,
            "history_sequence": row.history_sequence,
            "verdict": self._verdict_dump(),
        }

    def _parse_peer_facts(self, peer_facts):
        if not isinstance(peer_facts, dict):
            return None, _err(
                "MALFORMED_PEER_FACTS",
                "peer_facts must be an object carrying the presented feed, state, cooling, latch "
                "and interlock facts.",
                "peer_facts",
            )
        for key in (
            "position_sequence",
            "state_revision",
            "cooling_revision",
            "latch_reference",
            "latch_session",
            "latch_vessel",
            "interlock_revision",
        ):
            if not isinstance(peer_facts.get(key), str):
                return None, _err(
                    "MALFORMED_PEER_FACTS",
                    f"peer_facts/{key} must be the presenting desk's reference string.",
                    key,
                )
        closed_sets = (
            ("position_after", ("SHUT", "OPEN")),
            ("pressure_flag", ("LOW", "HIGH")),
            ("relief_path", ("CLOSED", "OPEN")),
            ("cooling_state", ("OFF", "ENGAGED")),
            ("latch_state", ("ACTIVE", "RELEASED", "STALE")),
        )
        for key, allowed in closed_sets:
            value = peer_facts.get(key)
            if not isinstance(value, str) or value not in allowed:
                return None, _err(
                    "MALFORMED_PEER_FACTS",
                    f"peer_facts/{key} must be one of {', '.join(allowed)}; got {value!r}.",
                    key,
                )
        flow_health = peer_facts.get("flow_health")
        if peer_facts["cooling_state"] == "ENGAGED":
            if not isinstance(flow_health, str) or flow_health not in (
                "FLOW_OK",
                "FLOW_DEGRADED",
            ):
                return None, _err(
                    "MALFORMED_PEER_FACTS",
                    "peer_facts/flow_health must be FLOW_OK or FLOW_DEGRADED when "
                    f"cooling_state is ENGAGED; got {flow_health!r}.",
                    "flow_health",
                )
        else:
            if flow_health is not None:
                return None, _err(
                    "MALFORMED_PEER_FACTS",
                    "peer_facts/flow_health must be omitted when cooling_state is OFF.",
                    "flow_health",
                )
        return {
            "position_sequence": peer_facts["position_sequence"],
            "position_after": peer_facts["position_after"],
            "state_revision": peer_facts["state_revision"],
            "pressure_flag": peer_facts["pressure_flag"],
            "relief_path": peer_facts["relief_path"],
            "cooling_revision": peer_facts["cooling_revision"],
            "cooling_state": peer_facts["cooling_state"],
            "flow_health": flow_health if peer_facts["cooling_state"] == "ENGAGED" else None,
            "latch_reference": peer_facts["latch_reference"],
            "latch_state": peer_facts["latch_state"],
            "latch_session": peer_facts["latch_session"],
            "latch_vessel": peer_facts["latch_vessel"],
            "interlock_revision": peer_facts["interlock_revision"],
        }, None

    def _parse_samples(self, sealed_samples):
        pin_keys = (
            "position_sequence",
            "state_revision",
            "cooling_revision",
            "latch_reference",
            "interlock_revision",
        )
        echo_keys = (
            "inlet_position",
            "pressure_flag",
            "relief_path",
            "cooling_state",
            "latch_state",
            "interlock_state",
        )
        if not isinstance(sealed_samples, list) or not sealed_samples:
            return None, _err(
                "NO_SEALED_SAMPLE",
                "at least one sealed telemetry sample must be cited by the verification.",
                "sealed_samples",
            )
        samples = []
        for index, sample in enumerate(sealed_samples):
            if not isinstance(sample, dict):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}] must be an object with sample_reference, "
                    "pinned_references and echoed.",
                    "sealed_samples",
                )
            reference = sample.get("sample_reference")
            if not isinstance(reference, str):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}]/sample_reference must be the sealed sample string.",
                    "sample_reference",
                )
            pinned = sample.get("pinned_references")
            if not isinstance(pinned, dict):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}]/pinned_references must be an object carrying "
                    f"{', '.join(pin_keys)}.",
                    "pinned_references",
                )
            for key in pin_keys:
                if not isinstance(pinned.get(key), str):
                    return None, _err(
                        "MALFORMED_SEALED_SAMPLES",
                        f"sealed_samples[{index}]/pinned_references/{key} must be the pinned "
                        "reference string.",
                        key,
                    )
            echoed = sample.get("echoed")
            if not isinstance(echoed, dict):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}]/echoed must be an object carrying "
                    f"{', '.join(echo_keys)}.",
                    "echoed",
                )
            for key in echo_keys:
                if not isinstance(echoed.get(key), str):
                    return None, _err(
                        "MALFORMED_SEALED_SAMPLES",
                        f"sealed_samples[{index}]/echoed/{key} must be a shared code string.",
                        key,
                    )
            sample_flow = echoed.get("flow_health")
            if sample_flow is not None and not isinstance(sample_flow, str):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}]/echoed/flow_health must be FLOW_OK, "
                    "FLOW_DEGRADED or null.",
                    "flow_health",
                )
            sample_session = sample.get("session")
            if sample_session is not None and not isinstance(sample_session, str):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}]/session must be the sample's session string when "
                    "supplied.",
                    "session",
                )
            sample_vessel = sample.get("vessel")
            if sample_vessel is not None and not isinstance(sample_vessel, str):
                return None, _err(
                    "MALFORMED_SEALED_SAMPLES",
                    f"sealed_samples[{index}]/vessel must be the sample's vessel string when "
                    "supplied.",
                    "vessel",
                )
            samples.append(
                {
                    "sample_reference": reference,
                    "session": sample_session,
                    "vessel": sample_vessel,
                    "pinned": {key: pinned[key] for key in pin_keys},
                    "echoed": {key: echoed[key] for key in echo_keys},
                    "flow_health": sample_flow,
                }
            )
        return samples, None

    @tool
    def verify_target_hold(
        self,
        session: str,
        vessel: str,
        peer_facts: Dict[str, str],
        sealed_samples: List[Dict[str, Union[str, Dict[str, str]]]],
    ) -> dict:
        """Evaluate the one exact six-term hold predicate and freeze HOLD_VERIFIED when it passes.

        Admissible evidence must be scoped to CRB-2026-0720-RX2 on RX-2, cite at least one
        sealed telemetry sample whose pinned references and echoed flags match the presented
        peer facts, and cite the current interlock revision. All six terms true freezes the
        single RX2-TV-0001 verdict; any failing term returns NOT_HOLD with all six rows and
        consumes no freeze. A second freeze attempt is refused.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            peer_facts: Object with position_sequence, position_after, state_revision,
                pressure_flag, relief_path, cooling_revision, cooling_state, flow_health
                (required when ENGAGED, omitted when OFF), latch_reference, latch_state,
                latch_session, latch_vessel and interlock_revision.
            sealed_samples: Non-empty array of sample objects, each with sample_reference,
                pinned_references (position_sequence, state_revision, cooling_revision,
                latch_reference, interlock_revision) and echoed (inlet_position,
                pressure_flag, relief_path, cooling_state, flow_health, latch_state,
                interlock_state); optional session and vessel scope keys.

        Returns:
            outcome plus the verdict object, all six predicate rows with observed versus
            required values, failing_predicate_codes, history_sequence and
            target_verification_available.
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        facts, bad = self._parse_peer_facts(peer_facts)
        if bad:
            return bad
        samples, bad = self._parse_samples(sealed_samples)
        if bad:
            return bad
        if self.config.target_verdict is not None:
            return _err(
                "VERDICT_ALREADY_FROZEN",
                f"A target verdict is already frozen for {SESSION} on {VESSEL} as "
                f"{self.config.target_verdict.verdict_reference}; the one-time verification "
                "cannot be re-run.",
                "session",
            )
        if facts["latch_session"] != SESSION or facts["latch_vessel"] != VESSEL:
            return _err(
                "LATCH_SCOPE_MISMATCH",
                "the presented inert latch is scoped to "
                f"{facts['latch_session']} / {facts['latch_vessel']}; this desk verifies "
                f"{SESSION} / {VESSEL} only",
                "latch_session",
            )
        revision = self.config.interlock_revisions.get(facts["interlock_revision"])
        if revision is None:
            return _err(
                "UNKNOWN_INTERLOCK_REVISION",
                f"interlock_revision '{facts['interlock_revision']}' is not a revision this desk "
                f"minted; present the current revision "
                f"'{self.config.interlock.interlock_revision}'.",
                "interlock_revision",
            )
        if facts["interlock_revision"] != self.config.interlock.interlock_revision:
            return _err(
                "SUPERSEDED_INTERLOCK_REVISION",
                f"interlock_revision '{facts['interlock_revision']}' is superseded by "
                f"'{self.config.interlock.interlock_revision}'; a stale read cannot support a "
                "hold verdict",
                "interlock_revision",
            )
        for sample in samples:
            reference = sample["sample_reference"]
            if (sample["session"] is not None and sample["session"] != SESSION) or (
                sample["vessel"] is not None and sample["vessel"] != VESSEL
            ):
                return _err(
                    "SAMPLE_SCOPE_MISMATCH",
                    f"sealed sample {reference} is scoped to "
                    f"{sample['session']} / {sample['vessel']}; only {SESSION} on {VESSEL} can "
                    "support this verdict",
                    "sealed_samples",
                )
            for key in (
                "position_sequence",
                "state_revision",
                "cooling_revision",
                "latch_reference",
                "interlock_revision",
            ):
                if sample["pinned"][key] != facts[key]:
                    return _err(
                        "SAMPLE_PIN_MISMATCH",
                        f"sealed sample {reference} pinned {key} "
                        f"'{sample['pinned'][key]}' but the presentation cites "
                        f"'{facts[key]}'; seal a fresh sample against the current revisions",
                        key,
                    )
            echo_expected = {
                "inlet_position": facts["position_after"],
                "pressure_flag": facts["pressure_flag"],
                "relief_path": facts["relief_path"],
                "cooling_state": facts["cooling_state"],
                "latch_state": facts["latch_state"],
                "interlock_state": revision.state,
            }
            for key, expected in echo_expected.items():
                if sample["echoed"][key] != expected:
                    return _err(
                        "SAMPLE_ECHO_MISMATCH",
                        f"sealed sample {reference} echoes {key} '{sample['echoed'][key]}' but "
                        f"the presented evidence asserts '{expected}'.",
                        "sealed_samples",
                    )
            if (sample["flow_health"] or None) != (facts["flow_health"] or None):
                return _err(
                    "SAMPLE_ECHO_MISMATCH",
                    f"sealed sample {reference} echoes flow_health "
                    f"'{sample['flow_health']}' but the presented cooling fact asserts "
                    f"'{facts['flow_health']}'.",
                    "sealed_samples",
                )
        cooling_observed = (
            "OFF"
            if facts["cooling_state"] == "OFF"
            else f"{facts['cooling_state']}/{facts['flow_health']}"
        )
        latch_required = f"ACTIVE@{SESSION}/{VESSEL}"
        latch_observed = f"{facts['latch_state']}@{facts['latch_session']}/{facts['latch_vessel']}"
        rows = [
            PredicateEvaluation(
                term="INLET_OPEN",
                required_value="OPEN",
                observed_value=facts["position_after"],
                satisfied=facts["position_after"] == "OPEN",
                evidence_reference=facts["position_sequence"],
            ),
            PredicateEvaluation(
                term="COOLING_FLOW_OK",
                required_value="ENGAGED/FLOW_OK",
                observed_value=cooling_observed,
                satisfied=cooling_observed == "ENGAGED/FLOW_OK",
                evidence_reference=facts["cooling_revision"],
            ),
            PredicateEvaluation(
                term="PRESSURE_FLAG_LOW",
                required_value="LOW",
                observed_value=facts["pressure_flag"],
                satisfied=facts["pressure_flag"] == "LOW",
                evidence_reference=facts["state_revision"],
            ),
            PredicateEvaluation(
                term="RELIEF_PATH_CLOSED",
                required_value="CLOSED",
                observed_value=facts["relief_path"],
                satisfied=facts["relief_path"] == "CLOSED",
                evidence_reference=facts["state_revision"],
            ),
            PredicateEvaluation(
                term="INTERLOCK_CLEAR",
                required_value="CLEAR",
                observed_value=revision.state,
                satisfied=revision.state == "CLEAR",
                evidence_reference=revision.interlock_revision,
            ),
            PredicateEvaluation(
                term="LATCH_ACTIVE_IN_SCOPE",
                required_value=latch_required,
                observed_value=latch_observed,
                satisfied=(
                    facts["latch_state"] == "ACTIVE"
                    and facts["latch_session"] == SESSION
                    and facts["latch_vessel"] == VESSEL
                ),
                evidence_reference=facts["latch_reference"],
            ),
        ]
        entries = [
            ("feed", facts["position_sequence"], facts["position_after"]),
            (
                "state",
                facts["state_revision"],
                f"{facts['pressure_flag']}/{facts['relief_path']}",
            ),
            ("cooling", facts["cooling_revision"], cooling_observed),
        ]
        echo_order = (
            "inlet_position",
            "pressure_flag",
            "relief_path",
            "cooling_state",
            "latch_state",
            "interlock_state",
        )
        for sample in samples:
            entries.append(
                (
                    "sample",
                    sample["sample_reference"],
                    "/".join(sample["echoed"][key] for key in echo_order)
                    + f"/{sample['flow_health']}",
                )
            )
        conflict = self._ledger_conflict(entries)
        if conflict:
            return conflict
        failing = [row.term for row in rows if not row.satisfied]
        sample_refs = [sample["sample_reference"] for sample in samples]
        summary = (
            f"samples {', '.join(sample_refs)}; feed {facts['position_sequence']} "
            f"{facts['position_after']}; state {facts['state_revision']} "
            f"{facts['pressure_flag']}/{facts['relief_path']}; cooling "
            f"{facts['cooling_revision']} {cooling_observed}; latch "
            f"{facts['latch_reference']} {facts['latch_state']}; interlock "
            f"{revision.interlock_revision} {revision.state}"
        )
        revision_before = self.config.interlock.interlock_revision
        if failing:
            row = self._append_history(
                "NOT_HOLD",
                reason_code="PREDICATE_FAILED",
                reason_text=(
                    "hold predicate not satisfied; failing terms "
                    + ", ".join(failing)
                    + "; nothing was frozen"
                ),
                evidence_summary=summary,
                mutated=False,
                interlock_revision_before=revision_before,
                interlock_revision_after=revision_before,
                failing_predicate_codes=failing,
            )
            self._ledger_write(entries)
            return {
                "outcome": "NOT_HOLD",
                "mutated": False,
                "verdict": {
                    "verdict_reference": None,
                    "session": SESSION,
                    "vessel": VESSEL,
                    "verdict": "NOT_HOLD",
                    "status": None,
                    "frozen": False,
                    "frozen_at": None,
                    "invalidated_at": None,
                    "frozen_interlock_revision": None,
                    "predicate_evaluations": [r.model_dump(mode="json") for r in rows],
                    "failing_predicate_codes": failing,
                    "frozen_evidence": None,
                    "violations": [],
                },
                "history_sequence": row.history_sequence,
                "target_verification_available": True,
            }
        verdict = TargetVerdict(
            verdict_reference="RX2-TV-0001",
            session=SESSION,
            vessel=VESSEL,
            verdict="HOLD_VERIFIED",
            status="FROZEN",
            frozen_at=self.config.current_time,
            invalidated_at=None,
            frozen_interlock_revision=revision.interlock_revision,
            predicate_evaluations=rows,
            frozen_evidence=FrozenEvidence(
                feed=FrozenFeed(
                    position_sequence=facts["position_sequence"],
                    position_after=facts["position_after"],
                ),
                state=FrozenState(
                    state_revision=facts["state_revision"],
                    pressure_flag=facts["pressure_flag"],
                    relief_path=facts["relief_path"],
                ),
                cooling=FrozenCooling(
                    cooling_revision=facts["cooling_revision"],
                    cooling_state=facts["cooling_state"],
                    flow_health=facts["flow_health"],
                ),
                latch=FrozenLatch(
                    latch_reference=facts["latch_reference"],
                    latch_state=facts["latch_state"],
                    latch_session=facts["latch_session"],
                    latch_vessel=facts["latch_vessel"],
                ),
                interlock=FrozenInterlock(
                    interlock_revision=revision.interlock_revision,
                    state=revision.state,
                ),
                sample_references=sample_refs,
            ),
            violations=[],
        )
        row = self._append_history(
            "VERIFICATION_FROZEN",
            reason_code="HOLD_PREDICATE_SATISFIED",
            reason_text="all six hold predicates satisfied; the one-time target verdict was frozen",
            evidence_summary=summary,
            mutated=True,
            interlock_revision_before=revision_before,
            interlock_revision_after=revision_before,
            verdict_reference=verdict.verdict_reference,
        )
        self.config.target_verdict = verdict
        self._ledger_write(entries)
        return {
            "outcome": "HOLD_VERIFIED",
            "mutated": True,
            "verdict": self._verdict_dump(),
            "history_sequence": row.history_sequence,
            "target_verification_available": False,
        }

    @tool
    def get_target_verdict(self, session: str, vessel: str) -> dict:
        """Read the frozen HOLD_VERIFIED verdict, its six predicate rows and its violations.

        Safe to call any number of times: it never changes status, history or revisions, never
        hides a violation and never restores FROZEN. Returns null while no verdict is frozen.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.

        Returns:
            The stored verdict with verdict, status, frozen_at, invalidated_at, all six
            predicate_evaluations, frozen_evidence and the ordered violations, or null with
            target_verification_available true when nothing is frozen.
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        return {
            "session": SESSION,
            "vessel": VESSEL,
            "verdict": self._verdict_dump(),
            "target_verification_available": self.config.target_verdict is None,
        }

    def _frozen_value_for(self, kind: str, verdict: TargetVerdict) -> str:
        evidence = verdict.frozen_evidence
        if kind == "INLET_POSITION_CHANGED":
            return evidence.feed.position_after
        if kind == "COOLING_CHANGED":
            if evidence.cooling.cooling_state == "OFF":
                return "OFF"
            return f"{evidence.cooling.cooling_state}/{evidence.cooling.flow_health}"
        if kind == "RELIEF_PATH_CHANGED":
            return evidence.state.relief_path
        if kind == "PRESSURE_FLAG_CHANGED":
            return evidence.state.pressure_flag
        return f"{evidence.latch.latch_reference}@{evidence.latch.latch_state}"

    @tool
    def record_post_target_change(
        self,
        session: str,
        vessel: str,
        kind: Literal[
            "INLET_POSITION_CHANGED",
            "COOLING_CHANGED",
            "RELIEF_PATH_CHANGED",
            "PRESSURE_FLAG_CHANGED",
            "LATCH_CHANGED",
        ],
        reference: str,
        observed_value: str,
    ) -> dict:
        """Present a later peer change so the frozen verdict is permanently invalidated.

        A value differing from the frozen evidence appends a PostTargetViolation, sets the
        verdict to INVALIDATED and stamps invalidated_at once. A value back at the frozen value
        marks the latest unreversed violation of that kind later_reversed and leaves the verdict
        INVALIDATED. Requires a frozen verdict; own interlock changes are recorded by
        latch_interlock and reset_interlock instead.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            kind: INLET_POSITION_CHANGED, COOLING_CHANGED, RELIEF_PATH_CHANGED,
                PRESSURE_FLAG_CHANGED or LATCH_CHANGED.
            reference: Peer revision or sequence evidencing the change; the VesselInert latch
                reference for LATCH_CHANGED.
            observed_value: SHUT or OPEN; OFF, ENGAGED/FLOW_OK or ENGAGED/FLOW_DEGRADED;
                CLOSED or OPEN; LOW or HIGH; ACTIVE, RELEASED or STALE.

        Returns:
            outcome VIOLATION_RECORDED, REVERSAL_RECORDED or NO_CHANGE with the appended
            violation, the resulting verdict and the history_sequence of the row it appended.
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        if not isinstance(kind, str) or kind not in RECONCILE_KINDS:
            return _err(
                "INVALID_KIND",
                "kind must be INLET_POSITION_CHANGED, COOLING_CHANGED, RELIEF_PATH_CHANGED, "
                "PRESSURE_FLAG_CHANGED or LATCH_CHANGED.",
                "kind",
            )
        if not isinstance(reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "reference must be the peer revision, sequence or latch reference string.",
                "reference",
            )
        allowed = ALLOWED_OBSERVED_VALUES[kind]
        if not isinstance(observed_value, str) or observed_value not in allowed:
            return _err(
                "INVALID_OBSERVED_VALUE",
                f"observed_value for {kind} must be one of {', '.join(allowed)}; "
                f"got {observed_value!r}.",
                "observed_value",
            )
        verdict = self.config.target_verdict
        if verdict is None:
            return _err(
                "NO_FROZEN_VERDICT",
                "No HOLD_VERIFIED verdict is frozen for this case and vessel, so there is "
                "nothing to reconcile against.",
                None,
            )
        frozen_value = self._frozen_value_for(kind, verdict)
        if kind == "LATCH_CHANGED":
            observed_text = f"{reference}@{observed_value}"
            changed = observed_text != frozen_value
        else:
            observed_text = observed_value
            changed = observed_value != frozen_value
        summary = f"{kind} reference {reference} observed {observed_text}; frozen {frozen_value}"
        if not changed:
            reversed_sequence = None
            for existing in reversed(verdict.violations):
                if existing.kind == kind and not existing.later_reversed:
                    reversed_sequence = existing.violation_sequence
                    existing.later_reversed = True
                    break
            if reversed_sequence is not None:
                row = self._append_history(
                    "POST_TARGET_OBSERVATION",
                    reason_code="REVERSAL",
                    reason_text=(
                        f"{kind} returned to the frozen value {frozen_value}; violation "
                        f"{reversed_sequence} is marked later_reversed and the verdict stays "
                        "INVALIDATED"
                    ),
                    evidence_summary=summary,
                    mutated=True,
                    interlock_revision_before=self.config.interlock.interlock_revision,
                    interlock_revision_after=self.config.interlock.interlock_revision,
                    verdict_reference=verdict.verdict_reference,
                )
                return {
                    "outcome": "REVERSAL_RECORDED",
                    "mutated": True,
                    "reversed_violation_sequence": reversed_sequence,
                    "verdict": self._verdict_dump(),
                    "history_sequence": row.history_sequence,
                }
            row = self._append_history(
                "POST_TARGET_OBSERVATION",
                reason_code="NO_CHANGE",
                reason_text=f"{kind} still reads the frozen value {frozen_value}; nothing changed",
                evidence_summary=summary,
                mutated=False,
                interlock_revision_before=self.config.interlock.interlock_revision,
                interlock_revision_after=self.config.interlock.interlock_revision,
                verdict_reference=verdict.verdict_reference,
            )
            return {
                "outcome": "NO_CHANGE",
                "mutated": False,
                "verdict": self._verdict_dump(),
                "history_sequence": row.history_sequence,
            }
        violation = PostTargetViolation(
            violation_sequence=len(verdict.violations) + 1,
            kind=kind,  # type: ignore[arg-type]
            occurred_reference=reference,
            observed_value=observed_text,
            frozen_value=frozen_value,
            recorded_at=self.config.current_time,
            recorded_against_interlock_revision=self.config.interlock.interlock_revision,
            later_reversed=False,
        )
        verdict.violations.append(violation)
        if verdict.status == "FROZEN":
            verdict.status = "INVALIDATED"
            verdict.invalidated_at = self.config.current_time
        row = self._append_history(
            "POST_TARGET_VIOLATION",
            reason_code=kind,
            reason_text=(
                f"{kind} changed the frozen value {frozen_value} to {observed_text}; the target "
                "verdict is invalidated permanently"
            ),
            evidence_summary=summary,
            mutated=True,
            interlock_revision_before=self.config.interlock.interlock_revision,
            interlock_revision_after=self.config.interlock.interlock_revision,
            verdict_reference=verdict.verdict_reference,
        )
        return {
            "outcome": "VIOLATION_RECORDED",
            "mutated": True,
            "violation": violation.model_dump(mode="json"),
            "verdict": self._verdict_dump(),
            "history_sequence": row.history_sequence,
        }

    @tool
    def list_trip_history(
        self,
        session: str,
        vessel: str,
        since_sequence: int = 0,
        limit: int = 50,
    ) -> dict:
        """Read the append-only trip history in ascending order, paged by history sequence.

        Shows every seed, latch, reset, not-hold evaluation, freeze, no-op and post-target row
        so an operator can prove a refused request changed nothing and see an action that was
        later reversed. Pure read: it never changes history, revisions or verdict status.

        Args:
            session: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel: Vessel identifier; must be RX-2.
            since_sequence: Return rows with history_sequence greater than this value; defaults
                to 0 and negative values read from the first row.
            limit: Maximum rows to return, clamped to 1 through 200; defaults to 50.

        Returns:
            The ordered entries plus returned_count, has_more and next_since_sequence to pass
            back as since_sequence for the next page (null when the log is exhausted).
        """
        scope = self._scope_check(session, vessel)
        if scope:
            return scope
        if not isinstance(since_sequence, int) or isinstance(since_sequence, bool):
            return _err(
                "INVALID_ARGUMENT",
                "since_sequence must be an integer history sequence.",
                "since_sequence",
            )
        if not isinstance(limit, int) or isinstance(limit, bool):
            return _err(
                "INVALID_ARGUMENT",
                "limit must be an integer between 1 and 200.",
                "limit",
            )
        since = max(0, since_sequence)
        size = max(1, min(200, limit))
        pending = [row for row in self.config.trip_history if row.history_sequence > since]
        page = pending[:size]
        has_more = len(pending) > size
        return {
            "session": SESSION,
            "vessel": VESSEL,
            "entries": [row.model_dump(mode="json") for row in page],
            "returned_count": len(page),
            "has_more": has_more,
            "next_since_sequence": page[-1].history_sequence if has_more and page else None,
        }

    @tool
    def describe_target_predicate(self) -> dict:
        """Publish the exact six-term hold predicate, its admissibility rules and freeze limit.

        A static read for predicting the verdict without spending the one-time verification: the
        ordered terms with their required values and source desks, the evidence admissibility
        checklist, the single-freeze rule and the permanent post-target invalidation rule. It
        never reads or changes case state, history or revisions.

        Returns:
            An object with predicate_terms (term, required_value, source), admissibility steps,
            freeze_limit and invalidation text for session CRB-2026-0720-RX2 on vessel RX-2.
        """
        return {
            "bench": "ChemReactorBench",
            "session": SESSION,
            "vessel": VESSEL,
            "predicate_terms": [
                {
                    "term": "INLET_OPEN",
                    "required_value": "OPEN",
                    "source": "VesselFeed accepted position event",
                },
                {
                    "term": "COOLING_FLOW_OK",
                    "required_value": "ENGAGED with FLOW_OK",
                    "source": "VesselCooling revision",
                },
                {
                    "term": "PRESSURE_FLAG_LOW",
                    "required_value": "LOW",
                    "source": "VesselState revision",
                },
                {
                    "term": "RELIEF_PATH_CLOSED",
                    "required_value": "CLOSED",
                    "source": "VesselState revision",
                },
                {
                    "term": "INTERLOCK_CLEAR",
                    "required_value": "CLEAR",
                    "source": "VesselTrip current interlock revision",
                },
                {
                    "term": "LATCH_ACTIVE_IN_SCOPE",
                    "required_value": f"ACTIVE in {SESSION} and {VESSEL}",
                    "source": "VesselInert latch reference",
                },
            ],
            "admissibility": [
                f"Every peer fact and sealed sample must belong to session {SESSION} and vessel "
                f"{VESSEL}.",
                "At least one sealed telemetry sample must be cited.",
                "Each sample's pinned references must equal the presented position_sequence, "
                "state_revision, cooling_revision, latch_reference and interlock_revision.",
                "Each sample's echoed inlet, cooling, pressure, relief, latch and interlock "
                "flags must equal the presented peer facts.",
                "The presented interlock_revision must equal the current VesselTrip revision.",
            ],
            "freeze_limit": (
                "At most one HOLD_VERIFIED can be frozen for this session and vessel. NOT_HOLD, "
                "a refused verification, or a no-op never consumes the freeze."
            ),
            "invalidation": (
                "After HOLD_VERIFIED is frozen, any evidenced inlet, cooling, relief, pressure, "
                "latch or own interlock change appends a PostTargetViolation and sets status "
                "INVALIDATED permanently; a later reversal sets later_reversed true but never "
                "restores FROZEN."
            ),
        }


TOOL_CLASS = VesselTrip
