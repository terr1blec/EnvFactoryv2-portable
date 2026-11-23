"""CampaignDesk: The Wickham Theater marketing coordinator's email campaign desk."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY_TZ = ZoneInfo("America/New_York")
SEASON_START = date(2026, 7, 24)
SEASON_END = date(2026, 11, 15)
DEFAULT_NOW = datetime.fromisoformat("2026-07-20T14:00:00+00:00")

CAMPAIGN_STATUSES = ("draft", "scheduled", "sent", "cancelled")
CHANNEL_CODES = ("EMAIL",)
OBJECTIVES = ("OPENING_NIGHT_FILL", "PREVIEW_FILL", "GENERAL_AWARENESS")
SEND_OUTCOMES = (
    "SENT",
    "SUPPRESSED_OPT_OUT",
    "SUPPRESSED_DO_NOT_CONTACT",
    "SUPPRESSED_NO_CONSENT",
    "SUPPRESSED_MISSING_DESTINATION",
    "BOUNCED",
)
OUTCOME_REASON_CODES = {
    "SENT": [],
    "SUPPRESSED_OPT_OUT": ["PATRON_OPT_OUT"],
    "SUPPRESSED_DO_NOT_CONTACT": ["STAFF_DO_NOT_CONTACT", "LEGAL_HOLD"],
    "SUPPRESSED_NO_CONSENT": ["CONSENT_DECLINED", "CONSENT_ABSENT"],
    "SUPPRESSED_MISSING_DESTINATION": ["NO_DESTINATION"],
    "BOUNCED": ["HARD_BOUNCE", "ADDRESS_REJECTED", "MAILBOX_FULL"],
}
SUPPRESSION_REASON_CODES = (
    "PATRON_OPT_OUT",
    "STAFF_DO_NOT_CONTACT",
    "LEGAL_HOLD",
    "CONSENT_DECLINED",
    "CONSENT_ABSENT",
    "NO_DESTINATION",
)
BOUNCE_REASON_CODES = ("HARD_BOUNCE", "ADDRESS_REJECTED", "MAILBOX_FULL")
RESTRICTION_TYPES = ("PATRON_OPT_OUT", "STAFF_DO_NOT_CONTACT", "LEGAL_HOLD")
ORDER_STATES = ("open", "paid", "exchanged", "refunded", "void")
ON_SALE_STATES = ("ON_SALE", "OFF_SALE", "CANCELLED")
EVENT_STATUSES = ("SCHEDULED", "MOVED", "CANCELLED")
SPACE_CODES = ("MAINSTAGE", "STUDIO")
CONSENT_STATUSES = ("GRANTED", "DECLINED", "NONE")
EVENT_ACTIONS = (
    "DRAFT_CREATED",
    "DRAFT_UPDATED",
    "SNAPSHOT_RECORDED",
    "SCHEDULED",
    "REVISED",
    "CANCELLED",
    "SENT",
    "RESULT_CORRECTED",
    "RECONCILED",
)
TERMINAL_ORDER_STATES = ("exchanged", "refunded", "void")

RecipientRow = Dict[str, Union[str, bool, None, List[str]]]
OrderRowInput = Dict[str, Union[str, int, float]]
EventDetail = Dict[str, Union[str, int, float, bool, None, List[str]]]


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": code, "message": message, "field": field}


def parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def local_dt(value: datetime) -> datetime:
    return value.astimezone(NY_TZ)


def money(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    if amount < 0:
        return None
    if amount.as_tuple().exponent < -2:
        return None
    return amount


def _dec(value: object) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal("0")


class SupersededSchedule(BaseModel):
    superseded_at: str = Field(description="Instant the prior schedule stopped applying.")
    reason: str = Field(description="Stated reason for the revision.")
    previous_send_window_start: Optional[str] = None
    previous_send_window_end: Optional[str] = None
    previous_performance_reference: Optional[str] = None
    previous_subject_line: Optional[str] = None


class Campaign(BaseModel):
    campaign_reference: str = Field(description="Desk identifier CMP-####.")
    label: str
    objective: Literal["OPENING_NIGHT_FILL", "PREVIEW_FILL", "GENERAL_AWARENESS"]
    channel_codes: List[Literal["EMAIL"]]
    subject_line: str
    from_name: str
    reply_to: str
    status: Literal["draft", "scheduled", "sent", "cancelled"] = "draft"
    performance_reference: Optional[str] = None
    campaign_source_code: Optional[str] = None
    source_code_issued_at: Optional[str] = None
    send_window_start: Optional[str] = None
    send_window_end: Optional[str] = None
    scheduled_snapshot_version: Optional[int] = None
    superseded_schedules: List[SupersededSchedule] = Field(default_factory=list)
    cancelled_at: Optional[str] = None
    cancel_reason: Optional[str] = None
    record_version: int = 1
    created_at: str
    updated_at: str


class ListingReference(BaseModel):
    listing_reference: str
    performance_reference: str
    public_title: str
    production_title: str
    space_code: Literal["MAINSTAGE", "STUDIO"]
    local_date: str
    local_time: str
    time_zone: Literal["America/New_York"] = "America/New_York"
    on_sale_state: Literal["ON_SALE", "OFF_SALE", "CANCELLED"]
    event_status: Literal["SCHEDULED", "MOVED", "CANCELLED"]
    listing_version: int
    read_at: str
    is_current: bool = True
    superseded_at: Optional[str] = None
    superseded_by_listing_reference: Optional[str] = None


class SnapshotCriteria(BaseModel):
    standing_in: List[str] = Field(default_factory=list)
    tier_codes_in: List[str] = Field(default_factory=list)


class SnapshotRecipient(BaseModel):
    household_reference: str
    display_name: str = ""
    channel_code: Literal["EMAIL"] = "EMAIL"
    destination: Optional[str] = None
    destination_present: bool = False
    consent_version_id: str
    consent_status: Literal["GRANTED", "DECLINED", "NONE"] = "NONE"
    subscription_version_id: str = ""
    tier_code: str = ""
    standing: str = ""
    restriction_ids: List[str] = Field(default_factory=list)
    restriction_types: List[
        Literal["PATRON_OPT_OUT", "STAFF_DO_NOT_CONTACT", "LEGAL_HOLD"]
    ] = Field(default_factory=list)
    contactable: bool = False
    suppression_reasons: List[
        Literal[
            "PATRON_OPT_OUT",
            "STAFF_DO_NOT_CONTACT",
            "LEGAL_HOLD",
            "CONSENT_DECLINED",
            "CONSENT_ABSENT",
            "NO_DESTINATION",
        ]
    ] = Field(default_factory=list)


class AudienceSnapshot(BaseModel):
    snapshot_reference: str
    version: int
    campaign_reference: str
    read_at: str
    purpose: Literal["MARKETING"]
    channel_codes: List[Literal["EMAIL"]]
    criteria: SnapshotCriteria = Field(default_factory=SnapshotCriteria)
    household_count: int = 0
    contactable_count: int = 0
    suppressed_count: int = 0
    supersedes_version: Optional[int] = None
    correction_reason: Optional[str] = None
    created_at: str
    recipients: List[SnapshotRecipient] = Field(default_factory=list)


class OutcomeCounts(BaseModel):
    SENT: int = 0
    SUPPRESSED_OPT_OUT: int = 0
    SUPPRESSED_DO_NOT_CONTACT: int = 0
    SUPPRESSED_NO_CONSENT: int = 0
    SUPPRESSED_MISSING_DESTINATION: int = 0
    BOUNCED: int = 0


class SendRun(BaseModel):
    send_reference: str
    campaign_reference: str
    campaign_source_code: str
    bound_snapshot_reference: str
    bound_snapshot_version: int
    window_start: str
    window_end: str
    started_at: str
    total_recipients: int = 0
    counts: OutcomeCounts = Field(default_factory=OutcomeCounts)
    sent_count: int = 0
    suppressed_count: int = 0
    bounced_count: int = 0
    correction_count: int = 0


class SendResult(BaseModel):
    result_reference: str
    send_reference: str
    campaign_reference: str
    household_reference: str
    channel_code: Literal["EMAIL"] = "EMAIL"
    destination: Optional[str] = None
    outcome: Literal[
        "SENT",
        "SUPPRESSED_OPT_OUT",
        "SUPPRESSED_DO_NOT_CONTACT",
        "SUPPRESSED_NO_CONSENT",
        "SUPPRESSED_MISSING_DESTINATION",
        "BOUNCED",
    ]
    reason_code: Optional[
        Literal[
            "PATRON_OPT_OUT",
            "STAFF_DO_NOT_CONTACT",
            "LEGAL_HOLD",
            "CONSENT_DECLINED",
            "CONSENT_ABSENT",
            "NO_DESTINATION",
            "HARD_BOUNCE",
            "ADDRESS_REJECTED",
            "MAILBOX_FULL",
        ]
    ] = None
    responsible_restriction_ids: List[str] = Field(default_factory=list)
    consent_version_id: Optional[str] = None
    evidence_reference: Optional[str] = None
    recorded_at: str
    is_current: bool = True
    supersedes_result_reference: Optional[str] = None
    correction_reason: Optional[str] = None


class OrderRow(BaseModel):
    order_reference: str
    performance_reference: str
    total_usd: float
    order_state: Literal["open", "paid", "exchanged", "refunded", "void"]
    placed_at: str


class CampaignReconciliation(BaseModel):
    reconciliation_reference: str
    version: int
    campaign_reference: str
    campaign_source_code: str
    read_at: str
    order_rows: List[OrderRow] = Field(default_factory=list)
    attributed_order_count: int = 0
    gross_attributed_usd: float = 0.0
    refunded_order_count: int = 0
    refunded_usd: float = 0.0
    exchanged_order_count: int = 0
    open_order_count: int = 0
    supersedes_version: Optional[int] = None
    correction_reason: Optional[str] = None
    created_at: str


class CampaignEvent(BaseModel):
    event_reference: str
    campaign_reference: str
    action: Literal[
        "DRAFT_CREATED",
        "DRAFT_UPDATED",
        "SNAPSHOT_RECORDED",
        "SCHEDULED",
        "REVISED",
        "CANCELLED",
        "SENT",
        "RESULT_CORRECTED",
        "RECONCILED",
    ]
    detail: EventDetail = Field(default_factory=dict)
    from_status: Optional[str] = None
    to_status: Optional[str] = None
    at: str


def _opening_campaigns() -> Dict[str, Campaign]:
    record = Campaign(
        campaign_reference="CMP-1001",
        label="August Mainstage opening - patron households",
        objective="OPENING_NIGHT_FILL",
        channel_codes=["EMAIL"],
        subject_line="Opening night: August 8",
        from_name="The Wickham Theater",
        reply_to="boxoffice@wickham.example",
        status="draft",
        record_version=1,
        created_at="2026-07-20T13:52:00+00:00",
        updated_at="2026-07-20T13:52:00+00:00",
    )
    return {record.campaign_reference: record}


def _opening_listing_references() -> Dict[str, ListingReference]:
    opening = ListingReference(
        listing_reference="LST-3001",
        performance_reference="PERF-2026-0808-MAIN-1930",
        public_title="Opening Night",
        production_title="The Wickham Summer Mainstage",
        space_code="MAINSTAGE",
        local_date="2026-08-08",
        local_time="19:30",
        on_sale_state="ON_SALE",
        event_status="SCHEDULED",
        listing_version=1,
        read_at="2026-07-20T13:45:00+00:00",
    )
    preview = ListingReference(
        listing_reference="LST-3002",
        performance_reference="PERF-2026-0807-MAIN-1930",
        public_title="Preview Performance",
        production_title="The Wickham Summer Mainstage",
        space_code="MAINSTAGE",
        local_date="2026-08-07",
        local_time="19:30",
        on_sale_state="ON_SALE",
        event_status="SCHEDULED",
        listing_version=1,
        read_at="2026-07-20T13:40:00+00:00",
    )
    return {opening.listing_reference: opening, preview.listing_reference: preview}


def _opening_events() -> Dict[str, CampaignEvent]:
    event = CampaignEvent(
        event_reference="EVT-8001",
        campaign_reference="CMP-1001",
        action="DRAFT_CREATED",
        detail={"label": "August Mainstage opening - patron households"},
        from_status=None,
        to_status="draft",
        at="2026-07-20T13:52:00+00:00",
    )
    return {event.event_reference: event}


class CampaignDeskState(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant, stamped by the runtime.",
    )
    campaign_seq: int = 1000
    listing_seq: int = 3000
    snapshot_seq: int = 7000
    send_seq: int = 5000
    result_seq: int = 90000
    reconciliation_seq: int = 6100
    event_seq: int = 8001
    source_code_seq: int = 4820
    campaigns: Dict[str, Campaign] = Field(default_factory=_opening_campaigns)
    listing_references: Dict[str, ListingReference] = Field(
        default_factory=_opening_listing_references
    )
    audience_snapshots: Dict[str, AudienceSnapshot] = Field(default_factory=dict)
    send_runs: Dict[str, SendRun] = Field(default_factory=dict)
    send_results: Dict[str, SendResult] = Field(default_factory=dict)
    reconciliations: Dict[str, CampaignReconciliation] = Field(default_factory=dict)
    campaign_events: Dict[str, CampaignEvent] = Field(default_factory=_opening_events)


AUTHORING_POLICY = {
    "seed": [
        "/campaigns",
        "/listing_references",
        "/audience_snapshots",
        "/send_runs",
        "/send_results",
        "/reconciliations",
        "/campaign_events",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/campaigns/*/campaign_reference",
        "/campaigns/*/campaign_source_code",
        "/campaigns/*/source_code_issued_at",
        "/campaigns/*/created_at",
        "/listing_references/*/listing_reference",
        "/send_runs/*/send_reference",
        "/send_results/*/result_reference",
        "/reconciliations/*/reconciliation_reference",
        "/campaign_events/*/event_reference",
    ],
    "collections": {
        "/campaigns": {"key": "campaign_reference", "counter": "/campaign_seq"},
        "/listing_references": {"key": "listing_reference", "counter": "/listing_seq"},
        "/send_runs": {"key": "send_reference", "counter": "/send_seq"},
        "/send_results": {"key": "result_reference", "counter": "/result_seq"},
        "/campaign_events": {"key": "event_reference", "counter": "/event_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of the CampaignDesk state."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")
    before = before or {}
    after = after or {}
    old_campaigns = before.get("campaigns") or {}
    campaigns = after.get("campaigns") or {}
    listings = after.get("listing_references") or {}
    snapshots = after.get("audience_snapshots") or {}
    send_runs = after.get("send_runs") or {}
    send_results = after.get("send_results") or {}
    reconciliations = after.get("reconciliations") or {}

    for ref, camp in campaigns.items():
        if camp.get("campaign_reference") != ref:
            raise ValueError(
                f"campaigns[{ref}].campaign_reference must equal the key {ref!r}, "
                f"got {camp.get('campaign_reference')!r}"
            )
        status = camp.get("status")
        if status not in CAMPAIGN_STATUSES:
            raise ValueError(
                f"campaigns[{ref}].status {status!r} is not one of {list(CAMPAIGN_STATUSES)}"
            )
        previous = old_campaigns.get(ref)
        if previous is not None:
            if previous.get("created_at") != camp.get("created_at"):
                raise ValueError(
                    f"campaigns[{ref}].created_at is immutable; keep "
                    f"{previous.get('created_at')!r}"
                )
            issued = previous.get("campaign_source_code")
            if issued and camp.get("campaign_source_code") != issued:
                raise ValueError(
                    f"campaigns[{ref}].campaign_source_code is issued once by "
                    f"schedule_campaign; keep {issued!r}"
                )
        if status == "draft" and camp.get("campaign_source_code"):
            raise ValueError(
                f"campaigns[{ref}].campaign_source_code must be null while the campaign is a draft"
            )
        runs = [r for r in send_runs.values() if r.get("campaign_reference") == ref]
        if status == "sent" and len(runs) != 1:
            raise ValueError(
                f"campaigns[{ref}] has status sent so exactly one send run must exist, "
                f"found {len(runs)}"
            )
        if status in ("draft", "scheduled", "cancelled") and runs:
            raise ValueError(
                f"campaigns[{ref}] has status {status} but a send run exists; only a sent "
                f"campaign may carry a send run"
            )

    current_by_performance: Dict[str, str] = {}
    for key, listing in listings.items():
        if listing.get("listing_reference") != key:
            raise ValueError(
                f"listing_references[{key}].listing_reference must equal the key {key!r}"
            )
        perf = listing.get("performance_reference")
        if listing.get("is_current"):
            if perf in current_by_performance:
                raise ValueError(
                    f"listing_references[{key}] and "
                    f"[{current_by_performance[perf]}] are both current for {perf}; "
                    f"exactly one current read per performance reference is allowed"
                )
            current_by_performance[perf] = key

    for key, snapshot in snapshots.items():
        previous = (before.get("audience_snapshots") or {}).get(key)
        if previous is not None and previous != snapshot:
            raise ValueError(
                f"audience_snapshots[{key}] is an immutable recorded read; record a "
                f"superseding version instead of editing it"
            )
        rows = snapshot.get("recipients") or []
        if int(snapshot.get("household_count", 0)) != len(rows):
            raise ValueError(
                f"audience_snapshots[{key}].household_count must equal its {len(rows)} "
                f"recipient rows"
            )
        contactable = sum(1 for row in rows if row.get("contactable"))
        if int(snapshot.get("contactable_count", 0)) != contactable:
            raise ValueError(
                f"audience_snapshots[{key}].contactable_count must equal {contactable}"
            )
        if int(snapshot.get("suppressed_count", 0)) != len(rows) - contactable:
            raise ValueError(
                f"audience_snapshots[{key}].suppressed_count must equal "
                f"{len(rows) - contactable}"
            )
        if snapshot.get("campaign_reference") not in campaigns:
            raise ValueError(
                f"audience_snapshots[{key}].campaign_reference "
                f"{snapshot.get('campaign_reference')!r} does not name a campaign"
            )

    for key, run in send_runs.items():
        if run.get("send_reference") != key:
            raise ValueError(f"send_runs[{key}].send_reference must equal the key {key!r}")
        previous = (before.get("send_runs") or {}).get(key)
        if previous is not None and previous != run:
            raise ValueError(
                f"send_runs[{key}] is an immutable send header; correct results with "
                f"record_send_result instead of editing it"
            )
        rows = [r for r in send_results.values() if r.get("send_reference") == key]
        live = [r for r in rows if r.get("is_current")]
        if int(run.get("total_recipients", 0)) != len(live):
            raise ValueError(
                f"send_runs[{key}].total_recipients must equal its {len(live)} current result "
                f"rows"
            )

    for key, result in send_results.items():
        if result.get("result_reference") != key:
            raise ValueError(
                f"send_results[{key}].result_reference must equal the key {key!r}"
            )
        previous = (before.get("send_results") or {}).get(key)
        if previous is not None and previous != result:
            raise ValueError(
                f"send_results[{key}] is an immutable recorded result; supersede it with "
                f"record_send_result instead of editing it"
            )

    for key, record in reconciliations.items():
        reference = record.get("reconciliation_reference")
        if not isinstance(reference, str) or not key.startswith(reference):
            raise ValueError(
                f"reconciliations[{key}].reconciliation_reference {reference!r} must be the "
                f"chain reference stored under this key"
            )
        previous = (before.get("reconciliations") or {}).get(key)
        if previous is not None and previous != record:
            raise ValueError(
                f"reconciliations[{key}] is an immutable stored read; record a superseding "
                f"version instead of editing it"
            )
        rows = record.get("order_rows") or []
        seen: List[str] = []
        total = Decimal("0")
        refunded = Decimal("0")
        for row in rows:
            order_reference = row.get("order_reference")
            if order_reference in seen:
                raise ValueError(
                    f"reconciliations[{key}].order_rows repeats order_reference "
                    f"{order_reference!r}"
                )
            seen.append(order_reference)
            total += _dec(row.get("total_usd", 0))
            if row.get("order_state") == "refunded":
                refunded += _dec(row.get("total_usd", 0))
        if int(record.get("attributed_order_count", 0)) != len(rows):
            raise ValueError(
                f"reconciliations[{key}].attributed_order_count must equal {len(rows)}"
            )
        if _dec(record.get("gross_attributed_usd", 0)) != total:
            raise ValueError(
                f"reconciliations[{key}].gross_attributed_usd must equal the sum of its "
                f"order totals {total}"
            )
        if _dec(record.get("refunded_usd", 0)) != refunded:
            raise ValueError(
                f"reconciliations[{key}].refunded_usd must equal the sum of its refunded "
                f"order totals {refunded}"
            )
        campaign = campaigns.get(record.get("campaign_reference"))
        if campaign is None or campaign.get("status") != "sent":
            raise ValueError(
                f"reconciliations[{key}].campaign_reference must name a sent campaign; "
                f"an unsent campaign carries no attributed sales"
            )


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance: set current_time forward and return the state."""
    parsed = parse_instant(new_time)
    if parsed is None:
        raise ValueError(f"new_time {new_time!r} is not an ISO-8601 instant with an offset")
    current = parse_instant(state.get("current_time") or "")
    if current is not None and parsed < current:
        raise ValueError(
            f"current_time cannot move backwards from {state.get('current_time')!r} to {new_time!r}"
        )
    state["current_time"] = new_time
    return state


class CampaignDesk:
    """Marketing coordinator's campaign desk for The Wickham Theater."""

    def __init__(self, config: dict):
        self.config = CampaignDeskState(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return parse_instant(self.config.current_time) or DEFAULT_NOW

    def _alloc(self, counter: str, prefix: str, width: int, taken) -> str:
        number = getattr(self.config, counter) + 1
        candidate = f"{prefix}{number:0{width}d}"
        while candidate in taken:
            number += 1
            candidate = f"{prefix}{number:0{width}d}"
        setattr(self.config, counter, number)
        return candidate

    def _page(self, limit: int, offset: int, maximum: int):
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _refuse("invalid_limit", f"limit must be an integer from 1 to {maximum}", "limit")
        if limit < 1 or limit > maximum:
            return _refuse(
                "invalid_limit", f"limit must be from 1 to {maximum}, got {limit}", "limit"
            )
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _refuse("invalid_offset", "offset must be a non-negative integer", "offset")
        return (limit, offset)

    def _append_event(
        self,
        campaign_reference: str,
        action: str,
        detail: EventDetail,
        from_status: Optional[str],
        to_status: Optional[str],
    ) -> CampaignEvent:
        reference = self._alloc(
            "event_seq", "EVT-", 4, self.config.campaign_events
        )
        event = CampaignEvent(
            event_reference=reference,
            campaign_reference=campaign_reference,
            action=action,
            detail=detail,
            from_status=from_status,
            to_status=to_status,
            at=self._now(),
        )
        self.config.campaign_events[reference] = event
        return event

    def _campaign_dict(self, campaign: Campaign) -> dict:
        return campaign.model_dump()

    def _handoff(self, campaign: Campaign) -> dict:
        return {
            "campaign_source_code": campaign.campaign_source_code,
            "performance_reference": campaign.performance_reference,
            "send_window_start": campaign.send_window_start,
            "send_window_end": campaign.send_window_end,
            "campaign_label": campaign.label,
        }

    def _listing_dict(self, listing: ListingReference) -> dict:
        return listing.model_dump()

    def _current_listing(self, performance_reference: str) -> Optional[ListingReference]:
        for listing in self.config.listing_references.values():
            if (
                listing.performance_reference == performance_reference
                and listing.is_current
            ):
                return listing
        return None

    def _snapshot_versions(self, campaign_reference: str) -> List[AudienceSnapshot]:
        versions = [
            snap
            for snap in self.config.audience_snapshots.values()
            if snap.campaign_reference == campaign_reference
        ]
        versions.sort(key=lambda s: (s.created_at, s.version, s.snapshot_reference))
        return versions

    def _snapshot_dict(self, snapshot: AudienceSnapshot) -> dict:
        return snapshot.model_dump()

    def _send_run_for(self, campaign_reference: str) -> Optional[SendRun]:
        for run in self.config.send_runs.values():
            if run.campaign_reference == campaign_reference:
                return run
        return None

    def _recompute_counts(self, run: SendRun) -> SendRun:
        results = [
            r for r in self.config.send_results.values() if r.send_reference == run.send_reference
        ]
        counts = OutcomeCounts()
        for result in results:
            if not result.is_current:
                continue
            setattr(counts, result.outcome, getattr(counts, result.outcome) + 1)
        run.counts = counts
        run.sent_count = counts.SENT
        run.suppressed_count = sum(
            getattr(counts, outcome) for outcome in SEND_OUTCOMES if outcome.startswith("SUPPRESSED_")
        )
        run.bounced_count = counts.BOUNCED
        run.correction_count = sum(
            1 for r in results if r.supersedes_result_reference is not None
        )
        run.total_recipients = sum(1 for r in results if r.is_current)
        return run

    def _check_window(self, start_raw: str, end_raw: str):
        start = parse_instant(start_raw)
        if start is None:
            return _refuse(
                "invalid_instant",
                f"send_window_start {start_raw!r} is not an ISO-8601 instant with an offset",
                "send_window_start",
            )
        end = parse_instant(end_raw)
        if end is None:
            return _refuse(
                "invalid_instant",
                f"send_window_end {end_raw!r} is not an ISO-8601 instant with an offset",
                "send_window_end",
            )
        if end <= start:
            return _refuse(
                "invalid_send_window",
                f"send_window_end {end_raw} must be after send_window_start {start_raw}",
                "send_window_end",
            )
        if start <= self._now_dt():
            return _refuse(
                "past_send_window",
                f"send_window_start {start_raw} must be after the current instant {self._now()}",
                "send_window_start",
            )
        start_local = local_dt(start).date()
        end_local = local_dt(end).date()
        if start_local < SEASON_START or start_local > SEASON_END:
            return _refuse(
                "outside_season_window",
                f"send_window_start {start_raw} is not inside the season "
                f"2026-07-24..2026-11-15 America/New_York",
                "send_window_start",
            )
        if end_local > SEASON_END:
            return _refuse(
                "outside_season_window",
                f"send_window_end {end_raw} is not inside the season "
                f"2026-07-24..2026-11-15 America/New_York",
                "send_window_end",
            )
        return (start, end)

    def _campaign_for(self, campaign_reference: str):
        campaign = self.config.campaigns.get(campaign_reference)
        if campaign is None:
            return _refuse(
                "campaign_not_found",
                f"no campaign with reference {campaign_reference}",
                "campaign_reference",
            )
        return campaign

    def _check_version(self, campaign: Campaign, expected_record_version: int):
        if isinstance(expected_record_version, bool) or not isinstance(
            expected_record_version, int
        ):
            return _refuse(
                "invalid_record_version",
                "expected_record_version must be an integer",
                "expected_record_version",
            )
        if campaign.record_version != expected_record_version:
            return _refuse(
                "stale_record_version",
                f"campaign {campaign.campaign_reference} is at record_version "
                f"{campaign.record_version}, not {expected_record_version}; read it again",
                "expected_record_version",
            )
        return None

    # -------------------------------------------------------------------- tools
    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalogue and constant a CampaignDesk write validates against.

        Use this before any write so status, channel, outcome, reason, order-state, listing
        and restriction codes are never guessed.

        Returns:
            dict: catalogues (campaign statuses, channels, objectives, send outcomes and
            their reason codes, order states, listing states, restriction types) plus the
            currency, time zone, season window, seat count and the current instant.
        """
        now = self._now_dt()
        return {
            "current_time": self._now(),
            "current_local_time": local_dt(now).isoformat(),
            "time_zone": "America/New_York",
            "currency": "USD",
            "season": {
                "start_local_date": SEASON_START.isoformat(),
                "end_local_date": SEASON_END.isoformat(),
                "spaces": list(SPACE_CODES),
                "seat_count": 640,
            },
            "campaign_statuses": list(CAMPAIGN_STATUSES),
            "channel_codes": list(CHANNEL_CODES),
            "objectives": list(OBJECTIVES),
            "send_outcomes": list(SEND_OUTCOMES),
            "outcome_reason_codes": {k: list(v) for k, v in OUTCOME_REASON_CODES.items()},
            "suppression_reason_codes": list(SUPPRESSION_REASON_CODES),
            "bounce_reason_codes": list(BOUNCE_REASON_CODES),
            "order_states": list(ORDER_STATES),
            "listing_on_sale_states": list(ON_SALE_STATES),
            "listing_event_statuses": list(EVENT_STATUSES),
            "restriction_types": list(RESTRICTION_TYPES),
            "consent_statuses": list(CONSENT_STATUSES),
            "event_actions": list(EVENT_ACTIONS),
        }

    @tool
    def list_campaigns(
        self,
        status: Optional[Literal["draft", "scheduled", "sent", "cancelled"]] = None,
        performance_reference: Optional[str] = None,
        campaign_source_code: Optional[str] = None,
        label_contains: Optional[str] = None,
        send_window_from: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        send_window_to: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List campaigns matching the supplied filters, newest first by creation instant.

        Args:
            status: Optional campaign status filter.
            performance_reference: Optional exact targeted performance reference.
            campaign_source_code: Optional exact issued source code.
            label_contains: Optional case-insensitive substring of the campaign label.
            send_window_from: Optional instant; keeps campaigns whose send window overlaps
                the range starting here.
            send_window_to: Optional exclusive end of that overlap range.
            limit: Page size from 1 to 100, default 25.
            offset: Rows to skip, default 0.

        Returns:
            dict: campaigns (summary rows), total_items, count and offset. Read
            get_campaign for the detail of one row.
        """
        page = self._page(limit, offset, 100)
        if isinstance(page, dict):
            return page
        limit, offset = page
        if status is not None and status not in CAMPAIGN_STATUSES:
            return _refuse(
                "invalid_status_filter",
                f"status {status!r} is not one of {list(CAMPAIGN_STATUSES)}",
                "status",
            )
        range_from = None
        range_to = None
        if send_window_from is not None or send_window_to is not None:
            if send_window_from is not None:
                range_from = parse_instant(send_window_from)
                if range_from is None:
                    return _refuse(
                        "invalid_instant",
                        f"send_window_from {send_window_from!r} is not an ISO-8601 instant with "
                        f"an offset",
                        "send_window_from",
                    )
            else:
                range_from = datetime.min.replace(tzinfo=NY_TZ)
            if send_window_to is not None:
                range_to = parse_instant(send_window_to)
                if range_to is None:
                    return _refuse(
                        "invalid_instant",
                        f"send_window_to {send_window_to!r} is not an ISO-8601 instant with an "
                        f"offset",
                        "send_window_to",
                    )
            else:
                range_to = datetime.max.replace(tzinfo=NY_TZ)
            if range_to <= range_from:
                return _refuse(
                    "invalid_window_range",
                    "send_window_to must be after send_window_from",
                    "send_window_to",
                )
        rows = []
        for campaign in self.config.campaigns.values():
            if status is not None and campaign.status != status:
                continue
            if (
                performance_reference is not None
                and campaign.performance_reference != performance_reference
            ):
                continue
            if (
                campaign_source_code is not None
                and campaign.campaign_source_code != campaign_source_code
            ):
                continue
            if label_contains is not None and label_contains.lower() not in campaign.label.lower():
                continue
            if range_from is not None:
                if campaign.send_window_start is None or campaign.send_window_end is None:
                    continue
                start = parse_instant(campaign.send_window_start)
                end = parse_instant(campaign.send_window_end)
                if start is None or end is None:
                    continue
                if not (start < range_to and range_from < end):
                    continue
            rows.append(campaign)
        rows.sort(
            key=lambda c: (parse_instant(c.created_at) or DEFAULT_NOW, c.campaign_reference),
            reverse=True,
        )
        window = rows[offset : offset + limit]
        return {
            "campaigns": [
                {
                    "campaign_reference": c.campaign_reference,
                    "label": c.label,
                    "objective": c.objective,
                    "status": c.status,
                    "channel_codes": list(c.channel_codes),
                    "subject_line": c.subject_line,
                    "performance_reference": c.performance_reference,
                    "campaign_source_code": c.campaign_source_code,
                    "send_window_start": c.send_window_start,
                    "send_window_end": c.send_window_end,
                    "record_version": c.record_version,
                    "created_at": c.created_at,
                    "updated_at": c.updated_at,
                }
                for c in window
            ],
            "total_items": len(rows),
            "count": len(window),
            "offset": offset,
        }

    @tool
    def get_campaign(self, campaign_reference: str) -> dict:
        """Read one campaign in full, including the handoff values the box office needs.

        Args:
            campaign_reference: Desk campaign identifier CMP-####.

        Returns:
            dict: campaign, the current listing read for its performance (or null), every
            audience snapshot version header, the send summary (or null), the latest
            reconciliation (or null) and a handoff block with source code, performance
            reference, send window and label.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        listing = None
        if campaign.performance_reference is not None:
            current = self._current_listing(campaign.performance_reference)
            if current is not None:
                listing = self._listing_dict(current)
        snapshots = [
            {
                "snapshot_reference": snap.snapshot_reference,
                "version": snap.version,
                "read_at": snap.read_at,
                "household_count": snap.household_count,
                "contactable_count": snap.contactable_count,
                "suppressed_count": snap.suppressed_count,
            }
            for snap in self._snapshot_versions(campaign.campaign_reference)
        ]
        run = self._send_run_for(campaign.campaign_reference)
        send = None
        if run is not None:
            send = {
                "send_reference": run.send_reference,
                "campaign_source_code": run.campaign_source_code,
                "bound_snapshot_reference": run.bound_snapshot_reference,
                "bound_snapshot_version": run.bound_snapshot_version,
                "started_at": run.started_at,
                "total_recipients": run.total_recipients,
                "counts": run.counts.model_dump(),
                "sent_count": run.sent_count,
                "suppressed_count": run.suppressed_count,
                "bounced_count": run.bounced_count,
                "correction_count": run.correction_count,
            }
        latest = None
        versions = [
            rec
            for rec in self.config.reconciliations.values()
            if rec.campaign_reference == campaign.campaign_reference
        ]
        if versions:
            versions.sort(key=lambda r: (r.version, r.reconciliation_reference))
            chosen = versions[-1]
            latest = {
                "reconciliation_reference": chosen.reconciliation_reference,
                "version": chosen.version,
                "read_at": chosen.read_at,
                "attributed_order_count": chosen.attributed_order_count,
                "gross_attributed_usd": chosen.gross_attributed_usd,
                "refunded_order_count": chosen.refunded_order_count,
                "refunded_usd": chosen.refunded_usd,
                "exchanged_order_count": chosen.exchanged_order_count,
                "open_order_count": chosen.open_order_count,
            }
        return {
            "campaign": self._campaign_dict(campaign),
            "listing_reference": listing,
            "audience_snapshots": snapshots,
            "send": send,
            "latest_reconciliation": latest,
            "handoff": self._handoff(campaign),
        }

    @tool
    def record_listing_reference(
        self,
        performance_reference: str,
        public_title: str,
        production_title: str,
        space_code: Literal["MAINSTAGE", "STUDIO"],
        local_date: str,
        local_time: str,
        on_sale_state: Literal["ON_SALE", "OFF_SALE", "CANCELLED"],
        event_status: Literal["SCHEDULED", "MOVED", "CANCELLED"],
        listing_version: int,
        read_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Store a transcription of a Playbill public listing read for one performance reference.

        The new row becomes the current read for that reference and the previous current row
        is kept, marked superseded. Scheduling a campaign requires a current row that is
        ON_SALE, so a moved performance arrives only as a new row with a higher version.

        Args:
            performance_reference: Performance reference exactly as the listing prints it.
            public_title: Listing title as published.
            production_title: Production title as published.
            space_code: MAINSTAGE or STUDIO.
            local_date: Performance local date YYYY-MM-DD inside 2026-07-24..2026-11-15.
            local_time: Performance local start time HH:MM, 24-hour, America/New_York.
            on_sale_state: ON_SALE, OFF_SALE or CANCELLED as the listing shows it.
            event_status: SCHEDULED, MOVED or CANCELLED as the listing shows it.
            listing_version: The Playbill listing version read; must exceed the recorded one.
            read_at: Instant the listing was read; not after the current instant.

        Returns:
            dict: the stored row with is_current true and supersedes_listing_reference, plus
            the superseded row reference (or null). Feed the performance reference to
            schedule_campaign.
        """
        if not isinstance(performance_reference, str) or not performance_reference.strip():
            return _refuse(
                "invalid_performance_reference",
                "performance_reference must be a non-empty string",
                "performance_reference",
            )
        for name, value in (
            ("public_title", public_title),
            ("production_title", production_title),
        ):
            if not isinstance(value, str) or not value.strip():
                return _refuse("invalid_field", f"{name} must be a non-empty string", name)
        if space_code not in SPACE_CODES:
            return _refuse(
                "invalid_space_code",
                f"space_code {space_code!r} is not one of {list(SPACE_CODES)}",
                "space_code",
            )
        if not isinstance(local_date, str):
            return _refuse("invalid_local_date", "local_date must be YYYY-MM-DD", "local_date")
        try:
            parsed_date = date.fromisoformat(local_date)
        except ValueError:
            parsed_date = None
        if parsed_date is None or parsed_date.isoformat() != local_date:
            return _refuse(
                "invalid_local_date",
                f"local_date {local_date!r} is not a YYYY-MM-DD calendar date",
                "local_date",
            )
        if parsed_date < SEASON_START or parsed_date > SEASON_END:
            return _refuse(
                "outside_season_window",
                f"local_date {local_date} is outside the season 2026-07-24..2026-11-15",
                "local_date",
            )
        if not isinstance(local_time, str):
            return _refuse("invalid_local_time", "local_time must be HH:MM", "local_time")
        parts = local_time.split(":")
        valid_time = False
        if len(parts) == 2 and all(p.isdigit() and len(p) == 2 for p in parts):
            hours, minutes = int(parts[0]), int(parts[1])
            valid_time = 0 <= hours <= 23 and 0 <= minutes <= 59
        if not valid_time:
            return _refuse(
                "invalid_local_time",
                f"local_time {local_time!r} is not a 24-hour HH:MM time",
                "local_time",
            )
        if on_sale_state not in ON_SALE_STATES:
            return _refuse(
                "invalid_on_sale_state",
                f"on_sale_state {on_sale_state!r} is not one of {list(ON_SALE_STATES)}",
                "on_sale_state",
            )
        if event_status not in EVENT_STATUSES:
            return _refuse(
                "invalid_event_status",
                f"event_status {event_status!r} is not one of {list(EVENT_STATUSES)}",
                "event_status",
            )
        if isinstance(listing_version, bool) or not isinstance(listing_version, int) or listing_version < 1:
            return _refuse(
                "invalid_listing_version",
                "listing_version must be a positive integer",
                "listing_version",
            )
        read_instant = parse_instant(read_at)
        if read_instant is None:
            return _refuse(
                "invalid_instant",
                f"read_at {read_at!r} is not an ISO-8601 instant with an offset",
                "read_at",
            )
        if read_instant > self._now_dt():
            return _refuse(
                "future_read_at",
                f"read_at {read_at} is after the current instant {self._now()}",
                "read_at",
            )
        previous = self._current_listing(performance_reference)
        if previous is not None:
            if listing_version <= previous.listing_version:
                return _refuse(
                    "stale_listing_version",
                    f"listing_version {listing_version} is not greater than the recorded "
                    f"version {previous.listing_version} for {performance_reference}",
                    "listing_version",
                )
            previous_instant = parse_instant(previous.read_at)
            if previous_instant is not None and read_instant < previous_instant:
                return _refuse(
                    "out_of_order_read_at",
                    f"read_at {read_at} is earlier than the read it supersedes "
                    f"({previous.read_at}) for {performance_reference}",
                    "read_at",
                )
        reference = self._alloc(
            "listing_seq", "LST-", 4, self.config.listing_references
        )
        record = ListingReference(
            listing_reference=reference,
            performance_reference=performance_reference,
            public_title=public_title,
            production_title=production_title,
            space_code=space_code,
            local_date=local_date,
            local_time=local_time,
            on_sale_state=on_sale_state,
            event_status=event_status,
            listing_version=listing_version,
            read_at=read_at,
            is_current=True,
        )
        superseded_reference = None
        if previous is not None:
            superseded_reference = previous.listing_reference
            updated = previous.model_copy(
                update={
                    "is_current": False,
                    "superseded_at": self._now(),
                    "superseded_by_listing_reference": reference,
                }
            )
            self.config.listing_references[previous.listing_reference] = updated
        self.config.listing_references[reference] = record
        payload = self._listing_dict(record)
        payload["supersedes_listing_reference"] = superseded_reference
        return payload

    @tool
    def list_listing_references(
        self,
        performance_reference: Optional[str] = None,
        current_only: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """List stored Playbill listing reads, current and optionally superseded.

        Args:
            performance_reference: Optional exact performance reference filter.
            current_only: True (default) returns only the newest read per performance
                reference; false also returns the superseded rows.
            limit: Page size from 1 to 100, default 25.
            offset: Rows to skip, default 0.

        Returns:
            dict: listing_references ordered by performance reference then version
            descending, with total_items, count and offset.
        """
        page = self._page(limit, offset, 100)
        if isinstance(page, dict):
            return page
        limit, offset = page
        if not isinstance(current_only, bool):
            return _refuse(
                "invalid_current_only", "current_only must be a boolean", "current_only"
            )
        rows = [
            listing
            for listing in self.config.listing_references.values()
            if performance_reference is None
            or listing.performance_reference == performance_reference
        ]
        if current_only:
            rows = [row for row in rows if row.is_current]
        rows.sort(key=lambda r: (r.performance_reference, -r.listing_version, r.listing_reference))
        window = rows[offset : offset + limit]
        return {
            "listing_references": [self._listing_dict(row) for row in window],
            "total_items": len(rows),
            "count": len(window),
            "offset": offset,
        }

    @tool
    def create_campaign_draft(
        self,
        label: str,
        objective: Literal["OPENING_NIGHT_FILL", "PREVIEW_FILL", "GENERAL_AWARENESS"],
        channel_codes: List[Literal["EMAIL"]],
        subject_line: str,
        from_name: str,
        reply_to: str,
    ) -> dict:
        """Open a new campaign as a draft; no source code or performance is bound yet.

        Args:
            label: Internal campaign title, non-empty.
            objective: OPENING_NIGHT_FILL, PREVIEW_FILL or GENERAL_AWARENESS.
            channel_codes: Channels for the campaign; only EMAIL is offered this season.
            subject_line: Email subject line, non-empty.
            from_name: Sender display name, non-empty.
            reply_to: Reply-to email address; must contain @.

        Returns:
            dict: the campaign record with campaign_reference CMP-####, status draft and
            record_version 1. Record an audience snapshot and a listing read, then
            schedule_campaign with that record_version.
        """
        if not isinstance(label, str) or not label.strip():
            return _refuse("invalid_label", "label must be a non-empty string", "label")
        if objective not in OBJECTIVES:
            return _refuse(
                "invalid_objective",
                f"objective {objective!r} is not one of {list(OBJECTIVES)}",
                "objective",
            )
        channels = self._validate_channels(channel_codes)
        if isinstance(channels, dict):
            return channels
        for name, value in (
            ("subject_line", subject_line),
            ("from_name", from_name),
        ):
            if not isinstance(value, str) or not value.strip():
                return _refuse("invalid_field", f"{name} must be a non-empty string", name)
        if not isinstance(reply_to, str) or "@" not in reply_to:
            return _refuse(
                "invalid_reply_to", "reply_to must be an email address containing @", "reply_to"
            )
        reference = self._alloc("campaign_seq", "CMP-", 4, self.config.campaigns)
        campaign = Campaign(
            campaign_reference=reference,
            label=label,
            objective=objective,
            channel_codes=channels,
            subject_line=subject_line,
            from_name=from_name,
            reply_to=reply_to,
            status="draft",
            record_version=1,
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.campaigns[reference] = campaign
        self._append_event(
            reference, "DRAFT_CREATED", {"label": label}, None, "draft"
        )
        return self._campaign_dict(campaign)

    @tool
    def update_campaign_draft(
        self,
        campaign_reference: str,
        expected_record_version: int,
        label: Optional[str] = None,
        objective: Optional[
            Literal["OPENING_NIGHT_FILL", "PREVIEW_FILL", "GENERAL_AWARENESS"]
        ] = None,
        subject_line: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
    ) -> dict:
        """Correct a draft campaign's fields before anything is bound or sent.

        Args:
            campaign_reference: Campaign to edit; must still be in status draft.
            expected_record_version: The record_version the caller read; a stale value is refused.
            label: New internal title, non-empty.
            objective: New objective from the catalogue.
            subject_line: New non-empty subject line.
            from_name: New non-empty sender display name.
            reply_to: New reply-to address containing @.

        Returns:
            dict: the updated campaign record with the new record_version and the list of
            changed_fields. A scheduled campaign must be revised with
            revise_scheduled_campaign instead.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        if campaign.status != "draft":
            return _refuse(
                "campaign_not_draft",
                f"campaign {campaign.campaign_reference} is {campaign.status}; "
                f"use revise_scheduled_campaign before the send",
                "campaign_reference",
            )
        stale = self._check_version(campaign, expected_record_version)
        if stale is not None:
            return stale
        updates: Dict[str, object] = {}
        if label is not None:
            if not isinstance(label, str) or not label.strip():
                return _refuse("invalid_label", "label must be a non-empty string", "label")
            updates["label"] = label
        if objective is not None:
            if objective not in OBJECTIVES:
                return _refuse(
                    "invalid_objective",
                    f"objective {objective!r} is not one of {list(OBJECTIVES)}",
                    "objective",
                )
            updates["objective"] = objective
        if subject_line is not None:
            if not isinstance(subject_line, str) or not subject_line.strip():
                return _refuse(
                    "invalid_field", "subject_line must be a non-empty string", "subject_line"
                )
            updates["subject_line"] = subject_line
        if from_name is not None:
            if not isinstance(from_name, str) or not from_name.strip():
                return _refuse(
                    "invalid_field", "from_name must be a non-empty string", "from_name"
                )
            updates["from_name"] = from_name
        if reply_to is not None:
            if not isinstance(reply_to, str) or "@" not in reply_to:
                return _refuse(
                    "invalid_reply_to",
                    "reply_to must be an email address containing @",
                    "reply_to",
                )
            updates["reply_to"] = reply_to
        if not updates:
            return _refuse(
                "no_changes",
                "supply at least one of label, objective, subject_line, from_name or reply_to",
                None,
            )
        updates["record_version"] = campaign.record_version + 1
        updates["updated_at"] = self._now()
        updated = campaign.model_copy(update=updates)
        self.config.campaigns[campaign.campaign_reference] = updated
        changed = sorted(k for k in updates if k not in ("record_version", "updated_at"))
        self._append_event(
            updated.campaign_reference,
            "DRAFT_UPDATED",
            {"changed_fields": changed},
            "draft",
            "draft",
        )
        payload = self._campaign_dict(updated)
        payload["changed_fields"] = changed
        return payload

    @tool
    def discard_campaign_draft(
        self,
        campaign_reference: str,
        expected_record_version: int,
        reason: str,
    ) -> dict:
        """Discard an unsent draft campaign that was never scheduled or sent.

        Args:
            campaign_reference: Draft campaign to discard.
            expected_record_version: The record_version the caller read; a stale value is refused.
            reason: Stated reason for discarding the draft.

        Returns:
            dict: discarded campaign_reference, the record_version that was discarded and
            discarded_at. The draft is removed from the desk; nothing downstream exists.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        stale = self._check_version(campaign, expected_record_version)
        if stale is not None:
            return stale
        if campaign.status != "draft":
            return _refuse(
                "campaign_not_draft",
                f"campaign {campaign.campaign_reference} is {campaign.status}; only an "
                f"unsent draft can be discarded - use cancel_campaign for a scheduled campaign",
                "campaign_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _refuse("invalid_reason", "reason must be a non-empty string", "reason")
        snapshots = self._snapshot_versions(campaign.campaign_reference)
        del self.config.campaigns[campaign.campaign_reference]
        for snapshot_key in [
            key
            for key, snap in self.config.audience_snapshots.items()
            if snap.campaign_reference == campaign.campaign_reference
        ]:
            del self.config.audience_snapshots[snapshot_key]
        for event_reference in [
            key
            for key, event in self.config.campaign_events.items()
            if event.campaign_reference == campaign.campaign_reference
        ]:
            del self.config.campaign_events[event_reference]
        return {
            "campaign_reference": campaign.campaign_reference,
            "status": "discarded",
            "discarded_record_version": campaign.record_version,
            "discarded_at": self._now(),
            "reason": reason,
            "discarded_snapshot_count": len(snapshots),
        }

    def _validate_channels(self, channel_codes):
        if not isinstance(channel_codes, list) or not channel_codes:
            return _refuse(
                "invalid_channel_code",
                "channel_codes must be a non-empty array containing only EMAIL this season",
                "channel_codes",
            )
        for code in channel_codes:
            if code not in CHANNEL_CODES:
                return _refuse(
                    "invalid_channel_code",
                    f"channel_codes accepts only EMAIL this season, got {code!r}",
                    "channel_codes",
                )
        unique: List[str] = []
        for code in channel_codes:
            if code not in unique:
                unique.append(code)
        return unique

    @tool
    def record_audience_snapshot(
        self,
        campaign_reference: str,
        read_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        channel_codes: List[Literal["EMAIL"]],
        purpose: Literal["MARKETING"],
        recipients: List[RecipientRow],
        criteria: Optional[Dict[str, List[str]]] = None,
        snapshot_reference: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Record the coordinator's PatronBook contactability read as an immutable snapshot version.

        Omit snapshot_reference to start a new chain at version 1; supply an existing chain of
        the same campaign to append the next version, which then requires correction_reason.
        Contactability is copied, never recomputed: a row may be contactable only with
        GRANTED consent, a present destination and no restrictions, and an uncontactable row
        must name at least one suppression reason.

        Args:
            campaign_reference: Campaign the read belongs to; must not be sent or cancelled.
            read_at: PatronBook as-of instant of the read; not after the current instant.
            channel_codes: Channels the read covered; only EMAIL is offered this season.
            purpose: MARKETING for every snapshot this season.
            recipients: One object per household with household_reference, display_name,
                channel_code, destination (nullable), destination_present, consent_version_id,
                consent_status (GRANTED|DECLINED|NONE), subscription_version_id, tier_code,
                standing, restriction_ids, restriction_types, contactable and
                suppression_reasons.
            criteria: Optional PatronBook filter with standing_in and tier_codes_in; every
                row must satisfy whichever lists are supplied.
            snapshot_reference: Existing chain SNP-#### of this campaign to append a version to.
            correction_reason: Why this version supersedes the previous one; required when
                snapshot_reference is supplied.

        Returns:
            dict: the stored snapshot version header with derived counts, its recipient rows
            and the chain's version list. Pass snapshot_reference and version to
            schedule_campaign.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        if campaign.status in ("sent", "cancelled"):
            return _refuse(
                "campaign_closed",
                f"campaign {campaign.campaign_reference} is {campaign.status}; an audience "
                f"snapshot can only be recorded before the send",
                "campaign_reference",
            )
        read_instant = parse_instant(read_at)
        if read_instant is None:
            return _refuse(
                "invalid_instant",
                f"read_at {read_at!r} is not an ISO-8601 instant with an offset",
                "read_at",
            )
        if read_instant > self._now_dt():
            return _refuse(
                "future_read_at",
                f"read_at {read_at} is after the current instant {self._now()}",
                "read_at",
            )
        channels = self._validate_channels(channel_codes)
        if isinstance(channels, dict):
            return channels
        if purpose != "MARKETING":
            return _refuse(
                "invalid_purpose", "purpose must be MARKETING for this season's reads", "purpose"
            )
        parsed_criteria = SnapshotCriteria()
        if criteria is not None:
            if not isinstance(criteria, dict):
                return _refuse(
                    "invalid_criteria",
                    "criteria must be an object with optional standing_in and tier_codes_in arrays",
                    "criteria",
                )
            unknown = [k for k in criteria if k not in ("standing_in", "tier_codes_in")]
            if unknown:
                return _refuse(
                    "invalid_criteria",
                    f"criteria does not accept {sorted(unknown)}; use standing_in and tier_codes_in",
                    "criteria",
                )
            for key in ("standing_in", "tier_codes_in"):
                value = criteria.get(key)
                if value is None:
                    continue
                if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                    return _refuse(
                        "invalid_criteria",
                        f"criteria.{key} must be an array of strings",
                        "criteria",
                    )
                setattr(parsed_criteria, key, list(value))
        if not isinstance(recipients, list):
            return _refuse(
                "invalid_recipients", "recipients must be an array of row objects", "recipients"
            )
        rows: List[SnapshotRecipient] = []
        seen_keys: List[str] = []
        for index, raw in enumerate(recipients):
            parsed = self._parse_recipient(index, raw, channels, parsed_criteria)
            if isinstance(parsed, dict):
                return parsed
            key = f"{parsed.household_reference}|{parsed.channel_code}"
            if key in seen_keys:
                return _refuse(
                    "duplicate_recipient",
                    f"recipients[{index}] repeats household {parsed.household_reference} for "
                    f"channel {parsed.channel_code}; one row per household per channel",
                    "recipients",
                )
            seen_keys.append(key)
            rows.append(parsed)
        chain: List[AudienceSnapshot] = []
        if snapshot_reference is not None:
            if not isinstance(snapshot_reference, str) or not snapshot_reference:
                return _refuse(
                    "invalid_snapshot_reference",
                    "snapshot_reference must be a snapshot chain identifier SNP-####",
                    "snapshot_reference",
                )
            chain = sorted(
                (
                    snap
                    for snap in self.config.audience_snapshots.values()
                    if snap.snapshot_reference == snapshot_reference
                ),
                key=lambda s: s.version,
            )
            if not chain:
                return _refuse(
                    "snapshot_not_found",
                    f"no audience snapshot with reference {snapshot_reference}",
                    "snapshot_reference",
                )
            if chain[0].campaign_reference != campaign.campaign_reference:
                return _refuse(
                    "snapshot_campaign_mismatch",
                    f"snapshot {snapshot_reference} belongs to campaign "
                    f"{chain[0].campaign_reference}, not {campaign.campaign_reference}",
                    "snapshot_reference",
                )
            if not isinstance(correction_reason, str) or not correction_reason.strip():
                return _refuse(
                    "missing_correction_reason",
                    "a new snapshot version requires correction_reason stating why it supersedes "
                    "the previous read",
                    "correction_reason",
                )
            previous = chain[-1]
            previous_instant = parse_instant(previous.read_at)
            if previous_instant is not None and read_instant < previous_instant:
                return _refuse(
                    "out_of_order_read_at",
                    f"read_at {read_at} is earlier than the read it supersedes "
                    f"({previous.read_at})",
                    "read_at",
                )
            version = previous.version + 1
            reference = snapshot_reference
            supersedes = previous.version
        else:
            if correction_reason is not None:
                return _refuse(
                    "correction_reason_without_chain",
                    "correction_reason only applies when appending to an existing snapshot chain",
                    "correction_reason",
                )
            reference = self._alloc(
                "snapshot_seq",
                "SNP-",
                4,
                {snap.snapshot_reference for snap in self.config.audience_snapshots.values()},
            )
            version = 1
            supersedes = None
        contactable_count = sum(1 for row in rows if row.contactable)
        snapshot = AudienceSnapshot(
            snapshot_reference=reference,
            version=version,
            campaign_reference=campaign.campaign_reference,
            read_at=read_at,
            purpose="MARKETING",
            channel_codes=channels,
            criteria=parsed_criteria,
            household_count=len(rows),
            contactable_count=contactable_count,
            suppressed_count=len(rows) - contactable_count,
            supersedes_version=supersedes,
            correction_reason=correction_reason,
            created_at=self._now(),
            recipients=rows,
        )
        self.config.audience_snapshots[f"{reference}#{version}"] = snapshot
        self._append_event(
            campaign.campaign_reference,
            "SNAPSHOT_RECORDED",
            {
                "snapshot_reference": reference,
                "version": version,
                "household_count": len(rows),
                "contactable_count": contactable_count,
                "suppressed_count": len(rows) - contactable_count,
            },
            campaign.status,
            campaign.status,
        )
        payload = self._snapshot_dict(snapshot)
        payload["versions"] = self._snapshot_chain_summary(reference)
        return payload

    def _snapshot_chain_summary(self, snapshot_reference: str) -> List[dict]:
        chain = sorted(
            (
                snap
                for snap in self.config.audience_snapshots.values()
                if snap.snapshot_reference == snapshot_reference
            ),
            key=lambda s: s.version,
        )
        return [
            {
                "version": snap.version,
                "read_at": snap.read_at,
                "household_count": snap.household_count,
                "contactable_count": snap.contactable_count,
                "suppressed_count": snap.suppressed_count,
            }
            for snap in chain
        ]

    def _parse_recipient(self, index: int, raw, channels: List[str], criteria: SnapshotCriteria):
        if not isinstance(raw, dict):
            return _refuse(
                "invalid_recipient_row",
                f"recipients[{index}] must be an object with the PatronBook read fields",
                "recipients",
            )
        household = raw.get("household_reference")
        if not isinstance(household, str) or not household.strip():
            return _refuse(
                "invalid_recipient_row",
                f"recipients[{index}].household_reference must be a non-empty string",
                "recipients",
            )
        consent_version = raw.get("consent_version_id")
        if not isinstance(consent_version, str) or not consent_version.strip():
            return _refuse(
                "missing_consent_provenance",
                f"recipient {household} has no consent_version_id; the desk may not invent consent",
                "recipients",
            )
        channel = raw.get("channel_code")
        if channel not in channels:
            return _refuse(
                "invalid_recipient_channel",
                f"recipient {household} channel_code {channel!r} is not one of the snapshot's "
                f"channel_codes {channels}",
                "recipients",
            )
        consent_status = raw.get("consent_status")
        if consent_status not in CONSENT_STATUSES:
            return _refuse(
                "invalid_consent_status",
                f"recipient {household} consent_status {consent_status!r} is not one of "
                f"{list(CONSENT_STATUSES)}",
                "recipients",
            )
        destination = raw.get("destination")
        if destination is not None and not isinstance(destination, str):
            return _refuse(
                "invalid_destination",
                f"recipient {household} destination must be a string or null",
                "recipients",
            )
        present = raw.get("destination_present")
        if not isinstance(present, bool):
            return _refuse(
                "invalid_destination_present",
                f"recipient {household} destination_present must be a boolean",
                "recipients",
            )
        contactable = raw.get("contactable")
        if not isinstance(contactable, bool):
            return _refuse(
                "invalid_contactable",
                f"recipient {household} contactable must be a boolean",
                "recipients",
            )
        restriction_ids = raw.get("restriction_ids") or []
        restriction_types = raw.get("restriction_types") or []
        if not isinstance(restriction_ids, list) or not all(
            isinstance(v, str) and v.strip() for v in restriction_ids
        ):
            return _refuse(
                "invalid_restriction_ids",
                f"recipient {household} restriction_ids must be an array of identifiers",
                "recipients",
            )
        if not isinstance(restriction_types, list):
            return _refuse(
                "invalid_restriction_types",
                f"recipient {household} restriction_types must be an array",
                "recipients",
            )
        for restriction_type in restriction_types:
            if restriction_type not in RESTRICTION_TYPES:
                return _refuse(
                    "invalid_restriction_type",
                    f"recipient {household} restriction_type {restriction_type!r} is not one of "
                    f"{list(RESTRICTION_TYPES)}",
                    "recipients",
                )
        if len(restriction_ids) != len(restriction_types):
            return _refuse(
                "restriction_provenance_mismatch",
                f"recipient {household} restriction_ids and restriction_types must be parallel "
                f"({len(restriction_ids)} ids vs {len(restriction_types)} types)",
                "recipients",
            )
        reasons = raw.get("suppression_reasons") or []
        if not isinstance(reasons, list):
            return _refuse(
                "invalid_suppression_reasons",
                f"recipient {household} suppression_reasons must be an array",
                "recipients",
            )
        for reason in reasons:
            if reason not in SUPPRESSION_REASON_CODES:
                return _refuse(
                    "invalid_suppression_reason",
                    f"recipient {household} suppression_reason {reason!r} is not one of "
                    f"{list(SUPPRESSION_REASON_CODES)}",
                    "recipients",
                )
        if contactable:
            if consent_status != "GRANTED":
                return _refuse(
                    "contactable_requires_consent",
                    f"recipient {household} cannot be contactable with consent_status "
                    f"{consent_status}; PatronBook must report GRANTED",
                    "recipients",
                )
            if not present or not isinstance(destination, str) or not destination.strip():
                return _refuse(
                    "contactable_requires_destination",
                    f"recipient {household} cannot be contactable without a present destination",
                    "recipients",
                )
            if restriction_types:
                return _refuse(
                    "contactable_with_restriction",
                    f"recipient {household} carries restriction types {restriction_types} so it "
                    f"cannot be contactable",
                    "recipients",
                )
        else:
            if not reasons:
                return _refuse(
                    "missing_suppression_reason",
                    f"recipient {household} is not contactable so at least one suppression reason "
                    f"from {list(SUPPRESSION_REASON_CODES)} is required",
                    "recipients",
                )
        standing = raw.get("standing")
        if standing is not None and not isinstance(standing, str):
            return _refuse(
                "invalid_standing",
                f"recipient {household} standing must be a string",
                "recipients",
            )
        standing = standing or ""
        tier_code = raw.get("tier_code")
        if tier_code is not None and not isinstance(tier_code, str):
            return _refuse(
                "invalid_tier_code",
                f"recipient {household} tier_code must be a string",
                "recipients",
            )
        tier_code = tier_code or ""
        display_name = raw.get("display_name")
        if display_name is not None and not isinstance(display_name, str):
            return _refuse(
                "invalid_display_name",
                f"recipient {household} display_name must be a string",
                "recipients",
            )
        subscription_version = raw.get("subscription_version_id")
        if subscription_version is not None and not isinstance(subscription_version, str):
            return _refuse(
                "invalid_subscription_version",
                f"recipient {household} subscription_version_id must be a string",
                "recipients",
            )
        if criteria.standing_in and standing not in criteria.standing_in:
            return _refuse(
                "criteria_not_satisfied",
                f"recipient {household} standing {standing!r} is not in criteria.standing_in "
                f"{criteria.standing_in}",
                "recipients",
            )
        if criteria.tier_codes_in and tier_code not in criteria.tier_codes_in:
            return _refuse(
                "criteria_not_satisfied",
                f"recipient {household} tier_code {tier_code!r} is not in criteria.tier_codes_in "
                f"{criteria.tier_codes_in}",
                "recipients",
            )
        return SnapshotRecipient(
            household_reference=household,
            display_name=display_name or "",
            channel_code=channel,
            destination=destination,
            destination_present=present,
            consent_version_id=consent_version,
            consent_status=consent_status,
            subscription_version_id=subscription_version or "",
            tier_code=tier_code,
            standing=standing,
            restriction_ids=list(restriction_ids),
            restriction_types=list(restriction_types),
            contactable=contactable,
            suppression_reasons=list(reasons),
        )

    @tool
    def get_audience_snapshot(
        self, snapshot_reference: str, version: Optional[int] = None
    ) -> dict:
        """Read one audience snapshot version with its rows, counts and suppression breakdown.

        Args:
            snapshot_reference: Snapshot chain identifier SNP-####.
            version: Version to read; omit for the latest version of the chain.

        Returns:
            dict: the snapshot header with derived counts, suppression_breakdown by reason,
            every recipient row with its PatronBook version identifiers, the chain's version
            list and is_latest.
        """
        chain = sorted(
            (
                snap
                for snap in self.config.audience_snapshots.values()
                if snap.snapshot_reference == snapshot_reference
            ),
            key=lambda s: s.version,
        )
        if not chain:
            return _refuse(
                "snapshot_not_found",
                f"no audience snapshot with reference {snapshot_reference}",
                "snapshot_reference",
            )
        if version is None:
            chosen = chain[-1]
        else:
            if isinstance(version, bool) or not isinstance(version, int):
                return _refuse("invalid_version", "version must be an integer", "version")
            matches = [snap for snap in chain if snap.version == version]
            if not matches:
                return _refuse(
                    "snapshot_version_not_found",
                    f"snapshot {snapshot_reference} has no version {version}",
                    "version",
                )
            chosen = matches[0]
        breakdown: Dict[str, int] = {}
        for row in chosen.recipients:
            for reason in row.suppression_reasons:
                breakdown[reason] = breakdown.get(reason, 0) + 1
        payload = self._snapshot_dict(chosen)
        payload["suppression_breakdown"] = {
            key: breakdown[key] for key in SUPPRESSION_REASON_CODES if key in breakdown
        }
        payload["versions"] = self._snapshot_chain_summary(snapshot_reference)
        payload["is_latest"] = chosen.version == chain[-1].version
        return payload

    def _latest_snapshot(self, campaign_reference: str) -> Optional[AudienceSnapshot]:
        chain = [
            snap
            for snap in self.config.audience_snapshots.values()
            if snap.campaign_reference == campaign_reference
        ]
        if not chain:
            return None
        chain.sort(key=lambda s: (s.created_at, s.version, s.snapshot_reference))
        return chain[-1]

    def _source_code_taken(self, code: str) -> bool:
        return any(
            campaign.campaign_source_code == code
            for campaign in self.config.campaigns.values()
        )

    def _issue_source_code(self) -> str:
        number = self.config.source_code_seq + 1
        code = f"WK26-{number:04d}"
        while self._source_code_taken(code):
            number += 1
            code = f"WK26-{number:04d}"
        self.config.source_code_seq = number
        return code

    @tool
    def schedule_campaign(
        self,
        campaign_reference: str,
        expected_record_version: int,
        performance_reference: str,
        snapshot_reference: str,
        snapshot_version: int,
        send_window_start: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        send_window_end: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        subject_line: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
    ) -> dict:
        """Bind one audience snapshot version and one performance reference, then issue the source code.

        The current recorded listing read for the performance must be ON_SALE, and the send
        window must start after the current instant and end inside the season. The campaign
        source code WK26-#### is issued here exactly once and never changes or repeats.

        Args:
            campaign_reference: Draft campaign to schedule.
            expected_record_version: The record_version the caller read; a stale value is refused.
            performance_reference: Performance reference from the recorded listing read.
            snapshot_reference: Audience snapshot chain SNP-#### of this campaign.
            snapshot_version: Snapshot version present at scheduling; the send later binds the
                campaign's latest version.
            send_window_start: Window start as an America/New_York instant with offset, after
                the current instant, e.g. 2026-07-21T09:00:00-04:00.
            send_window_end: Exclusive window end, after the start and inside the season.
            subject_line: Optional subject override stored with the campaign.
            from_name: Optional sender display-name override.
            reply_to: Optional reply-to address override containing @.

        Returns:
            dict: the scheduled campaign with its campaign_source_code, issued instant, window,
            snapshot version, record_version and the handoff block for the box office.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        stale = self._check_version(campaign, expected_record_version)
        if stale is not None:
            return stale
        if campaign.status != "draft":
            return _refuse(
                "campaign_not_draft",
                f"campaign {campaign.campaign_reference} is {campaign.status}; only a draft can "
                f"be scheduled",
                "campaign_reference",
            )
        if not isinstance(performance_reference, str) or not performance_reference.strip():
            return _refuse(
                "invalid_performance_reference",
                "performance_reference must be a non-empty string",
                "performance_reference",
            )
        listing = self._current_listing(performance_reference)
        if listing is None:
            return _refuse(
                "listing_not_recorded",
                f"no current Playbill listing read is recorded for {performance_reference}; call "
                f"record_listing_reference first",
                "performance_reference",
            )
        if listing.on_sale_state != "ON_SALE":
            return _refuse(
                "listing_not_on_sale",
                f"the current listing read for {performance_reference} is "
                f"{listing.on_sale_state}; a campaign cannot be scheduled against it",
                "performance_reference",
            )
        if isinstance(snapshot_version, bool) or not isinstance(snapshot_version, int):
            return _refuse(
                "invalid_snapshot_version", "snapshot_version must be an integer", "snapshot_version"
            )
        snapshot = self.config.audience_snapshots.get(f"{snapshot_reference}#{snapshot_version}")
        if snapshot is None:
            return _refuse(
                "snapshot_version_not_found",
                f"no audience snapshot {snapshot_reference} version {snapshot_version}",
                "snapshot_version",
            )
        if snapshot.campaign_reference != campaign.campaign_reference:
            return _refuse(
                "snapshot_campaign_mismatch",
                f"snapshot {snapshot_reference} version {snapshot_version} belongs to campaign "
                f"{snapshot.campaign_reference}, not {campaign.campaign_reference}",
                "snapshot_reference",
            )
        snapshot_instant = parse_instant(snapshot.read_at)
        if snapshot_instant is not None and snapshot_instant > self._now_dt():
            return _refuse(
                "future_snapshot_read",
                f"snapshot read_at {snapshot.read_at} is after the current instant {self._now()}",
                "snapshot_reference",
            )
        window = self._check_window(send_window_start, send_window_end)
        if isinstance(window, dict):
            return window
        updates: Dict[str, object] = {}
        for name, value in (
            ("subject_line", subject_line),
            ("from_name", from_name),
        ):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return _refuse("invalid_field", f"{name} must be a non-empty string", name)
            updates[name] = value
        if reply_to is not None:
            if not isinstance(reply_to, str) or "@" not in reply_to:
                return _refuse(
                    "invalid_reply_to",
                    "reply_to must be an email address containing @",
                    "reply_to",
                )
            updates["reply_to"] = reply_to
        code = self._issue_source_code()
        updates.update(
            {
                "status": "scheduled",
                "performance_reference": performance_reference,
                "campaign_source_code": code,
                "source_code_issued_at": self._now(),
                "send_window_start": send_window_start,
                "send_window_end": send_window_end,
                "scheduled_snapshot_version": snapshot_version,
                "record_version": campaign.record_version + 1,
                "updated_at": self._now(),
            }
        )
        updated = campaign.model_copy(update=updates)
        self.config.campaigns[updated.campaign_reference] = updated
        self._append_event(
            updated.campaign_reference,
            "SCHEDULED",
            {
                "performance_reference": performance_reference,
                "campaign_source_code": code,
                "snapshot_reference": snapshot_reference,
                "snapshot_version": snapshot_version,
                "send_window_start": send_window_start,
                "send_window_end": send_window_end,
            },
            "draft",
            "scheduled",
        )
        payload = self._campaign_dict(updated)
        payload["handoff"] = self._handoff(updated)
        return payload

    @tool
    def revise_scheduled_campaign(
        self,
        campaign_reference: str,
        expected_record_version: int,
        reason: str,
        send_window_start: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        send_window_end: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        performance_reference: Optional[str] = None,
        subject_line: Optional[str] = None,
        from_name: Optional[str] = None,
        reply_to: Optional[str] = None,
    ) -> dict:
        """Change a scheduled, unsent campaign's window, target, subject or sender.

        The campaign source code is kept unchanged. A new performance reference needs a current
        listing read that is ON_SALE, and a new window must start after the current instant and
        end inside the season. The prior window and target are appended to superseded_schedules.

        Args:
            campaign_reference: Scheduled, unsent campaign to revise.
            expected_record_version: The record_version the caller read; a stale value is refused.
            reason: Stated reason for the change; stored with the superseded schedule.
            send_window_start: New window start instant with offset, after the current instant.
            send_window_end: New exclusive window end, after the start and inside the season.
            performance_reference: New performance reference with an on-sale listing read.
            subject_line: New non-empty subject line.
            from_name: New non-empty sender display name.
            reply_to: New reply-to address containing @.

        Returns:
            dict: the revised campaign with its unchanged campaign_source_code, new window,
            record_version, the superseded_schedules history and the handoff block.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        stale = self._check_version(campaign, expected_record_version)
        if stale is not None:
            return stale
        if campaign.status == "sent":
            run = self._send_run_for(campaign.campaign_reference)
            when = run.started_at if run is not None else campaign.updated_at
            return _refuse(
                "campaign_already_sent",
                f"campaign {campaign.campaign_reference} was sent at {when} and can no longer "
                f"be revised",
                "campaign_reference",
            )
        if campaign.status != "scheduled":
            return _refuse(
                "campaign_not_scheduled",
                f"campaign {campaign.campaign_reference} is {campaign.status}; only a scheduled, "
                f"unsent campaign can be revised",
                "campaign_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _refuse("invalid_reason", "reason must be a non-empty string", "reason")
        updates: Dict[str, object] = {}
        if performance_reference is not None:
            if not isinstance(performance_reference, str) or not performance_reference.strip():
                return _refuse(
                    "invalid_performance_reference",
                    "performance_reference must be a non-empty string",
                    "performance_reference",
                )
            listing = self._current_listing(performance_reference)
            if listing is None:
                return _refuse(
                    "listing_not_recorded",
                    f"no current Playbill listing read is recorded for {performance_reference}",
                    "performance_reference",
                )
            if listing.on_sale_state != "ON_SALE":
                return _refuse(
                    "listing_not_on_sale",
                    f"the current listing read for {performance_reference} is "
                    f"{listing.on_sale_state}; the campaign cannot target it",
                    "performance_reference",
                )
            updates["performance_reference"] = performance_reference
        new_start = send_window_start if send_window_start is not None else campaign.send_window_start
        new_end = send_window_end if send_window_end is not None else campaign.send_window_end
        if send_window_start is not None or send_window_end is not None:
            if new_start is None or new_end is None:
                return _refuse(
                    "invalid_send_window",
                    "the campaign has no window to keep; supply both send_window_start and "
                    "send_window_end",
                    "send_window_start",
                )
            window = self._check_window(new_start, new_end)
            if isinstance(window, dict):
                return window
            updates["send_window_start"] = new_start
            updates["send_window_end"] = new_end
        for name, value in (("subject_line", subject_line), ("from_name", from_name)):
            if value is None:
                continue
            if not isinstance(value, str) or not value.strip():
                return _refuse("invalid_field", f"{name} must be a non-empty string", name)
            updates[name] = value
        if reply_to is not None:
            if not isinstance(reply_to, str) or "@" not in reply_to:
                return _refuse(
                    "invalid_reply_to",
                    "reply_to must be an email address containing @",
                    "reply_to",
                )
            updates["reply_to"] = reply_to
        if not updates:
            return _refuse(
                "no_changes",
                "supply at least one of send_window_start, send_window_end, "
                "performance_reference, subject_line, from_name or reply_to",
                None,
            )
        history = list(campaign.superseded_schedules) + [
            SupersededSchedule(
                superseded_at=self._now(),
                reason=reason,
                previous_send_window_start=campaign.send_window_start,
                previous_send_window_end=campaign.send_window_end,
                previous_performance_reference=campaign.performance_reference,
                previous_subject_line=campaign.subject_line,
            )
        ]
        updates["superseded_schedules"] = history
        updates["record_version"] = campaign.record_version + 1
        updates["updated_at"] = self._now()
        updated = campaign.model_copy(update=updates)
        self.config.campaigns[updated.campaign_reference] = updated
        self._append_event(
            updated.campaign_reference,
            "REVISED",
            {
                "reason": reason,
                "previous_performance_reference": campaign.performance_reference,
                "performance_reference": updated.performance_reference,
                "previous_send_window_start": campaign.send_window_start,
                "previous_send_window_end": campaign.send_window_end,
                "send_window_start": updated.send_window_start,
                "send_window_end": updated.send_window_end,
            },
            "scheduled",
            "scheduled",
        )
        payload = self._campaign_dict(updated)
        payload["handoff"] = self._handoff(updated)
        return payload

    @tool
    def cancel_campaign(
        self, campaign_reference: str, expected_record_version: int, reason: str
    ) -> dict:
        """Cancel a draft or scheduled, unsent campaign and retire its source code.

        A retired source code stays readable on the record but is never reissued, and no
        reconciliation can ever be recorded against it. A sent campaign is terminal and
        cannot be cancelled.

        Args:
            campaign_reference: Draft or scheduled campaign to cancel.
            expected_record_version: The record_version the caller read; a stale value is refused.
            reason: Stated reason for cancelling; stored on the record and in the event trail.

        Returns:
            dict: campaign_reference, status cancelled, the retired campaign_source_code (or
            null), cancelled_at, cancel_reason, record_version and reconciliation_allowed false.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        stale = self._check_version(campaign, expected_record_version)
        if stale is not None:
            return stale
        if campaign.status == "sent":
            return _refuse(
                "campaign_already_sent",
                f"campaign {campaign.campaign_reference} was sent; a sent campaign is terminal "
                f"and cannot be cancelled",
                "campaign_reference",
            )
        if campaign.status == "cancelled":
            return _refuse(
                "campaign_already_cancelled",
                f"campaign {campaign.campaign_reference} was already cancelled at "
                f"{campaign.cancelled_at}",
                "campaign_reference",
            )
        if not isinstance(reason, str) or not reason.strip():
            return _refuse("invalid_reason", "reason must be a non-empty string", "reason")
        from_status = campaign.status
        updated = campaign.model_copy(
            update={
                "status": "cancelled",
                "cancelled_at": self._now(),
                "cancel_reason": reason,
                "record_version": campaign.record_version + 1,
                "updated_at": self._now(),
            }
        )
        self.config.campaigns[updated.campaign_reference] = updated
        self._append_event(
            updated.campaign_reference,
            "CANCELLED",
            {
                "reason": reason,
                "campaign_source_code": updated.campaign_source_code,
                "source_code_retired": updated.campaign_source_code is not None,
            },
            from_status,
            "cancelled",
        )
        return {
            "campaign_reference": updated.campaign_reference,
            "status": updated.status,
            "performance_reference": updated.performance_reference,
            "campaign_source_code": updated.campaign_source_code,
            "source_code_retired": updated.campaign_source_code is not None,
            "cancelled_at": updated.cancelled_at,
            "cancel_reason": updated.cancel_reason,
            "record_version": updated.record_version,
            "send": None,
            "reconciliation_allowed": False,
        }

    def _derive_outcome(self, row: SnapshotRecipient):
        types = list(row.restriction_types)
        ids = list(row.restriction_ids)
        for target in ("STAFF_DO_NOT_CONTACT", "LEGAL_HOLD"):
            if target in types:
                responsible = [
                    ids[i] for i, t in enumerate(types) if t in ("STAFF_DO_NOT_CONTACT", "LEGAL_HOLD")
                ]
                return "SUPPRESSED_DO_NOT_CONTACT", target, responsible
        if "PATRON_OPT_OUT" in types:
            responsible = [ids[i] for i, t in enumerate(types) if t == "PATRON_OPT_OUT"]
            return "SUPPRESSED_OPT_OUT", "PATRON_OPT_OUT", responsible
        if row.consent_status == "DECLINED":
            return "SUPPRESSED_NO_CONSENT", "CONSENT_DECLINED", []
        if row.consent_status != "GRANTED":
            return "SUPPRESSED_NO_CONSENT", "CONSENT_ABSENT", []
        if not row.destination_present or not row.destination or not row.destination.strip():
            return "SUPPRESSED_MISSING_DESTINATION", "NO_DESTINATION", []
        if row.contactable:
            return "SENT", None, []
        for reason in row.suppression_reasons:
            if reason == "PATRON_OPT_OUT":
                return "SUPPRESSED_OPT_OUT", reason, []
            if reason in ("STAFF_DO_NOT_CONTACT", "LEGAL_HOLD"):
                return "SUPPRESSED_DO_NOT_CONTACT", reason, []
            if reason in ("CONSENT_DECLINED", "CONSENT_ABSENT"):
                return "SUPPRESSED_NO_CONSENT", reason, []
            if reason == "NO_DESTINATION":
                return "SUPPRESSED_MISSING_DESTINATION", reason, []
        return "SUPPRESSED_NO_CONSENT", "CONSENT_ABSENT", []

    @tool
    def send_campaign(self, campaign_reference: str, expected_record_version: int) -> dict:
        """Run the campaign's one send inside its window and account for every recipient.

        The send binds the campaign's latest audience snapshot version, so a household that
        opted out or was flagged after scheduling appears as a suppression instead of being
        dropped. Exactly one result is recorded per snapshot recipient, and the campaign moves
        to sent, which is terminal.

        Args:
            campaign_reference: Scheduled campaign to send; the current instant must be inside
                its half-open send window.
            expected_record_version: The record_version the caller read; a stale value is refused.

        Returns:
            dict: the send run with send_reference, bound snapshot reference and version,
            total_recipients, per-outcome counts, sent/suppressed/bounced counts, the campaign
            status and the handoff block. Read get_send_report for per-recipient rows.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        stale = self._check_version(campaign, expected_record_version)
        if stale is not None:
            return stale
        if campaign.status == "sent" or self._send_run_for(campaign.campaign_reference) is not None:
            run = self._send_run_for(campaign.campaign_reference)
            when = run.started_at if run is not None else campaign.updated_at
            return _refuse(
                "campaign_already_sent",
                f"campaign {campaign.campaign_reference} already has its one send run from {when}",
                "campaign_reference",
            )
        if campaign.status != "scheduled":
            return _refuse(
                "campaign_not_scheduled",
                f"campaign {campaign.campaign_reference} is {campaign.status}; only a scheduled "
                f"campaign can be sent",
                "campaign_reference",
            )
        start = parse_instant(campaign.send_window_start or "")
        end = parse_instant(campaign.send_window_end or "")
        if start is None or end is None:
            return _refuse(
                "invalid_send_window",
                f"campaign {campaign.campaign_reference} has no usable send window; revise it first",
                "send_window_start",
            )
        now = self._now_dt()
        if now < start or now >= end:
            return _refuse(
                "outside_send_window",
                f"the current instant {self._now()} is not inside "
                f"[{campaign.send_window_start}, {campaign.send_window_end}); "
                f"revise_scheduled_campaign to a future window",
                "send_window_end",
            )
        snapshot = self._latest_snapshot(campaign.campaign_reference)
        if snapshot is None:
            return _refuse(
                "no_audience_snapshot",
                f"campaign {campaign.campaign_reference} has no audience snapshot; record one "
                f"before sending",
                "campaign_reference",
            )
        send_reference = self._alloc("send_seq", "SND-", 4, self.config.send_runs)
        results: List[SendResult] = []
        for row in snapshot.recipients:
            outcome, reason, responsible = self._derive_outcome(row)
            reference = self._alloc("result_seq", "SRT-", 5, self.config.send_results)
            results.append(
                SendResult(
                    result_reference=reference,
                    send_reference=send_reference,
                    campaign_reference=campaign.campaign_reference,
                    household_reference=row.household_reference,
                    channel_code=row.channel_code,
                    destination=row.destination,
                    outcome=outcome,
                    reason_code=reason,
                    responsible_restriction_ids=responsible,
                    consent_version_id=row.consent_version_id,
                    recorded_at=self._now(),
                    is_current=True,
                )
            )
        run = SendRun(
            send_reference=send_reference,
            campaign_reference=campaign.campaign_reference,
            campaign_source_code=campaign.campaign_source_code or "",
            bound_snapshot_reference=snapshot.snapshot_reference,
            bound_snapshot_version=snapshot.version,
            window_start=campaign.send_window_start or "",
            window_end=campaign.send_window_end or "",
            started_at=self._now(),
            total_recipients=len(results),
        )
        for result in results:
            self.config.send_results[result.result_reference] = result
        self.config.send_runs[send_reference] = run
        run = self._recompute_counts(run)
        updated = campaign.model_copy(
            update={
                "status": "sent",
                "record_version": campaign.record_version + 1,
                "updated_at": self._now(),
            }
        )
        self.config.campaigns[updated.campaign_reference] = updated
        self._append_event(
            updated.campaign_reference,
            "SENT",
            {
                "send_reference": send_reference,
                "campaign_source_code": run.campaign_source_code,
                "snapshot_reference": snapshot.snapshot_reference,
                "snapshot_version": snapshot.version,
                "total_recipients": run.total_recipients,
                "sent_count": run.sent_count,
                "suppressed_count": run.suppressed_count,
                "bounced_count": run.bounced_count,
            },
            "scheduled",
            "sent",
        )
        return {
            "send_reference": run.send_reference,
            "campaign_reference": run.campaign_reference,
            "campaign_source_code": run.campaign_source_code,
            "bound_snapshot_reference": run.bound_snapshot_reference,
            "bound_snapshot_version": run.bound_snapshot_version,
            "window_start": run.window_start,
            "window_end": run.window_end,
            "started_at": run.started_at,
            "total_recipients": run.total_recipients,
            "counts": run.counts.model_dump(),
            "sent_count": run.sent_count,
            "suppressed_count": run.suppressed_count,
            "bounced_count": run.bounced_count,
            "campaign_status": updated.status,
            "record_version": updated.record_version,
            "handoff": self._handoff(updated),
        }

    @tool
    def record_send_result(
        self,
        campaign_reference: str,
        household_reference: str,
        outcome: Literal[
            "SENT",
            "SUPPRESSED_OPT_OUT",
            "SUPPRESSED_DO_NOT_CONTACT",
            "SUPPRESSED_NO_CONSENT",
            "SUPPRESSED_MISSING_DESTINATION",
            "BOUNCED",
        ],
        correction_reason: str,
        reason_code: Optional[
            Literal[
                "PATRON_OPT_OUT",
                "STAFF_DO_NOT_CONTACT",
                "LEGAL_HOLD",
                "CONSENT_DECLINED",
                "CONSENT_ABSENT",
                "NO_DESTINATION",
                "HARD_BOUNCE",
                "ADDRESS_REJECTED",
                "MAILBOX_FULL",
            ]
        ] = None,
        evidence_reference: Optional[str] = None,
        fresh_consent_version_id: Optional[str] = None,
        responsible_restriction_ids: Optional[List[str]] = None,
    ) -> dict:
        """Record a bounce or correct a mis-recorded result on a sent campaign.

        The household's current result becomes historical and a new current row is created,
        keeping exactly one live result per recipient. Turning a suppression into SENT needs a
        cited fresh PatronBook consent version.

        Args:
            campaign_reference: Sent campaign whose result is being corrected.
            household_reference: Household whose current result is replaced; it must be in the
                send's bound snapshot version.
            outcome: New outcome code from the send outcome catalogue.
            correction_reason: Why the previous result was wrong or superseded.
            reason_code: Reason for the outcome; omit for SENT. Must belong to that outcome.
            evidence_reference: Identifier of the evidence relied on, e.g. a bounce report.
            fresh_consent_version_id: PatronBook consent version required when a suppression
                is corrected to SENT.
            responsible_restriction_ids: PatronBook restriction ids behind a suppression;
                empty for SENT and BOUNCED.

        Returns:
            dict: the new current result row plus the recomputed send counts (total_recipients,
            per-outcome counts, sent/suppressed/bounced and correction counts).
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        run = self._send_run_for(campaign.campaign_reference)
        if run is None:
            return _refuse(
                "campaign_not_sent",
                f"campaign {campaign.campaign_reference} has no send run; there is nothing to "
                f"correct",
                "campaign_reference",
            )
        snapshot = self.config.audience_snapshots.get(
            f"{run.bound_snapshot_reference}#{run.bound_snapshot_version}"
        )
        if snapshot is None:
            return _refuse(
                "bound_snapshot_missing",
                f"send {run.send_reference} names snapshot "
                f"{run.bound_snapshot_reference} version {run.bound_snapshot_version}, which is "
                f"not recorded",
                "campaign_reference",
            )
        row = next(
            (
                r
                for r in snapshot.recipients
                if r.household_reference == household_reference
            ),
            None,
        )
        if row is None:
            return _refuse(
                "household_not_in_snapshot",
                f"{household_reference} is not in snapshot version {snapshot.version} bound by "
                f"send {run.send_reference}",
                "household_reference",
            )
        current = next(
            (
                r
                for r in self.config.send_results.values()
                if r.send_reference == run.send_reference
                and r.household_reference == household_reference
                and r.is_current
            ),
            None,
        )
        if current is None:
            return _refuse(
                "current_result_missing",
                f"send {run.send_reference} has no current result for {household_reference}",
                "household_reference",
            )
        if outcome not in SEND_OUTCOMES:
            return _refuse(
                "invalid_outcome",
                f"outcome {outcome!r} is not one of {list(SEND_OUTCOMES)}",
                "outcome",
            )
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            return _refuse(
                "missing_correction_reason",
                "correction_reason must be a non-empty string",
                "correction_reason",
            )
        allowed = OUTCOME_REASON_CODES[outcome]
        if outcome == "SENT":
            if reason_code is not None:
                return _refuse(
                    "reason_not_allowed",
                    "reason_code must be omitted for outcome SENT",
                    "reason_code",
                )
        else:
            if reason_code is None:
                return _refuse(
                    "missing_reason_code",
                    f"outcome {outcome} requires reason_code from {allowed}",
                    "reason_code",
                )
            if reason_code not in allowed:
                return _refuse(
                    "reason_not_allowed",
                    f"reason_code {reason_code!r} does not belong to outcome {outcome}; use "
                    f"one of {allowed}",
                    "reason_code",
                )
        consent_version = current.consent_version_id
        if outcome == "SENT" and current.outcome != "SENT":
            if not isinstance(fresh_consent_version_id, str) or not fresh_consent_version_id.strip():
                return _refuse(
                    "missing_fresh_consent",
                    f"correcting {household_reference} from {current.outcome} to SENT requires a "
                    f"cited fresh PatronBook consent version",
                    "fresh_consent_version_id",
                )
            consent_version = fresh_consent_version_id
        elif fresh_consent_version_id is not None:
            if not isinstance(fresh_consent_version_id, str) or not fresh_consent_version_id.strip():
                return _refuse(
                    "invalid_fresh_consent",
                    "fresh_consent_version_id must be a non-empty string",
                    "fresh_consent_version_id",
                )
            consent_version = fresh_consent_version_id
        if responsible_restriction_ids is None:
            responsible: List[str] = []
        else:
            if not isinstance(responsible_restriction_ids, list) or not all(
                isinstance(v, str) and v.strip() for v in responsible_restriction_ids
            ):
                return _refuse(
                    "invalid_restriction_ids",
                    "responsible_restriction_ids must be an array of identifiers",
                    "responsible_restriction_ids",
                )
            responsible = list(responsible_restriction_ids)
        if outcome in ("SENT", "BOUNCED") and responsible:
            return _refuse(
                "restriction_ids_not_allowed",
                f"outcome {outcome} cannot name responsible restriction ids",
                "responsible_restriction_ids",
            )
        if evidence_reference is not None and (
            not isinstance(evidence_reference, str) or not evidence_reference.strip()
        ):
            return _refuse(
                "invalid_evidence_reference",
                "evidence_reference must be a non-empty string when supplied",
                "evidence_reference",
            )
        reference = self._alloc("result_seq", "SRT-", 5, self.config.send_results)
        new_result = SendResult(
            result_reference=reference,
            send_reference=run.send_reference,
            campaign_reference=campaign.campaign_reference,
            household_reference=household_reference,
            channel_code=current.channel_code,
            destination=current.destination,
            outcome=outcome,
            reason_code=reason_code,
            responsible_restriction_ids=responsible,
            consent_version_id=consent_version,
            evidence_reference=evidence_reference,
            recorded_at=self._now(),
            is_current=True,
            supersedes_result_reference=current.result_reference,
            correction_reason=correction_reason,
        )
        superseded = current.model_copy(update={"is_current": False})
        self.config.send_results[current.result_reference] = superseded
        self.config.send_results[reference] = new_result
        run = self._recompute_counts(run)
        self.config.send_runs[run.send_reference] = run
        campaign = self.config.campaigns[campaign.campaign_reference].model_copy(
            update={"updated_at": self._now()}
        )
        self.config.campaigns[campaign.campaign_reference] = campaign
        self._append_event(
            campaign.campaign_reference,
            "RESULT_CORRECTED",
            {
                "household_reference": household_reference,
                "supersedes_result_reference": current.result_reference,
                "result_reference": reference,
                "outcome": outcome,
                "reason_code": reason_code,
                "reason": correction_reason,
            },
            "sent",
            "sent",
        )
        return {
            "result": new_result.model_dump(),
            "send_counts": {
                "total_recipients": run.total_recipients,
                "counts": run.counts.model_dump(),
                "sent_count": run.sent_count,
                "suppressed_count": run.suppressed_count,
                "bounced_count": run.bounced_count,
                "correction_count": run.correction_count,
            },
        }

    @tool
    def get_send_report(
        self,
        campaign_reference: str,
        outcome: Optional[
            Literal[
                "SENT",
                "SUPPRESSED_OPT_OUT",
                "SUPPRESSED_DO_NOT_CONTACT",
                "SUPPRESSED_NO_CONSENT",
                "SUPPRESSED_MISSING_DESTINATION",
                "BOUNCED",
            ]
        ] = None,
        include_superseded: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the send report that proves every snapshot recipient is accounted for.

        Args:
            campaign_reference: Sent campaign to report on.
            outcome: Optional outcome filter from the send outcome catalogue.
            include_superseded: True also returns replaced result rows marked is_current false;
                default false returns only the current result per recipient.
            limit: Page size from 1 to 200, default 50.
            offset: Rows to skip, default 0.

        Returns:
            dict: the send header with bound snapshot reference and version, counts,
            suppression_totals by reason over current results, and a page of results with
            total_items, count and offset.
        """
        page = self._page(limit, offset, 200)
        if isinstance(page, dict):
            return page
        limit, offset = page
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        run = self._send_run_for(campaign.campaign_reference)
        if run is None:
            return _refuse(
                "campaign_not_sent",
                f"campaign {campaign.campaign_reference} has no send run; there is no report",
                "campaign_reference",
            )
        if outcome is not None and outcome not in SEND_OUTCOMES:
            return _refuse(
                "invalid_outcome",
                f"outcome {outcome!r} is not one of {list(SEND_OUTCOMES)}",
                "outcome",
            )
        if not isinstance(include_superseded, bool):
            return _refuse(
                "invalid_include_superseded",
                "include_superseded must be a boolean",
                "include_superseded",
            )
        all_rows = [
            result
            for result in self.config.send_results.values()
            if result.send_reference == run.send_reference
        ]
        all_rows.sort(key=lambda r: (r.household_reference, r.result_reference))
        current_rows = [r for r in all_rows if r.is_current]
        suppression_totals: Dict[str, int] = {}
        for result in current_rows:
            if result.reason_code is not None and result.outcome.startswith("SUPPRESSED_"):
                suppression_totals[result.reason_code] = (
                    suppression_totals.get(result.reason_code, 0) + 1
                )
        rows = all_rows if include_superseded else current_rows
        if outcome is not None:
            rows = [r for r in rows if r.outcome == outcome]
        window = rows[offset : offset + limit]
        return {
            "send_reference": run.send_reference,
            "campaign_reference": run.campaign_reference,
            "campaign_source_code": run.campaign_source_code,
            "bound_snapshot_reference": run.bound_snapshot_reference,
            "bound_snapshot_version": run.bound_snapshot_version,
            "window_start": run.window_start,
            "window_end": run.window_end,
            "started_at": run.started_at,
            "total_recipients": run.total_recipients,
            "counts": run.counts.model_dump(),
            "sent_count": run.sent_count,
            "suppressed_count": run.suppressed_count,
            "bounced_count": run.bounced_count,
            "correction_count": run.correction_count,
            "suppression_totals": {
                key: suppression_totals[key]
                for key in SUPPRESSION_REASON_CODES
                if key in suppression_totals
            },
            "results": [row.model_dump() for row in window],
            "total_items": len(rows),
            "count": len(window),
            "offset": offset,
        }

    def _reconciliation_chain(self, campaign_reference: str) -> List[CampaignReconciliation]:
        chain = [
            rec
            for rec in self.config.reconciliations.values()
            if rec.campaign_reference == campaign_reference
        ]
        chain.sort(key=lambda r: (r.version, r.created_at, r.reconciliation_reference))
        return chain

    def _order_state_rank(self, state: str) -> int:
        return {"open": 0, "paid": 1, "exchanged": 2, "refunded": 2, "void": 2}[state]

    @tool
    def record_reconciliation(
        self,
        campaign_reference: str,
        read_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        order_rows: List[OrderRowInput],
        reconciliation_reference: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Store the TicketWindow attribution read for a sent campaign's source code.

        The read is a transcription: it cannot drop an order from an earlier version, re-total
        one, or move an order's state backwards. Gross USD stays gross of refunds, with
        refunded and exchanged amounts counted separately, and every version stays readable.

        Args:
            campaign_reference: Sent campaign whose source code was read at TicketWindow.
            read_at: TicketWindow as-of instant of the read; not before the send ran and not
                after the current instant.
            order_rows: Attributed orders as TicketWindow reported them, each with
                order_reference, performance_reference, total_usd, order_state (open, paid,
                exchanged, refunded or void) and placed_at. Pass an empty array for no orders.
            reconciliation_reference: Existing chain REC-#### of this campaign to append to;
                omit to start the chain at version 1.
            correction_reason: Why this read supersedes the previous version; required when
                reconciliation_reference is supplied.

        Returns:
            dict: the stored version with its order rows, attributed_order_count,
            gross_attributed_usd, refunded and exchanged counts and amounts, open_order_count,
            supersedes_version and created_at.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        run = self._send_run_for(campaign.campaign_reference)
        if campaign.status != "sent" or run is None:
            return _refuse(
                "campaign_not_sent",
                f"campaign {campaign.campaign_reference} is {campaign.status} and was never "
                f"sent; there are no attributable orders",
                "campaign_reference",
            )
        read_instant = parse_instant(read_at)
        if read_instant is None:
            return _refuse(
                "invalid_instant",
                f"read_at {read_at!r} is not an ISO-8601 instant with an offset",
                "read_at",
            )
        send_instant = parse_instant(run.started_at)
        if send_instant is not None and read_instant < send_instant:
            return _refuse(
                "read_before_send",
                f"read_at {read_at} is before the send ran at {run.started_at}; a read cannot "
                f"precede the send it attributes",
                "read_at",
            )
        if read_instant > self._now_dt():
            return _refuse(
                "future_read_at",
                f"read_at {read_at} is after the current instant {self._now()}",
                "read_at",
            )
        if not isinstance(order_rows, list):
            return _refuse(
                "invalid_order_rows",
                "order_rows must be an array of attributed order objects",
                "order_rows",
            )
        issued_instant = parse_instant(campaign.source_code_issued_at or "")
        rows: List[OrderRow] = []
        seen: List[str] = []
        for index, raw in enumerate(order_rows):
            if not isinstance(raw, dict):
                return _refuse(
                    "invalid_order_row",
                    f"order_rows[{index}] must be an object",
                    "order_rows",
                )
            order_reference = raw.get("order_reference")
            if not isinstance(order_reference, str) or not order_reference.strip():
                return _refuse(
                    "invalid_order_reference",
                    f"order_rows[{index}].order_reference must be a non-empty string",
                    "order_rows",
                )
            if order_reference in seen:
                return _refuse(
                    "duplicate_order_reference",
                    f"order_rows repeats order_reference {order_reference}; each attributed "
                    f"order appears once per read",
                    "order_rows",
                )
            seen.append(order_reference)
            performance = raw.get("performance_reference")
            if not isinstance(performance, str) or not performance.strip():
                return _refuse(
                    "invalid_performance_reference",
                    f"order {order_reference} performance_reference must be a non-empty string",
                    "order_rows",
                )
            amount = money(raw.get("total_usd"))
            if amount is None:
                return _refuse(
                    "invalid_total_usd",
                    f"order {order_reference} total_usd must be a non-negative number with at "
                    f"most two decimals in USD",
                    "order_rows",
                )
            state = raw.get("order_state")
            if state not in ORDER_STATES:
                return _refuse(
                    "invalid_order_state",
                    f"order {order_reference} order_state {state!r} is not one of "
                    f"{list(ORDER_STATES)}",
                    "order_rows",
                )
            placed = parse_instant(raw.get("placed_at"))
            if placed is None:
                return _refuse(
                    "invalid_instant",
                    f"order {order_reference} placed_at is not an ISO-8601 instant with an offset",
                    "order_rows",
                )
            if issued_instant is not None and placed < issued_instant:
                return _refuse(
                    "order_before_source_code",
                    f"order {order_reference} was placed at {raw.get('placed_at')}, before the "
                    f"source code was issued at {campaign.source_code_issued_at}",
                    "order_rows",
                )
            if placed > read_instant:
                return _refuse(
                    "order_after_read_at",
                    f"order {order_reference} was placed at {raw.get('placed_at')}, after the "
                    f"read instant {read_at}",
                    "order_rows",
                )
            rows.append(
                OrderRow(
                    order_reference=order_reference,
                    performance_reference=performance,
                    total_usd=float(amount),
                    order_state=state,
                    placed_at=raw.get("placed_at"),
                )
            )
        chain: List[CampaignReconciliation] = []
        if reconciliation_reference is not None:
            if not isinstance(reconciliation_reference, str) or not reconciliation_reference:
                return _refuse(
                    "invalid_reconciliation_reference",
                    "reconciliation_reference must be a chain identifier REC-####",
                    "reconciliation_reference",
                )
            chain = [
                rec
                for rec in self._reconciliation_chain(campaign.campaign_reference)
                if rec.reconciliation_reference == reconciliation_reference
            ]
            if not chain:
                return _refuse(
                    "reconciliation_not_found",
                    f"campaign {campaign.campaign_reference} has no reconciliation chain "
                    f"{reconciliation_reference}",
                    "reconciliation_reference",
                )
            if not isinstance(correction_reason, str) or not correction_reason.strip():
                return _refuse(
                    "missing_correction_reason",
                    "a superseding reconciliation version requires correction_reason",
                    "correction_reason",
                )
            previous = chain[-1]
            previous_instant = parse_instant(previous.read_at)
            if previous_instant is not None and read_instant < previous_instant:
                return _refuse(
                    "out_of_order_read_at",
                    f"read_at {read_at} is earlier than the read it supersedes "
                    f"({previous.read_at})",
                    "read_at",
                )
            new_states = {row.order_reference: row for row in rows}
            for old_row in previous.order_rows:
                replacement = new_states.get(old_row.order_reference)
                if replacement is None:
                    return _refuse(
                        "order_dropped",
                        f"order {old_row.order_reference} appeared in version "
                        f"{previous.version} and must be restated in every later read",
                        "order_rows",
                    )
                if _dec(replacement.total_usd) != _dec(old_row.total_usd):
                    return _refuse(
                        "order_total_changed",
                        f"order {old_row.order_reference} total_usd must stay "
                        f"{old_row.total_usd} from version {previous.version}, got "
                        f"{replacement.total_usd}",
                        "order_rows",
                    )
                if self._order_state_rank(replacement.order_state) < self._order_state_rank(
                    old_row.order_state
                ):
                    return _refuse(
                        "order_state_backwards",
                        f"order {old_row.order_reference} cannot move from "
                        f"{old_row.order_state} back to {replacement.order_state}",
                        "order_rows",
                    )
                if (
                    old_row.order_state in TERMINAL_ORDER_STATES
                    and replacement.order_state != old_row.order_state
                ):
                    return _refuse(
                        "order_state_backwards",
                        f"order {old_row.order_reference} is already {old_row.order_state} in "
                        f"version {previous.version} and cannot become "
                        f"{replacement.order_state}",
                        "order_rows",
                    )
            version = previous.version + 1
            reference = reconciliation_reference
            supersedes = previous.version
        else:
            if correction_reason is not None:
                return _refuse(
                    "correction_reason_without_chain",
                    "correction_reason only applies when appending to an existing chain",
                    "correction_reason",
                )
            existing = self._reconciliation_chain(campaign.campaign_reference)
            if existing:
                return _refuse(
                    "reconciliation_chain_exists",
                    f"campaign {campaign.campaign_reference} already has reconciliation chain "
                    f"{existing[-1].reconciliation_reference}; append a version with "
                    f"reconciliation_reference and correction_reason",
                    "reconciliation_reference",
                )
            reference = self._alloc(
                "reconciliation_seq",
                "REC-",
                4,
                {rec.reconciliation_reference for rec in self.config.reconciliations.values()},
            )
            version = 1
            supersedes = None
        gross = Decimal("0")
        refunded = Decimal("0")
        refunded_count = 0
        exchanged_count = 0
        open_count = 0
        for row in rows:
            amount = _dec(row.total_usd)
            gross += amount
            if row.order_state == "refunded":
                refunded += amount
                refunded_count += 1
            elif row.order_state == "exchanged":
                exchanged_count += 1
            elif row.order_state in ("open", "paid"):
                open_count += 1
        record = CampaignReconciliation(
            reconciliation_reference=reference,
            version=version,
            campaign_reference=campaign.campaign_reference,
            campaign_source_code=campaign.campaign_source_code or "",
            read_at=read_at,
            order_rows=rows,
            attributed_order_count=len(rows),
            gross_attributed_usd=float(gross),
            refunded_order_count=refunded_count,
            refunded_usd=float(refunded),
            exchanged_order_count=exchanged_count,
            open_order_count=open_count,
            supersedes_version=supersedes,
            correction_reason=correction_reason,
            created_at=self._now(),
        )
        self.config.reconciliations[f"{reference}#{version}"] = record
        self._append_event(
            campaign.campaign_reference,
            "RECONCILED",
            {
                "reconciliation_reference": reference,
                "version": version,
                "read_at": read_at,
                "attributed_order_count": len(rows),
                "gross_attributed_usd": float(gross),
                "refunded_order_count": refunded_count,
                "exchanged_order_count": exchanged_count,
                "open_order_count": open_count,
            },
            "sent",
            "sent",
        )
        payload = record.model_dump()
        payload["state_counts"] = self._state_counts(record)
        payload["versions"] = self._reconciliation_chain_summary(reference)
        return payload

    def _state_counts(self, record: CampaignReconciliation) -> Dict[str, int]:
        counts = {state: 0 for state in ORDER_STATES}
        for row in record.order_rows:
            counts[row.order_state] = counts.get(row.order_state, 0) + 1
        return counts

    def _reconciliation_chain_summary(self, reference: str) -> List[dict]:
        chain = sorted(
            (
                rec
                for rec in self.config.reconciliations.values()
                if rec.reconciliation_reference == reference
            ),
            key=lambda r: r.version,
        )
        return [
            {
                "version": rec.version,
                "read_at": rec.read_at,
                "attributed_order_count": rec.attributed_order_count,
                "gross_attributed_usd": rec.gross_attributed_usd,
                "refunded_order_count": rec.refunded_order_count,
                "exchanged_order_count": rec.exchanged_order_count,
                "open_order_count": rec.open_order_count,
            }
            for rec in chain
        ]

    @tool
    def get_reconciliation(
        self,
        campaign_reference: str,
        reconciliation_reference: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """Read a stored reconciliation version with its order rows, totals and chain history.

        Args:
            campaign_reference: Sent campaign whose reconciliation is read.
            reconciliation_reference: Specific chain REC-####; omit for the campaign's chain.
            version: Version to read; omit for the latest version of that chain.

        Returns:
            dict: the version with order_rows, every total, state_counts, supersedes_version,
            correction_reason, is_latest and the versions list summarising the chain.
        """
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        chain = self._reconciliation_chain(campaign.campaign_reference)
        if reconciliation_reference is not None:
            chain = [
                rec for rec in chain if rec.reconciliation_reference == reconciliation_reference
            ]
        if not chain:
            if reconciliation_reference is not None:
                return _refuse(
                    "reconciliation_not_found",
                    f"campaign {campaign.campaign_reference} has no reconciliation chain "
                    f"{reconciliation_reference}",
                    "reconciliation_reference",
                )
            return _refuse(
                "reconciliation_not_found",
                f"campaign {campaign.campaign_reference} has no reconciliation",
                "campaign_reference",
            )
        if version is None:
            chosen = chain[-1]
        else:
            if isinstance(version, bool) or not isinstance(version, int):
                return _refuse("invalid_version", "version must be an integer", "version")
            matches = [rec for rec in chain if rec.version == version]
            if not matches:
                return _refuse(
                    "reconciliation_version_not_found",
                    f"reconciliation {chain[0].reconciliation_reference} has no version {version}",
                    "version",
                )
            chosen = matches[0]
        payload = chosen.model_dump()
        payload["state_counts"] = self._state_counts(chosen)
        payload["versions"] = self._reconciliation_chain_summary(
            chosen.reconciliation_reference
        )
        payload["is_latest"] = chosen.version == chain[-1].version
        return payload

    @tool
    def list_campaign_events(
        self,
        campaign_reference: str,
        action: Optional[
            Literal[
                "DRAFT_CREATED",
                "DRAFT_UPDATED",
                "SNAPSHOT_RECORDED",
                "SCHEDULED",
                "REVISED",
                "CANCELLED",
                "SENT",
                "RESULT_CORRECTED",
                "RECONCILED",
            ]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only audit trail for one campaign, oldest first.

        Args:
            campaign_reference: Campaign whose trail is read.
            action: Optional action filter from the event action catalogue.
            limit: Page size from 1 to 200, default 50.
            offset: Rows to skip, default 0.

        Returns:
            dict: events with event_reference, action, detail, from_status, to_status and the
            recorded instant, plus total_items, count and offset.
        """
        page = self._page(limit, offset, 200)
        if isinstance(page, dict):
            return page
        limit, offset = page
        campaign = self._campaign_for(campaign_reference)
        if isinstance(campaign, dict):
            return campaign
        if action is not None and action not in EVENT_ACTIONS:
            return _refuse(
                "invalid_action",
                f"action {action!r} is not one of {list(EVENT_ACTIONS)}",
                "action",
            )
        rows = [
            event
            for event in self.config.campaign_events.values()
            if event.campaign_reference == campaign.campaign_reference
            and (action is None or event.action == action)
        ]
        rows.sort(key=lambda e: e.event_reference)
        window = rows[offset : offset + limit]
        return {
            "events": [event.model_dump() for event in window],
            "total_items": len(rows),
            "count": len(window),
            "offset": offset,
        }

    # ---- tools appended below ----

TOOL_CLASS = CampaignDesk

DATABASE_SCHEMA = [
    SupersededSchedule,
    Campaign,
    ListingReference,
    SnapshotCriteria,
    SnapshotRecipient,
    AudienceSnapshot,
    OutcomeCounts,
    SendRun,
    SendResult,
    OrderRow,
    CampaignReconciliation,
    CampaignEvent,
    CampaignDeskState,
]
