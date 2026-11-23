"""SummitPlumbing environment: BWD-CC-2026 backflow repair execution and parts procurement."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Tuple
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

INITIAL_TIME = "2026-09-14T13:00:00+00:00"
LOCAL_TZ = ZoneInfo("America/New_York")
OPERATOR_ID = "SummitPlumbingServiceManager"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
REPAIR_SCOPES = ("REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY")
ASSEMBLY_TYPES = ("RPZ", "DCVA", "DCDA", "PVB")


# --------------------------------------------------------------------------- #
# Internal helpers
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Controlled refusal carrying the environment's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def as_response(self) -> Dict[str, object]:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _key(business_id: str, version: int) -> str:
    return "{}@{}".format(business_id, version)


def _dt(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_z(value: datetime) -> str:
    text = value.astimezone(timezone.utc).isoformat()
    if text.endswith("+00:00"):
        text = text[:-6] + "Z"
    return text


def _require_str(value: object, field: str, code: str = "INVALID_FIELD") -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            code,
            "{} must be a non-empty string; no write was made.".format(field),
            field,
        )
    return value


def _require_int(value: object, field: str, minimum: int = 1, code: str = "INVALID_FIELD") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            code,
            "{} must be an integer (whole units, not text or a fraction); no write was made.".format(field),
            field,
        )
    if value < minimum:
        raise _Refusal(
            code,
            "{} must be at least {}; received {}; no write was made.".format(field, minimum, value),
            field,
        )
    return value


def _parse_date_str(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal(
            "INVALID_DATE",
            "{} must be a calendar date formatted YYYY-MM-DD in America/New_York; received {!r}; no write was made.".format(field, value),
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            "{} {!r} is not a real calendar date; use YYYY-MM-DD such as 2026-09-28.".format(field, value),
            field,
        )


def _parse_iso_utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{} must be a non-empty ISO 8601 UTC timestamp such as 2026-09-25T14:15:00Z; no write was made.".format(field),
            field,
        )
    try:
        return _dt(value)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            "{} {!r} is not a valid ISO 8601 timestamp; use the form 2026-09-25T14:15:00Z.".format(field, value),
            field,
        )


def _local_date(value: datetime) -> date:
    return value.astimezone(LOCAL_TZ).date()


# --------------------------------------------------------------------------- #
# Wire payload serializers
# --------------------------------------------------------------------------- #
def _wo_payload(row: "RepairWorkOrder") -> Dict[str, object]:
    return {
        "repair_work_order_id": row.repair_work_order_id,
        "repair_work_order_version": row.repair_work_order_version,
        "notice_id": row.notice_id,
        "notice_version": row.notice_version,
        "assembly_id": row.assembly_id,
        "service_address_id": row.service_address_id,
        "repair_scope": row.repair_scope,
        "requested_by_date": row.requested_by_date,
        "status": row.status,
    }


def _po_payload(row: "PartOrder") -> Dict[str, object]:
    return {
        "part_order_id": row.part_order_id,
        "part_order_version": row.part_order_version,
        "repair_work_order_id": row.repair_work_order_id,
        "repair_work_order_version": row.repair_work_order_version,
        "part_number": row.part_number,
        "description": row.description,
        "quantity": row.quantity,
        "unit": row.unit,
        "requested_ship_date": row.requested_ship_date,
        "status": row.status,
    }


def _sh_payload(row: "ShipmentConfirmation") -> Dict[str, object]:
    return {
        "shipment_id": row.shipment_id,
        "shipment_version": row.shipment_version,
        "part_order_id": row.part_order_id,
        "part_order_version": row.part_order_version,
        "part_number": row.part_number,
        "quantity_shipped": row.quantity_shipped,
        "unit": row.unit,
        "carrier": row.carrier,
        "tracking_number": row.tracking_number,
        "ship_date": row.ship_date,
        "estimated_delivery_date": row.estimated_delivery_date,
        "status": row.status,
    }


def _rc_payload(row: "RepairCompletion") -> Dict[str, object]:
    return {
        "repair_completion_id": row.repair_completion_id,
        "repair_completion_version": row.repair_completion_version,
        "repair_work_order_id": row.repair_work_order_id,
        "repair_work_order_version": row.repair_work_order_version,
        "assembly_id": row.assembly_id,
        "work_completed_at": row.work_completed_at,
        "part_number": row.part_number,
        "part_quantity": row.part_quantity,
        "part_unit": row.part_unit,
        "repair_result": row.repair_result,
        "status": row.status,
    }


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #
class Assembly(BaseModel):
    assembly_id: str = Field(default="", description="Shared assembly identifier, for example BF-1042.")
    service_address_id: str = Field(default="", description="Shared service address identifier the assembly is installed at.")
    assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(default="RPZ", description="Backflow assembly type.")
    assembly_size_in: float = Field(default=0.0, ge=0, description="Nominal assembly size in decimal inches, preserved exactly.")


class ServiceAddress(BaseModel):
    service_address_id: str = Field(default="", description="Shared service address identifier, for example SA-4001.")
    service_address: str = Field(default="", description="Formatted street address used on program documents.")


class PartCatalogItem(BaseModel):
    part_number: str = Field(default="", description="Vendor part number, for example RV-2-RPZ.")
    description: str = Field(default="", description="Catalog description copied onto part orders.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure for the part; always each.")
    applicable_assembly_type: Literal["RPZ", "DCVA", "DCDA", "PVB"] = Field(default="RPZ", description="Assembly type this part may repair.")
    applicable_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"] = Field(default="REPLACE_RELIEF_VALVE", description="Repair scope this part satisfies.")
    assembly_size_in: float = Field(default=0.0, ge=0, description="Nominal assembly size in decimal inches this part fits.")


class RepairWorkOrder(BaseModel):
    record_key: str = Field(default="", description="Internal row key combining the business ID and version.")
    repair_work_order_id: str = Field(default="", description="MarketStreetProperties business ID for the work order.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Integer version starting at 1 as received.")
    notice_id: str = Field(default="", description="Compliance notice business ID cited by the work order.")
    notice_version: int = Field(default=1, ge=1, description="Integer version of the cited compliance notice.")
    assembly_id: str = Field(default="", description="Shared assembly the work order authorizes work on.")
    service_address_id: str = Field(default="", description="Shared service address of that assembly.")
    repair_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"] = Field(default="REPLACE_RELIEF_VALVE", description="Repair scope authorized by the work order.")
    requested_by_date: str = Field(default="", description="Target completion date YYYY-MM-DD in America/New_York.")
    status: Literal["ISSUED", "VOID"] = Field(default="ISSUED", description="Wire status exactly as received.")
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp when Summit stored this version.")
    current: bool = Field(default=False, description="True for the highest received version of the business ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior version this correction replaced, if any.")


class PartOrder(BaseModel):
    record_key: str = Field(default="", description="Internal row key combining the business ID and version.")
    part_order_id: str = Field(default="", description="Summit-owned part order business ID.")
    part_order_version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    repair_work_order_id: str = Field(default="", description="Repair work order cited by this order.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Work order version that authorized this order.")
    part_number: str = Field(default="", description="Catalog part number ordered.")
    description: str = Field(default="", description="Catalog description copied onto the wire.")
    quantity: int = Field(default=1, ge=1, description="Positive integer quantity ordered in each.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure from the catalog item.")
    requested_ship_date: str = Field(default="", description="Requested ship date YYYY-MM-DD in America/New_York.")
    status: Literal["ORDERED", "VOID"] = Field(default="ORDERED", description="Wire status of this version.")
    exported_at: str = Field(default="", description="ISO 8601 UTC timestamp when this version was exported.")
    current: bool = Field(default=False, description="True for the highest exported version of the business ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior version this correction replaced, if any.")


class ShipmentConfirmation(BaseModel):
    record_key: str = Field(default="", description="Internal row key combining the business ID and version.")
    shipment_id: str = Field(default="", description="ValveWorksSupply shipment business ID.")
    shipment_version: int = Field(default=1, ge=1, description="Integer version starting at 1 as received.")
    part_order_id: str = Field(default="", description="Summit part order cited by the shipment.")
    part_order_version: int = Field(default=1, ge=1, description="Part order version cited by the shipment.")
    part_number: str = Field(default="", description="Catalog part number dispatched.")
    quantity_shipped: int = Field(default=1, ge=1, description="Positive integer quantity dispatched in each.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure; always each.")
    carrier: str = Field(default="", description="Carrier name exactly as received.")
    tracking_number: Optional[str] = Field(default=None, description="Carrier tracking number, or null when none was supplied.")
    ship_date: str = Field(default="", description="Dispatch date YYYY-MM-DD in America/New_York.")
    estimated_delivery_date: Optional[str] = Field(default=None, description="Estimated delivery date YYYY-MM-DD, or null when absent.")
    status: Literal["SHIPPED", "VOID"] = Field(default="SHIPPED", description="Wire status of this version.")
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp when Summit stored this version.")
    current: bool = Field(default=False, description="True for the highest received version of the business ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior version this correction replaced, if any.")


class PartReceipt(BaseModel):
    receipt_id: str = Field(default="", description="Local generated receipt identifier in a PR- sequence.")
    shipment_id: str = Field(default="", description="Shipment confirmation that dispatched the parts.")
    shipment_version: int = Field(default=1, ge=1, description="Version of that shipment confirmation.")
    part_order_id: str = Field(default="", description="Part order the shipment cites.")
    part_order_version: int = Field(default=1, ge=1, description="Part order version the shipment cites.")
    part_number: str = Field(default="", description="Catalog part number received.")
    quantity_received: int = Field(default=1, ge=1, description="Positive integer quantity physically received in each.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure; always each.")
    received_at: str = Field(default="", description="ISO 8601 UTC timestamp of local custody transfer.")
    condition: Literal["ACCEPTED", "DAMAGED"] = Field(default="ACCEPTED", description="Condition recorded on receipt.")
    recorded_by: str = Field(default=OPERATOR_ID, description="Fixed local operator identity that recorded custody.")
    status: Literal["RECEIVED", "VOID"] = Field(default="RECEIVED", description="Local receipt status.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp when voided, or null while received.")


class RepairCompletion(BaseModel):
    record_key: str = Field(default="", description="Internal row key combining the business ID and version.")
    repair_completion_id: str = Field(default="", description="Summit-owned repair completion business ID.")
    repair_completion_version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    repair_work_order_id: str = Field(default="", description="Repair work order cited by this completion.")
    repair_work_order_version: int = Field(default=1, ge=1, description="Work order version that authorized the work.")
    assembly_id: str = Field(default="", description="Assembly repaired; matches the cited work order.")
    work_completed_at: str = Field(default="", description="ISO 8601 UTC time the repair was completed.")
    part_number: str = Field(default="", description="Catalog part number consumed by the repair.")
    part_quantity: int = Field(default=1, ge=1, description="Positive integer quantity consumed in each.")
    part_unit: Literal["each"] = Field(default="each", description="Unit of measure from the catalog item.")
    repair_result: Literal["REPAIRED", "REPLACED"] = Field(default="REPAIRED", description="Repair outcome for the assembly.")
    status: Literal["COMPLETE", "VOID"] = Field(default="COMPLETE", description="Wire status of this version.")
    exported_at: str = Field(default="", description="ISO 8601 UTC timestamp when this version was exported.")
    current: bool = Field(default=False, description="True for the highest exported version of the business ID.")
    predecessor_version: Optional[int] = Field(default=None, description="Prior version this correction replaced, if any.")


def _default_assemblies() -> Dict[str, Assembly]:
    return {
        "BF-1042": Assembly(
            assembly_id="BF-1042",
            service_address_id="SA-4001",
            assembly_type="RPZ",
            assembly_size_in=2.0,
        )
    }


def _default_service_addresses() -> Dict[str, ServiceAddress]:
    return {
        "SA-4001": ServiceAddress(
            service_address_id="SA-4001",
            service_address="400 Market Street, Brookhaven, OH 44122",
        )
    }


def _default_parts_catalog() -> Dict[str, PartCatalogItem]:
    return {
        "RV-2-RPZ": PartCatalogItem(
            part_number="RV-2-RPZ",
            description="2-inch RPZ relief valve cartridge",
            unit="each",
            applicable_assembly_type="RPZ",
            applicable_scope="REPLACE_RELIEF_VALVE",
            assembly_size_in=2.0,
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Current instant as an ISO 8601 timestamp; the only clock in state.")
    receipt_seq: int = Field(default=0, ge=0, description="Numeric counter backing the local PR- receipt identifier sequence.")
    assemblies: Dict[str, Assembly] = Field(default_factory=_default_assemblies, description="Shared read-only assembly reference rows keyed by assembly_id.")
    service_addresses: Dict[str, ServiceAddress] = Field(default_factory=_default_service_addresses, description="Shared read-only service address rows keyed by service_address_id.")
    parts_catalog: Dict[str, PartCatalogItem] = Field(default_factory=_default_parts_catalog, description="Shared read-only catalog rows keyed by part_number.")
    repair_work_orders: Dict[str, RepairWorkOrder] = Field(default_factory=dict, description="Every received work order version keyed by business ID and version.")
    part_orders: Dict[str, PartOrder] = Field(default_factory=dict, description="Every exported part order version keyed by business ID and version.")
    shipment_confirmations: Dict[str, ShipmentConfirmation] = Field(default_factory=dict, description="Every received shipment confirmation version keyed by business ID and version.")
    part_receipts: Dict[str, PartReceipt] = Field(default_factory=dict, description="Local receipt records keyed by receipt_id.")
    repair_completions: Dict[str, RepairCompletion] = Field(default_factory=dict, description="Every exported repair completion version keyed by business ID and version.")


# --------------------------------------------------------------------------- #
# Authoring policy and invariant hook
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/assemblies",
        "/service_addresses",
        "/parts_catalog",
        "/repair_work_orders",
        "/part_orders",
        "/shipment_confirmations",
        "/part_receipts",
        "/repair_completions",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/assemblies/*/assembly_id",
        "/assemblies/*/service_address_id",
        "/service_addresses/*/service_address_id",
        "/parts_catalog/*/part_number",
        "/parts_catalog/*/description",
        "/parts_catalog/*/unit",
        "/repair_work_orders/*/record_key",
        "/repair_work_orders/*/repair_work_order_id",
        "/repair_work_orders/*/repair_work_order_version",
        "/part_orders/*/record_key",
        "/part_orders/*/part_order_id",
        "/part_orders/*/part_order_version",
        "/shipment_confirmations/*/record_key",
        "/shipment_confirmations/*/shipment_id",
        "/shipment_confirmations/*/shipment_version",
        "/repair_completions/*/record_key",
        "/repair_completions/*/repair_completion_id",
        "/repair_completions/*/repair_completion_version",
    ],
    "collections": {
        "/assemblies": {"key": "assembly_id"},
        "/service_addresses": {"key": "service_address_id"},
        "/parts_catalog": {"key": "part_number"},
        "/repair_work_orders": {"key": "record_key"},
        "/part_orders": {"key": "record_key"},
        "/shipment_confirmations": {"key": "record_key"},
        "/part_receipts": {"key": "receipt_id", "counter": "/receipt_seq", "counter_prefix": "PR-"},
        "/repair_completions": {"key": "record_key"},
    },
}

_WIRE_FIELDS: Dict[str, Tuple[str, ...]] = {
    "repair_work_orders": (
        "repair_work_order_id",
        "repair_work_order_version",
        "notice_id",
        "notice_version",
        "assembly_id",
        "service_address_id",
        "repair_scope",
        "requested_by_date",
        "status",
    ),
    "part_orders": (
        "part_order_id",
        "part_order_version",
        "repair_work_order_id",
        "repair_work_order_version",
        "part_number",
        "description",
        "quantity",
        "unit",
        "requested_ship_date",
        "status",
    ),
    "shipment_confirmations": (
        "shipment_id",
        "shipment_version",
        "part_order_id",
        "part_order_version",
        "part_number",
        "quantity_shipped",
        "unit",
        "carrier",
        "tracking_number",
        "ship_date",
        "estimated_delivery_date",
        "status",
    ),
    "part_receipts": (
        "receipt_id",
        "shipment_id",
        "shipment_version",
        "part_order_id",
        "part_order_version",
        "part_number",
        "quantity_received",
        "unit",
        "received_at",
        "condition",
        "recorded_by",
    ),
    "repair_completions": (
        "repair_completion_id",
        "repair_completion_version",
        "repair_work_order_id",
        "repair_work_order_version",
        "assembly_id",
        "work_completed_at",
        "part_number",
        "part_quantity",
        "part_unit",
        "repair_result",
        "status",
    ),
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored state without mutating either input."""
    before = before or {}
    after = after or {}
    assemblies = after.get("assemblies") or {}
    addresses = after.get("service_addresses") or {}
    catalog = after.get("parts_catalog") or {}
    wos = after.get("repair_work_orders") or {}
    pos = after.get("part_orders") or {}
    shs = after.get("shipment_confirmations") or {}
    receipts = after.get("part_receipts") or {}
    completions = after.get("repair_completions") or {}

    for name, fields in _WIRE_FIELDS.items():
        old_rows = before.get(name) or {}
        new_rows = after.get(name) or {}
        for row_key, old_row in old_rows.items():
            new_row = new_rows.get(row_key)
            if new_row is None:
                raise ValueError(
                    "{}[{}] was removed; committed wire history must be retained and retired with a VOID version instead.".format(name, row_key)
                )
            for field in fields:
                if old_row.get(field) != new_row.get(field):
                    raise ValueError(
                        "{}[{}].{} changed from {!r} to {!r}; wire values are immutable, so send the correction as a new version.".format(
                            name, row_key, field, old_row.get(field), new_row.get(field)
                        )
                    )

    wo_index: Dict[Tuple[object, object], dict] = {}
    for row_key, row in wos.items():
        if row.get("record_key") != row_key:
            raise ValueError("repair_work_orders[{}] must store record_key {!r} but holds {!r}.".format(row_key, row_key, row.get("record_key")))
        wo_index[(row.get("repair_work_order_id"), row.get("repair_work_order_version"))] = row
        asm = assemblies.get(row.get("assembly_id"))
        label = "repair work order {} version {}".format(row.get("repair_work_order_id"), row.get("repair_work_order_version"))
        if asm is None:
            raise ValueError("{}: assembly_id {!r} is unknown; accepted assembly IDs are {}.".format(label, row.get("assembly_id"), sorted(assemblies)))
        if row.get("service_address_id") not in addresses:
            raise ValueError("{}: service_address_id {!r} is unknown; accepted service address IDs are {}.".format(label, row.get("service_address_id"), sorted(addresses)))
        if row.get("service_address_id") != asm.get("service_address_id"):
            raise ValueError(
                "{}: service_address_id {!r} does not match assembly {!r}, which is installed at {!r}; use the assembly's own address.".format(
                    label, row.get("service_address_id"), asm.get("assembly_id"), asm.get("service_address_id")
                )
            )

    po_index: Dict[Tuple[object, object], dict] = {}
    for row_key, row in pos.items():
        if row.get("record_key") != row_key:
            raise ValueError("part_orders[{}] must store record_key {!r} but holds {!r}.".format(row_key, row_key, row.get("record_key")))
        po_index[(row.get("part_order_id"), row.get("part_order_version"))] = row
        label = "part order {} version {}".format(row.get("part_order_id"), row.get("part_order_version"))
        cited = wo_index.get((row.get("repair_work_order_id"), row.get("repair_work_order_version")))
        if cited is None:
            raise ValueError(
                "{} cites repair work order {} version {} which is not present; received work order versions are {}.".format(
                    label, row.get("repair_work_order_id"), row.get("repair_work_order_version"), sorted(wo_index)
                )
            )
        item = catalog.get(row.get("part_number"))
        if item is None:
            raise ValueError("{}: part_number {!r} is not in the shared parts catalog {}.".format(label, row.get("part_number"), sorted(catalog)))
        if row.get("unit") != item.get("unit"):
            raise ValueError("{}: unit must be {!r} for part {!r} but is {!r}.".format(label, item.get("unit"), item.get("part_number"), row.get("unit")))

    sh_index: Dict[Tuple[object, object], dict] = {}
    for row_key, row in shs.items():
        if row.get("record_key") != row_key:
            raise ValueError("shipment_confirmations[{}] must store record_key {!r} but holds {!r}.".format(row_key, row_key, row.get("record_key")))
        sh_index[(row.get("shipment_id"), row.get("shipment_version"))] = row
        label = "shipment {} version {}".format(row.get("shipment_id"), row.get("shipment_version"))
        order = po_index.get((row.get("part_order_id"), row.get("part_order_version")))
        if order is None:
            raise ValueError(
                "{} cites part order {} version {} which is not present; exported part order versions are {}.".format(
                    label, row.get("part_order_id"), row.get("part_order_version"), sorted(po_index)
                )
            )
        if row.get("part_number") != order.get("part_number"):
            raise ValueError(
                "{}: part_number {!r} does not match the cited part order part_number {!r}; a shipment must dispatch the ordered part.".format(
                    label, row.get("part_number"), order.get("part_number")
                )
            )

    received_by_shipment: Dict[Tuple[object, object], int] = {}
    for row_key, row in receipts.items():
        if row.get("receipt_id") != row_key:
            raise ValueError("part_receipts[{}] must store receipt_id {!r} but holds {!r}.".format(row_key, row_key, row.get("receipt_id")))
        label = "part receipt {}".format(row.get("receipt_id"))
        shipment = sh_index.get((row.get("shipment_id"), row.get("shipment_version")))
        if shipment is None:
            raise ValueError(
                "{} cites shipment {} version {} which is not present; received shipment versions are {}.".format(
                    label, row.get("shipment_id"), row.get("shipment_version"), sorted(sh_index)
                )
            )
        if (row.get("part_order_id"), row.get("part_order_version")) != (shipment.get("part_order_id"), shipment.get("part_order_version")):
            raise ValueError(
                "{}: part order {} version {} does not match the shipment's part order {} version {}; copy them from the shipment confirmation.".format(
                    label,
                    row.get("part_order_id"),
                    row.get("part_order_version"),
                    shipment.get("part_order_id"),
                    shipment.get("part_order_version"),
                )
            )
        if row.get("part_number") != shipment.get("part_number"):
            raise ValueError(
                "{}: part_number {!r} does not match the shipment part_number {!r}.".format(label, row.get("part_number"), shipment.get("part_number"))
            )
        if row.get("status") != "VOID":
            group = (row.get("shipment_id"), row.get("shipment_version"))
            received_by_shipment[group] = received_by_shipment.get(group, 0) + int(row.get("quantity_received") or 0)

    for group, total in received_by_shipment.items():
        shipment = sh_index.get(group)
        if shipment is not None and total > int(shipment.get("quantity_shipped") or 0):
            raise ValueError(
                "shipment {} version {}: non-void receipts total {} each but only {} each were shipped; reduce or void the extra receipts.".format(
                    group[0], group[1], total, shipment.get("quantity_shipped")
                )
            )

    for row_key, row in completions.items():
        if row.get("record_key") != row_key:
            raise ValueError("repair_completions[{}] must store record_key {!r} but holds {!r}.".format(row_key, row_key, row.get("record_key")))
        label = "repair completion {} version {}".format(row.get("repair_completion_id"), row.get("repair_completion_version"))
        work_order = wo_index.get((row.get("repair_work_order_id"), row.get("repair_work_order_version")))
        if work_order is None:
            raise ValueError(
                "{} cites repair work order {} version {} which is not present; received work order versions are {}.".format(
                    label, row.get("repair_work_order_id"), row.get("repair_work_order_version"), sorted(wo_index)
                )
            )
        if row.get("assembly_id") != work_order.get("assembly_id"):
            raise ValueError(
                "{}: assembly_id {!r} does not match the cited work order assembly {!r}.".format(label, row.get("assembly_id"), work_order.get("assembly_id"))
            )
        item = catalog.get(row.get("part_number"))
        if item is None:
            raise ValueError("{}: part_number {!r} is not in the shared parts catalog {}.".format(label, row.get("part_number"), sorted(catalog)))
        if row.get("part_unit") != item.get("unit"):
            raise ValueError("{}: part_unit must be {!r} for part {!r} but is {!r}.".format(label, item.get("unit"), item.get("part_number"), row.get("part_unit")))
        if int(row.get("part_quantity") or 0) < 1:
            raise ValueError("{}: part_quantity must be a positive integer in each; received {!r}.".format(label, row.get("part_quantity")))


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class SummitPlumbing:
    """Licensed plumbing service manager console for Summit Plumbing, City of Brookhaven."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ----------------------------- clock helpers ---------------------------- #
    def _now(self) -> datetime:
        return _dt(self.config.current_time)

    def _stamp(self) -> str:
        return _iso_z(self._now())

    # --------------------------- record lookups ----------------------------- #
    def _wo_record(self, wo_id: str, version: int) -> Optional[RepairWorkOrder]:
        return self.config.repair_work_orders.get(_key(wo_id, version))

    def _wo_versions(self, wo_id: str) -> List[RepairWorkOrder]:
        rows = [r for r in self.config.repair_work_orders.values() if r.repair_work_order_id == wo_id]
        rows.sort(key=lambda r: r.repair_work_order_version)
        return rows

    def _po_record(self, po_id: str, version: int) -> Optional[PartOrder]:
        return self.config.part_orders.get(_key(po_id, version))

    def _po_versions(self, po_id: str) -> List[PartOrder]:
        rows = [r for r in self.config.part_orders.values() if r.part_order_id == po_id]
        rows.sort(key=lambda r: r.part_order_version)
        return rows

    # -------------------------- currentness helpers ------------------------- #
    def _wo_effective_status(self, row: RepairWorkOrder) -> str:
        if not row.current:
            return "SUPERSEDED"
        if row.status == "VOID":
            return "VOID"
        return "CURRENT"

    def _po_effective_status(self, row: PartOrder) -> str:
        if not row.current:
            return "SUPERSEDED"
        if row.status == "VOID":
            return "VOID"
        work_order = self._wo_record(row.repair_work_order_id, row.repair_work_order_version)
        if work_order is None or self._wo_effective_status(work_order) != "CURRENT":
            return "STALE"
        return "CURRENT"

    def _sh_effective_status(self, row: ShipmentConfirmation) -> str:
        if not row.current:
            return "SUPERSEDED"
        if row.status == "VOID":
            return "VOID"
        order = self._po_record(row.part_order_id, row.part_order_version)
        if order is None or self._po_effective_status(order) != "CURRENT":
            return "STALE"
        return "CURRENT"

    def _rc_effective_status(self, row: RepairCompletion) -> str:
        if not row.current:
            return "SUPERSEDED"
        if row.status == "VOID":
            return "VOID"
        work_order = self._wo_record(row.repair_work_order_id, row.repair_work_order_version)
        if work_order is None or self._wo_effective_status(work_order) != "CURRENT":
            return "STALE"
        return "CURRENT"

    def _receipt_effective_status(self, row: PartReceipt) -> str:
        if row.status == "VOID":
            return "VOID"
        if row.condition != "ACCEPTED":
            return "STALE"
        shipment = self.config.shipment_confirmations.get(_key(row.shipment_id, row.shipment_version))
        if shipment is None or not shipment.current or shipment.status != "SHIPPED":
            return "STALE"
        order = self._po_record(row.part_order_id, row.part_order_version)
        if order is None or self._po_effective_status(order) != "CURRENT":
            return "STALE"
        return "VALID"

    def _receipt_key(self, row: PartReceipt) -> Optional[Tuple[str, int, str]]:
        order = self._po_record(row.part_order_id, row.part_order_version)
        if order is None:
            return None
        return (order.repair_work_order_id, order.repair_work_order_version, row.part_number)

    # ------------------------- custody allocation --------------------------- #
    def _receipt_allocations(self, exclude_completion_id: Optional[str] = None) -> Dict[str, int]:
        alloc: Dict[str, int] = {rid: 0 for rid in self.config.part_receipts}
        pools: Dict[Tuple[str, int, str], List[PartReceipt]] = {}
        for row in self.config.part_receipts.values():
            if self._receipt_effective_status(row) != "VALID":
                continue
            key = self._receipt_key(row)
            if key is None:
                continue
            pools.setdefault(key, []).append(row)
        for rows in pools.values():
            rows.sort(key=lambda r: (_dt(r.received_at), r.receipt_id))
        completions = [
            row
            for row in self.config.repair_completions.values()
            if row.current and row.status == "COMPLETE" and row.repair_completion_id != exclude_completion_id
        ]
        completions.sort(key=lambda r: (_dt(r.work_completed_at), r.repair_completion_id))
        for completion in completions:
            key = (completion.repair_work_order_id, completion.repair_work_order_version, completion.part_number)
            remaining = completion.part_quantity
            finished_at = _dt(completion.work_completed_at)
            for receipt in pools.get(key, []):
                if remaining <= 0:
                    break
                if _dt(receipt.received_at) > finished_at:
                    continue
                room = receipt.quantity_received - alloc[receipt.receipt_id]
                if room <= 0:
                    continue
                take = min(room, remaining)
                alloc[receipt.receipt_id] += take
                remaining -= take
        return alloc

    def _available_for(
        self,
        wo_id: str,
        wo_version: int,
        part_number: str,
        as_of: Optional[datetime] = None,
        exclude_completion_id: Optional[str] = None,
    ) -> int:
        alloc = self._receipt_allocations(exclude_completion_id)
        total = 0
        for row in self.config.part_receipts.values():
            if row.part_number != part_number:
                continue
            if self._receipt_effective_status(row) != "VALID":
                continue
            if self._receipt_key(row) != (wo_id, wo_version, part_number):
                continue
            if as_of is not None and _dt(row.received_at) > as_of:
                continue
            total += max(0, row.quantity_received - alloc.get(row.receipt_id, 0))
        return total

    def _next_receipt_id(self) -> str:
        seq = self.config.receipt_seq
        while True:
            seq += 1
            candidate = "PR-{:04d}".format(seq)
            if candidate not in self.config.part_receipts:
                break
        self.config.receipt_seq = seq
        return candidate

    # ------------------------------ views ----------------------------------- #
    def _wo_view(self, row: RepairWorkOrder) -> Dict[str, object]:
        return {
            "payload": _wo_payload(row),
            "received_at": row.received_at,
            "current": row.current,
            "effective_status": self._wo_effective_status(row),
            "predecessor_version": row.predecessor_version,
        }

    def _po_view(self, row: PartOrder) -> Dict[str, object]:
        return {
            "payload": _po_payload(row),
            "exported_at": row.exported_at,
            "current": row.current,
            "effective_status": self._po_effective_status(row),
            "predecessor_version": row.predecessor_version,
        }

    def _sh_view(self, row: ShipmentConfirmation) -> Dict[str, object]:
        return {
            "payload": _sh_payload(row),
            "received_at": row.received_at,
            "current": row.current,
            "effective_status": self._sh_effective_status(row),
            "predecessor_version": row.predecessor_version,
        }

    def _receipt_view(self, row: PartReceipt, alloc: Dict[str, int]) -> Dict[str, object]:
        effective = self._receipt_effective_status(row)
        if effective == "VALID":
            available = max(0, row.quantity_received - alloc.get(row.receipt_id, 0))
        else:
            available = 0
        return {
            "receipt_id": row.receipt_id,
            "shipment_id": row.shipment_id,
            "shipment_version": row.shipment_version,
            "part_order_id": row.part_order_id,
            "part_order_version": row.part_order_version,
            "part_number": row.part_number,
            "quantity_received": row.quantity_received,
            "unit": row.unit,
            "received_at": row.received_at,
            "condition": row.condition,
            "recorded_by": row.recorded_by,
            "status": row.status,
            "voided_at": row.voided_at,
            "effective_status": effective,
            "available_quantity": available,
        }

    def _rc_view(self, row: RepairCompletion) -> Dict[str, object]:
        work_order = self._wo_record(row.repair_work_order_id, row.repair_work_order_version)
        requested_by = work_order.requested_by_date if work_order is not None else None
        late: Optional[bool] = None
        if requested_by:
            try:
                late = _local_date(_dt(row.work_completed_at)) > date.fromisoformat(requested_by)
            except ValueError:
                late = None
        return {
            "payload": _rc_payload(row),
            "exported_at": row.exported_at,
            "current": row.current,
            "effective_status": self._rc_effective_status(row),
            "predecessor_version": row.predecessor_version,
            "requested_by_date": requested_by,
            "completion_late": late,
        }

    # --------------------------- validation cores --------------------------- #
    def _validate_part_order_wire(self, wire: Dict[str, object], version_field: str) -> None:
        wo_id = wire["repair_work_order_id"]
        wo_version = wire["repair_work_order_version"]
        work_order = self._wo_record(wo_id, wo_version)
        if work_order is None:
            raise _Refusal(
                "UNKNOWN_WORK_ORDER",
                "repair work order '{}' version {} has not been received; import that version first.".format(wo_id, wo_version),
                version_field,
            )
        if self._wo_effective_status(work_order) != "CURRENT":
            raise _Refusal(
                "STALE_WORK_ORDER",
                "repair work order '{}' version {} is {}, not the current ISSUED version; cite the version returned by list_repair_work_orders(current_only=true).".format(
                    wo_id, wo_version, self._wo_effective_status(work_order)
                ),
                version_field,
            )
        assembly = self.config.assemblies.get(work_order.assembly_id)
        if assembly is None:
            raise _Refusal(
                "UNKNOWN_ASSEMBLY",
                "assembly_id '{}' cited by the work order is not a shared reference assembly; known assemblies are {}; no write was made.".format(
                    work_order.assembly_id, sorted(self.config.assemblies)
                ),
                "assembly_id",
            )
        item = self.config.parts_catalog.get(wire["part_number"])
        if item is None:
            raise _Refusal(
                "UNKNOWN_PART",
                "part_number '{}' is not in the shared parts catalog; known part numbers are {}; no write was made.".format(
                    wire["part_number"], sorted(self.config.parts_catalog)
                ),
                "part_number",
            )
        if (
            item.applicable_assembly_type != assembly.assembly_type
            or item.applicable_scope != work_order.repair_scope
            or Decimal(str(item.assembly_size_in)) != Decimal(str(assembly.assembly_size_in))
        ):
            raise _Refusal(
                "INAPPLICABLE_PART",
                "part '{}' fits {} / {} / {} in but assembly '{}' is {} / {} in under scope {}; no catalog part fits this work order, so request a corrected work order.".format(
                    item.part_number,
                    item.applicable_assembly_type,
                    item.applicable_scope,
                    item.assembly_size_in,
                    assembly.assembly_id,
                    assembly.assembly_type,
                    assembly.assembly_size_in,
                    work_order.repair_scope,
                ),
                "part_number",
            )
        _require_int(wire["quantity"], "quantity")
        _parse_date_str(wire["requested_ship_date"], "requested_ship_date")
        wire["description"] = item.description
        wire["unit"] = item.unit

    def _validate_completion_wire(self, wire: Dict[str, object], exclude_completion_id: Optional[str]) -> None:
        wo_id = wire["repair_work_order_id"]
        wo_version = wire["repair_work_order_version"]
        work_order = self._wo_record(wo_id, wo_version)
        if work_order is None:
            raise _Refusal(
                "UNKNOWN_WORK_ORDER",
                "repair work order '{}' version {} has not been received; import that version first.".format(wo_id, wo_version),
                "repair_work_order_version",
            )
        if self._wo_effective_status(work_order) != "CURRENT":
            raise _Refusal(
                "STALE_WORK_ORDER",
                "repair work order '{}' version {} is {}, not the current ISSUED version; re-baseline the completion on the version returned by list_repair_work_orders(current_only=true).".format(
                    wo_id, wo_version, self._wo_effective_status(work_order)
                ),
                "repair_work_order_version",
            )
        if wire["assembly_id"] != work_order.assembly_id:
            raise _Refusal(
                "ASSEMBLY_MISMATCH",
                "assembly_id '{}' does not match assembly '{}' named by repair work order '{}' version {}; no write was made.".format(
                    wire["assembly_id"], work_order.assembly_id, wo_id, wo_version
                ),
                "assembly_id",
            )
        assembly = self.config.assemblies.get(work_order.assembly_id)
        if assembly is None:
            raise _Refusal(
                "UNKNOWN_ASSEMBLY",
                "assembly_id '{}' is not a shared reference assembly; known assemblies are {}.".format(work_order.assembly_id, sorted(self.config.assemblies)),
                "assembly_id",
            )
        item = self.config.parts_catalog.get(wire["part_number"])
        if item is None:
            raise _Refusal(
                "UNKNOWN_PART",
                "part_number '{}' is not in the shared parts catalog; known part numbers are {}.".format(
                    wire["part_number"], sorted(self.config.parts_catalog)
                ),
                "part_number",
            )
        if (
            item.applicable_assembly_type != assembly.assembly_type
            or item.applicable_scope != work_order.repair_scope
            or Decimal(str(item.assembly_size_in)) != Decimal(str(assembly.assembly_size_in))
        ):
            raise _Refusal(
                "INAPPLICABLE_PART",
                "part '{}' fits {} / {} / {} in but assembly '{}' is {} / {} in under scope {}; do not substitute a part, request a corrected work order.".format(
                    item.part_number,
                    item.applicable_assembly_type,
                    item.applicable_scope,
                    item.assembly_size_in,
                    assembly.assembly_id,
                    assembly.assembly_type,
                    assembly.assembly_size_in,
                    work_order.repair_scope,
                ),
                "part_number",
            )
        expected_result = "REPLACED" if work_order.repair_scope == "REPLACE_ASSEMBLY" else "REPAIRED"
        if wire["repair_result"] != expected_result:
            raise _Refusal(
                "RESULT_SCOPE_MISMATCH",
                "repair_result '{}' is inconsistent with work order scope {}; use {} for this scope.".format(
                    wire["repair_result"], work_order.repair_scope, expected_result
                ),
                "repair_result",
            )
        quantity = _require_int(wire["part_quantity"], "part_quantity")
        completed_at = _parse_iso_utc(wire["work_completed_at"], "work_completed_at")
        if completed_at > self._now():
            raise _Refusal(
                "FUTURE_COMPLETION",
                "work_completed_at '{}' is later than current_time '{}'; a completion records work that is already finished.".format(
                    wire["work_completed_at"], self.config.current_time
                ),
                "work_completed_at",
            )
        available = self._available_for(
            wo_id,
            wo_version,
            wire["part_number"],
            as_of=completed_at,
            exclude_completion_id=exclude_completion_id,
        )
        if available < quantity:
            raise _Refusal(
                "INSUFFICIENT_RECEIPT",
                "{} each of {} are claimed but only {} accepted each were received on or before {} and remain unused; record the part receipt first or lower part_quantity.".format(
                    quantity, wire["part_number"], available, wire["work_completed_at"]
                ),
                "part_quantity",
            )
        wire["part_unit"] = item.unit
        wire["work_completed_at"] = _iso_z(completed_at)

    def _shipment_shape(self, wire: Dict[str, object]) -> None:
        _require_str(wire["carrier"], "carrier")
        _require_int(wire["quantity_shipped"], "quantity_shipped")
        if wire["unit"] != "each":
            raise _Refusal("INVALID_UNIT", "unit must be 'each'; no fractional each is accepted.", "unit")
        ship_date = _parse_date_str(wire["ship_date"], "ship_date")
        if wire["tracking_number"] is not None:
            _require_str(wire["tracking_number"], "tracking_number")
        if wire["estimated_delivery_date"] is not None:
            estimated = _parse_date_str(wire["estimated_delivery_date"], "estimated_delivery_date")
            if estimated < ship_date:
                raise _Refusal(
                    "INVALID_DATE_ORDER",
                    "estimated_delivery_date '{}' is before ship_date '{}'; it must be at or after the dispatch date.".format(
                        wire["estimated_delivery_date"], wire["ship_date"]
                    ),
                    "estimated_delivery_date",
                )

    # ------------------------------- tools ---------------------------------- #
    @tool
    def import_repair_work_order(
        self,
        repair_work_order_id: str,
        repair_work_order_version: int,
        notice_id: str,
        notice_version: int,
        assembly_id: str,
        service_address_id: str,
        repair_scope: Literal["REPLACE_RELIEF_VALVE", "REPLACE_CHECK_VALVE", "REPLACE_ASSEMBLY"],
        requested_by_date: str,
        status: Literal["ISSUED", "VOID"],
    ) -> dict:
        """Receive one versioned MarketStreetProperties repair work order into Summit's records.

        The work order is Summit's only authority to order parts or complete a repair; the current
        ISSUED version is the actionable one. Every received version is retained, a later version
        supersedes the prior one, and a VOID version permanently retires the business ID.

        Args:
            repair_work_order_id: MarketStreetProperties business ID from the producer's wire.
            repair_work_order_version: Integer version starting at 1.
            notice_id: Compliance notice business ID cited by the work order.
            notice_version: Integer version of the cited compliance notice.
            assembly_id: Shared assembly ID from get_reference_data (BF-1042 at opening).
            service_address_id: Shared service address ID; must be that assembly's address (SA-4001).
            repair_scope: REPLACE_RELIEF_VALVE, REPLACE_CHECK_VALVE or REPLACE_ASSEMBLY.
            requested_by_date: Target completion date as YYYY-MM-DD in America/New_York.
            status: ISSUED for an actionable version or VOID for a terminal retirement version.

        Returns:
            dict: payload with all nine wire fields plus received_at, current, effective_status and
            predecessor_version. A refusal returns an error object with code, message and field and
            writes nothing, including for an exact duplicate or a version collision.
        """
        try:
            wo_id = _require_str(repair_work_order_id, "repair_work_order_id")
            version = _require_int(repair_work_order_version, "repair_work_order_version")
            notice = _require_str(notice_id, "notice_id")
            notice_ver = _require_int(notice_version, "notice_version")
            asm_id = _require_str(assembly_id, "assembly_id")
            address_id = _require_str(service_address_id, "service_address_id")
            if repair_scope not in REPAIR_SCOPES:
                raise _Refusal(
                    "INVALID_REPAIR_SCOPE",
                    "repair_scope must be one of {}; received {!r}; no write was made.".format(", ".join(REPAIR_SCOPES), repair_scope),
                    "repair_scope",
                )
            if status not in ("ISSUED", "VOID"):
                raise _Refusal("INVALID_STATUS", "status must be ISSUED or VOID; no write was made.", "status")
            _parse_date_str(requested_by_date, "requested_by_date")
            assembly = self.config.assemblies.get(asm_id)
            if assembly is None:
                raise _Refusal(
                    "UNKNOWN_ASSEMBLY",
                    "assembly_id '{}' is not a shared reference assembly; known assemblies are {}; no write was made.".format(asm_id, sorted(self.config.assemblies)),
                    "assembly_id",
                )
            if address_id not in self.config.service_addresses:
                raise _Refusal(
                    "UNKNOWN_SERVICE_ADDRESS",
                    "service_address_id '{}' is not a shared reference address; known addresses are {}; no write was made.".format(
                        address_id, sorted(self.config.service_addresses)
                    ),
                    "service_address_id",
                )
            if assembly.service_address_id != address_id:
                raise _Refusal(
                    "ADDRESS_ASSEMBLY_MISMATCH",
                    "service_address_id '{}' is not the address of assembly '{}', which is installed at '{}'; no write was made.".format(
                        address_id, assembly.assembly_id, assembly.service_address_id
                    ),
                    "service_address_id",
                )

            payload: Dict[str, object] = {
                "repair_work_order_id": wo_id,
                "repair_work_order_version": version,
                "notice_id": notice,
                "notice_version": notice_ver,
                "assembly_id": asm_id,
                "service_address_id": address_id,
                "repair_scope": repair_scope,
                "requested_by_date": requested_by_date,
                "status": status,
            }
            row_key = _key(wo_id, version)
            existing = self.config.repair_work_orders.get(row_key)
            if existing is not None:
                if _wo_payload(existing) == payload:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "An exact duplicate of repair work order '{}' version {} already exists; no write was made.".format(wo_id, version),
                        "repair_work_order_version",
                    )
                raise _Refusal(
                    "VERSION_COLLISION",
                    "repair work order '{}' version {} already exists with different wire values; a version number cannot be reused, so import the correction as a higher version.".format(wo_id, version),
                    "repair_work_order_version",
                )
            versions = self._wo_versions(wo_id)
            current = versions[-1] if versions else None
            if current is not None and current.current and current.status == "VOID":
                raise _Refusal(
                    "TERMINAL_VOID",
                    "repair work order '{}' version {} is VOID and terminal; no further versions are accepted under this business ID.".format(
                        wo_id, current.repair_work_order_version
                    ),
                    "repair_work_order_id",
                )
            max_version = versions[-1].repair_work_order_version if versions else 0
            becomes_current = version > max_version
            record = RepairWorkOrder(
                record_key=row_key,
                repair_work_order_id=wo_id,
                repair_work_order_version=version,
                notice_id=notice,
                notice_version=notice_ver,
                assembly_id=asm_id,
                service_address_id=address_id,
                repair_scope=repair_scope,
                requested_by_date=requested_by_date,
                status=status,
                received_at=self._stamp(),
                current=becomes_current,
                predecessor_version=max_version if becomes_current and max_version > 0 else None,
            )
            if becomes_current:
                for row in versions:
                    row.current = False
            self.config.repair_work_orders[row_key] = record
            return self._wo_view(record)
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_repair_work_orders(self, repair_work_order_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List received repair work order versions with their local currentness.

        Args:
            repair_work_order_id: Optional business ID; when given, every received version of that
                work order is returned. Omit to list every received version on file.
            current_only: When true, return only the current version of each business ID.

        Returns:
            dict: items ordered by business ID then version, each with payload (all nine wire
            fields), received_at, current, effective_status (CURRENT, SUPERSEDED or VOID) and
            predecessor_version. No match returns an empty items list.
        """
        try:
            if repair_work_order_id is not None and not isinstance(repair_work_order_id, str):
                raise _Refusal("INVALID_FILTER", "repair_work_order_id must be a string business ID; no read was performed.", "repair_work_order_id")
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_FILTER", "current_only must be a boolean; no read was performed.", "current_only")
            rows = sorted(
                self.config.repair_work_orders.values(),
                key=lambda r: (r.repair_work_order_id, r.repair_work_order_version),
            )
            if repair_work_order_id is not None:
                rows = [r for r in rows if r.repair_work_order_id == repair_work_order_id]
            if current_only:
                rows = [r for r in rows if r.current]
            return {"items": [self._wo_view(r) for r in rows]}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def export_part_order(
        self,
        part_order_id: str,
        status: Literal["ORDERED", "VOID"],
        repair_work_order_id: Optional[str] = None,
        repair_work_order_version: Optional[int] = None,
        part_number: Optional[str] = None,
        quantity: Optional[int] = None,
        requested_ship_date: Optional[str] = None,
    ) -> dict:
        """Create, correct or void a versioned part order to ValveWorksSupply.

        A part order may cite only the current ISSUED repair work order version received from
        MarketStreetProperties, and the part must be catalog-applicable to that assembly's type,
        exact nominal size and scope. A new business ID creates version 1; an existing ID creates
        the next version, retaining omitted values, superseding the prior version and preserving
        all history. VOID is terminal and copies the current values.

        Args:
            part_order_id: Summit-owned business ID; a new value creates version 1, an existing
                value corrects or voids the current version.
            status: ORDERED to create or correct, VOID to retire the business ID terminally.
            repair_work_order_id: Current work order ID; required for a new order, optional on a
                correction where it re-baselines the order.
            repair_work_order_version: Current work order version; required with the ID.
            part_number: Catalog part number; required for a new order, term defaults unchanged.
            quantity: Positive integer quantity in each; required for a new order.
            requested_ship_date: Requested ship date YYYY-MM-DD in America/New_York.

        Returns:
            dict: the exported version as the exact ten-key wire object (part_order_id,
            part_order_version, repair_work_order_id, repair_work_order_version, part_number,
            description, quantity, unit, requested_ship_date, status). A refusal returns an error
            object with code, message and field and writes nothing.
        """
        try:
            po_id = _require_str(part_order_id, "part_order_id")
            if status not in ("ORDERED", "VOID"):
                raise _Refusal("INVALID_STATUS", "status must be ORDERED or VOID; no write was made.", "status")
            if repair_work_order_id is not None:
                _require_str(repair_work_order_id, "repair_work_order_id")
            if repair_work_order_version is not None:
                _require_int(repair_work_order_version, "repair_work_order_version")
            if part_number is not None:
                _require_str(part_number, "part_number")
            if quantity is not None:
                _require_int(quantity, "quantity")
            if requested_ship_date is not None:
                _parse_date_str(requested_ship_date, "requested_ship_date")

            versions = self._po_versions(po_id)
            current = next((r for r in versions if r.current), None)
            if current is None and versions:
                current = versions[-1]

            if current is None:
                if status != "ORDERED":
                    raise _Refusal(
                        "PART_ORDER_NOT_FOUND",
                        "No part order '{}' exists, so there is nothing to void; export an ORDERED order first.".format(po_id),
                        "part_order_id",
                    )
                missing = []
                if repair_work_order_id is None:
                    missing.append("repair_work_order_id")
                if repair_work_order_version is None:
                    missing.append("repair_work_order_version")
                if part_number is None:
                    missing.append("part_number")
                if quantity is None:
                    missing.append("quantity")
                if requested_ship_date is None:
                    missing.append("requested_ship_date")
                if missing:
                    raise _Refusal(
                        "MISSING_FIELD",
                        "A new part order requires {}; no write was made.".format(", ".join(missing)),
                        missing[0],
                    )
                wire: Dict[str, object] = {
                    "part_order_id": po_id,
                    "part_order_version": 1,
                    "repair_work_order_id": repair_work_order_id,
                    "repair_work_order_version": repair_work_order_version,
                    "part_number": part_number,
                    "description": "",
                    "quantity": quantity,
                    "unit": "each",
                    "requested_ship_date": requested_ship_date,
                    "status": "ORDERED",
                }
                self._validate_part_order_wire(wire, "repair_work_order_version")
                record = PartOrder(
                    record_key=_key(po_id, 1),
                    part_order_id=po_id,
                    part_order_version=1,
                    repair_work_order_id=wire["repair_work_order_id"],
                    repair_work_order_version=wire["repair_work_order_version"],
                    part_number=wire["part_number"],
                    description=wire["description"],
                    quantity=wire["quantity"],
                    unit=wire["unit"],
                    requested_ship_date=wire["requested_ship_date"],
                    status="ORDERED",
                    exported_at=self._stamp(),
                    current=True,
                    predecessor_version=None,
                )
                self.config.part_orders[record.record_key] = record
                return _po_payload(record)

            if current.status == "VOID":
                raise _Refusal(
                    "TERMINAL_VOID",
                    "part order '{}' version {} is VOID and terminal; no further versions are accepted under this business ID.".format(
                        po_id, current.part_order_version
                    ),
                    "part_order_id",
                )
            current_wire = _po_payload(current)
            new_version = current.part_order_version + 1

            if status == "VOID":
                supplied = {
                    "repair_work_order_id": repair_work_order_id,
                    "repair_work_order_version": repair_work_order_version,
                    "part_number": part_number,
                    "quantity": quantity,
                    "requested_ship_date": requested_ship_date,
                }
                for field, value in supplied.items():
                    if value is not None and value != current_wire[field]:
                        raise _Refusal(
                            "INVALID_VOID_PAYLOAD",
                            "A VOID version must copy the current values of part order '{}'; {} was {!r} but the current version holds {!r}. Omit {} to void.".format(
                                po_id, field, value, current_wire[field], field
                            ),
                            field,
                        )
                record = PartOrder(
                    record_key=_key(po_id, new_version),
                    part_order_id=po_id,
                    part_order_version=new_version,
                    repair_work_order_id=current.repair_work_order_id,
                    repair_work_order_version=current.repair_work_order_version,
                    part_number=current.part_number,
                    description=current.description,
                    quantity=current.quantity,
                    unit=current.unit,
                    requested_ship_date=current.requested_ship_date,
                    status="VOID",
                    exported_at=self._stamp(),
                    current=True,
                    predecessor_version=current.part_order_version,
                )
                current.current = False
                self.config.part_orders[record.record_key] = record
                return _po_payload(record)

            merged: Dict[str, object] = dict(current_wire)
            merged["part_order_version"] = new_version
            if repair_work_order_id is not None:
                merged["repair_work_order_id"] = repair_work_order_id
            if repair_work_order_version is not None:
                merged["repair_work_order_version"] = repair_work_order_version
            if part_number is not None:
                merged["part_number"] = part_number
            if quantity is not None:
                merged["quantity"] = quantity
            if requested_ship_date is not None:
                merged["requested_ship_date"] = requested_ship_date
            merged["status"] = "ORDERED"
            self._validate_part_order_wire(merged, "repair_work_order_version")
            comparable_new = {k: v for k, v in merged.items() if k != "part_order_version"}
            comparable_old = {k: v for k, v in current_wire.items() if k != "part_order_version"}
            if comparable_new == comparable_old:
                raise _Refusal(
                    "NO_CHANGE_CORRECTION",
                    "part order '{}' version {} already carries these values; supply a changed field to create a new version.".format(
                        po_id, current.part_order_version
                    ),
                    "part_order_id",
                )
            record = PartOrder(
                record_key=_key(po_id, new_version),
                part_order_id=po_id,
                part_order_version=new_version,
                repair_work_order_id=merged["repair_work_order_id"],
                repair_work_order_version=merged["repair_work_order_version"],
                part_number=merged["part_number"],
                description=merged["description"],
                quantity=merged["quantity"],
                unit=merged["unit"],
                requested_ship_date=merged["requested_ship_date"],
                status="ORDERED",
                exported_at=self._stamp(),
                current=True,
                predecessor_version=current.part_order_version,
            )
            current.current = False
            self.config.part_orders[record.record_key] = record
            return _po_payload(record)
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_part_orders(self, part_order_id: Optional[str] = None, repair_work_order_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List exported part order versions with currentness and staleness.

        Args:
            part_order_id: Optional business ID; when given, every exported version of that order
                is returned.
            repair_work_order_id: Optional work order ID filter on the cited work order.
            current_only: When true, return only the current version of each business ID.

        Returns:
            dict: items ordered by business ID then version, each with payload (all ten wire
            fields), exported_at, current, effective_status (CURRENT, SUPERSEDED, VOID or STALE
            when the cited work order version moved on) and predecessor_version.
        """
        try:
            for field, value in (("part_order_id", part_order_id), ("repair_work_order_id", repair_work_order_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_FILTER", "{} must be a string business ID; no read was performed.".format(field), field)
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_FILTER", "current_only must be a boolean; no read was performed.", "current_only")
            rows = sorted(self.config.part_orders.values(), key=lambda r: (r.part_order_id, r.part_order_version))
            if part_order_id is not None:
                rows = [r for r in rows if r.part_order_id == part_order_id]
            if repair_work_order_id is not None:
                rows = [r for r in rows if r.repair_work_order_id == repair_work_order_id]
            if current_only:
                rows = [r for r in rows if r.current]
            return {"items": [self._po_view(r) for r in rows]}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        shipment_version: int,
        part_order_id: str,
        part_order_version: int,
        part_number: str,
        quantity_shipped: int,
        unit: Literal["each"],
        carrier: str,
        ship_date: str,
        status: Literal["SHIPPED", "VOID"],
        tracking_number: Optional[str] = None,
        estimated_delivery_date: Optional[str] = None,
    ) -> dict:
        """Receive one versioned ValveWorksSupply shipment confirmation as dispatch evidence.

        A SHIPPED version that becomes current must cite the current ORDERED part order and match
        its part number and quantity, with a ship date not after today in America/New_York. The
        confirmation is dispatch evidence only: it never changes custody and never authorizes use
        of a part; record_part_receipt does that.

        Args:
            shipment_id: ValveWorksSupply business ID from the wire.
            shipment_version: Integer version starting at 1.
            part_order_id: Summit part order ID cited by the shipment.
            part_order_version: Part order version cited by the shipment.
            part_number: Catalog part number dispatched; must match the cited part order.
            quantity_shipped: Positive integer quantity dispatched in each.
            unit: Unit of measure; must be each.
            carrier: Carrier name from the wire.
            ship_date: Dispatch date YYYY-MM-DD in America/New_York, not after today.
            status: SHIPPED for dispatch evidence or VOID for a terminal retirement version.
            tracking_number: Carrier tracking number, or null when the producer supplied none.
            estimated_delivery_date: Estimated delivery date YYYY-MM-DD, or null when absent; may
                be in the future.

        Returns:
            dict: payload with all twelve wire fields plus received_at, current, effective_status
            and predecessor_version. Refusals (exact duplicate, version collision, stale part
            order, mismatch, future ship date) return an error object and write nothing.
        """
        try:
            sh_id = _require_str(shipment_id, "shipment_id")
            version = _require_int(shipment_version, "shipment_version")
            po_id = _require_str(part_order_id, "part_order_id")
            po_version = _require_int(part_order_version, "part_order_version")
            part = _require_str(part_number, "part_number")
            if unit != "each":
                raise _Refusal("INVALID_UNIT", "unit must be 'each'; no fractional each is accepted.", "unit")
            if status not in ("SHIPPED", "VOID"):
                raise _Refusal("INVALID_STATUS", "status must be SHIPPED or VOID; no write was made.", "status")
            wire: Dict[str, object] = {
                "shipment_id": sh_id,
                "shipment_version": version,
                "part_order_id": po_id,
                "part_order_version": po_version,
                "part_number": part,
                "quantity_shipped": quantity_shipped,
                "unit": unit,
                "carrier": carrier,
                "tracking_number": tracking_number,
                "ship_date": ship_date,
                "estimated_delivery_date": estimated_delivery_date,
                "status": status,
            }
            self._shipment_shape(wire)

            row_key = _key(sh_id, version)
            existing = self.config.shipment_confirmations.get(row_key)
            if existing is not None:
                if _sh_payload(existing) == wire:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "An exact duplicate of shipment '{}' version {} already exists; no write was made.".format(sh_id, version),
                        "shipment_version",
                    )
                raise _Refusal(
                    "VERSION_COLLISION",
                    "shipment '{}' version {} already exists with different wire values; a version number cannot be reused, so receive the correction as a higher version.".format(sh_id, version),
                    "shipment_version",
                )
            versions = sorted(
                [r for r in self.config.shipment_confirmations.values() if r.shipment_id == sh_id],
                key=lambda r: r.shipment_version,
            )
            current = next((r for r in versions if r.current), versions[-1] if versions else None)
            if current is not None and current.current and current.status == "VOID":
                raise _Refusal(
                    "TERMINAL_VOID",
                    "shipment '{}' version {} is VOID and terminal; no further versions are accepted under this business ID.".format(
                        sh_id, current.shipment_version
                    ),
                    "shipment_id",
                )
            max_version = versions[-1].shipment_version if versions else 0
            becomes_current = version > max_version

            if status == "SHIPPED" and becomes_current:
                order = self._po_record(po_id, po_version)
                if order is None:
                    raise _Refusal(
                        "UNKNOWN_PART_ORDER",
                        "part order '{}' version {} has not been exported; export it before receiving a shipment against it.".format(po_id, po_version),
                        "part_order_version",
                    )
                if self._po_effective_status(order) != "CURRENT":
                    raise _Refusal(
                        "STALE_PART_ORDER",
                        "part order '{}' version {} is {}, not the current ORDERED version; a shipment may only cite the version returned by list_part_orders(current_only=true).".format(
                            po_id, po_version, self._po_effective_status(order)
                        ),
                        "part_order_version",
                    )
                if order.part_number != part:
                    raise _Refusal(
                        "PART_MISMATCH",
                        "part_number '{}' does not match the cited part order part_number '{}'; no write was made.".format(part, order.part_number),
                        "part_number",
                    )
                if int(order.quantity) != int(quantity_shipped):
                    raise _Refusal(
                        "QUANTITY_MISMATCH",
                        "quantity_shipped {} does not match the ordered quantity {} each on part order '{}' version {}.".format(
                            quantity_shipped, order.quantity, po_id, po_version
                        ),
                        "quantity_shipped",
                    )
                if _parse_date_str(ship_date, "ship_date") > _local_date(self._now()):
                    raise _Refusal(
                        "FUTURE_SHIP_DATE",
                        "ship_date '{}' is after today's date in America/New_York; a SHIPPED confirmation records dispatch that already happened.".format(ship_date),
                        "ship_date",
                    )
            elif not becomes_current:
                order = self._po_record(po_id, po_version)
                if order is None:
                    raise _Refusal(
                        "UNKNOWN_PART_ORDER",
                        "part order '{}' version {} cited by this historical shipment version has not been exported.".format(po_id, po_version),
                        "part_order_version",
                    )
                if order.part_number != part:
                    raise _Refusal(
                        "PART_MISMATCH",
                        "part_number '{}' does not match the cited part order part_number '{}'.".format(part, order.part_number),
                        "part_number",
                    )

            record = ShipmentConfirmation(
                record_key=row_key,
                shipment_id=sh_id,
                shipment_version=version,
                part_order_id=po_id,
                part_order_version=po_version,
                part_number=part,
                quantity_shipped=quantity_shipped,
                unit=unit,
                carrier=carrier,
                tracking_number=tracking_number,
                ship_date=ship_date,
                estimated_delivery_date=estimated_delivery_date,
                status=status,
                received_at=self._stamp(),
                current=becomes_current,
                predecessor_version=max_version if becomes_current and max_version > 0 else None,
            )
            if becomes_current:
                for row in versions:
                    row.current = False
            self.config.shipment_confirmations[row_key] = record
            return self._sh_view(record)
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_shipment_confirmations(self, shipment_id: Optional[str] = None, part_order_id: Optional[str] = None, current_only: bool = False) -> dict:
        """List received shipment confirmation versions with currentness and staleness.

        Args:
            shipment_id: Optional business ID; when given, every received version of that shipment
                is returned.
            part_order_id: Optional part order ID filter on the cited order.
            current_only: When true, return only the current version of each business ID.

        Returns:
            dict: items ordered by business ID then version, each with payload (all twelve wire
            fields, including null tracking_number and estimated_delivery_date), received_at,
            current, effective_status (CURRENT, SUPERSEDED, VOID or STALE) and
            predecessor_version.
        """
        try:
            for field, value in (("shipment_id", shipment_id), ("part_order_id", part_order_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_FILTER", "{} must be a string business ID; no read was performed.".format(field), field)
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_FILTER", "current_only must be a boolean; no read was performed.", "current_only")
            rows = sorted(self.config.shipment_confirmations.values(), key=lambda r: (r.shipment_id, r.shipment_version))
            if shipment_id is not None:
                rows = [r for r in rows if r.shipment_id == shipment_id]
            if part_order_id is not None:
                rows = [r for r in rows if r.part_order_id == part_order_id]
            if current_only:
                rows = [r for r in rows if r.current]
            return {"items": [self._sh_view(r) for r in rows]}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def record_part_receipt(
        self,
        shipment_id: str,
        shipment_version: int,
        quantity_received: int,
        received_at: str,
        condition: Literal["ACCEPTED", "DAMAGED"],
    ) -> dict:
        """Record physical receipt of shipped parts, changing custody to Summit locally.

        Requires a current SHIPPED shipment confirmation whose cited part order is still the
        current ORDERED version. Receipt time must not be later than current_time nor fall on a
        local date before the shipment's ship_date, and the quantity must fit what is still
        outstanding. This never writes ValveWorksSupply or edits the shipment wire.

        Args:
            shipment_id: From list_shipment_confirmations; must be a current SHIPPED shipment.
            shipment_version: Version of that shipment confirmation.
            quantity_received: Positive integer quantity physically received in each, not more than
                the shipped quantity minus non-void receipts already recorded.
            received_at: ISO 8601 UTC timestamp of custody transfer, for example
                2026-09-25T14:15:00Z.
            condition: ACCEPTED or DAMAGED; a DAMAGED receipt is stored but yields zero available
                quantity.

        Returns:
            dict: the receipt with receipt_id (PR- sequence), shipment and part order references,
            part_number, quantity_received, unit, received_at, condition, recorded_by, status,
            voided_at, effective_status and available_quantity. Refusals write nothing.
        """
        try:
            sh_id = _require_str(shipment_id, "shipment_id")
            version = _require_int(shipment_version, "shipment_version")
            quantity = _require_int(quantity_received, "quantity_received")
            received_dt = _parse_iso_utc(received_at, "received_at")
            if condition not in ("ACCEPTED", "DAMAGED"):
                raise _Refusal("INVALID_CONDITION", "condition must be ACCEPTED or DAMAGED; no write was made.", "condition")

            shipment = self.config.shipment_confirmations.get(_key(sh_id, version))
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    "shipment '{}' version {} has not been received; check list_shipment_confirmations.".format(sh_id, version),
                    "shipment_version",
                )
            shipment_status = self._sh_effective_status(shipment)
            if shipment_status != "CURRENT":
                raise _Refusal(
                    "STALE_SHIPMENT",
                    "shipment '{}' version {} is {}, so it cannot support a receipt; only a current SHIPPED confirmation does.".format(
                        sh_id, version, shipment_status
                    ),
                    "shipment_version",
                )
            order = self._po_record(shipment.part_order_id, shipment.part_order_version)
            if order is None or self._po_effective_status(order) != "CURRENT":
                raise _Refusal(
                    "STALE_PART_ORDER",
                    "the part order cited by shipment '{}' version {} is not the current ORDERED version, so the parts cannot be received; obtain a corrected shipment confirmation.".format(
                        sh_id, version
                    ),
                    "part_order_version",
                )
            if received_dt > self._now():
                raise _Refusal(
                    "FUTURE_RECEIPT",
                    "received_at '{}' is later than current_time '{}'; custody can only be recorded for parts already in hand.".format(
                        received_at, self.config.current_time
                    ),
                    "received_at",
                )
            try:
                ship_day = date.fromisoformat(shipment.ship_date)
            except ValueError:
                ship_day = None
            if ship_day is not None and _local_date(received_dt) < ship_day:
                raise _Refusal(
                    "RECEIPT_BEFORE_SHIP_DATE",
                    "received_at '{}' falls on a local date before the shipment's ship_date '{}'; physical receipt cannot precede dispatch.".format(
                        received_at, shipment.ship_date
                    ),
                    "received_at",
                )
            already = sum(
                r.quantity_received
                for r in self.config.part_receipts.values()
                if r.shipment_id == sh_id and r.shipment_version == version and r.status == "RECEIVED"
            )
            outstanding = shipment.quantity_shipped - already
            if quantity > outstanding:
                raise _Refusal(
                    "OVER_RECEIPT",
                    "quantity_received {} exceeds the {} each still outstanding on shipment '{}' version {} (shipped {} each, {} already received); no write was made.".format(
                        quantity, outstanding, sh_id, version, shipment.quantity_shipped, already
                    ),
                    "quantity_received",
                )
            receipt_id = self._next_receipt_id()
            record = PartReceipt(
                receipt_id=receipt_id,
                shipment_id=sh_id,
                shipment_version=version,
                part_order_id=shipment.part_order_id,
                part_order_version=shipment.part_order_version,
                part_number=shipment.part_number,
                quantity_received=quantity,
                unit=shipment.unit,
                received_at=_iso_z(received_dt),
                condition=condition,
                recorded_by=OPERATOR_ID,
                status="RECEIVED",
                voided_at=None,
            )
            self.config.part_receipts[receipt_id] = record
            return self._receipt_view(record, self._receipt_allocations())
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def void_part_receipt(self, receipt_id: str) -> dict:
        """Void a mistaken local receipt, releasing its quantity without editing the shipment wire.

        Refused while the receipt still supplies quantity to a current non-void repair completion;
        void or correct that completion first. The shipment confirmation and every peer record are
        left unchanged.

        Args:
            receipt_id: From record_part_receipt or list_part_receipts; must be a RECEIVED receipt.

        Returns:
            dict: the updated receipt with status VOID, voided_at stamped with current_time,
            effective_status VOID, available_quantity 0 and every other receipt field unchanged.
            Refusals (unknown, already VOID or allocated) return an error object and write nothing.
        """
        try:
            rid = _require_str(receipt_id, "receipt_id")
            record = self.config.part_receipts.get(rid)
            if record is None:
                raise _Refusal(
                    "UNKNOWN_RECEIPT",
                    "receipt '{}' does not exist; check list_part_receipts.".format(rid),
                    "receipt_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "ALREADY_VOID",
                    "receipt '{}' is already VOID; no write was made.".format(rid),
                    "receipt_id",
                )
            allocations = self._receipt_allocations()
            allocated = allocations.get(rid, 0) if self._receipt_effective_status(record) == "VALID" else 0
            if allocated > 0:
                raise _Refusal(
                    "RECEIPT_IN_USE",
                    "receipt '{}' supplies {} each to a current repair completion; void or correct that completion first.".format(rid, allocated),
                    "receipt_id",
                )
            record.status = "VOID"
            record.voided_at = self._stamp()
            return self._receipt_view(record, self._receipt_allocations())
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_part_receipts(self, receipt_id: Optional[str] = None, shipment_id: Optional[str] = None, part_order_id: Optional[str] = None) -> dict:
        """List local part receipts with validity and remaining available quantity.

        Args:
            receipt_id: Optional local receipt ID filter.
            shipment_id: Optional shipment ID filter on the dispatching confirmation.
            part_order_id: Optional part order ID filter on the cited order.

        Returns:
            dict: items ordered by receipt_id, each with receipt_id, shipment and part order
            references, part_number, quantity_received, unit, received_at, condition, recorded_by,
            status, voided_at, effective_status (VALID, STALE or VOID) and available_quantity after
            allocations to current completions.
        """
        try:
            for field, value in (("receipt_id", receipt_id), ("shipment_id", shipment_id), ("part_order_id", part_order_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_FILTER", "{} must be a string identifier; no read was performed.".format(field), field)
            allocations = self._receipt_allocations()
            rows = sorted(self.config.part_receipts.values(), key=lambda r: r.receipt_id)
            if receipt_id is not None:
                rows = [r for r in rows if r.receipt_id == receipt_id]
            if shipment_id is not None:
                rows = [r for r in rows if r.shipment_id == shipment_id]
            if part_order_id is not None:
                rows = [r for r in rows if r.part_order_id == part_order_id]
            return {"items": [self._receipt_view(r, allocations) for r in rows]}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def export_repair_completion(
        self,
        repair_completion_id: str,
        status: Literal["COMPLETE", "VOID"],
        repair_work_order_id: Optional[str] = None,
        repair_work_order_version: Optional[int] = None,
        assembly_id: Optional[str] = None,
        work_completed_at: Optional[str] = None,
        part_number: Optional[str] = None,
        part_quantity: Optional[int] = None,
        repair_result: Optional[Literal["REPAIRED", "REPLACED"]] = None,
    ) -> dict:
        """Create, correct or void a versioned repair completion to MarketStreetProperties.

        A completion may cite only the current ISSUED work order version received from
        MarketStreetProperties for the same assembly, may record only work already finished at or
        before current_time, and may consume only accepted parts received locally by that time and
        not already allocated to another current completion. It does not clear compliance: the
        property manager exports repair evidence and the city must still order and receive a
        passing retest.

        Args:
            repair_completion_id: Summit-owned business ID; a new value creates version 1, an
                existing value corrects or voids the current version.
            status: COMPLETE to create or correct, VOID to retire the business ID terminally.
            repair_work_order_id: Current work order ID; required for a new completion.
            repair_work_order_version: Current work order version; required with the ID.
            assembly_id: Assembly repaired; must match the work order assembly.
            work_completed_at: ISO 8601 UTC completion time, for example 2026-09-26T16:45:00Z; not
                later than current_time and preserved on correction when omitted.
            part_number: Catalog part consumed; required for a new completion.
            part_quantity: Positive integer quantity in each covered by accepted receipts.
            repair_result: REPAIRED for component work, REPLACED for full assembly replacement.

        Returns:
            dict: the exported version as the exact eleven-key wire object (repair_completion_id,
            repair_completion_version, repair_work_order_id, repair_work_order_version,
            assembly_id, work_completed_at, part_number, part_quantity, part_unit, repair_result,
            status). Refusals return an error object and write nothing.
        """
        try:
            rc_id = _require_str(repair_completion_id, "repair_completion_id")
            if status not in ("COMPLETE", "VOID"):
                raise _Refusal("INVALID_STATUS", "status must be COMPLETE or VOID; no write was made.", "status")
            if repair_work_order_id is not None:
                _require_str(repair_work_order_id, "repair_work_order_id")
            if repair_work_order_version is not None:
                _require_int(repair_work_order_version, "repair_work_order_version")
            if assembly_id is not None:
                _require_str(assembly_id, "assembly_id")
            if part_number is not None:
                _require_str(part_number, "part_number")
            if part_quantity is not None:
                _require_int(part_quantity, "part_quantity")
            if repair_result is not None and repair_result not in ("REPAIRED", "REPLACED"):
                raise _Refusal("INVALID_RESULT", "repair_result must be REPAIRED or REPLACED; no write was made.", "repair_result")

            versions = sorted(
                [r for r in self.config.repair_completions.values() if r.repair_completion_id == rc_id],
                key=lambda r: r.repair_completion_version,
            )
            current = next((r for r in versions if r.current), versions[-1] if versions else None)

            if current is None:
                if status != "COMPLETE":
                    raise _Refusal(
                        "COMPLETION_NOT_FOUND",
                        "No repair completion '{}' exists, so there is nothing to void; export a COMPLETE version first.".format(rc_id),
                        "repair_completion_id",
                    )
                missing = []
                if repair_work_order_id is None:
                    missing.append("repair_work_order_id")
                if repair_work_order_version is None:
                    missing.append("repair_work_order_version")
                if assembly_id is None:
                    missing.append("assembly_id")
                if work_completed_at is None:
                    missing.append("work_completed_at")
                if part_number is None:
                    missing.append("part_number")
                if part_quantity is None:
                    missing.append("part_quantity")
                if repair_result is None:
                    missing.append("repair_result")
                if missing:
                    raise _Refusal(
                        "MISSING_FIELD",
                        "A new repair completion requires {}; no write was made.".format(", ".join(missing)),
                        missing[0],
                    )
                wire: Dict[str, object] = {
                    "repair_completion_id": rc_id,
                    "repair_completion_version": 1,
                    "repair_work_order_id": repair_work_order_id,
                    "repair_work_order_version": repair_work_order_version,
                    "assembly_id": assembly_id,
                    "work_completed_at": work_completed_at,
                    "part_number": part_number,
                    "part_quantity": part_quantity,
                    "part_unit": "each",
                    "repair_result": repair_result,
                    "status": "COMPLETE",
                }
                self._validate_completion_wire(wire, None)
                record = RepairCompletion(
                    record_key=_key(rc_id, 1),
                    repair_completion_id=rc_id,
                    repair_completion_version=1,
                    repair_work_order_id=wire["repair_work_order_id"],
                    repair_work_order_version=wire["repair_work_order_version"],
                    assembly_id=wire["assembly_id"],
                    work_completed_at=wire["work_completed_at"],
                    part_number=wire["part_number"],
                    part_quantity=wire["part_quantity"],
                    part_unit=wire["part_unit"],
                    repair_result=wire["repair_result"],
                    status="COMPLETE",
                    exported_at=self._stamp(),
                    current=True,
                    predecessor_version=None,
                )
                self.config.repair_completions[record.record_key] = record
                return _rc_payload(record)

            if current.status == "VOID":
                raise _Refusal(
                    "TERMINAL_VOID",
                    "repair completion '{}' version {} is VOID and terminal; no further versions are accepted under this business ID, so export a new business ID if work must be reported again.".format(
                        rc_id, current.repair_completion_version
                    ),
                    "repair_completion_id",
                )
            current_wire = _rc_payload(current)
            new_version = current.repair_completion_version + 1

            if status == "VOID":
                supplied = {
                    "repair_work_order_id": repair_work_order_id,
                    "repair_work_order_version": repair_work_order_version,
                    "assembly_id": assembly_id,
                    "work_completed_at": work_completed_at,
                    "part_number": part_number,
                    "part_quantity": part_quantity,
                    "repair_result": repair_result,
                }
                for field, value in supplied.items():
                    if value is None:
                        continue
                    compare = value
                    if field == "work_completed_at":
                        try:
                            compare = _iso_z(_parse_iso_utc(value, field))
                        except _Refusal:
                            raise
                    if compare != current_wire[field]:
                        raise _Refusal(
                            "INVALID_VOID_PAYLOAD",
                            "A VOID version must copy the current values of repair completion '{}'; {} was {!r} but the current version holds {!r}. Omit {} to void.".format(
                                rc_id, field, value, current_wire[field], field
                            ),
                            field,
                        )
                record = RepairCompletion(
                    record_key=_key(rc_id, new_version),
                    repair_completion_id=rc_id,
                    repair_completion_version=new_version,
                    repair_work_order_id=current.repair_work_order_id,
                    repair_work_order_version=current.repair_work_order_version,
                    assembly_id=current.assembly_id,
                    work_completed_at=current.work_completed_at,
                    part_number=current.part_number,
                    part_quantity=current.part_quantity,
                    part_unit=current.part_unit,
                    repair_result=current.repair_result,
                    status="VOID",
                    exported_at=self._stamp(),
                    current=True,
                    predecessor_version=current.repair_completion_version,
                )
                current.current = False
                self.config.repair_completions[record.record_key] = record
                return _rc_payload(record)

            merged: Dict[str, object] = dict(current_wire)
            merged["repair_completion_version"] = new_version
            if repair_work_order_id is not None:
                merged["repair_work_order_id"] = repair_work_order_id
            if repair_work_order_version is not None:
                merged["repair_work_order_version"] = repair_work_order_version
            if assembly_id is not None:
                merged["assembly_id"] = assembly_id
            if work_completed_at is not None:
                merged["work_completed_at"] = work_completed_at
            if part_number is not None:
                merged["part_number"] = part_number
            if part_quantity is not None:
                merged["part_quantity"] = part_quantity
            if repair_result is not None:
                merged["repair_result"] = repair_result
            merged["status"] = "COMPLETE"
            self._validate_completion_wire(merged, rc_id)
            comparable_new = {k: v for k, v in merged.items() if k != "repair_completion_version"}
            comparable_old = {k: v for k, v in current_wire.items() if k != "repair_completion_version"}
            if comparable_new == comparable_old:
                raise _Refusal(
                    "NO_CHANGE_CORRECTION",
                    "repair completion '{}' version {} already carries these values; supply a changed field to create a new version.".format(
                        rc_id, current.repair_completion_version
                    ),
                    "repair_completion_id",
                )
            record = RepairCompletion(
                record_key=_key(rc_id, new_version),
                repair_completion_id=rc_id,
                repair_completion_version=new_version,
                repair_work_order_id=merged["repair_work_order_id"],
                repair_work_order_version=merged["repair_work_order_version"],
                assembly_id=merged["assembly_id"],
                work_completed_at=merged["work_completed_at"],
                part_number=merged["part_number"],
                part_quantity=merged["part_quantity"],
                part_unit=merged["part_unit"],
                repair_result=merged["repair_result"],
                status="COMPLETE",
                exported_at=self._stamp(),
                current=True,
                predecessor_version=current.repair_completion_version,
            )
            current.current = False
            self.config.repair_completions[record.record_key] = record
            return _rc_payload(record)
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def list_repair_completions(
        self,
        repair_completion_id: Optional[str] = None,
        repair_work_order_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported repair completion versions with currentness, staleness and lateness.

        Args:
            repair_completion_id: Optional business ID; when given, every exported version of that
                completion is returned.
            repair_work_order_id: Optional work order ID filter on the cited work order.
            current_only: When true, return only the current version of each business ID.

        Returns:
            dict: items ordered by business ID then version, each with payload (all eleven wire
            fields), exported_at, current, effective_status (CURRENT, SUPERSEDED, VOID or STALE),
            predecessor_version, the cited work order's requested_by_date and completion_late.
        """
        try:
            for field, value in (("repair_completion_id", repair_completion_id), ("repair_work_order_id", repair_work_order_id)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal("INVALID_FILTER", "{} must be a string business ID; no read was performed.".format(field), field)
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_FILTER", "current_only must be a boolean; no read was performed.", "current_only")
            rows = sorted(self.config.repair_completions.values(), key=lambda r: (r.repair_completion_id, r.repair_completion_version))
            if repair_completion_id is not None:
                rows = [r for r in rows if r.repair_completion_id == repair_completion_id]
            if repair_work_order_id is not None:
                rows = [r for r in rows if r.repair_work_order_id == repair_work_order_id]
            if current_only:
                rows = [r for r in rows if r.current]
            return {"items": [self._rc_view(r) for r in rows]}
        except _Refusal as exc:
            return exc.as_response()

    @tool
    def get_reference_data(self) -> dict:
        """Read the shared assembly, service address and parts catalog rows Summit validates against.

        Returns:
            dict: assemblies (assembly_id, service_address_id, assembly_type, assembly_size_in in
            decimal inches), service_addresses (service_address_id, service_address) and
            parts_catalog (part_number, description, unit, applicable_assembly_type,
            applicable_scope, assembly_size_in). Tester roster data is not loaded for Summit.
        """
        return {
            "assemblies": [
                {
                    "assembly_id": row.assembly_id,
                    "service_address_id": row.service_address_id,
                    "assembly_type": row.assembly_type,
                    "assembly_size_in": row.assembly_size_in,
                }
                for row in sorted(self.config.assemblies.values(), key=lambda r: r.assembly_id)
            ],
            "service_addresses": [
                {
                    "service_address_id": row.service_address_id,
                    "service_address": row.service_address,
                }
                for row in sorted(self.config.service_addresses.values(), key=lambda r: r.service_address_id)
            ],
            "parts_catalog": [
                {
                    "part_number": row.part_number,
                    "description": row.description,
                    "unit": row.unit,
                    "applicable_assembly_type": row.applicable_assembly_type,
                    "applicable_scope": row.applicable_scope,
                    "assembly_size_in": row.assembly_size_in,
                }
                for row in sorted(self.config.parts_catalog.values(), key=lambda r: r.part_number)
            ],
        }


DATABASE_SCHEMA = [
    Assembly,
    ServiceAddress,
    PartCatalogItem,
    RepairWorkOrder,
    PartOrder,
    ShipmentConfirmation,
    PartReceipt,
    RepairCompletion,
    MainModel,
]

TOOL_CLASS = SummitPlumbing
