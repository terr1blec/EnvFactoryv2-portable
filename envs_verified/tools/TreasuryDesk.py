import hashlib
import json
import re
from datetime import date, datetime
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


FundCode = Literal["GENERAL", "REGATTA", "EQUIPMENT"]
ActionCode = Literal["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"]
ExpenseCategory = Literal[
    "BUOY_RENTAL", "SAFETY_BOAT_FUEL", "REGATTA_ENTRY_FEE", "OFFICIALS_FEES",
    "EQUIPMENT_MAINTENANCE", "BOAT_STORAGE", "COACHING", "INSURANCE",
]
OfficerRole = Literal["COMMODORE", "VICE_COMMODORE", "TREASURER", "SECRETARY", "REAR_COMMODORE"]
RequesterRole = Literal["REGATTA_CHAIR", "MEMBER", "COACH", "COMMODORE"]
Standing = Literal[
    "APPROVAL_NEEDED", "POLICY_CHECK_READY", "READY_FOR_LEDGER",
    "PRESENTED", "VERIFIED", "PAID", "WITHDRAWN",
]

FUND_CODES: List[str] = ["GENERAL", "REGATTA", "EQUIPMENT"]
ACTION_CODES: List[str] = ["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"]
EXPENSE_CATEGORIES: List[str] = [
    "BUOY_RENTAL", "SAFETY_BOAT_FUEL", "REGATTA_ENTRY_FEE", "OFFICIALS_FEES",
    "EQUIPMENT_MAINTENANCE", "BOAT_STORAGE", "COACHING", "INSURANCE",
]
OFFICER_ROLES: List[str] = ["COMMODORE", "VICE_COMMODORE", "TREASURER", "SECRETARY", "REAR_COMMODORE"]
REQUESTER_ROLES: List[str] = ["REGATTA_CHAIR", "MEMBER", "COACH", "COMMODORE"]
STANDING_VALUES: List[str] = [
    "APPROVAL_NEEDED", "POLICY_CHECK_READY", "READY_FOR_LEDGER",
    "PRESENTED", "VERIFIED", "PAID", "WITHDRAWN",
]
MONEY_RE = re.compile(r"^(0|[1-9]\d*)\.\d{2}$")
NEW_YORK = ZoneInfo("America/New_York")


class Payee(BaseModel):
    payee_id: str
    name: str
    created_at: str


class PayeeRef(BaseModel):
    payee_id: str
    name: str


class ServicePeriod(BaseModel):
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class ExpenseLine(BaseModel):
    line_id: str
    category_code: ExpenseCategory
    description: str
    amount: str
    service_period: Optional[ServicePeriod] = None


class InvoiceEvidence(BaseModel):
    file_name: str
    content_type: str
    ref: str


class Invoice(BaseModel):
    kind: Literal["INVOICE", "RECEIPT", "NOTE"] = "INVOICE"
    document_number: str
    document_date: str
    received_at: str
    evidence: Optional[InvoiceEvidence] = None


class CaseFacts(BaseModel):
    requester_name: str
    requester_role: RequesterRole
    request_date: str
    payee: PayeeRef
    fund_code: FundCode
    action_code: ActionCode
    lines: List[ExpenseLine]
    amount_total: str
    currency: Literal["USD"] = "USD"
    invoice: Invoice


class ChangeRow(BaseModel):
    field: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None


class CaseVersion(BaseModel):
    case_reference: str
    case_version: int
    created_at: str
    correction_reason: Optional[str] = None
    facts: CaseFacts
    change_log: List[ChangeRow] = Field(default_factory=list)


class ApprovalRecord(BaseModel):
    approval_id: str
    case_reference: str
    case_version: int
    role_code: OfficerRole
    approver_name: str
    decided_at: str
    approved_amount: str
    currency: Literal["USD"] = "USD"
    note: Optional[str] = None
    status: Literal["ACTIVE", "WITHDRAWN"] = "ACTIVE"
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None


class RuleLine(BaseModel):
    line_id: str
    text: str


class PinScope(BaseModel):
    request_date: str
    fund_code: FundCode
    action_code: ActionCode


class RulePin(BaseModel):
    pin_id: str
    case_reference: str
    case_version: int
    rule_reference: str
    effective_from: str
    effective_to: Optional[str] = None
    requirement_lines: List[RuleLine]
    applies_to: PinScope
    resolved_at: str
    pinned_at: str
    source: Literal["ClubBylaws"] = "ClubBylaws"
    status: Literal["ACTIVE", "SUPERSEDED"] = "ACTIVE"
    supersedes_pin_id: Optional[str] = None
    superseded_reason: Optional[str] = None
    needs_recheck: bool = False


class RuleCheckLine(BaseModel):
    line_id: str
    outcome: Literal["MET", "NOT_MET", "UNDETERMINED"]
    note: Optional[str] = None
    evidence_refs: List[str] = Field(default_factory=list)


class RuleCheckNote(BaseModel):
    check_id: str
    case_reference: str
    pin_id: str
    case_version: int
    recorded_at: str
    lines: List[RuleCheckLine]


class ApprovalCoverage(BaseModel):
    active_count: int
    min_active_ceiling: Optional[str] = None
    covers_amount: bool


class Readiness(BaseModel):
    policy_check_ready: bool
    policy_check_reasons: List[str] = Field(default_factory=list)
    ledger_handoff_ready: bool
    handoff_reasons: List[str] = Field(default_factory=list)
    approval_coverage: ApprovalCoverage


class TreasuryRequest(BaseModel):
    case_reference: str
    case_version: int
    standing: Standing
    requester_name: str
    requester_role: RequesterRole
    request_date: str
    recorded_at: str
    payee: PayeeRef
    fund_code: FundCode
    action_code: ActionCode
    lines: List[ExpenseLine]
    amount_total: str
    currency: Literal["USD"] = "USD"
    invoice: Invoice
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None
    readiness: Readiness


class PacketApproval(BaseModel):
    approval_id: str
    role_code: OfficerRole
    approver_name: str
    approved_amount: str
    decided_at: str


class PresentationPacket(BaseModel):
    case_reference: str
    case_version: int
    fingerprint: str
    rule_reference: str
    pin_id: str
    payee_name: str
    amount_total: str
    currency: Literal["USD"] = "USD"
    fund_code: FundCode
    action_code: ActionCode
    request_date: str
    invoice_document_number: str
    invoice_document_date: str
    approvals: List[PacketApproval]
    approval_coverage: ApprovalCoverage


class PresentationRecord(BaseModel):
    presentation_id: str
    case_reference: str
    case_version: int
    fingerprint: str
    packet: PresentationPacket
    presented_at: str
    note: Optional[str] = None
    stale: bool = False
    verification_outcome: Optional[Literal["ACCEPTED", "REFUSED"]] = None


class UnlockInfo(BaseModel):
    unlock_reference: str
    verified_at: str
    expires_at: str


class RefusalInfo(BaseModel):
    reason_codes: List[str]
    reason_text: Optional[str] = None


class ClosureInfo(BaseModel):
    closure: Literal["EXPIRED", "REVOKED"]
    closed_at: str
    reason: str


class ExecutionInfo(BaseModel):
    ledger_entry_reference: str
    posted_amount: str
    currency: Literal["USD"] = "USD"
    fund_code: FundCode
    executed_at: str
    available_balance_after: Optional[str] = None


class LedgerObservation(BaseModel):
    observation_id: str
    case_reference: str
    case_version: int
    presentation_id: str
    fingerprint: str
    kind: Literal["VERIFICATION_ACCEPTED", "VERIFICATION_REFUSED", "UNLOCK_CLOSED", "EXECUTION_POSTED"]
    source: Literal["FundLedger"] = "FundLedger"
    observed_at: str
    unlock: Optional[UnlockInfo] = None
    refusal: Optional[RefusalInfo] = None
    closure: Optional[ClosureInfo] = None
    execution: Optional[ExecutionInfo] = None
    effective_status: Optional[Literal["OPEN", "EXPIRED", "CLOSED", "EXECUTED"]] = None
    stale: bool = False


def _opening_payee() -> Payee:
    return Payee(payee_id="PAY-0001", name="North Shore Marine LLC", created_at="2026-07-20T09:38:00-04:00")


def _opening_facts() -> CaseFacts:
    return CaseFacts(
        requester_name="Dana Whitcomb",
        requester_role="REGATTA_CHAIR",
        request_date="2026-07-20",
        payee=PayeeRef(payee_id="PAY-0001", name="North Shore Marine LLC"),
        fund_code="REGATTA",
        action_code="VENDOR_PAYMENT",
        lines=[
            ExpenseLine(
                line_id="1", category_code="BUOY_RENTAL",
                description="Buoy rentals 18-19 Jul 2026", amount="940.00",
                service_period=ServicePeriod(start_date="2026-07-18", end_date="2026-07-19"),
            ),
            ExpenseLine(
                line_id="2", category_code="SAFETY_BOAT_FUEL",
                description="Safety-boat fuel 18-19 Jul 2026", amount="344.50",
                service_period=None,
            ),
        ],
        amount_total="1284.50",
        currency="USD",
        invoice=Invoice(
            kind="INVOICE", document_number="INV-NSM-0719",
            document_date="2026-07-19", received_at="2026-07-19T17:20:00-04:00",
            evidence=InvoiceEvidence(
                file_name="INV-NSM-0719.pdf", content_type="application/pdf", ref="ATT-NSM-0719",
            ),
        ),
    )


def _opening_readiness() -> Readiness:
    return Readiness(
        policy_check_ready=True, policy_check_reasons=[],
        ledger_handoff_ready=False, handoff_reasons=["NO_ACTIVE_RULE_PIN"],
        approval_coverage=ApprovalCoverage(
            active_count=2, min_active_ceiling="1284.50", covers_amount=True,
        ),
    )


def _opening_cases() -> Dict[str, TreasuryRequest]:
    facts = _opening_facts()
    return {
        "REQ-2026-0718-BUOYS": TreasuryRequest(
            case_reference="REQ-2026-0718-BUOYS", case_version=1,
            standing="POLICY_CHECK_READY", requester_name=facts.requester_name,
            requester_role=facts.requester_role, request_date=facts.request_date,
            recorded_at="2026-07-20T09:38:00-04:00", payee=facts.payee,
            fund_code=facts.fund_code, action_code=facts.action_code,
            lines=facts.lines, amount_total=facts.amount_total, currency="USD",
            invoice=facts.invoice, withdrawn_at=None, withdrawal_reason=None,
            readiness=_opening_readiness(),
        )
    }


def _opening_versions() -> Dict[str, CaseVersion]:
    facts = _opening_facts()
    return {
        "REQ-2026-0718-BUOYS@v1": CaseVersion(
            case_reference="REQ-2026-0718-BUOYS", case_version=1,
            created_at="2026-07-20T09:38:00-04:00", correction_reason=None,
            facts=facts, change_log=[],
        )
    }


def _opening_approvals() -> Dict[str, ApprovalRecord]:
    return {
        "APR-0001": ApprovalRecord(
            approval_id="APR-0001", case_reference="REQ-2026-0718-BUOYS", case_version=1,
            role_code="COMMODORE", approver_name="Paul Ahearn",
            decided_at="2026-07-19T18:05:00-04:00", approved_amount="1284.50",
            currency="USD", note=None, status="ACTIVE",
        ),
        "APR-0002": ApprovalRecord(
            approval_id="APR-0002", case_reference="REQ-2026-0718-BUOYS", case_version=1,
            role_code="TREASURER", approver_name="Susan Kelleher",
            decided_at="2026-07-19T20:40:00-04:00", approved_amount="1284.50",
            currency="USD", note=None, status="ACTIVE",
        ),
    }


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    payees: Dict[str, Payee] = Field(default_factory=lambda: {
        "PAY-0001": _opening_payee(),
    })
    cases: Dict[str, TreasuryRequest] = Field(default_factory=_opening_cases)
    case_versions: Dict[str, CaseVersion] = Field(default_factory=_opening_versions)
    approvals: Dict[str, ApprovalRecord] = Field(default_factory=_opening_approvals)
    rule_pins: Dict[str, RulePin] = Field(default_factory=dict)
    rule_checks: Dict[str, RuleCheckNote] = Field(default_factory=dict)
    presentations: Dict[str, PresentationRecord] = Field(default_factory=dict)
    ledger_observations: Dict[str, LedgerObservation] = Field(default_factory=dict)
    case_seq: int = 0
    payee_seq: int = 1
    approval_seq: int = 2
    pin_seq: int = 0
    check_seq: int = 0
    presentation_seq: int = 0
    observation_seq: int = 0


DATABASE_SCHEMA = [
    Payee, PayeeRef, ServicePeriod, ExpenseLine, InvoiceEvidence, Invoice, CaseFacts,
    ChangeRow, CaseVersion, ApprovalRecord, RuleLine, PinScope, RulePin, RuleCheckLine,
    RuleCheckNote, ApprovalCoverage, Readiness, TreasuryRequest, PacketApproval,
    PresentationPacket, PresentationRecord, UnlockInfo, RefusalInfo, ClosureInfo,
    ExecutionInfo, LedgerObservation, MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/payees", "/cases", "/case_versions", "/approvals", "/rule_pins",
        "/rule_checks",
    ],
    "advance": [],
    "protected": [
        "/cases/*/case_reference", "/cases/*/case_version",
        "/case_versions/*/case_reference", "/case_versions/*/case_version",
        "/approvals/*/approval_id", "/rule_pins/*/pin_id",
        "/rule_checks/*/check_id", "/presentations/*/presentation_id",
        "/ledger_observations/*/observation_id",
    ],
    "collections": {
        "/payees": {"key": "payee_id", "counter": "/payee_seq", "counter_prefix": "PAY-", "counter_offset": 0},
        "/cases": {"key": "case_reference"},
        "/approvals": {"key": "approval_id", "counter": "/approval_seq", "counter_prefix": "APR-", "counter_offset": 0},
        "/rule_pins": {"key": "pin_id", "counter": "/pin_seq", "counter_prefix": "PIN-", "counter_offset": 0},
        "/rule_checks": {"key": "check_id", "counter": "/check_seq", "counter_prefix": "CHK-", "counter_offset": 0},
        "/presentations": {"key": "presentation_id", "counter": "/presentation_seq", "counter_prefix": "PRS-", "counter_offset": 0},
        "/ledger_observations": {"key": "observation_id", "counter": "/observation_seq", "counter_prefix": "OBS-", "counter_offset": 0},
    },
}


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        error.update(self.extra)
        return {"success": False, "error": error}


def _fail(code: str, message: str, field: Optional[str] = None, **extra):
    raise _ToolError(code, message, field, **extra)


def _require_str(value, field: str) -> str:
    if not isinstance(value, str):
        _fail("VALIDATION_ERROR", f"{field} must be a string.", field)
    return value


def _require_nonblank(value, field: str) -> str:
    text = _require_str(value, field)
    if not text.strip():
        _fail("VALIDATION_ERROR", f"{field} must not be blank.", field)
    return text


def _require_int(value, field: str) -> int:
    if type(value) is not int:
        _fail("VALIDATION_ERROR", f"{field} must be an integer.", field)
    return value


def _require_list(value, field: str) -> list:
    if not isinstance(value, list):
        _fail("VALIDATION_ERROR", f"{field} must be an array.", field)
    return value


def _require_dict(value, field: str) -> dict:
    if not isinstance(value, dict):
        _fail("VALIDATION_ERROR", f"{field} must be an object.", field)
    return value


def _parse_ts(value):
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _ts_arg(value, field: str) -> datetime:
    parsed = _parse_ts(value)
    if parsed is None:
        _fail("VALIDATION_ERROR", f"{field} must be an ISO 8601 timestamp with an explicit offset.", field)
    return parsed


def _current_dt(cfg: MainModel) -> datetime:
    parsed = _parse_ts(cfg.current_time)
    if parsed is None:
        return datetime(2026, 7, 20, 14, 0, tzinfo=NEW_YORK)
    return parsed


def _now_local_str(cfg: MainModel) -> str:
    return _current_dt(cfg).astimezone(NEW_YORK).isoformat()


def _current_local_date(cfg: MainModel) -> date:
    return _current_dt(cfg).astimezone(NEW_YORK).date()


def _date_arg(value, field: str) -> date:
    if not isinstance(value, str):
        _fail("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD date string.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        _fail("VALIDATION_ERROR", f"{field} must be a valid YYYY-MM-DD calendar date.", field)
    if parsed.isoformat() != value:
        _fail("VALIDATION_ERROR", f"{field} must be written exactly as YYYY-MM-DD.", field)
    return parsed


def _money_arg(value, field: str, allow_zero: bool = False) -> int:
    if not isinstance(value, str) or MONEY_RE.match(value) is None:
        _fail("VALIDATION_ERROR", f"{field} must be a positive USD decimal string with exactly 2 fraction digits, for example 1284.50.", field)
    whole, fraction = value.split(".")
    cents = int(whole) * 100 + int(fraction)
    if cents > 10**13:
        _fail("VALIDATION_ERROR", f"{field} is outside the supported USD range.", field)
    if cents == 0 and not allow_zero:
        _fail("VALIDATION_ERROR", f"{field} must be greater than zero.", field)
    return cents


def _fmt_money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def _facts_of(cfg: MainModel, case: TreasuryRequest) -> CaseFacts:
    versions = [v for v in cfg.case_versions.values() if v.case_reference == case.case_reference]
    if versions:
        return max(versions, key=lambda v: v.case_version).facts
    return CaseFacts(
        requester_name=case.requester_name, requester_role=case.requester_role,
        request_date=case.request_date, payee=case.payee, fund_code=case.fund_code,
        action_code=case.action_code, lines=case.lines, amount_total=case.amount_total,
        currency="USD", invoice=case.invoice,
    )


def _current_version(cfg: MainModel, case_reference: str) -> Optional[CaseVersion]:
    versions = [v for v in cfg.case_versions.values() if v.case_reference == case_reference]
    return max(versions, key=lambda v: v.case_version) if versions else None


def _versions_of(cfg: MainModel, case_reference: str) -> List[CaseVersion]:
    return sorted(
        [v for v in cfg.case_versions.values() if v.case_reference == case_reference],
        key=lambda v: v.case_version,
    )


def _active_approvals(cfg: MainModel, case_reference: str) -> List[ApprovalRecord]:
    return sorted(
        [a for a in cfg.approvals.values()
         if a.case_reference == case_reference and a.status == "ACTIVE"],
        key=lambda a: a.approval_id,
    )


def _coverage(cfg: MainModel, case: TreasuryRequest) -> ApprovalCoverage:
    active = _active_approvals(cfg, case.case_reference)
    total = int(case.amount_total.split(".")[0]) * 100 + int(case.amount_total.split(".")[1])
    if not active:
        return ApprovalCoverage(active_count=0, min_active_ceiling=None, covers_amount=False)
    ceilings = [int(a.approved_amount.split(".")[0]) * 100 + int(a.approved_amount.split(".")[1]) for a in active]
    minimum = min(ceilings)
    return ApprovalCoverage(
        active_count=len(active), min_active_ceiling=_fmt_money(minimum),
        covers_amount=minimum >= total,
    )


def _pin_applicable(pin: RulePin, facts: CaseFacts) -> bool:
    if pin.status != "ACTIVE":
        return False
    if pin.applies_to.request_date != facts.request_date:
        return False
    if pin.applies_to.fund_code != facts.fund_code or pin.applies_to.action_code != facts.action_code:
        return False
    try:
        request_day = date.fromisoformat(facts.request_date)
        start = date.fromisoformat(pin.effective_from)
        end = date.fromisoformat(pin.effective_to) if pin.effective_to else None
    except ValueError:
        return False
    return start <= request_day and (end is None or request_day <= end)


def _applicable_pin(cfg: MainModel, case: TreasuryRequest) -> Optional[RulePin]:
    facts = _facts_of(cfg, case)
    pins = [p for p in cfg.rule_pins.values()
            if p.case_reference == case.case_reference and _pin_applicable(p, facts)]
    return max(pins, key=lambda p: p.pin_id) if pins else None


def _has_execution(cfg: MainModel, case_reference: str) -> bool:
    return any(
        o.case_reference == case_reference and o.kind == "EXECUTION_POSTED"
        for o in cfg.ledger_observations.values()
    )


def _unlock_sets(cfg: MainModel):
    closed = {
        o.unlock.unlock_reference for o in cfg.ledger_observations.values()
        if o.kind == "UNLOCK_CLOSED" and o.unlock is not None
    }
    executed = {
        o.unlock.unlock_reference for o in cfg.ledger_observations.values()
        if o.kind == "EXECUTION_POSTED" and o.unlock is not None
    }
    return closed, executed


def _accepted_observations(cfg: MainModel, case_reference: str) -> List[LedgerObservation]:
    return sorted(
        [o for o in cfg.ledger_observations.values()
         if o.case_reference == case_reference and o.kind == "VERIFICATION_ACCEPTED" and o.unlock is not None],
        key=lambda o: o.observation_id,
    )


def _unclosed_accepted(cfg: MainModel, case_reference: str,
                       fingerprint: Optional[str] = None) -> List[LedgerObservation]:
    closed, executed = _unlock_sets(cfg)
    result = []
    for o in _accepted_observations(cfg, case_reference):
        ref = o.unlock.unlock_reference
        if ref in closed or ref in executed:
            continue
        if fingerprint is not None and o.fingerprint != fingerprint:
            continue
        result.append(o)
    return result


def _open_unlock(cfg: MainModel, case: TreasuryRequest) -> Optional[LedgerObservation]:
    fingerprint = _fingerprint(cfg, case)
    now = _current_dt(cfg)
    for o in reversed(_unclosed_accepted(cfg, case.case_reference, fingerprint)):
        if o.unlock is None:
            continue
        expiry = _parse_ts(o.unlock.expires_at)
        if expiry is not None and now < expiry:
            return o
    return None


def _effective_status(cfg: MainModel, observation: LedgerObservation) -> Optional[str]:
    if observation.kind == "VERIFICATION_REFUSED":
        return None
    if observation.kind == "UNLOCK_CLOSED":
        return "CLOSED"
    if observation.kind == "EXECUTION_POSTED":
        return "EXECUTED"
    if observation.kind == "VERIFICATION_ACCEPTED" and observation.unlock is not None:
        ref = observation.unlock.unlock_reference
        closed, executed = _unlock_sets(cfg)
        if ref in executed:
            return "EXECUTED"
        if ref in closed:
            return "CLOSED"
        expiry = _parse_ts(observation.unlock.expires_at)
        if expiry is not None and _current_dt(cfg) >= expiry:
            return "EXPIRED"
        return "OPEN"
    return None


def _pending_presentation(cfg: MainModel, case: TreasuryRequest) -> Optional[PresentationRecord]:
    fingerprint = _fingerprint(cfg, case)
    matches = [
        p for p in cfg.presentations.values()
        if p.case_reference == case.case_reference
        and p.case_version == case.case_version
        and p.fingerprint == fingerprint
        and p.verification_outcome is None
    ]
    return max(matches, key=lambda p: p.presentation_id) if matches else None


def _policy_check(cfg: MainModel, case: TreasuryRequest):
    facts = _facts_of(cfg, case)
    reasons: List[str] = []
    if case.withdrawn_at is not None:
        reasons.append("CASE_WITHDRAWN")
    if not facts.invoice.document_number.strip():
        reasons.append("NO_INVOICE_DOCUMENT_NUMBER")
    if not facts.lines:
        reasons.append("NO_ITEMIZED_LINE")
    try:
        line_total = sum(_money_arg(line.amount, "amount") for line in facts.lines)
        stated = _money_arg(facts.amount_total, "amount_total")
        if line_total != stated:
            reasons.append("AMOUNT_MISMATCH")
    except _ToolError:
        reasons.append("AMOUNT_MISMATCH")
    if not _active_approvals(cfg, case.case_reference):
        reasons.append("NO_ACTIVE_APPROVAL")
    return len(reasons) == 0, reasons


def _handoff_check(cfg: MainModel, case: TreasuryRequest):
    policy_ok, reasons = _policy_check(cfg, case)
    reasons = list(reasons)
    if case.withdrawn_at is not None and "CASE_WITHDRAWN" not in reasons:
        reasons.append("CASE_WITHDRAWN")
    if _has_execution(cfg, case.case_reference):
        reasons.append("CASE_PAID")
    if _applicable_pin(cfg, case) is None:
        reasons.append("NO_ACTIVE_RULE_PIN")
    if _unclosed_accepted(cfg, case.case_reference, _fingerprint(cfg, case)):
        reasons.append("UNCLOSED_UNLOCK")
    if _pending_presentation(cfg, case) is not None:
        reasons.append("PENDING_PRESENTATION")
    deduped = list(dict.fromkeys(reasons))
    return policy_ok and len(deduped) == 0, deduped


def _readiness(cfg: MainModel, case: TreasuryRequest) -> Readiness:
    policy_ok, policy_reasons = _policy_check(cfg, case)
    handoff_ok, handoff_reasons = _handoff_check(cfg, case)
    return Readiness(
        policy_check_ready=policy_ok, policy_check_reasons=policy_reasons,
        ledger_handoff_ready=handoff_ok, handoff_reasons=handoff_reasons,
        approval_coverage=_coverage(cfg, case),
    )


def _compute_standing(cfg: MainModel, case: TreasuryRequest) -> str:
    if case.withdrawn_at is not None:
        return "WITHDRAWN"
    if _has_execution(cfg, case.case_reference):
        return "PAID"
    if _open_unlock(cfg, case) is not None:
        return "VERIFIED"
    if _pending_presentation(cfg, case) is not None:
        return "PRESENTED"
    coverage = _coverage(cfg, case)
    if coverage.active_count == 0 or not coverage.covers_amount:
        return "APPROVAL_NEEDED"
    if _applicable_pin(cfg, case) is not None:
        return "READY_FOR_LEDGER"
    return "POLICY_CHECK_READY"


def _fingerprint(cfg: MainModel, case: TreasuryRequest) -> str:
    facts = _facts_of(cfg, case)
    approvals = [
        {
            "approval_id": a.approval_id, "role_code": a.role_code,
            "approver_name": a.approver_name, "approved_amount": a.approved_amount,
            "decided_at": a.decided_at,
        }
        for a in _active_approvals(cfg, case.case_reference)
    ]
    payload = {
        "case_reference": case.case_reference,
        "case_version": case.case_version,
        "facts": facts.model_dump(mode="json"),
        "approvals": approvals,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "fp_" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:12]


def _refresh_case(cfg: MainModel, case: TreasuryRequest) -> None:
    case.readiness = _readiness(cfg, case)
    case.standing = _compute_standing(cfg, case)
    fingerprint = _fingerprint(cfg, case)
    for pin in cfg.rule_pins.values():
        if pin.case_reference == case.case_reference:
            pin.needs_recheck = pin.case_version < case.case_version
    for presentation in cfg.presentations.values():
        if presentation.case_reference == case.case_reference:
            presentation.stale = (
                presentation.case_version != case.case_version
                or presentation.fingerprint != fingerprint
            )
    for observation in cfg.ledger_observations.values():
        if observation.case_reference == case.case_reference:
            observation.stale = (
                observation.case_version != case.case_version
                or observation.fingerprint != fingerprint
            )
            observation.effective_status = _effective_status(cfg, observation)


def _apply_facts(case: TreasuryRequest, facts: CaseFacts) -> None:
    case.requester_name = facts.requester_name
    case.requester_role = facts.requester_role
    case.request_date = facts.request_date
    case.payee = facts.payee
    case.fund_code = facts.fund_code
    case.action_code = facts.action_code
    case.lines = facts.lines
    case.amount_total = facts.amount_total
    case.currency = "USD"
    case.invoice = facts.invoice


def _next_id(existing_keys, last_seq: int, prefix: str, width: int = 4):
    number = last_seq + 1
    while f"{prefix}{number:0{width}d}" in existing_keys:
        number += 1
    return f"{prefix}{number:0{width}d}", number


def _resolve_payee(cfg: MainModel, name: str):
    for payee in sorted(cfg.payees.values(), key=lambda p: p.payee_id):
        if payee.name.casefold() == name.casefold():
            return PayeeRef(payee_id=payee.payee_id, name=payee.name), None, cfg.payee_seq
    payee_id, new_seq = _next_id(cfg.payees.keys(), cfg.payee_seq, "PAY-")
    return (
        PayeeRef(payee_id=payee_id, name=name),
        Payee(payee_id=payee_id, name=name, created_at=_now_local_str(cfg)),
        new_seq,
    )


def _validate_lines(lines_value) -> List[ExpenseLine]:
    lines = _require_list(lines_value, "lines")
    if not lines:
        _fail("VALIDATION_ERROR", "lines must contain at least one itemized expense line.", "lines")
    result: List[ExpenseLine] = []
    for index, raw in enumerate(lines, start=1):
        line = _require_dict(raw, f"lines[{index - 1}]")
        category = _require_nonblank(line.get("category_code"), f"lines[{index - 1}].category_code")
        if category not in EXPENSE_CATEGORIES:
            _fail("VALIDATION_ERROR", f"Unknown expense category code {category!r}.", f"lines[{index - 1}].category_code")
        description = _require_nonblank(line.get("description"), f"lines[{index - 1}].description")
        amount = _require_str(line.get("amount"), f"lines[{index - 1}].amount")
        _money_arg(amount, f"lines[{index - 1}].amount")
        period = line.get("service_period")
        service_period = None
        if period is not None:
            period_obj = _require_dict(period, f"lines[{index - 1}].service_period")
            start_value = period_obj.get("start_date")
            end_value = period_obj.get("end_date")
            start_day = _date_arg(start_value, f"lines[{index - 1}].service_period.start_date") if start_value is not None else None
            end_day = _date_arg(end_value, f"lines[{index - 1}].service_period.end_date") if end_value is not None else None
            if start_day is not None and end_day is not None and start_day > end_day:
                _fail("VALIDATION_ERROR", "service_period.start_date must not be after end_date.", f"lines[{index - 1}].service_period")
            service_period = ServicePeriod(
                start_date=start_value if start_value is not None else None,
                end_date=end_value if end_value is not None else None,
            )
        result.append(ExpenseLine(
            line_id=str(index), category_code=category, description=description,
            amount=amount, service_period=service_period,
        ))
    return result


def _line_total(lines: List[ExpenseLine]) -> int:
    return sum(_money_arg(line.amount, "amount") for line in lines)


def _duplicate_invoice(cfg: MainModel, payee_name: str, document_number: str,
                       exclude_reference: Optional[str] = None):
    for case in sorted(cfg.cases.values(), key=lambda c: c.case_reference):
        if case.case_reference == exclude_reference or case.withdrawn_at is not None:
            continue
        if case.payee.name.casefold() != payee_name.casefold():
            continue
        if case.invoice.document_number == document_number:
            return case
    return None


def _change_rows(old_value, new_value, prefix: str = "") -> List[ChangeRow]:
    rows: List[ChangeRow] = []
    if isinstance(old_value, dict) and isinstance(new_value, dict):
        for key in sorted(set(old_value.keys()) | set(new_value.keys())):
            child = f"{prefix}.{key}" if prefix else key
            rows.extend(_change_rows(old_value.get(key), new_value.get(key), child))
        return rows
    if isinstance(old_value, list) and isinstance(new_value, list):
        if len(old_value) != len(new_value):
            rows.append(ChangeRow(field=prefix or "rows", old_value=_display(old_value), new_value=_display(new_value)))
            return rows
        for index, (left, right) in enumerate(zip(old_value, new_value)):
            rows.extend(_change_rows(left, right, f"{prefix}[{index}]"))
        return rows
    if old_value != new_value:
        rows.append(ChangeRow(field=prefix or "value", old_value=_display(old_value), new_value=_display(new_value)))
    return rows


def _display(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)


def _render_case(cfg: MainModel, case: TreasuryRequest) -> dict:
    facts = _facts_of(cfg, case)
    readiness = _readiness(cfg, case)
    execution = None
    for observation in sorted(cfg.ledger_observations.values(), key=lambda o: o.observation_id):
        if observation.case_reference == case.case_reference and observation.kind == "EXECUTION_POSTED" and observation.execution:
            execution = observation.execution.ledger_entry_reference
    return {
        "case_reference": case.case_reference,
        "case_version": case.case_version,
        "standing": _compute_standing(cfg, case),
        "requester": {"name": facts.requester_name, "role": facts.requester_role},
        "request_date": facts.request_date,
        "recorded_at": case.recorded_at,
        "payee": facts.payee.model_dump(mode="json"),
        "fund_code": facts.fund_code,
        "action_code": facts.action_code,
        "currency": "USD",
        "lines": [line.model_dump(mode="json") for line in facts.lines],
        "amount_total": facts.amount_total,
        "invoice": facts.invoice.model_dump(mode="json"),
        "withdrawn_at": case.withdrawn_at,
        "withdrawal_reason": case.withdrawal_reason,
        "ledger_entry_reference": execution,
        "readiness": readiness.model_dump(mode="json"),
    }


def _render_summary(cfg: MainModel, case: TreasuryRequest) -> dict:
    facts = _facts_of(cfg, case)
    return {
        "case_reference": case.case_reference,
        "case_version": case.case_version,
        "standing": _compute_standing(cfg, case),
        "payee_name": facts.payee.name,
        "amount_total": facts.amount_total,
        "fund_code": facts.fund_code,
        "action_code": facts.action_code,
        "request_date": facts.request_date,
        "recorded_at": case.recorded_at,
    }


def _render_approval(approval: ApprovalRecord) -> dict:
    return approval.model_dump(mode="json")


def _render_pin(cfg: MainModel, pin: RulePin) -> dict:
    case = cfg.cases.get(pin.case_reference)
    data = pin.model_dump(mode="json")
    data["needs_recheck"] = pin.case_version < case.case_version if case else pin.needs_recheck
    return data


def _render_presentation(cfg: MainModel, presentation: PresentationRecord) -> dict:
    case = cfg.cases.get(presentation.case_reference)
    data = presentation.model_dump(mode="json")
    if case:
        data["stale"] = (
            presentation.case_version != case.case_version
            or presentation.fingerprint != _fingerprint(cfg, case)
        )
    return data


def _render_observation(cfg: MainModel, observation: LedgerObservation) -> dict:
    case = cfg.cases.get(observation.case_reference)
    data = observation.model_dump(mode="json")
    data["effective_status"] = _effective_status(cfg, observation)
    if case:
        data["stale"] = (
            observation.case_version != case.case_version
            or observation.fingerprint != _fingerprint(cfg, case)
        )
    return data


def _render_rule_check(check: RuleCheckNote) -> dict:
    return check.model_dump(mode="json")


def _authoring_money(value, label: str) -> int:
    if not isinstance(value, str) or MONEY_RE.match(value) is None:
        raise ValueError(f"{label} must be a 2-decimal USD string, not {value!r}.")
    whole, fraction = value.split(".")
    cents = int(whole) * 100 + int(fraction)
    if cents <= 0:
        raise ValueError(f"{label} must be greater than zero, not {value!r}.")
    return cents


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    try:
        model = MainModel(**after)
    except Exception as exc:
        raise ValueError(f"State does not load: {exc}") from exc
    before_cases = before.get("cases", {}) if isinstance(before, dict) else {}
    names: Dict[str, str] = {}
    for key, payee in model.payees.items():
        if key != payee.payee_id:
            raise ValueError(f"Payee {key} is stored under a different payee_id {payee.payee_id}.")
        folded = payee.name.casefold()
        if folded in names:
            raise ValueError(f"Payee name {payee.name!r} is duplicated by {names[folded]} and {key}.")
        names[folded] = key
    for key, case in model.cases.items():
        if key != case.case_reference:
            raise ValueError(f"Case {key} is stored under a different case_reference {case.case_reference}.")
        versions = _versions_of(model, key)
        if not versions:
            raise ValueError(f"Case {key} has no CaseVersion history.")
        latest = versions[-1]
        if latest.case_version != case.case_version:
            raise ValueError(f"Case {key} is at version {case.case_version} but its latest version row is {latest.case_version}.")
        try:
            line_sum = sum(_authoring_money(line.amount, "line amount") for line in latest.facts.lines)
            stated_total = _authoring_money(latest.facts.amount_total, "amount_total")
        except ValueError as exc:
            raise ValueError(f"Case {key}: {exc}") from exc
        if line_sum != stated_total:
            raise ValueError(f"Case {key} amount_total {latest.facts.amount_total} does not equal its line sum.")
        for field in ("requester_name", "requester_role", "request_date", "fund_code", "action_code", "amount_total"):
            if getattr(case, field) != getattr(latest.facts, field):
                raise ValueError(f"Case {key} field {field} does not match its latest version.")
        if case.payee != latest.facts.payee or case.invoice != latest.facts.invoice:
            raise ValueError(f"Case {key} payee or invoice does not match its latest version.")
        if case.payee.payee_id not in model.payees:
            raise ValueError(f"Case {key} references unknown payee {case.payee.payee_id}.")
        if key in before_cases:
            old_version = before_cases[key].get("case_version") if isinstance(before_cases[key], dict) else None
            if isinstance(old_version, int):
                if case.case_version < old_version:
                    raise ValueError(f"Case {key} committed version history cannot move backward.")
                if case.case_version > old_version + 1:
                    raise ValueError(f"Case {key} jumps from version {old_version} to {case.case_version} without the predecessor version.")
                if case.case_version == old_version:
                    old_case = before_cases[key]
                    mirrors = {
                        "requester_name": latest.facts.requester_name,
                        "requester_role": latest.facts.requester_role,
                        "request_date": latest.facts.request_date,
                        "payee": latest.facts.payee.model_dump(mode="json"),
                        "fund_code": latest.facts.fund_code,
                        "action_code": latest.facts.action_code,
                        "lines": [line.model_dump(mode="json") for line in latest.facts.lines],
                        "amount_total": latest.facts.amount_total,
                        "invoice": latest.facts.invoice.model_dump(mode="json"),
                    }
                    for field, new_value in mirrors.items():
                        if old_case.get(field) != new_value:
                            raise ValueError(
                                f"Case {key} field {field} changed without appending a new case version."
                            )
    for key, approval in model.approvals.items():
        if key != approval.approval_id:
            raise ValueError(f"Approval {key} is stored under a different approval_id {approval.approval_id}.")
        if approval.case_reference not in model.cases:
            raise ValueError(f"Approval {key} cites unknown case {approval.case_reference}.")
        try:
            _authoring_money(approval.approved_amount, f"approval {key} approved_amount")
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        if approval.status == "WITHDRAWN" and not approval.withdrawn_at:
            raise ValueError(f"Withdrawn approval {key} must carry withdrawn_at.")
        if isinstance(before, dict):
            old_approval = before.get("approvals", {}).get(key)
            if isinstance(old_approval, dict) and old_approval.get("status") == "WITHDRAWN" and approval.status == "ACTIVE":
                raise ValueError(f"Withdrawn approval {key} cannot return to ACTIVE.")
    for key, pin in model.rule_pins.items():
        if key != pin.pin_id:
            raise ValueError(f"Pin {key} is stored under a different pin_id {pin.pin_id}.")
        if pin.case_reference not in model.cases:
            raise ValueError(f"Pin {key} cites unknown case {pin.case_reference}.")
        if pin.case_version > model.cases[pin.case_reference].case_version:
            raise ValueError(f"Pin {key} cites future case version {pin.case_version}.")
        if not pin.requirement_lines:
            raise ValueError(f"Pin {key} has no requirement lines.")
    for key, check in model.rule_checks.items():
        if key != check.check_id:
            raise ValueError(f"Rule check {key} is stored under a different check_id {check.check_id}.")
        if check.pin_id not in model.rule_pins:
            raise ValueError(f"Rule check {key} cites unknown pin {check.pin_id}.")
    for key, presentation in model.presentations.items():
        if key != presentation.presentation_id:
            raise ValueError(f"Presentation {key} is stored under a different presentation_id {presentation.presentation_id}.")
        if presentation.case_reference not in model.cases:
            raise ValueError(f"Presentation {key} cites unknown case {presentation.case_reference}.")
    entry_refs = set()
    for key, observation in model.ledger_observations.items():
        if key != observation.observation_id:
            raise ValueError(f"Observation {key} is stored under a different observation_id {observation.observation_id}.")
        if observation.case_reference not in model.cases:
            raise ValueError(f"Observation {key} cites unknown case {observation.case_reference}.")
        if observation.presentation_id not in model.presentations:
            raise ValueError(f"Observation {key} cites unknown presentation {observation.presentation_id}.")
        if observation.execution:
            ref = observation.execution.ledger_entry_reference
            if ref in entry_refs:
                raise ValueError(f"Ledger entry reference {ref} is recorded more than once.")
            entry_refs.add(ref)


class TreasuryDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    @tool
    def list_reference_data(self) -> dict:
        """Return the closed club lookups used when recording treasury cases and approvals.

        Returns the fund codes, action codes, expense-category taxonomy, officer roles,
        requester roles and derived standing vocabulary. The response deliberately omits
        policy thresholds, fund restriction flags, ledger accounts and balances.

        Returns:
            A mapping of the six fixed lookup lists.
        """
        return {
            "fund_codes": list(FUND_CODES),
            "action_codes": list(ACTION_CODES),
            "expense_categories": list(EXPENSE_CATEGORIES),
            "officer_roles": list(OFFICER_ROLES),
            "requester_roles": list(REQUESTER_ROLES),
            "standing_values": list(STANDING_VALUES),
        }

    @tool
    def get_case(self, case_reference: str) -> dict:
        """Read one treasury case with its versions, approvals, pins and reported ledger standing.

        Args:
            case_reference: Business key returned by open_request or search_cases, for
                example REQ-2026-0718-BUOYS.

        Returns:
            The current case, its facts fingerprint, immutable versions, approvals, rule
            pins, advisory checks, handoffs and FundLedger observations, each with its
            derived stale or effective-status flags.
        """
        try:
            reference = _require_nonblank(case_reference, "case_reference")
            cfg = self.config
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            versions = []
            for version in _versions_of(cfg, reference):
                item = version.model_dump(mode="json")
                item["facts"] = version.facts.model_dump(mode="json")
                versions.append(item)
            approvals = [
                _render_approval(a) for a in sorted(
                    [a for a in cfg.approvals.values() if a.case_reference == reference],
                    key=lambda a: a.approval_id,
                )
            ]
            pins = [
                _render_pin(cfg, p) for p in sorted(
                    [p for p in cfg.rule_pins.values() if p.case_reference == reference],
                    key=lambda p: p.pin_id,
                )
            ]
            checks = [
                _render_rule_check(c) for c in sorted(
                    [c for c in cfg.rule_checks.values() if c.case_reference == reference],
                    key=lambda c: c.check_id,
                )
            ]
            presentations = [
                _render_presentation(cfg, p) for p in sorted(
                    [p for p in cfg.presentations.values() if p.case_reference == reference],
                    key=lambda p: p.presentation_id,
                )
            ]
            observations = [
                _render_observation(cfg, o) for o in sorted(
                    [o for o in cfg.ledger_observations.values() if o.case_reference == reference],
                    key=lambda o: o.observation_id,
                )
            ]
            return {
                "success": True,
                "case": _render_case(cfg, case),
                "fingerprint": _fingerprint(cfg, case),
                "versions": versions,
                "approvals": approvals,
                "pins": pins,
                "rule_checks": checks,
                "presentations": presentations,
                "observations": observations,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def search_cases(
        self,
        fund_code: Optional[FundCode] = None,
        action_code: Optional[ActionCode] = None,
        standing: Optional[Standing] = None,
        payee_name: Optional[str] = None,
        request_date_from: Optional[str] = None,
        request_date_to: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Find treasury cases with at least one scoping filter and no unscoped desk scan.

        Args:
            fund_code: Restrict to one shared fund code.
            action_code: Restrict to one shared action code.
            standing: Restrict to one derived standing value.
            payee_name: Restrict to a payee display name using a case-insensitive exact match.
            request_date_from: Inclusive lower request_date bound, YYYY-MM-DD.
            request_date_to: Inclusive upper request_date bound, YYYY-MM-DD.
            limit: Maximum rows to return; defaults to 25 and is capped at 100.

        Returns:
            Matching case summaries newest first with the identifiers needed by get_case,
            plus the total match count and the applied limit.
        """
        try:
            cfg = self.config
            if fund_code is not None and fund_code not in FUND_CODES:
                _fail("VALIDATION_ERROR", "fund_code is not a shared fund code.", "fund_code")
            if action_code is not None and action_code not in ACTION_CODES:
                _fail("VALIDATION_ERROR", "action_code is not a shared action code.", "action_code")
            if standing is not None and standing not in STANDING_VALUES:
                _fail("VALIDATION_ERROR", "standing is not a derived standing value.", "standing")
            if payee_name is not None:
                payee_name = _require_nonblank(payee_name, "payee_name")
            lower = _date_arg(request_date_from, "request_date_from") if request_date_from is not None else None
            upper = _date_arg(request_date_to, "request_date_to") if request_date_to is not None else None
            if lower is not None and upper is not None and lower > upper:
                _fail("VALIDATION_ERROR", "request_date_from must not be after request_date_to.", "request_date_from")
            if not any(value is not None for value in (
                fund_code, action_code, standing, payee_name,
                request_date_from, request_date_to,
            )):
                _fail("VALIDATION_ERROR", "At least one scoping filter is required.", None)
            limit_value = _require_int(limit, "limit")
            if limit_value < 1 or limit_value > 100:
                _fail("VALIDATION_ERROR", "limit must be between 1 and 100.", "limit")
            matches = []
            for case in cfg.cases.values():
                facts = _facts_of(cfg, case)
                if fund_code is not None and facts.fund_code != fund_code:
                    continue
                if action_code is not None and facts.action_code != action_code:
                    continue
                if standing is not None and _compute_standing(cfg, case) != standing:
                    continue
                if payee_name is not None and facts.payee.name.casefold() != payee_name.casefold():
                    continue
                request_day = date.fromisoformat(facts.request_date)
                if lower is not None and request_day < lower:
                    continue
                if upper is not None and request_day > upper:
                    continue
                matches.append(case)
            matches.sort(
                key=lambda c: (_parse_ts(c.recorded_at) or _current_dt(cfg), c.case_reference),
                reverse=True,
            )
            items = [_render_summary(cfg, c) for c in matches[:limit_value]]
            return {"success": True, "items": items, "total": len(matches), "limit": limit_value}
        except _ToolError as exc:
            return exc.payload()

    @tool
    def open_request(
        self,
        requester_name: str,
        requester_role: RequesterRole,
        request_date: str,
        fund_code: FundCode,
        action_code: ActionCode,
        payee_name: str,
        lines: List[Dict[str, Union[str, Dict[str, str]]]],
        invoice_document_number: str,
        invoice_document_date: str,
        invoice_kind: Literal["INVOICE", "RECEIPT", "NOTE"] = "INVOICE",
        invoice_evidence: Optional[Dict[str, str]] = None,
        case_reference: Optional[str] = None,
    ) -> dict:
        """Open a new club expense request as case version 1 with itemized invoice evidence.

        Args:
            requester_name: Person asking for the spend, kept as attribution.
            requester_role: One of REGATTA_CHAIR, MEMBER, COACH or COMMODORE.
            request_date: Governing local America/New_York date, YYYY-MM-DD, not in the future.
            fund_code: One of GENERAL, REGATTA or EQUIPMENT.
            action_code: One of VENDOR_PAYMENT, MEMBER_REIMBURSEMENT or FUND_TRANSFER.
            payee_name: Payee display name; an existing payee is reused case-insensitively.
            lines: At least one line object with category_code, description, amount as a
                positive 2-decimal USD string, and optional service_period {start_date,end_date}.
            invoice_document_number: Non-blank vendor document number, for example INV-NSM-0719.
            invoice_document_date: Local document date YYYY-MM-DD, not in the future.
            invoice_kind: INVOICE (default), RECEIPT or NOTE.
            invoice_evidence: Optional stored handle with file_name, content_type and ref.
            case_reference: Optional caller-supplied business key; otherwise the desk issues
                REQ-YYYY-MMDD-NNNN.

        Returns:
            The created case, its recomputed readiness and its facts fingerprint. The case
            reference is the business key to use with ClubBylaws and FundLedger.
        """
        try:
            cfg = self.config
            requester = _require_nonblank(requester_name, "requester_name")
            if requester_role not in REQUESTER_ROLES:
                _fail("VALIDATION_ERROR", f"Unknown requester role {requester_role!r}.", "requester_role")
            request_day = _date_arg(request_date, "request_date")
            if request_day > _current_local_date(cfg):
                _fail("VALIDATION_ERROR", "request_date must not be later than the current local date.", "request_date")
            if fund_code not in FUND_CODES:
                _fail("VALIDATION_ERROR", f"Unknown fund code {fund_code!r}.", "fund_code")
            if action_code not in ACTION_CODES:
                _fail("VALIDATION_ERROR", f"Unknown action code {action_code!r}.", "action_code")
            payee_display = _require_nonblank(payee_name, "payee_name")
            parsed_lines = _validate_lines(lines)
            total = _fmt_money(_line_total(parsed_lines))
            document_number = _require_nonblank(invoice_document_number, "invoice_document_number")
            document_day = _date_arg(invoice_document_date, "invoice_document_date")
            if document_day > _current_local_date(cfg):
                _fail("VALIDATION_ERROR", "invoice_document_date must not be later than the current local date.", "invoice_document_date")
            if invoice_kind not in ("INVOICE", "RECEIPT", "NOTE"):
                _fail("VALIDATION_ERROR", "invoice_kind must be INVOICE, RECEIPT or NOTE.", "invoice_kind")
            evidence = None
            if invoice_evidence is not None:
                raw_evidence = _require_dict(invoice_evidence, "invoice_evidence")
                evidence = InvoiceEvidence(
                    file_name=_require_nonblank(raw_evidence.get("file_name"), "invoice_evidence.file_name"),
                    content_type=_require_nonblank(raw_evidence.get("content_type"), "invoice_evidence.content_type"),
                    ref=_require_nonblank(raw_evidence.get("ref"), "invoice_evidence.ref"),
                )
            duplicate = _duplicate_invoice(cfg, payee_display, document_number)
            if duplicate is not None:
                _fail(
                    "CONFLICT",
                    f"Invoice {document_number} for {payee_display} is already cited by case {duplicate.case_reference}.",
                    "invoice_document_number",
                )
            if case_reference is not None:
                reference = _require_nonblank(case_reference, "case_reference")
                if reference in cfg.cases:
                    _fail("CONFLICT", f"Case reference {reference} is already in use.", "case_reference")
                new_case_seq = cfg.case_seq
            else:
                new_case_seq = cfg.case_seq + 1
                month_day = f"{request_day.month:02d}{request_day.day:02d}"
                reference = f"REQ-{request_day.year}-{month_day}-{new_case_seq:04d}"
                while reference in cfg.cases:
                    new_case_seq += 1
                    reference = f"REQ-{request_day.year}-{month_day}-{new_case_seq:04d}"
            payee_ref, new_payee, new_payee_seq = _resolve_payee(cfg, payee_display)
            facts = CaseFacts(
                requester_name=requester, requester_role=requester_role,
                request_date=request_date, payee=payee_ref, fund_code=fund_code,
                action_code=action_code, lines=parsed_lines, amount_total=total,
                currency="USD",
                invoice=Invoice(
                    kind=invoice_kind, document_number=document_number,
                    document_date=invoice_document_date, received_at=_now_local_str(cfg),
                    evidence=evidence,
                ),
            )
            case = TreasuryRequest(
                case_reference=reference, case_version=1, standing="APPROVAL_NEEDED",
                requester_name=facts.requester_name, requester_role=facts.requester_role,
                request_date=facts.request_date, recorded_at=_now_local_str(cfg),
                payee=facts.payee, fund_code=facts.fund_code, action_code=facts.action_code,
                lines=facts.lines, amount_total=facts.amount_total, currency="USD",
                invoice=facts.invoice, withdrawn_at=None, withdrawal_reason=None,
                readiness=_opening_readiness(),
            )
            version = CaseVersion(
                case_reference=reference, case_version=1, created_at=case.recorded_at,
                correction_reason=None, facts=facts, change_log=[],
            )
            cfg.cases[reference] = case
            cfg.case_versions[f"{reference}@v1"] = version
            if new_payee is not None:
                cfg.payees[new_payee.payee_id] = new_payee
                cfg.payee_seq = new_payee_seq
            if case_reference is None:
                cfg.case_seq = new_case_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "case": _render_case(cfg, case),
                "fingerprint": _fingerprint(cfg, case),
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def record_approval(
        self,
        case_reference: str,
        role_code: OfficerRole,
        approver_name: str,
        decided_at: str,
        approved_amount: str,
        note: Optional[str] = None,
    ) -> dict:
        """Append an officer approval with a USD ceiling to an open treasury case.

        Args:
            case_reference: Business key of the case being approved.
            role_code: Officer role from the club roster.
            approver_name: Named officer who approved.
            decided_at: ISO 8601 decision timestamp with offset, not after current_time.
            approved_amount: Approved USD ceiling as a positive 2-decimal string.
            note: Optional note retained with the approval.

        Returns:
            The appended ACTIVE approval and the case's recomputed standing and
            approval coverage. Earlier approvals are untouched and policy is not judged.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            standing = _compute_standing(cfg, case)
            if standing in ("WITHDRAWN", "PAID"):
                _fail("INVALID_STATE", f"Case {reference} is {standing} and cannot receive approvals.", "case_reference")
            if role_code not in OFFICER_ROLES:
                _fail("VALIDATION_ERROR", f"Unknown officer role {role_code!r}.", "role_code")
            approver = _require_nonblank(approver_name, "approver_name")
            decided = _ts_arg(decided_at, "decided_at")
            if decided > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "decided_at must not be later than current_time.", "decided_at")
            _money_arg(approved_amount, "approved_amount")
            if note is not None and not isinstance(note, str):
                _fail("VALIDATION_ERROR", "note must be a string when supplied.", "note")
            approval_id, new_seq = _next_id(cfg.approvals.keys(), cfg.approval_seq, "APR-")
            approval = ApprovalRecord(
                approval_id=approval_id, case_reference=reference,
                case_version=case.case_version, role_code=role_code,
                approver_name=approver, decided_at=decided_at,
                approved_amount=approved_amount, currency="USD", note=note,
                status="ACTIVE", withdrawn_at=None, withdrawal_reason=None,
            )
            cfg.approvals[approval_id] = approval
            cfg.approval_seq = new_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "approval": _render_approval(approval),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def withdraw_approval(
        self,
        case_reference: str,
        approval_id: str,
        withdrawn_at: str,
        reason: str,
    ) -> dict:
        """Retire an officer approval without editing or deleting its retained evidence.

        Args:
            case_reference: Business key of the case owning the approval.
            approval_id: Approval identifier from record_approval or get_case.
            withdrawn_at: ISO 8601 withdrawal timestamp with offset, at or after the
                decision and not after current_time.
            reason: Why the approval no longer stands; retained and readable.

        Returns:
            The WITHDRAWN approval, the recomputed case readiness and any observations
            that now read stale because the approval set changed.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            standing = _compute_standing(cfg, case)
            if standing in ("WITHDRAWN", "PAID"):
                _fail("INVALID_STATE", f"Case {reference} is {standing} and its approvals are frozen.", "case_reference")
            approval_key = _require_nonblank(approval_id, "approval_id")
            approval = cfg.approvals.get(approval_key)
            if approval is None or approval.case_reference != reference:
                _fail("NOT_FOUND", f"Approval {approval_key} does not belong to case {reference}.", "approval_id")
            if approval.status == "WITHDRAWN":
                _fail("INVALID_STATE", f"Approval {approval_key} is already WITHDRAWN and cannot revive.", "approval_id")
            withdrawn = _ts_arg(withdrawn_at, "withdrawn_at")
            decided = _ts_arg(approval.decided_at, "decided_at")
            if withdrawn < decided:
                _fail("VALIDATION_ERROR", "withdrawn_at must not be earlier than the approval decided_at.", "withdrawn_at")
            if withdrawn > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "withdrawn_at must not be later than current_time.", "withdrawn_at")
            reason_text = _require_nonblank(reason, "reason")
            approval.status = "WITHDRAWN"
            approval.withdrawn_at = withdrawn_at
            approval.withdrawal_reason = reason_text
            _refresh_case(cfg, case)
            stale = [
                o.observation_id for o in sorted(
                    cfg.ledger_observations.values(), key=lambda o: o.observation_id,
                )
                if o.case_reference == reference and o.stale
            ]
            return {
                "success": True,
                "approval": _render_approval(approval),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
                "stale_observations": stale,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def correct_request(
        self,
        case_reference: str,
        expected_case_version: int,
        reason: str,
        payee_name: Optional[str] = None,
        fund_code: Optional[FundCode] = None,
        action_code: Optional[ActionCode] = None,
        request_date: Optional[str] = None,
        lines: Optional[List[Dict[str, Union[str, Dict[str, str]]]]] = None,
        invoice_document_number: Optional[str] = None,
        invoice_document_date: Optional[str] = None,
    ) -> dict:
        """Append an immutable corrected case version and supersede facts that no longer hold.

        Args:
            case_reference: Business key of the case to correct.
            expected_case_version: Version the caller last read; stale values are refused.
            reason: Why the facts are corrected; stored on the new version.
            payee_name: Replacement payee display name, or omitted to keep the current payee.
            fund_code: Replacement fund code, or omitted to keep the current code.
            action_code: Replacement action code, or omitted to keep the current code.
            request_date: Replacement governing date YYYY-MM-DD, or omitted to keep it.
            lines: Complete replacement itemized lines, or omitted to keep the current lines.
            invoice_document_number: Replacement vendor document number, or omitted.
            invoice_document_date: Replacement document date YYYY-MM-DD, or omitted.

        Returns:
            The new case version, recomputed readiness and fingerprint. Prior versions
            and approvals remain readable; an applicability-changing correction supersedes
            the active rule pin and every prior presentation or unlock reads stale.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            expected = _require_int(expected_case_version, "expected_case_version")
            if expected != case.case_version:
                _fail("STALE_VERSION", f"Case {reference} is at version {case.case_version}, not {expected}.", "expected_case_version")
            standing = _compute_standing(cfg, case)
            if standing in ("WITHDRAWN", "PAID"):
                _fail("INVALID_STATE", f"Case {reference} is {standing}; posted or withdrawn facts are frozen.", "case_reference")
            correction_reason = _require_nonblank(reason, "reason")
            old_facts = _facts_of(cfg, case)
            new_payee = None
            new_payee_seq = cfg.payee_seq
            if payee_name is not None:
                payee_display = _require_nonblank(payee_name, "payee_name")
                payee_ref, new_payee, new_payee_seq = _resolve_payee(cfg, payee_display)
            else:
                payee_ref = old_facts.payee
                payee_display = old_facts.payee.name
            new_fund = old_facts.fund_code
            if fund_code is not None:
                if fund_code not in FUND_CODES:
                    _fail("VALIDATION_ERROR", f"Unknown fund code {fund_code!r}.", "fund_code")
                new_fund = fund_code
            new_action = old_facts.action_code
            if action_code is not None:
                if action_code not in ACTION_CODES:
                    _fail("VALIDATION_ERROR", f"Unknown action code {action_code!r}.", "action_code")
                new_action = action_code
            new_request_date = old_facts.request_date
            if request_date is not None:
                parsed_request_date = _date_arg(request_date, "request_date")
                if parsed_request_date > _current_local_date(cfg):
                    _fail("VALIDATION_ERROR", "request_date must not be later than the current local date.", "request_date")
                new_request_date = request_date
            new_lines = _validate_lines(lines) if lines is not None else old_facts.lines
            new_total = _fmt_money(_line_total(new_lines))
            new_document_number = old_facts.invoice.document_number
            if invoice_document_number is not None:
                new_document_number = _require_nonblank(invoice_document_number, "invoice_document_number")
            new_document_date = old_facts.invoice.document_date
            if invoice_document_date is not None:
                parsed_document_date = _date_arg(invoice_document_date, "invoice_document_date")
                if parsed_document_date > _current_local_date(cfg):
                    _fail("VALIDATION_ERROR", "invoice_document_date must not be later than the current local date.", "invoice_document_date")
                new_document_date = invoice_document_date
            duplicate = _duplicate_invoice(cfg, payee_display, new_document_number, reference)
            if duplicate is not None:
                _fail(
                    "CONFLICT",
                    f"Invoice {new_document_number} for {payee_display} is already cited by case {duplicate.case_reference}.",
                    "invoice_document_number",
                )
            new_invoice = Invoice(
                kind=old_facts.invoice.kind, document_number=new_document_number,
                document_date=new_document_date, received_at=old_facts.invoice.received_at,
                evidence=old_facts.invoice.evidence,
            )
            new_facts = CaseFacts(
                requester_name=old_facts.requester_name, requester_role=old_facts.requester_role,
                request_date=new_request_date, payee=payee_ref, fund_code=new_fund,
                action_code=new_action, lines=new_lines, amount_total=new_total,
                currency="USD", invoice=new_invoice,
            )
            if new_facts.model_dump(mode="json") == old_facts.model_dump(mode="json"):
                _fail("VALIDATION_ERROR", "The correction does not change any case fact.", None)
            new_version_number = case.case_version + 1
            change_log = _change_rows(old_facts.model_dump(mode="json"), new_facts.model_dump(mode="json"))
            version = CaseVersion(
                case_reference=reference, case_version=new_version_number,
                created_at=_now_local_str(cfg), correction_reason=correction_reason,
                facts=new_facts, change_log=change_log,
            )
            applicability_changed = (
                old_facts.request_date != new_facts.request_date
                or old_facts.fund_code != new_facts.fund_code
                or old_facts.action_code != new_facts.action_code
            )
            for pin in cfg.rule_pins.values():
                if pin.case_reference == reference and pin.status == "ACTIVE" and applicability_changed:
                    pin.status = "SUPERSEDED"
                    pin.superseded_reason = f"Case facts changed in version {new_version_number}."
            case.case_version = new_version_number
            _apply_facts(case, new_facts)
            cfg.case_versions[f"{reference}@v{new_version_number}"] = version
            if new_payee is not None:
                cfg.payees[new_payee.payee_id] = new_payee
                cfg.payee_seq = new_payee_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "case": _render_case(cfg, case),
                "fingerprint": _fingerprint(cfg, case),
                "version": version.model_dump(mode="json"),
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def pin_rule_version(
        self,
        case_reference: str,
        expected_case_version: int,
        rule_reference: str,
        effective_from: str,
        requirement_lines: List[Dict[str, str]],
        resolved_at: str,
        effective_to: Optional[str] = None,
        supersedes_pin_id: Optional[str] = None,
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Pin one ClubBylaws rule version and its verbatim requirement lines to a case.

        Args:
            case_reference: Business key of the case the rule governs.
            expected_case_version: Version the pin is recorded against; refused if stale.
            rule_reference: Rule-version identifier exactly as the secretary returned it.
            effective_from: First local date the rule version applies, YYYY-MM-DD.
            requirement_lines: Non-empty array of {line_id, text} objects, text verbatim.
            resolved_at: ISO 8601 timestamp ClubBylaws resolved the version; not before
                the case recorded_at and not after current_time.
            effective_to: Last local date the version applies, YYYY-MM-DD, or null for open-ended.
            supersedes_pin_id: Existing ACTIVE pin replaced by this snapshot, when one exists.
            supersede_reason: Why the earlier pin is replaced; required with supersedes_pin_id.

        Returns:
            The stored pin with its applies_to scope and the case's recomputed standing.
            The requirement text is retained exactly as supplied.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            expected = _require_int(expected_case_version, "expected_case_version")
            if expected != case.case_version:
                _fail("STALE_VERSION", f"Case {reference} is at version {case.case_version}, not {expected}.", "expected_case_version")
            standing = _compute_standing(cfg, case)
            if standing in ("WITHDRAWN", "PAID"):
                _fail("INVALID_STATE", f"Case {reference} is {standing} and cannot receive a rule pin.", "case_reference")
            rule_ref = _require_nonblank(rule_reference, "rule_reference")
            start_day = _date_arg(effective_from, "effective_from")
            end_day = _date_arg(effective_to, "effective_to") if effective_to is not None else None
            if end_day is not None and end_day < start_day:
                _fail("VALIDATION_ERROR", "effective_to must not be earlier than effective_from.", "effective_to")
            request_day = date.fromisoformat(_facts_of(cfg, case).request_date)
            if request_day < start_day or (end_day is not None and request_day > end_day):
                _fail("VALIDATION_ERROR", "The case request_date is outside the supplied rule effective window.", "effective_from")
            raw_lines = _require_list(requirement_lines, "requirement_lines")
            if not raw_lines:
                _fail("VALIDATION_ERROR", "requirement_lines must contain at least one line.", "requirement_lines")
            stored_lines: List[RuleLine] = []
            seen_line_ids = set()
            for index, raw in enumerate(raw_lines):
                line = _require_dict(raw, f"requirement_lines[{index}]")
                line_id = _require_nonblank(line.get("line_id"), f"requirement_lines[{index}].line_id")
                if line_id in seen_line_ids:
                    _fail("VALIDATION_ERROR", f"requirement line_id {line_id} is repeated.", f"requirement_lines[{index}].line_id")
                seen_line_ids.add(line_id)
                text = _require_nonblank(line.get("text"), f"requirement_lines[{index}].text")
                stored_lines.append(RuleLine(line_id=line_id, text=text))
            resolved = _ts_arg(resolved_at, "resolved_at")
            recorded = _ts_arg(case.recorded_at, "recorded_at")
            if recorded is not None and resolved < recorded:
                _fail("VALIDATION_ERROR", "resolved_at must not be earlier than the case recorded_at.", "resolved_at")
            if resolved > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "resolved_at must not be later than current_time.", "resolved_at")
            active_pins = [
                p for p in cfg.rule_pins.values()
                if p.case_reference == reference and p.status == "ACTIVE"
            ]
            target = None
            if supersedes_pin_id is not None:
                target_key = _require_nonblank(supersedes_pin_id, "supersedes_pin_id")
                target = cfg.rule_pins.get(target_key)
                if target is None or target.case_reference != reference:
                    _fail("NOT_FOUND", f"Pin {target_key} does not belong to case {reference}.", "supersedes_pin_id")
                if target.status != "ACTIVE":
                    _fail("INVALID_STATE", f"Pin {target_key} is not ACTIVE and cannot be superseded again.", "supersedes_pin_id")
                reason_text = _require_nonblank(supersede_reason, "supersede_reason")
            elif active_pins:
                _fail(
                    "CONFLICT",
                    "An ACTIVE rule pin already exists; supply supersedes_pin_id and supersede_reason to replace it.",
                    "supersedes_pin_id",
                )
            if active_pins and target is not None and target.pin_id not in {p.pin_id for p in active_pins}:
                _fail("CONFLICT", "supersedes_pin_id must name the ACTIVE pin being replaced.", "supersedes_pin_id")
            pin_id, new_seq = _next_id(cfg.rule_pins.keys(), cfg.pin_seq, "PIN-")
            facts = _facts_of(cfg, case)
            pin = RulePin(
                pin_id=pin_id, case_reference=reference, case_version=case.case_version,
                rule_reference=rule_ref, effective_from=effective_from, effective_to=effective_to,
                requirement_lines=stored_lines,
                applies_to=PinScope(
                    request_date=facts.request_date, fund_code=facts.fund_code,
                    action_code=facts.action_code,
                ),
                resolved_at=resolved_at, pinned_at=_now_local_str(cfg), source="ClubBylaws",
                status="ACTIVE", supersedes_pin_id=target.pin_id if target is not None else None,
                superseded_reason=None, needs_recheck=False,
            )
            if target is not None:
                target.status = "SUPERSEDED"
                target.superseded_reason = reason_text
            cfg.rule_pins[pin_id] = pin
            cfg.pin_seq = new_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "pin": _render_pin(cfg, pin),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def record_rule_check(
        self,
        case_reference: str,
        pin_id: str,
        lines: List[Dict[str, Union[str, List[str]]]],
    ) -> dict:
        """Append the treasurer's advisory comparison of evidence against pinned rule lines.

        Args:
            case_reference: Business key of the case being compared.
            pin_id: Pin whose requirement lines are compared; it must belong to the case.
            lines: Non-empty array of {line_id, outcome, note?, evidence_refs?} objects.
                line_id must exist on the pin; outcome is MET, NOT_MET or UNDETERMINED.

        Returns:
            The appended advisory rule check and the unchanged case standing. This note
            never grants policy approval, changes a pin or moves ledger state.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            pin_key = _require_nonblank(pin_id, "pin_id")
            pin = cfg.rule_pins.get(pin_key)
            if pin is None or pin.case_reference != reference:
                _fail("NOT_FOUND", f"Pin {pin_key} does not belong to case {reference}.", "pin_id")
            raw_lines = _require_list(lines, "lines")
            if not raw_lines:
                _fail("VALIDATION_ERROR", "lines must contain at least one compared rule line.", "lines")
            allowed_lines = {line.line_id for line in pin.requirement_lines}
            stored: List[RuleCheckLine] = []
            seen = set()
            for index, raw in enumerate(raw_lines):
                row = _require_dict(raw, f"lines[{index}]")
                line_id = _require_nonblank(row.get("line_id"), f"lines[{index}].line_id")
                if line_id not in allowed_lines:
                    _fail("VALIDATION_ERROR", f"line_id {line_id} is not on pin {pin_key}.", f"lines[{index}].line_id")
                if line_id in seen:
                    _fail("VALIDATION_ERROR", f"line_id {line_id} is compared more than once.", f"lines[{index}].line_id")
                seen.add(line_id)
                outcome = _require_nonblank(row.get("outcome"), f"lines[{index}].outcome")
                if outcome not in ("MET", "NOT_MET", "UNDETERMINED"):
                    _fail("VALIDATION_ERROR", "outcome must be MET, NOT_MET or UNDETERMINED.", f"lines[{index}].outcome")
                note = row.get("note")
                if note is not None and not isinstance(note, str):
                    _fail("VALIDATION_ERROR", "note must be a string when supplied.", f"lines[{index}].note")
                refs_raw = row.get("evidence_refs")
                refs: List[str] = []
                if refs_raw is not None:
                    if not isinstance(refs_raw, list):
                        _fail("VALIDATION_ERROR", "evidence_refs must be an array of strings.", f"lines[{index}].evidence_refs")
                    for ref_index, ref_value in enumerate(refs_raw):
                        refs.append(_require_nonblank(ref_value, f"lines[{index}].evidence_refs[{ref_index}]"))
                stored.append(RuleCheckLine(line_id=line_id, outcome=outcome, note=note, evidence_refs=refs))
            check_id, new_seq = _next_id(cfg.rule_checks.keys(), cfg.check_seq, "CHK-")
            check = RuleCheckNote(
                check_id=check_id, case_reference=reference, pin_id=pin_key,
                case_version=case.case_version, recorded_at=_now_local_str(cfg), lines=stored,
            )
            cfg.rule_checks[check_id] = check
            cfg.check_seq = new_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "rule_check": _render_rule_check(check),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def present_to_ledger(
        self,
        case_reference: str,
        expected_case_version: int,
        note: Optional[str] = None,
    ) -> dict:
        """Hand one ready case version to FundLedger with an auditable verification packet.

        Args:
            case_reference: Business key of the case being handed off.
            expected_case_version: Version the caller last read; refused if stale.
            note: Optional note retained with the handoff.

        Returns:
            The presentation identifier, fingerprint and exact packet the bookkeeper must
            verify, plus the resulting PRESENTED case standing. A refusal lists every
            unmet handoff reason, emits no packet and changes nothing.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            expected = _require_int(expected_case_version, "expected_case_version")
            if expected != case.case_version:
                _fail("STALE_VERSION", f"Case {reference} is at version {case.case_version}, not {expected}.", "expected_case_version")
            standing = _compute_standing(cfg, case)
            if standing in ("WITHDRAWN", "PAID"):
                _fail("INVALID_STATE", f"Case {reference} is {standing} and cannot be presented.", "case_reference")
            if note is not None and not isinstance(note, str):
                _fail("VALIDATION_ERROR", "note must be a string when supplied.", "note")
            ready, reasons = _handoff_check(cfg, case)
            if not ready:
                _fail(
                    "NOT_READY",
                    "The case is not ready for ledger handoff: " + ", ".join(reasons) + ".",
                    None, unmet_reasons=reasons,
                )
            pin = _applicable_pin(cfg, case)
            if pin is None:
                _fail("NOT_READY", "NO_ACTIVE_RULE_PIN", "rule_reference", unmet_reasons=["NO_ACTIVE_RULE_PIN"])
            facts = _facts_of(cfg, case)
            active = _active_approvals(cfg, reference)
            coverage = _coverage(cfg, case)
            fingerprint = _fingerprint(cfg, case)
            packet = PresentationPacket(
                case_reference=reference, case_version=case.case_version,
                fingerprint=fingerprint, rule_reference=pin.rule_reference, pin_id=pin.pin_id,
                payee_name=facts.payee.name, amount_total=facts.amount_total, currency="USD",
                fund_code=facts.fund_code, action_code=facts.action_code,
                request_date=facts.request_date,
                invoice_document_number=facts.invoice.document_number,
                invoice_document_date=facts.invoice.document_date,
                approvals=[
                    PacketApproval(
                        approval_id=a.approval_id, role_code=a.role_code,
                        approver_name=a.approver_name, approved_amount=a.approved_amount,
                        decided_at=a.decided_at,
                    ) for a in active
                ],
                approval_coverage=coverage,
            )
            presentation_id, new_seq = _next_id(cfg.presentations.keys(), cfg.presentation_seq, "PRS-")
            presentation = PresentationRecord(
                presentation_id=presentation_id, case_reference=reference,
                case_version=case.case_version, fingerprint=fingerprint, packet=packet,
                presented_at=_now_local_str(cfg), note=note, stale=False,
                verification_outcome=None,
            )
            cfg.presentations[presentation_id] = presentation
            cfg.presentation_seq = new_seq
            _refresh_case(cfg, case)
            data = _render_presentation(cfg, presentation)
            return {
                "success": True,
                "presentation_id": presentation.presentation_id,
                "case_reference": presentation.case_reference,
                "case_version": presentation.case_version,
                "fingerprint": presentation.fingerprint,
                "presented_at": presentation.presented_at,
                "stale": data["stale"],
                "verification_outcome": presentation.verification_outcome,
                "packet": packet.model_dump(mode="json"),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def record_verification(
        self,
        case_reference: str,
        outcome: Literal["ACCEPTED", "REFUSED"],
        observed_at: str,
        echoed_fingerprint: Optional[str] = None,
        unlock_reference: Optional[str] = None,
        expires_at: Optional[str] = None,
        reason_codes: Optional[List[str]] = None,
        reason_text: Optional[str] = None,
    ) -> dict:
        """Record FundLedger's verification answer for the awaiting presented case.

        Args:
            case_reference: Business key of the presented case.
            outcome: ACCEPTED for an unlock, or REFUSED for a verification refusal.
            observed_at: ISO 8601 report time with offset; at or after the presentation
                and not after current_time.
            echoed_fingerprint: Fingerprint from the packet; required for ACCEPTED and
                must equal the current facts fingerprint.
            unlock_reference: FundLedger unlock reference; required for ACCEPTED.
            expires_at: End of the reported unlock window, ISO 8601; required and later
                than observed_at for ACCEPTED.
            reason_codes: Non-empty FundLedger refusal reason codes; required for REFUSED.
            reason_text: Optional refusal explanation.

        Returns:
            The appended acceptance or refusal observation and the recomputed case standing.
            A refusal is a completed outcome, not a tool failure, and stores nothing on error.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            if case.withdrawn_at is not None:
                _fail("INVALID_STATE", f"Case {reference} is WITHDRAWN and cannot be verified.", "case_reference")
            if outcome not in ("ACCEPTED", "REFUSED"):
                _fail("VALIDATION_ERROR", "outcome must be ACCEPTED or REFUSED.", "outcome")
            observed = _ts_arg(observed_at, "observed_at")
            if observed > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "observed_at must not be later than current_time.", "observed_at")
            presentation = _pending_presentation(cfg, case)
            if presentation is None:
                _fail("CONFLICT", "No presentation of the current case facts is awaiting verification.", "case_reference")
            presented = _ts_arg(presentation.presented_at, "presented_at")
            if presented is not None and observed < presented:
                _fail("VALIDATION_ERROR", "observed_at must not be earlier than the presentation time.", "observed_at")
            fingerprint = _fingerprint(cfg, case)
            unlock_info = None
            refusal_info = None
            if outcome == "ACCEPTED":
                echoed = _require_nonblank(echoed_fingerprint, "echoed_fingerprint")
                if echoed != fingerprint:
                    _fail(
                        "CONFLICT",
                        f"The echoed fingerprint {echoed} does not match the current case facts {fingerprint}; nothing was recorded.",
                        "echoed_fingerprint",
                    )
                unlock_ref = _require_nonblank(unlock_reference, "unlock_reference")
                expiry = _ts_arg(expires_at, "expires_at")
                if expiry <= observed:
                    _fail("VALIDATION_ERROR", "expires_at must be later than observed_at.", "expires_at")
                if _unclosed_accepted(cfg, reference):
                    _fail("CONFLICT", "An accepted unlock on this case is still unclosed; close it before recording another.", "unlock_reference")
                unlock_info = UnlockInfo(
                    unlock_reference=unlock_ref, verified_at=observed_at, expires_at=expires_at,
                )
                kind = "VERIFICATION_ACCEPTED"
            else:
                raw_codes = _require_list(reason_codes, "reason_codes")
                if not raw_codes:
                    _fail("VALIDATION_ERROR", "reason_codes must contain at least one refusal code.", "reason_codes")
                codes: List[str] = []
                for index, code in enumerate(raw_codes):
                    codes.append(_require_nonblank(code, f"reason_codes[{index}]"))
                if reason_text is not None and not isinstance(reason_text, str):
                    _fail("VALIDATION_ERROR", "reason_text must be a string when supplied.", "reason_text")
                refusal_info = RefusalInfo(reason_codes=codes, reason_text=reason_text)
                kind = "VERIFICATION_REFUSED"
            observation_id, new_seq = _next_id(cfg.ledger_observations.keys(), cfg.observation_seq, "OBS-")
            observation = LedgerObservation(
                observation_id=observation_id, case_reference=reference,
                case_version=case.case_version, presentation_id=presentation.presentation_id,
                fingerprint=fingerprint, kind=kind, source="FundLedger",
                observed_at=observed_at, unlock=unlock_info, refusal=refusal_info,
                closure=None, execution=None, effective_status=None, stale=False,
            )
            presentation.verification_outcome = "ACCEPTED" if outcome == "ACCEPTED" else "REFUSED"
            cfg.ledger_observations[observation_id] = observation
            cfg.observation_seq = new_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "observation": _render_observation(cfg, observation),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def record_execution(
        self,
        case_reference: str,
        ledger_entry_reference: str,
        posted_amount: str,
        currency: str,
        fund_code: FundCode,
        executed_at: str,
        available_balance_after: Optional[str] = None,
    ) -> dict:
        """Record FundLedger's posted vendor-payment entry against an open unlock.

        Args:
            case_reference: Business key of the executed case.
            ledger_entry_reference: FundLedger entry reference; unique across the desk.
            posted_amount: Posted USD amount with 2 decimals; must equal the case total.
            currency: Posted currency; must be USD.
            fund_code: Fund the entry was posted against; must equal the case fund code.
            executed_at: ISO 8601 posting time with offset, inside the half-open unlock
                window and not after current_time.
            available_balance_after: Optional FundLedger-reported available balance after
                posting, stored as a claim and never computed here.

        Returns:
            The EXECUTION_POSTED observation and the terminal PAID case with its ledger
            entry reference. Refusals leave the case and observations unchanged.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            if case.withdrawn_at is not None:
                _fail("INVALID_STATE", f"Case {reference} is WITHDRAWN and cannot execute.", "case_reference")
            entry_ref = _require_nonblank(ledger_entry_reference, "ledger_entry_reference")
            for existing in cfg.ledger_observations.values():
                if existing.execution is not None and existing.execution.ledger_entry_reference == entry_ref:
                    _fail("CONFLICT", f"Ledger entry reference {entry_ref} is already recorded.", "ledger_entry_reference")
            _money_arg(posted_amount, "posted_amount")
            facts = _facts_of(cfg, case)
            if posted_amount != facts.amount_total:
                _fail("VALIDATION_ERROR", f"posted_amount {posted_amount} does not equal the current case total {facts.amount_total}.", "posted_amount")
            if currency != "USD":
                _fail("VALIDATION_ERROR", "currency must be USD.", "currency")
            if fund_code not in FUND_CODES:
                _fail("VALIDATION_ERROR", f"Unknown fund code {fund_code!r}.", "fund_code")
            if fund_code != facts.fund_code:
                _fail("VALIDATION_ERROR", f"fund_code must equal the case fund code {facts.fund_code}.", "fund_code")
            executed = _ts_arg(executed_at, "executed_at")
            if executed > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "executed_at must not be later than current_time.", "executed_at")
            if available_balance_after is not None:
                _money_arg(available_balance_after, "available_balance_after", allow_zero=True)
            fingerprint = _fingerprint(cfg, case)
            candidates = _unclosed_accepted(cfg, reference, fingerprint)
            if not candidates:
                _fail("CONFLICT", "No accepted unlock on the current case facts is open for execution.", "case_reference")
            accepted = candidates[-1]
            if accepted.unlock is None:
                _fail("CONFLICT", "The accepted observation has no unlock details.", "case_reference")
            verified = _ts_arg(accepted.unlock.verified_at, "verified_at")
            expiry = _ts_arg(accepted.unlock.expires_at, "expires_at")
            if verified is not None and executed < verified:
                _fail("VALIDATION_ERROR", "executed_at must not be earlier than the unlock verified_at.", "executed_at")
            if expiry is not None and executed >= expiry:
                _fail("VALIDATION_ERROR", "executed_at must be before the unlock expires_at.", "executed_at")
            if expiry is not None and _current_dt(cfg) >= expiry:
                _fail("CONFLICT", "The unlock has expired; record its closure and present the case again.", "case_reference")
            presentation = cfg.presentations.get(accepted.presentation_id)
            if presentation is None:
                _fail("CONFLICT", "The accepted unlock does not reference a known presentation.", "case_reference")
            presented = _ts_arg(presentation.presented_at, "presented_at")
            if presented is not None and executed < presented:
                _fail("VALIDATION_ERROR", "executed_at must not be earlier than the presentation time.", "executed_at")
            execution = ExecutionInfo(
                ledger_entry_reference=entry_ref, posted_amount=posted_amount,
                currency="USD", fund_code=fund_code, executed_at=executed_at,
                available_balance_after=available_balance_after,
            )
            observation_id, new_seq = _next_id(cfg.ledger_observations.keys(), cfg.observation_seq, "OBS-")
            observation = LedgerObservation(
                observation_id=observation_id, case_reference=reference,
                case_version=case.case_version, presentation_id=accepted.presentation_id,
                fingerprint=fingerprint, kind="EXECUTION_POSTED", source="FundLedger",
                observed_at=_now_local_str(cfg), unlock=accepted.unlock,
                refusal=None, closure=None, execution=execution,
                effective_status="EXECUTED", stale=False,
            )
            cfg.ledger_observations[observation_id] = observation
            cfg.observation_seq = new_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "observation": _render_observation(cfg, observation),
                "case": _render_case(cfg, case),
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def record_unlock_closure(
        self,
        case_reference: str,
        unlock_reference: str,
        closure: Literal["EXPIRED", "REVOKED"],
        closed_at: str,
        reason: str,
    ) -> dict:
        """Record FundLedger's expiry or revocation of an accepted one-action unlock.

        Args:
            case_reference: Business key of the case owning the unlock.
            unlock_reference: Unlock reference recorded with the accepted verification.
            closure: EXPIRED when the validity window lapsed, or REVOKED when FundLedger
                cancelled it after a withdrawn approval or case.
            closed_at: ISO 8601 close time with offset, at or after the unlock verified_at
                and not after current_time.
            reason: Why the unlock closed; retained and readable.

        Returns:
            The UNLOCK_CLOSED observation, the refreshed case standing and the flag that
            fresh presentation and verification are required before execution.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            unlock_ref = _require_nonblank(unlock_reference, "unlock_reference")
            if closure not in ("EXPIRED", "REVOKED"):
                _fail("VALIDATION_ERROR", "closure must be EXPIRED or REVOKED.", "closure")
            closed = _ts_arg(closed_at, "closed_at")
            if closed > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "closed_at must not be later than current_time.", "closed_at")
            reason_text = _require_nonblank(reason, "reason")
            accepted = None
            for observation in _accepted_observations(cfg, reference):
                if observation.unlock and observation.unlock.unlock_reference == unlock_ref:
                    accepted = observation
                    break
            if accepted is None:
                _fail("NOT_FOUND", f"No accepted unlock {unlock_ref} belongs to case {reference}.", "unlock_reference")
            closed_refs, executed_refs = _unlock_sets(cfg)
            if unlock_ref in closed_refs:
                _fail("INVALID_STATE", f"Unlock {unlock_ref} is already closed.", "unlock_reference")
            if unlock_ref in executed_refs:
                _fail("INVALID_STATE", f"Unlock {unlock_ref} has already been executed.", "unlock_reference")
            verified = _ts_arg(accepted.unlock.verified_at, "verified_at")
            expiry = _ts_arg(accepted.unlock.expires_at, "expires_at")
            if verified is not None and closed < verified:
                _fail("VALIDATION_ERROR", "closed_at must not be earlier than the unlock verified_at.", "closed_at")
            if closure == "EXPIRED":
                if expiry is not None and _current_dt(cfg) < expiry:
                    _fail("VALIDATION_ERROR", "The unlock window has not yet expired; do not close it as EXPIRED early.", "closure")
                if expiry is not None and closed < expiry:
                    _fail("VALIDATION_ERROR", "closed_at for an EXPIRED unlock must be at or after expires_at.", "closed_at")
            closure_info = ClosureInfo(closure=closure, closed_at=closed_at, reason=reason_text)
            observation_id, new_seq = _next_id(cfg.ledger_observations.keys(), cfg.observation_seq, "OBS-")
            observation = LedgerObservation(
                observation_id=observation_id, case_reference=reference,
                case_version=accepted.case_version, presentation_id=accepted.presentation_id,
                fingerprint=accepted.fingerprint, kind="UNLOCK_CLOSED", source="FundLedger",
                observed_at=_now_local_str(cfg), unlock=accepted.unlock,
                refusal=None, closure=closure_info, execution=None,
                effective_status="CLOSED", stale=False,
            )
            cfg.ledger_observations[observation_id] = observation
            cfg.observation_seq = new_seq
            _refresh_case(cfg, case)
            return {
                "success": True,
                "observation": _render_observation(cfg, observation),
                "case": {
                    "case_reference": case.case_reference,
                    "case_version": case.case_version,
                    "standing": _compute_standing(cfg, case),
                    "readiness": _readiness(cfg, case).model_dump(mode="json"),
                },
                "requires_reverification": True,
            }
        except _ToolError as exc:
            return exc.payload()

    @tool
    def withdraw_request(
        self,
        case_reference: str,
        expected_case_version: int,
        withdrawn_at: str,
        reason: str,
    ) -> dict:
        """Withdraw a case before execution, freezing all later approvals, pins and handoffs.

        Args:
            case_reference: Business key of the case being withdrawn.
            expected_case_version: Version the caller last read; refused if stale.
            withdrawn_at: ISO 8601 withdrawal timestamp with offset, at or after the case
                recorded_at and not after current_time.
            reason: Why the case is withdrawn; retained and readable.

        Returns:
            The terminal WITHDRAWN case with its retained approval count and any open
            FundLedger unlock reference that FundLedger must revoke. A posted case is frozen.
        """
        try:
            cfg = self.config
            reference = _require_nonblank(case_reference, "case_reference")
            case = cfg.cases.get(reference)
            if case is None:
                _fail("NOT_FOUND", f"No treasury case {reference} exists.", "case_reference")
            expected = _require_int(expected_case_version, "expected_case_version")
            if expected != case.case_version:
                _fail("STALE_VERSION", f"Case {reference} is at version {case.case_version}, not {expected}.", "expected_case_version")
            if case.withdrawn_at is not None:
                _fail("INVALID_STATE", f"Case {reference} is already WITHDRAWN.", "case_reference")
            if _has_execution(cfg, reference):
                _fail("INVALID_STATE", "A posted execution freezes the case; use a FundLedger reversal and a new case instead.", "case_reference")
            withdrawn = _ts_arg(withdrawn_at, "withdrawn_at")
            recorded = _ts_arg(case.recorded_at, "recorded_at")
            if recorded is not None and withdrawn < recorded:
                _fail("VALIDATION_ERROR", "withdrawn_at must not be earlier than the case recorded_at.", "withdrawn_at")
            if withdrawn > _current_dt(cfg):
                _fail("VALIDATION_ERROR", "withdrawn_at must not be later than current_time.", "withdrawn_at")
            reason_text = _require_nonblank(reason, "reason")
            unclosed = _unclosed_accepted(cfg, reference)
            open_reference = unclosed[-1].unlock.unlock_reference if unclosed and unclosed[-1].unlock else None
            case.withdrawn_at = withdrawn_at
            case.withdrawal_reason = reason_text
            _refresh_case(cfg, case)
            data = _render_case(cfg, case)
            data["open_unlock_reference"] = open_reference
            data["approvals_still_readable"] = len([
                a for a in cfg.approvals.values() if a.case_reference == reference
            ])
            return {"success": True, "case": data}
        except _ToolError as exc:
            return exc.payload()

    # TOOLS_INSERT


def advance(state: dict, new_time: str) -> dict:
    model = MainModel(**state)
    parsed = _parse_ts(new_time)
    if parsed is None:
        raise ValueError("new_time must be an ISO 8601 timestamp with an offset.")
    model.current_time = new_time
    for case in model.cases.values():
        _refresh_case(model, case)
    return model.model_dump(mode="json")


TOOL_CLASS = TreasuryDesk
