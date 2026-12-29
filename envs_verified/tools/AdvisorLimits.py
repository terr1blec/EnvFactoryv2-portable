"""AdvisorLimits — Priya Voss's keyed, effective-dated risk-restriction register.

One household, its accounts, and immutable restriction entries whose stored dates decide
which value governed which account on which day.  Values are never edited: a durable
amendment supersedes its predecessor, an exception lapses by date with no write, and a
revocation stamps the day the entry stopped covering.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

HOUSEHOLD_ID = "HH-OKONKWO"
ENTRY_PREFIX = "ADL-OKO-"
OPENING_INSTANT = "2026-07-20T15:00:00+00:00"
MAX_SEED_REVISION = 8

RestrictionKey = Literal[
    "single_issuer_cap",
    "sector_cap_utilities",
    "liquidity_floor",
    "leveraged_borrowing",
    "excluded_issuers",
]
EntryStatus = Literal["durable", "exception", "revoked"]
EntryUnit = Literal["percent_of_account_market_value", "USD", "none"]
RevocationReason = Literal["client_withdrew", "mistaken_entry", "no_longer_applicable"]
EntryBasis = Literal["recorded_session", "legacy_import"]

KEY_ORDER: Tuple[str, ...] = (
    "single_issuer_cap",
    "sector_cap_utilities",
    "liquidity_floor",
    "leveraged_borrowing",
    "excluded_issuers",
)
PERCENT_KEYS: Tuple[str, ...] = ("single_issuer_cap", "sector_cap_utilities", "liquidity_floor")
LIST_KEYS: Tuple[str, ...] = ("excluded_issuers",)
FLAG_KEYS: Tuple[str, ...] = ("leveraged_borrowing",)
HOUSEHOLD_SCOPE = "household"

DateText = Annotated[str, Field(json_schema_extra={"format": "date"})]

AUTHORING_POLICY = {
    "seed": ["/households", "/accounts", "/entries", "/entry_seq"],
    "advance": [],
    "protected": [
        "/households/*/household_id",
        "/accounts/*/account_id",
        "/accounts/*/household_id",
        "/entries/*/entry_id",
        "/entries/*/household_id",
        "/entries/*/key",
    ],
    "collections": {
        "/households": {"key": "household_id"},
        "/accounts": {"key": "account_id"},
        "/entries": {
            "key": "entry_id",
            "counter": "/entry_seq",
            "counter_prefix": ENTRY_PREFIX,
            "counter_offset": 0,
        },
    },
}


class _Refuse(Exception):
    """Internal refusal carrying the register's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"success": False, "error": {"code": self.code, "message": self.message, "field": self.field}}


def _iso_date(value, field: str) -> date:
    """Parse a caller-supplied calendar date, requiring exact YYYY-MM-DD spelling."""
    if not isinstance(value, str) or not value.strip():
        raise _Refuse("invalid_request", f"{field} must be an ISO date such as 2026-07-21.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise _Refuse("invalid_request", f"{field} must be an ISO date such as 2026-07-21, not {value!r}.", field) from None
    if parsed.isoformat() != value:
        raise _Refuse("invalid_request", f"{field} must be an ISO date such as 2026-07-21, not {value!r}.", field)
    return parsed


def _parse_percent(value, field: str) -> float:
    """Convert a percentage from decimal text (or a number) without binary-float drift."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise _Refuse("invalid_request", f"{field} must be a percentage such as 20 or 8.5.", field)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _Refuse("invalid_request", f"{field} must be a finite percentage such as 20 or 8.5.", field)
        text = str(value)
    elif isinstance(value, int):
        text = str(value)
    else:
        text = value.strip()
    if not text:
        raise _Refuse("invalid_request", f"{field} must be a percentage such as 20 or 8.5.", field)
    try:
        dec = Decimal(text)
    except (InvalidOperation, ValueError):
        raise _Refuse("invalid_request", f"{field} must be a percentage such as 20 or 8.5, not {value!r}.", field) from None
    if not dec.is_finite():
        raise _Refuse("invalid_request", f"{field} must be a finite percentage such as 20 or 8.5.", field)
    if dec <= 0 or dec > 100:
        raise _Refuse("invalid_request", f"{field} must be greater than 0 and at most 100, got {text}.", field)
    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        raise _Refuse("invalid_request", f"{field} accepts at most two decimal places, got {text}.", field)
    pct = float(dec)
    if not math.isfinite(pct):
        raise _Refuse("invalid_request", f"{field} must be a finite percentage such as 20 or 8.5.", field)
    return pct


def _unit_for_key(key: str) -> str:
    return "percent_of_account_market_value" if key in PERCENT_KEYS else "none"


def _entry_value(entry) -> object:
    if entry.key in PERCENT_KEYS:
        pct = entry.value_percent
        if pct is None:
            return None
        return int(pct) if float(pct).is_integer() else pct
    return entry.value_text


def _scope_covers(account_scope: str, account_id: str) -> bool:
    return account_scope == HOUSEHOLD_SCOPE or account_scope == account_id


def _covers(entry, day: str) -> bool:
    """G1 coverage predicate, applied to stored dates only."""
    if entry.effective_date > day:
        return False
    if entry.expiry_date is not None and day > entry.expiry_date:
        return False
    if entry.superseded_on is not None and day >= entry.superseded_on:
        return False
    if entry.revoked_on is not None and day >= entry.revoked_on:
        return False
    return True


def _status_as_of(entry, day: str) -> str:
    if day < entry.effective_date:
        return "not_yet_effective"
    if entry.revoked_on is not None and day >= entry.revoked_on:
        return "revoked"
    return "exception" if entry.expiry_date is not None else "durable"


def _standing_today(entry, today: str) -> str:
    if entry.effective_date > today:
        return "not_yet_effective"
    if entry.revoked_on is not None and today >= entry.revoked_on:
        return "revoked"
    if entry.superseded_on is not None and today >= entry.superseded_on:
        return "superseded"
    if entry.expiry_date is not None and today > entry.expiry_date:
        return "expired"
    return "active"


class Household(BaseModel):
    household_id: str = Field(description="Stable register-owned identifier, HH-OKONKWO.")
    client_display_name: str = Field(description="Staff-facing household label; never used as a key.")
    timezone: str = Field(description="IANA zone that decides the register's current local date.")
    currency: str = Field(description="ISO 4217 code for amount_usd entries; no conversion is performed.")
    register_revision: int = Field(ge=0, description="Monotonic revision, +1 per accepted write only.")


class Account(BaseModel):
    account_id: str = Field(description="Stable identifier used as account_scope or account_id.")
    household_id: str = Field(description="Owning household; an account of another household is refused.")
    account_type: Literal["taxable_brokerage", "traditional_ira"] = Field(description="Account kind, never a restriction.")
    label: str = Field(description="Human label shown in read responses and agendas.")
    currency: str = Field(description="ISO 4217 code; always the household currency.")


class RestrictionEntry(BaseModel):
    entry_id: str = Field(description="Immutable register identifier such as ADL-OKO-0008; never reused.")
    household_id: str = Field(description="Owning household.")
    key: RestrictionKey = Field(description="One of the five shared restriction keys.")
    account_scope: str = Field(description="'household' for both accounts, otherwise one account_id.")
    value_percent: Optional[float] = Field(default=None, gt=0, le=100, description="Percentage of that account's market value for the percent keys.")
    value_text: Optional[str] = Field(default=None, description="'prohibited' for leveraged_borrowing; the issuer or category for excluded_issuers.")
    unit: EntryUnit = Field(description="Unit implied by the key; never supplied by a caller.")
    status: EntryStatus = Field(description="durable, exception or revoked; superseded/expired/governing are derived.")
    granted_on: str = Field(description="ISO date the entry was recorded or authorized.")
    effective_date: str = Field(description="ISO date coverage starts, inclusive.")
    expiry_date: Optional[str] = Field(default=None, description="Last covered ISO date, inclusive; required for exception.")
    supersedes_entry_id: Optional[str] = Field(default=None, description="Predecessor durable entry of the same key and scope.")
    superseded_on: Optional[str] = Field(default=None, description="Successor's effective date; this entry covers only earlier dates.")
    superseded_by_entry_id: Optional[str] = Field(default=None, description="Successor entry id, so history points forward.")
    revoked_on: Optional[str] = Field(default=None, description="First ISO date the entry no longer covers.")
    revocation_reason: Optional[RevocationReason] = Field(default=None, description="Why the entry was retired.")
    basis: EntryBasis = Field(description="recorded_session for tool writes, legacy_import for the opening entries.")
    session_reference: Optional[str] = Field(default=None, description="AdvisorSessions identifier stored verbatim; not verified here.")
    recorded_at: str = Field(description="RFC 3339 instant the entry was minted.")

    @model_validator(mode="after")
    def _validate_shape(self) -> "RestrictionEntry":
        for name in ("granted_on", "effective_date", "expiry_date", "superseded_on", "revoked_on"):
            raw = getattr(self, name)
            if raw is None:
                continue
            try:
                parsed = date.fromisoformat(raw)
            except ValueError:
                raise ValueError(f"{name} must be an ISO date such as 2026-07-21, got {raw!r}.") from None
            if parsed.isoformat() != raw:
                raise ValueError(f"{name} must be an ISO date such as 2026-07-21, got {raw!r}.")
        try:
            datetime.fromisoformat(self.recorded_at.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"recorded_at must be an RFC 3339 instant, got {self.recorded_at!r}.") from None
        if self.key in PERCENT_KEYS:
            if self.value_percent is None or self.value_text is not None:
                raise ValueError(f"{self.key} carries value_percent only; got value_text={self.value_text!r}.")
            exponent = Decimal(str(self.value_percent)).as_tuple().exponent
            if isinstance(exponent, int) and exponent < -2:
                raise ValueError(f"{self.key} accepts at most two decimal places, got {self.value_percent}.")
        else:
            if self.value_text is None or self.value_percent is not None:
                raise ValueError(f"{self.key} carries value_text only; got value_percent={self.value_percent!r}.")
            if self.key in FLAG_KEYS and self.value_text != "prohibited":
                raise ValueError(f"leveraged_borrowing accepts only 'prohibited', got {self.value_text!r}.")
            if self.key in LIST_KEYS and not self.value_text.strip():
                raise ValueError("excluded_issuers needs a non-blank issuer name or category.")
        if self.unit != _unit_for_key(self.key):
            raise ValueError(f"unit for {self.key} must be {_unit_for_key(self.key)}, got {self.unit}.")
        if self.status == "exception" and self.expiry_date is None:
            raise ValueError(f"Entry {self.entry_id} is an exception and needs expiry_date.")
        if self.status == "durable" and self.expiry_date is not None:
            raise ValueError(f"Entry {self.entry_id} is durable so expiry_date must be null, got {self.expiry_date}.")
        if self.expiry_date is not None and self.expiry_date <= self.effective_date:
            raise ValueError(f"Entry {self.entry_id} expiry_date must be strictly after effective_date {self.effective_date}.")
        if self.status == "revoked" and self.revoked_on is None:
            raise ValueError(f"Entry {self.entry_id} is revoked and needs revoked_on.")
        if self.status != "revoked" and self.revoked_on is not None:
            raise ValueError(f"Entry {self.entry_id} is {self.status} so revoked_on must be null.")
        if self.revoked_on is not None and self.revoked_on < self.effective_date:
            raise ValueError(f"Entry {self.entry_id} cannot be revoked before its effective_date {self.effective_date}.")
        if (self.superseded_on is None) != (self.superseded_by_entry_id is None):
            raise ValueError(f"Entry {self.entry_id} needs superseded_on and superseded_by_entry_id together.")
        if self.key in LIST_KEYS and (self.supersedes_entry_id or self.superseded_on):
            raise ValueError(f"excluded_issuers entries such as {self.entry_id} are independent list members and never supersede.")
        return self


def _entry(
    entry_id: str,
    key: str,
    account_scope: str,
    *,
    percent: Optional[float] = None,
    text: Optional[str] = None,
    status: str = "durable",
    granted_on: str,
    effective_date: str,
    expiry_date: Optional[str] = None,
    supersedes_entry_id: Optional[str] = None,
    superseded_on: Optional[str] = None,
    superseded_by_entry_id: Optional[str] = None,
    revoked_on: Optional[str] = None,
    revocation_reason: Optional[str] = None,
) -> RestrictionEntry:
    return RestrictionEntry(
        entry_id=entry_id,
        household_id=HOUSEHOLD_ID,
        key=key,
        account_scope=account_scope,
        value_percent=percent,
        value_text=text,
        unit=_unit_for_key(key),
        status=status,
        granted_on=granted_on,
        effective_date=effective_date,
        expiry_date=expiry_date,
        supersedes_entry_id=supersedes_entry_id,
        superseded_on=superseded_on,
        superseded_by_entry_id=superseded_by_entry_id,
        revoked_on=revoked_on,
        revocation_reason=revocation_reason,
        basis="legacy_import",
        session_reference=None,
        recorded_at=OPENING_INSTANT,
    )


def _opening_households() -> Dict[str, Household]:
    return {
        HOUSEHOLD_ID: Household(
            household_id=HOUSEHOLD_ID,
            client_display_name="Nadia Okonkwo household",
            timezone="America/Los_Angeles",
            currency="USD",
            register_revision=MAX_SEED_REVISION,
        )
    }


def _opening_accounts() -> Dict[str, Account]:
    return {
        "ACC-OKO-TAX": Account(
            account_id="ACC-OKO-TAX",
            household_id=HOUSEHOLD_ID,
            account_type="taxable_brokerage",
            label="Taxable brokerage",
            currency="USD",
        ),
        "ACC-OKO-IRA": Account(
            account_id="ACC-OKO-IRA",
            household_id=HOUSEHOLD_ID,
            account_type="traditional_ira",
            label="Traditional IRA",
            currency="USD",
        ),
    }


def _opening_entries() -> Dict[str, RestrictionEntry]:
    rows = [
        _entry("ADL-OKO-0001", "liquidity_floor", HOUSEHOLD_SCOPE, percent=10.0, granted_on="2025-07-01", effective_date="2025-07-01"),
        _entry("ADL-OKO-0002", "leveraged_borrowing", "ACC-OKO-IRA", text="prohibited", granted_on="2025-08-05", effective_date="2025-08-05"),
        _entry(
            "ADL-OKO-0003",
            "single_issuer_cap",
            HOUSEHOLD_SCOPE,
            percent=12.0,
            granted_on="2025-09-30",
            effective_date="2025-09-30",
            superseded_on="2026-04-14",
            superseded_by_entry_id="ADL-OKO-0006",
        ),
        _entry("ADL-OKO-0004", "excluded_issuers", HOUSEHOLD_SCOPE, text="tobacco", granted_on="2025-11-12", effective_date="2025-11-12"),
        _entry(
            "ADL-OKO-0005",
            "excluded_issuers",
            HOUSEHOLD_SCOPE,
            text="Northvale Defense Systems",
            status="revoked",
            granted_on="2026-02-10",
            effective_date="2026-02-10",
            revoked_on="2026-07-08",
            revocation_reason="no_longer_applicable",
        ),
        _entry(
            "ADL-OKO-0006",
            "single_issuer_cap",
            HOUSEHOLD_SCOPE,
            percent=8.0,
            granted_on="2026-04-14",
            effective_date="2026-04-14",
            supersedes_entry_id="ADL-OKO-0003",
        ),
        _entry("ADL-OKO-0007", "sector_cap_utilities", HOUSEHOLD_SCOPE, percent=25.0, granted_on="2026-05-02", effective_date="2026-05-02"),
        _entry(
            "ADL-OKO-0008",
            "single_issuer_cap",
            "ACC-OKO-IRA",
            percent=11.0,
            status="exception",
            granted_on="2026-06-18",
            effective_date="2026-06-18",
            expiry_date="2026-09-30",
        ),
    ]
    return {row.entry_id: row for row in rows}


class AdvisorLimitsState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Runtime-owned instant; every tool reads it and none advances it.")
    entry_seq: int = Field(default=MAX_SEED_REVISION, ge=0, description="Last issued ADL-OKO identifier number for the next allocation.")
    households: Dict[str, Household] = Field(default_factory=_opening_households, description="Households keyed by household_id.")
    accounts: Dict[str, Account] = Field(default_factory=_opening_accounts, description="Accounts keyed by account_id.")
    entries: Dict[str, RestrictionEntry] = Field(default_factory=_opening_entries, description="Immutable restriction entries keyed by entry_id.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring: links, date shape and history stamps."""
    households = after.get("households") or {}
    accounts = after.get("accounts") or {}
    entries = after.get("entries") or {}

    for account_id, account in accounts.items():
        if account.get("account_id") != account_id:
            raise ValueError(f"Account row {account_id} must be keyed by its account_id, got {account.get('account_id')}.")
        if account.get("household_id") not in households:
            raise ValueError(f"Account {account_id} references unknown household {account.get('household_id')}; accepted households are {sorted(households)}.")
    household_accounts: Dict[str, List[str]] = {}
    for account_id, account in accounts.items():
        household_accounts.setdefault(account.get("household_id", ""), []).append(account_id)

    seq = after.get("entry_seq", 0)
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise ValueError("entry_seq must be a non-negative integer identifier counter.")

    for entry_id, entry in entries.items():
        label = f"Entry {entry_id}"
        if entry.get("entry_id") != entry_id:
            raise ValueError(f"{label} must be keyed by its entry_id, got {entry.get('entry_id')}.")
        household_id = entry.get("household_id")
        if household_id not in households:
            raise ValueError(f"{label} references unknown household {household_id}.")
        scope = entry.get("account_scope")
        allowed_scopes = [HOUSEHOLD_SCOPE] + sorted(household_accounts.get(household_id, []))
        if scope not in allowed_scopes:
            raise ValueError(f"{label} account_scope {scope!r} must be one of {allowed_scopes}.")
        key = entry.get("key")
        expected_unit = _unit_for_key(key)
        if entry.get("unit") != expected_unit:
            raise ValueError(f"{label} unit for {key} must be {expected_unit}, got {entry.get('unit')}.")
        effective_date = entry.get("effective_date")
        expiry_date = entry.get("expiry_date")
        if not effective_date:
            raise ValueError(f"{label} needs an effective_date such as 2026-04-14.")
        if expiry_date is not None and expiry_date <= effective_date:
            raise ValueError(f"{label} expiry_date must be strictly after effective_date {effective_date}, got {expiry_date}.")
        status = entry.get("status")
        if status == "exception" and expiry_date is None:
            raise ValueError(f"{label} is an exception and needs an expiry_date.")
        if status == "durable" and expiry_date is not None:
            raise ValueError(f"{label} is durable so expiry_date must be null, got {expiry_date}.")
        revoked_on = entry.get("revoked_on")
        if status == "revoked" and revoked_on is None:
            raise ValueError(f"{label} is revoked and needs revoked_on.")
        if status != "revoked" and revoked_on is not None:
            raise ValueError(f"{label} is {status} so revoked_on must be null, got {revoked_on}.")
        if revoked_on is not None and revoked_on < effective_date:
            raise ValueError(f"{label} cannot be revoked on {revoked_on}, before its effective_date {effective_date}.")
        superseded_on = entry.get("superseded_on")
        superseded_by = entry.get("superseded_by_entry_id")
        if (superseded_on is None) != (superseded_by is None):
            raise ValueError(f"{label} needs superseded_on and superseded_by_entry_id together.")
        predecessor_id = entry.get("supersedes_entry_id")
        if predecessor_id is not None:
            predecessor = entries.get(predecessor_id)
            if predecessor is None:
                raise ValueError(f"{label} supersedes unknown entry {predecessor_id}.")
            if predecessor.get("key") != key or predecessor.get("account_scope") != scope:
                raise ValueError(
                    f"{label} supersedes {predecessor_id}, which holds {predecessor.get('key')} on "
                    f"{predecessor.get('account_scope')}; a successor must keep the same key and scope."
                )
            if predecessor.get("superseded_on") != effective_date or predecessor.get("superseded_by_entry_id") != entry_id:
                raise ValueError(
                    f"{label} supersedes {predecessor_id}, so {predecessor_id} needs superseded_on {effective_date} "
                    f"and superseded_by_entry_id {entry_id}."
                )
        if key in LIST_KEYS and (predecessor_id or superseded_on):
            raise ValueError(f"{label} is an excluded_issuers list member and cannot supersede or be superseded.")

    exceptions = [
        entry
        for entry in entries.values()
        if entry.get("status") == "exception" and entry.get("revoked_on") is None
    ]
    for index, first in enumerate(exceptions):
        for second in exceptions[index + 1:]:
            if first.get("key") != second.get("key") or first.get("account_scope") != second.get("account_scope"):
                continue
            if first["effective_date"] <= second["expiry_date"] and second["effective_date"] <= first["expiry_date"]:
                raise ValueError(
                    f"Exceptions {first['entry_id']} and {second['entry_id']} both cover {first['key']} on "
                    f"{first['account_scope']} with overlapping windows; keep one window per key and account."
                )


DATABASE_SCHEMA = [Household, Account, RestrictionEntry, AdvisorLimitsState]


class AdvisorLimits:
    """AdvisorLimits environment: the keyed risk-restriction register of Fernwell Partners."""

    def __init__(self, config: dict):
        self.config = AdvisorLimitsState(**config)

    # ---------------------------------------------------------------- helpers
    def _local_date(self, timezone_name: str) -> date:
        raw = self.config.current_time
        try:
            instant = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            raise _Refuse("invalid_state", f"current_time {raw!r} is not an RFC 3339 instant.", "current_time") from None
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        try:
            zone = ZoneInfo(timezone_name)
        except Exception:
            zone = timezone(timedelta(hours=-7))
        return instant.astimezone(zone).date()

    def _household(self, household_id) -> Household:
        if not isinstance(household_id, str) or not household_id.strip():
            raise _Refuse("invalid_request", "household_id must be a non-blank string such as HH-OKONKWO.", "household_id")
        household = self.config.households.get(household_id)
        if household is None:
            raise _Refuse("not_found", f"No household {household_id} in the register; read list_households for the known ids.", "household_id")
        return household

    def _accounts_for(self, household_id: str, account_id=None) -> List[Account]:
        accounts = [
            self.config.accounts[aid]
            for aid in sorted(self.config.accounts)
            if self.config.accounts[aid].household_id == household_id
        ]
        if account_id is None:
            return accounts
        if not isinstance(account_id, str) or not account_id.strip():
            raise _Refuse("invalid_request", "account_id must be specified as an account of the household or omitted.", "account_id")
        for account in accounts:
            if account.account_id == account_id:
                return [account]
        known = ", ".join(a.account_id for a in accounts)
        raise _Refuse("not_found", f"No account {account_id} in household {household_id}; known accounts are {known}.", "account_id")

    def _entries(self, household_id: str) -> List[RestrictionEntry]:
        return sorted(
            (e for e in self.config.entries.values() if e.household_id == household_id),
            key=lambda e: e.entry_id,
        )

    def _active(self, household_id: str, key: str, account_id: str, day: str) -> List[RestrictionEntry]:
        active = [
            e
            for e in self._entries(household_id)
            if e.key == key and _scope_covers(e.account_scope, account_id) and _covers(e, day)
        ]
        return sorted(active, key=lambda e: (e.effective_date, e.entry_id))

    def _pick_governing(self, active: List[RestrictionEntry], account_id: str) -> Optional[RestrictionEntry]:
        if not active or active[0].key in LIST_KEYS:
            return None

        def rank(entry: RestrictionEntry):
            return (
                1 if entry.expiry_date is not None else 0,
                1 if entry.account_scope == account_id else 0,
                entry.effective_date,
                entry.entry_id,
            )

        return max(active, key=rank)

    def _pick_durable(self, active: List[RestrictionEntry], account_id: str) -> Optional[RestrictionEntry]:
        durables = [e for e in active if e.expiry_date is None]
        if not durables:
            return None
        return max(
            durables,
            key=lambda e: (1 if e.account_scope == account_id else 0, e.effective_date, e.entry_id),
        )

    def _governing(self, household_id: str, key: str, account_id: str, day: str) -> Optional[RestrictionEntry]:
        return self._pick_governing(self._active(household_id, key, account_id, day), account_id)

    def _account_public(self, account: Account) -> dict:
        return {
            "account_id": account.account_id,
            "account_type": account.account_type,
            "label": account.label,
            "currency": account.currency,
        }

    def _compact(self, entry: RestrictionEntry) -> dict:
        return {
            "entry_id": entry.entry_id,
            "value": _entry_value(entry),
            "unit": entry.unit,
            "status": entry.status,
            "account_scope": entry.account_scope,
            "effective_date": entry.effective_date,
            "expiry_date": entry.expiry_date,
            "session_reference": entry.session_reference,
        }

    def _full_entry(self, entry: RestrictionEntry) -> dict:
        return {
            "entry_id": entry.entry_id,
            "household_id": entry.household_id,
            "key": entry.key,
            "account_scope": entry.account_scope,
            "value": _entry_value(entry),
            "unit": entry.unit,
            "status": entry.status,
            "granted_on": entry.granted_on,
            "effective_date": entry.effective_date,
            "expiry_date": entry.expiry_date,
            "supersedes_entry_id": entry.supersedes_entry_id,
            "superseded_on": entry.superseded_on,
            "superseded_by_entry_id": entry.superseded_by_entry_id,
            "revoked_on": entry.revoked_on,
            "revocation_reason": entry.revocation_reason,
            "basis": entry.basis,
            "session_reference": entry.session_reference,
            "recorded_at": entry.recorded_at,
        }

    def _validate_key(self, key) -> str:
        if not isinstance(key, str) or key not in KEY_ORDER:
            accepted = ", ".join(KEY_ORDER)
            raise _Refuse("invalid_request", f"key must be one of {accepted}.", "key")
        return key

    def _validate_scope(self, household: Household, account_scope) -> str:
        if not isinstance(account_scope, str) or not account_scope.strip():
            raise _Refuse("invalid_request", "account_scope must be 'household' or an account_id from list_households.", "account_scope")
        if account_scope == HOUSEHOLD_SCOPE:
            return HOUSEHOLD_SCOPE
        account = self.config.accounts.get(account_scope)
        if account is None or account.household_id != household.household_id:
            known = ", ".join(a.account_id for a in self._accounts_for(household.household_id))
            raise _Refuse("not_found", f"No account {account_scope} in household {household.household_id}; accepted scopes are 'household', {known}.", "account_scope")
        return account.account_id

    def _validate_value(self, key: str, value) -> Tuple[Optional[float], Optional[str]]:
        if key in PERCENT_KEYS:
            return _parse_percent(value, "value"), None
        if key in FLAG_KEYS:
            if not isinstance(value, str) or value.strip() != "prohibited":
                raise _Refuse("invalid_request", 'value for leveraged_borrowing must be the literal "prohibited".', "value")
            return None, "prohibited"
        if not isinstance(value, str) or not value.strip():
            raise _Refuse("invalid_request", "value for excluded_issuers must be a non-blank issuer name or category such as tobacco.", "value")
        return None, value.strip()

    def _session_reference(self, value) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refuse(
                "invalid_request",
                "session_reference must be the non-blank AdvisorSessions identifier of the recorded session that decided this change.",
                "session_reference",
            )
        return value

    def _check_revision(self, household: Household, expected) -> None:
        if expected is None:
            return
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise _Refuse("invalid_request", "expected_register_revision must be an integer revision taken from a read.", "expected_register_revision")
        if expected != household.register_revision:
            raise _Refuse(
                "revision_conflict",
                f"Register revision is {household.register_revision}, not {expected}; re-read before writing.",
                "expected_register_revision",
            )

    def _local_today(self, household: Household) -> str:
        return self._local_date(household.timezone).isoformat()

    def _allocate_entry_id(self, candidate: AdvisorLimitsState) -> str:
        taken = set(candidate.entries.keys())
        seq = candidate.entry_seq
        while True:
            seq += 1
            entry_id = f"{ENTRY_PREFIX}{seq:04d}"
            if entry_id not in taken:
                break
        candidate.entry_seq = seq
        return entry_id

    def _commit(self, candidate: AdvisorLimitsState) -> AdvisorLimitsState:
        try:
            validated = AdvisorLimitsState(**candidate.model_dump())
        except ValidationError as exc:
            raise _Refuse("invalid_request", f"The register rejected the resulting state: {exc.errors()[0].get('msg', 'invalid entry')}.", None) from None
        self.config = validated
        return validated

    def _untouched(self, household_id: str, excluded: List[Optional[str]], today: str) -> List[dict]:
        skip = {entry_id for entry_id in excluded if entry_id}
        return [
            {
                "entry_id": entry.entry_id,
                "key": entry.key,
                "account_scope": entry.account_scope,
                "value": _entry_value(entry),
                "status": entry.status,
                "expiry_date": entry.expiry_date,
            }
            for entry in self._entries(household_id)
            if _covers(entry, today) and entry.entry_id not in skip
        ]

    def _superseded_brief(self, entry_id: Optional[str]) -> Optional[dict]:
        if not entry_id:
            return None
        predecessor = self.config.entries.get(entry_id)
        if predecessor is None:
            return None
        return {
            "entry_id": predecessor.entry_id,
            "key": predecessor.key,
            "value": _entry_value(predecessor),
            "superseded_on": predecessor.superseded_on,
        }

    # ------------------------------------------------------------------ tools
    @tool
    def list_households(self) -> dict:
        """List every household in the register with its accounts and register revision.

        Args:
            None.

        Returns:
            `households`, each carrying household_id, client_display_name, timezone, currency,
            register_revision and accounts[{account_id, account_type, label, currency}]. Those
            identifiers are the arguments every other tool expects; no market values appear.
        """
        households = []
        for household_id in sorted(self.config.households):
            household = self.config.households[household_id]
            households.append(
                {
                    "household_id": household.household_id,
                    "client_display_name": household.client_display_name,
                    "timezone": household.timezone,
                    "currency": household.currency,
                    "register_revision": household.register_revision,
                    "accounts": [
                        self._account_public(account)
                        for account in self._accounts_for(household.household_id)
                    ],
                }
            )
        return {"success": True, "households": households}

    @tool
    def read_register(self, household_id: str, account_id: Optional[str] = None, include_history: bool = False) -> dict:
        """Read what governs the household today, per account and per key, with superseded history kept apart.

        Args:
            household_id: Household to read, from list_households, e.g. HH-OKONKWO.
            account_id: Optional account filter, ACC-OKO-TAX or ACC-OKO-IRA; omit to read both.
            include_history: When true, adds the separated history of superseded, revoked and
                expired entries with their stamps and standing. Defaults to false.

        Returns:
            household_id, register_revision, as_of, timezone, currency, active_entry_count,
            history_entry_count and accounts[].restrictions[] with state (governed or no_entry),
            governing, durable and active_entries; history only when requested. Pure read.
        """
        try:
            if not isinstance(include_history, bool):
                raise _Refuse("invalid_request", "include_history must be true or false.", "include_history")
            household = self._household(household_id)
            accounts = self._accounts_for(household.household_id, account_id)
            today = self._local_today(household)
            entries = self._entries(household.household_id)
            active_ids = [entry.entry_id for entry in entries if _covers(entry, today)]
            history_entries = [entry for entry in entries if entry.entry_id not in active_ids]

            account_blocks = []
            for account in accounts:
                restrictions = []
                for key in KEY_ORDER:
                    active = self._active(household.household_id, key, account.account_id, today)
                    governing = self._pick_governing(active, account.account_id)
                    durable = self._pick_durable(active, account.account_id)
                    restrictions.append(
                        {
                            "key": key,
                            "state": "governed" if active else "no_entry",
                            "governing": self._compact(governing) if governing else None,
                            "durable": self._compact(durable) if durable else None,
                            "active_entries": [self._compact(entry) for entry in active],
                        }
                    )
                account_blocks.append(
                    {
                        "account_id": account.account_id,
                        "account_type": account.account_type,
                        "label": account.label,
                        "restrictions": restrictions,
                    }
                )

            payload = {
                "success": True,
                "household_id": household.household_id,
                "register_revision": household.register_revision,
                "as_of": today,
                "timezone": household.timezone,
                "currency": household.currency,
                "active_entry_count": len(active_ids),
                "history_entry_count": len(history_entries),
                "accounts": account_blocks,
            }
            if include_history:
                payload["history"] = [
                    {
                        "entry_id": entry.entry_id,
                        "key": entry.key,
                        "account_scope": entry.account_scope,
                        "value": _entry_value(entry),
                        "unit": entry.unit,
                        "status": entry.status,
                        "effective_date": entry.effective_date,
                        "expiry_date": entry.expiry_date,
                        "superseded_on": entry.superseded_on,
                        "superseded_by_entry_id": entry.superseded_by_entry_id,
                        "revoked_on": entry.revoked_on,
                        "revocation_reason": entry.revocation_reason,
                        "surface_as_history": True,
                        "standing": _standing_today(entry, today),
                    }
                    for entry in history_entries
                ]
            return payload
        except _Refuse as exc:
            return exc.payload()

    @tool
    def read_register_as_of(
        self,
        household_id: str,
        as_of: DateText,
        account_id: Optional[str] = None,
    ) -> dict:
        """Read which value governed each key and account on a past or projected calendar date.

        Args:
            household_id: Household to read, from list_households.
            as_of: ISO date in the household's zone, e.g. 2026-04-01 for the superseded 12% cap or
                2026-10-01 to confirm the IRA falls back to 8%; dates after today are projections.
            account_id: Optional account filter, ACC-OKO-TAX or ACC-OKO-IRA; omit to read both.

        Returns:
            household_id, as_of, projected, register_revision and accounts[].restrictions[] with
            state, governing_entry_id, governing_value, governing_unit, status_as_of,
            coverage_end (last covered date, reason and what governs next) and active_entries.
        """
        try:
            household = self._household(household_id)
            parsed = _iso_date(as_of, "as_of")
            accounts = self._accounts_for(household.household_id, account_id)
            today = self._local_today(household)
            day = parsed.isoformat()
            projected = day > today

            account_blocks = []
            for account in accounts:
                restrictions = []
                for key in KEY_ORDER:
                    active = self._active(household.household_id, key, account.account_id, day)
                    governing = self._pick_governing(active, account.account_id)
                    restrictions.append(
                        {
                            "key": key,
                            "state": "governed" if active else "no_entry",
                            "governing_entry_id": governing.entry_id if governing else None,
                            "governing_value": _entry_value(governing) if governing else None,
                            "governing_unit": governing.unit if governing else None,
                            "status_as_of": _status_as_of(governing, day) if governing else None,
                            "coverage_end": self._coverage_end(governing, day, household.household_id, account.account_id)
                            if governing
                            else None,
                            "active_entries": [
                                {
                                    "entry_id": entry.entry_id,
                                    "value": _entry_value(entry),
                                    "status": _status_as_of(entry, day),
                                    "account_scope": entry.account_scope,
                                    "effective_date": entry.effective_date,
                                    "expiry_date": entry.expiry_date,
                                }
                                for entry in active
                            ],
                        }
                    )
                account_blocks.append({"account_id": account.account_id, "restrictions": restrictions})

            return {
                "success": True,
                "household_id": household.household_id,
                "as_of": day,
                "projected": projected,
                "timezone": household.timezone,
                "register_revision": household.register_revision,
                "accounts": account_blocks,
            }
        except _Refuse as exc:
            return exc.payload()

    @tool
    def get_entry(self, entry_id: str) -> dict:
        """Resolve one entry id from a tag pointer or session citation to its record and standing.

        Args:
            entry_id: Register entry id to resolve, such as ADL-OKO-0005 from a tag pointer or
                ADL-OKO-0007 from a session citation.

        Returns:
            The full immutable entry plus predecessor_entry_id, successor_entry_id and standing
            (state governing, superseded, revoked, expired or not_yet_effective, since,
            governing_accounts, active_today), which is the recovery path for stale pointers.
        """
        try:
            if not isinstance(entry_id, str) or not entry_id.strip():
                raise _Refuse("invalid_request", "entry_id must be a non-blank entry identifier such as ADL-OKO-0008.", "entry_id")
            entry = self.config.entries.get(entry_id)
            if entry is None:
                raise _Refuse("not_found", f"No restriction entry with id {entry_id}.", "entry_id")
            household = self._household(entry.household_id)
            today = self._local_today(household)
            active_today = _covers(entry, today)

            if entry.effective_date > today:
                state, since = "not_yet_effective", entry.effective_date
            elif entry.revoked_on is not None and today >= entry.revoked_on:
                state, since = "revoked", entry.revoked_on
            elif entry.superseded_on is not None and today >= entry.superseded_on:
                state, since = "superseded", entry.superseded_on
            elif entry.expiry_date is not None and today > entry.expiry_date:
                state, since = "expired", entry.expiry_date
            else:
                state, since = "governing", entry.effective_date

            governing_accounts = []
            if active_today:
                for account in self._accounts_for(household.household_id):
                    if not _scope_covers(entry.account_scope, account.account_id):
                        continue
                    if entry.key in LIST_KEYS:
                        governing_accounts.append(account.account_id)
                    else:
                        winner = self._governing(household.household_id, entry.key, account.account_id, today)
                        if winner is not None and winner.entry_id == entry.entry_id:
                            governing_accounts.append(account.account_id)

            successor_id = entry.superseded_by_entry_id
            if successor_id is None:
                for candidate in self._entries(household.household_id):
                    if candidate.supersedes_entry_id == entry.entry_id:
                        successor_id = candidate.entry_id
                        break

            payload = self._full_entry(entry)
            payload.update(
                {
                    "success": True,
                    "predecessor_entry_id": entry.supersedes_entry_id,
                    "successor_entry_id": successor_id,
                    "standing": {
                        "state": state,
                        "since": since,
                        "governing_accounts": governing_accounts,
                        "active_today": active_today,
                    },
                }
            )
            return payload
        except _Refuse as exc:
            return exc.payload()

    @tool
    def list_expiring_restrictions(self, household_id: str, as_of: DateText, horizon_days: Optional[int] = 90) -> dict:
        """List exceptions that still cover as_of and close within a day horizon.

        Args:
            household_id: Household to inspect, from list_households.
            as_of: ISO date the caller is planning from, e.g. 2026-07-20 for the 2026-07-21 agenda.
            horizon_days: Days after as_of that still count as expiring soon; defaults to 90.

        Returns:
            household_id, as_of, horizon_days, expiring_count and exceptions[] with entry_id, key,
            value, unit, account_scope, effective_date, expiry_date, days_remaining and
            session_reference. Revoked, superseded and already-lapsed exceptions are excluded.
        """
        try:
            household = self._household(household_id)
            parsed = _iso_date(as_of, "as_of")
            if horizon_days is None:
                horizon = 90
            elif isinstance(horizon_days, bool) or not isinstance(horizon_days, int):
                raise _Refuse("invalid_request", "horizon_days must be a whole number of days such as 90.", "horizon_days")
            else:
                horizon = horizon_days
            if horizon < 0:
                raise _Refuse("invalid_request", "horizon_days must be zero or greater.", "horizon_days")
            day = parsed.isoformat()
            horizon_end = (parsed + timedelta(days=horizon)).isoformat()

            rows = []
            for entry in self._entries(household.household_id):
                if entry.status != "exception" or entry.expiry_date is None:
                    continue
                if not _covers(entry, day):
                    continue
                if entry.expiry_date < day or entry.expiry_date > horizon_end:
                    continue
                remaining = (date.fromisoformat(entry.expiry_date) - parsed).days
                rows.append(
                    {
                        "entry_id": entry.entry_id,
                        "key": entry.key,
                        "value": _entry_value(entry),
                        "unit": entry.unit,
                        "account_scope": entry.account_scope,
                        "effective_date": entry.effective_date,
                        "expiry_date": entry.expiry_date,
                        "days_remaining": remaining,
                        "session_reference": entry.session_reference,
                    }
                )
            rows.sort(key=lambda row: (row["expiry_date"], row["entry_id"]))
            return {
                "success": True,
                "household_id": household.household_id,
                "as_of": day,
                "horizon_days": horizon,
                "expiring_count": len(rows),
                "exceptions": rows,
            }
        except _Refuse as exc:
            return exc.payload()

    def _coverage_end(
        self,
        entry: RestrictionEntry,
        day: str,
        household_id: str,
        account_id: str,
    ) -> Optional[dict]:
        ends: List[Tuple[str, str]] = []
        if entry.expiry_date is not None:
            ends.append(((date.fromisoformat(entry.expiry_date) + timedelta(days=1)).isoformat(), "expiry"))
        if entry.superseded_on is not None:
            ends.append((entry.superseded_on, "superseded"))
        if entry.revoked_on is not None:
            ends.append((entry.revoked_on, "revoked"))
        future = sorted(pair for pair in ends if pair[0] > day)
        if not future:
            return None
        next_day, reason = future[0]
        successor = self._governing(household_id, entry.key, account_id, next_day)
        return {
            "last_covered_date": (date.fromisoformat(next_day) - timedelta(days=1)).isoformat(),
            "reason": reason,
            "next_governing_entry_id": successor.entry_id if successor is not None else None,
            "next_governing_value": _entry_value(successor) if successor is not None else None,
        }

    def _overlaid_durable(self, household_id: str, key: str, account_id: str, day: str) -> Optional[RestrictionEntry]:
        return self._pick_durable(self._active(household_id, key, account_id, day), account_id)

    def _durable_brief(self, entry: Optional[RestrictionEntry]) -> Optional[dict]:
        if entry is None:
            return None
        return {
            "entry_id": entry.entry_id,
            "key": entry.key,
            "account_scope": entry.account_scope,
            "value": _entry_value(entry),
            "effective_date": entry.effective_date,
        }

    @tool
    def record_durable_amendment(
        self,
        household_id: str,
        key: str,
        account_scope: str,
        value: str,
        effective_date: DateText,
        session_reference: str,
        expected_register_revision: Optional[int] = None,
    ) -> dict:
        """Record the value that governs a key and scope from today, moving the replaced one to history.

        Args:
            household_id: Household the amendment belongs to, from list_households.
            key: One of single_issuer_cap, sector_cap_utilities, liquidity_floor,
                leveraged_borrowing, excluded_issuers; the unit follows the key.
            account_scope: "household" for both accounts, or one account_id; excluded_issuers is
                household-wide only.
            value: New value as text: a percentage such as "20" or "8.5" for the three percent
                keys, the literal "prohibited" for leveraged_borrowing, or an issuer name or
                category such as "tobacco" for excluded_issuers.
            effective_date: Must equal the current America/Los_Angeles date; backdating and
                forward-dating are refused with the local date named.
            session_reference: AdvisorSessions identifier of the recorded session that decided the
                change, e.g. SESS-OKONKWO-2026-07-21; stored verbatim and never verified here.
            expected_register_revision: Optional revision last seen from a read; the write is
                refused if the register has moved on.

        Returns:
            outcome, register_revision, entry, superseded_entry (entry_id, key, value,
            superseded_on) and untouched_entries[] with the entries this write left unchanged;
            an identical resubmission returns outcome already_recorded and writes nothing.
        """
        try:
            household = self._household(household_id)
            key = self._validate_key(key)
            scope = self._validate_scope(household, account_scope)
            if key in LIST_KEYS and scope != HOUSEHOLD_SCOPE:
                raise _Refuse("invalid_request", f"{key} entries are household-wide list members; account_scope must be 'household'.", "account_scope")
            percent, text = self._validate_value(key, value)
            day = _iso_date(effective_date, "effective_date")
            today = self._local_today(household)
            if day.isoformat() != today:
                raise _Refuse(
                    "invalid_request",
                    f"effective_date must equal the current local date {today} in {household.timezone}; got {day.isoformat()}.",
                    "effective_date",
                )
            session = self._session_reference(session_reference)
            entries = self._entries(household.household_id)

            for existing in entries:
                if (
                    existing.key == key
                    and existing.account_scope == scope
                    and existing.status == "durable"
                    and existing.basis == "recorded_session"
                    and existing.effective_date == today
                    and existing.session_reference == session
                    and existing.value_percent == percent
                    and (existing.value_text or "") == (text or "")
                ):
                    return {
                        "success": True,
                        "outcome": "already_recorded",
                        "register_revision": household.register_revision,
                        "entry": self._full_entry(existing),
                        "superseded_entry": self._superseded_brief(existing.supersedes_entry_id),
                        "untouched_entries": self._untouched(
                            household.household_id, [existing.entry_id, existing.supersedes_entry_id], today
                        ),
                    }

            self._check_revision(household, expected_register_revision)

            predecessor: Optional[RestrictionEntry] = None
            if key in LIST_KEYS:
                duplicates = [
                    entry
                    for entry in entries
                    if entry.key == key
                    and _covers(entry, today)
                    and (entry.value_text or "").strip().lower() == (text or "").strip().lower()
                ]
                if duplicates:
                    raise _Refuse(
                        "conflict",
                        f"{duplicates[0].entry_id} already excludes {text} for {household.household_id} on {today}; revoke that entry instead of recording it again.",
                        "value",
                    )
            else:
                covering = [
                    entry
                    for entry in entries
                    if entry.key == key and entry.account_scope == scope and entry.expiry_date is None and _covers(entry, today)
                ]
                if covering:
                    predecessor = max(covering, key=lambda entry: (entry.effective_date, entry.entry_id))
                    if predecessor.effective_date == today:
                        raise _Refuse(
                            "conflict",
                            f"{key} for {scope} already changed today in {predecessor.entry_id}; revoke that entry instead of recording a second value for the same day.",
                            "value",
                        )

            candidate = self.config.model_copy(deep=True)
            new_id = self._allocate_entry_id(candidate)
            candidate.entries[new_id] = RestrictionEntry(
                entry_id=new_id,
                household_id=household.household_id,
                key=key,
                account_scope=scope,
                value_percent=percent,
                value_text=text,
                unit=_unit_for_key(key),
                status="durable",
                granted_on=today,
                effective_date=today,
                expiry_date=None,
                supersedes_entry_id=predecessor.entry_id if predecessor is not None else None,
                basis="recorded_session",
                session_reference=session,
                recorded_at=self.config.current_time,
            )
            superseded = None
            if predecessor is not None:
                stamped = candidate.entries[predecessor.entry_id]
                stamped.superseded_on = today
                stamped.superseded_by_entry_id = new_id
                superseded = {
                    "entry_id": stamped.entry_id,
                    "key": stamped.key,
                    "value": _entry_value(stamped),
                    "superseded_on": today,
                }
            candidate.households[household.household_id].register_revision += 1
            validated = self._commit(candidate)
            return {
                "success": True,
                "outcome": "created",
                "register_revision": validated.households[household.household_id].register_revision,
                "entry": self._full_entry(validated.entries[new_id]),
                "superseded_entry": superseded,
                "untouched_entries": self._untouched(
                    household.household_id,
                    [new_id, predecessor.entry_id if predecessor is not None else None],
                    today,
                ),
            }
        except _Refuse as exc:
            return exc.payload()

    @tool
    def grant_exception(
        self,
        household_id: str,
        key: str,
        account_id: str,
        value: float,
        effective_date: DateText,
        expiry_date: DateText,
        session_reference: str,
        expected_register_revision: Optional[int] = None,
    ) -> dict:
        """Grant a dated single-account exception that overlays a durable value and lapses on its own.

        Args:
            household_id: Household the exception belongs to, from list_households.
            key: single_issuer_cap, sector_cap_utilities or liquidity_floor; flag and exclusion keys
                cannot carry an exception.
            account_id: The one account covered, ACC-OKO-TAX or ACC-OKO-IRA; household-wide scope is
                refused because that is a durable amendment.
            value: Exception percentage of that account's market value, greater than 0 and at most
                100, with at most two decimals.
            effective_date: Must equal the current America/Los_Angeles date; the exception covers it
                inclusively.
            expiry_date: Last covered date, inclusive, strictly after effective_date; coverage ends
                by date with no further write.
            session_reference: AdvisorSessions identifier of the recorded session granting the
                exception; stored verbatim and never verified here.
            expected_register_revision: Optional revision last seen from a read; the write is refused
                if the register has moved on.

        Returns:
            outcome, register_revision, entry and overlaid_durable (entry_id, key, account_scope,
            value, effective_date); an identical resubmission returns outcome already_recorded.
        """
        try:
            household = self._household(household_id)
            key = self._validate_key(key)
            if key not in PERCENT_KEYS:
                accepted = ", ".join(PERCENT_KEYS)
                raise _Refuse("invalid_request", f"{key} cannot carry an exception; exceptions are allowed only for {accepted}.", "key")
            if account_id is None:
                raise _Refuse("invalid_request", "account_id is required: an exception covers exactly one account.", "account_id")
            account = self._accounts_for(household.household_id, account_id)[0]
            percent = _parse_percent(value, "value")
            effective = _iso_date(effective_date, "effective_date")
            expires = _iso_date(expiry_date, "expiry_date")
            today = self._local_today(household)
            if effective.isoformat() != today:
                raise _Refuse(
                    "invalid_request",
                    f"effective_date must equal the current local date {today} in {household.timezone}; got {effective.isoformat()}.",
                    "effective_date",
                )
            if expires <= effective:
                raise _Refuse(
                    "invalid_request",
                    f"expiry_date must be strictly after effective_date {today}; an exception needs an inclusive last covered date.",
                    "expiry_date",
                )
            session = self._session_reference(session_reference)
            effective_s = effective.isoformat()
            expiry_s = expires.isoformat()
            entries = self._entries(household.household_id)

            for existing in entries:
                if (
                    existing.key == key
                    and existing.status == "exception"
                    and existing.account_scope == account.account_id
                    and existing.effective_date == effective_s
                    and existing.expiry_date == expiry_s
                    and existing.session_reference == session
                    and existing.value_percent == percent
                ):
                    return {
                        "success": True,
                        "outcome": "already_recorded",
                        "register_revision": household.register_revision,
                        "entry": self._full_entry(existing),
                        "overlaid_durable": self._durable_brief(
                            self._overlaid_durable(household.household_id, key, account.account_id, today)
                        ),
                    }

            self._check_revision(household, expected_register_revision)

            overlaid = self._overlaid_durable(household.household_id, key, account.account_id, today)
            if overlaid is None:
                raise _Refuse(
                    "conflict",
                    f"No durable {key} entry covers {account.account_id} on {today}; record a durable value before overlaying an exception.",
                    "key",
                )
            for existing in entries:
                if existing.status != "exception" or existing.revoked_on is not None:
                    continue
                if existing.key != key or existing.account_scope != account.account_id:
                    continue
                if existing.expiry_date is None:
                    continue
                if existing.effective_date <= expiry_s and effective_s <= existing.expiry_date:
                    raise _Refuse(
                        "conflict",
                        f"An exception for {key} on {account.account_id} already covers {existing.effective_date} to {existing.expiry_date}; keep one window per key and account.",
                        "expiry_date",
                    )

            candidate = self.config.model_copy(deep=True)
            new_id = self._allocate_entry_id(candidate)
            candidate.entries[new_id] = RestrictionEntry(
                entry_id=new_id,
                household_id=household.household_id,
                key=key,
                account_scope=account.account_id,
                value_percent=percent,
                unit=_unit_for_key(key),
                status="exception",
                granted_on=today,
                effective_date=effective_s,
                expiry_date=expiry_s,
                basis="recorded_session",
                session_reference=session,
                recorded_at=self.config.current_time,
            )
            candidate.households[household.household_id].register_revision += 1
            validated = self._commit(candidate)
            return {
                "success": True,
                "outcome": "created",
                "register_revision": validated.households[household.household_id].register_revision,
                "entry": self._full_entry(validated.entries[new_id]),
                "overlaid_durable": self._durable_brief(
                    self._overlaid_durable(household.household_id, key, account.account_id, today)
                ),
            }
        except _Refuse as exc:
            return exc.payload()

    @tool
    def revoke_entry(
        self,
        entry_id: str,
        reason_code: str,
        session_reference: str,
        expected_register_revision: Optional[int] = None,
    ) -> dict:
        """Retire an entry that still covers today, keeping it readable in history and as-of reads.

        Args:
            entry_id: Entry to retire, from a read, a get_entry result or a tag pointer, such as
                ADL-OKO-0008.
            reason_code: client_withdrew, mistaken_entry or no_longer_applicable.
            session_reference: AdvisorSessions identifier of the recorded session behind the
                revocation; stored verbatim and never verified here.
            expected_register_revision: Optional revision last seen from a read; the write is refused
                if the register has moved on.

        Returns:
            register_revision, the revoked_entry with its revoked_on and revocation_reason, and
            resolution_after[] naming, per affected account, the governing entry and value that now
            applies or no_entry when nothing covers the key.
        """
        try:
            if not isinstance(entry_id, str) or not entry_id.strip():
                raise _Refuse("invalid_request", "entry_id must be a non-blank entry identifier such as ADL-OKO-0008.", "entry_id")
            entry = self.config.entries.get(entry_id)
            if entry is None:
                raise _Refuse("not_found", f"No restriction entry with id {entry_id}.", "entry_id")
            reasons = ("client_withdrew", "mistaken_entry", "no_longer_applicable")
            if not isinstance(reason_code, str) or reason_code not in reasons:
                raise _Refuse(
                    "invalid_request",
                    "reason_code must be client_withdrew, mistaken_entry or no_longer_applicable.",
                    "reason_code",
                )
            session = self._session_reference(session_reference)
            household = self._household(entry.household_id)
            today = self._local_today(household)
            if entry.status == "revoked":
                raise _Refuse("conflict", f"Entry {entry_id} was already revoked on {entry.revoked_on}; nothing changes.", "entry_id")
            if not _covers(entry, today):
                standing = _standing_today(entry, today)
                raise _Refuse(
                    "conflict",
                    f"Entry {entry_id} is {standing} on {today} and cannot be revoked; only an entry that still covers today can be retired.",
                    "entry_id",
                )
            self._check_revision(household, expected_register_revision)

            candidate = self.config.model_copy(deep=True)
            target = candidate.entries[entry_id]
            target.status = "revoked"
            target.revoked_on = today
            target.revocation_reason = reason_code
            target.session_reference = session
            candidate.households[household.household_id].register_revision += 1
            validated = self._commit(candidate)
            revoked = validated.entries[entry_id]
            if revoked.account_scope == HOUSEHOLD_SCOPE:
                affected = [account.account_id for account in self._accounts_for(household.household_id)]
            else:
                affected = [revoked.account_scope]
            resolution = []
            for account_id in affected:
                active = self._active(household.household_id, revoked.key, account_id, today)
                governing = self._pick_governing(active, account_id)
                resolution.append(
                    {
                        "account_id": account_id,
                        "state": "governed" if active else "no_entry",
                        "governing_entry_id": governing.entry_id if governing is not None else None,
                        "governing_value": _entry_value(governing) if governing is not None else None,
                    }
                )
            return {
                "success": True,
                "register_revision": validated.households[household.household_id].register_revision,
                "revoked_entry": self._full_entry(revoked),
                "resolution_after": resolution,
            }
        except _Refuse as exc:
            return exc.payload()


TOOL_CLASS = AdvisorLimits
