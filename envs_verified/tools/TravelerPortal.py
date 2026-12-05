"""TravelerPortal — the traveler-facing self-service surface of the VisaOffice
Bristol Portugal short-stay Schengen service.

A signed-in traveler resolves their own application by the consulate returned
reference, reads its standing and outstanding action, pauses or resumes the
advisory subscription on that reference, and reads the notices that arrived in
a chosen Europe/London window.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (closed vocabularies)
# ---------------------------------------------------------------------------

STATUS_LABELS: Dict[str, str] = {
    "submitted": "Application submitted",
    "under_consideration": "Being considered by the consulate",
    "further_documents_requested": "More documents needed",
    "changed_departure_recorded": "Departure date change recorded",
    "decision_recorded": "Decision recorded",
    "closed": "Case closed",
}

INCOMPLETE_STATUSES = ("further_documents_requested", "changed_departure_recorded")

ACTION_CODES: List[str] = [
    "additional_financial_evidence",
    "departure_date_change",
    "insurance_requirement_change",
    "appointment_or_biometrics_instruction",
    "processing_time_change",
    "consular_fee_change",
]

EVENT_TYPES: List[str] = [
    "case_linked",
    "case_link_corrected",
    "status_mirrored",
    "subscription_mirrored",
    "subscription_paused",
    "subscription_resumed",
    "notice_mirrored",
    "notice_acknowledged",
    "window_read",
    "alert_destination_updated",
]

REASON_CODES: List[str] = ["travel_underway", "checking_infrequently", "no_reason"]

MAX_WINDOW_SPAN_DAYS = 366
DEFAULT_EVENT_LIMIT = 50
MAX_EVENT_LIMIT = 200

DESTINATIONS: Dict[str, str] = {"PT": "Portugal"}

NOT_FOUND_CASE_MESSAGE = "No case with that returned reference is linked to your account."
NOT_FOUND_NOTICE_MESSAGE = "No notice with that identifier and version is linked to your account."


class _Unset(str):
    """Marker type for an optional argument the caller did not supply."""


UNSET: _Unset = _Unset("__unset__")


StatusLiteral = Literal[
    "submitted",
    "under_consideration",
    "further_documents_requested",
    "changed_departure_recorded",
    "decision_recorded",
    "closed",
]

ActionCodeLiteral = Literal[
    "additional_financial_evidence",
    "departure_date_change",
    "insurance_requirement_change",
    "appointment_or_biometrics_instruction",
    "processing_time_change",
    "consular_fee_change",
]

EventTypeLiteral = Literal[
    "case_linked",
    "case_link_corrected",
    "status_mirrored",
    "subscription_mirrored",
    "subscription_paused",
    "subscription_resumed",
    "notice_mirrored",
    "notice_acknowledged",
    "window_read",
    "alert_destination_updated",
]


# ---------------------------------------------------------------------------
# Time helpers (deterministic: time only ever comes from state)
# ---------------------------------------------------------------------------


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant carrying an offset into an aware UTC datetime."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _parse_local_date(value: str) -> Optional[date]:
    """Parse a strict YYYY-MM-DD calendar date (round-trip verified)."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class PortalTraveler(BaseModel):
    """The signed-in traveler's own account; the scope key of every portal read."""

    traveler_ref: str = Field(description="Portal-issued stable identifier of the signed-in traveler.")
    display_name: str = Field(description="Given-and-family display name shown back to the traveler.")
    family_name: str = Field(description="Family name as it appears on the application.")
    date_of_birth: str = Field(description="ISO date (YYYY-MM-DD) of birth, date only.")
    alert_email: str = Field(description="Email address alerts are sent to.")
    alert_mobile: Optional[str] = Field(default=None, description="E.164 mobile number, or null when none supplied.")
    preferred_language: Literal["en-GB", "pt-PT"] = Field(default="en-GB", description="Wording language.")
    created_at: str = Field(description="UTC instant the profile was opened.")
    updated_at: str = Field(description="UTC instant of the last alert-destination change.")


class OutstandingAction(BaseModel):
    """A required action the traveler must take, mirrored from an upstream fact."""

    action_code: ActionCodeLiteral = Field(description="Action code from the closed catalog.")
    text: str = Field(description="Short traveler-facing instruction.")
    due_date: Optional[str] = Field(default=None, description="ISO due date, or null when none.")


class TravelerCase(BaseModel):
    """Traveler-safe projection of one submitted application, keyed by returned reference."""

    case_ref: str = Field(description="Portal-local case identifier, unique per version.")
    traveler_ref: str = Field(description="Owner scope key.")
    returned_reference: str = Field(description="Consulate returned reference, stored verbatim.")
    destination: Literal["PT"] = Field(default="PT", description="Destination code from the closed catalog.")
    visa_class: Literal["short_stay_schengen"] = Field(default="short_stay_schengen", description="Visa class.")
    application_reference_on_file: Optional[str] = Field(
        default=None, description="Office (TripCase) application reference, display only."
    )
    submitted_on: str = Field(description="ISO date the application was submitted at the consulate.")
    status_code: StatusLiteral = Field(description="Mirrored submission status.")
    rule_version_label: Optional[str] = Field(default=None, description="EntryRules version label, display only.")
    consular_fee_eur: Optional[Union[int, float]] = Field(default=None, description="Consular fee in EUR, never converted.")
    outstanding_action: Optional[OutstandingAction] = Field(
        default=None, description="Required traveler action for an incomplete status."
    )
    last_mirrored_at: str = Field(description="UTC instant of the most recent mirror for this version.")
    superseded_by: Optional[str] = Field(default=None, description="Replacement case_ref once corrected.")


class PauseInterval(BaseModel):
    """One pause interval of an advisory subscription."""

    paused_at: str = Field(description="UTC instant the pause began.")
    resumed_at: Optional[str] = Field(default=None, description="UTC instant the pause ended, or null while open.")
    changed_by: Literal["traveler"] = Field(default="traveler", description="Always the traveler.")


class AdvisorySubscription(BaseModel):
    """The portal's mirror of the AdvisoryWire subscription for one returned reference."""

    subscription_ref: str = Field(description="AdvisoryWire subscription reference, preserved verbatim.")
    traveler_ref: str = Field(description="Owner scope key.")
    returned_reference: str = Field(description="Returned reference this subscription follows, verbatim.")
    destination: Literal["PT"] = Field(default="PT", description="Destination code covered.")
    rule_version_label: Optional[str] = Field(default=None, description="Rule version label, display only.")
    state: Literal["active", "paused"] = Field(default="active", description="Subscription state.")
    state_changed_at: str = Field(description="UTC instant of the last state change.")
    created_at: str = Field(description="UTC instant the subscription was mirrored.")
    pause_history: List[PauseInterval] = Field(default_factory=list, description="Ordered pause intervals.")


class NoticeArrival(BaseModel):
    """The portal's mirror of one published AdvisoryWire notice version."""

    notice_id: str = Field(description="AdvisoryWire notice identifier, preserved verbatim.")
    version: int = Field(description="Published version number of the notice.")
    traveler_ref: str = Field(description="Owner scope key resolved from the matched reference.")
    matched_returned_reference: str = Field(description="Returned reference AdvisoryWire matched, verbatim.")
    destination: Literal["PT"] = Field(default="PT", description="Destination code the notice affects.")
    affected_rule_version_label: Optional[str] = Field(default=None, description="Rule version label, display only.")
    title: str = Field(description="Short traveler-facing headline.")
    required_action: OutstandingAction = Field(description="Required action carried by the notice.")
    effective_from: str = Field(description="Europe/London local date the notice takes effect.")
    effective_until: Optional[str] = Field(default=None, description="Europe/London local end date, or null.")
    arrived_at: str = Field(description="UTC instant the version arrived; the only window filter field.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this one replaces, or null.")
    status: Literal["published", "superseded", "withdrawn"] = Field(default="published", description="Notice status.")
    acknowledged_at: Optional[str] = Field(default=None, description="UTC instant the traveler acknowledged.")


class NoticeWindowRead(BaseModel):
    """Record of one notice-window query the traveler ran."""

    window_id: str = Field(description="Portal-local identifier of the query.")
    traveler_ref: str = Field(description="Owner scope key of the traveler who ran the query.")
    returned_reference: str = Field(description="Returned reference the window was read for, verbatim.")
    from_date: str = Field(description="Inclusive Europe/London local start date.")
    to_date: str = Field(description="Inclusive Europe/London local end date.")
    requested_at: str = Field(description="UTC instant the query was accepted.")
    result_count: int = Field(description="Number of notice versions returned.")
    arrived_while_paused_count: int = Field(description="How many arrived during a pause interval.")


class PortalEvent(BaseModel):
    """Append-only entry in the traveler's own portal trail."""

    event_id: str = Field(description="Portal-local event identifier, increasing in creation order.")
    traveler_ref: str = Field(description="Owner scope key.")
    event_type: EventTypeLiteral = Field(description="Type of portal change.")
    subject_ref: str = Field(description="Record the event concerns.")
    at: str = Field(description="UTC instant of the event.")
    note: str = Field(description="Short machine-generated description.")


class MainModel(BaseModel):
    """Complete TravelerPortal state; yields a valid state from an empty dict."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Current UTC instant.")
    office_time_zone: str = Field(default="Europe/London", description="Time zone used for local dates.")
    traveler: PortalTraveler = Field(
        default_factory=lambda: PortalTraveler(
            traveler_ref="TRV-1001",
            display_name="Amelia Hart",
            family_name="Hart",
            date_of_birth="1989-04-12",
            alert_email="amelia.hart@example.com",
            alert_mobile=None,
            preferred_language="en-GB",
            created_at="2026-07-20T14:00:00Z",
            updated_at="2026-07-20T14:00:00Z",
        ),
        description="The signed-in traveler.",
    )
    cases: Dict[str, TravelerCase] = Field(default_factory=dict, description="Case versions keyed by case_ref.")
    subscriptions: Dict[str, AdvisorySubscription] = Field(
        default_factory=dict, description="Subscriptions keyed by returned reference."
    )
    notices: Dict[str, NoticeArrival] = Field(default_factory=dict, description="Notice versions keyed by id::version.")
    window_reads: Dict[str, NoticeWindowRead] = Field(default_factory=dict, description="Window reads by window_id.")
    events: List[PortalEvent] = Field(default_factory=list, description="Append-only portal trail.")
    case_seq: int = Field(default=0, description="Last issued case identifier number.")
    event_seq: int = Field(default=0, description="Last issued event identifier number.")
    window_seq: int = Field(default=0, description="Last issued window identifier number.")


DATABASE_SCHEMA = [
    PortalTraveler,
    OutstandingAction,
    TravelerCase,
    PauseInterval,
    AdvisorySubscription,
    NoticeArrival,
    NoticeWindowRead,
    PortalEvent,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/traveler", "/cases", "/subscriptions"],
    "advance": ["/notices"],
    "protected": [
        "/traveler/traveler_ref",
        "/traveler/created_at",
        "/cases/*/case_ref",
        "/cases/*/traveler_ref",
        "/subscriptions/*/subscription_ref",
        "/subscriptions/*/traveler_ref",
        "/notices/*/traveler_ref",
    ],
    "collections": {
        "/cases": {"key": "case_ref", "counter": "/case_seq", "counter_prefix": "TC-", "counter_offset": 0},
        "/subscriptions": {"key": "returned_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes (host owns permissions and clocks)."""
    traveler = after.get("traveler") or {}
    traveler_ref = traveler.get("traveler_ref")

    cases = after.get("cases") or {}
    current_refs: Dict[str, str] = {}
    for key, case in cases.items():
        if key != case.get("case_ref"):
            raise ValueError(f"case '{key}': stored key must equal case_ref '{case.get('case_ref')}'")
        if case.get("traveler_ref") != traveler_ref:
            raise ValueError(
                f"case '{key}': traveler_ref '{case.get('traveler_ref')}' must equal the signed-in traveler "
                f"'{traveler_ref}'"
            )
        code = case.get("status_code")
        action = case.get("outstanding_action")
        if code in INCOMPLETE_STATUSES and not action:
            raise ValueError(
                f"case '{key}': status_code '{code}' requires a non-null outstanding_action "
                f"with action_code and text"
            )
        if code not in INCOMPLETE_STATUSES and action:
            raise ValueError(
                f"case '{key}': status_code '{code}' must carry a null outstanding_action; "
                f"only {' / '.join(INCOMPLETE_STATUSES)} carry one"
            )
        if action:
            if action.get("action_code") not in ACTION_CODES:
                raise ValueError(
                    f"case '{key}': outstanding_action.action_code '{action.get('action_code')}' is not one of "
                    f"{ACTION_CODES}"
                )
        superseded_by = case.get("superseded_by")
        if superseded_by is not None and superseded_by not in cases:
            raise ValueError(f"case '{key}': superseded_by '{superseded_by}' must name an existing case_ref")
        if superseded_by is None:
            reference = case.get("returned_reference")
            if reference in current_refs:
                raise ValueError(
                    f"case '{key}': returned_reference '{reference}' is already the current reference of case "
                    f"'{current_refs[reference]}'; retire one of them"
                )
            current_refs[reference] = key

    subscriptions = after.get("subscriptions") or {}
    for key, sub in subscriptions.items():
        if key != sub.get("returned_reference"):
            raise ValueError(
                f"subscription '{key}': stored key must equal returned_reference '{sub.get('returned_reference')}'"
            )
        if sub.get("traveler_ref") != traveler_ref:
            raise ValueError(f"subscription '{key}': traveler_ref must equal the signed-in traveler '{traveler_ref}'")
        history = sub.get("pause_history") or []
        open_intervals = [interval for interval in history if not interval.get("resumed_at")]
        if sub.get("state") == "paused" and len(open_intervals) != 1:
            raise ValueError(
                f"subscription '{key}': a paused subscription needs exactly one open pause interval, "
                f"found {len(open_intervals)}"
            )
        if sub.get("state") == "active" and open_intervals:
            raise ValueError(
                f"subscription '{key}': an active subscription cannot have an open pause interval; "
                f"set resumed_at on the open interval"
            )

    notices = after.get("notices") or {}
    for key, notice in notices.items():
        expected = f"{notice.get('notice_id')}::{notice.get('version')}"
        if key != expected:
            raise ValueError(f"notice '{key}': stored key must be '{expected}'")
        if notice.get("traveler_ref") != traveler_ref:
            raise ValueError(f"notice '{key}': traveler_ref must equal the signed-in traveler '{traveler_ref}'")
        reference = notice.get("matched_returned_reference")
        if reference not in subscriptions and reference not in current_refs:
            raise ValueError(
                f"notice '{key}': matched_returned_reference '{reference}' must be a linked case or a mirrored "
                f"subscription of this traveler"
            )
        action = notice.get("required_action") or {}
        if action.get("action_code") not in ACTION_CODES:
            raise ValueError(
                f"notice '{key}': required_action.action_code '{action.get('action_code')}' is not one of "
                f"{ACTION_CODES}"
            )

    before_events = before.get("events") or []
    after_events = after.get("events") or []
    if len(after_events) < len(before_events):
        raise ValueError("events: the portal trail is append-only and cannot shrink")
    for index, event in enumerate(before_events):
        if after_events[index] != event:
            raise ValueError(f"events[{index}]: committed portal history cannot be rewritten")


class TravelerPortal:
    """Traveler-facing self-service portal for one signed-in traveler."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _me(self) -> str:
        return self.config.traveler.traveler_ref

    def _tz(self) -> ZoneInfo:
        return ZoneInfo(self.config.office_time_zone)

    def _local_date_of(self, instant: str) -> Optional[date]:
        parsed = _parse_instant(instant)
        if parsed is None:
            return None
        return parsed.astimezone(self._tz()).date()

    def _local_render(self, instant: str) -> Optional[str]:
        parsed = _parse_instant(instant)
        if parsed is None:
            return None
        return parsed.astimezone(self._tz()).isoformat()

    def _today_local(self) -> date:
        parsed = _parse_instant(self._now())
        if parsed is None:
            raise ValueError("current_time is not a valid ISO-8601 instant")
        return parsed.astimezone(self._tz()).date()

    def _profile_payload(self):
        traveler = self.config.traveler
        return {
            "traveler_ref": traveler.traveler_ref,
            "display_name": traveler.display_name,
            "family_name": traveler.family_name,
            "date_of_birth": traveler.date_of_birth,
            "alert_destination": {
                "email": traveler.alert_email,
                "mobile": traveler.alert_mobile,
                "preferred_language": traveler.preferred_language,
            },
            "created_at": traveler.created_at,
            "updated_at": traveler.updated_at,
        }

    def _case_payload(self, case: TravelerCase):
        action = None
        if case.outstanding_action is not None:
            action = {
                "action_code": case.outstanding_action.action_code,
                "text": case.outstanding_action.text,
                "due_date": case.outstanding_action.due_date,
            }
        return {
            "case_ref": case.case_ref,
            "returned_reference": case.returned_reference,
            "destination": case.destination,
            "visa_class": case.visa_class,
            "application_reference_on_file": case.application_reference_on_file,
            "submitted_on": case.submitted_on,
            "status_code": case.status_code,
            "status_label": STATUS_LABELS[case.status_code],
            "submission_complete": case.status_code not in INCOMPLETE_STATUSES,
            "outstanding_action": action,
            "rule_version_label": case.rule_version_label,
            "consular_fee_eur": case.consular_fee_eur,
            "last_mirrored_at": case.last_mirrored_at,
            "superseded_by": case.superseded_by,
        }

    def _notice_count(self, returned_reference: str) -> int:
        return sum(
            1
            for notice in self.config.notices.values()
            if notice.matched_returned_reference == returned_reference
        )

    def _subscription_payload(self, sub: AdvisorySubscription):
        return {
            "subscription_ref": sub.subscription_ref,
            "returned_reference": sub.returned_reference,
            "destination": sub.destination,
            "rule_version_label": sub.rule_version_label,
            "state": sub.state,
            "state_changed_at": sub.state_changed_at,
            "created_at": sub.created_at,
            "pause_history": [
                {
                    "paused_at": interval.paused_at,
                    "resumed_at": interval.resumed_at,
                    "changed_by": interval.changed_by,
                }
                for interval in sub.pause_history
            ],
            "notice_count": self._notice_count(sub.returned_reference),
        }

    def _arrived_while_paused(self, returned_reference: str, arrived_at: str) -> bool:
        sub = self.config.subscriptions.get(returned_reference)
        if sub is None:
            return False
        arrived = _parse_instant(arrived_at)
        if arrived is None:
            return False
        for interval in sub.pause_history:
            start = _parse_instant(interval.paused_at)
            if start is None:
                continue
            end = _parse_instant(interval.resumed_at) if interval.resumed_at else None
            if arrived >= start and (end is None or arrived < end):
                return True
        return False

    def _notice_payload(self, notice: NoticeArrival):
        return {
            "notice_id": notice.notice_id,
            "version": notice.version,
            "matched_returned_reference": notice.matched_returned_reference,
            "destination": notice.destination,
            "affected_rule_version_label": notice.affected_rule_version_label,
            "title": notice.title,
            "required_action": {
                "action_code": notice.required_action.action_code,
                "text": notice.required_action.text,
                "due_date": notice.required_action.due_date,
            },
            "effective_from": notice.effective_from,
            "effective_until": notice.effective_until,
            "arrived_at": notice.arrived_at,
            "arrived_at_local": self._local_render(notice.arrived_at),
            "status": notice.status,
            "supersedes_version": notice.supersedes_version,
            "acknowledged_at": notice.acknowledged_at,
            "arrived_while_paused": self._arrived_while_paused(
                notice.matched_returned_reference, notice.arrived_at
            ),
        }

    def _event_payload(self, event: PortalEvent):
        return {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "subject_ref": event.subject_ref,
            "at": event.at,
            "at_local": self._local_render(event.at),
            "note": event.note,
        }

    def _append_event(self, event_type: str, subject_ref: str, note: str) -> PortalEvent:
        taken = {event.event_id for event in self.config.events}
        while True:
            self.config.event_seq += 1
            event_id = f"PE-{self.config.event_seq:06d}"
            if event_id not in taken:
                break
        event = PortalEvent(
            event_id=event_id,
            traveler_ref=self._me(),
            event_type=event_type,
            subject_ref=subject_ref,
            at=self._now(),
            note=note,
        )
        self.config.events.append(event)
        return event

    def _next_case_ref(self) -> str:
        taken = set(self.config.cases.keys())
        while True:
            self.config.case_seq += 1
            case_ref = f"TC-{self.config.case_seq:04d}"
            if case_ref not in taken:
                return case_ref

    def _next_window_id(self) -> str:
        taken = set(self.config.window_reads.keys())
        while True:
            self.config.window_seq += 1
            window_id = f"WR-{self.config.window_seq:04d}"
            if window_id not in taken:
                return window_id

    def _my_current_case(self, returned_reference: str) -> Optional[TravelerCase]:
        for case in self.config.cases.values():
            if (
                case.returned_reference == returned_reference
                and case.superseded_by is None
                and case.traveler_ref == self._me()
            ):
                return case
        return None

    def _retired_case(self, returned_reference: str) -> Optional[TravelerCase]:
        for case in self.config.cases.values():
            if (
                case.returned_reference == returned_reference
                and case.superseded_by is not None
                and case.traveler_ref == self._me()
            ):
                return case
        return None

    def _foreign_case(self, returned_reference: str) -> Optional[TravelerCase]:
        for case in self.config.cases.values():
            if case.returned_reference == returned_reference and case.traveler_ref != self._me():
                return case
        return None

    def _my_subscription(self, returned_reference: str) -> Optional[AdvisorySubscription]:
        sub = self.config.subscriptions.get(returned_reference)
        if sub is None or sub.traveler_ref != self._me():
            return None
        return sub

    def _my_notice(self, notice_id: str, version: int) -> Optional[NoticeArrival]:
        notice = self.config.notices.get(f"{notice_id}::{version}")
        if notice is None or notice.traveler_ref != self._me():
            return None
        return notice

    def _not_found_case(self):
        return {
            "error": {
                "code": "not_found",
                "message": NOT_FOUND_CASE_MESSAGE,
                "field": "returned_reference",
            }
        }

    def _not_found_notice(self):
        return {
            "error": {
                "code": "not_found",
                "message": NOT_FOUND_NOTICE_MESSAGE,
                "field": "notice_id",
            }
        }

    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None):
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _build_action(self, raw, field_name: str = "outstanding_action"):
        """Validate an action mapping and return (OutstandingAction, None) or (None, error)."""
        if not isinstance(raw, dict):
            return None, self._err(
                "invalid_action",
                f"{field_name} must be an object with action_code, text and an optional due_date.",
                field_name,
            )
        extra = sorted(set(raw.keys()) - {"action_code", "text", "due_date"})
        if extra:
            return None, self._err(
                "unexpected_field",
                f"{field_name} carries unsupported keys: {extra}.",
                field_name,
            )
        code = raw.get("action_code")
        if not isinstance(code, str) or code not in ACTION_CODES:
            return None, self._err(
                "invalid_action_code",
                f"{field_name}.action_code must be one of {ACTION_CODES}.",
                f"{field_name}.action_code",
            )
        text = raw.get("text")
        if not isinstance(text, str) or text == "":
            return None, self._err(
                "invalid_action_text",
                f"{field_name}.text must be a non-empty traveler-facing instruction.",
                f"{field_name}.text",
            )
        due_date = raw.get("due_date")
        if due_date is not None and _parse_local_date(due_date) is None:
            return None, self._err(
                "invalid_due_date",
                f"{field_name}.due_date must be a YYYY-MM-DD date or null.",
                f"{field_name}.due_date",
            )
        return OutstandingAction(action_code=code, text=text, due_date=due_date), None

    def _validate_status_fields(self, status_code: str, action_raw, carried_action):
        """Return (action, error) for a mirrored status, honouring the incompleteness rule."""
        if status_code in INCOMPLETE_STATUSES:
            if action_raw is None:
                if carried_action is not None:
                    return carried_action, None
                return None, self._err(
                    "missing_field",
                    f"status_code '{status_code}' requires an outstanding_action with action_code and text.",
                    "outstanding_action",
                )
            return self._build_action(action_raw)
        if action_raw is not None:
            return None, self._err(
                "unexpected_field",
                f"outstanding_action is only accepted for {' / '.join(INCOMPLETE_STATUSES)}.",
                "outstanding_action",
            )
        return None, None

    # -- discovery and own-case readback ------------------------------------

    @tool
    def get_my_profile(self) -> dict:
        """Read the signed-in traveler's own profile and alert destination.

        Takes no arguments and can only ever return the signed-in traveler's
        record: name, family name, date of birth, the email, mobile and
        language alerts are sent to, and the instants the profile was opened
        and last changed. Read-only.

        Returns:
            The profile object with traveler_ref, display_name, family_name,
            date_of_birth, alert_destination {email, mobile, preferred_language},
            created_at and updated_at.
        """
        return self._profile_payload()

    @tool
    def update_alert_destination(
        self,
        alert_email: Optional[str] = None,
        alert_mobile: Optional[str] = UNSET,
        preferred_language: Optional[Literal["en-GB", "pt-PT"]] = None,
    ) -> dict:
        """Change where the traveler's advisory alerts are sent.

        Supply at least one of the three fields; supplying none is refused.
        alert_mobile is E.164 (a leading + then 7 to 15 digits) and an explicit
        null removes the stored number, while omitting it keeps the current one.
        The change is portal-local: no already-mirrored notice is resent,
        re-dated or altered and no subscription state changes.

        Args:
            alert_email: New email address; one @ with non-empty local part and
                domain.
            alert_mobile: New E.164 mobile number, or null to remove the stored
                number.
            preferred_language: Wording language, en-GB or pt-PT.

        Returns:
            The full updated profile in the get_my_profile shape, with
            updated_at set to the current instant.
        """
        if alert_email is None and alert_mobile is UNSET and preferred_language is None:
            return self._err(
                "missing_field",
                "Supply at least one of alert_email, alert_mobile or preferred_language.",
            )
        if alert_mobile == "__unset__":
            alert_mobile = UNSET

        if alert_email is not None:
            if not isinstance(alert_email, str):
                return self._err("invalid_email", "alert_email must be a string address.", "alert_email")
            parts = alert_email.split("@")
            if (
                len(parts) != 2
                or not parts[0]
                or not parts[1]
                or any(ch.isspace() for ch in alert_email)
                or "." not in parts[1]
            ):
                return self._err(
                    "invalid_email",
                    "alert_email must contain one @ with a non-empty local part and domain.",
                    "alert_email",
                )

        mobile_given = alert_mobile is not UNSET
        if mobile_given and alert_mobile is not None:
            if not isinstance(alert_mobile, str):
                return self._err(
                    "invalid_mobile",
                    "alert_mobile must be E.164 text (a leading + then 7 to 15 digits) or null.",
                    "alert_mobile",
                )
            digits = alert_mobile[1:] if alert_mobile.startswith("+") else ""
            if not (7 <= len(digits) <= 15) or not digits.isdigit():
                return self._err(
                    "invalid_mobile",
                    "alert_mobile must be E.164 text (a leading + then 7 to 15 digits) or null.",
                    "alert_mobile",
                )

        if preferred_language is not None and preferred_language not in ("en-GB", "pt-PT"):
            return self._err(
                "invalid_language",
                "preferred_language must be en-GB or pt-PT.",
                "preferred_language",
            )

        changed = []
        traveler = self.config.traveler
        if alert_email is not None:
            traveler.alert_email = alert_email
            changed.append("email")
        if mobile_given:
            traveler.alert_mobile = alert_mobile
            changed.append("mobile")
        if preferred_language is not None:
            traveler.preferred_language = preferred_language
            changed.append("language")
        traveler.updated_at = self._now()
        self._append_event(
            "alert_destination_updated",
            traveler.traveler_ref,
            "Alert destination updated: " + ", ".join(changed),
        )
        return self._profile_payload()

    @tool
    def list_my_cases(self, include_superseded: bool = False) -> dict:
        """List the application cases linked to the signed-in traveler.

        Only this traveler's cases are listed, newest mirror first; there is no
        filter for destination or for other travelers. Case versions retired by
        correct_case_link are hidden unless include_superseded is true, in which
        case they appear with superseded_by populated.

        Args:
            include_superseded: When true, also list retired case versions.

        Returns:
            count and cases, each carrying case_ref, returned_reference,
            status_code, status_label, submission_complete, outstanding_action,
            submitted_on, rule_version_label, consular_fee_eur and
            superseded_by.
        """
        if not isinstance(include_superseded, bool):
            return self._err(
                "invalid_parameter",
                "include_superseded must be a boolean.",
                "include_superseded",
            )
        rows = [
            case
            for case in self.config.cases.values()
            if case.traveler_ref == self._me() and (include_superseded or case.superseded_by is None)
        ]
        rows.sort(key=lambda case: (_parse_instant(case.last_mirrored_at) or datetime.min.replace(tzinfo=timezone.utc), case.case_ref), reverse=True)
        return {"count": len(rows), "cases": [self._case_payload(case) for case in rows]}

    @tool
    def get_my_case(self, returned_reference: str) -> dict:
        """Read one of the traveler's submitted applications by returned reference.

        The reference must be the consulate returned reference exactly as it was
        recorded; the office application reference is not a key and is refused
        like an unknown reference. An unknown reference and a reference linked
        to another traveler give the identical not_found body. Read-only.

        Args:
            returned_reference: The consulate returned reference, stored verbatim.

        Returns:
            The case object with case_ref, status_code, status_label,
            submission_complete, outstanding_action, submitted_on and
            rule_version_label.
        """
        if not isinstance(returned_reference, str) or returned_reference == "":
            return self._not_found_case()
        case = self._my_current_case(returned_reference)
        if case is None:
            return self._not_found_case()
        return self._case_payload(case)

    # -- case mirroring and correction --------------------------------------

    def _validate_case_fields(
        self,
        destination,
        visa_class,
        submitted_on,
        consular_fee_eur,
        rule_version_label,
        application_reference_on_file,
        returned_reference,
    ):
        """Validate mirrored case inputs; return (values, error)."""
        if destination != "PT":
            return None, self._err(
                "invalid_destination", "destination must be PT for this office.", "destination"
            )
        if visa_class != "short_stay_schengen":
            return None, self._err(
                "invalid_visa_class",
                "visa_class must be short_stay_schengen.",
                "visa_class",
            )
        submitted = _parse_local_date(submitted_on)
        if submitted is None:
            return None, self._err(
                "invalid_submitted_on",
                "submitted_on must be a YYYY-MM-DD calendar date.",
                "submitted_on",
            )
        if submitted > self._today_local():
            return None, self._err(
                "submitted_on_in_future",
                "submitted_on may not be later than today in Europe/London.",
                "submitted_on",
            )
        if consular_fee_eur is not None:
            if isinstance(consular_fee_eur, bool) or not isinstance(consular_fee_eur, (int, float)):
                return None, self._err(
                    "invalid_consular_fee",
                    "consular_fee_eur must be a positive number of euro.",
                    "consular_fee_eur",
                )
            fee = consular_fee_eur
            numeric = float(fee)
            if numeric != numeric or numeric in (float("inf"), float("-inf")) or numeric <= 0:
                return None, self._err(
                    "invalid_consular_fee",
                    "consular_fee_eur must be a finite positive number of euro.",
                    "consular_fee_eur",
                )
        else:
            fee = None
        for name, value in (
            ("rule_version_label", rule_version_label),
            ("application_reference_on_file", application_reference_on_file),
        ):
            if value is not None and (not isinstance(value, str) or value == ""):
                return None, self._err(
                    "invalid_parameter",
                    f"{name} must be a non-empty string when supplied.",
                    name,
                )
        if (
            application_reference_on_file is not None
            and application_reference_on_file == returned_reference
        ):
            return None, self._err(
                "invalid_reference",
                "application_reference_on_file must be the office reference, not the returned reference.",
                "application_reference_on_file",
            )
        return {
            "submitted_on": submitted_on,
            "consular_fee_eur": fee,
            "rule_version_label": rule_version_label,
            "application_reference_on_file": application_reference_on_file,
        }, None

    @tool
    def record_case_link(
        self,
        returned_reference: str,
        destination: str,
        visa_class: str,
        submitted_on: str,
        status_code: StatusLiteral,
        outstanding_action: Optional[Dict[str, Optional[str]]] = None,
        rule_version_label: Optional[str] = None,
        application_reference_on_file: Optional[str] = None,
        consular_fee_eur: Optional[float] = None,
    ) -> dict:
        """Record SubmissionDesk's returned reference and status as the traveler's own case.

        The returned reference is stored verbatim and must not be the office
        application reference; the first call creates the case and each later
        call for the same reference updates that same case in place. A status of
        further_documents_requested or changed_departure_recorded requires an
        outstanding_action {action_code, text, due_date}; any other status
        refuses one. A reference held by another traveler gives the not_found
        body.

        Args:
            returned_reference: Consulate returned reference from SubmissionDesk.
            destination: Destination code; only PT is accepted.
            visa_class: Visa class; only short_stay_schengen is accepted.
            submitted_on: YYYY-MM-DD submission date, not later than today in
                Europe/London.
            status_code: submitted, under_consideration,
                further_documents_requested, changed_departure_recorded,
                decision_recorded or closed.
            outstanding_action: Required action object for the two incomplete
                statuses, otherwise omit.
            rule_version_label: EntryRules version label, display only.
            application_reference_on_file: Office application reference, shown
                labelled and never used as a lookup key.
            consular_fee_eur: Consular fee in euro, recorded as published.

        Returns:
            The case object in the get_my_case shape, with case_ref,
            status_label, submission_complete and last_mirrored_at.
        """
        if not isinstance(returned_reference, str) or returned_reference == "":
            return self._err(
                "missing_field",
                "returned_reference must be the non-empty consulate returned reference.",
                "returned_reference",
            )
        if status_code not in STATUS_LABELS:
            return self._err(
                "invalid_status_code",
                f"status_code must be one of {list(STATUS_LABELS)}.",
                "status_code",
            )
        if self._foreign_case(returned_reference) is not None:
            return self._not_found_case()
        existing = self._my_current_case(returned_reference)
        if existing is None and self._retired_case(returned_reference) is not None:
            return self._err(
                "reference_retired",
                "That returned reference was retired by a case correction; correct the current case version "
                "to it instead.",
                "returned_reference",
            )

        carried_action = existing.outstanding_action if existing is not None else None
        action, error = self._validate_status_fields(status_code, outstanding_action, carried_action)
        if error is not None:
            return error

        values, error = self._validate_case_fields(
            destination,
            visa_class,
            submitted_on,
            consular_fee_eur,
            rule_version_label if rule_version_label is not None else (
                existing.rule_version_label if existing is not None else None
            ),
            application_reference_on_file
            if application_reference_on_file is not None
            else (existing.application_reference_on_file if existing is not None else None),
            returned_reference,
        )
        if error is not None:
            return error
        if existing is not None and consular_fee_eur is None:
            values["consular_fee_eur"] = existing.consular_fee_eur

        now = self._now()
        if existing is None:
            case_ref = self._next_case_ref()
            event_type = "case_linked"
            note = f"Case linked for returned reference {returned_reference}"
        else:
            case_ref = existing.case_ref
            event_type = "status_mirrored"
            note = f"Status mirrored for {returned_reference}: {status_code}"

        candidate = TravelerCase(
            case_ref=case_ref,
            traveler_ref=self._me(),
            returned_reference=returned_reference,
            destination=destination,
            visa_class=visa_class,
            application_reference_on_file=values["application_reference_on_file"],
            submitted_on=values["submitted_on"],
            status_code=status_code,
            rule_version_label=values["rule_version_label"],
            consular_fee_eur=values["consular_fee_eur"],
            outstanding_action=action,
            last_mirrored_at=now,
            superseded_by=None,
        )
        self.config.cases[candidate.case_ref] = candidate
        self._append_event(event_type, candidate.case_ref, note)
        return self._case_payload(candidate)

    @tool
    def correct_case_link(
        self,
        case_ref: str,
        reason: str,
        returned_reference: Optional[str] = None,
        submitted_on: Optional[str] = None,
        status_code: Optional[StatusLiteral] = None,
        outstanding_action: Optional[Dict[str, Optional[str]]] = None,
    ) -> dict:
        """Correct a case recorded against a wrong reference, date or status.

        The old case version is retired with superseded_by set and stays readable
        through list_my_cases(include_superseded=true); a new current version is
        created. Subscriptions and mirrored notices recorded against the old
        reference are never re-pointed, re-dated or re-matched, so the correct
        subscription must be mirrored separately.

        Args:
            case_ref: case_ref of the current version to correct.
            reason: Non-empty explanation, recorded in the event note.
            returned_reference: Corrected consulate returned reference, verbatim.
            submitted_on: Corrected YYYY-MM-DD submission date.
            status_code: Corrected mirrored status.
            outstanding_action: Replacement action object, required when the
                corrected status is further_documents_requested or
                changed_departure_recorded.

        Returns:
            The new current case in the get_my_case shape plus
            supersedes_case_ref, the retired case_ref.
        """
        if not isinstance(case_ref, str) or case_ref == "":
            return self._err("missing_field", "case_ref is required.", "case_ref")
        if not isinstance(reason, str) or reason.strip() == "":
            return self._err(
                "missing_field",
                "reason must be a non-empty explanation of the correction.",
                "reason",
            )
        current = self.config.cases.get(case_ref)
        if current is None or current.traveler_ref != self._me() or current.superseded_by is not None:
            return self._err(
                "not_found",
                "No current case version with that case_ref is linked to your account.",
                "case_ref",
            )
        if (
            returned_reference is None
            and submitted_on is None
            and status_code is None
            and outstanding_action is None
        ):
            return self._err(
                "missing_field",
                "Supply at least one of returned_reference, submitted_on or status_code.",
            )

        new_reference = current.returned_reference if returned_reference is None else returned_reference
        if not isinstance(new_reference, str) or new_reference == "":
            return self._err(
                "missing_field",
                "returned_reference must be a non-empty string when supplied.",
                "returned_reference",
            )
        if returned_reference is not None and returned_reference != current.returned_reference:
            if self._foreign_case(returned_reference) is not None:
                return self._not_found_case()
            if self._my_current_case(returned_reference) is not None:
                return self._err(
                    "reference_in_use",
                    "That returned reference is already the current reference of another of your cases.",
                    "returned_reference",
                )

        new_status = current.status_code if status_code is None else status_code
        if new_status not in STATUS_LABELS:
            return self._err(
                "invalid_status_code",
                f"status_code must be one of {list(STATUS_LABELS)}.",
                "status_code",
            )
        action, error = self._validate_status_fields(
            new_status, outstanding_action, current.outstanding_action
        )
        if error is not None:
            return error

        new_submitted = current.submitted_on if submitted_on is None else submitted_on
        values, error = self._validate_case_fields(
            current.destination,
            current.visa_class,
            new_submitted,
            current.consular_fee_eur,
            current.rule_version_label,
            current.application_reference_on_file,
            new_reference,
        )
        if error is not None:
            return error

        if (
            new_reference == current.returned_reference
            and values["submitted_on"] == current.submitted_on
            and new_status == current.status_code
            and action == current.outstanding_action
        ):
            return self._err(
                "same_reference",
                "Nothing changes: the supplied values already match the current case version.",
                "case_ref",
            )

        new_case = TravelerCase(
            case_ref=self._next_case_ref(),
            traveler_ref=self._me(),
            returned_reference=new_reference,
            destination=current.destination,
            visa_class=current.visa_class,
            application_reference_on_file=current.application_reference_on_file,
            submitted_on=values["submitted_on"],
            status_code=new_status,
            rule_version_label=current.rule_version_label,
            consular_fee_eur=current.consular_fee_eur,
            outstanding_action=action,
            last_mirrored_at=self._now(),
            superseded_by=None,
        )
        retired = current.model_copy(update={"superseded_by": new_case.case_ref})
        self.config.cases[retired.case_ref] = retired
        self.config.cases[new_case.case_ref] = new_case
        self._append_event(
            "case_link_corrected",
            new_case.case_ref,
            f"Case corrected from {current.case_ref} to {new_case.case_ref}: {reason}",
        )
        payload = self._case_payload(new_case)
        payload["supersedes_case_ref"] = current.case_ref
        return payload

    # -- subscription control (traveler only) --------------------------------

    def _resolve_subscription(self, returned_reference: str):
        """Return (subscription, error) resolving the traveler's own subscription."""
        if not isinstance(returned_reference, str) or returned_reference == "":
            return None, self._not_found_case()
        sub = self._my_subscription(returned_reference)
        if sub is not None:
            return sub, None
        if self._my_current_case(returned_reference) is not None:
            return None, self._err(
                "no_subscription",
                "No advisory subscription has been created for that returned reference yet.",
                "returned_reference",
            )
        return None, self._not_found_case()

    @tool
    def get_my_subscription(self, returned_reference: str) -> dict:
        """Read the advisory subscription attached to one of the traveler's references.

        The subscription stays readable by its original returned reference even
        after a case correction retired the case version recorded against it. If
        the traveler has a current case for the reference but the office has not
        subscribed it yet, the refusal is no_subscription; an unknown reference
        and another traveler's reference both give the identical not_found body.
        Read-only.

        Args:
            returned_reference: The consulate returned reference whose
                subscription to read, exactly as recorded.

        Returns:
            subscription_ref, returned_reference, state, state_changed_at,
            created_at, pause_history and notice_count.
        """
        sub, error = self._resolve_subscription(returned_reference)
        if error is not None:
            return error
        return self._subscription_payload(sub)

    @tool
    def record_subscription(
        self,
        returned_reference: str,
        subscription_ref: str,
        destination: str,
        rule_version_label: Optional[str] = None,
    ) -> dict:
        """Mirror AdvisoryWire's subscription for one of the traveler's references.

        A current case for that exact returned reference must belong to the
        traveler. The subscription is always mirrored in the active state; only
        the traveler can pause it. Repeating the call with the same
        subscription_ref returns the existing record unchanged and writes no
        event; a different subscription_ref for an already-subscribed reference
        is refused.

        Args:
            returned_reference: The traveler's case returned reference, verbatim.
            subscription_ref: AdvisoryWire's subscription reference, preserved
                verbatim.
            destination: Destination code covered; only PT is accepted.
            rule_version_label: Rule version label AdvisoryWire associated.

        Returns:
            The subscription in the get_my_subscription shape, including state,
            state_changed_at and an empty pause_history.
        """
        if not isinstance(subscription_ref, str) or subscription_ref == "":
            return self._err(
                "missing_field",
                "subscription_ref must be AdvisoryWire's non-empty subscription reference.",
                "subscription_ref",
            )
        if destination != "PT":
            return self._err(
                "invalid_destination", "destination must be PT for this office.", "destination"
            )
        if not isinstance(returned_reference, str) or returned_reference == "":
            return self._not_found_case()
        if self._my_current_case(returned_reference) is None:
            return self._not_found_case()
        if rule_version_label is not None and (
            not isinstance(rule_version_label, str) or rule_version_label == ""
        ):
            return self._err(
                "invalid_parameter",
                "rule_version_label must be a non-empty string when supplied.",
                "rule_version_label",
            )

        existing = self._my_subscription(returned_reference)
        if existing is not None:
            if existing.subscription_ref == subscription_ref:
                return self._subscription_payload(existing)
            return self._err(
                "subscription_exists",
                "That returned reference already has a different advisory subscription.",
                "subscription_ref",
            )

        now = self._now()
        sub = AdvisorySubscription(
            subscription_ref=subscription_ref,
            traveler_ref=self._me(),
            returned_reference=returned_reference,
            destination=destination,
            rule_version_label=rule_version_label,
            state="active",
            state_changed_at=now,
            created_at=now,
            pause_history=[],
        )
        self.config.subscriptions[returned_reference] = sub
        self._append_event(
            "subscription_mirrored",
            sub.subscription_ref,
            f"Advisory subscription mirrored for {returned_reference}",
        )
        return self._subscription_payload(sub)

    @tool
    def pause_my_subscription(
        self, returned_reference: str, reason_code: Optional[str] = None
    ) -> dict:
        """Pause advisory alerts for one of the traveler's returned references.

        Pausing only stops new alert sending: every notice already or later
        matched stays readable and is flagged arrived_while_paused in later
        window reads, and no notice or subscription is deleted. Pausing an
        already-paused subscription is refused as invalid_transition and writes
        no event.

        Args:
            returned_reference: The traveler's returned reference to pause.
            reason_code: Optional reason recorded in the event note:
                travel_underway, checking_infrequently or no_reason.

        Returns:
            The subscription with state paused, state_changed_at and the open
            pause_history interval, plus alert_suppression for the advisory side.
        """
        if reason_code is not None and reason_code not in REASON_CODES:
            return self._err(
                "invalid_parameter",
                f"reason_code must be one of {REASON_CODES}.",
                "reason_code",
            )
        sub, error = self._resolve_subscription(returned_reference)
        if error is not None:
            return error
        if sub.state != "active":
            return self._err(
                "invalid_transition",
                "That subscription is already paused.",
                "returned_reference",
            )

        now = self._now()
        sub.state = "paused"
        sub.state_changed_at = now
        sub.pause_history.append(PauseInterval(paused_at=now, resumed_at=None, changed_by="traveler"))
        note = "Advisory subscription paused"
        if reason_code is not None:
            note += f" (reason: {reason_code})"
        self._append_event("subscription_paused", sub.subscription_ref, note)

        payload = self._subscription_payload(sub)
        payload["alert_suppression"] = {
            "subscription_ref": sub.subscription_ref,
            "returned_reference": sub.returned_reference,
            "state": "paused",
            "effective_from": now,
            "suppress_new_alerts": True,
        }
        return payload

    @tool
    def resume_my_subscription(self, returned_reference: str) -> dict:
        """Resume advisory alerts for one of the traveler's returned references.

        The open pause interval is closed at the current instant so the traveler
        can tell exactly which notices arrived while alerts were off; those
        notices stay readable and keep their arrived_while_paused flag. Resuming
        an already-active subscription is refused as invalid_transition and
        writes no event.

        Args:
            returned_reference: The traveler's returned reference to resume.

        Returns:
            The subscription with state active, state_changed_at and the closed
            pause_history interval, plus alert_suppression for the advisory side.
        """
        sub, error = self._resolve_subscription(returned_reference)
        if error is not None:
            return error
        if sub.state != "paused":
            return self._err(
                "invalid_transition",
                "That subscription is not paused, so there is nothing to resume.",
                "returned_reference",
            )

        now = self._now()
        for interval in sub.pause_history:
            if interval.resumed_at is None:
                interval.resumed_at = now
        sub.state = "active"
        sub.state_changed_at = now
        self._append_event(
            "subscription_resumed", sub.subscription_ref, "Advisory subscription resumed"
        )

        payload = self._subscription_payload(sub)
        payload["alert_suppression"] = {
            "subscription_ref": sub.subscription_ref,
            "returned_reference": sub.returned_reference,
            "state": "active",
            "effective_from": now,
            "suppress_new_alerts": False,
        }
        return payload

    # -- notices ------------------------------------------------------------

    def _notice_order(self, notice: NoticeArrival):
        arrived = _parse_instant(notice.arrived_at) or datetime.min.replace(tzinfo=timezone.utc)
        return (arrived, notice.notice_id, notice.version)

    def _my_reference_known(self, returned_reference: str) -> bool:
        if self._my_subscription(returned_reference) is not None:
            return True
        if self._my_current_case(returned_reference) is not None:
            return True
        return self._retired_case(returned_reference) is not None

    @tool
    def record_notice_version(
        self,
        notice_id: str,
        version: int,
        matched_returned_reference: str,
        title: str,
        required_action: Dict[str, Optional[str]],
        effective_from: str,
        arrived_at: str,
        status: Literal["published", "withdrawn"],
        effective_until: Optional[str] = None,
        supersedes_version: Optional[int] = None,
        affected_rule_version_label: Optional[str] = None,
    ) -> dict:
        """Record a published or withdrawn AdvisoryWire notice version matched to the traveler.

        The matched returned reference must be one of the traveler's own; another
        traveler's reference and an unknown reference give the identical
        not_found body, and the portal never re-decides applicability. arrived_at
        must be a UTC instant not later than the current instant, because a
        notice that has not arrived is not readable. A published version naming
        supersedes_version flips that earlier version to superseded; a withdrawn
        version flips the named version, or the latest published version of the
        notice, to withdrawn. Both stay readable.

        Args:
            notice_id: AdvisoryWire notice identifier, preserved verbatim.
            version: Published version number; higher versions supersede lower.
            matched_returned_reference: The returned reference AdvisoryWire
                matched the notice to.
            title: Short traveler-facing headline.
            required_action: {action_code, text, due_date} with action_code from
                additional_financial_evidence, departure_date_change,
                insurance_requirement_change,
                appointment_or_biometrics_instruction, processing_time_change or
                consular_fee_change.
            effective_from: Europe/London local date the notice takes effect.
            arrived_at: UTC ISO-8601 instant the version arrived.
            status: published for a new or superseding version, withdrawn for a
                withdrawal.
            effective_until: Europe/London local end date, or null.
            supersedes_version: Version of the same notice this record replaces.
            affected_rule_version_label: EntryRules rule version label affected.

        Returns:
            The mirrored notice in the get_my_notice shape, with status,
            arrived_at, arrived_at_local and arrived_while_paused.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return self._err(
                "missing_field", "notice_id must be AdvisoryWire's non-empty notice identifier.", "notice_id"
            )
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            return self._err(
                "invalid_version", "version must be a positive integer.", "version"
            )
        if supersedes_version is not None:
            if isinstance(supersedes_version, bool) or not isinstance(supersedes_version, int):
                return self._err(
                    "invalid_version",
                    "supersedes_version must be an integer version number.",
                    "supersedes_version",
                )
        if status not in ("published", "withdrawn"):
            return self._err(
                "invalid_status",
                "status must be published or withdrawn.",
                "status",
            )
        if not isinstance(title, str) or title == "":
            return self._err(
                "missing_field", "title must be a non-empty traveler-facing headline.", "title"
            )
        if not isinstance(matched_returned_reference, str) or matched_returned_reference == "":
            return self._not_found_case()
        if not self._my_reference_known(matched_returned_reference):
            return self._not_found_case()

        action, error = self._build_action(required_action, "required_action")
        if error is not None:
            return error

        start = _parse_local_date(effective_from)
        if start is None:
            return self._err(
                "invalid_effective_from",
                "effective_from must be a YYYY-MM-DD Europe/London local date.",
                "effective_from",
            )
        if effective_until is not None:
            end = _parse_local_date(effective_until)
            if end is None:
                return self._err(
                    "invalid_effective_until",
                    "effective_until must be a YYYY-MM-DD local date or null.",
                    "effective_until",
                )
            if end < start:
                return self._err(
                    "invalid_effective_until",
                    "effective_until may not be earlier than effective_from.",
                    "effective_until",
                )
        else:
            end = None

        arrived = _parse_instant(arrived_at)
        if arrived is None:
            return self._err(
                "invalid_arrived_at",
                "arrived_at must be a UTC ISO-8601 instant such as 2026-07-24T08:20:00Z.",
                "arrived_at",
            )
        now_instant = _parse_instant(self._now())
        if now_instant is None or arrived > now_instant:
            return self._err(
                "arrived_at_in_future",
                "arrived_at may not be later than the current instant; a notice that has not arrived is "
                "not readable.",
                "arrived_at",
            )

        key = f"{notice_id}::{version}"
        if key in self.config.notices:
            return self._err(
                "notice_version_exists",
                "That notice version is already mirrored.",
                "version",
            )
        if affected_rule_version_label is not None and (
            not isinstance(affected_rule_version_label, str) or affected_rule_version_label == ""
        ):
            return self._err(
                "invalid_parameter",
                "affected_rule_version_label must be a non-empty string when supplied.",
                "affected_rule_version_label",
            )

        versions = {
            notice.version: notice
            for notice in self.config.notices.values()
            if notice.notice_id == notice_id
        }

        target_version = supersedes_version
        if target_version is not None:
            if target_version >= version or target_version not in versions:
                return self._err(
                    "notice_version_order",
                    "supersedes_version must name an earlier mirrored version of the same notice.",
                    "supersedes_version",
                )
        elif status == "withdrawn":
            published = [v for v, notice in versions.items() if notice.status == "published"]
            if not published:
                return self._err(
                    "notice_version_order",
                    "A withdrawal needs a mirrored published version to withdraw.",
                    "supersedes_version",
                )
            target_version = max(published)

        new_status = "withdrawn" if status == "withdrawn" else "published"
        notice = NoticeArrival(
            notice_id=notice_id,
            version=version,
            traveler_ref=self._me(),
            matched_returned_reference=matched_returned_reference,
            destination="PT",
            affected_rule_version_label=affected_rule_version_label,
            title=title,
            required_action=action,
            effective_from=start.isoformat(),
            effective_until=end.isoformat() if end is not None else None,
            arrived_at=arrived_at,
            supersedes_version=supersedes_version,
            status=new_status,
            acknowledged_at=None,
        )

        self.config.notices[key] = notice
        if target_version is not None and target_version in versions:
            predecessor = self.config.notices[f"{notice_id}::{target_version}"]
            predecessor.status = "withdrawn" if status == "withdrawn" else "superseded"

        self._append_event(
            "notice_mirrored",
            notice_id,
            f"Notice {notice_id} version {version} mirrored as {new_status} for "
            f"{matched_returned_reference}",
        )
        return self._notice_payload(notice)

    @tool
    def list_my_notices_in_window(
        self, returned_reference: str, from_date: str, to_date: str
    ) -> dict:
        """List the traveler's notices that arrived in a Europe/London date window.

        Both dates are inclusive Europe/London local dates and filtering is on the
        arrival instant only, never on the notice's effective dates, so a notice
        that arrived inside the window but takes effect later is listed and one
        that arrived earlier but is still effective is not. Notices that arrived
        while the subscription was paused are included and flagged
        arrived_while_paused. Every successful read is recorded and appends a
        window_read event.

        Args:
            returned_reference: The traveler's returned reference whose notices
                to read, exactly as recorded.
            from_date: Inclusive local start date, YYYY-MM-DD.
            to_date: Inclusive local end date, YYYY-MM-DD; not later than today
                in Europe/London, span at most 366 days.

        Returns:
            window_id, from_date, to_date, requested_at, result_count,
            arrived_while_paused_count and notices ordered by arrival instant.
        """
        if not isinstance(returned_reference, str) or returned_reference == "":
            return self._not_found_case()
        if not self._my_reference_known(returned_reference):
            return self._not_found_case()

        start = _parse_local_date(from_date)
        if start is None:
            return self._err(
                "invalid_window",
                "from_date must be a YYYY-MM-DD Europe/London local date.",
                "from_date",
            )
        end = _parse_local_date(to_date)
        if end is None:
            return self._err(
                "invalid_window",
                "to_date must be a YYYY-MM-DD Europe/London local date.",
                "to_date",
            )
        if start > end:
            return self._err(
                "invalid_window",
                "from_date may not be later than to_date.",
                "from_date",
            )
        if end > self._today_local():
            return self._err(
                "window_in_future",
                "The window end may not be later than today in Europe/London.",
                "to_date",
            )
        if (end - start).days + 1 > MAX_WINDOW_SPAN_DAYS:
            return self._err(
                "window_too_long",
                f"The window may span at most {MAX_WINDOW_SPAN_DAYS} days inclusive.",
                "to_date",
            )

        selected = []
        for notice in self.config.notices.values():
            if notice.traveler_ref != self._me():
                continue
            if notice.matched_returned_reference != returned_reference:
                continue
            local_day = self._local_date_of(notice.arrived_at)
            if local_day is None or local_day < start or local_day > end:
                continue
            selected.append(notice)
        selected.sort(key=self._notice_order)

        rows = [self._notice_payload(notice) for notice in selected]
        paused_count = sum(1 for row in rows if row["arrived_while_paused"])
        window_id = self._next_window_id()
        read = NoticeWindowRead(
            window_id=window_id,
            traveler_ref=self._me(),
            returned_reference=returned_reference,
            from_date=start.isoformat(),
            to_date=end.isoformat(),
            requested_at=self._now(),
            result_count=len(rows),
            arrived_while_paused_count=paused_count,
        )
        self.config.window_reads[window_id] = read
        self._append_event(
            "window_read",
            window_id,
            f"Read notices for {read.from_date} to {read.to_date}: {read.result_count} results, "
            f"{read.arrived_while_paused_count} arrived while paused",
        )
        return {
            "window_id": window_id,
            "returned_reference": returned_reference,
            "from_date": read.from_date,
            "to_date": read.to_date,
            "requested_at": read.requested_at,
            "result_count": read.result_count,
            "arrived_while_paused_count": read.arrived_while_paused_count,
            "notices": rows,
        }

    @tool
    def get_my_notice(self, notice_id: str, version: int) -> dict:
        """Read one mirrored notice version in full.

        Only a notice matched to the traveler's own returned reference is
        readable; an unknown notice, an unknown version and another traveler's
        notice all give the identical not_found body. Staff-only material such as
        editor identity or other affected travelers is never returned, and no
        window read is recorded.

        Args:
            notice_id: Notice identifier as returned by a window read.
            version: Version number of the notice to read.

        Returns:
            title, required_action, effective_from, effective_until, arrived_at,
            arrived_at_local, status, supersedes_version, acknowledged_at and
            arrived_while_paused.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return self._not_found_notice()
        if isinstance(version, bool) or not isinstance(version, int):
            return self._not_found_notice()
        notice = self._my_notice(notice_id, version)
        if notice is None:
            return self._not_found_notice()
        return self._notice_payload(notice)

    @tool
    def acknowledge_notice_action(
        self, notice_id: str, version: int, note: Optional[str] = None
    ) -> dict:
        """Mark that the traveler has read a notice's required action.

        The acknowledgement is portal-local: it never changes the case status,
        outstanding action or submission completion, and never touches the
        notice text or any AdvisoryWire or SubmissionDesk fact. A second
        acknowledgement of the same version is refused as invalid_transition and
        writes no event.

        Args:
            notice_id: Notice identifier.
            version: Version number being acknowledged.
            note: Optional short message stored in the event note only.

        Returns:
            The notice in the get_my_notice shape with acknowledged_at set to the
            current instant.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return self._not_found_notice()
        if isinstance(version, bool) or not isinstance(version, int):
            return self._not_found_notice()
        if note is not None and not isinstance(note, str):
            return self._err("invalid_parameter", "note must be a string when supplied.", "note")
        notice = self._my_notice(notice_id, version)
        if notice is None:
            return self._not_found_notice()
        if notice.acknowledged_at is not None:
            return self._err(
                "invalid_transition",
                "That notice version has already been acknowledged.",
                "version",
            )
        notice.acknowledged_at = self._now()
        message = f"Acknowledged notice {notice_id} version {version}"
        if note:
            message += f": {note}"
        self._append_event("notice_acknowledged", notice_id, message)
        return self._notice_payload(notice)

    @tool
    def list_portal_events(
        self, event_type: Optional[EventTypeLiteral] = None, limit: int = DEFAULT_EVENT_LIMIT
    ) -> dict:
        """List the traveler's own append-only portal trail, newest first.

        Covers case links and corrections, status mirrors, subscription mirrors
        and pause/resume changes, mirrored notices, acknowledgements, window
        reads and alert-destination changes. Only this traveler's events are
        listed; staff-side records are never returned.

        Args:
            event_type: Optional filter, one of case_linked, case_link_corrected,
                status_mirrored, subscription_mirrored, subscription_paused,
                subscription_resumed, notice_mirrored, notice_acknowledged,
                window_read or alert_destination_updated.
            limit: Maximum events to return, 1 to 200; defaults to 50.

        Returns:
            count and events, each with event_id, event_type, subject_ref, at,
            at_local and note.
        """
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._err(
                "invalid_parameter",
                f"event_type must be one of {EVENT_TYPES}.",
                "event_type",
            )
        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._err(
                "invalid_parameter", "limit must be an integer from 1 to 200.", "limit"
            )
        if limit < 1 or limit > MAX_EVENT_LIMIT:
            return self._err(
                "invalid_parameter", "limit must be an integer from 1 to 200.", "limit"
            )
        rows = [event for event in self.config.events if event.traveler_ref == self._me()]
        if event_type is not None:
            rows = [event for event in rows if event.event_type == event_type]
        rows.reverse()
        rows = rows[:limit]
        return {"count": len(rows), "events": [self._event_payload(event) for event in rows]}


TOOL_CLASS = TravelerPortal
