"""PulseTickets - Kestrel Outfitters Retail Support ticket system of record.

Read-only ticket evidence for the Week 28 support quality review, plus one
narrow recorder for inbound customer replies that reopen a closed case.
"""

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is present on supported runtimes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


QueueCode = Literal["RTL-SUPPORT", "PRO-SUPPORT", "RET-SUPPORT"]
TicketStatus = Literal["closed", "pending", "cancelled", "reopened"]
TicketChannel = Literal["email", "phone", "chat", "web"]

REVIEW_QUEUE_CODE = "RTL-SUPPORT"
DEFAULT_TIMEZONE = "America/Denver"
REVIEW_WINDOW_TEXT = "2026-07-06T00:00:00-06:00 through 2026-07-12T23:59:59-06:00"

_CASE_REF_BODY = re.compile(r"^KO-\d+$")
_DIGITS_ONLY = re.compile(r"^\d+$")
# Defensive fallback only when the IANA database is unavailable; Denver is on
# MDT (UTC-6) for every instant in this environment's fixtures.
_FALLBACK_OFFSET_HOURS = {"America/Denver": -6}


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------


def _zone(name: str):
    """Return a tzinfo for an IANA zone name."""
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    hours = _FALLBACK_OFFSET_HOURS.get(name)
    if hours is None:
        raise ValueError(f"Unsupported time zone {name!r}.")
    return timezone(timedelta(hours=hours))


def _parse_rfc3339(text: str) -> datetime:
    """Parse an RFC 3339 date-time; naive values keep tzinfo=None."""
    if not isinstance(text, str) or text.strip() == "":
        raise ValueError("value must be a non-empty RFC 3339 date-time string")
    raw = text.strip()
    candidate = raw
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError(f"{raw!r} is not a valid RFC 3339 date-time") from exc


def _utc_z(moment: datetime) -> str:
    """Serialise an instant as RFC 3339 UTC with a Z suffix."""
    as_utc = moment.astimezone(timezone.utc)
    if as_utc.microsecond:
        return as_utc.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return as_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_case_ref(value: str) -> str:
    if _DIGITS_ONLY.match(value):
        return "KO-" + value
    return value


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class Queue(BaseModel):
    code: QueueCode = Field(description="Stable queue code; the sole key for queue scope.")
    name: str = Field(description="Human-readable queue name, e.g. Retail Support.")
    timezone: Literal["America/Denver"] = Field(
        description="IANA time zone used to evaluate offset-less closure-window bounds."
    )
    active: bool = Field(default=True, description="Whether the queue is operating.")


class Agent(BaseModel):
    agent_id: str = Field(description="Stable agent identifier such as AG-118; unique across queues.")
    name: str = Field(description="Display name; intentionally not unique across queues.")
    queue_code: QueueCode = Field(description="Primary queue of the agent.")


class ReopenEvent(BaseModel):
    event_id: str = Field(description="Stable identifier such as RE-51874-1; unique within the ticket.")
    occurred_at: str = Field(description="RFC 3339 UTC instant of the inbound reply.")
    previous_status: Literal["closed"] = Field(default="closed", description="Always closed.")
    new_status: Literal["reopened"] = Field(default="reopened", description="Always reopened.")
    actor_type: Literal["requester"] = Field(default="requester", description="Always requester.")
    body: str = Field(description="Inbound customer reply text stored verbatim.")
    channel: TicketChannel = Field(description="Channel the reply arrived on.")


class Ticket(BaseModel):
    case_ref: str = Field(description="Stable business identifier shared across SupportPulse, e.g. KO-51842.")
    queue_code: QueueCode = Field(description="Owning queue code.")
    agent_id: str = Field(description="Assignee agent identifier; the value joins must use.")
    agent_name: str = Field(description="Denormalised display copy of the assignee name.")
    status: TicketStatus = Field(description="closed, pending, cancelled or reopened.")
    subject: str = Field(description="Short case subject.")
    requester_name: str = Field(description="Name of the customer who opened the case.")
    channel: TicketChannel = Field(description="How the case arrived.")
    created_at: str = Field(description="RFC 3339 UTC instant the case was opened.")
    closed_at: Optional[str] = Field(
        default=None,
        description="RFC 3339 UTC instant of the most recent closure; null for pending/cancelled.",
    )
    cancelled_at: Optional[str] = Field(
        default=None, description="RFC 3339 UTC instant of cancellation; set only when cancelled."
    )
    updated_at: str = Field(description="RFC 3339 UTC revision of the record.")
    reopens_count: int = Field(default=0, description="Derived count of reopen_events.")
    reopen_events: List[ReopenEvent] = Field(
        default_factory=list, description="Ordered reopen evidence; empty for never-reopened cases."
    )


# ---------------------------------------------------------------------------
# Opening fixtures (Monday 2026-07-20T14:00:00Z, 08:00 America/Denver)
# ---------------------------------------------------------------------------


def _seed_queues() -> Dict[str, Queue]:
    rows = [
        Queue(code="RTL-SUPPORT", name="Retail Support", timezone="America/Denver", active=True),
        Queue(code="PRO-SUPPORT", name="Pro & Team Sales Support", timezone="America/Denver", active=True),
        Queue(code="RET-SUPPORT", name="Returns & Warranty", timezone="America/Denver", active=True),
    ]
    return {row.code: row for row in rows}


def _seed_agents() -> Dict[str, Agent]:
    rows = [
        Agent(agent_id="AG-118", name="Marisol Vega", queue_code="RTL-SUPPORT"),
        Agent(agent_id="AG-142", name="Theo Okafor", queue_code="RTL-SUPPORT"),
        Agent(agent_id="AG-207", name="Theo Okafor", queue_code="PRO-SUPPORT"),
        Agent(agent_id="AG-233", name="Priya Raman", queue_code="RET-SUPPORT"),
        Agent(agent_id="AG-151", name="Dana Whitfield", queue_code="RTL-SUPPORT"),
    ]
    return {row.agent_id: row for row in rows}


def _seed_tickets() -> Dict[str, Ticket]:
    rows = [
        Ticket(
            case_ref="KO-51830",
            queue_code="RTL-SUPPORT",
            agent_id="AG-118",
            agent_name="Marisol Vega",
            status="closed",
            subject="Ridgeline 3P tent - shock cord frayed on second pitch",
            requester_name="Hannah Liu",
            channel="chat",
            created_at="2026-07-05T17:40:12Z",
            closed_at="2026-07-06T15:05:00Z",
            cancelled_at=None,
            updated_at="2026-07-06T15:05:41Z",
        ),
        Ticket(
            case_ref="KO-51836",
            queue_code="RTL-SUPPORT",
            agent_id="AG-118",
            agent_name="Marisol Vega",
            status="closed",
            subject="Camp Stove 2-burner - missing windscreen",
            requester_name="Grant Whitaker",
            channel="email",
            created_at="2026-07-01T15:02:19Z",
            closed_at="2026-07-02T20:10:00Z",
            cancelled_at=None,
            updated_at="2026-07-02T20:10:22Z",
        ),
        Ticket(
            case_ref="KO-51842",
            queue_code="RTL-SUPPORT",
            agent_id="AG-118",
            agent_name="Marisol Vega",
            status="closed",
            subject="Trailhead 45L pack - sternum buckle replacement",
            requester_name="Owen Marsh",
            channel="email",
            created_at="2026-07-07T14:12:09Z",
            closed_at="2026-07-09T16:42:00Z",
            cancelled_at=None,
            updated_at="2026-07-09T16:42:31Z",
        ),
        Ticket(
            case_ref="KO-51855",
            queue_code="RTL-SUPPORT",
            agent_id="AG-142",
            agent_name="Theo Okafor",
            status="closed",
            subject="Summit Down 20 sleeping bag - zipper pull snapped",
            requester_name="Priya Deshmukh",
            channel="phone",
            created_at="2026-07-08T13:05:44Z",
            closed_at="2026-07-10T21:18:00Z",
            cancelled_at=None,
            updated_at="2026-07-10T21:18:19Z",
        ),
        Ticket(
            case_ref="KO-51861",
            queue_code="RTL-SUPPORT",
            agent_id="AG-118",
            agent_name="Marisol Vega",
            status="closed",
            subject="Trailhead 45L pack - hip belt sizing exchange",
            requester_name="Marcus Bell",
            channel="web",
            created_at="2026-07-10T09:31:02Z",
            closed_at="2026-07-12T22:47:00Z",
            cancelled_at=None,
            updated_at="2026-07-12T22:47:50Z",
        ),
        Ticket(
            case_ref="KO-51868",
            queue_code="RTL-SUPPORT",
            agent_id="AG-142",
            agent_name="Theo Okafor",
            status="closed",
            subject="Guide tarp 10x10 - stake kit backorder",
            requester_name="Sofia Ramirez",
            channel="email",
            created_at="2026-07-11T11:20:07Z",
            closed_at="2026-07-13T15:40:00Z",
            cancelled_at=None,
            updated_at="2026-07-13T15:40:12Z",
        ),
        Ticket(
            case_ref="KO-51874",
            queue_code="RTL-SUPPORT",
            agent_id="AG-142",
            agent_name="Theo Okafor",
            status="reopened",
            subject="Guide tarp seam leaking on first trip",
            requester_name="Elena Fischer",
            channel="email",
            created_at="2026-07-07T15:22:41Z",
            closed_at="2026-07-08T19:03:00Z",
            cancelled_at=None,
            updated_at="2026-07-10T14:26:11Z",
            reopens_count=1,
            reopen_events=[
                ReopenEvent(
                    event_id="RE-51874-1",
                    occurred_at="2026-07-10T14:26:11Z",
                    previous_status="closed",
                    new_status="reopened",
                    actor_type="requester",
                    body="Seam is leaking again after the tape fix - any update?",
                    channel="email",
                )
            ],
        ),
        Ticket(
            case_ref="KO-51889",
            queue_code="RTL-SUPPORT",
            agent_id="AG-118",
            agent_name="Marisol Vega",
            status="pending",
            subject="Order KO-20411 - Camp Stove shipping status",
            requester_name="Derek Sloane",
            channel="web",
            created_at="2026-07-11T16:08:55Z",
            closed_at=None,
            cancelled_at=None,
            updated_at="2026-07-13T09:14:02Z",
        ),
        Ticket(
            case_ref="KO-51893",
            queue_code="RTL-SUPPORT",
            agent_id="AG-142",
            agent_name="Theo Okafor",
            status="cancelled",
            subject="Duplicate order for Ridgeline 3P tent footprint",
            requester_name="Alice Nguyen",
            channel="chat",
            created_at="2026-07-10T12:44:30Z",
            closed_at=None,
            cancelled_at="2026-07-11T18:12:00Z",
            updated_at="2026-07-11T18:12:00Z",
        ),
        Ticket(
            case_ref="KO-51897",
            queue_code="RET-SUPPORT",
            agent_id="AG-233",
            agent_name="Priya Raman",
            status="closed",
            subject="Return label for wrong-size hiking boots",
            requester_name="Victor Alvarado",
            channel="email",
            created_at="2026-07-08T10:41:33Z",
            closed_at="2026-07-09T20:15:00Z",
            cancelled_at=None,
            updated_at="2026-07-09T20:15:47Z",
        ),
        Ticket(
            case_ref="KO-51902",
            queue_code="PRO-SUPPORT",
            agent_id="AG-207",
            agent_name="Theo Okafor",
            status="closed",
            subject="Team order quote - 12 Trailhead 45L packs",
            requester_name="Lena Kowalski",
            channel="email",
            created_at="2026-07-07T16:55:28Z",
            closed_at="2026-07-09T18:20:00Z",
            cancelled_at=None,
            updated_at="2026-07-09T18:20:36Z",
        ),
    ]
    return {row.case_ref: row for row in rows}


class MainModel(BaseModel):
    """Complete PulseTickets state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant of the environment, stamped on new records.",
    )
    queues: Dict[str, Queue] = Field(default_factory=_seed_queues, description="Queues keyed by code.")
    agents: Dict[str, Agent] = Field(default_factory=_seed_agents, description="Agents keyed by agent_id.")
    tickets: Dict[str, Ticket] = Field(default_factory=_seed_tickets, description="Tickets keyed by case_ref.")


AUTHORING_POLICY = {
    "seed": ["/queues", "/agents", "/tickets"],
    "advance": [],
    "protected": [
        "/tickets/*/case_ref",
    ],
    "collections": {
        "/queues": {"key": "code"},
        "/agents": {"key": "agent_id"},
        "/tickets": {"key": "case_ref"},
    },
}


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject fixture edits that would break ticket links or status semantics."""
    queues = (after or {}).get("queues") or {}
    agents = (after or {}).get("agents") or {}
    tickets = (after or {}).get("tickets") or {}
    previous = (before or {}).get("tickets") or {}

    for code, queue in queues.items():
        if queue.get("code") != code:
            raise ValueError(f"Queue {code}: field 'code' must equal the collection key {code!r}.")
        if queue.get("timezone") != "America/Denver":
            raise ValueError(
                f"Queue {code}: field 'timezone' must be 'America/Denver'; got {queue.get('timezone')!r}."
            )

    for agent_id, agent in agents.items():
        if agent.get("agent_id") != agent_id:
            raise ValueError(
                f"Agent {agent_id}: field 'agent_id' must equal the collection key {agent_id!r}."
            )
        if agent.get("queue_code") not in queues:
            raise ValueError(
                f"Agent {agent_id}: field 'queue_code' is {agent.get('queue_code')!r}; "
                f"use one of {sorted(queues)}."
            )

    for ref, ticket in tickets.items():
        if ticket.get("case_ref") != ref:
            raise ValueError(f"Ticket {ref}: field 'case_ref' must equal the collection key {ref!r}.")
        if not _CASE_REF_BODY.match(ref):
            raise ValueError(f"Ticket {ref}: field 'case_ref' must look like KO-<digits>.")
        queue_code = ticket.get("queue_code")
        if queue_code not in queues:
            raise ValueError(
                f"Ticket {ref}: field 'queue_code' is {queue_code!r}; use one of {sorted(queues)}."
            )
        agent = agents.get(ticket.get("agent_id"))
        if agent is None:
            raise ValueError(
                f"Ticket {ref}: field 'agent_id' is {ticket.get('agent_id')!r}; "
                f"use one of {sorted(agents)}."
            )
        if agent.get("name") != ticket.get("agent_name"):
            raise ValueError(
                f"Ticket {ref}: field 'agent_name' is {ticket.get('agent_name')!r} but agent "
                f"{agent.get('agent_id')} is named {agent.get('name')!r}; copy the roster name."
            )
        status = ticket.get("status")
        closed_at = ticket.get("closed_at")
        cancelled_at = ticket.get("cancelled_at")
        events = ticket.get("reopen_events") or []
        if ticket.get("reopens_count") != len(events):
            raise ValueError(
                f"Ticket {ref}: field 'reopens_count' is {ticket.get('reopens_count')!r} but "
                f"reopen_events holds {len(events)} entries; it must equal the list length."
            )
        if status not in ("closed", "pending", "cancelled", "reopened"):
            raise ValueError(
                f"Ticket {ref}: field 'status' is {status!r}; use closed, pending, cancelled or reopened."
            )
        if status in ("closed", "reopened") and closed_at is None:
            raise ValueError(
                f"Ticket {ref}: field 'closed_at' must be set when status is {status!r}."
            )
        if status in ("pending", "cancelled") and closed_at is not None:
            raise ValueError(
                f"Ticket {ref}: field 'closed_at' must be null when status is {status!r}; "
                f"it is {closed_at!r}."
            )
        if status == "cancelled" and cancelled_at is None:
            raise ValueError(f"Ticket {ref}: field 'cancelled_at' must be set when status is 'cancelled'.")
        if status != "cancelled" and cancelled_at is not None:
            raise ValueError(
                f"Ticket {ref}: field 'cancelled_at' must be null when status is {status!r}; "
                f"it is {cancelled_at!r}."
            )
        if status == "reopened":
            qualifying = []
            for event in events:
                try:
                    qualifying.append(
                        _parse_rfc3339(event.get("occurred_at")) >= _parse_rfc3339(closed_at)
                    )
                except ValueError as exc:
                    raise ValueError(
                        f"Ticket {ref}: field 'occurred_at' of event {event.get('event_id')!r} "
                        f"must be an RFC 3339 instant: {exc}."
                    )
            if not any(qualifying):
                raise ValueError(
                    f"Ticket {ref}: field 'reopen_events' must hold at least one event at or "
                    f"after closed_at {closed_at!r} when status is 'reopened'; a reply that "
                    f"arrives exactly at the closure instant {closed_at!r} is accepted, an "
                    f"event earlier than it is not."
                )
        try:
            created = _parse_rfc3339(ticket.get("created_at"))
            if closed_at is not None and _parse_rfc3339(closed_at) < created:
                raise ValueError(
                    f"Ticket {ref}: field 'closed_at' {closed_at!r} is earlier than created_at "
                    f"{ticket.get('created_at')!r}; closure cannot precede creation."
                )
            if cancelled_at is not None and _parse_rfc3339(cancelled_at) < created:
                raise ValueError(
                    f"Ticket {ref}: field 'cancelled_at' {cancelled_at!r} is earlier than created_at "
                    f"{ticket.get('created_at')!r}; cancellation cannot precede creation."
                )
        except ValueError as exc:
            if "field '" in str(exc):
                raise
            raise ValueError(f"Ticket {ref}: field 'created_at' must be an RFC 3339 instant: {exc}.")
        if status in ("pending", "cancelled") and events:
            raise ValueError(
                f"Ticket {ref}: field 'reopen_events' must be empty when status is {status!r}; "
                f"only a closed case can be reopened."
            )
        old = previous.get(ref)
        if old is not None and mode != "seed":
            old_events = old.get("reopen_events") or []
            new_events = events or []
            for index, old_event in enumerate(old_events):
                if index >= len(new_events) or new_events[index] != old_event:
                    raise ValueError(
                        f"Ticket {ref}: field 'reopen_events' rewrites committed history at index "
                        f"{index}; reopen events can only be appended, never edited or deleted."
                    )


# ---------------------------------------------------------------------------
# Serialisers
# ---------------------------------------------------------------------------


def _event_payload(event: ReopenEvent) -> dict:
    return {
        "event_id": event.event_id,
        "occurred_at": event.occurred_at,
        "previous_status": event.previous_status,
        "new_status": event.new_status,
        "actor_type": event.actor_type,
        "body": event.body,
        "channel": event.channel,
    }


def _ticket_payload(ticket: Ticket) -> dict:
    return {
        "case_ref": ticket.case_ref,
        "queue_code": ticket.queue_code,
        "agent_id": ticket.agent_id,
        "agent_name": ticket.agent_name,
        "status": ticket.status,
        "subject": ticket.subject,
        "requester_name": ticket.requester_name,
        "channel": ticket.channel,
        "created_at": ticket.created_at,
        "closed_at": ticket.closed_at,
        "cancelled_at": ticket.cancelled_at,
        "updated_at": ticket.updated_at,
        "reopens_count": ticket.reopens_count,
        "reopen_events": [_event_payload(event) for event in ticket.reopen_events],
    }


def _summary_payload(ticket: Ticket) -> dict:
    return {
        "case_ref": ticket.case_ref,
        "queue_code": ticket.queue_code,
        "agent_id": ticket.agent_id,
        "agent_name": ticket.agent_name,
        "status": ticket.status,
        "closed_at": ticket.closed_at,
        "cancelled_at": ticket.cancelled_at,
        "updated_at": ticket.updated_at,
    }


VALID_STATUSES = ("closed", "pending", "cancelled", "reopened")
VALID_CHANNELS = ("email", "phone", "chat", "web")


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PulseTickets:
    """Retail Support ticket history for the weekly quality review."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_rfc3339(self.config.current_time).astimezone(timezone.utc)

    def _queue_timezone(self, queue_code: Optional[str]) -> str:
        if queue_code is None:
            return DEFAULT_TIMEZONE
        return self.config.queues[queue_code].timezone

    def _parse_bound(self, value: str, tz_name: str):
        moment = _parse_rfc3339(value)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=_zone(tz_name))
        return moment.astimezone(timezone.utc)

    def _cursor_signature(
        self,
        queue_code: Optional[str],
        statuses: Optional[List[str]],
        closed_from: Optional[str],
        closed_to: Optional[str],
    ) -> str:
        status_part = "*" if statuses is None else ",".join(statuses)
        return "|".join(
            [queue_code or "", status_part, closed_from or "", closed_to or ""]
        )

    # -- reads -----------------------------------------------------------

    @tool
    def list_queues(self) -> dict:
        """List the support queue reference set.

        Returns every queue with its stable code, human-readable name, IANA time
        zone and active flag. Use a code as the queue_code filter of list_tickets;
        RTL-SUPPORT is the queue reviewed by the Week 28 quality pack. The set is
        small, immutable and unpaginated.

        Returns:
            dict: 'queues' (code, name, timezone, active for each queue) and 'count'.
        """
        rows = [
            {
                "code": queue.code,
                "name": queue.name,
                "timezone": queue.timezone,
                "active": queue.active,
            }
            for queue in self.config.queues.values()
        ]
        rows.sort(key=lambda row: row["code"])
        return {"queues": rows, "count": len(rows)}

    @tool
    def list_tickets(
        self,
        queue_code: Optional[str] = None,
        statuses: Optional[List[TicketStatus]] = None,
        closed_from: Optional[str] = None,
        closed_to: Optional[str] = None,
        page_size: int = 25,
        cursor: Optional[str] = None,
    ) -> dict:
        """List ticket summaries filtered by queue, status and closure window.

        Filters combine with AND. The closure filter tests closed_at only and
        ignores status, so a reopened case whose closure sits inside the window is
        still returned and must be confirmed with get_ticket before it is counted.
        A bound without an offset is read in the named queue's time zone (America/
        Denver when queue_code is omitted); both bounds are inclusive.

        Args:
            queue_code: Queue code from list_queues; omit to search every queue.
                An unregistered code is refused with 404 queue_not_found.
            statuses: Any subset of closed, pending, cancelled, reopened; omit for
                every status.
            closed_from: Inclusive lower bound on closed_at, RFC 3339, e.g.
                2026-07-06T00:00:00-06:00.
            closed_to: Inclusive upper bound on closed_at; must not be earlier than
                closed_from.
            page_size: Rows per page, 1 to 100. Defaults to 25.
            cursor: Opaque next_cursor from a previous list_tickets call with the same
                filters; an unrecognized cursor is refused with 422.

        Returns:
            dict: 'tickets' summaries (case_ref, queue_code, agent_id, agent_name,
            status, closed_at, cancelled_at, updated_at), 'count' rows on this page,
            'total' matches and 'next_cursor' (null on the last page). Summaries carry
            no reopen evidence; read the case with get_ticket.
        """
        if queue_code is not None and not isinstance(queue_code, str):
            return _error(
                "validation_failed", "queue_code must be a queue code string.", "queue_code"
            )
        if queue_code is not None and queue_code not in self.config.queues:
            return _error(
                "queue_not_found",
                f"No queue matches code {queue_code}. Known codes: "
                + ", ".join(sorted(self.config.queues))
                + ".",
                "queue_code",
            )
        if statuses is not None:
            if not isinstance(statuses, list) or any(
                not isinstance(item, str) or item not in VALID_STATUSES for item in statuses
            ):
                return _error(
                    "validation_failed",
                    "statuses must be an array drawn from closed, pending, cancelled, reopened.",
                    "statuses",
                )
        if page_size is None:
            page_size = 25
        if isinstance(page_size, bool) or not isinstance(page_size, int):
            return _error(
                "validation_failed", "page_size must be an integer between 1 and 100.", "page_size"
            )
        if page_size < 1 or page_size > 100:
            return _error(
                "validation_failed", "page_size must be between 1 and 100.", "page_size"
            )

        tz_name = self._queue_timezone(queue_code)
        lower = None
        upper = None
        if closed_from is not None:
            try:
                lower = self._parse_bound(closed_from, tz_name)
            except ValueError as exc:
                return _error(
                    "validation_failed",
                    f"closed_from {closed_from!r} is not a usable RFC 3339 date-time: {exc}.",
                    "closed_from",
                )
        if closed_to is not None:
            try:
                upper = self._parse_bound(closed_to, tz_name)
            except ValueError as exc:
                return _error(
                    "validation_failed",
                    f"closed_to {closed_to!r} is not a usable RFC 3339 date-time: {exc}.",
                    "closed_to",
                )
        if lower is not None and upper is not None and upper < lower:
            return _error(
                "validation_failed",
                "closed_to must not be earlier than closed_from.",
                "closed_to",
            )

        signature = self._cursor_signature(queue_code, statuses, closed_from, closed_to)
        offset = 0
        if cursor is not None:
            if not isinstance(cursor, str):
                return _error(
                    "validation_failed", "cursor must be a next_cursor value string.", "cursor"
                )
            head, separator, tail = cursor.partition("~")
            if not separator or tail != signature or not head.isdigit():
                return _error(
                    "validation_failed",
                    "cursor is not recognized for these filters; reuse next_cursor from a "
                    "list_tickets call made with the same queue_code, statuses, closed_from "
                    "and closed_to.",
                    "cursor",
                )
            offset = int(head)

        matched: List[Ticket] = []
        for ticket in self.config.tickets.values():
            if queue_code is not None and ticket.queue_code != queue_code:
                continue
            if statuses is not None and ticket.status not in statuses:
                continue
            if lower is not None or upper is not None:
                if ticket.closed_at is None:
                    continue
                moment = _parse_rfc3339(ticket.closed_at).astimezone(timezone.utc)
                if lower is not None and moment < lower:
                    continue
                if upper is not None and moment > upper:
                    continue
            matched.append(ticket)

        def sort_key(ticket: Ticket):
            if ticket.closed_at is None:
                return (1, datetime.max.replace(tzinfo=timezone.utc), ticket.case_ref)
            return (
                0,
                _parse_rfc3339(ticket.closed_at).astimezone(timezone.utc),
                ticket.case_ref,
            )

        matched.sort(key=sort_key)
        total = len(matched)
        if offset > total:
            return _error(
                "validation_failed",
                "cursor is not recognized for these filters; the result set is shorter than "
                "the cursor offset.",
                "cursor",
            )
        page = matched[offset : offset + page_size]
        next_offset = offset + len(page)
        next_cursor = (
            f"{next_offset}~{signature}" if next_offset < total else None
        )
        return {
            "tickets": [_summary_payload(ticket) for ticket in page],
            "count": len(page),
            "total": total,
            "next_cursor": next_cursor,
        }

    @tool
    def get_ticket(self, case_ref: str) -> dict:
        """Read one ticket with its status, closure, cancellation and reopen events.

        Resolves the reference exactly; a digits-only value is normalized to
        KO-<digits>. No fuzzy, subject or name matching is performed. Use closed_at
        together with the reopen events and status to decide eligibility, and re-read
        updated_at to prove the record did not move while the pack was published.

        Args:
            case_ref: Ticket identifier such as KO-51842, or its digits only (51842).

        Returns:
            dict: 'ticket' with case_ref, queue_code, agent_id, agent_name, status,
            subject, requester_name, channel, created_at, closed_at, cancelled_at,
            updated_at, reopens_count and the ordered reopen_events.
        """
        if not isinstance(case_ref, str):
            return _error(
                "validation_failed", "case_ref must be a ticket identifier string.", "case_ref"
            )
        if case_ref == "":
            return _error(
                "validation_failed", "case_ref must not be empty; use e.g. KO-51842.", "case_ref"
            )
        resolved = _normalize_case_ref(case_ref)
        ticket = self.config.tickets.get(resolved)
        if ticket is None:
            return _error(
                "ticket_not_found",
                f"No ticket matches case_ref {resolved}.",
                "case_ref",
            )
        return {"ticket": _ticket_payload(ticket)}

    @tool
    def get_tickets_by_refs(self, case_refs: List[str]) -> dict:
        """Bulk-read tickets by reference and expose references that do not exist.

        Use this to reconcile the ticket-ID column of the Week 28 score block against
        ticket history in one pass: only references absent from 'not_found' whose
        queue_code is RTL-SUPPORT are joinable to a score row, so same-name decoys in
        other queues and stale grid IDs never enter the eligible set.

        Args:
            case_refs: 1 to 100 ticket identifiers from the score block's ticket-ID
                column, e.g. ["KO-51842", "51855"]. Bare digits are normalized to
                KO-<digits>; duplicates collapse with the first occurrence winning.

        Returns:
            dict: 'tickets' full records in requested order (same fields as get_ticket),
            'not_found' holding every unmatched reference in supplied order, and
            'count' of records found.
        """
        if not isinstance(case_refs, list):
            return _error(
                "validation_failed",
                "case_refs must be an array of 1 to 100 ticket references.",
                "case_refs",
            )
        if len(case_refs) < 1 or len(case_refs) > 100:
            return _error(
                "validation_failed",
                "case_refs must contain between 1 and 100 ticket references.",
                "case_refs",
            )
        normalized: List[str] = []
        for item in case_refs:
            if not isinstance(item, str):
                return _error(
                    "validation_failed",
                    "case_refs items must be strings such as KO-51842 or 51842.",
                    "case_refs",
                )
            if not (_CASE_REF_BODY.match(item) or _DIGITS_ONLY.match(item)):
                return _error(
                    "validation_failed",
                    f"case_refs item {item!r} is not a ticket reference; use KO-<digits> or "
                    "the digits only.",
                    "case_refs",
                )
            ref = _normalize_case_ref(item)
            if ref not in normalized:
                normalized.append(ref)

        found: List[dict] = []
        missing: List[str] = []
        for ref in normalized:
            ticket = self.config.tickets.get(ref)
            if ticket is None:
                missing.append(ref)
            else:
                found.append(_ticket_payload(ticket))
        return {"tickets": found, "not_found": missing, "count": len(found)}

    @tool
    def record_customer_reply(
        self,
        case_ref: str,
        body: str,
        occurred_at: str,
        channel: TicketChannel,
    ) -> dict:
        """Record an inbound customer reply that reopens one closed RTL-SUPPORT case.

        This is the only write in PulseTickets. It permanently turns a closed case into
        reopened, appends one reopen event and keeps closed_at, so the case still lists
        inside its closure window but is no longer eligible and must be dropped from the
        review figures; the event cannot be edited or deleted, so recovery is to record
        the reply on the correct case where one exists, state the exception and
        republish reduced numbers.

        Args:
            case_ref: Ticket identifier receiving the reply, e.g. KO-51842 or 51842.
            body: Verbatim inbound reply text; must not be empty and is stored unchanged.
            occurred_at: RFC 3339 instant the reply arrived, e.g. 2026-07-20T13:55:00Z;
                must be at or after the ticket's closed_at and at or before the current
                time (2026-07-20T14:00:00Z).
            channel: Channel the reply arrived on: email, phone, chat or web.

        Returns:
            dict: 'ticket' - the updated full record with status reopened, the new entry
            in reopen_events (event_id, occurred_at, previous_status, new_status,
            actor_type, body, channel), reopens_count and the advanced updated_at.
        """
        if not isinstance(case_ref, str):
            return _error(
                "validation_failed", "case_ref must be a ticket identifier string.", "case_ref"
            )
        if case_ref == "":
            return _error(
                "validation_failed", "case_ref must not be empty; use e.g. KO-51842.", "case_ref"
            )
        resolved = _normalize_case_ref(case_ref)
        ticket = self.config.tickets.get(resolved)
        if ticket is None:
            return _error(
                "ticket_not_found", f"No ticket matches case_ref {resolved}.", "case_ref"
            )
        if ticket.queue_code != REVIEW_QUEUE_CODE:
            return _error(
                "wrong_queue",
                f"Ticket {resolved} belongs to queue {ticket.queue_code} (agent "
                f"{ticket.agent_name}, status {ticket.status}); only a closed "
                f"{REVIEW_QUEUE_CODE} case can be reopened.",
                "case_ref",
            )
        if ticket.status != "closed":
            return _error(
                "ticket_not_closed",
                f"Ticket {resolved} is {ticket.status}; only a closed {REVIEW_QUEUE_CODE} case "
                "can be reopened.",
                "case_ref",
            )
        try:
            occurred = _parse_rfc3339(occurred_at)
        except ValueError as exc:
            return _error(
                "invalid_occurred_at",
                f"occurred_at {occurred_at!r} is not a usable RFC 3339 date-time: {exc}.",
                "occurred_at",
            )
        if occurred.tzinfo is None:
            occurred = occurred.replace(tzinfo=_zone(self._queue_timezone(ticket.queue_code)))
        occurred = occurred.astimezone(timezone.utc)
        closed_moment = _parse_rfc3339(ticket.closed_at).astimezone(timezone.utc)
        if occurred < closed_moment:
            return _error(
                "invalid_occurred_at",
                f"occurred_at {_utc_z(occurred)} is earlier than the closure of {resolved} at "
                f"{ticket.closed_at}; a reply before closure cannot reopen the case.",
                "occurred_at",
            )
        now = self._now()
        if occurred > now:
            return _error(
                "invalid_occurred_at",
                f"occurred_at {_utc_z(occurred)} is later than the current time "
                f"{_utc_z(now)}; a reply that has not arrived cannot be recorded.",
                "occurred_at",
            )
        if not isinstance(body, str) or body == "":
            return _error(
                "validation_failed", "body must be a non-empty reply text string.", "body"
            )
        if not isinstance(channel, str) or channel not in VALID_CHANNELS:
            return _error(
                "validation_failed",
                "channel must be one of email, phone, chat, web.",
                "channel",
            )

        events = [event.model_copy(deep=True) for event in ticket.reopen_events]
        digits = resolved.split("-", 1)[1]
        sequence = len(events) + 1
        taken = {
            event.event_id
            for other in self.config.tickets.values()
            for event in other.reopen_events
        }
        event_id = f"RE-{digits}-{sequence}"
        while event_id in taken:
            sequence += 1
            event_id = f"RE-{digits}-{sequence}"
        events.append(
            ReopenEvent(
                event_id=event_id,
                occurred_at=_utc_z(occurred),
                previous_status="closed",
                new_status="reopened",
                actor_type="requester",
                body=body,
                channel=channel,
            )
        )
        candidate = ticket.model_copy(deep=True)
        candidate.reopen_events = events
        candidate.reopens_count = len(events)
        candidate.status = "reopened"
        candidate.updated_at = _utc_z(now)

        candidate_state = self.config.model_copy(deep=True)
        candidate_state.tickets[resolved] = candidate
        try:
            MainModel.model_validate(candidate_state.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            return _error(
                "validation_failed",
                f"The reopen event would leave the ticket record invalid: {exc}.",
                "case_ref",
            )
        response = {"ticket": _ticket_payload(candidate)}
        self.config.tickets[resolved] = candidate
        return response


DATABASE_SCHEMA = [Queue, Agent, ReopenEvent, Ticket, MainModel]

TOOL_CLASS = PulseTickets
