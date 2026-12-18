"""VesselFeed: offline, dimensionless ChemReactorBench feed console.

Bench feed-station operator at the fictional Sable Point Process Works
control-room training bench.  Owns vessel RX-2's SHUT/OPEN inlet in bench
session CRB-2026-0720-RX2, decides inlet-open admission against three
operator-presented peer facts, and publishes an immutable, append-only
position history.
"""

from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SESSION_ID = "CRB-2026-0720-RX2"
VESSEL_ID = "RX-2"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

Position = Literal["SHUT", "OPEN"]
LatchState = Literal["ACTIVE", "RELEASED", "STALE"]
PressureFlag = Literal["LOW", "HIGH"]
InterlockState = Literal["CLEAR", "LATCHED"]
Permission = Literal["OPEN_ADMITTED", "NOT_ADMITTED"]
PermissionReason = Literal[
    "NO_ADMISSION_YET", "OPEN_ADMITTED_UNDER_EVENT", "SHUT_BY_PROTECTIVE_CLOSE"
]
EventKind = Literal["ADMIT_OPEN", "CLOSE"]


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the refusal envelope used by every rejected call."""
    err: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"success": False, "error": err}


class FeedRecord(BaseModel):
    """The single inlet record the feed station owns for RX-2."""

    session_id: str = Field(description="Bench session identifier.")
    vessel_id: str = Field(description="Vessel key.")
    position: Position = Field(default="SHUT", description="Inlet position.")
    admission_permission: Permission = Field(
        default="NOT_ADMITTED", description="Derived admission permission readback."
    )
    permission_reason: PermissionReason = Field(
        default="NO_ADMISSION_YET", description="Code explaining the permission."
    )
    latest_position_event_reference: Optional[str] = Field(
        default=None, description="Newest accepted position_sequence, or null."
    )
    latest_log_sequence: Optional[int] = Field(
        default=None, description="Newest history log_sequence, or null."
    )
    desk_revision: int = Field(
        default=0, ge=0, description="Feed desk revision reference."
    )


class LatchEvidence(BaseModel):
    """Inert-latch evidence pinned at admission."""

    reference: str = Field(description="Latch reference presented by the operator.")
    state: LatchState = Field(description="Latch state observed at admission.")
    session_id: str = Field(description="Session the latch was scoped to.")
    vessel_id: str = Field(description="Vessel the latch was scoped to.")


class PressureEvidence(BaseModel):
    """VesselState pressure evidence pinned at admission."""

    flag: PressureFlag = Field(description="Pressure flag observed at admission.")
    state_revision: str = Field(description="VesselState revision it was read at.")


class InterlockEvidence(BaseModel):
    """VesselTrip interlock evidence pinned at admission."""

    state: InterlockState = Field(description="Interlock state observed at admission.")
    trip_revision: str = Field(description="VesselTrip revision it was read at.")


class EventEvidence(BaseModel):
    """Pinned peer evidence snapshot for an ADMIT_OPEN position event."""

    inert_latch: LatchEvidence = Field(description="Pinned inert-latch evidence.")
    pressure: PressureEvidence = Field(description="Pinned pressure evidence.")
    interlock: InterlockEvidence = Field(description="Pinned interlock evidence.")


class PositionEvent(BaseModel):
    """Immutable accepted inlet transition record."""

    position_sequence: str = Field(description="Stable event reference, RX2-POS-####.")
    log_sequence: int = Field(ge=1, description="Position in the feed history.")
    kind: EventKind = Field(description="ADMIT_OPEN or CLOSE.")
    position_after: Position = Field(description="Resulting inlet position.")
    decided_at: str = Field(description="UTC instant of the accepted transition.")
    session_id: str = Field(description="Bench session scope.")
    vessel_id: str = Field(description="Vessel scope.")
    evidence: Optional[EventEvidence] = Field(
        default=None, description="Pinned peer evidence; null on a CLOSE."
    )


class EvidenceLedger(BaseModel):
    """Internal index of peer revisions already pinned by accepted admissions."""

    pressure_values_by_revision: Dict[str, str] = Field(
        default_factory=dict,
        description="VesselState revision -> pressure flag pinned with it.",
    )
    interlock_values_by_revision: Dict[str, str] = Field(
        default_factory=dict,
        description="VesselTrip revision -> interlock state pinned with it.",
    )


class MainModel(BaseModel):
    """Complete VesselFeed bench state."""

    current_time: str = Field(
        default=OPENING_INSTANT,
        description="Bench clock; ISO-8601 UTC instant used for every stamp.",
    )
    feed: FeedRecord = Field(
        default_factory=lambda: FeedRecord(session_id=SESSION_ID, vessel_id=VESSEL_ID),
        description="The inlet record for RX-2.",
    )
    position_events: Dict[str, PositionEvent] = Field(
        default_factory=dict, description="Immutable position events by reference."
    )
    evidence_ledger: EvidenceLedger = Field(
        default_factory=EvidenceLedger,
        description="Internal contradictory-evidence index.",
    )
    position_seq: int = Field(
        default=0, ge=0, description="Last issued position_sequence counter."
    )
    log_seq: int = Field(default=0, ge=0, description="Last issued log_sequence counter.")


DATABASE_SCHEMA = [
    FeedRecord,
    LatchEvidence,
    PressureEvidence,
    InterlockEvidence,
    EventEvidence,
    PositionEvent,
    EvidenceLedger,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/position_events",
        "/evidence_ledger",
    ],
    "advance": [],
    "protected": [
        "/feed/position",
        "/feed/admission_permission",
        "/feed/permission_reason",
        "/feed/latest_position_event_reference",
        "/feed/latest_log_sequence",
        "/feed/desk_revision",
        "/position_seq",
        "/log_seq",
    ],
    "collections": {
        "/position_events": {"key": "position_sequence", "counter": "/position_seq"},
    },
}


def _condition(code: str, field: str, message: str) -> dict:
    return {"code": code, "field": field, "message": message}


class VesselFeed:
    """Feed-station console for vessel RX-2 in session CRB-2026-0720-RX2."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # private helpers
    # ------------------------------------------------------------------
    def _next_position_reference(self):
        """Compute the next RX2-POS-#### reference without mutating state."""
        seq = self.config.position_seq
        while True:
            seq += 1
            reference = "RX2-POS-%04d" % seq
            if reference not in self.config.position_events:
                return seq, reference

    def _ordered_events(self) -> List[PositionEvent]:
        """Accepted position events in ascending, stable log order."""
        return sorted(
            self.config.position_events.values(), key=lambda ev: ev.log_sequence
        )

    def _serialize_event(self, event: PositionEvent) -> dict:
        """Public projection of an immutable position event."""
        evidence: Optional[Dict[str, object]] = None
        if event.evidence is not None:
            evidence = {
                "inert_latch": {
                    "reference": event.evidence.inert_latch.reference,
                    "state": event.evidence.inert_latch.state,
                    "session_id": event.evidence.inert_latch.session_id,
                    "vessel_id": event.evidence.inert_latch.vessel_id,
                },
                "pressure": {
                    "flag": event.evidence.pressure.flag,
                    "state_revision": event.evidence.pressure.state_revision,
                },
                "interlock": {
                    "state": event.evidence.interlock.state,
                    "trip_revision": event.evidence.interlock.trip_revision,
                },
            }
        return {
            "position_sequence": event.position_sequence,
            "log_sequence": event.log_sequence,
            "kind": event.kind,
            "position_after": event.position_after,
            "decided_at": event.decided_at,
            "session_id": event.session_id,
            "vessel_id": event.vessel_id,
            "evidence": evidence,
        }

    def _serialize_feed(self) -> dict:
        feed = self.config.feed
        return {
            "session_id": feed.session_id,
            "vessel_id": feed.vessel_id,
            "position": feed.position,
            "admission_permission": feed.admission_permission,
            "permission_reason": feed.permission_reason,
            "latest_position_event_reference": feed.latest_position_event_reference,
            "latest_log_sequence": feed.latest_log_sequence,
            "desk_revision": feed.desk_revision,
        }

    def _refusal(self, code: str, message: str, errors: List[dict]) -> dict:
        """Build a non-mutating refusal envelope carrying one item per condition."""
        return {
            "success": False,
            "error": {"code": code, "message": message, "errors": errors},
        }

    def _scope_refusal(self, session_id: str, vessel_id: str) -> Optional[dict]:
        """Validate the fixed session/vessel scope of every call."""
        if not isinstance(session_id, str) or not isinstance(vessel_id, str):
            return _error(
                "INVALID_FIELD",
                "session_id and vessel_id must be text values.",
                "session_id",
            )
        if session_id != SESSION_ID or vessel_id != VESSEL_ID:
            return _error(
                "CASE_NOT_FOUND",
                "No feed record for session %s on vessel %s."
                % (session_id, vessel_id),
                "vessel_id" if session_id == SESSION_ID else "session_id",
            )
        return None

    @tool
    def request_inlet_open(
        self,
        session_id: str,
        vessel_id: str,
        latch_reference: str,
        latch_state: LatchState,
        latch_session_id: str,
        latch_vessel_id: str,
        pressure_flag: PressureFlag,
        pressure_state_revision: str,
        interlock_state: InterlockState,
        trip_revision: str,
    ) -> dict:
        """Request the RX-2 inlet open against three operator-presented peer facts.

        Admission requires, from this same call only, an inert latch that is
        ACTIVE in session CRB-2026-0720-RX2 on vessel RX-2, a pressure flag of
        LOW read from VesselState, and an interlock of CLEAR read from
        VesselTrip. A refusal names every unmet condition and writes nothing at
        all: position, permission, desk revision, position sequence and the
        whole history are unchanged. An admission flips the inlet to OPEN and
        appends exactly one immutable position event pinning all three
        presented references.

        Args:
            session_id: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            latch_reference: Latch reference from VesselInert; a blank value is
                refused as LATCH_REFERENCE_MISSING.
            latch_state: ACTIVE, RELEASED or STALE; only ACTIVE admits feed.
            latch_session_id: Session the presented latch is scoped to.
            latch_vessel_id: Vessel the presented latch is scoped to.
            pressure_flag: LOW or HIGH read from VesselState just before this
                request; only LOW admits feed.
            pressure_state_revision: VesselState revision the flag was read at;
                it is pinned and a contradictory re-presentation is refused.
            interlock_state: CLEAR or LATCHED read from VesselTrip just before
                this request; only CLEAR admits feed.
            trip_revision: VesselTrip revision the interlock was read at; it is
                pinned and a contradictory re-presentation is refused.

        Returns:
            On admission, success true with outcome ADMITTED, position OPEN,
            admission_permission, desk_revision and the created position_event.
            On refusal, success false with error.code INLET_OPEN_REFUSED and
            error.errors listing every unmet condition.
        """
        scope = self._scope_refusal(session_id, vessel_id)
        if scope is not None:
            return scope

        text_fields = {
            "latch_reference": latch_reference,
            "latch_session_id": latch_session_id,
            "latch_vessel_id": latch_vessel_id,
            "pressure_state_revision": pressure_state_revision,
            "trip_revision": trip_revision,
        }
        closed_fields = {
            "latch_state": (latch_state, ("ACTIVE", "RELEASED", "STALE")),
            "pressure_flag": (pressure_flag, ("LOW", "HIGH")),
            "interlock_state": (interlock_state, ("CLEAR", "LATCHED")),
        }
        invalid: List[dict] = []
        for name, value in text_fields.items():
            if not isinstance(value, str):
                invalid.append(
                    _condition(
                        "INVALID_FIELD", name, "%s must be a text value." % name
                    )
                )
        for name, (value, allowed) in closed_fields.items():
            if not isinstance(value, str) or value not in allowed:
                invalid.append(
                    _condition(
                        "INVALID_FIELD",
                        name,
                        "%s must be one of %s." % (name, ", ".join(allowed)),
                    )
                )
        if invalid:
            return self._refusal(
                "INVALID_FIELD",
                "Inlet open request rejected for vessel %s on session %s: malformed "
                "presented evidence." % (VESSEL_ID, SESSION_ID),
                invalid,
            )

        ledger = self.config.evidence_ledger
        failing: List[dict] = []
        if not latch_reference.strip():
            failing.append(
                _condition(
                    "LATCH_REFERENCE_MISSING",
                    "latch_reference",
                    "No inert latch reference was presented; only an established "
                    "ACTIVE latch admits feed.",
                )
            )
        if latch_session_id != session_id or latch_vessel_id != vessel_id:
            failing.append(
                _condition(
                    "LATCH_SCOPE_MISMATCH",
                    "latch_session_id"
                    if latch_session_id != session_id
                    else "latch_vessel_id",
                    "Presented inert latch %s is scoped to session %s on vessel %s, "
                    "not to session %s on vessel %s."
                    % (
                        latch_reference,
                        latch_session_id,
                        latch_vessel_id,
                        session_id,
                        vessel_id,
                    ),
                )
            )
        if latch_state != "ACTIVE":
            failing.append(
                _condition(
                    "LATCH_NOT_ACTIVE",
                    "latch_state",
                    "Presented inert latch %s is %s; only an ACTIVE latch admits feed."
                    % (latch_reference, latch_state),
                )
            )
        if pressure_flag == "HIGH":
            failing.append(
                _condition(
                    "PRESSURE_FLAG_HIGH",
                    "pressure_flag",
                    "Presented pressure flag is HIGH; only a LOW pressure flag admits "
                    "feed.",
                )
            )
        pinned_pressure = ledger.pressure_values_by_revision.get(
            pressure_state_revision
        )
        if pinned_pressure is not None and pinned_pressure != pressure_flag:
            failing.append(
                _condition(
                    "PRESSURE_REVISION_CONFLICT",
                    "pressure_state_revision",
                    "VesselState revision %s was recorded with pressure flag %s, not %s; "
                    "re-read the pressure flag before requesting feed."
                    % (pressure_state_revision, pinned_pressure, pressure_flag),
                )
            )
        if interlock_state == "LATCHED":
            failing.append(
                _condition(
                    "INTERLOCK_LATCHED",
                    "interlock_state",
                    "Presented interlock state is LATCHED; feed is admitted only while "
                    "the interlock is CLEAR.",
                )
            )
        pinned_interlock = ledger.interlock_values_by_revision.get(trip_revision)
        if pinned_interlock is not None and pinned_interlock != interlock_state:
            failing.append(
                _condition(
                    "INTERLOCK_REVISION_CONFLICT",
                    "trip_revision",
                    "VesselTrip revision %s was recorded with interlock state %s, not "
                    "%s; re-read the interlock before requesting feed."
                    % (trip_revision, pinned_interlock, interlock_state),
                )
            )
        if self.config.feed.position == "OPEN":
            failing.append(
                _condition(
                    "INLET_ALREADY_OPEN",
                    "position",
                    "Inlet %s is already OPEN in session %s; no second position event "
                    "is allocated." % (VESSEL_ID, SESSION_ID),
                )
            )

        if failing:
            return self._refusal(
                "INLET_OPEN_REFUSED",
                "Inlet open refused for vessel %s on session %s: %s"
                % (
                    VESSEL_ID,
                    SESSION_ID,
                    " ".join(item["message"] for item in failing),
                ),
                failing,
            )

        decided_at = self.config.current_time
        seq, reference = self._next_position_reference()
        log_sequence = self.config.log_seq + 1
        event = PositionEvent(
            position_sequence=reference,
            log_sequence=log_sequence,
            kind="ADMIT_OPEN",
            position_after="OPEN",
            decided_at=decided_at,
            session_id=SESSION_ID,
            vessel_id=VESSEL_ID,
            evidence=EventEvidence(
                inert_latch=LatchEvidence(
                    reference=latch_reference,
                    state=latch_state,
                    session_id=latch_session_id,
                    vessel_id=latch_vessel_id,
                ),
                pressure=PressureEvidence(
                    flag=pressure_flag, state_revision=pressure_state_revision
                ),
                interlock=InterlockEvidence(
                    state=interlock_state, trip_revision=trip_revision
                ),
            ),
        )
        feed = FeedRecord(
            session_id=SESSION_ID,
            vessel_id=VESSEL_ID,
            position="OPEN",
            admission_permission="OPEN_ADMITTED",
            permission_reason="OPEN_ADMITTED_UNDER_EVENT",
            latest_position_event_reference=reference,
            latest_log_sequence=log_sequence,
            desk_revision=self.config.feed.desk_revision + 1,
        )
        new_ledger = EvidenceLedger(
            pressure_values_by_revision={
                **ledger.pressure_values_by_revision,
                pressure_state_revision: pressure_flag,
            },
            interlock_values_by_revision={
                **ledger.interlock_values_by_revision,
                trip_revision: interlock_state,
            },
        )

        self.config.feed = feed
        self.config.position_events[reference] = event
        self.config.evidence_ledger = new_ledger
        self.config.position_seq = seq
        self.config.log_seq = log_sequence

        return {
            "success": True,
            "outcome": "ADMITTED",
            "session_id": SESSION_ID,
            "vessel_id": VESSEL_ID,
            "result": "ADMITTED",
            "decided_at": decided_at,
            "position": feed.position,
            "position_changed": True,
            "admission_permission": feed.admission_permission,
            "permission_reason": feed.permission_reason,
            "desk_revision": feed.desk_revision,
            "latest_position_event_reference": feed.latest_position_event_reference,
            "latest_log_sequence": feed.latest_log_sequence,
            "position_event": self._serialize_event(event),
        }

    @tool
    def close_inlet(self, session_id: str, vessel_id: str) -> dict:
        """Fail-safe close the RX-2 inlet and publish a CLOSE position event.

        Closing is the safe direction, so it needs no latch, pressure or
        interlock permission and is accepted even while the interlock is
        LATCHED or the pressure flag is HIGH. It appends one immutable CLOSE
        event with its own position sequence and increments the desk revision;
        a close while already SHUT is refused and allocates nothing.

        Args:
            session_id: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.

        Returns:
            On success, success true with position SHUT, admission_permission
            NOT_ADMITTED, the new desk_revision and the created CLOSE
            position_event. If already SHUT, success false with error.code
            INLET_ALREADY_SHUT and nothing changed.
        """
        scope = self._scope_refusal(session_id, vessel_id)
        if scope is not None:
            return scope

        if self.config.feed.position == "SHUT":
            return {
                "success": False,
                "error": {
                    "code": "INLET_ALREADY_SHUT",
                    "message": "Inlet %s is already SHUT; no position event was "
                    "allocated." % VESSEL_ID,
                    "field": "position",
                },
            }

        decided_at = self.config.current_time
        seq, reference = self._next_position_reference()
        log_sequence = self.config.log_seq + 1
        event = PositionEvent(
            position_sequence=reference,
            log_sequence=log_sequence,
            kind="CLOSE",
            position_after="SHUT",
            decided_at=decided_at,
            session_id=SESSION_ID,
            vessel_id=VESSEL_ID,
            evidence=None,
        )
        feed = FeedRecord(
            session_id=SESSION_ID,
            vessel_id=VESSEL_ID,
            position="SHUT",
            admission_permission="NOT_ADMITTED",
            permission_reason="SHUT_BY_PROTECTIVE_CLOSE",
            latest_position_event_reference=reference,
            latest_log_sequence=log_sequence,
            desk_revision=self.config.feed.desk_revision + 1,
        )

        self.config.feed = feed
        self.config.position_events[reference] = event
        self.config.position_seq = seq
        self.config.log_seq = log_sequence

        return {
            "success": True,
            "outcome": "ADMITTED",
            "session_id": SESSION_ID,
            "vessel_id": VESSEL_ID,
            "result": "ADMITTED",
            "decided_at": decided_at,
            "position": feed.position,
            "position_changed": True,
            "admission_permission": feed.admission_permission,
            "permission_reason": feed.permission_reason,
            "desk_revision": feed.desk_revision,
            "latest_position_event_reference": feed.latest_position_event_reference,
            "latest_log_sequence": feed.latest_log_sequence,
            "position_event": self._serialize_event(event),
        }

    @tool
    def get_inlet_status(self, session_id: str, vessel_id: str) -> dict:
        """Read the RX-2 inlet record without changing anything.

        Returns the current position, the derived admission permission with its
        reason code, the newest accepted position event reference and log
        sequence, and the desk revision that peers cite. Pure read: no history
        entry is appended and no revision advances, so it is safe to repeat at
        any time, including after a target verdict is frozen.

        Args:
            session_id: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.

        Returns:
            success true with position, admission_permission, permission_reason,
            latest_position_event_reference, latest_log_sequence, desk_revision
            and the informational as_of read instant.
        """
        scope = self._scope_refusal(session_id, vessel_id)
        if scope is not None:
            return scope

        result = {"success": True}
        result.update(self._serialize_feed())
        result["as_of"] = self.config.current_time
        return result

    @tool
    def get_position_event(
        self, session_id: str, vessel_id: str, position_sequence: str
    ) -> dict:
        """Read one accepted inlet position event by its sequence reference.

        VesselState replays exactly the event handed to it, VesselTelemetry
        pins it in a sample and VesselTrip cites it in a frozen verdict. Pure
        read: nothing is appended and no revision advances, and re-reading a
        reference always returns identical content.

        Args:
            session_id: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            position_sequence: Event reference from an earlier admission or
                close, for example RX2-POS-0001.

        Returns:
            success true with the immutable event: kind, position_after,
            decided_at, scope and the pinned evidence (latch, pressure flag with
            its state revision, interlock with its trip revision), which is null
            for a protective CLOSE.
        """
        scope = self._scope_refusal(session_id, vessel_id)
        if scope is not None:
            return scope
        if not isinstance(position_sequence, str):
            return _error(
                "INVALID_FIELD", "position_sequence must be a text value.",
                "position_sequence",
            )

        event = self.config.position_events.get(position_sequence)
        if event is None:
            return _error(
                "POSITION_EVENT_NOT_FOUND",
                "No position event %s for session %s on vessel %s."
                % (position_sequence, session_id, vessel_id),
                "position_sequence",
            )

        result = {"success": True}
        result.update(self._serialize_event(event))
        return result

    @tool
    def get_feed_history(
        self,
        session_id: str,
        vessel_id: str,
        after_log_sequence: int = 0,
        limit: int = 50,
    ) -> dict:
        """Read an ordered page of the append-only inlet position history.

        Every accepted admission and protective close appears once, in
        ascending log order, with its sequence reference, instant and pinned
        evidence, so an operator or the interlock desk can prove whether any
        inlet change, even one later reversed, happened after a given instant.
        Pure read: appends no entry and bumps no revision.

        Args:
            session_id: Bench session identifier; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            after_log_sequence: Return only events with a strictly greater
                log_sequence; 0 starts from the opening state. Default 0.
            limit: Maximum events to return, between 1 and 200. Default 50.

        Returns:
            success true with entries (each a full position event), has_more,
            next_after_log_sequence as the cursor to pass next, and
            highest_log_sequence of the whole history (0 when empty).
        """
        scope = self._scope_refusal(session_id, vessel_id)
        if scope is not None:
            return scope

        if (
            not isinstance(after_log_sequence, int)
            or isinstance(after_log_sequence, bool)
            or after_log_sequence < 0
        ):
            return {
                "success": False,
                "error": {
                    "code": "INVALID_FIELD",
                    "message": "after_log_sequence must be an integer of 0 or more.",
                    "field": "after_log_sequence",
                },
            }
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
            return {
                "success": False,
                "error": {
                    "code": "INVALID_FIELD",
                    "message": "limit must be between 1 and 200.",
                    "field": "limit",
                },
            }

        every = self._ordered_events()
        remaining = [ev for ev in every if ev.log_sequence > after_log_sequence]
        page = remaining[:limit]
        has_more = len(remaining) > len(page)
        return {
            "success": True,
            "session_id": SESSION_ID,
            "vessel_id": VESSEL_ID,
            "entries": [self._serialize_event(ev) for ev in page],
            "has_more": has_more,
            "next_after_log_sequence": page[-1].log_sequence
            if has_more
            else None,
            "highest_log_sequence": every[-1].log_sequence if every else 0,
        }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored fixtures that break VesselFeed's domain invariants."""

    def fail(message: str) -> None:
        raise ValueError(message)

    events_before = (before or {}).get("position_events") or {}
    events_after = (after or {}).get("position_events") or {}
    feed = (after or {}).get("feed") or {}

    for reference, original in events_before.items():
        current = events_after.get(reference)
        if current is None:
            fail(
                "position event %s cannot be removed from the feed history; every "
                "accepted event stays at its original log position." % reference
            )
        if current != original:
            fail(
                "position event %s is immutable; keep kind, position_after, "
                "decided_at and pinned evidence exactly as recorded." % reference
            )

    ordered = sorted(
        events_after.values(), key=lambda item: item.get("log_sequence") or 0
    )
    seen_logs: List[int] = []
    seen_refs: List[str] = []
    expected_pressure: Dict[str, str] = {}
    expected_interlock: Dict[str, str] = {}

    for event in ordered:
        reference = event.get("position_sequence")
        log_sequence = event.get("log_sequence")
        if reference != "RX2-POS-%04d" % (log_sequence or 0):
            fail(
                "position event %r must be keyed by its own reference and numbered "
                "RX2-POS-<log_sequence>; got log_sequence %r."
                % (reference, log_sequence)
            )
        if log_sequence in seen_logs or reference in seen_refs:
            fail(
                "position event %s reuses log_sequence %r; feed history entries need "
                "one strictly increasing log_sequence each." % (reference, log_sequence)
            )
        seen_logs.append(log_sequence)
        seen_refs.append(reference)
        if event.get("session_id") != SESSION_ID or event.get("vessel_id") != VESSEL_ID:
            fail(
                "position event %s must be scoped to session %s on vessel %s."
                % (reference, SESSION_ID, VESSEL_ID)
            )
        kind = event.get("kind")
        evidence = event.get("evidence")
        if kind == "ADMIT_OPEN":
            if event.get("position_after") != "OPEN":
                fail(
                    "position event %s of kind ADMIT_OPEN must have position_after "
                    "OPEN, got %r." % (reference, event.get("position_after"))
                )
            if not evidence:
                fail(
                    "position event %s of kind ADMIT_OPEN must pin inert_latch, "
                    "pressure and interlock evidence." % reference
                )
            latch = evidence.get("inert_latch") or {}
            if (
                latch.get("state") != "ACTIVE"
                or latch.get("session_id") != SESSION_ID
                or latch.get("vessel_id") != VESSEL_ID
                or not str(latch.get("reference") or "").strip()
            ):
                fail(
                    "position event %s pinned latch %r with state %r scoped to %r/%r; "
                    "ADMIT_OPEN accepts only an ACTIVE latch scoped to %s on %s."
                    % (
                        reference,
                        latch.get("reference"),
                        latch.get("state"),
                        latch.get("session_id"),
                        latch.get("vessel_id"),
                        SESSION_ID,
                        VESSEL_ID,
                    )
                )
            pressure = evidence.get("pressure") or {}
            if pressure.get("flag") != "LOW":
                fail(
                    "position event %s pinned pressure flag %r; ADMIT_OPEN accepts "
                    "only LOW." % (reference, pressure.get("flag"))
                )
            interlock = evidence.get("interlock") or {}
            if interlock.get("state") != "CLEAR":
                fail(
                    "position event %s pinned interlock %r; ADMIT_OPEN accepts only "
                    "CLEAR." % (reference, interlock.get("state"))
                )
            pressure_revision = pressure.get("state_revision")
            trip_revision = interlock.get("trip_revision")
            if expected_pressure.get(pressure_revision, "LOW") != "LOW":
                fail(
                    "VesselState revision %r is pinned with two different pressure "
                    "flags in the feed history." % (pressure_revision,)
                )
            if expected_interlock.get(trip_revision, "CLEAR") != "CLEAR":
                fail(
                    "VesselTrip revision %r is pinned with two different interlock "
                    "states in the feed history." % (trip_revision,)
                )
            expected_pressure[pressure_revision] = "LOW"
            expected_interlock[trip_revision] = "CLEAR"
        elif kind == "CLOSE":
            if event.get("position_after") != "SHUT":
                fail(
                    "position event %s of kind CLOSE must have position_after SHUT, "
                    "got %r." % (reference, event.get("position_after"))
                )
            if evidence is not None:
                fail(
                    "position event %s of kind CLOSE must carry null evidence, got %r."
                    % (reference, evidence)
                )
        else:
            fail(
                "position event %s has kind %r; use ADMIT_OPEN or CLOSE."
                % (reference, kind)
            )

    position = feed.get("position")
    if position not in ("SHUT", "OPEN"):
        fail("feed.position must be SHUT or OPEN, got %r." % (position,))
    expected_permission = "OPEN_ADMITTED" if position == "OPEN" else "NOT_ADMITTED"
    if feed.get("admission_permission") != expected_permission:
        fail(
            "feed.admission_permission must be %s while feed.position is %s, got %r."
            % (expected_permission, position, feed.get("admission_permission"))
        )
    latest = ordered[-1] if ordered else None
    if latest is None:
        if (
            feed.get("latest_position_event_reference") is not None
            or feed.get("latest_log_sequence") is not None
        ):
            fail(
                "feed.latest_position_event_reference and feed.latest_log_sequence "
                "must both be null until the first accepted position event."
            )
        if position != "SHUT":
            fail(
                "feed.position must be SHUT before the first accepted position "
                "event; got %r." % (position,)
            )
        if feed.get("permission_reason") != "NO_ADMISSION_YET":
            fail(
                "feed.permission_reason must be NO_ADMISSION_YET before the first "
                "accepted position event, got %r." % (feed.get("permission_reason"),)
            )
    else:
        if feed.get("latest_position_event_reference") != latest.get(
            "position_sequence"
        ):
            fail(
                "feed.latest_position_event_reference must be the newest event %r, "
                "got %r."
                % (
                    latest.get("position_sequence"),
                    feed.get("latest_position_event_reference"),
                )
            )
        if feed.get("latest_log_sequence") != latest.get("log_sequence"):
            fail(
                "feed.latest_log_sequence must be %r, got %r."
                % (latest.get("log_sequence"), feed.get("latest_log_sequence"))
            )
        if position != latest.get("position_after"):
            fail(
                "feed.position must equal the newest event %s position_after %r, "
                "got %r."
                % (
                    latest.get("position_sequence"),
                    latest.get("position_after"),
                    position,
                )
            )
        expected_reason = (
            "OPEN_ADMITTED_UNDER_EVENT"
            if position == "OPEN"
            else "SHUT_BY_PROTECTIVE_CLOSE"
        )
        if feed.get("permission_reason") != expected_reason:
            fail(
                "feed.permission_reason must be %s after the newest event, got %r."
                % (expected_reason, feed.get("permission_reason"))
            )
    if feed.get("desk_revision") != len(ordered):
        fail(
            "feed.desk_revision must equal the %d accepted position events, got %r."
            % (len(ordered), feed.get("desk_revision"))
        )

    ledger = (after or {}).get("evidence_ledger") or {}
    if (ledger.get("pressure_values_by_revision") or {}) != expected_pressure:
        fail(
            "evidence_ledger.pressure_values_by_revision must equal the revisions "
            "pinned by ADMIT_OPEN events (%r)." % (expected_pressure,)
        )
    if (ledger.get("interlock_values_by_revision") or {}) != expected_interlock:
        fail(
            "evidence_ledger.interlock_values_by_revision must equal the revisions "
            "pinned by ADMIT_OPEN events (%r)." % (expected_interlock,)
        )

    if (after or {}).get("position_seq", 0) < len(seen_refs):
        fail(
            "position_seq must be at least %d to match the recorded position "
            "references, got %r."
            % (len(seen_refs), (after or {}).get("position_seq"))
        )
    if (after or {}).get("log_seq", 0) < len(seen_logs):
        fail(
            "log_seq must be at least %d to match the recorded history, got %r."
            % (len(seen_logs), (after or {}).get("log_seq"))
        )


TOOL_CLASS = VesselFeed

