"""HarborDesk - Tier-2 support operations console for HarborCloud (Portland, Maine).

HarborDesk owns customer accounts, verified contacts, assigned plan IDs, support cases,
case messages, case severity and resolution.  It exports versioned escalation, incident
referral and commitment review wires and imports engineering findings, incident statuses,
credit decisions and credit memos from its peer systems.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# closed vocabularies
# --------------------------------------------------------------------------------------

SEVERITY_VALUES = ("SEV-1", "SEV-2", "SEV-3", "SEV-4")
COMPONENT_VALUES = ("object-storage", "compute", "api-gateway", "identity", "reporting")
PLAN_VALUES = ("PLAN-CORE", "PLAN-BUSINESS", "PLAN-MISSION")
AGENT_VERIFICATION_VALUES = ("none", "low")
CASE_STATUS_VALUES = ("open", "resolved")
MESSAGE_VISIBILITY_VALUES = ("public", "internal")
MESSAGE_AUTHOR_VALUES = ("operator", "contact")
EXPORT_STATUS_VALUES = ("OPEN", "WITHDRAWN")
FINDING_STATUS_VALUES = (
    "TRIAGED",
    "WORKAROUND_AVAILABLE",
    "FIX_SCHEDULED",
    "RESOLVED",
    "NOT_A_DEFECT",
    "WITHDRAWN",
)
INCIDENT_STATUS_VALUES = ("INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED")
REVIEW_STATUS_VALUES = ("SUBMITTED", "WITHDRAWN")
OUTCOME_VALUES = ("APPROVED", "PARTIAL", "DENIED")
REASON_CODE_VALUES = (
    "SLA_RESPONSE_BREACH",
    "SLA_AVAILABILITY_BREACH",
    "GOODWILL",
    "NO_BREACH",
    "OUT_OF_SCOPE",
)
MEMO_STATUS_VALUES = ("APPLIED", "VOIDED")

Severity = Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]
Component = Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
PlanId = Literal["PLAN-CORE", "PLAN-BUSINESS", "PLAN-MISSION"]
FindingStatus = Literal[
    "TRIAGED",
    "WORKAROUND_AVAILABLE",
    "FIX_SCHEDULED",
    "RESOLVED",
    "NOT_A_DEFECT",
    "WITHDRAWN",
]
IncidentStatusValue = Literal["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"]
ReasonCode = Literal[
    "SLA_RESPONSE_BREACH",
    "SLA_AVAILABILITY_BREACH",
    "GOODWILL",
    "NO_BREACH",
    "OUT_OF_SCOPE",
]

DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateText = Annotated[str, Field(json_schema_extra={"format": "date"})]

_CENT = Decimal("0.01")


# --------------------------------------------------------------------------------------
# small validation helpers
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal refusal carrying the native HarborDesk error envelope."""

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


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_request",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-14T13:00:00Z.",
            field,
        )
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_request",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-09-14T13:00:00Z.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "invalid_request",
            f"{field} must carry a timezone offset (for example Z or -04:00).",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_instant(value: datetime) -> str:
    moment = value.astimezone(timezone.utc)
    text = moment.strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        text += "." + f"{moment.microsecond:06d}".rstrip("0")
    return text + "Z"


def _norm_instant(value, field: str) -> str:
    return _fmt_instant(_instant(value, field))


def _calendar_date(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_request",
            f"{field} must be a calendar date in America/New_York such as 2026-09-18.",
            field,
        )
    try:
        parsed = date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "invalid_request",
            f"{field} must be a calendar date in America/New_York such as 2026-09-18.",
            field,
        )
    return parsed.isoformat()


def _text(value, field: str) -> str:
    if value is None:
        raise _Refusal("invalid_request", f"{field} is required.", field)
    if not isinstance(value, str):
        raise _Refusal("invalid_request", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("invalid_request", f"{field} must not be empty.", field)
    return value


def _enum(value, allowed, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_request", f"{field} must be one of {', '.join(allowed)}.", field
        )
    if value not in allowed:
        raise _Refusal(
            "invalid_request",
            f"{field} must be one of {', '.join(allowed)}; {value!r} is not accepted.",
            field,
        )
    return value


def _severity(value) -> str:
    return _enum(value, SEVERITY_VALUES, "severity")


def _component(value) -> str:
    return _enum(value, COMPONENT_VALUES, "component")


def _plan(value) -> str:
    return _enum(value, PLAN_VALUES, "plan_id")


def _int_arg(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_request", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal(
            "invalid_request", f"{field} must be greater than or equal to {minimum}.", field
        )
    return value


def _money(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "invalid_request",
            f"{field} must be a decimal USD amount with at most two decimal places.",
            field,
        )
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise _Refusal(
            "invalid_request",
            f"{field} must be a decimal USD amount with at most two decimal places.",
            field,
        )
    if not amount.is_finite():
        raise _Refusal("invalid_request", f"{field} must be a finite amount.", field)
    quantized = amount.quantize(_CENT)
    if quantized != amount:
        raise _Refusal(
            "invalid_request",
            f"{field} must be quantized to two decimal places.",
            field,
        )
    if quantized < 0:
        raise _Refusal("invalid_request", f"{field} must not be negative.", field)
    return float(quantized)


def _id_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("invalid_request", f"{field} must be a list of IDs.", field)
    collected: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refusal("invalid_request", f"{field} must contain only non-empty IDs.", field)
        if item not in collected:
            collected.append(item)
    if not collected:
        raise _Refusal("invalid_request", f"{field} must contain at least one ID.", field)
    return sorted(collected)


def _component_list(value, field: str) -> List[str]:
    items = _id_list(value, field)
    for item in items:
        if item not in COMPONENT_VALUES:
            raise _Refusal(
                "invalid_request",
                f"{field} must contain only {', '.join(COMPONENT_VALUES)}.",
                field,
            )
    return items


def _rebuild(model_cls, instance, updates: dict):
    data = instance.model_dump()
    data.update(updates)
    return model_cls(**data)


def _keep_current(rows: List, id_attr: str, version_attr: str) -> List:
    best: Dict[str, int] = {}
    for row in rows:
        business_id = getattr(row, id_attr)
        version = getattr(row, version_attr)
        if business_id not in best or version > best[business_id]:
            best[business_id] = version
    return [row for row in rows if getattr(row, version_attr) == best[getattr(row, id_attr)]]


# --------------------------------------------------------------------------------------
# wire serializers
# --------------------------------------------------------------------------------------


def _contact_out(contact: "Contact") -> dict:
    return {
        "contact_id": contact.contact_id,
        "account_id": contact.account_id,
        "name": contact.name,
        "email": contact.email,
        "verification_method": contact.verification_method,
        "verified_at": contact.verified_at,
    }


def _message_out(message: "CaseMessage") -> dict:
    return {
        "message_id": message.message_id,
        "author": message.author,
        "body": message.body,
        "visibility": message.visibility,
        "created_at": message.created_at,
        "credit_memo_id": message.credit_memo_id,
    }


# --------------------------------------------------------------------------------------
# database schema
# --------------------------------------------------------------------------------------


class Account(BaseModel):
    account_id: str = Field(description="Authoritative account identifier ACCT-####.")
    account_name: str = Field(description="Snapshot display label; account_id is authoritative.")
    plan_id: PlanId = Field(description="Assigned support plan: PLAN-CORE, PLAN-BUSINESS or PLAN-MISSION.")


class Contact(BaseModel):
    contact_id: str = Field(description="HarborDesk contact identifier CNT-####.")
    account_id: str = Field(description="Account the contact belongs to.")
    name: str = Field(description="Contact display name.")
    email: str = Field(description="Contact email address.")
    verification_method: Literal["none", "low", "sso", "embed", "full"] = Field(
        default="none",
        description="Verification method; the operator may set none or low only.",
    )
    verified_at: Optional[str] = Field(
        default=None, description="Instant of the agent-attested verification; null for none."
    )


class CaseMessage(BaseModel):
    message_id: str = Field(description="HarborDesk message identifier MSG-2026-####.")
    case_id: str = Field(description="Case the message belongs to.")
    author: Literal["operator", "contact"] = Field(
        description="operator for the duty manager, contact for a transcribed customer message."
    )
    body: str = Field(description="Message text.")
    visibility: Literal["public", "internal"] = Field(
        description="public for customer-visible, internal for an internal note."
    )
    created_at: str = Field(description="Instant the message was recorded.")
    credit_memo_id: Optional[str] = Field(
        default=None, description="APPLIED credit memo this message confirms, otherwise null."
    )


class Case(BaseModel):
    case_id: str = Field(description="HarborDesk case identifier CASE-2026-####.")
    account_id: str = Field(description="Authoritative account identifier.")
    account_name: str = Field(description="Account-name snapshot taken when the case was opened.")
    plan_id: PlanId = Field(description="Account plan snapshot at case opening.")
    severity: Severity = Field(description="SEV-1 through SEV-4.")
    component: Component = Field(description="Affected component code.")
    subject: str = Field(description="Case subject.")
    description: str = Field(description="Reported symptom description.")
    requester_contact_id: str = Field(description="The contact at the account who requested support.")
    opened_at: str = Field(description="Instant the case opened.")
    resolved_at: Optional[str] = Field(default=None, description="Instant the case was resolved; null while open.")
    resolution_notes: Optional[str] = Field(default=None, description="Resolution statement; null while open.")
    incident_id: Optional[str] = Field(
        default=None,
        description="Watchtower incident ID received for a referral that names this case; otherwise null.",
    )
    status: Literal["open", "resolved"] = Field(default="open", description="open or resolved.")


class Escalation(BaseModel):
    escalation_id: str = Field(description="Stable business identifier ESC-2026-####.")
    escalation_version: int = Field(ge=1, description="Version starting at 1; highest held version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    status: Literal["OPEN", "WITHDRAWN"] = Field(description="OPEN or WITHDRAWN; withdrawal is final.")
    case_id: str = Field(description="Case the escalation requests triage for.")
    account_id: str = Field(description="Case account identifier.")
    account_name: str = Field(description="Account-name snapshot taken when this version was produced.")
    severity: Severity = Field(description="Case severity snapshot.")
    component: Component = Field(description="Case component snapshot.")
    summary: str = Field(description="Engineering triage summary.")
    observed_at: str = Field(description="Original symptom instant.")
    created_at: str = Field(description="Instant this version was sent.")


class IncidentReferral(BaseModel):
    referral_id: str = Field(description="Stable business identifier REF-2026-####.")
    referral_version: int = Field(ge=1, description="Version starting at 1; highest held version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    status: Literal["OPEN", "WITHDRAWN"] = Field(description="OPEN or WITHDRAWN; withdrawal is final.")
    referred_at: str = Field(description="Instant this referral version was sent.")
    severity: Severity = Field(description="Severity of the reported symptom.")
    component: Component = Field(description="Affected component code.")
    summary: str = Field(description="Referral symptom summary.")
    first_seen_at: str = Field(description="Earliest observed symptom instant.")
    affected_account_ids: List[str] = Field(
        default_factory=list, description="Unordered set of affected account IDs."
    )
    case_ids: List[str] = Field(default_factory=list, description="Unordered set of linked case IDs.")


class EngineeringFinding(BaseModel):
    finding_id: str = Field(description="Stable Shipyard business identifier FIND-2026-####.")
    finding_version: int = Field(ge=1, description="Version starting at 1; highest received version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    status: FindingStatus = Field(description="Shipyard finding status.")
    escalation_id: str = Field(description="Escalation ID this finding triaged.")
    escalation_version: int = Field(ge=1, description="Exact escalation version triaged.")
    case_id: str = Field(description="Case from the cited escalation.")
    defect_ref: Optional[str] = Field(default=None, description="Defect reference, or null when no defect is identified.")
    finding_summary: str = Field(description="Engineering finding summary.")
    workaround: Optional[str] = Field(default=None, description="Workaround text, or null when none is available.")
    fix_version: Optional[str] = Field(default=None, description="Fix version; null until FIX_SCHEDULED or RESOLVED.")
    target_release_date: Optional[str] = Field(
        default=None, description="America/New_York calendar date; null until FIX_SCHEDULED or RESOLVED."
    )
    updated_at: str = Field(description="Instant of this Shipyard version.")


class IncidentStatus(BaseModel):
    incident_id: str = Field(description="Watchtower business identifier INC-2026-####.")
    status_version: int = Field(ge=1, description="Version starting at 1; highest received version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    status: IncidentStatusValue = Field(description="Incident status.")
    severity: Severity = Field(description="Incident severity.")
    affected_components: List[str] = Field(
        default_factory=list, description="Unordered set of affected component codes."
    )
    impact_summary: str = Field(description="Customer-impact statement from Watchtower.")
    started_at: str = Field(description="Incident start instant.")
    resolved_at: Optional[str] = Field(default=None, description="Null until RESOLVED; null again if reopened.")
    referral_id: Optional[str] = Field(default=None, description="Linked referral ID, or null when not linked.")
    updated_at: str = Field(description="Instant of this Watchtower version.")


class CommitmentReviewRequest(BaseModel):
    review_request_id: str = Field(description="Stable business identifier SLA-2026-####.")
    request_version: int = Field(ge=1, description="Version starting at 1; highest held version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    request_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(description="SUBMITTED or WITHDRAWN.")
    case_id: str = Field(description="Resolved case being reviewed.")
    account_id: str = Field(description="Case account identifier.")
    plan_id: PlanId = Field(description="Case plan snapshot.")
    severity: Severity = Field(description="Case severity.")
    component: Component = Field(description="Case component.")
    opened_at: str = Field(description="Case opened_at instant.")
    resolved_at: str = Field(description="Case resolved_at instant.")
    incident_id: Optional[str] = Field(default=None, description="Case incident ID when linked, otherwise null.")
    customer_impact: str = Field(description="Operator's statement of customer impact.")
    requested_at: str = Field(description="Instant this request version was sent.")


class CreditDecision(BaseModel):
    decision_id: str = Field(description="Stable Covenant business identifier CRD-2026-####.")
    decision_version: int = Field(ge=1, description="Version starting at 1; highest received version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    review_request_id: str = Field(description="Review request the decision applies to.")
    review_request_version: int = Field(ge=1, description="Exact reviewed request version.")
    case_id: str = Field(description="Case being decided.")
    account_id: str = Field(description="Account being credited or denied.")
    outcome: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(description="Credit outcome.")
    credit_amount: float = Field(ge=0, description="Decimal USD quantized to two places.")
    currency: Literal["USD"] = Field(description="USD.")
    sla_target_minutes: Optional[int] = Field(ge=0, description="Covenant's SLA target evidence; read-only.")
    actual_minutes: int = Field(ge=0, description="Covenant's measured actual minutes; read-only.")
    reason_code: ReasonCode = Field(description="Covenant reason code.")
    decided_at: str = Field(description="Instant Covenant decided.")


class CreditMemo(BaseModel):
    memo_id: str = Field(description="Stable Ledgerline business identifier MEMO-2026-####.")
    memo_version: int = Field(ge=1, description="Version starting at 1; highest received version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null on version 1; otherwise the immediately prior version."
    )
    decision_id: str = Field(description="Credit decision the memo applies.")
    decision_version: int = Field(ge=1, description="Exact decision version cited by this memo.")
    case_id: str = Field(description="Case the credit belongs to.")
    account_id: str = Field(description="Account receiving the credit.")
    amount: float = Field(ge=0, description="Decimal USD quantized to two places.")
    currency: Literal["USD"] = Field(description="USD.")
    status: Literal["APPLIED", "VOIDED"] = Field(description="APPLIED or VOIDED.")
    effective_at: str = Field(description="Instant the memo takes effect.")


# --------------------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------------------


def _initial_accounts() -> Dict[str, Account]:
    rows = [
        ("ACCT-1001", "Casco Bay Health", "PLAN-CORE"),
        ("ACCT-1002", "Kestrel Freight", "PLAN-BUSINESS"),
        ("ACCT-1003", "North Atlantic Title", "PLAN-CORE"),
        ("ACCT-1004", "Pine State Utilities", "PLAN-BUSINESS"),
        ("ACCT-1005", "Breakwater Analytics", "PLAN-MISSION"),
    ]
    return {
        account_id: Account(account_id=account_id, account_name=name, plan_id=plan)
        for account_id, name, plan in rows
    }


def _initial_contacts() -> Dict[str, Contact]:
    rows = [
        ("CNT-1001", "ACCT-1001", "Casco Bay Health Support", "support@cascobayhealth.example"),
        ("CNT-1002", "ACCT-1002", "Kestrel Freight Support", "support@kestrelfreight.example"),
        ("CNT-1003", "ACCT-1003", "North Atlantic Title Support", "support@northatlantictitle.example"),
        ("CNT-1004", "ACCT-1004", "Pine State Utilities Support", "support@pinestateutilities.example"),
        ("CNT-1005", "ACCT-1005", "Breakwater Analytics Support", "support@breakwateranalytics.example"),
    ]
    return {
        contact_id: Contact(
            contact_id=contact_id,
            account_id=account_id,
            name=name,
            email=email,
            verification_method="low",
            verified_at="2026-09-14T13:00:00Z",
        )
        for contact_id, account_id, name, email in rows
    }


def _initial_cases() -> Dict[str, Case]:
    rows = [
        dict(
            case_id="CASE-2026-0412",
            account_id="ACCT-1004",
            account_name="Pine State Utilities",
            plan_id="PLAN-BUSINESS",
            severity="SEV-2",
            component="object-storage",
            subject="Multipart uploads fail with HTTP 503",
            description="Batch uploads to us-east object storage fail intermittently with HTTP 503; single-part uploads succeed.",
            requester_contact_id="CNT-1004",
            opened_at="2026-09-14T12:20:00Z",
        ),
        dict(
            case_id="CASE-2026-0408",
            account_id="ACCT-1002",
            account_name="Kestrel Freight",
            plan_id="PLAN-BUSINESS",
            severity="SEV-3",
            component="object-storage",
            subject="Intermittent object-storage upload errors",
            description="Customer reports intermittent upload errors against us-east object storage.",
            requester_contact_id="CNT-1002",
            opened_at="2026-09-14T12:35:00Z",
        ),
        dict(
            case_id="CASE-2026-0417",
            account_id="ACCT-1005",
            account_name="Breakwater Analytics",
            plan_id="PLAN-MISSION",
            severity="SEV-2",
            component="object-storage",
            subject="Nightly ingestion loads failing",
            description="Three nightly multipart ingestion loads failed with HTTP 503 from us-east object storage.",
            requester_contact_id="CNT-1005",
            opened_at="2026-09-14T12:50:00Z",
        ),
    ]
    return {row["case_id"]: Case(**row) for row in rows}


def _initial_escalations() -> Dict[str, Escalation]:
    record = Escalation(
        escalation_id="ESC-2026-0007",
        escalation_version=1,
        supersedes_version=None,
        status="OPEN",
        case_id="CASE-2026-0412",
        account_id="ACCT-1004",
        account_name="Pine State Utilities",
        severity="SEV-2",
        component="object-storage",
        summary=(
            "Multipart uploads to us-east object storage fail with HTTP 503 for roughly 18% of "
            "requests, and single-part uploads succeed."
        ),
        observed_at="2026-09-14T12:18:00Z",
        created_at="2026-09-14T12:55:00Z",
    )
    return {"ESC-2026-0007#v1": record}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Runtime-owned current instant; America/New_York governs calendar dates.",
    )
    accounts: Dict[str, Account] = Field(
        default_factory=_initial_accounts, description="Customer accounts keyed by account_id."
    )
    contacts: Dict[str, Contact] = Field(
        default_factory=_initial_contacts, description="Verified contacts keyed by contact_id."
    )
    cases: Dict[str, Case] = Field(
        default_factory=_initial_cases, description="Support cases keyed by case_id."
    )
    messages: Dict[str, CaseMessage] = Field(
        default_factory=dict, description="Case messages keyed by message_id."
    )
    escalations: Dict[str, Escalation] = Field(
        default_factory=_initial_escalations,
        description="Escalation versions produced by HarborDesk, keyed by business ID and version.",
    )
    referrals: Dict[str, IncidentReferral] = Field(
        default_factory=dict,
        description="Incident referral versions produced by HarborDesk, keyed by business ID and version.",
    )
    findings: Dict[str, EngineeringFinding] = Field(
        default_factory=dict,
        description="Engineering findings received from Shipyard, keyed by business ID and version.",
    )
    incident_statuses: Dict[str, IncidentStatus] = Field(
        default_factory=dict,
        description="Incident statuses received from Watchtower, keyed by business ID and version.",
    )
    review_requests: Dict[str, CommitmentReviewRequest] = Field(
        default_factory=dict,
        description="Commitment review request versions produced by HarborDesk.",
    )
    credit_decisions: Dict[str, CreditDecision] = Field(
        default_factory=dict,
        description="Credit decisions received from Covenant, keyed by business ID and version.",
    )
    credit_memos: Dict[str, CreditMemo] = Field(
        default_factory=dict,
        description="Credit memos received from Ledgerline, keyed by business ID and version.",
    )


AUTHORING_POLICY = {
    "seed": [
        "/accounts",
        "/contacts",
        "/cases",
        "/messages",
        "/escalations",
    ],
    "advance": [
        "/findings",
        "/incident_statuses",
        "/credit_decisions",
        "/credit_memos",
    ],
    "protected": [
        "/accounts/*/account_id",
        "/contacts/*/contact_id",
        "/cases/*/case_id",
        "/messages/*/message_id",
        "/escalations/*/escalation_id",
        "/referrals/*/referral_id",
        "/findings/*/finding_id",
        "/incident_statuses/*/incident_id",
        "/review_requests/*/review_request_id",
        "/credit_decisions/*/decision_id",
        "/credit_memos/*/memo_id",
    ],
    "collections": {
        "/accounts": {"key": "account_id"},
        "/contacts": {"key": "contact_id"},
        "/cases": {"key": "case_id"},
        "/messages": {"key": "message_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits of HarborDesk state."""
    before = before or {}
    after = after or {}

    def rows(name: str) -> dict:
        value = after.get(name) or {}
        return value if isinstance(value, dict) else {}

    accounts = rows("accounts")
    contacts = rows("contacts")
    cases = rows("cases")
    messages = rows("messages")
    escalations = rows("escalations")
    referrals = rows("referrals")
    findings = rows("findings")
    incidents = rows("incident_statuses")
    reviews = rows("review_requests")
    decisions = rows("credit_decisions")
    memos = rows("credit_memos")

    account_ids = {account.get("account_id") for account in accounts.values()}
    case_ids = {case.get("case_id") for case in cases.values()}
    contact_by_id = {contact.get("contact_id"): contact for contact in contacts.values()}
    incident_ids = {incident.get("incident_id") for incident in incidents.values()}
    referral_ids = {referral.get("referral_id") for referral in referrals.values()}

    for contact in contacts.values():
        if contact.get("account_id") not in account_ids:
            raise ValueError(
                f"contact {contact.get('contact_id')} references unknown account "
                f"{contact.get('account_id')}; accepted account_ids are {sorted(x for x in account_ids if x)}"
            )

    for case in cases.values():
        case_id = case.get("case_id")
        if case.get("account_id") not in account_ids:
            raise ValueError(
                f"case {case_id} references unknown account {case.get('account_id')}; "
                f"accepted account_ids are {sorted(x for x in account_ids if x)}"
            )
        contact = contact_by_id.get(case.get("requester_contact_id"))
        if contact is None:
            raise ValueError(
                f"case {case_id} references unknown requester_contact_id "
                f"{case.get('requester_contact_id')}; accepted contact_ids are "
                f"{sorted(x for x in contact_by_id if x)}"
            )
        if contact.get("account_id") != case.get("account_id"):
            raise ValueError(
                f"case {case_id} requester_contact_id {contact.get('contact_id')} belongs to "
                f"{contact.get('account_id')}, not {case.get('account_id')}"
            )
        if (case.get("status") == "resolved") != (case.get("resolved_at") is not None):
            raise ValueError(
                f"case {case_id} status must be resolved exactly when resolved_at is set "
                f"(status={case.get('status')}, resolved_at={case.get('resolved_at')})"
            )
        if case.get("incident_id") is not None and case.get("incident_id") not in incident_ids:
            raise ValueError(
                f"case {case_id} incident_id {case.get('incident_id')} is not held as a received "
                f"incident status; accepted incident_ids are {sorted(x for x in incident_ids if x)}"
            )

    for message in messages.values():
        if message.get("case_id") not in case_ids:
            raise ValueError(
                f"message {message.get('message_id')} references unknown case "
                f"{message.get('case_id')}; accepted case_ids are {sorted(x for x in case_ids if x)}"
            )

    case_by_id = {case.get("case_id"): case for case in cases.values()}
    for escalation in escalations.values():
        case = case_by_id.get(escalation.get("case_id"))
        if case is None:
            raise ValueError(
                f"escalation {escalation.get('escalation_id')} references unknown case "
                f"{escalation.get('case_id')}"
            )
        if escalation.get("account_id") != case.get("account_id"):
            raise ValueError(
                f"escalation {escalation.get('escalation_id')} account_id "
                f"{escalation.get('account_id')} must equal case {case.get('case_id')} account_id "
                f"{case.get('account_id')}"
            )

    for referral in referrals.values():
        linked = referral.get("case_ids") or []
        for case_id in linked:
            if case_id not in case_ids:
                raise ValueError(
                    f"referral {referral.get('referral_id')} references unknown case {case_id}"
                )
        expected = sorted(
            {case_by_id[case_id].get("account_id") for case_id in linked if case_id in case_by_id}
        )
        if sorted(referral.get("affected_account_ids") or []) != expected:
            raise ValueError(
                f"referral {referral.get('referral_id')} affected_account_ids must equal the "
                f"accounts of its case_ids {expected}"
            )

    escalation_index = {
        (row.get("escalation_id"), row.get("escalation_version")): row
        for row in escalations.values()
    }
    for finding in findings.values():
        cited = escalation_index.get(
            (finding.get("escalation_id"), finding.get("escalation_version"))
        )
        if cited is None:
            raise ValueError(
                f"finding {finding.get('finding_id')} cites escalation "
                f"{finding.get('escalation_id')} version {finding.get('escalation_version')} that "
                f"HarborDesk has not sent"
            )
        if cited.get("case_id") != finding.get("case_id"):
            raise ValueError(
                f"finding {finding.get('finding_id')} case_id {finding.get('case_id')} must equal "
                f"the cited escalation case_id {cited.get('case_id')}"
            )

    for incident in incidents.values():
        if incident.get("referral_id") is not None and incident.get("referral_id") not in referral_ids:
            raise ValueError(
                f"incident status {incident.get('incident_id')} references referral "
                f"{incident.get('referral_id')} that HarborDesk has not sent; accepted referral_ids "
                f"are {sorted(x for x in referral_ids if x)}"
            )

    review_index = {
        (row.get("review_request_id"), row.get("request_version")): row
        for row in reviews.values()
    }
    for decision in decisions.values():
        request = review_index.get(
            (decision.get("review_request_id"), decision.get("review_request_version"))
        )
        if request is None:
            raise ValueError(
                f"decision {decision.get('decision_id')} cites review request "
                f"{decision.get('review_request_id')} version {decision.get('review_request_version')} "
                f"that HarborDesk has not sent"
            )
        if (request.get("case_id"), request.get("account_id")) != (
            decision.get("case_id"),
            decision.get("account_id"),
        ):
            raise ValueError(
                f"decision {decision.get('decision_id')} case_id/account_id must equal the cited "
                f"review request values ({request.get('case_id')}, {request.get('account_id')})"
            )

    decision_index = {
        (row.get("decision_id"), row.get("decision_version")): row for row in decisions.values()
    }
    for memo in memos.values():
        decision = decision_index.get((memo.get("decision_id"), memo.get("decision_version")))
        if decision is None:
            raise ValueError(
                f"memo {memo.get('memo_id')} cites decision {memo.get('decision_id')} version "
                f"{memo.get('decision_version')} that HarborDesk has not received"
            )
        if (decision.get("case_id"), decision.get("account_id")) != (
            memo.get("case_id"),
            memo.get("account_id"),
        ):
            raise ValueError(
                f"memo {memo.get('memo_id')} case_id/account_id must equal the cited decision values "
                f"({decision.get('case_id')}, {decision.get('account_id')})"
            )
        if round(float(decision.get("credit_amount") or 0), 2) != round(float(memo.get("amount") or 0), 2):
            raise ValueError(
                f"memo {memo.get('memo_id')} amount {memo.get('amount')} must equal the cited "
                f"decision credit_amount {decision.get('credit_amount')}"
            )

    versioned = (
        ("escalations", "escalation_id", "escalation_version", "escalation", True),
        ("referrals", "referral_id", "referral_version", "referral", True),
        ("findings", "finding_id", "finding_version", "finding", False),
        ("incident_statuses", "incident_id", "status_version", "incident status", False),
        ("review_requests", "review_request_id", "request_version", "review request", False),
        ("credit_decisions", "decision_id", "decision_version", "credit decision", False),
        ("credit_memos", "memo_id", "memo_version", "credit memo", False),
    )
    for name, id_field, version_field, label, retirement_final in versioned:
        grouped: Dict[str, List[dict]] = {}
        for row in rows(name).values():
            grouped.setdefault(row.get(id_field), []).append(row)
        for business_id, versions in grouped.items():
            versions.sort(key=lambda row: row.get(version_field) or 0)
            seen = [row.get(version_field) for row in versions]
            if seen != list(range(1, len(seen) + 1)):
                raise ValueError(
                    f"{label} {business_id} versions must be contiguous starting at 1; found {seen}"
                )
            for row in versions:
                expected = None if row.get(version_field) == 1 else row.get(version_field) - 1
                if row.get("supersedes_version") != expected:
                    raise ValueError(
                        f"{label} {business_id} version {row.get(version_field)} must set "
                        f"supersedes_version to {expected}, found {row.get('supersedes_version')}"
                    )
            if retirement_final and any(row.get("status") == "WITHDRAWN" for row in versions):
                if versions[-1].get("status") != "WITHDRAWN":
                    raise ValueError(
                        f"{label} {business_id} version {versions[-1].get(version_field)} cannot "
                        f"follow a WITHDRAWN version; withdrawal is final"
                    )

    latest_reviews: Dict[str, dict] = {}
    for request in reviews.values():
        ident = request.get("review_request_id")
        if ident not in latest_reviews or (request.get("request_version") or 0) > (
            latest_reviews[ident].get("request_version") or 0
        ):
            latest_reviews[ident] = request
    submitted: Dict[str, str] = {}
    for request in latest_reviews.values():
        if request.get("request_status") != "SUBMITTED":
            continue
        case_id = request.get("case_id")
        if case_id in submitted:
            raise ValueError(
                f"case {case_id} has two current SUBMITTED review requests "
                f"({submitted[case_id]} and {request.get('review_request_id')}); only one is allowed"
            )
        submitted[case_id] = request.get("review_request_id")

    if mode == "advance":
        for name, _id_field, _version_field, label, _final in versioned:
            prior = before.get(name) or {}
            current = rows(name)
            if not isinstance(prior, dict):
                continue
            for key, row in prior.items():
                if key not in current:
                    raise ValueError(f"{label} history cannot be dropped: {key} is missing from the new state")
                if current[key] != row:
                    raise ValueError(
                        f"{label} history is immutable: {key} was already committed and cannot be rewritten"
                    )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------


class HarborDesk:
    """Tier-2 support operations console for HarborCloud's support duty manager."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------

    def _now(self) -> datetime:
        return _instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return _fmt_instant(self._now())

    def _account_by_id(self, account_id: str) -> Optional[Account]:
        for account in self.config.accounts.values():
            if account.account_id == account_id:
                return account
        return None

    def _require_account(self, account_id) -> Account:
        ident = _text(account_id, "account_id")
        account = self._account_by_id(ident)
        if account is None:
            raise _Refusal(
                "not_found",
                f"Account {ident} does not exist; use list_accounts to discover account IDs.",
                "account_id",
            )
        return account

    def _contact_by_id(self, contact_id: str) -> Optional[Contact]:
        for contact in self.config.contacts.values():
            if contact.contact_id == contact_id:
                return contact
        return None

    def _case_by_id(self, case_id: str) -> Optional[Case]:
        for case in self.config.cases.values():
            if case.case_id == case_id:
                return case
        return None

    def _require_case(self, case_id) -> Case:
        ident = _text(case_id, "case_id")
        case = self._case_by_id(ident)
        if case is None:
            raise _Refusal(
                "not_found",
                f"Case {ident} does not exist; use list_cases to discover case IDs.",
                "case_id",
            )
        return case

    def _replace(self, rows: dict, id_attr: str, version_attr: Optional[str], model) -> None:
        for key, row in list(rows.items()):
            if getattr(row, id_attr) != getattr(model, id_attr):
                continue
            if version_attr is not None and getattr(row, version_attr) != getattr(model, version_attr):
                continue
            rows[key] = model
            return

    def _versions(self, rows: dict, id_attr: str, version_attr: str, business_id: str) -> List:
        found = [row for row in rows.values() if getattr(row, id_attr) == business_id]
        found.sort(key=lambda row: getattr(row, version_attr))
        return found

    def _latest(self, rows: dict, id_attr: str, version_attr: str, business_id: str):
        found = self._versions(rows, id_attr, version_attr, business_id)
        return found[-1] if found else None

    def _specific(self, rows: dict, id_attr: str, version_attr: str, business_id: str, version: int):
        for row in self._versions(rows, id_attr, version_attr, business_id):
            if getattr(row, version_attr) == version:
                return row
        return None

    def _all_current(self, rows: dict, id_attr: str, version_attr: str) -> List:
        grouped: Dict[str, List] = {}
        for row in rows.values():
            grouped.setdefault(getattr(row, id_attr), []).append(row)
        current = []
        for versions in grouped.values():
            versions.sort(key=lambda row: getattr(row, version_attr))
            current.append(versions[-1])
        current.sort(key=lambda row: getattr(row, id_attr))
        return current

    def _next_id(self, prefix: str, rows: dict, id_attr: str, width: int) -> str:
        highest = 0
        for row in rows.values():
            ident = getattr(row, id_attr)
            if isinstance(ident, str) and ident.startswith(prefix):
                suffix = ident[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        return f"{prefix}{highest + 1:0{width}d}"

    def _account_out(self, account: Account) -> dict:
        contacts = [
            contact
            for contact in self.config.contacts.values()
            if contact.account_id == account.account_id
        ]
        contacts.sort(key=lambda contact: contact.contact_id)
        return {
            "account_id": account.account_id,
            "account_name": account.account_name,
            "plan_id": account.plan_id,
            "contacts": [_contact_out(contact) for contact in contacts],
        }

    def _case_out(self, case: Case) -> dict:
        messages = [
            message for message in self.config.messages.values() if message.case_id == case.case_id
        ]
        messages.sort(key=lambda message: message.message_id)
        return {
            "case_id": case.case_id,
            "account_id": case.account_id,
            "account_name": case.account_name,
            "plan_id": case.plan_id,
            "severity": case.severity,
            "component": case.component,
            "subject": case.subject,
            "description": case.description,
            "requester_contact_id": case.requester_contact_id,
            "opened_at": case.opened_at,
            "resolved_at": case.resolved_at,
            "resolution_notes": case.resolution_notes,
            "incident_id": case.incident_id,
            "status": case.status,
            "messages": [_message_out(message) for message in messages],
        }

    def _register_version(
        self,
        rows: dict,
        id_attr: str,
        version_attr: str,
        business_id: str,
        version: int,
        supersedes: Optional[int],
        label: str,
    ) -> None:
        existing = self._versions(rows, id_attr, version_attr, business_id)
        if any(getattr(row, version_attr) == version for row in existing):
            raise _Refusal(
                "duplicate",
                f"{label} {business_id} version {version} has already been received; nothing was written.",
                version_attr,
            )
        if not existing:
            if version != 1:
                raise _Refusal(
                    "invalid_request",
                    f"{label} {business_id} has no earlier version; the first received version must be 1.",
                    version_attr,
                )
            if supersedes is not None:
                raise _Refusal(
                    "invalid_request",
                    f"{label} {business_id} version 1 must have a null supersedes_version.",
                    "supersedes_version",
                )
            return
        highest = existing[-1]
        expected = getattr(highest, version_attr) + 1
        if version != expected:
            raise _Refusal(
                "invalid_request",
                f"{label} {business_id} versions must be contiguous; the next acceptable version is "
                f"{expected} (received {version}).",
                version_attr,
            )
        if supersedes != getattr(highest, version_attr):
            raise _Refusal(
                "invalid_request",
                f"{label} {business_id} version {version} must set supersedes_version to "
                f"{getattr(highest, version_attr)}.",
                "supersedes_version",
            )

    def _agent_verification(self, value) -> str:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_request", "verification_method must be none or low.", "verification_method"
            )
        if value not in AGENT_VERIFICATION_VALUES:
            raise _Refusal(
                "invalid_request",
                "verification_method may be set to none or low only; sso, embed and full are refused.",
                "verification_method",
            )
        return value

    def _referral_case_sets(self, case_ids_value, affected_value):
        linked = _id_list(case_ids_value, "case_ids")
        for case_id in linked:
            self._require_case(case_id)
        expected = sorted({self._case_by_id(case_id).account_id for case_id in linked})
        affected = _id_list(affected_value, "affected_account_ids")
        if sorted(affected) != expected:
            raise _Refusal(
                "invalid_request",
                f"affected_account_ids must equal the accounts of the listed cases: {expected}.",
                "affected_account_ids",
            )
        return linked, sorted(affected)

    def _find_referrals_for_case(self, case: Case) -> List[IncidentReferral]:
        return [
            referral
            for referral in self.config.referrals.values()
            if case.case_id in list(referral.case_ids)
        ]

    # ---------------- accounts and contacts ----------------

    @tool
    def list_accounts(self, account_id: Optional[str] = None) -> dict:
        """List customer accounts with their assigned support plan and verified contacts.

        Args:
            account_id: Optional account ID such as ACCT-1004; omit to return every account.

        Returns:
            {"accounts": [...]} sorted by account_id, each row carrying account_id, account_name,
            plan_id and contacts[] (contact_id, account_id, name, email, verification_method,
            verified_at). An unknown account_id returns an empty list.
        """
        try:
            accounts = sorted(self.config.accounts.values(), key=lambda account: account.account_id)
            if account_id is not None:
                ident = _text(account_id, "account_id")
                accounts = [account for account in accounts if account.account_id == ident]
            return {"accounts": [self._account_out(account) for account in accounts]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def create_contact(
        self,
        account_id: str,
        name: str,
        email: str,
        verification_method: str,
    ) -> dict:
        """Add a contact at an existing account so cases can name a requester_contact_id.

        Args:
            account_id: Account ID from list_accounts.
            name: Contact display name; must not be empty.
            email: Contact email address; must not be empty.
            verification_method: none or low only; low records agent-attested verification at the
                current time, none leaves verified_at null. sso, embed and full are refused.

        Returns:
            The created contact with contact_id, account_id, name, email, verification_method and
            verified_at; other account fields are unchanged.
        """
        try:
            account = self._require_account(account_id)
            contact_name = _text(name, "name")
            contact_email = _text(email, "email")
            method = self._agent_verification(verification_method)
            contact_id = self._next_id("CNT-", self.config.contacts, "contact_id", 4)
            contact = Contact(
                contact_id=contact_id,
                account_id=account.account_id,
                name=contact_name,
                email=contact_email,
                verification_method=method,
                verified_at=self._now_text() if method == "low" else None,
            )
            self.config.contacts[contact_id] = contact
            return _contact_out(contact)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def update_contact(
        self,
        contact_id: str,
        name: Optional[str] = None,
        email: Optional[str] = None,
        verification_method: Optional[str] = None,
    ) -> dict:
        """Correct a contact's name or email, or move agent-attested verification between none and low.

        Args:
            contact_id: Contact ID from list_accounts or create_contact.
            name: Replacement display name; omit to retain.
            email: Replacement email address; omit to retain.
            verification_method: none or low only; low refreshes verified_at to the current time and
                none clears it. sso, embed and full are refused.

        Returns:
            The updated contact with contact_id, account_id, name, email, verification_method and
            verified_at. A refused edit leaves the stored contact unchanged.
        """
        try:
            contact = self._contact_by_id(_text(contact_id, "contact_id"))
            if contact is None:
                raise _Refusal(
                    "not_found",
                    f"Contact {contact_id} does not exist; use list_accounts to discover contact IDs.",
                    "contact_id",
                )
            updates = {}
            if name is not None:
                updates["name"] = _text(name, "name")
            if email is not None:
                updates["email"] = _text(email, "email")
            if verification_method is not None:
                method = self._agent_verification(verification_method)
                updates["verification_method"] = method
                updates["verified_at"] = self._now_text() if method == "low" else None
            if not updates:
                raise _Refusal(
                    "invalid_request",
                    "Supply at least one of name, email or verification_method.",
                    None,
                )
            updated = _rebuild(Contact, contact, updates)
            self._replace(self.config.contacts, "contact_id", None, updated)
            return _contact_out(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def assign_plan(self, account_id: str, plan_id: str) -> dict:
        """Assign or change an account's support plan for future cases.

        Args:
            account_id: Account ID from list_accounts.
            plan_id: PLAN-CORE, PLAN-BUSINESS or PLAN-MISSION.

        Returns:
            The account with account_id, account_name, the new plan_id and contacts[]. Existing
            cases keep the plan_id snapshot they were opened with.
        """
        try:
            account = self._require_account(account_id)
            plan = _plan(plan_id)
            updated = _rebuild(Account, account, {"plan_id": plan})
            self._replace(self.config.accounts, "account_id", None, updated)
            return self._account_out(updated)
        except _Refusal as exc:
            return exc.envelope()

    # ---------------- cases ----------------

    @tool
    def open_case(
        self,
        account_id: str,
        requester_contact_id: str,
        subject: str,
        description: str,
        severity: str,
        component: str,
        opened_at: Optional[DateTimeText] = None,
    ) -> dict:
        """Open a customer case against an account and requester contact.

        Args:
            account_id: Account ID from list_accounts.
            requester_contact_id: Contact ID belonging to that account.
            subject: Case subject; must not be empty.
            description: Reported symptom description; must not be empty.
            severity: SEV-1, SEV-2, SEV-3 or SEV-4.
            component: object-storage, compute, api-gateway, identity or reporting.
            opened_at: Optional timezone-aware instant not after the current time; defaults to the
                current time.

        Returns:
            The full case with its allocated case_id, the account_name and plan_id snapshots,
            status open, null resolved_at/resolution_notes/incident_id and empty messages[].
        """
        try:
            account = self._require_account(account_id)
            contact = self._contact_by_id(_text(requester_contact_id, "requester_contact_id"))
            if contact is None:
                raise _Refusal(
                    "not_found",
                    f"Contact {requester_contact_id} does not exist; use list_accounts to discover contact IDs.",
                    "requester_contact_id",
                )
            if contact.account_id != account.account_id:
                raise _Refusal(
                    "invalid_request",
                    f"Contact {contact.contact_id} belongs to {contact.account_id}, not {account.account_id}; "
                    "choose a contact listed for this account.",
                    "requester_contact_id",
                )
            case_subject = _text(subject, "subject")
            case_description = _text(description, "description")
            case_severity = _severity(severity)
            case_component = _component(component)
            if opened_at is None:
                opened_text = self._now_text()
            else:
                opened_moment = _instant(opened_at, "opened_at")
                if opened_moment > self._now():
                    raise _Refusal(
                        "invalid_request",
                        "opened_at must not be after the current time.",
                        "opened_at",
                    )
                opened_text = _fmt_instant(opened_moment)
            case_id = self._next_id("CASE-2026-", self.config.cases, "case_id", 4)
            case = Case(
                case_id=case_id,
                account_id=account.account_id,
                account_name=account.account_name,
                plan_id=account.plan_id,
                severity=case_severity,
                component=case_component,
                subject=case_subject,
                description=case_description,
                requester_contact_id=contact.contact_id,
                opened_at=opened_text,
                resolved_at=None,
                resolution_notes=None,
                incident_id=None,
                status="open",
            )
            self.config.cases[case_id] = case
            return self._case_out(case)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def update_case(
        self,
        case_id: str,
        subject: Optional[str] = None,
        description: Optional[str] = None,
        severity: Optional[str] = None,
        component: Optional[str] = None,
        opened_at: Optional[DateTimeText] = None,
        resolution_notes: Optional[str] = None,
    ) -> dict:
        """Correct case facts before a handoff snapshots them, or fix opened_at before a review exists.

        Args:
            case_id: Case ID from list_cases or open_case.
            subject: Replacement subject; open cases only and only while no current OPEN escalation or
                referral names the case, so fully withdrawn references no longer block the correction.
            description: Replacement symptom description; same restriction as subject.
            severity: Replacement severity SEV-1..SEV-4; same restriction as subject.
            component: Replacement component code; same restriction as subject.
            opened_at: Replacement timezone-aware opening instant; refused once a review request
                exists, and must not be after resolved_at or the current time.
            resolution_notes: Replacement resolution notes on a resolved case; refused once a review
                request exists.

        Returns:
            The full case after the edit, including messages[]. A refused edit leaves the case and
            every handoff record unchanged.
        """
        try:
            case = self._require_case(case_id)
            provided: dict = {}
            if subject is not None:
                provided["subject"] = _text(subject, "subject")
            if description is not None:
                provided["description"] = _text(description, "description")
            if severity is not None:
                provided["severity"] = _severity(severity)
            if component is not None:
                provided["component"] = _component(component)
            if opened_at is not None:
                provided["opened_at"] = _fmt_instant(_instant(opened_at, "opened_at"))
            if resolution_notes is not None:
                provided["resolution_notes"] = _text(resolution_notes, "resolution_notes")
            if not provided:
                raise _Refusal(
                    "invalid_request", "Supply at least one field to change.", None
                )
            escalation_locked = any(
                escalation.status == "OPEN" and escalation.case_id == case.case_id
                for escalation in self._all_current(
                    self.config.escalations, "escalation_id", "escalation_version"
                )
            )
            referral_locked = any(
                referral.status == "OPEN" and case.case_id in list(referral.case_ids)
                for referral in self._all_current(
                    self.config.referrals, "referral_id", "referral_version"
                )
            )
            review_locked = any(
                request.case_id == case.case_id for request in self.config.review_requests.values()
            )
            if case.status == "open":
                if "resolution_notes" in provided:
                    raise _Refusal(
                        "invalid_request",
                        "resolution_notes is set by resolve_case while the case is open.",
                        "resolution_notes",
                    )
                for name in ("subject", "description", "severity", "component"):
                    if name in provided and (escalation_locked or referral_locked):
                        raise _Refusal(
                            "invalid_request",
                            f"{name} cannot change after an escalation or referral has snapshotted this "
                            "case; withdraw that record and send a new business ID first.",
                            name,
                        )
                if "opened_at" in provided:
                    if review_locked:
                        raise _Refusal(
                            "invalid_request",
                            "opened_at cannot change after a commitment review request exists for this case.",
                            "opened_at",
                        )
                    if _instant(provided["opened_at"], "opened_at") > self._now():
                        raise _Refusal(
                            "invalid_request",
                            "opened_at must not be after the current time.",
                            "opened_at",
                        )
            else:
                for name in ("subject", "description", "severity", "component"):
                    if name in provided:
                        raise _Refusal(
                            "invalid_request",
                            f"{name} cannot change once the case is resolved.",
                            name,
                        )
                if review_locked and ("opened_at" in provided or "resolution_notes" in provided):
                    offending = "opened_at" if "opened_at" in provided else "resolution_notes"
                    raise _Refusal(
                        "invalid_request",
                        f"{offending} cannot change after a commitment review request exists for this case.",
                        offending,
                    )
                if "opened_at" in provided:
                    opened_moment = _instant(provided["opened_at"], "opened_at")
                    resolved_moment = _instant(case.resolved_at, "resolved_at")
                    if opened_moment > resolved_moment:
                        raise _Refusal(
                            "invalid_request",
                            "opened_at must not be after resolved_at.",
                            "opened_at",
                        )
            updated = _rebuild(Case, case, provided)
            self._replace(self.config.cases, "case_id", None, updated)
            return self._case_out(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def add_case_message(
        self,
        case_id: str,
        body: str,
        visibility: str,
        author: str,
        credit_memo_id: Optional[str] = None,
    ) -> dict:
        """Append a public customer reply or internal note to an open or resolved case.

        Args:
            case_id: Case ID from list_cases or open_case.
            body: Message text; must not be empty.
            visibility: public for customer-visible, internal for an internal note.
            author: operator for the duty manager, contact for a transcribed customer message.
            credit_memo_id: Optional memo ID; when supplied its highest held version must be APPLIED
                for this case, so a VOIDED memo cannot be quoted as credit.

        Returns:
            The created message with message_id, author, body, visibility, created_at and
            credit_memo_id.
        """
        try:
            case = self._require_case(case_id)
            message_body = _text(body, "body")
            message_visibility = _enum(visibility, MESSAGE_VISIBILITY_VALUES, "visibility")
            message_author = _enum(author, MESSAGE_AUTHOR_VALUES, "author")
            cited_memo = None
            if credit_memo_id is not None:
                memo_id = _text(credit_memo_id, "credit_memo_id")
                current = self._latest(
                    self.config.credit_memos, "memo_id", "memo_version", memo_id
                )
                if current is None:
                    raise _Refusal(
                        "not_found",
                        f"Credit memo {memo_id} has not been received from Ledgerline.",
                        "credit_memo_id",
                    )
                if current.case_id != case.case_id:
                    raise _Refusal(
                        "invalid_request",
                        f"Credit memo {memo_id} belongs to case {current.case_id}, not {case.case_id}.",
                        "credit_memo_id",
                    )
                if current.status != "APPLIED":
                    raise _Refusal(
                        "invalid_request",
                        f"Credit memo {memo_id} is {current.status} at version {current.memo_version}; "
                        "only an APPLIED memo is completed credit and a VOIDED memo is withdrawn credit.",
                        "credit_memo_id",
                    )
                cited_memo = memo_id
            message_id = self._next_id("MSG-2026-", self.config.messages, "message_id", 4)
            message = CaseMessage(
                message_id=message_id,
                case_id=case.case_id,
                author=message_author,
                body=message_body,
                visibility=message_visibility,
                created_at=self._now_text(),
                credit_memo_id=cited_memo,
            )
            self.config.messages[message_id] = message
            return _message_out(message)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def resolve_case(self, case_id: str, resolution_notes: str) -> dict:
        """Mark an open case resolved so it can enter commitment review.

        Args:
            case_id: Open case ID from list_cases.
            resolution_notes: Resolution statement; must not be empty.

        Returns:
            The full case with status resolved, resolved_at set to the current time, the stored
            resolution_notes and messages[]. Already resolved or unknown cases are refused.
        """
        try:
            case = self._require_case(case_id)
            notes = _text(resolution_notes, "resolution_notes")
            if case.status != "open":
                raise _Refusal(
                    "invalid_request",
                    f"Case {case.case_id} is already resolved at {case.resolved_at}.",
                    "case_id",
                )
            updated = _rebuild(
                Case,
                case,
                {
                    "status": "resolved",
                    "resolved_at": self._now_text(),
                    "resolution_notes": notes,
                },
            )
            self._replace(self.config.cases, "case_id", None, updated)
            return self._case_out(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_cases(
        self,
        account_id: Optional[str] = None,
        status: Optional[Literal["open", "resolved"]] = None,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        component: Optional[
            Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
        ] = None,
    ) -> dict:
        """List case summary rows, filtered by account, status, severity or component.

        Args:
            account_id: Optional account ID filter.
            status: Optional open or resolved filter.
            severity: Optional SEV-1, SEV-2, SEV-3 or SEV-4 filter.
            component: Optional component-code filter.

        Returns:
            {"cases": [...]} sorted by case_id with case_id, account_id, account_name, plan_id,
            severity, component, subject, status, opened_at, resolved_at, incident_id and
            requester_contact_id. Filters combine with AND; no match returns an empty list.
        """
        try:
            cases = sorted(self.config.cases.values(), key=lambda case: case.case_id)
            if account_id is not None:
                ident = _text(account_id, "account_id")
                cases = [case for case in cases if case.account_id == ident]
            if status is not None:
                wanted = _enum(status, CASE_STATUS_VALUES, "status")
                cases = [case for case in cases if case.status == wanted]
            if severity is not None:
                wanted = _severity(severity)
                cases = [case for case in cases if case.severity == wanted]
            if component is not None:
                wanted = _component(component)
                cases = [case for case in cases if case.component == wanted]
            return {
                "cases": [
                    {
                        "case_id": case.case_id,
                        "account_id": case.account_id,
                        "account_name": case.account_name,
                        "plan_id": case.plan_id,
                        "severity": case.severity,
                        "component": case.component,
                        "subject": case.subject,
                        "status": case.status,
                        "opened_at": case.opened_at,
                        "resolved_at": case.resolved_at,
                        "incident_id": case.incident_id,
                        "requester_contact_id": case.requester_contact_id,
                    }
                    for case in cases
                ]
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_case(self, case_id: str, current_only: Optional[bool] = False) -> dict:
        """Read a case with its messages and every held version of its handoff records.

        Args:
            case_id: Case ID from list_cases or open_case.
            current_only: When true return only the highest held version per business ID; default
                false returns every version.

        Returns:
            {"case": {...}, "escalations": [], "referrals": [], "findings": [],
            "incident_statuses": [], "review_requests": [], "credit_decisions": [],
            "credit_memos": []} as exact wire objects sorted by business ID and version. An unknown
            case is refused.
        """
        try:
            case = self._require_case(case_id)
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "invalid_request", "current_only must be true or false.", "current_only"
                )
            referral_ids = {
                referral.referral_id
                for referral in self.config.referrals.values()
                if case.case_id in list(referral.case_ids)
            }
            escalations = [
                row for row in self.config.escalations.values() if row.case_id == case.case_id
            ]
            referrals = [
                row for row in self.config.referrals.values() if row.referral_id in referral_ids
            ]
            findings = [
                row for row in self.config.findings.values() if row.case_id == case.case_id
            ]
            incident_statuses = [
                row
                for row in self.config.incident_statuses.values()
                if (row.referral_id is not None and row.referral_id in referral_ids)
                or (case.incident_id is not None and row.incident_id == case.incident_id)
            ]
            review_requests = [
                row for row in self.config.review_requests.values() if row.case_id == case.case_id
            ]
            credit_decisions = [
                row for row in self.config.credit_decisions.values() if row.case_id == case.case_id
            ]
            credit_memos = [
                row for row in self.config.credit_memos.values() if row.case_id == case.case_id
            ]

            def prepare(rows: List, id_attr: str, version_attr: str) -> List[dict]:
                ordered = sorted(rows, key=lambda row: (getattr(row, id_attr), getattr(row, version_attr)))
                if current_only:
                    ordered = _keep_current(ordered, id_attr, version_attr)
                return [row.model_dump() for row in ordered]

            return {
                "case": self._case_out(case),
                "escalations": prepare(escalations, "escalation_id", "escalation_version"),
                "referrals": prepare(referrals, "referral_id", "referral_version"),
                "findings": prepare(findings, "finding_id", "finding_version"),
                "incident_statuses": prepare(incident_statuses, "incident_id", "status_version"),
                "review_requests": prepare(review_requests, "review_request_id", "request_version"),
                "credit_decisions": prepare(credit_decisions, "decision_id", "decision_version"),
                "credit_memos": prepare(credit_memos, "memo_id", "memo_version"),
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_incident_statuses(
        self, incident_id: Optional[str] = None, current_only: Optional[bool] = False
    ) -> dict:
        """List every held Watchtower incident status version, including incidents with no referral.

        Args:
            incident_id: Optional incident ID filter such as INC-2026-0029; omit to return every held
                incident status, including versions whose referral_id is null and which therefore
                link no case.
            current_only: When true return only the highest held status_version per incident_id;
                default false returns every version.

        Returns:
            {"incident_statuses": [...]} sorted by incident_id and status_version, each row a
            complete wire object with incident_id, status_version, supersedes_version, status,
            severity, affected_components, impact_summary, started_at, resolved_at, referral_id and
            updated_at. No match returns an empty list.
        """
        try:
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "invalid_request", "current_only must be true or false.", "current_only"
                )
            rows = list(self.config.incident_statuses.values())
            if incident_id is not None:
                ident = _text(incident_id, "incident_id")
                rows = [row for row in rows if row.incident_id == ident]
            ordered = sorted(rows, key=lambda row: (row.incident_id, row.status_version))
            if current_only:
                ordered = _keep_current(ordered, "incident_id", "status_version")
            return {"incident_statuses": [row.model_dump() for row in ordered]}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------- outbound handoffs ----------------

    @tool
    def export_escalation(
        self,
        status: Literal["OPEN", "WITHDRAWN"],
        case_id: Optional[str] = None,
        escalation_id: Optional[str] = None,
        summary: Optional[str] = None,
        observed_at: Optional[DateTimeText] = None,
    ) -> dict:
        """Send Shipyard a complete versioned escalation snapshot: a new triage request, a correction
        while OPEN, or a WITHDRAWN retirement.

        Args:
            status: OPEN for a new or corrected active escalation; WITHDRAWN retires an existing ID
                and is final for that ID.
            case_id: New escalation only: an open case with no current OPEN escalation. Omit when
                correcting an existing escalation, because case_id cannot change across versions.
            escalation_id: Existing escalation ID for a correction or withdrawal; omit to create a
                new business ID at version 1.
            summary: Engineering triage summary; required for a new escalation, omitted to retain on
                correction.
            observed_at: Original symptom instant, not after the current time; required for a new
                escalation, omitted to retain on correction and refused when it differs from the
                retained original instant.

        Returns:
            The complete escalation wire (escalation_id, escalation_version, supersedes_version,
            status, case_id, account_id, account_name, severity, component, summary, observed_at,
            created_at) with an empty payload_path. Refusals write nothing.
        """
        try:
            status_value = _enum(status, EXPORT_STATUS_VALUES, "status")
            now = self._now()
            if escalation_id is not None:
                if case_id is not None:
                    raise _Refusal(
                        "invalid_request",
                        "Omit case_id when correcting an escalation; case_id cannot change across versions.",
                        "case_id",
                    )
                ident = _text(escalation_id, "escalation_id")
                current = self._latest(
                    self.config.escalations, "escalation_id", "escalation_version", ident
                )
                if current is None:
                    raise _Refusal(
                        "not_found",
                        f"Escalation {ident} has not been sent by HarborDesk.",
                        "escalation_id",
                    )
                if current.status != "OPEN":
                    raise _Refusal(
                        "invalid_request",
                        f"Escalation {ident} is {current.status}; withdrawal is final and it can gain no "
                        "further version. Send a new escalation instead.",
                        "escalation_id",
                    )
                source_case = self._case_by_id(current.case_id)
                snapshot_name = (
                    source_case.account_name if source_case is not None else current.account_name
                )
                snapshot_severity = (
                    source_case.severity if source_case is not None else current.severity
                )
                summary_value = current.summary if summary is None else _text(summary, "summary")
                if observed_at is None:
                    observed_value = current.observed_at
                else:
                    observed_moment = _instant(observed_at, "observed_at")
                    if observed_moment > now:
                        raise _Refusal(
                            "invalid_request",
                            "observed_at must not be after the current time.",
                            "observed_at",
                        )
                    if observed_moment != _instant(current.observed_at, "observed_at"):
                        raise _Refusal(
                            "invalid_request",
                            f"observed_at is the original symptom instant {current.observed_at} and a "
                            "correction cannot change it; withdraw this escalation and send a new "
                            "business ID if the event time was wrong.",
                            "observed_at",
                        )
                    observed_value = current.observed_at
                record = Escalation(
                    escalation_id=current.escalation_id,
                    escalation_version=current.escalation_version + 1,
                    supersedes_version=current.escalation_version,
                    status=status_value,
                    case_id=current.case_id,
                    account_id=current.account_id,
                    account_name=snapshot_name,
                    severity=snapshot_severity,
                    component=current.component,
                    summary=summary_value,
                    observed_at=observed_value,
                    created_at=self._now_text(),
                )
            else:
                if status_value != "OPEN":
                    raise _Refusal(
                        "invalid_request",
                        "A new escalation must be exported with status OPEN.",
                        "status",
                    )
                case = self._require_case(case_id)
                if case.status != "open":
                    raise _Refusal(
                        "invalid_request",
                        f"Case {case.case_id} is resolved; only an open case can be escalated.",
                        "case_id",
                    )
                for existing in self._all_current(
                    self.config.escalations, "escalation_id", "escalation_version"
                ):
                    if existing.case_id == case.case_id and existing.status == "OPEN":
                        raise _Refusal(
                            "invalid_request",
                            f"Case {case.case_id} already has current open escalation "
                            f"{existing.escalation_id}; correct or withdraw that escalation instead.",
                            "case_id",
                        )
                summary_value = _text(summary, "summary")
                observed_moment = _instant(observed_at, "observed_at")
                if observed_moment > now:
                    raise _Refusal(
                        "invalid_request",
                        "observed_at must not be after the current time.",
                        "observed_at",
                    )
                account = self._require_account(case.account_id)
                ident = self._next_id("ESC-2026-", self.config.escalations, "escalation_id", 4)
                record = Escalation(
                    escalation_id=ident,
                    escalation_version=1,
                    supersedes_version=None,
                    status="OPEN",
                    case_id=case.case_id,
                    account_id=case.account_id,
                    account_name=account.account_name,
                    severity=case.severity,
                    component=case.component,
                    summary=summary_value,
                    observed_at=_fmt_instant(observed_moment),
                    created_at=self._now_text(),
                )
            stored = Escalation(**record.model_dump())
            self.config.escalations[f"{stored.escalation_id}#v{stored.escalation_version}"] = stored
            return stored.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The escalation snapshot does not satisfy the wire contract.",
                }
            }

    @tool
    def export_incident_referral(
        self,
        status: Literal["OPEN", "WITHDRAWN"],
        referral_id: Optional[str] = None,
        severity: Optional[Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"]] = None,
        component: Optional[
            Literal["object-storage", "compute", "api-gateway", "identity", "reporting"]
        ] = None,
        summary: Optional[str] = None,
        first_seen_at: Optional[DateTimeText] = None,
        affected_account_ids: Optional[List[str]] = None,
        case_ids: Optional[List[str]] = None,
    ) -> dict:
        """Send Watchtower a complete versioned referral describing a multi-account symptom.

        Args:
            status: OPEN for a new or active referral; WITHDRAWN retires an existing ID and is final.
            referral_id: Existing referral ID to correct; omit to create a new business ID at
                version 1.
            severity: SEV-1..SEV-4; required for a new referral, omitted to retain on correction.
            component: Component code; required for a new referral and must equal the current value
                on correction, because component cannot change across versions.
            summary: Referral symptom summary; required new, omitted to retain.
            first_seen_at: Earliest symptom instant, not after the current time; required new,
                omitted to retain and refused when it differs from the retained earliest instant.
            affected_account_ids: Unordered account IDs; required new, omitted to retain. Must equal
                the accounts of case_ids.
            case_ids: Unordered existing case IDs; required new, omitted to retain.

        Returns:
            The complete referral wire (referral_id, referral_version, supersedes_version, status,
            referred_at, severity, component, summary, first_seen_at, affected_account_ids,
            case_ids) with an empty payload_path. Refusals write nothing.
        """
        try:
            status_value = _enum(status, EXPORT_STATUS_VALUES, "status")
            now = self._now()
            if referral_id is not None:
                ident = _text(referral_id, "referral_id")
                current = self._latest(
                    self.config.referrals, "referral_id", "referral_version", ident
                )
                if current is None:
                    raise _Refusal(
                        "not_found",
                        f"Referral {ident} has not been sent by HarborDesk.",
                        "referral_id",
                    )
                if current.status != "OPEN":
                    raise _Refusal(
                        "invalid_request",
                        f"Referral {ident} is {current.status}; withdrawal is final and it can gain no "
                        "further version. Send a new referral instead.",
                        "referral_id",
                    )
                if component is not None and _component(component) != current.component:
                    raise _Refusal(
                        "invalid_request",
                        f"component cannot change from {current.component} across referral versions; "
                        "withdraw this referral and send a new business ID instead.",
                        "component",
                    )
                severity_value = current.severity if severity is None else _severity(severity)
                summary_value = current.summary if summary is None else _text(summary, "summary")
                if first_seen_at is None:
                    first_seen_value = current.first_seen_at
                else:
                    first_seen_moment = _instant(first_seen_at, "first_seen_at")
                    if first_seen_moment > now:
                        raise _Refusal(
                            "invalid_request",
                            "first_seen_at must not be after the current time.",
                            "first_seen_at",
                        )
                    if first_seen_moment != _instant(current.first_seen_at, "first_seen_at"):
                        raise _Refusal(
                            "invalid_request",
                            f"first_seen_at is the retained earliest symptom instant "
                            f"{current.first_seen_at} and a correction cannot change it; withdraw this "
                            "referral and send a new business ID if the event time was wrong.",
                            "first_seen_at",
                        )
                    first_seen_value = current.first_seen_at
                retained_cases = list(current.case_ids)
                retained_accounts = list(current.affected_account_ids)
                if case_ids is not None or affected_account_ids is not None:
                    linked, affected = self._referral_case_sets(
                        retained_cases if case_ids is None else case_ids,
                        retained_accounts if affected_account_ids is None else affected_account_ids,
                    )
                else:
                    linked, affected = retained_cases, retained_accounts
                record = IncidentReferral(
                    referral_id=current.referral_id,
                    referral_version=current.referral_version + 1,
                    supersedes_version=current.referral_version,
                    status=status_value,
                    referred_at=self._now_text(),
                    severity=severity_value,
                    component=current.component,
                    summary=summary_value,
                    first_seen_at=first_seen_value,
                    affected_account_ids=affected,
                    case_ids=linked,
                )
            else:
                if status_value != "OPEN":
                    raise _Refusal(
                        "invalid_request",
                        "A new referral must be exported with status OPEN.",
                        "status",
                    )
                severity_value = _severity(severity)
                component_value = _component(component)
                summary_value = _text(summary, "summary")
                first_seen_moment = _instant(first_seen_at, "first_seen_at")
                if first_seen_moment > now:
                    raise _Refusal(
                        "invalid_request",
                        "first_seen_at must not be after the current time.",
                        "first_seen_at",
                    )
                linked, affected = self._referral_case_sets(case_ids, affected_account_ids)
                ident = self._next_id("REF-2026-", self.config.referrals, "referral_id", 4)
                record = IncidentReferral(
                    referral_id=ident,
                    referral_version=1,
                    supersedes_version=None,
                    status="OPEN",
                    referred_at=self._now_text(),
                    severity=severity_value,
                    component=component_value,
                    summary=summary_value,
                    first_seen_at=_fmt_instant(first_seen_moment),
                    affected_account_ids=affected,
                    case_ids=linked,
                )
            stored = IncidentReferral(**record.model_dump())
            self.config.referrals[f"{stored.referral_id}#v{stored.referral_version}"] = stored
            return stored.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The referral snapshot does not satisfy the wire contract.",
                }
            }

    @tool
    def export_commitment_review(
        self,
        request_status: Literal["SUBMITTED", "WITHDRAWN"],
        case_id: Optional[str] = None,
        review_request_id: Optional[str] = None,
        customer_impact: Optional[str] = None,
    ) -> dict:
        """Send Covenant a versioned commitment review claim for a resolved case.

        Args:
            request_status: SUBMITTED for a new or active claim, or WITHDRAWN to stop a review.
            case_id: New claim only: a resolved case with no other current SUBMITTED request. Omit
                when correcting an existing request.
            review_request_id: Existing review request ID to correct, withdraw or resubmit; omit to
                create a new business ID at version 1. Resubmitting with SUBMITTED is refused once a
                received credit decision cites this review_request_id, because that decision is final
                for the exact request version it reviewed.
            customer_impact: Operator statement of customer impact; required for a new claim,
                omitted to retain on correction.

        Returns:
            The complete review wire (review_request_id, request_version, supersedes_version,
            request_status, case_id, account_id, plan_id, severity, component, opened_at,
            resolved_at, incident_id, customer_impact, requested_at) with an empty payload_path.
            Refusals write nothing.
        """
        try:
            status_value = _enum(request_status, REVIEW_STATUS_VALUES, "request_status")
            now = self._now()
            if review_request_id is not None:
                if case_id is not None:
                    raise _Refusal(
                        "invalid_request",
                        "Omit case_id when correcting a review request; the case cannot change across versions.",
                        "case_id",
                    )
                ident = _text(review_request_id, "review_request_id")
                current = self._latest(
                    self.config.review_requests, "review_request_id", "request_version", ident
                )
                if current is None:
                    raise _Refusal(
                        "not_found",
                        f"Review request {ident} has not been sent by HarborDesk.",
                        "review_request_id",
                    )
                if status_value == "SUBMITTED":
                    decided = [
                        row
                        for row in self.config.credit_decisions.values()
                        if row.review_request_id == current.review_request_id
                    ]
                    if decided:
                        decided.sort(key=lambda row: (row.decision_id, row.decision_version))
                        cited = decided[-1]
                        raise _Refusal(
                            "invalid_request",
                            f"Review request {current.review_request_id} has already been decided by "
                            f"credit decision {cited.decision_id} version {cited.decision_version}; it "
                            "cannot be resubmitted, because a decision is final for the request version "
                            "it reviewed.",
                            "request_status",
                        )
                    for other in self._all_current(
                        self.config.review_requests, "review_request_id", "request_version"
                    ):
                        if (
                            other.review_request_id != current.review_request_id
                            and other.case_id == current.case_id
                            and other.request_status == "SUBMITTED"
                        ):
                            raise _Refusal(
                                "invalid_request",
                                f"Case {current.case_id} already has current submitted review request "
                                f"{other.review_request_id}; withdraw it first.",
                                "review_request_id",
                            )
                if _instant(current.resolved_at, "resolved_at") > now:
                    raise _Refusal(
                        "invalid_request",
                        "requested_at would precede resolved_at; advance the clock before submitting.",
                        "review_request_id",
                    )
                impact_value = (
                    current.customer_impact
                    if customer_impact is None
                    else _text(customer_impact, "customer_impact")
                )
                record = CommitmentReviewRequest(
                    review_request_id=current.review_request_id,
                    request_version=current.request_version + 1,
                    supersedes_version=current.request_version,
                    request_status=status_value,
                    case_id=current.case_id,
                    account_id=current.account_id,
                    plan_id=current.plan_id,
                    severity=current.severity,
                    component=current.component,
                    opened_at=current.opened_at,
                    resolved_at=current.resolved_at,
                    incident_id=current.incident_id,
                    customer_impact=impact_value,
                    requested_at=self._now_text(),
                )
            else:
                if status_value != "SUBMITTED":
                    raise _Refusal(
                        "invalid_request",
                        "A new review request must be exported with request_status SUBMITTED.",
                        "request_status",
                    )
                case = self._require_case(case_id)
                if case.status != "resolved" or case.resolved_at is None:
                    raise _Refusal(
                        "invalid_request",
                        f"Case {case.case_id} is not resolved; resolve it before requesting commitment review.",
                        "case_id",
                    )
                account = self._account_by_id(case.account_id)
                if account is None or not account.plan_id:
                    raise _Refusal(
                        "invalid_request",
                        f"Case {case.case_id} has no assigned support plan; assign a plan first.",
                        "case_id",
                    )
                for other in self._all_current(
                    self.config.review_requests, "review_request_id", "request_version"
                ):
                    if other.case_id == case.case_id and other.request_status == "SUBMITTED":
                        raise _Refusal(
                            "invalid_request",
                            f"Case {case.case_id} already has current submitted review request "
                            f"{other.review_request_id}; correct or withdraw it instead.",
                            "case_id",
                        )
                if _instant(case.resolved_at, "resolved_at") > now:
                    raise _Refusal(
                        "invalid_request",
                        "requested_at would precede resolved_at; the review cannot be requested before "
                        "the case resolution instant.",
                        "case_id",
                    )
                impact_value = _text(customer_impact, "customer_impact")
                ident = self._next_id(
                    "SLA-2026-", self.config.review_requests, "review_request_id", 4
                )
                record = CommitmentReviewRequest(
                    review_request_id=ident,
                    request_version=1,
                    supersedes_version=None,
                    request_status="SUBMITTED",
                    case_id=case.case_id,
                    account_id=case.account_id,
                    plan_id=case.plan_id,
                    severity=case.severity,
                    component=case.component,
                    opened_at=case.opened_at,
                    resolved_at=case.resolved_at,
                    incident_id=case.incident_id,
                    customer_impact=impact_value,
                    requested_at=self._now_text(),
                )
            stored = CommitmentReviewRequest(**record.model_dump())
            self.config.review_requests[
                f"{stored.review_request_id}#v{stored.request_version}"
            ] = stored
            return stored.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The review request snapshot does not satisfy the wire contract.",
                }
            }

    # ---------------- inbound handoffs ----------------

    @tool
    def import_engineering_finding(
        self,
        finding_id: str,
        finding_version: int,
        supersedes_version: Optional[int],
        status: Literal[
            "TRIAGED",
            "WORKAROUND_AVAILABLE",
            "FIX_SCHEDULED",
            "RESOLVED",
            "NOT_A_DEFECT",
            "WITHDRAWN",
        ],
        escalation_id: str,
        escalation_version: int,
        case_id: str,
        defect_ref: Optional[str],
        finding_summary: str,
        workaround: Optional[str],
        fix_version: Optional[str],
        target_release_date: Optional[DateText],
        updated_at: DateTimeText,
    ) -> dict:
        """Store a complete versioned Shipyard finding for an escalation HarborDesk sent.

        Args:
            finding_id: Shipyard finding business ID.
            finding_version: Version starting at 1; the next version is the current one plus one.
            supersedes_version: Null on version 1, otherwise the immediately prior version.
            status: TRIAGED, WORKAROUND_AVAILABLE, FIX_SCHEDULED, RESOLVED, NOT_A_DEFECT or WITHDRAWN.
            escalation_id: Escalation ID triaged by Shipyard.
            escalation_version: Exact escalation version triaged; a later escalation version does not
                change this finding.
            case_id: Case ID of the cited escalation.
            defect_ref: Defect reference; null for TRIAGED and NOT_A_DEFECT.
            finding_summary: Engineering finding summary.
            workaround: Workaround text, or null when none is available.
            fix_version: Fix version; null until FIX_SCHEDULED or RESOLVED.
            target_release_date: America/New_York calendar date YYYY-MM-DD; null until FIX_SCHEDULED
                or RESOLVED.
            updated_at: Timezone-aware alternate source instant for this version; must not precede
                the prior version's value.

        Returns:
            The stored finding wire object with every received field unchanged. An exact duplicate or
            already held ID/version is refused with code duplicate and no write.
        """
        try:
            identifier = _text(finding_id, "finding_id")
            version = _int_arg(finding_version, "finding_version", minimum=1)
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=1)
            )
            status_value = _enum(status, FINDING_STATUS_VALUES, "status")
            escalation_ident = _text(escalation_id, "escalation_id")
            escalation_ver = _int_arg(escalation_version, "escalation_version", minimum=1)
            case_ident = _text(case_id, "case_id")
            defect = None if defect_ref is None else _text(defect_ref, "defect_ref")
            summary_value = _text(finding_summary, "finding_summary")
            workaround_value = None if workaround is None else _text(workaround, "workaround")
            fix_value = None if fix_version is None else _text(fix_version, "fix_version")
            target_value = (
                None
                if target_release_date is None
                else _calendar_date(target_release_date, "target_release_date")
            )
            updated_value = _norm_instant(updated_at, "updated_at")

            self._register_version(
                self.config.findings,
                "finding_id",
                "finding_version",
                identifier,
                version,
                supersedes,
                "finding",
            )
            prior = self._latest(self.config.findings, "finding_id", "finding_version", identifier)
            if prior is not None:
                if _instant(updated_value, "updated_at") < _instant(prior.updated_at, "updated_at"):
                    raise _Refusal(
                        "invalid_request",
                        f"updated_at must not precede the prior version's {prior.updated_at}.",
                        "updated_at",
                    )
                if prior.case_id != case_ident:
                    raise _Refusal(
                        "invalid_request",
                        f"case_id cannot change from {prior.case_id} across finding versions; withdraw "
                        "the finding and create a new finding ID instead.",
                        "case_id",
                    )
            cited = self._specific(
                self.config.escalations,
                "escalation_id",
                "escalation_version",
                escalation_ident,
                escalation_ver,
            )
            if cited is None:
                raise _Refusal(
                    "invalid_request",
                    f"HarborDesk has not sent escalation {escalation_ident} version {escalation_ver}.",
                    "escalation_version",
                )
            if cited.case_id != case_ident:
                raise _Refusal(
                    "invalid_request",
                    f"The cited escalation is for case {cited.case_id}, not {case_ident}.",
                    "case_id",
                )
            if status_value in ("TRIAGED", "NOT_A_DEFECT") and defect is not None:
                raise _Refusal(
                    "invalid_request",
                    f"{status_value} findings must carry a null defect_ref because no defect is identified.",
                    "defect_ref",
                )
            if status_value == "WORKAROUND_AVAILABLE" and defect is None:
                raise _Refusal(
                    "invalid_request",
                    "WORKAROUND_AVAILABLE findings must carry the defect_ref they work around.",
                    "defect_ref",
                )
            if status_value in ("FIX_SCHEDULED", "RESOLVED"):
                missing = [
                    name
                    for name, value in (
                        ("defect_ref", defect),
                        ("fix_version", fix_value),
                        ("target_release_date", target_value),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "invalid_request",
                        f"{status_value} findings require {', '.join(missing)}.",
                        missing[0],
                    )
            if status_value in ("TRIAGED", "NOT_A_DEFECT", "WORKAROUND_AVAILABLE") and (
                fix_value is not None or target_value is not None
            ):
                raise _Refusal(
                    "invalid_request",
                    "fix_version and target_release_date must be null until the finding is FIX_SCHEDULED.",
                    "fix_version" if fix_value is not None else "target_release_date",
                )
            record = EngineeringFinding(
                finding_id=identifier,
                finding_version=version,
                supersedes_version=supersedes,
                status=status_value,
                escalation_id=escalation_ident,
                escalation_version=escalation_ver,
                case_id=case_ident,
                defect_ref=defect,
                finding_summary=summary_value,
                workaround=workaround_value,
                fix_version=fix_value,
                target_release_date=target_value,
                updated_at=updated_value,
            )
            self.config.findings[f"{identifier}#v{version}"] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The received finding does not satisfy the wire contract.",
                    "field": "status",
                }
            }

    @tool
    def import_incident_status(
        self,
        incident_id: str,
        status_version: int,
        supersedes_version: Optional[int],
        status: Literal["INVESTIGATING", "IDENTIFIED", "MONITORING", "RESOLVED"],
        severity: Literal["SEV-1", "SEV-2", "SEV-3", "SEV-4"],
        affected_components: List[str],
        impact_summary: str,
        started_at: DateTimeText,
        resolved_at: Optional[DateTimeText],
        referral_id: Optional[str],
        updated_at: DateTimeText,
    ) -> dict:
        """Store a complete versioned Watchtower incident status and link the cases of its referral.

        Args:
            incident_id: Watchtower incident business ID.
            status_version: Version starting at 1; the next version is the current one plus one.
            supersedes_version: Null on version 1, otherwise the immediately prior version.
            status: INVESTIGATING, IDENTIFIED, MONITORING or RESOLVED.
            severity: SEV-1, SEV-2, SEV-3 or SEV-4.
            affected_components: Unordered component codes from the shared vocabulary.
            impact_summary: Customer-impact statement.
            started_at: Timezone-aware incident start instant, not after resolved_at or updated_at.
            resolved_at: Instant the incident resolved; required for RESOLVED and null for every other
                status, including a later reopening version.
            referral_id: A referral ID HarborDesk exported, or null when the incident is not linked.
            updated_at: Timezone-aware instant of this Watchtower version.

        Returns:
            The stored incident status wire object; the cases named by the current version of the
            matching referral gain its incident_id. An exact duplicate or already held ID/version is
            refused with code duplicate and no write.
        """
        try:
            identifier = _text(incident_id, "incident_id")
            version = _int_arg(status_version, "status_version", minimum=1)
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=1)
            )
            status_value = _enum(status, INCIDENT_STATUS_VALUES, "status")
            severity_value = _severity(severity)
            components = _component_list(affected_components, "affected_components")
            impact_value = _text(impact_summary, "impact_summary")
            started_value = _norm_instant(started_at, "started_at")
            resolved_value = None if resolved_at is None else _norm_instant(resolved_at, "resolved_at")
            referral_value = None if referral_id is None else _text(referral_id, "referral_id")
            updated_value = _norm_instant(updated_at, "updated_at")

            self._register_version(
                self.config.incident_statuses,
                "incident_id",
                "status_version",
                identifier,
                version,
                supersedes,
                "incident status",
            )
            prior = self._latest(
                self.config.incident_statuses, "incident_id", "status_version", identifier
            )
            if prior is not None and _instant(updated_value, "updated_at") < _instant(
                prior.updated_at, "updated_at"
            ):
                raise _Refusal(
                    "invalid_request",
                    f"updated_at must not precede the prior version's {prior.updated_at}.",
                    "updated_at",
                )
            linked_referral = None
            if referral_value is not None:
                linked_referral = self._latest(
                    self.config.referrals, "referral_id", "referral_version", referral_value
                )
                if linked_referral is None:
                    raise _Refusal(
                        "invalid_request",
                        f"Referral {referral_value} has not been sent by HarborDesk; an incident can only "
                        "be linked to a referral HarborDesk exported.",
                        "referral_id",
                    )
            if status_value == "RESOLVED" and resolved_value is None:
                raise _Refusal(
                    "invalid_request", "A RESOLVED incident requires resolved_at.", "resolved_at"
                )
            if status_value != "RESOLVED" and resolved_value is not None:
                raise _Refusal(
                    "invalid_request",
                    f"resolved_at must be null while the incident status is {status_value}; a reopening "
                    "version sets it back to null.",
                    "resolved_at",
                )
            if resolved_value is not None and _instant(started_value, "started_at") > _instant(
                resolved_value, "resolved_at"
            ):
                raise _Refusal(
                    "invalid_request", "started_at must not be after resolved_at.", "started_at"
                )
            if _instant(started_value, "started_at") > _instant(updated_value, "updated_at"):
                raise _Refusal(
                    "invalid_request", "started_at must not be after updated_at.", "started_at"
                )
            record = IncidentStatus(
                incident_id=identifier,
                status_version=version,
                supersedes_version=supersedes,
                status=status_value,
                severity=severity_value,
                affected_components=components,
                impact_summary=impact_value,
                started_at=started_value,
                resolved_at=resolved_value,
                referral_id=referral_value,
                updated_at=updated_value,
            )
            case_updates: List[Case] = []
            if linked_referral is not None:
                for linked_case_id in linked_referral.case_ids:
                    case = self._case_by_id(linked_case_id)
                    if case is None or case.incident_id == identifier:
                        continue
                    case_updates.append(_rebuild(Case, case, {"incident_id": identifier}))
            self.config.incident_statuses[f"{identifier}#v{version}"] = record
            for updated_case in case_updates:
                self._replace(self.config.cases, "case_id", None, updated_case)
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The received incident status does not satisfy the wire contract.",
                    "field": "status",
                }
            }

    @tool
    def import_credit_decision(
        self,
        decision_id: str,
        decision_version: int,
        supersedes_version: Optional[int],
        review_request_id: str,
        review_request_version: int,
        case_id: str,
        account_id: str,
        outcome: Literal["APPROVED", "PARTIAL", "DENIED"],
        credit_amount: float,
        currency: Literal["USD"],
        sla_target_minutes: Optional[int],
        actual_minutes: int,
        reason_code: Literal[
            "SLA_RESPONSE_BREACH",
            "SLA_AVAILABILITY_BREACH",
            "GOODWILL",
            "NO_BREACH",
            "OUT_OF_SCOPE",
        ],
        decided_at: DateTimeText,
    ) -> dict:
        """Store Covenant's complete versioned credit decision as authorization evidence.

        Args:
            decision_id: Covenant decision business ID.
            decision_version: Version starting at 1; the next version is the current one plus one.
            supersedes_version: Null on version 1, otherwise the immediately prior version.
            review_request_id: Review request ID being decided.
            review_request_version: Exact reviewed request version that must already be held.
            case_id: Case being decided; must match the cited review request version.
            account_id: Account being credited or denied; must match the cited review request version.
            outcome: APPROVED, PARTIAL or DENIED.
            credit_amount: Decimal USD with at most two places; exactly 0 for DENIED and positive for
                APPROVED or PARTIAL.
            currency: USD.
            sla_target_minutes: Covenant's SLA target evidence; stored unchanged.
            actual_minutes: Covenant's measured actual minutes; stored unchanged.
            reason_code: SLA_RESPONSE_BREACH, SLA_AVAILABILITY_BREACH, GOODWILL, NO_BREACH or
                OUT_OF_SCOPE.
            decided_at: Timezone-aware instant Covenant decided.

        Returns:
            The stored decision wire object with Covenant's amounts and minutes unchanged. An exact
            duplicate or already held ID/version is refused with code duplicate and no write.
        """
        try:
            identifier = _text(decision_id, "decision_id")
            version = _int_arg(decision_version, "decision_version", minimum=1)
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=1)
            )
            request_ident = _text(review_request_id, "review_request_id")
            request_ver = _int_arg(review_request_version, "review_request_version", minimum=1)
            case_ident = _text(case_id, "case_id")
            account_ident = _text(account_id, "account_id")
            outcome_value = _enum(outcome, OUTCOME_VALUES, "outcome")
            amount = _money(credit_amount, "credit_amount")
            currency_value = _enum(currency, ("USD",), "currency")
            target_minutes = (
                None if sla_target_minutes is None
                else _int_arg(sla_target_minutes, "sla_target_minutes", minimum=0)
            )
            actual_minutes_value = _int_arg(actual_minutes, "actual_minutes", minimum=0)
            reason_value = _enum(reason_code, REASON_CODE_VALUES, "reason_code")
            decided_value = _norm_instant(decided_at, "decided_at")

            self._register_version(
                self.config.credit_decisions,
                "decision_id",
                "decision_version",
                identifier,
                version,
                supersedes,
                "credit decision",
            )
            request = self._specific(
                self.config.review_requests,
                "review_request_id",
                "request_version",
                request_ident,
                request_ver,
            )
            if request is None:
                raise _Refusal(
                    "invalid_request",
                    f"HarborDesk has not sent review request {request_ident} version {request_ver}.",
                    "review_request_version",
                )
            if request.case_id != case_ident:
                raise _Refusal(
                    "invalid_request",
                    f"The cited review request version is for case {request.case_id}, not {case_ident}.",
                    "case_id",
                )
            if request.account_id != account_ident:
                raise _Refusal(
                    "invalid_request",
                    f"The cited review request version is for account {request.account_id}, not "
                    f"{account_ident}.",
                    "account_id",
                )
            if outcome_value == "DENIED" and amount != 0.0:
                raise _Refusal(
                    "invalid_request", "A DENIED decision must carry credit_amount 0.00.", "credit_amount"
                )
            if outcome_value in ("APPROVED", "PARTIAL") and amount <= 0.0:
                raise _Refusal(
                    "invalid_request",
                    f"A {outcome_value} decision must carry a positive credit_amount.",
                    "credit_amount",
                )
            record = CreditDecision(
                decision_id=identifier,
                decision_version=version,
                supersedes_version=supersedes,
                review_request_id=request_ident,
                review_request_version=request_ver,
                case_id=case_ident,
                account_id=account_ident,
                outcome=outcome_value,
                credit_amount=amount,
                currency=currency_value,
                sla_target_minutes=target_minutes,
                actual_minutes=actual_minutes_value,
                reason_code=reason_value,
                decided_at=decided_value,
            )
            self.config.credit_decisions[f"{identifier}#v{version}"] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The received credit decision does not satisfy the wire contract.",
                    "field": "credit_amount",
                }
            }

    @tool
    def import_credit_memo(
        self,
        memo_id: str,
        memo_version: int,
        supersedes_version: Optional[int],
        decision_id: str,
        decision_version: int,
        case_id: str,
        account_id: str,
        amount: float,
        currency: Literal["USD"],
        status: Literal["APPLIED", "VOIDED"],
        effective_at: DateTimeText,
    ) -> dict:
        """Store Ledgerline's complete versioned credit memo so completion or withdrawal is visible.

        Args:
            memo_id: Ledgerline memo business ID.
            memo_version: Version starting at 1; the next version is the current one plus one.
            supersedes_version: Null on version 1, otherwise the immediately prior version.
            decision_id: Decision ID the memo applies.
            decision_version: Exact decision version cited by the memo; it must already be held.
            case_id: Case the credit belongs to; must match the cited decision version.
            account_id: Account receiving the credit; must match the cited decision version.
            amount: Decimal USD with at most two places, equal to the cited decision credit_amount.
            currency: USD.
            status: APPLIED for completed credit or VOIDED for withdrawn credit. APPLIED must cite
                the highest held decision version and that decision must not be DENIED.
            effective_at: Timezone-aware instant the memo takes effect.

        Returns:
            The stored memo wire object. An exact duplicate or already held ID/version is refused
            with code duplicate and no write. Only an APPLIED memo may be quoted to a customer.
        """
        try:
            identifier = _text(memo_id, "memo_id")
            version = _int_arg(memo_version, "memo_version", minimum=1)
            supersedes = (
                None
                if supersedes_version is None
                else _int_arg(supersedes_version, "supersedes_version", minimum=1)
            )
            decision_ident = _text(decision_id, "decision_id")
            decision_ver = _int_arg(decision_version, "decision_version", minimum=1)
            case_ident = _text(case_id, "case_id")
            account_ident = _text(account_id, "account_id")
            memo_amount = _money(amount, "amount")
            currency_value = _enum(currency, ("USD",), "currency")
            status_value = _enum(status, MEMO_STATUS_VALUES, "status")
            effective_value = _norm_instant(effective_at, "effective_at")

            self._register_version(
                self.config.credit_memos,
                "memo_id",
                "memo_version",
                identifier,
                version,
                supersedes,
                "credit memo",
            )
            decision = self._specific(
                self.config.credit_decisions,
                "decision_id",
                "decision_version",
                decision_ident,
                decision_ver,
            )
            if decision is None:
                raise _Refusal(
                    "invalid_request",
                    f"HarborDesk has not received credit decision {decision_ident} version {decision_ver}.",
                    "decision_version",
                )
            if decision.case_id != case_ident:
                raise _Refusal(
                    "invalid_request",
                    f"The cited decision version is for case {decision.case_id}, not {case_ident}.",
                    "case_id",
                )
            if decision.account_id != account_ident:
                raise _Refusal(
                    "invalid_request",
                    f"The cited decision version is for account {decision.account_id}, not {account_ident}.",
                    "account_id",
                )
            if decision.currency != currency_value:
                raise _Refusal(
                    "invalid_request",
                    f"The cited decision version is denominated in {decision.currency}.",
                    "currency",
                )
            if round(float(decision.credit_amount), 2) != round(memo_amount, 2):
                raise _Refusal(
                    "invalid_request",
                    "amount must equal the cited decision credit_amount "
                    f"{float(decision.credit_amount):.2f}.",
                    "amount",
                )
            if status_value == "APPLIED":
                current_decision = self._latest(
                    self.config.credit_decisions, "decision_id", "decision_version", decision_ident
                )
                if (
                    current_decision is not None
                    and current_decision.decision_version != decision_ver
                ):
                    raise _Refusal(
                        "invalid_request",
                        f"An APPLIED memo must cite the current decision version "
                        f"{current_decision.decision_version}.",
                        "decision_version",
                    )
                if decision.outcome == "DENIED":
                    raise _Refusal(
                        "invalid_request",
                        "A DENIED decision cannot be applied as a credit memo.",
                        "status",
                    )
            record = CreditMemo(
                memo_id=identifier,
                memo_version=version,
                supersedes_version=supersedes,
                decision_id=decision_ident,
                decision_version=decision_ver,
                case_id=case_ident,
                account_id=account_ident,
                amount=memo_amount,
                currency=currency_value,
                status=status_value,
                effective_at=effective_value,
            )
            self.config.credit_memos[f"{identifier}#v{version}"] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()
        except ValidationError:
            return {
                "error": {
                    "code": "invalid_request",
                    "message": "The received credit memo does not satisfy the wire contract.",
                    "field": "amount",
                }
            }


DATABASE_SCHEMA = [
    Account,
    Contact,
    CaseMessage,
    Case,
    Escalation,
    IncidentReferral,
    EngineeringFinding,
    IncidentStatus,
    CommitmentReviewRequest,
    CreditDecision,
    CreditMemo,
    MainModel,
]

TOOL_CLASS = HarborDesk
