"""MediaDesk - Camino Media's media-buyer console for connected ad channel accounts."""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on tzdata availability
    from zoneinfo import ZoneInfo

    _DENVER = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER = timezone(timedelta(hours=-6))

OPENING_INSTANT = "2026-07-20T15:00:00+00:00"
LIVE_CAMPAIGN = "RGO-TRAIL26"

CHANNEL_CODES = ("PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO")
CONVERSION_TYPE_CODES = ("LEAD_SUBMIT", "PURCHASE")
TRACKING_SOURCE_CODES = ("TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO")
RECEIPT_OUTCOMES = ("ACCEPTED", "DUPLICATE", "REJECTED")
REJECTION_REASON_CODES = (
    "ACCOUNT_NOT_FOUND",
    "ACCOUNT_NOT_LIVE",
    "ACCOUNT_UNFUNDED",
    "CAMPAIGN_NOT_LINKED",
    "SOURCE_CODE_MISMATCH",
    "CONVERSION_TYPE_NOT_ENABLED",
    "ORDER_REFERENCE_REQUIRED",
    "ATTRIBUTION_CONFLICT",
    "VALUE_INVALID",
    "EVENT_TIME_IN_FUTURE",
)
VOID_REASON_CODES = (
    "CONSENT_REVOKED",
    "ATTRIBUTION_CORRECTED",
    "SUBMISSION_ERROR",
    "DUPLICATE_ENTRY",
)
ACCOUNT_STATUSES = ("LIVE", "PAUSED", "SUSPENDED", "CLOSED")
FUNDING_STATUSES = ("FUNDED", "UNFUNDED")
SPEND_CORRECTION_REASON_CODES = (
    "SPEND_MISREPORTED",
    "PLATFORM_RESTATEMENT",
    "DUPLICATE_CHARGE",
    "DATA_ENTRY_ERROR",
)


# --------------------------------------------------------------------------- #
# small value helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> Optional[datetime]:
    """Parse an offset-aware ISO-8601 instant; naive or malformed text yields None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _local_date_of(instant: datetime) -> str:
    return instant.astimezone(_DENVER).date().isoformat()


def _parse_local_date(value: str) -> Optional[str]:
    """Accept only a strict YYYY-MM-DD local date that round-trips exactly."""
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return value


def _money_to_cents(value, *, allow_zero: bool = True) -> Optional[int]:
    """Convert a JSON number of USD with at most two decimals into integer cents."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite():
        return None
    try:
        quantized = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, OverflowError):
        return None
    if amount != quantized:
        return None
    if amount < 0:
        return None
    if amount == 0 and not allow_zero:
        return None
    return int((amount * 100).to_integral_value())


def _usd(cents: Optional[int]) -> Optional[float]:
    if cents is None:
        return None
    return float(Decimal(int(cents)) / Decimal(100))


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class ChannelAccount(BaseModel):
    account_reference: str
    channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
    external_account_id: Optional[str] = None
    tracking_source_code: Literal["TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO"]
    campaign_reference: Optional[str] = None
    active_from: Optional[str] = None
    enabled_conversion_type_codes: List[Literal["LEAD_SUBMIT", "PURCHASE"]] = Field(
        default_factory=list
    )
    status: Literal["LIVE", "PAUSED", "SUSPENDED", "CLOSED"] = "LIVE"
    funding_status: Literal["FUNDED", "UNFUNDED"] = "UNFUNDED"
    daily_budget_cents: int = Field(ge=0)
    currency_code: Literal["USD"] = "USD"
    opened_on: str
    created_at: str
    updated_at: str
    closed_at: Optional[str] = None


class DailySpend(BaseModel):
    spend_id: str
    account_reference: str
    campaign_reference: Optional[str] = None
    service_date: str
    revision: int = Field(ge=1)
    amount_cents: int = Field(ge=0)
    superseded_amount_cents: Optional[int] = None
    correction_reason_code: Optional[str] = None
    correction_note: Optional[str] = None
    recorded_at: str
    supersedes_spend_id: Optional[str] = None


class ConversionSubmission(BaseModel):
    submission_id: str
    submission_reference: str
    attempt_number: int = Field(ge=1)
    campaign_reference: str
    channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
    tracking_source_code: Literal["TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO"]
    conversion_type_code: Literal["LEAD_SUBMIT", "PURCHASE"]
    client_order_reference: Optional[str] = None
    event_time: str
    value_usd_input: Optional[str] = None
    value_cents: Optional[int] = None
    customer_email: Optional[str] = None
    audience_snapshot_version: Optional[str] = None
    account_reference: Optional[str] = None
    received_at: str
    latest_receipt_reference: Optional[str] = None


class ConversionReceipt(BaseModel):
    receipt_reference: str
    submission_id: str
    submission_reference: str
    account_reference: Optional[str] = None
    campaign_reference: str
    channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
    conversion_type_code: Literal["LEAD_SUBMIT", "PURCHASE"]
    client_order_reference: Optional[str] = None
    outcome: Literal["ACCEPTED", "DUPLICATE", "REJECTED"]
    reason_code: Optional[str] = None
    value_cents: Optional[int] = None
    event_time: str
    audience_snapshot_version: Optional[str] = None
    original_receipt_reference: Optional[str] = None
    original_account_reference: Optional[str] = None
    issued_at: str
    voided: bool = False
    void_reason_code: Optional[str] = None
    void_note: Optional[str] = None
    voided_at: Optional[str] = None


def _opening_accounts() -> Dict[str, ChannelAccount]:
    stamp = OPENING_INSTANT
    rows = [
        dict(
            account_reference="MDA-1001",
            channel_code="PAID_SEARCH",
            external_account_id="customers/4829137765",
            tracking_source_code="TRAIL-SEARCH",
            campaign_reference=LIVE_CAMPAIGN,
            active_from="2026-07-20",
            enabled_conversion_type_codes=["PURCHASE", "LEAD_SUBMIT"],
            status="LIVE",
            funding_status="FUNDED",
            daily_budget_cents=25000,
            opened_on="2026-07-15",
        ),
        dict(
            account_reference="MDA-1002",
            channel_code="PAID_SOCIAL",
            external_account_id="act_7392150486",
            tracking_source_code="TRAIL-SOCIAL",
            campaign_reference=LIVE_CAMPAIGN,
            active_from="2026-07-20",
            enabled_conversion_type_codes=["PURCHASE"],
            status="LIVE",
            funding_status="FUNDED",
            daily_budget_cents=12000,
            opened_on="2026-07-15",
        ),
        dict(
            account_reference="MDA-1003",
            channel_code="LOCAL_RADIO",
            external_account_id="RADIO-SANTAFE-2201",
            tracking_source_code="TRAIL-RADIO",
            campaign_reference=LIVE_CAMPAIGN,
            active_from="2026-07-20",
            enabled_conversion_type_codes=["PURCHASE"],
            status="LIVE",
            funding_status="FUNDED",
            daily_budget_cents=30000,
            opened_on="2026-07-15",
        ),
    ]
    return {
        row["account_reference"]: ChannelAccount(
            created_at=stamp, updated_at=stamp, currency_code="USD", **row
        )
        for row in rows
    }


def _opening_spend() -> Dict[str, DailySpend]:
    stamp = OPENING_INSTANT
    rows = [
        ("SPND-1001", "MDA-1001", 12845),
        ("SPND-1002", "MDA-1002", 8620),
        ("SPND-1003", "MDA-1003", 25000),
    ]
    return {
        spend_id: DailySpend(
            spend_id=spend_id,
            account_reference=account_reference,
            campaign_reference=LIVE_CAMPAIGN,
            service_date="2026-07-20",
            revision=1,
            amount_cents=amount_cents,
            recorded_at=stamp,
        )
        for spend_id, account_reference, amount_cents in rows
    }


class MediaDeskState(BaseModel):
    current_time: str = OPENING_INSTANT
    timezone_name: str = "America/Denver"
    currency_code: str = "USD"
    accounts: Dict[str, ChannelAccount] = Field(default_factory=_opening_accounts)
    daily_spend: Dict[str, DailySpend] = Field(default_factory=_opening_spend)
    submissions: Dict[str, ConversionSubmission] = Field(default_factory=dict)
    receipts: Dict[str, ConversionReceipt] = Field(default_factory=dict)
    account_seq: int = 1003
    spend_seq: int = 1003
    submission_seq: int = 1000
    receipt_seq: int = 1000


AUTHORING_POLICY = {
    "seed": ["/accounts", "/daily_spend"],
    "advance": [
        "/accounts/*/status",
        "/accounts/*/funding_status",
        "/accounts/*/daily_budget_cents",
        "/accounts/*/closed_at",
        "/accounts/*/updated_at",
    ],
    "protected": [
        "/current_time",
        "/accounts/*/account_reference",
        "/accounts/*/channel_code",
        "/accounts/*/tracking_source_code",
        "/submissions",
        "/receipts",
    ],
    "collections": {
        "/accounts": {
            "key": "account_reference",
            "counter": "/account_seq",
            "counter_prefix": "MDA-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/daily_spend": {
            "key": "spend_id",
            "counter": "/spend_seq",
            "counter_prefix": "SPND-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/submissions": {
            "key": "submission_id",
            "counter": "/submission_seq",
            "counter_prefix": "SUB-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/receipts": {
            "key": "receipt_reference",
            "counter": "/receipt_seq",
            "counter_prefix": "RCPT-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits; the host owns paths, clocks and counters."""
    accounts = after.get("accounts") or {}
    spends = after.get("daily_spend") or {}

    slots: Dict[Tuple[str, str], str] = {}
    live_sources: Dict[str, str] = {}
    for key, account in accounts.items():
        if account.get("account_reference") != key:
            raise ValueError(
                f"account {key}: account_reference must equal its dictionary key, "
                f"got {account.get('account_reference')!r}"
            )
        campaign = account.get("campaign_reference")
        # A CLOSED account retires out of the campaign/channel slot so a replacement may take it.
        if campaign and account.get("status") != "CLOSED":
            slot = (campaign, account.get("channel_code"))
            if slot in slots:
                raise ValueError(
                    f"account {key}: campaign {campaign} already has a {account.get('channel_code')} "
                    f"account ({slots[slot]}); one account per channel code per campaign"
                )
            slots[slot] = key
        if account.get("status") == "LIVE":
            source = account.get("tracking_source_code")
            if source in live_sources:
                raise ValueError(
                    f"account {key}: tracking_source_code {source} is already carried by live "
                    f"account {live_sources[source]}; a live source code must be unique"
                )
            live_sources[source] = key

    revisions: Dict[Tuple[str, str], Dict[int, dict]] = {}
    for key, row in spends.items():
        if row.get("spend_id") != key:
            raise ValueError(f"spend {key}: spend_id must equal its dictionary key")
        account_reference = row.get("account_reference")
        if account_reference not in accounts:
            raise ValueError(
                f"spend {key}: account_reference {account_reference!r} does not exist; "
                f"use one of {sorted(accounts)}"
            )
        slot = (account_reference, row.get("service_date"))
        chain = revisions.setdefault(slot, {})
        number = row.get("revision")
        if number in chain:
            raise ValueError(
                f"spend {key}: account {account_reference} already has a "
                f"{row.get('service_date')} row at revision {number} "
                f"({chain[number]['spend_id']}); revisions must be distinct"
            )
        chain[number] = row

    for slot, chain in revisions.items():
        account_reference, service_date = slot
        if 1 not in chain:
            raise ValueError(
                f"spend on {account_reference} for {service_date}: revision 1 is missing; "
                "a revision chain must start at 1"
            )
        if sorted(chain) != list(range(1, len(chain) + 1)):
            raise ValueError(
                f"spend on {account_reference} for {service_date}: revisions "
                f"{sorted(chain)} must be contiguous from 1"
            )
        previous = chain[1]
        for number in sorted(chain):
            row = chain[number]
            if number == 1:
                continue
            if row.get("supersedes_spend_id") != previous.get("spend_id"):
                raise ValueError(
                    f"spend {row.get('spend_id')}: revision {number} on {account_reference} "
                    f"for {service_date} must supersede {previous.get('spend_id')} "
                    f"(revision {number - 1}), got {row.get('supersedes_spend_id')!r}"
                )
            if row.get("superseded_amount_cents") != previous.get("amount_cents"):
                raise ValueError(
                    f"spend {row.get('spend_id')}: revision {number} on {account_reference} "
                    f"for {service_date} must carry superseded_amount_cents "
                    f"{previous.get('amount_cents')!r}, got "
                    f"{row.get('superseded_amount_cents')!r}"
                )
            previous = row

    for name in ("submissions", "receipts"):
        if (after.get(name) or {}) != (before.get(name) or {}):
            raise ValueError(
                f"{name} are written only by receive_conversion_submission / "
                f"void_conversion_receipt; Seed and Advance must not change them"
            )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class MediaDesk:
    """Camino Media's media-buyer console for connected ad channel accounts."""

    def __init__(self, config: dict):
        self.config = MediaDeskState(**config)

    # ------------------------------------------------------------- utilities
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        parsed = _parse_instant(self.config.current_time)
        return parsed or datetime(2026, 7, 20, 15, 0, tzinfo=timezone.utc)

    def _today(self) -> str:
        return _local_date_of(self._now_dt())

    def _err(self, code: str, message: str) -> dict:
        return {"success": False, "error": {"code": code, "message": message}}

    def _check_page(self, limit, offset) -> Optional[dict]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._err("INVALID_ARGUMENT", "limit must be a positive integer")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._err("INVALID_ARGUMENT", "offset must be a non-negative integer")
        return None

    def _peek_id(self, prefix: str, seq_attr: str, taken) -> Tuple[str, int]:
        seq = int(getattr(self.config, seq_attr))
        while True:
            seq += 1
            candidate = f"{prefix}{seq}"
            if candidate not in taken:
                return candidate, seq

    def _account_view(self, account: ChannelAccount) -> dict:
        return {
            "account_reference": account.account_reference,
            "channel_code": account.channel_code,
            "external_account_id": account.external_account_id,
            "tracking_source_code": account.tracking_source_code,
            "campaign_reference": account.campaign_reference,
            "active_from": account.active_from,
            "enabled_conversion_type_codes": list(account.enabled_conversion_type_codes),
            "status": account.status,
            "funding_status": account.funding_status,
            "daily_budget_usd": _usd(account.daily_budget_cents),
            "currency_code": account.currency_code,
            "opened_on": account.opened_on,
            "closed_at": account.closed_at,
            "created_at": account.created_at,
            "updated_at": account.updated_at,
        }

    def _current_spend_map(self) -> Dict[Tuple[str, str], DailySpend]:
        current: Dict[Tuple[str, str], DailySpend] = {}
        for row in self.config.daily_spend.values():
            slot = (row.account_reference, row.service_date)
            held = current.get(slot)
            if held is None or row.revision > held.revision:
                current[slot] = row
        return current

    def _spend_view(self, row: DailySpend, current: Optional[DailySpend] = None) -> dict:
        if current is None:
            current = self._current_spend_map().get((row.account_reference, row.service_date))
        return {
            "spend_id": row.spend_id,
            "account_reference": row.account_reference,
            "campaign_reference": row.campaign_reference,
            "service_date": row.service_date,
            "revision": row.revision,
            "amount_usd": _usd(row.amount_cents),
            "amount_micros": row.amount_cents * 10000,
            "superseded_amount_usd": _usd(row.superseded_amount_cents),
            "correction_reason_code": row.correction_reason_code,
            "correction_note": row.correction_note,
            "supersedes_spend_id": row.supersedes_spend_id,
            "recorded_at": row.recorded_at,
            "is_current": bool(current is not None and current.spend_id == row.spend_id),
        }

    def _submission_view(self, submission: ConversionSubmission) -> dict:
        return {
            "submission_id": submission.submission_id,
            "submission_reference": submission.submission_reference,
            "attempt_number": submission.attempt_number,
            "campaign_reference": submission.campaign_reference,
            "channel_code": submission.channel_code,
            "tracking_source_code": submission.tracking_source_code,
            "conversion_type_code": submission.conversion_type_code,
            "client_order_reference": submission.client_order_reference,
            "event_time": submission.event_time,
            "value_usd": _usd(submission.value_cents),
            "value_usd_input": submission.value_usd_input,
            "customer_email": submission.customer_email,
            "audience_snapshot_version": submission.audience_snapshot_version,
            "account_reference": submission.account_reference,
            "received_at": submission.received_at,
            "latest_receipt_reference": submission.latest_receipt_reference,
        }

    def _receipt_view(self, receipt: ConversionReceipt) -> dict:
        submission = self.config.submissions.get(receipt.submission_id)
        return {
            "receipt_reference": receipt.receipt_reference,
            "submission_reference": receipt.submission_reference,
            "account_reference": receipt.account_reference,
            "campaign_reference": receipt.campaign_reference,
            "channel_code": receipt.channel_code,
            "conversion_type_code": receipt.conversion_type_code,
            "client_order_reference": receipt.client_order_reference,
            "outcome": receipt.outcome,
            "reason_code": receipt.reason_code,
            "value_usd": _usd(receipt.value_cents),
            "dedup_key": (
                None
                if receipt.client_order_reference is None
                else f"{receipt.client_order_reference}|{receipt.conversion_type_code}"
            ),
            "original_receipt_reference": receipt.original_receipt_reference,
            "original_account_reference": receipt.original_account_reference,
            "attribution": {
                "campaign_reference": receipt.campaign_reference,
                "channel_code": receipt.channel_code,
                "audience_snapshot_version": receipt.audience_snapshot_version,
            },
            "event_time": receipt.event_time,
            "issued_at": receipt.issued_at,
            "voided": receipt.voided,
            "void_reason_code": receipt.void_reason_code,
            "void_note": receipt.void_note,
            "voided_at": receipt.voided_at,
            "submission": None if submission is None else self._submission_view(submission),
        }

    def _dedup_holder(self, order_reference: str, type_code: str) -> Optional[ConversionReceipt]:
        for receipt in sorted(
            self.config.receipts.values(), key=lambda r: r.receipt_reference
        ):
            if (
                receipt.outcome == "ACCEPTED"
                and not receipt.voided
                and receipt.client_order_reference == order_reference
                and receipt.conversion_type_code == type_code
            ):
                return receipt
        return None

    # ------------------------------------------------------------------ tools
    @tool
    def get_reference_data(self) -> dict:
        """Return MediaDesk's closed catalogues before other calls.

        Reads the fixed local reference data: shared channel codes, conversion type codes,
        tracking source codes, receipt outcomes, rejection and void reason codes, account and
        funding statuses, spend correction reason codes, the currency and the local timezone.

        Args:
            None: This call takes no arguments.

        Returns:
            A dict with `success` and one list per catalogue, plus `currency_code` USD and
            `timezone_name` America/Denver; no state is changed.
        """
        return {
            "success": True,
            "channel_codes": list(CHANNEL_CODES),
            "conversion_type_codes": list(CONVERSION_TYPE_CODES),
            "tracking_source_codes": list(TRACKING_SOURCE_CODES),
            "receipt_outcomes": list(RECEIPT_OUTCOMES),
            "rejection_reason_codes": list(REJECTION_REASON_CODES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "spend_correction_reason_codes": list(SPEND_CORRECTION_REASON_CODES),
            "account_statuses": list(ACCOUNT_STATUSES),
            "funding_statuses": list(FUNDING_STATUSES),
            "currency_code": self.config.currency_code,
            "timezone_name": self.config.timezone_name,
            "current_time": self._now(),
            "local_date": self._today(),
        }

    @tool
    def list_channel_accounts(
        self,
        campaign_reference: Optional[str] = None,
        channel_code: Optional[
            Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
        ] = None,
        status: Optional[Literal["LIVE", "PAUSED", "SUSPENDED", "CLOSED"]] = None,
        funding_status: Optional[Literal["FUNDED", "UNFUNDED"]] = None,
        tracking_source_code: Optional[
            Literal["TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO"]
        ] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List connected channel accounts with AND-combined filters.

        Args:
            campaign_reference: Only accounts linked to this campaign, e.g. `RGO-TRAIL26`.
            channel_code: Only this shared channel code.
            status: Only accounts in this local status; CLOSED accounts stay readable.
            funding_status: Only `FUNDED` or `UNFUNDED` accounts.
            tracking_source_code: Only the account carrying this source code.
            limit: Page size, 1-200, default 50.
            offset: Number of matching accounts to skip, default 0.

        Returns:
            A dict with `accounts` (each with account_reference, channel_code, tracking_source_code,
            campaign_reference, status, funding_status, daily_budget_usd, enabled types),
            `total`, `limit` and `offset`.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if limit > 200:
            return self._err("INVALID_ARGUMENT", "limit must not exceed 200")
        for value, allowed, label in (
            (channel_code, CHANNEL_CODES, "channel_code"),
            (status, ACCOUNT_STATUSES, "status"),
            (funding_status, FUNDING_STATUSES, "funding_status"),
            (tracking_source_code, TRACKING_SOURCE_CODES, "tracking_source_code"),
        ):
            if value is not None and value not in allowed:
                return self._err(
                    "INVALID_ARGUMENT", f"{label} must be one of {list(allowed)}"
                )
        rows = []
        for account in sorted(
            self.config.accounts.values(), key=lambda a: a.account_reference
        ):
            if campaign_reference is not None and account.campaign_reference != campaign_reference:
                continue
            if channel_code is not None and account.channel_code != channel_code:
                continue
            if status is not None and account.status != status:
                continue
            if funding_status is not None and account.funding_status != funding_status:
                continue
            if (
                tracking_source_code is not None
                and account.tracking_source_code != tracking_source_code
            ):
                continue
            rows.append(self._account_view(account))
        return {
            "success": True,
            "accounts": rows[offset : offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def get_channel_account(
        self, account_reference: str, service_date: Optional[str] = None
    ) -> dict:
        """Read one channel account with its link, gates and a day's current spend.

        Args:
            account_reference: The `MDA-####` reference returned by list_channel_accounts or
                create_channel_account.
            service_date: America/Denver service date as YYYY-MM-DD; defaults to today's local date.

        Returns:
            A dict with `account` (link, status, funding, budget, enabled conversion types) and
            `current_spend` holding that date's newest revision, or null when none is recorded.
        """
        account = self.config.accounts.get(account_reference)
        if account is None:
            return self._err(
                "ACCOUNT_NOT_FOUND", f"no channel account {account_reference!r} on this desk"
            )
        if service_date is None:
            day = self._today()
        else:
            day = _parse_local_date(service_date)
            if day is None:
                return self._err(
                    "INVALID_ARGUMENT", "service_date must be a calendar date formatted YYYY-MM-DD"
                )
        row = self._current_spend_map().get((account_reference, day))
        return {
            "success": True,
            "account": self._account_view(account),
            "service_date": day,
            "current_spend": None if row is None else self._spend_view(row, row),
        }
    @tool
    def create_channel_account(
        self,
        channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"],
        tracking_source_code: Literal["TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO"],
        enabled_conversion_type_codes: List[str],
        daily_budget_usd: float,
        campaign_reference: Optional[str] = None,
        external_account_id: Optional[str] = None,
        active_from: Optional[str] = None,
        status: Literal["LIVE", "PAUSED", "SUSPENDED"] = "LIVE",
        funding_status: Literal["FUNDED", "UNFUNDED"] = "FUNDED",
    ) -> dict:
        """Connect a new channel account and mint the reference spend and receipts cite.

        Args:
            channel_code: Shared channel code; at most one non-CLOSED account per channel code per
                campaign, so a retired (CLOSED) account frees its slot for a replacement.
            tracking_source_code: Exactly one shared source code; must be unique among LIVE accounts.
            enabled_conversion_type_codes: Non-empty subset of LEAD_SUBMIT, PURCHASE.
            daily_budget_usd: USD daily budget, at most two decimals and greater than zero.
            campaign_reference: Campaign the account serves, e.g. `RGO-TRAIL26`; omit to leave it
                unlinked until link_channel_account.
            external_account_id: Opaque platform-side account id; stored and echoed unchanged.
            active_from: America/Denver local date YYYY-MM-DD the link starts; defaults to today.
            status: Starting status, LIVE by default; CLOSED cannot be requested here.
            funding_status: FUNDED by default.

        Returns:
            A dict with `account` carrying the new `account_reference` (MDA-nnnn) plus the link,
            gates and budget; use it for spend, receipts and reports.
        """
        if channel_code not in CHANNEL_CODES:
            return self._err("INVALID_ARGUMENT", f"channel_code must be one of {list(CHANNEL_CODES)}")
        if tracking_source_code not in TRACKING_SOURCE_CODES:
            return self._err(
                "INVALID_ARGUMENT",
                f"tracking_source_code must be one of {list(TRACKING_SOURCE_CODES)}",
            )
        if not isinstance(enabled_conversion_type_codes, list) or not enabled_conversion_type_codes:
            return self._err(
                "INVALID_ARGUMENT",
                "enabled_conversion_type_codes must be a non-empty list of "
                f"{list(CONVERSION_TYPE_CODES)}",
            )
        enabled: List[str] = []
        for code in enabled_conversion_type_codes:
            if code not in CONVERSION_TYPE_CODES:
                return self._err(
                    "INVALID_ARGUMENT",
                    f"enabled conversion type {code!r} is not one of {list(CONVERSION_TYPE_CODES)}",
                )
            if code not in enabled:
                enabled.append(code)
        if status not in ACCOUNT_STATUSES or status == "CLOSED":
            return self._err(
                "INVALID_ARGUMENT", "a new account may start LIVE, PAUSED or SUSPENDED only"
            )
        if funding_status not in FUNDING_STATUSES:
            return self._err("INVALID_ARGUMENT", f"funding_status must be one of {list(FUNDING_STATUSES)}")
        budget_cents = _money_to_cents(daily_budget_usd, allow_zero=False)
        if budget_cents is None:
            return self._err(
                "INVALID_ARGUMENT",
                "daily_budget_usd must be a positive USD amount with at most two decimals",
            )
        if external_account_id is not None and not isinstance(external_account_id, str):
            return self._err("INVALID_ARGUMENT", "external_account_id must be text when supplied")
        if active_from is None:
            start = self._today()
        else:
            start = _parse_local_date(active_from)
            if start is None:
                return self._err(
                    "INVALID_ARGUMENT", "active_from must be a calendar date formatted YYYY-MM-DD"
                )
        if campaign_reference is not None and not isinstance(campaign_reference, str):
            return self._err("INVALID_ARGUMENT", "campaign_reference must be text when supplied")
        for account in self.config.accounts.values():
            if (
                campaign_reference is not None
                and account.campaign_reference == campaign_reference
                and account.channel_code == channel_code
                and account.status != "CLOSED"
            ):
                return self._err(
                    "CHANNEL_CODE_ALREADY_CONNECTED",
                    f"campaign {campaign_reference} already has a {channel_code} account "
                    f"({account.account_reference}); one account per channel code per campaign",
                )
            if (
                account.status == "LIVE"
                and status == "LIVE"
                and account.tracking_source_code == tracking_source_code
            ):
                return self._err(
                    "SOURCE_CODE_IN_USE",
                    f"tracking_source_code {tracking_source_code} is already carried by live "
                    f"account {account.account_reference}",
                )
        reference, seq = self._peek_id("MDA-", "account_seq", self.config.accounts)
        stamp = self._now()
        account = ChannelAccount(
            account_reference=reference,
            channel_code=channel_code,
            external_account_id=external_account_id,
            tracking_source_code=tracking_source_code,
            campaign_reference=campaign_reference,
            active_from=start if campaign_reference is not None else None,
            enabled_conversion_type_codes=enabled,
            status=status,
            funding_status=funding_status,
            daily_budget_cents=budget_cents,
            currency_code="USD",
            opened_on=self._today(),
            created_at=stamp,
            updated_at=stamp,
        )
        self.config.accounts[reference] = account
        self.config.account_seq = seq
        return {"success": True, "account": self._account_view(account)}

    @tool
    def link_channel_account(
        self,
        account_reference: str,
        campaign_reference: Optional[str] = None,
        active_from: Optional[str] = None,
    ) -> dict:
        """Link an account to a campaign, or clear its link.

        Args:
            account_reference: The `MDA-####` account to link.
            campaign_reference: Campaign to serve, e.g. `RGO-TRAIL26`; pass null to unlink the
                account from its campaign.
            active_from: America/Denver local date YYYY-MM-DD the link starts; defaults to today
                and is cleared when unlinking.

        Returns:
            A dict with the updated `account`; existing spend rows and receipts are untouched and
            keep the campaign they were recorded under.
        """
        account = self.config.accounts.get(account_reference)
        if account is None:
            return self._err(
                "ACCOUNT_NOT_FOUND", f"no channel account {account_reference!r} on this desk"
            )
        if account.status == "CLOSED":
            return self._err(
                "ACCOUNT_CLOSED", f"account {account_reference} is CLOSED and cannot be re-linked"
            )
        if campaign_reference is None:
            account.campaign_reference = None
            account.active_from = None
            account.updated_at = self._now()
            return {"success": True, "account": self._account_view(account)}
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return self._err("INVALID_ARGUMENT", "campaign_reference must be non-blank text")
        if account.campaign_reference is not None and account.campaign_reference != campaign_reference:
            return self._err(
                "ACCOUNT_ALREADY_LINKED",
                f"account {account_reference} already serves campaign {account.campaign_reference}; "
                "unlink it before linking another campaign",
            )
        for other in self.config.accounts.values():
            if (
                other.account_reference != account_reference
                and other.campaign_reference == campaign_reference
                and other.channel_code == account.channel_code
                and other.status != "CLOSED"
            ):
                return self._err(
                    "CHANNEL_CODE_ALREADY_CONNECTED",
                    f"campaign {campaign_reference} already has a {account.channel_code} account "
                    f"({other.account_reference})",
                )
        if active_from is None:
            start = self._today()
        else:
            start = _parse_local_date(active_from)
            if start is None:
                return self._err(
                    "INVALID_ARGUMENT", "active_from must be a calendar date formatted YYYY-MM-DD"
                )
        account.campaign_reference = campaign_reference
        account.active_from = start
        account.updated_at = self._now()
        return {"success": True, "account": self._account_view(account)}

    @tool
    def update_channel_account(
        self,
        account_reference: str,
        status: Optional[Literal["LIVE", "PAUSED", "SUSPENDED", "CLOSED"]] = None,
        funding_status: Optional[Literal["FUNDED", "UNFUNDED"]] = None,
        daily_budget_usd: Optional[float] = None,
        enabled_conversion_type_codes: Optional[List[str]] = None,
    ) -> dict:
        """Change an account's status, funding, budget or enabled conversion types.

        Applies only the supplied fields. Channel code, tracking source code and account reference
        are immutable, and already-issued receipts keep naming this account after CLOSED.

        Args:
            account_reference: The `MDA-####` account to change.
            status: New status; CLOSED is terminal and cannot be reversed.
            funding_status: `FUNDED` or `UNFUNDED`.
            daily_budget_usd: USD daily budget, at most two decimals and greater than zero.
            enabled_conversion_type_codes: Replacement non-empty subset of LEAD_SUBMIT, PURCHASE.

        Returns:
            A dict with the updated `account`; accounts left not LIVE, not FUNDED or without the
            type enabled stop accepting new submissions, and reactivating an account whose source
            code is already carried by another LIVE account is refused.
        """
        account = self.config.accounts.get(account_reference)
        if account is None:
            return self._err(
                "ACCOUNT_NOT_FOUND", f"no channel account {account_reference!r} on this desk"
            )
        if account.status == "CLOSED":
            return self._err(
                "ACCOUNT_CLOSED", f"account {account_reference} is CLOSED; its history stays readable"
            )
        if status is not None and status not in ACCOUNT_STATUSES:
            return self._err("INVALID_ARGUMENT", f"status must be one of {list(ACCOUNT_STATUSES)}")
        if status == "LIVE" and account.status != "LIVE":
            for other in self.config.accounts.values():
                if (
                    other.account_reference != account_reference
                    and other.status == "LIVE"
                    and other.tracking_source_code == account.tracking_source_code
                ):
                    return self._err(
                        "SOURCE_CODE_IN_USE",
                        f"tracking_source_code {account.tracking_source_code} is already carried by "
                        f"live account {other.account_reference}; a live source code must be unique",
                    )
        if funding_status is not None and funding_status not in FUNDING_STATUSES:
            return self._err("INVALID_ARGUMENT", f"funding_status must be one of {list(FUNDING_STATUSES)}")
        budget_cents = account.daily_budget_cents
        if daily_budget_usd is not None:
            parsed = _money_to_cents(daily_budget_usd, allow_zero=False)
            if parsed is None:
                return self._err(
                    "INVALID_ARGUMENT",
                    "daily_budget_usd must be a positive USD amount with at most two decimals",
                )
            budget_cents = parsed
        enabled = list(account.enabled_conversion_type_codes)
        if enabled_conversion_type_codes is not None:
            if not isinstance(enabled_conversion_type_codes, list) or not enabled_conversion_type_codes:
                return self._err(
                    "INVALID_ARGUMENT",
                    "enabled_conversion_type_codes must be a non-empty list of "
                    f"{list(CONVERSION_TYPE_CODES)}",
                )
            enabled = []
            for code in enabled_conversion_type_codes:
                if code not in CONVERSION_TYPE_CODES:
                    return self._err(
                        "INVALID_ARGUMENT",
                        f"enabled conversion type {code!r} is not one of "
                        f"{list(CONVERSION_TYPE_CODES)}",
                    )
                if code not in enabled:
                    enabled.append(code)
        stamp = self._now()
        account.daily_budget_cents = budget_cents
        account.enabled_conversion_type_codes = enabled
        if funding_status is not None:
            account.funding_status = funding_status
        if status is not None and status != account.status:
            account.status = status
            if status == "CLOSED":
                account.closed_at = stamp
        account.updated_at = stamp
        return {"success": True, "account": self._account_view(account)}
    @tool
    def record_daily_spend(
        self, account_reference: str, service_date: str, amount_usd: float
    ) -> dict:
        """Record an account's USD spend for one America/Denver service date.

        Creates revision 1 of that account/date spend row. A date that already has a row is a
        correction: use correct_daily_spend instead so both figures stay readable.

        Args:
            account_reference: The `MDA-####` account the spend belongs to.
            service_date: America/Denver service date as YYYY-MM-DD; future dates are refused.
            amount_usd: Spend in USD, zero or more, at most two decimals (10000 micros = USD 0.01).

        Returns:
            A dict with `spend` holding spend_id, revision 1, amount_usd and amount_micros; the
            spend keeps the account's campaign captured at recording time.
        """
        account = self.config.accounts.get(account_reference)
        if account is None:
            return self._err(
                "ACCOUNT_NOT_FOUND", f"no channel account {account_reference!r} on this desk"
            )
        day = _parse_local_date(service_date)
        if day is None:
            return self._err(
                "INVALID_ARGUMENT", "service_date must be a calendar date formatted YYYY-MM-DD"
            )
        if day > self._today():
            return self._err(
                "SERVICE_DATE_IN_FUTURE",
                f"service_date {day} is after today's local date {self._today()}; spend is recorded for a past or current day",
            )
        cents = _money_to_cents(amount_usd, allow_zero=True)
        if cents is None:
            return self._err(
                "INVALID_ARGUMENT",
                "amount_usd must be a USD amount of zero or more with at most two decimals",
            )
        if account.campaign_reference is None:
            return self._err(
                "CAMPAIGN_NOT_LINKED",
                f"account {account_reference} serves no campaign; link it before recording spend",
            )
        if account.status == "CLOSED":
            return self._err(
                "ACCOUNT_CLOSED", f"account {account_reference} is CLOSED and takes no new spend rows"
            )
        current = self._current_spend_map()
        if (account_reference, day) in current:
            held = current[(account_reference, day)]
            return self._err(
                "SPEND_ALREADY_RECORDED",
                f"account {account_reference} already has {day} spend at revision "
                f"{held.revision} ({held.spend_id}); use correct_daily_spend to restate it",
            )
        spend_id, seq = self._peek_id("SPND-", "spend_seq", self.config.daily_spend)
        row = DailySpend(
            spend_id=spend_id,
            account_reference=account_reference,
            campaign_reference=account.campaign_reference,
            service_date=day,
            revision=1,
            amount_cents=cents,
            recorded_at=self._now(),
        )
        self.config.daily_spend[spend_id] = row
        self.config.spend_seq = seq
        return {"success": True, "spend": self._spend_view(row, row)}

    @tool
    def correct_daily_spend(
        self,
        account_reference: str,
        service_date: str,
        amount_usd: float,
        correction_reason_code: Literal[
            "SPEND_MISREPORTED",
            "PLATFORM_RESTATEMENT",
            "DUPLICATE_CHARGE",
            "DATA_ENTRY_ERROR",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Restate a recorded spend figure, keeping the superseded value readable.

        Appends the next revision for that account and service date; only the highest revision is
        current and counted by read_channel_performance.

        Args:
            account_reference: The `MDA-####` account whose figure is restated.
            service_date: America/Denver service date as YYYY-MM-DD that already has a spend row.
            amount_usd: Replacement USD amount, zero or more, at most two decimals.
            correction_reason_code: Why the figure changes; one of the local correction reasons.
            note: Optional free-text explanation stored with the revision.

        Returns:
            A dict with `spend` for the new revision, including amount_usd and
            superseded_amount_usd, plus `previous_spend_id` for the superseded row.
        """
        account = self.config.accounts.get(account_reference)
        if account is None:
            return self._err(
                "ACCOUNT_NOT_FOUND", f"no channel account {account_reference!r} on this desk"
            )
        day = _parse_local_date(service_date)
        if day is None:
            return self._err(
                "INVALID_ARGUMENT", "service_date must be a calendar date formatted YYYY-MM-DD"
            )
        if correction_reason_code not in SPEND_CORRECTION_REASON_CODES:
            return self._err(
                "INVALID_ARGUMENT",
                f"correction_reason_code must be one of {list(SPEND_CORRECTION_REASON_CODES)}",
            )
        cents = _money_to_cents(amount_usd, allow_zero=True)
        if cents is None:
            return self._err(
                "INVALID_ARGUMENT",
                "amount_usd must be a USD amount of zero or more with at most two decimals",
            )
        current = self._current_spend_map().get((account_reference, day))
        if current is None:
            return self._err(
                "SPEND_NOT_RECORDED",
                f"account {account_reference} has no {day} spend row; use record_daily_spend first",
            )
        if current.amount_cents == cents:
            return self._err(
                "NO_CHANGE",
                f"{day} spend on {account_reference} is already {_usd(cents):.2f} USD at revision "
                f"{current.revision}; a correction must restate the figure",
            )
        spend_id, seq = self._peek_id("SPND-", "spend_seq", self.config.daily_spend)
        row = DailySpend(
            spend_id=spend_id,
            account_reference=account_reference,
            campaign_reference=current.campaign_reference,
            service_date=day,
            revision=current.revision + 1,
            amount_cents=cents,
            superseded_amount_cents=current.amount_cents,
            correction_reason_code=correction_reason_code,
            correction_note=note if isinstance(note, str) else None,
            recorded_at=self._now(),
            supersedes_spend_id=current.spend_id,
        )
        self.config.daily_spend[spend_id] = row
        self.config.spend_seq = seq
        return {
            "success": True,
            "spend": self._spend_view(row, row),
            "previous_spend_id": current.spend_id,
        }

    @tool
    def list_daily_spend(
        self,
        account_reference: Optional[str] = None,
        campaign_reference: Optional[str] = None,
        service_date: Optional[str] = None,
        from_service_date: Optional[str] = None,
        to_service_date: Optional[str] = None,
        current_only: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the spend revision chain so a restated figure can be evidenced.

        Args:
            account_reference: Only this account's rows.
            campaign_reference: Only rows captured under this campaign at recording time.
            service_date: Only this America/Denver date (YYYY-MM-DD).
            from_service_date: Inclusive lower bound local date (YYYY-MM-DD).
            to_service_date: Inclusive upper bound local date (YYYY-MM-DD).
            current_only: True (default) returns only each row's newest revision; false returns
                every revision with its superseded amount and correction reason.
            limit: Page size, 1-200, default 50.
            offset: Number of matching rows to skip, default 0.

        Returns:
            A dict with `spend` rows (spend_id, revision, amount_usd, is_current and any
            superseded_amount_usd, correction_reason_code), plus `total`, `limit` and `offset`.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if limit > 200:
            return self._err("INVALID_ARGUMENT", "limit must not exceed 200")
        if not isinstance(current_only, bool):
            return self._err("INVALID_ARGUMENT", "current_only must be true or false")
        day = None
        if service_date is not None:
            day = _parse_local_date(service_date)
            if day is None:
                return self._err(
                    "INVALID_ARGUMENT", "service_date must be a calendar date formatted YYYY-MM-DD"
                )
        low = None
        if from_service_date is not None:
            low = _parse_local_date(from_service_date)
            if low is None:
                return self._err(
                    "INVALID_ARGUMENT",
                    "from_service_date must be a calendar date formatted YYYY-MM-DD",
                )
        high = None
        if to_service_date is not None:
            high = _parse_local_date(to_service_date)
            if high is None:
                return self._err(
                    "INVALID_ARGUMENT",
                    "to_service_date must be a calendar date formatted YYYY-MM-DD",
                )
        current = self._current_spend_map()
        rows = []
        for row in sorted(
            self.config.daily_spend.values(),
            key=lambda r: (r.service_date, r.account_reference, r.revision),
        ):
            if account_reference is not None and row.account_reference != account_reference:
                continue
            if campaign_reference is not None and row.campaign_reference != campaign_reference:
                continue
            if day is not None and row.service_date != day:
                continue
            if low is not None and row.service_date < low:
                continue
            if high is not None and row.service_date > high:
                continue
            held = current.get((row.account_reference, row.service_date))
            if current_only and (held is None or held.spend_id != row.spend_id):
                continue
            rows.append(self._spend_view(row, held))
        return {
            "success": True,
            "spend": rows[offset : offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "current_only": current_only,
        }
    def _issue_receipt(
        self,
        submission: ConversionSubmission,
        account: Optional[ChannelAccount],
        outcome: str,
        reason_code: Optional[str] = None,
        value_cents: Optional[int] = None,
        original: Optional[ConversionReceipt] = None,
    ) -> ConversionReceipt:
        reference, seq = self._peek_id("RCPT-", "receipt_seq", self.config.receipts)
        receipt = ConversionReceipt(
            receipt_reference=reference,
            submission_id=submission.submission_id,
            submission_reference=submission.submission_reference,
            account_reference=None if account is None else account.account_reference,
            campaign_reference=submission.campaign_reference,
            channel_code=submission.channel_code,
            conversion_type_code=submission.conversion_type_code,
            client_order_reference=submission.client_order_reference,
            outcome=outcome,
            reason_code=reason_code,
            value_cents=value_cents,
            event_time=submission.event_time,
            audience_snapshot_version=submission.audience_snapshot_version,
            original_receipt_reference=None if original is None else original.receipt_reference,
            original_account_reference=None if original is None else original.account_reference,
            issued_at=self._now(),
        )
        self.config.receipts[reference] = receipt
        self.config.receipt_seq = seq
        submission.latest_receipt_reference = reference
        return receipt

    @tool
    def receive_conversion_submission(
        self,
        submission_reference: str,
        campaign_reference: str,
        channel_code: Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"],
        tracking_source_code: Literal["TRAIL-SEARCH", "TRAIL-SOCIAL", "TRAIL-RADIO"],
        conversion_type_code: Literal["LEAD_SUBMIT", "PURCHASE"],
        event_time: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        client_order_reference: Optional[str] = None,
        value_usd: Optional[float] = None,
        customer_email: Optional[str] = None,
        audience_snapshot_version: Optional[str] = None,
    ) -> dict:
        """Receive one conversion submission and answer with the channel-side receipt.

        Validates the account, source code, liveness, funding, campaign link, type enablement, order
        reference, value and event time, then dedups on client_order_reference plus
        conversion_type_code. The receiving account is the open (non-CLOSED) account holding that
        campaign and channel, so a CLOSED account replaced by a new one never receives again. A
        repeat on the same account is DUPLICATE naming the original receipt; a key held by another
        account is REJECTED ATTRIBUTION_CONFLICT. A submission whose only receipts are REJECTED or
        voided may be resubmitted under the same reference.

        Args:
            submission_reference: Opaque reference supplied by the tracking specialist; reused only
                when every earlier attempt for it ended REJECTED or voided.
            campaign_reference: Campaign the submission is attributed to, e.g. `RGO-TRAIL26`.
            channel_code: Shared channel code the receiving account must carry.
            tracking_source_code: Shared source code the receiving account must carry.
            conversion_type_code: LEAD_SUBMIT or PURCHASE; must be enabled on the account.
            client_order_reference: Client order the conversion belongs to; required for dedup.
            event_time: Offset-aware ISO-8601 instant of the conversion, e.g.
                2026-07-20T08:47:00-06:00; a later instant than now is refused.
            value_usd: Conversion value in USD as a finite JSON number, greater than zero, at most
                two decimals; NaN, infinity and text are refused without a receipt.
            customer_email: Echo only; MediaDesk performs no matching on it.
            audience_snapshot_version: Echo of the pinned snapshot version; not validated.

        Returns:
            A dict with `receipt` (receipt_reference, outcome, reason_code, account_reference,
            dedup_key, value_usd and any original_receipt_reference) and the stored `submission`.
        """
        # --- declared JSON types, before any lookup
        if not isinstance(submission_reference, str) or not submission_reference.strip():
            return self._err("INVALID_ARGUMENT", "submission_reference must be non-blank text")
        if not isinstance(campaign_reference, str) or not campaign_reference.strip():
            return self._err("INVALID_ARGUMENT", "campaign_reference must be non-blank text")
        if channel_code not in CHANNEL_CODES:
            return self._err("INVALID_ARGUMENT", f"channel_code must be one of {list(CHANNEL_CODES)}")
        if tracking_source_code not in TRACKING_SOURCE_CODES:
            return self._err(
                "INVALID_ARGUMENT",
                f"tracking_source_code must be one of {list(TRACKING_SOURCE_CODES)}",
            )
        if conversion_type_code not in CONVERSION_TYPE_CODES:
            return self._err(
                "INVALID_ARGUMENT",
                f"conversion_type_code must be one of {list(CONVERSION_TYPE_CODES)}",
            )
        if client_order_reference is not None and not isinstance(client_order_reference, str):
            return self._err("INVALID_ARGUMENT", "client_order_reference must be text when supplied")
        if customer_email is not None and not isinstance(customer_email, str):
            return self._err("INVALID_ARGUMENT", "customer_email must be text when supplied")
        if audience_snapshot_version is not None and not isinstance(
            audience_snapshot_version, str
        ):
            return self._err(
                "INVALID_ARGUMENT", "audience_snapshot_version must be text when supplied"
            )
        if value_usd is not None:
            if isinstance(value_usd, bool) or not isinstance(value_usd, (int, float)):
                return self._err(
                    "INVALID_ARGUMENT",
                    "value_usd must be a JSON number in USD, greater than zero with at most "
                    "two decimals; text is refused",
                )
            if isinstance(value_usd, float) and not math.isfinite(value_usd):
                return self._err(
                    "INVALID_ARGUMENT",
                    "value_usd must be a finite USD amount; NaN and infinity are refused",
                )
        if not isinstance(event_time, str) or not event_time.strip():
            return self._err(
                "INVALID_ARGUMENT",
                "event_time must be an offset-aware ISO-8601 instant, e.g. 2026-07-20T08:47:00-06:00",
            )
        event_dt = _parse_instant(event_time)
        if event_dt is None:
            return self._err(
                "INVALID_ARGUMENT",
                "event_time must be an offset-aware ISO-8601 instant with a date and a UTC offset",
            )

        # --- the same submission_reference may only be reused while every earlier attempt failed
        attempts = sorted(
            (
                row
                for row in self.config.submissions.values()
                if row.submission_reference == submission_reference
            ),
            key=lambda r: r.attempt_number,
        )
        if attempts:
            latest = attempts[-1]
            latest_receipt = (
                None
                if latest.latest_receipt_reference is None
                else self.config.receipts.get(latest.latest_receipt_reference)
            )
            reusable = latest_receipt is None or latest_receipt.outcome == "REJECTED" or (
                latest_receipt.outcome == "ACCEPTED" and latest_receipt.voided
            )
            if not reusable:
                return self._err(
                    "SUBMISSION_ALREADY_RECEIPTED",
                    f"submission {submission_reference} already holds receipt "
                    f"{latest.latest_receipt_reference} with outcome {latest_receipt.outcome}; "
                    "only a rejected or voided submission may be resubmitted under the same reference",
                )
            attempt_number = latest.attempt_number + 1
        else:
            attempt_number = 1

        value_cents: Optional[int] = None
        if value_usd is not None:
            value_cents = _money_to_cents(value_usd, allow_zero=False)

        submission_id, seq = self._peek_id("SUB-", "submission_seq", self.config.submissions)
        submission = ConversionSubmission(
            submission_id=submission_id,
            submission_reference=submission_reference,
            attempt_number=attempt_number,
            campaign_reference=campaign_reference,
            channel_code=channel_code,
            tracking_source_code=tracking_source_code,
            conversion_type_code=conversion_type_code,
            client_order_reference=client_order_reference,
            event_time=event_time,
            value_usd_input=None if value_usd is None else str(value_usd),
            value_cents=value_cents,
            customer_email=customer_email,
            audience_snapshot_version=audience_snapshot_version,
            received_at=self._now(),
        )

        # --- fixed validation order: account, source, liveness, funding, link, type, order, value, time
        # A retired (CLOSED) account frees its campaign/channel slot, so an open replacement
        # always receives the submission; only when no open account exists does the retired
        # account stand in and the submission is refused as ACCOUNT_NOT_LIVE.
        account: Optional[ChannelAccount] = None
        for candidate in sorted(
            self.config.accounts.values(),
            key=lambda a: (a.status == "CLOSED", a.account_reference),
        ):
            if (
                candidate.campaign_reference == campaign_reference
                and candidate.channel_code == channel_code
            ):
                account = candidate
                break
        submission.account_reference = None if account is None else account.account_reference
        self.config.submissions[submission_id] = submission
        self.config.submission_seq = seq

        reason: Optional[str] = None
        if account is None:
            reason = "ACCOUNT_NOT_FOUND"
        elif account.tracking_source_code != tracking_source_code:
            reason = "SOURCE_CODE_MISMATCH"
        elif account.status != "LIVE":
            reason = "ACCOUNT_NOT_LIVE"
        elif account.funding_status != "FUNDED":
            reason = "ACCOUNT_UNFUNDED"
        elif account.campaign_reference != campaign_reference:
            reason = "CAMPAIGN_NOT_LINKED"
        elif conversion_type_code not in account.enabled_conversion_type_codes:
            reason = "CONVERSION_TYPE_NOT_ENABLED"
        elif client_order_reference is None or not client_order_reference.strip():
            reason = "ORDER_REFERENCE_REQUIRED"
        elif value_cents is None:
            reason = "VALUE_INVALID"
        elif event_dt > self._now_dt():
            reason = "EVENT_TIME_IN_FUTURE"

        if reason is not None:
            receipt = self._issue_receipt(submission, account, "REJECTED", reason)
            return {
                "success": True,
                "receipt": self._receipt_view(receipt),
                "submission": self._submission_view(submission),
            }

        holder = self._dedup_holder(client_order_reference, conversion_type_code)
        if holder is not None:
            if holder.account_reference == account.account_reference:
                receipt = self._issue_receipt(
                    submission,
                    account,
                    "DUPLICATE",
                    "DUPLICATE_DEDUP_KEY",
                    original=holder,
                )
            else:
                receipt = self._issue_receipt(
                    submission,
                    account,
                    "REJECTED",
                    "ATTRIBUTION_CONFLICT",
                    original=holder,
                )
            return {
                "success": True,
                "receipt": self._receipt_view(receipt),
                "submission": self._submission_view(submission),
            }

        receipt = self._issue_receipt(submission, account, "ACCEPTED", value_cents=value_cents)
        return {
            "success": True,
            "receipt": self._receipt_view(receipt),
            "submission": self._submission_view(submission),
        }

    @tool
    def void_conversion_receipt(
        self,
        receipt_reference: str,
        void_reason_code: Literal[
            "CONSENT_REVOKED", "ATTRIBUTION_CORRECTED", "SUBMISSION_ERROR", "DUPLICATE_ENTRY"
        ],
        note: str,
    ) -> dict:
        """Retract an accepted conversion so it stops counting and its dedup key is released.

        Only an ACCEPTED, not-yet-voided receipt can be voided. The receipt stays fully readable
        with its void standing, leaves accepted counts and value in read_channel_performance, and
        appears there as a voided item so a report version can show the void.

        Args:
            receipt_reference: The `RCPT-####` receipt to retract, from receive_conversion_submission.
            void_reason_code: CONSENT_REVOKED, ATTRIBUTION_CORRECTED, SUBMISSION_ERROR or
                DUPLICATE_ENTRY.
            note: Required explanation of the retraction, stored with the receipt.

        Returns:
            A dict with the voided `receipt` (voided true, void_reason_code, void_note, voided_at)
            and the freed `dedup_key` now available for a corrected resubmission.
        """
        if not isinstance(receipt_reference, str) or not receipt_reference.strip():
            return self._err("INVALID_ARGUMENT", "receipt_reference must be non-blank text")
        if void_reason_code not in VOID_REASON_CODES:
            return self._err(
                "INVALID_ARGUMENT", f"void_reason_code must be one of {list(VOID_REASON_CODES)}"
            )
        if not isinstance(note, str) or not note.strip():
            return self._err("INVALID_ARGUMENT", "note must be non-blank text")
        receipt = self.config.receipts.get(receipt_reference)
        if receipt is None:
            return self._err(
                "RECEIPT_NOT_FOUND", f"no conversion receipt {receipt_reference!r} on this desk"
            )
        if receipt.outcome != "ACCEPTED":
            return self._err(
                "RECEIPT_NOT_ACCEPTED",
                f"receipt {receipt_reference} has outcome {receipt.outcome}; only ACCEPTED receipts can be voided",
            )
        if receipt.voided:
            return self._err(
                "RECEIPT_ALREADY_VOIDED",
                f"receipt {receipt_reference} was already voided at {receipt.voided_at} for "
                f"{receipt.void_reason_code}",
            )
        receipt.voided = True
        receipt.void_reason_code = void_reason_code
        receipt.void_note = note
        receipt.voided_at = self._now()
        return {
            "success": True,
            "receipt": self._receipt_view(receipt),
            "dedup_key": (
                None
                if receipt.client_order_reference is None
                else f"{receipt.client_order_reference}|{receipt.conversion_type_code}"
            ),
            "key_released": True,
        }
    @tool
    def get_conversion_receipt(self, receipt_reference: str) -> dict:
        """Read one conversion receipt with its outcome, account, dedup key and void standing.

        Args:
            receipt_reference: The `RCPT-####` reference returned by receive_conversion_submission,
                void_conversion_receipt or list_conversion_receipts.

        Returns:
            A dict with `receipt` (outcome, reason_code, account_reference, dedup_key, value_usd,
            attribution, original_receipt_reference, void standing) and the mirrored `submission`.
        """
        if not isinstance(receipt_reference, str) or not receipt_reference.strip():
            return self._err("INVALID_ARGUMENT", "receipt_reference must be non-blank text")
        receipt = self.config.receipts.get(receipt_reference)
        if receipt is None:
            return self._err(
                "RECEIPT_NOT_FOUND", f"no conversion receipt {receipt_reference!r} on this desk"
            )
        return {"success": True, "receipt": self._receipt_view(receipt)}

    @tool
    def list_conversion_receipts(
        self,
        account_reference: Optional[str] = None,
        campaign_reference: Optional[str] = None,
        outcome: Optional[Literal["ACCEPTED", "DUPLICATE", "REJECTED"]] = None,
        client_order_reference: Optional[str] = None,
        conversion_type_code: Optional[Literal["LEAD_SUBMIT", "PURCHASE"]] = None,
        voided: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Browse conversion receipts by account, campaign, outcome, order or void standing.

        Args:
            account_reference: Only receipts naming this account.
            campaign_reference: Only receipts attributed to this campaign.
            outcome: Only ACCEPTED, DUPLICATE or REJECTED receipts.
            client_order_reference: Only receipts for this client order.
            conversion_type_code: Only LEAD_SUBMIT or PURCHASE receipts.
            voided: true for voided receipts only, false for never-voided receipts only; omit for both.
            limit: Page size, 1-200, default 50.
            offset: Number of matching receipts to skip, default 0.

        Returns:
            A dict with `receipts` in issue order (each with receipt_reference, outcome,
            account_reference, dedup_key, value_usd, void standing), plus `total`, `limit`, `offset`.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if limit > 200:
            return self._err("INVALID_ARGUMENT", "limit must not exceed 200")
        if outcome is not None and outcome not in RECEIPT_OUTCOMES:
            return self._err("INVALID_ARGUMENT", f"outcome must be one of {list(RECEIPT_OUTCOMES)}")
        if conversion_type_code is not None and conversion_type_code not in CONVERSION_TYPE_CODES:
            return self._err(
                "INVALID_ARGUMENT",
                f"conversion_type_code must be one of {list(CONVERSION_TYPE_CODES)}",
            )
        if voided is not None and not isinstance(voided, bool):
            return self._err("INVALID_ARGUMENT", "voided must be true or false when supplied")
        rows = []
        for receipt in sorted(
            self.config.receipts.values(), key=lambda r: r.receipt_reference
        ):
            if account_reference is not None and receipt.account_reference != account_reference:
                continue
            if campaign_reference is not None and receipt.campaign_reference != campaign_reference:
                continue
            if outcome is not None and receipt.outcome != outcome:
                continue
            if (
                client_order_reference is not None
                and receipt.client_order_reference != client_order_reference
            ):
                continue
            if (
                conversion_type_code is not None
                and receipt.conversion_type_code != conversion_type_code
            ):
                continue
            if voided is not None and receipt.voided != voided:
                continue
            rows.append(self._receipt_view(receipt))
        return {
            "success": True,
            "receipts": rows[offset : offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_conversion_submissions(
        self,
        account_reference: Optional[str] = None,
        campaign_reference: Optional[str] = None,
        channel_code: Optional[
            Literal["PAID_SEARCH", "PAID_SOCIAL", "LOCAL_RADIO"]
        ] = None,
        conversion_type_code: Optional[Literal["LEAD_SUBMIT", "PURCHASE"]] = None,
        client_order_reference: Optional[str] = None,
        submission_reference: Optional[str] = None,
        latest_outcome: Optional[Literal["ACCEPTED", "DUPLICATE", "REJECTED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Show the mirrored submission log, including rejections, with each receipt link.

        Args:
            account_reference: Only submissions routed to this account.
            campaign_reference: Only submissions attributed to this campaign.
            channel_code: Only submissions carrying this shared channel code.
            conversion_type_code: Only LEAD_SUBMIT or PURCHASE submissions.
            client_order_reference: Only submissions for this client order.
            submission_reference: Only attempts logged under this upstream reference.
            latest_outcome: Only submissions whose newest receipt has this outcome.
            limit: Page size, 1-200, default 50.
            offset: Number of matching submissions to skip, default 0.

        Returns:
            A dict with `submissions` in receipt order (each with submission_id,
            submission_reference, attempt_number, email, source code, value_usd and
            latest_receipt_reference), plus `total`, `limit`, `offset`.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if limit > 200:
            return self._err("INVALID_ARGUMENT", "limit must not exceed 200")
        if channel_code is not None and channel_code not in CHANNEL_CODES:
            return self._err("INVALID_ARGUMENT", f"channel_code must be one of {list(CHANNEL_CODES)}")
        if conversion_type_code is not None and conversion_type_code not in CONVERSION_TYPE_CODES:
            return self._err(
                "INVALID_ARGUMENT",
                f"conversion_type_code must be one of {list(CONVERSION_TYPE_CODES)}",
            )
        if latest_outcome is not None and latest_outcome not in RECEIPT_OUTCOMES:
            return self._err(
                "INVALID_ARGUMENT", f"latest_outcome must be one of {list(RECEIPT_OUTCOMES)}"
            )
        rows = []
        for submission in sorted(
            self.config.submissions.values(), key=lambda s: s.submission_id
        ):
            if account_reference is not None and submission.account_reference != account_reference:
                continue
            if campaign_reference is not None and submission.campaign_reference != campaign_reference:
                continue
            if channel_code is not None and submission.channel_code != channel_code:
                continue
            if (
                conversion_type_code is not None
                and submission.conversion_type_code != conversion_type_code
            ):
                continue
            if (
                client_order_reference is not None
                and submission.client_order_reference != client_order_reference
            ):
                continue
            if (
                submission_reference is not None
                and submission.submission_reference != submission_reference
            ):
                continue
            if latest_outcome is not None:
                receipt = (
                    None
                    if submission.latest_receipt_reference is None
                    else self.config.receipts.get(submission.latest_receipt_reference)
                )
                if receipt is None or receipt.outcome != latest_outcome:
                    continue
            rows.append(self._submission_view(submission))
        return {
            "success": True,
            "submissions": rows[offset : offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }
    @tool
    def read_channel_performance(
        self,
        campaign_reference: Optional[str] = None,
        service_date: Optional[str] = None,
        from_service_date: Optional[str] = None,
        to_service_date: Optional[str] = None,
        account_reference: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Serve the channel spend and accepted-conversion read that campaign reports cite.

        Pure read: per channel account and America/Denver service date it sums only the current
        spend revision and only non-voided ACCEPTED receipts, counted on the local date of the
        event time. Duplicates and rejections never count as conversions, and voided receipts are
        listed separately so a report version can show the void. No attribution or rate is derived.

        Args:
            campaign_reference: Only accounts linked to and spend/receipts attributed to this
                campaign, e.g. `RGO-TRAIL26`; omit for every campaign.
            service_date: Single America/Denver date as YYYY-MM-DD; defaults to today's local date
                when no range is supplied.
            from_service_date: Inclusive first date of a range (YYYY-MM-DD).
            to_service_date: Inclusive last date of a range (YYYY-MM-DD).
            account_reference: Only this `MDA-####` account.
            limit: Page size, 1-200, default 50.
            offset: Number of matching account-date rows to skip, default 0.

        Returns:
            A dict with `rows` (account_reference, channel_code, tracking_source_code,
            service_date, spend_usd, accepted_conversion_count, accepted_value_usd, accepted by
            conversion type, duplicate_count, rejected_count, voided_count, voids), `totals`,
            `total`, `limit` and `offset`.
        """
        bad = self._check_page(limit, offset)
        if bad:
            return bad
        if limit > 200:
            return self._err("INVALID_ARGUMENT", "limit must not exceed 200")

        def _day(value, label):
            if value is None:
                return None, None
            parsed = _parse_local_date(value)
            if parsed is None:
                return None, self._err(
                    "INVALID_ARGUMENT", f"{label} must be a calendar date formatted YYYY-MM-DD"
                )
            return parsed, None

        single, error = _day(service_date, "service_date")
        if error:
            return error
        low, error = _day(from_service_date, "from_service_date")
        if error:
            return error
        high, error = _day(to_service_date, "to_service_date")
        if error:
            return error
        if low is None and high is None:
            low = high = single if single is not None else self._today()
        elif low is None:
            low = high
        elif high is None:
            high = low
        if low > high:
            return self._err(
                "INVALID_ARGUMENT",
                f"from_service_date {low} is after to_service_date {high}",
            )

        buckets: Dict[Tuple[str, str], dict] = {}

        def _bucket(account_reference_value: str, day: str) -> dict:
            key = (account_reference_value, day)
            if key not in buckets:
                buckets[key] = {
                    "account_reference": account_reference_value,
                    "service_date": day,
                    "campaign_reference": None,
                    "spend_cents": None,
                    "accepted": {"LEAD_SUBMIT": [0, 0], "PURCHASE": [0, 0]},
                    "duplicate_count": 0,
                    "rejected_count": 0,
                    "voids": [],
                }
            return buckets[key]

        for row in self._current_spend_map().values():
            if row.service_date < low or row.service_date > high:
                continue
            if campaign_reference is not None and row.campaign_reference != campaign_reference:
                continue
            if account_reference is not None and row.account_reference != account_reference:
                continue
            if row.account_reference not in self.config.accounts:
                continue
            bucket = _bucket(row.account_reference, row.service_date)
            bucket["spend_cents"] = row.amount_cents
            bucket["campaign_reference"] = row.campaign_reference

        for receipt in sorted(
            self.config.receipts.values(), key=lambda r: r.receipt_reference
        ):
            if receipt.account_reference is None:
                continue
            if account_reference is not None and receipt.account_reference != account_reference:
                continue
            if campaign_reference is not None and receipt.campaign_reference != campaign_reference:
                continue
            instant = _parse_instant(receipt.event_time)
            if instant is None:
                continue
            day = _local_date_of(instant)
            if day < low or day > high:
                continue
            if receipt.account_reference not in self.config.accounts:
                continue
            bucket = _bucket(receipt.account_reference, day)
            if bucket["campaign_reference"] is None:
                bucket["campaign_reference"] = receipt.campaign_reference
            if receipt.voided:
                bucket["voids"].append(
                    {
                        "receipt_reference": receipt.receipt_reference,
                        "conversion_type_code": receipt.conversion_type_code,
                        "value_usd": _usd(receipt.value_cents),
                        "void_reason_code": receipt.void_reason_code,
                        "void_note": receipt.void_note,
                        "voided_at": receipt.voided_at,
                    }
                )
            elif receipt.outcome == "ACCEPTED":
                slot = bucket["accepted"][receipt.conversion_type_code]
                slot[0] += 1
                slot[1] += int(receipt.value_cents or 0)
            elif receipt.outcome == "DUPLICATE":
                bucket["duplicate_count"] += 1
            else:
                bucket["rejected_count"] += 1

        rows = []
        totals = {
            "spend_usd": 0,
            "accepted_conversion_count": 0,
            "accepted_value_usd": 0,
            "duplicate_count": 0,
            "rejected_count": 0,
            "voided_count": 0,
        }
        for key in sorted(buckets):
            bucket = buckets[key]
            account = self.config.accounts.get(bucket["account_reference"])
            accepted_total = sum(slot[0] for slot in bucket["accepted"].values())
            accepted_value = sum(slot[1] for slot in bucket["accepted"].values())
            spend_cents = bucket["spend_cents"]
            rows.append(
                {
                    "account_reference": bucket["account_reference"],
                    "channel_code": None if account is None else account.channel_code,
                    "tracking_source_code": (
                        None if account is None else account.tracking_source_code
                    ),
                    "campaign_reference": bucket["campaign_reference"],
                    "service_date": bucket["service_date"],
                    "spend_usd": _usd(spend_cents),
                    "spend_micros": None if spend_cents is None else spend_cents * 10000,
                    "accepted_conversion_count": accepted_total,
                    "accepted_value_usd": _usd(accepted_value),
                    "accepted_by_conversion_type": {
                        code: {
                            "count": bucket["accepted"][code][0],
                            "value_usd": _usd(bucket["accepted"][code][1]),
                        }
                        for code in CONVERSION_TYPE_CODES
                    },
                    "duplicate_count": bucket["duplicate_count"],
                    "rejected_count": bucket["rejected_count"],
                    "voided_count": len(bucket["voids"]),
                    "voids": bucket["voids"],
                }
            )
            totals["spend_usd"] += int(spend_cents or 0)
            totals["accepted_conversion_count"] += accepted_total
            totals["accepted_value_usd"] += accepted_value
            totals["duplicate_count"] += bucket["duplicate_count"]
            totals["rejected_count"] += bucket["rejected_count"]
            totals["voided_count"] += len(bucket["voids"])

        totals["spend_usd"] = _usd(totals["spend_usd"])
        totals["accepted_value_usd"] = _usd(totals["accepted_value_usd"])
        return {
            "success": True,
            "campaign_reference": campaign_reference,
            "from_service_date": low,
            "to_service_date": high,
            "currency_code": self.config.currency_code,
            "rows": rows[offset : offset + limit],
            "totals": totals,
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }


DATABASE_SCHEMA = [
    ChannelAccount,
    DailySpend,
    ConversionSubmission,
    ConversionReceipt,
    MediaDeskState,
]

TOOL_CLASS = MediaDesk
