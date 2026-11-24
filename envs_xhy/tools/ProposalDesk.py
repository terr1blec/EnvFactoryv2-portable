"""ProposalDesk: the account manager's costed-proposal desk at Northlight Studio."""

import functools
import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    from zoneinfo import ZoneInfo

    _STUDIO_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - tz database unavailable
    _STUDIO_ZONE = timezone(timedelta(hours=-4))

OPERATOR = "account_manager"
CURRENCY = "USD"
VALIDITY_DAYS = 30
STANDARD_ROUNDS = 2
MONEY_DECIMALS = 2

EXPORT_FORMATS: List[str] = ["PDF", "PNG"]
CURRENCIES: List[str] = ["USD"]
PROPOSAL_STATUSES: List[str] = ["draft", "awaiting_approval", "withdrawn"]
REVISION_STATES: List[str] = ["draft", "awaiting_approval", "superseded", "withdrawn"]
EXPORT_STATUSES: List[str] = ["pending", "completed", "failed", "superseded"]
SCOPE_CHANGE_REASONS: List[str] = [
    "added_deliverable",
    "removed_deliverable",
    "revised_deliverable",
    "timeline_change",
    "fee_adjustment",
]
WITHDRAWAL_REASONS: List[str] = [
    "client_declined",
    "client_went_silent",
    "opened_in_error",
    "replaced_by_new_proposal",
]
EVENT_TYPES: List[str] = [
    "created",
    "scope updated",
    "fee lines set",
    "export cited",
    "issued",
    "superseded",
    "scope change opened",
    "header corrected",
    "withdrawn",
]

CHECKSUM_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class _Refusal(Exception):
    """A controlled business refusal; carries the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _guarded(func):
    """Return the refusal envelope instead of raising, leaving state untouched."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _Refusal as exc:
            return exc.envelope()

    return wrapper


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}.", field)
    return value


def _req_decimal(value, field: str, places: int, minimum=None, exclusive_minimum=None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_argument", f"{field} must be a finite number.", field)
    amount = Decimal(str(value))
    quantum = Decimal(1).scaleb(-places)
    if amount != amount.quantize(quantum):
        raise _Refusal("invalid_argument", f"{field} allows at most {places} decimal places.", field)
    if minimum is not None and amount < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}.", field)
    if exclusive_minimum is not None and amount <= exclusive_minimum:
        raise _Refusal("invalid_argument", f"{field} must be greater than {exclusive_minimum}.", field)
    return amount


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "invalid_argument", f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.", field
        )
    if parsed.isoformat() != value:
        raise _Refusal(
            "invalid_argument", f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.", field
        )
    return parsed


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be an ISO 8601 date-time string.", field)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "invalid_argument", f"{field} must be an ISO 8601 date-time with an offset, got {value!r}.", field
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_argument", f"{field} must include a UTC offset, e.g. 2026-07-20T10:05:00-04:00.", field
        )
    return parsed


def _local_iso(moment: datetime) -> str:
    return moment.astimezone(_STUDIO_ZONE).replace(microsecond=0).isoformat()


class QualifiedInquiryRecord(BaseModel):
    """Immutable snapshot of one InquiryDesk qualified-summary version."""

    inquiry_reference: str = Field(description="InquiryDesk inquiry reference.")
    summary_version: int = Field(ge=1, description="InquiryDesk qualified-summary version.")
    state: Literal["qualified"] = Field(description="Only qualified summaries are recorded.")
    business_name: str = Field(description="Client business name from the summary.")
    contact_first_name: str = Field(description="Client contact first name.")
    contact_last_name: str = Field(description="Client contact last name.")
    contact_email: str = Field(description="Client contact email.")
    contact_phone: str = Field(description="Client contact phone.")
    project_type_code: str = Field(description="Project type code from InquiryDesk's catalog.")
    budget_band_code: str = Field(description="Budget band label from InquiryDesk's catalog.")
    budget_min_usd: float = Field(ge=0, description="Budget band lower bound in USD.")
    budget_max_usd: float = Field(ge=0, description="Budget band upper bound in USD.")
    desired_launch_date: str = Field(description="Desired launch date, America/New_York calendar date.")
    qualified_at: str = Field(description="Instant InquiryDesk qualified the lead, studio local offset.")
    qualified_by: str = Field(description="Who qualified the lead at InquiryDesk.")
    recorded_at: str = Field(description="Instant this snapshot was recorded here.")
    recorded_by: str = Field(description="The account manager who recorded the snapshot.")


class StatusChange(BaseModel):
    """One append-only export status move."""

    prior_status: Literal["pending", "completed", "failed", "superseded"] = Field(description="Status before the move.")
    changed_at: str = Field(description="Instant the move was recorded.")
    note: Optional[str] = Field(default=None, description="Optional note describing the reported move.")


class ExportEvidence(BaseModel):
    """Mirror of one DesignLibrary export attempt, keyed by export reference."""

    export_reference: str = Field(description="DesignLibrary export reference.")
    asset_reference: str = Field(description="DesignLibrary editable asset reference.")
    asset_revision: int = Field(ge=1, description="DesignLibrary asset revision number.")
    format: Literal["PDF", "PNG"] = Field(description="Export file format.")
    file_checksum: str = Field(description="SHA-256 hex digest of the delivered file.")
    completed_at: Optional[str] = Field(default=None, description="Instant DesignLibrary reported completion.")
    status: Literal["pending", "completed", "failed", "superseded"] = Field(description="Current export status.")
    status_history: List[StatusChange] = Field(default_factory=list, description="Append-only status moves.")
    recorded_at: str = Field(description="Instant the export was first recorded here.")


class Deliverable(BaseModel):
    """One ordered named deliverable of a revision."""

    name: str = Field(description="Deliverable name, unique within the revision.")
    description: Optional[str] = Field(default=None, description="Optional description of the deliverable.")


class Citation(BaseModel):
    """Frozen snapshot of the completed export a revision quotes."""

    asset_reference: str = Field(description="DesignLibrary asset reference cited.")
    asset_revision: int = Field(ge=1, description="DesignLibrary asset revision cited.")
    export_reference: str = Field(description="DesignLibrary export reference cited.")
    format: Literal["PDF", "PNG"] = Field(description="Export format snapshotted at citation.")
    file_checksum: str = Field(description="File checksum snapshotted at citation.")
    cited_at: str = Field(description="Instant the export was cited.")


class FeeLine(BaseModel):
    """One ordered cost line of a revision."""

    proposal_reference: str = Field(description="Owning proposal reference.")
    revision_number: int = Field(ge=1, description="Owning proposal revision number.")
    line_number: int = Field(ge=1, description="1-based position in the revision's ordered line list.")
    description: str = Field(description="What the line bills for.")
    deliverable_name: Optional[str] = Field(default=None, description="Deliverable or phase this line links to.")
    quantity: float = Field(gt=0, description="Decimal quantity greater than zero.")
    unit_price_usd: float = Field(ge=0, description="Unit price in USD.")
    line_total_usd: float = Field(ge=0, description="round_half_up(quantity x unit price, 2) in USD.")


class ProposalRevision(BaseModel):
    """One numbered costed version of a proposal."""

    proposal_reference: str = Field(description="Owning proposal reference.")
    revision_number: int = Field(ge=1, description="Contiguous proposal revision number.")
    state: Literal["draft", "awaiting_approval", "superseded", "withdrawn"] = Field(description="Revision state.")
    title: Optional[str] = Field(default=None, description="Revision title.")
    scope_summary: Optional[str] = Field(default=None, description="Narrative costed scope.")
    deliverables: List[Deliverable] = Field(default_factory=list, description="Ordered named deliverables.")
    phases: List[str] = Field(default_factory=list, description="Ordered named phases.")
    included_design_revision_rounds: int = Field(default=STANDARD_ROUNDS, ge=0, description="Creative rounds included.")
    assumptions: Optional[str] = Field(default=None, description="Stated assumptions.")
    exclusions: Optional[str] = Field(default=None, description="Stated exclusions.")
    proposed_launch_date: Optional[str] = Field(default=None, description="Launch date proposed by this revision.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Currency of every amount on the revision.")
    fee_total_usd: float = Field(default=0.0, ge=0, description="Sum of the rounded line totals in USD.")
    citation: Optional[Citation] = Field(default=None, description="Frozen cited export snapshot.")
    issued_at: Optional[str] = Field(default=None, description="Instant the revision was issued.")
    issued_by: Optional[str] = Field(default=None, description="Who issued the revision.")
    valid_until: Optional[str] = Field(default=None, description="Last date the issue is open for approval.")
    supersedes_revision: Optional[int] = Field(default=None, description="Revision this issue replaced.")
    superseded_by_revision: Optional[int] = Field(default=None, description="Revision that replaced this one.")
    superseded_at: Optional[str] = Field(default=None, description="Instant this revision was superseded.")
    change_reason_code: Optional[
        Literal["added_deliverable", "removed_deliverable", "revised_deliverable", "timeline_change", "fee_adjustment"]
    ] = Field(default=None, description="Scope-change reason when opened as a client change or correction.")
    client_request_reference: Optional[str] = Field(default=None, description="Client change-request reference.")
    client_requested_at: Optional[str] = Field(default=None, description="Instant the client asked for the change.")
    created_at: str = Field(description="Instant the revision row was created.")
    updated_at: str = Field(description="Instant of the last write to the revision.")


class Proposal(BaseModel):
    """The account manager's working record for one inquiry."""

    proposal_reference: str = Field(description="Allocated reference, PROP-<year>-<sequence>.")
    inquiry_reference: str = Field(description="Recorded qualified inquiry this proposal was opened on.")
    inquiry_summary_version: int = Field(ge=1, description="Qualified-summary version the header was copied from.")
    business_name: str = Field(description="Copied business name.")
    contact_first_name: str = Field(description="Copied contact first name.")
    contact_last_name: str = Field(description="Copied contact last name.")
    contact_email: str = Field(description="Copied contact email.")
    contact_phone: str = Field(description="Copied contact phone.")
    project_type_code: str = Field(description="Copied project type code.")
    budget_band_code: str = Field(description="Copied budget band code.")
    budget_min_usd: float = Field(ge=0, description="Copied budget band lower bound in USD.")
    budget_max_usd: float = Field(ge=0, description="Copied budget band upper bound in USD.")
    desired_launch_date: str = Field(description="Copied desired launch date.")
    currency: Literal["USD"] = Field(default=CURRENCY, description="Always USD.")
    status: Literal["draft", "awaiting_approval", "withdrawn"] = Field(description="Proposal status.")
    current_revision_number: Optional[int] = Field(default=None, description="Highest issued revision number.")
    created_at: str = Field(description="Instant the proposal was opened.")
    created_by: str = Field(description="Who opened the proposal.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant of withdrawal.")
    withdrawal_reason_code: Optional[
        Literal["client_declined", "client_went_silent", "opened_in_error", "replaced_by_new_proposal"]
    ] = Field(default=None, description="Withdrawal reason code.")
    withdrawal_note: Optional[str] = Field(default=None, description="Free-text withdrawal note.")
    updated_at: str = Field(description="Instant of the last write to the proposal.")


class ProposalEvent(BaseModel):
    """Append-only audit entry for one proposal write."""

    event_id: str = Field(description="Allocated event identifier, EVT-000001.")
    proposal_reference: str = Field(description="Proposal the event belongs to.")
    revision_number: Optional[int] = Field(default=None, description="Revision concerned, or null.")
    event_type: Literal[
        "created",
        "scope updated",
        "fee lines set",
        "export cited",
        "issued",
        "superseded",
        "scope change opened",
        "header corrected",
        "withdrawn",
    ] = Field(description="Event type.")
    occurred_at: str = Field(description="Instant the event happened.")
    actor: str = Field(description="Who performed the write.")
    detail: Dict[str, Union[str, int, float, bool, None]] = Field(
        default_factory=dict, description="Flat prior/new values and reason codes for the event."
    )


class ProposalDeskState(BaseModel):
    """Complete ProposalDesk state."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Runtime clock, ISO 8601 instant.")
    proposal_seq: int = Field(default=0, ge=0, description="Last issued proposal sequence number.")
    event_seq: int = Field(default=0, ge=0, description="Last issued event sequence number.")
    qualified_inquiries: Dict[str, QualifiedInquiryRecord] = Field(
        default_factory=dict, description="Recorded qualified summaries keyed by inquiry_reference|summary_version."
    )
    export_evidence: Dict[str, ExportEvidence] = Field(
        default_factory=dict, description="Recorded export evidence keyed by export_reference."
    )
    proposals: Dict[str, Proposal] = Field(default_factory=dict, description="Proposals keyed by reference.")
    revisions: Dict[str, ProposalRevision] = Field(
        default_factory=dict, description="Revisions keyed by proposal_reference|revision_number."
    )
    fee_lines: Dict[str, FeeLine] = Field(
        default_factory=dict, description="Fee lines keyed by proposal_reference|revision_number|line_number."
    )
    events: Dict[str, ProposalEvent] = Field(default_factory=dict, description="Proposal events keyed by event_id.")


AUTHORING_POLICY = {
    "seed": ["/qualified_inquiries", "/export_evidence"],
    "advance": [],
    "protected": ["/current_time", "/proposal_seq", "/event_seq", "/proposals", "/revisions", "/fee_lines", "/events"],
    "collections": {
        "/export_evidence": {"key": "export_reference"},
        "/proposals": {
            "key": "proposal_reference",
            "counter": "/proposal_seq",
            "counter_prefix": "PROP-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of ProposalDesk state."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    inquiries = after.get("qualified_inquiries") or {}
    exports = after.get("export_evidence") or {}
    proposals = after.get("proposals") or {}
    revisions = after.get("revisions") or {}
    fee_lines = after.get("fee_lines") or {}

    for key, record in inquiries.items():
        expected = f"{record.get('inquiry_reference')}|{record.get('summary_version')}"
        if key != expected:
            raise ValueError(
                f"qualified_inquiries[{key!r}] must be keyed by 'inquiry_reference|summary_version'; "
                f"expected key {expected!r}."
            )
        if record.get("budget_min_usd", 0) > record.get("budget_max_usd", 0):
            raise ValueError(
                f"qualified inquiry {record.get('inquiry_reference')} summary version "
                f"{record.get('summary_version')} has budget_min_usd greater than budget_max_usd; "
                "supply a range where min <= max."
            )

    for key, record in exports.items():
        if key != record.get("export_reference"):
            raise ValueError(f"export_evidence[{key!r}] must be keyed by its export_reference field.")
        if record.get("status") == "completed" and not record.get("completed_at"):
            raise ValueError(
                f"export {record.get('export_reference')} has status completed but no completed_at; "
                "set completed_at to the instant DesignLibrary reported completion."
            )

    for key, proposal in proposals.items():
        reference = proposal.get("proposal_reference")
        if key != reference:
            raise ValueError(f"proposals[{key!r}] must be keyed by its proposal_reference field.")
        pinned = f"{proposal.get('inquiry_reference')}|{proposal.get('inquiry_summary_version')}"
        if pinned not in inquiries:
            raise ValueError(
                f"proposal {reference} is pinned to inquiry summary {pinned!r}, which is not recorded; "
                "record that qualified summary first."
            )
        current = proposal.get("current_revision_number")
        if current is not None and f"{reference}|{current}" not in revisions:
            raise ValueError(
                f"proposal {reference} names current_revision_number {current} but no such revision exists; "
                "add the revision row or clear current_revision_number."
            )

    for key, revision in revisions.items():
        reference = revision.get("proposal_reference")
        number = revision.get("revision_number")
        if key != f"{reference}|{number}":
            raise ValueError(
                f"revisions[{key!r}] must be keyed by 'proposal_reference|revision_number'; "
                f"expected key {f'{reference}|{number}'!r}."
            )
        if reference not in proposals:
            raise ValueError(f"revision {key} belongs to unknown proposal {reference}; add the proposal row first.")
        citation = revision.get("citation")
        if citation and citation.get("export_reference") not in exports:
            raise ValueError(
                f"revision {key} cites export {citation.get('export_reference')}, which has no export evidence row; "
                "record that export first."
            )

    for key, line in fee_lines.items():
        reference = line.get("proposal_reference")
        number = line.get("revision_number")
        position = line.get("line_number")
        if key != f"{reference}|{number}|{position}":
            raise ValueError(
                f"fee_lines[{key!r}] must be keyed by 'proposal_reference|revision_number|line_number'; "
                f"expected key {f'{reference}|{number}|{position}'!r}."
            )
        if f"{reference}|{number}" not in revisions:
            raise ValueError(f"fee line {key} belongs to unknown revision {reference} revision {number}.")


class ProposalDesk:
    """The account manager's costed-proposal desk at Northlight Studio, Providence."""

    def __init__(self, config: dict):
        self.config = ProposalDeskState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        try:
            moment = datetime.fromisoformat(self.config.current_time.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            raise _Refusal("invalid_state_time", "current_time is not an ISO 8601 instant.")
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment

    def _now_local(self) -> str:
        return _local_iso(self._now())

    def _today(self) -> date:
        return self._now().astimezone(_STUDIO_ZONE).date()

    @staticmethod
    def _page(value, default: int, maximum: int, field: str, minimum: int = 1) -> int:
        if value is None:
            return default
        number = _req_int(value, field, minimum=minimum)
        if number > maximum:
            raise _Refusal("invalid_argument", f"{field} must be at most {maximum}.", field)
        return number

    def _latest_summary(self, inquiry_reference: str) -> Optional[QualifiedInquiryRecord]:
        best = None
        for record in self.config.qualified_inquiries.values():
            if record.inquiry_reference != inquiry_reference:
                continue
            if best is None or record.summary_version > best.summary_version:
                best = record
        return best

    def _latest_version(self, inquiry_reference: str) -> Optional[int]:
        best = self._latest_summary(inquiry_reference)
        return None if best is None else best.summary_version

    def _revisions_of(self, proposal_reference: str) -> List[ProposalRevision]:
        rows = [r for r in self.config.revisions.values() if r.proposal_reference == proposal_reference]
        return sorted(rows, key=lambda r: r.revision_number)

    def _fee_lines_of(self, proposal_reference: str, revision_number: int) -> List[FeeLine]:
        rows = [
            line
            for line in self.config.fee_lines.values()
            if line.proposal_reference == proposal_reference and line.revision_number == revision_number
        ]
        return sorted(rows, key=lambda line: line.line_number)

    def _current_revision(self, proposal: Proposal) -> Optional[ProposalRevision]:
        if proposal.current_revision_number is not None:
            row = self.config.revisions.get(f"{proposal.proposal_reference}|{proposal.current_revision_number}")
            if row is not None:
                return row
        rows = self._revisions_of(proposal.proposal_reference)
        return rows[-1] if rows else None

    def _allocate_proposal_reference(self) -> str:
        year = self._today().year
        sequence = self.config.proposal_seq
        while True:
            sequence += 1
            reference = f"PROP-{year}-{sequence:04d}"
            if reference not in self.config.proposals:
                break
        self.config.proposal_seq = sequence
        return reference

    def _record_event(self, proposal_reference: str, revision_number: Optional[int], event_type: str, detail: dict) -> None:
        sequence = self.config.event_seq
        while True:
            sequence += 1
            event_id = f"EVT-{sequence:06d}"
            if event_id not in self.config.events:
                break
        self.config.event_seq = sequence
        self.config.events[event_id] = ProposalEvent(
            event_id=event_id,
            proposal_reference=proposal_reference,
            revision_number=revision_number,
            event_type=event_type,
            occurred_at=self._now_local(),
            actor=OPERATOR,
            detail=detail,
        )

    def _validity_state(self, revision: ProposalRevision) -> str:
        if revision.issued_at is None or revision.valid_until is None:
            return "not_issued"
        if revision.state in ("draft", "withdrawn"):
            return "not_issued"
        return "expired" if self._today() > date.fromisoformat(revision.valid_until) else "open_for_approval"

    def _proposal_or_refuse(self, proposal_reference) -> Proposal:
        reference = _req_str(proposal_reference, "proposal_reference")
        proposal = self.config.proposals.get(reference)
        if proposal is None:
            raise _Refusal("not_found", f"No proposal exists for reference {reference}.", "proposal_reference")
        return proposal

    def _draft_target(self, proposal_reference, revision_number):
        proposal = self._proposal_or_refuse(proposal_reference)
        if proposal.status == "withdrawn":
            raise _Refusal(
                "proposal_withdrawn",
                f"Proposal {proposal.proposal_reference} is withdrawn; no further writes are accepted.",
                "proposal_reference",
            )
        number = _req_int(revision_number, "revision_number", minimum=1)
        revision = self.config.revisions.get(f"{proposal.proposal_reference}|{number}")
        if revision is None:
            raise _Refusal(
                "revision_not_found",
                f"Proposal {proposal.proposal_reference} has no revision {number}.",
                "revision_number",
            )
        if revision.state != "draft":
            raise _Refusal(
                "revision_not_draft",
                f"Revision {number} of {proposal.proposal_reference} is {revision.state}; only a draft revision can be edited.",
                "revision_number",
            )
        return proposal, revision

    # ------------------------------------------------------------- serializers

    @staticmethod
    def _contact_out(source) -> dict:
        return {
            "first_name": source.contact_first_name,
            "last_name": source.contact_last_name,
            "email": source.contact_email,
            "phone": source.contact_phone,
        }

    @staticmethod
    def _citation_out(citation: Optional[Citation]) -> Optional[dict]:
        if citation is None:
            return None
        return {
            "asset_reference": citation.asset_reference,
            "asset_revision": citation.asset_revision,
            "export_reference": citation.export_reference,
            "format": citation.format,
            "file_checksum": citation.file_checksum,
            "cited_at": citation.cited_at,
        }

    @staticmethod
    def _fee_line_out(line: FeeLine) -> dict:
        return {
            "line_number": line.line_number,
            "description": line.description,
            "deliverable_name": line.deliverable_name,
            "quantity": line.quantity,
            "unit_price_usd": line.unit_price_usd,
            "line_total_usd": line.line_total_usd,
        }

    def _inquiry_out(self, record: QualifiedInquiryRecord) -> dict:
        return {
            "inquiry_reference": record.inquiry_reference,
            "summary_version": record.summary_version,
            "is_latest": self._latest_version(record.inquiry_reference) == record.summary_version,
            "state": record.state,
            "business_name": record.business_name,
            "contact": self._contact_out(record),
            "project_type_code": record.project_type_code,
            "budget_band_code": record.budget_band_code,
            "budget": {
                "min_usd": record.budget_min_usd,
                "max_usd": record.budget_max_usd,
                "currency": CURRENCY,
            },
            "desired_launch_date": record.desired_launch_date,
            "qualified_at": record.qualified_at,
            "qualified_by": record.qualified_by,
            "recorded_at": record.recorded_at,
            "recorded_by": record.recorded_by,
        }

    def _export_out(self, record: ExportEvidence) -> dict:
        return {
            "export_reference": record.export_reference,
            "asset_reference": record.asset_reference,
            "asset_revision": record.asset_revision,
            "format": record.format,
            "file_checksum": record.file_checksum,
            "status": record.status,
            "completed_at": record.completed_at,
            "status_history": [
                {"prior_status": move.prior_status, "changed_at": move.changed_at, "note": move.note}
                for move in record.status_history
            ],
            "recorded_at": record.recorded_at,
            "citable": record.status == "completed",
        }

    def _revision_full(self, revision: ProposalRevision) -> dict:
        return {
            "proposal_reference": revision.proposal_reference,
            "revision_number": revision.revision_number,
            "state": revision.state,
            "title": revision.title,
            "scope_summary": revision.scope_summary,
            "deliverables": [
                {"name": item.name, "description": item.description} for item in revision.deliverables
            ],
            "phases": list(revision.phases),
            "included_design_revision_rounds": revision.included_design_revision_rounds,
            "assumptions": revision.assumptions,
            "exclusions": revision.exclusions,
            "proposed_launch_date": revision.proposed_launch_date,
            "currency": revision.currency,
            "fee_lines": [
                self._fee_line_out(line)
                for line in self._fee_lines_of(revision.proposal_reference, revision.revision_number)
            ],
            "fee_total_usd": revision.fee_total_usd,
            "citation": self._citation_out(revision.citation),
            "issued_at": revision.issued_at,
            "issued_by": revision.issued_by,
            "valid_until": revision.valid_until,
            "validity_state": self._validity_state(revision),
            "supersedes_revision": revision.supersedes_revision,
            "superseded_by_revision": revision.superseded_by_revision,
            "superseded_at": revision.superseded_at,
            "change_reason_code": revision.change_reason_code,
            "client_request_reference": revision.client_request_reference,
            "client_requested_at": revision.client_requested_at,
            "created_at": revision.created_at,
            "updated_at": revision.updated_at,
        }

    def _revision_brief(self, revision: ProposalRevision) -> dict:
        return {
            "revision_number": revision.revision_number,
            "state": revision.state,
            "title": revision.title,
            "included_design_revision_rounds": revision.included_design_revision_rounds,
            "fee_total_usd": revision.fee_total_usd,
            "currency": revision.currency,
            "citation": self._citation_out(revision.citation),
            "issued_at": revision.issued_at,
            "issued_by": revision.issued_by,
            "valid_until": revision.valid_until,
            "validity_state": self._validity_state(revision),
            "supersedes_revision": revision.supersedes_revision,
            "superseded_by_revision": revision.superseded_by_revision,
            "superseded_at": revision.superseded_at,
            "change_reason_code": revision.change_reason_code,
            "client_request_reference": revision.client_request_reference,
            "client_requested_at": revision.client_requested_at,
        }

    def _proposal_out(self, proposal: Proposal) -> dict:
        return {
            "proposal_reference": proposal.proposal_reference,
            "inquiry_reference": proposal.inquiry_reference,
            "inquiry_summary_version": proposal.inquiry_summary_version,
            "business_name": proposal.business_name,
            "contact": self._contact_out(proposal),
            "project_type_code": proposal.project_type_code,
            "budget_band_code": proposal.budget_band_code,
            "budget": {
                "min_usd": proposal.budget_min_usd,
                "max_usd": proposal.budget_max_usd,
                "currency": proposal.currency,
            },
            "desired_launch_date": proposal.desired_launch_date,
            "currency": proposal.currency,
            "status": proposal.status,
            "current_revision_number": proposal.current_revision_number,
            "created_at": proposal.created_at,
            "created_by": proposal.created_by,
            "withdrawn_at": proposal.withdrawn_at,
            "withdrawal_reason_code": proposal.withdrawal_reason_code,
            "withdrawal_note": proposal.withdrawal_note,
            "updated_at": proposal.updated_at,
            "revisions": [self._revision_brief(row) for row in self._revisions_of(proposal.proposal_reference)],
        }

    # -------------------------------------------------------------------- tools

    @tool
    def get_reference_data(self) -> dict:
        """Reads the closed catalogs and fixed terms that every write tool enforces.

        Returns:
            dict: export_formats, currencies, proposal_statuses, revision_states, export_statuses,
            scope_change_reasons, withdrawal_reasons and fixed_terms (validity_days,
            standard_design_revision_rounds, currency, money_decimals). Inquiry-derived project and budget
            codes are not listed because they arrive only inside a recorded qualified summary.
        """
        return {
            "export_formats": list(EXPORT_FORMATS),
            "currencies": list(CURRENCIES),
            "proposal_statuses": list(PROPOSAL_STATUSES),
            "revision_states": list(REVISION_STATES),
            "export_statuses": list(EXPORT_STATUSES),
            "scope_change_reasons": list(SCOPE_CHANGE_REASONS),
            "withdrawal_reasons": list(WITHDRAWAL_REASONS),
            "fixed_terms": {
                "validity_days": VALIDITY_DAYS,
                "standard_design_revision_rounds": STANDARD_ROUNDS,
                "currency": CURRENCY,
                "money_decimals": MONEY_DECIMALS,
            },
        }

    @tool
    @_guarded
    def record_qualified_inquiry(
        self,
        inquiry_reference: str,
        summary_version: int,
        state: str,
        business_name: str,
        contact_first_name: str,
        contact_last_name: str,
        contact_email: str,
        contact_phone: str,
        project_type_code: str,
        budget_band_code: str,
        budget_min_usd: float,
        budget_max_usd: float,
        desired_launch_date: str,
        qualified_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        qualified_by: str,
    ) -> dict:
        """Records the InquiryDesk qualified-summary handoff that a proposal must be opened on.

        Args:
            inquiry_reference: InquiryDesk inquiry reference, e.g. INQ-2026-0042; every proposal quotes it.
            summary_version: Qualified-summary version, 1 or greater; a higher version becomes the latest.
            state: Inquiry state as reported by InquiryDesk; must be "qualified".
            business_name: Client business name from the qualified summary.
            contact_first_name: Client contact first name.
            contact_last_name: Client contact last name.
            contact_email: Client contact email.
            contact_phone: Client contact phone.
            project_type_code: Project type code from InquiryDesk's own catalog, stored verbatim.
            budget_band_code: Budget band label from InquiryDesk's catalog, never a quoted price.
            budget_min_usd: Budget band lower bound in USD, at most 2 decimals, 0 or greater.
            budget_max_usd: Budget band upper bound in USD, at most 2 decimals, >= the lower bound.
            desired_launch_date: Client's desired launch date as YYYY-MM-DD.
            qualified_at: Instant InquiryDesk qualified the lead, ISO 8601 with offset; not later than now.
            qualified_by: Name or role of the intake coordinator who qualified the lead.

        Returns:
            dict: the stored snapshot with business, contact, project type, budget band with its USD range,
            launch date, qualified_at/qualified_by and recorded_at/recorded_by. An identical re-send returns
            the stored record unchanged; a changed handoff needs a higher summary_version.
        """
        reference = _req_str(inquiry_reference, "inquiry_reference")
        version = _req_int(summary_version, "summary_version", minimum=1)
        if not isinstance(state, str) or state != "qualified":
            raise _Refusal(
                "inquiry_not_qualified",
                f"Inquiry {reference} reported state {state!r}; only a qualified summary can be recorded.",
                "state",
            )
        business = _req_str(business_name, "business_name")
        first = _req_str(contact_first_name, "contact_first_name")
        last = _req_str(contact_last_name, "contact_last_name")
        email = _req_str(contact_email, "contact_email")
        phone = _req_str(contact_phone, "contact_phone")
        project_type = _req_str(project_type_code, "project_type_code")
        band = _req_str(budget_band_code, "budget_band_code")
        low = _req_decimal(budget_min_usd, "budget_min_usd", MONEY_DECIMALS, minimum=Decimal("0"))
        high = _req_decimal(budget_max_usd, "budget_max_usd", MONEY_DECIMALS, minimum=Decimal("0"))
        if low > high:
            raise _Refusal(
                "invalid_budget_range",
                f"budget_min_usd {low} is greater than budget_max_usd {high}; supply a range where min <= max.",
                "budget_min_usd",
            )
        launch = _parse_date(desired_launch_date, "desired_launch_date")
        qualified_moment = _parse_instant(qualified_at, "qualified_at")
        if qualified_moment > self._now():
            raise _Refusal(
                "invalid_argument",
                f"qualified_at {qualified_at} is later than the current time {self._now_local()}.",
                "qualified_at",
            )
        qualified_by_name = _req_str(qualified_by, "qualified_by")

        key = f"{reference}|{version}"
        existing = self.config.qualified_inquiries.get(key)
        if existing is not None:
            same = (
                existing.business_name == business
                and existing.contact_first_name == first
                and existing.contact_last_name == last
                and existing.contact_email == email
                and existing.contact_phone == phone
                and existing.project_type_code == project_type
                and existing.budget_band_code == band
                and Decimal(str(existing.budget_min_usd)) == low
                and Decimal(str(existing.budget_max_usd)) == high
                and existing.desired_launch_date == launch.isoformat()
                and _parse_instant(existing.qualified_at, "qualified_at") == qualified_moment
                and existing.qualified_by == qualified_by_name
            )
            if same:
                return self._inquiry_out(existing)
            raise _Refusal(
                "summary_version_conflict",
                f"Inquiry {reference} summary version {version} is already recorded with different facts; "
                "record the changed handoff as a higher summary_version instead of editing this one.",
                "summary_version",
            )

        record = QualifiedInquiryRecord(
            inquiry_reference=reference,
            summary_version=version,
            state="qualified",
            business_name=business,
            contact_first_name=first,
            contact_last_name=last,
            contact_email=email,
            contact_phone=phone,
            project_type_code=project_type,
            budget_band_code=band,
            budget_min_usd=float(low),
            budget_max_usd=float(high),
            desired_launch_date=launch.isoformat(),
            qualified_at=_local_iso(qualified_moment),
            qualified_by=qualified_by_name,
            recorded_at=self._now_local(),
            recorded_by=OPERATOR,
        )
        self.config.qualified_inquiries[key] = record
        return self._inquiry_out(record)

    @tool
    @_guarded
    def list_qualified_inquiries(
        self,
        inquiry_reference: Optional[str] = None,
        latest_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists recorded qualified-inquiry snapshots, newest first, with the latest version flagged.

        Args:
            inquiry_reference: Exact inquiry reference to filter by; omit to list every recorded inquiry.
            latest_only: When true, return only the highest recorded summary_version per inquiry; default false.
            limit: Page size, 1 to 100; default 20.
            offset: Number of matching records to skip; default 0.

        Returns:
            dict: items (inquiry_reference, summary_version, is_latest, business, contact, project type,
            budget band with USD range, launch date and qualified/recorded instants), total, limit and offset.
            An unknown filter value returns an empty page.
        """
        size = self._page(limit, 20, 100, "limit")
        skip = self._page(offset, 0, 1000000, "offset", minimum=0)
        if inquiry_reference is not None:
            wanted = _req_str(inquiry_reference, "inquiry_reference")
        else:
            wanted = None
        if latest_only is not None and not isinstance(latest_only, bool):
            raise _Refusal("invalid_argument", "latest_only must be a boolean.", "latest_only")
        rows = [r for r in self.config.qualified_inquiries.values() if wanted is None or r.inquiry_reference == wanted]
        if latest_only:
            rows = [r for r in rows if self._latest_version(r.inquiry_reference) == r.summary_version]
        rows.sort(key=lambda r: (r.recorded_at, r.inquiry_reference, r.summary_version), reverse=True)
        page = rows[skip: skip + size]
        return {
            "items": [self._inquiry_out(r) for r in page],
            "total": len(rows),
            "limit": size,
            "offset": skip,
        }

    @tool
    @_guarded
    def record_export_evidence(
        self,
        export_reference: str,
        asset_reference: str,
        asset_revision: int,
        format: Literal["PDF", "PNG"],
        file_checksum: str,
        status: Literal["pending", "completed", "failed", "superseded"],
        completed_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Mirrors one DesignLibrary export attempt so a draft revision can cite it.

        Args:
            export_reference: DesignLibrary export reference, e.g. EXP-2026-0117; the value a revision cites.
            asset_reference: DesignLibrary editable asset reference the export came from.
            asset_revision: DesignLibrary asset revision number, 1 or greater (not a proposal revision).
            format: Export file format, PDF or PNG.
            file_checksum: SHA-256 hex digest of the delivered file, 64 hex characters.
            status: Reported export status: pending, completed, failed or superseded (not as a first status).
            completed_at: Instant DesignLibrary reported completion, ISO 8601 with offset; required when status
                is completed and otherwise omit or null.
            note: Optional short note stored on the appended status_history entry.

        Returns:
            dict: the export evidence with its immutable asset facts, current status, status_history, completed_at,
            recorded_at and citable flag. Status moves only forward; an identical re-send changes nothing.
        """
        reference = _req_str(export_reference, "export_reference")
        asset = _req_str(asset_reference, "asset_reference")
        revision = _req_int(asset_revision, "asset_revision", minimum=1)
        if not isinstance(format, str) or format not in EXPORT_FORMATS:
            raise _Refusal("invalid_argument", f"format must be one of {', '.join(EXPORT_FORMATS)}.", "format")
        checksum = _req_str(file_checksum, "file_checksum")
        if not CHECKSUM_RE.match(checksum):
            raise _Refusal(
                "invalid_argument",
                "file_checksum must be a SHA-256 hex digest of 64 hex characters.",
                "file_checksum",
            )
        if not isinstance(status, str) or status not in EXPORT_STATUSES:
            raise _Refusal(
                "invalid_argument", f"status must be one of {', '.join(EXPORT_STATUSES)}.", "status"
            )
        completed_iso = None
        if completed_at is not None:
            completed_iso = _local_iso(_parse_instant(completed_at, "completed_at"))
        if note is not None and not isinstance(note, str):
            raise _Refusal("invalid_argument", "note must be a string when supplied.", "note")

        existing = self.config.export_evidence.get(reference)
        if existing is None:
            if status == "superseded":
                raise _Refusal(
                    "invalid_status_move",
                    f"Export {reference} cannot be recorded first as superseded; record it as pending, completed or failed.",
                    "status",
                )
            if status == "completed" and completed_iso is None:
                raise _Refusal(
                    "completed_at_required",
                    f"Export {reference} is reported completed but completed_at is missing.",
                    "completed_at",
                )
            if status != "completed" and completed_iso is not None:
                raise _Refusal(
                    "invalid_argument",
                    f"Export {reference} is {status}; completed_at is only recorded when the status is completed.",
                    "completed_at",
                )
            record = ExportEvidence(
                export_reference=reference,
                asset_reference=asset,
                asset_revision=revision,
                format=format,
                file_checksum=checksum,
                completed_at=completed_iso,
                status=status,
                status_history=[],
                recorded_at=self._now_local(),
            )
            self.config.export_evidence[reference] = record
            return self._export_out(record)

        for field_name, supplied, stored in (
            ("asset_reference", asset, existing.asset_reference),
            ("asset_revision", revision, existing.asset_revision),
            ("format", format, existing.format),
            ("file_checksum", checksum, existing.file_checksum),
        ):
            if supplied != stored:
                raise _Refusal(
                    "immutable_field",
                    f"Export {reference} already records {field_name} {stored!r}; the recorded value cannot be rewritten.",
                    field_name,
                )
        if status == existing.status:
            return self._export_out(existing)
        allowed = {
            "pending": ("completed", "failed"),
            "completed": ("superseded",),
            "failed": (),
            "superseded": (),
        }
        if status not in allowed[existing.status]:
            raise _Refusal(
                "invalid_status_move",
                f"Export {reference} is {existing.status} and cannot move to {status}; allowed moves from "
                f"{existing.status}: {', '.join(allowed[existing.status]) or 'none'}.",
                "status",
            )
        if status == "completed" and completed_iso is None:
            raise _Refusal(
                "completed_at_required",
                f"Export {reference} is being marked completed but completed_at is missing.",
                "completed_at",
            )
        prior = existing.status
        existing.status = status
        existing.completed_at = completed_iso if status == "completed" else None
        existing.status_history.append(
            StatusChange(prior_status=prior, changed_at=self._now_local(), note=note)
        )
        return self._export_out(existing)

    @tool
    @_guarded
    def list_export_evidence(
        self,
        asset_reference: Optional[str] = None,
        status: Optional[Literal["pending", "completed", "failed", "superseded"]] = None,
        format: Optional[Literal["PDF", "PNG"]] = None,
        export_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists recorded export evidence, newest first, so a completed PDF or PNG export can be chosen.

        Args:
            asset_reference: Exact DesignLibrary asset reference to filter by.
            status: Export status to filter by: pending, completed, failed or superseded.
            format: Export format to filter by: PDF or PNG.
            export_reference: Exact export reference to filter by.
            limit: Page size, 1 to 100; default 20.
            offset: Number of matching records to skip; default 0.

        Returns:
            dict: items (export_reference, asset_reference, asset_revision, format, file_checksum, status,
            completed_at, status_history, recorded_at, citable), total, limit and offset. Failed and superseded
            exports stay visible with citable false; an unmatched filter returns an empty page.
        """
        size = self._page(limit, 20, 100, "limit")
        skip = self._page(offset, 0, 1000000, "offset", minimum=0)
        asset = _req_str(asset_reference, "asset_reference") if asset_reference is not None else None
        wanted_status = None
        if status is not None:
            if status not in EXPORT_STATUSES:
                raise _Refusal("invalid_argument", f"status must be one of {', '.join(EXPORT_STATUSES)}.", "status")
            wanted_status = status
        wanted_format = None
        if format is not None:
            if format not in EXPORT_FORMATS:
                raise _Refusal("invalid_argument", f"format must be one of {', '.join(EXPORT_FORMATS)}.", "format")
            wanted_format = format
        exact = _req_str(export_reference, "export_reference") if export_reference is not None else None

        rows = []
        for record in self.config.export_evidence.values():
            if asset is not None and record.asset_reference != asset:
                continue
            if wanted_status is not None and record.status != wanted_status:
                continue
            if wanted_format is not None and record.format != wanted_format:
                continue
            if exact is not None and record.export_reference != exact:
                continue
            rows.append(record)
        rows.sort(key=lambda r: (r.recorded_at, r.export_reference), reverse=True)
        page = rows[skip: skip + size]
        return {
            "items": [self._export_out(r) for r in page],
            "total": len(rows),
            "limit": size,
            "offset": skip,
        }

    @tool
    @_guarded
    def create_proposal(self, inquiry_reference: str, title: Optional[str] = None) -> dict:
        """Opens the working proposal on a recorded qualified inquiry as an editable draft revision 1.

        Args:
            inquiry_reference: Recorded qualified inquiry reference from list_qualified_inquiries.
            title: Optional working title for revision 1; can be set later with update_draft_revision.

        Returns:
            dict: the proposal with its allocated PROP-<year>-<sequence> reference, header facts copied from the
            latest recorded qualified summary, status draft, current_revision_number null and revision 1 in draft.
            Refuses with no_recorded_inquiry or proposal_exists.
        """
        reference = _req_str(inquiry_reference, "inquiry_reference")
        summary = self._latest_summary(reference)
        if summary is None:
            raise _Refusal(
                "no_recorded_inquiry",
                f"No qualified inquiry summary is recorded for {reference}.",
                "inquiry_reference",
            )
        if title is not None and not isinstance(title, str):
            raise _Refusal("invalid_argument", "title must be a string when supplied.", "title")
        for existing in self.config.proposals.values():
            if existing.inquiry_reference == reference and existing.status != "withdrawn":
                raise _Refusal(
                    "proposal_exists",
                    f"Inquiry {reference} already has live proposal {existing.proposal_reference} "
                    f"({existing.status}); withdraw it before opening another.",
                    "inquiry_reference",
                )

        proposal_reference = self._allocate_proposal_reference()
        now = self._now_local()
        proposal = Proposal(
            proposal_reference=proposal_reference,
            inquiry_reference=summary.inquiry_reference,
            inquiry_summary_version=summary.summary_version,
            business_name=summary.business_name,
            contact_first_name=summary.contact_first_name,
            contact_last_name=summary.contact_last_name,
            contact_email=summary.contact_email,
            contact_phone=summary.contact_phone,
            project_type_code=summary.project_type_code,
            budget_band_code=summary.budget_band_code,
            budget_min_usd=summary.budget_min_usd,
            budget_max_usd=summary.budget_max_usd,
            desired_launch_date=summary.desired_launch_date,
            currency=CURRENCY,
            status="draft",
            current_revision_number=None,
            created_at=now,
            created_by=OPERATOR,
            updated_at=now,
        )
        revision = ProposalRevision(
            proposal_reference=proposal_reference,
            revision_number=1,
            state="draft",
            title=title,
            included_design_revision_rounds=STANDARD_ROUNDS,
            currency=CURRENCY,
            created_at=now,
            updated_at=now,
        )
        self.config.proposals[proposal_reference] = proposal
        self.config.revisions[f"{proposal_reference}|1"] = revision
        self._record_event(
            proposal_reference,
            None,
            "created",
            {
                "status": "draft",
                "inquiry_reference": summary.inquiry_reference,
                "inquiry_summary_version": summary.summary_version,
            },
        )
        return self._proposal_out(proposal)

    @tool
    @_guarded
    def update_draft_revision(
        self,
        proposal_reference: str,
        revision_number: int,
        title: Optional[str] = None,
        scope_summary: Optional[str] = None,
        deliverables: Optional[List[Dict[str, str]]] = None,
        phases: Optional[List[str]] = None,
        included_design_revision_rounds: Optional[int] = None,
        assumptions: Optional[str] = None,
        exclusions: Optional[str] = None,
        proposed_launch_date: Optional[str] = None,
    ) -> dict:
        """Writes the costed scope of a draft revision; issued revisions are immutable.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            revision_number: The draft revision number to edit.
            title: Revision title; omit to leave unchanged.
            scope_summary: Narrative costed scope carried into the signature envelope; omit to leave unchanged.
            deliverables: Ordered objects {name, description}; unique non-empty names; replaces the whole list.
            phases: Ordered phase names (strings); replaces the whole list.
            included_design_revision_rounds: Creative design revision rounds included in the fee, 0 or greater;
                the standard scope is 2; omit to leave unchanged.
            assumptions: Stated assumptions; omit to leave unchanged.
            exclusions: Stated exclusions; omit to leave unchanged.
            proposed_launch_date: Launch date proposed in this revision, YYYY-MM-DD, not earlier than today.

        Returns:
            dict: the full draft revision with scope fields, fee lines, fee_total_usd, citation, rounds and
            timestamps. Renaming or removing a name a fee line still links to is refused until set_fee_lines
            updates that link; a non-draft revision refuses with revision_not_draft.
        """
        proposal, revision = self._draft_target(proposal_reference, revision_number)
        prior = {
            "title": revision.title,
            "scope_summary": revision.scope_summary,
            "included_design_revision_rounds": revision.included_design_revision_rounds,
            "proposed_launch_date": revision.proposed_launch_date,
        }
        changed: Dict[str, Union[str, int, float, bool, None]] = {}

        new_title = revision.title
        new_scope_summary = revision.scope_summary
        new_assumptions = revision.assumptions
        new_exclusions = revision.exclusions
        new_rounds = revision.included_design_revision_rounds
        new_launch_date = revision.proposed_launch_date

        if title is not None:
            if not isinstance(title, str):
                raise _Refusal("invalid_argument", "title must be a string when supplied.", "title")
            new_title = title
        if scope_summary is not None:
            if not isinstance(scope_summary, str):
                raise _Refusal("invalid_argument", "scope_summary must be a string.", "scope_summary")
            new_scope_summary = scope_summary
        if assumptions is not None:
            if not isinstance(assumptions, str):
                raise _Refusal("invalid_argument", "assumptions must be a string.", "assumptions")
            new_assumptions = assumptions
        if exclusions is not None:
            if not isinstance(exclusions, str):
                raise _Refusal("invalid_argument", "exclusions must be a string.", "exclusions")
            new_exclusions = exclusions
        if included_design_revision_rounds is not None:
            new_rounds = _req_int(included_design_revision_rounds, "included_design_revision_rounds", minimum=0)
        if proposed_launch_date is not None:
            launch = _parse_date(proposed_launch_date, "proposed_launch_date")
            if launch < self._today():
                raise _Refusal(
                    "invalid_argument",
                    f"proposed_launch_date {launch.isoformat()} is before the current studio-local date "
                    f"{self._today().isoformat()}.",
                    "proposed_launch_date",
                )
            new_launch_date = launch.isoformat()

        new_deliverables = None
        if deliverables is not None:
            if not isinstance(deliverables, list):
                raise _Refusal("invalid_argument", "deliverables must be a list of {name, description} objects.", "deliverables")
            parsed: List[Deliverable] = []
            seen: List[str] = []
            for position, item in enumerate(deliverables, start=1):
                if not isinstance(item, dict):
                    raise _Refusal(
                        "invalid_argument",
                        f"deliverables[{position}] must be an object with a name and optional description.",
                        "deliverables",
                    )
                name = _req_str(item.get("name"), f"deliverables[{position}].name")
                if name in seen:
                    raise _Refusal(
                        "duplicate_deliverable",
                        f"deliverable name {name!r} appears more than once; deliverable names must be unique.",
                        "deliverables",
                    )
                description = item.get("description")
                if description is not None and not isinstance(description, str):
                    raise _Refusal(
                        "invalid_argument",
                        f"deliverables[{position}].description must be a string when supplied.",
                        "deliverables",
                    )
                seen.append(name)
                parsed.append(Deliverable(name=name, description=description))
            new_deliverables = parsed

        new_phases = None
        if phases is not None:
            if not isinstance(phases, list):
                raise _Refusal("invalid_argument", "phases must be a list of non-empty strings.", "phases")
            parsed_phases: List[str] = []
            for position, item in enumerate(phases, start=1):
                name = _req_str(item, f"phases[{position}]")
                if name in parsed_phases:
                    raise _Refusal(
                        "duplicate_phase",
                        f"phase name {name!r} appears more than once; phase names must be unique.",
                        "phases",
                    )
                parsed_phases.append(name)
            new_phases = parsed_phases

        if new_deliverables is not None or new_phases is not None:
            resulting_names = [
                item.name
                for item in (new_deliverables if new_deliverables is not None else revision.deliverables)
            ] + list(new_phases if new_phases is not None else revision.phases)
            for line in self._fee_lines_of(proposal.proposal_reference, revision.revision_number):
                if line.deliverable_name is not None and line.deliverable_name not in resulting_names:
                    raise _Refusal(
                        "deliverable_in_use",
                        f"fee line {line.line_number} still links to {line.deliverable_name!r}, which this change "
                        "would remove; run set_fee_lines to relink or unlink that line first.",
                        "deliverables",
                    )

        revision.title = new_title
        revision.scope_summary = new_scope_summary
        revision.assumptions = new_assumptions
        revision.exclusions = new_exclusions
        revision.included_design_revision_rounds = new_rounds
        revision.proposed_launch_date = new_launch_date
        changed["title"] = new_title
        changed["scope_summary"] = new_scope_summary
        changed["included_design_revision_rounds"] = new_rounds
        changed["proposed_launch_date"] = new_launch_date
        if new_deliverables is not None:
            revision.deliverables = new_deliverables
            changed["deliverable_count"] = len(new_deliverables)
        if new_phases is not None:
            revision.phases = new_phases
            changed["phase_count"] = len(new_phases)

        now = self._now_local()
        revision.updated_at = now
        proposal.updated_at = now
        self._record_event(
            proposal.proposal_reference,
            revision.revision_number,
            "scope updated",
            {
                "prior_title": prior["title"],
                "new_title": revision.title,
                "prior_rounds": prior["included_design_revision_rounds"],
                "new_rounds": revision.included_design_revision_rounds,
                "prior_launch_date": prior["proposed_launch_date"],
                "new_launch_date": revision.proposed_launch_date,
            },
        )
        return self._revision_full(revision)

    @tool
    @_guarded
    def set_fee_lines(self, proposal_reference: str, revision_number: int, fee_lines: List[Dict[str, Union[str, float, int, None]]]) -> dict:
        """Replaces a draft revision's ordered USD fee lines and recomputes its fee total.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            revision_number: The draft revision whose fee lines are being set.
            fee_lines: Ordered items, each {description, deliverable_name|null, quantity, unit_price_usd};
                at least one is required. quantity > 0 with at most 3 decimals; unit_price_usd >= 0 with at
                most 2 decimals; deliverable_name must match a stored deliverable or phase name.

        Returns:
            dict: the draft revision number, state, currency, the numbered fee_lines with their line_total_usd,
            the recomputed fee_total_usd (sum of round_half_up(quantity x unit price, 2) line totals) and
            updated_at. An empty list, bad quantity, negative price or unmatched link is refused.
        """
        proposal, revision = self._draft_target(proposal_reference, revision_number)
        if not isinstance(fee_lines, list):
            raise _Refusal("invalid_argument", "fee_lines must be a list of line objects.", "fee_lines")
        if not fee_lines:
            raise _Refusal(
                "fee_lines_required",
                "At least one fee line is required; supply the costed lines for this revision.",
                "fee_lines",
            )
        names = [item.name for item in revision.deliverables] + list(revision.phases)
        parsed: List[FeeLine] = []
        for position, item in enumerate(fee_lines, start=1):
            if not isinstance(item, dict):
                raise _Refusal(
                    "invalid_argument",
                    f"fee_lines[{position}] must be an object with description, quantity and unit_price_usd.",
                    "fee_lines",
                )
            description = _req_str(item.get("description"), f"fee_lines[{position}].description")
            quantity = _req_decimal(item.get("quantity"), f"fee_lines[{position}].quantity", 3, exclusive_minimum=Decimal("0"))
            unit = _req_decimal(
                item.get("unit_price_usd"), f"fee_lines[{position}].unit_price_usd", MONEY_DECIMALS, minimum=Decimal("0")
            )
            link = item.get("deliverable_name")
            if link is not None:
                if not isinstance(link, str):
                    raise _Refusal(
                        "invalid_argument",
                        f"fee_lines[{position}].deliverable_name must be a string or null.",
                        "fee_lines",
                    )
                if link not in names:
                    raise _Refusal(
                        "unmatched_deliverable",
                        f"fee_lines[{position}].deliverable_name {link!r} does not match any deliverable or phase "
                        f"of revision {revision.revision_number}; stored names: {', '.join(names) or 'none'}.",
                        "fee_lines",
                    )
            total = (quantity * unit).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            parsed.append(
                FeeLine(
                    proposal_reference=proposal.proposal_reference,
                    revision_number=revision.revision_number,
                    line_number=position,
                    description=description,
                    deliverable_name=link,
                    quantity=float(quantity),
                    unit_price_usd=float(unit),
                    line_total_usd=float(total),
                )
            )
        fee_total = sum((Decimal(str(line.line_total_usd)) for line in parsed), Decimal("0"))
        prior_total = revision.fee_total_usd

        prefix = f"{proposal.proposal_reference}|{revision.revision_number}|"
        for key in [key for key in self.config.fee_lines if key.startswith(prefix)]:
            del self.config.fee_lines[key]
        for line in parsed:
            self.config.fee_lines[f"{prefix}{line.line_number}"] = line
        now = self._now_local()
        revision.fee_total_usd = float(fee_total)
        revision.updated_at = now
        proposal.updated_at = now
        self._record_event(
            proposal.proposal_reference,
            revision.revision_number,
            "fee lines set",
            {
                "prior_fee_total_usd": prior_total,
                "new_fee_total_usd": float(fee_total),
                "line_count": len(parsed),
            },
        )
        return {
            "proposal_reference": proposal.proposal_reference,
            "revision_number": revision.revision_number,
            "state": revision.state,
            "currency": revision.currency,
            "fee_lines": [self._fee_line_out(line) for line in parsed],
            "fee_total_usd": revision.fee_total_usd,
            "updated_at": revision.updated_at,
        }

    @tool
    @_guarded
    def cite_design_export(
        self,
        proposal_reference: str,
        revision_number: int,
        asset_reference: str,
        asset_revision: int,
        export_reference: str,
    ) -> dict:
        """Pins a completed DesignLibrary export on a draft revision as the cited asset revision.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            revision_number: The draft revision to cite the export on.
            asset_reference: DesignLibrary asset reference the export came from.
            asset_revision: DesignLibrary asset revision number, 1 or greater; must match the recorded export.
            export_reference: Completed export reference from list_export_evidence.

        Returns:
            dict: the draft revision number and state with the citation snapshot (asset reference and revision,
            export reference, format, file_checksum, cited_at) plus fee_total_usd and updated_at. Pending, failed
            or superseded exports, or mismatched asset facts, are refused with export_not_citable.
        """
        proposal, revision = self._draft_target(proposal_reference, revision_number)
        asset = _req_str(asset_reference, "asset_reference")
        asset_rev = _req_int(asset_revision, "asset_revision", minimum=1)
        export_ref = _req_str(export_reference, "export_reference")
        evidence = self.config.export_evidence.get(export_ref)
        if evidence is None:
            raise _Refusal(
                "export_not_found",
                f"No export evidence is recorded for {export_ref}; record it with record_export_evidence first.",
                "export_reference",
            )
        if evidence.status != "completed" or evidence.format not in EXPORT_FORMATS or not evidence.file_checksum:
            raise _Refusal(
                "export_not_citable",
                f"Export {export_ref} has status {evidence.status} and cannot be cited; only a completed PDF or PNG "
                "export with a checksum is citable.",
                "export_reference",
            )
        if evidence.asset_reference != asset or evidence.asset_revision != asset_rev:
            raise _Refusal(
                "export_asset_mismatch",
                f"Export {export_ref} was produced from asset {evidence.asset_reference} revision "
                f"{evidence.asset_revision}, not {asset} revision {asset_rev}.",
                "asset_revision",
            )
        revision.citation = Citation(
            asset_reference=evidence.asset_reference,
            asset_revision=evidence.asset_revision,
            export_reference=evidence.export_reference,
            format=evidence.format,
            file_checksum=evidence.file_checksum,
            cited_at=self._now_local(),
        )
        now = self._now_local()
        revision.updated_at = now
        proposal.updated_at = now
        self._record_event(
            proposal.proposal_reference,
            revision.revision_number,
            "export cited",
            {
                "asset_reference": evidence.asset_reference,
                "asset_revision": evidence.asset_revision,
                "export_reference": evidence.export_reference,
                "format": evidence.format,
            },
        )
        return {
            "proposal_reference": proposal.proposal_reference,
            "revision_number": revision.revision_number,
            "state": revision.state,
            "citation": self._citation_out(revision.citation),
            "fee_total_usd": revision.fee_total_usd,
            "updated_at": revision.updated_at,
        }

    @tool
    @_guarded
    def issue_revision(self, proposal_reference: str, revision_number: int) -> dict:
        """Issues a complete draft as the current awaiting-approval revision with 30-day validity.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            revision_number: The draft revision to issue as awaiting approval.

        Returns:
            dict: the issued revision (state awaiting_approval, issued_at in studio local time, valid_until equal
            to the local issue date plus 30 days, frozen fee_total_usd and citation), the proposal status and
            current_revision_number, and the superseded predecessor if any. Incomplete fees, a missing or no longer
            completed citation, and a stale inquiry summary are refused.
        """
        proposal, revision = self._draft_target(proposal_reference, revision_number)
        lines = self._fee_lines_of(proposal.proposal_reference, revision.revision_number)
        if not lines or revision.fee_total_usd <= 0:
            raise _Refusal(
                "incomplete_revision",
                f"Revision {revision.revision_number} of {proposal.proposal_reference} has no priced fee lines; "
                "set fee lines with a positive total before issuing.",
                "revision_number",
            )
        if revision.citation is None:
            raise _Refusal(
                "citation_missing",
                f"Revision {revision.revision_number} of {proposal.proposal_reference} cites no design export; "
                "cite a completed export before issuing.",
                "revision_number",
            )
        evidence = self.config.export_evidence.get(revision.citation.export_reference)
        if evidence is None:
            raise _Refusal(
                "export_not_citable",
                f"The export cited by revision {revision.revision_number} "
                f"({revision.citation.export_reference}) is no longer recorded; cite a completed export again.",
                "revision_number",
            )
        if evidence.status != "completed" or evidence.format not in EXPORT_FORMATS or not evidence.file_checksum:
            raise _Refusal(
                "export_not_citable",
                f"The export cited by revision {revision.revision_number} ({evidence.export_reference}) is now "
                f"{evidence.status} and cannot be issued; cite a completed export again.",
                "revision_number",
            )
        latest_version = self._latest_version(proposal.inquiry_reference)
        if latest_version is None or proposal.inquiry_summary_version != latest_version:
            raise _Refusal(
                "stale_inquiry_summary",
                f"Proposal header is pinned to inquiry summary version {proposal.inquiry_summary_version} but "
                f"version {latest_version} is the latest recorded summary; re-pin it with correct_proposal_header.",
                "proposal_reference",
            )

        now_local = self._now_local()
        issue_date = self._today()
        valid_until = (issue_date + timedelta(days=VALIDITY_DAYS)).isoformat()
        prior_current = proposal.current_revision_number
        prior_revision = None
        if prior_current is not None and prior_current != revision.revision_number:
            prior_revision = self.config.revisions.get(f"{proposal.proposal_reference}|{prior_current}")
        if prior_revision is not None and prior_revision.state == "awaiting_approval":
            prior_revision.state = "superseded"
            prior_revision.superseded_by_revision = revision.revision_number
            prior_revision.superseded_at = now_local
            prior_revision.updated_at = now_local
        elif prior_revision is not None and prior_revision.state == "draft":
            prior_revision.state = "withdrawn"
            prior_revision.updated_at = now_local

        revision.state = "awaiting_approval"
        revision.issued_at = now_local
        revision.issued_by = OPERATOR
        revision.valid_until = valid_until
        revision.supersedes_revision = prior_current if prior_revision is not None else None
        revision.updated_at = now_local
        proposal.status = "awaiting_approval"
        proposal.current_revision_number = revision.revision_number
        proposal.updated_at = now_local
        self._record_event(
            proposal.proposal_reference,
            revision.revision_number,
            "issued",
            {
                "prior_state": "draft",
                "new_state": "awaiting_approval",
                "fee_total_usd": revision.fee_total_usd,
                "valid_until": valid_until,
                "supersedes_revision": revision.supersedes_revision,
            },
        )
        if prior_revision is not None and prior_revision.state == "superseded":
            self._record_event(
                proposal.proposal_reference,
                prior_revision.revision_number,
                "superseded",
                {
                    "prior_state": "awaiting_approval",
                    "new_state": "superseded",
                    "superseded_by_revision": revision.revision_number,
                },
            )
        return {
            "proposal_reference": proposal.proposal_reference,
            "proposal_status": proposal.status,
            "current_revision_number": proposal.current_revision_number,
            "revision": self._revision_full(revision),
            "superseded_revision": self._revision_brief(prior_revision) if prior_revision is not None else None,
            "updated_at": proposal.updated_at,
        }

    @tool
    @_guarded
    def open_scope_change_revision(
        self,
        proposal_reference: str,
        change_reason_code: Literal[
            "added_deliverable", "removed_deliverable", "revised_deliverable", "timeline_change", "fee_adjustment"
        ],
        client_request_reference: str,
        client_requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Opens the next numbered revision as a draft copied from the current revision, recording the client change.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            change_reason_code: One of added_deliverable, removed_deliverable, revised_deliverable, timeline_change,
                fee_adjustment.
            client_request_reference: The client's change-request reference, e.g. CR-FPB-02.
            client_requested_at: Instant the client asked for the change, ISO 8601 with offset; not before the
                current revision's issued_at and not after the current time.

        Returns:
            dict: the new draft revision pre-populated with the current revision's scope, fee lines and citation,
            plus change_reason_code, client_request_reference and client_requested_at; the proposal status and
            current_revision_number stay unchanged until the new revision is issued.
        """
        proposal = self._proposal_or_refuse(proposal_reference)
        if proposal.status == "withdrawn":
            raise _Refusal(
                "proposal_withdrawn",
                f"Proposal {proposal.proposal_reference} is withdrawn; no further revision can be opened.",
                "proposal_reference",
            )
        if not isinstance(change_reason_code, str) or change_reason_code not in SCOPE_CHANGE_REASONS:
            raise _Refusal(
                "invalid_argument",
                f"change_reason_code must be one of {', '.join(SCOPE_CHANGE_REASONS)}.",
                "change_reason_code",
            )
        request_reference = _req_str(client_request_reference, "client_request_reference")
        requested_at = _parse_instant(client_requested_at, "client_requested_at")
        current = self._current_revision(proposal)
        if current is None or current.state != "awaiting_approval":
            raise _Refusal(
                "no_current_revision",
                f"Proposal {proposal.proposal_reference} has no issued awaiting-approval revision to base a scope "
                "change on; issue revision 1 first.",
                "proposal_reference",
            )
        issued_at = _parse_instant(current.issued_at, "issued_at")
        if requested_at < issued_at:
            raise _Refusal(
                "invalid_argument",
                f"client_requested_at {client_requested_at} is before revision {current.revision_number} was issued "
                f"({current.issued_at}).",
                "client_requested_at",
            )
        if requested_at > self._now():
            raise _Refusal(
                "invalid_argument",
                f"client_requested_at {client_requested_at} is later than the current time {self._now_local()}.",
                "client_requested_at",
            )

        rows = self._revisions_of(proposal.proposal_reference)
        next_number = max((row.revision_number for row in rows), default=0) + 1
        existing_draft = next((row for row in rows if row.state == "draft"), None)
        if existing_draft is not None:
            raise _Refusal(
                "draft_revision_open",
                f"Proposal {proposal.proposal_reference} already has open draft revision "
                f"{existing_draft.revision_number}; issue it before opening another.",
                "proposal_reference",
            )
        now = self._now_local()
        revision = ProposalRevision(
            proposal_reference=proposal.proposal_reference,
            revision_number=next_number,
            state="draft",
            title=current.title,
            scope_summary=current.scope_summary,
            deliverables=[Deliverable(name=item.name, description=item.description) for item in current.deliverables],
            phases=list(current.phases),
            included_design_revision_rounds=current.included_design_revision_rounds,
            assumptions=current.assumptions,
            exclusions=current.exclusions,
            proposed_launch_date=current.proposed_launch_date,
            currency=CURRENCY,
            fee_total_usd=current.fee_total_usd,
            citation=current.citation.model_copy() if current.citation is not None else None,
            change_reason_code=change_reason_code,
            client_request_reference=request_reference,
            client_requested_at=_local_iso(requested_at),
            created_at=now,
            updated_at=now,
        )
        self.config.revisions[f"{proposal.proposal_reference}|{next_number}"] = revision
        for line in self._fee_lines_of(proposal.proposal_reference, current.revision_number):
            self.config.fee_lines[
                f"{proposal.proposal_reference}|{next_number}|{line.line_number}"
            ] = FeeLine(
                proposal_reference=proposal.proposal_reference,
                revision_number=next_number,
                line_number=line.line_number,
                description=line.description,
                deliverable_name=line.deliverable_name,
                quantity=line.quantity,
                unit_price_usd=line.unit_price_usd,
                line_total_usd=line.line_total_usd,
            )
        proposal.updated_at = now
        self._record_event(
            proposal.proposal_reference,
            next_number,
            "scope change opened",
            {
                "change_reason_code": change_reason_code,
                "client_request_reference": request_reference,
                "client_requested_at": revision.client_requested_at,
                "copied_from_revision": current.revision_number,
            },
        )
        return {
            "proposal_reference": proposal.proposal_reference,
            "proposal_status": proposal.status,
            "current_revision_number": proposal.current_revision_number,
            "revision": self._revision_full(revision),
            "current_revision_unchanged": True,
        }

    @tool
    @_guarded
    def correct_proposal_header(
        self,
        proposal_reference: str,
        reason: str,
        summary_version: Optional[int] = None,
        business_name: Optional[str] = None,
        contact_first_name: Optional[str] = None,
        contact_last_name: Optional[str] = None,
        contact_email: Optional[str] = None,
        contact_phone: Optional[str] = None,
        project_type_code: Optional[str] = None,
        budget_band_code: Optional[str] = None,
        budget_min_usd: Optional[float] = None,
        budget_max_usd: Optional[float] = None,
        desired_launch_date: Optional[str] = None,
    ) -> dict:
        """Re-pins the proposal header to a recorded qualified summary, leaving issued revisions untouched.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            reason: Why the header is being corrected or re-pinned; stored on the header corrected event.
            summary_version: Recorded summary version to re-pin to; omit to use the inquiry's latest version.
            business_name: Optional corrected business name; must equal the target recorded summary.
            contact_first_name: Optional corrected contact first name; must equal the target summary.
            contact_last_name: Optional corrected contact last name; must equal the target summary.
            contact_email: Optional corrected contact email; must equal the target summary.
            contact_phone: Optional corrected contact phone; must equal the target summary.
            project_type_code: Optional corrected project type code; must equal the target summary.
            budget_band_code: Optional corrected budget band code; must equal the target summary.
            budget_min_usd: Optional corrected budget band lower bound; must equal the target summary.
            budget_max_usd: Optional corrected budget band upper bound; must equal the target summary.
            desired_launch_date: Optional corrected desired launch date, YYYY-MM-DD; must equal the target summary.

        Returns:
            dict: the corrected proposal header with its new inquiry_summary_version and facts, the prior_values that
            changed and the reason. Any supplied value differing from the recorded summary is refused with
            header_value_mismatch; frozen issued revisions keep their own scope, fee and citation.
        """
        proposal = self._proposal_or_refuse(proposal_reference)
        if proposal.status == "withdrawn":
            raise _Refusal(
                "proposal_withdrawn",
                f"Proposal {proposal.proposal_reference} is withdrawn; its header can no longer be corrected.",
                "proposal_reference",
            )
        why = _req_str(reason, "reason")
        if summary_version is not None:
            version = _req_int(summary_version, "summary_version", minimum=1)
        else:
            version = self._latest_version(proposal.inquiry_reference)
            if version is None:
                raise _Refusal(
                    "no_recorded_inquiry",
                    f"No qualified inquiry summary is recorded for {proposal.inquiry_reference}.",
                    "inquiry_reference",
                )
        target = self.config.qualified_inquiries.get(f"{proposal.inquiry_reference}|{version}")
        if target is None:
            raise _Refusal(
                "summary_not_recorded",
                f"Inquiry {proposal.inquiry_reference} summary version {version} is not recorded; record it with "
                "record_qualified_inquiry first.",
                "summary_version",
            )

        supplied = {
            "business_name": business_name,
            "contact_first_name": contact_first_name,
            "contact_last_name": contact_last_name,
            "contact_email": contact_email,
            "contact_phone": contact_phone,
            "project_type_code": project_type_code,
            "budget_band_code": budget_band_code,
            "desired_launch_date": desired_launch_date,
        }
        expected = {
            "business_name": target.business_name,
            "contact_first_name": target.contact_first_name,
            "contact_last_name": target.contact_last_name,
            "contact_email": target.contact_email,
            "contact_phone": target.contact_phone,
            "project_type_code": target.project_type_code,
            "budget_band_code": target.budget_band_code,
            "desired_launch_date": target.desired_launch_date,
        }
        for field_name, value in supplied.items():
            if value is None:
                continue
            if not isinstance(value, str):
                raise _Refusal("invalid_argument", f"{field_name} must be a string when supplied.", field_name)
            if field_name == "desired_launch_date":
                _parse_date(value, field_name)
            if value != expected[field_name]:
                raise _Refusal(
                    "header_value_mismatch",
                    f"{field_name} {value!r} does not match the recorded summary version {version} value "
                    f"{expected[field_name]!r}.",
                    field_name,
                )
        if budget_min_usd is not None:
            low = _req_decimal(budget_min_usd, "budget_min_usd", MONEY_DECIMALS, minimum=Decimal("0"))
            if low != Decimal(str(target.budget_min_usd)):
                raise _Refusal(
                    "header_value_mismatch",
                    f"budget_min_usd {budget_min_usd} does not match the recorded summary version {version} value "
                    f"{target.budget_min_usd}.",
                    "budget_min_usd",
                )
        if budget_max_usd is not None:
            high = _req_decimal(budget_max_usd, "budget_max_usd", MONEY_DECIMALS, minimum=Decimal("0"))
            if high != Decimal(str(target.budget_max_usd)):
                raise _Refusal(
                    "header_value_mismatch",
                    f"budget_max_usd {budget_max_usd} does not match the recorded summary version {version} value "
                    f"{target.budget_max_usd}.",
                    "budget_max_usd",
                )

        prior_values: Dict[str, Union[str, int, float, bool, None]] = {
            "inquiry_summary_version": proposal.inquiry_summary_version,
            "business_name": proposal.business_name,
            "contact_phone": proposal.contact_phone,
            "budget_band_code": proposal.budget_band_code,
            "budget_min_usd": proposal.budget_min_usd,
            "budget_max_usd": proposal.budget_max_usd,
            "desired_launch_date": proposal.desired_launch_date,
        }
        proposal.inquiry_summary_version = target.summary_version
        proposal.business_name = target.business_name
        proposal.contact_first_name = target.contact_first_name
        proposal.contact_last_name = target.contact_last_name
        proposal.contact_email = target.contact_email
        proposal.contact_phone = target.contact_phone
        proposal.project_type_code = target.project_type_code
        proposal.budget_band_code = target.budget_band_code
        proposal.budget_min_usd = target.budget_min_usd
        proposal.budget_max_usd = target.budget_max_usd
        proposal.desired_launch_date = target.desired_launch_date
        proposal.updated_at = self._now_local()
        self._record_event(
            proposal.proposal_reference,
            None,
            "header corrected",
            {
                "reason": why,
                "prior_summary_version": prior_values["inquiry_summary_version"],
                "new_summary_version": target.summary_version,
                "prior_budget_band_code": prior_values["budget_band_code"],
                "new_budget_band_code": target.budget_band_code,
                "prior_desired_launch_date": prior_values["desired_launch_date"],
                "new_desired_launch_date": target.desired_launch_date,
            },
        )
        out = self._proposal_out(proposal)
        out["prior_values"] = prior_values
        out["reason"] = why
        return out

    @tool
    @_guarded
    def withdraw_proposal(
        self,
        proposal_reference: str,
        withdrawal_reason_code: Literal[
            "client_declined", "client_went_silent", "opened_in_error", "replaced_by_new_proposal"
        ],
        note: str,
    ) -> dict:
        """Withdraws a proposal terminally, moving its draft and current revisions to withdrawn.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            withdrawal_reason_code: One of client_declined, client_went_silent, opened_in_error,
                replaced_by_new_proposal.
            note: Short explanation retained on the withdrawn proposal and its event.

        Returns:
            dict: the withdrawn proposal with withdrawn_at, its reason code and note, current_revision_number and the
            revision list showing withdrawn drafts and current revision. Superseded revisions stay superseded, the
            reference is never reused, and every later write refuses with proposal_withdrawn.
        """
        proposal = self._proposal_or_refuse(proposal_reference)
        if proposal.status == "withdrawn":
            raise _Refusal(
                "proposal_withdrawn",
                f"Proposal {proposal.proposal_reference} was already withdrawn at {proposal.withdrawn_at}.",
                "proposal_reference",
            )
        if not isinstance(withdrawal_reason_code, str) or withdrawal_reason_code not in WITHDRAWAL_REASONS:
            raise _Refusal(
                "invalid_argument",
                f"withdrawal_reason_code must be one of {', '.join(WITHDRAWAL_REASONS)}.",
                "withdrawal_reason_code",
            )
        why = _req_str(note, "note")
        now = self._now_local()
        closed: List[int] = []
        for row in self._revisions_of(proposal.proposal_reference):
            if row.state in ("draft", "awaiting_approval"):
                row.state = "withdrawn"
                row.updated_at = now
                closed.append(row.revision_number)
        proposal.status = "withdrawn"
        proposal.withdrawn_at = now
        proposal.withdrawal_reason_code = withdrawal_reason_code
        proposal.withdrawal_note = why
        proposal.updated_at = now
        self._record_event(
            proposal.proposal_reference,
            None,
            "withdrawn",
            {
                "prior_status": "awaiting_approval" if proposal.current_revision_number else "draft",
                "new_status": "withdrawn",
                "withdrawal_reason_code": withdrawal_reason_code,
                "withdrawn_revisions": ",".join(str(number) for number in closed) or None,
            },
        )
        return self._proposal_out(proposal)

    @tool
    @_guarded
    def list_proposals(
        self,
        status: Optional[Literal["draft", "awaiting_approval", "withdrawn"]] = None,
        inquiry_reference: Optional[str] = None,
        revision_state: Optional[Literal["draft", "awaiting_approval", "superseded", "withdrawn"]] = None,
        updated_since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Lists proposals, most recently updated first, so the reference downstream members key on is found.

        Args:
            status: Filter by proposal status: draft, awaiting_approval or withdrawn.
            inquiry_reference: Filter by the inquiry reference the proposal was opened on.
            revision_state: Filter to proposals having at least one revision in this state: draft,
                awaiting_approval, superseded or withdrawn.
            updated_since: Only proposals updated at or after this ISO 8601 instant.
            limit: Page size, 1 to 100; default 20.
            offset: Number of matching proposals to skip; default 0.

        Returns:
            dict: items with proposal_reference, inquiry reference and pinned summary version, business name, status,
            current_revision_number with its state, fee_total_usd, currency, valid_until and derived validity_state,
            plus created_at and updated_at; total, limit and offset. Withdrawn proposals remain listed.
        """
        size = self._page(limit, 20, 100, "limit")
        skip = self._page(offset, 0, 1000000, "offset", minimum=0)
        wanted_status = None
        if status is not None:
            if status not in PROPOSAL_STATUSES:
                raise _Refusal("invalid_argument", f"status must be one of {', '.join(PROPOSAL_STATUSES)}.", "status")
            wanted_status = status
        wanted_state = None
        if revision_state is not None:
            if revision_state not in REVISION_STATES:
                raise _Refusal(
                    "invalid_argument", f"revision_state must be one of {', '.join(REVISION_STATES)}.", "revision_state"
                )
            wanted_state = revision_state
        wanted_inquiry = _req_str(inquiry_reference, "inquiry_reference") if inquiry_reference is not None else None
        since = _parse_instant(updated_since, "updated_since") if updated_since is not None else None

        rows = []
        for proposal in self.config.proposals.values():
            if wanted_status is not None and proposal.status != wanted_status:
                continue
            if wanted_inquiry is not None and proposal.inquiry_reference != wanted_inquiry:
                continue
            if wanted_state is not None and not any(
                row.state == wanted_state for row in self._revisions_of(proposal.proposal_reference)
            ):
                continue
            if since is not None and _parse_instant(proposal.updated_at, "updated_at") < since:
                continue
            rows.append(proposal)
        rows.sort(key=lambda p: (p.updated_at, p.proposal_reference), reverse=True)
        page = rows[skip: skip + size]
        items = []
        for proposal in page:
            current = self._current_revision(proposal)
            items.append(
                {
                    "proposal_reference": proposal.proposal_reference,
                    "inquiry_reference": proposal.inquiry_reference,
                    "inquiry_summary_version": proposal.inquiry_summary_version,
                    "business_name": proposal.business_name,
                    "status": proposal.status,
                    "current_revision_number": proposal.current_revision_number,
                    "current_revision_state": current.state if current is not None else None,
                    "fee_total_usd": current.fee_total_usd if current is not None else 0.0,
                    "currency": proposal.currency,
                    "valid_until": current.valid_until if current is not None else None,
                    "validity_state": self._validity_state(current) if current is not None else "not_issued",
                    "created_at": proposal.created_at,
                    "updated_at": proposal.updated_at,
                }
            )
        return {"items": items, "total": len(rows), "limit": size, "offset": skip}

    @tool
    @_guarded
    def get_proposal(self, proposal_reference: str) -> dict:
        """Reads one case end to end: header, current revision, revision trail, cited exports and events.

        Args:
            proposal_reference: Proposal reference from list_proposals.

        Returns:
            dict: the header with copied inquiry facts and pinned summary version, status and
            current_revision_number; the full current revision with scope, deliverables, phases, rounds, fee lines,
            fee_total_usd, frozen citation, issued_at, valid_until and supersession links; the ordered revision
            list; the export evidence cited; and the event trail. Unknown references return not_found.
        """
        proposal = self._proposal_or_refuse(proposal_reference)
        rows = self._revisions_of(proposal.proposal_reference)
        current = self._current_revision(proposal)
        cited: List[str] = []
        for row in rows:
            if row.citation is not None and row.citation.export_reference not in cited:
                cited.append(row.citation.export_reference)
        out = self._proposal_out(proposal)
        out["current_revision"] = self._revision_full(current) if current is not None else None
        out["revisions"] = [self._revision_full(row) for row in rows]
        out["export_evidence"] = [
            self._export_out(self.config.export_evidence[reference])
            for reference in cited
            if reference in self.config.export_evidence
        ]
        events = [e for e in self.config.events.values() if e.proposal_reference == proposal.proposal_reference]
        events.sort(key=lambda e: (e.occurred_at, e.event_id))
        out["events"] = [
            {
                "event_id": event.event_id,
                "event_type": event.event_type,
                "revision_number": event.revision_number,
                "occurred_at": event.occurred_at,
                "actor": event.actor,
                "detail": dict(event.detail),
            }
            for event in events
        ]
        return out

    @tool
    @_guarded
    def list_proposal_revisions(
        self,
        proposal_reference: str,
        state: Optional[Literal["draft", "awaiting_approval", "superseded", "withdrawn"]] = None,
        current_only: Optional[bool] = None,
    ) -> dict:
        """Lists one proposal's numbered revisions in order, proving which revision is current and what it cites.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            state: Filter by revision state: draft, awaiting_approval, superseded or withdrawn.
            current_only: When true, return only the proposal's current revision; default false returns all.

        Returns:
            dict: proposal_reference, current_revision_number, items ordered by revision_number and total. Each item
            carries state, title, included_design_revision_rounds, fee_total_usd, currency, cited asset_revision and
            export_reference with format, issued_at/by, valid_until, derived validity_state, supersession links and
            the change reason fields. Unknown references return not_found.
        """
        proposal = self._proposal_or_refuse(proposal_reference)
        wanted_state = None
        if state is not None:
            if state not in REVISION_STATES:
                raise _Refusal("invalid_argument", f"state must be one of {', '.join(REVISION_STATES)}.", "state")
            wanted_state = state
        if current_only is not None and not isinstance(current_only, bool):
            raise _Refusal("invalid_argument", "current_only must be a boolean.", "current_only")
        rows = self._revisions_of(proposal.proposal_reference)
        if wanted_state is not None:
            rows = [row for row in rows if row.state == wanted_state]
        if current_only:
            rows = [row for row in rows if row.revision_number == proposal.current_revision_number]
        items = []
        for row in rows:
            brief = self._revision_brief(row)
            brief["asset_revision"] = row.citation.asset_revision if row.citation is not None else None
            brief["export_reference"] = row.citation.export_reference if row.citation is not None else None
            brief["export_format"] = row.citation.format if row.citation is not None else None
            items.append(brief)
        return {
            "proposal_reference": proposal.proposal_reference,
            "current_revision_number": proposal.current_revision_number,
            "items": items,
            "total": len(items),
        }

    @tool
    @_guarded
    def list_proposal_events(
        self,
        proposal_reference: str,
        event_type: Optional[
            Literal[
                "created",
                "scope updated",
                "fee lines set",
                "export cited",
                "issued",
                "superseded",
                "scope change opened",
                "header corrected",
                "withdrawn",
            ]
        ] = None,
        revision_number: Optional[int] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Returns the append-only audit trail of one proposal with the before/after values of each write.

        Args:
            proposal_reference: Proposal reference from list_proposals.
            event_type: Filter by event type: created, scope updated, fee lines set, export cited, issued,
                superseded, scope change opened, header corrected or withdrawn.
            revision_number: Only events concerning this revision number.
            limit: Page size, 1 to 200; default 50.
            offset: Number of matching events to skip; default 0.

        Returns:
            dict: items ordered by occurred_at then event_id, each with event_id, event_type, revision_number,
            occurred_at, actor and a detail object of prior/new values and reason codes; plus total, limit and offset.
            Unknown references return not_found.
        """
        proposal = self._proposal_or_refuse(proposal_reference)
        size = self._page(limit, 50, 200, "limit")
        skip = self._page(offset, 0, 1000000, "offset", minimum=0)
        wanted_type = None
        if event_type is not None:
            if event_type not in EVENT_TYPES:
                raise _Refusal(
                    "invalid_argument", f"event_type must be one of {', '.join(EVENT_TYPES)}.", "event_type"
                )
            wanted_type = event_type
        wanted_revision = None
        if revision_number is not None:
            wanted_revision = _req_int(revision_number, "revision_number", minimum=1)
        rows = [e for e in self.config.events.values() if e.proposal_reference == proposal.proposal_reference]
        if wanted_type is not None:
            rows = [e for e in rows if e.event_type == wanted_type]
        if wanted_revision is not None:
            rows = [e for e in rows if e.revision_number == wanted_revision]
        rows.sort(key=lambda e: (e.occurred_at, e.event_id))
        page = rows[skip: skip + size]
        return {
            "items": [
                {
                    "event_id": event.event_id,
                    "event_type": event.event_type,
                    "revision_number": event.revision_number,
                    "occurred_at": event.occurred_at,
                    "actor": event.actor,
                    "detail": dict(event.detail),
                }
                for event in page
            ],
            "total": len(rows),
            "limit": size,
            "offset": skip,
        }

    # __TOOLS__


DATABASE_SCHEMA = [
    QualifiedInquiryRecord,
    StatusChange,
    ExportEvidence,
    Deliverable,
    Citation,
    FeeLine,
    ProposalRevision,
    Proposal,
    ProposalEvent,
    ProposalDeskState,
]

TOOL_CLASS = ProposalDesk
