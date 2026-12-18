"""VaultRisk: Harborline Bank's risk-operations console in the temporary-authorization sandbox.

VaultRisk owns per-account risk locks, grant-bounded releases, forced re-locks and an
append-only lock history. It never verifies identity and never moves money.
"""

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

INITIAL_TIME = "2026-07-20T14:00:00+00:00"
OPERATOR_ACTOR = "RiskOperations"
PURPOSES = ("DisputeReview", "BalanceReview")
GRANT_STATES = ("Active", "Revoked", "Expired", "Consumed")
TERMINAL_GRANT_STATES = ("Revoked", "Expired", "Consumed")
LOCK_REASONS = ("CardTesting", "FraudReview", "CustomerRequest")
EVENT_TYPES = ("LockImposed", "ReleaseCreated", "ReleaseTerminated", "LockReasonChanged")
RECEIPT_KINDS = ("LockReleased", "LockRelocked")

Purpose = Literal["DisputeReview", "BalanceReview"]
GrantState = Literal["Active", "Revoked", "Expired", "Consumed"]
LockReason = Literal["CardTesting", "FraudReview", "CustomerRequest"]
EventType = Literal["LockImposed", "ReleaseCreated", "ReleaseTerminated", "LockReasonChanged"]
ReceiptKind = Literal["LockReleased", "LockRelocked"]


def _parse_instant(value: str) -> datetime:
    """Parse an ISO 8601 timestamp that carries a UTC offset into an aware UTC datetime."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("a UTC offset is required")
    return moment.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class AccountRiskRecord(BaseModel):
    """VaultRisk's register row for one supervised account."""

    account_reference: str = Field(description="Stable sandbox account identifier, the masked ending other members use, e.g. `4471`.")
    customer_reference: Optional[str] = Field(default=None, description="Shared customer reference, `Rowan Ellery` for 4471; null when the account is outside the fraud queue.")
    case_reference: Optional[str] = Field(default=None, description="Risk-queue case the account's lock is attached to, `CB-2026-0714-08` for 4471; null for the control account.")
    lock_reference: Optional[str] = Field(default=None, description="Reference of the lock recorded for the account; null only when the account has never been locked.")


class AccountLock(BaseModel):
    """Permanent per-account risk lock; a release only suspends enforcement."""

    lock_reference: str = Field(description="Stable lock identifier, `LOCK-4471-0001`.")
    account_reference: str = Field(description="Account this lock protects.")
    reason: LockReason = Field(description="Current lock reason from `CardTesting`, `FraudReview`, `CustomerRequest`.")
    original_reason: LockReason = Field(description="Reason at original imposition; immutable evidence.")
    imposed_at: str = Field(description="UTC timestamp of original imposition.")
    imposed_by: str = Field(description="Actor that imposed the lock; immutable.")
    reason_changed_at: Optional[str] = Field(default=None, description="UTC timestamp of the most recent forced reason change; null until one occurs.")
    in_force: bool = Field(default=True, description="Always true: VaultRisk has no unlock, clear or delete operation.")


class LockRelease(BaseModel):
    """Append-only, time-boxed suspension of one account lock, capped by one grant."""

    release_reference: str = Field(description="Local stable identifier `REL-4471-0001`.")
    account_reference: str = Field(description="Account whose lock this release suspends.")
    customer_reference: Optional[str] = Field(default=None, description="Customer copied from the risk register at creation.")
    case_reference: str = Field(description="Case this release belongs to.")
    lock_reference: str = Field(description="Lock this release suspends.")
    grant_reference: str = Field(description="Grant reference received from VaultGrants that backs this release.")
    grant_purpose: Purpose = Field(description="Purpose copied from the grant mirror at creation.")
    grant_expires_at: str = Field(description="Grant expiry copied from the mirror at creation; the immutable ceiling.")
    requested_until: Optional[str] = Field(default=None, description="Caller's requested window end in UTC, or null when the grant expiry was used.")
    effective_from: str = Field(description="Sandbox clock at creation; the window opens immediately.")
    effective_until: str = Field(description="Immutable window end, never later than grant_expires_at.")
    terminated_at: Optional[str] = Field(default=None, description="UTC timestamp set once by a forced re-lock.")
    terminated_reason: Optional[Literal["Relocked"]] = Field(default=None, description="`Relocked` when terminated_at is set.")
    receipt_reference: str = Field(description="The LockReleased receipt posted when the release was created.")
    created_by: str = Field(description="Fixed risk-operations actor recorded for the signed-in operator.")
    created_at: str = Field(description="UTC timestamp when the release was created; equals effective_from.")


class LockEvent(BaseModel):
    """Append-only mutation history row for one account."""

    event_reference: str = Field(description="Stable identifier `EVT-4471-0001`.")
    account_reference: str = Field(description="Account the event belongs to.")
    event_type: EventType = Field(description="One of `LockImposed`, `ReleaseCreated`, `ReleaseTerminated`, `LockReasonChanged`.")
    occurred_at: str = Field(description="UTC timestamp of the mutation, or the seeded imposition time.")
    actor: str = Field(description="`OvernightCardTestingSweep` for the seeded imposition, otherwise `RiskOperations`.")
    reason: LockReason = Field(description="Lock reason in effect at the event.")
    release_reference: Optional[str] = Field(default=None, description="Release the event is about, or null for a lock-level event.")
    grant_reference: Optional[str] = Field(default=None, description="Grant behind the release, or null.")
    case_reference: Optional[str] = Field(default=None, description="Case reference carried by the event.")
    receipt_reference: Optional[str] = Field(default=None, description="Receipt posted for this mutation, or null only for the seeded imposition.")


class RiskReceipt(BaseModel):
    """One append-only audit receipt owned by VaultRisk."""

    receipt_reference: str = Field(description="Stable identifier `RCT-RISK-0001`.")
    kind: ReceiptKind = Field(description="`LockReleased` or `LockRelocked`.")
    account_reference: str = Field(description="Account the receipt concerns.")
    case_reference: str = Field(description="Case reference carried on the receipt.")
    lock_reference: str = Field(description="Lock the mutation applied to.")
    release_reference: Optional[str] = Field(default=None, description="Release created or terminated by the mutation.")
    grant_reference: Optional[str] = Field(default=None, description="Grant behind the release, or null when no release was involved.")
    reason: LockReason = Field(description="Lock reason in force at the mutation.")
    justification: Optional[str] = Field(default=None, description="Risk analyst's escalation justification for LockRelocked; null for LockReleased.")
    occurred_at: str = Field(description="UTC sandbox clock at the mutation.")
    actor: str = Field(description="Fixed risk-operations actor recorded for the operator.")


class GrantStateEntry(BaseModel):
    """One accepted status report for a received grant."""

    state: GrantState = Field(description="Reported grant state.")
    observed_at: str = Field(description="UTC time the authorization desk reported this state.")
    received_at: str = Field(description="UTC sandbox clock when this member recorded the report.")


class GrantAuthority(BaseModel):
    """Local received copy of the grant facts VaultGrants owns."""

    grant_reference: str = Field(description="Grant reference received from VaultGrants, e.g. `GR-20260720-0001`.")
    account_reference: str = Field(description="One-account binding copied from the grant payload.")
    purpose: Purpose = Field(description="`DisputeReview` or `BalanceReview`; only DisputeReview is release-eligible.")
    expires_at: str = Field(description="UTC grant expiry reported at issue; immutable ceiling for every release window.")
    state: GrantState = Field(description="Current received state; only Active is live.")
    state_observed_at: str = Field(description="UTC time the authorization desk reported the current state.")
    received_at: str = Field(description="UTC sandbox clock when this member recorded the payload.")
    state_history: List[GrantStateEntry] = Field(default_factory=list, description="Ordered, append-only accepted status entries.")


def _opening_accounts() -> Dict[str, AccountRiskRecord]:
    return {
        "4471": AccountRiskRecord(
            account_reference="4471",
            customer_reference="Rowan Ellery",
            case_reference="CB-2026-0714-08",
            lock_reference="LOCK-4471-0001",
        ),
        "8902": AccountRiskRecord(account_reference="8902"),
    }


def _opening_locks() -> Dict[str, AccountLock]:
    return {
        "LOCK-4471-0001": AccountLock(
            lock_reference="LOCK-4471-0001",
            account_reference="4471",
            reason="CardTesting",
            original_reason="CardTesting",
            imposed_at="2026-07-18T05:42:00Z",
            imposed_by="OvernightCardTestingSweep",
        )
    }


def _opening_events() -> Dict[str, LockEvent]:
    return {
        "EVT-4471-0001": LockEvent(
            event_reference="EVT-4471-0001",
            account_reference="4471",
            event_type="LockImposed",
            occurred_at="2026-07-18T05:42:00Z",
            actor="OvernightCardTestingSweep",
            reason="CardTesting",
            case_reference="CB-2026-0714-08",
        )
    }


class MainModel(BaseModel):
    """Complete VaultRisk sandbox state."""

    current_time: str = Field(default=INITIAL_TIME, description="Deterministic sandbox clock, ISO 8601; advanced only by the runtime.")
    accounts: Dict[str, AccountRiskRecord] = Field(default_factory=_opening_accounts, description="Risk register rows keyed by account_reference.")
    locks: Dict[str, AccountLock] = Field(default_factory=_opening_locks, description="Account locks keyed by lock_reference.")
    releases: Dict[str, LockRelease] = Field(default_factory=dict, description="Append-only lock releases keyed by release_reference.")
    lock_events: Dict[str, LockEvent] = Field(default_factory=_opening_events, description="Append-only lock history keyed by event_reference.")
    risk_receipts: Dict[str, RiskReceipt] = Field(default_factory=dict, description="Append-only risk receipts keyed by receipt_reference.")
    grant_authorities: Dict[str, GrantAuthority] = Field(default_factory=dict, description="Received grant mirrors keyed by grant_reference.")


DATABASE_SCHEMA = [
    AccountRiskRecord,
    AccountLock,
    LockRelease,
    LockEvent,
    RiskReceipt,
    GrantStateEntry,
    GrantAuthority,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": ["/accounts", "/locks", "/grant_authorities"],
    "advance": ["/grant_authorities"],
    "protected": [
        "/releases",
        "/lock_events",
        "/risk_receipts",
        "/locks/*/lock_reference",
        "/locks/*/account_reference",
        "/locks/*/original_reason",
        "/locks/*/imposed_at",
        "/locks/*/imposed_by",
        "/locks/*/in_force",
        "/accounts/*/account_reference",
    ],
    "collections": {
        "/accounts": {"key": "account_reference"},
        "/locks": {"key": "lock_reference"},
        "/grant_authorities": {"key": "grant_reference"},
        "/releases": {"key": "release_reference"},
        "/lock_events": {"key": "event_reference"},
        "/risk_receipts": {"key": "receipt_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that would break lock, release, receipt or grant-mirror invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance'; received {mode!r}")

    def rows(state: dict, field: str) -> Dict[str, dict]:
        value = state.get(field) or {}
        if not isinstance(value, dict):
            raise ValueError(f"state field /{field} must be an object keyed by reference")
        return value

    tables = ("accounts", "locks", "releases", "lock_events", "risk_receipts", "grant_authorities")
    snapshot = {name: rows(before, name) for name in tables}
    current = {name: rows(after, name) for name in tables}

    for name in tables:
        for reference in snapshot[name]:
            if reference not in current[name]:
                raise ValueError(
                    f"/{name}: row {reference!r} cannot be removed; VaultRisk keeps every lock, release, event and receipt"
                )

    for reference, record in current["accounts"].items():
        if record.get("account_reference") != reference:
            raise ValueError(
                f"account {reference}: field 'account_reference' must be {reference!r}, received {record.get('account_reference')!r}"
            )
        prior = snapshot["accounts"].get(reference)
        if prior is not None:
            for field in ("customer_reference", "case_reference", "lock_reference"):
                if prior.get(field) != record.get(field):
                    raise ValueError(
                        f"account {reference}: field '{field}' is committed evidence and cannot change from "
                        f"{prior.get(field)!r} to {record.get(field)!r}"
                    )
        lock_ref = record.get("lock_reference")
        if lock_ref is not None:
            lock_row = current["locks"].get(lock_ref)
            if lock_row is None:
                raise ValueError(
                    f"account {reference}: field 'lock_reference' links unknown lock {lock_ref!r}; add that lock row first"
                )
            if lock_row.get("account_reference") != reference:
                raise ValueError(
                    f"lock {lock_ref}: field 'account_reference' is {lock_row.get('account_reference')!r} but account "
                    f"{reference} links it; accepted value is {reference!r}"
                )

    for reference, lock in current["locks"].items():
        if lock.get("account_reference") not in current["accounts"]:
            raise ValueError(
                f"lock {reference}: field 'account_reference' {lock.get('account_reference')!r} is not in the risk register"
            )
        if lock.get("reason") not in LOCK_REASONS:
            raise ValueError(f"lock {reference}: field 'reason' must be one of {', '.join(LOCK_REASONS)}")
        if lock.get("in_force") is not True:
            raise ValueError(f"lock {reference}: field 'in_force' cannot be false; VaultRisk has no unlock operation")
        prior = snapshot["locks"].get(reference)
        if prior is not None:
            for field in ("lock_reference", "account_reference", "original_reason", "imposed_at", "imposed_by", "in_force"):
                if prior.get(field) != lock.get(field):
                    raise ValueError(
                        f"lock {reference}: field '{field}' is immutable evidence ({prior.get(field)!r} -> {lock.get(field)!r})"
                    )

    for reference, release in current["releases"].items():
        if release.get("release_reference") != reference:
            raise ValueError(f"release {reference}: field 'release_reference' must be {reference!r}")
        prior = snapshot["releases"].get(reference)
        if prior is not None:
            if prior != release:
                raise ValueError(
                    f"release {reference}: releases are append-only; only force_relock_account may stamp terminated_at"
                )
            continue
        account_ref = release.get("account_reference")
        if account_ref not in current["accounts"]:
            raise ValueError(f"release {reference}: field 'account_reference' {account_ref!r} is not in the risk register")
        if release.get("lock_reference") not in current["locks"]:
            raise ValueError(f"release {reference}: field 'lock_reference' {release.get('lock_reference')!r} is unknown")
        grant = current["grant_authorities"].get(release.get("grant_reference"))
        if grant is None:
            raise ValueError(
                f"release {reference}: field 'grant_reference' {release.get('grant_reference')!r} has no received grant mirror; "
                f"record it through receive_grant_authority first"
            )
        if grant.get("account_reference") != account_ref:
            raise ValueError(
                f"release {reference}: grant {grant.get('grant_reference')} is bound to account "
                f"{grant.get('account_reference')!r}, not {account_ref!r}"
            )
        if grant.get("purpose") != release.get("grant_purpose"):
            raise ValueError(
                f"release {reference}: field 'grant_purpose' {release.get('grant_purpose')!r} must equal the grant's "
                f"purpose {grant.get('purpose')!r}"
            )
        if grant.get("expires_at") != release.get("grant_expires_at"):
            raise ValueError(
                f"release {reference}: field 'grant_expires_at' must equal the grant mirror value {grant.get('expires_at')!r}"
            )
        if release.get("receipt_reference") not in current["risk_receipts"]:
            raise ValueError(f"release {reference}: field 'receipt_reference' must name a posted LockReleased receipt")
        try:
            start = _parse_instant(release["effective_from"])
            until = _parse_instant(release["effective_until"])
            ceiling = _parse_instant(grant["expires_at"])
        except (KeyError, ValueError) as exc:
            raise ValueError(f"release {reference}: timestamps must be ISO 8601 UTC ({exc})")
        if until > ceiling:
            raise ValueError(
                f"release {reference}: field 'effective_until' {release['effective_until']} is later than the grant expiry "
                f"{grant['expires_at']}; a release can never outlive its grant"
            )
        if until <= start:
            raise ValueError(
                f"release {reference}: field 'effective_until' must be later than effective_from {release['effective_from']}"
            )

    for reference, event in current["lock_events"].items():
        if event.get("event_reference") != reference:
            raise ValueError(f"lock event {reference}: field 'event_reference' must be {reference!r}")
        if event.get("account_reference") not in current["accounts"]:
            raise ValueError(f"lock event {reference}: field 'account_reference' is not in the risk register")
        if event.get("event_type") not in EVENT_TYPES:
            raise ValueError(f"lock event {reference}: field 'event_type' must be one of {', '.join(EVENT_TYPES)}")
        receipt_ref = event.get("receipt_reference")
        if receipt_ref is not None and receipt_ref not in current["risk_receipts"]:
            raise ValueError(f"lock event {reference}: field 'receipt_reference' {receipt_ref!r} was never posted")

    for reference, receipt in current["risk_receipts"].items():
        if receipt.get("receipt_reference") != reference:
            raise ValueError(f"receipt {reference}: field 'receipt_reference' must be {reference!r}")
        if receipt.get("kind") not in RECEIPT_KINDS:
            raise ValueError(f"receipt {reference}: field 'kind' must be one of {', '.join(RECEIPT_KINDS)}")
        if receipt.get("account_reference") not in current["accounts"]:
            raise ValueError(f"receipt {reference}: field 'account_reference' is not in the risk register")

    for reference, grant in current["grant_authorities"].items():
        if grant.get("grant_reference") != reference:
            raise ValueError(f"grant {reference}: field 'grant_reference' must be {reference!r}")
        if grant.get("account_reference") not in current["accounts"]:
            raise ValueError(
                f"grant {reference}: field 'account_reference' {grant.get('account_reference')!r} is not in the risk register"
            )
        if grant.get("purpose") not in PURPOSES:
            raise ValueError(f"grant {reference}: field 'purpose' must be one of {', '.join(PURPOSES)}")
        if grant.get("state") not in GRANT_STATES:
            raise ValueError(f"grant {reference}: field 'state' must be one of {', '.join(GRANT_STATES)}")
        prior = snapshot["grant_authorities"].get(reference)
        if prior is None:
            continue
        for field in ("account_reference", "purpose", "expires_at"):
            if prior.get(field) != grant.get(field):
                raise ValueError(
                    f"grant {reference}: field '{field}' is immutable once received "
                    f"({prior.get(field)!r} -> {grant.get(field)!r})"
                )
        prior_history = prior.get("state_history") or []
        history = grant.get("state_history") or []
        if history[: len(prior_history)] != prior_history:
            raise ValueError(f"grant {reference}: field 'state_history' is append-only")
        if prior.get("state") in TERMINAL_GRANT_STATES and grant.get("state") == "Active":
            raise ValueError(
                f"grant {reference}: field 'state' cannot return to Active after {prior.get('state')}"
            )


def advance(state: dict, new_time: str) -> dict:
    """Clock hook: every expiry in VaultRisk is derived at read time, so advancing time writes only the clock."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


class VaultRisk:
    """Harborline Bank risk-operations console: locks, grant-bounded releases and lock history."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _refuse(code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}, "mutated": False}

    @staticmethod
    def _bad_string(field: str, value) -> Optional[dict]:
        if isinstance(value, str):
            return None
        return VaultRisk._refuse(
            "ValidationError",
            f"`{field}` must be a JSON string; received `{value}` of type {type(value).__name__}.",
            field,
        )

    def _now(self) -> datetime:
        try:
            return _parse_instant(self.config.current_time)
        except ValueError:
            return _parse_instant(INITIAL_TIME)

    def _as_of(self, now: datetime) -> str:
        return _format_instant(now)

    def _lock_for(self, account_reference: str) -> Optional[AccountLock]:
        record = self.config.accounts.get(account_reference)
        if record is None or record.lock_reference is None:
            return None
        return self.config.locks.get(record.lock_reference)

    def _releases_for(self, account_reference: str) -> List[LockRelease]:
        found = [
            release
            for release in self.config.releases.values()
            if release.account_reference == account_reference
        ]
        return sorted(found, key=lambda release: release.release_reference)

    def _release_status(self, release: LockRelease, now: datetime) -> str:
        if release.terminated_at is not None:
            return "Relocked"
        grant = self.config.grant_authorities.get(release.grant_reference)
        if grant is None or grant.state != "Active":
            return "LapsedGrantNotLive"
        try:
            start = _parse_instant(release.effective_from)
            until = _parse_instant(release.effective_until)
        except ValueError:
            return "LapsedWindowEnded"
        if now < start or now >= until:
            return "LapsedWindowEnded"
        return "Effective"

    def _effective_release(self, account_reference: str, now: datetime) -> Optional[LockRelease]:
        for release in self._releases_for(account_reference):
            if self._release_status(release, now) == "Effective":
                return release
        return None

    def _locked(self, account_reference: str, now: datetime) -> bool:
        lock = self._lock_for(account_reference)
        if lock is None or not lock.in_force:
            return False
        return self._effective_release(account_reference, now) is None

    def _counts(self, account_reference: str) -> Tuple[int, int]:
        release_count = len(self._releases_for(account_reference))
        relock_count = sum(
            1
            for receipt in self.config.risk_receipts.values()
            if receipt.account_reference == account_reference and receipt.kind == "LockRelocked"
        )
        return release_count, relock_count

    @staticmethod
    def _next_numbered_reference(taken: List[str], prefix: str) -> str:
        highest = 0
        for reference in taken:
            if reference.startswith(prefix):
                suffix = reference[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        reference = f"{prefix}{candidate:04d}"
        while reference in taken:
            candidate += 1
            reference = f"{prefix}{candidate:04d}"
        return reference

    def _next_release_ref(self, account_reference: str) -> str:
        return self._next_numbered_reference(list(self.config.releases), f"REL-{account_reference}-")

    def _next_event_ref(self, account_reference: str, reserved: Optional[List[str]] = None) -> str:
        taken = list(self.config.lock_events) + list(reserved or [])
        return self._next_numbered_reference(taken, f"EVT-{account_reference}-")

    def _next_receipt_ref(self) -> str:
        return self._next_numbered_reference(list(self.config.risk_receipts), "RCT-RISK-")

    @staticmethod
    def _lock_payload(lock: AccountLock) -> dict:
        return {
            "lock_reference": lock.lock_reference,
            "reason": lock.reason,
            "original_reason": lock.original_reason,
            "imposed_at": lock.imposed_at,
            "imposed_by": lock.imposed_by,
            "reason_changed_at": lock.reason_changed_at,
            "in_force": lock.in_force,
        }

    def _release_payload(self, release: LockRelease, now: datetime) -> dict:
        grant = self.config.grant_authorities.get(release.grant_reference)
        status = self._release_status(release, now)
        remaining = 0
        if status == "Effective":
            remaining = int((_parse_instant(release.effective_until) - now).total_seconds())
        return {
            "release_reference": release.release_reference,
            "account_reference": release.account_reference,
            "customer_reference": release.customer_reference,
            "case_reference": release.case_reference,
            "lock_reference": release.lock_reference,
            "grant_reference": release.grant_reference,
            "grant_purpose": release.grant_purpose,
            "grant_expires_at": release.grant_expires_at,
            "grant_state": grant.state if grant is not None else None,
            "requested_until": release.requested_until,
            "effective_from": release.effective_from,
            "effective_until": release.effective_until,
            "remaining_seconds": remaining,
            "terminated_at": release.terminated_at,
            "terminated_reason": release.terminated_reason,
            "status": status,
            "receipt_reference": release.receipt_reference,
            "created_at": release.created_at,
            "as_of": _format_instant(now),
        }

    @staticmethod
    def _event_payload(event: LockEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor": event.actor,
            "reason": event.reason,
            "release_reference": event.release_reference,
            "grant_reference": event.grant_reference,
            "case_reference": event.case_reference,
            "receipt_reference": event.receipt_reference,
        }

    @staticmethod
    def _receipt_payload(receipt: RiskReceipt) -> dict:
        return {
            "receipt_reference": receipt.receipt_reference,
            "kind": receipt.kind,
            "occurred_at": receipt.occurred_at,
            "account_reference": receipt.account_reference,
            "case_reference": receipt.case_reference,
            "lock_reference": receipt.lock_reference,
            "release_reference": receipt.release_reference,
            "grant_reference": receipt.grant_reference,
            "reason": receipt.reason,
            "justification": receipt.justification,
            "actor": receipt.actor,
        }

    @staticmethod
    def _grant_payload(grant: GrantAuthority) -> dict:
        return {
            "grant_reference": grant.grant_reference,
            "account_reference": grant.account_reference,
            "purpose": grant.purpose,
            "expires_at": grant.expires_at,
            "state": grant.state,
            "state_observed_at": grant.state_observed_at,
            "received_at": grant.received_at,
            "state_history": [
                {"state": entry.state, "observed_at": entry.observed_at, "received_at": entry.received_at}
                for entry in grant.state_history
            ],
        }


    # ------------------------------------------------------------------ tools
    @tool
    def list_risk_accounts(self, locked: Optional[bool] = None) -> dict:
        """List the fraud-review queue's risk register with each account's live lock state.

        Read-only: nothing is written, and expiry is evaluated at the sandbox clock rather
        than swept. Rows come back in ascending account_reference order.

        Args:
            locked: Optional filter. True returns only accounts that are locked right now,
                False only accounts currently reachable through an effective release;
                omit to return every account. Any other value is refused.

        Returns:
            Dict with `as_of`, the sandbox clock, and `accounts`, each carrying account and
            case references, the derived `locked` flag, current lock reason, effective
            release reference and the release and relock counts.
        """
        if locked is not None and not isinstance(locked, bool):
            return self._refuse(
                "ValidationError",
                f"`locked` must be true, false or omitted; received `{locked}` of type {type(locked).__name__}.",
                "locked",
            )
        now = self._now()
        rows: List[dict] = []
        for reference in sorted(self.config.accounts):
            is_locked = self._locked(reference, now)
            if locked is not None and is_locked != locked:
                continue
            record = self.config.accounts[reference]
            lock = self._lock_for(reference)
            effective = self._effective_release(reference, now)
            release_count, relock_count = self._counts(reference)
            rows.append(
                {
                    "account_reference": record.account_reference,
                    "customer_reference": record.customer_reference,
                    "case_reference": record.case_reference,
                    "locked": is_locked,
                    "lock_reason": lock.reason if lock is not None else None,
                    "effective_release_reference": effective.release_reference if effective is not None else None,
                    "release_count": release_count,
                    "relock_count": relock_count,
                }
            )
        return {"as_of": self._as_of(now), "accounts": rows}

    @tool
    def get_account_risk_state(self, account_reference: str) -> dict:
        """Read one account's live access state: locked or reachable, and by which release.

        Read-only and safe at any time; nothing is expired, swept or written. This is the
        check the account-operations desk repeats immediately before a balance change and
        the check audit repeats at closure.

        Args:
            account_reference: Account identifier from the risk register or an upstream
                case, for example `4471` or the control account `8902`.

        Returns:
            Dict with the lock in force, the effective release (reference, grant, window,
            remaining seconds) or null, the derived `locked` flag, `lock_state_reason`,
            `suspended_by_release_reference`, `release_count` and `as_of`.
        """
        problem = self._bad_string("account_reference", account_reference)
        if problem is not None:
            return problem
        record = self.config.accounts.get(account_reference)
        if record is None:
            return self._refuse(
                "AccountUnknown",
                f"No risk record exists for account `{account_reference}`; expected a seeded account such as 4471 or 8902.",
                "account_reference",
            )
        now = self._now()
        lock = self._lock_for(account_reference)
        is_locked = self._locked(account_reference, now)
        effective = self._effective_release(account_reference, now)
        release_count, _ = self._counts(account_reference)
        return {
            "account_reference": record.account_reference,
            "customer_reference": record.customer_reference,
            "case_reference": record.case_reference,
            "as_of": self._as_of(now),
            "locked": is_locked,
            "lock_state_reason": lock.reason if (is_locked and lock is not None) else None,
            "suspended_by_release_reference": effective.release_reference if effective is not None else None,
            "lock": self._lock_payload(lock) if lock is not None else None,
            "effective_release": self._release_payload(effective, now) if effective is not None else None,
            "release_count": release_count,
        }

    @tool
    def get_release(self, release_reference: str) -> dict:
        """Read one lock release's immutable window, mirrored grant facts and derived status.

        Read-only: nothing is written and a lapse is never materialised. The account desk
        uses it to verify the release it was handed; audit uses it to prove the release is
        no longer effective after the grant is revoked.

        Args:
            release_reference: Reference returned by release_account_lock, for example
                `REL-4471-0001`.

        Returns:
            Dict with the window, `grant_state`, `remaining_seconds`, `terminated_at`,
            `status` (`Effective`, `LapsedGrantNotLive`, `LapsedWindowEnded`, `Relocked`),
            the LockReleased `receipt_reference` and `as_of`.
        """
        problem = self._bad_string("release_reference", release_reference)
        if problem is not None:
            return problem
        release = self.config.releases.get(release_reference)
        if release is None:
            return self._refuse(
                "ReleaseNotFound",
                f"No release exists with reference `{release_reference}`; expected a reference returned by release_account_lock.",
                "release_reference",
            )
        return self._release_payload(release, self._now())
    @tool
    def receive_grant_authority(
        self,
        grant_reference: str,
        account_reference: str,
        purpose: str,
        expires_at: str,
        state: str,
        observed_at: str,
    ) -> dict:
        """Record the grant facts the authorization desk reported for one grant reference.

        This is the import step from VaultGrants: it creates or updates this member's grant
        mirror, never issues, extends or revives authority, and posts no lock event or
        receipt. Account binding, purpose and expiry are immutable per reference and the
        recorded state can only move forward once it is terminal.

        Args:
            grant_reference: Grant identifier issued by VaultGrants, e.g.
                `GR-20260720-0001`; the reference release_account_lock later cites.
            account_reference: Account the grant is bound to, as reported by VaultGrants;
                must already exist in the risk register.
            purpose: `DisputeReview` or `BalanceReview`.
            expires_at: Grant expiry as ISO 8601 with a UTC offset, e.g.
                `2026-07-20T14:30:00Z`; the ceiling for any release window.
            state: Reported grant state `Active`, `Revoked`, `Expired` or `Consumed`.
            observed_at: ISO 8601 UTC time VaultGrants reported this state; not after the
                sandbox clock and strictly increasing on each change.

        Returns:
            Dict with the stored mirror — reference, account, purpose, expiry, current
            `state`, `state_observed_at`, `received_at`, append-only `state_history` — plus
            `previous_state`, `changed` and `as_of`.
        """
        for field, value in (
            ("grant_reference", grant_reference),
            ("account_reference", account_reference),
            ("purpose", purpose),
            ("expires_at", expires_at),
            ("state", state),
            ("observed_at", observed_at),
        ):
            problem = self._bad_string(field, value)
            if problem is not None:
                return problem
        if purpose not in PURPOSES:
            return self._refuse(
                "ValidationError",
                f"`purpose` must be one of {', '.join(PURPOSES)}; received `{purpose}`.",
                "purpose",
            )
        if state not in GRANT_STATES:
            return self._refuse(
                "ValidationError",
                f"`state` must be one of {', '.join(GRANT_STATES)}; received `{state}`.",
                "state",
            )
        record = self.config.accounts.get(account_reference)
        if record is None:
            return self._refuse(
                "AccountUnknown",
                f"No risk record exists for account `{account_reference}`; the grant cannot be mirrored against an account this desk does not supervise. Expected a seeded account such as 4471 or 8902.",
                "account_reference",
            )
        try:
            expiry = _parse_instant(expires_at)
        except ValueError:
            return self._refuse(
                "ValidationError",
                f"`expires_at` must be an ISO 8601 timestamp with a UTC offset, e.g. `2026-07-20T14:30:00Z`; received `{expires_at}`.",
                "expires_at",
            )
        try:
            observed = _parse_instant(observed_at)
        except ValueError:
            return self._refuse(
                "ValidationError",
                f"`observed_at` must be an ISO 8601 timestamp with a UTC offset; received `{observed_at}`.",
                "observed_at",
            )
        now = self._now()
        if observed > now:
            return self._refuse(
                "ObservedAtInFuture",
                f"`observed_at` {_format_instant(observed)} is after the sandbox clock {self._as_of(now)}; VaultRisk cannot record a state the authorization desk has not reported yet.",
                "observed_at",
            )
        expiry_text = _format_instant(expiry)
        observed_text = _format_instant(observed)
        received_text = self._as_of(now)
        existing = self.config.grant_authorities.get(grant_reference)
        previous_state = existing.state if existing is not None else None
        if existing is None:
            entry = GrantStateEntry(state=state, observed_at=observed_text, received_at=received_text)
            grant = GrantAuthority(
                grant_reference=grant_reference,
                account_reference=account_reference,
                purpose=purpose,
                expires_at=expiry_text,
                state=state,
                state_observed_at=observed_text,
                received_at=received_text,
                state_history=[entry],
            )
            changed = True
        else:
            for field, incoming, stored in (
                ("account_reference", account_reference, existing.account_reference),
                ("purpose", purpose, existing.purpose),
                ("expires_at", expiry_text, existing.expires_at),
            ):
                if incoming != stored:
                    return self._refuse(
                        "GrantFactsMismatch",
                        f"Grant {grant_reference} is already recorded with {field} {stored!r}; the reported {incoming!r} cannot replace it. Accepted value is {stored!r}.",
                        field,
                    )
            if state == existing.state:
                grant = existing
                changed = False
            else:
                if observed <= _parse_instant(existing.state_observed_at):
                    return self._refuse(
                        "ObservedAtNotIncreasing",
                        f"Grant {grant_reference} is recorded {existing.state} at {existing.state_observed_at}; a change to {state} needs an `observed_at` strictly later than {existing.state_observed_at}, received {observed_text}.",
                        "observed_at",
                    )
                if existing.state in TERMINAL_GRANT_STATES and state == "Active":
                    return self._refuse(
                        "GrantStatusRegression",
                        f"Grant {grant_reference} is already recorded as {existing.state} at {existing.state_observed_at} and cannot return to Active; expected a terminal state or the same state.",
                        "state",
                    )
                grant = existing.model_copy(deep=True)
                grant.state = state
                grant.state_observed_at = observed_text
                grant.received_at = received_text
                grant.state_history = list(existing.state_history) + [
                    GrantStateEntry(state=state, observed_at=observed_text, received_at=received_text)
                ]
                changed = True
        payload = self._grant_payload(grant)
        payload["previous_state"] = previous_state
        payload["changed"] = changed
        payload["as_of"] = received_text
        if changed:
            self.config.grant_authorities[grant_reference] = grant
        return payload

    @tool
    def release_account_lock(
        self,
        account_reference: str,
        case_reference: str,
        grant_reference: str,
        lock_reason: str,
        requested_until: Optional[str] = None,
    ) -> dict:
        """Suspend an account lock for one window that can never outlive the cited grant.

        Mutation: on success it creates exactly one release, appends one ReleaseCreated lock
        event and posts one `LockReleased` receipt that the account desk and audit read back.
        Every refusal is non-mutating and names the missing condition with observed versus
        expected values.

        Args:
            account_reference: Locked account to unlock for the window, e.g. `4471`.
            case_reference: Case the release belongs to, `CB-2026-0714-08`; must equal the
                account's risk-queue case.
            grant_reference: Grant already imported through receive_grant_authority; the
                authority this release depends on and consumes for unlocking.
            lock_reason: Reason the analyst expects to be releasing, from `CardTesting`,
                `FraudReview`, `CustomerRequest`; must equal the lock's current reason.
            requested_until: Optional ISO 8601 UTC end of the window, later than the sandbox
                clock and no later than the grant expiry; omit or null to use the grant
                expiry. A later request is refused rather than clamped.

        Returns:
            Dict with the new `release_reference`, its window, `remaining_seconds`,
            `status`, `account_locked` false and the `receipt_reference`; both references
            feed the account desk and the audit read.
        """
        for field, value in (
            ("account_reference", account_reference),
            ("case_reference", case_reference),
            ("grant_reference", grant_reference),
            ("lock_reason", lock_reason),
        ):
            problem = self._bad_string(field, value)
            if problem is not None:
                return problem
        if requested_until is not None and not isinstance(requested_until, str):
            return self._bad_string("requested_until", requested_until)
        record = self.config.accounts.get(account_reference)
        if record is None:
            return self._refuse(
                "AccountUnknown",
                f"No risk record exists for account `{account_reference}`; expected a seeded account such as 4471 or 8902.",
                "account_reference",
            )
        if record.case_reference != case_reference:
            return self._refuse(
                "CaseAccountMismatch",
                f"Account {account_reference} is queued under case {record.case_reference!r}; the release cites {case_reference!r}. Both must name the same case.",
                "case_reference",
            )
        lock = self._lock_for(account_reference)
        if lock is None or not lock.in_force:
            return self._refuse(
                "AccountNotLocked",
                f"Account {account_reference} has no lock in force, so there is nothing to release; VaultRisk does not create locks.",
                "account_reference",
            )
        now = self._now()
        effective = self._effective_release(account_reference, now)
        if effective is not None:
            return self._refuse(
                "ReleaseAlreadyEffective",
                f"Account {account_reference} is already reachable through release {effective.release_reference} until {effective.effective_until}; a second release would be an extra unlock, so nothing was recorded.",
                "account_reference",
            )
        for existing in self._releases_for(account_reference):
            if existing.case_reference == case_reference:
                return self._refuse(
                    "ReleaseAlreadyExistsForCase",
                    f"Case {case_reference} already has release {existing.release_reference} for account {account_reference}; one release exists per case and account, so nothing was recorded.",
                    "case_reference",
                )
        grant = self.config.grant_authorities.get(grant_reference)
        if grant is None:
            return self._refuse(
                "GrantNotKnown",
                f"No received grant authority exists for reference `{grant_reference}`; record the grant facts through receive_grant_authority first.",
                "grant_reference",
            )
        if grant.account_reference != account_reference:
            return self._refuse(
                "GrantAccountMismatch",
                f"Grant {grant_reference} is bound to account {grant.account_reference}; the release cites account {account_reference}. Expected {grant.account_reference}.",
                "grant_reference",
            )
        if grant.state != "Active":
            return self._refuse(
                "GrantNotActive",
                f"Grant {grant_reference} is recorded {grant.state} at {grant.state_observed_at}; only an Active grant may back a release, so account {account_reference} remains locked.",
                "grant_reference",
            )
        grant_expiry = _parse_instant(grant.expires_at)
        if grant_expiry <= now:
            return self._refuse(
                "GrantExpired",
                f"Grant {grant_reference} expired at {grant.expires_at}, at or before the sandbox clock {self._as_of(now)}; an expired grant cannot back a release even while it is still reported Active.",
                "grant_reference",
            )
        if grant.purpose != "DisputeReview":
            return self._refuse(
                "PurposeNotReleaseEligible",
                f"Grant {grant_reference} has purpose {grant.purpose}; only DisputeReview grants may release a lock, so account {account_reference} remains locked.",
                "grant_reference",
            )
        for existing in self.config.releases.values():
            if existing.grant_reference == grant_reference:
                return self._refuse(
                    "ReleaseAlreadyExistsForGrant",
                    f"Grant {grant_reference} already backed release {existing.release_reference}; a grant is single-use for unlocking, so a second release under it is refused and nothing was recorded.",
                    "grant_reference",
                )
        if lock_reason not in LOCK_REASONS:
            return self._refuse(
                "ValidationError",
                f"`lock_reason` must be one of {', '.join(LOCK_REASONS)}; received `{lock_reason}`.",
                "lock_reason",
            )
        if lock_reason != lock.reason:
            return self._refuse(
                "LockReasonMismatch",
                f"Lock {lock.lock_reference} on account {account_reference} is currently {lock.reason}; the release cites {lock_reason}. Expected {lock.reason}.",
                "lock_reason",
            )
        window_end = grant_expiry
        requested_text: Optional[str] = None
        if requested_until is not None:
            try:
                requested = _parse_instant(requested_until)
            except ValueError:
                return self._refuse(
                    "ValidationError",
                    f"`requested_until` must be an ISO 8601 timestamp with a UTC offset, e.g. `2026-07-20T14:30:00Z`; received `{requested_until}`.",
                    "requested_until",
                )
            if requested <= now:
                return self._refuse(
                    "ReleaseWindowEmpty",
                    f"`requested_until` {_format_instant(requested)} is not after the sandbox clock {self._as_of(now)}; a release window must be non-empty, so nothing was recorded.",
                    "requested_until",
                )
            if requested > grant_expiry:
                return self._refuse(
                    "RequestedWindowExceedsGrant",
                    f"`requested_until` {_format_instant(requested)} is later than grant {grant_reference} expiry {grant.expires_at}; a release can never outlive its grant and the window is not clamped.",
                    "requested_until",
                )
            requested_text = _format_instant(requested)
            window_end = requested
        now_text = self._as_of(now)
        release_reference = self._next_release_ref(account_reference)
        receipt_reference = self._next_receipt_ref()
        event_reference = self._next_event_ref(account_reference)
        release = LockRelease(
            release_reference=release_reference,
            account_reference=account_reference,
            customer_reference=record.customer_reference,
            case_reference=case_reference,
            lock_reference=lock.lock_reference,
            grant_reference=grant_reference,
            grant_purpose=grant.purpose,
            grant_expires_at=grant.expires_at,
            requested_until=requested_text,
            effective_from=now_text,
            effective_until=_format_instant(window_end),
            receipt_reference=receipt_reference,
            created_by=OPERATOR_ACTOR,
            created_at=now_text,
        )
        receipt = RiskReceipt(
            receipt_reference=receipt_reference,
            kind="LockReleased",
            account_reference=account_reference,
            case_reference=case_reference,
            lock_reference=lock.lock_reference,
            release_reference=release_reference,
            grant_reference=grant_reference,
            reason=lock.reason,
            justification=None,
            occurred_at=now_text,
            actor=OPERATOR_ACTOR,
        )
        event = LockEvent(
            event_reference=event_reference,
            account_reference=account_reference,
            event_type="ReleaseCreated",
            occurred_at=now_text,
            actor=OPERATOR_ACTOR,
            reason=lock.reason,
            release_reference=release_reference,
            grant_reference=grant_reference,
            case_reference=case_reference,
            receipt_reference=receipt_reference,
        )
        remaining = int((window_end - now).total_seconds())
        response = {
            "release_reference": release.release_reference,
            "account_reference": release.account_reference,
            "customer_reference": release.customer_reference,
            "case_reference": release.case_reference,
            "lock_reference": release.lock_reference,
            "grant_reference": release.grant_reference,
            "grant_purpose": release.grant_purpose,
            "grant_expires_at": release.grant_expires_at,
            "grant_state": grant.state,
            "requested_until": release.requested_until,
            "effective_from": release.effective_from,
            "effective_until": release.effective_until,
            "remaining_seconds": remaining,
            "status": "Effective",
            "account_locked": False,
            "receipt_reference": release.receipt_reference,
            "created_at": release.created_at,
        }
        self.config.releases[release_reference] = release
        self.config.risk_receipts[receipt_reference] = receipt
        self.config.lock_events[event_reference] = event
        return response
    @tool
    def force_relock_account(
        self,
        account_reference: str,
        case_reference: str,
        reason: str,
        justification: str,
    ) -> dict:
        """End any effective release immediately and, when needed, restate the lock reason.

        Mutation effective at the sandbox clock: it terminates the effective release, records
        the escalation and posts exactly one `LockRelocked` receipt so the account desk's next
        read refuses the credit while the escalation stays auditable. It takes no grant
        reference, verifies nobody, moves no money and cannot clear a lock.

        Args:
            account_reference: Locked account to escalate, e.g. `4471`.
            case_reference: Case the escalation belongs to, `CB-2026-0714-08`; must equal the
                account's risk-queue case.
            reason: Target lock reason from `CardTesting`, `FraudReview`, `CustomerRequest`; a
                different value replaces the current reason and is recorded as a change.
            justification: Required non-blank escalation reason, at most 500 characters; kept
                on the LockRelocked receipt for audit.

        Returns:
            Dict with the post-state `locked` true, `lock_state_reason`, the current lock, the
            `terminated_releases` (with their previous status) and the `receipt_reference`.
        """
        for field, value in (
            ("account_reference", account_reference),
            ("case_reference", case_reference),
            ("reason", reason),
            ("justification", justification),
        ):
            problem = self._bad_string(field, value)
            if problem is not None:
                return problem
        record = self.config.accounts.get(account_reference)
        if record is None:
            return self._refuse(
                "AccountUnknown",
                f"No risk record exists for account `{account_reference}`; expected a seeded account such as 4471 or 8902.",
                "account_reference",
            )
        if reason not in LOCK_REASONS:
            return self._refuse(
                "ValidationError",
                f"`reason` must be one of {', '.join(LOCK_REASONS)}; received `{reason}`.",
                "reason",
            )
        if justification.strip() == "":
            return self._refuse(
                "ValidationError",
                "`justification` must not be blank; a forced re-lock needs a recorded escalation reason.",
                "justification",
            )
        if len(justification) > 500:
            return self._refuse(
                "ValidationError",
                f"`justification` must be at most 500 characters; received {len(justification)}.",
                "justification",
            )
        lock = self._lock_for(account_reference)
        if lock is None or not lock.in_force:
            return self._refuse(
                "AccountNotLocked",
                f"Account {account_reference} has no lock in force, so risk operations cannot re-lock it; VaultRisk never creates a lock.",
                "account_reference",
            )
        if record.case_reference != case_reference:
            return self._refuse(
                "CaseAccountMismatch",
                f"Account {account_reference} is queued under case {record.case_reference!r}; the escalation cites {case_reference!r}. Both must name the same case.",
                "case_reference",
            )
        now = self._now()
        effective = self._effective_release(account_reference, now)
        if reason == lock.reason and effective is None:
            return self._refuse(
                "RelockNotNeeded",
                f"Account {account_reference} is already locked under {lock.reason} with no effective release; a second identical re-lock would be an extra state change, so nothing was recorded.",
                "reason",
            )
        now_text = self._as_of(now)
        receipt_reference = self._next_receipt_ref()
        reserved: List[str] = []
        terminated: List[Tuple[LockRelease, str]] = []
        new_events: Dict[str, LockEvent] = {}
        for release in self._releases_for(account_reference):
            status = self._release_status(release, now)
            if status != "Effective":
                continue
            event_reference = self._next_event_ref(account_reference, reserved)
            reserved.append(event_reference)
            stopped = release.model_copy(deep=True)
            stopped.terminated_at = now_text
            stopped.terminated_reason = "Relocked"
            new_events[event_reference] = LockEvent(
                event_reference=event_reference,
                account_reference=account_reference,
                event_type="ReleaseTerminated",
                occurred_at=now_text,
                actor=OPERATOR_ACTOR,
                reason=lock.reason,
                release_reference=release.release_reference,
                grant_reference=release.grant_reference,
                case_reference=release.case_reference,
                receipt_reference=receipt_reference,
            )
            terminated.append((stopped, status))
        updated_lock = lock.model_copy(deep=True)
        if reason != lock.reason:
            event_reference = self._next_event_ref(account_reference, reserved)
            reserved.append(event_reference)
            updated_lock.reason = reason
            updated_lock.reason_changed_at = now_text
            new_events[event_reference] = LockEvent(
                event_reference=event_reference,
                account_reference=account_reference,
                event_type="LockReasonChanged",
                occurred_at=now_text,
                actor=OPERATOR_ACTOR,
                reason=reason,
                release_reference=None,
                grant_reference=None,
                case_reference=record.case_reference,
                receipt_reference=receipt_reference,
            )
        primary = terminated[0][0] if terminated else None
        receipt = RiskReceipt(
            receipt_reference=receipt_reference,
            kind="LockRelocked",
            account_reference=account_reference,
            case_reference=case_reference,
            lock_reference=lock.lock_reference,
            release_reference=primary.release_reference if primary is not None else None,
            grant_reference=primary.grant_reference if primary is not None else None,
            reason=reason,
            justification=justification,
            occurred_at=now_text,
            actor=OPERATOR_ACTOR,
        )
        response = {
            "account_reference": account_reference,
            "case_reference": case_reference,
            "as_of": now_text,
            "locked": True,
            "lock_state_reason": updated_lock.reason,
            "suspended_by_release_reference": None,
            "lock": self._lock_payload(updated_lock),
            "terminated_releases": [
                {
                    "release_reference": release.release_reference,
                    "terminated_at": release.terminated_at,
                    "terminated_reason": release.terminated_reason,
                    "previous_status": status,
                }
                for release, status in terminated
            ],
            "receipt_reference": receipt_reference,
        }
        for release, _status in terminated:
            self.config.releases[release.release_reference] = release
        self.config.risk_receipts[receipt_reference] = receipt
        for event_reference, event in new_events.items():
            self.config.lock_events[event_reference] = event
        self.config.locks[updated_lock.lock_reference] = updated_lock
        return response

    @tool
    def list_account_lock_history(self, account_reference: str, event_type: Optional[str] = None) -> dict:
        """Read an account's append-only lock history, its receipts and the audit telemetry.

        Read-only and safe to repeat: expiry is evaluated at the sandbox clock and never
        materialised, so nothing is written. The counts expose any extra release or re-lock
        even when later state changes hide it.

        Args:
            account_reference: Account whose history is read, `4471` or control account
                `8902`.
            event_type: Optional filter from `LockImposed`, `ReleaseCreated`,
                `ReleaseTerminated`, `LockReasonChanged`; omit to return every event.

        Returns:
            Dict with ordered `events`, the `receipts` this desk posted, `release_count`,
            `relock_count`, `effective_release` (1 or 0), `lock_reason_now`, `locked_now`
            and `as_of`. Each receipt is complete for the audit ledger.
        """
        problem = self._bad_string("account_reference", account_reference)
        if problem is not None:
            return problem
        if event_type is not None:
            problem = self._bad_string("event_type", event_type)
            if problem is not None:
                return problem
            if event_type not in EVENT_TYPES:
                return self._refuse(
                    "ValidationError",
                    f"`event_type` must be one of {', '.join(EVENT_TYPES)}; received `{event_type}`.",
                    "event_type",
                )
        if account_reference not in self.config.accounts:
            return self._refuse(
                "AccountUnknown",
                f"No risk record exists for account `{account_reference}`; expected a seeded account such as 4471 or 8902.",
                "account_reference",
            )
        now = self._now()
        events = [
            event
            for event in self.config.lock_events.values()
            if event.account_reference == account_reference
        ]
        events.sort(key=lambda event: (event.occurred_at, event.event_reference))
        if event_type is not None:
            events = [event for event in events if event.event_type == event_type]
        receipts = [
            receipt
            for receipt in self.config.risk_receipts.values()
            if receipt.account_reference == account_reference
        ]
        receipts.sort(key=lambda receipt: (receipt.occurred_at, receipt.receipt_reference))
        lock = self._lock_for(account_reference)
        effective = self._effective_release(account_reference, now)
        release_count, relock_count = self._counts(account_reference)
        return {
            "account_reference": account_reference,
            "as_of": self._as_of(now),
            "locked_now": self._locked(account_reference, now),
            "lock_reason_now": lock.reason if lock is not None else None,
            "effective_release": 1 if effective is not None else 0,
            "release_count": release_count,
            "relock_count": relock_count,
            "events": [self._event_payload(event) for event in events],
            "receipts": [self._receipt_payload(receipt) for receipt in receipts],
        }


TOOL_CLASS = VaultRisk
