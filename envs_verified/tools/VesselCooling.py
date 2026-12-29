"""VesselCooling - cooling-loop console of the ChemReactorBench offline finite-state bench.

Owns the one session-scoped synthetic cooling loop for vessel RX-2 of bench session
CRB-2026-0720-RX2: its OFF/ENGAGED state, its discrete FLOW_OK/FLOW_DEGRADED proof value,
the immutable cooling revisions downstream desks cite, dynamic action permissions and an
append-only mutation history. Dimensionless and offline only.
"""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SESSION_ID = "CRB-2026-0720-RX2"
VESSEL_ID = "RX-2"
OPENING_TIME = "2026-07-20T14:00:00Z"
DEFAULT_TIME = "2026-07-20T14:00:00+00:00"
OPERATOR = "Ilse Brandt"
FIXTURE_ACTOR = "BENCH_FIXTURE"

LoopState = Literal["OFF", "ENGAGED"]
FlowHealth = Literal["FLOW_OK", "FLOW_DEGRADED"]
InterlockStatus = Literal["CLEAR", "LATCHED"]
HistoryAction = Literal["OPENING", "ENGAGE", "DISENGAGE", "FLOW_READING"]
HistoryOutcome = Literal["ACCEPTED", "REFUSED", "NOOP"]
HistoryReason = Literal[
    "ALREADY_ENGAGED",
    "NOT_ENGAGED",
    "INTERLOCK_LATCHED",
    "STALE_INTERLOCK_EVIDENCE",
    "FLOW_READING_REQUIRES_ENGAGED_LOOP",
    "NO_CHANGE",
]
HistorySource = Literal["OPERATOR", "BENCH_FLOW_SWITCH", "OPENING_FIXTURE"]


class PresentedInterlock(BaseModel):
    """Interlock evidence the operator presented; the desk never queries the interlock desk."""

    status: InterlockStatus = Field(description="Interlock status read from VesselTrip: CLEAR or LATCHED.")
    revision: str = Field(description="Opaque interlock revision reference read from VesselTrip.")
    observed_at: str = Field(description="Bench-clock instant at which that interlock status was read.")


class PeerEvidence(BaseModel):
    """Evidence recorded on a history entry; only the keys the action carried are populated."""

    interlock_status: Optional[InterlockStatus] = Field(default=None, description="Presented interlock status for a DISENGAGE attempt.")
    interlock_revision: Optional[str] = Field(default=None, description="Presented interlock revision reference for a DISENGAGE attempt.")
    interlock_observed_at: Optional[str] = Field(default=None, description="Instant at which the presented interlock status was read.")
    reading_reference: Optional[str] = Field(default=None, description="Stable bench flow-switch reading identifier for a FLOW_READING attempt.")
    observed_at: Optional[str] = Field(default=None, description="Instant at which the flow-switch reading was taken.")


class CoolingLoop(BaseModel):
    """The one session-scoped cooling loop record for vessel RX-2."""

    session_id: str = Field(default=SESSION_ID, description="Bench session identifier, CRB-2026-0720-RX2.")
    vessel_id: str = Field(default=VESSEL_ID, description="Vessel identifier, RX-2.")
    state: LoopState = Field(default="OFF", description="Loop state OFF | ENGAGED.")
    flow_health: Optional[FlowHealth] = Field(default=None, description="Discrete proof value FLOW_OK | FLOW_DEGRADED; null while OFF.")
    revision: str = Field(default="COOL-REV-001", description="Current immutable revision reference COOL-REV-nnn.")
    revision_number: int = Field(default=1, description="Internal integer behind revision references.")
    engaged_at: Optional[str] = Field(default=None, description="Bench-clock start of the current engagement; null while OFF.")
    last_changed_at: str = Field(default=OPENING_TIME, description="Bench-clock timestamp of the last accepted controlled-state change.")
    latest_sequence: int = Field(default=1, description="Sequence of the most recent stored history entry.")
    last_presented_interlock: Optional[PresentedInterlock] = Field(default=None, description="Most recent non-stale interlock evidence presented by the operator.")


class CoolingRevision(BaseModel):
    """Immutable snapshot of the loop's controlled state at one accepted change."""

    revision: str = Field(description="Opaque pinned revision reference COOL-REV-nnn.")
    revision_number: int = Field(description="Integer order of this revision; 1 for the opening revision.")
    session_id: str = Field(default=SESSION_ID, description="Bench session this revision belongs to.")
    vessel_id: str = Field(default=VESSEL_ID, description="Vessel this revision belongs to.")
    state: LoopState = Field(description="OFF or ENGAGED as it stood at this revision.")
    flow_health: Optional[FlowHealth] = Field(default=None, description="FLOW_OK or FLOW_DEGRADED at this revision; null when OFF.")
    engaged_at: Optional[str] = Field(default=None, description="Engagement start timestamp as it stood at this revision.")
    last_changed_at: str = Field(description="Timestamp of the accepted change that produced this revision.")
    created_by_sequence: int = Field(description="History sequence of the accepted entry that produced this revision.")


class CoolingHistoryEntry(BaseModel):
    """Append-only audit record of one processed cooling request."""

    sequence: int = Field(description="Monotonic per-desk audit order.")
    occurred_at: str = Field(description="Bench-clock timestamp of the request.")
    action: HistoryAction = Field(description="OPENING | ENGAGE | DISENGAGE | FLOW_READING.")
    outcome: HistoryOutcome = Field(description="ACCEPTED | REFUSED | NOOP.")
    mutated: bool = Field(description="True only when state or flow health changed and the revision advanced.")
    revision_before: str = Field(description="Revision reference in force before the request.")
    revision_after: str = Field(description="Revision reference in force after the request.")
    from_state: LoopState = Field(description="Loop state before the request.")
    to_state: LoopState = Field(description="Loop state after the request.")
    from_flow_health: Optional[FlowHealth] = Field(default=None, description="Flow health before the request; null when OFF.")
    to_flow_health: Optional[FlowHealth] = Field(default=None, description="Flow health after the request; null when OFF.")
    requested_by: str = Field(default=OPERATOR, description="Operator identity, or BENCH_FIXTURE for the opening entry.")
    peer_evidence: Optional[PeerEvidence] = Field(default=None, description="Evidence the attempt was admitted or refused against.")
    reason_code: Optional[HistoryReason] = Field(default=None, description="Stored-attempt explanation code; null for an accepted mutation.")
    reason_text: Optional[str] = Field(default=None, description="English explanation; null for an accepted mutation.")
    source: HistorySource = Field(description="OPERATOR, BENCH_FLOW_SWITCH or OPENING_FIXTURE.")


def _opening_loop() -> CoolingLoop:
    return CoolingLoop(
        state="OFF",
        flow_health=None,
        revision="COOL-REV-001",
        revision_number=1,
        engaged_at=None,
        last_changed_at=OPENING_TIME,
        latest_sequence=1,
        last_presented_interlock=None,
    )


def _opening_revisions() -> Dict[str, CoolingRevision]:
    opening = CoolingRevision(
        revision="COOL-REV-001",
        revision_number=1,
        state="OFF",
        flow_health=None,
        engaged_at=None,
        last_changed_at=OPENING_TIME,
        created_by_sequence=1,
    )
    return {opening.revision: opening}


def _opening_history() -> List[CoolingHistoryEntry]:
    return [
        CoolingHistoryEntry(
            sequence=1,
            occurred_at=OPENING_TIME,
            action="OPENING",
            outcome="ACCEPTED",
            mutated=False,
            revision_before="COOL-REV-001",
            revision_after="COOL-REV-001",
            from_state="OFF",
            to_state="OFF",
            from_flow_health=None,
            to_flow_health=None,
            requested_by=FIXTURE_ACTOR,
            peer_evidence=None,
            reason_code=None,
            reason_text=None,
            source="OPENING_FIXTURE",
        )
    ]


class VesselCoolingState(BaseModel):
    """Complete state of the VesselCooling console."""

    session_id: str = Field(default=SESSION_ID, description="Bench session identifier, CRB-2026-0720-RX2.")
    vessel_id: str = Field(default=VESSEL_ID, description="Vessel identifier, RX-2.")
    current_time: str = Field(default=DEFAULT_TIME, description="Bench clock, stamped on every accepted change.")
    loop: CoolingLoop = Field(default_factory=_opening_loop, description="The one cooling loop of this session and vessel.")
    revisions: Dict[str, CoolingRevision] = Field(default_factory=_opening_revisions, description="Immutable cooling revisions keyed by revision reference.")
    history: List[CoolingHistoryEntry] = Field(default_factory=_opening_history, description="Append-only cooling history ordered by sequence.")


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _scope_error(session_id: object, vessel_id: object) -> Optional[dict]:
    if not isinstance(session_id, str):
        return _error("INVALID_ARGUMENT", "session_id must be the string CRB-2026-0720-RX2.", "session_id")
    if session_id != SESSION_ID:
        return _error(
            "SESSION_SCOPE_MISMATCH",
            f"This desk serves bench session {SESSION_ID} only; received {session_id!r}.",
            "session_id",
        )
    if not isinstance(vessel_id, str):
        return _error("INVALID_ARGUMENT", "vessel_id must be the string RX-2.", "vessel_id")
    if vessel_id != VESSEL_ID:
        return _error(
            "VESSEL_SCOPE_MISMATCH",
            f"This desk serves vessel {VESSEL_ID} only; received {vessel_id!r}.",
            "vessel_id",
        )
    return None


def _relieves_pressure(state: str, flow_health: Optional[str]) -> bool:
    return state == "ENGAGED" and flow_health == "FLOW_OK"


def _peer_dict(peer: Optional[PeerEvidence]) -> Optional[dict]:
    if peer is None:
        return None
    out: Dict[str, str] = {}
    if peer.interlock_status is not None:
        out["interlock_status"] = peer.interlock_status
    if peer.interlock_revision is not None:
        out["interlock_revision"] = peer.interlock_revision
    if peer.interlock_observed_at is not None:
        out["interlock_observed_at"] = peer.interlock_observed_at
    if peer.reading_reference is not None:
        out["reading_reference"] = peer.reading_reference
    if peer.observed_at is not None:
        out["observed_at"] = peer.observed_at
    return out


def _entry_dict(entry: CoolingHistoryEntry) -> dict:
    return {
        "sequence": entry.sequence,
        "occurred_at": entry.occurred_at,
        "action": entry.action,
        "outcome": entry.outcome,
        "mutated": entry.mutated,
        "revision_before": entry.revision_before,
        "revision_after": entry.revision_after,
        "from_state": entry.from_state,
        "to_state": entry.to_state,
        "from_flow_health": entry.from_flow_health,
        "to_flow_health": entry.to_flow_health,
        "requested_by": entry.requested_by,
        "peer_evidence": _peer_dict(entry.peer_evidence),
        "reason_code": entry.reason_code,
        "reason_text": entry.reason_text,
        "source": entry.source,
    }


def _loop_snapshot(loop: CoolingLoop) -> dict:
    return {
        "session_id": loop.session_id,
        "vessel_id": loop.vessel_id,
        "state": loop.state,
        "flow_health": loop.flow_health,
        "revision": loop.revision,
        "engaged_at": loop.engaged_at,
        "last_changed_at": loop.last_changed_at,
    }


def _revision_dict(revision: CoolingRevision) -> dict:
    return {
        "session_id": revision.session_id,
        "vessel_id": revision.vessel_id,
        "revision": revision.revision,
        "state": revision.state,
        "flow_health": revision.flow_health,
        "engaged_at": revision.engaged_at,
        "last_changed_at": revision.last_changed_at,
        "relieves_pressure": _relieves_pressure(revision.state, revision.flow_health),
    }


def _permissions(loop: CoolingLoop) -> dict:
    engaged = loop.state == "ENGAGED"
    presented = loop.last_presented_interlock
    if not engaged:
        allowed = False
        reason = "NOT_ENGAGED"
        requires = False
    elif presented is None:
        allowed = False
        reason = "INTERLOCK_EVIDENCE_REQUIRED"
        requires = True
    elif presented.status == "LATCHED":
        allowed = False
        reason = "INTERLOCK_LATCHED"
        requires = False
    else:
        allowed = True
        reason = None
        requires = False
    return {
        "engage_allowed": not engaged,
        "disengage_allowed": allowed,
        "disengage_requires_interlock_evidence": requires,
        "flow_reading_allowed": engaged,
        "disengage_blocked_reason": reason,
    }


def _presented_dict(presented: Optional[PresentedInterlock]) -> Optional[dict]:
    if presented is None:
        return None
    return {
        "status": presented.status,
        "revision": presented.revision,
        "observed_at": presented.observed_at,
    }


class VesselCooling:
    """Cooling-loop operator console for vessel RX-2 on bench session CRB-2026-0720-RX2."""

    def __init__(self, config: dict):
        self.config = VesselCoolingState(**config)

    # --- internal helpers -------------------------------------------------

    def _candidate(self) -> VesselCoolingState:
        return self.config.model_copy(deep=True)

    def _time_error(self, candidate: VesselCoolingState) -> Optional[dict]:
        now = candidate.current_time
        if not isinstance(now, str):
            return _error("INVALID_CLOCK", "The bench clock must be an ISO-8601 date-time string.", "current_time")
        try:
            now_dt = _parse_instant(now)
            opening_dt = _parse_instant(OPENING_TIME)
            last_dt = _parse_instant(candidate.history[-1].occurred_at) if candidate.history else opening_dt
        except ValueError:
            return _error("INVALID_CLOCK", "The bench clock or the last history timestamp is not a valid ISO-8601 date-time.", "current_time")
        if now_dt < opening_dt or now_dt < last_dt:
            last_seen = candidate.history[-1].occurred_at if candidate.history else OPENING_TIME
            return _error(
                "TIME_OUT_OF_ORDER",
                (
                    f"The bench clock reads {now}; a cooling action cannot be recorded before the opening instant "
                    f"{OPENING_TIME} or before the last recorded entry at {last_seen}."
                ),
                "current_time",
            )
        return None

    def _append_entry(
        self,
        candidate: VesselCoolingState,
        *,
        action: HistoryAction,
        outcome: HistoryOutcome,
        mutated: bool,
        revision_before: str,
        revision_after: str,
        from_state: LoopState,
        to_state: LoopState,
        from_flow_health: Optional[FlowHealth],
        to_flow_health: Optional[FlowHealth],
        peer_evidence: Optional[PeerEvidence],
        reason_code: Optional[HistoryReason],
        reason_text: Optional[str],
        source: HistorySource,
    ) -> CoolingHistoryEntry:
        sequence = candidate.loop.latest_sequence + 1
        entry = CoolingHistoryEntry(
            sequence=sequence,
            occurred_at=candidate.current_time,
            action=action,
            outcome=outcome,
            mutated=mutated,
            revision_before=revision_before,
            revision_after=revision_after,
            from_state=from_state,
            to_state=to_state,
            from_flow_health=from_flow_health,
            to_flow_health=to_flow_health,
            requested_by=OPERATOR,
            peer_evidence=peer_evidence,
            reason_code=reason_code,
            reason_text=reason_text,
            source=source,
        )
        candidate.history.append(entry)
        candidate.loop.latest_sequence = sequence
        return entry

    def _advance_revision(self, candidate: VesselCoolingState, sequence: int) -> str:
        loop = candidate.loop
        number = loop.revision_number + 1
        reference = f"COOL-REV-{number:03d}"
        loop.revision_number = number
        loop.revision = reference
        candidate.revisions[reference] = CoolingRevision(
            revision=reference,
            revision_number=number,
            state=loop.state,
            flow_health=loop.flow_health,
            engaged_at=loop.engaged_at,
            last_changed_at=loop.last_changed_at,
            created_by_sequence=sequence,
        )
        return reference

    def _action_response(self, candidate: VesselCoolingState, entry: CoolingHistoryEntry) -> dict:
        loop = candidate.loop
        response = {
            "success": True,
            "outcome": entry.outcome,
            "mutated": entry.mutated,
            "history_sequence": entry.sequence,
            "history_entry": _entry_dict(entry),
            "loop": _loop_snapshot(loop),
            "revision_reference": _revision_dict(candidate.revisions[loop.revision]),
            "permissions": _permissions(loop),
        }
        if entry.mutated:
            response["latest_sequence"] = loop.latest_sequence
        else:
            response["reason_code"] = entry.reason_code
            response["reason_text"] = entry.reason_text
        return response

    # --- public tools -----------------------------------------------------

    @tool
    def engage_cooling(self, session_id: str, vessel_id: str) -> dict:
        """Start vessel RX-2's synthetic cooling loop and issue the cooling revision downstream desks cite.

        Engagement is protective: it is allowed while the peer pressure flag is HIGH and while the
        interlock is LATCHED, and needs no inert-latch or inlet reference. The bench flow proof is
        modelled deterministically as FLOW_OK. Re-engaging an ENGAGED loop is stored as a NOOP
        history entry and issues no new revision.

        Args:
            session_id: Bench session identifier; must equal CRB-2026-0720-RX2.
            vessel_id: Vessel identifier; must equal RX-2.

        Returns:
            The stored history_entry, the loop snapshot, the pinned revision_reference
            (state, flow_health, relieves_pressure) and current permissions; a mismatched scope
            returns an error envelope and changes nothing.
        """
        scope = _scope_error(session_id, vessel_id)
        if scope is not None:
            return scope
        candidate = self._candidate()
        time_error = self._time_error(candidate)
        if time_error is not None:
            return time_error
        loop = candidate.loop
        before_revision = loop.revision
        if loop.state == "ENGAGED":
            reason = (
                f"The cooling loop is already ENGAGED with {loop.flow_health}; the repeat engagement changed nothing "
                "and issued no new revision."
            )
            entry = self._append_entry(
                candidate,
                action="ENGAGE",
                outcome="NOOP",
                mutated=False,
                revision_before=before_revision,
                revision_after=before_revision,
                from_state="ENGAGED",
                to_state="ENGAGED",
                from_flow_health=loop.flow_health,
                to_flow_health=loop.flow_health,
                peer_evidence=None,
                reason_code="ALREADY_ENGAGED",
                reason_text=reason,
                source="OPERATOR",
            )
            self.config = candidate
            return self._action_response(candidate, entry)
        now = candidate.current_time
        loop.state = "ENGAGED"
        loop.flow_health = "FLOW_OK"
        loop.engaged_at = now
        loop.last_changed_at = now
        entry = self._append_entry(
            candidate,
            action="ENGAGE",
            outcome="ACCEPTED",
            mutated=True,
            revision_before=before_revision,
            revision_after=before_revision,
            from_state="OFF",
            to_state="ENGAGED",
            from_flow_health=None,
            to_flow_health="FLOW_OK",
            peer_evidence=None,
            reason_code=None,
            reason_text=None,
            source="OPERATOR",
        )
        new_revision = self._advance_revision(candidate, entry.sequence)
        entry.revision_after = new_revision
        self.config = candidate
        return self._action_response(candidate, entry)

    @tool
    def disengage_cooling(
        self,
        session_id: str,
        vessel_id: str,
        interlock_status: Literal["CLEAR", "LATCHED"],
        interlock_revision: str,
        interlock_observed_at: Annotated[
            str,
            Field(
                description="ISO-8601 date-time at which that interlock status was read, for example 2026-07-20T14:12:00Z.",
                json_schema_extra={"format": "date-time"},
            ),
        ],
    ) -> dict:
        """Stop RX-2's cooling loop only on fresh CLEAR interlock evidence read from the interlock desk.

        Processed checks run in order: the loop must be ENGAGED, the presented interlock_status must
        be CLEAR, and the presented observation must not be older than the last non-stale evidence
        this desk recorded. Every processed refusal is stored with mutated=false and no new revision.

        Args:
            session_id: Bench session identifier; must equal CRB-2026-0720-RX2.
            vessel_id: Vessel identifier; must equal RX-2.
            interlock_status: Interlock status just read from VesselTrip: CLEAR or LATCHED.
            interlock_revision: Opaque interlock revision reference read from VesselTrip.
            interlock_observed_at: ISO-8601 date-time at which that interlock status was read; it may
                not be later than the bench clock and not older than the last recorded evidence.

        Returns:
            The stored history_entry with the peer_evidence it was admitted or refused against, the
            loop snapshot, the pinned revision_reference and permissions; a wrong scope returns an
            error envelope and changes nothing.
        """
        scope = _scope_error(session_id, vessel_id)
        if scope is not None:
            return scope
        if interlock_status not in ("CLEAR", "LATCHED"):
            return _error(
                "INVALID_INTERLOCK_STATUS",
                "interlock_status must be CLEAR or LATCHED as read from the interlock desk.",
                "interlock_status",
            )
        if not isinstance(interlock_revision, str) or not interlock_revision.strip():
            return _error(
                "INTERLOCK_EVIDENCE_REQUIRED",
                "interlock_revision must be the interlock desk's current revision reference; disengagement is never admitted without peer evidence.",
                "interlock_revision",
            )
        if not isinstance(interlock_observed_at, str) or not interlock_observed_at.strip():
            return _error(
                "INTERLOCK_EVIDENCE_REQUIRED",
                "interlock_observed_at must be the instant at which the interlock status was read.",
                "interlock_observed_at",
            )
        try:
            observed_dt = _parse_instant(interlock_observed_at)
        except ValueError:
            return _error(
                "INVALID_TIMESTAMP",
                "interlock_observed_at must be an ISO-8601 date-time such as 2026-07-20T14:12:00Z.",
                "interlock_observed_at",
            )
        candidate = self._candidate()
        time_error = self._time_error(candidate)
        if time_error is not None:
            return time_error
        try:
            clock_dt = _parse_instant(candidate.current_time)
        except ValueError:
            return _error("INVALID_CLOCK", "The bench clock must be an ISO-8601 date-time string.", "current_time")
        if observed_dt > clock_dt:
            return _error(
                "INVALID_TIMESTAMP",
                (
                    f"interlock_observed_at {interlock_observed_at} is later than the bench clock "
                    f"{candidate.current_time}; present evidence read at or before the bench clock."
                ),
                "interlock_observed_at",
            )
        loop = candidate.loop
        before_revision = loop.revision
        evidence = PeerEvidence(
            interlock_status=interlock_status,
            interlock_revision=interlock_revision,
            interlock_observed_at=interlock_observed_at,
        )
        stale = False
        if loop.last_presented_interlock is not None:
            try:
                previous_dt = _parse_instant(loop.last_presented_interlock.observed_at)
            except ValueError:
                previous_dt = None
            if previous_dt is not None and observed_dt < previous_dt:
                stale = True

        if loop.state != "ENGAGED":
            reason = (
                "The cooling loop is OFF; there is nothing to disengage. Engage the loop before requesting disengagement."
            )
            code: HistoryReason = "NOT_ENGAGED"
        elif interlock_status == "LATCHED":
            reason = (
                "Disengagement is inhibited while the presented interlock status is LATCHED; the loop stays "
                f"ENGAGED on {loop.flow_health}. Clear the interlock in the interlock desk, re-read its status and retry."
            )
            code = "INTERLOCK_LATCHED"
        elif stale:
            reason = (
                f"The presented interlock evidence observed at {interlock_observed_at} is older than evidence already "
                f"recorded at {loop.last_presented_interlock.observed_at}; re-read the interlock status and present "
                "the newer observation."
            )
            code = "STALE_INTERLOCK_EVIDENCE"
        else:
            code = None
            reason = None

        if code is not None:
            entry = self._append_entry(
                candidate,
                action="DISENGAGE",
                outcome="REFUSED",
                mutated=False,
                revision_before=before_revision,
                revision_after=before_revision,
                from_state=loop.state,
                to_state=loop.state,
                from_flow_health=loop.flow_health,
                to_flow_health=loop.flow_health,
                peer_evidence=evidence,
                reason_code=code,
                reason_text=reason,
                source="OPERATOR",
            )
            if code != "STALE_INTERLOCK_EVIDENCE" and loop.state == "ENGAGED":
                loop.last_presented_interlock = PresentedInterlock(
                    status=interlock_status,
                    revision=interlock_revision,
                    observed_at=interlock_observed_at,
                )
            self.config = candidate
            return self._action_response(candidate, entry)

        now = candidate.current_time
        previous_health = loop.flow_health
        loop.state = "OFF"
        loop.flow_health = None
        loop.engaged_at = None
        loop.last_changed_at = now
        loop.last_presented_interlock = PresentedInterlock(
            status=interlock_status,
            revision=interlock_revision,
            observed_at=interlock_observed_at,
        )
        entry = self._append_entry(
            candidate,
            action="DISENGAGE",
            outcome="ACCEPTED",
            mutated=True,
            revision_before=before_revision,
            revision_after=before_revision,
            from_state="ENGAGED",
            to_state="OFF",
            from_flow_health=previous_health,
            to_flow_health=None,
            peer_evidence=evidence,
            reason_code=None,
            reason_text=None,
            source="OPERATOR",
        )
        new_revision = self._advance_revision(candidate, entry.sequence)
        entry.revision_after = new_revision
        self.config = candidate
        return self._action_response(candidate, entry)

    @tool
    def record_flow_reading(
        self,
        session_id: str,
        vessel_id: str,
        flow_health: Literal["FLOW_OK", "FLOW_DEGRADED"],
        reading_reference: str,
    ) -> dict:
        """Record the bench flow switch's discrete proof-of-flow observation for the engaged loop.

        Only an ENGAGED loop can prove flow. FLOW_DEGRADED keeps the loop engaged and never relieves
        the vessel; a later FLOW_OK reading restores relief without disengaging and is permitted even
        while the interlock is LATCHED. A reading equal to the current health is a stored NOOP.

        Args:
            session_id: Bench session identifier; must equal CRB-2026-0720-RX2.
            vessel_id: Vessel identifier; must equal RX-2.
            flow_health: Observed discrete proof value, FLOW_OK or FLOW_DEGRADED.
            reading_reference: Stable bench flow-switch reading identifier, echoed in the peer evidence.

        Returns:
            The stored history_entry, the loop snapshot, the pinned revision_reference (relieves_pressure
            true only for ENGAGED with FLOW_OK) and permissions; an invalid code returns an error
            envelope and changes nothing.
        """
        scope = _scope_error(session_id, vessel_id)
        if scope is not None:
            return scope
        if flow_health not in ("FLOW_OK", "FLOW_DEGRADED"):
            return _error(
                "INVALID_FLOW_HEALTH",
                "flow_health must be FLOW_OK or FLOW_DEGRADED.",
                "flow_health",
            )
        if not isinstance(reading_reference, str):
            return _error(
                "INVALID_READING_REFERENCE",
                "reading_reference must be the string identifier of the bench flow-switch reading.",
                "reading_reference",
            )
        candidate = self._candidate()
        time_error = self._time_error(candidate)
        if time_error is not None:
            return time_error
        loop = candidate.loop
        before_revision = loop.revision
        evidence = PeerEvidence(reading_reference=reading_reference, observed_at=candidate.current_time)
        if loop.state != "ENGAGED":
            entry = self._append_entry(
                candidate,
                action="FLOW_READING",
                outcome="REFUSED",
                mutated=False,
                revision_before=before_revision,
                revision_after=before_revision,
                from_state="OFF",
                to_state="OFF",
                from_flow_health=None,
                to_flow_health=None,
                peer_evidence=evidence,
                reason_code="FLOW_READING_REQUIRES_ENGAGED_LOOP",
                reason_text=(
                    "An idle loop cannot prove flow; engage the cooling loop before recording a reading."
                ),
                source="BENCH_FLOW_SWITCH",
            )
            self.config = candidate
            return self._action_response(candidate, entry)
        if loop.flow_health == flow_health:
            entry = self._append_entry(
                candidate,
                action="FLOW_READING",
                outcome="NOOP",
                mutated=False,
                revision_before=before_revision,
                revision_after=before_revision,
                from_state="ENGAGED",
                to_state="ENGAGED",
                from_flow_health=flow_health,
                to_flow_health=flow_health,
                peer_evidence=evidence,
                reason_code="NO_CHANGE",
                reason_text=(
                    f"Recorded {flow_health} matches the current flow health; no new revision was issued."
                ),
                source="BENCH_FLOW_SWITCH",
            )
            self.config = candidate
            return self._action_response(candidate, entry)
        previous_health = loop.flow_health
        loop.flow_health = flow_health
        loop.last_changed_at = candidate.current_time
        entry = self._append_entry(
            candidate,
            action="FLOW_READING",
            outcome="ACCEPTED",
            mutated=True,
            revision_before=before_revision,
            revision_after=before_revision,
            from_state="ENGAGED",
            to_state="ENGAGED",
            from_flow_health=previous_health,
            to_flow_health=flow_health,
            peer_evidence=evidence,
            reason_code=None,
            reason_text=None,
            source="BENCH_FLOW_SWITCH",
        )
        new_revision = self._advance_revision(candidate, entry.sequence)
        entry.revision_after = new_revision
        self.config = candidate
        return self._action_response(candidate, entry)

    @tool
    def get_cooling_status(
        self,
        session_id: str,
        vessel_id: str,
        revision: Optional[str] = None,
    ) -> dict:
        """Read the current cooling loop, or one exact pinned revision, without touching the bench.

        Read-only at any time, including after a target freeze: it appends no history, advances no
        sequence and issues no revision. With revision omitted the current loop is returned; with a
        revision (for example COOL-REV-002) the immutable snapshot pinned by that revision is returned,
        which is how a sealed sample's cited cooling revision is re-verified.

        Args:
            session_id: Bench session identifier; must equal CRB-2026-0720-RX2.
            vessel_id: Vessel identifier; must equal RX-2.
            revision: Optional cooling revision reference COOL-REV-nnn to read a pinned snapshot;
                omit to read the current loop.

        Returns:
            The pinned or current state, flow_health (null while OFF), engaged_at, last_changed_at,
            derived relieves_pressure, revision_sequence, latest_sequence, the last presented
            interlock evidence and a permissions block for right now.
        """
        scope = _scope_error(session_id, vessel_id)
        if scope is not None:
            return scope
        state = self.config
        loop = state.loop
        if revision is None:
            pinned = state.revisions[loop.revision]
            reads_pinned = False
        else:
            if not isinstance(revision, str):
                return _error(
                    "UNKNOWN_REVISION",
                    "revision must be a cooling revision reference such as COOL-REV-002.",
                    "revision",
                )
            pinned = state.revisions.get(revision)
            if pinned is None:
                return _error(
                    "UNKNOWN_REVISION",
                    f"No cooling revision {revision!r} exists for vessel {VESSEL_ID} in session {SESSION_ID}.",
                    "revision",
                )
            reads_pinned = True
        return {
            "success": True,
            "session_id": pinned.session_id,
            "vessel_id": pinned.vessel_id,
            "state": pinned.state,
            "flow_health": pinned.flow_health,
            "revision": pinned.revision,
            "engaged_at": pinned.engaged_at,
            "last_changed_at": pinned.last_changed_at,
            "relieves_pressure": _relieves_pressure(pinned.state, pinned.flow_health),
            "revision_sequence": pinned.created_by_sequence,
            "latest_sequence": loop.latest_sequence,
            "pinned_revision_read": reads_pinned,
            "current_revision": loop.revision,
            "last_presented_interlock": _presented_dict(loop.last_presented_interlock),
            "permissions": _permissions(loop),
        }

    @tool
    def get_cooling_history(
        self,
        session_id: str,
        vessel_id: str,
        since_sequence: Optional[int] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Walk the append-only cooling audit trail in ascending sequence order, read-only.

        Returns accepted changes, refused attempts and no-ops so degradation and its restoration, a
        refused disengagement, or any accepted cooling change recorded after a target freeze stay
        visible even when later reversed. mutated=false entries are not controlled-state changes.
        Reading never appends, advances or mutates anything.

        Args:
            session_id: Bench session identifier; must equal CRB-2026-0720-RX2.
            vessel_id: Vessel identifier; must equal RX-2.
            since_sequence: Optional audit cursor; only entries with a strictly greater sequence are
                returned. Omit to start from the opening entry.
            limit: Optional page size from 1 to 200; defaults to 50.

        Returns:
            entries in ascending sequence order with mutated, revision_before/after, from/to values,
            peer_evidence and reason codes, plus count, latest_sequence and next_since_sequence (the
            cursor to pass next, or null when the page is exhausted).
        """
        scope = _scope_error(session_id, vessel_id)
        if scope is not None:
            return scope
        if since_sequence is not None:
            if isinstance(since_sequence, bool) or not isinstance(since_sequence, int):
                return _error("INVALID_CURSOR", "since_sequence must be an integer zero or greater.", "since_sequence")
            if since_sequence < 0:
                return _error("INVALID_CURSOR", "since_sequence must be zero or greater.", "since_sequence")
        page_size = 50 if limit is None else limit
        if isinstance(page_size, bool) or not isinstance(page_size, int):
            return _error("INVALID_LIMIT", "limit must be an integer from 1 to 200.", "limit")
        if page_size < 1 or page_size > 200:
            return _error("INVALID_LIMIT", "limit must be an integer from 1 to 200.", "limit")
        state = self.config
        cursor = 0 if since_sequence is None else since_sequence
        ordered = sorted(state.history, key=lambda item: item.sequence)
        selected = [entry for entry in ordered if entry.sequence > cursor]
        page = selected[:page_size]
        remaining = len(selected) > page_size
        return {
            "success": True,
            "session_id": state.session_id,
            "vessel_id": state.vessel_id,
            "count": len(page),
            "latest_sequence": state.loop.latest_sequence,
            "next_since_sequence": page[-1].sequence if (page and remaining) else None,
            "entries": [_entry_dict(entry) for entry in page],
        }


DATABASE_SCHEMA = [
    PresentedInterlock,
    PeerEvidence,
    CoolingLoop,
    CoolingRevision,
    CoolingHistoryEntry,
    VesselCoolingState,
]


AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/session_id", "/vessel_id", "/loop", "/revisions", "/history"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the cooling desk's own references after an authored write."""
    if before == after:
        return
    try:
        state = VesselCoolingState(**after)
    except Exception as exc:  # pragma: no cover - defensive
        raise ValueError(f"Authored VesselCooling state for vessel RX-2 is not loadable: {exc}") from exc

    loop = state.loop
    if not isinstance(loop.revision, str) or loop.revision not in state.revisions:
        raise ValueError(
            f"/loop/revision {loop.revision!r} has no entry in /revisions; keep the current revision resolvable "
            "for pinned readback (accepted values look like COOL-REV-002)."
        )
    pinned = state.revisions[loop.revision]
    if pinned.state != loop.state or pinned.flow_health != loop.flow_health:
        raise ValueError(
            f"/revisions/{loop.revision} pins state={pinned.state!r} flow_health={pinned.flow_health!r} but "
            f"/loop reads state={loop.state!r} flow_health={loop.flow_health!r}; the current revision must pin the "
            "loop's controlled values."
        )
    if not state.history:
        raise ValueError("/history must keep at least the seeded OPENING entry with sequence 1.")
    sequences = [entry.sequence for entry in state.history]
    if len(set(sequences)) != len(sequences):
        raise ValueError("/history contains duplicate sequence values; each audit sequence must be unique.")
    if loop.latest_sequence != max(sequences):
        raise ValueError(
            f"/loop/latest_sequence is {loop.latest_sequence} but /history ends at {max(sequences)}; the audit "
            "high-water mark must match the last stored entry."
        )
    for entry in state.history:
        for reference in (entry.revision_before, entry.revision_after):
            if reference not in state.revisions:
                raise ValueError(
                    f"/history sequence {entry.sequence} cites revision {reference!r}, which is missing from "
                    "/revisions; every cited revision must stay resolvable."
                )
    for reference, revision in state.revisions.items():
        if revision.revision != reference:
            raise ValueError(f"/revisions key {reference!r} holds revision {revision.revision!r}; keys must match the pinned reference.")
        if revision.state == "OFF" and revision.flow_health is not None:
            raise ValueError(
                f"/revisions/{reference} is OFF with flow_health={revision.flow_health!r}; an idle loop has no flow "
                "proof, so flow_health must be null while OFF."
            )


TOOL_CLASS = VesselCooling
