"""AfterReturns: Pine & Parcel's warehouse returns console for the Raleigh dock.

RMA intake, unit-level warehouse receipts, dispositions and append-only receipt
history. No refunds, credits, carrier scans or compensation amounts live here.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPERATOR = "returns.dock"
NY_OFFSET = timezone(timedelta(hours=-4))

DISPOSITION_CODES = ("DAMAGED", "RESELLABLE", "QUARANTINE", "SCRAP")
RMA_STATUSES = ("AUTHORIZED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED")
WAREHOUSE_CODES = ("RALEIGH-RT-DOCK", "RALEIGH-QA-01")

Disposition = Literal["DAMAGED", "RESELLABLE", "QUARANTINE", "SCRAP"]
RmaStatus = Literal["AUTHORIZED", "PARTIALLY_RECEIVED", "RECEIVED", "CANCELLED"]
ReceiptStatus = Literal["ACTIVE", "VOIDED"]
EventType = Literal["RECORDED", "AMENDED", "VOIDED"]
WarehouseCode = Literal["RALEIGH-RT-DOCK", "RALEIGH-QA-01"]


class _Refusal(Exception):
    """A controlled 4xx-style refusal that leaves state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------
# time helpers (all instants live in state; no wall clock is ever read)
# --------------------------------------------------------------------------

def _to_instant(value) -> Optional[datetime]:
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
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed


def _parse_instant(value, field: str) -> datetime:
    parsed = _to_instant(value)
    if parsed is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO-8601 date-time with a UTC offset, for example 2026-07-17T18:42:00Z.",
            field,
        )
    return parsed


def _sort_key(instant: str) -> datetime:
    parsed = _to_instant(instant)
    if parsed is None:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return parsed


def _local_iso(instant: str) -> Optional[str]:
    parsed = _to_instant(instant)
    if parsed is None:
        return None
    return parsed.astimezone(NY_OFFSET).isoformat()


def _local_date(instant: str) -> Optional[date]:
    parsed = _to_instant(instant)
    if parsed is None:
        return None
    return parsed.astimezone(NY_OFFSET).date()


# --------------------------------------------------------------------------
# argument helpers (ToolManager decodes raw JSON; validate before any write)
# --------------------------------------------------------------------------

def _required_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string.", field)
    if not value.strip():
        raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string.", field)
    return value


def _int_arg(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        bounds = ""
        if minimum is not None and maximum is not None:
            bounds = f" between {minimum} and {maximum}"
        elif minimum is not None:
            bounds = f" of {minimum} or more"
        elif maximum is not None:
            bounds = f" of {maximum} or less"
        raise _Refusal("INVALID_FIELD", f"{field} must be an integer{bounds}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_FIELD", f"{field} must be {minimum} or more.", field)
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_FIELD", f"{field} must be {maximum} or less.", field)
    return value


def _date_arg(value, field: str) -> date:
    parsed: Optional[date] = None
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            parsed = None
    if parsed is None or parsed.isoformat() != value:
        raise _Refusal("INVALID_FILTER", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    return parsed


# --------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------

class ReceiptLine(BaseModel):
    receipt_number: str = Field(description="Parent warehouse receipt key.")
    receipt_line_number: int = Field(ge=1, description="Stable 1-based line identifier within the receipt.")
    line_number: int = Field(ge=1, description="Order line number copied from the RMA header.")
    sku: str = Field(description="SKU copied from the RMA header.")
    unit_label: str = Field(description="Authorized unit label received, such as \"2\".")
    received_quantity: int = Field(ge=1, description="Units received on this line.")
    disposition: Disposition = Field(description="Closed disposition code for the received unit.")
    condition_note: str = Field(description="Physical condition observed at inspection.")
    inspection_by: str = Field(description="Staff member who inspected the unit.")
    effective: bool = Field(default=True, description="False for every line of a VOIDED receipt.")


class ReceiptChange(BaseModel):
    field: str = Field(description="Field path of the changed value, such as lines[0].unit_label or status.")
    previous: Optional[Union[str, int, bool]] = Field(default=None, description="Value before the change.")
    current: Optional[Union[str, int, bool]] = Field(default=None, description="Value after the change.")


class ReceiptEvent(BaseModel):
    seq: int = Field(ge=1, description="Monotonic event sequence used with after_seq.")
    recorded_at: str = Field(description="UTC ISO-8601 instant the event was appended.")
    actor: str = Field(description="Signed-in returns operator who caused the event.")
    receipt_number: str = Field(description="Receipt the event belongs to.")
    rma_number: str = Field(description="RMA of the receipt, for RMA-level history reads.")
    event_type: EventType = Field(description="RECORDED, AMENDED or VOIDED.")
    reason: Optional[str] = Field(default=None, description="Required explanation for AMENDED and VOIDED; null for RECORDED.")
    changes: List[ReceiptChange] = Field(default_factory=list, description="Previous and current values for changed fields.")


class WarehouseReceipt(BaseModel):
    receipt_number: str = Field(description="Natural key such as WR-2026-1184; unique forever.")
    rma_number: str = Field(description="Return authorization this receipt is posted against.")
    order_reference: str = Field(description="Order key copied from the RMA at receipt time.")
    line_number: int = Field(ge=1, description="Order line copied from the RMA header.")
    warehouse: WarehouseCode = Field(description="Local receiving location code.")
    received_at: str = Field(description="Authoritative UTC ISO-8601 receipt instant supplied by the processor.")
    received_by: str = Field(description="Warehouse staff member who received the shipment.")
    status: ReceiptStatus = Field(default="ACTIVE", description="ACTIVE while its quantities count, or terminal VOIDED.")
    version: int = Field(default=1, ge=1, description="Starts at 1 and increments on every amendment or void.")
    created_at: str = Field(description="Instant the receipt record was created in this console.")
    updated_at: str = Field(description="Instant of the latest receipt amendment or void.")
    lines: List[ReceiptLine] = Field(default_factory=list, description="Per-unit receipt lines.")


class ReturnAuthorization(BaseModel):
    rma_number: str = Field(description="Natural key such as RA-2026-0771; unique, caller-supplied once.")
    order_reference: str = Field(description="Opaque cross-system order key asserted at intake.")
    line_number: int = Field(ge=1, description="Order line number authorized for return.")
    sku: str = Field(description="SKU asserted for the authorized line.")
    item_description: str = Field(description="Human-readable item description captured at intake.")
    customer_name: str = Field(description="Customer name entered at intake; not an identity check.")
    authorized_quantity: int = Field(ge=1, description="Maximum units that may be effectively received.")
    authorized_unit_labels: List[str] = Field(default_factory=list, description="Unique unit labels asserted at intake.")
    return_reason_note: str = Field(description="Free-text intake note; no closed reason code exists here.")
    status: RmaStatus = Field(default="AUTHORIZED", description="AUTHORIZED, PARTIALLY_RECEIVED, RECEIVED or CANCELLED.")
    received_quantity_effective: int = Field(default=0, ge=0, description="Sum of quantities over ACTIVE receipt lines.")
    created_at: str = Field(description="Instant intake occurred, from the console clock.")
    updated_at: str = Field(description="Instant of the latest RMA change.")
    created_by: str = Field(description="Signed-in returns operator who created the RMA.")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation instant, or null while not cancelled.")
    cancellation_reason: Optional[str] = Field(default=None, description="Retained cancellation reason, or null.")


# --------------------------------------------------------------------------
# opening fixtures (dated on or before 2026-07-20T14:00:00Z)
# --------------------------------------------------------------------------

def _line(receipt_number: str, index: int, line_number: int, sku: str, unit_label: str,
          quantity: int, disposition: str, note: str, inspector: str, effective: bool) -> ReceiptLine:
    return ReceiptLine(
        receipt_number=receipt_number,
        receipt_line_number=index,
        line_number=line_number,
        sku=sku,
        unit_label=unit_label,
        received_quantity=quantity,
        disposition=disposition,  # type: ignore[arg-type]
        condition_note=note,
        inspection_by=inspector,
        effective=effective,
    )


def _seed_rmas() -> Dict[str, ReturnAuthorization]:
    rows = [
        ReturnAuthorization(
            rma_number="RA-2026-0702",
            order_reference="PP-104640",
            line_number=1,
            sku="LANTERN-BRZ-L",
            item_description="Bronze Lantern, Large",
            customer_name="Tobias Reed",
            authorized_quantity=1,
            authorized_unit_labels=["1"],
            return_reason_note="Customer no longer needs the item",
            status="CANCELLED",
            received_quantity_effective=0,
            created_at="2026-07-14T13:40:00Z",
            updated_at="2026-07-16T16:05:00Z",
            created_by=OPERATOR,
            cancelled_at="2026-07-16T16:05:00Z",
            cancellation_reason="Customer withdrew the return request",
        ),
        ReturnAuthorization(
            rma_number="RA-2026-0733",
            order_reference="PP-104931",
            line_number=1,
            sku="PLANTER-CER-14",
            item_description="Ceramic Planter, Terracotta, 14 in",
            customer_name="Priya Raman",
            authorized_quantity=1,
            authorized_unit_labels=["1"],
            return_reason_note="Customer reports a hairline crack on the rim",
            status="AUTHORIZED",
            received_quantity_effective=0,
            created_at="2026-07-19T15:10:00Z",
            updated_at="2026-07-19T15:10:00Z",
            created_by=OPERATOR,
        ),
        ReturnAuthorization(
            rma_number="RA-2026-0742",
            order_reference="PP-104795",
            line_number=1,
            sku="TOWEL-SET-WHT",
            item_description="Cotton Towel Set, White",
            customer_name="Maya Chen",
            authorized_quantity=2,
            authorized_unit_labels=["1", "2"],
            return_reason_note="Customer reports one towel with a pulled thread",
            status="PARTIALLY_RECEIVED",
            received_quantity_effective=1,
            created_at="2026-07-18T14:10:00Z",
            updated_at="2026-07-18T16:30:00Z",
            created_by=OPERATOR,
        ),
        ReturnAuthorization(
            rma_number="RA-2026-0745",
            order_reference="PP-104780",
            line_number=3,
            sku="SHELF-OAK-60",
            item_description="Oak Wall Shelf, 60 cm",
            customer_name="Grace Okafor",
            authorized_quantity=1,
            authorized_unit_labels=["1"],
            return_reason_note="Shelf arrived with a chipped bracket",
            status="AUTHORIZED",
            received_quantity_effective=0,
            created_at="2026-07-16T12:05:00Z",
            updated_at="2026-07-19T19:40:00Z",
            created_by=OPERATOR,
        ),
        ReturnAuthorization(
            rma_number="RA-2026-0771",
            order_reference="PP-104882",
            line_number=2,
            sku="DUV-LIN-SG-Q",
            item_description="Linen Duvet Cover, Sage, Queen",
            customer_name="Maya Chen",
            authorized_quantity=1,
            authorized_unit_labels=["1", "2"],
            return_reason_note="Customer reports torn seam on duvet cover",
            status="RECEIVED",
            received_quantity_effective=1,
            created_at="2026-07-15T19:20:00Z",
            updated_at="2026-07-17T18:42:00Z",
            created_by=OPERATOR,
        ),
    ]
    return {row.rma_number: row for row in rows}


def _seed_receipts() -> Dict[str, WarehouseReceipt]:
    rows = [
        WarehouseReceipt(
            receipt_number="WR-2026-1162",
            rma_number="RA-2026-0742",
            order_reference="PP-104795",
            line_number=1,
            warehouse="RALEIGH-RT-DOCK",
            received_at="2026-07-18T16:30:00Z",
            received_by="M. Osei",
            status="ACTIVE",
            version=1,
            created_at="2026-07-18T16:30:00Z",
            updated_at="2026-07-18T16:30:00Z",
            lines=[
                _line("WR-2026-1162", 1, 1, "TOWEL-SET-WHT", "1", 1, "RESELLABLE",
                      "Pulled thread on one towel, otherwise clean", "M. Osei", True),
            ],
        ),
        WarehouseReceipt(
            receipt_number="WR-2026-1184",
            rma_number="RA-2026-0771",
            order_reference="PP-104882",
            line_number=2,
            warehouse="RALEIGH-RT-DOCK",
            received_at="2026-07-17T18:42:00Z",
            received_by="D. Alvarez",
            status="ACTIVE",
            version=1,
            created_at="2026-07-17T18:42:00Z",
            updated_at="2026-07-17T18:42:00Z",
            lines=[
                _line("WR-2026-1184", 1, 2, "DUV-LIN-SG-Q", "2", 1, "DAMAGED",
                      "Seam torn ~20 cm; fabric stained", "D. Alvarez", True),
            ],
        ),
        WarehouseReceipt(
            receipt_number="WR-2026-1201",
            rma_number="RA-2026-0745",
            order_reference="PP-104780",
            line_number=3,
            warehouse="RALEIGH-QA-01",
            received_at="2026-07-19T15:05:00Z",
            received_by="K. Ito",
            status="VOIDED",
            version=2,
            created_at="2026-07-19T15:05:00Z",
            updated_at="2026-07-19T19:40:00Z",
            lines=[
                _line("WR-2026-1201", 1, 3, "SHELF-OAK-60", "1", 1, "QUARANTINE",
                      "Held pending carrier claim review", "K. Ito", False),
            ],
        ),
    ]
    return {row.receipt_number: row for row in rows}


def _seed_events() -> List[ReceiptEvent]:
    return [
        ReceiptEvent(
            seq=1,
            recorded_at="2026-07-17T18:42:00Z",
            actor="D. Alvarez",
            receipt_number="WR-2026-1184",
            rma_number="RA-2026-0771",
            event_type="RECORDED",
            reason=None,
            changes=[],
        ),
        ReceiptEvent(
            seq=2,
            recorded_at="2026-07-18T16:30:00Z",
            actor="M. Osei",
            receipt_number="WR-2026-1162",
            rma_number="RA-2026-0742",
            event_type="RECORDED",
            reason=None,
            changes=[],
        ),
        ReceiptEvent(
            seq=3,
            recorded_at="2026-07-19T15:05:00Z",
            actor="K. Ito",
            receipt_number="WR-2026-1201",
            rma_number="RA-2026-0745",
            event_type="RECORDED",
            reason=None,
            changes=[],
        ),
        ReceiptEvent(
            seq=4,
            recorded_at="2026-07-19T19:40:00Z",
            actor=OPERATOR,
            receipt_number="WR-2026-1201",
            rma_number="RA-2026-0745",
            event_type="VOIDED",
            reason="Posted against the wrong RMA; reopening on the correct authorization.",
            changes=[ReceiptChange(field="status", previous="ACTIVE", current="VOIDED")],
        ),
    ]


class AfterReturnsState(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Console clock; the only source of now.")
    rmas: Dict[str, ReturnAuthorization] = Field(default_factory=_seed_rmas, description="Return authorizations keyed by rma_number.")
    receipts: Dict[str, WarehouseReceipt] = Field(default_factory=_seed_receipts, description="Warehouse receipts keyed by receipt_number.")
    receipt_events: List[ReceiptEvent] = Field(default_factory=_seed_events, description="Append-only receipt history in ascending seq.")
    event_seq: int = Field(default=4, description="Last issued ReceiptEvent seq.")


AUTHORING_POLICY = {
    "seed": ["/rmas", "/receipts"],
    "advance": [],
    "protected": [
        "/current_time",
        "/event_seq",
        "/receipt_events",
        "/rmas/*/rma_number",
        "/rmas/*/created_at",
        "/rmas/*/created_by",
        "/receipts/*/receipt_number",
        "/receipts/*/rma_number",
        "/receipts/*/created_at",
    ],
    "collections": {
        "/rmas": {"key": "rma_number"},
        "/receipts": {"key": "receipt_number"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance: links, effective quantities and history."""
    rmas = after.get("rmas") or {}
    receipts = after.get("receipts") or {}
    events = after.get("receipt_events") or []
    before_receipts = before.get("receipts") or {}
    before_events = before.get("receipt_events") or []

    for key, rma in rmas.items():
        if rma.get("rma_number") != key:
            raise ValueError(
                f"rmas[{key}].rma_number: stored under key {key!r} but declares {rma.get('rma_number')!r}; "
                f"store each RMA under its own rma_number"
            )
        labels = rma.get("authorized_unit_labels") or []
        if len(set(labels)) != len(labels):
            raise ValueError(
                f"rmas[{key}].authorized_unit_labels: {labels!r} repeats a unit label; use unique labels such as ['1', '2']"
            )
        quantity = rma.get("authorized_quantity") or 0
        if quantity < 1 or quantity > len(labels):
            raise ValueError(
                f"rmas[{key}].authorized_quantity: {quantity!r} is not receivable from labels {labels!r}; "
                f"use a value from 1 to {len(labels)}"
            )
        per_unit: Dict[str, int] = {}
        total = 0
        active_receipts: List[str] = []
        for receipt in receipts.values():
            if receipt.get("rma_number") != key or receipt.get("status") != "ACTIVE":
                continue
            active_receipts.append(receipt.get("receipt_number"))
            for line in receipt.get("lines") or []:
                label = line.get("unit_label")
                if label not in labels:
                    raise ValueError(
                        f"receipts[{receipt.get('receipt_number')}].unit_label: {label!r} is not authorized on {key}; "
                        f"use one of {labels!r}"
                    )
                per_unit[label] = per_unit.get(label, 0) + (line.get("received_quantity") or 0)
                total += line.get("received_quantity") or 0
        for label, counted in per_unit.items():
            if counted > 1:
                raise ValueError(
                    f"rmas[{key}] unit label {label!r}: {counted} effective units exceeds the one-unit limit; "
                    f"amend or void the duplicate receipt instead"
                )
        if total > quantity:
            raise ValueError(
                f"rmas[{key}].received_quantity_effective: {total} effective units exceeds authorized_quantity "
                f"{quantity}; amend or void receipts first"
            )
        if rma.get("status") == "CANCELLED":
            if active_receipts:
                raise ValueError(
                    f"rmas[{key}].status: CANCELLED cannot carry ACTIVE receipts {active_receipts!r}; void them first"
                )
            if not rma.get("cancelled_at") or not rma.get("cancellation_reason"):
                raise ValueError(
                    f"rmas[{key}]: a CANCELLED RMA needs cancelled_at and cancellation_reason; set both"
                )
            expected = "CANCELLED"
        elif total <= 0:
            expected = "AUTHORIZED"
        elif total >= quantity:
            expected = "RECEIVED"
        else:
            expected = "PARTIALLY_RECEIVED"
        if rma.get("status") != expected:
            raise ValueError(
                f"rmas[{key}].status: {rma.get('status')!r} does not match {total} effective received unit(s); "
                f"use {expected!r}"
            )
        if (rma.get("received_quantity_effective") or 0) != total:
            raise ValueError(
                f"rmas[{key}].received_quantity_effective: {rma.get('received_quantity_effective')!r} does not match "
                f"{total} effective received unit(s); use {total}"
            )

    for key, receipt in receipts.items():
        if receipt.get("receipt_number") != key:
            raise ValueError(
                f"receipts[{key}].receipt_number: stored under key {key!r} but declares "
                f"{receipt.get('receipt_number')!r}; store each receipt under its own receipt_number"
            )
        rma = rmas.get(receipt.get("rma_number"))
        if rma is None:
            raise ValueError(
                f"receipts[{key}].rma_number: {receipt.get('rma_number')!r} does not exist in /rmas; add the RMA first"
            )
        if receipt.get("order_reference") != rma.get("order_reference"):
            raise ValueError(
                f"receipts[{key}].order_reference: {receipt.get('order_reference')!r} must copy "
                f"{rma.get('order_reference')!r} from {rma.get('rma_number')}"
            )
        if receipt.get("line_number") != rma.get("line_number"):
            raise ValueError(
                f"receipts[{key}].line_number: {receipt.get('line_number')!r} must copy "
                f"{rma.get('line_number')!r} from {rma.get('rma_number')}"
            )
        lines = receipt.get("lines") or []
        if not lines:
            raise ValueError(f"receipts[{key}].lines: needs at least one receipt line")
        previous = before_receipts.get(key)
        if previous is not None and previous.get("status") == "VOIDED" and receipt.get("status") != "VOIDED":
            raise ValueError(
                f"receipts[{key}].status: a VOIDED receipt is terminal; record a fresh receipt instead of reviving it"
            )
        for index, line in enumerate(lines):
            if line.get("sku") != rma.get("sku"):
                raise ValueError(
                    f"receipts[{key}].lines[{index}].sku: {line.get('sku')!r} must copy {rma.get('sku')!r} "
                    f"from {rma.get('rma_number')}"
                )
            if line.get("line_number") != rma.get("line_number"):
                raise ValueError(
                    f"receipts[{key}].lines[{index}].line_number: {line.get('line_number')!r} must copy "
                    f"{rma.get('line_number')!r} from {rma.get('rma_number')}"
                )

    after_by_seq: Dict[int, dict] = {}
    last = 0
    for event in events:
        seq = event.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq <= last:
            raise ValueError(
                f"receipt_events[{seq}].seq: sequence values must increase; use {last + 1} or later"
            )
        last = seq
        after_by_seq[seq] = event
        if event.get("receipt_number") not in receipts:
            raise ValueError(
                f"receipt_events[{seq}].receipt_number: {event.get('receipt_number')!r} does not exist in /receipts"
            )
    for event in before_events:
        seq = event.get("seq")
        if seq not in after_by_seq:
            raise ValueError(f"receipt_events[{seq}]: append-only history cannot be deleted")
        if after_by_seq[seq] != event:
            raise ValueError(f"receipt_events[{seq}]: append-only history cannot be edited")
    if (after.get("event_seq") or 0) < last:
        raise ValueError(
            f"event_seq: {after.get('event_seq')!r} is behind receipt_events seq {last}; use {last} or later"
        )


class AfterReturns:
    """Pine & Parcel's warehouse returns console for the Raleigh dock."""

    def __init__(self, config: dict):
        self.config = AfterReturnsState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_instant(self) -> datetime:
        parsed = _to_instant(self.config.current_time)
        if parsed is None:
            return datetime(1970, 1, 1, tzinfo=timezone.utc)
        return parsed

    def _rma(self, rma_number) -> ReturnAuthorization:
        if not isinstance(rma_number, str):
            raise _Refusal("INVALID_FIELD", "rma_number must be a string such as RA-2026-0771.", "rma_number")
        rma = self.config.rmas.get(rma_number)
        if rma is None:
            raise _Refusal("RMA_NOT_FOUND", f"No return authorization matches {rma_number}.", "rma_number")
        return rma

    def _receipt(self, receipt_number) -> WarehouseReceipt:
        if not isinstance(receipt_number, str):
            raise _Refusal("INVALID_FIELD", "receipt_number must be a string such as WR-2026-1184.", "receipt_number")
        receipt = self.config.receipts.get(receipt_number)
        if receipt is None:
            raise _Refusal("RECEIPT_NOT_FOUND", f"No warehouse receipt matches {receipt_number}.", "receipt_number")
        return receipt

    def _receipts_for(self, rma_number: str) -> List[WarehouseReceipt]:
        found = [r for r in self.config.receipts.values() if r.rma_number == rma_number]
        return sorted(found, key=lambda r: (_sort_key(r.received_at), r.receipt_number))

    def _totals(self, rma_number: str,
                override: Optional[Dict[str, Optional[WarehouseReceipt]]] = None) -> Tuple[Dict[str, int], int]:
        per_unit: Dict[str, int] = {}
        total = 0
        for number, receipt in self.config.receipts.items():
            current = receipt
            if override is not None and number in override:
                current = override[number]
            if current is None:
                continue
            if current.rma_number != rma_number or current.status != "ACTIVE":
                continue
            for line in current.lines:
                per_unit[line.unit_label] = per_unit.get(line.unit_label, 0) + line.received_quantity
                total += line.received_quantity
        return per_unit, total

    def _derived_status(self, rma: ReturnAuthorization, total: int) -> str:
        if rma.status == "CANCELLED":
            return "CANCELLED"
        if total <= 0:
            return "AUTHORIZED"
        if total >= rma.authorized_quantity:
            return "RECEIVED"
        return "PARTIALLY_RECEIVED"

    def _events_for_rma(self, rma_number: str) -> List[ReceiptEvent]:
        numbers = []
        for number, receipt in self.config.receipts.items():
            if receipt.rma_number == rma_number:
                numbers.append(number)
        found = []
        for event in self.config.receipt_events:
            if event.rma_number == rma_number or event.receipt_number in numbers:
                found.append(event)
        return sorted(found, key=lambda e: e.seq)

    def _line_payload(self, receipt: WarehouseReceipt, line: ReceiptLine) -> dict:
        return {
            "receipt_number": receipt.receipt_number,
            "receipt_line_number": line.receipt_line_number,
            "line_number": line.line_number,
            "sku": line.sku,
            "unit_label": line.unit_label,
            "received_quantity": line.received_quantity,
            "disposition": line.disposition,
            "condition_note": line.condition_note,
            "inspection_by": line.inspection_by,
            "effective": receipt.status == "ACTIVE",
        }

    def _receipt_payload(self, receipt: WarehouseReceipt, include_rma: bool = False) -> dict:
        payload = {
            "receipt_number": receipt.receipt_number,
            "rma_number": receipt.rma_number,
            "order_reference": receipt.order_reference,
            "line_number": receipt.line_number,
            "warehouse": receipt.warehouse,
            "received_at": receipt.received_at,
            "received_at_local": _local_iso(receipt.received_at),
            "received_by": receipt.received_by,
            "status": receipt.status,
            "version": receipt.version,
            "created_at": receipt.created_at,
            "updated_at": receipt.updated_at,
        }
        if include_rma:
            rma = self.config.rmas.get(receipt.rma_number)
            _, total = self._totals(receipt.rma_number)
            payload["rma_status"] = self._derived_status(rma, total) if rma is not None else None
            payload["rma_received_quantity_effective"] = total
        payload["lines"] = [
            self._line_payload(receipt, line)
            for line in sorted(receipt.lines, key=lambda item: item.receipt_line_number)
        ]
        return payload

    def _event_payload(self, event: ReceiptEvent) -> dict:
        return {
            "seq": event.seq,
            "recorded_at": event.recorded_at,
            "actor": event.actor,
            "receipt_number": event.receipt_number,
            "rma_number": event.rma_number,
            "event_type": event.event_type,
            "reason": event.reason,
            "changes": [
                {"field": change.field, "previous": change.previous, "current": change.current}
                for change in event.changes
            ],
        }

    def _return_payload(self, rma: ReturnAuthorization) -> dict:
        per_unit, total = self._totals(rma.rma_number)
        events = self._events_for_rma(rma.rma_number)
        return {
            "rma_number": rma.rma_number,
            "order_reference": rma.order_reference,
            "line_number": rma.line_number,
            "sku": rma.sku,
            "item_description": rma.item_description,
            "customer_name": rma.customer_name,
            "authorized_quantity": rma.authorized_quantity,
            "authorized_unit_labels": list(rma.authorized_unit_labels),
            "return_reason_note": rma.return_reason_note,
            "status": self._derived_status(rma, total),
            "received_quantity_effective": total,
            "created_at": rma.created_at,
            "updated_at": rma.updated_at,
            "created_by": rma.created_by,
            "cancelled_at": rma.cancelled_at,
            "cancellation_reason": rma.cancellation_reason,
            "received_by_unit": [
                {"unit_label": label, "received_quantity": per_unit[label]}
                for label in sorted(per_unit)
            ],
            "last_event_seq": events[-1].seq if events else 0,
            "receipts": [self._receipt_payload(receipt) for receipt in self._receipts_for(rma.rma_number)],
        }

    def _parse_receipt_lines(self, receipt_number: str, rma: ReturnAuthorization, lines) -> List[ReceiptLine]:
        if not isinstance(lines, list) or not lines:
            raise _Refusal(
                "INVALID_LINES",
                "lines must be a non-empty array of receipt-line objects with unit_label, received_quantity, "
                "disposition, condition_note and inspection_by.",
                "lines",
            )
        parsed: List[ReceiptLine] = []
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise _Refusal(
                    "INVALID_LINES",
                    f"lines[{index}] must be an object with unit_label, received_quantity, disposition, "
                    f"condition_note and inspection_by.",
                    f"lines[{index}]",
                )
            for derived in ("line_number", "sku"):
                if derived in raw:
                    raise _Refusal(
                        "INVALID_LINES",
                        f"lines[{index}].{derived} is copied from RMA {rma.rma_number} and cannot be supplied.",
                        f"lines[{index}].{derived}",
                    )
            label = _required_text(raw.get("unit_label"), f"lines[{index}].unit_label")
            if label not in rma.authorized_unit_labels:
                raise _Refusal(
                    "UNIT_NOT_AUTHORIZED",
                    f"lines[{index}].unit_label {label!r} is not authorized on {rma.rma_number}; "
                    f"authorized labels are {list(rma.authorized_unit_labels)}.",
                    f"lines[{index}].unit_label",
                )
            quantity = _int_arg(raw.get("received_quantity"), f"lines[{index}].received_quantity", minimum=1)
            disposition = raw.get("disposition")
            if not isinstance(disposition, str) or disposition not in DISPOSITION_CODES:
                raise _Refusal(
                    "INVALID_DISPOSITION",
                    f"lines[{index}].disposition must be one of DAMAGED, RESELLABLE, QUARANTINE, SCRAP.",
                    f"lines[{index}].disposition",
                )
            note = _required_text(raw.get("condition_note"), f"lines[{index}].condition_note")
            inspector = _required_text(raw.get("inspection_by"), f"lines[{index}].inspection_by")
            parsed.append(
                _line(receipt_number, index + 1, rma.line_number, rma.sku, label, quantity,
                      disposition, note, inspector, True)
            )
        return parsed


    # ------------------------------------------------------------------
    # public tools: writes
    # ------------------------------------------------------------------

    @tool
    def create_return_authorization(
        self,
        rma_number: str,
        order_reference: str,
        line_number: int,
        sku: str,
        item_description: str,
        customer_name: str,
        authorized_quantity: int,
        authorized_unit_labels: List[str],
        return_reason_note: str,
    ) -> dict:
        """Open an RMA intake record authorizing an order line and its labelled units.

        The order key, customer and unit labels are operator assertions this console cannot verify
        against the order desk. The new RMA starts AUTHORIZED with no receipts.

        Args:
            rma_number: Caller-supplied natural key such as RA-2026-0802; must be unique across all RMAs.
            order_reference: Opaque order key from the complaint, such as PP-104882; stored and echoed verbatim.
            line_number: Order line being authorized, 1 or greater.
            sku: SKU of the authorized line, such as DUV-LIN-SG-Q.
            item_description: Human-readable description, such as Linen Duvet Cover, Sage, Queen.
            customer_name: Customer name as reported at intake; not identity-verified.
            authorized_quantity: Maximum units receivable, at least 1 and no more than the unique unit labels.
            authorized_unit_labels: Unique unit labels from the order line, for example ["1", "2"].
            return_reason_note: Free-text description of the reported problem.

        Returns:
            The get_return shape for the new RMA: status AUTHORIZED, received_quantity_effective 0,
            received_by_unit [], last_event_seq 0 and receipts []; record_receipt takes its rma_number.
        """
        try:
            number = _required_text(rma_number, "rma_number")
            if number in self.config.rmas:
                raise _Refusal("DUPLICATE_RMA", f"Return authorization {number} already exists.", "rma_number")
            order = _required_text(order_reference, "order_reference")
            line = _int_arg(line_number, "line_number", minimum=1)
            sku_text = _required_text(sku, "sku")
            description = _required_text(item_description, "item_description")
            customer = _required_text(customer_name, "customer_name")
            quantity = _int_arg(authorized_quantity, "authorized_quantity", minimum=1)
            if not isinstance(authorized_unit_labels, list) or not authorized_unit_labels:
                raise _Refusal(
                    "INVALID_FIELD",
                    "authorized_unit_labels must be a non-empty array of unique unit-label strings such as [\"1\", \"2\"].",
                    "authorized_unit_labels",
                )
            labels: List[str] = []
            for index, label in enumerate(authorized_unit_labels):
                text = _required_text(label, f"authorized_unit_labels[{index}]")
                if text in labels:
                    raise _Refusal(
                        "INVALID_FIELD",
                        f"authorized_unit_labels[{index}] {text!r} repeats a unit label; labels must be unique.",
                        f"authorized_unit_labels[{index}]",
                    )
                labels.append(text)
            if quantity > len(labels):
                raise _Refusal(
                    "INVALID_QUANTITY",
                    f"authorized_quantity {quantity} exceeds the {len(labels)} unique authorized unit label(s); "
                    f"add labels or lower the quantity.",
                    "authorized_quantity",
                )
            note = _required_text(return_reason_note, "return_reason_note")
            rma = ReturnAuthorization(
                rma_number=number,
                order_reference=order,
                line_number=line,
                sku=sku_text,
                item_description=description,
                customer_name=customer,
                authorized_quantity=quantity,
                authorized_unit_labels=labels,
                return_reason_note=note,
                status="AUTHORIZED",
                received_quantity_effective=0,
                created_at=self._now(),
                updated_at=self._now(),
                created_by=OPERATOR,
                cancelled_at=None,
                cancellation_reason=None,
            )
            self.config.rmas[number] = rma
            return self._return_payload(rma)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_receipt(
        self,
        receipt_number: str,
        rma_number: str,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        warehouse: str,
        received_by: str,
        lines: List[Dict[str, Union[str, int]]],
    ) -> dict:
        """Post a warehouse receipt so specific labelled units and dispositions become effective.

        The order line and SKU are copied from the RMA; unit labels are stored as asserted, not
        verified against the order desk or prior credits. Over-receipt of one label or of the
        authorized quantity is refused rather than deduplicated.

        Args:
            receipt_number: Caller-supplied receipt key such as WR-2026-1210; must be unique forever.
            rma_number: RMA from create_return_authorization or get_return, such as RA-2026-0771.
            received_at: Authoritative ISO-8601 date-time with a UTC offset, e.g. 2026-07-17T18:42:00Z; not after the console time or before the RMA was created.
            warehouse: Receiving location, RALEIGH-RT-DOCK or RALEIGH-QA-01.
            received_by: Warehouse staff member who received the shipment.
            lines: One or more objects with unit_label, received_quantity, disposition (DAMAGED, RESELLABLE, QUARANTINE, SCRAP), condition_note and inspection_by.

        Returns:
            The get_receipt shape for the new ACTIVE receipt at version 1, including lines with their
            receipt_line_number, derived rma_status and rma_received_quantity_effective. Confirm with
            get_return or get_receipt.
        """
        try:
            number = _required_text(receipt_number, "receipt_number")
            if number in self.config.receipts:
                raise _Refusal("DUPLICATE_RECEIPT", f"Warehouse receipt {number} already exists.", "receipt_number")
            rma = self._rma(rma_number)
            if rma.status == "CANCELLED":
                raise _Refusal(
                    "RMA_CANCELLED",
                    f"RMA {rma.rma_number} is CANCELLED and cannot accept a receipt; create a new authorization.",
                    "rma_number",
                )
            received_dt = _parse_instant(received_at, "received_at")
            if received_dt > self._now_instant():
                raise _Refusal(
                    "INVALID_RECEIVED_AT",
                    f"received_at {received_at} is after the console time {self._now()}; "
                    f"receipt instants cannot be in the future.",
                    "received_at",
                )
            created_dt = _to_instant(rma.created_at)
            if created_dt is not None and received_dt < created_dt:
                raise _Refusal(
                    "INVALID_RECEIVED_AT",
                    f"received_at {received_at} is before RMA {rma.rma_number} was created at {rma.created_at}; "
                    f"use an instant from {rma.created_at} through {self._now()}.",
                    "received_at",
                )
            if not isinstance(warehouse, str) or warehouse not in WAREHOUSE_CODES:
                raise _Refusal("INVALID_WAREHOUSE", "warehouse must be RALEIGH-RT-DOCK or RALEIGH-QA-01.", "warehouse")
            receiver = _required_text(received_by, "received_by")
            parsed_lines = self._parse_receipt_lines(number, rma, lines)

            per_unit, total = self._totals(rma.rma_number)
            requested: Dict[str, int] = {}
            for line in parsed_lines:
                requested[line.unit_label] = requested.get(line.unit_label, 0) + line.received_quantity
            for label, wanted in requested.items():
                have = per_unit.get(label, 0)
                if have + wanted > 1:
                    raise _Refusal(
                        "OVER_RECEIPT",
                        f"Unit label {label} already has {have} effective unit(s) on {rma.rma_number} and this "
                        f"receipt adds {wanted}; amend or void the existing receipt first, or use another label "
                        f"from {list(rma.authorized_unit_labels)}.",
                        "lines",
                    )
            new_total = total + sum(line.received_quantity for line in parsed_lines)
            if new_total > rma.authorized_quantity:
                raise _Refusal(
                    "OVER_RECEIPT",
                    f"{new_total} effective unit(s) would exceed the {rma.authorized_quantity} authorized on "
                    f"{rma.rma_number}; amend or void the existing receipt first.",
                    "lines",
                )

            receipt = WarehouseReceipt(
                receipt_number=number,
                rma_number=rma.rma_number,
                order_reference=rma.order_reference,
                line_number=rma.line_number,
                warehouse=warehouse,  # type: ignore[arg-type]
                received_at=received_at,
                received_by=receiver,
                status="ACTIVE",
                version=1,
                created_at=self._now(),
                updated_at=self._now(),
                lines=parsed_lines,
            )
            updated_rma = rma.model_copy(deep=True)
            updated_rma.received_quantity_effective = new_total
            updated_rma.status = self._derived_status(updated_rma, new_total)  # type: ignore[assignment]
            updated_rma.updated_at = self._now()
            event = ReceiptEvent(
                seq=self.config.event_seq + 1,
                recorded_at=self._now(),
                actor=OPERATOR,
                receipt_number=number,
                rma_number=rma.rma_number,
                event_type="RECORDED",
                reason=None,
                changes=[],
            )
            WarehouseReceipt.model_validate(receipt.model_dump())
            self.config.receipts[number] = receipt
            self.config.rmas[rma.rma_number] = updated_rma
            self.config.receipt_events.append(event)
            self.config.event_seq = event.seq
            return self._receipt_payload(receipt, include_rma=True)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def amend_receipt_line(
        self,
        receipt_number: str,
        receipt_line_number: int,
        reason: str,
        unit_label: Optional[str] = None,
        received_quantity: Optional[int] = None,
        disposition: Optional[str] = None,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Correct one line of an ACTIVE receipt, keeping the previous values in history.

        Typical repair: a unit was recorded under the wrong label, so the corrected label is written
        and the original value stays visible in the AMENDED event. Over-receipt is rechecked after
        removing the old line contribution.

        Args:
            receipt_number: ACTIVE receipt to repair, from get_return or get_receipt.
            receipt_line_number: 1-based line number within the receipt, from get_receipt.
            reason: Required non-empty explanation, stored on the AMENDED event.
            unit_label: Corrected authorized unit label; omit to leave unchanged.
            received_quantity: Corrected positive quantity; omit to leave unchanged.
            disposition: Corrected code, DAMAGED, RESELLABLE, QUARANTINE or SCRAP; omit to leave unchanged.
            condition_note: Corrected non-empty condition note; omit to leave unchanged.

        Returns:
            The get_receipt shape after the amendment with the bumped version, updated_at, derived
            rma_status and rma_received_quantity_effective; get_return and list_receipt_events confirm it.
        """
        try:
            receipt = self._receipt(receipt_number)
            if receipt.status != "ACTIVE":
                raise _Refusal(
                    "RECEIPT_VOIDED",
                    f"Receipt {receipt.receipt_number} is VOIDED and cannot be amended; record a fresh receipt instead.",
                    "receipt_number",
                )
            line_no = _int_arg(receipt_line_number, "receipt_line_number", minimum=1)
            target = None
            for line in receipt.lines:
                if line.receipt_line_number == line_no:
                    target = line
                    break
            if target is None:
                raise _Refusal(
                    "RECEIPT_LINE_NOT_FOUND",
                    f"Receipt {receipt.receipt_number} has no line {line_no}; it has lines "
                    f"{[line.receipt_line_number for line in receipt.lines]}.",
                    "receipt_line_number",
                )
            why = _required_text(reason, "reason")
            if unit_label is None and received_quantity is None and disposition is None and condition_note is None:
                raise _Refusal(
                    "INVALID_FIELD",
                    "Supply at least one of unit_label, received_quantity, disposition or condition_note to amend.",
                    "receipt_line_number",
                )
            rma = self._rma(receipt.rma_number)
            new_label = target.unit_label
            new_quantity = target.received_quantity
            new_disposition = target.disposition
            new_note = target.condition_note
            if unit_label is not None:
                proposed_label = _required_text(unit_label, "unit_label")
                if proposed_label not in rma.authorized_unit_labels:
                    raise _Refusal(
                        "UNIT_NOT_AUTHORIZED",
                        f"unit_label {proposed_label!r} is not authorized on {rma.rma_number}; authorized labels "
                        f"are {list(rma.authorized_unit_labels)}.",
                        "unit_label",
                    )
                new_label = proposed_label
            if received_quantity is not None:
                new_quantity = _int_arg(received_quantity, "received_quantity", minimum=1)
            if disposition is not None:
                if not isinstance(disposition, str) or disposition not in DISPOSITION_CODES:
                    raise _Refusal(
                        "INVALID_DISPOSITION",
                        "disposition must be one of DAMAGED, RESELLABLE, QUARANTINE, SCRAP.",
                        "disposition",
                    )
                new_disposition = disposition
            if condition_note is not None:
                new_note = _required_text(condition_note, "condition_note")

            index = line_no - 1
            pairs = [
                ("unit_label", target.unit_label, new_label),
                ("received_quantity", target.received_quantity, new_quantity),
                ("disposition", target.disposition, new_disposition),
                ("condition_note", target.condition_note, new_note),
            ]
            changes = [
                ReceiptChange(field=f"lines[{index}].{name}", previous=before, current=after)
                for name, before, after in pairs
                if before != after
            ]
            if not changes:
                raise _Refusal(
                    "NOTHING_CHANGED",
                    f"The supplied values already match receipt {receipt.receipt_number} line {line_no}.",
                    "receipt_line_number",
                )

            amended = receipt.model_copy(deep=True)
            amended_line = None
            for line in amended.lines:
                if line.receipt_line_number == line_no:
                    amended_line = line
                    break
            amended_line.unit_label = new_label  # type: ignore[union-attr]
            amended_line.received_quantity = new_quantity  # type: ignore[union-attr]
            amended_line.disposition = new_disposition  # type: ignore[union-attr,assignment]
            amended_line.condition_note = new_note  # type: ignore[union-attr]

            per_unit, total = self._totals(rma.rma_number, override={receipt.receipt_number: amended})
            for label in sorted(per_unit):
                if per_unit[label] > 1:
                    raise _Refusal(
                        "OVER_RECEIPT",
                        f"Changing this line would give unit label {label} {per_unit[label]} effective units on "
                        f"{rma.rma_number}; one unit per label is allowed, so amend or void the other receipt first.",
                        "unit_label",
                    )
            if total > rma.authorized_quantity:
                raise _Refusal(
                    "OVER_RECEIPT",
                    f"Changing this line would hold {total} effective units against {rma.authorized_quantity} "
                    f"authorized on {rma.rma_number}; amend or void the other receipt first.",
                    "received_quantity",
                )

            amended.version = receipt.version + 1
            amended.updated_at = self._now()
            updated_rma = rma.model_copy(deep=True)
            updated_rma.received_quantity_effective = total
            updated_rma.status = self._derived_status(updated_rma, total)  # type: ignore[assignment]
            updated_rma.updated_at = self._now()
            event = ReceiptEvent(
                seq=self.config.event_seq + 1,
                recorded_at=self._now(),
                actor=OPERATOR,
                receipt_number=receipt.receipt_number,
                rma_number=rma.rma_number,
                event_type="AMENDED",
                reason=why,
                changes=changes,
            )
            WarehouseReceipt.model_validate(amended.model_dump())
            self.config.receipts[receipt.receipt_number] = amended
            self.config.rmas[rma.rma_number] = updated_rma
            self.config.receipt_events.append(event)
            self.config.event_seq = event.seq
            return self._receipt_payload(amended, include_rma=True)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def void_receipt(self, receipt_number: str, reason: str) -> dict:
        """Void an ACTIVE receipt so its quantities stop counting while the record stays readable.

        Terminal: there is no un-void. Recovery is to record a fresh receipt against the correct RMA.

        Args:
            receipt_number: ACTIVE receipt to retire, from get_return or get_receipt.
            reason: Required non-empty explanation, stored on the VOIDED event and readable afterward.

        Returns:
            The get_receipt shape with status VOIDED, a bumped version, every line effective false and
            the recomputed rma_status and rma_received_quantity_effective; list_receipt_events shows why.
        """
        try:
            receipt = self._receipt(receipt_number)
            if receipt.status == "VOIDED":
                raise _Refusal(
                    "RECEIPT_VOIDED",
                    f"Receipt {receipt.receipt_number} is already VOIDED and cannot be voided again.",
                    "receipt_number",
                )
            why = _required_text(reason, "reason")
            rma = self._rma(receipt.rma_number)
            voided = receipt.model_copy(deep=True)
            voided.status = "VOIDED"
            voided.version = receipt.version + 1
            voided.updated_at = self._now()
            for line in voided.lines:
                line.effective = False
            _, total = self._totals(rma.rma_number, override={receipt.receipt_number: voided})
            updated_rma = rma.model_copy(deep=True)
            updated_rma.received_quantity_effective = total
            updated_rma.status = self._derived_status(updated_rma, total)  # type: ignore[assignment]
            updated_rma.updated_at = self._now()
            event = ReceiptEvent(
                seq=self.config.event_seq + 1,
                recorded_at=self._now(),
                actor=OPERATOR,
                receipt_number=receipt.receipt_number,
                rma_number=rma.rma_number,
                event_type="VOIDED",
                reason=why,
                changes=[ReceiptChange(field="status", previous="ACTIVE", current="VOIDED")],
            )
            WarehouseReceipt.model_validate(voided.model_dump())
            self.config.receipts[receipt.receipt_number] = voided
            self.config.rmas[rma.rma_number] = updated_rma
            self.config.receipt_events.append(event)
            self.config.event_seq = event.seq
            return self._receipt_payload(voided, include_rma=True)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def cancel_return_authorization(self, rma_number: str, reason: str) -> dict:
        """Terminally cancel an RMA that will not be received, once it carries no ACTIVE receipt.

        A cancelled RMA accepts no further receipts and is never reopened; recovery is a new RMA.
        Void live receipts first, because a cancelled RMA may never carry live warehouse evidence.

        Args:
            rma_number: RMA to cancel, from search_returns or get_return.
            reason: Required non-empty cancellation reason; retained and readable after cancellation.

        Returns:
            The get_return shape with status CANCELLED, cancelled_at and cancellation_reason set,
            received_quantity_effective 0 and every receipt and event reference still readable.
        """
        try:
            rma = self._rma(rma_number)
            if rma.status == "CANCELLED":
                raise _Refusal(
                    "RMA_CANCELLED",
                    f"RMA {rma.rma_number} is already CANCELLED; create a new authorization instead.",
                    "rma_number",
                )
            why = _required_text(reason, "reason")
            active = [
                receipt.receipt_number
                for receipt in self._receipts_for(rma.rma_number)
                if receipt.status == "ACTIVE"
            ]
            if active:
                raise _Refusal(
                    "ACTIVE_RECEIPTS_EXIST",
                    f"Void all ACTIVE receipts before cancelling RMA {rma.rma_number}: {active}.",
                    "rma_number",
                )
            cancelled = rma.model_copy(deep=True)
            cancelled.status = "CANCELLED"
            cancelled.cancelled_at = self._now()
            cancelled.updated_at = self._now()
            cancelled.cancellation_reason = why
            cancelled.received_quantity_effective = 0
            self.config.rmas[rma.rma_number] = cancelled
            return self._return_payload(cancelled)
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # public tools: discovery and reads
    # ------------------------------------------------------------------

    @tool
    def search_returns(
        self,
        q: Optional[str] = None,
        status: Optional[str] = None,
        received_from: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        received_to: Annotated[Optional[str], Field(json_schema_extra={"format": "date"})] = None,
        page: int = 1,
        page_size: int = 25,
    ) -> dict:
        """Search return authorizations by text, status and active-receipt date window.

        Read-only discovery over stored RMAs; every match is returned, including same-name
        customers and several RMAs for one order, so the operator picks the exact rma_number.

        Args:
            q: Case-insensitive substring matched against rma_number, order_reference, customer_name and sku; omit to match all.
            status: Exact RMA status: AUTHORIZED, PARTIALLY_RECEIVED, RECEIVED or CANCELLED.
            received_from: Inclusive YYYY-MM-DD lower bound on the America/New_York date of an ACTIVE receipt's received_at.
            received_to: Inclusive YYYY-MM-DD upper bound on that same local date.
            page: 1-based result page, default 1.
            page_size: Rows per page from 1 to 100, default 25.

        Returns:
            {"data": [rows], "page", "page_size", "total", "has_more"}; each row carries rma_number,
            order_reference, line_number, sku, customer_name, authorized_quantity,
            received_quantity_effective, status, effective_dispositions, receipt_numbers and
            latest_received_at. Pass a row's rma_number to get_return.
        """
        try:
            needle: Optional[str] = None
            if q is not None:
                if not isinstance(q, str):
                    raise _Refusal("INVALID_FILTER", "q must be a string.", "q")
                needle = q.lower()
            status_filter: Optional[str] = None
            if status is not None:
                if not isinstance(status, str) or status not in RMA_STATUSES:
                    raise _Refusal(
                        "INVALID_FILTER",
                        "status must be one of AUTHORIZED, PARTIALLY_RECEIVED, RECEIVED, CANCELLED.",
                        "status",
                    )
                status_filter = status
            from_date: Optional[date] = None
            to_date: Optional[date] = None
            if received_from is not None:
                from_date = _date_arg(received_from, "received_from")
            if received_to is not None:
                to_date = _date_arg(received_to, "received_to")
            if from_date is not None and to_date is not None and from_date > to_date:
                raise _Refusal(
                    "INVALID_FILTER",
                    f"received_from {from_date.isoformat()} is later than received_to {to_date.isoformat()}.",
                    "received_from",
                )
            if isinstance(page, bool) or not isinstance(page, int):
                raise _Refusal("INVALID_FILTER", "page must be an integer of 1 or more.", "page")
            if page < 1:
                raise _Refusal("INVALID_FILTER", "page must be an integer of 1 or more.", "page")
            if isinstance(page_size, bool) or not isinstance(page_size, int):
                raise _Refusal("INVALID_FILTER", "page_size must be an integer between 1 and 100.", "page_size")
            if page_size < 1 or page_size > 100:
                raise _Refusal("INVALID_FILTER", "page_size must be an integer between 1 and 100.", "page_size")

            rows: List[dict] = []
            for rma in sorted(self.config.rmas.values(), key=lambda item: item.rma_number):
                per_unit, total = self._totals(rma.rma_number)
                derived = self._derived_status(rma, total)
                if status_filter is not None and derived != status_filter:
                    continue
                if needle is not None:
                    haystack = " | ".join(
                        [rma.rma_number, rma.order_reference, rma.customer_name, rma.sku]
                    ).lower()
                    if needle not in haystack:
                        continue
                receipts = self._receipts_for(rma.rma_number)
                active = [receipt for receipt in receipts if receipt.status == "ACTIVE"]
                if from_date is not None or to_date is not None:
                    matched_window = False
                    for receipt in active:
                        local_day = _local_date(receipt.received_at)
                        if local_day is None:
                            continue
                        if from_date is not None and local_day < from_date:
                            continue
                        if to_date is not None and local_day > to_date:
                            continue
                        matched_window = True
                        break
                    if not matched_window:
                        continue
                dispositions = sorted({line.disposition for receipt in active for line in receipt.lines})
                latest = None
                newest = None
                for receipt in active:
                    key = _sort_key(receipt.received_at)
                    if newest is None or key > newest:
                        newest = key
                        latest = receipt.received_at
                rows.append(
                    {
                        "rma_number": rma.rma_number,
                        "order_reference": rma.order_reference,
                        "line_number": rma.line_number,
                        "sku": rma.sku,
                        "customer_name": rma.customer_name,
                        "authorized_quantity": rma.authorized_quantity,
                        "received_quantity_effective": total,
                        "status": derived,
                        "effective_dispositions": dispositions,
                        "receipt_numbers": sorted(receipt.receipt_number for receipt in receipts),
                        "latest_received_at": latest,
                    }
                )
            total_rows = len(rows)
            start = (page - 1) * page_size
            end = start + page_size
            return {
                "data": rows[start:end],
                "page": page,
                "page_size": page_size,
                "total": total_rows,
                "has_more": end < total_rows,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_return(self, rma_number: str) -> dict:
        """Read one RMA with its authorized units, receipts and derived effective quantities.

        Computes state from ACTIVE receipts only; VOIDED receipts stay readable with their original
        lines. Use this before and after any compensation decision to prove no receipt, void or
        amendment appeared.

        Args:
            rma_number: RMA key from search_returns or an upstream complaint reference, such as RA-2026-0771.

        Returns:
            The RMA header with order_reference, line_number, sku, authorized_unit_labels, return_reason_note,
            derived status and received_quantity_effective, received_by_unit, last_event_seq, and every
            receipt with its lines, unit labels, quantities, dispositions, status and version.
        """
        try:
            return self._return_payload(self._rma(rma_number))
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_receipt(self, receipt_number: str) -> dict:
        """Read one warehouse receipt exactly as stored, independent of any write acknowledgement.

        Voided receipts remain readable; line effective flags are derived from the receipt status.

        Args:
            receipt_number: Receipt key from get_return or record_receipt, such as WR-2026-1184.

        Returns:
            The receipt with rma_number, order_reference, line_number, warehouse, received_at and
            received_at_local, received_by, status, version, timestamps, derived rma_status and
            rma_received_quantity_effective, and its lines sorted by receipt_line_number.
        """
        try:
            return self._receipt_payload(self._receipt(receipt_number), include_rma=True)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_receipt_events(
        self,
        receipt_number: Optional[str] = None,
        rma_number: Optional[str] = None,
        after_seq: Optional[int] = None,
    ) -> dict:
        """Read the append-only receipt history for one receipt or one RMA.

        Proves a receipt was recorded once and never voided or amended, or shows both the original
        and corrected values after a repair.

        Args:
            receipt_number: Receipt whose event stream is wanted; supply this or rma_number, not both.
            rma_number: RMA whose receipts' events are wanted; supply this or receipt_number, not both.
            after_seq: Return only events with seq greater than this value; omit for the full history.

        Returns:
            {"data": [events], "total", "last_seq"} in ascending seq; each event carries seq,
            recorded_at, actor, receipt_number, rma_number, event_type, reason and changes
            ({"field", "previous", "current"}).
        """
        try:
            if receipt_number is None and rma_number is None:
                raise _Refusal(
                    "INVALID_FILTER",
                    "Supply exactly one of receipt_number or rma_number.",
                    "receipt_number",
                )
            if receipt_number is not None and rma_number is not None:
                raise _Refusal(
                    "INVALID_FILTER",
                    "Supply exactly one of receipt_number or rma_number, not both.",
                    "receipt_number",
                )
            cursor = 0
            if after_seq is not None:
                cursor = _int_arg(after_seq, "after_seq", minimum=0)
            if receipt_number is not None:
                receipt = self._receipt(receipt_number)
                events = [
                    event for event in self.config.receipt_events
                    if event.receipt_number == receipt.receipt_number
                ]
            else:
                events = self._events_for_rma(self._rma(rma_number).rma_number)
            selected = [event for event in sorted(events, key=lambda item: item.seq) if event.seq > cursor]
            data = [self._event_payload(event) for event in selected]
            return {
                "data": data,
                "total": len(data),
                "last_seq": data[-1]["seq"] if data else 0,
            }
        except _Refusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    ReceiptLine,
    ReceiptChange,
    ReceiptEvent,
    WarehouseReceipt,
    ReturnAuthorization,
    AfterReturnsState,
]

TOOL_CLASS = AfterReturns
