"""ApprovalGate — the program director's exception-approval desk for Kestrel Ridge.

ApprovalGate registers one exact RosterGrid candidate roster version, independently
re-verifies the cited effective-dated staff references against its own staff mirror and
records the approval or refusal standing that RosterGrid mirrors before publishing.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

ROSTER_RECORD = "AD-2026"
SITE = "Main Campus"
SESSION_START = date(2026, 10, 12)
SESSION_END = date(2026, 10, 23)
DECISION_DEADLINE_UTC = datetime(2026, 10, 12, 14, 0, 0, tzinfo=timezone.utc)
DECISION_DEADLINE_TEXT = "2026-10-12T14:00:00Z"
OPENING_TIME = "2026-10-05T16:00:00+00:00"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
VERSION_RE = re.compile(r"^AD-2026-v(0|[1-9][0-9]*)$")

ROLE_CODES = ("LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT")
SHIFT_CODES = ("AM", "PM", "NIGHT")
STAFF_STATUSES = ("ACTIVE", "LEAVE", "INACTIVE")
REASON_CODES = ("OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION")
REFUSAL_BASES = (
    "STATUS_NOT_ACTIVE",
    "ROLE_INELIGIBLE",
    "UNKNOWN_REFERENCE",
    "CLAIM_CONFLICT",
    "SUPERSEDED_VERSION",
    "DEADLINE_PASSED",
    "DECISION_EXISTS",
    "OPERATOR_JUDGMENT",
)
STANDING_STATUSES = (
    "NO_DECISION",
    "APPROVED",
    "REFUSED",
    "WITHDRAWN",
    "SUPERSEDED_BY_NEWER_VERSION",
)

RoleCode = Literal["LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT"]
ShiftCode = Literal["AM", "PM", "NIGHT"]
StaffStatus = Literal["ACTIVE", "LEAVE", "INACTIVE"]
ReasonCode = Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"]
RefusalBasis = Literal[
    "STATUS_NOT_ACTIVE",
    "ROLE_INELIGIBLE",
    "UNKNOWN_REFERENCE",
    "CLAIM_CONFLICT",
    "SUPERSEDED_VERSION",
    "DEADLINE_PASSED",
    "DECISION_EXISTS",
    "OPERATOR_JUDGMENT",
]
StoredStatus = Literal["REGISTERED", "DECIDED", "WITHDRAWN", "SUPERSEDED_BY_NEWER_VERSION"]
StandingStatus = Literal["CURRENT", "SUPERSEDED", "SUPERSEDED_BY_NEWER_VERSION"]
StandingViewStatus = Literal[
    "NO_DECISION", "APPROVED", "REFUSED", "WITHDRAWN", "SUPERSEDED_BY_NEWER_VERSION"
]
LineValue = Union[str, int, float, bool, None, List[str]]


class GateError(Exception):
    """A controlled refusal: nothing is written and the error envelope is returned."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error, "success": False}


def parse_local_date(value, field: str, code: str) -> date:
    """Parse a strict YYYY-MM-DD local calendar date, preserving the exact input."""
    if not isinstance(value, str):
        raise GateError(code, f"{field} must be a local date string in YYYY-MM-DD format.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise GateError(
            code,
            f"{field} must be a local America/Los_Angeles date in YYYY-MM-DD format; "
            f"received {value!r}.",
            field,
        )
    if parsed.isoformat() != value:
        raise GateError(
            code,
            f"{field} must be a zero-padded YYYY-MM-DD local date; received {value!r}.",
            field,
        )
    return parsed


def parse_instant(value, field: str, code: str) -> datetime:
    """Parse an ISO-8601 instant with an explicit UTC offset into an aware datetime."""
    if not isinstance(value, str):
        raise GateError(code, f"{field} must be an ISO-8601 instant string.", field)
    candidate = value
    if candidate.endswith("Z") or candidate.endswith("z"):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise GateError(
            code,
            f"{field} must be an ISO-8601 instant such as 2026-10-06T17:12:00Z; "
            f"received {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise GateError(code, f"{field} must carry an explicit UTC offset; received {value!r}.", field)
    return parsed.astimezone(timezone.utc)


def as_money(value, field: str) -> float:
    """Validate a non-negative money amount with at most two decimal places."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise GateError(code="INVALID_AMOUNT", message=f"{field} must be a number in USD.", field=field)
    if isinstance(value, float) and not math.isfinite(value):
        raise GateError(code="INVALID_AMOUNT", message=f"{field} must be a finite number.", field=field)
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise GateError(code="INVALID_AMOUNT", message=f"{field} must be a decimal number.", field=field)
    if not amount.is_finite():
        raise GateError(code="INVALID_AMOUNT", message=f"{field} must be a finite number.", field=field)
    if amount < 0:
        raise GateError(code="INVALID_AMOUNT", message=f"{field} must be zero or greater.", field=field)
    if amount.as_tuple().exponent < -2:
        raise GateError(
            code="INVALID_AMOUNT",
            message=f"{field} allows at most 2 decimal places of USD; received {value!r}.",
            field=field,
        )
    rounded = float(amount.quantize(Decimal("0.01")))
    if not math.isfinite(rounded):
        raise GateError(code="INVALID_AMOUNT", message=f"{field} is out of the supported range.", field=field)
    return rounded


class StatusPeriod(BaseModel):
    """One effective-dated staff status period; inclusive at both ends."""

    status: StaffStatus = Field(description="ACTIVE, LEAVE or INACTIVE during this period.")
    effective_from: str = Field(pattern=DATE_PATTERN, description="First local date the status applies.")
    effective_to: Optional[str] = Field(
        default=None, pattern=DATE_PATTERN, description="Last local date the status applies; null is open-ended."
    )


class StaffStatusMirrorEntry(BaseModel):
    """Read-only, effective-dated adaptation of one StaffAtlas staff record."""

    staff_reference: str = Field(description="Exact StaffAtlas reference such as JR-104, JR-207 or SO-311.")
    display_name: str = Field(description="Human display name; never a key, because two staff are 'Jordan Reyes'.")
    role_eligibility: List[RoleCode] = Field(description="Role codes this reference may fill.")
    status_periods: List[StatusPeriod] = Field(description="Ordered effective-dated status periods.")
    revision: int = Field(ge=0, description="StaffAtlas revision; the staleness key for decision evidence.")
    mirrored_at: str = Field(description="Instant this mirror entry was seeded or last corrected.")


class ExceptionLine(BaseModel):
    """One roster line the candidate version puts under exception."""

    line_index: int = Field(ge=0, description="Caller-supplied line index echoed from RosterGrid.")
    shift_date: str = Field(pattern=DATE_PATTERN, description="Local shift start date inside the session.")
    shift_code: ShiftCode = Field(description="AM 07:00-15:00, PM 15:00-23:00, NIGHT 23:00-07:00 local.")
    role_code: RoleCode = Field(description="Role code of the line.")
    site: str = Field(description="Site of the line; Main Campus.")
    staff_reference: str = Field(description="Exact StaffAtlas staff reference cited by the line.")
    claimed_status: Optional[StaffStatus] = Field(default=None, description="Status the candidate claims; not evidence.")
    claimed_roles: List[RoleCode] = Field(default_factory=list, description="Roles the candidate claims; not evidence.")


class VerificationEvidence(BaseModel):
    """The gate's own read of one cited reference at decision time."""

    staff_reference: str = Field(description="Exact reference as cited by the line.")
    as_of_date: str = Field(description="The line's local shift start date used for the evaluation.")
    reference_found: bool = Field(description="Whether the reference exists in the staff mirror.")
    observed_display_name: Optional[str] = Field(default=None, description="Display name observed in the mirror.")
    observed_status: Optional[StaffStatus] = Field(default=None, description="Status governing the as-of date.")
    observed_roles: List[RoleCode] = Field(default_factory=list, description="Role eligibility observed.")
    mirror_revision: Optional[int] = Field(default=None, description="Mirror revision captured with the evidence.")


class CandidateSubmission(BaseModel):
    """The gate's registration of one exact RosterGrid candidate roster version."""

    submission_id: str = Field(description="Gate-local identifier such as SUB-0001.")
    roster_record: str = Field(default=ROSTER_RECORD, description="Shared roster identity; AD-2026.")
    roster_version: str = Field(description="Exact RosterGrid version string, AD-2026-v<integer>.")
    site: str = Field(description="Site the candidate covers; Main Campus.")
    reason_code: ReasonCode = Field(description="Exception the candidate carries.")
    exception_lines: List[ExceptionLine] = Field(description="Ordered lines under exception.")
    claimed_submitted_at: Optional[str] = Field(default=None, description="Instant RosterGrid claims it submitted.")
    received_at: str = Field(description="Gate clock instant of registration.")
    estimated_overtime_cost_usd: Optional[float] = Field(
        default=None, description="Estimated USD overtime cost; required for OVERTIME."
    )
    status: StoredStatus = Field(default="REGISTERED", description="REGISTERED, DECIDED, WITHDRAWN or SUPERSEDED_BY_NEWER_VERSION.")
    withdrawal_reason: Optional[str] = Field(default=None, description="Reason supplied on withdrawal.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant of withdrawal.")
    superseded_by_version: Optional[str] = Field(default=None, description="Higher version that demoted this one.")


class DecisionRecord(BaseModel):
    """An immutable named approval or refusal carrying the gate's own verification evidence."""

    decision_id: str = Field(description="Gate-local identifier such as DEC-0001.")
    submission_id: str = Field(description="Submission this decision was recorded against.")
    roster_record: str = Field(default=ROSTER_RECORD, description="Shared roster identity; AD-2026.")
    roster_version: str = Field(description="Exact version this decision names.")
    decision_reason: ReasonCode = Field(description="Must equal the submission's reason code.")
    outcome: Literal["APPROVED", "REFUSED"] = Field(description="APPROVED or REFUSED.")
    decided_at: str = Field(description="Gate clock instant the decision was recorded.")
    decided_by: str = Field(default="Program Director", description="The single operator this gate serves.")
    rationale: Optional[str] = Field(default=None, description="Required free-text justification on refusal.")
    refusal_basis: Optional[RefusalBasis] = Field(default=None, description="Closed basis code on refusal.")
    verification_evidence: List[VerificationEvidence] = Field(description="Observed reference facts captured at decision time.")
    approved_overtime_cost_usd: Optional[float] = Field(
        default=None, description="Derived from the submission on an OVERTIME approval."
    )
    supersedes_decision_id: Optional[str] = Field(default=None, description="Earlier current decision this record replaces.")
    standing: StandingStatus = Field(default="CURRENT", description="CURRENT, SUPERSEDED or SUPERSEDED_BY_NEWER_VERSION.")
    superseded_by_version: Optional[str] = Field(default=None, description="Higher version that demoted this decision.")


def _seed_staff_mirror() -> Dict[str, StaffStatusMirrorEntry]:
    """Opening StaffAtlas facts, including the JR-207 late LEAVE correction from 14 October."""
    return {
        "JR-104": StaffStatusMirrorEntry(
            staff_reference="JR-104",
            display_name="Jordan Reyes",
            role_eligibility=["FIELD"],
            status_periods=[StatusPeriod(status="ACTIVE", effective_from="2026-09-01", effective_to=None)],
            revision=2,
            mirrored_at="2026-10-05T15:40:00Z",
        ),
        "JR-207": StaffStatusMirrorEntry(
            staff_reference="JR-207",
            display_name="Jordan Reyes",
            role_eligibility=["HEALTH"],
            status_periods=[
                StatusPeriod(status="ACTIVE", effective_from="2026-09-01", effective_to="2026-10-13"),
                StatusPeriod(status="LEAVE", effective_from="2026-10-14", effective_to=None),
            ],
            revision=3,
            mirrored_at="2026-10-05T15:40:00Z",
        ),
        "SO-311": StaffStatusMirrorEntry(
            staff_reference="SO-311",
            display_name="Sam Okafor",
            role_eligibility=["HEALTH"],
            status_periods=[StatusPeriod(status="ACTIVE", effective_from="2026-06-01", effective_to=None)],
            revision=1,
            mirrored_at="2026-10-05T15:40:00Z",
        ),
    }


class MainModel(BaseModel):
    """Complete ApprovalGate state."""

    current_time: str = Field(default=OPENING_TIME, description="Gate clock; the runtime advances it.")
    submission_seq: int = Field(default=0, ge=0, description="Last allocated submission number.")
    decision_seq: int = Field(default=0, ge=0, description="Last allocated decision number.")
    staff_mirror: Dict[str, StaffStatusMirrorEntry] = Field(
        default_factory=_seed_staff_mirror, description="Read-only staff mirror keyed by exact staff reference."
    )
    submissions: Dict[str, CandidateSubmission] = Field(
        default_factory=dict, description="Registered candidate submissions keyed by exact roster version."
    )
    decisions: Dict[str, DecisionRecord] = Field(
        default_factory=dict, description="Recorded decisions keyed by decision id."
    )


AUTHORING_POLICY = {
    "seed": ["/staff_mirror"],
    "advance": ["/staff_mirror"],
    "protected": [
        "/current_time",
        "/submission_seq",
        "/decision_seq",
        "/staff_mirror/*/staff_reference",
        "/submissions/*/submission_id",
        "/submissions/*/roster_version",
        "/submissions/*/received_at",
        "/decisions/*/decision_id",
        "/decisions/*/roster_version",
        "/decisions/*/decided_at",
        "/decisions/*/verification_evidence",
    ],
    "collections": {
        "/submissions": {
            "key": "roster_version",
            "counter": "/submission_seq",
            "counter_prefix": "SUB-",
            "counter_offset": 1,
        },
        "/decisions": {
            "key": "decision_id",
            "counter": "/decision_seq",
            "counter_prefix": "DEC-",
            "counter_offset": 1,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: the staff mirror may only be corrected, never rewritten."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"Unknown authoring mode {mode!r}; only 'seed' and 'advance' are supported.")
    before_mirror = before.get("staff_mirror") or {}
    after_mirror = after.get("staff_mirror") or {}
    if not isinstance(after_mirror, dict):
        raise ValueError("staff_mirror must be an object keyed by exact staff_reference.")
    for ref in before_mirror:
        if ref not in after_mirror:
            raise ValueError(
                f"Staff mirror entry {ref!r} cannot be deleted; a correction appends a status period and advances revision instead."
            )
    for ref, raw in after_mirror.items():
        try:
            entry = StaffStatusMirrorEntry(**raw)
        except Exception as exc:  # noqa: BLE001 - surfaced as an authoring error
            raise ValueError(f"Staff mirror entry {ref!r} is not a valid record: {exc}")
        if entry.staff_reference != ref:
            raise ValueError(
                f"Staff mirror entry {ref!r} stores staff_reference {entry.staff_reference!r}; the key and the field must match."
            )
        if not entry.role_eligibility:
            raise ValueError(f"Staff mirror entry {ref!r} must list at least one eligible role.")
        previous_start: Optional[date] = None
        for period in entry.status_periods:
            try:
                start = date.fromisoformat(period.effective_from)
            except ValueError:
                raise ValueError(
                    f"Staff mirror entry {ref!r} has effective_from {period.effective_from!r}; accepted values are zero-padded YYYY-MM-DD local dates."
                )
            if period.effective_from != start.isoformat():
                raise ValueError(
                    f"Staff mirror entry {ref!r} has effective_from {period.effective_from!r}; accepted values are zero-padded YYYY-MM-DD local dates."
                )
            end: Optional[date] = None
            if period.effective_to is not None:
                try:
                    end = date.fromisoformat(period.effective_to)
                except ValueError:
                    raise ValueError(
                        f"Staff mirror entry {ref!r} has effective_to {period.effective_to!r}; accepted values are zero-padded YYYY-MM-DD local dates or null."
                    )
                if period.effective_to != end.isoformat():
                    raise ValueError(
                        f"Staff mirror entry {ref!r} has effective_to {period.effective_to!r}; accepted values are zero-padded YYYY-MM-DD local dates or null."
                    )
                if end < start:
                    raise ValueError(
                        f"Staff mirror entry {ref!r} period starting {period.effective_from} ends {period.effective_to}; accepted values keep effective_to on or after effective_from."
                    )
            if previous_start is not None and start <= previous_start:
                raise ValueError(
                    f"Staff mirror entry {ref!r} period starting {start.isoformat()} must start after the previous period ({previous_start.isoformat()})."
                )
            previous_start = start
        old_raw = before_mirror.get(ref)
        if old_raw is None:
            continue
        try:
            old = StaffStatusMirrorEntry(**old_raw)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Existing staff mirror entry {ref!r} is not a valid record: {exc}")
        if old.display_name != entry.display_name:
            raise ValueError(
                f"Staff mirror entry {ref!r} display_name is owned by StaffAtlas; accepted value is {old.display_name!r}."
            )
        if list(old.role_eligibility) != list(entry.role_eligibility):
            raise ValueError(
                f"Staff mirror entry {ref!r} role_eligibility is owned by StaffAtlas; accepted value is {list(old.role_eligibility)}."
            )
        if entry.revision < old.revision:
            raise ValueError(
                f"Staff mirror entry {ref!r} revision cannot decrease; accepted value is {old.revision} or higher."
            )
        old_len = len(old.status_periods)
        if len(entry.status_periods) < old_len:
            raise ValueError(
                f"Staff mirror entry {ref!r} cannot drop status periods ({old_len} stored); a correction only appends one."
            )
        for index in range(old_len):
            committed = old.status_periods[index]
            replacement = entry.status_periods[index]
            if committed.status != replacement.status or committed.effective_from != replacement.effective_from:
                raise ValueError(
                    f"Staff mirror entry {ref!r} status period {index} is committed history "
                    f"({committed.status} from {committed.effective_from}); a correction only appends a new period."
                )
            if committed.effective_to != replacement.effective_to:
                closes_latest = index == old_len - 1 and committed.effective_to is None
                if not closes_latest:
                    raise ValueError(
                        f"Staff mirror entry {ref!r} status period {index} end date is committed "
                        f"({committed.effective_to}); only the latest open-ended period may be closed by a correction."
                    )
        if len(entry.status_periods) > old_len and entry.revision <= old.revision:
            raise ValueError(
                f"Staff mirror entry {ref!r} appends status period {old_len} and must advance revision beyond {old.revision}."
            )
    for key in ("submissions", "decisions"):
        if (before.get(key) or {}) != (after.get(key) or {}):
            raise ValueError(
                f"'{key}' are written only by ApprovalGate tools, not by {mode}; accepted authoring keeps the recorded "
                f"submissions and decisions unchanged."
            )


def governing_period(entry: StaffStatusMirrorEntry, as_of: date) -> Optional[StatusPeriod]:
    """Return the effective-dated period covering the local as-of date, if any."""
    for period in entry.status_periods:
        try:
            start = date.fromisoformat(period.effective_from)
        except ValueError:
            continue
        end: Optional[date] = None
        if period.effective_to is not None:
            try:
                end = date.fromisoformat(period.effective_to)
            except ValueError:
                end = None
        if start <= as_of and (end is None or as_of <= end):
            return period
    return None


def entry_view(entry: StaffStatusMirrorEntry) -> dict:
    """Serialize one staff mirror entry for a public read."""
    return {
        "staff_reference": entry.staff_reference,
        "display_name": entry.display_name,
        "role_eligibility": list(entry.role_eligibility),
        "status_periods": [
            {
                "status": period.status,
                "effective_from": period.effective_from,
                "effective_to": period.effective_to,
            }
            for period in entry.status_periods
        ],
        "revision": entry.revision,
        "mirrored_at": entry.mirrored_at,
    }


def line_view(line: ExceptionLine) -> dict:
    """Serialize one exception line."""
    return {
        "line_index": line.line_index,
        "shift_date": line.shift_date,
        "shift_code": line.shift_code,
        "role_code": line.role_code,
        "site": line.site,
        "staff_reference": line.staff_reference,
        "claimed_status": line.claimed_status,
        "claimed_roles": list(line.claimed_roles),
    }


def decision_view(decision: DecisionRecord) -> dict:
    """Serialize a decision for the scoped standing read."""
    return {
        "decision_id": decision.decision_id,
        "outcome": decision.outcome,
        "decision_reason": decision.decision_reason,
        "decided_at": decision.decided_at,
        "decided_by": decision.decided_by,
        "rationale": decision.rationale,
        "refusal_basis": decision.refusal_basis,
        "approved_overtime_cost_usd": decision.approved_overtime_cost_usd,
        "supersedes_decision_id": decision.supersedes_decision_id,
        "standing": decision.standing,
        "verification_evidence": [evidence.model_dump() for evidence in decision.verification_evidence],
    }


def decision_record_view(decision: DecisionRecord) -> dict:
    """Serialize a freshly recorded decision for the record_decision response."""
    payload = {
        "decision_id": decision.decision_id,
        "submission_id": decision.submission_id,
        "roster_record": decision.roster_record,
        "roster_version": decision.roster_version,
        "decision_reason": decision.decision_reason,
        "outcome": decision.outcome,
        "decided_at": decision.decided_at,
        "decided_by": decision.decided_by,
        "rationale": decision.rationale,
        "refusal_basis": decision.refusal_basis,
        "approved_overtime_cost_usd": decision.approved_overtime_cost_usd,
        "supersedes_decision_id": decision.supersedes_decision_id,
        "standing": decision.standing,
        "verification_evidence": [evidence.model_dump() for evidence in decision.verification_evidence],
    }
    return payload


def decision_history_view(decision: DecisionRecord) -> dict:
    """Serialize one decision, including superseded and demoted records, for the history read."""
    payload = decision_record_view(decision)
    payload["superseded_by_version"] = decision.superseded_by_version
    return payload


class ApprovalGate:
    """Program director's exception-approval desk for Kestrel Ridge Outdoor School."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        try:
            return parse_instant(self.config.current_time, "current_time", "INVALID_CLOCK")
        except GateError:
            return datetime(2026, 10, 5, 16, 0, tzinfo=timezone.utc)

    def _deadline_state(self) -> str:
        return "OPEN" if self._now() < DECISION_DEADLINE_UTC else "CLOSED"

    def _version_number(self, roster_version: str) -> Optional[int]:
        if not isinstance(roster_version, str):
            return None
        match = VERSION_RE.match(roster_version)
        return int(match.group(1)) if match else None

    def _next_submission_id(self) -> Tuple[str, int]:
        taken = {sub.submission_id for sub in self.config.submissions.values()}
        number = self.config.submission_seq
        while True:
            number += 1
            candidate = f"SUB-{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _next_decision_id(self) -> Tuple[str, int]:
        taken = {decision.decision_id for decision in self.config.decisions.values()}
        number = self.config.decision_seq
        while True:
            number += 1
            candidate = f"DEC-{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _find_submission(self, roster_version) -> CandidateSubmission:
        if not isinstance(roster_version, str):
            raise GateError(
                "VERSION_NOT_FOUND",
                "An exact roster version string such as AD-2026-v5 is required.",
                "roster_version",
            )
        for submission in self.config.submissions.values():
            if submission.roster_version == roster_version:
                return submission
        raise GateError(
            "VERSION_NOT_FOUND",
            f"No candidate submission is registered for {roster_version}.",
            "roster_version",
        )

    def _current_decision(self, roster_version: str) -> Optional[DecisionRecord]:
        for decision in self.config.decisions.values():
            if decision.roster_version == roster_version and decision.standing == "CURRENT":
                return decision
        return None

    def _standing_status(self, submission: CandidateSubmission) -> str:
        if submission.status == "WITHDRAWN":
            return "WITHDRAWN"
        if submission.status == "SUPERSEDED_BY_NEWER_VERSION":
            return "SUPERSEDED_BY_NEWER_VERSION"
        current = self._current_decision(submission.roster_version)
        if current is None:
            return "NO_DECISION"
        return current.outcome

    def _evidence_for(self, line: ExceptionLine) -> VerificationEvidence:
        entry = self.config.staff_mirror.get(line.staff_reference)
        if entry is None:
            return VerificationEvidence(
                staff_reference=line.staff_reference,
                as_of_date=line.shift_date,
                reference_found=False,
            )
        period = governing_period(entry, date.fromisoformat(line.shift_date))
        return VerificationEvidence(
            staff_reference=line.staff_reference,
            as_of_date=line.shift_date,
            reference_found=True,
            observed_display_name=entry.display_name,
            observed_status=period.status if period is not None else None,
            observed_roles=list(entry.role_eligibility),
            mirror_revision=entry.revision,
        )

    # ---- tool methods are added below ----
    def _build_line(self, raw: dict, position: int) -> ExceptionLine:
        base = f"exception_lines[{position}]"
        index = raw.get("line_index", position)
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            raise GateError(
                "INVALID_LINE_INDEX",
                f"{base}.line_index must be the non-negative integer line index echoed from RosterGrid; received {index!r}.",
                f"{base}.line_index",
            )
        shift_date = parse_local_date(raw.get("shift_date"), f"{base}.shift_date", "INVALID_SHIFT_DATE")
        if shift_date < SESSION_START or shift_date > SESSION_END:
            raise GateError(
                "SHIFT_DATE_OUT_OF_SESSION",
                f"{base}.shift_date {shift_date.isoformat()} is outside the Autumn Discovery Session "
                f"(2026-10-12..2026-10-23 local).",
                f"{base}.shift_date",
            )
        shift_code = raw.get("shift_code")
        if not isinstance(shift_code, str) or shift_code not in SHIFT_CODES:
            raise GateError(
                "UNKNOWN_SHIFT_CODE",
                f"{base}.shift_code must be one of AM, PM, NIGHT; received {shift_code!r}.",
                f"{base}.shift_code",
            )
        role_code = raw.get("role_code")
        if not isinstance(role_code, str) or role_code not in ROLE_CODES:
            raise GateError(
                "UNKNOWN_ROLE_CODE",
                f"{base}.role_code must be one of LEAD, FIELD, HEALTH, KITCHEN, MAINT; received {role_code!r}.",
                f"{base}.role_code",
            )
        line_site = raw.get("site")
        if line_site != SITE:
            raise GateError(
                "UNKNOWN_SITE",
                f"{base}.site must be {SITE}; received {line_site!r}.",
                f"{base}.site",
            )
        staff_reference = raw.get("staff_reference")
        if not isinstance(staff_reference, str) or not staff_reference.strip():
            name_hint = raw.get("staff_name") or raw.get("display_name") or raw.get("name")
            hint = ""
            if isinstance(name_hint, str) and name_hint.strip():
                hint = (
                    f" A display name such as {name_hint!r} is not a key: JR-104 and JR-207 are both "
                    f"'Jordan Reyes', so only the exact reference identifies the person."
                )
            raise GateError(
                "MISSING_STAFF_REFERENCE",
                f"Exception line {position} requires the exact StaffAtlas staff reference "
                f"(for example SO-311, JR-104 or JR-207).{hint} Nothing was registered.",
                f"{base}.staff_reference",
            )
        if staff_reference not in self.config.staff_mirror and any(
            entry.display_name == staff_reference for entry in self.config.staff_mirror.values()
        ):
            same_name = sorted(
                ref
                for ref, entry in self.config.staff_mirror.items()
                if entry.display_name == staff_reference
            )
            raise GateError(
                "MISSING_STAFF_REFERENCE",
                f"Exception line {position} cites the display name {staff_reference!r} without an exact staff "
                f"reference; {', '.join(same_name)} share that name. Nothing was registered.",
                f"{base}.staff_reference",
            )
        claimed_status = raw.get("claimed_status", None)
        if claimed_status is not None:
            if not isinstance(claimed_status, str) or claimed_status not in STAFF_STATUSES:
                raise GateError(
                    "UNKNOWN_STAFF_STATUS",
                    f"{base}.claimed_status must be ACTIVE, LEAVE, INACTIVE or null; received {claimed_status!r}.",
                    f"{base}.claimed_status",
                )
        claimed_roles_raw = raw.get("claimed_roles", None)
        if claimed_roles_raw is None:
            claimed_roles_raw = []
        if not isinstance(claimed_roles_raw, list):
            raise GateError(
                "INVALID_CLAIMED_ROLES",
                f"{base}.claimed_roles must be an array of role codes; received {claimed_roles_raw!r}.",
                f"{base}.claimed_roles",
            )
        claimed_roles: List[str] = []
        for claimed_role in claimed_roles_raw:
            if not isinstance(claimed_role, str) or claimed_role not in ROLE_CODES:
                raise GateError(
                    "UNKNOWN_ROLE_CODE",
                    f"{base}.claimed_roles contains {claimed_role!r}; accepted role codes are LEAD, FIELD, "
                    f"HEALTH, KITCHEN, MAINT.",
                    f"{base}.claimed_roles",
                )
            claimed_roles.append(claimed_role)
        try:
            return ExceptionLine(
                line_index=index,
                shift_date=shift_date.isoformat(),
                shift_code=shift_code,
                role_code=role_code,
                site=line_site,
                staff_reference=staff_reference,
                claimed_status=claimed_status,
                claimed_roles=claimed_roles,
            )
        except Exception as exc:  # noqa: BLE001 - re-surfaced as a controlled refusal
            raise GateError("INVALID_EXCEPTION_LINE", f"{base} is not a valid exception line: {exc}", base)

    @tool
    def register_candidate_submission(
        self,
        roster_record: str,
        roster_version: str,
        site: str,
        reason_code: ReasonCode,
        exception_lines: List[Dict[str, LineValue]],
        claimed_submitted_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        estimated_overtime_cost_usd: Optional[float] = None,
    ) -> dict:
        """Register one exact RosterGrid candidate roster version and the exception it carries.

        Stores the version string permanently: it can never be registered again, even after
        withdrawal, and registering a higher version of AD-2026 demotes every lower version's
        current decision to SUPERSEDED_BY_NEWER_VERSION. Nothing is verified here, and nothing
        is written when the call is refused.

        Args:
            roster_record: Shared roster identity; must be AD-2026.
            roster_version: Exact RosterGrid version string, AD-2026-v<integer> such as AD-2026-v5;
                every later decision and standing read keys on this exact string.
            site: Site the candidate covers; must be Main Campus.
            reason_code: Exception carried: OVERTIME, CERT_EXPIRY or NAMESAKE_CORRECTION.
            exception_lines: One or more line objects with line_index (int), shift_date
                (YYYY-MM-DD local, 2026-10-12..2026-10-23), shift_code AM|PM|NIGHT, role_code
                LEAD|FIELD|HEALTH|KITCHEN|MAINT, site Main Campus, staff_reference (exact
                StaffAtlas reference; a display name is refused), and optional claimed_status and
                claimed_roles, which are recorded as claims only.
            claimed_submitted_at: Instant RosterGrid claims it submitted this version (ISO-8601);
                refused if later than the gate clock or at/after 2026-10-12T14:00:00Z. Omit when
                not claimed.
            estimated_overtime_cost_usd: Estimated USD overtime cost, >= 0 with at most 2
                decimals; required for OVERTIME and omitted otherwise.

        Returns:
            The stored submission with submission_id (SUB-0001 style), status REGISTERED,
            received_at, echoed exception lines and superseded_versions; pass roster_version to
            record_decision and read_standing.
        """
        try:
            return self._register(
                roster_record,
                roster_version,
                site,
                reason_code,
                exception_lines,
                claimed_submitted_at,
                estimated_overtime_cost_usd,
            )
        except GateError as refusal:
            return refusal.envelope()

    def _register(
        self,
        roster_record,
        roster_version,
        site,
        reason_code,
        exception_lines,
        claimed_submitted_at,
        estimated_overtime_cost_usd,
    ) -> dict:
        if roster_record != ROSTER_RECORD:
            raise GateError(
                "UNKNOWN_ROSTER_RECORD",
                f"Only roster record {ROSTER_RECORD} is served by this gate; received {roster_record!r}.",
                "roster_record",
            )
        if site != SITE:
            raise GateError(
                "UNKNOWN_SITE",
                f"site must be {SITE}; received {site!r}.",
                "site",
            )
        if not isinstance(roster_version, str):
            raise GateError(
                "INVALID_ROSTER_VERSION",
                "roster_version must be an exact string of the form AD-2026-v<integer>.",
                "roster_version",
            )
        match = VERSION_RE.match(roster_version)
        if match is None:
            raise GateError(
                "INVALID_ROSTER_VERSION",
                f"roster_version must match AD-2026-v<integer> such as AD-2026-v5; received {roster_version!r}.",
                "roster_version",
            )
        number = int(match.group(1))
        for existing in self.config.submissions.values():
            if existing.roster_version == roster_version:
                raise GateError(
                    "VERSION_ALREADY_REGISTERED",
                    f"{roster_version} was already registered as {existing.submission_id} in status "
                    f"{existing.status}; version strings are retired permanently, so the corrected roster "
                    f"must arrive as a higher version.",
                    "roster_version",
                )
        for existing in self.config.submissions.values():
            if existing.roster_record != ROSTER_RECORD:
                continue
            existing_number = self._version_number(existing.roster_version)
            if existing_number is not None and existing_number > number:
                raise GateError(
                    "VERSION_OUT_OF_ORDER",
                    f"{existing.roster_version} is already registered for {ROSTER_RECORD}; "
                    f"{roster_version} must be numbered higher than every registered version.",
                    "roster_version",
                )
        if not isinstance(reason_code, str) or reason_code not in REASON_CODES:
            raise GateError(
                "UNKNOWN_REASON_CODE",
                f"reason_code must be one of OVERTIME, CERT_EXPIRY, NAMESAKE_CORRECTION; received {reason_code!r}.",
                "reason_code",
            )
        if not isinstance(exception_lines, list) or not exception_lines:
            raise GateError(
                "MISSING_EXCEPTION_LINES",
                "At least one exception line is required; received no lines.",
                "exception_lines",
            )
        built_lines: List[ExceptionLine] = []
        for position, raw_line in enumerate(exception_lines):
            if not isinstance(raw_line, dict):
                raise GateError(
                    "INVALID_EXCEPTION_LINE",
                    f"exception_lines[{position}] must be an object; received {raw_line!r}.",
                    f"exception_lines[{position}]",
                )
            built_lines.append(self._build_line(raw_line, position))
        estimated_cost: Optional[float] = None
        if estimated_overtime_cost_usd is not None:
            estimated_cost = as_money(estimated_overtime_cost_usd, "estimated_overtime_cost_usd")
            if reason_code != "OVERTIME":
                raise GateError(
                    "INVALID_AMOUNT",
                    "estimated_overtime_cost_usd applies only to an OVERTIME candidate; omit it for "
                    f"{reason_code}.",
                    "estimated_overtime_cost_usd",
                )
        elif reason_code == "OVERTIME":
            raise GateError(
                "MISSING_OVERTIME_COST",
                "estimated_overtime_cost_usd is required when reason_code is OVERTIME.",
                "estimated_overtime_cost_usd",
            )
        claimed_at: Optional[str] = None
        if claimed_submitted_at is not None:
            claimed_instant = parse_instant(
                claimed_submitted_at, "claimed_submitted_at", "INVALID_CLAIMED_TIME"
            )
            if claimed_instant > self._now():
                raise GateError(
                    "INVALID_CLAIMED_TIME",
                    f"claimed_submitted_at {claimed_submitted_at} is later than the gate clock "
                    f"{self.config.current_time}.",
                    "claimed_submitted_at",
                )
            if claimed_instant >= DECISION_DEADLINE_UTC:
                raise GateError(
                    "SUBMISSION_DEADLINE_PASSED",
                    f"claimed_submitted_at {claimed_submitted_at} is at or after the "
                    f"{DECISION_DEADLINE_TEXT} cutoff (07:00 local on 12 October 2026).",
                    "claimed_submitted_at",
                )
            claimed_at = claimed_submitted_at
        submission_id, sequence = self._next_submission_id()
        submission = CandidateSubmission(
            submission_id=submission_id,
            roster_record=ROSTER_RECORD,
            roster_version=roster_version,
            site=SITE,
            reason_code=reason_code,
            exception_lines=built_lines,
            claimed_submitted_at=claimed_at,
            received_at=self.config.current_time,
            estimated_overtime_cost_usd=estimated_cost,
            status="REGISTERED",
        )
        submissions = dict(self.config.submissions)
        decisions = dict(self.config.decisions)
        demoted: List[str] = []
        for key, existing in self.config.submissions.items():
            existing_number = self._version_number(existing.roster_version)
            if existing.roster_record != ROSTER_RECORD or existing_number is None:
                continue
            if existing_number >= number:
                continue
            if existing.status in ("REGISTERED", "DECIDED"):
                submissions[key] = existing.model_copy(
                    update={
                        "status": "SUPERSEDED_BY_NEWER_VERSION",
                        "superseded_by_version": roster_version,
                    }
                )
                if existing.roster_version not in demoted:
                    demoted.append(existing.roster_version)
        for decision_id, decision in self.config.decisions.items():
            if decision.standing != "CURRENT":
                continue
            decision_number = self._version_number(decision.roster_version)
            if decision.roster_record != ROSTER_RECORD or decision_number is None:
                continue
            if decision_number >= number:
                continue
            decisions[decision_id] = decision.model_copy(
                update={
                    "standing": "SUPERSEDED_BY_NEWER_VERSION",
                    "superseded_by_version": roster_version,
                }
            )
            if decision.roster_version not in demoted:
                demoted.append(decision.roster_version)
        submissions[roster_version] = submission
        self.config.submissions = submissions
        self.config.decisions = decisions
        self.config.submission_seq = sequence
        return {
            "submission_id": submission.submission_id,
            "roster_record": submission.roster_record,
            "roster_version": submission.roster_version,
            "site": submission.site,
            "reason_code": submission.reason_code,
            "status": submission.status,
            "received_at": submission.received_at,
            "claimed_submitted_at": submission.claimed_submitted_at,
            "estimated_overtime_cost_usd": submission.estimated_overtime_cost_usd,
            "exception_lines": [line_view(line) for line in submission.exception_lines],
            "superseded_versions": sorted(demoted, key=lambda version: self._version_number(version) or 0),
        }

    @tool
    def check_staff_status(self, staff_reference: str, as_of_date: str) -> dict:
        """Read the effective-dated staff mirror record behind one exact staff reference and local date.

        Resolves namesakes by reference only: a display name such as 'Jordan Reyes' is refused as
        ambiguous because JR-104 and JR-207 share it. No wildcard or name search is offered, and
        the mirror is never changed by a read. For a NIGHT line (23:00-07:00) pass its local start
        date, which is the date the gate evaluates.

        Args:
            staff_reference: Exact StaffAtlas reference, for example JR-104, JR-207 or SO-311;
                display names are not accepted.
            as_of_date: Local America/Los_Angeles date to evaluate, normally the exception line's
                shift_date, in YYYY-MM-DD format.

        Returns:
            found with display_name, role_eligibility, status_periods, the governing_period whose
            effective_from/effective_to cover as_of_date, revision and mirrored_at; an unknown
            reference returns found false with null observations rather than an error.
        """
        try:
            if not isinstance(staff_reference, str) or not staff_reference.strip():
                raise GateError(
                    "MISSING_STAFF_REFERENCE",
                    "An exact StaffAtlas staff reference is required, for example JR-104, JR-207 or SO-311.",
                    "staff_reference",
                )
            as_of = parse_local_date(as_of_date, "as_of_date", "INVALID_AS_OF_DATE")
            entry = self.config.staff_mirror.get(staff_reference)
            if entry is None:
                same_name = sorted(
                    ref
                    for ref, candidate in self.config.staff_mirror.items()
                    if candidate.display_name == staff_reference
                )
                if same_name:
                    raise GateError(
                        "AMBIGUOUS_STAFF_REFERENCE",
                        f"{staff_reference!r} is a display name, not a staff reference; it matches "
                        f"{', '.join(same_name)}. Ask again with one exact reference.",
                        "staff_reference",
                    )
                return {
                    "staff_reference": staff_reference,
                    "found": False,
                    "as_of_date": as_of_date,
                    "display_name": None,
                    "role_eligibility": [],
                    "governing_period": None,
                    "status_periods": [],
                    "revision": None,
                    "mirrored_at": None,
                }
            period = governing_period(entry, as_of)
            view = entry_view(entry)
            return {
                "staff_reference": entry.staff_reference,
                "found": True,
                "as_of_date": as_of_date,
                "display_name": entry.display_name,
                "role_eligibility": view["role_eligibility"],
                "governing_period": (
                    {
                        "status": period.status,
                        "effective_from": period.effective_from,
                        "effective_to": period.effective_to,
                    }
                    if period is not None
                    else None
                ),
                "status_periods": view["status_periods"],
                "revision": entry.revision,
                "mirrored_at": entry.mirrored_at,
            }
        except GateError as refusal:
            return refusal.envelope()

    @tool
    def list_staff_mirror(self, role_eligibility: RoleCode) -> dict:
        """List the exact staff references the gate's mirror says are eligible for one role.

        Use this to discover who could fill a role, for example the HEALTH references available
        for the 16 October NIGHT line. A role code is required, so the directory cannot be dumped
        unscoped, and status is not filtered here: read each reference with check_staff_status for
        its effective-dated status. Pure read.

        Args:
            role_eligibility: Role code to filter on: LEAD, FIELD, HEALTH, KITCHEN or MAINT.

        Returns:
            entries ordered by staff_reference, each with display_name, role_eligibility,
            status_periods, revision and mirrored_at, plus total; an empty array means no
            reference holds that role.
        """
        try:
            if not isinstance(role_eligibility, str) or role_eligibility not in ROLE_CODES:
                raise GateError(
                    "UNKNOWN_ROLE_CODE",
                    "role_eligibility must be one of LEAD, FIELD, HEALTH, KITCHEN, MAINT.",
                    "role_eligibility",
                )
            entries = [
                entry_view(self.config.staff_mirror[reference])
                for reference in sorted(self.config.staff_mirror)
                if role_eligibility in self.config.staff_mirror[reference].role_eligibility
            ]
            return {
                "role_eligibility": role_eligibility,
                "entries": entries,
                "total": len(entries),
            }
        except GateError as refusal:
            return refusal.envelope()

    @tool
    def list_submissions(self, roster_record: str, standing_status: Optional[StandingViewStatus] = None) -> dict:
        """List the candidate versions this gate has registered for one roster record.

        Scoped by roster record, so there is no global dump. Rows are ordered by version number
        and include retired and withdrawn versions. Use it to locate a case before re-registering
        or before reading its standing; pair it with read_standing for the full record and
        verification evidence. Pure read.

        Args:
            roster_record: Roster identity to list; must be AD-2026.
            standing_status: Optional filter: NO_DECISION, APPROVED, REFUSED, WITHDRAWN or
                SUPERSEDED_BY_NEWER_VERSION. Omit to list every registered version.

        Returns:
            submissions ordered by version number, each with roster_version, submission_id,
            reason_code, status, standing_status, registered_at, decision_id, outcome and
            superseded_by_version, plus total.
        """
        try:
            if roster_record != ROSTER_RECORD:
                raise GateError(
                    "UNKNOWN_ROSTER_RECORD",
                    f"Only roster record {ROSTER_RECORD} is served by this gate; received {roster_record!r}.",
                    "roster_record",
                )
            if standing_status is not None and standing_status not in STANDING_STATUSES:
                raise GateError(
                    "INVALID_STANDING_STATUS",
                    "standing_status must be one of NO_DECISION, APPROVED, REFUSED, WITHDRAWN, "
                    "SUPERSEDED_BY_NEWER_VERSION, or omitted.",
                    "standing_status",
                )
            ordered = sorted(
                self.config.submissions.values(),
                key=lambda submission: self._version_number(submission.roster_version) or 0,
            )
            rows = []
            for submission in ordered:
                current = self._current_decision(submission.roster_version)
                status = self._standing_status(submission)
                if standing_status is not None and status != standing_status:
                    continue
                rows.append(
                    {
                        "roster_version": submission.roster_version,
                        "submission_id": submission.submission_id,
                        "reason_code": submission.reason_code,
                        "status": submission.status,
                        "standing_status": status,
                        "registered_at": submission.received_at,
                        "decision_id": current.decision_id if current is not None else None,
                        "outcome": current.outcome if current is not None else None,
                        "superseded_by_version": submission.superseded_by_version,
                    }
                )
            return {
                "roster_record": ROSTER_RECORD,
                "submissions": rows,
                "total": len(rows),
            }
        except GateError as refusal:
            return refusal.envelope()

    def _evidence_stale(self, decision: Optional[DecisionRecord]) -> bool:
        if decision is None:
            return False
        for evidence in decision.verification_evidence:
            entry = self.config.staff_mirror.get(evidence.staff_reference)
            current_revision = entry.revision if entry is not None else None
            captured_revision = evidence.mirror_revision
            if current_revision is None and captured_revision is None:
                continue
            if current_revision is None or captured_revision is None:
                return True
            if current_revision > captured_revision:
                return True
        return False

    @tool
    def record_decision(
        self,
        roster_version: str,
        decision_reason: ReasonCode,
        outcome: Literal["APPROVED", "REFUSED"],
        rationale: Optional[str] = None,
        refusal_basis: Optional[RefusalBasis] = None,
        supersedes_decision_id: Optional[str] = None,
    ) -> dict:
        """Record the program director's named approval or refusal on one exact registered version.

        APPROVED re-verifies inside this call against the gate's own effective-dated staff mirror,
        each line on its own local shift date (NIGHT on its start date); caller claims are never
        evidence, and any blocked check rejects the whole call without writing. REFUSED is the
        completed negative outcome: it is stored and returned as a decision record with its basis
        and the gate's verified evidence, and it remains recordable after the cutoff.

        Args:
            roster_version: Exact registered version string the decision names, for example
                AD-2026-v5.
            decision_reason: OVERTIME, CERT_EXPIRY or NAMESAKE_CORRECTION; must equal the
                registered submission's reason_code.
            outcome: APPROVED, or REFUSED to record the completed negative outcome.
            rationale: Free-text justification; required when outcome is REFUSED and stored as
                null on approval.
            refusal_basis: Required when outcome is REFUSED: STATUS_NOT_ACTIVE, ROLE_INELIGIBLE,
                UNKNOWN_REFERENCE, CLAIM_CONFLICT, SUPERSEDED_VERSION, DEADLINE_PASSED,
                DECISION_EXISTS or OPERATOR_JUDGMENT. Omit on approval.
            supersedes_decision_id: decision_id of the CURRENT decision on this same version that
                this record replaces, as returned by read_standing; required only when a current
                decision already exists.

        Returns:
            The stored decision with decision_id (DEC-0001 style), outcome, standing CURRENT,
            verification_evidence, approved_overtime_cost_usd on an approved OVERTIME, plus
            submission_status and publishable for the roster_version.
        """
        try:
            return self._record_decision(
                roster_version,
                decision_reason,
                outcome,
                rationale,
                refusal_basis,
                supersedes_decision_id,
            )
        except GateError as refusal:
            return refusal.envelope()

    def _record_decision(
        self,
        roster_version,
        decision_reason,
        outcome,
        rationale,
        refusal_basis,
        supersedes_decision_id,
    ) -> dict:
        submission = self._find_submission(roster_version)
        if submission.status == "WITHDRAWN":
            raise GateError(
                "VERSION_WITHDRAWN",
                f"{submission.roster_version} was withdrawn ({submission.withdrawal_reason or 'no reason recorded'}); "
                f"a withdrawn registration carries no decision. The corrected roster must arrive as a higher version.",
                "roster_version",
            )
        if not isinstance(decision_reason, str) or decision_reason not in REASON_CODES:
            raise GateError(
                "UNKNOWN_REASON_CODE",
                f"decision_reason must be one of OVERTIME, CERT_EXPIRY, NAMESAKE_CORRECTION; received {decision_reason!r}.",
                "decision_reason",
            )
        if decision_reason != submission.reason_code:
            raise GateError(
                "REASON_MISMATCH",
                f"{submission.roster_version} is registered with reason_code {submission.reason_code}; "
                f"decision_reason {decision_reason} does not match it.",
                "decision_reason",
            )
        if outcome not in ("APPROVED", "REFUSED"):
            raise GateError(
                "UNKNOWN_OUTCOME",
                f"outcome must be APPROVED or REFUSED; received {outcome!r}.",
                "outcome",
            )
        current = self._current_decision(submission.roster_version)
        if current is not None:
            if supersedes_decision_id is None:
                raise GateError(
                    "DECISION_EXISTS",
                    f"{submission.roster_version} already carries CURRENT decision {current.decision_id} "
                    f"({current.outcome}); correct it with a superseding decision by naming that decision_id.",
                    "supersedes_decision_id",
                )
            if (
                supersedes_decision_id != current.decision_id
                or current.roster_version != submission.roster_version
                or current.decision_reason != decision_reason
            ):
                raise GateError(
                    "INVALID_SUPERSEDE_TARGET",
                    f"supersedes_decision_id must name the CURRENT decision {current.decision_id} on "
                    f"{submission.roster_version} for reason {submission.reason_code}; received "
                    f"{supersedes_decision_id!r}.",
                    "supersedes_decision_id",
                )
        elif supersedes_decision_id is not None:
            raise GateError(
                "INVALID_SUPERSEDE_TARGET",
                f"{submission.roster_version} has no CURRENT decision to supersede; omit supersedes_decision_id.",
                "supersedes_decision_id",
            )
        evidence = [self._evidence_for(line) for line in submission.exception_lines]
        approved_cost: Optional[float] = None
        stored_rationale: Optional[str] = None
        stored_basis: Optional[str] = None
        if outcome == "REFUSED":
            if refusal_basis is None or (isinstance(refusal_basis, str) and not refusal_basis.strip()):
                raise GateError(
                    "REFUSAL_BASIS_REQUIRED",
                    "refusal_basis is required when outcome is REFUSED; accepted values are "
                    f"{', '.join(REFUSAL_BASES)}.",
                    "refusal_basis",
                )
            if not isinstance(refusal_basis, str) or refusal_basis not in REFUSAL_BASES:
                raise GateError(
                    "INVALID_REFUSAL_BASIS",
                    f"refusal_basis must be one of {', '.join(REFUSAL_BASES)}; received {refusal_basis!r}.",
                    "refusal_basis",
                )
            if not isinstance(rationale, str) or not rationale.strip():
                raise GateError(
                    "RATIONALE_REQUIRED",
                    "rationale is required when outcome is REFUSED.",
                    "rationale",
                )
            stored_rationale = rationale
            stored_basis = refusal_basis
        else:
            if refusal_basis is not None:
                raise GateError(
                    "INVALID_REFUSAL_BASIS",
                    "refusal_basis must be omitted when outcome is APPROVED.",
                    "refusal_basis",
                )
            if self._now() >= DECISION_DEADLINE_UTC:
                raise GateError(
                    "DEADLINE_PASSED",
                    f"The approval cutoff {DECISION_DEADLINE_TEXT} (07:00 local on 12 October 2026) has "
                    f"passed at {self.config.current_time}; the APPROVED decision for "
                    f"{submission.roster_version} was not recorded. Record outcome REFUSED with basis "
                    f"DEADLINE_PASSED instead.",
                    "roster_version",
                )
            if submission.status == "SUPERSEDED_BY_NEWER_VERSION":
                raise GateError(
                    "SUPERSEDED_VERSION",
                    f"{submission.roster_version} was demoted by the later registration "
                    f"{submission.superseded_by_version}; it can never be approved, so the APPROVED decision "
                    f"was not recorded.",
                    "roster_version",
                )
            own_number = self._version_number(submission.roster_version) or 0
            higher = sorted(
                (
                    other.roster_version
                    for other in self.config.submissions.values()
                    if other.roster_record == ROSTER_RECORD
                    and (self._version_number(other.roster_version) or 0) > own_number
                ),
                key=lambda version: self._version_number(version) or 0,
            )
            if higher:
                raise GateError(
                    "SUPERSEDED_VERSION",
                    f"{submission.roster_version} is superseded by the registered version {higher[0]}; "
                    f"a superseded version can never be approved.",
                    "roster_version",
                )
            for index, line in enumerate(submission.exception_lines):
                observed = evidence[index]
                field = f"exception_lines[{index}].staff_reference"
                if not observed.reference_found:
                    raise GateError(
                        "UNKNOWN_REFERENCE",
                        f"{line.staff_reference} is not a staff reference in this gate's mirror, so the "
                        f"APPROVED decision for {submission.roster_version} was not recorded; record outcome "
                        f"REFUSED with basis UNKNOWN_REFERENCE instead.",
                        field,
                    )
                if observed.observed_status != "ACTIVE":
                    raise GateError(
                        "STATUS_NOT_ACTIVE",
                        f"{line.staff_reference} ({observed.observed_display_name}) is "
                        f"{observed.observed_status or 'without any governing status'} on {line.shift_date}, "
                        f"so the APPROVED decision for {submission.roster_version} was not recorded; record "
                        f"outcome REFUSED with basis STATUS_NOT_ACTIVE instead.",
                        field,
                    )
                if line.role_code not in observed.observed_roles:
                    raise GateError(
                        "ROLE_INELIGIBLE",
                        f"{line.staff_reference} ({observed.observed_display_name}) holds "
                        f"{', '.join(observed.observed_roles) or 'no roles'} and is not eligible for "
                        f"{line.role_code} on {line.shift_date}, so the APPROVED decision for "
                        f"{submission.roster_version} was not recorded; record outcome REFUSED with basis "
                        f"ROLE_INELIGIBLE instead.",
                        field,
                    )
                if line.claimed_status is not None and line.claimed_status != observed.observed_status:
                    raise GateError(
                        "CLAIM_CONFLICT",
                        f"The candidate claims {line.staff_reference} is {line.claimed_status} on "
                        f"{line.shift_date}, but the gate's mirror shows {observed.observed_status or 'no governing status'}; "
                        f"a claim cannot override the mirror, so the APPROVED decision for "
                        f"{submission.roster_version} was not recorded.",
                        f"exception_lines[{index}].claimed_status",
                    )
                conflicting = [
                    role for role in line.claimed_roles if role not in observed.observed_roles
                ]
                if conflicting:
                    raise GateError(
                        "CLAIM_CONFLICT",
                        f"The candidate claims roles {', '.join(conflicting)} for {line.staff_reference}, but "
                        f"the gate's mirror shows {', '.join(observed.observed_roles) or 'no roles'}; a claim "
                        f"cannot override the mirror, so the APPROVED decision for {submission.roster_version} "
                        f"was not recorded.",
                        f"exception_lines[{index}].claimed_roles",
                    )
            if submission.reason_code == "OVERTIME":
                approved_cost = submission.estimated_overtime_cost_usd
        decision_id, sequence = self._next_decision_id()
        decision = DecisionRecord(
            decision_id=decision_id,
            submission_id=submission.submission_id,
            roster_record=submission.roster_record,
            roster_version=submission.roster_version,
            decision_reason=decision_reason,
            outcome=outcome,
            decided_at=self.config.current_time,
            decided_by="Program Director",
            rationale=stored_rationale,
            refusal_basis=stored_basis,
            verification_evidence=evidence,
            approved_overtime_cost_usd=approved_cost,
            supersedes_decision_id=supersedes_decision_id,
            standing="CURRENT",
        )
        decisions = dict(self.config.decisions)
        if current is not None:
            decisions[current.decision_id] = current.model_copy(update={"standing": "SUPERSEDED"})
        decisions[decision_id] = decision
        submissions = dict(self.config.submissions)
        updated_submission = submission
        if submission.status == "REGISTERED":
            updated_submission = submission.model_copy(update={"status": "DECIDED"})
            submissions[submission.roster_version] = updated_submission
        self.config.decisions = decisions
        self.config.submissions = submissions
        self.config.decision_seq = sequence
        payload = decision_record_view(decision)
        payload["submission_status"] = updated_submission.status
        payload["publishable"] = (
            decision.outcome == "APPROVED"
            and decision.standing == "CURRENT"
            and not self._evidence_stale(decision)
            and updated_submission.status != "SUPERSEDED_BY_NEWER_VERSION"
        )
        return payload

    @tool
    def read_standing(self, roster_version: str) -> dict:
        """Read the standing of one exact registered roster version.

        Scoped to one version; there is no unscoped listing. RosterGrid mirrors this read before
        publishing: publishable is true only while the standing is APPROVED, the decision is
        CURRENT and its captured evidence is not stale against a later staff mirror correction.
        A new correction makes evidence_stale true and publishable false until a superseding
        decision is recorded on the same version. Pure read.

        Args:
            roster_version: Exact version string to read, for example AD-2026-v5, as returned by
                register_candidate_submission.

        Returns:
            The submission summary and exception lines, standing_status, publishable,
            evidence_stale, superseded_by_version, deadline_state and the current decision with
            its verification_evidence (null when none). Superseded decisions on the same version
            stay readable through list_decision_history.
        """
        try:
            submission = self._find_submission(roster_version)
            current = self._current_decision(submission.roster_version)
            standing_status = self._standing_status(submission)
            stale = self._evidence_stale(current)
            publishable = (
                standing_status == "APPROVED"
                and current is not None
                and current.standing == "CURRENT"
                and not stale
            )
            return {
                "roster_record": submission.roster_record,
                "roster_version": submission.roster_version,
                "site": submission.site,
                "submission_id": submission.submission_id,
                "submission_status": submission.status,
                "standing_status": standing_status,
                "publishable": publishable,
                "evidence_stale": stale,
                "superseded_by_version": submission.superseded_by_version,
                "deadline_state": self._deadline_state(),
                "decision_deadline_utc": DECISION_DEADLINE_TEXT,
                "received_at": submission.received_at,
                "claimed_submitted_at": submission.claimed_submitted_at,
                "reason_code": submission.reason_code,
                "estimated_overtime_cost_usd": submission.estimated_overtime_cost_usd,
                "withdrawal_reason": submission.withdrawal_reason,
                "exception_lines": [line_view(line) for line in submission.exception_lines],
                "decision": decision_view(current) if current is not None else None,
            }
        except GateError as refusal:
            return refusal.envelope()

    @tool
    def list_decision_history(self, roster_version: str) -> dict:
        """List every decision recorded on one exact registered roster version, newest first.

        Scoped to one exact version string, so there is no global decision dump. Superseded
        decisions and decisions demoted by a higher registration stay readable here with their
        captured verification_evidence, rationale and refusal_basis, so a later decision never
        erases the audit trail. Exactly one decision per version is CURRENT; only a CURRENT
        APPROVED decision with fresh evidence makes that version publishable, as reported by
        read_standing. Pure read.

        Args:
            roster_version: Exact registered version string whose decisions to list, for example
                AD-2026-v5, as returned by register_candidate_submission.

        Returns:
            The submission summary with standing_status, plus decisions ordered newest first,
            each with decision_id, outcome, decision_reason, decided_at, decided_by, rationale,
            refusal_basis, approved_overtime_cost_usd, supersedes_decision_id, standing,
            superseded_by_version and verification_evidence, plus total.
        """
        try:
            submission = self._find_submission(roster_version)

            def order(decision: DecisionRecord) -> int:
                match = re.match(r"^DEC-(\d+)$", decision.decision_id)
                return int(match.group(1)) if match else 0

            history = sorted(
                (
                    decision
                    for decision in self.config.decisions.values()
                    if decision.roster_version == submission.roster_version
                ),
                key=order,
                reverse=True,
            )
            return {
                "roster_record": submission.roster_record,
                "roster_version": submission.roster_version,
                "submission_id": submission.submission_id,
                "submission_status": submission.status,
                "standing_status": self._standing_status(submission),
                "total": len(history),
                "decisions": [decision_history_view(decision) for decision in history],
            }
        except GateError as refusal:
            return refusal.envelope()

    @tool
    def withdraw_submission(self, roster_version: str, reason: str) -> dict:
        """Withdraw a registration made on wrong inputs before anyone relies on it.

        Allowed only while the version carries no decision and no higher version has demoted it.
        The registration and its lines stay readable for audit, the version string stays retired
        so it can never be registered again, and the corrected roster must arrive from RosterGrid
        as a strictly higher version. Nothing else about the mirror or other versions changes.

        Args:
            roster_version: Exact version string of the registration to withdraw, for example
                AD-2026-v5.
            reason: Why the registration is being retired, for example a wrong namesake or an
                incorrect shift date; stored and shown on later standing reads.

        Returns:
            The withdrawn summary with status WITHDRAWN, withdrawal_reason, withdrawn_at,
            version_retired and standing_status WITHDRAWN.
        """
        try:
            submission = self._find_submission(roster_version)
            if submission.status == "WITHDRAWN":
                raise GateError(
                    "VERSION_WITHDRAWN",
                    f"{submission.roster_version} was already withdrawn at {submission.withdrawn_at} "
                    f"({submission.withdrawal_reason or 'no reason recorded'}).",
                    "roster_version",
                )
            if self._current_decision(submission.roster_version) is not None or submission.status == "DECIDED":
                current = self._current_decision(submission.roster_version)
                decision_id = current.decision_id if current is not None else "an existing decision"
                raise GateError(
                    "DECISION_ALREADY_MADE",
                    f"{submission.roster_version} already carries decision {decision_id}; correct it with a "
                    f"superseding decision instead of withdrawing.",
                    "roster_version",
                )
            if submission.status == "SUPERSEDED_BY_NEWER_VERSION":
                raise GateError(
                    "VERSION_SUPERSEDED",
                    f"{submission.roster_version} was demoted by the later registration "
                    f"{submission.superseded_by_version}; only a REGISTERED version can be withdrawn.",
                    "roster_version",
                )
            if not isinstance(reason, str) or not reason.strip():
                raise GateError(
                    "RATIONALE_REQUIRED",
                    "reason is required to withdraw a registration; state what was wrong with it.",
                    "reason",
                )
            withdrawn = submission.model_copy(
                update={
                    "status": "WITHDRAWN",
                    "withdrawal_reason": reason,
                    "withdrawn_at": self.config.current_time,
                }
            )
            submissions = dict(self.config.submissions)
            submissions[submission.roster_version] = withdrawn
            self.config.submissions = submissions
            return {
                "submission_id": withdrawn.submission_id,
                "roster_record": withdrawn.roster_record,
                "roster_version": withdrawn.roster_version,
                "status": withdrawn.status,
                "withdrawal_reason": withdrawn.withdrawal_reason,
                "withdrawn_at": withdrawn.withdrawn_at,
                "version_retired": True,
                "standing_status": "WITHDRAWN",
            }
        except GateError as refusal:
            return refusal.envelope()

    @tool
    def apply_staff_mirror_correction(
        self,
        staff_reference: str,
        revision: int,
        status: StaffStatus,
        effective_from: str,
        effective_to: Optional[str] = None,
    ) -> dict:
        """Store a StaffAtlas late correction for one exact staff reference in the gate's mirror.

        This records an upstream StaffAtlas fact; it never edits a roster or a decision. The new
        status period starts on effective_from and any open-ended period is closed the day before,
        so a future-dated correction changes nothing on an earlier as-of date. Decisions already
        recorded stay intact but become evidence_stale and unpublishable until a superseding
        decision re-verifies against the corrected mirror.

        Args:
            staff_reference: Exact reference the correction belongs to, for example JR-207; a
                display name is never accepted.
            revision: StaffAtlas revision this correction carries; must be exactly one greater
                than the revision currently stored for the reference.
            status: Status becoming effective on effective_from: ACTIVE, LEAVE or INACTIVE.
            effective_from: First local America/Los_Angeles date the new status applies, in
                YYYY-MM-DD format; may be a future date such as 2026-10-14.
            effective_to: Last local date the new status applies, inclusive, in YYYY-MM-DD
                format; omit or pass null for open-ended.

        Returns:
            The updated mirror entry with status_periods, advanced revision and mirrored_at; read
            affected versions with read_standing afterwards to see evidence_stale.
        """
        try:
            if not isinstance(staff_reference, str) or not staff_reference.strip():
                raise GateError(
                    "MISSING_STAFF_REFERENCE",
                    "An exact StaffAtlas staff reference is required, for example JR-104, JR-207 or SO-311.",
                    "staff_reference",
                )
            entry = self.config.staff_mirror.get(staff_reference)
            if entry is None:
                same_name = sorted(
                    ref
                    for ref, candidate in self.config.staff_mirror.items()
                    if candidate.display_name == staff_reference
                )
                hint = (
                    f" {staff_reference!r} is a display name matching {', '.join(same_name)}; use the exact reference."
                    if same_name
                    else ""
                )
                raise GateError(
                    "STAFF_REFERENCE_NOT_FOUND",
                    f"{staff_reference!r} is not a staff reference in this gate's mirror.{hint}",
                    "staff_reference",
                )
            if isinstance(revision, bool) or not isinstance(revision, int):
                raise GateError(
                    "STALE_REVISION",
                    f"revision must be the integer StaffAtlas revision after this correction; "
                    f"{staff_reference} is stored at revision {entry.revision}.",
                    "revision",
                )
            if revision != entry.revision + 1:
                raise GateError(
                    "STALE_REVISION",
                    f"{staff_reference} is stored at revision {entry.revision}; the submitted correction "
                    f"carries revision {revision} and was not applied.",
                    "revision",
                )
            if not isinstance(status, str) or status not in STAFF_STATUSES:
                raise GateError(
                    "UNKNOWN_STAFF_STATUS",
                    f"status must be ACTIVE, LEAVE or INACTIVE; received {status!r}.",
                    "status",
                )
            start = parse_local_date(effective_from, "effective_from", "INVALID_EFFECTIVE_PERIOD")
            end: Optional[date] = None
            if effective_to is not None:
                end = parse_local_date(effective_to, "effective_to", "INVALID_EFFECTIVE_PERIOD")
                if end < start:
                    raise GateError(
                        "INVALID_EFFECTIVE_PERIOD",
                        f"effective_to {end.isoformat()} precedes effective_from {start.isoformat()}.",
                        "effective_to",
                    )
            latest_start = date.fromisoformat(entry.status_periods[-1].effective_from)
            if start <= latest_start:
                raise GateError(
                    "INVALID_EFFECTIVE_PERIOD",
                    f"effective_from {start.isoformat()} must be later than the latest stored period start "
                    f"{latest_start.isoformat()} for {staff_reference}; accepted values are local dates after "
                    f"{latest_start.isoformat()}.",
                    "effective_from",
                )
            periods = [period.model_copy() for period in entry.status_periods]
            last_period = periods[-1]
            if last_period.effective_to is None:
                periods[-1] = last_period.model_copy(
                    update={"effective_to": (start - timedelta(days=1)).isoformat()}
                )
            periods.append(
                StatusPeriod(
                    status=status,
                    effective_from=start.isoformat(),
                    effective_to=end.isoformat() if end is not None else None,
                )
            )
            updated = StaffStatusMirrorEntry(
                staff_reference=entry.staff_reference,
                display_name=entry.display_name,
                role_eligibility=list(entry.role_eligibility),
                status_periods=periods,
                revision=revision,
                mirrored_at=self.config.current_time,
            )
            mirror = dict(self.config.staff_mirror)
            mirror[staff_reference] = updated
            self.config.staff_mirror = mirror
            return entry_view(updated)
        except GateError as refusal:
            return refusal.envelope()

    # __TOOLS__


DATABASE_SCHEMA = [
    StatusPeriod,
    StaffStatusMirrorEntry,
    ExceptionLine,
    VerificationEvidence,
    CandidateSubmission,
    DecisionRecord,
    MainModel,
]


TOOL_CLASS = ApprovalGate
