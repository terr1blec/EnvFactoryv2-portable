"""MatterDesk — Clearwater Community Legal Clinic intake record.

The intake coordinator's matter-and-appointment record: client and matter
identifiers, court and case number, the scheduled appointment, the matter's
triggering event date, and the single packet version currently attached to the
matter with the date attached and the reason an earlier version is no longer
current.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference data (closed catalogs, fixed)
# ---------------------------------------------------------------------------

TIME_ZONE = "America/New_York"
LOCAL_OFFSET = timedelta(hours=-4)  # EDT in July 2026

COURTS: Dict[str, str] = {
    "FL-PINELLAS-CO-CIVIL": "Pinellas County Court, Civil Division, Clearwater",
    "FL-PINELLAS-CO-SMALL": "Pinellas County Court, Small Claims Division",
    "FL-6TH-CIRC-PINELLAS-CIVIL": (
        "Sixth Judicial Circuit Court in and for Pinellas County, Circuit Civil"
    ),
}

MATTER_TYPES = [
    "landlord_tenant_eviction_defense",
    "landlord_tenant_security_deposit",
    "consumer_debt_defense",
    "public_benefits_appeal",
    "family_law_dissolution",
    "housing_conditions_repair",
]

TRIGGER_EVENT_TYPES = [
    "service_of_summons_and_complaint",
    "service_of_notice_of_hearing",
    "entry_of_judgment_or_order",
    "receipt_of_agency_final_order",
    "date_of_notice_to_vacate",
]

SOURCE_DOCUMENT_KINDS = [
    "summons_and_complaint",
    "notice_of_hearing",
    "court_order",
    "agency_final_order",
]

APPOINTMENT_MODES = ["in_person", "phone", "video"]
CONFIRMATION_CHANNELS = ["phone", "sms", "email", "in_person"]
CONFIRMED_BY_PARTIES = ["client", "client_representative"]
LANGUAGES = ["English", "Spanish", "Haitian Creole"]
CONTACT_CHANNELS = ["phone", "sms", "email", "in_person"]

HEADER_CORRECTION_REASONS = [
    "data_entry_error",
    "papers_mismatch",
    "wrong_court",
    "wrong_case_number",
    "client_corrected",
    "duplicate_record",
]
TRIGGER_CORRECTION_REASONS = [
    "date_miskeyed",
    "type_miskeyed",
    "papers_mismatch",
    "received_date_miskeyed",
]
CANCELLATION_REASONS = [
    "client_request",
    "clinic_unavailable",
    "duplicate_appointment",
    "client_no_show",
    "matter_withdrawn",
]
APPOINTMENT_REVISION_REASONS = [
    "data_entry_error",
    "papers_mismatch",
    "client_corrected",
]
RESCHEDULE_REASONS = [
    "client_request",
    "clinic_unavailable",
    "duplicate_appointment",
]
ATTACHMENT_NOT_CURRENT_REASONS = [
    "superseded_by_later_version",
    "packet_version_withdrawn",
]
ATTACHMENT_WITHDRAWAL_REASONS = [
    "wrong_version_attached",
    "wrong_matter",
    "recorded_in_error",
    "packet_superseded_upstream",
]

APPOINTMENT_DAYS = ["Tuesday", "Thursday"]
GRID_TIMES = ["13:00", "13:30", "14:00", "14:30", "15:00", "15:30", "16:00"]
SLOT_MINUTES = 30
BUSINESS_OPEN = "09:00"
BUSINESS_CLOSE = "17:00"
BUSINESS_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
DOCKING_CUTOFF = "16:00"
DEFAULT_LOCATION = "Intake Room"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_date(value: str, field: str) -> date:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date")
    return parsed


def _normalize_name(value: str) -> str:
    """Normalize a party name for conflict screening."""
    return " ".join(ch for ch in value.lower().replace(".", " ").replace(",", " ").split())


def _normalize_case_number(value: str) -> str:
    """Uppercase and strip every non-alphanumeric character."""
    return "".join(ch for ch in value.upper() if ch.isalnum())


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the shared refusal envelope."""
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


class _StateError(Exception):
    """Internal control-flow error carrying a refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.envelope = _refusal(code, message, field)


# ---------------------------------------------------------------------------
# Nested value models
# ---------------------------------------------------------------------------


class ConflictScreening(BaseModel):
    result: Literal["clear", "possible_conflict"] = "clear"
    matched_client_reference: Optional[str] = None
    screened_business_date: str


class HeaderRevision(BaseModel):
    matter_reference: str
    revision_number: int
    changed_fields: List[str]
    previous_values: Dict[str, str]
    reason_code: str
    reason_note: str
    recorded_business_date: str
    recorded_at: str


class TriggerCorrection(BaseModel):
    previous_values: Dict[str, str]
    reason_code: str
    reason_note: str
    corrected_business_date: str


class AppointmentRevision(BaseModel):
    revision_number: int
    changed_fields: List[str]
    previous_values: Dict[str, str]
    reason_code: str
    reason_note: str
    recorded_business_date: str
    recorded_at: str


class Confirmation(BaseModel):
    channel: str
    confirmed_by: str
    confirmed_at: str
    identity_checked: bool
    papers_match_case_number: bool
    note: Optional[str] = None


class Cancellation(BaseModel):
    reason_code: str
    note: str
    cancelled_at: str


class AttachmentWithdrawal(BaseModel):
    reason_code: str
    note: str
    withdrawn_at: str


class SourceIndexRow(BaseModel):
    source_identifier: str
    source_version_number: int
    anchor_path: str
    verified_as_of_date: str


class MatterEvent(BaseModel):
    subject_type: str
    subject_reference: str
    event_type: str
    business_date: str
    occurred_at: str
    details: str


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------


class Client(BaseModel):
    client_reference: str
    first_name: str
    last_name: str
    date_of_birth: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    preferred_language: str = "English"
    contact_channel_preference: str = "phone"
    created_business_date: str
    created_at: str
    status: Literal["active"] = "active"


class Matter(BaseModel):
    matter_reference: str
    client_reference: str
    matter_type: str
    matter_caption: str
    court_code: str
    court_name: str
    case_number: str
    case_number_normalized: str
    opposing_party_name: str
    opened_business_date: str
    opened_at: str
    intake_status: Literal["open"] = "open"
    conflict_screening: ConflictScreening
    confirmed_business_date: Optional[str] = None
    header_revision_number: int = 0
    notes: Optional[str] = None


class TriggerEvent(BaseModel):
    trigger_event_reference: str
    matter_reference: str
    trigger_event_type: str
    trigger_event_date: str
    source_document_kind: str
    source_document_label: str
    received_business_date: str
    evidence_note: Optional[str] = None
    is_current: bool = True
    status: Literal["current", "superseded", "corrected"] = "current"
    superseded_by_reference: Optional[str] = None
    superseded_business_date: Optional[str] = None
    correction: Optional[TriggerCorrection] = None
    recorded_business_date: str
    recorded_at: str


class Appointment(BaseModel):
    appointment_reference: str
    matter_reference: str
    appointment_date: str
    start_time: str
    slot_minutes: int = 30
    mode: str
    location: str = DEFAULT_LOCATION
    status: Literal["scheduled", "confirmed", "cancelled"] = "scheduled"
    confirmation: Optional[Confirmation] = None
    cancellation: Optional[Cancellation] = None
    revision_number: int = 0
    revisions: List[AppointmentRevision] = Field(default_factory=list)
    created_business_date: str
    created_at: str


class MirroredPacketVersion(BaseModel):
    packet_reference: str
    version_number: int
    matter_reference: str
    currency_date: str
    source_index: List[SourceIndexRow] = Field(default_factory=list)
    verified_through_date: str
    issued_business_date: str
    issued_at: str
    peer_status: Literal["issued", "withdrawn"] = "issued"
    peer_withdrawal_reason: Optional[str] = None
    recorded_business_date: str
    recorded_at: str


class PacketAttachment(BaseModel):
    attachment_reference: str
    matter_reference: str
    packet_reference: str
    version_number: int
    currency_date: str
    source_index: List[SourceIndexRow] = Field(default_factory=list)
    attached_business_date: str
    attached_at: str
    withdrawal: Optional[AttachmentWithdrawal] = None
    note: Optional[str] = None


# ---------------------------------------------------------------------------
# Opening fixtures: Monday 20 July 2026, 10:00 local (14:00Z)
# ---------------------------------------------------------------------------

OPENING_STAMP = "2026-07-20T10:00:00-04:00"
OPENING_DATE = "2026-07-20"


def _opening_clients() -> Dict[str, Client]:
    return {
        "CL-2026-0148": Client(
            client_reference="CL-2026-0148",
            first_name="Marcus",
            last_name="Bell",
            date_of_birth=None,
            phone="727-555-0140",
            email=None,
            preferred_language="English",
            contact_channel_preference="phone",
            created_business_date=OPENING_DATE,
            created_at=OPENING_STAMP,
            status="active",
        )
    }


def _opening_matters() -> Dict[str, Matter]:
    return {
        "CCLC-2026-0412": Matter(
            matter_reference="CCLC-2026-0412",
            client_reference="CL-2026-0148",
            matter_type="landlord_tenant_eviction_defense",
            matter_caption="Bell v. Clearwater Grove Apartments LLC",
            court_code="FL-PINELLAS-CO-CIVIL",
            court_name=COURTS["FL-PINELLAS-CO-CIVIL"],
            case_number="26-004512-CO",
            case_number_normalized="26004512CO",
            opposing_party_name="Clearwater Grove Apartments LLC",
            opened_business_date=OPENING_DATE,
            opened_at=OPENING_STAMP,
            intake_status="open",
            conflict_screening=ConflictScreening(
                result="clear",
                matched_client_reference=None,
                screened_business_date=OPENING_DATE,
            ),
            confirmed_business_date=None,
            header_revision_number=0,
            notes=None,
        )
    }


def _opening_trigger_events() -> Dict[str, TriggerEvent]:
    return {
        "TEV-2026-0412-1": TriggerEvent(
            trigger_event_reference="TEV-2026-0412-1",
            matter_reference="CCLC-2026-0412",
            trigger_event_type="service_of_summons_and_complaint",
            trigger_event_date="2026-07-17",
            source_document_kind="summons_and_complaint",
            source_document_label="Summons / Notice of Action - Eviction",
            received_business_date=OPENING_DATE,
            evidence_note="Summons served 17 July 2026; clinic received the papers at intake.",
            is_current=True,
            status="current",
            superseded_by_reference=None,
            superseded_business_date=None,
            correction=None,
            recorded_business_date=OPENING_DATE,
            recorded_at=OPENING_STAMP,
        )
    }


def _opening_appointments() -> Dict[str, Appointment]:
    return {
        "APT-2026-0119": Appointment(
            appointment_reference="APT-2026-0119",
            matter_reference="CCLC-2026-0412",
            appointment_date="2026-07-23",
            start_time="14:00",
            slot_minutes=SLOT_MINUTES,
            mode="in_person",
            location=DEFAULT_LOCATION,
            status="scheduled",
            confirmation=None,
            cancellation=None,
            revision_number=0,
            revisions=[],
            created_business_date=OPENING_DATE,
            created_at=OPENING_STAMP,
        )
    }


def _opening_events() -> Dict[str, MatterEvent]:
    return {
        "EVT-000001": MatterEvent(
            subject_type="matter",
            subject_reference="CCLC-2026-0412",
            event_type="matter_opened",
            business_date=OPENING_DATE,
            occurred_at=OPENING_STAMP,
            details="Matter opened from the client's court papers at intake.",
        ),
        "EVT-000002": MatterEvent(
            subject_type="appointment",
            subject_reference="APT-2026-0119",
            event_type="appointment_scheduled",
            business_date=OPENING_DATE,
            occurred_at=OPENING_STAMP,
            details="Thursday 23 July 2026 14:00 Intake Room slot booked at intake.",
        ),
    }


class MatterDeskState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    client_seq: int = 148
    matter_seq: int = 412
    appointment_seq: int = 119
    event_seq: int = 2
    clients: Dict[str, Client] = Field(default_factory=_opening_clients)
    matters: Dict[str, Matter] = Field(default_factory=_opening_matters)
    header_revisions: Dict[str, HeaderRevision] = Field(default_factory=dict)
    trigger_events: Dict[str, TriggerEvent] = Field(default_factory=_opening_trigger_events)
    appointments: Dict[str, Appointment] = Field(default_factory=_opening_appointments)
    packet_versions: Dict[str, MirroredPacketVersion] = Field(default_factory=dict)
    attachments: Dict[str, PacketAttachment] = Field(default_factory=dict)
    events: Dict[str, MatterEvent] = Field(default_factory=_opening_events)


DATABASE_SCHEMA = [
    ConflictScreening,
    HeaderRevision,
    TriggerCorrection,
    AppointmentRevision,
    Confirmation,
    Cancellation,
    AttachmentWithdrawal,
    SourceIndexRow,
    MatterEvent,
    Client,
    Matter,
    TriggerEvent,
    Appointment,
    MirroredPacketVersion,
    PacketAttachment,
    MatterDeskState,
]

AUTHORING_POLICY = {
    "seed": [
        "/clients",
        "/matters",
        "/header_revisions",
        "/trigger_events",
        "/appointments",
        "/packet_versions",
        "/attachments",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/clients/*/client_reference",
        "/matters/*/matter_reference",
        "/appointments/*/appointment_reference",
        "/attachments/*/attachment_reference",
        "/trigger_events/*/trigger_event_reference",
    ],
    "collections": {
        "/clients": {
            "key": "client_reference",
            "counter": "/client_seq",
            "counter_prefix": "CL-",
            "counter_offset": 0,
        },
        "/matters": {
            "key": "matter_reference",
            "counter": "/matter_seq",
            "counter_prefix": "CCLC-",
            "counter_offset": 0,
        },
        "/appointments": {
            "key": "appointment_reference",
            "counter": "/appointment_seq",
            "counter_prefix": "APT-",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


def _require_text(value, field: str, allow_blank: bool = False) -> str:
    """Validate that a value is a string, optionally non-blank."""
    if not isinstance(value, str):
        raise _StateError("invalid_type", f"{field} must be a string", field)
    if not allow_blank and not value.strip():
        raise _StateError("blank_value", f"{field} must not be blank", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    """Validate a JSON integer (booleans are not integers)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise _StateError("invalid_type", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _StateError("invalid_value", f"{field} must be at least {minimum}", field)
    return value


def _require_bool(value, field: str) -> bool:
    """Validate a JSON boolean."""
    if not isinstance(value, bool):
        raise _StateError("invalid_type", f"{field} must be a boolean", field)
    return value


def _require_catalog(value, allowed: List[str], field: str) -> str:
    """Validate a closed-catalog string value."""
    _require_text(value, field)
    if value not in allowed:
        raise _StateError(
            "invalid_catalog_value",
            f"{field} must be one of " + ", ".join(allowed),
            field,
        )
    return value


def _att_suffix(reference: str) -> int:
    """Trailing numeric component of an attachment reference."""
    tail = reference.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


class MatterDesk:
    """Clearwater Community Legal Clinic intake record (matters, appointments, packets)."""

    def __init__(self, config: dict):
        self.config = MatterDeskState(**config)

    # -- clock ---------------------------------------------------------

    def _now(self) -> datetime:
        try:
            moment = datetime.fromisoformat(self.config.current_time)
        except (TypeError, ValueError):
            raise _StateError("invalid_clock", "current_time is not an ISO 8601 timestamp")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment

    def _local_now(self) -> datetime:
        return self._now().astimezone(timezone(LOCAL_OFFSET))

    def _stamp(self) -> str:
        return self._local_now().replace(microsecond=0).isoformat()

    def _business_date(self) -> str:
        return self._local_now().date().isoformat()

    def _year(self) -> int:
        return self._local_now().date().year

    def _guard(self, operation):
        """Run a write atomically: any refusal restores the previous state."""
        snapshot = self.config.model_copy(deep=True)
        try:
            return operation()
        except _StateError as exc:
            self.config = snapshot
            return exc.envelope
        except ValueError as exc:
            self.config = snapshot
            return _refusal("invalid_request", str(exc))

    # -- lookups -------------------------------------------------------

    def _client(self, reference: str) -> Client:
        _require_text(reference, "client_reference")
        client = self.config.clients.get(reference)
        if client is None:
            raise _StateError(
                "client_not_found",
                f"no client with reference {reference}",
                "client_reference",
            )
        return client

    def _matter(self, reference: str) -> Matter:
        _require_text(reference, "matter_reference")
        matter = self.config.matters.get(reference)
        if matter is None:
            raise _StateError(
                "matter_not_found",
                f"no matter with reference {reference}",
                "matter_reference",
            )
        return matter

    def _open_matter(self, reference: str) -> Matter:
        matter = self._matter(reference)
        if matter.intake_status != "open":
            raise _StateError(
                "matter_not_open",
                f"matter {matter.matter_reference} is not open",
                "matter_reference",
            )
        return matter

    def _appointment(self, reference: str) -> Appointment:
        _require_text(reference, "appointment_reference")
        appointment = self.config.appointments.get(reference)
        if appointment is None:
            raise _StateError(
                "appointment_not_found",
                f"no appointment with reference {reference}",
                "appointment_reference",
            )
        return appointment

    def _attachment(self, reference: str) -> PacketAttachment:
        _require_text(reference, "attachment_reference")
        attachment = self.config.attachments.get(reference)
        if attachment is None:
            raise _StateError(
                "attachment_not_found",
                f"no packet attachment with reference {reference}",
                "attachment_reference",
            )
        return attachment

    def _versions_for(self, matter_reference: str) -> List[MirroredPacketVersion]:
        rows = [
            version
            for version in self.config.packet_versions.values()
            if version.matter_reference == matter_reference
        ]
        rows.sort(key=lambda version: (version.packet_reference, version.version_number))
        return rows

    def _highest_issued(
        self, matter_reference: str, packet_reference: Optional[str] = None
    ) -> Optional[MirroredPacketVersion]:
        rows = [v for v in self._versions_for(matter_reference) if v.peer_status == "issued"]
        if packet_reference is not None:
            rows = [v for v in rows if v.packet_reference == packet_reference]
        if not rows:
            return None
        return max(rows, key=lambda version: version.version_number)

    def _attachments_for(self, matter_reference: str) -> List[PacketAttachment]:
        rows = [
            attachment
            for attachment in self.config.attachments.values()
            if attachment.matter_reference == matter_reference
        ]
        rows.sort(
            key=lambda attachment: (
                attachment.attached_at,
                _att_suffix(attachment.attachment_reference),
            )
        )
        return rows

    def _effective_attachment(self, matter_reference: str) -> Optional[PacketAttachment]:
        """The attachment that currently stands, or the latest one when none computes current."""
        rows = self._attachments_for(matter_reference)
        if not rows:
            return None
        for row in reversed(rows):
            if self._attachment_view(row)["status"] == "current":
                return row
        return rows[-1]

    def _trigger_events_for(self, matter_reference: str) -> List[TriggerEvent]:
        rows = [
            event
            for event in self.config.trigger_events.values()
            if event.matter_reference == matter_reference
        ]
        rows.sort(key=lambda event: (event.recorded_at, event.trigger_event_reference))
        return rows

    def _current_trigger_event(self, matter_reference: str) -> Optional[TriggerEvent]:
        for event in self._trigger_events_for(matter_reference):
            if event.is_current:
                return event
        return None

    def _appointments_for(self, matter_reference: str) -> List[Appointment]:
        rows = [
            appointment
            for appointment in self.config.appointments.values()
            if appointment.matter_reference == matter_reference
        ]
        rows.sort(
            key=lambda appointment: (
                appointment.appointment_date,
                appointment.start_time,
                appointment.appointment_reference,
            )
        )
        return rows

    def _next_appointment(self, matter_reference: str) -> Optional[Appointment]:
        today = self._business_date()
        for appointment in self._appointments_for(matter_reference):
            if appointment.status in ("scheduled", "confirmed") and appointment.appointment_date >= today:
                return appointment
        return None

    def _add_event(
        self, subject_type: str, subject_reference: str, event_type: str, details: str
    ) -> None:
        self.config.event_seq += 1
        key = f"EVT-{self.config.event_seq:06d}"
        self.config.events[key] = MatterEvent(
            subject_type=subject_type,
            subject_reference=subject_reference,
            event_type=event_type,
            business_date=self._business_date(),
            occurred_at=self._stamp(),
            details=details,
        )

    # -- serializers ---------------------------------------------------

    def _client_dict(self, client: Client) -> dict:
        return {
            "client_reference": client.client_reference,
            "first_name": client.first_name,
            "last_name": client.last_name,
            "date_of_birth": client.date_of_birth,
            "phone": client.phone,
            "email": client.email,
            "preferred_language": client.preferred_language,
            "contact_channel_preference": client.contact_channel_preference,
            "created_business_date": client.created_business_date,
            "created_at": client.created_at,
            "status": client.status,
        }

    def _index_rows(self, rows: List[SourceIndexRow]) -> List[dict]:
        return [
            {
                "source_identifier": row.source_identifier,
                "source_version_number": row.source_version_number,
                "anchor_path": row.anchor_path,
                "verified_as_of_date": row.verified_as_of_date,
            }
            for row in rows
        ]

    def _trigger_dict(self, event: TriggerEvent) -> dict:
        return {
            "trigger_event_reference": event.trigger_event_reference,
            "matter_reference": event.matter_reference,
            "trigger_event_type": event.trigger_event_type,
            "trigger_event_date": event.trigger_event_date,
            "source_document_kind": event.source_document_kind,
            "source_document_label": event.source_document_label,
            "received_business_date": event.received_business_date,
            "evidence_note": event.evidence_note,
            "is_current": event.is_current,
            "status": event.status,
            "superseded_by_reference": event.superseded_by_reference,
            "superseded_business_date": event.superseded_business_date,
            "correction": (
                None
                if event.correction is None
                else {
                    "previous_values": dict(event.correction.previous_values),
                    "reason_code": event.correction.reason_code,
                    "reason_note": event.correction.reason_note,
                    "corrected_business_date": event.correction.corrected_business_date,
                }
            ),
            "recorded_business_date": event.recorded_business_date,
            "recorded_at": event.recorded_at,
        }

    def _appointment_dict(self, appointment: Appointment) -> dict:
        return {
            "appointment_reference": appointment.appointment_reference,
            "matter_reference": appointment.matter_reference,
            "appointment_date": appointment.appointment_date,
            "start_time": appointment.start_time,
            "slot_minutes": appointment.slot_minutes,
            "mode": appointment.mode,
            "location": appointment.location,
            "status": appointment.status,
            "confirmation": (
                None
                if appointment.confirmation is None
                else {
                    "channel": appointment.confirmation.channel,
                    "confirmed_by": appointment.confirmation.confirmed_by,
                    "confirmed_at": appointment.confirmation.confirmed_at,
                    "identity_checked": appointment.confirmation.identity_checked,
                    "papers_match_case_number": appointment.confirmation.papers_match_case_number,
                    "note": appointment.confirmation.note,
                }
            ),
            "cancellation": (
                None
                if appointment.cancellation is None
                else {
                    "reason_code": appointment.cancellation.reason_code,
                    "note": appointment.cancellation.note,
                    "cancelled_at": appointment.cancellation.cancelled_at,
                }
            ),
            "revision_number": appointment.revision_number,
            "revisions": [
                {
                    "revision_number": row.revision_number,
                    "changed_fields": list(row.changed_fields),
                    "previous_values": dict(row.previous_values),
                    "reason_code": row.reason_code,
                    "reason_note": row.reason_note,
                    "recorded_business_date": row.recorded_business_date,
                    "recorded_at": row.recorded_at,
                }
                for row in appointment.revisions
            ],
            "created_business_date": appointment.created_business_date,
            "created_at": appointment.created_at,
        }

    def _version_dict(self, version: MirroredPacketVersion) -> dict:
        return {
            "packet_reference": version.packet_reference,
            "version_number": version.version_number,
            "matter_reference": version.matter_reference,
            "currency_date": version.currency_date,
            "source_index": self._index_rows(version.source_index),
            "verified_through_date": version.verified_through_date,
            "issued_business_date": version.issued_business_date,
            "issued_at": version.issued_at,
            "peer_status": version.peer_status,
            "peer_withdrawal_reason": version.peer_withdrawal_reason,
            "recorded_business_date": version.recorded_business_date,
            "recorded_at": version.recorded_at,
        }

    def _attachment_view(self, attachment: PacketAttachment) -> dict:
        """Compute an attachment's effective status from the mirrored versions."""
        status = "current"
        reason_code = None
        reason_text = None
        superseded_by = None
        reason_date = None

        versions = [
            version
            for version in self._versions_for(attachment.matter_reference)
            if version.packet_reference == attachment.packet_reference
        ]
        attached = None
        for version in versions:
            if version.version_number == attachment.version_number:
                attached = version
        highest = None
        for version in versions:
            if version.peer_status == "issued":
                if highest is None or version.version_number > highest.version_number:
                    highest = version

        if attachment.withdrawal is not None:
            status = "withdrawn"
            reason_code = attachment.withdrawal.reason_code
            reason_text = (
                f"Attachment withdrawn on {attachment.withdrawal.withdrawn_at} "
                f"for {attachment.withdrawal.reason_code}: {attachment.withdrawal.note}"
            )
        elif attached is not None and attached.peer_status == "withdrawn":
            status = "not_current"
            reason_code = "packet_version_withdrawn"
            reason_date = attached.recorded_business_date
            reason_text = (
                f"PacketDesk withdrew version {attached.version_number} on "
                f"{attached.recorded_business_date}"
                + (
                    f": {attached.peer_withdrawal_reason}"
                    if attached.peer_withdrawal_reason
                    else ""
                )
                + "."
            )
        elif highest is not None and highest.version_number > attachment.version_number:
            status = "not_current"
            reason_code = "superseded_by_later_version"
            superseded_by = highest.version_number
            reason_date = highest.recorded_business_date
            reason_text = (
                f"PacketDesk issued version {highest.version_number} on "
                f"{highest.recorded_business_date}; version {attachment.version_number} "
                f"is no longer current until version {highest.version_number} is attached."
            )
        elif highest is None:
            status = "not_current"
            reason_code = "packet_version_withdrawn"
            reason_date = attachment.attached_business_date
            reason_text = (
                f"No issued version of {attachment.packet_reference} is recorded; "
                f"version {attachment.version_number} cannot stand as current."
            )

        return {
            "attachment_reference": attachment.attachment_reference,
            "matter_reference": attachment.matter_reference,
            "packet_reference": attachment.packet_reference,
            "version_number": attachment.version_number,
            "currency_date": attachment.currency_date,
            "source_index": self._index_rows(attachment.source_index),
            "attached_business_date": attachment.attached_business_date,
            "attached_at": attachment.attached_at,
            "status": status,
            "not_current_reason_code": reason_code,
            "not_current_reason_text": reason_text,
            "superseded_by_version_number": superseded_by,
            "not_current_business_date": reason_date,
            "withdrawal": (
                None
                if attachment.withdrawal is None
                else {
                    "reason_code": attachment.withdrawal.reason_code,
                    "note": attachment.withdrawal.note,
                    "withdrawn_at": attachment.withdrawal.withdrawn_at,
                }
            ),
            "note": attachment.note,
        }

    def _matter_full(self, matter: Matter) -> dict:
        client = self.config.clients.get(matter.client_reference)
        revisions = [
            row
            for row in self.config.header_revisions.values()
            if row.matter_reference == matter.matter_reference
        ]
        revisions.sort(key=lambda row: row.revision_number, reverse=True)
        triggers = self._trigger_events_for(matter.matter_reference)
        triggers.reverse()
        attachments = self._attachments_for(matter.matter_reference)
        attachments.reverse()
        versions = self._versions_for(matter.matter_reference)
        return {
            "matter_reference": matter.matter_reference,
            "client": (
                None
                if client is None
                else {
                    "client_reference": client.client_reference,
                    "first_name": client.first_name,
                    "last_name": client.last_name,
                    "preferred_language": client.preferred_language,
                    "contact_channel_preference": client.contact_channel_preference,
                }
            ),
            "client_reference": matter.client_reference,
            "matter_type": matter.matter_type,
            "matter_caption": matter.matter_caption,
            "court_code": matter.court_code,
            "court_name": matter.court_name,
            "case_number": matter.case_number,
            "case_number_normalized": matter.case_number_normalized,
            "opposing_party_name": matter.opposing_party_name,
            "opened_business_date": matter.opened_business_date,
            "opened_at": matter.opened_at,
            "intake_status": matter.intake_status,
            "conflict_screening": {
                "result": matter.conflict_screening.result,
                "matched_client_reference": matter.conflict_screening.matched_client_reference,
                "screened_business_date": matter.conflict_screening.screened_business_date,
            },
            "confirmed_business_date": matter.confirmed_business_date,
            "header_revision_number": matter.header_revision_number,
            "notes": matter.notes,
            "header_revisions": [
                {
                    "revision_number": row.revision_number,
                    "changed_fields": list(row.changed_fields),
                    "previous_values": dict(row.previous_values),
                    "reason_code": row.reason_code,
                    "reason_note": row.reason_note,
                    "recorded_business_date": row.recorded_business_date,
                    "recorded_at": row.recorded_at,
                }
                for row in revisions
            ],
            "trigger_events": [self._trigger_dict(event) for event in triggers],
            "appointments": [
                self._appointment_dict(row)
                for row in self._appointments_for(matter.matter_reference)
            ],
            "packet_versions": [self._version_dict(version) for version in versions],
            "attachments": [self._attachment_view(row) for row in attachments],
            "events": [
                {
                    "event_type": event.event_type,
                    "subject_type": event.subject_type,
                    "subject_reference": event.subject_reference,
                    "business_date": event.business_date,
                    "occurred_at": event.occurred_at,
                    "details": event.details,
                }
                for event in sorted(
                    self.config.events.values(),
                    key=lambda event: (event.occurred_at, event.subject_reference),
                )
                if event.subject_reference == matter.matter_reference
                or event.subject_reference
                in {row.appointment_reference for row in self._appointments_for(matter.matter_reference)}
                or event.subject_reference
                in {row.attachment_reference for row in self._attachments_for(matter.matter_reference)}
                or event.subject_reference
                in {
                    f"{version.packet_reference}-v{version.version_number}"
                    for version in self._versions_for(matter.matter_reference)
                }
            ],
        }

    # -- discovery -----------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the clinic clock and the closed catalogs every other tool draws from.

        Args:
            None.

        Returns:
            Dict with current_time (ISO 8601 with offset), business_date, time_zone,
            business_hours, appointment_days, appointment_window, slot_minutes,
            docketing_cutoff and catalogs (courts, matter_types, trigger_event_types,
            source_document_kinds, appointment_modes, confirmation_channels,
            confirmed_by_parties, languages, contact_channels, reason_codes).
        """
        return {
            "current_time": self._local_now().replace(microsecond=0).isoformat(),
            "business_date": self._business_date(),
            "time_zone": TIME_ZONE,
            "business_hours": {
                "open": BUSINESS_OPEN,
                "close": BUSINESS_CLOSE,
                "days": list(BUSINESS_DAYS),
            },
            "appointment_days": list(APPOINTMENT_DAYS),
            "appointment_window": {"start": "13:00", "end": "16:30"},
            "slot_minutes": SLOT_MINUTES,
            "docketing_cutoff": DOCKING_CUTOFF,
            "catalogs": {
                "courts": [
                    {"court_code": code, "court_name": name}
                    for code, name in COURTS.items()
                ],
                "matter_types": list(MATTER_TYPES),
                "trigger_event_types": list(TRIGGER_EVENT_TYPES),
                "source_document_kinds": list(SOURCE_DOCUMENT_KINDS),
                "appointment_modes": list(APPOINTMENT_MODES),
                "confirmation_channels": list(CONFIRMATION_CHANNELS),
                "confirmed_by_parties": list(CONFIRMED_BY_PARTIES),
                "languages": list(LANGUAGES),
                "contact_channels": list(CONTACT_CHANNELS),
                "reason_codes": {
                    "header_correction": list(HEADER_CORRECTION_REASONS),
                    "trigger_correction": list(TRIGGER_CORRECTION_REASONS),
                    "cancellation": list(CANCELLATION_REASONS),
                    "appointment_revision": list(APPOINTMENT_REVISION_REASONS),
                    "reschedule": list(RESCHEDULE_REASONS),
                    "attachment_not_current": list(ATTACHMENT_NOT_CURRENT_REASONS),
                    "attachment_withdrawal": list(ATTACHMENT_WITHDRAWAL_REASONS),
                },
            },
        }

    @tool
    def create_client(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        preferred_language: Optional[str] = None,
        contact_channel_preference: Optional[str] = None,
    ) -> dict:
        """Record the person the clinic is helping and mint the client_reference open_matter needs.

        Args:
            first_name: Client's given name; required and non-blank.
            last_name: Client's family name; required and non-blank.
            date_of_birth: Local calendar date YYYY-MM-DD; omit when not supplied.
            phone: Contact phone number as given; omit when unknown.
            email: Contact email address; omit when unknown.
            preferred_language: English, Spanish or Haitian Creole; defaults to English.
            contact_channel_preference: phone, sms, email or in_person; defaults to phone.

        Returns:
            The stored client record including client_reference, created_business_date and
            created_at; a refusal envelope when a name is blank or a catalog value is unknown.
        """
        return self._guard(
            lambda: self._create_client(
                first_name,
                last_name,
                date_of_birth,
                phone,
                email,
                preferred_language,
                contact_channel_preference,
            )
        )

    def _create_client(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: Optional[str],
        phone: Optional[str],
        email: Optional[str],
        preferred_language: Optional[str],
        contact_channel_preference: Optional[str],
    ) -> dict:
        _require_text(first_name, "first_name")
        _require_text(last_name, "last_name")
        birth = None
        if date_of_birth is not None:
            _require_text(date_of_birth, "date_of_birth")
            birth = _parse_date(date_of_birth, "date_of_birth").isoformat()
        for value, field in ((phone, "phone"), (email, "email")):
            if value is not None:
                _require_text(value, field, allow_blank=True)
        language = "English" if preferred_language is None else _require_catalog(
            preferred_language, LANGUAGES, "preferred_language"
        )
        channel = "phone" if contact_channel_preference is None else _require_catalog(
            contact_channel_preference, CONTACT_CHANNELS, "contact_channel_preference"
        )

        year = self._year()
        sequence = self.config.client_seq
        while True:
            sequence += 1
            reference = f"CL-{year}-{sequence:04d}"
            if reference not in self.config.clients:
                break
        self.config.client_seq = sequence

        client = Client(
            client_reference=reference,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=birth,
            phone=phone,
            email=email,
            preferred_language=language,
            contact_channel_preference=channel,
            created_business_date=self._business_date(),
            created_at=self._stamp(),
            status="active",
        )
        self.config.clients[reference] = client
        self._add_event("client", reference, "client_created", "Client record created at intake.")
        return self._client_dict(client)

    @tool
    def list_matters(
        self,
        matter_reference: Optional[str] = None,
        client_reference: Optional[str] = None,
        client_name: Optional[str] = None,
        case_number: Optional[str] = None,
        court_code: Optional[str] = None,
        intake_status: Optional[str] = None,
        appointment_date: Optional[str] = None,
        packet_state: Optional[
            Literal["none_recorded", "recorded_not_attached", "current", "not_current"]
        ] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Search the intake queue by client, matter, case number, court, appointment date or packet state.

        Args:
            matter_reference: Exact clinic matter reference, e.g. CCLC-2026-0412.
            client_reference: Exact client reference, e.g. CL-2026-0148.
            client_name: Case-insensitive substring of the client's first, last or full name.
            case_number: Court case number as printed; compared after uppercasing and
                stripping punctuation.
            court_code: Exact court code from get_reference_data.
            intake_status: Matter intake status; open is the only value stored.
            appointment_date: Local date YYYY-MM-DD; matches matters holding a scheduled or
                confirmed appointment that day.
            packet_state: none_recorded, recorded_not_attached, current or not_current.
            limit: Page size 1-100; defaults to 25.
            offset: Rows to skip; defaults to 0.

        Returns:
            Dict with count (total matches), limit, offset and items, each item carrying
            matter_reference, client_name, court_code, case_number, next_appointment,
            packet_state, current_packet_version and highest_issued_version.
        """
        return self._guard(
            lambda: self._list_matters(
                matter_reference,
                client_reference,
                client_name,
                case_number,
                court_code,
                intake_status,
                appointment_date,
                packet_state,
                limit,
                offset,
            )
        )

    def _list_matters(
        self,
        matter_reference: Optional[str],
        client_reference: Optional[str],
        client_name: Optional[str],
        case_number: Optional[str],
        court_code: Optional[str],
        intake_status: Optional[str],
        appointment_date: Optional[str],
        packet_state: Optional[str],
        limit: Optional[int],
        offset: Optional[int],
    ) -> dict:
        page_size = 25 if limit is None else _require_int(limit, "limit", 1)
        if page_size > 100:
            raise _StateError("invalid_value", "limit must be 1-100", "limit")
        skip = 0 if offset is None else _require_int(offset, "offset", 0)
        if packet_state is not None:
            _require_catalog(
                packet_state,
                ["none_recorded", "recorded_not_attached", "current", "not_current"],
                "packet_state",
            )
        wanted_case = None
        if case_number is not None:
            _require_text(case_number, "case_number")
            wanted_case = _normalize_case_number(case_number)
        wanted_date = None
        if appointment_date is not None:
            _require_text(appointment_date, "appointment_date")
            wanted_date = _parse_date(appointment_date, "appointment_date").isoformat()
        name_filter = None
        if client_name is not None:
            _require_text(client_name, "client_name")
            name_filter = client_name.strip().lower()

        items = []
        for reference in sorted(self.config.matters):
            matter = self.config.matters[reference]
            client = self.config.clients.get(matter.client_reference)
            full_name = "" if client is None else f"{client.first_name} {client.last_name}"
            if matter_reference is not None and matter.matter_reference != matter_reference:
                continue
            if client_reference is not None and matter.client_reference != client_reference:
                continue
            if court_code is not None and matter.court_code != court_code:
                continue
            if intake_status is not None and matter.intake_status != intake_status:
                continue
            if wanted_case is not None and matter.case_number_normalized != wanted_case:
                continue
            if name_filter is not None and name_filter not in full_name.lower():
                continue
            if wanted_date is not None:
                held = any(
                    row.appointment_date == wanted_date and row.status in ("scheduled", "confirmed")
                    for row in self._appointments_for(matter.matter_reference)
                )
                if not held:
                    continue
            state = self._packet_state(matter.matter_reference)
            if packet_state is not None and state != packet_state:
                continue
            effective = self._effective_attachment(matter.matter_reference)
            current_version = None
            if effective is not None and self._attachment_view(effective)["status"] == "current":
                current_version = effective.version_number
            highest = self._highest_issued(matter.matter_reference)
            upcoming = self._next_appointment(matter.matter_reference)
            items.append(
                {
                    "matter_reference": matter.matter_reference,
                    "client_reference": matter.client_reference,
                    "client_name": full_name,
                    "matter_type": matter.matter_type,
                    "court_code": matter.court_code,
                    "case_number": matter.case_number,
                    "intake_status": matter.intake_status,
                    "next_appointment": (
                        None
                        if upcoming is None
                        else {
                            "appointment_reference": upcoming.appointment_reference,
                            "appointment_date": upcoming.appointment_date,
                            "start_time": upcoming.start_time,
                            "status": upcoming.status,
                        }
                    ),
                    "packet_state": state,
                    "current_packet_version": current_version,
                    "highest_issued_version": None if highest is None else highest.version_number,
                }
            )
        total = len(items)
        window = items[skip : skip + page_size]
        return {"count": total, "limit": page_size, "offset": skip, "items": window}

    def _packet_state(self, matter_reference: str) -> str:
        versions = self._versions_for(matter_reference)
        if not versions:
            return "none_recorded"
        attachments = self._attachments_for(matter_reference)
        if not attachments:
            return "recorded_not_attached"
        effective = self._effective_attachment(matter_reference)
        if effective is not None and self._attachment_view(effective)["status"] == "current":
            return "current"
        return "not_current"

    @tool
    def get_matter(self, matter_reference: str) -> dict:
        """Read one matter in full: client, court, trigger events, appointments and packet records.

        Args:
            matter_reference: Clinic matter reference to read, e.g. CCLC-2026-0412.

        Returns:
            The matter record with client, court and case number, header_revisions newest-first,
            trigger_events newest-first with is_current, appointments with confirmation and
            revisions, packet_versions ascending, attachments newest-first with computed status
            and not-current reason, plus the event trail.
        """
        return self._guard(lambda: self._matter_full(self._matter(matter_reference)))

    # -- shared domain rules -------------------------------------------

    def _conflict_match(self, opposing_party_name: str) -> Optional[str]:
        """Return the client_reference of an active client whose name matches the opposing party."""
        target = _normalize_name(opposing_party_name)
        target_tokens = target.split()
        for reference in sorted(self.config.clients):
            client = self.config.clients[reference]
            if client.status != "active":
                continue
            candidate = _normalize_name(f"{client.first_name} {client.last_name}")
            if not candidate:
                continue
            if candidate == target:
                return reference
            candidate_tokens = candidate.split()
            shorter, longer = (
                (candidate_tokens, target_tokens)
                if len(candidate_tokens) <= len(target_tokens)
                else (target_tokens, candidate_tokens)
            )
            if len(shorter) >= 2 and all(token in longer for token in shorter):
                return reference
        return None

    def _duplicate_matter(
        self, court_code: str, normalized_case_number: str, exclude: Optional[str] = None
    ) -> Optional[Matter]:
        """Find another open matter on the same court and normalized case number."""
        for reference in sorted(self.config.matters):
            matter = self.config.matters[reference]
            if matter.matter_reference == exclude:
                continue
            if matter.intake_status != "open":
                continue
            if (
                matter.court_code == court_code
                and matter.case_number_normalized == normalized_case_number
            ):
                return matter
        return None

    def _check_trigger_dates(self, trigger_date: str, received_date: str) -> None:
        """Validate the trigger date against the clinic clock and the received date."""
        today = self._business_date()
        if trigger_date > today:
            raise _StateError(
                "trigger_date_in_future",
                f"trigger_event_date {trigger_date} is after the clinic business date {today}",
                "trigger_event_date",
            )
        if received_date < trigger_date or received_date > today:
            raise _StateError(
                "received_date_out_of_range",
                f"received_business_date must fall between {trigger_date} and {today}",
                "received_business_date",
            )

    def _next_trigger_suffix(self, matter_reference: str) -> int:
        taken = set(self.config.trigger_events)
        suffix = 0
        while True:
            suffix += 1
            candidate = self._trigger_reference(matter_reference, suffix)
            if candidate not in taken:
                return suffix

    def _trigger_reference(self, matter_reference: str, suffix: int) -> str:
        parts = matter_reference.split("-")
        if len(parts) >= 3:
            return f"TEV-{parts[1]}-{parts[2]}-{suffix}"
        return f"TEV-{matter_reference}-{suffix}"

    def _slot_taken(
        self, appointment_date: str, start_time: str, ignore: Optional[str] = None
    ) -> Optional[Appointment]:
        """Find a live appointment holding the single Intake Room slot."""
        for reference in sorted(self.config.appointments):
            appointment = self.config.appointments[reference]
            if appointment.appointment_reference == ignore:
                continue
            if appointment.status not in ("scheduled", "confirmed"):
                continue
            if appointment.appointment_date != appointment_date:
                continue
            if appointment.location != DEFAULT_LOCATION:
                continue
            if appointment.start_time == start_time:
                return appointment
        return None

    def _client_overlap(
        self,
        client_reference: str,
        appointment_date: str,
        start_time: str,
        ignore: Optional[str] = None,
    ) -> Optional[Appointment]:
        """Find another live appointment for the same client at the same time."""
        for reference in sorted(self.config.appointments):
            appointment = self.config.appointments[reference]
            if appointment.appointment_reference == ignore:
                continue
            if appointment.status not in ("scheduled", "confirmed"):
                continue
            if appointment.appointment_date != appointment_date:
                continue
            if appointment.start_time != start_time:
                continue
            matter = self.config.matters.get(appointment.matter_reference)
            if matter is not None and matter.client_reference == client_reference:
                return appointment
        return None

    def _check_slot(
        self,
        client_reference: str,
        appointment_date: str,
        start_time: str,
        ignore: Optional[str] = None,
    ) -> None:
        """Apply the Tuesday/Thursday grid, the single room and the client overlap rules."""
        _require_text(appointment_date, "appointment_date")
        parsed = _parse_date(appointment_date, "appointment_date")
        if parsed.isoformat() != appointment_date:
            raise _StateError(
                "invalid_date", "appointment_date must be YYYY-MM-DD", "appointment_date"
            )
        if parsed.strftime("%A") not in APPOINTMENT_DAYS:
            raise _StateError(
                "appointment_day_invalid",
                f"appointment_date {appointment_date} is a {parsed.strftime('%A')}; "
                "appointments are booked Tuesday or Thursday only",
                "appointment_date",
            )
        _require_text(start_time, "start_time")
        if start_time not in GRID_TIMES:
            raise _StateError(
                "start_time_off_grid",
                "start_time must be on the 30-minute grid from 13:00 through 16:00",
                "start_time",
            )
        local_now = self._local_now()
        slot_start = datetime(
            parsed.year,
            parsed.month,
            parsed.day,
            int(start_time[:2]),
            int(start_time[3:]),
            tzinfo=timezone(LOCAL_OFFSET),
        )
        if slot_start < local_now:
            raise _StateError(
                "slot_in_past",
                f"the slot {appointment_date} {start_time} has already started",
                "appointment_date",
            )
        held = self._slot_taken(appointment_date, start_time, ignore)
        if held is not None:
            raise _StateError(
                "slot_unavailable",
                f"the Intake Room slot {appointment_date} {start_time} is already held by "
                f"{held.appointment_reference}",
                "start_time",
            )
        overlap = self._client_overlap(client_reference, appointment_date, start_time, ignore)
        if overlap is not None:
            raise _StateError(
                "client_double_booked",
                f"the client already holds {overlap.appointment_reference} at "
                f"{appointment_date} {start_time}",
                "start_time",
            )

    # -- intake writes --------------------------------------------------

    @tool
    def open_matter(
        self,
        client_reference: str,
        matter_type: str,
        court_code: str,
        case_number: str,
        matter_caption: str,
        opposing_party_name: str,
        trigger_event_type: str,
        trigger_event_date: str,
        source_document_kind: str,
        source_document_label: str,
        received_business_date: str,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Open the clinic matter from the client's court papers, minting its matter_reference.

        Also records the first current trigger event (the date DocketDesk reads), runs the
        conflict screen against active clients and the duplicate court + case-number check.

        Args:
            client_reference: Existing client, e.g. CL-2026-0148.
            matter_type: Catalog matter type, e.g. landlord_tenant_eviction_defense.
            court_code: Catalog court code, e.g. FL-PINELLAS-CO-CIVIL.
            case_number: Case number exactly as printed, e.g. 26-004512-CO.
            matter_caption: Caption of the case as the clinic records it.
            opposing_party_name: Opposing party as printed; screened against active clients.
            trigger_event_type: Catalog trigger event type, e.g. service_of_summons_and_complaint.
            trigger_event_date: Local calendar date YYYY-MM-DD the clock starts; not after today.
            source_document_kind: Catalog document kind, e.g. summons_and_complaint.
            source_document_label: Document title exactly as printed on the papers.
            received_business_date: Local date YYYY-MM-DD the clinic received the papers.
            evidence_note: Note on what the papers show; the papers are not stored.

        Returns:
            The stored matter exactly as get_matter reports it, including matter_reference and the
            current trigger_event_reference; a refusal envelope when the client, a catalog value,
            the duplicate case number, the conflict screen or a date fails.
        """
        return self._guard(
            lambda: self._open_matter_write(
                client_reference,
                matter_type,
                court_code,
                case_number,
                matter_caption,
                opposing_party_name,
                trigger_event_type,
                trigger_event_date,
                source_document_kind,
                source_document_label,
                received_business_date,
                evidence_note,
            )
        )

    def _open_matter_write(
        self,
        client_reference: str,
        matter_type: str,
        court_code: str,
        case_number: str,
        matter_caption: str,
        opposing_party_name: str,
        trigger_event_type: str,
        trigger_event_date: str,
        source_document_kind: str,
        source_document_label: str,
        received_business_date: str,
        evidence_note: Optional[str],
    ) -> dict:
        self._client(client_reference)
        _require_catalog(matter_type, MATTER_TYPES, "matter_type")
        _require_catalog(court_code, list(COURTS), "court_code")
        _require_text(case_number, "case_number")
        _require_text(matter_caption, "matter_caption")
        _require_text(opposing_party_name, "opposing_party_name")
        _require_catalog(trigger_event_type, TRIGGER_EVENT_TYPES, "trigger_event_type")
        _require_catalog(source_document_kind, SOURCE_DOCUMENT_KINDS, "source_document_kind")
        _require_text(source_document_label, "source_document_label")
        _require_text(trigger_event_date, "trigger_event_date")
        _require_text(received_business_date, "received_business_date")
        if evidence_note is not None:
            _require_text(evidence_note, "evidence_note", allow_blank=True)
        trigger_date = _parse_date(trigger_event_date, "trigger_event_date").isoformat()
        received = _parse_date(received_business_date, "received_business_date").isoformat()
        self._check_trigger_dates(trigger_date, received)

        normalized = _normalize_case_number(case_number)
        if not normalized:
            raise _StateError(
                "invalid_value",
                "case_number must contain at least one letter or digit",
                "case_number",
            )
        duplicate = self._duplicate_matter(court_code, normalized)
        if duplicate is not None:
            raise _StateError(
                "duplicate_open_matter",
                f"an open matter already exists on this court and case number: "
                f"{duplicate.matter_reference}",
                "case_number",
            )
        matched = self._conflict_match(opposing_party_name)
        if matched is not None:
            raise _StateError(
                "conflict_screening_match",
                f"opposing party matches an active client: {matched}; refer the case instead "
                "of opening it",
                "opposing_party_name",
            )

        year = self._year()
        sequence = self.config.matter_seq
        while True:
            sequence += 1
            matter_reference = f"CCLC-{year}-{sequence:04d}"
            if matter_reference not in self.config.matters:
                break
        self.config.matter_seq = sequence

        stamp = self._stamp()
        today = self._business_date()
        matter = Matter(
            matter_reference=matter_reference,
            client_reference=client_reference,
            matter_type=matter_type,
            matter_caption=matter_caption,
            court_code=court_code,
            court_name=COURTS[court_code],
            case_number=case_number,
            case_number_normalized=normalized,
            opposing_party_name=opposing_party_name,
            opened_business_date=today,
            opened_at=stamp,
            intake_status="open",
            conflict_screening=ConflictScreening(
                result="clear",
                matched_client_reference=None,
                screened_business_date=today,
            ),
            confirmed_business_date=None,
            header_revision_number=0,
            notes=None,
        )
        self.config.matters[matter_reference] = matter

        suffix = self._next_trigger_suffix(matter_reference)
        event_reference = self._trigger_reference(matter_reference, suffix)
        self.config.trigger_events[event_reference] = TriggerEvent(
            trigger_event_reference=event_reference,
            matter_reference=matter_reference,
            trigger_event_type=trigger_event_type,
            trigger_event_date=trigger_date,
            source_document_kind=source_document_kind,
            source_document_label=source_document_label,
            received_business_date=received,
            evidence_note=evidence_note,
            is_current=True,
            status="current",
            superseded_by_reference=None,
            superseded_business_date=None,
            correction=None,
            recorded_business_date=today,
            recorded_at=stamp,
        )
        self._add_event(
            "matter",
            matter_reference,
            "matter_opened",
            f"Matter opened from {source_document_label} with trigger event "
            f"{trigger_event_type} on {trigger_date}.",
        )
        return self._matter_full(matter)

    @tool
    def correct_matter_header(
        self,
        matter_reference: str,
        reason_code: str,
        reason_note: str,
        client_reference: Optional[str] = None,
        court_code: Optional[str] = None,
        case_number: Optional[str] = None,
        matter_caption: Optional[str] = None,
        opposing_party_name: Optional[str] = None,
        matter_type: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed identifying field on a matter with an append-only revision.

        Re-runs the duplicate court + case-number check and the active-client conflict screen on
        the corrected values; the matter_reference never changes.

        Args:
            matter_reference: Matter to correct, e.g. CCLC-2026-0412.
            reason_code: data_entry_error, papers_mismatch, wrong_court, wrong_case_number,
                client_corrected or duplicate_record.
            reason_note: Explanation of the repair; required and non-blank.
            client_reference: Corrected client reference; must exist. Omit to leave unchanged.
            court_code: Corrected catalog court code. Omit to leave unchanged.
            case_number: Corrected case number as printed. Omit to leave unchanged.
            matter_caption: Corrected caption. Omit to leave unchanged.
            opposing_party_name: Corrected opposing party; re-screened. Omit to leave unchanged.
            matter_type: Corrected catalog matter type. Omit to leave unchanged.

        Returns:
            The updated matter as get_matter reports it, with the new revision newest-first in
            header_revisions; a refusal envelope when nothing differs, a catalog value or the
            duplicate check or conflict screen fails.
        """
        return self._guard(
            lambda: self._correct_matter_header(
                matter_reference,
                reason_code,
                reason_note,
                client_reference,
                court_code,
                case_number,
                matter_caption,
                opposing_party_name,
                matter_type,
            )
        )

    def _correct_matter_header(
        self,
        matter_reference: str,
        reason_code: str,
        reason_note: str,
        client_reference: Optional[str],
        court_code: Optional[str],
        case_number: Optional[str],
        matter_caption: Optional[str],
        opposing_party_name: Optional[str],
        matter_type: Optional[str],
    ) -> dict:
        matter = self._open_matter(matter_reference)
        _require_catalog(reason_code, HEADER_CORRECTION_REASONS, "reason_code")
        _require_text(reason_note, "reason_note")

        supplied: Dict[str, object] = {}
        if client_reference is not None:
            self._client(client_reference)
            supplied["client_reference"] = client_reference
        if court_code is not None:
            _require_catalog(court_code, list(COURTS), "court_code")
            supplied["court_code"] = court_code
        if case_number is not None:
            _require_text(case_number, "case_number")
            supplied["case_number"] = case_number
        if matter_caption is not None:
            _require_text(matter_caption, "matter_caption")
            supplied["matter_caption"] = matter_caption
        if opposing_party_name is not None:
            _require_text(opposing_party_name, "opposing_party_name")
            supplied["opposing_party_name"] = opposing_party_name
        if matter_type is not None:
            _require_catalog(matter_type, MATTER_TYPES, "matter_type")
            supplied["matter_type"] = matter_type

        if not supplied:
            raise _StateError(
                "no_change_supplied",
                "supply at least one of client_reference, court_code, case_number, "
                "matter_caption, opposing_party_name or matter_type",
            )

        previous_values: Dict[str, str] = {}
        changed_fields: List[str] = []
        for field in (
            "client_reference",
            "court_code",
            "case_number",
            "matter_caption",
            "opposing_party_name",
            "matter_type",
        ):
            if field not in supplied:
                continue
            current = getattr(matter, field)
            if supplied[field] == current:
                continue
            previous_values[field] = current
            changed_fields.append(field)

        if not changed_fields:
            raise _StateError(
                "no_change_supplied",
                "every supplied value already matches the stored matter",
            )

        new_court = supplied.get("court_code", matter.court_code)
        new_case = supplied.get("case_number", matter.case_number)
        normalized = _normalize_case_number(str(new_case))
        if not normalized:
            raise _StateError(
                "invalid_value",
                "case_number must contain at least one letter or digit",
                "case_number",
            )
        if "court_code" in changed_fields or "case_number" in changed_fields:
            duplicate = self._duplicate_matter(str(new_court), normalized, matter.matter_reference)
            if duplicate is not None:
                raise _StateError(
                    "duplicate_open_matter",
                    f"an open matter already exists on this court and case number: "
                    f"{duplicate.matter_reference}",
                    "case_number",
                )
        new_opposing = supplied.get("opposing_party_name", matter.opposing_party_name)
        if "client_reference" in changed_fields or "opposing_party_name" in changed_fields:
            matched = self._conflict_match(str(new_opposing))
            if matched is not None:
                raise _StateError(
                    "conflict_screening_match",
                    f"opposing party matches an active client: {matched}; refer the case instead "
                    "of correcting it",
                    "opposing_party_name",
                )

        for field in changed_fields:
            setattr(matter, field, supplied[field])
        matter.court_name = COURTS[str(new_court)]
        matter.case_number_normalized = normalized
        matter.conflict_screening = ConflictScreening(
            result="clear",
            matched_client_reference=None,
            screened_business_date=self._business_date(),
        )
        matter.header_revision_number += 1
        revision_number = matter.header_revision_number
        self.config.header_revisions[f"{matter.matter_reference}-{revision_number}"] = HeaderRevision(
            matter_reference=matter.matter_reference,
            revision_number=revision_number,
            changed_fields=changed_fields,
            previous_values=previous_values,
            reason_code=reason_code,
            reason_note=reason_note,
            recorded_business_date=self._business_date(),
            recorded_at=self._stamp(),
        )
        self._add_event(
            "matter",
            matter.matter_reference,
            "header_corrected",
            f"Header revision {revision_number} changed {', '.join(changed_fields)} "
            f"for {reason_code}.",
        )
        return self._matter_full(matter)

    @tool
    def record_trigger_event(
        self,
        matter_reference: str,
        trigger_event_type: str,
        trigger_event_date: str,
        source_document_kind: str,
        source_document_label: str,
        received_business_date: str,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Add a later trigger event for a matter, superseding the earlier one that stays readable.

        Args:
            matter_reference: Open matter receiving the later event, e.g. CCLC-2026-0412.
            trigger_event_type: Catalog trigger event type, e.g. service_of_notice_of_hearing.
            trigger_event_date: Local calendar date YYYY-MM-DD; not after today and later than
                the current event's date.
            source_document_kind: Catalog document kind, e.g. notice_of_hearing.
            source_document_label: Document title exactly as printed.
            received_business_date: Local date YYYY-MM-DD the clinic received the papers; between
                the event date and today inclusive.
            evidence_note: Note on what the papers show.

        Returns:
            Dict with trigger_event (the new current event, as get_matter reports it) and
            superseded_trigger_event_reference; a refusal envelope when the matter is not open, a
            catalog value is unknown or a date fails.
        """
        return self._guard(
            lambda: self._record_trigger_event(
                matter_reference,
                trigger_event_type,
                trigger_event_date,
                source_document_kind,
                source_document_label,
                received_business_date,
                evidence_note,
            )
        )

    def _record_trigger_event(
        self,
        matter_reference: str,
        trigger_event_type: str,
        trigger_event_date: str,
        source_document_kind: str,
        source_document_label: str,
        received_business_date: str,
        evidence_note: Optional[str],
    ) -> dict:
        matter = self._open_matter(matter_reference)
        _require_catalog(trigger_event_type, TRIGGER_EVENT_TYPES, "trigger_event_type")
        _require_catalog(source_document_kind, SOURCE_DOCUMENT_KINDS, "source_document_kind")
        _require_text(source_document_label, "source_document_label")
        _require_text(trigger_event_date, "trigger_event_date")
        _require_text(received_business_date, "received_business_date")
        if evidence_note is not None:
            _require_text(evidence_note, "evidence_note", allow_blank=True)
        trigger_date = _parse_date(trigger_event_date, "trigger_event_date").isoformat()
        received = _parse_date(received_business_date, "received_business_date").isoformat()
        self._check_trigger_dates(trigger_date, received)

        current = self._current_trigger_event(matter.matter_reference)
        if current is not None and trigger_date <= current.trigger_event_date:
            raise _StateError(
                "trigger_date_not_later",
                f"trigger_event_date must be later than the current trigger event date "
                f"{current.trigger_event_date}",
                "trigger_event_date",
            )

        suffix = self._next_trigger_suffix(matter.matter_reference)
        reference = self._trigger_reference(matter.matter_reference, suffix)
        stamp = self._stamp()
        today = self._business_date()
        event = TriggerEvent(
            trigger_event_reference=reference,
            matter_reference=matter.matter_reference,
            trigger_event_type=trigger_event_type,
            trigger_event_date=trigger_date,
            source_document_kind=source_document_kind,
            source_document_label=source_document_label,
            received_business_date=received,
            evidence_note=evidence_note,
            is_current=True,
            status="current",
            superseded_by_reference=None,
            superseded_business_date=None,
            correction=None,
            recorded_business_date=today,
            recorded_at=stamp,
        )
        self.config.trigger_events[reference] = event
        superseded_reference = None
        if current is not None:
            current.is_current = False
            current.status = "superseded"
            current.superseded_by_reference = reference
            current.superseded_business_date = today
            superseded_reference = current.trigger_event_reference
        self._add_event(
            "matter",
            matter.matter_reference,
            "trigger_event_recorded",
            f"Trigger event {trigger_event_type} on {trigger_date} recorded as {reference}"
            + (
                f", superseding {superseded_reference}."
                if superseded_reference is not None
                else "."
            ),
        )
        return {
            "trigger_event": self._trigger_dict(event),
            "superseded_trigger_event_reference": superseded_reference,
        }

    @tool
    def correct_trigger_event(
        self,
        trigger_event_reference: str,
        reason_code: str,
        reason_note: str,
        trigger_event_type: Optional[str] = None,
        trigger_event_date: Optional[str] = None,
        source_document_kind: Optional[str] = None,
        source_document_label: Optional[str] = None,
        received_business_date: Optional[str] = None,
        evidence_note: Optional[str] = None,
    ) -> dict:
        """Fix a mis-keyed value on a matter's current trigger event, keeping the original readable.

        The event keeps its reference and stays current; status becomes corrected and a correction
        block records the replaced values. A superseded event is never edited.

        Args:
            trigger_event_reference: Current trigger event reference, e.g. TEV-2026-0412-1.
            reason_code: date_miskeyed, type_miskeyed, papers_mismatch or received_date_miskeyed.
            reason_note: Explanation of the correction; required and non-blank.
            trigger_event_type: Corrected catalog trigger event type; omit to leave unchanged.
            trigger_event_date: Corrected local date YYYY-MM-DD, not after today; omit to leave
                unchanged.
            source_document_kind: Corrected catalog document kind; omit to leave unchanged.
            source_document_label: Corrected document title as printed; omit to leave unchanged.
            received_business_date: Corrected received date YYYY-MM-DD; omit to leave unchanged.
            evidence_note: Corrected evidence note; omit to leave unchanged.

        Returns:
            The corrected trigger event with its correction block; a refusal envelope when the event
            is not current, nothing differs, a catalog value is unknown or a date fails.
        """
        return self._guard(
            lambda: self._correct_trigger_event(
                trigger_event_reference,
                reason_code,
                reason_note,
                trigger_event_type,
                trigger_event_date,
                source_document_kind,
                source_document_label,
                received_business_date,
                evidence_note,
            )
        )

    def _correct_trigger_event(
        self,
        trigger_event_reference: str,
        reason_code: str,
        reason_note: str,
        trigger_event_type: Optional[str],
        trigger_event_date: Optional[str],
        source_document_kind: Optional[str],
        source_document_label: Optional[str],
        received_business_date: Optional[str],
        evidence_note: Optional[str],
    ) -> dict:
        _require_text(trigger_event_reference, "trigger_event_reference")
        event = self.config.trigger_events.get(trigger_event_reference)
        if event is None:
            raise _StateError(
                "trigger_event_not_found",
                f"no trigger event with reference {trigger_event_reference}",
                "trigger_event_reference",
            )
        self._open_matter(event.matter_reference)
        if not event.is_current:
            raise _StateError(
                "trigger_event_not_current",
                f"{trigger_event_reference} is {event.status}; record a new trigger event instead "
                "of correcting it",
                "trigger_event_reference",
            )
        _require_catalog(reason_code, TRIGGER_CORRECTION_REASONS, "reason_code")
        _require_text(reason_note, "reason_note")

        supplied: Dict[str, object] = {}
        if trigger_event_type is not None:
            supplied["trigger_event_type"] = _require_catalog(
                trigger_event_type, TRIGGER_EVENT_TYPES, "trigger_event_type"
            )
        if source_document_kind is not None:
            supplied["source_document_kind"] = _require_catalog(
                source_document_kind, SOURCE_DOCUMENT_KINDS, "source_document_kind"
            )
        if source_document_label is not None:
            supplied["source_document_label"] = _require_text(
                source_document_label, "source_document_label"
            )
        if evidence_note is not None:
            supplied["evidence_note"] = _require_text(
                evidence_note, "evidence_note", allow_blank=True
            )
        new_trigger_date = event.trigger_event_date
        if trigger_event_date is not None:
            _require_text(trigger_event_date, "trigger_event_date")
            new_trigger_date = _parse_date(
                trigger_event_date, "trigger_event_date"
            ).isoformat()
            supplied["trigger_event_date"] = new_trigger_date
        new_received = event.received_business_date
        if received_business_date is not None:
            _require_text(received_business_date, "received_business_date")
            new_received = _parse_date(
                received_business_date, "received_business_date"
            ).isoformat()
            supplied["received_business_date"] = new_received

        if not supplied:
            raise _StateError(
                "no_change_supplied",
                "supply at least one corrected field",
            )
        previous_values: Dict[str, str] = {}
        changed_fields: List[str] = []
        for field in (
            "trigger_event_type",
            "trigger_event_date",
            "source_document_kind",
            "source_document_label",
            "received_business_date",
            "evidence_note",
        ):
            if field not in supplied:
                continue
            current = getattr(event, field)
            if supplied[field] == current:
                continue
            previous_values[field] = "" if current is None else str(current)
            changed_fields.append(field)
        if not changed_fields:
            raise _StateError(
                "no_change_supplied",
                "every supplied value already matches the stored trigger event",
            )
        self._check_trigger_dates(new_trigger_date, new_received)

        for field in changed_fields:
            setattr(event, field, supplied[field])
        event.status = "corrected"
        event.correction = TriggerCorrection(
            previous_values=previous_values,
            reason_code=reason_code,
            reason_note=reason_note,
            corrected_business_date=self._business_date(),
        )
        self._add_event(
            "matter",
            event.matter_reference,
            "trigger_event_corrected",
            f"Trigger event {event.trigger_event_reference} corrected "
            f"({', '.join(changed_fields)}) for {reason_code}.",
        )
        return self._trigger_dict(event)

    # -- appointment writes --------------------------------------------

    @tool
    def schedule_appointment(
        self,
        matter_reference: str,
        appointment_date: str,
        start_time: str,
        mode: Literal["in_person", "phone", "video"],
        location: Optional[str] = None,
    ) -> dict:
        """Book a client meeting on the Tuesday/Thursday grid and mint its appointment_reference.

        The slot must be 13:00-16:00 on the 30-minute grid so it ends by 16:30, must not have
        started, must be free in the single Intake Room and must not overlap another of the
        client's appointments.

        Args:
            matter_reference: Open matter the appointment serves, e.g. CCLC-2026-0412.
            appointment_date: Local date YYYY-MM-DD; a Tuesday or Thursday, not in the past.
            start_time: Local start time HH:MM on the grid, 13:00 through 16:00.
            mode: in_person, phone or video.
            location: Where the appointment happens; defaults to Intake Room.

        Returns:
            The stored appointment with appointment_reference, status scheduled, slot_minutes and
            created_at; a refusal envelope when the matter is not open, the grid, the single room or
            the client overlap rule fails.
        """
        return self._guard(
            lambda: self._schedule_appointment(
                matter_reference, appointment_date, start_time, mode, location
            )
        )

    def _schedule_appointment(
        self,
        matter_reference: str,
        appointment_date: str,
        start_time: str,
        mode: str,
        location: Optional[str],
    ) -> dict:
        matter = self._open_matter(matter_reference)
        _require_catalog(mode, APPOINTMENT_MODES, "mode")
        place = DEFAULT_LOCATION if location is None else _require_text(location, "location")
        self._check_slot(matter.client_reference, appointment_date, start_time)

        year = self._year()
        sequence = self.config.appointment_seq
        while True:
            sequence += 1
            reference = f"APT-{year}-{sequence:04d}"
            if reference not in self.config.appointments:
                break
        self.config.appointment_seq = sequence

        appointment = Appointment(
            appointment_reference=reference,
            matter_reference=matter.matter_reference,
            appointment_date=appointment_date,
            start_time=start_time,
            slot_minutes=SLOT_MINUTES,
            mode=mode,
            location=place,
            status="scheduled",
            confirmation=None,
            cancellation=None,
            revision_number=0,
            revisions=[],
            created_business_date=self._business_date(),
            created_at=self._stamp(),
        )
        self.config.appointments[reference] = appointment
        self._add_event(
            "appointment",
            reference,
            "appointment_scheduled",
            f"{appointment_date} {start_time} {mode} appointment booked for "
            f"{matter.matter_reference}.",
        )
        return self._appointment_dict(appointment)

    @tool
    def confirm_appointment(
        self,
        appointment_reference: str,
        channel: Literal["phone", "sms", "email", "in_person"],
        confirmed_by: Literal["client", "client_representative"],
        identity_checked: bool,
        papers_match_case_number: bool,
        note: Optional[str] = None,
    ) -> dict:
        """Confirm the client is coming and the papers match the case number, stamping the matter.

        Args:
            appointment_reference: Scheduled appointment to confirm, e.g. APT-2026-0119.
            channel: phone, sms, email or in_person.
            confirmed_by: client or client_representative.
            identity_checked: Whether the coordinator verified the person's identity.
            papers_match_case_number: Must be true; otherwise the matter header is corrected first.
            note: Optional note about the confirmation.

        Returns:
            Dict with appointment (status confirmed and its confirmation block),
            matter_reference and the matter's confirmed_business_date; a refusal envelope when the
            appointment is not scheduled, has started, or the papers do not match.
        """
        return self._guard(
            lambda: self._confirm_appointment(
                appointment_reference,
                channel,
                confirmed_by,
                identity_checked,
                papers_match_case_number,
                note,
            )
        )

    def _confirm_appointment(
        self,
        appointment_reference: str,
        channel: str,
        confirmed_by: str,
        identity_checked: bool,
        papers_match_case_number: bool,
        note: Optional[str],
    ) -> dict:
        appointment = self._appointment(appointment_reference)
        matter = self._open_matter(appointment.matter_reference)
        if appointment.status != "scheduled":
            raise _StateError(
                "appointment_not_scheduled",
                f"appointment {appointment_reference} is {appointment.status} and cannot be "
                "confirmed",
                "appointment_reference",
            )
        _require_catalog(channel, CONFIRMATION_CHANNELS, "channel")
        _require_catalog(confirmed_by, CONFIRMED_BY_PARTIES, "confirmed_by")
        _require_bool(identity_checked, "identity_checked")
        _require_bool(papers_match_case_number, "papers_match_case_number")
        if note is not None:
            _require_text(note, "note", allow_blank=True)
        slot_start = datetime(
            int(appointment.appointment_date[:4]),
            int(appointment.appointment_date[5:7]),
            int(appointment.appointment_date[8:10]),
            int(appointment.start_time[:2]),
            int(appointment.start_time[3:]),
            tzinfo=timezone(LOCAL_OFFSET),
        )
        if slot_start < self._local_now():
            raise _StateError(
                "appointment_already_started",
                f"appointment {appointment_reference} started at "
                f"{appointment.appointment_date} {appointment.start_time} and cannot be confirmed",
                "appointment_reference",
            )
        if papers_match_case_number is not True:
            raise _StateError(
                "papers_case_number_mismatch",
                f"the papers in hand do not match case number {matter.case_number}; correct the "
                "matter header before confirming",
                "papers_match_case_number",
            )

        appointment.confirmation = Confirmation(
            channel=channel,
            confirmed_by=confirmed_by,
            confirmed_at=self._stamp(),
            identity_checked=identity_checked,
            papers_match_case_number=papers_match_case_number,
            note=note,
        )
        appointment.status = "confirmed"
        matter.confirmed_business_date = self._business_date()
        self._add_event(
            "appointment",
            appointment_reference,
            "appointment_confirmed",
            f"Client confirmed via {channel}; papers matched {matter.case_number}.",
        )
        return {
            "appointment": self._appointment_dict(appointment),
            "matter_reference": matter.matter_reference,
            "confirmed_business_date": matter.confirmed_business_date,
        }

    @tool
    def revise_appointment(
        self,
        appointment_reference: str,
        reason_code: Literal["data_entry_error", "papers_mismatch", "client_corrected"],
        reason_note: str,
        appointment_date: Optional[str] = None,
        start_time: Optional[str] = None,
        mode: Optional[Literal["in_person", "phone", "video"]] = None,
        location: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed date, time, mode or location with an append-only numbered revision.

        This is a data-entry fix, not a client request; the appointment_reference is unchanged and
        a confirmed appointment keeps its confirmation block. Grid, single-room and client overlap
        rules are re-checked ignoring this appointment's own slot.

        Args:
            appointment_reference: Appointment to repair, e.g. APT-2026-0119.
            reason_code: data_entry_error, papers_mismatch or client_corrected.
            reason_note: Explanation of the repair; required and non-blank.
            appointment_date: Corrected local date YYYY-MM-DD; omit to leave unchanged.
            start_time: Corrected local start time HH:MM on the grid; omit to leave unchanged.
            mode: Corrected in_person, phone or video; omit to leave unchanged.
            location: Corrected location; omit to leave unchanged.

        Returns:
            The appointment with its full revision history and unchanged reference; a refusal
            envelope when the appointment is cancelled, nothing differs or a grid rule fails.
        """
        return self._guard(
            lambda: self._revise_appointment(
                appointment_reference,
                reason_code,
                reason_note,
                appointment_date,
                start_time,
                mode,
                location,
            )
        )

    def _revise_appointment(
        self,
        appointment_reference: str,
        reason_code: str,
        reason_note: str,
        appointment_date: Optional[str],
        start_time: Optional[str],
        mode: Optional[str],
        location: Optional[str],
    ) -> dict:
        appointment = self._appointment(appointment_reference)
        matter = self._open_matter(appointment.matter_reference)
        if appointment.status not in ("scheduled", "confirmed"):
            raise _StateError(
                "appointment_not_changeable",
                f"appointment {appointment_reference} is {appointment.status} and cannot be "
                "revised",
                "appointment_reference",
            )
        _require_catalog(reason_code, APPOINTMENT_REVISION_REASONS, "reason_code")
        _require_text(reason_note, "reason_note")

        supplied: Dict[str, object] = {}
        if appointment_date is not None:
            supplied["appointment_date"] = _require_text(appointment_date, "appointment_date")
        if start_time is not None:
            supplied["start_time"] = _require_text(start_time, "start_time")
        if mode is not None:
            supplied["mode"] = _require_catalog(mode, APPOINTMENT_MODES, "mode")
        if location is not None:
            supplied["location"] = _require_text(location, "location")
        if not supplied:
            raise _StateError(
                "no_change_supplied",
                "supply at least one of appointment_date, start_time, mode or location",
            )
        previous_values: Dict[str, str] = {}
        changed_fields: List[str] = []
        for field in ("appointment_date", "start_time", "mode", "location"):
            if field not in supplied:
                continue
            current = getattr(appointment, field)
            if supplied[field] == current:
                continue
            previous_values[field] = str(current)
            changed_fields.append(field)
        if not changed_fields:
            raise _StateError(
                "no_change_supplied",
                "every supplied value already matches the stored appointment",
            )

        new_date = str(supplied.get("appointment_date", appointment.appointment_date))
        new_time = str(supplied.get("start_time", appointment.start_time))
        self._check_slot(matter.client_reference, new_date, new_time, appointment.appointment_reference)

        for field in changed_fields:
            setattr(appointment, field, supplied[field])
        appointment.revision_number += 1
        appointment.revisions.append(
            AppointmentRevision(
                revision_number=appointment.revision_number,
                changed_fields=changed_fields,
                previous_values=previous_values,
                reason_code=reason_code,
                reason_note=reason_note,
                recorded_business_date=self._business_date(),
                recorded_at=self._stamp(),
            )
        )
        self._add_event(
            "appointment",
            appointment.appointment_reference,
            "appointment_revised",
            f"Revision {appointment.revision_number} changed {', '.join(changed_fields)} "
            f"for {reason_code}.",
        )
        return self._appointment_dict(appointment)

    @tool
    def reschedule_appointment(
        self,
        appointment_reference: str,
        appointment_date: str,
        start_time: str,
        reason_code: Literal["client_request", "clinic_unavailable", "duplicate_appointment"],
        reason_note: str,
    ) -> dict:
        """Move a scheduled or confirmed appointment to a new grid slot, keeping its reference.

        Args:
            appointment_reference: Appointment to move, e.g. APT-2026-0119.
            appointment_date: New local date YYYY-MM-DD; a Tuesday or Thursday, not in the past.
            start_time: New local start time HH:MM on the grid, 13:00 through 16:00.
            reason_code: client_request, clinic_unavailable or duplicate_appointment.
            reason_note: Explanation of the move; required and non-blank.

        Returns:
            The appointment at its new slot with its full revision history; a refusal envelope when
            the appointment is cancelled or the grid, single room or client overlap rule fails.
        """
        return self._guard(
            lambda: self._reschedule_appointment(
                appointment_reference, appointment_date, start_time, reason_code, reason_note
            )
        )

    def _reschedule_appointment(
        self,
        appointment_reference: str,
        appointment_date: str,
        start_time: str,
        reason_code: str,
        reason_note: str,
    ) -> dict:
        appointment = self._appointment(appointment_reference)
        matter = self._open_matter(appointment.matter_reference)
        if appointment.status not in ("scheduled", "confirmed"):
            raise _StateError(
                "appointment_not_changeable",
                f"appointment {appointment_reference} is {appointment.status} and cannot be "
                "rescheduled",
                "appointment_reference",
            )
        _require_catalog(reason_code, RESCHEDULE_REASONS, "reason_code")
        _require_text(reason_note, "reason_note")
        _require_text(appointment_date, "appointment_date")
        _require_text(start_time, "start_time")
        if (
            appointment_date == appointment.appointment_date
            and start_time == appointment.start_time
        ):
            raise _StateError(
                "no_change_supplied",
                "the requested slot is the appointment's current slot",
                "appointment_date",
            )
        self._check_slot(matter.client_reference, appointment_date, start_time, appointment.appointment_reference)

        previous_values = {
            "appointment_date": appointment.appointment_date,
            "start_time": appointment.start_time,
        }
        appointment.appointment_date = appointment_date
        appointment.start_time = start_time
        appointment.revision_number += 1
        appointment.revisions.append(
            AppointmentRevision(
                revision_number=appointment.revision_number,
                changed_fields=["appointment_date", "start_time"],
                previous_values=previous_values,
                reason_code=reason_code,
                reason_note=reason_note,
                recorded_business_date=self._business_date(),
                recorded_at=self._stamp(),
            )
        )
        self._add_event(
            "appointment",
            appointment.appointment_reference,
            "appointment_rescheduled",
            f"Moved from {previous_values['appointment_date']} "
            f"{previous_values['start_time']} to {appointment_date} {start_time} "
            f"for {reason_code}.",
        )
        return self._appointment_dict(appointment)

    @tool
    def cancel_appointment(
        self,
        appointment_reference: str,
        reason_code: Literal[
            "client_request",
            "clinic_unavailable",
            "duplicate_appointment",
            "client_no_show",
            "matter_withdrawn",
        ],
        note: str,
    ) -> dict:
        """End a scheduled or confirmed appointment terminally, freeing its Intake Room slot.

        Args:
            appointment_reference: Scheduled or confirmed appointment, e.g. APT-2026-0119.
            reason_code: client_request, clinic_unavailable, duplicate_appointment, client_no_show
                or matter_withdrawn.
            note: Explanation of the cancellation; required and non-blank.

        Returns:
            The cancelled appointment with its cancellation block and confirmation facts; a refusal
            envelope when the appointment is unknown or already cancelled.
        """
        return self._guard(
            lambda: self._cancel_appointment(appointment_reference, reason_code, note)
        )

    def _cancel_appointment(
        self, appointment_reference: str, reason_code: str, note: str
    ) -> dict:
        appointment = self._appointment(appointment_reference)
        if appointment.status == "cancelled":
            existing = appointment.cancellation
            detail = (
                f"{existing.reason_code} on {existing.cancelled_at[:10]}"
                if existing is not None
                else "an earlier call"
            )
            raise _StateError(
                "appointment_already_cancelled",
                f"appointment {appointment_reference} was already cancelled for {detail}",
                "appointment_reference",
            )
        _require_catalog(reason_code, CANCELLATION_REASONS, "reason_code")
        _require_text(note, "note")
        appointment.status = "cancelled"
        appointment.cancellation = Cancellation(
            reason_code=reason_code, note=note, cancelled_at=self._stamp()
        )
        self._add_event(
            "appointment",
            appointment.appointment_reference,
            "appointment_cancelled",
            f"Cancelled for {reason_code}: {note}",
        )
        return self._appointment_dict(appointment)

    # -- packet mirror and attachments ---------------------------------

    def _parse_index(self, source_index) -> List[SourceIndexRow]:
        """Validate the PacketDesk source index rows and copy them verbatim."""
        if not isinstance(source_index, list):
            raise _StateError(
                "invalid_type", "source_index must be an ordered list of index rows", "source_index"
            )
        rows: List[SourceIndexRow] = []
        for position, row in enumerate(source_index):
            if not isinstance(row, dict):
                raise _StateError(
                    "invalid_type",
                    f"source_index[{position}] must be an object with source_identifier, "
                    "source_version_number, anchor_path and verified_as_of_date",
                    "source_index",
                )
            for key in (
                "source_identifier",
                "source_version_number",
                "anchor_path",
                "verified_as_of_date",
            ):
                if key not in row:
                    raise _StateError(
                        "missing_field",
                        f"source_index[{position}] is missing {key}",
                        "source_index",
                    )
            identifier = _require_text(row["source_identifier"], "source_identifier")
            anchor = _require_text(row["anchor_path"], "anchor_path")
            version_number = _require_int(
                row["source_version_number"], "source_version_number", 1
            )
            verified = _parse_date(row["verified_as_of_date"], "verified_as_of_date")
            rows.append(
                SourceIndexRow(
                    source_identifier=identifier,
                    source_version_number=version_number,
                    anchor_path=anchor,
                    verified_as_of_date=verified.isoformat(),
                )
            )
        return rows

    @tool
    def record_packet_version(
        self,
        packet_reference: str,
        version_number: int,
        matter_reference: str,
        currency_date: str,
        source_index: List[dict],
        verified_through_date: str,
        issued_business_date: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        peer_status: Optional[Literal["issued", "withdrawn"]] = None,
        peer_withdrawal_reason: Optional[str] = None,
    ) -> dict:
        """Mirror a packet version PacketDesk issued, carrying its currency date and source index.

        Re-recording a known packet_reference + version_number updates only peer_status and
        peer_withdrawal_reason; frozen attachments are never altered.

        Args:
            packet_reference: PacketDesk's packet reference, stable across versions, e.g.
                PKT-2026-0412.
            version_number: PacketDesk's version number, from 1 and increasing by one per file.
            matter_reference: Clinic matter reference PacketDesk stamped; must be an open matter.
            currency_date: Local date YYYY-MM-DD PacketDesk stamped as the currency date.
            source_index: Ordered rows, each an object with source_identifier,
                source_version_number, anchor_path and verified_as_of_date.
            verified_through_date: Local date YYYY-MM-DD the cited verifications run through.
            issued_business_date: Local date YYYY-MM-DD PacketDesk issued the version.
            issued_at: ISO 8601 timestamp with offset, not later than the clinic clock.
            peer_status: issued or withdrawn; defaults to issued for a new version.
            peer_withdrawal_reason: PacketDesk's reason text; required when withdrawn.

        Returns:
            Dict with packet_version, highest_issued_version and current_attachment; a refusal
            envelope when the matter does not match, the version is out of sequence or a date fails.
        """
        return self._guard(
            lambda: self._record_packet_version(
                packet_reference,
                version_number,
                matter_reference,
                currency_date,
                source_index,
                verified_through_date,
                issued_business_date,
                issued_at,
                peer_status,
                peer_withdrawal_reason,
            )
        )

    def _record_packet_version(
        self,
        packet_reference: str,
        version_number,
        matter_reference: str,
        currency_date: str,
        source_index: List[dict],
        verified_through_date: str,
        issued_business_date: str,
        issued_at: str,
        peer_status: Optional[str],
        peer_withdrawal_reason: Optional[str],
    ) -> dict:
        _require_text(packet_reference, "packet_reference")
        number = _require_int(version_number, "version_number", 1)
        _require_text(matter_reference, "matter_reference")
        matter = self.config.matters.get(matter_reference)
        if matter is None or matter.intake_status != "open":
            raise _StateError(
                "packet_matter_mismatch",
                f"packet {packet_reference} version {number} is stamped for matter "
                f"{matter_reference}, which is not an open matter here",
                "matter_reference",
            )
        status = "issued" if peer_status is None else _require_catalog(
            peer_status, ["issued", "withdrawn"], "peer_status"
        )
        if status == "withdrawn":
            _require_text(peer_withdrawal_reason, "peer_withdrawal_reason")
        elif peer_withdrawal_reason is not None:
            _require_text(peer_withdrawal_reason, "peer_withdrawal_reason", allow_blank=True)

        existing_key = None
        for key, version in self.config.packet_versions.items():
            if (
                version.matter_reference == matter_reference
                and version.packet_reference == packet_reference
                and version.version_number == number
            ):
                existing_key = key
        if existing_key is not None:
            version = self.config.packet_versions[existing_key]
            wanted_reason = peer_withdrawal_reason if status == "withdrawn" else None
            if version.peer_status == status and version.peer_withdrawal_reason == wanted_reason:
                highest = self._highest_issued(matter_reference)
                effective = self._effective_attachment(matter_reference)
                return {
                    "packet_version": self._version_dict(version),
                    "highest_issued_version": (
                        None if highest is None else highest.version_number
                    ),
                    "current_attachment": (
                        None if effective is None else self._attachment_view(effective)
                    ),
                }
            version.peer_status = status
            version.peer_withdrawal_reason = wanted_reason
            version.recorded_business_date = self._business_date()
            version.recorded_at = self._stamp()
            self._add_event(
                "packet_version",
                f"{packet_reference}-v{number}",
                "peer_status_recorded",
                f"PacketDesk reported {packet_reference} version {number} as {status}.",
            )
            effective = self._effective_attachment(matter_reference)
            highest = self._highest_issued(matter_reference)
            return {
                "packet_version": self._version_dict(version),
                "highest_issued_version": None if highest is None else highest.version_number,
                "current_attachment": (
                    None if effective is None else self._attachment_view(effective)
                ),
            }

        recorded = [
            version
            for version in self._versions_for(matter_reference)
            if version.packet_reference == packet_reference
        ]
        if recorded:
            highest_recorded = max(version.version_number for version in recorded)
            if number != highest_recorded + 1:
                raise _StateError(
                    "packet_version_out_of_sequence",
                    f"version {number} cannot be recorded for {packet_reference}; the next version "
                    f"is {highest_recorded + 1}",
                    "version_number",
                )
        elif number != 1:
            raise _StateError(
                "packet_version_out_of_sequence",
                f"{packet_reference} has no recorded version yet; version 1 must be recorded first",
                "version_number",
            )
        other_files = {
            version.packet_reference
            for version in self._versions_for(matter_reference)
            if version.packet_reference != packet_reference
        }
        if other_files:
            raise _StateError(
                "packet_reference_mismatch",
                f"matter {matter_reference} already holds packet file "
                f"{sorted(other_files)[0]}; {packet_reference} cannot be added",
                "packet_reference",
            )

        _require_text(currency_date, "currency_date")
        currency = _parse_date(currency_date, "currency_date").isoformat()
        _require_text(verified_through_date, "verified_through_date")
        verified_through = _parse_date(verified_through_date, "verified_through_date").isoformat()
        _require_text(issued_business_date, "issued_business_date")
        issued_date = _parse_date(issued_business_date, "issued_business_date").isoformat()
        today = self._business_date()
        if issued_date > today:
            raise _StateError(
                "issued_date_in_future",
                f"issued_business_date {issued_date} is after the clinic business date {today}",
                "issued_business_date",
            )
        if verified_through > today:
            raise _StateError(
                "verified_through_in_future",
                f"verified_through_date {verified_through} is after the clinic business date {today}",
                "verified_through_date",
            )
        _require_text(issued_at, "issued_at")
        try:
            issued_moment = datetime.fromisoformat(issued_at)
        except ValueError:
            raise _StateError(
                "invalid_datetime",
                "issued_at must be an ISO 8601 timestamp with offset",
                "issued_at",
            )
        if issued_moment.tzinfo is None:
            raise _StateError(
                "invalid_datetime",
                "issued_at must carry a UTC offset",
                "issued_at",
            )
        if issued_moment > self._now():
            raise _StateError(
                "issued_at_in_future",
                f"issued_at {issued_at} is later than the clinic clock {self._stamp()}",
                "issued_at",
            )
        index_rows = self._parse_index(source_index)

        version = MirroredPacketVersion(
            packet_reference=packet_reference,
            version_number=number,
            matter_reference=matter_reference,
            currency_date=currency,
            source_index=index_rows,
            verified_through_date=verified_through,
            issued_business_date=issued_date,
            issued_at=issued_at,
            peer_status=status,
            peer_withdrawal_reason=peer_withdrawal_reason if status == "withdrawn" else None,
            recorded_business_date=today,
            recorded_at=self._stamp(),
        )
        self.config.packet_versions[f"{matter_reference}|{packet_reference}|{number}"] = version
        self._add_event(
            "packet_version",
            f"{packet_reference}-v{number}",
            "packet_version_recorded",
            f"PacketDesk {packet_reference} version {number} recorded with currency date "
            f"{currency}.",
        )
        highest = self._highest_issued(matter_reference)
        effective = self._effective_attachment(matter_reference)
        return {
            "packet_version": self._version_dict(version),
            "highest_issued_version": None if highest is None else highest.version_number,
            "current_attachment": (
                None if effective is None else self._attachment_view(effective)
            ),
        }

    @tool
    def attach_packet_version(
        self,
        matter_reference: str,
        packet_reference: str,
        version_number: int,
        note: Optional[str] = None,
    ) -> dict:
        """Make a recorded, currently issued packet version the matter's single current packet.

        The currency date and source index are copied from the PacketDesk mirror, never retyped.
        Any previously current attachment is stamped not_current with its reason and stays readable.

        Args:
            matter_reference: Open matter to attach the packet to, e.g. CCLC-2026-0412.
            packet_reference: Recorded packet file reference, e.g. PKT-2026-0412.
            version_number: Recorded version to attach; must be the highest issued version.
            note: Optional note about why the version was attached.

        Returns:
            Dict with attachment (the new current attachment with currency_date, source_index and
            status) and superseded_attachment_reference; a refusal envelope when the matter is not
            open, has no active appointment, the version is unrecorded, withdrawn or not highest.
        """
        return self._guard(
            lambda: self._attach_packet_version(
                matter_reference, packet_reference, version_number, note
            )
        )

    def _attach_packet_version(
        self,
        matter_reference: str,
        packet_reference: str,
        version_number,
        note: Optional[str],
    ) -> dict:
        matter = self._open_matter(matter_reference)
        _require_text(packet_reference, "packet_reference")
        number = _require_int(version_number, "version_number", 1)
        if note is not None:
            _require_text(note, "note", allow_blank=True)
        active = [
            row
            for row in self._appointments_for(matter.matter_reference)
            if row.status in ("scheduled", "confirmed")
        ]
        if not active:
            raise _StateError(
                "no_active_appointment",
                f"matter {matter.matter_reference} has no scheduled or confirmed appointment to "
                "attach a packet to",
                "matter_reference",
            )
        version = None
        for row in self._versions_for(matter.matter_reference):
            if row.packet_reference == packet_reference and row.version_number == number:
                version = row
        if version is None:
            raise _StateError(
                "packet_version_not_recorded",
                f"{packet_reference} version {number} is not recorded for "
                f"{matter.matter_reference}",
                "version_number",
            )
        if version.peer_status == "withdrawn":
            raise _StateError(
                "packet_version_withdrawn",
                f"{packet_reference} version {number} was withdrawn by PacketDesk and cannot be "
                "attached",
                "version_number",
            )
        highest = self._highest_issued(matter.matter_reference, packet_reference)
        if highest is not None and highest.version_number > number:
            raise _StateError(
                "packet_version_not_highest",
                f"version {number} is recorded but version {highest.version_number} is the highest "
                f"issued version for {packet_reference}; attach version {highest.version_number}",
                "version_number",
            )
        today = self._business_date()
        if version.currency_date > today:
            raise _StateError(
                "currency_date_in_future",
                f"the mirrored currency date {version.currency_date} is after the clinic business "
                f"date {today}",
                "version_number",
            )

        superseded_reference = None
        previous = self._effective_attachment(matter.matter_reference)
        if previous is not None and previous.withdrawal is None:
            superseded_reference = previous.attachment_reference

        sequence = 0
        for existing in self._attachments_for(matter.matter_reference):
            suffix = _att_suffix(existing.attachment_reference)
            if suffix > sequence:
                sequence = suffix
        parts = matter.matter_reference.split("-")
        base = f"{parts[1]}-{parts[2]}" if len(parts) >= 3 else matter.matter_reference
        while True:
            sequence += 1
            reference = f"ATT-{base}-{sequence}"
            if reference not in self.config.attachments:
                break

        attachment = PacketAttachment(
            attachment_reference=reference,
            matter_reference=matter.matter_reference,
            packet_reference=packet_reference,
            version_number=number,
            currency_date=version.currency_date,
            source_index=[
                row.model_copy(deep=True) for row in version.source_index
            ],
            attached_business_date=today,
            attached_at=self._stamp(),
            withdrawal=None,
            note=note,
        )
        self.config.attachments[reference] = attachment
        self._add_event(
            "attachment",
            reference,
            "packet_attached",
            f"{packet_reference} version {number} attached with currency date "
            f"{version.currency_date}"
            + (
                f", superseding {superseded_reference}."
                if superseded_reference is not None
                else "."
            ),
        )
        return {
            "attachment": self._attachment_view(attachment),
            "superseded_attachment_reference": superseded_reference,
        }

    @tool
    def withdraw_packet_attachment(
        self,
        attachment_reference: str,
        reason_code: Literal[
            "wrong_version_attached",
            "wrong_matter",
            "recorded_in_error",
            "packet_superseded_upstream",
        ],
        note: str,
    ) -> dict:
        """Retire one packet attachment terminally so the matter reads no current packet.

        Args:
            attachment_reference: Attachment to retire, e.g. ATT-2026-0412-1.
            reason_code: wrong_version_attached, wrong_matter, recorded_in_error or
                packet_superseded_upstream.
            note: Explanation of the withdrawal; required and non-blank.

        Returns:
            The withdrawn attachment with its withdrawal block; a refusal envelope when the
            attachment is unknown or already withdrawn.
        """
        return self._guard(
            lambda: self._withdraw_packet_attachment(attachment_reference, reason_code, note)
        )

    def _withdraw_packet_attachment(
        self, attachment_reference: str, reason_code: str, note: str
    ) -> dict:
        attachment = self._attachment(attachment_reference)
        if attachment.withdrawal is not None:
            raise _StateError(
                "attachment_already_withdrawn",
                f"attachment {attachment_reference} was already withdrawn on "
                f"{attachment.withdrawal.withdrawn_at[:10]} for "
                f"{attachment.withdrawal.reason_code}",
                "attachment_reference",
            )
        _require_catalog(reason_code, ATTACHMENT_WITHDRAWAL_REASONS, "reason_code")
        _require_text(note, "note")
        attachment.withdrawal = AttachmentWithdrawal(
            reason_code=reason_code, note=note, withdrawn_at=self._stamp()
        )
        self._add_event(
            "attachment",
            attachment.attachment_reference,
            "packet_attachment_withdrawn",
            f"Attachment of {attachment.packet_reference} version "
            f"{attachment.version_number} withdrawn for {reason_code}: {note}",
        )
        return self._attachment_view(attachment)

    # -- peer-facing reads ---------------------------------------------

    @tool
    def get_current_packet(self, matter_reference: str) -> dict:
        """Read which packet version the matter carries, its currency date and verified-source index.

        Pure read; current-ness is computed from the recorded packet versions at read time.

        Args:
            matter_reference: Matter to read the packet position for, e.g. CCLC-2026-0412.

        Returns:
            Dict with matter_reference, client_name, next_appointment, current_packet (is_current,
            not_current_reason_code, not_current_reason_text, the attachment fields, currency_date
            and source_index), earlier_attachments newest-first and recorded_unattached_versions.
        """
        return self._guard(lambda: self._current_packet_view(self._matter(matter_reference)))

    def _current_packet_view(self, matter: Matter) -> dict:
        client = self.config.clients.get(matter.client_reference)
        effective = self._effective_attachment(matter.matter_reference)
        highest = self._highest_issued(matter.matter_reference)
        attachments = self._attachments_for(matter.matter_reference)

        is_current = False
        reason_code = None
        reason_text = None
        higher = None
        if effective is None:
            reason_code = "no_packet_attached"
            reason_text = (
                f"No packet version is attached to {matter.matter_reference} yet."
            )
        else:
            view = self._attachment_view(effective)
            is_current = view["status"] == "current"
            if is_current:
                reason_code = None
                reason_text = None
            elif effective.withdrawal is not None:
                reason_code = "attachment_withdrawn"
                reason_text = view["not_current_reason_text"]
            else:
                reason_code = view["not_current_reason_code"]
                reason_text = view["not_current_reason_text"]
            if highest is not None and highest.version_number > effective.version_number:
                higher = highest.version_number

        current_packet = {
            "is_current": is_current,
            "not_current_reason_code": reason_code,
            "not_current_reason_text": reason_text,
            "higher_version_awaiting_attachment": higher,
            "attachment_reference": None if effective is None else effective.attachment_reference,
            "packet_reference": None if effective is None else effective.packet_reference,
            "version_number": None if effective is None else effective.version_number,
            "currency_date": None if effective is None else effective.currency_date,
            "attached_business_date": (
                None if effective is None else effective.attached_business_date
            ),
            "source_index": (
                [] if effective is None else self._index_rows(effective.source_index)
            ),
        }

        earlier = []
        for attachment in attachments:
            if is_current and effective is not None and (
                attachment.attachment_reference == effective.attachment_reference
            ):
                continue
            view = self._attachment_view(attachment)
            earlier.append(
                {
                    "attachment_reference": view["attachment_reference"],
                    "version_number": view["version_number"],
                    "currency_date": view["currency_date"],
                    "attached_business_date": view["attached_business_date"],
                    "status": view["status"],
                    "not_current_reason_code": view["not_current_reason_code"],
                    "not_current_reason_text": view["not_current_reason_text"],
                    "superseded_by_version_number": view["superseded_by_version_number"],
                    "withdrawal": view["withdrawal"],
                }
            )
        earlier.reverse()

        attached_versions = {
            attachment.version_number
            for attachment in attachments
            if attachment.withdrawal is None
        }
        unattached = [
            {
                "version_number": version.version_number,
                "currency_date": version.currency_date,
                "verified_through_date": version.verified_through_date,
                "peer_status": version.peer_status,
            }
            for version in self._versions_for(matter.matter_reference)
            if version.peer_status == "issued"
            and version.version_number not in attached_versions
        ]

        upcoming = self._next_appointment(matter.matter_reference)
        return {
            "matter_reference": matter.matter_reference,
            "client_name": "" if client is None else f"{client.first_name} {client.last_name}",
            "next_appointment": (
                None
                if upcoming is None
                else {
                    "appointment_reference": upcoming.appointment_reference,
                    "appointment_date": upcoming.appointment_date,
                    "start_time": upcoming.start_time,
                    "status": upcoming.status,
                }
            ),
            "current_packet": current_packet,
            "earlier_attachments": earlier,
            "recorded_unattached_versions": unattached,
        }

    @tool
    def get_docket_basis(self, matter_reference: str) -> dict:
        """Read the triggering event date and attached packet version the docketing clerk works from.

        Pure read; supplies no rule section, anchor, counting method or computed deadline.

        Args:
            matter_reference: Matter whose trigger date and packet version are needed, e.g.
                CCLC-2026-0412.

        Returns:
            Dict with matter_reference, court_code, court_name, case_number, matter_caption,
            intake_status, trigger_event (type, local calendar date, reference, document label,
            received date, status or null), attached_packet (packet_reference, version_number,
            currency_date, is_current, not_current_reason_code or null) and packets_recorded.
        """
        return self._guard(lambda: self._docket_basis(self._matter(matter_reference)))

    def _docket_basis(self, matter: Matter) -> dict:
        current = self._current_trigger_event(matter.matter_reference)
        effective = self._effective_attachment(matter.matter_reference)
        attached_packet = None
        if effective is not None:
            view = self._attachment_view(effective)
            attached_packet = {
                "packet_reference": effective.packet_reference,
                "version_number": effective.version_number,
                "currency_date": effective.currency_date,
                "is_current": view["status"] == "current",
                "not_current_reason_code": view["not_current_reason_code"],
            }
        return {
            "matter_reference": matter.matter_reference,
            "court_code": matter.court_code,
            "court_name": matter.court_name,
            "case_number": matter.case_number,
            "case_number_normalized": matter.case_number_normalized,
            "matter_caption": matter.matter_caption,
            "intake_status": matter.intake_status,
            "trigger_event": (
                None
                if current is None
                else {
                    "trigger_event_reference": current.trigger_event_reference,
                    "trigger_event_type": current.trigger_event_type,
                    "trigger_event_date": current.trigger_event_date,
                    "source_document_label": current.source_document_label,
                    "received_business_date": current.received_business_date,
                    "status": current.status,
                }
            ),
            "attached_packet": attached_packet,
            "packets_recorded": len(self._versions_for(matter.matter_reference)),
        }


# ---------------------------------------------------------------------------
# Authoring validation (domain invariants only; the host owns path permissions)
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break MatterDesk's record links or frozen history."""
    clients = after.get("clients") or {}
    matters = after.get("matters") or {}
    trigger_events = after.get("trigger_events") or {}
    appointments = after.get("appointments") or {}
    versions = after.get("packet_versions") or {}
    attachments = after.get("attachments") or {}
    revisions = after.get("header_revisions") or {}

    for reference, matter in matters.items():
        if matter.get("matter_reference") != reference:
            raise ValueError(
                f"matter {reference}: matter_reference must equal its key "
                f"{matter.get('matter_reference')}"
            )
        if matter.get("client_reference") not in clients:
            raise ValueError(
                f"matter {reference}: client_reference {matter.get('client_reference')} must name "
                "an existing client"
            )
        if matter.get("court_code") not in COURTS:
            raise ValueError(
                f"matter {reference}: court_code {matter.get('court_code')} must be one of "
                + ", ".join(sorted(COURTS))
            )
        if matter.get("matter_type") not in MATTER_TYPES:
            raise ValueError(
                f"matter {reference}: matter_type {matter.get('matter_type')} must be one of "
                + ", ".join(MATTER_TYPES)
            )

    current_counts: Dict[str, int] = {}
    for reference, event in trigger_events.items():
        if event.get("matter_reference") not in matters:
            raise ValueError(
                f"trigger event {reference}: matter_reference "
                f"{event.get('matter_reference')} must name an existing matter"
            )
        if event.get("is_current"):
            owner = event["matter_reference"]
            current_counts[owner] = current_counts.get(owner, 0) + 1
    for reference in matters:
        if current_counts.get(reference, 0) != 1:
            raise ValueError(
                f"matter {reference}: exactly one trigger event must be current, found "
                f"{current_counts.get(reference, 0)}"
            )

    for reference, appointment in appointments.items():
        if appointment.get("matter_reference") not in matters:
            raise ValueError(
                f"appointment {reference}: matter_reference "
                f"{appointment.get('matter_reference')} must name an existing matter"
            )
        if appointment.get("start_time") not in GRID_TIMES:
            raise ValueError(
                f"appointment {reference}: start_time {appointment.get('start_time')} must be on "
                "the 13:00-16:00 half-hour grid"
            )

    for reference, version in versions.items():
        if version.get("matter_reference") not in matters:
            raise ValueError(
                f"packet version {reference}: matter_reference "
                f"{version.get('matter_reference')} must name an existing matter"
            )

    for reference, attachment in attachments.items():
        if attachment.get("matter_reference") not in matters:
            raise ValueError(
                f"attachment {reference}: matter_reference "
                f"{attachment.get('matter_reference')} must name an existing matter"
            )
        recorded = any(
            version.get("matter_reference") == attachment.get("matter_reference")
            and version.get("packet_reference") == attachment.get("packet_reference")
            and version.get("version_number") == attachment.get("version_number")
            for version in versions.values()
        )
        if not recorded:
            raise ValueError(
                f"attachment {reference}: {attachment.get('packet_reference')} version "
                f"{attachment.get('version_number')} must be recorded in packet_versions first"
            )

    for reference, revision in revisions.items():
        if revision.get("matter_reference") not in matters:
            raise ValueError(
                f"header revision {reference}: matter_reference "
                f"{revision.get('matter_reference')} must name an existing matter"
            )

    if mode == "advance":
        for reference, attachment in attachments.items():
            original = (before.get("attachments") or {}).get(reference)
            if original is None:
                continue
            for field in ("matter_reference", "packet_reference", "version_number", "currency_date", "attached_at"):
                if attachment.get(field) != original.get(field):
                    raise ValueError(
                        f"attachment {reference}: {field} is frozen at attach time and cannot be "
                        f"changed to {attachment.get(field)}"
                    )


TOOL_CLASS = MatterDesk
