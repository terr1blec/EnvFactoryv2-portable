"""CoordinatorDesk - the travel coordinator's case-following console.

A Bristol visa office console that registers a consulate returned reference from a
lodged Portugal short-stay Schengen application, subscribes the trip to AdvisoryWire
notices, and mirrors consulate statuses, further-documents requests, changed
departures and published notices to keep one trip view current.
"""

from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Catalogs
# ---------------------------------------------------------------------------

OFFICE_STATUSES: List[Dict[str, Union[str, List[str]]]] = [
    {
        "code": "submitted_received",
        "office_label": "Submitted - received",
        "accepted_labels": ["Application received", "Submitted at counter"],
    },
    {
        "code": "under_process",
        "office_label": "In process",
        "accepted_labels": ["Under process at the consulate"],
    },
    {
        "code": "additional_documents_requested",
        "office_label": "Additional documents requested",
        "accepted_labels": ["Further documents required"],
    },
    {
        "code": "decision_ready",
        "office_label": "Decision ready",
        "accepted_labels": ["Decision ready for collection"],
    },
    {
        "code": "passport_returned",
        "office_label": "Passport returned",
        "accepted_labels": ["Passport returned to applicant"],
    },
    {
        "code": "refused",
        "office_label": "Refused",
        "accepted_labels": ["Application refused"],
    },
    {
        "code": "withdrawn",
        "office_label": "Withdrawn",
        "accepted_labels": ["Application withdrawn"],
    },
]

LABEL_TO_CODE: Dict[str, str] = {}
CODE_TO_OFFICE_LABEL: Dict[str, str] = {}
for _row in OFFICE_STATUSES:
    CODE_TO_OFFICE_LABEL[str(_row["code"])] = str(_row["office_label"])
    for _label in _row["accepted_labels"]:  # type: ignore[union-attr]
        LABEL_TO_CODE[str(_label)] = str(_row["code"])

NOTICE_CATEGORIES = [
    "entry_requirement",
    "consular_instruction",
    "appointment_operational",
    "security_travel",
]
SEVERITIES = ["info", "advisory", "important", "critical"]
REQUIRED_ACTION_CODES = [
    "no_action",
    "provide_additional_evidence",
    "resubmit_dates",
    "rebook_appointment",
    "contact_consulate",
    "monitor",
]
FOLLOW_UP_TYPES = [
    "traveler_informed",
    "evidence_requested",
    "consulate_contacted",
    "appointment_rebooked",
]
RECEIPT_CHANNELS = ["vac_counter", "email", "courier", "portal"]
CORRECTION_REASON_CODES = [
    "mistranscribed_reference",
    "superseded_by_submissiondesk",
    "wrong_traveler",
    "wrong_status_mapping",
]
WITHDRAWAL_REASON_CODES = [
    "duplicate_follow",
    "traveler_cancelled",
    "mis_registered",
    "closed_elsewhere",
]
FURTHER_DOCUMENTS_REASON_CODES = [
    "financial_evidence",
    "accommodation_evidence",
    "insurance_cover",
    "itinerary_change",
    "passport_validity",
    "other",
]
SUBSCRIPTION_STATES = ["active", "paused"]
ALERT_STATUSES = ["delivered", "suppressed_paused", "pending", "failed"]
COMPLETION_STATES = [
    "in_progress",
    "action_required",
    "complete",
    "closed",
    "following_ended",
]
EVENT_TYPES = [
    "trip_registered",
    "reference_corrected",
    "trip_corrected",
    "subscription_recorded",
    "subscription_state_observed",
    "status_recorded",
    "further_documents_requested",
    "changed_departure_recorded",
    "rule_rechecked",
    "notice_recorded",
    "notice_withdrawn",
    "action_followed_up",
    "trip_withdrawn",
]
ACTION_SOURCES = ["advisory_notice", "further_documents_request", "changed_departure"]

DESTINATION_COUNTRY = "PT"
TRAVEL_PURPOSE = "short_stay"
OFFICE_TZ_OFFSET = timedelta(hours=1)
OFFICE_OPENS = (9, 0)
OFFICE_CLOSES = (17, 30)

OPERATOR_REFERENCE = "COORD-BRISTOL-01"

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/current_time",
        "/followed_trip_seq",
        "/handoff_seq",
        "/status_seq",
        "/notice_seq",
        "/action_seq",
        "/follow_up_seq",
        "/event_seq",
        "/changed_departure_seq",
        "/rule_recheck_seq",
    ],
    "collections": {
        "/followed_trips": {"key": "followed_trip_reference"},
        "/handoffs": {"key": "handoff_id"},
        "/status_records": {"key": "status_record_id"},
        "/notice_impacts": {"key": "impact_id"},
        "/further_documents_requests": {"key": "request_reference"},
        "/follow_ups": {"key": "follow_up_id"},
        "/events": {"key": "event_id"},
        "/changed_departures": {"key": "change_id"},
        "/rule_rechecks": {"key": "recheck_id"},
    },
}


# ---------------------------------------------------------------------------
# Nested value objects
# ---------------------------------------------------------------------------


class PriorReturnedReference(BaseModel):
    returned_reference: str = Field(description="Superseded consulate returned reference.")
    reason_code: str = Field(description="Correction reason code.")
    note: str = Field(description="What was corrected.")
    replaced_at: str = Field(description="RFC 3339 UTC instant of the correction.")


class RuleRecheckFlag(BaseModel):
    required: bool = Field(default=False, description="True while a re-pin is outstanding.")
    source: Optional[str] = Field(default=None, description="further_documents_request, changed_departure or null.")
    source_reference: Optional[str] = Field(default=None, description="Record that raised the recheck.")


class OutstandingAction(BaseModel):
    action_id: str = Field(description="OA-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    source: str = Field(description="advisory_notice, further_documents_request or changed_departure.")
    source_reference: str = Field(description="Record that raised the action.")
    required_action_code: str = Field(description="Required action code catalog value.")
    raised_at: str = Field(description="RFC 3339 UTC instant the action was raised.")
    due_local_date: Optional[str] = Field(default=None, description="ISO local due date when stated.")
    status: str = Field(default="open", description="open or cleared.")
    cleared_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant the action was cleared.")
    cleared_by: Optional[str] = Field(default=None, description="Record or rule that cleared the action.")


class SubscriptionStateRead(BaseModel):
    state: str = Field(description="active or paused as reported by AdvisoryWire.")
    state_changed_at: str = Field(description="RFC 3339 UTC instant of the change.")
    observed_at: str = Field(description="RFC 3339 UTC instant the office read it.")
    actor_role: str = Field(description="traveller or coordinator.")


class HandoffVersion(BaseModel):
    handoff_id: str = Field(description="SH-000001 style identifier.")
    handoff_version: int = Field(description="1 for registration, incremented per correction.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    consulate_returned_reference: str = Field(description="Returned reference at this version.")
    application_reference: str = Field(description="TripCase application reference.")
    submission_reference: str = Field(description="SubmissionDesk submission reference.")
    returned_at: str = Field(description="RFC 3339 UTC instant the consulate returned the reference.")
    receipt_channel: str = Field(description="vac_counter, email, courier or portal.")
    consulate_status_label_raw: str = Field(description="Verbatim consulate status label.")
    mapped_office_status: str = Field(description="Mapped office status code.")
    appointment_at: Optional[str] = Field(default=None, description="RFC 3339 UTC appointment instant.")
    appointment_centre_code: Optional[str] = Field(default=None, description="Visa application centre code.")
    submitted_at: str = Field(description="RFC 3339 UTC instant the package was lodged.")
    case_reference_version: Optional[int] = Field(default=None, description="TripCase case/checklist version cited.")
    rule_set_code: Optional[str] = Field(default=None, description="EntryRules rule set cited.")
    rule_version: Optional[str] = Field(default=None, description="EntryRules version cited.")
    rule_effective_from: Optional[str] = Field(default=None, description="ISO local date the version takes effect.")
    max_stay_days: Optional[int] = Field(default=None, description="Maximum short-stay allowance.")
    traveler_display_name: str = Field(description="Traveler name as recorded at this version.")
    intended_departure_date: str = Field(description="ISO local intended departure date.")
    intended_return_date: str = Field(description="ISO local intended return date.")
    destination_country: str = Field(description="ISO destination code.")
    travel_purpose: str = Field(description="Travel purpose code.")
    supersedes_handoff_version: Optional[int] = Field(default=None, description="Version replaced.")
    correction_reason_code: Optional[str] = Field(default=None, description="Correction reason code.")
    recorded_at: str = Field(description="RFC 3339 UTC instant mirrored.")


class FollowedTrip(BaseModel):
    followed_trip_reference: str = Field(description="FT-000001 style local identifier.")
    consulate_returned_reference: str = Field(description="Current consulate returned reference; the follow key.")
    prior_returned_references: List[PriorReturnedReference] = Field(
        default_factory=list, description="Superseded references."
    )
    application_reference: str = Field(description="TripCase application reference, cross-reference only.")
    submission_reference: str = Field(description="SubmissionDesk submission reference.")
    traveler_display_name: str = Field(description="Traveler name as transcribed.")
    destination_country: str = Field(default=DESTINATION_COUNTRY, description="ISO destination code.")
    travel_purpose: str = Field(default=TRAVEL_PURPOSE, description="Travel purpose code.")
    intended_departure_date: str = Field(description="ISO local departure date.")
    intended_return_date: str = Field(description="ISO local return date.")
    rule_set_code: Optional[str] = Field(default=None, description="Pinned rule set.")
    rule_version: Optional[str] = Field(default=None, description="Pinned rule version.")
    rule_effective_from: Optional[str] = Field(default=None, description="ISO local rule effective date.")
    max_stay_days: Optional[int] = Field(default=None, description="Maximum short-stay allowance.")
    follow_state: str = Field(default="following", description="following or withdrawn.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant following ended.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Withdrawal reason code.")
    withdrawal_note: Optional[str] = Field(default=None, description="Withdrawal note.")
    replaces_withdrawn_trip_reference: Optional[str] = Field(
        default=None, description="Withdrawn record this registration replaces."
    )
    subscription_reference: Optional[str] = Field(default=None, description="AdvisoryWire subscription reference.")
    subscribed_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant subscribed.")
    subscribed_rule_set_code: Optional[str] = Field(default=None, description="Rule set pinned at subscription.")
    subscribed_rule_version: Optional[str] = Field(default=None, description="Rule version pinned at subscription.")
    subscription_state: Optional[str] = Field(default=None, description="Latest mirrored subscription state.")
    subscription_state_reads: List[SubscriptionStateRead] = Field(
        default_factory=list, description="Mirrored state snapshots, newest last."
    )
    office_status: str = Field(description="Mapped office status code of the latest status record.")
    office_status_label_raw: str = Field(description="Verbatim consulate label behind office_status.")
    rule_recheck: RuleRecheckFlag = Field(default_factory=RuleRecheckFlag, description="Rule recheck flag.")
    current_handoff_version: int = Field(default=1, description="Current handoff version number.")
    owner_coordinator: str = Field(default=OPERATOR_REFERENCE, description="Owning coordinator reference.")
    created_at: str = Field(description="RFC 3339 UTC instant of registration.")
    updated_at: str = Field(description="RFC 3339 UTC instant of the most recent change.")


class ConsulateStatusRecord(BaseModel):
    status_record_id: str = Field(description="CS-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    occurred_at: str = Field(description="RFC 3339 UTC instant the consulate recorded the status.")
    label_raw: str = Field(description="Verbatim consulate label.")
    mapped_status: str = Field(description="Mapped office status code.")
    source: str = Field(description="How the office read the status.")
    note: Optional[str] = Field(default=None, description="Optional clerk note.")
    supersedes_status_record_id: Optional[str] = Field(default=None, description="Record replaced as current.")
    recorded_at: str = Field(description="RFC 3339 UTC instant mirrored.")


class RequiredLine(BaseModel):
    requirement_code: str = Field(description="Requirement code from the followed checklist.")
    line_number: int = Field(description="Checklist line number.")
    description: str = Field(description="Line description.")


class FurtherDocumentsRequestMirror(BaseModel):
    request_reference: str = Field(description="Consulate request reference, unique per trip.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    requested_at: str = Field(description="RFC 3339 UTC instant the consulate issued the request.")
    required_lines: List[RequiredLine] = Field(default_factory=list, description="Checklist lines requested.")
    response_due_date: str = Field(description="ISO local date the office must respond by.")
    reason_code: str = Field(description="Further-documents reason code.")
    basis_note: str = Field(description="Transcription of the consulate's stated basis.")
    action_id: str = Field(description="Outstanding action raised for this request.")
    status: str = Field(default="open", description="open or closed.")
    closed_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant closed.")
    closed_by_status_record_id: Optional[str] = Field(default=None, description="Status record that closed it.")
    recorded_at: str = Field(description="RFC 3339 UTC instant mirrored.")


class ChangedDepartureRecord(BaseModel):
    change_id: str = Field(description="CD-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    consulate_notice_reference: str = Field(description="Consulate notice reference, unique per trip.")
    previous_departure_date: str = Field(description="ISO local departure date before the change.")
    previous_return_date: str = Field(description="ISO local return date before the change.")
    new_departure_date: str = Field(description="ISO local new departure date.")
    new_return_date: str = Field(description="ISO local new return date.")
    effective_from: str = Field(description="ISO local date the change takes effect.")
    rule_recheck_required: bool = Field(default=True, description="True until a re-pin covers the new dates.")
    action_id: str = Field(description="Outstanding action of source changed_departure.")
    note: Optional[str] = Field(default=None, description="Transcription of the consulate's reason.")
    recorded_at: str = Field(description="RFC 3339 UTC instant mirrored.")


class RuleRecheckRecord(BaseModel):
    recheck_id: str = Field(description="RR-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    rule_set_code: str = Field(description="Rule set re-pinned.")
    rule_version: str = Field(description="Rule version re-pinned.")
    effective_from: str = Field(description="ISO local date the re-pinned version takes effect.")
    basis_note: str = Field(description="Why this version covers the new dates.")
    clears_change_id: Optional[str] = Field(default=None, description="Changed departure covered.")
    recorded_at: str = Field(description="RFC 3339 UTC instant recorded.")


class NoticeImpact(BaseModel):
    impact_id: str = Field(description="NI-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    notice_reference: str = Field(description="AdvisoryWire notice reference.")
    version_no: int = Field(description="Notice version number.")
    reference_at_match: str = Field(description="Returned reference at match time.")
    category: str = Field(description="Notice category.")
    severity: str = Field(description="Notice severity.")
    title: str = Field(description="Notice headline.")
    summary: str = Field(description="Notice summary.")
    effective_from_local_date: str = Field(description="ISO local date the notice takes effect.")
    effective_to_local_date: Optional[str] = Field(default=None, description="ISO local inclusive end date.")
    required_action_code: str = Field(description="Required action code.")
    required_action_text: str = Field(description="Action text as published.")
    action_due_local_date: Optional[str] = Field(default=None, description="ISO local action due date.")
    affected_rule_set_code: Optional[str] = Field(default=None, description="Bound rule set, null when destination-wide.")
    affected_rule_version: Optional[str] = Field(default=None, description="Bound rule version.")
    match_basis: str = Field(description="rule_version_match or destination_wide.")
    arrived_at: str = Field(description="RFC 3339 UTC instant AdvisoryWire published it.")
    alert_status: str = Field(description="delivered, suppressed_paused, pending or failed.")
    withdrawn: bool = Field(default=False, description="True once AdvisoryWire withdrew this version.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Reason given for withdrawal.")
    action_id: Optional[str] = Field(default=None, description="Outstanding action raised, null for no_action.")
    recorded_at: str = Field(description="RFC 3339 UTC instant mirrored.")


class ActionFollowUp(BaseModel):
    follow_up_id: str = Field(description="FU-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    action_id: str = Field(description="Open action the note is attached to.")
    follow_up_type: str = Field(description="Follow-up type catalog value.")
    note: str = Field(description="What the office did.")
    recorded_at: str = Field(description="RFC 3339 UTC instant of the follow-up.")


class TripEvent(BaseModel):
    event_id: str = Field(description="TE-000001 style identifier.")
    followed_trip_reference: str = Field(description="Owning followed trip.")
    event_type: str = Field(description="Event type catalog value.")
    subject_reference: Optional[str] = Field(default=None, description="Identifier of the record produced.")
    detail: str = Field(description="Short machine-readable summary of the change.")
    occurred_at: str = Field(description="RFC 3339 UTC instant of the action.")
    local_time: str = Field(description="Same instant rendered in Europe/London.")
    outside_office_hours: bool = Field(default=False, description="True outside 09:00-17:30 on a weekday.")


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Office clock, RFC 3339 UTC.")
    operator_coordinator: str = Field(default=OPERATOR_REFERENCE, description="Signed-in coordinator reference.")
    followed_trip_seq: int = Field(default=0, description="Followed trip identifier counter.")
    handoff_seq: int = Field(default=0, description="Handoff identifier counter.")
    status_seq: int = Field(default=0, description="Status record identifier counter.")
    notice_seq: int = Field(default=0, description="Notice impact identifier counter.")
    action_seq: int = Field(default=0, description="Outstanding action identifier counter.")
    follow_up_seq: int = Field(default=0, description="Follow-up identifier counter.")
    event_seq: int = Field(default=0, description="Trip event identifier counter.")
    changed_departure_seq: int = Field(default=0, description="Changed departure identifier counter.")
    rule_recheck_seq: int = Field(default=0, description="Rule recheck identifier counter.")
    followed_trips: Dict[str, FollowedTrip] = Field(default_factory=dict, description="Followed trips by local id.")
    handoffs: Dict[str, HandoffVersion] = Field(default_factory=dict, description="Handoff versions by id.")
    status_records: Dict[str, ConsulateStatusRecord] = Field(
        default_factory=dict, description="Consulate status records by id."
    )
    further_documents_requests: Dict[str, FurtherDocumentsRequestMirror] = Field(
        default_factory=dict, description="Further-documents mirrors keyed by request reference."
    )
    changed_departures: Dict[str, ChangedDepartureRecord] = Field(
        default_factory=dict, description="Changed departure records by id."
    )
    rule_rechecks: Dict[str, RuleRecheckRecord] = Field(default_factory=dict, description="Rule rechecks by id.")
    notice_impacts: Dict[str, NoticeImpact] = Field(default_factory=dict, description="Notice impacts by id.")
    outstanding_actions: Dict[str, OutstandingAction] = Field(
        default_factory=dict, description="Outstanding actions by id."
    )
    follow_ups: Dict[str, ActionFollowUp] = Field(default_factory=dict, description="Follow-ups by id.")
    events: Dict[str, TripEvent] = Field(default_factory=dict, description="Trip events by id.")


DATABASE_SCHEMA = [
    PriorReturnedReference,
    RuleRecheckFlag,
    OutstandingAction,
    SubscriptionStateRead,
    HandoffVersion,
    FollowedTrip,
    ConsulateStatusRecord,
    RequiredLine,
    FurtherDocumentsRequestMirror,
    ChangedDepartureRecord,
    RuleRecheckRecord,
    NoticeImpact,
    ActionFollowUp,
    TripEvent,
    MainModel,
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _parse_instant(value: str) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _iso(instant: datetime) -> str:
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_local_date(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _local_now(instant: datetime) -> datetime:
    return instant + OFFICE_TZ_OFFSET


def _local_date_of(instant: datetime) -> date:
    return _local_now(instant).date()


def _local_time_text(instant: datetime) -> str:
    return _local_now(instant).strftime("%Y-%m-%dT%H:%M:%S+01:00")


def _outside_office_hours(instant: datetime) -> bool:
    local = _local_now(instant)
    if local.weekday() > 4:
        return True
    minutes = local.hour * 60 + local.minute
    return minutes < OFFICE_OPENS[0] * 60 + OFFICE_OPENS[1] or minutes > OFFICE_CLOSES[0] * 60 + OFFICE_CLOSES[1]


def _clean(value: Optional[str]) -> Optional[str]:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants Seed/Advance must not break.

    Only links and copies between records are checked here; the host owns path permissions,
    clock ownership and counter maintenance, and public tools legitimately create the followed
    trip, handoff, status, notice, request and event rows this state carries.
    """
    trips = after.get("followed_trips", {}) or {}
    for key, trip in trips.items():
        if trip.get("followed_trip_reference") != key:
            raise ValueError(
                f"followed_trips[{key}].followed_trip_reference: must equal the collection key; got "
                f"{trip.get('followed_trip_reference')!r}"
            )
        if trip.get("consulate_returned_reference") == trip.get("application_reference"):
            raise ValueError(
                f"followed_trips[{key}].consulate_returned_reference: must differ from application_reference; "
                f"both were {trip.get('consulate_returned_reference')!r}"
            )
        if not (trip.get("intended_departure_date") or "") < (trip.get("intended_return_date") or ""):
            raise ValueError(
                f"followed_trips[{key}].intended_departure_date: must be earlier than intended_return_date; "
                f"got {trip.get('intended_departure_date')!r} and {trip.get('intended_return_date')!r}"
            )
    for key, action in (after.get("outstanding_actions", {}) or {}).items():
        if action.get("action_id") != key:
            raise ValueError(f"outstanding_actions[{key}].action_id: must equal the collection key")
        if action.get("followed_trip_reference") not in trips:
            raise ValueError(
                f"outstanding_actions[{key}].followed_trip_reference: {action.get('followed_trip_reference')!r} "
                f"is not a followed trip; accepted values are {sorted(trips)}"
            )


class CoordinatorDesk:
    """The travel coordinator's case-following console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed if parsed is not None else datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)

    def _ordered_trips(self) -> List[FollowedTrip]:
        trips = [t for t in self.config.followed_trips.values() if t.owner_coordinator == self.config.operator_coordinator]
        trips.sort(key=lambda t: (t.follow_state == "withdrawn", t.followed_trip_reference))
        return trips

    def _resolve(self, reference: Optional[str]) -> Optional[FollowedTrip]:
        cleaned = _clean(reference)
        if cleaned is None:
            return None
        for trip in self._ordered_trips():
            if trip.consulate_returned_reference == cleaned:
                return trip
            for prior in trip.prior_returned_references:
                if prior.returned_reference == cleaned:
                    return trip
        return None

    def _resolve_active(self, reference: Optional[str]) -> Optional[FollowedTrip]:
        cleaned = _clean(reference)
        if cleaned is None:
            return None
        for trip in self._ordered_trips():
            if trip.consulate_returned_reference == cleaned:
                return trip
        return None

    def _any_trip_with_reference(self, reference: str) -> Optional[FollowedTrip]:
        all_trips = list(self.config.followed_trips.values())
        all_trips.sort(key=lambda t: (t.follow_state == "withdrawn", t.followed_trip_reference))
        for trip in all_trips:
            if trip.consulate_returned_reference == reference:
                return trip
            for prior in trip.prior_returned_references:
                if prior.returned_reference == reference:
                    return trip
        return None

    def _next_id(self, seq_attr: str, prefix: str, width: int = 6) -> str:
        current = getattr(self.config, seq_attr)
        taken = self._all_identifiers()
        while True:
            current += 1
            candidate = f"{prefix}-{current:0{width}d}"
            if candidate not in taken:
                setattr(self.config, seq_attr, current)
                return candidate

    def _all_identifiers(self) -> set:
        ids = set()
        for coll in (
            self.config.followed_trips,
            self.config.handoffs,
            self.config.status_records,
            self.config.changed_departures,
            self.config.rule_rechecks,
            self.config.notice_impacts,
            self.config.outstanding_actions,
            self.config.follow_ups,
            self.config.events,
        ):
            ids.update(coll.keys())
        return ids

    def _events_for(self, trip_ref: str) -> List[TripEvent]:
        rows = [e for e in self.config.events.values() if e.followed_trip_reference == trip_ref]
        rows.sort(key=lambda e: (e.occurred_at, e.event_id))
        return rows

    def _record_event(
        self, trip_ref: str, event_type: str, subject: Optional[str], detail: str, occurred_at: str
    ) -> TripEvent:
        instant = _parse_instant(occurred_at) or self._now()
        event = TripEvent(
            event_id=self._next_id("event_seq", "TE"),
            followed_trip_reference=trip_ref,
            event_type=event_type,
            subject_reference=subject,
            detail=detail,
            occurred_at=_iso(instant),
            local_time=_local_time_text(instant),
            outside_office_hours=_outside_office_hours(instant),
        )
        self.config.events[event.event_id] = event
        return event

    def _open_actions(self, trip_ref: str) -> List[OutstandingAction]:
        rows = [
            a
            for a in self.config.outstanding_actions.values()
            if a.followed_trip_reference == trip_ref and a.status == "open"
        ]
        rows.sort(key=lambda a: a.action_id)
        return rows

    def _raise_action(
        self,
        trip_ref: str,
        source: str,
        source_reference: str,
        required_action_code: str,
        raised_at: str,
        due_local_date: Optional[str],
    ) -> OutstandingAction:
        action = OutstandingAction(
            action_id=self._next_id("action_seq", "OA"),
            followed_trip_reference=trip_ref,
            source=source,
            source_reference=source_reference,
            required_action_code=required_action_code,
            raised_at=_iso(_parse_instant(raised_at) or self._now()),
            due_local_date=due_local_date,
            status="open",
        )
        self.config.outstanding_actions[action.action_id] = action
        return action

    def _completion_state(self, trip: FollowedTrip) -> str:
        if trip.follow_state == "withdrawn":
            return "following_ended"
        if self._open_actions(trip.followed_trip_reference) or trip.rule_recheck.required:
            return "action_required"
        if trip.office_status in ("decision_ready", "passport_returned"):
            return "complete"
        if trip.office_status in ("refused", "withdrawn"):
            return "closed"
        return "in_progress"

    def _handoffs_for(self, trip_ref: str) -> List[HandoffVersion]:
        rows = [h for h in self.config.handoffs.values() if h.followed_trip_reference == trip_ref]
        rows.sort(key=lambda h: h.handoff_version)
        return rows

    def _current_handoff(self, trip: FollowedTrip) -> Optional[HandoffVersion]:
        rows = self._handoffs_for(trip.followed_trip_reference)
        return rows[-1] if rows else None

    def _statuses_for(self, trip_ref: str) -> List[ConsulateStatusRecord]:
        rows = [s for s in self.config.status_records.values() if s.followed_trip_reference == trip_ref]
        rows.sort(key=lambda s: (s.occurred_at, s.status_record_id))
        return rows

    def _touch(self, trip: FollowedTrip) -> None:
        trip.updated_at = self.config.current_time

    def _trip_summary(self, trip: FollowedTrip) -> dict:
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "application_reference": trip.application_reference,
            "traveler_display_name": trip.traveler_display_name,
            "intended_departure_date": trip.intended_departure_date,
            "intended_return_date": trip.intended_return_date,
            "rule_version": trip.rule_version,
            "office_status": trip.office_status,
            "completion_state": self._completion_state(trip),
            "open_action_count": len(self._open_actions(trip.followed_trip_reference)),
            "subscription_state": trip.subscription_state,
            "follow_state": trip.follow_state,
            "withdrawn_at": trip.withdrawn_at,
            "withdrawal_reason_code": trip.withdrawal_reason_code,
            "withdrawal_note": trip.withdrawal_note,
            "replaces_withdrawn_trip_reference": trip.replaces_withdrawn_trip_reference,
            "subscription_state_reads": [
                {
                    "state": r.state,
                    "state_changed_at": r.state_changed_at,
                    "observed_at": r.observed_at,
                    "actor_role": r.actor_role,
                }
                for r in trip.subscription_state_reads
            ],
            "updated_at": trip.updated_at,
        }

    def _subscription_view(self, trip: FollowedTrip) -> dict:
        latest = trip.subscription_state_reads[-1] if trip.subscription_state_reads else None
        return {
            "subscription_reference": trip.subscription_reference,
            "keyed_returned_reference": trip.consulate_returned_reference,
            "subscribed_at": trip.subscribed_at,
            "subscribed_rule_set_code": trip.subscribed_rule_set_code,
            "subscribed_rule_version": trip.subscribed_rule_version,
            "state": trip.subscription_state,
            "state_changed_at": latest.state_changed_at if latest else None,
            "observed_at": latest.observed_at if latest else None,
            "actor_role": latest.actor_role if latest else None,
            "state_reads": [
                {
                    "state": r.state,
                    "state_changed_at": r.state_changed_at,
                    "observed_at": r.observed_at,
                    "actor_role": r.actor_role,
                }
                for r in trip.subscription_state_reads
            ],
        }

    def _handoff_view(self, handoff: Optional[HandoffVersion]) -> Optional[dict]:
        if handoff is None:
            return None
        return {
            "handoff_id": handoff.handoff_id,
            "handoff_version": handoff.handoff_version,
            "consulate_returned_reference": handoff.consulate_returned_reference,
            "application_reference": handoff.application_reference,
            "submission_reference": handoff.submission_reference,
            "returned_at": handoff.returned_at,
            "receipt_channel": handoff.receipt_channel,
            "consulate_status_label_raw": handoff.consulate_status_label_raw,
            "mapped_office_status": handoff.mapped_office_status,
            "appointment_at": handoff.appointment_at,
            "appointment_centre_code": handoff.appointment_centre_code,
            "submitted_at": handoff.submitted_at,
            "case_reference_version": handoff.case_reference_version,
            "rule_set_code": handoff.rule_set_code,
            "rule_version": handoff.rule_version,
            "rule_effective_from": handoff.rule_effective_from,
            "max_stay_days": handoff.max_stay_days,
            "traveler_display_name": handoff.traveler_display_name,
            "intended_departure_date": handoff.intended_departure_date,
            "intended_return_date": handoff.intended_return_date,
            "destination_country": handoff.destination_country,
            "travel_purpose": handoff.travel_purpose,
            "supersedes_handoff_version": handoff.supersedes_handoff_version,
            "correction_reason_code": handoff.correction_reason_code,
            "recorded_at": handoff.recorded_at,
        }

    def _impact_view(self, impact: NoticeImpact, current: bool) -> dict:
        return {
            "impact_id": impact.impact_id,
            "notice_reference": impact.notice_reference,
            "version_no": impact.version_no,
            "current_version": current,
            "reference_at_match": impact.reference_at_match,
            "category": impact.category,
            "severity": impact.severity,
            "title": impact.title,
            "summary": impact.summary,
            "effective_from_local_date": impact.effective_from_local_date,
            "effective_to_local_date": impact.effective_to_local_date,
            "required_action_code": impact.required_action_code,
            "required_action_text": impact.required_action_text,
            "action_due_local_date": impact.action_due_local_date,
            "affected_rule_set_code": impact.affected_rule_set_code,
            "affected_rule_version": impact.affected_rule_version,
            "match_basis": impact.match_basis,
            "arrived_at": impact.arrived_at,
            "alert_status": impact.alert_status,
            "withdrawn": impact.withdrawn,
            "withdrawal_reason": impact.withdrawal_reason,
            "action_id": impact.action_id,
            "recorded_at": impact.recorded_at,
        }

    def _event_view(self, event: TripEvent) -> dict:
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "subject_reference": event.subject_reference,
            "detail": event.detail,
            "occurred_at": event.occurred_at,
            "local_time": event.local_time,
            "outside_office_hours": event.outside_office_hours,
        }

    def _trip_view(self, trip: FollowedTrip) -> dict:
        trip_ref = trip.followed_trip_reference
        statuses = self._statuses_for(trip_ref)
        current_status = statuses[-1] if statuses else None
        impacts = [i for i in self.config.notice_impacts.values() if i.followed_trip_reference == trip_ref]
        impacts.sort(key=lambda i: (i.arrived_at, i.impact_id))
        latest_version: Dict[str, int] = {}
        for impact in impacts:
            if impact.version_no > latest_version.get(impact.notice_reference, 0):
                latest_version[impact.notice_reference] = impact.version_no
        impact_views = [
            self._impact_view(i, i.version_no == latest_version.get(i.notice_reference))
            for i in reversed(impacts)
        ]
        actions = [
            a for a in self.config.outstanding_actions.values() if a.followed_trip_reference == trip_ref
        ]
        actions.sort(key=lambda a: a.action_id)
        requests = [
            r for r in self.config.further_documents_requests.values() if r.followed_trip_reference == trip_ref
        ]
        requests.sort(key=lambda r: (r.requested_at, r.request_reference))
        changes = [c for c in self.config.changed_departures.values() if c.followed_trip_reference == trip_ref]
        changes.sort(key=lambda c: (c.recorded_at, c.change_id))
        rechecks = [r for r in self.config.rule_rechecks.values() if r.followed_trip_reference == trip_ref]
        rechecks.sort(key=lambda r: (r.recorded_at, r.recheck_id))
        follow_ups = [f for f in self.config.follow_ups.values() if f.followed_trip_reference == trip_ref]
        follow_ups.sort(key=lambda f: (f.recorded_at, f.follow_up_id))
        events = self._events_for(trip_ref)
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "prior_returned_references": [
                {
                    "returned_reference": p.returned_reference,
                    "reason_code": p.reason_code,
                    "note": p.note,
                    "replaced_at": p.replaced_at,
                }
                for p in trip.prior_returned_references
            ],
            "application_reference": trip.application_reference,
            "submission_reference": trip.submission_reference,
            "traveler_display_name": trip.traveler_display_name,
            "destination_country": trip.destination_country,
            "travel_purpose": trip.travel_purpose,
            "intended_departure_date": trip.intended_departure_date,
            "intended_return_date": trip.intended_return_date,
            "rule": {
                "rule_set_code": trip.rule_set_code,
                "rule_version": trip.rule_version,
                "effective_from": trip.rule_effective_from,
                "max_stay_days": trip.max_stay_days,
            },
            "follow_state": trip.follow_state,
            "withdrawn_at": trip.withdrawn_at,
            "withdrawal_reason_code": trip.withdrawal_reason_code,
            "withdrawal_note": trip.withdrawal_note,
            "replaces_withdrawn_trip_reference": trip.replaces_withdrawn_trip_reference,
            "subscription_state_reads": [
                {
                    "state": r.state,
                    "state_changed_at": r.state_changed_at,
                    "observed_at": r.observed_at,
                    "actor_role": r.actor_role,
                }
                for r in trip.subscription_state_reads
            ],
            "completion_state": self._completion_state(trip),
            "office_status": {
                "code": trip.office_status,
                "label_raw": trip.office_status_label_raw,
                "office_label": CODE_TO_OFFICE_LABEL.get(trip.office_status),
                "occurred_at": current_status.occurred_at if current_status else None,
                "source": current_status.source if current_status else None,
            },
            "status_history": [
                {
                    "status_record_id": s.status_record_id,
                    "label_raw": s.label_raw,
                    "mapped_status": s.mapped_status,
                    "occurred_at": s.occurred_at,
                    "source": s.source,
                    "note": s.note,
                    "supersedes_status_record_id": s.supersedes_status_record_id,
                    "recorded_at": s.recorded_at,
                }
                for s in reversed(statuses)
            ],
            "outstanding_actions": [
                {
                    "action_id": a.action_id,
                    "source": a.source,
                    "source_reference": a.source_reference,
                    "required_action_code": a.required_action_code,
                    "raised_at": a.raised_at,
                    "due_local_date": a.due_local_date,
                    "status": a.status,
                    "cleared_at": a.cleared_at,
                    "cleared_by": a.cleared_by,
                }
                for a in actions
            ],
            "rule_recheck": {
                "required": trip.rule_recheck.required,
                "source": trip.rule_recheck.source,
                "source_reference": trip.rule_recheck.source_reference,
            },
            "subscription": self._subscription_view(trip),
            "handoff": self._handoff_view(self._current_handoff(trip)),
            "notice_impacts": impact_views,
            "further_documents_requests": [
                {
                    "request_reference": r.request_reference,
                    "requested_at": r.requested_at,
                    "required_lines": [
                        {
                            "requirement_code": line.requirement_code,
                            "line_number": line.line_number,
                            "description": line.description,
                        }
                        for line in r.required_lines
                    ],
                    "response_due_date": r.response_due_date,
                    "reason_code": r.reason_code,
                    "basis_note": r.basis_note,
                    "action_id": r.action_id,
                    "status": r.status,
                    "closed_at": r.closed_at,
                    "closed_by_status_record_id": r.closed_by_status_record_id,
                    "recorded_at": r.recorded_at,
                }
                for r in requests
            ],
            "changed_departures": [
                {
                    "change_id": c.change_id,
                    "consulate_notice_reference": c.consulate_notice_reference,
                    "previous_departure_date": c.previous_departure_date,
                    "previous_return_date": c.previous_return_date,
                    "new_departure_date": c.new_departure_date,
                    "new_return_date": c.new_return_date,
                    "effective_from": c.effective_from,
                    "rule_recheck_required": c.rule_recheck_required,
                    "action_id": c.action_id,
                    "note": c.note,
                    "recorded_at": c.recorded_at,
                }
                for c in changes
            ],
            "rule_rechecks": [
                {
                    "recheck_id": r.recheck_id,
                    "rule_set_code": r.rule_set_code,
                    "rule_version": r.rule_version,
                    "effective_from": r.effective_from,
                    "basis_note": r.basis_note,
                    "clears_change_id": r.clears_change_id,
                    "recorded_at": r.recorded_at,
                }
                for r in rechecks
            ],
            "follow_ups": [
                {
                    "follow_up_id": f.follow_up_id,
                    "action_id": f.action_id,
                    "follow_up_type": f.follow_up_type,
                    "note": f.note,
                    "recorded_at": f.recorded_at,
                }
                for f in follow_ups
            ],
            "recent_events": [self._event_view(e) for e in events[-5:]],
            "created_at": trip.created_at,
            "updated_at": trip.updated_at,
        }

    def _append_handoff_version(
        self,
        trip: FollowedTrip,
        reason_code: Optional[str],
        returned_at: str,
        receipt_channel: str,
        consulate_status_label_raw: str,
        mapped_office_status: str,
        submitted_at: str,
        appointment_at: Optional[str],
        appointment_centre_code: Optional[str],
        case_reference_version: Optional[int],
    ) -> HandoffVersion:
        existing = self._handoffs_for(trip.followed_trip_reference)
        version = (existing[-1].handoff_version + 1) if existing else 1
        handoff = HandoffVersion(
            handoff_id=self._next_id("handoff_seq", "SH"),
            handoff_version=version,
            followed_trip_reference=trip.followed_trip_reference,
            consulate_returned_reference=trip.consulate_returned_reference,
            application_reference=trip.application_reference,
            submission_reference=trip.submission_reference,
            returned_at=returned_at,
            receipt_channel=receipt_channel,
            consulate_status_label_raw=consulate_status_label_raw,
            mapped_office_status=mapped_office_status,
            appointment_at=appointment_at,
            appointment_centre_code=appointment_centre_code,
            submitted_at=submitted_at,
            case_reference_version=case_reference_version,
            rule_set_code=trip.rule_set_code,
            rule_version=trip.rule_version,
            rule_effective_from=trip.rule_effective_from,
            max_stay_days=trip.max_stay_days,
            traveler_display_name=trip.traveler_display_name,
            intended_departure_date=trip.intended_departure_date,
            intended_return_date=trip.intended_return_date,
            destination_country=trip.destination_country,
            travel_purpose=trip.travel_purpose,
            supersedes_handoff_version=version - 1 if existing else None,
            correction_reason_code=reason_code,
            recorded_at=self.config.current_time,
        )
        self.config.handoffs[handoff.handoff_id] = handoff
        trip.current_handoff_version = version
        return handoff

    def _require_following(self, trip: FollowedTrip, field: str = "returned_reference") -> Optional[dict]:
        if trip.follow_state == "withdrawn":
            return _err("trip_withdrawn", "This trip has been withdrawn and accepts no further mirrored writes", field)
        return None

    def _register_view(self, trip: FollowedTrip, idempotent: bool) -> dict:
        statuses = self._statuses_for(trip.followed_trip_reference)
        current = statuses[-1] if statuses else None
        handoff = self._current_handoff(trip)
        status_occurred = current.occurred_at if current else (handoff.returned_at if handoff else trip.created_at)
        status_source = current.source if current else (handoff.receipt_channel if handoff else None)
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "application_reference": trip.application_reference,
            "submission_reference": trip.submission_reference,
            "traveler_display_name": trip.traveler_display_name,
            "intended_departure_date": trip.intended_departure_date,
            "intended_return_date": trip.intended_return_date,
            "rule": {
                "rule_set_code": trip.rule_set_code,
                "rule_version": trip.rule_version,
                "effective_from": trip.rule_effective_from,
                "max_stay_days": trip.max_stay_days,
            },
            "follow_state": trip.follow_state,
            "office_status": {
                "code": trip.office_status,
                "label_raw": trip.office_status_label_raw,
                "occurred_at": status_occurred,
                "source": status_source,
            },
            "completion_state": self._completion_state(trip),
            "outstanding_actions": [
                {
                    "action_id": a.action_id,
                    "source": a.source,
                    "source_reference": a.source_reference,
                    "required_action_code": a.required_action_code,
                    "due_local_date": a.due_local_date,
                    "status": a.status,
                }
                for a in self._open_actions(trip.followed_trip_reference)
            ],
            "subscription": {"subscription_reference": trip.subscription_reference, "state": trip.subscription_state},
            "current_handoff_version": trip.current_handoff_version,
            "idempotent_replay": idempotent,
            "created_at": trip.created_at,
        }

    # -- read tools -------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed office catalogs and policy the coordinator must choose from.

        Use before any mirroring write so status labels, notice categories, action codes,
        follow-up types, reason codes and formats are never guessed.

        Returns:
            dict: catalog lists (office statuses with their accepted consulate labels,
            notice categories, severities, required action codes, follow-up types, receipt
            channels, correction and withdrawal reason codes, further-documents reason
            codes, subscription states, alert statuses, completion states) plus the
            timezone, office hours, formats, destination and purpose policy block.
        """
        return {
            "timezone": "Europe/London",
            "office_hours": {"opens": "09:00", "closes": "17:30", "days": "weekdays"},
            "formats": {
                "instant": "RFC 3339 UTC",
                "local_date": "ISO 8601 date",
                "local_datetime": "RFC 3339 with +01:00 offset",
            },
            "destination_country": DESTINATION_COUNTRY,
            "travel_purpose": TRAVEL_PURPOSE,
            "office_statuses": [
                {
                    "code": str(row["code"]),
                    "accepted_labels": list(row["accepted_labels"]),  # type: ignore[arg-type]
                    "office_label": str(row["office_label"]),
                }
                for row in OFFICE_STATUSES
            ],
            "notice_categories": list(NOTICE_CATEGORIES),
            "severities": list(SEVERITIES),
            "required_action_codes": list(REQUIRED_ACTION_CODES),
            "follow_up_types": list(FOLLOW_UP_TYPES),
            "receipt_channels": list(RECEIPT_CHANNELS),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "further_documents_reason_codes": list(FURTHER_DOCUMENTS_REASON_CODES),
            "subscription_states": list(SUBSCRIPTION_STATES),
            "alert_statuses": list(ALERT_STATUSES),
            "completion_states": list(COMPLETION_STATES),
            "action_sources": list(ACTION_SOURCES),
            "event_types": list(EVENT_TYPES),
        }

    @tool
    def list_followed_trips(
        self,
        returned_reference: Optional[str] = None,
        application_reference: Optional[str] = None,
        traveler_name: Optional[str] = None,
        office_status: Optional[str] = None,
        completion_state: Optional[str] = None,
        outstanding_action_code: Optional[str] = None,
        subscription_state: Optional[str] = None,
        departure_from: Optional[str] = None,
        departure_to: Optional[str] = None,
        follow_state: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List the signed-in coordinator's own followed trips, filtered and paged.

        Args:
            returned_reference: Exact consulate returned reference, current or previously corrected.
            application_reference: Exact TripCase application reference carried on the trip.
            traveler_name: Case-insensitive substring of the traveler display name.
            office_status: One of submitted_received, under_process, additional_documents_requested,
                decision_ready, passport_returned, refused, withdrawn.
            completion_state: One of in_progress, action_required, complete, closed, following_ended.
            outstanding_action_code: A required action code (provide_additional_evidence,
                resubmit_dates, rebook_appointment, contact_consulate, monitor) or an action source
                (advisory_notice, further_documents_request, changed_departure); matches open actions only.
            subscription_state: active, paused, or none for trips with no mirrored subscription state.
            departure_from: ISO local date inclusive lower bound on intended departure.
            departure_to: ISO local date inclusive upper bound on intended departure.
            follow_state: following or withdrawn; omitted means following only.
            page: 1-based page number.
            page_size: Rows per page, 1-100.

        Returns:
            dict: items (each with followed_trip_reference, consulate_returned_reference,
            completion_state, open_action_count, subscription_state, follow_state with the
            withdrawal details when ended, replaces_withdrawn_trip_reference and the mirrored
            subscription state reads), plus page, page_size and total; an empty items list when
            nothing matches.
        """
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _err("invalid_parameter", "page must be an integer of 1 or greater", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return _err("invalid_parameter", "page_size must be between 1 and 100", "page_size")
        if office_status is not None and office_status not in CODE_TO_OFFICE_LABEL:
            return _err("invalid_parameter", "office_status is not in the office status catalog", "office_status")
        if completion_state is not None and completion_state not in COMPLETION_STATES:
            return _err("invalid_parameter", "completion_state is not a known completion state", "completion_state")
        if subscription_state is not None and subscription_state not in SUBSCRIPTION_STATES + ["none"]:
            return _err("invalid_parameter", "subscription_state must be active, paused or none", "subscription_state")
        if follow_state is not None and follow_state not in ("following", "withdrawn"):
            return _err("invalid_parameter", "follow_state must be following or withdrawn", "follow_state")
        if outstanding_action_code is not None and (
            outstanding_action_code not in REQUIRED_ACTION_CODES and outstanding_action_code not in ACTION_SOURCES
        ):
            return _err(
                "invalid_parameter",
                "outstanding_action_code must be a required action code or an action source",
                "outstanding_action_code",
            )
        from_date = None
        if departure_from is not None:
            from_date = _parse_local_date(departure_from)
            if from_date is None:
                return _err("invalid_date", "departure_from must be a YYYY-MM-DD local date", "departure_from")
        to_date = None
        if departure_to is not None:
            to_date = _parse_local_date(departure_to)
            if to_date is None:
                return _err("invalid_date", "departure_to must be a YYYY-MM-DD local date", "departure_to")
        wanted_reference = _clean(returned_reference)
        wanted_app = _clean(application_reference)
        wanted_name = _clean(traveler_name)
        desired_follow = follow_state or "following"

        rows = []
        for trip in self.config.followed_trips.values():
            if trip.owner_coordinator != self.config.operator_coordinator:
                continue
            if trip.follow_state != desired_follow:
                continue
            if wanted_reference is not None:
                candidates = [trip.consulate_returned_reference] + [
                    p.returned_reference for p in trip.prior_returned_references
                ]
                if wanted_reference not in candidates:
                    continue
            if wanted_app is not None and trip.application_reference != wanted_app:
                continue
            if wanted_name is not None and wanted_name.lower() not in trip.traveler_display_name.lower():
                continue
            if office_status is not None and trip.office_status != office_status:
                continue
            state = self._completion_state(trip)
            if completion_state is not None and state != completion_state:
                continue
            if subscription_state is not None:
                if subscription_state == "none":
                    if trip.subscription_state is not None:
                        continue
                elif trip.subscription_state != subscription_state:
                    continue
            departure = _parse_local_date(trip.intended_departure_date)
            if departure is None:
                continue
            if from_date is not None and departure < from_date:
                continue
            if to_date is not None and departure > to_date:
                continue
            if outstanding_action_code is not None:
                open_actions = self._open_actions(trip.followed_trip_reference)
                matched = any(
                    a.required_action_code == outstanding_action_code or a.source == outstanding_action_code
                    for a in open_actions
                )
                if not matched:
                    continue
            rows.append(trip)

        rows.sort(key=lambda t: (t.updated_at, t.followed_trip_reference), reverse=True)
        total = len(rows)
        start = (page - 1) * page_size
        window = rows[start : start + page_size]
        return {
            "items": [self._trip_summary(t) for t in window],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @tool
    def get_followed_trip(self, returned_reference: str) -> dict:
        """Read one followed trip by its consulate returned reference.

        Resolves the trip from the current reference or any prior corrected reference.

        Args:
            returned_reference: Consulate returned reference of the trip, current or previously corrected.

        Returns:
            dict: the full trip view - handoff at its current version, office status with
            append-only history, outstanding actions with due dates, rule-recheck flag,
            subscription mirror with every state read, all notice impacts newest first,
            further-documents requests, changed departures, rule rechecks, follow-ups, the
            follow_state with withdrawal details when ended, replaces_withdrawn_trip_reference
            and the five most recent events, plus the derived completion_state.
        """
        trip = self._resolve(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        return self._trip_view(trip)

    @tool
    def list_trip_events(
        self,
        returned_reference: str,
        event_type: Optional[str] = None,
        occurred_from: Optional[str] = None,
        occurred_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> dict:
        """Read one followed trip's append-only event trail, filtered by type and interval.

        Args:
            returned_reference: Consulate returned reference of the trip, current or previously corrected.
            event_type: One of trip_registered, reference_corrected, trip_corrected,
                subscription_recorded, subscription_state_observed, status_recorded,
                further_documents_requested, changed_departure_recorded, rule_rechecked,
                notice_recorded, notice_withdrawn, action_followed_up, trip_withdrawn.
            occurred_from: RFC 3339 UTC instant, inclusive lower bound on occurred_at.
            occurred_to: RFC 3339 UTC instant, inclusive upper bound on occurred_at.
            page: 1-based page number.
            page_size: Rows per page, 1-100.

        Returns:
            dict: followed_trip_reference, items (event_id, event_type, subject_reference,
            detail, occurred_at, local_time, outside_office_hours), page, page_size and total;
            withdrawn trips stay fully readable.
        """
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            return _err("invalid_parameter", "page must be an integer of 1 or greater", "page")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 100:
            return _err("invalid_parameter", "page_size must be between 1 and 100", "page_size")
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err("invalid_parameter", "event_type is not a known event type", "event_type")
        lower = None
        if occurred_from is not None:
            lower = _parse_instant(occurred_from)
            if lower is None:
                return _err("invalid_instant", "occurred_from must be an RFC 3339 instant", "occurred_from")
        upper = None
        if occurred_to is not None:
            upper = _parse_instant(occurred_to)
            if upper is None:
                return _err("invalid_instant", "occurred_to must be an RFC 3339 instant", "occurred_to")
        trip = self._resolve(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        rows = self._events_for(trip.followed_trip_reference)
        filtered = []
        for event in rows:
            if event_type is not None and event.event_type != event_type:
                continue
            instant = _parse_instant(event.occurred_at)
            if lower is not None and (instant is None or instant < lower):
                continue
            if upper is not None and (instant is None or instant > upper):
                continue
            filtered.append(event)
        total = len(filtered)
        start = (page - 1) * page_size
        window = filtered[start : start + page_size]
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "items": [self._event_view(e) for e in window],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    # -- registration and correction --------------------------------------

    @tool
    def register_returned_reference(
        self,
        application_reference: str,
        submission_reference: str,
        consulate_returned_reference: str,
        returned_at: str,
        receipt_channel: Literal["vac_counter", "email", "courier", "portal"],
        consulate_status_label_raw: str,
        traveler_display_name: str,
        intended_departure_date: str,
        intended_return_date: str,
        submitted_at: str,
        appointment_at: Optional[str] = None,
        appointment_centre_code: Optional[str] = None,
        case_reference_version: Optional[int] = None,
        rule_set_code: Optional[str] = None,
        rule_version: Optional[str] = None,
        rule_effective_from: Optional[str] = None,
        max_stay_days: Optional[int] = None,
        destination_country: str = "PT",
        travel_purpose: str = "short_stay",
    ) -> dict:
        """Register a SubmissionDesk handoff block and open the followed trip.

        The consulate returned reference becomes the only follow key; the application reference is
        carried for cross-reference only and must differ from it. Re-registering a reference this
        coordinator already follows returns the existing trip unchanged; a reference followed by
        another coordinator is refused, and a reference whose only prior follow was withdrawn here
        opens a new record that replaces the withdrawn one.

        Args:
            application_reference: TripCase application reference from the handoff block.
            submission_reference: SubmissionDesk submission reference from the same block.
            consulate_returned_reference: Opaque consulate/VAC returned reference, 1-64 trimmed characters.
            returned_at: RFC 3339 UTC instant the consulate returned the reference; not earlier than
                submitted_at and not later than the office clock.
            receipt_channel: One of vac_counter, email, courier, portal.
            consulate_status_label_raw: Verbatim consulate status label; must be an accepted label in
                the office status catalog (see get_reference_data).
            traveler_display_name: Traveler name as shown on the application.
            intended_departure_date: ISO local planned departure date, earlier than the return date.
            intended_return_date: ISO local planned return date.
            submitted_at: RFC 3339 UTC instant the package was lodged at the consulate/VAC.
            appointment_at: RFC 3339 UTC appointment instant when supplied; not later than returned_at.
            appointment_centre_code: Visa application centre code when supplied.
            case_reference_version: TripCase case/checklist version cited, 1 or greater.
            rule_set_code: Pinned EntryRules rule set; supply with rule_version and rule_effective_from.
            rule_version: Pinned EntryRules version.
            rule_effective_from: ISO local date the pinned version takes effect.
            max_stay_days: Maximum short-stay allowance cited, 1-180.
            destination_country: ISO destination code; PT is the only destination this office follows.
            travel_purpose: short_stay is the only supported purpose.

        Returns:
            dict: followed_trip_reference, the current handoff version, office status, rule block,
            derived completion_state and idempotent_replay; every later read and write uses the
            returned reference or the followed_trip_reference.
        """
        app_ref = _clean(application_reference)
        sub_ref = _clean(submission_reference)
        returned_ref = _clean(consulate_returned_reference)
        label = _clean(consulate_status_label_raw)
        traveler = _clean(traveler_display_name)
        if app_ref is None:
            return _err("invalid_reference", "application_reference is required", "application_reference")
        if sub_ref is None:
            return _err("invalid_reference", "submission_reference is required", "submission_reference")
        if returned_ref is None:
            return _err("invalid_reference", "consulate_returned_reference is required", "consulate_returned_reference")
        if len(returned_ref) > 64:
            return _err(
                "invalid_reference",
                "consulate_returned_reference must be 1-64 characters",
                "consulate_returned_reference",
            )
        if returned_ref == app_ref:
            return _err(
                "invalid_reference",
                "consulate_returned_reference must differ from application_reference",
                "consulate_returned_reference",
            )
        if label is None or label not in LABEL_TO_CODE:
            return _err(
                "unmapped_status_label",
                "consulate_status_label_raw is not an accepted label in the office status catalog",
                "consulate_status_label_raw",
            )
        if traveler is None:
            return _err("invalid_parameter", "traveler_display_name is required", "traveler_display_name")
        if receipt_channel not in RECEIPT_CHANNELS:
            return _err("invalid_parameter", "receipt_channel must be vac_counter, email, courier or portal", "receipt_channel")
        if destination_country != DESTINATION_COUNTRY:
            return _err("invalid_parameter", "destination_country must be PT", "destination_country")
        if travel_purpose != TRAVEL_PURPOSE:
            return _err("invalid_parameter", "travel_purpose must be short_stay", "travel_purpose")
        departure = _parse_local_date(intended_departure_date)
        if departure is None:
            return _err("invalid_date", "intended_departure_date must be a YYYY-MM-DD local date", "intended_departure_date")
        return_date = _parse_local_date(intended_return_date)
        if return_date is None:
            return _err("invalid_date", "intended_return_date must be a YYYY-MM-DD local date", "intended_return_date")
        if departure >= return_date:
            return _err(
                "invalid_dates",
                "intended_departure_date must be earlier than intended_return_date",
                "intended_departure_date",
            )
        now = self._now()
        returned_instant = _parse_instant(returned_at)
        if returned_instant is None:
            return _err("invalid_instant", "returned_at must be an RFC 3339 instant", "returned_at")
        submitted_instant = _parse_instant(submitted_at)
        if submitted_instant is None:
            return _err("invalid_instant", "submitted_at must be an RFC 3339 instant", "submitted_at")
        if returned_instant < submitted_instant:
            return _err("invalid_instant", "returned_at must not be earlier than submitted_at", "returned_at")
        if returned_instant > now:
            return _err("invalid_instant", "returned_at must not be later than the office clock", "returned_at")
        appointment_instant = None
        if appointment_at is not None:
            appointment_instant = _parse_instant(appointment_at)
            if appointment_instant is None:
                return _err("invalid_instant", "appointment_at must be an RFC 3339 instant", "appointment_at")
            if appointment_instant > returned_instant:
                return _err("invalid_instant", "appointment_at must not be later than returned_at", "appointment_at")
        if case_reference_version is not None and (
            not isinstance(case_reference_version, int)
            or isinstance(case_reference_version, bool)
            or case_reference_version < 1
        ):
            return _err("invalid_parameter", "case_reference_version must be 1 or greater", "case_reference_version")
        if max_stay_days is not None and (
            not isinstance(max_stay_days, int) or isinstance(max_stay_days, bool) or not 1 <= max_stay_days <= 180
        ):
            return _err("invalid_parameter", "max_stay_days must be between 1 and 180", "max_stay_days")
        rule_set = _clean(rule_set_code)
        rule_ver = _clean(rule_version)
        rule_eff = None
        if rule_set is not None or rule_ver is not None or rule_effective_from is not None:
            if rule_set is None or rule_ver is None or rule_effective_from is None:
                return _err(
                    "invalid_parameter",
                    "rule_set_code, rule_version and rule_effective_from must be supplied together",
                    "rule_set_code",
                )
            rule_eff_date = _parse_local_date(rule_effective_from)
            if rule_eff_date is None:
                return _err(
                    "invalid_date", "rule_effective_from must be a YYYY-MM-DD local date", "rule_effective_from"
                )
            rule_eff = rule_eff_date.isoformat()

        existing = self._any_trip_with_reference(returned_ref)
        if existing is not None:
            if existing.follow_state == "following":
                if existing.owner_coordinator == self.config.operator_coordinator:
                    return self._register_view(existing, True)
                return _err(
                    "reference_already_followed",
                    "That returned reference is already followed by another coordinator",
                    "consulate_returned_reference",
                )
            if existing.owner_coordinator != self.config.operator_coordinator:
                return _err(
                    "reference_already_followed",
                    "That returned reference is already followed by another coordinator",
                    "consulate_returned_reference",
                )

        replaces = existing.followed_trip_reference if existing is not None else None
        now_text = self.config.current_time
        trip = FollowedTrip(
            followed_trip_reference=self._next_id("followed_trip_seq", "FT"),
            consulate_returned_reference=returned_ref,
            application_reference=app_ref,
            submission_reference=sub_ref,
            traveler_display_name=traveler,
            destination_country=destination_country,
            travel_purpose=travel_purpose,
            intended_departure_date=departure.isoformat(),
            intended_return_date=return_date.isoformat(),
            rule_set_code=rule_set,
            rule_version=rule_ver,
            rule_effective_from=rule_eff,
            max_stay_days=max_stay_days,
            replaces_withdrawn_trip_reference=replaces,
            office_status=LABEL_TO_CODE[label],
            office_status_label_raw=label,
            owner_coordinator=self.config.operator_coordinator,
            created_at=now_text,
            updated_at=now_text,
        )
        handoff = HandoffVersion(
            handoff_id=self._next_id("handoff_seq", "SH"),
            handoff_version=1,
            followed_trip_reference=trip.followed_trip_reference,
            consulate_returned_reference=trip.consulate_returned_reference,
            application_reference=trip.application_reference,
            submission_reference=trip.submission_reference,
            returned_at=_iso(returned_instant),
            receipt_channel=receipt_channel,
            consulate_status_label_raw=label,
            mapped_office_status=trip.office_status,
            appointment_at=_iso(appointment_instant) if appointment_instant else None,
            appointment_centre_code=_clean(appointment_centre_code),
            submitted_at=_iso(submitted_instant),
            case_reference_version=case_reference_version,
            rule_set_code=trip.rule_set_code,
            rule_version=trip.rule_version,
            rule_effective_from=trip.rule_effective_from,
            max_stay_days=trip.max_stay_days,
            traveler_display_name=trip.traveler_display_name,
            intended_departure_date=trip.intended_departure_date,
            intended_return_date=trip.intended_return_date,
            destination_country=trip.destination_country,
            travel_purpose=trip.travel_purpose,
            supersedes_handoff_version=None,
            correction_reason_code=None,
            recorded_at=now_text,
        )
        self.config.followed_trips[trip.followed_trip_reference] = trip
        self.config.handoffs[handoff.handoff_id] = handoff
        self._record_event(
            trip.followed_trip_reference,
            "trip_registered",
            handoff.handoff_id,
            f"{returned_ref} registered from {sub_ref}",
            now_text,
        )
        return self._register_view(trip, False)

    @tool
    def correct_followed_reference(
        self,
        current_reference: str,
        new_returned_reference: str,
        reason_code: Literal[
            "mistranscribed_reference", "superseded_by_submissiondesk", "wrong_traveler", "wrong_status_mapping"
        ],
        note: str,
    ) -> dict:
        """Switch a trip's follow key when SubmissionDesk supersedes a consulate reference.

        The prior reference stays readable, still resolves the trip, and every already-recorded
        notice impact keeps its reference_at_match unchanged.

        Args:
            current_reference: The trip's current or a prior returned reference, used to locate it.
            new_returned_reference: Replacement returned reference, opaque trimmed text of 1-64
                characters, distinct from the application reference and not followed elsewhere.
            reason_code: One of mistranscribed_reference, superseded_by_submissiondesk, wrong_traveler,
                wrong_status_mapping.
            note: What SubmissionDesk corrected and why; required non-empty.

        Returns:
            dict: followed_trip_reference, the new consulate_returned_reference, prior_returned_references,
            the new handoff version, notice_impacts_preserved count and the derived completion_state.
        """
        if reason_code not in CORRECTION_REASON_CODES:
            return _err("invalid_parameter", "reason_code is not a known correction reason code", "reason_code")
        cleaned_note = _clean(note)
        if cleaned_note is None:
            return _err("invalid_parameter", "note is required", "note")
        trip = self._resolve(current_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "current_reference")
        refused = self._require_following(trip, "current_reference")
        if refused:
            return refused
        new_ref = _clean(new_returned_reference)
        if new_ref is None or len(new_ref) > 64:
            return _err("invalid_reference", "new_returned_reference must be 1-64 characters", "new_returned_reference")
        if new_ref == trip.consulate_returned_reference:
            return self._trip_view(trip)
        if new_ref == trip.application_reference:
            return _err(
                "invalid_reference",
                "The new returned reference must differ from the application reference",
                "new_returned_reference",
            )
        clash = self._any_trip_with_reference(new_ref)
        if clash is not None and clash.followed_trip_reference != trip.followed_trip_reference:
            return _err(
                "reference_already_followed",
                "That returned reference is already followed",
                "new_returned_reference",
            )
        now_text = self.config.current_time
        trip.prior_returned_references.append(
            PriorReturnedReference(
                returned_reference=trip.consulate_returned_reference,
                reason_code=reason_code,
                note=cleaned_note,
                replaced_at=now_text,
            )
        )
        trip.consulate_returned_reference = new_ref
        self._touch(trip)
        current = self._current_handoff(trip)
        assert current is not None
        handoff = self._append_handoff_version(
            trip,
            reason_code,
            current.returned_at,
            current.receipt_channel,
            current.consulate_status_label_raw,
            current.mapped_office_status,
            current.submitted_at,
            current.appointment_at,
            current.appointment_centre_code,
            current.case_reference_version,
        )
        self._record_event(
            trip.followed_trip_reference,
            "reference_corrected",
            handoff.handoff_id,
            f"{trip.prior_returned_references[-1].returned_reference} -> {new_ref} ({reason_code})",
            now_text,
        )
        preserved = len(
            [i for i in self.config.notice_impacts.values() if i.followed_trip_reference == trip.followed_trip_reference]
        )
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "prior_returned_references": [
                {
                    "returned_reference": p.returned_reference,
                    "reason_code": p.reason_code,
                    "note": p.note,
                    "replaced_at": p.replaced_at,
                }
                for p in trip.prior_returned_references
            ],
            "application_reference": trip.application_reference,
            "current_handoff_version": trip.current_handoff_version,
            "handoff": self._handoff_view(handoff),
            "notice_impacts_preserved": preserved,
            "completion_state": self._completion_state(trip),
        }

    @tool
    def correct_followed_trip(
        self,
        returned_reference: str,
        reason_code: Literal["mistranscribed_reference", "wrong_traveler", "wrong_status_mapping"],
        note: str,
        traveler_display_name: Optional[str] = None,
        destination_country: Optional[str] = None,
        travel_purpose: Optional[str] = None,
        intended_departure_date: Optional[str] = None,
        intended_return_date: Optional[str] = None,
        submitted_at: Optional[str] = None,
        appointment_at: Optional[str] = None,
        rule_set_code: Optional[str] = None,
        rule_version: Optional[str] = None,
        rule_effective_from: Optional[str] = None,
        office_status_code: Optional[str] = None,
        consulate_status_label_raw: Optional[str] = None,
    ) -> dict:
        """Correct local transcription on a followed trip, superseding rather than overwriting.

        Only the supplied fields change; a new handoff version records the full resulting handoff
        block with the correction reason. A withdrawn trip stays correctable.

        Args:
            returned_reference: The trip's current or a prior returned reference.
            reason_code: One of mistranscribed_reference, wrong_traveler, wrong_status_mapping.
            note: What was mistranscribed and how it was fixed; required non-empty.
            traveler_display_name: Corrected traveler name; omit to keep the stored value.
            destination_country: Corrected ISO destination; PT is the only supported destination.
            travel_purpose: Corrected purpose; short_stay only.
            intended_departure_date: Corrected ISO local departure date, earlier than the return date.
            intended_return_date: Corrected ISO local return date, later than the departure date.
            submitted_at: Corrected RFC 3339 UTC lodging instant; not later than the handoff returned_at.
            appointment_at: Corrected RFC 3339 UTC appointment instant; not later than submitted_at.
            rule_set_code: Corrected pinned rule set; supply with rule_version and rule_effective_from.
            rule_version: Corrected pinned rule version.
            rule_effective_from: Corrected ISO local date the pinned version takes effect.
            office_status_code: Corrected office status mapping from the status catalog.
            consulate_status_label_raw: Verbatim label to pair with the corrected mapping when the
                stored label does not map to the new code.

        Returns:
            dict: followed_trip_reference, the corrected traveler name, intended dates, rule block,
            office status, current_handoff_version and the derived completion_state.
        """
        if reason_code not in CORRECTION_REASON_CODES:
            return _err("invalid_parameter", "reason_code is not a known correction reason code", "reason_code")
        cleaned_note = _clean(note)
        if cleaned_note is None:
            return _err("invalid_parameter", "note is required", "note")
        trip = self._resolve(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        supplied = {
            "traveler_display_name": traveler_display_name,
            "destination_country": destination_country,
            "travel_purpose": travel_purpose,
            "intended_departure_date": intended_departure_date,
            "intended_return_date": intended_return_date,
            "submitted_at": submitted_at,
            "appointment_at": appointment_at,
            "rule_set_code": rule_set_code,
            "rule_version": rule_version,
            "rule_effective_from": rule_effective_from,
            "office_status_code": office_status_code,
            "consulate_status_label_raw": consulate_status_label_raw,
        }
        if all(value is None for value in supplied.values()):
            return _err("invalid_parameter", "At least one field to correct must be supplied", "reason_code")
        new_departure = trip.intended_departure_date
        if intended_departure_date is not None:
            parsed = _parse_local_date(intended_departure_date)
            if parsed is None:
                return _err("invalid_date", "intended_departure_date must be a YYYY-MM-DD local date", "intended_departure_date")
            new_departure = parsed.isoformat()
        new_return = trip.intended_return_date
        if intended_return_date is not None:
            parsed = _parse_local_date(intended_return_date)
            if parsed is None:
                return _err("invalid_date", "intended_return_date must be a YYYY-MM-DD local date", "intended_return_date")
            new_return = parsed.isoformat()
        if not new_departure < new_return:
            return _err(
                "invalid_dates",
                "intended_departure_date must be earlier than intended_return_date",
                "intended_departure_date",
            )
        if destination_country is not None and destination_country != DESTINATION_COUNTRY:
            return _err("invalid_parameter", "destination_country must be PT", "destination_country")
        if travel_purpose is not None and travel_purpose != TRAVEL_PURPOSE:
            return _err("invalid_parameter", "travel_purpose must be short_stay", "travel_purpose")
        name = _clean(traveler_display_name) if traveler_display_name is not None else trip.traveler_display_name
        if name is None:
            return _err("invalid_parameter", "traveler_display_name must not be blank", "traveler_display_name")
        current_handoff = self._current_handoff(trip)
        returned_instant = _parse_instant(current_handoff.returned_at) if current_handoff else self._now()
        assert returned_instant is not None
        now = self._now()
        new_submitted = current_handoff.submitted_at if current_handoff else _iso(now)
        if submitted_at is not None:
            parsed = _parse_instant(submitted_at)
            if parsed is None:
                return _err("invalid_instant", "submitted_at must be an RFC 3339 instant", "submitted_at")
            if parsed > now:
                return _err("invalid_instant", "submitted_at must not be later than the office clock", "submitted_at")
            if parsed > returned_instant:
                return _err("invalid_instant", "submitted_at must not be later than the handoff returned_at", "submitted_at")
            new_submitted = _iso(parsed)
        new_appointment = current_handoff.appointment_at if current_handoff else None
        if appointment_at is not None:
            parsed = _parse_instant(appointment_at)
            if parsed is None:
                return _err("invalid_instant", "appointment_at must be an RFC 3339 instant", "appointment_at")
            if parsed > now:
                return _err("invalid_instant", "appointment_at must not be later than the office clock", "appointment_at")
            if parsed > (_parse_instant(new_submitted) or now):
                return _err("invalid_instant", "appointment_at must not be later than submitted_at", "appointment_at")
            new_appointment = _iso(parsed)
        new_rule_set, new_rule_version, new_rule_effective = (
            trip.rule_set_code,
            trip.rule_version,
            trip.rule_effective_from,
        )
        if rule_set_code is not None or rule_version is not None or rule_effective_from is not None:
            if rule_set_code is None or rule_version is None or rule_effective_from is None:
                return _err(
                    "invalid_parameter",
                    "rule_set_code, rule_version and rule_effective_from must be supplied together",
                    "rule_set_code",
                )
            parsed = _parse_local_date(rule_effective_from)
            if parsed is None:
                return _err("invalid_date", "rule_effective_from must be a YYYY-MM-DD local date", "rule_effective_from")
            new_rule_set, new_rule_version, new_rule_effective = (
                _clean(rule_set_code),
                _clean(rule_version),
                parsed.isoformat(),
            )
        new_status = trip.office_status
        new_label = trip.office_status_label_raw
        if office_status_code is not None:
            if office_status_code not in CODE_TO_OFFICE_LABEL:
                return _err("invalid_parameter", "office_status_code is not in the office status catalog", "office_status_code")
            candidate_label = _clean(consulate_status_label_raw) if consulate_status_label_raw is not None else trip.office_status_label_raw
            if candidate_label is None or LABEL_TO_CODE.get(candidate_label) != office_status_code:
                return _err(
                    "invalid_status_mapping",
                    "The verbatim label does not map to that office status; supply consulate_status_label_raw "
                    "with a label the new code accepts",
                    "office_status_code",
                )
            new_status, new_label = office_status_code, candidate_label
        elif consulate_status_label_raw is not None:
            candidate_label = _clean(consulate_status_label_raw)
            if candidate_label is None or candidate_label not in LABEL_TO_CODE:
                return _err(
                    "unmapped_status_label",
                    "consulate_status_label_raw is not an accepted label in the office status catalog",
                    "consulate_status_label_raw",
                )
            new_label = candidate_label
            new_status = LABEL_TO_CODE[candidate_label]

        trip.traveler_display_name = name
        trip.destination_country = destination_country or trip.destination_country
        trip.travel_purpose = travel_purpose or trip.travel_purpose
        trip.intended_departure_date = new_departure
        trip.intended_return_date = new_return
        trip.rule_set_code = new_rule_set
        trip.rule_version = new_rule_version
        trip.rule_effective_from = new_rule_effective
        trip.office_status = new_status
        trip.office_status_label_raw = new_label
        self._touch(trip)
        handoff = self._append_handoff_version(
            trip,
            reason_code,
            current_handoff.returned_at if current_handoff else _iso(now),
            current_handoff.receipt_channel if current_handoff else "portal",
            new_label,
            new_status,
            new_submitted,
            new_appointment,
            current_handoff.appointment_centre_code if current_handoff else None,
            current_handoff.case_reference_version if current_handoff else None,
        )
        self._record_event(
            trip.followed_trip_reference,
            "trip_corrected",
            handoff.handoff_id,
            f"local transcription corrected ({reason_code})",
            self.config.current_time,
        )
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "traveler_display_name": trip.traveler_display_name,
            "intended_departure_date": trip.intended_departure_date,
            "intended_return_date": trip.intended_return_date,
            "rule": {
                "rule_set_code": trip.rule_set_code,
                "rule_version": trip.rule_version,
                "effective_from": trip.rule_effective_from,
                "max_stay_days": trip.max_stay_days,
            },
            "office_status": {
                "code": trip.office_status,
                "label_raw": trip.office_status_label_raw,
                "office_label": CODE_TO_OFFICE_LABEL.get(trip.office_status),
            },
            "current_handoff_version": trip.current_handoff_version,
            "completion_state": self._completion_state(trip),
            "updated_at": trip.updated_at,
        }

    # -- subscription mirror ----------------------------------------------

    @tool
    def subscribe_to_advisories(self, returned_reference: str, subscription_reference: str) -> dict:
        """Subscribe a followed trip to AdvisoryWire notices against its pinned rule version.

        The subscription reference is AdvisoryWire's; the console stores it and the rule set and
        version current at subscription. A later rule re-pin leaves that historical value unchanged.
        The console can neither pause nor resume the subscription.

        Args:
            returned_reference: The trip's current consulate returned reference; a superseded reference
                is refused.
            subscription_reference: Subscription reference returned by AdvisoryWire, 1-64 trimmed characters.

        Returns:
            dict: followed_trip_reference, the subscription mirror (reference, keyed returned reference,
            subscribed_at, subscribed rule set and version, current mirrored state), follow_state and
            the derived completion_state.
        """
        cleaned = _clean(returned_reference)
        if cleaned is None:
            return _err("invalid_reference", "returned_reference is required", "returned_reference")
        trip = self._resolve(cleaned)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        if trip.consulate_returned_reference != cleaned:
            return _err(
                "reference_superseded",
                "That reference was superseded; use the trip's current returned reference",
                "returned_reference",
            )
        refused = self._require_following(trip)
        if refused:
            return refused
        sub_ref = _clean(subscription_reference)
        if sub_ref is None or len(sub_ref) > 64:
            return _err("invalid_reference", "subscription_reference must be 1-64 characters", "subscription_reference")
        if trip.rule_set_code is None or trip.rule_version is None:
            return _err(
                "rule_not_pinned",
                "The trip has no pinned rule set and version; record a rule recheck before subscribing",
                "returned_reference",
            )
        if trip.subscription_reference is not None:
            if trip.subscription_reference == sub_ref:
                return {
                    "followed_trip_reference": trip.followed_trip_reference,
                    "consulate_returned_reference": trip.consulate_returned_reference,
                    "subscription": self._subscription_view(trip),
                    "follow_state": trip.follow_state,
                    "completion_state": self._completion_state(trip),
                    "updated_at": trip.updated_at,
                }
            return _err(
                "already_subscribed",
                "This trip already has a live AdvisoryWire subscription",
                "returned_reference",
            )
        now_text = self.config.current_time
        trip.subscription_reference = sub_ref
        trip.subscribed_at = now_text
        trip.subscribed_rule_set_code = trip.rule_set_code
        trip.subscribed_rule_version = trip.rule_version
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "subscription_recorded",
            sub_ref,
            f"subscribed against {trip.subscribed_rule_set_code} {trip.subscribed_rule_version}",
            now_text,
        )
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "subscription": self._subscription_view(trip),
            "follow_state": trip.follow_state,
            "completion_state": self._completion_state(trip),
            "updated_at": trip.updated_at,
        }

    @tool
    def record_subscription_state_read(
        self,
        returned_reference: str,
        state: Literal["active", "paused"],
        state_changed_at: str,
        observed_at: str,
        actor_role: Literal["traveller", "coordinator"],
    ) -> dict:
        """Mirror AdvisoryWire's current subscription state for a trip, read-only.

        This records an observation only: the console cannot pause or resume a subscription, and a
        paused state suppresses alerts without hiding any notice impact from the trip view.

        Args:
            returned_reference: The trip's current returned reference.
            state: Mirrored AdvisoryWire state, active or paused.
            state_changed_at: RFC 3339 UTC instant AdvisoryWire reports the state changed.
            observed_at: RFC 3339 UTC instant the office read the state; not earlier than
                state_changed_at and not later than the office clock.
            actor_role: Who made the change as reported: traveller or coordinator.

        Returns:
            dict: followed_trip_reference, the subscription mirror with its latest state read,
            state_reads_recorded count, notice_impacts_visible count and the derived completion_state.
        """
        if state not in SUBSCRIPTION_STATES:
            return _err("invalid_parameter", "state must be active or paused", "state")
        if actor_role not in ("traveller", "coordinator"):
            return _err("invalid_actor_role", "actor_role must be traveller or coordinator", "actor_role")
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        if trip.subscription_reference is None:
            return _err(
                "not_subscribed",
                "This trip has no AdvisoryWire subscription to observe",
                "returned_reference",
            )
        changed = _parse_instant(state_changed_at)
        if changed is None:
            return _err("invalid_instant", "state_changed_at must be an RFC 3339 instant", "state_changed_at")
        observed = _parse_instant(observed_at)
        if observed is None:
            return _err("invalid_instant", "observed_at must be an RFC 3339 instant", "observed_at")
        if changed > observed:
            return _err("invalid_instant", "state_changed_at must not be later than observed_at", "state_changed_at")
        if observed > self._now():
            return _err("invalid_instant", "observed_at must not be later than the office clock", "observed_at")
        if trip.subscription_state_reads:
            previous = _parse_instant(trip.subscription_state_reads[-1].state_changed_at)
            if previous is not None and changed < previous:
                return _err(
                    "invalid_instant",
                    "state_changed_at must not be earlier than the previously observed change",
                    "state_changed_at",
                )
        trip.subscription_state_reads.append(
            SubscriptionStateRead(
                state=state,
                state_changed_at=_iso(changed),
                observed_at=_iso(observed),
                actor_role=actor_role,
            )
        )
        trip.subscription_state = state
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "subscription_state_observed",
            trip.subscription_reference,
            f"{state} ({actor_role})",
            self.config.current_time,
        )
        visible = len(
            [i for i in self.config.notice_impacts.values() if i.followed_trip_reference == trip.followed_trip_reference]
        )
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "subscription": self._subscription_view(trip),
            "state_reads_recorded": len(trip.subscription_state_reads),
            "notice_impacts_visible": visible,
            "completion_state": self._completion_state(trip),
        }

    @tool
    def record_advisory_notice(
        self,
        returned_reference: str,
        notice_reference: str,
        version_no: int,
        category: Literal["entry_requirement", "consular_instruction", "appointment_operational", "security_travel"],
        severity: Literal["info", "advisory", "important", "critical"],
        title: str,
        summary: str,
        effective_from_local_date: str,
        required_action_code: Literal[
            "no_action",
            "provide_additional_evidence",
            "resubmit_dates",
            "rebook_appointment",
            "contact_consulate",
            "monitor",
        ],
        required_action_text: str,
        arrived_at: str,
        alert_status: Literal["delivered", "suppressed_paused", "pending", "failed"],
        effective_to_local_date: Optional[str] = None,
        action_due_local_date: Optional[str] = None,
        affected_rule_set_code: Optional[str] = None,
        affected_rule_version: Optional[str] = None,
    ) -> dict:
        """Mirror one published AdvisoryWire notice version matched to a followed trip.

        A notice must be bound to the trip's currently followed rule set and version, or carry no rule
        binding at all (destination-wide, matched on destination PT). A required action other than
        no_action raises an open outstanding action, so the trip reads action_required. Suppressed
        alerts stay visible.

        Args:
            returned_reference: The trip's current returned reference.
            notice_reference: AdvisoryWire notice reference, 1-64 trimmed characters.
            version_no: Notice version number, 1 or greater; unique per trip and notice.
            category: One of entry_requirement, consular_instruction, appointment_operational, security_travel.
            severity: One of info, advisory, important, critical.
            title: Notice headline as published.
            summary: Notice summary as published.
            effective_from_local_date: ISO local date the notice takes effect.
            required_action_code: One of no_action, provide_additional_evidence, resubmit_dates,
                rebook_appointment, contact_consulate, monitor.
            required_action_text: Action text as published.
            arrived_at: RFC 3339 UTC instant AdvisoryWire published this version; not earlier than the
                trip's registration and not later than the office clock.
            alert_status: delivered, suppressed_paused, pending or failed as reported for this trip.
            effective_to_local_date: ISO local inclusive end date; omit for open-ended notices.
            action_due_local_date: ISO local action due date; omit when no deadline is stated.
            affected_rule_set_code: Bound rule set; omit together with affected_rule_version for a
                destination-wide notice.
            affected_rule_version: Bound rule version; must equal the trip's followed version.

        Returns:
            dict: impact_id, notice_reference, version_no, current_version, reference_at_match, the
            effective window, required action, alert_status, action_id and the derived completion_state.
        """
        if category not in NOTICE_CATEGORIES:
            return _err("invalid_parameter", "category is not a known notice category", "category")
        if severity not in SEVERITIES:
            return _err("invalid_parameter", "severity is not a known severity", "severity")
        if required_action_code not in REQUIRED_ACTION_CODES:
            return _err("invalid_parameter", "required_action_code is not a known action code", "required_action_code")
        if alert_status not in ALERT_STATUSES:
            return _err("invalid_parameter", "alert_status is not a known alert status", "alert_status")
        if not isinstance(version_no, int) or isinstance(version_no, bool) or version_no < 1:
            return _err("invalid_parameter", "version_no must be an integer of 1 or greater", "version_no")
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        notice_ref = _clean(notice_reference)
        if notice_ref is None or len(notice_ref) > 64:
            return _err("invalid_reference", "notice_reference must be 1-64 characters", "notice_reference")
        clean_title = _clean(title)
        if clean_title is None:
            return _err("invalid_parameter", "title is required", "title")
        clean_summary = _clean(summary)
        if clean_summary is None:
            return _err("invalid_parameter", "summary is required", "summary")
        clean_action_text = _clean(required_action_text)
        if clean_action_text is None:
            return _err("invalid_parameter", "required_action_text is required", "required_action_text")
        effective_from = _parse_local_date(effective_from_local_date)
        if effective_from is None:
            return _err(
                "invalid_date", "effective_from_local_date must be a YYYY-MM-DD local date", "effective_from_local_date"
            )
        effective_to = None
        if effective_to_local_date is not None:
            effective_to = _parse_local_date(effective_to_local_date)
            if effective_to is None:
                return _err(
                    "invalid_date", "effective_to_local_date must be a YYYY-MM-DD local date", "effective_to_local_date"
                )
            if effective_to < effective_from:
                return _err(
                    "invalid_date",
                    "effective_to_local_date must not be earlier than effective_from_local_date",
                    "effective_to_local_date",
                )
        due_date = None
        if action_due_local_date is not None:
            parsed_due = _parse_local_date(action_due_local_date)
            if parsed_due is None:
                return _err("invalid_date", "action_due_local_date must be a YYYY-MM-DD local date", "action_due_local_date")
            due_date = parsed_due.isoformat()
        arrived = _parse_instant(arrived_at)
        if arrived is None:
            return _err("invalid_instant", "arrived_at must be an RFC 3339 instant", "arrived_at")
        if arrived > self._now():
            return _err("invalid_instant", "arrived_at must not be later than the office clock", "arrived_at")
        registered = _parse_instant(trip.created_at)
        if registered is not None and arrived < registered:
            return _err(
                "invalid_instant", "arrived_at must not be earlier than the trip's registration", "arrived_at"
            )
        bound_set = _clean(affected_rule_set_code)
        bound_version = _clean(affected_rule_version)
        if (bound_set is None) != (bound_version is None):
            return _err(
                "invalid_parameter",
                "affected_rule_set_code and affected_rule_version must be supplied together",
                "affected_rule_version",
            )
        if bound_version is not None:
            if trip.rule_version is None or trip.rule_set_code is None:
                return _err(
                    "rule_version_mismatch",
                    "The trip follows no pinned rule version, so a rule-bound notice cannot be mirrored",
                    "affected_rule_version",
                )
            if bound_version != trip.rule_version or bound_set != trip.rule_set_code:
                return _err(
                    "rule_version_mismatch",
                    "The notice is bound to a rule version the trip does not follow",
                    "affected_rule_version",
                )
            match_basis = "rule_version_match"
        else:
            match_basis = "destination_wide"
        for existing in self.config.notice_impacts.values():
            if (
                existing.followed_trip_reference == trip.followed_trip_reference
                and existing.notice_reference == notice_ref
                and existing.version_no == version_no
            ):
                return _err(
                    "duplicate_notice_version",
                    "That notice version is already mirrored on this trip",
                    "version_no",
                )
        now_text = self.config.current_time
        impact = NoticeImpact(
            impact_id=self._next_id("notice_seq", "NI"),
            followed_trip_reference=trip.followed_trip_reference,
            notice_reference=notice_ref,
            version_no=version_no,
            reference_at_match=trip.consulate_returned_reference,
            category=category,
            severity=severity,
            title=clean_title,
            summary=clean_summary,
            effective_from_local_date=effective_from.isoformat(),
            effective_to_local_date=effective_to.isoformat() if effective_to else None,
            required_action_code=required_action_code,
            required_action_text=clean_action_text,
            action_due_local_date=due_date,
            affected_rule_set_code=bound_set,
            affected_rule_version=bound_version,
            match_basis=match_basis,
            arrived_at=_iso(arrived),
            alert_status=alert_status,
            withdrawn=False,
            withdrawal_reason=None,
            action_id=None,
            recorded_at=now_text,
        )
        self.config.notice_impacts[impact.impact_id] = impact
        action = None
        if required_action_code != "no_action":
            action = self._raise_action(
                trip.followed_trip_reference,
                "advisory_notice",
                impact.impact_id,
                required_action_code,
                now_text,
                due_date,
            )
            impact.action_id = action.action_id
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "notice_recorded",
            impact.impact_id,
            f"{notice_ref} v{version_no} ({match_basis}, {alert_status})",
            now_text,
        )
        latest = max(
            i.version_no
            for i in self.config.notice_impacts.values()
            if i.followed_trip_reference == trip.followed_trip_reference and i.notice_reference == notice_ref
        )
        return {
            "impact_id": impact.impact_id,
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "notice_reference": impact.notice_reference,
            "version_no": impact.version_no,
            "current_version": impact.version_no == latest,
            "reference_at_match": impact.reference_at_match,
            "category": impact.category,
            "severity": impact.severity,
            "title": impact.title,
            "effective_from_local_date": impact.effective_from_local_date,
            "effective_to_local_date": impact.effective_to_local_date,
            "required_action_code": impact.required_action_code,
            "required_action_text": impact.required_action_text,
            "action_due_local_date": impact.action_due_local_date,
            "affected_rule_set_code": impact.affected_rule_set_code,
            "affected_rule_version": impact.affected_rule_version,
            "match_basis": impact.match_basis,
            "arrived_at": impact.arrived_at,
            "alert_status": impact.alert_status,
            "withdrawn": impact.withdrawn,
            "action_id": impact.action_id,
            "completion_state": self._completion_state(trip),
        }

    @tool
    def record_notice_withdrawal(
        self, returned_reference: str, notice_reference: str, version_no: int, withdrawal_reason: str
    ) -> dict:
        """Mirror AdvisoryWire withdrawing a published notice version and close its action.

        The impact and its effective window stay readable and its reference_at_match is unchanged;
        other open actions still keep the trip reading action_required.

        Args:
            returned_reference: The trip's current returned reference.
            notice_reference: AdvisoryWire notice reference already mirrored on this trip.
            version_no: Notice version number already mirrored on this trip.
            withdrawal_reason: Reason AdvisoryWire gave for withdrawing the notice; required non-empty.

        Returns:
            dict: impact_id, notice_reference, version_no, withdrawn flag, withdrawal_reason,
            reference_at_match, closed_action_id and the derived completion_state.
        """
        if not isinstance(version_no, int) or isinstance(version_no, bool) or version_no < 1:
            return _err("invalid_parameter", "version_no must be an integer of 1 or greater", "version_no")
        reason = _clean(withdrawal_reason)
        if reason is None:
            return _err("invalid_parameter", "withdrawal_reason is required", "withdrawal_reason")
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        notice_ref = _clean(notice_reference)
        target = None
        for impact in self.config.notice_impacts.values():
            if (
                impact.followed_trip_reference == trip.followed_trip_reference
                and impact.notice_reference == notice_ref
                and impact.version_no == version_no
            ):
                target = impact
                break
        if target is None:
            return _err(
                "notice_not_mirrored",
                "No notice impact with that reference and version exists on this trip",
                "notice_reference",
            )
        if target.withdrawn:
            return _err("already_withdrawn", "That notice version is already withdrawn", "notice_reference")
        now_text = self.config.current_time
        target.withdrawn = True
        target.withdrawal_reason = reason
        closed_action = None
        if target.action_id is not None:
            action = self.config.outstanding_actions.get(target.action_id)
            if action is not None and action.status == "open":
                action.status = "cleared"
                action.cleared_at = now_text
                action.cleared_by = "advisory_withdrawal"
                closed_action = action.action_id
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "notice_withdrawn",
            target.impact_id,
            f"{target.notice_reference} v{target.version_no} withdrawn",
            now_text,
        )
        return {
            "impact_id": target.impact_id,
            "followed_trip_reference": trip.followed_trip_reference,
            "notice_reference": target.notice_reference,
            "version_no": target.version_no,
            "withdrawn": target.withdrawn,
            "withdrawal_reason": target.withdrawal_reason,
            "reference_at_match": target.reference_at_match,
            "closed_action_id": closed_action,
            "completion_state": self._completion_state(trip),
            "updated_at": trip.updated_at,
        }

    # -- consulate mirrors ------------------------------------------------

    @tool
    def record_submission_status(
        self,
        returned_reference: str,
        label_raw: str,
        occurred_at: str,
        source: Literal["vac_counter", "email", "courier", "portal"],
        note: Optional[str] = None,
    ) -> dict:
        """Append a consulate status read, superseding the trip's current office status.

        The verbatim label is stored beside its mapped office status; history stays readable. A read
        mapping to under_process, decision_ready or passport_returned closes open further-documents
        actions, but it never clears notice actions or the rule-recheck flag, so the trip can still
        read action_required.

        Args:
            returned_reference: The trip's current returned reference.
            label_raw: Verbatim consulate status label; must be an accepted label in the office status
                catalog (see get_reference_data).
            occurred_at: RFC 3339 UTC instant the consulate recorded the status; not earlier than the
                previous read or the handoff returned_at, and not later than the office clock.
            source: How the office read the status: vac_counter, email, courier or portal.
            note: Optional clerk note transcribed with the read.

        Returns:
            dict: status_record_id, label_raw, mapped_status, supersedes_status_record_id,
            actions_closed (action ids), the new office status and the derived completion_state.
        """
        if source not in RECEIPT_CHANNELS:
            return _err("invalid_parameter", "source must be vac_counter, email, courier or portal", "source")
        label = _clean(label_raw)
        if label is None or label not in LABEL_TO_CODE:
            return _err(
                "unmapped_status_label",
                "That consulate label is not in the office status catalog",
                "label_raw",
            )
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        occurred = _parse_instant(occurred_at)
        if occurred is None:
            return _err("invalid_instant", "occurred_at must be an RFC 3339 instant", "occurred_at")
        if occurred > self._now():
            return _err("invalid_instant", "occurred_at must not be later than the office clock", "occurred_at")
        history = self._statuses_for(trip.followed_trip_reference)
        previous = history[-1] if history else None
        handoff = self._current_handoff(trip)
        floor_text = previous.occurred_at if previous else (handoff.returned_at if handoff else trip.created_at)
        floor = _parse_instant(floor_text)
        if floor is not None and occurred < floor:
            return _err(
                "invalid_instant",
                "occurred_at must not be earlier than the previous status read or the handoff returned_at",
                "occurred_at",
            )
        mapped = LABEL_TO_CODE[label]
        now_text = self.config.current_time
        record = ConsulateStatusRecord(
            status_record_id=self._next_id("status_seq", "CS"),
            followed_trip_reference=trip.followed_trip_reference,
            occurred_at=_iso(occurred),
            label_raw=label,
            mapped_status=mapped,
            source=source,
            note=_clean(note),
            supersedes_status_record_id=previous.status_record_id if previous else None,
            recorded_at=now_text,
        )
        self.config.status_records[record.status_record_id] = record
        trip.office_status = mapped
        trip.office_status_label_raw = label
        closed: List[str] = []
        if mapped in ("under_process", "decision_ready", "passport_returned"):
            for action in self._open_actions(trip.followed_trip_reference):
                if action.source != "further_documents_request":
                    continue
                action.status = "cleared"
                action.cleared_at = now_text
                action.cleared_by = record.status_record_id
                closed.append(action.action_id)
                for request in self.config.further_documents_requests.values():
                    if request.followed_trip_reference != trip.followed_trip_reference:
                        continue
                    if request.action_id != action.action_id or request.status != "open":
                        continue
                    request.status = "closed"
                    request.closed_at = now_text
                    request.closed_by_status_record_id = record.status_record_id
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "status_recorded",
            record.status_record_id,
            f"{label} -> {mapped}",
            now_text,
        )
        return {
            "status_record_id": record.status_record_id,
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "label_raw": record.label_raw,
            "mapped_status": record.mapped_status,
            "occurred_at": record.occurred_at,
            "source": record.source,
            "note": record.note,
            "supersedes_status_record_id": record.supersedes_status_record_id,
            "actions_closed": closed,
            "office_status": {
                "code": trip.office_status,
                "label_raw": trip.office_status_label_raw,
                "office_label": CODE_TO_OFFICE_LABEL.get(trip.office_status),
            },
            "completion_state": self._completion_state(trip),
            "recorded_at": record.recorded_at,
        }

    @tool
    def record_further_documents_request(
        self,
        returned_reference: str,
        request_reference: str,
        requested_at: str,
        required_lines: List[Dict[str, Union[str, int]]],
        response_due_date: str,
        reason_code: Literal[
            "financial_evidence",
            "accommodation_evidence",
            "insurance_cover",
            "itinerary_change",
            "passport_validity",
            "other",
        ],
        basis_note: str,
    ) -> dict:
        """Mirror a consulate further-documents request and raise the outstanding action.

        The request also sets the rule-recheck flag, so the trip cannot read complete until mirrored
        consulate evidence closes the request and a rule version is re-pinned.

        Args:
            returned_reference: The trip's current returned reference.
            request_reference: Consulate request reference, opaque trimmed text of 4-64 characters,
                unique per trip.
            requested_at: RFC 3339 UTC instant the consulate issued the request; not earlier than the
                handoff returned_at and not later than the office clock.
            required_lines: Non-empty array of objects {requirement_code (string), line_number (integer),
                description (string)} naming the checklist lines requested.
            response_due_date: ISO local date the office must respond by; not earlier than the request's
                Europe/London local date.
            reason_code: One of financial_evidence, accommodation_evidence, insurance_cover,
                itinerary_change, passport_validity, other.
            basis_note: Transcription of the consulate's stated basis; required non-empty.

        Returns:
            dict: request_reference, requested_at, required_lines, response_due_date, reason_code,
            action_id, open status, the rule-recheck flag and the derived completion_state.
        """
        if reason_code not in FURTHER_DOCUMENTS_REASON_CODES:
            return _err("invalid_parameter", "reason_code is not a known further-documents reason code", "reason_code")
        request_ref = _clean(request_reference)
        if request_ref is None or not 4 <= len(request_ref) <= 64:
            return _err(
                "invalid_reference", "request_reference must be 4-64 trimmed characters", "request_reference"
            )
        basis = _clean(basis_note)
        if basis is None:
            return _err("invalid_parameter", "basis_note is required", "basis_note")
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        handoff = self._current_handoff(trip)
        if handoff is None or trip.office_status == "withdrawn":
            return _err(
                "no_lodged_submission",
                "This trip has no lodged submission to receive a further-documents request",
                "returned_reference",
            )
        if not isinstance(required_lines, list) or not required_lines:
            return _err("invalid_parameter", "required_lines must be a non-empty array", "required_lines")
        lines: List[RequiredLine] = []
        for index, raw in enumerate(required_lines):
            if not isinstance(raw, dict):
                return _err("invalid_parameter", f"required_lines[{index}] must be an object", "required_lines")
            code = raw.get("requirement_code")
            number = raw.get("line_number")
            description = raw.get("description")
            if not isinstance(code, str) or not code.strip():
                return _err(
                    "invalid_parameter",
                    f"required_lines[{index}].requirement_code must be non-empty text",
                    "required_lines",
                )
            if not isinstance(number, int) or isinstance(number, bool) or number < 1:
                return _err(
                    "invalid_parameter",
                    f"required_lines[{index}].line_number must be an integer of 1 or greater",
                    "required_lines",
                )
            if not isinstance(description, str) or not description.strip():
                return _err(
                    "invalid_parameter",
                    f"required_lines[{index}].description must be non-empty text",
                    "required_lines",
                )
            lines.append(
                RequiredLine(requirement_code=code.strip(), line_number=number, description=description.strip())
            )
        requested = _parse_instant(requested_at)
        if requested is None:
            return _err("invalid_instant", "requested_at must be an RFC 3339 instant", "requested_at")
        if requested > self._now():
            return _err("invalid_instant", "requested_at must not be later than the office clock", "requested_at")
        returned_instant = _parse_instant(handoff.returned_at)
        if returned_instant is not None and requested < returned_instant:
            return _err("invalid_instant", "requested_at must not be earlier than the handoff returned_at", "requested_at")
        due = _parse_local_date(response_due_date)
        if due is None:
            return _err("invalid_date", "response_due_date must be a YYYY-MM-DD local date", "response_due_date")
        if due < _local_date_of(requested):
            return _err(
                "invalid_due_date",
                "response_due_date must not be earlier than the request date",
                "response_due_date",
            )
        for existing in self.config.further_documents_requests.values():
            if (
                existing.followed_trip_reference == trip.followed_trip_reference
                and existing.request_reference == request_ref
            ):
                return _err(
                    "duplicate_request",
                    "That request reference is already mirrored on this trip",
                    "request_reference",
                )
        now_text = self.config.current_time
        action = self._raise_action(
            trip.followed_trip_reference,
            "further_documents_request",
            request_ref,
            "provide_additional_evidence",
            now_text,
            due.isoformat(),
        )
        mirror = FurtherDocumentsRequestMirror(
            request_reference=request_ref,
            followed_trip_reference=trip.followed_trip_reference,
            requested_at=_iso(requested),
            required_lines=lines,
            response_due_date=due.isoformat(),
            reason_code=reason_code,
            basis_note=basis,
            action_id=action.action_id,
            status="open",
            recorded_at=now_text,
        )
        self.config.further_documents_requests[mirror.request_reference] = mirror
        trip.rule_recheck = RuleRecheckFlag(
            required=True, source="further_documents_request", source_reference=request_ref
        )
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "further_documents_requested",
            request_ref,
            f"{len(lines)} line(s) requested, due {mirror.response_due_date}",
            now_text,
        )
        return {
            "request_reference": mirror.request_reference,
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "requested_at": mirror.requested_at,
            "required_lines": [
                {
                    "requirement_code": line.requirement_code,
                    "line_number": line.line_number,
                    "description": line.description,
                }
                for line in mirror.required_lines
            ],
            "response_due_date": mirror.response_due_date,
            "reason_code": mirror.reason_code,
            "basis_note": mirror.basis_note,
            "action_id": mirror.action_id,
            "status": mirror.status,
            "rule_recheck": {
                "required": trip.rule_recheck.required,
                "source": trip.rule_recheck.source,
                "source_reference": trip.rule_recheck.source_reference,
            },
            "completion_state": self._completion_state(trip),
            "recorded_at": mirror.recorded_at,
        }

    @tool
    def record_changed_departure(
        self,
        returned_reference: str,
        consulate_notice_reference: str,
        new_departure_date: str,
        new_return_date: str,
        effective_from: str,
        note: Optional[str] = None,
    ) -> dict:
        """Mirror consulate-reported new travel dates and raise the rule-recheck action.

        The trip's intended dates are replaced, and the changed-departure action plus the recheck flag
        keep the trip from reading complete until a matching rule version is re-pinned.

        Args:
            returned_reference: The trip's current returned reference.
            consulate_notice_reference: Consulate notice reference for the date change, opaque trimmed
                text, unique per trip.
            new_departure_date: ISO local new departure date, strictly earlier than the new return date
                and not before the current Europe/London date.
            new_return_date: ISO local new return date.
            effective_from: ISO local date the changed dates take effect; not earlier than the current
                Europe/London date.
            note: Transcription of the consulate's stated reason for the change.

        Returns:
            dict: change_id, previous and new dates, effective_from, rule_recheck_required, action_id,
            the rule-recheck flag and the derived completion_state.
        """
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        notice_ref = _clean(consulate_notice_reference)
        if notice_ref is None or len(notice_ref) > 64:
            return _err(
                "invalid_reference",
                "consulate_notice_reference must be 1-64 trimmed characters",
                "consulate_notice_reference",
            )
        departure = _parse_local_date(new_departure_date)
        if departure is None:
            return _err("invalid_date", "new_departure_date must be a YYYY-MM-DD local date", "new_departure_date")
        return_date = _parse_local_date(new_return_date)
        if return_date is None:
            return _err("invalid_date", "new_return_date must be a YYYY-MM-DD local date", "new_return_date")
        if departure >= return_date:
            return _err(
                "invalid_dates", "new_departure_date must be earlier than new_return_date", "new_departure_date"
            )
        today = _local_date_of(self._now())
        if departure < today:
            return _err(
                "invalid_dates",
                "new_departure_date must not be earlier than the current Europe/London date",
                "new_departure_date",
            )
        effective = _parse_local_date(effective_from)
        if effective is None:
            return _err("invalid_date", "effective_from must be a YYYY-MM-DD local date", "effective_from")
        if effective < today:
            return _err(
                "invalid_dates",
                "effective_from must not be earlier than the current Europe/London date",
                "effective_from",
            )
        if (
            departure.isoformat() == trip.intended_departure_date
            and return_date.isoformat() == trip.intended_return_date
        ):
            return _err(
                "invalid_dates",
                "The new dates are identical to the trip's current dates",
                "new_departure_date",
            )
        for existing in self.config.changed_departures.values():
            if (
                existing.followed_trip_reference == trip.followed_trip_reference
                and existing.consulate_notice_reference == notice_ref
            ):
                return _err(
                    "duplicate_notice_reference",
                    "That consulate notice reference is already mirrored on this trip",
                    "consulate_notice_reference",
                )
        now_text = self.config.current_time
        action = self._raise_action(
            trip.followed_trip_reference,
            "changed_departure",
            notice_ref,
            "resubmit_dates",
            now_text,
            departure.isoformat(),
        )
        change = ChangedDepartureRecord(
            change_id=self._next_id("changed_departure_seq", "CD"),
            followed_trip_reference=trip.followed_trip_reference,
            consulate_notice_reference=notice_ref,
            previous_departure_date=trip.intended_departure_date,
            previous_return_date=trip.intended_return_date,
            new_departure_date=departure.isoformat(),
            new_return_date=return_date.isoformat(),
            effective_from=effective.isoformat(),
            rule_recheck_required=True,
            action_id=action.action_id,
            note=_clean(note),
            recorded_at=now_text,
        )
        self.config.changed_departures[change.change_id] = change
        trip.intended_departure_date = change.new_departure_date
        trip.intended_return_date = change.new_return_date
        trip.rule_recheck = RuleRecheckFlag(required=True, source="changed_departure", source_reference=change.change_id)
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "changed_departure_recorded",
            change.change_id,
            f"{change.previous_departure_date}->{change.new_departure_date}",
            now_text,
        )
        return {
            "change_id": change.change_id,
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "consulate_notice_reference": change.consulate_notice_reference,
            "previous_departure_date": change.previous_departure_date,
            "previous_return_date": change.previous_return_date,
            "new_departure_date": change.new_departure_date,
            "new_return_date": change.new_return_date,
            "effective_from": change.effective_from,
            "rule_recheck_required": change.rule_recheck_required,
            "action_id": change.action_id,
            "rule_recheck": {
                "required": trip.rule_recheck.required,
                "source": trip.rule_recheck.source,
                "source_reference": trip.rule_recheck.source_reference,
            },
            "completion_state": self._completion_state(trip),
            "recorded_at": change.recorded_at,
        }

    @tool
    def record_rule_recheck(
        self,
        returned_reference: str,
        rule_set_code: str,
        rule_version: str,
        effective_from: str,
        basis_note: str,
    ) -> dict:
        """Record the EntryRules version re-pinned for a trip's open rule recheck.

        The re-pin clears the recheck flag and closes open changed-departure actions; further-documents
        actions stay open until a mirrored consulate status closes them. The console stores the version
        verbatim and never interprets requirement lines or eligibility.

        Args:
            returned_reference: The trip's current returned reference.
            rule_set_code: EntryRules rule set re-pinned, as published by EntryRules.
            rule_version: EntryRules version re-pinned for the new dates.
            effective_from: ISO local date the re-pinned version takes effect; not later than the
                changed departure it covers and not earlier than the covered change's recording date.
            basis_note: Why this version covers the new dates; required non-empty.

        Returns:
            dict: recheck_id, the re-pinned rule set and version, effective_from, clears_change_id,
            the cleared rule-recheck flag, actions_closed (action ids) and the derived completion_state.
        """
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        if not trip.rule_recheck.required:
            return _err("no_open_recheck", "This trip has no open rule recheck to clear", "returned_reference")
        set_code = _clean(rule_set_code)
        if set_code is None:
            return _err("invalid_parameter", "rule_set_code is required", "rule_set_code")
        version = _clean(rule_version)
        if version is None:
            return _err("invalid_parameter", "rule_version is required", "rule_version")
        basis = _clean(basis_note)
        if basis is None:
            return _err("invalid_parameter", "basis_note is required", "basis_note")
        effective = _parse_local_date(effective_from)
        if effective is None:
            return _err("invalid_date", "effective_from must be a YYYY-MM-DD local date", "effective_from")
        covered_change = None
        if trip.rule_recheck.source == "changed_departure":
            for change in self.config.changed_departures.values():
                if change.change_id == trip.rule_recheck.source_reference:
                    covered_change = change
                    break
            if covered_change is not None:
                new_departure = _parse_local_date(covered_change.new_departure_date)
                if new_departure is not None and effective > new_departure:
                    return _err(
                        "invalid_date",
                        "effective_from must not be later than the changed departure it covers",
                        "effective_from",
                    )
                recorded_local = _local_date_of(_parse_instant(covered_change.recorded_at) or self._now())
                if effective < recorded_local:
                    return _err(
                        "invalid_date",
                        "effective_from must not be earlier than the covered change's recording date",
                        "effective_from",
                    )
        now_text = self.config.current_time
        record = RuleRecheckRecord(
            recheck_id=self._next_id("rule_recheck_seq", "RR"),
            followed_trip_reference=trip.followed_trip_reference,
            rule_set_code=set_code,
            rule_version=version,
            effective_from=effective.isoformat(),
            basis_note=basis,
            clears_change_id=covered_change.change_id if covered_change else None,
            recorded_at=now_text,
        )
        self.config.rule_rechecks[record.recheck_id] = record
        trip.rule_set_code = set_code
        trip.rule_version = version
        trip.rule_effective_from = record.effective_from
        trip.rule_recheck = RuleRecheckFlag(required=False, source=None, source_reference=None)
        closed: List[str] = []
        for action in self._open_actions(trip.followed_trip_reference):
            if action.source != "changed_departure":
                continue
            action.status = "cleared"
            action.cleared_at = now_text
            action.cleared_by = "rule_recheck"
            closed.append(action.action_id)
        if covered_change is not None:
            covered_change.rule_recheck_required = False
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "rule_rechecked",
            record.recheck_id,
            f"re-pinned {set_code} {version} from {record.effective_from}",
            now_text,
        )
        return {
            "recheck_id": record.recheck_id,
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "rule_set_code": record.rule_set_code,
            "rule_version": record.rule_version,
            "effective_from": record.effective_from,
            "basis_note": record.basis_note,
            "clears_change_id": record.clears_change_id,
            "rule_recheck": {
                "required": trip.rule_recheck.required,
                "source": trip.rule_recheck.source,
                "source_reference": trip.rule_recheck.source_reference,
            },
            "actions_closed": closed,
            "completion_state": self._completion_state(trip),
            "recorded_at": record.recorded_at,
        }

    @tool
    def record_action_follow_up(
        self,
        returned_reference: str,
        action_id: str,
        follow_up_type: Literal[
            "traveler_informed", "evidence_requested", "consulate_contacted", "appointment_rebooked"
        ],
        note: str,
    ) -> dict:
        """Append a dated coordinator follow-up note against one currently open action.

        The note records that the office did something; it never changes the action's status, never
        clears a request or recheck flag, and never changes the derived completion_state.

        Args:
            returned_reference: The trip's current returned reference.
            action_id: Outstanding action identifier in the form OA-000001, as returned by a mirroring
                tool or the trip view.
            follow_up_type: One of traveler_informed, evidence_requested, consulate_contacted,
                appointment_rebooked.
            note: What the office did, in the coordinator's words; required non-empty.

        Returns:
            dict: follow_up_id, action_id, follow_up_type, note, recorded_at, the action's unchanged
            open status and the trip's unchanged completion_state.
        """
        if follow_up_type not in FOLLOW_UP_TYPES:
            return _err("invalid_parameter", "follow_up_type is not a known follow-up type", "follow_up_type")
        cleaned_note = _clean(note)
        if cleaned_note is None:
            return _err("invalid_parameter", "note is required", "note")
        trip = self._resolve_active(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        refused = self._require_following(trip)
        if refused:
            return refused
        target = self.config.outstanding_actions.get(_clean(action_id) or "")
        if (
            target is None
            or target.followed_trip_reference != trip.followed_trip_reference
            or target.status != "open"
        ):
            return _err("action_not_open", "That action is not currently open on this trip", "action_id")
        now_text = self.config.current_time
        follow_up = ActionFollowUp(
            follow_up_id=self._next_id("follow_up_seq", "FU"),
            followed_trip_reference=trip.followed_trip_reference,
            action_id=target.action_id,
            follow_up_type=follow_up_type,
            note=cleaned_note,
            recorded_at=now_text,
        )
        self.config.follow_ups[follow_up.follow_up_id] = follow_up
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "action_followed_up",
            follow_up.follow_up_id,
            f"{follow_up_type} on {target.action_id}",
            now_text,
        )
        return {
            "follow_up_id": follow_up.follow_up_id,
            "followed_trip_reference": trip.followed_trip_reference,
            "action_id": follow_up.action_id,
            "follow_up_type": follow_up.follow_up_type,
            "note": follow_up.note,
            "recorded_at": follow_up.recorded_at,
            "action_status": target.status,
            "completion_state": self._completion_state(trip),
        }

    @tool
    def withdraw_followed_trip(
        self,
        returned_reference: str,
        reason_code: Literal["duplicate_follow", "traveler_cancelled", "mis_registered", "closed_elsewhere"],
        note: str,
    ) -> dict:
        """End the coordinator's following of a trip, keeping every record readable.

        The trip drops out of active lists and refuses later mirrored writes; its submission status,
        subscription mirror, notice impacts, requests and follow-ups are untouched. Re-registering the
        same returned reference afterwards creates a new record that replaces this one.

        Args:
            returned_reference: The trip's current or a prior returned reference.
            reason_code: One of duplicate_follow, traveler_cancelled, mis_registered, closed_elsewhere.
            note: Coordinator's stated reason for ending the follow; required non-empty.

        Returns:
            dict: followed_trip_reference, consulate_returned_reference, withdrawn follow_state,
            withdrawn_at, the reason and note, and the derived following_ended completion_state.
        """
        if reason_code not in WITHDRAWAL_REASON_CODES:
            return _err("invalid_parameter", "reason_code is not a known withdrawal reason code", "reason_code")
        cleaned_note = _clean(note)
        if cleaned_note is None:
            return _err("invalid_parameter", "note is required", "note")
        trip = self._resolve(returned_reference)
        if trip is None:
            return _err("not_found", "No followed trip matches that reference", "returned_reference")
        if trip.follow_state == "withdrawn":
            return _err("already_withdrawn", "This trip is already withdrawn", "returned_reference")
        now_text = self.config.current_time
        trip.follow_state = "withdrawn"
        trip.withdrawn_at = now_text
        trip.withdrawal_reason_code = reason_code
        trip.withdrawal_note = cleaned_note
        self._touch(trip)
        self._record_event(
            trip.followed_trip_reference,
            "trip_withdrawn",
            trip.followed_trip_reference,
            f"following ended ({reason_code})",
            now_text,
        )
        return {
            "followed_trip_reference": trip.followed_trip_reference,
            "consulate_returned_reference": trip.consulate_returned_reference,
            "follow_state": trip.follow_state,
            "withdrawn_at": trip.withdrawn_at,
            "withdrawal_reason_code": trip.withdrawal_reason_code,
            "withdrawal_note": trip.withdrawal_note,
            "completion_state": self._completion_state(trip),
            "subscription_unchanged": True,
            "submission_unchanged": True,
        }


TOOL_CLASS = CoordinatorDesk
