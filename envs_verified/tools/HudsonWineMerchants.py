"""HudsonWineMerchants — wholesale buyer console for account HWM-014.

The environment owns the fixed wholesale-buyer account, the Keuka Crush House
Dry Riesling product reference, the CASE unit reference, unsent purchase-order
drafts, exported purchase-order versions and the order-confirmation versions
received from Keuka Crush House. Registrations, wine, lots, lab evidence and
custody remain peer-owned.
"""

import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from src.utils.decorator import tool

ACCOUNT_ID = "HWM-014"
PRODUCT_CODE = "KCH-DRY-RIESLING"
UNIT_CODE = "CASE"
PO_STATUSES = ("SUBMITTED", "CANCELLED")
CONFIRMATION_STATUSES = ("CONFIRMED", "PARTIAL", "CANCELLED")
DRAFT_KINDS = ("NEW", "CORRECTION", "CANCELLATION")

_DATE_SCHEMA = {"format": "date"}
_DATETIME_SCHEMA = {"format": "date-time"}


# ---------------------------------------------------------------------------
# small validation helpers
# ---------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _calendar_date(value, field: str) -> str:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError(f"{field} must be a YYYY-MM-DD calendar date string")
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a real YYYY-MM-DD calendar date")
    return value


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timezone-aware ISO 8601 instant string")
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field} must be a timezone-aware ISO 8601 instant string")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone offset")
    return parsed


# ---------------------------------------------------------------------------
# reference models
# ---------------------------------------------------------------------------


class Account(BaseModel):
    """Fixed wholesale-buyer account."""

    account_id: str = Field(default=ACCOUNT_ID, description="Exact account identifier HWM-014.")
    name: str = Field(default="Hudson Wine Merchants", description="Account display name.")
    role: Literal["wholesale_buyer"] = Field(default="wholesale_buyer", description="Fixed wholesale-buyer role.")
    currency: Literal["USD"] = Field(default="USD", description="Order currency, fixed USD.")


class ProductReference(BaseModel):
    """Fixed product reference used to validate every purchase-order line."""

    product_code: str = Field(default=PRODUCT_CODE, description="Exact product code KCH-DRY-RIESLING.")
    brand_name: str = Field(default="Keuka Crush House", description="Brand name.")
    product_name: str = Field(default="Dry Riesling", description="Product name.")
    varietal: str = Field(default="Riesling", description="Varietal.")
    appellation: str = Field(default="Finger Lakes", description="Appellation.")
    bottle_size_ml: int = Field(default=750, ge=1, description="Supported bottle size in millilitres.")
    bottles_per_case: int = Field(default=12, ge=1, description="Bottles in one case.")


class UnitReference(BaseModel):
    """Case unit definition used to interpret order quantities."""

    unit_code: Literal["CASE"] = Field(default=UNIT_CODE, description="Unit code CASE.")
    bottles_per_case: int = Field(default=12, ge=1, description="One case equals 12 bottles.")


# ---------------------------------------------------------------------------
# order line models
# ---------------------------------------------------------------------------


class OrderItem(BaseModel):
    """One ordered purchase-order line."""

    product_code: str = Field(default=PRODUCT_CODE, description="Product code; KCH-DRY-RIESLING in this slice.")
    vintage: int = Field(default=2026, ge=1000, le=9999, description="Four-digit vintage year.")
    cases: int = Field(default=1, ge=1, description="Ordered cases; one case is 12 bottles.")
    bottle_size_ml: int = Field(default=750, ge=1, description="Bottle size in millilitres; 750 for the seeded product.")
    case_price_usd: float = Field(default=0.0, ge=0, description="USD case price with at most two decimals.")

    @field_validator("case_price_usd")
    @classmethod
    def _check_price(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("case_price_usd must be a finite USD amount")
        if value < 0:
            raise ValueError("case_price_usd must be non-negative")
        try:
            decimals = Decimal(str(value)).as_tuple().exponent
        except InvalidOperation:
            raise ValueError("case_price_usd must be a USD amount with at most two decimals")
        if decimals < -2:
            raise ValueError("case_price_usd must have at most two decimals")
        return value


class ConfirmationItem(BaseModel):
    """One confirmed line of a received order confirmation."""

    product_code: str = Field(default=PRODUCT_CODE, description="Product code cited by the seller.")
    vintage: int = Field(default=2026, ge=1000, le=9999, description="Four-digit vintage cited by the seller.")
    cases_confirmed: int = Field(default=0, ge=0, description="Cases confirmed; 0 means the line is not confirmed.")


# ---------------------------------------------------------------------------
# domain records
# ---------------------------------------------------------------------------


class PurchaseOrderDraft(BaseModel):
    """Unsent local working copy for a NEW order, a CORRECTION or a CANCELLATION."""

    draft_id: str = Field(default="", description="Generated local draft identifier DRF-YYYY-NNNN.")
    kind: Literal["NEW", "CORRECTION", "CANCELLATION"] = Field(default="NEW", description="Draft kind.")
    po_id: str = Field(default="", description="Purchase-order business identifier the draft would export.")
    base_po_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null for NEW; otherwise the current po_version copied when the draft was prepared.",
    )
    account_id: Literal["HWM-014"] = Field(default=ACCOUNT_ID, description="Fixed wholesale-buyer account HWM-014.")
    items: List[OrderItem] = Field(default_factory=list, description="Order lines; exactly one line in this slice.")
    requested_ship_date: str = Field(
        default="2026-01-01",
        description="America/New_York calendar date YYYY-MM-DD requested by the buyer.",
    )

    @field_validator("requested_ship_date")
    @classmethod
    def _check_requested_ship_date(cls, value: str) -> str:
        return _calendar_date(value, "requested_ship_date")


class PurchaseOrder(BaseModel):
    """One immutable exported purchase-order version."""

    po_id: str = Field(default="", description="Buyer purchase-order business identifier; exact string.")
    po_version: int = Field(default=1, ge=1, description="Version integer starting at 1 for each po_id.")
    previous_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null only on version 1; otherwise the immediately preceding po_version.",
    )
    status: Literal["SUBMITTED", "CANCELLED"] = Field(
        default="SUBMITTED",
        description="SUBMITTED until an exported CANCELLED version makes the order terminal.",
    )
    account_id: Literal["HWM-014"] = Field(default=ACCOUNT_ID, description="Fixed wholesale-buyer account HWM-014.")
    items: List[OrderItem] = Field(default_factory=list, description="Order lines; exactly one line in this slice.")
    requested_ship_date: str = Field(
        default="2026-01-01",
        description="America/New_York calendar date requested by the buyer.",
    )
    submitted_at: str = Field(
        default="2026-09-09T13:00:00+00:00",
        description="Timezone-aware ISO 8601 instant stamped at export.",
    )

    @field_validator("requested_ship_date")
    @classmethod
    def _check_requested_ship_date(cls, value: str) -> str:
        return _calendar_date(value, "requested_ship_date")

    @field_validator("submitted_at")
    @classmethod
    def _check_submitted_at(cls, value: str) -> str:
        _instant(value, "submitted_at")
        return value

    @model_validator(mode="after")
    def _check_chain(self):
        if self.po_version == 1:
            if self.previous_version is not None:
                raise ValueError("previous_version must be null on po_version 1")
        elif self.previous_version != self.po_version - 1:
            raise ValueError(
                f"previous_version must be {self.po_version - 1} on po_version {self.po_version}"
            )
        return self


class OrderConfirmation(BaseModel):
    """One received Keuka Crush House confirmation version, held verbatim."""

    confirmation_id: str = Field(default="", description="Producer-assigned confirmation business identifier.")
    confirmation_version: int = Field(default=1, ge=1, description="Version integer starting at 1 per confirmation_id.")
    previous_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Null only on version 1; otherwise the immediately preceding confirmation_version.",
    )
    po_id: str = Field(default="", description="Local purchase-order business identifier cited by the seller.")
    po_version: int = Field(default=1, ge=1, description="Exported po_version the seller is acknowledging.")
    status: Literal["CONFIRMED", "PARTIAL", "CANCELLED"] = Field(
        default="CONFIRMED",
        description="CONFIRMED, PARTIAL or CANCELLED; CANCELLED is terminal.",
    )
    items: List[ConfirmationItem] = Field(
        default_factory=list,
        description="Confirmed lines; exactly one line in this slice.",
    )
    ship_date: str = Field(
        default="2026-01-01",
        description="America/New_York calendar date committed by the seller.",
    )
    registration_id: Optional[str] = Field(
        default=None,
        description="Opaque producer-cited registration ID; Hudson does not resolve it.",
    )
    registration_decision_id: Optional[str] = Field(
        default=None,
        description="Opaque producer-cited decision ID; Hudson does not resolve it.",
    )
    confirmed_at: str = Field(
        default="2026-09-09T13:00:00+00:00",
        description="Timezone-aware ISO 8601 instant of the seller's confirmation event.",
    )

    @field_validator("ship_date")
    @classmethod
    def _check_ship_date(cls, value: str) -> str:
        return _calendar_date(value, "ship_date")

    @field_validator("confirmed_at")
    @classmethod
    def _check_confirmed_at(cls, value: str) -> str:
        _instant(value, "confirmed_at")
        return value

    @model_validator(mode="after")
    def _check_wire_rules(self):
        if self.confirmation_version == 1:
            if self.previous_version is not None:
                raise ValueError("previous_version must be null on confirmation_version 1")
        elif self.previous_version != self.confirmation_version - 1:
            raise ValueError(
                "previous_version must be "
                f"{self.confirmation_version - 1} on confirmation_version {self.confirmation_version}"
            )
        if (self.registration_id is None) != (self.registration_decision_id is None):
            raise ValueError("registration_id and registration_decision_id must both be set or both be null")
        if self.status in ("CONFIRMED", "PARTIAL") and self.registration_id is None:
            raise ValueError(
                "registration_id and registration_decision_id are required for CONFIRMED and PARTIAL"
            )
        return self


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------


def _default_accounts() -> Dict[str, Account]:
    return {ACCOUNT_ID: Account()}


def _default_products() -> Dict[str, ProductReference]:
    return {PRODUCT_CODE: ProductReference()}


def _default_units() -> Dict[str, UnitReference]:
    return {UNIT_CODE: UnitReference()}


class MainModel(BaseModel):
    """Complete state of the Hudson Wine Merchants buyer console."""

    current_time: str = Field(
        default="2026-09-09T13:00:00+00:00",
        description="Current simulator instant, timezone-aware ISO 8601.",
    )
    draft_seq: int = Field(default=0, ge=0, description="Counter used to allocate local draft identifiers.")
    accounts: Dict[str, Account] = Field(default_factory=_default_accounts, description="Accounts keyed by account_id.")
    products: Dict[str, ProductReference] = Field(
        default_factory=_default_products, description="Product references keyed by product_code."
    )
    units: Dict[str, UnitReference] = Field(default_factory=_default_units, description="Units keyed by unit_code.")
    drafts: Dict[str, PurchaseOrderDraft] = Field(
        default_factory=dict, description="Unsent drafts keyed by draft_id."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict,
        description="Exported purchase-order versions keyed by '<po_id>:<po_version>'.",
    )
    order_confirmations: Dict[str, OrderConfirmation] = Field(
        default_factory=dict,
        description="Received confirmation versions keyed by '<confirmation_id>:<confirmation_version>'.",
    )

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        _instant(value, "current_time")
        return value

    @model_validator(mode="after")
    def _check_keys(self):
        for key, draft in self.drafts.items():
            if key != draft.draft_id:
                raise ValueError(f"drafts key {key!r} must equal the draft_id {draft.draft_id!r}")
        for key, purchase_order in self.purchase_orders.items():
            expected = f"{purchase_order.po_id}:{purchase_order.po_version}"
            if key != expected:
                raise ValueError(f"purchase_orders key {key!r} must equal {expected!r}")
        for key, confirmation in self.order_confirmations.items():
            expected = f"{confirmation.confirmation_id}:{confirmation.confirmation_version}"
            if key != expected:
                raise ValueError(f"order_confirmations key {key!r} must equal {expected!r}")
        return self


AUTHORING_POLICY = {
    "seed": ["/accounts", "/products", "/units"],
    "advance": ["/order_confirmations"],
    "protected": [
        "/draft_seq",
        "/purchase_orders/*/po_id",
        "/purchase_orders/*/po_version",
        "/purchase_orders/*/submitted_at",
        "/order_confirmations/*/confirmation_id",
        "/order_confirmations/*/confirmation_version",
        "/order_confirmations/*/previous_version",
        "/order_confirmations/*/confirmed_at",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Judge domain invariants for authored state. Pure: never mutates its inputs."""
    before_po = before.get("purchase_orders") or {}
    after_po = after.get("purchase_orders") or {}
    before_oc = before.get("order_confirmations") or {}
    after_oc = after.get("order_confirmations") or {}

    for key, row in before_po.items():
        if key not in after_po:
            raise ValueError(
                f"purchase_orders[{key}] was removed; exported purchase-order versions are immutable "
                "history. Export a higher po_version instead."
            )
        if after_po[key] != row:
            raise ValueError(
                f"purchase_orders[{key}] was modified; exported purchase-order versions are immutable. "
                "Export a higher po_version to change the order."
            )
    for key, row in before_oc.items():
        if key not in after_oc:
            raise ValueError(
                f"order_confirmations[{key}] was removed; received confirmation versions are retained "
                "history. Only Keuka Crush House can issue a higher confirmation_version."
            )
        if after_oc[key] != row:
            raise ValueError(
                f"order_confirmations[{key}] was modified; received confirmation versions are held "
                "verbatim. Only Keuka Crush House can issue a higher confirmation_version."
            )

    highest_po: Dict[str, int] = {}
    cancelled_po: Dict[str, int] = {}
    for key, row in after_po.items():
        po_id = row.get("po_id")
        version = row.get("po_version")
        previous = row.get("previous_version")
        if key != f"{po_id}:{version}":
            raise ValueError(f"purchase_orders[{key}] is not keyed as '{po_id}:{version}'.")
        if row.get("account_id") != ACCOUNT_ID:
            raise ValueError(f"purchase_orders[{key}].account_id must be {ACCOUNT_ID}, got {row.get('account_id')!r}.")
        if row.get("status") not in PO_STATUSES:
            raise ValueError(
                f"purchase_orders[{key}].status must be one of {list(PO_STATUSES)}, got {row.get('status')!r}."
            )
        if version == 1:
            if previous is not None:
                raise ValueError(f"purchase_orders[{key}].previous_version must be null on po_version 1.")
        else:
            if previous != version - 1:
                raise ValueError(
                    f"purchase_orders[{key}].previous_version must be {version - 1}, got {previous!r}."
                )
            if f"{po_id}:{previous}" not in after_po:
                raise ValueError(
                    f"purchase_orders[{key}].previous_version {previous} has no stored predecessor "
                    f"{po_id}:{previous}."
                )
        if len(row.get("items") or []) != 1:
            raise ValueError(f"purchase_orders[{key}].items must contain exactly one order line in this slice.")
        highest_po[po_id] = max(highest_po.get(po_id, 0), version)
        if row.get("status") == "CANCELLED":
            cancelled_po[po_id] = max(cancelled_po.get(po_id, 0), version)
    for po_id, version in cancelled_po.items():
        if highest_po.get(po_id, 0) > version:
            raise ValueError(
                f"purchase_orders[{po_id}:{highest_po[po_id]}] exists after terminal CANCELLED version "
                f"{version}; no higher po_version may follow a CANCELLED order."
            )

    chains: Dict[str, List[dict]] = {}
    for key, row in after_oc.items():
        confirmation_id = row.get("confirmation_id")
        version = row.get("confirmation_version")
        if key != f"{confirmation_id}:{version}":
            raise ValueError(f"order_confirmations[{key}] is not keyed as '{confirmation_id}:{version}'.")
        chains.setdefault(confirmation_id, []).append(row)
    for confirmation_id, rows in chains.items():
        rows.sort(key=lambda item: item["confirmation_version"])
        for position, row in enumerate(rows):
            version = row["confirmation_version"]
            key = f"{confirmation_id}:{version}"
            if version != position + 1:
                raise ValueError(
                    f"order_confirmations[{key}] is not consecutive; a confirmation_id publishes versions "
                    f"1..n, so version {position + 1} is missing."
                )
            previous = row.get("previous_version")
            if version == 1:
                if previous is not None:
                    raise ValueError(f"order_confirmations[{key}].previous_version must be null on version 1.")
            else:
                if previous != version - 1:
                    raise ValueError(
                        f"order_confirmations[{key}].previous_version must be {version - 1}, got {previous!r}."
                    )
                if rows[position - 1].get("status") == "CANCELLED":
                    raise ValueError(
                        f"order_confirmations[{key}] extends terminal CANCELLED version {version - 1}; "
                        "CANCELLED is terminal."
                    )
            if row.get("po_id") != rows[0].get("po_id"):
                raise ValueError(
                    f"order_confirmations[{key}].po_id must stay {rows[0].get('po_id')!r} for this "
                    f"confirmation_id, got {row.get('po_id')!r}."
                )
            purchase_order = after_po.get(f"{row.get('po_id')}:{row.get('po_version')}")
            if purchase_order is None:
                raise ValueError(
                    f"order_confirmations[{key}].po_version {row.get('po_version')} is not an exported "
                    f"version of {row.get('po_id')!r}."
                )
            lines = row.get("items") or []
            ordered = purchase_order.get("items") or []
            if len(lines) != 1 or len(ordered) != 1:
                raise ValueError(
                    f"order_confirmations[{key}].items must contain exactly one line matching the single-line "
                    f"purchase order {row.get('po_id')}:{row.get('po_version')}."
                )
            line = lines[0]
            if (line.get("product_code"), line.get("vintage")) != (
                ordered[0].get("product_code"),
                ordered[0].get("vintage"),
            ):
                raise ValueError(
                    f"order_confirmations[{key}].items[0] must match the ordered line "
                    f"(product_code={ordered[0].get('product_code')!r}, vintage={ordered[0].get('vintage')!r})."
                )
            confirmed_cases = line.get("cases_confirmed")
            ordered_cases = ordered[0].get("cases")
            if not _is_int(confirmed_cases) or not (0 <= confirmed_cases <= ordered_cases):
                raise ValueError(
                    f"order_confirmations[{key}].items[0].cases_confirmed must be an integer 0 through "
                    f"{ordered_cases}, got {confirmed_cases!r}."
                )
            status = row.get("status")
            if status not in CONFIRMATION_STATUSES:
                raise ValueError(
                    f"order_confirmations[{key}].status must be one of {list(CONFIRMATION_STATUSES)}, "
                    f"got {status!r}."
                )
            if status == "CONFIRMED" and confirmed_cases != ordered_cases:
                raise ValueError(
                    f"order_confirmations[{key}].items[0].cases_confirmed must be {ordered_cases} for "
                    f"CONFIRMED, got {confirmed_cases}."
                )
            if status == "PARTIAL" and not (0 < confirmed_cases < ordered_cases):
                raise ValueError(
                    f"order_confirmations[{key}].items[0].cases_confirmed must be between 1 and "
                    f"{ordered_cases - 1} for PARTIAL, got {confirmed_cases}."
                )
            if status == "CANCELLED" and confirmed_cases != 0:
                raise ValueError(
                    f"order_confirmations[{key}].items[0].cases_confirmed must be 0 for CANCELLED, "
                    f"got {confirmed_cases}."
                )
            registration = row.get("registration_id")
            decision = row.get("registration_decision_id")
            if (registration is None) != (decision is None):
                raise ValueError(
                    f"order_confirmations[{key}] must set both registration_id and registration_decision_id "
                    "or leave both null."
                )
            if status in ("CONFIRMED", "PARTIAL") and registration is None:
                raise ValueError(
                    f"order_confirmations[{key}] with status {status} requires registration_id and "
                    "registration_decision_id."
                )
            try:
                confirmed_at = _instant(row.get("confirmed_at"), "confirmed_at")
            except ValueError as exc:
                raise ValueError(f"order_confirmations[{key}].{exc}")
            try:
                submitted_at = _instant(purchase_order.get("submitted_at"), "submitted_at")
            except ValueError as exc:
                raise ValueError(f"purchase_orders[{row.get('po_id')}:{row.get('po_version')}].{exc}")
            if confirmed_at < submitted_at:
                raise ValueError(
                    f"order_confirmations[{key}].confirmed_at {row.get('confirmed_at')!r} precedes the cited "
                    f"po_version submitted_at {purchase_order.get('submitted_at')!r}."
                )

    exported_ids = set(highest_po)
    for key, draft in (after.get("drafts") or {}).items():
        if key != draft.get("draft_id"):
            raise ValueError(f"drafts[{key}] is not keyed by its draft_id {draft.get('draft_id')!r}.")
        if draft.get("account_id") != ACCOUNT_ID:
            raise ValueError(f"drafts[{key}].account_id must be {ACCOUNT_ID}, got {draft.get('account_id')!r}.")
        kind = draft.get("kind")
        if kind not in DRAFT_KINDS:
            raise ValueError(f"drafts[{key}].kind must be one of {list(DRAFT_KINDS)}, got {kind!r}.")
        if kind == "NEW":
            if draft.get("base_po_version") is not None:
                raise ValueError(f"drafts[{key}].base_po_version must be null for a NEW draft.")
            if draft.get("po_id") in exported_ids:
                raise ValueError(
                    f"drafts[{key}].po_id {draft.get('po_id')!r} already exists as an exported purchase order; "
                    "use prepare_purchase_order_correction for a higher version."
                )
        else:
            base = draft.get("base_po_version")
            if not _is_int(base):
                raise ValueError(f"drafts[{key}].base_po_version must be an integer for a {kind} draft.")
            if f"{draft.get('po_id')}:{base}" not in after_po:
                raise ValueError(
                    f"drafts[{key}].base_po_version {base} has no stored purchase-order version "
                    f"{draft.get('po_id')}:{base}."
                )
        if len(draft.get("items") or []) != 1:
            raise ValueError(f"drafts[{key}].items must contain exactly one order line in this slice.")
    _ = mode


DATABASE_SCHEMA = [
    Account,
    ProductReference,
    UnitReference,
    OrderItem,
    ConfirmationItem,
    PurchaseOrderDraft,
    PurchaseOrder,
    OrderConfirmation,
    MainModel,
]


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class HudsonWineMerchants:
    """Wholesale buyer console for Hudson Wine Merchants account HWM-014."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _current_po_versions(self) -> Dict[str, PurchaseOrder]:
        latest: Dict[str, PurchaseOrder] = {}
        for purchase_order in self.config.purchase_orders.values():
            current = latest.get(purchase_order.po_id)
            if current is None or purchase_order.po_version > current.po_version:
                latest[purchase_order.po_id] = purchase_order
        return latest

    def _confirmation_versions(self, confirmation_id: str) -> List[OrderConfirmation]:
        return sorted(
            (
                row
                for row in self.config.order_confirmations.values()
                if row.confirmation_id == confirmation_id
            ),
            key=lambda row: row.confirmation_version,
        )

    def _next_draft_id(self):
        year = _instant(self.config.current_time, "current_time").year
        sequence = self.config.draft_seq
        taken = set(self.config.drafts)
        while True:
            sequence += 1
            candidate = f"DRF-{year}-{sequence:04d}"
            if candidate not in taken:
                return candidate, sequence

    def _parse_order_items(self, items, field: str = "items"):
        if not isinstance(items, list):
            return None, _error("invalid_argument", f"{field} must be an array of order-line objects.", field)
        if len(items) != 1:
            return None, _error(
                "invalid_argument",
                f"{field} must contain exactly one order line in this slice; received {len(items)}.",
                field,
            )
        allowed = ["product_code", "vintage", "cases", "bottle_size_ml", "case_price_usd"]
        parsed: List[OrderItem] = []
        for index, raw in enumerate(items):
            prefix = f"{field}[{index}]"
            if not isinstance(raw, dict):
                return None, _error(
                    "invalid_argument",
                    f"{prefix} must be an object with keys {allowed}.",
                    prefix,
                )
            missing = [key for key in allowed if key not in raw]
            if missing:
                return None, _error("invalid_argument", f"{prefix} is missing required keys {missing}.", prefix)
            unexpected = sorted(str(key) for key in raw if key not in allowed)
            if unexpected:
                return None, _error(
                    "invalid_argument",
                    f"{prefix} has unsupported keys {unexpected}; accepted keys are {allowed}.",
                    prefix,
                )
            product_code = raw["product_code"]
            if not isinstance(product_code, str) or product_code not in self.config.products:
                return None, _error(
                    "unknown_product",
                    f"{prefix}.product_code must be one of {sorted(self.config.products)}; "
                    f"received {product_code!r}.",
                    f"{prefix}.product_code",
                )
            product = self.config.products[product_code]
            vintage = raw["vintage"]
            if not _is_int(vintage) or not (1000 <= vintage <= 9999):
                return None, _error(
                    "invalid_argument",
                    f"{prefix}.vintage must be a four-digit integer such as 2026; received {vintage!r}.",
                    f"{prefix}.vintage",
                )
            cases = raw["cases"]
            if not _is_int(cases) or cases < 1:
                return None, _error(
                    "invalid_argument",
                    f"{prefix}.cases must be an integer of at least 1; received {cases!r}.",
                    f"{prefix}.cases",
                )
            bottle_size_ml = raw["bottle_size_ml"]
            if not _is_int(bottle_size_ml):
                return None, _error(
                    "invalid_argument",
                    f"{prefix}.bottle_size_ml must be an integer such as 750; received {bottle_size_ml!r}.",
                    f"{prefix}.bottle_size_ml",
                )
            if bottle_size_ml != product.bottle_size_ml:
                return None, _error(
                    "invalid_bottle_size",
                    f"{prefix}.bottle_size_ml must be {product.bottle_size_ml} for {product_code}; "
                    f"received {bottle_size_ml!r}.",
                    f"{prefix}.bottle_size_ml",
                )
            price = raw["case_price_usd"]
            if isinstance(price, bool) or not isinstance(price, (int, float)):
                return None, _error(
                    "invalid_argument",
                    f"{prefix}.case_price_usd must be a USD number with at most two decimals; "
                    f"received {price!r}.",
                    f"{prefix}.case_price_usd",
                )
            price_value = float(price)
            if not math.isfinite(price_value) or price_value < 0:
                return None, _error(
                    "invalid_argument",
                    f"{prefix}.case_price_usd must be a finite non-negative USD amount; received {price!r}.",
                    f"{prefix}.case_price_usd",
                )
            try:
                item = OrderItem(
                    product_code=product_code,
                    vintage=vintage,
                    cases=cases,
                    bottle_size_ml=bottle_size_ml,
                    case_price_usd=price_value,
                )
            except ValidationError as exc:
                return None, _error(
                    "invalid_argument",
                    f"{prefix} is not a valid order line: {exc.errors()[0].get('msg')}",
                    prefix,
                )
            parsed.append(item)
        return parsed, None

    def _duplicate_po_id(self, po_id: str, ignore_draft: Optional[str] = None) -> bool:
        for purchase_order in self.config.purchase_orders.values():
            if purchase_order.po_id == po_id:
                return True
        for draft in self.config.drafts.values():
            if draft.po_id == po_id and draft.draft_id != ignore_draft:
                return True
        return False

    # -- reference discovery ------------------------------------------------

    @tool
    def list_reference_data(self) -> dict:
        """Return the fixed account, product and case-unit reference rows.

        These rows are seeded at opening and never change. Use HWM-014, KCH-DRY-RIESLING and the
        750 ml bottle size with 12 bottles per case when drafting a purchase order.

        Returns:
            A dict with accounts, products and units lists holding account HWM-014, product
            KCH-DRY-RIESLING and unit CASE, one row each.
        """
        return {
            "accounts": [self.config.accounts[key].model_dump() for key in sorted(self.config.accounts)],
            "products": [self.config.products[key].model_dump() for key in sorted(self.config.products)],
            "units": [self.config.units[key].model_dump() for key in sorted(self.config.units)],
        }

    # -- drafting -----------------------------------------------------------

    @tool
    def create_purchase_order_draft(
        self,
        po_id: str,
        items: list,
        requested_ship_date: Annotated[str, Field(json_schema_extra=_DATE_SCHEMA)],
    ) -> dict:
        """Create an unsent NEW purchase-order draft for account HWM-014.

        The draft is invisible to Keuka Crush House and consumes no po_version until exported. po_id
        must be unused by any exported order or unsent draft. items holds exactly one line with
        product_code KCH-DRY-RIESLING, a four-digit vintage, at least one case, bottle_size_ml 750
        and a non-negative case_price_usd with at most two decimals. requested_ship_date is an
        America/New_York calendar date YYYY-MM-DD and is a request only.

        Args:
            po_id: Buyer purchase-order number; exact string, unique across orders and drafts.
            items: Array holding one order-line object with product_code, vintage, cases,
                bottle_size_ml and case_price_usd.
            requested_ship_date: Requested ship date as an America/New_York YYYY-MM-DD date.

        Returns:
            The stored draft object with draft_id (DRF-YYYY-NNNN), kind NEW, po_id, base_po_version
            null, account_id, items and requested_ship_date; feed draft_id to export_purchase_order.
        """
        if not isinstance(po_id, str) or not po_id:
            return _error("invalid_argument", "po_id must be a non-empty exact string.", "po_id")
        if self._duplicate_po_id(po_id):
            return _error(
                "duplicate_po_id",
                f"po_id {po_id!r} is already used by an exported purchase order or an unsent draft.",
                "po_id",
            )
        parsed, failure = self._parse_order_items(items)
        if failure is not None:
            return failure
        try:
            ship_date = _calendar_date(requested_ship_date, "requested_ship_date")
        except ValueError as exc:
            return _error("invalid_argument", f"{exc}.", "requested_ship_date")
        draft_id, sequence = self._next_draft_id()
        draft = PurchaseOrderDraft(
            draft_id=draft_id,
            kind="NEW",
            po_id=po_id,
            base_po_version=None,
            account_id=ACCOUNT_ID,
            items=parsed,
            requested_ship_date=ship_date,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.drafts[draft_id] = draft
        candidate.draft_seq = sequence
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated.drafts[draft_id].model_dump()

    @tool
    def update_purchase_order_draft(
        self,
        draft_id: str,
        po_id: Optional[str] = None,
        items: Optional[list] = None,
        requested_ship_date: Optional[Annotated[str, Field(json_schema_extra=_DATE_SCHEMA)]] = None,
    ) -> dict:
        """Edit an unsent draft and revalidate the complete resulting order.

        NEW drafts may change po_id, items or requested_ship_date; CORRECTION drafts may change items
        or requested_ship_date but not po_id; CANCELLATION drafts accept no change to identity,
        items or requested_ship_date. Omitted arguments keep their current value. Nothing reaches
        Keuka Crush House until export_purchase_order runs.

        Args:
            draft_id: Draft identifier from create_purchase_order_draft or list_purchase_order_drafts.
            po_id: Replacement po_id for a NEW draft only; must stay unique across orders and drafts.
            items: Replacement complete one-line items array with product_code, vintage, cases,
                bottle_size_ml and case_price_usd.
            requested_ship_date: Replacement America/New_York YYYY-MM-DD requested ship date.

        Returns:
            The updated draft object with draft_id, kind, po_id, base_po_version, account_id, items
            and requested_ship_date.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
            return _error("not_found", f"draft_id {draft_id!r} does not exist.", "draft_id")
        draft = self.config.drafts[draft_id]
        new_po_id = draft.po_id
        new_items = draft.items
        new_ship_date = draft.requested_ship_date
        if po_id is not None:
            if not isinstance(po_id, str) or not po_id:
                return _error("invalid_argument", "po_id must be a non-empty exact string.", "po_id")
            if po_id != draft.po_id:
                if draft.kind != "NEW":
                    return _error(
                        "immutable_identity",
                        f"a {draft.kind} draft must keep po_id {draft.po_id!r}; cancel the exported order "
                        "and create a new po_id instead.",
                        "po_id",
                    )
                if self._duplicate_po_id(po_id, ignore_draft=draft_id):
                    return _error(
                        "duplicate_po_id",
                        f"po_id {po_id!r} is already used by an exported purchase order or an unsent draft.",
                        "po_id",
                    )
                new_po_id = po_id
        if items is not None:
            parsed, failure = self._parse_order_items(items)
            if failure is not None:
                return failure
            if draft.kind == "CANCELLATION" and parsed != draft.items:
                return _error(
                    "immutable_commercial_terms",
                    "a CANCELLATION draft repeats the current order's items; export it or discard it instead.",
                    "items",
                )
            new_items = parsed
        if requested_ship_date is not None:
            try:
                ship_date = _calendar_date(requested_ship_date, "requested_ship_date")
            except ValueError as exc:
                return _error("invalid_argument", f"{exc}.", "requested_ship_date")
            if draft.kind == "CANCELLATION" and ship_date != draft.requested_ship_date:
                return _error(
                    "immutable_commercial_terms",
                    "a CANCELLATION draft repeats the current order's requested_ship_date; "
                    "export it or discard it instead.",
                    "requested_ship_date",
                )
            new_ship_date = ship_date
        updated = PurchaseOrderDraft(
            draft_id=draft.draft_id,
            kind=draft.kind,
            po_id=new_po_id,
            base_po_version=draft.base_po_version,
            account_id=draft.account_id,
            items=new_items,
            requested_ship_date=new_ship_date,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.drafts[draft_id] = updated
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated.drafts[draft_id].model_dump()

    @tool
    def discard_purchase_order_draft(self, draft_id: str) -> dict:
        """Delete an unsent draft without any peer effect or version consumption.

        Args:
            draft_id: Draft identifier from create_purchase_order_draft or list_purchase_order_drafts.

        Returns:
            A dict with the discarded draft_id and discarded true. Keuka Crush House sees no change
            and no po_version was consumed.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
            return _error("not_found", f"draft_id {draft_id!r} does not exist.", "draft_id")
        candidate = self.config.model_copy(deep=True)
        del candidate.drafts[draft_id]
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return {"draft_id": draft_id, "discarded": True}

    @tool
    def prepare_purchase_order_correction(self, po_id: str) -> dict:
        """Start a higher purchase-order version from the current SUBMITTED order.

        Copies account_id, items and requested_ship_date into a CORRECTION draft whose
        base_po_version is the current highest po_version. The draft is invisible until exported;
        if another export makes its base stale the draft can only be discarded.

        Args:
            po_id: Existing purchase-order business ID with a current SUBMITTED version; discover it
                through list_purchase_orders.

        Returns:
            The CORRECTION draft object with draft_id, kind CORRECTION, po_id, base_po_version,
            account_id, items and requested_ship_date; edit it with update_purchase_order_draft.
        """
        if not isinstance(po_id, str):
            return _error("invalid_argument", "po_id must be an exact string.", "po_id")
        current = self._current_po_versions().get(po_id)
        if current is None:
            return _error(
                "not_found",
                f"no exported purchase order with po_id {po_id!r} exists; create and export a NEW draft first.",
                "po_id",
            )
        if current.status == "CANCELLED":
            return _error(
                "terminal_order",
                f"purchase order {po_id!r} is CANCELLED at po_version {current.po_version} and cannot be "
                "corrected; create a new po_id instead.",
                "po_id",
            )
        draft_id, sequence = self._next_draft_id()
        draft = PurchaseOrderDraft(
            draft_id=draft_id,
            kind="CORRECTION",
            po_id=po_id,
            base_po_version=current.po_version,
            account_id=ACCOUNT_ID,
            items=[OrderItem(**item.model_dump()) for item in current.items],
            requested_ship_date=current.requested_ship_date,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.drafts[draft_id] = draft
        candidate.draft_seq = sequence
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated.drafts[draft_id].model_dump()

    @tool
    def prepare_purchase_order_cancellation(self, po_id: str) -> dict:
        """Start a terminal CANCELLED purchase-order version from the current SUBMITTED order.

        Copies account_id, items and requested_ship_date into a CANCELLATION draft whose
        base_po_version is the current highest po_version. Only export_purchase_order makes the
        cancellation visible to Keuka Crush House, after which the order is terminal.

        Args:
            po_id: Existing purchase-order business ID with a current SUBMITTED version; discover it
                through list_purchase_orders.

        Returns:
            The CANCELLATION draft object with draft_id, kind CANCELLATION, po_id, base_po_version,
            account_id, items and requested_ship_date; export it to make the order terminal.
        """
        if not isinstance(po_id, str):
            return _error("invalid_argument", "po_id must be an exact string.", "po_id")
        current = self._current_po_versions().get(po_id)
        if current is None:
            return _error(
                "not_found",
                f"no exported purchase order with po_id {po_id!r} exists; create and export a NEW draft first.",
                "po_id",
            )
        if current.status == "CANCELLED":
            return _error(
                "terminal_order",
                f"purchase order {po_id!r} is already CANCELLED at po_version {current.po_version}.",
                "po_id",
            )
        draft_id, sequence = self._next_draft_id()
        draft = PurchaseOrderDraft(
            draft_id=draft_id,
            kind="CANCELLATION",
            po_id=po_id,
            base_po_version=current.po_version,
            account_id=ACCOUNT_ID,
            items=[OrderItem(**item.model_dump()) for item in current.items],
            requested_ship_date=current.requested_ship_date,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.drafts[draft_id] = draft
        candidate.draft_seq = sequence
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated.drafts[draft_id].model_dump()

    @tool
    def list_purchase_order_drafts(
        self,
        kind: Optional[Literal["NEW", "CORRECTION", "CANCELLATION"]] = None,
        po_id: Optional[str] = None,
    ) -> dict:
        """List unsent drafts so the operator can find a draft_id and inspect its content.

        Neither filter writes state; drafts stay invisible to Keuka Crush House.

        Args:
            kind: Optional exact draft kind filter: NEW, CORRECTION or CANCELLATION.
            po_id: Optional exact purchase-order business ID filter.

        Returns:
            A dict with a drafts list sorted by draft_id, each row holding draft_id, kind, po_id,
            base_po_version, account_id, items and requested_ship_date.
        """
        if kind is not None and kind not in DRAFT_KINDS:
            return _error(
                "invalid_argument",
                f"kind must be one of {list(DRAFT_KINDS)}; received {kind!r}.",
                "kind",
            )
        if po_id is not None and not isinstance(po_id, str):
            return _error("invalid_argument", "po_id must be an exact string.", "po_id")
        rows = []
        for key in sorted(self.config.drafts):
            draft = self.config.drafts[key]
            if kind is not None and draft.kind != kind:
                continue
            if po_id is not None and draft.po_id != po_id:
                continue
            rows.append(draft.model_dump())
        return {"drafts": rows}

    # -- export -------------------------------------------------------------

    @tool
    def export_purchase_order(self, draft_id: str) -> dict:
        """Export a draft as the Hudson to Keuka Crush House purchase-order handoff.

        A NEW draft becomes po_version 1 with previous_version null and status SUBMITTED. A
        CORRECTION becomes the next version with status SUBMITTED; a CANCELLATION becomes the next
        version with status CANCELLED, which is terminal. The base must still be the current
        SUBMITTED version. submitted_at is stamped with the simulator's current instant. The draft
        is consumed on success.

        Args:
            draft_id: Unsent draft identifier from create_purchase_order_draft,
                prepare_purchase_order_correction, prepare_purchase_order_cancellation or
                list_purchase_order_drafts.

        Returns:
            The exported purchase_order wire object with po_id, po_version, previous_version,
            status, account_id, items, requested_ship_date and submitted_at.
        """
        if not isinstance(draft_id, str) or draft_id not in self.config.drafts:
            return _error("not_found", f"draft_id {draft_id!r} does not exist.", "draft_id")
        draft = self.config.drafts[draft_id]
        current = self._current_po_versions().get(draft.po_id)
        if draft.kind == "NEW":
            if current is not None:
                return _error(
                    "po_id_conflict",
                    f"po_id {draft.po_id!r} already exists as an exported purchase order; use "
                    "prepare_purchase_order_correction for a higher version.",
                    "draft_id",
                )
            version = 1
            previous_version = None
            status = "SUBMITTED"
            items = [OrderItem(**item.model_dump()) for item in draft.items]
            ship_date = draft.requested_ship_date
        else:
            if current is None:
                return _error(
                    "not_found",
                    f"no exported purchase order with po_id {draft.po_id!r} exists for this {draft.kind} draft.",
                    "draft_id",
                )
            if current.status == "CANCELLED":
                return _error(
                    "terminal_order",
                    f"purchase order {draft.po_id!r} is CANCELLED at po_version {current.po_version}; "
                    "no higher version may be exported.",
                    "draft_id",
                )
            if draft.base_po_version != current.po_version:
                return _error(
                    "stale_base",
                    f"draft {draft_id!r} is based on po_version {draft.base_po_version!r} but the current "
                    f"version of {draft.po_id!r} is {current.po_version}; discard it and prepare a new draft.",
                    "draft_id",
                )
            version = current.po_version + 1
            previous_version = current.po_version
            if draft.kind == "CORRECTION":
                status = "SUBMITTED"
                items = [OrderItem(**item.model_dump()) for item in draft.items]
                ship_date = draft.requested_ship_date
            else:
                status = "CANCELLED"
                items = [OrderItem(**item.model_dump()) for item in current.items]
                ship_date = current.requested_ship_date
        purchase_order = PurchaseOrder(
            po_id=draft.po_id,
            po_version=version,
            previous_version=previous_version,
            status=status,
            account_id=ACCOUNT_ID,
            items=items,
            requested_ship_date=ship_date,
            submitted_at=self.config.current_time,
        )
        key = f"{purchase_order.po_id}:{purchase_order.po_version}"
        candidate = self.config.model_copy(deep=True)
        candidate.purchase_orders[key] = purchase_order
        del candidate.drafts[draft_id]
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated.purchase_orders[key].model_dump()

    # -- purchase-order readback -------------------------------------------

    @tool
    def list_purchase_orders(
        self,
        po_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Read back exported purchase-order versions with a computed current marker.

        current_only restricts the result to the highest po_version of each po_id before the exact
        po_id and status filters are applied. Nothing is written.

        Args:
            po_id: Optional exact purchase-order business ID filter.
            status: Optional status filter: SUBMITTED or CANCELLED.
            current_only: When true, return only the highest po_version of each po_id.

        Returns:
            A dict with a purchase_orders list sorted by po_id and po_version; each row carries the
            full wire record plus is_current, true only for the highest po_version of that po_id.
        """
        if po_id is not None and not isinstance(po_id, str):
            return _error("invalid_argument", "po_id must be an exact string.", "po_id")
        if status is not None and status not in PO_STATUSES:
            return _error(
                "invalid_argument",
                f"status must be one of {list(PO_STATUSES)}; received {status!r}.",
                "status",
            )
        if not isinstance(current_only, bool):
            return _error("invalid_argument", "current_only must be a boolean.", "current_only")
        latest = self._current_po_versions()
        rows = []
        for purchase_order in sorted(
            self.config.purchase_orders.values(), key=lambda row: (row.po_id, row.po_version)
        ):
            is_current = latest[purchase_order.po_id].po_version == purchase_order.po_version
            if current_only and not is_current:
                continue
            if po_id is not None and purchase_order.po_id != po_id:
                continue
            if status is not None and purchase_order.status != status:
                continue
            row = purchase_order.model_dump()
            row["is_current"] = is_current
            rows.append(row)
        return {"purchase_orders": rows}

    # -- confirmation import ------------------------------------------------

    @tool
    def import_order_confirmation(
        self,
        confirmation_id: str,
        confirmation_version: int,
        previous_version: Optional[int],
        po_id: str,
        po_version: int,
        status: Literal["CONFIRMED", "PARTIAL", "CANCELLED"],
        items: list,
        ship_date: Annotated[str, Field(json_schema_extra=_DATE_SCHEMA)],
        registration_id: Optional[str],
        registration_decision_id: Optional[str],
        confirmed_at: Annotated[str, Field(json_schema_extra=_DATETIME_SCHEMA)],
    ) -> dict:
        """Receive a Keuka Crush House order-confirmation version and append it verbatim.

        The cited po_id must exist locally and po_version must be one of its exported versions. A new
        confirmation_id starts at confirmation_version 1 with previous_version null; a later version
        must be the current highest version plus one and must keep the same po_id. items holds
        exactly one line matching the ordered line by product_code and vintage, with cases_confirmed
        an integer 0 through the ordered cases: CONFIRMED needs the full quantity, PARTIAL a positive
        reduced quantity, CANCELLED zero. registration_id and registration_decision_id are both
        required for CONFIRMED and PARTIAL and are both null or both set for CANCELLED; they stay
        opaque and are never resolved locally. confirmed_at is a timezone-aware instant that must not
        precede the cited po_version's submitted_at nor follow the simulator's current time. An exact
        duplicate confirmation_id plus confirmation_version is refused without a write.

        Args:
            confirmation_id: Producer-assigned exact confirmation ID; an unseen value starts a chain.
            confirmation_version: Version integer at least 1; 1 for a new confirmation_id, otherwise
                the current highest version plus one.
            previous_version: Null only on version 1; otherwise the immediately preceding
                confirmation_version of the same confirmation_id.
            po_id: Existing local purchase-order business ID cited by the confirmation.
            po_version: Exported po_version of that purchase order that the seller acknowledges.
            status: CONFIRMED, PARTIAL or CANCELLED; CANCELLED is terminal.
            items: Array holding one line with product_code, vintage and cases_confirmed.
            ship_date: Seller-committed America/New_York YYYY-MM-DD ship date.
            registration_id: Opaque producer-cited registration ID, or null for a CANCELLED version.
            registration_decision_id: Opaque producer-cited decision ID, or null for a CANCELLED version.
            confirmed_at: Timezone-aware ISO 8601 instant of the seller's confirmation event.

        Returns:
            The stored order_confirmation wire object with confirmation_id, confirmation_version,
            previous_version, po_id, po_version, status, items, ship_date, registration_id,
            registration_decision_id and confirmed_at.
        """
        if not isinstance(confirmation_id, str) or not confirmation_id:
            return _error("invalid_argument", "confirmation_id must be a non-empty exact string.", "confirmation_id")
        if not _is_int(confirmation_version) or confirmation_version < 1:
            return _error(
                "invalid_argument",
                f"confirmation_version must be an integer of at least 1; received {confirmation_version!r}.",
                "confirmation_version",
            )
        if previous_version is not None and (not _is_int(previous_version) or previous_version < 1):
            return _error(
                "invalid_argument",
                f"previous_version must be null or an integer of at least 1; received {previous_version!r}.",
                "previous_version",
            )
        if not isinstance(po_id, str) or not po_id:
            return _error("invalid_argument", "po_id must be a non-empty exact string.", "po_id")
        if not _is_int(po_version) or po_version < 1:
            return _error(
                "invalid_argument",
                f"po_version must be an integer of at least 1; received {po_version!r}.",
                "po_version",
            )
        if not isinstance(status, str) or status not in CONFIRMATION_STATUSES:
            return _error(
                "invalid_argument",
                f"status must be one of {list(CONFIRMATION_STATUSES)}; received {status!r}.",
                "status",
            )
        try:
            ship_date_value = _calendar_date(ship_date, "ship_date")
        except ValueError as exc:
            return _error("invalid_argument", f"{exc}.", "ship_date")
        try:
            confirmed_instant = _instant(confirmed_at, "confirmed_at")
        except ValueError as exc:
            return _error("invalid_argument", f"{exc}.", "confirmed_at")
        for name, value in (
            ("registration_id", registration_id),
            ("registration_decision_id", registration_decision_id),
        ):
            if value is not None and (not isinstance(value, str) or not value):
                return _error(
                    "invalid_argument",
                    f"{name} must be null or a non-empty exact string; received {value!r}.",
                    name,
                )
        if (registration_id is None) != (registration_decision_id is None):
            return _error(
                "invalid_registration_pair",
                "registration_id and registration_decision_id must both be set or both be null.",
                "registration_id",
            )
        if status in ("CONFIRMED", "PARTIAL") and registration_id is None:
            return _error(
                "missing_registration",
                f"status {status} requires both registration_id and registration_decision_id.",
                "registration_id",
            )

        purchase_order = self.config.purchase_orders.get(f"{po_id}:{po_version}")
        if purchase_order is None:
            if po_id not in {row.po_id for row in self.config.purchase_orders.values()}:
                return _error(
                    "unknown_po",
                    f"po_id {po_id!r} does not exist locally; import a confirmation only for an exported "
                    "purchase order.",
                    "po_id",
                )
            versions = sorted(
                row.po_version for row in self.config.purchase_orders.values() if row.po_id == po_id
            )
            return _error(
                "unknown_po_version",
                f"po_version {po_version} is not an exported version of {po_id!r}; exported versions are "
                f"{versions}.",
                "po_version",
            )

        existing = self._confirmation_versions(confirmation_id)
        if any(row.confirmation_version == confirmation_version for row in existing):
            return _error(
                "duplicate_record",
                f"confirmation_id {confirmation_id!r} confirmation_version {confirmation_version} already exist.",
                "confirmation_version",
            )
        if existing:
            current = existing[-1]
            if current.po_id != po_id:
                return _error(
                    "immutable_identity",
                    f"po_id cannot change within confirmation_id {confirmation_id!r}; expected "
                    f"{current.po_id!r}, received {po_id!r}.",
                    "po_id",
                )
            if current.status == "CANCELLED":
                return _error(
                    "terminal_confirmation",
                    f"confirmation_id {confirmation_id!r} is CANCELLED at confirmation_version "
                    f"{current.confirmation_version}; CANCELLED is terminal.",
                    "confirmation_version",
                )
            expected_version = current.confirmation_version + 1
            if confirmation_version != expected_version:
                return _error(
                    "invalid_version",
                    f"confirmation_version must be {expected_version} for confirmation_id "
                    f"{confirmation_id!r}; received {confirmation_version}.",
                    "confirmation_version",
                )
            if previous_version != current.confirmation_version:
                return _error(
                    "invalid_previous_version",
                    f"previous_version must be {current.confirmation_version} for confirmation_id "
                    f"{confirmation_id!r}; received {previous_version!r}.",
                    "previous_version",
                )
        else:
            if confirmation_version != 1:
                return _error(
                    "invalid_version",
                    f"confirmation_id {confirmation_id!r} has no stored predecessor; the first received "
                    "version must be confirmation_version 1.",
                    "confirmation_version",
                )
            if previous_version is not None:
                return _error(
                    "invalid_previous_version",
                    f"previous_version must be null on confirmation_version 1; received {previous_version!r}.",
                    "previous_version",
                )

        if not isinstance(items, list) or len(items) != 1:
            return _error(
                "invalid_argument",
                f"items must contain exactly one confirmation line in this slice; received "
                f"{len(items) if isinstance(items, list) else type(items).__name__}.",
                "items",
            )
        raw_line = items[0]
        allowed = ["product_code", "vintage", "cases_confirmed"]
        if not isinstance(raw_line, dict):
            return _error("invalid_argument", f"items[0] must be an object with keys {allowed}.", "items[0]")
        missing = [key for key in allowed if key not in raw_line]
        if missing:
            return _error("invalid_argument", f"items[0] is missing required keys {missing}.", "items[0]")
        unexpected = sorted(str(key) for key in raw_line if key not in allowed)
        if unexpected:
            return _error(
                "invalid_argument",
                f"items[0] has unsupported keys {unexpected}; accepted keys are {allowed}.",
                "items[0]",
            )
        product_code = raw_line["product_code"]
        vintage = raw_line["vintage"]
        cases_confirmed = raw_line["cases_confirmed"]
        if not isinstance(product_code, str):
            return _error(
                "invalid_argument",
                f"items[0].product_code must be an exact string; received {product_code!r}.",
                "items[0].product_code",
            )
        if not _is_int(vintage) or not (1000 <= vintage <= 9999):
            return _error(
                "invalid_argument",
                f"items[0].vintage must be a four-digit integer; received {vintage!r}.",
                "items[0].vintage",
            )
        if not _is_int(cases_confirmed) or cases_confirmed < 0:
            return _error(
                "invalid_argument",
                f"items[0].cases_confirmed must be a non-negative integer; received {cases_confirmed!r}.",
                "items[0].cases_confirmed",
            )
        if len(purchase_order.items) != 1:
            return _error(
                "invalid_state",
                f"purchase order {po_id!r} version {po_version} has {len(purchase_order.items)} lines; this "
                "slice accepts single-line confirmations.",
                "items",
            )
        ordered = purchase_order.items[0]
        if (product_code, vintage) != (ordered.product_code, ordered.vintage):
            return _error(
                "line_mismatch",
                f"items[0] must match the ordered line product_code {ordered.product_code!r} and vintage "
                f"{ordered.vintage}; received product_code {product_code!r} and vintage {vintage}.",
                "items[0]",
            )
        if cases_confirmed > ordered.cases:
            return _error(
                "invalid_quantity",
                f"items[0].cases_confirmed must be 0 through the ordered {ordered.cases} cases; received "
                f"{cases_confirmed}.",
                "items[0].cases_confirmed",
            )
        if status == "CONFIRMED" and cases_confirmed != ordered.cases:
            return _error(
                "invalid_quantity",
                f"status CONFIRMED requires items[0].cases_confirmed {ordered.cases}; received "
                f"{cases_confirmed}.",
                "items[0].cases_confirmed",
            )
        if status == "PARTIAL" and not (0 < cases_confirmed < ordered.cases):
            return _error(
                "invalid_quantity",
                f"status PARTIAL requires items[0].cases_confirmed between 1 and {ordered.cases - 1}; "
                f"received {cases_confirmed}.",
                "items[0].cases_confirmed",
            )
        if status == "CANCELLED" and cases_confirmed != 0:
            return _error(
                "invalid_quantity",
                f"status CANCELLED requires items[0].cases_confirmed 0; received {cases_confirmed}.",
                "items[0].cases_confirmed",
            )

        try:
            submitted_instant = _instant(purchase_order.submitted_at, "submitted_at")
            now = _instant(self.config.current_time, "current_time")
        except ValueError as exc:
            return _error("invalid_state", f"{exc}.", None)
        if confirmed_instant < submitted_instant:
            return _error(
                "invalid_timestamp",
                f"confirmed_at {confirmed_at!r} precedes submitted_at {purchase_order.submitted_at!r} of "
                f"{po_id!r} po_version {po_version}.",
                "confirmed_at",
            )
        if confirmed_instant > now:
            return _error(
                "future_timestamp",
                f"confirmed_at {confirmed_at!r} is later than the current time {self.config.current_time!r}; "
                "a future confirmation cannot be received yet.",
                "confirmed_at",
            )

        confirmation = OrderConfirmation(
            confirmation_id=confirmation_id,
            confirmation_version=confirmation_version,
            previous_version=previous_version,
            po_id=po_id,
            po_version=po_version,
            status=status,
            items=[
                ConfirmationItem(
                    product_code=product_code,
                    vintage=vintage,
                    cases_confirmed=cases_confirmed,
                )
            ],
            ship_date=ship_date_value,
            registration_id=registration_id,
            registration_decision_id=registration_decision_id,
            confirmed_at=confirmed_at,
        )
        key = f"{confirmation.confirmation_id}:{confirmation.confirmation_version}"
        candidate = self.config.model_copy(deep=True)
        candidate.order_confirmations[key] = confirmation
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return validated.order_confirmations[key].model_dump()

    # -- confirmation readback ---------------------------------------------

    @tool
    def list_order_confirmations(
        self,
        confirmation_id: Optional[str] = None,
        po_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """Read back received confirmation versions with computed current and effective markers.

        current_only restricts the result to the highest confirmation_version of each
        confirmation_id before the exact confirmation_id and po_id filters are applied. is_effective
        is computed at read time and is true only when the version is current, its status is
        CONFIRMED or PARTIAL, its po_version equals the current highest po_version of that po_id and
        that purchase-order version is still SUBMITTED. Nothing is written.

        Args:
            confirmation_id: Optional exact confirmation ID filter.
            po_id: Optional exact purchase-order business ID filter.
            current_only: When true, return only the highest confirmation_version per confirmation_id.

        Returns:
            A dict with an order_confirmations list sorted by confirmation_id and
            confirmation_version; each row carries the full wire record plus is_current and
            is_effective.
        """
        if confirmation_id is not None and not isinstance(confirmation_id, str):
            return _error("invalid_argument", "confirmation_id must be an exact string.", "confirmation_id")
        if po_id is not None and not isinstance(po_id, str):
            return _error("invalid_argument", "po_id must be an exact string.", "po_id")
        if not isinstance(current_only, bool):
            return _error("invalid_argument", "current_only must be a boolean.", "current_only")
        latest_po = self._current_po_versions()
        highest_confirmation: Dict[str, int] = {}
        for row in self.config.order_confirmations.values():
            highest_confirmation[row.confirmation_id] = max(
                highest_confirmation.get(row.confirmation_id, 0), row.confirmation_version
            )
        rows = []
        for confirmation in sorted(
            self.config.order_confirmations.values(),
            key=lambda row: (row.confirmation_id, row.confirmation_version),
        ):
            is_current = highest_confirmation[confirmation.confirmation_id] == confirmation.confirmation_version
            if current_only and not is_current:
                continue
            if confirmation_id is not None and confirmation.confirmation_id != confirmation_id:
                continue
            if po_id is not None and confirmation.po_id != po_id:
                continue
            current_po = latest_po.get(confirmation.po_id)
            is_effective = bool(
                is_current
                and confirmation.status in ("CONFIRMED", "PARTIAL")
                and current_po is not None
                and current_po.po_version == confirmation.po_version
                and current_po.status == "SUBMITTED"
            )
            row = confirmation.model_dump()
            row["is_current"] = is_current
            row["is_effective"] = is_effective
            rows.append(row)
        return {"order_confirmations": rows}


TOOL_CLASS = HudsonWineMerchants
