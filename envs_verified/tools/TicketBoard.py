"""TicketBoard: the support queue system of record for Palmetto Process Supply."""

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database availability
    from zoneinfo import ZoneInfo

    _BUSINESS_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _BUSINESS_TZ = timezone(timedelta(hours=-4))

STATUS_LABELS: Dict[int, str] = {2: "Open", 3: "Pending", 4: "Resolved", 5: "Closed"}
PRIORITY_LABELS: Dict[int, str] = {1: "Low", 2: "Medium", 3: "High", 4: "Urgent"}
STATUS_TRANSITIONS: Dict[int, List[int]] = {2: [3, 4], 3: [2, 4], 4: [2, 5], 5: [2]}
EVENT_TYPES: List[str] = [
    "created",
    "conversation_linked",
    "priority_changed",
    "owner_changed",
    "tags_changed",
    "comment_added",
    "answer_cited",
    "answer_retired",
    "specialist_assigned",
    "response_recorded",
    "response_corrected",
    "reopened",
    "resolved",
    "closed",
    "references_corrected",
]

EventType = Literal[
    "created",
    "conversation_linked",
    "priority_changed",
    "owner_changed",
    "tags_changed",
    "comment_added",
    "answer_cited",
    "answer_retired",
    "specialist_assigned",
    "response_recorded",
    "response_corrected",
    "reopened",
    "resolved",
    "closed",
    "references_corrected",
]

EventValue = Union[str, int, bool, List[str], None]


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant that must carry an explicit UTC offset."""
    if not isinstance(value, str) or value == "":
        raise ValueError("expected an ISO-8601 instant string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO-8601 instant") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} has no UTC offset")
    return parsed


def _to_local(moment: datetime) -> datetime:
    return moment.astimezone(_BUSINESS_TZ)


def _next_opening(moment: datetime) -> datetime:
    """Move a local instant onto the next business-hour instant (Mon-Fri 08:00-18:00)."""
    cursor = moment
    for _ in range(21):
        if cursor.weekday() < 5:
            open_at = cursor.replace(hour=8, minute=0, second=0, microsecond=0)
            close_at = cursor.replace(hour=18, minute=0, second=0, microsecond=0)
            if cursor < open_at:
                return open_at
            if cursor < close_at:
                return cursor
        cursor = (cursor + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
    return cursor


def _add_business_hours(start: str, hours: int) -> str:
    """Advance an ISO instant through the Mon-Fri 08:00-18:00 America/New_York calendar."""
    cursor = _next_opening(_to_local(_parse_instant(start)))
    remaining = int(hours) * 60
    for _ in range(600):
        if remaining <= 0:
            return cursor.isoformat()
        close_at = cursor.replace(hour=18, minute=0, second=0, microsecond=0)
        available = int((close_at - cursor).total_seconds() // 60)
        if remaining <= available:
            return (cursor + timedelta(minutes=remaining)).isoformat()
        remaining -= available
        cursor = _next_opening(
            (cursor + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
        )
    return cursor.isoformat()


def _normalise_tag(value: str) -> str:
    return value.lower().replace(" ", "_")


class SupportQueue(BaseModel):
    group_id: str = Field(description="Opaque queue reference stored on tickets as group_id.")
    name: str
    description: str


class TagCatalogEntry(BaseModel):
    tag: str = Field(description="Lowercase tag with spaces replaced by underscores.")
    description: str


class PriorityPolicy(BaseModel):
    priority: int
    label: str
    first_response_bh: int = Field(ge=1, description="Business hours allowed for a first response.")
    next_response_bh: int = Field(ge=1, description="Business hours allowed for a follow-up response.")


class BusinessCalendar(BaseModel):
    time_zone: str = "America/New_York"
    days: List[str] = Field(default_factory=lambda: ["Mon", "Tue", "Wed", "Thu", "Fri"])
    open_local: str = "08:00"
    close_local: str = "18:00"
    business_hours_per_day: int = 10
    holidays: List[str] = Field(default_factory=list)


class ConversationLink(BaseModel):
    conversation_ref: str
    original_message_ref: str
    linked_at: str


class AnswerRef(BaseModel):
    answer_ref: str
    version: int = Field(ge=1)


class CitedAnswerVersion(BaseModel):
    answer_ref: str
    version: int = Field(ge=1)
    cited_at: str
    actor_ref: str


class SpecialistAssignment(BaseModel):
    specialist_ref: str
    question: str
    group_id: Optional[str] = None
    assigned_at: str


class TicketStats(BaseModel):
    requester_responded_at: Optional[str] = None
    status_updated_at: Optional[str] = None
    reopened_at: Optional[str] = None
    resolved_at: Optional[str] = None
    closed_at: Optional[str] = None
    pending_since: Optional[str] = None


class TicketComment(BaseModel):
    comment_id: str
    ticket_number: str
    author_ref: str
    body: str
    visibility: Literal["internal"] = "internal"
    private: bool = True
    incoming: bool = False
    cited_answer_version: Optional[AnswerRef] = None
    supersedes_comment_id: Optional[str] = None
    created_at: str


class RecordedResponse(BaseModel):
    response_id: str
    ticket_number: str
    conversation_ref: str
    outbound_message_ref: str
    delivery_receipt_ref: str
    recipient_contact_ref: str
    resolution_ref: Optional[str] = None
    resolution_summary: Optional[str] = None
    status_after: Literal[3, 4]
    recorded_at: str
    supersedes_response_id: Optional[str] = None
    superseded_by: Optional[str] = None


class TicketEvent(BaseModel):
    event_id: str
    ticket_number: str
    event_type: EventType
    occurred_at: str
    actor_ref: str
    reason: Optional[str] = None
    before: Optional[Dict[str, EventValue]] = None
    after: Optional[Dict[str, EventValue]] = None


class Ticket(BaseModel):
    ticket_number: str = Field(description="Local queue identifier TB-<year>-<sequence>.")
    subject: str
    status: Literal[2, 3, 4, 5]
    status_label: Literal["Open", "Pending", "Resolved", "Closed"]
    priority: Literal[1, 2, 3, 4]
    priority_label: Literal["Low", "Medium", "High", "Urgent"]
    type: Optional[str] = None
    requester_id: str = Field(description="CustomerDirectory contact_ref the reply must reach.")
    responder_id: Optional[str] = None
    group_id: Optional[str] = None
    assigned_at: Optional[str] = None
    organization_ref: str
    account_ref: str
    conversation_refs: List[ConversationLink] = Field(default_factory=list)
    message_received_at: str
    tags: List[str] = Field(default_factory=list)
    response_stage: Literal["first_response", "follow_up", "waiting_on_customer", "resolved"]
    clock_started_at: str
    next_response_due_at: Optional[str] = None
    reopen_count: int = Field(default=0, ge=0)
    cited_answer_versions: List[CitedAnswerVersion] = Field(default_factory=list)
    specialist_assignments: List[SpecialistAssignment] = Field(default_factory=list)
    resolution_summary: Optional[str] = None
    resolution_ref: Optional[str] = None
    created_at: str
    updated_at: str
    stats: TicketStats = Field(default_factory=TicketStats)


AUTHORING_POLICY = {
    "seed": [
        "/tickets",
        "/comments",
        "/responses",
        "/events",
        "/groups",
        "/tag_catalog",
        "/priorities",
        "/business_calendar",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/ticket_seq",
        "/comment_seq",
        "/response_seq",
        "/event_seq",
        "/tickets/*/ticket_number",
        "/tickets/*/created_at",
        "/comments/*/comment_id",
        "/responses/*/response_id",
        "/events",
    ],
    "collections": {
        "/tickets": {
            "key": "ticket_number",
            "counter": "/ticket_seq",
            "counter_pattern": r"TB-\d{4}-(\d+)",
            "counter_offset": 1,
        },
        "/comments": {
            "key": "comment_id",
            "counter": "/comment_seq",
            "counter_pattern": r"CMT-(\d+)",
            "counter_offset": 1,
        },
        "/responses": {
            "key": "response_id",
            "counter": "/response_seq",
            "counter_pattern": r"RSP-(\d+)",
            "counter_offset": 1,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_pattern": r"EVT-(\d+)",
            "counter_offset": 1,
        },
    },
}


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    tickets: Dict[str, Ticket] = Field(
        default_factory=lambda: {
            "TB-2026-0412": Ticket(
                ticket_number="TB-2026-0412",
                subject="Replacement valve leaking on arrival",
                status=2,
                status_label="Open",
                priority=3,
                priority_label="High",
                type="Incident",
                requester_id="CON-20317",
                responder_id="AGT-77",
                group_id="GRP-T1",
                assigned_at="2026-07-17T14:20:00-04:00",
                organization_ref="ORG-3310",
                account_ref="ACC-10482",
                conversation_refs=[
                    ConversationLink(
                        conversation_ref="CNV-8612",
                        original_message_ref="MSG-55210",
                        linked_at="2026-07-17T14:20:00-04:00",
                    )
                ],
                message_received_at="2026-07-17T14:20:00-04:00",
                tags=["replacement-part", "valve"],
                response_stage="first_response",
                clock_started_at="2026-07-17T14:20:00-04:00",
                next_response_due_at="2026-07-17T16:20:00-04:00",
                reopen_count=0,
                created_at="2026-07-17T14:20:00-04:00",
                updated_at="2026-07-17T14:20:00-04:00",
                stats=TicketStats(status_updated_at="2026-07-17T14:20:00-04:00"),
            ),
            "TB-2026-0351": Ticket(
                ticket_number="TB-2026-0351",
                subject="Freight delay on replacement kit shipment",
                status=5,
                status_label="Closed",
                priority=2,
                priority_label="Medium",
                type="Question",
                requester_id="CON-20317",
                responder_id="AGT-42",
                group_id="GRP-T1",
                assigned_at="2026-06-29T09:10:00-04:00",
                organization_ref="ORG-3310",
                account_ref="ACC-10482",
                conversation_refs=[
                    ConversationLink(
                        conversation_ref="CNV-8402",
                        original_message_ref="MSG-54001",
                        linked_at="2026-06-29T09:10:00-04:00",
                    )
                ],
                message_received_at="2026-06-29T09:00:00-04:00",
                tags=["shipping"],
                response_stage="resolved",
                clock_started_at="2026-06-29T09:00:00-04:00",
                next_response_due_at=None,
                reopen_count=0,
                cited_answer_versions=[],
                specialist_assignments=[],
                resolution_summary="Freight traced and the kit delivered; claim closed with the carrier.",
                resolution_ref="RES-301",
                created_at="2026-06-29T09:10:00-04:00",
                updated_at="2026-06-30T09:00:00-04:00",
                stats=TicketStats(
                    requester_responded_at=None,
                    status_updated_at="2026-06-30T09:00:00-04:00",
                    resolved_at="2026-06-29T10:15:00-04:00",
                    closed_at="2026-06-30T09:00:00-04:00",
                ),
            ),
        }
    )
    comments: Dict[str, TicketComment] = Field(default_factory=dict)
    responses: Dict[str, RecordedResponse] = Field(
        default_factory=lambda: {
            "RSP-0001": RecordedResponse(
                response_id="RSP-0001",
                ticket_number="TB-2026-0351",
                conversation_ref="CNV-8402",
                outbound_message_ref="MSG-54050",
                delivery_receipt_ref="RCP-7001",
                recipient_contact_ref="CON-20317",
                resolution_ref="RES-301",
                resolution_summary="Freight traced and the kit delivered; claim closed with the carrier.",
                status_after=4,
                recorded_at="2026-06-29T10:15:00-04:00",
            )
        }
    )
    events: Dict[str, TicketEvent] = Field(
        default_factory=lambda: {
            "EVT-0001": TicketEvent(
                event_id="EVT-0001",
                ticket_number="TB-2026-0412",
                event_type="created",
                occurred_at="2026-07-17T14:20:00-04:00",
                actor_ref="AGT-77",
                reason=None,
                before=None,
                after={"status": 2, "priority": 3},
            ),
            "EVT-0002": TicketEvent(
                event_id="EVT-0002",
                ticket_number="TB-2026-0351",
                event_type="created",
                occurred_at="2026-06-29T09:10:00-04:00",
                actor_ref="AGT-42",
                reason=None,
                before=None,
                after={"status": 2, "priority": 2},
            ),
            "EVT-0003": TicketEvent(
                event_id="EVT-0003",
                ticket_number="TB-2026-0351",
                event_type="closed",
                occurred_at="2026-06-30T09:00:00-04:00",
                actor_ref="AGT-42",
                reason="Customer confirmed delivery; case closed.",
                before={"status": 4},
                after={"status": 5},
            ),
        }
    )
    groups: Dict[str, SupportQueue] = Field(
        default_factory=lambda: {
            "GRP-T1": SupportQueue(
                group_id="GRP-T1",
                name="Tier 1 Support",
                description="General product and order questions handled by support agents.",
            ),
            "GRP-TECH": SupportQueue(
                group_id="GRP-TECH",
                name="Technical Escalations",
                description="Failed parts, valve engineering and installation questions for specialists.",
            ),
            "GRP-ACC": SupportQueue(
                group_id="GRP-ACC",
                name="Accounts",
                description="Billing, entitlement and account administration work.",
            ),
        }
    )
    tag_catalog: Dict[str, TagCatalogEntry] = Field(
        default_factory=lambda: {
            "replacement-part": TagCatalogEntry(tag="replacement-part", description="Failed or wrong replacement part."),
            "valve": TagCatalogEntry(tag="valve", description="Valve product family."),
            "warranty": TagCatalogEntry(tag="warranty", description="Warranty claim or coverage question."),
            "shipping": TagCatalogEntry(tag="shipping", description="Shipment, delivery or freight question."),
            "specialist-review": TagCatalogEntry(tag="specialist-review", description="Needs a technical specialist review."),
            "overdue-follow-up": TagCatalogEntry(tag="overdue-follow-up", description="Chase a lapsed customer response."),
        }
    )
    priorities: Dict[str, PriorityPolicy] = Field(
        default_factory=lambda: {
            "1": PriorityPolicy(priority=1, label="Low", first_response_bh=8, next_response_bh=12),
            "2": PriorityPolicy(priority=2, label="Medium", first_response_bh=4, next_response_bh=8),
            "3": PriorityPolicy(priority=3, label="High", first_response_bh=2, next_response_bh=4),
            "4": PriorityPolicy(priority=4, label="Urgent", first_response_bh=1, next_response_bh=2),
        }
    )
    business_calendar: BusinessCalendar = Field(default_factory=BusinessCalendar)
    ticket_seq: int = 413
    comment_seq: int = 1
    response_seq: int = 2
    event_seq: int = 4


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard the domain invariants Seed and Advance must not break."""
    before_tickets = before.get("tickets") or {}
    after_tickets = after.get("tickets") or {}
    after_groups = after.get("groups") or {}
    after_priorities = after.get("priorities") or {}

    for key, row in before_tickets.items():
        new_row = after_tickets.get(key)
        if new_row is None:
            raise ValueError(f"ticket {key}: tickets cannot be deleted; keep {key} and add a new fixture instead")
        if new_row.get("ticket_number") != key:
            raise ValueError(
                f"ticket {key}: field ticket_number is immutable and must stay {key!r}, "
                f"got {new_row.get('ticket_number')!r}"
            )
        if new_row.get("created_at") != row.get("created_at"):
            raise ValueError(
                f"ticket {key}: field created_at is immutable and must stay {row.get('created_at')!r}, "
                f"got {new_row.get('created_at')!r}"
            )

    for name, label in (("events", "event"), ("comments", "comment"), ("responses", "response")):
        previous = before.get(name) or {}
        current = after.get(name) or {}
        for key, row in previous.items():
            new_row = current.get(key)
            if new_row is None:
                raise ValueError(f"{label} {key}: {name} are append-only; a stored {label} cannot be deleted")
            if name == "responses":
                permitted = dict(row)
                permitted["superseded_by"] = new_row.get("superseded_by")
                if permitted != new_row:
                    raise ValueError(
                        f"response {key}: only field superseded_by may change on a stored response; "
                        f"supersede it with a new record instead"
                    )
            elif new_row != row:
                raise ValueError(f"{label} {key}: stored {label}s are immutable; add a new {label} instead")

    for name, label in (("comments", "comment"), ("responses", "response"), ("events", "event")):
        for key, row in (after.get(name) or {}).items():
            owner = row.get("ticket_number") if isinstance(row, dict) else None
            if owner not in after_tickets:
                raise ValueError(
                    f"{label} {key}: field ticket_number points at {owner!r}, "
                    f"which is not a ticket in state; use one of {sorted(after_tickets)}"
                )

    for key, row in after_tickets.items():
        if not isinstance(row, dict):
            raise ValueError(f"ticket {key}: must be an object, got {row!r}")
        status = row.get("status")
        stage = row.get("response_stage")
        expected_stage = {2: ("first_response", "follow_up"), 3: ("waiting_on_customer",), 4: ("resolved",), 5: ("resolved",)}
        if status in expected_stage and stage not in expected_stage[status]:
            raise ValueError(
                f"ticket {key}: field response_stage must be one of {list(expected_stage[status])} "
                f"when status is {status}, got {stage!r}"
            )
        if stage in ("waiting_on_customer", "resolved") and row.get("next_response_due_at") is not None:
            raise ValueError(
                f"ticket {key}: field next_response_due_at must be null while response_stage is {stage!r}"
            )
        if row.get("priority") not in [1, 2, 3, 4] or str(row.get("priority")) not in after_priorities:
            raise ValueError(
                f"ticket {key}: field priority must be 1, 2, 3 or 4 and exist in the priority catalog, "
                f"got {row.get('priority')!r}"
            )
        group = row.get("group_id")
        if group is not None and group not in after_groups:
            raise ValueError(
                f"ticket {key}: field group_id {group!r} is not a SupportQueue; use one of {sorted(after_groups)}"
            )
        for field in ("requester_id", "organization_ref", "account_ref", "subject"):
            if not isinstance(row.get(field), str) or row.get(field) == "":
                raise ValueError(f"ticket {key}: field {field} must be a non-empty string")
        links = row.get("conversation_refs") or []
        if not links:
            raise ValueError(f"ticket {key}: field conversation_refs must hold at least the original MailRoom thread")
        for tag in row.get("tags") or []:
            if _normalise_tag(tag) != tag:
                raise ValueError(
                    f"ticket {key}: field tags holds {tag!r}; store the normalised form {_normalise_tag(tag)!r} "
                    f"(lowercase, spaces replaced by underscores)"
                )


DATABASE_SCHEMA = [
    SupportQueue,
    TagCatalogEntry,
    PriorityPolicy,
    BusinessCalendar,
    ConversationLink,
    AnswerRef,
    CitedAnswerVersion,
    SpecialistAssignment,
    TicketStats,
    TicketComment,
    RecordedResponse,
    TicketEvent,
    Ticket,
    MainModel,
]


class TicketBoard:
    """The support queue system of record for Palmetto Process Supply."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _to_local(self._now()).isoformat()

    def _alloc(self, counter_attr: str, prefix: str, existing: Dict[str, object]) -> str:
        seq = int(getattr(self.config, counter_attr))
        while True:
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in existing:
                setattr(self.config, counter_attr, seq + 1)
                return candidate
            seq += 1

    def _ticket(self, ticket_number: str) -> Optional[Ticket]:
        if not isinstance(ticket_number, str):
            return None
        return self.config.tickets.get(ticket_number)

    def _norm_tags(self, values: List[str]) -> List[str]:
        result: List[str] = []
        for value in values:
            tag = _normalise_tag(value)
            if tag not in result:
                result.append(tag)
        return result

    def _unknown_tags(self, tags: List[str]) -> List[str]:
        return [tag for tag in tags if tag not in self.config.tag_catalog]

    def _effective_due(self, ticket: Ticket) -> Optional[str]:
        policy = self.config.priorities.get(str(ticket.priority))
        if policy is None:
            return None
        if ticket.response_stage == "first_response":
            hours = policy.first_response_bh
        elif ticket.response_stage == "follow_up":
            hours = policy.next_response_bh
        else:
            return None
        try:
            return _add_business_hours(ticket.clock_started_at, hours)
        except ValueError:
            return None

    def _refresh_due(self, ticket: Ticket) -> None:
        ticket.next_response_due_at = self._effective_due(ticket)

    def _set_status(self, ticket: Ticket, status: int) -> None:
        ticket.status = status
        ticket.status_label = STATUS_LABELS[status]
        ticket.stats.status_updated_at = self._now_iso()

    def _set_priority(self, ticket: Ticket, priority: int) -> None:
        ticket.priority = priority
        ticket.priority_label = PRIORITY_LABELS[priority]

    def _current_responses(self, ticket_number: str) -> List[RecordedResponse]:
        rows = [
            row
            for row in self.config.responses.values()
            if row.ticket_number == ticket_number and not row.superseded_by
        ]
        rows.sort(key=lambda row: (_parse_instant(row.recorded_at), row.response_id))
        return rows

    def _ticket_responses(self, ticket_number: str) -> List[RecordedResponse]:
        rows = [row for row in self.config.responses.values() if row.ticket_number == ticket_number]
        rows.sort(key=lambda row: (_parse_instant(row.recorded_at), row.response_id))
        return rows

    def _stats(self, ticket: Ticket) -> dict:
        current = self._current_responses(ticket.ticket_number)
        first = current[0].recorded_at if current else None
        return {
            "agent_responded_at": first,
            "requester_responded_at": ticket.stats.requester_responded_at,
            "first_responded_at": first,
            "status_updated_at": ticket.stats.status_updated_at,
            "reopened_at": ticket.stats.reopened_at,
            "resolved_at": ticket.stats.resolved_at,
            "closed_at": ticket.stats.closed_at,
            "pending_since": ticket.stats.pending_since,
            "response_count": len(current),
        }

    def _response_out(self, row: RecordedResponse, ticket: Ticket) -> dict:
        return {
            "response_id": row.response_id,
            "ticket_number": row.ticket_number,
            "conversation_ref": row.conversation_ref,
            "outbound_message_ref": row.outbound_message_ref,
            "delivery_receipt_ref": row.delivery_receipt_ref,
            "recipient_contact_ref": row.recipient_contact_ref,
            "recipient_matches_contact": row.recipient_contact_ref == ticket.requester_id,
            "resolution_ref": row.resolution_ref,
            "resolution_summary": row.resolution_summary,
            "status_after": row.status_after,
            "recorded_at": row.recorded_at,
            "supersedes_response_id": row.supersedes_response_id,
            "superseded_by": row.superseded_by,
            "is_current": not row.superseded_by,
        }

    def _comment_out(self, row: TicketComment) -> dict:
        superseded = any(
            other.supersedes_comment_id == row.comment_id for other in self.config.comments.values()
        )
        return {
            "comment_id": row.comment_id,
            "ticket_number": row.ticket_number,
            "author_ref": row.author_ref,
            "body": row.body,
            "visibility": row.visibility,
            "private": row.private,
            "incoming": row.incoming,
            "cited_answer_version": row.cited_answer_version.model_dump()
            if row.cited_answer_version
            else None,
            "supersedes_comment_id": row.supersedes_comment_id,
            "superseded": superseded,
            "created_at": row.created_at,
        }

    def _event_out(self, row: TicketEvent) -> dict:
        return {
            "event_id": row.event_id,
            "ticket_number": row.ticket_number,
            "event_type": row.event_type,
            "occurred_at": row.occurred_at,
            "actor_ref": row.actor_ref,
            "reason": row.reason,
            "before": dict(row.before) if row.before else None,
            "after": dict(row.after) if row.after else None,
        }

    def _ticket_base(self, ticket: Ticket) -> dict:
        due = self._effective_due(ticket)
        overdue = due is not None and self._now() > _parse_instant(due)
        return {
            "ticket_number": ticket.ticket_number,
            "subject": ticket.subject,
            "status": ticket.status,
            "status_label": ticket.status_label,
            "priority": ticket.priority,
            "priority_label": ticket.priority_label,
            "type": ticket.type,
            "requester_id": ticket.requester_id,
            "responder_id": ticket.responder_id,
            "group_id": ticket.group_id,
            "assigned_at": ticket.assigned_at,
            "organization_ref": ticket.organization_ref,
            "account_ref": ticket.account_ref,
            "conversation_refs": [link.model_dump() for link in ticket.conversation_refs],
            "message_received_at": ticket.message_received_at,
            "tags": list(ticket.tags),
            "unknown_tags": self._unknown_tags(ticket.tags),
            "response_stage": ticket.response_stage,
            "clock_started_at": ticket.clock_started_at,
            "next_response_due_at": due,
            "first_response_overdue": bool(ticket.response_stage == "first_response" and overdue),
            "response_overdue": bool(overdue),
            "reopen_count": ticket.reopen_count,
            "cited_answer_versions": [row.model_dump() for row in ticket.cited_answer_versions],
            "specialist_assignments": [row.model_dump() for row in ticket.specialist_assignments],
            "resolution_ref": ticket.resolution_ref,
            "resolution_summary": ticket.resolution_summary,
            "created_at": ticket.created_at,
            "updated_at": ticket.updated_at,
            "stats": self._stats(ticket),
        }

    def _ticket_full(self, ticket: Ticket) -> dict:
        data = self._ticket_base(ticket)
        comments = [
            row for row in self.config.comments.values() if row.ticket_number == ticket.ticket_number
        ]
        comments.sort(key=lambda row: (_parse_instant(row.created_at), row.comment_id))
        data["comments"] = [self._comment_out(row) for row in comments]
        rows = self._ticket_responses(ticket.ticket_number)
        data["responses"] = [self._response_out(row, ticket) for row in rows]
        current = [row for row in rows if not row.superseded_by]
        data["latest_response"] = self._response_out(current[-1], ticket) if current else None
        return data

    def _ticket_summary(self, ticket: Ticket) -> dict:
        data = self._ticket_base(ticket)
        data["conversation_refs"] = [
            {
                "conversation_ref": link.conversation_ref,
                "original_message_ref": link.original_message_ref,
            }
            for link in ticket.conversation_refs
        ]
        for field in (
            "type",
            "assigned_at",
            "message_received_at",
            "clock_started_at",
            "cited_answer_versions",
            "specialist_assignments",
            "resolution_ref",
            "resolution_summary",
            "unknown_tags",
            "stats",
            "created_at",
            "updated_at",
        ):
            data.pop(field, None)
        return data

    def _new_event(
        self,
        ticket_number: str,
        event_type: str,
        actor_ref: str,
        reason: Optional[str] = None,
        before: Optional[Dict[str, EventValue]] = None,
        after: Optional[Dict[str, EventValue]] = None,
    ) -> TicketEvent:
        event_id = self._alloc("event_seq", "EVT", self.config.events)
        event = TicketEvent(
            event_id=event_id,
            ticket_number=ticket_number,
            event_type=event_type,
            occurred_at=self._now_iso(),
            actor_ref=actor_ref,
            reason=reason,
            before=before,
            after=after,
        )
        self.config.events[event_id] = event
        return event

    def _pair_owner(
        self, conversation_ref: str, original_message_ref: str, exclude: Optional[str] = None
    ) -> Optional[Ticket]:
        for ticket in self.config.tickets.values():
            if ticket.ticket_number == exclude or ticket.status == 5:
                continue
            for link in ticket.conversation_refs:
                if (
                    link.conversation_ref == conversation_ref
                    and link.original_message_ref == original_message_ref
                ):
                    return ticket
        return None

    # ------------------------------------------------------------------- reads
    @tool
    def get_reference_data(self) -> dict:
        """Load the fixed status, priority, business-calendar, queue and tag catalogs.

        Returns:
            dict: `priorities` (numeral, label, first_response_bh, next_response_bh), `statuses`
            (numeral, label, allowed next numerals), `business_calendar` (America/New_York,
            Mon-Fri 08:00-18:00 local), `groups` (SupportQueue rows) and `tags` (suggestions).
            Never returns ticket data.
        """
        return {
            "priorities": [
                self.config.priorities[key].model_dump()
                for key in sorted(self.config.priorities, key=int)
            ],
            "statuses": [
                {
                    "status": status,
                    "label": STATUS_LABELS[status],
                    "next": STATUS_TRANSITIONS[status],
                }
                for status in sorted(STATUS_LABELS)
            ],
            "business_calendar": self.config.business_calendar.model_dump(),
            "groups": [row.model_dump() for row in self.config.groups.values()],
            "tags": [row.model_dump() for row in self.config.tag_catalog.values()],
        }

    @tool
    def list_tickets(
        self,
        status: Optional[int] = None,
        priority: Optional[int] = None,
        responder_id: Optional[str] = None,
        group_id: Optional[str] = None,
        account_ref: Optional[str] = None,
        contact_ref: Optional[str] = None,
        conversation_ref: Optional[str] = None,
        tag: Optional[str] = None,
        overdue_only: Optional[bool] = None,
        due_before: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Search the queue; filters are AND-combined so an open-ticket check is one call.

        Args:
            status: 2 Open, 3 Pending, 4 Resolved or 5 Closed; omit for any status.
            priority: 1 Low, 2 Medium, 3 High or 4 Urgent; omit for any priority.
            responder_id: opaque owner reference stored on the ticket.
            group_id: SupportQueue group_id such as GRP-T1, GRP-TECH or GRP-ACC.
            account_ref: CustomerDirectory account reference to match exactly.
            contact_ref: CustomerDirectory contact reference matched against requester_id.
            conversation_ref: MailRoom conversation matched against any linked thread.
            tag: one tag, normalised to lowercase with spaces replaced by underscores.
            overdue_only: when true keep only tickets whose response deadline has lapsed.
            due_before: ISO-8601 instant with offset; keeps tickets due at or before it.
            page: 1-based page number, default 1.
            per_page: rows per page, default 25, maximum 100.

        Returns:
            dict: `tickets` summary rows ordered by created_at then ticket_number, plus
            `pagination` with page, per_page, total and total_pages. Unknown filter values
            return an empty page; use get_ticket for comments, responses and cited answers.
        """
        if status is not None and (not isinstance(status, int) or isinstance(status, bool)):
            return self._err("invalid_status", "status must be the integer 2, 3, 4 or 5", "status")
        if status is not None and status not in STATUS_LABELS:
            return self._err(
                "invalid_status",
                "status must be one of 2 (Open), 3 (Pending), 4 (Resolved), 5 (Closed)",
                "status",
            )
        if priority is not None and (not isinstance(priority, int) or isinstance(priority, bool)):
            return self._err("invalid_priority", "priority must be the integer 1, 2, 3 or 4", "priority")
        if priority is not None and priority not in PRIORITY_LABELS:
            return self._err(
                "invalid_priority",
                "priority must be one of 1 (Low), 2 (Medium), 3 (High), 4 (Urgent)",
                "priority",
            )
        for name, value in (
            ("responder_id", responder_id),
            ("group_id", group_id),
            ("account_ref", account_ref),
            ("contact_ref", contact_ref),
            ("conversation_ref", conversation_ref),
            ("tag", tag),
        ):
            if value is not None and not isinstance(value, str):
                return self._err("invalid_argument", f"{name} must be a string", name)
        if overdue_only is not None and not isinstance(overdue_only, bool):
            return self._err("invalid_argument", "overdue_only must be true or false", "overdue_only")
        if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
            return self._err("invalid_page", "page must be an integer of at least 1", "page")
        if per_page is not None and (
            not isinstance(per_page, int)
            or isinstance(per_page, bool)
            or per_page < 1
            or per_page > 100
        ):
            return self._err("invalid_per_page", "per_page must be an integer from 1 to 100", "per_page")
        limit_at = None
        if due_before is not None:
            if not isinstance(due_before, str):
                return self._err(
                    "invalid_due_before", "due_before must be an ISO-8601 instant string", "due_before"
                )
            try:
                limit_at = _parse_instant(due_before)
            except ValueError as exc:
                return self._err("invalid_due_before", str(exc), "due_before")

        rows = sorted(
            self.config.tickets.values(),
            key=lambda row: (_parse_instant(row.created_at), row.ticket_number),
        )
        matched: List[Ticket] = []
        for ticket in rows:
            if status is not None and ticket.status != status:
                continue
            if priority is not None and ticket.priority != priority:
                continue
            if responder_id is not None and ticket.responder_id != responder_id:
                continue
            if group_id is not None and ticket.group_id != group_id:
                continue
            if account_ref is not None and ticket.account_ref != account_ref:
                continue
            if contact_ref is not None and ticket.requester_id != contact_ref:
                continue
            if conversation_ref is not None and conversation_ref not in [
                link.conversation_ref for link in ticket.conversation_refs
            ]:
                continue
            if tag is not None and _normalise_tag(tag) not in ticket.tags:
                continue
            due = self._effective_due(ticket)
            if overdue_only:
                if due is None or not self._now() > _parse_instant(due):
                    continue
            if limit_at is not None:
                if due is None or _parse_instant(due) > limit_at:
                    continue
            matched.append(ticket)

        page_no = page or 1
        size = per_page or 25
        total = len(matched)
        start = (page_no - 1) * size
        window = matched[start : start + size]
        return {
            "tickets": [self._ticket_summary(row) for row in window],
            "pagination": {
                "page": page_no,
                "per_page": size,
                "total": total,
                "total_pages": (total + size - 1) // size if total else 0,
            },
        }

    @tool
    def get_ticket(self, ticket_number: str) -> dict:
        """Read one ticket's complete record, including comments, responses and overdue flags.

        Args:
            ticket_number: TicketBoard number such as TB-2026-0412, from list_tickets or
                create_ticket.

        Returns:
            dict: the full ticket (status, priority, owner, queue, external references, tags,
            unknown_tags, response_stage, clock_started_at, next_response_due_at, overdue flags,
            reopen_count, cited answers, specialist handoffs, resolution, stats, comments,
            responses including superseded ones and latest_response).
        """
        if not isinstance(ticket_number, str) or ticket_number.strip() == "":
            return self._err(
                "invalid_ticket_number", "ticket_number must be a non-empty string", "ticket_number"
            )
        ticket = self._ticket(ticket_number)
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        return self._ticket_full(ticket)

    @tool
    def list_ticket_events(
        self,
        ticket_number: str,
        event_type: Optional[EventType] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Read a ticket's append-only audit trail, keeping values a later change replaced.

        Args:
            ticket_number: ticket whose trail to read.
            event_type: restrict to one recorded event type such as priority_changed or reopened.
            page: 1-based page number, default 1.
            per_page: events per page, default 50, maximum 100.

        Returns:
            dict: `events` ordered by occurred_at then event_id, each with actor_ref, reason and
            before/after values, plus `pagination` with page, per_page, total and total_pages.
        """
        if not isinstance(ticket_number, str) or ticket_number.strip() == "":
            return self._err(
                "invalid_ticket_number", "ticket_number must be a non-empty string", "ticket_number"
            )
        if self._ticket(ticket_number) is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        if event_type is not None and event_type not in EVENT_TYPES:
            return self._err(
                "invalid_event_type", "event_type must be one of the recorded event types", "event_type"
            )
        if page is not None and (not isinstance(page, int) or isinstance(page, bool) or page < 1):
            return self._err("invalid_page", "page must be an integer of at least 1", "page")
        if per_page is not None and (
            not isinstance(per_page, int)
            or isinstance(per_page, bool)
            or per_page < 1
            or per_page > 100
        ):
            return self._err("invalid_per_page", "per_page must be an integer from 1 to 100", "per_page")
        rows = [row for row in self.config.events.values() if row.ticket_number == ticket_number]
        if event_type is not None:
            rows = [row for row in rows if row.event_type == event_type]
        rows.sort(key=lambda row: (_parse_instant(row.occurred_at), row.event_id))
        page_no = page or 1
        size = per_page or 50
        total = len(rows)
        start = (page_no - 1) * size
        window = rows[start : start + size]
        return {
            "events": [self._event_out(row) for row in window],
            "pagination": {
                "page": page_no,
                "per_page": size,
                "total": total,
                "total_pages": (total + size - 1) // size if total else 0,
            },
        }

    # ------------------------------------------------------------- lifecycle
    def _validate_ref(self, value: object, name: str) -> Optional[str]:
        if not isinstance(value, str) or value.strip() == "":
            return f"{name} must be a non-empty string"
        return None

    @tool
    def create_ticket(
        self,
        subject: str,
        organization_ref: str,
        account_ref: str,
        contact_ref: str,
        conversation_ref: str,
        original_message_ref: str,
        message_received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        priority: int,
        actor_ref: str,
        type: Optional[str] = None,
        tags: Optional[List[str]] = None,
        group_id: Optional[str] = None,
        responder_id: Optional[str] = None,
        cited_answer_versions: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Open a numbered case from a MailRoom conversation with its own first-response deadline.

        Args:
            subject: case title derived from the inbound message; fixed afterwards.
            organization_ref: CustomerDirectory organization reference, carried from the lookup.
            account_ref: CustomerDirectory account reference, carried from the lookup.
            contact_ref: CustomerDirectory contact reference of the sender; becomes requester_id.
            conversation_ref: MailRoom conversation identifier of the original thread.
            original_message_ref: MailRoom identifier of the original inbound message.
            message_received_at: ISO-8601 instant with offset when MailRoom recorded the message;
                not later than the current desk time and seeds the response clock.
            priority: 1 Low, 2 Medium, 3 High or 4 Urgent; selects the first-response target.
            actor_ref: opaque operator reference recorded on the audit events.
            type: optional classification such as Question, Incident or Problem.
            tags: optional tag strings; stored lowercase with spaces replaced by underscores.
            group_id: optional SupportQueue group_id such as GRP-T1 or GRP-TECH.
            responder_id: optional opaque agent reference to own the ticket immediately.
            cited_answer_versions: optional AnswerLibrary citations, each {answer_ref, version}.

        Returns:
            dict: the full new ticket with its allocated ticket_number, status 2 Open,
            next_response_due_at, cited_answer_versions and unknown_tags. Nothing is emailed and
            no MailRoom message or delivery receipt is created here.
        """
        for name, value in (
            ("subject", subject),
            ("organization_ref", organization_ref),
            ("account_ref", account_ref),
            ("contact_ref", contact_ref),
            ("conversation_ref", conversation_ref),
            ("original_message_ref", original_message_ref),
            ("actor_ref", actor_ref),
        ):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if type is not None and (not isinstance(type, str) or type.strip() == ""):
            return self._err("invalid_argument", "type must be a non-empty string when supplied", "type")
        if responder_id is not None and (
            not isinstance(responder_id, str) or responder_id.strip() == ""
        ):
            return self._err(
                "invalid_argument", "responder_id must be a non-empty string when supplied", "responder_id"
            )
        if not isinstance(priority, int) or isinstance(priority, bool):
            return self._err("invalid_priority", "priority must be the integer 1, 2, 3 or 4", "priority")
        if priority not in PRIORITY_LABELS:
            return self._err(
                "invalid_priority",
                "priority must be one of 1 (Low), 2 (Medium), 3 (High), 4 (Urgent)",
                "priority",
            )
        if group_id is not None:
            if not isinstance(group_id, str):
                return self._err("invalid_group", "group_id must be a string", "group_id")
            if group_id not in self.config.groups:
                return self._err(
                    "invalid_group",
                    f"group_id {group_id!r} is not a SupportQueue; use one of {sorted(self.config.groups)}",
                    "group_id",
                )
        if not isinstance(message_received_at, str):
            return self._err(
                "invalid_message_received_at",
                "message_received_at must be an ISO-8601 instant string with offset",
                "message_received_at",
            )
        try:
            received = _parse_instant(message_received_at)
        except ValueError as exc:
            return self._err("invalid_message_received_at", str(exc), "message_received_at")
        if received > self._now():
            return self._err(
                "future_message_received_at",
                f"message_received_at {message_received_at} is later than the desk time {self.config.current_time}",
                "message_received_at",
            )
        if tags is not None:
            if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
                return self._err("invalid_tags", "tags must be a list of strings", "tags")
        citations: List[AnswerRef] = []
        if cited_answer_versions is not None:
            if not isinstance(cited_answer_versions, list):
                return self._err(
                    "invalid_cited_answer_versions",
                    "cited_answer_versions must be a list of {answer_ref, version} objects",
                    "cited_answer_versions",
                )
            for entry in cited_answer_versions:
                if not isinstance(entry, dict):
                    return self._err(
                        "invalid_cited_answer_versions",
                        "each citation must be an object {answer_ref, version}",
                        "cited_answer_versions",
                    )
                answer_ref = entry.get("answer_ref")
                version = entry.get("version")
                if not isinstance(answer_ref, str) or answer_ref.strip() == "":
                    return self._err(
                        "invalid_cited_answer_versions",
                        "each citation needs a non-empty answer_ref string",
                        "cited_answer_versions",
                    )
                if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                    return self._err(
                        "invalid_cited_answer_versions",
                        "each citation needs a positive integer version",
                        "cited_answer_versions",
                    )
                citations.append(AnswerRef(answer_ref=answer_ref, version=version))
        existing = self._pair_owner(conversation_ref, original_message_ref)
        if existing is not None:
            return self._err(
                "duplicate_conversation",
                f"Conversation {conversation_ref} with original message {original_message_ref} "
                f"is already linked to open ticket {existing.ticket_number}",
                "conversation_ref",
            )

        now = self._now_iso()
        year = _to_local(self._now()).year
        ticket_number = self._alloc("ticket_seq", f"TB-{year}", self.config.tickets)
        ticket = Ticket(
            ticket_number=ticket_number,
            subject=subject,
            status=2,
            status_label="Open",
            priority=priority,
            priority_label=PRIORITY_LABELS[priority],
            type=type,
            requester_id=contact_ref,
            responder_id=responder_id,
            group_id=group_id,
            assigned_at=now if (responder_id or group_id) else None,
            organization_ref=organization_ref,
            account_ref=account_ref,
            conversation_refs=[
                ConversationLink(
                    conversation_ref=conversation_ref,
                    original_message_ref=original_message_ref,
                    linked_at=now,
                )
            ],
            message_received_at=message_received_at,
            tags=self._norm_tags(tags or []),
            response_stage="first_response",
            clock_started_at=message_received_at,
            reopen_count=0,
            created_at=now,
            updated_at=now,
            stats=TicketStats(status_updated_at=now),
        )
        ticket.cited_answer_versions = [
            CitedAnswerVersion(
                answer_ref=ref.answer_ref, version=ref.version, cited_at=now, actor_ref=actor_ref
            )
            for ref in citations
        ]
        self._refresh_due(ticket)
        self.config.tickets[ticket_number] = ticket
        self._new_event(
            ticket_number,
            "created",
            actor_ref,
            None,
            None,
            {"status": 2, "priority": priority, "requester_id": contact_ref},
        )
        for ref in citations:
            self._new_event(
                ticket_number,
                "answer_cited",
                actor_ref,
                None,
                None,
                {"answer_ref": ref.answer_ref, "version": ref.version},
            )
        return self._ticket_full(ticket)

    @tool
    def link_conversation(
        self,
        ticket_number: str,
        conversation_ref: str,
        original_message_ref: str,
        actor_ref: str,
        reason: Optional[str] = None,
    ) -> dict:
        """Attach another MailRoom thread to an existing ticket so later replies can cite it.

        Args:
            ticket_number: ticket to attach the thread to.
            conversation_ref: MailRoom conversation identifier to link.
            original_message_ref: MailRoom message identifier anchoring that conversation.
            actor_ref: opaque operator reference recorded on the event.
            reason: why the extra thread belongs on this ticket; stored on the event.

        Returns:
            dict: the ticket_number, full conversation_refs list, status, updated_at and the new
            event_id (null when the pair was already linked). Status, owner, priority and the
            deadline are unchanged.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (
            ("conversation_ref", conversation_ref),
            ("original_message_ref", original_message_ref),
            ("actor_ref", actor_ref),
        ):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before linking threads",
                "ticket_number",
            )
        for link in ticket.conversation_refs:
            if (
                link.conversation_ref == conversation_ref
                and link.original_message_ref == original_message_ref
            ):
                return {
                    "ticket_number": ticket.ticket_number,
                    "conversation_refs": [row.model_dump() for row in ticket.conversation_refs],
                    "status": ticket.status,
                    "updated_at": ticket.updated_at,
                    "event_id": None,
                }
        other = self._pair_owner(conversation_ref, original_message_ref, exclude=ticket.ticket_number)
        if other is not None:
            return self._err(
                "duplicate_conversation",
                f"Conversation {conversation_ref} with original message {original_message_ref} "
                f"is already linked to open ticket {other.ticket_number}",
                "conversation_ref",
            )
        now = self._now_iso()
        ticket.conversation_refs.append(
            ConversationLink(
                conversation_ref=conversation_ref,
                original_message_ref=original_message_ref,
                linked_at=now,
            )
        )
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "conversation_linked",
            actor_ref,
            reason,
            None,
            {"conversation_ref": conversation_ref, "original_message_ref": original_message_ref},
        )
        return {
            "ticket_number": ticket.ticket_number,
            "conversation_refs": [row.model_dump() for row in ticket.conversation_refs],
            "status": ticket.status,
            "updated_at": ticket.updated_at,
            "event_id": event.event_id,
        }

    @tool
    def assign_ticket(
        self,
        ticket_number: str,
        actor_ref: str,
        responder_id: Optional[str] = None,
        group_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Set the ticket owner and/or owning queue without touching status, priority or due time.

        Args:
            ticket_number: ticket whose ownership changes.
            actor_ref: opaque reference of the queue lead or agent making the assignment.
            responder_id: opaque agent or specialist reference taking ownership; omit to keep it.
            group_id: SupportQueue group_id such as GRP-T1, GRP-TECH or GRP-ACC; omit to keep it.
            reason: why ownership changes; stored on the owner_changed event.

        Returns:
            dict: the ticket_number, new responder_id, group_id, assigned_at, unchanged status,
            priority and next_response_due_at, plus updated_at and the new event_id.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        problem = self._validate_ref(actor_ref, "actor_ref")
        if problem:
            return self._err("invalid_argument", problem, "actor_ref")
        if responder_id is None and group_id is None:
            return self._err(
                "missing_assignment",
                "supply responder_id, group_id or both to assign the ticket",
                "responder_id",
            )
        if responder_id is not None:
            problem = self._validate_ref(responder_id, "responder_id")
            if problem:
                return self._err("invalid_argument", problem, "responder_id")
        if group_id is not None:
            if not isinstance(group_id, str) or group_id not in self.config.groups:
                return self._err(
                    "invalid_group",
                    f"group_id {group_id!r} is not a SupportQueue; use one of {sorted(self.config.groups)}",
                    "group_id",
                )
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before reassigning",
                "ticket_number",
            )
        before: Dict[str, EventValue] = {
            "responder_id": ticket.responder_id,
            "group_id": ticket.group_id,
        }
        after: Dict[str, EventValue] = {
            "responder_id": responder_id if responder_id is not None else ticket.responder_id,
            "group_id": group_id if group_id is not None else ticket.group_id,
        }
        if before == after:
            return self._err(
                "no_change",
                "the supplied ownership already matches the ticket; supply a different responder_id or group_id",
                "responder_id",
            )
        now = self._now_iso()
        if responder_id is not None:
            ticket.responder_id = responder_id
        if group_id is not None:
            ticket.group_id = group_id
        ticket.assigned_at = now
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number, "owner_changed", actor_ref, reason, before, after
        )
        return {
            "ticket_number": ticket.ticket_number,
            "responder_id": ticket.responder_id,
            "group_id": ticket.group_id,
            "assigned_at": ticket.assigned_at,
            "status": ticket.status,
            "priority": ticket.priority,
            "next_response_due_at": self._effective_due(ticket),
            "updated_at": ticket.updated_at,
            "event_id": event.event_id,
        }

    @tool
    def assign_specialist(
        self,
        ticket_number: str,
        specialist_ref: str,
        question: str,
        actor_ref: str,
        group_id: Optional[str] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Hand the technical question to a specialist by ticket number, keeping queue priority.

        Args:
            ticket_number: ticket handed to SpecialistDesk; the only identifier the specialist gets.
            specialist_ref: opaque specialist reference; becomes the ticket responder_id.
            question: the technical question for the specialist, derived from the ticket context.
            actor_ref: opaque reference of the agent or queue lead making the handoff.
            group_id: optional SupportQueue group_id, typically GRP-TECH; omit to keep the queue.
            reason: why the technical handoff is needed; stored on the event.

        Returns:
            dict: the ticket_number, status 2 Open, unchanged priority, new responder_id, group_id,
            specialist_assignments list, next_response_due_at, updated_at and the new event_id.
            No diagnosis or resolution text is accepted or stored here.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (
            ("specialist_ref", specialist_ref),
            ("question", question),
            ("actor_ref", actor_ref),
        ):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if group_id is not None:
            if not isinstance(group_id, str) or group_id not in self.config.groups:
                return self._err(
                    "invalid_group",
                    f"group_id {group_id!r} is not a SupportQueue; use one of {sorted(self.config.groups)}",
                    "group_id",
                )
        if ticket.status in (4, 5):
            return self._err(
                "ticket_not_open",
                f"Ticket {ticket.ticket_number} is {ticket.status_label}; only an Open or Pending ticket can be handed to a specialist",
                "ticket_number",
            )
        now = self._now_iso()
        ticket.specialist_assignments.append(
            SpecialistAssignment(
                specialist_ref=specialist_ref,
                question=question,
                group_id=group_id if group_id is not None else ticket.group_id,
                assigned_at=now,
            )
        )
        before: Dict[str, EventValue] = {
            "responder_id": ticket.responder_id,
            "group_id": ticket.group_id,
        }
        ticket.responder_id = specialist_ref
        if group_id is not None:
            ticket.group_id = group_id
        ticket.assigned_at = now
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "specialist_assigned",
            actor_ref,
            reason,
            before,
            {
                "specialist_ref": specialist_ref,
                "question": question,
                "group_id": ticket.group_id,
            },
        )
        return {
            "ticket_number": ticket.ticket_number,
            "status": ticket.status,
            "status_label": ticket.status_label,
            "priority": ticket.priority,
            "responder_id": ticket.responder_id,
            "group_id": ticket.group_id,
            "specialist_assignments": [row.model_dump() for row in ticket.specialist_assignments],
            "next_response_due_at": self._effective_due(ticket),
            "updated_at": ticket.updated_at,
            "event_id": event.event_id,
        }

    @tool
    def set_priority(
        self,
        ticket_number: str,
        priority: int,
        actor_ref: str,
        reason: str,
    ) -> dict:
        """Change priority and re-derive the deadline from the unchanged response-clock start.

        Args:
            ticket_number: ticket whose priority changes.
            priority: new numeral 1 Low, 2 Medium, 3 High or 4 Urgent; must differ from the current one.
            actor_ref: opaque reference of the queue lead or assigned agent making the change.
            reason: why the priority changes; required so an escalation is auditable.

        Returns:
            dict: the ticket_number, new priority and priority_label, response_stage,
            clock_started_at, recomputed next_response_due_at, the overdue flags, updated_at and
            the new event_id. Already-recorded responses and their measured times are untouched.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("actor_ref", actor_ref), ("reason", reason)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if not isinstance(priority, int) or isinstance(priority, bool):
            return self._err("invalid_priority", "priority must be the integer 1, 2, 3 or 4", "priority")
        if priority not in PRIORITY_LABELS:
            return self._err(
                "invalid_priority",
                "priority must be one of 1 (Low), 2 (Medium), 3 (High), 4 (Urgent)",
                "priority",
            )
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before changing priority",
                "ticket_number",
            )
        if ticket.priority == priority:
            return self._err(
                "no_change",
                f"Ticket {ticket.ticket_number} already has priority {priority}; supply a different priority",
                "priority",
            )
        before: Dict[str, EventValue] = {
            "priority": ticket.priority,
            "next_response_due_at": self._effective_due(ticket),
        }
        self._set_priority(ticket, priority)
        self._refresh_due(ticket)
        ticket.updated_at = self._now_iso()
        after: Dict[str, EventValue] = {
            "priority": ticket.priority,
            "next_response_due_at": ticket.next_response_due_at,
        }
        event = self._new_event(
            ticket.ticket_number, "priority_changed", actor_ref, reason, before, after
        )
        due = self._effective_due(ticket)
        overdue = due is not None and self._now() > _parse_instant(due)
        return {
            "ticket_number": ticket.ticket_number,
            "priority": ticket.priority,
            "priority_label": ticket.priority_label,
            "response_stage": ticket.response_stage,
            "clock_started_at": ticket.clock_started_at,
            "next_response_due_at": due,
            "first_response_overdue": bool(ticket.response_stage == "first_response" and overdue),
            "response_overdue": bool(overdue),
            "updated_at": ticket.updated_at,
            "event_id": event.event_id,
        }

    @tool
    def update_tags(
        self,
        ticket_number: str,
        actor_ref: str,
        add: Optional[List[str]] = None,
        remove: Optional[List[str]] = None,
        reason: Optional[str] = None,
    ) -> dict:
        """Add or remove classification tags, keeping the change auditable and flagging unknown tags.

        Args:
            ticket_number: ticket whose tags change.
            actor_ref: opaque reference of the operator changing the tags.
            add: tag strings to add; normalised to lowercase with spaces replaced by underscores.
            remove: tag strings to remove; normalised before matching.
            reason: why the tags change; stored on the tags_changed event.

        Returns:
            dict: the ticket_number, resulting tags, unknown_tags absent from the tag catalog,
            updated_at and the new event_id (null when nothing actually changed). Status, priority
            and the deadline are unchanged.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        problem = self._validate_ref(actor_ref, "actor_ref")
        if problem:
            return self._err("invalid_argument", problem, "actor_ref")
        if add is None and remove is None:
            return self._err(
                "missing_tags", "supply add, remove or both to change the ticket tags", "add"
            )
        for name, value in (("add", add), ("remove", remove)):
            if value is not None and (
                not isinstance(value, list) or any(not isinstance(tag, str) for tag in value)
            ):
                return self._err("invalid_tags", f"{name} must be a list of strings", name)
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before changing tags",
                "ticket_number",
            )
        before = list(ticket.tags)
        tags = list(ticket.tags)
        for tag in self._norm_tags(add or []):
            if tag not in tags:
                tags.append(tag)
        for tag in self._norm_tags(remove or []):
            if tag in tags:
                tags.remove(tag)
        if tags == before:
            return {
                "ticket_number": ticket.ticket_number,
                "tags": list(ticket.tags),
                "unknown_tags": self._unknown_tags(ticket.tags),
                "updated_at": ticket.updated_at,
                "event_id": None,
            }
        ticket.tags = tags
        ticket.updated_at = self._now_iso()
        event = self._new_event(
            ticket.ticket_number,
            "tags_changed",
            actor_ref,
            reason,
            {"tags": before},
            {"tags": list(ticket.tags)},
        )
        return {
            "ticket_number": ticket.ticket_number,
            "tags": list(ticket.tags),
            "unknown_tags": self._unknown_tags(ticket.tags),
            "updated_at": ticket.updated_at,
            "event_id": event.event_id,
        }

    @tool
    def add_comment(
        self,
        ticket_number: str,
        author_ref: str,
        body: str,
        cited_answer_version: Optional[Dict[str, Union[str, int]]] = None,
        supersedes_comment_id: Optional[str] = None,
    ) -> dict:
        """Store an internal-only note on a ticket; it is never a customer-facing message.

        Args:
            ticket_number: ticket to note.
            author_ref: opaque reference of the agent or specialist writing the note.
            body: internal note text; never sent to the customer.
            cited_answer_version: optional {answer_ref, version} from AnswerLibrary cited with
                this note; also appended to the ticket's cited_answer_versions.
            supersedes_comment_id: optional earlier comment_id on this ticket that this note
                corrects; the earlier note is flagged superseded but stays readable.

        Returns:
            dict: the stored `comment` (comment_id, author_ref, body, visibility internal,
            private true, incoming false, cited_answer_version, superseded, created_at), the
            updated `cited_answer_versions` and the new event_id.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("author_ref", author_ref), ("body", body)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before adding notes",
                "ticket_number",
            )
        citation: Optional[AnswerRef] = None
        if cited_answer_version is not None:
            if not isinstance(cited_answer_version, dict):
                return self._err(
                    "invalid_cited_answer_version",
                    "cited_answer_version must be an object {answer_ref, version}",
                    "cited_answer_version",
                )
            answer_ref = cited_answer_version.get("answer_ref")
            version = cited_answer_version.get("version")
            if not isinstance(answer_ref, str) or answer_ref.strip() == "":
                return self._err(
                    "invalid_cited_answer_version",
                    "cited_answer_version needs a non-empty answer_ref string",
                    "cited_answer_version",
                )
            if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                return self._err(
                    "invalid_cited_answer_version",
                    "cited_answer_version needs a positive integer version",
                    "cited_answer_version",
                )
            citation = AnswerRef(answer_ref=answer_ref, version=version)
        if supersedes_comment_id is not None:
            problem = self._validate_ref(supersedes_comment_id, "supersedes_comment_id")
            if problem:
                return self._err("invalid_argument", problem, "supersedes_comment_id")
            prior = self.config.comments.get(supersedes_comment_id)
            if prior is None or prior.ticket_number != ticket.ticket_number:
                return self._err(
                    "unknown_comment",
                    f"supersedes_comment_id {supersedes_comment_id!r} is not a comment on ticket {ticket.ticket_number}",
                    "supersedes_comment_id",
                )
        now = self._now_iso()
        comment_id = self._alloc("comment_seq", "CMT", self.config.comments)
        comment = TicketComment(
            comment_id=comment_id,
            ticket_number=ticket.ticket_number,
            author_ref=author_ref,
            body=body,
            cited_answer_version=citation,
            supersedes_comment_id=supersedes_comment_id,
            created_at=now,
        )
        self.config.comments[comment_id] = comment
        if citation is not None:
            ticket.cited_answer_versions.append(
                CitedAnswerVersion(
                    answer_ref=citation.answer_ref,
                    version=citation.version,
                    cited_at=now,
                    actor_ref=author_ref,
                )
            )
            self._new_event(
                ticket.ticket_number,
                "answer_cited",
                author_ref,
                None,
                None,
                {"answer_ref": citation.answer_ref, "version": citation.version},
            )
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "comment_added",
            author_ref,
            None,
            None,
            {"comment_id": comment_id, "supersedes_comment_id": supersedes_comment_id},
        )
        return {
            "comment": self._comment_out(comment),
            "cited_answer_versions": [row.model_dump() for row in ticket.cited_answer_versions],
            "event_id": event.event_id,
        }

    @tool
    def cite_answer_version(
        self,
        ticket_number: str,
        answer_ref: str,
        version: int,
        actor_ref: str,
        supersedes: Optional[Dict[str, Union[str, int]]] = None,
    ) -> dict:
        """Cite a published AnswerLibrary version on a ticket, optionally retiring a superseded one.

        Args:
            ticket_number: ticket to cite the answer on.
            answer_ref: AnswerLibrary answer reference of the published answer.
            version: published version number of that answer, a positive integer.
            actor_ref: opaque reference of the operator citing the answer.
            supersedes: optional {answer_ref, version} pair already cited on this ticket that the
                new citation replaces; the retired pair stays readable in the event trail.

        Returns:
            dict: the ticket_number, the resulting cited_answer_versions, the `retired` pair (or
            null) and the new event_id (null when the pair was already cited). No answer text is
            stored and nothing is validated against AnswerLibrary.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("answer_ref", answer_ref), ("actor_ref", actor_ref)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            return self._err(
                "invalid_version", "version must be a positive integer published version", "version"
            )
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before citing answers",
                "ticket_number",
            )
        for row in ticket.cited_answer_versions:
            if row.answer_ref == answer_ref and row.version == version:
                return {
                    "ticket_number": ticket.ticket_number,
                    "cited_answer_versions": [
                        item.model_dump() for item in ticket.cited_answer_versions
                    ],
                    "retired": None,
                    "event_id": None,
                }
        retire_ref: Optional[str] = None
        retire_version: Optional[int] = None
        if supersedes is not None:
            if not isinstance(supersedes, dict):
                return self._err(
                    "invalid_supersedes",
                    "supersedes must be an object {answer_ref, version}",
                    "supersedes",
                )
            retire_ref = supersedes.get("answer_ref")
            retire_version = supersedes.get("version")
            if not isinstance(retire_ref, str) or retire_ref.strip() == "":
                return self._err(
                    "invalid_supersedes",
                    "supersedes needs a non-empty answer_ref string",
                    "supersedes",
                )
            if not isinstance(retire_version, int) or isinstance(retire_version, bool) or retire_version < 1:
                return self._err(
                    "invalid_supersedes", "supersedes needs a positive integer version", "supersedes"
                )
            if not any(
                row.answer_ref == retire_ref and row.version == retire_version
                for row in ticket.cited_answer_versions
            ):
                return self._err(
                    "not_cited",
                    f"Answer {retire_ref} version {retire_version} is not currently cited on ticket {ticket.ticket_number}",
                    "supersedes",
                )
        now = self._now_iso()
        if retire_ref is not None and retire_version is not None:
            ticket.cited_answer_versions = [
                row
                for row in ticket.cited_answer_versions
                if not (row.answer_ref == retire_ref and row.version == retire_version)
            ]
        ticket.cited_answer_versions.append(
            CitedAnswerVersion(
                answer_ref=answer_ref, version=version, cited_at=now, actor_ref=actor_ref
            )
        )
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "answer_cited",
            actor_ref,
            None,
            None,
            {"answer_ref": answer_ref, "version": version},
        )
        if retire_ref is not None and retire_version is not None:
            self._new_event(
                ticket.ticket_number,
                "answer_retired",
                actor_ref,
                None,
                {"answer_ref": retire_ref, "version": retire_version},
                {"answer_ref": answer_ref, "version": version},
            )
        return {
            "ticket_number": ticket.ticket_number,
            "cited_answer_versions": [row.model_dump() for row in ticket.cited_answer_versions],
            "retired": {"answer_ref": retire_ref, "version": retire_version}
            if retire_ref is not None
            else None,
            "event_id": event.event_id,
        }

    @tool
    def record_customer_response(
        self,
        ticket_number: str,
        conversation_ref: str,
        outbound_message_ref: str,
        delivery_receipt_ref: str,
        recipient_contact_ref: str,
        status_after: int,
        actor_ref: str,
        resolution_ref: Optional[str] = None,
        resolution_summary: Optional[str] = None,
    ) -> dict:
        """Record that a MailRoom reply was delivered, naming the contact its receipt shows.

        Args:
            ticket_number: ticket the delivered reply belongs to.
            conversation_ref: MailRoom conversation the reply was sent in; must be linked here.
            outbound_message_ref: MailRoom outbound message reference for the reply that was sent.
            delivery_receipt_ref: MailRoom delivery receipt reference; TicketBoard never creates it.
            recipient_contact_ref: the contact the receipt names; must equal the ticket requester_id.
            status_after: 3 Pending (waiting on customer) or 4 Resolved (case answered).
            actor_ref: opaque reference of the agent recording the response.
            resolution_ref: optional SpecialistDesk resolution reference the reply was based on.
            resolution_summary: customer-safe summary of what the customer was told; required
                when status_after is 4.

        Returns:
            dict: the full updated ticket with its new status, response_stage, cleared
            next_response_due_at, derived stats and the new latest_response holding the message,
            receipt and recipient references together. No message is sent or recalled here.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (
            ("conversation_ref", conversation_ref),
            ("outbound_message_ref", outbound_message_ref),
            ("delivery_receipt_ref", delivery_receipt_ref),
            ("recipient_contact_ref", recipient_contact_ref),
            ("actor_ref", actor_ref),
        ):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if not isinstance(status_after, int) or isinstance(status_after, bool):
            return self._err(
                "invalid_status_after", "status_after must be the integer 3 (Pending) or 4 (Resolved)", "status_after"
            )
        if status_after not in (3, 4):
            return self._err(
                "invalid_status_after", "status_after must be 3 (Pending) or 4 (Resolved)", "status_after"
            )
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before recording a reply",
                "ticket_number",
            )
        if ticket.status not in (2, 3):
            return self._err(
                "ticket_not_open",
                f"Ticket {ticket.ticket_number} is {ticket.status_label}; reopen it with new inbound evidence before recording another reply",
                "ticket_number",
            )
        if conversation_ref not in [link.conversation_ref for link in ticket.conversation_refs]:
            return self._err(
                "conversation_not_linked",
                f"Conversation {conversation_ref} is not linked to ticket {ticket.ticket_number}; "
                f"linked threads are {[link.conversation_ref for link in ticket.conversation_refs]}",
                "conversation_ref",
            )
        if recipient_contact_ref != ticket.requester_id:
            return self._err(
                "recipient_mismatch",
                f"Delivery receipt {delivery_receipt_ref} names contact {recipient_contact_ref}, "
                f"but ticket {ticket.ticket_number} requires {ticket.requester_id}",
                "recipient_contact_ref",
            )
        if status_after == 4:
            problem = self._validate_ref(resolution_summary, "resolution_summary")
            if problem:
                return self._err(
                    "missing_resolution_summary",
                    "resolution_summary is required when status_after is 4 (Resolved)",
                    "resolution_summary",
                )
        if resolution_ref is not None:
            problem = self._validate_ref(resolution_ref, "resolution_ref")
            if problem:
                return self._err("invalid_argument", problem, "resolution_ref")
        now = self._now_iso()
        response_id = self._alloc("response_seq", "RSP", self.config.responses)
        response = RecordedResponse(
            response_id=response_id,
            ticket_number=ticket.ticket_number,
            conversation_ref=conversation_ref,
            outbound_message_ref=outbound_message_ref,
            delivery_receipt_ref=delivery_receipt_ref,
            recipient_contact_ref=recipient_contact_ref,
            resolution_ref=resolution_ref,
            resolution_summary=resolution_summary,
            status_after=status_after,
            recorded_at=now,
        )
        self.config.responses[response_id] = response
        before_status = ticket.status
        self._set_status(ticket, status_after)
        if status_after == 3:
            ticket.response_stage = "waiting_on_customer"
            ticket.next_response_due_at = None
            ticket.stats.pending_since = now
            ticket.stats.resolved_at = None
        else:
            ticket.response_stage = "resolved"
            ticket.next_response_due_at = None
            ticket.stats.pending_since = None
            ticket.stats.resolved_at = now
            ticket.resolution_ref = resolution_ref
            ticket.resolution_summary = resolution_summary
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "response_recorded",
            actor_ref,
            None,
            {"status": before_status},
            {
                "status": status_after,
                "response_id": response_id,
                "delivery_receipt_ref": delivery_receipt_ref,
                "recipient_contact_ref": recipient_contact_ref,
            },
        )
        data = self._ticket_full(ticket)
        data["event_id"] = event.event_id
        return data

    @tool
    def correct_response_record(
        self,
        ticket_number: str,
        response_id: str,
        actor_ref: str,
        reason: str,
        conversation_ref: Optional[str] = None,
        outbound_message_ref: Optional[str] = None,
        delivery_receipt_ref: Optional[str] = None,
        recipient_contact_ref: Optional[str] = None,
        status_after: Optional[int] = None,
        resolution_ref: Optional[str] = None,
        resolution_summary: Optional[str] = None,
    ) -> dict:
        """Supersede a wrong response record with a corrected one, keeping the original readable.

        Args:
            ticket_number: ticket whose response record is corrected.
            response_id: the current response_id to supersede, from get_ticket.latest_response.
            actor_ref: opaque reference of the agent making the correction.
            reason: what was wrong and why the record is replaced; required for audit.
            conversation_ref: corrected MailRoom conversation; must be linked to the ticket.
            outbound_message_ref: corrected MailRoom outbound message reference.
            delivery_receipt_ref: corrected MailRoom delivery receipt reference.
            recipient_contact_ref: corrected named recipient; must equal the ticket requester_id.
            status_after: corrected resulting status, 3 Pending or 4 Resolved.
            resolution_ref: corrected SpecialistDesk resolution reference.
            resolution_summary: corrected customer-safe summary; required for a Resolved status.

        Returns:
            dict: the full updated ticket with re-derived status, stats and deadline, plus every
            response including the superseded one and the new latest_response; recorded_at is
            carried over so the measured response time is never rewritten.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("response_id", response_id), ("actor_ref", actor_ref), ("reason", reason)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before correcting responses",
                "ticket_number",
            )
        original = self.config.responses.get(response_id)
        if original is None or original.ticket_number != ticket.ticket_number:
            return self._err(
                "unknown_response",
                f"response_id {response_id!r} is not a response recorded on ticket {ticket.ticket_number}",
                "response_id",
            )
        if original.superseded_by:
            return self._err(
                "response_superseded",
                f"Response {response_id} was already superseded by {original.superseded_by}; correct the current response instead",
                "response_id",
            )
        new_values: Dict[str, Optional[object]] = {
            "conversation_ref": conversation_ref,
            "outbound_message_ref": outbound_message_ref,
            "delivery_receipt_ref": delivery_receipt_ref,
            "recipient_contact_ref": recipient_contact_ref,
            "status_after": status_after,
            "resolution_ref": resolution_ref,
            "resolution_summary": resolution_summary,
        }
        supplied = {key: value for key, value in new_values.items() if value is not None}
        if not supplied:
            return self._err(
                "missing_correction",
                "supply at least one corrected field such as delivery_receipt_ref, recipient_contact_ref or status_after",
                "response_id",
            )
        merged = {
            "conversation_ref": original.conversation_ref,
            "outbound_message_ref": original.outbound_message_ref,
            "delivery_receipt_ref": original.delivery_receipt_ref,
            "recipient_contact_ref": original.recipient_contact_ref,
            "status_after": original.status_after,
            "resolution_ref": original.resolution_ref,
            "resolution_summary": original.resolution_summary,
        }
        merged.update(supplied)
        if merged == {
            "conversation_ref": original.conversation_ref,
            "outbound_message_ref": original.outbound_message_ref,
            "delivery_receipt_ref": original.delivery_receipt_ref,
            "recipient_contact_ref": original.recipient_contact_ref,
            "status_after": original.status_after,
            "resolution_ref": original.resolution_ref,
            "resolution_summary": original.resolution_summary,
        }:
            return self._err(
                "no_change",
                f"the supplied values match response {response_id}; supply a genuinely corrected value",
                "response_id",
            )
        for name in ("conversation_ref", "outbound_message_ref", "delivery_receipt_ref", "recipient_contact_ref"):
            problem = self._validate_ref(merged[name], name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if merged["conversation_ref"] not in [link.conversation_ref for link in ticket.conversation_refs]:
            return self._err(
                "conversation_not_linked",
                f"Conversation {merged['conversation_ref']} is not linked to ticket {ticket.ticket_number}; "
                f"linked threads are {[link.conversation_ref for link in ticket.conversation_refs]}",
                "conversation_ref",
            )
        if merged["recipient_contact_ref"] != ticket.requester_id:
            return self._err(
                "recipient_mismatch",
                f"Delivery receipt {merged['delivery_receipt_ref']} names contact {merged['recipient_contact_ref']}, "
                f"but ticket {ticket.ticket_number} requires {ticket.requester_id}",
                "recipient_contact_ref",
            )
        new_status = merged["status_after"]
        if not isinstance(new_status, int) or isinstance(new_status, bool) or new_status not in (3, 4):
            return self._err(
                "invalid_status_after", "status_after must be 3 (Pending) or 4 (Resolved)", "status_after"
            )
        if new_status == 4:
            problem = self._validate_ref(merged["resolution_summary"], "resolution_summary")
            if problem:
                return self._err(
                    "missing_resolution_summary",
                    "resolution_summary is required when the corrected status_after is 4 (Resolved)",
                    "resolution_summary",
                )
        if merged["resolution_ref"] is not None:
            problem = self._validate_ref(merged["resolution_ref"], "resolution_ref")
            if problem:
                return self._err("invalid_argument", problem, "resolution_ref")
        now = self._now_iso()
        replacement_id = self._alloc("response_seq", "RSP", self.config.responses)
        original.superseded_by = replacement_id
        replacement = RecordedResponse(
            response_id=replacement_id,
            ticket_number=ticket.ticket_number,
            conversation_ref=str(merged["conversation_ref"]),
            outbound_message_ref=str(merged["outbound_message_ref"]),
            delivery_receipt_ref=str(merged["delivery_receipt_ref"]),
            recipient_contact_ref=str(merged["recipient_contact_ref"]),
            resolution_ref=merged["resolution_ref"] if isinstance(merged["resolution_ref"], str) else None,
            resolution_summary=merged["resolution_summary"]
            if isinstance(merged["resolution_summary"], str)
            else None,
            status_after=new_status,
            recorded_at=original.recorded_at,
            supersedes_response_id=original.response_id,
        )
        self.config.responses[replacement_id] = replacement
        before_status = ticket.status
        self._set_status(ticket, new_status)
        if new_status == 3:
            ticket.response_stage = "waiting_on_customer"
            ticket.next_response_due_at = None
            if ticket.stats.pending_since is None:
                ticket.stats.pending_since = now
            ticket.stats.resolved_at = None
        else:
            ticket.response_stage = "resolved"
            ticket.next_response_due_at = None
            ticket.stats.pending_since = None
            ticket.stats.resolved_at = now
            ticket.resolution_ref = replacement.resolution_ref
            ticket.resolution_summary = replacement.resolution_summary
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "response_corrected",
            actor_ref,
            reason,
            {
                "response_id": original.response_id,
                "status": before_status,
                "delivery_receipt_ref": original.delivery_receipt_ref,
                "recipient_contact_ref": original.recipient_contact_ref,
            },
            {
                "response_id": replacement_id,
                "status": new_status,
                "delivery_receipt_ref": replacement.delivery_receipt_ref,
                "recipient_contact_ref": replacement.recipient_contact_ref,
            },
        )
        data = self._ticket_full(ticket)
        data["event_id"] = event.event_id
        return data

    @tool
    def reopen_ticket(
        self,
        ticket_number: str,
        conversation_ref: str,
        inbound_message_ref: str,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        actor_ref: str,
        reason: str,
        responder_id: Optional[str] = None,
        group_id: Optional[str] = None,
        priority: Optional[int] = None,
    ) -> dict:
        """Return a Pending, Resolved or Closed ticket to Open on new inbound MailRoom evidence.

        Args:
            ticket_number: ticket to reopen.
            conversation_ref: MailRoom conversation the new inbound message arrived in; must be
                linked to this ticket.
            inbound_message_ref: MailRoom identifier of the new inbound message.
            received_at: ISO-8601 instant with offset when MailRoom recorded it; strictly later
                than the recorded trail and not later than the current desk time.
            actor_ref: opaque reference of the agent or queue lead reopening the case.
            reason: what the new evidence is; required for audit.
            responder_id: optional new owner for the reopened case.
            group_id: optional SupportQueue group_id such as GRP-TECH for technical rework.
            priority: optional new numeral 1-4; its follow-up target sets the new deadline.

        Returns:
            dict: the full reopened ticket showing status 2 Open, response_stage follow_up, the new
            clock_started_at and next_response_due_at, incremented reopen_count and updated stats.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (
            ("conversation_ref", conversation_ref),
            ("inbound_message_ref", inbound_message_ref),
            ("actor_ref", actor_ref),
            ("reason", reason),
        ):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if ticket.status == 2:
            return self._err(
                "ticket_already_open",
                f"Ticket {ticket.ticket_number} is already Open; record the reply or change the deadline instead of reopening",
                "ticket_number",
            )
        if conversation_ref not in [link.conversation_ref for link in ticket.conversation_refs]:
            return self._err(
                "conversation_not_linked",
                f"Conversation {conversation_ref} is not linked to ticket {ticket.ticket_number}; "
                f"linked threads are {[link.conversation_ref for link in ticket.conversation_refs]}",
                "conversation_ref",
            )
        if not isinstance(received_at, str):
            return self._err(
                "invalid_received_at",
                "received_at must be an ISO-8601 instant string with offset",
                "received_at",
            )
        try:
            received = _parse_instant(received_at)
        except ValueError as exc:
            return self._err("invalid_received_at", str(exc), "received_at")
        if received > self._now():
            return self._err(
                "future_received_at",
                f"received_at {received_at} is later than the desk time {self.config.current_time}",
                "received_at",
            )
        if responder_id is not None:
            problem = self._validate_ref(responder_id, "responder_id")
            if problem:
                return self._err("invalid_argument", problem, "responder_id")
        if group_id is not None:
            if not isinstance(group_id, str) or group_id not in self.config.groups:
                return self._err(
                    "invalid_group",
                    f"group_id {group_id!r} is not a SupportQueue; use one of {sorted(self.config.groups)}",
                    "group_id",
                )
        if priority is not None:
            if (
                not isinstance(priority, int)
                or isinstance(priority, bool)
                or priority not in PRIORITY_LABELS
            ):
                return self._err(
                    "invalid_priority",
                    "priority must be one of 1 (Low), 2 (Medium), 3 (High), 4 (Urgent)",
                    "priority",
                )
        trail: List[datetime] = [_parse_instant(ticket.created_at)]
        for response in self.config.responses.values():
            if response.ticket_number == ticket.ticket_number:
                trail.append(_parse_instant(response.recorded_at))
        for event in self.config.events.values():
            if event.ticket_number == ticket.ticket_number:
                trail.append(_parse_instant(event.occurred_at))
        latest = max(trail)
        if received <= latest:
            return self._err(
                "received_at_not_after_trail",
                f"received_at {received_at} must be strictly later than the recorded trail; "
                f"the most recent recorded instant is {latest.isoformat()}",
                "received_at",
            )
        before: Dict[str, EventValue] = {
            "status": ticket.status,
            "responder_id": ticket.responder_id,
            "group_id": ticket.group_id,
            "priority": ticket.priority,
            "reopen_count": ticket.reopen_count,
        }
        now = self._now_iso()
        ticket.status = 2
        ticket.status_label = "Open"
        ticket.response_stage = "follow_up"
        ticket.clock_started_at = received_at
        ticket.reopen_count += 1
        ticket.stats.requester_responded_at = received_at
        ticket.stats.reopened_at = now
        ticket.stats.status_updated_at = now
        ticket.stats.pending_since = None
        ticket.stats.resolved_at = None
        ticket.stats.closed_at = None
        ticket.resolution_summary = None
        ticket.resolution_ref = None
        if responder_id is not None:
            ticket.responder_id = responder_id
            ticket.assigned_at = now
        if group_id is not None:
            ticket.group_id = group_id
        if priority is not None:
            self._set_priority(ticket, priority)
        self._refresh_due(ticket)
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "reopened",
            actor_ref,
            reason,
            before,
            {
                "status": 2,
                "response_stage": "follow_up",
                "clock_started_at": received_at,
                "inbound_message_ref": inbound_message_ref,
                "conversation_ref": conversation_ref,
                "reopen_count": ticket.reopen_count,
            },
        )
        data = self._ticket_full(ticket)
        data["event_id"] = event.event_id
        return data

    @tool
    def resolve_ticket(
        self,
        ticket_number: str,
        resolution_summary: str,
        actor_ref: str,
        resolution_ref: Optional[str] = None,
        cited_answer_versions: Optional[List[Dict[str, Union[str, int]]]] = None,
    ) -> dict:
        """Mark a case Resolved with its customer-safe summary, stopping the response clock.

        Args:
            ticket_number: ticket to resolve.
            resolution_summary: customer-safe summary of the resolution the customer was given.
            actor_ref: opaque reference of the agent resolving the case.
            resolution_ref: optional SpecialistDesk resolution reference supporting the resolution.
            cited_answer_versions: optional additional AnswerLibrary citations, each
                {answer_ref, version}.

        Returns:
            dict: the full updated ticket with status 4 Resolved, response_stage resolved, cleared
            next_response_due_at, stored resolution_summary and resolution_ref, stats.resolved_at
            and the cited answers now on the ticket.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("resolution_summary", resolution_summary), ("actor_ref", actor_ref)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if resolution_ref is not None:
            problem = self._validate_ref(resolution_ref, "resolution_ref")
            if problem:
                return self._err("invalid_argument", problem, "resolution_ref")
        if ticket.status not in (2, 3):
            return self._err(
                "invalid_status",
                f"Ticket {ticket.ticket_number} is {ticket.status_label}; only an Open or Pending ticket can be resolved",
                "ticket_number",
            )
        current = self._current_responses(ticket.ticket_number)
        if not current:
            return self._err(
                "missing_response",
                f"Ticket {ticket.ticket_number} has no recorded delivered reply; record the MailRoom reply before resolving",
                "ticket_number",
            )
        if current[-1].recipient_contact_ref != ticket.requester_id:
            return self._err(
                "recipient_mismatch",
                f"The current response names contact {current[-1].recipient_contact_ref}, but ticket "
                f"{ticket.ticket_number} requires {ticket.requester_id}; correct the response record first",
                "ticket_number",
            )
        citations: List[AnswerRef] = []
        if cited_answer_versions is not None:
            if not isinstance(cited_answer_versions, list):
                return self._err(
                    "invalid_cited_answer_versions",
                    "cited_answer_versions must be a list of {answer_ref, version} objects",
                    "cited_answer_versions",
                )
            for entry in cited_answer_versions:
                if not isinstance(entry, dict):
                    return self._err(
                        "invalid_cited_answer_versions",
                        "each citation must be an object {answer_ref, version}",
                        "cited_answer_versions",
                    )
                answer_ref = entry.get("answer_ref")
                version = entry.get("version")
                if not isinstance(answer_ref, str) or answer_ref.strip() == "":
                    return self._err(
                        "invalid_cited_answer_versions",
                        "each citation needs a non-empty answer_ref string",
                        "cited_answer_versions",
                    )
                if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                    return self._err(
                        "invalid_cited_answer_versions",
                        "each citation needs a positive integer version",
                        "cited_answer_versions",
                    )
                citations.append(AnswerRef(answer_ref=answer_ref, version=version))
        now = self._now_iso()
        before: Dict[str, EventValue] = {"status": ticket.status}
        self._set_status(ticket, 4)
        ticket.response_stage = "resolved"
        ticket.next_response_due_at = None
        ticket.stats.resolved_at = now
        ticket.stats.pending_since = None
        ticket.resolution_summary = resolution_summary
        if resolution_ref is not None:
            ticket.resolution_ref = resolution_ref
        for ref in citations:
            if any(
                row.answer_ref == ref.answer_ref and row.version == ref.version
                for row in ticket.cited_answer_versions
            ):
                continue
            ticket.cited_answer_versions.append(
                CitedAnswerVersion(
                    answer_ref=ref.answer_ref, version=ref.version, cited_at=now, actor_ref=actor_ref
                )
            )
            self._new_event(
                ticket.ticket_number,
                "answer_cited",
                actor_ref,
                None,
                None,
                {"answer_ref": ref.answer_ref, "version": ref.version},
            )
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number,
            "resolved",
            actor_ref,
            resolution_summary,
            before,
            {"status": 4, "resolution_ref": ticket.resolution_ref},
        )
        data = self._ticket_full(ticket)
        data["event_id"] = event.event_id
        return data

    @tool
    def close_ticket(self, ticket_number: str, actor_ref: str, reason: str) -> dict:
        """Move a Resolved case to the terminal Closed state, after which it is read-only.

        Args:
            ticket_number: ticket to close.
            actor_ref: opaque reference of the agent closing the case.
            reason: why the case is being closed; stored on the closed event.

        Returns:
            dict: the full updated ticket with status 5 Closed, closed_at, response_stage resolved
            and a null next_response_due_at. Afterwards every change except reopen_ticket with new
            inbound evidence is refused.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("actor_ref", actor_ref), ("reason", reason)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if ticket.status != 4:
            return self._err(
                "invalid_status",
                f"Ticket {ticket.ticket_number} is {ticket.status_label}; only a Resolved ticket can be closed",
                "ticket_number",
            )
        current = self._current_responses(ticket.ticket_number)
        if current and current[-1].recipient_contact_ref != ticket.requester_id:
            return self._err(
                "recipient_mismatch",
                f"The current response names contact {current[-1].recipient_contact_ref}, but ticket "
                f"{ticket.ticket_number} requires {ticket.requester_id}; correct the response record first",
                "ticket_number",
            )
        now = self._now_iso()
        self._set_status(ticket, 5)
        ticket.response_stage = "resolved"
        ticket.next_response_due_at = None
        ticket.stats.closed_at = now
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number, "closed", actor_ref, reason, {"status": 4}, {"status": 5}
        )
        data = self._ticket_full(ticket)
        data["event_id"] = event.event_id
        return data

    @tool
    def correct_ticket_references(
        self,
        ticket_number: str,
        actor_ref: str,
        reason: str,
        organization_ref: Optional[str] = None,
        account_ref: Optional[str] = None,
        contact_ref: Optional[str] = None,
        conversation_ref: Optional[str] = None,
        original_message_ref: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed external reference on a ticket, keeping the same ticket number.

        Args:
            ticket_number: ticket whose external references are corrected.
            actor_ref: opaque reference of the operator making the correction.
            reason: what was mis-keyed; required for audit.
            organization_ref: corrected CustomerDirectory organization reference.
            account_ref: corrected CustomerDirectory account reference.
            contact_ref: corrected CustomerDirectory contact reference; becomes requester_id.
            conversation_ref: corrected MailRoom conversation replacing the original thread; supply
                together with original_message_ref.
            original_message_ref: MailRoom original message identifier pairing with that conversation.

        Returns:
            dict: the full updated ticket with the corrected references, unchanged ticket_number,
            status, priority, owner, clock_started_at and next_response_due_at, and every response
            re-flagged through recipient_matches_contact.
        """
        ticket = self._ticket(ticket_number) if isinstance(ticket_number, str) else None
        if ticket is None:
            return self._err(
                "ticket_not_found", f"No ticket {ticket_number} exists in TicketBoard", "ticket_number"
            )
        for name, value in (("actor_ref", actor_ref), ("reason", reason)):
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
        if ticket.status == 5:
            return self._err(
                "ticket_closed",
                f"Ticket {ticket.ticket_number} is Closed; reopen it with new inbound evidence before correcting references",
                "ticket_number",
            )
        if conversation_ref is None and original_message_ref is None and (
            organization_ref is None and account_ref is None and contact_ref is None
        ):
            return self._err(
                "missing_correction",
                "supply organization_ref, account_ref, contact_ref or a conversation_ref with "
                "original_message_ref to correct",
                "organization_ref",
            )
        if (conversation_ref is None) != (original_message_ref is None):
            return self._err(
                "incomplete_conversation_pair",
                "supply conversation_ref and original_message_ref together",
                "conversation_ref",
            )
        before: Dict[str, EventValue] = {}
        after: Dict[str, EventValue] = {}
        for name, value, current in (
            ("organization_ref", organization_ref, ticket.organization_ref),
            ("account_ref", account_ref, ticket.account_ref),
            ("contact_ref", contact_ref, ticket.requester_id),
        ):
            if value is None:
                continue
            problem = self._validate_ref(value, name)
            if problem:
                return self._err("invalid_argument", problem, name)
            if value == current:
                return self._err(
                    "no_change",
                    f"field {name} already holds {current!r}; supply a different value",
                    name,
                )
            before[name] = current
            after[name] = value
        replaced_link: Optional[ConversationLink] = None
        if conversation_ref is not None and original_message_ref is not None:
            original_link = ticket.conversation_refs[0]
            if (
                original_link.conversation_ref == conversation_ref
                and original_link.original_message_ref == original_message_ref
            ):
                return self._err(
                    "no_change",
                    f"the original thread is already {conversation_ref} / {original_message_ref}",
                    "conversation_ref",
                )
            if any(
                row.conversation_ref == original_link.conversation_ref and not row.superseded_by
                for row in self.config.responses.values()
                if row.ticket_number == ticket.ticket_number
            ):
                return self._err(
                    "conversation_in_use",
                    f"A current response on ticket {ticket.ticket_number} cites conversation "
                    f"{original_link.conversation_ref}; correct that response record before replacing the thread",
                    "conversation_ref",
                )
            other = self._pair_owner(conversation_ref, original_message_ref, exclude=ticket.ticket_number)
            if other is not None:
                return self._err(
                    "duplicate_conversation",
                    f"Conversation {conversation_ref} with original message {original_message_ref} "
                    f"is already linked to open ticket {other.ticket_number}",
                    "conversation_ref",
                )
            before["conversation_ref"] = original_link.conversation_ref
            after["conversation_ref"] = conversation_ref
            replaced_link = original_link
        now = self._now_iso()
        if organization_ref is not None:
            ticket.organization_ref = organization_ref
        if account_ref is not None:
            ticket.account_ref = account_ref
        if contact_ref is not None:
            ticket.requester_id = contact_ref
        if replaced_link is not None and conversation_ref is not None and original_message_ref is not None:
            replaced_link.conversation_ref = conversation_ref
            replaced_link.original_message_ref = original_message_ref
        ticket.updated_at = now
        event = self._new_event(
            ticket.ticket_number, "references_corrected", actor_ref, reason, before, after
        )
        data = self._ticket_full(ticket)
        data["event_id"] = event.event_id
        return data


TOOL_CLASS = TicketBoard
