"""RebateOrders: read-only purchase-order book for Halbrook Components' NRB-2026-Q2 rebate desk.

The procurement analyst enumerates purchase-order headers and lines for one supplier account
(NEG, NEG-F or HLX) inside the Q2 2026 program window and reads single documents by their exact
natural keys. Nothing in this member is written by a tool: ordered quantity, contract unit price
and open/cancelled status are the only facts it publishes.
"""

from __future__ import annotations

import datetime as _dt
import math
import re
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

PROGRAM_CODE = "NRB-2026-Q2"
PROGRAM_WINDOW_FROM = "2026-04-01"
PROGRAM_WINDOW_TO = "2026-06-30"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

LineRecord = Dict[str, Union[str, int, float]]
ErrorBody = Dict[str, str]
ToolResult = Dict[str, Union[str, int, float, None, List[LineRecord], ErrorBody]]


def _require_date(value: str, field: str) -> str:
    """Return value if it is an exact, real, zero-padded YYYY-MM-DD date; otherwise raise ValueError."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError(f"{field} must be a date-only string in YYYY-MM-DD form, got {value!r}")
    try:
        parsed = _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} is not a calendar date: {value!r}") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must be zero-padded YYYY-MM-DD, got {value!r}")
    return value


class PurchaseOrder(BaseModel):
    """Authoritative purchase-order header for the Q2 2026 window."""

    po_number: str = Field(description="Natural PO key, e.g. POL-4471 or POL-NF-4471.")
    vendor_code: Literal["NEG", "NEG-F", "HLX"] = Field(
        description="Exact supplier account; the only legitimate scope discriminator."
    )
    vendor_name: str = Field(description="Resolved supplier name, display context only.")
    order_date: str = Field(description="Date-only order date YYYY-MM-DD, America/Chicago business date.")
    po_status: Literal["open", "cancelled"] = Field(description="Header status inherited by every line.")
    cancelled_on: Optional[str] = Field(
        default=None, description="Cancellation date YYYY-MM-DD for a cancelled order; null for open orders."
    )
    document_currency: Literal["USD"] = Field(default="USD", description="Always USD in this book.")
    line_count: int = Field(default=0, ge=0, description="Number of lines carried by this header.")

    @field_validator("order_date")
    @classmethod
    def _check_order_date(cls, value: str) -> str:
        return _require_date(value, "order_date")

    @field_validator("cancelled_on")
    @classmethod
    def _check_cancelled_on(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _require_date(value, "cancelled_on")


class PurchaseOrderLine(BaseModel):
    """Flat, self-contained line record: the RebateOrders -> RebateGrid handoff payload."""

    po_line: str = Field(description="Public join key: po_number + '-' + two-digit po_item.")
    po_number: str = Field(description="Owning header key.")
    po_item: str = Field(pattern=r"^\d{2}$", description="Two-character item number, e.g. 01, 02, 03, 05.")
    vendor_code: Literal["NEG", "NEG-F", "HLX"] = Field(description="Inherited exact supplier account.")
    sku: str = Field(description="Material number, e.g. NEG-BRG-220; not an identity of its own.")
    unit_price_usd: float = Field(ge=0, description="Contract price per single unit in USD, two decimals.")
    unit_of_measure: Literal["EA"] = Field(default="EA", description="Whole eaches; quantities are never converted.")
    ordered_qty: int = Field(ge=0, description="Whole units ordered; never accepted or eligible volume.")
    order_date: str = Field(description="Date-only order date inherited from the header.")
    po_status: Literal["open", "cancelled"] = Field(description="Status inherited from the header.")

    @field_validator("order_date")
    @classmethod
    def _check_order_date(cls, value: str) -> str:
        return _require_date(value, "order_date")


_ORDER_ROWS = [
    ("POL-4471", "NEG", "Negley Industrial Supply", "2026-04-02", "open", None, 3),
    ("POL-4488", "NEG", "Negley Industrial Supply", "2026-05-08", "open", None, 2),
    ("POL-4502", "NEG", "Negley Industrial Supply", "2026-04-20", "cancelled", "2026-05-04", 2),
    ("POL-4515", "NEG", "Negley Industrial Supply", "2026-06-22", "open", None, 1),
    ("POL-NF-4471", "NEG-F", "Negley Fasteners LLC", "2026-04-02", "open", None, 1),
    ("POL-NF-4488", "NEG-F", "Negley Fasteners LLC", "2026-05-08", "open", None, 1),
    ("POL-HX-2201", "HLX", "Halvex Fluid Products", "2026-04-11", "open", None, 2),
]

_LINE_ROWS = [
    ("POL-4471-01", "POL-4471", "01", "NEG-BRG-220", 48.00, 600),
    ("POL-4471-02", "POL-4471", "02", "NEG-BRG-220", 48.00, 220),
    ("POL-4471-03", "POL-4471", "03", "NEG-SLT-118", 12.50, 1200),
    ("POL-4488-02", "POL-4488", "02", "NEG-SLT-118", 12.50, 700),
    ("POL-4488-03", "POL-4488", "03", "NEG-VLV-330", 84.00, 150),
    ("POL-4502-01", "POL-4502", "01", "NEG-VLV-330", 84.00, 400),
    ("POL-4502-02", "POL-4502", "02", "NEG-SLT-118", 12.50, 250),
    ("POL-4515-01", "POL-4515", "01", "NEG-BRG-220", 48.00, 300),
    ("POL-NF-4471-01", "POL-NF-4471", "01", "NF-WSH-010", 3.20, 5000),
    ("POL-NF-4488-02", "POL-NF-4488", "02", "NF-BLT-044", 0.85, 8800),
    ("POL-HX-2201-02", "POL-HX-2201", "02", "HX-GSK-077", 5.40, 1000),
    ("POL-HX-2201-05", "POL-HX-2201", "05", "HX-GSK-077", 5.40, 800),
]


def _default_orders() -> Dict[str, PurchaseOrder]:
    orders: Dict[str, PurchaseOrder] = {}
    for row in _ORDER_ROWS:
        po_number, vendor_code, vendor_name, order_date, po_status, cancelled_on, line_count = row
        orders[po_number] = PurchaseOrder(
            po_number=po_number,
            vendor_code=vendor_code,
            vendor_name=vendor_name,
            order_date=order_date,
            po_status=po_status,
            cancelled_on=cancelled_on,
            document_currency="USD",
            line_count=line_count,
        )
    return orders


def _default_lines() -> Dict[str, PurchaseOrderLine]:
    orders = _default_orders()
    lines: Dict[str, PurchaseOrderLine] = {}
    for po_line, po_number, po_item, sku, price, qty in _LINE_ROWS:
        header = orders[po_number]
        lines[po_line] = PurchaseOrderLine(
            po_line=po_line,
            po_number=po_number,
            po_item=po_item,
            vendor_code=header.vendor_code,
            sku=sku,
            unit_price_usd=price,
            unit_of_measure="EA",
            ordered_qty=qty,
            order_date=header.order_date,
            po_status=header.po_status,
        )
    return lines


class MainModel(BaseModel):
    """Complete RebateOrders state: a static purchase-order book and the desk clock."""

    current_time: str = Field(default=OPENING_TIME, description="ISO-8601 instant the desk reads as now.")
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=_default_orders, description="Purchase-order headers keyed by po_number."
    )
    purchase_order_lines: Dict[str, PurchaseOrderLine] = Field(
        default_factory=_default_lines, description="Purchase-order lines keyed by po_line."
    )


DATABASE_SCHEMA = [PurchaseOrder, PurchaseOrderLine, MainModel]

AUTHORING_POLICY = {
    "seed": ["/purchase_orders", "/purchase_order_lines"],
    "advance": [],
    "protected": [
        "/purchase_orders/*/po_number",
        "/purchase_order_lines/*/po_line",
    ],
    "collections": {
        "/purchase_orders": {"key": "po_number"},
        "/purchase_order_lines": {"key": "po_line"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links and inherited copies Seed could break; the book itself is never advanced."""
    orders = after.get("purchase_orders") or {}
    lines = after.get("purchase_order_lines") or {}
    per_order: Dict[str, int] = {}

    for key, order in orders.items():
        if key != order.get("po_number"):
            raise ValueError(
                f"purchase order {key} field po_number: the dictionary key and po_number must agree, "
                f"got po_number {order.get('po_number')!r}"
            )
        status = order.get("po_status")
        cancelled_on = order.get("cancelled_on")
        if status == "cancelled" and not cancelled_on:
            raise ValueError(
                f"purchase order {key} field cancelled_on: a cancelled order needs its cancellation date "
                f"(e.g. 2026-05-04), got null"
            )
        if status == "open" and cancelled_on:
            raise ValueError(
                f"purchase order {key} field cancelled_on: an open order must carry null, got {cancelled_on!r}"
            )
        if order.get("document_currency") != "USD":
            raise ValueError(
                f"purchase order {key} field document_currency: this book is USD only, got "
                f"{order.get('document_currency')!r}"
            )

    for key, line in lines.items():
        po_number = line.get("po_number")
        expected_key = f"{po_number}-{line.get('po_item')}"
        if key != line.get("po_line") or key != expected_key:
            raise ValueError(
                f"purchase order line {key} field po_line: po_line must be po_number + '-' + two-digit po_item "
                f"({expected_key}), got po_line {line.get('po_line')!r}"
            )
        order = orders.get(po_number)
        if order is None:
            raise ValueError(
                f"purchase order line {key} field po_number: no purchase order {po_number!r}; existing orders are "
                f"{sorted(orders)}"
            )
        for field in ("vendor_code", "order_date", "po_status"):
            if line.get(field) != order.get(field):
                raise ValueError(
                    f"purchase order line {key} field {field}: must inherit {order.get(field)!r} from "
                    f"{po_number}, got {line.get(field)!r}"
                )
        qty = line.get("ordered_qty")
        if isinstance(qty, bool) or not isinstance(qty, int) or qty < 0:
            raise ValueError(
                f"purchase order line {key} field ordered_qty: must be a whole non-negative unit count, got {qty!r}"
            )
        price = line.get("unit_price_usd")
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(float(price)) or price < 0:
            raise ValueError(
                f"purchase order line {key} field unit_price_usd: must be a finite non-negative USD price, got {price!r}"
            )
        per_order[po_number] = per_order.get(po_number, 0) + 1

    for key, order in orders.items():
        expected = per_order.get(key, 0)
        if order.get("line_count") != expected:
            raise ValueError(
                f"purchase order {key} field line_count: {expected} line(s) exist for this order, so line_count "
                f"must be {expected}, got {order.get('line_count')!r}"
            )

    if mode == "advance":
        if (before.get("purchase_orders") or {}) != orders or (before.get("purchase_order_lines") or {}) != lines:
            raise ValueError(
                "the purchase-order book is read-only: advance may change current_time only, never "
                "purchase_orders or purchase_order_lines"
            )


class RebateOrders:
    """Read-only purchase-order book for program NRB-2026-Q2 (vendor NEG, USD)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _refuse(code: str, message: str, field: str) -> ToolResult:
        return {"error": {"code": code, "message": message, "field": field}}

    @staticmethod
    def _line_record(line: PurchaseOrderLine) -> LineRecord:
        return {
            "po_line": line.po_line,
            "po_number": line.po_number,
            "po_item": line.po_item,
            "vendor_code": line.vendor_code,
            "sku": line.sku,
            "unit_price_usd": round(float(line.unit_price_usd), 2),
            "unit_of_measure": line.unit_of_measure,
            "ordered_qty": int(line.ordered_qty),
            "order_date": line.order_date,
            "po_status": line.po_status,
        }

    def _sorted_lines(self, vendor_code: Optional[str] = None) -> List[PurchaseOrderLine]:
        lines = list(self.config.purchase_order_lines.values())
        if vendor_code is not None:
            lines = [line for line in lines if line.vendor_code == vendor_code]
        return sorted(lines, key=lambda line: (line.po_number, line.po_item))


    # -------------------------------------------------------------------- tools

    @tool
    def list_purchase_order_lines(
        self,
        vendor_code: str,
        order_date_from: str = PROGRAM_WINDOW_FROM,
        order_date_to: str = PROGRAM_WINDOW_TO,
        po_status: Optional[Literal["open", "cancelled"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> ToolResult:
        """Enumerate one supplier's purchase-order lines in a date window, ordered by po_number then po_item.

        Read-only. Lines are matched by exact vendor_code equality, so NEG never picks up NEG-F or HLX
        lines and POL-4471 stays distinct from POL-NF-4471. Cancelled lines are returned with their
        ordered quantities intact; no accepted, returned, rejected, duplicate-posting or disputed
        quantity exists in this book.

        Args:
            vendor_code: Exact supplier account to enumerate: NEG, NEG-F or HLX. An unknown code
                returns an empty page, never an error.
            order_date_from: Inclusive lower bound on the line's order_date as YYYY-MM-DD
                (America/Chicago business date). Defaults to 2026-04-01, the program window start.
            order_date_to: Inclusive upper bound on order_date as YYYY-MM-DD. Defaults to
                2026-06-30, the program window end.
            po_status: Optional status filter, open or cancelled; omit to receive both.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based number of matching lines to skip; defaults to 0.

        Returns:
            Object with lines (each carrying po_line, po_number, po_item, vendor_code, sku,
            unit_price_usd, unit_of_measure, ordered_qty, order_date, po_status), total_count before
            paging, limit, offset and next_offset (null on the last page). Refusals carry an error body.
        """
        if not isinstance(vendor_code, str) or isinstance(vendor_code, bool):
            return self._refuse(
                "invalid_request",
                f"vendor_code must be a string supplier account such as NEG, NEG-F or HLX, got {vendor_code!r}",
                "vendor_code",
            )
        if order_date_from is None:
            order_date_from = PROGRAM_WINDOW_FROM
        if order_date_to is None:
            order_date_to = PROGRAM_WINDOW_TO
        try:
            date_from = _require_date(order_date_from, "order_date_from")
        except ValueError as exc:
            return self._refuse("invalid_date", str(exc), "order_date_from")
        try:
            date_to = _require_date(order_date_to, "order_date_to")
        except ValueError as exc:
            return self._refuse("invalid_date", str(exc), "order_date_to")
        if date_from > date_to:
            return self._refuse(
                "invalid_date_range",
                f"order_date_from must not be after order_date_to: {date_from} is after {date_to}",
                "order_date_from",
            )
        if po_status is not None and po_status not in ("open", "cancelled"):
            return self._refuse(
                "invalid_request",
                f"po_status must be open or cancelled, got {po_status!r}",
                "po_status",
            )
        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._refuse("invalid_request", f"limit must be an integer from 1 to 200, got {limit!r}", "limit")
        if limit < 1 or limit > 200:
            return self._refuse("invalid_request", f"limit must be between 1 and 200, got {limit}", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return self._refuse("invalid_request", f"offset must be a non-negative integer, got {offset!r}", "offset")
        if offset < 0:
            return self._refuse("invalid_request", f"offset must be zero or greater, got {offset}", "offset")

        matches = [
            line
            for line in self._sorted_lines(vendor_code)
            if date_from <= line.order_date <= date_to
            and (po_status is None or line.po_status == po_status)
        ]
        total_count = len(matches)
        page = matches[offset : offset + limit]
        next_offset = offset + limit if offset + limit < total_count else None
        return {
            "lines": [self._line_record(line) for line in page],
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "next_offset": next_offset,
        }

    @tool
    def get_purchase_order_line(self, po_line: str) -> ToolResult:
        """Read one purchase-order line by its exact public key, e.g. POL-4471-03 or POL-4502-01.

        Read-only, exact match only: POL-4471-01 does not resolve POL-4471-02, a PO number does not
        resolve its lines, and a SKU such as NEG-SLT-118 is not a key. Cancelled lines return normally
        with their ordered quantities intact. The record carries no received, returned or eligible
        quantity.

        Args:
            po_line: Exact line key in the form po_number + '-' + two-digit item, e.g. POL-4488-02.
                Case-sensitive; no partial, SKU or fuzzy matching.

        Returns:
            The flat line record (po_line, po_number, po_item, vendor_code, sku, unit_price_usd,
            unit_of_measure, ordered_qty, order_date, po_status), or an error body with code not_found
            naming the po_line field that was unmatched.
        """
        if not isinstance(po_line, str) or isinstance(po_line, bool):
            return self._refuse(
                "invalid_request", f"po_line must be a string line key such as POL-4471-03, got {po_line!r}", "po_line"
            )
        line = self.config.purchase_order_lines.get(po_line)
        if line is None:
            return self._refuse(
                "not_found",
                f"Purchase order line {po_line} not found; use an exact key such as POL-4471-03, "
                f"POL-4502-01 or POL-NF-4471-01",
                "po_line",
            )
        return self._line_record(line)

    @tool
    def get_purchase_order(self, po_number: str) -> ToolResult:
        """Read one purchase-order header together with all of its lines, ordered by item number.

        Read-only, exact match only: POL-4471 and POL-NF-4471 are different documents from different
        vendors and neither resolves the other. A cancelled order returns po_status cancelled with its
        cancellation date and still carries every line and ordered quantity, which is how the analyst
        proves a zero row is deliberate.

        Args:
            po_number: Exact PO header number such as POL-4471, POL-4502, POL-NF-4471 or POL-HX-2201;
                not a line key and not a partial match.

        Returns:
            Header object with po_number, vendor_code, vendor_name, order_date, po_status, cancelled_on,
            document_currency, line_count and a lines array of full handoff records; or an error body with
            code not_found on the po_number field.
        """
        if not isinstance(po_number, str) or isinstance(po_number, bool):
            return self._refuse(
                "invalid_request", f"po_number must be a string header key such as POL-4502, got {po_number!r}", "po_number"
            )
        order = self.config.purchase_orders.get(po_number)
        if order is None:
            return self._refuse(
                "not_found",
                f"Purchase order {po_number} not found; use an exact header key such as POL-4471, POL-4502, "
                f"POL-4515 or POL-NF-4471",
                "po_number",
            )
        lines = sorted(
            (line for line in self.config.purchase_order_lines.values() if line.po_number == po_number),
            key=lambda line: line.po_item,
        )
        return {
            "po_number": order.po_number,
            "vendor_code": order.vendor_code,
            "vendor_name": order.vendor_name,
            "order_date": order.order_date,
            "po_status": order.po_status,
            "cancelled_on": order.cancelled_on,
            "document_currency": order.document_currency,
            "line_count": len(lines),
            "lines": [self._line_record(line) for line in lines],
        }


TOOL_CLASS = RebateOrders
