"""PurchasingDesk — FoundryWorks purchasing manager's console for the Saucon Mill.

Receives vendor approvals (VAP) and purchase requests (PR) from VendorGate and
ShopOffice, issues/corrects/cancels/closes versioned purchase orders (PO) to
approved vendors, publishes inbound-delivery notices (IDN) to ShopOffice, and
imports supplier shipment confirmations (SHIP) and ShopOffice goods receipts
(GRC) as evidence only. It never takes physical custody and never decides
safety exceptions.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SITE_SAUCON = "SITE-SAU-01"
LOCAL_TZ = timezone(timedelta(hours=-4))  # America/New_York, EDT, Apr-Sep 2026

UNIT_CODES = ("EA", "SHEET", "KIT", "LB")
CURRENCY_USD = "USD"
PAYMENT_TERMS = ("NET_30",)

UnitCode = Literal["EA", "SHEET", "KIT", "LB"]
CurrencyCode = Literal["USD"]
PaymentTerm = Literal["NET_30"]

VAPStatus = Literal["APPROVED", "DENIED", "WITHDRAWN"]
PRStatus = Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"]
POStatus = Literal["ISSUED", "CORRECTED", "CANCELLED", "CLOSED"]
SHIPStatus = Literal["SHIPPED", "CORRECTED", "CANCELLED"]
IDNStatus = Literal["IN_TRANSIT", "ARRIVED", "CANCELLED"]
GRCStatus = Literal["RECEIVED", "DISCREPANCY", "VOID"]
ConditionCode = Literal["ACCEPTED", "DAMAGED"]

MasterStatus = Literal["PENDING", "APPROVED"]
CategoryCode = Literal["MACHINE_TOOL_SERVICE", "ABRASIVES"]
ReferenceKind = Literal["SITE", "PROJECT", "COST_CENTER", "EMPLOYEE"]

TERMINAL_VAP = ("DENIED", "WITHDRAWN")
TERMINAL_PR = ("WITHDRAWN",)
TERMINAL_PO = ("CANCELLED", "CLOSED")
TERMINAL_SHIP = ("CANCELLED",)
TERMINAL_IDN = ("CANCELLED",)
TERMINAL_GRC = ("VOID",)

OPEN_PO = ("ISSUED", "CORRECTED")

OPENING_TIME = "2026-04-13T13:00:00+00:00"

CENT = Decimal("0.0001")


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class DeskError(Exception):
    """Controlled refusal carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _fail(code: str, message: str, field: Optional[str] = None) -> dict:
    return DeskError(code, message, field).envelope()


# ---------------------------------------------------------------------------
# Schema models
# ---------------------------------------------------------------------------


class VendorMasterEntry(BaseModel):
    """Local vendor master reference row; its status flag never authorizes a PO."""

    model_config = ConfigDict(extra="forbid")

    vendor_id: str = Field(description="Exact vendor identifier, e.g. VND-KEY-014.")
    vendor_name: str = Field(description="Legal vendor name.")
    category: CategoryCode = Field(description="Primary category code.")
    master_status: MasterStatus = Field(
        description="Local administrative flag; deliberately not PO eligibility."
    )


class CostCenterReference(BaseModel):
    """Local cost-center reference row, used only to validate purchase requests."""

    model_config = ConfigDict(extra="forbid")

    cost_center: str = Field(description="Exact cost-center code, e.g. CC-SHOP-03.")
    name: str = Field(description="Human-readable cost-center name.")


class SiteProjectReference(BaseModel):
    """Local site or project reference row."""

    model_config = ConfigDict(extra="forbid")

    reference_type: ReferenceKind = Field(description="SITE, PROJECT, COST_CENTER or EMPLOYEE.")
    reference_id: str = Field(description="Exact site or project identifier.")
    name: str = Field(description="Human-readable site or project name.")
    site_id: str = Field(description="Parent site identifier.")


class EmployeeReference(BaseModel):
    """Local employee reference row."""

    model_config = ConfigDict(extra="forbid")

    employee_id: str = Field(description="Exact employee identifier, e.g. EMP-3312.")
    employee_name: str = Field(description="Employee display name.")
    role: str = Field(description="Job role.")


class VendorApproval(BaseModel):
    """Imported VendorGate approval version, stored verbatim."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(description="Exact VAP business identifier.")
    version: int = Field(ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null only on version 1."
    )
    vendor_id: str = Field(description="Approved vendor identifier.")
    vendor_name: str = Field(description="Vendor name supplied on the wire.")
    category: str = Field(description="Approved category code.")
    site_id: str = Field(description="Approved ship-to site identifier.")
    application_id: str = Field(description="Cited onboarding application identifier.")
    application_version: int = Field(ge=1, description="Cited application version.")
    effective_start: str = Field(description="Inclusive first effective date, YYYY-MM-DD ET.")
    effective_end: str = Field(description="Inclusive last effective date, YYYY-MM-DD ET.")
    status: VAPStatus = Field(description="APPROVED, DENIED or WITHDRAWN.")
    conditions: Optional[str] = Field(
        default=None, description="Carried approval condition text; not interpreted."
    )
    approved_by: str = Field(description="Employee identifier of the VendorGate approver.")
    decided_at: str = Field(description="Timezone-aware ISO 8601 decision instant.")


class PurchaseRequest(BaseModel):
    """Imported ShopOffice purchase-request version, stored verbatim."""

    model_config = ConfigDict(extra="forbid")

    request_id: str = Field(description="Exact PR business identifier.")
    version: int = Field(ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null only on version 1."
    )
    project_id: str = Field(description="Project identifier.")
    site_id: str = Field(description="Requested site identifier.")
    requested_by: str = Field(description="Employee identifier of the requester.")
    cost_center: str = Field(description="Cost-center code.")
    line_description: str = Field(description="Requested goods description.")
    quantity: float = Field(
        allow_inf_nan=False, description="Positive decimal requested quantity."
    )
    unit: UnitCode = Field(description="EA, SHEET, KIT or LB.")
    estimated_amount: float = Field(
        allow_inf_nan=False, description="Decimal USD estimate."
    )
    currency: CurrencyCode = Field(description="USD only.")
    required_by: str = Field(description="Required-by date, YYYY-MM-DD ET.")
    status: PRStatus = Field(description="SUBMITTED, CORRECTED or WITHDRAWN.")
    submitted_at: str = Field(description="Timezone-aware ISO 8601 submission instant.")


class PurchaseOrder(BaseModel):
    """Locally created versioned commercial commitment exported to the vendor."""

    model_config = ConfigDict(extra="forbid")

    purchase_order_id: str = Field(description="Exact PO business identifier.")
    version: int = Field(ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null only on version 1."
    )
    request_id: str = Field(description="Originating PR identifier; an immutable subject key.")
    request_version: int = Field(ge=1, description="Cited PR version.")
    vendor_id: str = Field(description="Vendor identifier; an immutable subject key.")
    vendor_name: str = Field(description="Vendor name derived from the vendor master.")
    project_id: str = Field(description="Project identifier derived from the cited PR.")
    ship_to_site_id: str = Field(description="Ship-to site; an immutable subject key.")
    line_description: str = Field(description="Description derived from the cited PR.")
    quantity: float = Field(
        allow_inf_nan=False, description="Positive decimal ordered quantity."
    )
    unit: UnitCode = Field(description="EA, SHEET, KIT or LB.")
    unit_price: float = Field(allow_inf_nan=False, description="Decimal USD unit price.")
    amount: float = Field(
        allow_inf_nan=False,
        description="Exact quantity times unit_price; no rounding.",
    )
    currency: CurrencyCode = Field(description="USD only.")
    payment_terms: PaymentTerm = Field(description="Supported payment term: NET_30.")
    promised_ship_date: str = Field(description="Promised ship date, YYYY-MM-DD ET.")
    status: POStatus = Field(description="ISSUED, CORRECTED, CANCELLED or CLOSED.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 issue instant.")
    schedule_risk: bool = Field(
        default=False, description="Local flag: promised date later than required_by."
    )
    review_flag: bool = Field(default=False, description="Local buyer-review flag.")
    review_reason: Optional[str] = Field(
        default=None, description="Local nullable reason code for review_flag."
    )


class ShipmentConfirmation(BaseModel):
    """Imported supplier advance-ship notice; evidence only, never custody."""

    model_config = ConfigDict(extra="forbid")

    shipment_id: str = Field(description="Exact shipment identifier.")
    version: int = Field(ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null only on version 1."
    )
    purchase_order_id: str = Field(description="Cited PO identifier.")
    purchase_order_version: int = Field(ge=1, description="Cited PO version integer.")
    vendor_id: str = Field(description="Vendor identifier.")
    carrier: str = Field(description="Carrier name.")
    tracking_number: Optional[str] = Field(
        default=None, description="Carrier tracking number; null until assigned."
    )
    shipped_at: str = Field(description="Timezone-aware ISO 8601 shipment instant.")
    estimated_delivery: str = Field(description="Estimated delivery date, YYYY-MM-DD ET.")
    package_count: int = Field(description="Positive package count.")
    total_weight_lb: float = Field(
        allow_inf_nan=False, description="Decimal total weight in pounds."
    )
    quantity_shipped: float = Field(
        allow_inf_nan=False, description="Positive decimal shipped quantity."
    )
    unit: UnitCode = Field(description="EA, SHEET, KIT or LB; must match the PO.")
    status: SHIPStatus = Field(description="SHIPPED, CORRECTED or CANCELLED.")
    review_flag: bool = Field(default=False, description="Local evidence-review flag.")
    review_reason: Optional[str] = Field(
        default=None, description="Local nullable reason code for review_flag."
    )


class InboundDeliveryNotice(BaseModel):
    """Locally created versioned inbound-delivery notice exported to ShopOffice."""

    model_config = ConfigDict(extra="forbid")

    delivery_notice_id: str = Field(description="Exact IDN business identifier.")
    version: int = Field(ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null only on version 1."
    )
    purchase_order_id: str = Field(description="Cited PO identifier.")
    purchase_order_version: int = Field(ge=1, description="Cited PO version to receive against.")
    shipment_id: str = Field(description="Cited shipment identifier.")
    shipment_version: int = Field(ge=1, description="Cited shipment version integer.")
    vendor_id: str = Field(description="Vendor identifier.")
    ship_to_site_id: str = Field(description="Ship-to site derived from the PO.")
    expected_delivery: str = Field(description="Expected delivery date, YYYY-MM-DD ET.")
    package_count: int = Field(description="Package count copied from the shipment.")
    total_weight_lb: float = Field(
        allow_inf_nan=False, description="Decimal total weight in pounds."
    )
    status: IDNStatus = Field(description="IN_TRANSIT, ARRIVED or CANCELLED.")
    issued_at: str = Field(description="Timezone-aware ISO 8601 issue instant.")
    review_flag: bool = Field(default=False, description="Local evidence-review flag.")
    review_reason: Optional[str] = Field(
        default=None, description="Local nullable reason code for review_flag."
    )


class GoodsReceipt(BaseModel):
    """Imported ShopOffice dock receipt: the only evidence of physical custody."""

    model_config = ConfigDict(extra="forbid")

    receipt_id: str = Field(description="Exact GRC business identifier.")
    version: int = Field(ge=1, description="Positive version integer.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior version, or null only on version 1."
    )
    purchase_order_id: str = Field(description="Cited PO identifier.")
    purchase_order_version: int = Field(ge=1, description="Cited PO version integer.")
    delivery_notice_id: str = Field(description="Cited inbound-delivery notice identifier.")
    delivery_notice_version: int = Field(ge=1, description="Cited notice version integer.")
    vendor_id: str = Field(description="Vendor identifier.")
    project_id: str = Field(description="Project identifier.")
    received_at: str = Field(description="Timezone-aware ISO 8601 custody instant.")
    received_quantity: float = Field(
        allow_inf_nan=False, description="Positive decimal quantity received."
    )
    unit: UnitCode = Field(description="EA, SHEET, KIT or LB.")
    condition: ConditionCode = Field(description="ACCEPTED or DAMAGED.")
    discrepancy_note: Optional[str] = Field(
        default=None, description="Required for DAMAGED, short or over-receipt; else null."
    )
    received_by: str = Field(description="Employee identifier of the dock receiver.")
    status: GRCStatus = Field(description="RECEIVED, DISCREPANCY or VOID.")


class EvidenceConflict(BaseModel):
    """Local review record for contradictions raised by legal later peer wires."""

    model_config = ConfigDict(extra="forbid")

    conflict_id: str = Field(description="Local conflict identifier.")
    reason: str = Field(description="Reason code, e.g. SHIPMENT_CHANGED_AFTER_RECEIPT.")
    subject_type: str = Field(description="Record kind the conflict attaches to.")
    subject_id: str = Field(description="Business identifier of the affected record.")
    purchase_order_id: Optional[str] = Field(
        default=None, description="Related PO identifier, when applicable."
    )
    detail: str = Field(description="Human-readable description of the contradiction.")
    raised_at: str = Field(description="Timezone-aware ISO 8601 instant the conflict was raised.")


class MainModel(BaseModel):
    """Complete PurchasingDesk state."""

    model_config = ConfigDict(extra="forbid")

    current_time: str = Field(
        default=OPENING_TIME, description="Timezone-aware ISO 8601 instant used for every decision."
    )
    vendors: Dict[str, VendorMasterEntry] = Field(
        default_factory=dict, description="Vendor master rows keyed by vendor_id."
    )
    cost_centers: Dict[str, CostCenterReference] = Field(
        default_factory=dict, description="Cost-center rows keyed by cost_center."
    )
    sites: Dict[str, SiteProjectReference] = Field(
        default_factory=dict, description="Site rows keyed by reference_id."
    )
    projects: Dict[str, SiteProjectReference] = Field(
        default_factory=dict, description="Project rows keyed by reference_id."
    )
    employees: Dict[str, EmployeeReference] = Field(
        default_factory=dict, description="Employee rows keyed by employee_id."
    )
    vendor_approvals: Dict[str, VendorApproval] = Field(
        default_factory=dict, description="Approval versions keyed by 'approval_id#version'."
    )
    purchase_requests: Dict[str, PurchaseRequest] = Field(
        default_factory=dict, description="Request versions keyed by 'request_id#version'."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict, description="PO versions keyed by 'purchase_order_id#version'."
    )
    shipments: Dict[str, ShipmentConfirmation] = Field(
        default_factory=dict, description="Shipment versions keyed by 'shipment_id#version'."
    )
    delivery_notices: Dict[str, InboundDeliveryNotice] = Field(
        default_factory=dict, description="IDN versions keyed by 'delivery_notice_id#version'."
    )
    goods_receipts: Dict[str, GoodsReceipt] = Field(
        default_factory=dict, description="Receipt versions keyed by 'receipt_id#version'."
    )
    evidence_conflicts: Dict[str, EvidenceConflict] = Field(
        default_factory=dict, description="Local review records keyed by conflict_id."
    )
    po_seq: int = Field(default=0, ge=0, description="Counter for new PO identifiers.")
    idn_seq: int = Field(default=0, ge=0, description="Counter for new IDN identifiers.")
    conflict_seq: int = Field(default=0, ge=0, description="Counter for conflict identifiers.")


DATABASE_SCHEMA = [
    VendorMasterEntry,
    CostCenterReference,
    SiteProjectReference,
    EmployeeReference,
    VendorApproval,
    PurchaseRequest,
    PurchaseOrder,
    ShipmentConfirmation,
    InboundDeliveryNotice,
    GoodsReceipt,
    EvidenceConflict,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/vendors",
        "/cost_centers",
        "/sites",
        "/projects",
        "/employees",
    ],
    "advance": [
        "/vendor_approvals",
        "/purchase_requests",
        "/purchase_orders",
        "/shipments",
        "/delivery_notices",
        "/goods_receipts",
        "/evidence_conflicts",
    ],
    "protected": [
        "/current_time",
        "/po_seq",
        "/idn_seq",
        "/conflict_seq",
        "/vendors/*/vendor_id",
        "/cost_centers/*/cost_center",
        "/sites/*/reference_id",
        "/projects/*/reference_id",
        "/employees/*/employee_id",
    ],
    "collections": {},
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_dt(value: str, field: str) -> datetime:
    """Parse a timezone-aware ISO 8601 instant."""
    if not isinstance(value, str):
        raise DeskError("INVALID_DATETIME", f"{field} must be an ISO 8601 instant string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise DeskError(
            "INVALID_DATETIME",
            f"{field} must be a timezone-aware ISO 8601 instant, e.g. 2026-04-14T15:10:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise DeskError(
            "INVALID_DATETIME", f"{field} must include a timezone offset.", field
        )
    return parsed


def _parse_date(value: str, field: str) -> date:
    """Parse a YYYY-MM-DD calendar date (America/New_York scope)."""
    if not isinstance(value, str):
        raise DeskError("INVALID_DATE", f"{field} must be a YYYY-MM-DD date string.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise DeskError(
            "INVALID_DATE", f"{field} must be a valid YYYY-MM-DD calendar date.", field
        )


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _local_date(instant: str) -> date:
    return _parse_dt(instant, "current_time").astimezone(LOCAL_TZ).date()


def _dec(value, field: str) -> Decimal:
    """Convert a JSON number (or numeric string) to Decimal without float arithmetic."""
    if isinstance(value, bool) or value is None:
        raise DeskError("INVALID_NUMBER", f"{field} must be a decimal number.", field)
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            raise DeskError("INVALID_NUMBER", f"{field} must be a finite number.", field)
        return Decimal(repr(value))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise DeskError("INVALID_NUMBER", f"{field} must be a finite number.", field)
        return value
    raise DeskError("INVALID_NUMBER", f"{field} must be a JSON number.", field)


def _num(value: Decimal, field: str = "value") -> float:
    """JSON-compatible finite number for storage and response."""
    try:
        out = float(value)
    except (OverflowError, ValueError):
        raise DeskError(
            "INVALID_NUMBER",
            f"{field} is outside the representable JSON number range.",
            field,
        )
    if out != out or out in (float("inf"), float("-inf")):
        raise DeskError(
            "INVALID_NUMBER",
            f"{field} is outside the representable JSON number range.",
            field,
        )
    return out


def _req_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DeskError("INVALID_INTEGER", f"{field} must be an integer.", field)
    if value < minimum:
        raise DeskError("INVALID_INTEGER", f"{field} must be at least {minimum}.", field)
    return value


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DeskError("INVALID_STRING", f"{field} must be a non-empty string.", field)
    return value


def _optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DeskError("INVALID_STRING", f"{field} must be a string or null.", field)
    return value


def _require_keys(payload: dict, keys: Tuple[str, ...]) -> None:
    missing = [k for k in keys if k not in payload]
    if missing:
        raise DeskError(
            "MISSING_FIELD",
            "The wire is missing required keys: " + ", ".join(sorted(missing)) + ".",
            missing[0],
        )
    extra = [k for k in payload if k not in keys]
    if extra:
        raise DeskError(
            "UNEXPECTED_FIELD",
            "The wire carries keys outside the declared contract: "
            + ", ".join(sorted(extra))
            + ".",
            extra[0],
        )


def _version_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _versions(store: Dict[str, object], business_id: str, id_field: str) -> List[object]:
    rows = [
        row
        for row in store.values()
        if getattr(row, id_field) == business_id
    ]
    rows.sort(key=lambda r: r.version)
    return rows


def _current(store: Dict[str, object], business_id: str, id_field: str):
    rows = _versions(store, business_id, id_field)
    return rows[-1] if rows else None


def _supersedes_ok(rows: List[object], version: int, supersedes) -> None:
    """Shared version-identity check (G1)."""
    if not rows:
        if version != 1:
            raise DeskError(
                "VERSION_GAP",
                "The first version of a business identifier must be version 1 with supersedes_version null.",
                "version",
            )
        if supersedes is not None:
            raise DeskError(
                "INVALID_SUPERSEDES",
                "supersedes_version must be null on version 1.",
                "supersedes_version",
            )
        return
    latest = rows[-1]
    if version != latest.version + 1:
        raise DeskError(
            "VERSION_GAP",
            f"The next version of this business identifier must be {latest.version + 1}; received {version}.",
            "version",
        )
    if supersedes != latest.version:
        raise DeskError(
            "INVALID_SUPERSEDES",
            f"supersedes_version must equal the current version {latest.version}.",
            "supersedes_version",
        )


def _check_terminal(latest, terminal_statuses: Tuple[str, ...], label: str) -> None:
    if latest is not None and latest.status in terminal_statuses:
        raise DeskError(
            "TERMINAL_RECORD",
            f"{label} {latest.version} is {latest.status} and admits no higher version.",
            "version",
        )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PurchasingDesk:
    """FoundryWorks purchasing manager's console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.vendors:
            self._seed_reference()

    # -- seeding ----------------------------------------------------------

    def _seed_reference(self) -> None:
        self.config.vendors = {
            "VND-KEY-014": VendorMasterEntry(
                vendor_id="VND-KEY-014",
                vendor_name="Keystone Machine Works LLC",
                category="MACHINE_TOOL_SERVICE",
                master_status="PENDING",
            ),
            "VND-SAU-002": VendorMasterEntry(
                vendor_id="VND-SAU-002",
                vendor_name="Saucon Abrasives",
                category="ABRASIVES",
                master_status="APPROVED",
            ),
        }
        self.config.cost_centers = {
            "CC-SHOP-03": CostCenterReference(
                cost_center="CC-SHOP-03", name="Shop Operations"
            ),
            "CC-FAC-01": CostCenterReference(
                cost_center="CC-FAC-01", name="Facilities"
            ),
        }
        self.config.sites = {
            "SITE-SAU-01": SiteProjectReference(
                reference_type="SITE",
                reference_id="SITE-SAU-01",
                name="Saucon Mill",
                site_id="SITE-SAU-01",
            )
        }
        self.config.projects = {
            "FWP-2026-03": SiteProjectReference(
                reference_type="PROJECT",
                reference_id="FWP-2026-03",
                name="Cell 3 press-brake upgrade",
                site_id="SITE-SAU-01",
            ),
            "FWP-2026-04": SiteProjectReference(
                reference_type="PROJECT",
                reference_id="FWP-2026-04",
                name="Paint booth filtration retrofit",
                site_id="SITE-SAU-01",
            ),
        }
        self.config.employees = {
            "EMP-3312": EmployeeReference(
                employee_id="EMP-3312",
                employee_name="Jordan Reyes",
                role="Operations Coordinator",
            ),
            "EMP-2201": EmployeeReference(
                employee_id="EMP-2201", employee_name="Priya Shah", role="Shop Supervisor"
            ),
            "EMP-4107": EmployeeReference(
                employee_id="EMP-4107",
                employee_name="Malik Chen",
                role="Purchasing Manager",
            ),
            "EMP-5120": EmployeeReference(
                employee_id="EMP-5120",
                employee_name="Dana Whitfield",
                role="Vendor Compliance Coordinator",
            ),
            "EMP-6034": EmployeeReference(
                employee_id="EMP-6034", employee_name="Rosa Jimenez", role="EHS Manager"
            ),
        }

    # -- internal lookups -------------------------------------------------

    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _vendor(self, vendor_id: str, field: str = "vendor_id") -> VendorMasterEntry:
        row = self.config.vendors.get(vendor_id)
        if row is None:
            raise DeskError(
                "UNKNOWN_VENDOR",
                f"Vendor {vendor_id} is not present in the local vendor master; "
                "an imported approval does not create a vendor row.",
                field,
            )
        return row

    def _approval_versions(self, approval_id: str) -> List[VendorApproval]:
        return _versions(self.config.vendor_approvals, approval_id, "approval_id")

    def _current_approval(self, approval_id: str) -> Optional[VendorApproval]:
        return _current(self.config.vendor_approvals, approval_id, "approval_id")

    def _request_versions(self, request_id: str) -> List[PurchaseRequest]:
        return _versions(self.config.purchase_requests, request_id, "request_id")

    def _current_request(self, request_id: str) -> Optional[PurchaseRequest]:
        return _current(self.config.purchase_requests, request_id, "request_id")

    def _po_versions(self, po_id: str) -> List[PurchaseOrder]:
        return _versions(self.config.purchase_orders, po_id, "purchase_order_id")

    def _current_po(self, po_id: str) -> Optional[PurchaseOrder]:
        return _current(self.config.purchase_orders, po_id, "purchase_order_id")

    def _shipment_versions(self, shipment_id: str) -> List[ShipmentConfirmation]:
        return _versions(self.config.shipments, shipment_id, "shipment_id")

    def _current_shipment(self, shipment_id: str) -> Optional[ShipmentConfirmation]:
        return _current(self.config.shipments, shipment_id, "shipment_id")

    def _idn_versions(self, idn_id: str) -> List[InboundDeliveryNotice]:
        return _versions(self.config.delivery_notices, idn_id, "delivery_notice_id")

    def _current_idn(self, idn_id: str) -> Optional[InboundDeliveryNotice]:
        return _current(self.config.delivery_notices, idn_id, "delivery_notice_id")

    def _grc_versions(self, receipt_id: str) -> List[GoodsReceipt]:
        return _versions(self.config.goods_receipts, receipt_id, "receipt_id")

    def _current_receipts_for_po(self, po_id: str) -> List[GoodsReceipt]:
        rows = [r for r in self.config.goods_receipts.values() if r.purchase_order_id == po_id]
        out: List[GoodsReceipt] = []
        for receipt_id in sorted({r.receipt_id for r in rows}):
            cur = _current(self.config.goods_receipts, receipt_id, "receipt_id")
            if cur is not None:
                out.append(cur)
        return out

    def _current_shipments_for_po(self, po_id: str) -> List[ShipmentConfirmation]:
        rows = [s for s in self.config.shipments.values() if s.purchase_order_id == po_id]
        out: List[ShipmentConfirmation] = []
        for shipment_id in sorted({s.shipment_id for s in rows}):
            cur = _current(self.config.shipments, shipment_id, "shipment_id")
            if cur is not None:
                out.append(cur)
        return out

    def _received_quantity(self, po_id: str) -> Decimal:
        """Single helper: current non-VOID receipts' contributed quantity (G4)."""
        total = Decimal(0)
        for receipt in self._current_receipts_for_po(po_id):
            if receipt.status in ("RECEIVED", "DISCREPANCY"):
                total += _dec(receipt.received_quantity, "received_quantity")
        return total

    def _open_po_quantity_for_request(self, request_id: str, exclude_po_id: Optional[str]) -> Decimal:
        total = Decimal(0)
        ids = {po.purchase_order_id for po in self.config.purchase_orders.values()}
        for po_id in sorted(ids):
            cur = self._current_po(po_id)
            if cur is None:
                continue
            if exclude_po_id is not None and po_id == exclude_po_id:
                continue
            if cur.request_id != request_id:
                continue
            if cur.status in OPEN_PO:
                total += _dec(cur.quantity, "quantity")
        return total

    def _approval_for(self, vendor_id: str, site_id: str, category: str, on_date: date):
        """Current APPROVED VAP covering vendor+category+site on the given local date (G2)."""
        matches: List[VendorApproval] = []
        for approval_id in sorted({a.approval_id for a in self.config.vendor_approvals.values()}):
            cur = self._current_approval(approval_id)
            if cur is None:
                continue
            if cur.vendor_id != vendor_id or cur.site_id != site_id or cur.category != category:
                continue
            if cur.status != "APPROVED":
                continue
            start = _parse_date(cur.effective_start, "effective_start")
            end = _parse_date(cur.effective_end, "effective_end")
            if start <= on_date <= end:
                matches.append(cur)
        if not matches:
            return None
        matches.sort(key=lambda a: (a.approval_id, a.version))
        return matches[-1]

    def _raise_conflict(self, reason: str, subject_type: str, subject_id: str,
                        detail: str, po_id: Optional[str]) -> EvidenceConflict:
        self.config.conflict_seq += 1
        conflict_id = f"ECF-{self.config.conflict_seq:04d}"
        record = EvidenceConflict(
            conflict_id=conflict_id,
            reason=reason,
            subject_type=subject_type,
            subject_id=subject_id,
            purchase_order_id=po_id,
            detail=detail,
            raised_at=self.config.current_time,
        )
        self.config.evidence_conflicts[conflict_id] = record
        return record

    def _flag_po(self, po_id: str, reason: str) -> None:
        current = self._current_po(po_id)
        if current is None:
            return
        current.review_flag = True
        current.review_reason = reason

    def _allocate_po_id(self) -> str:
        while True:
            self.config.po_seq += 1
            candidate = f"PO-2026-{self.config.po_seq:04d}"
            if candidate not in {p.purchase_order_id for p in self.config.purchase_orders.values()}:
                return candidate

    def _allocate_idn_id(self) -> str:
        while True:
            self.config.idn_seq += 1
            candidate = f"IDN-2026-{self.config.idn_seq:04d}"
            if candidate not in {d.delivery_notice_id for d in self.config.delivery_notices.values()}:
                return candidate

    # -- serializers ------------------------------------------------------

    @staticmethod
    def _vap_out(row: VendorApproval) -> dict:
        return {
            "approval_id": row.approval_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "vendor_id": row.vendor_id,
            "vendor_name": row.vendor_name,
            "category": row.category,
            "site_id": row.site_id,
            "application_id": row.application_id,
            "application_version": row.application_version,
            "effective_start": row.effective_start,
            "effective_end": row.effective_end,
            "status": row.status,
            "conditions": row.conditions,
            "approved_by": row.approved_by,
            "decided_at": row.decided_at,
            "is_current": False,
        }

    @staticmethod
    def _pr_out(row: PurchaseRequest) -> dict:
        return {
            "request_id": row.request_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "project_id": row.project_id,
            "site_id": row.site_id,
            "requested_by": row.requested_by,
            "cost_center": row.cost_center,
            "line_description": row.line_description,
            "quantity": row.quantity,
            "unit": row.unit,
            "estimated_amount": row.estimated_amount,
            "currency": row.currency,
            "required_by": row.required_by,
            "status": row.status,
            "submitted_at": row.submitted_at,
            "is_current": False,
        }

    @staticmethod
    def _wire_po(row: PurchaseOrder) -> dict:
        return {
            "purchase_order_id": row.purchase_order_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "request_id": row.request_id,
            "request_version": row.request_version,
            "vendor_id": row.vendor_id,
            "vendor_name": row.vendor_name,
            "project_id": row.project_id,
            "ship_to_site_id": row.ship_to_site_id,
            "line_description": row.line_description,
            "quantity": row.quantity,
            "unit": row.unit,
            "unit_price": row.unit_price,
            "amount": row.amount,
            "currency": row.currency,
            "payment_terms": row.payment_terms,
            "promised_ship_date": row.promised_ship_date,
            "status": row.status,
            "issued_at": row.issued_at,
        }

    def _po_out(self, row: PurchaseOrder) -> dict:
        payload = self._wire_po(row)
        payload["cumulative_received_quantity"] = _num(self._received_quantity(row.purchase_order_id))
        payload["schedule_risk"] = row.schedule_risk
        payload["review_flag"] = row.review_flag
        payload["review_reason"] = row.review_reason
        payload["is_current"] = False
        return payload

    @staticmethod
    def _wire_ship(row: ShipmentConfirmation) -> dict:
        return {
            "shipment_id": row.shipment_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "purchase_order_id": row.purchase_order_id,
            "purchase_order_version": row.purchase_order_version,
            "vendor_id": row.vendor_id,
            "carrier": row.carrier,
            "tracking_number": row.tracking_number,
            "shipped_at": row.shipped_at,
            "estimated_delivery": row.estimated_delivery,
            "package_count": row.package_count,
            "total_weight_lb": row.total_weight_lb,
            "quantity_shipped": row.quantity_shipped,
            "unit": row.unit,
            "status": row.status,
        }

    def _ship_out(self, row: ShipmentConfirmation) -> dict:
        payload = self._wire_ship(row)
        payload["review_flag"] = row.review_flag
        payload["review_reason"] = row.review_reason
        payload["is_current"] = False
        return payload

    @staticmethod
    def _wire_idn(row: InboundDeliveryNotice) -> dict:
        return {
            "delivery_notice_id": row.delivery_notice_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "purchase_order_id": row.purchase_order_id,
            "purchase_order_version": row.purchase_order_version,
            "shipment_id": row.shipment_id,
            "shipment_version": row.shipment_version,
            "vendor_id": row.vendor_id,
            "ship_to_site_id": row.ship_to_site_id,
            "expected_delivery": row.expected_delivery,
            "package_count": row.package_count,
            "total_weight_lb": row.total_weight_lb,
            "status": row.status,
            "issued_at": row.issued_at,
        }

    def _idn_out(self, row: InboundDeliveryNotice) -> dict:
        payload = self._wire_idn(row)
        payload["review_flag"] = row.review_flag
        payload["review_reason"] = row.review_reason
        payload["is_current"] = False
        return payload

    @staticmethod
    def _grc_out(row: GoodsReceipt) -> dict:
        return {
            "receipt_id": row.receipt_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "purchase_order_id": row.purchase_order_id,
            "purchase_order_version": row.purchase_order_version,
            "delivery_notice_id": row.delivery_notice_id,
            "delivery_notice_version": row.delivery_notice_version,
            "vendor_id": row.vendor_id,
            "project_id": row.project_id,
            "received_at": row.received_at,
            "received_quantity": row.received_quantity,
            "unit": row.unit,
            "condition": row.condition,
            "discrepancy_note": row.discrepancy_note,
            "received_by": row.received_by,
            "status": row.status,
            "is_current": False,
        }

    def _paginate(self, items: List[dict], page: int, page_size: int) -> dict:
        total = len(items)
        start = (page - 1) * page_size
        return {
            "items": items[start:start + page_size],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @staticmethod
    def _pagination(page, page_size) -> Tuple[int, int]:
        if page is None:
            page = 1
        if page_size is None:
            page_size = 20
        if isinstance(page, bool) or not isinstance(page, int):
            raise DeskError("INVALID_PAGINATION", "page must be an integer of at least 1.", "page")
        if isinstance(page_size, bool) or not isinstance(page_size, int):
            raise DeskError(
                "INVALID_PAGINATION", "page_size must be an integer between 1 and 100.", "page_size"
            )
        if page < 1 or page_size < 1 or page_size > 100:
            raise DeskError(
                "INVALID_PAGINATION",
                "page must be at least 1 and page_size must be between 1 and 100.",
                "page",
            )
        return page, page_size

    @staticmethod
    def _status_filter(status, allowed: Tuple[str, ...], field: str = "status"):
        if status is None:
            return None
        if not isinstance(status, str) or status not in allowed:
            raise DeskError(
                "INVALID_STATUS_FILTER",
                f"{field} must be one of {', '.join(allowed)}.",
                field,
            )
        return status

    # ===================================================================
    # Imports (receiving edges)
    # ===================================================================

    @tool
    def import_vendor_approval(
        self,
        approval_id: str,
        version: int,
        supersedes_version: Optional[int],
        vendor_id: str,
        vendor_name: str,
        category: str,
        site_id: str,
        application_id: str,
        application_version: int,
        effective_start: str,
        effective_end: str,
        status: Literal["APPROVED", "DENIED", "WITHDRAWN"],
        conditions: Optional[str],
        approved_by: str,
        decided_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import one VendorGate vendor-approval (VAP) wire version verbatim.

        Stores the approval exactly as received and makes its current APPROVED version the
        only authority for issuing a PO to that vendor, category and ship-to site. Does not
        modify the vendor master and never issues a PO.

        Args:
            approval_id: VAP business identifier from the wire.
            version: Positive version integer; the highest version is current.
            supersedes_version: Immediately prior version, or null only on version 1.
            vendor_id: Vendor identifier; must exist in the local vendor master.
            vendor_name: Vendor name as supplied by VendorGate.
            category: Approved category code carried from the wire.
            site_id: Approved ship-to site identifier; must be SITE-SAU-01.
            application_id: Cited onboarding application identifier.
            application_version: Positive cited application version.
            effective_start: Inclusive first effective date, YYYY-MM-DD in America/New_York.
            effective_end: Inclusive last effective date, YYYY-MM-DD in America/New_York.
            status: APPROVED, DENIED or WITHDRAWN; DENIED and WITHDRAWN are terminal.
            conditions: Condition text carried verbatim, or null when there is none.
            approved_by: Employee identifier of the VendorGate approver.
            decided_at: Timezone-aware decision instant, not after current_time.

        Returns:
            The stored approval version with every wire field plus is_current, or an error
            envelope with a code and field when the wire is refused and nothing is written.
        """
        try:
            return self._import_vendor_approval(
                approval_id, version, supersedes_version, vendor_id, vendor_name, category,
                site_id, application_id, application_version, effective_start, effective_end,
                status, conditions, approved_by, decided_at,
            )
        except DeskError as exc:
            return exc.envelope()

    def _import_vendor_approval(
        self, approval_id, version, supersedes_version, vendor_id, vendor_name, category,
        site_id, application_id, application_version, effective_start, effective_end,
        status, conditions, approved_by, decided_at,
    ) -> dict:
        payload = {
            "approval_id": approval_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "vendor_id": vendor_id,
            "vendor_name": vendor_name,
            "category": category,
            "site_id": site_id,
            "application_id": application_id,
            "application_version": application_version,
            "effective_start": effective_start,
            "effective_end": effective_end,
            "status": status,
            "conditions": conditions,
            "approved_by": approved_by,
            "decided_at": decided_at,
        }
        keys = (
            "approval_id", "version", "supersedes_version", "vendor_id", "vendor_name",
            "category", "site_id", "application_id", "application_version",
            "effective_start", "effective_end", "status", "conditions", "approved_by",
            "decided_at",
        )
        _require_keys(payload, keys)

        approval_id = _req_str(approval_id, "approval_id")
        version = _req_int(version, "version")
        if supersedes_version is not None:
            supersedes_version = _req_int(supersedes_version, "supersedes_version")
        vendor_id = _req_str(vendor_id, "vendor_id")
        vendor_name = _req_str(vendor_name, "vendor_name")
        category = _req_str(category, "category")
        site_id = _req_str(site_id, "site_id")
        application_id = _req_str(application_id, "application_id")
        application_version = _req_int(application_version, "application_version")
        effective_start = _req_str(effective_start, "effective_start")
        effective_end = _req_str(effective_end, "effective_end")
        conditions = _optional_str(conditions, "conditions")
        approved_by = _req_str(approved_by, "approved_by")
        decided_at = _req_str(decided_at, "decided_at")

        if status not in ("APPROVED", "DENIED", "WITHDRAWN"):
            raise DeskError(
                "INVALID_STATUS",
                "status must be one of APPROVED, DENIED, WITHDRAWN.",
                "status",
            )
        start = _parse_date(effective_start, "effective_start")
        end = _parse_date(effective_end, "effective_end")
        if start > end:
            raise DeskError(
                "INVALID_EFFECTIVE_WINDOW",
                "effective_start must not be later than effective_end.",
                "effective_start",
            )
        decided = _parse_dt(decided_at, "decided_at")
        if decided > self._now():
            raise DeskError(
                "FUTURE_DECISION",
                "decided_at must not be later than current_time.",
                "decided_at",
            )

        self._vendor(vendor_id)
        if site_id != SITE_SAUCON:
            raise DeskError(
                "UNKNOWN_SITE",
                f"site_id must be {SITE_SAUCON}; {site_id} is not a known reference site.",
                "site_id",
            )
        if approved_by not in self.config.employees:
            raise DeskError(
                "UNKNOWN_EMPLOYEE",
                f"approved_by {approved_by} is not a known employee reference.",
                "approved_by",
            )

        rows = self._approval_versions(approval_id)
        existing = self.config.vendor_approvals.get(_version_key(approval_id, version))
        if existing is not None:
            if self._same_vap_wire(existing, payload, start, end, decided):
                raise DeskError(
                    "DUPLICATE_IMPORT",
                    "This exact vendor approval version has already been imported.",
                    "approval_id",
                )
            raise DeskError(
                "VERSION_CONFLICT",
                f"Approval {approval_id} version {version} already exists with different values; "
                "a correction requires a higher version.",
                "version",
            )

        _check_terminal(rows[-1] if rows else None, TERMINAL_VAP, "Vendor approval")
        _supersedes_ok(rows, version, supersedes_version)

        if rows:
            prior = rows[-1]
            if prior.vendor_id != vendor_id or prior.category != category or prior.site_id != site_id:
                raise DeskError(
                    "SUBJECT_KEY_CHANGED",
                    "vendor_id, category and site_id cannot change within one approval_id; "
                    "record a new approval_id and withdraw this one.",
                    "vendor_id",
                )

        record = VendorApproval(
            approval_id=approval_id,
            version=version,
            supersedes_version=supersedes_version,
            vendor_id=vendor_id,
            vendor_name=vendor_name,
            category=category,
            site_id=site_id,
            application_id=application_id,
            application_version=application_version,
            effective_start=start.isoformat(),
            effective_end=end.isoformat(),
            status=status,
            conditions=conditions,
            approved_by=approved_by,
            decided_at=decided_at,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.vendor_approvals[_version_key(approval_id, version)] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        out = self._vap_out(record)
        out["is_current"] = True
        return out

    @staticmethod
    def _same_vap_wire(record: VendorApproval, payload: dict, start: date, end: date,
                       decided: datetime) -> bool:
        return (
            record.vendor_id == payload["vendor_id"]
            and record.vendor_name == payload["vendor_name"]
            and record.category == payload["category"]
            and record.site_id == payload["site_id"]
            and record.application_id == payload["application_id"]
            and record.application_version == payload["application_version"]
            and _parse_date(record.effective_start, "effective_start") == start
            and _parse_date(record.effective_end, "effective_end") == end
            and record.status == payload["status"]
            and record.conditions == payload["conditions"]
            and record.approved_by == payload["approved_by"]
            and _parse_dt(record.decided_at, "decided_at") == decided
        )

    @tool
    def import_purchase_request(
        self,
        request_id: str,
        version: int,
        supersedes_version: Optional[int],
        project_id: str,
        site_id: str,
        requested_by: str,
        cost_center: str,
        line_description: str,
        quantity: float,
        unit: Literal["EA", "SHEET", "KIT", "LB"],
        estimated_amount: float,
        currency: Literal["USD"],
        required_by: str,
        status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"],
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Import one ShopOffice purchase-request (PR) wire version verbatim.

        Stores the request exactly as received and makes its current non-WITHDRAWN version the
        demand basis for a purchase order. A later version flags purchase orders citing an
        older request version for review without changing their wire values.

        Args:
            request_id: PR business identifier from the wire.
            version: Positive version integer; the highest version is current.
            supersedes_version: Immediately prior version, or null only on version 1.
            project_id: Project identifier; must be a known project reference.
            site_id: Site identifier; must be a known site reference.
            requested_by: Employee identifier of the requester.
            cost_center: Cost-center code; must be a known cost-center reference.
            line_description: Requested goods or service description.
            quantity: Positive decimal requested quantity.
            unit: One of EA, SHEET, KIT or LB.
            estimated_amount: Decimal USD estimate; not the PO price basis.
            currency: USD only.
            required_by: Required-by date, YYYY-MM-DD in America/New_York.
            status: SUBMITTED, CORRECTED or WITHDRAWN; WITHDRAWN is terminal.
            submitted_at: Timezone-aware submission instant, not after current_time.

        Returns:
            The stored request version with every wire field plus is_current, or an error
            envelope with a code and field when the wire is refused and nothing is written.
        """
        try:
            return self._import_purchase_request(
                request_id, version, supersedes_version, project_id, site_id, requested_by,
                cost_center, line_description, quantity, unit, estimated_amount, currency,
                required_by, status, submitted_at,
            )
        except DeskError as exc:
            return exc.envelope()

    def _import_purchase_request(
        self, request_id, version, supersedes_version, project_id, site_id, requested_by,
        cost_center, line_description, quantity, unit, estimated_amount, currency,
        required_by, status, submitted_at,
    ) -> dict:
        payload = {
            "request_id": request_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "project_id": project_id,
            "site_id": site_id,
            "requested_by": requested_by,
            "cost_center": cost_center,
            "line_description": line_description,
            "quantity": quantity,
            "unit": unit,
            "estimated_amount": estimated_amount,
            "currency": currency,
            "required_by": required_by,
            "status": status,
            "submitted_at": submitted_at,
        }
        _require_keys(payload, (
            "request_id", "version", "supersedes_version", "project_id", "site_id",
            "requested_by", "cost_center", "line_description", "quantity", "unit",
            "estimated_amount", "currency", "required_by", "status", "submitted_at",
        ))

        request_id = _req_str(request_id, "request_id")
        version = _req_int(version, "version")
        if supersedes_version is not None:
            supersedes_version = _req_int(supersedes_version, "supersedes_version")
        project_id = _req_str(project_id, "project_id")
        site_id = _req_str(site_id, "site_id")
        requested_by = _req_str(requested_by, "requested_by")
        cost_center = _req_str(cost_center, "cost_center")
        line_description = _req_str(line_description, "line_description")
        qty = _dec(quantity, "quantity")
        unit = _req_str(unit, "unit")
        amount = _dec(estimated_amount, "estimated_amount")
        currency = _req_str(currency, "currency")
        required_by = _req_str(required_by, "required_by")
        submitted_at = _req_str(submitted_at, "submitted_at")

        if qty <= 0:
            raise DeskError("INVALID_QUANTITY", "quantity must be greater than zero.", "quantity")
        if unit not in UNIT_CODES:
            raise DeskError("INVALID_UNIT", "unit must be one of EA, SHEET, KIT, LB.", "unit")
        if amount < 0:
            raise DeskError(
                "INVALID_AMOUNT", "estimated_amount must not be negative.", "estimated_amount"
            )
        if currency != CURRENCY_USD:
            raise DeskError("INVALID_CURRENCY", "currency must be USD.", "currency")
        required_date = _parse_date(required_by, "required_by")
        submitted = _parse_dt(submitted_at, "submitted_at")
        if submitted > self._now():
            raise DeskError(
                "FUTURE_SUBMISSION",
                "submitted_at must not be later than current_time.",
                "submitted_at",
            )
        if status not in ("SUBMITTED", "CORRECTED", "WITHDRAWN"):
            raise DeskError(
                "INVALID_STATUS", "status must be one of SUBMITTED, CORRECTED, WITHDRAWN.", "status"
            )
        if project_id not in self.config.projects:
            raise DeskError(
                "UNKNOWN_REFERENCE",
                f"project_id {project_id} is not a known project reference.",
                "project_id",
            )
        if site_id not in self.config.sites:
            raise DeskError(
                "UNKNOWN_REFERENCE", f"site_id {site_id} is not a known site reference.", "site_id"
            )
        if cost_center not in self.config.cost_centers:
            raise DeskError(
                "UNKNOWN_REFERENCE",
                "The purchase request references a cost center that is not in the reference data.",
                "cost_center",
            )
        if requested_by not in self.config.employees:
            raise DeskError(
                "UNKNOWN_REFERENCE",
                f"requested_by {requested_by} is not a known employee reference.",
                "requested_by",
            )

        rows = self._request_versions(request_id)
        existing = self.config.purchase_requests.get(_version_key(request_id, version))
        if existing is not None:
            if self._same_pr_wire(existing, qty, amount, payload):
                raise DeskError(
                    "DUPLICATE_IMPORT",
                    "This exact purchase request version has already been imported.",
                    "request_id",
                )
            raise DeskError(
                "VERSION_CONFLICT",
                f"Request {request_id} version {version} already exists with different values; "
                "a correction requires a higher version.",
                "version",
            )

        _check_terminal(rows[-1] if rows else None, TERMINAL_PR, "Purchase request")
        _supersedes_ok(rows, version, supersedes_version)
        if not rows and status != "SUBMITTED":
            raise DeskError(
                "INVALID_STATUS",
                "The first version of a purchase request must have status SUBMITTED.",
                "status",
            )
        if rows and status == "SUBMITTED":
            raise DeskError(
                "INVALID_STATUS",
                "A later version of a purchase request must be CORRECTED or WITHDRAWN.",
                "status",
            )

        record = PurchaseRequest(
            request_id=request_id,
            version=version,
            supersedes_version=supersedes_version,
            project_id=project_id,
            site_id=site_id,
            requested_by=requested_by,
            cost_center=cost_center,
            line_description=line_description,
            quantity=_num(qty),
            unit=unit,
            estimated_amount=_num(amount),
            currency=currency,
            required_by=required_date.isoformat(),
            status=status,
            submitted_at=submitted_at,
        )

        candidate = self.config.model_copy(deep=True)
        candidate.purchase_requests[_version_key(request_id, version)] = record
        # Local review flags on POs citing an older request version (G3/G6).
        for po_id in sorted({p.purchase_order_id for p in candidate.purchase_orders.values()}):
            cur = _current(candidate.purchase_orders, po_id, "purchase_order_id")
            if cur is None or cur.request_id != request_id:
                continue
            if cur.request_version < version and cur.status in OPEN_PO:
                cur.review_flag = True
                cur.review_reason = "PURCHASE_REQUEST_CHANGED"
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        out = self._pr_out(record)
        out["is_current"] = True
        return out

    @staticmethod
    def _same_pr_wire(record: PurchaseRequest, qty: Decimal, amount: Decimal, payload: dict) -> bool:
        return (
            record.project_id == payload["project_id"]
            and record.site_id == payload["site_id"]
            and record.requested_by == payload["requested_by"]
            and record.cost_center == payload["cost_center"]
            and record.line_description == payload["line_description"]
            and _dec(record.quantity, "quantity") == qty
            and record.unit == payload["unit"]
            and _dec(record.estimated_amount, "estimated_amount") == amount
            and record.currency == payload["currency"]
            and record.required_by == payload["required_by"]
            and record.status == payload["status"]
            and _parse_dt(record.submitted_at, "submitted_at")
            == _parse_dt(payload["submitted_at"], "submitted_at")
        )

    @tool
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        version: int,
        supersedes_version: Optional[int],
        purchase_order_id: str,
        purchase_order_version: int,
        vendor_id: str,
        carrier: str,
        tracking_number: Optional[str],
        shipped_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        estimated_delivery: str,
        package_count: int,
        total_weight_lb: float,
        quantity_shipped: float,
        unit: Literal["EA", "SHEET", "KIT", "LB"],
        status: Literal["SHIPPED", "CORRECTED", "CANCELLED"],
    ) -> dict:
        """Import one Keystone Machine Works shipment-confirmation (SHIP) wire version.

        The confirmation is advance-ship evidence only: importing it records no custody and
        changes no received quantity or PO status. A shipment citing a superseded PO version,
        or one corrected after a receipt, is stored verbatim with a local review flag.

        Args:
            shipment_id: Shipment business identifier from the wire.
            version: Positive version integer; the highest version is current.
            supersedes_version: Immediately prior version, or null only on version 1.
            purchase_order_id: Cited purchase-order identifier.
            purchase_order_version: Cited PO version integer.
            vendor_id: Vendor identifier on the shipment.
            carrier: Carrier name as supplied.
            tracking_number: Carrier tracking number, or null until assigned.
            shipped_at: Timezone-aware shipment instant, not before the cited PO issue instant.
            estimated_delivery: Estimated delivery date, YYYY-MM-DD in America/New_York.
            package_count: Positive integer package count.
            total_weight_lb: Positive decimal total weight in pounds.
            quantity_shipped: Positive decimal shipped quantity.
            unit: One of EA, SHEET, KIT or LB; must match the cited PO version.
            status: SHIPPED, CORRECTED or CANCELLED; CANCELLED is terminal.

        Returns:
            The stored shipment version with every wire field plus review_flag, review_reason
            and is_current, or an error envelope when the wire is refused and nothing is written.
        """
        try:
            return self._import_shipment_confirmation(
                shipment_id, version, supersedes_version, purchase_order_id,
                purchase_order_version, vendor_id, carrier, tracking_number, shipped_at,
                estimated_delivery, package_count, total_weight_lb, quantity_shipped, unit,
                status,
            )
        except DeskError as exc:
            return exc.envelope()

    def _import_shipment_confirmation(
        self, shipment_id, version, supersedes_version, purchase_order_id,
        purchase_order_version, vendor_id, carrier, tracking_number, shipped_at,
        estimated_delivery, package_count, total_weight_lb, quantity_shipped, unit, status,
    ) -> dict:
        payload = {
            "shipment_id": shipment_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "purchase_order_id": purchase_order_id,
            "purchase_order_version": purchase_order_version,
            "vendor_id": vendor_id,
            "carrier": carrier,
            "tracking_number": tracking_number,
            "shipped_at": shipped_at,
            "estimated_delivery": estimated_delivery,
            "package_count": package_count,
            "total_weight_lb": total_weight_lb,
            "quantity_shipped": quantity_shipped,
            "unit": unit,
            "status": status,
        }
        _require_keys(payload, (
            "shipment_id", "version", "supersedes_version", "purchase_order_id",
            "purchase_order_version", "vendor_id", "carrier", "tracking_number",
            "shipped_at", "estimated_delivery", "package_count", "total_weight_lb",
            "quantity_shipped", "unit", "status",
        ))

        shipment_id = _req_str(shipment_id, "shipment_id")
        version = _req_int(version, "version")
        if supersedes_version is not None:
            supersedes_version = _req_int(supersedes_version, "supersedes_version")
        purchase_order_id = _req_str(purchase_order_id, "purchase_order_id")
        purchase_order_version = _req_int(purchase_order_version, "purchase_order_version")
        vendor_id = _req_str(vendor_id, "vendor_id")
        carrier = _req_str(carrier, "carrier")
        tracking_number = _optional_str(tracking_number, "tracking_number")
        shipped_at = _req_str(shipped_at, "shipped_at")
        estimated_delivery = _req_str(estimated_delivery, "estimated_delivery")
        package_count = _req_int(package_count, "package_count")
        weight = _dec(total_weight_lb, "total_weight_lb")
        qty_shipped = _dec(quantity_shipped, "quantity_shipped")
        unit = _req_str(unit, "unit")
        status = _req_str(status, "status")

        if status not in ("SHIPPED", "CORRECTED", "CANCELLED"):
            raise DeskError(
                "INVALID_STATUS", "status must be one of SHIPPED, CORRECTED, CANCELLED.", "status"
            )
        if unit not in UNIT_CODES:
            raise DeskError("INVALID_UNIT", "unit must be one of EA, SHEET, KIT, LB.", "unit")
        if weight <= 0:
            raise DeskError(
                "INVALID_WEIGHT", "total_weight_lb must be greater than zero.", "total_weight_lb"
            )
        if qty_shipped <= 0:
            raise DeskError(
                "INVALID_QUANTITY", "quantity_shipped must be greater than zero.", "quantity_shipped"
            )
        delivery_date = _parse_date(estimated_delivery, "estimated_delivery")
        shipped = _parse_dt(shipped_at, "shipped_at")
        if shipped > self._now():
            raise DeskError(
                "FUTURE_SHIPMENT",
                "shipped_at must not be later than current_time.",
                "shipped_at",
            )

        cited = self.config.purchase_orders.get(
            _version_key(purchase_order_id, purchase_order_version)
        )
        if cited is None:
            raise DeskError(
                "UNKNOWN_PO_VERSION",
                f"Purchase order {purchase_order_id} version {purchase_order_version} does not exist.",
                "purchase_order_version",
            )
        current_po = self._current_po(purchase_order_id)
        if current_po is None or current_po.status not in OPEN_PO:
            raise DeskError(
                "PO_NOT_OPEN",
                "A new shipment cannot be recorded against a closed or cancelled purchase order.",
                "purchase_order_id",
            )
        if vendor_id != cited.vendor_id:
            raise DeskError(
                "VENDOR_MISMATCH",
                f"Vendor {vendor_id} does not match the cited PO vendor {cited.vendor_id}.",
                "vendor_id",
            )
        if unit != cited.unit:
            raise DeskError(
                "UNIT_MISMATCH",
                f"unit must match the cited PO unit {cited.unit}.",
                "unit",
            )
        if shipped < _parse_dt(cited.issued_at, "issued_at"):
            raise DeskError(
                "SHIPPED_BEFORE_ISSUE",
                "shipped_at must not be earlier than the cited PO version issued_at.",
                "shipped_at",
            )

        rows = self._shipment_versions(shipment_id)
        existing = self.config.shipments.get(_version_key(shipment_id, version))
        if existing is not None:
            if self._same_ship_wire(existing, payload, qty_shipped, weight, shipped, delivery_date):
                raise DeskError(
                    "DUPLICATE_IMPORT",
                    "This exact shipment confirmation version has already been imported.",
                    "shipment_id",
                )
            raise DeskError(
                "VERSION_CONFLICT",
                f"Shipment {shipment_id} version {version} already exists with different values.",
                "version",
            )
        _check_terminal(rows[-1] if rows else None, TERMINAL_SHIP, "Shipment")
        _supersedes_ok(rows, version, supersedes_version)
        if not rows and status != "SHIPPED":
            raise DeskError(
                "INVALID_STATUS",
                "The first version of a shipment confirmation must have status SHIPPED.",
                "status",
            )
        if rows and status == "SHIPPED":
            raise DeskError(
                "INVALID_STATUS",
                "A later shipment version must be CORRECTED or CANCELLED.",
                "status",
            )
        if rows:
            prior = rows[-1]
            if (prior.purchase_order_id != purchase_order_id
                    or prior.vendor_id != vendor_id):
                raise DeskError(
                    "SUBJECT_KEY_CHANGED",
                    "purchase_order_id and vendor_id cannot change within one shipment_id.",
                    "purchase_order_id",
                )

        review_reason: Optional[str] = None
        if purchase_order_version != current_po.version:
            review_reason = "SHIPMENT_CITED_SUPERSEDED_PO_VERSION"

        receipts = [r for r in self._current_receipts_for_po(purchase_order_id)
                    if r.status in ("RECEIVED", "DISCREPANCY")]
        if receipts and rows:
            prior = rows[-1]
            if status == "CANCELLED" or qty_shipped < _dec(prior.quantity_shipped, "quantity_shipped"):
                review_reason = review_reason or "SHIPMENT_CHANGED_AFTER_RECEIPT"

        record = ShipmentConfirmation(
            shipment_id=shipment_id,
            version=version,
            supersedes_version=supersedes_version,
            purchase_order_id=purchase_order_id,
            purchase_order_version=purchase_order_version,
            vendor_id=vendor_id,
            carrier=carrier,
            tracking_number=tracking_number,
            shipped_at=shipped_at,
            estimated_delivery=delivery_date.isoformat(),
            package_count=package_count,
            total_weight_lb=_num(weight),
            quantity_shipped=_num(qty_shipped),
            unit=unit,
            status=status,
        )

        candidate = self.config.model_copy(deep=True)
        if review_reason is not None:
            record.review_flag = True
            record.review_reason = review_reason
        candidate.shipments[_version_key(shipment_id, version)] = record
        if review_reason == "SHIPMENT_CITED_SUPERSEDED_PO_VERSION":
            po_cur = _current(candidate.purchase_orders, purchase_order_id, "purchase_order_id")
            if po_cur is not None and po_cur.status in OPEN_PO:
                po_cur.review_flag = True
                po_cur.review_reason = review_reason
        if review_reason == "SHIPMENT_CHANGED_AFTER_RECEIPT":
            po_cur = _current(candidate.purchase_orders, purchase_order_id, "purchase_order_id")
            if po_cur is not None:
                po_cur.review_flag = True
                po_cur.review_reason = review_reason
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        if review_reason is not None:
            self._raise_conflict(
                review_reason,
                "SHIPMENT",
                shipment_id,
                f"Shipment {shipment_id} version {version} raises {review_reason} for "
                f"purchase order {purchase_order_id}; peer values were stored verbatim.",
                purchase_order_id,
            )
        out = self._ship_out(record)
        out["is_current"] = True
        return out

    @staticmethod
    def _same_ship_wire(record, payload, qty_shipped, weight, shipped, delivery_date) -> bool:
        return (
            record.purchase_order_id == payload["purchase_order_id"]
            and record.purchase_order_version == payload["purchase_order_version"]
            and record.vendor_id == payload["vendor_id"]
            and record.carrier == payload["carrier"]
            and record.tracking_number == payload["tracking_number"]
            and _parse_dt(record.shipped_at, "shipped_at") == shipped
            and record.estimated_delivery == delivery_date.isoformat()
            and record.package_count == payload["package_count"]
            and _dec(record.total_weight_lb, "total_weight_lb") == weight
            and _dec(record.quantity_shipped, "quantity_shipped") == qty_shipped
            and record.unit == payload["unit"]
            and record.status == payload["status"]
        )

    @tool
    def import_goods_receipt(
        self,
        receipt_id: str,
        version: int,
        supersedes_version: Optional[int],
        purchase_order_id: str,
        purchase_order_version: int,
        delivery_notice_id: str,
        delivery_notice_version: int,
        vendor_id: str,
        project_id: str,
        received_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        received_quantity: float,
        unit: Literal["EA", "SHEET", "KIT", "LB"],
        condition: Literal["ACCEPTED", "DAMAGED"],
        discrepancy_note: Optional[str],
        received_by: str,
        status: Literal["RECEIVED", "DISCREPANCY", "VOID"],
    ) -> dict:
        """Import one ShopOffice goods-receipt (GRC) wire version as custody evidence.

        Only a current RECEIVED or DISCREPANCY receipt contributes to the purchase order's
        received balance. A damaged, short or over-receipt must be DISCREPANCY with a note.
        A VOID version retires the receipt's contribution and remains readable; a VOID after the
        purchase order closes is accepted, flags the order for review and leaves it CLOSED.

        Args:
            receipt_id: GRC business identifier from the wire.
            version: Positive version integer; the highest version is current.
            supersedes_version: Immediately prior version, or null only on version 1.
            purchase_order_id: Cited purchase-order identifier.
            purchase_order_version: Cited PO version integer; must equal the PO version pinned by
                the cited delivery notice.
            delivery_notice_id: Cited inbound-delivery notice identifier.
            delivery_notice_version: Cited notice version integer.
            vendor_id: Vendor identifier; must match the purchase order.
            project_id: Project identifier; must match the purchase order.
            received_at: Timezone-aware custody instant, not before the shipment or notice.
            received_quantity: Positive decimal quantity physically received.
            unit: One of EA, SHEET, KIT or LB; must match the PO and shipment.
            condition: ACCEPTED or DAMAGED.
            discrepancy_note: Note required for DAMAGED, short or over-receipt; else null.
            received_by: Employee identifier of the dock receiver.
            status: RECEIVED, DISCREPANCY or VOID; VOID is terminal.

        Returns:
            The stored receipt version with every wire field plus is_current, or an error
            envelope when the wire is refused and nothing is written.
        """
        try:
            return self._import_goods_receipt(
                receipt_id, version, supersedes_version, purchase_order_id,
                purchase_order_version, delivery_notice_id, delivery_notice_version,
                vendor_id, project_id, received_at, received_quantity, unit, condition,
                discrepancy_note, received_by, status,
            )
        except DeskError as exc:
            return exc.envelope()

    def _import_goods_receipt(
        self, receipt_id, version, supersedes_version, purchase_order_id,
        purchase_order_version, delivery_notice_id, delivery_notice_version,
        vendor_id, project_id, received_at, received_quantity, unit, condition,
        discrepancy_note, received_by, status,
    ) -> dict:
        payload = {
            "receipt_id": receipt_id,
            "version": version,
            "supersedes_version": supersedes_version,
            "purchase_order_id": purchase_order_id,
            "purchase_order_version": purchase_order_version,
            "delivery_notice_id": delivery_notice_id,
            "delivery_notice_version": delivery_notice_version,
            "vendor_id": vendor_id,
            "project_id": project_id,
            "received_at": received_at,
            "received_quantity": received_quantity,
            "unit": unit,
            "condition": condition,
            "discrepancy_note": discrepancy_note,
            "received_by": received_by,
            "status": status,
        }
        _require_keys(payload, (
            "receipt_id", "version", "supersedes_version", "purchase_order_id",
            "purchase_order_version", "delivery_notice_id", "delivery_notice_version",
            "vendor_id", "project_id", "received_at", "received_quantity", "unit",
            "condition", "discrepancy_note", "received_by", "status",
        ))

        receipt_id = _req_str(receipt_id, "receipt_id")
        version = _req_int(version, "version")
        if supersedes_version is not None:
            supersedes_version = _req_int(supersedes_version, "supersedes_version")
        purchase_order_id = _req_str(purchase_order_id, "purchase_order_id")
        purchase_order_version = _req_int(purchase_order_version, "purchase_order_version")
        delivery_notice_id = _req_str(delivery_notice_id, "delivery_notice_id")
        delivery_notice_version = _req_int(delivery_notice_version, "delivery_notice_version")
        vendor_id = _req_str(vendor_id, "vendor_id")
        project_id = _req_str(project_id, "project_id")
        received_at = _req_str(received_at, "received_at")
        qty = _dec(received_quantity, "received_quantity")
        unit = _req_str(unit, "unit")
        condition = _req_str(condition, "condition")
        discrepancy_note = _optional_str(discrepancy_note, "discrepancy_note")
        received_by = _req_str(received_by, "received_by")
        status = _req_str(status, "status")

        if status not in ("RECEIVED", "DISCREPANCY", "VOID"):
            raise DeskError(
                "INVALID_STATUS", "status must be one of RECEIVED, DISCREPANCY, VOID.", "status"
            )
        if condition not in ("ACCEPTED", "DAMAGED"):
            raise DeskError("INVALID_CONDITION", "condition must be ACCEPTED or DAMAGED.", "condition")
        if unit not in UNIT_CODES:
            raise DeskError("INVALID_UNIT", "unit must be one of EA, SHEET, KIT, LB.", "unit")
        if qty <= 0:
            raise DeskError(
                "INVALID_QUANTITY", "received_quantity must be greater than zero.", "received_quantity"
            )
        received = _parse_dt(received_at, "received_at")
        if received > self._now():
            raise DeskError(
                "FUTURE_RECEIPT", "received_at must not be later than current_time.", "received_at"
            )
        if received_by not in self.config.employees:
            raise DeskError(
                "UNKNOWN_EMPLOYEE",
                f"received_by {received_by} is not a known employee reference.",
                "received_by",
            )

        rows = self._grc_versions(receipt_id)
        existing = self.config.goods_receipts.get(_version_key(receipt_id, version))
        if existing is not None:
            if self._same_grc_wire(existing, payload, qty, received):
                raise DeskError(
                    "DUPLICATE_IMPORT",
                    "This exact goods receipt version has already been imported.",
                    "receipt_id",
                )
            raise DeskError(
                "VERSION_CONFLICT",
                f"Goods receipt {receipt_id} version {version} already exists with different values.",
                "version",
            )
        _check_terminal(rows[-1] if rows else None, TERMINAL_GRC, "Goods receipt")
        _supersedes_ok(rows, version, supersedes_version)
        if not rows and status == "VOID":
            raise DeskError(
                "INVALID_STATUS",
                "The first version of a goods receipt cannot be VOID.",
                "status",
            )
        if rows:
            prior = rows[-1]
            if (prior.purchase_order_id != purchase_order_id
                    or prior.delivery_notice_id != delivery_notice_id
                    or prior.vendor_id != vendor_id
                    or prior.project_id != project_id):
                raise DeskError(
                    "SUBJECT_KEY_CHANGED",
                    "purchase_order_id, delivery_notice_id, vendor_id and project_id cannot change "
                    "within one receipt_id.",
                    "purchase_order_id",
                )

        po_version = self.config.purchase_orders.get(
            _version_key(purchase_order_id, purchase_order_version)
        )
        if po_version is None:
            raise DeskError(
                "UNKNOWN_PO_VERSION",
                f"Purchase order {purchase_order_id} version {purchase_order_version} does not exist.",
                "purchase_order_version",
            )
        current_po = self._current_po(purchase_order_id)
        if status != "VOID" and (current_po is None or current_po.status not in OPEN_PO):
            raise DeskError(
                "PO_NOT_OPEN",
                "A goods receipt must cite an open purchase order (ISSUED or CORRECTED).",
                "purchase_order_id",
            )
        idn = self.config.delivery_notices.get(
            _version_key(delivery_notice_id, delivery_notice_version)
        )
        if idn is None:
            raise DeskError(
                "UNKNOWN_DELIVERY_NOTICE",
                f"Delivery notice {delivery_notice_id} version {delivery_notice_version} does not exist.",
                "delivery_notice_version",
            )
        if idn.status == "CANCELLED":
            raise DeskError(
                "NOTICE_CANCELLED",
                f"Delivery notice {delivery_notice_id} version {delivery_notice_version} is CANCELLED "
                "and cannot be received against.",
                "delivery_notice_id",
            )
        if idn.purchase_order_id != purchase_order_id:
            raise DeskError(
                "NOTICE_PO_MISMATCH",
                "The cited delivery notice was issued for a different purchase order.",
                "delivery_notice_id",
            )
        if purchase_order_version != idn.purchase_order_version:
            raise DeskError(
                "NOTICE_PO_VERSION_MISMATCH",
                f"The cited delivery notice {delivery_notice_id} version "
                f"{delivery_notice_version} pins purchase order version "
                f"{idn.purchase_order_version}; a goods receipt must cite that same purchase order "
                "version, or the notice must first be CORRECTed onto the newer version.",
                "purchase_order_version",
            )
        if vendor_id != po_version.vendor_id:
            raise DeskError(
                "VENDOR_MISMATCH",
                f"Vendor {vendor_id} does not match the purchase order vendor {po_version.vendor_id}.",
                "vendor_id",
            )
        if project_id != po_version.project_id:
            raise DeskError(
                "PROJECT_MISMATCH",
                f"Project {project_id} does not match the purchase order project {po_version.project_id}.",
                "project_id",
            )
        shipment = self.config.shipments.get(
            _version_key(idn.shipment_id, idn.shipment_version)
        )
        if shipment is not None:
            if unit != shipment.unit:
                raise DeskError(
                    "UNIT_MISMATCH", f"unit must match the shipment unit {shipment.unit}.", "unit"
                )
            if received < _parse_dt(shipment.shipped_at, "shipped_at"):
                raise DeskError(
                    "RECEIPT_BEFORE_SHIPMENT",
                    "received_at must not be earlier than the cited shipment's shipped_at.",
                    "received_at",
                )
        if unit != po_version.unit:
            raise DeskError(
                "UNIT_MISMATCH", f"unit must match the purchase order unit {po_version.unit}.", "unit"
            )
        if received < _parse_dt(idn.issued_at, "issued_at"):
            raise DeskError(
                "RECEIPT_BEFORE_NOTICE",
                "received_at must not be earlier than the delivery notice issued_at.",
                "received_at",
            )

        # Discrepancy rules (G5). Compute the contribution the receipt would add.
        prior_contribution = Decimal(0)
        if rows and rows[-1].status in ("RECEIVED", "DISCREPANCY"):
            prior_contribution = _dec(rows[-1].received_quantity, "received_quantity")
        other_contribution = self._received_quantity(purchase_order_id) - prior_contribution
        projected = other_contribution + (qty if status in ("RECEIVED", "DISCREPANCY") else Decimal(0))
        ordered = _dec(po_version.quantity, "quantity")
        shipped_qty = (
            _dec(shipment.quantity_shipped, "quantity_shipped") if shipment is not None else ordered
        )
        mismatched = qty != shipped_qty
        over = projected > ordered

        if status == "VOID":
            record = GoodsReceipt(
                receipt_id=receipt_id,
                version=version,
                supersedes_version=supersedes_version,
                purchase_order_id=purchase_order_id,
                purchase_order_version=purchase_order_version,
                delivery_notice_id=delivery_notice_id,
                delivery_notice_version=delivery_notice_version,
                vendor_id=vendor_id,
                project_id=project_id,
                received_at=received_at,
                received_quantity=_num(qty, "received_quantity"),
                unit=unit,
                condition=condition,
                discrepancy_note=discrepancy_note,
                received_by=received_by,
                status="VOID",
            )
            candidate = self.config.model_copy(deep=True)
            candidate.goods_receipts[_version_key(receipt_id, version)] = record
            voided_after_close = current_po is not None and current_po.status == "CLOSED"
            if voided_after_close:
                po_cur = _current(candidate.purchase_orders, purchase_order_id, "purchase_order_id")
                if po_cur is not None:
                    po_cur.review_flag = True
                    po_cur.review_reason = "RECEIPT_VOIDED_AFTER_CLOSE"
                candidate.conflict_seq += 1
                conflict_id = f"ECF-{candidate.conflict_seq:04d}"
                candidate.evidence_conflicts[conflict_id] = EvidenceConflict(
                    conflict_id=conflict_id,
                    reason="RECEIPT_VOIDED_AFTER_CLOSE",
                    subject_type="GOODS_RECEIPT",
                    subject_id=receipt_id,
                    purchase_order_id=purchase_order_id,
                    detail=(
                        f"Receipt {receipt_id} version {version} voids a receipt after purchase "
                        f"order {purchase_order_id} closed; the PO stays CLOSED and the balance may "
                        "be re-committed only by a fresh purchase order."
                    ),
                    raised_at=self.config.current_time,
                )
            validated = MainModel(**candidate.model_dump())
            self.config = validated
            out = self._grc_out(record)
            out["is_current"] = True
            return out

        if condition == "DAMAGED" or mismatched or over:
            if status != "DISCREPANCY":
                raise DeskError(
                    "DISCREPANCY_REQUIRED",
                    "A damaged, short or over-receipt must be recorded with status DISCREPANCY.",
                    "status",
                )
            if not discrepancy_note:
                raise DeskError(
                    "DISCREPANCY_NOTE_REQUIRED",
                    "A short, damaged or over-receipt must be recorded as DISCREPANCY with a "
                    "discrepancy_note.",
                    "discrepancy_note",
                )
        else:
            if status != "RECEIVED":
                raise DeskError(
                    "INVALID_STATUS",
                    "A full accepted receipt must be recorded with status RECEIVED.",
                    "status",
                )
            if discrepancy_note is not None:
                raise DeskError(
                    "UNEXPECTED_NOTE",
                    "A RECEIVED receipt must carry a null discrepancy_note.",
                    "discrepancy_note",
                )

        record = GoodsReceipt(
            receipt_id=receipt_id,
            version=version,
            supersedes_version=supersedes_version,
            purchase_order_id=purchase_order_id,
            purchase_order_version=purchase_order_version,
            delivery_notice_id=delivery_notice_id,
            delivery_notice_version=delivery_notice_version,
            vendor_id=vendor_id,
            project_id=project_id,
            received_at=received_at,
            received_quantity=_num(qty),
            unit=unit,
            condition=condition,
            discrepancy_note=discrepancy_note,
            received_by=received_by,
            status=status,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.goods_receipts[_version_key(receipt_id, version)] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        out = self._grc_out(record)
        out["is_current"] = True
        return out

    @staticmethod
    def _same_grc_wire(record: GoodsReceipt, payload: dict, qty: Decimal, received: datetime) -> bool:
        return (
            record.purchase_order_id == payload["purchase_order_id"]
            and record.purchase_order_version == payload["purchase_order_version"]
            and record.delivery_notice_id == payload["delivery_notice_id"]
            and record.delivery_notice_version == payload["delivery_notice_version"]
            and record.vendor_id == payload["vendor_id"]
            and record.project_id == payload["project_id"]
            and _parse_dt(record.received_at, "received_at") == received
            and _dec(record.received_quantity, "received_quantity") == qty
            and record.unit == payload["unit"]
            and record.condition == payload["condition"]
            and record.discrepancy_note == payload["discrepancy_note"]
            and record.received_by == payload["received_by"]
            and record.status == payload["status"]
        )

    # ===================================================================
    # Producing edges
    # ===================================================================

    @tool
    def export_purchase_order(
        self,
        change_type: Literal["ISSUE", "CORRECT", "CANCEL", "CLOSE"],
        purchase_order_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        vendor_id: Optional[str] = None,
        ship_to_site_id: Optional[str] = None,
        quantity: Optional[float] = None,
        unit: Optional[Literal["EA", "SHEET", "KIT", "LB"]] = None,
        unit_price: Optional[float] = None,
        currency: Literal["USD"] = "USD",
        payment_terms: Literal["NET_30"] = "NET_30",
        promised_ship_date: Optional[str] = None,
        issued_at: Annotated[
            Optional[str], Field(json_schema_extra={"format": "date-time"})
        ] = None,
    ) -> dict:
        """Issue, correct, cancel or close a versioned purchase order and export the wire.

        ISSUE allocates a new PO identifier from a current non-withdrawn request and requires a
        current APPROVED vendor approval whose vendor, category and site match and whose
        effective window contains the current America/New_York date. CORRECT creates the next
        version of the same order; vendor, ship-to site and originating request cannot change.
        CANCEL is refused once a current receipt or a live shipment exists; CLOSE requires the
        full ordered quantity received with no open discrepancy.

        Args:
            change_type: ISSUE, CORRECT, CANCEL or CLOSE.
            purchase_order_id: Existing PO identifier for CORRECT, CANCEL and CLOSE; omit on ISSUE.
            request_id: Request identifier for ISSUE; on other actions it must equal the PO's.
            request_version: Request version to cite; on CORRECT it may be updated to the current one.
            vendor_id: Approved vendor for ISSUE; must not change on CORRECT.
            ship_to_site_id: Ship-to site for ISSUE; must not change on CORRECT.
            quantity: Positive decimal ordered quantity; required on ISSUE.
            unit: One of EA, SHEET, KIT or LB; must match the cited request unit.
            unit_price: Positive decimal USD unit price; required on ISSUE.
            currency: USD only; defaults to USD.
            payment_terms: Supported payment term, NET_30; defaults to NET_30.
            promised_ship_date: Promised ship date, YYYY-MM-DD in America/New_York.
            issued_at: Omit on ISSUE to use current_time; on CORRECT omit to preserve, or supply
                only to correct a wrong original issue instant.

        Returns:
            The exported PO wire (status ISSUED, CORRECTED, CANCELLED or CLOSED) with no local
            audit fields, or an error envelope when the request is refused and nothing is written.
        """
        try:
            return self._export_purchase_order(
                change_type, purchase_order_id, request_id, request_version, vendor_id,
                ship_to_site_id, quantity, unit, unit_price, currency, payment_terms,
                promised_ship_date, issued_at,
            )
        except DeskError as exc:
            return exc.envelope()

    def _export_purchase_order(
        self, change_type, purchase_order_id, request_id, request_version, vendor_id,
        ship_to_site_id, quantity, unit, unit_price, currency, payment_terms,
        promised_ship_date, issued_at,
    ) -> dict:
        if change_type not in ("ISSUE", "CORRECT", "CANCEL", "CLOSE"):
            raise DeskError(
                "INVALID_CHANGE_TYPE",
                "change_type must be ISSUE, CORRECT, CANCEL or CLOSE.",
                "change_type",
            )
        if currency is None:
            currency = "USD"
        if payment_terms is None:
            payment_terms = "NET_30"
        if not isinstance(currency, str) or currency != CURRENCY_USD:
            raise DeskError("INVALID_CURRENCY", "currency must be USD.", "currency")
        if not isinstance(payment_terms, str) or payment_terms not in PAYMENT_TERMS:
            raise DeskError(
                "INVALID_PAYMENT_TERMS", "payment_terms must be NET_30.", "payment_terms"
            )
        if unit is not None and (not isinstance(unit, str) or unit not in UNIT_CODES):
            raise DeskError("INVALID_UNIT", "unit must be one of EA, SHEET, KIT, LB.", "unit")
        # Reject non-finite numerics for every action before any state work is done.
        if quantity is not None:
            _dec(quantity, "quantity")
        if unit_price is not None:
            _dec(unit_price, "unit_price")

        if change_type == "ISSUE":
            if purchase_order_id is not None:
                raise DeskError(
                    "UNEXPECTED_FIELD",
                    "purchase_order_id must be omitted on ISSUE; the export allocates it.",
                    "purchase_order_id",
                )
            return self._issue_po(
                request_id, request_version, vendor_id, ship_to_site_id, quantity, unit,
                unit_price, currency, payment_terms, promised_ship_date, issued_at,
            )
        return self._change_po(
            change_type, purchase_order_id, request_id, request_version, vendor_id,
            ship_to_site_id, quantity, unit, unit_price, currency, payment_terms,
            promised_ship_date, issued_at,
        )

    def _issue_po(self, request_id, request_version, vendor_id, ship_to_site_id, quantity,
                  unit, unit_price, currency, payment_terms, promised_ship_date, issued_at) -> dict:
        for name, value in (
            ("request_id", request_id),
            ("vendor_id", vendor_id),
            ("ship_to_site_id", ship_to_site_id),
            ("unit", unit),
            ("promised_ship_date", promised_ship_date),
        ):
            if value is None:
                raise DeskError(
                    "MISSING_FIELD", f"{name} is required when change_type is ISSUE.", name
                )
        if quantity is None:
            raise DeskError("MISSING_FIELD", "quantity is required when change_type is ISSUE.", "quantity")
        if unit_price is None:
            raise DeskError(
                "MISSING_FIELD", "unit_price is required when change_type is ISSUE.", "unit_price"
            )

        request_id = _req_str(request_id, "request_id")
        request_version = (
            _req_int(request_version, "request_version") if request_version is not None else None
        )
        vendor_id = _req_str(vendor_id, "vendor_id")
        ship_to_site_id = _req_str(ship_to_site_id, "ship_to_site_id")
        unit = _req_str(unit, "unit")
        promised_ship_date = _req_str(promised_ship_date, "promised_ship_date")
        qty = _dec(quantity, "quantity")
        price = _dec(unit_price, "unit_price")

        if qty <= 0:
            raise DeskError("INVALID_QUANTITY", "quantity must be greater than zero.", "quantity")
        if price <= 0:
            raise DeskError("INVALID_UNIT_PRICE", "unit_price must be greater than zero.", "unit_price")
        promised = _parse_date(promised_ship_date, "promised_ship_date")
        if promised < _local_date(self.config.current_time):
            raise DeskError(
                "INVALID_PROMISED_DATE",
                "promised_ship_date must not be earlier than the purchase-order issue date.",
                "promised_ship_date",
            )

        vendor = self._vendor(vendor_id)
        if ship_to_site_id not in self.config.sites:
            raise DeskError(
                "UNKNOWN_SITE",
                f"ship_to_site_id {ship_to_site_id} is not a known site reference.",
                "ship_to_site_id",
            )

        pr = self._current_request(request_id)
        if pr is None:
            raise DeskError(
                "UNKNOWN_REQUEST",
                f"Purchase request {request_id} has not been imported.",
                "request_id",
            )
        if request_version is not None and request_version != pr.version:
            raise DeskError(
                "REQUEST_VERSION_NOT_CURRENT",
                f"Purchase request {request_id} version {request_version} is not current; "
                f"the current version is {pr.version}.",
                "request_version",
            )
        if pr.status == "WITHDRAWN":
            raise DeskError(
                "REQUEST_WITHDRAWN",
                f"Purchase request {request_id} version {pr.version} is WITHDRAWN and cannot be ordered.",
                "request_id",
            )
        if unit != pr.unit:
            raise DeskError(
                "UNIT_MISMATCH", f"unit must match the request unit {pr.unit}.", "unit"
            )
        if pr.site_id != ship_to_site_id:
            raise DeskError(
                "SITE_MISMATCH",
                f"ship_to_site_id must match the request site {pr.site_id}.",
                "ship_to_site_id",
            )
        remaining = _dec(pr.quantity, "quantity") - self._open_po_quantity_for_request(request_id, None)
        if qty > remaining:
            raise DeskError(
                "REQUEST_QUANTITY_EXCEEDED",
                f"Open purchase orders already consume this request; at most {remaining} {pr.unit} "
                "remains orderable.",
                "quantity",
            )

        on_date = _local_date(self.config.current_time)
        approval = self._approval_for(vendor_id, ship_to_site_id, vendor.category, on_date)
        if approval is None:
            raise DeskError(
                "APPROVAL_NOT_CURRENT",
                "No current APPROVED vendor approval matches this vendor, category, site and issue "
                "date. A vendor master status does not authorize a purchase order.",
                "vendor_id",
            )

        issue_instant = self.config.current_time
        if issued_at is not None:
            raise DeskError(
                "ISSUED_AT_NOT_ALLOWED",
                "issued_at must be omitted on ISSUE; the export stamps current_time.",
                "issued_at",
            )

        amount = qty * price
        po_id = self._allocate_po_id()
        record = PurchaseOrder(
            purchase_order_id=po_id,
            version=1,
            supersedes_version=None,
            request_id=request_id,
            request_version=pr.version,
            vendor_id=vendor_id,
            vendor_name=vendor.vendor_name,
            project_id=pr.project_id,
            ship_to_site_id=ship_to_site_id,
            line_description=pr.line_description,
            quantity=_num(qty, "quantity"),
            unit=unit,
            unit_price=_num(price, "unit_price"),
            amount=_num(amount, "amount"),
            currency=currency,
            payment_terms=payment_terms,
            promised_ship_date=promised.isoformat(),
            status="ISSUED",
            issued_at=issue_instant,
            schedule_risk=promised > _parse_date(pr.required_by, "required_by"),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.purchase_orders[_version_key(po_id, 1)] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_po(record)

    def _change_po(self, change_type, purchase_order_id, request_id, request_version, vendor_id,
                   ship_to_site_id, quantity, unit, unit_price, currency, payment_terms,
                   promised_ship_date, issued_at) -> dict:
        if purchase_order_id is None:
            raise DeskError(
                "MISSING_FIELD",
                f"purchase_order_id is required when change_type is {change_type}.",
                "purchase_order_id",
            )
        purchase_order_id = _req_str(purchase_order_id, "purchase_order_id")
        versions = self._po_versions(purchase_order_id)
        if not versions:
            raise DeskError(
                "UNKNOWN_PURCHASE_ORDER",
                f"Purchase order {purchase_order_id} does not exist.",
                "purchase_order_id",
            )
        current = versions[-1]
        if current.status in TERMINAL_PO:
            raise DeskError(
                "TERMINAL_RECORD",
                f"Purchase order {purchase_order_id} version {current.version} is {current.status} "
                "and admits no higher version.",
                "purchase_order_id",
            )
        if request_id is not None and request_id != current.request_id:
            raise DeskError(
                "SUBJECT_KEY_CHANGED",
                "request_id is a subject key of the purchase order; cancel it and issue a new one.",
                "request_id",
            )
        if vendor_id is not None and vendor_id != current.vendor_id:
            raise DeskError(
                "SUBJECT_KEY_CHANGED",
                "vendor_id is a subject key of the purchase order; cancel it and issue a new one.",
                "vendor_id",
            )
        if ship_to_site_id is not None and ship_to_site_id != current.ship_to_site_id:
            raise DeskError(
                "SUBJECT_KEY_CHANGED",
                "ship_to_site_id is a subject key of the purchase order; cancel it and issue a new "
                "one.",
                "ship_to_site_id",
            )

        if change_type == "CANCEL":
            return self._cancel_po(current)
        if change_type == "CLOSE":
            return self._close_po(current)
        return self._correct_po(
            current, request_version, quantity, unit, unit_price, currency, payment_terms,
            promised_ship_date, issued_at,
        )

    def _cancel_po(self, current: PurchaseOrder) -> dict:
        receipts = [
            r for r in self._current_receipts_for_po(current.purchase_order_id)
            if r.status in ("RECEIVED", "DISCREPANCY")
        ]
        if receipts:
            raise DeskError(
                "RECEIPT_EXISTS",
                "Purchase order "
                f"{current.purchase_order_id} already has goods receipt {receipts[0].receipt_id} "
                "in effect, so it cannot be cancelled.",
                "purchase_order_id",
            )
        live_shipments = [
            s for s in self._current_shipments_for_po(current.purchase_order_id)
            if s.status in ("SHIPPED", "CORRECTED")
        ]
        if live_shipments:
            raise DeskError(
                "SHIPMENT_IN_EFFECT",
                "Purchase order "
                f"{current.purchase_order_id} has shipment {live_shipments[0].shipment_id} still in "
                "effect; cancel the shipment or receive it before cancelling the order.",
                "purchase_order_id",
            )
        return self._write_po_terminal(current, "CANCELLED")

    def _close_po(self, current: PurchaseOrder) -> dict:
        receipts = self._current_receipts_for_po(current.purchase_order_id)
        discrepancies = [r for r in receipts if r.status == "DISCREPANCY"]
        if discrepancies:
            raise DeskError(
                "OPEN_DISCREPANCY",
                "Purchase order "
                f"{current.purchase_order_id} has open discrepancy receipt "
                f"{discrepancies[0].receipt_id}; close it only after the discrepancy is resolved.",
                "purchase_order_id",
            )
        received = self._received_quantity(current.purchase_order_id)
        ordered = _dec(current.quantity, "quantity")
        if received != ordered:
            raise DeskError(
                "QUANTITY_NOT_FULLY_RECEIVED",
                f"Purchase order {current.purchase_order_id} has received {received} of {ordered} "
                f"{current.unit}; a close requires the full ordered quantity.",
                "purchase_order_id",
            )
        return self._write_po_terminal(current, "CLOSED")

    def _write_po_terminal(self, current: PurchaseOrder, status: str) -> dict:
        record = PurchaseOrder(
            **{
                **self._wire_po(current),
                "version": current.version + 1,
                "supersedes_version": current.version,
                "status": status,
                "schedule_risk": current.schedule_risk,
                "review_flag": current.review_flag,
                "review_reason": current.review_reason,
            }
        )
        candidate = self.config.model_copy(deep=True)
        candidate.purchase_orders[
            _version_key(current.purchase_order_id, record.version)
        ] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_po(record)

    def _correct_po(self, current, request_version, quantity, unit, unit_price, currency,
                    payment_terms, promised_ship_date, issued_at) -> dict:
        if (quantity is None and unit is None and unit_price is None
                and promised_ship_date is None and request_version is None
                and issued_at is None and currency == current.currency
                and payment_terms == current.payment_terms):
            raise DeskError(
                "NOTHING_TO_CORRECT",
                "A CORRECT version must change at least one wire field.",
                "change_type",
            )

        pr = self._current_request(current.request_id)
        if pr is None:
            raise DeskError(
                "UNKNOWN_REQUEST",
                f"Purchase request {current.request_id} has not been imported.",
                "request_id",
            )
        if request_version is not None:
            target_version = _req_int(request_version, "request_version")
            if target_version != pr.version:
                raise DeskError(
                    "REQUEST_VERSION_NOT_CURRENT",
                    f"Purchase request {current.request_id} version {target_version} is not current; "
                    f"the current version is {pr.version}.",
                    "request_version",
                )
        if pr.status == "WITHDRAWN":
            raise DeskError(
                "REQUEST_WITHDRAWN",
                f"Purchase request {current.request_id} version {pr.version} is WITHDRAWN; only a "
                "CANCELLED purchase order may follow.",
                "request_id",
            )

        qty = _dec(current.quantity, "quantity") if quantity is None else _dec(quantity, "quantity")
        price = _dec(current.unit_price, "unit_price") if unit_price is None else _dec(unit_price, "unit_price")
        new_unit = current.unit if unit is None else _req_str(unit, "unit")
        promised_text = current.promised_ship_date if promised_ship_date is None else _req_str(
            promised_ship_date, "promised_ship_date"
        )
        promised = _parse_date(promised_text, "promised_ship_date")

        if qty <= 0:
            raise DeskError("INVALID_QUANTITY", "quantity must be greater than zero.", "quantity")
        if price <= 0:
            raise DeskError("INVALID_UNIT_PRICE", "unit_price must be greater than zero.", "unit_price")
        if new_unit != pr.unit:
            raise DeskError("UNIT_MISMATCH", f"unit must match the request unit {pr.unit}.", "unit")
        if new_unit != current.unit:
            raise DeskError(
                "SUBJECT_KEY_CHANGED",
                "The ordered unit is part of the commitment identity; cancel this order and issue a "
                "new one to change it.",
                "unit",
            )

        vendor = self._vendor(current.vendor_id)
        on_date = _local_date(self.config.current_time)
        approval = self._approval_for(
            current.vendor_id, current.ship_to_site_id, vendor.category, on_date
        )
        if approval is None:
            raise DeskError(
                "APPROVAL_NOT_CURRENT",
                "No current APPROVED vendor approval matches this vendor, category, site and current "
                "date; only a CANCELLED version may follow an approval lapse.",
                "vendor_id",
            )

        previous_qty = _dec(current.quantity, "quantity")
        if qty > previous_qty:
            existing_open = self._open_po_quantity_for_request(
                current.request_id, current.purchase_order_id
            )
            remaining = _dec(pr.quantity, "quantity") - existing_open
            if qty > remaining:
                raise DeskError(
                    "REQUEST_QUANTITY_EXCEEDED",
                    f"Open purchase orders already consume this request; at most {remaining} "
                    f"{pr.unit} remains orderable.",
                    "quantity",
                )

        issue_text = current.issued_at
        if issued_at is not None:
            supplied = _parse_dt(issued_at, "issued_at")
            if supplied > self._now():
                raise DeskError(
                    "FUTURE_ISSUE",
                    "A corrected issued_at must not be later than current_time.",
                    "issued_at",
                )
            issue_text = issued_at

        record = PurchaseOrder(
            purchase_order_id=current.purchase_order_id,
            version=current.version + 1,
            supersedes_version=current.version,
            request_id=current.request_id,
            request_version=pr.version,
            vendor_id=current.vendor_id,
            vendor_name=current.vendor_name,
            project_id=pr.project_id,
            ship_to_site_id=current.ship_to_site_id,
            line_description=pr.line_description,
            quantity=_num(qty, "quantity"),
            unit=new_unit,
            unit_price=_num(price, "unit_price"),
            amount=_num(qty * price, "amount"),
            currency=currency,
            payment_terms=payment_terms,
            promised_ship_date=promised.isoformat(),
            status="CORRECTED",
            issued_at=issue_text,
            schedule_risk=promised > _parse_date(pr.required_by, "required_by"),
        )
        record.review_flag = current.review_flag
        record.review_reason = current.review_reason
        candidate = self.config.model_copy(deep=True)
        candidate.purchase_orders[
            _version_key(current.purchase_order_id, record.version)
        ] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_po(record)

    @tool
    def export_inbound_delivery(
        self,
        notice_action: Literal["CREATE", "CORRECT", "MARK_ARRIVED", "CANCEL"],
        delivery_notice_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
        shipment_version: Optional[int] = None,
        purchase_order_version: Optional[int] = None,
        issued_at: Annotated[
            Optional[str], Field(json_schema_extra={"format": "date-time"})
        ] = None,
    ) -> dict:
        """Create, correct, mark arrived or cancel the inbound-delivery notice (IDN) sent to ShopOffice.

        CREATE allocates a new notice from a current non-cancelled shipment whose purchase order
        is still ISSUED or CORRECTED, copying expected delivery, package count and weight from
        that shipment. CORRECT publishes a new version of the same notice. MARK_ARRIVED requires
        a current goods receipt for the notice; CANCEL requires the cited shipment to be
        cancelled and no live receipt. CREATE and CORRECT never record custody.

        Args:
            notice_action: CREATE, CORRECT, MARK_ARRIVED or CANCEL.
            delivery_notice_id: Existing notice identifier for CORRECT, MARK_ARRIVED and CANCEL.
            shipment_id: Current shipment identifier for CREATE and CORRECT.
            shipment_version: Shipment version; when supplied it must be the current version.
            purchase_order_version: PO version to cite; on CORRECT an optional current PO version.
            issued_at: Omit on CREATE to use current_time; on CORRECT omit to preserve, or supply
                only to correct a wrong original issue instant.

        Returns:
            The exported notice wire (status IN_TRANSIT, ARRIVED or CANCELLED) with no local audit
            fields, or an error envelope when the action is refused and nothing is written.
        """
        try:
            return self._export_inbound_delivery(
                notice_action, delivery_notice_id, shipment_id, shipment_version,
                purchase_order_version, issued_at,
            )
        except DeskError as exc:
            return exc.envelope()

    def _export_inbound_delivery(self, notice_action, delivery_notice_id, shipment_id,
                                 shipment_version, purchase_order_version, issued_at) -> dict:
        if notice_action not in ("CREATE", "CORRECT", "MARK_ARRIVED", "CANCEL"):
            raise DeskError(
                "INVALID_NOTICE_ACTION",
                "notice_action must be CREATE, CORRECT, MARK_ARRIVED or CANCEL.",
                "notice_action",
            )
        if notice_action == "CREATE":
            if delivery_notice_id is not None:
                raise DeskError(
                    "UNEXPECTED_FIELD",
                    "delivery_notice_id must be omitted on CREATE; the console allocates it.",
                    "delivery_notice_id",
                )
            return self._create_idn(shipment_id, shipment_version, purchase_order_version, issued_at)

        if delivery_notice_id is None:
            raise DeskError(
                "MISSING_FIELD",
                f"delivery_notice_id is required when notice_action is {notice_action}.",
                "delivery_notice_id",
            )
        delivery_notice_id = _req_str(delivery_notice_id, "delivery_notice_id")
        versions = self._idn_versions(delivery_notice_id)
        if not versions:
            raise DeskError(
                "UNKNOWN_DELIVERY_NOTICE",
                f"Delivery notice {delivery_notice_id} does not exist.",
                "delivery_notice_id",
            )
        current = versions[-1]
        if current.status in TERMINAL_IDN:
            raise DeskError(
                "TERMINAL_RECORD",
                f"Delivery notice {delivery_notice_id} version {current.version} is CANCELLED and "
                "admits no higher version.",
                "delivery_notice_id",
            )
        if shipment_id is not None and shipment_id != current.shipment_id:
            raise DeskError(
                "SUBJECT_KEY_CHANGED",
                "shipment_id cannot change within one delivery_notice_id.",
                "shipment_id",
            )

        if notice_action == "CORRECT":
            return self._correct_idn(
                current, shipment_version, purchase_order_version, issued_at
            )
        if notice_action == "MARK_ARRIVED":
            return self._mark_idn_arrived(current)
        return self._cancel_idn(current)

    def _create_idn(self, shipment_id, shipment_version, purchase_order_version, issued_at) -> dict:
        if shipment_id is None:
            raise DeskError(
                "MISSING_FIELD",
                "shipment_id is required when notice_action is CREATE.",
                "shipment_id",
            )
        shipment_id = _req_str(shipment_id, "shipment_id")
        current_ship = self._current_shipment(shipment_id)
        if current_ship is None or current_ship.status not in ("SHIPPED", "CORRECTED"):
            raise DeskError(
                "NO_CURRENT_SHIPMENT",
                "An inbound-delivery notice requires a current, non-cancelled shipment version.",
                "shipment_id",
            )
        if shipment_version is not None:
            supplied = _req_int(shipment_version, "shipment_version")
            if supplied != current_ship.version:
                raise DeskError(
                    "SHIPMENT_VERSION_NOT_CURRENT",
                    f"Shipment {shipment_id} version {supplied} is not current; the current version "
                    f"is {current_ship.version}.",
                    "shipment_version",
                )
        if issued_at is not None:
            raise DeskError(
                "ISSUED_AT_NOT_ALLOWED",
                "issued_at must be omitted on CREATE; the export stamps current_time.",
                "issued_at",
            )

        current_po = self._current_po(current_ship.purchase_order_id)
        if current_po is None or current_po.status not in OPEN_PO:
            raise DeskError(
                "PO_NOT_OPEN",
                "An inbound-delivery notice requires a purchase order that is still ISSUED or "
                "CORRECTED.",
                "shipment_id",
            )
        po_version_number = current_ship.purchase_order_version
        if purchase_order_version is not None:
            requested = _req_int(purchase_order_version, "purchase_order_version")
            if requested != current_po.version:
                raise DeskError(
                    "PO_VERSION_NOT_CURRENT",
                    f"purchase_order_version {requested} is not the current PO version "
                    f"{current_po.version}.",
                    "purchase_order_version",
                )
            po_version_number = requested

        cited_po = self.config.purchase_orders.get(
            _version_key(current_ship.purchase_order_id, po_version_number)
        )
        if cited_po is None:
            raise DeskError(
                "UNKNOWN_PO_VERSION",
                f"Purchase order {current_ship.purchase_order_id} version {po_version_number} does "
                "not exist.",
                "purchase_order_version",
            )
        if current_ship.unit != cited_po.unit:
            raise DeskError(
                "UNIT_MISMATCH", f"unit must match the purchase order unit {cited_po.unit}.", "unit"
            )
        if _dec(current_ship.quantity_shipped, "quantity_shipped") <= 0:
            raise DeskError(
                "INVALID_QUANTITY", "quantity_shipped must be greater than zero.", "shipment_id"
            )

        review_reason: Optional[str] = None
        if po_version_number != current_po.version:
            review_reason = "SHIPMENT_CITED_SUPERSEDED_PO_VERSION"
        if _dec(current_ship.quantity_shipped, "quantity_shipped") > _dec(
            cited_po.quantity, "quantity"
        ):
            review_reason = review_reason or "OVER_SHIPMENT_AGAINST_PO"

        idn_id = self._allocate_idn_id()
        record = InboundDeliveryNotice(
            delivery_notice_id=idn_id,
            version=1,
            supersedes_version=None,
            purchase_order_id=current_ship.purchase_order_id,
            purchase_order_version=po_version_number,
            shipment_id=current_ship.shipment_id,
            shipment_version=current_ship.version,
            vendor_id=current_ship.vendor_id,
            ship_to_site_id=cited_po.ship_to_site_id,
            expected_delivery=current_ship.estimated_delivery,
            package_count=current_ship.package_count,
            total_weight_lb=current_ship.total_weight_lb,
            status="IN_TRANSIT",
            issued_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        if review_reason is not None:
            record.review_flag = True
            record.review_reason = review_reason
        candidate.delivery_notices[_version_key(idn_id, 1)] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_idn(record)

    def _correct_idn(self, current: InboundDeliveryNotice, shipment_version,
                     purchase_order_version, issued_at) -> dict:
        live_receipts = [
            r for r in self._current_receipts_for_po(current.purchase_order_id)
            if r.status in ("RECEIVED", "DISCREPANCY")
            and r.delivery_notice_id == current.delivery_notice_id
        ]
        if live_receipts:
            raise DeskError(
                "RECEIPT_EXISTS",
                "Delivery notice "
                f"{current.delivery_notice_id} already has receipt {live_receipts[0].receipt_id} in "
                "effect and cannot be corrected.",
                "delivery_notice_id",
            )
        current_po = self._current_po(current.purchase_order_id)
        if current_po is None or current_po.status not in OPEN_PO:
            raise DeskError(
                "PO_NOT_OPEN",
                "Correcting a delivery notice requires a purchase order that is still ISSUED or "
                "CORRECTED.",
                "delivery_notice_id",
            )

        ship = self._current_shipment(current.shipment_id)
        if ship is None or ship.status not in ("SHIPPED", "CORRECTED"):
            raise DeskError(
                "NO_CURRENT_SHIPMENT",
                "Correcting a delivery notice requires a current, non-cancelled shipment version.",
                "shipment_id",
            )
        if shipment_version is not None:
            supplied = _req_int(shipment_version, "shipment_version")
            if supplied != ship.version:
                raise DeskError(
                    "SHIPMENT_VERSION_NOT_CURRENT",
                    f"Shipment {ship.shipment_id} version {supplied} is not current; the current "
                    f"version is {ship.version}.",
                    "shipment_version",
                )

        po_version_number = ship.purchase_order_version
        if purchase_order_version is not None:
            requested = _req_int(purchase_order_version, "purchase_order_version")
            available = self.config.purchase_orders.get(
                _version_key(current.purchase_order_id, requested)
            )
            if available is None:
                raise DeskError(
                    "UNKNOWN_PO_VERSION",
                    f"Purchase order {current.purchase_order_id} version {requested} does not exist.",
                    "purchase_order_version",
                )
            if requested != current_po.version:
                raise DeskError(
                    "PO_VERSION_NOT_CURRENT",
                    f"purchase_order_version {requested} is not the current PO version "
                    f"{current_po.version}.",
                    "purchase_order_version",
                )
            po_version_number = requested

        cited_po = self.config.purchase_orders.get(
            _version_key(current.purchase_order_id, po_version_number)
        )
        if cited_po is None:
            raise DeskError(
                "UNKNOWN_PO_VERSION",
                f"Purchase order {current.purchase_order_id} version {po_version_number} does not "
                "exist.",
                "purchase_order_version",
            )
        if ship.unit != cited_po.unit:
            raise DeskError(
                "UNIT_MISMATCH", f"unit must match the purchase order unit {cited_po.unit}.", "unit"
            )

        review_reason: Optional[str] = None
        if po_version_number != current_po.version:
            review_reason = "SHIPMENT_CITED_SUPERSEDED_PO_VERSION"
        if _dec(ship.quantity_shipped, "quantity_shipped") > _dec(cited_po.quantity, "quantity"):
            review_reason = review_reason or "OVER_SHIPMENT_AGAINST_PO"

        issue_text = current.issued_at
        if issued_at is not None:
            supplied = _parse_dt(issued_at, "issued_at")
            if supplied > self._now():
                raise DeskError(
                    "FUTURE_ISSUE",
                    "A corrected issued_at must not be later than current_time.",
                    "issued_at",
                )
            issue_text = issued_at

        record = InboundDeliveryNotice(
            delivery_notice_id=current.delivery_notice_id,
            version=current.version + 1,
            supersedes_version=current.version,
            purchase_order_id=current.purchase_order_id,
            purchase_order_version=po_version_number,
            shipment_id=ship.shipment_id,
            shipment_version=ship.version,
            vendor_id=ship.vendor_id,
            ship_to_site_id=cited_po.ship_to_site_id,
            expected_delivery=ship.estimated_delivery,
            package_count=ship.package_count,
            total_weight_lb=ship.total_weight_lb,
            status=current.status if current.status in ("IN_TRANSIT", "ARRIVED") else "IN_TRANSIT",
            issued_at=issue_text,
        )
        if review_reason is not None:
            record.review_flag = True
            record.review_reason = review_reason
        candidate = self.config.model_copy(deep=True)
        candidate.delivery_notices[
            _version_key(current.delivery_notice_id, record.version)
        ] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_idn(record)

    def _mark_idn_arrived(self, current: InboundDeliveryNotice) -> dict:
        live = [
            r for r in self._current_receipts_for_po(current.purchase_order_id)
            if r.status in ("RECEIVED", "DISCREPANCY")
            and r.delivery_notice_id == current.delivery_notice_id
        ]
        if not live:
            raise DeskError(
                "NO_CUSTODY_EVIDENCE",
                "A delivery notice can be marked ARRIVED only after a current goods receipt names it; "
                "a supplier ship notice does not assert arrival.",
                "delivery_notice_id",
            )
        if current.status == "ARRIVED":
            raise DeskError(
                "ALREADY_ARRIVED",
                f"Delivery notice {current.delivery_notice_id} version {current.version} is already "
                "ARRIVED.",
                "delivery_notice_id",
            )
        record = InboundDeliveryNotice(
            **{
                **self._wire_idn(current),
                "version": current.version + 1,
                "supersedes_version": current.version,
                "status": "ARRIVED",
                "review_flag": current.review_flag,
                "review_reason": current.review_reason,
            }
        )
        candidate = self.config.model_copy(deep=True)
        candidate.delivery_notices[
            _version_key(current.delivery_notice_id, record.version)
        ] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_idn(record)

    def _cancel_idn(self, current: InboundDeliveryNotice) -> dict:
        live = [
            r for r in self._current_receipts_for_po(current.purchase_order_id)
            if r.status in ("RECEIVED", "DISCREPANCY")
            and r.delivery_notice_id == current.delivery_notice_id
        ]
        if live:
            raise DeskError(
                "RECEIPT_EXISTS",
                "Delivery notice "
                f"{current.delivery_notice_id} has receipt {live[0].receipt_id} in effect and cannot "
                "be cancelled.",
                "delivery_notice_id",
            )
        ship = self._current_shipment(current.shipment_id)
        if ship is None or ship.status != "CANCELLED":
            raise DeskError(
                "SHIPMENT_NOT_CANCELLED",
                "A delivery notice can be cancelled only after the cited supplier shipment is "
                "CANCELLED.",
                "shipment_id",
            )
        record = InboundDeliveryNotice(
            **{
                **self._wire_idn(current),
                "version": current.version + 1,
                "supersedes_version": current.version,
                "status": "CANCELLED",
                "review_flag": current.review_flag,
                "review_reason": current.review_reason,
            }
        )
        candidate = self.config.model_copy(deep=True)
        candidate.delivery_notices[
            _version_key(current.delivery_notice_id, record.version)
        ] = record
        validated = MainModel(**candidate.model_dump())
        self.config = validated
        return self._wire_idn(record)

    # ===================================================================
    # Readback
    # ===================================================================

    @tool
    def list_vendor_approvals(
        self,
        approval_id: Optional[str] = None,
        version: Optional[int] = None,
        vendor_id: Optional[str] = None,
        site_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored vendor-approval (VAP) versions with currentness for discovery and PO checks.

        Every imported version is retained, including superseded and terminal DENIED or WITHDRAWN
        versions. Date-time readback may normalize the offset spelling while preserving the instant.

        Args:
            approval_id: Optional exact approval identifier filter.
            version: Optional exact version filter; requires approval_id.
            vendor_id: Optional vendor identifier filter.
            site_id: Optional site identifier filter.
            status: Optional status filter: APPROVED, DENIED or WITHDRAWN.
            page: Page number, at least 1; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 20.

        Returns:
            An object with items (each approval version plus is_current), page, page_size and total,
            or an error envelope for invalid pagination or a version filter without its identifier.
        """
        try:
            page, page_size = self._pagination(page, page_size)
            status = self._status_filter(status, ("APPROVED", "DENIED", "WITHDRAWN"))
            if version is not None:
                if approval_id is None:
                    raise DeskError(
                        "VERSION_REQUIRES_ID",
                        "A version filter requires the matching business identifier.",
                        "version",
                    )
                _req_int(version, "version")
            current_map = {
                aid: self._current_approval(aid).version
                for aid in {a.approval_id for a in self.config.vendor_approvals.values()}
            }
            items: List[dict] = []
            for row in sorted(
                self.config.vendor_approvals.values(),
                key=lambda r: (r.approval_id, r.version),
            ):
                if approval_id is not None and row.approval_id != approval_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if vendor_id is not None and row.vendor_id != vendor_id:
                    continue
                if site_id is not None and row.site_id != site_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._vap_out(row)
                out["is_current"] = current_map.get(row.approval_id) == row.version
                items.append(out)
            return self._paginate(items, page, page_size)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_purchase_requests(
        self,
        request_id: Optional[str] = None,
        version: Optional[int] = None,
        project_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored purchase-request (PR) versions with currentness for discovery and PO checks.

        Every imported version is retained, including superseded and terminal WITHDRAWN versions.
        Date-time readback may normalize the offset spelling while preserving the instant.

        Args:
            request_id: Optional exact request identifier filter.
            version: Optional exact version filter; requires request_id.
            project_id: Optional project identifier filter.
            status: Optional status filter: SUBMITTED, CORRECTED or WITHDRAWN.
            page: Page number, at least 1; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 20.

        Returns:
            An object with items (each request version plus is_current), page, page_size and total,
            or an error envelope for invalid pagination or a version filter without its identifier.
        """
        try:
            page, page_size = self._pagination(page, page_size)
            status = self._status_filter(status, ("SUBMITTED", "CORRECTED", "WITHDRAWN"))
            if version is not None:
                if request_id is None:
                    raise DeskError(
                        "VERSION_REQUIRES_ID",
                        "A version filter requires the matching business identifier.",
                        "version",
                    )
                _req_int(version, "version")
            current_map = {
                rid: self._current_request(rid).version
                for rid in {r.request_id for r in self.config.purchase_requests.values()}
            }
            items: List[dict] = []
            for row in sorted(
                self.config.purchase_requests.values(), key=lambda r: (r.request_id, r.version)
            ):
                if request_id is not None and row.request_id != request_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if project_id is not None and row.project_id != project_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._pr_out(row)
                out["is_current"] = current_map.get(row.request_id) == row.version
                items.append(out)
            return self._paginate(items, page, page_size)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_purchase_orders(
        self,
        purchase_order_id: Optional[str] = None,
        version: Optional[int] = None,
        request_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        project_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored purchase-order (PO) versions with received balance, schedule risk and review flags.

        Every version is retained, including terminal CANCELLED and CLOSED versions. The received
        balance is recomputed from current non-VOID goods receipts; local flags never alter wire values.

        Args:
            purchase_order_id: Optional exact purchase-order identifier filter.
            version: Optional exact version filter; requires purchase_order_id.
            request_id: Optional originating request identifier filter.
            vendor_id: Optional vendor identifier filter.
            project_id: Optional project identifier filter.
            status: Optional status filter: ISSUED, CORRECTED, CANCELLED or CLOSED.
            page: Page number, at least 1; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 20.

        Returns:
            An object with items (each PO version plus cumulative_received_quantity, schedule_risk,
            review_flag, review_reason and is_current), page, page_size and total, or an error envelope.
        """
        try:
            page, page_size = self._pagination(page, page_size)
            status = self._status_filter(
                status, ("ISSUED", "CORRECTED", "CANCELLED", "CLOSED")
            )
            if version is not None:
                if purchase_order_id is None:
                    raise DeskError(
                        "VERSION_REQUIRES_ID",
                        "A version filter requires the matching business identifier.",
                        "version",
                    )
                _req_int(version, "version")
            current_map = {
                pid: self._current_po(pid).version
                for pid in {p.purchase_order_id for p in self.config.purchase_orders.values()}
            }
            items: List[dict] = []
            for row in sorted(
                self.config.purchase_orders.values(),
                key=lambda r: (r.purchase_order_id, r.version),
            ):
                if purchase_order_id is not None and row.purchase_order_id != purchase_order_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if request_id is not None and row.request_id != request_id:
                    continue
                if vendor_id is not None and row.vendor_id != vendor_id:
                    continue
                if project_id is not None and row.project_id != project_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._po_out(row)
                out["is_current"] = current_map.get(row.purchase_order_id) == row.version
                items.append(out)
            return self._paginate(items, page, page_size)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_shipment_confirmations(
        self,
        shipment_id: Optional[str] = None,
        version: Optional[int] = None,
        purchase_order_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored shipment-confirmation (SHIP) versions and their local review flags.

        Every version is retained, including superseded and terminal CANCELLED versions. These rows
        are advance-ship evidence only and never evidence of custody.

        Args:
            shipment_id: Optional exact shipment identifier filter.
            version: Optional exact version filter; requires shipment_id.
            purchase_order_id: Optional cited purchase-order identifier filter.
            status: Optional status filter: SHIPPED, CORRECTED or CANCELLED.
            page: Page number, at least 1; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 20.

        Returns:
            An object with items (each shipment version plus review_flag, review_reason and
            is_current), page, page_size and total, or an error envelope.
        """
        try:
            page, page_size = self._pagination(page, page_size)
            status = self._status_filter(status, ("SHIPPED", "CORRECTED", "CANCELLED"))
            if version is not None:
                if shipment_id is None:
                    raise DeskError(
                        "VERSION_REQUIRES_ID",
                        "A version filter requires the matching business identifier.",
                        "version",
                    )
                _req_int(version, "version")
            current_map = {
                sid: self._current_shipment(sid).version
                for sid in {s.shipment_id for s in self.config.shipments.values()}
            }
            items: List[dict] = []
            for row in sorted(
                self.config.shipments.values(), key=lambda r: (r.shipment_id, r.version)
            ):
                if shipment_id is not None and row.shipment_id != shipment_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if purchase_order_id is not None and row.purchase_order_id != purchase_order_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._ship_out(row)
                out["is_current"] = current_map.get(row.shipment_id) == row.version
                items.append(out)
            return self._paginate(items, page, page_size)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_inbound_delivery_notices(
        self,
        delivery_notice_id: Optional[str] = None,
        version: Optional[int] = None,
        purchase_order_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored inbound-delivery-notice (IDN) versions and their local review flags.

        Every version is retained, including superseded and terminal CANCELLED versions.

        Args:
            delivery_notice_id: Optional exact notice identifier filter.
            version: Optional exact version filter; requires delivery_notice_id.
            purchase_order_id: Optional cited purchase-order identifier filter.
            status: Optional status filter: IN_TRANSIT, ARRIVED or CANCELLED.
            page: Page number, at least 1; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 20.

        Returns:
            An object with items (each notice version plus review_flag, review_reason and
            is_current), page, page_size and total, or an error envelope.
        """
        try:
            page, page_size = self._pagination(page, page_size)
            status = self._status_filter(status, ("IN_TRANSIT", "ARRIVED", "CANCELLED"))
            if version is not None:
                if delivery_notice_id is None:
                    raise DeskError(
                        "VERSION_REQUIRES_ID",
                        "A version filter requires the matching business identifier.",
                        "version",
                    )
                _req_int(version, "version")
            current_map = {
                did: self._current_idn(did).version
                for did in {d.delivery_notice_id for d in self.config.delivery_notices.values()}
            }
            items: List[dict] = []
            for row in sorted(
                self.config.delivery_notices.values(),
                key=lambda r: (r.delivery_notice_id, r.version),
            ):
                if delivery_notice_id is not None and row.delivery_notice_id != delivery_notice_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if purchase_order_id is not None and row.purchase_order_id != purchase_order_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._idn_out(row)
                out["is_current"] = current_map.get(row.delivery_notice_id) == row.version
                items.append(out)
            return self._paginate(items, page, page_size)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_goods_receipts(
        self,
        receipt_id: Optional[str] = None,
        version: Optional[int] = None,
        purchase_order_id: Optional[str] = None,
        status: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List stored goods-receipt (GRC) versions with currentness for audit and close decisions.

        Every version is retained, including superseded and terminal VOID versions. Only a current
        RECEIVED or DISCREPANCY receipt counts toward the purchase order's received balance.

        Args:
            receipt_id: Optional exact receipt identifier filter.
            version: Optional exact version filter; requires receipt_id.
            purchase_order_id: Optional cited purchase-order identifier filter.
            status: Optional status filter: RECEIVED, DISCREPANCY or VOID.
            page: Page number, at least 1; defaults to 1.
            page_size: Page size from 1 to 100; defaults to 20.

        Returns:
            An object with items (each receipt version plus is_current), page, page_size and total,
            or an error envelope for invalid pagination or a version filter without its identifier.
        """
        try:
            page, page_size = self._pagination(page, page_size)
            status = self._status_filter(status, ("RECEIVED", "DISCREPANCY", "VOID"))
            if version is not None:
                if receipt_id is None:
                    raise DeskError(
                        "VERSION_REQUIRES_ID",
                        "A version filter requires the matching business identifier.",
                        "version",
                    )
                _req_int(version, "version")
            current_map = {
                rid: _current(self.config.goods_receipts, rid, "receipt_id").version
                for rid in {g.receipt_id for g in self.config.goods_receipts.values()}
            }
            items: List[dict] = []
            for row in sorted(
                self.config.goods_receipts.values(), key=lambda r: (r.receipt_id, r.version)
            ):
                if receipt_id is not None and row.receipt_id != receipt_id:
                    continue
                if version is not None and row.version != version:
                    continue
                if purchase_order_id is not None and row.purchase_order_id != purchase_order_id:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._grc_out(row)
                out["is_current"] = current_map.get(row.receipt_id) == row.version
                items.append(out)
            return self._paginate(items, page, page_size)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_vendors(self, vendor_id: Optional[str] = None) -> dict:
        """List local vendor-master rows to distinguish a master flag from an imported approval.

        The master_status flag is administrative only; it never authorizes a purchase order.

        Args:
            vendor_id: Optional exact vendor identifier filter.

        Returns:
            An object with items, each carrying vendor_id, vendor_name, category and master_status,
            or an error envelope when the supplied vendor_id is not a master row.
        """
        try:
            if vendor_id is not None:
                if not isinstance(vendor_id, str):
                    raise DeskError(
                        "INVALID_STRING", "vendor_id must be a string.", "vendor_id"
                    )
                row = self.config.vendors.get(vendor_id)
                if row is None:
                    raise DeskError(
                        "UNKNOWN_VENDOR",
                        "No vendor-master row matches the supplied vendor_id.",
                        "vendor_id",
                    )
                rows = [row]
            else:
                rows = [self.config.vendors[k] for k in sorted(self.config.vendors)]
            return {
                "items": [
                    {
                        "vendor_id": row.vendor_id,
                        "vendor_name": row.vendor_name,
                        "category": row.category,
                        "master_status": row.master_status,
                    }
                    for row in rows
                ]
            }
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_reference_data(self, kind: Optional[str] = None) -> dict:
        """List local site, project, cost-center and employee reference rows.

        These rows validate incoming wires and purchase-order inputs. A business identifier that
        appears on a wire never creates a new reference row here.

        Args:
            kind: Optional kind filter: SITE, PROJECT, COST_CENTER or EMPLOYEE; all kinds when omitted.

        Returns:
            An object with items, each carrying kind, id and name, plus site_id for SITE and PROJECT
            rows and role for EMPLOYEE rows, or an error envelope for an unknown kind.
        """
        try:
            if kind is not None and kind not in ("SITE", "PROJECT", "COST_CENTER", "EMPLOYEE"):
                raise DeskError(
                    "INVALID_REFERENCE_KIND",
                    "kind must be SITE, PROJECT, COST_CENTER or EMPLOYEE.",
                    "kind",
                )
            items: List[dict] = []
            if kind in (None, "SITE"):
                for key in sorted(self.config.sites):
                    row = self.config.sites[key]
                    items.append({
                        "kind": "SITE",
                        "id": row.reference_id,
                        "name": row.name,
                        "site_id": row.site_id,
                    })
            if kind in (None, "PROJECT"):
                for key in sorted(self.config.projects):
                    row = self.config.projects[key]
                    items.append({
                        "kind": "PROJECT",
                        "id": row.reference_id,
                        "name": row.name,
                        "site_id": row.site_id,
                    })
            if kind in (None, "COST_CENTER"):
                for key in sorted(self.config.cost_centers):
                    row = self.config.cost_centers[key]
                    items.append({
                        "kind": "COST_CENTER",
                        "id": row.cost_center,
                        "name": row.name,
                    })
            if kind in (None, "EMPLOYEE"):
                for key in sorted(self.config.employees):
                    row = self.config.employees[key]
                    items.append({
                        "kind": "EMPLOYEE",
                        "id": row.employee_id,
                        "name": row.employee_name,
                        "role": row.role,
                    })
            return {"items": items}
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_evidence_conflicts(self) -> dict:
        """List local evidence-conflict review records raised by legal later peer wires.

        A conflict records that a peer's later version contradicts evidence already held, such as a
        shipment cancelled after custody or a superseded PO citation. Stored peer values and the
        existing receipt are never rewritten.

        Returns:
            An object with items, each carrying conflict_id, reason, subject_type, subject_id,
            purchase_order_id, detail and raised_at, ordered by conflict_id.
        """
        items = [
            {
                "conflict_id": row.conflict_id,
                "reason": row.reason,
                "subject_type": row.subject_type,
                "subject_id": row.subject_id,
                "purchase_order_id": row.purchase_order_id,
                "detail": row.detail,
                "raised_at": row.raised_at,
            }
            for row in sorted(
                self.config.evidence_conflicts.values(), key=lambda r: r.conflict_id
            )
        ]
        return {"items": items}


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance authoring edits against PurchasingDesk domain invariants.

    Raises ValueError naming the offending record, field and accepted values when a reference
    link breaks, a version chain contradicts the shared identity policy, or a stored peer wire
    value would be rewritten. It never mutates its inputs.
    """
    before = before or {}
    after = after or {}

    vendors = after.get("vendors", {})
    employees = after.get("employees", {})
    cost_centers = after.get("cost_centers", {})
    sites = after.get("sites", {})
    projects = after.get("projects", {})
    purchase_requests = after.get("purchase_requests", {})
    purchase_orders = after.get("purchase_orders", {})
    approvals = after.get("vendor_approvals", {})
    shipments = after.get("shipments", {})
    notices = after.get("delivery_notices", {})
    receipts = after.get("goods_receipts", {})

    if not vendors:
        raise ValueError("PurchasingDesk requires at least the two seeded vendor-master rows.")
    if "SITE-SAU-01" not in sites:
        raise ValueError(
            "sites must retain reference row SITE-SAU-01; other site rows are not accepted."
        )

    # 1. Requests must cite known references and USD, closed unit vocabulary.
    for key, row in purchase_requests.items():
        rid = row.get("request_id")
        if key != f"{rid}#{row.get('version')}":
            raise ValueError(
                f"purchase_requests[{key}]: key must be '<request_id>#<version>'; "
                f"accepted key is '{rid}#{row.get('version')}'."
            )
        if row.get("project_id") not in projects:
            raise ValueError(
                f"purchase_requests[{key}].project_id: {row.get('project_id')!r} is not a known "
                f"project reference; accepted values are {sorted(projects)}."
            )
        if row.get("site_id") not in sites:
            raise ValueError(
                f"purchase_requests[{key}].site_id: {row.get('site_id')!r} is not a known site "
                f"reference; accepted values are {sorted(sites)}."
            )
        if row.get("cost_center") not in cost_centers:
            raise ValueError(
                f"purchase_requests[{key}].cost_center: {row.get('cost_center')!r} is not a known "
                f"cost center; accepted values are {sorted(cost_centers)}."
            )
        if row.get("requested_by") not in employees:
            raise ValueError(
                f"purchase_requests[{key}].requested_by: {row.get('requested_by')!r} is not a known "
                f"employee; accepted values are {sorted(employees)}."
            )
        if row.get("currency") != CURRENCY_USD:
            raise ValueError(
                f"purchase_requests[{key}].currency: {row.get('currency')!r} is not accepted; "
                "currency must be 'USD'."
            )
        if row.get("unit") not in UNIT_CODES:
            raise ValueError(
                f"purchase_requests[{key}].unit: {row.get('unit')!r} is not accepted; "
                f"unit must be one of {list(UNIT_CODES)}."
            )

    # 2. Version chains per business ID.
    for store_name, store, id_field, terminal in (
        ("vendor_approvals", approvals, "approval_id", TERMINAL_VAP),
        ("purchase_requests", purchase_requests, "request_id", TERMINAL_PR),
        ("purchase_orders", purchase_orders, "purchase_order_id", TERMINAL_PO),
        ("shipments", shipments, "shipment_id", TERMINAL_SHIP),
        ("delivery_notices", notices, "delivery_notice_id", TERMINAL_IDN),
        ("goods_receipts", receipts, "receipt_id", TERMINAL_GRC),
    ):
        groups: Dict[str, List[Tuple[int, dict]]] = {}
        for key, row in store.items():
            groups.setdefault(row.get(id_field), []).append((row.get("version"), row))
        for business_id, versions in groups.items():
            versions.sort(key=lambda pair: pair[0])
            expected = 1
            for position, (version, row) in enumerate(versions):
                if version != expected:
                    raise ValueError(
                        f"{store_name}[{business_id}]: version {version!r} breaks the chain; "
                        f"accepted next version is {expected}."
                    )
                supersedes = row.get("supersedes_version")
                if position == 0 and supersedes is not None:
                    raise ValueError(
                        f"{store_name}[{business_id}].supersedes_version: {supersedes!r} is not "
                        "accepted on version 1; accepted value is null."
                    )
                if position > 0 and supersedes != versions[position - 1][0]:
                    raise ValueError(
                        f"{store_name}[{business_id}] version {version}.supersedes_version: "
                        f"{supersedes!r} is not accepted; accepted value is {versions[position - 1][0]}."
                    )
                expected += 1
            for position, (version, row) in enumerate(versions):
                if row.get("status") in terminal and position != len(versions) - 1:
                    raise ValueError(
                        f"{store_name}[{business_id}] version {version}.status: "
                        f"{row.get('status')!r} is terminal for this business identifier; accepted "
                        "behaviour is to keep it as the final version."
                    )

    # 3. Approvals must cite a known vendor and a known approver, category must agree.
    for key, row in approvals.items():
        vendor = vendors.get(row.get("vendor_id"))
        if vendor is None:
            raise ValueError(
                f"vendor_approvals[{key}].vendor_id: {row.get('vendor_id')!r} is not in the vendor "
                f"master; accepted values are {sorted(vendors)}."
            )
        if row.get("category") != vendor.get("category"):
            raise ValueError(
                f"vendor_approvals[{key}].category: {row.get('category')!r} contradicts vendor "
                f"master category {vendor.get('category')!r}; accepted value is "
                f"{vendor.get('category')!r}."
            )
        if row.get("approved_by") not in employees:
            raise ValueError(
                f"vendor_approvals[{key}].approved_by: {row.get('approved_by')!r} is not a known "
                f"employee; accepted values are {sorted(employees)}."
            )
        if row.get("site_id") not in sites:
            raise ValueError(
                f"vendor_approvals[{key}].site_id: {row.get('site_id')!r} is not a known site; "
                f"accepted values are {sorted(sites)}."
            )

    # 4. POs must cite known records and conserve amount = quantity * unit_price.
    for key, row in purchase_orders.items():
        pid = row.get("purchase_order_id")
        if key != f"{pid}#{row.get('version')}":
            raise ValueError(
                f"purchase_orders[{key}]: key must be '<purchase_order_id>#<version>'."
            )
        request = purchase_requests.get(f"{row.get('request_id')}#{row.get('request_version')}")
        if request is None:
            raise ValueError(
                f"purchase_orders[{key}].request_version: no purchase request "
                f"{row.get('request_id')} version {row.get('request_version')} exists; acceptable "
                "citations must match a stored request version."
            )
        if row.get("project_id") != request.get("project_id"):
            raise ValueError(
                f"purchase_orders[{key}].project_id: {row.get('project_id')!r} contradicts the cited "
                f"request project {request.get('project_id')!r}."
            )
        if row.get("unit") != request.get("unit"):
            raise ValueError(
                f"purchase_orders[{key}].unit: {row.get('unit')!r} contradicts the cited request "
                f"unit {request.get('unit')!r}."
            )
        if row.get("vendor_id") not in vendors:
            raise ValueError(
                f"purchase_orders[{key}].vendor_id: {row.get('vendor_id')!r} is not in the vendor "
                f"master; accepted values are {sorted(vendors)}."
            )
        if row.get("ship_to_site_id") not in sites:
            raise ValueError(
                f"purchase_orders[{key}].ship_to_site_id: {row.get('ship_to_site_id')!r} is not a "
                f"known site; accepted values are {sorted(sites)}."
            )
        try:
            quantity = Decimal(str(row.get("quantity")))
            price = Decimal(str(row.get("unit_price")))
            amount = Decimal(str(row.get("amount")))
        except (InvalidOperation, ValueError):
            raise ValueError(
                f"purchase_orders[{key}]: quantity, unit_price and amount must be JSON numbers."
            )
        if quantity * price != amount:
            raise ValueError(
                f"purchase_orders[{key}].amount: {amount} does not equal quantity {quantity} times "
                f"unit_price {price}; accepted value is {quantity * price}."
            )

    # 5. Shipments and receipts must cite stored PO versions with matching vendor.
    for key, row in shipments.items():
        po_key = f"{row.get('purchase_order_id')}#{row.get('purchase_order_version')}"
        po_row = purchase_orders.get(po_key)
        if po_row is None:
            raise ValueError(
                f"shipments[{key}].purchase_order_version: no purchase order "
                f"{row.get('purchase_order_id')} version {row.get('purchase_order_version')} exists."
            )
        if row.get("vendor_id") != po_row.get("vendor_id"):
            raise ValueError(
                f"shipments[{key}].vendor_id: {row.get('vendor_id')!r} contradicts the cited order "
                f"vendor {po_row.get('vendor_id')!r}."
            )
        if row.get("unit") != po_row.get("unit"):
            raise ValueError(
                f"shipments[{key}].unit: {row.get('unit')!r} contradicts the cited order unit "
                f"{po_row.get('unit')!r}."
            )

    for key, row in notices.items():
        po_key = f"{row.get('purchase_order_id')}#{row.get('purchase_order_version')}"
        if po_key not in purchase_orders:
            raise ValueError(
                f"delivery_notices[{key}].purchase_order_version: no purchase order "
                f"{row.get('purchase_order_id')} version {row.get('purchase_order_version')} exists."
            )
        ship_key = f"{row.get('shipment_id')}#{row.get('shipment_version')}"
        if ship_key not in shipments:
            raise ValueError(
                f"delivery_notices[{key}].shipment_version: no shipment "
                f"{row.get('shipment_id')} version {row.get('shipment_version')} exists."
            )

    for key, row in receipts.items():
        po_key = f"{row.get('purchase_order_id')}#{row.get('purchase_order_version')}"
        po_row = purchase_orders.get(po_key)
        if po_row is None:
            raise ValueError(
                f"goods_receipts[{key}].purchase_order_version: no purchase order "
                f"{row.get('purchase_order_id')} version {row.get('purchase_order_version')} exists."
            )
        notice_key = f"{row.get('delivery_notice_id')}#{row.get('delivery_notice_version')}"
        if notice_key not in notices:
            raise ValueError(
                f"goods_receipts[{key}].delivery_notice_version: no delivery notice "
                f"{row.get('delivery_notice_id')} version {row.get('delivery_notice_version')} exists."
            )
        if row.get("vendor_id") != po_row.get("vendor_id"):
            raise ValueError(
                f"goods_receipts[{key}].vendor_id: {row.get('vendor_id')!r} contradicts the cited "
                f"order vendor {po_row.get('vendor_id')!r}."
            )
        if row.get("project_id") != po_row.get("project_id"):
            raise ValueError(
                f"goods_receipts[{key}].project_id: {row.get('project_id')!r} contradicts the cited "
                f"order project {po_row.get('project_id')!r}."
            )
        if row.get("received_by") not in employees:
            raise ValueError(
                f"goods_receipts[{key}].received_by: {row.get('received_by')!r} is not a known "
                f"employee; accepted values are {sorted(employees)}."
            )
        if row.get("status") == "DISCREPANCY" and not row.get("discrepancy_note"):
            raise ValueError(
                f"goods_receipts[{key}].discrepancy_note: a DISCREPANCY receipt requires a non-null "
                "note; accepted value is a short explanatory text."
            )
        if row.get("status") == "RECEIVED" and row.get("discrepancy_note") is not None:
            raise ValueError(
                f"goods_receipts[{key}].discrepancy_note: a RECEIVED receipt must carry a null note."
            )

    # 6. Rewriting already-stored peer versions is not allowed in Seed mode.
    if mode == "seed":
        for store_name, store in (
            ("vendor_approvals", approvals),
            ("purchase_requests", purchase_requests),
            ("purchase_orders", purchase_orders),
            ("shipments", shipments),
            ("delivery_notices", notices),
            ("goods_receipts", receipts),
        ):
            prior = before.get(store_name, {})
            for key, row in prior.items():
                if key in store and store[key] != row:
                    raise ValueError(
                        f"{store_name}[{key}]: an already-committed version cannot be rewritten; "
                        "record a higher version instead (accepted behaviour: append, never mutate)."
                    )


TOOL_CLASS = PurchasingDesk
