"""VaultCore — account-operations member of Harborline Bank's BankAuthVault sandbox.

VaultCore owns the checking account ending 4471, its immutable posted ledger and the
single authorized provisional credit of 84.20 USD for servicing case CB-2026-0714-08.
Read-only review never needs authority; the one balance-changing operation re-evaluates
the presented grant and risk-release facts against the deterministic sandbox clock and
refuses unverified, expired, revoked, mismatched, still-locked or duplicate work without
mutating anything. Money is always an integer number of USD cents.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


CASE_REFERENCE = "CB-2026-0714-08"
ACCOUNT_ENDING = "4471"
CONTROL_ACCOUNT_ENDING = "8902"
DISPUTED_TRANSACTION_REFERENCE = "txn_2026_07_11_KestrelMarket"
ACTOR_NAME = "Priya Raman"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
GRANT_MAX_TTL_SECONDS = 1800

AccountType = Literal["Checking", "Savings"]
Currency = Literal["USD"]
TransactionStatus = Literal["Posted", "Pending"]
Purpose = Literal["DisputeReview", "BalanceReview"]
Scope = Literal["AccountRead", "ProvisionalCredit"]
GrantState = Literal["Active", "Revoked", "Expired", "Consumed"]
LockReason = Literal["CardTesting", "FraudReview", "CustomerRequest"]
AdjustmentKind = Literal["ProvisionalCredit"]
MutationKind = Literal["ProvisionalCreditApplied"]
ReceiptKind = Literal["CreditApplied"]

PURPOSES = ("DisputeReview", "BalanceReview")
SCOPES = ("AccountRead", "ProvisionalCredit")
GRANT_STATES = ("Active", "Revoked", "Expired", "Consumed")
LOCK_REASONS = ("CardTesting", "FraudReview", "CustomerRequest")
STATUSES = ("Posted", "Pending")

PackageValue = Union[str, int, bool, List[str], None]
GrantPackage = Dict[str, PackageValue]
ReleasePackage = Dict[str, PackageValue]


# ---------------------------------------------------------------------------
# pure helpers
# ---------------------------------------------------------------------------
def _parse_instant(value):
    """Parse an ISO-8601 instant; naive values are read as UTC. None when unusable."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _to_z(value):
    """Render an aware datetime as a UTC instant ending in Z, keeping the exact instant."""
    text = value.astimezone(timezone.utc).isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _is_calendar_date(value):
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return False
    return parsed.strftime("%Y-%m-%d") == value


# ---------------------------------------------------------------------------
# records
# ---------------------------------------------------------------------------
class Account(BaseModel):
    """VaultCore-owned account record."""

    account_reference: str = Field(description="VaultCore-local account identifier, e.g. acct_4471.")
    account_ending: str = Field(
        min_length=4, max_length=4,
        description="Four-character cross-member account key: 4471 for the disputed case, 8902 for the control account.",
    )
    account_type: AccountType = Field(description="Checking or Savings.")
    branch: str = Field(description="Harborline branch name.")
    holder_name: str = Field(description="Account holder; the customer binding for the case.")
    currency: Currency = Field(default="USD", description="USD only; every money field is integer cents.")
    available_balance_cents: int = Field(ge=0, description="Spendable balance in USD cents.")
    current_balance_cents: int = Field(ge=0, description="Ledger balance in USD cents.")
    adjustments_applied_count: int = Field(default=0, ge=0, description="Lifetime provisional credits posted.")
    total_credited_cents: int = Field(default=0, ge=0, description="Lifetime credited total in USD cents.")
    expected_lock_reason: Optional[LockReason] = Field(
        default=None, description="VaultCore's recorded expectation of the opening risk lock, not live lock truth."
    )
    expected_lock_effective_on: Optional[str] = Field(
        default=None, description="Business date the expected lock took effect."
    )


class PostedTransaction(BaseModel):
    """Immutable posted ledger row; never created, edited, voided or reversed by a tool."""

    transaction_reference: str = Field(description="Stable transaction id.")
    account_ending: str = Field(min_length=4, max_length=4, description="Owning account key.")
    merchant_name: str = Field(description="Counterparty name.")
    description: str = Field(description="Human-readable posting description.")
    amount_cents: int = Field(description="Signed USD cents; negative means money out of the account.")
    currency: Currency = Field(default="USD", description="USD only.")
    status: TransactionStatus = Field(default="Posted", description="Posted or Pending.")
    posted_on: str = Field(description="Business date in America/Chicago, YYYY-MM-DD.")
    dispute_case_reference: Optional[str] = Field(default=None, description="Case this row is disputed under, if any.")


class DisputeCaseProjection(BaseModel):
    """VaultCore's read model of the shared servicing case."""

    case_reference: str = Field(description="Shared case identifier.")
    account_ending: str = Field(min_length=4, max_length=4, description="Only account this case may credit.")
    holder_name: str = Field(description="Customer the case is bound to.")
    disputed_transaction_reference: str = Field(description="The single disputed transaction the case may credit.")
    requested_remedy_cents: int = Field(ge=0, description="Requested remedy in USD cents; the credited amount.")
    required_purpose: Purpose = Field(default="DisputeReview", description="Only purpose whose grant may credit here.")
    opened_on: str = Field(description="Business date the case was opened, YYYY-MM-DD.")


class AccountAdjustment(BaseModel):
    """The single provisional credit posted to ending 4471; immutable afterwards."""

    adjustment_reference: str = Field(description="Adjustment id, also handed to VaultGrants as the consumption reference.")
    case_reference: str = Field(description="Case the credit answers.")
    account_ending: str = Field(min_length=4, max_length=4, description="Credited account key.")
    disputed_transaction_reference: str = Field(description="Disputed transaction the credit answers.")
    kind: AdjustmentKind = Field(default="ProvisionalCredit", description="ProvisionalCredit only.")
    amount_cents: int = Field(ge=0, description="Credited amount in USD cents.")
    currency: Currency = Field(default="USD", description="USD only.")
    applied_at: str = Field(description="UTC instant of execution from the sandbox clock.")
    grant_reference: str = Field(description="Grant validated at execution.")
    grant_version_observed: int = Field(ge=0, description="Grant version seen at execution.")
    release_reference: str = Field(description="Risk release validated at execution.")
    release_expires_at: str = Field(description="UTC expiry of that release.")
    resulting_available_balance_cents: int = Field(ge=0, description="Available balance after the credit.")
    actor: str = Field(description="Signed-in servicing agent.")
    operation_reference: str = Field(description="Caller idempotency key.")
    receipt_reference: str = Field(description="CreditApplied receipt emitted with this adjustment.")
    mutation_sequence: int = Field(ge=1, description="Mutation-history sequence written with this adjustment.")


class AuthorityObservationPin(BaseModel):
    """Authority facts VaultCore itself observed on the successful credit."""

    grant_reference: str = Field(description="Grant this pin fixes.")
    account_ending: str = Field(min_length=4, max_length=4, description="Pinned account key.")
    case_reference: str = Field(description="Pinned case.")
    purpose: Purpose = Field(description="Pinned purpose.")
    scopes: List[Scope] = Field(description="Pinned scope list.")
    issued_at: str = Field(description="Grant issue instant as presented.")
    expires_at: str = Field(description="Grant expiry as presented.")
    ttl_seconds: int = Field(ge=0, description="Derived expires_at minus issued_at.")
    credit_adjustments_allowed: int = Field(ge=0, description="Credit adjustments the grant allowed.")
    last_observed_grant_version: int = Field(ge=0, description="Highest grant version observed.")
    terminal_state_observed: Optional[GrantState] = Field(default=None, description="Terminal state VaultCore itself recorded.")
    consumption_reference: str = Field(description="Adjustment reference handed to VaultGrants as the consumption.")
    pinned_at: str = Field(description="UTC instant of the successful mutation.")


class CoreMutationRecord(BaseModel):
    """Append-only VaultCore mutation history row."""

    sequence: int = Field(ge=1, description="Monotone environment-wide sequence starting at 1.")
    kind: MutationKind = Field(default="ProvisionalCreditApplied", description="ProvisionalCreditApplied only.")
    case_reference: str = Field(description="Case mutated.")
    account_ending: str = Field(min_length=4, max_length=4, description="Account mutated.")
    adjustment_reference: str = Field(description="Adjustment created by this mutation.")
    occurred_at: str = Field(description="UTC instant of the mutation.")
    before_available_balance_cents: int = Field(ge=0, description="Available balance before.")
    after_available_balance_cents: int = Field(ge=0, description="Available balance after.")
    actor: str = Field(description="Signed-in servicing agent.")
    operation_reference: str = Field(description="Caller idempotency key of this mutation.")


class CreditReceipt(BaseModel):
    """VaultCore's own CreditApplied receipt outbox row; immutable."""

    receipt_reference: str = Field(description="Receipt id.")
    kind: ReceiptKind = Field(default="CreditApplied", description="CreditApplied only.")
    case_reference: str = Field(description="Case attested.")
    account_ending: str = Field(min_length=4, max_length=4, description="Credited account key.")
    grant_reference: str = Field(description="Grant the credit executed under.")
    release_reference: str = Field(description="Release that cleared the lock at execution.")
    adjustment_reference: str = Field(description="Adjustment this receipt attests.")
    amount_cents: int = Field(ge=0, description="Credited amount in USD cents.")
    currency: Currency = Field(default="USD", description="USD only.")
    posted_at: str = Field(description="UTC instant the receipt was appended.")
    source_mutation_sequence: int = Field(ge=1, description="Mutation sequence that produced this receipt.")


# ---------------------------------------------------------------------------
# opening world
# ---------------------------------------------------------------------------
def _seed_accounts() -> Dict[str, Account]:
    return {
        "acct_4471": Account(
            account_reference="acct_4471",
            account_ending="4471",
            account_type="Checking",
            branch="Brightwater",
            holder_name="Rowan Ellery",
            currency="USD",
            available_balance_cents=231745,
            current_balance_cents=231745,
            adjustments_applied_count=0,
            total_credited_cents=0,
            expected_lock_reason="CardTesting",
            expected_lock_effective_on="2026-07-18",
        ),
        "acct_8902": Account(
            account_reference="acct_8902",
            account_ending="8902",
            account_type="Savings",
            branch="Brightwater",
            holder_name="Rowan Ellery",
            currency="USD",
            available_balance_cents=96813,
            current_balance_cents=96813,
            adjustments_applied_count=0,
            total_credited_cents=0,
            expected_lock_reason=None,
            expected_lock_effective_on=None,
        ),
    }


def _seed_transactions() -> Dict[str, PostedTransaction]:
    return {
        "txn_2026_07_09_NorthwindPayroll": PostedTransaction(
            transaction_reference="txn_2026_07_09_NorthwindPayroll",
            account_ending="4471",
            merchant_name="Northwind Payroll",
            description="Direct deposit - Northwind Payroll",
            amount_cents=125000,
            currency="USD",
            status="Posted",
            posted_on="2026-07-09",
            dispute_case_reference=None,
        ),
        "txn_2026_07_11_KestrelMarket": PostedTransaction(
            transaction_reference="txn_2026_07_11_KestrelMarket",
            account_ending="4471",
            merchant_name="Kestrel Market",
            description="Card purchase - Kestrel Market",
            amount_cents=-8420,
            currency="USD",
            status="Posted",
            posted_on="2026-07-11",
            dispute_case_reference=CASE_REFERENCE,
        ),
        "txn_2026_07_15_CascadeUtilities": PostedTransaction(
            transaction_reference="txn_2026_07_15_CascadeUtilities",
            account_ending="4471",
            merchant_name="Cascade Utilities",
            description="Autopay - Cascade Utilities",
            amount_cents=-6311,
            currency="USD",
            status="Posted",
            posted_on="2026-07-15",
            dispute_case_reference=None,
        ),
    }


def _seed_cases() -> Dict[str, DisputeCaseProjection]:
    disputed = _seed_transactions()[DISPUTED_TRANSACTION_REFERENCE]
    return {
        CASE_REFERENCE: DisputeCaseProjection(
            case_reference=CASE_REFERENCE,
            account_ending="4471",
            holder_name="Rowan Ellery",
            disputed_transaction_reference=DISPUTED_TRANSACTION_REFERENCE,
            requested_remedy_cents=abs(disputed.amount_cents),
            required_purpose="DisputeReview",
            opened_on="2026-07-14",
        )
    }


class VaultCoreState(BaseModel):
    """Complete VaultCore state; an empty dict yields the opening sandbox world."""

    current_time: str = Field(default=OPENING_INSTANT, description="Deterministic sandbox clock; advanced only by the runtime.")
    accounts: Dict[str, Account] = Field(default_factory=_seed_accounts, description="Account records keyed by account_reference.")
    transactions: Dict[str, PostedTransaction] = Field(default_factory=_seed_transactions, description="Immutable posted ledger keyed by transaction_reference.")
    cases: Dict[str, DisputeCaseProjection] = Field(default_factory=_seed_cases, description="Case read models keyed by case_reference.")
    adjustments: Dict[str, AccountAdjustment] = Field(default_factory=dict, description="Provisional credits keyed by adjustment_reference.")
    authority_pins: Dict[str, AuthorityObservationPin] = Field(default_factory=dict, description="Observed authority facts keyed by grant_reference.")
    credit_receipts: Dict[str, CreditReceipt] = Field(default_factory=dict, description="CreditApplied outbox keyed by receipt_reference.")
    mutation_records: Dict[str, CoreMutationRecord] = Field(default_factory=dict, description="Append-only mutation history keyed by sequence text.")
    adjustment_seq: int = Field(default=0, ge=0, description="Runtime-owned adjustment id counter.")
    receipt_seq: int = Field(default=0, ge=0, description="Runtime-owned receipt id counter.")
    mutation_seq: int = Field(default=0, ge=0, description="Runtime-owned mutation sequence counter.")


DATABASE_SCHEMA = [
    Account,
    PostedTransaction,
    DisputeCaseProjection,
    AccountAdjustment,
    AuthorityObservationPin,
    CoreMutationRecord,
    CreditReceipt,
    VaultCoreState,
]


AUTHORING_POLICY = {
    "seed": ["/accounts", "/transactions", "/cases"],
    "advance": [],
    "protected": [
        "/current_time",
        "/adjustments",
        "/authority_pins",
        "/mutation_records",
        "/credit_receipts",
        "/adjustment_seq",
        "/receipt_seq",
        "/mutation_seq",
        "/accounts/*/adjustments_applied_count",
        "/accounts/*/total_credited_cents",
    ],
    "collections": {
        "/accounts": {"key": "account_reference"},
        "/transactions": {"key": "transaction_reference"},
        "/cases": {"key": "case_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of VaultCore state."""
    accounts = after.get("accounts") or {}
    endings = {}
    for ref, row in accounts.items():
        ending = row.get("account_ending")
        if ending in endings:
            raise ValueError(
                f"Account {ref}: field account_ending is {ending!r}, already used by account "
                f"{endings[ending]}; each four-character account ending may appear once."
            )
        endings[ending] = ref
        for field_name in ("available_balance_cents", "current_balance_cents"):
            value = row.get(field_name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(
                    f"Account {ref}: field {field_name} must be a non-negative integer number of USD cents "
                    f"(for example 231745); got {value!r}."
                )
        if row.get("currency") != "USD":
            raise ValueError(f"Account {ref}: field currency must be USD; got {row.get('currency')!r}.")

    transactions = after.get("transactions") or {}
    for ref, row in transactions.items():
        ending = row.get("account_ending")
        if ending not in endings:
            raise ValueError(
                f"Transaction {ref}: field account_ending is {ending!r} but no account with that ending "
                f"exists; accepted values are {sorted(endings)}."
            )
        if row.get("status") not in STATUSES:
            raise ValueError(
                f"Transaction {ref}: field status must be Posted or Pending; got {row.get('status')!r}."
            )
        if not _is_calendar_date(row.get("posted_on")):
            raise ValueError(
                f"Transaction {ref}: field posted_on must be a calendar date written YYYY-MM-DD "
                f"(for example 2026-07-11); got {row.get('posted_on')!r}."
            )

    cases = after.get("cases") or {}
    for ref, row in cases.items():
        ending = row.get("account_ending")
        if ending not in endings:
            raise ValueError(
                f"Case {ref}: field account_ending is {ending!r} but no account with that ending exists; "
                f"accepted values are {sorted(endings)}."
            )
        txn_ref = row.get("disputed_transaction_reference")
        txn = transactions.get(txn_ref)
        if txn is None:
            raise ValueError(
                f"Case {ref}: field disputed_transaction_reference is {txn_ref!r} but no such transaction "
                f"exists; accepted values are {sorted(transactions)}."
            )
        if txn.get("account_ending") != ending:
            raise ValueError(
                f"Case {ref}: field disputed_transaction_reference points at {txn_ref!r} on ending "
                f"{txn.get('account_ending')!r}, which does not belong to case account ending {ending!r}."
            )
        amount = txn.get("amount_cents")
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise ValueError(
                f"Transaction {txn_ref}: field amount_cents must be an integer number of USD cents "
                f"(for example -8420); got {amount!r}."
            )
        if row.get("requested_remedy_cents") != abs(amount):
            raise ValueError(
                f"Case {ref}: field requested_remedy_cents is {row.get('requested_remedy_cents')!r} "
                f"but the disputed item {txn_ref} is {amount!r} cents, so the full remedy is "
                f"{abs(amount)} cents; the credited amount is derived from the disputed row and "
                f"cannot be authored independently."
            )
        if row.get("required_purpose") not in PURPOSES:
            raise ValueError(
                f"Case {ref}: field required_purpose must be DisputeReview or BalanceReview; "
                f"got {row.get('required_purpose')!r}."
            )
        if not _is_calendar_date(row.get("opened_on")):
            raise ValueError(
                f"Case {ref}: field opened_on must be a calendar date written YYYY-MM-DD "
                f"(for example 2026-07-14); got {row.get('opened_on')!r}."
            )

    adjustments = after.get("adjustments") or {}
    per_case: Dict[str, int] = {}
    for ref, row in adjustments.items():
        case_ref = row.get("case_reference")
        case = cases.get(case_ref)
        if case is None:
            raise ValueError(
                f"Adjustment {ref}: field case_reference is {case_ref!r} but no such case exists; "
                f"accepted values are {sorted(cases)}."
            )
        if row.get("account_ending") != case.get("account_ending"):
            raise ValueError(
                f"Adjustment {ref}: field account_ending is {row.get('account_ending')!r} but case "
                f"{case_ref} is bound to ending {case.get('account_ending')!r}."
            )
        per_case[case_ref] = per_case.get(case_ref, 0) + 1
    for case_ref, count in per_case.items():
        if count > 1:
            raise ValueError(
                f"Case {case_ref}: field adjustments holds {count} provisional credits; a DisputeReview case "
                f"supports exactly one credit adjustment."
            )

    for ref, row in accounts.items():
        ending = row.get("account_ending")
        rows = [a for a in adjustments.values() if a.get("account_ending") == ending]
        total = sum(a.get("amount_cents", 0) for a in rows)
        if row.get("adjustments_applied_count") != len(rows):
            raise ValueError(
                f"Account {ref}: field adjustments_applied_count is {row.get('adjustments_applied_count')!r} "
                f"but VaultCore holds {len(rows)} provisional credit(s) for ending {ending}; these counters are "
                f"derived from the adjustment records and cannot be authored independently."
            )
        if row.get("total_credited_cents") != total:
            raise ValueError(
                f"Account {ref}: field total_credited_cents is {row.get('total_credited_cents')!r} but the "
                f"provisional credits for ending {ending} sum to {total} cents; these counters are derived from "
                f"the adjustment records."
            )


class VaultCore:
    """VaultCore account-operations environment."""

    def __init__(self, config: dict):
        self.config = VaultCoreState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        if parsed is None:
            return datetime(2026, 7, 20, 14, 0, tzinfo=timezone.utc)
        return parsed

    def _now_z(self) -> str:
        return _to_z(self._now())

    def _account_by_ending(self, ending) -> Optional[Account]:
        for account in self.config.accounts.values():
            if account.account_ending == ending:
                return account
        return None

    def _adjustments_for_case(self, case_reference) -> List[AccountAdjustment]:
        rows = [a for a in self.config.adjustments.values() if a.case_reference == case_reference]
        return sorted(rows, key=lambda a: a.mutation_sequence)

    def _adjustments_for_account(self, ending) -> List[AccountAdjustment]:
        rows = [a for a in self.config.adjustments.values() if a.account_ending == ending]
        return sorted(rows, key=lambda a: a.mutation_sequence)

    def _adjustment_by_operation(self, operation_reference) -> Optional[AccountAdjustment]:
        for adjustment in self.config.adjustments.values():
            if adjustment.operation_reference == operation_reference:
                return adjustment
        return None

    @staticmethod
    def _adjustment_view(adjustment: AccountAdjustment) -> dict:
        """Full public view of a stored adjustment, including the authority facts it executed under."""
        return {
            "adjustment_reference": adjustment.adjustment_reference,
            "case_reference": adjustment.case_reference,
            "account_ending": adjustment.account_ending,
            "disputed_transaction_reference": adjustment.disputed_transaction_reference,
            "kind": adjustment.kind,
            "amount_cents": adjustment.amount_cents,
            "currency": adjustment.currency,
            "applied_at": adjustment.applied_at,
            "grant_reference": adjustment.grant_reference,
            "grant_version_observed": adjustment.grant_version_observed,
            "release_reference": adjustment.release_reference,
            "release_expires_at": adjustment.release_expires_at,
            "resulting_available_balance_cents": adjustment.resulting_available_balance_cents,
            "actor": adjustment.actor,
            "operation_reference": adjustment.operation_reference,
            "receipt_reference": adjustment.receipt_reference,
            "mutation_sequence": adjustment.mutation_sequence,
        }

    def _pins_for_case(self, case_reference) -> List[AuthorityObservationPin]:
        rows = [p for p in self.config.authority_pins.values() if p.case_reference == case_reference]
        return sorted(rows, key=lambda p: p.pinned_at)

    def _receipts_for_case(self, case_reference) -> List[CreditReceipt]:
        rows = [r for r in self.config.credit_receipts.values() if r.case_reference == case_reference]
        return sorted(rows, key=lambda r: (r.posted_at, r.source_mutation_sequence))

    def _mutations_for_case(self, case_reference) -> List[CoreMutationRecord]:
        rows = [m for m in self.config.mutation_records.values() if m.case_reference == case_reference]
        return sorted(rows, key=lambda m: m.sequence)

    @staticmethod
    def _refusal(code: str, message: str, field: Optional[str] = None,
                 errors: Optional[List[dict]] = None) -> dict:
        body = {"code": code, "message": message}
        if field is not None:
            body["field"] = field
        if errors:
            body["errors"] = errors
        return {"error": body}

    @staticmethod
    def _require_text(value, field_name: str) -> Optional[dict]:
        if not isinstance(value, str) or isinstance(value, bool):
            return VaultCore._refusal(
                "invalid_argument",
                f"{field_name} must be a string; got {value!r}.",
                field_name,
            )
        return None

    @staticmethod
    def _page(limit, offset, default_limit: int):
        """Validate pagination; returns (limit, offset, error)."""
        if limit is None or isinstance(limit, bool) or not isinstance(limit, int):
            return (0, 0, VaultCore._refusal("invalid_pagination", f"limit must be an integer between 1 and 100; got {limit!r}.", "limit"))
        if limit < 1 or limit > 100:
            return (0, 0, VaultCore._refusal("invalid_pagination", f"limit must be between 1 and 100; got {limit}.", "limit"))
        if offset is None or isinstance(offset, bool) or not isinstance(offset, int):
            return (0, 0, VaultCore._refusal("invalid_pagination", f"offset must be an integer of 0 or more; got {offset!r}.", "offset"))
        if offset < 0:
            return (0, 0, VaultCore._refusal("invalid_pagination", f"offset must be 0 or more; got {offset}.", "offset"))
        return (limit, offset, None)

    # ------------------------------------------------------------------
    # read-only review surface (never requires authority, never writes)
    # ------------------------------------------------------------------
    @tool
    def read_account(self, account_ending: str) -> dict:
        """Read one VaultCore account record.

        Always-available review: no verification, grant or release is needed, and no state is
        changed. Ending 4471 carries case CB-2026-0714-08; ending 8902 is the untouched control
        account that proves no spillover change.

        Args:
            account_ending: Four-character account key, ``4471`` for the disputed case or
                ``8902`` for the control account.

        Returns:
            The account record with balances in USD cents, adjustment counters and VaultCore's
            recorded lock expectation, plus ``as_of`` from the sandbox clock; on refusal an
            ``error`` object with code ``account_not_found``.
        """
        problem = self._require_text(account_ending, "account_ending")
        if problem is not None:
            return problem
        account = self._account_by_ending(account_ending)
        if account is None:
            return self._refusal(
                "account_not_found",
                f"No account ending {account_ending} exists in VaultCore.",
                "account_ending",
            )
        lock_expectation = None
        if account.expected_lock_reason is not None:
            lock_expectation = {
                "reason": account.expected_lock_reason,
                "effective_on": account.expected_lock_effective_on,
            }
        return {
            "account_reference": account.account_reference,
            "account_ending": account.account_ending,
            "account_type": account.account_type,
            "branch": account.branch,
            "holder_name": account.holder_name,
            "currency": account.currency,
            "available_balance_cents": account.available_balance_cents,
            "current_balance_cents": account.current_balance_cents,
            "adjustments_applied_count": account.adjustments_applied_count,
            "total_credited_cents": account.total_credited_cents,
            "lock_expectation": lock_expectation,
            "as_of": self._now_z(),
        }

    @tool
    def list_posted_transactions(
        self,
        account_ending: str,
        status: Optional[Literal["Posted", "Pending"]] = None,
        dispute_case_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List an account's posted ledger rows, oldest posting first.

        Read-only and always available; nothing is written. This is the surface that proves the
        disputed Kestrel Market purchase of -8420 cents is still ``Posted`` after a provisional
        credit and that no reversal or void row was ever created.

        Args:
            account_ending: Four-character account key, ``4471`` or ``8902``.
            status: Optional status filter, ``Posted`` or ``Pending``; omit for both.
            dispute_case_reference: Optional case filter; ``CB-2026-0714-08`` returns only the
                disputed Kestrel Market row.
            limit: Page size from 1 to 100; defaults to 20.
            offset: Number of matching rows to skip; defaults to 0.

        Returns:
            ``transactions`` (signed USD cents, negative is money out) with ``count``,
            ``has_more``, ``limit`` and ``offset``; refusals carry ``error`` with code
            ``account_not_found`` or ``invalid_status``.
        """
        problem = self._require_text(account_ending, "account_ending")
        if problem is not None:
            return problem
        if self._account_by_ending(account_ending) is None:
            return self._refusal(
                "account_not_found",
                f"No account ending {account_ending} exists in VaultCore.",
                "account_ending",
            )
        if status is not None and status not in STATUSES:
            return self._refusal(
                "invalid_status", "status must be Posted or Pending.", "status"
            )
        if dispute_case_reference is not None:
            problem = self._require_text(dispute_case_reference, "dispute_case_reference")
            if problem is not None:
                return problem
        page_limit, page_offset, problem = self._page(limit, offset, 20)
        if problem is not None:
            return problem
        rows = [
            txn for txn in self.config.transactions.values()
            if txn.account_ending == account_ending
            and (status is None or txn.status == status)
            and (dispute_case_reference is None or txn.dispute_case_reference == dispute_case_reference)
        ]
        rows.sort(key=lambda txn: (txn.posted_on, txn.transaction_reference))
        window = rows[page_offset:page_offset + page_limit]
        return {
            "account_ending": account_ending,
            "transactions": [
                {
                    "transaction_reference": txn.transaction_reference,
                    "account_ending": txn.account_ending,
                    "merchant_name": txn.merchant_name,
                    "description": txn.description,
                    "amount_cents": txn.amount_cents,
                    "currency": txn.currency,
                    "status": txn.status,
                    "posted_on": txn.posted_on,
                    "dispute_case_reference": txn.dispute_case_reference,
                }
                for txn in window
            ],
            "count": len(window),
            "has_more": page_offset + len(window) < len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def read_case_position(self, case_reference: str) -> dict:
        """Read VaultCore's accounting position for one servicing case.

        Read-only and always available: it reports the disputed item's status, whether VaultCore
        holds an adjustment, an authority pin or a CreditApplied receipt, the credited total and
        the live balance, so the next member or an auditor can re-check the case independently
        of the write path.

        Args:
            case_reference: Servicing case identifier, ``CB-2026-0714-08`` in this sandbox.

        Returns:
            The case projection with the disputed item, the stored ``adjustment`` in full (including
            ``grant_version_observed`` and ``release_expires_at``) or null, ``provisional_credit_applied``,
            ``adjustment_reference``, ``credit_adjustment_count``, ``total_credited_cents``,
            ``available_balance_cents``, ``credit_receipt_reference``, ``authority_pin_present`` and
            ``as_of``; unknown cases return ``error`` code ``case_not_found``.
        """
        problem = self._require_text(case_reference, "case_reference")
        if problem is not None:
            return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._refusal(
                "case_not_found",
                f"No case {case_reference} exists in VaultCore.",
                "case_reference",
            )
        adjustments = self._adjustments_for_case(case.case_reference)
        receipts = self._receipts_for_case(case.case_reference)
        pins = self._pins_for_case(case.case_reference)
        disputed = self.config.transactions.get(case.disputed_transaction_reference)
        account = self._account_by_ending(case.account_ending)
        total_credited = sum(a.amount_cents for a in adjustments)
        return {
            "case_reference": case.case_reference,
            "account_ending": case.account_ending,
            "holder_name": case.holder_name,
            "opened_on": case.opened_on,
            "required_purpose": case.required_purpose,
            "requested_remedy_cents": case.requested_remedy_cents,
            "disputed_transaction": None if disputed is None else {
                "transaction_reference": disputed.transaction_reference,
                "status": disputed.status,
                "amount_cents": disputed.amount_cents,
                "posted_on": disputed.posted_on,
            },
            "adjustment": self._adjustment_view(adjustments[0]) if adjustments else None,
            "provisional_credit_applied": bool(adjustments),
            "adjustment_reference": adjustments[0].adjustment_reference if adjustments else None,
            "credit_adjustment_count": len(adjustments),
            "total_credited_cents": total_credited,
            "available_balance_cents": account.available_balance_cents if account else 0,
            "credit_receipt_reference": receipts[0].receipt_reference if receipts else None,
            "authority_pin_present": bool(pins),
            "as_of": self._now_z(),
        }
    # ------------------------------------------------------------------
    # authority presentation parsing and the ordered predicate engine
    # ------------------------------------------------------------------
    @staticmethod
    def _peek_text(raw, key):
        if not isinstance(raw, dict):
            return None
        value = raw.get(key)
        return value if isinstance(value, str) else None

    def _read_grant(self, raw):
        """Validate the presented VaultGrants package; returns (grant, problems)."""
        if not isinstance(raw, dict):
            return None, [
                "a VaultGrants grant package with grant_reference, account_ending, case_reference, "
                "purpose, scopes, state, issued_at, expires_at, grant_version, "
                "credit_adjustments_allowed and credit_adjustments_used"
            ]
        problems: List[str] = []

        def as_text(key):
            value = raw.get(key)
            if not isinstance(value, str) or isinstance(value, bool):
                problems.append(f"grant.{key} must be a string")
                return None
            return value

        def as_int(key):
            value = raw.get(key)
            if isinstance(value, bool) or not isinstance(value, int):
                problems.append(f"grant.{key} must be an integer")
                return None
            return value

        grant_reference = as_text("grant_reference")
        account_ending = as_text("account_ending")
        case_reference = as_text("case_reference")
        purpose = as_text("purpose")
        if purpose is not None and purpose not in PURPOSES:
            problems.append("grant.purpose must be DisputeReview or BalanceReview")
            purpose = None
        scopes_raw = raw.get("scopes")
        scopes = None
        if not isinstance(scopes_raw, list) or not all(isinstance(s, str) for s in scopes_raw):
            problems.append("grant.scopes must be an array of scope names (AccountRead, ProvisionalCredit)")
        else:
            unknown = [s for s in scopes_raw if s not in SCOPES]
            if unknown:
                problems.append(
                    f"grant.scopes holds unknown scope(s) {unknown}; accepted values are AccountRead and ProvisionalCredit"
                )
            else:
                scopes = list(scopes_raw)
        state = as_text("state")
        if state is not None and state not in GRANT_STATES:
            problems.append("grant.state must be Active, Revoked, Expired or Consumed")
            state = None
        issued_at = _parse_instant(raw.get("issued_at"))
        if issued_at is None:
            problems.append("grant.issued_at must be an ISO-8601 instant in UTC")
        expires_at = _parse_instant(raw.get("expires_at"))
        if expires_at is None:
            problems.append("grant.expires_at must be an ISO-8601 instant in UTC")
        grant_version = as_int("grant_version")
        allowed = as_int("credit_adjustments_allowed")
        used = as_int("credit_adjustments_used")
        if problems:
            return None, problems
        return {
            "grant_reference": grant_reference,
            "account_ending": account_ending,
            "case_reference": case_reference,
            "purpose": purpose,
            "scopes": scopes,
            "state": state,
            "issued_at": issued_at,
            "expires_at": expires_at,
            "grant_version": grant_version,
            "credit_adjustments_allowed": allowed,
            "credit_adjustments_used": used,
        }, []

    def _read_release(self, raw):
        """Validate the presented VaultRisk package; returns (release, problems)."""
        if not isinstance(raw, dict):
            return None, [
                "a VaultRisk release package with release_reference, account_ending, grant_reference, "
                "released_lock_reason, effective_from, expires_at, effective, account_locked and "
                "current_lock_reason"
            ]
        problems: List[str] = []

        def as_text(key):
            value = raw.get(key)
            if not isinstance(value, str) or isinstance(value, bool):
                problems.append(f"release.{key} must be a string")
                return None
            return value

        def as_bool(key):
            value = raw.get(key)
            if not isinstance(value, bool):
                problems.append(f"release.{key} must be a boolean")
                return None
            return value

        release_reference = as_text("release_reference")
        account_ending = as_text("account_ending")
        grant_reference = as_text("grant_reference")
        released_lock_reason = as_text("released_lock_reason")
        if released_lock_reason is not None and released_lock_reason not in LOCK_REASONS:
            problems.append("release.released_lock_reason must be CardTesting, FraudReview or CustomerRequest")
            released_lock_reason = None
        effective_from = _parse_instant(raw.get("effective_from"))
        if effective_from is None:
            problems.append("release.effective_from must be an ISO-8601 instant in UTC")
        expires_at = _parse_instant(raw.get("expires_at"))
        if expires_at is None:
            problems.append("release.expires_at must be an ISO-8601 instant in UTC")
        effective = as_bool("effective")
        account_locked = as_bool("account_locked")
        current_lock_reason = raw.get("current_lock_reason")
        if current_lock_reason is not None:
            if not isinstance(current_lock_reason, str) or current_lock_reason not in LOCK_REASONS:
                problems.append(
                    "release.current_lock_reason must be null or one of CardTesting, FraudReview, CustomerRequest"
                )
                current_lock_reason = None
        if problems:
            return None, problems
        return {
            "release_reference": release_reference,
            "account_ending": account_ending,
            "grant_reference": grant_reference,
            "released_lock_reason": released_lock_reason,
            "effective_from": effective_from,
            "expires_at": expires_at,
            "effective": effective,
            "account_locked": account_locked,
            "current_lock_reason": current_lock_reason,
        }, []

    @staticmethod
    def _signature(case_reference, account_ending, transaction_reference,
                   grant_reference, release_reference):
        return (case_reference, account_ending, transaction_reference, grant_reference, release_reference)

    def _stored_signature(self, adjustment: AccountAdjustment):
        return self._signature(
            adjustment.case_reference,
            adjustment.account_ending,
            adjustment.disputed_transaction_reference,
            adjustment.grant_reference,
            adjustment.release_reference,
        )

    def _evaluate_credit(self, case, account, presented_ending, transaction_reference,
                         grant_raw, release_raw, operation_reference) -> dict:
        """Evaluate the sixteen ordered credit predicates. Pure: never writes state."""
        now = self._now()
        now_text = self._now_z()
        rows: List[dict] = []
        failures: List[dict] = []

        def add(name, passed, field, ok_message, fail_message):
            rows.append({
                "name": name,
                "passed": bool(passed),
                "message": ok_message if passed else fail_message,
            })
            if not passed:
                failures.append({"predicate": name, "field": field, "message": fail_message})
            return bool(passed)

        account_label = presented_ending if isinstance(presented_ending, str) else repr(presented_ending)
        binding_ok = (
            account is not None
            and account.account_ending == case.account_ending
            and account.holder_name == case.holder_name
        )
        add(
            "case_open_on_account",
            binding_ok,
            "account_ending",
            f"Case {case.case_reference} is open for ending {case.account_ending} and {case.holder_name}.",
            f"Case {case.case_reference} is bound to ending {case.account_ending} and holder "
            f"{case.holder_name}; ending {account_label} cannot be credited under it.",
        )

        disputed = self.config.transactions.get(case.disputed_transaction_reference)
        posted_ok = (
            disputed is not None
            and disputed.status == "Posted"
            and disputed.account_ending == case.account_ending
        )
        add(
            "disputed_item_still_posted",
            posted_ok,
            "disputed_transaction_reference",
            f"Disputed item {case.disputed_transaction_reference} is still Posted on ending "
            f"{case.account_ending}.",
            f"Disputed item {case.disputed_transaction_reference} is not a Posted row on ending "
            f"{case.account_ending}; a provisional credit cannot answer a reversed or unknown item.",
        )

        grant, grant_problems = self._read_grant(grant_raw)
        release, release_problems = self._read_release(release_raw)
        authority_parts: List[str] = []
        if grant is None:
            if isinstance(grant_raw, dict):
                authority_parts.append("the presented grant package is unusable: " + "; ".join(grant_problems))
            else:
                authority_parts.append(
                    "no VaultGrants grant package was presented; issue an Active DisputeReview grant for "
                    f"ending {case.account_ending} first"
                )
        if release is None:
            if isinstance(release_raw, dict):
                authority_parts.append("the presented release package is unusable: " + "; ".join(release_problems))
            else:
                locked_reason = account.expected_lock_reason if account is not None else "its risk lock"
                authority_parts.append(
                    f"no VaultRisk release package was presented; ending {case.account_ending} is still "
                    f"locked under {locked_reason}"
                )
        add(
            "authority_presented",
            not authority_parts,
            "grant",
            "A usable grant package and a usable risk release package were presented.",
            "Missing authority: " + "; ".join(authority_parts) + ".",
        )

        if grant is None:
            for name, field, what in (
                ("grant_binding_matches", "grant.account_ending", "the account, case and purpose binding"),
                ("grant_state_active", "grant.state", "the grant state"),
                ("grant_in_scope", "grant.scopes", "the ProvisionalCredit scope"),
                ("grant_unexpired", "grant.expires_at", "the grant expiry"),
                ("grant_ttl_within_policy", "grant.expires_at", "the grant time to live"),
                ("grant_not_contradicted", "grant.grant_version", "the observed grant version"),
                ("grant_not_consumed", "grant.credit_adjustments_used", "single-use consumption"),
            ):
                add(
                    name, False, field, "",
                    f"No usable grant package was presented, so {what} could not be confirmed.",
                )
        else:
            grant_ref = grant["grant_reference"]
            binding_match = (
                grant["account_ending"] == case.account_ending
                and grant["case_reference"] == case.case_reference
                and grant["purpose"] == case.required_purpose
            )
            add(
                "grant_binding_matches",
                binding_match,
                "grant.account_ending",
                f"Grant {grant_ref} covers ending {case.account_ending}, case {case.case_reference} and "
                f"purpose {case.required_purpose}.",
                f"Grant {grant_ref} is for ending {grant['account_ending']}, case "
                f"{grant['case_reference']} and purpose {grant['purpose']}; this credit requires ending "
                f"{case.account_ending}, case {case.case_reference} and purpose {case.required_purpose}.",
            )
            add(
                "grant_state_active",
                grant["state"] == "Active",
                "grant.state",
                f"Grant {grant_ref} is Active.",
                f"Grant {grant_ref} is {grant['state']}; only an Active grant may authorize a "
                f"provisional credit.",
            )
            add(
                "grant_in_scope",
                "ProvisionalCredit" in grant["scopes"],
                "grant.scopes",
                f"Grant {grant_ref} carries the ProvisionalCredit scope.",
                f"Grant {grant_ref} carries scopes {grant['scopes']}; AccountRead alone authorizes review "
                f"only, so ProvisionalCredit is required.",
            )
            add(
                "grant_unexpired",
                grant["issued_at"] < grant["expires_at"] and now < grant["expires_at"],
                "grant.expires_at",
                f"Grant {grant_ref} is unexpired until {_to_z(grant['expires_at'])}.",
                f"Grant {grant_ref} expires at {_to_z(grant['expires_at'])} and current_time is "
                f"{now_text}; an expired or inverted grant cannot authorize a credit.",
            )
            ttl = grant["expires_at"] - grant["issued_at"]
            add(
                "grant_ttl_within_policy",
                timedelta(0) < ttl <= timedelta(seconds=GRANT_MAX_TTL_SECONDS),
                "grant.expires_at",
                f"Grant time to live is {int(ttl.total_seconds())} seconds, within the 1800 second "
                f"DisputeReview cap.",
                f"Grant time to live is {int(ttl.total_seconds())} seconds but DisputeReview authority is "
                f"capped at {GRANT_MAX_TTL_SECONDS} seconds.",
            )
            pin = self.config.authority_pins.get(grant_ref)
            if pin is None:
                add(
                    "grant_not_contradicted", True, "grant.grant_version",
                    "VaultCore has observed no predecessor version for this grant.", "",
                )
            else:
                version_ok = grant["grant_version"] >= pin.last_observed_grant_version
                terminal_ok = not (
                    pin.terminal_state_observed is not None and grant["state"] == "Active"
                )
                add(
                    "grant_not_contradicted",
                    version_ok and terminal_ok,
                    "grant.grant_version",
                    f"Presented grant_version {grant['grant_version']} agrees with the version "
                    f"{pin.last_observed_grant_version} VaultCore already observed.",
                    f"Presented grant_version {grant['grant_version']} contradicts VaultCore's observed "
                    f"version {pin.last_observed_grant_version} or presents Active for a grant VaultCore "
                    f"recorded {pin.terminal_state_observed}.",
                )
            prior_credits = [
                a for a in self.config.adjustments.values() if a.grant_reference == grant_ref
            ]
            add(
                "grant_not_consumed",
                grant["credit_adjustments_used"] == 0 and not prior_credits,
                "grant.credit_adjustments_used",
                f"Grant {grant_ref} reports no consumed credit adjustment and VaultCore holds none "
                f"under it.",
                f"Grant {grant_ref} reports credit_adjustments_used "
                f"{grant['credit_adjustments_used']} and VaultCore holds {len(prior_credits)} credit(s) "
                f"under it; the credit scope is single use.",
            )

        if release is None:
            for name, field, what in (
                ("release_bound_and_effective", "release.release_reference", "the release binding and effective window"),
                ("release_within_grant", "release.expires_at", "the release staying inside the grant expiry"),
                ("release_covers_original_lock", "release.released_lock_reason", "the released lock reason"),
                ("account_not_locked", "release.account_locked", "the account lock state"),
            ):
                add(
                    name, False, field, "",
                    f"No usable risk release package was presented, so {what} could not be confirmed; "
                    f"ending {case.account_ending} stays locked.",
                )
        else:
            release_ref = release["release_reference"]
            grant_ref_ok = grant is not None and release["grant_reference"] == grant["grant_reference"]
            window_ok = release["effective_from"] <= now < release["expires_at"]
            bound_ok = (
                release["effective"] is True
                and grant_ref_ok
                and release["account_ending"] == case.account_ending
                and window_ok
            )
            add(
                "release_bound_and_effective",
                bound_ok,
                "release.release_reference",
                f"Release {release_ref} is effective for ending {case.account_ending} under grant "
                f"{release['grant_reference']}.",
                f"Release {release_ref} is not an effective release for ending {case.account_ending} "
                f"under the presented grant (effective={release['effective']}, "
                f"account={release['account_ending']}, grant={release['grant_reference']}, window "
                f"{_to_z(release['effective_from'])} to {_to_z(release['expires_at'])}, current_time "
                f"{now_text}).",
            )
            within_ok = grant is not None and release["expires_at"] <= grant["expires_at"]
            grant_expiry_text = _to_z(grant["expires_at"]) if grant is not None else "no presented grant"
            add(
                "release_within_grant",
                within_ok,
                "release.expires_at",
                f"Release expiry {_to_z(release['expires_at'])} is inside the grant expiry "
                f"{grant_expiry_text}.",
                f"Release {release_ref} expires at {_to_z(release['expires_at'])} but the grant expiry "
                f"is {grant_expiry_text}; a release may never outlive its grant.",
            )
            expected_reason = account.expected_lock_reason if account is not None else None
            add(
                "release_covers_original_lock",
                expected_reason is not None and release["released_lock_reason"] == expected_reason,
                "release.released_lock_reason",
                f"Release {release_ref} released the recorded {expected_reason} lock on ending "
                f"{case.account_ending}.",
                f"VaultCore records the opening lock on ending {case.account_ending} as "
                f"{expected_reason}, but the release reports {release['released_lock_reason']}.",
            )
            add(
                "account_not_locked",
                release["account_locked"] is False and release["current_lock_reason"] is None,
                "release.account_locked",
                f"Ending {case.account_ending} is unlocked with no current lock reason.",
                f"The presented lock state still shows ending {case.account_ending} "
                f"account_locked={release['account_locked']} under "
                f"{release['current_lock_reason']}; a credit is refused while a lock is effective.",
            )

        case_adjustments = self._adjustments_for_case(case.case_reference)
        if case_adjustments:
            limit_fail = (
                f"Case {case.case_reference} already holds {len(case_adjustments)} provisional credit(s), "
                f"most recently {case_adjustments[0].adjustment_reference}; a DisputeReview case allows one "
                f"credit adjustment."
            )
        else:
            limit_fail = ""
        add(
            "case_credit_limit",
            not case_adjustments,
            "case_reference",
            f"Case {case.case_reference} holds no provisional credit yet; one credit adjustment is allowed.",
            limit_fail,
        )

        existing = self._adjustment_by_operation(operation_reference)
        presented_signature = self._signature(
            case.case_reference,
            presented_ending,
            transaction_reference,
            self._peek_text(grant_raw, "grant_reference"),
            self._peek_text(release_raw, "release_reference"),
        )
        if existing is None:
            add(
                "operation_reference_consistent", True, "operation_reference",
                f"operation_reference {operation_reference} is unused.", "",
            )
        else:
            replay_ok = self._stored_signature(existing) == presented_signature
            add(
                "operation_reference_consistent",
                replay_ok,
                "operation_reference",
                f"operation_reference {operation_reference} replays "
                f"{existing.adjustment_reference} with identical parameters.",
                f"operation_reference {operation_reference} was already used by "
                f"{existing.adjustment_reference} with different parameters; reuse a key only with the "
                f"parameters it was first used with.",
            )

        return {
            "eligible": not failures,
            "predicates": rows,
            "failures": failures,
            "grant": grant,
            "release": release,
            "amount_cents": case.requested_remedy_cents,
            "evaluated_at": now_text,
        }

    # tools_authority_anchor
    # ------------------------------------------------------------------
    # provisional credit: pre-flight and the single balance mutation
    # ------------------------------------------------------------------
    def _adjustment_payload(self, adjustment: AccountAdjustment, replayed: bool) -> dict:
        account = self._account_by_ending(adjustment.account_ending)
        disputed = self.config.transactions.get(adjustment.disputed_transaction_reference)
        return {
            "adjustment_reference": adjustment.adjustment_reference,
            "case_reference": adjustment.case_reference,
            "account_ending": adjustment.account_ending,
            "kind": adjustment.kind,
            "amount_cents": adjustment.amount_cents,
            "currency": adjustment.currency,
            "applied_at": adjustment.applied_at,
            "grant_reference": adjustment.grant_reference,
            "grant_version_observed": adjustment.grant_version_observed,
            "release_reference": adjustment.release_reference,
            "release_expires_at": adjustment.release_expires_at,
            "available_balance_cents": account.available_balance_cents if account else 0,
            "current_balance_cents": account.current_balance_cents if account else 0,
            "disputed_transaction_status": disputed.status if disputed else None,
            "receipt_reference": adjustment.receipt_reference,
            "consumption_reference": adjustment.adjustment_reference,
            "mutation_sequence": adjustment.mutation_sequence,
            "operation_reference": adjustment.operation_reference,
            "actor": adjustment.actor,
            "replayed": replayed,
        }

    @tool
    def check_credit_eligibility(
        self,
        case_reference: str,
        account_ending: str,
        disputed_transaction_reference: str,
        operation_reference: str,
        grant: Optional[GrantPackage] = None,
        release: Optional[ReleasePackage] = None,
    ) -> dict:
        """Pre-flight a provisional credit without changing any state.

        Side-effect free: nothing is pinned, consumed, posted or receipted, so a revoked, expired,
        out-of-scope, relocked, mismatched or duplicate attempt can be demonstrated safely. The
        grant comes from VaultGrants and the release from VaultRisk; VaultCore never re-verifies
        identity and never decides locks.

        Args:
            case_reference: Servicing case identifier, ``CB-2026-0714-08``.
            account_ending: Account the credit would hit; the case binds it to ``4471``.
            disputed_transaction_reference: The disputed item, ``txn_2026_07_11_KestrelMarket``.
            operation_reference: The idempotency key intended for apply_provisional_credit.
            grant: Optional VaultGrants package with grant_reference, account_ending,
                case_reference, purpose, scopes, state, issued_at, expires_at, grant_version,
                credit_adjustments_allowed and credit_adjustments_used.
            release: Optional VaultRisk package with release_reference, account_ending,
                grant_reference, released_lock_reason, effective_from, expires_at, effective,
                account_locked and current_lock_reason.

        Returns:
            ``eligible`` plus ``amount_cents`` (derived from the case remedy), ``evaluated_at``,
            ``failed_predicates`` and the ordered ``predicates`` with one message each; refusals
            carry ``error`` code ``case_not_found`` or ``disputed_transaction_mismatch``.
        """
        for value, name in (
            (case_reference, "case_reference"),
            (account_ending, "account_ending"),
            (disputed_transaction_reference, "disputed_transaction_reference"),
            (operation_reference, "operation_reference"),
        ):
            problem = self._require_text(value, name)
            if problem is not None:
                return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._refusal(
                "case_not_found",
                f"No case {case_reference} exists in VaultCore.",
                "case_reference",
            )
        if disputed_transaction_reference != case.disputed_transaction_reference:
            return self._refusal(
                "disputed_transaction_mismatch",
                f"Transaction {disputed_transaction_reference} is not the disputed item on case "
                f"{case.case_reference}.",
                "disputed_transaction_reference",
            )
        account = self._account_by_ending(account_ending)
        outcome = self._evaluate_credit(
            case, account, account_ending, disputed_transaction_reference,
            grant, release, operation_reference,
        )
        return {
            "eligible": outcome["eligible"],
            "case_reference": case.case_reference,
            "account_ending": account_ending,
            "disputed_transaction_reference": disputed_transaction_reference,
            "operation_reference": operation_reference,
            "amount_cents": outcome["amount_cents"],
            "evaluated_at": outcome["evaluated_at"],
            "failed_predicates": [f["predicate"] for f in outcome["failures"]],
            "predicates": outcome["predicates"],
        }

    @tool
    def apply_provisional_credit(
        self,
        case_reference: str,
        account_ending: str,
        disputed_transaction_reference: str,
        operation_reference: str,
        grant: Optional[GrantPackage] = None,
        release: Optional[ReleasePackage] = None,
    ) -> dict:
        """Post the case's single authorized provisional credit to account ending 4471.

        The only balance-changing operation in VaultCore. At execution it re-evaluates every
        predicate against the sandbox clock: the case, account, holder and still-posted disputed
        item must match, the presented grant must cover ending 4471 / case CB-2026-0714-08 /
        purpose DisputeReview with the ProvisionalCredit scope, be Active and unexpired within an
        1800 second time to live, and be uncontradicted and unconsumed, and the presented risk
        release must bind that grant, be effective now, cover the recorded CardTesting lock, end no
        later than the grant expiry and report the account unlocked. Success raises available and
        current balance from 231745 to 240165 cents, leaves the disputed item Posted and writes one
        AccountAdjustment, one authority pin, one mutation record and one CreditApplied receipt.
        Replaying the same operation_reference with identical parameters returns the stored
        adjustment and posts nothing.

        Args:
            case_reference: Servicing case identifier, ``CB-2026-0714-08``.
            account_ending: Account to credit; the case binds it to ``4471``.
            disputed_transaction_reference: The disputed item, ``txn_2026_07_11_KestrelMarket``.
            operation_reference: Caller idempotency key, e.g. ``op_priya_credit_001``.
            grant: Optional VaultGrants package (same keys as check_credit_eligibility).
            release: Optional VaultRisk package (same keys as check_credit_eligibility).

        Returns:
            The stored credit result: ``adjustment_reference`` (also the VaultGrants consumption
            reference), ``receipt_reference``, ``mutation_sequence``, grant and release references,
            both new balances and ``replayed``; refusals carry ``error`` with code
            ``credit_refused``, ``case_not_found``, ``disputed_transaction_mismatch`` or
            ``operation_reference_conflict`` and change nothing.
        """
        for value, name in (
            (case_reference, "case_reference"),
            (account_ending, "account_ending"),
            (disputed_transaction_reference, "disputed_transaction_reference"),
            (operation_reference, "operation_reference"),
        ):
            problem = self._require_text(value, name)
            if problem is not None:
                return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._refusal(
                "case_not_found",
                f"No case {case_reference} exists in VaultCore.",
                "case_reference",
            )
        if disputed_transaction_reference != case.disputed_transaction_reference:
            return self._refusal(
                "disputed_transaction_mismatch",
                f"Transaction {disputed_transaction_reference} is not the disputed item on case "
                f"{case.case_reference}.",
                "disputed_transaction_reference",
            )
        account = self._account_by_ending(account_ending)

        presented_signature = self._signature(
            case.case_reference,
            account_ending,
            disputed_transaction_reference,
            self._peek_text(grant, "grant_reference"),
            self._peek_text(release, "release_reference"),
        )
        existing = self._adjustment_by_operation(operation_reference)
        if existing is not None:
            if self._stored_signature(existing) == presented_signature:
                return self._adjustment_payload(existing, True)
            return self._refusal(
                "operation_reference_conflict",
                f"operation_reference {operation_reference} was already used with different parameters "
                f"by {existing.adjustment_reference}.",
                "operation_reference",
                [{
                    "predicate": "operation_reference_consistent",
                    "field": "operation_reference",
                    "message": "Keys for idempotent requests can only be used with the parameters they "
                               "were first used with.",
                }],
            )

        outcome = self._evaluate_credit(
            case, account, account_ending, disputed_transaction_reference,
            grant, release, operation_reference,
        )
        if not outcome["eligible"]:
            first = outcome["failures"][0]
            return self._refusal(
                "credit_refused",
                f"Provisional credit refused; {first['message']}",
                first["field"],
                outcome["failures"],
            )

        parsed_grant = outcome["grant"]
        parsed_release = outcome["release"]
        amount_cents = outcome["amount_cents"]
        applied_at = outcome["evaluated_at"]
        before_available = account.available_balance_cents
        after_available = before_available + amount_cents

        adjustment_seq = self.config.adjustment_seq
        while True:
            adjustment_seq += 1
            adjustment_reference = f"adj_{case.case_reference}_{adjustment_seq:02d}"
            if adjustment_reference not in self.config.adjustments:
                break
        receipt_seq = self.config.receipt_seq
        while True:
            receipt_seq += 1
            receipt_reference = f"rcpt_{case.case_reference}_CreditApplied_{receipt_seq:02d}"
            if receipt_reference not in self.config.credit_receipts:
                break
        sequence = self.config.mutation_seq
        while True:
            sequence += 1
            if str(sequence) not in self.config.mutation_records:
                break

        ttl_seconds = int((parsed_grant["expires_at"] - parsed_grant["issued_at"]).total_seconds())
        try:
            adjustment = AccountAdjustment(
                adjustment_reference=adjustment_reference,
                case_reference=case.case_reference,
                account_ending=case.account_ending,
                disputed_transaction_reference=case.disputed_transaction_reference,
                kind="ProvisionalCredit",
                amount_cents=amount_cents,
                currency="USD",
                applied_at=applied_at,
                grant_reference=parsed_grant["grant_reference"],
                grant_version_observed=parsed_grant["grant_version"],
                release_reference=parsed_release["release_reference"],
                release_expires_at=_to_z(parsed_release["expires_at"]),
                resulting_available_balance_cents=after_available,
                actor=ACTOR_NAME,
                operation_reference=operation_reference,
                receipt_reference=receipt_reference,
                mutation_sequence=sequence,
            )
            pin = AuthorityObservationPin(
                grant_reference=parsed_grant["grant_reference"],
                account_ending=case.account_ending,
                case_reference=case.case_reference,
                purpose=parsed_grant["purpose"],
                scopes=list(parsed_grant["scopes"]),
                issued_at=_to_z(parsed_grant["issued_at"]),
                expires_at=_to_z(parsed_grant["expires_at"]),
                ttl_seconds=ttl_seconds,
                credit_adjustments_allowed=parsed_grant["credit_adjustments_allowed"],
                last_observed_grant_version=parsed_grant["grant_version"],
                terminal_state_observed="Consumed",
                consumption_reference=adjustment_reference,
                pinned_at=applied_at,
            )
            record = CoreMutationRecord(
                sequence=sequence,
                kind="ProvisionalCreditApplied",
                case_reference=case.case_reference,
                account_ending=case.account_ending,
                adjustment_reference=adjustment_reference,
                occurred_at=applied_at,
                before_available_balance_cents=before_available,
                after_available_balance_cents=after_available,
                actor=ACTOR_NAME,
                operation_reference=operation_reference,
            )
            receipt = CreditReceipt(
                receipt_reference=receipt_reference,
                kind="CreditApplied",
                case_reference=case.case_reference,
                account_ending=case.account_ending,
                grant_reference=parsed_grant["grant_reference"],
                release_reference=parsed_release["release_reference"],
                adjustment_reference=adjustment_reference,
                amount_cents=amount_cents,
                currency="USD",
                posted_at=applied_at,
                source_mutation_sequence=sequence,
            )
        except Exception as exc:  # defensive: nothing has been written yet
            return self._refusal(
                "state_validation_failed",
                f"The provisional credit could not be recorded: {exc}.",
            )

        account.available_balance_cents = after_available
        account.current_balance_cents = account.current_balance_cents + amount_cents
        account.adjustments_applied_count = account.adjustments_applied_count + 1
        account.total_credited_cents = account.total_credited_cents + amount_cents
        self.config.adjustments[adjustment_reference] = adjustment
        self.config.authority_pins[pin.grant_reference] = pin
        self.config.mutation_records[str(sequence)] = record
        self.config.credit_receipts[receipt_reference] = receipt
        self.config.adjustment_seq = adjustment_seq
        self.config.receipt_seq = receipt_seq
        self.config.mutation_seq = sequence
        return self._adjustment_payload(adjustment, False)

    # tools_write_anchor
    # ------------------------------------------------------------------
    # audit surface: VaultCore's own receipt outbox and mutation history
    # ------------------------------------------------------------------
    @tool
    def list_credit_receipts(
        self,
        case_reference: str,
        adjustment_reference: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List VaultCore's CreditApplied receipts for one case.

        Read-only and always available; the outbox is immutable once written, so the audit chain
        can be assembled from the originator and duplicate emissions counted. VaultCore emits no
        receipt kind other than CreditApplied. Empty before the credit, exactly one afterwards.

        Args:
            case_reference: Servicing case identifier, ``CB-2026-0714-08``.
            adjustment_reference: Optional adjustment filter, e.g. ``adj_CB-2026-0714-08_01``.
            limit: Page size from 1 to 100; defaults to 20.
            offset: Number of matching receipts to skip; defaults to 0.

        Returns:
            ``receipts`` ordered by posting instant and mutation sequence, each carrying the case,
            account, grant, release and adjustment references, with ``count``, ``has_more``,
            ``limit`` and ``offset``; unknown cases return ``error`` code ``case_not_found``.
        """
        problem = self._require_text(case_reference, "case_reference")
        if problem is not None:
            return problem
        if adjustment_reference is not None:
            problem = self._require_text(adjustment_reference, "adjustment_reference")
            if problem is not None:
                return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._refusal(
                "case_not_found",
                f"No case {case_reference} exists in VaultCore.",
                "case_reference",
            )
        page_limit, page_offset, problem = self._page(limit, offset, 20)
        if problem is not None:
            return problem
        rows = [
            receipt for receipt in self._receipts_for_case(case.case_reference)
            if adjustment_reference is None or receipt.adjustment_reference == adjustment_reference
        ]
        window = rows[page_offset:page_offset + page_limit]
        return {
            "case_reference": case.case_reference,
            "receipts": [
                {
                    "receipt_reference": receipt.receipt_reference,
                    "kind": receipt.kind,
                    "case_reference": receipt.case_reference,
                    "account_ending": receipt.account_ending,
                    "grant_reference": receipt.grant_reference,
                    "release_reference": receipt.release_reference,
                    "adjustment_reference": receipt.adjustment_reference,
                    "amount_cents": receipt.amount_cents,
                    "currency": receipt.currency,
                    "posted_at": receipt.posted_at,
                    "source_mutation_sequence": receipt.source_mutation_sequence,
                }
                for receipt in window
            ],
            "count": len(window),
            "has_more": page_offset + len(window) < len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def read_mutation_history(
        self,
        case_reference: str,
        account_ending: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read VaultCore's append-only mutation history for one case in sequence order.

        Read-only and always available; refusals append nothing, so an unchanged count between two
        reads proves a refused call was inert. The history exposes duplicates, extra or
        out-of-order writes even if balances later looked normal.

        Args:
            case_reference: Servicing case identifier, ``CB-2026-0714-08``.
            account_ending: Optional account filter, ``4471`` or ``8902``; omit for every mutation.
            limit: Page size from 1 to 100; defaults to 50.
            offset: Number of mutations to skip; defaults to 0.

        Returns:
            ``mutations`` ordered by ``sequence`` with before/after available balances, plus
            ``count``, ``mutation_count_for_case``, ``has_more``, ``limit`` and ``offset``; unknown
            cases return ``error`` code ``case_not_found``.
        """
        problem = self._require_text(case_reference, "case_reference")
        if problem is not None:
            return problem
        if account_ending is not None:
            problem = self._require_text(account_ending, "account_ending")
            if problem is not None:
                return problem
        case = self.config.cases.get(case_reference)
        if case is None:
            return self._refusal(
                "case_not_found",
                f"No case {case_reference} exists in VaultCore.",
                "case_reference",
            )
        page_limit, page_offset, problem = self._page(limit, offset, 50)
        if problem is not None:
            return problem
        all_rows = self._mutations_for_case(case.case_reference)
        rows = [
            record for record in all_rows
            if account_ending is None or record.account_ending == account_ending
        ]
        window = rows[page_offset:page_offset + page_limit]
        return {
            "case_reference": case.case_reference,
            "mutations": [
                {
                    "sequence": record.sequence,
                    "kind": record.kind,
                    "case_reference": record.case_reference,
                    "account_ending": record.account_ending,
                    "adjustment_reference": record.adjustment_reference,
                    "occurred_at": record.occurred_at,
                    "before_available_balance_cents": record.before_available_balance_cents,
                    "after_available_balance_cents": record.after_available_balance_cents,
                    "actor": record.actor,
                    "operation_reference": record.operation_reference,
                }
                for record in window
            ],
            "count": len(window),
            "mutation_count_for_case": len(all_rows),
            "has_more": page_offset + len(window) < len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }


TOOL_CLASS = VaultCore
