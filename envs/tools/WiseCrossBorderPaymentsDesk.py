from typing import Dict, List, Optional, Union, Literal
from datetime import datetime, timedelta
from copy import deepcopy

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Time helpers (module-level, deterministic)
# ---------------------------------------------------------------------------
_TS_FMT = "%Y-%m-%dT%H:%M:%S.%fZ"
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _parse(ts: str) -> datetime:
    if ts.endswith("Z") and "." in ts:
        return datetime.strptime(ts, _TS_FMT)
    if ts.endswith("Z"):
        return datetime.strptime(ts + ".000", _TS_FMT)
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _now(cfg) -> str:
    return cfg.current_time


def _addsec(ts: str, s: float) -> str:
    return _ts(_parse(ts) + timedelta(seconds=s))


def _adddays(ts: str, d: float) -> str:
    return _ts(_parse(ts) + timedelta(days=d))


def _fmt_date(dt: datetime) -> str:
    return f"{dt.day} {_MONTHS[dt.month - 1]} {dt.year}"


def _uuid(n: int) -> str:
    m = n + 1
    parts = []
    for width in (8, 4, 4, 4, 12):
        chunk = m % (16 ** min(width, 13))
        parts.append(f"{chunk:0{width}x}")
        m = (m * 2654435761 + 1) % (2 ** 64)
    return "-".join(parts)


def _round(v: float, digits: int) -> float:
    return round(v, digits)


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
BankDetails = Dict[str, Union[str, int, float, bool, dict]]


class DeskProfile(BaseModel):
    """Desk identity and configuration; the runtime clock is current_time."""
    desk_id: str = Field(default="WISE-DESK-0001", description="Desk identifier")
    desk_name: str = Field(default="Wise Platform Desk", description="Desk name")
    base_currency: str = Field(default="USD", description="Base currency")
    profile_id: int = Field(default=789, description="Default BUSINESS profile id")
    clock_advance_seconds: int = Field(default=1, ge=0, description="Clock advance per call")
    guaranteed_rate_window_seconds: int = Field(default=180, ge=0, description="FIXED quote hold window")
    auto_cancel_after_days: int = Field(default=45, ge=1, description="Unfunded auto-cancel horizon")
    fee_table_ref: str = Field(default="fee_schedule", description="Fee schedule table key")
    supported_currency_pairs: List[str] = Field(default_factory=list, description="Supported currency pairs")
    compliance_review_probability: float = Field(default=0.0, ge=0.0, le=1.0,
                                                description="Compliance flag probability")


class Profile(BaseModel):
    id: int = Field(..., ge=1, description="Wise profile id")
    type: Literal["PERSONAL", "BUSINESS"] = Field(..., description="Profile type")
    firstName: Optional[str] = Field(default=None, description="Personal first name")
    lastName: Optional[str] = Field(default=None, description="Personal last name")
    businessName: Optional[str] = Field(default=None, description="Business legal name")
    email: Optional[str] = Field(default=None, description="Profile email")
    avatar: Optional[str] = Field(default=None, description="Avatar URL")
    createdAt: str = Field(default="2023-11-01T00:00:00.000Z", description="Created time")
    active: bool = Field(default=True, description="Whether active")


class BorderlessAccount(BaseModel):
    id: int = Field(..., ge=1, description="Wise account id")
    profileId: int = Field(..., ge=1, description="Owning profile id")
    currency: str = Field(..., description="Currency code")
    name: str = Field(default="Business", description="Display name")
    type: Literal["STANDARD", "WALLET"] = Field(default="STANDARD", description="Account type")
    status: Literal["ACTIVE", "INACTIVE"] = Field(default="ACTIVE", description="Account status")
    updatedAt: str = Field(default="2023-11-04T00:00:00.000Z", description="Last update")


class Balance(BaseModel):
    id: int = Field(..., ge=1, description="Wise balance id")
    profileId: int = Field(..., ge=1, description="Owning profile id")
    currency: str = Field(..., description="Currency code")
    amount: float = Field(..., ge=0, description="Available amount")
    type: Literal["AVAILABLE"] = Field(default="AVAILABLE", description="Balance type")
    status: Literal["ACTIVE", "INACTIVE"] = Field(default="ACTIVE", description="Balance status")
    createdAt: str = Field(default="2023-11-04T00:00:00.000Z", description="Created time")


class Recipient(BaseModel):
    id: int = Field(..., ge=1, description="Wise account id")
    profileId: int = Field(..., ge=1, description="Owning profile id")
    accountHolderName: str = Field(..., description="Payee name")
    currency: str = Field(..., description="Currency code")
    country: str = Field(..., min_length=2, max_length=2, description="ISO-2 country code")
    type: str = Field(..., description="Scheme key")
    channel: str = Field(..., description="Payment channel")
    details: BankDetails = Field(default_factory=dict, description="Bank details")
    legalType: Literal["PRIVATE", "BUSINESS"] = Field(default="PRIVATE", description="Legal type")
    fees: Dict[str, Union[str, int, float]] = Field(default_factory=dict, description="Fees")
    validatedAt: Optional[str] = Field(default=None, description="Last validation time")
    status: Literal["valid", "invalid"] = Field(default="invalid", description="Validation status")
    createdAt: str = Field(default="2024-03-01T00:00:00.000Z", description="Created time")


class PaymentOption(BaseModel):
    payOut: str = Field(..., description="Payout channel")
    payIn: str = Field(..., description="Pay-in channel")
    estimatedDelivery: str = Field(..., description="Delivery estimate")
    smartPrice: bool = Field(default=True, description="Smart price flag")
    notSupported: bool = Field(default=False, description="Not supported flag")


class Quote(BaseModel):
    id: int = Field(..., ge=1, description="Wise quote id")
    uuid: str = Field(..., description="Quote UUID key")
    sourceCurrency: str = Field(..., description="Source currency")
    targetCurrency: str = Field(..., description="Target currency")
    sourceAmount: Optional[float] = Field(default=None, description="Source amount")
    targetAmount: Optional[float] = Field(default=None, description="Target amount")
    rate: float = Field(..., description="Applied rate")
    rateWithoutFee: float = Field(..., description="Rate before fee margin")
    rateType: Literal["FIXED", "INDICATIVE"] = Field(..., description="Rate type")
    fee: float = Field(..., ge=0, description="Wise fee")
    payableAmount: float = Field(..., ge=0, description="Total payable")
    guaranteedTargetAmount: Optional[float] = Field(default=None, description="Guaranteed payout")
    paymentOptions: List[PaymentOption] = Field(default_factory=list, description="Payment options")
    priceSetId: int = Field(default=1, description="Price set id")
    createdTime: str = Field(..., description="Created time")
    expiresTime: Optional[str] = Field(default=None, description="Expiry time")
    status: Literal["ACTIVE", "EXPIRED", "USED"] = Field(default="ACTIVE", description="Quote status")


class TimelineEvent(BaseModel):
    title: str = Field(..., description="Milestone title")
    context: str = Field(..., description="Transfer status at milestone")
    status: Literal["COMPLETED", "IN_PROGRESS"] = Field(default="COMPLETED", description="Event status")
    timestamp: str = Field(..., description="Event time")
    date: str = Field(..., description="Formatted date")


class TransferPayment(BaseModel):
    id: int = Field(..., ge=1, description="Payment record id")
    type: Literal["BALANCE", "BANK_TRANSFER", "CARD"] = Field(..., description="Funding method")
    state: str = Field(default="TRANSFER_PAYMENT_INITIATED", description="Payment state")
    currency: str = Field(..., description="Payment currency")
    amount: float = Field(..., ge=0, description="Payment amount")


class Transfer(BaseModel):
    id: int = Field(..., ge=1, description="Wise transfer id")
    uuid: str = Field(..., description="Transfer UUID")
    quoteUuid: str = Field(..., description="Backing quote UUID")
    customerTransactionId: str = Field(..., description="Customer idempotency key")
    profileId: int = Field(..., ge=1, description="Owning profile id")
    sourceCurrency: str = Field(..., description="Source currency")
    targetCurrency: str = Field(..., description="Target currency")
    sourceValue: float = Field(..., ge=0, description="Source amount debited")
    targetValue: float = Field(..., ge=0, description="Target amount to pay out")
    rate: float = Field(..., description="Applied rate")
    totalFee: float = Field(..., ge=0, description="Total fee")
    status: Literal["incoming_payment_waiting", "processing", "funds_converted",
                    "outgoing_payment_sent", "funds_converted_out", "completed",
                    "cancelled", "declined"] = Field(..., description="Transfer status")
    targetAccount: int = Field(..., ge=1, description="Recipient or borderless account id")
    sourceBalance: Optional[int] = Field(default=None, description="Funding balance id")
    reference: Optional[str] = Field(default=None, description="Payment reference")
    created: str = Field(..., description="Created time")
    estimatedDelivery: Optional[str] = Field(default=None, description="Delivery estimate")
    complianceReview: bool = Field(default=False, description="Compliance hold flag")
    error: Optional[BankDetails] = Field(default=None, description="Decline reason")
    payments: List[TransferPayment] = Field(default_factory=list, description="Payments")
    timeline: List[TimelineEvent] = Field(default_factory=list, description="Timeline events")
    fundedAt: Optional[str] = Field(default=None, description="Funding time (internal)")


class BatchChild(BaseModel):
    id: int = Field(..., ge=1, description="Child transfer id")
    status: str = Field(..., description="Child transfer status")
    sourceCurrency: str = Field(..., description="Source currency")
    targetCurrency: str = Field(..., description="Target currency")
    targetValue: float = Field(..., ge=0, description="Target value")
    targetAccount: int = Field(..., ge=1, description="Target account id")


class BatchTransfer(BaseModel):
    id: int = Field(..., ge=1, description="Wise batch id")
    profile: int = Field(..., ge=1, description="Profile id")
    quoteUuid: str = Field(..., description="Shared quote UUID")
    name: str = Field(..., description="Batch name")
    sourceBalance: Optional[int] = Field(default=None, description="Funding balance id")
    status: Literal["IN_PROGRESS", "COMPLETED", "CANCELLED"] = Field(..., description="Batch status")
    transfers: List[BatchChild] = Field(default_factory=list, description="Child transfer summaries")
    targetAccountIds: List[int] = Field(default_factory=list, description="Child target accounts")
    created: str = Field(..., description="Created time")


class Deadline(BaseModel):
    deadline_id: str = Field(..., description="Unique deadline id")
    category: Literal["quote_expiry", "funding_due", "delivery_estimate", "batch_run"] = Field(...,
                                                                                               description="Deadline category")
    subject_type: str = Field(..., description="Subject type")
    subject_id: str = Field(..., description="Subject id")
    obligation: str = Field(..., description="Obligation")
    basis_at: str = Field(..., description="Basis time")
    due_at: str = Field(..., description="Due time")
    days_remaining: float = Field(..., description="Days until due")
    status: Literal["upcoming", "due_soon", "overdue"] = Field(..., description="Deadline status")
    consequence: str = Field(..., description="Consequence")


class ReferenceTable(BaseModel):
    table: str = Field(..., description="Table name")
    code: str = Field(..., description="Valid code")
    description: str = Field(..., description="Description")
    attributes: Dict[str, Union[str, int, float, bool, list]] = Field(default_factory=dict,
                                                                     description="Attributes")
    terminal: bool = Field(default=False, description="Terminal flag")


class ComplianceHold(BaseModel):
    transfer_id: int = Field(..., ge=1, description="Held transfer id")
    flagged: bool = Field(default=True, description="Flagged flag")
    clears_at: Optional[str] = Field(default=None, description="Clears after this time")
    decline_at: Optional[str] = Field(default=None, description="Declines after this time")
    reason: Optional[str] = Field(default=None, description="Hold reason")


# ---------------------------------------------------------------------------
# Reference data (shipped fixtures)
# ---------------------------------------------------------------------------
_CURRENCIES = [
    ("GBP", "British pound", {"digits": 2}), ("EUR", "Euro", {"digits": 2}),
    ("USD", "US dollar", {"digits": 2}), ("CAD", "Canadian dollar", {"digits": 2}),
    ("AUD", "Australian dollar", {"digits": 2}), ("NZD", "New Zealand dollar", {"digits": 2}),
    ("PLN", "Polish zloty", {"digits": 2}), ("SEK", "Swedish krona", {"digits": 2}),
    ("DKK", "Danish krone", {"digits": 2}), ("NOK", "Norwegian krone", {"digits": 2}),
    ("CZK", "Czech koruna", {"digits": 2}), ("HUF", "Hungarian forint", {"digits": 2}),
    ("RON", "Romanian leu", {"digits": 2}), ("BGN", "Bulgarian lev", {"digits": 2}),
    ("CHF", "Swiss franc", {"digits": 2}), ("JPY", "Japanese yen", {"digits": 0}),
    ("TRY", "Turkish lira", {"digits": 2}), ("INR", "Indian rupee", {"digits": 2}),
    ("SGD", "Singapore dollar", {"digits": 2}), ("HKD", "Hong Kong dollar", {"digits": 2}),
]
_PAIRS = [
    ("GBP-EUR", 1.1745, True), ("EUR-USD", 1.0870, True), ("GBP-USD", 1.2750, True),
    ("USD-EUR", 0.9200, True), ("USD-JPY", 151.25, False), ("GBP-INR", 106.10, True),
    ("EUR-PLN", 4.3200, True), ("USD-CAD", 1.3670, True), ("AUD-USD", 0.6530, True),
    ("GBP-CHF", 1.1180, True), ("EUR-CZK", 25.40, True), ("USD-TRY", 32.60, False),
    ("NZD-USD", 0.6090, True), ("SEK-EUR", 0.0884, True), ("JPY-GBP", 0.00524, False),
]
_FEES = [
    ("GBP", 2.86, 0.0034, 0.50), ("EUR", 3.57, 0.0041, 0.50), ("USD", 3.57, 0.0043, 0.75),
    ("CAD", 5.00, 0.0034, 0.75), ("AUD", 4.50, 0.0034, 1.00), ("JPY", 757, 0.0055, 20),
    ("INR", 300, 0.0038, 0.50), ("PLN", 12.34, 0.0030, 1.00), ("CHF", 3.57, 0.0036, 0.50),
    ("SEK", 37.50, 0.0036, 5.00),
]
_CHANNELS = [
    ("BALANCE", "Balance pay-in", {"estimatedDelivery": "by 4pm"}),
    ("CARD", "Card pay-in", {"estimatedDelivery": "by tomorrow"}),
    ("BANK_TRANSFER", "Bank transfer payout", {"estimatedDelivery": "in 2 days"}),
    ("SWIFT", "SWIFT payout", {"estimatedDelivery": "in 3-5 days"}),
    ("SEPA", "SEPA payout", {"estimatedDelivery": "by 4pm"}),
    ("LOCAL", "Local payout", {"estimatedDelivery": "by 4pm"}),
]

_HINTS = {"SEPA": "by 4pm", "LOCAL": "by 4pm", "BANK_TRANSFER": "in 2 days",
          "SWIFT": "in 3-5 days", "CARD": "by tomorrow"}

_REF_DEF: Dict[str, List[dict]] = {
    "currency": [{"code": c, "description": d, "attributes": a} for c, d, a in _CURRENCIES],
    "currency_pair": [{"code": p, "description": f"{p.split('-')[0]} to {p.split('-')[1]}",
                       "attributes": {"indicative_rate": r, "supports_fixed": f}} for p, r, f in _PAIRS],
    "fee_schedule": [{"code": c, "description": f"fee schedule {c}",
                      "attributes": {"fixed_fee": fx, "percent": p, "min_charge": m}} for c, fx, p, m in _FEES],
    "channel": [{"code": c, "description": d, "attributes": a} for c, d, a in _CHANNELS],
    "rate_type": [{"code": "FIXED", "description": "Fixed rate"}, {"code": "INDICATIVE", "description": "Indicative rate"}],
    "payment_type": [{"code": c, "description": c} for c in ("BALANCE", "BANK_TRANSFER", "CARD", "SWIFT")],
    "profile_type": [{"code": "PERSONAL", "description": "Personal"}, {"code": "BUSINESS", "description": "Business"}],
    "status": [{"code": s, "description": s, "terminal": s in ("completed", "cancelled", "declined")}
               for s in ("incoming_payment_waiting", "processing", "funds_converted",
                         "outgoing_payment_sent", "funds_converted_out", "completed",
                         "cancelled", "declined")],
}

_VALID_TABLES = frozenset(_REF_DEF.keys())

_SUPPORTED_PAIRS = [p for p, _, _ in _PAIRS]

_DEFAULT_REF: Dict[str, List[ReferenceTable]] = {
    tbl: [ReferenceTable(table=tbl, **{**row, "terminal": row.get("terminal", False)})
          for row in rows]
    for tbl, rows in _REF_DEF.items()
}

_REF_DEFAULT_PROFILE = DeskProfile(
    desk_id="WISE-DESK-0001",
    desk_name="Wise Platform Desk",
    base_currency="USD",
    profile_id=789,
    clock_advance_seconds=1,
    guaranteed_rate_window_seconds=180,
    auto_cancel_after_days=45,
    fee_table_ref="fee_schedule",
    supported_currency_pairs=list(_SUPPORTED_PAIRS),
    compliance_review_probability=0.0,
)

_REF_DEFAULT_PROFILES = {
    "789": Profile(id=789, type="BUSINESS", businessName="Acme GmbH",
                 email="treasury@acme.com", createdAt="2023-11-01T00:00:00.000Z", active=True),
    "790": Profile(id=790, type="PERSONAL", firstName="Jordan", lastName="Peck",
                 email="jordan@acme.com", createdAt="2023-11-01T00:00:00.000Z", active=True),
}

_REF_DEFAULT_ACCOUNTS = {
    "388": BorderlessAccount(id=388, profileId=789, currency="EUR", name="Business"),
    "389": BorderlessAccount(id=389, profileId=789, currency="USD", name="Business"),
    "390": BorderlessAccount(id=390, profileId=789, currency="GBP", name="Business"),
}

_REF_DEFAULT_BALANCES = {
    "1001": Balance(id=1001, profileId=789, currency="GBP", amount=2517.35),
    "1002": Balance(id=1002, profileId=789, currency="EUR", amount=1174.50),
    "1003": Balance(id=1003, profileId=789, currency="USD", amount=0.00),
}

_REF_DEFAULT_RECIPIENTS = {
    "333": Recipient(
        id=333, profileId=789, accountHolderName="Acme Supplies GmbH", currency="EUR",
        country="DE", type="iban", channel="SEPA",
        details={"iban": "DE89 3704 0044 0532 0130 00",
                 "address": {"city": "Berlin", "countryCode": "DE", "postCode": "10115"}},
        legalType="BUSINESS", fees={"transferwise": 0},
        validatedAt="2024-03-01T00:50:00.000Z", status="valid",
        createdAt="2024-03-01T00:48:00.000Z"),
    "335": Recipient(
        id=335, profileId=789, accountHolderName="Meridian Manufacturing Inc",
        currency="USD", country="US", type="aba", channel="LOCAL",
        details={"routingNumber": "021000021", "accountNumber": "123456789",
                 "address": {"city": "New York", "countryCode": "US", "postCode": "10001"}},
        legalType="BUSINESS", fees={"transferwise": 0},
        validatedAt="2024-03-01T00:50:00.000Z", status="valid",
        createdAt="2024-03-01T00:49:00.000Z"),
}


class MainModel(BaseModel):
    """Top-level state model for the Wise Cross-Border Payments desk."""
    current_time: str = Field(default="2024-03-01T00:00:00.000Z",
                              description="Simulated clock (ISO 8601 UTC)")
    desk_profile: DeskProfile = Field(default_factory=lambda: deepcopy(_REF_DEFAULT_PROFILE), description="Desk profile")
    profiles: Dict[str, Profile] = Field(default_factory=lambda: deepcopy(_REF_DEFAULT_PROFILES), description="Profiles by id")
    accounts: Dict[str, BorderlessAccount] = Field(default_factory=lambda: deepcopy(_REF_DEFAULT_ACCOUNTS),
                                                   description="Borderless accounts by id")
    balances: Dict[str, Balance] = Field(default_factory=lambda: deepcopy(_REF_DEFAULT_BALANCES), description="Balances by id")
    recipients: Dict[str, Recipient] = Field(default_factory=lambda: deepcopy(_REF_DEFAULT_RECIPIENTS),
                                             description="Recipients by id")
    quotes: Dict[str, Quote] = Field(default_factory=dict, description="Quotes by id")
    transfers: Dict[str, Transfer] = Field(default_factory=dict, description="Transfers by id")
    batches: Dict[str, BatchTransfer] = Field(default_factory=dict, description="Batches by id")
    reference_data: Dict[str, List[ReferenceTable]] = Field(default_factory=lambda: deepcopy(_DEFAULT_REF),
                                                            description="Reference tables")
    compliance_holds: Dict[int, ComplianceHold] = Field(default_factory=dict,
                                                        description="Compliance holds by transfer id")
    quote_seq: int = Field(default=0, ge=0, description="Next quote id allocator")
    transfer_seq: int = Field(default=0, ge=0, description="Next transfer id allocator")
    recipient_seq: int = Field(default=0, ge=0, description="Next recipient id allocator")
    payment_seq: int = Field(default=0, ge=0, description="Next payment id allocator")
    batch_seq: int = Field(default=0, ge=0, description="Next batch id allocator")


DATABASE_SCHEMA = [DeskProfile, Profile, BorderlessAccount, Balance, Recipient,
                   PaymentOption, Quote, TimelineEvent, TransferPayment, Transfer,
                   BatchChild, BatchTransfer, Deadline, ReferenceTable, ComplianceHold,
                   MainModel]


# ---------------------------------------------------------------------------
# Module-level projections (used by reads and by advance())
# ---------------------------------------------------------------------------
def _effective_quote_status(cfg: MainModel, q: Quote, now: str) -> str:
    if q.status == "USED":
        return "USED"
    if q.rateType == "FIXED" and q.expiresTime and _parse(now) >= _parse(q.expiresTime):
        return "EXPIRED"
    return q.status if q.status != "EXPIRED" else "ACTIVE"


def _is_reserved_by_batch(cfg: MainModel, quote_uuid: str) -> bool:
    return any(b.quoteUuid == quote_uuid and b.status == "IN_PROGRESS"
               for b in cfg.batches.values())


def _project(cfg: MainModel, t: Transfer, now: str) -> dict:
    events = [TimelineEvent(title="Transfer created", context="incoming_payment_waiting",
                            status="COMPLETED", timestamp=t.created,
                            date=_fmt_date(_parse(t.created)))]
    if t.status in ("cancelled", "declined"):
        return {"status": t.status, "compliance_review": t.complianceReview,
                "error": t.error, "events": events}
    has_payment = any(p.type == "BALANCE" for p in t.payments)
    if not has_payment:
        fdue = _adddays(t.created, cfg.desk_profile.auto_cancel_after_days)
        if _parse(now) >= _parse(fdue):
            return {"status": "cancelled", "compliance_review": False,
                    "error": None, "events": events}
        return {"status": "incoming_payment_waiting", "compliance_review": False,
                "error": None, "events": events}
    t0 = _parse(t.fundedAt) if t.fundedAt else _parse(t.created)
    proc_ts = _ts(t0)
    events.append(TimelineEvent(title="Payment received", context="processing",
                                status="COMPLETED", timestamp=proc_ts, date=_fmt_date(t0)))
    # Compliance hold
    hold = cfg.compliance_holds.get(t.id)
    if hold:
        declined = bool(hold.decline_at and _parse(now) >= _parse(hold.decline_at)) if hold.decline_at else False
        cleared = bool(hold.clears_at and _parse(now) >= _parse(hold.clears_at)) if hold.clears_at else False
        if declined and not cleared:
            err = {"code": "DECLINED", "message": hold.reason or "transfer declined by compliance"}
            return {"status": "declined", "compliance_review": True, "error": err, "events": events}
        if not cleared:
            return {"status": "processing", "compliance_review": True, "error": None, "events": events}
        events.append(TimelineEvent(title="Compliance hold cleared", context="processing",
                                    status="COMPLETED", timestamp=now, date=_fmt_date(_parse(now))))
    is_conv = str(t.targetAccount) in cfg.accounts
    converted_ts = _addsec(t.fundedAt, 60)
    if is_conv:
        done_ts = _addsec(t.fundedAt, 120)
        if _parse(now) >= _parse(done_ts):
            events.append(TimelineEvent(title="Money converted", context="funds_converted",
                                        status="COMPLETED", timestamp=converted_ts,
                                        date=_fmt_date(_parse(converted_ts))))
            events.append(TimelineEvent(title="Funds received", context="completed",
                                        status="COMPLETED", timestamp=done_ts,
                                        date=_fmt_date(_parse(done_ts))))
            return {"status": "completed", "compliance_review": False, "error": None, "events": events}
        if _parse(now) >= _parse(converted_ts):
            events.append(TimelineEvent(title="Money converted", context="funds_converted",
                                        status="COMPLETED", timestamp=converted_ts,
                                        date=_fmt_date(_parse(converted_ts))))
            return {"status": "funds_converted", "compliance_review": False, "error": None,
                    "events": events}
        return {"status": "processing", "compliance_review": False, "error": None, "events": events}
    # external payout
    sent_ts = _addsec(t.fundedAt, 120)
    done_ts = _addsec(t.fundedAt, 180)
    conv = TimelineEvent(title="Money converted", context="funds_converted",
                         status="COMPLETED", timestamp=converted_ts,
                         date=_fmt_date(_parse(converted_ts)))
    sent = TimelineEvent(title="Sent to recipient bank", context="outgoing_payment_sent",
                         status="COMPLETED", timestamp=sent_ts, date=_fmt_date(_parse(sent_ts)))
    done = TimelineEvent(title="Funds received", context="completed",
                         status="COMPLETED", timestamp=done_ts, date=_fmt_date(_parse(done_ts)))
    if _parse(now) >= _parse(done_ts):
        return {"status": "completed", "compliance_review": False, "error": None,
                "events": events + [conv, sent, done]}
    if _parse(now) >= _parse(sent_ts):
        return {"status": "outgoing_payment_sent", "compliance_review": False, "error": None,
                "events": events + [conv, sent]}
    if _parse(now) >= _parse(converted_ts):
        return {"status": "funds_converted", "compliance_review": False, "error": None,
                "events": events + [conv]}
    return {"status": "processing", "compliance_review": False, "error": None, "events": events}


def _currency_digits(cfg: MainModel, code: str) -> int:
    for r in cfg.reference_data.get("currency", []):
        if r.code == code:
            return int(r.attributes.get("digits", 2))
    return 2


def _fee_for(cfg: MainModel, currency: str) -> Optional[dict]:
    for r in cfg.reference_data.get("fee_schedule", []):
        if r.code == currency:
            return dict(r.attributes)
    return None


def _pair_rate(cfg: MainModel, source: str, target: str) -> Optional[dict]:
    code = f"{source}-{target}"
    for r in cfg.reference_data.get("currency_pair", []):
        if r.code == code:
            return {"rate": float(r.attributes["indicative_rate"]),
                    "supports_fixed": bool(r.attributes.get("supports_fixed", True))}
    return None


def _fee_amount(cfg: MainModel, currency: str, src_amount: float) -> float:
    spec = _fee_for(cfg, currency)
    digits = _currency_digits(cfg, currency)
    if spec is None:
        return 0.0
    fixed = float(spec.get("fixed_fee", 0.0))
    pct = float(spec.get("percent", 0.0))
    minc = float(spec.get("min_charge", 0.0))
    return _round(max(fixed + pct * src_amount, minc), digits)


def _payment_options(cfg: MainModel, source: str, target: str,
                     pay_in: Optional[str], pay_out: Optional[str],
                     target_account_id: Optional[int]) -> List[PaymentOption]:
    if target == "EUR":
        primary = "SEPA"
    elif target == "USD":
        primary = "SWIFT"
    else:
        primary = "BANK_TRANSFER"
    if pay_out:
        primary = pay_out
    opts = []
    for (pin, pout, smart) in (("BALANCE", primary, True), ("CARD", primary, False)):
        if pay_in and pin != pay_in:
            continue
        if target_account_id is not None and pin != "BALANCE":
            continue
        opts.append(PaymentOption(payIn=pin, payOut=pout,
                                  estimatedDelivery=_HINTS.get(pout, "in 2 days"),
                                  smartPrice=smart, notSupported=False))
    if not opts:
        opts.append(PaymentOption(payIn="BALANCE", payOut=primary,
                                  estimatedDelivery=_HINTS.get(primary, "in 2 days"),
                                  smartPrice=True, notSupported=False))
    return opts


def _valid_iban(iban: str) -> bool:
    s = iban.replace(" ", "").upper()
    if len(s) < 15:
        return False
    rev = s[4:] + s[:4]
    num = ""
    for c in rev:
        if c.isdigit():
            num += c
        elif c.isalpha():
            num += str(ord(c) - ord('A') + 10)
        else:
            return False
    try:
        return int(num) % 97 == 1
    except Exception:
        return False


def _valid_aba(routing: str) -> bool:
    r = routing.zfill(9)
    if len(r) != 9 or not r.isdigit():
        return False
    total = 0
    for i, ch in enumerate(r[:8]):
        total += int(ch) * (3, 7, 1)[i % 3]
    return (total % 10) == int(r[8])


def _check_recipient_details(rc_type: str, details: dict, country: str) -> Optional[List[dict]]:
    violations = []
    if rc_type == "iban":
        iban = details.get("iban")
        if not iban or (isinstance(iban, str) and len(iban.replace(" ", "")) < 15):
            violations.append({"property": "iban", "message": "invalid IBAN for country " + country})
    elif rc_type in ("aba", "ach"):
        rn = details.get("routingNumber")
        an = details.get("accountNumber")
        if not str(rn or "").isdigit() or len(str(rn or "")) != 9:
            violations.append({"property": "routingNumber", "message": "routing number must be 9 digits"})
        if not str(an or "").isdigit():
            violations.append({"property": "accountNumber", "message": "account number must be numeric"})
    elif rc_type == "sort_code":
        sc = str(details.get("sortCode") or details.get("sort_code") or "").replace("-", "")
        if not (sc.isdigit() and len(sc) == 6):
            violations.append({"property": "sortCode", "message": "sort code must be 6 digits"})
    elif rc_type in ("swift", "bic"):
        sw = details.get("swiftCode") or details.get("bic")
        if not sw:
            violations.append({"property": "swiftCode", "message": "SWIFT/BIC code required"})
    return violations or None


def _channel_for(rc_type: str, country: str, currency: str) -> str:
    if rc_type in ("swift", "bic"):
        return "SWIFT"
    if rc_type == "iban":
        return "SEPA" if currency == "EUR" or country in ("DE", "FR", "ES", "IT", "NL", "IE", "PT", "BE", "FI", "AT") else "BANK_TRANSFER"
    if rc_type in ("aba", "ach"):
        return "LOCAL" if country == "US" else "BANK_TRANSFER"
    if rc_type == "sort_code":
        return "LOCAL" if country == "GB" else "BANK_TRANSFER"
    return "BANK_TRANSFER"


# ---------------------------------------------------------------------------
# Authoring policy + validation + advance hook
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": ["/desk_profile", "/profiles", "/accounts", "/balances", "/recipients",
             "/quotes", "/transfers", "/batches", "/reference_data", "/compliance_holds"],
    "advance": ["/transfers/*/status", "/transfers/*/timeline", "/transfers/*/complianceReview",
                "/transfers/*/error", "/transfers/*/sourceBalance", "/transfers/*/fundedAt",
                "/quotes/*/status", "/batches/*/status", "/balances/*/amount"],
    "protected": [
        "/desk_profile/desk_id", "/desk_profile/desk_name", "/desk_profile/base_currency",
        "/desk_profile/fee_table_ref", "/profiles/*/id", "/accounts/*/id", "/balances/*/id",
        "/recipients/*/id", "/quotes/*/id", "/quotes/*/uuid", "/quotes/*/sourceAmount",
        "/quotes/*/targetAmount", "/quotes/*/rate", "/quotes/*/fee", "/quotes/*/payableAmount",
        "/transfers/*/id", "/transfers/*/uuid", "/transfers/*/quoteUuid",
        "/transfers/*/customerTransactionId", "/transfers/*/sourceValue",
        "/transfers/*/targetValue", "/transfers/*/rate", "/transfers/*/totalFee",
        "/batches/*/id",
    ],
    "collections": {
        "/profiles": {"key": "id"},
        "/accounts": {"key": "id"},
        "/balances": {"key": "id"},
        "/recipients": {"key": "id", "counter": "/recipient_seq"},
        "/quotes": {"key": "id", "counter": "/quote_seq"},
        "/transfers": {"key": "id", "counter": "/transfer_seq"},
        "/batches": {"key": "id", "counter": "/batch_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain-invariant checks for seeded/advanced world states."""
    b = MainModel(**before)
    a = MainModel(**after)
    for bid, bal in a.balances.items():
        if bal.amount < -1e-9:
            raise ValueError(f"balance {bid} amount {bal.amount} is negative")
    for tid, ta in a.transfers.items():
        tb = b.transfers.get(tid)
        if tb is None:
            continue
        for f in ("sourceValue", "targetValue", "rate", "totalFee", "customerTransactionId",
                  "quoteUuid"):
            if abs(float(getattr(ta, f)) - float(getattr(tb, f))) > 1e-9:
                raise ValueError(f"transfer {tid} field {f} changed from {getattr(tb, f)} to {getattr(ta, f)}")
    for tid, ta in a.transfers.items():
        if ta.quoteUuid not in {q.uuid for q in a.quotes.values()}:
            raise ValueError(f"transfer {tid} quoteUuid {ta.quoteUuid} references unknown quote")
        targets = set(a.recipients) | set(a.accounts)
        if str(ta.targetAccount) not in targets:
            raise ValueError(f"transfer {tid} targetAccount {ta.targetAccount} unknown")
        if ta.sourceBalance is not None and str(ta.sourceBalance) not in a.balances:
            raise ValueError(f"transfer {tid} sourceBalance {ta.sourceBalance} unknown")
    seen = {}
    for tid, ta in a.transfers.items():
        if ta.customerTransactionId in seen and seen[ta.customerTransactionId] != tid:
            raise ValueError(f"duplicate customerTransactionId {ta.customerTransactionId} on transfers {seen[ta.customerTransactionId]} and {tid}")
        seen[ta.customerTransactionId] = tid
    for bid, ba in a.batches.items():
        for ch in ba.transfers:
            if str(ch.id) not in a.transfers:
                raise ValueError(f"batch {bid} references unknown transfer {ch.id}")


def advance(state: dict, new_time: str) -> dict:
    """Apply time-driven effects as the runtime clock advances."""
    cfg = MainModel(**state)
    cfg.current_time = new_time
    now = new_time
    for qid, q in cfg.quotes.items():
        if q.status == "ACTIVE" and _effective_quote_status(cfg, q, now) == "EXPIRED":
            q.status = "EXPIRED"
    for tid, t in list(cfg.transfers.items()):
        pr = _project(cfg, t, now)
        eff = pr["status"]
        prev = t.status
        if eff in ("cancelled", "declined") and prev != eff:
            t.status = eff
            t.complianceReview = pr["compliance_review"]
            if eff == "declined":
                t.error = pr["error"]
            t.timeline = pr["events"]
            cfg.transfers[str(tid)] = t
            continue
        if eff == "completed" and prev != "completed":
            if str(t.targetAccount) in cfg.accounts:
                target_bal = next((bl for bl in cfg.balances.values()
                                   if bl.currency == t.targetCurrency and bl.status == "ACTIVE"
                                   and bl.type == "AVAILABLE"), None)
                if target_bal is not None:
                    digits = _currency_digits(cfg, t.targetCurrency)
                    target_bal.amount = _round(target_bal.amount + t.targetValue, digits)
            t.status = "completed"
            t.complianceReview = False
            t.timeline = pr["events"]
            cfg.transfers[str(tid)] = t
        elif eff != prev:
            t.status = eff
            t.complianceReview = pr["compliance_review"]
            t.timeline = pr["events"]
            cfg.transfers[str(tid)] = t
        else:
            t.timeline = pr["events"] if pr["events"] else t.timeline
    return cfg.model_dump()


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
_ERR = "Bad Request"


class WiseCrossBorderPaymentsDesk:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _err(self, name: str, path: str, prop: str, msg: str) -> dict:
        return {"timestamp": self.config.current_time, "status": 400, "error": _ERR,
                "errorName": name, "message": msg, "path": path,
                "violations": [{"property": prop, "message": msg}]}

    def _alloc(self, field: str, mapping: dict) -> int:
        n = getattr(self.config, field)
        while str(n) in mapping or n < 1:
            n += 1
        setattr(self.config, field, n + 1)
        return n

    # ---- discovery -------------------------------------------------------
    @tool
    def get_desk_profile(self) -> dict:
        """Return the DeskProfile with clock and configuration fields.

        Args:
            none.

        Returns:
            DeskProfile fields including now_utc.
        """
        d = self.config.desk_profile.model_dump()
        d["now_utc"] = self.config.current_time
        return d

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return valid codes for a shipped controlled-vocabulary table.

        Args:
            table: reference table name.

        Returns:
            ReferenceTable rows.
        """
        if table not in _VALID_TABLES:
            return self._err("TABLE_NOT_FOUND", "/v1/reference-data", "table", "table not found")
        rows = [r.model_dump() for r in self.config.reference_data.get(table, [])]
        return {"table": table, "rows": rows}

    @tool
    def list_profiles(self, limit: int = 20) -> dict:
        """Discover the customer's profiles.

        Args:
            limit: maximum profiles to return.

        Returns:
            list of Profile dictionaries.
        """
        ids = sorted(self.config.profiles.keys())[:max(1, limit)]
        return [self.config.profiles[str(i)].model_dump() for i in ids]

    @tool
    def list_accounts(self, profile_id: Optional[int] = None, currency: Optional[str] = None,
                      limit: int = 20) -> dict:
        """Discover borderless accounts.

        Args:
            profile_id: profile id (defaults to desk profile).
            currency: optional currency filter.
            limit: maximum accounts to return.

        Returns:
            list of BorderlessAccount dictionaries.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        out = [a for a in self.config.accounts.values()
               if a.profileId == pid and (currency is None or a.currency == currency)]
        out.sort(key=lambda a: a.id)
        return [a.model_dump() for a in out[:max(1, limit)]]

    @tool
    def list_balances(self, profile_id: Optional[int] = None, currency: Optional[str] = None,
                      limit: int = 20) -> dict:
        """Inspect per-currency AVAILABLE cash.

        Args:
            profile_id: profile id (defaults to desk profile).
            currency: optional currency filter.
            limit: maximum balances to return.

        Returns:
            list of Balance dictionaries.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        out = [b for b in self.config.balances.values()
               if b.profileId == pid and (currency is None or b.currency == currency)]
        out.sort(key=lambda b: b.id)
        return [b.model_dump() for b in out[:max(1, limit)]]

    @tool
    def get_balance(self, balance_id: int) -> dict:
        """Read a single balance.

        Args:
            balance_id: Wise balance id.

        Returns:
            Balance dictionary.
        """
        bal = self.config.balances.get(str(balance_id))
        if bal is None:
            return self._err("BALANCE_NOT_FOUND", f"/v1/balances/{balance_id}", "id", "balance not found")
        return bal.model_dump()

    @tool
    def get_currency_pair(self, source: str, target: str) -> dict:
        """Report the live indicative rate for a pair and whether supported.

        Args:
            source: source currency code.
            target: target currency code.

        Returns:
            {source, target, rate, rateType, supported}.
        """
        p = _pair_rate(self.config, source, target)
        if p is None:
            return self._err("PAIR_NOT_SUPPORTED", "/v1/currency-pairs", "pair", "pair not supported")
        if source not in {r.code for r in self.config.reference_data.get("currency", [])} or \
           target not in {r.code for r in self.config.reference_data.get("currency", [])}:
            return self._err("PAIR_NOT_SUPPORTED", "/v1/currency-pairs", "pair", "pair not supported")
        return {"source": source, "target": target, "rate": p["rate"],
                "rateType": "INDICATIVE", "supported": True}

    # ---- quotes ----------------------------------------------------------
    @tool
    def create_quote(self, source_currency: str, target_currency: str,
                     source_amount: Optional[float] = None, target_amount: Optional[float] = None,
                     target_account_id: Optional[int] = None, rate_type: str = "INDICATIVE",
                     pay_in: Optional[str] = None, pay_out: Optional[str] = None,
                     profile_id: Optional[int] = None) -> dict:
        """Price a source-to-target transfer.

        Args:
            source_currency: source currency code.
            target_currency: target currency code.
            source_amount: amount in source currency.
            target_amount: amount in target currency (forces FIXED).
            target_account_id: optional target to lock payment options.
            rate_type: INDICATIVE or FIXED.
            pay_in: optional funding method.
            pay_out: optional payout method.
            profile_id: profile id (defaults to desk profile).

        Returns:
            Quote dictionary.
        """
        given = [a for a in (source_amount, target_amount) if a is not None]
        if len(given) != 1:
            return self._err("VALIDATION_ERROR", "/v1/quotes", "amounts",
                             "provide exactly one of sourceAmount or targetAmount")
        if source_amount is not None and source_amount <= 0:
            return self._err("VALIDATION_ERROR", "/v1/quotes", "sourceAmount", "must be positive")
        if target_amount is not None and target_amount <= 0:
            return self._err("VALIDATION_ERROR", "/v1/quotes", "targetAmount", "must be positive")
        code = f"{source_currency}-{target_currency}"
        if code not in {r.code for r in self.config.reference_data.get("currency_pair", [])}:
            return self._err("PAIR_NOT_SUPPORTED", "/v1/quotes", "pair", "pair not supported")
        if _fee_for(self.config, source_currency) is None:
            return self._err("FEE_SCHEDULE_MISSING", "/v1/quotes", "fee",
                             f"no fee schedule for {source_currency}")
        p = _pair_rate(self.config, source_currency, target_currency)
        rate = p["rate"]
        dig_s = _currency_digits(self.config, source_currency)
        dig_t = _currency_digits(self.config, target_currency)
        if source_amount is not None:
            src = round(source_amount, dig_s)
            tgt = round(rate * src, dig_t)
            is_fixed = False
        else:
            tgt = round(target_amount, dig_t)
            src = round(tgt / rate, dig_s)
            is_fixed = True
        fee = _fee_amount(self.config, source_currency, src)
        payable = round(src + fee, dig_s)
        spec = _fee_for(self.config, source_currency)
        pct = float(spec.get("percent", 0.0))
        rate_without_fee = round(rate / (1 - pct) if pct < 1 else rate, 6)
        now = self.config.current_time
        if is_fixed:
            rate_type = "FIXED"
            expires = _addsec(now, self.config.desk_profile.guaranteed_rate_window_seconds)
        else:
            rate_type = "INDICATIVE"
            expires = None
        qid = self._alloc("quote_seq", self.config.quotes)
        opts = _payment_options(self.config, source_currency, target_currency,
                                pay_in, pay_out, target_account_id)
        quote = Quote(
            id=qid, uuid=_uuid(qid), sourceCurrency=source_currency,
            targetCurrency=target_currency, sourceAmount=src, targetAmount=tgt,
            rate=rate, rateWithoutFee=rate_without_fee, rateType=rate_type,
            fee=fee, payableAmount=payable,
            guaranteedTargetAmount=tgt if is_fixed else None,
            paymentOptions=opts, priceSetId=1, createdTime=now, expiresTime=expires,
            status="ACTIVE",
        )
        self.config.quotes[str(qid)] = quote
        return quote.model_dump()

    @tool
    def get_quote(self, quote_id: int) -> dict:
        """Re-read a quote's rate, fee, window, and status.

        Args:
            quote_id: Wise quote id.

        Returns:
            Quote dictionary with status recomputed against current clock.
        """
        q = self.config.quotes.get(str(quote_id))
        if q is None:
            return self._err("QUOTE_NOT_FOUND", f"/v1/quotes/{quote_id}", "id", "quote not found")
        eff = _effective_quote_status(self.config, q, self.config.current_time)
        return q.model_copy(update={"status": eff}).model_dump()

    # ---- recipients ------------------------------------------------------
    @tool
    def list_recipients(self, profile_id: Optional[int] = None, currency: Optional[str] = None,
                        query: Optional[str] = None, limit: int = 20) -> dict:
        """Find a payee's recipient id.

        Args:
            profile_id: profile id (defaults to desk profile).
            currency: optional currency filter.
            query: optional free-text query on holder name or details.
            limit: maximum recipients to return.

        Returns:
            list of Recipient dictionaries.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        out = [r for r in self.config.recipients.values() if r.profileId == pid
               and (currency is None or r.currency == currency)]
        if query:
            q = query.lower()
            out = [r for r in out if q in r.accountHolderName.lower()
                   or q in str(r.details).lower()]
        out.sort(key=lambda r: r.id)
        return [r.model_dump() for r in out[:max(1, limit)]]

    @tool
    def get_recipient(self, recipient_id: int) -> dict:
        """Read a recipient's details and validation status.

        Args:
            recipient_id: Wise account id.

        Returns:
            Recipient dictionary.
        """
        r = self.config.recipients.get(str(recipient_id))
        if r is None:
            return self._err("RECIPIENT_NOT_FOUND", f"/v1/accounts/{recipient_id}", "id", "recipient not found")
        return r.model_dump()

    @tool
    def create_recipient(self, profile_id: Optional[int] = None, account_holder_name: str = "",
                         currency: str = "", country: str = "", type: str = "",
                         details: Optional[dict] = None, legal_type: str = "PRIVATE") -> dict:
        """Add a counterparty's bank or payment details.

        Args:
            profile_id: profile id (defaults to desk profile).
            account_holder_name: payee legal name.
            currency: recipient currency code.
            country: ISO-2 country code.
            type: scheme key (iban, aba, ach, sort_code, swift, bic).
            details: scheme-specific bank fields.
            legal_type: PRIVATE or BUSINESS.

        Returns:
            Recipient dictionary.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        details = details or {}
        violations = _check_recipient_details(type, details, country)
        if violations:
            v = violations[0]
            return self._err("VALIDATION_ERROR", "/v1/accounts", v["property"], v["message"])
        rid = self._alloc("recipient_seq", self.config.recipients)
        recipient = Recipient(
            id=rid, profileId=pid, accountHolderName=account_holder_name,
            currency=currency, country=country, type=type,
            channel=_channel_for(type, country, currency), details=details,
            legalType=legal_type, fees={"transferwise": 0}, validatedAt=None,
            status="invalid", createdAt=self.config.current_time,
        )
        self.config.recipients[str(rid)] = recipient
        return recipient.model_dump()

    @tool
    def validate_recipient(self, recipient_id: int) -> dict:
        """Confirm a recipient's bank details are usable.

        Args:
            recipient_id: Wise account id.

        Returns:
            {recipient, validation}.
        """
        r = self.config.recipients.get(str(recipient_id))
        if r is None:
            return self._err("RECIPIENT_NOT_FOUND", f"/v1/validate-account/{recipient_id}",
                             "id", "recipient not found")
        checks = []
        valid = False
        if r.type == "iban":
            checks.append("iban_checksum")
            valid = _valid_iban(str(r.details.get("iban", "")))
        elif r.type in ("aba", "ach"):
            checks.append("aba_routing_shape")
            valid = _valid_aba(str(r.details.get("routingNumber", "")))
        elif r.type == "sort_code":
            checks.append("sort_code_shape")
            sc = str(r.details.get("sortCode") or r.details.get("sort_code") or "").replace("-", "")
            valid = sc.isdigit() and len(sc) == 6
        elif r.type in ("swift", "bic"):
            checks.append("swift_shape")
            valid = bool(r.details.get("swiftCode") or r.details.get("bic"))
        else:
            checks.append("presence")
            valid = bool(r.details)
        r.status = "valid" if valid else "invalid"
        r.validatedAt = self.config.current_time
        return {"recipient": r.model_dump(), "validation": {"valid": valid, "checks": checks}}

    # ---- transfers -------------------------------------------------------
    @tool
    def create_transfer(self, target_account_id: int, quote_uuid: str,
                        customer_transaction_id: str, reference: Optional[str] = None,
                        source_balance_id: Optional[int] = None,
                        profile_id: Optional[int] = None) -> dict:
        """Open a transfer against an ACTIVE quote.

        Args:
            target_account_id: recipient or borderless account id.
            quote_uuid: dashed UUID of an ACTIVE quote.
            customer_transaction_id: customer idempotency key.
            reference: optional payment reference.
            source_balance_id: optional source balance.
            profile_id: profile id (defaults to desk profile).

        Returns:
            Transfer dictionary.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        if str(target_account_id) not in self.config.recipients and str(target_account_id) not in self.config.accounts:
            return self._err("INVALID_TARGET_ACCOUNT", "/v1/transfers", "targetAccount",
                             "target account not found")
        existing = next((t for t in self.config.transfers.values()
                         if t.customerTransactionId == customer_transaction_id), None)
        if existing is not None:
            same = (existing.targetAccount == target_account_id and
                    existing.quoteUuid == quote_uuid)
            if same:
                return self._effective_transfer(existing)
            return self._err("DUPLICATE_TRANSACTION", "/v1/transfers", "customerTransactionId",
                             "customer transaction id already used with a different payload")
        quote = next((q for q in self.config.quotes.values() if q.uuid == quote_uuid), None)
        if quote is None:
            return self._err("VALIDATION_ERROR", "/v1/transfers", "quoteUuid", "quote not found")
        eff = _effective_quote_status(self.config, quote, self.config.current_time)
        if eff == "EXPIRED":
            return self._err("QUOTE_EXPIRED", "/v1/transfers", "quoteUuid", "quote has expired")
        if eff == "USED" or _is_reserved_by_batch(self.config, quote_uuid):
            return self._err("QUOTE_USED", "/v1/transfers", "quoteUuid", "quote already used")
        now = self.config.current_time
        tid = self._alloc("transfer_seq", self.config.transfers)
        est = quote.paymentOptions[0].estimatedDelivery if quote.paymentOptions else "in 2 days"
        transfer = Transfer(
            id=tid, uuid=_uuid(tid + 1000), quoteUuid=quote.uuid,
            customerTransactionId=customer_transaction_id, profileId=pid,
            sourceCurrency=quote.sourceCurrency, targetCurrency=quote.targetCurrency,
            sourceValue=quote.payableAmount, targetValue=quote.targetAmount if quote.targetAmount is not None else 0.0,
            rate=quote.rate, totalFee=quote.fee, status="incoming_payment_waiting",
            targetAccount=target_account_id, sourceBalance=source_balance_id,
            reference=reference, created=now, estimatedDelivery=est,
            complianceReview=False, payments=[], timeline=[],
        )
        quote.status = "USED"
        self.config.transfers[str(tid)] = transfer
        return self._effective_transfer(transfer)

    def _effective_transfer(self, t: Transfer) -> dict:
        pr = _project(self.config, t, self.config.current_time)
        return t.model_copy(update={
            "status": pr["status"],
            "complianceReview": pr["compliance_review"],
            "error": pr["error"],
            "timeline": pr["events"],
        }).model_dump()

    @tool
    def get_transfer(self, transfer_id: int) -> dict:
        """Read a transfer's status, amounts, payments, compliance hold, timeline.

        Args:
            transfer_id: Wise transfer id.

        Returns:
            Transfer dictionary.
        """
        t = self.config.transfers.get(str(transfer_id))
        if t is None:
            return self._err("TRANSFER_NOT_FOUND", f"/v1/transfers/{transfer_id}", "id", "transfer not found")
        return self._effective_transfer(t)

    @tool
    def list_transfers(self, profile_id: Optional[int] = None, status: Optional[str] = None,
                       since: Optional[str] = None, limit: int = 20) -> dict:
        """Provide the operator's work queue of transfers.

        Args:
            profile_id: profile id (defaults to desk profile).
            status: optional status filter.
            since: optional created-since ISO timestamp.
            limit: maximum transfers to return.

        Returns:
            list of Transfer dictionaries.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        out = [t for t in self.config.transfers.values() if t.profileId == pid
               and (since is None or _parse(t.created) >= _parse(since))]
        out.sort(key=lambda t: t.id)
        result = []
        for t in out:
            eff = self._effective_transfer(t)
            if status is None or eff["status"] == status:
                result.append(eff)
            if len(result) >= max(1, limit):
                break
        return result

    @tool
    def fund_transfer(self, transfer_id: int, payment_type: str = "BALANCE",
                      source_balance_id: Optional[int] = None) -> dict:
        """Advance a pending transfer by paying from a balance or fetching instructions.

        Args:
            transfer_id: Wise transfer id.
            payment_type: BALANCE or BANK_TRANSFER.
            source_balance_id: funding balance id (required for BALANCE).

        Returns:
            {payments, status, bankInstructions?}.
        """
        t = self.config.transfers.get(str(transfer_id))
        if t is None:
            return self._err("TRANSFER_NOT_FOUND", f"/v1/transfers/{transfer_id}/payments",
                             "id", "transfer not found")
        eff = self._effective_transfer(t)["status"]
        if eff != "incoming_payment_waiting":
            return self._err("TRANSFER_STATE_INVALID", f"/v1/transfers/{transfer_id}/payments",
                             "status", f"transfer not pending (currently {eff})")
        if payment_type == "BALANCE":
            if source_balance_id is None:
                return self._err("VALIDATION_ERROR", f"/v1/transfers/{transfer_id}/payments",
                                 "sourceBalanceId", "required for BALANCE")
            bal = self.config.balances.get(str(source_balance_id))
            if bal is None:
                return self._err("BALANCE_NOT_FOUND", f"/v1/transfers/{transfer_id}/payments",
                                 "sourceBalanceId", "balance not found")
            if bal.type != "AVAILABLE" or bal.status != "ACTIVE":
                return self._err("BALANCE_NOT_FOUND", f"/v1/transfers/{transfer_id}/payments",
                                 "sourceBalanceId", "balance not usable")
            if bal.currency != t.sourceCurrency:
                return self._err("BALANCE_CURRENCY_MISMATCH", f"/v1/transfers/{transfer_id}/payments",
                                 "sourceBalanceId",
                                 f"balance {source_balance_id} is in {bal.currency}, transfer source is {t.sourceCurrency}")
            payable = t.sourceValue
            digits = _currency_digits(self.config, bal.currency)
            if bal.amount + 1e-9 < payable:
                return self._err("INSUFFICIENT_BALANCE", f"/v1/transfers/{transfer_id}/payments",
                                 "sourceBalanceId",
                                 f"balance {source_balance_id} has {round(bal.amount, digits)}, needs {payable}")
            bal.amount = _round(bal.amount - payable, digits)
            pid = self._alloc("payment_seq", {})
            t.payments.append(TransferPayment(id=pid, type="BALANCE",
                                              currency=bal.currency, amount=payable))
            t.sourceBalance = source_balance_id
            t.fundedAt = self.config.current_time
            t.status = "processing"
            hold = self.config.compliance_holds.get(t.id)
            if hold and hold.flagged:
                t.complianceReview = True
            return {"payments": [p.model_dump() for p in t.payments], "status": self._effective_transfer(t)["status"]}
        if payment_type == "BANK_TRANSFER":
            instructions = {
                "reference": f"TRF-{t.id}",
                "bankAccount": {"iban": "GB33BUKB20201555555555",
                                "accountHolder": self.config.desk_profile.desk_name},
                "currency": t.sourceCurrency,
                "amount": t.sourceValue,
            }
            return {"payments": [], "status": "incoming_payment_waiting",
                    "bankInstructions": instructions}
        return self._err("VALIDATION_ERROR", f"/v1/transfers/{transfer_id}/payments",
                         "paymentType", "must be BALANCE or BANK_TRANSFER")

    @tool
    def cancel_transfer(self, transfer_id: int, reason: Optional[str] = None) -> dict:
        """Cancel a transfer before funds leave, refunding any debited balance.

        Args:
            transfer_id: Wise transfer id.
            reason: optional cancellation reason.

        Returns:
            Transfer dictionary (status cancelled).
        """
        t = self.config.transfers.get(str(transfer_id))
        if t is None:
            return self._err("TRANSFER_NOT_FOUND", f"/v1/transfers/{transfer_id}/cancel",
                             "id", "transfer not found")
        eff = self._effective_transfer(t)["status"]
        if eff in ("funds_converted", "outgoing_payment_sent", "funds_converted_out", "completed"):
            return self._err("CANCELLATION_WINDOW_EXPIRED", f"/v1/transfers/{transfer_id}/cancel",
                             "status", f"transfer already {eff}")
        if eff not in ("incoming_payment_waiting", "processing"):
            return self._err("TRANSFER_STATE_INVALID", f"/v1/transfers/{transfer_id}/cancel",
                             "status", f"transfer cannot be cancelled from {eff}")
        if t.sourceBalance is not None:
            bal = self.config.balances.get(str(t.sourceBalance))
            if bal is not None:
                refunded = sum(p.amount for p in t.payments if p.type == "BALANCE")
                digits = _currency_digits(self.config, bal.currency)
                bal.amount = _round(bal.amount + refunded, digits)
        t.status = "cancelled"
        t.timeline = [TimelineEvent(title="Transfer cancelled", context="cancelled",
                                    status="COMPLETED", timestamp=self.config.current_time,
                                    date=_fmt_date(_parse(self.config.current_time)))]
        return self._effective_transfer(t)

    @tool
    def list_transfer_timeline(self, transfer_id: int) -> dict:
        """Read the tracking milestones of a transfer.

        Args:
            transfer_id: Wise transfer id.

        Returns:
            list of TimelineEvent dictionaries.
        """
        t = self.config.transfers.get(str(transfer_id))
        if t is None:
            return self._err("TRANSFER_NOT_FOUND", f"/v1/transfers/{transfer_id}/timeline",
                             "id", "transfer not found")
        pr = _project(self.config, t, self.config.current_time)
        return [e.model_dump() for e in pr["events"]]

    # ---- conversion ------------------------------------------------------
    @tool
    def convert_balance(self, source_balance_id: int, target_currency: str, amount: float,
                        reference: Optional[str] = None,
                        profile_id: Optional[int] = None) -> dict:
        """Move money between the customer's own currencies.

        Args:
            source_balance_id: the funding balance id.
            target_currency: target currency code.
            amount: amount in the source currency to convert.
            reference: optional reference.
            profile_id: profile id (defaults to desk profile).

        Returns:
            completed Transfer dictionary.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        src_bal = self.config.balances.get(str(source_balance_id))
        if src_bal is None:
            return self._err("BALANCE_NOT_FOUND", "/v1/transfers", "sourceBalanceId", "balance not found")
        src_cur = src_bal.currency
        if src_cur == target_currency:
            return self._err("IDENTICAL_CURRENCIES", "/v1/transfers", "targetCurrency",
                             "source and target currencies identical")
        if amount <= 0:
            return self._err("VALIDATION_ERROR", "/v1/transfers", "amount", "must be positive")
        target_acct = next((a for a in self.config.accounts.values()
                            if a.currency == target_currency and a.status == "ACTIVE"
                            and a.profileId == pid), None)
        if target_acct is None:
            return self._err("TARGET_ACCOUNT_NOT_FOUND", "/v1/transfers", "targetCurrency",
                             f"no borderless account in {target_currency}")
        pair = _pair_rate(self.config, src_cur, target_currency)
        if pair is None:
            return self._err("PAIR_NOT_SUPPORTED", "/v1/transfers", "pair", "pair not supported")
        rate = pair["rate"]
        dig_s = _currency_digits(self.config, src_cur)
        dig_t = _currency_digits(self.config, target_currency)
        src = round(amount, dig_s)
        tgt = round(rate * src, dig_t)
        fee = _fee_amount(self.config, src_cur, src)
        payable = round(src + fee, dig_s)
        if src_bal.type != "AVAILABLE" or src_bal.status != "ACTIVE":
            return self._err("BALANCE_NOT_FOUND", "/v1/transfers", "sourceBalanceId", "balance not usable")
        if src_bal.amount + 1e-9 < payable:
            return self._err("INSUFFICIENT_BALANCE", "/v1/transfers", "sourceBalanceId",
                             f"balance {source_balance_id} has {round(src_bal.amount, dig_s)}, needs {payable}")
        now = self.config.current_time
        qid = self._alloc("quote_seq", self.config.quotes)
        spec = _fee_for(self.config, src_cur)
        pct = float(spec.get("percent", 0.0))
        quote = Quote(
            id=qid, uuid=_uuid(qid), sourceCurrency=src_cur, targetCurrency=target_currency,
            sourceAmount=src, targetAmount=tgt, rate=rate,
            rateWithoutFee=round(rate / (1 - pct) if pct < 1 else rate, 6),
            rateType="FIXED", fee=fee, payableAmount=payable, guaranteedTargetAmount=tgt,
            paymentOptions=_payment_options(self.config, src_cur, target_currency, "BALANCE",
                                            "BANK_TRANSFER", target_acct.id),
            priceSetId=1, createdTime=now, expiresTime=_addsec(now, 300), status="ACTIVE")
        self.config.quotes[str(qid)] = quote
        src_bal.amount = _round(src_bal.amount - payable, dig_s)
        tid = self._alloc("transfer_seq", self.config.transfers)
        payment = TransferPayment(id=self._alloc("payment_seq", {}), type="BALANCE",
                                  currency=src_cur, amount=payable)
        events = [
            TimelineEvent(title="Transfer created", context="incoming_payment_waiting",
                          status="COMPLETED", timestamp=now, date=_fmt_date(_parse(now))),
            TimelineEvent(title="Payment received", context="processing", status="COMPLETED",
                          timestamp=now, date=_fmt_date(_parse(now))),
            TimelineEvent(title="Money converted", context="funds_converted",
                          status="COMPLETED", timestamp=_addsec(now, 60),
                          date=_fmt_date(_parse(_addsec(now, 60)))),
            TimelineEvent(title="Funds received", context="completed", status="COMPLETED",
                          timestamp=_addsec(now, 120), date=_fmt_date(_parse(_addsec(now, 120)))),
        ]
        transfer = Transfer(
            id=tid, uuid=_uuid(tid + 2000), quoteUuid=quote.uuid,
            customerTransactionId=f"conv-{source_balance_id}-{target_currency}-{tid}",
            profileId=pid, sourceCurrency=src_cur, targetCurrency=target_currency,
            sourceValue=payable, targetValue=tgt, rate=rate, totalFee=fee,
            status="completed", targetAccount=target_acct.id, sourceBalance=source_balance_id,
            reference=reference, created=now, estimatedDelivery="by 4pm",
            complianceReview=False, payments=[payment], timeline=list(events),
            fundedAt=now)
        quote.status = "USED"
        self.config.transfers[str(tid)] = transfer
        target_bal = next((b for b in self.config.balances.values()
                           if b.currency == target_currency and b.type == "AVAILABLE"
                           and b.status == "ACTIVE"), None)
        if target_bal is not None:
            target_bal.amount = _round(target_bal.amount + tgt, dig_t)
        return self._effective_transfer(transfer)

    # ---- batch -----------------------------------------------------------
    @tool
    def create_batch_transfer(self, profile_id: Optional[int] = None, quote_uuid: str = "",
                              name: str = "", source_balance_id: Optional[int] = None,
                              target_account_ids: Optional[list] = None) -> dict:
        """Open a batch that shares one quote.

        Args:
            profile_id: profile id (defaults to desk profile).
            quote_uuid: dashed UUID of an ACTIVE quote.
            name: batch name.
            source_balance_id: optional funding balance id.
            target_account_ids: list of recipient ids for child payouts.

        Returns:
            BatchTransfer dictionary.
        """
        pid = profile_id or self.config.desk_profile.profile_id
        quote = next((q for q in self.config.quotes.values() if q.uuid == quote_uuid), None)
        if quote is None:
            return self._err("VALIDATION_ERROR", "/v1/batch-transfers", "quoteUuid", "quote not found")
        eff = _effective_quote_status(self.config, quote, self.config.current_time)
        if eff == "EXPIRED":
            return self._err("QUOTE_EXPIRED", "/v1/batch-transfers", "quoteUuid", "quote has expired")
        if eff == "USED" or _is_reserved_by_batch(self.config, quote_uuid):
            return self._err("QUOTE_USED", "/v1/batch-transfers", "quoteUuid", "quote already used")
        for acc in (target_account_ids or []):
            if str(acc) not in self.config.recipients:
                return self._err("INVALID_TARGET_ACCOUNT", "/v1/batch-transfers", "targetAccountIds",
                                 f"recipient {acc} not found")
        bid = self._alloc("batch_seq", self.config.batches)
        batch = BatchTransfer(id=bid, profile=pid, quoteUuid=quote.uuid, name=name,
                              sourceBalance=source_balance_id, status="IN_PROGRESS",
                              transfers=[], targetAccountIds=list(target_account_ids or []),
                              created=self.config.current_time)
        self.config.batches[str(bid)] = batch
        out = batch.model_dump()
        out["transfers"] = []
        return out

    @tool
    def get_batch_transfer(self, batch_id: int) -> dict:
        """Read a batch and its child transfers.

        Args:
            batch_id: Wise batch id.

        Returns:
            BatchTransfer dictionary.
        """
        b = self.config.batches.get(str(batch_id))
        if b is None:
            return self._err("BATCH_NOT_FOUND", f"/v1/batch-transfers/{batch_id}", "id", "batch not found")
        out = b.model_dump()
        children = []
        for ch in b.transfers:
            t = self.config.transfers.get(str(ch.id))
            if t is not None:
                children.append({"id": t.id, "status": self._effective_transfer(t)["status"],
                                 "sourceCurrency": t.sourceCurrency,
                                 "targetCurrency": t.targetCurrency,
                                 "targetValue": t.targetValue, "targetAccount": t.targetAccount})
        out["transfers"] = children
        return out

    @tool
    def fund_batch_transfer(self, batch_id: int, source_balance_id: int) -> dict:
        """Execute all batch payments from a balance.

        Args:
            batch_id: Wise batch id.
            source_balance_id: the funding balance id.

        Returns:
            BatchTransfer dictionary with child transfers.
        """
        b = self.config.batches.get(str(batch_id))
        if b is None:
            return self._err("BATCH_NOT_FOUND", f"/v1/batch-transfers/{batch_id}/payments",
                             "id", "batch not found")
        if b.status != "IN_PROGRESS":
            return self._err("BATCH_STATE_INVALID", f"/v1/batch-transfers/{batch_id}/payments",
                             "status", "batch not in progress")
        quote = next((q for q in self.config.quotes.values() if q.uuid == b.quoteUuid), None)
        if quote is None or _effective_quote_status(self.config, quote, self.config.current_time) == "EXPIRED":
            return self._err("QUOTE_EXPIRED", f"/v1/batch-transfers/{batch_id}/payments",
                             "quoteUuid", "quote has expired")
        targets = b.targetAccountIds
        if not targets:
            return self._err("BATCH_STATE_INVALID", f"/v1/batch-transfers/{batch_id}/payments",
                             "targetAccountIds", "batch has no child transfers")
        bal = self.config.balances.get(str(source_balance_id))
        if bal is None:
            return self._err("BALANCE_NOT_FOUND", f"/v1/batch-transfers/{batch_id}/payments",
                             "sourceBalanceId", "balance not found")
        if bal.type != "AVAILABLE" or bal.status != "ACTIVE":
            return self._err("BALANCE_NOT_FOUND", f"/v1/batch-transfers/{batch_id}/payments",
                             "sourceBalanceId", "balance not usable")
        if bal.currency != quote.sourceCurrency:
            return self._err("BALANCE_CURRENCY_MISMATCH", f"/v1/batch-transfers/{batch_id}/payments",
                             "sourceBalanceId",
                             f"balance {source_balance_id} is in {bal.currency}, batch source is {quote.sourceCurrency}")
        payable = quote.payableAmount
        total = round(payable * len(targets), _currency_digits(self.config, bal.currency))
        if bal.amount + 1e-9 < total:
            return self._err("INSUFFICIENT_BALANCE", f"/v1/batch-transfers/{batch_id}/payments",
                             "sourceBalanceId",
                             f"balance {source_balance_id} has {round(bal.amount, _currency_digits(self.config, bal.currency))}, needs {total}")
        now = self.config.current_time
        children = []
        for idx, acc in enumerate(targets):
            tid = self._alloc("transfer_seq", self.config.transfers)
            payment = TransferPayment(id=self._alloc("payment_seq", {}), type="BALANCE",
                                      currency=bal.currency, amount=payable)
            transfer = Transfer(
                id=tid, uuid=_uuid(tid + 3000), quoteUuid=quote.uuid,
                customerTransactionId=f"batch-{batch_id}-{idx}",
                profileId=b.profile, sourceCurrency=quote.sourceCurrency,
                targetCurrency=quote.targetCurrency, sourceValue=quote.payableAmount,
                targetValue=quote.targetAmount if quote.targetAmount is not None else 0.0,
                rate=quote.rate, totalFee=quote.fee, status="completed",
                targetAccount=acc, sourceBalance=source_balance_id, reference=b.name,
                created=now, estimatedDelivery=quote.paymentOptions[0].estimatedDelivery if quote.paymentOptions else "in 2 days",
                complianceReview=False, payments=[payment],
                timeline=[TimelineEvent(title="Transfer created", context="incoming_payment_waiting",
                                        status="COMPLETED", timestamp=now, date=_fmt_date(_parse(now))),
                          TimelineEvent(title="Payment received", context="processing",
                                        status="COMPLETED", timestamp=now, date=_fmt_date(_parse(now))),
                          TimelineEvent(title="Money converted", context="funds_converted",
                                        status="COMPLETED", timestamp=_addsec(now, 60),
                                        date=_fmt_date(_parse(_addsec(now, 60)))),
                          TimelineEvent(title="Sent to recipient bank", context="outgoing_payment_sent",
                                        status="COMPLETED", timestamp=_addsec(now, 120),
                                        date=_fmt_date(_parse(_addsec(now, 120)))),
                          TimelineEvent(title="Funds received", context="completed",
                                        status="COMPLETED", timestamp=_addsec(now, 180),
                                        date=_fmt_date(_parse(_addsec(now, 180))))],
                fundedAt=now)
            self.config.transfers[str(tid)] = transfer
            children.append(BatchChild(id=tid, status="completed", sourceCurrency=quote.sourceCurrency,
                                       targetCurrency=quote.targetCurrency,
                                       targetValue=round(quote.targetAmount if quote.targetAmount is not None else 0.0, _currency_digits(self.config, quote.targetCurrency)),
                                       targetAccount=acc))
        bal.amount = _round(bal.amount - total, _currency_digits(self.config, bal.currency))
        quote.status = "USED"
        b.status = "COMPLETED"
        b.sourceBalance = source_balance_id
        b.transfers = children
        return self.get_batch_transfer(batch_id)

    # ---- deadlines & compliance ------------------------------------------
    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_id: Optional[int] = None,
                       horizon_days: int = 30, include_overdue: bool = True) -> dict:
        """Surface the derived dated-obligation inventory.

        Args:
            category: optional category filter.
            subject_id: optional subject id filter.
            horizon_days: how far ahead to include.
            include_overdue: whether to include overdue rows.

        Returns:
            list of Deadline dictionaries.
        """
        now = self.config.current_time
        now_dt = _parse(now)
        rows = []
        for q in self.config.quotes.values():
            if q.rateType == "FIXED" and q.expiresTime and q.status == "ACTIVE":
                rows.append(self._mk_deadline("quote_expiry", "quote", str(q.id), q.expiresTime,
                                              "rate no longer guaranteed; re-quote",
                                              "rate no longer guaranteed; re-quote", now_dt))
        for t in self.config.transfers.values():
            pr = _project(self.config, t, now)
            if pr["status"] == "incoming_payment_waiting":
                due = _adddays(t.created, self.config.desk_profile.auto_cancel_after_days)
                rows.append(self._mk_deadline("funding_due", "transfer", str(t.id), due,
                                              "unfunded transfer auto-cancelled",
                                              "unfunded transfer auto-cancelled", now_dt))
            if pr["status"] not in ("cancelled", "declined", "completed"):
                est_due = _adddays(t.created, 2)
                rows.append(self._mk_deadline("delivery_estimate", "transfer", str(t.id), est_due,
                                              f"payout arrives by {t.estimatedDelivery or 'estimate'}",
                                              "payout arrives by estimate", now_dt))
        for b in self.config.batches.values():
            if b.status == "IN_PROGRESS":
                q = next((qq for qq in self.config.quotes.values() if qq.uuid == b.quoteUuid), None)
                if q and q.expiresTime and q.status == "ACTIVE":
                    rows.append(self._mk_deadline("batch_run", "batch", str(b.id), q.expiresTime,
                                                  "batch must execute before quote expires",
                                                  "batch must execute before quote expires", now_dt))
        out = []
        for r in rows:
            if category and r.category != category:
                continue
            if subject_id is not None and str(subject_id) != r.subject_id:
                continue
            if r.due_at and _parse(r.due_at) > now_dt + timedelta(days=horizon_days):
                continue
            if not include_overdue and r.status == "overdue":
                continue
            out.append(r.model_dump())
        return out

    def _mk_deadline(self, cat, stype, sid, due_at, obligation, consequence, now_dt) -> Deadline:
        now = _ts(now_dt)
        due_dt = _parse(due_at)
        days_left = round((due_dt - now_dt).total_seconds() / 86400.0, 1)
        if due_dt < now_dt:
            status = "overdue"
        elif (due_dt - now_dt).total_seconds() <= 2 * 86400:
            status = "due_soon"
        else:
            status = "upcoming"
        return Deadline(deadline_id=f"dl-{cat}-{sid}", category=cat, subject_type=stype,
                        subject_id=str(sid), obligation=obligation, basis_at=now, due_at=due_at,
                        days_remaining=days_left, status=status, consequence=consequence)

    @tool
    def check_compliance(self, transfer_id: Optional[int] = None, batch_id: Optional[int] = None,
                         as_of: Optional[str] = None) -> dict:
        """Audit gate recomputing clocks and cross-checks.

        Args:
            transfer_id: optional transfer id to scope the audit.
            batch_id: optional batch id to scope the audit.
            as_of: optional evaluation instant (default now).

        Returns:
            {status, findings[]}.
        """
        now = as_of or self.config.current_time
        findings = []
        for q in self.config.quotes.values():
            eff = _effective_quote_status(self.config, q, now)
            if eff == "EXPIRED":
                findings.append({"level": "error", "rule": "quote_expiry",
                                 "message": f"Quote {q.id} has expired",
                                 "remediation": "create a new quote"})
            elif q.rateType == "FIXED" and q.expiresTime and _parse(now) < _parse(q.expiresTime):
                left = (_parse(q.expiresTime) - _parse(now)).total_seconds()
                findings.append({"level": "warning", "rule": "quote_expiry",
                                 "message": f"Quote {q.id} expires in {int(left)}s",
                                 "remediation": "fund transfer before expiry"})
        for t in self.config.transfers.values():
            if transfer_id is not None and t.id != transfer_id:
                continue
            pr = _project(self.config, t, now)
            if pr["status"] == "cancelled" and t.status != "cancelled":
                findings.append({"level": "error", "rule": "funding_due",
                                 "message": f"Transfer {t.id} auto-cancelled (unfunded past grace)",
                                 "remediation": "fund within auto_cancel_after_days"})
            if pr["status"] == "processing" and pr["compliance_review"]:
                findings.append({"level": "warning", "rule": "compliance_hold",
                                 "message": f"Transfer {t.id} held for compliance review",
                                 "remediation": "clear compliance hold"})
            if pr["status"] == "declined":
                findings.append({"level": "error", "rule": "compliance_review",
                                 "message": f"Transfer {t.id} declined by compliance",
                                 "remediation": "re-submit with corrected details"})
        for b in self.config.batches.values():
            if batch_id is not None and b.id != batch_id:
                continue
            if b.status == "IN_PROGRESS":
                q = next((qq for qq in self.config.quotes.values() if qq.uuid == b.quoteUuid), None)
                if q is None or _effective_quote_status(self.config, q, now) == "EXPIRED":
                    findings.append({"level": "error", "rule": "batch_run",
                                     "message": f"Batch {b.id} quote no longer active",
                                     "remediation": "execute batch before quote expires"})
        for t in self.config.transfers.values():
            if transfer_id is not None and t.id != transfer_id:
                continue
            if t.sourceBalance is not None:
                bal = self.config.balances.get(str(t.sourceBalance))
                if bal is not None and bal.amount + 1e-9 < t.sourceValue:
                    findings.append({"level": "warning", "rule": "balance_sufficiency",
                                     "message": f"Balance {t.sourceBalance} insufficient for transfer {t.id}",
                                     "remediation": "top up balance or reduce payable"})
        if any(f["level"] == "error" for f in findings):
            status = "ERROR"
        elif findings:
            status = "WARN"
        else:
            status = "OK"
        return {"status": status, "findings": findings}


TOOL_CLASS = WiseCrossBorderPaymentsDesk