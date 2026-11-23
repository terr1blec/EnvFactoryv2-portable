"""InterviewDesk — employer hiring panel interview console for the HiringOffice ecosystem."""

from __future__ import annotations

import functools
import math
from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool as _public_tool

UTC = timezone.utc
TIMEZONE_NAME = "America/Boise"
try:
    BOISE: timezone = ZoneInfo(TIMEZONE_NAME)  # type: ignore[assignment]
except Exception:  # pragma: no cover - fallback when tzdata is unavailable
    BOISE = timezone(timedelta(hours=-6), TIMEZONE_NAME)  # type: ignore[assignment]

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

DECISION_CODES: List[str] = ["advance_to_offer", "decline"]
ATTENDANCE_CODES: List[str] = ["attended", "no_show_candidate", "no_show_panel", "not_held"]
APPOINTMENT_STATUSES: List[str] = [
    "confirmed",
    "completed",
    "no_show",
    "not_held",
    "cancelled",
    "superseded",
]
CASE_STATUSES: List[str] = ["open", "scheduled", "awaiting_decision", "decision_recorded", "closed"]
SLOT_STATUSES: List[str] = ["proposed", "confirmed", "withdrawn", "expired"]
CANCELER_TYPES: List[str] = ["host", "candidate", "agency"]
LOCATION_TYPES: List[str] = ["physical", "phone", "video_conference", "custom"]
STAGE_CODES: List[str] = ["practical_assessment", "panel_interview", "follow_up"]
PANEL_ROLES: List[str] = ["hiring_manager", "head_chef", "kitchen_lead", "hr_representative"]
SUPERSEDE_REASONS: List[str] = [
    "panel_member_correction",
    "decision_code_corrected",
    "note_corrected",
    "wrong_appointment_referenced",
]
NOTICE_TYPES: List[str] = ["withdrawn", "returned_for_rescreen"]
EVENT_TYPES: List[str] = [
    "handoff_recorded",
    "handoff_voided",
    "slots_proposed",
    "slot_confirmed",
    "appointment_rescheduled",
    "appointment_corrected",
    "appointment_cancelled",
    "attendance_recorded",
    "decision_recorded",
    "decision_superseded",
    "withdrawal_recorded",
    "case_closed",
]
CLOSE_REASON_CODES: List[str] = ["application_withdrawn", "returned_for_rescreen", "handoff_voided"]
MAX_PAGE_SIZE = 100
DEFAULT_LOCATION = {
    "location_type": "physical",
    "location_detail": "Cedar Bench Kitchen, 1320 W Main St, Boise, ID",
}

REASON_RULES: Dict[str, Dict[str, str]] = {
    "strong_match": {"decision_code": "advance_to_offer", "attendance_code": "attended"},
    "insufficient_line_cook_experience": {"decision_code": "decline", "attendance_code": "attended"},
    "food_handler_certification_missing": {"decision_code": "decline", "attendance_code": "attended"},
    "availability_mismatch": {"decision_code": "decline", "attendance_code": "attended"},
    "failed_practical": {"decision_code": "decline", "attendance_code": "attended"},
    "communication_concerns": {"decision_code": "decline", "attendance_code": "attended"},
    "candidate_no_show": {"decision_code": "decline", "attendance_code": "no_show_candidate"},
    "panel_no_show": {"decision_code": "decline", "attendance_code": "no_show_panel"},
}


class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _guarded(fn):
    """Return refusals as the desk's error envelope instead of raising them."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _Refusal as refusal:
            return refusal.payload()

    return wrapper


def _tool(fn):
    """Mark a guarded method as an agent-facing tool."""
    return _public_tool(_guarded(fn))


def _parse_dt(value: object, field: str, naive_tz: Optional[timezone] = None) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_datetime", f"{field} must be an ISO 8601 date-time string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_datetime", f"{field} must be an ISO 8601 date-time string.", field)
    if parsed.tzinfo is None:
        if naive_tz is None:
            raise _Refusal(
                "invalid_datetime",
                f"{field} must include a UTC offset such as Z or -06:00.",
                field,
            )
        parsed = parsed.replace(tzinfo=naive_tz)
    return parsed.astimezone(UTC)


def _iso(moment: datetime) -> str:
    value = moment.astimezone(UTC)
    if value.microsecond:
        return value.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _local(moment: datetime) -> str:
    return moment.astimezone(BOISE).isoformat()


def _seq(reference: str) -> int:
    tail = reference.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


class PanelMember(BaseModel):
    name: str
    role: Literal["hiring_manager", "head_chef", "kitchen_lead", "hr_representative"]


class Cancellation(BaseModel):
    canceler_type: Literal["host", "candidate", "agency"]
    reason: str
    cancelled_at: str


class Attendance(BaseModel):
    attendance_code: Literal["attended", "no_show_candidate", "no_show_panel", "not_held"]
    note: Optional[str] = None
    recorded_at: str
    recorded_by: str


class Correction(BaseModel):
    corrected_at: str
    reason: str
    changed_fields: List[str] = Field(default_factory=list)
    previous_values: Dict[str, str] = Field(default_factory=dict)


class WithdrawalNotice(BaseModel):
    notice_type: Literal["withdrawn", "returned_for_rescreen"]
    notified_at: str
    reason: str
    peer_reference: str


class ShortlistHandoff(BaseModel):
    shortlist_reference: str
    application_reference: str
    candidate_reference: str
    requisition_reference: str
    requisition_version: int = Field(ge=0)
    submitted_resume_version: int = Field(ge=0)
    submitted_preference_version: int = Field(ge=0)
    candidate_full_name: str
    candidate_phone: str
    candidate_email: str
    candidate_location: str
    desired_shift: str
    max_commute_minutes: int = Field(ge=0)
    min_hourly_rate: float = Field(ge=0)
    contact_method: Literal["email", "phone", "text"]
    panel_note: Optional[str] = None
    released_at: str
    received_at: str
    case_status: Literal["active", "closed", "voided"] = "active"
    void_reason: Optional[str] = None
    voided_at: Optional[str] = None


class InterviewCase(BaseModel):
    case_reference: str
    application_reference: str
    shortlist_reference: str
    requisition_reference: str
    status: Literal["open", "scheduled", "awaiting_decision", "decision_recorded", "closed"] = "open"
    opened_at: str
    closed_at: Optional[str] = None
    close_reason_code: Optional[
        Literal["application_withdrawn", "returned_for_rescreen", "handoff_voided"]
    ] = None
    current_appointment_reference: Optional[str] = None
    decision_reference: Optional[str] = None
    withdrawal_notice: Optional[WithdrawalNotice] = None
    updated_at: str


class InterviewSlot(BaseModel):
    slot_reference: str
    case_reference: str
    application_reference: str
    interview_stage_code: Literal["practical_assessment", "panel_interview", "follow_up"]
    starts_at: str
    ends_at: str
    duration_minutes: int = Field(ge=15, le=240)
    location_type: Literal["physical", "phone", "video_conference", "custom"]
    location_detail: str
    panel_members: List[PanelMember]
    slot_status: Literal["proposed", "confirmed", "withdrawn"] = "proposed"
    confirmed_appointment_reference: Optional[str] = None
    withdrawn_reason: Optional[
        Literal[
            "slot_not_selected",
            "appointment_cancelled",
            "interview_rescheduled",
            "application_withdrawn",
            "handoff_voided",
            "slot_expired",
        ]
    ] = None
    proposed_at: str


class InterviewAppointment(BaseModel):
    appointment_reference: str
    case_reference: str
    application_reference: str
    interview_stage_code: Literal["practical_assessment", "panel_interview", "follow_up"]
    panel_members: List[PanelMember]
    timezone: str = TIMEZONE_NAME
    starts_at: str
    ends_at: str
    duration_minutes: int = Field(ge=15, le=240)
    location_type: Literal["physical", "phone", "video_conference", "custom"]
    location_detail: str
    status: Literal[
        "confirmed", "completed", "no_show", "not_held", "cancelled", "superseded"
    ] = "confirmed"
    confirmed_at: str
    supersedes_appointment_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    cancellation: Optional[Cancellation] = None
    attendance: Optional[Attendance] = None
    corrections: List[Correction] = Field(default_factory=list)
    created_at: str
    updated_at: str


class PanelDecision(BaseModel):
    decision_reference: str
    application_reference: str
    case_reference: str
    shortlist_reference: str
    requisition_reference: str
    appointment_reference: str
    decision_code: Literal["advance_to_offer", "decline"]
    reason_code: Literal[
        "strong_match",
        "insufficient_line_cook_experience",
        "food_handler_certification_missing",
        "availability_mismatch",
        "failed_practical",
        "communication_concerns",
        "candidate_no_show",
        "panel_no_show",
    ]
    decision_note: str
    decided_at: str
    panel_members: List[PanelMember]
    recorded_at: str
    status: Literal["current", "superseded", "withdrawn"] = "current"
    supersedes_decision_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    supersede_reason: Optional[
        Literal[
            "panel_member_correction",
            "decision_code_corrected",
            "note_corrected",
            "wrong_appointment_referenced",
        ]
    ] = None
    withdrawal_reason: Optional[str] = None


class InterviewEvent(BaseModel):
    event_reference: str
    case_reference: str
    application_reference: str
    event_type: Literal[
        "handoff_recorded",
        "handoff_voided",
        "slots_proposed",
        "slot_confirmed",
        "appointment_rescheduled",
        "appointment_corrected",
        "appointment_cancelled",
        "attendance_recorded",
        "decision_recorded",
        "decision_superseded",
        "withdrawal_recorded",
        "case_closed",
    ]
    at: str
    actor: Literal["panel_coordinator", "interview_scheduler", "agency_recruiter", "candidate_notice"]
    reason: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)
    peer_reference: Optional[str] = None


class InterviewDeskState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    case_seq: int = 0
    slot_seq: int = 0
    appointment_seq: int = 0
    decision_seq: int = 0
    event_seq: int = 0
    handoffs: Dict[str, ShortlistHandoff] = Field(default_factory=dict)
    cases: Dict[str, InterviewCase] = Field(default_factory=dict)
    slots: Dict[str, InterviewSlot] = Field(default_factory=dict)
    appointments: Dict[str, InterviewAppointment] = Field(default_factory=dict)
    decisions: Dict[str, PanelDecision] = Field(default_factory=dict)
    events: Dict[str, InterviewEvent] = Field(default_factory=dict)


AUTHORING_POLICY = {
    "seed": ["/handoffs", "/cases", "/slots", "/appointments", "/decisions", "/events"],
    "advance": ["/events"],
    "protected": [
        "/handoffs/*/shortlist_reference",
        "/handoffs/*/application_reference",
        "/cases/*/case_reference",
        "/slots/*/slot_reference",
        "/appointments/*/appointment_reference",
        "/decisions/*/decision_reference",
        "/events/*/event_reference",
    ],
    "collections": {
        "/handoffs": {"key": "shortlist_reference"},
        "/cases": {
            "key": "case_reference",
            "counter": "/case_seq",
            "counter_prefix": "CASE-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/slots": {
            "key": "slot_reference",
            "counter": "/slot_seq",
            "counter_prefix": "SLOT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/appointments": {
            "key": "appointment_reference",
            "counter": "/appointment_seq",
            "counter_prefix": "APPT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/decisions": {
            "key": "decision_reference",
            "counter": "/decision_seq",
            "counter_prefix": "DEC-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: links, identity and append-only history."""
    handoffs = after.get("handoffs") or {}
    cases = after.get("cases") or {}
    slots = after.get("slots") or {}
    appointments = after.get("appointments") or {}
    decisions = after.get("decisions") or {}
    events = after.get("events") or {}

    for key, row in handoffs.items():
        if row.get("shortlist_reference") != key:
            raise ValueError(f"handoff {key}: shortlist_reference must equal the collection key {key!r}")
    live_by_app: Dict[str, str] = {}
    for key, case in cases.items():
        if case.get("case_reference") != key:
            raise ValueError(f"case {key}: case_reference must equal the collection key {key!r}")
        handoff = handoffs.get(case.get("shortlist_reference"))
        if handoff is None:
            raise ValueError(
                f"case {key}: shortlist_reference {case.get('shortlist_reference')!r} does not exist in /handoffs"
            )
        if handoff.get("application_reference") != case.get("application_reference"):
            raise ValueError(
                f"case {key}: application_reference {case.get('application_reference')!r} must match handoff "
                f"{handoff.get('shortlist_reference')!r} application {handoff.get('application_reference')!r}"
            )
        if case.get("status") == "closed":
            if not case.get("closed_at"):
                raise ValueError(f"case {key}: closed_at is required once status is closed")
        else:
            previous = live_by_app.get(case.get("application_reference"))
            if previous is not None:
                raise ValueError(
                    f"case {key}: application {case.get('application_reference')!r} already has live case "
                    f"{previous!r}; only one live case per application is allowed"
                )
            live_by_app[case.get("application_reference")] = key
    for key, slot in slots.items():
        if slot.get("case_reference") not in cases:
            raise ValueError(
                f"slot {key}: case_reference {slot.get('case_reference')!r} does not exist in /cases"
            )
    live_by_case: Dict[str, str] = {}
    for key, appointment in appointments.items():
        case = cases.get(appointment.get("case_reference"))
        if case is None:
            raise ValueError(
                f"appointment {key}: case_reference {appointment.get('case_reference')!r} does not exist in /cases"
            )
        if appointment.get("application_reference") != case.get("application_reference"):
            raise ValueError(
                f"appointment {key}: application_reference {appointment.get('application_reference')!r} must match "
                f"case {case.get('case_reference')!r} application {case.get('application_reference')!r}"
            )
        target = appointment.get("superseded_by")
        if target and target not in appointments:
            raise ValueError(f"appointment {key}: superseded_by {target!r} does not exist in /appointments")
        if appointment.get("status") == "confirmed":
            previous = live_by_case.get(appointment.get("case_reference"))
            if previous is not None:
                raise ValueError(
                    f"appointment {key}: case {appointment.get('case_reference')!r} already has live appointment "
                    f"{previous!r}; reschedule through a superseding booking"
                )
            live_by_case[appointment.get("case_reference")] = key
    for key, decision in decisions.items():
        if decision.get("case_reference") not in cases:
            raise ValueError(
                f"decision {key}: case_reference {decision.get('case_reference')!r} does not exist in /cases"
            )
        if decision.get("appointment_reference") not in appointments:
            raise ValueError(
                f"decision {key}: appointment_reference {decision.get('appointment_reference')!r} does not exist in "
                "/appointments"
            )
    for key, old in (before.get("handoffs") or {}).items():
        new = handoffs.get(key)
        if new is None:
            raise ValueError(f"handoff {key}: recorded handoffs cannot be deleted")
        for field in (
            "application_reference",
            "candidate_reference",
            "requisition_reference",
            "requisition_version",
            "submitted_resume_version",
            "submitted_preference_version",
            "released_at",
            "received_at",
        ):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"handoff {key}: field {field} is immutable (was {old.get(field)!r}, got {new.get(field)!r})"
                )
    for key, old in (before.get("cases") or {}).items():
        new = cases.get(key)
        if new is None:
            raise ValueError(f"case {key}: recorded cases cannot be deleted")
        for field in ("application_reference", "shortlist_reference", "requisition_reference", "opened_at"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"case {key}: field {field} is immutable (was {old.get(field)!r}, got {new.get(field)!r})"
                )
        if old.get("status") == "closed" and new.get("status") != "closed":
            raise ValueError(f"case {key}: a closed case cannot be reopened (status {new.get('status')!r})")
    for key, old in (before.get("appointments") or {}).items():
        new = appointments.get(key)
        if new is None:
            raise ValueError(f"appointment {key}: recorded appointments cannot be deleted")
        if old.get("status") in ("cancelled", "superseded", "completed", "no_show", "not_held"):
            if new.get("status") != old.get("status"):
                raise ValueError(
                    f"appointment {key}: status {old.get('status')!r} is terminal and cannot become "
                    f"{new.get('status')!r}"
                )
    for key, old in (before.get("decisions") or {}).items():
        new = decisions.get(key)
        if new is None:
            raise ValueError(f"decision {key}: recorded decisions cannot be deleted")
        for field in ("decision_code", "reason_code", "decided_at", "appointment_reference"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"decision {key}: field {field} is immutable (was {old.get(field)!r}, got {new.get(field)!r}); "
                    "record a replacement decision instead"
                )
        if old.get("status") != "current" and new.get("status") != old.get("status"):
            raise ValueError(
                f"decision {key}: status {old.get('status')!r} is terminal and cannot become "
                f"{new.get('status')!r}"
            )
    for key, old in (before.get("events") or {}).items():
        new = events.get(key)
        if new is None:
            raise ValueError(f"event {key}: the event trail is append-only")
        if new != old:
            raise ValueError(f"event {key}: the event trail is append-only and cannot be rewritten")


class InterviewDesk:
    """The Cedar Bench Kitchen hiring panel's interview console."""

    def __init__(self, config: dict):
        self.config = InterviewDeskState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _stamp(self) -> str:
        return _iso(self._now())

    def _next_id(self, collection: Dict[str, BaseModel], prefix: str, base: int, counter_field: str) -> str:
        best = base - 1
        for key in collection:
            if key.startswith(prefix):
                tail = key[len(prefix):]
                if tail.isdigit():
                    best = max(best, int(tail))
        best = max(best, int(getattr(self.config, counter_field)))
        candidate = best + 1
        while f"{prefix}{candidate}" in collection:
            candidate += 1
        setattr(self.config, counter_field, candidate)
        return f"{prefix}{candidate}"

    def _add_event(
        self,
        case: InterviewCase,
        event_type: str,
        actor: str,
        reason: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        peer_reference: Optional[str] = None,
    ) -> InterviewEvent:
        reference = self._next_id(self.config.events, "EVT-", 9001, "event_seq")
        event = InterviewEvent(
            event_reference=reference,
            case_reference=case.case_reference,
            application_reference=case.application_reference,
            event_type=event_type,
            at=self._stamp(),
            actor=actor,
            reason=reason,
            changed_fields=list(changed_fields or []),
            peer_reference=peer_reference,
        )
        self.config.events[reference] = event
        return event

    def _case_for_application(self, application_reference: str) -> Optional[InterviewCase]:
        matches = [c for c in self.config.cases.values() if c.application_reference == application_reference]
        if not matches:
            return None
        live = [c for c in matches if c.status != "closed"]
        pool = live or matches
        return max(pool, key=lambda c: _seq(c.case_reference))

    def _latest_handoff_for_application(self, application_reference: str) -> Optional[ShortlistHandoff]:
        matches = [h for h in self.config.handoffs.values() if h.application_reference == application_reference]
        if not matches:
            return None
        return max(matches, key=lambda h: (h.received_at, _seq(h.shortlist_reference)))

    def _parse_members(self, raw: object, field: str = "panel_members") -> List[PanelMember]:
        if not isinstance(raw, list) or not raw:
            raise _Refusal(
                "invalid_argument",
                f"{field} must be a non-empty list of objects with name and role.",
                field,
            )
        members: List[PanelMember] = []
        for item in raw:
            if not isinstance(item, dict):
                raise _Refusal("invalid_argument", f"Each entry of {field} must be an object.", field)
            name = item.get("name")
            role = item.get("role")
            if not isinstance(name, str) or not name.strip():
                raise _Refusal("invalid_argument", f"Each entry of {field} needs a non-blank name.", field)
            if role not in PANEL_ROLES:
                raise _Refusal(
                    "invalid_argument",
                    f"Panel role {role!r} is not one of: {', '.join(PANEL_ROLES)}.",
                    field,
                )
            members.append(PanelMember(name=name, role=role))
        return members

    def _parse_slot_requests(self, raw: object, field: str = "proposed_slots") -> List[datetime]:
        if not isinstance(raw, list) or not raw:
            raise _Refusal(
                "invalid_argument",
                f"{field} must be a non-empty list of objects with starts_at or local_starts_at.",
                field,
            )
        starts: List[datetime] = []
        for item in raw:
            if not isinstance(item, dict):
                raise _Refusal("invalid_argument", f"Each entry of {field} must be an object.", field)
            explicit = item.get("starts_at")
            local_value = item.get("local_starts_at")
            if explicit is not None:
                starts.append(_parse_dt(explicit, field))
            elif local_value is not None:
                starts.append(_parse_dt(local_value, field, naive_tz=BOISE))
            else:
                raise _Refusal(
                    "invalid_argument",
                    f"Each entry of {field} needs starts_at or local_starts_at.",
                    field,
                )
        return starts

    def _check_business_hours(self, start: datetime, end: datetime, field: str = "starts_at") -> None:
        local_start = start.astimezone(BOISE)
        local_end = end.astimezone(BOISE)
        opening = local_start.replace(hour=8, minute=0, second=0, microsecond=0)
        closing = local_start.replace(hour=17, minute=0, second=0, microsecond=0)
        inside = (
            local_start.weekday() <= 4
            and local_start >= opening
            and local_end <= closing
            and local_end.date() == local_start.date()
        )
        if not inside:
            raise _Refusal(
                "slot_outside_business_hours",
                f"Proposed slot {local_start.isoformat()} to {local_end.isoformat()} falls outside "
                "08:00-17:00 America/Boise Monday-Friday.",
                field,
            )

    def _check_booking_conflicts(
        self,
        application_reference: str,
        members: List[PanelMember],
        start: datetime,
        end: datetime,
        exclude: Optional[str] = None,
        field: str = "panel_members",
    ) -> None:
        names = [m.name.strip().lower() for m in members]
        for appointment in self.config.appointments.values():
            if appointment.appointment_reference == exclude:
                continue
            if appointment.status not in ("confirmed", "completed"):
                continue
            other_start = _parse_dt(appointment.starts_at, "starts_at")
            other_end = _parse_dt(appointment.ends_at, "ends_at")
            if not (start < other_end and other_start < end):
                continue
            if appointment.application_reference == application_reference:
                raise _Refusal(
                    "candidate_double_booked",
                    f"The candidate is already booked in {appointment.appointment_reference} from "
                    f"{appointment.starts_at} to {appointment.ends_at}.",
                    field,
                )
            for member in appointment.panel_members:
                if member.name.strip().lower() in names:
                    raise _Refusal(
                        "panel_double_booked",
                        f"{member.name} already holds {appointment.appointment_reference} from "
                        f"{appointment.starts_at} to {appointment.ends_at}.",
                        field,
                    )

    def _paginate(self, rows: List[dict], page: object, per_page: object) -> dict:
        if not isinstance(page, int) or isinstance(page, bool) or page < 1:
            raise _Refusal("invalid_filter", "page must be a positive integer.", "page")
        if not isinstance(per_page, int) or isinstance(per_page, bool) or not 1 <= per_page <= MAX_PAGE_SIZE:
            raise _Refusal(
                "invalid_filter", f"per_page must be an integer from 1 to {MAX_PAGE_SIZE}.", "per_page"
            )
        total = len(rows)
        start = (page - 1) * per_page
        window = rows[start:start + per_page]
        more = start + per_page < total
        return {
            "collection": window,
            "pagination": {
                "count": len(window),
                "page": page,
                "per_page": per_page,
                "total_count": total,
                "next_page_token": str(page + 1) if more else None,
            },
        }

    # --------------------------------------------------------------- serializers
    def _handoff_dict(self, handoff: ShortlistHandoff) -> dict:
        return handoff.model_dump()

    def _case_dict(self, case: InterviewCase) -> dict:
        return case.model_dump()

    def _slot_dict(self, slot: InterviewSlot) -> dict:
        data = slot.model_dump()
        start = _parse_dt(slot.starts_at, "starts_at")
        data["local_starts_at"] = _local(start)
        if slot.slot_status == "proposed" and start <= self._now():
            data["slot_status"] = "expired"
        return data

    def _appointment_dict(self, appointment: InterviewAppointment) -> dict:
        data = appointment.model_dump()
        data["local_starts_at"] = _local(_parse_dt(appointment.starts_at, "starts_at"))
        data["local_ends_at"] = _local(_parse_dt(appointment.ends_at, "ends_at"))
        return data

    def _decision_dict(self, decision: PanelDecision) -> dict:
        data = decision.model_dump()
        data["decided_on_local"] = _parse_dt(decision.decided_at, "decided_at").astimezone(BOISE).date().isoformat()
        return data

    def _event_dict(self, event: InterviewEvent) -> dict:
        data = event.model_dump()
        data["local_time"] = _local(_parse_dt(event.at, "at"))
        return data


    # ------------------------------------------------------------ intake tools
    @_tool
    def get_reference_data(self) -> dict:
        """List the closed vocabularies and desk rules used by every other InterviewDesk tool.

        Returns:
            dict: Catalogs for decision codes, attendance codes, appointment and case statuses, canceler and
            location types, interview stages, panel roles, supersede reasons, notice types and close reasons,
            plus the America/Boise business-hours rule and the maximum page size.
        """
        return {
            "decision_codes": list(DECISION_CODES),
            "reason_codes": [
                {"code": code, **rule} for code, rule in REASON_RULES.items()
            ],
            "attendance_codes": list(ATTENDANCE_CODES),
            "appointment_statuses": list(APPOINTMENT_STATUSES),
            "case_statuses": list(CASE_STATUSES),
            "slot_statuses": list(SLOT_STATUSES),
            "canceler_types": list(CANCELER_TYPES),
            "location_types": list(LOCATION_TYPES),
            "interview_stage_codes": list(STAGE_CODES),
            "panel_roles": list(PANEL_ROLES),
            "supersede_reasons": list(SUPERSEDE_REASONS),
            "withdrawal_notice_types": list(NOTICE_TYPES),
            "case_close_reason_codes": list(CLOSE_REASON_CODES),
            "timezone": TIMEZONE_NAME,
            "business_hours": {
                "open": "08:00",
                "close": "17:00",
                "weekdays": ["mon", "tue", "wed", "thu", "fri"],
            },
            "default_location": dict(DEFAULT_LOCATION),
            "max_page_size": MAX_PAGE_SIZE,
            "current_time": self.config.current_time,
        }

    @_tool
    def record_shortlist_handoff(
        self,
        shortlist_reference: str,
        application_reference: str,
        candidate_reference: str,
        requisition_reference: str,
        requisition_version: int,
        submitted_resume_version: int,
        submitted_preference_version: int,
        candidate_full_name: str,
        candidate_phone: str,
        candidate_email: str,
        candidate_location: str,
        desired_shift: str,
        max_commute_minutes: int,
        min_hourly_rate: float,
        contact_method: Literal["email", "phone", "text"],
        released_at: DateTimeStr,
        panel_note: Optional[str] = None,
    ) -> dict:
        """Record the shortlist ApplicationDesk released to the panel, opening the interview case for that application.

        This is the only way a case, appointment or decision can exist here. A duplicate live handoff for the same
        application is refused, as is an application that already carries a withdrawal notice.

        Args:
            shortlist_reference: ApplicationDesk's released shortlist id, e.g. SHORT-118.
            application_reference: OpeningBoard application id, e.g. APP-3107; keys the case and decision.
            candidate_reference: OpeningBoard candidate id, e.g. CAND-2214.
            requisition_reference: Requisition the application was screened against, e.g. REQ-26-0142.
            requisition_version: Requisition version the shortlist was screened against.
            submitted_resume_version: Resume version the application was submitted with.
            submitted_preference_version: Preference version the application was submitted with.
            candidate_full_name: Candidate name as submitted, shown to the panel.
            candidate_phone: Submitted phone number, shown to the panel.
            candidate_email: Submitted email address, shown to the panel.
            candidate_location: Submitted location, e.g. Boise, ID.
            desired_shift: Submitted shift preference as recorded on the application, e.g. evening.
            max_commute_minutes: Submitted maximum commute in minutes.
            min_hourly_rate: Submitted pay floor in USD per hour; reporting only, never offer terms.
            contact_method: Submitted contact channel: email, phone or text.
            released_at: When ApplicationDesk released the shortlist, ISO 8601 date-time with offset; must not be
                after current_time.
            panel_note: The one specific note the recruiter included; omit when none was included.

        Returns:
            dict: `handoff` (the stored intake record) and `case` (the opened case with its case_reference and status),
            which every later call keys on.
        """
        for name, value in (
            ("shortlist_reference", shortlist_reference),
            ("application_reference", application_reference),
            ("candidate_reference", candidate_reference),
            ("requisition_reference", requisition_reference),
            ("candidate_full_name", candidate_full_name),
            ("candidate_phone", candidate_phone),
            ("candidate_email", candidate_email),
            ("candidate_location", candidate_location),
            ("desired_shift", desired_shift),
        ):
            if not isinstance(value, str) or not value.strip():
                raise _Refusal("invalid_argument", f"{name} must be a non-blank string.", name)
        for name, value in (
            ("requisition_version", requisition_version),
            ("submitted_resume_version", submitted_resume_version),
            ("submitted_preference_version", submitted_preference_version),
            ("max_commute_minutes", max_commute_minutes),
        ):
            if not isinstance(value, int) or isinstance(value, bool):
                raise _Refusal("invalid_argument", f"{name} must be an integer.", name)
            if value < 0:
                raise _Refusal("invalid_argument", f"{name} must be zero or greater.", name)
        if not isinstance(min_hourly_rate, (int, float)) or isinstance(min_hourly_rate, bool):
            raise _Refusal("invalid_argument", "min_hourly_rate must be a number.", "min_hourly_rate")
        rate = float(min_hourly_rate)
        if not math.isfinite(rate) or rate < 0:
            raise _Refusal(
                "invalid_argument", "min_hourly_rate must be a finite non-negative number.", "min_hourly_rate"
            )
        if contact_method not in ("email", "phone", "text"):
            raise _Refusal(
                "invalid_argument", "contact_method must be email, phone or text.", "contact_method"
            )
        if panel_note is not None and not isinstance(panel_note, str):
            raise _Refusal("invalid_argument", "panel_note must be a string when supplied.", "panel_note")

        released = _parse_dt(released_at, "released_at", naive_tz=BOISE)
        now = self._now()
        if released > now:
            raise _Refusal(
                "released_at_in_future",
                f"released_at {_iso(released)} is later than current_time {self._stamp()}.",
                "released_at",
            )

        existing = self.config.handoffs.get(shortlist_reference)
        if existing is not None:
            raise _Refusal(
                "duplicate_active_handoff",
                f"Shortlist {shortlist_reference} is already recorded for application "
                f"{existing.application_reference} with case_status {existing.case_status}.",
                "shortlist_reference",
            )

        for handoff in self.config.handoffs.values():
            if handoff.application_reference != application_reference:
                continue
            if handoff.case_status == "voided":
                continue
            if handoff.case_status == "closed":
                case = self.config.cases.get(
                    next(
                        (
                            c.case_reference
                            for c in self.config.cases.values()
                            if c.shortlist_reference == handoff.shortlist_reference
                        ),
                        "",
                    )
                )
                if case is not None and case.withdrawal_notice is not None \
                        and case.withdrawal_notice.notice_type == "withdrawn":
                    raise _Refusal(
                        "application_withdrawn",
                        f"Application {application_reference} was withdrawn by notice "
                        f"{case.withdrawal_notice.peer_reference}; no further handoff is accepted.",
                        "application_reference",
                    )
                continue
            raise _Refusal(
                "duplicate_active_handoff",
                f"An active handoff already exists for this application: {handoff.shortlist_reference}.",
                "application_reference",
            )

        for case in self.config.cases.values():
            if case.application_reference != application_reference:
                continue
            if case.withdrawal_notice is not None and case.withdrawal_notice.notice_type == "withdrawn":
                raise _Refusal(
                    "application_withdrawn",
                    f"Application {application_reference} carries withdrawal notice "
                    f"{case.withdrawal_notice.peer_reference}.",
                    "application_reference",
                )
            if case.status != "closed":
                raise _Refusal(
                    "duplicate_active_handoff",
                    f"Case {case.case_reference} for this application is still {case.status}; only a voided or "
                    "closed handoff frees the application for a new release.",
                    "application_reference",
                )

        stamp = self._stamp()
        handoff = ShortlistHandoff(
            shortlist_reference=shortlist_reference,
            application_reference=application_reference,
            candidate_reference=candidate_reference,
            requisition_reference=requisition_reference,
            requisition_version=requisition_version,
            submitted_resume_version=submitted_resume_version,
            submitted_preference_version=submitted_preference_version,
            candidate_full_name=candidate_full_name,
            candidate_phone=candidate_phone,
            candidate_email=candidate_email,
            candidate_location=candidate_location,
            desired_shift=desired_shift,
            max_commute_minutes=max_commute_minutes,
            min_hourly_rate=rate,
            contact_method=contact_method,
            panel_note=panel_note,
            released_at=_iso(released),
            received_at=stamp,
            case_status="active",
        )
        case_reference = self._next_id(self.config.cases, "CASE-", 2001, "case_seq")
        case = InterviewCase(
            case_reference=case_reference,
            application_reference=application_reference,
            shortlist_reference=shortlist_reference,
            requisition_reference=requisition_reference,
            status="open",
            opened_at=stamp,
            updated_at=stamp,
        )
        self.config.handoffs[shortlist_reference] = handoff
        self.config.cases[case_reference] = case
        self._add_event(
            case,
            "handoff_recorded",
            "panel_coordinator",
            changed_fields=["handoff", "case"],
            peer_reference=shortlist_reference,
        )
        return {"handoff": self._handoff_dict(handoff), "case": self._case_dict(case)}

    @_tool
    def list_shortlist_handoffs(
        self,
        application_reference: Optional[str] = None,
        requisition_reference: Optional[str] = None,
        case_status: Optional[Literal["active", "closed", "voided"]] = None,
        received_from: Optional[DateTimeStr] = None,
        received_to: Optional[DateTimeStr] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List recorded shortlist handoffs newest first so a shortlist or application resolves to its case.

        Args:
            application_reference: Restrict to handoffs for this application reference.
            requisition_reference: Restrict to handoffs for this requisition reference.
            case_status: Restrict to active, closed or voided handoffs.
            received_from: Earliest received_at to include, ISO 8601 date-time.
            received_to: Latest received_at to include, ISO 8601 date-time.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1 to 100; defaults to 20.

        Returns:
            dict: `collection` of handoff rows with their case_reference and case_status, plus `pagination` with
            count, page, per_page, total_count and next_page_token. An empty match returns an empty collection.
        """
        lower = _parse_dt(received_from, "received_from", naive_tz=BOISE) if received_from is not None else None
        upper = _parse_dt(received_to, "received_to", naive_tz=BOISE) if received_to is not None else None
        if case_status is not None and case_status not in ("active", "closed", "voided"):
            raise _Refusal(
                "invalid_filter", "case_status must be active, closed or voided.", "case_status"
            )
        rows: List[dict] = []
        for handoff in self.config.handoffs.values():
            if application_reference is not None and handoff.application_reference != application_reference:
                continue
            if requisition_reference is not None and handoff.requisition_reference != requisition_reference:
                continue
            if case_status is not None and handoff.case_status != case_status:
                continue
            received = _parse_dt(handoff.received_at, "received_at")
            if lower is not None and received < lower:
                continue
            if upper is not None and received > upper:
                continue
            case = next(
                (
                    c
                    for c in self.config.cases.values()
                    if c.shortlist_reference == handoff.shortlist_reference
                ),
                None,
            )
            rows.append(
                {
                    "shortlist_reference": handoff.shortlist_reference,
                    "application_reference": handoff.application_reference,
                    "candidate_reference": handoff.candidate_reference,
                    "requisition_reference": handoff.requisition_reference,
                    "case_reference": case.case_reference if case else None,
                    "case_status": handoff.case_status,
                    "case_lifecycle_status": case.status if case else None,
                    "received_at": handoff.received_at,
                }
            )
        rows.sort(key=lambda row: (row["received_at"], row["shortlist_reference"]), reverse=True)
        return self._paginate(rows, 1 if page is None else page, 20 if per_page is None else per_page)

    @_tool
    def get_shortlist_handoff(
        self,
        shortlist_reference: Optional[str] = None,
        application_reference: Optional[str] = None,
    ) -> dict:
        """Read one handoff in full — submitted contact facts, versions, panel note and the case it opened.

        Args:
            shortlist_reference: Shortlist reference to read, e.g. SHORT-118.
            application_reference: Application reference whose latest handoff should be read, e.g. APP-3107.

        Returns:
            dict: `handoff` with every submitted field, plus `case_reference` and `case_status` for the case it opened.
            Supply exactly one of the two identifiers; an unknown reference is refused.
        """
        if (shortlist_reference is None) == (application_reference is None):
            raise _Refusal(
                "invalid_filter",
                "Supply exactly one of shortlist_reference or application_reference.",
                "shortlist_reference" if shortlist_reference is None else "application_reference",
            )
        if shortlist_reference is not None:
            if not isinstance(shortlist_reference, str):
                raise _Refusal(
                    "invalid_argument", "shortlist_reference must be a string.", "shortlist_reference"
                )
            handoff = self.config.handoffs.get(shortlist_reference)
            field = "shortlist_reference"
        else:
            if not isinstance(application_reference, str):
                raise _Refusal(
                    "invalid_argument", "application_reference must be a string.", "application_reference"
                )
            handoff = self._latest_handoff_for_application(application_reference)
            field = "application_reference"
        if handoff is None:
            raise _Refusal("unknown_reference", "No handoff matches the supplied reference.", field)
        case = next(
            (c for c in self.config.cases.values() if c.shortlist_reference == handoff.shortlist_reference),
            None,
        )
        return {
            "handoff": self._handoff_dict(handoff),
            "case_reference": case.case_reference if case else None,
            "case_status": case.status if case else None,
        }

    # -------------------------------------------------------- scheduling tools
    def _resolve_case(
        self,
        application_reference: Optional[str],
        shortlist_reference: Optional[str],
        case_reference: Optional[str] = None,
    ) -> InterviewCase:
        supplied = [v for v in (application_reference, shortlist_reference, case_reference) if v is not None]
        if len(supplied) != 1:
            raise _Refusal(
                "invalid_filter",
                "Supply exactly one of application_reference, shortlist_reference or case_reference.",
                "application_reference",
            )
        for value in supplied:
            if not isinstance(value, str):
                raise _Refusal("invalid_argument", "Reference identifiers must be strings.", "application_reference")
        if case_reference is not None:
            case = self.config.cases.get(case_reference)
            field = "case_reference"
        elif shortlist_reference is not None:
            case = next(
                (c for c in self.config.cases.values() if c.shortlist_reference == shortlist_reference),
                None,
            )
            field = "shortlist_reference"
        else:
            case = self._case_for_application(application_reference)  # type: ignore[arg-type]
            field = "application_reference"
        if case is None:
            raise _Refusal("case_not_found", "No interview case matches the supplied reference.", field)
        return case

    def _live_appointment(self, case: InterviewCase) -> Optional[InterviewAppointment]:
        if not case.current_appointment_reference:
            return None
        appointment = self.config.appointments.get(case.current_appointment_reference)
        if appointment is None or appointment.status != "confirmed":
            return None
        return appointment

    def _withdraw_proposed_slots(self, case: InterviewCase, reason: str) -> List[str]:
        withdrawn: List[str] = []
        for slot in self.config.slots.values():
            if slot.case_reference != case.case_reference or slot.slot_status != "proposed":
                continue
            slot.slot_status = "withdrawn"
            slot.withdrawn_reason = reason  # type: ignore[assignment]
            withdrawn.append(slot.slot_reference)
        withdrawn.sort()
        return withdrawn

    @_tool
    def request_interview(
        self,
        location_detail: str,
        panel_members: List[dict],
        proposed_slots: List[dict],
        application_reference: Optional[str] = None,
        shortlist_reference: Optional[str] = None,
        interview_stage_code: Literal[
            "practical_assessment", "panel_interview", "follow_up"
        ] = "panel_interview",
        duration_minutes: int = 60,
        location_type: Literal["physical", "phone", "video_conference", "custom"] = "physical",
    ) -> dict:
        """Offer one or more interview slots against an open case so the panel can confirm exactly one.

        Every proposal must start after current_time, fit wholly inside 08:00-17:00 America/Boise Monday-Friday and
        avoid overlapping a live booking held by any named panelist or by the same candidate.

        Args:
            location_detail: Venue address for physical, or join URL / phone bridge otherwise.
            panel_members: At least one panelist, each {name, role}; role is hiring_manager, head_chef,
                kitchen_lead or hr_representative.
            proposed_slots: One or more proposals, each {starts_at (ISO 8601 date-time with offset)} or
                {local_starts_at (America/Boise local date-time)}.
            application_reference: Application to schedule, e.g. APP-3107; resolves the case.
            shortlist_reference: Alternative key: the shortlist that opened the case, e.g. SHORT-118.
            interview_stage_code: practical_assessment, panel_interview or follow_up; defaults to panel_interview.
            duration_minutes: Interview length in minutes, 15 to 240; defaults to 60.
            location_type: physical, phone, video_conference or custom; defaults to physical.

        Returns:
            dict: `case` (case_reference, application_reference, status, current_appointment_reference) and `slots`, the
            proposals with their slot_reference, local_starts_at and slot_status to pass to confirm_interview.
        """
        case = self._resolve_case(application_reference, shortlist_reference)
        if case.status == "closed":
            raise _Refusal(
                "case_closed", f"Case {case.case_reference} is closed; no further slots can be proposed.", "application_reference"
            )
        if case.status != "open":
            raise _Refusal(
                "case_already_scheduled",
                f"Case {case.case_reference} is {case.status}; a booked interview changes through reschedule_interview.",
                "application_reference",
            )
        if case.current_appointment_reference:
            raise _Refusal(
                "appointment_exists",
                f"Case {case.case_reference} already has current appointment {case.current_appointment_reference}.",
                "application_reference",
            )
        if interview_stage_code not in STAGE_CODES:
            raise _Refusal(
                "invalid_argument",
                f"interview_stage_code must be one of: {', '.join(STAGE_CODES)}.",
                "interview_stage_code",
            )
        if not isinstance(duration_minutes, int) or isinstance(duration_minutes, bool) or not 15 <= duration_minutes <= 240:
            raise _Refusal(
                "invalid_argument", "duration_minutes must be an integer from 15 to 240.", "duration_minutes"
            )
        if location_type not in LOCATION_TYPES:
            raise _Refusal(
                "invalid_argument",
                f"location_type must be one of: {', '.join(LOCATION_TYPES)}.",
                "location_type",
            )
        if not isinstance(location_detail, str) or not location_detail.strip():
            raise _Refusal(
                "invalid_argument", "location_detail must be a non-blank string.", "location_detail"
            )
        members = self._parse_members(panel_members)
        starts = self._parse_slot_requests(proposed_slots)

        now = self._now()
        planned: List[tuple] = []
        for start in starts:
            end = start + timedelta(minutes=duration_minutes)
            if start <= now:
                raise _Refusal(
                    "slot_in_past",
                    f"Proposed slot {_local(start)} is not after current_time {self._stamp()}.",
                    "proposed_slots",
                )
            self._check_business_hours(start, end, "proposed_slots")
            self._check_booking_conflicts(
                case.application_reference, members, start, end, field="proposed_slots"
            )
            planned.append((start, end))

        stamp = self._stamp()
        created: List[InterviewSlot] = []
        for start, end in planned:
            reference = self._next_id(self.config.slots, "SLOT-", 5001, "slot_seq")
            slot = InterviewSlot(
                slot_reference=reference,
                case_reference=case.case_reference,
                application_reference=case.application_reference,
                interview_stage_code=interview_stage_code,
                starts_at=_iso(start),
                ends_at=_iso(end),
                duration_minutes=duration_minutes,
                location_type=location_type,
                location_detail=location_detail,
                panel_members=list(members),
                slot_status="proposed",
                proposed_at=stamp,
            )
            self.config.slots[reference] = slot
            created.append(slot)
        case.updated_at = stamp
        self._add_event(
            case,
            "slots_proposed",
            "interview_scheduler",
            changed_fields=["slots"],
            peer_reference=",".join(s.slot_reference for s in created),
        )
        return {
            "case": {
                "case_reference": case.case_reference,
                "application_reference": case.application_reference,
                "status": case.status,
                "current_appointment_reference": case.current_appointment_reference,
            },
            "slots": [self._slot_dict(slot) for slot in created],
        }

    @_tool
    def confirm_interview(self, slot_reference: str) -> dict:
        """Confirm exactly one proposed slot, producing the appointment that attendance and the decision attach to.

        The remaining proposals on the case are withdrawn as slot_not_selected. A case with a live appointment must
        use reschedule_interview instead, and a proposal whose start has passed can no longer be confirmed.

        Args:
            slot_reference: The single proposal to confirm, e.g. SLOT-5001, from request_interview or get_interview.

        Returns:
            dict: `appointment` (appointment_reference, frozen time/location/panel, status confirmed), `case` (status
            scheduled with current_appointment_reference) and `withdrawn_slots`, the other proposals now withdrawn.
        """
        if not isinstance(slot_reference, str) or not slot_reference.strip():
            raise _Refusal("invalid_argument", "slot_reference must be a non-blank string.", "slot_reference")
        slot = self.config.slots.get(slot_reference)
        if slot is None:
            raise _Refusal("slot_not_found", f"No interview slot {slot_reference} exists.", "slot_reference")
        case = self.config.cases.get(slot.case_reference)
        if case is None:
            raise _Refusal("case_not_found", f"Case {slot.case_reference} for this slot no longer exists.", "slot_reference")
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "slot_reference")
        if case.withdrawal_notice is not None:
            raise _Refusal(
                "application_withdrawn",
                f"Application {case.application_reference} carries a {case.withdrawal_notice.notice_type} notice "
                f"({case.withdrawal_notice.peer_reference}).",
                "slot_reference",
            )
        if slot.slot_status == "confirmed":
            raise _Refusal(
                "slot_already_confirmed",
                f"Slot {slot_reference} is already confirmed as {slot.confirmed_appointment_reference}.",
                "slot_reference",
            )
        if slot.slot_status == "withdrawn":
            raise _Refusal(
                "slot_already_withdrawn",
                f"Slot {slot_reference} was withdrawn ({slot.withdrawn_reason}).",
                "slot_reference",
            )
        if case.current_appointment_reference:
            raise _Refusal(
                "appointment_exists",
                f"Case {case.case_reference} already has appointment {case.current_appointment_reference}; use "
                "reschedule_interview to move it.",
                "slot_reference",
            )
        start = _parse_dt(slot.starts_at, "starts_at")
        end = _parse_dt(slot.ends_at, "ends_at")
        now = self._now()
        if start <= now:
            raise _Refusal(
                "slot_expired",
                f"Slot {slot_reference} started at {_local(start)}, before current_time {self._stamp()}; propose a new "
                "slot instead.",
                "slot_reference",
            )
        self._check_booking_conflicts(case.application_reference, slot.panel_members, start, end, field="slot_reference")

        stamp = self._stamp()
        appointment_reference = self._next_id(self.config.appointments, "APPT-", 7001, "appointment_seq")
        appointment = InterviewAppointment(
            appointment_reference=appointment_reference,
            case_reference=case.case_reference,
            application_reference=case.application_reference,
            interview_stage_code=slot.interview_stage_code,
            panel_members=list(slot.panel_members),
            timezone=TIMEZONE_NAME,
            starts_at=slot.starts_at,
            ends_at=slot.ends_at,
            duration_minutes=slot.duration_minutes,
            location_type=slot.location_type,
            location_detail=slot.location_detail,
            status="confirmed",
            confirmed_at=stamp,
            created_at=stamp,
            updated_at=stamp,
        )
        slot.slot_status = "confirmed"
        slot.confirmed_appointment_reference = appointment_reference
        withdrawn = self._withdraw_proposed_slots(case, "slot_not_selected")
        self.config.appointments[appointment_reference] = appointment
        case.status = "scheduled"
        case.current_appointment_reference = appointment_reference
        case.updated_at = stamp
        self._add_event(
            case,
            "slot_confirmed",
            "panel_coordinator",
            changed_fields=["current_appointment_reference", "status"],
            peer_reference=appointment_reference,
        )
        return {
            "appointment": self._appointment_dict(appointment),
            "case": {
                "case_reference": case.case_reference,
                "status": case.status,
                "current_appointment_reference": case.current_appointment_reference,
            },
            "withdrawn_slots": withdrawn,
        }

    @_tool
    def reschedule_interview(
        self,
        appointment_reference: str,
        reason: str,
        starts_at: Optional[DateTimeStr] = None,
        local_starts_at: Optional[DateTimeStr] = None,
        duration_minutes: Optional[int] = None,
        location_type: Optional[Literal["physical", "phone", "video_conference", "custom"]] = None,
        location_detail: Optional[str] = None,
        panel_members: Optional[List[dict]] = None,
    ) -> dict:
        """Move a booked interview by creating a linked replacement appointment and superseding the original.

        The old booking is kept with status superseded and superseded_by pointing at the new reference. A booking that
        has started or carries attendance cannot be rescheduled; cancel_interview or a decision follows instead.

        Args:
            appointment_reference: The current appointment being replaced, e.g. APPT-7001.
            reason: Why the interview moved, recorded on the event trail.
            starts_at: New start instant, ISO 8601 date-time with offset, stored in UTC.
            local_starts_at: New start as America/Boise local date-time; used when starts_at is omitted.
            duration_minutes: New length in minutes, 15 to 240; keeps the original length when omitted.
            location_type: physical, phone, video_conference or custom; keeps the original when omitted.
            location_detail: New venue address or join URL; keeps the original when omitted.
            panel_members: Replacement panel, each {name, role}; keeps the original panel when omitted.

        Returns:
            dict: `appointment` (the new confirmed booking with supersedes_appointment_reference) and
            `superseded_appointment` (the old reference with status superseded and superseded_by).
        """
        if not isinstance(appointment_reference, str) or not appointment_reference.strip():
            raise _Refusal(
                "invalid_argument", "appointment_reference must be a non-blank string.", "appointment_reference"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_argument", "reason must be a non-blank string.", "reason")
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            raise _Refusal(
                "appointment_not_found",
                f"No appointment {appointment_reference} exists.",
                "appointment_reference",
            )
        case = self.config.cases.get(appointment.case_reference)
        if case is None:
            raise _Refusal("case_not_found", "The appointment's case no longer exists.", "appointment_reference")
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "appointment_reference")
        if appointment.status == "superseded":
            raise _Refusal(
                "appointment_superseded",
                f"Appointment {appointment_reference} was replaced by {appointment.superseded_by}.",
                "appointment_reference",
            )
        if appointment.status == "cancelled":
            raise _Refusal(
                "appointment_cancelled",
                f"Appointment {appointment_reference} is cancelled; propose fresh slots instead.",
                "appointment_reference",
            )
        if case.current_appointment_reference != appointment_reference or appointment.status != "confirmed":
            raise _Refusal(
                "no_current_appointment",
                f"Appointment {appointment_reference} is not the case's current booking.",
                "appointment_reference",
            )
        if appointment.attendance is not None:
            raise _Refusal(
                "attendance_already_recorded",
                f"Attendance ({appointment.attendance.attendance_code}) is already recorded on this appointment; it "
                "cannot be rescheduled.",
                "appointment_reference",
            )
        if _parse_dt(appointment.starts_at, "starts_at") <= self._now():
            raise _Refusal(
                "appointment_already_started",
                f"Appointment {appointment_reference} started at {_local(_parse_dt(appointment.starts_at, 'starts_at'))}; "
                "record attendance instead.",
                "appointment_reference",
            )
        if starts_at is not None and local_starts_at is not None:
            raise _Refusal(
                "invalid_argument", "Supply only one of starts_at or local_starts_at.", "starts_at"
            )
        if starts_at is not None:
            start = _parse_dt(starts_at, "starts_at")
        elif local_starts_at is not None:
            start = _parse_dt(local_starts_at, "local_starts_at", naive_tz=BOISE)
        else:
            raise _Refusal(
                "invalid_argument", "Supply starts_at or local_starts_at for the new time.", "starts_at"
            )
        length = appointment.duration_minutes if duration_minutes is None else duration_minutes
        if not isinstance(length, int) or isinstance(length, bool) or not 15 <= length <= 240:
            raise _Refusal(
                "invalid_argument", "duration_minutes must be an integer from 15 to 240.", "duration_minutes"
            )
        new_location_type = appointment.location_type if location_type is None else location_type
        if new_location_type not in LOCATION_TYPES:
            raise _Refusal(
                "invalid_argument",
                f"location_type must be one of: {', '.join(LOCATION_TYPES)}.",
                "location_type",
            )
        new_detail = appointment.location_detail if location_detail is None else location_detail
        if not isinstance(new_detail, str) or not new_detail.strip():
            raise _Refusal(
                "invalid_argument", "location_detail must be a non-blank string.", "location_detail"
            )
        members = list(appointment.panel_members) if panel_members is None else self._parse_members(panel_members)
        end = start + timedelta(minutes=length)
        if start <= self._now():
            raise _Refusal(
                "slot_in_past",
                f"New start {_local(start)} is not after current_time {self._stamp()}.",
                "starts_at",
            )
        self._check_business_hours(start, end, "starts_at")
        self._check_booking_conflicts(
            case.application_reference, members, start, end, exclude=appointment_reference, field="starts_at"
        )

        stamp = self._stamp()
        new_reference = self._next_id(self.config.appointments, "APPT-", 7001, "appointment_seq")
        replacement = InterviewAppointment(
            appointment_reference=new_reference,
            case_reference=case.case_reference,
            application_reference=case.application_reference,
            interview_stage_code=appointment.interview_stage_code,
            panel_members=list(members),
            timezone=TIMEZONE_NAME,
            starts_at=_iso(start),
            ends_at=_iso(end),
            duration_minutes=length,
            location_type=new_location_type,
            location_detail=new_detail,
            status="confirmed",
            confirmed_at=stamp,
            supersedes_appointment_reference=appointment_reference,
            created_at=stamp,
            updated_at=stamp,
        )
        appointment.status = "superseded"
        appointment.superseded_by = new_reference
        appointment.updated_at = stamp
        self.config.appointments[new_reference] = replacement
        withdrawn = self._withdraw_proposed_slots(case, "interview_rescheduled")
        case.status = "scheduled"
        case.current_appointment_reference = new_reference
        case.updated_at = stamp
        self._add_event(
            case,
            "appointment_rescheduled",
            "interview_scheduler",
            reason=reason,
            changed_fields=["starts_at", "ends_at", "current_appointment_reference"],
            peer_reference=new_reference,
        )
        return {
            "appointment": self._appointment_dict(replacement),
            "superseded_appointment": {
                "appointment_reference": appointment.appointment_reference,
                "status": appointment.status,
                "superseded_by": appointment.superseded_by,
            },
            "withdrawn_slots": withdrawn,
        }

    @_tool
    def cancel_interview(
        self,
        appointment_reference: str,
        canceler_type: Literal["host", "candidate", "agency"],
        reason: str,
    ) -> dict:
        """Cancel a booked interview, keeping the booking, its canceler and its reason on record.

        The appointment is preserved with status cancelled; the case returns to open so fresh slots can be proposed.
        A booking that has already started is closed out through record_interview_attendance instead.

        Args:
            appointment_reference: The booking to cancel, e.g. APPT-7001.
            canceler_type: Who cancelled: host (the panel), candidate or agency.
            reason: Why the interview was cancelled, recorded on the booking and the event trail.

        Returns:
            dict: `appointment` (status cancelled with its cancellation object and any retained attendance) and
            `case` (status open with current_appointment_reference cleared).
        """
        if not isinstance(appointment_reference, str) or not appointment_reference.strip():
            raise _Refusal(
                "invalid_argument", "appointment_reference must be a non-blank string.", "appointment_reference"
            )
        if canceler_type not in CANCELER_TYPES:
            raise _Refusal(
                "invalid_argument",
                f"canceler_type must be one of: {', '.join(CANCELER_TYPES)}.",
                "canceler_type",
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_argument", "reason must be a non-blank string.", "reason")
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            raise _Refusal(
                "appointment_not_found", f"No appointment {appointment_reference} exists.", "appointment_reference"
            )
        case = self.config.cases.get(appointment.case_reference)
        if case is None:
            raise _Refusal("case_not_found", "The appointment's case no longer exists.", "appointment_reference")
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "appointment_reference")
        if appointment.status == "cancelled":
            raise _Refusal(
                "appointment_already_cancelled",
                f"Appointment {appointment_reference} is already cancelled.",
                "appointment_reference",
            )
        if appointment.status == "superseded":
            raise _Refusal(
                "appointment_superseded",
                f"Appointment {appointment_reference} was replaced by {appointment.superseded_by}.",
                "appointment_reference",
            )
        if appointment.status != "confirmed":
            raise _Refusal(
                "appointment_not_cancellable",
                f"Appointment {appointment_reference} is {appointment.status}; only a confirmed booking can be cancelled.",
                "appointment_reference",
            )
        if _parse_dt(appointment.starts_at, "starts_at") <= self._now():
            raise _Refusal(
                "appointment_already_started",
                f"The interview started at {_local(_parse_dt(appointment.starts_at, 'starts_at'))}; record attendance "
                "instead of cancelling.",
                "appointment_reference",
            )

        stamp = self._stamp()
        appointment.status = "cancelled"
        appointment.cancellation = Cancellation(
            canceler_type=canceler_type, reason=reason, cancelled_at=stamp
        )
        appointment.updated_at = stamp
        if case.current_appointment_reference == appointment_reference:
            case.current_appointment_reference = None
            case.status = "open"
        case.updated_at = stamp
        self._add_event(
            case,
            "appointment_cancelled",
            "panel_coordinator",
            reason=reason,
            changed_fields=["status", "cancellation"],
            peer_reference=appointment_reference,
        )
        return {
            "appointment": self._appointment_dict(appointment),
            "case": {
                "case_reference": case.case_reference,
                "status": case.status,
                "current_appointment_reference": case.current_appointment_reference,
            },
        }

    @_tool
    def correct_interview(
        self,
        appointment_reference: str,
        reason: str,
        starts_at: Optional[DateTimeStr] = None,
        duration_minutes: Optional[int] = None,
        location_type: Optional[Literal["physical", "phone", "video_conference", "custom"]] = None,
        location_detail: Optional[str] = None,
        panel_members: Optional[List[dict]] = None,
    ) -> dict:
        """Fix a mis-keyed time, length, location or panel on the current booking, keeping the prior values in the trail.

        This repairs local keying; a genuine move of the interview time is reschedule_interview. The resulting record
        must still satisfy business hours and panel availability.

        Args:
            appointment_reference: The current booking to correct, e.g. APPT-7001.
            reason: Why the value was wrong and what it should be; stored on the correction entry.
            starts_at: Corrected start instant, ISO 8601 date-time with offset; ends_at is recomputed.
            duration_minutes: Corrected length in minutes, 15 to 240.
            location_type: Corrected location type: physical, phone, video_conference or custom.
            location_detail: Corrected venue address or join URL.
            panel_members: Corrected panel list, each {name, role}; replaces the stored list when supplied.

        Returns:
            dict: `appointment` with its corrected values, the appended `corrections` entry and its status, or a
            refusal when nothing was supplied or the corrected record breaks a scheduling rule.
        """
        if not isinstance(appointment_reference, str) or not appointment_reference.strip():
            raise _Refusal(
                "invalid_argument", "appointment_reference must be a non-blank string.", "appointment_reference"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_argument", "reason must be a non-blank string.", "reason")
        if all(
            value is None
            for value in (starts_at, duration_minutes, location_type, location_detail, panel_members)
        ):
            raise _Refusal("nothing_to_correct", "Supply at least one field to correct.", "starts_at")
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            raise _Refusal(
                "appointment_not_found", f"No appointment {appointment_reference} exists.", "appointment_reference"
            )
        case = self.config.cases.get(appointment.case_reference)
        if case is None:
            raise _Refusal("case_not_found", "The appointment's case no longer exists.", "appointment_reference")
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "appointment_reference")
        if appointment.status != "confirmed" or case.current_appointment_reference != appointment_reference:
            raise _Refusal(
                "appointment_not_current",
                f"Appointment {appointment_reference} is {appointment.status}; only the current confirmed booking can be "
                "corrected.",
                "appointment_reference",
            )
        if appointment.attendance is not None:
            raise _Refusal(
                "attendance_already_recorded",
                "Attendance is already recorded on this appointment; it cannot be corrected.",
                "appointment_reference",
            )
        if _parse_dt(appointment.starts_at, "starts_at") <= self._now():
            raise _Refusal(
                "appointment_already_started",
                f"The interview already started at {_local(_parse_dt(appointment.starts_at, 'starts_at'))}.",
                "appointment_reference",
            )

        previous: Dict[str, str] = {}
        changed: List[str] = []
        new_start = _parse_dt(appointment.starts_at, "starts_at")
        if starts_at is not None:
            new_start = _parse_dt(starts_at, "starts_at")
            if new_start <= self._now():
                raise _Refusal(
                    "slot_in_past",
                    f"Corrected start {_local(new_start)} is not after current_time {self._stamp()}.",
                    "starts_at",
                )
            previous["starts_at"] = appointment.starts_at
            changed.append("starts_at")
        new_length = appointment.duration_minutes
        if duration_minutes is not None:
            if not isinstance(duration_minutes, int) or isinstance(duration_minutes, bool) or not 15 <= duration_minutes <= 240:
                raise _Refusal(
                    "invalid_argument", "duration_minutes must be an integer from 15 to 240.", "duration_minutes"
                )
            new_length = duration_minutes
            previous["duration_minutes"] = str(appointment.duration_minutes)
            changed.append("duration_minutes")
        new_end = new_start + timedelta(minutes=new_length)
        if starts_at is not None or duration_minutes is not None:
            previous.setdefault("ends_at", appointment.ends_at)
            changed.append("ends_at")
        new_location_type = appointment.location_type
        if location_type is not None:
            if location_type not in LOCATION_TYPES:
                raise _Refusal(
                    "invalid_argument",
                    f"location_type must be one of: {', '.join(LOCATION_TYPES)}.",
                    "location_type",
                )
            new_location_type = location_type
            previous["location_type"] = appointment.location_type
            changed.append("location_type")
        new_detail = appointment.location_detail
        if location_detail is not None:
            if not isinstance(location_detail, str) or not location_detail.strip():
                raise _Refusal(
                    "invalid_argument", "location_detail must be a non-blank string.", "location_detail"
                )
            new_detail = location_detail
            previous["location_detail"] = appointment.location_detail
            changed.append("location_detail")
        members = list(appointment.panel_members)
        if panel_members is not None:
            members = self._parse_members(panel_members)
            previous["panel_members"] = ", ".join(m.name for m in appointment.panel_members)
            changed.append("panel_members")

        self._check_business_hours(new_start, new_end, "starts_at")
        self._check_booking_conflicts(
            case.application_reference, members, new_start, new_end, exclude=appointment_reference, field="starts_at"
        )

        stamp = self._stamp()
        appointment.starts_at = _iso(new_start)
        appointment.ends_at = _iso(new_end)
        appointment.duration_minutes = new_length
        appointment.location_type = new_location_type
        appointment.location_detail = new_detail
        appointment.panel_members = list(members)
        appointment.corrections.append(
            Correction(
                corrected_at=stamp,
                reason=reason,
                changed_fields=changed,
                previous_values=previous,
            )
        )
        appointment.updated_at = stamp
        case.updated_at = stamp
        self._add_event(
            case,
            "appointment_corrected",
            "panel_coordinator",
            reason=reason,
            changed_fields=changed,
            peer_reference=appointment_reference,
        )
        return {"appointment": self._appointment_dict(appointment)}

    @_tool
    def record_interview_attendance(
        self,
        appointment_reference: str,
        attendance_code: Literal["attended", "no_show_candidate", "no_show_panel", "not_held"],
        note: Optional[str] = None,
    ) -> dict:
        """Record what actually happened at the interview so the panel decision rests on observed evidence.

        Attendance cannot precede the booking's start, and each appointment takes exactly one record. attended and the
        two no-show codes move the case to awaiting_decision; not_held returns it to open for fresh slots.

        Args:
            appointment_reference: The booking the attendance refers to, e.g. APPT-7001.
            attendance_code: attended, no_show_candidate, no_show_panel or not_held.
            note: Short factual note on what happened; omit when there is nothing to add.

        Returns:
            dict: `appointment` (status completed, no_show or not_held with its attendance object) and `case` (status
            awaiting_decision, or open with the booking cleared after a not_held record).
        """
        if not isinstance(appointment_reference, str) or not appointment_reference.strip():
            raise _Refusal(
                "invalid_argument", "appointment_reference must be a non-blank string.", "appointment_reference"
            )
        if attendance_code not in ATTENDANCE_CODES:
            raise _Refusal(
                "invalid_argument",
                f"attendance_code must be one of: {', '.join(ATTENDANCE_CODES)}.",
                "attendance_code",
            )
        if note is not None and not isinstance(note, str):
            raise _Refusal("invalid_argument", "note must be a string when supplied.", "note")
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            raise _Refusal(
                "appointment_not_found", f"No appointment {appointment_reference} exists.", "appointment_reference"
            )
        case = self.config.cases.get(appointment.case_reference)
        if case is None:
            raise _Refusal("case_not_found", "The appointment's case no longer exists.", "appointment_reference")
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "appointment_reference")
        if appointment.status == "cancelled":
            raise _Refusal(
                "appointment_cancelled",
                f"Appointment {appointment_reference} is cancelled; attendance cannot be recorded.",
                "appointment_reference",
            )
        if appointment.status == "superseded":
            raise _Refusal(
                "appointment_superseded",
                f"Appointment {appointment_reference} was replaced by {appointment.superseded_by}.",
                "appointment_reference",
            )
        if appointment.status != "confirmed":
            raise _Refusal(
                "attendance_already_recorded",
                f"Attendance ({appointment.attendance.attendance_code if appointment.attendance else appointment.status}) "
                "is already recorded on this appointment.",
                "appointment_reference",
            )
        if appointment.attendance is not None:
            raise _Refusal(
                "attendance_already_recorded",
                f"Attendance ({appointment.attendance.attendance_code}) is already recorded on this appointment.",
                "appointment_reference",
            )
        start = _parse_dt(appointment.starts_at, "starts_at")
        if start > self._now():
            raise _Refusal(
                "attendance_before_start",
                f"Attendance cannot be recorded before the interview starts at {_local(start)}.",
                "appointment_reference",
            )

        stamp = self._stamp()
        appointment.attendance = Attendance(
            attendance_code=attendance_code,
            note=note,
            recorded_at=stamp,
            recorded_by="panel_coordinator",
        )
        appointment.status = {
            "attended": "completed",
            "no_show_candidate": "no_show",
            "no_show_panel": "no_show",
            "not_held": "not_held",
        }[attendance_code]
        appointment.updated_at = stamp
        if attendance_code == "not_held":
            if case.current_appointment_reference == appointment_reference:
                case.current_appointment_reference = None
            case.status = "open"
        else:
            case.status = "awaiting_decision"
        case.updated_at = stamp
        self._add_event(
            case,
            "attendance_recorded",
            "panel_coordinator",
            reason=note,
            changed_fields=["attendance", "status"],
            peer_reference=appointment_reference,
        )
        return {
            "appointment": self._appointment_dict(appointment),
            "case": {
                "case_reference": case.case_reference,
                "status": case.status,
                "current_appointment_reference": case.current_appointment_reference,
            },
        }

    # ------------------------------------------------------- decision tools
    def _validate_reason(
        self,
        decision_code: str,
        reason_code: str,
        attendance: Optional[Attendance],
    ) -> None:
        if decision_code not in DECISION_CODES:
            raise _Refusal(
                "invalid_argument",
                f"decision_code must be one of: {', '.join(DECISION_CODES)}.",
                "decision_code",
            )
        if reason_code not in REASON_RULES:
            raise _Refusal(
                "invalid_argument",
                f"reason_code must be one of: {', '.join(REASON_RULES)}.",
                "reason_code",
            )
        rule = REASON_RULES[reason_code]
        if rule["decision_code"] != decision_code:
            raise _Refusal(
                "reason_code_mismatch",
                f"reason_code {reason_code} is bound to decision_code {rule['decision_code']}, not {decision_code}.",
                "reason_code",
            )
        if attendance is None:
            raise _Refusal(
                "attendance_missing",
                "Attendance must be recorded on the appointment before a decision.",
                "appointment_reference",
            )
        if attendance.attendance_code == "not_held":
            raise _Refusal(
                "attendance_not_decisive",
                "A not_held interview yields no decision; propose fresh slots instead.",
                "attendance_code",
            )
        if attendance.attendance_code != rule["attendance_code"]:
            raise _Refusal(
                "reason_code_mismatch",
                f"reason_code {reason_code} requires attendance {rule['attendance_code']}, but "
                f"{attendance.attendance_code} is recorded.",
                "reason_code",
            )

    def _decision_instant(self, raw: Optional[str], ends_at: str, field: str = "decided_at") -> datetime:
        now = self._now()
        if raw is None:
            return now
        decided = _parse_dt(raw, field, naive_tz=BOISE)
        interview_end = _parse_dt(ends_at, "ends_at")
        if decided < interview_end:
            raise _Refusal(
                "decided_at_before_interview",
                f"{field} {_iso(decided)} is earlier than the interview end {_iso(interview_end)}.",
                field,
            )
        if decided > now:
            raise _Refusal(
                "decided_at_in_future",
                f"{field} {_iso(decided)} is later than current_time {self._stamp()}.",
                field,
            )
        return decided

    @_tool
    def record_panel_decision(
        self,
        application_reference: str,
        appointment_reference: str,
        decision_code: Literal["advance_to_offer", "decline"],
        reason_code: Literal[
            "strong_match",
            "insufficient_line_cook_experience",
            "food_handler_certification_missing",
            "availability_mismatch",
            "failed_practical",
            "communication_concerns",
            "candidate_no_show",
            "panel_no_show",
        ],
        decision_note: str,
        decided_at: Optional[DateTimeStr] = None,
        panel_members: Optional[List[dict]] = None,
    ) -> dict:
        """Record the panel's advance_to_offer or decline outcome so the recruiter can act on it by application.

        The interview must have ended and carry a decisive attendance record; reason_code must be the one bound to that
        decision and attendance. A second outcome is refused in favour of supersede_panel_decision. Offer terms are
        never set here: advance_to_offer only recommends that the recruiter proceed.

        Args:
            application_reference: Application the decision answers, e.g. APP-3107; the key the decision is read by.
            appointment_reference: The completed interview this decision follows, e.g. APPT-7001.
            decision_code: advance_to_offer or decline.
            reason_code: strong_match, insufficient_line_cook_experience, food_handler_certification_missing,
                availability_mismatch, failed_practical, communication_concerns, candidate_no_show or panel_no_show.
            decision_note: The panel's basis, e.g. that the evening shift is the only schedule available.
            decided_at: When the panel decided, ISO 8601 date-time with offset; must fall between the appointment's
                ends_at and current_time, and defaults to current_time.
            panel_members: Panelists whose decision this is, each {name, role}; keeps the appointment panel when omitted.

        Returns:
            dict: `decision` (decision_reference, decision_code, reason_code, decided_at, decided_on_local and the
            shortlist/requisition/appointment references) and `case` with status decision_recorded.
        """
        if not isinstance(application_reference, str) or not application_reference.strip():
            raise _Refusal(
                "invalid_argument", "application_reference must be a non-blank string.", "application_reference"
            )
        if not isinstance(appointment_reference, str) or not appointment_reference.strip():
            raise _Refusal(
                "invalid_argument", "appointment_reference must be a non-blank string.", "appointment_reference"
            )
        if not isinstance(decision_note, str) or not decision_note.strip():
            raise _Refusal("invalid_argument", "decision_note must be a non-blank string.", "decision_note")
        case = self._case_for_application(application_reference)
        if case is None:
            raise _Refusal(
                "case_not_found",
                f"No interview case exists for application {application_reference}.",
                "application_reference",
            )
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "application_reference")
        if case.withdrawal_notice is not None:
            raise _Refusal(
                "application_withdrawn",
                f"Application {application_reference} carries a {case.withdrawal_notice.notice_type} notice "
                f"({case.withdrawal_notice.peer_reference}); no decision is recorded.",
                "application_reference",
            )
        if case.decision_reference:
            raise _Refusal(
                "decision_already_recorded",
                f"A current decision ({case.decision_reference}) already exists for this application; use "
                "supersede_panel_decision.",
                "application_reference",
            )
        appointment = self.config.appointments.get(appointment_reference)
        if appointment is None:
            raise _Refusal(
                "appointment_not_found", f"No appointment {appointment_reference} exists.", "appointment_reference"
            )
        if appointment.case_reference != case.case_reference:
            raise _Refusal(
                "appointment_not_found",
                f"Appointment {appointment_reference} belongs to case {appointment.case_reference}, not "
                f"{case.case_reference}.",
                "appointment_reference",
            )
        if appointment.status in ("cancelled", "superseded"):
            raise _Refusal(
                "appointment_not_decisive",
                f"Appointment {appointment_reference} is {appointment.status}; no decision can follow it.",
                "appointment_reference",
            )
        end = _parse_dt(appointment.ends_at, "ends_at")
        if end > self._now():
            raise _Refusal(
                "appointment_not_ended",
                f"The interview ends at {_local(end)}, after current_time {self._stamp()}.",
                "appointment_reference",
            )
        self._validate_reason(decision_code, reason_code, appointment.attendance)
        decided = self._decision_instant(decided_at, appointment.ends_at)
        members = list(appointment.panel_members) if panel_members is None else self._parse_members(panel_members)
        handoff = self.config.handoffs.get(case.shortlist_reference)

        stamp = self._stamp()
        reference = self._next_id(self.config.decisions, "DEC-", 3001, "decision_seq")
        decision = PanelDecision(
            decision_reference=reference,
            application_reference=case.application_reference,
            case_reference=case.case_reference,
            shortlist_reference=case.shortlist_reference,
            requisition_reference=case.requisition_reference,
            appointment_reference=appointment_reference,
            decision_code=decision_code,
            reason_code=reason_code,
            decision_note=decision_note,
            decided_at=_iso(decided),
            panel_members=list(members),
            recorded_at=stamp,
            status="current",
        )
        self.config.decisions[reference] = decision
        case.decision_reference = reference
        case.status = "decision_recorded"
        case.updated_at = stamp
        if handoff is not None:
            handoff.case_status = "active"
        self._add_event(
            case,
            "decision_recorded",
            "panel_coordinator",
            changed_fields=["decision_reference", "status"],
            peer_reference=reference,
        )
        return {
            "decision": self._decision_dict(decision),
            "case": {
                "case_reference": case.case_reference,
                "status": case.status,
                "decision_reference": case.decision_reference,
            },
        }

    @_tool
    def supersede_panel_decision(
        self,
        decision_reference: str,
        decision_code: Literal["advance_to_offer", "decline"],
        reason_code: Literal[
            "strong_match",
            "insufficient_line_cook_experience",
            "food_handler_certification_missing",
            "availability_mismatch",
            "failed_practical",
            "communication_concerns",
            "candidate_no_show",
            "panel_no_show",
        ],
        decision_note: str,
        supersede_reason: Literal[
            "panel_member_correction",
            "decision_code_corrected",
            "note_corrected",
            "wrong_appointment_referenced",
        ],
        decided_at: Optional[DateTimeStr] = None,
        panel_members: Optional[List[dict]] = None,
    ) -> dict:
        """Replace the current panel decision with a corrected one, keeping the earlier decision readable.

        The replaced decision is retained with status superseded and a forward link, and the reason for the change is
        stored on both records. The corrected reason must still match the decision code and the recorded attendance.

        Args:
            decision_reference: The current decision being replaced, e.g. DEC-3001.
            decision_code: Corrected outcome: advance_to_offer or decline.
            reason_code: Corrected reason code, bound to decision_code and to the recorded attendance.
            decision_note: The panel's corrected basis for the outcome.
            supersede_reason: panel_member_correction, decision_code_corrected, note_corrected or
                wrong_appointment_referenced.
            decided_at: When the replacement was decided, ISO 8601 date-time with offset; defaults to current_time and
                must not precede the interview end.
            panel_members: Panelists whose replacement decision this is, each {name, role}; keeps the earlier panel
                when omitted.

        Returns:
            dict: `decision` (the new current decision with supersedes_decision_reference) and `superseded_decision`
            (the earlier reference with status superseded and superseded_by).
        """
        if not isinstance(decision_reference, str) or not decision_reference.strip():
            raise _Refusal(
                "invalid_argument", "decision_reference must be a non-blank string.", "decision_reference"
            )
        if supersede_reason not in SUPERSEDE_REASONS:
            raise _Refusal(
                "invalid_argument",
                f"supersede_reason must be one of: {', '.join(SUPERSEDE_REASONS)}.",
                "supersede_reason",
            )
        if not isinstance(decision_note, str) or not decision_note.strip():
            raise _Refusal("invalid_argument", "decision_note must be a non-blank string.", "decision_note")
        old = self.config.decisions.get(decision_reference)
        if old is None:
            raise _Refusal(
                "decision_not_found", f"No decision {decision_reference} exists.", "decision_reference"
            )
        if old.status != "current":
            raise _Refusal(
                "decision_not_current",
                f"Decision {decision_reference} is {old.status}; only the current decision can be superseded.",
                "decision_reference",
            )
        case = self.config.cases.get(old.case_reference)
        if case is None:
            raise _Refusal("case_not_found", "The decision's case no longer exists.", "decision_reference")
        if case.status == "closed":
            raise _Refusal("case_closed", f"Case {case.case_reference} is closed.", "decision_reference")
        if case.decision_reference != decision_reference:
            raise _Refusal(
                "decision_not_current",
                f"Decision {decision_reference} is no longer the case's current decision.",
                "decision_reference",
            )
        appointment = self.config.appointments.get(old.appointment_reference)
        if appointment is None:
            raise _Refusal(
                "appointment_not_found",
                f"Appointment {old.appointment_reference} for this decision no longer exists.",
                "decision_reference",
            )
        self._validate_reason(decision_code, reason_code, appointment.attendance)
        decided = self._decision_instant(decided_at, appointment.ends_at)
        members = list(old.panel_members) if panel_members is None else self._parse_members(panel_members)

        stamp = self._stamp()
        reference = self._next_id(self.config.decisions, "DEC-", 3001, "decision_seq")
        replacement = PanelDecision(
            decision_reference=reference,
            application_reference=old.application_reference,
            case_reference=old.case_reference,
            shortlist_reference=old.shortlist_reference,
            requisition_reference=old.requisition_reference,
            appointment_reference=old.appointment_reference,
            decision_code=decision_code,
            reason_code=reason_code,
            decision_note=decision_note,
            decided_at=_iso(decided),
            panel_members=list(members),
            recorded_at=stamp,
            status="current",
            supersedes_decision_reference=decision_reference,
            supersede_reason=supersede_reason,
        )
        old.status = "superseded"
        old.superseded_by = reference
        old.supersede_reason = supersede_reason
        self.config.decisions[reference] = replacement
        case.decision_reference = reference
        case.status = "decision_recorded"
        case.updated_at = stamp
        self._add_event(
            case,
            "decision_superseded",
            "panel_coordinator",
            reason=supersede_reason,
            changed_fields=["decision_reference"],
            peer_reference=reference,
        )
        return {
            "decision": self._decision_dict(replacement),
            "superseded_decision": {
                "decision_reference": old.decision_reference,
                "status": old.status,
                "superseded_by": old.superseded_by,
                "supersede_reason": old.supersede_reason,
            },
        }

    @_tool
    def record_application_withdrawal(
        self,
        application_reference: str,
        notice_type: Literal["withdrawn", "returned_for_rescreen"],
        notified_at: DateTimeStr,
        reason: str,
        peer_reference: str,
    ) -> dict:
        """Record the peer notice that the application was withdrawn or returned for re-screening.

        The case closes with no new decision: proposals are withdrawn, a not-yet-started booking is cancelled as the
        candidate's, and the handoff is closed. A decision already recorded stays current and readable as the panel's
        historical record. The application then permanently refuses a new handoff when the notice was a withdrawal.

        Args:
            application_reference: Application the notice concerns, e.g. APP-3107.
            notice_type: withdrawn (candidate withdrew) or returned_for_rescreen (recruiter returns the case).
            notified_at: When the notice was issued, ISO 8601 date-time with offset; not after current_time.
            reason: The notice's stated reason, e.g. availability changed to day shifts only.
            peer_reference: The peer notice identifier, e.g. an OpeningBoard withdrawal reference.

        Returns:
            dict: `case` (status closed with its close_reason_code and withdrawal_notice), `cancelled_appointment`
            (the booking cancelled by the notice, or null) and `withdrawn_slots`.
        """
        if not isinstance(application_reference, str) or not application_reference.strip():
            raise _Refusal(
                "invalid_argument", "application_reference must be a non-blank string.", "application_reference"
            )
        if notice_type not in NOTICE_TYPES:
            raise _Refusal(
                "invalid_argument",
                f"notice_type must be one of: {', '.join(NOTICE_TYPES)}.",
                "notice_type",
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_argument", "reason must be a non-blank string.", "reason")
        if not isinstance(peer_reference, str) or not peer_reference.strip():
            raise _Refusal(
                "invalid_argument", "peer_reference must be a non-blank string.", "peer_reference"
            )
        notified = _parse_dt(notified_at, "notified_at", naive_tz=BOISE)
        if notified > self._now():
            raise _Refusal(
                "notice_in_future",
                f"notified_at {_iso(notified)} is later than current_time {self._stamp()}.",
                "notified_at",
            )
        case = self._case_for_application(application_reference)
        if case is None:
            raise _Refusal(
                "case_not_found",
                f"No interview case exists for application {application_reference}.",
                "application_reference",
            )
        if case.status == "closed":
            raise _Refusal(
                "case_already_closed",
                f"Case {case.case_reference} is already closed ({case.close_reason_code}).",
                "application_reference",
            )
        if case.withdrawal_notice is not None:
            raise _Refusal(
                "case_already_closed",
                f"Case {case.case_reference} already carries notice {case.withdrawal_notice.peer_reference}.",
                "application_reference",
            )

        stamp = self._stamp()
        notice = WithdrawalNotice(
            notice_type=notice_type, notified_at=_iso(notified), reason=reason, peer_reference=peer_reference
        )
        case.withdrawal_notice = notice
        withdrawn_slots = self._withdraw_proposed_slots(case, "application_withdrawn")
        cancelled: Optional[dict] = None
        appointment = self._live_appointment(case)
        if appointment is not None and _parse_dt(appointment.starts_at, "starts_at") > self._now():
            appointment.status = "cancelled"
            appointment.cancellation = Cancellation(
                canceler_type="candidate", reason=reason, cancelled_at=stamp
            )
            appointment.updated_at = stamp
            cancelled = {
                "appointment_reference": appointment.appointment_reference,
                "status": appointment.status,
                "cancellation": appointment.cancellation.model_dump(),
            }
            case.current_appointment_reference = None
        case.status = "closed"
        case.closed_at = stamp
        case.close_reason_code = (
            "application_withdrawn" if notice_type == "withdrawn" else "returned_for_rescreen"
        )
        case.updated_at = stamp
        handoff = self.config.handoffs.get(case.shortlist_reference)
        if handoff is not None:
            handoff.case_status = "closed"
        self._add_event(
            case,
            "withdrawal_recorded",
            "candidate_notice",
            reason=reason,
            changed_fields=["withdrawal_notice"],
            peer_reference=peer_reference,
        )
        self._add_event(
            case,
            "case_closed",
            "candidate_notice",
            reason=reason,
            changed_fields=["status", "closed_at", "close_reason_code"],
            peer_reference=peer_reference,
        )
        return {
            "case": self._case_dict(case),
            "cancelled_appointment": cancelled,
            "withdrawn_slots": withdrawn_slots,
        }

    @_tool
    def void_shortlist_handoff(self, shortlist_reference: str, reason: str) -> dict:
        """Retire a handoff keyed to the wrong shortlist or application reference, keeping every effect on record.

        The handoff becomes voided and its case closes as handoff_voided: proposals are withdrawn, a live booking is
        cancelled as the agency's and a current decision is marked withdrawn. A correctly keyed handoff for the
        application is then accepted.

        Args:
            shortlist_reference: The handoff to void, e.g. SHORT-118.
            reason: What was mis-keyed and which reference should have been used; stored on the handoff and the trail.

        Returns:
            dict: `handoff` (case_status voided with void_reason and voided_at), `case` (closed, close_reason_code
            handoff_voided), `withdrawn_decision`, `cancelled_appointment` and `withdrawn_slots`.
        """
        if not isinstance(shortlist_reference, str) or not shortlist_reference.strip():
            raise _Refusal(
                "invalid_argument", "shortlist_reference must be a non-blank string.", "shortlist_reference"
            )
        if not isinstance(reason, str) or not reason.strip():
            raise _Refusal("invalid_argument", "reason must be a non-blank string.", "reason")
        handoff = self.config.handoffs.get(shortlist_reference)
        if handoff is None:
            raise _Refusal(
                "handoff_not_found",
                f"No handoff {shortlist_reference} exists.",
                "shortlist_reference",
            )
        if handoff.case_status == "voided":
            raise _Refusal(
                "handoff_already_voided",
                f"Handoff {shortlist_reference} was already voided at {handoff.voided_at}.",
                "shortlist_reference",
            )
        case = next(
            (c for c in self.config.cases.values() if c.shortlist_reference == shortlist_reference), None
        )
        stamp = self._stamp()
        handoff.case_status = "voided"
        handoff.void_reason = reason
        handoff.voided_at = stamp
        if case is None:
            return {
                "handoff": self._handoff_dict(handoff),
                "case": None,
                "withdrawn_decision": None,
                "cancelled_appointment": None,
                "withdrawn_slots": [],
            }
        withdrawn_slots = self._withdraw_proposed_slots(case, "handoff_voided")
        cancelled: Optional[dict] = None
        for appointment in self.config.appointments.values():
            if appointment.case_reference != case.case_reference or appointment.status != "confirmed":
                continue
            appointment.status = "cancelled"
            appointment.cancellation = Cancellation(
                canceler_type="agency", reason=reason, cancelled_at=stamp
            )
            appointment.updated_at = stamp
            cancelled = {
                "appointment_reference": appointment.appointment_reference,
                "status": appointment.status,
                "cancellation": appointment.cancellation.model_dump(),
            }
        withdrawn_decision: Optional[dict] = None
        if case.decision_reference:
            decision = self.config.decisions.get(case.decision_reference)
            if decision is not None and decision.status == "current":
                decision.status = "withdrawn"
                decision.withdrawal_reason = "handoff_voided"
                withdrawn_decision = {
                    "decision_reference": decision.decision_reference,
                    "status": decision.status,
                    "withdrawal_reason": decision.withdrawal_reason,
                }
        case.current_appointment_reference = None
        case.status = "closed"
        case.closed_at = stamp
        case.close_reason_code = "handoff_voided"
        case.updated_at = stamp
        self._add_event(
            case,
            "handoff_voided",
            "agency_recruiter",
            reason=reason,
            changed_fields=["case_status", "void_reason"],
            peer_reference=shortlist_reference,
        )
        self._add_event(
            case,
            "case_closed",
            "agency_recruiter",
            reason=reason,
            changed_fields=["status", "closed_at", "close_reason_code"],
            peer_reference=shortlist_reference,
        )
        return {
            "handoff": self._handoff_dict(handoff),
            "case": self._case_dict(case),
            "withdrawn_decision": withdrawn_decision,
            "cancelled_appointment": cancelled,
            "withdrawn_slots": withdrawn_slots,
        }

    # ---------------------------------------------------------- readback tools
    def _next_actions(self, case: InterviewCase) -> List[str]:
        if case.status == "closed":
            return []
        actions: List[str] = []
        now = self._now()
        appointment = self._live_appointment(case)
        if appointment is None:
            if case.decision_reference:
                actions.append("supersede_panel_decision")
            else:
                actions.append("request_interview")
        else:
            start = _parse_dt(appointment.starts_at, "starts_at")
            if start > now:
                if appointment.attendance is None:
                    actions.extend(["correct_interview", "reschedule_interview", "cancel_interview"])
            else:
                if appointment.attendance is None:
                    actions.append("record_interview_attendance")
                elif appointment.attendance.attendance_code != "not_held":
                    if case.decision_reference:
                        actions.append("supersede_panel_decision")
                    else:
                        actions.append("record_panel_decision")
        actions.append("record_application_withdrawal")
        return actions

    @_tool
    def get_interview(
        self,
        application_reference: Optional[str] = None,
        shortlist_reference: Optional[str] = None,
        case_reference: Optional[str] = None,
        appointment_reference: Optional[str] = None,
    ) -> dict:
        """Read one case in full — handoff, proposals, appointment chain, attendance, decision and next actions.

        Args:
            application_reference: Application to read, e.g. APP-3107.
            shortlist_reference: Shortlist reference whose case should be read, e.g. SHORT-118.
            case_reference: Local case identifier, e.g. CASE-2001.
            appointment_reference: Appointment reference whose case should be read, e.g. APPT-7001.

        Returns:
            dict: `case`, `handoff`, `slots` (with slot_status rendered expired once a proposal's start passes),
            `appointments` newest first with corrections and attendance, `decision`, `superseded_decisions` and
            `next_permitted_actions`. Supply exactly one identifier.
        """
        supplied = [
            value
            for value in (application_reference, shortlist_reference, case_reference, appointment_reference)
            if value is not None
        ]
        if len(supplied) != 1:
            raise _Refusal(
                "invalid_filter",
                "Supply exactly one of application_reference, shortlist_reference, case_reference or "
                "appointment_reference.",
                "application_reference",
            )
        if not isinstance(supplied[0], str):
            raise _Refusal("invalid_argument", "Reference identifiers must be strings.", "application_reference")
        if appointment_reference is not None:
            appointment = self.config.appointments.get(appointment_reference)
            case = self.config.cases.get(appointment.case_reference) if appointment else None
            field = "appointment_reference"
        elif case_reference is not None:
            case = self.config.cases.get(case_reference)
            field = "case_reference"
        elif shortlist_reference is not None:
            case = next(
                (c for c in self.config.cases.values() if c.shortlist_reference == shortlist_reference), None
            )
            field = "shortlist_reference"
        else:
            case = self._case_for_application(application_reference)  # type: ignore[arg-type]
            field = "application_reference"
        if case is None:
            raise _Refusal("unknown_reference", "No interview case matches the supplied reference.", field)

        handoff = self.config.handoffs.get(case.shortlist_reference)
        slots = [
            self._slot_dict(slot)
            for slot in sorted(
                (s for s in self.config.slots.values() if s.case_reference == case.case_reference),
                key=lambda s: (s.starts_at, s.slot_reference),
            )
        ]
        appointments = [
            self._appointment_dict(a)
            for a in sorted(
                (a for a in self.config.appointments.values() if a.case_reference == case.case_reference),
                key=lambda a: (a.starts_at, a.appointment_reference),
                reverse=True,
            )
        ]
        current_decision = (
            self._decision_dict(self.config.decisions[case.decision_reference])
            if case.decision_reference and case.decision_reference in self.config.decisions
            else None
        )
        superseded = [
            self._decision_dict(d)
            for d in sorted(
                (
                    d
                    for d in self.config.decisions.values()
                    if d.case_reference == case.case_reference and d.status != "current"
                ),
                key=lambda d: (d.recorded_at, d.decision_reference),
            )
        ]
        return {
            "case": self._case_dict(case),
            "handoff": self._handoff_dict(handoff) if handoff else None,
            "slots": slots,
            "appointments": appointments,
            "decision": current_decision,
            "superseded_decisions": superseded,
            "next_permitted_actions": self._next_actions(case),
        }

    @_tool
    def get_panel_decision(
        self,
        application_reference: Optional[str] = None,
        decision_reference: Optional[str] = None,
        include_history: Optional[bool] = None,
    ) -> dict:
        """Return the panel's decision to the recruiter by application reference, with its downstream references.

        Args:
            application_reference: Application whose decision should be returned, e.g. APP-3107.
            decision_reference: Alternative key: a specific decision reference, e.g. DEC-3001.
            include_history: When true, also return superseded and withdrawn predecessors in the chain; defaults false.

        Returns:
            dict: `application_reference`, `case_reference`, `case_status`, `decision` (current decision with its
            shortlist, requisition and appointment references, decision_code, reason_code, decided_at and
            decided_on_local) and `history`. `decision` is null while the panel has not decided.
        """
        if (application_reference is None) == (decision_reference is None):
            raise _Refusal(
                "invalid_filter",
                "Supply exactly one of application_reference or decision_reference.",
                "application_reference" if application_reference is None else "decision_reference",
            )
        if include_history is not None and not isinstance(include_history, bool):
            raise _Refusal(
                "invalid_argument", "include_history must be a boolean.", "include_history"
            )
        if decision_reference is not None:
            if not isinstance(decision_reference, str):
                raise _Refusal("invalid_argument", "decision_reference must be a string.", "decision_reference")
            anchor = self.config.decisions.get(decision_reference)
            if anchor is None:
                raise _Refusal(
                    "unknown_decision", f"No decision {decision_reference} exists.", "decision_reference"
                )
            application = anchor.application_reference
        else:
            if not isinstance(application_reference, str):
                raise _Refusal(
                    "invalid_argument", "application_reference must be a string.", "application_reference"
                )
            application = application_reference
            anchor = None
        case = self._case_for_application(application)
        if case is None and anchor is not None:
            case = self.config.cases.get(anchor.case_reference)
        if case is None:
            raise _Refusal(
                "unknown_application",
                f"No case exists for application {application}.",
                "application_reference",
            )
        current: Optional[PanelDecision] = None
        if case.decision_reference:
            current = self.config.decisions.get(case.decision_reference)
        if anchor is not None and (current is None or current.decision_reference != anchor.decision_reference):
            current = anchor
        history: List[dict] = []
        if include_history:
            history = [
                self._decision_dict(d)
                for d in sorted(
                    (
                        d
                        for d in self.config.decisions.values()
                        if d.application_reference == application
                        and (current is None or d.decision_reference != current.decision_reference)
                    ),
                    key=lambda d: (d.recorded_at, d.decision_reference),
                )
            ]
        return {
            "application_reference": application,
            "case_reference": case.case_reference,
            "case_status": case.status,
            "decision": self._decision_dict(current) if current else None,
            "history": history,
        }

    @_tool
    def list_interviews(
        self,
        application_reference: Optional[str] = None,
        shortlist_reference: Optional[str] = None,
        case_status: Optional[
            Literal["open", "scheduled", "awaiting_decision", "decision_recorded", "closed"]
        ] = None,
        attendance_code: Optional[
            Literal["attended", "no_show_candidate", "no_show_panel", "not_held"]
        ] = None,
        decision_code: Optional[Literal["advance_to_offer", "decline"]] = None,
        interview_stage_code: Optional[
            Literal["practical_assessment", "panel_interview", "follow_up"]
        ] = None,
        from_date: Optional[DateTimeStr] = None,
        to_date: Optional[DateTimeStr] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List interview cases newest first so the coordinator can find what needs a slot, attendance or decision.

        Args:
            application_reference: Restrict to this application.
            shortlist_reference: Restrict to this shortlist reference.
            case_status: open, scheduled, awaiting_decision, decision_recorded or closed.
            attendance_code: Restrict to cases whose current or latest appointment carries this attendance code.
            decision_code: Restrict to cases whose current decision is advance_to_offer or decline.
            interview_stage_code: Restrict to cases with an appointment in this stage.
            from_date: Earliest appointment start (or case opened_at) to include, ISO 8601 date-time.
            to_date: Latest appointment start (or case opened_at) to include, ISO 8601 date-time.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1 to 100; defaults to 20.

        Returns:
            dict: `collection` of case rows with their current appointment start, local start, stage, attendance_code,
            decision_code and decision_reference, plus `pagination`. An empty match returns an empty collection.
        """
        for name, value, allowed in (
            ("case_status", case_status, CASE_STATUSES),
            ("attendance_code", attendance_code, ATTENDANCE_CODES),
            ("decision_code", decision_code, DECISION_CODES),
            ("interview_stage_code", interview_stage_code, STAGE_CODES),
        ):
            if value is not None and value not in allowed:
                raise _Refusal(
                    "invalid_filter",
                    f"{name} must be one of: {', '.join(allowed)}.",
                    name,
                )
        for name, value in (
            ("application_reference", application_reference),
            ("shortlist_reference", shortlist_reference),
        ):
            if value is not None and not isinstance(value, str):
                raise _Refusal("invalid_argument", f"{name} must be a string.", name)
        lower = _parse_dt(from_date, "from", naive_tz=BOISE) if from_date is not None else None
        upper = _parse_dt(to_date, "to", naive_tz=BOISE) if to_date is not None else None
        rows: List[dict] = []
        for case in self.config.cases.values():
            if application_reference is not None and case.application_reference != application_reference:
                continue
            if shortlist_reference is not None and case.shortlist_reference != shortlist_reference:
                continue
            if case_status is not None and case.status != case_status:
                continue
            appointment = self._live_appointment(case)
            if appointment is None:
                latest = [
                    a
                    for a in self.config.appointments.values()
                    if a.case_reference == case.case_reference
                ]
                latest.sort(key=lambda a: (a.starts_at, a.appointment_reference))
                appointment = latest[-1] if latest else None
            decision = (
                self.config.decisions.get(case.decision_reference) if case.decision_reference else None
            )
            if decision_code is not None and (decision is None or decision.decision_code != decision_code):
                continue
            if attendance_code is not None:
                if appointment is None or appointment.attendance is None:
                    continue
                if appointment.attendance.attendance_code != attendance_code:
                    continue
            if interview_stage_code is not None:
                stages = {
                    a.interview_stage_code
                    for a in self.config.appointments.values()
                    if a.case_reference == case.case_reference
                }
                if interview_stage_code not in stages:
                    continue
            anchor = (
                _parse_dt(appointment.starts_at, "starts_at") if appointment else _parse_dt(case.opened_at, "opened_at")
            )
            if lower is not None and anchor < lower:
                continue
            if upper is not None and anchor > upper:
                continue
            rows.append(
                {
                    "case_reference": case.case_reference,
                    "application_reference": case.application_reference,
                    "shortlist_reference": case.shortlist_reference,
                    "requisition_reference": case.requisition_reference,
                    "case_status": case.status,
                    "current_appointment_reference": case.current_appointment_reference,
                    "appointment_reference": appointment.appointment_reference if appointment else None,
                    "appointment_starts_at": appointment.starts_at if appointment else None,
                    "local_starts_at": _local(anchor),
                    "interview_stage_code": appointment.interview_stage_code if appointment else None,
                    "attendance_code": (
                        appointment.attendance.attendance_code
                        if appointment and appointment.attendance
                        else None
                    ),
                    "decision_code": decision.decision_code if decision else None,
                    "decision_reference": case.decision_reference,
                    "opened_at": case.opened_at,
                }
            )
        rows.sort(key=lambda row: (row["opened_at"], row["case_reference"]), reverse=True)
        return self._paginate(rows, 1 if page is None else page, 20 if per_page is None else per_page)

    @_tool
    def list_interview_events(
        self,
        case_reference: Optional[str] = None,
        application_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        from_date: Optional[DateTimeStr] = None,
        to_date: Optional[DateTimeStr] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Read the append-only trail for a case or application, oldest first, with local times derived.

        Args:
            case_reference: Case whose trail should be read, e.g. CASE-2001.
            application_reference: Application whose trail should be read, e.g. APP-3107.
            event_type: Restrict to one event type, e.g. decision_superseded or appointment_cancelled.
            from_date: Earliest event time to include, ISO 8601 date-time.
            to_date: Latest event time to include, ISO 8601 date-time.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1 to 100; defaults to 20.

        Returns:
            dict: `collection` of events with event_reference, event_type, at, local_time, actor, reason,
            changed_fields and peer_reference, plus `pagination`. Supply case_reference or application_reference.
        """
        if case_reference is None and application_reference is None:
            raise _Refusal(
                "invalid_filter", "Supply case_reference or application_reference.", "case_reference"
            )
        for value in (case_reference, application_reference):
            if value is not None and not isinstance(value, str):
                raise _Refusal(
                    "invalid_argument", "Reference identifiers must be strings.", "case_reference"
                )
        if event_type is not None and event_type not in EVENT_TYPES:
            raise _Refusal(
                "invalid_filter",
                f"event_type must be one of: {', '.join(EVENT_TYPES)}.",
                "event_type",
            )
        lower = _parse_dt(from_date, "from", naive_tz=BOISE) if from_date is not None else None
        upper = _parse_dt(to_date, "to", naive_tz=BOISE) if to_date is not None else None
        rows: List[dict] = []
        for event in self.config.events.values():
            if case_reference is not None and event.case_reference != case_reference:
                continue
            if application_reference is not None and event.application_reference != application_reference:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            at = _parse_dt(event.at, "at")
            if lower is not None and at < lower:
                continue
            if upper is not None and at > upper:
                continue
            rows.append(self._event_dict(event))
        rows.sort(key=lambda row: (row["at"], _seq(row["event_reference"])))
        return self._paginate(rows, 1 if page is None else page, 20 if per_page is None else per_page)

DATABASE_SCHEMA = [
    PanelMember,
    Cancellation,
    Attendance,
    Correction,
    WithdrawalNotice,
    ShortlistHandoff,
    InterviewCase,
    InterviewSlot,
    InterviewAppointment,
    PanelDecision,
    InterviewEvent,
    InterviewDeskState,
]

TOOL_CLASS = InterviewDesk
