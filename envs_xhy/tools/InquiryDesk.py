"""InquiryDesk: the intake coordinator's lead-qualification console at Northlight Studio."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

STUDIO_TZ = ZoneInfo("America/New_York")
ACTOR = "Intake Coordinator"
CURRENT_TIME_DEFAULT = "2026-07-20T14:00:00+00:00"

JsonValue = Union[str, int, float, bool, None, List["JsonValue"], Dict[str, "JsonValue"]]

PROJECT_TYPES: List[Tuple[str, str]] = [
    ("brand_identity", "Brand identity"),
    ("website", "Website design & build"),
    ("packaging", "Packaging"),
    ("campaign", "Marketing campaign"),
    ("print_collateral", "Print collateral"),
    ("motion", "Motion & video"),
]
PROJECT_TYPE_CODES: List[str] = [code for code, _ in PROJECT_TYPES]

BUDGET_BANDS: List[Tuple[str, str, int, Optional[int]]] = [
    ("b1", "Under $5,000", 0, 4999),
    ("b2", "$5,000 - $9,999", 5000, 9999),
    ("b3", "$10,000 - $24,999", 10000, 24999),
    ("b4", "$25,000 - $49,999", 25000, 49999),
    ("b5", "$50,000+", 50000, None),
]
BAND_RANGES: Dict[str, Tuple[int, Optional[int]]] = {code: (lo, hi) for code, _, lo, hi in BUDGET_BANDS}

SOURCE_CHANNELS: List[str] = ["Web", "Phone Inquiry", "Partner Referral", "Social", "Walk-in", "Repeat Client"]
DECLINE_REASONS: List[str] = [
    "budget_below_minimum",
    "out_of_scope",
    "timeline_infeasible",
    "no_response",
    "not_a_fit",
    "client_withdrew",
    "duplicate_inquiry",
]
VOID_REASONS: List[str] = ["duplicate", "spam", "created_in_error"]
INQUIRY_STATUSES: List[str] = ["new", "qualified", "declined", "voided"]

ProjectTypeCode = Literal["brand_identity", "website", "packaging", "campaign", "print_collateral", "motion"]
BudgetBandCode = Literal["b1", "b2", "b3", "b4", "b5"]
SourceChannel = Literal["Web", "Phone Inquiry", "Partner Referral", "Social", "Walk-in", "Repeat Client"]
DeclineReasonCode = Literal[
    "budget_below_minimum",
    "out_of_scope",
    "timeline_infeasible",
    "no_response",
    "not_a_fit",
    "client_withdrew",
    "duplicate_inquiry",
]
VoidReasonCode = Literal["duplicate", "spam", "created_in_error"]
InquiryStatus = Literal["new", "qualified", "declined", "voided"]
CheckMethod = Literal["phone", "email", "in_person"]
CheckOutcome = Literal["reached", "no_answer", "left_message", "bounced"]
SummaryState = Literal["current", "superseded"]
EventType = Literal[
    "logged",
    "contact_checked",
    "qualified",
    "declined",
    "corrected",
    "reopened",
    "voided",
    "summary_superseded",
]


class _Refusal(Exception):
    """Internal carrier for a controlled refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra: JsonValue) -> None:
        super().__init__(message)
        error: Dict[str, JsonValue] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        error.update(extra)
        self.payload: Dict[str, JsonValue] = {"success": False, "error": error}


def _parse_instant(value: str) -> datetime:
    text = (value or "").strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("instant must include a UTC offset")
    return dt


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _utc_z(stored: Optional[str]) -> Optional[str]:
    if stored is None:
        return None
    try:
        dt = _parse_instant(stored)
    except ValueError:
        return stored
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_iso(stored: Optional[str]) -> Optional[str]:
    if stored is None:
        return None
    try:
        dt = _parse_instant(stored)
    except ValueError:
        return stored
    return dt.astimezone(STUDIO_TZ).isoformat()


def _parse_date(value: str) -> date:
    parsed = datetime.strptime(value, "%Y-%m-%d").date()
    if parsed.isoformat() != value:
        raise ValueError("date must be written YYYY-MM-DD")
    return parsed


def _norm_email(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    return value.strip().lower()


def _norm_phone(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    digits = re.sub(r"\D", "", value)
    if not digits:
        return value.strip()
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return "+" + digits


def _blank(value: Optional[str]) -> bool:
    return value is None or not value.strip()


def _id_seq(value: str) -> int:
    match = re.search(r"(\d+)$", value or "")
    return int(match.group(1)) if match else 0


class ContactBlock(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None


class FieldChange(BaseModel):
    field: str
    prior: Optional[str] = None
    new: Optional[str] = None


class EventDetail(BaseModel):
    status: Optional[str] = None
    reason: Optional[str] = None
    changes: List[FieldChange] = Field(default_factory=list)
    check_id: Optional[str] = None
    method: Optional[str] = None
    outcome: Optional[str] = None
    summary_version: Optional[int] = None
    superseded_version: Optional[int] = None
    decline_reason_code: Optional[str] = None
    prior_decline_reason_code: Optional[str] = None
    void_reason_code: Optional[str] = None
    note: Optional[str] = None


class Inquiry(BaseModel):
    inquiry_reference: str = Field(description="INQ-<studio-local year>-<4 digits> allocated at logging.")
    business_name: Optional[str] = Field(default=None, description="Business the inquiry came from.")
    contact_first_name: Optional[str] = None
    contact_last_name: Optional[str] = None
    contact_email: Optional[str] = Field(default=None, description="Trimmed lowercase email.")
    contact_phone: Optional[str] = Field(default=None, description="Digits with a leading +1 for US numbers.")
    website: Optional[str] = None
    source_channel: SourceChannel
    project_type_code: Optional[ProjectTypeCode] = None
    budget_band_code: Optional[BudgetBandCode] = None
    desired_launch_date: Optional[str] = Field(default=None, description="Date-only studio-local launch target.")
    received_at: str = Field(description="UTC instant the inquiry arrived.")
    logged_at: str = Field(description="UTC instant the inquiry was logged.")
    notes: Optional[str] = None
    status: InquiryStatus = "new"
    qualified_at: Optional[str] = None
    qualified_by: Optional[str] = None
    summary_version: int = 0
    decline_reason_code: Optional[DeclineReasonCode] = None
    decline_note: Optional[str] = None
    void_reason_code: Optional[VoidReasonCode] = None
    void_note: Optional[str] = None
    created_at: str
    updated_at: str


class Draft(BaseModel):
    draft_id: str
    business_name: Optional[str] = None
    contact_first_name: Optional[str] = None
    contact_last_name: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    website: Optional[str] = None
    source_channel: Optional[SourceChannel] = None
    project_type_code: Optional[ProjectTypeCode] = None
    budget_band_code: Optional[BudgetBandCode] = None
    desired_launch_date: Optional[str] = None
    received_at: Optional[str] = None
    notes: Optional[str] = None
    created_at: str
    updated_at: str


class ContactCheck(BaseModel):
    check_id: str = Field(description="CC-<4 digits>, sequential across all inquiries.")
    inquiry_reference: str
    method: CheckMethod
    outcome: CheckOutcome
    checked_at: str
    contact_snapshot: ContactBlock
    note: Optional[str] = None
    recorded_by: str = ACTOR


class QualifiedSummary(BaseModel):
    inquiry_reference: str
    summary_version: int
    state: SummaryState
    business_name: Optional[str] = None
    contact: ContactBlock
    project_type_code: ProjectTypeCode
    budget_band_code: BudgetBandCode
    min_amount_usd: int
    max_amount_usd: Optional[int] = None
    desired_launch_date: str
    qualification_basis: str
    qualified_at: str
    qualified_by: str
    supersedes_version: Optional[int] = None


class InquiryEvent(BaseModel):
    event_id: str = Field(description="EV-<5 digits>, strictly increasing in occurrence order.")
    inquiry_reference: str
    event_type: EventType
    occurred_at: str
    actor: str = ACTOR
    detail: EventDetail = Field(default_factory=EventDetail)


def _seed_inquiries() -> Dict[str, Inquiry]:
    ref = "INQ-2026-0001"
    return {
        ref: Inquiry(
            inquiry_reference=ref,
            business_name="Point Street Coffee Roasters",
            contact_first_name="Marisol",
            contact_last_name="Vega",
            contact_email="marisol@pointstreetcoffee.example",
            contact_phone="+14015550142",
            website=None,
            source_channel="Web",
            project_type_code="brand_identity",
            budget_band_code="b3",
            desired_launch_date="2026-10-05",
            received_at="2026-07-20T13:12:00+00:00",
            logged_at="2026-07-20T13:15:00+00:00",
            notes="Web form inquiry: brand refresh ahead of an autumn reopening.",
            status="new",
            created_at="2026-07-20T13:15:00+00:00",
            updated_at="2026-07-20T13:15:00+00:00",
        )
    }


def _seed_events() -> Dict[str, InquiryEvent]:
    return {
        "EV-00001": InquiryEvent(
            event_id="EV-00001",
            inquiry_reference="INQ-2026-0001",
            event_type="logged",
            occurred_at="2026-07-20T13:15:00+00:00",
            detail=EventDetail(status="new"),
        )
    }


class MainModel(BaseModel):
    current_time: str = CURRENT_TIME_DEFAULT
    inquiries: Dict[str, Inquiry] = Field(default_factory=_seed_inquiries)
    drafts: Dict[str, Draft] = Field(default_factory=dict)
    contact_checks: Dict[str, ContactCheck] = Field(default_factory=dict)
    summaries: Dict[str, QualifiedSummary] = Field(default_factory=dict)
    events: Dict[str, InquiryEvent] = Field(default_factory=_seed_events)
    inquiry_seq_by_year: Dict[str, int] = Field(default_factory=lambda: {"2026": 1})
    draft_seq: int = 0
    check_seq: int = 0
    event_seq: int = 1


AUTHORING_POLICY = {
    "seed": ["/inquiries", "/drafts", "/contact_checks", "/summaries"],
    "advance": [],
    "protected": [
        "/inquiries/*/inquiry_reference",
        "/inquiries/*/logged_at",
        "/inquiries/*/created_at",
        "/inquiries/*/summary_version",
        "/contact_checks/*/check_id",
        "/contact_checks/*/inquiry_reference",
        "/events/*/event_id",
        "/events/*/inquiry_reference",
        "/events/*/event_type",
    ],
    "collections": {
        "/inquiries": {
            "key": "inquiry_reference",
            "counter": "/inquiry_seq_by_year/2026",
            "counter_prefix": "INQ-2026-",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DFT-",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/contact_checks": {
            "key": "check_id",
            "counter": "/check_seq",
            "counter_prefix": "CC-",
            "counter_base": 10,
            "counter_offset": 1,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of InquiryDesk state."""
    inquiries = after.get("inquiries") or {}
    checks = after.get("contact_checks") or {}
    summaries = after.get("summaries") or {}
    events = after.get("events") or {}
    drafts = after.get("drafts") or {}

    for key, row in inquiries.items():
        if row.get("inquiry_reference") != key:
            raise ValueError(
                f"inquiry row {key!r} must be stored under its inquiry_reference, got {row.get('inquiry_reference')!r}"
            )
        if row.get("status") == "voided":
            if row.get("void_reason_code") not in VOID_REASONS:
                raise ValueError(
                    f"inquiry {key}: voided needs void_reason_code in {VOID_REASONS}, got {row.get('void_reason_code')!r}"
                )
            if not str(row.get("void_note") or "").strip():
                raise ValueError(f"inquiry {key}: voided needs a non-empty void_note")
        if row.get("status") == "qualified":
            for name in (
                "business_name",
                "contact_last_name",
                "project_type_code",
                "budget_band_code",
                "desired_launch_date",
                "qualified_at",
                "qualified_by",
            ):
                if not row.get(name):
                    raise ValueError(f"inquiry {key}: qualified status requires {name}")
            if not (row.get("contact_email") or row.get("contact_phone")):
                raise ValueError(f"inquiry {key}: qualified status requires contact_email or contact_phone")
            if int(row.get("summary_version") or 0) < 1:
                raise ValueError(f"inquiry {key}: qualified status requires summary_version >= 1")

    previous = before.get("inquiries") or {}
    for key, row in previous.items():
        current = inquiries.get(key)
        if current is None:
            raise ValueError(f"inquiry {key}: logged inquiries are never deleted; void it instead")
        if current.get("logged_at") != row.get("logged_at") or current.get("created_at") != row.get("created_at"):
            raise ValueError(f"inquiry {key}: logged_at and created_at are immutable ({row.get('logged_at')!r})")

    for key, row in checks.items():
        if row.get("check_id") != key:
            raise ValueError(f"contact check row {key!r} must be stored under its check_id, got {row.get('check_id')!r}")
        if row.get("inquiry_reference") not in inquiries:
            raise ValueError(
                f"contact check {key}: inquiry_reference {row.get('inquiry_reference')!r} is unknown; "
                f"accepted references: {sorted(inquiries)}"
            )

    previous_checks = before.get("contact_checks") or {}
    for key, row in previous_checks.items():
        if checks.get(key) != row:
            raise ValueError(f"contact check {key}: contact checks are immutable once recorded")

    current_by_ref: Dict[str, str] = {}
    for key, row in summaries.items():
        ref = row.get("inquiry_reference")
        if ref not in inquiries:
            raise ValueError(
                f"summary {key}: inquiry_reference {ref!r} is unknown; accepted references: {sorted(inquiries)}"
            )
        band = row.get("budget_band_code")
        if band not in BAND_RANGES:
            raise ValueError(f"summary {key}: budget_band_code {band!r} must be one of {sorted(BAND_RANGES)}")
        low, high = BAND_RANGES[band]
        if row.get("min_amount_usd") != low or row.get("max_amount_usd") != high:
            raise ValueError(
                f"summary {key}: USD range for band {band} must be min_amount_usd={low}, "
                f"max_amount_usd={high}, got {row.get('min_amount_usd')!r}/{row.get('max_amount_usd')!r}"
            )
        if row.get("state") == "current":
            if ref in current_by_ref:
                raise ValueError(f"inquiry {ref}: two current summaries ({current_by_ref[ref]} and {key})")
            current_by_ref[ref] = key
            status = inquiries[ref].get("status")
            if status != "qualified":
                raise ValueError(
                    f"summary {key}: state current requires inquiry {ref} status 'qualified', got {status!r}"
                )

    for key, row in events.items():
        if row.get("event_id") != key:
            raise ValueError(f"event row {key!r} must be stored under its event_id, got {row.get('event_id')!r}")
        if row.get("inquiry_reference") not in inquiries:
            raise ValueError(
                f"event {key}: inquiry_reference {row.get('inquiry_reference')!r} is unknown; "
                f"accepted references: {sorted(inquiries)}"
            )

    for key, row in (before.get("events") or {}).items():
        if events.get(key) != row:
            raise ValueError(f"event {key}: the audit trail is append-only and cannot be changed or removed")

    for key, row in drafts.items():
        if row.get("draft_id") != key:
            raise ValueError(f"draft row {key!r} must be stored under its draft_id, got {row.get('draft_id')!r}")


DATABASE_SCHEMA = [ContactBlock, FieldChange, EventDetail, Inquiry, Draft, ContactCheck, QualifiedSummary, InquiryEvent, MainModel]


class InquiryDesk:
    """The intake coordinator's lead-qualification console at Northlight Studio."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ----------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _utc_iso(self._now())

    def _local_today(self) -> date:
        return self._now().astimezone(STUDIO_TZ).date()

    def _candidate(self) -> MainModel:
        return self.config.model_copy(deep=True)

    def _install(self, cand: MainModel) -> None:
        try:
            self.config = MainModel(**cand.model_dump())
        except ValidationError as exc:
            errors = exc.errors()
            first = errors[0] if errors else {}
            loc = ".".join(str(part) for part in first.get("loc", ()))
            raise _Refusal(
                "INVALID_FIELD",
                f"Resulting record is invalid at {loc or 'record'}: {first.get('msg', 'invalid value')}",
                loc or None,
            )

    def _inquiry(self, cfg: MainModel, ref: str) -> Inquiry:
        inq = cfg.inquiries.get(ref)
        if inq is None:
            raise _Refusal("INVALID_FIELD", f"No inquiry with reference '{ref}'", "inquiry_reference")
        return inq

    def _opt_str(self, value: JsonValue, field: str) -> Optional[str]:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, str):
            raise _Refusal("INVALID_FIELD", f"{field} must be a string or null", field)
        return value

    def _req_str(self, value: JsonValue, field: str) -> str:
        text = self._opt_str(value, field)
        if _blank(text):
            raise _Refusal("REQUIRED_FIELD_MISSING", f"{field} is required", field)
        return text

    def _snapshot(self, inq: Inquiry) -> ContactBlock:
        return ContactBlock(
            first_name=inq.contact_first_name,
            last_name=inq.contact_last_name,
            email=inq.contact_email,
            phone=inq.contact_phone,
        )

    def _checks_for(self, cfg: MainModel, ref: str) -> List[ContactCheck]:
        items = [check for check in cfg.contact_checks.values() if check.inquiry_reference == ref]
        items.sort(key=lambda check: _id_seq(check.check_id), reverse=True)
        return items

    def _events_for(self, cfg: MainModel, ref: str) -> List[InquiryEvent]:
        items = [event for event in cfg.events.values() if event.inquiry_reference == ref]
        items.sort(key=lambda event: _id_seq(event.event_id))
        return items

    def _evidence_status(self, cfg: MainModel, inq: Inquiry) -> Tuple[bool, Optional[str]]:
        reached = [check for check in self._checks_for(cfg, inq.inquiry_reference) if check.outcome == "reached"]
        if not reached:
            return False, "no_reached_check"
        current = self._snapshot(inq)
        matching = [check for check in reached if check.contact_snapshot == current]
        if not matching:
            return False, "contact_changed_since_check"
        contact_fields = ("contact_first_name", "contact_last_name", "contact_email", "contact_phone")
        last_contact_correction = 0
        check_event_seq: Dict[str, int] = {}
        for event in self._events_for(cfg, inq.inquiry_reference):
            seq = _id_seq(event.event_id)
            if event.event_type == "corrected":
                if any(change.field in contact_fields for change in event.detail.changes):
                    last_contact_correction = max(last_contact_correction, seq)
            elif event.event_type == "contact_checked" and event.detail.check_id:
                check_event_seq[event.detail.check_id] = seq
        for check in matching:
            if check_event_seq.get(check.check_id, 0) > last_contact_correction:
                return True, None
        return False, "check_predates_last_correction"

    def _current_summary(self, cfg: MainModel, ref: str) -> Optional[QualifiedSummary]:
        current = [
            summary
            for summary in cfg.summaries.values()
            if summary.inquiry_reference == ref and summary.state == "current"
        ]
        if not current:
            return None
        current.sort(key=lambda summary: summary.summary_version)
        return current[-1]

    def _latest_version(self, cfg: MainModel, ref: str) -> int:
        versions = [summary.summary_version for summary in cfg.summaries.values() if summary.inquiry_reference == ref]
        inq = cfg.inquiries.get(ref)
        if inq is not None:
            versions.append(inq.summary_version)
        return max(versions) if versions else 0

    def _alloc_inquiry_reference(self, cand: MainModel) -> str:
        year = str(self._now().astimezone(STUDIO_TZ).year)
        prefix = f"INQ-{year}-"
        seq = cand.inquiry_seq_by_year.get(year, 0)
        for key in cand.inquiries:
            if key.startswith(prefix):
                try:
                    seq = max(seq, int(key[len(prefix):]))
                except ValueError:
                    continue
        seq += 1
        while f"{prefix}{seq:04d}" in cand.inquiries:
            seq += 1
        cand.inquiry_seq_by_year[year] = seq
        return f"{prefix}{seq:04d}"

    def _alloc_draft_id(self, cand: MainModel) -> str:
        seq = cand.draft_seq
        for key in cand.drafts:
            if key.startswith("DFT-"):
                try:
                    seq = max(seq, int(key[4:]))
                except ValueError:
                    continue
        seq += 1
        while f"DFT-{seq:04d}" in cand.drafts:
            seq += 1
        cand.draft_seq = seq
        return f"DFT-{seq:04d}"

    def _alloc_check_id(self, cand: MainModel) -> str:
        seq = cand.check_seq
        for key in cand.contact_checks:
            if key.startswith("CC-"):
                try:
                    seq = max(seq, int(key[3:]))
                except ValueError:
                    continue
        seq += 1
        while f"CC-{seq:04d}" in cand.contact_checks:
            seq += 1
        cand.check_seq = seq
        return f"CC-{seq:04d}"

    def _alloc_event_id(self, cand: MainModel) -> str:
        seq = cand.event_seq
        for key in cand.events:
            if key.startswith("EV-"):
                try:
                    seq = max(seq, int(key[3:]))
                except ValueError:
                    continue
        seq += 1
        while f"EV-{seq:05d}" in cand.events:
            seq += 1
        cand.event_seq = seq
        return f"EV-{seq:05d}"

    def _append_event(self, cand: MainModel, ref: str, event_type: str, detail: EventDetail) -> str:
        event_id = self._alloc_event_id(cand)
        cand.events[event_id] = InquiryEvent(
            event_id=event_id,
            inquiry_reference=ref,
            event_type=event_type,
            occurred_at=self._now_iso(),
            actor=ACTOR,
            detail=detail,
        )
        return event_id

    def _supersede_summaries(self, cand: MainModel, ref: str) -> Optional[int]:
        superseded: List[int] = []
        for summary in cand.summaries.values():
            if summary.inquiry_reference == ref and summary.state == "current":
                summary.state = "superseded"
                superseded.append(summary.summary_version)
        if not superseded:
            return None
        superseded.sort()
        return superseded[-1]

    def _issue_summary(self, cand: MainModel, inq: Inquiry, basis: str) -> QualifiedSummary:
        prior = self._supersede_summaries(cand, inq.inquiry_reference)
        version = inq.summary_version + 1
        band = inq.budget_band_code or "b1"
        low, high = BAND_RANGES[band]
        summary = QualifiedSummary(
            inquiry_reference=inq.inquiry_reference,
            summary_version=version,
            state="current",
            business_name=inq.business_name,
            contact=self._snapshot(inq),
            project_type_code=inq.project_type_code or "brand_identity",
            budget_band_code=band,
            min_amount_usd=low,
            max_amount_usd=high,
            desired_launch_date=inq.desired_launch_date or "",
            qualification_basis=basis,
            qualified_at=inq.qualified_at or self._now_iso(),
            qualified_by=ACTOR,
            supersedes_version=prior,
        )
        cand.summaries[f"{inq.inquiry_reference}#v{version}"] = summary
        inq.summary_version = version
        if prior is not None:
            self._append_event(
                cand,
                inq.inquiry_reference,
                "summary_superseded",
                EventDetail(superseded_version=prior, summary_version=version),
            )
        return summary

    # ------------------------------------------------------------- serializers
    def _contact_out(self, obj: Union[Inquiry, Draft]) -> Dict[str, JsonValue]:
        return {
            "first_name": obj.contact_first_name,
            "last_name": obj.contact_last_name,
            "email": obj.contact_email,
            "phone": obj.contact_phone,
        }

    def _inquiry_out(self, inq: Inquiry) -> Dict[str, JsonValue]:
        return {
            "inquiry_reference": inq.inquiry_reference,
            "business_name": inq.business_name,
            "contact": self._contact_out(inq),
            "website": inq.website,
            "source_channel": inq.source_channel,
            "project_type_code": inq.project_type_code,
            "budget_band_code": inq.budget_band_code,
            "desired_launch_date": inq.desired_launch_date,
            "received_at": _local_iso(inq.received_at),
            "logged_at": _local_iso(inq.logged_at),
            "status": inq.status,
            "summary_version": inq.summary_version,
            "qualified_at": _local_iso(inq.qualified_at),
            "qualified_by": inq.qualified_by,
            "decline_reason_code": inq.decline_reason_code,
            "decline_note": inq.decline_note,
            "void_reason_code": inq.void_reason_code,
            "void_note": inq.void_note,
            "notes": inq.notes,
            "created_at": _local_iso(inq.created_at),
            "updated_at": _local_iso(inq.updated_at),
        }

    def _draft_out(self, draft: Draft) -> Dict[str, JsonValue]:
        return {
            "draft_id": draft.draft_id,
            "business_name": draft.business_name,
            "contact": self._contact_out(draft),
            "website": draft.website,
            "source_channel": draft.source_channel,
            "project_type_code": draft.project_type_code,
            "budget_band_code": draft.budget_band_code,
            "desired_launch_date": draft.desired_launch_date,
            "received_at": _local_iso(draft.received_at),
            "notes": draft.notes,
            "created_at": _local_iso(draft.created_at),
            "updated_at": _local_iso(draft.updated_at),
        }

    def _check_out(self, check: ContactCheck) -> Dict[str, JsonValue]:
        return {
            "check_id": check.check_id,
            "inquiry_reference": check.inquiry_reference,
            "method": check.method,
            "outcome": check.outcome,
            "checked_at": _local_iso(check.checked_at),
            "contact_snapshot": check.contact_snapshot.model_dump(),
            "note": check.note,
            "recorded_by": check.recorded_by,
        }

    def _summary_out(self, summary: QualifiedSummary) -> Dict[str, JsonValue]:
        return {
            "inquiry_reference": summary.inquiry_reference,
            "summary_version": summary.summary_version,
            "state": summary.state,
            "business_name": summary.business_name,
            "contact": summary.contact.model_dump(),
            "project_type_code": summary.project_type_code,
            "budget_band_code": summary.budget_band_code,
            "min_amount_usd": summary.min_amount_usd,
            "max_amount_usd": summary.max_amount_usd,
            "desired_launch_date": summary.desired_launch_date,
            "qualification_basis": summary.qualification_basis,
            "qualified_at": _local_iso(summary.qualified_at),
            "qualified_at_utc": _utc_z(summary.qualified_at),
            "qualified_by": summary.qualified_by,
            "supersedes_version": summary.supersedes_version,
        }

    def _detail_out(self, detail: EventDetail) -> Dict[str, JsonValue]:
        data: Dict[str, JsonValue] = detail.model_dump(exclude_none=True)
        if detail.changes:
            data["changes"] = [change.model_dump() for change in detail.changes]
        else:
            data.pop("changes", None)
        return data

    def _event_out(self, event: InquiryEvent) -> Dict[str, JsonValue]:
        return {
            "event_id": event.event_id,
            "inquiry_reference": event.inquiry_reference,
            "event_type": event.event_type,
            "occurred_at": _local_iso(event.occurred_at),
            "actor": event.actor,
            "detail": self._detail_out(event.detail),
        }

    # ------------------------------------------------------------------ tools
    def _apply_catalogs(self, codes: Dict[str, Optional[str]]) -> None:
        for field, allowed in (
            ("source_channel", SOURCE_CHANNELS),
            ("project_type_code", PROJECT_TYPE_CODES),
            ("budget_band_code", list(BAND_RANGES)),
        ):
            value = codes.get(field)
            if value is not None and value not in allowed:
                raise _Refusal(
                    "INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST",
                    f"{field} {value!r} is not a valid {field.replace('_code', '').replace('_', ' ')}",
                    field,
                )

    @tool
    def save_inquiry_draft(
        self,
        draft_id: Optional[str] = None,
        business_name: Optional[str] = None,
        contact_first_name: Optional[str] = None,
        contact_last_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        website: Optional[str] = None,
        source_channel: Optional[str] = None,
        project_type_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        desired_launch_date: Optional[str] = None,
        received_at: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Stage or revise an unlogged inquiry draft so a half-taken inquiry consumes no reference.

        Args:
            draft_id: Existing draft such as DFT-0001; omit to start a new draft.
            business_name: Business the inquiry came from, as reported.
            contact_first_name: Contact given name.
            contact_last_name: Contact family name.
            contact_email: Contact email; stored trimmed and lowercase.
            contact_phone: Contact phone; stored as +1 plus 10 digits for US numbers.
            website: Business website.
            source_channel: Web, Phone Inquiry, Partner Referral, Social, Walk-in or Repeat Client.
            project_type_code: brand_identity, website, packaging, campaign, print_collateral or motion.
            budget_band_code: b1, b2, b3, b4 or b5 (USD ranges from get_reference_data).
            desired_launch_date: Date-only studio-local target launch, YYYY-MM-DD.
            received_at: Instant the inquiry arrived, ISO 8601 with offset; may fall outside studio hours.
            notes: Intake notes.

        Returns:
            The draft object with draft_id, contact block and staged facts; pass draft_id back to revise,
            discard_inquiry_draft to drop it, or log_inquiry to promote it.
        """
        try:
            supplied: Dict[str, Optional[str]] = {
                "business_name": business_name,
                "contact_first_name": contact_first_name,
                "contact_last_name": contact_last_name,
                "contact_email": contact_email,
                "contact_phone": contact_phone,
                "website": website,
                "source_channel": source_channel,
                "project_type_code": project_type_code,
                "budget_band_code": budget_band_code,
                "desired_launch_date": desired_launch_date,
                "received_at": received_at,
                "notes": notes,
            }
            clean: Dict[str, Optional[str]] = {}
            for field, value in supplied.items():
                text = self._opt_str(value, field)
                if text is not None:
                    clean[field] = text
            self._apply_catalogs(clean)
            if "contact_email" in clean:
                clean["contact_email"] = _norm_email(clean["contact_email"])
            if "contact_phone" in clean:
                clean["contact_phone"] = _norm_phone(clean["contact_phone"])
            if "desired_launch_date" in clean:
                try:
                    clean["desired_launch_date"] = _parse_date(clean["desired_launch_date"]).isoformat()
                except ValueError:
                    raise _Refusal(
                        "INVALID_FIELD",
                        "desired_launch_date must be a real calendar date written YYYY-MM-DD",
                        "desired_launch_date",
                    )
            if "received_at" in clean:
                try:
                    clean["received_at"] = _utc_iso(_parse_instant(clean["received_at"]))
                except ValueError:
                    raise _Refusal(
                        "INVALID_FIELD",
                        "received_at must be an ISO 8601 instant including a UTC offset",
                        "received_at",
                    )

            cand = self._candidate()
            now = self._now_iso()
            if draft_id is None:
                new_id = self._alloc_draft_id(cand)
                draft = Draft(draft_id=new_id, created_at=now, updated_at=now)
                for field, value in clean.items():
                    setattr(draft, field, value)
                cand.drafts[new_id] = draft
            else:
                if not isinstance(draft_id, str) or draft_id not in cand.drafts:
                    raise _Refusal("INVALID_FIELD", f"No draft with id '{draft_id}'", "draft_id")
                draft = cand.drafts[draft_id]
                for field, value in clean.items():
                    setattr(draft, field, value)
                draft.updated_at = now
            self._install(cand)
            return self._draft_out(self.config.drafts[draft.draft_id])
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def list_inquiry_drafts(self) -> Dict[str, JsonValue]:
        """List the staged, unlogged inquiry drafts that can still be revised, discarded or promoted.

        Returns:
            totalSize, done and drafts ordered by updated_at descending; each draft carries draft_id,
            contact block and staged facts. Drafts never carry an inquiry reference.
        """
        drafts = sorted(
            self.config.drafts.values(),
            key=lambda draft: (_parse_instant(draft.updated_at), draft.draft_id),
            reverse=True,
        )
        return {"totalSize": len(drafts), "done": True, "drafts": [self._draft_out(d) for d in drafts]}

    @tool
    def discard_inquiry_draft(self, draft_id: str) -> Dict[str, JsonValue]:
        """Throw away an unlogged draft permanently, before any inquiry reference has been issued.

        Args:
            draft_id: Draft to remove, from save_inquiry_draft or list_inquiry_drafts, e.g. DFT-0001.

        Returns:
            draft_id, discarded true and discarded_at in studio local time. Nothing was issued, so no
            event is recorded and no reference is consumed.
        """
        try:
            cand = self._candidate()
            if not isinstance(draft_id, str) or draft_id not in cand.drafts:
                raise _Refusal("INVALID_FIELD", f"No draft with id '{draft_id}'", "draft_id")
            del cand.drafts[draft_id]
            self._install(cand)
            return {"draft_id": draft_id, "discarded": True, "discarded_at": _local_iso(self._now_iso())}
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def log_inquiry(
        self,
        draft_id: Optional[str] = None,
        business_name: Optional[str] = None,
        contact_first_name: Optional[str] = None,
        contact_last_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        website: Optional[str] = None,
        source_channel: Optional[str] = None,
        project_type_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        desired_launch_date: Optional[str] = None,
        received_at: Optional[str] = None,
        notes: Optional[str] = None,
        confirm_separate_inquiry: Optional[bool] = None,
    ) -> Dict[str, JsonValue]:
        """Log a local-business inquiry and allocate the INQ reference the account manager keys a proposal to.

        Args:
            draft_id: Staged draft to promote; its fields fill omitted parameters and it is deleted on success.
            business_name: Business the inquiry came from (required, source Lead.Company).
            contact_first_name: Contact given name.
            contact_last_name: Contact family name (required, source Lead.LastName).
            contact_email: Contact email; stored trimmed and lowercase.
            contact_phone: Contact phone; stored as +1 plus 10 digits for US numbers.
            website: Business website.
            source_channel: Web, Phone Inquiry, Partner Referral, Social, Walk-in or Repeat Client (required).
            project_type_code: brand_identity, website, packaging, campaign, print_collateral or motion.
            budget_band_code: b1, b2, b3, b4 or b5; a USD range only, never a quoted fee.
            desired_launch_date: Date-only studio-local target launch, YYYY-MM-DD.
            received_at: Instant the inquiry arrived, ISO 8601 with offset; not in the future. Defaults to current_time.
            notes: Intake notes.
            confirm_separate_inquiry: Set true only to log a second, genuinely separate inquiry sharing an
                email or phone with a non-voided inquiry. Defaults to false.

        Returns:
            The logged inquiry with inquiry_reference, contact block, facts, status new and summary_version 0.
            A duplicate refusal carries candidate_inquiry_references; nothing is stored in that case.
        """
        try:
            if confirm_separate_inquiry is not None and not isinstance(confirm_separate_inquiry, bool):
                raise _Refusal(
                    "INVALID_FIELD",
                    "confirm_separate_inquiry must be a JSON boolean",
                    "confirm_separate_inquiry",
                )
            confirm = bool(confirm_separate_inquiry)
            cand = self._candidate()
            merged: Dict[str, Optional[str]] = {}
            if draft_id is not None:
                if not isinstance(draft_id, str) or draft_id not in cand.drafts:
                    raise _Refusal("INVALID_FIELD", f"No draft with id '{draft_id}'", "draft_id")
                draft = cand.drafts[draft_id]
                merged = {
                    "business_name": draft.business_name,
                    "contact_first_name": draft.contact_first_name,
                    "contact_last_name": draft.contact_last_name,
                    "contact_email": draft.contact_email,
                    "contact_phone": draft.contact_phone,
                    "website": draft.website,
                    "source_channel": draft.source_channel,
                    "project_type_code": draft.project_type_code,
                    "budget_band_code": draft.budget_band_code,
                    "desired_launch_date": draft.desired_launch_date,
                    "received_at": draft.received_at,
                    "notes": draft.notes,
                }
            supplied: Dict[str, Optional[str]] = {
                "business_name": business_name,
                "contact_first_name": contact_first_name,
                "contact_last_name": contact_last_name,
                "contact_email": contact_email,
                "contact_phone": contact_phone,
                "website": website,
                "source_channel": source_channel,
                "project_type_code": project_type_code,
                "budget_band_code": budget_band_code,
                "desired_launch_date": desired_launch_date,
                "received_at": received_at,
                "notes": notes,
            }
            for field, value in supplied.items():
                text = self._opt_str(value, field)
                if text is not None:
                    merged[field] = text

            missing = [name for name in ("business_name", "contact_last_name") if _blank(merged.get(name))]
            if missing:
                raise _Refusal(
                    "REQUIRED_FIELD_MISSING",
                    "Required fields are missing: " + ", ".join(missing),
                    missing[0],
                    fields=missing,
                )
            if _blank(merged.get("source_channel")):
                raise _Refusal("REQUIRED_FIELD_MISSING", "source_channel is required", "source_channel", fields=["source_channel"])
            self._apply_catalogs(merged)
            email = _norm_email(merged.get("contact_email"))
            phone = _norm_phone(merged.get("contact_phone"))
            launch = merged.get("desired_launch_date")
            if launch is not None:
                try:
                    launch = _parse_date(launch).isoformat()
                except ValueError:
                    raise _Refusal(
                        "INVALID_FIELD",
                        "desired_launch_date must be a real calendar date written YYYY-MM-DD",
                        "desired_launch_date",
                    )
            received = self._now_iso()
            if merged.get("received_at") is not None:
                try:
                    arrived = _parse_instant(merged["received_at"])
                except ValueError:
                    raise _Refusal(
                        "INVALID_FIELD",
                        "received_at must be an ISO 8601 instant including a UTC offset",
                        "received_at",
                    )
                if arrived > self._now():
                    raise _Refusal("INVALID_FIELD", "received_at may not be after the current time", "received_at")
                received = _utc_iso(arrived)

            candidates: List[str] = []
            if not confirm and (email or phone):
                for inq in cand.inquiries.values():
                    if inq.status == "voided":
                        continue
                    if (email and inq.contact_email == email) or (phone and inq.contact_phone == phone):
                        candidates.append(inq.inquiry_reference)
            if candidates:
                candidates.sort()
                raise _Refusal(
                    "DUPLICATE_RULE_VIOLATION",
                    "Contact email or phone already appears on a non-voided inquiry",
                    "contact_email" if email else "contact_phone",
                    candidate_inquiry_references=candidates,
                )

            reference = self._alloc_inquiry_reference(cand)
            now = self._now_iso()
            inq = Inquiry(
                inquiry_reference=reference,
                business_name=(merged.get("business_name") or "").strip(),
                contact_first_name=merged.get("contact_first_name"),
                contact_last_name=(merged.get("contact_last_name") or "").strip(),
                contact_email=email,
                contact_phone=phone,
                website=merged.get("website"),
                source_channel=merged["source_channel"],
                project_type_code=merged.get("project_type_code"),
                budget_band_code=merged.get("budget_band_code"),
                desired_launch_date=launch,
                received_at=received,
                logged_at=now,
                notes=merged.get("notes"),
                status="new",
                summary_version=0,
                created_at=now,
                updated_at=now,
            )
            cand.inquiries[reference] = inq
            if draft_id is not None:
                del cand.drafts[draft_id]
            self._append_event(cand, reference, "logged", EventDetail(status="new"))
            self._install(cand)
            return self._inquiry_out(self.config.inquiries[reference])
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def get_inquiry(self, inquiry_reference: str) -> Dict[str, JsonValue]:
        """Read one inquiry with its contact block, facts, status and contact-check evidence freshness.

        Args:
            inquiry_reference: Reference from log_inquiry or list_inquiries, e.g. INQ-2026-0001.

        Returns:
            The inquiry record plus contact_checks newest first and last_reached_check_is_current with
            last_reached_check_reason. Voided inquiries stay readable.
        """
        try:
            cfg = self.config
            if not isinstance(inquiry_reference, str) or inquiry_reference not in cfg.inquiries:
                raise _Refusal(
                    "INVALID_FIELD", f"No inquiry with reference '{inquiry_reference}'", "inquiry_reference"
                )
            inq = cfg.inquiries[inquiry_reference]
            is_current, reason = self._evidence_status(cfg, inq)
            payload = self._inquiry_out(inq)
            payload["contact_checks"] = [self._check_out(c) for c in self._checks_for(cfg, inquiry_reference)]
            payload["last_reached_check_is_current"] = is_current
            payload["last_reached_check_reason"] = reason
            return payload
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_inquiries(
        self,
        status: Optional[str] = None,
        project_type_code: Optional[str] = None,
        source_channel: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        page_size: Optional[int] = None,
        page: Optional[int] = None,
    ) -> Dict[str, JsonValue]:
        """Find the inquiry to work next by status, project type, channel and received-date window.

        Args:
            status: new, qualified, declined or voided. Omit to include every non-voided status.
            project_type_code: brand_identity, website, packaging, campaign, print_collateral or motion.
            source_channel: Web, Phone Inquiry, Partner Referral, Social, Walk-in or Repeat Client.
            received_from: Inclusive lower bound on received_at, ISO 8601 with offset.
            received_to: Inclusive upper bound on received_at, ISO 8601 with offset.
            page_size: Rows per page, 1-100. Defaults to 20.
            page: 1-based page number. Defaults to 1.

        Returns:
            totalSize, done, page, next_page (null when done) and records ordered by received_at
            descending then inquiry_reference. Drafts are never included.
        """
        try:
            for name, value, allowed in (
                ("status", status, INQUIRY_STATUSES),
                ("project_type_code", project_type_code, PROJECT_TYPE_CODES),
                ("source_channel", source_channel, SOURCE_CHANNELS),
            ):
                if value is None:
                    continue
                if not isinstance(value, str) or value not in allowed:
                    raise _Refusal(
                        "INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST",
                        f"{name} {value!r} is not a valid {name.replace('_code', '').replace('_', ' ')}",
                        name,
                    )
            lower: Optional[datetime] = None
            upper: Optional[datetime] = None
            if received_from is not None:
                if not isinstance(received_from, str):
                    raise _Refusal("INVALID_FIELD", "received_from must be a string", "received_from")
                try:
                    lower = _parse_instant(received_from)
                except ValueError:
                    raise _Refusal("INVALID_FIELD", "received_from must be an ISO 8601 instant with offset", "received_from")
            if received_to is not None:
                if not isinstance(received_to, str):
                    raise _Refusal("INVALID_FIELD", "received_to must be a string", "received_to")
                try:
                    upper = _parse_instant(received_to)
                except ValueError:
                    raise _Refusal("INVALID_FIELD", "received_to must be an ISO 8601 instant with offset", "received_to")
            size = 20 if page_size is None else page_size
            number = 1 if page is None else page
            if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > 100:
                raise _Refusal("INVALID_FIELD", "page_size must be an integer from 1 to 100", "page_size")
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise _Refusal("INVALID_FIELD", "page must be a 1-based integer", "page")

            rows: List[Inquiry] = []
            for inq in self.config.inquiries.values():
                if status is None:
                    if inq.status == "voided":
                        continue
                elif inq.status != status:
                    continue
                if project_type_code is not None and inq.project_type_code != project_type_code:
                    continue
                if source_channel is not None and inq.source_channel != source_channel:
                    continue
                arrived = _parse_instant(inq.received_at)
                if lower is not None and arrived < lower:
                    continue
                if upper is not None and arrived > upper:
                    continue
                rows.append(inq)
            rows.sort(key=lambda inq: inq.inquiry_reference)
            rows.sort(key=lambda inq: _parse_instant(inq.received_at), reverse=True)
            total = len(rows)
            start = (number - 1) * size
            window = rows[start:start + size]
            done = start + size >= total
            return {
                "totalSize": total,
                "done": done,
                "page": number,
                "next_page": None if done else number + 1,
                "records": [
                    {
                        "inquiry_reference": inq.inquiry_reference,
                        "business_name": inq.business_name,
                        "contact": self._contact_out(inq),
                        "source_channel": inq.source_channel,
                        "project_type_code": inq.project_type_code,
                        "budget_band_code": inq.budget_band_code,
                        "desired_launch_date": inq.desired_launch_date,
                        "received_at": _local_iso(inq.received_at),
                        "status": inq.status,
                        "summary_version": inq.summary_version,
                        "updated_at": _local_iso(inq.updated_at),
                    }
                    for inq in window
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_contact_check(
        self,
        inquiry_reference: str,
        method: str,
        outcome: str,
        checked_at: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Record one immutable contact attempt against the current contact values, the evidence qualification needs.

        Args:
            inquiry_reference: Inquiry the attempt belongs to, e.g. INQ-2026-0001.
            method: phone, email or in_person.
            outcome: reached, no_answer, left_message or bounced. Only reached authorizes qualification.
            checked_at: Instant of the attempt, ISO 8601 with offset; not before logged_at and not after
                current_time. Defaults to current_time.
            note: Short note about the attempt.

        Returns:
            The stored check with check_id, contact_snapshot and recorded_by plus the recomputed
            last_reached_check_is_current for the inquiry.
        """
        try:
            for name, value, allowed in (
                ("method", method, ["phone", "email", "in_person"]),
                ("outcome", outcome, ["reached", "no_answer", "left_message", "bounced"]),
            ):
                if not isinstance(value, str) or value not in allowed:
                    raise _Refusal(
                        "INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST",
                        f"{name} {value!r} is not a valid {name}",
                        name,
                    )
            if note is not None and not isinstance(note, str):
                raise _Refusal("INVALID_FIELD", "note must be a string or null", "note")
            cand = self._candidate()
            inq = self._inquiry(cand, inquiry_reference)
            if inq.status == "voided":
                raise _Refusal("INVALID_FIELD", f"Inquiry {inq.inquiry_reference} is voided", "inquiry_reference")
            if checked_at is None:
                stamp = self._now_iso()
            else:
                if not isinstance(checked_at, str):
                    raise _Refusal("INVALID_FIELD", "checked_at must be an ISO 8601 instant with offset", "checked_at")
                try:
                    moment = _parse_instant(checked_at)
                except ValueError:
                    raise _Refusal("INVALID_FIELD", "checked_at must be an ISO 8601 instant with offset", "checked_at")
                if moment > self._now():
                    raise _Refusal("INVALID_FIELD", "checked_at may not be after the current time", "checked_at")
                if moment < _parse_instant(inq.logged_at):
                    raise _Refusal("INVALID_FIELD", "checked_at may not precede the inquiry's logged_at", "checked_at")
                stamp = _utc_iso(moment)
            check_id = self._alloc_check_id(cand)
            check = ContactCheck(
                check_id=check_id,
                inquiry_reference=inq.inquiry_reference,
                method=method,
                outcome=outcome,
                checked_at=stamp,
                contact_snapshot=self._snapshot(inq),
                note=note,
                recorded_by=ACTOR,
            )
            cand.contact_checks[check_id] = check
            self._append_event(
                cand,
                inq.inquiry_reference,
                "contact_checked",
                EventDetail(check_id=check_id, method=method, outcome=outcome, note=note),
            )
            self._install(cand)
            stored = self.config.contact_checks[check_id]
            payload = self._check_out(stored)
            is_current, reason = self._evidence_status(self.config, self.config.inquiries[stored.inquiry_reference])
            payload["last_reached_check_is_current"] = is_current
            payload["last_reached_check_reason"] = reason
            return payload
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def qualify_inquiry(self, inquiry_reference: str, qualification_basis: str) -> Dict[str, JsonValue]:
        """Move a new inquiry to qualified and issue the versioned qualified summary the account manager carries on.

        Args:
            inquiry_reference: Inquiry to qualify, e.g. INQ-2026-0001.
            qualification_basis: Required free text on why the lead qualifies - confirmed deliverables, budget
                fit and launch feasibility. Copied into the summary.

        Returns:
            The inquiry with status qualified, qualified_at, summary_version and the issued summary carrying
            the budget band's USD range. Refuses while contact evidence is missing or stale.
        """
        try:
            basis = self._req_str(qualification_basis, "qualification_basis")
            cand = self._candidate()
            inq = self._inquiry(cand, inquiry_reference)
            if inq.status != "new":
                raise _Refusal(
                    "INVALID_FIELD",
                    f"Inquiry {inq.inquiry_reference} is {inq.status}; only a new inquiry can be qualified",
                    "status",
                )
            missing = [
                name
                for name in ("business_name", "contact_last_name")
                if _blank(getattr(inq, name))
            ]
            if missing:
                raise _Refusal(
                    "REQUIRED_FIELD_MISSING",
                    "Required fields are missing: " + ", ".join(missing),
                    missing[0],
                    fields=missing,
                )
            if _blank(inq.contact_email) and _blank(inq.contact_phone):
                raise _Refusal(
                    "REQUIRED_FIELD_MISSING",
                    "At least one of contact_email or contact_phone is required before qualification",
                    "contact_email",
                    fields=["contact_email", "contact_phone"],
                )
            for name in ("project_type_code", "budget_band_code", "desired_launch_date"):
                if getattr(inq, name) is None:
                    raise _Refusal("REQUIRED_FIELD_MISSING", f"{name} is required before qualification", name, fields=[name])
            self._apply_catalogs(
                {
                    "project_type_code": inq.project_type_code,
                    "budget_band_code": inq.budget_band_code,
                }
            )
            launch = _parse_date(inq.desired_launch_date or "")
            if launch < self._local_today():
                raise _Refusal(
                    "INVALID_FIELD",
                    f"desired_launch_date {launch.isoformat()} precedes the current studio-local date "
                    f"{self._local_today().isoformat()}",
                    "desired_launch_date",
                )
            is_current, reason = self._evidence_status(cand, inq)
            if not is_current:
                raise _Refusal(
                    "CONTACT_EVIDENCE_REQUIRED",
                    "A reached contact check against the current contact values is required before qualification",
                    "contact_checks",
                    reason=reason,
                )

            now = self._now_iso()
            inq.status = "qualified"
            inq.qualified_at = now
            inq.qualified_by = ACTOR
            inq.updated_at = now
            summary = self._issue_summary(cand, inq, basis)
            self._append_event(
                cand,
                inq.inquiry_reference,
                "qualified",
                EventDetail(summary_version=summary.summary_version, note=basis),
            )
            self._install(cand)
            stored = self.config.inquiries[inq.inquiry_reference]
            issued = self._current_summary(self.config, inq.inquiry_reference)
            return {
                "inquiry_reference": stored.inquiry_reference,
                "status": stored.status,
                "qualified_at": _local_iso(stored.qualified_at),
                "qualified_by": stored.qualified_by,
                "summary_version": stored.summary_version,
                "summary": self._summary_out(issued) if issued is not None else None,
            }
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def decline_inquiry(
        self,
        inquiry_reference: str,
        decline_reason_code: str,
        note: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Close a new or qualified inquiry that will not become a proposal, with a coded reason.

        Args:
            inquiry_reference: Inquiry to decline, e.g. INQ-2026-0001.
            decline_reason_code: budget_below_minimum, out_of_scope, timeline_infeasible, no_response,
                not_a_fit, client_withdrew or duplicate_inquiry.
            note: Short explanation stored with the decline.

        Returns:
            The inquiry in status declined with decline_reason_code and summary_version retained; any current
            qualified summary is superseded so no summary stays readable.
        """
        try:
            if not isinstance(decline_reason_code, str) or decline_reason_code not in DECLINE_REASONS:
                raise _Refusal(
                    "INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST",
                    f"decline_reason_code {decline_reason_code!r} is not a valid decline reason",
                    "decline_reason_code",
                )
            if note is not None and not isinstance(note, str):
                raise _Refusal("INVALID_FIELD", "note must be a string or null", "note")
            cand = self._candidate()
            inq = self._inquiry(cand, inquiry_reference)
            if inq.status not in ("new", "qualified"):
                raise _Refusal(
                    "INVALID_FIELD",
                    f"Inquiry {inq.inquiry_reference} is {inq.status}; only a new or qualified inquiry can be declined",
                    "status",
                )
            now = self._now_iso()
            inq.status = "declined"
            inq.decline_reason_code = decline_reason_code
            inq.decline_note = note
            inq.updated_at = now
            superseded = self._supersede_summaries(cand, inq.inquiry_reference)
            if superseded is not None:
                self._append_event(
                    cand,
                    inq.inquiry_reference,
                    "summary_superseded",
                    EventDetail(superseded_version=superseded),
                )
            self._append_event(
                cand,
                inq.inquiry_reference,
                "declined",
                EventDetail(decline_reason_code=decline_reason_code, note=note),
            )
            self._install(cand)
            stored = self.config.inquiries[inq.inquiry_reference]
            return {
                "inquiry_reference": stored.inquiry_reference,
                "status": stored.status,
                "decline_reason_code": stored.decline_reason_code,
                "decline_note": stored.decline_note,
                "summary_version": stored.summary_version,
                "updated_at": _local_iso(stored.updated_at),
            }
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def reopen_inquiry(self, inquiry_reference: str, reason: str) -> Dict[str, JsonValue]:
        """Return a declined inquiry to the working list, keeping the decline history readable.

        Args:
            inquiry_reference: Declined inquiry to reopen, e.g. INQ-2026-0001.
            reason: Why the inquiry is being reopened, stored in the reopened event with the prior decline code.

        Returns:
            The inquiry in status new with decline fields cleared and summary_version unchanged, so the next
            qualification continues the version numbering.
        """
        try:
            why = self._req_str(reason, "reason")
            cand = self._candidate()
            inq = self._inquiry(cand, inquiry_reference)
            if inq.status != "declined":
                raise _Refusal(
                    "INVALID_FIELD",
                    f"Inquiry {inq.inquiry_reference} is {inq.status}; only a declined inquiry can be reopened",
                    "status",
                )
            prior = inq.decline_reason_code
            now = self._now_iso()
            inq.status = "new"
            inq.decline_reason_code = None
            inq.decline_note = None
            inq.updated_at = now
            self._append_event(
                cand,
                inq.inquiry_reference,
                "reopened",
                EventDetail(reason=why, prior_decline_reason_code=prior),
            )
            self._install(cand)
            stored = self.config.inquiries[inq.inquiry_reference]
            return {
                "inquiry_reference": stored.inquiry_reference,
                "status": stored.status,
                "decline_reason_code": stored.decline_reason_code,
                "decline_note": stored.decline_note,
                "summary_version": stored.summary_version,
                "updated_at": _local_iso(stored.updated_at),
            }
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def void_inquiry(self, inquiry_reference: str, void_reason_code: str, note: str) -> Dict[str, JsonValue]:
        """Retire a duplicate, spam or wrongly created inquiry so it leaves working lists and can never qualify.

        Args:
            inquiry_reference: Inquiry to retire, e.g. INQ-2026-0002.
            void_reason_code: duplicate, spam or created_in_error.
            note: Required explanation, e.g. 'Same business and contact as INQ-2026-0001'.

        Returns:
            The inquiry in terminal status voided with void_reason_code and void_note. The record, its events
            and its INQ reference are retained; its contact values no longer count as duplicates.
        """
        try:
            if not isinstance(void_reason_code, str) or void_reason_code not in VOID_REASONS:
                raise _Refusal(
                    "INVALID_OR_NULL_FOR_RESTRICTED_PICKLIST",
                    f"void_reason_code {void_reason_code!r} is not a valid void reason",
                    "void_reason_code",
                )
            why = self._req_str(note, "note")
            cand = self._candidate()
            inq = self._inquiry(cand, inquiry_reference)
            if inq.status not in ("new", "declined"):
                raise _Refusal(
                    "INVALID_FIELD",
                    f"Inquiry {inq.inquiry_reference} is {inq.status}; only a new or declined inquiry can be "
                    "voided (decline a qualified inquiry first), and wrong facts belong in correct_inquiry",
                    "status",
                )
            now = self._now_iso()
            inq.status = "voided"
            inq.void_reason_code = void_reason_code
            inq.void_note = why
            inq.updated_at = now
            superseded = self._supersede_summaries(cand, inq.inquiry_reference)
            if superseded is not None:
                self._append_event(
                    cand,
                    inq.inquiry_reference,
                    "summary_superseded",
                    EventDetail(superseded_version=superseded),
                )
            self._append_event(
                cand,
                inq.inquiry_reference,
                "voided",
                EventDetail(void_reason_code=void_reason_code, note=why),
            )
            self._install(cand)
            stored = self.config.inquiries[inq.inquiry_reference]
            return {
                "inquiry_reference": stored.inquiry_reference,
                "status": stored.status,
                "void_reason_code": stored.void_reason_code,
                "void_note": stored.void_note,
                "summary_version": stored.summary_version,
                "updated_at": _local_iso(stored.updated_at),
            }
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def correct_inquiry(
        self,
        inquiry_reference: str,
        reason: str,
        business_name: Optional[str] = None,
        contact_first_name: Optional[str] = None,
        contact_last_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        website: Optional[str] = None,
        source_channel: Optional[str] = None,
        project_type_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        desired_launch_date: Optional[str] = None,
        received_at: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Dict[str, JsonValue]:
        """Repair mistaken facts on a genuine logged inquiry, preserving prior values and re-issuing the summary.

        Args:
            inquiry_reference: Inquiry to repair, e.g. INQ-2026-0001.
            reason: Why the correction is being made; stored in the corrected event.
            business_name: Corrected business name.
            contact_first_name: Corrected contact given name; stales prior reached checks.
            contact_last_name: Corrected contact family name; stales prior reached checks.
            contact_email: Corrected email, stored trimmed and lowercase; stales prior checks.
            contact_phone: Corrected phone, stored as +1 plus 10 digits; stales prior checks.
            website: Corrected business website.
            source_channel: Corrected channel: Web, Phone Inquiry, Partner Referral, Social, Walk-in, Repeat Client.
            project_type_code: Corrected project type code.
            budget_band_code: Corrected budget band code (a USD range, never a quoted fee).
            desired_launch_date: Corrected date-only studio-local launch date; not before the current local date.
            received_at: Corrected arrival instant, ISO 8601 with offset; not after current_time.
            notes: Replacement intake notes.

        Returns:
            The updated inquiry with summary_version and last_reached_check_is_current. A qualified inquiry gets
            a fresh current summary version; earlier reached checks stay valid unless a contact name, email or
            phone changed, in which case they are retained but become stale.
        """
        try:
            why = self._req_str(reason, "reason")
            supplied: Dict[str, Optional[str]] = {
                "business_name": business_name,
                "contact_first_name": contact_first_name,
                "contact_last_name": contact_last_name,
                "contact_email": contact_email,
                "contact_phone": contact_phone,
                "website": website,
                "source_channel": source_channel,
                "project_type_code": project_type_code,
                "budget_band_code": budget_band_code,
                "desired_launch_date": desired_launch_date,
                "received_at": received_at,
                "notes": notes,
            }
            clean: Dict[str, str] = {}
            for field, value in supplied.items():
                text = self._opt_str(value, field)
                if text is not None:
                    clean[field] = text
            self._apply_catalogs(clean)
            for required in ("business_name", "contact_last_name"):
                if required in clean and _blank(clean[required]):
                    raise _Refusal("REQUIRED_FIELD_MISSING", f"{required} is required", required, fields=[required])
            if "contact_email" in clean:
                clean["contact_email"] = _norm_email(clean["contact_email"]) or ""
            if "contact_phone" in clean:
                clean["contact_phone"] = _norm_phone(clean["contact_phone"]) or ""
            if "desired_launch_date" in clean:
                try:
                    launch = _parse_date(clean["desired_launch_date"])
                except ValueError:
                    raise _Refusal(
                        "INVALID_FIELD",
                        "desired_launch_date must be a real calendar date written YYYY-MM-DD",
                        "desired_launch_date",
                    )
                if launch < self._local_today():
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"desired_launch_date {launch.isoformat()} precedes the current studio-local date "
                        f"{self._local_today().isoformat()}",
                        "desired_launch_date",
                    )
                clean["desired_launch_date"] = launch.isoformat()
            if "received_at" in clean:
                try:
                    arrived = _parse_instant(clean["received_at"])
                except ValueError:
                    raise _Refusal(
                        "INVALID_FIELD",
                        "received_at must be an ISO 8601 instant including a UTC offset",
                        "received_at",
                    )
                if arrived > self._now():
                    raise _Refusal("INVALID_FIELD", "received_at may not be after the current time", "received_at")
                clean["received_at"] = _utc_iso(arrived)

            cand = self._candidate()
            inq = self._inquiry(cand, inquiry_reference)
            if inq.status not in ("new", "qualified"):
                raise _Refusal(
                    "INVALID_FIELD",
                    f"Inquiry {inq.inquiry_reference} is {inq.status}; reopen it before correcting",
                    "status",
                )
            changes: List[FieldChange] = []
            for field, value in clean.items():
                prior = getattr(inq, field)
                if prior != value:
                    changes.append(FieldChange(field=field, prior=prior, new=value))
            if not changes:
                raise _Refusal(
                    "INVALID_FIELD",
                    "No changed field was supplied; a correction needs at least one changed value",
                    "fields",
                )
            for change in changes:
                setattr(inq, change.field, change.new)
            now = self._now_iso()
            inq.updated_at = now
            if inq.status == "qualified":
                previous = self._current_summary(cand, inq.inquiry_reference)
                basis = previous.qualification_basis if previous is not None else f"Re-issued after correction: {why}"
                inq.qualified_at = now
                self._issue_summary(cand, inq, basis)
            self._append_event(
                cand,
                inq.inquiry_reference,
                "corrected",
                EventDetail(reason=why, changes=changes),
            )
            self._install(cand)
            stored = self.config.inquiries[inq.inquiry_reference]
            is_current, check_reason = self._evidence_status(self.config, stored)
            return {
                "inquiry_reference": stored.inquiry_reference,
                "status": stored.status,
                "business_name": stored.business_name,
                "contact": self._contact_out(stored),
                "project_type_code": stored.project_type_code,
                "budget_band_code": stored.budget_band_code,
                "desired_launch_date": stored.desired_launch_date,
                "summary_version": stored.summary_version,
                "last_reached_check_is_current": is_current,
                "last_reached_check_reason": check_reason,
                "changes": [change.model_dump() for change in changes],
                "updated_at": _local_iso(stored.updated_at),
            }
        except _Refusal as refusal:
            return refusal.payload
        except (ValidationError, ValueError) as exc:
            return {"success": False, "error": {"code": "INVALID_FIELD", "message": str(exc)}}

    @tool
    def get_qualified_summary(self, inquiry_reference: str) -> Dict[str, JsonValue]:
        """Return the current qualified summary the account manager keys a proposal to.

        Args:
            inquiry_reference: Reference whose current qualified summary is wanted, e.g. INQ-2026-0001.

        Returns:
            The current summary with summary_version, contact block, budget band and its min_amount_usd and
            max_amount_usd (null for b5), launch date, qualified_at in studio local time and
            qualified_at_utc. Refuses with SUMMARY_NOT_CURRENT when no current summary exists.
        """
        try:
            cfg = self.config
            if not isinstance(inquiry_reference, str) or inquiry_reference not in cfg.inquiries:
                raise _Refusal(
                    "INVALID_FIELD", f"No inquiry with reference '{inquiry_reference}'", "inquiry_reference"
                )
            inq = cfg.inquiries[inquiry_reference]
            summary = self._current_summary(cfg, inquiry_reference)
            if inq.status != "qualified" or summary is None:
                raise _Refusal(
                    "SUMMARY_NOT_CURRENT",
                    f"No current qualified summary for {inquiry_reference}",
                    "inquiry_reference",
                    inquiry_status=inq.status,
                    latest_summary_version=self._latest_version(cfg, inquiry_reference),
                )
            return self._summary_out(summary)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_inquiry_events(
        self,
        inquiry_reference: str,
        page_size: Optional[int] = None,
        page: Optional[int] = None,
    ) -> Dict[str, JsonValue]:
        """Read the chronological audit trail for one inquiry, oldest first.

        Args:
            inquiry_reference: Inquiry whose audit trail is wanted, e.g. INQ-2026-0001.
            page_size: Events per page, 1-200. Defaults to 50.
            page: 1-based page number. Defaults to 1.

        Returns:
            totalSize, done, page, next_page and events ordered by event_id ascending, each with event_type,
            occurred_at in studio local time and the detail behind the change. Declined and voided inquiries
            keep their full trail.
        """
        try:
            if not isinstance(inquiry_reference, str) or inquiry_reference not in self.config.inquiries:
                raise _Refusal(
                    "INVALID_FIELD", f"No inquiry with reference '{inquiry_reference}'", "inquiry_reference"
                )
            size = 50 if page_size is None else page_size
            number = 1 if page is None else page
            if isinstance(size, bool) or not isinstance(size, int) or size < 1 or size > 200:
                raise _Refusal("INVALID_FIELD", "page_size must be an integer from 1 to 200", "page_size")
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise _Refusal("INVALID_FIELD", "page must be a 1-based integer", "page")
            rows = self._events_for(self.config, inquiry_reference)
            total = len(rows)
            start = (number - 1) * size
            window = rows[start:start + size]
            done = start + size >= total
            return {
                "totalSize": total,
                "done": done,
                "page": number,
                "next_page": None if done else number + 1,
                "events": [self._event_out(event) for event in window],
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_reference_data(self) -> Dict[str, JsonValue]:
        """Return the closed catalogs the coordinator must pick from before logging, qualifying or declining an inquiry.

        Returns:
            Project types with code and label, USD budget bands with code, label, min_amount_usd and
            max_amount_usd (b5 max is null, open-ended), source channels, decline reasons, void reasons
            and inquiry statuses. Never mutated and never refuses.
        """
        return {
            "project_types": [{"code": code, "label": label} for code, label in PROJECT_TYPES],
            "budget_bands": [
                {"code": code, "label": label, "min_amount_usd": low, "max_amount_usd": high}
                for code, label, low, high in BUDGET_BANDS
            ],
            "source_channels": list(SOURCE_CHANNELS),
            "decline_reasons": list(DECLINE_REASONS),
            "void_reasons": list(VOID_REASONS),
            "inquiry_statuses": list(INQUIRY_STATUSES),
        }


TOOL_CLASS = InquiryDesk
