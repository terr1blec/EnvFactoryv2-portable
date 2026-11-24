"""Great Plains Advantage (GPA-2026) utilization-review console.

Payer-side member of the Black Hills DME Network (BHDME-2026): imports Prairie DME
Supply prior-authorization requests verbatim, records utilization review work and
exports versioned APPROVED / PARTIAL / DENIED auth decisions back to the supplier.
All state lives in one Pydantic v2 model; every mutation is validated before install.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


NETWORK_ID = "BHDME-2026"
PAYER_ID = "GPA-2026"
SUPPLIER_ID = "PRA-DME-01"
PLAN_CODE = "GPA-PPO-2026"
SEASON_START = "2026-09-01"
SEASON_END = "2027-03-31"
INITIAL_TIME = "2026-09-14T14:00:00+00:00"

REVIEW_ID_PREFIX = "REV-2026-"
DECISION_ID_PREFIX = "AUTHD-2026-"

ACTIVE_REVIEW_STATUSES = ("OPEN", "PENDING_INTERNAL_EVIDENCE", "READY_TO_DECIDE")
TERMINAL_REVIEW_STATUSES = ("DECIDED", "SUPERSEDED", "CLOSED")

# Sentinel used only to distinguish "argument omitted" from an explicit JSON null.
_OMITTED = "__omitted__"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$"
)


# --------------------------------------------------------------------------------------
# Refusals and primitive parsing helpers
# --------------------------------------------------------------------------------------
class _Refusal(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: str):
        self.payload = {"error": {"code": code, "message": message, "field": field}}
        super().__init__(message)


def _refuse(code: str, message: str, field: str):
    raise _Refusal(code, message, field)


def _as_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        _refuse(
            "invalid_argument",
            "{f} must be a string; received {v!r} ({t}).".format(
                f=field, v=value, t=type(value).__name__
            ),
            field,
        )
    if not allow_empty and not value.strip():
        _refuse(
            "invalid_argument",
            "{f} must be a non-empty string; received {v!r}.".format(f=field, v=value),
            field,
        )
    return value


def _as_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse(
            "invalid_argument",
            "{f} must be an integer; received {v!r} ({t}).".format(
                f=field, v=value, t=type(value).__name__
            ),
            field,
        )
    return value


def _as_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        _refuse(
            "invalid_argument",
            "{f} must be an ISO 8601 calendar date (YYYY-MM-DD); received {v!r}.".format(
                f=field, v=value
            ),
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        _refuse(
            "invalid_argument",
            "{f} is not a real calendar date: {v!r}.".format(f=field, v=value),
            field,
        )


def _as_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str) or not _TS_RE.fullmatch(value):
        _refuse(
            "invalid_argument",
            "{f} must be an ISO 8601 UTC timestamp such as 2026-09-15T15:05:00Z; "
            "received {v!r}.".format(f=field, v=value),
            field,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _refuse(
            "invalid_argument",
            "{f} is not a valid timestamp: {v!r}.".format(f=field, v=value),
            field,
        )
    return parsed.astimezone(timezone.utc)


def _to_utc_string(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return date(year, month, first_sunday + 7 * (n - 1))


def _denver_offset(moment_utc: datetime) -> timedelta:
    """US Mountain Time offset: MDT (UTC-6) from the 2nd Sunday of March to the 1st of November."""
    year = moment_utc.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 9, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 8, 0, tzinfo=timezone.utc)
    if dst_start <= moment_utc < dst_end:
        return timedelta(hours=-6)
    return timedelta(hours=-7)


def _denver_date(moment_utc: datetime) -> date:
    return (moment_utc + _denver_offset(moment_utc)).date()


# --------------------------------------------------------------------------------------
# Pydantic v2 state models
# --------------------------------------------------------------------------------------
class Plan(BaseModel):
    payer_id: str = Field(default=PAYER_ID, description="Fixed payer identifier GPA-2026.")
    network_id: str = Field(default=NETWORK_ID, description="Fixed network identifier BHDME-2026.")
    plan_code: str = Field(default=PLAN_CODE, description="Plan product code used by PlanMember.")
    plan_name: str = Field(
        default="Great Plains Advantage Commercial PPO",
        description="Commercial plan product name shown to the reviewer.",
    )
    review_sla_days: int = Field(
        default=7,
        ge=0,
        description="Standard review SLA in calendar days used to derive AuthReview.sla_due_date.",
    )
    season_start_date: str = Field(
        default=SEASON_START, description="First in-season calendar date in America/Denver."
    )
    season_end_date: str = Field(
        default=SEASON_END, description="Last in-season calendar date in America/Denver."
    )


class EquipmentBenefit(BaseModel):
    equipment_code: Literal["E0470", "E0601", "E1390", "E0302"] = Field(
        description="HCPCS equipment code of the configured benefit."
    )
    equipment_description: str = Field(description="Plan label for the equipment code.")
    covered: bool = Field(description="Whether the plan covers this equipment code.")
    quantity_limit_per_period: int = Field(
        ge=1, description="Maximum approved quantity in whole units per authorization period."
    )
    max_authorization_days: int = Field(
        ge=0,
        description="Maximum approved_end_date minus approved_start_date in calendar days.",
    )


class DecisionReasonCode(BaseModel):
    reason_code: str = Field(description="Primary reason code carried by a decision version.")
    label: str = Field(description="Human-readable label shown to the reviewer.")
    applies_to: List[Literal["APPROVED", "PARTIAL", "DENIED"]] = Field(
        default_factory=list,
        description="Decision values this reason code may accompany.",
    )
    description: str = Field(description="Short explanation of when the code is used.")


class PlanMember(BaseModel):
    member_id: str = Field(description="Plan-local member identifier.")
    patient_reference: str = Field(description="Network patient reference matched exactly once.")
    member_name: str = Field(description="Pseudonymous member display name.")
    plan_code: str = Field(default=PLAN_CODE, description="Plan product code for the member.")
    coverage_effective_date: str = Field(description="First covered calendar date (America/Denver).")
    coverage_termination_date: Optional[str] = Field(
        default=None,
        description="Last covered calendar date (America/Denver), or null when coverage has no end.",
    )
    eligibility_status: Literal["ACTIVE", "INACTIVE"] = Field(
        default="ACTIVE", description="ACTIVE or INACTIVE; INACTIVE blocks approval."
    )


class ReceivedPriorAuthRequest(BaseModel):
    network_id: str = Field(default=NETWORK_ID, description="Wire value BHDME-2026.")
    auth_request_id: str = Field(description="Supplier-assigned auth request business identifier.")
    auth_request_version: int = Field(ge=1, description="Integer request version starting at 1.")
    auth_request_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        description="SUBMITTED or WITHDRAWN as received."
    )
    order_id: str = Field(description="Hospital DME order identifier cited by the request.")
    order_version: int = Field(ge=1, description="Hospital order version cited by the request.")
    supplier_id: str = Field(description="Fixed supplier identifier PRA-DME-01.")
    payer_id: str = Field(description="Fixed payer identifier GPA-2026.")
    patient_reference: str = Field(description="Network patient reference supplied by the supplier.")
    equipment_code: str = Field(description="Requested HCPCS equipment code.")
    quantity: int = Field(ge=1, description="Requested quantity in whole units.")
    requested_start_date: str = Field(description="Requested authorization start date (America/Denver).")
    requested_end_date: str = Field(description="Requested authorization end date (America/Denver).")
    medical_necessity_summary: str = Field(description="Free-text clinical summary as supplied.")
    ordering_physician_npi: str = Field(description="Ordering physician NPI as supplied.")
    submitted_at: str = Field(description="UTC ISO 8601 timestamp supplied by the supplier.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior request version superseded; null only for version 1."
    )
    received_at: str = Field(description="Local UTC receipt timestamp outside the wire.")
    is_current: bool = Field(
        default=True, description="True only for the highest held version of this auth_request_id."
    )


class AuthReview(BaseModel):
    review_id: str = Field(description="Local review identifier.")
    auth_request_id: str = Field(description="Received request identifier under review.")
    auth_request_version: int = Field(ge=1, description="Exact received request version under review.")
    status: Literal[
        "OPEN", "PENDING_INTERNAL_EVIDENCE", "READY_TO_DECIDE", "DECIDED", "SUPERSEDED", "CLOSED"
    ] = Field(default="OPEN", description="Local review work status.")
    findings: str = Field(default="", description="Reviewer findings; non-empty before ready/export.")
    candidate_reason_code: Optional[str] = Field(
        default=None, description="Selected DecisionReasonCode or null."
    )
    sla_due_date: str = Field(
        description="America/Denver calendar date: local date of submitted_at plus review SLA days."
    )
    created_at: str = Field(description="UTC timestamp when the review was opened.")


class AuthDecision(BaseModel):
    network_id: str = Field(default=NETWORK_ID, description="Wire value BHDME-2026.")
    auth_decision_id: str = Field(description="Decision business identifier, reused across versions.")
    auth_decision_version: int = Field(ge=1, description="Integer decision version starting at 1.")
    auth_decision_status: Literal["FINAL", "AMENDED", "WITHDRAWN"] = Field(
        description="FINAL for version 1; AMENDED or WITHDRAWN for later versions."
    )
    auth_request_id: str = Field(description="Exact request identifier authorized by this version.")
    auth_request_version: int = Field(ge=1, description="Exact request version authorized.")
    order_id: str = Field(description="Order identifier copied from the cited request version.")
    order_version: int = Field(ge=1, description="Order version copied from the cited request version.")
    payer_id: str = Field(description="Fixed payer identifier GPA-2026.")
    patient_reference: str = Field(description="Patient reference copied from the cited request version.")
    decision: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(
        description="APPROVED, PARTIAL or DENIED; preserved on WITHDRAWN versions."
    )
    approved_quantity: Optional[int] = Field(
        default=None, description="Approved whole units; non-null for APPROVED/PARTIAL, null for DENIED."
    )
    approved_start_date: Optional[str] = Field(
        default=None, description="Approved start date; non-null for APPROVED/PARTIAL, null for DENIED."
    )
    approved_end_date: Optional[str] = Field(
        default=None, description="Approved end date; non-null for APPROVED/PARTIAL, null for DENIED."
    )
    decision_reason_code: str = Field(description="Single primary DecisionReasonCode.")
    decision_at: str = Field(description="UTC ISO 8601 timestamp of this decision version.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior decision version superseded; null only for version 1."
    )
    exported_at: str = Field(description="Local UTC export timestamp outside the wire.")
    is_current: bool = Field(
        default=True, description="True only for the highest version of this auth_decision_id."
    )


def _default_plans() -> Dict[str, Plan]:
    return {
        PAYER_ID: Plan(
            payer_id=PAYER_ID,
            network_id=NETWORK_ID,
            plan_code=PLAN_CODE,
            plan_name="Great Plains Advantage Commercial PPO",
            review_sla_days=7,
            season_start_date=SEASON_START,
            season_end_date=SEASON_END,
        )
    }


def _default_equipment_benefits() -> Dict[str, EquipmentBenefit]:
    return {
        "E0470": EquipmentBenefit(
            equipment_code="E0470",
            equipment_description="Bi-level PAP device",
            covered=True,
            quantity_limit_per_period=1,
            max_authorization_days=90,
        ),
        "E0601": EquipmentBenefit(
            equipment_code="E0601",
            equipment_description="CPAP device",
            covered=True,
            quantity_limit_per_period=1,
            max_authorization_days=90,
        ),
        "E1390": EquipmentBenefit(
            equipment_code="E1390",
            equipment_description="Oxygen concentrator",
            covered=True,
            quantity_limit_per_period=1,
            max_authorization_days=90,
        ),
        "E0302": EquipmentBenefit(
            equipment_code="E0302",
            equipment_description="Bariatric hospital bed",
            covered=True,
            quantity_limit_per_period=1,
            max_authorization_days=90,
        ),
    }


def _default_reason_codes() -> Dict[str, DecisionReasonCode]:
    rows = [
        (
            "MED_NEC_ESTABLISHED",
            "Medical necessity established",
            ["APPROVED", "PARTIAL"],
            "The request's clinical summary supports the equipment and the approved period.",
        ),
        (
            "MED_NEC_NOT_ESTABLISHED",
            "Medical necessity not established",
            ["DENIED"],
            "The request's clinical summary does not support the requested equipment.",
        ),
        (
            "CPAP_FAILURE_NOT_DOCUMENTED",
            "CPAP failure not documented",
            ["DENIED"],
            "Bi-level PAP was requested without documented CPAP failure or intolerance.",
        ),
        (
            "MISSING_CLINICAL_DOCUMENTATION",
            "Missing clinical documentation",
            ["DENIED"],
            "The request carries no usable clinical summary for review.",
        ),
        (
            "QUANTITY_EXCEEDS_LIMIT",
            "Quantity exceeds plan limit",
            ["PARTIAL", "DENIED"],
            "The requested quantity exceeds what the plan benefit or request permits.",
        ),
        (
            "PERIOD_EXCEEDS_PLAN_LIMIT",
            "Period exceeds plan limit",
            ["PARTIAL", "DENIED"],
            "The requested period exceeds the benefit's maximum authorization days.",
        ),
        (
            "MEMBER_NOT_ELIGIBLE",
            "Member not eligible on requested start date",
            ["DENIED"],
            "The matched plan member has no active coverage on the requested start date.",
        ),
        (
            "NON_COVERED_EQUIPMENT",
            "Equipment not covered by the plan",
            ["DENIED"],
            "The requested equipment code is not a covered plan benefit.",
        ),
        (
            "COVERAGE_ENDS_BEFORE_REQUESTED_END",
            "Coverage ends before requested end date",
            ["PARTIAL", "DENIED"],
            "Member coverage terminates inside the requested window, limiting the approval.",
        ),
    ]
    return {
        code: DecisionReasonCode(
            reason_code=code, label=label, applies_to=list(applies), description=description
        )
        for code, label, applies, description in rows
    }


def _default_plan_members() -> Dict[str, PlanMember]:
    return {
        "GPA-MBR-0001": PlanMember(
            member_id="GPA-MBR-0001",
            patient_reference="PT-BH-7741",
            member_name="Member PT-BH-7741",
            plan_code=PLAN_CODE,
            coverage_effective_date="2026-01-01",
            coverage_termination_date=None,
            eligibility_status="ACTIVE",
        ),
        "GPA-MBR-0002": PlanMember(
            member_id="GPA-MBR-0002",
            patient_reference="PT-BH-7742",
            member_name="Member PT-BH-7742",
            plan_code=PLAN_CODE,
            coverage_effective_date="2026-01-01",
            coverage_termination_date=None,
            eligibility_status="ACTIVE",
        ),
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default=INITIAL_TIME, description="Console clock; runtime-owned ISO 8601 UTC instant."
    )
    plans: Dict[str, Plan] = Field(
        default_factory=_default_plans, description="Plan products keyed by payer_id."
    )
    equipment_benefits: Dict[str, EquipmentBenefit] = Field(
        default_factory=_default_equipment_benefits,
        description="HCPCS-level benefit configuration keyed by equipment_code.",
    )
    decision_reason_codes: Dict[str, DecisionReasonCode] = Field(
        default_factory=_default_reason_codes,
        description="Closed local reason catalog keyed by reason_code.",
    )
    plan_members: Dict[str, PlanMember] = Field(
        default_factory=_default_plan_members, description="Plan eligibility records keyed by member_id."
    )
    received_prior_auth_requests: Dict[str, ReceivedPriorAuthRequest] = Field(
        default_factory=dict,
        description="Immutable received request versions keyed by '<auth_request_id>:<version>'.",
    )
    auth_reviews: Dict[str, AuthReview] = Field(
        default_factory=dict, description="Local review work records keyed by review_id."
    )
    auth_decisions: Dict[str, AuthDecision] = Field(
        default_factory=dict,
        description="Exported decision versions keyed by '<auth_decision_id>:<version>'.",
    )
    review_seq: int = Field(default=0, ge=0, description="Last issued REV-2026-NNNN sequence number.")
    auth_decision_seq: int = Field(
        default=0, ge=0, description="Last issued AUTHD-2026-NNNN sequence number."
    )


AUTHORING_POLICY = {
    "seed": [
        "/plans",
        "/equipment_benefits",
        "/decision_reason_codes",
        "/plan_members",
        "/received_prior_auth_requests",
        "/auth_reviews",
        "/auth_decisions",
    ],
    "advance": ["/received_prior_auth_requests"],
    "protected": [
        "/received_prior_auth_requests/*/auth_request_id",
        "/received_prior_auth_requests/*/auth_request_version",
        "/auth_decisions/*/auth_decision_id",
        "/auth_decisions/*/auth_decision_version",
    ],
    "collections": {
        "/plans": {"key": "payer_id"},
        "/equipment_benefits": {"key": "equipment_code"},
        "/decision_reason_codes": {"key": "reason_code"},
        "/plan_members": {"key": "member_id"},
        "/auth_reviews": {
            "key": "review_id",
            "counter": "/review_seq",
            "counter_prefix": REVIEW_ID_PREFIX,
        },
    },
}

_REQUEST_WIRE_FIELDS = (
    "network_id",
    "auth_request_id",
    "auth_request_version",
    "auth_request_status",
    "order_id",
    "order_version",
    "supplier_id",
    "payer_id",
    "patient_reference",
    "equipment_code",
    "quantity",
    "requested_start_date",
    "requested_end_date",
    "medical_necessity_summary",
    "ordering_physician_npi",
    "submitted_at",
    "supersedes_version",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authored state: version chains, currentness, live-decision uniqueness, links."""
    try:
        state = MainModel(**after)
    except Exception as exc:  # ValidationError subclasses ValueError
        raise ValueError("authored GreatPlainsAdvantage state is not a valid database: %s" % (exc,))

    for key in sorted(state.plan_members):
        member = state.plan_members[key]
        try:
            effective = date.fromisoformat(member.coverage_effective_date)
        except Exception:
            raise ValueError(
                "plan member %s has an unreadable coverage_effective_date %r; expected YYYY-MM-DD."
                % (member.member_id, member.coverage_effective_date)
            )
        if member.coverage_termination_date is not None:
            try:
                termination = date.fromisoformat(member.coverage_termination_date)
            except Exception:
                raise ValueError(
                    "plan member %s has an unreadable coverage_termination_date %r; expected "
                    "YYYY-MM-DD or null." % (member.member_id, member.coverage_termination_date)
                )
            if termination < effective:
                raise ValueError(
                    "plan member %s coverage_termination_date %s precedes coverage_effective_date "
                    "%s; set termination on or after the effective date."
                    % (member.member_id, termination, effective)
                )

    request_groups: Dict[str, List[ReceivedPriorAuthRequest]] = {}
    for key in sorted(state.received_prior_auth_requests):
        record = state.received_prior_auth_requests[key]
        request_groups.setdefault(record.auth_request_id, []).append(record)
    for rid in sorted(request_groups):
        rows = sorted(request_groups[rid], key=lambda r: r.auth_request_version)
        versions = [r.auth_request_version for r in rows]
        if len(set(versions)) != len(versions):
            raise ValueError(
                "auth request %s stores more than one row for the same version %s; one row per "
                "id and version is allowed." % (rid, versions)
            )
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                "auth request %s versions %s are not a contiguous run starting at 1; a missing "
                "predecessor must be imported first." % (rid, versions)
            )
        highest = versions[-1]
        for record in rows:
            expected = None if record.auth_request_version == 1 else record.auth_request_version - 1
            if record.supersedes_version != expected:
                raise ValueError(
                    "auth request %s v%d has supersedes_version %r; expected %r."
                    % (rid, record.auth_request_version, record.supersedes_version, expected)
                )
            if record.is_current != (record.auth_request_version == highest):
                raise ValueError(
                    "auth request %s v%d has is_current=%s; only the highest held version %d may "
                    "be current." % (rid, record.auth_request_version, record.is_current, highest)
                )

    decision_groups: Dict[str, List[AuthDecision]] = {}
    for key in sorted(state.auth_decisions):
        record = state.auth_decisions[key]
        decision_groups.setdefault(record.auth_decision_id, []).append(record)
    for did in sorted(decision_groups):
        rows = sorted(decision_groups[did], key=lambda r: r.auth_decision_version)
        versions = [r.auth_decision_version for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                "auth decision %s versions %s are not a contiguous run starting at 1." % (did, versions)
            )
        highest = versions[-1]
        for record in rows:
            label = "%s v%d" % (did, record.auth_decision_version)
            if record.auth_decision_version == 1:
                if record.supersedes_version is not None:
                    raise ValueError(
                        "auth decision %s has supersedes_version %r; version 1 must have null."
                        % (label, record.supersedes_version)
                    )
                if record.auth_decision_status != "FINAL":
                    raise ValueError(
                        "auth decision %s has status %s; version 1 must be FINAL."
                        % (label, record.auth_decision_status)
                    )
            else:
                if record.supersedes_version != record.auth_decision_version - 1:
                    raise ValueError(
                        "auth decision %s has supersedes_version %r; expected %d."
                        % (label, record.supersedes_version, record.auth_decision_version - 1)
                    )
                if record.auth_decision_status == "FINAL":
                    raise ValueError(
                        "auth decision %s has status FINAL; only version 1 may be FINAL."
                        % (label,)
                    )
            if record.is_current != (record.auth_decision_version == highest):
                raise ValueError(
                    "auth decision %s has is_current=%s; only the highest version %d may be current."
                    % (label, record.is_current, highest)
                )
            reason = state.decision_reason_codes.get(record.decision_reason_code)
            if reason is None:
                raise ValueError(
                    "auth decision %s cites decision_reason_code %r, which is not in the reason "
                    "catalog (%s)."
                    % (label, record.decision_reason_code, sorted(state.decision_reason_codes))
                )
            if record.decision not in reason.applies_to:
                raise ValueError(
                    "auth decision %s is %s but reason %s applies to %s."
                    % (label, record.decision, record.decision_reason_code, reason.applies_to)
                )
            approved = (
                record.approved_quantity,
                record.approved_start_date,
                record.approved_end_date,
            )
            if record.decision == "DENIED":
                if any(value is not None for value in approved):
                    raise ValueError(
                        "auth decision %s is DENIED but carries approved values %r; DENIED requires "
                        "null approved_quantity, approved_start_date and approved_end_date."
                        % (label, approved)
                    )
            elif any(value is None for value in approved):
                raise ValueError(
                    "auth decision %s is %s and must carry approved_quantity, approved_start_date "
                    "and approved_end_date; received %r." % (label, record.decision, approved)
                )
            cited = [
                r
                for r in request_groups.get(record.auth_request_id, [])
                if r.auth_request_version == record.auth_request_version
            ]
            if not cited:
                raise ValueError(
                    "auth decision %s cites auth request %s v%d, which is not held; import that "
                    "request version first."
                    % (label, record.auth_request_id, record.auth_request_version)
                )
            request = cited[0]
            if (
                request.order_id != record.order_id
                or request.order_version != record.order_version
                or request.patient_reference != record.patient_reference
            ):
                raise ValueError(
                    "auth decision %s copies order %s v%d / patient %s but auth request %s v%d holds "
                    "order %s v%d / patient %s."
                    % (
                        label,
                        record.order_id,
                        record.order_version,
                        record.patient_reference,
                        request.auth_request_id,
                        request.auth_request_version,
                        request.order_id,
                        request.order_version,
                        request.patient_reference,
                    )
                )
            if record.auth_decision_status == "WITHDRAWN" and record.auth_decision_version > 1:
                prior = rows[record.auth_decision_version - 2]
                changed = [
                    name
                    for name in (
                        "decision",
                        "approved_quantity",
                        "approved_start_date",
                        "approved_end_date",
                        "decision_reason_code",
                    )
                    if getattr(prior, name) != getattr(record, name)
                ]
                if changed:
                    raise ValueError(
                        "auth decision %s is WITHDRAWN but changed %s from version %d; a withdrawal "
                        "preserves the prior decision, approved values and reason code."
                        % (label, changed, prior.auth_decision_version)
                    )

    live: Dict[tuple, str] = {}
    for did in sorted(decision_groups):
        current = decision_groups[did][-1]
        if current.auth_decision_status == "WITHDRAWN":
            continue
        key = (current.auth_request_id, current.auth_request_version)
        if key in live:
            raise ValueError(
                "auth request %s v%d has two live decisions (%s and %s); withdraw one of them "
                "before issuing another." % (key[0], key[1], live[key], did)
            )
        live[key] = did

    for key in sorted(state.auth_reviews):
        review = state.auth_reviews[key]
        if (
            review.candidate_reason_code is not None
            and review.candidate_reason_code not in state.decision_reason_codes
        ):
            raise ValueError(
                "review %s cites candidate_reason_code %r, which is not in the reason catalog (%s)."
                % (review.review_id, review.candidate_reason_code, sorted(state.decision_reason_codes))
            )
        cited = [
            r
            for r in request_groups.get(review.auth_request_id, [])
            if r.auth_request_version == review.auth_request_version
        ]
        if not cited:
            raise ValueError(
                "review %s cites auth request %s v%d, which is not held; import that request "
                "version first."
                % (review.review_id, review.auth_request_id, review.auth_request_version)
            )
        request = cited[0]
        if review.status in ACTIVE_REVIEW_STATUSES and (
            not request.is_current or request.auth_request_status != "SUBMITTED"
        ):
            raise ValueError(
                "review %s is %s but auth request %s v%d is not the current SUBMITTED version "
                "(is_current=%s, status=%s); set the review to SUPERSEDED or CLOSED."
                % (
                    review.review_id,
                    review.status,
                    review.auth_request_id,
                    review.auth_request_version,
                    request.is_current,
                    request.auth_request_status,
                )
            )

    if mode == "advance":
        previous = before.get("received_prior_auth_requests") or {}
        for key in sorted(previous):
            old = previous[key] or {}
            new = state.received_prior_auth_requests.get(key)
            if new is None:
                raise ValueError(
                    "advance removed received auth request row %s; received request versions are "
                    "immutable history." % (key,)
                )
            for name in _REQUEST_WIRE_FIELDS + ("received_at",):
                if old.get(name) != getattr(new, name):
                    raise ValueError(
                        "advance changed received auth request %s field %s from %r to %r; received "
                        "wire values are immutable — import a new version instead."
                        % (key, name, old.get(name), getattr(new, name))
                    )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class GreatPlainsAdvantage:
    """Utilization-review nurse console at Great Plains Advantage (GPA-2026)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------ internals ------------------------------
    def _now(self) -> datetime:
        return _as_timestamp(self.config.current_time, "current_time")

    def _commit(self, candidate: MainModel) -> None:
        before = self.config.model_dump()
        dumped = candidate.model_dump()
        try:
            validate_authoring(before, dumped, "tool")
        except ValueError as exc:
            _refuse(
                "inconsistent_state",
                "The requested change would leave Great Plains Advantage records inconsistent: %s "
                "Nothing was written." % (exc,),
                "state",
            )
        self.config = MainModel(**dumped)

    def _plan(self) -> Plan:
        plan = self.config.plans.get(PAYER_ID)
        if plan is not None:
            return plan
        for key in sorted(self.config.plans):
            return self.config.plans[key]
        _refuse(
            "plan_not_configured",
            "No plan is configured; restore the GPA-2026 plan row before reviewing requests.",
            "plans",
        )

    def _request_rows(self) -> List[ReceivedPriorAuthRequest]:
        return [
            self.config.received_prior_auth_requests[key]
            for key in sorted(self.config.received_prior_auth_requests)
        ]

    def _find_request(self, request_id: str, version: Optional[int] = None):
        matches = [r for r in self._request_rows() if r.auth_request_id == request_id]
        if version is not None:
            matches = [r for r in matches if r.auth_request_version == version]
            return matches[0] if matches else None
        if not matches:
            return None
        return max(matches, key=lambda r: r.auth_request_version)

    def _decision_rows(self) -> List[AuthDecision]:
        return [
            self.config.auth_decisions[key] for key in sorted(self.config.auth_decisions)
        ]

    def _current_decisions(self) -> List[AuthDecision]:
        groups: Dict[str, AuthDecision] = {}
        for row in self._decision_rows():
            current = groups.get(row.auth_decision_id)
            if current is None or row.auth_decision_version > current.auth_decision_version:
                groups[row.auth_decision_id] = row
        return [groups[key] for key in sorted(groups)]

    def _find_decision(self, decision_id: str, version: Optional[int] = None):
        matches = [d for d in self._decision_rows() if d.auth_decision_id == decision_id]
        if version is not None:
            matches = [d for d in matches if d.auth_decision_version == version]
            return matches[0] if matches else None
        if not matches:
            return None
        return max(matches, key=lambda d: d.auth_decision_version)

    def _review_key(self, review_id: str):
        for key in sorted(self.config.auth_reviews):
            if self.config.auth_reviews[key].review_id == review_id:
                return key
        return None

    def _member_key(self, member_id: str):
        for key in sorted(self.config.plan_members):
            if self.config.plan_members[key].member_id == member_id:
                return key
        return None

    def _find_review(self, review_id: str):
        key = self._review_key(review_id)
        return self.config.auth_reviews[key] if key is not None else None

    def _members_for(self, patient_reference: str) -> List[PlanMember]:
        return [
            self.config.plan_members[key]
            for key in sorted(self.config.plan_members)
            if self.config.plan_members[key].patient_reference == patient_reference
        ]

    def _resolve_member(self, patient_reference: str) -> PlanMember:
        matches = self._members_for(patient_reference)
        if not matches:
            _refuse(
                "member_not_found",
                "No plan member is matched to patient_reference %r; exactly one PlanMember match is "
                "required before an APPROVED or PARTIAL decision can be exported." % (patient_reference,),
                "patient_reference",
            )
        if len(matches) > 1:
            _refuse(
                "ambiguous_member_match",
                "patient_reference %r matches %d plan members (%s); resolve it to exactly one "
                "PlanMember before exporting an APPROVED or PARTIAL decision."
                % (patient_reference, len(matches), ", ".join(sorted(m.member_id for m in matches))),
                "patient_reference",
            )
        return matches[0]

    def _has_live_decision(self, auth_request_id: str, request_version: Optional[int] = None) -> bool:
        for row in self._current_decisions():
            if row.auth_request_id != auth_request_id:
                continue
            if request_version is not None and row.auth_request_version != request_version:
                continue
            if row.auth_decision_status != "WITHDRAWN":
                return True
        return False

    def _next_id(self, prefix: str, existing: List[str], sequence: int):
        best = sequence
        for raw in existing:
            if not isinstance(raw, str) or not raw.startswith(prefix):
                continue
            suffix = raw[len(prefix):]
            if suffix.isdigit():
                best = max(best, int(suffix))
        nxt = best + 1
        return "%s%04d" % (prefix, nxt), nxt

    def _wire_request(self, record: ReceivedPriorAuthRequest) -> dict:
        return {
            "network_id": record.network_id,
            "auth_request_id": record.auth_request_id,
            "auth_request_version": record.auth_request_version,
            "auth_request_status": record.auth_request_status,
            "order_id": record.order_id,
            "order_version": record.order_version,
            "supplier_id": record.supplier_id,
            "payer_id": record.payer_id,
            "patient_reference": record.patient_reference,
            "equipment_code": record.equipment_code,
            "quantity": record.quantity,
            "requested_start_date": record.requested_start_date,
            "requested_end_date": record.requested_end_date,
            "medical_necessity_summary": record.medical_necessity_summary,
            "ordering_physician_npi": record.ordering_physician_npi,
            "submitted_at": record.submitted_at,
            "supersedes_version": record.supersedes_version,
        }

    def _request_view(self, record: ReceivedPriorAuthRequest) -> dict:
        view = self._wire_request(record)
        view["received_at"] = record.received_at
        view["is_current"] = record.is_current
        view["requires_decision_withdrawal"] = bool(
            record.is_current
            and record.auth_request_status == "WITHDRAWN"
            and self._has_live_decision(record.auth_request_id)
        )
        return view

    def _wire_decision(self, record: AuthDecision) -> dict:
        return {
            "network_id": record.network_id,
            "auth_decision_id": record.auth_decision_id,
            "auth_decision_version": record.auth_decision_version,
            "auth_decision_status": record.auth_decision_status,
            "auth_request_id": record.auth_request_id,
            "auth_request_version": record.auth_request_version,
            "order_id": record.order_id,
            "order_version": record.order_version,
            "payer_id": record.payer_id,
            "patient_reference": record.patient_reference,
            "decision": record.decision,
            "approved_quantity": record.approved_quantity,
            "approved_start_date": record.approved_start_date,
            "approved_end_date": record.approved_end_date,
            "decision_reason_code": record.decision_reason_code,
            "decision_at": record.decision_at,
            "supersedes_version": record.supersedes_version,
        }

    def _decision_view(self, record: AuthDecision) -> dict:
        view = self._wire_decision(record)
        view["exported_at"] = record.exported_at
        view["is_current"] = record.is_current
        return view

    def _review_view(self, review: AuthReview, today: date) -> dict:
        overdue = False
        if review.status in ACTIVE_REVIEW_STATUSES:
            try:
                overdue = today > date.fromisoformat(review.sla_due_date)
            except Exception:
                overdue = False
        return {
            "review_id": review.review_id,
            "auth_request_id": review.auth_request_id,
            "auth_request_version": review.auth_request_version,
            "status": review.status,
            "findings": review.findings,
            "candidate_reason_code": review.candidate_reason_code,
            "sla_due_date": review.sla_due_date,
            "created_at": review.created_at,
            "overdue": overdue,
        }

    def _member_view(self, member: PlanMember) -> dict:
        return {
            "member_id": member.member_id,
            "patient_reference": member.patient_reference,
            "member_name": member.member_name,
            "plan_code": member.plan_code,
            "coverage_effective_date": member.coverage_effective_date,
            "coverage_termination_date": member.coverage_termination_date,
            "eligibility_status": member.eligibility_status,
        }

    def _require_reason(self, reason_code, decision: str) -> DecisionReasonCode:
        if reason_code is None:
            _refuse(
                "missing_decision_reason_code",
                "decision_reason_code is required for a %s decision; choose a configured code from "
                "list_reference_data." % (decision,),
                "decision_reason_code",
            )
        _as_str(reason_code, "decision_reason_code")
        reason = self.config.decision_reason_codes.get(reason_code)
        if reason is None:
            _refuse(
                "unknown_reason_code",
                "decision_reason_code %r is not configured; list_reference_data shows the codes this "
                "plan accepts." % (reason_code,),
                "decision_reason_code",
            )
        if decision not in reason.applies_to:
            _refuse(
                "reason_code_not_applicable",
                "decision_reason_code %s applies to %s, not to %s; choose a code that lists %s."
                % (reason.reason_code, reason.applies_to, decision, decision),
                "decision_reason_code",
            )
        return reason

    def _validate_approval(self, request, plan, decision, quantity, start_text, end_text, reason_code):
        if not request.medical_necessity_summary.strip():
            _refuse(
                "medical_necessity_summary_empty",
                "Request %s v%d carries an empty medical_necessity_summary, so APPROVED and PARTIAL "
                "are not supported; export DENIED with MISSING_CLINICAL_DOCUMENTATION instead."
                % (request.auth_request_id, request.auth_request_version),
                "medical_necessity_summary",
            )
        member = self._resolve_member(request.patient_reference)
        requested_start = _as_date(request.requested_start_date, "requested_start_date")
        requested_end = _as_date(request.requested_end_date, "requested_end_date")
        effective = _as_date(member.coverage_effective_date, "coverage_effective_date")
        termination = (
            _as_date(member.coverage_termination_date, "coverage_termination_date")
            if member.coverage_termination_date is not None
            else None
        )
        if member.eligibility_status != "ACTIVE":
            _refuse(
                "member_not_eligible",
                "Plan member %s is INACTIVE, so APPROVED and PARTIAL are not supported; export "
                "DENIED with MEMBER_NOT_ELIGIBLE instead." % (member.member_id,),
                "patient_reference",
            )
        if requested_start < effective or (termination is not None and requested_start > termination):
            _refuse(
                "member_not_eligible",
                "Plan member %s coverage %s..%s does not cover requested_start_date %s, so APPROVED "
                "and PARTIAL are not supported; export DENIED with MEMBER_NOT_ELIGIBLE instead."
                % (member.member_id, effective, termination or "open", requested_start),
                "patient_reference",
            )
        benefit = self.config.equipment_benefits.get(request.equipment_code)
        if benefit is None or not benefit.covered:
            _refuse(
                "equipment_not_covered",
                "Equipment code %r is not a covered plan benefit, so APPROVED and PARTIAL are not "
                "supported; export DENIED with NON_COVERED_EQUIPMENT instead."
                % (request.equipment_code,),
                "equipment_code",
            )
        self._require_reason(reason_code, decision)

        if quantity is None or start_text is None or end_text is None:
            _refuse(
                "missing_approved_values",
                "A %s decision requires approved_quantity, approved_start_date and approved_end_date; "
                "received %r, %r, %r."
                % (decision, quantity, start_text, end_text),
                "approved_quantity",
            )
        approved_quantity = _as_int(quantity, "approved_quantity")
        approved_start = _as_date(start_text, "approved_start_date")
        approved_end = _as_date(end_text, "approved_end_date")
        if approved_start > approved_end:
            _refuse(
                "invalid_approved_period",
                "approved_start_date %s is after approved_end_date %s." % (approved_start, approved_end),
                "approved_start_date",
            )
        limit = min(request.quantity, benefit.quantity_limit_per_period)
        if approved_quantity < 1 or approved_quantity > limit:
            _refuse(
                "quantity_out_of_range",
                "approved_quantity %d must be between 1 and %d (requested %d, benefit limit %d per "
                "period) for %s."
                % (
                    approved_quantity,
                    limit,
                    request.quantity,
                    benefit.quantity_limit_per_period,
                    request.equipment_code,
                ),
                "approved_quantity",
            )
        if approved_start < requested_start or approved_end > requested_end:
            _refuse(
                "approved_dates_outside_request",
                "Approved period %s..%s must sit inside the requested period %s..%s."
                % (approved_start, approved_end, requested_start, requested_end),
                "approved_start_date",
            )
        season_start = _as_date(plan.season_start_date, "season_start_date")
        season_end = _as_date(plan.season_end_date, "season_end_date")
        if approved_start < season_start or approved_end > season_end:
            _refuse(
                "approved_dates_outside_season",
                "Approved period %s..%s must sit inside the %s respiratory season %s..%s."
                % (approved_start, approved_end, NETWORK_ID, season_start, season_end),
                "approved_start_date",
            )
        if approved_start < effective:
            _refuse(
                "approved_start_before_coverage",
                "approved_start_date %s precedes plan member %s coverage_effective_date %s."
                % (approved_start, member.member_id, effective),
                "approved_start_date",
            )
        if termination is not None and approved_end > termination:
            _refuse(
                "approved_end_after_coverage",
                "approved_end_date %s is after plan member %s coverage_termination_date %s; narrow the "
                "period to the last covered date for a PARTIAL decision, or DENY with "
                "COVERAGE_ENDS_BEFORE_REQUESTED_END."
                % (approved_end, member.member_id, termination),
                "approved_end_date",
            )
        period_days = (approved_end - approved_start).days
        if period_days > benefit.max_authorization_days:
            _refuse(
                "period_exceeds_plan_limit",
                "Approved period %s..%s spans %d days; %s allows at most %d days per authorization."
                % (
                    approved_start,
                    approved_end,
                    period_days,
                    request.equipment_code,
                    benefit.max_authorization_days,
                ),
                "approved_end_date",
            )
        if decision == "APPROVED":
            if (
                approved_quantity != request.quantity
                or approved_start != requested_start
                or approved_end != requested_end
            ):
                _refuse(
                    "approved_not_full_request",
                    "APPROVED must equal the requested quantity %d and period %s..%s; received "
                    "quantity %d and period %s..%s — use PARTIAL for a narrower determination."
                    % (
                        request.quantity,
                        requested_start,
                        requested_end,
                        approved_quantity,
                        approved_start,
                        approved_end,
                    ),
                    "decision",
                )
        else:
            narrower = (
                approved_quantity < request.quantity
                or approved_start > requested_start
                or approved_end < requested_end
            )
            if not narrower:
                _refuse(
                    "partial_not_narrower",
                    "PARTIAL must be strictly narrower than requested quantity %d and period "
                    "%s..%s in quantity or dates; received an identical scope — use APPROVED instead."
                    % (request.quantity, requested_start, requested_end),
                    "decision",
                )
        return approved_quantity, approved_start.isoformat(), approved_end.isoformat()

    def _validate_denial(self, request, decision, quantity, start_text, end_text, reason_code):
        if quantity is not None or start_text is not None or end_text is not None:
            _refuse(
                "approved_values_not_allowed",
                "A DENIED decision carries null approved_quantity, approved_start_date and "
                "approved_end_date; received %r, %r, %r."
                % (quantity, start_text, end_text),
                "approved_quantity",
            )
        self._require_reason(reason_code, decision)
        benefit = self.config.equipment_benefits.get(request.equipment_code)
        if benefit is None or not benefit.covered:
            if reason_code != "NON_COVERED_EQUIPMENT":
                _refuse(
                    "reason_code_not_applicable",
                    "Equipment code %r is not a covered plan benefit, so the only permitted denial "
                    "reason is NON_COVERED_EQUIPMENT; received %s."
                    % (request.equipment_code, reason_code),
                    "decision_reason_code",
                )
            return None, None, None
        matches = self._members_for(request.patient_reference)
        if len(matches) == 1:
            member = matches[0]
            requested_start = _as_date(request.requested_start_date, "requested_start_date")
            effective = _as_date(member.coverage_effective_date, "coverage_effective_date")
            termination = (
                _as_date(member.coverage_termination_date, "coverage_termination_date")
                if member.coverage_termination_date is not None
                else None
            )
            covered = requested_start >= effective and (
                termination is None or requested_start <= termination
            )
            if (member.eligibility_status != "ACTIVE" or not covered) and reason_code != (
                "MEMBER_NOT_ELIGIBLE"
            ):
                _refuse(
                    "reason_code_not_applicable",
                    "Plan member %s has no coverage on requested_start_date %s, so the permitted "
                    "denial reason is MEMBER_NOT_ELIGIBLE; received %s."
                    % (member.member_id, requested_start, reason_code),
                    "decision_reason_code",
                )
        return None, None, None

    # ------------------------------ receive ------------------------------
    @tool
    def import_prior_auth_request(
        self,
        network_id: str,
        auth_request_id: str,
        auth_request_version: int,
        auth_request_status: Literal["SUBMITTED", "WITHDRAWN"],
        order_id: str,
        order_version: int,
        supplier_id: str,
        payer_id: str,
        patient_reference: str,
        equipment_code: str,
        quantity: int,
        requested_start_date: str,
        requested_end_date: str,
        medical_necessity_summary: str,
        ordering_physician_npi: str,
        submitted_at: str,
        supersedes_version: Optional[int] = None,
    ) -> dict:
        """Import one Prairie DME Supply prior-authorization request wire version.

        Stores the version verbatim, keeps only the highest held version current, supersedes
        active reviews for earlier versions and refuses duplicates or illegal version
        collisions without writing anything.

        Args:
            network_id: Fixed network identifier BHDME-2026.
            auth_request_id: Supplier-assigned request business identifier, new or existing.
            auth_request_version: Integer version; 1 for a new id, otherwise current+1.
            auth_request_status: SUBMITTED or WITHDRAWN.
            order_id: Hospital DME order identifier cited by the request.
            order_version: Hospital order version cited by the request.
            supplier_id: Fixed supplier identifier PRA-DME-01.
            payer_id: Fixed payer identifier GPA-2026.
            patient_reference: Network patient reference such as PT-BH-7742.
            equipment_code: Requested HCPCS code; unknown codes are stored and deniable as non-covered.
            quantity: Requested whole units, at least 1.
            requested_start_date: First requested date (YYYY-MM-DD, America/Denver).
            requested_end_date: Last requested date (YYYY-MM-DD, America/Denver).
            medical_necessity_summary: Free-text clinical summary as supplied; may be empty.
            ordering_physician_npi: Ordering physician NPI as supplied.
            submitted_at: UTC ISO 8601 submit timestamp, not later than current_time.
            supersedes_version: Prior request version; null for version 1.

        Returns:
            The stored request with every wire key plus received_at, is_current and
            requires_decision_withdrawal, or an error object carrying code, message and field.
        """
        try:
            return self._import_prior_auth_request(
                network_id,
                auth_request_id,
                auth_request_version,
                auth_request_status,
                order_id,
                order_version,
                supplier_id,
                payer_id,
                patient_reference,
                equipment_code,
                quantity,
                requested_start_date,
                requested_end_date,
                medical_necessity_summary,
                ordering_physician_npi,
                submitted_at,
                supersedes_version,
            )
        except _Refusal as refusal:
            return refusal.payload

    def _import_prior_auth_request(
        self,
        network_id,
        auth_request_id,
        auth_request_version,
        auth_request_status,
        order_id,
        order_version,
        supplier_id,
        payer_id,
        patient_reference,
        equipment_code,
        quantity,
        requested_start_date,
        requested_end_date,
        medical_necessity_summary,
        ordering_physician_npi,
        submitted_at,
        supersedes_version,
    ):
        _as_str(network_id, "network_id")
        if network_id != NETWORK_ID:
            _refuse(
                "invalid_network_id",
                "network_id must be %s; received %r." % (NETWORK_ID, network_id),
                "network_id",
            )
        _as_str(auth_request_id, "auth_request_id")
        version = _as_int(auth_request_version, "auth_request_version")
        if version < 1:
            _refuse(
                "invalid_auth_request_version",
                "auth_request_version must be at least 1; received %d." % (version,),
                "auth_request_version",
            )
        _as_str(auth_request_status, "auth_request_status")
        if auth_request_status not in ("SUBMITTED", "WITHDRAWN"):
            _refuse(
                "invalid_auth_request_status",
                "auth_request_status must be SUBMITTED or WITHDRAWN; received %r. DRAFT is never "
                "imported." % (auth_request_status,),
                "auth_request_status",
            )
        _as_str(order_id, "order_id")
        order_ver = _as_int(order_version, "order_version")
        if order_ver < 1:
            _refuse(
                "invalid_order_version",
                "order_version must be at least 1; received %d." % (order_ver,),
                "order_version",
            )
        _as_str(supplier_id, "supplier_id")
        if supplier_id != SUPPLIER_ID:
            _refuse(
                "invalid_supplier_id",
                "supplier_id must be %s; received %r." % (SUPPLIER_ID, supplier_id),
                "supplier_id",
            )
        _as_str(payer_id, "payer_id")
        if payer_id != PAYER_ID:
            _refuse(
                "invalid_payer_id",
                "payer_id must be %s; received %r." % (PAYER_ID, payer_id),
                "payer_id",
            )
        _as_str(patient_reference, "patient_reference")
        _as_str(equipment_code, "equipment_code")
        qty = _as_int(quantity, "quantity")
        if qty < 1:
            _refuse(
                "invalid_quantity",
                "quantity must be at least 1 whole unit; received %d." % (qty,),
                "quantity",
            )
        start = _as_date(requested_start_date, "requested_start_date")
        end = _as_date(requested_end_date, "requested_end_date")
        if end < start:
            _refuse(
                "invalid_requested_period",
                "requested_end_date %s is before requested_start_date %s." % (end, start),
                "requested_end_date",
            )
        _as_str(medical_necessity_summary, "medical_necessity_summary", allow_empty=True)
        _as_str(ordering_physician_npi, "ordering_physician_npi")
        submitted = _as_timestamp(submitted_at, "submitted_at")
        now = self._now()
        if submitted > now:
            _refuse(
                "submitted_at_in_future",
                "submitted_at %s is after the console's current time %s; a request cannot arrive "
                "from the future." % (submitted_at, self.config.current_time),
                "submitted_at",
            )
        supersedes = supersedes_version
        if supersedes is not None:
            supersedes = _as_int(supersedes, "supersedes_version")

        existing = self._find_request(auth_request_id, version)
        if existing is not None:
            identical = (
                existing.network_id == network_id
                and existing.auth_request_status == auth_request_status
                and existing.order_id == order_id
                and existing.order_version == order_ver
                and existing.supplier_id == supplier_id
                and existing.payer_id == payer_id
                and existing.patient_reference == patient_reference
                and existing.equipment_code == equipment_code
                and existing.quantity == qty
                and existing.requested_start_date == requested_start_date
                and existing.requested_end_date == requested_end_date
                and existing.medical_necessity_summary == medical_necessity_summary
                and existing.ordering_physician_npi == ordering_physician_npi
                and existing.submitted_at == submitted_at
                and existing.supersedes_version == supersedes
            )
            if identical:
                _refuse(
                    "duplicate_import",
                    "Auth request %s v%d is already stored with identical values; nothing was "
                    "written." % (auth_request_id, version),
                    "auth_request_version",
                )
            _refuse(
                "version_collision",
                "Auth request %s v%d is already stored with different values; a version is "
                "immutable, so the supplier must export a new version. Nothing was written."
                % (auth_request_id, version),
                "auth_request_version",
            )

        held = [
            r
            for r in self._request_rows()
            if r.auth_request_id == auth_request_id
        ]
        if not held:
            if version != 1:
                _refuse(
                    "missing_predecessor",
                    "Auth request %s v%d has no held predecessor; the first imported version must be "
                    "version 1." % (auth_request_id, version),
                    "auth_request_version",
                )
            if supersedes is not None:
                _refuse(
                    "invalid_supersedes_version",
                    "Auth request %s v1 must carry supersedes_version null; received %r."
                    % (auth_request_id, supersedes),
                    "supersedes_version",
                )
        else:
            highest = max(r.auth_request_version for r in held)
            if version != highest + 1:
                _refuse(
                    "invalid_version_sequence",
                    "Auth request %s is held through version %d, so the next imported version must be "
                    "%d; received %d." % (auth_request_id, highest, highest + 1, version),
                    "auth_request_version",
                )
            if supersedes != highest:
                _refuse(
                    "invalid_supersedes_version",
                    "Auth request %s v%d must carry supersedes_version %d; received %r."
                    % (auth_request_id, version, highest, supersedes),
                    "supersedes_version",
                )

        record = ReceivedPriorAuthRequest(
            network_id=network_id,
            auth_request_id=auth_request_id,
            auth_request_version=version,
            auth_request_status=auth_request_status,
            order_id=order_id,
            order_version=order_ver,
            supplier_id=supplier_id,
            payer_id=payer_id,
            patient_reference=patient_reference,
            equipment_code=equipment_code,
            quantity=qty,
            requested_start_date=requested_start_date,
            requested_end_date=requested_end_date,
            medical_necessity_summary=medical_necessity_summary,
            ordering_physician_npi=ordering_physician_npi,
            submitted_at=submitted_at,
            supersedes_version=supersedes,
            received_at=_to_utc_string(now),
            is_current=True,
        )

        candidate = self.config.model_copy(deep=True)
        for key, row in candidate.received_prior_auth_requests.items():
            if row.auth_request_id == auth_request_id and row.is_current:
                row.is_current = False
        for key, review in candidate.auth_reviews.items():
            if (
                review.auth_request_id == auth_request_id
                and review.auth_request_version < version
                and review.status in ACTIVE_REVIEW_STATUSES
            ):
                review.status = "SUPERSEDED"
        candidate.received_prior_auth_requests["%s:%d" % (auth_request_id, version)] = record
        self._commit(candidate)

        stored = self.config.received_prior_auth_requests["%s:%d" % (auth_request_id, version)]
        return self._request_view(stored)

    # ------------------------------ readback ------------------------------
    @tool
    def list_prior_auth_requests(
        self,
        auth_request_id: Optional[str] = None,
        auth_request_version: Optional[int] = None,
        patient_reference: Optional[str] = None,
        order_id: Optional[str] = None,
        auth_request_status: Optional[Literal["SUBMITTED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List received prior-auth request versions with every wire value and currentness.

        Filters are exact matches; omitted filters do not restrict. Results include superseded
        history, newest receipt first. Use current_only to see only the highest held version of
        each auth_request_id.

        Args:
            auth_request_id: Exact request identifier filter.
            auth_request_version: Exact request version filter.
            patient_reference: Exact network patient reference filter.
            order_id: Exact hospital order identifier filter.
            auth_request_status: SUBMITTED or WITHDRAWN filter.
            current_only: When true, return only the highest held version per request id.

        Returns:
            An object with items (each request wire plus received_at, is_current and
            requires_decision_withdrawal) and total; an empty match returns items [].
        """
        try:
            if auth_request_status is not None:
                _as_str(auth_request_status, "auth_request_status")
                if auth_request_status not in ("SUBMITTED", "WITHDRAWN"):
                    _refuse(
                        "invalid_auth_request_status",
                        "auth_request_status must be SUBMITTED or WITHDRAWN; received %r."
                        % (auth_request_status,),
                        "auth_request_status",
                    )
            rows = self._request_rows()
            if auth_request_id is not None:
                rows = [r for r in rows if r.auth_request_id == auth_request_id]
            if auth_request_version is not None:
                version = _as_int(auth_request_version, "auth_request_version")
                rows = [r for r in rows if r.auth_request_version == version]
            if patient_reference is not None:
                rows = [r for r in rows if r.patient_reference == patient_reference]
            if order_id is not None:
                rows = [r for r in rows if r.order_id == order_id]
            if auth_request_status is not None:
                rows = [r for r in rows if r.auth_request_status == auth_request_status]
            if current_only:
                rows = [r for r in rows if r.is_current]
            rows.sort(
                key=lambda r: (r.received_at, r.auth_request_id, r.auth_request_version),
                reverse=True,
            )
            items = [self._request_view(r) for r in rows]
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_auth_decisions(
        self,
        auth_decision_id: Optional[str] = None,
        auth_decision_version: Optional[int] = None,
        auth_request_id: Optional[str] = None,
        auth_request_version: Optional[int] = None,
        order_id: Optional[str] = None,
        order_version: Optional[int] = None,
        patient_reference: Optional[str] = None,
        decision: Optional[Literal["APPROVED", "PARTIAL", "DENIED"]] = None,
        auth_decision_status: Optional[Literal["FINAL", "AMENDED", "WITHDRAWN"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported auth decision versions with every wire value, history and currentness.

        Filters are exact matches; omitted filters do not restrict. Results include superseded
        versions, newest export first.

        Args:
            auth_decision_id: Exact decision identifier filter.
            auth_decision_version: Exact decision version filter.
            auth_request_id: Exact cited request identifier filter.
            auth_request_version: Exact cited request version filter.
            order_id: Exact cited order identifier filter.
            order_version: Exact cited order version filter.
            patient_reference: Exact patient reference filter.
            decision: APPROVED, PARTIAL or DENIED filter.
            auth_decision_status: FINAL, AMENDED or WITHDRAWN filter.
            current_only: When true, return only the highest version per decision id.

        Returns:
            An object with items (each decision wire plus exported_at and is_current) and total;
            an empty match returns items [].
        """
        try:
            if decision is not None:
                _as_str(decision, "decision")
                if decision not in ("APPROVED", "PARTIAL", "DENIED"):
                    _refuse(
                        "invalid_decision",
                        "decision must be APPROVED, PARTIAL or DENIED; received %r." % (decision,),
                        "decision",
                    )
            if auth_decision_status is not None:
                _as_str(auth_decision_status, "auth_decision_status")
                if auth_decision_status not in ("FINAL", "AMENDED", "WITHDRAWN"):
                    _refuse(
                        "invalid_auth_decision_status",
                        "auth_decision_status must be FINAL, AMENDED or WITHDRAWN; received %r."
                        % (auth_decision_status,),
                        "auth_decision_status",
                    )
            rows = self._decision_rows()
            if auth_decision_id is not None:
                rows = [d for d in rows if d.auth_decision_id == auth_decision_id]
            if auth_decision_version is not None:
                version = _as_int(auth_decision_version, "auth_decision_version")
                rows = [d for d in rows if d.auth_decision_version == version]
            if auth_request_id is not None:
                rows = [d for d in rows if d.auth_request_id == auth_request_id]
            if auth_request_version is not None:
                request_version = _as_int(auth_request_version, "auth_request_version")
                rows = [d for d in rows if d.auth_request_version == request_version]
            if order_id is not None:
                rows = [d for d in rows if d.order_id == order_id]
            if order_version is not None:
                order_ver = _as_int(order_version, "order_version")
                rows = [d for d in rows if d.order_version == order_ver]
            if patient_reference is not None:
                rows = [d for d in rows if d.patient_reference == patient_reference]
            if decision is not None:
                rows = [d for d in rows if d.decision == decision]
            if auth_decision_status is not None:
                rows = [d for d in rows if d.auth_decision_status == auth_decision_status]
            if current_only:
                rows = [d for d in rows if d.is_current]
            rows.sort(
                key=lambda d: (d.exported_at, d.auth_decision_id, d.auth_decision_version),
                reverse=True,
            )
            items = [self._decision_view(d) for d in rows]
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_plan_members(
        self,
        member_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
        plan_code: Optional[str] = None,
        eligibility_status: Optional[Literal["ACTIVE", "INACTIVE"]] = None,
    ) -> dict:
        """List plan eligibility records used to match a received patient_reference.

        Filters are exact matches; omitted filters do not restrict. Several rows sharing one
        patient_reference are returned so the reviewer can see the ambiguity that blocks approval.

        Args:
            member_id: Exact plan-local member identifier filter.
            patient_reference: Exact network patient reference filter.
            plan_code: Exact plan code filter.
            eligibility_status: ACTIVE or INACTIVE filter.

        Returns:
            An object with items (member_id, patient_reference, member_name, plan_code, coverage
            dates and eligibility_status) and total; an empty match returns items [].
        """
        try:
            if eligibility_status is not None:
                _as_str(eligibility_status, "eligibility_status")
                if eligibility_status not in ("ACTIVE", "INACTIVE"):
                    _refuse(
                        "invalid_eligibility_status",
                        "eligibility_status must be ACTIVE or INACTIVE; received %r."
                        % (eligibility_status,),
                        "eligibility_status",
                    )
            rows = [self.config.plan_members[key] for key in sorted(self.config.plan_members)]
            if member_id is not None:
                rows = [m for m in rows if m.member_id == member_id]
            if patient_reference is not None:
                rows = [m for m in rows if m.patient_reference == patient_reference]
            if plan_code is not None:
                rows = [m for m in rows if m.plan_code == plan_code]
            if eligibility_status is not None:
                rows = [m for m in rows if m.eligibility_status == eligibility_status]
            items = [self._member_view(m) for m in rows]
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_reference_data(self) -> dict:
        """Read the plan, equipment benefit and decision reason catalogs used for review.

        This is the discoverable source for decision_reason_code values, equipment coverage,
        quantity limits, maximum authorization days, review SLA and season boundaries.

        Returns:
            An object with plans, equipment_benefits and decision_reason_codes lists, each sorted by
            its key; every row carries the values the reviewer needs before preparing a decision.
        """
        try:
            plans = [self.config.plans[key] for key in sorted(self.config.plans)]
            benefits = [
                self.config.equipment_benefits[key] for key in sorted(self.config.equipment_benefits)
            ]
            reasons = [
                self.config.decision_reason_codes[key]
                for key in sorted(self.config.decision_reason_codes)
            ]
            return {
                "plans": [
                    {
                        "payer_id": p.payer_id,
                        "network_id": p.network_id,
                        "plan_code": p.plan_code,
                        "plan_name": p.plan_name,
                        "review_sla_days": p.review_sla_days,
                        "season_start_date": p.season_start_date,
                        "season_end_date": p.season_end_date,
                    }
                    for p in plans
                ],
                "equipment_benefits": [
                    {
                        "equipment_code": b.equipment_code,
                        "equipment_description": b.equipment_description,
                        "covered": b.covered,
                        "quantity_limit_per_period": b.quantity_limit_per_period,
                        "max_authorization_days": b.max_authorization_days,
                    }
                    for b in benefits
                ],
                "decision_reason_codes": [
                    {
                        "reason_code": r.reason_code,
                        "label": r.label,
                        "applies_to": list(r.applies_to),
                        "description": r.description,
                    }
                    for r in reasons
                ],
            }
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------ eligibility ------------------------------
    @tool
    def update_member_eligibility(
        self,
        member_id: str,
        coverage_effective_date: Optional[str] = None,
        coverage_termination_date: Optional[str] = _OMITTED,
        eligibility_status: Optional[Literal["ACTIVE", "INACTIVE"]] = None,
    ) -> dict:
        """Update a plan member's coverage dates or eligibility status.

        Omitted arguments stay unchanged; pass null coverage_termination_date to clear the end
        date. Already exported decisions are never rewritten, so a live approval that no longer
        fits the new coverage must be amended or withdrawn through export_auth_decision.

        Args:
            member_id: Plan-local member identifier from list_plan_members.
            coverage_effective_date: New first covered date (YYYY-MM-DD, America/Denver).
            coverage_termination_date: New last covered date (YYYY-MM-DD, America/Denver); null
                clears it, omit the argument to keep the stored date.
            eligibility_status: New status, ACTIVE or INACTIVE.

        Returns:
            The complete updated member record, or an error object with code, message and field
            when the member is unknown, no change is supplied or the dates conflict.
        """
        try:
            _as_str(member_id, "member_id")
            member = None
            for key in sorted(self.config.plan_members):
                row = self.config.plan_members[key]
                if row.member_id == member_id:
                    member = row
                    break
            if member is None:
                _refuse(
                    "member_not_found",
                    "No plan member has member_id %r; use list_plan_members to find the member."
                    % (member_id,),
                    "member_id",
                )
            if (
                coverage_effective_date is None
                and coverage_termination_date == _OMITTED
                and eligibility_status is None
            ):
                _refuse(
                    "no_changes_supplied",
                    "Supply at least one of coverage_effective_date, coverage_termination_date or "
                    "eligibility_status for member %s." % (member_id,),
                    "member_id",
                )

            new_effective = member.coverage_effective_date
            if coverage_effective_date is not None:
                new_effective = _as_date(
                    coverage_effective_date, "coverage_effective_date"
                ).isoformat()
            new_termination = member.coverage_termination_date
            if coverage_termination_date != _OMITTED:
                if coverage_termination_date is None:
                    new_termination = None
                else:
                    new_termination = _as_date(
                        coverage_termination_date, "coverage_termination_date"
                    ).isoformat()
            new_status = member.eligibility_status
            if eligibility_status is not None:
                _as_str(eligibility_status, "eligibility_status")
                if eligibility_status not in ("ACTIVE", "INACTIVE"):
                    _refuse(
                        "invalid_eligibility_status",
                        "eligibility_status must be ACTIVE or INACTIVE; received %r."
                        % (eligibility_status,),
                        "eligibility_status",
                    )
                new_status = eligibility_status

            effective = _as_date(new_effective, "coverage_effective_date")
            if new_termination is not None:
                termination = _as_date(new_termination, "coverage_termination_date")
                if termination < effective:
                    _refuse(
                        "coverage_termination_before_effective",
                        "coverage_termination_date %s precedes coverage_effective_date %s for member "
                        "%s; nothing was written."
                        % (termination, effective, member_id),
                        "coverage_termination_date",
                    )

            member_key = self._member_key(member.member_id)
            candidate = self.config.model_copy(deep=True)
            updated = candidate.plan_members[member_key]
            updated.coverage_effective_date = new_effective
            updated.coverage_termination_date = new_termination
            updated.eligibility_status = new_status
            self._commit(candidate)
            return self._member_view(self.config.plan_members[member_key])
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------ review ------------------------------
    @tool
    def start_auth_review(self, auth_request_id: str, auth_request_version: int) -> dict:
        """Open local utilization-review work for one exact current SUBMITTED request version.

        The review deadline is the America/Denver calendar date of the request's submitted_at plus
        the plan's standard review SLA days. No decision and no wire are produced.

        Args:
            auth_request_id: Received request identifier from list_prior_auth_requests.
            auth_request_version: Exact current received request version under review.

        Returns:
            The new review with review_id, status OPEN, sla_due_date and created_at, or an error
            object when the version is missing, not current, withdrawn or already under review.
        """
        try:
            _as_str(auth_request_id, "auth_request_id")
            version = _as_int(auth_request_version, "auth_request_version")
            request = self._find_request(auth_request_id, version)
            if request is None:
                _refuse(
                    "request_not_found",
                    "No received auth request %s v%d is held; import it with "
                    "import_prior_auth_request first." % (auth_request_id, version),
                    "auth_request_id",
                )
            if not request.is_current:
                held = self._find_request(auth_request_id)
                _refuse(
                    "request_not_current",
                    "Auth request %s v%d is not current; version %d is the version to review."
                    % (auth_request_id, version, held.auth_request_version if held else version),
                    "auth_request_version",
                )
            if request.auth_request_status != "SUBMITTED":
                _refuse(
                    "request_withdrawn",
                    "Auth request %s v%d is %s; no review is opened for a withdrawn request."
                    % (auth_request_id, version, request.auth_request_status),
                    "auth_request_version",
                )
            for key in sorted(self.config.auth_reviews):
                review = self.config.auth_reviews[key]
                if (
                    review.auth_request_id == auth_request_id
                    and review.auth_request_version == version
                    and review.status in ACTIVE_REVIEW_STATUSES
                ):
                    _refuse(
                        "review_already_open",
                        "Review %s is already %s for auth request %s v%d; continue it with "
                        "record_review_finding or set_review_status."
                        % (review.review_id, review.status, auth_request_id, version),
                        "auth_request_id",
                    )
            plan = self._plan()
            submitted = _as_timestamp(request.submitted_at, "submitted_at")
            due = _denver_date(submitted) + timedelta(days=plan.review_sla_days)
            review_id, sequence = self._next_id(
                REVIEW_ID_PREFIX, list(self.config.auth_reviews.keys()), self.config.review_seq
            )
            candidate = self.config.model_copy(deep=True)
            candidate.auth_reviews[review_id] = AuthReview(
                review_id=review_id,
                auth_request_id=auth_request_id,
                auth_request_version=version,
                status="OPEN",
                findings="",
                candidate_reason_code=None,
                sla_due_date=due.isoformat(),
                created_at=_to_utc_string(self._now()),
            )
            candidate.review_seq = sequence
            self._commit(candidate)
            return self._review_view(
                self.config.auth_reviews[review_id], _denver_date(self._now())
            )
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def record_review_finding(
        self,
        review_id: str,
        findings: str,
        candidate_reason_code: Optional[str] = _OMITTED,
    ) -> dict:
        """Record the reviewer's findings and candidate primary reason code on an active review.

        Findings replace the stored text. A READY_TO_DECIDE review whose findings become empty or
        whose candidate reason is cleared returns to OPEN. Decided, superseded and closed reviews
        are locked and nothing is written for them.

        Args:
            review_id: Local review identifier from start_auth_review or list_auth_reviews.
            findings: Reviewer findings text; must be non-empty before READY_TO_DECIDE or export.
            candidate_reason_code: Configured reason code from list_reference_data; null clears it,
                omit the argument to keep the stored candidate.

        Returns:
            The updated review with status, findings, candidate_reason_code and sla_due_date, or an
            error object when the review is unknown, locked or the reason code is not configured.
        """
        try:
            _as_str(review_id, "review_id")
            _as_str(findings, "findings", allow_empty=True)
            review = self._find_review(review_id)
            if review is None:
                _refuse(
                    "review_not_found",
                    "No review has review_id %r; use list_auth_reviews to find it." % (review_id,),
                    "review_id",
                )
            if review.status in TERMINAL_REVIEW_STATUSES:
                _refuse(
                    "review_locked",
                    "Review %s is %s and can no longer be edited." % (review_id, review.status),
                    "review_id",
                )
            new_reason = review.candidate_reason_code
            if candidate_reason_code != _OMITTED:
                if candidate_reason_code is None:
                    new_reason = None
                else:
                    _as_str(candidate_reason_code, "candidate_reason_code")
                    if candidate_reason_code not in self.config.decision_reason_codes:
                        _refuse(
                            "unknown_reason_code",
                            "candidate_reason_code %r is not configured; list_reference_data shows "
                            "the codes this plan accepts." % (candidate_reason_code,),
                            "candidate_reason_code",
                        )
                    new_reason = candidate_reason_code
            new_status = review.status
            if new_status == "READY_TO_DECIDE" and (
                not findings.strip() or new_reason is None
            ):
                new_status = "OPEN"

            review_key = self._review_key(review_id)
            candidate = self.config.model_copy(deep=True)
            updated = candidate.auth_reviews[review_key]
            updated.findings = findings
            updated.candidate_reason_code = new_reason
            updated.status = new_status
            self._commit(candidate)
            return self._review_view(
                self.config.auth_reviews[review_key], _denver_date(self._now())
            )
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def set_review_status(
        self,
        review_id: str,
        status: Literal["OPEN", "PENDING_INTERNAL_EVIDENCE", "READY_TO_DECIDE", "CLOSED"],
    ) -> dict:
        """Move an active review between local work statuses without exporting anything.

        READY_TO_DECIDE requires non-empty findings and a candidate reason code. DECIDED is set only
        by export_auth_decision and SUPERSEDED only by import_prior_auth_request.

        Args:
            review_id: Local review identifier from start_auth_review or list_auth_reviews.
            status: Target status: OPEN, PENDING_INTERNAL_EVIDENCE, READY_TO_DECIDE or CLOSED.

        Returns:
            The updated review with its status, findings, candidate_reason_code and sla_due_date, or
            an error object when the review is unknown, terminal or not yet ready to decide.
        """
        try:
            _as_str(review_id, "review_id")
            _as_str(status, "status")
            if status not in (
                "OPEN",
                "PENDING_INTERNAL_EVIDENCE",
                "READY_TO_DECIDE",
                "CLOSED",
            ):
                _refuse(
                    "invalid_status",
                    "status must be OPEN, PENDING_INTERNAL_EVIDENCE, READY_TO_DECIDE or CLOSED; "
                    "received %r." % (status,),
                    "status",
                )
            review = self._find_review(review_id)
            if review is None:
                _refuse(
                    "review_not_found",
                    "No review has review_id %r; use list_auth_reviews to find it." % (review_id,),
                    "review_id",
                )
            if review.status in TERMINAL_REVIEW_STATUSES:
                _refuse(
                    "review_locked",
                    "Review %s is %s and cannot be moved to %s." % (review_id, review.status, status),
                    "review_id",
                )
            if review.status == status:
                return self._review_view(review, _denver_date(self._now()))
            if status == "READY_TO_DECIDE" and (
                not review.findings.strip() or review.candidate_reason_code is None
            ):
                _refuse(
                    "review_not_ready",
                    "Review %s needs non-empty findings and a candidate_reason_code before "
                    "READY_TO_DECIDE; record them with record_review_finding first." % (review_id,),
                    "status",
                )
            review_key = self._review_key(review_id)
            candidate = self.config.model_copy(deep=True)
            candidate.auth_reviews[review_key].status = status
            self._commit(candidate)
            return self._review_view(
                self.config.auth_reviews[review_key], _denver_date(self._now())
            )
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_auth_reviews(
        self,
        review_id: Optional[str] = None,
        auth_request_id: Optional[str] = None,
        auth_request_version: Optional[int] = None,
        status: Optional[
            Literal[
                "OPEN",
                "PENDING_INTERNAL_EVIDENCE",
                "READY_TO_DECIDE",
                "DECIDED",
                "SUPERSEDED",
                "CLOSED",
            ]
        ] = None,
        overdue: Optional[bool] = None,
    ) -> dict:
        """List the review queue with findings, candidate reason, deadline and overdue flag.

        overdue is true only for OPEN, PENDING_INTERNAL_EVIDENCE or READY_TO_DECIDE reviews whose
        current America/Denver calendar date is strictly after sla_due_date; terminal reviews are
        never overdue.

        Args:
            review_id: Exact review identifier filter.
            auth_request_id: Exact request identifier filter.
            auth_request_version: Exact request version filter.
            status: Review status filter.
            overdue: When supplied, true returns only computed-overdue reviews and false the rest.

        Returns:
            An object with items (review fields plus overdue) sorted by earliest sla_due_date and
            total; an empty match returns items [].
        """
        try:
            if status is not None:
                _as_str(status, "status")
                if status not in (
                    "OPEN",
                    "PENDING_INTERNAL_EVIDENCE",
                    "READY_TO_DECIDE",
                    "DECIDED",
                    "SUPERSEDED",
                    "CLOSED",
                ):
                    _refuse(
                        "invalid_status",
                        "status must be OPEN, PENDING_INTERNAL_EVIDENCE, READY_TO_DECIDE, DECIDED, "
                        "SUPERSEDED or CLOSED; received %r." % (status,),
                        "status",
                    )
            today = _denver_date(self._now())
            rows = [self.config.auth_reviews[key] for key in sorted(self.config.auth_reviews)]
            if review_id is not None:
                rows = [r for r in rows if r.review_id == review_id]
            if auth_request_id is not None:
                rows = [r for r in rows if r.auth_request_id == auth_request_id]
            if auth_request_version is not None:
                version = _as_int(auth_request_version, "auth_request_version")
                rows = [r for r in rows if r.auth_request_version == version]
            if status is not None:
                rows = [r for r in rows if r.status == status]
            items = [self._review_view(r, today) for r in rows]
            if overdue is not None:
                wanted = bool(overdue)
                items = [item for item in items if item["overdue"] == wanted]
            items.sort(key=lambda item: (item["sla_due_date"], item["review_id"]))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------ export ------------------------------
    @tool
    def export_auth_decision(
        self,
        auth_request_id: str,
        auth_request_version: int,
        auth_decision_status: Literal["FINAL", "AMENDED", "WITHDRAWN"],
        decision_at: str,
        auth_decision_id: Optional[str] = None,
        decision: Optional[Literal["APPROVED", "PARTIAL", "DENIED"]] = None,
        approved_quantity: Optional[int] = None,
        approved_start_date: Optional[str] = None,
        approved_end_date: Optional[str] = None,
        decision_reason_code: Optional[str] = None,
    ) -> dict:
        """Export a reviewed determination as the flat Great Plains Advantage decision wire.

        FINAL opens a new auth_decision_id at version 1 and requires a READY_TO_DECIDE review for
        the same request version whose candidate reason matches. AMENDED and WITHDRAWN add the next
        version to an existing decision chain; a withdrawal copies the prior decision, approved
        values and reason code. Approved values must stay inside the request, the benefit quantity
        limit and maximum period, the network season and the member's coverage. Everything is
        validated before writing, so a refusal leaves state unchanged.

        Args:
            auth_request_id: Exact held request identifier cited by the decision.
            auth_request_version: Exact held request version cited by the decision.
            auth_decision_status: FINAL, AMENDED or WITHDRAWN.
            decision_at: UTC ISO 8601 timestamp, not after current_time and not before submitted_at.
            auth_decision_id: Existing decision identifier for AMENDED or WITHDRAWN; omit for FINAL.
            decision: APPROVED, PARTIAL or DENIED; required for FINAL and AMENDED, omitted for
                WITHDRAWN.
            approved_quantity: Approved whole units for APPROVED/PARTIAL; null or omitted for DENIED.
            approved_start_date: Approved start date (YYYY-MM-DD, America/Denver) for
                APPROVED/PARTIAL; null or omitted for DENIED.
            approved_end_date: Approved end date (YYYY-MM-DD, America/Denver) for APPROVED/PARTIAL;
                null or omitted for DENIED.
            decision_reason_code: Configured reason code from list_reference_data; required for
                FINAL and AMENDED, omitted for WITHDRAWN.

        Returns:
            Exactly the decision wire (network_id, auth_decision_id, auth_decision_version,
            auth_decision_status, cited request and order, payer_id, patient_reference, decision,
            approved values, decision_reason_code, decision_at, supersedes_version), or an error
            object with code, message and field.
        """
        try:
            return self._export_auth_decision(
                auth_request_id,
                auth_request_version,
                auth_decision_status,
                decision_at,
                auth_decision_id,
                decision,
                approved_quantity,
                approved_start_date,
                approved_end_date,
                decision_reason_code,
            )
        except _Refusal as refusal:
            return refusal.payload

    def _export_auth_decision(
        self,
        auth_request_id,
        auth_request_version,
        auth_decision_status,
        decision_at,
        auth_decision_id,
        decision,
        approved_quantity,
        approved_start_date,
        approved_end_date,
        decision_reason_code,
    ):
        _as_str(auth_request_id, "auth_request_id")
        version = _as_int(auth_request_version, "auth_request_version")
        if version < 1:
            _refuse(
                "invalid_auth_request_version",
                "auth_request_version must be at least 1; received %d." % (version,),
                "auth_request_version",
            )
        _as_str(auth_decision_status, "auth_decision_status")
        if auth_decision_status not in ("FINAL", "AMENDED", "WITHDRAWN"):
            _refuse(
                "invalid_auth_decision_status",
                "auth_decision_status must be FINAL, AMENDED or WITHDRAWN; received %r."
                % (auth_decision_status,),
                "auth_decision_status",
            )
        decided = _as_timestamp(decision_at, "decision_at")
        now = self._now()
        if decided > now:
            _refuse(
                "decision_at_in_future",
                "decision_at %s is after the console's current time %s; a decision cannot be "
                "timestamped in the future." % (decision_at, self.config.current_time),
                "decision_at",
            )
        plan = self._plan()
        review_to_close = None
        sequence = self.config.auth_decision_seq

        if auth_decision_status == "FINAL":
            if auth_decision_id is not None:
                _refuse(
                    "auth_decision_id_not_allowed",
                    "A FINAL decision opens a new auth_decision_id, so auth_decision_id must be "
                    "omitted; use AMENDED or WITHDRAWN to version decision %r." % (auth_decision_id,),
                    "auth_decision_id",
                )
            request = self._find_request(auth_request_id, version)
            if request is None:
                _refuse(
                    "request_not_found",
                    "No received auth request %s v%d is held; import it before deciding."
                    % (auth_request_id, version),
                    "auth_request_id",
                )
            if not request.is_current:
                _refuse(
                    "request_not_current",
                    "Auth request %s v%d is superseded; decide the current version or wait for the "
                    "supplier's next version." % (auth_request_id, version),
                    "auth_request_version",
                )
            if request.auth_request_status != "SUBMITTED":
                _refuse(
                    "request_withdrawn",
                    "Auth request %s v%d is WITHDRAWN; no FINAL decision may cite it."
                    % (auth_request_id, version),
                    "auth_request_version",
                )
            submitted = _as_timestamp(request.submitted_at, "submitted_at")
            if decided < submitted:
                _refuse(
                    "decision_before_submission",
                    "decision_at %s precedes submitted_at %s for auth request %s v%d."
                    % (decision_at, request.submitted_at, auth_request_id, version),
                    "decision_at",
                )
            if decision is None:
                _refuse(
                    "missing_decision",
                    "A FINAL decision requires decision APPROVED, PARTIAL or DENIED.",
                    "decision",
                )
            _as_str(decision, "decision")
            if decision not in ("APPROVED", "PARTIAL", "DENIED"):
                _refuse(
                    "invalid_decision",
                    "decision must be APPROVED, PARTIAL or DENIED; received %r." % (decision,),
                    "decision",
                )
            if decision_reason_code is None:
                _refuse(
                    "missing_decision_reason_code",
                    "A FINAL decision requires one decision_reason_code from list_reference_data.",
                    "decision_reason_code",
                )
            for key in sorted(self.config.auth_reviews):
                review = self.config.auth_reviews[key]
                if (
                    review.auth_request_id == auth_request_id
                    and review.auth_request_version == version
                    and review.status == "READY_TO_DECIDE"
                ):
                    review_to_close = review
                    break
            if review_to_close is None:
                _refuse(
                    "review_not_ready",
                    "No READY_TO_DECIDE review exists for auth request %s v%d; complete "
                    "start_auth_review, record_review_finding and set_review_status first."
                    % (auth_request_id, version),
                    "auth_request_id",
                )
            if not review_to_close.findings.strip():
                _refuse(
                    "review_findings_required",
                    "Review %s has no findings; record them with record_review_finding before "
                    "exporting." % (review_to_close.review_id,),
                    "findings",
                )
            if review_to_close.candidate_reason_code != decision_reason_code:
                _refuse(
                    "review_reason_mismatch",
                    "Review %s candidate_reason_code is %r but the export uses %r; align them with "
                    "record_review_finding."
                    % (
                        review_to_close.review_id,
                        review_to_close.candidate_reason_code,
                        decision_reason_code,
                    ),
                    "decision_reason_code",
                )
            live = None
            for row in self._current_decisions():
                if (
                    row.auth_request_id == auth_request_id
                    and row.auth_request_version == version
                    and row.auth_decision_status != "WITHDRAWN"
                ):
                    live = row
                    break
            if live is not None:
                _refuse(
                    "duplicate_active_decision",
                    "Decision %s v%d is already live for auth request %s v%d; export an AMENDED or "
                    "WITHDRAWN version under that auth_decision_id instead."
                    % (
                        live.auth_decision_id,
                        live.auth_decision_version,
                        auth_request_id,
                        version,
                    ),
                    "auth_request_id",
                )
            decision_id, sequence = self._next_id(
                DECISION_ID_PREFIX,
                [key.split(":")[0] for key in self.config.auth_decisions],
                self.config.auth_decision_seq,
            )
            new_version = 1
            supersedes = None
        else:
            if auth_decision_id is None:
                _refuse(
                    "missing_auth_decision_id",
                    "An %s version requires the existing auth_decision_id from list_auth_decisions."
                    % (auth_decision_status,),
                    "auth_decision_id",
                )
            _as_str(auth_decision_id, "auth_decision_id")
            rows = [d for d in self._decision_rows() if d.auth_decision_id == auth_decision_id]
            if not rows:
                _refuse(
                    "decision_not_found",
                    "No auth decision has auth_decision_id %r; a first determination must be "
                    "exported as FINAL." % (auth_decision_id,),
                    "auth_decision_id",
                )
            current = max(rows, key=lambda d: d.auth_decision_version)
            if current.auth_request_id != auth_request_id or current.auth_request_version != version:
                _refuse(
                    "request_mismatch",
                    "Decision %s v%d cites auth request %s v%d; an %s version must cite the same "
                    "request version (a replacement request version needs a new FINAL decision)."
                    % (
                        auth_decision_id,
                        current.auth_decision_version,
                        current.auth_request_id,
                        current.auth_request_version,
                        auth_decision_status,
                    ),
                    "auth_request_id",
                )
            request = self._find_request(auth_request_id, version)
            if request is None:
                _refuse(
                    "request_not_found",
                    "No received auth request %s v%d is held; the cited request version must remain "
                    "in history to version decision %s." % (auth_request_id, version, auth_decision_id),
                    "auth_request_id",
                )
            submitted = _as_timestamp(request.submitted_at, "submitted_at")
            if decided < submitted:
                _refuse(
                    "decision_before_submission",
                    "decision_at %s precedes submitted_at %s for auth request %s v%d."
                    % (decision_at, request.submitted_at, auth_request_id, version),
                    "decision_at",
                )
            prior_at = _as_timestamp(current.decision_at, "decision_at")
            if decided <= prior_at:
                _refuse(
                    "decision_at_not_after_prior",
                    "decision_at %s must be strictly later than version %d decision_at %s."
                    % (decision_at, current.auth_decision_version, current.decision_at),
                    "decision_at",
                )
            decision_id = current.auth_decision_id
            new_version = current.auth_decision_version + 1
            supersedes = current.auth_decision_version
            for row in self._current_decisions():
                if (
                    row.auth_decision_id != decision_id
                    and row.auth_decision_status != "WITHDRAWN"
                    and row.auth_request_id == auth_request_id
                    and row.auth_request_version == version
                ):
                    _refuse(
                        "duplicate_active_decision",
                        "Decision %s v%d is live for auth request %s v%d, so an %s version under "
                        "decision %s cannot be exported; at most one auth_decision_id may hold a "
                        "non-WITHDRAWN current version per auth request version. Withdraw decision "
                        "%s v%d first or amend decision %s v%d instead."
                        % (
                            row.auth_decision_id,
                            row.auth_decision_version,
                            auth_request_id,
                            version,
                            auth_decision_status,
                            decision_id,
                            row.auth_decision_id,
                            row.auth_decision_version,
                            row.auth_decision_id,
                            row.auth_decision_version,
                        ),
                        "auth_decision_id",
                    )
            if auth_decision_status == "AMENDED":
                if not request.is_current:
                    _refuse(
                        "request_not_current",
                        "Auth request %s v%d is superseded; a replacement request version needs a new "
                        "FINAL decision rather than an AMENDED version."
                        % (auth_request_id, version),
                        "auth_request_version",
                    )
                if request.auth_request_status != "SUBMITTED":
                    _refuse(
                        "request_withdrawn",
                        "Auth request %s v%d is WITHDRAWN; only a WITHDRAWN decision version may cite "
                        "it now." % (auth_request_id, version),
                        "auth_request_version",
                    )
                if decision is None:
                    _refuse(
                        "missing_decision",
                        "An AMENDED decision requires decision APPROVED, PARTIAL or DENIED.",
                        "decision",
                    )
                _as_str(decision, "decision")
                if decision not in ("APPROVED", "PARTIAL", "DENIED"):
                    _refuse(
                        "invalid_decision",
                        "decision must be APPROVED, PARTIAL or DENIED; received %r." % (decision,),
                        "decision",
                    )
                if decision_reason_code is None:
                    _refuse(
                        "missing_decision_reason_code",
                        "An AMENDED decision requires one decision_reason_code from "
                        "list_reference_data.",
                        "decision_reason_code",
                    )
            else:
                for name, value in (
                    ("decision", decision),
                    ("approved_quantity", approved_quantity),
                    ("approved_start_date", approved_start_date),
                    ("approved_end_date", approved_end_date),
                    ("decision_reason_code", decision_reason_code),
                ):
                    if value is not None:
                        _refuse(
                            "field_not_allowed",
                            "A WITHDRAWN version copies decision %s, the approved values and "
                            "decision_reason_code from version %d, so %s must be omitted."
                            % (current.decision, current.auth_decision_version, name),
                            name,
                        )

        if auth_decision_status == "WITHDRAWN":
            current = self._find_decision(decision_id)
            final_decision = current.decision
            final_quantity = current.approved_quantity
            final_start = current.approved_start_date
            final_end = current.approved_end_date
            final_reason = current.decision_reason_code
        elif decision in ("APPROVED", "PARTIAL"):
            final_quantity, final_start, final_end = self._validate_approval(
                request,
                plan,
                decision,
                approved_quantity,
                approved_start_date,
                approved_end_date,
                decision_reason_code,
            )
            final_decision = decision
            final_reason = decision_reason_code
        else:
            self._validate_denial(
                request,
                decision,
                approved_quantity,
                approved_start_date,
                approved_end_date,
                decision_reason_code,
            )
            final_decision = decision
            final_quantity = None
            final_start = None
            final_end = None
            final_reason = decision_reason_code

        record = AuthDecision(
            network_id=NETWORK_ID,
            auth_decision_id=decision_id,
            auth_decision_version=new_version,
            auth_decision_status=auth_decision_status,
            auth_request_id=request.auth_request_id,
            auth_request_version=request.auth_request_version,
            order_id=request.order_id,
            order_version=request.order_version,
            payer_id=request.payer_id,
            patient_reference=request.patient_reference,
            decision=final_decision,
            approved_quantity=final_quantity,
            approved_start_date=final_start,
            approved_end_date=final_end,
            decision_reason_code=final_reason,
            decision_at=_to_utc_string(decided),
            supersedes_version=supersedes,
            exported_at=_to_utc_string(now),
            is_current=True,
        )

        candidate = self.config.model_copy(deep=True)
        for key, row in candidate.auth_decisions.items():
            if row.auth_decision_id == decision_id and row.is_current:
                row.is_current = False
        candidate.auth_decisions["%s:%d" % (decision_id, new_version)] = record
        if new_version == 1:
            candidate.auth_decision_seq = sequence
        if review_to_close is not None:
            candidate.auth_reviews[self._review_key(review_to_close.review_id)].status = "DECIDED"
        self._commit(candidate)
        return self._wire_decision(
            self.config.auth_decisions["%s:%d" % (decision_id, new_version)]
        )


DATABASE_SCHEMA = [
    Plan,
    EquipmentBenefit,
    DecisionReasonCode,
    PlanMember,
    ReceivedPriorAuthRequest,
    AuthReview,
    AuthDecision,
    MainModel,
]

TOOL_CLASS = GreatPlainsAdvantage
