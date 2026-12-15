"""FundLedger - the Cohasset Rowing Club bookkeeper's fund ledger and action-control console."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
UTC = timezone.utc

UNLOCK_TTL_MINUTES = 30
REFERENCE_YEAR = "2026"
BOOKKEEPER = "CLUB_BOOKKEEPER"
AUTO_REVOKER = "FUND_LEDGER_AUTOMATIC"

FUND_CODES = ["GENERAL", "REGATTA", "EQUIPMENT"]
ACTION_CODES = ["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"]
SUPPORTED_ACTION_CODES = ["VENDOR_PAYMENT"]
ROLE_CODES = ["COMMODORE", "TREASURER", "VICE_COMMODORE", "SECRETARY"]
RESTRICTED_ONLY_CLASS = "WITH_DONOR_RESTRICTIONS"

REFUSAL_ORDER = [
    "RULE_VERSION_UNKNOWN",
    "RULE_VERSION_NOT_EFFECTIVE",
    "RULE_VERSION_RESCINDED",
    "RULE_DOES_NOT_COVER_ACTION",
    "ACTION_NOT_SUPPORTED",
    "AMOUNT_INVALID",
    "CURRENCY_UNSUPPORTED",
    "PAYEE_MISSING",
    "PAYEE_MISMATCH",
    "INVOICE_AMOUNT_MISMATCH",
    "INVOICE_NOT_ITEMIZED",
    "CATEGORY_NOT_ALLOWED",
    "APPROVAL_COUNT_INSUFFICIENT",
    "APPROVAL_ROLES_MISSING",
    "APPROVAL_NOT_DISTINCT",
    "APPROVAL_AMOUNT_SHORT",
    "PAYMENT_WINDOW_EXCEEDED",
    "FUND_NOT_FOUND",
]

REVOCATION_REASONS = [
    "APPROVAL_WITHDRAWN",
    "CASE_WITHDRAWN",
    "AMOUNT_CHANGED",
    "PAYEE_CHANGED",
    "REPORTED_IN_ERROR",
    "SUPERSEDED_BY_NEW_VERIFICATION",
]

REVERSAL_REASONS = [
    "DUPLICATE_POSTING",
    "WRONG_FUND",
    "WRONG_AMOUNT",
    "WRONG_PAYEE",
    "ACTION_REVERSED",
]

FundCode = Literal["GENERAL", "REGATTA", "EQUIPMENT"]
ActionCode = Literal["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER"]
RoleCode = Literal["COMMODORE", "TREASURER", "VICE_COMMODORE", "SECRETARY"]
RefusalReason = Literal[
    "RULE_VERSION_UNKNOWN",
    "RULE_VERSION_NOT_EFFECTIVE",
    "RULE_VERSION_RESCINDED",
    "RULE_DOES_NOT_COVER_ACTION",
    "ACTION_NOT_SUPPORTED",
    "AMOUNT_INVALID",
    "CURRENCY_UNSUPPORTED",
    "PAYEE_MISSING",
    "PAYEE_MISMATCH",
    "INVOICE_AMOUNT_MISMATCH",
    "INVOICE_NOT_ITEMIZED",
    "CATEGORY_NOT_ALLOWED",
    "APPROVAL_COUNT_INSUFFICIENT",
    "APPROVAL_ROLES_MISSING",
    "APPROVAL_NOT_DISTINCT",
    "APPROVAL_AMOUNT_SHORT",
    "PAYMENT_WINDOW_EXCEEDED",
    "FUND_NOT_FOUND",
]
RevocationReason = Literal[
    "APPROVAL_WITHDRAWN",
    "CASE_WITHDRAWN",
    "AMOUNT_CHANGED",
    "PAYEE_CHANGED",
    "REPORTED_IN_ERROR",
    "SUPERSEDED_BY_NEW_VERIFICATION",
]
ReversalReason = Literal[
    "DUPLICATE_POSTING",
    "WRONG_FUND",
    "WRONG_AMOUNT",
    "WRONG_PAYEE",
    "ACTION_REVERSED",
]

DateParam = Annotated[str, Field(json_schema_extra={"format": "date"})]

NestedValue = Union[str, int, float, bool, None]
InvoiceLineInput = Dict[str, NestedValue]
InvoiceInput = Dict[str, Union[str, int, float, bool, None, List[InvoiceLineInput]]]
ApprovalInput = Dict[str, NestedValue]


class Refusal(Exception):
    """Controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant; a naive value is read as America/New_York local time."""
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=LOCAL_TZ)
    return moment.astimezone(UTC)


def _to_local_iso(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).isoformat(timespec="seconds")


def _is_iso_date(value) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _parse_local_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an ISO date string YYYY-MM-DD.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an ISO date string YYYY-MM-DD.", field)
    if parsed.isoformat() != value:
        raise Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a zero-padded ISO date YYYY-MM-DD; received {value!r}.",
            field,
        )
    return parsed


def _window_covers(effective_from: str, effective_to: Optional[str], as_of: date) -> bool:
    try:
        start = date.fromisoformat(effective_from)
    except ValueError:
        return False
    if as_of < start:
        return False
    if effective_to is not None:
        try:
            end = date.fromisoformat(effective_to)
        except ValueError:
            return False
        if as_of > end:
            return False
    return True


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_finite_number(value) -> bool:
    if not _is_number(value):
        return False
    if isinstance(value, float):
        return value == value and value not in (float("inf"), float("-inf"))
    return True


def _cents_from_number(value) -> Optional[int]:
    """Return integer USD cents for a JSON number with at most 2 decimals, else None."""
    if not _is_number(value):
        return None
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    exponent = amount.as_tuple().exponent
    if not isinstance(exponent, int) or -exponent > 2:
        return None
    return int(amount.scaleb(2))


def _cents_from_money(value: float) -> int:
    return int(Decimal(str(value)).scaleb(2))


def _money(cents: int) -> float:
    return round(cents / 100, 2)


def _norm_space(value: str) -> str:
    return " ".join(value.split())


def _norm_person(value: str) -> str:
    return _norm_space(value).casefold()


def _ref_seq(reference: str) -> int:
    tail = reference.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


class FundAccount(BaseModel):
    fund_code: FundCode
    name: str
    restriction_class: Literal[
        "WITH_DONOR_RESTRICTIONS", "WITHOUT_DONOR_RESTRICTIONS", "BOARD_DESIGNATED"
    ]
    posted_balance_usd: float = Field(ge=0, description="USD posted balance at 2 decimal places.")
    available_usd: float = Field(ge=0, description="USD spendable balance at 2 decimal places.")
    currency: Literal["USD"] = "USD"


class RequirementLine(BaseModel):
    line_type: str
    scope_fund_code: Optional[FundCode] = None
    restricted_only: bool = False
    scope_action_codes: List[ActionCode] = Field(default_factory=list)
    threshold_usd: Optional[float] = None
    comparison: Optional[Literal["GREATER_THAN", "GREATER_OR_EQUAL"]] = None
    min_approvals: int = Field(default=0, ge=0)
    required_roles: List[RoleCode] = Field(default_factory=list)
    distinct_persons: bool = False
    requires_itemized_invoice: bool = False
    allowed_categories: List[str] = Field(default_factory=list)
    max_days: Optional[int] = Field(default=None, ge=0)
    basis: Optional[Literal["ACTIVITY_DATE"]] = None
    text: str


class RuleReference(BaseModel):
    version_label: str
    status: Literal["ADOPTED", "RETIRED", "RESCINDED"]
    effective_from: str
    effective_to: Optional[str] = None
    requirement_lines: List[RequirementLine] = Field(default_factory=list)


class InvoiceLine(BaseModel):
    expense_category: str
    amount_usd: float  # presented evidence retained verbatim; itemisation is judged by the tool


class InvoiceEvidence(BaseModel):
    invoice_number: str
    amount_usd: float  # presented evidence retained verbatim; equality is judged by the tool
    payee: str
    lines: List[InvoiceLine] = Field(default_factory=list)


class ApprovalClaim(BaseModel):
    person_name: str
    role_code: RoleCode
    approved_at: str
    approved_amount_usd: float = Field(ge=0)


class CaseVerification(BaseModel):
    verification_reference: str
    case_reference: str
    request_date: str
    activity_date: str
    fund_code: str  # presented business code, retained verbatim even when unknown
    action_code: str  # presented business code, retained verbatim even when unsupported
    currency: str = "USD"
    amount_usd: float
    payee: str
    invoice: InvoiceEvidence
    expense_categories: List[str] = Field(default_factory=list)
    approvals: List[ApprovalClaim] = Field(default_factory=list)
    cited_rule_version_label: str
    result: Literal["VERIFIED", "REFUSED"]
    refusal_reasons: List[RefusalReason] = Field(default_factory=list)
    checked_at: str
    unlock_reference: Optional[str] = None


class ActionUnlock(BaseModel):
    unlock_reference: str
    case_reference: str
    verification_reference: str
    action_code: str
    fund_code: FundCode
    amount_usd: float = Field(gt=0)
    payee: str
    issued_at: str
    expires_at: str
    state: Literal["ACTIVE", "EXECUTED", "EXPIRED", "REVOKED"] = "ACTIVE"
    executed_at: Optional[str] = None
    ledger_entry_reference: Optional[str] = None
    revoked_at: Optional[str] = None
    revocation_reason_code: Optional[RevocationReason] = None
    revoked_reported_by: Optional[str] = None
    superseded_by_unlock_reference: Optional[str] = None


class CategoryAllocation(BaseModel):
    expense_category: str
    amount_usd: float = Field(gt=0)


class LedgerEntry(BaseModel):
    entry_reference: str
    entry_type: Literal["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT", "FUND_TRANSFER", "REVERSAL"]
    case_reference: str
    fund_code: FundCode
    action_code: str
    amount_usd: float = Field(gt=0)
    payee: Optional[str] = None
    counter_fund_code: Optional[FundCode] = None
    category_allocations: List[CategoryAllocation] = Field(default_factory=list)
    invoice_number: Optional[str] = None
    unlock_reference: str
    verification_reference: str
    rule_version_label: str
    posted_at: str
    posted_by: str = BOOKKEEPER
    state: Literal["POSTED", "REVERSED"] = "POSTED"
    reverses_entry_reference: Optional[str] = None
    reversed_by_entry_reference: Optional[str] = None
    reversal_reason_code: Optional[ReversalReason] = None
    attested_by: Optional[str] = None


def _fund_account(code: FundCode, name: str, restriction_class: str, available: float) -> FundAccount:
    return FundAccount(
        fund_code=code,
        name=name,
        restriction_class=restriction_class,
        posted_balance_usd=available,
        available_usd=available,
        currency="USD",
    )


def _opening_fund_accounts() -> Dict[str, FundAccount]:
    rows = [
        _fund_account("GENERAL", "General operating", "WITHOUT_DONOR_RESTRICTIONS", 18420.75),
        _fund_account("REGATTA", "Regatta operations (restricted)", "WITH_DONOR_RESTRICTIONS", 3412.80),
        _fund_account("EQUIPMENT", "Boat and equipment replacement", "BOARD_DESIGNATED", 6730.40),
    ]
    return {row.fund_code: row for row in rows}


def _restricted_line(threshold: float, max_days: int, text: str) -> RequirementLine:
    return RequirementLine(
        line_type="RESTRICTED_FUND_PAYMENT",
        scope_fund_code=None,
        restricted_only=True,
        scope_action_codes=["VENDOR_PAYMENT", "MEMBER_REIMBURSEMENT"],
        threshold_usd=threshold,
        comparison="GREATER_THAN",
        min_approvals=2,
        required_roles=["COMMODORE", "TREASURER"],
        distinct_persons=True,
        requires_itemized_invoice=True,
        allowed_categories=["BUOY_RENTAL", "SAFETY_BOAT_FUEL"],
        max_days=max_days,
        basis="ACTIVITY_DATE",
        text=text,
    )


def _opening_rule_references() -> Dict[str, RuleReference]:
    current = RuleReference(
        version_label="BYLAWS-2026-01",
        status="ADOPTED",
        effective_from="2026-01-01",
        effective_to=None,
        requirement_lines=[
            _restricted_line(
                1000.0,
                30,
                "Restricted-fund payments over USD 1,000 require two officer approvals (Commodore and "
                "Treasurer) and an itemized vendor invoice; the expense must fall in an eligible category and "
                "be paid within 30 days of the activity date.",
            ),
        ],
    )
    retired = RuleReference(
        version_label="BYLAWS-2025-01",
        status="RETIRED",
        effective_from="2025-01-01",
        effective_to="2025-12-31",
        requirement_lines=[
            _restricted_line(
                500.0,
                45,
                "Restricted-fund payments over USD 500 require two officer approvals (Commodore and Treasurer) "
                "and an itemized vendor invoice; the expense must fall in an eligible category and be paid "
                "within 45 days of the activity date.",
            ),
        ],
    )
    rescinded = RuleReference(
        version_label="BYLAWS-2024-02",
        status="RESCINDED",
        effective_from="2024-01-01",
        effective_to="2024-12-31",
        requirement_lines=[
            _restricted_line(
                500.0,
                60,
                "Rescinded edition: restricted-fund payments over USD 500 required two officer approvals "
                "(Commodore and Treasurer) and an itemized vendor invoice within 60 days of the activity date.",
            ),
        ],
    )
    rows = [current, retired, rescinded]
    return {row.version_label: row for row in rows}


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    fund_accounts: Dict[str, FundAccount] = Field(default_factory=_opening_fund_accounts)
    rule_references: Dict[str, RuleReference] = Field(default_factory=_opening_rule_references)
    verifications: Dict[str, CaseVerification] = Field(default_factory=dict)
    unlocks: Dict[str, ActionUnlock] = Field(default_factory=dict)
    ledger_entries: Dict[str, LedgerEntry] = Field(default_factory=dict)
    verification_seq: int = 0
    unlock_seq: int = 0
    entry_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/fund_accounts", "/rule_references"],
    "advance": [],
    "protected": [
        "/fund_accounts/*/fund_code",
        "/verifications",
        "/unlocks",
        "/ledger_entries",
    ],
    "collections": {
        "/fund_accounts": {"key": "fund_code"},
        "/rule_references": {"key": "version_label"},
        "/verifications": {
            "key": "verification_reference",
            "counter": "/verification_seq",
            "counter_prefix": "VER-2026-",
            "counter_offset": 0,
        },
        "/unlocks": {
            "key": "unlock_reference",
            "counter": "/unlock_seq",
            "counter_prefix": "UNL-2026-",
            "counter_offset": 0,
        },
        "/ledger_entries": {
            "key": "entry_reference",
            "counter": "/entry_seq",
            "counter_prefix": "LED-2026-",
            "counter_offset": 0,
        },
    },
}


def _authoring_rows(state: dict, section: str) -> Dict[str, dict]:
    rows = state.get(section) or {}
    return rows if isinstance(rows, dict) else {}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that would break FundLedger's domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'.")
    before = before or {}
    after = after or {}
    accounts = _authoring_rows(after, "fund_accounts")
    for code, account in accounts.items():
        if account.get("fund_code") != code:
            raise ValueError(
                f"fund_accounts[{code}].fund_code is {account.get('fund_code')!r}; the row key must equal the "
                f"fund_code value ({code!r}, one of {', '.join(FUND_CODES)})."
            )
        if account.get("currency") != "USD":
            raise ValueError(
                f"fund_accounts[{code}].currency must be 'USD'; received {account.get('currency')!r}."
            )
        for field in ("posted_balance_usd", "available_usd"):
            cents = _cents_from_number(account.get(field))
            if cents is None or cents < 0:
                raise ValueError(
                    f"fund_accounts[{code}].{field} must be a USD amount with at most 2 decimals and must not "
                    f"be negative; received {account.get(field)!r}."
                )
    rules = _authoring_rows(after, "rule_references")
    for label, rule in rules.items():
        if rule.get("version_label") != label:
            raise ValueError(
                f"rule_references[{label}].version_label is {rule.get('version_label')!r}; the row key must equal "
                f"the version_label value."
            )
        if rule.get("status") not in ("ADOPTED", "RETIRED", "RESCINDED"):
            raise ValueError(
                f"rule_references[{label}].status must be ADOPTED, RETIRED or RESCINDED; received "
                f"{rule.get('status')!r}."
            )
        if not _is_iso_date(rule.get("effective_from")):
            raise ValueError(
                f"rule_references[{label}].effective_from must be a padded YYYY-MM-DD date; received "
                f"{rule.get('effective_from')!r}."
            )
        end = rule.get("effective_to")
        if end is not None and not _is_iso_date(end):
            raise ValueError(
                f"rule_references[{label}].effective_to must be null or a padded YYYY-MM-DD date; received {end!r}."
            )
    verifications = _authoring_rows(after, "verifications")
    unlocks = _authoring_rows(after, "unlocks")
    entries = _authoring_rows(after, "ledger_entries")
    for ref, unlock in unlocks.items():
        if unlock.get("unlock_reference") != ref:
            raise ValueError(f"unlocks[{ref}].unlock_reference must equal the row key {ref!r}.")
        if unlock.get("fund_code") not in accounts:
            raise ValueError(
                f"unlocks[{ref}].fund_code is {unlock.get('fund_code')!r}; it must be one of the seeded fund "
                f"codes ({', '.join(sorted(accounts)) or 'none seeded'})."
            )
        verification_ref = unlock.get("verification_reference")
        if verification_ref not in verifications:
            raise ValueError(
                f"unlocks[{ref}].verification_reference {verification_ref!r} does not match a verification row; "
                f"seed the verified CaseVerification first."
            )
        if unlock.get("state") == "EXECUTED":
            entry_ref = unlock.get("ledger_entry_reference")
            entry = entries.get(entry_ref) if isinstance(entry_ref, str) else None
            if entry is None or entry.get("unlock_reference") != ref:
                raise ValueError(
                    f"unlocks[{ref}] is EXECUTED, so ledger_entry_reference must point to a ledger entry that "
                    f"names the same unlock; received {entry_ref!r}."
                )
    for ref, verification in verifications.items():
        if verification.get("verification_reference") != ref:
            raise ValueError(f"verifications[{ref}].verification_reference must equal the row key {ref!r}.")
        cited_label = verification.get("cited_rule_version_label")
        if not isinstance(cited_label, str) or not cited_label.strip():
            raise ValueError(
                f"verifications[{ref}].cited_rule_version_label must be the non-blank edition label presented on "
                f"the case (an unknown label is recorded verbatim and refused with RULE_VERSION_UNKNOWN); "
                f"received {cited_label!r}."
            )
        unlock_ref = verification.get("unlock_reference")
        if verification.get("result") == "VERIFIED":
            unlock = unlocks.get(unlock_ref) if isinstance(unlock_ref, str) else None
            if unlock is None or unlock.get("verification_reference") != ref:
                raise ValueError(
                    f"verifications[{ref}] is VERIFIED, so its unlock_reference must point to an unlock issued "
                    f"from it; received {unlock_ref!r}."
                )
            if unlock.get("case_reference") != verification.get("case_reference"):
                raise ValueError(
                    f"unlocks[{unlock_ref}].case_reference {unlock.get('case_reference')!r} must equal "
                    f"verifications[{ref}].case_reference {verification.get('case_reference')!r}."
                )
        elif unlock_ref is not None:
            raise ValueError(
                f"verifications[{ref}] is REFUSED, so unlock_reference must be null; received {unlock_ref!r}."
            )
    for ref, entry in entries.items():
        if entry.get("entry_reference") != ref:
            raise ValueError(f"ledger_entries[{ref}].entry_reference must equal the row key {ref!r}.")
        if entry.get("fund_code") not in accounts:
            raise ValueError(
                f"ledger_entries[{ref}].fund_code is {entry.get('fund_code')!r}; it must be one of the seeded fund "
                f"codes ({', '.join(sorted(accounts)) or 'none seeded'})."
            )
        if entry.get("unlock_reference") not in unlocks:
            raise ValueError(
                f"ledger_entries[{ref}].unlock_reference {entry.get('unlock_reference')!r} does not match an unlock "
                f"row."
            )
        allocations = entry.get("category_allocations") or []
        if allocations:
            allocated = sum(_cents_from_number(row.get("amount_usd")) or 0 for row in allocations)
            if allocated != _cents_from_number(entry.get("amount_usd")):
                raise ValueError(
                    f"ledger_entries[{ref}].category_allocations sum to {_money(allocated)} but amount_usd is "
                    f"{entry.get('amount_usd')!r}; allocations must equal the entry amount."
                )
        reverses = entry.get("reverses_entry_reference")
        if reverses is not None and reverses not in entries:
            raise ValueError(
                f"ledger_entries[{ref}].reverses_entry_reference {reverses!r} does not match a posted entry."
            )
    for section in ("verifications", "unlocks", "ledger_entries"):
        before_rows = _authoring_rows(before, section)
        after_rows = _authoring_rows(after, section)
        for key, row in before_rows.items():
            if after_rows.get(key) != row:
                raise ValueError(
                    f"{section}[{key}] is committed ledger history and cannot be changed or removed by {mode}."
                )


def _line_dict(line: RequirementLine) -> dict:
    return {
        "line_type": line.line_type,
        "scope_fund_code": line.scope_fund_code,
        "restricted_only": line.restricted_only,
        "scope_action_codes": list(line.scope_action_codes),
        "threshold_usd": line.threshold_usd,
        "comparison": line.comparison,
        "min_approvals": line.min_approvals,
        "required_roles": list(line.required_roles),
        "distinct_persons": line.distinct_persons,
        "requires_itemized_invoice": line.requires_itemized_invoice,
        "allowed_categories": list(line.allowed_categories),
        "max_days": line.max_days,
        "basis": line.basis,
        "text": line.text,
    }


def _verification_dict(verification: CaseVerification) -> dict:
    return {
        "verification_reference": verification.verification_reference,
        "case_reference": verification.case_reference,
        "request_date": verification.request_date,
        "activity_date": verification.activity_date,
        "fund_code": verification.fund_code,
        "action_code": verification.action_code,
        "currency": verification.currency,
        "amount_usd": verification.amount_usd,
        "payee": verification.payee,
        "invoice": {
            "invoice_number": verification.invoice.invoice_number,
            "amount_usd": verification.invoice.amount_usd,
            "payee": verification.invoice.payee,
            "lines": [
                {"expense_category": line.expense_category, "amount_usd": line.amount_usd}
                for line in verification.invoice.lines
            ],
        },
        "expense_categories": list(verification.expense_categories),
        "approvals": [
            {
                "person_name": claim.person_name,
                "role_code": claim.role_code,
                "approved_at": claim.approved_at,
                "approved_amount_usd": claim.approved_amount_usd,
            }
            for claim in verification.approvals
        ],
        "cited_rule_version_label": verification.cited_rule_version_label,
        "result": verification.result,
        "refusal_reasons": list(verification.refusal_reasons),
        "checked_at": verification.checked_at,
        "unlock_reference": verification.unlock_reference,
    }


def _effective_unlock_state(unlock: ActionUnlock, now_utc: datetime) -> str:
    if unlock.state == "ACTIVE" and now_utc >= _parse_instant(unlock.expires_at):
        return "EXPIRED"
    return unlock.state


def _unlock_dict(unlock: ActionUnlock, now_utc: Optional[datetime] = None) -> dict:
    state = unlock.state if now_utc is None else _effective_unlock_state(unlock, now_utc)
    return {
        "unlock_reference": unlock.unlock_reference,
        "case_reference": unlock.case_reference,
        "verification_reference": unlock.verification_reference,
        "action_code": unlock.action_code,
        "fund_code": unlock.fund_code,
        "amount_usd": unlock.amount_usd,
        "payee": unlock.payee,
        "issued_at": unlock.issued_at,
        "expires_at": unlock.expires_at,
        "state": state,
        "executed_at": unlock.executed_at,
        "ledger_entry_reference": unlock.ledger_entry_reference,
        "revoked_at": unlock.revoked_at,
        "revocation_reason_code": unlock.revocation_reason_code,
        "revoked_reported_by": unlock.revoked_reported_by,
        "superseded_by_unlock_reference": unlock.superseded_by_unlock_reference,
    }


def _entry_dict(entry: LedgerEntry) -> dict:
    return {
        "entry_reference": entry.entry_reference,
        "entry_type": entry.entry_type,
        "case_reference": entry.case_reference,
        "fund_code": entry.fund_code,
        "action_code": entry.action_code,
        "amount_usd": entry.amount_usd,
        "payee": entry.payee,
        "counter_fund_code": entry.counter_fund_code,
        "category_allocations": [
            {"expense_category": row.expense_category, "amount_usd": row.amount_usd}
            for row in entry.category_allocations
        ],
        "invoice_number": entry.invoice_number,
        "unlock_reference": entry.unlock_reference,
        "verification_reference": entry.verification_reference,
        "rule_version_label": entry.rule_version_label,
        "posted_at": entry.posted_at,
        "posted_by": entry.posted_by,
        "state": entry.state,
        "reverses_entry_reference": entry.reverses_entry_reference,
        "reversed_by_entry_reference": entry.reversed_by_entry_reference,
        "reversal_reason_code": entry.reversal_reason_code,
        "attested_by": entry.attested_by,
    }


def _line_scopes(
    line: RequirementLine,
    fund_code: str,
    account: Optional[FundAccount],
    action_code: str,
) -> bool:
    if line.scope_fund_code is not None and line.scope_fund_code != fund_code:
        return False
    if line.restricted_only and (account is None or account.restriction_class != RESTRICTED_ONLY_CLASS):
        return False
    if line.scope_action_codes and action_code not in line.scope_action_codes:
        return False
    return True


def _line_brackets(line: RequirementLine, amount_cents: int) -> bool:
    if line.threshold_usd is None:
        return True
    threshold = _cents_from_number(line.threshold_usd)
    if threshold is None:
        return True
    if line.comparison == "GREATER_THAN":
        return amount_cents > threshold
    return amount_cents >= threshold


def _merge_obligations(lines: List[RequirementLine]) -> Dict[str, object]:
    roles: List[str] = []
    for line in lines:
        for role in line.required_roles:
            if role not in roles:
                roles.append(role)
    ordered_roles = [role for role in ROLE_CODES if role in roles]
    category_sets = [set(line.allowed_categories) for line in lines if line.allowed_categories]
    allowed_categories: Optional[List[str]] = None
    if category_sets:
        common = set(category_sets[0])
        for row in category_sets[1:]:
            common = common & row
        allowed_categories = sorted(common)
    windows = [
        line.max_days
        for line in lines
        if line.basis == "ACTIVITY_DATE" and line.max_days is not None
    ]
    return {
        "min_approvals": max(line.min_approvals for line in lines),
        "required_roles": ordered_roles,
        "distinct_persons": any(line.distinct_persons for line in lines),
        "requires_itemized_invoice": any(line.requires_itemized_invoice for line in lines),
        "allowed_categories": allowed_categories,
        "max_days": min(windows) if windows else None,
    }


DATABASE_SCHEMA = [
    FundAccount,
    RequirementLine,
    RuleReference,
    InvoiceLine,
    InvoiceEvidence,
    ApprovalClaim,
    CaseVerification,
    ActionUnlock,
    CategoryAllocation,
    LedgerEntry,
    MainModel,
]


class FundLedger:
    """Cohasset Rowing Club fund ledger and action-control console."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config or {}))

    # ---- internal helpers -------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_local(self) -> str:
        return _to_local_iso(self._now())

    def _local_today(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _require_fund(self, fund_code) -> FundAccount:
        if not isinstance(fund_code, str) or not fund_code.strip():
            raise Refusal(
                "INVALID_ARGUMENT",
                f"fund_code must be one of the exact uppercase business codes {', '.join(FUND_CODES)}.",
                "fund_code",
            )
        account = self.config.fund_accounts.get(fund_code)
        if account is None:
            raise Refusal(
                "FUND_NOT_FOUND",
                f"Unknown fund_code; known fund codes are {', '.join(FUND_CODES)}.",
                "fund_code",
            )
        return account

    def _next_verification_reference(self) -> str:
        seq = self.config.verification_seq
        while True:
            seq += 1
            reference = f"VER-{REFERENCE_YEAR}-{seq:04d}"
            if reference not in self.config.verifications:
                self.config.verification_seq = seq
                return reference

    def _next_unlock_reference(self) -> str:
        seq = self.config.unlock_seq
        while True:
            seq += 1
            reference = f"UNL-{REFERENCE_YEAR}-{seq:04d}"
            if reference not in self.config.unlocks:
                self.config.unlock_seq = seq
                return reference

    def _next_entry_reference(self) -> str:
        seq = self.config.entry_seq
        while True:
            seq += 1
            reference = f"LED-{REFERENCE_YEAR}-{seq:04d}"
            if reference not in self.config.ledger_entries:
                self.config.entry_seq = seq
                return reference

    @tool
    def get_fund_account(self, fund_code: str) -> dict:
        """Discover one club fund account by its exact uppercase business code and read its current USD balances.

        Args:
            fund_code: Exact uppercase fund code; one of GENERAL, REGATTA, EQUIPMENT.

        Returns:
            The account with fund_code, name, restriction_class, posted_balance_usd, available_usd, currency, the
            as_of America/New_York timestamp and the known fund and action code vocabulary; an error envelope with
            code FUND_NOT_FOUND for an unknown code.
        """
        try:
            account = self._require_fund(fund_code)
            return {
                "fund_code": account.fund_code,
                "name": account.name,
                "restriction_class": account.restriction_class,
                "posted_balance_usd": account.posted_balance_usd,
                "available_usd": account.available_usd,
                "currency": account.currency,
                "as_of": self._now_local(),
                "known_fund_codes": list(FUND_CODES),
                "known_action_codes": list(ACTION_CODES),
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def read_rule_reference(self, version_label: str, as_of_date: DateParam) -> dict:
        """Read one mirrored bylaws edition with its effective window, status and verbatim requirement lines.

        Args:
            version_label: Exact peer-owned edition label cited by the case, e.g. BYLAWS-2026-01.
            as_of_date: Local America/New_York date to test against the edition window, YYYY-MM-DD; normally the
                case request_date.

        Returns:
            version_label, status, effective_from, effective_to (null when open-ended), effective_on_as_of_date,
            as_of_date and requirement_lines[] with line_type, scope_fund_code, restricted_only,
            scope_action_codes, threshold_usd, comparison, min_approvals, required_roles, distinct_persons,
            requires_itemized_invoice, allowed_categories (empty means the line imposes no category limit),
            max_days, basis and verbatim text; an error envelope with code RULE_VERSION_UNKNOWN when the label is
            not mirrored.
        """
        try:
            if not isinstance(version_label, str) or not version_label.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "version_label must be a mirrored edition label, e.g. BYLAWS-2026-01.",
                    "version_label",
                )
            as_of = _parse_local_date(as_of_date, "as_of_date")
            rule = self.config.rule_references.get(version_label)
            if rule is None:
                raise Refusal(
                    "RULE_VERSION_UNKNOWN",
                    "No mirrored rule edition matches the cited version_label; mirrored editions are "
                    + ", ".join(sorted(self.config.rule_references))
                    + ".",
                    "version_label",
                )
            return {
                "version_label": rule.version_label,
                "status": rule.status,
                "effective_from": rule.effective_from,
                "effective_to": rule.effective_to,
                "effective_on_as_of_date": rule.status == "ADOPTED"
                and _window_covers(rule.effective_from, rule.effective_to, as_of),
                "as_of_date": as_of.isoformat(),
                "requirement_lines": [_line_dict(line) for line in rule.requirement_lines],
            }
        except Refusal as exc:
            return exc.envelope()

    def _parse_invoice(self, invoice) -> InvoiceEvidence:
        if not isinstance(invoice, dict):
            raise Refusal(
                "INVALID_ARGUMENT",
                "invoice must be an object with invoice_number, amount_usd, payee and lines[] of "
                "{expense_category, amount_usd}.",
                "invoice",
            )
        invoice_number = invoice.get("invoice_number")
        if not isinstance(invoice_number, str) or not invoice_number.strip():
            raise Refusal("INVALID_ARGUMENT", "invoice.invoice_number must be a non-blank string.", "invoice")
        total = invoice.get("amount_usd")
        if not _is_finite_number(total):
            raise Refusal("INVALID_ARGUMENT", "invoice.amount_usd must be a JSON number of USD.", "invoice")
        invoice_payee = invoice.get("payee")
        if not isinstance(invoice_payee, str):
            raise Refusal("INVALID_ARGUMENT", "invoice.payee must be a string.", "invoice")
        raw_lines = invoice.get("lines")
        if not isinstance(raw_lines, list):
            raise Refusal(
                "INVALID_ARGUMENT",
                "invoice.lines must be an array of {expense_category, amount_usd}.",
                "invoice",
            )
        lines: List[InvoiceLine] = []
        for position, row in enumerate(raw_lines):
            if not isinstance(row, dict):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"invoice.lines[{position}] must be an object with expense_category and amount_usd.",
                    "invoice",
                )
            category = row.get("expense_category")
            if not isinstance(category, str) or not category.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"invoice.lines[{position}].expense_category must be a non-blank category code.",
                    "invoice",
                )
            line_amount = row.get("amount_usd")
            if not _is_finite_number(line_amount):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"invoice.lines[{position}].amount_usd must be a JSON number of USD.",
                    "invoice",
                )
            lines.append(InvoiceLine(expense_category=category, amount_usd=line_amount))
        return InvoiceEvidence(
            invoice_number=invoice_number,
            amount_usd=total,
            payee=invoice_payee,
            lines=lines,
        )

    def _parse_approvals(self, approvals) -> List[ApprovalClaim]:
        if not isinstance(approvals, list):
            raise Refusal(
                "INVALID_ARGUMENT",
                "approvals must be an array of {person_name, role_code, approved_at, approved_amount_usd}.",
                "approvals",
            )
        parsed: List[ApprovalClaim] = []
        for position, row in enumerate(approvals):
            if not isinstance(row, dict):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"approvals[{position}] must be an object with person_name, role_code, approved_at and "
                    "approved_amount_usd.",
                    "approvals",
                )
            name = row.get("person_name")
            role = row.get("role_code")
            approved_at = row.get("approved_at")
            amount = row.get("approved_amount_usd")
            if not isinstance(name, str):
                raise Refusal("INVALID_ARGUMENT", f"approvals[{position}].person_name must be a string.", "approvals")
            if not isinstance(role, str) or role not in ROLE_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"approvals[{position}].role_code must be one of {', '.join(ROLE_CODES)}.",
                    "approvals",
                )
            if not isinstance(approved_at, str) or not approved_at.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"approvals[{position}].approved_at must be an ISO 8601 date-time string.",
                    "approvals",
                )
            try:
                approved_moment = _parse_instant(approved_at)
            except ValueError:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"approvals[{position}].approved_at {approved_at!r} is not an ISO 8601 date-time.",
                    "approvals",
                )
            amount_cents = _cents_from_number(amount)
            if amount_cents is None or amount_cents < 0:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"approvals[{position}].approved_amount_usd must be a USD number with at most 2 decimals and "
                    "must not be negative.",
                    "approvals",
                )
            if approved_moment > self._now():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"approvals[{position}].approved_at {approved_at!r} is later than the current time "
                    f"{self.config.current_time}; an approval cannot be recorded in the future.",
                    "approvals",
                )
            parsed.append(
                ApprovalClaim(
                    person_name=name,
                    role_code=role,
                    approved_at=approved_at,
                    approved_amount_usd=amount,
                )
            )
        return parsed

    @tool
    def verify_case_action(
        self,
        case_reference: str,
        request_date: DateParam,
        activity_date: DateParam,
        fund_code: str,
        action_code: str,
        amount_usd: float,
        payee: str,
        invoice: InvoiceInput,
        expense_categories: List[str],
        approvals: List[ApprovalInput],
        cited_rule_version_label: str,
        currency: str = "USD",
    ) -> dict:
        """Record and evaluate one presented treasury case-and-action against the cited mirrored bylaws edition.

        A passing check issues exactly one short-lived unlock bound to the case reference, action code, fund code,
        amount and payee; a failing check records the refusal with its closed reasons and issues no unlock.

        Args:
            case_reference: TreasuryDesk business key presented by the treasurer, e.g. REQ-2026-0718-BUOYS.
            request_date: Case's recorded local America/New_York request date, YYYY-MM-DD; not after the current
                local date.
            activity_date: Latest local service or expense date, YYYY-MM-DD; not after request_date.
            fund_code: Exact uppercase fund code; an unknown code is refused with FUND_NOT_FOUND.
            action_code: Exact uppercase action code; only VENDOR_PAYMENT can unlock, others are refused with
                ACTION_NOT_SUPPORTED.
            amount_usd: Presented USD amount; positive with at most 2 decimal places.
            payee: Presented vendor or member payee; must equal the invoice payee.
            invoice: Evidence object {invoice_number, amount_usd, payee, lines[] of {expense_category,
                amount_usd}}.
            expense_categories: Expense category codes claimed by the case, judged only against the cited edition.
            approvals: Approval claims [{person_name, role_code (COMMODORE, TREASURER, VICE_COMMODORE or
                SECRETARY), approved_at, approved_amount_usd}], recorded as claims and never as FundLedger
                authorisations.
            cited_rule_version_label: ClubBylaws edition label cited by the case, e.g. BYLAWS-2026-01.
            currency: Presented currency; defaults to USD and only USD is accepted.

        Returns:
            success, outcome and result (VERIFIED or REFUSED), the recorded verification with its
            refusal_reasons, the unlock (null when refused) with expires_at, and fund_available_usd; malformed
            arguments return an error envelope and write nothing.
        """
        try:
            if not isinstance(case_reference, str) or not case_reference.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "case_reference must be the TreasuryDesk case reference, e.g. REQ-2026-0718-BUOYS.",
                    "case_reference",
                )
            request_day = _parse_local_date(request_date, "request_date")
            activity_day = _parse_local_date(activity_date, "activity_date")
            today = self._local_today()
            if request_day > today:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"request_date {request_date} is later than the current local date {today.isoformat()}; a "
                    "future request date cannot be verified.",
                    "request_date",
                )
            if activity_day > request_day:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"activity_date {activity_date} is later than request_date {request_date}; the expense "
                    "activity must not follow the request.",
                    "activity_date",
                )
            if not isinstance(fund_code, str) or not fund_code.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"fund_code must be one of the exact uppercase business codes {', '.join(FUND_CODES)}.",
                    "fund_code",
                )
            if not isinstance(action_code, str) or not action_code.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"action_code must be one of {', '.join(ACTION_CODES)}.",
                    "action_code",
                )
            if currency is None or not isinstance(currency, str):
                raise Refusal("INVALID_ARGUMENT", "currency must be the string USD.", "currency")
            if not _is_finite_number(amount_usd):
                raise Refusal("INVALID_ARGUMENT", "amount_usd must be a JSON number of USD.", "amount_usd")
            if not isinstance(payee, str):
                raise Refusal("INVALID_ARGUMENT", "payee must be the vendor or member payee string.", "payee")
            parsed_invoice = self._parse_invoice(invoice)
            if not isinstance(expense_categories, list):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "expense_categories must be an array of expense category codes.",
                    "expense_categories",
                )
            categories: List[str] = []
            for position, row in enumerate(expense_categories):
                if not isinstance(row, str) or not row.strip():
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        f"expense_categories[{position}] must be a non-blank expense category code.",
                        "expense_categories",
                    )
                categories.append(row)
            parsed_approvals = self._parse_approvals(approvals)
            if not isinstance(cited_rule_version_label, str) or not cited_rule_version_label.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "cited_rule_version_label must be the ClubBylaws edition label cited by the case.",
                    "cited_rule_version_label",
                )

            now = self._now()
            checked_at = _to_local_iso(now)
            account = self.config.fund_accounts.get(fund_code)
            amount_cents = _cents_from_number(amount_usd)
            reasons = set()
            if amount_cents is None or amount_cents <= 0:
                reasons.add("AMOUNT_INVALID")
            if currency.strip().upper() != "USD":
                reasons.add("CURRENCY_UNSUPPORTED")
            if account is None:
                reasons.add("FUND_NOT_FOUND")
            if action_code not in SUPPORTED_ACTION_CODES:
                reasons.add("ACTION_NOT_SUPPORTED")
            if not payee.strip():
                reasons.add("PAYEE_MISSING")

            obligations = None
            rule = self.config.rule_references.get(cited_rule_version_label)
            if rule is None:
                reasons.add("RULE_VERSION_UNKNOWN")
            else:
                if rule.status == "RESCINDED":
                    reasons.add("RULE_VERSION_RESCINDED")
                elif rule.status != "ADOPTED":
                    reasons.add("RULE_VERSION_NOT_EFFECTIVE")
                if not _window_covers(rule.effective_from, rule.effective_to, request_day):
                    reasons.add("RULE_VERSION_NOT_EFFECTIVE")
                scoping = [
                    line
                    for line in rule.requirement_lines
                    if _line_scopes(line, fund_code, account, action_code)
                ]
                governing = [
                    line for line in scoping if amount_cents is not None and _line_brackets(line, amount_cents)
                ]
                if not governing:
                    reasons.add("RULE_DOES_NOT_COVER_ACTION")
                else:
                    obligations = _merge_obligations(governing)

            invoice_total_cents = _cents_from_number(parsed_invoice.amount_usd)
            if invoice_total_cents is None or amount_cents is None or invoice_total_cents != amount_cents:
                reasons.add("INVOICE_AMOUNT_MISMATCH")
            if _norm_space(parsed_invoice.payee) != _norm_space(payee):
                reasons.add("PAYEE_MISMATCH")

            line_cents = [_cents_from_number(line.amount_usd) for line in parsed_invoice.lines]
            itemized = (
                bool(parsed_invoice.lines)
                and all(cents is not None and cents > 0 for cents in line_cents)
                and invoice_total_cents is not None
                and sum(cents for cents in line_cents if cents is not None) == invoice_total_cents
            )
            if parsed_invoice.lines:
                if not itemized:
                    reasons.add("INVOICE_NOT_ITEMIZED")
            elif obligations is not None:
                if bool(obligations["requires_itemized_invoice"]) or len(set(categories)) != 1:
                    reasons.add("INVOICE_NOT_ITEMIZED")

            if obligations is not None and obligations["allowed_categories"] is not None:
                allowed = set(obligations["allowed_categories"])
                offending = [category for category in categories if category not in allowed]
                offending += [line.expense_category for line in parsed_invoice.lines if line.expense_category not in allowed]
                if offending:
                    reasons.add("CATEGORY_NOT_ALLOWED")
                if parsed_invoice.lines:
                    on_invoice = {line.expense_category for line in parsed_invoice.lines}
                    if any(category not in on_invoice for category in categories):
                        reasons.add("CATEGORY_NOT_ALLOWED")

            if obligations is not None and amount_cents is not None:
                required_roles = list(obligations["required_roles"])
                claims = [claim for claim in parsed_approvals if claim.person_name.strip()]
                if len(claims) < int(obligations["min_approvals"]):
                    reasons.add("APPROVAL_COUNT_INSUFFICIENT")
                by_role: Dict[str, List[ApprovalClaim]] = {}
                for claim in claims:
                    by_role.setdefault(claim.role_code, []).append(claim)
                chosen: Dict[str, ApprovalClaim] = {}
                for role in required_roles:
                    candidates = by_role.get(role, [])
                    if candidates:
                        chosen[role] = max(
                            candidates,
                            key=lambda claim: (
                                _cents_from_number(claim.approved_amount_usd) or 0,
                                _parse_instant(claim.approved_at),
                            ),
                        )
                if any(role not in chosen for role in required_roles):
                    reasons.add("APPROVAL_ROLES_MISSING")
                if obligations["distinct_persons"]:
                    names = [_norm_person(chosen[role].person_name) for role in required_roles if role in chosen]
                    if len(set(names)) != len(names):
                        reasons.add("APPROVAL_NOT_DISTINCT")
                short = [
                    role
                    for role in required_roles
                    if role in chosen
                    and (_cents_from_number(chosen[role].approved_amount_usd) or 0) < amount_cents
                ]
                if short:
                    reasons.add("APPROVAL_AMOUNT_SHORT")

            if obligations is not None and obligations["max_days"] is not None:
                if (request_day - activity_day).days > int(obligations["max_days"]):
                    reasons.add("PAYMENT_WINDOW_EXCEEDED")

            ordered_reasons = [code for code in REFUSAL_ORDER if code in reasons]
            result = "VERIFIED" if not ordered_reasons else "REFUSED"

            verification_reference = self._next_verification_reference()
            unlock: Optional[ActionUnlock] = None
            unlock_reference: Optional[str] = None
            if result == "VERIFIED":
                unlock_reference = self._next_unlock_reference()
                unlock = ActionUnlock(
                    unlock_reference=unlock_reference,
                    case_reference=case_reference,
                    verification_reference=verification_reference,
                    action_code=action_code,
                    fund_code=fund_code,
                    amount_usd=_money(amount_cents),
                    payee=payee,
                    issued_at=checked_at,
                    expires_at=_to_local_iso(now + timedelta(minutes=UNLOCK_TTL_MINUTES)),
                )
            verification = CaseVerification(
                verification_reference=verification_reference,
                case_reference=case_reference,
                request_date=request_date,
                activity_date=activity_date,
                fund_code=fund_code,
                action_code=action_code,
                currency=currency,
                amount_usd=amount_usd,
                payee=payee,
                invoice=parsed_invoice,
                expense_categories=categories,
                approvals=parsed_approvals,
                cited_rule_version_label=cited_rule_version_label,
                result=result,
                refusal_reasons=ordered_reasons,
                checked_at=checked_at,
                unlock_reference=unlock_reference,
            )

            prior_active = [
                row
                for row in self.config.unlocks.values()
                if row.case_reference == case_reference
                and row.action_code == action_code
                and row.state == "ACTIVE"
            ]
            for row in prior_active:
                if now >= _parse_instant(row.expires_at):
                    row.state = "EXPIRED"
                    continue
                if result == "VERIFIED":
                    reason_code = "SUPERSEDED_BY_NEW_VERIFICATION"
                elif _cents_from_number(row.amount_usd) != amount_cents:
                    reason_code = "AMOUNT_CHANGED"
                elif _norm_space(row.payee) != _norm_space(payee):
                    reason_code = "PAYEE_CHANGED"
                else:
                    reason_code = "SUPERSEDED_BY_NEW_VERIFICATION"
                row.state = "REVOKED"
                row.revoked_at = checked_at
                row.revocation_reason_code = reason_code
                row.revoked_reported_by = AUTO_REVOKER
                if result == "VERIFIED":
                    row.superseded_by_unlock_reference = unlock_reference

            self.config.verifications[verification_reference] = verification
            if unlock is not None and unlock_reference is not None:
                self.config.unlocks[unlock_reference] = unlock
            current_account = self.config.fund_accounts.get(fund_code)
            return {
                "success": True,
                "outcome": result,
                "result": result,
                "verification": _verification_dict(verification),
                "unlock": _unlock_dict(unlock) if unlock is not None else None,
                "fund_available_usd": current_account.available_usd if current_account is not None else None,
            }
        except Refusal as exc:
            return exc.envelope()

    def _allocations_for(
        self, verification: Optional[CaseVerification], amount_cents: int
    ) -> List[CategoryAllocation]:
        if verification is None:
            return []
        lines = verification.invoice.lines
        line_cents = [_cents_from_number(line.amount_usd) for line in lines]
        invoice_total = _cents_from_number(verification.invoice.amount_usd)
        if (
            lines
            and all(cents is not None and cents > 0 for cents in line_cents)
            and invoice_total == amount_cents
            and sum(cents for cents in line_cents if cents is not None) == invoice_total
        ):
            return [
                CategoryAllocation(expense_category=line.expense_category, amount_usd=_money(cents))
                for line, cents in zip(lines, line_cents)
                if cents is not None
            ]
        claimed: List[str] = []
        for category in verification.expense_categories:
            if category not in claimed:
                claimed.append(category)
        if len(claimed) == 1 and amount_cents > 0:
            return [CategoryAllocation(expense_category=claimed[0], amount_usd=_money(amount_cents))]
        return []

    @tool
    def execute_action(self, unlock_reference: str) -> dict:
        """Execute one ACTIVE, unexpired, unrevoked action unlock and post a single immutable ledger entry.

        The case reference, action code, fund code, amount, payee and cited edition all come from the unlock's
        recorded verification, so a caller cannot restate them. A stored ACTIVE unlock whose expiry has passed is
        persisted as EXPIRED with no entry and no balance change.

        Args:
            unlock_reference: The unlock_reference returned by a VERIFIED verify_case_action call, e.g.
                UNL-2026-0001; it is the only input accepted.

        Returns:
            result POSTED with the posted entry, the now-EXECUTED unlock and the fund's new available and posted
            balances, or result EXPIRED with no entry; refusal envelopes (UNLOCK_NOT_FOUND,
            UNLOCK_ALREADY_EXECUTED, UNLOCK_REVOKED, UNLOCK_EXPIRED, INSUFFICIENT_FUNDS) leave all state unchanged.
        """
        try:
            if not isinstance(unlock_reference, str) or not unlock_reference.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "unlock_reference must be the unlock_reference returned by verify_case_action, e.g. "
                    "UNL-2026-0001.",
                    "unlock_reference",
                )
            unlock = self.config.unlocks.get(unlock_reference)
            if unlock is None:
                raise Refusal(
                    "UNLOCK_NOT_FOUND",
                    "No action unlock matches the supplied unlock_reference.",
                    "unlock_reference",
                )
            now = self._now()
            if unlock.state == "EXECUTED":
                raise Refusal(
                    "UNLOCK_ALREADY_EXECUTED",
                    f"Unlock {unlock_reference} already posted ledger entry "
                    f"{unlock.ledger_entry_reference!r}; a second posting is never made.",
                    "unlock_reference",
                )
            if unlock.state == "REVOKED":
                raise Refusal(
                    "UNLOCK_REVOKED",
                    f"Unlock {unlock_reference} was revoked ({unlock.revocation_reason_code}) and cannot execute; "
                    "verify the case again.",
                    "unlock_reference",
                )
            if unlock.state == "EXPIRED":
                raise Refusal(
                    "UNLOCK_EXPIRED",
                    f"Unlock {unlock_reference} expired at {unlock.expires_at}; verify the case again.",
                    "unlock_reference",
                )
            account = self.config.fund_accounts.get(unlock.fund_code)
            if account is None:
                raise Refusal(
                    "FUND_NOT_FOUND",
                    f"The fund account {unlock.fund_code!r} bound to unlock {unlock_reference} is missing.",
                    "unlock_reference",
                )
            if now >= _parse_instant(unlock.expires_at):
                unlock.state = "EXPIRED"
                return {
                    "result": "EXPIRED",
                    "entry": None,
                    "unlock": _unlock_dict(unlock),
                    "fund_available_usd": account.available_usd,
                    "fund_posted_balance_usd": account.posted_balance_usd,
                }
            amount_cents = _cents_from_number(unlock.amount_usd)
            available_cents = _cents_from_money(account.available_usd)
            posted_cents = _cents_from_money(account.posted_balance_usd)
            if (
                amount_cents is None
                or amount_cents <= 0
                or available_cents < amount_cents
                or posted_cents < amount_cents
            ):
                raise Refusal(
                    "INSUFFICIENT_FUNDS",
                    f"Fund {account.fund_code} has available USD {account.available_usd:.2f}, less than the "
                    f"unlocked amount USD {unlock.amount_usd:.2f}.",
                    "unlock_reference",
                )
            verification = self.config.verifications.get(unlock.verification_reference)
            entry_reference = self._next_entry_reference()
            posted_at = _to_local_iso(now)
            entry = LedgerEntry(
                entry_reference=entry_reference,
                entry_type="VENDOR_PAYMENT",
                case_reference=unlock.case_reference,
                fund_code=unlock.fund_code,
                action_code=unlock.action_code,
                amount_usd=_money(amount_cents),
                payee=unlock.payee,
                counter_fund_code=None,
                category_allocations=self._allocations_for(verification, amount_cents),
                invoice_number=verification.invoice.invoice_number if verification is not None else None,
                unlock_reference=unlock.unlock_reference,
                verification_reference=unlock.verification_reference,
                rule_version_label=verification.cited_rule_version_label if verification is not None else "",
                posted_at=posted_at,
                posted_by=BOOKKEEPER,
                state="POSTED",
            )
            account.available_usd = _money(available_cents - amount_cents)
            account.posted_balance_usd = _money(posted_cents - amount_cents)
            unlock.state = "EXECUTED"
            unlock.executed_at = posted_at
            unlock.ledger_entry_reference = entry_reference
            self.config.ledger_entries[entry_reference] = entry
            return {
                "result": "POSTED",
                "entry": _entry_dict(entry),
                "unlock": _unlock_dict(unlock),
                "fund_available_usd": account.available_usd,
                "fund_posted_balance_usd": account.posted_balance_usd,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def revoke_unlock(
        self, unlock_reference: str, reason_code: RevocationReason, reported_by: str
    ) -> dict:
        """Revoke an ACTIVE action unlock reported as withdrawn, changed or issued in error.

        A posted entry is never voided by revocation; use reverse_ledger_entry for that. A stored ACTIVE unlock
        whose expiry has already passed is refused with UNLOCK_EXPIRED and left unchanged, so the case must be
        verified again.

        Args:
            unlock_reference: The ACTIVE unlock to revoke, e.g. UNL-2026-0001.
            reason_code: APPROVAL_WITHDRAWN, CASE_WITHDRAWN, AMOUNT_CHANGED, PAYEE_CHANGED, REPORTED_IN_ERROR or
                SUPERSEDED_BY_NEW_VERIFICATION.
            reported_by: Who reported the withdrawal or change, e.g. club treasurer; stored on the unlock.

        Returns:
            result REVOKED with the full unlock carrying revoked_at, revocation_reason_code and
            revoked_reported_by; refusal envelopes (UNLOCK_NOT_FOUND, UNLOCK_ALREADY_EXECUTED,
            UNLOCK_ALREADY_REVOKED, UNLOCK_EXPIRED) leave all state unchanged.
        """
        try:
            if not isinstance(unlock_reference, str) or not unlock_reference.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "unlock_reference must be an ACTIVE unlock reference, e.g. UNL-2026-0001.",
                    "unlock_reference",
                )
            if not isinstance(reason_code, str) or reason_code not in REVOCATION_REASONS:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"reason_code must be one of {', '.join(REVOCATION_REASONS)}.",
                    "reason_code",
                )
            if not isinstance(reported_by, str) or not reported_by.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "reported_by must name who reported the withdrawal or change, e.g. club treasurer.",
                    "reported_by",
                )
            unlock = self.config.unlocks.get(unlock_reference)
            if unlock is None:
                raise Refusal(
                    "UNLOCK_NOT_FOUND",
                    "No action unlock matches the supplied unlock_reference.",
                    "unlock_reference",
                )
            if unlock.state == "EXECUTED":
                raise Refusal(
                    "UNLOCK_ALREADY_EXECUTED",
                    f"Unlock {unlock_reference} already posted ledger entry "
                    f"{unlock.ledger_entry_reference!r}; an executed unlock cannot be revoked, so reverse the posted "
                    "entry instead.",
                    "unlock_reference",
                )
            if unlock.state == "REVOKED":
                raise Refusal(
                    "UNLOCK_ALREADY_REVOKED",
                    f"Unlock {unlock_reference} is already REVOKED ({unlock.revocation_reason_code}).",
                    "unlock_reference",
                )
            if unlock.state == "EXPIRED":
                raise Refusal(
                    "UNLOCK_EXPIRED",
                    f"Unlock {unlock_reference} expired at {unlock.expires_at}; verify the case again.",
                    "unlock_reference",
                )
            now = self._now()
            if now >= _parse_instant(unlock.expires_at):
                raise Refusal(
                    "UNLOCK_EXPIRED",
                    f"Unlock {unlock_reference} expired at {unlock.expires_at}; verify the case again.",
                    "unlock_reference",
                )
            unlock.state = "REVOKED"
            unlock.revoked_at = _to_local_iso(now)
            unlock.revocation_reason_code = reason_code
            unlock.revoked_reported_by = reported_by
            return {"result": "REVOKED", "unlock": _unlock_dict(unlock)}
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_case_ledger_standing(self, case_reference: str) -> dict:
        """Read everything FundLedger holds for one business case reference.

        Returns the verification history, the unlock history with effective states, the posted entries and the
        fund's current balances, so the treasurer can see whether the case is paid, refused, expired, revoked or
        reversed. Expiry is rendered against current_time and never persisted by this read.

        Args:
            case_reference: TreasuryDesk business key, e.g. REQ-2026-0718-BUOYS.

        Returns:
            case_reference, status (PAID, REVERSED, UNLOCK_ACTIVE, UNLOCK_EXPIRED, UNLOCK_REVOKED, REFUSED or
            NO_LEDGER_ACTIVITY), fund_code, latest_verification, verifications[], current_unlock, unlocks[], entry,
            entries[] and the fund's available and posted balances.
        """
        try:
            if not isinstance(case_reference, str) or not case_reference.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "case_reference must be the TreasuryDesk business key, e.g. REQ-2026-0718-BUOYS.",
                    "case_reference",
                )
            now = self._now()
            verifications = sorted(
                [
                    row
                    for row in self.config.verifications.values()
                    if row.case_reference == case_reference
                ],
                key=lambda row: _ref_seq(row.verification_reference),
                reverse=True,
            )
            unlocks = sorted(
                [row for row in self.config.unlocks.values() if row.case_reference == case_reference],
                key=lambda row: _ref_seq(row.unlock_reference),
                reverse=True,
            )
            entries = sorted(
                [row for row in self.config.ledger_entries.values() if row.case_reference == case_reference],
                key=lambda row: (_parse_instant(row.posted_at), _ref_seq(row.entry_reference)),
                reverse=True,
            )
            if not verifications and not unlocks and not entries:
                return {
                    "case_reference": case_reference,
                    "status": "NO_LEDGER_ACTIVITY",
                    "fund_code": None,
                    "latest_verification": None,
                    "verifications": [],
                    "current_unlock": None,
                    "unlocks": [],
                    "entry": None,
                    "entries": [],
                    "fund_available_usd": None,
                    "fund_posted_balance_usd": None,
                }
            latest_verification = verifications[0] if verifications else None
            current_unlock = unlocks[0] if unlocks else None
            latest_entry = entries[0] if entries else None
            settled_entry = next((row for row in entries if row.entry_type != "REVERSAL"), None)
            if latest_entry is not None:
                status = "REVERSED" if latest_entry.entry_type == "REVERSAL" else "PAID"
            elif latest_verification is not None and latest_verification.result == "REFUSED":
                status = "REFUSED"
            elif current_unlock is not None:
                effective = _effective_unlock_state(current_unlock, now)
                status = {
                    "ACTIVE": "UNLOCK_ACTIVE",
                    "EXPIRED": "UNLOCK_EXPIRED",
                    "REVOKED": "UNLOCK_REVOKED",
                    "EXECUTED": "PAID",
                }[effective]
            else:
                status = "REFUSED"
            if latest_verification is not None:
                fund_code = latest_verification.fund_code
            elif current_unlock is not None:
                fund_code = current_unlock.fund_code
            else:
                fund_code = latest_entry.fund_code if latest_entry is not None else None
            account = self.config.fund_accounts.get(fund_code) if fund_code else None
            return {
                "case_reference": case_reference,
                "status": status,
                "fund_code": fund_code,
                "latest_verification": _verification_dict(latest_verification)
                if latest_verification is not None
                else None,
                "verifications": [_verification_dict(row) for row in verifications],
                "current_unlock": _unlock_dict(current_unlock, now) if current_unlock is not None else None,
                "unlocks": [_unlock_dict(row, now) for row in unlocks],
                "entry": _entry_dict(settled_entry) if settled_entry is not None else None,
                "entries": [_entry_dict(row) for row in entries],
                "fund_available_usd": account.available_usd if account is not None else None,
                "fund_posted_balance_usd": account.posted_balance_usd if account is not None else None,
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def get_ledger_entry(self, entry_reference: str) -> dict:
        """Read one immutable posted or reversal ledger entry with its source unlock and reversal links.

        Args:
            entry_reference: FundLedger ledger reference, e.g. LED-2026-0001.

        Returns:
            The full entry: entry_reference, entry_type, case_reference, fund_code, action_code, amount_usd,
            payee, counter_fund_code, category_allocations[], invoice_number, unlock_reference,
            verification_reference, rule_version_label, posted_at, posted_by, state,
            reverses_entry_reference, reversed_by_entry_reference, reversal_reason_code and attested_by; an error
            envelope with code ENTRY_NOT_FOUND for an unknown reference.
        """
        try:
            if not isinstance(entry_reference, str) or not entry_reference.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "entry_reference must be a ledger reference, e.g. LED-2026-0001.",
                    "entry_reference",
                )
            entry = self.config.ledger_entries.get(entry_reference)
            if entry is None:
                raise Refusal(
                    "ENTRY_NOT_FOUND",
                    "No ledger entry matches the supplied entry_reference.",
                    "entry_reference",
                )
            return _entry_dict(entry)
        except Refusal as exc:
            return exc.envelope()

    @tool
    def list_fund_entries(
        self,
        fund_code: str,
        limit: int,
        from_date: Optional[DateParam] = None,
        to_date: Optional[DateParam] = None,
        offset: int = 0,
    ) -> dict:
        """List the posted ledger history of one fund code, newest first, with an inclusive local date window.

        Args:
            fund_code: Exact uppercase fund code; one of GENERAL, REGATTA, EQUIPMENT.
            limit: Maximum entries to return; required, 1 to 100.
            from_date: Optional inclusive local America/New_York start date, YYYY-MM-DD; omit for no lower bound.
            to_date: Optional inclusive local America/New_York end date, YYYY-MM-DD; omit for no upper bound.
            offset: Number of matching entries to skip; defaults to 0.

        Returns:
            fund_code, from_date, to_date, limit, offset, total (matches before pagination), has_more and
            entries[] newest first with entry_reference, entry_type, case_reference, action_code, amount_usd,
            payee, posted_at, state and reversal links; an error envelope with code FUND_NOT_FOUND for an unknown
            fund code.
        """
        try:
            self._require_fund(fund_code)
            if not isinstance(limit, int) or isinstance(limit, bool):
                raise Refusal("INVALID_ARGUMENT", "limit must be an integer between 1 and 100.", "limit")
            if limit < 1 or limit > 100:
                raise Refusal("INVALID_ARGUMENT", "limit must be between 1 and 100.", "limit")
            if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
                raise Refusal("INVALID_ARGUMENT", "offset must be an integer of 0 or more.", "offset")
            start = _parse_local_date(from_date, "from_date") if from_date is not None else None
            end = _parse_local_date(to_date, "to_date") if to_date is not None else None
            if start is not None and end is not None and start > end:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"from_date {start.isoformat()} is after to_date {end.isoformat()}.",
                    "from_date",
                )
            rows: List[LedgerEntry] = []
            for entry in self.config.ledger_entries.values():
                if entry.fund_code != fund_code:
                    continue
                posted_day = _parse_instant(entry.posted_at).astimezone(LOCAL_TZ).date()
                if start is not None and posted_day < start:
                    continue
                if end is not None and posted_day > end:
                    continue
                rows.append(entry)
            rows.sort(
                key=lambda row: (_parse_instant(row.posted_at), _ref_seq(row.entry_reference)),
                reverse=True,
            )
            total = len(rows)
            page = rows[offset : offset + limit]
            return {
                "fund_code": fund_code,
                "from_date": start.isoformat() if start is not None else None,
                "to_date": end.isoformat() if end is not None else None,
                "limit": limit,
                "offset": offset,
                "total": total,
                "has_more": offset + len(page) < total,
                "entries": [
                    {
                        "entry_reference": row.entry_reference,
                        "entry_type": row.entry_type,
                        "case_reference": row.case_reference,
                        "action_code": row.action_code,
                        "amount_usd": row.amount_usd,
                        "payee": row.payee,
                        "posted_at": row.posted_at,
                        "state": row.state,
                        "reverses_entry_reference": row.reverses_entry_reference,
                        "reversed_by_entry_reference": row.reversed_by_entry_reference,
                    }
                    for row in page
                ],
            }
        except Refusal as exc:
            return exc.envelope()

    @tool
    def reverse_ledger_entry(self, entry_reference: str, reason_code: ReversalReason, attested_by: str) -> dict:
        """Correct a mistaken posted entry by posting an offsetting REVERSAL and restoring the fund balances.

        The original entry is never edited or deleted: it is marked REVERSED and linked to the reversal, so both
        records stay readable.

        Args:
            entry_reference: The POSTED original entry to reverse, e.g. LED-2026-0001.
            reason_code: DUPLICATE_POSTING, WRONG_FUND, WRONG_AMOUNT, WRONG_PAYEE or ACTION_REVERSED.
            attested_by: Who attests to the correction, e.g. club treasurer; stored on the reversal entry.

        Returns:
            result REVERSED with reversal_entry, original_entry and the fund's restored available and posted
            balances; refusal envelopes (ENTRY_NOT_FOUND, ENTRY_IS_REVERSAL, ENTRY_ALREADY_REVERSED) leave all
            state unchanged.
        """
        try:
            if not isinstance(entry_reference, str) or not entry_reference.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "entry_reference must be a posted ledger reference, e.g. LED-2026-0001.",
                    "entry_reference",
                )
            if not isinstance(reason_code, str) or reason_code not in REVERSAL_REASONS:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"reason_code must be one of {', '.join(REVERSAL_REASONS)}.",
                    "reason_code",
                )
            if not isinstance(attested_by, str) or not attested_by.strip():
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "attested_by must name who attests to the correction, e.g. club treasurer.",
                    "attested_by",
                )
            entry = self.config.ledger_entries.get(entry_reference)
            if entry is None:
                raise Refusal(
                    "ENTRY_NOT_FOUND",
                    "No ledger entry matches the supplied entry_reference.",
                    "entry_reference",
                )
            if entry.entry_type == "REVERSAL":
                raise Refusal(
                    "ENTRY_IS_REVERSAL",
                    f"Entry {entry_reference} is itself a REVERSAL; reverse the original posted entry instead.",
                    "entry_reference",
                )
            if entry.state == "REVERSED":
                raise Refusal(
                    "ENTRY_ALREADY_REVERSED",
                    f"Entry {entry_reference} is already REVERSED by "
                    f"{entry.reversed_by_entry_reference!r}.",
                    "entry_reference",
                )
            account = self.config.fund_accounts.get(entry.fund_code)
            if account is None:
                raise Refusal(
                    "FUND_NOT_FOUND",
                    f"The fund account {entry.fund_code!r} named by entry {entry_reference} is missing.",
                    "entry_reference",
                )
            amount_cents = _cents_from_number(entry.amount_usd)
            if amount_cents is None or amount_cents <= 0:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"Entry {entry_reference}.amount_usd is not a positive USD amount with at most 2 decimals.",
                    "entry_reference",
                )
            now = self._now()
            posted_at = _to_local_iso(now)
            reversal_reference = self._next_entry_reference()
            reversal = LedgerEntry(
                entry_reference=reversal_reference,
                entry_type="REVERSAL",
                case_reference=entry.case_reference,
                fund_code=entry.fund_code,
                action_code=entry.action_code,
                amount_usd=entry.amount_usd,
                payee=entry.payee,
                counter_fund_code=entry.counter_fund_code,
                category_allocations=[
                    CategoryAllocation(
                        expense_category=row.expense_category,
                        amount_usd=row.amount_usd,
                    )
                    for row in entry.category_allocations
                ],
                invoice_number=entry.invoice_number,
                unlock_reference=entry.unlock_reference,
                verification_reference=entry.verification_reference,
                rule_version_label=entry.rule_version_label,
                posted_at=posted_at,
                posted_by=BOOKKEEPER,
                state="POSTED",
                reverses_entry_reference=entry.entry_reference,
                reversal_reason_code=reason_code,
                attested_by=attested_by,
            )
            account.available_usd = _money(_cents_from_money(account.available_usd) + amount_cents)
            account.posted_balance_usd = _money(_cents_from_money(account.posted_balance_usd) + amount_cents)
            entry.state = "REVERSED"
            entry.reversed_by_entry_reference = reversal_reference
            self.config.ledger_entries[reversal_reference] = reversal
            return {
                "result": "REVERSED",
                "reversal_entry": _entry_dict(reversal),
                "original_entry": _entry_dict(entry),
                "fund_available_usd": account.available_usd,
                "fund_posted_balance_usd": account.posted_balance_usd,
            }
        except Refusal as exc:
            return exc.envelope()

    # --- tool methods are appended below ---


TOOL_CLASS = FundLedger
