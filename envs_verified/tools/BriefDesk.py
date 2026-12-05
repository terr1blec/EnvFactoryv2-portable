"""BriefDesk: the engagement manager's client-and-brief desk at Bellwether Data Workshop."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo ships with Python 3.9+, the fallback keeps America/Chicago usable
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

DESK_NAME = "BriefDesk"
DESK_ACTOR = "engagement manager"
DESK_TIME_ZONE = "America/Chicago"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

TIME_UNITS = ["minutes", "hours"]
WEIGHT_UNITS = ["pounds", "kilograms"]
DISTANCE_UNITS = ["miles", "kilometres"]
FORMAT_MEDIA = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
}
CONTACT_ROLES = ["engagement_sponsor", "data_owner", "finance", "other"]
DELIVERY_METHODS = ["email", "secure_link"]
REQUEST_CATEGORIES = ["data_correction", "scope_change", "deadline_change", "other"]
RECORD_VOID_REASONS = ["mis_keyed", "wrong_recipient", "wrong_version", "duplicate_record", "other"]
CASE_VOID_REASONS = ["wrong_client", "duplicate_case", "withdrawn_by_client", "other"]
CASE_STATUSES = [
    "open",
    "awaiting_client",
    "revision_requested",
    "accepted",
    "closed",
    "voided",
]
EVENT_TYPES = [
    "client_created",
    "client_updated",
    "contact_created",
    "contact_updated",
    "case_opened",
    "brief_amended",
    "delivery_acknowledged",
    "acceptance_recorded",
    "revision_requested",
    "request_resolved",
    "record_voided",
    "case_closed",
    "case_voided",
]

REFERENCE_CATALOGUES: Dict[str, object] = {
    "units": [
        {"code": "minutes", "dimension": "time", "factor_to_base": 1},
        {"code": "hours", "dimension": "time", "factor_to_base": 60},
        {"code": "pounds", "dimension": "mass", "factor_to_base": 1},
        {"code": "kilograms", "dimension": "mass", "factor_to_base": 0.45359237},
        {"code": "miles", "dimension": "length", "factor_to_base": 1},
        {"code": "kilometres", "dimension": "length", "factor_to_base": 1.609344},
    ],
    "deliverable_formats": [
        {"format_code": "xlsx", "media_type": FORMAT_MEDIA["xlsx"]},
        {"format_code": "pdf", "media_type": FORMAT_MEDIA["pdf"]},
    ],
    "time_zones": [
        {
            "zone_id": "America/Chicago",
            "label": "Central",
            "utc_offset_july": "-05:00",
            "utc_offset_january": "-06:00",
        }
    ],
    "contact_roles": list(CONTACT_ROLES),
    "delivery_methods": list(DELIVERY_METHODS),
    "response_types": ["accepted", "revision_requested"],
    "request_categories": list(REQUEST_CATEGORIES),
    "case_statuses": list(CASE_STATUSES),
    "void_reasons": list(RECORD_VOID_REASONS),
}

_TIME_OF_DAY = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _parse_iso_date(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value: str) -> Optional[datetime]:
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


def _iso_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _chicago_offset(naive_local: datetime) -> timedelta:
    """US Central offset for a naive local wall time (DST from 2nd Sun Mar to 1st Sun Nov)."""
    year = naive_local.year
    march = datetime(year, 3, 1)
    first_sunday_march = march + timedelta(days=(6 - march.weekday()) % 7)
    dst_start = first_sunday_march + timedelta(days=7, hours=2)
    november = datetime(year, 11, 1)
    first_sunday_november = november + timedelta(days=(6 - november.weekday()) % 7)
    dst_end = first_sunday_november + timedelta(hours=2)
    if dst_start <= naive_local < dst_end:
        return timedelta(hours=-5)
    return timedelta(hours=-6)


def _zone_object(zone_name: str):
    if ZoneInfo is None:
        return None
    try:
        return ZoneInfo(zone_name)
    except Exception:
        return None


def _zone_is_valid(zone_name: str) -> bool:
    if not isinstance(zone_name, str) or not zone_name.strip():
        return False
    if _zone_object(zone_name) is not None:
        return True
    return zone_name == DESK_TIME_ZONE


def _local_to_utc(day: date, hour: int, minute: int, zone_name: str) -> Optional[datetime]:
    naive = datetime(day.year, day.month, day.day, hour, minute)
    zone = _zone_object(zone_name)
    if zone is not None:
        return naive.replace(tzinfo=zone).astimezone(timezone.utc)
    if zone_name == DESK_TIME_ZONE:
        return (naive - _chicago_offset(naive)).replace(tzinfo=timezone.utc)
    return None


def _local_iso(moment: datetime, zone_name: str = DESK_TIME_ZONE) -> str:
    zone = _zone_object(zone_name)
    if zone is not None:
        return moment.astimezone(zone).isoformat()
    if zone_name == DESK_TIME_ZONE:
        naive_utc = moment.astimezone(timezone.utc).replace(tzinfo=None)
        guess = naive_utc + _chicago_offset(naive_utc)
        offset = _chicago_offset(guess)
        return (naive_utc + offset).replace(tzinfo=timezone(offset)).isoformat()
    return moment.astimezone(timezone.utc).isoformat()


def _local_date(moment: datetime, zone_name: str = DESK_TIME_ZONE) -> date:
    zone = _zone_object(zone_name)
    if zone is not None:
        return moment.astimezone(zone).date()
    if zone_name == DESK_TIME_ZONE:
        naive_utc = moment.astimezone(timezone.utc).replace(tzinfo=None)
        return (naive_utc + _chicago_offset(naive_utc)).date()
    return moment.astimezone(timezone.utc).date()


def _outside_workshop_hours(day: date, hour: int, minute: int) -> bool:
    if day.weekday() > 4:
        return True
    minutes = hour * 60 + minute
    return minutes < 8 * 60 + 30 or minutes > 17 * 60 + 30


class ClientRevision(BaseModel):
    """One append-only correction entry on a client or contact record."""

    revised_at: str = Field(description="RFC 3339 UTC instant of the correction.")
    change_reason: str = Field(description="Stated reason for the correction.")
    changed_fields: List[str] = Field(default_factory=list, description="Field names changed.")
    previous_values: Dict[str, Optional[str]] = Field(
        default_factory=dict, description="Values replaced by this correction."
    )


class ClientOrganization(BaseModel):
    """The client of record for whom engagement cases are opened."""

    client_reference: str = Field(description="Desk identifier CLI-NNNN, allocated once.")
    legal_name: str = Field(description="Registered legal name.")
    short_name: str = Field(description="Short working name used in lists.")
    sector: str = Field(description="Industry descriptor.")
    city: str = Field(description="Head-office city.")
    region: str = Field(description="State or province.")
    country: str = Field(description="Country name.")
    currency: Literal["USD"] = Field(default="USD", description="ISO 4217 code; only USD.")
    status: Literal["active", "archived"] = Field(default="active", description="active or archived.")
    revisions: List[ClientRevision] = Field(default_factory=list)
    created_at: str = Field(description="RFC 3339 UTC instant the client was registered.")
    updated_at: str = Field(description="RFC 3339 UTC instant of the latest change.")


class ClientContact(BaseModel):
    """A named person at a client whom the desk addresses."""

    contact_reference: str = Field(description="Desk identifier CON-NNNN, allocated once.")
    client_reference: str = Field(description="The client organization this person belongs to.")
    role_code: Literal["engagement_sponsor", "data_owner", "finance", "other"] = Field(
        description="Role from the contact_roles catalogue."
    )
    name: str = Field(description="Person's full name.")
    email: str = Field(description="Email address, unique among a client's active contacts.")
    phone: str = Field(description="Telephone number as supplied.")
    status: Literal["active", "superseded"] = Field(default="active")
    superseded_by: Optional[str] = Field(default=None, description="Replacement contact reference.")
    superseded_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant superseded.")
    revisions: List[ClientRevision] = Field(default_factory=list)
    created_at: str = Field(description="RFC 3339 UTC instant the contact was created.")


class EngagementCase(BaseModel):
    """The case of record and the shared handoff key every peer cites."""

    case_reference: str = Field(description="CASE-YYYY-NNNN, allocated once and never reused.")
    client_reference: str = Field(description="The client organization the case belongs to.")
    engagement_title: str = Field(description="Short description of the engagement.")
    status: Literal[
        "open", "awaiting_client", "revision_requested", "accepted", "closed", "voided"
    ] = Field(default="open")
    current_brief_version: int = Field(default=1, description="Brief version currently in force.")
    opened_at: str = Field(description="RFC 3339 UTC instant the case and brief v1 were issued.")
    closed_at: Optional[str] = Field(default=None, description="RFC 3339 UTC instant of closing or voiding.")
    void_reason_code: Optional[Literal["wrong_client", "duplicate_case", "withdrawn_by_client", "other"]] = Field(
        default=None
    )
    void_note: Optional[str] = Field(default=None)
    created_at: str = Field(description="RFC 3339 UTC instant of creation.")
    updated_at: str = Field(description="RFC 3339 UTC instant of the last change.")


class TerminalScopeEntry(BaseModel):
    """One terminal in scope within a brief version."""

    terminal_code: str = Field(description="Client's terminal code, uppercase.")
    terminal_name: str = Field(description="Terminal name.")
    sequence: int = Field(ge=1, description="Display order, ascending from 1.")


class ReasonCodeEntry(BaseModel):
    """One client exception reason code within a brief version."""

    reason_code: str = Field(description="Uppercase reason code, or exactly 'blank'.")
    description: str = Field(description="What the code means.")
    allows_blank: bool = Field(default=False, description="True only for the documented blank category.")


class DeliverableCommitment(BaseModel):
    """One named deliverable the client is owed, nested in a brief version."""

    deliverable_code: str = Field(description="Unique code within the brief, e.g. workbook.")
    format_code: Literal["xlsx", "pdf"] = Field(description="Format from the deliverable_formats catalogue.")
    media_type: str = Field(description="IANA media type of the format.")
    quantity: int = Field(ge=1, description="Number of copies committed.")
    due_local_date: str = Field(description="ISO date the deliverable is due.")
    due_local_time: str = Field(description="HH:MM 24h local due time.")
    due_time_zone: str = Field(description="IANA zone the due time is read in.")
    due_utc: str = Field(description="RFC 3339 UTC instant resolved from the zone offset in force.")
    outside_workshop_hours: bool = Field(description="True when the due time falls outside 08:30-17:30 Mon-Fri.")
    acceptance_note: Optional[str] = Field(default=None)


class BriefVersion(BaseModel):
    """Numbered, immutable snapshot of what the engagement manager committed to."""

    version: int = Field(ge=1, description="Brief version number starting at 1.")
    created_at: str = Field(description="RFC 3339 UTC instant the version was issued.")
    change_reason: str = Field(description="Why this version exists.")
    supersedes_version: Optional[int] = Field(default=None, description="Version replaced, null for v1.")
    client_request_reference: Optional[str] = Field(default=None)
    analysis_window_start: str = Field(description="Inclusive first calendar date of the window.")
    analysis_window_end: str = Field(description="Inclusive last calendar date of the window.")
    engagement_time_zone: str = Field(description="IANA zone the window and due times are read in.")
    dwell_capture_unit: Literal["minutes", "hours"] = Field(description="Unit the source captures dwell in.")
    dwell_reporting_unit: Literal["minutes", "hours"] = Field(description="Unit the client reads dwell in.")
    weight_unit: Literal["pounds", "kilograms"] = Field(description="Weight unit.")
    distance_unit: Literal["miles", "kilometres"] = Field(description="Distance unit.")
    terminal_scope: List[TerminalScopeEntry] = Field(default_factory=list)
    reason_code_scope: List[ReasonCodeEntry] = Field(default_factory=list)
    deliverables: List[DeliverableCommitment] = Field(default_factory=list)
    in_scope_note: Optional[str] = Field(default=None)


class DeliveryAcknowledgement(BaseModel):
    """The desk's own evidence that a delivered artifact version reached a client contact."""

    delivery_reference: str = Field(description="Desk identifier DEL-NNNN, allocated once.")
    case_reference: str = Field(description="The case the delivery belongs to.")
    deliverable_version_reference: str = Field(description="Opaque peer reference stored verbatim.")
    recipient_contact_reference: str = Field(description="Active contact who received the artifact.")
    delivered_at: str = Field(description="RFC 3339 UTC instant the artifact reached the recipient.")
    method_code: Literal["email", "secure_link"] = Field(description="Delivery method.")
    recorded_at: str = Field(description="RFC 3339 UTC instant the desk recorded the acknowledgement.")
    note: Optional[str] = Field(default=None)
    voided_at: Optional[str] = Field(default=None)
    void_reason: Optional[str] = Field(default=None)
    void_note: Optional[str] = Field(default=None)


class ClientResponse(BaseModel):
    """The client's acceptance of a delivered version or a revision request on the case."""

    response_reference: str = Field(description="Desk identifier RSP-NNNN, allocated once.")
    case_reference: str = Field(description="The case the response belongs to.")
    response_type: Literal["accepted", "revision_requested"] = Field(description="accepted or revision_requested.")
    deliverable_version_reference: Optional[str] = Field(default=None)
    stated_by_contact_reference: str = Field(description="Active contact who stated the response.")
    stated_at: str = Field(description="RFC 3339 UTC instant the client stated the response.")
    received_at: str = Field(description="RFC 3339 UTC instant the desk recorded the response.")
    request_category: Optional[Literal["data_correction", "scope_change", "deadline_change", "other"]] = Field(
        default=None
    )
    reason_text: Optional[str] = Field(default=None)
    affected_area: Optional[str] = Field(default=None)
    status: Literal["open", "addressed", "withdrawn"] = Field(default="open")
    addressed_by_brief_version: Optional[int] = Field(default=None)
    resolution_reason: Optional[str] = Field(default=None)
    note: Optional[str] = Field(default=None)
    voided_at: Optional[str] = Field(default=None)
    void_reason: Optional[str] = Field(default=None)
    void_note: Optional[str] = Field(default=None)


class CaseEvent(BaseModel):
    """Append-only audit of every write on the desk."""

    event_reference: str = Field(description="EVT-NNNNNN, monotonically increasing per write.")
    case_reference: Optional[str] = Field(default=None)
    event_type: Literal[
        "client_created",
        "client_updated",
        "contact_created",
        "contact_updated",
        "case_opened",
        "brief_amended",
        "delivery_acknowledged",
        "acceptance_recorded",
        "revision_requested",
        "request_resolved",
        "record_voided",
        "case_closed",
        "case_voided",
    ] = Field(description="What was written.")
    subject_reference: str = Field(description="Reference of the record the event wrote.")
    occurred_at: str = Field(description="RFC 3339 UTC instant of the write.")
    local_time: str = Field(description="The same instant rendered in America/Chicago.")
    actor: str = Field(description="The signed-in engagement manager this desk serves.")
    reason: Optional[str] = Field(default=None)
    changed_fields: List[str] = Field(default_factory=list)
    peer_reference: Optional[str] = Field(default=None)


class BriefDeskState(BaseModel):
    """Complete BriefDesk state; an empty dict is the 09:00 opening world."""

    current_time: str = Field(default=OPENING_INSTANT, description="Desk clock, RFC 3339 UTC instant.")
    clients: Dict[str, ClientOrganization] = Field(default_factory=dict)
    contacts: Dict[str, ClientContact] = Field(default_factory=dict)
    cases: Dict[str, EngagementCase] = Field(default_factory=dict)
    brief_versions: Dict[str, BriefVersion] = Field(default_factory=dict)
    deliveries: Dict[str, DeliveryAcknowledgement] = Field(default_factory=dict)
    responses: Dict[str, ClientResponse] = Field(default_factory=dict)
    events: Dict[str, CaseEvent] = Field(default_factory=dict)
    client_seq: int = Field(default=0, ge=0)
    contact_seq: int = Field(default=0, ge=0)
    case_seq: int = Field(default=0, ge=0)
    delivery_seq: int = Field(default=0, ge=0)
    response_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)


DATABASE_SCHEMA = [
    ClientRevision,
    ClientOrganization,
    ClientContact,
    EngagementCase,
    TerminalScopeEntry,
    ReasonCodeEntry,
    DeliverableCommitment,
    BriefVersion,
    DeliveryAcknowledgement,
    ClientResponse,
    CaseEvent,
    BriefDeskState,
]

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": [
        "/clients",
        "/contacts",
        "/cases",
        "/brief_versions",
        "/deliveries",
        "/responses",
        "/events",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: immutable briefs, append-only events, live links."""
    before_briefs = before.get("brief_versions", {}) or {}
    after_briefs = after.get("brief_versions", {}) or {}
    for key, row in before_briefs.items():
        if after_briefs.get(key) != row:
            raise ValueError(
                f"brief version {key} is immutable: keep the issued version and issue a new one instead"
            )
    before_events = before.get("events", {}) or {}
    after_events = after.get("events", {}) or {}
    for key, row in before_events.items():
        if after_events.get(key) != row:
            raise ValueError(f"event {key} is append-only: append a new event instead of editing it")

    clients = after.get("clients", {}) or {}
    contacts = after.get("contacts", {}) or {}
    cases = after.get("cases", {}) or {}
    for key, contact in contacts.items():
        if contact.get("client_reference") not in clients:
            raise ValueError(
                f"contact {key}.client_reference {contact.get('client_reference')} is not a registered client"
            )
    for key, case in cases.items():
        if case.get("client_reference") not in clients:
            raise ValueError(
                f"case {key}.client_reference {case.get('client_reference')} is not a registered client"
            )
        brief_key = f"{key}-v{case.get('current_brief_version')}"
        if brief_key not in after_briefs:
            raise ValueError(f"case {key}.current_brief_version must name an issued brief ({brief_key})")
    for key, delivery in (after.get("deliveries", {}) or {}).items():
        case = cases.get(delivery.get("case_reference"))
        if case is None:
            raise ValueError(f"delivery {key}.case_reference {delivery.get('case_reference')} is not a case")
        contact = contacts.get(delivery.get("recipient_contact_reference"))
        if contact is None or contact.get("client_reference") != case.get("client_reference"):
            raise ValueError(
                f"delivery {key}.recipient_contact_reference must be a contact of client "
                f"{case.get('client_reference')}"
            )
    for key, response in (after.get("responses", {}) or {}).items():
        case = cases.get(response.get("case_reference"))
        if case is None:
            raise ValueError(f"response {key}.case_reference {response.get('case_reference')} is not a case")
        contact = contacts.get(response.get("stated_by_contact_reference"))
        if contact is None or contact.get("client_reference") != case.get("client_reference"):
            raise ValueError(
                f"response {key}.stated_by_contact_reference must be a contact of client "
                f"{case.get('client_reference')}"
            )


class BriefDesk:
    """The engagement manager's client-and-brief desk at Bellwether Data Workshop."""

    def __init__(self, config: dict):
        self.config = BriefDeskState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"success": False, "error": error}

    def _alloc(self, counter_name: str, template: str, existing: List[str]) -> str:
        seq = getattr(self.config, counter_name)
        while True:
            seq += 1
            candidate = template.format(seq)
            if candidate not in existing:
                break
        setattr(self.config, counter_name, seq)
        return candidate

    def _new_event(
        self,
        case_reference: Optional[str],
        event_type: str,
        subject_reference: str,
        reason: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
        peer_reference: Optional[str] = None,
    ) -> CaseEvent:
        reference = self._alloc("event_seq", "EVT-{:06d}", list(self.config.events.keys()))
        occurred = self._now()
        moment = _parse_instant(occurred) or self._now_dt()
        event = CaseEvent(
            event_reference=reference,
            case_reference=case_reference,
            event_type=event_type,
            subject_reference=subject_reference,
            occurred_at=occurred,
            local_time=_local_iso(moment),
            actor=DESK_ACTOR,
            reason=reason,
            changed_fields=changed_fields or [],
            peer_reference=peer_reference,
        )
        self.config.events[reference] = event
        return event

    def _client_public(self, client: ClientOrganization) -> dict:
        data = client.model_dump()
        data.pop("revisions", None)
        return data

    def _contact_public(self, contact: ClientContact) -> dict:
        data = contact.model_dump()
        data.pop("revisions", None)
        return data

    def _brief_key(self, case_reference: str, version: int) -> str:
        return f"{case_reference}-v{version}"

    def _case_public(self, case: EngagementCase) -> dict:
        return case.model_dump()

    def _delivery_public(self, delivery: DeliveryAcknowledgement) -> dict:
        return delivery.model_dump()

    def _response_public(self, response: ClientResponse) -> dict:
        return response.model_dump()

    def _is_text(self, value) -> bool:
        return isinstance(value, str) and value.strip() != ""

    def _is_str(self, value) -> bool:
        return isinstance(value, str)

    def _is_int(self, value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    def _open_requests(self, case_reference: str) -> List[ClientResponse]:
        found = [
            response
            for response in self.config.responses.values()
            if response.case_reference == case_reference
            and response.response_type == "revision_requested"
            and response.status == "open"
            and response.voided_at is None
        ]
        found.sort(key=lambda item: item.response_reference)
        return found

    def _valid_deliveries(self, case_reference: str) -> List[DeliveryAcknowledgement]:
        found = [
            delivery
            for delivery in self.config.deliveries.values()
            if delivery.case_reference == case_reference and delivery.voided_at is None
        ]
        found.sort(key=lambda item: item.delivery_reference)
        return found

    def _ack_for_version(self, case_reference: str, version_reference: str) -> Optional[DeliveryAcknowledgement]:
        for delivery in self._valid_deliveries(case_reference):
            if delivery.deliverable_version_reference == version_reference:
                return delivery
        return None

    def _active_contact(self, contact_reference: str, client_reference: str) -> Optional[ClientContact]:
        contact = self.config.contacts.get(contact_reference)
        if contact is None:
            return None
        if contact.client_reference != client_reference:
            return None
        if contact.status != "active":
            return None
        return contact

    def _brief_fields(
        self,
        source: dict,
        resolve_deliverables: bool = True,
    ) -> "tuple[Optional[dict], Optional[dict]]":
        """Validate a complete candidate brief; return (normalized fields, refusal)."""
        start = _parse_iso_date(source.get("analysis_window_start"))
        if start is None:
            return None, self._err(
                "invalid_analysis_window_start",
                "analysis_window_start must be a calendar date written as YYYY-MM-DD.",
                "analysis_window_start",
            )
        end = _parse_iso_date(source.get("analysis_window_end"))
        if end is None:
            return None, self._err(
                "invalid_analysis_window_end",
                "analysis_window_end must be a calendar date written as YYYY-MM-DD.",
                "analysis_window_end",
            )
        if end < start:
            return None, self._err(
                "analysis_window_reversed",
                f"analysis_window_end {end.isoformat()} is earlier than analysis_window_start "
                f"{start.isoformat()}.",
                "analysis_window_end",
            )
        zone = source.get("engagement_time_zone")
        if not _zone_is_valid(zone):
            return None, self._err(
                "invalid_time_zone",
                "engagement_time_zone must be an IANA time zone identifier such as America/Chicago.",
                "engagement_time_zone",
            )
        capture = source.get("dwell_capture_unit")
        reporting = source.get("dwell_reporting_unit")
        if capture not in TIME_UNITS:
            return None, self._err(
                "invalid_dwell_capture_unit", "dwell_capture_unit must be minutes or hours.", "dwell_capture_unit"
            )
        if reporting not in TIME_UNITS:
            return None, self._err(
                "invalid_dwell_reporting_unit",
                "dwell_reporting_unit must be minutes or hours.",
                "dwell_reporting_unit",
            )
        weight = source.get("weight_unit")
        if weight not in WEIGHT_UNITS:
            return None, self._err(
                "invalid_weight_unit", "weight_unit must be pounds or kilograms.", "weight_unit"
            )
        distance = source.get("distance_unit")
        if distance not in DISTANCE_UNITS:
            return None, self._err(
                "invalid_distance_unit", "distance_unit must be miles or kilometres.", "distance_unit"
            )

        terminals, refusal = self._normalize_terminals(source.get("terminal_scope"))
        if refusal is not None:
            return None, refusal
        reasons, refusal = self._normalize_reasons(source.get("reason_code_scope"))
        if refusal is not None:
            return None, refusal
        deliverables, refusal = self._normalize_deliverables(source.get("deliverables"), resolve_deliverables)
        if refusal is not None:
            return None, refusal

        return (
            {
                "analysis_window_start": start.isoformat(),
                "analysis_window_end": end.isoformat(),
                "engagement_time_zone": zone,
                "dwell_capture_unit": capture,
                "dwell_reporting_unit": reporting,
                "weight_unit": weight,
                "distance_unit": distance,
                "terminal_scope": terminals,
                "reason_code_scope": reasons,
                "deliverables": deliverables,
            },
            None,
        )

    def _normalize_terminals(self, entries) -> "tuple[Optional[List[dict]], Optional[dict]]":
        if not isinstance(entries, list) or not entries:
            return None, self._err(
                "empty_terminal_scope", "At least one terminal is required in the brief scope.", "terminal_scope"
            )
        cleaned: List[dict] = []
        seen: List[str] = []
        for entry in entries:
            if not isinstance(entry, dict):
                return None, self._err(
                    "invalid_terminal_entry",
                    "Each terminal entry must be an object with terminal_code, terminal_name and sequence.",
                    "terminal_scope",
                )
            code = entry.get("terminal_code")
            name = entry.get("terminal_name")
            sequence = entry.get("sequence")
            if not self._is_text(code) or code != code.upper():
                return None, self._err(
                    "invalid_terminal_code",
                    "terminal_code must be a non-blank uppercase code such as DUL.",
                    "terminal_scope",
                )
            if not self._is_text(name):
                return None, self._err(
                    "invalid_terminal_name", "terminal_name must be a non-blank name.", "terminal_scope"
                )
            if not self._is_int(sequence) or sequence < 1:
                return None, self._err(
                    "invalid_terminal_sequence",
                    "sequence must be an integer of at least 1.",
                    "terminal_scope",
                )
            if code in seen:
                return None, self._err(
                    "duplicate_terminal_code",
                    f"Terminal code {code} appears more than once in the scope.",
                    "terminal_scope",
                )
            seen.append(code)
            cleaned.append({"terminal_code": code, "terminal_name": name, "sequence": sequence})
        sequences = sorted(entry["sequence"] for entry in cleaned)
        if sequences != list(range(1, len(cleaned) + 1)):
            return None, self._err(
                "invalid_terminal_sequence",
                "terminal sequences must run 1..n with no gaps or repeats.",
                "terminal_scope",
            )
        cleaned.sort(key=lambda entry: entry["sequence"])
        return cleaned, None

    def _normalize_reasons(self, entries) -> "tuple[Optional[List[dict]], Optional[dict]]":
        if not isinstance(entries, list) or not entries:
            return None, self._err(
                "empty_reason_code_scope",
                "At least one reason code is required in the brief scope.",
                "reason_code_scope",
            )
        cleaned: List[dict] = []
        seen: List[str] = []
        blank_seen = False
        for entry in entries:
            if not isinstance(entry, dict):
                return None, self._err(
                    "invalid_reason_entry",
                    "Each reason entry must be an object with reason_code, description and allows_blank.",
                    "reason_code_scope",
                )
            code = entry.get("reason_code")
            description = entry.get("description")
            allows_blank = entry.get("allows_blank", False)
            if not isinstance(allows_blank, bool):
                return None, self._err(
                    "invalid_allows_blank", "allows_blank must be a boolean.", "reason_code_scope"
                )
            if not self._is_text(code):
                return None, self._err(
                    "invalid_reason_code", "reason_code must be a non-blank code.", "reason_code_scope"
                )
            if code != "blank" and code != code.upper():
                return None, self._err(
                    "invalid_reason_code",
                    f"reason_code {code} must be uppercase, or exactly 'blank' for the blank category.",
                    "reason_code_scope",
                )
            if not self._is_str(description):
                return None, self._err(
                    "invalid_reason_description",
                    "description must be a string describing the code.",
                    "reason_code_scope",
                )
            if allows_blank and code != "blank":
                return None, self._err(
                    "invalid_blank_category",
                    "Only the reason code 'blank' may set allows_blank true.",
                    "reason_code_scope",
                )
            if code == "blank":
                if blank_seen:
                    return None, self._err(
                        "duplicate_reason_code",
                        "The blank category may appear only once in a brief version.",
                        "reason_code_scope",
                    )
                if not allows_blank:
                    return None, self._err(
                        "invalid_blank_category",
                        "The 'blank' category must set allows_blank true.",
                        "reason_code_scope",
                    )
                blank_seen = True
            if code in seen:
                return None, self._err(
                    "duplicate_reason_code",
                    f"Reason code {code} appears more than once in the scope.",
                    "reason_code_scope",
                )
            seen.append(code)
            cleaned.append(
                {"reason_code": code, "description": description, "allows_blank": allows_blank}
            )
        return cleaned, None

    def _normalize_deliverables(self, entries, resolve: bool) -> "tuple[Optional[List[dict]], Optional[dict]]":
        if not isinstance(entries, list) or not entries:
            return None, self._err(
                "empty_deliverables",
                "At least one deliverable commitment is required in the brief.",
                "deliverables",
            )
        cleaned: List[dict] = []
        seen: List[str] = []
        now = self._now_dt()
        for entry in entries:
            if not isinstance(entry, dict):
                return None, self._err(
                    "invalid_deliverable",
                    "Each deliverable must be an object with deliverable_code, format_code, quantity, "
                    "due_local_date, due_local_time and due_time_zone.",
                    "deliverables",
                )
            code = entry.get("deliverable_code")
            if not self._is_text(code):
                return None, self._err(
                    "invalid_deliverable_code", "deliverable_code must be a non-blank code.", "deliverables"
                )
            if code in seen:
                return None, self._err(
                    "duplicate_deliverable_code",
                    f"Deliverable code {code} appears more than once in the brief.",
                    "deliverables",
                )
            seen.append(code)
            format_code = entry.get("format_code")
            if format_code not in FORMAT_MEDIA:
                return None, self._err(
                    "invalid_format_code", "format_code must be xlsx or pdf.", "deliverables"
                )
            quantity = entry.get("quantity")
            if not self._is_int(quantity) or quantity < 1:
                return None, self._err(
                    "invalid_quantity", "quantity must be an integer of at least 1.", "deliverables"
                )
            note = entry.get("acceptance_note")
            if note is not None and not self._is_str(note):
                return None, self._err(
                    "invalid_acceptance_note", "acceptance_note must be a string when supplied.", "deliverables"
                )
            if not resolve:
                cleaned.append(
                    {
                        "deliverable_code": code,
                        "format_code": format_code,
                        "media_type": FORMAT_MEDIA[format_code],
                        "quantity": quantity,
                        "due_local_date": entry.get("due_local_date"),
                        "due_local_time": entry.get("due_local_time"),
                        "due_time_zone": entry.get("due_time_zone"),
                        "due_utc": entry.get("due_utc"),
                        "outside_workshop_hours": bool(entry.get("outside_workshop_hours")),
                        "acceptance_note": note,
                    }
                )
                continue
            day = _parse_iso_date(entry.get("due_local_date"))
            if day is None:
                return None, self._err(
                    "invalid_due_local_date",
                    "due_local_date must be a calendar date written as YYYY-MM-DD.",
                    "deliverables",
                )
            time_text = entry.get("due_local_time")
            match = _TIME_OF_DAY.match(time_text) if isinstance(time_text, str) else None
            if match is None:
                return None, self._err(
                    "invalid_due_local_time",
                    "due_local_time must be a 24-hour clock time written as HH:MM.",
                    "deliverables",
                )
            hour = int(match.group(1))
            minute = int(match.group(2))
            due_zone = entry.get("due_time_zone")
            if not _zone_is_valid(due_zone):
                return None, self._err(
                    "invalid_time_zone",
                    "due_time_zone must be an IANA time zone identifier such as America/Chicago.",
                    "deliverables",
                )
            resolved = _local_to_utc(day, hour, minute, due_zone)
            if resolved is None:
                return None, self._err(
                    "invalid_time_zone",
                    f"due_time_zone {due_zone} could not be resolved on this desk.",
                    "deliverables",
                )
            if resolved <= now:
                return None, self._err(
                    "due_not_in_future",
                    f"Deliverable {code} is due {resolved.isoformat()}, which is not after the desk clock "
                    f"{now.isoformat()}.",
                    "deliverables",
                )
            cleaned.append(
                {
                    "deliverable_code": code,
                    "format_code": format_code,
                    "media_type": FORMAT_MEDIA[format_code],
                    "quantity": quantity,
                    "due_local_date": day.isoformat(),
                    "due_local_time": f"{hour:02d}:{minute:02d}",
                    "due_time_zone": due_zone,
                    "due_utc": _iso_utc(resolved),
                    "outside_workshop_hours": _outside_workshop_hours(day, hour, minute),
                    "acceptance_note": note,
                }
            )
        return cleaned, None

    # ------------------------------------------------------------------ tools
    @tool
    def get_reference_data(self, catalogue: Optional[str] = None) -> dict:
        """Return the desk's closed catalogues so codes are chosen rather than invented.

        Pure read with no state change. Unit factors are exact (hours to minutes 60,
        pounds to kilograms 0.45359237, miles to kilometres 1.609344). Terminal codes and
        reason codes are per-case scope on the brief, never desk reference data.

        Args:
            catalogue: Optional single catalogue: units, deliverable_formats, time_zones,
                contact_roles, delivery_methods, response_types, request_categories,
                case_statuses or void_reasons. Omit for every catalogue.

        Returns:
            Dict of the requested catalogues (or all of them), each listing the accepted
            codes and, for units and formats, their exact factors and media types.
        """
        import copy

        if catalogue is None:
            return copy.deepcopy(REFERENCE_CATALOGUES)
        if not isinstance(catalogue, str) or catalogue not in REFERENCE_CATALOGUES:
            return self._err(
                "invalid_catalogue",
                f"Unknown catalogue {catalogue!r}; use one of {sorted(REFERENCE_CATALOGUES)}.",
                "catalogue",
            )
        return {catalogue: copy.deepcopy(REFERENCE_CATALOGUES[catalogue])}

    @tool
    def create_client_organization(
        self,
        legal_name: str,
        short_name: str,
        sector: str,
        city: str,
        region: str,
        country: str,
        currency: str,
    ) -> dict:
        """Register the client of record and return its CLI reference for contacts and cases.

        Side effect: creates an active client and appends a client_created event. Only USD is
        supported. A likely duplicate (same legal name and city as a non-archived client) is
        refused and nothing is created.

        Args:
            legal_name: Registered legal name, e.g. Halverson Freight.
            short_name: Short working name used in lists, e.g. Halverson.
            sector: Industry descriptor, e.g. regional less-than-truckload carrier.
            city: Head-office city, e.g. Duluth.
            region: State or province, e.g. Minnesota.
            country: Country name, e.g. USA.
            currency: ISO 4217 code; USD is the only supported value.

        Returns:
            The created client with client_reference, status active and timestamps; the
            reference is what create_client_contact and open_engagement_case cite next.
        """
        supplied = {
            "legal_name": legal_name,
            "short_name": short_name,
            "sector": sector,
            "city": city,
            "region": region,
            "country": country,
            "currency": currency,
        }
        for name, value in supplied.items():
            if not self._is_text(value):
                return self._err("invalid_field", f"{name} must be a non-blank string.", name)
        if currency != "USD":
            return self._err("unsupported_currency", "Only USD is supported on this desk.", "currency")
        for existing in sorted(self.config.clients.values(), key=lambda c: c.client_reference):
            if existing.status == "archived":
                continue
            if (
                existing.legal_name.strip().lower() == legal_name.strip().lower()
                and existing.city.strip().lower() == city.strip().lower()
            ):
                return self._err(
                    "duplicate_client",
                    f"An active client with this legal name and city already exists as "
                    f"{existing.client_reference}; update that record instead.",
                    "legal_name",
                )
        reference = self._alloc("client_seq", "CLI-{:04d}", list(self.config.clients.keys()))
        now = self._now()
        client = ClientOrganization(
            client_reference=reference,
            legal_name=legal_name,
            short_name=short_name,
            sector=sector,
            city=city,
            region=region,
            country=country,
            currency="USD",
            status="active",
            created_at=now,
            updated_at=now,
        )
        self.config.clients[reference] = client
        self._new_event(None, "client_created", reference)
        return {"success": True, "client": self._client_public(client)}

    @tool
    def update_client_organization(
        self,
        client_reference: str,
        change_reason: str,
        legal_name: Optional[str] = None,
        short_name: Optional[str] = None,
        sector: Optional[str] = None,
        city: Optional[str] = None,
        region: Optional[str] = None,
        country: Optional[str] = None,
        status: Optional[Literal["active", "archived"]] = None,
    ) -> dict:
        """Repair or archive a client with a stated reason, keeping earlier values readable.

        Side effect: applies only supplied fields, appends a revision holding the previous
        values and a client_updated event. Archiving blocks new contacts and cases but leaves
        existing cases readable; status may be set back to active.

        Args:
            client_reference: Reference from create_client_organization or list_client_organizations.
            change_reason: Stated reason for the correction or archive.
            legal_name: Corrected legal name; omit to leave unchanged.
            short_name: Corrected short name; omit to leave unchanged.
            sector: Corrected sector; omit to leave unchanged.
            city: Corrected city; omit to leave unchanged.
            region: Corrected state or province; omit to leave unchanged.
            country: Corrected country; omit to leave unchanged.
            status: active or archived; omit to leave unchanged.

        Returns:
            The updated client with updated_at and latest_revision (changed_fields and
            previous_values), so the manager can show what the correction replaced.
        """
        client = self.config.clients.get(client_reference) if self._is_str(client_reference) else None
        if client is None:
            return self._err(
                "client_not_found",
                f"No client is registered as {client_reference!r}.",
                "client_reference",
            )
        if not self._is_text(change_reason):
            return self._err("change_reason_required", "A stated change_reason is required.", "change_reason")
        supplied = {
            "legal_name": legal_name,
            "short_name": short_name,
            "sector": sector,
            "city": city,
            "region": region,
            "country": country,
        }
        updates: Dict[str, str] = {}
        for name, value in supplied.items():
            if value is None:
                continue
            if not self._is_text(value):
                return self._err("invalid_field", f"{name} must be a non-blank string.", name)
            if getattr(client, name) != value:
                updates[name] = value
        if status is not None:
            if status not in ("active", "archived"):
                return self._err(
                    "invalid_status", "status must be active or archived.", "status"
                )
            if client.status != status:
                updates["status"] = status
        if not updates:
            return self._err(
                "no_change_requested",
                "No field differs from the stored client; supply a changed value.",
                "client_reference",
            )
        candidate_name = updates.get("legal_name", client.legal_name)
        candidate_city = updates.get("city", client.city)
        candidate_status = updates.get("status", client.status)
        if candidate_status != "archived":
            for other in sorted(self.config.clients.values(), key=lambda c: c.client_reference):
                if other.client_reference == client.client_reference or other.status == "archived":
                    continue
                if (
                    other.legal_name.strip().lower() == candidate_name.strip().lower()
                    and other.city.strip().lower() == candidate_city.strip().lower()
                ):
                    return self._err(
                        "duplicate_client",
                        f"Client {other.client_reference} already has this legal name and city; "
                        f"update that record instead.",
                        "legal_name",
                    )
        now = self._now()
        previous: Dict[str, Optional[str]] = {}
        changed_fields: List[str] = []
        for name, value in updates.items():
            previous[name] = getattr(client, name)
            setattr(client, name, value)
            changed_fields.append(name)
        revision = ClientRevision(
            revised_at=now,
            change_reason=change_reason,
            changed_fields=changed_fields,
            previous_values=previous,
        )
        client.revisions.append(revision)
        client.updated_at = now
        self.config.clients[client.client_reference] = client
        self._new_event(
            None,
            "client_updated",
            client.client_reference,
            reason=change_reason,
            changed_fields=changed_fields,
        )
        payload = self._client_public(client)
        payload["latest_revision"] = revision.model_dump()
        return {"success": True, "client": payload}

    @tool
    def get_client_organization(self, client_reference: str) -> dict:
        """Read one client with its contacts, case references and correction history.

        Pure read. Includes superseded contacts so recorded evidence stays visible.

        Args:
            client_reference: Reference of the client to read, e.g. CLI-0001.

        Returns:
            The client, all its contacts newest last with status, superseded_by and how many
            delivery acknowledgements and responses name them, its case references and its
            revision log newest first.
        """
        client = self.config.clients.get(client_reference) if self._is_str(client_reference) else None
        if client is None:
            return self._err(
                "client_not_found",
                f"No client is registered as {client_reference!r}.",
                "client_reference",
            )
        contacts: List[dict] = []
        for contact in sorted(self.config.contacts.values(), key=lambda c: c.contact_reference):
            if contact.client_reference != client.client_reference:
                continue
            entry = self._contact_public(contact)
            entry["acknowledgement_count"] = sum(
                1
                for delivery in self.config.deliveries.values()
                if delivery.recipient_contact_reference == contact.contact_reference
            )
            entry["response_count"] = sum(
                1
                for response in self.config.responses.values()
                if response.stated_by_contact_reference == contact.contact_reference
            )
            entry["revisions"] = [item.model_dump() for item in reversed(contact.revisions)]
            contacts.append(entry)
        case_references = sorted(
            case.case_reference
            for case in self.config.cases.values()
            if case.client_reference == client.client_reference
        )
        revisions = [item.model_dump() for item in reversed(client.revisions)]
        return {
            "client": self._client_public(client),
            "contacts": contacts,
            "case_references": case_references,
            "revisions": revisions,
        }

    @tool
    def list_client_organizations(
        self,
        query: Optional[str] = None,
        include_archived: bool = False,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Discover registered clients and their references before adding contacts or cases.

        Pure read. Matches a case-insensitive substring of legal name, short name or city and
        hides archived clients unless asked for them.

        Args:
            query: Optional case-insensitive substring of legal_name, short_name or city.
            include_archived: When true, archived clients are included; default false.
            limit: Page size 1-100; default 20.
            offset: Number of matching clients to skip; default 0.

        Returns:
            total, limit, offset and clients newest first, each with client_reference, names,
            location, currency and status; page with offset + len(clients) while
            offset < total.
        """
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return self._err("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if not self._is_int(offset) or offset < 0:
            return self._err("invalid_offset", "offset must be an integer of at least 0.", "offset")
        if include_archived is not None and not isinstance(include_archived, bool):
            return self._err(
                "invalid_include_archived", "include_archived must be a boolean.", "include_archived"
            )
        needle = query.strip().lower() if self._is_str(query) else None
        if query is not None and not self._is_str(query):
            return self._err("invalid_query", "query must be a string when supplied.", "query")
        matches: List[ClientOrganization] = []
        for client in self.config.clients.values():
            if client.status == "archived" and not include_archived:
                continue
            if needle:
                haystack = [client.legal_name.lower(), client.short_name.lower(), client.city.lower()]
                if not any(needle in value for value in haystack):
                    continue
            matches.append(client)
        matches.sort(key=lambda c: (c.created_at, c.client_reference), reverse=True)
        total = len(matches)
        page = matches[offset : offset + limit]
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "clients": [self._client_public(client) for client in page],
        }

    @tool
    def create_client_contact(
        self,
        client_reference: str,
        role_code: Literal["engagement_sponsor", "data_owner", "finance", "other"],
        name: str,
        email: str,
        phone: str,
    ) -> dict:
        """Add a named person at a client so a case can open and later responses can name them.

        Side effect: creates an active CON contact under a non-archived client and appends a
        contact_created event. The email must be unused by that client's active contacts.

        Args:
            client_reference: Client the person belongs to, from create_client_organization.
            role_code: engagement_sponsor, data_owner (traffic manager), finance or other.
            name: Person's full name.
            email: Email address used for delivery and correspondence.
            phone: Telephone number as supplied, e.g. +1-218-555-0142.

        Returns:
            The created contact with contact_reference, role_code, status active and timestamps;
            that reference is what a delivery or response names next.
        """
        client = self.config.clients.get(client_reference) if self._is_str(client_reference) else None
        if client is None:
            return self._err(
                "client_not_found", f"No client is registered as {client_reference!r}.", "client_reference"
            )
        if client.status != "active":
            return self._err(
                "client_archived",
                f"Client {client.client_reference} is archived; reactivate it before adding contacts.",
                "client_reference",
            )
        if role_code not in CONTACT_ROLES:
            return self._err(
                "invalid_role_code",
                f"role_code must be one of {CONTACT_ROLES}.",
                "role_code",
            )
        if not self._is_text(name):
            return self._err("invalid_name", "name must be a non-blank string.", "name")
        if not self._is_str(email) or not _EMAIL.match(email.strip()):
            return self._err(
                "invalid_email", "email must look like name@example.com.", "email"
            )
        if not self._is_text(phone):
            return self._err("invalid_phone", "phone must be a non-blank string.", "phone")
        needle = email.strip().lower()
        for contact in sorted(self.config.contacts.values(), key=lambda c: c.contact_reference):
            if contact.client_reference != client.client_reference or contact.status != "active":
                continue
            if contact.email.strip().lower() == needle:
                return self._err(
                    "duplicate_contact",
                    f"An active contact with this email already exists as {contact.contact_reference}.",
                    "email",
                )
        reference = self._alloc("contact_seq", "CON-{:04d}", list(self.config.contacts.keys()))
        now = self._now()
        contact = ClientContact(
            contact_reference=reference,
            client_reference=client.client_reference,
            role_code=role_code,
            name=name,
            email=email,
            phone=phone,
            status="active",
            created_at=now,
        )
        self.config.contacts[reference] = contact
        self._new_event(None, "contact_created", reference)
        return {"success": True, "contact": self._contact_public(contact)}

    @tool
    def update_client_contact(
        self,
        contact_reference: str,
        change_reason: str,
        name: Optional[str] = None,
        role_code: Optional[Literal["engagement_sponsor", "data_owner", "finance", "other"]] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        status: Optional[Literal["active", "superseded"]] = None,
        superseded_by: Optional[str] = None,
    ) -> dict:
        """Repair a contact detail, supersede a person who left, or reactivate a contact.

        Side effect: applies only supplied fields, appends a revision holding the previous
        values and a contact_updated event. A superseded contact stays readable, keeps the
        acknowledgements and responses that name it, and cannot receive or state new records.

        Args:
            contact_reference: Contact to change, e.g. CON-0002.
            change_reason: Stated reason for the change.
            name: Corrected name; omit to leave unchanged.
            role_code: Corrected role; omit to leave unchanged.
            email: Corrected email; omit to leave unchanged.
            phone: Corrected phone; omit to leave unchanged.
            status: active or superseded; omit to leave unchanged.
            superseded_by: Replacement contact reference; required when status is superseded.

        Returns:
            The updated contact with status, superseded_by, superseded_at and its latest_revision,
            so the manager can see which person now receives deliveries.
        """
        contact = self.config.contacts.get(contact_reference) if self._is_str(contact_reference) else None
        if contact is None:
            return self._err(
                "contact_not_found",
                f"No contact is registered as {contact_reference!r}.",
                "contact_reference",
            )
        if not self._is_text(change_reason):
            return self._err("change_reason_required", "A stated change_reason is required.", "change_reason")
        updates: Dict[str, str] = {}
        for field_name, value in (
            ("name", name),
            ("role_code", role_code),
            ("email", email),
            ("phone", phone),
        ):
            if value is None:
                continue
            if field_name == "role_code":
                if value not in CONTACT_ROLES:
                    return self._err(
                        "invalid_role_code", f"role_code must be one of {CONTACT_ROLES}.", "role_code"
                    )
            elif field_name == "email":
                if not self._is_str(value) or not _EMAIL.match(value.strip()):
                    return self._err("invalid_email", "email must look like name@example.com.", "email")
            elif not self._is_text(value):
                return self._err("invalid_field", f"{field_name} must be a non-blank string.", field_name)
            if getattr(contact, field_name) != value:
                updates[field_name] = value
        candidate_status = status if status is not None else contact.status
        if status is not None and status not in ("active", "superseded"):
            return self._err("invalid_status", "status must be active or superseded.", "status")
        replacement = superseded_by
        if candidate_status == "superseded":
            if replacement is None and contact.status == "superseded":
                replacement = contact.superseded_by
            if not self._is_text(replacement):
                return self._err(
                    "invalid_replacement_contact",
                    "superseded_by must name the active replacement contact of the same client.",
                    "superseded_by",
                )
            if replacement == contact.contact_reference:
                return self._err(
                    "invalid_replacement_contact",
                    "A contact cannot name itself as its replacement.",
                    "superseded_by",
                )
            if self._active_contact(replacement, contact.client_reference) is None:
                return self._err(
                    "invalid_replacement_contact",
                    f"{replacement} is not an active contact of client {contact.client_reference}.",
                    "superseded_by",
                )
            if contact.status != "superseded" or contact.superseded_by != replacement:
                updates["superseded_by"] = replacement
                updates["superseded_at"] = self._now()
            if contact.status != "superseded":
                updates["status"] = "superseded"
        elif candidate_status == "active":
            if replacement is not None:
                return self._err(
                    "invalid_replacement_contact",
                    "superseded_by applies only when status is superseded.",
                    "superseded_by",
                )
            if contact.status != "active":
                updates["status"] = "active"
                updates["superseded_by"] = None
                updates["superseded_at"] = None
        candidate_email = updates.get("email", contact.email)
        if "email" in updates:
            needle = candidate_email.strip().lower()
            for other in sorted(self.config.contacts.values(), key=lambda c: c.contact_reference):
                if other.contact_reference == contact.contact_reference:
                    continue
                if other.client_reference != contact.client_reference or other.status != "active":
                    continue
                if other.email.strip().lower() == needle:
                    return self._err(
                        "duplicate_contact",
                        f"An active contact with this email already exists as {other.contact_reference}.",
                        "email",
                    )
        if not updates:
            return self._err(
                "no_change_requested",
                "No field differs from the stored contact; supply a changed value.",
                "contact_reference",
            )
        now = self._now()
        previous: Dict[str, Optional[str]] = {}
        changed_fields: List[str] = []
        for field_name, value in updates.items():
            previous[field_name] = getattr(contact, field_name)
            setattr(contact, field_name, value)
            changed_fields.append(field_name)
        revision = ClientRevision(
            revised_at=now,
            change_reason=change_reason,
            changed_fields=changed_fields,
            previous_values=previous,
        )
        contact.revisions.append(revision)
        self.config.contacts[contact.contact_reference] = contact
        self._new_event(
            None,
            "contact_updated",
            contact.contact_reference,
            reason=change_reason,
            changed_fields=changed_fields,
        )
        payload = self._contact_public(contact)
        payload["latest_revision"] = revision.model_dump()
        return {"success": True, "contact": payload}

    def _issue_brief(
        self,
        case_reference: str,
        version: int,
        fields: dict,
        change_reason: str,
        supersedes_version: Optional[int],
        client_request_reference: Optional[str],
    ) -> BriefVersion:
        brief = BriefVersion(
            version=version,
            created_at=self._now(),
            change_reason=change_reason,
            supersedes_version=supersedes_version,
            client_request_reference=client_request_reference,
            analysis_window_start=fields["analysis_window_start"],
            analysis_window_end=fields["analysis_window_end"],
            engagement_time_zone=fields["engagement_time_zone"],
            dwell_capture_unit=fields["dwell_capture_unit"],
            dwell_reporting_unit=fields["dwell_reporting_unit"],
            weight_unit=fields["weight_unit"],
            distance_unit=fields["distance_unit"],
            terminal_scope=[TerminalScopeEntry(**entry) for entry in fields["terminal_scope"]],
            reason_code_scope=[ReasonCodeEntry(**entry) for entry in fields["reason_code_scope"]],
            deliverables=[DeliverableCommitment(**entry) for entry in fields["deliverables"]],
            in_scope_note=fields.get("in_scope_note"),
        )
        self.config.brief_versions[self._brief_key(case_reference, version)] = brief
        return brief

    @tool
    def open_engagement_case(
        self,
        client_reference: str,
        engagement_title: str,
        change_reason: str,
        analysis_window_start: str,
        analysis_window_end: str,
        engagement_time_zone: str,
        dwell_capture_unit: Literal["minutes", "hours"],
        dwell_reporting_unit: Literal["minutes", "hours"],
        weight_unit: Literal["pounds", "kilograms"],
        distance_unit: Literal["miles", "kilometres"],
        terminal_scope: List[Dict[str, Union[str, int]]],
        reason_code_scope: List[Dict[str, Union[str, bool]]],
        deliverables: List[Dict[str, Union[str, int, None]]],
        in_scope_note: Optional[str] = None,
    ) -> dict:
        """Allocate the case reference every peer cites and issue brief version 1 in one act.

        The client must be active and have at least one active contact. The window must be
        ordered calendar dates, terminal and reason codes uppercase and unique with at most one
        'blank' category, units dimensionally compatible, and every deliverable due strictly
        after the desk clock. Nothing is created and no reference consumed on refusal.

        Args:
            client_reference: Active client the case is opened for, e.g. CLI-0001.
            engagement_title: Short description, e.g. Halverson Freight Q2 2026 crossdock dwell.
            change_reason: What the opening brief commits to, stored as version 1's reason.
            analysis_window_start: Inclusive first date, e.g. 2026-04-01.
            analysis_window_end: Inclusive last date, e.g. 2026-06-30.
            engagement_time_zone: IANA zone the window and due times are read in.
            dwell_capture_unit: minutes or hours, the source dwell unit.
            dwell_reporting_unit: minutes or hours, the unit the client reads.
            weight_unit: pounds or kilograms.
            distance_unit: miles or kilometres.
            terminal_scope: Objects {terminal_code, terminal_name, sequence}; at least one.
            reason_code_scope: Objects {reason_code, description, allows_blank}; at least one.
            deliverables: Objects {deliverable_code, format_code, quantity, due_local_date,
                due_local_time, due_time_zone, acceptance_note}; at least one.
            in_scope_note: Optional free statement of what the analysis covers.

        Returns:
            The case with case_reference, status open and current_brief_version 1, plus the issued
            brief with each deliverable's resolved due_utc and outside_workshop_hours flag.
        """
        client = self.config.clients.get(client_reference) if self._is_str(client_reference) else None
        if client is None:
            return self._err(
                "client_not_found", f"No client is registered as {client_reference!r}.", "client_reference"
            )
        if client.status != "active":
            return self._err(
                "client_archived",
                f"Client {client.client_reference} is archived; reactivate it before opening a case.",
                "client_reference",
            )
        has_active_contact = any(
            contact.client_reference == client.client_reference and contact.status == "active"
            for contact in self.config.contacts.values()
        )
        if not has_active_contact:
            return self._err(
                "no_active_contact",
                f"Client {client.client_reference} has no active contact; add one before opening a case.",
                "client_reference",
            )
        if not self._is_text(engagement_title):
            return self._err("invalid_engagement_title", "engagement_title must be non-blank.", "engagement_title")
        if not self._is_text(change_reason):
            return self._err("change_reason_required", "A stated change_reason is required.", "change_reason")
        if in_scope_note is not None and not self._is_str(in_scope_note):
            return self._err("invalid_in_scope_note", "in_scope_note must be a string.", "in_scope_note")
        fields, refusal = self._brief_fields(
            {
                "analysis_window_start": analysis_window_start,
                "analysis_window_end": analysis_window_end,
                "engagement_time_zone": engagement_time_zone,
                "dwell_capture_unit": dwell_capture_unit,
                "dwell_reporting_unit": dwell_reporting_unit,
                "weight_unit": weight_unit,
                "distance_unit": distance_unit,
                "terminal_scope": terminal_scope,
                "reason_code_scope": reason_code_scope,
                "deliverables": deliverables,
                "in_scope_note": in_scope_note,
            }
        )
        if refusal is not None:
            return refusal
        assert fields is not None
        fields["in_scope_note"] = in_scope_note
        year = _local_date(self._now_dt()).year
        reference = self._alloc(
            "case_seq", f"CASE-{year}-{{:04d}}", list(self.config.cases.keys())
        )
        now = self._now()
        case = EngagementCase(
            case_reference=reference,
            client_reference=client.client_reference,
            engagement_title=engagement_title,
            status="open",
            current_brief_version=1,
            opened_at=now,
            created_at=now,
            updated_at=now,
        )
        self.config.cases[reference] = case
        brief = self._issue_brief(reference, 1, fields, change_reason, None, None)
        self._new_event(
            reference,
            "case_opened",
            self._brief_key(reference, 1),
            reason=change_reason,
        )
        return {
            "success": True,
            "case": self._case_public(case),
            "brief": brief.model_dump(),
        }

    @tool
    def amend_case_brief(
        self,
        case_reference: str,
        change_reason: str,
        client_request_reference: Optional[str] = None,
        analysis_window_start: Optional[str] = None,
        analysis_window_end: Optional[str] = None,
        engagement_time_zone: Optional[str] = None,
        dwell_capture_unit: Optional[Literal["minutes", "hours"]] = None,
        dwell_reporting_unit: Optional[Literal["minutes", "hours"]] = None,
        weight_unit: Optional[Literal["pounds", "kilograms"]] = None,
        distance_unit: Optional[Literal["miles", "kilometres"]] = None,
        terminal_scope: Optional[List[Dict[str, Union[str, int]]]] = None,
        reason_code_scope: Optional[List[Dict[str, Union[str, bool]]]] = None,
        deliverables: Optional[List[Dict[str, Union[str, int, None]]]] = None,
        in_scope_note: Optional[str] = None,
    ) -> dict:
        """Issue brief version n+1 with a stated reason, never editing an earlier version.

        Unsupplied fields carry over from the current version. While the case has an open
        revision request, client_request_reference must name it; the amendment then marks that
        request addressed with addressed_by_brief_version and returns the case to open, or to
        awaiting_client when a valid delivery exists, once no open request remains. A supplied
        deliverable list replaces the previous list as a whole and every due instant must still
        be after the desk clock.

        Args:
            case_reference: Case whose brief is amended, e.g. CASE-2026-0001.
            change_reason: Why the brief changes; stored on the new version and the event.
            client_request_reference: RSP reference of the open request this amendment answers.
            analysis_window_start: New inclusive first date; omit to keep the current value.
            analysis_window_end: New inclusive last date; omit to keep the current value.
            engagement_time_zone: New IANA engagement zone; omit to keep the current value.
            dwell_capture_unit: minutes or hours; omit to keep the current value.
            dwell_reporting_unit: minutes or hours; omit to keep the current value.
            weight_unit: pounds or kilograms; omit to keep the current value.
            distance_unit: miles or kilometres; omit to keep the current value.
            terminal_scope: Replacement list of {terminal_code, terminal_name, sequence}.
            reason_code_scope: Replacement list of {reason_code, description, allows_blank}.
            deliverables: Replacement list of {deliverable_code, format_code, quantity,
                due_local_date, due_local_time, due_time_zone, acceptance_note}.
            in_scope_note: Replacement in-scope statement; omit to keep the current value.

        Returns:
            The case with the advanced current_brief_version, the newly issued immutable brief,
            and the client request it addressed when one was cited.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status in ("closed", "voided"):
            return self._err(
                "case_not_amendable",
                f"Case {case.case_reference} is {case.status}; its brief can no longer be amended.",
                "case_reference",
            )
        if not self._is_text(change_reason):
            return self._err("change_reason_required", "A stated change_reason is required.", "change_reason")
        current = self.config.brief_versions.get(self._brief_key(case.case_reference, case.current_brief_version))
        if current is None:
            return self._err(
                "brief_version_not_found",
                f"Case {case.case_reference} has no issued brief version {case.current_brief_version}.",
                "case_reference",
            )
        open_requests = self._open_requests(case.case_reference)
        cited: Optional[ClientResponse] = None
        if client_request_reference is not None:
            if not self._is_str(client_request_reference):
                return self._err(
                    "invalid_client_request_reference",
                    "client_request_reference must be an RSP reference string.",
                    "client_request_reference",
                )
            candidate = self.config.responses.get(client_request_reference)
            if (
                candidate is None
                or candidate.case_reference != case.case_reference
                or candidate.response_type != "revision_requested"
                or candidate.status != "open"
                or candidate.voided_at is not None
            ):
                return self._err(
                    "client_request_not_open",
                    f"{client_request_reference} is not an open revision request on {case.case_reference}.",
                    "client_request_reference",
                )
            cited = candidate
        elif open_requests:
            return self._err(
                "client_request_required",
                f"{case.case_reference} has open revision request {open_requests[0].response_reference}; "
                f"cite it as client_request_reference.",
                "client_request_reference",
            )
        source = {
            "analysis_window_start": current.analysis_window_start
            if analysis_window_start is None
            else analysis_window_start,
            "analysis_window_end": current.analysis_window_end
            if analysis_window_end is None
            else analysis_window_end,
            "engagement_time_zone": current.engagement_time_zone
            if engagement_time_zone is None
            else engagement_time_zone,
            "dwell_capture_unit": current.dwell_capture_unit
            if dwell_capture_unit is None
            else dwell_capture_unit,
            "dwell_reporting_unit": current.dwell_reporting_unit
            if dwell_reporting_unit is None
            else dwell_reporting_unit,
            "weight_unit": current.weight_unit if weight_unit is None else weight_unit,
            "distance_unit": current.distance_unit if distance_unit is None else distance_unit,
            "terminal_scope": [entry.model_dump() for entry in current.terminal_scope]
            if terminal_scope is None
            else terminal_scope,
            "reason_code_scope": [entry.model_dump() for entry in current.reason_code_scope]
            if reason_code_scope is None
            else reason_code_scope,
            "deliverables": [entry.model_dump() for entry in current.deliverables]
            if deliverables is None
            else deliverables,
            "in_scope_note": current.in_scope_note if in_scope_note is None else in_scope_note,
        }
        if in_scope_note is not None and not self._is_str(in_scope_note):
            return self._err("invalid_in_scope_note", "in_scope_note must be a string.", "in_scope_note")
        fields, refusal = self._brief_fields(source)
        if refusal is not None:
            return refusal
        assert fields is not None
        fields["in_scope_note"] = source["in_scope_note"]
        version = case.current_brief_version + 1
        brief = self._issue_brief(
            case.case_reference,
            version,
            fields,
            change_reason,
            case.current_brief_version,
            client_request_reference,
        )
        case.current_brief_version = version
        case.updated_at = self._now()
        self.config.cases[case.case_reference] = case
        case_changed: List[str] = ["current_brief_version"]
        if cited is not None:
            cited.status = "addressed"
            cited.addressed_by_brief_version = version
            cited.resolution_reason = change_reason
            self.config.responses[cited.response_reference] = cited
            self._new_event(
                case.case_reference,
                "request_resolved",
                cited.response_reference,
                reason=change_reason,
                changed_fields=["status", "addressed_by_brief_version"],
                peer_reference=cited.response_reference,
            )
            if case.status == "revision_requested" and not self._open_requests(case.case_reference):
                case.status = (
                    "awaiting_client" if self._valid_deliveries(case.case_reference) else "open"
                )
                case.updated_at = self._now()
                self.config.cases[case.case_reference] = case
                case_changed.append("status")
        self._new_event(
            case.case_reference,
            "brief_amended",
            self._brief_key(case.case_reference, version),
            reason=change_reason,
            changed_fields=case_changed,
            peer_reference=client_request_reference,
        )
        result = {
            "success": True,
            "case": self._case_public(case),
            "brief": brief.model_dump(),
        }
        if cited is not None:
            result["client_request"] = {
                "response_reference": cited.response_reference,
                "status": cited.status,
                "addressed_by_brief_version": cited.addressed_by_brief_version,
            }
        return result

    @tool
    def get_engagement_case(self, case_reference: str) -> dict:
        """Read one case with its current brief, deliveries, responses and brief history.

        Pure read. Peers use it to confirm the shared case reference, analysis window, terminal
        and reason-code scope, units and resolved due instants.

        Args:
            case_reference: Reference allocated by open_engagement_case, e.g. CASE-2026-0001.

        Returns:
            The case, the current brief in full with each deliverable's due_utc, every non-voided
            delivery acknowledgement, all client responses newest first, the brief version list
            and open_revision_requests count.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        brief = self.config.brief_versions.get(self._brief_key(case.case_reference, case.current_brief_version))
        versions = [
            version
            for key, version in self.config.brief_versions.items()
            if key.startswith(f"{case.case_reference}-v")
        ]
        versions.sort(key=lambda item: item.version)
        deliveries = [
            self._delivery_public(delivery) for delivery in self._valid_deliveries(case.case_reference)
        ]
        responses = [
            response
            for response in self.config.responses.values()
            if response.case_reference == case.case_reference and response.voided_at is None
        ]
        responses.sort(key=lambda item: item.response_reference, reverse=True)
        return {
            "case": self._case_public(case),
            "brief": brief.model_dump() if brief is not None else None,
            "brief_versions": [
                {
                    "version": item.version,
                    "created_at": item.created_at,
                    "change_reason": item.change_reason,
                    "supersedes_version": item.supersedes_version,
                }
                for item in versions
            ],
            "deliveries": deliveries,
            "responses": [self._response_public(item) for item in responses],
            "open_revision_requests": len(self._open_requests(case.case_reference)),
        }

    @tool
    def get_brief_version(self, case_reference: str, version: int) -> dict:
        """Read one exact brief version, including a superseded one, by case and version.

        Pure read. Shows what the engagement manager had committed at that point, so a change to
        the window, scope, units or due date is visible as a new version rather than an edit.

        Args:
            case_reference: Case the brief belongs to, e.g. CASE-2026-0001.
            version: Brief version number starting at 1.

        Returns:
            case_reference, is_current (false once a later version is issued) and the immutable
            brief with its resolved due_utc values and outside_workshop_hours flags.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if isinstance(version, bool):
            return self._err("invalid_version", "version must be an integer of at least 1.", "version")
        if isinstance(version, str):
            text = version.strip()
            if re.fullmatch(r"[0-9]+", text) is None:
                return self._err("invalid_version", "version must be an integer of at least 1.", "version")
            version = int(text)
        elif isinstance(version, float):
            if not version.is_integer():
                return self._err("invalid_version", "version must be an integer of at least 1.", "version")
            version = int(version)
        elif not isinstance(version, int):
            return self._err("invalid_version", "version must be an integer of at least 1.", "version")
        if version < 1:
            return self._err("invalid_version", "version must be an integer of at least 1.", "version")
        brief = self.config.brief_versions.get(self._brief_key(case.case_reference, version))
        if brief is None:
            return self._err(
                "brief_version_not_found",
                f"Case {case.case_reference} never issued brief version {version}.",
                "version",
            )
        return {
            "case_reference": case.case_reference,
            "is_current": version == case.current_brief_version,
            "brief": brief.model_dump(),
        }

    @tool
    def list_engagement_cases(
        self,
        client_reference: Optional[str] = None,
        status: Optional[
            Literal["open", "awaiting_client", "revision_requested", "accepted", "closed", "voided"]
        ] = None,
        opened_from: Optional[str] = None,
        opened_to: Optional[str] = None,
        due_from: Optional[str] = None,
        due_to: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Discover cases by client, status, open or due date range and free text.

        Pure read. Opened dates are compared in America/Chicago; due bounds are RFC 3339 instants
        matched against any deliverable of the current brief. Cases are newest first.

        Args:
            client_reference: Restrict to one client's cases.
            status: open, awaiting_client, revision_requested, accepted, closed or voided.
            opened_from: Inclusive earliest opened date, e.g. 2026-07-20.
            opened_to: Inclusive latest opened date, e.g. 2026-07-31.
            due_from: RFC 3339 instant; matches cases with a current deliverable due at or after it.
            due_to: RFC 3339 instant; matches cases with a current deliverable due at or before it.
            query: Case-insensitive substring of case_reference or engagement_title.
            limit: Page size 1-100; default 20.
            offset: Number of matching cases to skip; default 0.

        Returns:
            total, limit, offset and cases with case_reference, client_reference, engagement_title,
            status, current_brief_version, opened_at, next_due_utc and open_revision_requests.
        """
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return self._err("invalid_limit", "limit must be an integer between 1 and 100.", "limit")
        if not self._is_int(offset) or offset < 0:
            return self._err("invalid_offset", "offset must be an integer of at least 0.", "offset")
        if status is not None and status not in CASE_STATUSES:
            return self._err(
                "invalid_status", f"status must be one of {CASE_STATUSES}.", "status"
            )
        start_day = None
        if opened_from is not None:
            start_day = _parse_iso_date(opened_from)
            if start_day is None:
                return self._err(
                    "invalid_opened_from",
                    "opened_from must be a calendar date written as YYYY-MM-DD.",
                    "opened_from",
                )
        end_day = None
        if opened_to is not None:
            end_day = _parse_iso_date(opened_to)
            if end_day is None:
                return self._err(
                    "invalid_opened_to",
                    "opened_to must be a calendar date written as YYYY-MM-DD.",
                    "opened_to",
                )
        due_start = None
        if due_from is not None:
            due_start = _parse_instant(due_from)
            if due_start is None:
                return self._err(
                    "invalid_due_from", "due_from must be an RFC 3339 date-time with an offset.", "due_from"
                )
        due_end = None
        if due_to is not None:
            due_end = _parse_instant(due_to)
            if due_end is None:
                return self._err(
                    "invalid_due_to", "due_to must be an RFC 3339 date-time with an offset.", "due_to"
                )
        if query is not None and not self._is_str(query):
            return self._err("invalid_query", "query must be a string when supplied.", "query")
        needle = query.strip().lower() if self._is_str(query) else None
        matches: List[dict] = []
        for case in self.config.cases.values():
            if client_reference is not None and case.client_reference != client_reference:
                continue
            if status is not None and case.status != status:
                continue
            opened = _parse_instant(case.opened_at)
            opened_day = _local_date(opened) if opened is not None else None
            if start_day is not None and (opened_day is None or opened_day < start_day):
                continue
            if end_day is not None and (opened_day is None or opened_day > end_day):
                continue
            brief = self.config.brief_versions.get(
                self._brief_key(case.case_reference, case.current_brief_version)
            )
            due_instants: List[datetime] = []
            if brief is not None:
                for deliverable in brief.deliverables:
                    moment = _parse_instant(deliverable.due_utc)
                    if moment is not None:
                        due_instants.append(moment)
            if due_start is not None and not any(moment >= due_start for moment in due_instants):
                continue
            if due_end is not None and not any(moment <= due_end for moment in due_instants):
                continue
            if needle:
                haystack = [case.case_reference.lower(), case.engagement_title.lower()]
                if not any(needle in value for value in haystack):
                    continue
            matches.append(
                {
                    "case_reference": case.case_reference,
                    "client_reference": case.client_reference,
                    "engagement_title": case.engagement_title,
                    "status": case.status,
                    "current_brief_version": case.current_brief_version,
                    "opened_at": case.opened_at,
                    "next_due_utc": _iso_utc(min(due_instants)) if due_instants else None,
                    "open_revision_requests": len(self._open_requests(case.case_reference)),
                }
            )
        matches.sort(key=lambda item: (item["opened_at"], item["case_reference"]), reverse=True)
        total = len(matches)
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "cases": matches[offset : offset + limit],
        }

    @tool
    def record_delivery_acknowledgement(
        self,
        case_reference: str,
        deliverable_version_reference: str,
        recipient_contact_reference: str,
        delivered_at: str,
        method_code: Literal["email", "secure_link"],
        note: Optional[str] = None,
    ) -> dict:
        """Record that a named delivered artifact version reached a named client contact.

        This acknowledgement is the desk's only evidence of delivery and the precondition for
        accepting that version. Side effect: stores a DEL reference, moves an open case to
        awaiting_client and appends a delivery_acknowledged event.

        Args:
            case_reference: Case the delivery belongs to, e.g. CASE-2026-0001.
            deliverable_version_reference: Opaque peer reference, e.g. DLVR-2026-001; stored verbatim.
            recipient_contact_reference: Active contact of the case's client, e.g. CON-0001.
            delivered_at: RFC 3339 instant the artifact reached the recipient; between the case
                opened_at and the desk clock.
            method_code: email or secure_link.
            note: Optional delivery note, e.g. the message subject line.

        Returns:
            The delivery record with delivery_reference, delivered_at and method_code, plus
            case_status; cite that delivery_reference when voiding a mis-recorded delivery.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status in ("closed", "voided"):
            return self._err(
                "case_not_open_for_records",
                f"Case {case.case_reference} is {case.status}; it cannot receive new records.",
                "case_reference",
            )
        if not self._is_text(deliverable_version_reference):
            return self._err(
                "invalid_deliverable_version_reference",
                "deliverable_version_reference must be the peer's non-blank reference string.",
                "deliverable_version_reference",
            )
        if self._active_contact(recipient_contact_reference, case.client_reference) is None:
            return self._err(
                "invalid_recipient",
                f"{recipient_contact_reference} is not an active contact of the case's client.",
                "recipient_contact_reference",
            )
        moment = _parse_instant(delivered_at)
        if moment is None:
            return self._err(
                "invalid_delivered_at",
                "delivered_at must be an RFC 3339 date-time with an offset, e.g. "
                "2026-07-23T20:30:00+00:00.",
                "delivered_at",
            )
        opened = _parse_instant(case.opened_at)
        if opened is not None and moment < opened:
            return self._err(
                "delivered_at_before_case_open",
                f"delivered_at {_iso_utc(moment)} is earlier than the case opened_at {case.opened_at}.",
                "delivered_at",
            )
        if moment > self._now_dt():
            return self._err(
                "delivered_at_in_future",
                f"delivered_at {_iso_utc(moment)} is later than the desk clock {self._now()}.",
                "delivered_at",
            )
        if method_code not in DELIVERY_METHODS:
            return self._err(
                "invalid_method_code",
                f"method_code must be one of {DELIVERY_METHODS}.",
                "method_code",
            )
        if note is not None and not self._is_str(note):
            return self._err("invalid_note", "note must be a string when supplied.", "note")
        if self._ack_for_version(case.case_reference, deliverable_version_reference) is not None:
            return self._err(
                "duplicate_delivery",
                f"A valid delivery acknowledgement already exists on {case.case_reference} for "
                f"{deliverable_version_reference}; void it before re-recording.",
                "deliverable_version_reference",
            )
        reference = self._alloc("delivery_seq", "DEL-{:04d}", list(self.config.deliveries.keys()))
        delivery = DeliveryAcknowledgement(
            delivery_reference=reference,
            case_reference=case.case_reference,
            deliverable_version_reference=deliverable_version_reference,
            recipient_contact_reference=recipient_contact_reference,
            delivered_at=_iso_utc(moment),
            method_code=method_code,
            recorded_at=self._now(),
            note=note,
        )
        self.config.deliveries[reference] = delivery
        if case.status == "open":
            case.status = "awaiting_client"
            case.updated_at = self._now()
            self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "delivery_acknowledged",
            reference,
            changed_fields=["status"] if case.status == "awaiting_client" else [],
            peer_reference=deliverable_version_reference,
        )
        return {
            "success": True,
            "delivery": self._delivery_public(delivery),
            "case_status": case.status,
        }

    @tool
    def record_client_acceptance(
        self,
        case_reference: str,
        deliverable_version_reference: str,
        stated_by_contact_reference: str,
        stated_at: str,
        note: Optional[str] = None,
    ) -> dict:
        """Record the client's acceptance of one named delivered version, completing the case.

        A valid delivery acknowledgement for the same version must already exist and the client
        must state acceptance no earlier than that delivery. Acceptance is refused while an open
        revision request concerns that version. Side effect: stores an RSP reference and moves
        the case to accepted.

        Args:
            case_reference: Case the acceptance belongs to, e.g. CASE-2026-0001.
            deliverable_version_reference: The delivered version being accepted, e.g. DLVR-2026-001.
            stated_by_contact_reference: Active contact of the case's client who accepted.
            stated_at: RFC 3339 instant the client stated acceptance.
            note: Optional text, e.g. who signed off.

        Returns:
            The response record with response_reference, response_type accepted and status
            addressed, plus case_status accepted; read it back with get_engagement_case.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status in ("closed", "voided"):
            return self._err(
                "case_not_open_for_records",
                f"Case {case.case_reference} is {case.status}; it cannot receive new records.",
                "case_reference",
            )
        if not self._is_text(deliverable_version_reference):
            return self._err(
                "invalid_deliverable_version_reference",
                "deliverable_version_reference must be the peer's non-blank reference string.",
                "deliverable_version_reference",
            )
        acknowledgement = self._ack_for_version(case.case_reference, deliverable_version_reference)
        if acknowledgement is None:
            return self._err(
                "delivery_acknowledgement_missing",
                f"No valid delivery acknowledgement exists on {case.case_reference} for "
                f"{deliverable_version_reference}.",
                "deliverable_version_reference",
            )
        if self._active_contact(stated_by_contact_reference, case.client_reference) is None:
            return self._err(
                "invalid_contact",
                f"{stated_by_contact_reference} is not an active contact of the case's client.",
                "stated_by_contact_reference",
            )
        moment = _parse_instant(stated_at)
        if moment is None:
            return self._err(
                "invalid_stated_at",
                "stated_at must be an RFC 3339 date-time with an offset.",
                "stated_at",
            )
        delivered = _parse_instant(acknowledgement.delivered_at)
        if delivered is not None and moment < delivered:
            return self._err(
                "stated_at_before_delivery",
                f"stated_at {_iso_utc(moment)} is earlier than the acknowledgement's delivered_at "
                f"{acknowledgement.delivered_at}.",
                "stated_at",
            )
        if moment > self._now_dt():
            return self._err(
                "stated_at_in_future",
                f"stated_at {_iso_utc(moment)} is later than the desk clock {self._now()}.",
                "stated_at",
            )
        if note is not None and not self._is_str(note):
            return self._err("invalid_note", "note must be a string when supplied.", "note")
        for existing in self.config.responses.values():
            if (
                existing.case_reference == case.case_reference
                and existing.response_type == "accepted"
                and existing.voided_at is None
                and existing.deliverable_version_reference == deliverable_version_reference
            ):
                return self._err(
                    "acceptance_already_recorded",
                    f"{existing.response_reference} already records acceptance of "
                    f"{deliverable_version_reference}.",
                    "deliverable_version_reference",
                )
        for request in self._open_requests(case.case_reference):
            if request.deliverable_version_reference in (None, deliverable_version_reference):
                return self._err(
                    "open_revision_request_exists",
                    f"{request.response_reference} is still open against this version; resolve it before "
                    f"recording acceptance.",
                    "deliverable_version_reference",
                )
        reference = self._alloc("response_seq", "RSP-{:04d}", list(self.config.responses.keys()))
        response = ClientResponse(
            response_reference=reference,
            case_reference=case.case_reference,
            response_type="accepted",
            deliverable_version_reference=deliverable_version_reference,
            stated_by_contact_reference=stated_by_contact_reference,
            stated_at=_iso_utc(moment),
            received_at=self._now(),
            status="addressed",
            note=note,
        )
        self.config.responses[reference] = response
        case.status = "accepted"
        case.updated_at = self._now()
        self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "acceptance_recorded",
            reference,
            changed_fields=["status"],
            peer_reference=deliverable_version_reference,
        )
        return {
            "success": True,
            "response": self._response_public(response),
            "case_status": case.status,
        }

    @tool
    def record_client_revision_request(
        self,
        case_reference: str,
        stated_by_contact_reference: str,
        request_category: Literal["data_correction", "scope_change", "deadline_change", "other"],
        reason_text: str,
        stated_at: str,
        deliverable_version_reference: Optional[str] = None,
        affected_area: Optional[str] = None,
    ) -> dict:
        """Record a client revision request or mid-engagement correction and return its RSP reference.

        No prior delivery is required: the traffic manager may report a miscoding before anything
        is delivered. The request never edits a delivered artifact; peers cite the returned
        reference on a superseding dataset version or amended brief. Side effect: stores the
        response, moves the case to revision_requested when something has been delivered and
        appends a revision_requested event.

        Args:
            case_reference: Case the request concerns, e.g. CASE-2026-0001.
            stated_by_contact_reference: Active contact of the case's client who stated it.
            request_category: data_correction, scope_change, deadline_change or other.
            reason_text: The client's stated reason, recorded verbatim.
            stated_at: RFC 3339 instant the client stated the request.
            deliverable_version_reference: Optional delivered version being rejected.
            affected_area: Optional description, e.g. "Superior crossdock rows coded DUL".

        Returns:
            The response record with response_reference (status open), request_category and
            affected_area, plus case_status; cite response_reference as the client request.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status in ("closed", "voided"):
            return self._err(
                "case_not_open_for_records",
                f"Case {case.case_reference} is {case.status}; it cannot receive new records.",
                "case_reference",
            )
        if self._active_contact(stated_by_contact_reference, case.client_reference) is None:
            return self._err(
                "invalid_contact",
                f"{stated_by_contact_reference} is not an active contact of the case's client.",
                "stated_by_contact_reference",
            )
        if request_category not in REQUEST_CATEGORIES:
            return self._err(
                "invalid_request_category",
                f"request_category must be one of {REQUEST_CATEGORIES}.",
                "request_category",
            )
        if not self._is_text(reason_text):
            return self._err(
                "reason_text_required",
                "A revision request must carry the client's stated reason.",
                "reason_text",
            )
        if affected_area is not None and not self._is_str(affected_area):
            return self._err(
                "invalid_affected_area", "affected_area must be a string when supplied.", "affected_area"
            )
        moment = _parse_instant(stated_at)
        if moment is None:
            return self._err(
                "invalid_stated_at",
                "stated_at must be an RFC 3339 date-time with an offset.",
                "stated_at",
            )
        opened = _parse_instant(case.opened_at)
        if opened is not None and moment < opened:
            return self._err(
                "stated_at_before_case_open",
                f"stated_at {_iso_utc(moment)} is earlier than the case opened_at {case.opened_at}.",
                "stated_at",
            )
        if moment > self._now_dt():
            return self._err(
                "stated_at_in_future",
                f"stated_at {_iso_utc(moment)} is later than the desk clock {self._now()}.",
                "stated_at",
            )
        if deliverable_version_reference is not None:
            if not self._is_text(deliverable_version_reference):
                return self._err(
                    "invalid_deliverable_version_reference",
                    "deliverable_version_reference must be a non-blank reference string when supplied.",
                    "deliverable_version_reference",
                )
            acknowledgement = self._ack_for_version(case.case_reference, deliverable_version_reference)
            if acknowledgement is None:
                return self._err(
                    "delivery_acknowledgement_missing",
                    f"No valid delivery acknowledgement exists on {case.case_reference} for "
                    f"{deliverable_version_reference}.",
                    "deliverable_version_reference",
                )
            delivered = _parse_instant(acknowledgement.delivered_at)
            if delivered is not None and moment < delivered:
                return self._err(
                    "stated_at_before_delivery",
                    f"stated_at {_iso_utc(moment)} is earlier than the acknowledgement's delivered_at "
                    f"{acknowledgement.delivered_at}.",
                    "stated_at",
                )
        reference = self._alloc("response_seq", "RSP-{:04d}", list(self.config.responses.keys()))
        response = ClientResponse(
            response_reference=reference,
            case_reference=case.case_reference,
            response_type="revision_requested",
            deliverable_version_reference=deliverable_version_reference,
            stated_by_contact_reference=stated_by_contact_reference,
            stated_at=_iso_utc(moment),
            received_at=self._now(),
            request_category=request_category,
            reason_text=reason_text,
            affected_area=affected_area,
            status="open",
        )
        self.config.responses[reference] = response
        changed: List[str] = []
        if self._valid_deliveries(case.case_reference):
            if case.status != "revision_requested":
                case.status = "revision_requested"
                changed.append("status")
        case.updated_at = self._now()
        self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "revision_requested",
            reference,
            reason=reason_text,
            changed_fields=changed,
            peer_reference=reference,
        )
        return {
            "success": True,
            "response": self._response_public(response),
            "case_status": case.status,
        }

    @tool
    def resolve_client_request(
        self,
        case_reference: str,
        response_reference: str,
        resolution: Literal["addressed", "withdrawn"],
        resolution_reason: str,
        addressed_by_brief_version: Optional[int] = None,
    ) -> dict:
        """Close an open client revision request as addressed or withdrawn, keeping it readable.

        Use it when the fix was made outside the brief (a peer's superseding dataset version and
        rerun) or when the client retracts the request. Side effect: sets the request status and
        resolution reason, appends a request_resolved event, and returns a case still in
        revision_requested to open once no open request remains.

        Args:
            case_reference: Case the request belongs to, e.g. CASE-2026-0001.
            response_reference: RSP reference of the open revision request, e.g. RSP-0001.
            resolution: addressed or withdrawn.
            resolution_reason: What resolved or retracted the request, e.g. which rerun answered it.
            addressed_by_brief_version: Optional brief version that answered the request.

        Returns:
            The resolved response with status, addressed_by_brief_version and resolution_reason,
            plus case_status and open_revision_requests.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status == "voided":
            return self._err(
                "case_voided",
                f"Case {case.case_reference} is voided; its records can no longer be resolved.",
                "case_reference",
            )
        response = self.config.responses.get(response_reference) if self._is_str(response_reference) else None
        if response is None or response.case_reference != case.case_reference:
            return self._err(
                "response_not_found",
                f"No response {response_reference!r} exists on {case.case_reference}.",
                "response_reference",
            )
        if response.response_type != "revision_requested":
            return self._err(
                "response_not_a_revision_request",
                f"{response.response_reference} is an acceptance, not a revision request.",
                "response_reference",
            )
        if response.voided_at is not None:
            return self._err(
                "record_already_voided",
                f"{response.response_reference} was voided at {response.voided_at}.",
                "response_reference",
            )
        if response.status != "open":
            return self._err(
                "request_already_closed",
                f"{response.response_reference} is already {response.status}.",
                "response_reference",
            )
        if resolution not in ("addressed", "withdrawn"):
            return self._err(
                "invalid_resolution", "resolution must be addressed or withdrawn.", "resolution"
            )
        if not self._is_text(resolution_reason):
            return self._err(
                "resolution_reason_required",
                "A resolution_reason is required to close a client request.",
                "resolution_reason",
            )
        if addressed_by_brief_version is not None:
            if not self._is_int(addressed_by_brief_version) or addressed_by_brief_version < 1:
                return self._err(
                    "invalid_brief_version",
                    "addressed_by_brief_version must be an integer of at least 1.",
                    "addressed_by_brief_version",
                )
            if self._brief_key(case.case_reference, addressed_by_brief_version) not in self.config.brief_versions:
                return self._err(
                    "brief_version_not_found",
                    f"Case {case.case_reference} never issued brief version "
                    f"{addressed_by_brief_version}.",
                    "addressed_by_brief_version",
                )
        response.status = resolution
        response.resolution_reason = resolution_reason
        if addressed_by_brief_version is not None:
            response.addressed_by_brief_version = addressed_by_brief_version
        self.config.responses[response.response_reference] = response
        changed = ["status", "resolution_reason"]
        remaining = self._open_requests(case.case_reference)
        if case.status == "revision_requested" and not remaining:
            case.status = "open"
            changed.append("status_of_case")
        case.updated_at = self._now()
        self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "request_resolved",
            response.response_reference,
            reason=resolution_reason,
            changed_fields=changed,
            peer_reference=response.response_reference,
        )
        return {
            "success": True,
            "response": self._response_public(response),
            "case_status": case.status,
            "open_revision_requests": len(remaining),
        }

    @tool
    def void_client_record(
        self,
        case_reference: str,
        record_type: Literal["delivery_acknowledgement", "client_response"],
        record_reference: str,
        void_reason: Literal["mis_keyed", "wrong_recipient", "wrong_version", "duplicate_record", "other"],
        void_note: Optional[str] = None,
    ) -> dict:
        """Retire a mis-recorded delivery acknowledgement or client response with a stated reason.

        Nothing is deleted: the record keeps its values plus voided_at and void_reason, and a
        record_voided event is appended. Voiding an acknowledgement blocks new acceptance of that
        version until a valid one exists; an acceptance it supported stays readable. Voiding the
        acceptance a case rests on returns the case to awaiting_client, or open when no valid
        delivery remains, so a corrected acceptance can be recorded.

        Args:
            case_reference: Case the record belongs to, e.g. CASE-2026-0001.
            record_type: delivery_acknowledgement or client_response.
            record_reference: DEL-NNNN or RSP-NNNN of the record to retire.
            void_reason: mis_keyed, wrong_recipient, wrong_version, duplicate_record or other.
            void_note: Explanation; required when void_reason is other.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status == "voided":
            return self._err(
                "case_voided",
                f"Case {case.case_reference} is voided; its records can no longer be voided.",
                "case_reference",
            )
        if record_type not in ("delivery_acknowledgement", "client_response"):
            return self._err(
                "invalid_record_type",
                "record_type must be delivery_acknowledgement or client_response.",
                "record_type",
            )
        if void_reason not in RECORD_VOID_REASONS:
            return self._err(
                "invalid_void_reason", f"void_reason must be one of {RECORD_VOID_REASONS}.", "void_reason"
            )
        if void_reason == "other" and not self._is_text(void_note):
            return self._err(
                "void_note_required",
                "void_note is required when void_reason is other.",
                "void_note",
            )
        if void_note is not None and not self._is_str(void_note):
            return self._err("invalid_void_note", "void_note must be a string when supplied.", "void_note")
        now = self._now()
        if record_type == "delivery_acknowledgement":
            delivery = (
                self.config.deliveries.get(record_reference) if self._is_str(record_reference) else None
            )
            if delivery is None or delivery.case_reference != case.case_reference:
                return self._err(
                    "record_not_found",
                    f"No delivery acknowledgement {record_reference!r} exists on {case.case_reference}.",
                    "record_reference",
                )
            if delivery.voided_at is not None:
                return self._err(
                    "record_already_voided",
                    f"{delivery.delivery_reference} was already voided at {delivery.voided_at}.",
                    "record_reference",
                )
            delivery.voided_at = now
            delivery.void_reason = void_reason
            delivery.void_note = void_note
            self.config.deliveries[delivery.delivery_reference] = delivery
            self._new_event(
                case.case_reference,
                "record_voided",
                delivery.delivery_reference,
                reason=void_note or void_reason,
                changed_fields=["voided_at", "void_reason"],
                peer_reference=delivery.deliverable_version_reference,
            )
            return {
                "success": True,
                "record_type": "delivery_acknowledgement",
                "record": self._delivery_public(delivery),
                "case_status": case.status,
            }
        response = self.config.responses.get(record_reference) if self._is_str(record_reference) else None
        if response is None or response.case_reference != case.case_reference:
            return self._err(
                "record_not_found",
                f"No client response {record_reference!r} exists on {case.case_reference}.",
                "record_reference",
            )
        if response.voided_at is not None:
            return self._err(
                "record_already_voided",
                f"{response.response_reference} was already voided at {response.voided_at}.",
                "record_reference",
            )
        response.voided_at = now
        response.void_reason = void_reason
        response.void_note = void_note
        self.config.responses[response.response_reference] = response
        changed = ["voided_at", "void_reason"]
        if response.response_type == "accepted" and case.status in ("accepted", "closed"):
            case.status = "awaiting_client" if self._valid_deliveries(case.case_reference) else "open"
            if case.closed_at is not None:
                case.closed_at = None
                changed.append("closed_at")
            changed.append("status_of_case")
        elif response.response_type == "revision_requested" and response.status == "open":
            if not self._open_requests(case.case_reference) and case.status == "revision_requested":
                case.status = "open"
                changed.append("status_of_case")
        case.updated_at = now
        self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "record_voided",
            response.response_reference,
            reason=void_note or void_reason,
            changed_fields=changed,
            peer_reference=response.deliverable_version_reference,
        )
        return {
            "success": True,
            "record_type": "client_response",
            "record": self._response_public(response),
            "case_status": case.status,
        }

    @tool
    def close_engagement_case(self, case_reference: str, closure_note: Optional[str] = None) -> dict:
        """Close a completed case after the client has accepted the delivered version.

        Only an accepted case with no open revision request can be closed. Side effect: sets the
        case closed with closed_at, appends a case_closed event, and leaves every brief version,
        delivery and response readable.

        Args:
            case_reference: Case to close, e.g. CASE-2026-0001.
            closure_note: Optional closing statement stored on the event.

        Returns:
            The closed case with status closed and closed_at; read it back with
            get_engagement_case or list_engagement_cases.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status == "closed":
            return self._err(
                "case_already_closed", f"{case.case_reference} is already closed.", "case_reference"
            )
        if case.status == "voided":
            return self._err(
                "case_voided", f"{case.case_reference} is voided and cannot be closed.", "case_reference"
            )
        if case.status != "accepted":
            return self._err(
                "case_not_accepted",
                f"{case.case_reference} is {case.status}; only an accepted case can be closed.",
                "case_reference",
            )
        if closure_note is not None and not self._is_str(closure_note):
            return self._err("invalid_closure_note", "closure_note must be a string.", "closure_note")
        if self._open_requests(case.case_reference):
            return self._err(
                "open_revision_request_exists",
                f"{case.case_reference} still has an open revision request; resolve it before closing.",
                "case_reference",
            )
        now = self._now()
        case.status = "closed"
        case.closed_at = now
        case.updated_at = now
        self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "case_closed",
            case.case_reference,
            reason=closure_note,
            changed_fields=["status", "closed_at"],
        )
        return {"success": True, "case": self._case_public(case)}

    @tool
    def void_engagement_case(
        self,
        case_reference: str,
        void_reason_code: Literal["wrong_client", "duplicate_case", "withdrawn_by_client", "other"],
        void_note: str,
    ) -> dict:
        """Void a case opened against the wrong client, duplicated, or withdrawn by the client.

        The case keeps its reference and history but can no longer receive amendments, deliveries,
        responses, resolutions or closing. Side effect: sets status voided with closed_at, the void
        reason and note, and appends a case_voided event.

        Args:
            case_reference: Case to void, e.g. CASE-2026-0002.
            void_reason_code: wrong_client, duplicate_case, withdrawn_by_client or other.
            void_note: Required explanation of why the case is voided.

        Returns:
            The voided case with status voided, closed_at, void_reason_code and void_note; its
            brief versions and records stay readable through get_engagement_case.
        """
        case = self.config.cases.get(case_reference) if self._is_str(case_reference) else None
        if case is None:
            return self._err(
                "case_not_found", f"No case is registered as {case_reference!r}.", "case_reference"
            )
        if case.status == "voided":
            return self._err(
                "case_already_voided", f"{case.case_reference} is already voided.", "case_reference"
            )
        if void_reason_code not in CASE_VOID_REASONS:
            return self._err(
                "invalid_void_reason",
                f"void_reason_code must be one of {CASE_VOID_REASONS}.",
                "void_reason_code",
            )
        if not self._is_text(void_note):
            return self._err(
                "void_note_required", "A void_note explaining the void is required.", "void_note"
            )
        now = self._now()
        case.status = "voided"
        case.closed_at = now
        case.void_reason_code = void_reason_code
        case.void_note = void_note
        case.updated_at = now
        self.config.cases[case.case_reference] = case
        self._new_event(
            case.case_reference,
            "case_voided",
            case.case_reference,
            reason=void_note,
            changed_fields=["status", "closed_at", "void_reason_code", "void_note"],
        )
        return {"success": True, "case": self._case_public(case)}

    @tool
    def list_case_events(
        self,
        case_reference: Optional[str] = None,
        event_type: Optional[
            Literal[
                "client_created",
                "client_updated",
                "contact_created",
                "contact_updated",
                "case_opened",
                "brief_amended",
                "delivery_acknowledged",
                "acceptance_recorded",
                "revision_requested",
                "request_resolved",
                "record_voided",
                "case_closed",
                "case_voided",
            ]
        ] = None,
        include_desk_events: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the chronological audit of a case, or of the desk's client and contact writes.

        Pure read, oldest first. Each event carries the UTC instant, the America/Chicago rendering,
        the reason supplied, the changed fields and the peer reference involved.

        Args:
            case_reference: Case whose events are read; omit only when include_desk_events is true.
            event_type: Optional single event type such as brief_amended or record_voided.
            include_desk_events: When true, also return client_created, client_updated,
                contact_created and contact_updated events, which carry no case reference.
            limit: Page size 1-200; default 50.
            offset: Number of events to skip; default 0.

        Returns:
            total, limit, offset and events oldest first with event_reference, event_type,
            subject_reference, occurred_at, local_time, reason, changed_fields and peer_reference.
        """
        if not self._is_int(limit) or limit < 1 or limit > 200:
            return self._err("invalid_limit", "limit must be an integer between 1 and 200.", "limit")
        if not self._is_int(offset) or offset < 0:
            return self._err("invalid_offset", "offset must be an integer of at least 0.", "offset")
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._err(
                "invalid_event_type", f"event_type must be one of {EVENT_TYPES}.", "event_type"
            )
        if include_desk_events is not None and not isinstance(include_desk_events, bool):
            return self._err(
                "invalid_include_desk_events", "include_desk_events must be a boolean.", "include_desk_events"
            )
        if case_reference is None and not include_desk_events:
            return self._err(
                "case_reference_required",
                "Supply case_reference, or set include_desk_events true for client and contact events.",
                "case_reference",
            )
        if case_reference is not None:
            if not self._is_str(case_reference) or case_reference not in self.config.cases:
                return self._err(
                    "case_not_found",
                    f"No case is registered as {case_reference!r}.",
                    "case_reference",
                )
        selected: List[CaseEvent] = []
        for event in self.config.events.values():
            if case_reference is not None and event.case_reference != case_reference:
                continue
            if case_reference is None and event.case_reference is not None:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            selected.append(event)
        selected.sort(key=lambda item: (item.occurred_at, item.event_reference))
        total = len(selected)
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "events": [event.model_dump() for event in selected[offset : offset + limit]],
        }


TOOL_CLASS = BriefDesk
