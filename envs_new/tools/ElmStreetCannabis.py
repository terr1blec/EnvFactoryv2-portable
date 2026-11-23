"""Elm Street Cannabis retail inventory desk (RET-0311), Northampton, Massachusetts."""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

RETAIL_LICENSE_ID = "RET-0311"
RETAIL_FACILITY_ID = "FAC-RET-0311"
OPENING_INSTANT = "2026-09-14T13:00:00+00:00"

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]

CONDITIONS = ("ACCEPTABLE", "EXCEPTION")
EXCEPTION_CODES = ("SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE")
DELIVERY_STATUSES = ("DELIVERED", "CORRECTED", "VOID")
RECALL_STATUSES = ("FINAL", "CORRECTED", "VOID")
REASON_CODES = ("LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION")
INSTRUCTION_VALUES = ("QUARANTINE_AND_RETURN", "QUARANTINE_ONLY")
ACCEPTANCE_STATUSES = ("ACCEPTED", "ACCEPTED_WITH_EXCEPTION", "VOID")
QUARANTINE_STATUSES = ("ACTIVE", "RELEASED", "WASTED", "RETURNED")
SALES_STATUSES = ("ACTIVE", "VOID")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
LICENSE_TYPES = ("cultivation", "testing", "transporter", "retail")

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

_EST = timezone(timedelta(hours=-5), "EST")
_EDT = timezone(timedelta(hours=-4), "EDT")


# --------------------------------------------------------------------------- #
# time helpers (America/New_York evaluated deterministically)
# --------------------------------------------------------------------------- #
def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _eastern(dt: datetime) -> datetime:
    utc = dt.astimezone(timezone.utc)
    start_date = _nth_sunday(utc.year, 3, 2)
    end_date = _nth_sunday(utc.year, 11, 1)
    dst_start = datetime(start_date.year, start_date.month, start_date.day, 7, tzinfo=timezone.utc)
    dst_end = datetime(end_date.year, end_date.month, end_date.day, 6, tzinfo=timezone.utc)
    tz = _EDT if dst_start <= utc < dst_end else _EST
    return utc.astimezone(tz)


def _parse_instant(value) -> datetime:
    if not isinstance(value, str):
        raise ValueError("must be an ISO 8601 date-time string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("must be timezone-aware")
    return parsed


def _ny_date(instant: str) -> date:
    return _eastern(_parse_instant(instant)).date()


def _instant_error(value, field: str) -> Optional[dict]:
    try:
        _parse_instant(value)
    except (ValueError, TypeError):
        return _err("invalid_parameter", f"{field} must be a timezone-aware ISO 8601 date-time.", field)
    return None


def _date_error(value, field: str) -> Optional[dict]:
    if not isinstance(value, str):
        return _err("invalid_parameter", f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        date.fromisoformat(value)
    except ValueError:
        return _err("invalid_parameter", f"{field} must be a YYYY-MM-DD calendar date.", field)
    return None


def _err(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _text_error(value, field: str) -> Optional[dict]:
    if not isinstance(value, str) or value == "":
        return _err("invalid_parameter", f"{field} must be a non-empty string.", field)
    return None


def _int_error(value, field: str, minimum: int) -> Optional[dict]:
    if not isinstance(value, int) or isinstance(value, bool):
        return _err("invalid_parameter", f"{field} must be an integer.", field)
    if value < minimum:
        return _err("invalid_parameter", f"{field} must be at least {minimum}.", field)
    return None


def _grams_error(value, field: str) -> Optional[dict]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return _err("invalid_parameter", f"{field} must be a number.", field)
    if not math.isfinite(float(value)) or value < 0:
        return _err("invalid_parameter", f"{field} must be a finite nonnegative number.", field)
    return None


def _page_error(limit, offset) -> Optional[dict]:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 500:
        return _err("invalid_parameter", "limit must be an integer between 1 and 500.", "limit")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        return _err("invalid_parameter", "offset must be a nonnegative integer.", "offset")
    return None


def _lot_state(lot: "PackageInventory") -> str:
    if lot.sellable_units > 0:
        return "SELLABLE"
    if lot.quarantined_units > 0:
        return "QUARANTINED"
    return "DEPLETED"


def _month_of(instant: str) -> str:
    return _ny_date(instant).strftime("%Y-%m")


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class LicenseReference(BaseModel):
    license_id: str = Field(description="Exact Massachusetts Cannabis Control Commission license ID.")
    legal_name: str = Field(description="Exact legal name of the licensed business.")
    facility_id: str = Field(description="Exact facility identifier associated with the license.")
    license_type: Literal["cultivation", "testing", "transporter", "retail"] = Field(
        description="Closed license type.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(description="License status; opening rows are ACTIVE.")
    valid_until: str = Field(
        description="Calendar date YYYY-MM-DD, evaluated in America/New_York, through which the license is valid.")


class DeliveryConfirmation(BaseModel):
    delivery_confirmation_id: str = Field(description="Exact wire business identifier.")
    delivery_confirmation_version: int = Field(ge=1, description="Wire version; highest version is current.")
    manifest_id: str = Field(description="Transfer-manifest business identifier cited by the distributor.")
    manifest_version: int = Field(ge=1, description="Manifest version cited by the distributor.")
    transporter_license_id: str = Field(description="Transporter license ID named on the wire.")
    destination_license_id: str = Field(description="Destination license ID named on the wire.")
    vehicle_id: str = Field(description="Distributor vehicle identifier.")
    driver_id: str = Field(description="Distributor driver identifier.")
    seal_number: str = Field(description="Seal identifier observed by the distributor.")
    pickup_at: str = Field(description="Timezone-aware instant when the distributor recorded pickup.")
    delivered_at: str = Field(description="Timezone-aware instant when the distributor recorded delivery.")
    package_count: int = Field(ge=0, description="Integer package count recorded by the distributor.")
    net_weight_grams: float = Field(ge=0.0, description="Decimal grams recorded by the distributor.")
    condition: Literal["ACCEPTABLE", "EXCEPTION"] = Field(description="Delivery condition on the wire.")
    exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]] = Field(
        description="Null when condition is ACCEPTABLE, otherwise the wire exception code.")
    status: Literal["DELIVERED", "CORRECTED", "VOID"] = Field(description="Wire delivery status.")
    supersedes_version: Optional[int] = Field(
        description="Null on version 1, otherwise the immediately prior integer version.")
    received_at: str = Field(description="Local instant when Elm Street imported this version.")
    is_current: bool = Field(default=False, description="True only for the highest imported version.")
    destination_license_matched: bool = Field(default=False,
                                              description="True when the destination is exactly RET-0311.")
    transporter_active_at_delivery: bool = Field(
        default=False, description="True when the named transporter license is ACTIVE on the delivery date.")
    current_receipt_acceptance_id: Optional[str] = Field(
        default=None, description="Local acceptance currently citing this version, if any.")
    current_receipt_acceptance_version: Optional[int] = Field(
        default=None, description="Version of the local acceptance currently citing this version.")


class ReceiptAcceptance(BaseModel):
    receipt_acceptance_id: str = Field(description="Local business identifier for the acceptance.")
    acceptance_version: int = Field(ge=1, description="Integer version; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None,
                                              description="Null on version 1, otherwise the replaced version.")
    delivery_confirmation_id: str = Field(description="Delivery-confirmation ID relied on.")
    delivery_confirmation_version: int = Field(ge=1, description="Delivery-confirmation version relied on.")
    manifest_id: str = Field(description="Manifest ID copied from the relied-on delivery confirmation.")
    manifest_version: int = Field(ge=1, description="Manifest version copied from the relied-on delivery confirmation.")
    package_lot_id: str = Field(description="Package-lot identifier recorded off the physical package tags.")
    harvest_batch_id: str = Field(description="Harvest-batch identifier recorded off the physical package tags.")
    received_package_count: int = Field(ge=0, description="Integer package count physically accepted.")
    received_net_weight_grams: float = Field(ge=0.0, description="Decimal grams physically accepted.")
    observed_condition: Literal["ACCEPTABLE", "EXCEPTION"] = Field(description="Condition observed at receipt.")
    observed_exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]] = Field(
        description="Null when observed condition is ACCEPTABLE, otherwise the observed exception code.")
    status: Literal["ACCEPTED", "ACCEPTED_WITH_EXCEPTION", "VOID"] = Field(description="Acceptance status.")
    accepted_at: str = Field(description="Instant of the original custody event; preserved across corrections.")
    agent_id: str = Field(description="Identifier of the Elm Street agent recording the acceptance.")
    void_reason: Optional[str] = Field(default=None, description="Reason retained when the acceptance is VOID.")
    is_current: bool = Field(default=False, description="True only for the highest version of this acceptance ID.")


class PackageInventory(BaseModel):
    inventory_lot_id: str = Field(description="Local inventory lot identifier.")
    delivery_confirmation_id: str = Field(description="Source delivery-confirmation business ID.")
    delivery_confirmation_version: int = Field(ge=1, description="Source delivery-confirmation version cited.")
    manifest_id: str = Field(description="Manifest ID from the current acceptance.")
    manifest_version: int = Field(ge=1, description="Manifest version from the current acceptance.")
    receipt_acceptance_id: str = Field(description="Receipt-acceptance business ID that opened this lot.")
    receipt_acceptance_version: int = Field(ge=1, description="Current receipt-acceptance version.")
    package_lot_id: str = Field(description="Package-lot identifier recorded at receipt.")
    harvest_batch_id: str = Field(description="Harvest-batch identifier recorded at receipt.")
    package_count: int = Field(ge=0, description="Total package count of the lot.")
    net_weight_grams: float = Field(ge=0.0, description="Decimal grams accepted for the lot.")
    sellable_units: int = Field(ge=0, description="Packages available for sale.")
    quarantined_units: int = Field(ge=0, description="Packages blocked by the active quarantine.")
    wasted_units: int = Field(ge=0, description="Packages wasted, returned or never sellable.")
    sold_units: int = Field(ge=0, description="Packages sold and not voided.")
    state: Literal["SELLABLE", "QUARANTINED", "DEPLETED"] = Field(description="Derived lot state.")


class SalesEntry(BaseModel):
    sales_entry_id: str = Field(description="Local sales-entry identifier.")
    inventory_lot_id: str = Field(description="Inventory lot drawn down by the sale.")
    business_date: str = Field(description="America/New_York calendar date of the aggregate sale.")
    units_sold: int = Field(ge=1, description="Positive integer package count sold.")
    gross_sales_usd: float = Field(ge=0.0, description="USD amount with at most two decimal places.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Entry status.")
    recorded_at: str = Field(description="Instant when the entry was recorded.")
    voided_at: Optional[str] = Field(default=None, description="Instant when the entry was voided.")
    void_reason: Optional[str] = Field(default=None, description="Reason retained after a void.")
    reconciled_within_24h: Optional[bool] = Field(
        default=None, description="Null until voided; then whether the void reconciled within 24 hours.")


class RecallNotice(BaseModel):
    recall_notice_id: str = Field(description="Exact wire business identifier.")
    recall_notice_version: int = Field(ge=1, description="Wire version; highest version is current.")
    issuing_agency: str = Field(description="Exact issuing agency string from the wire.")
    affected_license_ids: List[str] = Field(description="Exact license IDs in sent order.")
    harvest_batch_id: str = Field(description="Exact affected harvest-batch identifier.")
    coa_id: str = Field(description="Exact cited COA identifier.")
    coa_version: int = Field(ge=1, description="Exact cited COA version.")
    reason_code: Literal["LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION"] = Field(
        description="Closed reason code.")
    instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"] = Field(
        description="Closed disposition instruction.")
    issued_at: str = Field(description="Instant when the notice was issued.")
    effective_at: str = Field(description="Instant when the direction becomes effective.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire notice status.")
    supersedes_version: Optional[int] = Field(
        description="Null on version 1, otherwise the immediately prior integer version.")
    received_at: str = Field(description="Local instant when Elm Street imported this version.")
    is_current: bool = Field(default=False, description="True only for the highest imported version.")
    applies_to_this_license: bool = Field(default=False,
                                          description="True when affected_license_ids contains RET-0311.")
    applied_at: Optional[str] = Field(default=None, description="Local instant the notice was first executed.")
    applied_version: Optional[int] = Field(default=None,
                                          description="Notice version most recently executed against inventory.")


class Quarantine(BaseModel):
    quarantine_id: str = Field(description="Local quarantine identifier.")
    source_type: Literal["RECALL", "RECEIPT_EXCEPTION"] = Field(description="Origin of the quarantine.")
    recall_notice_id: Optional[str] = Field(default=None, description="Recall notice ID when source_type is RECALL.")
    recall_notice_version: Optional[int] = Field(default=None, description="Applied notice version when RECALL.")
    receipt_acceptance_id: Optional[str] = Field(default=None,
                                                 description="Acceptance ID when source_type is RECEIPT_EXCEPTION.")
    receipt_acceptance_version: Optional[int] = Field(
        default=None, description="Acceptance version when source_type is RECEIPT_EXCEPTION.")
    inventory_lot_id: str = Field(description="Inventory lot whose units are blocked.")
    harvest_batch_id: str = Field(description="Harvest batch of the blocked lot.")
    units_quarantined: int = Field(ge=0, description="Integer package count blocked by this quarantine.")
    effective_at: str = Field(description="Instant the direction became effective.")
    applied_at: str = Field(description="Instant the quarantine became active locally.")
    status: Literal["ACTIVE", "RELEASED", "WASTED", "RETURNED"] = Field(description="Quarantine status.")
    resolution_reference: Optional[str] = Field(default=None, description="Evidence reference for the resolution.")
    resolved_at: Optional[str] = Field(default=None, description="Instant the quarantine left ACTIVE.")


class SalesReport(BaseModel):
    sales_report_id: str = Field(description="Business identifier of the report series.")
    sales_report_version: int = Field(ge=1, description="Integer version; highest version is current.")
    retail_license_id: str = Field(description="Fixed RET-0311 for this console.")
    reporting_period: str = Field(description="Calendar month YYYY-MM evaluated in America/New_York.")
    gross_sales_usd: float = Field(ge=0.0, description="Sum of ACTIVE sales entries in the period.")
    units_sold: int = Field(ge=0, description="Sum of ACTIVE sales-entry package counts in the period.")
    recalled_units_quarantined: int = Field(ge=0, description="Recall-quarantined units effective in the period.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Wire report status.")
    supersedes_version: Optional[int] = Field(
        description="Null on version 1, otherwise the immediately prior report version.")
    exported_at: str = Field(description="Local instant when this version was exported.")
    is_current: bool = Field(default=False, description="True only for the highest version of this report ID.")


def _opening_licenses() -> Dict[str, LicenseReference]:
    rows = [
        LicenseReference(license_id="CUL-0142", legal_name="Pioneer Cultivation, LLC",
                         facility_id="FAC-CUL-0142", license_type="cultivation",
                         status="ACTIVE", valid_until="2027-03-31"),
        LicenseReference(license_id="LAB-0087", legal_name="Hampden Cannabis Analytical Laboratory",
                         facility_id="FAC-LAB-0087", license_type="testing",
                         status="ACTIVE", valid_until="2027-01-31"),
        LicenseReference(license_id="TRA-0214", legal_name="Valley Cannabis Distribution, LLC",
                         facility_id="FAC-TRA-0214", license_type="transporter",
                         status="ACTIVE", valid_until="2027-02-28"),
        LicenseReference(license_id="RET-0311", legal_name="Elm Street Cannabis, LLC",
                         facility_id="FAC-RET-0311", license_type="retail",
                         status="ACTIVE", valid_until="2027-04-30"),
    ]
    return {row.license_id: row for row in rows}


class ElmStreetCannabisState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT,
                              description="Authoritative timezone-aware instant owned by the runtime.")
    licenses: Dict[str, LicenseReference] = Field(default_factory=_opening_licenses,
                                                  description="Shared license reference rows.")
    delivery_confirmations: Dict[str, List[DeliveryConfirmation]] = Field(
        default_factory=dict, description="Imported delivery-confirmation versions keyed by business ID.")
    receipt_acceptances: Dict[str, List[ReceiptAcceptance]] = Field(
        default_factory=dict, description="Receipt-acceptance versions keyed by acceptance ID.")
    inventory_lots: Dict[str, PackageInventory] = Field(
        default_factory=dict, description="Package inventory lots keyed by inventory lot ID.")
    sales_entries: Dict[str, SalesEntry] = Field(
        default_factory=dict, description="Daily sales entries keyed by sales entry ID.")
    recall_notices: Dict[str, List[RecallNotice]] = Field(
        default_factory=dict, description="Imported recall-notice versions keyed by business ID.")
    quarantines: Dict[str, Quarantine] = Field(
        default_factory=dict, description="Local quarantines keyed by quarantine ID.")
    sales_reports: Dict[str, List[SalesReport]] = Field(
        default_factory=dict, description="Exported sales-report versions keyed by business ID.")
    receipt_acceptance_seq: int = Field(default=0, ge=0, description="Last issued receipt-acceptance number.")
    inventory_lot_seq: int = Field(default=0, ge=0, description="Last issued inventory lot number.")
    sales_entry_seq: int = Field(default=0, ge=0, description="Last issued sales entry number.")
    quarantine_seq: int = Field(default=0, ge=0, description="Last issued quarantine number.")

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        _parse_instant(value)
        return value


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": ["/licenses"],
    "advance": ["/delivery_confirmations", "/recall_notices"],
    "protected": [],
    "collections": {
        "/inventory_lots": {
            "key": "inventory_lot_id",
            "counter": "/inventory_lot_seq",
            "counter_prefix": "INV-2026-",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/sales_entries": {
            "key": "sales_entry_id",
            "counter": "/sales_entry_seq",
            "counter_prefix": "SE-2026-",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/quarantines": {
            "key": "quarantine_id",
            "counter": "/quarantine_seq",
            "counter_prefix": "Q-2026-",
            "counter_base": 10,
            "counter_offset": 1,
        },
    },
}


def _version_map(rows: list, field: str) -> Dict[int, dict]:
    return {row[field]: row for row in rows}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for authored state; paths and clocks are the host's job."""
    pairs = (
        ("delivery_confirmations", "delivery_confirmation_version"),
        ("recall_notices", "recall_notice_version"),
    )
    for collection, version_field in pairs:
        old_rows = before.get(collection) or {}
        new_rows = after.get(collection) or {}
        for bid, rows in old_rows.items():
            current = _version_map(new_rows.get(bid) or [], version_field)
            for row in rows:
                version = row[version_field]
                if current.get(version) != row:
                    raise ValueError(
                        f"{collection}[{bid}] version {version}: imported versions are immutable; "
                        f"append a new version of {bid} instead of editing it")
    for bid, rows in (after.get("delivery_confirmations") or {}).items():
        versions = [row["delivery_confirmation_version"] for row in rows]
        for row in rows:
            if row["delivery_confirmation_id"] != bid:
                raise ValueError(
                    f"delivery_confirmations[{bid}] version {row['delivery_confirmation_version']}: "
                    f"delivery_confirmation_id must equal {bid}")
        if sorted(versions) != list(range(1, len(versions) + 1)):
            raise ValueError(f"delivery_confirmations[{bid}]: versions must be 1..{len(versions)}")
    for bid, rows in (after.get("recall_notices") or {}).items():
        versions = [row["recall_notice_version"] for row in rows]
        if sorted(versions) != list(range(1, len(versions) + 1)):
            raise ValueError(f"recall_notices[{bid}]: versions must be 1..{len(versions)}")

    licenses = after.get("licenses") or {}
    deliveries = after.get("delivery_confirmations") or {}
    acceptances = after.get("receipt_acceptances") or {}
    inventory = after.get("inventory_lots") or {}
    quarantines = after.get("quarantines") or {}
    sales = after.get("sales_entries") or {}
    recalls = after.get("recall_notices") or {}

    acceptance_versions = {
        aid: {row["acceptance_version"] for row in rows} for aid, rows in acceptances.items()
    }
    recall_versions = {rid: {row["recall_notice_version"] for row in rows} for rid, rows in recalls.items()}
    active_by_lot: Dict[str, int] = {}
    for q in quarantines.values():
        if q["status"] == "ACTIVE":
            active_by_lot[q["inventory_lot_id"]] = active_by_lot.get(q["inventory_lot_id"], 0) + 1
    for lot in inventory.values():
        lot_id = lot["inventory_lot_id"]
        total = lot["sellable_units"] + lot["quarantined_units"] + lot["wasted_units"] + lot["sold_units"]
        if total != lot["package_count"]:
            raise ValueError(
                f"inventory_lots[{lot_id}]: package_count {lot['package_count']} must equal "
                f"sellable {lot['sellable_units']} + quarantined {lot['quarantined_units']} + "
                f"wasted {lot['wasted_units']} + sold {lot['sold_units']} = {total}")
        if active_by_lot.get(lot_id, 0) > 1:
            raise ValueError(f"inventory_lots[{lot_id}]: at most one ACTIVE quarantine is allowed per lot")
        if active_by_lot.get(lot_id, 0) == 1 and lot["sellable_units"] > 0:
            raise ValueError(
                f"inventory_lots[{lot_id}]: sellable_units {lot['sellable_units']} must be 0 while a "
                f"quarantine is ACTIVE on the lot")
        if lot["receipt_acceptance_id"] not in acceptance_versions:
            raise ValueError(
                f"inventory_lots[{lot_id}] receipt_acceptance_id: unknown acceptance "
                f"{lot['receipt_acceptance_id']}")
        if lot["receipt_acceptance_version"] not in acceptance_versions[lot["receipt_acceptance_id"]]:
            raise ValueError(
                f"inventory_lots[{lot_id}] receipt_acceptance_version: acceptance "
                f"{lot['receipt_acceptance_id']} has no version {lot['receipt_acceptance_version']}")
    for aid, rows in acceptances.items():
        for row in rows:
            dc_versions = {r["delivery_confirmation_version"] for r in deliveries.get(
                row["delivery_confirmation_id"], [])}
            if row["delivery_confirmation_version"] not in dc_versions:
                raise ValueError(
                    f"receipt_acceptances[{aid}] version {row['acceptance_version']} "
                    f"delivery_confirmation_id: unknown delivery confirmation "
                    f"{row['delivery_confirmation_id']} version {row['delivery_confirmation_version']}")
    for qid, q in quarantines.items():
        if q["inventory_lot_id"] not in inventory:
            raise ValueError(f"quarantines[{qid}] inventory_lot_id: unknown lot {q['inventory_lot_id']}")
        if q["source_type"] == "RECALL":
            if q["recall_notice_id"] not in recalls:
                raise ValueError(f"quarantines[{qid}] recall_notice_id: unknown notice {q['recall_notice_id']}")
            if q["recall_notice_version"] not in recall_versions[q["recall_notice_id"]]:
                raise ValueError(
                    f"quarantines[{qid}] recall_notice_version: notice {q['recall_notice_id']} has no "
                    f"version {q['recall_notice_version']}")
        elif q["recall_notice_id"] is not None:
            raise ValueError(f"quarantines[{qid}] recall_notice_id: must be null for RECEIPT_EXCEPTION")
    for sid, entry in sales.items():
        if entry["inventory_lot_id"] not in inventory:
            raise ValueError(f"sales_entries[{sid}] inventory_lot_id: unknown lot {entry['inventory_lot_id']}")
    for rid, rows in (after.get("sales_reports") or {}).items():
        for row in rows:
            if row["retail_license_id"] != RETAIL_LICENSE_ID:
                raise ValueError(
                    f"sales_reports[{rid}] retail_license_id: must be {RETAIL_LICENSE_ID}, "
                    f"got {row['retail_license_id']}")
            if not _PERIOD_RE.match(row["reporting_period"] or ""):
                raise ValueError(
                    f"sales_reports[{rid}] reporting_period: expected YYYY-MM, got {row['reporting_period']}")
    for dc_id, rows in deliveries.items():
        for row in rows:
            if row["destination_license_id"] == RETAIL_LICENSE_ID and not licenses:
                raise ValueError(f"delivery_confirmations[{dc_id}]: license reference rows are missing")


# --------------------------------------------------------------------------- #
# serializers
# --------------------------------------------------------------------------- #
def _license_out(row: LicenseReference) -> dict:
    return {
        "license_id": row.license_id,
        "legal_name": row.legal_name,
        "facility_id": row.facility_id,
        "license_type": row.license_type,
        "status": row.status,
        "valid_until": row.valid_until,
    }


def _dc_out(dc: DeliveryConfirmation, is_current: bool, destination_matched: bool,
            transporter_active: bool) -> dict:
    return {
        "delivery_confirmation_id": dc.delivery_confirmation_id,
        "delivery_confirmation_version": dc.delivery_confirmation_version,
        "manifest_id": dc.manifest_id,
        "manifest_version": dc.manifest_version,
        "transporter_license_id": dc.transporter_license_id,
        "destination_license_id": dc.destination_license_id,
        "vehicle_id": dc.vehicle_id,
        "driver_id": dc.driver_id,
        "seal_number": dc.seal_number,
        "pickup_at": dc.pickup_at,
        "delivered_at": dc.delivered_at,
        "package_count": dc.package_count,
        "net_weight_grams": dc.net_weight_grams,
        "condition": dc.condition,
        "exception_code": dc.exception_code,
        "status": dc.status,
        "supersedes_version": dc.supersedes_version,
        "received_at": dc.received_at,
        "is_current": is_current,
        "destination_license_matched": destination_matched,
        "transporter_active_at_delivery": transporter_active,
        "current_receipt_acceptance_id": dc.current_receipt_acceptance_id,
        "current_receipt_acceptance_version": dc.current_receipt_acceptance_version,
    }


def _acceptance_out(acc: ReceiptAcceptance, is_current: bool, source_current: bool,
                    inventory_lot_id: Optional[str]) -> dict:
    return {
        "receipt_acceptance_id": acc.receipt_acceptance_id,
        "acceptance_version": acc.acceptance_version,
        "supersedes_version": acc.supersedes_version,
        "delivery_confirmation_id": acc.delivery_confirmation_id,
        "delivery_confirmation_version": acc.delivery_confirmation_version,
        "manifest_id": acc.manifest_id,
        "manifest_version": acc.manifest_version,
        "package_lot_id": acc.package_lot_id,
        "harvest_batch_id": acc.harvest_batch_id,
        "received_package_count": acc.received_package_count,
        "received_net_weight_grams": acc.received_net_weight_grams,
        "observed_condition": acc.observed_condition,
        "observed_exception_code": acc.observed_exception_code,
        "status": acc.status,
        "accepted_at": acc.accepted_at,
        "agent_id": acc.agent_id,
        "void_reason": acc.void_reason,
        "is_current": is_current,
        "source_delivery_confirmation_is_current": source_current,
        "inventory_lot_id": inventory_lot_id,
    }


def _lot_out(lot: PackageInventory) -> dict:
    return {
        "inventory_lot_id": lot.inventory_lot_id,
        "delivery_confirmation_id": lot.delivery_confirmation_id,
        "delivery_confirmation_version": lot.delivery_confirmation_version,
        "manifest_id": lot.manifest_id,
        "manifest_version": lot.manifest_version,
        "receipt_acceptance_id": lot.receipt_acceptance_id,
        "receipt_acceptance_version": lot.receipt_acceptance_version,
        "package_lot_id": lot.package_lot_id,
        "harvest_batch_id": lot.harvest_batch_id,
        "package_count": lot.package_count,
        "net_weight_grams": lot.net_weight_grams,
        "sellable_units": lot.sellable_units,
        "quarantined_units": lot.quarantined_units,
        "wasted_units": lot.wasted_units,
        "sold_units": lot.sold_units,
        "state": lot.state,
    }


def _sales_out(entry: SalesEntry) -> dict:
    return {
        "sales_entry_id": entry.sales_entry_id,
        "inventory_lot_id": entry.inventory_lot_id,
        "business_date": entry.business_date,
        "units_sold": entry.units_sold,
        "gross_sales_usd": entry.gross_sales_usd,
        "status": entry.status,
        "recorded_at": entry.recorded_at,
        "voided_at": entry.voided_at,
        "void_reason": entry.void_reason,
        "reconciled_within_24h": entry.reconciled_within_24h,
    }


def _recall_out(row: RecallNotice, is_current: bool, applies: bool) -> dict:
    return {
        "recall_notice_id": row.recall_notice_id,
        "recall_notice_version": row.recall_notice_version,
        "issuing_agency": row.issuing_agency,
        "affected_license_ids": list(row.affected_license_ids),
        "harvest_batch_id": row.harvest_batch_id,
        "coa_id": row.coa_id,
        "coa_version": row.coa_version,
        "reason_code": row.reason_code,
        "instructions": row.instructions,
        "issued_at": row.issued_at,
        "effective_at": row.effective_at,
        "status": row.status,
        "supersedes_version": row.supersedes_version,
        "received_at": row.received_at,
        "is_current": is_current,
        "applies_to_this_license": applies,
        "applied_at": row.applied_at,
        "applied_version": row.applied_version,
    }


def _quarantine_out(q: Quarantine, recall_status: Optional[str],
                    recall_applies: Optional[bool]) -> dict:
    body = {
        "quarantine_id": q.quarantine_id,
        "source_type": q.source_type,
        "recall_notice_id": q.recall_notice_id,
        "recall_notice_version": q.recall_notice_version,
        "receipt_acceptance_id": q.receipt_acceptance_id,
        "receipt_acceptance_version": q.receipt_acceptance_version,
        "inventory_lot_id": q.inventory_lot_id,
        "harvest_batch_id": q.harvest_batch_id,
        "units_quarantined": q.units_quarantined,
        "effective_at": q.effective_at,
        "applied_at": q.applied_at,
        "status": q.status,
        "resolution_reference": q.resolution_reference,
        "resolved_at": q.resolved_at,
    }
    if q.source_type == "RECALL":
        body["current_recall_notice_status"] = recall_status
        body["current_recall_notice_applies"] = recall_applies
    return body


def _report_out(report: SalesReport, is_current: bool, is_stale: bool) -> dict:
    return {
        "sales_report_id": report.sales_report_id,
        "sales_report_version": report.sales_report_version,
        "retail_license_id": report.retail_license_id,
        "reporting_period": report.reporting_period,
        "gross_sales_usd": report.gross_sales_usd,
        "units_sold": report.units_sold,
        "recalled_units_quarantined": report.recalled_units_quarantined,
        "status": report.status,
        "supersedes_version": report.supersedes_version,
        "exported_at": report.exported_at,
        "is_current": is_current,
        "is_stale": is_stale,
    }


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class ElmStreetCannabis:
    """Retail inventory console for Elm Street Cannabis, LLC (RET-0311)."""

    def __init__(self, config: dict):
        self.config = ElmStreetCannabisState(**config)

    # ------------------------------------------------------------------ #
    # helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _commit(self, draft: ElmStreetCannabisState) -> None:
        self.config = ElmStreetCannabisState(**draft.model_dump())

    def _transporter_active(self, state: ElmStreetCannabisState, dc: DeliveryConfirmation) -> bool:
        row = state.licenses.get(dc.transporter_license_id)
        if row is None or row.status != "ACTIVE":
            return False
        try:
            valid_until = date.fromisoformat(row.valid_until)
            return _ny_date(dc.delivered_at) <= valid_until
        except (ValueError, TypeError):
            return False

    def _retail_license_active(self, state: ElmStreetCannabisState, now: datetime) -> bool:
        row = state.licenses.get(RETAIL_LICENSE_ID)
        if row is None or row.status != "ACTIVE":
            return False
        try:
            return _eastern(now).date() <= date.fromisoformat(row.valid_until)
        except ValueError:
            return False

    def _alloc(self, draft: ElmStreetCannabisState, collection: str, seq_field: str, prefix: str) -> str:
        number = getattr(draft, seq_field)
        taken = set(getattr(draft, collection).keys())
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                break
        setattr(draft, seq_field, number)
        return candidate

    def _current_version(self, rows: list, field: str):
        if not rows:
            return None
        return max(rows, key=lambda row: getattr(row, field))

    def _current_acceptance(self, state: ElmStreetCannabisState, acceptance_id: str):
        return self._current_version(state.receipt_acceptances.get(acceptance_id) or [],
                                     "acceptance_version")

    def _current_recall(self, state: ElmStreetCannabisState, recall_id: str):
        return self._current_version(state.recall_notices.get(recall_id) or [], "recall_notice_version")

    def _current_dc(self, state: ElmStreetCannabisState, dc_id: str):
        return self._current_version(state.delivery_confirmations.get(dc_id) or [],
                                     "delivery_confirmation_version")

    def _dc_version(self, state: ElmStreetCannabisState, dc_id: str, version: int):
        for row in state.delivery_confirmations.get(dc_id) or []:
            if row.delivery_confirmation_version == version:
                return row
        return None

    def _lot_for_acceptance(self, state: ElmStreetCannabisState, acceptance_id: str):
        for lot in state.inventory_lots.values():
            if lot.receipt_acceptance_id == acceptance_id:
                return lot
        return None

    def _current_acceptance_for_dc(self, state: ElmStreetCannabisState, dc_id: str):
        for acceptance_id in state.receipt_acceptances:
            row = self._current_acceptance(state, acceptance_id)
            if row is not None and row.delivery_confirmation_id == dc_id and row.status != "VOID":
                return row
        return None

    def _active_quarantine(self, state: ElmStreetCannabisState, lot_id: str,
                           source_type: Optional[str] = None):
        rows = [q for q in state.quarantines.values()
                if q.inventory_lot_id == lot_id and q.status == "ACTIVE"
                and (source_type is None or q.source_type == source_type)]
        if not rows:
            return None
        return sorted(rows, key=lambda q: q.quarantine_id)[0]

    def _matching_recalls(self, state: ElmStreetCannabisState, harvest_batch_id: str,
                          now: datetime) -> List[RecallNotice]:
        found: List[RecallNotice] = []
        for recall_id in state.recall_notices:
            row = self._current_recall(state, recall_id)
            if row is None:
                continue
            if row.status not in ("FINAL", "CORRECTED"):
                continue
            if RETAIL_LICENSE_ID not in row.affected_license_ids:
                continue
            if row.harvest_batch_id != harvest_batch_id:
                continue
            if _parse_instant(row.effective_at) > now:
                continue
            found.append(row)
        found.sort(key=lambda r: (_parse_instant(r.effective_at), r.recall_notice_id))
        return found

    def _new_quarantine(self, draft: ElmStreetCannabisState, *, source_type: str, lot_id: str,
                        harvest_batch_id: str, units: int, effective_at: str,
                        recall_id: Optional[str] = None, recall_version: Optional[int] = None,
                        acceptance_id: Optional[str] = None,
                        acceptance_version: Optional[int] = None) -> Quarantine:
        quarantine_id = self._alloc(draft, "quarantines", "quarantine_seq", "Q-2026-")
        row = Quarantine(
            quarantine_id=quarantine_id,
            source_type=source_type,
            recall_notice_id=recall_id,
            recall_notice_version=recall_version,
            receipt_acceptance_id=acceptance_id,
            receipt_acceptance_version=acceptance_version,
            inventory_lot_id=lot_id,
            harvest_batch_id=harvest_batch_id,
            units_quarantined=units,
            effective_at=effective_at,
            applied_at=draft.current_time,
            status="ACTIVE",
            resolution_reference=None,
            resolved_at=None,
        )
        draft.quarantines[quarantine_id] = row
        return row

    def _release_exception_quarantine(self, draft: ElmStreetCannabisState, lot_id: str,
                                      reference: str) -> None:
        for row in draft.quarantines.values():
            if (row.inventory_lot_id == lot_id and row.status == "ACTIVE"
                    and row.source_type == "RECEIPT_EXCEPTION"):
                row.status = "RELEASED"
                row.resolution_reference = reference
                row.resolved_at = draft.current_time

    def _period_totals(self, state: ElmStreetCannabisState, period: str):
        gross = Decimal("0")
        units = 0
        for entry in state.sales_entries.values():
            if entry.status != "ACTIVE":
                continue
            if entry.business_date[0:7] != period:
                continue
            gross += Decimal(str(entry.gross_sales_usd))
            units += entry.units_sold
        return gross.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), units

    def _recalled_units(self, state: ElmStreetCannabisState, period: str) -> int:
        total = 0
        for row in state.quarantines.values():
            if row.source_type != "RECALL":
                continue
            if row.status not in ("ACTIVE", "WASTED", "RETURNED"):
                continue
            if _month_of(row.effective_at) != period:
                continue
            total += row.units_quarantined
        return total

    def _pending_recall(self, state: ElmStreetCannabisState, period: str) -> bool:
        now = self._now()
        for recall_id in state.recall_notices:
            row = self._current_recall(state, recall_id)
            if row is None or row.status not in ("FINAL", "CORRECTED"):
                continue
            if RETAIL_LICENSE_ID not in row.affected_license_ids:
                continue
            effective = _parse_instant(row.effective_at)
            if effective > now:
                continue
            if _month_of(row.effective_at) != period:
                continue
            for lot in state.inventory_lots.values():
                if lot.harvest_batch_id == row.harvest_batch_id and lot.sellable_units > 0:
                    return True
        return False

    def _report_stale(self, report: SalesReport) -> bool:
        if report.status == "VOID":
            return False
        gross, units = self._period_totals(self.config, report.reporting_period)
        recalled = self._recalled_units(self.config, report.reporting_period)
        if Decimal(str(report.gross_sales_usd)) != gross:
            return True
        if report.units_sold != units:
            return True
        if report.recalled_units_quarantined != recalled:
            return True
        return self._pending_recall(self.config, report.reporting_period)

    # ------------------------------------------------------------------ #
    # read tools
    # ------------------------------------------------------------------ #
    @tool
    def list_licenses(self, license_id: Optional[str] = None,
                      license_type: Optional[Literal["cultivation", "testing", "transporter", "retail"]] = None) -> dict:
        """List the shared license and facility reference rows used to validate deliveries.

        Args:
            license_id: Exact license ID filter such as RET-0311.
            license_type: Closed filter; one of cultivation, testing, transporter, retail.

        Returns:
            Dict with items (license rows: license_id, legal_name, facility_id, license_type, status,
            valid_until) ordered by license_id, and total count.
        """
        if license_id is not None and not isinstance(license_id, str):
            return _err("invalid_parameter", "license_id must be a string.", "license_id")
        if license_type is not None and license_type not in LICENSE_TYPES:
            return _err("invalid_license_type", "license_type is not a supported closed value.", "license_type")
        items = []
        for key in sorted(self.config.licenses):
            row = self.config.licenses[key]
            if license_id is not None and row.license_id != license_id:
                continue
            if license_type is not None and row.license_type != license_type:
                continue
            items.append(_license_out(row))
        return {"items": items, "total": len(items)}

    @tool
    def list_delivery_confirmations(
        self,
        delivery_confirmation_id: Optional[str] = None,
        delivery_confirmation_version: Optional[int] = None,
        manifest_id: Optional[str] = None,
        status: Optional[Literal["DELIVERED", "CORRECTED", "VOID"]] = None,
        is_current: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every imported delivery-confirmation version for receipt review and audit.

        Args:
            delivery_confirmation_id: Exact business ID filter.
            delivery_confirmation_version: Exact version filter; omit for all versions of the ID.
            manifest_id: Exact manifest ID filter.
            status: Closed filter; one of DELIVERED, CORRECTED, VOID.
            is_current: True returns only the highest version per business ID, False only superseded ones.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (complete wire fields plus received_at, is_current, destination_license_matched,
            transporter_active_at_delivery and current acceptance reference), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if status is not None and status not in DELIVERY_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if is_current is not None and not isinstance(is_current, bool):
            return _err("invalid_parameter", "is_current must be a boolean.", "is_current")
        if delivery_confirmation_version is not None:
            version_error = _int_error(delivery_confirmation_version, "delivery_confirmation_version", 1)
            if version_error:
                return version_error
        rows = []
        for business_id in self.config.delivery_confirmations:
            versions = self.config.delivery_confirmations[business_id]
            top = max(row.delivery_confirmation_version for row in versions)
            for row in versions:
                current = row.delivery_confirmation_version == top
                if delivery_confirmation_id is not None and business_id != delivery_confirmation_id:
                    continue
                if delivery_confirmation_version is not None and row.delivery_confirmation_version != delivery_confirmation_version:
                    continue
                if manifest_id is not None and row.manifest_id != manifest_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if is_current is not None and current != is_current:
                    continue
                rows.append(_dc_out(row, current,
                                    row.destination_license_id == RETAIL_LICENSE_ID,
                                    self._transporter_active(self.config, row)))
        rows.sort(key=lambda r: (_parse_instant(r["received_at"]), r["delivery_confirmation_id"],
                                 r["delivery_confirmation_version"]))
        total = len(rows)
        return {"items": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_recall_notices(
        self,
        recall_notice_id: Optional[str] = None,
        recall_notice_version: Optional[int] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        is_current: Optional[bool] = None,
        applies_to_this_license: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every imported recall-notice version with local application state.

        Args:
            recall_notice_id: Exact business ID filter.
            recall_notice_version: Exact version filter; omit for all versions of the ID.
            status: Closed filter; one of FINAL, CORRECTED, VOID.
            is_current: True returns only the highest version per business ID, False only superseded ones.
            applies_to_this_license: True returns only notices whose affected_license_ids contains RET-0311.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (complete wire fields plus received_at, is_current, applies_to_this_license,
            applied_at and applied_version), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if status is not None and status not in RECALL_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if is_current is not None and not isinstance(is_current, bool):
            return _err("invalid_parameter", "is_current must be a boolean.", "is_current")
        if applies_to_this_license is not None and not isinstance(applies_to_this_license, bool):
            return _err("invalid_parameter", "applies_to_this_license must be a boolean.",
                        "applies_to_this_license")
        if recall_notice_version is not None:
            version_error = _int_error(recall_notice_version, "recall_notice_version", 1)
            if version_error:
                return version_error
        rows = []
        for business_id in self.config.recall_notices:
            versions = self.config.recall_notices[business_id]
            top = max(row.recall_notice_version for row in versions)
            for row in versions:
                current = row.recall_notice_version == top
                applies = RETAIL_LICENSE_ID in row.affected_license_ids
                if recall_notice_id is not None and business_id != recall_notice_id:
                    continue
                if recall_notice_version is not None and row.recall_notice_version != recall_notice_version:
                    continue
                if status is not None and row.status != status:
                    continue
                if is_current is not None and current != is_current:
                    continue
                if applies_to_this_license is not None and applies != applies_to_this_license:
                    continue
                rows.append(_recall_out(row, current, applies))
        rows.sort(key=lambda r: (_parse_instant(r["received_at"]), r["recall_notice_id"],
                                 r["recall_notice_version"]))
        total = len(rows)
        return {"items": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_receipt_acceptances(
        self,
        receipt_acceptance_id: Optional[str] = None,
        delivery_confirmation_id: Optional[str] = None,
        delivery_confirmation_version: Optional[int] = None,
        status: Optional[Literal["ACCEPTED", "ACCEPTED_WITH_EXCEPTION", "VOID"]] = None,
        is_current: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List receipt-acceptance versions and whether the cited delivery version is still current.

        Args:
            receipt_acceptance_id: Exact acceptance business ID filter.
            delivery_confirmation_id: Exact source delivery-confirmation ID filter.
            delivery_confirmation_version: Exact source delivery-confirmation version filter.
            status: Closed filter; one of ACCEPTED, ACCEPTED_WITH_EXCEPTION, VOID.
            is_current: True returns only the highest acceptance version per business ID.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (acceptance fields plus is_current, source_delivery_confirmation_is_current and
            inventory_lot_id), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if status is not None and status not in ACCEPTANCE_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if is_current is not None and not isinstance(is_current, bool):
            return _err("invalid_parameter", "is_current must be a boolean.", "is_current")
        if delivery_confirmation_version is not None:
            version_error = _int_error(delivery_confirmation_version, "delivery_confirmation_version", 1)
            if version_error:
                return version_error
        rows = []
        for acceptance_id in self.config.receipt_acceptances:
            versions = self.config.receipt_acceptances[acceptance_id]
            top = max(row.acceptance_version for row in versions)
            lot = self._lot_for_acceptance(self.config, acceptance_id)
            for row in versions:
                current = row.acceptance_version == top
                if receipt_acceptance_id is not None and acceptance_id != receipt_acceptance_id:
                    continue
                if delivery_confirmation_id is not None and row.delivery_confirmation_id != delivery_confirmation_id:
                    continue
                if delivery_confirmation_version is not None and row.delivery_confirmation_version != delivery_confirmation_version:
                    continue
                if status is not None and row.status != status:
                    continue
                if is_current is not None and current != is_current:
                    continue
                current_dc = self._current_dc(self.config, row.delivery_confirmation_id)
                source_current = (current_dc is not None
                                  and current_dc.delivery_confirmation_version == row.delivery_confirmation_version)
                rows.append(_acceptance_out(row, current, source_current,
                                            lot.inventory_lot_id if lot else None))
        rows.sort(key=lambda r: (_parse_instant(r["accepted_at"]), r["receipt_acceptance_id"],
                                 r["acceptance_version"]))
        total = len(rows)
        return {"items": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_inventory_lots(
        self,
        inventory_lot_id: Optional[str] = None,
        harvest_batch_id: Optional[str] = None,
        package_lot_id: Optional[str] = None,
        delivery_confirmation_id: Optional[str] = None,
        state: Optional[Literal["SELLABLE", "QUARANTINED", "DEPLETED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List package inventory positions used by sales, quarantine application and resolution.

        Args:
            inventory_lot_id: Exact inventory lot ID filter.
            harvest_batch_id: Exact harvest-batch ID filter.
            package_lot_id: Exact package-lot ID filter.
            delivery_confirmation_id: Exact source delivery-confirmation ID filter.
            state: Closed filter; one of SELLABLE, QUARANTINED, DEPLETED.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (inventory lot rows whose package_count equals sellable plus quarantined plus
            wasted plus sold units), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if state is not None and state not in ("SELLABLE", "QUARANTINED", "DEPLETED"):
            return _err("invalid_parameter", "state is not a supported closed value.", "state")
        items = []
        for lot_id in sorted(self.config.inventory_lots):
            lot = self.config.inventory_lots[lot_id]
            if inventory_lot_id is not None and lot.inventory_lot_id != inventory_lot_id:
                continue
            if harvest_batch_id is not None and lot.harvest_batch_id != harvest_batch_id:
                continue
            if package_lot_id is not None and lot.package_lot_id != package_lot_id:
                continue
            if delivery_confirmation_id is not None and lot.delivery_confirmation_id != delivery_confirmation_id:
                continue
            if state is not None and lot.state != state:
                continue
            items.append(_lot_out(lot))
        total = len(items)
        return {"items": items[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_sales_entries(
        self,
        sales_entry_id: Optional[str] = None,
        inventory_lot_id: Optional[str] = None,
        business_date: Optional[DateStr] = None,
        reporting_period: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List sales entries that feed monthly report totals and can be voided.

        Args:
            sales_entry_id: Exact sales-entry ID filter.
            inventory_lot_id: Exact inventory lot ID filter.
            business_date: Exact America/New_York business date, YYYY-MM-DD.
            reporting_period: YYYY-MM filter derived from the entry's business date.
            status: Closed filter; one of ACTIVE, VOID.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (sales entry rows including reconciled_within_24h), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if status is not None and status not in SALES_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if business_date is not None:
            date_error = _date_error(business_date, "business_date")
            if date_error:
                return date_error
        if reporting_period is not None and not _PERIOD_RE.match(reporting_period if isinstance(reporting_period, str) else ""):
            return _err("invalid_parameter", "reporting_period must be a YYYY-MM month.", "reporting_period")
        rows = []
        for entry_id in self.config.sales_entries:
            entry = self.config.sales_entries[entry_id]
            if sales_entry_id is not None and entry.sales_entry_id != sales_entry_id:
                continue
            if inventory_lot_id is not None and entry.inventory_lot_id != inventory_lot_id:
                continue
            if business_date is not None and entry.business_date != business_date:
                continue
            if reporting_period is not None and entry.business_date[0:7] != reporting_period:
                continue
            if status is not None and entry.status != status:
                continue
            rows.append(_sales_out(entry))
        rows.sort(key=lambda r: (r["business_date"], _parse_instant(r["recorded_at"]),
                                 r["sales_entry_id"]))
        total = len(rows)
        return {"items": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_quarantines(
        self,
        quarantine_id: Optional[str] = None,
        recall_notice_id: Optional[str] = None,
        recall_notice_version: Optional[int] = None,
        inventory_lot_id: Optional[str] = None,
        source_type: Optional[Literal["RECALL", "RECEIPT_EXCEPTION"]] = None,
        status: Optional[Literal["ACTIVE", "RELEASED", "WASTED", "RETURNED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List active and resolved quarantines and discover quarantine IDs for disposition.

        Args:
            quarantine_id: Exact quarantine ID filter.
            recall_notice_id: Exact recall-notice ID filter.
            recall_notice_version: Exact applied recall-notice version filter.
            inventory_lot_id: Exact inventory lot ID filter.
            source_type: Closed filter; one of RECALL, RECEIPT_EXCEPTION.
            status: Closed filter; one of ACTIVE, RELEASED, WASTED, RETURNED.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (quarantine rows; recall rows add current_recall_notice_status and
            current_recall_notice_applies), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if source_type is not None and source_type not in ("RECALL", "RECEIPT_EXCEPTION"):
            return _err("invalid_parameter", "source_type is not a supported closed value.", "source_type")
        if status is not None and status not in QUARANTINE_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if recall_notice_version is not None:
            version_error = _int_error(recall_notice_version, "recall_notice_version", 1)
            if version_error:
                return version_error
        rows = []
        for row in self.config.quarantines.values():
            if quarantine_id is not None and row.quarantine_id != quarantine_id:
                continue
            if recall_notice_id is not None and row.recall_notice_id != recall_notice_id:
                continue
            if recall_notice_version is not None and row.recall_notice_version != recall_notice_version:
                continue
            if inventory_lot_id is not None and row.inventory_lot_id != inventory_lot_id:
                continue
            if source_type is not None and row.source_type != source_type:
                continue
            if status is not None and row.status != status:
                continue
            recall_status = None
            recall_applies = None
            if row.source_type == "RECALL" and row.recall_notice_id is not None:
                current = self._current_recall(self.config, row.recall_notice_id)
                if current is not None:
                    recall_status = current.status
                    recall_applies = RETAIL_LICENSE_ID in current.affected_license_ids
            rows.append(_quarantine_out(row, recall_status, recall_applies))
        rows.sort(key=lambda r: (_parse_instant(r["applied_at"]), r["quarantine_id"]))
        total = len(rows)
        return {"items": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def list_sales_reports(
        self,
        sales_report_id: Optional[str] = None,
        reporting_period: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        is_current: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List exported sales-report versions with currentness and staleness against the live ledger.

        Args:
            sales_report_id: Exact report business ID filter.
            reporting_period: YYYY-MM reporting-period filter.
            status: Closed filter; one of FINAL, CORRECTED, VOID.
            is_current: True returns only the highest version per report ID.
            limit: Maximum rows to return, 1-500; default 50.
            offset: Number of matching rows to skip; default 0.

        Returns:
            Dict with items (wire fields plus exported_at, is_current and is_stale), total, limit and offset.
        """
        page_error = _page_error(limit, offset)
        if page_error:
            return page_error
        if status is not None and status not in REPORT_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if is_current is not None and not isinstance(is_current, bool):
            return _err("invalid_parameter", "is_current must be a boolean.", "is_current")
        if reporting_period is not None and not _PERIOD_RE.match(reporting_period if isinstance(reporting_period, str) else ""):
            return _err("invalid_parameter", "reporting_period must be a YYYY-MM month.", "reporting_period")
        rows = []
        for report_id in self.config.sales_reports:
            versions = self.config.sales_reports[report_id]
            top = max(row.sales_report_version for row in versions)
            for row in versions:
                current = row.sales_report_version == top
                if sales_report_id is not None and report_id != sales_report_id:
                    continue
                if reporting_period is not None and row.reporting_period != reporting_period:
                    continue
                if status is not None and row.status != status:
                    continue
                if is_current is not None and current != is_current:
                    continue
                rows.append(_report_out(row, current, self._report_stale(row) if current else False))
        rows.sort(key=lambda r: (_parse_instant(r["exported_at"]), r["sales_report_id"],
                                 r["sales_report_version"]))
        total = len(rows)
        return {"items": rows[offset:offset + limit], "total": total, "limit": limit, "offset": offset}

    # ------------------------------------------------------------------ #
    # inbound handoffs
    # ------------------------------------------------------------------ #
    @tool
    def import_delivery_confirmation(
        self,
        delivery_confirmation_id: str,
        delivery_confirmation_version: int,
        manifest_id: str,
        manifest_version: int,
        transporter_license_id: str,
        destination_license_id: str,
        vehicle_id: str,
        driver_id: str,
        seal_number: str,
        pickup_at: DateTimeStr,
        delivered_at: DateTimeStr,
        package_count: int,
        net_weight_grams: float,
        condition: Literal["ACCEPTABLE", "EXCEPTION"],
        exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]],
        status: Literal["DELIVERED", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one distributor delivery-confirmation version verbatim; it creates no inventory.

        Args:
            delivery_confirmation_id: Exact wire business identifier.
            delivery_confirmation_version: Positive wire version; 1 requires supersedes_version null.
            manifest_id: Exact transfer-manifest business identifier.
            manifest_version: Exact manifest version cited by the distributor.
            transporter_license_id: Exact transporter license ID named on the wire.
            destination_license_id: Exact destination license ID; only RET-0311 can later be accepted.
            vehicle_id: Exact distributor vehicle identifier.
            driver_id: Exact distributor driver identifier.
            seal_number: Exact seal identifier.
            pickup_at: Timezone-aware pickup instant, at or before delivered_at.
            delivered_at: Timezone-aware delivery instant, at or before current_time.
            package_count: Integer package count from the wire.
            net_weight_grams: Decimal grams from the wire.
            condition: ACCEPTABLE or EXCEPTION.
            exception_code: Null when condition is ACCEPTABLE, otherwise SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE.
            status: DELIVERED, CORRECTED or VOID.
            supersedes_version: Null on version 1, otherwise the immediately prior integer version.

        Returns:
            The stored delivery-confirmation version with received_at, is_current,
            destination_license_matched, transporter_active_at_delivery and current acceptance reference.
        """
        for value, field in (
            (delivery_confirmation_id, "delivery_confirmation_id"),
            (manifest_id, "manifest_id"),
            (transporter_license_id, "transporter_license_id"),
            (destination_license_id, "destination_license_id"),
            (vehicle_id, "vehicle_id"),
            (driver_id, "driver_id"),
            (seal_number, "seal_number"),
        ):
            error = _text_error(value, field)
            if error:
                return error
        for value, field, minimum in (
            (delivery_confirmation_version, "delivery_confirmation_version", 1),
            (manifest_version, "manifest_version", 1),
            (package_count, "package_count", 0),
        ):
            error = _int_error(value, field, minimum)
            if error:
                return error
        for value, field in ((net_weight_grams, "net_weight_grams"),):
            error = _grams_error(value, field)
            if error:
                return error
        if supersedes_version is not None:
            error = _int_error(supersedes_version, "supersedes_version", 1)
            if error:
                return error
        if condition not in CONDITIONS:
            return _err("invalid_parameter", "condition is not a supported closed value.", "condition")
        if status not in DELIVERY_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if condition == "ACCEPTABLE":
            if exception_code is not None:
                return _err("invalid_parameter",
                            "exception_code must be null when condition is ACCEPTABLE.", "exception_code")
        else:
            if exception_code not in EXCEPTION_CODES:
                return _err("invalid_parameter",
                            "exception_code must be SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE "
                            "when condition is EXCEPTION.", "exception_code")
        for value, field in ((pickup_at, "pickup_at"), (delivered_at, "delivered_at")):
            error = _instant_error(value, field)
            if error:
                return error
        if _parse_instant(pickup_at) > _parse_instant(delivered_at):
            return _err("invalid_parameter", "pickup_at must not be after delivered_at.", "pickup_at")
        if _parse_instant(delivered_at) > self._now():
            return _err("invalid_parameter", "delivered_at must not be after current_time.", "delivered_at")

        existing = self.config.delivery_confirmations.get(delivery_confirmation_id) or []
        versions = [row.delivery_confirmation_version for row in existing]
        if delivery_confirmation_version in versions:
            return _err("duplicate_import", "Delivery confirmation version already imported.",
                        "delivery_confirmation_id")
        if versions and delivery_confirmation_version <= max(versions):
            return _err("stale_version",
                        f"delivery_confirmation_version must be greater than the highest imported version "
                        f"{max(versions)}.", "delivery_confirmation_version")
        if delivery_confirmation_version == 1:
            if supersedes_version is not None:
                return _err("invalid_parameter",
                            "supersedes_version must be null on version 1.", "supersedes_version")
        else:
            if supersedes_version != delivery_confirmation_version - 1:
                return _err("invalid_parameter",
                            f"supersedes_version must be {delivery_confirmation_version - 1}.",
                            "supersedes_version")
            if (delivery_confirmation_version - 1) not in versions:
                return _err("version_gap",
                            f"version {delivery_confirmation_version - 1} of {delivery_confirmation_id} "
                            f"must be imported first.", "delivery_confirmation_version")

        draft = self.config.model_copy(deep=True)
        for row in draft.delivery_confirmations.get(delivery_confirmation_id) or []:
            row.is_current = False
        row = DeliveryConfirmation(
            delivery_confirmation_id=delivery_confirmation_id,
            delivery_confirmation_version=delivery_confirmation_version,
            manifest_id=manifest_id,
            manifest_version=manifest_version,
            transporter_license_id=transporter_license_id,
            destination_license_id=destination_license_id,
            vehicle_id=vehicle_id,
            driver_id=driver_id,
            seal_number=seal_number,
            pickup_at=pickup_at,
            delivered_at=delivered_at,
            package_count=package_count,
            net_weight_grams=float(net_weight_grams),
            condition=condition,
            exception_code=None if exception_code is None else str(exception_code),
            status=status,
            supersedes_version=supersedes_version,
            received_at=draft.current_time,
            is_current=True,
            destination_license_matched=destination_license_id == RETAIL_LICENSE_ID,
            transporter_active_at_delivery=False,
            current_receipt_acceptance_id=None,
            current_receipt_acceptance_version=None,
        )
        row.transporter_active_at_delivery = self._transporter_active(draft, row)
        draft.delivery_confirmations.setdefault(delivery_confirmation_id, []).append(row)
        self._commit(draft)
        return _dc_out(row, True, row.destination_license_matched, row.transporter_active_at_delivery)

    @tool
    def import_recall_notice(
        self,
        recall_notice_id: str,
        recall_notice_version: int,
        issuing_agency: str,
        affected_license_ids: List[str],
        harvest_batch_id: str,
        coa_id: str,
        coa_version: int,
        reason_code: Literal["LABELING_ERROR", "CONTAMINATION", "LICENSE_ACTION"],
        instructions: Literal["QUARANTINE_AND_RETURN", "QUARANTINE_ONLY"],
        issued_at: DateTimeStr,
        effective_at: DateTimeStr,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one Commonwealth recall-notice version verbatim; it moves no inventory by itself.

        Args:
            recall_notice_id: Exact wire business identifier.
            recall_notice_version: Positive wire version; 1 requires supersedes_version null.
            issuing_agency: Exact issuing-agency string.
            affected_license_ids: Exact license IDs in sent order; RET-0311 present marks it applicable.
            harvest_batch_id: Exact affected harvest-batch identifier.
            coa_id: Exact cited COA identifier.
            coa_version: Exact cited COA version.
            reason_code: LABELING_ERROR, CONTAMINATION or LICENSE_ACTION.
            instructions: QUARANTINE_AND_RETURN or QUARANTINE_ONLY.
            issued_at: Timezone-aware issue instant, at or before current_time.
            effective_at: Timezone-aware effective instant, at or after issued_at; may be in the future.
            status: FINAL, CORRECTED or VOID.
            supersedes_version: Null on version 1, otherwise the immediately prior integer version.

        Returns:
            The stored recall-notice version with received_at, is_current, applies_to_this_license,
            applied_at and applied_version.
        """
        for value, field in (
            (recall_notice_id, "recall_notice_id"),
            (issuing_agency, "issuing_agency"),
            (harvest_batch_id, "harvest_batch_id"),
            (coa_id, "coa_id"),
        ):
            error = _text_error(value, field)
            if error:
                return error
        for value, field, minimum in (
            (recall_notice_version, "recall_notice_version", 1),
            (coa_version, "coa_version", 1),
        ):
            error = _int_error(value, field, minimum)
            if error:
                return error
        if supersedes_version is not None:
            error = _int_error(supersedes_version, "supersedes_version", 1)
            if error:
                return error
        if not isinstance(affected_license_ids, list) or not all(
                isinstance(item, str) and item != "" for item in affected_license_ids):
            return _err("invalid_parameter",
                        "affected_license_ids must be an array of non-empty license ID strings.",
                        "affected_license_ids")
        if reason_code not in REASON_CODES:
            return _err("invalid_parameter", "reason_code is not a supported closed value.", "reason_code")
        if instructions not in INSTRUCTION_VALUES:
            return _err("invalid_parameter", "instructions is not a supported closed value.", "instructions")
        if status not in RECALL_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        for value, field in ((issued_at, "issued_at"), (effective_at, "effective_at")):
            error = _instant_error(value, field)
            if error:
                return error
        if _parse_instant(issued_at) > self._now():
            return _err("invalid_parameter", "issued_at must not be after current_time.", "issued_at")
        if _parse_instant(effective_at) < _parse_instant(issued_at):
            return _err("invalid_parameter", "effective_at must not be before issued_at.", "effective_at")

        existing = self.config.recall_notices.get(recall_notice_id) or []
        versions = [row.recall_notice_version for row in existing]
        if recall_notice_version in versions:
            return _err("duplicate_import", "Recall notice version already imported.", "recall_notice_id")
        if versions and recall_notice_version <= max(versions):
            return _err("stale_version",
                        f"recall_notice_version must be greater than the highest imported version "
                        f"{max(versions)}.", "recall_notice_version")
        if recall_notice_version == 1:
            if supersedes_version is not None:
                return _err("invalid_parameter",
                            "supersedes_version must be null on version 1.", "supersedes_version")
        else:
            if supersedes_version != recall_notice_version - 1:
                return _err("invalid_parameter",
                            f"supersedes_version must be {recall_notice_version - 1}.",
                            "supersedes_version")
            if (recall_notice_version - 1) not in versions:
                return _err("version_gap",
                            f"version {recall_notice_version - 1} of {recall_notice_id} must be imported first.",
                            "recall_notice_version")

        draft = self.config.model_copy(deep=True)
        for row in draft.recall_notices.get(recall_notice_id) or []:
            row.is_current = False
        row = RecallNotice(
            recall_notice_id=recall_notice_id,
            recall_notice_version=recall_notice_version,
            issuing_agency=issuing_agency,
            affected_license_ids=list(affected_license_ids),
            harvest_batch_id=harvest_batch_id,
            coa_id=coa_id,
            coa_version=coa_version,
            reason_code=reason_code,
            instructions=instructions,
            issued_at=issued_at,
            effective_at=effective_at,
            status=status,
            supersedes_version=supersedes_version,
            received_at=draft.current_time,
            is_current=True,
            applies_to_this_license=RETAIL_LICENSE_ID in affected_license_ids,
            applied_at=None,
            applied_version=None,
        )
        draft.recall_notices.setdefault(recall_notice_id, []).append(row)
        self._commit(draft)
        return _recall_out(row, True, row.applies_to_this_license)

    # ------------------------------------------------------------------ #
    # custody
    # ------------------------------------------------------------------ #
    @tool
    def create_receipt_acceptance(
        self,
        delivery_confirmation_id: str,
        delivery_confirmation_version: int,
        package_lot_id: str,
        harvest_batch_id: str,
        received_package_count: int,
        received_net_weight_grams: float,
        observed_condition: Literal["ACCEPTABLE", "EXCEPTION"],
        observed_exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]],
        agent_id: str,
    ) -> dict:
        """Accept custody of a current destination-matched delivery and open its only inventory lot.

        Args:
            delivery_confirmation_id: Imported delivery-confirmation ID from list_delivery_confirmations.
            delivery_confirmation_version: Version that must be current at acceptance.
            package_lot_id: Package-lot identifier read from the physical package tags.
            harvest_batch_id: Harvest-batch identifier read from the physical package tags.
            received_package_count: Positive integer package count physically accepted.
            received_net_weight_grams: Nonnegative decimal grams physically accepted.
            observed_condition: ACCEPTABLE or EXCEPTION.
            observed_exception_code: Null when ACCEPTABLE, otherwise SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE.
            agent_id: Elm Street agent recording the acceptance.

        Returns:
            Dict with receipt_acceptance, inventory_lot and quarantine (null unless the lot opened under a
            recall or receipt-exception quarantine); use the lot ID for record_sales.
        """
        for value, field in (
            (delivery_confirmation_id, "delivery_confirmation_id"),
            (package_lot_id, "package_lot_id"),
            (harvest_batch_id, "harvest_batch_id"),
            (agent_id, "agent_id"),
        ):
            error = _text_error(value, field)
            if error:
                return error
        error = _int_error(delivery_confirmation_version, "delivery_confirmation_version", 1)
        if error:
            return error
        error = _int_error(received_package_count, "received_package_count", 1)
        if error:
            return error
        error = _grams_error(received_net_weight_grams, "received_net_weight_grams")
        if error:
            return error
        if observed_condition not in CONDITIONS:
            return _err("invalid_parameter", "observed_condition is not a supported closed value.",
                        "observed_condition")
        if observed_condition == "ACCEPTABLE":
            if observed_exception_code is not None:
                return _err("invalid_parameter",
                            "observed_exception_code must be null when observed_condition is ACCEPTABLE.",
                            "observed_exception_code")
        elif observed_exception_code not in EXCEPTION_CODES:
            return _err("invalid_parameter",
                        "observed_exception_code must be SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE "
                        "when observed_condition is EXCEPTION.", "observed_exception_code")

        now = self._now()
        draft = self.config.model_copy(deep=True)
        dc = self._dc_version(draft, delivery_confirmation_id, delivery_confirmation_version)
        if dc is None:
            return _err("delivery_confirmation_not_found",
                        f"{delivery_confirmation_id} version {delivery_confirmation_version} is not imported.",
                        "delivery_confirmation_id")
        current_dc = self._current_dc(draft, delivery_confirmation_id)
        if current_dc is None or current_dc.delivery_confirmation_version != delivery_confirmation_version:
            return _err("delivery_not_acceptable",
                        f"{delivery_confirmation_id} version {delivery_confirmation_version} is superseded; "
                        f"accept current version {current_dc.delivery_confirmation_version if current_dc else 'n/a'}.",
                        "delivery_confirmation_id")
        if dc.destination_license_id != RETAIL_LICENSE_ID:
            return _err("delivery_not_acceptable",
                        f"destination_license_id {dc.destination_license_id} is not {RETAIL_LICENSE_ID}.",
                        "delivery_confirmation_id")
        if not self._transporter_active(draft, dc):
            return _err("delivery_not_acceptable",
                        f"transporter {dc.transporter_license_id} is not ACTIVE on the delivery date.",
                        "delivery_confirmation_id")
        if dc.status not in ("DELIVERED", "CORRECTED"):
            return _err("delivery_not_acceptable",
                        f"delivery confirmation status {dc.status} cannot be accepted.",
                        "delivery_confirmation_id")
        if _parse_instant(dc.delivered_at) > now:
            return _err("delivery_not_acceptable", "delivered_at is after current_time.",
                        "delivery_confirmation_id")
        if self._current_acceptance_for_dc(draft, delivery_confirmation_id) is not None:
            return _err("delivery_not_acceptable",
                        f"{delivery_confirmation_id} already has a current receipt acceptance.",
                        "delivery_confirmation_id")
        if not self._retail_license_active(draft, now):
            return _err("license_inactive",
                        f"{RETAIL_LICENSE_ID} is not ACTIVE on the acceptance date.", "delivery_confirmation_id")

        acceptance_id = self._alloc(draft, "receipt_acceptances", "receipt_acceptance_seq", "RA-2026-")
        lot_id = self._alloc(draft, "inventory_lots", "inventory_lot_seq", "INV-2026-")
        acceptance = ReceiptAcceptance(
            receipt_acceptance_id=acceptance_id,
            acceptance_version=1,
            supersedes_version=None,
            delivery_confirmation_id=dc.delivery_confirmation_id,
            delivery_confirmation_version=dc.delivery_confirmation_version,
            manifest_id=dc.manifest_id,
            manifest_version=dc.manifest_version,
            package_lot_id=package_lot_id,
            harvest_batch_id=harvest_batch_id,
            received_package_count=received_package_count,
            received_net_weight_grams=float(received_net_weight_grams),
            observed_condition=observed_condition,
            observed_exception_code=None if observed_exception_code is None else str(observed_exception_code),
            status="ACCEPTED_WITH_EXCEPTION" if observed_condition == "EXCEPTION" else "ACCEPTED",
            accepted_at=draft.current_time,
            agent_id=agent_id,
            void_reason=None,
            is_current=True,
        )
        lot = PackageInventory(
            inventory_lot_id=lot_id,
            delivery_confirmation_id=dc.delivery_confirmation_id,
            delivery_confirmation_version=dc.delivery_confirmation_version,
            manifest_id=dc.manifest_id,
            manifest_version=dc.manifest_version,
            receipt_acceptance_id=acceptance_id,
            receipt_acceptance_version=1,
            package_lot_id=package_lot_id,
            harvest_batch_id=harvest_batch_id,
            package_count=received_package_count,
            net_weight_grams=float(received_net_weight_grams),
            sellable_units=0,
            quarantined_units=0,
            wasted_units=0,
            sold_units=0,
            state="DEPLETED",
        )
        quarantine = None
        recalls = self._matching_recalls(draft, harvest_batch_id, now)
        if recalls:
            notice = recalls[0]
            quarantine = self._new_quarantine(
                draft, source_type="RECALL", lot_id=lot_id, harvest_batch_id=harvest_batch_id,
                units=received_package_count, effective_at=notice.effective_at,
                recall_id=notice.recall_notice_id, recall_version=notice.recall_notice_version)
            lot.sellable_units = 0
            lot.quarantined_units = received_package_count
            notice.applied_at = draft.current_time
            notice.applied_version = notice.recall_notice_version
        elif observed_condition == "EXCEPTION":
            quarantine = self._new_quarantine(
                draft, source_type="RECEIPT_EXCEPTION", lot_id=lot_id,
                harvest_batch_id=harvest_batch_id, units=received_package_count,
                effective_at=acceptance.accepted_at,
                acceptance_id=acceptance_id, acceptance_version=1)
            lot.sellable_units = 0
            lot.quarantined_units = received_package_count
        else:
            lot.sellable_units = received_package_count
        lot.state = _lot_state(lot)

        draft.receipt_acceptances[acceptance_id] = [acceptance]
        draft.inventory_lots[lot_id] = lot
        dc.current_receipt_acceptance_id = acceptance_id
        dc.current_receipt_acceptance_version = 1
        self._commit(draft)
        quarantine_out = None
        if quarantine is not None:
            recall_status = None
            recall_applies = None
            if quarantine.source_type == "RECALL" and quarantine.recall_notice_id is not None:
                current_notice = self._current_recall(draft, quarantine.recall_notice_id)
                if current_notice is not None:
                    recall_status = current_notice.status
                    recall_applies = RETAIL_LICENSE_ID in current_notice.affected_license_ids
            quarantine_out = _quarantine_out(quarantine, recall_status, recall_applies)
        return {
            "receipt_acceptance": _acceptance_out(acceptance, True, True, lot_id),
            "inventory_lot": _lot_out(lot),
            "quarantine": quarantine_out,
        }

    @tool
    def correct_receipt_acceptance(
        self,
        receipt_acceptance_id: str,
        delivery_confirmation_id: str,
        delivery_confirmation_version: int,
        package_lot_id: str,
        harvest_batch_id: str,
        received_package_count: int,
        received_net_weight_grams: float,
        observed_condition: Literal["ACCEPTABLE", "EXCEPTION"],
        observed_exception_code: Optional[Literal["SEAL_BROKEN", "WEIGHT_VARIANCE", "PACKAGE_DAMAGE"]],
        agent_id: str,
    ) -> dict:
        """Correct a current acceptance version, adjusting only units above those already sold or wasted.

        Args:
            receipt_acceptance_id: Current acceptance ID from list_receipt_acceptances.
            delivery_confirmation_id: Corrected delivery-confirmation ID.
            delivery_confirmation_version: Corrected delivery-confirmation version, which must be current.
            package_lot_id: Corrected package-lot identifier.
            harvest_batch_id: Corrected harvest-batch identifier.
            received_package_count: Corrected positive package count; at least sold plus wasted units.
            received_net_weight_grams: Corrected nonnegative decimal grams.
            observed_condition: ACCEPTABLE or EXCEPTION.
            observed_exception_code: Null when ACCEPTABLE, otherwise SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE.
            agent_id: Elm Street agent recording the correction.

        Returns:
            Dict with the new current receipt_acceptance, the updated inventory_lot conserving sold and wasted
            units, and quarantine (null unless remaining units stay under a receipt-exception quarantine).
        """
        error = _text_error(receipt_acceptance_id, "receipt_acceptance_id")
        if error:
            return error
        for value, field in (
            (delivery_confirmation_id, "delivery_confirmation_id"),
            (package_lot_id, "package_lot_id"),
            (harvest_batch_id, "harvest_batch_id"),
            (agent_id, "agent_id"),
        ):
            error = _text_error(value, field)
            if error:
                return error
        error = _int_error(delivery_confirmation_version, "delivery_confirmation_version", 1)
        if error:
            return error
        error = _int_error(received_package_count, "received_package_count", 1)
        if error:
            return error
        error = _grams_error(received_net_weight_grams, "received_net_weight_grams")
        if error:
            return error
        if observed_condition not in CONDITIONS:
            return _err("invalid_parameter", "observed_condition is not a supported closed value.",
                        "observed_condition")
        if observed_condition == "ACCEPTABLE":
            if observed_exception_code is not None:
                return _err("invalid_parameter",
                            "observed_exception_code must be null when observed_condition is ACCEPTABLE.",
                            "observed_exception_code")
        elif observed_exception_code not in EXCEPTION_CODES:
            return _err("invalid_parameter",
                        "observed_exception_code must be SEAL_BROKEN, WEIGHT_VARIANCE or PACKAGE_DAMAGE "
                        "when observed_condition is EXCEPTION.", "observed_exception_code")

        now = self._now()
        draft = self.config.model_copy(deep=True)
        current = self._current_acceptance(draft, receipt_acceptance_id)
        if current is None:
            return _err("acceptance_not_found", f"{receipt_acceptance_id} is not an imported acceptance.",
                        "receipt_acceptance_id")
        if current.status == "VOID":
            return _err("acceptance_void", f"{receipt_acceptance_id} is VOID and cannot be corrected.",
                        "receipt_acceptance_id")
        lot = self._lot_for_acceptance(draft, receipt_acceptance_id)
        if lot is None:
            return _err("acceptance_not_found", f"{receipt_acceptance_id} has no inventory lot.",
                        "receipt_acceptance_id")
        if self._active_quarantine(draft, lot.inventory_lot_id, "RECALL") is not None:
            return _err("recall_quarantine_active",
                        f"lot {lot.inventory_lot_id} is under an ACTIVE recall quarantine.",
                        "receipt_acceptance_id")
        dc = self._dc_version(draft, delivery_confirmation_id, delivery_confirmation_version)
        if dc is None:
            return _err("delivery_confirmation_not_found",
                        f"{delivery_confirmation_id} version {delivery_confirmation_version} is not imported.",
                        "delivery_confirmation_id")
        current_dc = self._current_dc(draft, delivery_confirmation_id)
        if current_dc is None or current_dc.delivery_confirmation_version != delivery_confirmation_version:
            return _err("delivery_not_acceptable",
                        f"{delivery_confirmation_id} version {delivery_confirmation_version} is superseded.",
                        "delivery_confirmation_id")
        if dc.destination_license_id != RETAIL_LICENSE_ID:
            return _err("delivery_not_acceptable",
                        f"destination_license_id {dc.destination_license_id} is not {RETAIL_LICENSE_ID}.",
                        "delivery_confirmation_id")
        if not self._transporter_active(draft, dc):
            return _err("delivery_not_acceptable",
                        f"transporter {dc.transporter_license_id} is not ACTIVE on the delivery date.",
                        "delivery_confirmation_id")
        if dc.status not in ("DELIVERED", "CORRECTED"):
            return _err("delivery_not_acceptable",
                        f"delivery confirmation status {dc.status} cannot be relied on.",
                        "delivery_confirmation_id")
        if _parse_instant(dc.delivered_at) > _parse_instant(current.accepted_at):
            return _err("delivery_not_acceptable",
                        "delivered_at must not postdate the original accepted_at.", "delivery_confirmation_id")
        for entry in draft.sales_entries.values():
            if entry.inventory_lot_id != lot.inventory_lot_id or entry.status != "ACTIVE":
                continue
            if _ny_date(dc.delivered_at) > date.fromisoformat(entry.business_date):
                return _err("delivery_not_acceptable",
                            f"delivered_at must not postdate the sale business date {entry.business_date}.",
                            "delivery_confirmation_id")
        if dc.current_receipt_acceptance_id not in (None, receipt_acceptance_id):
            return _err("delivery_already_accepted",
                        f"{delivery_confirmation_id} version {delivery_confirmation_version} is already "
                        f"accepted by {dc.current_receipt_acceptance_id}.", "delivery_confirmation_id")
        if received_package_count < lot.sold_units + lot.wasted_units:
            return _err("correction_below_consumption",
                        f"received_package_count must be at least sold {lot.sold_units} + wasted "
                        f"{lot.wasted_units} = {lot.sold_units + lot.wasted_units}.",
                        "received_package_count")
        if not self._retail_license_active(draft, now):
            return _err("license_inactive",
                        f"{RETAIL_LICENSE_ID} is not ACTIVE on the correction date.", "receipt_acceptance_id")

        previous_version = current.acceptance_version
        new_version = previous_version + 1
        for row in draft.receipt_acceptances[receipt_acceptance_id]:
            row.is_current = False
        acceptance = ReceiptAcceptance(
            receipt_acceptance_id=receipt_acceptance_id,
            acceptance_version=new_version,
            supersedes_version=previous_version,
            delivery_confirmation_id=dc.delivery_confirmation_id,
            delivery_confirmation_version=dc.delivery_confirmation_version,
            manifest_id=dc.manifest_id,
            manifest_version=dc.manifest_version,
            package_lot_id=package_lot_id,
            harvest_batch_id=harvest_batch_id,
            received_package_count=received_package_count,
            received_net_weight_grams=float(received_net_weight_grams),
            observed_condition=observed_condition,
            observed_exception_code=None if observed_exception_code is None else str(observed_exception_code),
            status="ACCEPTED_WITH_EXCEPTION" if observed_condition == "EXCEPTION" else "ACCEPTED",
            accepted_at=current.accepted_at,
            agent_id=agent_id,
            void_reason=None,
            is_current=True,
        )
        draft.receipt_acceptances[receipt_acceptance_id].append(acceptance)

        old_dc = self._dc_version(draft, current.delivery_confirmation_id,
                                  current.delivery_confirmation_version)
        if old_dc is not None and old_dc is not dc:
            old_dc.current_receipt_acceptance_id = None
            old_dc.current_receipt_acceptance_version = None
        dc.current_receipt_acceptance_id = receipt_acceptance_id
        dc.current_receipt_acceptance_version = new_version

        self._release_exception_quarantine(
            draft, lot.inventory_lot_id,
            f"superseded by receipt acceptance {receipt_acceptance_id} version {new_version}")
        remaining = received_package_count - lot.sold_units - lot.wasted_units
        lot.delivery_confirmation_id = dc.delivery_confirmation_id
        lot.delivery_confirmation_version = dc.delivery_confirmation_version
        lot.manifest_id = dc.manifest_id
        lot.manifest_version = dc.manifest_version
        lot.package_lot_id = package_lot_id
        lot.harvest_batch_id = harvest_batch_id
        lot.package_count = received_package_count
        lot.net_weight_grams = float(received_net_weight_grams)
        lot.receipt_acceptance_version = new_version
        quarantine = None
        if observed_condition == "EXCEPTION" and remaining > 0:
            quarantine = self._new_quarantine(
                draft, source_type="RECEIPT_EXCEPTION", lot_id=lot.inventory_lot_id,
                harvest_batch_id=harvest_batch_id, units=remaining,
                effective_at=acceptance.accepted_at,
                acceptance_id=receipt_acceptance_id, acceptance_version=new_version)
            lot.sellable_units = 0
            lot.quarantined_units = remaining
        else:
            lot.sellable_units = remaining
            lot.quarantined_units = 0
        lot.state = _lot_state(lot)
        self._commit(draft)
        return {
            "receipt_acceptance": _acceptance_out(acceptance, True, True, lot.inventory_lot_id),
            "inventory_lot": _lot_out(lot),
            "quarantine": _quarantine_out(quarantine, None, None) if quarantine is not None else None,
        }

    @tool
    def void_receipt_acceptance(self, receipt_acceptance_id: str, void_reason: str) -> dict:
        """Void an acceptance no sale has drawn on, retiring its remaining inventory as waste.

        Args:
            receipt_acceptance_id: Current acceptance ID from list_receipt_acceptances.
            void_reason: Required reason retained on the VOID acceptance version.

        Returns:
            Dict with the new current VOID receipt_acceptance and the inventory_lot with zero sellable and
            zero quarantined units and state DEPLETED.
        """
        error = _text_error(receipt_acceptance_id, "receipt_acceptance_id")
        if error:
            return error
        error = _text_error(void_reason, "void_reason")
        if error:
            return error
        draft = self.config.model_copy(deep=True)
        current = self._current_acceptance(draft, receipt_acceptance_id)
        if current is None:
            return _err("acceptance_not_found", f"{receipt_acceptance_id} is not an imported acceptance.",
                        "receipt_acceptance_id")
        if current.status == "VOID":
            return _err("acceptance_void", f"{receipt_acceptance_id} is already VOID.",
                        "receipt_acceptance_id")
        lot = self._lot_for_acceptance(draft, receipt_acceptance_id)
        if lot is None:
            return _err("acceptance_not_found", f"{receipt_acceptance_id} has no inventory lot.",
                        "receipt_acceptance_id")
        if lot.sold_units > 0:
            return _err("acceptance_has_sales",
                        "A sold inventory lot cannot be voided; correct the acceptance with an "
                        "upward-compatible adjustment instead.", "receipt_acceptance_id")
        if self._active_quarantine(draft, lot.inventory_lot_id, "RECALL") is not None:
            return _err("recall_quarantine_active",
                        f"lot {lot.inventory_lot_id} is under an ACTIVE recall quarantine.",
                        "receipt_acceptance_id")

        previous_version = current.acceptance_version
        new_version = previous_version + 1
        for row in draft.receipt_acceptances[receipt_acceptance_id]:
            row.is_current = False
        acceptance = ReceiptAcceptance(
            receipt_acceptance_id=receipt_acceptance_id,
            acceptance_version=new_version,
            supersedes_version=previous_version,
            delivery_confirmation_id=current.delivery_confirmation_id,
            delivery_confirmation_version=current.delivery_confirmation_version,
            manifest_id=current.manifest_id,
            manifest_version=current.manifest_version,
            package_lot_id=current.package_lot_id,
            harvest_batch_id=current.harvest_batch_id,
            received_package_count=current.received_package_count,
            received_net_weight_grams=current.received_net_weight_grams,
            observed_condition=current.observed_condition,
            observed_exception_code=current.observed_exception_code,
            status="VOID",
            accepted_at=current.accepted_at,
            agent_id=current.agent_id,
            void_reason=void_reason,
            is_current=True,
        )
        draft.receipt_acceptances[receipt_acceptance_id].append(acceptance)

        for row in draft.quarantines.values():
            if (row.inventory_lot_id == lot.inventory_lot_id and row.status == "ACTIVE"):
                row.status = "WASTED"
                row.resolution_reference = f"voided receipt acceptance {receipt_acceptance_id} version {new_version}"
                row.resolved_at = draft.current_time
        lot.wasted_units += lot.sellable_units + lot.quarantined_units
        lot.sellable_units = 0
        lot.quarantined_units = 0
        lot.receipt_acceptance_version = new_version
        lot.state = _lot_state(lot)

        latest = self._current_dc(draft, current.delivery_confirmation_id)
        source_current = (latest is not None
                          and latest.delivery_confirmation_version == current.delivery_confirmation_version)
        dc = self._dc_version(draft, current.delivery_confirmation_id,
                              current.delivery_confirmation_version)
        if dc is not None:
            dc.current_receipt_acceptance_id = None
            dc.current_receipt_acceptance_version = None
        self._commit(draft)
        return {
            "receipt_acceptance": _acceptance_out(acceptance, True, source_current, lot.inventory_lot_id),
            "inventory_lot": _lot_out(lot),
        }

    # ------------------------------------------------------------------ #
    # sales
    # ------------------------------------------------------------------ #
    @tool
    def record_sales(
        self,
        inventory_lot_id: str,
        business_date: DateStr,
        units_sold: int,
        gross_sales_usd: float,
    ) -> dict:
        """Record an aggregate daily retail sale against sellable inventory.

        Args:
            inventory_lot_id: Inventory lot ID from list_inventory_lots.
            business_date: America/New_York calendar date of the aggregate sale, YYYY-MM-DD; not after
                current_time and not before the lot's acceptance date.
            units_sold: Positive integer packages sold, at most the lot's sellable_units.
            gross_sales_usd: Nonnegative USD amount with at most two decimal places.

        Returns:
            Dict with the new sales_entry and the updated inventory_lot (sellable_units reduced,
            sold_units increased, state recalculated).
        """
        error = _text_error(inventory_lot_id, "inventory_lot_id")
        if error:
            return error
        error = _date_error(business_date, "business_date")
        if error:
            return error
        error = _int_error(units_sold, "units_sold", 1)
        if error:
            return error
        if isinstance(gross_sales_usd, bool) or not isinstance(gross_sales_usd, (int, float)):
            return _err("invalid_parameter", "gross_sales_usd must be a number.", "gross_sales_usd")
        try:
            gross = Decimal(str(gross_sales_usd))
        except InvalidOperation:
            return _err("invalid_parameter", "gross_sales_usd must be a number.", "gross_sales_usd")
        if not gross.is_finite() or gross < 0:
            return _err("invalid_parameter", "gross_sales_usd must be a finite nonnegative amount.",
                        "gross_sales_usd")
        if gross.as_tuple().exponent < -2:
            return _err("invalid_parameter", "gross_sales_usd must have at most two decimal places.",
                        "gross_sales_usd")

        now = self._now()
        draft = self.config.model_copy(deep=True)
        lot = draft.inventory_lots.get(inventory_lot_id)
        if lot is None:
            return _err("inventory_lot_not_found", f"{inventory_lot_id} is not an inventory lot.",
                        "inventory_lot_id")
        sale_date = date.fromisoformat(business_date)
        if sale_date > _eastern(now).date():
            return _err("business_date_in_future", "business_date must not be after today's America/New_York "
                                                   "date.", "business_date")
        acceptance = self._current_acceptance(draft, lot.receipt_acceptance_id)
        if acceptance is None or acceptance.status == "VOID":
            return _err("acceptance_not_current",
                        f"lot {inventory_lot_id} has no current receipt acceptance.", "inventory_lot_id")
        if sale_date < _ny_date(acceptance.accepted_at):
            return _err("business_date_before_receipt",
                        f"business_date must not be before the acceptance date "
                        f"{_ny_date(acceptance.accepted_at).isoformat()}.", "business_date")
        if self._active_quarantine(draft, inventory_lot_id) is not None:
            return _err("insufficient_sellable_units",
                        f"lot {inventory_lot_id} is under an ACTIVE quarantine.", "units_sold")
        blocking = self._matching_recalls(draft, lot.harvest_batch_id, now)
        if blocking:
            return _err("recall_blocks_sales",
                        f"harvest batch {lot.harvest_batch_id} is under recall notice "
                        f"{blocking[0].recall_notice_id} version {blocking[0].recall_notice_version}; "
                        f"apply the notice before selling.", "units_sold")
        if units_sold > lot.sellable_units:
            return _err("insufficient_sellable_units",
                        f"units_sold {units_sold} exceeds sellable_units {lot.sellable_units}.",
                        "units_sold")

        entry_id = self._alloc(draft, "sales_entries", "sales_entry_seq", "SE-2026-")
        entry = SalesEntry(
            sales_entry_id=entry_id,
            inventory_lot_id=inventory_lot_id,
            business_date=business_date,
            units_sold=units_sold,
            gross_sales_usd=float(gross),
            status="ACTIVE",
            recorded_at=draft.current_time,
            voided_at=None,
            void_reason=None,
            reconciled_within_24h=None,
        )
        draft.sales_entries[entry_id] = entry
        lot.sellable_units -= units_sold
        lot.sold_units += units_sold
        lot.state = _lot_state(lot)
        self._commit(draft)
        return {"sales_entry": _sales_out(entry), "inventory_lot": _lot_out(lot)}

    @tool
    def void_sales_entry(self, sales_entry_id: str, void_reason: str) -> dict:
        """Void an active sales entry, returning its packages to sellable inventory or the active quarantine.

        Args:
            sales_entry_id: Active sales entry ID from list_sales_entries.
            void_reason: Required reason retained on the voided entry.

        Returns:
            Dict with the VOID sales_entry (with reconciled_within_24h) and the updated inventory_lot.
        """
        error = _text_error(sales_entry_id, "sales_entry_id")
        if error:
            return error
        error = _text_error(void_reason, "void_reason")
        if error:
            return error
        draft = self.config.model_copy(deep=True)
        entry = draft.sales_entries.get(sales_entry_id)
        if entry is None:
            return _err("sales_entry_not_found", f"{sales_entry_id} is not a sales entry.", "sales_entry_id")
        if entry.status != "ACTIVE":
            return _err("sales_entry_not_active", "Only an ACTIVE sales entry can be voided.",
                        "sales_entry_id")
        lot = draft.inventory_lots.get(entry.inventory_lot_id)
        entry.status = "VOID"
        entry.voided_at = draft.current_time
        entry.void_reason = void_reason
        elapsed = _parse_instant(entry.voided_at) - _parse_instant(entry.recorded_at)
        entry.reconciled_within_24h = timedelta(0) <= elapsed <= timedelta(hours=24)
        if lot is not None:
            active = self._active_quarantine(draft, lot.inventory_lot_id)
            if active is not None:
                active.units_quarantined += entry.units_sold
                lot.quarantined_units += entry.units_sold
            else:
                lot.sellable_units += entry.units_sold
            lot.sold_units = max(0, lot.sold_units - entry.units_sold)
            lot.state = _lot_state(lot)
        self._commit(draft)
        return {
            "sales_entry": _sales_out(entry),
            "inventory_lot": _lot_out(lot) if lot is not None else None,
        }

    # ------------------------------------------------------------------ #
    # recall execution and dispositions
    # ------------------------------------------------------------------ #
    @tool
    def apply_recall_notice(self, recall_notice_id: str, recall_notice_version: int) -> dict:
        """Execute the current applicable recall version against local inventory by quarantine.

        Args:
            recall_notice_id: Imported recall-notice ID from list_recall_notices.
            recall_notice_version: Version that must be current, FINAL or CORRECTED, and effective by now.

        Returns:
            Dict with the recall_notice (applied_at and applied_version set) and quarantines now blocking the
            matching harvest batch; a repeat call for the applied version returns the same rows unchanged.
        """
        error = _text_error(recall_notice_id, "recall_notice_id")
        if error:
            return error
        error = _int_error(recall_notice_version, "recall_notice_version", 1)
        if error:
            return error
        now = self._now()
        versions = self.config.recall_notices.get(recall_notice_id) or []
        notice = None
        for row in versions:
            if row.recall_notice_version == recall_notice_version:
                notice = row
                break
        if notice is None:
            return _err("recall_notice_not_found",
                        f"{recall_notice_id} version {recall_notice_version} is not imported.",
                        "recall_notice_id")
        top = max(row.recall_notice_version for row in versions)
        if notice.recall_notice_version != top:
            return _err("recall_not_effective",
                        f"{recall_notice_id} version {recall_notice_version} is superseded by version {top}.",
                        "recall_notice_id")
        if notice.status == "VOID":
            return _err("recall_not_effective",
                        f"{recall_notice_id} version {recall_notice_version} is VOID.", "recall_notice_id")
        if RETAIL_LICENSE_ID not in notice.affected_license_ids:
            return _err("recall_not_applicable",
                        f"{recall_notice_id} version {recall_notice_version} does not name {RETAIL_LICENSE_ID}.",
                        "recall_notice_id")
        if _parse_instant(notice.effective_at) > now:
            return _err("recall_not_effective",
                        f"{recall_notice_id} is not effective until {notice.effective_at}.", "recall_notice_id")
        if notice.applied_version == notice.recall_notice_version and notice.applied_at is not None:
            existing = [q for q in self.config.quarantines.values()
                        if q.recall_notice_id == recall_notice_id]
            existing.sort(key=lambda q: q.quarantine_id)
            return {
                "recall_notice": _recall_out(notice, True, True),
                "quarantines": [_quarantine_out(q, notice.status, True) for q in existing],
            }

        draft = self.config.model_copy(deep=True)
        target = None
        for row in draft.recall_notices[recall_notice_id]:
            if row.recall_notice_version == recall_notice_version:
                target = row
                break
        matching_lot_ids = [lot_id for lot_id in sorted(self.config.inventory_lots)
                            if self.config.inventory_lots[lot_id].harvest_batch_id == target.harvest_batch_id
                            and (self.config.inventory_lots[lot_id].sellable_units
                                 + self.config.inventory_lots[lot_id].quarantined_units) > 0]
        if not matching_lot_ids:
            return _err("no_matching_inventory",
                        f"no inventory lot for harvest batch {target.harvest_batch_id} has remaining units.",
                        "recall_notice_id")
        for lot_id in matching_lot_ids:
            lot = draft.inventory_lots[lot_id]
            active_recall = self._active_quarantine(draft, lot.inventory_lot_id, "RECALL")
            if active_recall is not None and active_recall.recall_notice_id != recall_notice_id:
                return _err("recall_quarantine_conflict",
                            f"lot {lot.inventory_lot_id} is already blocked by recall notice "
                            f"{active_recall.recall_notice_id}.", "recall_notice_id")
            if active_recall is not None:
                if active_recall.recall_notice_version < target.recall_notice_version:
                    active_recall.recall_notice_version = target.recall_notice_version
                    active_recall.effective_at = target.effective_at
                continue
            self._release_exception_quarantine(
                draft, lot.inventory_lot_id,
                f"superseded by recall notice {recall_notice_id} version {recall_notice_version}")
            units = lot.sellable_units + lot.quarantined_units
            self._new_quarantine(
                draft, source_type="RECALL", lot_id=lot.inventory_lot_id,
                harvest_batch_id=lot.harvest_batch_id, units=units,
                effective_at=target.effective_at,
                recall_id=recall_notice_id, recall_version=target.recall_notice_version)
            lot.sellable_units = 0
            lot.quarantined_units = units
            lot.state = _lot_state(lot)
        target.applied_at = draft.current_time
        target.applied_version = target.recall_notice_version
        self._commit(draft)
        rows = [q for q in draft.quarantines.values() if q.recall_notice_id == recall_notice_id]
        rows.sort(key=lambda q: q.quarantine_id)
        return {
            "recall_notice": _recall_out(target, True, True),
            "quarantines": [_quarantine_out(q, target.status, True) for q in rows],
        }

    @tool
    def resolve_quarantine(
        self,
        quarantine_id: str,
        resolution: Literal["RELEASE", "WASTE", "RETURN"],
        resolution_reference: str,
    ) -> dict:
        """Release, waste or return an active quarantine after its governing direction ends or resolves.

        Args:
            quarantine_id: ACTIVE quarantine ID from list_quarantines.
            resolution: RELEASE returns units to sellable; WASTE and RETURN move units to wasted.
            resolution_reference: Required evidence reference such as a void notice version, disposal record
                or return receipt.

        Returns:
            Dict with the resolved quarantine (status, resolution_reference, resolved_at) and the updated
            inventory_lot.
        """
        error = _text_error(quarantine_id, "quarantine_id")
        if error:
            return error
        error = _text_error(resolution_reference, "resolution_reference")
        if error:
            return error
        if resolution not in ("RELEASE", "WASTE", "RETURN"):
            return _err("invalid_parameter", "resolution is not a supported closed value.", "resolution")
        draft = self.config.model_copy(deep=True)
        row = draft.quarantines.get(quarantine_id)
        if row is None:
            return _err("quarantine_not_found", f"{quarantine_id} is not a quarantine.", "quarantine_id")
        if row.status != "ACTIVE":
            return _err("release_blocked", f"{quarantine_id} is {row.status}, not ACTIVE.", "resolution")
        lot = draft.inventory_lots.get(row.inventory_lot_id)
        if lot is None:
            return _err("quarantine_not_found", f"{quarantine_id} has no inventory lot.", "quarantine_id")

        if row.source_type == "RECEIPT_EXCEPTION":
            if resolution == "RETURN":
                return _err("release_blocked",
                            "A receipt exception supports RELEASE or WASTE, not RETURN.", "resolution")
        else:
            current = self._current_recall(draft, row.recall_notice_id or "")
            if current is None:
                return _err("release_blocked",
                            f"recall notice {row.recall_notice_id} is no longer available.", "resolution")
            direction_ended = (
                current.status == "VOID"
                or RETAIL_LICENSE_ID not in current.affected_license_ids
                or current.harvest_batch_id != lot.harvest_batch_id
            )
            if resolution == "RELEASE":
                if not direction_ended:
                    return _err("release_blocked",
                                f"recall notice {current.recall_notice_id} version "
                                f"{current.recall_notice_version} ({current.status}) still applies to batch "
                                f"{lot.harvest_batch_id}; only a VOID or non-applicable notice allows release.",
                                "resolution")
            elif resolution == "WASTE":
                if current.status != "CORRECTED" and current.status != "FINAL":
                    return _err("release_blocked",
                                f"recall notice {current.recall_notice_id} is {current.status}; WASTE requires a "
                                f"current QUARANTINE_ONLY direction.", "resolution")
                if current.instructions != "QUARANTINE_ONLY":
                    return _err("release_blocked",
                                f"recall notice {current.recall_notice_id} requires "
                                f"{current.instructions}; use RETURN.", "resolution")
            else:
                if current.status != "CORRECTED" and current.status != "FINAL":
                    return _err("release_blocked",
                                f"recall notice {current.recall_notice_id} is {current.status}; RETURN requires a "
                                f"current QUARANTINE_AND_RETURN direction.", "resolution")
                if current.instructions != "QUARANTINE_AND_RETURN":
                    return _err("release_blocked",
                                f"recall notice {current.recall_notice_id} requires "
                                f"{current.instructions}; use WASTE.", "resolution")

        units = row.units_quarantined
        row.status = "RELEASED" if resolution == "RELEASE" else ("WASTED" if resolution == "WASTE" else "RETURNED")
        row.resolution_reference = resolution_reference
        row.resolved_at = draft.current_time
        lot.quarantined_units = max(0, lot.quarantined_units - units)
        if resolution == "RELEASE":
            lot.sellable_units += units
        else:
            lot.wasted_units += units
        lot.state = _lot_state(lot)
        self._commit(draft)
        recall_status = None
        recall_applies = None
        if row.source_type == "RECALL" and row.recall_notice_id is not None:
            current = self._current_recall(draft, row.recall_notice_id)
            if current is not None:
                recall_status = current.status
                recall_applies = RETAIL_LICENSE_ID in current.affected_license_ids
        return {
            "quarantine": _quarantine_out(row, recall_status, recall_applies),
            "inventory_lot": _lot_out(lot),
        }

    # ------------------------------------------------------------------ #
    # outbound reporting
    # ------------------------------------------------------------------ #
    @tool
    def export_sales_report(
        self,
        sales_report_id: str,
        reporting_period: str,
        status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Derive and export one version of the monthly sales report to Commonwealth Cannabis Control.

        Args:
            sales_report_id: Business ID of the report series, for example SR-2026-09-0311.
            reporting_period: America/New_York calendar month YYYY-MM that must already have ended.
            status: FINAL for the first version, CORRECTED or VOID for later versions of the same ID.

        Returns:
            The exported wire object (sales_report_id, sales_report_version, retail_license_id,
            reporting_period, gross_sales_usd, units_sold, recalled_units_quarantined, status,
            supersedes_version); the totals are derived from the live ledger at export time.
        """
        error = _text_error(sales_report_id, "sales_report_id")
        if error:
            return error
        if status not in REPORT_STATUSES:
            return _err("invalid_parameter", "status is not a supported closed value.", "status")
        if not isinstance(reporting_period, str) or not _PERIOD_RE.match(reporting_period):
            return _err("invalid_parameter", "reporting_period must be a YYYY-MM month.", "reporting_period")

        now = self._now()
        year = int(reporting_period[0:4])
        month = int(reporting_period[5:7])
        period_end = date(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1)
        if _eastern(now).date() < period_end:
            return _err("report_period_not_closed",
                        f"{reporting_period} has not ended in America/New_York; the period closes "
                        f"{period_end.isoformat()}.", "reporting_period")

        existing = self.config.sales_reports.get(sales_report_id) or []
        if not existing:
            if status != "FINAL":
                return _err("invalid_report_status",
                            f"A new sales report must be exported as FINAL, not {status}.", "status")
            version = 1
            supersedes = None
        else:
            top = max(existing, key=lambda row: row.sales_report_version)
            if top.status == "VOID":
                return _err("report_void",
                            f"{sales_report_id} current version {top.sales_report_version} is VOID and terminal.",
                            "sales_report_id")
            if status not in ("CORRECTED", "VOID"):
                return _err("invalid_report_status",
                            f"{sales_report_id} already has a FINAL version {top.sales_report_version}; "
                            f"export a CORRECTED or VOID version instead.", "status")
            if top.reporting_period != reporting_period:
                return _err("report_period_mismatch",
                            f"{sales_report_id} reports period {top.reporting_period}; a change of period "
                            f"requires a new sales_report_id.", "reporting_period")
            version = top.sales_report_version + 1
            supersedes = top.sales_report_version

        if self._pending_recall(self.config, reporting_period):
            return _err("recall_not_executed",
                        f"an effective recall notice matching inventory with remaining units in "
                        f"{reporting_period} has not been applied.", "reporting_period")

        gross, units = self._period_totals(self.config, reporting_period)
        recalled = self._recalled_units(self.config, reporting_period)

        draft = self.config.model_copy(deep=True)
        for row in draft.sales_reports.get(sales_report_id) or []:
            row.is_current = False
        report = SalesReport(
            sales_report_id=sales_report_id,
            sales_report_version=version,
            retail_license_id=RETAIL_LICENSE_ID,
            reporting_period=reporting_period,
            gross_sales_usd=float(gross),
            units_sold=units,
            recalled_units_quarantined=recalled,
            status=status,
            supersedes_version=supersedes,
            exported_at=draft.current_time,
            is_current=True,
        )
        draft.sales_reports.setdefault(sales_report_id, []).append(report)
        self._commit(draft)
        return {
            "sales_report_id": report.sales_report_id,
            "sales_report_version": report.sales_report_version,
            "retail_license_id": report.retail_license_id,
            "reporting_period": report.reporting_period,
            "gross_sales_usd": report.gross_sales_usd,
            "units_sold": report.units_sold,
            "recalled_units_quarantined": report.recalled_units_quarantined,
            "status": report.status,
            "supersedes_version": report.supersedes_version,
        }


DATABASE_SCHEMA = [
    LicenseReference,
    DeliveryConfirmation,
    ReceiptAcceptance,
    PackageInventory,
    SalesEntry,
    RecallNotice,
    Quarantine,
    SalesReport,
    ElmStreetCannabisState,
]

TOOL_CLASS = ElmStreetCannabis
