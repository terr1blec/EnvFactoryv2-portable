from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

import math

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Shared vocabulary (fixed by the ecosystem brief)
# ---------------------------------------------------------------------------

SEVERITY_DESCRIPTIONS: Dict[str, str] = {
    "SEV-1": "platform-wide outage or critical business impact",
    "SEV-2": "major function impaired",
    "SEV-3": "degraded or limited impact",
    "SEV-4": "question or cosmetic issue",
}
COMPONENT_CODES = ("object-storage", "compute", "api-gateway", "identity", "reporting")
PLAN_IDS = ("PLAN-CORE", "PLAN-BUSINESS", "PLAN-MISSION")
OUTCOMES = ("APPROVED", "PARTIAL", "DENIED")
REASON_CODES = (
    "SLA_RESPONSE_BREACH",
    "SLA_AVAILABILITY_BREACH",
    "GOODWILL",
    "NO_BREACH",
    "OUT_OF_SCOPE",
)
REQUEST_STATUSES = ("SUBMITTED", "WITHDRAWN")
RECIPIENTS = ("HarborDesk", "Ledgerline")

CENT = Decimal("0.01")
INITIAL_TIME = "2026-09-14T13:00:00+00:00"

SeverityCode = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
ComponentCode = Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
PlanCode = Literal["PLAN-CORE", "PLAN-BUSINESS", "PLAN-MISSION"]
ReasonCode = Literal[
    "SLA_RESPONSE_BREACH",
    "SLA_AVAILABILITY_BREACH",
    "GOODWILL",
    "NO_BREACH",
    "OUT_OF_SCOPE",
]
OutcomeCode = Literal["APPROVED", "PARTIAL", "DENIED"]
RecipientName = Literal["HarborDesk", "Ledgerline"]
RequestStatus = Literal["SUBMITTED", "WITHDRAWN"]


class ToolRefusal(Exception):
    """A controlled refusal that leaves the complete state unchanged."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


# ---------------------------------------------------------------------------
# Instant helpers
# ---------------------------------------------------------------------------


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise ToolRefusal(
            "INVALID_INSTANT",
            field + " must be a timezone-aware ISO 8601 instant string such as 2026-09-14T12:20:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolRefusal(
            "INVALID_INSTANT",
            field + " must be an ISO 8601 instant such as 2026-09-14T12:20:00Z or 2026-09-14T08:20:00-04:00.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ToolRefusal(
            "INVALID_INSTANT",
            field + " must include a timezone offset (Z or a UTC offset); naive values are refused.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_instant(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _elapsed_minutes(opened_at: str, resolved_at: str) -> int:
    start = _parse_instant(opened_at, "opened_at")
    end = _parse_instant(resolved_at, "resolved_at")
    delta = end - start
    micros = (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds
    if micros <= 0:
        return 0
    return -(-micros // 60000000)


# ---------------------------------------------------------------------------
# Input contract helpers
# ---------------------------------------------------------------------------


def _require_str(value, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise ToolRefusal("INVALID_STRING", field + " must be a string.", field)
    if not allow_blank and not value.strip():
        raise ToolRefusal("INVALID_STRING", field + " must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None, code: str = "INVALID_INTEGER") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal(code, field + " must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        raise ToolRefusal(code, field + " must be at least " + str(minimum) + ".", field)
    return value


def _require_choice(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ToolRefusal(
            "INVALID_VALUE",
            field + " must be one of " + ", ".join(allowed) + "; got " + repr(value) + ".",
            field,
        )
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolRefusal("INVALID_STRING", field + " must be a string or null.", field)
    return value


def _flag(value, field: str, default: bool) -> bool:
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ToolRefusal("INVALID_BOOLEAN", field + " must be a JSON boolean.", field)
    return value


def _decimal_amount(value) -> Decimal:
    field = "credit_amount"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ToolRefusal(
            "INVALID_AMOUNT",
            "credit_amount must be a JSON number of USD with at most two decimal places, e.g. 1840.00.",
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise ToolRefusal("INVALID_AMOUNT", "credit_amount must be a finite USD number.", field)
    amount = Decimal(str(value))
    if amount < 0:
        raise ToolRefusal("INVALID_AMOUNT", "credit_amount must be zero or positive USD.", field)
    try:
        quantized = amount.quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ToolRefusal(
            "INVALID_AMOUNT",
            "credit_amount is out of the supported range; supply a USD amount below 1,000,000.00.",
            field,
        )
    if quantized != amount:
        raise ToolRefusal(
            "INVALID_AMOUNT",
            "credit_amount " + str(value) + " has more than two decimal places; supply a USD amount quantized to 0.01.",
            field,
        )
    if quantized >= Decimal("1000000"):
        raise ToolRefusal("INVALID_AMOUNT", "credit_amount must be below 1,000,000.00 USD.", field)
    return quantized


def _stored_amount(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _opt_int(value) -> Optional[int]:
    return None if value is None else int(value)


def _review_key(review_request_id: str, request_version: int) -> str:
    return review_request_id + ":v" + str(request_version)


def _decision_key(decision_id: str, decision_version: int) -> str:
    return decision_id + ":v" + str(decision_version)


def _dispatch_key(decision_id: str, decision_version: int, recipient: str) -> str:
    return decision_id + ":v" + str(decision_version) + ":" + recipient


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ReceivedCommitmentReview(BaseModel):
    """Immutable local copy of one HarborDesk commitment-review wire version."""

    review_request_id: str = Field(description="Stable HarborDesk review-request identifier from the producer wire.")
    request_version: int = Field(
        description="Positive version number supplied by HarborDesk; the highest version is current.",
        ge=1,
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately prior request_version.",
    )
    request_status: RequestStatus = Field(
        default="SUBMITTED",
        description="SUBMITTED while the claim is live, WITHDRAWN when HarborDesk retracts it.",
    )
    case_id: str = Field(description="HarborDesk case identifier; immutable across versions of this request.")
    account_id: str = Field(description="Shared customer account identifier; immutable across versions of this request.")
    plan_id: PlanCode = Field(description="Assigned support plan identifier used to resolve the response target.")
    severity: SeverityCode = Field(description="Shared severity code: SEV-1, SEV-2, SEV-3 or SEV-4.")
    component: ComponentCode = Field(description="Shared component code; immutable across versions of this request.")
    opened_at: str = Field(description="Timezone-aware ISO 8601 instant when the case opened.")
    resolved_at: str = Field(description="Timezone-aware ISO 8601 instant when the case resolved.")
    incident_id: Optional[str] = Field(
        default=None,
        description="Nullable Watchtower incident cross-reference; null when the case is not linked to an incident.",
    )
    customer_impact: str = Field(description="HarborDesk's customer-impact narrative.")
    requested_at: str = Field(description="Timezone-aware ISO 8601 instant when HarborDesk requested review.")

    @field_validator("opened_at", "resolved_at", "requested_at")
    @classmethod
    def _instants(cls, value: str) -> str:
        return _fmt_instant(_parse_instant(value, "instant"))


class CreditDecision(BaseModel):
    """One version of Covenant's adjudication; a decision authorizes but does not apply a credit."""

    decision_id: str = Field(description="Covenant-assigned business identifier formatted CRD-2026-NNNN.")
    decision_version: int = Field(description="Positive version number; the highest version is current.", ge=1)
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null on version 1; otherwise the immediately prior decision_version.",
    )
    review_request_id: str = Field(description="Stable identifier of the reviewed HarborDesk review request.")
    review_request_version: int = Field(
        description="Exact request_version adjudicated; a later request version never changes it retroactively.",
        ge=1,
    )
    case_id: str = Field(description="Case identifier copied from the reviewed request version.")
    account_id: str = Field(description="Shared customer account identifier copied from the reviewed request version.")
    outcome: OutcomeCode = Field(description="APPROVED, PARTIAL or DENIED.")
    credit_amount: float = Field(
        description="Decimal USD amount quantized to two places: 0.00 for DENIED, a reduced amount for PARTIAL.",
        ge=0.0,
    )
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    sla_target_minutes: Optional[int] = Field(
        default=None,
        description=(
            "Response target resolved from plan_id and severity; null when the cited review's plan/severity has no "
            "reference target and the version is an administrative OUT_OF_SCOPE denial."
        ),
        ge=0,
    )
    actual_minutes: int = Field(description="Ceiling of elapsed minutes between opened_at and resolved_at.", ge=0)
    reason_code: ReasonCode = Field(description="SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH or OUT_OF_SCOPE.")
    decided_at: str = Field(description="Timezone-aware ISO 8601 instant of this decision version.")

    @field_validator("credit_amount")
    @classmethod
    def _two_places(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("credit_amount must be a finite non-negative USD amount")
        if Decimal(str(value)) != Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP):
            raise ValueError("credit_amount must be quantized to two decimal places")
        return float(Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP))

    @field_validator("decided_at")
    @classmethod
    def _decided_instant(cls, value: str) -> str:
        return _fmt_instant(_parse_instant(value, "decided_at"))


class ReviewFinding(BaseModel):
    """Local audit basis for a decision version; never appears on the credit-decision wire."""

    decision_id: str = Field(description="CreditDecision business identifier this finding supports.")
    decision_version: int = Field(description="Exact CreditDecision version this finding supports.", ge=1)
    monthly_charge_usd: Optional[float] = Field(
        default=None,
        description=(
            "Covenant-local monthly service charge used for the credit calculation; null when no account charge "
            "reference exists for an administrative OUT_OF_SCOPE denial."
        ),
        ge=0.0,
    )
    credit_rate_percent: float = Field(description="Schedule rate applied, 10.00 or 0.00.", ge=0.0)
    full_credit_amount: float = Field(description="Full scheduled credit in USD before any PARTIAL reduction.", ge=0.0)
    partial_rationale: Optional[str] = Field(
        default=None,
        description="Null unless the outcome is PARTIAL, where the reduction rationale is required.",
    )
    event_time_correction_reason: Optional[str] = Field(
        default=None,
        description="Null unless a correction changed decided_at on the same cited review_request_version.",
    )

    @field_validator("monthly_charge_usd", "full_credit_amount")
    @classmethod
    def _money(cls, value: Optional[float]) -> Optional[float]:
        if value is None:
            return None
        if not math.isfinite(value) or value < 0:
            raise ValueError("money fields must be finite non-negative USD amounts")
        return float(Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP))

    @field_validator("credit_rate_percent")
    @classmethod
    def _rate(cls, value: float) -> float:
        if not math.isfinite(value) or value < 0:
            raise ValueError("credit_rate_percent must be a finite non-negative percentage")
        return float(value)


class PlanSlaReference(BaseModel):
    """Covenant-owned plan reference row: response targets and monthly availability commitment."""

    plan_id: PlanCode = Field(description="PLAN-CORE, PLAN-BUSINESS or PLAN-MISSION.")
    name: str = Field(description="Core Support, Business Support or Mission Critical.")
    coverage: str = Field(description="8x5 or 24x7 coverage label; response elapsed time is not prorated.")
    response_targets_minutes: Dict[str, int] = Field(
        default_factory=dict,
        description="Map from severity code to response-target minutes; only SEV-2 is a shared fixed value.",
    )
    monthly_availability_commitment_percent: float = Field(
        description="Monthly availability commitment percentage: 99.9, 99.95 or 99.99.",
        ge=0.0,
        le=100.0,
    )

    @field_validator("response_targets_minutes")
    @classmethod
    def _targets(cls, value: Dict[str, int]) -> Dict[str, int]:
        for key, minutes in value.items():
            if key not in SEVERITY_DESCRIPTIONS:
                raise ValueError("response_targets_minutes keys must be shared severity codes: " + ", ".join(SEVERITY_DESCRIPTIONS))
            if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0:
                raise ValueError("response_targets_minutes values must be non-negative integers of minutes")
        return value


class AccountReference(BaseModel):
    """Covenant-local account label and monthly charge used for display and credit calculation."""

    account_id: str = Field(description="Shared customer account identifier.")
    account_name: str = Field(description="Display name for the shared account.")
    monthly_charge_usd: float = Field(
        description="Covenant-local monthly service charge in USD used only to calculate credits.",
        ge=0.0,
    )


class CreditSchedule(BaseModel):
    """Covenant-local rate row converting a response breach or goodwill cap into a full USD credit."""

    schedule_code: str = Field(description="RESPONSE_BREACH_10 or GOODWILL_CAP_10.")
    obligation: Literal["RESPONSE", "GOODWILL"] = Field(description="RESPONSE or GOODWILL.")
    rate_percent: float = Field(description="Percentage of monthly_charge_usd applied by this row.", ge=0.0, le=100.0)


class DecisionDispatch(BaseModel):
    """Per-recipient export record for one exact decision version."""

    decision_id: str = Field(description="Exported CreditDecision identifier.")
    decision_version: int = Field(description="Exact exported CreditDecision version.", ge=1)
    recipient: RecipientName = Field(description="HarborDesk or Ledgerline.")
    last_sent_at: str = Field(description="Timezone-aware ISO 8601 instant of the most recent export of this version.")

    @field_validator("last_sent_at")
    @classmethod
    def _sent_instant(cls, value: str) -> str:
        return _fmt_instant(_parse_instant(value, "last_sent_at"))


def _default_plans() -> Dict[str, PlanSlaReference]:
    return {
        "PLAN-CORE": PlanSlaReference(
            plan_id="PLAN-CORE",
            name="Core Support",
            coverage="8x5",
            response_targets_minutes={"SEV-2": 480},
            monthly_availability_commitment_percent=99.9,
        ),
        "PLAN-BUSINESS": PlanSlaReference(
            plan_id="PLAN-BUSINESS",
            name="Business Support",
            coverage="24x7",
            response_targets_minutes={"SEV-2": 240},
            monthly_availability_commitment_percent=99.95,
        ),
        "PLAN-MISSION": PlanSlaReference(
            plan_id="PLAN-MISSION",
            name="Mission Critical",
            coverage="24x7",
            response_targets_minutes={"SEV-2": 60},
            monthly_availability_commitment_percent=99.99,
        ),
    }


def _default_accounts() -> Dict[str, AccountReference]:
    rows = [
        AccountReference(account_id="ACCT-1001", account_name="Casco Bay Health", monthly_charge_usd=24800.0),
        AccountReference(account_id="ACCT-1002", account_name="Kestrel Freight", monthly_charge_usd=12600.0),
        AccountReference(account_id="ACCT-1003", account_name="North Atlantic Title", monthly_charge_usd=9200.0),
        AccountReference(account_id="ACCT-1004", account_name="Pine State Utilities", monthly_charge_usd=18400.0),
        AccountReference(account_id="ACCT-1005", account_name="Breakwater Analytics", monthly_charge_usd=32000.0),
    ]
    return {row.account_id: row for row in rows}


def _default_credit_schedules() -> Dict[str, CreditSchedule]:
    rows = [
        CreditSchedule(schedule_code="RESPONSE_BREACH_10", obligation="RESPONSE", rate_percent=10.0),
        CreditSchedule(schedule_code="GOODWILL_CAP_10", obligation="GOODWILL", rate_percent=10.0),
    ]
    return {row.schedule_code: row for row in rows}


class CovenantModel(BaseModel):
    """Complete Covenant state: reference rows, received review versions and issued decisions."""

    current_time: str = Field(
        default=INITIAL_TIME,
        description="Authoritative ISO 8601 instant used to stamp newly created records.",
    )
    decision_seq: int = Field(
        default=56,
        description="Next numeric suffix for a CRD-2026-NNNN decision identifier.",
        ge=1,
    )
    plans: Dict[str, PlanSlaReference] = Field(
        default_factory=_default_plans,
        description="Plan and SLA reference rows keyed by plan_id.",
    )
    accounts: Dict[str, AccountReference] = Field(
        default_factory=_default_accounts,
        description="Account label and monthly-charge rows keyed by account_id.",
    )
    credit_schedules: Dict[str, CreditSchedule] = Field(
        default_factory=_default_credit_schedules,
        description="Credit schedule rate rows keyed by schedule_code.",
    )
    received_reviews: Dict[str, ReceivedCommitmentReview] = Field(
        default_factory=dict,
        description="Received HarborDesk review versions keyed by review_request_id plus request_version.",
    )
    credit_decisions: Dict[str, CreditDecision] = Field(
        default_factory=dict,
        description="Issued decision versions keyed by decision_id plus decision_version.",
    )
    review_findings: Dict[str, ReviewFinding] = Field(
        default_factory=dict,
        description="Local review findings keyed by decision_id plus decision_version.",
    )
    decision_dispatch: Dict[str, DecisionDispatch] = Field(
        default_factory=dict,
        description="Per-recipient export rows keyed by decision_id, decision_version and recipient.",
    )


DATABASE_SCHEMA = [
    ReceivedCommitmentReview,
    CreditDecision,
    ReviewFinding,
    PlanSlaReference,
    AccountReference,
    CreditSchedule,
    DecisionDispatch,
    CovenantModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/plans",
        "/accounts",
        "/credit_schedules",
        "/received_reviews",
        "/credit_decisions",
        "/review_findings",
        "/decision_dispatch",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/decision_seq",
        "/received_reviews/*/review_request_id",
        "/received_reviews/*/request_version",
        "/credit_decisions/*/decision_id",
        "/credit_decisions/*/decision_version",
        "/credit_decisions/*/supersedes_version",
        "/review_findings/*/decision_id",
        "/review_findings/*/decision_version",
    ],
    "collections": {
        "/plans": {"key": "plan_id"},
        "/accounts": {"key": "account_id"},
        "/credit_schedules": {"key": "schedule_code"},
    },
}


def _row_dict(row) -> dict:
    if isinstance(row, dict):
        return row
    return row.model_dump()


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored fixtures that break version chains, cross-record links or credit totals."""

    before_reviews = {k: _row_dict(v) for k, v in (before.get("received_reviews") or {}).items()}
    after_reviews = {k: _row_dict(v) for k, v in (after.get("received_reviews") or {}).items()}
    for key, row in before_reviews.items():
        if after_reviews.get(key) != row:
            raise ValueError(
                "received_reviews[" + key + "] is an already received review version and cannot be changed or removed; "
                "author a later request_version with supersedes_version=" + str(row.get("request_version")) + "."
            )
    grouped: Dict[str, List[dict]] = {}
    for row in after_reviews.values():
        grouped.setdefault(row["review_request_id"], []).append(row)
    for review_request_id, rows in grouped.items():
        rows.sort(key=lambda item: item["request_version"])
        for row in rows:
            version = row["request_version"]
            prior = row.get("supersedes_version")
            if version == 1 and prior is not None:
                raise ValueError(
                    "received_reviews[" + review_request_id + "] version 1 field 'supersedes_version' must be null, got "
                    + repr(prior) + "."
                )
            if version > 1:
                if prior != version - 1:
                    raise ValueError(
                        "received_reviews[" + review_request_id + "] version " + str(version) + " field 'supersedes_version' must be "
                        + str(version - 1) + ", got " + repr(prior) + "."
                    )
                if not any(item["request_version"] == version - 1 for item in rows):
                    raise ValueError(
                        "received_reviews[" + review_request_id + "] version " + str(version) + " requires predecessor version "
                        + str(version - 1) + " to exist."
                    )
        first = rows[0]
        for row in rows:
            for field in ("case_id", "account_id", "component"):
                if row[field] != first[field]:
                    raise ValueError(
                        "received_reviews[" + review_request_id + "] version " + str(row["request_version"]) + " field '"
                        + field + "' is " + repr(row[field]) + " but version " + str(first["request_version"]) + " has "
                        + repr(first[field]) + "; withdraw the request and author a new review_request_id instead."
                    )

    before_decisions = {k: _row_dict(v) for k, v in (before.get("credit_decisions") or {}).items()}
    after_decisions = {k: _row_dict(v) for k, v in (after.get("credit_decisions") or {}).items()}
    for key, row in before_decisions.items():
        if after_decisions.get(key) != row:
            raise ValueError(
                "credit_decisions[" + key + "] is a committed decision version and cannot be changed or removed; "
                "author decision_version=" + str(int(row.get("decision_version", 0)) + 1) + " with supersedes_version="
                + str(row.get("decision_version")) + "."
            )
    findings = {k: _row_dict(v) for k, v in (after.get("review_findings") or {}).items()}
    grouped_decisions: Dict[str, List[dict]] = {}
    for row in after_decisions.values():
        grouped_decisions.setdefault(row["decision_id"], []).append(row)
    for decision_id, rows in grouped_decisions.items():
        rows.sort(key=lambda item: item["decision_version"])
        for row in rows:
            version = row["decision_version"]
            prior = row.get("supersedes_version")
            if version == 1 and prior is not None:
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version 1 field 'supersedes_version' must be null, got " + repr(prior) + "."
                )
            if version > 1:
                if prior != version - 1:
                    raise ValueError(
                        "credit_decisions[" + decision_id + "] version " + str(version) + " field 'supersedes_version' must be "
                        + str(version - 1) + ", got " + repr(prior) + "."
                    )
                if not any(item["decision_version"] == version - 1 for item in rows):
                    raise ValueError(
                        "credit_decisions[" + decision_id + "] version " + str(version) + " requires predecessor version "
                        + str(version - 1) + " to exist."
                    )
            cited_key = _review_key(row["review_request_id"], row["review_request_version"])
            cited = after_reviews.get(cited_key)
            if cited is None:
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version " + str(version) + " field 'review_request_version' cites "
                    + cited_key + " which no received review version provides."
                )
            for field in ("case_id", "account_id"):
                if row[field] != cited[field]:
                    raise ValueError(
                        "credit_decisions[" + decision_id + "] version " + str(version) + " field '" + field + "' is "
                        + repr(row[field]) + " but the cited review " + cited_key + " has " + repr(cited[field]) + "."
                    )
            finding = findings.get(_decision_key(decision_id, version))
            if finding is None:
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version " + str(version)
                    + " requires a review_findings row keyed " + _decision_key(decision_id, version) + "."
                )
            raw_full = finding.get("full_credit_amount")
            full = Decimal("0") if raw_full is None else Decimal(str(raw_full))
            amount = Decimal(str(row["credit_amount"]))
            outcome = row["outcome"]
            if raw_full is None and outcome != "DENIED":
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version " + str(version) + " field 'outcome' is "
                    + repr(outcome) + " but its review_findings row has no full_credit_amount; only DENIED at 0.0 is "
                    "valid without a reference charge."
                )
            if outcome == "DENIED" and amount != 0:
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version " + str(version) + " field 'credit_amount' must be 0.0 "
                    "for outcome DENIED, got " + str(amount) + "."
                )
            if outcome == "APPROVED" and amount != full:
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version " + str(version) + " field 'credit_amount' must equal the "
                    "scheduled full credit " + str(full) + " for outcome APPROVED, got " + str(amount) + "."
                )
            if outcome == "PARTIAL" and not (Decimal("0") < amount < full):
                raise ValueError(
                    "credit_decisions[" + decision_id + "] version " + str(version) + " field 'credit_amount' must be strictly "
                    "between 0.0 and the full credit " + str(full) + " for outcome PARTIAL, got " + str(amount) + "."
                )

    for key, row in {k: _row_dict(v) for k, v in (after.get("review_findings") or {}).items()}.items():
        if _decision_key(row["decision_id"], row["decision_version"]) not in after_decisions:
            raise ValueError(
                "review_findings[" + key + "] references decision " + row["decision_id"] + " version "
                + str(row["decision_version"]) + " which does not exist."
            )
    for key, row in {k: _row_dict(v) for k, v in (after.get("decision_dispatch") or {}).items()}.items():
        if _decision_key(row["decision_id"], row["decision_version"]) not in after_decisions:
            raise ValueError(
                "decision_dispatch[" + key + "] references decision " + row["decision_id"] + " version "
                + str(row["decision_version"]) + " which does not exist."
            )


class Covenant:
    """HarborCloud's service-commitment desk for the 2026 Q3 support cycle."""

    def __init__(self, config: dict):
        self.config = CovenantModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _review_versions(self, review_request_id: str) -> List[ReceivedCommitmentReview]:
        rows = [r for r in self.config.received_reviews.values() if r.review_request_id == review_request_id]
        rows.sort(key=lambda r: r.request_version)
        return rows

    def _current_review(self, review_request_id: str) -> Optional[ReceivedCommitmentReview]:
        rows = self._review_versions(review_request_id)
        return rows[-1] if rows else None

    def _decision_versions(self, decision_id: str) -> List[CreditDecision]:
        rows = [d for d in self.config.credit_decisions.values() if d.decision_id == decision_id]
        rows.sort(key=lambda d: d.decision_version)
        return rows

    def _decisions_for_review(self, review_request_id: str) -> List[CreditDecision]:
        rows = [d for d in self.config.credit_decisions.values() if d.review_request_id == review_request_id]
        rows.sort(key=lambda d: (d.decision_id, d.decision_version))
        return rows

    def _rate_decimal(self, schedule_code: str) -> Optional[Decimal]:
        row = self.config.credit_schedules.get(schedule_code)
        if row is None:
            return None
        return Decimal(str(row.rate_percent))

    def _fail_eval(self, evaluation: dict, code: str, message: str) -> dict:
        evaluation["adjudicable"] = False
        evaluation["refusal_code"] = code
        evaluation["refusal_message"] = message
        return evaluation

    def _evaluate(self, row: ReceivedCommitmentReview, reason_code: str, withdrawn: bool, decision_exists: bool) -> dict:
        plan = self.config.plans.get(row.plan_id)
        account = self.config.accounts.get(row.account_id)
        actual = _elapsed_minutes(row.opened_at, row.resolved_at)
        evaluation = {
            "review_request_id": row.review_request_id,
            "review_request_version": row.request_version,
            "plan_id": row.plan_id,
            "severity": row.severity,
            "account_id": row.account_id,
            "sla_target_minutes": None,
            "actual_minutes": actual,
            "response_breach": None,
            "reason_code": reason_code,
            "adjudicable": False,
            "refusal_code": None,
            "refusal_message": None,
            "monthly_charge_usd": None,
            "credit_rate_percent": None,
            "full_credit_amount": None,
            "allowed_outcomes": [],
            "partial_credit_min_exclusive": None,
            "partial_credit_max_exclusive": None,
            "partial_rationale_required": False,
        }
        if withdrawn:
            if not decision_exists:
                return self._fail_eval(
                    evaluation,
                    "REVIEW_WITHDRAWN",
                    "Review request " + row.review_request_id + " version " + str(row.request_version)
                    + " is WITHDRAWN and no decision exists, so no decision may be created for it.",
                )
            if reason_code != "OUT_OF_SCOPE":
                return self._fail_eval(
                    evaluation,
                    "REVIEW_WITHDRAWN",
                    "Review request " + row.review_request_id
                    + " is WITHDRAWN; the current decision version must be DENIED with OUT_OF_SCOPE and credit_amount 0.00.",
                )
            target = None
            if plan is not None:
                target = plan.response_targets_minutes.get(row.severity)
            evaluation["sla_target_minutes"] = target
            evaluation["response_breach"] = None if target is None else actual > target
            evaluation["monthly_charge_usd"] = None if account is None else account.monthly_charge_usd
            evaluation["credit_rate_percent"] = 0.0
            evaluation["full_credit_amount"] = 0.0
            evaluation["allowed_outcomes"] = ["DENIED"]
            evaluation["adjudicable"] = True
            return evaluation
        if plan is None:
            return self._fail_eval(
                evaluation,
                "MISSING_PLAN_REFERENCE",
                "Plan " + row.plan_id + " has no plan/SLA reference row in Covenant; available plans are "
                + ", ".join(sorted(self.config.plans)) + ".",
            )
        target = plan.response_targets_minutes.get(row.severity)
        if target is None:
            return self._fail_eval(
                evaluation,
                "MISSING_SEVERITY_TARGET",
                "Plan " + row.plan_id + " has no response target for severity " + row.severity
                + "; Covenant reference rows define only the SEV-2 response target.",
            )
        evaluation["sla_target_minutes"] = target
        evaluation["response_breach"] = actual > target
        if account is None:
            return self._fail_eval(
                evaluation,
                "MISSING_ACCOUNT_CHARGE",
                "Account " + row.account_id + " has no monthly_charge_usd reference row in Covenant; a credit amount cannot be derived.",
            )
        evaluation["monthly_charge_usd"] = account.monthly_charge_usd
        if reason_code == "SLA_AVAILABILITY_BREACH":
            return self._fail_eval(
                evaluation,
                "UNADJUDICABLE_AVAILABILITY",
                "SLA_AVAILABILITY_BREACH cannot be adjudicated: the commitment-review wire carries no downtime_minutes evidence.",
            )

        breach = evaluation["response_breach"]
        if reason_code == "SLA_RESPONSE_BREACH":
            if not breach:
                return self._fail_eval(
                    evaluation,
                    "REASON_INCONSISTENT",
                    "SLA_RESPONSE_BREACH requires actual_minutes above the plan target, but actual " + str(actual)
                    + " is at or below the target " + str(target) + "; a compliant response supports NO_BREACH only.",
                )
            rate = self._rate_decimal("RESPONSE_BREACH_10")
            if rate is None:
                return self._fail_eval(
                    evaluation,
                    "MISSING_CREDIT_SCHEDULE",
                    "Credit schedule row RESPONSE_BREACH_10 is missing from Covenant reference data.",
                )
            outcomes = ["APPROVED", "PARTIAL"]
        elif reason_code == "GOODWILL":
            if breach:
                return self._fail_eval(
                    evaluation,
                    "REASON_INCONSISTENT",
                    "GOODWILL is available only when actual_minutes is at or below the plan target, but actual " + str(actual)
                    + " exceeds the target " + str(target) + "; a measured breach must use SLA_RESPONSE_BREACH.",
                )
            rate = self._rate_decimal("GOODWILL_CAP_10")
            if rate is None:
                return self._fail_eval(
                    evaluation,
                    "MISSING_CREDIT_SCHEDULE",
                    "Credit schedule row GOODWILL_CAP_10 is missing from Covenant reference data.",
                )
            outcomes = ["APPROVED", "PARTIAL", "DENIED"]
        elif reason_code == "NO_BREACH":
            if breach:
                return self._fail_eval(
                    evaluation,
                    "REASON_INCONSISTENT",
                    "NO_BREACH requires actual_minutes at or below the plan target, but actual " + str(actual)
                    + " exceeds the target " + str(target) + "; use SLA_RESPONSE_BREACH.",
                )
            rate = Decimal("0")
            outcomes = ["DENIED"]
        elif reason_code == "OUT_OF_SCOPE":
            rate = Decimal("0")
            outcomes = ["DENIED"]
        else:
            return self._fail_eval(
                evaluation,
                "INVALID_VALUE",
                "reason_code must be one of " + ", ".join(REASON_CODES) + ".",
            )

        full = (Decimal(str(account.monthly_charge_usd)) * rate / Decimal(100)).quantize(CENT, rounding=ROUND_HALF_UP)
        evaluation["credit_rate_percent"] = float(rate)
        evaluation["full_credit_amount"] = float(full)
        evaluation["allowed_outcomes"] = outcomes
        evaluation["adjudicable"] = True
        if "PARTIAL" in outcomes:
            evaluation["partial_credit_min_exclusive"] = 0.0
            evaluation["partial_credit_max_exclusive"] = float(full)
            evaluation["partial_rationale_required"] = True
        return evaluation

    def _validate_choice(self, evaluation: dict, outcome: str, amount: Decimal, rationale: Optional[str]) -> None:
        if not evaluation["adjudicable"]:
            code = evaluation["refusal_code"] or "NOT_ADJUDICABLE"
            raise ToolRefusal(code, evaluation["refusal_message"] or "The proposed reason is not adjudicable.", "reason_code")
        allowed = evaluation["allowed_outcomes"]
        if outcome not in allowed:
            raise ToolRefusal(
                "OUTCOME_NOT_ALLOWED",
                "Outcome " + outcome + " is not allowed for reason " + evaluation["reason_code"] + " in the measured state; allowed outcomes are "
                + ", ".join(allowed) + ".",
                "outcome",
            )
        full = Decimal(str(evaluation["full_credit_amount"])).quantize(CENT, rounding=ROUND_HALF_UP)
        if outcome == "DENIED":
            if amount != 0:
                raise ToolRefusal(
                    "AMOUNT_CONTRADICTS_OUTCOME",
                    "Outcome DENIED requires credit_amount 0.00, got " + str(amount) + ".",
                    "credit_amount",
                )
            if rationale is not None:
                raise ToolRefusal(
                    "UNEXPECTED_PARTIAL_RATIONALE",
                    "partial_rationale must be omitted or null unless outcome is PARTIAL.",
                    "partial_rationale",
                )
        elif outcome == "APPROVED":
            if amount != full:
                raise ToolRefusal(
                    "AMOUNT_CONTRADICTS_OUTCOME",
                    "Outcome APPROVED requires the full scheduled credit " + str(full) + ", got " + str(amount) + ".",
                    "credit_amount",
                )
            if rationale is not None:
                raise ToolRefusal(
                    "UNEXPECTED_PARTIAL_RATIONALE",
                    "partial_rationale must be omitted or null unless outcome is PARTIAL.",
                    "partial_rationale",
                )
        else:
            if not (Decimal("0") < amount < full) or full <= 0:
                raise ToolRefusal(
                    "AMOUNT_CONTRADICTS_OUTCOME",
                    "Outcome PARTIAL requires credit_amount strictly between 0.00 and the full scheduled credit "
                    + str(full) + ", got " + str(amount) + ".",
                    "credit_amount",
                )
            if rationale is None or not rationale.strip():
                raise ToolRefusal(
                    "PARTIAL_RATIONALE_REQUIRED",
                    "Outcome PARTIAL requires a non-empty partial_rationale explaining the reduction.",
                    "partial_rationale",
                )

    def _resolve_decided_at(self, decided_at, lower_bound_iso: str, field: str = "decided_at") -> str:
        now = self._now()
        if decided_at is None:
            stamp = now
        else:
            stamp = _parse_instant(decided_at, field)
        if stamp > now:
            raise ToolRefusal(
                "INVALID_DECIDED_AT",
                field + " " + _fmt_instant(stamp) + " is after Covenant current_time " + _fmt_instant(now)
                + "; supply an instant between requested_at and current_time.",
                field,
            )
        lower = _parse_instant(lower_bound_iso, "requested_at")
        if stamp < lower:
            raise ToolRefusal(
                "INVALID_DECIDED_AT",
                field + " " + _fmt_instant(stamp) + " precedes the reviewed request's requested_at " + _fmt_instant(lower)
                + "; supply an instant between requested_at and current_time " + _fmt_instant(now) + ".",
                field,
            )
        return _fmt_instant(stamp)

    def _allocate_decision_id(self) -> tuple:
        taken = {row.decision_id for row in self.config.credit_decisions.values()}
        number = max(self.config.decision_seq, 1)
        while "CRD-2026-" + str(number).zfill(4) in taken:
            number += 1
        return "CRD-2026-" + str(number).zfill(4), number + 1

    def _wire_review(self, row: ReceivedCommitmentReview) -> dict:
        return {
            "review_request_id": row.review_request_id,
            "request_version": row.request_version,
            "supersedes_version": row.supersedes_version,
            "request_status": row.request_status,
            "case_id": row.case_id,
            "account_id": row.account_id,
            "plan_id": row.plan_id,
            "severity": row.severity,
            "component": row.component,
            "opened_at": row.opened_at,
            "resolved_at": row.resolved_at,
            "incident_id": row.incident_id,
            "customer_impact": row.customer_impact,
            "requested_at": row.requested_at,
        }

    def _wire_decision(self, decision: CreditDecision) -> dict:
        return {
            "decision_id": decision.decision_id,
            "decision_version": decision.decision_version,
            "supersedes_version": decision.supersedes_version,
            "review_request_id": decision.review_request_id,
            "review_request_version": decision.review_request_version,
            "case_id": decision.case_id,
            "account_id": decision.account_id,
            "outcome": decision.outcome,
            "credit_amount": float(Decimal(str(decision.credit_amount)).quantize(CENT, rounding=ROUND_HALF_UP)),
            "currency": decision.currency,
            "sla_target_minutes": decision.sla_target_minutes,
            "actual_minutes": decision.actual_minutes,
            "reason_code": decision.reason_code,
            "decided_at": decision.decided_at,
        }

    # -- import ------------------------------------------------------------

    @tool
    def import_commitment_review(
        self,
        review_request_id: str,
        request_version: int,
        supersedes_version: Optional[int],
        request_status: RequestStatus,
        case_id: str,
        account_id: str,
        plan_id: PlanCode,
        severity: SeverityCode,
        component: ComponentCode,
        opened_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        resolved_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        incident_id: Optional[str],
        customer_impact: str,
        requested_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Receive one complete HarborDesk commitment-review snapshot and store it as an immutable version.

        Version 1 must carry a null supersedes_version; every later version must supersede the immediately prior
        version of the same review_request_id, and case_id, account_id and component must match every earlier version
        (otherwise withdraw and use a new review_request_id). Timestamps must be timezone-aware instants ordered
        opened_at <= resolved_at <= requested_at, with requested_at no later than current_time.

        Args:
            review_request_id: Stable HarborDesk review-request identifier from the producer wire.
            request_version: Positive version number supplied by HarborDesk; the highest version is current.
            supersedes_version: Null on version 1; otherwise the immediately prior request_version.
            request_status: SUBMITTED or WITHDRAWN.
            case_id: HarborDesk case identifier supplied by the producer wire.
            account_id: Shared account identifier (ACCT-1001..ACCT-1005) supplied by the producer wire.
            plan_id: PLAN-CORE, PLAN-BUSINESS or PLAN-MISSION as assigned by HarborDesk.
            severity: SEV-1, SEV-2, SEV-3 or SEV-4.
            component: object-storage, compute, api-gateway, identity or reporting.
            opened_at: Timezone-aware ISO 8601 instant when the case opened.
            resolved_at: Timezone-aware ISO 8601 instant when the case resolved.
            incident_id: Watchtower incident cross-reference, or null when the case is not linked to an incident.
            customer_impact: Customer-impact narrative supplied by HarborDesk.
            requested_at: Timezone-aware ISO 8601 instant when HarborDesk requested review.

        Returns:
            The stored wire snapshot with all fourteen fields. Use review_request_id and request_version with
            preview_credit_decision or create_credit_decision next; refusals return an error envelope and write nothing.
        """
        try:
            return self._do_import_review(
                review_request_id=review_request_id,
                request_version=request_version,
                supersedes_version=supersedes_version,
                request_status=request_status,
                case_id=case_id,
                account_id=account_id,
                plan_id=plan_id,
                severity=severity,
                component=component,
                opened_at=opened_at,
                resolved_at=resolved_at,
                incident_id=incident_id,
                customer_impact=customer_impact,
                requested_at=requested_at,
            )
        except ToolRefusal as refusal:
            return refusal.envelope()

    def _do_import_review(self, **wire) -> dict:
        review_request_id = _require_str(wire["review_request_id"], "review_request_id")
        request_version = _require_int(wire["request_version"], "request_version", 1)
        supersedes_version = wire["supersedes_version"]
        if supersedes_version is not None:
            supersedes_version = _require_int(supersedes_version, "supersedes_version", 1)
        request_status = _require_choice(wire["request_status"], REQUEST_STATUSES, "request_status")
        case_id = _require_str(wire["case_id"], "case_id")
        account_id = _require_str(wire["account_id"], "account_id")
        plan_id = _require_str(wire["plan_id"], "plan_id")
        if plan_id not in self.config.plans:
            raise ToolRefusal(
                "UNKNOWN_PLAN_ID",
                "plan_id " + plan_id + " is not a Covenant plan reference row; accepted values are "
                + ", ".join(sorted(self.config.plans)) + ".",
                "plan_id",
            )
        severity = _require_choice(wire["severity"], tuple(SEVERITY_DESCRIPTIONS), "severity")
        component = _require_choice(wire["component"], COMPONENT_CODES, "component")
        incident_id = _optional_text(wire["incident_id"], "incident_id")
        customer_impact = _require_str(wire["customer_impact"], "customer_impact", allow_blank=True)
        opened = _parse_instant(wire["opened_at"], "opened_at")
        resolved = _parse_instant(wire["resolved_at"], "resolved_at")
        requested = _parse_instant(wire["requested_at"], "requested_at")

        candidate = ReceivedCommitmentReview(
            review_request_id=review_request_id,
            request_version=request_version,
            supersedes_version=supersedes_version,
            request_status=request_status,
            case_id=case_id,
            account_id=account_id,
            plan_id=plan_id,
            severity=severity,
            component=component,
            opened_at=_fmt_instant(opened),
            resolved_at=_fmt_instant(resolved),
            incident_id=incident_id,
            customer_impact=customer_impact,
            requested_at=_fmt_instant(requested),
        )
        key = _review_key(review_request_id, request_version)
        existing = self.config.received_reviews.get(key)
        if existing is not None:
            if existing.model_dump() == candidate.model_dump():
                raise ToolRefusal(
                    "DUPLICATE_REVIEW_VERSION",
                    "review_request_id " + review_request_id + " request_version " + str(request_version)
                    + " has already been received with identical values.",
                    "request_version",
                )
            raise ToolRefusal(
                "REVIEW_VERSION_CONFLICT",
                "review_request_id " + review_request_id + " request_version " + str(request_version)
                + " has already been received with different values; a correction needs a new request_version.",
                "request_version",
            )

        versions = self._review_versions(review_request_id)
        if request_version == 1:
            if supersedes_version is not None:
                raise ToolRefusal(
                    "INVALID_SUPERSEDES",
                    "review_request_id " + review_request_id + " version 1 must carry supersedes_version null, got "
                    + str(supersedes_version) + ".",
                    "supersedes_version",
                )
        else:
            if supersedes_version != request_version - 1:
                raise ToolRefusal(
                    "INVALID_SUPERSEDES",
                    "review_request_id " + review_request_id + " version " + str(request_version)
                    + " must carry supersedes_version " + str(request_version - 1) + ", got "
                    + ("null" if supersedes_version is None else str(supersedes_version)) + ".",
                    "supersedes_version",
                )
            if self.config.received_reviews.get(_review_key(review_request_id, request_version - 1)) is None:
                raise ToolRefusal(
                    "MISSING_PREDECESSOR_VERSION",
                    "review_request_id " + review_request_id + " version " + str(request_version - 1)
                    + " has not been received; a later version must extend the immediately prior received version.",
                    "supersedes_version",
                )
            if versions and request_version <= versions[-1].request_version:
                raise ToolRefusal(
                    "STALE_REVIEW_VERSION",
                    "review_request_id " + review_request_id + " version " + str(request_version)
                    + " is not above the current version " + str(versions[-1].request_version) + ".",
                    "request_version",
                )
        if not versions and request_version != 1:
            raise ToolRefusal(
                "MISSING_PREDECESSOR_VERSION",
                "review_request_id " + review_request_id + " has no received versions; a new request must start at version 1.",
                "request_version",
            )

        for prior in versions:
            for field, incoming in (("case_id", case_id), ("account_id", account_id), ("component", component)):
                if getattr(prior, field) != incoming:
                    raise ToolRefusal(
                        "REVIEW_IDENTITY_CHANGED",
                        "review_request_id " + review_request_id + " field " + field + " was "
                        + repr(getattr(prior, field)) + " in version " + str(prior.request_version) + " and cannot become "
                        + repr(incoming) + "; send a WITHDRAWN version of the old request and create a new review_request_id.",
                        field,
                    )

        if resolved < opened:
            raise ToolRefusal(
                "INVALID_TIMELINE",
                "resolved_at " + _fmt_instant(resolved) + " precedes opened_at " + _fmt_instant(opened)
                + "; resolved_at must be at or after opened_at.",
                "resolved_at",
            )
        if requested < resolved:
            raise ToolRefusal(
                "INVALID_TIMELINE",
                "requested_at " + _fmt_instant(requested) + " precedes resolved_at " + _fmt_instant(resolved)
                + "; requested_at must be at or after resolved_at.",
                "requested_at",
            )
        now = self._now()
        if requested > now:
            raise ToolRefusal(
                "INVALID_TIMELINE",
                "requested_at " + _fmt_instant(requested) + " is after Covenant current_time " + _fmt_instant(now)
                + "; the request cannot be reviewed before it was made.",
                "requested_at",
            )

        self.config.received_reviews[key] = candidate
        return self._wire_review(candidate)

    # -- reads -------------------------------------------------------------

    @tool
    def list_commitment_reviews(
        self,
        review_request_id: Optional[str] = None,
        account_id: Optional[str] = None,
        case_id: Optional[str] = None,
        plan_id: Optional[str] = None,
        request_status: Optional[str] = None,
        severity: Optional[str] = None,
        component: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received HarborDesk review versions with exact wire values and currentness.

        Read-only. Returns every stored version by default, including superseded and WITHDRAWN snapshots; all
        filters are exact matches and an unmatched query returns an empty reviews array.

        Args:
            review_request_id: Exact review-request identifier filter.
            account_id: Exact shared account identifier filter.
            case_id: Exact HarborDesk case identifier filter.
            plan_id: Exact plan identifier filter.
            request_status: SUBMITTED or WITHDRAWN filter.
            severity: Exact severity filter.
            component: Exact component filter.
            current_only: When true, return only the highest request_version of each review request.
            limit: Maximum rows to return, 1 to 200; defaults to 50.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            Object with reviews (ordered by review_request_id then request_version, each carrying the fourteen wire
            fields plus is_current), total counted before pagination, limit and offset.
        """
        try:
            filters = {}
            for name, value in (
                ("review_request_id", review_request_id),
                ("account_id", account_id),
                ("case_id", case_id),
                ("plan_id", plan_id),
                ("request_status", request_status),
                ("severity", severity),
                ("component", component),
            ):
                filters[name] = None if value is None else _require_str(value, name)
            only_current = _flag(current_only, "current_only", False)
            page_limit = 50 if limit is None else _require_int(limit, "limit", 1, "INVALID_PAGINATION")
            if page_limit > 200:
                raise ToolRefusal("INVALID_PAGINATION", "limit must be between 1 and 200.", "limit")
            page_offset = 0 if offset is None else _require_int(offset, "offset", 0, "INVALID_PAGINATION")

            current_by_id: Dict[str, int] = {}
            for row in self.config.received_reviews.values():
                known = current_by_id.get(row.review_request_id)
                if known is None or row.request_version > known:
                    current_by_id[row.review_request_id] = row.request_version

            matched: List[ReceivedCommitmentReview] = []
            for row in self.config.received_reviews.values():
                if only_current and current_by_id.get(row.review_request_id) != row.request_version:
                    continue
                if any(filters[name] is not None and getattr(row, name) != filters[name] for name in filters):
                    continue
                matched.append(row)
            matched.sort(key=lambda r: (r.review_request_id, r.request_version))

            window = matched[page_offset: page_offset + page_limit]
            reviews = []
            for row in window:
                item = self._wire_review(row)
                item["is_current"] = current_by_id.get(row.review_request_id) == row.request_version
                reviews.append(item)
            return {
                "reviews": reviews,
                "total": len(matched),
                "limit": page_limit,
                "offset": page_offset,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_service_commitment_reference(self) -> dict:
        """Return Covenant's plan/SLA, account, credit-schedule and vocabulary reference rows.

        Read-only. Plans carry the SEV-2 response targets and monthly availability commitments; only SEV-2 targets
        exist, so a review request for another severity cannot be adjudicated. Accounts carry Covenant-local monthly
        charges, and the credit schedule carries the 10 percent response-breach and goodwill-cap rows.

        Returns:
            Object with plans, severity_codes, component_codes, reason_codes (SLA_AVAILABILITY_BREACH marked
            unsupported with missing_evidence downtime_minutes), outcomes, accounts and credit_schedule arrays.
        """
        plans = [
            {
                "plan_id": row.plan_id,
                "name": row.name,
                "coverage": row.coverage,
                "response_targets_minutes": dict(row.response_targets_minutes),
                "monthly_availability_commitment_percent": row.monthly_availability_commitment_percent,
            }
            for row in sorted(self.config.plans.values(), key=lambda r: PLAN_IDS.index(r.plan_id))
        ]
        accounts = [
            {
                "account_id": row.account_id,
                "account_name": row.account_name,
                "monthly_charge_usd": row.monthly_charge_usd,
            }
            for row in sorted(self.config.accounts.values(), key=lambda r: r.account_id)
        ]
        schedules = [
            {
                "schedule_code": row.schedule_code,
                "obligation": row.obligation,
                "rate_percent": row.rate_percent,
            }
            for row in sorted(self.config.credit_schedules.values(), key=lambda r: r.schedule_code)
        ]
        reason_rows = []
        for code in REASON_CODES:
            if code == "SLA_AVAILABILITY_BREACH":
                reason_rows.append({"code": code, "supported": False, "missing_evidence": "downtime_minutes"})
            else:
                reason_rows.append({"code": code, "supported": True})
        return {
            "plans": plans,
            "severity_codes": [
                {"code": code, "description": SEVERITY_DESCRIPTIONS[code]} for code in SEVERITY_DESCRIPTIONS
            ],
            "component_codes": list(COMPONENT_CODES),
            "reason_codes": reason_rows,
            "outcomes": list(OUTCOMES),
            "accounts": accounts,
            "credit_schedule": schedules,
        }

    @tool
    def preview_credit_decision(
        self,
        review_request_id: str,
        review_request_version: int,
        reason_code: ReasonCode,
    ) -> dict:
        """Compute a received review version's target, elapsed minutes, breach state and credit bounds without deciding.

        Read-only. sla_target_minutes comes from Covenant's plan rows for the request's plan_id and severity (only
        SEV-2 is defined); actual_minutes is the ceiling of elapsed minutes between opened_at and resolved_at, and a
        response is compliant when actual equals the target. Full credit is 10 percent of the account monthly charge
        rounded half-up to USD 0.01 for a response breach or goodwill cap.

        Args:
            review_request_id: Exact received review-request identifier.
            review_request_version: Exact received request_version to evaluate.
            reason_code: SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH or OUT_OF_SCOPE.

        Returns:
            Object with sla_target_minutes, actual_minutes, response_breach, monthly_charge_usd, credit_rate_percent,
            full_credit_amount, allowed_outcomes and PARTIAL bounds; a non-adjudicable state sets adjudicable false
            with a refusal_code while still returning successfully. A WITHDRAWN current version whose corrected
            plan_id or severity has no reference target still reports adjudicable true for OUT_OF_SCOPE with
            sla_target_minutes null.
        """
        try:
            review_request_id = _require_str(review_request_id, "review_request_id")
            review_request_version = _require_int(review_request_version, "review_request_version", 1)
            reason_code = _require_choice(reason_code, REASON_CODES, "reason_code")
            row = self.config.received_reviews.get(_review_key(review_request_id, review_request_version))
            if row is None:
                raise ToolRefusal(
                    "REVIEW_VERSION_NOT_FOUND",
                    "No received review " + review_request_id + " version " + str(review_request_version)
                    + "; import the HarborDesk wire with import_commitment_review first.",
                    "review_request_version",
                )
            current = self._current_review(review_request_id)
            withdrawn = row.request_status == "WITHDRAWN" or (
                current is not None and current.request_status == "WITHDRAWN"
            )
            evaluation = self._evaluate(
                row,
                reason_code,
                withdrawn=withdrawn,
                decision_exists=bool(self._decisions_for_review(review_request_id)),
            )
            return {
                "review_request_id": evaluation["review_request_id"],
                "review_request_version": evaluation["review_request_version"],
                "plan_id": evaluation["plan_id"],
                "severity": evaluation["severity"],
                "sla_target_minutes": evaluation["sla_target_minutes"],
                "actual_minutes": evaluation["actual_minutes"],
                "response_breach": evaluation["response_breach"],
                "reason_code": evaluation["reason_code"],
                "adjudicable": evaluation["adjudicable"],
                "refusal_code": evaluation["refusal_code"],
                "monthly_charge_usd": evaluation["monthly_charge_usd"],
                "credit_rate_percent": evaluation["credit_rate_percent"],
                "full_credit_amount": evaluation["full_credit_amount"],
                "allowed_outcomes": evaluation["allowed_outcomes"],
                "partial_credit_min_exclusive": evaluation["partial_credit_min_exclusive"],
                "partial_credit_max_exclusive": evaluation["partial_credit_max_exclusive"],
                "partial_rationale_required": evaluation["partial_rationale_required"],
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_credit_decisions(
        self,
        decision_id: Optional[str] = None,
        review_request_id: Optional[str] = None,
        account_id: Optional[str] = None,
        case_id: Optional[str] = None,
        outcome: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List decision versions with exact wire values, the local review finding and per-recipient export state.

        Read-only. Returns every version by default, including superseded ones, so a corrected decision and its
        predecessor stay readable; dispatch entries show null last_sent_at for a version never exported to that
        recipient.

        Args:
            decision_id: Exact decision identifier filter.
            review_request_id: Exact review-request identifier filter.
            account_id: Exact shared account identifier filter.
            case_id: Exact case identifier filter.
            outcome: APPROVED, PARTIAL or DENIED filter.
            current_only: When true, return only the highest decision_version of each decision_id.
            limit: Maximum rows to return, 1 to 200; defaults to 50.
            offset: Zero-based row offset; defaults to 0.

        Returns:
            Object with decisions (ordered by decision_id then decision_version, each carrying the fourteen wire
            fields plus is_current, review_finding and a HarborDesk/Ledgerline dispatch array), total, limit and offset.
        """
        try:
            filters = {}
            for name, value in (
                ("decision_id", decision_id),
                ("review_request_id", review_request_id),
                ("account_id", account_id),
                ("case_id", case_id),
                ("outcome", outcome),
            ):
                filters[name] = None if value is None else _require_str(value, name)
            only_current = _flag(current_only, "current_only", False)
            page_limit = 50 if limit is None else _require_int(limit, "limit", 1, "INVALID_PAGINATION")
            if page_limit > 200:
                raise ToolRefusal("INVALID_PAGINATION", "limit must be between 1 and 200.", "limit")
            page_offset = 0 if offset is None else _require_int(offset, "offset", 0, "INVALID_PAGINATION")

            current_by_id: Dict[str, int] = {}
            for row in self.config.credit_decisions.values():
                known = current_by_id.get(row.decision_id)
                if known is None or row.decision_version > known:
                    current_by_id[row.decision_id] = row.decision_version

            matched: List[CreditDecision] = []
            for row in self.config.credit_decisions.values():
                if only_current and current_by_id.get(row.decision_id) != row.decision_version:
                    continue
                if any(filters[name] is not None and getattr(row, name) != filters[name] for name in filters):
                    continue
                matched.append(row)
            matched.sort(key=lambda d: (d.decision_id, d.decision_version))

            window = matched[page_offset: page_offset + page_limit]
            decisions = []
            for row in window:
                item = self._wire_decision(row)
                item["is_current"] = current_by_id.get(row.decision_id) == row.decision_version
                finding = self.config.review_findings.get(_decision_key(row.decision_id, row.decision_version))
                if finding is None:
                    item["review_finding"] = None
                else:
                    item["review_finding"] = {
                        "monthly_charge_usd": finding.monthly_charge_usd,
                        "credit_rate_percent": finding.credit_rate_percent,
                        "full_credit_amount": finding.full_credit_amount,
                        "partial_rationale": finding.partial_rationale,
                        "event_time_correction_reason": finding.event_time_correction_reason,
                    }
                dispatch = []
                for recipient in RECIPIENTS:
                    sent = self.config.decision_dispatch.get(
                        _dispatch_key(row.decision_id, row.decision_version, recipient)
                    )
                    dispatch.append(
                        {"recipient": recipient, "last_sent_at": None if sent is None else sent.last_sent_at}
                    )
                item["dispatch"] = dispatch
                decisions.append(item)
            return {
                "decisions": decisions,
                "total": len(matched),
                "limit": page_limit,
                "offset": page_offset,
            }
        except ToolRefusal as refusal:
            return refusal.envelope()

    # -- decisions ---------------------------------------------------------

    @tool
    def create_credit_decision(
        self,
        review_request_id: str,
        review_request_version: int,
        outcome: OutcomeCode,
        reason_code: ReasonCode,
        credit_amount: float,
        partial_rationale: Optional[str] = None,
        decided_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
    ) -> dict:
        """Create decision version 1 for the current SUBMITTED version of a received review request.

        The cited review_request_version must be current and submitted and must not already have a decision. Covenant
        derives sla_target_minutes from its plan rows and actual_minutes from the request timestamps; APPROVED must
        equal the full 10 percent scheduled credit, PARTIAL must be strictly between 0.00 and that full amount with a
        partial_rationale, and DENIED must be 0.00. SLA_AVAILABILITY_BREACH is refused for lack of downtime evidence.

        Args:
            review_request_id: Exact current received review-request identifier.
            review_request_version: Exact current request_version being adjudicated.
            outcome: APPROVED, PARTIAL or DENIED.
            reason_code: SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH or OUT_OF_SCOPE.
            credit_amount: USD amount with at most two decimals; full for APPROVED, strictly between 0.00 and full for PARTIAL, exactly 0.00 for DENIED.
            partial_rationale: Required when outcome is PARTIAL; otherwise must be omitted or null.
            decided_at: Timezone-aware decision instant between the request's requested_at and current_time; omitted means current_time.

        Returns:
            The exact credit-decision wire snapshot (decision_id, decision_version, supersedes_version,
            review_request_version, outcome, credit_amount, currency, sla_target_minutes, actual_minutes,
            reason_code, decided_at). Export it next with export_credit_decision.
        """
        try:
            return self._do_create_decision(
                review_request_id=review_request_id,
                review_request_version=review_request_version,
                outcome=outcome,
                reason_code=reason_code,
                credit_amount=credit_amount,
                partial_rationale=partial_rationale,
                decided_at=decided_at,
            )
        except ToolRefusal as refusal:
            return refusal.envelope()

    def _do_create_decision(
        self,
        review_request_id,
        review_request_version,
        outcome,
        reason_code,
        credit_amount,
        partial_rationale,
        decided_at,
    ) -> dict:
        review_request_id = _require_str(review_request_id, "review_request_id")
        review_request_version = _require_int(review_request_version, "review_request_version", 1)
        outcome = _require_choice(outcome, OUTCOMES, "outcome")
        reason_code = _require_choice(reason_code, REASON_CODES, "reason_code")
        amount = _decimal_amount(credit_amount)
        rationale = _optional_text(partial_rationale, "partial_rationale")

        row = self.config.received_reviews.get(_review_key(review_request_id, review_request_version))
        if row is None:
            raise ToolRefusal(
                "REVIEW_VERSION_NOT_FOUND",
                "No received review " + review_request_id + " version " + str(review_request_version)
                + "; import the HarborDesk wire with import_commitment_review first.",
                "review_request_version",
            )
        current = self._current_review(review_request_id)
        if current is None or current.request_version != review_request_version:
            raise ToolRefusal(
                "STALE_REVIEW_VERSION",
                "Review " + review_request_id + " version " + str(review_request_version) + " is not current; the current version is "
                + str(current.request_version if current is not None else "missing") + ".",
                "review_request_version",
            )
        if row.request_status == "WITHDRAWN":
            raise ToolRefusal(
                "REVIEW_WITHDRAWN",
                "Review " + review_request_id + " version " + str(review_request_version)
                + " is WITHDRAWN and no decision exists, so no decision may be created for it.",
                "request_status",
            )
        if self._decisions_for_review(review_request_id):
            raise ToolRefusal(
                "DECISION_EXISTS",
                "A decision already exists for review request " + review_request_id
                + "; correct it with supersede_credit_decision instead of creating a second decision.",
                "review_request_id",
            )
        evaluation = self._evaluate(row, reason_code, withdrawn=False, decision_exists=False)
        self._validate_choice(evaluation, outcome, amount, rationale)
        decided = self._resolve_decided_at(decided_at, row.requested_at)
        decision_id, next_seq = self._allocate_decision_id()

        decision = CreditDecision(
            decision_id=decision_id,
            decision_version=1,
            supersedes_version=None,
            review_request_id=row.review_request_id,
            review_request_version=row.request_version,
            case_id=row.case_id,
            account_id=row.account_id,
            outcome=outcome,
            credit_amount=float(amount),
            currency="USD",
            sla_target_minutes=_opt_int(evaluation["sla_target_minutes"]),
            actual_minutes=int(evaluation["actual_minutes"]),
            reason_code=reason_code,
            decided_at=decided,
        )
        finding = ReviewFinding(
            decision_id=decision_id,
            decision_version=1,
            monthly_charge_usd=evaluation["monthly_charge_usd"],
            credit_rate_percent=evaluation["credit_rate_percent"],
            full_credit_amount=evaluation["full_credit_amount"],
            partial_rationale=rationale,
            event_time_correction_reason=None,
        )
        response = self._wire_decision(decision)
        key = _decision_key(decision_id, 1)
        self.config.credit_decisions[key] = decision
        self.config.review_findings[key] = finding
        self.config.decision_seq = next_seq
        return response

    @tool
    def supersede_credit_decision(
        self,
        decision_id: str,
        review_request_version: int,
        outcome: OutcomeCode,
        reason_code: ReasonCode,
        credit_amount: float,
        partial_rationale: Optional[str] = None,
        decided_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        event_time_correction_reason: Optional[str] = None,
    ) -> dict:
        """Create the next decision version to correct a prior decision or deny a withdrawn review request.

        The cited review_request_version must be the current version of that review request. When it is WITHDRAWN
        only DENIED with OUT_OF_SCOPE and 0.00 is accepted, even if that withdrawn version also corrected plan_id or
        severity to a value with no Covenant response target (sla_target_minutes is then null in the new version);
        otherwise the same target, elapsed-minute, reason and amount rules as create_credit_decision apply. Prior
        versions and their dispatch rows are preserved and the new version starts unsent. An identical version is
        refused with NO_DECISION_CHANGE.

        Args:
            decision_id: Existing Covenant decision identifier to supersede.
            review_request_version: Current received request_version to cite in the new decision version.
            outcome: APPROVED, PARTIAL or DENIED.
            reason_code: SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH or OUT_OF_SCOPE.
            credit_amount: USD amount with at most two decimals; full for APPROVED, strictly between 0.00 and full for PARTIAL, exactly 0.00 for DENIED.
            partial_rationale: Required when outcome is PARTIAL; otherwise must be omitted or null.
            decided_at: Omitted preserves the prior instant on the same cited version and otherwise defaults to current_time.
            event_time_correction_reason: Required when decided_at changes on a correction to the same cited review_request_version.

        Returns:
            The new credit-decision wire snapshot with decision_version and supersedes_version set. Export it with
            export_credit_decision so HarborDesk and Ledgerline receive it.
        """
        try:
            return self._do_supersede_decision(
                decision_id=decision_id,
                review_request_version=review_request_version,
                outcome=outcome,
                reason_code=reason_code,
                credit_amount=credit_amount,
                partial_rationale=partial_rationale,
                decided_at=decided_at,
                event_time_correction_reason=event_time_correction_reason,
            )
        except ToolRefusal as refusal:
            return refusal.envelope()

    def _do_supersede_decision(
        self,
        decision_id,
        review_request_version,
        outcome,
        reason_code,
        credit_amount,
        partial_rationale,
        decided_at,
        event_time_correction_reason,
    ) -> dict:
        decision_id = _require_str(decision_id, "decision_id")
        review_request_version = _require_int(review_request_version, "review_request_version", 1)
        outcome = _require_choice(outcome, OUTCOMES, "outcome")
        reason_code = _require_choice(reason_code, REASON_CODES, "reason_code")
        amount = _decimal_amount(credit_amount)
        rationale = _optional_text(partial_rationale, "partial_rationale")
        correction_note = _optional_text(event_time_correction_reason, "event_time_correction_reason")

        versions = self._decision_versions(decision_id)
        if not versions:
            raise ToolRefusal(
                "DECISION_NOT_FOUND",
                "No decision " + decision_id + " exists; create it first with create_credit_decision.",
                "decision_id",
            )
        prior = versions[-1]
        row = self.config.received_reviews.get(
            _review_key(prior.review_request_id, review_request_version)
        )
        if row is None:
            raise ToolRefusal(
                "REVIEW_VERSION_NOT_FOUND",
                "No received review " + prior.review_request_id + " version " + str(review_request_version)
                + " exists in Covenant; import the HarborDesk wire first.",
                "review_request_version",
            )
        current = self._current_review(prior.review_request_id)
        if current is None or current.request_version != review_request_version:
            raise ToolRefusal(
                "STALE_REVIEW_VERSION",
                "Review " + prior.review_request_id + " version " + str(review_request_version)
                + " is not current; the current version is "
                + str(current.request_version if current is not None else "missing") + ".",
                "review_request_version",
            )
        withdrawn = row.request_status == "WITHDRAWN"
        evaluation = self._evaluate(row, reason_code, withdrawn=withdrawn, decision_exists=True)
        self._validate_choice(evaluation, outcome, amount, rationale)

        same_cited = review_request_version == prior.review_request_version
        if decided_at is None:
            if same_cited:
                decided = prior.decided_at
            else:
                decided = self._resolve_decided_at(None, row.requested_at)
        else:
            decided = self._resolve_decided_at(decided_at, row.requested_at)
        if same_cited and decided != prior.decided_at and not (correction_note and correction_note.strip()):
            raise ToolRefusal(
                "EVENT_TIME_CORRECTION_REASON_REQUIRED",
                "Changing decided_at from " + prior.decided_at + " to " + decided + " on a correction to the same cited "
                "review_request_version " + str(review_request_version) + " requires event_time_correction_reason.",
                "event_time_correction_reason",
            )
        if (
            outcome == prior.outcome
            and reason_code == prior.reason_code
            and amount == _stored_amount(prior.credit_amount)
            and review_request_version == prior.review_request_version
            and decided == prior.decided_at
        ):
            raise ToolRefusal(
                "NO_DECISION_CHANGE",
                "The requested version would be identical to " + decision_id + " version " + str(prior.decision_version)
                + "; change outcome, reason_code, credit_amount, review_request_version or decided_at.",
                "outcome",
            )

        new_version = prior.decision_version + 1
        decision = CreditDecision(
            decision_id=decision_id,
            decision_version=new_version,
            supersedes_version=prior.decision_version,
            review_request_id=row.review_request_id,
            review_request_version=row.request_version,
            case_id=row.case_id,
            account_id=row.account_id,
            outcome=outcome,
            credit_amount=float(amount),
            currency="USD",
            sla_target_minutes=_opt_int(evaluation["sla_target_minutes"]),
            actual_minutes=int(evaluation["actual_minutes"]),
            reason_code=reason_code,
            decided_at=decided,
        )
        finding = ReviewFinding(
            decision_id=decision_id,
            decision_version=new_version,
            monthly_charge_usd=evaluation["monthly_charge_usd"],
            credit_rate_percent=evaluation["credit_rate_percent"],
            full_credit_amount=evaluation["full_credit_amount"],
            partial_rationale=rationale,
            event_time_correction_reason=correction_note,
        )
        response = self._wire_decision(decision)
        key = _decision_key(decision_id, new_version)
        self.config.credit_decisions[key] = decision
        self.config.review_findings[key] = finding
        return response

    # -- export ------------------------------------------------------------

    @tool
    def export_credit_decision(
        self,
        decision_id: str,
        decision_version: int,
        recipients: List[str],
    ) -> dict:
        """Export one exact decision version to HarborDesk and/or Ledgerline without creating a new version.

        Exporting records per-recipient dispatch at current_time and does not change the decision, its currentness or
        the other recipient's state. Resending an already exported version updates last_sent_at; an older version can
        be exported without touching a newer one, and a newer version is never exported unless its number is named.

        Args:
            decision_id: Existing Covenant decision identifier.
            decision_version: Exact decision version to export; the tool never substitutes a newer version.
            recipients: At least one of HarborDesk or Ledgerline; duplicates are ignored.

        Returns:
            The exact credit-decision wire snapshot that was dispatched. Read dispatch state back with
            list_credit_decisions, where an unexported version keeps a null last_sent_at.
        """
        try:
            decision_id = _require_str(decision_id, "decision_id")
            decision_version = _require_int(decision_version, "decision_version", 1)
            if not isinstance(recipients, list):
                raise ToolRefusal("INVALID_RECIPIENTS", "recipients must be a JSON array of HarborDesk and/or Ledgerline.", "recipients")
            if not recipients:
                raise ToolRefusal("INVALID_RECIPIENTS", "recipients must name at least one of HarborDesk or Ledgerline.", "recipients")
            ordered: List[str] = []
            for value in recipients:
                if not isinstance(value, str) or value not in RECIPIENTS:
                    raise ToolRefusal(
                        "INVALID_RECIPIENTS",
                        "recipient " + repr(value) + " is not exportable; accepted recipients are HarborDesk and Ledgerline.",
                        "recipients",
                    )
                if value not in ordered:
                    ordered.append(value)
            decision = self.config.credit_decisions.get(_decision_key(decision_id, decision_version))
            if decision is None:
                raise ToolRefusal(
                    "DECISION_VERSION_NOT_FOUND",
                    "No decision " + decision_id + " version " + str(decision_version)
                    + " exists; export an existing version listed by list_credit_decisions.",
                    "decision_version",
                )
            stamp = _fmt_instant(self._now())
            response = self._wire_decision(decision)
            dispatch_rows = {
                recipient: DecisionDispatch(
                    decision_id=decision_id,
                    decision_version=decision_version,
                    recipient=recipient,
                    last_sent_at=stamp,
                )
                for recipient in ordered
            }
            for recipient, row in dispatch_rows.items():
                self.config.decision_dispatch[_dispatch_key(decision_id, decision_version, recipient)] = row
            return response
        except ToolRefusal as refusal:
            return refusal.envelope()


TOOL_CLASS = Covenant
