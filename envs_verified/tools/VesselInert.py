"""VesselInert: inert-latch keeper console for the ChemReactorBench offline control bench.

Owns the session-scoped inert latch for vessel RX-2 in bench session
CRB-2026-0720-RX2.  It never moves valves and never reports temperature or
pressure facts; it grants, reads back, invalidates and releases the latch that
VesselFeed re-checks before admitting feed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Constants and static fixtures
# ---------------------------------------------------------------------------

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
OPENING_DISPLAY = "2026-07-20T10:00:00-04:00"

BENCH_SESSION_ID = "CRB-2026-0720-RX2"
BENCH_VESSEL_ID = "RX-2"
BENCH_OPERATOR = "Ilse Brandt"
BENCH_SITE = "Sable Point Process Works control-room training bench, Buffalo, New York, USA"
BENCH_DISPLAY_ZONE = "America/New_York (EDT, UTC-4)"

LATCH_REFERENCE_PREFIX = "LATCH-CRB-2026-0720-RX2-"

LatchState = Literal["ACTIVE", "RELEASED", "STALE"]
InterlockState = Literal["CLEAR", "LATCHED"]
HistoryKind = Literal["ESTABLISHED", "RELEASED", "MARKED_STALE", "REFUSED_ATTEMPT"]

PEER_CONDITIONS_REQUIRED: List[Dict[str, str]] = [
    {"desk": "VesselState", "fact": "pressure_flag", "required_value": "LOW"},
    {"desk": "VesselTrip", "fact": "interlock_state", "required_value": "CLEAR"},
]


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------


class BenchScope(BaseModel):
    """Static reference fixture for the bench session and vessel."""

    session_id: str = Field(description="Bench session key.")
    vessel_id: str = Field(description="Vessel key.")
    operator: str = Field(description="Bench operator on duty.")
    site: str = Field(description="Fictional training bench location.")
    display_zone: str = Field(description="Display time zone for the bench clock.")
    opening_instant: str = Field(description="UTC ISO-8601 opening instant of the session.")


class StaleCause(BaseModel):
    """Immutable evidence of the recorded interlock latch that invalidated a grant."""

    interlock_reference: str = Field(description="Interlock record reference presented by VesselTrip.")
    interlock_sequence: str = Field(description="Sequence reference of the recorded interlock latch.")
    interlock_state: InterlockState = Field(description="Presented interlock state; only LATCHED invalidates.")
    recorded_at: str = Field(description="UTC ISO-8601 instant the staleness was recorded here.")


class InertLatch(BaseModel):
    """One inert-latch grant for the bench scope."""

    latch_reference: str = Field(description="Opaque identifier of this grant.")
    session_id: str = Field(description="Bench session this grant is scoped to.")
    vessel_id: str = Field(description="Vessel this grant is scoped to.")
    state: LatchState = Field(description="Latch state code: ACTIVE, RELEASED or STALE.")
    latch_revision: int = Field(default=1, ge=1, description="State-only monotonic revision of this grant.")
    established_at: str = Field(description="UTC ISO-8601 instant this grant was established.")
    last_changed_at: str = Field(description="UTC ISO-8601 instant of the last state transition.")
    stale_cause: Optional[StaleCause] = Field(default=None, description="Evidence of the invalidating interlock latch; set only while STALE-or-later.")
    released_at: Optional[str] = Field(default=None, description="UTC ISO-8601 release instant; set only when RELEASED.")
    release_reason: Optional[str] = Field(default=None, description="Operator-supplied reason stored on release.")
    superseded_by: Optional[str] = Field(default=None, description="Reference of the newer grant that replaced this record.")


class LatchHistoryEntry(BaseModel):
    """Append-only history entry; transitions and refused attempts share one stream."""

    history_sequence: int = Field(ge=1, description="Monotonic append order across all entries.")
    kind: HistoryKind = Field(description="ESTABLISHED, RELEASED, MARKED_STALE or REFUSED_ATTEMPT.")
    at: str = Field(description="UTC ISO-8601 instant of the entry.")
    actor: str = Field(description="Operator or console label.")
    latch_reference: str = Field(description="Latch reference the entry concerns.")
    from_state: Optional[LatchState] = Field(default=None, description="State before a transition; null for refusals.")
    to_state: Optional[LatchState] = Field(default=None, description="State after a transition; null for refusals.")
    latch_revision_after: Optional[int] = Field(default=None, description="Record revision after a transition; null for refusals.")
    caused_by: Optional[Dict[str, str]] = Field(default=None, description="Presented peer evidence cited by the entry.")
    reason_code: Optional[str] = Field(default=None, description="Reason code for refused attempts.")
    message: Optional[str] = Field(default=None, description="Human-readable explanation for refused attempts.")


class MainModel(BaseModel):
    """Complete state of the VesselInert desk."""

    scope: BenchScope = Field(
        default_factory=lambda: BenchScope(
            session_id=BENCH_SESSION_ID,
            vessel_id=BENCH_VESSEL_ID,
            operator=BENCH_OPERATOR,
            site=BENCH_SITE,
            display_zone=BENCH_DISPLAY_ZONE,
            opening_instant=OPENING_INSTANT,
        ),
        description="Bench session/vessel fixture.",
    )
    current_time: str = Field(default=OPENING_INSTANT, description="Desk clock in UTC ISO-8601.")
    latches: Dict[str, InertLatch] = Field(default_factory=dict, description="Grant records keyed by latch reference.")
    current_latch_reference: Optional[str] = Field(default=None, description="Reference of the scope's current grant.")
    history: List[LatchHistoryEntry] = Field(default_factory=list, description="Append-only latch history in append order.")
    latch_reference_seq: int = Field(default=0, ge=0, description="Ordinal counter used to mint latch references.")
    history_sequence_seq: int = Field(default=0, ge=0, description="Counter for history sequence numbers.")


DATABASE_SCHEMA = [BenchScope, StaleCause, InertLatch, LatchHistoryEntry, MainModel]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/scope",
        "/current_latch_reference",
        "/latches",
        "/history",
        "/latch_reference_seq",
        "/history_sequence_seq",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/latches/*/latch_reference",
        "/latches/*/session_id",
        "/latches/*/vessel_id",
        "/latches/*/established_at",
    ],
    "collections": {
        "/latches": {
            "key": "latch_reference",
            "counter": "/latch_reference_seq",
            "counter_prefix": LATCH_REFERENCE_PREFIX,
        },
    },
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant, returning None when it is not a usable instant."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _format_instant(value: datetime) -> str:
    """Render an instant as UTC ISO-8601 with a literal Z."""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant_text(value: str) -> Optional[str]:
    """Parse and re-render a caller instant, preserving the canonical reading."""
    parsed = _parse_instant(value)
    if parsed is None:
        return None
    return _format_instant(parsed)


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the shared error envelope."""
    body: dict = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"success": False, "error": body}


def _latch_public(record: InertLatch, current_reference: Optional[str]) -> dict:
    """Serialize a latch record as published by this desk."""
    return {
        "latch_reference": record.latch_reference,
        "session_id": record.session_id,
        "vessel_id": record.vessel_id,
        "state": record.state,
        "latch_revision": record.latch_revision,
        "established_at": record.established_at,
        "last_changed_at": record.last_changed_at,
        "stale_cause": (
            {
                "interlock_reference": record.stale_cause.interlock_reference,
                "interlock_sequence": record.stale_cause.interlock_sequence,
                "interlock_state": record.stale_cause.interlock_state,
                "recorded_at": record.stale_cause.recorded_at,
            }
            if record.stale_cause is not None
            else None
        ),
        "released_at": record.released_at,
        "release_reason": record.release_reason,
        "superseded_by": record.superseded_by,
        "admitting": _admitting(record, current_reference),
    }


def _latch_brief(record: InertLatch, current_reference: Optional[str]) -> dict:
    """Compact latch view used inside recorded-refusal envelopes."""
    return {
        "latch_reference": record.latch_reference,
        "session_id": record.session_id,
        "vessel_id": record.vessel_id,
        "state": record.state,
        "latch_revision": record.latch_revision,
        "established_at": record.established_at,
        "last_changed_at": record.last_changed_at,
        "stale_cause": (
            {
                "interlock_reference": record.stale_cause.interlock_reference,
                "interlock_sequence": record.stale_cause.interlock_sequence,
                "interlock_state": record.stale_cause.interlock_state,
                "recorded_at": record.stale_cause.recorded_at,
            }
            if record.stale_cause is not None
            else None
        ),
        "released_at": record.released_at,
        "release_reason": record.release_reason,
        "superseded_by": record.superseded_by,
        "admitting": _admitting(record, current_reference),
    }


def _admitting(record: InertLatch, current_reference: Optional[str]) -> bool:
    """A record admits only when it is the scope's current grant and ACTIVE."""
    return record.state == "ACTIVE" and record.latch_reference == current_reference


def _history_public(entry: LatchHistoryEntry) -> dict:
    """Serialize one history entry."""
    return {
        "history_sequence": entry.history_sequence,
        "kind": entry.kind,
        "at": entry.at,
        "actor": entry.actor,
        "latch_reference": entry.latch_reference,
        "from_state": entry.from_state,
        "to_state": entry.to_state,
        "latch_revision_after": entry.latch_revision_after,
        "caused_by": dict(entry.caused_by) if entry.caused_by is not None else None,
        "reason_code": entry.reason_code,
        "message": entry.message,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class VesselInert:
    """Inert-latch keeper console for the ChemReactorBench offline control bench."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _scope_error(self, session_id: str, vessel_id: str) -> Optional[dict]:
        """Validate the presented scope against the bench fixture."""
        scope = self.config.scope
        if not isinstance(session_id, str) or session_id != scope.session_id:
            return _error(
                "UNKNOWN_SCOPE",
                "Session/vessel pair is not the bench fixture "
                + scope.session_id
                + " / "
                + scope.vessel_id
                + ".",
                "session_id",
            )
        if not isinstance(vessel_id, str) or vessel_id != scope.vessel_id:
            return _error(
                "UNKNOWN_SCOPE",
                "Session/vessel pair is not the bench fixture "
                + scope.session_id
                + " / "
                + scope.vessel_id
                + ".",
                "vessel_id",
            )
        return None

    def _desk_now(self) -> datetime:
        """Desk clock as a parsed instant (falls back to the opening instant)."""
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return _parse_instant(OPENING_INSTANT)  # type: ignore[return-value]
        return parsed

    def _current_latch(self) -> Optional[InertLatch]:
        """The scope's current grant record, if any."""
        reference = self.config.current_latch_reference
        if reference is None:
            return None
        return self.config.latches.get(reference)

    def _scope_grants(self) -> List[InertLatch]:
        """All grants belonging to the bench scope in establishment order."""
        scope = self.config.scope
        rows = [
            row
            for row in self.config.latches.values()
            if row.session_id == scope.session_id and row.vessel_id == scope.vessel_id
        ]
        rows.sort(key=lambda row: (row.established_at, row.latch_reference))
        return rows

    def _next_latch_reference(self) -> str:
        """Mint a fresh latch reference that is not already present anywhere in state."""
        ordinal = self.config.latch_reference_seq
        while True:
            ordinal += 1
            candidate = LATCH_REFERENCE_PREFIX + str(ordinal).zfill(3)
            if candidate not in self.config.latches:
                self.config.latch_reference_seq = ordinal
                return candidate

    def _append_history(
        self,
        kind: HistoryKind,
        at: str,
        latch_reference: str,
        from_state: Optional[LatchState] = None,
        to_state: Optional[LatchState] = None,
        latch_revision_after: Optional[int] = None,
        caused_by: Optional[Dict[str, str]] = None,
        reason_code: Optional[str] = None,
        message: Optional[str] = None,
    ) -> LatchHistoryEntry:
        """Append one history entry and return it."""
        self.config.history_sequence_seq += 1
        entry = LatchHistoryEntry(
            history_sequence=self.config.history_sequence_seq,
            kind=kind,
            at=at,
            actor=self.config.scope.operator,
            latch_reference=latch_reference,
            from_state=from_state,
            to_state=to_state,
            latch_revision_after=latch_revision_after,
            caused_by=caused_by,
            reason_code=reason_code,
            message=message,
        )
        self.config.history.append(entry)
        return entry

    def _resolve_event_at(
        self,
        event_at: Optional[str],
        floor: str,
    ) -> dict:
        """Resolve an optional caller instant into a stored UTC instant."""
        if event_at is None:
            return {"ok": True, "at": _format_instant(self._desk_now())}
        if not isinstance(event_at, str):
            return _error(
                "INVALID_EVENT_TIME",
                "event_at must be a UTC ISO-8601 instant string such as 2026-07-20T14:05:00Z.",
                "event_at",
            )
        rendered = _instant_text(event_at)
        if rendered is None:
            return _error(
                "INVALID_EVENT_TIME",
                "event_at must be a timezone-bearing ISO-8601 instant; offsets such as Z or -04:00 are required.",
                "event_at",
            )
        parsed = _parse_instant(rendered)
        floor_parsed = _parse_instant(floor) or _parse_instant(OPENING_INSTANT)
        now = self._desk_now()
        assert parsed is not None and floor_parsed is not None
        if parsed < floor_parsed or parsed > now:
            return _error(
                "INVALID_EVENT_TIME",
                "event_at must not be earlier than "
                + _format_instant(floor_parsed)
                + " and not later than the desk clock "
                + _format_instant(now)
                + ".",
                "event_at",
            )
        return {"ok": True, "at": rendered}

    def _history_head(self) -> int:
        """Highest history sequence issued so far (0 when the stream is empty)."""
        if not self.config.history:
            return 0
        return self.config.history[-1].history_sequence

    def _state_reason_code(self, record: Optional[InertLatch]) -> str:
        """Scope-level latch reason code for a readback."""
        if record is None:
            return "LATCH_NOT_ESTABLISHED"
        if record.state == "ACTIVE":
            return "LATCH_ACTIVE"
        if record.state == "STALE":
            return "LATCH_STALE"
        return "LATCH_RELEASED"

    def _recorded_refusal(
        self,
        at: str,
        latch_reference: str,
        reason_code: str,
        message: str,
        record: Optional[InertLatch] = None,
        caused_by: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Append a REFUSED_ATTEMPT entry and build the recorded-refusal envelope."""
        entry = self._append_history(
            kind="REFUSED_ATTEMPT",
            at=at,
            latch_reference=latch_reference,
            caused_by=caused_by,
            reason_code=reason_code,
            message=message,
        )
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "outcome": "REFUSED",
            "changed": False,
            "reason_code": reason_code,
            "message": message,
            "history_sequence": entry.history_sequence,
            "latch": (
                _latch_brief(record, self.config.current_latch_reference)
                if record is not None
                else None
            ),
        }

    def _validate_interlock_evidence(self, raw: Dict[str, str]) -> dict:
        """Validate the presented interlock evidence object."""
        scope = self.config.scope
        if not isinstance(raw, dict):
            return _error(
                "INTERLOCK_EVIDENCE_INCOMPLETE",
                "interlock_evidence must be an object carrying interlock_reference, "
                "interlock_sequence, interlock_state, session_id and vessel_id.",
                "interlock_evidence",
            )
        reference = raw.get("interlock_reference")
        sequence = raw.get("interlock_sequence")
        state = raw.get("interlock_state")
        if not isinstance(reference, str) or not reference.strip():
            return _error(
                "INTERLOCK_EVIDENCE_INCOMPLETE",
                "interlock_evidence.interlock_reference is required and must be the "
                "non-blank reference string published by VesselTrip.",
                "interlock_evidence.interlock_reference",
            )
        if isinstance(sequence, bool) or sequence is None:
            return _error(
                "INTERLOCK_EVIDENCE_INCOMPLETE",
                "interlock_evidence.interlock_sequence is required and must be the "
                "non-blank sequence reference published by VesselTrip.",
                "interlock_evidence.interlock_sequence",
            )
        if isinstance(sequence, int):
            sequence_text = str(sequence)
        elif isinstance(sequence, str) and sequence.strip():
            sequence_text = sequence
        else:
            return _error(
                "INTERLOCK_EVIDENCE_INCOMPLETE",
                "interlock_evidence.interlock_sequence is required and must be the "
                "non-blank sequence reference published by VesselTrip.",
                "interlock_evidence.interlock_sequence",
            )
        if not isinstance(state, str) or state not in ("CLEAR", "LATCHED"):
            return _error(
                "INTERLOCK_EVIDENCE_INCOMPLETE",
                "interlock_evidence.interlock_state must be CLEAR or LATCHED; only "
                "LATCHED invalidates a grant.",
                "interlock_evidence.interlock_state",
            )
        if raw.get("session_id") != scope.session_id or raw.get("vessel_id") != scope.vessel_id:
            return _error(
                "INTERLOCK_SCOPE_MISMATCH",
                "The presented interlock evidence is scoped to another session or "
                "vessel; it must be scoped to "
                + scope.session_id
                + " / "
                + scope.vessel_id
                + ".",
                "interlock_evidence.session_id",
            )
        return {
            "ok": True,
            "evidence": {
                "interlock_reference": reference,
                "interlock_sequence": sequence_text,
                "interlock_state": state,
                "session_id": scope.session_id,
                "vessel_id": scope.vessel_id,
            },
        }

    def _scope_record(
        self, latch_reference: str
    ) -> tuple[Optional[InertLatch], List[InertLatch]]:
        """Resolve a presented reference inside the bench scope, plus all scope grants."""
        grants = self._scope_grants()
        if not isinstance(latch_reference, str):
            return None, grants
        record = self.config.latches.get(latch_reference)
        if record is None:
            return None, grants
        if (
            record.session_id != self.config.scope.session_id
            or record.vessel_id != self.config.scope.vessel_id
        ):
            return None, grants
        return record, grants

    # -- public tools -------------------------------------------------------

    @tool
    def establish_inert_latch(
        self,
        session_id: str,
        vessel_id: str,
        event_at: Optional[str] = None,
    ) -> dict:
        """Establish a fresh session-scoped inert latch for vessel RX-2.

        This is the only authority VesselFeed accepts for inlet admission. It is
        called once at the start of the session and again only as recovery after the
        previous grant went STALE or was released; a grant that is already ACTIVE is
        refused with a recorded refusal and no latch change. The call takes no
        interlock, pressure, temperature or flow input, moves no valve, and does not
        claim that inlet admission is possible.

        Args:
            session_id: Bench session key; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            event_at: Optional UTC ISO-8601 instant with Z for the establishment;
                defaults to the desk clock and must lie between 2026-07-20T14:00:00Z
                and the desk clock.

        Returns:
            outcome ESTABLISHED with changed true, the new history_sequence, the
            superseded_prior reference (or null) and the full latch record carrying
            latch_reference, state ACTIVE, latch_revision 1 and admitting true; a
            recorded refusal returns outcome REFUSED with reason_code
            LATCH_ALREADY_ACTIVE and the still-active latch.
        """
        scope_error = self._scope_error(session_id, vessel_id)
        if scope_error is not None:
            return scope_error
        at_info = self._resolve_event_at(event_at, OPENING_INSTANT)
        if not at_info.get("ok"):
            return at_info
        at = str(at_info["at"])

        current = self._current_latch()
        if current is not None and current.state == "ACTIVE":
            message = (
                "An inert latch is already ACTIVE for this scope; it must be released "
                "or go STALE before a new grant."
            )
            entry = self._append_history(
                kind="REFUSED_ATTEMPT",
                at=at,
                latch_reference=current.latch_reference,
                reason_code="LATCH_ALREADY_ACTIVE",
                message=message,
            )
            return {
                "session_id": self.config.scope.session_id,
                "vessel_id": self.config.scope.vessel_id,
                "outcome": "REFUSED",
                "changed": False,
                "reason_code": "LATCH_ALREADY_ACTIVE",
                "message": message,
                "history_sequence": entry.history_sequence,
                "latch": _latch_brief(current, self.config.current_latch_reference),
            }

        reference = self._next_latch_reference()
        superseded_prior: Optional[str] = None
        if current is not None:
            current.superseded_by = reference
            superseded_prior = current.latch_reference
        record = InertLatch(
            latch_reference=reference,
            session_id=self.config.scope.session_id,
            vessel_id=self.config.scope.vessel_id,
            state="ACTIVE",
            latch_revision=1,
            established_at=at,
            last_changed_at=at,
        )
        self.config.latches[reference] = record
        self.config.current_latch_reference = reference
        entry = self._append_history(
            kind="ESTABLISHED",
            at=at,
            latch_reference=reference,
            from_state=None,
            to_state="ACTIVE",
            latch_revision_after=record.latch_revision,
        )
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "outcome": "ESTABLISHED",
            "changed": True,
            "history_sequence": entry.history_sequence,
            "superseded_prior": superseded_prior,
            "latch": _latch_public(record, self.config.current_latch_reference),
        }

    @tool
    def get_inert_latch(self, session_id: str, vessel_id: str) -> dict:
        """Read back the current inert latch, its scope and its admission view.

        Read-only: no state change, no history entry and no latch_revision bump.

        Args:
            session_id: Bench session key; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.

        Returns:
            established, admitting (true only while the current grant is ACTIVE),
            reason_code for the scope-level latch condition, the full current_latch
            record or null, prior_grants oldest-first, and history_head_sequence.
            Carry current_latch.latch_reference and latch_revision into VesselFeed,
            VesselTelemetry and VesselTrip.
        """
        scope_error = self._scope_error(session_id, vessel_id)
        if scope_error is not None:
            return scope_error

        current = self._current_latch()
        current_reference = current.latch_reference if current is not None else None
        prior_grants = [
            {
                "latch_reference": row.latch_reference,
                "state": row.state,
                "latch_revision": row.latch_revision,
                "superseded_by": row.superseded_by,
            }
            for row in self._scope_grants()
            if row.latch_reference != current_reference
        ]
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "established": current is not None,
            "admitting": _admitting(current, current_reference) if current is not None else False,
            "reason_code": self._state_reason_code(current),
            "current_latch": (
                _latch_public(current, current_reference) if current is not None else None
            ),
            "prior_grants": prior_grants,
            "history_head_sequence": self._history_head(),
            "display_zone": self.config.scope.display_zone,
        }

    @tool
    def check_inlet_clearance(
        self,
        session_id: str,
        vessel_id: str,
        latch_reference: str,
    ) -> dict:
        """Evaluate a specific latch reference about to be presented to VesselFeed.

        Read-only decision covering the latch condition only: VesselFeed still
        requires a presented LOW pressure flag from VesselState and a presented CLEAR
        interlock from VesselTrip. A superseded reference is not clear even when its
        own state reads ACTIVE-less or terminal, and late CLEAR presentations never
        restore a STALE or RELEASED grant.

        Args:
            session_id: Bench session key; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            latch_reference: The latch reference to be presented, normally taken
                from get_inert_latch or establish_inert_latch.

        Returns:
            latch_clear (boolean) with reason_code, the presented reference, the
            scope's current_latch_reference, current_latch_revision, current_latch_state
            and the peer_conditions_required list the feed desk still needs.
        """
        scope_error = self._scope_error(session_id, vessel_id)
        if scope_error is not None:
            return scope_error

        current = self._current_latch()
        current_reference = current.latch_reference if current is not None else None
        grants = self._scope_grants()
        presented = latch_reference if isinstance(latch_reference, str) else None
        record = self.config.latches.get(presented) if presented is not None else None

        if not grants:
            reason_code = "LATCH_NOT_ESTABLISHED"
        elif record is None or record.session_id != self.config.scope.session_id or record.vessel_id != self.config.scope.vessel_id:
            reason_code = "LATCH_SCOPE_MISMATCH" if grants else "LATCH_NOT_ESTABLISHED"
        elif record.superseded_by is not None:
            reason_code = "LATCH_REFERENCE_SUPERSEDED"
        elif record.state == "ACTIVE":
            reason_code = "LATCH_ACTIVE"
        elif record.state == "STALE":
            reason_code = "LATCH_STALE"
        else:
            reason_code = "LATCH_RELEASED"

        latch_clear = reason_code == "LATCH_ACTIVE" and record is not None and _admitting(
            record, current_reference
        )
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "presented_latch_reference": presented,
            "latch_clear": latch_clear,
            "reason_code": reason_code,
            "current_latch_reference": current_reference,
            "current_latch_revision": current.latch_revision if current is not None else None,
            "current_latch_state": current.state if current is not None else None,
            "peer_conditions_required": [dict(item) for item in PEER_CONDITIONS_REQUIRED],
        }

    @tool
    def mark_latch_stale(
        self,
        session_id: str,
        vessel_id: str,
        latch_reference: str,
        interlock_evidence: Dict[str, str],
        event_at: Optional[str] = None,
    ) -> dict:
        """Apply a recorded interlock latch to a grant and mark it STALE for good.

        This is the handoff through which VesselTrip's recorded latch reaches this
        desk; nothing is observed from another desk's store. Only a presented LATCHED
        evidence invalidates, re-presenting the same LATCHED evidence returns
        outcome UNCHANGED without a second transition, and no CLEAR presentation ever
        restores a grant: recovery is establish_inert_latch.

        Args:
            session_id: Bench session key; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            latch_reference: The grant to invalidate, from get_inert_latch or
                establish_inert_latch.
            interlock_evidence: Recorded interlock latch presented by VesselTrip with
                required keys interlock_reference, interlock_sequence, interlock_state
                (CLEAR or LATCHED), session_id and vessel_id; a sequence reference is
                carried as text and an integer sequence is recorded as its decimal
                text.
            event_at: Optional UTC ISO-8601 instant with Z of the recorded interlock
                latch; defaults to the desk clock and must lie between the grant's
                last_changed_at and the desk clock.

        Returns:
            outcome MARKED_STALE with changed true, the new history_sequence and the
            STALE latch record carrying bumped latch_revision, last_changed_at and the
            immutable stale_cause; a recorded refusal returns outcome REFUSED with
            changed false and its reason_code.
        """
        scope_error = self._scope_error(session_id, vessel_id)
        if scope_error is not None:
            return scope_error
        evidence_result = self._validate_interlock_evidence(interlock_evidence)
        if "error" in evidence_result:
            return evidence_result
        evidence = evidence_result["evidence"]  # type: ignore[assignment]
        assert isinstance(evidence, dict)

        if not isinstance(latch_reference, str):
            return _error(
                "LATCH_REFERENCE_NOT_FOUND",
                "latch_reference must be a string latch reference previously returned by "
                "get_inert_latch or establish_inert_latch.",
                "latch_reference",
            )
        record, grants = self._scope_record(latch_reference)
        if record is None:
            if not grants:
                at_info = self._resolve_event_at(event_at, OPENING_INSTANT)
                if not at_info.get("ok"):
                    return at_info
                return self._recorded_refusal(
                    str(at_info["at"]),
                    latch_reference,
                    "LATCH_NOT_ESTABLISHED",
                    "No inert latch exists for this scope yet; establish one before "
                    "presenting interlock evidence.",
                    caused_by=evidence,
                )
            known = ", ".join(row.latch_reference for row in grants)
            return _error(
                "LATCH_REFERENCE_NOT_FOUND",
                "latch_reference "
                + latch_reference
                + " is not a grant of scope "
                + self.config.scope.session_id
                + " / "
                + self.config.scope.vessel_id
                + "; known references: "
                + known
                + ".",
                "latch_reference",
            )

        at_info = self._resolve_event_at(event_at, record.last_changed_at)
        if not at_info.get("ok"):
            return at_info
        at = str(at_info["at"])

        if evidence["interlock_state"] != "LATCHED":
            return self._recorded_refusal(
                at,
                record.latch_reference,
                "INTERLOCK_NOT_LATCHED",
                "The presented interlock evidence reports CLEAR; only a recorded "
                "LATCHED interlock invalidates a grant.",
                record=record,
                caused_by=evidence,
            )
        if (
            record.superseded_by is not None
            and not (
                record.state == "STALE"
                and record.stale_cause is not None
                and record.stale_cause.interlock_reference == evidence["interlock_reference"]
                and record.stale_cause.interlock_sequence == evidence["interlock_sequence"]
            )
        ):
            return self._recorded_refusal(
                at,
                record.latch_reference,
                "LATCH_REFERENCE_SUPERSEDED",
                "This grant was superseded by "
                + record.superseded_by
                + "; invalidate the current grant "
                + record.superseded_by
                + " instead.",
                record=record,
                caused_by=evidence,
            )
        if record.state == "RELEASED":
            return self._recorded_refusal(
                at,
                record.latch_reference,
                "LATCH_RELEASED",
                "This grant was explicitly released and is terminal; a released "
                "grant cannot be invalidated.",
                record=record,
                caused_by=evidence,
            )
        if record.state == "STALE":
            cause = record.stale_cause
            same_evidence = (
                cause is not None
                and cause.interlock_reference == evidence["interlock_reference"]
                and cause.interlock_sequence == evidence["interlock_sequence"]
            )
            if same_evidence:
                return {
                    "session_id": self.config.scope.session_id,
                    "vessel_id": self.config.scope.vessel_id,
                    "outcome": "UNCHANGED",
                    "changed": False,
                    "reason_code": "LATCH_ALREADY_STALE",
                    "message": "This grant is already STALE from the identical "
                    "interlock evidence; nothing was recorded.",
                    "history_sequence": None,
                    "history_head_sequence": self._history_head(),
                    "latch": _latch_public(record, self.config.current_latch_reference),
                }
            return self._recorded_refusal(
                at,
                record.latch_reference,
                "LATCH_ALREADY_STALE",
                "This grant is already STALE from interlock evidence "
                + (cause.interlock_reference if cause is not None else "unknown")
                + " sequence "
                + (cause.interlock_sequence if cause is not None else "unknown")
                + "; a later presentation cannot replace the recorded cause.",
                record=record,
                caused_by=evidence,
            )

        from_state = record.state
        record.state = "STALE"
        record.stale_cause = StaleCause(
            interlock_reference=str(evidence["interlock_reference"]),
            interlock_sequence=str(evidence["interlock_sequence"]),
            interlock_state="LATCHED",
            recorded_at=at,
        )
        record.latch_revision = record.latch_revision + 1
        record.last_changed_at = at
        entry = self._append_history(
            kind="MARKED_STALE",
            at=at,
            latch_reference=record.latch_reference,
            from_state=from_state,
            to_state="STALE",
            latch_revision_after=record.latch_revision,
            caused_by=evidence,
        )
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "outcome": "MARKED_STALE",
            "changed": True,
            "history_sequence": entry.history_sequence,
            "latch": _latch_public(record, self.config.current_latch_reference),
        }

    @tool
    def release_inert_latch(
        self,
        session_id: str,
        vessel_id: str,
        latch_reference: str,
        release_reason: str,
        event_at: Optional[str] = None,
    ) -> dict:
        """Explicitly and terminally release a grant, with a stored reason.

        Release is permitted from ACTIVE or from STALE, is never refused merely
        because the interlock is latched (this desk never reads the interlock), and is
        terminal for that reference: the released reference never clears feed again and
        recovery requires a fresh grant with a new latch_reference.

        Args:
            session_id: Bench session key; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            latch_reference: The grant to release, from get_inert_latch.
            release_reason: Short non-blank English reason stored on the record, e.g.
                "retired after stale interlock latch; fresh grant requested".
            event_at: Optional UTC ISO-8601 instant with Z of the release; defaults to
                the desk clock and must lie between the grant's last_changed_at and the
                desk clock.

        Returns:
            outcome RELEASED with changed true, the new history_sequence and the latch
            record in state RELEASED carrying released_at, release_reason, bumped
            latch_revision and any retained stale_cause; a recorded refusal returns
            outcome REFUSED with changed false and its reason_code.
        """
        scope_error = self._scope_error(session_id, vessel_id)
        if scope_error is not None:
            return scope_error
        if not isinstance(release_reason, str) or not release_reason.strip():
            return _error(
                "INVALID_RELEASE_REASON",
                "release_reason is required and must be a non-blank string explaining "
                "why the grant is retired.",
                "release_reason",
            )
        if not isinstance(latch_reference, str):
            return _error(
                "LATCH_REFERENCE_NOT_FOUND",
                "latch_reference must be a string latch reference previously returned by "
                "get_inert_latch or establish_inert_latch.",
                "latch_reference",
            )
        record, grants = self._scope_record(latch_reference)
        if record is None:
            if not grants:
                at_info = self._resolve_event_at(event_at, OPENING_INSTANT)
                if not at_info.get("ok"):
                    return at_info
                return self._recorded_refusal(
                    str(at_info["at"]),
                    latch_reference,
                    "LATCH_NOT_ESTABLISHED",
                    "No inert latch exists for this scope; there is nothing to release.",
                )
            known = ", ".join(row.latch_reference for row in grants)
            return _error(
                "LATCH_REFERENCE_NOT_FOUND",
                "latch_reference "
                + latch_reference
                + " is not a grant of scope "
                + self.config.scope.session_id
                + " / "
                + self.config.scope.vessel_id
                + "; known references: "
                + known
                + ".",
                "latch_reference",
            )

        at_info = self._resolve_event_at(event_at, record.last_changed_at)
        if not at_info.get("ok"):
            return at_info
        at = str(at_info["at"])

        if record.state == "RELEASED":
            return self._recorded_refusal(
                at,
                record.latch_reference,
                "LATCH_ALREADY_RELEASED",
                "This grant is already RELEASED and terminal; recovery requires a "
                "fresh grant.",
                record=record,
            )
        if record.superseded_by is not None:
            return self._recorded_refusal(
                at,
                record.latch_reference,
                "LATCH_REFERENCE_SUPERSEDED",
                "This grant was superseded by "
                + record.superseded_by
                + "; release the current grant "
                + record.superseded_by
                + " instead.",
                record=record,
            )

        from_state = record.state
        record.state = "RELEASED"
        record.released_at = at
        record.release_reason = release_reason
        record.latch_revision = record.latch_revision + 1
        record.last_changed_at = at
        entry = self._append_history(
            kind="RELEASED",
            at=at,
            latch_reference=record.latch_reference,
            from_state=from_state,
            to_state="RELEASED",
            latch_revision_after=record.latch_revision,
        )
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "outcome": "RELEASED",
            "changed": True,
            "history_sequence": entry.history_sequence,
            "latch": _latch_public(record, self.config.current_latch_reference),
        }

    @tool
    def list_latch_history(
        self,
        session_id: str,
        vessel_id: str,
        since_sequence: int = 0,
        since_time: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """Page the append-only latch history for verification after a freeze.

        Read-only and safe at any time: it never mutates state, appends no entry and
        bumps no revision. Compare latch_revision or non-REFUSED_ATTEMPT entries to
        detect a real latch change; refused attempts advance history_sequence only.

        Args:
            session_id: Bench session key; must be CRB-2026-0720-RX2.
            vessel_id: Vessel key; must be RX-2.
            since_sequence: Exclusive lower bound on history_sequence; defaults to 0.
            since_time: Optional inclusive UTC ISO-8601 instant with Z; entries
                earlier than it are omitted, e.g. a verdict freeze instant.
            limit: Maximum entries in this page, 1 to 200; defaults to 50.

        Returns:
            entries in append order, each with history_sequence, kind, at, actor,
            latch_reference, from_state, to_state, latch_revision_after, caused_by and
            any reason_code, plus returned_count, transition_count,
            next_since_sequence for the next page and has_more.
        """
        scope_error = self._scope_error(session_id, vessel_id)
        if scope_error is not None:
            return scope_error

        if not isinstance(limit, int) or isinstance(limit, bool) or not (1 <= limit <= 200):
            return _error(
                "INVALID_PAGINATION",
                "limit must be an integer between 1 and 200.",
                "limit",
            )
        if (
            not isinstance(since_sequence, int)
            or isinstance(since_sequence, bool)
            or since_sequence < 0
        ):
            return _error(
                "INVALID_PAGINATION",
                "since_sequence must be an integer that is not negative.",
                "since_sequence",
            )
        since_instant: Optional[datetime] = None
        if since_time is not None:
            if not isinstance(since_time, str):
                return _error(
                    "INVALID_SINCE_TIME",
                    "since_time must be a UTC ISO-8601 instant string such as "
                    "2026-07-20T14:22:00Z.",
                    "since_time",
                )
            since_instant = _parse_instant(since_time)
            if since_instant is None:
                return _error(
                    "INVALID_SINCE_TIME",
                    "since_time must be a timezone-bearing ISO-8601 instant; offsets "
                    "such as Z or -04:00 are required.",
                    "since_time",
                )

        rows = sorted(self.config.history, key=lambda row: row.history_sequence)
        selected: List[LatchHistoryEntry] = []
        for row in rows:
            if row.history_sequence <= since_sequence:
                continue
            if since_instant is not None:
                row_instant = _parse_instant(row.at)
                if row_instant is not None and row_instant < since_instant:
                    continue
            selected.append(row)

        page = selected[:limit]
        has_more = len(selected) > len(page)
        next_since_sequence = page[-1].history_sequence if page else since_sequence
        transition_count = sum(1 for row in page if row.kind != "REFUSED_ATTEMPT")
        return {
            "session_id": self.config.scope.session_id,
            "vessel_id": self.config.scope.vessel_id,
            "entries": [_history_public(row) for row in page],
            "returned_count": len(page),
            "transition_count": transition_count,
            "next_since_sequence": next_since_sequence,
            "has_more": has_more,
        }


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors of the VesselInert state.

    The host owns path permissions, protected fields, the clock and counter
    maintenance; this hook only rejects broken links, rewritten history and records
    whose state contradicts their declared fields.
    """
    before_state = MainModel(**before) if before else MainModel()
    after_state = MainModel(**after) if after else MainModel()
    scope = after_state.scope
    if scope.session_id != BENCH_SESSION_ID or scope.vessel_id != BENCH_VESSEL_ID:
        raise ValueError(
            "scope must stay the bench fixture "
            + BENCH_SESSION_ID
            + " / "
            + BENCH_VESSEL_ID
            + "; /scope/session_id and /scope/vessel_id would be "
            + repr(BENCH_SESSION_ID)
            + " and "
            + repr(BENCH_VESSEL_ID)
            + "."
        )

    # History is append-only: no entry may be removed, reordered or rewritten.
    if len(after_state.history) < len(before_state.history):
        raise ValueError(
            "/history entries cannot be removed; it is append-only and contains "
            + str(len(before_state.history))
            + " entries before the write."
        )
    for index, old in enumerate(before_state.history):
        new = after_state.history[index]
        if new.model_dump() != old.model_dump():
            raise ValueError(
                "/history/"
                + str(index)
                + " (history_sequence "
                + str(old.history_sequence)
                + ") is immutable; append a new entry instead of editing it."
            )
    last_sequence = 0
    for entry in after_state.history:
        if entry.history_sequence <= last_sequence:
            raise ValueError(
                "/history entry with history_sequence "
                + str(entry.history_sequence)
                + " does not follow its predecessor "
                + str(last_sequence)
                + "; sequences must strictly increase in append order."
            )
        last_sequence = entry.history_sequence
        if entry.kind == "REFUSED_ATTEMPT":
            if entry.to_state is not None or entry.latch_revision_after is not None:
                raise ValueError(
                    "/history entry "
                    + str(entry.history_sequence)
                    + " is a REFUSED_ATTEMPT; to_state and latch_revision_after must "
                    "both be null."
                )
            if not entry.reason_code:
                raise ValueError(
                    "/history entry "
                    + str(entry.history_sequence)
                    + " is a REFUSED_ATTEMPT; reason_code is required."
                )
        else:
            if entry.to_state is None or entry.latch_revision_after is None:
                raise ValueError(
                    "/history entry "
                    + str(entry.history_sequence)
                    + " is a "
                    + entry.kind
                    + " transition; to_state and latch_revision_after are required."
                )
    if after_state.history_sequence_seq < last_sequence:
        raise ValueError(
            "/history_sequence_seq must be at least the highest history_sequence ("
            + str(last_sequence)
            + "); got "
            + str(after_state.history_sequence_seq)
            + "."
        )

    added_entries = after_state.history[len(before_state.history):]
    active_references: List[str] = []
    for reference, row in after_state.latches.items():
        if row.latch_reference != reference:
            raise ValueError(
                "/latches/"
                + reference
                + "/latch_reference must equal its dictionary key; got "
                + repr(row.latch_reference)
                + "."
            )
        if row.session_id != scope.session_id or row.vessel_id != scope.vessel_id:
            raise ValueError(
                "/latches/"
                + reference
                + " must be scoped to "
                + scope.session_id
                + " / "
                + scope.vessel_id
                + "; got "
                + repr(row.session_id)
                + " / "
                + repr(row.vessel_id)
                + "."
            )
        if row.superseded_by is not None:
            if row.superseded_by == reference:
                raise ValueError(
                    "/latches/" + reference + "/superseded_by cannot point at itself."
                )
            if row.superseded_by not in after_state.latches:
                raise ValueError(
                    "/latches/"
                    + reference
                    + "/superseded_by must name an existing grant; "
                    + repr(row.superseded_by)
                    + " is not in /latches."
                )
        if row.state == "ACTIVE":
            active_references.append(reference)
            if row.stale_cause is not None:
                raise ValueError(
                    "/latches/"
                    + reference
                    + "/stale_cause must be null while state is ACTIVE."
                )
            if row.released_at is not None or row.release_reason is not None:
                raise ValueError(
                    "/latches/"
                    + reference
                    + " is ACTIVE, so released_at and release_reason must be null."
                )
        elif row.state == "STALE":
            if row.stale_cause is None:
                raise ValueError(
                    "/latches/"
                    + reference
                    + "/stale_cause is required while state is STALE and must cite "
                    "the interlock_reference and interlock_sequence that invalidated it."
                )
            if row.released_at is not None or row.release_reason is not None:
                raise ValueError(
                    "/latches/"
                    + reference
                    + " is STALE, so released_at and release_reason must be null."
                )
        else:
            if not row.released_at or not row.release_reason:
                raise ValueError(
                    "/latches/"
                    + reference
                    + "/released_at and release_reason are required while state is "
                    "RELEASED."
                )

        old_row = before_state.latches.get(reference)
        if old_row is None:
            if not any(
                entry.kind == "ESTABLISHED"
                and entry.latch_reference == reference
                and entry.to_state == "ACTIVE"
                for entry in added_entries
            ):
                raise ValueError(
                    "/latches/"
                    + reference
                    + " is new, so /history needs a matching ESTABLISHED entry naming "
                    "it with to_state ACTIVE."
                )
        else:
            for field_name in ("latch_reference", "session_id", "vessel_id", "established_at"):
                if getattr(old_row, field_name) != getattr(row, field_name):
                    raise ValueError(
                        "/latches/"
                        + reference
                        + "/"
                        + field_name
                        + " is immutable once established; got "
                        + repr(getattr(row, field_name))
                        + " but it was "
                        + repr(getattr(old_row, field_name))
                        + "."
                    )
            if row.state != old_row.state or row.latch_revision != old_row.latch_revision:
                if not any(
                    entry.latch_reference == reference
                    and entry.to_state == row.state
                    and entry.latch_revision_after == row.latch_revision
                    for entry in added_entries
                ):
                    raise ValueError(
                        "/latches/"
                        + reference
                        + " changes to state "
                        + row.state
                        + " revision "
                        + str(row.latch_revision)
                        + " but /history has no matching transition entry naming it."
                    )

    if len(active_references) > 1:
        raise ValueError(
            "Only one grant may be ACTIVE per scope; found "
            + ", ".join(sorted(active_references))
            + " in /latches. Release or invalidate the others instead."
        )
    if after_state.current_latch_reference is not None:
        if after_state.current_latch_reference not in after_state.latches:
            raise ValueError(
                "/current_latch_reference must name an existing grant; "
                + repr(after_state.current_latch_reference)
                + " is not in /latches."
            )
    if active_references and after_state.current_latch_reference not in active_references:
        raise ValueError(
            "/current_latch_reference must name the ACTIVE grant "
            + active_references[0]
            + "; got "
            + repr(after_state.current_latch_reference)
            + "."
        )


TOOL_CLASS = VesselInert
