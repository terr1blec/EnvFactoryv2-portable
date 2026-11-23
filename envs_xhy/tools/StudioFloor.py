"""StudioFloor — production scheduling desk for Northlight Studio, Providence."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

STUDIO_TZ = ZoneInfo("America/New_York")
UTC = timezone.utc

ACTOR = "producer"

HOLD_REASON_CODES = [
    "acceptance_missing",
    "acceptance_stale_revision",
    "acceptance_superseded",
    "acceptance_voided",
    "scope_change_pending_approval",
    "team_unavailable",
    "client_request",
    "deposit_unconfirmed",
]
ROLE_CODES = ["design_lead", "designer", "production_artist"]
MILESTONE_TYPES = ["kickoff", "review", "delivery"]
JOB_STATUSES = ["draft", "scheduled", "held", "kickoff_confirmed", "cancelled"]
MILESTONE_STATUSES = ["planned", "rescheduled", "completed", "cancelled"]
PAYMENT_STATUSES = ["issued", "paid", "void"]
ACCEPTANCE_STATES = ["completed", "superseded", "voided", "expired"]
PROPOSAL_REVISION_STATES = ["awaiting_approval", "accepted", "superseded", "withdrawn"]
EVENT_TYPES = [
    "job_opened",
    "proposal_revision_recorded",
    "acceptance_recorded",
    "acceptance_refreshed",
    "acceptance_corrected",
    "team_assigned",
    "team_released",
    "milestone_booked",
    "milestone_rescheduled",
    "job_held",
    "job_released",
    "job_cancelled",
    "deposit_recorded",
    "deposit_superseded",
    "deposit_payment_updated",
    "kickoff_confirmed",
]

BOOKABLE_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday"]
OPEN_HOUR, OPEN_MINUTE = 9, 0
CLOSE_HOUR, CLOSE_MINUTE = 17, 30
MIN_REVIEW_LEAD_DAYS = 3
MIN_DELIVERY_LEAD_DAYS = 3
DEPOSIT_PERCENT = Decimal("50")
NET_DAYS = 15
SEQUENCE = {"kickoff": 1, "review": 2, "delivery": 3}

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


# --------------------------------------------------------------------------- #
# parsing helpers
# --------------------------------------------------------------------------- #
def parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant that carries an offset; raise ValueError."""
    if not isinstance(value, str):
        raise ValueError("value must be a string")
    text = value.strip()
    if not text:
        raise ValueError("value must not be blank")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO-8601 date-time") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} must carry a UTC offset")
    return parsed


def parse_date_strict(value: str) -> date:
    """Parse a YYYY-MM-DD date that serializes back exactly."""
    if not isinstance(value, str):
        raise ValueError("value must be a string")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not a YYYY-MM-DD date") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{value!r} is not a YYYY-MM-DD date")
    return parsed


def to_local(value: datetime) -> datetime:
    return value.astimezone(STUDIO_TZ)


def render_local(value: datetime) -> str:
    return to_local(value).isoformat()


def render_instant(value: datetime) -> str:
    return value.isoformat()


def money(value) -> float:
    return float(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def two_decimals_ok(value) -> bool:
    dec = Decimal(str(value))
    return dec == dec.quantize(Decimal("0.01"))


def error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    return value


def require_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    if not value.strip():
        raise ValueError(f"{field} must not be blank")
    return value


def require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError(f"{field} must be a finite number")
    return float(amount)


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class AcceptanceHandoff(BaseModel):
    acceptance_reference: str
    envelope_reference: str
    proposal_reference: str
    revision_number: int
    asset_reference: str
    asset_revision: int
    export_reference: str
    accepted_fee_total_usd: float
    currency: str = "USD"
    signer_name: str
    signer_role: str
    signed_at: str
    signed_at_local: str
    studio_signer_name: str
    studio_signed_at: str
    state: Literal["completed", "superseded", "voided", "expired"]
    superseded_by_revision: Optional[int] = None
    completed_at: Optional[str] = None
    recorded_at: str
    recorded_by: str = "producer"
    corrected_from: Optional[Dict[str, str]] = None


class ProposalRevisionStanding(BaseModel):
    proposal_reference: str
    revision_number: int
    state: Literal["awaiting_approval", "accepted", "superseded", "withdrawn"]
    fee_total_usd: float
    currency: str = "USD"
    asset_revision: int
    export_reference: str
    issued_at: str
    valid_until: str
    supersedes_revision: Optional[int] = None
    superseded_by_revision: Optional[int] = None
    recorded_at: str


class ProductionJob(BaseModel):
    job_reference: str
    proposal_reference: str
    acceptance_reference: str
    revision_number: int
    accepted_fee_total_usd: float
    currency: str = "USD"
    status: Literal["draft", "scheduled", "held", "kickoff_confirmed", "cancelled"] = "draft"
    hold_reason_code: Optional[str] = None
    hold_note: Optional[str] = None
    held_at: Optional[str] = None
    scheduled_at: Optional[str] = None
    kickoff_confirmed_at: Optional[str] = None
    deposit_invoice_reference: Optional[str] = None
    created_at: str
    updated_at: str
    cancelled_at: Optional[str] = None
    cancellation_reason: Optional[str] = None


class TeamMember(BaseModel):
    team_member_reference: str
    name: str
    role_codes: List[Literal["design_lead", "designer", "production_artist"]]
    active: bool = True
    studio_hours_only: bool = True


class JobAssignment(BaseModel):
    assignment_reference: str
    job_reference: str
    team_member_reference: str
    team_member_name: str
    role_code: Literal["design_lead", "designer", "production_artist"]
    assigned_at: str
    released_at: Optional[str] = None


class Milestone(BaseModel):
    milestone_reference: str
    job_reference: str
    milestone_type: Literal["kickoff", "review", "delivery"]
    all_day: bool
    start_date: Optional[str] = None
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    status: Literal["planned", "rescheduled", "completed", "cancelled"] = "planned"
    sequence: int
    rescheduled_from: Optional[str] = None
    created_at: str
    updated_at: str


class DepositInvoiceRecord(BaseModel):
    invoice_reference: str
    job_reference: str
    proposal_reference: str
    revision_number: int
    acceptance_reference: str
    amount_usd: float
    currency: str = "USD"
    issue_date: str
    due_date: str
    payment_status: Literal["issued", "paid", "void"]
    recorded_at: str
    superseded_at: Optional[str] = None
    superseded_by: Optional[str] = None


class ProductionEvent(BaseModel):
    event_reference: str
    job_reference: str
    event_type: str
    occurred_at: str
    actor: str = "producer"
    reason: Optional[str] = None
    before: Optional[Dict[str, str]] = None
    after: Optional[Dict[str, str]] = None


class StudioFloorModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    acceptances: Dict[str, AcceptanceHandoff] = Field(default_factory=dict)
    proposal_revisions: Dict[str, ProposalRevisionStanding] = Field(default_factory=dict)
    jobs: Dict[str, ProductionJob] = Field(default_factory=dict)
    team_members: Dict[str, TeamMember] = Field(default_factory=dict)
    assignments: Dict[str, JobAssignment] = Field(default_factory=dict)
    milestones: Dict[str, Milestone] = Field(default_factory=dict)
    deposit_invoices: Dict[str, DepositInvoiceRecord] = Field(default_factory=dict)
    events: Dict[str, ProductionEvent] = Field(default_factory=dict)
    job_seq: int = 0
    assignment_seq: int = 0
    milestone_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    AcceptanceHandoff,
    ProposalRevisionStanding,
    ProductionJob,
    TeamMember,
    JobAssignment,
    Milestone,
    DepositInvoiceRecord,
    ProductionEvent,
    StudioFloorModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/team_members",
        "/acceptances",
        "/proposal_revisions",
        "/deposit_invoices",
    ],
    "advance": ["/acceptances"],
    "protected": [
        "/jobs/*/job_reference",
        "/jobs/*/created_at",
        "/events",
        "/assignments",
        "/milestones",
    ],
    "collections": {
        "/team_members": {"key": "team_member_reference"},
        "/acceptances": {"key": "acceptance_reference"},
        "/deposit_invoices": {"key": "invoice_reference"},
    },
}


def _revision_key(proposal_reference: str, revision_number: int) -> str:
    return f"{proposal_reference}::rev-{revision_number}"


def opening_state() -> dict:
    members = [
        ("TM-001", "Marcus Bell", ["design_lead", "designer"]),
        ("TM-002", "Priya Raman", ["design_lead", "designer"]),
        ("TM-003", "Owen Castellanos", ["designer", "production_artist"]),
        ("TM-004", "Sofia Duarte", ["production_artist"]),
    ]
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "team_members": {
            ref: {
                "team_member_reference": ref,
                "name": name,
                "role_codes": roles,
                "active": True,
                "studio_hours_only": True,
            }
            for ref, name, roles in members
        },
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes."""
    acceptances = after.get("acceptances") or {}
    revisions = after.get("proposal_revisions") or {}
    members = after.get("team_members") or {}
    for ref, row in acceptances.items():
        if row.get("acceptance_reference") != ref:
            raise ValueError(
                f"acceptance {ref}: key must equal acceptance_reference {row.get('acceptance_reference')!r}"
            )
        if not str(row.get("proposal_reference") or "").strip():
            raise ValueError(f"acceptance {ref}: proposal_reference must be a non-empty string")
        if row.get("state") not in ACCEPTANCE_STATES:
            raise ValueError(
                f"acceptance {ref}: state {row.get('state')!r} must be one of {ACCEPTANCE_STATES}"
            )
        try:
            parse_instant(row.get("signed_at", ""))
            parse_instant(row.get("studio_signed_at", ""))
        except ValueError as exc:
            raise ValueError(f"acceptance {ref}: signed instants invalid: {exc}") from exc
    for key, row in revisions.items():
        proposal = row.get("proposal_reference")
        number = row.get("revision_number")
        if key != _revision_key(str(proposal), int(number)):
            raise ValueError(
                f"proposal revision {key}: key must be {_revision_key(str(proposal), int(number))}"
            )
        if row.get("state") not in PROPOSAL_REVISION_STATES:
            raise ValueError(
                f"proposal revision {key}: state {row.get('state')!r} must be one of "
                f"{PROPOSAL_REVISION_STATES}"
            )
    for ref, row in members.items():
        if row.get("team_member_reference") != ref:
            raise ValueError(f"team member {ref}: key must equal team_member_reference")
        roles = row.get("role_codes") or []
        if not roles:
            raise ValueError(f"team member {ref}: role_codes must not be empty")
        for role in roles:
            if role not in ROLE_CODES:
                raise ValueError(
                    f"team member {ref}: role_code {role!r} must be one of {ROLE_CODES}"
                )
    if mode == "advance":
        prior = (before.get("acceptances") or {})
        for ref in prior:
            if ref not in acceptances:
                raise ValueError(f"acceptance {ref}: retained acceptance rows cannot be deleted")


class StudioFloor:
    """Production scheduling desk operated by the studio producer."""

    def __init__(self, config: dict) -> None:
        merged = opening_state()
        for key, value in (config or {}).items():
            merged[key] = value
        self.config = StudioFloorModel(**merged)

    # ------------------------------------------------------------------ #
    # clock and identifier helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return parse_instant(self.config.current_time)

    def _now_str(self) -> str:
        return self.config.current_time

    def _today_local(self) -> date:
        return to_local(self._now()).date()

    def _next_job_ref(self) -> str:
        year = to_local(self._now()).year
        while True:
            self.config.job_seq += 1
            ref = f"JOB-{year}-{self.config.job_seq:04d}"
            if ref not in self.config.jobs:
                return ref

    def _next_assignment_ref(self) -> str:
        while True:
            self.config.assignment_seq += 1
            ref = f"AS-{self.config.assignment_seq:04d}"
            if ref not in self.config.assignments:
                return ref

    def _next_milestone_ref(self) -> str:
        while True:
            self.config.milestone_seq += 1
            ref = f"MS-{self.config.milestone_seq:04d}"
            if ref not in self.config.milestones:
                return ref

    def _event(
        self,
        job_reference: str,
        event_type: str,
        reason: Optional[str] = None,
        before: Optional[Dict[str, str]] = None,
        after: Optional[Dict[str, str]] = None,
    ) -> ProductionEvent:
        while True:
            self.config.event_seq += 1
            ref = f"EV-{self.config.event_seq:04d}"
            if ref not in self.config.events:
                break
        event = ProductionEvent(
            event_reference=ref,
            job_reference=job_reference,
            event_type=event_type,
            occurred_at=self._now_str(),
            actor=ACTOR,
            reason=reason,
            before=before,
            after=after,
        )
        self.config.events[ref] = event
        return event

    # ------------------------------------------------------------------ #
    # domain helpers
    # ------------------------------------------------------------------ #
    def _current_revision(self, proposal_reference: str) -> Optional[ProposalRevisionStanding]:
        rows = [
            row
            for row in self.config.proposal_revisions.values()
            if row.proposal_reference == proposal_reference
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.revision_number)

    def _verdict(self, acc: AcceptanceHandoff) -> tuple:
        """Return (verdict, reason, current_revision_row)."""
        current = self._current_revision(acc.proposal_reference)
        if acc.state == "voided":
            return (
                "voided",
                f"Acceptance {acc.acceptance_reference} is voided and cannot authorize scheduling.",
                current,
            )
        if acc.state == "superseded":
            target = acc.superseded_by_revision
            extra = f" by revision {target}" if target is not None else ""
            return (
                "superseded",
                f"Acceptance {acc.acceptance_reference} was superseded{extra}.",
                current,
            )
        if acc.state == "expired":
            return (
                "expired",
                f"Acceptance {acc.acceptance_reference} has expired.",
                current,
            )
        if current is None:
            return (
                "stale_revision",
                f"No proposal revision is recorded for {acc.proposal_reference}; record the current revision first.",
                current,
            )
        if acc.revision_number != current.revision_number:
            return (
                "stale_revision",
                f"Acceptance names revision {acc.revision_number} but revision "
                f"{current.revision_number} is current.",
                current,
            )
        if current.state == "withdrawn":
            return (
                "stale_revision",
                f"Revision {current.revision_number} is withdrawn; obtain an acceptance for an approved revision.",
                current,
            )
        if money(acc.accepted_fee_total_usd) != money(current.fee_total_usd):
            return (
                "fee_mismatch",
                f"Acceptance fee {money(acc.accepted_fee_total_usd):.2f} USD does not match revision "
                f"{current.revision_number} fee {money(current.fee_total_usd):.2f} USD.",
                current,
            )
        return ("valid", None, current)

    def _acceptance_row(self, acc: AcceptanceHandoff) -> dict:
        verdict, reason, current = self._verdict(acc)
        return {
            "acceptance_reference": acc.acceptance_reference,
            "envelope_reference": acc.envelope_reference,
            "proposal_reference": acc.proposal_reference,
            "revision_number": acc.revision_number,
            "asset_reference": acc.asset_reference,
            "asset_revision": acc.asset_revision,
            "export_reference": acc.export_reference,
            "accepted_fee_total_usd": money(acc.accepted_fee_total_usd),
            "currency": acc.currency,
            "signer_name": acc.signer_name,
            "signer_role": acc.signer_role,
            "signed_at": acc.signed_at,
            "signed_at_local": acc.signed_at_local,
            "studio_signer_name": acc.studio_signer_name,
            "studio_signed_at": acc.studio_signed_at,
            "state": acc.state,
            "superseded_by_revision": acc.superseded_by_revision,
            "completed_at": acc.completed_at,
            "recorded_at": acc.recorded_at,
            "current_revision_number": current.revision_number if current else None,
            "scheduling_valid": verdict == "valid",
            "validity_reason": reason,
        }

    def _acceptance_signed_date(self, acc: Optional[AcceptanceHandoff]) -> Optional[date]:
        if acc is None:
            return None
        try:
            return to_local(parse_instant(acc.signed_at)).date()
        except ValueError:
            return None

    def _active_assignments(self, job_reference: str) -> List[JobAssignment]:
        rows = [
            row
            for row in self.config.assignments.values()
            if row.job_reference == job_reference and row.released_at is None
        ]
        return sorted(rows, key=lambda row: row.assignment_reference)

    def _job_milestones(self, job_reference: str) -> List[Milestone]:
        rows = [row for row in self.config.milestones.values() if row.job_reference == job_reference]
        return sorted(rows, key=lambda row: (row.sequence, row.milestone_reference))

    def _milestone_of(self, job_reference: str, milestone_type: str) -> Optional[Milestone]:
        for row in self._job_milestones(job_reference):
            if row.milestone_type == milestone_type and row.status != "cancelled":
                return row
        return None

    def _kickoff_interval(self, job_reference: str):
        row = self._milestone_of(job_reference, "kickoff")
        if row is None or row.start_at is None or row.end_at is None:
            return None
        return parse_instant(row.start_at), parse_instant(row.end_at)

    def _member_bookings(self, member_reference: str, exclude_job: Optional[str] = None) -> List[tuple]:
        seen: List[str] = []
        out: List[tuple] = []
        for assignment in self.config.assignments.values():
            if assignment.team_member_reference != member_reference:
                continue
            if assignment.released_at is not None:
                continue
            job_reference = assignment.job_reference
            if job_reference == exclude_job or job_reference in seen:
                continue
            job = self.config.jobs.get(job_reference)
            if job is None or job.status == "cancelled":
                continue
            interval = self._kickoff_interval(job_reference)
            if interval is None:
                continue
            seen.append(job_reference)
            out.append((job_reference, interval[0], interval[1]))
        return out

    def _active_deposit(self, job: ProductionJob) -> Optional[DepositInvoiceRecord]:
        if not job.deposit_invoice_reference:
            return None
        row = self.config.deposit_invoices.get(job.deposit_invoice_reference)
        if row is None or row.superseded_at is not None:
            return None
        return row

    def _job_deposit_rows(self, job_reference: str) -> List[DepositInvoiceRecord]:
        rows = [
            row
            for row in self.config.deposit_invoices.values()
            if row.job_reference == job_reference
        ]
        return sorted(rows, key=lambda row: (row.recorded_at, row.invoice_reference))

    def _schedule_values(self, job_reference: str) -> Dict[str, dict]:
        out: Dict[str, dict] = {}
        for row in self._job_milestones(job_reference):
            if row.status == "cancelled":
                continue
            if row.milestone_type == "kickoff":
                if row.start_at is None or row.end_at is None:
                    continue
                out["kickoff"] = {
                    "kind": "timed",
                    "start": parse_instant(row.start_at),
                    "end": parse_instant(row.end_at),
                }
            else:
                if row.start_date is None:
                    continue
                out[row.milestone_type] = {
                    "kind": "date",
                    "date": parse_date_strict(row.start_date),
                }
        return out

    def _kickoff_interval_error(self, start: datetime, end: datetime, signed_date: Optional[date], field: str):
        if end <= start:
            return error("invalid_interval", "end_at must be after start_at.", "end_at")
        local_start = to_local(start)
        local_end = to_local(end)
        if local_start.date() != local_end.date():
            return error(
                "outside_studio_hours",
                "Kickoff must start and end on the same local day between 09:00 and 17:30 America/New_York.",
                field,
            )
        if local_start.weekday() > 4:
            return error(
                "outside_studio_hours",
                "Kickoff must fall on a Monday-Friday inside studio hours 09:00-17:30 America/New_York.",
                field,
            )
        open_dt = local_start.replace(hour=OPEN_HOUR, minute=OPEN_MINUTE, second=0, microsecond=0)
        close_dt = local_start.replace(hour=CLOSE_HOUR, minute=CLOSE_MINUTE, second=0, microsecond=0)
        if local_start < open_dt or local_end > close_dt:
            return error(
                "outside_studio_hours",
                "Kickoff must start and end between 09:00 and 17:30 America/New_York on a Monday-Friday.",
                field,
            )
        if start < self._now():
            return error(
                "milestone_in_past",
                f"Kickoff {render_local(start)} is before the current time {self._now_str()}.",
                field,
            )
        if signed_date is not None and local_start.date() < signed_date:
            return error(
                "milestone_before_signing",
                f"Kickoff date {local_start.date().isoformat()} is before the acceptance signing date "
                f"{signed_date.isoformat()}.",
                field,
            )
        return None

    def _milestone_date_error(self, when: date, signed_date: Optional[date], field: str):
        today = self._today_local()
        if when < today:
            return error(
                "milestone_in_past",
                f"{field} {when.isoformat()} is before the current studio date {today.isoformat()}.",
                field,
            )
        if signed_date is not None and when < signed_date:
            return error(
                "milestone_before_signing",
                f"{field} {when.isoformat()} is before the acceptance signing date {signed_date.isoformat()}.",
                field,
            )
        return None

    def _ordering_error(self, schedule: Dict[str, dict], field: str):
        kickoff = schedule.get("kickoff")
        review = schedule.get("review")
        delivery = schedule.get("delivery")
        if kickoff is not None and review is not None:
            kickoff_date = to_local(kickoff["start"]).date()
            earliest = kickoff_date + timedelta(days=MIN_REVIEW_LEAD_DAYS)
            if review["date"] < earliest:
                return error(
                    "milestone_order_violation",
                    f"Review {review['date'].isoformat()} must be at least {MIN_REVIEW_LEAD_DAYS} "
                    f"calendar days after the kickoff date {kickoff_date.isoformat()}. Nothing was changed.",
                    field,
                )
        if review is not None and delivery is not None:
            earliest = review["date"] + timedelta(days=MIN_DELIVERY_LEAD_DAYS)
            if delivery["date"] < earliest:
                return error(
                    "milestone_order_violation",
                    f"Delivery {delivery['date'].isoformat()} must be at least {MIN_DELIVERY_LEAD_DAYS} "
                    f"calendar days after the review date {review['date'].isoformat()}. Nothing was changed.",
                    field,
                )
        if kickoff is not None and delivery is not None and review is None:
            earliest = to_local(kickoff["start"]).date() + timedelta(days=MIN_REVIEW_LEAD_DAYS)
            if delivery["date"] < earliest:
                return error(
                    "milestone_order_violation",
                    f"Delivery {delivery['date'].isoformat()} must fall after the kickoff date "
                    f"{earliest.isoformat()} plus lead time.",
                    field,
                )
        return None

    def _capacity_error(self, job: ProductionJob, start: datetime, end: datetime, field: str):
        for assignment in self._active_assignments(job.job_reference):
            for other_job, other_start, other_end in self._member_bookings(
                assignment.team_member_reference, exclude_job=job.job_reference
            ):
                if start < other_end and other_start < end:
                    return error(
                        "kickoff_conflict",
                        f"{assignment.team_member_reference} is already booked for kickoff "
                        f"{render_local(other_start)} on {other_job}.",
                        field,
                    )
        return None

    def _job_acceptance_verdict(self, job: ProductionJob) -> str:
        acc = self.config.acceptances.get(job.acceptance_reference)
        if acc is None:
            return "missing"
        return self._verdict(acc)[0]

    def _hold_code_for(self, verdict: str) -> str:
        if verdict == "voided":
            return "acceptance_voided"
        if verdict == "superseded":
            return "acceptance_superseded"
        if verdict == "missing":
            return "acceptance_missing"
        return "acceptance_stale_revision"

    def _missing_requirements(self, job: ProductionJob) -> List[str]:
        missing: List[str] = []
        active = self._active_assignments(job.job_reference)
        if not any(row.role_code == "design_lead" for row in active):
            missing.append("design_lead")
        for milestone_type in ("kickoff", "review", "delivery"):
            row = self._milestone_of(job.job_reference, milestone_type)
            if row is None or row.status == "cancelled":
                missing.append(milestone_type)
        deposit = self._active_deposit(job)
        if deposit is None or deposit.payment_status != "paid":
            missing.append("paid_deposit")
        acc = self.config.acceptances.get(job.acceptance_reference)
        if acc is None or self._verdict(acc)[0] != "valid":
            missing.append("valid_acceptance")
        return missing

    def _maybe_schedule(self, job: ProductionJob) -> None:
        if job.status != "draft":
            return
        has_lead = any(row.role_code == "design_lead" for row in self._active_assignments(job.job_reference))
        if not has_lead:
            return
        for milestone_type in ("kickoff", "review", "delivery"):
            if self._milestone_of(job.job_reference, milestone_type) is None:
                return
        job.status = "scheduled"
        if job.scheduled_at is None:
            job.scheduled_at = self._now_str()
        job.updated_at = self._now_str()

    def _apply_hold(self, job: ProductionJob, code: str, note: Optional[str], reason: Optional[str]) -> dict:
        before = {"status": job.status, "hold_reason_code": job.hold_reason_code or ""}
        job.status = "held"
        job.hold_reason_code = code
        job.hold_note = note
        job.held_at = self._now_str()
        job.updated_at = self._now_str()
        self._event(
            job.job_reference,
            "job_held",
            reason,
            before,
            {"status": "held", "hold_reason_code": code},
        )
        return {"job_reference": job.job_reference, "status": job.status, "hold_reason_code": code}

    def _job_payload(self, job: ProductionJob) -> dict:
        return {
            "job_reference": job.job_reference,
            "proposal_reference": job.proposal_reference,
            "acceptance_reference": job.acceptance_reference,
            "revision_number": job.revision_number,
            "accepted_fee_total_usd": money(job.accepted_fee_total_usd),
            "currency": job.currency,
            "status": job.status,
            "hold_reason_code": job.hold_reason_code,
            "hold_note": job.hold_note,
            "held_at": job.held_at,
            "scheduled_at": job.scheduled_at,
            "kickoff_confirmed_at": job.kickoff_confirmed_at,
            "deposit_invoice_reference": job.deposit_invoice_reference,
            "created_at": job.created_at,
            "updated_at": job.updated_at,
            "cancelled_at": job.cancelled_at,
            "cancellation_reason": job.cancellation_reason,
            "assignments": [self._assignment_payload(row) for row in self._active_assignments(job.job_reference)],
            "milestones": [self._milestone_payload(row) for row in self._job_milestones(job.job_reference)],
            "deposit_invoice": self._deposit_payload(self._active_deposit(job)),
            "deposit_invoices": [
                self._deposit_payload(row) for row in self._job_deposit_rows(job.job_reference)
            ],
        }

    def _assignment_payload(self, row: JobAssignment) -> dict:
        return {
            "assignment_reference": row.assignment_reference,
            "team_member_reference": row.team_member_reference,
            "team_member_name": row.team_member_name,
            "role_code": row.role_code,
            "assigned_at": row.assigned_at,
            "released_at": row.released_at,
            "active": row.released_at is None,
        }

    def _milestone_payload(self, row: Milestone) -> dict:
        return {
            "milestone_reference": row.milestone_reference,
            "job_reference": row.job_reference,
            "milestone_type": row.milestone_type,
            "all_day": row.all_day,
            "start_date": row.start_date,
            "start_at": row.start_at,
            "end_at": row.end_at,
            "status": row.status,
            "sequence": row.sequence,
            "rescheduled_from": row.rescheduled_from,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    def _deposit_payload(self, row: Optional[DepositInvoiceRecord]) -> Optional[dict]:
        if row is None:
            return None
        return {
            "invoice_reference": row.invoice_reference,
            "job_reference": row.job_reference,
            "proposal_reference": row.proposal_reference,
            "revision_number": row.revision_number,
            "acceptance_reference": row.acceptance_reference,
            "amount_usd": money(row.amount_usd),
            "currency": row.currency,
            "issue_date": row.issue_date,
            "due_date": row.due_date,
            "payment_status": row.payment_status,
            "recorded_at": row.recorded_at,
            "superseded_at": row.superseded_at,
            "superseded_by": row.superseded_by,
        }

    def _page(self, rows: List[dict], limit: int, offset: int):
        total = len(rows)
        window = rows[offset : offset + limit]
        next_offset = offset + limit
        if next_offset >= total:
            next_offset = None
        return window, total, next_offset

    def _paging(self, limit, offset):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return None, None, error("invalid_pagination", "limit must be an integer from 1 to 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return None, None, error("invalid_pagination", "offset must be an integer of 0 or more.", "offset")
        return limit, offset, None

    # ------------------------------------------------------------------ #
    # tools: discovery
    # ------------------------------------------------------------------ #
    @tool
    def get_reference_data(self) -> dict:
        """Read the fixed StudioFloor catalogs and studio terms needed before any write.

        Returns:
            The closed catalogs (milestone types, role codes, hold reason codes, job,
            milestone, payment, acceptance and proposal-revision statuses) plus studio
            hours 09:00-17:30 America/New_York, bookable weekdays, lead times, the 50%
            deposit and Net 15 terms. Every closed-set argument elsewhere uses these values.
        """
        return {
            "timezone": "America/New_York",
            "currency": "USD",
            "studio_hours": {"open": "09:00", "close": "17:30"},
            "bookable_weekdays": list(BOOKABLE_WEEKDAYS),
            "minimum_review_lead_days": MIN_REVIEW_LEAD_DAYS,
            "minimum_delivery_lead_days": MIN_DELIVERY_LEAD_DAYS,
            "deposit_percentage": 50,
            "deposit_rounding": "half_up",
            "net_days": NET_DAYS,
            "milestone_types": list(MILESTONE_TYPES),
            "role_codes": list(ROLE_CODES),
            "hold_reason_codes": list(HOLD_REASON_CODES),
            "job_statuses": list(JOB_STATUSES),
            "milestone_statuses": list(MILESTONE_STATUSES),
            "payment_statuses": list(PAYMENT_STATUSES),
            "acceptance_states": list(ACCEPTANCE_STATES),
            "proposal_revision_states": list(PROPOSAL_REVISION_STATES),
            "event_types": list(EVENT_TYPES),
        }

    @tool
    def list_acceptances(
        self,
        acceptance_reference: Optional[str] = None,
        proposal_reference: Optional[str] = None,
        revision_number: Optional[int] = None,
        state: Optional[Literal["completed", "superseded", "voided", "expired"]] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List recorded SignoffDesk acceptance handoffs with their computed scheduling validity.

        Args:
            acceptance_reference: Exact acceptance reference to filter on.
            proposal_reference: Proposal reference to filter on.
            revision_number: Proposal revision number named by the acceptance.
            state: Acceptance state filter.
            limit: Page size 1-100; defaults to 20.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            acceptances (source facts plus current_revision_number, scheduling_valid and
            validity_reason), newest first, with total, limit, offset and next_offset
            (null on the last page).
        """
        limit, offset, bad = self._paging(limit, offset)
        if bad:
            return bad
        if revision_number is not None and (isinstance(revision_number, bool) or not isinstance(revision_number, int)):
            return error("invalid_filter", "revision_number must be an integer.", "revision_number")
        rows = list(self.config.acceptances.values())
        if acceptance_reference is not None:
            rows = [row for row in rows if row.acceptance_reference == acceptance_reference]
        if proposal_reference is not None:
            rows = [row for row in rows if row.proposal_reference == proposal_reference]
        if revision_number is not None:
            rows = [row for row in rows if row.revision_number == revision_number]
        if state is not None:
            if state not in ACCEPTANCE_STATES:
                return error("invalid_filter", f"state must be one of {ACCEPTANCE_STATES}.", "state")
            rows = [row for row in rows if row.state == state]
        rows.sort(key=lambda row: (row.recorded_at, row.acceptance_reference), reverse=True)
        payload = [self._acceptance_row(row) for row in rows]
        window, total, next_offset = self._page(payload, limit, offset)
        return {
            "acceptances": window,
            "total": total,
            "limit": limit,
            "offset": offset,
            "next_offset": next_offset,
        }

    @tool
    def verify_acceptance(self, acceptance_reference: str) -> dict:
        """Re-check one recorded acceptance against its state and the current proposal revision.

        Args:
            acceptance_reference: Recorded acceptance reference, from list_acceptances or
                carried from SignoffDesk.

        Returns:
            The verdict (valid, stale_revision, superseded, voided, expired or fee_mismatch),
            scheduling_allowed, a reason, the acceptance and current revision numbers,
            required_revision_number, both fee totals and the recorded state.
        """
        if not isinstance(acceptance_reference, str) or not acceptance_reference.strip():
            return error("invalid_argument", "acceptance_reference must be a non-empty string.", "acceptance_reference")
        acc = self.config.acceptances.get(acceptance_reference)
        if acc is None:
            return error(
                "acceptance_not_found",
                "No acceptance handoff with that reference is recorded.",
                "acceptance_reference",
            )
        verdict, reason, current = self._verdict(acc)
        return {
            "acceptance_reference": acc.acceptance_reference,
            "proposal_reference": acc.proposal_reference,
            "verdict": verdict,
            "scheduling_allowed": verdict == "valid",
            "reason": reason,
            "acceptance_revision_number": acc.revision_number,
            "current_revision_number": current.revision_number if current else None,
            "required_revision_number": current.revision_number if current else None,
            "accepted_fee_total_usd": money(acc.accepted_fee_total_usd),
            "current_fee_total_usd": money(current.fee_total_usd) if current else None,
            "state": acc.state,
        }

    @tool
    def list_proposal_revisions(
        self,
        proposal_reference: Optional[str] = None,
        state: Optional[Literal["awaiting_approval", "accepted", "superseded", "withdrawn"]] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List recorded proposal revision standings and show which number is current.

        Args:
            proposal_reference: Exact proposal reference to filter on.
            state: Revision state filter.
            limit: Page size 1-100; defaults to 20.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            revisions newest issue first, each with is_current, state, fee_total_usd,
            asset_revision, export_reference, issued_at, valid_until, supersedes_revision
            and superseded_by_revision, plus total, limit, offset and next_offset.
        """
        limit, offset, bad = self._paging(limit, offset)
        if bad:
            return bad
        rows = list(self.config.proposal_revisions.values())
        if proposal_reference is not None:
            rows = [row for row in rows if row.proposal_reference == proposal_reference]
        if state is not None:
            if state not in PROPOSAL_REVISION_STATES:
                return error(
                    "invalid_filter",
                    f"state must be one of {PROPOSAL_REVISION_STATES}.",
                    "state",
                )
            rows = [row for row in rows if row.state == state]
        rows.sort(key=lambda row: (row.issued_at, row.proposal_reference, row.revision_number), reverse=True)
        current_by_proposal = {}
        for row in self.config.proposal_revisions.values():
            best = current_by_proposal.get(row.proposal_reference)
            if best is None or row.revision_number > best:
                current_by_proposal[row.proposal_reference] = row.revision_number
        payload = [
            {
                "proposal_reference": row.proposal_reference,
                "revision_number": row.revision_number,
                "is_current": current_by_proposal.get(row.proposal_reference) == row.revision_number,
                "state": row.state,
                "fee_total_usd": money(row.fee_total_usd),
                "currency": row.currency,
                "asset_revision": row.asset_revision,
                "export_reference": row.export_reference,
                "issued_at": row.issued_at,
                "valid_until": row.valid_until,
                "supersedes_revision": row.supersedes_revision,
                "superseded_by_revision": row.superseded_by_revision,
            }
            for row in rows
        ]
        window, total, next_offset = self._page(payload, limit, offset)
        return {
            "revisions": window,
            "total": total,
            "limit": limit,
            "offset": offset,
            "next_offset": next_offset,
        }

    # ------------------------------------------------------------------ #
    # tools: intake of peer records
    # ------------------------------------------------------------------ #
    @tool
    def record_proposal_revision(
        self,
        proposal_reference: str,
        revision_number: int,
        fee_total_usd: float,
        asset_revision: int,
        export_reference: str,
        issued_at: DateTimeStr,
        state: Optional[Literal["awaiting_approval", "accepted", "withdrawn"]] = None,
    ) -> dict:
        """Mirror a ProposalDesk revision; a higher revision makes existing acceptances stale.

        Args:
            proposal_reference: ProposalDesk proposal reference.
            revision_number: New revision number; must exceed every revision already
                recorded for that proposal.
            fee_total_usd: Revision fee total in USD with at most two decimals.
            asset_revision: DesignLibrary asset revision cited by this proposal revision.
            export_reference: Completed DesignLibrary export reference cited by the revision.
            issued_at: Issue instant with offset, not later than the current clock.
            state: awaiting_approval, accepted or withdrawn; defaults to awaiting_approval.

        Returns:
            The stored revision with valid_until, supersedes_revision and held_jobs listing
            every draft, scheduled or held job moved to held with acceptance_stale_revision.
        """
        try:
            proposal_reference = require_str(proposal_reference, "proposal_reference")
            revision_number = require_int(revision_number, "revision_number")
            asset_revision = require_int(asset_revision, "asset_revision")
            export_reference = require_str(export_reference, "export_reference")
            fee = require_number(fee_total_usd, "fee_total_usd")
        except ValueError as exc:
            return error("invalid_argument", str(exc), "proposal_reference")
        if revision_number < 1:
            return error("invalid_argument", "revision_number must be 1 or more.", "revision_number")
        if asset_revision < 1:
            return error("invalid_argument", "asset_revision must be 1 or more.", "asset_revision")
        if fee < 0:
            return error("invalid_argument", "fee_total_usd must not be negative.", "fee_total_usd")
        if not two_decimals_ok(fee):
            return error(
                "invalid_fee_precision",
                "fee_total_usd must carry at most two decimal places.",
                "fee_total_usd",
            )
        try:
            issued = parse_instant(issued_at)
        except ValueError as exc:
            return error("invalid_issued_at", str(exc), "issued_at")
        if issued > self._now():
            return error(
                "issued_at_in_future",
                f"issued_at {issued_at} is later than the current time {self._now_str()}.",
                "issued_at",
            )
        resolved_state = state if state is not None else "awaiting_approval"
        if resolved_state not in ("awaiting_approval", "accepted", "withdrawn"):
            return error(
                "invalid_state",
                "state must be awaiting_approval, accepted or withdrawn.",
                "state",
            )
        prior = self._current_revision(proposal_reference)
        if prior is not None and revision_number <= prior.revision_number:
            return error(
                "revision_not_increasing",
                f"Revision {prior.revision_number} is already recorded for {proposal_reference}; "
                f"the new revision number must be higher.",
                "revision_number",
            )
        key = _revision_key(proposal_reference, revision_number)
        if key in self.config.proposal_revisions:
            return error(
                "revision_not_increasing",
                f"Revision {revision_number} is already recorded for {proposal_reference}.",
                "revision_number",
            )
        valid_until = (to_local(issued).date() + timedelta(days=30)).isoformat()
        row = ProposalRevisionStanding(
            proposal_reference=proposal_reference,
            revision_number=revision_number,
            state=resolved_state,
            fee_total_usd=money(fee),
            currency="USD",
            asset_revision=asset_revision,
            export_reference=export_reference,
            issued_at=issued_at,
            valid_until=valid_until,
            supersedes_revision=prior.revision_number if prior is not None else None,
            superseded_by_revision=None,
            recorded_at=self._now_str(),
        )
        if prior is not None:
            prior.state = "superseded"
            prior.superseded_by_revision = revision_number
        self.config.proposal_revisions[key] = row

        held_jobs: List[dict] = []
        for job in sorted(self.config.jobs.values(), key=lambda item: item.job_reference):
            if job.proposal_reference != proposal_reference:
                continue
            if job.status in ("draft", "scheduled", "held"):
                held_jobs.append(
                    self._apply_hold(
                        job,
                        "acceptance_stale_revision",
                        f"Proposal revision {revision_number} was issued; acceptance "
                        f"{job.acceptance_reference} names revision {job.revision_number}.",
                        f"Revision {revision_number} issued for {proposal_reference}.",
                    )
                )
        return {
            "proposal_reference": row.proposal_reference,
            "revision_number": row.revision_number,
            "state": row.state,
            "fee_total_usd": money(row.fee_total_usd),
            "currency": row.currency,
            "asset_revision": row.asset_revision,
            "export_reference": row.export_reference,
            "issued_at": row.issued_at,
            "valid_until": row.valid_until,
            "supersedes_revision": row.supersedes_revision,
            "held_jobs": held_jobs,
        }

    @tool
    def record_acceptance_handoff(
        self,
        acceptance_reference: str,
        envelope_reference: str,
        proposal_reference: str,
        revision_number: int,
        asset_reference: str,
        asset_revision: int,
        export_reference: str,
        accepted_fee_total_usd: float,
        signer_name: str,
        signer_role: str,
        signed_at: DateTimeStr,
        studio_signer_name: str,
        studio_signed_at: DateTimeStr,
        state: Literal["completed", "superseded", "voided", "expired"],
        completed_at: Optional[DateTimeStr] = None,
        superseded_by_revision: Optional[int] = None,
    ) -> dict:
        """Mirror a SignoffDesk acceptance so the producer has an inspectable basis for scheduling.

        Args:
            acceptance_reference: SignoffDesk acceptance reference; must be new here.
            envelope_reference: SignoffDesk envelope the acceptance came from.
            proposal_reference: Proposal reference; must already have a recorded revision.
            revision_number: Proposal revision the acceptance names; never rewritten later.
            asset_reference: DesignLibrary asset reference cited by the acceptance.
            asset_revision: DesignLibrary asset revision cited (not a proposal revision).
            export_reference: Completed DesignLibrary export reference cited.
            accepted_fee_total_usd: Accepted fee in USD with at most two decimals.
            signer_name: Client signatory name.
            signer_role: SignoffDesk role label, normally client_signatory.
            signed_at: Client signing instant with offset, not later than the current clock.
            studio_signer_name: Studio countersigner name.
            studio_signed_at: Countersigning instant with offset.
            state: completed, superseded, voided or expired.
            completed_at: Envelope completion instant; required when state is completed.
            superseded_by_revision: Revision that superseded this acceptance; required when
                state is superseded.

        Returns:
            The recorded acceptance with scheduling_valid, validity_reason, recorded_at and
            affected_jobs listing any job re-held by this intake.
        """
        try:
            acceptance_reference = require_str(acceptance_reference, "acceptance_reference")
            envelope_reference = require_str(envelope_reference, "envelope_reference")
            proposal_reference = require_str(proposal_reference, "proposal_reference")
            revision_number = require_int(revision_number, "revision_number")
            asset_reference = require_str(asset_reference, "asset_reference")
            asset_revision = require_int(asset_revision, "asset_revision")
            export_reference = require_str(export_reference, "export_reference")
            fee = require_number(accepted_fee_total_usd, "accepted_fee_total_usd")
            signer_name = require_str(signer_name, "signer_name")
            signer_role = require_str(signer_role, "signer_role")
            studio_signer_name = require_str(studio_signer_name, "studio_signer_name")
        except ValueError as exc:
            return error("invalid_argument", str(exc), "acceptance_reference")
        if acceptance_reference in self.config.acceptances:
            return error(
                "acceptance_already_recorded",
                "An acceptance with that reference is already recorded.",
                "acceptance_reference",
            )
        if revision_number < 1:
            return error("invalid_argument", "revision_number must be 1 or more.", "revision_number")
        if asset_revision < 1:
            return error("invalid_argument", "asset_revision must be 1 or more.", "asset_revision")
        if fee < 0:
            return error("invalid_argument", "accepted_fee_total_usd must not be negative.", "accepted_fee_total_usd")
        if not two_decimals_ok(fee):
            return error(
                "invalid_fee_precision",
                "accepted_fee_total_usd must carry at most two decimal places.",
                "accepted_fee_total_usd",
            )
        if state not in ACCEPTANCE_STATES:
            return error(
                "invalid_state",
                f"state must be one of {ACCEPTANCE_STATES}.",
                "state",
            )
        if self._current_revision(proposal_reference) is None:
            return error(
                "proposal_revision_not_recorded",
                f"No proposal revision is recorded for {proposal_reference}; record the current "
                f"revision with record_proposal_revision first.",
                "proposal_reference",
            )
        try:
            signed = parse_instant(signed_at)
            studio_signed = parse_instant(studio_signed_at)
        except ValueError as exc:
            return error("invalid_signed_at", str(exc), "signed_at")
        if signed > self._now():
            return error(
                "signed_at_in_future",
                f"signed_at {signed_at} is later than the current time {self._now_str()}.",
                "signed_at",
            )
        if studio_signed > self._now():
            return error(
                "signed_at_in_future",
                f"studio_signed_at {studio_signed_at} is later than the current time {self._now_str()}.",
                "studio_signed_at",
            )
        if studio_signed < signed:
            return error(
                "invalid_signed_at",
                "studio_signed_at must not precede signed_at.",
                "studio_signed_at",
            )
        if state == "completed":
            if completed_at is None:
                return error(
                    "completed_at_required",
                    "completed_at is required when state is completed.",
                    "completed_at",
                )
            try:
                completed = parse_instant(completed_at)
            except ValueError as exc:
                return error("invalid_completed_at", str(exc), "completed_at")
            if completed > self._now():
                return error(
                    "completed_at_in_future",
                    f"completed_at {completed_at} is later than the current time {self._now_str()}.",
                    "completed_at",
                )
            if completed < studio_signed:
                return error(
                    "invalid_completed_at",
                    "completed_at must not precede studio_signed_at.",
                    "completed_at",
                )
        elif completed_at is not None:
            return error(
                "completed_at_not_allowed",
                "completed_at may only be supplied when state is completed.",
                "completed_at",
            )
        if state == "superseded":
            if superseded_by_revision is None:
                return error(
                    "superseded_by_required",
                    "superseded_by_revision is required when state is superseded.",
                    "superseded_by_revision",
                )
            try:
                superseded_by_revision = require_int(superseded_by_revision, "superseded_by_revision")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "superseded_by_revision")
        else:
            superseded_by_revision = None

        row = AcceptanceHandoff(
            acceptance_reference=acceptance_reference,
            envelope_reference=envelope_reference,
            proposal_reference=proposal_reference,
            revision_number=revision_number,
            asset_reference=asset_reference,
            asset_revision=asset_revision,
            export_reference=export_reference,
            accepted_fee_total_usd=money(fee),
            currency="USD",
            signer_name=signer_name,
            signer_role=signer_role,
            signed_at=signed_at,
            signed_at_local=render_local(signed),
            studio_signer_name=studio_signer_name,
            studio_signed_at=studio_signed_at,
            state=state,
            superseded_by_revision=superseded_by_revision,
            completed_at=completed_at if state == "completed" else None,
            recorded_at=self._now_str(),
            recorded_by=ACTOR,
            corrected_from=None,
        )
        self.config.acceptances[acceptance_reference] = row

        affected: List[dict] = []
        for job in sorted(self.config.jobs.values(), key=lambda item: item.job_reference):
            if job.acceptance_reference != acceptance_reference:
                continue
            if job.status in ("cancelled", "kickoff_confirmed"):
                continue
            verdict = self._job_acceptance_verdict(job)
            if verdict == "valid":
                continue
            code = self._hold_code_for(verdict)
            affected.append(
                self._apply_hold(job, code, self._verdict(row)[1], "Acceptance handoff re-recorded.")
            )
        payload = self._acceptance_row(row)
        return {
            "acceptance_reference": payload["acceptance_reference"],
            "proposal_reference": payload["proposal_reference"],
            "revision_number": payload["revision_number"],
            "state": payload["state"],
            "scheduling_valid": payload["scheduling_valid"],
            "validity_reason": payload["validity_reason"],
            "recorded_at": row.recorded_at,
            "affected_jobs": affected,
        }

    @tool
    def correct_acceptance_handoff(
        self,
        acceptance_reference: str,
        reason: str,
        new_acceptance_reference: Optional[str] = None,
        revision_number: Optional[int] = None,
        accepted_fee_total_usd: Optional[float] = None,
        signer_name: Optional[str] = None,
        signer_role: Optional[str] = None,
        signed_at: Optional[DateTimeStr] = None,
        studio_signed_at: Optional[DateTimeStr] = None,
        state: Optional[Literal["completed", "superseded", "voided", "expired"]] = None,
        envelope_reference: Optional[str] = None,
        proposal_reference: Optional[str] = None,
        export_reference: Optional[str] = None,
        asset_reference: Optional[str] = None,
        asset_revision: Optional[int] = None,
        completed_at: Optional[DateTimeStr] = None,
        superseded_by_revision: Optional[int] = None,
    ) -> dict:
        """Repair a mis-keyed acceptance with a before/after audit and re-evaluate bound jobs.

        Args:
            acceptance_reference: The recorded acceptance to correct.
            reason: Why the correction is made; stored on the audit event.
            new_acceptance_reference: Replacement reference when the original was keyed
                wrong; must be unique in StudioFloor.
            revision_number: Corrected proposal revision number.
            accepted_fee_total_usd: Corrected accepted fee in USD, at most two decimals.
            signer_name: Corrected client signatory name.
            signer_role: Corrected signer role label.
            signed_at: Corrected client signing instant with offset.
            studio_signed_at: Corrected studio countersigning instant with offset.
            state: Corrected acceptance state.
            envelope_reference: Corrected envelope reference.
            proposal_reference: Corrected proposal reference; must already have a revision.
            export_reference: Corrected DesignLibrary export reference.
            asset_reference: Corrected DesignLibrary asset reference.
            asset_revision: Corrected DesignLibrary asset revision.
            completed_at: Corrected envelope completion instant.
            superseded_by_revision: Corrected superseding revision number.

        Returns:
            The corrected acceptance with scheduling_valid, validity_reason, corrected_from
            and affected_jobs showing every bound job re-held by the correction.
        """
        try:
            acceptance_reference = require_str(acceptance_reference, "acceptance_reference")
            reason = require_str(reason, "reason")
        except ValueError as exc:
            return error("invalid_argument", str(exc), "acceptance_reference")
        acc = self.config.acceptances.get(acceptance_reference)
        if acc is None:
            return error(
                "acceptance_not_found",
                "No acceptance handoff with that reference is recorded.",
                "acceptance_reference",
            )
        updates: Dict[str, object] = {}
        new_reference = acc.acceptance_reference
        if new_acceptance_reference is not None:
            try:
                new_reference = require_str(new_acceptance_reference, "new_acceptance_reference")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "new_acceptance_reference")
            if new_reference != acc.acceptance_reference and new_reference in self.config.acceptances:
                return error(
                    "acceptance_already_recorded",
                    f"An acceptance with reference {new_reference} is already recorded.",
                    "new_acceptance_reference",
                )
            if new_reference != acc.acceptance_reference:
                updates["acceptance_reference"] = new_reference
        for field_name, value in (
            ("envelope_reference", envelope_reference),
            ("signer_name", signer_name),
            ("signer_role", signer_role),
            ("export_reference", export_reference),
            ("asset_reference", asset_reference),
        ):
            if value is None:
                continue
            try:
                updates[field_name] = require_str(value, field_name)
            except ValueError as exc:
                return error("invalid_argument", str(exc), field_name)
        if proposal_reference is not None:
            try:
                proposal_reference = require_str(proposal_reference, "proposal_reference")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "proposal_reference")
            if self._current_revision(proposal_reference) is None:
                return error(
                    "proposal_revision_not_recorded",
                    f"No proposal revision is recorded for {proposal_reference}.",
                    "proposal_reference",
                )
            updates["proposal_reference"] = proposal_reference
        if revision_number is not None:
            try:
                revision_number = require_int(revision_number, "revision_number")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "revision_number")
            if revision_number < 1:
                return error("invalid_argument", "revision_number must be 1 or more.", "revision_number")
            updates["revision_number"] = revision_number
        if asset_revision is not None:
            try:
                asset_revision = require_int(asset_revision, "asset_revision")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "asset_revision")
            if asset_revision < 1:
                return error("invalid_argument", "asset_revision must be 1 or more.", "asset_revision")
            updates["asset_revision"] = asset_revision
        if superseded_by_revision is not None:
            try:
                superseded_by_revision = require_int(superseded_by_revision, "superseded_by_revision")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "superseded_by_revision")
            updates["superseded_by_revision"] = superseded_by_revision
        if accepted_fee_total_usd is not None:
            try:
                fee = require_number(accepted_fee_total_usd, "accepted_fee_total_usd")
            except ValueError as exc:
                return error("invalid_argument", str(exc), "accepted_fee_total_usd")
            if fee < 0:
                return error("invalid_argument", "accepted_fee_total_usd must not be negative.", "accepted_fee_total_usd")
            if not two_decimals_ok(fee):
                return error(
                    "invalid_fee_precision",
                    "accepted_fee_total_usd must carry at most two decimal places.",
                    "accepted_fee_total_usd",
                )
            updates["accepted_fee_total_usd"] = money(fee)
        if state is not None:
            if state not in ACCEPTANCE_STATES:
                return error("invalid_state", f"state must be one of {ACCEPTANCE_STATES}.", "state")
            updates["state"] = state
        if signed_at is not None:
            try:
                signed = parse_instant(signed_at)
            except ValueError as exc:
                return error("invalid_signed_at", str(exc), "signed_at")
            if signed > self._now():
                return error(
                    "signed_at_in_future",
                    f"signed_at {signed_at} is later than the current time {self._now_str()}.",
                    "signed_at",
                )
            updates["signed_at"] = signed_at
            updates["signed_at_local"] = render_local(signed)
        if studio_signed_at is not None:
            try:
                studio_signed = parse_instant(studio_signed_at)
            except ValueError as exc:
                return error("invalid_signed_at", str(exc), "studio_signed_at")
            if studio_signed > self._now():
                return error(
                    "signed_at_in_future",
                    f"studio_signed_at {studio_signed_at} is later than the current time {self._now_str()}.",
                    "studio_signed_at",
                )
            updates["studio_signed_at"] = studio_signed_at
        if completed_at is not None:
            try:
                completed = parse_instant(completed_at)
            except ValueError as exc:
                return error("invalid_completed_at", str(exc), "completed_at")
            if completed > self._now():
                return error(
                    "completed_at_in_future",
                    f"completed_at {completed_at} is later than the current time {self._now_str()}.",
                    "completed_at",
                )
            updates["completed_at"] = completed_at

        corrected_from: Dict[str, str] = {}
        effective: Dict[str, object] = {}
        for field_name in (
            "acceptance_reference",
            "envelope_reference",
            "proposal_reference",
            "revision_number",
            "asset_reference",
            "asset_revision",
            "export_reference",
            "accepted_fee_total_usd",
            "signer_name",
            "signer_role",
            "signed_at",
            "signed_at_local",
            "studio_signed_at",
            "state",
            "superseded_by_revision",
            "completed_at",
        ):
            if field_name in updates:
                old_value = getattr(acc, field_name)
                new_value = updates[field_name]
                if old_value != new_value:
                    corrected_from[field_name] = "" if old_value is None else str(old_value)
                    effective[field_name] = new_value
        if not effective:
            return error(
                "nothing_to_correct",
                "No corrected field differs from the recorded acceptance.",
                "reason",
            )
        resolved_state = effective.get("state", acc.state)
        resolved_superseded = effective.get("superseded_by_revision", acc.superseded_by_revision)
        if resolved_state == "completed" and effective.get("completed_at", acc.completed_at) is None:
            return error(
                "completed_at_required",
                "completed_at is required when state is completed.",
                "completed_at",
            )
        if resolved_state == "superseded" and resolved_superseded is None:
            return error(
                "superseded_by_required",
                "superseded_by_revision is required when state is superseded.",
                "superseded_by_revision",
            )
        if resolved_state != "superseded":
            effective["superseded_by_revision"] = None
            resolved_superseded = None
        if resolved_state != "completed":
            effective["completed_at"] = None

        old_reference = acc.acceptance_reference
        for field_name, value in effective.items():
            setattr(acc, field_name, value)
        acc.corrected_from = dict(corrected_from)
        if acc.acceptance_reference != old_reference:
            del self.config.acceptances[old_reference]
            self.config.acceptances[acc.acceptance_reference] = acc
            for job in self.config.jobs.values():
                if job.acceptance_reference == old_reference:
                    job.acceptance_reference = acc.acceptance_reference

        affected: List[dict] = []
        bound_jobs = [
            job
            for job in sorted(self.config.jobs.values(), key=lambda item: item.job_reference)
            if job.acceptance_reference == acc.acceptance_reference
        ]
        for job in bound_jobs:
            self._event(
                job.job_reference,
                "acceptance_corrected",
                reason,
                dict(corrected_from),
                {key: str(value) for key, value in effective.items()},
            )
            if job.status in ("cancelled", "kickoff_confirmed"):
                continue
            verdict = self._job_acceptance_verdict(job)
            if verdict == "valid":
                continue
            affected.append(
                self._apply_hold(
                    job,
                    self._hold_code_for(verdict),
                    self._verdict(acc)[1],
                    f"Acceptance {acc.acceptance_reference} corrected: {reason}",
                )
            )
        payload = self._acceptance_row(acc)
        return {
            "acceptance_reference": payload["acceptance_reference"],
            "revision_number": payload["revision_number"],
            "state": payload["state"],
            "scheduling_valid": payload["scheduling_valid"],
            "validity_reason": payload["validity_reason"],
            "corrected_from": acc.corrected_from,
            "affected_jobs": affected,
        }

    @tool
    def list_team_members(
        self,
        window_from: Optional[DateTimeStr] = None,
        window_to: Optional[DateTimeStr] = None,
    ) -> dict:
        """Read the seeded design roster with role eligibility and current kickoff bookings.

        Args:
            window_from: Start of the availability window as an instant with offset; used
                only to filter booked_kickoffs. Supply together with window_to.
            window_to: End of the availability window as an instant with offset; must be
                after window_from.

        Returns:
            members with role_codes, active, studio_hours_only and booked_kickoffs
            (job_reference, start_at, end_at) on non-cancelled jobs, plus total.
        """
        start = None
        end = None
        if (window_from is None) != (window_to is None):
            return error(
                "invalid_window",
                "window_from and window_to must be supplied together.",
                "window_to" if window_to is None else "window_from",
            )
        if window_from is not None and window_to is not None:
            try:
                start = parse_instant(window_from)
                end = parse_instant(window_to)
            except ValueError as exc:
                return error("invalid_window", str(exc), "window_from")
            if end <= start:
                return error("invalid_window", "window_to must be after window_from.", "window_to")
        members = sorted(self.config.team_members.values(), key=lambda row: row.team_member_reference)
        payload = []
        for member in members:
            bookings = []
            for job_reference, booked_start, booked_end in self._member_bookings(member.team_member_reference):
                if start is not None and end is not None:
                    if not (booked_start < end and start < booked_end):
                        continue
                bookings.append(
                    {
                        "job_reference": job_reference,
                        "start_at": render_local(booked_start),
                        "end_at": render_local(booked_end),
                    }
                )
            bookings.sort(key=lambda row: (row["start_at"], row["job_reference"]))
            payload.append(
                {
                    "team_member_reference": member.team_member_reference,
                    "name": member.name,
                    "role_codes": list(member.role_codes),
                    "active": member.active,
                    "studio_hours_only": member.studio_hours_only,
                    "booked_kickoffs": bookings,
                }
            )
        return {"members": payload, "total": len(payload)}

    @tool
    def open_production_job(self, acceptance_reference: str) -> dict:
        """Open a draft production job from a scheduling-valid signed acceptance.

        Args:
            acceptance_reference: Acceptance reference from list_acceptances or
                verify_acceptance; it must name the current proposal revision, match that
                revision's fee and be completed.

        Returns:
            The new draft job with its job_reference plus copied proposal reference,
            revision, accepted fee, USD currency, status and empty assignments, milestones,
            deposit_invoice and deposit_invoices history.
        """
        if not isinstance(acceptance_reference, str) or not acceptance_reference.strip():
            return error("invalid_argument", "acceptance_reference must be a non-empty string.", "acceptance_reference")
        acc = self.config.acceptances.get(acceptance_reference)
        if acc is None:
            return error(
                "acceptance_not_found",
                "No acceptance handoff with that reference is recorded.",
                "acceptance_reference",
            )
        for job in self.config.jobs.values():
            if job.acceptance_reference == acceptance_reference and job.status != "cancelled":
                return error(
                    "acceptance_already_scheduled",
                    f"Acceptance {acceptance_reference} already authorizes {job.job_reference} "
                    f"({job.status}).",
                    "acceptance_reference",
                )
        verdict, reason, current = self._verdict(acc)
        if verdict != "valid":
            return error(
                "acceptance_not_scheduling_valid",
                f"{reason} Nothing was created.",
                "acceptance_reference",
            )
        job_reference = self._next_job_ref()
        job = ProductionJob(
            job_reference=job_reference,
            proposal_reference=acc.proposal_reference,
            acceptance_reference=acc.acceptance_reference,
            revision_number=acc.revision_number,
            accepted_fee_total_usd=money(acc.accepted_fee_total_usd),
            currency="USD",
            status="draft",
            created_at=self._now_str(),
            updated_at=self._now_str(),
        )
        self.config.jobs[job_reference] = job
        self._event(
            job_reference,
            "job_opened",
            None,
            None,
            {
                "status": "draft",
                "acceptance_reference": job.acceptance_reference,
                "revision_number": str(job.revision_number),
            },
        )
        return self._job_payload(job)

    @tool
    def assign_team_member(
        self,
        job_reference: str,
        team_member_reference: str,
        role_code: Literal["design_lead", "designer", "production_artist"],
    ) -> dict:
        """Assign an active roster member to a job in one role they are eligible for.

        Args:
            job_reference: Job reference from list_jobs or open_production_job.
            team_member_reference: Roster reference from list_team_members.
            role_code: Role on this job; the member's role_codes must include it.

        Returns:
            The assignment with assignment_reference, member name, role, assigned_at,
            released_at null and the resulting job_status. A kickoff overlap on another
            job is refused with kickoff_conflict and nothing is written.
        """
        for value, field_name in (
            (job_reference, "job_reference"),
            (team_member_reference, "team_member_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return error("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        if role_code not in ROLE_CODES:
            return error("invalid_role", f"role_code must be one of {ROLE_CODES}.", "role_code")
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status in ("cancelled", "kickoff_confirmed"):
            return error(
                "job_closed",
                f"{job_reference} is {job.status}; the team cannot be changed.",
                "job_reference",
            )
        member = self.config.team_members.get(team_member_reference)
        if member is None:
            return error(
                "team_member_not_found",
                "No roster member with that reference exists.",
                "team_member_reference",
            )
        if not member.active:
            return error(
                "team_member_inactive",
                f"{member.team_member_reference} ({member.name}) is inactive and cannot receive "
                f"new assignments.",
                "team_member_reference",
            )
        if role_code not in member.role_codes:
            return error(
                "role_not_eligible",
                f"{member.team_member_reference} ({member.name}) holds {list(member.role_codes)} "
                f"and cannot fill {role_code}.",
                "role_code",
            )
        for existing in self._active_assignments(job.job_reference):
            if existing.team_member_reference == member.team_member_reference and existing.role_code == role_code:
                return error(
                    "assignment_exists",
                    f"{member.team_member_reference} is already assigned as {role_code} on {job_reference}.",
                    "team_member_reference",
                )
        interval = self._kickoff_interval(job.job_reference)
        if interval is not None:
            for other_job, other_start, other_end in self._member_bookings(
                member.team_member_reference, exclude_job=job.job_reference
            ):
                if interval[0] < other_end and other_start < interval[1]:
                    return error(
                        "kickoff_conflict",
                        f"{member.team_member_reference} is already booked for kickoff "
                        f"{render_local(other_start)} on {other_job}.",
                        "team_member_reference",
                    )
        assignment = JobAssignment(
            assignment_reference=self._next_assignment_ref(),
            job_reference=job.job_reference,
            team_member_reference=member.team_member_reference,
            team_member_name=member.name,
            role_code=role_code,
            assigned_at=self._now_str(),
            released_at=None,
        )
        self.config.assignments[assignment.assignment_reference] = assignment
        previous_status = job.status
        self._maybe_schedule(job)
        self._event(
            job.job_reference,
            "team_assigned",
            None,
            None,
            {
                "assignment_reference": assignment.assignment_reference,
                "team_member_reference": assignment.team_member_reference,
                "role_code": assignment.role_code,
            },
        )
        if job.status != previous_status:
            self._event(
                job.job_reference,
                "milestone_booked",
                "Schedule completed: design lead assigned and all three milestones booked.",
                {"status": previous_status},
                {"status": job.status},
            )
        return {
            "assignment_reference": assignment.assignment_reference,
            "job_reference": assignment.job_reference,
            "team_member_reference": assignment.team_member_reference,
            "team_member_name": assignment.team_member_name,
            "role_code": assignment.role_code,
            "assigned_at": assignment.assigned_at,
            "released_at": assignment.released_at,
            "job_status": job.status,
        }

    @tool
    def release_team_member(self, job_reference: str, team_member_reference: str) -> dict:
        """End a member's active assignment on a job so their kickoff capacity is freed.

        Args:
            job_reference: Job reference.
            team_member_reference: Member whose active assignment should end.

        Returns:
            The released assignment with released_at and active_design_leads counted after
            the release; the job keeps its status and its history stays readable.
        """
        for value, field_name in (
            (job_reference, "job_reference"),
            (team_member_reference, "team_member_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return error("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status in ("cancelled", "kickoff_confirmed"):
            return error(
                "job_closed",
                f"{job_reference} is {job.status}; the team cannot be changed.",
                "job_reference",
            )
        target = None
        for row in self._active_assignments(job.job_reference):
            if row.team_member_reference == team_member_reference:
                target = row
                break
        if target is None:
            return error(
                "assignment_not_found",
                f"{team_member_reference} has no active assignment on {job_reference}.",
                "team_member_reference",
            )
        target.released_at = self._now_str()
        job.updated_at = self._now_str()
        self._event(
            job.job_reference,
            "team_released",
            None,
            {
                "assignment_reference": target.assignment_reference,
                "team_member_reference": target.team_member_reference,
                "role_code": target.role_code,
            },
            {"released_at": target.released_at},
        )
        active_leads = sum(
            1 for row in self._active_assignments(job.job_reference) if row.role_code == "design_lead"
        )
        return {
            "assignment_reference": target.assignment_reference,
            "job_reference": target.job_reference,
            "team_member_reference": target.team_member_reference,
            "role_code": target.role_code,
            "assigned_at": target.assigned_at,
            "released_at": target.released_at,
            "active_design_leads": active_leads,
        }

    @tool
    def book_milestone(
        self,
        job_reference: str,
        milestone_type: Literal["kickoff", "review", "delivery"],
        start_at: Optional[DateTimeStr] = None,
        end_at: Optional[DateTimeStr] = None,
        start_date: Optional[DateStr] = None,
    ) -> dict:
        """Book the kickoff, review or delivery milestone on a job inside studio rules.

        Args:
            job_reference: Job reference.
            milestone_type: kickoff (timed), review or delivery (date-only).
            start_at: Kickoff start instant with offset, inside 09:00-17:30
                America/New_York on a Monday-Friday; required for kickoff.
            end_at: Kickoff end instant with offset, same local day; required for kickoff.
            start_date: YYYY-MM-DD date for review or delivery; required for those types.

        Returns:
            The stored milestone with milestone_reference, type, all_day, its date or
            start/end instants, status, sequence and the resulting job_status.
        """
        if not isinstance(job_reference, str) or not job_reference.strip():
            return error("invalid_argument", "job_reference must be a non-empty string.", "job_reference")
        if milestone_type not in MILESTONE_TYPES:
            return error("invalid_milestone_type", f"milestone_type must be one of {MILESTONE_TYPES}.", "milestone_type")
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status in ("cancelled", "kickoff_confirmed"):
            return error(
                "job_closed",
                f"{job_reference} is {job.status}; milestones cannot be booked.",
                "job_reference",
            )
        if self._milestone_of(job.job_reference, milestone_type) is not None:
            return error(
                "milestone_exists",
                f"{job_reference} already has a {milestone_type} milestone; use "
                f"reschedule_milestone to change its date.",
                "milestone_type",
            )
        acc = self.config.acceptances.get(job.acceptance_reference)
        signed_date = self._acceptance_signed_date(acc)
        schedule = self._schedule_values(job.job_reference)
        if milestone_type == "kickoff":
            if start_at is None or end_at is None:
                return error(
                    "kickoff_times_required",
                    "start_at and end_at instants with offset are required for a kickoff milestone.",
                    "start_at",
                )
            if start_date is not None:
                return error(
                    "start_date_not_allowed",
                    "start_date is only for review and delivery; the kickoff is timed.",
                    "start_date",
                )
            try:
                start = parse_instant(start_at)
                end = parse_instant(end_at)
            except ValueError as exc:
                return error("invalid_instant", str(exc), "start_at")
            bad = self._kickoff_interval_error(start, end, signed_date, "start_at")
            if bad:
                return bad
            has_lead = any(
                row.role_code == "design_lead" for row in self._active_assignments(job.job_reference)
            )
            if not has_lead:
                return error(
                    "design_lead_required",
                    "Assign an active design_lead to the job before booking the kickoff.",
                    "job_reference",
                )
            bad = self._capacity_error(job, start, end, "start_at")
            if bad:
                return bad
            schedule["kickoff"] = {"kind": "timed", "start": start, "end": end}
            bad = self._ordering_error(schedule, "start_at")
            if bad:
                return bad
        else:
            if start_date is None:
                return error(
                    "start_date_required",
                    f"start_date in YYYY-MM-DD form is required for a {milestone_type} milestone.",
                    "start_date",
                )
            if start_at is not None or end_at is not None:
                return error(
                    "start_at_not_allowed",
                    "start_at and end_at are only for the timed kickoff milestone.",
                    "start_at",
                )
            try:
                when = parse_date_strict(start_date)
            except ValueError as exc:
                return error("invalid_date", str(exc), "start_date")
            bad = self._milestone_date_error(when, signed_date, "start_date")
            if bad:
                return bad
            schedule[milestone_type] = {"kind": "date", "date": when}
            bad = self._ordering_error(schedule, "start_date")
            if bad:
                return bad

        milestone = Milestone(
            milestone_reference=self._next_milestone_ref(),
            job_reference=job.job_reference,
            milestone_type=milestone_type,
            all_day=milestone_type != "kickoff",
            start_date=None if milestone_type == "kickoff" else start_date,
            start_at=None if milestone_type == "kickoff" else None,
            end_at=None if milestone_type == "kickoff" else None,
            status="planned",
            sequence=SEQUENCE[milestone_type],
            rescheduled_from=None,
            created_at=self._now_str(),
            updated_at=self._now_str(),
        )
        if milestone_type == "kickoff":
            milestone.start_at = start_at
            milestone.end_at = end_at
        self.config.milestones[milestone.milestone_reference] = milestone
        previous_status = job.status
        self._maybe_schedule(job)
        self._event(
            job.job_reference,
            "milestone_booked",
            None,
            None,
            {
                "milestone_reference": milestone.milestone_reference,
                "milestone_type": milestone.milestone_type,
                "start_date": milestone.start_date or "",
                "start_at": milestone.start_at or "",
                "status": milestone.status,
            },
        )
        if job.status != previous_status:
            self._event(
                job.job_reference,
                "milestone_booked",
                "Schedule completed: design lead assigned and all three milestones booked.",
                {"status": previous_status},
                {"status": job.status},
            )
        payload = self._milestone_payload(milestone)
        payload["job_status"] = job.status
        return payload

    @tool
    def reschedule_milestone(
        self,
        job_reference: str,
        milestone_type: Literal["kickoff", "review", "delivery"],
        reason: str,
        start_at: Optional[DateTimeStr] = None,
        end_at: Optional[DateTimeStr] = None,
        start_date: Optional[DateStr] = None,
    ) -> dict:
        """Re-date an existing milestone with a reason and a before/after audit.

        Args:
            job_reference: Job reference.
            milestone_type: Which milestone of the job to move.
            reason: Why the date is changing; stored on the audit event.
            start_at: New kickoff start instant with offset; required when moving a kickoff.
            end_at: New kickoff end instant with offset; required when moving a kickoff.
            start_date: New YYYY-MM-DD date for review or delivery; required for those types.

        Returns:
            The milestone with its new date or instants, status rescheduled,
            rescheduled_from holding the previous value, updated_at and job_status.
        """
        for value, field_name in ((job_reference, "job_reference"), (reason, "reason")):
            if not isinstance(value, str) or not value.strip():
                return error("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        if milestone_type not in MILESTONE_TYPES:
            return error("invalid_milestone_type", f"milestone_type must be one of {MILESTONE_TYPES}.", "milestone_type")
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status in ("cancelled", "kickoff_confirmed"):
            return error(
                "job_closed",
                f"{job_reference} is {job.status}; milestones cannot be rescheduled.",
                "job_reference",
            )
        milestone = self._milestone_of(job.job_reference, milestone_type)
        if milestone is None:
            return error(
                "milestone_not_found",
                f"{job_reference} has no active {milestone_type} milestone to reschedule.",
                "milestone_type",
            )
        acc = self.config.acceptances.get(job.acceptance_reference)
        signed_date = self._acceptance_signed_date(acc)
        schedule = self._schedule_values(job.job_reference)
        schedule.pop(milestone_type, None)
        before = {
            "milestone_type": milestone.milestone_type,
            "start_date": milestone.start_date or "",
            "start_at": milestone.start_at or "",
            "end_at": milestone.end_at or "",
            "status": milestone.status,
        }
        if milestone_type == "kickoff":
            if start_at is None or end_at is None:
                return error(
                    "kickoff_times_required",
                    "start_at and end_at instants with offset are required to move a kickoff.",
                    "start_at",
                )
            try:
                start = parse_instant(start_at)
                end = parse_instant(end_at)
            except ValueError as exc:
                return error("invalid_instant", str(exc), "start_at")
            bad = self._kickoff_interval_error(start, end, signed_date, "start_at")
            if bad:
                return bad
            bad = self._capacity_error(job, start, end, "start_at")
            if bad:
                return bad
            schedule["kickoff"] = {"kind": "timed", "start": start, "end": end}
            bad = self._ordering_error(schedule, "start_at")
            if bad:
                return bad
            previous_value = milestone.start_at
            milestone.start_at = start_at
            milestone.end_at = end_at
            milestone.start_date = None
        else:
            if start_date is None:
                return error(
                    "start_date_required",
                    f"start_date in YYYY-MM-DD form is required to move a {milestone_type} milestone.",
                    "start_date",
                )
            try:
                when = parse_date_strict(start_date)
            except ValueError as exc:
                return error("invalid_date", str(exc), "start_date")
            bad = self._milestone_date_error(when, signed_date, "start_date")
            if bad:
                return bad
            schedule[milestone_type] = {"kind": "date", "date": when}
            bad = self._ordering_error(schedule, "start_date")
            if bad:
                return bad
            previous_value = milestone.start_date
            milestone.start_date = start_date
            milestone.start_at = None
            milestone.end_at = None
        milestone.rescheduled_from = previous_value
        milestone.status = "rescheduled"
        milestone.updated_at = self._now_str()
        job.updated_at = self._now_str()
        after = {
            "milestone_type": milestone.milestone_type,
            "start_date": milestone.start_date or "",
            "start_at": milestone.start_at or "",
            "end_at": milestone.end_at or "",
            "status": milestone.status,
        }
        self._event(job.job_reference, "milestone_rescheduled", reason, before, after)
        payload = self._milestone_payload(milestone)
        payload["job_status"] = job.status
        return payload

    # ------------------------------------------------------------------ #
    # helpers used by the hold / release / deposit / kickoff tools
    # ------------------------------------------------------------------ #
    def _verdict_of_job(self, job: ProductionJob):
        acc = self.config.acceptances.get(job.acceptance_reference)
        if acc is None:
            return (
                "stale_revision",
                f"Acceptance {job.acceptance_reference} is not recorded in StudioFloor.",
                self._current_revision(job.proposal_reference),
            )
        return self._verdict(acc)

    @tool
    def hold_job(
        self,
        job_reference: str,
        hold_reason_code: Literal[
            "acceptance_missing",
            "acceptance_stale_revision",
            "acceptance_superseded",
            "acceptance_voided",
            "scope_change_pending_approval",
            "team_unavailable",
            "client_request",
            "deposit_unconfirmed",
        ],
        hold_note: Optional[str] = None,
    ) -> dict:
        """Place a job on hold with a coded reason, keeping its dates readable but not standing.

        Args:
            job_reference: Job reference from list_jobs or open_production_job.
            hold_reason_code: One of the catalog hold reason codes. The acceptance_missing,
                acceptance_stale_revision, acceptance_superseded and acceptance_voided codes
                must match the acceptance's actual recorded state or the current-revision
                comparison, otherwise the call is refused and nothing changes.
            hold_note: Optional short note explaining the hold; stored on the job.

        Returns:
            The job reference with status held, hold_reason_code, hold_note, held_at, its
            acceptance reference, the job revision and the current proposal revision.
        """
        if not isinstance(job_reference, str) or not job_reference.strip():
            return error("invalid_argument", "job_reference must be a non-empty string.", "job_reference")
        if hold_reason_code not in HOLD_REASON_CODES:
            return error(
                "invalid_hold_reason",
                f"hold_reason_code must be one of {HOLD_REASON_CODES}.",
                "hold_reason_code",
            )
        if hold_note is not None and not isinstance(hold_note, str):
            return error("invalid_argument", "hold_note must be a string.", "hold_note")
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status == "cancelled":
            return error("job_closed", f"{job_reference} is cancelled.", "job_reference")
        if job.status == "kickoff_confirmed":
            return error(
                "job_closed",
                f"{job_reference} is kickoff_confirmed; a confirmed job cannot be held.",
                "job_reference",
            )
        if job.status == "held":
            return error(
                "job_already_held",
                f"{job_reference} is already held for {job.hold_reason_code}.",
                "job_reference",
            )
        verdict = self._job_acceptance_verdict(job)
        expected = {
            "acceptance_missing": "missing",
            "acceptance_voided": "voided",
            "acceptance_superseded": "superseded",
        }.get(hold_reason_code)
        if expected is not None and verdict != expected:
            state_text = "is not recorded" if verdict == "missing" else f"is {verdict}"
            return error(
                "hold_reason_contradicted",
                f"Acceptance {job.acceptance_reference} {state_text}; {hold_reason_code} does not "
                f"apply. Nothing was changed.",
                "hold_reason_code",
            )
        if hold_reason_code == "acceptance_stale_revision" and verdict not in (
            "stale_revision",
            "fee_mismatch",
        ):
            return error(
                "hold_reason_contradicted",
                f"Acceptance {job.acceptance_reference} is {verdict} for the current revision; "
                f"acceptance_stale_revision does not apply. Nothing was changed.",
                "hold_reason_code",
            )
        self._apply_hold(job, hold_reason_code, hold_note, hold_note)
        current = self._current_revision(job.proposal_reference)
        return {
            "job_reference": job.job_reference,
            "status": job.status,
            "hold_reason_code": job.hold_reason_code,
            "hold_note": job.hold_note,
            "held_at": job.held_at,
            "acceptance_reference": job.acceptance_reference,
            "revision_number": job.revision_number,
            "current_revision_number": current.revision_number if current else None,
        }

    @tool
    def release_job(self, job_reference: str, acceptance_reference: str) -> dict:
        """Rebind a held job to a fresh valid acceptance for the current revision.

        Args:
            job_reference: Held job reference.
            acceptance_reference: Fresh acceptance naming the current proposal revision and
                matching that revision's fee; record it with record_acceptance_handoff first.

        Returns:
            The job with status scheduled, the new acceptance, revision and fee,
            deposit_needs_reissue, released_at and its milestones. A milestone already in
            the past is refused with milestone_in_past so it can be rescheduled first.
        """
        for value, field_name in (
            (job_reference, "job_reference"),
            (acceptance_reference, "acceptance_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return error("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status == "cancelled":
            return error("job_closed", f"{job_reference} is cancelled.", "job_reference")
        if job.status != "held":
            return error(
                "job_not_held",
                f"{job_reference} is {job.status}; only a held job can be released.",
                "job_reference",
            )
        acc = self.config.acceptances.get(acceptance_reference)
        if acc is None:
            return error(
                "acceptance_not_found",
                "No acceptance handoff with that reference is recorded.",
                "acceptance_reference",
            )
        verdict, reason, current = self._verdict(acc)
        if verdict != "valid":
            needed = current.revision_number if current else None
            return error(
                "acceptance_not_scheduling_valid",
                f"{reason} Obtain an acceptance for revision {needed}. Nothing was changed.",
                "acceptance_reference",
            )
        if acc.proposal_reference != job.proposal_reference:
            return error(
                "proposal_mismatch",
                f"Acceptance {acc.acceptance_reference} covers {acc.proposal_reference}, not "
                f"{job.proposal_reference}. Nothing was changed.",
                "acceptance_reference",
            )
        for other in self.config.jobs.values():
            if other.job_reference == job.job_reference or other.status == "cancelled":
                continue
            if other.acceptance_reference == acceptance_reference:
                return error(
                    "acceptance_already_scheduled",
                    f"Acceptance {acceptance_reference} already authorizes {other.job_reference} "
                    f"({other.status}).",
                    "acceptance_reference",
                )
        schedule = self._schedule_values(job.job_reference)
        kickoff = schedule.get("kickoff")
        if kickoff is not None and kickoff["start"] < self._now():
            return error(
                "milestone_in_past",
                f"The kickoff milestone {render_local(kickoff['start'])} is before the current "
                f"time; reschedule it before releasing the job.",
                "job_reference",
            )
        today = self._today_local()
        for name in ("review", "delivery"):
            row = schedule.get(name)
            if row is not None and row["date"] < today:
                return error(
                    "milestone_in_past",
                    f"The {name} milestone {row['date'].isoformat()} is before the current time; "
                    f"reschedule it before releasing the job.",
                    "job_reference",
                )
        bad = self._ordering_error(schedule, "job_reference")
        if bad:
            return bad
        before = {
            "status": job.status,
            "acceptance_reference": job.acceptance_reference,
            "revision_number": str(job.revision_number),
            "accepted_fee_total_usd": f"{money(job.accepted_fee_total_usd):.2f}",
        }
        job.acceptance_reference = acc.acceptance_reference
        job.revision_number = acc.revision_number
        job.accepted_fee_total_usd = money(acc.accepted_fee_total_usd)
        job.status = "scheduled"
        job.hold_reason_code = None
        job.hold_note = None
        job.held_at = None
        job.updated_at = self._now_str()
        if job.scheduled_at is None:
            job.scheduled_at = self._now_str()
        after = {
            "status": job.status,
            "acceptance_reference": job.acceptance_reference,
            "revision_number": str(job.revision_number),
            "accepted_fee_total_usd": f"{money(job.accepted_fee_total_usd):.2f}",
        }
        self._event(job.job_reference, "job_released", reason, before, after)
        deposit = self._active_deposit(job)
        needs_reissue = deposit is not None and deposit.revision_number != job.revision_number
        return {
            "job_reference": job.job_reference,
            "status": job.status,
            "acceptance_reference": job.acceptance_reference,
            "revision_number": job.revision_number,
            "accepted_fee_total_usd": money(job.accepted_fee_total_usd),
            "hold_reason_code": job.hold_reason_code,
            "held_at": job.held_at,
            "deposit_needs_reissue": needs_reissue,
            "released_at": job.updated_at,
            "milestones": [
                self._milestone_payload(row) for row in self._job_milestones(job.job_reference)
            ],
        }

    @tool
    def record_deposit_invoice(
        self,
        job_reference: str,
        invoice_reference: str,
        issue_date: DateStr,
        payment_status: Literal["issued", "paid", "void"],
    ) -> dict:
        """Mirror an InvoiceDesk deposit invoice, deriving the 50% amount and Net 15 due date.

        Args:
            job_reference: Job the deposit belongs to.
            invoice_reference: InvoiceDesk invoice number as issued by the bookkeeper.
            issue_date: Invoice issue date in YYYY-MM-DD studio local form.
            payment_status: Mirrored InvoiceDesk status: issued, paid or void.

        Returns:
            The stored record with derived amount_usd and due_date, its revision and
            acceptance, and superseded_by (null while active). Re-posting the same invoice
            number only refreshes the mirrored payment status; a different number supersedes
            the earlier row, which stays readable.
        """
        for value, field_name in (
            (job_reference, "job_reference"),
            (invoice_reference, "invoice_reference"),
        ):
            if not isinstance(value, str) or not value.strip():
                return error("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        if payment_status not in PAYMENT_STATUSES:
            return error(
                "invalid_payment_status",
                f"payment_status must be one of {PAYMENT_STATUSES}.",
                "payment_status",
            )
        try:
            issued_on = parse_date_strict(issue_date)
        except ValueError as exc:
            return error("invalid_date", str(exc), "issue_date")
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status == "cancelled":
            return error("job_closed", f"{job_reference} is cancelled.", "job_reference")
        if job.status == "kickoff_confirmed":
            return error(
                "job_closed",
                f"{job_reference} is kickoff_confirmed; the deposit record cannot be re-keyed "
                f"after kickoff.",
                "job_reference",
            )
        acc = self.config.acceptances.get(job.acceptance_reference)
        signed_date = self._acceptance_signed_date(acc)
        if signed_date is not None and issued_on < signed_date:
            return error(
                "issue_date_before_signing",
                f"issue_date {issued_on.isoformat()} is before the acceptance signing date "
                f"{signed_date.isoformat()}.",
                "issue_date",
            )
        today = self._today_local()
        if issued_on > today:
            return error(
                "issue_date_in_future",
                f"issue_date {issued_on.isoformat()} is later than the current studio date "
                f"{today.isoformat()}.",
                "issue_date",
            )
        existing = self.config.deposit_invoices.get(invoice_reference)
        if existing is not None and existing.job_reference != job.job_reference:
            return error(
                "invoice_reference_conflict",
                f"Invoice {invoice_reference} is already recorded against {existing.job_reference}.",
                "invoice_reference",
            )
        if existing is not None and existing.superseded_at is not None:
            return error(
                "invoice_reference_conflict",
                f"Invoice {invoice_reference} was superseded on {existing.superseded_at} and cannot "
                f"be revived; record the reissued invoice number instead.",
                "invoice_reference",
            )
        active = self._active_deposit(job)
        if active is not None and active.invoice_reference == invoice_reference:
            before_status = active.payment_status
            if before_status == payment_status:
                return self._deposit_payload(active)
            active.payment_status = payment_status
            job.updated_at = self._now_str()
            self._event(
                job.job_reference,
                "deposit_payment_updated",
                None,
                {"invoice_reference": active.invoice_reference, "payment_status": before_status},
                {"invoice_reference": active.invoice_reference, "payment_status": payment_status},
            )
            return self._deposit_payload(active)
        deposit_amount = (
            Decimal(str(job.accepted_fee_total_usd)) * DEPOSIT_PERCENT / Decimal("100")
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        due_date = issued_on + timedelta(days=NET_DAYS)
        record = DepositInvoiceRecord(
            invoice_reference=invoice_reference,
            job_reference=job.job_reference,
            proposal_reference=job.proposal_reference,
            revision_number=job.revision_number,
            acceptance_reference=job.acceptance_reference,
            amount_usd=float(deposit_amount),
            currency="USD",
            issue_date=issued_on.isoformat(),
            due_date=due_date.isoformat(),
            payment_status=payment_status,
            recorded_at=self._now_str(),
            superseded_at=None,
            superseded_by=None,
        )
        if active is not None:
            active.superseded_at = self._now_str()
            active.superseded_by = invoice_reference
            self._event(
                job.job_reference,
                "deposit_superseded",
                f"Invoice {invoice_reference} replaced {active.invoice_reference}.",
                {
                    "invoice_reference": active.invoice_reference,
                    "amount_usd": f"{money(active.amount_usd):.2f}",
                    "revision_number": str(active.revision_number),
                    "payment_status": active.payment_status,
                },
                {
                    "invoice_reference": invoice_reference,
                    "amount_usd": f"{record.amount_usd:.2f}",
                    "revision_number": str(record.revision_number),
                    "payment_status": record.payment_status,
                },
            )
        self.config.deposit_invoices[invoice_reference] = record
        job.deposit_invoice_reference = invoice_reference
        job.updated_at = self._now_str()
        self._event(
            job.job_reference,
            "deposit_recorded",
            None,
            None,
            {
                "invoice_reference": record.invoice_reference,
                "amount_usd": f"{record.amount_usd:.2f}",
                "due_date": record.due_date,
                "payment_status": record.payment_status,
            },
        )
        return self._deposit_payload(record)

    @tool
    def confirm_kickoff(self, job_reference: str) -> dict:
        """Confirm production start once team, milestones, acceptance and paid deposit hold.

        Args:
            job_reference: Scheduled job reference to confirm.

        Returns:
            The confirmed job with status kickoff_confirmed, kickoff_confirmed_at, the
            acceptance and revision, deposit invoice number and payment status, the
            completed kickoff interval, review and delivery dates and the design team.
            Otherwise a refusal lists every unmet condition.
        """
        if not isinstance(job_reference, str) or not job_reference.strip():
            return error("invalid_argument", "job_reference must be a non-empty string.", "job_reference")
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status == "cancelled":
            return error("job_closed", f"{job_reference} is cancelled.", "job_reference")
        if job.status == "kickoff_confirmed":
            return error(
                "job_already_confirmed",
                f"{job_reference} is already kickoff_confirmed.",
                "job_reference",
            )
        if job.status != "scheduled":
            return error(
                "unmet_kickoff_condition",
                f"{job_reference} is {job.status}; confirm_kickoff requires a scheduled job.",
                "job_reference",
            )
        problems: List[str] = []
        active = self._active_assignments(job.job_reference)
        if not any(row.role_code == "design_lead" for row in active):
            problems.append("no active design_lead is assigned")
        schedule = self._schedule_values(job.job_reference)
        now = self._now()
        today = self._today_local()
        kickoff = schedule.get("kickoff")
        if kickoff is None:
            problems.append("the kickoff milestone is not booked")
        elif kickoff["start"] < now:
            problems.append(f"the kickoff {render_local(kickoff['start'])} is before the current time")
        review = schedule.get("review")
        if review is None:
            problems.append("the review milestone is not booked")
        elif review["date"] < today:
            problems.append(f"the review date {review['date'].isoformat()} is in the past")
        delivery = schedule.get("delivery")
        if delivery is None:
            problems.append("the delivery milestone is not booked")
        elif delivery["date"] < today:
            problems.append(f"the delivery date {delivery['date'].isoformat()} is in the past")
        verdict, reason, current = self._verdict_of_job(job)
        if verdict != "valid":
            problems.append(f"the acceptance is not valid ({reason})")
        deposit = self._active_deposit(job)
        if deposit is None:
            problems.append("no deposit invoice is recorded")
        else:
            if deposit.revision_number != job.revision_number:
                problems.append(
                    f"deposit invoice {deposit.invoice_reference} covers revision "
                    f"{deposit.revision_number}, not revision {job.revision_number}"
                )
            if deposit.payment_status != "paid":
                problems.append(
                    f"deposit invoice {deposit.invoice_reference} is {deposit.payment_status}, not paid"
                )
        if problems:
            return error(
                "unmet_kickoff_condition",
                "Kickoff cannot be confirmed: " + "; ".join(problems) + ". Nothing was changed.",
                "job_reference",
            )
        before = {"status": job.status, "kickoff_confirmed_at": job.kickoff_confirmed_at or ""}
        job.status = "kickoff_confirmed"
        job.kickoff_confirmed_at = self._now_str()
        job.updated_at = self._now_str()
        kickoff_row = self._milestone_of(job.job_reference, "kickoff")
        if kickoff_row is not None:
            kickoff_row.status = "completed"
            kickoff_row.updated_at = self._now_str()
        self._event(
            job.job_reference,
            "kickoff_confirmed",
            None,
            before,
            {
                "status": job.status,
                "kickoff_confirmed_at": job.kickoff_confirmed_at,
                "deposit_invoice_reference": job.deposit_invoice_reference or "",
            },
        )
        return {
            "job_reference": job.job_reference,
            "status": job.status,
            "kickoff_confirmed_at": job.kickoff_confirmed_at,
            "acceptance_reference": job.acceptance_reference,
            "revision_number": job.revision_number,
            "deposit_invoice_reference": job.deposit_invoice_reference,
            "deposit_payment_status": deposit.payment_status if deposit else None,
            "kickoff": {
                "start_at": kickoff_row.start_at if kickoff_row else None,
                "end_at": kickoff_row.end_at if kickoff_row else None,
                "status": kickoff_row.status if kickoff_row else None,
            },
            "review_date": review["date"].isoformat() if review else None,
            "delivery_date": delivery["date"].isoformat() if delivery else None,
            "design_team": [
                {"team_member_reference": row.team_member_reference, "role_code": row.role_code}
                for row in active
            ],
        }

    @tool
    def cancel_job(self, job_reference: str, reason: str) -> dict:
        """Cancel a production engagement while preserving its milestone, team and deposit history.

        Args:
            job_reference: Job reference to cancel.
            reason: Why the engagement stopped; stored on the job and the audit event.

        Returns:
            The job with status cancelled, cancelled_at, cancellation_reason, every released
            assignment, the cancelled milestones with their dates retained and the deposit
            invoice number and mirrored payment status.
        """
        for value, field_name in ((job_reference, "job_reference"), (reason, "reason")):
            if not isinstance(value, str) or not value.strip():
                return error("invalid_argument", f"{field_name} must be a non-empty string.", field_name)
        job = self.config.jobs.get(job_reference)
        if job is None:
            return error("job_not_found", "No production job with that reference exists.", "job_reference")
        if job.status == "cancelled":
            return error(
                "job_already_cancelled",
                f"{job_reference} is already cancelled.",
                "job_reference",
            )
        before = {"status": job.status, "hold_reason_code": job.hold_reason_code or ""}
        now = self._now_str()
        job.status = "cancelled"
        job.cancelled_at = now
        job.cancellation_reason = reason
        job.hold_reason_code = None
        job.hold_note = None
        job.held_at = None
        job.updated_at = now
        released = []
        for assignment in self._active_assignments(job.job_reference):
            assignment.released_at = now
            released.append(
                {"team_member_reference": assignment.team_member_reference, "released_at": now}
            )
            self._event(
                job.job_reference,
                "team_released",
                reason,
                {
                    "assignment_reference": assignment.assignment_reference,
                    "team_member_reference": assignment.team_member_reference,
                    "role_code": assignment.role_code,
                },
                {"released_at": now},
            )
        milestones = []
        for milestone in self._job_milestones(job.job_reference):
            if milestone.status != "cancelled":
                milestone.status = "cancelled"
                milestone.updated_at = now
            milestones.append(
                {
                    "milestone_type": milestone.milestone_type,
                    "status": milestone.status,
                    "start_date": milestone.start_date,
                    "start_at": milestone.start_at,
                    "end_at": milestone.end_at,
                }
            )
        self._event(
            job.job_reference,
            "job_cancelled",
            reason,
            before,
            {"status": "cancelled", "cancelled_at": now},
        )
        deposit = self._active_deposit(job)
        return {
            "job_reference": job.job_reference,
            "status": job.status,
            "cancelled_at": job.cancelled_at,
            "cancellation_reason": job.cancellation_reason,
            "released_assignments": released,
            "milestones": milestones,
            "deposit_invoice_reference": job.deposit_invoice_reference,
            "deposit_payment_status": deposit.payment_status if deposit else None,
        }

    @tool
    def list_jobs(
        self,
        job_reference: Optional[str] = None,
        proposal_reference: Optional[str] = None,
        acceptance_reference: Optional[str] = None,
        status: Optional[Literal["draft", "scheduled", "held", "kickoff_confirmed", "cancelled"]] = None,
        held_only: Optional[bool] = False,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read production jobs end to end: acceptance validity, team, milestones and deposit.

        Args:
            job_reference: Exact job reference to filter on.
            proposal_reference: Proposal reference to filter on.
            acceptance_reference: Acceptance reference to filter on.
            status: Job status filter.
            held_only: When true, return only jobs in held status; defaults to false.
            limit: Page size 1-100; defaults to 20.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            jobs newest first with current_revision_number, acceptance_valid,
            acceptance_verdict, deposit_needs_reissue, missing_requirements, assignments,
            all milestones, the active deposit_invoice and every deposit_invoices row
            (superseded ones keep their revision, amount, issue and due dates, payment
            status and superseded_at/superseded_by), plus total, limit, offset and
            next_offset.
        """
        limit, offset, bad = self._paging(limit, offset)
        if bad:
            return bad
        if held_only is not None and not isinstance(held_only, bool):
            return error("invalid_filter", "held_only must be a boolean.", "held_only")
        if status is not None and status not in JOB_STATUSES:
            return error("invalid_filter", f"status must be one of {JOB_STATUSES}.", "status")
        rows = list(self.config.jobs.values())
        if job_reference is not None:
            rows = [row for row in rows if row.job_reference == job_reference]
        if proposal_reference is not None:
            rows = [row for row in rows if row.proposal_reference == proposal_reference]
        if acceptance_reference is not None:
            rows = [row for row in rows if row.acceptance_reference == acceptance_reference]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if held_only:
            rows = [row for row in rows if row.status == "held"]
        rows.sort(key=lambda row: (row.created_at, row.job_reference), reverse=True)
        payload = []
        for job in rows:
            verdict, reason, current = self._verdict_of_job(job)
            deposit = self._active_deposit(job)
            current_number = current.revision_number if current else None
            needs_reissue = deposit is not None and (
                current_number is None or deposit.revision_number != current_number
            )
            assignments = sorted(
                [row for row in self.config.assignments.values() if row.job_reference == job.job_reference],
                key=lambda row: row.assignment_reference,
            )
            payload.append(
                {
                    "job_reference": job.job_reference,
                    "proposal_reference": job.proposal_reference,
                    "acceptance_reference": job.acceptance_reference,
                    "revision_number": job.revision_number,
                    "current_revision_number": current_number,
                    "accepted_fee_total_usd": money(job.accepted_fee_total_usd),
                    "currency": job.currency,
                    "status": job.status,
                    "hold_reason_code": job.hold_reason_code,
                    "hold_note": job.hold_note,
                    "held_at": job.held_at,
                    "scheduled_at": job.scheduled_at,
                    "kickoff_confirmed_at": job.kickoff_confirmed_at,
                    "cancelled_at": job.cancelled_at,
                    "cancellation_reason": job.cancellation_reason,
                    "deposit_invoice_reference": job.deposit_invoice_reference,
                    "acceptance_valid": verdict == "valid",
                    "acceptance_verdict": verdict,
                    "deposit_needs_reissue": needs_reissue,
                    "missing_requirements": self._missing_requirements(job),
                    "assignments": [self._assignment_payload(row) for row in assignments],
                    "milestones": [
                        self._milestone_payload(row) for row in self._job_milestones(job.job_reference)
                    ],
                    "deposit_invoice": self._deposit_payload(deposit),
                    "deposit_invoices": [
                        self._deposit_payload(row)
                        for row in self._job_deposit_rows(job.job_reference)
                    ],
                }
            )
        window, total, next_offset = self._page(payload, limit, offset)
        return {
            "jobs": window,
            "total": total,
            "limit": limit,
            "offset": offset,
            "next_offset": next_offset,
        }

    @tool
    def list_job_events(self, job_reference: str, event_type: Optional[str] = None) -> dict:
        """Read a job's append-only audit trail with before/after values and reasons.

        Args:
            job_reference: Job whose audit trail should be read.
            event_type: Optional event type filter, for example job_held, job_released,
                acceptance_corrected, milestone_rescheduled or deposit_superseded.

        Returns:
            The job reference with its events oldest first, each carrying event_reference,
            event_type, occurred_at, actor, reason and the before and after objects, plus
            total.
        """
        if not isinstance(job_reference, str) or not job_reference.strip():
            return error("invalid_argument", "job_reference must be a non-empty string.", "job_reference")
        if job_reference not in self.config.jobs:
            return error(
                "job_not_found",
                "No production job with that reference exists.",
                "job_reference",
            )
        if event_type is not None:
            if not isinstance(event_type, str) or event_type not in EVENT_TYPES:
                return error(
                    "invalid_filter",
                    f"event_type must be one of {EVENT_TYPES}.",
                    "event_type",
                )
        rows = [
            row for row in self.config.events.values() if row.job_reference == job_reference
        ]
        if event_type is not None:
            rows = [row for row in rows if row.event_type == event_type]
        rows.sort(key=lambda row: (row.occurred_at, row.event_reference))
        events = [
            {
                "event_reference": row.event_reference,
                "event_type": row.event_type,
                "occurred_at": row.occurred_at,
                "actor": row.actor,
                "reason": row.reason,
                "before": row.before,
                "after": row.after,
            }
            for row in rows
        ]
        return {"job_reference": job_reference, "events": events, "total": len(events)}


TOOL_CLASS = StudioFloor

