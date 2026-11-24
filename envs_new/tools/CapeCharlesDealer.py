"""CapeCharlesDealer: shellfish dealer compliance console (Cape Charles, Virginia).

State module plus agent tools for the 2026 Eastern Shore oyster aquaculture season.
The dealer (license VA-DLR-0217) imports farm harvest-lot deliveries, records tag
verification and dock custody, and exports versioned dealer shipment manifests to
BlueHeron Distribution; it also receives distributor market dispositions.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, Iterable, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

DELIVERY_STATUSES: Tuple[str, ...] = ("SHIPPED", "RECEIVED", "REJECTED", "VOID")
RECEIVABLE_STATUSES: Tuple[str, ...] = ("SHIPPED", "RECEIVED")
MANIFEST_STATUSES: Tuple[str, ...] = ("SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED")
DISPOSITION_DECISIONS: Tuple[str, ...] = ("ACCEPTED", "HOLD", "REJECTED", "RELEASED")
DISPOSITION_STATUSES: Tuple[str, ...] = ("ISSUED", "VOID")
VOID_REASON_CODES: Tuple[str, ...] = ("RECORDED_IN_ERROR", "WRONG_DELIVERY_VERSION", "DELIVERY_VOIDED")
DRAFT_STATUSES: Tuple[str, ...] = ("DRAFT", "EXPORTED", "DISCARDED")
COLD_CHECK_LIMIT_F = Decimal("45.0")  # simulator choice for the dealer's dock cold check
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

_REJECTION_ORDER: Tuple[str, ...] = (
    "TAG_MISSING",
    "TAG_INCOMPLETE",
    "TAG_MISMATCH",
    "TAG_SERIES_MISMATCH",
    "SUPPLIER_NOT_APPROVED",
    "CONTAINER_DAMAGED",
    "TEMPERATURE_ABOVE_45F",
)


# --------------------------------------------------------------------------- #
# Refusals and small helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """Internal carrier for a controlled, non-mutating refusal envelope."""

    def __init__(self, payload: dict):
        super().__init__(payload["error"]["message"])
        self.payload = payload


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _row_key(business_id: str, version: int) -> str:
    return "{}#v{}".format(business_id, version)


def _as_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(_err("INVALID_ARGUMENT",
                            "{} must be a string, got {}".format(field, type(value).__name__), field))
    return value


def _as_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(_err("INVALID_ARGUMENT",
                            "{} must be an integer, got {!r}".format(field, value), field))
    if minimum is not None and value < minimum:
        raise _Refusal(_err("INVALID_ARGUMENT",
                            "{} must be at least {}, got {}".format(field, minimum, value), field))
    return value


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(_err("INVALID_ARGUMENT",
                            "{} must be a boolean, got {!r}".format(field, value), field))
    return value


def _as_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(_err("INVALID_ARGUMENT",
                            "{} must be a number, got {!r}".format(field, value), field))
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal(_err("INVALID_ARGUMENT", "{} must be a finite number".format(field), field))
    return number


def _as_wire_bushels(value, field: str) -> float:
    """Accept a producer-stated quantity and keep its value unchanged."""
    number = _as_number(value, field)
    if number <= 0:
        raise _Refusal(_err("INVALID_QUANTITY",
                            "{} must be greater than zero, got {!r}".format(field, value), field))
    return number


def _as_bushels(value, field: str) -> float:
    """Dealer-authored decimal bushels: positive, one decimal place."""
    number = _as_wire_bushels(value, field)
    text = Decimal(str(number))
    quantized = text.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if quantized != text:
        raise _Refusal(_err("INVALID_QUANTITY",
                            "{} must be decimal bushels with at most one decimal place, got {!r}".format(field, value),
                            field))
    return float(quantized)


def _as_enum(value, allowed: Tuple[str, ...], field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(_err("INVALID_ARGUMENT",
                            "{} must be one of {}".format(field, ", ".join(allowed)), field))
    if value not in allowed:
        raise _Refusal(_err("INVALID_STATUS",
                            "{} must be one of {}, got {!r}".format(field, ", ".join(allowed), value), field))
    return value


def _as_date(value, field: str) -> date:
    if not isinstance(value, str) or not re.match(DATE_PATTERN, value):
        raise _Refusal(_err("INVALID_DATE",
                            "{} must be a calendar date in YYYY-MM-DD format, got {!r}".format(field, value), field))
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(_err("INVALID_DATE",
                            "{} must be a real calendar date, got {!r}".format(field, value), field))


def _as_timestamp(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(_err("INVALID_TIMESTAMP",
                            "{} must be an ISO 8601 timestamp, got {!r}".format(field, value), field))
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(_err("INVALID_TIMESTAMP",
                            "{} must be an ISO 8601 timestamp, got {!r}".format(field, value), field))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_timestamp(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    if moment.microsecond:
        return moment.isoformat().replace("+00:00", "Z")
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = date(year, month, 1)
    return 1 + (6 - first.weekday()) % 7 + 7 * (n - 1)


def _is_edt(moment_utc: datetime) -> bool:
    year = moment_utc.year
    start = datetime(year, 3, _nth_sunday(year, 3, 2), 7, 0, tzinfo=timezone.utc)
    end = datetime(year, 11, _nth_sunday(year, 11, 1), 6, 0, tzinfo=timezone.utc)
    return start <= moment_utc < end


def _eastern_offset_hours(probe_utc: datetime) -> int:
    return -4 if _is_edt(probe_utc) else -5


def _local_date(moment_utc: datetime) -> date:
    return (moment_utc + timedelta(hours=_eastern_offset_hours(moment_utc))).date()


def _start_of_local_date(day: date) -> datetime:
    probe = datetime(day.year, day.month, day.day, 12, 0, tzinfo=timezone.utc)
    offset = _eastern_offset_hours(probe)
    return datetime(day.year, day.month, day.day, tzinfo=timezone.utc) - timedelta(hours=offset)


def _alloc_id(existing: Iterable[str], prefix: str) -> str:
    used = set()
    for value in existing:
        if isinstance(value, str) and value.startswith(prefix):
            suffix = value[len(prefix):]
            if suffix.isdigit():
                used.add(int(suffix))
    number = 1
    while number in used:
        number += 1
    return "{}{:04d}".format(prefix, number)


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class DealerLicense(BaseModel):
    """The dealer's static licensing identity used on every outbound manifest."""

    dealer_license_id: str = Field(default="VA-DLR-0217",
                                   description="Virginia shellfish dealer license identifier.")
    dealer_name: str = Field(default="Cape Charles Dealer", description="Dealer business name.")
    locality: str = Field(default="Cape Charles, VA", description="Dealer locality.")
    certification_class: str = Field(default="SHELLSTOCK_SHIPPER",
                                     description="Local opening shellfish certification class.")


class DealerCertificate(BaseModel):
    """The dealer's VDH Certificate of Inspection reference used to gate manifest export."""

    coi_number: str = Field(default="VDH-COI-2025-0217", description="Certificate of Inspection number.")
    valid_from: str = Field(default="2025-10-01", pattern=DATE_PATTERN,
                            description="First calendar date the certificate is effective in America/New_York.")
    valid_through: str = Field(default="2026-09-30", pattern=DATE_PATTERN,
                               description="Last calendar date the certificate is effective in America/New_York.")
    icssl_listed: bool = Field(default=True, description="Whether the dealer is ICSSL-listed.")
    haccp_plan_on_file: bool = Field(default=True, description="Whether the required HACCP plan is on file.")


class ApprovedSupplier(BaseModel):
    """The farm source the dealer may receive tagged shellstock from."""

    farm_lease_id: str = Field(default="VA-ES-0142", description="Approved farm lease identifier.")
    farm_name: str = Field(default="Machipongo Oyster Farm", description="Approved farm name.")
    locality: str = Field(default="Machipongo, VA", description="Approved farm locality.")
    vmrc_permit_id: str = Field(default="VMRC-OY-0142", description="VMRC oyster-aquaculture permit reference.")
    tag_series_prefix: str = Field(default="VA-ES-0142-2026-",
                                   description="Issued harvester tag-series prefix for that farm.")


class ReceivedHarvestLotDelivery(BaseModel):
    """The dealer's verbatim copy of one farm-produced harvest-lot delivery wire version."""

    delivery_id: str = Field(description="Farm business identifier for the delivery.")
    harvest_lot_id: str = Field(description="Farm harvest-lot identifier.")
    version: int = Field(ge=1, description="Positive version; highest version of the delivery_id is current.")
    predecessor_version: Optional[int] = Field(default=None,
                                              description="Immediately preceding version; null only for version 1.")
    authorization_id: str = Field(description="Harvest-decision identifier asserted by the producer.")
    authorization_version: int = Field(ge=1, description="Exact asserted authorization version.")
    farm_lease_id: str = Field(description="Farm lease identifier.")
    quantity_bushels: float = Field(description="Producer-stated delivered quantity in decimal bushels.")
    harvest_date: str = Field(pattern=DATE_PATTERN,
                              description="Calendar harvest date YYYY-MM-DD in America/New_York.")
    tag_number: str = Field(description="Harvester tag number preserved verbatim.")
    status: Literal["SHIPPED", "RECEIVED", "REJECTED", "VOID"] = Field(
        description="Producer-owned delivery status.")
    imported_at: str = Field(description="Local ISO 8601 UTC import timestamp.")
    is_current: bool = Field(default=True, description="True only for the highest version of the delivery_id.")


class TagVerification(BaseModel):
    """The dealer's append-only tag and dock cold-check evidence for one delivery version."""

    verification_id: str = Field(description="Local verification identifier for the delivery version trail.")
    verification_version: int = Field(ge=1,
                                      description="Positive version per delivery_id and delivery_version.")
    predecessor_verification_version: Optional[int] = Field(
        default=None, description="Immediately preceding verification version; null only for version 1.")
    delivery_id: str = Field(description="Delivery being verified.")
    delivery_version: int = Field(ge=1, description="Exact delivery version being verified.")
    tag_number: str = Field(description="Tag number copied verbatim from the delivery.")
    tag_present: bool = Field(description="Whether a tag was present on the container.")
    tag_fields_complete: bool = Field(description="Whether the tag carried every required identification field.")
    tag_matches_delivery: bool = Field(description="Whether the tag data matched the delivery.")
    tag_series_matches: bool = Field(description="Whether the tag number used the approved supplier tag series.")
    supplier_approved: bool = Field(description="Whether the delivery farm lease is an approved supplier.")
    container_condition_ok: bool = Field(description="Whether the container condition was acceptable.")
    cold_check_temp_f: float = Field(description="Dock cold-check temperature in degrees Fahrenheit.")
    result: Literal["PASS", "EXCEPTION"] = Field(description="PASS only when every check passes and the cold check holds.")
    recorded_at: str = Field(description="ISO 8601 UTC verification timestamp.")
    is_current: bool = Field(default=True, description="True only for the highest verification version.")


class HarvestLotReceipt(BaseModel):
    """The dealer's local dock-custody event for one delivery version."""

    receipt_id: str = Field(description="Local receipt identifier.")
    version: int = Field(default=1, ge=1, description="Positive local receipt version; highest is current.")
    predecessor_version: Optional[int] = Field(default=None,
                                              description="Immediately preceding receipt version; null only for 1.")
    status: Literal["ACTIVE", "VOID"] = Field(description="Local receipt status.")
    delivery_id: str = Field(description="Delivery received.")
    delivery_version: int = Field(ge=1, description="Exact delivery version received.")
    verification_id: str = Field(description="Tag verification used for this receipt.")
    verification_version: int = Field(ge=1, description="Exact verification version used.")
    received_at: str = Field(description="ISO 8601 UTC dock receipt timestamp.")
    quantity_received_bushels: float = Field(description="Decimal bushels actually received or presented at dock.")
    dock_outcome: Literal["ACCEPTED", "REJECTED"] = Field(description="ACCEPTED or rejected-at-dock outcome.")
    rejection_reason_code: Optional[Literal["TAG_MISSING", "TAG_INCOMPLETE", "TAG_MISMATCH", "TAG_SERIES_MISMATCH",
                                            "SUPPLIER_NOT_APPROVED", "CONTAINER_DAMAGED",
                                            "TEMPERATURE_ABOVE_45F"]] = Field(
        default=None, description="Local dock-rejection reason; null when accepted.")
    void_reason_code: Optional[Literal["RECORDED_IN_ERROR", "WRONG_DELIVERY_VERSION", "DELIVERY_VOIDED"]] = Field(
        default=None, description="Local void reason; null unless the version is VOID.")
    is_current: bool = Field(default=True, description="True only for the highest receipt version.")


class ManifestDraft(BaseModel):
    """Unsent staging for a new, corrected or status-changed dealer shipment manifest."""

    draft_id: str = Field(description="Local draft identifier.")
    draft_status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(
        default="DRAFT", description="Local draft status.")
    manifest_status: Literal["SHIPPED", "ON_HOLD", "RETURNED"] = Field(
        description="Intended wire status of the manifest version.")
    target_manifest_id: Optional[str] = Field(default=None,
                                              description="Existing manifest_id to version; null for a new manifest.")
    receipt_id: str = Field(description="Receipt supplying lot, tag and quantity evidence.")
    receipt_version: int = Field(ge=1, description="Exact receipt version used.")
    quantity_bushels: float = Field(description="Decimal bushels to manifest, one decimal place.")
    ship_date: str = Field(pattern=DATE_PATTERN,
                           description="Calendar ship date YYYY-MM-DD in America/New_York.")
    carrier: str = Field(description="Carrier string preserved verbatim.")
    disposition_id: Optional[str] = Field(default=None,
                                          description="Supporting distributor disposition; null for a SHIPPED draft.")
    created_at: str = Field(description="ISO 8601 UTC draft creation timestamp.")


class DealerShipmentManifest(BaseModel):
    """One versioned dealer shipment manifest wire record sent to BlueHeron Distribution."""

    manifest_id: str = Field(description="Dealer business identifier for the manifest.")
    version: int = Field(default=1, ge=1, description="Positive version; highest for the manifest_id is current.")
    predecessor_version: Optional[int] = Field(default=None,
                                              description="Immediately preceding version; null only for version 1.")
    dealer_license_id: str = Field(default="VA-DLR-0217", description="Always VA-DLR-0217 for this operator.")
    harvest_lot_id: str = Field(description="Received harvest-lot identifier.")
    tag_number: str = Field(description="Received harvester tag number preserved verbatim.")
    quantity_bushels: float = Field(description="Decimal bushels with one decimal place.")
    ship_date: str = Field(pattern=DATE_PATTERN,
                           description="Calendar ship date YYYY-MM-DD in America/New_York.")
    carrier: str = Field(description="Carrier string preserved verbatim.")
    status: Literal["SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED"] = Field(description="Wire manifest status.")
    exported_at: str = Field(description="Local ISO 8601 UTC export timestamp.")
    receipt_id: str = Field(description="Local receipt supporting this manifest version.")
    receipt_version: int = Field(ge=1, description="Exact receipt version supporting this manifest version.")
    source_draft_id: str = Field(description="Draft that produced this manifest version; local audit only.")
    is_current: bool = Field(default=True, description="True only for the highest manifest version.")


class ReceivedMarketDisposition(BaseModel):
    """The dealer's verbatim copy of one distributor market-quality disposition version."""

    disposition_id: str = Field(description="Distributor business identifier; preserved verbatim.")
    manifest_id: str = Field(description="Manifest identifier the disposition binds.")
    manifest_version: int = Field(ge=1, description="Exact manifest version the disposition binds.")
    harvest_lot_id: str = Field(description="Harvest-lot identifier that must match the cited manifest version.")
    version: int = Field(ge=1, description="Positive disposition version; highest is current.")
    predecessor_version: Optional[int] = Field(default=None,
                                              description="Immediately preceding version; null only for version 1.")
    decision: Literal["ACCEPTED", "HOLD", "REJECTED", "RELEASED"] = Field(
        description="Distributor market-quality decision.")
    reason_code: Optional[str] = Field(default=None,
                                       description="Free-form distributor reason; required for HOLD and REJECTED.")
    effective_date: str = Field(pattern=DATE_PATTERN,
                                description="Calendar effective date YYYY-MM-DD in America/New_York.")
    status: Literal["ISSUED", "VOID"] = Field(description="Distributor disposition status.")
    imported_at: str = Field(description="Local ISO 8601 UTC import timestamp.")
    is_current: bool = Field(default=True, description="True only for the highest disposition version.")


def _default_certificates() -> Dict[str, DealerCertificate]:
    current = DealerCertificate()
    renewal = DealerCertificate(
        coi_number="VDH-COI-2026-0217",
        valid_from="2026-10-01",
        valid_through="2027-09-30",
    )
    return {certificate.coi_number: certificate for certificate in (current, renewal)}


def _default_suppliers() -> Dict[str, ApprovedSupplier]:
    supplier = ApprovedSupplier()
    return {supplier.farm_lease_id: supplier}


class CapeCharlesDealerState(BaseModel):
    """Complete dealer state: reference data, inbound wire copies and local evidence."""

    current_time: str = Field(default="2026-04-15T13:00:00+00:00",
                              description="Current instant in ISO 8601 UTC; tools stamp new records with it.")
    dealer: DealerLicense = Field(default_factory=DealerLicense, description="The dealer's licensing identity.")
    certificates: Dict[str, DealerCertificate] = Field(default_factory=_default_certificates,
                                                       description="Certificates of Inspection keyed by coi_number.")
    approved_suppliers: Dict[str, ApprovedSupplier] = Field(default_factory=_default_suppliers,
                                                            description="Approved farm sources keyed by farm_lease_id.")
    deliveries: Dict[str, ReceivedHarvestLotDelivery] = Field(
        default_factory=dict, description="Imported delivery wire versions keyed by delivery_id and version.")
    tag_verifications: Dict[str, TagVerification] = Field(
        default_factory=dict, description="Tag verification versions keyed by verification trail and version.")
    harvest_lot_receipts: Dict[str, HarvestLotReceipt] = Field(
        default_factory=dict, description="Local dock receipt versions keyed by receipt_id and version.")
    manifest_drafts: Dict[str, ManifestDraft] = Field(default_factory=dict,
                                                      description="Manifest drafts keyed by draft_id.")
    shipment_manifests: Dict[str, DealerShipmentManifest] = Field(
        default_factory=dict, description="Exported manifest versions keyed by manifest_id and version.")
    market_dispositions: Dict[str, ReceivedMarketDisposition] = Field(
        default_factory=dict, description="Received distributor disposition versions keyed by disposition_id and version.")


DATABASE_SCHEMA = [
    DealerLicense,
    DealerCertificate,
    ApprovedSupplier,
    ReceivedHarvestLotDelivery,
    TagVerification,
    HarvestLotReceipt,
    ManifestDraft,
    DealerShipmentManifest,
    ReceivedMarketDisposition,
    CapeCharlesDealerState,
]


# --------------------------------------------------------------------------- #
# State queries
# --------------------------------------------------------------------------- #


def _delivery_versions(state: CapeCharlesDealerState, delivery_id: str) -> List[ReceivedHarvestLotDelivery]:
    rows = [d for d in state.deliveries.values() if d.delivery_id == delivery_id]
    return sorted(rows, key=lambda d: d.version)


def _get_delivery(state: CapeCharlesDealerState, delivery_id: str,
                  version: int) -> Optional[ReceivedHarvestLotDelivery]:
    for row in state.deliveries.values():
        if row.delivery_id == delivery_id and row.version == version:
            return row
    return None


def _current_delivery(state: CapeCharlesDealerState, delivery_id: str) -> Optional[ReceivedHarvestLotDelivery]:
    rows = _delivery_versions(state, delivery_id)
    return rows[-1] if rows else None


def _verification_versions(state: CapeCharlesDealerState, delivery_id: str,
                           delivery_version: int) -> List[TagVerification]:
    rows = [v for v in state.tag_verifications.values()
            if v.delivery_id == delivery_id and v.delivery_version == delivery_version]
    return sorted(rows, key=lambda v: v.verification_version)


def _current_verification(state: CapeCharlesDealerState, delivery_id: str,
                          delivery_version: int) -> Optional[TagVerification]:
    rows = _verification_versions(state, delivery_id, delivery_version)
    return rows[-1] if rows else None


def _get_verification(state: CapeCharlesDealerState, verification_id: str,
                      version: int) -> Optional[TagVerification]:
    for row in state.tag_verifications.values():
        if row.verification_id == verification_id and row.verification_version == version:
            return row
    return None


def _receipt_versions(state: CapeCharlesDealerState, receipt_id: str) -> List[HarvestLotReceipt]:
    rows = [r for r in state.harvest_lot_receipts.values() if r.receipt_id == receipt_id]
    return sorted(rows, key=lambda r: r.version)


def _current_receipt(state: CapeCharlesDealerState, receipt_id: str) -> Optional[HarvestLotReceipt]:
    rows = _receipt_versions(state, receipt_id)
    return rows[-1] if rows else None


def _manifest_versions(state: CapeCharlesDealerState, manifest_id: str) -> List[DealerShipmentManifest]:
    rows = [m for m in state.shipment_manifests.values() if m.manifest_id == manifest_id]
    return sorted(rows, key=lambda m: m.version)


def _current_manifest(state: CapeCharlesDealerState, manifest_id: str) -> Optional[DealerShipmentManifest]:
    rows = _manifest_versions(state, manifest_id)
    return rows[-1] if rows else None


def _get_manifest(state: CapeCharlesDealerState, manifest_id: str,
                  version: int) -> Optional[DealerShipmentManifest]:
    for row in state.shipment_manifests.values():
        if row.manifest_id == manifest_id and row.version == version:
            return row
    return None


def _get_disposition(state: CapeCharlesDealerState, disposition_id: str,
                     version: int) -> Optional[ReceivedMarketDisposition]:
    for row in state.market_dispositions.values():
        if row.disposition_id == disposition_id and row.version == version:
            return row
    return None


def _disposition_versions(state: CapeCharlesDealerState, disposition_id: str) -> List[ReceivedMarketDisposition]:
    rows = [d for d in state.market_dispositions.values() if d.disposition_id == disposition_id]
    return sorted(rows, key=lambda d: d.version)


def _current_disposition(state: CapeCharlesDealerState, disposition_id: str) -> Optional[ReceivedMarketDisposition]:
    rows = _disposition_versions(state, disposition_id)
    return rows[-1] if rows else None


def _eligibility(state: CapeCharlesDealerState, receipt: HarvestLotReceipt) -> Optional[str]:
    """Return None when the receipt can support a manifest, else the blocking reason."""
    if not receipt.is_current:
        return "receipt version {} is not current".format(receipt.version)
    if receipt.status != "ACTIVE":
        return "receipt version {} is {}".format(receipt.version, receipt.status)
    if receipt.dock_outcome != "ACCEPTED":
        return "receipt was rejected at dock ({})".format(receipt.rejection_reason_code)
    delivery = _get_delivery(state, receipt.delivery_id, receipt.delivery_version)
    if delivery is None:
        return "delivery {} version {} is not held".format(receipt.delivery_id, receipt.delivery_version)
    current = _current_delivery(state, receipt.delivery_id)
    if current is None or current.version != receipt.delivery_version:
        superseded = current.version if current is not None else "none"
        return "delivery {} version {} is superseded (current version {})".format(
            receipt.delivery_id, receipt.delivery_version, superseded)
    if delivery.status not in RECEIVABLE_STATUSES:
        return "delivery {} version {} is {}".format(receipt.delivery_id, receipt.delivery_version, delivery.status)
    verification = _get_verification(state, receipt.verification_id, receipt.verification_version)
    if verification is None:
        return "verification {} version {} is not held".format(receipt.verification_id, receipt.verification_version)
    current_verification = _current_verification(state, receipt.delivery_id, receipt.delivery_version)
    if current_verification is None or current_verification.verification_version != verification.verification_version:
        return "tag verification for delivery {} version {} has been superseded".format(
            receipt.delivery_id, receipt.delivery_version)
    if verification.result != "PASS":
        return "tag verification result is EXCEPTION"
    return None


def _receipt_eligible(state: CapeCharlesDealerState, receipt: HarvestLotReceipt) -> bool:
    return _eligibility(state, receipt) is None


def _lot_and_tag(state: CapeCharlesDealerState, receipt: HarvestLotReceipt) -> Tuple[str, str]:
    delivery = _get_delivery(state, receipt.delivery_id, receipt.delivery_version)
    if delivery is None:
        return "", ""
    return delivery.harvest_lot_id, delivery.tag_number


def _eligible_received(state: CapeCharlesDealerState, lot: str, tag: str) -> Decimal:
    total = Decimal("0.0")
    for receipt in state.harvest_lot_receipts.values():
        if not _receipt_eligible(state, receipt):
            continue
        receipt_lot, receipt_tag = _lot_and_tag(state, receipt)
        if receipt_lot != lot or receipt_tag != tag:
            continue
        total += _dec(receipt.quantity_received_bushels)
    return total


def _consumed(state: CapeCharlesDealerState, lot: str, tag: str,
              exclude_manifest_id: Optional[str] = None) -> Decimal:
    total = Decimal("0.0")
    for manifest in state.shipment_manifests.values():
        if not manifest.is_current:
            continue
        if manifest.harvest_lot_id != lot or manifest.tag_number != tag:
            continue
        if exclude_manifest_id is not None and manifest.manifest_id == exclude_manifest_id:
            continue
        total += _dec(manifest.quantity_bushels)
    return total


def _certificate_effective(state: CapeCharlesDealerState, on_date: date) -> bool:
    for certificate in state.certificates.values():
        if not certificate.icssl_listed or not certificate.haccp_plan_on_file:
            continue
        try:
            valid_from = date.fromisoformat(certificate.valid_from)
            valid_through = date.fromisoformat(certificate.valid_through)
        except ValueError:
            continue
        if valid_from <= on_date <= valid_through:
            return True
    return False


def _failure_reason(verification: TagVerification) -> Optional[str]:
    if not verification.tag_present:
        return "TAG_MISSING"
    if not verification.tag_fields_complete:
        return "TAG_INCOMPLETE"
    if not verification.tag_matches_delivery:
        return "TAG_MISMATCH"
    if not verification.tag_series_matches:
        return "TAG_SERIES_MISMATCH"
    if not verification.supplier_approved:
        return "SUPPLIER_NOT_APPROVED"
    if not verification.container_condition_ok:
        return "CONTAINER_DAMAGED"
    if _dec(verification.cold_check_temp_f) > COLD_CHECK_LIMIT_F:
        return "TEMPERATURE_ABOVE_45F"
    return None


# --------------------------------------------------------------------------- #
# Payload serializers
# --------------------------------------------------------------------------- #


def _delivery_payload(row: ReceivedHarvestLotDelivery) -> dict:
    return {
        "delivery_id": row.delivery_id,
        "harvest_lot_id": row.harvest_lot_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "authorization_id": row.authorization_id,
        "authorization_version": row.authorization_version,
        "farm_lease_id": row.farm_lease_id,
        "quantity_bushels": row.quantity_bushels,
        "harvest_date": row.harvest_date,
        "tag_number": row.tag_number,
        "status": row.status,
        "imported_at": row.imported_at,
        "is_current": row.is_current,
    }


def _verification_payload(row: TagVerification) -> dict:
    return {
        "verification_id": row.verification_id,
        "verification_version": row.verification_version,
        "predecessor_verification_version": row.predecessor_verification_version,
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "tag_number": row.tag_number,
        "tag_present": row.tag_present,
        "tag_fields_complete": row.tag_fields_complete,
        "tag_matches_delivery": row.tag_matches_delivery,
        "tag_series_matches": row.tag_series_matches,
        "supplier_approved": row.supplier_approved,
        "container_condition_ok": row.container_condition_ok,
        "cold_check_temp_f": row.cold_check_temp_f,
        "result": row.result,
        "recorded_at": row.recorded_at,
        "is_current": row.is_current,
    }


def _receipt_payload(row: HarvestLotReceipt) -> dict:
    return {
        "receipt_id": row.receipt_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "status": row.status,
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "verification_id": row.verification_id,
        "verification_version": row.verification_version,
        "received_at": row.received_at,
        "quantity_received_bushels": row.quantity_received_bushels,
        "dock_outcome": row.dock_outcome,
        "rejection_reason_code": row.rejection_reason_code,
        "void_reason_code": row.void_reason_code,
        "is_current": row.is_current,
    }


def _draft_payload(row: ManifestDraft) -> dict:
    return {
        "draft_id": row.draft_id,
        "draft_status": row.draft_status,
        "manifest_status": row.manifest_status,
        "target_manifest_id": row.target_manifest_id,
        "receipt_id": row.receipt_id,
        "receipt_version": row.receipt_version,
        "quantity_bushels": row.quantity_bushels,
        "ship_date": row.ship_date,
        "carrier": row.carrier,
        "disposition_id": row.disposition_id,
        "created_at": row.created_at,
    }


def _manifest_payload(row: DealerShipmentManifest) -> dict:
    return {
        "manifest_id": row.manifest_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "dealer_license_id": row.dealer_license_id,
        "harvest_lot_id": row.harvest_lot_id,
        "tag_number": row.tag_number,
        "quantity_bushels": row.quantity_bushels,
        "ship_date": row.ship_date,
        "carrier": row.carrier,
        "status": row.status,
        "exported_at": row.exported_at,
        "receipt_id": row.receipt_id,
        "receipt_version": row.receipt_version,
        "source_draft_id": row.source_draft_id,
        "is_current": row.is_current,
    }


def _manifest_wire(row: DealerShipmentManifest) -> dict:
    return {
        "manifest_id": row.manifest_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "dealer_license_id": row.dealer_license_id,
        "harvest_lot_id": row.harvest_lot_id,
        "tag_number": row.tag_number,
        "quantity_bushels": row.quantity_bushels,
        "ship_date": row.ship_date,
        "carrier": row.carrier,
        "status": row.status,
    }


def _disposition_payload(row: ReceivedMarketDisposition) -> dict:
    return {
        "disposition_id": row.disposition_id,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "harvest_lot_id": row.harvest_lot_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "decision": row.decision,
        "reason_code": row.reason_code,
        "effective_date": row.effective_date,
        "status": row.status,
        "imported_at": row.imported_at,
        "is_current": row.is_current,
    }


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class CapeCharlesDealer:
    """Shellfish dealer compliance console at Cape Charles, Virginia."""

    def __init__(self, config: dict):
        self.config = CapeCharlesDealerState(**config)

    # -- internal helpers ---------------------------------------------------

    def _candidate(self) -> CapeCharlesDealerState:
        return self.config.model_copy(deep=True)

    def _commit(self, candidate: CapeCharlesDealerState) -> CapeCharlesDealerState:
        try:
            validated = CapeCharlesDealerState(**candidate.model_dump())
        except ValidationError as exc:
            raise _Refusal(_err("INVALID_STATE",
                                "The change would leave the dealer record set invalid "
                                "({} validation error(s))".format(exc.error_count())))
        self.config = validated
        return validated

    def _now(self) -> datetime:
        return _as_timestamp(self.config.current_time, "current_time")

    # -- inbound harvest-lot delivery ---------------------------------------

    @tool
    def import_harvest_lot_delivery(
        self,
        delivery_id: str,
        harvest_lot_id: str,
        version: int,
        predecessor_version: Optional[int],
        authorization_id: str,
        authorization_version: int,
        farm_lease_id: str,
        quantity_bushels: float,
        harvest_date: str,
        tag_number: str,
        status: Literal["SHIPPED", "RECEIVED", "REJECTED", "VOID"],
    ) -> dict:
        """Import one farm-authored harvest-lot delivery version verbatim from the fixed delivery wire.

        Stores every wire value unchanged and makes the highest version of a delivery_id current.
        A later version must be the current highest version plus 1 and name it as predecessor; version 1
        must have a null predecessor. The cited authorization is recorded as asserted by the producer and
        is not checked against any decision, because no harvest decision is handed to the dealer.

        Args:
            delivery_id: Farm business identifier for the delivery, preserved verbatim.
            harvest_lot_id: Farm harvest-lot identifier, preserved verbatim.
            version: Positive version number; the highest version for the delivery_id becomes current.
            predecessor_version: Null only for version 1; otherwise the immediately preceding version.
            authorization_id: Harvest-decision identifier asserted by the producer.
            authorization_version: Exact asserted authorization version, a positive integer.
            farm_lease_id: Farm lease identifier, VA-ES-0142 for the approved supplier.
            quantity_bushels: Producer-stated delivered quantity in decimal bushels, greater than zero.
            harvest_date: Calendar harvest date YYYY-MM-DD evaluated in America/New_York.
            tag_number: Harvester tag number, preserved verbatim.
            status: SHIPPED, RECEIVED, REJECTED or VOID.

        Returns:
            The stored delivery version with every wire field plus is_current and imported_at, or an error
            envelope with code DUPLICATE_IMPORT, VERSION_CONFLICT, INVALID_VERSION or INVALID_PREDECESSOR.
        """
        try:
            did = _as_str(delivery_id, "delivery_id")
            lot = _as_str(harvest_lot_id, "harvest_lot_id")
            ver = _as_int(version, "version", 1)
            pred = None if predecessor_version is None else _as_int(predecessor_version, "predecessor_version", 1)
            auth_id = _as_str(authorization_id, "authorization_id")
            auth_ver = _as_int(authorization_version, "authorization_version", 1)
            lease = _as_str(farm_lease_id, "farm_lease_id")
            quantity = _as_wire_bushels(quantity_bushels, "quantity_bushels")
            hdate = _as_date(harvest_date, "harvest_date").isoformat()
            tag = _as_str(tag_number, "tag_number")
            wire_status = _as_enum(status, DELIVERY_STATUSES, "status")

            candidate = self._candidate()
            existing = _delivery_versions(candidate, did)
            same = _get_delivery(candidate, did, ver)
            if same is not None:
                identical = (
                    same.harvest_lot_id == lot
                    and same.predecessor_version == pred
                    and same.authorization_id == auth_id
                    and same.authorization_version == auth_ver
                    and same.farm_lease_id == lease
                    and _dec(same.quantity_bushels) == _dec(quantity)
                    and same.harvest_date == hdate
                    and same.tag_number == tag
                    and same.status == wire_status
                )
                if identical:
                    raise _Refusal(_err("DUPLICATE_IMPORT",
                                        "Harvest-lot delivery {} version {} is already imported with identical values"
                                        .format(did, ver), "version"))
                raise _Refusal(_err("VERSION_CONFLICT",
                                    "Harvest-lot delivery {} version {} is already imported with different values; "
                                    "send a new version instead".format(did, ver), "version"))
            if ver == 1:
                if existing:
                    raise _Refusal(_err("INVALID_VERSION",
                                        "Harvest-lot delivery {} already has versions up to {}; the next version "
                                        "must be {}".format(did, existing[-1].version, existing[-1].version + 1),
                                        "version"))
                if pred is not None:
                    raise _Refusal(_err("INVALID_PREDECESSOR",
                                        "predecessor_version must be null for version 1 of harvest-lot delivery {}, "
                                        "got {}".format(did, pred), "predecessor_version"))
            else:
                if not existing:
                    raise _Refusal(_err("INVALID_VERSION",
                                        "Harvest-lot delivery {} has no earlier version; the first version must be 1"
                                        .format(did), "version"))
                latest = existing[-1]
                if pred != latest.version:
                    raise _Refusal(_err("INVALID_PREDECESSOR",
                                        "predecessor_version must be {} (the current version of harvest-lot delivery "
                                        "{}), got {}".format(latest.version, did, pred), "predecessor_version"))
                if ver != latest.version + 1:
                    raise _Refusal(_err("INVALID_VERSION",
                                        "version must be {} for harvest-lot delivery {}, got {}".format(
                                            latest.version + 1, did, ver), "version"))
            for row in existing:
                row.is_current = False
            record = ReceivedHarvestLotDelivery(
                delivery_id=did,
                harvest_lot_id=lot,
                version=ver,
                predecessor_version=pred,
                authorization_id=auth_id,
                authorization_version=auth_ver,
                farm_lease_id=lease,
                quantity_bushels=quantity,
                harvest_date=hdate,
                tag_number=tag,
                status=wire_status,
                imported_at=candidate.current_time,
                is_current=True,
            )
            candidate.deliveries[_row_key(did, ver)] = record
            new_state = self._commit(candidate)
            return _delivery_payload(_get_delivery(new_state, did, ver))
        except _Refusal as refusal:
            return refusal.payload

    # -- tag verification ---------------------------------------------------

    @tool
    def verify_delivery_tag(
        self,
        delivery_id: str,
        delivery_version: int,
        tag_present: bool,
        tag_fields_complete: bool,
        tag_matches_delivery: bool,
        container_condition_ok: bool,
        cold_check_temp_f: float,
    ) -> dict:
        """Record the dealer's append-only tag and dock cold-check evidence for one held delivery version.

        Appends a new verification version for the delivery version; the highest verification version is
        current and supersedes earlier ones for new receipts without rewriting an existing receipt.
        tag_series_matches is derived solely from the tag number against the approved tag-series prefix and
        supplier_approved solely from the delivery farm lease against the approved supplier set, so a
        non-approved supplier carrying a valid tag series records SUPPLIER_NOT_APPROVED. The result is PASS
        only when every recorded check is true and the dock cold check is 45.0 F or less (a labeled simulator
        threshold; the shared wire carries no temperature field).

        Args:
            delivery_id: Delivery identifier from an already imported delivery.
            delivery_version: Exact imported delivery version whose status is SHIPPED or RECEIVED.
            tag_present: Whether a tag was present on the container.
            tag_fields_complete: Whether the tag showed harvest date, area, type and quantity, and harvester
                or authority identification.
            tag_matches_delivery: Whether the tag data matched the delivery lot, lease, quantity,
                harvest_date and tag_number.
            container_condition_ok: Whether the container condition was acceptable for receipt.
            cold_check_temp_f: Dock cold-check temperature in degrees Fahrenheit; 45.0 or less passes.

        Returns:
            The new verification version with all check fields, derived flags, result, recorded_at and
            is_current, or an error envelope such as NOT_FOUND or DELIVERY_NOT_RECEIVABLE.
        """
        try:
            did = _as_str(delivery_id, "delivery_id")
            dver = _as_int(delivery_version, "delivery_version", 1)
            present = _as_bool(tag_present, "tag_present")
            complete = _as_bool(tag_fields_complete, "tag_fields_complete")
            matches = _as_bool(tag_matches_delivery, "tag_matches_delivery")
            condition_ok = _as_bool(container_condition_ok, "container_condition_ok")
            temperature = _as_number(cold_check_temp_f, "cold_check_temp_f")

            candidate = self._candidate()
            delivery = _get_delivery(candidate, did, dver)
            if delivery is None:
                raise _Refusal(_err("NOT_FOUND",
                                    "Harvest-lot delivery {} version {} has not been imported".format(did, dver),
                                    "delivery_id"))
            if delivery.status not in RECEIVABLE_STATUSES:
                raise _Refusal(_err("DELIVERY_NOT_RECEIVABLE",
                                    "Harvest-lot delivery {} version {} is {}; only SHIPPED or RECEIVED versions "
                                    "can be verified".format(did, dver, delivery.status), "delivery_id"))
            supplier = candidate.approved_suppliers.get(delivery.farm_lease_id)
            supplier_approved = supplier is not None
            tag_series_matches = any(
                delivery.tag_number.startswith(approved.tag_series_prefix)
                for approved in candidate.approved_suppliers.values())
            prior = _verification_versions(candidate, did, dver)
            if prior:
                verification_id = prior[0].verification_id
                verification_version = prior[-1].verification_version + 1
                predecessor = prior[-1].verification_version
                for row in prior:
                    row.is_current = False
            else:
                verification_id = _alloc_id((v.verification_id for v in candidate.tag_verifications.values()),
                                            "VER-2026-")
                verification_version = 1
                predecessor = None
            passed = (present and complete and matches and condition_ok
                      and supplier_approved and tag_series_matches
                      and _dec(temperature) <= COLD_CHECK_LIMIT_F)
            record = TagVerification(
                verification_id=verification_id,
                verification_version=verification_version,
                predecessor_verification_version=predecessor,
                delivery_id=did,
                delivery_version=dver,
                tag_number=delivery.tag_number,
                tag_present=present,
                tag_fields_complete=complete,
                tag_matches_delivery=matches,
                tag_series_matches=tag_series_matches,
                supplier_approved=supplier_approved,
                container_condition_ok=condition_ok,
                cold_check_temp_f=temperature,
                result="PASS" if passed else "EXCEPTION",
                recorded_at=candidate.current_time,
                is_current=True,
            )
            candidate.tag_verifications[_row_key(verification_id, verification_version)] = record
            new_state = self._commit(candidate)
            return _verification_payload(_get_verification(new_state, verification_id, verification_version))
        except _Refusal as refusal:
            return refusal.payload

    # -- dock receipt -------------------------------------------------------

    @tool
    def record_harvest_lot_receipt(
        self,
        delivery_id: str,
        delivery_version: int,
        received_at: str,
        quantity_received_bushels: float,
    ) -> dict:
        """Record the dealer's dock custody event for the current delivery version.

        Requires the delivery version to be current with status SHIPPED or RECEIVED and a current tag
        verification for that exact version. A PASS verification yields an ACTIVE ACCEPTED receipt, which
        starts dealer custody and makes the received bushels available for outbound manifests; an EXCEPTION
        verification yields an ACTIVE rejected-at-dock receipt with the failing reason code, which creates no
        custody claim and no manifestable bushels. A second current ACTIVE receipt for the same delivery
        version is refused.

        Args:
            delivery_id: Delivery identifier whose current version is at the dock.
            delivery_version: Exact current delivery version being received.
            received_at: ISO 8601 dock receipt timestamp; at or after the start of the harvest_date in
                America/New_York and not later than current_time (naive values are read as UTC).
            quantity_received_bushels: Decimal bushels actually received or presented, one decimal place,
                greater than zero and no greater than the delivery quantity.

        Returns:
            The ACTIVE receipt version with dock_outcome, rejection_reason_code, verification reference and
            is_current, or an error envelope such as VERIFICATION_REQUIRED, DELIVERY_NOT_CURRENT or
            RECEIPT_EXISTS.
        """
        try:
            did = _as_str(delivery_id, "delivery_id")
            dver = _as_int(delivery_version, "delivery_version", 1)
            received_dt = _as_timestamp(received_at, "received_at")
            quantity = _as_bushels(quantity_received_bushels, "quantity_received_bushels")

            candidate = self._candidate()
            delivery = _get_delivery(candidate, did, dver)
            if delivery is None:
                raise _Refusal(_err("NOT_FOUND",
                                    "Harvest-lot delivery {} version {} has not been imported".format(did, dver),
                                    "delivery_id"))
            current = _current_delivery(candidate, did)
            if current is None or current.version != dver:
                raise _Refusal(_err("DELIVERY_NOT_CURRENT",
                                    "Harvest-lot delivery {} version {} is not current; the current version is {}"
                                    .format(did, dver, current.version if current is not None else "none"),
                                    "delivery_version"))
            if delivery.status not in RECEIVABLE_STATUSES:
                raise _Refusal(_err("DELIVERY_NOT_RECEIVABLE",
                                    "Harvest-lot delivery {} version {} is {} and cannot be received"
                                    .format(did, dver, delivery.status), "delivery_id"))
            verification = _current_verification(candidate, did, dver)
            if verification is None:
                raise _Refusal(_err("VERIFICATION_REQUIRED",
                                    "No tag verification exists for harvest-lot delivery {} version {}; record "
                                    "verify_delivery_tag first".format(did, dver), "delivery_id"))
            for row in candidate.harvest_lot_receipts.values():
                if (row.delivery_id == did and row.delivery_version == dver
                        and row.is_current and row.status == "ACTIVE"):
                    raise _Refusal(_err("RECEIPT_EXISTS",
                                        "Receipt {} version {} is already the current ACTIVE receipt for delivery "
                                        "{} version {}".format(row.receipt_id, row.version, did, dver),
                                        "delivery_id"))
            if _dec(quantity) > _dec(delivery.quantity_bushels):
                raise _Refusal(_err("INVALID_QUANTITY",
                                    "quantity_received_bushels {} exceeds the delivered quantity {} of delivery {} "
                                    "version {}".format(quantity, delivery.quantity_bushels, did, dver),
                                    "quantity_received_bushels"))
            harvest_day = _as_date(delivery.harvest_date, "harvest_date")
            if received_dt < _start_of_local_date(harvest_day):
                raise _Refusal(_err("INVALID_TIMESTAMP",
                                    "received_at must not be earlier than the start of harvest_date {} in "
                                    "America/New_York".format(delivery.harvest_date), "received_at"))
            if received_dt > self._now():
                raise _Refusal(_err("INVALID_TIMESTAMP",
                                    "received_at must not be later than current_time {}".format(
                                        self.config.current_time), "received_at"))
            reason = _failure_reason(verification)
            accepted = verification.result == "PASS"
            receipt_id = _alloc_id((r.receipt_id for r in candidate.harvest_lot_receipts.values()), "RCPT-2026-")
            record = HarvestLotReceipt(
                receipt_id=receipt_id,
                version=1,
                predecessor_version=None,
                status="ACTIVE",
                delivery_id=did,
                delivery_version=dver,
                verification_id=verification.verification_id,
                verification_version=verification.verification_version,
                received_at=_fmt_timestamp(received_dt),
                quantity_received_bushels=quantity,
                dock_outcome="ACCEPTED" if accepted else "REJECTED",
                rejection_reason_code=None if accepted else (reason or "CONTAINER_DAMAGED"),
                void_reason_code=None,
                is_current=True,
            )
            candidate.harvest_lot_receipts[_row_key(receipt_id, 1)] = record
            new_state = self._commit(candidate)
            return _receipt_payload(_current_receipt(new_state, receipt_id))
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def correct_harvest_lot_receipt(
        self,
        receipt_id: str,
        received_at: str,
        quantity_received_bushels: float,
    ) -> dict:
        """Correct a current ACTIVE dock receipt by appending a new receipt version; history is preserved.

        Re-derives the dock outcome and rejection reason from the current tag verification of the receipt's
        exact delivery version and refuses when no current verification exists. The corrected quantity may
        not exceed the delivery quantity, received_at must fall between the start of the harvest date and
        current_time, and must not be later than the earliest current manifest ship_date for the same lot and
        tag. A correction that would drop eligible received bushels below the bushels already manifested for
        that lot and tag is refused; use a manifest hold or return instead.

        Args:
            receipt_id: Local receipt identifier whose current version is ACTIVE.
            received_at: Corrected ISO 8601 UTC dock receipt timestamp.
            quantity_received_bushels: Corrected decimal bushels received, one decimal place, greater than zero.

        Returns:
            The new ACTIVE receipt version with predecessor_version, re-derived dock_outcome and is_current,
            or an error envelope such as RECEIPT_VOID, VERIFICATION_REQUIRED or INSUFFICIENT_BUSHELS.
        """
        try:
            rid = _as_str(receipt_id, "receipt_id")
            received_dt = _as_timestamp(received_at, "received_at")
            quantity = _as_bushels(quantity_received_bushels, "quantity_received_bushels")

            candidate = self._candidate()
            current = _current_receipt(candidate, rid)
            if current is None:
                raise _Refusal(_err("NOT_FOUND", "Receipt {} does not exist".format(rid), "receipt_id"))
            if current.status != "ACTIVE":
                raise _Refusal(_err("RECEIPT_VOID",
                                    "Receipt {} version {} is VOID; record a new receipt for the delivery instead"
                                    .format(rid, current.version), "receipt_id"))
            delivery = _get_delivery(candidate, current.delivery_id, current.delivery_version)
            if delivery is None:
                raise _Refusal(_err("NOT_FOUND",
                                    "Delivery {} version {} behind receipt {} is not held".format(
                                        current.delivery_id, current.delivery_version, rid), "receipt_id"))
            verification = _current_verification(candidate, current.delivery_id, current.delivery_version)
            if verification is None:
                raise _Refusal(_err("VERIFICATION_REQUIRED",
                                    "No current tag verification exists for delivery {} version {}"
                                    .format(current.delivery_id, current.delivery_version), "receipt_id"))
            if _dec(quantity) > _dec(delivery.quantity_bushels):
                raise _Refusal(_err("INVALID_QUANTITY",
                                    "quantity_received_bushels {} exceeds the delivered quantity {} of delivery {} "
                                    "version {}".format(quantity, delivery.quantity_bushels,
                                                        current.delivery_id, current.delivery_version),
                                    "quantity_received_bushels"))
            harvest_day = _as_date(delivery.harvest_date, "harvest_date")
            if received_dt < _start_of_local_date(harvest_day):
                raise _Refusal(_err("INVALID_TIMESTAMP",
                                    "received_at must not be earlier than the start of harvest_date {} in "
                                    "America/New_York".format(delivery.harvest_date), "received_at"))
            if received_dt > self._now():
                raise _Refusal(_err("INVALID_TIMESTAMP",
                                    "received_at must not be later than current_time {}".format(
                                        self.config.current_time), "received_at"))
            lot, tag = delivery.harvest_lot_id, delivery.tag_number
            ship_days = [_as_date(m.ship_date, "ship_date") for m in candidate.shipment_manifests.values()
                         if m.is_current and m.harvest_lot_id == lot and m.tag_number == tag]
            received_day = _local_date(received_dt)
            if ship_days and received_day > min(ship_days):
                raise _Refusal(_err("INVALID_TIMESTAMP",
                                    "received_at local date {} must not be later than the earliest current manifest "
                                    "ship_date {} for harvest lot {} and tag {}".format(
                                        received_day.isoformat(), min(ship_days).isoformat(), lot, tag),
                                    "received_at"))
            reason = _failure_reason(verification)
            accepted = verification.result == "PASS"
            version = current.version + 1
            for row in _receipt_versions(candidate, rid):
                row.is_current = False
            record = HarvestLotReceipt(
                receipt_id=rid,
                version=version,
                predecessor_version=current.version,
                status="ACTIVE",
                delivery_id=current.delivery_id,
                delivery_version=current.delivery_version,
                verification_id=verification.verification_id,
                verification_version=verification.verification_version,
                received_at=_fmt_timestamp(received_dt),
                quantity_received_bushels=quantity,
                dock_outcome="ACCEPTED" if accepted else "REJECTED",
                rejection_reason_code=None if accepted else (reason or "CONTAINER_DAMAGED"),
                void_reason_code=None,
                is_current=True,
            )
            candidate.harvest_lot_receipts[_row_key(rid, version)] = record
            eligible = _eligible_received(candidate, lot, tag)
            consumed = _consumed(candidate, lot, tag)
            if consumed > eligible:
                raise _Refusal(_err("INSUFFICIENT_BUSHELS",
                                    "Correcting receipt {} would leave {} bushels of current manifests for harvest lot "
                                    "{} and tag {} against {} eligible received bushels; use a manifest hold or "
                                    "return instead".format(rid, consumed, lot, tag, eligible),
                                    "quantity_received_bushels"))
            new_state = self._commit(candidate)
            return _receipt_payload(_current_receipt(new_state, rid))
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_harvest_lot_receipt(
        self,
        receipt_id: str,
        void_reason_code: Literal["RECORDED_IN_ERROR", "WRONG_DELIVERY_VERSION", "DELIVERY_VOIDED"],
    ) -> dict:
        """Retire a current ACTIVE dock receipt with a new VOID version without deleting prior evidence.

        The delivery wire and every manifest remain unchanged and readable. Voiding is refused when it would
        leave the bushels of current manifests for that harvest lot and tag above the bushels still eligible
        from current accepted receipts; correct the receipt or use the manifest hold/return path instead.

        Args:
            receipt_id: Local receipt identifier whose current version is ACTIVE.
            void_reason_code: RECORDED_IN_ERROR, WRONG_DELIVERY_VERSION or DELIVERY_VOIDED.

        Returns:
            The new VOID receipt version with predecessor_version, void_reason_code and is_current, or an
            error envelope such as NOT_FOUND, RECEIPT_VOID or INSUFFICIENT_BUSHELS.
        """
        try:
            rid = _as_str(receipt_id, "receipt_id")
            reason = _as_enum(void_reason_code, VOID_REASON_CODES, "void_reason_code")

            candidate = self._candidate()
            current = _current_receipt(candidate, rid)
            if current is None:
                raise _Refusal(_err("NOT_FOUND", "Receipt {} does not exist".format(rid), "receipt_id"))
            if current.status != "ACTIVE":
                raise _Refusal(_err("RECEIPT_VOID",
                                    "Receipt {} version {} is already VOID".format(rid, current.version),
                                    "receipt_id"))
            delivery = _get_delivery(candidate, current.delivery_id, current.delivery_version)
            lot, tag = (delivery.harvest_lot_id, delivery.tag_number) if delivery is not None else ("", "")
            version = current.version + 1
            for row in _receipt_versions(candidate, rid):
                row.is_current = False
            record = HarvestLotReceipt(
                receipt_id=rid,
                version=version,
                predecessor_version=current.version,
                status="VOID",
                delivery_id=current.delivery_id,
                delivery_version=current.delivery_version,
                verification_id=current.verification_id,
                verification_version=current.verification_version,
                received_at=current.received_at,
                quantity_received_bushels=current.quantity_received_bushels,
                dock_outcome=current.dock_outcome,
                rejection_reason_code=current.rejection_reason_code,
                void_reason_code=reason,
                is_current=True,
            )
            candidate.harvest_lot_receipts[_row_key(rid, version)] = record
            eligible = _eligible_received(candidate, lot, tag)
            consumed = _consumed(candidate, lot, tag)
            if consumed > eligible:
                raise _Refusal(_err("INSUFFICIENT_BUSHELS",
                                    "Voiding receipt {} would leave {} bushels of current manifests for harvest lot {} "
                                    "and tag {} against {} eligible received bushels; correct the receipt or use a "
                                    "manifest hold or return".format(rid, consumed, lot, tag, eligible),
                                    "receipt_id"))
            new_state = self._commit(candidate)
            return _receipt_payload(_current_receipt(new_state, rid))
        except _Refusal as refusal:
            return refusal.payload

    # -- drafts -------------------------------------------------------------

    @tool
    def create_manifest_draft(
        self,
        quantity_bushels: float,
        ship_date: str,
        carrier: str,
        receipt_id: Optional[str] = None,
        corrects_manifest_id: Optional[str] = None,
    ) -> dict:
        """Stage an unsent SHIPPED manifest draft for a new manifest or a corrected version of a current one.

        The supporting receipt must be current ACTIVE ACCEPTED, its delivery version current with status
        SHIPPED or RECEIVED, and its cited tag verification current with result PASS. For a correction the
        prior manifest must be current with status SHIPPED and its receipt is reused. The quantity may not
        exceed the bushels still available for that harvest lot and tag after excluding the version being
        corrected, and ship_date may not precede the delivery harvest_date or the receipt date. Nothing is
        sent until the draft is exported.

        Args:
            quantity_bushels: Decimal bushels to manifest, one decimal place, greater than zero.
            ship_date: Calendar ship date YYYY-MM-DD evaluated in America/New_York.
            carrier: Carrier string preserved verbatim; must be non-empty.
            receipt_id: Receipt supplying lot and tag evidence; required for a new manifest and, for a
                correction, must match the prior manifest's receipt when supplied.
            corrects_manifest_id: Current SHIPPED manifest_id to version; omit for a new manifest.

        Returns:
            The DRAFT staging record with draft_id, target_manifest_id, receipt version, quantity, ship date
            and carrier, or an error envelope such as INELIGIBLE_RECEIPT, INSUFFICIENT_BUSHELS or
            MANIFEST_TERMINAL.
        """
        try:
            quantity = _as_bushels(quantity_bushels, "quantity_bushels")
            ship_day = _as_date(ship_date, "ship_date")
            carrier_text = _as_str(carrier, "carrier")
            if not carrier_text.strip():
                raise _Refusal(_err("INVALID_ARGUMENT", "carrier must be a non-empty string", "carrier"))

            candidate = self._candidate()
            prior: Optional[DealerShipmentManifest] = None
            if corrects_manifest_id is not None:
                target = _as_str(corrects_manifest_id, "corrects_manifest_id")
                prior = _current_manifest(candidate, target)
                if prior is None:
                    raise _Refusal(_err("NOT_FOUND",
                                        "Manifest {} has not been exported".format(target), "corrects_manifest_id"))
                if prior.status == "RETURNED":
                    raise _Refusal(_err("MANIFEST_TERMINAL",
                                        "Manifest {} is RETURNED and cannot be versioned again".format(target),
                                        "corrects_manifest_id"))
                if prior.status != "SHIPPED":
                    raise _Refusal(_err("INVALID_TRANSITION",
                                        "Manifest {} is {}; only a current SHIPPED manifest can be corrected with a "
                                        "new SHIPPED version".format(target, prior.status), "corrects_manifest_id"))
                if receipt_id is not None and _as_str(receipt_id, "receipt_id") != prior.receipt_id:
                    raise _Refusal(_err("INVALID_ARGUMENT",
                                        "receipt_id must be {}, the receipt supporting manifest {}".format(
                                            prior.receipt_id, target), "receipt_id"))
                rid = prior.receipt_id
            else:
                if receipt_id is None:
                    raise _Refusal(_err("INVALID_ARGUMENT",
                                        "receipt_id is required when creating a new manifest", "receipt_id"))
                rid = _as_str(receipt_id, "receipt_id")

            receipt = _current_receipt(candidate, rid)
            if receipt is None:
                raise _Refusal(_err("NOT_FOUND", "Receipt {} does not exist".format(rid), "receipt_id"))
            problem = _eligibility(candidate, receipt)
            if problem is not None:
                raise _Refusal(_err("INELIGIBLE_RECEIPT",
                                    "Receipt {} version {} cannot support a manifest: {}"
                                    .format(rid, receipt.version, problem), "receipt_id"))
            delivery = _get_delivery(candidate, receipt.delivery_id, receipt.delivery_version)
            lot, tag = delivery.harvest_lot_id, delivery.tag_number
            harvest_day = _as_date(delivery.harvest_date, "harvest_date")
            if ship_day < harvest_day:
                raise _Refusal(_err("INVALID_DATE",
                                    "ship_date {} must not be earlier than the harvest_date {} of delivery {}"
                                    .format(ship_day.isoformat(), delivery.harvest_date, delivery.delivery_id),
                                    "ship_date"))
            receipt_day = _local_date(_as_timestamp(receipt.received_at, "received_at"))
            if ship_day < receipt_day:
                raise _Refusal(_err("INVALID_DATE",
                                    "ship_date {} must not be earlier than the receipt date {}"
                                    .format(ship_day.isoformat(), receipt_day.isoformat()), "ship_date"))
            consumed = _consumed(candidate, lot, tag,
                                 exclude_manifest_id=prior.manifest_id if prior is not None else None)
            available = _eligible_received(candidate, lot, tag) - consumed
            if _dec(quantity) > available:
                raise _Refusal(_err("INSUFFICIENT_BUSHELS",
                                    "quantity_bushels {} exceeds the {} bushels available for harvest lot {} and tag "
                                    "{}".format(quantity, available, lot, tag), "quantity_bushels"))
            draft_id = _alloc_id((d.draft_id for d in candidate.manifest_drafts.values()), "DRF-2026-")
            draft = ManifestDraft(
                draft_id=draft_id,
                draft_status="DRAFT",
                manifest_status="SHIPPED",
                target_manifest_id=prior.manifest_id if prior is not None else None,
                receipt_id=receipt.receipt_id,
                receipt_version=receipt.version,
                quantity_bushels=quantity,
                ship_date=ship_day.isoformat(),
                carrier=carrier_text,
                disposition_id=None,
                created_at=candidate.current_time,
            )
            candidate.manifest_drafts[draft_id] = draft
            new_state = self._commit(candidate)
            return _draft_payload(new_state.manifest_drafts[draft_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def create_manifest_status_draft(
        self,
        manifest_id: str,
        status: Literal["SHIPPED", "ON_HOLD", "RETURNED"],
        disposition_id: str,
    ) -> dict:
        """Stage an unsent manifest version that applies a current distributor disposition to a manifest.

        ON_HOLD is allowed from a current SHIPPED manifest with a current ISSUED disposition decided HOLD or
        REJECTED; RETURNED from a current SHIPPED or ON_HOLD manifest with HOLD or REJECTED; SHIPPED only as a
        release from ON_HOLD with a current ISSUED disposition decided RELEASED. The disposition must bind the
        same manifest_id and harvest_lot_id and the current manifest version; a disposition on a superseded
        manifest version is stored but cannot drive a new manifest version.
        The draft copies receipt, quantity, ship date and carrier from the current manifest and changes nothing
        until exported. A RETURNED manifest is terminal.

        Args:
            manifest_id: Current manifest identifier to version.
            status: ON_HOLD, RETURNED, or SHIPPED as a release from ON_HOLD.
            disposition_id: Received disposition identifier supporting the status change.

        Returns:
            The DRAFT staging record with target_manifest_id, manifest_status, copied quantity and ship date,
            and the supporting disposition_id, or an error envelope such as DISPOSITION_NOT_CURRENT,
            INVALID_TRANSITION or MANIFEST_TERMINAL.
        """
        try:
            mid = _as_str(manifest_id, "manifest_id")
            target_status = _as_enum(status, ("SHIPPED", "ON_HOLD", "RETURNED"), "status")
            did = _as_str(disposition_id, "disposition_id")

            candidate = self._candidate()
            manifest = _current_manifest(candidate, mid)
            if manifest is None:
                raise _Refusal(_err("NOT_FOUND", "Manifest {} has not been exported".format(mid), "manifest_id"))
            if manifest.status == "RETURNED":
                raise _Refusal(_err("MANIFEST_TERMINAL",
                                    "Manifest {} is RETURNED and cannot be versioned again".format(mid),
                                    "manifest_id"))
            disposition = _current_disposition(candidate, did)
            if disposition is None:
                raise _Refusal(_err("NOT_FOUND",
                                    "Disposition {} has not been imported".format(did), "disposition_id"))
            if disposition.status != "ISSUED":
                raise _Refusal(_err("DISPOSITION_NOT_CURRENT",
                                    "Disposition {} version {} is {}; a current ISSUED disposition is required"
                                    .format(did, disposition.version, disposition.status), "disposition_id"))
            if disposition.manifest_id != manifest.manifest_id:
                raise _Refusal(_err("INVALID_ARGUMENT",
                                    "Disposition {} binds manifest {}, not {}".format(
                                        did, disposition.manifest_id, manifest.manifest_id), "disposition_id"))
            if disposition.harvest_lot_id != manifest.harvest_lot_id:
                raise _Refusal(_err("INVALID_ARGUMENT",
                                    "Disposition {} binds harvest lot {}, not {}".format(
                                        did, disposition.harvest_lot_id, manifest.harvest_lot_id), "disposition_id"))
            if disposition.manifest_version != manifest.version:
                raise _Refusal(_err("DISPOSITION_NOT_CURRENT",
                                    "Disposition {} version {} binds manifest {} version {}; the current manifest "
                                    "version is {}. Import a disposition that binds the current version"
                                    .format(did, disposition.version, manifest.manifest_id,
                                            disposition.manifest_version, manifest.version), "disposition_id"))
            if target_status == "ON_HOLD":
                if manifest.status != "SHIPPED" or disposition.decision not in ("HOLD", "REJECTED"):
                    raise _Refusal(_err("INVALID_TRANSITION",
                                        "ON_HOLD requires a current SHIPPED manifest (here {}) and a HOLD or REJECTED "
                                        "disposition (here {})".format(manifest.status, disposition.decision),
                                        "status"))
            elif target_status == "RETURNED":
                if manifest.status not in ("SHIPPED", "ON_HOLD") or disposition.decision not in ("HOLD", "REJECTED"):
                    raise _Refusal(_err("INVALID_TRANSITION",
                                        "RETURNED requires a current SHIPPED or ON_HOLD manifest (here {}) and a HOLD "
                                        "or REJECTED disposition (here {})".format(manifest.status,
                                                                                    disposition.decision), "status"))
            else:
                if manifest.status != "ON_HOLD" or disposition.decision != "RELEASED":
                    raise _Refusal(_err("INVALID_TRANSITION",
                                        "A SHIPPED release requires a current ON_HOLD manifest (here {}) and a "
                                        "RELEASED disposition (here {})".format(manifest.status, disposition.decision),
                                        "status"))
            draft_id = _alloc_id((d.draft_id for d in candidate.manifest_drafts.values()), "DRF-2026-")
            draft = ManifestDraft(
                draft_id=draft_id,
                draft_status="DRAFT",
                manifest_status=target_status,
                target_manifest_id=manifest.manifest_id,
                receipt_id=manifest.receipt_id,
                receipt_version=manifest.receipt_version,
                quantity_bushels=manifest.quantity_bushels,
                ship_date=manifest.ship_date,
                carrier=manifest.carrier,
                disposition_id=did,
                created_at=candidate.current_time,
            )
            candidate.manifest_drafts[draft_id] = draft
            new_state = self._commit(candidate)
            return _draft_payload(new_state.manifest_drafts[draft_id])
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_manifest_draft(self, draft_id: str) -> dict:
        """Discard an unsent manifest draft so it can never be exported.

        Args:
            draft_id: Local draft identifier whose draft_status is DRAFT.

        Returns:
            The draft record with draft_status DISCARDED, or an error envelope such as NOT_FOUND or
            DRAFT_NOT_DISCARDABLE when the draft was already exported or discarded.
        """
        try:
            did = _as_str(draft_id, "draft_id")
            candidate = self._candidate()
            draft = candidate.manifest_drafts.get(did)
            if draft is None:
                raise _Refusal(_err("NOT_FOUND", "Draft {} does not exist".format(did), "draft_id"))
            if draft.draft_status != "DRAFT":
                raise _Refusal(_err("DRAFT_NOT_DISCARDABLE",
                                    "Draft {} is {} and cannot be discarded".format(did, draft.draft_status),
                                    "draft_id"))
            draft.draft_status = "DISCARDED"
            candidate.manifest_drafts[did] = draft
            new_state = self._commit(candidate)
            return _draft_payload(new_state.manifest_drafts[did])
        except _Refusal as refusal:
            return refusal.payload

    # -- outbound manifest export -------------------------------------------

    @tool
    def export_shipment_manifest(self, draft_id: str) -> dict:
        """Export a DRAFT as a versioned dealer shipment manifest wire record for BlueHeron Distribution.

        All eligibility is revalidated at export time. A draft with no disposition_id is a new or corrected
        SHIPPED manifest and needs a current ACTIVE ACCEPTED receipt whose delivery version is current and
        whose cited verification is a current PASS, quantity within the bushels available for that lot and tag
        after excluding any version being corrected, and a ship_date at or after the harvest date and receipt
        date and at or before today in America/New_York. A draft carrying a disposition_id is a status draft:
        the disposition must be current and ISSUED, bind the current manifest version and the same harvest lot,
        and permit the ON_HOLD, RETURNED or ON_HOLD-to-SHIPPED release transition, and the draft's copied
        quantity, ship date and carrier must still equal that current manifest version (otherwise STALE_DRAFT
        is refused, creating no version). A
        DealerCertificate effective today with ICSSL listing and a HACCP plan on file is required. The new
        version is v1 for a new manifest or the prior current version plus 1 under the same manifest_id.

        Args:
            draft_id: DRAFT manifest draft to export.

        Returns:
            Exactly the shared manifest wire object (manifest_id, version, predecessor_version,
            dealer_license_id, harvest_lot_id, tag_number, quantity_bushels, ship_date, carrier, status), or
            an error envelope; a refusal leaves the draft in DRAFT and creates no manifest version.
        """
        try:
            did = _as_str(draft_id, "draft_id")
            candidate = self._candidate()
            draft = candidate.manifest_drafts.get(did)
            if draft is None:
                raise _Refusal(_err("NOT_FOUND", "Draft {} does not exist".format(did), "draft_id"))
            if draft.draft_status != "DRAFT":
                raise _Refusal(_err("DRAFT_NOT_EXPORTABLE",
                                    "Draft {} is {} and cannot be exported".format(did, draft.draft_status),
                                    "draft_id"))
            today = _local_date(self._now())
            if not _certificate_effective(candidate, today):
                raise _Refusal(_err("CERTIFICATE_NOT_EFFECTIVE",
                                    "No dealer Certificate of Inspection with ICSSL listing and a HACCP plan on file "
                                    "is effective on {}".format(today.isoformat())))

            if draft.disposition_id is None and draft.target_manifest_id is None:
                receipt = _current_receipt(candidate, draft.receipt_id)
                if receipt is None:
                    raise _Refusal(_err("NOT_FOUND",
                                        "Receipt {} does not exist".format(draft.receipt_id), "draft_id"))
                problem = _eligibility(candidate, receipt)
                if problem is not None:
                    raise _Refusal(_err("INELIGIBLE_RECEIPT",
                                        "Receipt {} version {} can no longer support a manifest: {}"
                                        .format(receipt.receipt_id, receipt.version, problem), "draft_id"))
                delivery = _get_delivery(candidate, receipt.delivery_id, receipt.delivery_version)
                lot, tag = delivery.harvest_lot_id, delivery.tag_number
                harvest_day = _as_date(delivery.harvest_date, "harvest_date")
                ship_day = _as_date(draft.ship_date, "ship_date")
                receipt_day = _local_date(_as_timestamp(receipt.received_at, "received_at"))
                if ship_day < harvest_day or ship_day < receipt_day:
                    raise _Refusal(_err("INVALID_DATE",
                                        "ship_date {} must be at or after the harvest_date {} and the receipt date {}"
                                        .format(draft.ship_date, delivery.harvest_date, receipt_day.isoformat()),
                                        "draft_id"))
                if ship_day > today:
                    raise _Refusal(_err("INVALID_DATE",
                                        "ship_date {} is in the future; the ship date may not be later than today {} "
                                        "in America/New_York".format(draft.ship_date, today.isoformat()), "draft_id"))
                available = _eligible_received(candidate, lot, tag) - _consumed(candidate, lot, tag)
                if _dec(draft.quantity_bushels) > available:
                    raise _Refusal(_err("INSUFFICIENT_BUSHELS",
                                        "quantity_bushels {} exceeds the {} bushels still available for harvest lot {} "
                                        "and tag {}".format(draft.quantity_bushels, available, lot, tag), "draft_id"))
                manifest_id = _alloc_id((m.manifest_id for m in candidate.shipment_manifests.values()), "MAN-2026-")
                version = 1
                predecessor = None
                receipt_id = receipt.receipt_id
                receipt_version = receipt.version
            elif draft.disposition_id is None:
                prior = _current_manifest(candidate, draft.target_manifest_id)
                if prior is None:
                    raise _Refusal(_err("NOT_FOUND",
                                        "Manifest {} has not been exported".format(draft.target_manifest_id),
                                        "draft_id"))
                if prior.status != "SHIPPED":
                    raise _Refusal(_err("INVALID_TRANSITION",
                                        "Manifest {} is {}; a corrected SHIPPED version requires a current SHIPPED "
                                        "manifest".format(prior.manifest_id, prior.status), "draft_id"))
                receipt = _current_receipt(candidate, prior.receipt_id)
                if receipt is None:
                    raise _Refusal(_err("NOT_FOUND",
                                        "Receipt {} behind manifest {} does not exist".format(
                                            prior.receipt_id, prior.manifest_id), "draft_id"))
                problem = _eligibility(candidate, receipt)
                if problem is not None:
                    raise _Refusal(_err("INELIGIBLE_RECEIPT",
                                        "Receipt {} version {} can no longer support a manifest: {}"
                                        .format(receipt.receipt_id, receipt.version, problem), "draft_id"))
                delivery = _get_delivery(candidate, receipt.delivery_id, receipt.delivery_version)
                lot, tag = prior.harvest_lot_id, prior.tag_number
                harvest_day = _as_date(delivery.harvest_date, "harvest_date")
                ship_day = _as_date(draft.ship_date, "ship_date")
                receipt_day = _local_date(_as_timestamp(receipt.received_at, "received_at"))
                if ship_day < harvest_day or ship_day < receipt_day:
                    raise _Refusal(_err("INVALID_DATE",
                                        "ship_date {} must be at or after the harvest_date {} and the receipt date {}"
                                        .format(draft.ship_date, delivery.harvest_date, receipt_day.isoformat()),
                                        "draft_id"))
                if ship_day > today:
                    raise _Refusal(_err("INVALID_DATE",
                                        "ship_date {} is in the future; the ship date may not be later than today {} "
                                        "in America/New_York".format(draft.ship_date, today.isoformat()), "draft_id"))
                available = (_eligible_received(candidate, lot, tag)
                             - _consumed(candidate, lot, tag, exclude_manifest_id=prior.manifest_id))
                if _dec(draft.quantity_bushels) > available:
                    raise _Refusal(_err("INSUFFICIENT_BUSHELS",
                                        "quantity_bushels {} exceeds the {} bushels available for harvest lot {} and "
                                        "tag {}".format(draft.quantity_bushels, available, lot, tag), "draft_id"))
                manifest_id = prior.manifest_id
                version = prior.version + 1
                predecessor = prior.version
                receipt_id = prior.receipt_id
                receipt_version = prior.receipt_version
            else:
                prior = _current_manifest(candidate, draft.target_manifest_id)
                if prior is None:
                    raise _Refusal(_err("NOT_FOUND",
                                        "Manifest {} has not been exported".format(draft.target_manifest_id),
                                        "draft_id"))
                if prior.status == "RETURNED":
                    raise _Refusal(_err("MANIFEST_TERMINAL",
                                        "Manifest {} is RETURNED and cannot be versioned again"
                                        .format(prior.manifest_id), "draft_id"))
                disposition = (_current_disposition(candidate, draft.disposition_id)
                               if draft.disposition_id is not None else None)
                if disposition is None:
                    raise _Refusal(_err("NOT_FOUND",
                                        "Disposition {} has not been imported".format(draft.disposition_id),
                                        "draft_id"))
                if disposition.status != "ISSUED":
                    raise _Refusal(_err("DISPOSITION_NOT_CURRENT",
                                        "Disposition {} version {} is {}".format(
                                            disposition.disposition_id, disposition.version, disposition.status),
                                        "draft_id"))
                if (disposition.manifest_id != prior.manifest_id
                        or disposition.harvest_lot_id != prior.harvest_lot_id):
                    raise _Refusal(_err("INVALID_ARGUMENT",
                                        "Disposition {} no longer binds manifest {} and harvest lot {}".format(
                                            disposition.disposition_id, prior.manifest_id, prior.harvest_lot_id),
                                        "draft_id"))
                if disposition.manifest_version != prior.version:
                    raise _Refusal(_err("DISPOSITION_NOT_CURRENT",
                                        "Disposition {} version {} binds manifest {} version {}, but the current "
                                        "manifest version is {}".format(
                                            disposition.disposition_id, disposition.version, prior.manifest_id,
                                            disposition.manifest_version, prior.version), "draft_id"))
                target_status = draft.manifest_status
                if target_status == "ON_HOLD":
                    allowed = prior.status == "SHIPPED" and disposition.decision in ("HOLD", "REJECTED")
                elif target_status == "RETURNED":
                    allowed = prior.status in ("SHIPPED", "ON_HOLD") and disposition.decision in ("HOLD", "REJECTED")
                else:
                    allowed = prior.status == "ON_HOLD" and disposition.decision == "RELEASED"
                if not allowed:
                    raise _Refusal(_err("INVALID_TRANSITION",
                                        "Manifest {} is {} and disposition {} is {}; that transition to {} is not "
                                        "permitted".format(prior.manifest_id, prior.status,
                                                           disposition.disposition_id, disposition.decision,
                                                           target_status), "draft_id"))
                if (_dec(draft.quantity_bushels) != _dec(prior.quantity_bushels)
                        or draft.ship_date != prior.ship_date
                        or draft.carrier != prior.carrier):
                    raise _Refusal(_err("STALE_DRAFT",
                                        "Draft {} copies quantity {}, ship_date {} and carrier {!r}, which no longer "
                                        "match the current manifest {} version {} (quantity {}, ship_date {}, "
                                        "carrier {!r}); create a new status draft from the current version"
                                        .format(draft.draft_id, draft.quantity_bushels, draft.ship_date,
                                                draft.carrier, prior.manifest_id, prior.version,
                                                prior.quantity_bushels, prior.ship_date, prior.carrier),
                                        "draft_id"))
                manifest_id = prior.manifest_id
                version = prior.version + 1
                predecessor = prior.version
                lot, tag = prior.harvest_lot_id, prior.tag_number
                receipt_id = prior.receipt_id
                receipt_version = prior.receipt_version

            for row in _manifest_versions(candidate, manifest_id):
                row.is_current = False
            record = DealerShipmentManifest(
                manifest_id=manifest_id,
                version=version,
                predecessor_version=predecessor,
                dealer_license_id=candidate.dealer.dealer_license_id,
                harvest_lot_id=lot,
                tag_number=tag,
                quantity_bushels=draft.quantity_bushels,
                ship_date=draft.ship_date,
                carrier=draft.carrier,
                status=draft.manifest_status,
                exported_at=candidate.current_time,
                receipt_id=receipt_id,
                receipt_version=receipt_version,
                source_draft_id=draft.draft_id,
                is_current=True,
            )
            candidate.shipment_manifests[_row_key(manifest_id, version)] = record
            draft.draft_status = "EXPORTED"
            candidate.manifest_drafts[draft.draft_id] = draft
            new_state = self._commit(candidate)
            return _manifest_wire(_get_manifest(new_state, manifest_id, version))
        except _Refusal as refusal:
            return refusal.payload

    # -- inbound market disposition -----------------------------------------

    @tool
    def import_market_disposition(
        self,
        disposition_id: str,
        manifest_id: str,
        manifest_version: int,
        harvest_lot_id: str,
        version: int,
        predecessor_version: Optional[int],
        decision: Literal["ACCEPTED", "HOLD", "REJECTED", "RELEASED"],
        reason_code: Optional[str],
        effective_date: str,
        status: Literal["ISSUED", "VOID"],
    ) -> dict:
        """Import one distributor-authored market disposition version verbatim from the fixed wire.

        The cited manifest_id and manifest_version must already be exported and the harvest_lot_id must match
        that exact manifest version. The highest version for a disposition_id becomes current and a later
        version must be the current highest plus 1 naming it as predecessor; a VOID version retires the prior
        decision. This record is market-quality evidence only: it never changes harvest-area classification,
        harvest-decision status, tag validity or custody.

        Args:
            disposition_id: Distributor business identifier for the disposition, preserved verbatim.
            manifest_id: Manifest identifier the disposition binds.
            manifest_version: Exact exported manifest version the disposition binds, never floated to current.
            harvest_lot_id: Harvest-lot identifier that must match the cited manifest version.
            version: Positive disposition version; the highest becomes current.
            predecessor_version: Null only for version 1; otherwise the immediately preceding version.
            decision: ACCEPTED, HOLD, REJECTED or RELEASED.
            reason_code: Free-form distributor reason; required (non-empty) for HOLD and REJECTED, else may be null.
            effective_date: Calendar effective date YYYY-MM-DD in America/New_York; not before the manifest
                ship_date and not after today.
            status: ISSUED or VOID.

        Returns:
            The stored disposition version with every wire field plus is_current and imported_at, or an error
            envelope such as DUPLICATE_IMPORT, VERSION_CONFLICT, NOT_FOUND or INVALID_DATE.
        """
        try:
            disp_id = _as_str(disposition_id, "disposition_id")
            mid = _as_str(manifest_id, "manifest_id")
            mver = _as_int(manifest_version, "manifest_version", 1)
            lot = _as_str(harvest_lot_id, "harvest_lot_id")
            ver = _as_int(version, "version", 1)
            pred = None if predecessor_version is None else _as_int(predecessor_version, "predecessor_version", 1)
            chosen = _as_enum(decision, DISPOSITION_DECISIONS, "decision")
            reason = None if reason_code is None else _as_str(reason_code, "reason_code")
            if reason is not None and not reason.strip():
                reason = None
            if chosen in ("HOLD", "REJECTED") and reason is None:
                raise _Refusal(_err("INVALID_ARGUMENT",
                                    "reason_code must be a non-empty string for a {} disposition".format(chosen),
                                    "reason_code"))
            eff_day = _as_date(effective_date, "effective_date")
            wire_status = _as_enum(status, DISPOSITION_STATUSES, "status")

            candidate = self._candidate()
            manifest = _get_manifest(candidate, mid, mver)
            if manifest is None:
                raise _Refusal(_err("NOT_FOUND",
                                    "Manifest {} version {} has not been exported; export it before importing its "
                                    "disposition".format(mid, mver), "manifest_id"))
            if manifest.harvest_lot_id != lot:
                raise _Refusal(_err("INVALID_ARGUMENT",
                                    "harvest_lot_id must be {}, the harvest lot of manifest {} version {}"
                                    .format(manifest.harvest_lot_id, mid, mver), "harvest_lot_id"))
            ship_day = _as_date(manifest.ship_date, "ship_date")
            if eff_day < ship_day:
                raise _Refusal(_err("INVALID_DATE",
                                    "effective_date {} must not be earlier than the manifest ship_date {}"
                                    .format(eff_day.isoformat(), manifest.ship_date), "effective_date"))
            today = _local_date(self._now())
            if eff_day > today:
                raise _Refusal(_err("INVALID_DATE",
                                    "effective_date {} must not be later than today {} in America/New_York"
                                    .format(eff_day.isoformat(), today.isoformat()), "effective_date"))

            existing = _disposition_versions(candidate, disp_id)
            same = _get_disposition(candidate, disp_id, ver)
            if same is not None:
                identical = (
                    same.manifest_id == mid
                    and same.manifest_version == mver
                    and same.harvest_lot_id == lot
                    and same.predecessor_version == pred
                    and same.decision == chosen
                    and same.reason_code == reason
                    and same.effective_date == eff_day.isoformat()
                    and same.status == wire_status
                )
                if identical:
                    raise _Refusal(_err("DUPLICATE_IMPORT",
                                        "Market disposition {} version {} is already imported with identical values"
                                        .format(disp_id, ver), "version"))
                raise _Refusal(_err("VERSION_CONFLICT",
                                    "Market disposition {} version {} is already imported with different values; send "
                                    "a new version instead".format(disp_id, ver), "version"))
            if ver == 1:
                if existing:
                    raise _Refusal(_err("INVALID_VERSION",
                                        "Market disposition {} already has versions up to {}; the next version must "
                                        "be {}".format(disp_id, existing[-1].version, existing[-1].version + 1),
                                        "version"))
                if pred is not None:
                    raise _Refusal(_err("INVALID_PREDECESSOR",
                                        "predecessor_version must be null for version 1 of market disposition {}, got "
                                        "{}".format(disp_id, pred), "predecessor_version"))
            else:
                if not existing:
                    raise _Refusal(_err("INVALID_VERSION",
                                        "Market disposition {} has no earlier version; the first version must be 1"
                                        .format(disp_id), "version"))
                latest = existing[-1]
                if pred != latest.version:
                    raise _Refusal(_err("INVALID_PREDECESSOR",
                                        "predecessor_version must be {} (the current version of market disposition "
                                        "{}), got {}".format(latest.version, disp_id, pred), "predecessor_version"))
                if ver != latest.version + 1:
                    raise _Refusal(_err("INVALID_VERSION",
                                        "version must be {} for market disposition {}, got {}".format(
                                            latest.version + 1, disp_id, ver), "version"))
            for row in existing:
                row.is_current = False
            record = ReceivedMarketDisposition(
                disposition_id=disp_id,
                manifest_id=mid,
                manifest_version=mver,
                harvest_lot_id=lot,
                version=ver,
                predecessor_version=pred,
                decision=chosen,
                reason_code=reason,
                effective_date=eff_day.isoformat(),
                status=wire_status,
                imported_at=candidate.current_time,
                is_current=True,
            )
            candidate.market_dispositions[_row_key(disp_id, ver)] = record
            new_state = self._commit(candidate)
            return _disposition_payload(new_state.market_dispositions[_row_key(disp_id, ver)])
        except _Refusal as refusal:
            return refusal.payload

    # -- readback -----------------------------------------------------------

    @tool
    def list_harvest_lot_deliveries(
        self,
        delivery_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "RECEIVED", "REJECTED", "VOID"]] = None,
        include_history: bool = False,
    ) -> dict:
        """List dealer-held harvest-lot delivery versions with every wire field and currentness.

        Args:
            delivery_id: Optional delivery identifier filter.
            harvest_lot_id: Optional harvest-lot identifier filter.
            status: Optional SHIPPED, RECEIVED, REJECTED or VOID filter.
            include_history: True returns every version; false (default) returns only current versions.

        Returns:
            An items array of delivery versions with all wire fields plus is_current and imported_at, and a
            total count; send delivery_id and version to verify_delivery_tag or record_harvest_lot_receipt.
        """
        try:
            did = None if delivery_id is None else _as_str(delivery_id, "delivery_id")
            lot = None if harvest_lot_id is None else _as_str(harvest_lot_id, "harvest_lot_id")
            wanted = None if status is None else _as_enum(status, DELIVERY_STATUSES, "status")
            history = False if include_history is None else _as_bool(include_history, "include_history")
            rows = sorted(self.config.deliveries.values(), key=lambda r: (r.delivery_id, r.version))
            items = []
            for row in rows:
                if did is not None and row.delivery_id != did:
                    continue
                if lot is not None and row.harvest_lot_id != lot:
                    continue
                if wanted is not None and row.status != wanted:
                    continue
                if not history and not row.is_current:
                    continue
                items.append(_delivery_payload(row))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_tag_verifications(
        self,
        delivery_id: Optional[str] = None,
        delivery_version: Optional[int] = None,
        include_history: bool = False,
    ) -> dict:
        """List tag-verification versions so pass or exception evidence and currentness can be inspected.

        Args:
            delivery_id: Optional delivery identifier filter.
            delivery_version: Optional exact delivery version filter.
            include_history: True returns every verification version; false (default) returns current versions.

        Returns:
            An items array of verification versions with every check, derived flags, result, recorded_at and
            is_current, plus a total count.
        """
        try:
            did = None if delivery_id is None else _as_str(delivery_id, "delivery_id")
            dver = None if delivery_version is None else _as_int(delivery_version, "delivery_version", 1)
            history = False if include_history is None else _as_bool(include_history, "include_history")
            rows = sorted(self.config.tag_verifications.values(),
                          key=lambda r: (r.delivery_id, r.delivery_version, r.verification_version))
            items = []
            for row in rows:
                if did is not None and row.delivery_id != did:
                    continue
                if dver is not None and row.delivery_version != dver:
                    continue
                if not history and not row.is_current:
                    continue
                items.append(_verification_payload(row))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_harvest_lot_receipts(
        self,
        receipt_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List dock receipt versions and their current custody status.

        Args:
            receipt_id: Optional local receipt identifier filter.
            delivery_id: Optional delivery identifier filter.
            harvest_lot_id: Optional harvest-lot identifier filter through the receipt's delivery.
            include_history: True returns every receipt version; false (default) returns current versions.

        Returns:
            An items array of receipt versions with dock outcome, rejection and void codes, quantity and
            is_current, plus a total count.
        """
        try:
            rid = None if receipt_id is None else _as_str(receipt_id, "receipt_id")
            did = None if delivery_id is None else _as_str(delivery_id, "delivery_id")
            lot = None if harvest_lot_id is None else _as_str(harvest_lot_id, "harvest_lot_id")
            history = False if include_history is None else _as_bool(include_history, "include_history")
            rows = sorted(self.config.harvest_lot_receipts.values(), key=lambda r: (r.receipt_id, r.version))
            items = []
            for row in rows:
                if rid is not None and row.receipt_id != rid:
                    continue
                if did is not None and row.delivery_id != did:
                    continue
                if lot is not None and _lot_and_tag(self.config, row)[0] != lot:
                    continue
                if not history and not row.is_current:
                    continue
                items.append(_receipt_payload(row))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_manifest_drafts(
        self,
        draft_id: Optional[str] = None,
        draft_status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """List unsent, exported or discarded manifest drafts so staging can be resumed or discarded.

        Args:
            draft_id: Optional local draft identifier filter.
            draft_status: Optional DRAFT, EXPORTED or DISCARDED filter.

        Returns:
            An items array of draft records with manifest_status, target_manifest_id, receipt reference,
            quantity, ship date, carrier, supporting disposition and created_at, plus a total count.
        """
        try:
            did = None if draft_id is None else _as_str(draft_id, "draft_id")
            wanted = None if draft_status is None else _as_enum(draft_status, DRAFT_STATUSES, "draft_status")
            rows = sorted(self.config.manifest_drafts.values(), key=lambda r: r.draft_id)
            items = []
            for row in rows:
                if did is not None and row.draft_id != did:
                    continue
                if wanted is not None and row.draft_status != wanted:
                    continue
                items.append(_draft_payload(row))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_shipment_manifests(
        self,
        manifest_id: Optional[str] = None,
        harvest_lot_id: Optional[str] = None,
        status: Optional[Literal["SHIPPED", "RECEIVED", "ON_HOLD", "RETURNED"]] = None,
        include_history: bool = False,
    ) -> dict:
        """List dealer shipment manifest versions with every wire field and currentness.

        Args:
            manifest_id: Optional manifest identifier filter.
            harvest_lot_id: Optional harvest-lot identifier filter.
            status: Optional SHIPPED, RECEIVED, ON_HOLD or RETURNED filter.
            include_history: True returns every manifest version; false (default) returns current versions.

        Returns:
            An items array of manifest versions with all wire fields plus exported_at, receipt reference,
            source_draft_id and is_current, and a total count.
        """
        try:
            mid = None if manifest_id is None else _as_str(manifest_id, "manifest_id")
            lot = None if harvest_lot_id is None else _as_str(harvest_lot_id, "harvest_lot_id")
            wanted = None if status is None else _as_enum(status, MANIFEST_STATUSES, "status")
            history = False if include_history is None else _as_bool(include_history, "include_history")
            rows = sorted(self.config.shipment_manifests.values(), key=lambda r: (r.manifest_id, r.version))
            items = []
            for row in rows:
                if mid is not None and row.manifest_id != mid:
                    continue
                if lot is not None and row.harvest_lot_id != lot:
                    continue
                if wanted is not None and row.status != wanted:
                    continue
                if not history and not row.is_current:
                    continue
                items.append(_manifest_payload(row))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_market_dispositions(
        self,
        disposition_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        include_history: bool = False,
    ) -> dict:
        """List received distributor market dispositions with every wire field and currentness.

        Args:
            disposition_id: Optional disposition identifier filter.
            manifest_id: Optional manifest identifier filter.
            include_history: True returns every disposition version; false (default) returns current versions.

        Returns:
            An items array of disposition versions with every wire field plus is_current and imported_at, and
            a total count; pass disposition_id to create_manifest_status_draft.
        """
        try:
            did = None if disposition_id is None else _as_str(disposition_id, "disposition_id")
            mid = None if manifest_id is None else _as_str(manifest_id, "manifest_id")
            history = False if include_history is None else _as_bool(include_history, "include_history")
            rows = sorted(self.config.market_dispositions.values(), key=lambda r: (r.disposition_id, r.version))
            items = []
            for row in rows:
                if did is not None and row.disposition_id != did:
                    continue
                if mid is not None and row.manifest_id != mid:
                    continue
                if not history and not row.is_current:
                    continue
                items.append(_disposition_payload(row))
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_dealer_profile(self) -> dict:
        """Return the dealer license, Certificate of Inspection records and approved supplier references.

        Certificates are reported with is_effective_on_current_date computed from current_time in
        America/New_York; manifest export requires an effective certificate that is ICSSL-listed with a HACCP
        plan on file.

        Returns:
            A dealer object, a certificates array (coi_number, validity window, ICSSL and HACCP flags,
            is_effective_on_current_date) and an approved_suppliers array with the checked tag-series prefix.
        """
        today = _local_date(self._now())
        certificates = []
        for certificate in sorted(self.config.certificates.values(), key=lambda c: c.coi_number):
            effective = False
            try:
                effective = (date.fromisoformat(certificate.valid_from) <= today
                             <= date.fromisoformat(certificate.valid_through))
            except ValueError:
                effective = False
            certificates.append({
                "coi_number": certificate.coi_number,
                "valid_from": certificate.valid_from,
                "valid_through": certificate.valid_through,
                "icssl_listed": certificate.icssl_listed,
                "haccp_plan_on_file": certificate.haccp_plan_on_file,
                "is_effective_on_current_date": effective,
            })
        suppliers = [{
            "farm_lease_id": supplier.farm_lease_id,
            "farm_name": supplier.farm_name,
            "locality": supplier.locality,
            "vmrc_permit_id": supplier.vmrc_permit_id,
            "tag_series_prefix": supplier.tag_series_prefix,
        } for supplier in sorted(self.config.approved_suppliers.values(), key=lambda s: s.farm_lease_id)]
        return {
            "dealer": {
                "dealer_license_id": self.config.dealer.dealer_license_id,
                "dealer_name": self.config.dealer.dealer_name,
                "locality": self.config.dealer.locality,
                "certification_class": self.config.dealer.certification_class,
            },
            "certificates": certificates,
            "approved_suppliers": suppliers,
        }


# --------------------------------------------------------------------------- #
# Authoring policy and validation
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": ["/dealer", "/certificates", "/approved_suppliers"],
    "advance": [],
    "protected": ["/current_time", "/dealer/dealer_license_id", "/certificates/*/coi_number"],
    "collections": {},
}

_COLLECTION_NAMES = (
    "deliveries",
    "tag_verifications",
    "harvest_lot_receipts",
    "manifest_drafts",
    "shipment_manifests",
    "market_dispositions",
)


def _safe_int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def _check_version_chain(rows: Dict[str, dict], id_fields: Tuple[str, ...], version_field: str,
                         predecessor_field: str, label: str) -> None:
    groups: Dict[Tuple, List[dict]] = {}
    for key, row in rows.items():
        identity = tuple(row.get(field) for field in id_fields)
        groups.setdefault(identity, []).append(row)
    for identity, group in groups.items():
        versions = sorted(_safe_int(row.get(version_field)) for row in group)
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError("{} {} has versions {}; versions must run 1..n without gaps".format(
                label, identity, versions))
        for row in group:
            version = _safe_int(row.get(version_field))
            predecessor = row.get(predecessor_field)
            if version == 1 and predecessor is not None:
                raise ValueError("{} {} version 1 must have {} null, got {!r}".format(
                    label, identity, predecessor_field, predecessor))
            if version > 1 and predecessor != version - 1:
                raise ValueError("{} {} version {} must have {} = {}, got {!r}".format(
                    label, identity, version, predecessor_field, version - 1, predecessor))
        current = [row for row in group if row.get("is_current") is True]
        if len(current) != 1 or _safe_int(current[0].get(version_field)) != versions[-1]:
            raise ValueError("{} {} must mark exactly the highest version {} as is_current".format(
                label, identity, versions[-1]))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate dealer domain invariants for a Seed or Advance authoring write."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance', got {!r}".format(mode))

    for name in _COLLECTION_NAMES:
        old_rows = before.get(name) or {}
        new_rows = after.get(name) or {}
        for key, old_row in old_rows.items():
            if key not in new_rows:
                raise ValueError("{0}[{1}] would be deleted; committed history must be preserved, create a new "
                                 "version instead".format(name, key))
            old_copy = dict(old_row)
            new_copy = dict(new_rows[key])
            old_copy.pop("is_current", None)
            new_copy.pop("is_current", None)
            if old_copy != new_copy:
                raise ValueError("{0}[{1}] would change committed values; create a new version instead".format(
                    name, key))

    _check_version_chain(after.get("deliveries") or {}, ("delivery_id",), "version",
                         "predecessor_version", "deliveries")
    _check_version_chain(after.get("tag_verifications") or {}, ("delivery_id", "delivery_version"),
                         "verification_version", "predecessor_verification_version", "tag_verifications")
    _check_version_chain(after.get("harvest_lot_receipts") or {}, ("receipt_id",), "version",
                         "predecessor_version", "harvest_lot_receipts")
    _check_version_chain(after.get("shipment_manifests") or {}, ("manifest_id",), "version",
                         "predecessor_version", "shipment_manifests")
    _check_version_chain(after.get("market_dispositions") or {}, ("disposition_id",), "version",
                         "predecessor_version", "market_dispositions")

    deliveries = after.get("deliveries") or {}
    verifications = after.get("tag_verifications") or {}
    receipts = after.get("harvest_lot_receipts") or {}
    manifests = after.get("shipment_manifests") or {}
    drafts = after.get("manifest_drafts") or {}
    dispositions = after.get("market_dispositions") or {}
    dealer_license_id = (after.get("dealer") or {}).get("dealer_license_id")

    delivery_ids = {(row.get("delivery_id"), _safe_int(row.get("version"))) for row in deliveries.values()}
    receipt_ids = {(row.get("receipt_id"), _safe_int(row.get("version"))) for row in receipts.values()}
    verification_ids = {(row.get("verification_id"), _safe_int(row.get("verification_version")))
                        for row in verifications.values()}
    manifest_lots = {(row.get("manifest_id"), _safe_int(row.get("version"))): row.get("harvest_lot_id")
                     for row in manifests.values()}

    for key, row in verifications.items():
        identity = (row.get("delivery_id"), _safe_int(row.get("delivery_version")))
        if identity not in delivery_ids:
            raise ValueError("tag_verifications[{}]: delivery {} version {} is not held; import that delivery "
                             "version first".format(key, identity[0], identity[1]))
    for key, row in receipts.items():
        identity = (row.get("delivery_id"), _safe_int(row.get("delivery_version")))
        if identity not in delivery_ids:
            raise ValueError("harvest_lot_receipts[{}]: delivery {} version {} is not held; import that delivery "
                             "version first".format(key, identity[0], identity[1]))
        verification = (row.get("verification_id"), _safe_int(row.get("verification_version")))
        if verification not in verification_ids:
            raise ValueError("harvest_lot_receipts[{}]: verification {} version {} does not exist; record the tag "
                             "verification first".format(key, verification[0], verification[1]))
    for key, row in drafts.items():
        receipt = (row.get("receipt_id"), _safe_int(row.get("receipt_version")))
        if receipt not in receipt_ids:
            raise ValueError("manifest_drafts[{}]: receipt {} version {} does not exist".format(
                key, receipt[0], receipt[1]))
        target = row.get("target_manifest_id")
        if target is not None and not any(m.get("manifest_id") == target and m.get("is_current") is True
                                          for m in manifests.values()):
            raise ValueError("manifest_drafts[{}]: target_manifest_id {} has no current manifest version".format(
                key, target))
    for key, row in manifests.items():
        receipt = (row.get("receipt_id"), _safe_int(row.get("receipt_version")))
        if receipt not in receipt_ids:
            raise ValueError("shipment_manifests[{}]: receipt {} version {} does not exist".format(
                key, receipt[0], receipt[1]))
        if row.get("dealer_license_id") != dealer_license_id:
            raise ValueError("shipment_manifests[{}]: dealer_license_id must be {!r}, got {!r}".format(
                key, dealer_license_id, row.get("dealer_license_id")))
    for key, row in dispositions.items():
        identity = (row.get("manifest_id"), _safe_int(row.get("manifest_version")))
        if identity not in manifest_lots:
            raise ValueError("market_dispositions[{}]: manifest {} version {} has not been exported".format(
                key, identity[0], identity[1]))
        if manifest_lots[identity] != row.get("harvest_lot_id"):
            raise ValueError("market_dispositions[{}]: harvest_lot_id must be {!r}, the harvest lot of manifest {} "
                             "version {}".format(key, manifest_lots[identity], identity[0], identity[1]))


def advance(state: dict, new_time: str) -> dict:
    """Move the dealer clock forward; no time-driven record transition is applied here."""
    current = _as_timestamp(state.get("current_time"), "current_time")
    target = _as_timestamp(new_time, "new_time")
    if target < current:
        raise ValueError("current_time cannot move backwards from {} to {}".format(
            _fmt_timestamp(current), _fmt_timestamp(target)))
    updated = dict(state)
    updated["current_time"] = _fmt_timestamp(target)
    return updated


TOOL_CLASS = CapeCharlesDealer
