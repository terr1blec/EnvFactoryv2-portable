"""CobaltCRM - Cobalt Ledger's CRM sales-operations console for CL-2026-Q4.

Imports MeridianAds lead-record wires, routes and dispositions leads locally, and
exports versioned lead-outcome report wires to Lantern Studio.
"""

import re
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")
CAMPAIGN_ID = "CL-2026-Q4"
OPERATOR = "Sales operations manager, CobaltCRM"
CONSENT_BASES = ("LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT")
LEAD_STATUSES = ("NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED")
DISPOSITION_KINDS = ("CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED")
DISPOSITION_FIELDS = Literal["CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED"]
LEAD_STATUS_FIELD = Literal["NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED"]

ALLOWED_TRANSITIONS = {
    "NEW": ("CONTACTED", "DISQUALIFIED"),
    "CONTACTED": ("CONTACTED", "QUALIFIED", "DISQUALIFIED"),
    "QUALIFIED": ("QUALIFIED", "CONVERTED", "DISQUALIFIED"),
    "CONVERTED": (),
    "DISQUALIFIED": (),
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """A controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> Dict[str, object]:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_field", f"{field} must be a non-empty string.", field)
    return value


def _require_optional_text(value: object, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _Refusal("invalid_field", f"{field} must be a string and is never null; pass an empty string instead.", field)
    return value


def _require_positive_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _Refusal("invalid_field", f"{field} must be an integer of at least 1.", field)
    return value


def _require_page_int(value: object, field: str, lo: int, hi: Optional[int]) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_pagination", f"{field} must be an integer between {lo} and {hi if hi is not None else 'infinity'}.", field)
    if value < lo or (hi is not None and value > hi):
        raise _Refusal("invalid_pagination", f"{field} must be between {lo} and {hi if hi is not None else 'infinity'}; got {value}.", field)
    return value


def _parse_instant(value: str, field: str) -> datetime:
    text = _require_text(value, field).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_datetime", f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-12T15:42:00Z.", field)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal("invalid_datetime", f"{field} must include a timezone offset; naive instants are refused.", field)
    return parsed


def _parse_date(value: str, field: str) -> date:
    text = _require_text(value, field)
    if not _DATE_RE.match(text):
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form in America/New_York.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_date", f"{field} is not a real calendar date: {text}.", field)


def _local_date(instant: datetime) -> date:
    return instant.astimezone(NY).date()


def _next_id(prefix: str, last_seq: int, taken: Dict[str, object]) -> Tuple[str, int]:
    counter = last_seq
    while True:
        counter += 1
        candidate = f"{prefix}-{counter:06d}"
        if candidate not in taken:
            return candidate, counter


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class ReceivedLeadRecord(BaseModel):
    """Immutable custody copy of one MeridianAds lead-record wire."""

    lead_id: str = Field(description="MeridianAds business key; unique custody key used only for duplicate detection.")
    campaign_id: str = Field(description="Campaign identity; always CL-2026-Q4 for this console.")
    media_order_id: str = Field(description="MeridianAds media-order provenance preserved as received.")
    media_order_version: int = Field(ge=1, description="Positive media-order version from the producer wire.")
    segment_id: str = Field(description="Audience-segment provenance preserved as received; used only by the routing rule.")
    segment_version: int = Field(ge=1, description="Positive audience-segment version from the producer wire.")
    lead_source: str = Field(description="Producer lead-source value such as PAID_SOCIAL_LEAD_FORM; open catalog.")
    company_name: str = Field(description="Company name from the lead wire, preserved as received.")
    contact_name: str = Field(description="Contact name from the lead wire, preserved as received.")
    job_title: str = Field(description="Contact job title from the lead wire, preserved as received.")
    email: str = Field(description="Contact email from the lead wire, preserved as received.")
    region: str = Field(description="Producer region value such as US-NE; used only by the routing rule.")
    consent_basis: Literal["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"] = Field(
        description="Consent basis from the wire; preserved and never recomputed by CobaltCRM."
    )
    captured_at: str = Field(description="Timezone-aware ISO 8601 capture instant from the wire; never after received_at.")
    status: Literal["NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED"] = Field(
        description="Producer-owned wire status preserved exactly and distinct from the local follow-up status."
    )
    received_at: str = Field(description="Local custody timestamp equal to current_time at import.")


class LeadWorkItem(BaseModel):
    """CobaltCRM-owned follow-up state for one received lead."""

    lead_id: str = Field(description="Unique link to the ReceivedLeadRecord.")
    local_status: Literal["NEW", "CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED"] = Field(
        default="NEW",
        description="Derived follow-up status taken from the latest active disposition entry, or NEW.",
    )
    current_disposition_entry_id: Optional[str] = Field(
        default=None, description="Entry id of the active disposition determining local_status; null when NEW."
    )


class RoutingAssignment(BaseModel):
    """Append-only routing history entry; the unsuperseded entry is current."""

    assignment_id: str = Field(description="Monotonic local assignment identifier such as RA-000001.")
    lead_id: str = Field(description="Received lead this assignment belongs to.")
    queue_id: str = Field(description="Target sales queue from list_sales_queues.")
    routing_rule_id: Optional[str] = Field(
        default=None, description="Routing rule that produced the queue automatically; null for a manual assignment."
    )
    assigned_at: str = Field(description="current_time when the assignment was appended.")
    assigned_by: str = Field(default=OPERATOR, description="Operator label that created the assignment.")
    superseded_at: Optional[str] = Field(
        default=None, description="current_time when a later assignment replaced this one; null while current."
    )


class DispositionEntry(BaseModel):
    """Append-only local follow-up evidence for one received lead."""

    entry_id: str = Field(description="Monotonic local entry identifier such as DE-000001; final tie-breaker in ordering.")
    lead_id: str = Field(description="Received lead that owns this entry; entries are never moved between leads.")
    disposition: Literal["CONTACTED", "QUALIFIED", "DISQUALIFIED", "CONVERTED"] = Field(
        description="Local follow-up milestone recorded against the lead."
    )
    occurred_at: str = Field(description="Timezone-aware instant of the follow-up event itself.")
    recorded_at: str = Field(description="current_time when the entry was recorded.")
    recorded_by: str = Field(default=OPERATOR, description="Operator label that recorded the entry.")
    notes: str = Field(default="", description="Free-text note; may be empty and is never null.")
    voided_at: Optional[str] = Field(default=None, description="current_time when voided; null while active.")
    voided_by: Optional[str] = Field(default=None, description="Operator label that voided the entry; null while active.")
    void_reason: Optional[str] = Field(default=None, description="Required non-empty reason stored when voided; null while active.")


class OutcomeReportDraft(BaseModel):
    """Unsent frozen outcome-report snapshot and evidence set."""

    draft_id: str = Field(description="Monotonic local draft identifier such as OD-000001.")
    outcome_report_id: str = Field(description="Stable report-series business ID supplied by the operator.")
    outcome_report_version: int = Field(ge=1, description="Computed next version for the outcome_report_id.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Highest exported version at preparation; null for version 1."
    )
    campaign_id: str = Field(default=CAMPAIGN_ID, description="Fixed campaign identity CL-2026-Q4.")
    media_order_id: str = Field(description="Media-order scope selected for this snapshot.")
    media_order_version: int = Field(ge=1, description="Positive media-order version selected for this snapshot.")
    period_start: str = Field(description="Inclusive start date YYYY-MM-DD in America/New_York.")
    period_end: str = Field(description="Inclusive end date YYYY-MM-DD in America/New_York.")
    generated_at: str = Field(description="current_time at preparation; snapshot cutoff for imports and dispositions.")
    leads_received: int = Field(ge=0, description="Distinct matching leads captured inside the period and imported by generated_at.")
    leads_contacted: int = Field(ge=0, description="Included leads with any active disposition entry by generated_at.")
    qualified: int = Field(ge=0, description="Included leads whose local status is QUALIFIED or CONVERTED.")
    disqualified: int = Field(ge=0, description="Included leads whose local status is DISQUALIFIED.")
    converted: int = Field(ge=0, description="Included leads whose local status is CONVERTED.")
    included_lead_ids: List[str] = Field(default_factory=list, description="Frozen ids of the included received leads.")
    included_disposition_entry_ids: List[str] = Field(
        default_factory=list, description="Frozen ids of all active disposition entries of the included leads."
    )
    status: Literal["ACTIVE", "EXPORTED", "DISCARDED"] = Field(
        default="ACTIVE", description="ACTIVE while unsent, then EXPORTED or DISCARDED."
    )
    discarded_at: Optional[str] = Field(default=None, description="current_time when discarded; null otherwise.")


class OutcomeReportVersion(BaseModel):
    """Immutable exported lead-outcome wire version."""

    outcome_report_id: str = Field(description="Stable report-series business ID.")
    outcome_report_version: int = Field(ge=1, description="Positive version; the highest version per series is current.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Prior highest version; null only for version 1."
    )
    campaign_id: str = Field(default=CAMPAIGN_ID, description="Fixed campaign identity CL-2026-Q4.")
    media_order_id: str = Field(description="Media-order scope exported in this version.")
    media_order_version: int = Field(ge=1, description="Positive media-order version exported in this version.")
    period_start: str = Field(description="Inclusive report period start date in America/New_York.")
    period_end: str = Field(description="Inclusive report period end date in America/New_York.")
    leads_received: int = Field(ge=0, description="Frozen received count.")
    leads_contacted: int = Field(ge=0, description="Frozen contacted count.")
    qualified: int = Field(ge=0, description="Frozen qualified count.")
    disqualified: int = Field(ge=0, description="Frozen disqualified count.")
    converted: int = Field(ge=0, description="Frozen converted count.")
    status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Wire status; normal exports write CURRENT.")
    generated_at: str = Field(description="Snapshot generation instant carried from the draft.")
    sent_at: str = Field(description="Local current_time when exported; not part of the wire.")
    is_current: bool = Field(default=False, description="Derived projection: true only for the highest version of its series.")
    included_lead_ids: List[str] = Field(default_factory=list, description="Frozen evidence lead ids.")
    included_disposition_entry_ids: List[str] = Field(default_factory=list, description="Frozen evidence disposition-entry ids.")


class SalesQueue(BaseModel):
    """Static follow-up destination used by automatic and manual routing."""

    queue_id: str = Field(description="Queue identifier such as QUEUE-NE-MFG or QUEUE-UNROUTED.")
    name: str = Field(description="Human-readable queue name.")


class RoutingRule(BaseModel):
    """Static ordered first-match-wins routing rule."""

    rule_id: str = Field(description="Rule identifier such as RULE-NE-MFG or RULE-CATCHALL.")
    priority: int = Field(ge=0, description="Lower values match first.")
    match_segment_id: Optional[str] = Field(default=None, description="Required segment_id for a match; null means any segment.")
    match_region: Optional[str] = Field(default=None, description="Required region for a match; null means any region.")
    target_queue_id: str = Field(description="Queue assigned when the rule matches.")
    is_active: bool = Field(default=True, description="Whether the rule participates in automatic routing.")


def _default_sales_queues() -> Dict[str, SalesQueue]:
    rows = [
        SalesQueue(queue_id="QUEUE-NE-MFG", name="New England Manufacturing follow-up"),
        SalesQueue(queue_id="QUEUE-UNROUTED", name="Unrouted fallback"),
    ]
    return {row.queue_id: row for row in rows}


def _default_routing_rules() -> Dict[str, RoutingRule]:
    rows = [
        RoutingRule(
            rule_id="RULE-NE-MFG",
            priority=10,
            match_segment_id="AUD-NE-MFG-01",
            match_region="US-NE",
            target_queue_id="QUEUE-NE-MFG",
            is_active=True,
        ),
        RoutingRule(
            rule_id="RULE-CATCHALL",
            priority=999,
            match_segment_id=None,
            match_region=None,
            target_queue_id="QUEUE-UNROUTED",
            is_active=True,
        ),
    ]
    return {row.rule_id: row for row in rows}


class CobaltCRMConfig(BaseModel):
    """Complete CobaltCRM state for the CL-2026-Q4 console."""

    current_time: str = Field(
        default="2026-08-24T13:00:00+00:00",
        description="Simulator clock; the only source of 'now' for every tool.",
    )
    leads: Dict[str, ReceivedLeadRecord] = Field(default_factory=dict, description="Immutable received lead records keyed by lead_id.")
    work_items: Dict[str, LeadWorkItem] = Field(default_factory=dict, description="Local follow-up work items keyed by lead_id.")
    routing_assignments: Dict[str, RoutingAssignment] = Field(default_factory=dict, description="Routing history keyed by assignment_id.")
    dispositions: Dict[str, DispositionEntry] = Field(default_factory=dict, description="Disposition evidence keyed by entry_id.")
    drafts: Dict[str, OutcomeReportDraft] = Field(default_factory=dict, description="Outcome-report drafts keyed by draft_id.")
    outcome_reports: Dict[str, OutcomeReportVersion] = Field(
        default_factory=dict, description="Exported report versions keyed by '<outcome_report_id>#<version>'."
    )
    sales_queues: Dict[str, SalesQueue] = Field(default_factory=_default_sales_queues, description="Static sales queues keyed by queue_id.")
    routing_rules: Dict[str, RoutingRule] = Field(default_factory=_default_routing_rules, description="Static routing rules keyed by rule_id.")
    assignment_seq: int = Field(default=0, ge=0, description="Last issued routing-assignment sequence number.")
    disposition_seq: int = Field(default=0, ge=0, description="Last issued disposition-entry sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued outcome-report-draft sequence number.")


def _recompute_work_item(state: CobaltCRMConfig, lead_id: str) -> None:
    """Single helper deriving a work item's local status from its active entries."""
    active = [entry for entry in state.dispositions.values() if entry.lead_id == lead_id and entry.voided_at is None]
    item = state.work_items[lead_id]
    if not active:
        item.local_status = "NEW"
        item.current_disposition_entry_id = None
        return
    active.sort(key=lambda entry: (_parse_instant(entry.occurred_at, "occurred_at"), _parse_instant(entry.recorded_at, "recorded_at"), entry.entry_id))
    latest = active[-1]
    item.local_status = latest.disposition
    item.current_disposition_entry_id = latest.entry_id


def _current_assignment(state: CobaltCRMConfig, lead_id: str) -> Optional[RoutingAssignment]:
    current = [row for row in state.routing_assignments.values() if row.lead_id == lead_id and row.superseded_at is None]
    if not current:
        return None
    current.sort(key=lambda row: (_parse_instant(row.assigned_at, "assigned_at"), row.assignment_id))
    return current[-1]


def _match_rule(state: CobaltCRMConfig, lead: ReceivedLeadRecord) -> Optional[RoutingRule]:
    rules = [rule for rule in state.routing_rules.values() if rule.is_active]
    rules.sort(key=lambda rule: (rule.priority, rule.rule_id))
    for rule in rules:
        if rule.match_segment_id is not None and rule.match_segment_id != lead.segment_id:
            continue
        if rule.match_region is not None and rule.match_region != lead.region:
            continue
        return rule
    return None


def _highest_version(state: CobaltCRMConfig, outcome_report_id: str) -> int:
    versions = [
        row.outcome_report_version for row in state.outcome_reports.values() if row.outcome_report_id == outcome_report_id
    ]
    return max(versions) if versions else 0


def _update_currentness(state: CobaltCRMConfig) -> None:
    for row in state.outcome_reports.values():
        row.is_current = row.outcome_report_version == _highest_version(state, row.outcome_report_id)


def _is_current(state: CobaltCRMConfig, row: OutcomeReportVersion) -> bool:
    return row.outcome_report_version == _highest_version(state, row.outcome_report_id)


def _snapshot(
    state: CobaltCRMConfig,
    media_order_id: str,
    media_order_version: int,
    period_start: str,
    period_end: str,
    generated_at: str,
) -> Dict[str, object]:
    """Single helper computing outcome-report counts and the frozen evidence set."""
    cutoff = _parse_instant(generated_at, "generated_at")
    start = _parse_date(period_start, "period_start")
    end = _parse_date(period_end, "period_end")
    included: List[str] = []
    for lead_id in sorted(state.leads):
        lead = state.leads[lead_id]
        if lead.campaign_id != CAMPAIGN_ID:
            continue
        if lead.media_order_id != media_order_id or lead.media_order_version != media_order_version:
            continue
        if _parse_instant(lead.received_at, "received_at") > cutoff:
            continue
        captured_local = _local_date(_parse_instant(lead.captured_at, "captured_at"))
        if captured_local < start or captured_local > end:
            continue
        included.append(lead_id)

    contacted = qualified = disqualified = converted = 0
    entry_ids: List[str] = []
    for lead_id in included:
        active = [
            entry
            for entry in state.dispositions.values()
            if entry.lead_id == lead_id
            and entry.voided_at is None
            and _parse_instant(entry.recorded_at, "recorded_at") <= cutoff
        ]
        if active:
            contacted += 1
        entry_ids.extend(sorted(entry.entry_id for entry in active))
        local_status = state.work_items[lead_id].local_status
        if local_status in ("QUALIFIED", "CONVERTED"):
            qualified += 1
        if local_status == "CONVERTED":
            converted += 1
        if local_status == "DISQUALIFIED":
            disqualified += 1

    return {
        "leads_received": len(included),
        "leads_contacted": contacted,
        "qualified": qualified,
        "disqualified": disqualified,
        "converted": converted,
        "included_lead_ids": included,
        "included_disposition_entry_ids": sorted(entry_ids),
    }


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/leads",
        "/work_items",
        "/routing_assignments",
        "/dispositions",
        "/drafts",
        "/outcome_reports",
        "/sales_queues",
        "/routing_rules",
    ],
    "advance": ["/leads", "/work_items", "/routing_assignments"],
    "protected": [
        "/current_time",
        "/leads/*/lead_id",
        "/leads/*/campaign_id",
        "/leads/*/media_order_id",
        "/leads/*/media_order_version",
        "/leads/*/segment_id",
        "/leads/*/segment_version",
        "/leads/*/captured_at",
        "/leads/*/status",
        "/leads/*/received_at",
        "/outcome_reports/*/outcome_report_id",
        "/outcome_reports/*/outcome_report_version",
        "/outcome_reports/*/predecessor_version",
        "/outcome_reports/*/leads_received",
        "/outcome_reports/*/leads_contacted",
        "/outcome_reports/*/qualified",
        "/outcome_reports/*/disqualified",
        "/outcome_reports/*/converted",
        "/outcome_reports/*/generated_at",
        "/outcome_reports/*/sent_at",
    ],
    "collections": {
        "/leads": {"key": "lead_id"},
        "/work_items": {"key": "lead_id"},
        "/routing_assignments": {
            "key": "assignment_id",
            "counter": "/assignment_seq",
            "counter_prefix": "RA-",
            "counter_offset": 0,
        },
        "/dispositions": {
            "key": "entry_id",
            "counter": "/disposition_seq",
            "counter_prefix": "DE-",
            "counter_offset": 0,
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "OD-",
            "counter_offset": 0,
        },
        "/sales_queues": {"key": "queue_id"},
        "/routing_rules": {"key": "rule_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check CobaltCRM domain invariants for Seed/Advance writes. Pure; never mutates."""
    queues = after.get("sales_queues") or {}
    rules = after.get("routing_rules") or {}
    leads = after.get("leads") or {}
    work_items = after.get("work_items") or {}
    assignments = after.get("routing_assignments") or {}
    dispositions = after.get("dispositions") or {}
    drafts = after.get("drafts") or {}
    reports = after.get("outcome_reports") or {}
    queue_ids = sorted(queues)

    for key, row in queues.items():
        if row.get("queue_id") != key:
            raise ValueError(f"sales_queues[{key}].queue_id is {row.get('queue_id')!r}; it must equal its key {key!r}.")
    for key, row in rules.items():
        if row.get("rule_id") != key:
            raise ValueError(f"routing_rules[{key}].rule_id is {row.get('rule_id')!r}; it must equal its key {key!r}.")
        if row.get("target_queue_id") not in queues:
            raise ValueError(
                f"routing_rules[{key}].target_queue_id is {row.get('target_queue_id')!r}; "
                f"accepted queue ids are {queue_ids}."
            )

    for key, row in leads.items():
        if row.get("lead_id") != key:
            raise ValueError(f"leads[{key}].lead_id is {row.get('lead_id')!r}; it must equal its key {key!r}.")
        if row.get("campaign_id") != CAMPAIGN_ID:
            raise ValueError(f"leads[{key}].campaign_id is {row.get('campaign_id')!r}; this console accepts only {CAMPAIGN_ID}.")
        if key not in work_items:
            raise ValueError(
                f"leads[{key}] has no follow-up work item; author work_items[{key}] with local_status 'NEW' "
                "and current_disposition_entry_id null."
            )
        current = [a for a in assignments.values() if a.get("lead_id") == key and a.get("superseded_at") is None]
        if len(current) != 1:
            raise ValueError(
                f"leads[{key}] must have exactly one current routing assignment (superseded_at null); "
                f"found {len(current)}."
            )

    for key, row in work_items.items():
        if row.get("lead_id") != key:
            raise ValueError(f"work_items[{key}].lead_id is {row.get('lead_id')!r}; it must equal its key {key!r}.")
        if key not in leads:
            raise ValueError(f"work_items[{key}] has no received lead; accepted lead ids are {sorted(leads)}.")
        deciding = row.get("current_disposition_entry_id")
        if row.get("local_status") == "NEW":
            if deciding is not None:
                raise ValueError(f"work_items[{key}].local_status is NEW so current_disposition_entry_id must be null.")
        elif deciding not in dispositions:
            raise ValueError(
                f"work_items[{key}].current_disposition_entry_id is {deciding!r}; it must name an existing disposition entry."
            )

    for key, row in assignments.items():
        if row.get("assignment_id") != key:
            raise ValueError(f"routing_assignments[{key}].assignment_id is {row.get('assignment_id')!r}; it must equal its key {key!r}.")
        if row.get("lead_id") not in leads:
            raise ValueError(f"routing_assignments[{key}].lead_id is {row.get('lead_id')!r}; accepted lead ids are {sorted(leads)}.")
        if row.get("queue_id") not in queues:
            raise ValueError(
                f"routing_assignments[{key}].queue_id is {row.get('queue_id')!r}; accepted queue ids are {queue_ids}."
            )
        rule_id = row.get("routing_rule_id")
        if rule_id is not None and rule_id not in rules:
            raise ValueError(
                f"routing_assignments[{key}].routing_rule_id is {rule_id!r}; accepted rule ids are {sorted(rules)} or null."
            )

    for key, row in dispositions.items():
        if row.get("entry_id") != key:
            raise ValueError(f"dispositions[{key}].entry_id is {row.get('entry_id')!r}; it must equal its key {key!r}.")
        if row.get("lead_id") not in leads:
            raise ValueError(f"dispositions[{key}].lead_id is {row.get('lead_id')!r}; accepted lead ids are {sorted(leads)}.")
        if row.get("disposition") not in DISPOSITION_KINDS:
            raise ValueError(
                f"dispositions[{key}].disposition is {row.get('disposition')!r}; accepted values are {list(DISPOSITION_KINDS)}."
            )
        if row.get("voided_at") is None:
            if row.get("voided_by") is not None or row.get("void_reason") is not None:
                raise ValueError(
                    f"dispositions[{key}] is active (voided_at null) so voided_by and void_reason must both be null."
                )
        else:
            reason = row.get("void_reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"dispositions[{key}].void_reason must be a non-empty string once the entry is voided.")

    for key, row in drafts.items():
        if row.get("draft_id") != key:
            raise ValueError(f"drafts[{key}].draft_id is {row.get('draft_id')!r}; it must equal its key {key!r}.")
        if row.get("campaign_id") != CAMPAIGN_ID:
            raise ValueError(f"drafts[{key}].campaign_id is {row.get('campaign_id')!r}; it must be {CAMPAIGN_ID}.")
        for lead_id in row.get("included_lead_ids") or []:
            if lead_id not in leads:
                raise ValueError(
                    f"drafts[{key}].included_lead_ids names unknown lead {lead_id!r}; accepted lead ids are {sorted(leads)}."
                )
        for entry_id in row.get("included_disposition_entry_ids") or []:
            if entry_id not in dispositions:
                raise ValueError(
                    f"drafts[{key}].included_disposition_entry_ids names unknown entry {entry_id!r}; "
                    "reuse dispositions[...].entry_id values."
                )

    series: Dict[str, List[int]] = {}
    for key, row in reports.items():
        report_id = row.get("outcome_report_id")
        version = row.get("outcome_report_version")
        if key != f"{report_id}#{version}":
            raise ValueError(
                f"outcome_reports[{key}] must be keyed '<outcome_report_id>#<version>'; "
                f"expected key {f'{report_id}#{version}'!r}."
            )
        series.setdefault(report_id, []).append(version)
    for report_id, versions in series.items():
        versions = sorted(versions)
        expected = list(range(1, len(versions) + 1))
        if versions != expected:
            raise ValueError(
                f"outcome_reports for {report_id} must have contiguous versions starting at 1; found {versions}."
            )
        for version in versions:
            row = reports[f"{report_id}#{version}"]
            expected_predecessor = None if version == 1 else version - 1
            if row.get("predecessor_version") != expected_predecessor:
                raise ValueError(
                    f"outcome_reports[{report_id}#{version}].predecessor_version is "
                    f"{row.get('predecessor_version')!r}; it must be {expected_predecessor!r}."
                )

    # committed history stays byte-for-byte
    for key, old in (before.get("leads") or {}).items():
        new = leads.get(key)
        if new is None:
            raise ValueError(f"leads[{key}] is a committed received record and cannot be removed.")
        for field_name, old_value in old.items():
            if new.get(field_name) != old_value:
                raise ValueError(
                    f"leads[{key}].{field_name} is producer-owned and immutable; "
                    f"got {new.get(field_name)!r}, must stay {old_value!r}."
                )
    for key, old in (before.get("outcome_reports") or {}).items():
        new = reports.get(key)
        if new is None:
            raise ValueError(f"outcome_reports[{key}] is an exported version and cannot be removed.")
        for field_name, old_value in old.items():
            if field_name == "is_current":
                continue
            if new.get(field_name) != old_value:
                raise ValueError(
                    f"outcome_reports[{key}].{field_name} is frozen on export; "
                    f"got {new.get(field_name)!r}, must stay {old_value!r}. Export a new version instead."
                )
    for key, old in (before.get("dispositions") or {}).items():
        new = dispositions.get(key)
        if new is None:
            raise ValueError(f"dispositions[{key}] is append-only evidence and cannot be removed; void it instead.")
        for field_name, old_value in old.items():
            if field_name in ("voided_at", "voided_by", "void_reason"):
                continue
            if new.get(field_name) != old_value:
                raise ValueError(
                    f"dispositions[{key}].{field_name} is append-only; got {new.get(field_name)!r}, "
                    f"must stay {old_value!r}. Void the entry and record a new one instead."
                )
    for key, old in (before.get("routing_assignments") or {}).items():
        new = assignments.get(key)
        if new is None:
            raise ValueError(f"routing_assignments[{key}] is append-only history and cannot be removed.")
        for field_name, old_value in old.items():
            if field_name == "superseded_at":
                continue
            if new.get(field_name) != old_value:
                raise ValueError(
                    f"routing_assignments[{key}].{field_name} is append-only; got {new.get(field_name)!r}, "
                    f"must stay {old_value!r}. Append a new assignment instead."
                )
    for key, old in (before.get("drafts") or {}).items():
        new = drafts.get(key)
        if new is None:
            raise ValueError(f"drafts[{key}] cannot be removed; discard it instead.")
        for field_name, old_value in old.items():
            if field_name in ("status", "discarded_at"):
                continue
            if new.get(field_name) != old_value:
                raise ValueError(
                    f"drafts[{key}].{field_name} is frozen at preparation; got {new.get(field_name)!r}, "
                    f"must stay {old_value!r}. Prepare a new draft instead."
                )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class CobaltCRM:
    """Cobalt Ledger's CRM sales-operations console for the CL-2026-Q4 campaign."""

    def __init__(self, config: dict) -> None:
        self.config = CobaltCRMConfig(**config)

    # -- internals ---------------------------------------------------------- #
    @contextmanager
    def _transaction(self):
        work = self.config.model_copy(deep=True)
        yield work
        self.config = CobaltCRMConfig(**work.model_dump())

    @staticmethod
    def _lead_wire(lead: ReceivedLeadRecord) -> Dict[str, object]:
        return {
            "lead_id": lead.lead_id,
            "campaign_id": lead.campaign_id,
            "media_order_id": lead.media_order_id,
            "media_order_version": lead.media_order_version,
            "segment_id": lead.segment_id,
            "segment_version": lead.segment_version,
            "lead_source": lead.lead_source,
            "company_name": lead.company_name,
            "contact_name": lead.contact_name,
            "job_title": lead.job_title,
            "email": lead.email,
            "region": lead.region,
            "consent_basis": lead.consent_basis,
            "captured_at": lead.captured_at,
            "status": lead.status,
            "received_at": lead.received_at,
        }

    @staticmethod
    def _assignment_payload(row: RoutingAssignment) -> Dict[str, object]:
        return {
            "assignment_id": row.assignment_id,
            "lead_id": row.lead_id,
            "queue_id": row.queue_id,
            "routing_rule_id": row.routing_rule_id,
            "assigned_at": row.assigned_at,
            "assigned_by": row.assigned_by,
            "superseded_at": row.superseded_at,
        }

    @staticmethod
    def _disposition_payload(row: DispositionEntry) -> Dict[str, object]:
        return {
            "entry_id": row.entry_id,
            "lead_id": row.lead_id,
            "disposition": row.disposition,
            "occurred_at": row.occurred_at,
            "recorded_at": row.recorded_at,
            "recorded_by": row.recorded_by,
            "notes": row.notes,
            "voided_at": row.voided_at,
            "voided_by": row.voided_by,
            "void_reason": row.void_reason,
        }

    @staticmethod
    def _work_item_payload(item: LeadWorkItem) -> Dict[str, object]:
        return {
            "lead_id": item.lead_id,
            "local_status": item.local_status,
            "current_disposition_entry_id": item.current_disposition_entry_id,
        }

    @staticmethod
    def _draft_payload(row: OutcomeReportDraft) -> Dict[str, object]:
        return {
            "draft_id": row.draft_id,
            "outcome_report_id": row.outcome_report_id,
            "outcome_report_version": row.outcome_report_version,
            "predecessor_version": row.predecessor_version,
            "campaign_id": row.campaign_id,
            "media_order_id": row.media_order_id,
            "media_order_version": row.media_order_version,
            "period_start": row.period_start,
            "period_end": row.period_end,
            "generated_at": row.generated_at,
            "leads_received": row.leads_received,
            "leads_contacted": row.leads_contacted,
            "qualified": row.qualified,
            "disqualified": row.disqualified,
            "converted": row.converted,
            "included_lead_ids": list(row.included_lead_ids),
            "included_disposition_entry_ids": list(row.included_disposition_entry_ids),
            "status": row.status,
            "discarded_at": row.discarded_at,
        }

    @staticmethod
    def _wire_report(row: OutcomeReportVersion) -> Dict[str, object]:
        return {
            "outcome_report_id": row.outcome_report_id,
            "outcome_report_version": row.outcome_report_version,
            "predecessor_version": row.predecessor_version,
            "campaign_id": row.campaign_id,
            "media_order_id": row.media_order_id,
            "media_order_version": row.media_order_version,
            "period_start": row.period_start,
            "period_end": row.period_end,
            "leads_received": row.leads_received,
            "leads_contacted": row.leads_contacted,
            "qualified": row.qualified,
            "disqualified": row.disqualified,
            "converted": row.converted,
            "status": row.status,
            "generated_at": row.generated_at,
        }

    def _lead_payload(self, lead: ReceivedLeadRecord) -> Dict[str, object]:
        payload = self._lead_wire(lead)
        item = self.config.work_items.get(lead.lead_id)
        current = _current_assignment(self.config, lead.lead_id)
        routing_history = [
            row for row in self.config.routing_assignments.values() if row.lead_id == lead.lead_id
        ]
        routing_history.sort(key=lambda row: (_parse_instant(row.assigned_at, "assigned_at"), row.assignment_id))
        entries = [row for row in self.config.dispositions.values() if row.lead_id == lead.lead_id]
        entries.sort(key=lambda row: (_parse_instant(row.occurred_at, "occurred_at"), _parse_instant(row.recorded_at, "recorded_at"), row.entry_id))
        payload.update(
            {
                "local_status": item.local_status if item is not None else "NEW",
                "current_queue_id": current.queue_id if current is not None else None,
                "current_assignment_id": current.assignment_id if current is not None else None,
                "routing_history": [self._assignment_payload(row) for row in routing_history],
                "dispositions": [self._disposition_payload(row) for row in entries],
            }
        )
        return payload

    @staticmethod
    def _close_of_period(period_end: date) -> datetime:
        following = period_end + timedelta(days=1)
        return datetime(following.year, following.month, following.day, 0, 0, tzinfo=NY)

    # -- tools -------------------------------------------------------------- #
    @tool
    def import_lead_record(
        self,
        lead_id: str,
        campaign_id: str,
        media_order_id: str,
        media_order_version: int,
        segment_id: str,
        segment_version: int,
        lead_source: str,
        company_name: str,
        contact_name: str,
        job_title: str,
        email: str,
        region: str,
        consent_basis: Literal["LEGITIMATE_INTEREST_B2B", "CONSENT", "CONTRACT"],
        captured_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        status: LEAD_STATUS_FIELD,
    ) -> dict:
        """Import one MeridianAds export_lead_record wire and open CobaltCRM follow-up custody.

        Writes an immutable lead copy, a NEW work item and the initial automatic routing
        assignment in one step; an exact duplicate or a conflicting reuse of a held lead_id is
        refused without any write.

        Args:
            lead_id: MeridianAds lead business key; the duplicate-detection key.
            campaign_id: Campaign identity; must be CL-2026-Q4.
            media_order_id: MeridianAds media-order provenance, preserved as received.
            media_order_version: Positive integer media-order version.
            segment_id: Audience-segment provenance; used only by the routing rule.
            segment_version: Positive integer audience-segment version.
            lead_source: Producer lead-source value such as PAID_SOCIAL_LEAD_FORM (open catalog).
            company_name: Lead company name.
            contact_name: Lead contact name.
            job_title: Lead contact job title.
            email: Lead contact email address.
            region: Producer region value such as US-NE; used only by the routing rule.
            consent_basis: One of LEGITIMATE_INTEREST_B2B, CONSENT, CONTRACT; preserved unevaluated.
            captured_at: Timezone-aware ISO 8601 capture instant, not after the current clock.
            status: Wire lead status NEW, CONTACTED, QUALIFIED, DISQUALIFIED or CONVERTED.

        Returns:
            Dict with lead (all wire values plus received_at), work_item (local_status NEW) and
            routing_assignment (assignment_id, queue_id, routing_rule_id) for the new custody record.
        """
        try:
            with self._transaction() as state:
                lead_key = _require_text(lead_id, "lead_id")
                campaign = _require_text(campaign_id, "campaign_id")
                if campaign != CAMPAIGN_ID:
                    raise _Refusal(
                        "invalid_campaign",
                        f"campaign_id must be {CAMPAIGN_ID} for this console; got {campaign!r}.",
                        "campaign_id",
                    )
                media_key = _require_text(media_order_id, "media_order_id")
                media_version = _require_positive_int(media_order_version, "media_order_version")
                segment_key = _require_text(segment_id, "segment_id")
                segment_version_value = _require_positive_int(segment_version, "segment_version")
                source = _require_text(lead_source, "lead_source")
                company = _require_text(company_name, "company_name")
                contact = _require_text(contact_name, "contact_name")
                title = _require_text(job_title, "job_title")
                address = _require_text(email, "email")
                region_value = _require_text(region, "region")
                consent = _require_text(consent_basis, "consent_basis")
                if consent not in CONSENT_BASES:
                    raise _Refusal(
                        "invalid_consent_basis",
                        f"consent_basis must be one of {list(CONSENT_BASES)}; got {consent!r}.",
                        "consent_basis",
                    )
                wire_status = _require_text(status, "status")
                if wire_status not in LEAD_STATUSES:
                    raise _Refusal(
                        "invalid_lead_status",
                        f"status must be one of {list(LEAD_STATUSES)}; got {wire_status!r}.",
                        "status",
                    )
                captured_value = _require_text(captured_at, "captured_at")
                captured_instant = _parse_instant(captured_value, "captured_at")
                now = _parse_instant(state.current_time, "current_time")
                if captured_instant > now:
                    raise _Refusal(
                        "invalid_captured_at",
                        f"captured_at {captured_value} is after the current clock {state.current_time}; "
                        "a received lead cannot be captured in the future.",
                        "captured_at",
                    )

                existing = state.leads.get(lead_key)
                if existing is not None:
                    identical = (
                        existing.campaign_id == campaign
                        and existing.media_order_id == media_key
                        and existing.media_order_version == media_version
                        and existing.segment_id == segment_key
                        and existing.segment_version == segment_version_value
                        and existing.lead_source == source
                        and existing.company_name == company
                        and existing.contact_name == contact
                        and existing.job_title == title
                        and existing.email == address
                        and existing.region == region_value
                        and existing.consent_basis == consent
                        and _parse_instant(existing.captured_at, "captured_at") == captured_instant
                        and existing.status == wire_status
                    )
                    if identical:
                        raise _Refusal(
                            "duplicate_lead",
                            f"A lead record with this lead_id already exists: {lead_key}.",
                            "lead_id",
                        )
                    raise _Refusal(
                        "lead_identity_conflict",
                        f"lead_id {lead_key} is already held with different wire values; "
                        "received lead records cannot be overwritten.",
                        "lead_id",
                    )

                lead = ReceivedLeadRecord(
                    lead_id=lead_key,
                    campaign_id=campaign,
                    media_order_id=media_key,
                    media_order_version=media_version,
                    segment_id=segment_key,
                    segment_version=segment_version_value,
                    lead_source=source,
                    company_name=company,
                    contact_name=contact,
                    job_title=title,
                    email=address,
                    region=region_value,
                    consent_basis=consent,
                    captured_at=captured_value,
                    status=wire_status,
                    received_at=state.current_time,
                )
                rule = _match_rule(state, lead)
                if rule is None:
                    raise _Refusal(
                        "no_routing_rule",
                        "No active routing rule matches this lead, so no follow-up queue could be assigned.",
                        "routing_rules",
                    )
                state.leads[lead_key] = lead
                item = LeadWorkItem(lead_id=lead_key, local_status="NEW", current_disposition_entry_id=None)
                state.work_items[lead_key] = item
                assignment_id, sequence = _next_id("RA", state.assignment_seq, state.routing_assignments)
                state.assignment_seq = sequence
                assignment = RoutingAssignment(
                    assignment_id=assignment_id,
                    lead_id=lead_key,
                    queue_id=rule.target_queue_id,
                    routing_rule_id=rule.rule_id,
                    assigned_at=state.current_time,
                    assigned_by=OPERATOR,
                    superseded_at=None,
                )
                state.routing_assignments[assignment_id] = assignment
                return {
                    "lead": self._lead_wire(lead),
                    "work_item": self._work_item_payload(item),
                    "routing_assignment": self._assignment_payload(assignment),
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_leads(
        self,
        lead_id: Optional[str] = None,
        campaign_id: Optional[str] = None,
        media_order_id: Optional[str] = None,
        media_order_version: Optional[int] = None,
        queue_id: Optional[str] = None,
        local_status: Optional[LEAD_STATUS_FIELD] = None,
        captured_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        captured_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date"})]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported lead records with preserved wire values, local follow-up state and history.

        Read-only. The immutable wire status is reported separately from the derived local
        follow-up status; routing and disposition history include superseded and voided entries.

        Args:
            lead_id: Exact MeridianAds lead_id for a single-lead readback.
            campaign_id: Exact campaign ID filter.
            media_order_id: Exact media-order ID filter.
            media_order_version: Exact positive media-order version filter; other values are refused.
            queue_id: Queue id from list_sales_queues; matches the current (unsuperseded) assignment.
            local_status: Current local status NEW, CONTACTED, QUALIFIED, DISQUALIFIED or CONVERTED;
                any other value is refused.
            captured_from: Inclusive America/New_York start date YYYY-MM-DD on captured_at.
            captured_to: Inclusive America/New_York end date YYYY-MM-DD on captured_at.
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Dict with leads (wire fields, received_at, local_status, current_queue_id,
            current_assignment_id, routing_history, dispositions), total, limit and offset;
            ordered by received_at descending then lead_id.
        """
        try:
            page_size = _require_page_int(limit, "limit", 1, 200)
            start_index = _require_page_int(offset, "offset", 0, None)
            if media_order_version is not None:
                media_version_filter = _require_positive_int(media_order_version, "media_order_version")
            else:
                media_version_filter = None
            if local_status is not None:
                status_filter = _require_text(local_status, "local_status")
                if status_filter not in LEAD_STATUSES:
                    raise _Refusal(
                        "invalid_local_status",
                        f"local_status must be one of {list(LEAD_STATUSES)}; got {status_filter!r}.",
                        "local_status",
                    )
            else:
                status_filter = None
            from_date = _parse_date(captured_from, "captured_from") if captured_from is not None else None
            to_date = _parse_date(captured_to, "captured_to") if captured_to is not None else None
            if from_date is not None and to_date is not None and from_date > to_date:
                raise _Refusal(
                    "invalid_date_range",
                    f"captured_from {captured_from} is after captured_to {captured_to}.",
                    "captured_from",
                )

            matched: List[ReceivedLeadRecord] = []
            for lead in self.config.leads.values():
                if lead_id is not None and lead.lead_id != lead_id:
                    continue
                if campaign_id is not None and lead.campaign_id != campaign_id:
                    continue
                if media_order_id is not None and lead.media_order_id != media_order_id:
                    continue
                if media_version_filter is not None and lead.media_order_version != media_version_filter:
                    continue
                if queue_id is not None:
                    current = _current_assignment(self.config, lead.lead_id)
                    if current is None or current.queue_id != queue_id:
                        continue
                if status_filter is not None:
                    item = self.config.work_items.get(lead.lead_id)
                    derived = item.local_status if item is not None else "NEW"
                    if derived != status_filter:
                        continue
                if from_date is not None or to_date is not None:
                    captured_local = _local_date(_parse_instant(lead.captured_at, "captured_at"))
                    if from_date is not None and captured_local < from_date:
                        continue
                    if to_date is not None and captured_local > to_date:
                        continue
                matched.append(lead)

            matched.sort(key=lambda lead: lead.lead_id)
            matched.sort(key=lambda lead: _parse_instant(lead.received_at, "received_at"), reverse=True)
            page = matched[start_index: start_index + page_size]
            return {
                "leads": [self._lead_payload(lead) for lead in page],
                "total": len(matched),
                "limit": page_size,
                "offset": start_index,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def route_lead(self, lead_id: str, queue_id: Optional[str] = None) -> dict:
        """Assign an imported lead to a follow-up queue and append routing history.

        Omit queue_id to apply the first active routing rule by ascending priority; pass a queue
        from list_sales_queues for a manual assignment. The prior current assignment is
        superseded at the same instant. Routing never changes local status or report counts.

        Args:
            lead_id: Imported lead to route.
            queue_id: Optional manual queue id from list_sales_queues; omit to use the active rule.

        Returns:
            Dict with lead_id, assignment (assignment_id, queue_id, routing_rule_id, assigned_at,
            assigned_by, superseded_at null) and superseded_assignment_id.
        """
        try:
            with self._transaction() as state:
                lead_key = _require_text(lead_id, "lead_id")
                lead = state.leads.get(lead_key)
                if lead is None:
                    raise _Refusal(
                        "lead_not_found",
                        f"No received lead record exists for lead_id {lead_key}; import it first with import_lead_record.",
                        "lead_id",
                    )
                if queue_id is not None:
                    target = _require_text(queue_id, "queue_id")
                    if target not in state.sales_queues:
                        raise _Refusal(
                            "invalid_queue",
                            f"queue_id {target!r} is not a sales queue; accepted queue ids are {sorted(state.sales_queues)}.",
                            "queue_id",
                        )
                    rule_id: Optional[str] = None
                else:
                    rule = _match_rule(state, lead)
                    if rule is None:
                        raise _Refusal(
                            "no_routing_rule",
                            "No active routing rule matches this lead; pass an explicit queue_id from list_sales_queues.",
                            "queue_id",
                        )
                    target = rule.target_queue_id
                    rule_id = rule.rule_id

                previous = _current_assignment(state, lead_key)
                if previous is not None:
                    previous.superseded_at = state.current_time
                assignment_id, sequence = _next_id("RA", state.assignment_seq, state.routing_assignments)
                state.assignment_seq = sequence
                assignment = RoutingAssignment(
                    assignment_id=assignment_id,
                    lead_id=lead_key,
                    queue_id=target,
                    routing_rule_id=rule_id,
                    assigned_at=state.current_time,
                    assigned_by=OPERATOR,
                    superseded_at=None,
                )
                state.routing_assignments[assignment_id] = assignment
                return {
                    "lead_id": lead_key,
                    "assignment": self._assignment_payload(assignment),
                    "superseded_assignment_id": previous.assignment_id if previous is not None else None,
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_disposition(
        self,
        lead_id: str,
        disposition: DISPOSITION_FIELDS,
        occurred_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        notes: str = "",
    ) -> dict:
        """Append local follow-up evidence for an imported, routed lead and recompute its status.

        Allowed moves: NEW to CONTACTED or DISQUALIFIED; CONTACTED to CONTACTED, QUALIFIED or
        DISQUALIFIED; QUALIFIED to QUALIFIED, CONVERTED or DISQUALIFIED. An active CONVERTED or
        DISQUALIFIED entry is terminal until voided. The received lead wire and already exported
        report versions are never changed.

        Args:
            lead_id: Imported lead receiving the disposition.
            disposition: One of CONTACTED, QUALIFIED, DISQUALIFIED, CONVERTED.
            occurred_at: Timezone-aware instant of the follow-up event; at or after captured_at,
                at or after the deciding entry's occurred_at, and not after the current clock.
            notes: Optional note; may be an empty string and is never null.

        Returns:
            Dict with entry (entry_id and all disposition fields) and work_item (lead_id,
            local_status, current_disposition_entry_id) after the recomputation.
        """
        try:
            with self._transaction() as state:
                lead_key = _require_text(lead_id, "lead_id")
                kind = _require_text(disposition, "disposition")
                if kind not in DISPOSITION_KINDS:
                    raise _Refusal(
                        "invalid_disposition",
                        f"disposition must be one of {list(DISPOSITION_KINDS)}; got {kind!r}.",
                        "disposition",
                    )
                note = _require_optional_text(notes, "notes")
                lead = state.leads.get(lead_key)
                if lead is None:
                    raise _Refusal(
                        "lead_not_found",
                        f"No received lead record exists for lead_id {lead_key}; import it first with import_lead_record.",
                        "lead_id",
                    )
                item = state.work_items.get(lead_key)
                if item is None:
                    raise _Refusal("lead_not_routed", f"Lead {lead_key} has no follow-up work item.", "lead_id")
                if _current_assignment(state, lead_key) is None:
                    raise _Refusal(
                        "lead_not_routed",
                        f"Lead {lead_key} has no current routing assignment; call route_lead first.",
                        "lead_id",
                    )

                current_status = item.local_status
                if current_status in ("CONVERTED", "DISQUALIFIED"):
                    raise _Refusal(
                        "terminal_disposition",
                        f"Lead {lead_key} is {current_status}; void the active terminal entry before recording "
                        "another disposition.",
                        "lead_id",
                    )
                allowed = ALLOWED_TRANSITIONS[current_status]
                if kind not in allowed:
                    raise _Refusal(
                        "invalid_transition",
                        f"Disposition {kind} is not allowed from local status {current_status} for lead {lead_key}; "
                        f"accepted values are {list(allowed)}.",
                        "disposition",
                    )

                occurred_value = _require_text(occurred_at, "occurred_at")
                occurred_instant = _parse_instant(occurred_value, "occurred_at")
                now = _parse_instant(state.current_time, "current_time")
                if occurred_instant > now:
                    raise _Refusal(
                        "invalid_occurred_at",
                        f"occurred_at {occurred_value} is after the current clock {state.current_time}.",
                        "occurred_at",
                    )
                captured_instant = _parse_instant(lead.captured_at, "captured_at")
                if occurred_instant < captured_instant:
                    raise _Refusal(
                        "invalid_occurred_at",
                        f"occurred_at {occurred_value} is before captured_at {lead.captured_at} for lead {lead_key}.",
                        "occurred_at",
                    )
                if current_status != "NEW" and item.current_disposition_entry_id:
                    deciding = state.dispositions[item.current_disposition_entry_id]
                    if occurred_instant < _parse_instant(deciding.occurred_at, "occurred_at"):
                        raise _Refusal(
                            "invalid_occurred_at",
                            f"occurred_at {occurred_value} is before the deciding entry "
                            f"{deciding.entry_id} at {deciding.occurred_at}.",
                            "occurred_at",
                        )

                entry_id, sequence = _next_id("DE", state.disposition_seq, state.dispositions)
                state.disposition_seq = sequence
                entry = DispositionEntry(
                    entry_id=entry_id,
                    lead_id=lead_key,
                    disposition=kind,
                    occurred_at=occurred_value,
                    recorded_at=state.current_time,
                    recorded_by=OPERATOR,
                    notes=note,
                    voided_at=None,
                    voided_by=None,
                    void_reason=None,
                )
                state.dispositions[entry_id] = entry
                _recompute_work_item(state, lead_key)
                return {
                    "entry": self._disposition_payload(entry),
                    "work_item": self._work_item_payload(state.work_items[lead_key]),
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def void_disposition(self, lead_id: str, entry_id: str, void_reason: str) -> dict:
        """Void an active disposition entry with a required reason and recompute the local status.

        The entry is retained with voided_at, voided_by and void_reason set; the lead's current
        status is recomputed from the remaining active entries. Exported report versions and their
        frozen evidence are unchanged, and entries are never moved between leads.

        Args:
            lead_id: Imported lead that owns the entry.
            entry_id: Active disposition entry id such as DE-000002.
            void_reason: Required non-empty reason for voiding.

        Returns:
            Dict with entry (including voided_at, voided_by, void_reason) and work_item
            (lead_id, local_status, current_disposition_entry_id) after the recomputation.
        """
        try:
            with self._transaction() as state:
                lead_key = _require_text(lead_id, "lead_id")
                key = _require_text(entry_id, "entry_id")
                reason = _require_text(void_reason, "void_reason")
                if lead_key not in state.leads:
                    raise _Refusal(
                        "lead_not_found",
                        f"No received lead record exists for lead_id {lead_key}; import it first with import_lead_record.",
                        "lead_id",
                    )
                entry = state.dispositions.get(key)
                if entry is None or entry.lead_id != lead_key:
                    owned = sorted(row.entry_id for row in state.dispositions.values() if row.lead_id == lead_key)
                    raise _Refusal(
                        "disposition_not_found",
                        f"No disposition entry {key!r} belongs to lead {lead_key}; its entry ids are {owned}.",
                        "entry_id",
                    )
                if entry.voided_at is not None:
                    raise _Refusal(
                        "entry_already_voided",
                        f"Disposition entry {key} was already voided at {entry.voided_at}.",
                        "entry_id",
                    )
                entry.voided_at = state.current_time
                entry.voided_by = OPERATOR
                entry.void_reason = reason
                _recompute_work_item(state, lead_key)
                return {
                    "entry": self._disposition_payload(entry),
                    "work_item": self._work_item_payload(state.work_items[lead_key]),
                }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def prepare_outcome_report_draft(
        self,
        outcome_report_id: str,
        media_order_id: str,
        media_order_version: int,
        period_start: Annotated[str, Field(json_schema_extra={"format": "date"})],
        period_end: Annotated[str, Field(json_schema_extra={"format": "date"})],
    ) -> dict:
        """Prepare an unsent point-in-time outcome-report snapshot with frozen counts and evidence.

        Counts are computed from imported leads and active dispositions; caller-supplied counts are
        never accepted. The period must be complete (current clock at or after 00:00
        America/New_York on the day after period_end) and only one ACTIVE draft per
        outcome_report_id may exist. Nothing reaches the agency until export.

        Args:
            outcome_report_id: Stable report-series business ID chosen by the operator; reused for corrections.
            media_order_id: Media-order scope to include.
            media_order_version: Positive media-order version to include.
            period_start: Inclusive start date YYYY-MM-DD in America/New_York.
            period_end: Inclusive end date YYYY-MM-DD in America/New_York.

        Returns:
            Dict with draft: draft_id, computed outcome_report_version and predecessor_version,
            scope, period, generated_at, the five counts, included evidence ids and status ACTIVE.
        """
        try:
            with self._transaction() as state:
                report_id = _require_text(outcome_report_id, "outcome_report_id")
                media_key = _require_text(media_order_id, "media_order_id")
                media_version = _require_positive_int(media_order_version, "media_order_version")
                start = _parse_date(period_start, "period_start")
                end = _parse_date(period_end, "period_end")
                if start > end:
                    raise _Refusal(
                        "invalid_period",
                        f"period_start {period_start} is after period_end {period_end}.",
                        "period_start",
                    )
                now = _parse_instant(state.current_time, "current_time")
                close = self._close_of_period(end)
                if now < close:
                    following = (end + timedelta(days=1)).isoformat()
                    raise _Refusal(
                        "period_incomplete",
                        f"period_end {period_end} is not complete at {state.current_time}; a snapshot can be "
                        f"prepared on or after 00:00 America/New_York on {following}.",
                        "period_end",
                    )
                for draft in state.drafts.values():
                    if draft.outcome_report_id == report_id and draft.status == "ACTIVE":
                        raise _Refusal(
                            "draft_already_active",
                            f"An ACTIVE draft {draft.draft_id} already exists for outcome_report_id {report_id}; "
                            "preview and export it or discard it first.",
                            "outcome_report_id",
                        )
                highest = _highest_version(state, report_id)
                version = highest + 1
                predecessor = highest if highest else None
                counts = _snapshot(state, media_key, media_version, period_start, period_end, state.current_time)
                draft_id, sequence = _next_id("OD", state.draft_seq, state.drafts)
                state.draft_seq = sequence
                draft = OutcomeReportDraft(
                    draft_id=draft_id,
                    outcome_report_id=report_id,
                    outcome_report_version=version,
                    predecessor_version=predecessor,
                    campaign_id=CAMPAIGN_ID,
                    media_order_id=media_key,
                    media_order_version=media_version,
                    period_start=period_start,
                    period_end=period_end,
                    generated_at=state.current_time,
                    leads_received=counts["leads_received"],
                    leads_contacted=counts["leads_contacted"],
                    qualified=counts["qualified"],
                    disqualified=counts["disqualified"],
                    converted=counts["converted"],
                    included_lead_ids=counts["included_lead_ids"],
                    included_disposition_entry_ids=counts["included_disposition_entry_ids"],
                    status="ACTIVE",
                    discarded_at=None,
                )
                state.drafts[draft_id] = draft
                return {"draft": self._draft_payload(draft)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def preview_outcome_report_draft(self, draft_id: str) -> dict:
        """Read one prepared outcome-report draft exactly as frozen, with its current status.

        Read-only by draft_id; counts and evidence ids are never recomputed from live leads or
        dispositions, so the preview matches what an export would send.

        Args:
            draft_id: Draft identifier returned by prepare_outcome_report_draft.

        Returns:
            Dict with draft: all frozen scope, period, counts, generated_at, evidence ids, status
            (ACTIVE, EXPORTED or DISCARDED) and discarded_at.
        """
        try:
            key = _require_text(draft_id, "draft_id")
            draft = self.config.drafts.get(key)
            if draft is None:
                raise _Refusal(
                    "draft_not_found",
                    f"No outcome-report draft exists for draft_id {key}; prepare one with prepare_outcome_report_draft.",
                    "draft_id",
                )
            return {"draft": self._draft_payload(draft)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def discard_outcome_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent outcome-report draft with no peer trace.

        Requires an ACTIVE draft; it is marked DISCARDED at the current clock and the
        outcome_report_id is not consumed, so a fresh draft starts again from the same next
        version. No outcome-report version is created or altered.

        Args:
            draft_id: Active draft to discard.

        Returns:
            Dict with draft_id, status DISCARDED and discarded_at.
        """
        try:
            with self._transaction() as state:
                key = _require_text(draft_id, "draft_id")
                draft = state.drafts.get(key)
                if draft is None:
                    raise _Refusal(
                        "draft_not_found",
                        f"No outcome-report draft exists for draft_id {key}; prepare one with prepare_outcome_report_draft.",
                        "draft_id",
                    )
                if draft.status != "ACTIVE":
                    raise _Refusal(
                        "draft_not_active",
                        f"Draft {key} is {draft.status}; only an ACTIVE draft can be discarded.",
                        "draft_id",
                    )
                draft.status = "DISCARDED"
                draft.discarded_at = state.current_time
                return {"draft_id": key, "status": draft.status, "discarded_at": draft.discarded_at}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def export_lead_outcome_report(self, draft_id: str) -> dict:
        """Export an ACTIVE draft as the next immutable lead-outcome report wire version.

        The success response is exactly the fifteen wire fields for Lantern Studio. The new version
        carries status CURRENT, becomes the current version for its outcome_report_id, and earlier
        versions stay byte-for-byte as sent. Missing, discarded, exported or stale drafts are refused.

        Args:
            draft_id: Active draft to freeze and export.

        Returns:
            The wire payload: outcome_report_id, outcome_report_version, predecessor_version,
            campaign_id, media_order_id, media_order_version, period_start, period_end,
            leads_received, leads_contacted, qualified, disqualified, converted, status and
            generated_at.
        """
        try:
            with self._transaction() as state:
                key = _require_text(draft_id, "draft_id")
                draft = state.drafts.get(key)
                if draft is None:
                    raise _Refusal(
                        "draft_not_found",
                        f"No outcome-report draft exists for draft_id {key}; prepare one with prepare_outcome_report_draft.",
                        "draft_id",
                    )
                if draft.status != "ACTIVE":
                    raise _Refusal(
                        "draft_not_active",
                        f"Draft {key} is {draft.status}; only an ACTIVE draft can be exported.",
                        "draft_id",
                    )
                highest = _highest_version(state, draft.outcome_report_id)
                if draft.outcome_report_version != highest + 1 or draft.predecessor_version != (highest or None):
                    raise _Refusal(
                        "stale_draft",
                        f"Draft {key} targets version {draft.outcome_report_version} but the next version for "
                        f"{draft.outcome_report_id} is {highest + 1}; prepare a fresh draft.",
                        "draft_id",
                    )
                report = OutcomeReportVersion(
                    outcome_report_id=draft.outcome_report_id,
                    outcome_report_version=draft.outcome_report_version,
                    predecessor_version=draft.predecessor_version,
                    campaign_id=draft.campaign_id,
                    media_order_id=draft.media_order_id,
                    media_order_version=draft.media_order_version,
                    period_start=draft.period_start,
                    period_end=draft.period_end,
                    leads_received=draft.leads_received,
                    leads_contacted=draft.leads_contacted,
                    qualified=draft.qualified,
                    disqualified=draft.disqualified,
                    converted=draft.converted,
                    status="CURRENT",
                    generated_at=draft.generated_at,
                    sent_at=state.current_time,
                    is_current=True,
                    included_lead_ids=list(draft.included_lead_ids),
                    included_disposition_entry_ids=list(draft.included_disposition_entry_ids),
                )
                state.outcome_reports[f"{report.outcome_report_id}#{report.outcome_report_version}"] = report
                draft.status = "EXPORTED"
                _update_currentness(state)
                return self._wire_report(report)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_outcome_reports(
        self,
        outcome_report_id: Optional[str] = None,
        outcome_report_version: Optional[int] = None,
        media_order_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read exported outcome-report versions with wire values, sent_at, currentness and evidence.

        Read-only. Every version stays readable after a correction; is_current is true only for the
        highest version of its outcome_report_id.

        Args:
            outcome_report_id: Exact report-series ID filter.
            outcome_report_version: Exact positive version filter; other values are refused.
            media_order_id: Exact media-order ID filter.
            current_only: When true, keep only the highest version per outcome_report_id.
            limit: Page size from 1 to 200; default 50.
            offset: Zero-based result offset; default 0.

        Returns:
            Dict with outcome_reports (fifteen wire fields plus sent_at, is_current,
            included_lead_ids, included_disposition_entry_ids), total, limit and offset; ordered by
            outcome_report_id ascending then version descending.
        """
        try:
            page_size = _require_page_int(limit, "limit", 1, 200)
            start_index = _require_page_int(offset, "offset", 0, None)
            if not isinstance(current_only, bool):
                raise _Refusal("invalid_field", "current_only must be a boolean.", "current_only")
            if outcome_report_version is not None:
                version_filter = _require_positive_int(outcome_report_version, "outcome_report_version")
            else:
                version_filter = None

            matched: List[OutcomeReportVersion] = []
            for row in self.config.outcome_reports.values():
                if outcome_report_id is not None and row.outcome_report_id != outcome_report_id:
                    continue
                if version_filter is not None and row.outcome_report_version != version_filter:
                    continue
                if media_order_id is not None and row.media_order_id != media_order_id:
                    continue
                if current_only and not _is_current(self.config, row):
                    continue
                matched.append(row)
            matched.sort(key=lambda row: row.outcome_report_version, reverse=True)
            matched.sort(key=lambda row: row.outcome_report_id)
            page = matched[start_index: start_index + page_size]
            items = []
            for row in page:
                payload = self._wire_report(row)
                payload.update(
                    {
                        "sent_at": row.sent_at,
                        "is_current": _is_current(self.config, row),
                        "included_lead_ids": list(row.included_lead_ids),
                        "included_disposition_entry_ids": list(row.included_disposition_entry_ids),
                    }
                )
                items.append(payload)
            return {
                "outcome_reports": items,
                "total": len(matched),
                "limit": page_size,
                "offset": start_index,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_sales_queues(self) -> dict:
        """Read the local sales queues and active routing rules used for lead assignment.

        Read-only and parameterless; use the queue ids for route_lead and discover which rule
        automatic routing applies first.

        Returns:
            Dict with queues (queue_id, name) and routing_rules (rule_id, priority, match fields,
            target_queue_id) in ascending priority order.
        """
        queues = sorted(self.config.sales_queues.values(), key=lambda row: row.queue_id)
        rules = [rule for rule in self.config.routing_rules.values() if rule.is_active]
        rules.sort(key=lambda rule: (rule.priority, rule.rule_id))
        return {
            "queues": [{"queue_id": row.queue_id, "name": row.name} for row in queues],
            "routing_rules": [
                {
                    "rule_id": rule.rule_id,
                    "priority": rule.priority,
                    "match_segment_id": rule.match_segment_id,
                    "match_region": rule.match_region,
                    "target_queue_id": rule.target_queue_id,
                    "is_active": rule.is_active,
                }
                for rule in rules
            ],
        }


DATABASE_SCHEMA = [
    ReceivedLeadRecord,
    LeadWorkItem,
    RoutingAssignment,
    DispositionEntry,
    OutcomeReportDraft,
    OutcomeReportVersion,
    SalesQueue,
    RoutingRule,
    CobaltCRMConfig,
]

TOOL_CLASS = CobaltCRM
