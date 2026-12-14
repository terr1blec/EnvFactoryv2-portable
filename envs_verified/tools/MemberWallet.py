"""MemberWallet: TravelClub's club finance desk for saved methods, the documented
CAD to USD rate, and the payment authorizations, captures, voids and refunds that
the booking desk and the attraction box office request."""

from __future__ import annotations

import copy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


HOLD_WINDOW = timedelta(days=7)
OPENING_MEMBER_REFERENCE = "MEM-2026-014"
OPENING_DEFAULT_METHOD = "pm_1TcClubVisa4242"
OPENING_RATE_REFERENCE = "fxr_20260720_cad_usd"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

_DECLINE_CODES: Dict[str, Tuple[str, str]] = {
    "lost": ("lost_card", "Your card was reported lost."),
    "stolen": ("stolen_card", "Your card was reported stolen."),
    "frozen": ("do_not_honor", "This saved method is frozen by club finance."),
    "revoked": ("card_declined", "This saved method has been revoked."),
    "expired": ("expired_card", "Your card has expired."),
}


def _error(
    code: str,
    message: str,
    param: Optional[str] = None,
    error_type: str = "invalid_request_error",
) -> dict:
    return {"error": {"type": error_type, "code": code, "message": message, "param": param}}


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("date must be written YYYY-MM-DD")
    return parsed


def _round_half_up(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _method_expired(method: "PaymentMethod", now: datetime) -> bool:
    return (now.year, now.month) > (method.exp_year, method.exp_month)


def _effective_method_status(method: "PaymentMethod", now: datetime) -> str:
    if method.status == "active" and _method_expired(method, now):
        return "expired"
    return method.status


def _effective_payment_state(
    payment: "Payment", now: datetime
) -> Tuple[str, Optional[str], Optional[str]]:
    if payment.status == "requires_capture" and payment.authorized_at:
        try:
            expiry = _parse_instant(payment.authorized_at) + HOLD_WINDOW
        except ValueError:
            return payment.status, payment.canceled_at, payment.cancellation_reason
        if expiry <= now:
            return "canceled", _format_instant(expiry), "automatic"
    return payment.status, payment.canceled_at, payment.cancellation_reason


class PaymentError(BaseModel):
    """Decline details carried by a payment that failed authorization."""

    type: str = Field(description="Error type, for example card_error.")
    code: str = Field(description="Error code, for example expired_card.")
    decline_code: str = Field(description="Decline code exposed to the requester.")
    message: str = Field(description="Human-readable decline message.")


class Wallet(BaseModel):
    """MemberWallet's money-side record for one club member."""

    member_reference: str = Field(description="Opaque member join key supplied by TripDesk.")
    holder_name: str = Field(description="Display name used on statements and billing readback.")
    charge_currency: Literal["usd"] = Field(description="Fixed charge currency for this club wallet.")
    default_payment_method_reference: Optional[str] = Field(
        description="Token of the wallet default saved method, or null when none is usable."
    )
    created_at: str = Field(description="ISO 8601 instant when the wallet record was opened.")


class PaymentMethod(BaseModel):
    """A tokenized saved card attached to a member wallet; no PAN or CVC is stored."""

    payment_method_reference: str = Field(description="Opaque tokenized saved-method reference.")
    member_reference: str = Field(description="Wallet that owns this saved method.")
    type: Literal["card"] = Field(description="Saved-method type; the club stores only card.")
    brand: Literal["visa", "mastercard", "amex", "discover"] = Field(description="Card brand.")
    last4: str = Field(description="Last four characters of the tokenized card.")
    exp_month: int = Field(ge=1, le=12, description="Card expiry month.")
    exp_year: int = Field(description="Four-digit card expiry year.")
    funding: Literal["credit", "debit", "prepaid"] = Field(description="Card funding type.")
    country: str = Field(min_length=2, max_length=2, description="ISO 3166-1 alpha-2 issuer country.")
    billing_name: str = Field(description="Billing name shown with the saved method.")
    postal_code: str = Field(description="Billing postal code shown with the saved method.")
    status: Literal["active", "frozen", "lost", "stolen", "expired", "revoked"] = Field(
        description="Stored method status; effective expired is derived from the expiry month."
    )
    is_default: bool = Field(description="Whether this is the wallet default method.")
    attached_at: str = Field(description="ISO 8601 instant the token was attached to the wallet.")
    revoked_at: Optional[str] = Field(description="ISO 8601 instant the method was blocked, or null.")
    replaced_by_reference: Optional[str] = Field(description="Replacement token supplied when blocked, or null.")
    revoked_reason: Optional[Literal["lost", "stolen", "frozen", "expired", "revoked"]] = Field(
        description="Reason the method was blocked, or null while active."
    )


class ConversionRate(BaseModel):
    """The club's documented, versioned CAD to USD policy rate."""

    rate_reference: str = Field(description="Version identifier prefixed fxr_.")
    from_currency: Literal["cad"] = Field(description="Source currency; always cad.")
    to_currency: Literal["usd"] = Field(description="Target currency; always usd.")
    rate: float = Field(description="Decimal CAD-to-USD multiplier.")
    effective_from: str = Field(description="Date the version applies from, YYYY-MM-DD.")
    published_at: str = Field(description="ISO 8601 instant the version was published.")
    published_by: str = Field(description="Publisher identity; club_finance for policy versions.")
    status: Literal["published", "superseded", "withdrawn"] = Field(description="Version status.")
    supersedes_reference: Optional[str] = Field(description="Prior version this one replaced, or null.")
    superseded_by_reference: Optional[str] = Field(description="Later version that replaced this one, or null.")
    note: str = Field(description="Short policy note stored with the version.")


class Payment(BaseModel):
    """One USD authorization or charge owned by MemberWallet."""

    payment_reference: str = Field(description="Payment identifier prefixed pi_.")
    requesting_party: Literal["booking_desk", "admission_desk"] = Field(description="Who requested the charge.")
    external_reference: str = Field(description="Requester's own authorization or order reference.")
    trip_case_reference: Optional[str] = Field(description="TripDesk trip-case reference, or null.")
    member_reference: str = Field(description="Wallet member whose saved method was used.")
    payment_method_reference: str = Field(description="Saved-method token authorized or declined.")
    amount: int = Field(description="Requested amount in USD cents.")
    currency: Literal["usd"] = Field(description="Charge currency; always usd.")
    source_amount: Optional[int] = Field(description="Provider CAD amount in cents, or null.")
    source_currency: Optional[Literal["cad"]] = Field(description="Currency of source_amount, or null.")
    conversion_rate_reference: Optional[str] = Field(description="ConversionRate version recorded, or null.")
    conversion_rate: Optional[float] = Field(description="Rate copied from that version, or null.")
    conversion_mismatch: bool = Field(description="True when a supplied CAD basis does not reconcile to amount.")
    capture_method: Literal["automatic", "manual"] = Field(description="automatic purchase or manual hold.")
    status: Literal[
        "requires_payment_method", "requires_capture", "processing", "succeeded", "canceled"
    ] = Field(description="Payment status.")
    amount_captured: int = Field(description="Captured amount in USD cents.")
    amount_refunded: int = Field(description="Sum of succeeded refunds in USD cents.")
    amount_refund_pending: int = Field(description="Sum of pending refunds in USD cents.")
    last_payment_error: Optional[PaymentError] = Field(description="Decline details, or null.")
    description: str = Field(description="Human-readable charge description.")
    requester_reference_list: List[str] = Field(description="Requester reservation or order references.")
    created_at: str = Field(description="ISO 8601 instant the record was created.")
    authorized_at: Optional[str] = Field(description="ISO 8601 instant authorization succeeded, or null.")
    captured_at: Optional[str] = Field(description="ISO 8601 instant the payment was captured, or null.")
    canceled_at: Optional[str] = Field(description="ISO 8601 instant the payment was canceled, or null.")
    cancellation_reason: Optional[Literal["requested_by_customer", "duplicate", "fraudulent", "automatic"]] = Field(
        description="Reason the payment was canceled, or null."
    )


class Refund(BaseModel):
    """A full or partial return of a captured payment."""

    refund_reference: str = Field(description="Refund identifier prefixed re_.")
    payment_reference: str = Field(description="Captured payment being refunded.")
    amount: int = Field(description="Refund amount in USD cents.")
    currency: Literal["usd"] = Field(description="Refund currency; always usd.")
    reason: Literal["duplicate", "fraudulent", "requested_by_customer"] = Field(description="Closed refund reason.")
    reason_detail: str = Field(description="Club basis for the refund.")
    requester_request_reference: str = Field(description="Requester's own refund request reference.")
    status: Literal["pending", "succeeded", "failed", "canceled"] = Field(description="Refund status.")
    failure_reason: Optional[Literal["card_revoked", "card_expired"]] = Field(
        description="card_revoked or card_expired when the refund failed, otherwise null."
    )
    created_at: str = Field(description="ISO 8601 instant the refund record was created.")
    settled_at: Optional[str] = Field(description="ISO 8601 instant the refund settled, or null while pending.")


def _opening_wallets() -> Dict[str, Wallet]:
    return {
        OPENING_MEMBER_REFERENCE: Wallet(
            member_reference=OPENING_MEMBER_REFERENCE,
            holder_name="Club member",
            charge_currency="usd",
            default_payment_method_reference=OPENING_DEFAULT_METHOD,
            created_at="2026-05-04T15:20:00Z",
        ),
        "MEM-0001": Wallet(
            member_reference="MEM-0001",
            holder_name="Nora Whitfield",
            charge_currency="usd",
            default_payment_method_reference="pm_saved_1",
            created_at="2026-05-04T15:20:00Z",
        ),
        "MEM-0002": Wallet(
            member_reference="MEM-0002",
            holder_name="Desmond Aluko",
            charge_currency="usd",
            default_payment_method_reference="pm_saved_2",
            created_at="2026-05-04T15:20:00Z",
        ),
    }


def _opening_payment_methods() -> Dict[str, PaymentMethod]:
    return {
        OPENING_DEFAULT_METHOD: PaymentMethod(
            payment_method_reference=OPENING_DEFAULT_METHOD,
            member_reference=OPENING_MEMBER_REFERENCE,
            type="card",
            brand="visa",
            last4="4242",
            exp_month=8,
            exp_year=2028,
            funding="credit",
            country="US",
            billing_name="Club member",
            postal_code="14202",
            status="active",
            is_default=True,
            attached_at="2026-05-04T15:20:00Z",
            revoked_at=None,
            replaced_by_reference=None,
            revoked_reason=None,
        ),
        "pm_1TcClubExp0826": PaymentMethod(
            payment_method_reference="pm_1TcClubExp0826",
            member_reference=OPENING_MEMBER_REFERENCE,
            type="card",
            brand="visa",
            last4="1111",
            exp_month=8,
            exp_year=2026,
            funding="credit",
            country="US",
            billing_name="Club member",
            postal_code="14202",
            status="active",
            is_default=False,
            attached_at="2026-05-04T15:20:00Z",
            revoked_at=None,
            replaced_by_reference=None,
            revoked_reason=None,
        ),
        "pm_saved_1": PaymentMethod(
            payment_method_reference="pm_saved_1",
            member_reference="MEM-0001",
            type="card",
            brand="visa",
            last4="4242",
            exp_month=8,
            exp_year=2028,
            funding="credit",
            country="US",
            billing_name="Nora Whitfield",
            postal_code="14202",
            status="active",
            is_default=True,
            attached_at="2026-05-04T15:20:00Z",
            revoked_at=None,
            replaced_by_reference=None,
            revoked_reason=None,
        ),
        "pm_saved_2": PaymentMethod(
            payment_method_reference="pm_saved_2",
            member_reference="MEM-0002",
            type="card",
            brand="mastercard",
            last4="5555",
            exp_month=10,
            exp_year=2028,
            funding="credit",
            country="US",
            billing_name="Desmond Aluko",
            postal_code="14202",
            status="active",
            is_default=True,
            attached_at="2026-05-04T15:20:00Z",
            revoked_at=None,
            replaced_by_reference=None,
            revoked_reason=None,
        ),
    }


def _opening_conversion_rates() -> Dict[str, ConversionRate]:
    return {
        OPENING_RATE_REFERENCE: ConversionRate(
            rate_reference=OPENING_RATE_REFERENCE,
            from_currency="cad",
            to_currency="usd",
            rate=0.73,
            effective_from="2026-07-20",
            published_at="2026-07-20T13:00:00Z",
            published_by="club_finance",
            status="published",
            supersedes_reference=None,
            superseded_by_reference=None,
            note="Documented club rate for CAD provider offers.",
        )
    }


class MemberWalletState(BaseModel):
    """Complete MemberWallet state."""

    current_time: str = Field(default=OPENING_INSTANT, description="Current ISO 8601 UTC instant.")
    wallets: Dict[str, Wallet] = Field(default_factory=_opening_wallets)
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=_opening_payment_methods)
    conversion_rates: Dict[str, ConversionRate] = Field(default_factory=_opening_conversion_rates)
    payments: Dict[str, Payment] = Field(default_factory=dict)
    refunds: Dict[str, Refund] = Field(default_factory=dict)
    payment_seq: int = Field(default=0, description="Last issued payment identifier sequence.")
    refund_seq: int = Field(default=0, description="Last issued refund identifier sequence.")
    rate_seq: int = Field(default=1, description="Last issued conversion rate version sequence.")


AUTHORING_POLICY = {
    "seed": ["/wallets", "/payment_methods", "/conversion_rates"],
    "advance": [],
    "protected": [
        "/current_time",
        "/payments",
        "/refunds",
        "/payment_seq",
        "/refund_seq",
        "/rate_seq",
    ],
    "collections": {
        "/wallets": {"key": "member_reference"},
        "/payment_methods": {"key": "payment_method_reference"},
        "/conversion_rates": {
            "key": "rate_reference",
            "counter": "/rate_seq",
            "counter_prefix": "fxr_",
            "counter_pattern": "^fxr_\\d{8}_v(\\d+)$",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/payments": {
            "key": "payment_reference",
            "counter": "/payment_seq",
            "counter_prefix": "pi_",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/refunds": {
            "key": "refund_reference",
            "counter": "/refund_seq",
            "counter_prefix": "re_",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (host owns paths, clock and counters)."""
    wallets = after.get("wallets") or {}
    methods = after.get("payment_methods") or {}
    rates = after.get("conversion_rates") or {}

    for ref, wallet in wallets.items():
        if wallet.get("member_reference") != ref:
            raise ValueError(
                f"wallet {ref}: member_reference must equal the collection key {ref!r}."
            )
        if wallet.get("charge_currency") != "usd":
            raise ValueError(f"wallet {ref}: charge_currency must be 'usd'.")
        default = wallet.get("default_payment_method_reference")
        if default is not None:
            method = methods.get(default)
            if method is None or method.get("member_reference") != ref:
                raise ValueError(
                    f"wallet {ref}: default_payment_method_reference {default!r} must name a saved "
                    f"method attached to this wallet; attach the token first or set the default to null."
                )

    for ref, method in methods.items():
        if method.get("payment_method_reference") != ref:
            raise ValueError(
                f"payment method {ref}: payment_method_reference must equal the collection key {ref!r}."
            )
        owner = method.get("member_reference")
        if owner not in wallets:
            raise ValueError(
                f"payment method {ref}: member_reference {owner!r} has no wallet; "
                f"attach the token to an existing wallet member_reference."
            )
        if method.get("type") != "card":
            raise ValueError(f"payment method {ref}: type must be 'card'.")
        if method.get("status") != "active" and method.get("revoked_reason") is None:
            raise ValueError(
                f"payment method {ref}: a blocked method needs revoked_reason matching its status."
            )
        if method.get("is_default") and wallets[owner].get("default_payment_method_reference") != ref:
            raise ValueError(
                f"payment method {ref}: is_default is true but wallet {owner} names a different default."
            )

    published = [ref for ref, rate in rates.items() if rate.get("status") == "published"]
    if len(published) > 1:
        raise ValueError(
            "conversion_rates: only one CAD to USD version may be published at a time; "
            f"supersede or withdraw all but one of {sorted(published)}."
        )
    for ref, rate in rates.items():
        if rate.get("rate_reference") != ref:
            raise ValueError(f"conversion rate {ref}: rate_reference must equal the collection key {ref!r}.")
        if rate.get("from_currency") != "cad" or rate.get("to_currency") != "usd":
            raise ValueError(f"conversion rate {ref}: only cad to usd versions are documented.")
        if float(rate.get("rate") or 0) <= 0:
            raise ValueError(f"conversion rate {ref}: rate must be greater than 0.")
        for link in ("supersedes_reference", "superseded_by_reference"):
            target = rate.get(link)
            if target is not None and target not in rates:
                raise ValueError(f"conversion rate {ref}: {link} {target!r} does not exist.")

    for ref, payment in (after.get("payments") or {}).items():
        if payment.get("payment_reference") != ref:
            raise ValueError(f"payment {ref}: payment_reference must equal the collection key {ref!r}.")
        if payment.get("member_reference") not in wallets:
            raise ValueError(f"payment {ref}: member_reference has no wallet.")
        if payment.get("payment_method_reference") not in methods:
            raise ValueError(f"payment {ref}: payment_method_reference names no saved method.")
        if payment.get("conversion_rate_reference") is not None and (
            payment.get("conversion_rate_reference") not in rates
        ):
            raise ValueError(f"payment {ref}: conversion_rate_reference names no rate version.")

    for ref, refund in (after.get("refunds") or {}).items():
        if refund.get("refund_reference") != ref:
            raise ValueError(f"refund {ref}: refund_reference must equal the collection key {ref!r}.")
        if refund.get("payment_reference") not in (after.get("payments") or {}):
            raise ValueError(f"refund {ref}: payment_reference names no payment.")


def advance(state: dict, new_time: str) -> dict:
    """Move the wallet clock and auto-cancel manual holds older than 7 days."""
    result = copy.deepcopy(state)
    result["current_time"] = new_time
    now = _parse_instant(new_time)
    payments = result.get("payments") or {}
    for payment in payments.values():
        if payment.get("status") != "requires_capture":
            continue
        authorized_at = payment.get("authorized_at")
        if not authorized_at:
            continue
        expiry = _parse_instant(authorized_at) + HOLD_WINDOW
        if expiry <= now:
            payment["status"] = "canceled"
            payment["cancellation_reason"] = "automatic"
            payment["canceled_at"] = _format_instant(expiry)
    return result


class MemberWallet:
    """TravelClub finance desk: saved methods, documented rate, payments and refunds."""

    def __init__(self, config: dict):
        self.config = MemberWalletState(**config)

    # --- internal helpers -------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _now_instant(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _current_rate(self) -> Optional[ConversionRate]:
        for rate in self.config.conversion_rates.values():
            if rate.status == "published":
                return rate
        return None

    def _cited_count(self, rate_reference: str) -> int:
        return sum(
            1
            for payment in self.config.payments.values()
            if payment.conversion_rate_reference == rate_reference
        )

    def _peek_payment_reference(self) -> Tuple[int, str]:
        seq = int(self.config.payment_seq) + 1
        while (
            f"pi_{seq:08d}" in self.config.payments or f"pi_{seq}" in self.config.payments
        ):
            seq += 1
        return seq, f"pi_{seq:08d}"

    def _peek_refund_reference(self) -> Tuple[int, str]:
        seq = int(self.config.refund_seq) + 1
        while f"re_{seq:08d}" in self.config.refunds or f"re_{seq}" in self.config.refunds:
            seq += 1
        return seq, f"re_{seq:08d}"

    def _wallet_methods(self, member_reference: str) -> List[PaymentMethod]:
        methods = [
            method
            for method in self.config.payment_methods.values()
            if method.member_reference == member_reference
        ]
        methods.sort(key=lambda m: (not m.is_default, m.attached_at, m.payment_method_reference))
        return methods

    def _method_payload(self, method: PaymentMethod, include_member: bool = False) -> dict:
        now = self._now_instant()
        payload: Dict[str, object] = {"payment_method_reference": method.payment_method_reference}
        if include_member:
            payload["member_reference"] = method.member_reference
        payload.update(
            {
                "type": method.type,
                "brand": method.brand,
                "last4": method.last4,
                "exp_month": method.exp_month,
                "exp_year": method.exp_year,
                "funding": method.funding,
                "country": method.country,
                "billing_name": method.billing_name,
                "postal_code": method.postal_code,
                "status": method.status,
                "effective_status": _effective_method_status(method, now),
                "is_default": method.is_default,
                "attached_at": method.attached_at,
                "revoked_at": method.revoked_at,
                "revoked_reason": method.revoked_reason,
                "replaced_by_reference": method.replaced_by_reference,
            }
        )
        return dict(payload)

    def _method_summary(self, payment_method_reference: str) -> Optional[dict]:
        method = self.config.payment_methods.get(payment_method_reference)
        if method is None:
            return None
        return {
            "brand": method.brand,
            "last4": method.last4,
            "exp_month": method.exp_month,
            "exp_year": method.exp_year,
            "funding": method.funding,
            "country": method.country,
            "status": method.status,
            "effective_status": _effective_method_status(method, self._now_instant()),
        }

    def _rate_payload(self, rate: ConversionRate, cited: int) -> dict:
        return {
            "rate_reference": rate.rate_reference,
            "from_currency": rate.from_currency,
            "to_currency": rate.to_currency,
            "rate": rate.rate,
            "effective_from": rate.effective_from,
            "published_at": rate.published_at,
            "published_by": rate.published_by,
            "status": rate.status,
            "supersedes_reference": rate.supersedes_reference,
            "superseded_by_reference": rate.superseded_by_reference,
            "note": rate.note,
            "cited_payment_count": cited,
        }

    def _refund_payload(self, refund: Refund) -> dict:
        return {
            "refund_reference": refund.refund_reference,
            "payment_reference": refund.payment_reference,
            "amount": refund.amount,
            "currency": refund.currency,
            "reason": refund.reason,
            "reason_detail": refund.reason_detail,
            "requester_request_reference": refund.requester_request_reference,
            "status": refund.status,
            "failure_reason": refund.failure_reason,
            "created_at": refund.created_at,
            "settled_at": refund.settled_at,
        }

    def _refunds_for(self, payment_reference: str) -> List[Refund]:
        refunds = [
            refund
            for refund in self.config.refunds.values()
            if refund.payment_reference == payment_reference
        ]
        refunds.sort(key=lambda r: (_parse_instant(r.created_at), r.refund_reference))
        return refunds

    def _payment_payload(
        self,
        payment: Payment,
        with_method: bool = False,
        with_refunds: bool = False,
    ) -> dict:
        status, canceled_at, cancellation_reason = _effective_payment_state(
            payment, self._now_instant()
        )
        payload: Dict[str, object] = {
            "payment_reference": payment.payment_reference,
            "requesting_party": payment.requesting_party,
            "external_reference": payment.external_reference,
            "trip_case_reference": payment.trip_case_reference,
            "member_reference": payment.member_reference,
            "payment_method_reference": payment.payment_method_reference,
        }
        if with_method:
            payload["payment_method"] = self._method_summary(payment.payment_method_reference)
        payload.update(
            {
                "amount": payment.amount,
                "currency": payment.currency,
                "source_amount": payment.source_amount,
                "source_currency": payment.source_currency,
                "conversion_rate_reference": payment.conversion_rate_reference,
                "conversion_rate": payment.conversion_rate,
                "conversion_mismatch": payment.conversion_mismatch,
                "capture_method": payment.capture_method,
                "status": status,
                "amount_captured": payment.amount_captured,
                "amount_refunded": payment.amount_refunded,
                "amount_refund_pending": payment.amount_refund_pending,
                "last_payment_error": (
                    payment.last_payment_error.model_dump()
                    if payment.last_payment_error is not None
                    else None
                ),
                "description": payment.description,
                "requester_reference_list": list(payment.requester_reference_list),
                "created_at": payment.created_at,
                "authorized_at": payment.authorized_at,
                "captured_at": payment.captured_at,
                "canceled_at": canceled_at,
                "cancellation_reason": cancellation_reason,
            }
        )
        if with_refunds:
            payload["refunds"] = [
                self._refund_payload(refund) for refund in self._refunds_for(payment.payment_reference)
            ]
        return dict(payload)

    # --- public tools -----------------------------------------------------
    @tool
    def get_wallet(self, member_reference: str) -> dict:
        """Resolve a club member's wallet with its saved methods and a payment summary.

        Args:
            member_reference: Opaque member join key supplied by TripDesk on the handoff, e.g. MEM-2026-014.

        Returns:
            The wallet record with charge_currency, the current default token, a payment_methods array
            carrying status and the derived effective_status (no PAN or CVC), and a payment_summary of
            USD cent totals. An unknown member is refused with code member_unknown.
        """
        if not isinstance(member_reference, str):
            return _error("parameter_invalid", "member_reference must be a string.", "member_reference")
        wallet = self.config.wallets.get(member_reference)
        if wallet is None:
            return _error(
                "member_unknown",
                "No wallet exists for this member reference.",
                "member_reference",
            )
        now = self._now_instant()
        payments = [
            payment
            for payment in self.config.payments.values()
            if payment.member_reference == member_reference
        ]
        authorized = 0
        captured = 0
        refunded = 0
        pending = 0
        for payment in payments:
            status, _, _ = _effective_payment_state(payment, now)
            if status in ("succeeded", "requires_capture"):
                authorized += payment.amount
            captured += payment.amount_captured
            refunded += payment.amount_refunded
            pending += payment.amount_refund_pending
        return {
            "member_reference": wallet.member_reference,
            "holder_name": wallet.holder_name,
            "charge_currency": wallet.charge_currency,
            "default_payment_method_reference": wallet.default_payment_method_reference,
            "created_at": wallet.created_at,
            "payment_methods": [
                self._method_payload(method) for method in self._wallet_methods(member_reference)
            ],
            "payment_summary": {
                "payment_count": len(payments),
                "authorized_amount": authorized,
                "captured_amount": captured,
                "refunded_amount": refunded,
                "pending_refund_amount": pending,
            },
        }

    @tool
    def register_payment_method(
        self,
        member_reference: str,
        payment_method_reference: str,
        brand: Literal["visa", "mastercard", "amex", "discover"],
        last4: str,
        exp_month: int,
        exp_year: int,
        funding: Literal["credit", "debit", "prepaid"],
        country: str,
        billing_name: Optional[str] = None,
        postal_code: Optional[str] = None,
        set_as_default: bool = False,
    ) -> dict:
        """Attach an already-tokenized saved card to a member's wallet.

        Args:
            member_reference: Wallet to attach the token to; the member_reference TripDesk supplied.
            payment_method_reference: Tokenized saved-method token produced outside MemberWallet; never a card number.
            brand: Card brand: visa, mastercard, amex or discover.
            last4: Last four characters of the tokenized card.
            exp_month: Card expiry month, 1 through 12.
            exp_year: Four-digit card expiry year; the card must not already be expired.
            funding: Card funding: credit, debit or prepaid.
            country: Two-letter ISO 3166-1 alpha-2 issuer country, e.g. US or CA.
            billing_name: Billing name stored with the token for statement readback.
            postal_code: Billing postal code stored with the token, e.g. 14202.
            set_as_default: When true, make this the wallet default and clear the previous default.

        Returns:
            The saved-method record with status, effective_status and is_default. Refusals use
            payment_method_already_attached, parameter_invalid or expired_card.
        """
        if not isinstance(member_reference, str) or member_reference not in self.config.wallets:
            return _error(
                "member_unknown", "No wallet exists for this member reference.", "member_reference"
            )
        if not isinstance(payment_method_reference, str) or not payment_method_reference:
            return _error(
                "parameter_invalid",
                "payment_method_reference must be a non-empty token string.",
                "payment_method_reference",
            )
        if payment_method_reference in self.config.payment_methods:
            return _error(
                "payment_method_already_attached",
                "This saved method is already attached to a wallet.",
                "payment_method_reference",
            )
        if not isinstance(brand, str) or brand not in ("visa", "mastercard", "amex", "discover"):
            return _error(
                "parameter_invalid",
                "brand must be one of visa, mastercard, amex or discover.",
                "brand",
            )
        if not isinstance(funding, str) or funding not in ("credit", "debit", "prepaid"):
            return _error(
                "parameter_invalid", "funding must be credit, debit or prepaid.", "funding"
            )
        if not isinstance(last4, str) or len(last4) != 4:
            return _error(
                "parameter_invalid", "last4 must be exactly four characters.", "last4"
            )
        if isinstance(exp_month, bool) or not isinstance(exp_month, int) or not 1 <= exp_month <= 12:
            return _error(
                "parameter_invalid", "exp_month must be an integer from 1 through 12.", "exp_month"
            )
        if isinstance(exp_year, bool) or not isinstance(exp_year, int) or not 1000 <= exp_year <= 9999:
            return _error(
                "parameter_invalid", "exp_year must be a four-digit integer year.", "exp_year"
            )
        if not isinstance(country, str) or len(country) != 2:
            return _error(
                "parameter_invalid",
                "country must be a two-letter ISO 3166-1 alpha-2 code.",
                "country",
            )
        if billing_name is not None and not isinstance(billing_name, str):
            return _error("parameter_invalid", "billing_name must be a string.", "billing_name")
        if postal_code is not None and not isinstance(postal_code, str):
            return _error("parameter_invalid", "postal_code must be a string.", "postal_code")
        if not isinstance(set_as_default, bool):
            return _error("parameter_invalid", "set_as_default must be a boolean.", "set_as_default")
        now = self._now_instant()
        if (now.year, now.month) > (exp_year, exp_month):
            return _error(
                "expired_card",
                "This card's expiry month and year are already in the past.",
                "exp_year",
            )

        wallet = self.config.wallets[member_reference]
        candidate = MemberWalletState(**self.config.model_dump())
        if set_as_default:
            for method in candidate.payment_methods.values():
                if method.member_reference == member_reference:
                    method.is_default = False
        new_method = PaymentMethod(
            payment_method_reference=payment_method_reference,
            member_reference=member_reference,
            type="card",
            brand=brand,
            last4=last4,
            exp_month=exp_month,
            exp_year=exp_year,
            funding=funding,
            country=country.upper(),
            billing_name=billing_name if billing_name is not None else wallet.holder_name,
            postal_code=postal_code if postal_code is not None else "",
            status="active",
            is_default=bool(set_as_default),
            attached_at=self._now(),
            revoked_at=None,
            replaced_by_reference=None,
            revoked_reason=None,
        )
        candidate.payment_methods[payment_method_reference] = new_method
        if set_as_default:
            candidate.wallets[member_reference].default_payment_method_reference = (
                payment_method_reference
            )
        self.config = MemberWalletState(**candidate.model_dump())
        stored = self.config.payment_methods[payment_method_reference]
        return self._method_payload(stored, include_member=True)

    @tool
    def set_default_payment_method(
        self, member_reference: str, payment_method_reference: str
    ) -> dict:
        """Change which saved method is the wallet default for the coordinator and booking desk.

        Args:
            member_reference: Wallet whose default changes.
            payment_method_reference: Token to make the wallet default; must belong to this wallet and
                be active and unexpired at the current instant.

        Returns:
            member_reference, the new default_payment_method_reference and a payment_methods array of
            every saved method of the wallet with is_default and status. Refusals use
            payment_method_not_in_wallet or payment_method_unusable.
        """
        if not isinstance(member_reference, str) or member_reference not in self.config.wallets:
            return _error(
                "member_unknown", "No wallet exists for this member reference.", "member_reference"
            )
        method = (
            self.config.payment_methods.get(payment_method_reference)
            if isinstance(payment_method_reference, str)
            else None
        )
        if method is None or method.member_reference != member_reference:
            return _error(
                "payment_method_not_in_wallet",
                "The saved method does not belong to this member's wallet.",
                "payment_method_reference",
            )
        now = self._now_instant()
        if _effective_method_status(method, now) != "active":
            return _error(
                "payment_method_unusable",
                "This saved method is frozen, lost, stolen, revoked or expired and cannot become the default.",
                "payment_method_reference",
            )
        candidate = MemberWalletState(**self.config.model_dump())
        for candidate_method in candidate.payment_methods.values():
            if candidate_method.member_reference == member_reference:
                candidate_method.is_default = (
                    candidate_method.payment_method_reference == payment_method_reference
                )
        candidate.wallets[member_reference].default_payment_method_reference = (
            payment_method_reference
        )
        self.config = MemberWalletState(**candidate.model_dump())
        return {
            "member_reference": member_reference,
            "default_payment_method_reference": payment_method_reference,
            "payment_methods": [
                {
                    "payment_method_reference": item.payment_method_reference,
                    "is_default": item.is_default,
                    "status": item.status,
                }
                for item in self._wallet_methods(member_reference)
            ],
        }

    @tool
    def revoke_payment_method(
        self,
        payment_method_reference: str,
        reason: Literal["lost", "stolen", "frozen", "expired", "revoked"],
        replaced_by_reference: Optional[str] = None,
    ) -> dict:
        """Block a saved method so no new authorization can use it; past payments stay readable.

        Args:
            payment_method_reference: Token of the saved method to block.
            reason: Blocking reason: lost, stolen, frozen, expired or revoked.
            replaced_by_reference: Optional token of the replacement saved method in the same wallet;
                it must be active and unexpired, and becomes the default when the blocked token was the default.

        Returns:
            The saved-method record with status, effective_status, revoked_at, revoked_reason and
            replaced_by_reference. Refusals use payment_method_unknown, parameter_invalid or replacement_invalid.
        """
        method = (
            self.config.payment_methods.get(payment_method_reference)
            if isinstance(payment_method_reference, str)
            else None
        )
        if method is None:
            return _error(
                "payment_method_unknown",
                "No saved method exists for this reference.",
                "payment_method_reference",
            )
        if not isinstance(reason, str) or reason not in (
            "lost",
            "stolen",
            "frozen",
            "expired",
            "revoked",
        ):
            return _error(
                "parameter_invalid",
                "reason must be lost, stolen, frozen, expired or revoked.",
                "reason",
            )
        if replaced_by_reference is not None and not isinstance(replaced_by_reference, str):
            return _error(
                "parameter_invalid", "replaced_by_reference must be a string.", "replaced_by_reference"
            )
        if (
            method.status != "active"
            and method.revoked_reason == reason
            and replaced_by_reference is None
        ):
            return self._method_payload(method, include_member=True)

        now = self._now_instant()
        replacement: Optional[PaymentMethod] = None
        if replaced_by_reference is not None:
            replacement = self.config.payment_methods.get(replaced_by_reference)
            if (
                replacement is None
                or replacement.payment_method_reference == method.payment_method_reference
                or replacement.member_reference != method.member_reference
                or _effective_method_status(replacement, now) != "active"
            ):
                return _error(
                    "replacement_invalid",
                    "replaced_by_reference must name a different active, unexpired saved method in the same wallet.",
                    "replaced_by_reference",
                )

        candidate = MemberWalletState(**self.config.model_dump())
        target = candidate.payment_methods[method.payment_method_reference]
        was_default = target.is_default
        target.status = reason
        target.revoked_at = self._now()
        target.revoked_reason = reason
        target.is_default = False
        target.replaced_by_reference = replaced_by_reference
        wallet = candidate.wallets[target.member_reference]
        if was_default and wallet.default_payment_method_reference == target.payment_method_reference:
            wallet.default_payment_method_reference = (
                replacement.payment_method_reference if replacement is not None else None
            )
            if replacement is not None:
                candidate.payment_methods[replacement.payment_method_reference].is_default = True
        self.config = MemberWalletState(**candidate.model_dump())
        return self._method_payload(
            self.config.payment_methods[method.payment_method_reference], include_member=True
        )

    @tool
    def get_conversion_rate(self, rate_reference: Optional[str] = None) -> dict:
        """Read the club's documented CAD to USD rate, current or by version reference.

        Args:
            rate_reference: Specific version to read, e.g. fxr_20260720_cad_usd; omit for the currently
                published version.

        Returns:
            The rate version with rate, effective_from, published_at, status, supersedes links, note and
            cited_payment_count. Refusals use rate_unknown or rate_unavailable; no inverse rate exists.
        """
        if rate_reference is not None and not isinstance(rate_reference, str):
            return _error(
                "parameter_invalid", "rate_reference must be a string.", "rate_reference"
            )
        if rate_reference is None:
            current = self._current_rate()
            if current is None:
                return _error(
                    "rate_unavailable",
                    "No published CAD to USD rate version is available.",
                    "rate_reference",
                )
            return self._rate_payload(current, self._cited_count(current.rate_reference))
        rate = self.config.conversion_rates.get(rate_reference)
        if rate is None:
            return _error(
                "rate_unknown",
                "No conversion rate version exists for this reference.",
                "rate_reference",
            )
        return self._rate_payload(rate, self._cited_count(rate.rate_reference))

    @tool
    def publish_conversion_rate(
        self, rate: float, effective_from: str, note: Optional[str] = None
    ) -> dict:
        """Publish a new documented CAD to USD rate version, superseding the current one.

        Args:
            rate: Decimal CAD-to-USD multiplier, e.g. 0.73; positive with at most 6 decimals.
            effective_from: Date the version applies from, YYYY-MM-DD; must not precede the currently
                published version's effective date.
            note: Short policy note stored with the version, e.g. the policy source of the update.

        Returns:
            The new published version with rate_reference, effective_from, published_at, status and
            supersedes_reference. Recorded payments keep the version they cite. Refusals use parameter_invalid.
        """
        if isinstance(rate, bool) or not isinstance(rate, (int, float)):
            return _error(
                "parameter_invalid", "rate must be a positive decimal number.", "rate"
            )
        try:
            rate_decimal = Decimal(str(rate))
        except Exception:
            return _error("parameter_invalid", "rate must be a decimal number.", "rate")
        if not rate_decimal.is_finite() or rate_decimal <= 0:
            return _error(
                "parameter_invalid", "rate must be a positive finite decimal number.", "rate"
            )
        exponent = rate_decimal.normalize().as_tuple().exponent
        if isinstance(exponent, int) and exponent < -6:
            return _error(
                "parameter_invalid", "rate may carry at most 6 decimal places.", "rate"
            )
        if not isinstance(effective_from, str):
            return _error(
                "parameter_invalid", "effective_from must be a YYYY-MM-DD date.", "effective_from"
            )
        try:
            new_date = _parse_date(effective_from)
        except ValueError:
            return _error(
                "parameter_invalid", "effective_from must be a calendar date written YYYY-MM-DD.", "effective_from"
            )
        if note is not None and not isinstance(note, str):
            return _error("parameter_invalid", "note must be a string.", "note")
        current = self._current_rate()
        if current is not None and new_date < date.fromisoformat(current.effective_from):
            return _error(
                "parameter_invalid",
                "effective_from must not precede the currently published version's effective date.",
                "effective_from",
            )
        if new_date > self._now_instant().date():
            return _error(
                "parameter_invalid",
                "effective_from must not be later than the current club date.",
                "effective_from",
            )
        seq = int(self.config.rate_seq) + 1
        reference = f"fxr_{new_date.strftime('%Y%m%d')}_v{seq}"
        while reference in self.config.conversion_rates:
            seq += 1
            reference = f"fxr_{new_date.strftime('%Y%m%d')}_v{seq}"
        candidate = MemberWalletState(**self.config.model_dump())
        if current is not None:
            prior = candidate.conversion_rates[current.rate_reference]
            prior.status = "superseded"
            prior.superseded_by_reference = reference
        candidate.conversion_rates[reference] = ConversionRate(
            rate_reference=reference,
            from_currency="cad",
            to_currency="usd",
            rate=float(rate_decimal),
            effective_from=new_date.isoformat(),
            published_at=self._now(),
            published_by="club_finance",
            status="published",
            supersedes_reference=current.rate_reference if current is not None else None,
            superseded_by_reference=None,
            note=note if note is not None else "",
        )
        candidate.rate_seq = seq
        self.config = MemberWalletState(**candidate.model_dump())
        return self._rate_payload(self.config.conversion_rates[reference], 0)

    @tool
    def withdraw_conversion_rate(self, rate_reference: str) -> dict:
        """Withdraw a rate version published in error, restoring the prior published version.

        Args:
            rate_reference: Version to withdraw, e.g. fxr_20260803_v2; it must not be cited by any payment.

        Returns:
            The withdrawn version with status withdrawn, cited_payment_count 0 and restored_rate_reference
            naming the version republished (or null). Refusals use rate_unknown or rate_in_use.
        """
        if not isinstance(rate_reference, str) or not rate_reference:
            return _error(
                "parameter_invalid", "rate_reference must be a non-empty string.", "rate_reference"
            )
        rate = self.config.conversion_rates.get(rate_reference)
        if rate is None:
            return _error(
                "rate_unknown",
                "No conversion rate version exists for this reference.",
                "rate_reference",
            )
        cited = self._cited_count(rate_reference)
        if cited:
            return _error(
                "rate_in_use",
                "Payments already cite this rate version, so it cannot be withdrawn.",
                "rate_reference",
            )
        if rate.status == "withdrawn":
            payload = self._rate_payload(rate, 0)
            payload["restored_rate_reference"] = None
            return payload

        candidate = MemberWalletState(**self.config.model_dump())
        target = candidate.conversion_rates[rate_reference]
        was_published = target.status == "published"
        successor = target.superseded_by_reference
        predecessor = target.supersedes_reference
        target.status = "withdrawn"
        target.superseded_by_reference = None
        restored: Optional[str] = None
        if successor is not None and successor in candidate.conversion_rates:
            later = candidate.conversion_rates[successor]
            if later.supersedes_reference == rate_reference:
                later.supersedes_reference = None
        if was_published and predecessor is not None and predecessor in candidate.conversion_rates:
            prior = candidate.conversion_rates[predecessor]
            if prior.status == "superseded":
                prior.status = "published"
                prior.superseded_by_reference = None
                restored = prior.rate_reference
        self.config = MemberWalletState(**candidate.model_dump())
        payload = self._rate_payload(self.config.conversion_rates[rate_reference], 0)
        payload["restored_rate_reference"] = restored
        return payload

    @tool
    def authorize_payment(
        self,
        member_reference: str,
        payment_method_reference: str,
        amount: int,
        currency: Literal["usd"],
        requesting_party: Literal["booking_desk", "admission_desk"],
        external_reference: str,
        capture_method: Literal["automatic", "manual"] = "automatic",
        trip_case_reference: Optional[str] = None,
        source_amount: Optional[int] = None,
        source_currency: Optional[Literal["cad"]] = None,
        description: Optional[str] = None,
        requester_reference_list: Optional[List[str]] = None,
    ) -> dict:
        """Authorize a USD charge against a saved method for the booking desk or box office.

        Args:
            member_reference: Wallet member whose saved method pays; from the TripDesk handoff.
            payment_method_reference: Saved-method token to charge; must be attached to this wallet.
            amount: Charge amount in USD minor units (cents); a positive integer.
            currency: Charge currency; must be usd.
            requesting_party: Requester: booking_desk for the itinerary, admission_desk for an admission order.
            external_reference: Requester's own reference (booking authorization or admission order reference).
            capture_method: automatic to charge immediately, manual to place a hold that must be captured.
            trip_case_reference: TripDesk trip-case reference stored for the coordinator summary readback.
            source_amount: Optional provider CAD amount in minor units; requires source_currency cad.
            source_currency: Currency of source_amount; only cad is accepted.
            description: Human-readable charge description, e.g. the itinerary or admission summary.
            requester_reference_list: Reservation or order references supplied by the requester for reconciliation.

        Returns:
            The payment record with payment_reference, status (succeeded, requires_capture, or
            requires_payment_method with last_payment_error), amounts in USD cents and the conversion basis.
        """
        if not isinstance(member_reference, str) or member_reference not in self.config.wallets:
            return _error(
                "member_unknown", "No wallet exists for this member reference.", "member_reference"
            )
        method = (
            self.config.payment_methods.get(payment_method_reference)
            if isinstance(payment_method_reference, str)
            else None
        )
        if method is None or method.member_reference != member_reference:
            return _error(
                "payment_method_not_in_wallet",
                "The saved method does not belong to this member's wallet.",
                "payment_method_reference",
            )
        if not isinstance(currency, str) or currency != "usd":
            return _error(
                "currency_unsupported", "Only usd charges are supported.", "currency"
            )
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            return _error(
                "parameter_invalid", "amount must be a positive integer number of USD cents.", "amount"
            )
        if not isinstance(external_reference, str) or not external_reference.strip():
            return _error(
                "parameter_invalid", "external_reference must be a non-empty string.", "external_reference"
            )
        if not isinstance(requesting_party, str) or requesting_party not in (
            "booking_desk",
            "admission_desk",
        ):
            return _error(
                "parameter_invalid",
                "requesting_party must be booking_desk or admission_desk.",
                "requesting_party",
            )
        if not isinstance(capture_method, str) or capture_method not in ("automatic", "manual"):
            return _error(
                "parameter_invalid", "capture_method must be automatic or manual.", "capture_method"
            )
        if trip_case_reference is not None and not isinstance(trip_case_reference, str):
            return _error(
                "parameter_invalid", "trip_case_reference must be a string.", "trip_case_reference"
            )
        if description is not None and not isinstance(description, str):
            return _error("parameter_invalid", "description must be a string.", "description")
        references: List[str] = []
        if requester_reference_list is not None:
            if not isinstance(requester_reference_list, list) or not all(
                isinstance(item, str) for item in requester_reference_list
            ):
                return _error(
                    "parameter_invalid",
                    "requester_reference_list must be an array of strings.",
                    "requester_reference_list",
                )
            references = list(requester_reference_list)
        if source_currency is not None and source_currency != "cad":
            return _error(
                "currency_unsupported",
                "source_currency must be cad when a source basis is supplied.",
                "source_currency",
            )
        rate: Optional[ConversionRate] = None
        if source_amount is not None:
            if isinstance(source_amount, bool) or not isinstance(source_amount, int) or source_amount <= 0:
                return _error(
                    "parameter_invalid",
                    "source_amount must be a positive integer number of CAD cents.",
                    "source_amount",
                )
            if source_currency != "cad":
                return _error(
                    "parameter_invalid",
                    "source_currency cad is required when source_amount is supplied.",
                    "source_currency",
                )
            rate = self._current_rate()
            if rate is None:
                return _error(
                    "rate_unavailable",
                    "No published CAD to USD rate version is available to record.",
                    "source_amount",
                )
        elif source_currency is not None:
            return _error(
                "parameter_invalid",
                "source_currency requires source_amount.",
                "source_currency",
            )

        now_instant = self._now_instant()
        now = self._now()
        effective = _effective_method_status(method, now_instant)
        decline: Optional[PaymentError] = None
        if effective == "active":
            status = "succeeded" if capture_method == "automatic" else "requires_capture"
            amount_captured = amount if capture_method == "automatic" else 0
            authorized_at: Optional[str] = now
            captured_at: Optional[str] = now if capture_method == "automatic" else None
        else:
            code, message = _DECLINE_CODES[effective]
            decline = PaymentError(
                type="card_error", code=code, decline_code=code, message=message
            )
            status = "requires_payment_method"
            amount_captured = 0
            authorized_at = None
            captured_at = None
        mismatch = False
        if rate is not None and source_amount is not None:
            converted = _round_half_up(Decimal(source_amount) * Decimal(str(rate.rate)))
            mismatch = converted != amount

        seq, reference = self._peek_payment_reference()
        candidate = MemberWalletState(**self.config.model_dump())
        candidate.payments[reference] = Payment(
            payment_reference=reference,
            requesting_party=requesting_party,
            external_reference=external_reference,
            trip_case_reference=trip_case_reference,
            member_reference=member_reference,
            payment_method_reference=method.payment_method_reference,
            amount=amount,
            currency="usd",
            source_amount=source_amount,
            source_currency="cad" if source_amount is not None else None,
            conversion_rate_reference=rate.rate_reference if rate is not None else None,
            conversion_rate=rate.rate if rate is not None else None,
            conversion_mismatch=mismatch,
            capture_method=capture_method,
            status=status,
            amount_captured=amount_captured,
            amount_refunded=0,
            amount_refund_pending=0,
            last_payment_error=decline,
            description=description if description is not None else "",
            requester_reference_list=references,
            created_at=now,
            authorized_at=authorized_at,
            captured_at=captured_at,
            canceled_at=None,
            cancellation_reason=None,
        )
        candidate.payment_seq = seq
        self.config = MemberWalletState(**candidate.model_dump())
        return self._payment_payload(self.config.payments[reference])

    @tool
    def capture_payment(
        self, payment_reference: str, amount_to_capture: Optional[int] = None
    ) -> dict:
        """Capture a manual authorization hold, fully or partially, releasing the remainder.

        Args:
            payment_reference: Payment to capture; it must still be a live hold at the current instant.
            amount_to_capture: USD cents to capture, at most the authorized amount; omit to capture all of it.

        Returns:
            The payment with status succeeded, amount, amount_captured, captured_at and authorized_at.
            Refusals use payment_unknown, parameter_invalid, payment_intent_unexpected_state or amount_too_large.
        """
        payment = (
            self.config.payments.get(payment_reference)
            if isinstance(payment_reference, str)
            else None
        )
        if payment is None:
            return _error(
                "payment_unknown", "No payment exists for this reference.", "payment_reference"
            )
        status, _, _ = _effective_payment_state(payment, self._now_instant())
        if status != "requires_capture":
            return _error(
                "payment_intent_unexpected_state",
                "This payment can no longer be captured; it is already captured, canceled or its 7-day hold expired.",
                "payment_reference",
            )
        target = payment.amount if amount_to_capture is None else amount_to_capture
        if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
            return _error(
                "parameter_invalid",
                "amount_to_capture must be a positive integer number of USD cents.",
                "amount_to_capture",
            )
        if target > payment.amount:
            return _error(
                "amount_too_large",
                "amount_to_capture exceeds the authorized amount on this payment.",
                "amount_to_capture",
            )
        candidate = MemberWalletState(**self.config.model_dump())
        stored = candidate.payments[payment.payment_reference]
        stored.status = "succeeded"
        stored.amount_captured = target
        stored.captured_at = self._now()
        self.config = MemberWalletState(**candidate.model_dump())
        return self._payment_payload(self.config.payments[payment.payment_reference])

    @tool
    def cancel_payment(
        self,
        payment_reference: str,
        cancellation_reason: Literal["requested_by_customer", "duplicate", "fraudulent"],
    ) -> dict:
        """Void an uncaptured authorization so a corrected authorization can be created.

        Args:
            payment_reference: Payment to void; it must be an uncaptured hold or a declined attempt.
            cancellation_reason: Why the authorization is voided: requested_by_customer, duplicate or fraudulent.

        Returns:
            The payment with status canceled, canceled_at and cancellation_reason, keeping its amounts and
            external reference readable. Refusals use payment_unknown, parameter_invalid or
            payment_intent_unexpected_state.
        """
        payment = (
            self.config.payments.get(payment_reference)
            if isinstance(payment_reference, str)
            else None
        )
        if payment is None:
            return _error(
                "payment_unknown", "No payment exists for this reference.", "payment_reference"
            )
        if not isinstance(cancellation_reason, str) or cancellation_reason not in (
            "requested_by_customer",
            "duplicate",
            "fraudulent",
        ):
            return _error(
                "parameter_invalid",
                "cancellation_reason must be requested_by_customer, duplicate or fraudulent.",
                "cancellation_reason",
            )
        status, _, _ = _effective_payment_state(payment, self._now_instant())
        if status not in ("requires_capture", "requires_payment_method"):
            return _error(
                "payment_intent_unexpected_state",
                "This payment is captured or already canceled; captured money must be refunded.",
                "payment_reference",
            )
        candidate = MemberWalletState(**self.config.model_dump())
        stored = candidate.payments[payment.payment_reference]
        stored.status = "canceled"
        stored.canceled_at = self._now()
        stored.cancellation_reason = cancellation_reason
        self.config = MemberWalletState(**candidate.model_dump())
        return self._payment_payload(self.config.payments[payment.payment_reference])

    @tool
    def update_payment(
        self,
        payment_reference: str,
        description: Optional[str] = None,
        external_reference: Optional[str] = None,
        requester_reference_list: Optional[List[str]] = None,
        trip_case_reference: Optional[str] = None,
        amount: Optional[int] = None,
    ) -> dict:
        """Correct a payment's reconciliation fields and, before capture, its amount.

        Args:
            payment_reference: Payment to correct; it must not be canceled.
            description: Replacement human-readable description.
            external_reference: Corrected requester reference (booking authorization or admission order reference).
            requester_reference_list: Replacement list of reservation or order references for reconciliation.
            trip_case_reference: Trip-case reference to attach when it was previously null.
            amount: Corrected USD cents amount, allowed only before capture; must be a positive integer.

        Returns:
            The full payment record after the correction, including the recomputed conversion_mismatch.
            Refusals use payment_unknown, parameter_invalid or payment_intent_unexpected_state.
        """
        payment = (
            self.config.payments.get(payment_reference)
            if isinstance(payment_reference, str)
            else None
        )
        if payment is None:
            return _error(
                "payment_unknown", "No payment exists for this reference.", "payment_reference"
            )
        status, _, _ = _effective_payment_state(payment, self._now_instant())
        if status == "canceled":
            return _error(
                "payment_intent_unexpected_state",
                "A canceled payment is terminal; authorize a new payment instead.",
                "payment_reference",
            )
        if description is not None and not isinstance(description, str):
            return _error("parameter_invalid", "description must be a string.", "description")
        if external_reference is not None:
            if not isinstance(external_reference, str) or not external_reference.strip():
                return _error(
                    "parameter_invalid",
                    "external_reference must be a non-empty string.",
                    "external_reference",
                )
        references: Optional[List[str]] = None
        if requester_reference_list is not None:
            if not isinstance(requester_reference_list, list) or not all(
                isinstance(item, str) for item in requester_reference_list
            ):
                return _error(
                    "parameter_invalid",
                    "requester_reference_list must be an array of strings.",
                    "requester_reference_list",
                )
            references = list(requester_reference_list)
        if trip_case_reference is not None and not isinstance(trip_case_reference, str):
            return _error(
                "parameter_invalid", "trip_case_reference must be a string.", "trip_case_reference"
            )
        if amount is not None:
            if status not in ("requires_capture", "requires_payment_method"):
                return _error(
                    "payment_intent_unexpected_state",
                    "The captured amount cannot be changed; refund the difference or authorize a new payment.",
                    "amount",
                )
            if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
                return _error(
                    "parameter_invalid", "amount must be a positive integer number of USD cents.", "amount"
                )
        candidate = MemberWalletState(**self.config.model_dump())
        stored = candidate.payments[payment.payment_reference]
        if description is not None:
            stored.description = description
        if external_reference is not None:
            stored.external_reference = external_reference
        if references is not None:
            stored.requester_reference_list = references
        if trip_case_reference is not None and stored.trip_case_reference is None:
            stored.trip_case_reference = trip_case_reference
        if amount is not None:
            stored.amount = amount
            if stored.source_amount is not None and stored.conversion_rate is not None:
                converted = _round_half_up(
                    Decimal(stored.source_amount) * Decimal(str(stored.conversion_rate))
                )
                stored.conversion_mismatch = converted != amount
        self.config = MemberWalletState(**candidate.model_dump())
        return self._payment_payload(self.config.payments[payment.payment_reference])

    @tool
    def create_refund(
        self,
        payment_reference: str,
        reason: Literal["duplicate", "fraudulent", "requested_by_customer"],
        amount: Optional[int] = None,
        reason_detail: Optional[str] = None,
        requester_request_reference: Optional[str] = None,
        currency: Literal["usd"] = "usd",
    ) -> dict:
        """Refund all or part of a captured charge back to the saved method that paid.

        Args:
            payment_reference: Captured payment to refund; it must be in status succeeded.
            reason: Closed refund reason: duplicate, fraudulent or requested_by_customer.
            amount: USD cents to refund; omit to refund the full remaining refundable amount.
            reason_detail: Club basis for the refund, e.g. the fare-rule cancellation or overcharge correction.
            requester_request_reference: The requester's own refund request reference for reconciliation.
            currency: Refund currency; only usd is accepted.

        Returns:
            The refund record with refund_reference, amount, reason and status (succeeded, pending or failed
            with failure_reason). Refusals use payment_unknown, payment_intent_unexpected_state,
            amount_too_large or currency_unsupported.
        """
        payment = (
            self.config.payments.get(payment_reference)
            if isinstance(payment_reference, str)
            else None
        )
        if payment is None:
            return _error(
                "payment_unknown", "No payment exists for this reference.", "payment_reference"
            )
        if not isinstance(currency, str) or currency != "usd":
            return _error(
                "currency_unsupported", "Only usd refunds are supported.", "currency"
            )
        if not isinstance(reason, str) or reason not in (
            "duplicate",
            "fraudulent",
            "requested_by_customer",
        ):
            return _error(
                "parameter_invalid",
                "reason must be duplicate, fraudulent or requested_by_customer.",
                "reason",
            )
        status, _, _ = _effective_payment_state(payment, self._now_instant())
        if status != "succeeded":
            return _error(
                "payment_intent_unexpected_state",
                "Only a captured payment can be refunded; this payment is a hold or canceled.",
                "payment_reference",
            )
        refundable = payment.amount_captured - payment.amount_refunded - payment.amount_refund_pending
        target = refundable if amount is None else amount
        if isinstance(target, bool) or not isinstance(target, int) or target <= 0:
            return _error(
                "parameter_invalid", "amount must be a positive integer number of USD cents.", "amount"
            )
        if target > refundable:
            return _error(
                "amount_too_large",
                "Refund amount exceeds the refundable amount on this payment.",
                "amount",
            )
        if reason_detail is not None and not isinstance(reason_detail, str):
            return _error(
                "parameter_invalid", "reason_detail must be a string.", "reason_detail"
            )
        if requester_request_reference is not None and not isinstance(
            requester_request_reference, str
        ):
            return _error(
                "parameter_invalid",
                "requester_request_reference must be a string.",
                "requester_request_reference",
            )
        method = self.config.payment_methods.get(payment.payment_method_reference)
        effective = (
            _effective_method_status(method, self._now_instant()) if method is not None else "revoked"
        )
        if effective == "active":
            refund_status = "succeeded"
            failure: Optional[str] = None
            settled_at: Optional[str] = self._now()
        elif effective == "frozen":
            refund_status = "pending"
            failure = None
            settled_at = None
        elif effective == "expired":
            refund_status = "failed"
            failure = "card_expired"
            settled_at = self._now()
        else:
            refund_status = "failed"
            failure = "card_revoked"
            settled_at = self._now()

        seq, reference = self._peek_refund_reference()
        candidate = MemberWalletState(**self.config.model_dump())
        candidate.refunds[reference] = Refund(
            refund_reference=reference,
            payment_reference=payment.payment_reference,
            amount=target,
            currency="usd",
            reason=reason,
            reason_detail=reason_detail if reason_detail is not None else "",
            requester_request_reference=(
                requester_request_reference if requester_request_reference is not None else ""
            ),
            status=refund_status,
            failure_reason=failure,
            created_at=self._now(),
            settled_at=settled_at,
        )
        stored = candidate.payments[payment.payment_reference]
        if refund_status == "succeeded":
            stored.amount_refunded += target
        elif refund_status == "pending":
            stored.amount_refund_pending += target
        candidate.refund_seq = seq
        self.config = MemberWalletState(**candidate.model_dump())
        return self._refund_payload(self.config.refunds[reference])

    @tool
    def cancel_refund(self, refund_reference: str) -> dict:
        """Cancel a still-pending refund so its reserved amount becomes refundable again.

        Args:
            refund_reference: Pending refund to cancel; succeeded, failed and canceled refunds are final.

        Returns:
            The refund with status canceled and settled_at, and its amount released back to the payment's
            refundable capacity. Refusals use refund_unknown or refund_not_cancelable.
        """
        refund = (
            self.config.refunds.get(refund_reference)
            if isinstance(refund_reference, str)
            else None
        )
        if refund is None:
            return _error(
                "refund_unknown", "No refund exists for this reference.", "refund_reference"
            )
        if refund.status != "pending":
            return _error(
                "refund_not_cancelable",
                "Only a pending refund can be canceled; this refund is already settled.",
                "refund_reference",
            )
        candidate = MemberWalletState(**self.config.model_dump())
        stored = candidate.refunds[refund.refund_reference]
        stored.status = "canceled"
        stored.settled_at = self._now()
        payment = candidate.payments.get(stored.payment_reference)
        if payment is not None:
            payment.amount_refund_pending = max(0, payment.amount_refund_pending - stored.amount)
        self.config = MemberWalletState(**candidate.model_dump())
        return self._refund_payload(self.config.refunds[refund.refund_reference])

    @tool
    def get_payment(self, payment_reference: str) -> dict:
        """Read one payment with the method used, USD amounts, conversion basis and nested refunds.

        Args:
            payment_reference: Payment to read, e.g. pi_00000001.

        Returns:
            The full payment record plus a payment_method sub-object (brand, last4, expiry, funding, country,
            status, effective_status) and a refunds array ordered by created_at. Unknown references are refused
            with code payment_unknown.
        """
        payment = (
            self.config.payments.get(payment_reference)
            if isinstance(payment_reference, str)
            else None
        )
        if payment is None:
            return _error(
                "payment_unknown", "No payment exists for this reference.", "payment_reference"
            )
        return self._payment_payload(payment, with_method=True, with_refunds=True)

    @tool
    def list_payments(
        self,
        member_reference: Optional[str] = None,
        external_reference: Optional[str] = None,
        trip_case_reference: Optional[str] = None,
        requesting_party: Optional[Literal["booking_desk", "admission_desk"]] = None,
        status: Optional[
            Literal[
                "requires_payment_method", "requires_capture", "processing", "succeeded", "canceled"
            ]
        ] = None,
        created_from: Optional[str] = None,
        created_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List payments by member, requester reference, trip case, requester, status or creation window.

        Args:
            member_reference: Filter by wallet member reference.
            external_reference: Filter by the requester's own reference (booking authorization or admission order).
            trip_case_reference: Filter by TripDesk trip-case reference.
            requesting_party: Filter by requester: booking_desk or admission_desk.
            status: Filter by payment status.
            created_from: Inclusive lower bound on created_at, ISO 8601 date-time.
            created_to: Inclusive upper bound on created_at, ISO 8601 date-time.
            limit: Page size, 1-100; default 20.
            offset: Rows to skip; default 0.

        Returns:
            object 'list' with data rows (payment_reference, requester reference, trip case, token, amount,
            status, captured and refunded cents, created_at), has_more and total_count. At least one filter is
            required, otherwise filter_required is refused.
        """
        filters = [
            member_reference,
            external_reference,
            trip_case_reference,
            requesting_party,
            status,
            created_from,
            created_to,
        ]
        if all(value is None for value in filters):
            return _error(
                "filter_required", "Provide at least one filter to list payments.", "member_reference"
            )
        for value in filters:
            if value is not None and not isinstance(value, str):
                return _error(
                    "parameter_invalid", "Every filter must be a string value.", "member_reference"
                )
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return _error("parameter_invalid", "limit must be an integer from 1 through 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _error("parameter_invalid", "offset must be a non-negative integer.", "offset")
        lower: Optional[datetime] = None
        upper: Optional[datetime] = None
        try:
            if created_from is not None:
                lower = _parse_instant(created_from)
            if created_to is not None:
                upper = _parse_instant(created_to)
        except ValueError:
            return _error(
                "parameter_invalid",
                "created_from and created_to must be ISO 8601 date-time strings.",
                "created_from",
            )
        now = self._now_instant()
        matched = []
        for payment in self.config.payments.values():
            effective_status, _, _ = _effective_payment_state(payment, now)
            if member_reference is not None and payment.member_reference != member_reference:
                continue
            if external_reference is not None and payment.external_reference != external_reference:
                continue
            if trip_case_reference is not None and payment.trip_case_reference != trip_case_reference:
                continue
            if requesting_party is not None and payment.requesting_party != requesting_party:
                continue
            if status is not None and effective_status != status:
                continue
            created = _parse_instant(payment.created_at)
            if lower is not None and created < lower:
                continue
            if upper is not None and created > upper:
                continue
            matched.append(payment)
        matched.sort(key=lambda p: p.payment_reference)
        matched.sort(key=lambda p: _parse_instant(p.created_at), reverse=True)
        total = len(matched)
        window = matched[offset : offset + limit]
        return {
            "object": "list",
            "data": [
                {
                    "payment_reference": payment.payment_reference,
                    "requesting_party": payment.requesting_party,
                    "external_reference": payment.external_reference,
                    "trip_case_reference": payment.trip_case_reference,
                    "member_reference": payment.member_reference,
                    "payment_method_reference": payment.payment_method_reference,
                    "amount": payment.amount,
                    "currency": payment.currency,
                    "status": _effective_payment_state(payment, now)[0],
                    "amount_captured": payment.amount_captured,
                    "amount_refunded": payment.amount_refunded,
                    "amount_refund_pending": payment.amount_refund_pending,
                    "created_at": payment.created_at,
                }
                for payment in window
            ],
            "has_more": offset + len(window) < total,
            "total_count": total,
        }

    @tool
    def list_refunds(
        self,
        payment_reference: Optional[str] = None,
        requester_request_reference: Optional[str] = None,
        status: Optional[Literal["pending", "succeeded", "failed", "canceled"]] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List refunds by payment, requester request reference or status for reconciliation.

        Args:
            payment_reference: Filter to refunds of one payment; an unknown reference yields an empty page.
            requester_request_reference: Filter by the requester's own refund request reference.
            status: Filter by refund status: pending, succeeded, failed or canceled.
            limit: Page size, 1-100; default 20.
            offset: Rows to skip; default 0.

        Returns:
            object 'list' with data rows carrying refund_reference, payment_reference, amount, reason,
            status, failure_reason and timestamps, plus has_more and total_count. Requires one filter, otherwise
            filter_required is refused.
        """
        if payment_reference is None and requester_request_reference is None and status is None:
            return _error(
                "filter_required",
                "Provide a payment reference, requester request reference or status.",
                "payment_reference",
            )
        for value in (payment_reference, requester_request_reference, status):
            if value is not None and not isinstance(value, str):
                return _error("parameter_invalid", "Filters must be string values.", "payment_reference")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            return _error("parameter_invalid", "limit must be an integer from 1 through 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _error("parameter_invalid", "offset must be a non-negative integer.", "offset")
        matched = []
        for refund in self.config.refunds.values():
            if payment_reference is not None and refund.payment_reference != payment_reference:
                continue
            if (
                requester_request_reference is not None
                and refund.requester_request_reference != requester_request_reference
            ):
                continue
            if status is not None and refund.status != status:
                continue
            matched.append(refund)
        matched.sort(key=lambda r: r.refund_reference)
        matched.sort(key=lambda r: _parse_instant(r.created_at), reverse=True)
        total = len(matched)
        window = matched[offset : offset + limit]
        return {
            "object": "list",
            "data": [self._refund_payload(refund) for refund in window],
            "has_more": offset + len(window) < total,
            "total_count": total,
        }

    @tool
    def get_trip_payment_summary(self, trip_case_reference: str) -> dict:
        """Summarize every payment for one trip case for the coordinator's readback.

        Args:
            trip_case_reference: TripDesk trip-case reference to summarize, e.g. TC-2026-09-014.

        Returns:
            trip_case_reference, member_reference, currency and totals (total_authorized, total_captured,
            total_refunded, total_refund_pending, net_captured) plus a payments array with each payment's
            requester, saved method, USD amounts, status, decline_reason and refunds.
        """
        if not isinstance(trip_case_reference, str) or not trip_case_reference.strip():
            return _error(
                "parameter_invalid", "A trip case reference is required.", "trip_case_reference"
            )
        now = self._now_instant()
        matched = [
            payment
            for payment in self.config.payments.values()
            if payment.trip_case_reference == trip_case_reference
        ]
        matched.sort(key=lambda p: (_parse_instant(p.created_at), p.payment_reference))
        total_authorized = 0
        total_captured = 0
        total_refunded = 0
        total_pending = 0
        member_reference: Optional[str] = None
        rows = []
        for payment in matched:
            status = _effective_payment_state(payment, now)[0]
            if status in ("succeeded", "requires_capture"):
                total_authorized += payment.amount
            total_captured += payment.amount_captured
            total_refunded += payment.amount_refunded
            total_pending += payment.amount_refund_pending
            if member_reference is None:
                member_reference = payment.member_reference
            method = self.config.payment_methods.get(payment.payment_method_reference)
            rows.append(
                {
                    "payment_reference": payment.payment_reference,
                    "requesting_party": payment.requesting_party,
                    "external_reference": payment.external_reference,
                    "status": status,
                    "amount": payment.amount,
                    "amount_captured": payment.amount_captured,
                    "amount_refunded": payment.amount_refunded,
                    "amount_refund_pending": payment.amount_refund_pending,
                    "payment_method_reference": payment.payment_method_reference,
                    "payment_method": (
                        {"brand": method.brand, "last4": method.last4}
                        if method is not None
                        else None
                    ),
                    "decline_reason": (
                        payment.last_payment_error.decline_code
                        if payment.last_payment_error is not None
                        else None
                    ),
                    "refunds": [
                        {
                            "refund_reference": refund.refund_reference,
                            "amount": refund.amount,
                            "status": refund.status,
                        }
                        for refund in self._refunds_for(payment.payment_reference)
                    ],
                }
            )
        return {
            "trip_case_reference": trip_case_reference,
            "member_reference": member_reference,
            "currency": "usd",
            "totals": {
                "total_authorized": total_authorized,
                "total_captured": total_captured,
                "total_refunded": total_refunded,
                "total_refund_pending": total_pending,
                "net_captured": total_captured - total_refunded,
            },
            "payments": rows,
        }


DATABASE_SCHEMA = [
    PaymentError,
    Wallet,
    PaymentMethod,
    ConversionRate,
    Payment,
    Refund,
    MemberWalletState,
]

TOOL_CLASS = MemberWallet
