"""HouseAccounts - settlement desk for The Wickham Theater box office.

Posts captured ticket payments against opaque TicketWindow order references,
records and posts refunds for moved or cancelled performances, and issues each
refund its own confirmation reference with USD amount, status and an
append-only correction and void history.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tz database availability
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# closed value sets
# ---------------------------------------------------------------------------
TENDER_TYPES: List[str] = ["card", "cash", "check"]
PAYMENT_STATUSES: List[str] = ["authorized", "captured", "voided"]
REFUND_REASONS: List[str] = ["duplicate", "fraudulent", "requested_by_customer"]
REFUND_BASES: List[str] = ["performance_moved", "performance_cancelled", "other"]
REFUND_STATUSES: List[str] = ["pending", "succeeded", "canceled"]
SETTLEMENT_STATES: List[str] = ["none", "open", "partially_refunded", "fully_refunded"]
REFUND_WINDOW_DAYS: int = 180
REFUND_WINDOW_CAVEAT: str = (
    "configurable desk parameter, commonly 180 days from the charge; "
    "not a per-method rule"
)
FAILURE_REASONS_NEVER_EMITTED: List[str] = [
    "expired_or_canceled_card",
    "lost_or_stolen_card",
    "declined",
]
PAYMENT_REFERENCE_FORMAT = "PMT-YYYY-NNNNNN"
REFUND_REFERENCE_FORMAT = "RFC-YYYY-NNNNNN"
EVENT_REFERENCE_FORMAT = "EVT-YYYY-NNNNNN"


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class OrderPayment(BaseModel):
    """A settlement entry recorded against a TicketWindow order reference."""

    payment_reference: str = Field(
        description="HouseAccounts identifier in PMT-YYYY-NNNNNN form."
    )
    order_reference: str = Field(
        description="Opaque TicketWindow order reference, stored verbatim."
    )
    amount_cents: int = Field(
        gt=0, description="USD minor units received, greater than zero."
    )
    currency: Literal["USD"] = Field(default="USD", description="Fixed USD.")
    tender: Literal["card", "cash", "check"] = Field(
        description="How the money arrived."
    )
    processor_reference: Optional[str] = Field(
        default=None, description="Acquirer or card reference, stored verbatim."
    )
    compensates_reference: Optional[str] = Field(
        default=None, description="Refund reference this payment offsets."
    )
    status: Literal["authorized", "captured", "voided"] = Field(
        default="authorized", description="authorized, captured or voided."
    )
    authorized_at: str = Field(description="ISO 8601 timestamp of recording.")
    captured_at: Optional[str] = Field(default=None)
    voided_at: Optional[str] = Field(default=None)


class Refund(BaseModel):
    """A refund request and confirmation issued against an order reference."""

    refund_reference: str = Field(
        description="HouseAccounts confirmation reference in RFC-YYYY-NNNNNN form."
    )
    order_reference: str = Field(
        description="Opaque TicketWindow order reference, stored verbatim."
    )
    payment_reference: str = Field(
        description="The captured payment being reversed."
    )
    amount_cents: int = Field(gt=0, description="USD minor units to return.")
    currency: Literal["USD"] = Field(default="USD", description="Fixed USD.")
    reason: Literal["duplicate", "fraudulent", "requested_by_customer"] = Field(
        description="Refund reason code."
    )
    basis: Literal["performance_moved", "performance_cancelled", "other"] = Field(
        description="Box-office disposition behind the request."
    )
    performance_reference: Optional[str] = Field(
        default=None, description="StageCalendar performance reference, stored verbatim."
    )
    compensates_reference: Optional[str] = Field(
        default=None, description="Earlier refund reference this refund offsets."
    )
    status: Literal["pending", "succeeded", "canceled"] = Field(
        default="pending", description="pending, succeeded or canceled."
    )
    requested_at: str = Field(description="ISO 8601 timestamp of the request.")
    posted_at: Optional[str] = Field(default=None)
    confirmed_at: Optional[str] = Field(default=None)
    canceled_at: Optional[str] = Field(default=None)


class SettlementEvent(BaseModel):
    """Append-only audit row for one payment or refund state change."""

    event_reference: str = Field(
        description="HouseAccounts identifier in EVT-YYYY-NNNNNN form."
    )
    occurred_at: str = Field(description="ISO 8601 timestamp of the action.")
    entity: Literal["payment", "refund"] = Field(description="payment or refund.")
    entity_reference: str = Field(description="Payment or refund reference.")
    order_reference: str = Field(description="Order reference the record belongs to.")
    event_type: Literal["recorded", "captured", "corrected", "voided", "posted"] = Field(
        description="Kind of change."
    )
    from_status: Optional[str] = Field(default=None)
    to_status: str = Field(description="Status after the change.")
    amount_cents_before: Optional[int] = Field(default=None)
    amount_cents_after: int = Field(description="Resulting amount in USD cents.")


class HouseAccountsState(BaseModel):
    """Complete settlement desk state."""

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Desk clock, ISO 8601; the only source of 'now'.",
    )
    time_zone: str = Field(
        default="America/New_York", description="Local time zone for date filters."
    )
    payments: Dict[str, OrderPayment] = Field(default_factory=dict)
    refunds: Dict[str, Refund] = Field(default_factory=dict)
    events: Dict[str, SettlementEvent] = Field(default_factory=dict)
    payment_seq: int = Field(default=0, ge=0)
    refund_seq: int = Field(default=0, ge=0)
    event_seq: int = Field(default=0, ge=0)


DATABASE_SCHEMA = [OrderPayment, Refund, SettlementEvent, HouseAccountsState]


AUTHORING_POLICY = {
    "seed": ["/payments", "/refunds", "/events"],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/payment_seq",
        "/refund_seq",
        "/event_seq",
    ],
    "collections": {
        "/payments": {
            "key": "payment_reference",
            "counter": "/payment_seq",
            "counter_prefix": "PMT-2026-",
        },
        "/refunds": {
            "key": "refund_reference",
            "counter": "/refund_seq",
            "counter_prefix": "RFC-2026-",
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break settlement invariants."""
    try:
        after_state = HouseAccountsState(**after)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"state does not validate: {exc}") from exc
    try:
        before_state = HouseAccountsState(**before) if before else HouseAccountsState()
    except Exception:  # noqa: BLE001
        before_state = HouseAccountsState()

    for ref, payment in before_state.payments.items():
        current = after_state.payments.get(ref)
        if current is None:
            raise ValueError(
                f"payment {ref} is append-only and cannot be removed; "
                "keep it and record a compensating payment instead"
            )
        if payment.status in ("captured", "voided"):
            if current.model_dump() != payment.model_dump():
                raise ValueError(
                    f"payment {ref} is {payment.status} and immutable; "
                    "record a compensating payment instead of editing it"
                )
    for ref, refund in before_state.refunds.items():
        current = after_state.refunds.get(ref)
        if current is None:
            raise ValueError(
                f"refund {ref} is append-only and cannot be removed; "
                "keep it and record a compensating refund instead"
            )
        if refund.status in ("succeeded", "canceled"):
            if current.model_dump() != refund.model_dump():
                raise ValueError(
                    f"refund {ref} is {refund.status} and immutable; "
                    "record a compensating record instead of editing it"
                )
    for ref, event in before_state.events.items():
        current = after_state.events.get(ref)
        if current is None or current.model_dump() != event.model_dump():
            raise ValueError(f"settlement event {ref} is append-only and cannot change")

    gross: Dict[str, int] = {}
    for payment in after_state.payments.values():
        if payment.status == "captured":
            gross[payment.order_reference] = (
                gross.get(payment.order_reference, 0) + payment.amount_cents
            )

    order_used: Dict[str, int] = {}
    payment_used: Dict[str, int] = {}
    for refund in after_state.refunds.values():
        payment = after_state.payments.get(refund.payment_reference)
        if payment is None:
            raise ValueError(
                f"refund {refund.refund_reference} names unknown payment "
                f"{refund.payment_reference}; supply a payment reference that exists"
            )
        if payment.order_reference != refund.order_reference:
            raise ValueError(
                f"refund {refund.refund_reference} is against order "
                f"{refund.order_reference} but payment {payment.payment_reference} "
                f"belongs to order {payment.order_reference}"
            )
        if refund.status in ("pending", "succeeded"):
            if payment.status != "captured":
                raise ValueError(
                    f"refund {refund.refund_reference} reverses payment "
                    f"{payment.payment_reference} which is {payment.status}; "
                    "only captured payments can be refunded"
                )
            order_used[refund.order_reference] = (
                order_used.get(refund.order_reference, 0) + refund.amount_cents
            )
            payment_used[refund.payment_reference] = (
                payment_used.get(refund.payment_reference, 0) + refund.amount_cents
            )

    for order, used in order_used.items():
        available = gross.get(order, 0)
        if used > available:
            raise ValueError(
                f"order {order} has {available} cents captured but {used} cents in "
                "pending or succeeded refunds; lower the refund amounts"
            )
    for ref, used in payment_used.items():
        payment = after_state.payments[ref]
        if used > payment.amount_cents:
            raise ValueError(
                f"payment {ref} is {payment.amount_cents} cents but {used} cents in "
                "pending or succeeded refunds name it; lower the refund amounts"
            )


class HouseAccounts:
    """Finance clerk's settlement desk for The Wickham Theater box office."""

    def __init__(self, config: dict):
        self.config = HouseAccountsState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        error: Dict[str, str] = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    @staticmethod
    def _is_int(value) -> bool:
        return isinstance(value, int) and not isinstance(value, bool)

    @staticmethod
    def _is_text(value) -> bool:
        return isinstance(value, str)

    def _now(self) -> str:
        return self.config.current_time

    def _year(self) -> int:
        try:
            return datetime.fromisoformat(self.config.current_time).year
        except (TypeError, ValueError):
            return 2026

    def _zone(self):
        if ZoneInfo is not None:
            try:
                return ZoneInfo(self.config.time_zone)
            except Exception:  # pragma: no cover - missing tz data
                pass
        return timezone(timedelta(hours=-4))

    def _local_date(self, stamp: str) -> Optional[date]:
        if not isinstance(stamp, str):
            return None
        try:
            parsed = datetime.fromisoformat(stamp)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(self._zone()).date()

    @staticmethod
    def _parse_day(value: str) -> Optional[date]:
        if not isinstance(value, str):
            return None
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            return None
        if parsed.isoformat() != value:
            return None
        return parsed

    @staticmethod
    def _stamp_key(stamp: str, reference: str):
        try:
            parsed = datetime.fromisoformat(stamp)
        except (TypeError, ValueError):
            parsed = datetime.min.replace(tzinfo=timezone.utc)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (parsed, reference)

    def _next_reference(self, prefix: str, seq_field: str, taken) -> str:
        year = self._year()
        seq = getattr(self.config, seq_field)
        while True:
            seq += 1
            reference = f"{prefix}-{year}-{seq:06d}"
            if reference not in taken:
                break
        setattr(self.config, seq_field, seq)
        return reference

    def _append_event(
        self,
        entity: str,
        entity_reference: str,
        order_reference: str,
        event_type: str,
        from_status: Optional[str],
        to_status: str,
        amount_before: Optional[int],
        amount_after: int,
    ) -> SettlementEvent:
        reference = self._next_reference("EVT", "event_seq", self.config.events)
        event = SettlementEvent(
            event_reference=reference,
            occurred_at=self._now(),
            entity=entity,
            entity_reference=entity_reference,
            order_reference=order_reference,
            event_type=event_type,
            from_status=from_status,
            to_status=to_status,
            amount_cents_before=amount_before,
            amount_cents_after=amount_after,
        )
        self.config.events[reference] = event
        return event

    @staticmethod
    def _payment_out(payment: OrderPayment) -> dict:
        return {
            "payment_reference": payment.payment_reference,
            "order_reference": payment.order_reference,
            "amount_cents": payment.amount_cents,
            "currency": payment.currency,
            "tender": payment.tender,
            "processor_reference": payment.processor_reference,
            "compensates_reference": payment.compensates_reference,
            "status": payment.status,
            "authorized_at": payment.authorized_at,
            "captured_at": payment.captured_at,
            "voided_at": payment.voided_at,
        }

    @staticmethod
    def _refund_out(refund: Refund) -> dict:
        return {
            "refund_reference": refund.refund_reference,
            "order_reference": refund.order_reference,
            "payment_reference": refund.payment_reference,
            "amount_cents": refund.amount_cents,
            "currency": refund.currency,
            "reason": refund.reason,
            "basis": refund.basis,
            "performance_reference": refund.performance_reference,
            "compensates_reference": refund.compensates_reference,
            "status": refund.status,
            "requested_at": refund.requested_at,
            "posted_at": refund.posted_at,
            "confirmed_at": refund.confirmed_at,
            "canceled_at": refund.canceled_at,
        }

    @staticmethod
    def _event_out(event: SettlementEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "occurred_at": event.occurred_at,
            "entity": event.entity,
            "entity_reference": event.entity_reference,
            "order_reference": event.order_reference,
            "event_type": event.event_type,
            "from_status": event.from_status,
            "to_status": event.to_status,
            "amount_cents_before": event.amount_cents_before,
            "amount_cents_after": event.amount_cents_after,
        }

    def _order_payments(self, order_reference: str) -> List[OrderPayment]:
        rows = [
            payment
            for payment in self.config.payments.values()
            if payment.order_reference == order_reference
        ]
        rows.sort(key=lambda p: self._stamp_key(p.authorized_at, p.payment_reference))
        return rows

    def _order_refunds(self, order_reference: str) -> List[Refund]:
        rows = [
            refund
            for refund in self.config.refunds.values()
            if refund.order_reference == order_reference
        ]
        rows.sort(key=lambda r: self._stamp_key(r.requested_at, r.refund_reference))
        return rows

    def _payment_reserved(self, payment_reference: str, exclude: Optional[str] = None) -> int:
        total = 0
        for refund in self.config.refunds.values():
            if refund.payment_reference != payment_reference:
                continue
            if refund.refund_reference == exclude:
                continue
            if refund.status in ("pending", "succeeded"):
                total += refund.amount_cents
        return total

    def _payment_refundable(self, payment_reference: str, exclude: Optional[str] = None) -> int:
        payment = self.config.payments[payment_reference]
        return payment.amount_cents - self._payment_reserved(payment_reference, exclude)

    def _order_totals(self, order_reference: str, exclude: Optional[str] = None) -> dict:
        gross = 0
        for payment in self.config.payments.values():
            if payment.order_reference == order_reference and payment.status == "captured":
                gross += payment.amount_cents
        refunded = 0
        pending = 0
        for refund in self.config.refunds.values():
            if refund.order_reference != order_reference:
                continue
            if refund.refund_reference == exclude:
                continue
            if refund.status == "succeeded":
                refunded += refund.amount_cents
            elif refund.status == "pending":
                pending += refund.amount_cents
        return {
            "gross_captured_cents": gross,
            "refunded_cents": refunded,
            "pending_refund_cents": pending,
            "net_settled_cents": gross - refunded,
            "remaining_refundable_cents": gross - refunded - pending,
        }

    def _refund_window_expiry(self, captured_at: Optional[str]) -> Optional[str]:
        if not captured_at:
            return None
        try:
            parsed = datetime.fromisoformat(captured_at)
        except (TypeError, ValueError):
            return None
        return (parsed + timedelta(days=REFUND_WINDOW_DAYS)).isoformat()

    # === tools appended below ===

    @tool
    def get_reference_data(self) -> dict:
        """Returns the closed value sets and identifier formats the settlement desk accepts.

        Args:
            None.

        Returns:
            Currency, minor-unit exponent, tender types, payment and refund statuses, refund reasons and bases, settlement states, the refund window and reference formats.
        """
        return {
            "currency": "USD",
            "minor_unit_exponent": 2,
            "tender_types": list(TENDER_TYPES),
            "payment_statuses": list(PAYMENT_STATUSES),
            "refund_reasons": list(REFUND_REASONS),
            "refund_bases": list(REFUND_BASES),
            "refund_statuses": list(REFUND_STATUSES),
            "settlement_states": list(SETTLEMENT_STATES),
            "refund_window_days": REFUND_WINDOW_DAYS,
            "refund_window_source_caveat": REFUND_WINDOW_CAVEAT,
            "failure_reasons_never_emitted": list(FAILURE_REASONS_NEVER_EMITTED),
            "payment_reference_format": PAYMENT_REFERENCE_FORMAT,
            "refund_reference_format": REFUND_REFERENCE_FORMAT,
            "event_reference_format": EVENT_REFERENCE_FORMAT,
            "time_zone": self.config.time_zone,
        }

    @tool
    def record_order_payment(
        self,
        order_reference: str,
        amount_cents: int,
        tender: Literal["card", "cash", "check"],
        processor_reference: Optional[str] = None,
        compensates_reference: Optional[str] = None,
    ) -> dict:
        """Records money received against a TicketWindow order reference as an authorized payment.

        Args:
            order_reference: Opaque TicketWindow order reference, stored verbatim and never parsed.
            amount_cents: USD cents received, greater than zero (9500 means $95.00).
            tender: How the money arrived: card, cash or check.
            processor_reference: Optional acquirer or card reference, stored verbatim.
            compensates_reference: Optional RFC- reference of an earlier succeeded refund this payment offsets.

        Returns:
            The new authorized payment with its PMT- reference and status authorized; call capture_payment to make the money refundable.
        """
        if not self._is_text(order_reference) or order_reference.strip() == "":
            return self._err(
                "invalid_order_reference",
                "order_reference must be a non-blank TicketWindow order reference",
                "order_reference",
            )
        if not self._is_int(amount_cents):
            return self._err(
                "invalid_amount",
                "amount_cents must be an integer number of USD cents",
                "amount_cents",
            )
        if amount_cents <= 0:
            return self._err(
                "invalid_amount", "amount_cents must be greater than zero", "amount_cents"
            )
        if tender not in TENDER_TYPES:
            return self._err(
                "invalid_tender",
                "tender must be one of " + ", ".join(TENDER_TYPES),
                "tender",
            )
        if processor_reference is not None and not self._is_text(processor_reference):
            return self._err(
                "invalid_processor_reference",
                "processor_reference must be a string when supplied",
                "processor_reference",
            )
        if compensates_reference is not None:
            if not self._is_text(compensates_reference):
                return self._err(
                    "invalid_compensates_reference",
                    "compensates_reference must be a string when supplied",
                    "compensates_reference",
                )
            target = self.config.refunds.get(compensates_reference)
            if target is None:
                return self._err(
                    "unknown_compensates_reference",
                    f"no refund {compensates_reference} exists to compensate",
                    "compensates_reference",
                )
            if target.status != "succeeded":
                return self._err(
                    "invalid_compensates_reference",
                    f"refund {compensates_reference} is {target.status}; only a succeeded refund can be offset",
                    "compensates_reference",
                )

        reference = self._next_reference("PMT", "payment_seq", self.config.payments)
        payment = OrderPayment(
            payment_reference=reference,
            order_reference=order_reference,
            amount_cents=amount_cents,
            currency="USD",
            tender=tender,
            processor_reference=processor_reference,
            compensates_reference=compensates_reference,
            status="authorized",
            authorized_at=self._now(),
        )
        self.config.payments[reference] = payment
        self._append_event(
            "payment",
            reference,
            order_reference,
            "recorded",
            None,
            "authorized",
            None,
            amount_cents,
        )
        return self._payment_out(payment)

    @tool
    def capture_payment(self, payment_reference: str) -> dict:
        """Settles an authorized payment so its money counts toward the order's refundable balance.

        Args:
            payment_reference: PMT- reference returned by record_order_payment or listed by list_payments.

        Returns:
            The updated payment with status captured and captured_at stamped; only captured payments can be refunded.
        """
        if not self._is_text(payment_reference):
            return self._err(
                "invalid_payment_reference",
                "payment_reference must be a string",
                "payment_reference",
            )
        payment = self.config.payments.get(payment_reference)
        if payment is None:
            return self._err(
                "unknown_payment",
                f"no payment {payment_reference} exists",
                "payment_reference",
            )
        if payment.status == "captured":
            return self._err(
                "payment_already_captured",
                f"payment {payment_reference} is already captured; a captured payment is immutable",
                "payment_reference",
            )
        if payment.status == "voided":
            return self._err(
                "payment_voided",
                f"payment {payment_reference} was voided and can never be captured",
                "payment_reference",
            )
        payment.status = "captured"
        payment.captured_at = self._now()
        self._append_event(
            "payment",
            payment_reference,
            payment.order_reference,
            "captured",
            "authorized",
            "captured",
            payment.amount_cents,
            payment.amount_cents,
        )
        return self._payment_out(payment)

    @tool
    def correct_payment(
        self,
        payment_reference: str,
        order_reference: Optional[str] = None,
        amount_cents: Optional[int] = None,
        tender: Optional[Literal["card", "cash", "check"]] = None,
        processor_reference: Optional[str] = None,
    ) -> dict:
        """Corrects a mis-keyed order reference, amount, tender or processor reference on an authorized payment.

        Args:
            payment_reference: PMT- reference of the authorized payment being corrected.
            order_reference: Replacement TicketWindow order reference, stored verbatim; omit to leave unchanged.
            amount_cents: Replacement amount in USD cents, greater than zero; omit to leave unchanged.
            tender: Replacement tender: card, cash or check; omit to leave unchanged.
            processor_reference: Replacement processor reference; omit to leave unchanged.

        Returns:
            The updated payment, still authorized, with the prior values kept in the settlement event trail; a captured payment must instead be refunded.
        """
        if not self._is_text(payment_reference):
            return self._err(
                "invalid_payment_reference",
                "payment_reference must be a string",
                "payment_reference",
            )
        payment = self.config.payments.get(payment_reference)
        if payment is None:
            return self._err(
                "unknown_payment",
                f"no payment {payment_reference} exists",
                "payment_reference",
            )
        if payment.status == "captured":
            return self._err(
                "payment_captured_immutable",
                f"payment {payment_reference} is captured and immutable; record a refund to return the money",
                "payment_reference",
            )
        if payment.status == "voided":
            return self._err(
                "payment_voided_immutable",
                f"payment {payment_reference} is voided and cannot be corrected",
                "payment_reference",
            )
        if (
            order_reference is None
            and amount_cents is None
            and tender is None
            and processor_reference is None
        ):
            return self._err(
                "empty_change_set",
                "supply at least one of order_reference, amount_cents, tender or processor_reference",
            )
        if order_reference is not None:
            if not self._is_text(order_reference) or order_reference.strip() == "":
                return self._err(
                    "invalid_order_reference",
                    "order_reference must be a non-blank TicketWindow order reference",
                    "order_reference",
                )
        if amount_cents is not None:
            if not self._is_int(amount_cents):
                return self._err(
                    "invalid_amount",
                    "amount_cents must be an integer number of USD cents",
                    "amount_cents",
                )
            if amount_cents <= 0:
                return self._err(
                    "invalid_amount",
                    "amount_cents must be greater than zero",
                    "amount_cents",
                )
        if tender is not None and tender not in TENDER_TYPES:
            return self._err(
                "invalid_tender",
                "tender must be one of " + ", ".join(TENDER_TYPES),
                "tender",
            )
        if processor_reference is not None and not self._is_text(processor_reference):
            return self._err(
                "invalid_processor_reference",
                "processor_reference must be a string when supplied",
                "processor_reference",
            )

        before = payment.amount_cents
        if order_reference is not None:
            payment.order_reference = order_reference
        if amount_cents is not None:
            payment.amount_cents = amount_cents
        if tender is not None:
            payment.tender = tender
        if processor_reference is not None:
            payment.processor_reference = processor_reference
        self._append_event(
            "payment",
            payment_reference,
            payment.order_reference,
            "corrected",
            "authorized",
            "authorized",
            before,
            payment.amount_cents,
        )
        return self._payment_out(payment)

    @tool
    def void_payment(self, payment_reference: str) -> dict:
        """Cancels an authorized payment that will never be captured, so its money is never counted as received.

        Args:
            payment_reference: PMT- reference of the authorized payment to cancel.

        Returns:
            The updated payment with status voided and voided_at stamped; its amount never enters the order's captured total.
        """
        if not self._is_text(payment_reference):
            return self._err(
                "invalid_payment_reference",
                "payment_reference must be a string",
                "payment_reference",
            )
        payment = self.config.payments.get(payment_reference)
        if payment is None:
            return self._err(
                "unknown_payment",
                f"no payment {payment_reference} exists",
                "payment_reference",
            )
        if payment.status == "captured":
            return self._err(
                "payment_captured_immutable",
                f"payment {payment_reference} is captured and can only be offset by a refund",
                "payment_reference",
            )
        if payment.status == "voided":
            return self._err(
                "payment_already_voided",
                f"payment {payment_reference} is already voided",
                "payment_reference",
            )
        payment.status = "voided"
        payment.voided_at = self._now()
        self._append_event(
            "payment",
            payment_reference,
            payment.order_reference,
            "voided",
            "authorized",
            "voided",
            payment.amount_cents,
            payment.amount_cents,
        )
        return self._payment_out(payment)

    @tool
    def get_payment(self, payment_reference: str) -> dict:
        """Reads one payment by its HouseAccounts reference.

        Args:
            payment_reference: PMT- reference of the payment to read.

        Returns:
            The payment record with order reference, amount, tender, status and its authorized, captured and voided timestamps.
        """
        if not self._is_text(payment_reference):
            return self._err(
                "invalid_payment_reference",
                "payment_reference must be a string",
                "payment_reference",
            )
        payment = self.config.payments.get(payment_reference)
        if payment is None:
            return self._err(
                "unknown_payment",
                f"no payment {payment_reference} exists",
                "payment_reference",
            )
        return self._payment_out(payment)

    @tool
    def list_payments(
        self,
        order_reference: Optional[str] = None,
        status: Optional[Literal["authorized", "captured", "voided"]] = None,
        captured_from: Optional[str] = None,
        captured_to: Optional[str] = None,
    ) -> dict:
        """Lists payments, optionally narrowed by order reference, status and capture date.

        Args:
            order_reference: TicketWindow order reference to list payments for; omit to list across orders.
            status: Restrict to authorized, captured or voided; omit for all statuses.
            captured_from: Inclusive earliest capture date as YYYY-MM-DD, America/New_York; omit for no lower bound.
            captured_to: Inclusive latest capture date as YYYY-MM-DD, America/New_York; omit for no upper bound.

        Returns:
            A payments array ordered by authorized_at ascending, each with reference, amount, tender and status, plus total_count.
        """
        if order_reference is not None and not self._is_text(order_reference):
            return self._err(
                "invalid_order_reference",
                "order_reference must be a string when supplied",
                "order_reference",
            )
        if status is not None and status not in PAYMENT_STATUSES:
            return self._err(
                "invalid_status",
                "status must be one of " + ", ".join(PAYMENT_STATUSES),
                "status",
            )
        lower: Optional[date] = None
        upper: Optional[date] = None
        if captured_from is not None:
            lower = self._parse_day(captured_from)
            if lower is None:
                return self._err(
                    "invalid_date",
                    "captured_from must be a calendar date in YYYY-MM-DD form",
                    "captured_from",
                )
        if captured_to is not None:
            upper = self._parse_day(captured_to)
            if upper is None:
                return self._err(
                    "invalid_date",
                    "captured_to must be a calendar date in YYYY-MM-DD form",
                    "captured_to",
                )
        rows: List[OrderPayment] = []
        for payment in self.config.payments.values():
            if order_reference is not None and payment.order_reference != order_reference:
                continue
            if status is not None and payment.status != status:
                continue
            if lower is not None or upper is not None:
                if not payment.captured_at:
                    continue
                day = self._local_date(payment.captured_at)
                if day is None:
                    continue
                if lower is not None and day < lower:
                    continue
                if upper is not None and day > upper:
                    continue
            rows.append(payment)
        rows.sort(key=lambda p: self._stamp_key(p.authorized_at, p.payment_reference))
        return {
            "payments": [
                {
                    "payment_reference": p.payment_reference,
                    "order_reference": p.order_reference,
                    "amount_cents": p.amount_cents,
                    "currency": p.currency,
                    "tender": p.tender,
                    "status": p.status,
                    "captured_at": p.captured_at,
                }
                for p in rows
            ],
            "total_count": len(rows),
        }

    @tool
    def get_order_settlement(self, order_reference: str) -> dict:
        """Recomputes an order's settlement: captured money, refunded money and what is still refundable.

        Args:
            order_reference: TicketWindow order reference to read settlement for, stored verbatim.

        Returns:
            Totals (gross captured, refunded, pending, net settled, remaining refundable), the settlement_state, and the order's payments and refunds with confirmation references.
        """
        if not self._is_text(order_reference):
            return self._err(
                "invalid_order_reference",
                "order_reference must be a string",
                "order_reference",
            )
        totals = self._order_totals(order_reference)
        gross = totals["gross_captured_cents"]
        refunded = totals["refunded_cents"]
        pending = totals["pending_refund_cents"]
        if gross == 0:
            state = "none"
        elif refunded == gross:
            state = "fully_refunded"
        elif refunded > 0 or pending > 0:
            state = "partially_refunded"
        else:
            state = "open"
        payments = [
            {
                "payment_reference": p.payment_reference,
                "amount_cents": p.amount_cents,
                "tender": p.tender,
                "status": p.status,
                "captured_at": p.captured_at,
                "refund_window_expires_at": self._refund_window_expiry(p.captured_at),
            }
            for p in self._order_payments(order_reference)
        ]
        refunds = [
            {
                "refund_reference": r.refund_reference,
                "payment_reference": r.payment_reference,
                "amount_cents": r.amount_cents,
                "status": r.status,
                "basis": r.basis,
                "confirmed_at": r.confirmed_at,
            }
            for r in self._order_refunds(order_reference)
        ]
        return {
            "order_reference": order_reference,
            "currency": "USD",
            "gross_captured_cents": gross,
            "refunded_cents": refunded,
            "pending_refund_cents": pending,
            "net_settled_cents": totals["net_settled_cents"],
            "remaining_refundable_cents": totals["remaining_refundable_cents"],
            "settlement_state": state,
            "payments": payments,
            "refunds": refunds,
        }

    def _captured_payments(self, order_reference: str) -> List[OrderPayment]:
        return [
            p
            for p in self._order_payments(order_reference)
            if p.status == "captured"
        ]

    @tool
    def record_refund_request(
        self,
        order_reference: str,
        reason: Literal["duplicate", "fraudulent", "requested_by_customer"],
        basis: Literal["performance_moved", "performance_cancelled", "other"],
        amount_cents: Optional[int] = None,
        payment_reference: Optional[str] = None,
        performance_reference: Optional[str] = None,
        compensates_reference: Optional[str] = None,
    ) -> dict:
        """Records the box office's refund request against an order reference, reserving the amount and issuing its RFC- reference.

        Args:
            order_reference: Opaque TicketWindow order reference with at least one captured payment; stored verbatim.
            reason: Refund reason code: duplicate, fraudulent or requested_by_customer.
            basis: Box-office disposition: performance_moved, performance_cancelled or other.
            amount_cents: USD cents to return; omit to refund the order's full remaining refundable amount.
            payment_reference: Captured PMT- reference to reverse; required when the order has several captured payments.
            performance_reference: Optional StageCalendar performance reference, stored verbatim on the refund only.
            compensates_reference: Optional earlier succeeded RFC- reference this refund tops up.

        Returns:
            The pending refund with its RFC- confirmation reference, reserved amount and status pending; post_refund confirms the money returned.
        """
        if not self._is_text(order_reference) or order_reference.strip() == "":
            return self._err(
                "invalid_order_reference",
                "order_reference must be a non-blank TicketWindow order reference",
                "order_reference",
            )
        if reason not in REFUND_REASONS:
            return self._err(
                "invalid_reason",
                "reason must be one of " + ", ".join(REFUND_REASONS),
                "reason",
            )
        if basis not in REFUND_BASES:
            return self._err(
                "invalid_basis",
                "basis must be one of " + ", ".join(REFUND_BASES),
                "basis",
            )
        if performance_reference is not None and not self._is_text(performance_reference):
            return self._err(
                "invalid_performance_reference",
                "performance_reference must be a string when supplied",
                "performance_reference",
            )
        if amount_cents is not None and not self._is_int(amount_cents):
            return self._err(
                "invalid_amount",
                "amount_cents must be an integer number of USD cents",
                "amount_cents",
            )
        if amount_cents is not None and amount_cents <= 0:
            return self._err(
                "invalid_amount",
                "amount_cents must be greater than zero",
                "amount_cents",
            )
        if compensates_reference is not None:
            if not self._is_text(compensates_reference):
                return self._err(
                    "invalid_compensates_reference",
                    "compensates_reference must be a string when supplied",
                    "compensates_reference",
                )
            target = self.config.refunds.get(compensates_reference)
            if target is None:
                return self._err(
                    "unknown_compensates_reference",
                    f"no refund {compensates_reference} exists to compensate",
                    "compensates_reference",
                )
            if target.status != "succeeded":
                return self._err(
                    "invalid_compensates_reference",
                    f"refund {compensates_reference} is {target.status}; only a succeeded refund can be topped up",
                    "compensates_reference",
                )

        captured = self._captured_payments(order_reference)
        if not captured:
            return self._err(
                "no_captured_payment",
                f"order {order_reference} has no captured payment; record and capture the order's payment first",
                "order_reference",
            )

        if payment_reference is not None:
            if not self._is_text(payment_reference):
                return self._err(
                    "invalid_payment_reference",
                    "payment_reference must be a string when supplied",
                    "payment_reference",
                )
            payment = self.config.payments.get(payment_reference)
            if payment is None:
                return self._err(
                    "unknown_payment",
                    f"no payment {payment_reference} exists",
                    "payment_reference",
                )
            if payment.order_reference != order_reference:
                return self._err(
                    "payment_order_mismatch",
                    f"payment {payment_reference} belongs to order {payment.order_reference}, not {order_reference}",
                    "payment_reference",
                )
            if payment.status != "captured":
                return self._err(
                    "payment_not_captured",
                    f"payment {payment_reference} is {payment.status}; only a captured payment can be refunded",
                    "payment_reference",
                )
        else:
            if len(captured) > 1:
                return self._err(
                    "payment_reference_required",
                    "order "
                    + order_reference
                    + " has "
                    + str(len(captured))
                    + " captured payments; supply the payment_reference to reverse",
                    "payment_reference",
                )
            payment = captured[0]
            payment_reference = payment.payment_reference

        totals = self._order_totals(order_reference)
        remaining_order = totals["remaining_refundable_cents"]
        remaining_payment = self._payment_refundable(payment.payment_reference)
        if amount_cents is None:
            amount_cents = remaining_order
            if amount_cents <= 0:
                return self._err(
                    "amount_exceeds_refundable",
                    f"order {order_reference} has no remaining refundable amount",
                    "amount_cents",
                )
        if amount_cents > remaining_order:
            return self._err(
                "amount_exceeds_refundable",
                f"amount_cents exceeds the order's remaining refundable amount of {remaining_order}",
                "amount_cents",
            )
        if amount_cents > remaining_payment:
            return self._err(
                "amount_exceeds_refundable",
                f"amount_cents exceeds payment {payment.payment_reference}'s remaining refundable amount of {remaining_payment}",
                "amount_cents",
            )

        reference = self._next_reference("RFC", "refund_seq", self.config.refunds)
        refund = Refund(
            refund_reference=reference,
            order_reference=order_reference,
            payment_reference=payment.payment_reference,
            amount_cents=amount_cents,
            currency="USD",
            reason=reason,
            basis=basis,
            performance_reference=performance_reference,
            compensates_reference=compensates_reference,
            status="pending",
            requested_at=self._now(),
        )
        self.config.refunds[reference] = refund
        self._append_event(
            "refund",
            reference,
            order_reference,
            "recorded",
            None,
            "pending",
            None,
            amount_cents,
        )
        return self._refund_out(refund)

    @tool
    def correct_refund(
        self,
        refund_reference: str,
        amount_cents: Optional[int] = None,
        order_reference: Optional[str] = None,
        payment_reference: Optional[str] = None,
        reason: Optional[Literal["duplicate", "fraudulent", "requested_by_customer"]] = None,
        basis: Optional[Literal["performance_moved", "performance_cancelled", "other"]] = None,
        performance_reference: Optional[str] = None,
    ) -> dict:
        """Corrects a pending, unposted refund request, re-checking the resulting amount against the order's ceiling.

        Args:
            refund_reference: RFC- reference of the pending refund being corrected.
            amount_cents: Replacement amount in USD cents, greater than zero; omit to leave unchanged.
            order_reference: Replacement TicketWindow order reference, stored verbatim; omit to leave unchanged.
            payment_reference: Replacement captured PMT- reference being reversed; omit to leave unchanged.
            reason: Replacement reason: duplicate, fraudulent or requested_by_customer; omit to leave unchanged.
            basis: Replacement basis: performance_moved, performance_cancelled or other; omit to leave unchanged.
            performance_reference: Replacement StageCalendar performance reference; omit to leave unchanged.

        Returns:
            The updated pending refund with its new amount and the prior amount kept in its settlement event trail.
        """
        if not self._is_text(refund_reference):
            return self._err(
                "invalid_refund_reference",
                "refund_reference must be a string",
                "refund_reference",
            )
        refund = self.config.refunds.get(refund_reference)
        if refund is None:
            return self._err(
                "unknown_refund",
                f"no refund {refund_reference} exists",
                "refund_reference",
            )
        if refund.status == "succeeded":
            return self._err(
                "refund_already_succeeded",
                f"refund {refund_reference} succeeded and is immutable; record a compensating record instead",
                "refund_reference",
            )
        if refund.status == "canceled":
            return self._err(
                "refund_canceled",
                f"refund {refund_reference} was canceled; record a new refund request instead",
                "refund_reference",
            )
        if (
            amount_cents is None
            and order_reference is None
            and payment_reference is None
            and reason is None
            and basis is None
            and performance_reference is None
        ):
            return self._err(
                "empty_change_set",
                "supply at least one editable field to correct",
            )
        if amount_cents is not None:
            if not self._is_int(amount_cents):
                return self._err(
                    "invalid_amount",
                    "amount_cents must be an integer number of USD cents",
                    "amount_cents",
                )
            if amount_cents <= 0:
                return self._err(
                    "invalid_amount",
                    "amount_cents must be greater than zero",
                    "amount_cents",
                )
        if order_reference is not None:
            if not self._is_text(order_reference) or order_reference.strip() == "":
                return self._err(
                    "invalid_order_reference",
                    "order_reference must be a non-blank TicketWindow order reference",
                    "order_reference",
                )
        if reason is not None and reason not in REFUND_REASONS:
            return self._err(
                "invalid_reason",
                "reason must be one of " + ", ".join(REFUND_REASONS),
                "reason",
            )
        if basis is not None and basis not in REFUND_BASES:
            return self._err(
                "invalid_basis",
                "basis must be one of " + ", ".join(REFUND_BASES),
                "basis",
            )
        if performance_reference is not None and not self._is_text(performance_reference):
            return self._err(
                "invalid_performance_reference",
                "performance_reference must be a string when supplied",
                "performance_reference",
            )

        new_order = order_reference if order_reference is not None else refund.order_reference
        new_payment_ref = (
            payment_reference if payment_reference is not None else refund.payment_reference
        )
        if payment_reference is not None and not self._is_text(payment_reference):
            return self._err(
                "invalid_payment_reference",
                "payment_reference must be a string when supplied",
                "payment_reference",
            )
        payment = self.config.payments.get(new_payment_ref)
        if payment is None:
            return self._err(
                "unknown_payment",
                f"no payment {new_payment_ref} exists",
                "payment_reference",
            )
        if payment.order_reference != new_order:
            return self._err(
                "payment_order_mismatch",
                f"payment {new_payment_ref} belongs to order {payment.order_reference}, not {new_order}; supply a payment of the order",
                "payment_reference",
            )
        if payment.status != "captured":
            return self._err(
                "payment_not_captured",
                f"payment {new_payment_ref} is {payment.status}; only a captured payment can be refunded",
                "payment_reference",
            )

        new_amount = amount_cents if amount_cents is not None else refund.amount_cents
        totals = self._order_totals(new_order, exclude=refund_reference)
        remaining_order = totals["remaining_refundable_cents"]
        if new_amount > remaining_order:
            return self._err(
                "amount_exceeds_refundable",
                f"amount_cents exceeds order {new_order}'s remaining refundable amount of {remaining_order}",
                "amount_cents",
            )
        remaining_payment = self._payment_refundable(new_payment_ref, exclude=refund_reference)
        if new_amount > remaining_payment:
            return self._err(
                "amount_exceeds_refundable",
                f"amount_cents exceeds payment {new_payment_ref}'s remaining refundable amount of {remaining_payment}",
                "amount_cents",
            )

        before = refund.amount_cents
        candidate = refund.model_dump()
        candidate["order_reference"] = new_order
        candidate["payment_reference"] = new_payment_ref
        candidate["amount_cents"] = new_amount
        if reason is not None:
            candidate["reason"] = reason
        if basis is not None:
            candidate["basis"] = basis
        if performance_reference is not None:
            candidate["performance_reference"] = performance_reference
        updated = Refund(**candidate)
        self.config.refunds[refund_reference] = updated
        self._append_event(
            "refund",
            refund_reference,
            updated.order_reference,
            "corrected",
            "pending",
            "pending",
            before,
            updated.amount_cents,
        )
        return self._refund_out(updated)

    @tool
    def void_refund(self, refund_reference: str) -> dict:
        """Cancels a pending, unposted refund request and releases its reserved amount back to the order.

        Args:
            refund_reference: RFC- reference of the pending refund to cancel.

        Returns:
            The refund with status canceled and canceled_at stamped; its amount is refundable again and a succeeded refund cannot be voided.
        """
        if not self._is_text(refund_reference):
            return self._err(
                "invalid_refund_reference",
                "refund_reference must be a string",
                "refund_reference",
            )
        refund = self.config.refunds.get(refund_reference)
        if refund is None:
            return self._err(
                "unknown_refund",
                f"no refund {refund_reference} exists",
                "refund_reference",
            )
        if refund.status == "succeeded":
            return self._err(
                "refund_already_succeeded",
                f"refund {refund_reference} is confirmed and cannot be voided; offset it with a compensating record",
                "refund_reference",
            )
        if refund.status == "canceled":
            return self._err(
                "refund_already_canceled",
                f"refund {refund_reference} is already canceled",
                "refund_reference",
            )
        refund.status = "canceled"
        refund.canceled_at = self._now()
        self._append_event(
            "refund",
            refund_reference,
            refund.order_reference,
            "voided",
            "pending",
            "canceled",
            refund.amount_cents,
            refund.amount_cents,
        )
        return self._refund_out(refund)

    @tool
    def post_refund(self, refund_reference: str) -> dict:
        """Posts a reserved refund to settlement and returns the confirmation that the money was returned.

        Args:
            refund_reference: RFC- reference of the pending refund to post, as returned by record_refund_request or found with list_refunds.

        Returns:
            The confirmed refund with status succeeded, posted_at and confirmed_at stamped; a second post on the same reference is refused.
        """
        if not self._is_text(refund_reference):
            return self._err(
                "invalid_refund_reference",
                "refund_reference must be a string",
                "refund_reference",
            )
        refund = self.config.refunds.get(refund_reference)
        if refund is None:
            return self._err(
                "unknown_refund",
                f"no refund {refund_reference} exists",
                "refund_reference",
            )
        if refund.status == "succeeded":
            return self._err(
                "refund_already_posted",
                f"refund {refund_reference} is already succeeded and cannot be posted again",
                "refund_reference",
            )
        if refund.status == "canceled":
            return self._err(
                "refund_canceled",
                f"refund {refund_reference} was canceled and cannot be posted",
                "refund_reference",
            )
        payment = self.config.payments.get(refund.payment_reference)
        if payment is None or payment.status != "captured":
            return self._err(
                "payment_not_captured",
                f"payment {refund.payment_reference} is not captured; the refund cannot be settled",
                "refund_reference",
            )
        totals = self._order_totals(refund.order_reference, exclude=refund_reference)
        if refund.amount_cents > totals["remaining_refundable_cents"]:
            return self._err(
                "amount_exceeds_refundable",
                f"order {refund.order_reference} has only {totals['remaining_refundable_cents']} cents left refundable",
                "refund_reference",
            )
        refund.status = "succeeded"
        refund.posted_at = self._now()
        refund.confirmed_at = self._now()
        self._append_event(
            "refund",
            refund_reference,
            refund.order_reference,
            "posted",
            "pending",
            "succeeded",
            refund.amount_cents,
            refund.amount_cents,
        )
        return self._refund_out(refund)

    @tool
    def get_refund(self, refund_reference: str) -> dict:
        """Reads one refund confirmation by its RFC- reference with its full correction and void history.

        Args:
            refund_reference: RFC- confirmation reference of the refund to read.

        Returns:
            The refund record with amount, status and confirmation timestamps plus an events array of its settlement events ordered by occurred_at ascending.
        """
        if not self._is_text(refund_reference):
            return self._err(
                "invalid_refund_reference",
                "refund_reference must be a string",
                "refund_reference",
            )
        refund = self.config.refunds.get(refund_reference)
        if refund is None:
            return self._err(
                "unknown_refund",
                f"no refund {refund_reference} exists",
                "refund_reference",
            )
        events = [
            event
            for event in self.config.events.values()
            if event.entity == "refund" and event.entity_reference == refund_reference
        ]
        events.sort(key=lambda e: self._stamp_key(e.occurred_at, e.event_reference))
        out = self._refund_out(refund)
        out["events"] = [self._event_out(e) for e in events]
        return out

    @tool
    def list_refunds(
        self,
        order_reference: Optional[str] = None,
        status: Optional[Literal["pending", "succeeded", "canceled"]] = None,
        basis: Optional[Literal["performance_moved", "performance_cancelled", "other"]] = None,
        performance_reference: Optional[str] = None,
        requested_from: Optional[str] = None,
        requested_to: Optional[str] = None,
    ) -> dict:
        """Lists refunds by order, status, basis, performance reference and request date.

        Args:
            order_reference: TicketWindow order reference to list refunds for; omit to list across orders.
            status: Restrict to pending, succeeded or canceled; omit for all statuses.
            basis: Restrict to performance_moved, performance_cancelled or other; omit for all bases.
            performance_reference: Restrict to refunds carrying this StageCalendar performance reference; omit for all.
            requested_from: Inclusive earliest request date as YYYY-MM-DD, America/New_York; omit for no lower bound.
            requested_to: Inclusive latest request date as YYYY-MM-DD, America/New_York; omit for no upper bound.

        Returns:
            A refunds array ordered by requested_at ascending, each with its RFC- reference, amount, status and confirmation time, plus total_count.
        """
        if order_reference is not None and not self._is_text(order_reference):
            return self._err(
                "invalid_order_reference",
                "order_reference must be a string when supplied",
                "order_reference",
            )
        if status is not None and status not in REFUND_STATUSES:
            return self._err(
                "invalid_status",
                "status must be one of " + ", ".join(REFUND_STATUSES),
                "status",
            )
        if basis is not None and basis not in REFUND_BASES:
            return self._err(
                "invalid_basis",
                "basis must be one of " + ", ".join(REFUND_BASES),
                "basis",
            )
        if performance_reference is not None and not self._is_text(performance_reference):
            return self._err(
                "invalid_performance_reference",
                "performance_reference must be a string when supplied",
                "performance_reference",
            )
        lower: Optional[date] = None
        upper: Optional[date] = None
        if requested_from is not None:
            lower = self._parse_day(requested_from)
            if lower is None:
                return self._err(
                    "invalid_date",
                    "requested_from must be a calendar date in YYYY-MM-DD form",
                    "requested_from",
                )
        if requested_to is not None:
            upper = self._parse_day(requested_to)
            if upper is None:
                return self._err(
                    "invalid_date",
                    "requested_to must be a calendar date in YYYY-MM-DD form",
                    "requested_to",
                )
        rows: List[Refund] = []
        for refund in self.config.refunds.values():
            if order_reference is not None and refund.order_reference != order_reference:
                continue
            if status is not None and refund.status != status:
                continue
            if basis is not None and refund.basis != basis:
                continue
            if (
                performance_reference is not None
                and refund.performance_reference != performance_reference
            ):
                continue
            if lower is not None or upper is not None:
                day = self._local_date(refund.requested_at)
                if day is None:
                    continue
                if lower is not None and day < lower:
                    continue
                if upper is not None and day > upper:
                    continue
            rows.append(refund)
        rows.sort(key=lambda r: self._stamp_key(r.requested_at, r.refund_reference))
        return {
            "refunds": [
                {
                    "refund_reference": r.refund_reference,
                    "order_reference": r.order_reference,
                    "payment_reference": r.payment_reference,
                    "amount_cents": r.amount_cents,
                    "currency": r.currency,
                    "reason": r.reason,
                    "basis": r.basis,
                    "performance_reference": r.performance_reference,
                    "status": r.status,
                    "requested_at": r.requested_at,
                    "confirmed_at": r.confirmed_at,
                }
                for r in rows
            ],
            "total_count": len(rows),
        }

    @tool
    def list_settlement_events(
        self,
        order_reference: Optional[str] = None,
        entity_reference: Optional[str] = None,
        entity: Optional[Literal["payment", "refund"]] = None,
    ) -> dict:
        """Reads the append-only correction and void history for an order, payment or refund.

        Args:
            order_reference: TicketWindow order reference whose payment and refund events to read; omit to read by entity.
            entity_reference: A PMT- payment reference or RFC- refund reference whose events to read; omit to read by order.
            entity: Restrict to payment or refund events; omit for both.

        Returns:
            An events array ordered by occurred_at ascending with status transitions and before/after amounts, plus total_count.
        """
        if order_reference is None and entity_reference is None and entity is None:
            return self._err(
                "missing_filter",
                "supply at least one of order_reference, entity_reference or entity",
            )
        if order_reference is not None and not self._is_text(order_reference):
            return self._err(
                "invalid_order_reference",
                "order_reference must be a string when supplied",
                "order_reference",
            )
        if entity_reference is not None and not self._is_text(entity_reference):
            return self._err(
                "invalid_entity_reference",
                "entity_reference must be a string when supplied",
                "entity_reference",
            )
        if entity is not None and entity not in ("payment", "refund"):
            return self._err(
                "invalid_entity",
                "entity must be payment or refund when supplied",
                "entity",
            )
        rows: List[SettlementEvent] = []
        for event in self.config.events.values():
            if order_reference is not None and event.order_reference != order_reference:
                continue
            if entity_reference is not None and event.entity_reference != entity_reference:
                continue
            if entity is not None and event.entity != entity:
                continue
            rows.append(event)
        rows.sort(key=lambda e: self._stamp_key(e.occurred_at, e.event_reference))
        return {
            "events": [self._event_out(e) for e in rows],
            "total_count": len(rows),
        }

    # === tools appended below ===


TOOL_CLASS = HouseAccounts
