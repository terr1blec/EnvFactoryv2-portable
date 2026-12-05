"""TipLine - the Arden Falls city newsroom intake-and-assignment desk."""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


DAY_EDITOR = "Nora Beck"

CHANNELS: List[str] = [
    "web_tip_form",
    "tip_hotline",
    "press_release_email",
    "records_response",
    "wire_feed",
    "in_person",
]
DISPOSITIONS: List[str] = ["assign", "hold", "refer", "decline", "duplicate", "logged_in_error"]
PRIORITIES: List[str] = ["urgent", "same_day", "routine", "background"]
TOPICS: List[str] = [
    "water_utilities",
    "public_health",
    "city_government",
    "environment",
    "eastside_district",
]
CLAIMED_DOCUMENT_KINDS: List[str] = [
    "utility_notice",
    "state_agency_report",
    "public_meeting_transcript",
    "press_release",
    "public_records_response",
    "wire_story",
    "other",
]
ASSIGNMENT_STATUSES: List[str] = ["open", "withdrawn"]
INTAKE_STATES: List[str] = ["logged", "triaged", "assigned", "retired"]
EVENT_TYPES: List[str] = [
    "opened",
    "amended",
    "intake_linked",
    "intake_unlinked",
    "provenance_corrected",
    "withdrawn",
]
REPLACEABLE_WITHDRAWAL_REASONS = ["mis_keyed_slug", "wrong_primary_item", "assignment_opened_in_error"]

SLUG_PATTERN = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
SHA256_PATTERN = r"^[0-9a-f]{64}$"

REASON_CODES: List[Dict[str, List[str]]] = [
    {"code": "unsourced_claim", "applies_to": ["triage", "retriage", "correction"]},
    {"code": "duplicate_intake", "applies_to": ["triage", "retriage", "correction"]},
    {"code": "out_of_beat", "applies_to": ["triage", "retriage", "correction"]},
    {"code": "no_local_angle", "applies_to": ["triage", "retriage", "correction"]},
    {"code": "logged_in_error", "applies_to": ["triage", "retriage", "correction", "withdrawal"]},
    {"code": "wrong_sender_claimed", "applies_to": ["correction"]},
    {"code": "wrong_received_time", "applies_to": ["correction"]},
    {"code": "brief_revised", "applies_to": ["amendment"]},
    {"code": "window_changed", "applies_to": ["amendment"]},
    {"code": "reassigned_reporter", "applies_to": ["amendment"]},
    {"code": "story_killed", "applies_to": ["amendment", "withdrawal"]},
    {"code": "mis_keyed_slug", "applies_to": ["withdrawal"]},
    {"code": "wrong_primary_item", "applies_to": ["withdrawal", "unlink"]},
    {"code": "assignment_opened_in_error", "applies_to": ["withdrawal"]},
    {"code": "duplicate_link", "applies_to": ["unlink"]},
]

REASON_APPLIES: Dict[str, List[str]] = {row["code"]: row["applies_to"] for row in REASON_CODES}


# --------------------------------------------------------------------------- helpers


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field:
        error["field"] = field
    return {"success": False, "error": error}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(value: object) -> Optional[datetime]:
    """Parse an ISO 8601 instant that carries an explicit UTC offset."""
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


def _fmt_instant(value: datetime) -> str:
    text = value.astimezone(timezone.utc).isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _parse_date_only(value: object) -> Optional[date]:
    """Parse a date-only YYYY-MM-DD value; anything else returns None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _ardenfalls_local(instant: datetime) -> str:
    """Render an instant in Arden Falls local time with its offset."""
    try:
        from zoneinfo import ZoneInfo

        local = instant.astimezone(ZoneInfo("America/New_York"))
    except Exception:
        local = instant.astimezone(timezone.utc)
    return local.isoformat()


def _paginate(rows: List[dict], page: int, page_size: int) -> tuple:
    total = len(rows)
    start = (page - 1) * page_size
    return rows[start : start + page_size], {"page": page, "page_size": page_size, "total": total}


def _check_paging(page: object, page_size: object) -> Optional[dict]:
    if not _is_int(page) or page < 1:
        return _refuse("invalid_pagination", "page must be an integer of at least 1.", "page")
    if not _is_int(page_size) or page_size < 1 or page_size > 100:
        return _refuse("invalid_pagination", "page_size must be an integer between 1 and 100.", "page_size")
    return None


def _require_str(value: object, field: str) -> Optional[dict]:
    if not isinstance(value, str) or not value.strip():
        return _refuse("invalid_argument", "%s must be a non-blank string." % field, field)
    return None


def _require_text(value: object, field: str) -> Optional[dict]:
    """Required, non-null and non-empty: an empty body is not a usable inbound item."""
    if not isinstance(value, str) or value == "":
        return _refuse("invalid_argument", "%s must be a non-empty string." % field, field)
    return None


def _optional_str(value: object, field: str) -> Optional[dict]:
    """Optional string parameter: absent (None) or an exact string is accepted."""
    if value is None:
        return None
    if not isinstance(value, str):
        return _refuse("invalid_argument", "%s must be a string or null." % field, field)
    return None


def _check_topics(value: object, field: str = "topic_codes") -> Optional[dict]:
    if value is None:
        return None
    if not isinstance(value, list):
        return _refuse("invalid_argument", "%s must be a list of topic codes." % field, field)
    for entry in value:
        if not isinstance(entry, str) or entry not in TOPICS:
            return _refuse(
                "unknown_topic_code",
                "%s entry %r is not a catalog topic code; choose from %s."
                % (field, entry, TOPICS),
                field,
            )
    return None


def _check_reason(reason_code: object, operation: str, required: bool) -> Optional[dict]:
    if reason_code is None:
        if required:
            return _refuse(
                "reason_code_required",
                "reason_code is required for this %s; choose a code applicable to %s."
                % (operation, operation),
                "reason_code",
            )
        return None
    if not isinstance(reason_code, str) or reason_code not in REASON_APPLIES:
        return _refuse(
            "unknown_reason_code",
            "reason_code %r is not a catalog reason code; choose from %s."
            % (reason_code, sorted(REASON_APPLIES)),
            "reason_code",
        )
    if operation not in REASON_APPLIES[reason_code]:
        return _refuse(
            "reason_code_not_applicable",
            "reason_code %r applies to %s, not %s."
            % (reason_code, REASON_APPLIES[reason_code], operation),
            "reason_code",
        )
    return None


def _check_document_claims(
    kind: object, title: object, doc_date: object, url: object
) -> Optional[dict]:
    """Validate the claimed-provenance shape: a kind needs a title, and claims need a kind."""
    for value, field in ((kind, "claimed_document_kind"), (title, "claimed_document_title"), (url, "claimed_document_url")):
        problem = _optional_str(value, field)
        if problem:
            return problem
    if kind is not None and kind not in CLAIMED_DOCUMENT_KINDS:
        return _refuse(
            "unknown_document_kind",
            "claimed_document_kind must be one of %s." % CLAIMED_DOCUMENT_KINDS,
            "claimed_document_kind",
        )
    if kind is not None and (title is None or not title.strip()):
        return _refuse(
            "claimed_document_title_required",
            "A claimed_document_kind requires a non-blank claimed_document_title: the title is the search handle that travels downstream.",
            "claimed_document_title",
        )
    if kind is None and (title is not None or doc_date is not None or url is not None):
        return _refuse(
            "claimed_document_kind_required",
            "claimed_document_title, claimed_document_date and claimed_document_url require a claimed_document_kind.",
            "claimed_document_kind",
        )
    if doc_date is not None:
        if _parse_date_only(doc_date) is None:
            return _refuse(
                "invalid_document_date",
                "claimed_document_date must be a date-only YYYY-MM-DD value, got %r." % (doc_date,),
                "claimed_document_date",
            )
    return None


def _append_only(label: str, old_rows: List[dict], new_rows: List[dict]) -> None:
    if len(new_rows) < len(old_rows) or new_rows[: len(old_rows)] != old_rows:
        raise ValueError(
            "%s is append-only: every existing entry must be kept unchanged and new entries "
            "may only be added after them." % label
        )


# --------------------------------------------------------------------------- models


class Reporter(BaseModel):
    """Seeded newsroom roster entry; read-only lookup data."""

    reporter_id: str = Field(description="Stable roster identifier such as REP-001.")
    display_name: str
    beat: str
    status: Literal["available", "on_assignment", "off_duty"]
    contact_email: str


def _default_reporters() -> Dict[str, Reporter]:
    roster = [
        Reporter(
            reporter_id="REP-001",
            display_name="Marisol Vega",
            beat="city_environment",
            status="available",
            contact_email="m.vega@ardenfallsnews.example",
        ),
        Reporter(
            reporter_id="REP-002",
            display_name="Tobias Grant",
            beat="schools",
            status="available",
            contact_email="t.grant@ardenfallsnews.example",
        ),
        Reporter(
            reporter_id="REP-003",
            display_name="Priya Raman",
            beat="sports",
            status="available",
            contact_email="p.raman@ardenfallsnews.example",
        ),
        Reporter(
            reporter_id="REP-004",
            display_name="Devon Aluko",
            beat="city_environment",
            status="on_assignment",
            contact_email="d.aluko@ardenfallsnews.example",
        ),
        Reporter(
            reporter_id="REP-005",
            display_name="Lena Ortiz",
            beat="business",
            status="off_duty",
            contact_email="l.ortiz@ardenfallsnews.example",
        ),
    ]
    return {row.reporter_id: row for row in roster}


class IntakeAttachment(BaseModel):
    """Metadata for a file forwarded with an intake item; no bytes are stored."""

    attachment_id: str
    intake_reference: str
    file_name: str
    media_type: str
    byte_size: int = Field(ge=1)
    sha256: str
    received_at: str
    status: Literal["active", "withdrawn"] = "active"
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None


class TriageEntry(BaseModel):
    """One disposition decision on an intake item."""

    disposition: Literal["assign", "hold", "refer", "decline", "duplicate", "logged_in_error"]
    reason_code: Optional[str] = None
    note: Optional[str] = None
    priority: Literal["urgent", "same_day", "routine", "background"]
    topic_codes: List[
        Literal[
            "water_utilities",
            "public_health",
            "city_government",
            "environment",
            "eastside_district",
        ]
    ] = Field(default_factory=list)
    triaged_by: str
    triaged_at: str
    superseded_at: Optional[str] = None


class IntakeCorrection(BaseModel):
    """Append-only audit record of one correction to an intake item."""

    correction_id: str
    corrected_at: str
    corrected_by: str
    reason_code: str
    reason_note: str
    changed_fields: List[str]
    before: Dict[str, Optional[Union[str, List[str]]]]
    after: Dict[str, Optional[Union[str, List[str]]]]


class IntakeItem(BaseModel):
    """The desk's own record of one inbound item."""

    intake_reference: str
    channel: Literal[
        "web_tip_form",
        "tip_hotline",
        "press_release_email",
        "records_response",
        "wire_feed",
        "in_person",
    ]
    received_at: str
    logged_at: str
    logged_by: str
    claimed_sender_name: Optional[str] = None
    claimed_sender_organization: Optional[str] = None
    claimed_contact_email: Optional[str] = None
    claimed_contact_phone: Optional[str] = None
    claimed_document_kind: Optional[
        Literal[
            "utility_notice",
            "state_agency_report",
            "public_meeting_transcript",
            "press_release",
            "public_records_response",
            "wire_story",
            "other",
        ]
    ] = None
    claimed_document_title: Optional[str] = None
    claimed_document_date: Optional[str] = None
    claimed_document_url: Optional[str] = None
    claimed_originator: Optional[str] = None
    body_text: str
    topic_codes: List[
        Literal[
            "water_utilities",
            "public_health",
            "city_government",
            "environment",
            "eastside_district",
        ]
    ] = Field(default_factory=list)
    assignment_reference: Optional[str] = None
    triage: Optional[TriageEntry] = None
    triage_history: List[TriageEntry] = Field(default_factory=list)
    corrections: List[IntakeCorrection] = Field(default_factory=list)
    attachments: List[IntakeAttachment] = Field(default_factory=list)


class AssignmentReporter(BaseModel):
    """The named roster reporter carried on an assignment."""

    reporter_id: str
    display_name: str
    beat: str


class IntakeLink(BaseModel):
    """A corroborating intake item attached to an assignment."""

    intake_reference: str
    linked_at: str
    linked_by: str
    link_reason: str


class Amendment(BaseModel):
    """Append-only audit record of one amendment to an assignment."""

    amended_at: str
    amended_by: str
    reason_code: str
    reason_note: str
    changed_fields: List[str]
    before: Dict[str, Optional[Union[str, List[str], AssignmentReporter]]]
    after: Dict[str, Optional[Union[str, List[str], AssignmentReporter]]]


class EventDetail(BaseModel):
    """Event-specific payload of one assignment event."""

    slug: Optional[str] = None
    brief: Optional[str] = None
    reporter: Optional[AssignmentReporter] = None
    filing_due_at: Optional[str] = None
    priority: Optional[str] = None
    topic_codes: Optional[List[str]] = None
    claimed_document_kind: Optional[str] = None
    claimed_document_title: Optional[str] = None
    claimed_document_date: Optional[str] = None
    intake_reference: Optional[str] = None
    changed_fields: Optional[List[str]] = None
    before: Optional[Dict[str, Optional[Union[str, List[str], AssignmentReporter]]]] = None
    after: Optional[Dict[str, Optional[Union[str, List[str], AssignmentReporter]]]] = None
    withdrawal_note: Optional[str] = None


class AssignmentEvent(BaseModel):
    """One append-only entry in an assignment's history."""

    event_id: str
    assignment_reference: str
    event_type: Literal[
        "opened",
        "amended",
        "intake_linked",
        "intake_unlinked",
        "provenance_corrected",
        "withdrawn",
    ]
    occurred_at: str
    actor: str
    reason_code: Optional[str] = None
    detail: EventDetail = Field(default_factory=EventDetail)


class Assignment(BaseModel):
    """The desking record every downstream member keys on."""

    assignment_reference: str
    slug: str
    brief: str
    reporter: AssignmentReporter
    filing_due_at: str
    priority: Literal["urgent", "same_day", "routine", "background"]
    topic_codes: List[
        Literal[
            "water_utilities",
            "public_health",
            "city_government",
            "environment",
            "eastside_district",
        ]
    ] = Field(default_factory=list)
    status: Literal["open", "withdrawn"] = "open"
    primary_intake_reference: str
    linked_intake_references: List[IntakeLink] = Field(default_factory=list)
    provenance_corrected_at: Optional[str] = None
    opened_at: str
    opened_by: str
    amendments: List[Amendment] = Field(default_factory=list)
    withdrawn_at: Optional[str] = None
    withdrawn_by: Optional[str] = None
    withdrawal_reason_code: Optional[str] = None
    withdrawal_note: Optional[str] = None
    superseded_by_assignment_reference: Optional[str] = None
    history: List[AssignmentEvent] = Field(default_factory=list)


class TipLineModel(BaseModel):
    """Complete TipLine state: intake queue, assignments and the seeded roster."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    day_editor: str = DAY_EDITOR
    intake_seq: int = Field(default=0, ge=0)
    assignment_seq: int = Field(default=0, ge=0)
    attachment_seq: int = Field(default=0, ge=0)
    correction_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)
    reporters: Dict[str, Reporter] = Field(default_factory=_default_reporters)
    intake_items: Dict[str, IntakeItem] = Field(default_factory=dict)
    assignments: Dict[str, Assignment] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Reporter,
    IntakeAttachment,
    TriageEntry,
    IntakeCorrection,
    IntakeItem,
    AssignmentReporter,
    IntakeLink,
    Amendment,
    EventDetail,
    AssignmentEvent,
    Assignment,
    TipLineModel,
]


# --------------------------------------------------------------------------- views


def _intake_state(item: IntakeItem) -> str:
    if item.assignment_reference:
        return "assigned"
    if item.triage is None:
        return "logged"
    if item.triage.disposition in ("logged_in_error", "duplicate"):
        return "retired"
    return "triaged"


def _intake_full_view(item: IntakeItem) -> dict:
    return {
        "intake_reference": item.intake_reference,
        "channel": item.channel,
        "received_at": item.received_at,
        "logged_at": item.logged_at,
        "logged_by": item.logged_by,
        "claimed_sender_name": item.claimed_sender_name,
        "claimed_sender_organization": item.claimed_sender_organization,
        "claimed_contact_email": item.claimed_contact_email,
        "claimed_contact_phone": item.claimed_contact_phone,
        "claimed_document_kind": item.claimed_document_kind,
        "claimed_document_title": item.claimed_document_title,
        "claimed_document_date": item.claimed_document_date,
        "claimed_document_url": item.claimed_document_url,
        "claimed_originator": item.claimed_originator,
        "body_text": item.body_text,
        "topic_codes": list(item.topic_codes),
        "assignment_reference": item.assignment_reference,
        "state": _intake_state(item),
        "triage": item.triage.model_dump() if item.triage is not None else None,
        "triage_history": [row.model_dump() for row in item.triage_history],
        "corrections": [row.model_dump() for row in item.corrections],
        "attachments": [row.model_dump() for row in item.attachments],
    }


def _intake_summary(item: IntakeItem) -> dict:
    return {
        "intake_reference": item.intake_reference,
        "channel": item.channel,
        "received_at": item.received_at,
        "logged_at": item.logged_at,
        "state": _intake_state(item),
        "claimed_sender_name": item.claimed_sender_name,
        "claimed_sender_organization": item.claimed_sender_organization,
        "claimed_document_kind": item.claimed_document_kind,
        "claimed_document_title": item.claimed_document_title,
        "claimed_document_date": item.claimed_document_date,
        "topic_codes": list(item.topic_codes),
        "current_disposition": item.triage.disposition if item.triage is not None else None,
        "priority": item.triage.priority if item.triage is not None else None,
        "assignment_reference": item.assignment_reference,
        "attachment_count": len(item.attachments),
        "body_excerpt": item.body_text[:280],
    }


def _event_view(event: AssignmentEvent) -> dict:
    return {
        "event_id": event.event_id,
        "event_type": event.event_type,
        "occurred_at": event.occurred_at,
        "actor": event.actor,
        "reason_code": event.reason_code,
        "detail": event.detail.model_dump(exclude_none=True),
    }


def _assignment_view(state: TipLineModel, assignment: Assignment) -> dict:
    primary = state.intake_items.get(assignment.primary_intake_reference)
    return {
        "assignment_reference": assignment.assignment_reference,
        "slug": assignment.slug,
        "brief": assignment.brief,
        "reporter": assignment.reporter.model_dump(),
        "filing_due_at": assignment.filing_due_at,
        "priority": assignment.priority,
        "topic_codes": list(assignment.topic_codes),
        "status": assignment.status,
        "primary_intake_reference": assignment.primary_intake_reference,
        "linked_intake_references": [row.model_dump() for row in assignment.linked_intake_references],
        "claimed_document_kind": primary.claimed_document_kind if primary is not None else None,
        "claimed_document_title": primary.claimed_document_title if primary is not None else None,
        "claimed_document_date": primary.claimed_document_date if primary is not None else None,
        "provenance_corrected_at": assignment.provenance_corrected_at,
        "opened_at": assignment.opened_at,
        "opened_by": assignment.opened_by,
        "amendments": [row.model_dump() for row in assignment.amendments],
        "withdrawn_at": assignment.withdrawn_at,
        "withdrawn_by": assignment.withdrawn_by,
        "withdrawal_reason_code": assignment.withdrawal_reason_code,
        "withdrawal_note": assignment.withdrawal_note,
        "superseded_by_assignment_reference": assignment.superseded_by_assignment_reference,
        "history": [_event_view(row) for row in assignment.history],
    }


def _assignment_summary(state: TipLineModel, assignment: Assignment) -> dict:
    primary = state.intake_items.get(assignment.primary_intake_reference)
    return {
        "assignment_reference": assignment.assignment_reference,
        "slug": assignment.slug,
        "reporter": assignment.reporter.model_dump(),
        "filing_due_at": assignment.filing_due_at,
        "priority": assignment.priority,
        "topic_codes": list(assignment.topic_codes),
        "status": assignment.status,
        "primary_intake_reference": assignment.primary_intake_reference,
        "linked_intake_references": [row.model_dump() for row in assignment.linked_intake_references],
        "claimed_document_kind": primary.claimed_document_kind if primary is not None else None,
        "claimed_document_title": primary.claimed_document_title if primary is not None else None,
        "claimed_document_date": primary.claimed_document_date if primary is not None else None,
        "provenance_corrected_at": assignment.provenance_corrected_at,
        "superseded_by_assignment_reference": assignment.superseded_by_assignment_reference,
        "opened_at": assignment.opened_at,
    }


# --------------------------------------------------------------------------- authoring


AUTHORING_POLICY = {
    "seed": ["/intake_items", "/assignments"],
    "advance": [],
    "protected": [
        "/current_time",
        "/day_editor",
        "/intake_seq",
        "/assignment_seq",
        "/attachment_seq",
        "/correction_seq",
        "/event_seq",
        "/reporters",
    ],
    "collections": {
        "/intake_items": {
            "key": "intake_reference",
            "counter": "/intake_seq",
            "counter_prefix": "IN-2026-",
            "counter_offset": 0,
        },
        "/assignments": {
            "key": "assignment_reference",
            "counter": "/assignment_seq",
            "counter_prefix": "ASG-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check for Seed/Advance edits."""
    before_state = TipLineModel(**(before or {}))
    after_state = TipLineModel(**(after or {}))

    for ref, item in after_state.intake_items.items():
        if item.intake_reference != ref:
            raise ValueError(
                "intake_items[%s]: intake_reference must equal the collection key, got %r"
                % (ref, item.intake_reference)
            )
        if item.channel not in CHANNELS:
            raise ValueError(
                "intake item %s: channel %r is not in the catalog %s" % (ref, item.channel, CHANNELS)
            )
        for topic in item.topic_codes:
            if topic not in TOPICS:
                raise ValueError(
                    "intake item %s: topic code %r is not in the catalog %s" % (ref, topic, TOPICS)
                )
        if item.claimed_document_kind and not (item.claimed_document_title or "").strip():
            raise ValueError(
                "intake item %s: claimed_document_kind %r requires a non-blank claimed_document_title"
                % (ref, item.claimed_document_kind)
            )
        if (
            item.claimed_document_title or item.claimed_document_date or item.claimed_document_url
        ) and not item.claimed_document_kind:
            raise ValueError(
                "intake item %s: claimed_document_title/date/url require a claimed_document_kind"
                % ref
            )
        if item.claimed_document_date is not None and _parse_date_only(item.claimed_document_date) is None:
            raise ValueError(
                "intake item %s: claimed_document_date %r must be a date-only YYYY-MM-DD value"
                % (ref, item.claimed_document_date)
            )
        received = _parse_instant(item.received_at)
        logged = _parse_instant(item.logged_at)
        if received is None or logged is None:
            raise ValueError(
                "intake item %s: received_at and logged_at must be ISO 8601 instants with an offset"
                % ref
            )
        if received > logged:
            raise ValueError(
                "intake item %s: received_at %s is later than logged_at %s"
                % (ref, item.received_at, item.logged_at)
            )
        for attachment in item.attachments:
            if attachment.intake_reference != ref:
                raise ValueError(
                    "intake item %s: attachment %s names intake_reference %r"
                    % (ref, attachment.attachment_id, attachment.intake_reference)
                )
            if attachment.status == "withdrawn" and not attachment.withdrawn_at:
                raise ValueError(
                    "intake item %s: withdrawn attachment %s needs a withdrawn_at instant"
                    % (ref, attachment.attachment_id)
                )
        old = before_state.intake_items.get(ref)
        if old is not None:
            if old.logged_at != item.logged_at or old.logged_by != item.logged_by:
                raise ValueError(
                    "intake item %s: logged_at and logged_by are fixed at creation" % ref
                )
            _append_only(
                "intake item %s triage_history" % ref,
                [row.model_dump() for row in old.triage_history],
                [row.model_dump() for row in item.triage_history],
            )
            _append_only(
                "intake item %s corrections" % ref,
                [row.model_dump() for row in old.corrections],
                [row.model_dump() for row in item.corrections],
            )
            kept = {row.attachment_id: row for row in item.attachments}
            for previous in old.attachments:
                current = kept.get(previous.attachment_id)
                if current is None:
                    raise ValueError(
                        "intake item %s: attachment %s cannot be removed; withdraw it instead"
                        % (ref, previous.attachment_id)
                    )
                if (
                    current.file_name != previous.file_name
                    or current.sha256 != previous.sha256
                    or current.byte_size != previous.byte_size
                    or current.media_type != previous.media_type
                    or current.received_at != previous.received_at
                ):
                    raise ValueError(
                        "intake item %s: attachment %s content identity is immutable"
                        % (ref, previous.attachment_id)
                    )

    slugs: Dict[str, str] = {}
    for ref, assignment in after_state.assignments.items():
        if assignment.assignment_reference != ref:
            raise ValueError(
                "assignments[%s]: assignment_reference must equal the collection key, got %r"
                % (ref, assignment.assignment_reference)
            )
        if not re.match(SLUG_PATTERN, assignment.slug or ""):
            raise ValueError(
                "assignment %s: slug %r must be lowercase words joined by single hyphens"
                % (ref, assignment.slug)
            )
        if assignment.slug in slugs:
            raise ValueError(
                "assignment %s: slug %r is already used by %s"
                % (ref, assignment.slug, slugs[assignment.slug])
            )
        slugs[assignment.slug] = ref
        reporter = after_state.reporters.get(assignment.reporter.reporter_id)
        if reporter is None:
            raise ValueError(
                "assignment %s: reporter %r is not on the roster" % (ref, assignment.reporter.reporter_id)
            )
        if _parse_instant(assignment.filing_due_at) is None:
            raise ValueError(
                "assignment %s: filing_due_at %r must be an ISO 8601 instant with an offset"
                % (ref, assignment.filing_due_at)
            )
        primary = after_state.intake_items.get(assignment.primary_intake_reference)
        if primary is None:
            raise ValueError(
                "assignment %s: primary_intake_reference %r does not exist"
                % (ref, assignment.primary_intake_reference)
            )
        allowed_primary_refs = {ref}
        if assignment.superseded_by_assignment_reference:
            successor = after_state.assignments.get(
                assignment.superseded_by_assignment_reference
            )
            if successor is None:
                raise ValueError(
                    "assignment %s: superseded_by_assignment_reference %r does not exist"
                    % (ref, assignment.superseded_by_assignment_reference)
                )
            allowed_primary_refs.add(successor.assignment_reference)
        if primary.assignment_reference not in allowed_primary_refs:
            raise ValueError(
                "assignment %s: primary intake item %s must carry assignment_reference %s, not %r"
                % (ref, primary.intake_reference, ref, primary.assignment_reference)
            )
        for link in assignment.linked_intake_references:
            linked = after_state.intake_items.get(link.intake_reference)
            if linked is None:
                raise ValueError(
                    "assignment %s: linked intake item %r does not exist" % (ref, link.intake_reference)
                )
            if linked.assignment_reference != ref:
                raise ValueError(
                    "assignment %s: linked intake item %s must carry assignment_reference %s, not %r"
                    % (ref, link.intake_reference, ref, linked.assignment_reference)
                )
            if link.intake_reference == assignment.primary_intake_reference:
                raise ValueError(
                    "assignment %s: intake item %s is the primary and cannot also be a secondary link"
                    % (ref, link.intake_reference)
                )
        if assignment.status == "withdrawn" and not assignment.withdrawn_at:
            raise ValueError("assignment %s: a withdrawn assignment needs withdrawn_at" % ref)
        old_assignment = before_state.assignments.get(ref)
        if old_assignment is not None:
            if old_assignment.slug != assignment.slug:
                raise ValueError(
                    "assignment %s: slug is immutable (%r), withdraw and reopen instead"
                    % (ref, old_assignment.slug)
                )
            if old_assignment.primary_intake_reference != assignment.primary_intake_reference:
                raise ValueError("assignment %s: primary_intake_reference is immutable" % ref)
            if (
                old_assignment.opened_at != assignment.opened_at
                or old_assignment.opened_by != assignment.opened_by
            ):
                raise ValueError("assignment %s: opened_at and opened_by are fixed at opening" % ref)
            if old_assignment.status == "withdrawn" and assignment.status != "withdrawn":
                raise ValueError("assignment %s: withdrawn is terminal" % ref)
            _append_only(
                "assignment %s amendments" % ref,
                [row.model_dump() for row in old_assignment.amendments],
                [row.model_dump() for row in assignment.amendments],
            )
            _append_only(
                "assignment %s history" % ref,
                [row.model_dump() for row in old_assignment.history],
                [row.model_dump() for row in assignment.history],
            )

    for ref, item in after_state.intake_items.items():
        if not item.assignment_reference:
            continue
        assignment = after_state.assignments.get(item.assignment_reference)
        if assignment is None:
            raise ValueError(
                "intake item %s: assignment_reference %r does not exist"
                % (ref, item.assignment_reference)
            )
        linked_refs = [row.intake_reference for row in assignment.linked_intake_references]
        if assignment.primary_intake_reference != ref and ref not in linked_refs:
            raise ValueError(
                "intake item %s: assignment %s lists it neither as primary nor as a secondary link"
                % (ref, item.assignment_reference)
            )


# --------------------------------------------------------------------------- environment


class TipLine:
    """Arden Falls newsroom intake-and-assignment desk, run by the day editor."""

    def __init__(self, config: dict):
        self.config = TipLineModel(**config)

    # -- shared internals ---------------------------------------------------

    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            raise ValueError("current_time is not a valid instant")
        return parsed

    def _now_iso(self) -> str:
        return _fmt_instant(self._now())

    def _commit(self, candidate: TipLineModel) -> TipLineModel:
        self.config = TipLineModel(**candidate.model_dump())
        return self.config

    def _reporter_view(self, reporter_id: str) -> Optional[AssignmentReporter]:
        row = self.config.reporters.get(reporter_id)
        if row is None:
            return None
        return AssignmentReporter(
            reporter_id=row.reporter_id, display_name=row.display_name, beat=row.beat
        )

    def _mint_event_id(self, candidate: TipLineModel) -> str:
        taken = set()
        for assignment in candidate.assignments.values():
            for event in assignment.history:
                taken.add(event.event_id)
        while True:
            candidate.event_seq += 1
            event_id = "EVT-%06d" % candidate.event_seq
            if event_id not in taken:
                return event_id

    def _mint_attachment_id(self, candidate: TipLineModel) -> str:
        taken = set()
        for item in candidate.intake_items.values():
            for attachment in item.attachments:
                taken.add(attachment.attachment_id)
        while True:
            candidate.attachment_seq += 1
            attachment_id = "ATT-%06d" % candidate.attachment_seq
            if attachment_id not in taken:
                return attachment_id

    def _mint_correction_id(self, candidate: TipLineModel) -> str:
        taken = set()
        for item in candidate.intake_items.values():
            for correction in item.corrections:
                taken.add(correction.correction_id)
        while True:
            candidate.correction_seq += 1
            correction_id = "COR-%06d" % candidate.correction_seq
            if correction_id not in taken:
                return correction_id

    def _mint_intake_reference(self, candidate: TipLineModel) -> str:
        year = self._now().year
        while True:
            candidate.intake_seq += 1
            reference = "IN-%d-%04d" % (year, candidate.intake_seq)
            if reference not in candidate.intake_items:
                return reference

    def _mint_assignment_reference(self, candidate: TipLineModel) -> str:
        year = self._now().year
        while True:
            candidate.assignment_seq += 1
            reference = "ASG-%d-%04d" % (year, candidate.assignment_seq)
            if reference not in candidate.assignments:
                return reference


    # -- discovery ----------------------------------------------------------

    @tool
    def get_reference_data(
        self,
        catalog: Optional[
            Literal[
                "channels",
                "dispositions",
                "reason_codes",
                "priorities",
                "topics",
                "claimed_document_kinds",
                "assignment_statuses",
                "intake_states",
            ]
        ] = None,
    ) -> dict:
        """Reads the closed catalogs the desk chooses every code from.

        Args:
            catalog: Optional single catalog to return: channels, dispositions,
                reason_codes, priorities, topics, claimed_document_kinds,
                assignment_statuses or intake_states. Omit to return all of them.

        Returns:
            `success` with `catalogs` mapping each requested catalog name to its codes;
            reason_codes entries carry `code` and the `applies_to` operations. An unknown
            catalog name is refused with `error`.
        """
        snapshot = {
            "channels": list(CHANNELS),
            "dispositions": list(DISPOSITIONS),
            "reason_codes": [
                {"code": row["code"], "applies_to": list(row["applies_to"])} for row in REASON_CODES
            ],
            "priorities": list(PRIORITIES),
            "topics": list(TOPICS),
            "claimed_document_kinds": list(CLAIMED_DOCUMENT_KINDS),
            "assignment_statuses": list(ASSIGNMENT_STATUSES),
            "intake_states": list(INTAKE_STATES),
        }
        if catalog is None:
            return {"success": True, "catalogs": snapshot}
        if not isinstance(catalog, str) or catalog not in snapshot:
            return _refuse(
                "unknown_catalog",
                "No catalog named %r; choose one of %s." % (catalog, sorted(snapshot)),
                "catalog",
            )
        return {"success": True, "catalogs": {catalog: snapshot[catalog]}}

    @tool
    def list_reporters(
        self,
        beat: Optional[str] = None,
        status: Optional[Literal["available", "on_assignment", "off_duty"]] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Lists the seeded newsroom reporter roster so a reporter_id can be chosen.

        Args:
            beat: Optional exact beat filter, e.g. city_environment, schools, sports,
                business. Unknown values return an empty list.
            status: Optional filter: available, on_assignment or off_duty.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 25, maximum 100.

        Returns:
            `success` with `reporters` ordered by reporter_id and a `pagination` object
            carrying page, page_size and total. Only available or on_assignment
            reporters may be named on an assignment.
        """
        problem = _check_paging(page, page_size)
        if problem:
            return problem
        if beat is not None and not isinstance(beat, str):
            return _refuse("invalid_argument", "beat must be a string.", "beat")
        if status is not None and not isinstance(status, str):
            return _refuse(
                "invalid_argument",
                "status must be a string: available, on_assignment or off_duty.",
                "status",
            )
        if status is not None and status not in ("available", "on_assignment", "off_duty"):
            return {
                "success": True,
                "reporters": [],
                "pagination": {"page": page, "page_size": page_size, "total": 0},
            }
        rows = []
        for reporter in sorted(self.config.reporters.values(), key=lambda row: row.reporter_id):
            if beat is not None and reporter.beat != beat:
                continue
            if status is not None and reporter.status != status:
                continue
            rows.append(reporter.model_dump())
        page_rows, pagination = _paginate(rows, page, page_size)
        return {"success": True, "reporters": page_rows, "pagination": pagination}

    @tool
    def list_intake_items(
        self,
        channel: Optional[
            Literal[
                "web_tip_form",
                "tip_hotline",
                "press_release_email",
                "records_response",
                "wire_feed",
                "in_person",
            ]
        ] = None,
        state: Optional[Literal["logged", "triaged", "assigned", "retired"]] = None,
        disposition: Optional[
            Literal["assign", "hold", "refer", "decline", "duplicate", "logged_in_error"]
        ] = None,
        topic_code: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        query: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Searches the intake queue; use get_intake_item for the full raw text.

        Args:
            channel: Optional exact channel from the channel catalog.
            state: Optional derived state: logged, triaged, assigned or retired.
            disposition: Optional current-disposition filter from the disposition catalog.
            topic_code: Optional topic code; matches items carrying that code.
            received_from: Optional inclusive lower bound on received_at, ISO 8601 instant.
            received_to: Optional inclusive upper bound on received_at, ISO 8601 instant.
            query: Optional case-insensitive text search over body_text, claimed_sender_name
                and claimed_sender_organization.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 25, maximum 100.

        Returns:
            `success` with `items` newest-received first, each carrying a 280-character
            `body_excerpt`, and a `pagination` object with page, page_size and total.
        """
        problem = _check_paging(page, page_size)
        if problem:
            return problem
        if channel is not None and channel not in CHANNELS:
            return _refuse(
                "unknown_channel", "channel must be one of %s." % CHANNELS, "channel"
            )
        if state is not None and state not in INTAKE_STATES:
            return _refuse("unknown_state", "state must be one of %s." % INTAKE_STATES, "state")
        if disposition is not None and disposition not in DISPOSITIONS:
            return _refuse(
                "unknown_disposition",
                "disposition must be one of %s." % DISPOSITIONS,
                "disposition",
            )
        if topic_code is not None and topic_code not in TOPICS:
            return _refuse(
                "unknown_topic_code", "topic_code must be one of %s." % TOPICS, "topic_code"
            )
        if query is not None and not isinstance(query, str):
            return _refuse("invalid_argument", "query must be a string.", "query")
        lower_bound = None
        if received_from is not None:
            lower_bound = _parse_instant(received_from)
            if lower_bound is None:
                return _refuse(
                    "invalid_instant",
                    "received_from must be an ISO 8601 instant with an offset.",
                    "received_from",
                )
        upper_bound = None
        if received_to is not None:
            upper_bound = _parse_instant(received_to)
            if upper_bound is None:
                return _refuse(
                    "invalid_instant",
                    "received_to must be an ISO 8601 instant with an offset.",
                    "received_to",
                )
        needle = query.lower() if isinstance(query, str) else None
        rows = []
        for item in self.config.intake_items.values():
            if channel is not None and item.channel != channel:
                continue
            if state is not None and _intake_state(item) != state:
                continue
            if disposition is not None and (
                item.triage is None or item.triage.disposition != disposition
            ):
                continue
            if topic_code is not None and topic_code not in item.topic_codes:
                continue
            received = _parse_instant(item.received_at)
            if lower_bound is not None and (received is None or received < lower_bound):
                continue
            if upper_bound is not None and (received is None or received > upper_bound):
                continue
            if needle is not None:
                haystack = " | ".join(
                    [
                        item.body_text or "",
                        item.claimed_sender_name or "",
                        item.claimed_sender_organization or "",
                    ]
                ).lower()
                if needle not in haystack:
                    continue
            rows.append(item)
        rows.sort(key=lambda row: row.intake_reference, reverse=True)
        rows.sort(key=lambda row: _parse_instant(row.received_at), reverse=True)
        page_rows, pagination = _paginate([_intake_summary(row) for row in rows], page, page_size)
        return {"success": True, "items": page_rows, "pagination": pagination}

    @tool
    def get_intake_item(self, intake_reference: str) -> dict:
        """Reads one intake item in full: claims, receipt time, raw text and audit trails.

        Args:
            intake_reference: The item's reference, e.g. IN-2026-0001, from
                list_intake_items, log_intake_item or a get_assignment readback.

        Returns:
            `success` with `intake_item` carrying the raw body_text, attachments, current
            triage with triage_history, corrections with before/after, the
            assignment_reference and the derived state. Unknown references are refused.
        """
        problem = _require_str(intake_reference, "intake_reference")
        if problem:
            return problem
        item = self.config.intake_items.get(intake_reference)
        if item is None:
            return _refuse(
                "intake_item_not_found",
                "No intake item %s." % intake_reference,
                "intake_reference",
            )
        return {"success": True, "intake_item": _intake_full_view(item)}

    # -- intake writes ------------------------------------------------------

    @tool
    def log_intake_item(
        self,
        channel: Literal[
            "web_tip_form",
            "tip_hotline",
            "press_release_email",
            "records_response",
            "wire_feed",
            "in_person",
        ],
        body_text: str,
        received_at: Optional[str] = None,
        claimed_sender_name: Optional[str] = None,
        claimed_sender_organization: Optional[str] = None,
        claimed_contact_email: Optional[str] = None,
        claimed_contact_phone: Optional[str] = None,
        claimed_document_kind: Optional[
            Literal[
                "utility_notice",
                "state_agency_report",
                "public_meeting_transcript",
                "press_release",
                "public_records_response",
                "wire_story",
                "other",
            ]
        ] = None,
        claimed_document_title: Optional[str] = None,
        claimed_document_date: Optional[str] = None,
        claimed_document_url: Optional[str] = None,
        claimed_originator: Optional[str] = None,
        topic_codes: Optional[
            List[
                Literal[
                    "water_utilities",
                    "public_health",
                    "city_government",
                    "environment",
                    "eastside_district",
                ]
            ]
        ] = None,
    ) -> dict:
        """Logs one inbound item with the desk's own receipt instant and claimed provenance.

        Args:
            channel: Route the item arrived by: web_tip_form, tip_hotline,
                press_release_email, records_response, wire_feed or in_person.
            body_text: The raw inbound text; held only in intake, never copied to an assignment.
            received_at: Desk receipt instant, ISO 8601 with an offset (e.g.
                2026-07-20T13:05:00Z). Defaults to the current clock; may be earlier for a
                forwarded item but never later than now.
            claimed_sender_name: The sender's claimed name, unverified; omit for an anonymous tip.
            claimed_sender_organization: The sender's claimed organization, unverified.
            claimed_contact_email: The sender's claimed e-mail address, unverified.
            claimed_contact_phone: The sender's claimed phone number, unverified.
            claimed_document_kind: utility_notice, state_agency_report,
                public_meeting_transcript, press_release, public_records_response, wire_story or
                other. Requires claimed_document_title.
            claimed_document_title: The sender's claimed document title, verbatim; the search
                handle that travels to the assignment readback. Required and non-blank
                whenever claimed_document_kind is given.
            claimed_document_date: The sender's claimed document date, date only YYYY-MM-DD;
                never promoted to receipt evidence.
            claimed_document_url: The sender's claimed document location; a claim, not evidence.
            claimed_originator: For wire items and press releases, the claimed originating service
                or issuing organization.
            topic_codes: Zero or more catalog topic codes.

        Returns:
            `success` with the complete `intake_item` (state logged) including the minted
            intake_reference, which triage, corrections and the assignment all cite.
        """
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _refuse("unknown_channel", "channel must be one of %s." % CHANNELS, "channel")
        problem = _require_text(body_text, "body_text")
        if problem:
            return problem
        for value, field in (
            (claimed_sender_name, "claimed_sender_name"),
            (claimed_sender_organization, "claimed_sender_organization"),
            (claimed_contact_email, "claimed_contact_email"),
            (claimed_contact_phone, "claimed_contact_phone"),
            (claimed_originator, "claimed_originator"),
        ):
            problem = _optional_str(value, field)
            if problem:
                return problem
        problem = _check_document_claims(
            claimed_document_kind, claimed_document_title, claimed_document_date, claimed_document_url
        )
        if problem:
            return problem
        problem = _check_topics(topic_codes)
        if problem:
            return problem

        now = self._now()
        if received_at is None:
            received = now
        else:
            received = _parse_instant(received_at)
            if received is None:
                return _refuse(
                    "invalid_instant",
                    "received_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T13:05:00Z.",
                    "received_at",
                )
            if received > now:
                return _refuse(
                    "received_at_in_future",
                    "received_at %s is later than the current clock %s."
                    % (_fmt_instant(received), self._now_iso()),
                    "received_at",
                )

        candidate = TipLineModel(**self.config.model_dump())
        reference = self._mint_intake_reference(candidate)
        item = IntakeItem(
            intake_reference=reference,
            channel=channel,
            received_at=_fmt_instant(received),
            logged_at=self._now_iso(),
            logged_by=self.config.day_editor,
            claimed_sender_name=claimed_sender_name,
            claimed_sender_organization=claimed_sender_organization,
            claimed_contact_email=claimed_contact_email,
            claimed_contact_phone=claimed_contact_phone,
            claimed_document_kind=claimed_document_kind,
            claimed_document_title=claimed_document_title,
            claimed_document_date=claimed_document_date,
            claimed_document_url=claimed_document_url,
            claimed_originator=claimed_originator,
            body_text=body_text,
            topic_codes=list(topic_codes or []),
        )
        candidate.intake_items[reference] = item
        committed = self._commit(candidate)
        return {"success": True, "intake_item": _intake_full_view(committed.intake_items[reference])}

    @tool
    def register_intake_attachment(
        self,
        intake_reference: str,
        file_name: str,
        media_type: str,
        byte_size: int,
        sha256: str,
    ) -> dict:
        """Records metadata for a file forwarded with an intake item; no bytes are stored.

        Args:
            intake_reference: The item the file arrived with, e.g. IN-2026-0001.
            file_name: The forwarded file's name as received, e.g. eastside-notice.pdf.
            media_type: The file's media type as received, e.g. application/pdf.
            byte_size: Size in bytes; a positive integer.
            sha256: Lowercase 64-character hex SHA-256 of the forwarded file: its content
                identity for comparison with a later library copy.

        Returns:
            `success` with the created `attachment` record including the minted attachment_id
            and status active. Read it back with get_intake_item.
        """
        problem = _require_str(intake_reference, "intake_reference")
        if problem:
            return problem
        item = self.config.intake_items.get(intake_reference)
        if item is None:
            return _refuse(
                "intake_item_not_found",
                "No intake item %s." % intake_reference,
                "intake_reference",
            )
        problem = _require_str(file_name, "file_name")
        if problem:
            return problem
        problem = _require_str(media_type, "media_type")
        if problem:
            return problem
        if not _is_int(byte_size) or byte_size < 1:
            return _refuse(
                "invalid_byte_size", "byte_size must be a positive integer.", "byte_size"
            )
        if not isinstance(sha256, str) or not re.match(SHA256_PATTERN, sha256):
            return _refuse(
                "invalid_sha256",
                "sha256 must be 64 lowercase hexadecimal characters.",
                "sha256",
            )
        for existing in item.attachments:
            if existing.status == "active" and existing.sha256 == sha256:
                return _refuse(
                    "attachment_already_registered",
                    "An active attachment with this sha256 is already registered on %s."
                    % intake_reference,
                    "sha256",
                )

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.intake_items[intake_reference]
        attachment = IntakeAttachment(
            attachment_id=self._mint_attachment_id(candidate),
            intake_reference=intake_reference,
            file_name=file_name,
            media_type=media_type,
            byte_size=byte_size,
            sha256=sha256,
            received_at=target.received_at,
        )
        target.attachments = list(target.attachments) + [attachment]
        committed = self._commit(candidate)
        stored = committed.intake_items[intake_reference]
        created = [row for row in stored.attachments if row.attachment_id == attachment.attachment_id][0]
        return {"success": True, "attachment": created.model_dump()}

    @tool
    def withdraw_intake_attachment(self, attachment_id: str, reason: str) -> dict:
        """Withdraws forwarded-file metadata that turned out to be the wrong file.

        Args:
            attachment_id: The attachment to withdraw, e.g. ATT-000001, from get_intake_item
                or register_intake_attachment.
            reason: Why the metadata is withdrawn, e.g. 'Forwarded the wrong PDF; resident
                re-sent the notice.'

        Returns:
            `success` with the updated `attachment` showing status withdrawn, withdrawn_at and
            withdrawal_reason; the parent item and its claimed provenance are untouched.
        """
        problem = _require_str(attachment_id, "attachment_id")
        if problem:
            return problem
        problem = _require_str(reason, "reason")
        if problem:
            return problem
        found = None
        for item in self.config.intake_items.values():
            for attachment in item.attachments:
                if attachment.attachment_id == attachment_id:
                    found = (item.intake_reference, attachment)
        if found is None:
            return _refuse(
                "attachment_not_found",
                "No attachment %s." % attachment_id,
                "attachment_id",
            )
        parent_ref, attachment = found
        if attachment.status == "withdrawn":
            return _refuse(
                "attachment_already_withdrawn",
                "Attachment %s is already withdrawn." % attachment_id,
                "attachment_id",
            )
        candidate = TipLineModel(**self.config.model_dump())
        for attachment_row in candidate.intake_items[parent_ref].attachments:
            if attachment_row.attachment_id == attachment_id:
                attachment_row.status = "withdrawn"
                attachment_row.withdrawn_at = self._now_iso()
                attachment_row.withdrawal_reason = reason
        committed = self._commit(candidate)
        for attachment_row in committed.intake_items[parent_ref].attachments:
            if attachment_row.attachment_id == attachment_id:
                return {"success": True, "attachment": attachment_row.model_dump()}
        return _refuse("attachment_not_found", "No attachment %s." % attachment_id, "attachment_id")

    @tool
    def correct_intake_item(
        self,
        intake_reference: str,
        reason_code: str,
        reason_note: str,
        received_at: Optional[str] = None,
        channel: Optional[
            Literal[
                "web_tip_form",
                "tip_hotline",
                "press_release_email",
                "records_response",
                "wire_feed",
                "in_person",
            ]
        ] = None,
        claimed_sender_name: Optional[str] = None,
        claimed_sender_organization: Optional[str] = None,
        claimed_contact_email: Optional[str] = None,
        claimed_contact_phone: Optional[str] = None,
        claimed_document_kind: Optional[
            Literal[
                "utility_notice",
                "state_agency_report",
                "public_meeting_transcript",
                "press_release",
                "public_records_response",
                "wire_story",
                "other",
            ]
        ] = None,
        claimed_document_title: Optional[str] = None,
        claimed_document_date: Optional[str] = None,
        claimed_document_url: Optional[str] = None,
        claimed_originator: Optional[str] = None,
        body_text: Optional[str] = None,
        topic_codes: Optional[
            List[
                Literal[
                    "water_utilities",
                    "public_health",
                    "city_government",
                    "environment",
                    "eastside_district",
                ]
            ]
        ] = None,
    ) -> dict:
        """Corrects a logged intake item under an audited reason, keeping before and after values.

        Args:
            intake_reference: The item to correct, e.g. IN-2026-0001.
            reason_code: Catalog reason applicable to correction, e.g. wrong_sender_claimed,
                wrong_received_time, unsourced_claim.
            reason_note: The editor's explanation of what was wrong and what it is now.
            received_at: Corrected desk receipt instant, ISO 8601 with an offset; not later
                than the current clock nor earlier than the item's earliest attachment receipt.
            channel: Corrected channel from the channel catalog.
            claimed_sender_name: Corrected claimed sender name.
            claimed_sender_organization: Corrected claimed sender organization.
            claimed_contact_email: Corrected claimed contact e-mail.
            claimed_contact_phone: Corrected claimed contact phone.
            claimed_document_kind: Corrected claimed document kind; requires a claimed title.
            claimed_document_title: Corrected claimed document title, verbatim; must stay
                non-blank while a claimed_document_kind is claimed.
            claimed_document_date: Corrected claimed document date, date only YYYY-MM-DD.
            claimed_document_url: Corrected claimed document location.
            claimed_originator: Corrected claimed originating service or issuing organization.
            body_text: Corrected raw inbound text; stays in intake only.
            topic_codes: Replacement set of catalog topic codes; replaces the current list.

        Returns:
            `success` with the complete updated `intake_item` including the new corrections
            entry; when the item feeds an open assignment its provenance_corrected_at is set.
        """
        problem = _require_str(intake_reference, "intake_reference")
        if problem:
            return problem
        item = self.config.intake_items.get(intake_reference)
        if item is None:
            return _refuse(
                "intake_item_not_found",
                "No intake item %s." % intake_reference,
                "intake_reference",
            )
        problem = _check_reason(reason_code, "correction", True)
        if problem:
            return problem
        problem = _require_str(reason_note, "reason_note")
        if problem:
            return problem

        supplied: Dict[str, object] = {}
        for value, field in (
            (received_at, "received_at"),
            (channel, "channel"),
            (claimed_sender_name, "claimed_sender_name"),
            (claimed_sender_organization, "claimed_sender_organization"),
            (claimed_contact_email, "claimed_contact_email"),
            (claimed_contact_phone, "claimed_contact_phone"),
            (claimed_document_kind, "claimed_document_kind"),
            (claimed_document_title, "claimed_document_title"),
            (claimed_document_date, "claimed_document_date"),
            (claimed_document_url, "claimed_document_url"),
            (claimed_originator, "claimed_originator"),
            (body_text, "body_text"),
            (topic_codes, "topic_codes"),
        ):
            if value is not None:
                supplied[field] = value
        if not supplied:
            return _refuse(
                "no_fields_supplied",
                "Supply at least one field to correct.",
                "intake_reference",
            )

        now = self._now()
        if "received_at" in supplied:
            received = _parse_instant(supplied["received_at"])
            if received is None:
                return _refuse(
                    "invalid_instant",
                    "received_at must be an ISO 8601 instant with an offset.",
                    "received_at",
                )
            if received > now:
                return _refuse(
                    "received_at_in_future",
                    "received_at %s is later than the current clock %s."
                    % (_fmt_instant(received), self._now_iso()),
                    "received_at",
                )
            logged_at = _parse_instant(item.logged_at)
            if logged_at is not None and received > logged_at:
                return _refuse(
                    "received_at_after_logged_at",
                    "received_at %s is later than the item's logged_at %s; the desk cannot record an arrival after it logged the item."
                    % (_fmt_instant(received), item.logged_at),
                    "received_at",
                )
            for attachment in item.attachments:
                attachment_received = _parse_instant(attachment.received_at)
                if attachment_received is not None and received < attachment_received:
                    return _refuse(
                        "received_at_before_attachment",
                        "received_at %s is earlier than attachment %s receipt %s."
                        % (_fmt_instant(received), attachment.attachment_id, attachment.received_at),
                        "received_at",
                    )
        if "channel" in supplied and supplied["channel"] not in CHANNELS:
            return _refuse("unknown_channel", "channel must be one of %s." % CHANNELS, "channel")
        if "body_text" in supplied:
            problem = _require_text(supplied["body_text"], "body_text")
            if problem:
                return problem
        problem = _check_topics(supplied.get("topic_codes"))
        if problem:
            return problem

        resulting_kind = supplied.get("claimed_document_kind", item.claimed_document_kind)
        resulting_title = supplied.get("claimed_document_title", item.claimed_document_title)
        resulting_date = supplied.get("claimed_document_date", item.claimed_document_date)
        resulting_url = supplied.get("claimed_document_url", item.claimed_document_url)
        problem = _check_document_claims(
            resulting_kind, resulting_title, resulting_date, resulting_url
        )
        if problem:
            return problem

        provenance_fields = [
            field
            for field in ("claimed_document_kind", "claimed_document_title", "claimed_document_date")
            if field in supplied and getattr(item, field) != supplied[field]
        ]
        assignment = None
        if item.assignment_reference:
            assignment = self.config.assignments.get(item.assignment_reference)
            if assignment is not None and assignment.status == "withdrawn" and provenance_fields:
                return _refuse(
                    "assignment_withdrawn",
                    "The assignment on %s is withdrawn; open a new assignment instead of rewriting its closed provenance."
                    % intake_reference,
                    provenance_fields[0],
                )

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.intake_items[intake_reference]
        before: Dict[str, object] = {}
        after: Dict[str, object] = {}
        changed: List[str] = []
        for field, value in supplied.items():
            previous = getattr(target, field)
            if field == "received_at":
                new_value: object = _fmt_instant(_parse_instant(value))
            elif field == "topic_codes":
                new_value = list(value)
            else:
                new_value = value
            if previous == new_value:
                continue
            setattr(target, field, new_value)
            changed.append(field)
            before[field] = previous
            after[field] = new_value
        if not changed:
            return _refuse(
                "no_fields_changed",
                "The supplied values match the item already; nothing was corrected.",
                "intake_reference",
            )
        correction = IntakeCorrection(
            correction_id=self._mint_correction_id(candidate),
            corrected_at=self._now_iso(),
            corrected_by=self.config.day_editor,
            reason_code=reason_code,
            reason_note=reason_note,
            changed_fields=changed,
            before=before,
            after=after,
        )
        target.corrections = list(target.corrections) + [correction]

        if assignment is not None and assignment.status == "open":
            provenance_changed = [field for field in provenance_fields if field in changed]
            if provenance_changed:
                target_assignment = candidate.assignments[assignment.assignment_reference]
                target_assignment.provenance_corrected_at = self._now_iso()
                event = AssignmentEvent(
                    event_id=self._mint_event_id(candidate),
                    assignment_reference=target_assignment.assignment_reference,
                    event_type="provenance_corrected",
                    occurred_at=self._now_iso(),
                    actor=self.config.day_editor,
                    reason_code=reason_code,
                    detail=EventDetail(
                        changed_fields=provenance_changed,
                        before={field: before.get(field) for field in provenance_changed},
                        after={field: after.get(field) for field in provenance_changed},
                    ),
                )
                target_assignment.history = list(target_assignment.history) + [event]

        committed = self._commit(candidate)
        return {
            "success": True,
            "intake_item": _intake_full_view(committed.intake_items[intake_reference]),
        }

    @tool
    def triage_intake_item(
        self,
        intake_reference: str,
        disposition: Literal["assign", "hold", "refer", "decline", "duplicate", "logged_in_error"],
        priority: Literal["urgent", "same_day", "routine", "background"],
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        topic_codes: Optional[
            List[
                Literal[
                    "water_utilities",
                    "public_health",
                    "city_government",
                    "environment",
                    "eastside_district",
                ]
            ]
        ] = None,
    ) -> dict:
        """Sets the desk's one disposition on an untriaged intake item.

        Args:
            intake_reference: The untriaged item, e.g. IN-2026-0001.
            disposition: assign, hold, refer, decline, duplicate or logged_in_error. Only
                assign authorises open_assignment.
            priority: urgent, same_day, routine or background.
            reason_code: Catalog reason; required for decline, duplicate and logged_in_error.
            note: Short rationale for the decision.
            topic_codes: Topic codes to apply with this decision; replaces the item's list.

        Returns:
            `success` with the complete updated `intake_item` carrying the current triage entry
            and the derived state (triaged, or retired for logged_in_error and duplicate).
        """
        return self._apply_triage(
            intake_reference, disposition, priority, reason_code, note, topic_codes, False
        )

    @tool
    def retriage_intake_item(
        self,
        intake_reference: str,
        disposition: Literal["assign", "hold", "refer", "decline", "duplicate", "logged_in_error"],
        priority: Literal["urgent", "same_day", "routine", "background"],
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        topic_codes: Optional[
            List[
                Literal[
                    "water_utilities",
                    "public_health",
                    "city_government",
                    "environment",
                    "eastside_district",
                ]
            ]
        ] = None,
    ) -> dict:
        """Re-decides an unassigned triaged item, appending the earlier decision to history.

        Args:
            intake_reference: The unassigned triaged item, e.g. IN-2026-0002.
            disposition: New disposition: assign, hold, refer, decline, duplicate or
                logged_in_error.
            priority: urgent, same_day, routine or background.
            reason_code: Catalog reason for the change; required for decline, duplicate and
                logged_in_error.
            note: Short rationale for the new decision.
            topic_codes: Topic codes to apply with the new decision; replaces the item's list.

        Returns:
            `success` with the complete updated `intake_item` carrying the new current triage and
            the superseded entry in triage_history.
        """
        return self._apply_triage(
            intake_reference, disposition, priority, reason_code, note, topic_codes, True
        )

    def _apply_triage(
        self,
        intake_reference: object,
        disposition: object,
        priority: object,
        reason_code: object,
        note: object,
        topic_codes: object,
        is_retriage: bool,
    ) -> dict:
        problem = _require_str(intake_reference, "intake_reference")
        if problem:
            return problem
        item = self.config.intake_items.get(intake_reference)
        if item is None:
            return _refuse(
                "intake_item_not_found",
                "No intake item %s." % intake_reference,
                "intake_reference",
            )
        if not isinstance(disposition, str) or disposition not in DISPOSITIONS:
            return _refuse(
                "unknown_disposition",
                "disposition must be one of %s." % DISPOSITIONS,
                "disposition",
            )
        if not isinstance(priority, str) or priority not in PRIORITIES:
            return _refuse(
                "unknown_priority", "priority must be one of %s." % PRIORITIES, "priority"
            )
        if item.assignment_reference:
            return _refuse(
                "already_assigned",
                "%s already has assignment %s; amend or withdraw the assignment instead of re-triaging."
                % (intake_reference, item.assignment_reference),
                "intake_reference",
            )
        if is_retriage:
            if item.triage is None:
                return _refuse(
                    "not_triaged",
                    "%s has no triage yet; use triage_intake_item first." % intake_reference,
                    "intake_reference",
                )
        elif item.triage is not None:
            return _refuse(
                "already_triaged",
                "%s is already triaged; use retriage_intake_item to change an unassigned decision."
                % intake_reference,
                "intake_reference",
            )
        requires_reason = disposition in ("decline", "duplicate", "logged_in_error")
        problem = _check_reason(reason_code, "retriage" if is_retriage else "triage", requires_reason)
        if problem:
            return problem
        problem = _optional_str(note, "note")
        if problem:
            return problem
        problem = _check_topics(topic_codes)
        if problem:
            return problem

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.intake_items[intake_reference]
        now_iso = self._now_iso()
        entry = TriageEntry(
            disposition=disposition,
            reason_code=reason_code,
            note=note,
            priority=priority,
            topic_codes=list(topic_codes or []),
            triaged_by=self.config.day_editor,
            triaged_at=now_iso,
        )
        if is_retriage and target.triage is not None:
            superseded = target.triage.model_copy(update={"superseded_at": now_iso})
            target.triage_history = list(target.triage_history) + [superseded]
        target.triage = entry
        if topic_codes is not None:
            target.topic_codes = list(topic_codes)
        committed = self._commit(candidate)
        return {
            "success": True,
            "intake_item": _intake_full_view(committed.intake_items[intake_reference]),
        }

    # -- assignment reads ---------------------------------------------------

    @tool
    def get_assignment(self, assignment_reference: str) -> dict:
        """Reads the assignment handoff record: reference, slug, brief, reporter and window.

        Args:
            assignment_reference: The assignment reference, e.g. ASG-2026-0001, from
                list_assignments or open_assignment.

        Returns:
            `success` with `assignment`: slug, brief, reporter, filing_due_at, priority, topics,
            status, primary and linked intake references, live-resolved claimed_document_kind/
            title/date, amendments, withdrawal fields and the full history. A withdrawn
            assignment still answers. Raw intake text and attachments never appear.
        """
        problem = _require_str(assignment_reference, "assignment_reference")
        if problem:
            return problem
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return _refuse(
                "assignment_not_found",
                "No assignment %s." % assignment_reference,
                "assignment_reference",
            )
        return {"success": True, "assignment": _assignment_view(self.config, assignment)}

    @tool
    def list_assignments(
        self,
        status: Optional[Literal["open", "withdrawn"]] = None,
        reporter_id: Optional[str] = None,
        slug: Optional[str] = None,
        topic_code: Optional[str] = None,
        filing_due_from: Optional[str] = None,
        filing_due_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Finds desking records by status, reporter, slug, topic or filing-window range.

        Args:
            status: Optional status filter: open or withdrawn.
            reporter_id: Optional roster reporter id filter, e.g. REP-001.
            slug: Optional exact slug filter, e.g. eastside-lead-lines.
            topic_code: Optional topic code from the topic catalog.
            filing_due_from: Optional inclusive lower bound on filing_due_at, ISO 8601 instant.
            filing_due_to: Optional inclusive upper bound on filing_due_at, ISO 8601 instant.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 25, maximum 100.

        Returns:
            `success` with `assignments` newest-opened first, each a summary without brief or
            history, and a `pagination` object with page, page_size and total.
        """
        problem = _check_paging(page, page_size)
        if problem:
            return problem
        if status is not None and status not in ASSIGNMENT_STATUSES:
            return _refuse(
                "unknown_status",
                "status must be one of %s." % ASSIGNMENT_STATUSES,
                "status",
            )
        problem = _optional_str(reporter_id, "reporter_id")
        if problem:
            return problem
        problem = _optional_str(slug, "slug")
        if problem:
            return problem
        if topic_code is not None and topic_code not in TOPICS:
            return _refuse(
                "unknown_topic_code", "topic_code must be one of %s." % TOPICS, "topic_code"
            )
        lower_bound = None
        if filing_due_from is not None:
            lower_bound = _parse_instant(filing_due_from)
            if lower_bound is None:
                return _refuse(
                    "invalid_instant",
                    "filing_due_from must be an ISO 8601 instant with an offset.",
                    "filing_due_from",
                )
        upper_bound = None
        if filing_due_to is not None:
            upper_bound = _parse_instant(filing_due_to)
            if upper_bound is None:
                return _refuse(
                    "invalid_instant",
                    "filing_due_to must be an ISO 8601 instant with an offset.",
                    "filing_due_to",
                )
        rows = []
        for assignment in self.config.assignments.values():
            if status is not None and assignment.status != status:
                continue
            if reporter_id is not None and assignment.reporter.reporter_id != reporter_id:
                continue
            if slug is not None and assignment.slug != slug:
                continue
            if topic_code is not None and topic_code not in assignment.topic_codes:
                continue
            due = _parse_instant(assignment.filing_due_at)
            if lower_bound is not None and (due is None or due < lower_bound):
                continue
            if upper_bound is not None and (due is None or due > upper_bound):
                continue
            rows.append(assignment)
        rows.sort(key=lambda row: row.assignment_reference)
        rows.sort(key=lambda row: _parse_instant(row.opened_at), reverse=True)
        page_rows, pagination = _paginate(
            [_assignment_summary(self.config, row) for row in rows], page, page_size
        )
        return {"success": True, "assignments": page_rows, "pagination": pagination}

    @tool
    def list_assignment_events(
        self,
        assignment_reference: str,
        event_type: Optional[
            Literal[
                "opened",
                "amended",
                "intake_linked",
                "intake_unlinked",
                "provenance_corrected",
                "withdrawn",
            ]
        ] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Reads one assignment's append-only event trail in increasing order.

        Args:
            assignment_reference: The assignment whose trail is read, e.g. ASG-2026-0001.
            event_type: Optional filter: opened, amended, intake_linked, intake_unlinked,
                provenance_corrected or withdrawn.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page; defaults to 25, maximum 100.

        Returns:
            `success` with `assignment_reference`, `events` in strictly increasing occurred_at
            order (each with event_id, event_type, actor, reason_code and detail), and a
            `pagination` object with page, page_size and total.
        """
        problem = _require_str(assignment_reference, "assignment_reference")
        if problem:
            return problem
        problem = _check_paging(page, page_size)
        if problem:
            return problem
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return _refuse(
                "assignment_not_found",
                "No assignment %s." % assignment_reference,
                "assignment_reference",
            )
        if event_type is not None and event_type not in EVENT_TYPES:
            return _refuse(
                "unknown_event_type",
                "event_type must be one of %s." % EVENT_TYPES,
                "event_type",
            )
        rows = [row for row in assignment.history if event_type is None or row.event_type == event_type]
        rows.sort(key=lambda row: row.event_id)
        rows.sort(key=lambda row: _parse_instant(row.occurred_at))
        page_rows, pagination = _paginate([_event_view(row) for row in rows], page, page_size)
        return {
            "success": True,
            "assignment_reference": assignment_reference,
            "events": page_rows,
            "pagination": pagination,
        }

    # -- assignment writes --------------------------------------------------

    @tool
    def open_assignment(
        self,
        primary_intake_reference: str,
        slug: str,
        brief: str,
        reporter_id: str,
        filing_due_at: str,
        priority: Literal["urgent", "same_day", "routine", "background"],
        topic_codes: Optional[
            List[
                Literal[
                    "water_utilities",
                    "public_health",
                    "city_government",
                    "environment",
                    "eastside_district",
                ]
            ]
        ] = None,
        replaces_withdrawn_reference: Optional[str] = None,
    ) -> dict:
        """Opens the assignment the reporter carries into StoryDesk from a triaged assign item.

        Args:
            primary_intake_reference: The triaged assign item, e.g. IN-2026-0001; becomes the
                immutable primary_intake_reference.
            slug: Short lowercase hyphenated desking handle, e.g. eastside-lead-lines. Unique
                across all assignments including withdrawn ones and immutable once opened.
            brief: The day editor's own instruction to the reporter; never the tip's raw text.
            reporter_id: Roster reporter id from list_reporters; must be available or
                on_assignment.
            filing_due_at: Filing deadline as an instant with offset, e.g.
                2026-07-20T16:00:00-04:00; must be later than the current clock. Never a
                publication time.
            priority: urgent, same_day, routine or background.
            topic_codes: Catalog topic codes; defaults to the primary item's topics when omitted.
            replaces_withdrawn_reference: Optional withdrawn assignment being replaced after a
                mis_keyed_slug, wrong_primary_item or assignment_opened_in_error withdrawal; it
                receives superseded_by_assignment_reference pointing at the new reference.

        Returns:
            `success` with the new `assignment` as get_assignment returns it, including the minted
            assignment_reference that StoryDesk, SourceIndex and DeskWire key on.
        """
        problem = _require_str(primary_intake_reference, "primary_intake_reference")
        if problem:
            return problem
        item = self.config.intake_items.get(primary_intake_reference)
        if item is None:
            return _refuse(
                "intake_item_not_found",
                "No intake item %s." % primary_intake_reference,
                "primary_intake_reference",
            )
        problem = _require_str(slug, "slug")
        if problem:
            return problem
        if not re.match(SLUG_PATTERN, slug):
            return _refuse(
                "invalid_slug",
                "slug %r must be lowercase words joined by single hyphens, e.g. eastside-lead-lines."
                % slug,
                "slug",
            )
        problem = _require_str(brief, "brief")
        if problem:
            return problem
        if not isinstance(priority, str) or priority not in PRIORITIES:
            return _refuse(
                "unknown_priority", "priority must be one of %s." % PRIORITIES, "priority"
            )
        reporter = self._reporter_view(reporter_id if isinstance(reporter_id, str) else "")
        if reporter is None:
            return _refuse(
                "reporter_not_found",
                "No reporter %r on the roster; list_reporters shows the available ids." % (reporter_id,),
                "reporter_id",
            )
        roster_row = self.config.reporters[reporter.reporter_id]
        if roster_row.status == "off_duty":
            return _refuse(
                "reporter_off_duty",
                "Reporter %s is off_duty and cannot be named on an assignment."
                % reporter.reporter_id,
                "reporter_id",
            )
        due = _parse_instant(filing_due_at)
        if due is None:
            return _refuse(
                "invalid_instant",
                "filing_due_at must be an ISO 8601 instant with an offset, e.g. 2026-07-20T16:00:00-04:00.",
                "filing_due_at",
            )
        if due <= self._now():
            return _refuse(
                "filing_window_not_future",
                "filing_due_at %s must be later than the current clock %s."
                % (_fmt_instant(due), self._now_iso()),
                "filing_due_at",
            )
        problem = _check_topics(topic_codes)
        if problem:
            return problem
        for existing in self.config.assignments.values():
            if existing.slug == slug:
                return _refuse(
                    "slug_in_use",
                    "Slug '%s' is already used by %s (%s). Slugs stay reserved."
                    % (slug, existing.assignment_reference, existing.status),
                    "slug",
                )

        predecessor = None
        if replaces_withdrawn_reference is not None:
            problem = _require_str(replaces_withdrawn_reference, "replaces_withdrawn_reference")
            if problem:
                return problem
            predecessor = self.config.assignments.get(replaces_withdrawn_reference)
            if predecessor is None:
                return _refuse(
                    "assignment_not_found",
                    "No assignment %s." % replaces_withdrawn_reference,
                    "replaces_withdrawn_reference",
                )
            if predecessor.status != "withdrawn":
                return _refuse(
                    "replacement_not_withdrawn",
                    "%s is %s, not withdrawn; only a withdrawn assignment can be replaced."
                    % (predecessor.assignment_reference, predecessor.status),
                    "replaces_withdrawn_reference",
                )
            if predecessor.withdrawal_reason_code not in REPLACEABLE_WITHDRAWAL_REASONS:
                return _refuse(
                    "replacement_reason_not_allowed",
                    "%s was withdrawn for %r; only %s can be replaced."
                    % (
                        predecessor.assignment_reference,
                        predecessor.withdrawal_reason_code,
                        REPLACEABLE_WITHDRAWAL_REASONS,
                    ),
                    "replaces_withdrawn_reference",
                )
            if predecessor.superseded_by_assignment_reference is not None:
                return _refuse(
                    "replacement_already_used",
                    "%s is already replaced by %s."
                    % (
                        predecessor.assignment_reference,
                        predecessor.superseded_by_assignment_reference,
                    ),
                    "replaces_withdrawn_reference",
                )

        if item.assignment_reference:
            if predecessor is None or predecessor.assignment_reference != item.assignment_reference:
                return _refuse(
                    "already_assigned",
                    "%s already has assignment %s; withdraw it and name it in replaces_withdrawn_reference to reopen."
                    % (primary_intake_reference, item.assignment_reference),
                    "primary_intake_reference",
                )
            if predecessor.primary_intake_reference != primary_intake_reference:
                return _refuse(
                    "predecessor_primary_mismatch",
                    "%s was opened from %s, not %s."
                    % (
                        predecessor.assignment_reference,
                        predecessor.primary_intake_reference,
                        primary_intake_reference,
                    ),
                    "replaces_withdrawn_reference",
                )
        elif item.triage is None or item.triage.disposition != "assign":
            return _refuse(
                "intake_not_assignable",
                "%s is not triaged with disposition assign (current disposition %r); triage it first."
                % (
                    primary_intake_reference,
                    item.triage.disposition if item.triage is not None else None,
                ),
                "primary_intake_reference",
            )

        topics = list(topic_codes) if topic_codes is not None else list(item.topic_codes)
        candidate = TipLineModel(**self.config.model_dump())
        reference = self._mint_assignment_reference(candidate)
        now_iso = self._now_iso()
        assignment = Assignment(
            assignment_reference=reference,
            slug=slug,
            brief=brief,
            reporter=reporter,
            filing_due_at=_ardenfalls_local(due),
            priority=priority,
            topic_codes=topics,
            status="open",
            primary_intake_reference=primary_intake_reference,
            opened_at=now_iso,
            opened_by=self.config.day_editor,
        )
        candidate.assignments[reference] = assignment
        event = AssignmentEvent(
            event_id=self._mint_event_id(candidate),
            assignment_reference=reference,
            event_type="opened",
            occurred_at=now_iso,
            actor=self.config.day_editor,
            detail=EventDetail(
                slug=slug,
                brief=brief,
                reporter=reporter,
                filing_due_at=assignment.filing_due_at,
                priority=priority,
                topic_codes=list(topics),
                claimed_document_kind=item.claimed_document_kind,
                claimed_document_title=item.claimed_document_title,
                claimed_document_date=item.claimed_document_date,
            ),
        )
        assignment.history = [event]
        candidate.intake_items[primary_intake_reference].assignment_reference = reference
        if predecessor is not None:
            candidate.assignments[
                predecessor.assignment_reference
            ].superseded_by_assignment_reference = reference
        committed = self._commit(candidate)
        return {
            "success": True,
            "assignment": _assignment_view(committed, committed.assignments[reference]),
        }

    @tool
    def amend_assignment(
        self,
        assignment_reference: str,
        reason_code: str,
        reason_note: str,
        brief: Optional[str] = None,
        reporter_id: Optional[str] = None,
        filing_due_at: Optional[str] = None,
        priority: Optional[Literal["urgent", "same_day", "routine", "background"]] = None,
        topic_codes: Optional[
            List[
                Literal[
                    "water_utilities",
                    "public_health",
                    "city_government",
                    "environment",
                    "eastside_district",
                ]
            ]
        ] = None,
    ) -> dict:
        """Changes an open assignment's brief, reporter, filing window, priority or topics.

        Args:
            assignment_reference: The open assignment to amend, e.g. ASG-2026-0001.
            reason_code: Catalog reason applicable to amendment, e.g. reassigned_reporter,
                window_changed, brief_revised, story_killed.
            reason_note: The editor's explanation of why the assignment changed.
            brief: Replacement brief text; must be non-blank when supplied.
            reporter_id: Replacement reporter id from list_reporters; must be available or
                on_assignment.
            filing_due_at: Replacement filing deadline with offset, e.g.
                2026-07-20T18:00:00-04:00; must be later than the current clock.
            priority: Replacement priority: urgent, same_day, routine or background.
            topic_codes: Replacement topic code set; replaces the current list entirely.

        Returns:
            `success` with the full `assignment` including the new amendments entry; the slug,
            primary item and claimed provenance are not amendable here.
        """
        problem = _require_str(assignment_reference, "assignment_reference")
        if problem:
            return problem
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return _refuse(
                "assignment_not_found",
                "No assignment %s." % assignment_reference,
                "assignment_reference",
            )
        if assignment.status != "open":
            return _refuse(
                "assignment_withdrawn",
                "%s is withdrawn and accepts no amendment." % assignment_reference,
                "assignment_reference",
            )
        problem = _check_reason(reason_code, "amendment", True)
        if problem:
            return problem
        problem = _require_str(reason_note, "reason_note")
        if problem:
            return problem

        supplied: Dict[str, object] = {}
        for value, field in (
            (brief, "brief"),
            (reporter_id, "reporter"),
            (filing_due_at, "filing_due_at"),
            (priority, "priority"),
            (topic_codes, "topic_codes"),
        ):
            if value is not None:
                supplied[field] = value
        if not supplied:
            return _refuse(
                "no_fields_supplied",
                "Supply at least one of brief, reporter_id, filing_due_at, priority or topic_codes.",
                "assignment_reference",
            )

        new_reporter = None
        if "reporter" in supplied:
            new_reporter = self._reporter_view(supplied["reporter"])
            if new_reporter is None:
                return _refuse(
                    "reporter_not_found",
                    "No reporter %r on the roster; list_reporters shows the available ids."
                    % (supplied["reporter"],),
                    "reporter_id",
                )
            if self.config.reporters[new_reporter.reporter_id].status == "off_duty":
                return _refuse(
                    "reporter_off_duty",
                    "Reporter %s is off_duty and cannot be named on an assignment."
                    % new_reporter.reporter_id,
                    "reporter_id",
                )
        if "brief" in supplied:
            problem = _require_str(supplied["brief"], "brief")
            if problem:
                return problem
        if "priority" in supplied and supplied["priority"] not in PRIORITIES:
            return _refuse(
                "unknown_priority", "priority must be one of %s." % PRIORITIES, "priority"
            )
        problem = _check_topics(supplied.get("topic_codes"))
        if problem:
            return problem
        new_due_local = None
        if "filing_due_at" in supplied:
            due = _parse_instant(supplied["filing_due_at"])
            if due is None:
                return _refuse(
                    "invalid_instant",
                    "filing_due_at must be an ISO 8601 instant with an offset.",
                    "filing_due_at",
                )
            if due <= self._now():
                return _refuse(
                    "filing_window_not_future",
                    "filing_due_at %s must be later than the current clock %s."
                    % (_fmt_instant(due), self._now_iso()),
                    "filing_due_at",
                )
            new_due_local = _ardenfalls_local(due)

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.assignments[assignment_reference]
        before: Dict[str, object] = {}
        after: Dict[str, object] = {}
        changed: List[str] = []
        for field, value in supplied.items():
            if field == "reporter":
                new_value: object = new_reporter
                previous: object = target.reporter
            elif field == "filing_due_at":
                new_value = new_due_local
                previous = target.filing_due_at
            elif field == "topic_codes":
                new_value = list(value)
                previous = list(target.topic_codes)
            else:
                new_value = value
                previous = getattr(target, field)
            if previous == new_value:
                continue
            setattr(target, field, new_value)
            changed.append(field)
            before[field] = previous
            after[field] = new_value
        if not changed:
            return _refuse(
                "no_fields_changed",
                "The supplied values match the assignment already; nothing was amended.",
                "assignment_reference",
            )
        now_iso = self._now_iso()
        amendment = Amendment(
            amended_at=now_iso,
            amended_by=self.config.day_editor,
            reason_code=reason_code,
            reason_note=reason_note,
            changed_fields=changed,
            before=before,
            after=after,
        )
        target.amendments = list(target.amendments) + [amendment]
        event = AssignmentEvent(
            event_id=self._mint_event_id(candidate),
            assignment_reference=assignment_reference,
            event_type="amended",
            occurred_at=now_iso,
            actor=self.config.day_editor,
            reason_code=reason_code,
            detail=EventDetail(
                changed_fields=changed,
                before={field: before.get(field) for field in changed},
                after={field: after.get(field) for field in changed},
            ),
        )
        target.history = list(target.history) + [event]
        committed = self._commit(candidate)
        return {
            "success": True,
            "assignment": _assignment_view(committed, committed.assignments[assignment_reference]),
        }

    @tool
    def link_intake_item_to_assignment(
        self, assignment_reference: str, intake_reference: str, link_reason: str
    ) -> dict:
        """Attaches a further corroborating triaged intake item to an open assignment.

        Args:
            assignment_reference: The open assignment, e.g. ASG-2026-0001.
            intake_reference: The corroborating triaged item to attach, e.g. IN-2026-0002; it
                must carry no assignment yet.
            link_reason: Why this item corroborates the assignment, e.g. 'Utility press release
                confirms the notice.'

        Returns:
            `success` with the full `assignment` showing the item in linked_intake_references and
            a new intake_linked event; the primary item's claimed provenance still resolves the
            claimed_document_* fields.
        """
        problem = _require_str(assignment_reference, "assignment_reference")
        if problem:
            return problem
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return _refuse(
                "assignment_not_found",
                "No assignment %s." % assignment_reference,
                "assignment_reference",
            )
        if assignment.status != "open":
            return _refuse(
                "assignment_withdrawn",
                "%s is withdrawn and accepts no new links." % assignment_reference,
                "assignment_reference",
            )
        problem = _require_str(intake_reference, "intake_reference")
        if problem:
            return problem
        item = self.config.intake_items.get(intake_reference)
        if item is None:
            return _refuse(
                "intake_item_not_found",
                "No intake item %s." % intake_reference,
                "intake_reference",
            )
        problem = _require_str(link_reason, "link_reason")
        if problem:
            return problem
        if item.assignment_reference:
            return _refuse(
                "intake_already_linked",
                "%s already belongs to assignment %s."
                % (intake_reference, item.assignment_reference),
                "intake_reference",
            )
        if item.triage is None or item.triage.disposition in ("logged_in_error", "duplicate"):
            return _refuse(
                "intake_not_linkable",
                "%s is not triaged as usable evidence (current disposition %r)."
                % (
                    intake_reference,
                    item.triage.disposition if item.triage is not None else None,
                ),
                "intake_reference",
            )
        if item.intake_reference == assignment.primary_intake_reference:
            return _refuse(
                "already_primary",
                "%s is the primary item of %s and cannot also be a secondary link."
                % (intake_reference, assignment_reference),
                "intake_reference",
            )

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.assignments[assignment_reference]
        now_iso = self._now_iso()
        target.linked_intake_references = list(target.linked_intake_references) + [
            IntakeLink(
                intake_reference=intake_reference,
                linked_at=now_iso,
                linked_by=self.config.day_editor,
                link_reason=link_reason,
            )
        ]
        target.history = list(target.history) + [
            AssignmentEvent(
                event_id=self._mint_event_id(candidate),
                assignment_reference=assignment_reference,
                event_type="intake_linked",
                occurred_at=now_iso,
                actor=self.config.day_editor,
                detail=EventDetail(intake_reference=intake_reference),
            )
        ]
        candidate.intake_items[intake_reference].assignment_reference = assignment_reference
        committed = self._commit(candidate)
        return {
            "success": True,
            "assignment": _assignment_view(committed, committed.assignments[assignment_reference]),
        }

    @tool
    def unlink_intake_item_from_assignment(
        self,
        assignment_reference: str,
        intake_reference: str,
        reason_code: str,
        reason_note: str,
    ) -> dict:
        """Detaches a mistakenly linked secondary intake item, keeping both events readable.

        Args:
            assignment_reference: The open assignment, e.g. ASG-2026-0001.
            intake_reference: The secondary linked item to detach, e.g. IN-2026-0002; the primary
                item cannot be unlinked.
            reason_code: Catalog reason applicable to unlinking: duplicate_link or
                wrong_primary_item.
            reason_note: The editor's explanation of why the link was wrong.

        Returns:
            `success` with the full `assignment` without that link plus an intake_unlinked event;
            the detached item returns to state triaged and can be triaged again.
        """
        problem = _require_str(assignment_reference, "assignment_reference")
        if problem:
            return problem
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return _refuse(
                "assignment_not_found",
                "No assignment %s." % assignment_reference,
                "assignment_reference",
            )
        if assignment.status != "open":
            return _refuse(
                "assignment_withdrawn",
                "%s is withdrawn and accepts no unlinking." % assignment_reference,
                "assignment_reference",
            )
        problem = _require_str(intake_reference, "intake_reference")
        if problem:
            return problem
        if intake_reference == assignment.primary_intake_reference:
            return _refuse(
                "primary_item_not_unlinkable",
                "%s is the primary item; withdraw the assignment and open a replacement instead."
                % intake_reference,
                "intake_reference",
            )
        linked = [row.intake_reference for row in assignment.linked_intake_references]
        if intake_reference not in linked:
            return _refuse(
                "link_not_found",
                "%s is not linked to %s." % (intake_reference, assignment_reference),
                "intake_reference",
            )
        problem = _check_reason(reason_code, "unlink", True)
        if problem:
            return problem
        problem = _require_str(reason_note, "reason_note")
        if problem:
            return problem

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.assignments[assignment_reference]
        target.linked_intake_references = [
            row for row in target.linked_intake_references if row.intake_reference != intake_reference
        ]
        now_iso = self._now_iso()
        target.history = list(target.history) + [
            AssignmentEvent(
                event_id=self._mint_event_id(candidate),
                assignment_reference=assignment_reference,
                event_type="intake_unlinked",
                occurred_at=now_iso,
                actor=self.config.day_editor,
                reason_code=reason_code,
                detail=EventDetail(intake_reference=intake_reference),
            )
        ]
        item = candidate.intake_items.get(intake_reference)
        if item is not None and item.assignment_reference == assignment_reference:
            item.assignment_reference = None
        committed = self._commit(candidate)
        return {
            "success": True,
            "assignment": _assignment_view(committed, committed.assignments[assignment_reference]),
        }

    @tool
    def withdraw_assignment(
        self,
        assignment_reference: str,
        reason_code: str,
        reason_note: str,
    ) -> dict:
        """Kills an open assignment, leaving it terminal and readable while reserving its slug.

        Args:
            assignment_reference: The open assignment to withdraw, e.g. ASG-2026-0001.
            reason_code: Catalog reason applicable to withdrawal: mis_keyed_slug,
                wrong_primary_item, story_killed or assignment_opened_in_error.
            reason_note: The editor's explanation of why the assignment is killed.

        Returns:
            `success` with the full withdrawn `assignment`: reference, slug, brief, reporter and
            window stay readable, the slug stays reserved, and a withdrawn event is appended.
            Reopen with open_assignment and replaces_withdrawn_reference.
        """
        problem = _require_str(assignment_reference, "assignment_reference")
        if problem:
            return problem
        assignment = self.config.assignments.get(assignment_reference)
        if assignment is None:
            return _refuse(
                "assignment_not_found",
                "No assignment %s." % assignment_reference,
                "assignment_reference",
            )
        if assignment.status != "open":
            return _refuse(
                "assignment_withdrawn",
                "%s is already withdrawn." % assignment_reference,
                "assignment_reference",
            )
        problem = _check_reason(reason_code, "withdrawal", True)
        if problem:
            return problem
        problem = _require_str(reason_note, "reason_note")
        if problem:
            return problem

        candidate = TipLineModel(**self.config.model_dump())
        target = candidate.assignments[assignment_reference]
        now_iso = self._now_iso()
        target.status = "withdrawn"
        target.withdrawn_at = now_iso
        target.withdrawn_by = self.config.day_editor
        target.withdrawal_reason_code = reason_code
        target.withdrawal_note = reason_note
        target.history = list(target.history) + [
            AssignmentEvent(
                event_id=self._mint_event_id(candidate),
                assignment_reference=assignment_reference,
                event_type="withdrawn",
                occurred_at=now_iso,
                actor=self.config.day_editor,
                reason_code=reason_code,
                detail=EventDetail(withdrawal_note=reason_note),
            )
        ]
        committed = self._commit(candidate)
        return {
            "success": True,
            "assignment": _assignment_view(committed, committed.assignments[assignment_reference]),
        }


TOOL_CLASS = TipLine
