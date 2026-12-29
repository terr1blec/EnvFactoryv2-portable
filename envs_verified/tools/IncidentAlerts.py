"""IncidentAlerts - pager-desk alert ticket book for Fernway Commerce (LogSliceOps)."""

from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TicketState = Literal["open", "acknowledged", "resolved", "suppressed"]
Severity = Literal["P1", "P2", "P3"]
TransitionKind = Literal[
    "fired",
    "acknowledged",
    "report_reference_attached",
    "report_reference_replaced",
    "resolved",
    "reopened",
    "duplicate_suppressed",
    "note",
]
PersonId = Literal[
    "reliability-primary",
    "reliability-secondary",
    "observability-analyst",
    "incident-scribe",
]
DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an ISO-8601 instant carrying a UTC offset; return None when unusable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1] in "zZ":
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _epoch_seconds(value: str) -> int:
    parsed = _parse_instant(value)
    if parsed is None:
        return 0
    return int(parsed.timestamp())


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    body: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        body["field"] = field
    return {"error": body}


class _Refusal(Exception):
    """Controlled refusal; carries the error envelope and leaves state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.error = _error(code, message, field)


class AlertRule(BaseModel):
    """Static alert-rule reference row."""

    rule_id: str = Field(description="Rule id, e.g. checkout-api-5xx-rate.")
    service: str = Field(description="Service the rule evaluates.")
    region: str = Field(description="Region the rule evaluates.")
    default_severity: Severity = Field(description="Severity a fired ticket of this rule carries.")
    summary: str = Field(description="Human wording for the page.")


class Assignee(BaseModel):
    """Static desk directory row."""

    person_id: str = Field(description="Opaque person id stored on tickets.")
    display_name: str = Field(description="Display name.")
    role: str = Field(description="Desk role wording.")


class AlertTicket(BaseModel):
    """One pager alert ticket."""

    ticket_id: str = Field(description="Immutable pager ticket id, format T-nnnn.")
    incident_id: str = Field(description="Shared case identity, e.g. INC-4417.")
    service: str = Field(description="Monitored service (exact-match string).")
    region: str = Field(description="Deployment region.")
    rule: str = Field(description="Alert rule id referencing AlertRule.")
    severity: Severity = Field(description="P1, P2 or P3.")
    fired_at: str = Field(description="ISO-8601 UTC fire instant, immutable.")
    state: TicketState = Field(description="open, acknowledged, resolved or suppressed.")
    assignee: Optional[str] = Field(default=None, description="Person id from Assignee, or null.")
    dedup_key: str = Field(description="Pager dedup key, immutable.")
    duplicate_of_ticket_id: Optional[str] = Field(default=None, description="Primary ticket this one duplicated, or null.")
    report_revision: Optional[str] = Field(default=None, description="Declared published report revision, or null.")
    report_published_at: Optional[str] = Field(default=None, description="Publication instant declared by the report packet.")
    report_reference_attached_at: Optional[str] = Field(default=None, description="Member-clock instant of the last attach or replacement.")
    last_state_change_at: str = Field(description="Member-clock instant of the last accepted state change.")
    state_revision: int = Field(ge=1, description="Count of accepted ticket-record writes.")
    resolved_at: Optional[str] = Field(default=None, description="Member-clock instant of the accepted resolution, or null.")
    resolution_note: Optional[str] = Field(default=None, description="Note supplied to resolve_ticket, or null.")


class TicketTransition(BaseModel):
    """Append-only firing and state history entry."""

    transition_id: str = Field(description="ticket_id-sequence, e.g. T-8841-2.")
    ticket_id: str = Field(description="Owning ticket.")
    sequence: int = Field(ge=1, description="1-based position within the ticket history.")
    kind: TransitionKind = Field(description="Event kind.")
    from_state: Optional[TicketState] = Field(default=None, description="State before the event, or null.")
    to_state: Optional[TicketState] = Field(default=None, description="State after the event, or null.")
    actor: str = Field(description="Acting person id, or 'pager' for ingestion events.")
    occurred_at: str = Field(description="Event instant stamped from the member clock.")
    report_revision: Optional[str] = Field(default=None, description="Report revision stored, replaced, in force or withdrawn.")
    content: Optional[str] = Field(default=None, description="Short free text, at most 500 characters.")


def _seed_rules() -> Dict[str, AlertRule]:
    rows = [
        AlertRule(
            rule_id="checkout-api-5xx-rate",
            service="checkout-api",
            region="prod-eu-west-1",
            default_severity="P1",
            summary="elevated 5xx rate on checkout-api",
        ),
        AlertRule(
            rule_id="search-api-retry-budget",
            service="search-api",
            region="prod-eu-west-1",
            default_severity="P3",
            summary="retry budget exhausted on search-api",
        ),
    ]
    return {row.rule_id: row for row in rows}


def _seed_assignees() -> Dict[str, Assignee]:
    rows = [
        Assignee(person_id="reliability-primary", display_name="Aoife Byrne", role="on-call engineer"),
        Assignee(person_id="reliability-secondary", display_name="Marcus Lindqvist", role="secondary on-call"),
        Assignee(person_id="observability-analyst", display_name="Priya Raman", role="observability analyst"),
        Assignee(person_id="incident-scribe", display_name="Tomas O Riain", role="incident scribe"),
    ]
    return {row.person_id: row for row in rows}


def _seed_tickets() -> Dict[str, AlertTicket]:
    rows = [
        AlertTicket(
            ticket_id="T-8841",
            incident_id="INC-4417",
            service="checkout-api",
            region="prod-eu-west-1",
            rule="checkout-api-5xx-rate",
            severity="P1",
            fired_at="2026-07-20T12:41:12Z",
            state="acknowledged",
            assignee="reliability-primary",
            dedup_key="checkout-api-5xx-rate:prod-eu-west-1",
            duplicate_of_ticket_id=None,
            report_revision=None,
            report_published_at=None,
            report_reference_attached_at=None,
            last_state_change_at="2026-07-20T12:44:03Z",
            state_revision=2,
            resolved_at=None,
            resolution_note=None,
        ),
        AlertTicket(
            ticket_id="T-8834",
            incident_id="INC-4402",
            service="search-api",
            region="prod-eu-west-1",
            rule="search-api-retry-budget",
            severity="P3",
            fired_at="2026-07-20T11:14:03Z",
            state="resolved",
            assignee="reliability-secondary",
            dedup_key="search-api-retry-budget:prod-eu-west-1",
            duplicate_of_ticket_id=None,
            report_revision=None,
            report_published_at=None,
            report_reference_attached_at=None,
            last_state_change_at="2026-07-20T11:31:40Z",
            state_revision=3,
            resolved_at="2026-07-20T11:31:40Z",
            resolution_note=None,
        ),
        AlertTicket(
            ticket_id="T-8840",
            incident_id="INC-4417",
            service="checkout-api",
            region="prod-eu-west-1",
            rule="checkout-api-5xx-rate",
            severity="P1",
            fired_at="2026-07-20T12:41:15Z",
            state="suppressed",
            assignee=None,
            dedup_key="checkout-api-5xx-rate:prod-eu-west-1",
            duplicate_of_ticket_id="T-8841",
            report_revision=None,
            report_published_at=None,
            report_reference_attached_at=None,
            last_state_change_at="2026-07-20T12:41:15Z",
            state_revision=1,
            resolved_at=None,
            resolution_note=None,
        ),
    ]
    return {row.ticket_id: row for row in rows}


def _seed_transitions() -> Dict[str, TicketTransition]:
    rows = [
        TicketTransition(
            transition_id="T-8841-1",
            ticket_id="T-8841",
            sequence=1,
            kind="fired",
            from_state=None,
            to_state="open",
            actor="pager",
            occurred_at="2026-07-20T12:41:12Z",
            report_revision=None,
            content=None,
        ),
        TicketTransition(
            transition_id="T-8841-2",
            ticket_id="T-8841",
            sequence=2,
            kind="acknowledged",
            from_state="open",
            to_state="acknowledged",
            actor="reliability-primary",
            occurred_at="2026-07-20T12:44:03Z",
            report_revision=None,
            content=None,
        ),
        TicketTransition(
            transition_id="T-8834-1",
            ticket_id="T-8834",
            sequence=1,
            kind="fired",
            from_state=None,
            to_state="open",
            actor="pager",
            occurred_at="2026-07-20T11:14:03Z",
            report_revision=None,
            content=None,
        ),
        TicketTransition(
            transition_id="T-8834-2",
            ticket_id="T-8834",
            sequence=2,
            kind="acknowledged",
            from_state="open",
            to_state="acknowledged",
            actor="reliability-secondary",
            occurred_at="2026-07-20T11:16:20Z",
            report_revision=None,
            content=None,
        ),
        TicketTransition(
            transition_id="T-8834-3",
            ticket_id="T-8834",
            sequence=3,
            kind="resolved",
            from_state="acknowledged",
            to_state="resolved",
            actor="reliability-secondary",
            occurred_at="2026-07-20T11:31:40Z",
            report_revision=None,
            content="retry budget restored after search-api rollout",
        ),
        TicketTransition(
            transition_id="T-8840-1",
            ticket_id="T-8840",
            sequence=1,
            kind="duplicate_suppressed",
            from_state=None,
            to_state="suppressed",
            actor="pager",
            occurred_at="2026-07-20T12:41:15Z",
            report_revision=None,
            content="duplicate delivery of T-8841 (dedup_key checkout-api-5xx-rate:prod-eu-west-1)",
        ),
    ]
    return {row.transition_id: row for row in rows}


class IncidentAlertsState(BaseModel):
    """Complete IncidentAlerts state: tickets, append-only history, rule and people lookups."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Member clock (ISO-8601). Runtime-owned; tools read it and never advance it.",
    )
    tickets: Dict[str, AlertTicket] = Field(
        default_factory=_seed_tickets, description="Alert tickets keyed by ticket_id."
    )
    transitions: Dict[str, TicketTransition] = Field(
        default_factory=_seed_transitions, description="Append-only ticket history keyed by transition_id."
    )
    rules: Dict[str, AlertRule] = Field(
        default_factory=_seed_rules, description="Static alert rule reference keyed by rule_id."
    )
    assignees: Dict[str, Assignee] = Field(
        default_factory=_seed_assignees, description="Static desk directory keyed by person_id."
    )


AUTHORING_POLICY = {
    "seed": ["/tickets", "/transitions", "/rules", "/assignees"],
    "advance": [],
    "protected": [
        "/tickets/*/ticket_id",
        "/tickets/*/incident_id",
        "/tickets/*/service",
        "/tickets/*/region",
        "/tickets/*/rule",
        "/tickets/*/dedup_key",
        "/tickets/*/fired_at",
        "/transitions/*/transition_id",
        "/transitions/*/ticket_id",
        "/transitions/*/sequence",
        "/transitions/*/kind",
        "/transitions/*/occurred_at",
        "/rules/*/rule_id",
        "/assignees/*/person_id",
    ],
    "collections": {
        "/tickets": {"key": "ticket_id"},
        "/transitions": {"key": "transition_id"},
        "/rules": {"key": "rule_id"},
        "/assignees": {"key": "person_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break ticket, rule, person or history links."""
    before = before or {}
    after = after or {}
    rules = after.get("rules") or {}
    people = after.get("assignees") or {}
    tickets = after.get("tickets") or {}
    transitions = after.get("transitions") or {}

    for ticket_id, ticket in tickets.items():
        if ticket.get("ticket_id") != ticket_id:
            raise ValueError(
                f"ticket row {ticket_id}: ticket_id is {ticket.get('ticket_id')!r}; expected {ticket_id!r}"
            )
        rule = ticket.get("rule")
        if rule not in rules:
            raise ValueError(
                f"ticket {ticket_id}: rule {rule!r} is not in AlertRule; available: {sorted(rules)}"
            )
        person = ticket.get("assignee")
        if person is not None and person not in people:
            raise ValueError(
                f"ticket {ticket_id}: assignee {person!r} is not in Assignee; available: {sorted(people)}"
            )
        duplicate = ticket.get("duplicate_of_ticket_id")
        if duplicate is not None and duplicate not in tickets:
            raise ValueError(
                f"ticket {ticket_id}: duplicate_of_ticket_id {duplicate!r} is not a ticket; available: {sorted(tickets)}"
            )
        if duplicate == ticket_id:
            raise ValueError(f"ticket {ticket_id}: duplicate_of_ticket_id cannot point at the ticket itself")
        if ticket.get("state") == "resolved" and not ticket.get("resolved_at"):
            raise ValueError(f"ticket {ticket_id}: state resolved requires resolved_at")
        if ticket.get("state") != "resolved" and ticket.get("resolved_at"):
            raise ValueError(
                f"ticket {ticket_id}: resolved_at {ticket.get('resolved_at')!r} is set while state is "
                f"{ticket.get('state')!r}; reopen clears resolved_at"
            )

    for ticket_id, old in (before.get("tickets") or {}).items():
        if ticket_id not in tickets:
            raise ValueError(f"ticket {ticket_id}: tickets cannot be deleted")
        new = tickets[ticket_id]
        for field in ("ticket_id", "incident_id", "service", "region", "rule", "dedup_key", "fired_at"):
            if new.get(field) != old.get(field):
                raise ValueError(
                    f"ticket {ticket_id} field {field}: immutable, was {old.get(field)!r}, got {new.get(field)!r}"
                )

    old_transitions = before.get("transitions") or {}
    seen: Dict[tuple, str] = {}
    counts: Dict[str, int] = {}
    for transition_id, row in transitions.items():
        ticket_id = row.get("ticket_id")
        if ticket_id not in tickets:
            raise ValueError(
                f"transition {transition_id}: ticket_id {ticket_id!r} is not a ticket; available: {sorted(tickets)}"
            )
        expected = f"{ticket_id}-{row.get('sequence')}"
        if transition_id != expected:
            raise ValueError(
                f"transition {transition_id}: transition_id must be {expected!r} (ticket_id-sequence)"
            )
        key = (ticket_id, row.get("sequence"))
        if key in seen:
            raise ValueError(
                f"transition {transition_id}: sequence {row.get('sequence')} is already used by {seen[key]} "
                f"for ticket {ticket_id}"
            )
        seen[key] = transition_id
        if row.get("kind") != "note":
            counts[ticket_id] = counts.get(ticket_id, 0) + 1
        if transition_id in old_transitions and old_transitions[transition_id] != row:
            raise ValueError(
                f"transition {transition_id}: history is append-only; an existing entry cannot be edited"
            )

    for ticket_id, ticket in tickets.items():
        expected_count = counts.get(ticket_id, 0)
        revision = ticket.get("state_revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError(
                f"ticket {ticket_id} field state_revision: must be an integer >= 1, got {revision!r}"
            )
        if revision < expected_count:
            raise ValueError(
                f"ticket {ticket_id} field state_revision: is {revision} but {expected_count} non-note "
                f"transitions exist in the history; accepted values start at {expected_count}"
            )


class IncidentAlerts:
    """IncidentAlerts: Fernway Commerce pager-desk alert tickets and their history."""

    def __init__(self, config: dict):
        self.config = IncidentAlertsState(**config)

    # -- internal helpers -------------------------------------------------

    def _clone(self) -> IncidentAlertsState:
        return IncidentAlertsState.model_validate(self.config.model_dump())

    def _now_z(self) -> str:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            parsed = datetime(2026, 7, 20, 14, 0, 0, tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _check_str(value: object, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_parameter", f"{field} must be a string", field)
        return value

    @staticmethod
    def _check_opt_str(value: object, field: str) -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _Refusal("invalid_parameter", f"{field} must be a string when supplied", field)
        return value

    @staticmethod
    def _check_states(value: object) -> Optional[List[str]]:
        if value is None:
            return None
        if not isinstance(value, list):
            raise _Refusal(
                "invalid_parameter",
                "states must be an array of ticket states: open, acknowledged, resolved, suppressed",
                "states",
            )
        ordered: List[str] = []
        allowed = ("open", "acknowledged", "resolved", "suppressed")
        for item in value:
            if not isinstance(item, str) or item not in allowed:
                raise _Refusal(
                    "invalid_parameter",
                    f"states entry {item!r} is not a ticket state; allowed: {', '.join(allowed)}",
                    "states",
                )
            if item not in ordered:
                ordered.append(item)
        return ordered

    @staticmethod
    def _check_instant(value: object, field: str, code: str = "invalid_parameter") -> Optional[datetime]:
        if value is None:
            return None
        parsed = _parse_instant(value) if isinstance(value, str) else None
        if parsed is None:
            raise _Refusal(code, f"{field} must be an ISO-8601 instant with a UTC offset such as 2026-07-20T11:00:00Z", field)
        return parsed

    @staticmethod
    def _check_limit(value: object, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_parameter", f"{field} must be an integer", field)
        if value < 1 or value > 50:
            raise _Refusal("invalid_parameter", f"{field} must be between 1 and 50", field)
        return value

    @staticmethod
    def _check_offset(value: object, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_parameter", f"{field} must be an integer", field)
        if value < 0:
            raise _Refusal("invalid_parameter", f"{field} must be >= 0", field)
        return value

    @staticmethod
    def _check_note(value: object, field: str, code: str = "invalid_note") -> Optional[str]:
        if value is None:
            return None
        if not isinstance(value, str):
            raise _Refusal(code, f"{field} must be a string when supplied", field)
        if len(value) < 1 or len(value) > 500:
            raise _Refusal(code, f"{field} must be 1 to 500 characters", field)
        return value

    @staticmethod
    def _ticket_record(ticket: AlertTicket) -> dict:
        return {
            "ticket_id": ticket.ticket_id,
            "incident_id": ticket.incident_id,
            "service": ticket.service,
            "region": ticket.region,
            "rule": ticket.rule,
            "severity": ticket.severity,
            "fired_at": ticket.fired_at,
            "state": ticket.state,
            "assignee": ticket.assignee,
            "dedup_key": ticket.dedup_key,
            "duplicate_of_ticket_id": ticket.duplicate_of_ticket_id,
            "report_revision": ticket.report_revision,
            "report_published_at": ticket.report_published_at,
            "report_reference_attached_at": ticket.report_reference_attached_at,
            "last_state_change_at": ticket.last_state_change_at,
            "state_revision": ticket.state_revision,
            "resolved_at": ticket.resolved_at,
            "resolution_note": ticket.resolution_note,
        }

    @staticmethod
    def _ticket_summary(ticket: AlertTicket) -> dict:
        return {
            "ticket_id": ticket.ticket_id,
            "incident_id": ticket.incident_id,
            "service": ticket.service,
            "region": ticket.region,
            "rule": ticket.rule,
            "severity": ticket.severity,
            "fired_at": ticket.fired_at,
            "state": ticket.state,
            "assignee": ticket.assignee,
            "duplicate_of_ticket_id": ticket.duplicate_of_ticket_id,
            "report_revision": ticket.report_revision,
            "last_state_change_at": ticket.last_state_change_at,
            "state_revision": ticket.state_revision,
        }

    @staticmethod
    def _transition_record(row: TicketTransition) -> dict:
        return {
            "transition_id": row.transition_id,
            "ticket_id": row.ticket_id,
            "sequence": row.sequence,
            "kind": row.kind,
            "from_state": row.from_state,
            "to_state": row.to_state,
            "actor": row.actor,
            "occurred_at": row.occurred_at,
            "report_revision": row.report_revision,
            "content": row.content,
        }

    @staticmethod
    def _history_rows(state: IncidentAlertsState, ticket_id: str) -> List[TicketTransition]:
        rows = [row for row in state.transitions.values() if row.ticket_id == ticket_id]
        rows.sort(key=lambda row: row.sequence)
        return rows

    @classmethod
    def _history_total(cls, state: IncidentAlertsState, ticket_id: str) -> int:
        return len(cls._history_rows(state, ticket_id))

    @staticmethod
    def _append_transition(
        state: IncidentAlertsState,
        ticket: AlertTicket,
        kind: str,
        from_state: Optional[str],
        to_state: Optional[str],
        actor: str,
        occurred_at: str,
        report_revision: Optional[str],
        content: Optional[str],
    ) -> str:
        sequence = 1
        for row in state.transitions.values():
            if row.ticket_id == ticket.ticket_id and row.sequence >= sequence:
                sequence = row.sequence + 1
        transition_id = f"{ticket.ticket_id}-{sequence}"
        while transition_id in state.transitions:
            sequence += 1
            transition_id = f"{ticket.ticket_id}-{sequence}"
        state.transitions[transition_id] = TicketTransition(
            transition_id=transition_id,
            ticket_id=ticket.ticket_id,
            sequence=sequence,
            kind=kind,
            from_state=from_state,
            to_state=to_state,
            actor=actor,
            occurred_at=occurred_at,
            report_revision=report_revision,
            content=content,
        )
        return transition_id

    # ------------------------------------------------------------------
    # read tools
    # ------------------------------------------------------------------

    @tool
    def list_tickets(
        self,
        incident_id: Optional[str] = None,
        service: Optional[str] = None,
        region: Optional[str] = None,
        states: Optional[List[TicketState]] = None,
        fired_from: Optional[DateTimeStr] = None,
        fired_to: Optional[DateTimeStr] = None,
        include_suppressed: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List alert tickets newest-first so the commander can pick the paging ticket.

        Args:
            incident_id: Exact incident id, e.g. INC-4417.
            service: Exact service name as paged, e.g. checkout-api (not corrected when mistyped).
            region: Exact region, e.g. prod-eu-west-1.
            states: Any of open, acknowledged, resolved, suppressed.
            fired_from: Inclusive lower bound on fired_at (UTC ISO-8601 instant).
            fired_to: Exclusive upper bound on fired_at; must be later than fired_from.
            include_suppressed: Default true; false drops suppressed tickets even if states names suppressed.
            limit: Page size, 1-50, default 25; larger values are refused.
            offset: Rows to skip within the ordered match set, default 0.

        Returns:
            Object with tickets, limit, offset, total, next_offset and truncated. Carry
            ticket_id, incident_id, service, region, rule, severity and fired_at onward.
        """
        try:
            inc = self._check_opt_str(incident_id, "incident_id")
            svc = self._check_opt_str(service, "service")
            reg = self._check_opt_str(region, "region")
            state_set = self._check_states(states)
            lower = self._check_instant(fired_from, "fired_from")
            upper = self._check_instant(fired_to, "fired_to")
            if lower is not None and upper is not None and upper <= lower:
                raise _Refusal("invalid_parameter", "fired_to must be later than fired_from", "fired_to")
            if not isinstance(include_suppressed, bool):
                raise _Refusal("invalid_parameter", "include_suppressed must be a boolean", "include_suppressed")
            size = self._check_limit(limit, "limit")
            start = self._check_offset(offset, "offset")
        except _Refusal as exc:
            return exc.error

        matched: List[AlertTicket] = []
        for ticket in self.config.tickets.values():
            if inc is not None and ticket.incident_id != inc:
                continue
            if svc is not None and ticket.service != svc:
                continue
            if reg is not None and ticket.region != reg:
                continue
            if state_set is not None and ticket.state not in state_set:
                continue
            if not include_suppressed and ticket.state == "suppressed":
                continue
            fired = _parse_instant(ticket.fired_at)
            if lower is not None and (fired is None or fired < lower):
                continue
            if upper is not None and (fired is None or fired >= upper):
                continue
            matched.append(ticket)
        matched.sort(key=lambda t: (-_epoch_seconds(t.fired_at), t.ticket_id))

        total = len(matched)
        page = matched[start:start + size]
        cursor = start + len(page)
        next_offset = cursor if cursor < total else None
        return {
            "tickets": [self._ticket_summary(ticket) for ticket in page],
            "limit": size,
            "offset": start,
            "total": total,
            "next_offset": next_offset,
            "truncated": next_offset is not None,
        }

    @tool
    def get_ticket(
        self,
        ticket_id: str,
        history_offset: int = 0,
        history_limit: int = 25,
    ) -> dict:
        """Read one ticket back with rule and assignee detail and a bounded history page.

        Args:
            ticket_id: Ticket to read, e.g. T-8841, discovered from list_tickets.
            history_offset: Transitions to skip, default 0.
            history_limit: History page size, 1-50, default 25.

        Returns:
            Full ticket record plus assignee_detail, rule_detail and a history page ordered by
            sequence with history_offset, history_limit, history_total, next_history_offset,
            history_truncated.
        """
        try:
            tid = self._check_str(ticket_id, "ticket_id")
            hoff = self._check_offset(history_offset, "history_offset")
            hlim = self._check_limit(history_limit, "history_limit")
            ticket = self.config.tickets.get(tid)
            if ticket is None:
                raise _Refusal("ticket_not_found", f"no ticket {tid}; use list_tickets to find a ticket id", "ticket_id")
        except _Refusal as exc:
            return exc.error

        record = self._ticket_record(ticket)
        person = self.config.assignees.get(ticket.assignee) if ticket.assignee is not None else None
        record["assignee_detail"] = (
            {"person_id": person.person_id, "display_name": person.display_name, "role": person.role}
            if person is not None
            else None
        )
        rule = self.config.rules.get(ticket.rule)
        record["rule_detail"] = (
            {
                "rule_id": rule.rule_id,
                "service": rule.service,
                "region": rule.region,
                "default_severity": rule.default_severity,
                "summary": rule.summary,
            }
            if rule is not None
            else None
        )
        rows = self._history_rows(self.config, tid)
        page = rows[hoff:hoff + hlim]
        cursor = hoff + len(page)
        next_history_offset = cursor if cursor < len(rows) else None
        record["history"] = [self._transition_record(row) for row in page]
        record["history_offset"] = hoff
        record["history_limit"] = hlim
        record["history_total"] = len(rows)
        record["next_history_offset"] = next_history_offset
        record["history_truncated"] = next_history_offset is not None
        return record

    # ------------------------------------------------------------------
    # ticket writes
    # ------------------------------------------------------------------

    @tool
    def acknowledge_ticket(self, ticket_id: str, assignee: PersonId, note: Optional[str] = None) -> dict:
        """Take ownership of an open ticket and move it to acknowledged.

        Args:
            ticket_id: Ticket to acknowledge, e.g. T-8841, from list_tickets.
            assignee: person_id taking ownership; must exist in the desk directory.
            note: Optional comment up to 500 characters, stored as the transition content.

        Returns:
            The updated ticket record plus transition_id and history_total. Refuses with
            invalid_transition unless the ticket is open, and writes nothing on any refusal.
        """
        try:
            tid = self._check_str(ticket_id, "ticket_id")
            who = self._check_str(assignee, "assignee")
            text = self._check_note(note, "note")
            candidate = self._clone()
            ticket = candidate.tickets.get(tid)
            if ticket is None:
                raise _Refusal("ticket_not_found", f"no ticket {tid}; use list_tickets to find a ticket id", "ticket_id")
            if who not in candidate.assignees:
                raise _Refusal(
                    "assignee_not_found",
                    f"no assignee {who}; known assignees: {', '.join(sorted(candidate.assignees))}",
                    "assignee",
                )
            if ticket.state != "open":
                raise _Refusal(
                    "invalid_transition",
                    f"ticket {tid} is {ticket.state}; acknowledge requires state open",
                    "state",
                )
            now = self._now_z()
            ticket.state = "acknowledged"
            ticket.assignee = who
            ticket.last_state_change_at = now
            ticket.state_revision += 1
            transition_id = self._append_transition(
                candidate, ticket, "acknowledged", "open", "acknowledged", who, now, None, text
            )
            committed = IncidentAlertsState.model_validate(candidate.model_dump())
            result = self._ticket_record(committed.tickets[tid])
            result["transition_id"] = transition_id
            result["history_total"] = self._history_total(committed, tid)
        except _Refusal as exc:
            return exc.error
        self.config = committed
        return result

    @tool
    def attach_report_revision(
        self,
        ticket_id: str,
        incident_id: str,
        report_revision: str,
        published_at: DateTimeStr,
    ) -> dict:
        """Record the published report revision that a later reader follows from this ticket.

        Args:
            ticket_id: Ticket to attach the reference to, e.g. T-8841, from list_tickets.
            incident_id: incident_id from the published report packet; must equal the ticket's incident_id.
            report_revision: Published revision from the packet, e.g. INC-4417-r1; non-blank, max 64 characters.
            published_at: Publication instant the producer declared (UTC ISO-8601); not later than the member clock.

        Returns:
            The updated ticket record plus transition_id and transition_kind (attached or replaced).
            State is unchanged; the superseded revision stays readable on the earlier attach entry.
        """
        try:
            tid = self._check_str(ticket_id, "ticket_id")
            inc = self._check_str(incident_id, "incident_id")
            rev = self._check_str(report_revision, "report_revision")
            if not rev.strip():
                raise _Refusal("invalid_report_revision", "report_revision must not be blank", "report_revision")
            if len(rev) > 64:
                raise _Refusal(
                    "invalid_report_revision", "report_revision must be at most 64 characters", "report_revision"
                )
            published = self._check_instant(published_at, "published_at", code="invalid_published_at")
            if published is None:
                raise _Refusal(
                    "invalid_published_at",
                    "published_at is required and must be an ISO-8601 instant such as 2026-07-20T14:32:10Z",
                    "published_at",
                )
            clock = self._check_instant(self.config.current_time, "current_time")
            if clock is not None and published > clock:
                raise _Refusal(
                    "published_at_in_future",
                    f"published_at {published_at} is later than the member clock {self.config.current_time}",
                    "published_at",
                )
            candidate = self._clone()
            ticket = candidate.tickets.get(tid)
            if ticket is None:
                raise _Refusal("ticket_not_found", f"no ticket {tid}; use list_tickets to find a ticket id", "ticket_id")
            if ticket.state == "suppressed":
                raise _Refusal(
                    "invalid_transition",
                    f"ticket {tid} is suppressed; a suppressed duplicate cannot take a report reference",
                    "state",
                )
            if inc != ticket.incident_id:
                raise _Refusal(
                    "report_incident_mismatch",
                    f"packet incident_id {inc} does not match ticket {tid} incident {ticket.incident_id}",
                    "incident_id",
                )
            kind = "report_reference_replaced" if ticket.report_revision is not None else "report_reference_attached"
            now = self._now_z()
            ticket.report_revision = rev
            ticket.report_published_at = published_at
            ticket.report_reference_attached_at = now
            ticket.state_revision += 1
            transition_id = self._append_transition(
                candidate, ticket, kind, None, None, "incident-scribe", now, rev, None
            )
            committed = IncidentAlertsState.model_validate(candidate.model_dump())
            result = self._ticket_record(committed.tickets[tid])
            result["transition_id"] = transition_id
            result["transition_kind"] = kind
            result["history_total"] = self._history_total(committed, tid)
        except _Refusal as exc:
            return exc.error
        self.config = committed
        return result

    @tool
    def resolve_ticket(self, ticket_id: str, note: Optional[str] = None) -> dict:
        """Close an acknowledged ticket that already carries a published report reference.

        Args:
            ticket_id: Ticket to close, e.g. T-8841, from list_tickets.
            note: Optional resolution note up to 500 characters, kept as resolution_note and transition content.

        Returns:
            The updated ticket record plus transition_id and history_total. Refuses with
            report_reference_required before a report is attached and invalid_transition from any
            state other than acknowledged; a refused call writes nothing.
        """
        try:
            tid = self._check_str(ticket_id, "ticket_id")
            text = self._check_note(note, "note")
            candidate = self._clone()
            ticket = candidate.tickets.get(tid)
            if ticket is None:
                raise _Refusal("ticket_not_found", f"no ticket {tid}; use list_tickets to find a ticket id", "ticket_id")
            if ticket.state != "acknowledged":
                raise _Refusal(
                    "invalid_transition",
                    f"ticket {tid} is {ticket.state}; resolve requires state acknowledged",
                    "state",
                )
            if ticket.report_revision is None:
                raise _Refusal(
                    "report_reference_required",
                    f"ticket {tid} holds no report revision for {ticket.incident_id}; attach the published report before resolving",
                    "ticket_id",
                )
            actor = ticket.assignee if ticket.assignee is not None else "incident-scribe"
            now = self._now_z()
            ticket.state = "resolved"
            ticket.resolved_at = now
            ticket.resolution_note = text
            ticket.last_state_change_at = now
            ticket.state_revision += 1
            transition_id = self._append_transition(
                candidate, ticket, "resolved", "acknowledged", "resolved", actor, now, ticket.report_revision, text
            )
            committed = IncidentAlertsState.model_validate(candidate.model_dump())
            result = self._ticket_record(committed.tickets[tid])
            result["transition_id"] = transition_id
            result["history_total"] = self._history_total(committed, tid)
        except _Refusal as exc:
            return exc.error
        self.config = committed
        return result

    @tool
    def reopen_ticket(self, ticket_id: str, reason: str) -> dict:
        """Undo a resolved ticket, returning it to open with the reason recorded.

        Args:
            ticket_id: Resolved ticket to reopen, e.g. T-8834, from list_tickets.
            reason: Required explanation, 1-500 characters, stored as the reopened transition content.

        Returns:
            The updated ticket record plus transition_id and transition_kind. The withdrawn report
            revision stays on the ticket and on the reopened entry; resolved_at and resolution_note
            are cleared. Refuses with invalid_transition unless the ticket is resolved.
        """
        try:
            tid = self._check_str(ticket_id, "ticket_id")
            text = self._check_note(reason, "reason")
            if text is None:
                raise _Refusal("invalid_note", "reason must be 1 to 500 characters", "reason")
            candidate = self._clone()
            ticket = candidate.tickets.get(tid)
            if ticket is None:
                raise _Refusal("ticket_not_found", f"no ticket {tid}; use list_tickets to find a ticket id", "ticket_id")
            if ticket.state != "resolved":
                raise _Refusal(
                    "invalid_transition",
                    f"ticket {tid} is {ticket.state}; reopen requires state resolved",
                    "state",
                )
            actor = ticket.assignee if ticket.assignee is not None else "incident-scribe"
            withdrawn = ticket.report_revision
            now = self._now_z()
            ticket.state = "open"
            ticket.resolved_at = None
            ticket.resolution_note = None
            ticket.last_state_change_at = now
            ticket.state_revision += 1
            transition_id = self._append_transition(
                candidate, ticket, "reopened", "resolved", "open", actor, now, withdrawn, text
            )
            committed = IncidentAlertsState.model_validate(candidate.model_dump())
            result = self._ticket_record(committed.tickets[tid])
            result["transition_id"] = transition_id
            result["transition_kind"] = "reopened"
            result["history_total"] = self._history_total(committed, tid)
        except _Refusal as exc:
            return exc.error
        self.config = committed
        return result

    @tool
    def add_ticket_note(self, ticket_id: str, content: str, actor: PersonId) -> dict:
        """Append operator commentary to a ticket timeline without touching its state.

        Args:
            ticket_id: Ticket to annotate, e.g. T-8834, from list_tickets.
            content: Note text, 1-500 characters, readable in the get_ticket history page.
            actor: person_id of the author; must exist in the desk directory.

        Returns:
            Object with ticket_id, state, state_revision, transition_id, transition_kind (note),
            occurred_at and history_total. state_revision does not move when a note is added.
        """
        try:
            tid = self._check_str(ticket_id, "ticket_id")
            text = self._check_note(content, "content")
            if text is None:
                raise _Refusal("invalid_note", "content must be 1 to 500 characters", "content")
            who = self._check_str(actor, "actor")
            candidate = self._clone()
            ticket = candidate.tickets.get(tid)
            if ticket is None:
                raise _Refusal("ticket_not_found", f"no ticket {tid}; use list_tickets to find a ticket id", "ticket_id")
            if who not in candidate.assignees:
                raise _Refusal(
                    "assignee_not_found",
                    f"no assignee {who}; known assignees: {', '.join(sorted(candidate.assignees))}",
                    "actor",
                )
            now = self._now_z()
            transition_id = self._append_transition(
                candidate, ticket, "note", None, None, who, now, None, text
            )
            committed = IncidentAlertsState.model_validate(candidate.model_dump())
            result = {
                "ticket_id": committed.tickets[tid].ticket_id,
                "state": committed.tickets[tid].state,
                "state_revision": committed.tickets[tid].state_revision,
                "transition_id": transition_id,
                "transition_kind": "note",
                "occurred_at": now,
                "history_total": self._history_total(committed, tid),
            }
        except _Refusal as exc:
            return exc.error
        self.config = committed
        return result


DATABASE_SCHEMA = [AlertRule, Assignee, AlertTicket, TicketTransition, IncidentAlertsState]

TOOL_CLASS = IncidentAlerts
