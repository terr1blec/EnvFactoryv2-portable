# ---------------------------------------------------------------------------
# WholesaleDrugTraceabilityDesk
#
# Operations desk of a single prescription-drug wholesale distributor that owns
# a GS1 EPCIS 2.0 event repository and executes the FDA DSCSA duties over
# serialized packages: authorized-trading-partner checks, EPCIS capture/query,
# advance-shipment receiving, suspect/illegitimate product investigation and
# 24-hour FDA 3911 notification, saleable-return verification, outbound
# shipping, regulator response and annual licensure reporting.
# ---------------------------------------------------------------------------
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Vocabulary / constants
# ---------------------------------------------------------------------------
ROLES = [
    "manufacturer",
    "repackager",
    "wholesale_distributor",
    "third_party_logistics_provider",
    "dispenser",
    "returns_processor",
]
LICENSE_TYPES = [
    "wholesale_distributor",
    "third_party_logistics_provider",
    "manufacturer",
    "repackager",
    "dispenser",
    "controlled_substance",
]
LICENSE_STATUSES = ["active", "expired", "suspended", "revoked", "unverified"]
VERIFICATION_SOURCES = ["state_board_lookup", "fda_reporting_database", "partner_attestation"]
FDA_REPORT_ROLES = ["wholesale_distributor", "third_party_logistics_provider"]

EVENT_TYPES = [
    "ObjectEvent",
    "AggregationEvent",
    "TransactionEvent",
    "TransformationEvent",
    "AssociationEvent",
]
ACTIONS = ["ADD", "OBSERVE", "DELETE"]

ITEM_STATUSES = [
    "in_transit",
    "on_hand_sellable",
    "quarantined",
    "illegitimate",
    "destroyed",
    "returned_pending_verification",
    "shipped",
    "error_declared",
    "nonsaleable",
]
ON_HAND_STATUSES = ["on_hand_sellable", "returned_pending_verification"]

ASN_STATUSES = ["expected", "received_clean", "received_with_discrepancies", "rejected"]
SHIPMENT_STATUSES = ["draft", "dispatched", "cancelled"]
INVESTIGATION_STATUSES = ["open", "verification_pending", "cleared", "illegitimate"]
CASE_TYPES = ["suspect_product", "illegitimate_product"]
TRIGGERS = [
    "internal_identification",
    "regulator_verification_request",
    "trading_partner_notification",
    "saleable_return_verification",
]
VERIFICATION_RESPONSES = ["corresponds", "does_not_correspond", "suspect", "illegitimate_belief"]
NOTIFICATION_STATUSES = ["pending", "submitted", "termination_requested", "terminated"]
REGULATOR_STATUSES = ["open", "responded", "overdue"]
AGENCIES = ["FDA", "state_board_of_pharmacy"]
RETURN_STATUSES = ["received", "verification_pending", "verified_saleable", "nonsaleable", "illegitimate"]

DEADLINE_TYPES = [
    "verification_response_due",
    "inbound_verification_response_due",
    "illegitimate_fda_notification_due",
    "illegitimate_partner_notification_due",
    "regulator_request_due",
    "license_expiry",
    "annual_licensure_report_window",
    "saleable_return_verification_due",
    "record_retention_expiry",
]

CITATION_VERIFICATION = "21 U.S.C. 360eee-1(b)(4)(C)"
CITATION_NOTIFICATION = "21 U.S.C. 360eee-1(c)(4)(B)(ii)"
CITATION_ATP = "21 U.S.C. 360eee-1(c)(3)"
CITATION_REGULATOR = "21 U.S.C. 360eee-1(c)(1)(C)"
CITATION_SALEABLE_RETURN = "21 U.S.C. 360eee-1(c)(4)(D)"
CITATION_QUARANTINE = "21 U.S.C. 360eee-1(c)(4)(A)(i)(I)"
CITATION_RETENTION = "21 U.S.C. 360eee-1(c)(4)(A)(iii) - 6 years"
CITATION_LICENSE = "FDA national licensure standards (2022) - expired license ends ATP status"
CITATION_ANNUAL = "FDA DSCSA annual licensure reporting guidance"

CAPTURE_LATENCY_THRESHOLD_HOURS = 24


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def _to_str(value) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    try:
        return json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def _parse_dt(value) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _fmt_dt(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value) -> Optional[date]:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def _add_hours(value: Optional[datetime], hours: int) -> Optional[datetime]:
    if value is None:
        return None
    return value + timedelta(hours=hours)


def _add_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, day=28)


def _add_business_days(start: datetime, days: int, holidays: List[str]) -> datetime:
    current = start
    added = 0
    while added < days:
        current = current + timedelta(days=1)
        if current.weekday() < 5 and current.date().isoformat() not in holidays:
            added += 1
    return current


def _gs1_check_digit(body: str) -> str:
    total = 0
    for index, char in enumerate(reversed(body)):
        total += int(char) * (3 if index % 2 == 0 else 1)
    return str((10 - total % 10) % 10)


def _ndc10_to_ndc11(ndc_10: str) -> Optional[str]:
    if not isinstance(ndc_10, str):
        return None
    parts = ndc_10.strip().split("-")
    if len(parts) != 3 or not all(p.isdigit() and p != "" for p in parts):
        return None
    shape = tuple(len(p) for p in parts)
    if shape == (4, 4, 2):
        return "0" + parts[0] + parts[1] + parts[2]
    if shape == (5, 3, 2):
        return parts[0] + "0" + parts[1] + parts[2]
    if shape == (5, 4, 1):
        return parts[0] + parts[1] + "0" + parts[2]
    return None


def _gtin14_from_ndc11(ndc_11: str, indicator: str = "0") -> str:
    body = indicator + "0" + ndc_11
    return body + _gs1_check_digit(body)


def _sgtin_from_gtin14(gtin14: str, serial: str, gcp_len: int = 7) -> str:
    if not gtin14 or len(gtin14) < 3:
        return "urn:epc:id:sgtin:0.0." + str(serial)
    body = gtin14[:-1][1:]
    prefix = body[:gcp_len] or "0"
    item_ref = body[gcp_len:] or "0"
    return "urn:epc:id:sgtin:{}.{}.{}".format(prefix, item_ref, serial)


def _hash_event(raw: dict) -> str:
    payload = {k: v for k, v in raw.items() if k not in ("eventID", "event_id", "recordTime")}
    try:
        canonical = json.dumps(payload, sort_keys=True, default=str)
    except (TypeError, ValueError):
        canonical = str(sorted(payload.items()))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return "ni:///sha-256;{}?ver=CBV2.0".format(digest)


def _offset_of(value: str) -> str:
    if not isinstance(value, str):
        return "+00:00"
    text = value.strip()
    if text.endswith("Z"):
        return "+00:00"
    if len(text) >= 6 and text[-6] in "+-" and text[-3] == ":":
        return text[-6:]
    return "+00:00"


def _err(type_, title, status, detail, instance, basis=None) -> dict:
    """Build the uniform refusal envelope returned by every rejected call.

    The envelope always carries the explicit failure markers ``success=False``,
    ``error=True`` and a numeric ``status``/``status_code`` so that a rejected
    call is unambiguously observable, followed by the RFC-7807 members.
    """
    envelope = {
        "success": False,
        "error": True,
        "type": type_,
        "title": title,
        "status": status,
        "status_code": status,
        "detail": detail,
        "message": detail,
        "instance": instance,
    }
    if basis:
        envelope["basis_citation"] = basis
    return envelope


def _warn(type_, title, status, detail, instance, basis=None) -> dict:
    """Build the advisory envelope attached to an accepted call that broke a clock.

    Unlike ``_err`` it carries no failure marker: the call itself succeeded, only
    the statutory clock was breached.
    """
    envelope = {
        "type": type_,
        "title": title,
        "status": status,
        "detail": detail,
        "instance": instance,
    }
    if basis:
        envelope["basis_citation"] = basis
    return envelope


class _Refusal(Exception):
    """Internal control-flow signal carrying an error envelope."""

    def __init__(self, envelope: dict):
        super().__init__(envelope.get("detail", ""))
        self.envelope = envelope


def _page(rows: List[dict], limit: int, offset: int):
    return rows[offset:offset + limit], len(rows)


def _is_valid_paging(limit, offset) -> bool:
    return isinstance(limit, int) and not isinstance(limit, bool) and limit >= 0 \
        and isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0


def _is_nonempty_str(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_optional_str(value) -> bool:
    return value is None or isinstance(value, str)


# ---------------------------------------------------------------------------
# Database schema - Pydantic v2 models
# ---------------------------------------------------------------------------
class Facility(BaseModel):
    """A licensed distribution centre operated by the desk."""

    facility_id: str = Field(default="", description="Facility identifier, e.g. DC-MEM")
    gln: str = Field(default="", description="GS1 Location Number of the facility")
    name: str = Field(default="", description="Facility name")
    address: str = Field(default="", description="Street address")
    state: str = Field(default="", description="Two-letter state of the facility")
    license_numbers: List[str] = Field(default=[], description="State license numbers held at the facility")


class EpcisEndpoint(BaseModel):
    """EPCIS 2.0 REST binding paths of the repository."""

    capture_path: str = Field(default="/epcis/capture", description="Capture endpoint path")
    events_path: str = Field(default="/epcis/events", description="Events query endpoint path")


class AnnualReportSummary(BaseModel):
    """History entry of the desk's last annual licensure submission."""

    reporting_year: int = Field(default=0, ge=0, description="Year reported")
    submitted_at: str = Field(default="", description="Submission timestamp")
    cder_direct_confirmation_number: str = Field(default="", description="CDER Direct confirmation reference")


class DistributorProfile(BaseModel):
    """Singleton identity and clock of the desk."""

    distributor_id: str = Field(default="WDD-US-MERIDIAN-01", description="Entity identity")
    legal_name: str = Field(default="Meridian Health Solutions Distribution LLC", description="Licensed entity name")
    gcp: str = Field(default="0614141", description="GS1 Company Prefix (4-12 digits)")
    gln: str = Field(default="urn:epc:id:sgln:0614141.00001.0", description="HQ location GLN")
    dea_number: str = Field(default="BM1234567", description="DEA registration: 2 letters + 7 digits + check")
    facilities: List[Facility] = Field(default=[], description="Licensed distribution centres")
    epcis_repository_url: str = Field(default="https://epcis.meridianhealth.example", description="Repository root URL")
    epcis_endpoint: EpcisEndpoint = Field(default=EpcisEndpoint(), description="EPCIS REST binding paths")
    annual_report_last_submitted: Optional[AnnualReportSummary] = Field(
        default=AnnualReportSummary(
            reporting_year=2026,
            submitted_at="2026-02-11T14:20:00Z",
            cder_direct_confirmation_number="CDERD-2026-004418",
        ),
        description="Last own annual licensure report, or null",
    )
    today: str = Field(default="2026-09-15", description="Simulated current date; all clocks derive from it")
    holiday_calendar: List[str] = Field(default=[], description="US federal holidays for business-day math")


class TradingPartnerLicense(BaseModel):
    """Per-state licensure evidence driving partner authorization."""

    license_id: str = Field(default="", description="Primary key")
    partner_id: str = Field(default="", description="Owning partner, or the desk itself")
    state: str = Field(default="", description="Two-letter issuing state")
    license_type: str = Field(default="", description="License type")
    license_number: str = Field(default="", description="State-issued license number")
    issued_on: str = Field(default="", description="ISO issue date")
    expires_on: str = Field(default="", description="ISO expiry date")
    status: str = Field(default="unverified", description="active | expired | suspended | revoked | unverified")
    verification_source: Optional[str] = Field(default=None, description="Where the check was made")
    verified_at: Optional[str] = Field(default=None, description="When the license was last verified")


class TradingPartner(BaseModel):
    """Counterparty master record with its derived authorization flag."""

    partner_id: str = Field(default="", description="Primary key, e.g. TP-MFR-000123")
    name: str = Field(default="", description="Legal name")
    role: str = Field(default="dispenser", description="Partner role")
    gln: str = Field(default="", description="GS1 Location Number used as event source/destination")
    dea_number: Optional[str] = Field(default=None, description="DEA registration when controlled substances move")
    facility_state: str = Field(default="", description="Two-letter state used as license match key")
    fda_annual_report_filed: bool = Field(default=False, description="FDA annual licensure report on file")
    fda_report_verified_at: Optional[str] = Field(default=None, description="When the FDA reporting database was checked")
    disciplinary_actions: List[str] = Field(default=[], description="Significant state/federal disciplinary actions")
    authorized: bool = Field(default=False, description="Derived: every license active + FDA report + no action")
    authorization_checked_at: Optional[str] = Field(default=None, description="Last verification run")
    exempt_small_dispenser: bool = Field(default=False, description="Small-business-dispenser exemption flag")
    notes: Optional[str] = Field(default=None, description="Free text")


class Product(BaseModel):
    """NDC/GTIN master for a prescription drug package configuration."""

    product_id: str = Field(default="", description="Primary key")
    ndc_10: str = Field(default="", description="Labeler-product-package as printed")
    ndc_11: str = Field(default="", description="Derived 5-4-2 concatenation (11 digits)")
    gtin14: str = Field(default="", description="Packaging indicator + NDC-11 mapped to GTIN-14")
    labeler: str = Field(default="", description="Labeler name")
    brand_name: str = Field(default="", description="Brand name")
    strength: str = Field(default="", description="Strength, e.g. 100 mg/mL")
    dosage_form: str = Field(default="", description="Dosage form")
    package_description: str = Field(default="", description="Package description")
    is_homogeneous_case: bool = Field(default=False, description="Case-level identifier rule")
    product_identifier_required: bool = Field(default=True, description="False only under a recorded exemption")
    exemption_reference: Optional[str] = Field(default=None, description="Waiver/exception/exemption reference")
    is_controlled_substance: bool = Field(default=False, description="Requires DEA numbers on both sides")


class SerializedItem(BaseModel):
    """One physical package with exactly one lifecycle status."""

    item_id: str = Field(default="", description="Primary key")
    sgtin: str = Field(default="", description="Instance-level EPC (the What)")
    gtin14: str = Field(default="", description="Foreign key to product")
    serial_number: str = Field(default="", description="Up to 20 characters of the SNI")
    lot_number: str = Field(default="", description="Lot from ilmd at commissioning")
    expiration_date: str = Field(default="", description="ISO expiry from ilmd")
    status: str = Field(default="in_transit", description="Package lifecycle status")
    location_gln: Optional[str] = Field(default=None, description="GLN currently holding the package")
    custody_partner_id: Optional[str] = Field(default=None, description="Partner physically holding the package")
    last_event_id: Optional[str] = Field(default=None, description="Governing EPCIS event")
    persistent_dispositions: List[str] = Field(default=[], description="EPCIS persistentDisposition.set values")
    investigation_id: Optional[str] = Field(default=None, description="Investigation currently governing the serial")
    retained_sample: bool = Field(default=False, description="Sample retained for FDA/lab analysis")
    created_at: str = Field(default="", description="Datetime of the first event governing the item")


class ErrorDeclaration(BaseModel):
    """EPCIS 2.0 errorDeclaration of a superseded event."""

    declarationTime: str = Field(default="", description="When the error was declared")
    reason: str = Field(default="", description="Why the event is superseded")
    correctiveEventIDs: List[str] = Field(default=[], description="Corrective events appended instead")


class QuantityElement(BaseModel):
    """One EPCIS quantityList entry."""

    epcClass: str = Field(default="", description="Class-level identifier")
    quantity: int = Field(default=0, ge=0, description="Quantity of the class")
    uom: str = Field(default="", description="UN/ECE Rec 20 unit of measure")


class EpcisEvent(BaseModel):
    """Immutable append-only EPCIS 2.0 repository record."""

    event_id: str = Field(default="", description="Globally unique event id")
    event_type: str = Field(default="ObjectEvent", description="EPCIS 2.0 event type")
    action: Optional[str] = Field(default=None, description="ADD | OBSERVE | DELETE")
    biz_step: Optional[str] = Field(default=None, description="CBV business step")
    disposition: Optional[str] = Field(default=None, description="CBV disposition after the event")
    persistent_disposition: Dict[str, List[str]] = Field(
        default={"set": [], "unset": []}, description="EPCIS persistentDisposition"
    )
    event_time: str = Field(default="", description="When the event happened")
    event_time_zone_offset: str = Field(default="+00:00", description="Mandatory +/-HH:MM offset")
    record_time: str = Field(default="", description="Repository-stamped storage time")
    epc_list: List[str] = Field(default=[], description="Instance-level identifiers")
    quantity_list: List[QuantityElement] = Field(default=[], description="Class-level quantities")
    parent_id: Optional[str] = Field(default=None, description="Aggregation parent SSCC/SGCN")
    input_epc_list: List[str] = Field(default=[], description="TransformationEvent inputs")
    output_epc_list: List[str] = Field(default=[], description="TransformationEvent outputs")
    read_point: Optional[Dict[str, str]] = Field(default=None, description="Scan point {id: GLN}")
    biz_location: Optional[Dict[str, str]] = Field(default=None, description="Post-event location {id: GLN}")
    source_list: List[Dict[str, str]] = Field(default=[], description="[{type, source}]")
    destination_list: List[Dict[str, str]] = Field(default=[], description="[{type, destination}]")
    ilmd: Optional[Dict[str, str]] = Field(default=None, description="Instance/lot master data")
    biz_transaction_list: List[Dict[str, str]] = Field(default=[], description="[{type, bizTransaction}]")
    sensor_element_list: List[Dict[str, str]] = Field(default=[], description="The How dimension")
    error_declaration: Optional[ErrorDeclaration] = Field(default=None, description="Marks a superseded event")


class AsnLine(BaseModel):
    """One supplier-declared line of an advance shipment notice."""

    gtin14: str = Field(default="", description="GTIN-14 of the declared product")
    lot_number: str = Field(default="", description="Declared lot number")
    expiration_date: str = Field(default="", description="Declared expiry")
    quantity: int = Field(default=0, ge=0, description="Declared quantity")
    serials: List[str] = Field(default=[], description="Declared serials")


class AdvanceShipmentNotice(BaseModel):
    """Supplier-declared inbound shipment."""

    asn_id: str = Field(default="", description="Primary key")
    supplier_partner_id: str = Field(default="", description="Supplier that must be authorized")
    shipment_ref: str = Field(default="", description="Supplier shipment id")
    expected_arrival: str = Field(default="", description="ISO date driving the receiving deadline")
    epcis_document_ref: str = Field(default="", description="Supplier EPCIS document reference")
    declared_lines: List[AsnLine] = Field(default=[], description="Declared lines and serials")
    serials_declared: int = Field(default=0, ge=0, description="Sum of declared line serials")
    status: str = Field(default="expected", description="expected | received_clean | received_with_discrepancies | rejected")
    received_at: Optional[str] = Field(default=None, description="Receipt timestamp")
    discrepancies: List[Dict[str, str]] = Field(default=[], description="Reconciliation discrepancies")
    transaction_statement_id: Optional[str] = Field(default=None, description="TI/TS received with the shipment")


class ShipmentLine(BaseModel):
    """One outbound shipment line."""

    product_id: str = Field(default="", description="Product identifier")
    gtin14: str = Field(default="", description="GTIN-14 of the line")
    lot_number: str = Field(default="", description="Lot number")
    expiration_date: str = Field(default="", description="Expiry date")
    quantity: int = Field(default=0, ge=0, description="Quantity")
    serials: List[str] = Field(default=[], description="Serials of the line")


class TransactionStatement(BaseModel):
    """TI/TH/TS document provided prior to or at the time of transfer."""

    statement_id: str = Field(default="", description="Statement identifier")
    statement_date: str = Field(default="", description="Statement date")
    seller: str = Field(default="", description="Seller party")
    purchaser: str = Field(default="", description="Purchaser party")
    ti_fields: Dict[str, str] = Field(default={}, description="Transaction information fields")


class Shipment(BaseModel):
    """Outbound dispatch of serialized product."""

    shipment_id: str = Field(default="", description="Primary key")
    consignee_partner_id: str = Field(default="", description="Consignee; must be authorized")
    ship_from_gln: str = Field(default="", description="Originating facility GLN")
    ship_to_gln: str = Field(default="", description="Destination GLN")
    parent_sscc: str = Field(default="", description="18-digit logistic-unit identifier")
    lines: List[ShipmentLine] = Field(default=[], description="Shipment lines")
    serial_count: int = Field(default=0, ge=0, description="Total serials across lines")
    transaction_statement: TransactionStatement = Field(
        default=TransactionStatement(), description="TI/TH/TS attached to the transfer"
    )
    status: str = Field(default="draft", description="draft | dispatched | cancelled")
    dispatched_at: Optional[str] = Field(default=None, description="Dispatch timestamp")
    epcis_document_id: Optional[str] = Field(default=None, description="Captured EPCIS document id")


class ReturnLine(BaseModel):
    """One inbound customer-return line."""

    gtin14: str = Field(default="", description="GTIN-14 of the returned product")
    lot_number: str = Field(default="", description="Lot number")
    expiration_date: str = Field(default="", description="Expiry date")
    serials: List[str] = Field(default=[], description="Returned serials")
    quantity: int = Field(default=0, ge=0, description="Quantity returned")
    saleable: bool = Field(default=False, description="Whether the line is claimed saleable")


class CustomerReturn(BaseModel):
    """Inbound return from a dispenser or repackager."""

    return_id: str = Field(default="", description="Primary key")
    returning_partner_id: str = Field(default="", description="Returning partner")
    received_at: str = Field(default="", description="Receipt timestamp")
    lines: List[ReturnLine] = Field(default=[], description="Return lines")
    association_with_ti_ts: bool = Field(default=False, description="TI/TS association available")
    transaction_statement_id: Optional[str] = Field(default=None, description="Associated transaction statement")
    history_begins_with_partner_id: str = Field(default="", description="Party the transaction history restarts with")
    status: str = Field(default="received", description="Return status")
    verification_request_id: Optional[str] = Field(default=None, description="Verification request raised for the return")


class SuspectInvestigation(BaseModel):
    """Quarantine-and-investigate case on suspect or illegitimate product."""

    investigation_id: str = Field(default="", description="Primary key")
    case_type: str = Field(default="suspect_product", description="suspect_product | illegitimate_product")
    trigger: str = Field(default="internal_identification", description="What opened the case")
    product_id: str = Field(default="", description="Affected product")
    gtin14: str = Field(default="", description="GTIN of the affected product")
    serials: List[str] = Field(default=[], description="Quarantined serials")
    quarantine_gln: str = Field(default="", description="Quarantine location GLN")
    status: str = Field(default="open", description="open | verification_pending | cleared | illegitimate")
    opened_at: str = Field(default="", description="Working-clock start")
    verification_request_id: Optional[str] = Field(default=None, description="Linked verification request")
    finding_notes: Optional[str] = Field(default=None, description="Recorded finding narrative")
    concluded_at: Optional[str] = Field(default=None, description="Conclusion timestamp")
    records_retention_until: Optional[str] = Field(default=None, description="concluded_at + 6 years")


class VerificationRequest(BaseModel):
    """Product-identifier verification exchange."""

    request_id: str = Field(default="", description="Primary key")
    investigation_id: Optional[str] = Field(default=None, description="Investigation that raised it")
    return_id: Optional[str] = Field(default=None, description="Saleable return it verifies")
    direction: str = Field(default="outbound", description="outbound | inbound")
    counterparty_partner_id: str = Field(default="", description="The other party in the exchange")
    sgtin: str = Field(default="", description="The product identifier in dispute")
    ndc_11: str = Field(default="", description="Human-readable NDC of the SNI")
    serial_number: str = Field(default="", description="Human-readable serial of the SNI")
    lot_number: str = Field(default="", description="Lot of the disputed package")
    expiration_date: str = Field(default="", description="Expiry of the disputed package")
    requested_at: str = Field(default="", description="When the request was sent")
    response_due_at: str = Field(default="", description="requested_at + 24 wall-clock hours")
    responded_at: Optional[str] = Field(default=None, description="When the answer was recorded")
    response: Optional[str] = Field(default=None, description="corresponds | does_not_correspond | suspect | illegitimate_belief")
    status: str = Field(default="sent", description="sent | responded | overdue | withdrawn")
    linked_investigation_id: Optional[str] = Field(default=None, description="Investigation auto-opened by the answer")


class IllegitimateNotification(BaseModel):
    """The 24-hour FDA 3911 and immediate-partner notification obligation."""

    notification_id: str = Field(default="", description="Primary key")
    investigation_id: str = Field(default="", description="Illegitimate investigation")
    determined_at: str = Field(default="", description="Moment of the illegitimacy determination")
    fda_notification_due_at: str = Field(default="", description="determined_at + 24 hours")
    partner_notification_due_at: str = Field(default="", description="Same 24-hour clock for partners")
    fda_submission: Optional[Dict[str, str]] = Field(default=None, description="Filed FDA 3911 submission")
    partners_notified: List[Dict[str, str]] = Field(default=[], description="Immediate partners notified")
    status: str = Field(default="pending", description="pending | submitted | termination_requested | terminated")
    termination_requested_at: Optional[str] = Field(default=None, description="Termination requested in consultation with FDA")
    terminated_at: Optional[str] = Field(default=None, description="Termination timestamp")
    disposition: Optional[Dict[str, str]] = Field(default=None, description="Disposition of the illegitimate product")


class RequestScope(BaseModel):
    """Scope of a regulator request for information."""

    product_id: Optional[str] = Field(default=None, description="Product in scope")
    lot_number: Optional[str] = Field(default=None, description="Lot in scope")
    date_from: Optional[str] = Field(default=None, description="Start of the date range")
    date_to: Optional[str] = Field(default=None, description="End of the date range")
    partner_id: Optional[str] = Field(default=None, description="Partner in scope")


class ResponseDocument(BaseModel):
    """The TI/TH/TS export filed in answer to a regulator request."""

    format: str = Field(default="TI/TH/TS-export", description="Document format")
    record_count: int = Field(default=0, ge=0, description="Number of records exported")
    document_id: str = Field(default="", description="Document identifier")


class RegulatorRequest(BaseModel):
    """Inbound request for information from FDA or a state board."""

    request_id: str = Field(default="", description="Primary key")
    agency: str = Field(default="FDA", description="FDA | state_board_of_pharmacy")
    purpose: str = Field(default="recall", description="recall | suspect_product_investigation | illegitimate_product_investigation")
    received_at: str = Field(default="", description="When the request arrived")
    due_at: str = Field(default="", description="received_at + 1 business day, capped at +48h")
    scope: RequestScope = Field(default=RequestScope(), description="Scope of the request")
    status: str = Field(default="open", description="open | responded | overdue")
    responded_at: Optional[str] = Field(default=None, description="When the response was filed")
    response_document: Optional[ResponseDocument] = Field(default=None, description="Filed export document")


class LicenseLine(BaseModel):
    """One reported facility licensure line."""

    state: str = Field(default="", description="Issuing state")
    license_type: str = Field(default="", description="License type")
    license_number: str = Field(default="", description="License number")
    issued_on: str = Field(default="", description="ISO issue date")
    expires_on: str = Field(default="", description="ISO expiry date")


class AnnualLicensureReport(BaseModel):
    """The desk's own annual licensure submission for one facility."""

    report_id: str = Field(default="", description="Primary key, e.g. ALR-2027-DC-MEM")
    reporting_year: int = Field(default=0, ge=0, description="Reported year")
    facility_id: str = Field(default="", description="Reported facility")
    license_lines: List[LicenseLine] = Field(default=[], description="Reported licensure lines")
    disciplinary_action_disclosed: bool = Field(default=False, description="Whether disciplinary actions are disclosed")
    window_opens: str = Field(default="", description="Jan 1 of the reporting year")
    window_closes: str = Field(default="", description="Mar 31 of the reporting year")
    status: str = Field(default="draft", description="draft | submitted | updated | withdrawn")
    submitted_at: Optional[str] = Field(default=None, description="Submission timestamp")
    cder_direct_confirmation_number: Optional[str] = Field(default=None, description="CDER Direct confirmation reference")


class Counters(BaseModel):
    """Monotonic identifiers allocators owned by the runtime."""

    product: int = Field(default=3, ge=0, description="Next PRD- number")
    item: int = Field(default=331207, ge=0, description="Next ITM- number")
    event: int = Field(default=1, ge=0, description="Next internal event id")
    shipment: int = Field(default=773, ge=0, description="Next SHIP- number")
    customer_return: int = Field(default=141, ge=0, description="Next RET- number")
    investigation: int = Field(default=32, ge=0, description="Next INV- number")
    verification_request: int = Field(default=88, ge=0, description="Next VR- number")
    notification: int = Field(default=9, ge=0, description="Next NOT- number")
    partner: int = Field(default=1000, ge=0, description="Next TP- number")
    license: int = Field(default=100001, ge=0, description="Next LIC- number")
    asn: int = Field(default=43, ge=0, description="Next ASN- number")
    regulator_request: int = Field(default=5, ge=0, description="Next RR- number")
    annual_report: int = Field(default=1, ge=0, description="Next ALR- number")
    capture_job: int = Field(default=1, ge=0, description="Next EPCIS capture job id")


# ---------------------------------------------------------------------------
# Seed fixtures
# ---------------------------------------------------------------------------
DEFAULT_HOLIDAYS_2026 = [
    "2026-01-01",
    "2026-01-19",
    "2026-02-16",
    "2026-05-25",
    "2026-06-19",
    "2026-07-03",
    "2026-07-04",
    "2026-09-07",
    "2026-10-12",
    "2026-11-11",
    "2026-11-26",
    "2026-12-25",
]

DISTRIBUTOR_ID = "WDD-US-MERIDIAN-01"
HQ_GLN = "urn:epc:id:sgln:0614141.00001.0"
MEM_GLN = "urn:epc:id:sgln:0614141.00002.0"
RNO_GLN = "urn:epc:id:sgln:0614141.00003.0"


def _seed_profile() -> DistributorProfile:
    return DistributorProfile(
        distributor_id=DISTRIBUTOR_ID,
        legal_name="Meridian Health Solutions Distribution LLC",
        gcp="0614141",
        gln=HQ_GLN,
        dea_number="BM1234567",
        facilities=[
            Facility(
                facility_id="DC-MEM",
                gln=MEM_GLN,
                name="Memphis DC",
                address="4820 Distribution Parkway, Memphis, TN 38118",
                state="TN",
                license_numbers=["WD-88123"],
            ),
            Facility(
                facility_id="DC-RNO",
                gln=RNO_GLN,
                name="Reno DC",
                address="1120 Logistics Way, Reno, NV 89502",
                state="NV",
                license_numbers=["WD-88124"],
            ),
        ],
        epcis_repository_url="https://epcis.meridianhealth.example",
        epcis_endpoint=EpcisEndpoint(),
        annual_report_last_submitted=AnnualReportSummary(
            reporting_year=2026,
            submitted_at="2026-02-11T14:20:00Z",
            cder_direct_confirmation_number="CDERD-2026-004418",
        ),
        today="2026-09-15",
        holiday_calendar=list(DEFAULT_HOLIDAYS_2026),
    )


def _seed_licenses() -> Dict[str, TradingPartnerLicense]:
    rows = [
        TradingPartnerLicense(
            license_id="LIC-TN-88123",
            partner_id=DISTRIBUTOR_ID,
            state="TN",
            license_type="wholesale_distributor",
            license_number="WD-88123",
            issued_on="2025-07-01",
            expires_on="2027-06-30",
            status="active",
            verification_source="state_board_lookup",
            verified_at="2026-08-02T09:11:00Z",
        ),
        TradingPartnerLicense(
            license_id="LIC-TN-44501",
            partner_id="TP-MFR-000123",
            state="TN",
            license_type="manufacturer",
            license_number="MFR-44501",
            issued_on="2024-01-01",
            expires_on="2029-12-31",
            status="active",
            verification_source="state_board_lookup",
            verified_at="2026-08-02T09:11:00Z",
        ),
        TradingPartnerLicense(
            license_id="LIC-GA-55210",
            partner_id="TP-DSP-004410",
            state="GA",
            license_type="dispenser",
            license_number="DSP-55210",
            issued_on="2024-11-01",
            expires_on="2026-10-31",
            status="active",
            verification_source="state_board_lookup",
            verified_at="2026-08-02T09:11:00Z",
        ),
        TradingPartnerLicense(
            license_id="LIC-KY-77120",
            partner_id="TP-DSP-004915",
            state="KY",
            license_type="dispenser",
            license_number="DSP-77120",
            issued_on="2025-03-01",
            expires_on="2027-02-28",
            status="active",
            verification_source="state_board_lookup",
            verified_at="2026-08-02T09:11:00Z",
        ),
    ]
    return {row.license_id: row for row in rows}


def _seed_partners() -> Dict[str, TradingPartner]:
    rows = [
        TradingPartner(
            partner_id="TP-MFR-000123",
            name="Meridian Biologics Manufacturing Inc",
            role="manufacturer",
            gln="urn:epc:id:sgln:0614141.00123.0",
            dea_number="MM4450112",
            facility_state="TN",
            fda_annual_report_filed=True,
            fda_report_verified_at="2026-08-02T09:11:00Z",
            authorized=True,
            authorization_checked_at="2026-08-02T09:11:00Z",
        ),
        TradingPartner(
            partner_id="TP-DSP-004410",
            name="Peachtree Community Pharmacy",
            role="dispenser",
            gln="urn:epc:id:sgln:0614141.00441.0",
            facility_state="GA",
            authorized=True,
            authorization_checked_at="2026-09-15T09:00:00Z",
        ),
        TradingPartner(
            partner_id="TP-DSP-004915",
            name="Bluegrass Apothecary LLC",
            role="dispenser",
            gln="urn:epc:id:sgln:0614141.00492.0",
            facility_state="KY",
            authorized=True,
            authorization_checked_at="2026-09-15T09:00:00Z",
        ),
    ]
    return {row.partner_id: row for row in rows}


def _seed_products() -> Dict[str, Product]:
    rows = [
        Product(
            product_id="PRD-0001",
            ndc_10="1234-5678-90",
            ndc_11=_ndc10_to_ndc11("1234-5678-90") or "",
            gtin14=_gtin14_from_ndc11(_ndc10_to_ndc11("1234-5678-90") or ""),
            labeler="Meridian Biologics",
            brand_name="Meripen",
            strength="100 mg/mL",
            dosage_form="Injection, solution",
            package_description="10 VIAL, SINGLE-DOSE in 1 CARTON",
            is_homogeneous_case=False,
            product_identifier_required=True,
            exemption_reference=None,
            is_controlled_substance=False,
        ),
        Product(
            product_id="PRD-0002",
            ndc_10="1234-5678-91",
            ndc_11=_ndc10_to_ndc11("1234-5678-91") or "",
            gtin14=_gtin14_from_ndc11(_ndc10_to_ndc11("1234-5678-91") or ""),
            labeler="Meridian Biologics",
            brand_name="Meripen",
            strength="200 mg/mL",
            dosage_form="Injection, solution",
            package_description="5 VIAL, SINGLE-DOSE in 1 CARTON",
            is_homogeneous_case=False,
            product_identifier_required=True,
            exemption_reference=None,
            is_controlled_substance=False,
        ),
    ]
    return {row.product_id: row for row in rows}


def _seed_items() -> Dict[str, SerializedItem]:
    gtin = _gtin14_from_ndc11(_ndc10_to_ndc11("1234-5678-90") or "")
    rows = []
    seed_serials = ["100023", "100024", "100025"]
    seed_ids = ["ITM-331204", "ITM-331205", "ITM-331206"]
    for serial, item_id in zip(seed_serials, seed_ids):
        rows.append(
            SerializedItem(
                item_id=item_id,
                sgtin=_sgtin_from_gtin14(gtin, serial),
                gtin14=gtin,
                serial_number=serial,
                lot_number="LOT-7781",
                expiration_date="2028-03-31",
                status="on_hand_sellable",
                location_gln=MEM_GLN,
                custody_partner_id=DISTRIBUTOR_ID,
                persistent_dispositions=[],
                investigation_id=None,
                retained_sample=False,
                created_at="2026-09-10T08:00:00Z",
                last_event_id="urn:uuid:10000000-0000-4000-8000-000000000001",
            )
        )
    return {row.item_id: row for row in rows}


def _seed_vr_events() -> Dict[str, EpcisEvent]:
    """Governance event for the seeded on-hand stock (receiving)."""
    gtin = _gtin14_from_ndc11(_ndc10_to_ndc11("1234-5678-90") or "")
    epcs = [_sgtin_from_gtin14(gtin, s) for s in ["100023", "100024", "100025"]]
    raw = {
        "type": "ObjectEvent",
        "eventID": "urn:uuid:10000000-0000-4000-8000-000000000001",
        "eventTime": "2026-09-10T08:00:00Z",
        "eventTimeZoneOffset": "-05:00",
        "action": "OBSERVE",
        "bizStep": "urn:epcglobal:cbv:bizstep:receiving",
        "disposition": "urn:epcglobal:cbv:disp:in_progress",
        "epcList": epcs,
        "readPoint": {"id": MEM_GLN},
        "bizLocation": {"id": MEM_GLN},
        "sourceList": [{"type": "owning_party", "source": "urn:epc:id:sgln:0614141.00123.0"}],
        "destinationList": [{"type": "owning_party", "destination": HQ_GLN}],
    }
    event = _construct_event_static(raw, "2026-09-10T08:00:04Z")
    return {event.event_id: event}


def _seed_asns() -> Dict[str, AdvanceShipmentNotice]:
    gtin = _gtin14_from_ndc11(_ndc10_to_ndc11("1234-5678-90") or "")
    serials = ["200101", "200102", "200103", "200104", "200105", "200106"]
    row = AdvanceShipmentNotice(
        asn_id="ASN-2026-0915-0042",
        supplier_partner_id="TP-MFR-000123",
        shipment_ref="MFR-SHIP-889001",
        expected_arrival="2026-09-16",
        epcis_document_ref="DOC-889001-EPCIS",
        declared_lines=[
            AsnLine(
                gtin14=gtin,
                lot_number="LOT-8891",
                expiration_date="2028-06-30",
                quantity=len(serials),
                serials=list(serials),
            )
        ],
        serials_declared=len(serials),
        status="expected",
        received_at=None,
        discrepancies=[],
        transaction_statement_id=None,
    )
    return {row.asn_id: row}


def _seed_regulator_requests(holidays: List[str]) -> Dict[str, RegulatorRequest]:
    received = "2026-09-15T14:00:00Z"
    start = _parse_dt(received)
    due = _add_business_days(start, 1, holidays)
    cap = start + timedelta(hours=48)
    if due > cap:
        due = cap
    row = RegulatorRequest(
        request_id="RR-2026-0004",
        agency="FDA",
        purpose="suspect_product_investigation",
        received_at=received,
        due_at=_fmt_dt(due),
        scope=RequestScope(
            product_id="PRD-0001",
            lot_number="LOT-7781",
            date_from="2026-06-01",
            date_to="2026-09-15",
            partner_id=None,
        ),
        status="open",
        responded_at=None,
        response_document=None,
    )
    return {row.request_id: row}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------
class WholesaleDrugTraceabilityState(BaseModel):
    """Complete state of the wholesale drug traceability desk."""

    current_time: str = Field(default="2026-09-15T12:00:00Z", description="Current simulated timestamp (ISO-8601)")
    distributor_profile: DistributorProfile = Field(default_factory=_seed_profile, description="Singleton desk profile")
    counters: Counters = Field(default_factory=Counters, description="Runtime-owned ID allocators")
    trading_partners: Dict[str, TradingPartner] = Field(default_factory=_seed_partners, description="Partners keyed by partner_id")
    licenses: Dict[str, TradingPartnerLicense] = Field(default_factory=_seed_licenses, description="Licenses keyed by license_id")
    products: Dict[str, Product] = Field(default_factory=_seed_products, description="Products keyed by product_id")
    serialized_items: Dict[str, SerializedItem] = Field(default_factory=_seed_items, description="Serialized packages keyed by item_id")
    epcis_events: Dict[str, EpcisEvent] = Field(default_factory=_seed_vr_events, description="Append-only EPCIS ledger keyed by event_id")
    advance_ship_notices: Dict[str, AdvanceShipmentNotice] = Field(default_factory=_seed_asns, description="ASNs keyed by asn_id")
    shipments: Dict[str, Shipment] = Field(default_factory=dict, description="Outbound shipments keyed by shipment_id")
    customer_returns: Dict[str, CustomerReturn] = Field(default_factory=dict, description="Customer returns keyed by return_id")
    investigations: Dict[str, SuspectInvestigation] = Field(default_factory=dict, description="Investigations keyed by investigation_id")
    verification_requests: Dict[str, VerificationRequest] = Field(default_factory=dict, description="Verification requests keyed by request_id")
    illegitimate_notifications: Dict[str, IllegitimateNotification] = Field(default_factory=dict, description="Notifications keyed by notification_id")
    regulator_requests: Dict[str, RegulatorRequest] = Field(default_factory=lambda: _seed_regulator_requests(list(DEFAULT_HOLIDAYS_2026)), description="Regulator requests keyed by request_id")
    annual_licensure_reports: Dict[str, AnnualLicensureReport] = Field(default_factory=dict, description="Annual reports keyed by report_id")


DATABASE_SCHEMA = [
    Facility,
    EpcisEndpoint,
    AnnualReportSummary,
    DistributorProfile,
    TradingPartnerLicense,
    TradingPartner,
    Product,
    SerializedItem,
    ErrorDeclaration,
    QuantityElement,
    EpcisEvent,
    AsnLine,
    AdvanceShipmentNotice,
    ShipmentLine,
    TransactionStatement,
    Shipment,
    ReturnLine,
    CustomerReturn,
    SuspectInvestigation,
    VerificationRequest,
    IllegitimateNotification,
    RequestScope,
    ResponseDocument,
    RegulatorRequest,
    LicenseLine,
    AnnualLicensureReport,
    Counters,
    WholesaleDrugTraceabilityState,
]


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/distributor_profile",
        "/counters",
        "/trading_partners",
        "/licenses",
        "/products",
        "/serialized_items",
        "/epcis_events",
        "/advance_ship_notices",
        "/shipments",
        "/customer_returns",
        "/investigations",
        "/verification_requests",
        "/illegitimate_notifications",
        "/regulator_requests",
        "/annual_licensure_reports",
        "/current_time",
    ],
    "advance": [
        "/trading_partners",
        "/licenses",
        "/serialized_items",
        "/epcis_events",
        "/advance_ship_notices",
        "/shipments",
        "/customer_returns",
        "/investigations",
        "/verification_requests",
        "/illegitimate_notifications",
        "/regulator_requests",
        "/annual_licensure_reports",
        "/counters",
    ],
    "protected": [
        "/distributor_profile/distributor_id",
        "/distributor_profile/legal_name",
        "/distributor_profile/gcp",
        "/distributor_profile/gln",
        "/distributor_profile/dea_number",
        "/distributor_profile/facilities",
        "/distributor_profile/epcis_repository_url",
        "/distributor_profile/epcis_endpoint",
        "/distributor_profile/today",
        "/distributor_profile/holiday_calendar",
    ],
    "collections": {
        "/trading_partners": {"key": "partner_id", "counter": "/counters/partner"},
        "/licenses": {"key": "license_id", "counter": "/counters/license"},
        "/products": {"key": "product_id", "counter": "/counters/product"},
        "/serialized_items": {"key": "item_id", "counter": "/counters/item"},
        "/epcis_events": {"key": "event_id", "counter": "/counters/event"},
        "/advance_ship_notices": {"key": "asn_id", "counter": "/counters/asn"},
        "/shipments": {"key": "shipment_id", "counter": "/counters/shipment"},
        "/customer_returns": {"key": "return_id", "counter": "/counters/customer_return"},
        "/investigations": {"key": "investigation_id", "counter": "/counters/investigation"},
        "/verification_requests": {"key": "request_id", "counter": "/counters/verification_request"},
        "/illegitimate_notifications": {"key": "notification_id", "counter": "/counters/notification"},
        "/regulator_requests": {"key": "request_id", "counter": "/counters/regulator_request"},
        "/annual_licensure_reports": {"key": "report_id", "counter": "/counters/annual_report"},
    },
}

_STATUS_RANKS = {
    "shipments": {"draft": 0, "dispatched": 1, "cancelled": 1},
    "investigations": {"open": 0, "verification_pending": 1, "cleared": 2, "illegitimate": 2},
    "illegitimate_notifications": {"pending": 0, "submitted": 1, "termination_requested": 2, "terminated": 3},
    "verification_requests": {"sent": 0, "responded": 1, "withdrawn": 1, "overdue": 0},
    "advance_ship_notices": {"expected": 0, "received_clean": 1, "received_with_discrepancies": 1, "rejected": 1},
    "annual_licensure_reports": {"draft": 0, "submitted": 1, "updated": 1, "withdrawn": 1},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate a candidate authored state against DSCSA/EPCIS domain invariants.

    Args:
        before: The state mapping before the authoring edit.
        after: The candidate state mapping after the authoring edit.
        mode: Either ``seed`` or ``advance``.

    Returns:
        None. Raises ValueError when the edit violates an invariant.
    """
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring state must be a mapping")
    if mode not in ("seed", "advance"):
        raise ValueError("unknown authoring mode {!r}".format(mode))

    before_events = before.get("epcis_events") or {}
    after_events = after.get("epcis_events") or {}
    for event_id in sorted(before_events):
        if event_id not in after_events:
            raise ValueError("epcis_event {} was removed; the repository is append-only".format(event_id))
        if after_events[event_id] != before_events[event_id]:
            raise ValueError("epcis_event {} was modified; the repository is append-only".format(event_id))

    before_counters = before.get("counters") or {}
    after_counters = after.get("counters") or {}
    for name in sorted(before_counters):
        old = before_counters[name]
        new = after_counters.get(name)
        if isinstance(old, int) and isinstance(new, int) and new < old:
            raise ValueError("counter {} may not decrease".format(name))

    if mode == "advance":
        before_profile = before.get("distributor_profile") or {}
        after_profile = after.get("distributor_profile") or {}
        for field in ("distributor_id", "legal_name", "gcp", "gln", "dea_number"):
            if before_profile.get(field) != after_profile.get(field):
                raise ValueError("distributor identity field {} is immutable".format(field))

    for pointer in sorted(AUTHORING_POLICY["collections"]):
        name = pointer.strip("/")
        key = AUTHORING_POLICY["collections"][pointer]["key"]
        for row_id in sorted((after.get(name) or {})):
            row = (after.get(name) or {})[row_id]
            if isinstance(row, dict) and row.get(key) != row_id:
                raise ValueError(
                    "{}[{}] carries a conflicting identity copy in field {}".format(name, row_id, key)
                )

    partners = after.get("trading_partners") or {}
    products = after.get("products") or {}
    items = after.get("serialized_items") or {}
    investigations = after.get("investigations") or {}
    requests_ = after.get("verification_requests") or {}
    notifications = after.get("illegitimate_notifications") or {}
    returns = after.get("customer_returns") or {}
    shipments = after.get("shipments") or {}
    asns = after.get("advance_ship_notices") or {}
    licenses = after.get("licenses") or {}
    distributor_id = (after.get("distributor_profile") or {}).get("distributor_id")

    for license_id in sorted(licenses):
        owner = licenses[license_id].get("partner_id")
        if owner and owner != distributor_id and owner not in partners:
            raise ValueError("license {} references unknown partner {}".format(license_id, owner))

    for item_id in sorted(items):
        item = items[item_id]
        if item.get("investigation_id") and item["investigation_id"] not in investigations:
            raise ValueError("serialized_item {} references unknown investigation".format(item_id))

    for investigation_id in sorted(investigations):
        row = investigations[investigation_id]
        if row.get("verification_request_id") and row["verification_request_id"] not in requests_:
            raise ValueError("investigation {} references unknown verification request".format(investigation_id))
        if row.get("status") in ("cleared", "illegitimate"):
            if not row.get("concluded_at") or not row.get("records_retention_until"):
                raise ValueError("concluded investigation {} must carry concluded_at and records_retention_until".format(investigation_id))
        if row.get("status") == "illegitimate" and row.get("concluded_at"):
            linked = [n for n in notifications.values() if n.get("investigation_id") == investigation_id]
            if not linked:
                raise ValueError("illegitimate investigation {} must carry a notification".format(investigation_id))

    for request_id in sorted(requests_):
        row = requests_[request_id]
        if row.get("investigation_id") and row["investigation_id"] not in investigations:
            raise ValueError("verification request {} references unknown investigation".format(request_id))
        if row.get("return_id") and row["return_id"] not in returns:
            raise ValueError("verification request {} references unknown return".format(request_id))
        if row.get("status") == "responded" and not row.get("responded_at"):
            raise ValueError("responded verification request {} must carry responded_at".format(request_id))

    for notification_id in sorted(notifications):
        row = notifications[notification_id]
        if row.get("investigation_id") not in investigations:
            raise ValueError("notification {} references unknown investigation".format(notification_id))
        if row.get("status") in ("submitted", "termination_requested", "terminated"):
            parent = investigations[row["investigation_id"]]
            if parent.get("status") != "illegitimate":
                raise ValueError("notification {} requires an illegitimate investigation".format(notification_id))
        if row.get("status") in ("termination_requested", "terminated") and not row.get("termination_requested_at"):
            raise ValueError("notification {} must carry termination_requested_at".format(notification_id))

    for shipment_id in sorted(shipments):
        row = shipments[shipment_id]
        if row.get("consignee_partner_id") and row["consignee_partner_id"] not in partners:
            raise ValueError("shipment {} references unknown consignee".format(shipment_id))
        if row.get("status") == "dispatched" and not row.get("dispatched_at"):
            raise ValueError("dispatched shipment {} must carry dispatched_at".format(shipment_id))

    for asn_id in sorted(asns):
        row = asns[asn_id]
        if row.get("supplier_partner_id") and row["supplier_partner_id"] not in partners:
            raise ValueError("ASN {} references unknown supplier".format(asn_id))
        if row.get("status") != "expected" and not row.get("received_at"):
            raise ValueError("reconciled ASN {} must carry received_at".format(asn_id))

    for return_id in sorted(returns):
        row = returns[return_id]
        if row.get("returning_partner_id") and row["returning_partner_id"] not in partners:
            raise ValueError("return {} references unknown returning partner".format(return_id))

    for name in sorted(_STATUS_RANKS):
        before_rows = before.get(name) or {}
        after_rows = after.get(name) or {}
        ranks = _STATUS_RANKS[name]
        for row_id in sorted(before_rows):
            old = before_rows[row_id].get("status")
            new = (after_rows.get(row_id) or {}).get("status")
            if old in ranks and new in ranks and ranks[new] < ranks[old]:
                raise ValueError("committed status of {} {} cannot revert ({} -> {})".format(name, row_id, old, new))


# ---------------------------------------------------------------------------
# Event construction
# ---------------------------------------------------------------------------
def _construct_event_static(raw: dict, record_time: str) -> EpcisEvent:
    """Build an EpcisEvent from an EPCIS-shaped mapping (no desk state needed)."""
    event_id = raw.get("eventID") or raw.get("event_id") or _hash_event(raw)
    persistent = raw.get("persistentDisposition") or {}
    if not isinstance(persistent, dict):
        persistent = {}
    set_list = persistent.get("set") if isinstance(persistent.get("set"), list) else []
    unset_list = persistent.get("unset") if isinstance(persistent.get("unset"), list) else []
    quantities = []
    raw_quantities = raw.get("quantityList") or []
    if isinstance(raw_quantities, list):
        for element in raw_quantities:
            if isinstance(element, dict):
                try:
                    qty = int(element.get("quantity", 0))
                except (TypeError, ValueError):
                    qty = 0
                quantities.append(
                    QuantityElement(
                        epcClass=_to_str(element.get("epcClass")),
                        quantity=max(qty, 0),
                        uom=_to_str(element.get("uom")),
                    )
                )
    ilmd = raw.get("ilmd")
    if isinstance(ilmd, dict):
        ilmd = {str(k): _to_str(v) for k, v in ilmd.items()}
    else:
        ilmd = None
    error_declaration = None
    raw_error = raw.get("errorDeclaration")
    if isinstance(raw_error, dict):
        corrective = raw_error.get("correctiveEventIDs")
        if not isinstance(corrective, list):
            corrective = []
        error_declaration = ErrorDeclaration(
            declarationTime=_to_str(raw_error.get("declarationTime")),
            reason=_to_str(raw_error.get("reason")),
            correctiveEventIDs=[_to_str(x) for x in corrective],
        )
    return EpcisEvent(
        event_id=_to_str(event_id),
        event_type=_to_str(raw.get("type")),
        action=_to_str(raw.get("action")) if raw.get("action") is not None else None,
        biz_step=_to_str(raw.get("bizStep")) if raw.get("bizStep") is not None else None,
        disposition=_to_str(raw.get("disposition")) if raw.get("disposition") is not None else None,
        persistent_disposition={"set": [_to_str(x) for x in set_list], "unset": [_to_str(x) for x in unset_list]},
        event_time=_to_str(raw.get("eventTime")),
        event_time_zone_offset=_to_str(raw.get("eventTimeZoneOffset")) or "+00:00",
        record_time=record_time,
        epc_list=[_to_str(x) for x in (raw.get("epcList") or []) if isinstance(raw.get("epcList"), list)],
        quantity_list=quantities,
        parent_id=_to_str(raw.get("parentID")) if raw.get("parentID") is not None else None,
        input_epc_list=[_to_str(x) for x in (raw.get("inputEPCList") or []) if isinstance(raw.get("inputEPCList"), list)],
        output_epc_list=[_to_str(x) for x in (raw.get("outputEPCList") or []) if isinstance(raw.get("outputEPCList"), list)],
        read_point={"id": _to_str((raw.get("readPoint") or {}).get("id"))} if isinstance(raw.get("readPoint"), dict) else None,
        biz_location={"id": _to_str((raw.get("bizLocation") or {}).get("id"))} if isinstance(raw.get("bizLocation"), dict) else None,
        source_list=[
            {"type": _to_str(e.get("type")), "source": _to_str(e.get("source"))}
            for e in (raw.get("sourceList") or [])
            if isinstance(e, dict) and isinstance(raw.get("sourceList"), list)
        ],
        destination_list=[
            {"type": _to_str(e.get("type")), "destination": _to_str(e.get("destination"))}
            for e in (raw.get("destinationList") or [])
            if isinstance(e, dict) and isinstance(raw.get("destinationList"), list)
        ],
        ilmd=ilmd,
        biz_transaction_list=[
            {"type": _to_str(e.get("type")), "bizTransaction": _to_str(e.get("bizTransaction"))}
            for e in (raw.get("bizTransactionList") or [])
            if isinstance(e, dict) and isinstance(raw.get("bizTransactionList"), list)
        ],
        sensor_element_list=[
            {str(k): _to_str(v) for k, v in e.items()}
            for e in (raw.get("sensorElementList") or [])
            if isinstance(e, dict) and isinstance(raw.get("sensorElementList"), list)
        ],
        error_declaration=error_declaration,
    )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class WholesaleDrugTraceabilityDesk:
    """Operations desk of a single prescription-drug wholesale distributor."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = WholesaleDrugTraceabilityState(**config)

    # ------------------------------------------------------------------
    # internal helpers (undecorated)
    # ------------------------------------------------------------------
    def _snapshot(self):
        """Capture an independent deep copy of the whole state for atomic rollback."""
        return self.config.model_copy(deep=True)

    def _restore(self, snapshot):
        """Reinstate a previously captured state so a refused call is a perfect no-op."""
        self.config = snapshot

    def _internal_error(self, path: str, exc: Exception) -> dict:
        return _err(
            "InternalException",
            "Request could not be processed",
            500,
            "{}: {}".format(type(exc).__name__, exc),
            path,
        )

    def _now(self) -> datetime:
        parsed = _parse_dt(self.config.current_time)
        if parsed is None:
            return datetime(2026, 9, 15, 12, 0, 0, tzinfo=timezone.utc)
        return parsed

    def _now_iso(self) -> str:
        return _fmt_dt(self._now())

    def _today(self) -> date:
        parsed = _parse_date(self.config.distributor_profile.today)
        if parsed is None:
            return date(2026, 9, 15)
        return parsed

    def _holidays(self) -> List[str]:
        return list(self.config.distributor_profile.holiday_calendar)

    def _next_id(self, key: str, template: str) -> str:
        value = int(getattr(self.config.counters, key))
        setattr(self.config.counters, key, value + 1)
        return template.format(value)

    def _alloc_id(self, counter_key: str, template: str, collection_name: str) -> str:
        """Allocate the next counter-derived id that no existing row already uses.

        Args:
            counter_key: Field name on ``counters`` driving the allocator.
            template: Format string consumed by ``_next_id`` (one replacement field).
            collection_name: State field holding the keyed rows being allocated into.

        Returns:
            A collision-free identifier.
        """
        collection = getattr(self.config, collection_name)
        while True:
            candidate = self._next_id(counter_key, template)
            if candidate not in collection:
                return candidate

    def _owned_glns(self) -> List[str]:
        glns = [self.config.distributor_profile.gln]
        for facility in self.config.distributor_profile.facilities:
            if facility.gln:
                glns.append(facility.gln)
        return glns

    def _default_facility_gln(self) -> str:
        facilities = self.config.distributor_profile.facilities
        if facilities:
            return facilities[0].gln
        return self.config.distributor_profile.gln

    def _licenses_for(self, partner_id: str) -> List[TradingPartnerLicense]:
        return [
            self.config.licenses[lid]
            for lid in sorted(self.config.licenses)
            if self.config.licenses[lid].partner_id == partner_id
        ]

    def _partner_payload(self, partner: TradingPartner) -> dict:
        data = partner.model_dump()
        data["licenses"] = [lic.model_dump() for lic in self._licenses_for(partner.partner_id)]
        return data

    def _authorization_review(self, partner: TradingPartner):
        """Pure re-evaluation of the derived authorized flag against today (no mutation)."""
        today = self._today()
        reasons: List[str] = []
        licenses = self._licenses_for(partner.partner_id)
        if not licenses:
            reasons.append("no license on file")
        for lic in licenses:
            if lic.status != "active":
                reasons.append("license {} status={}".format(lic.license_id, lic.status))
                continue
            expiry = _parse_date(lic.expires_on)
            if expiry is None or expiry < today:
                reasons.append("license {} expired on {}".format(lic.license_id, lic.expires_on))
        if partner.role in FDA_REPORT_ROLES and not partner.fda_annual_report_filed:
            reasons.append("FDA annual report not on file")
        if partner.disciplinary_actions:
            reasons.append("disqualifying disciplinary action on file")
        return (not reasons), "; ".join(reasons)

    def _recompute_authorized(self, partner: TradingPartner):
        """Persist the derived authorized flag; only the verification tool calls this."""
        authorized, reason = self._authorization_review(partner)
        partner.authorized = authorized
        return authorized, reason

    def _find_item(self, identifier) -> Optional[SerializedItem]:
        if not isinstance(identifier, str) or not identifier:
            return None
        if identifier in self.config.serialized_items:
            return self.config.serialized_items[identifier]
        for item_id in sorted(self.config.serialized_items):
            if self.config.serialized_items[item_id].sgtin == identifier:
                return self.config.serialized_items[item_id]
        for item_id in sorted(self.config.serialized_items):
            if self.config.serialized_items[item_id].serial_number == identifier:
                return self.config.serialized_items[item_id]
        return None

    def _item_by_serial_gtin(self, serial: str, gtin14: str) -> Optional[SerializedItem]:
        for item_id in sorted(self.config.serialized_items):
            item = self.config.serialized_items[item_id]
            if item.serial_number == serial and item.gtin14 == gtin14:
                return item
        return None

    def _product_for_gtin(self, gtin14: str) -> Optional[Product]:
        for product_id in sorted(self.config.products):
            if self.config.products[product_id].gtin14 == gtin14:
                return self.config.products[product_id]
        return None

    def _manufacturer_partner(self) -> Optional[TradingPartner]:
        candidates = [
            self.config.trading_partners[pid]
            for pid in sorted(self.config.trading_partners)
            if self.config.trading_partners[pid].role in ("manufacturer", "repackager")
        ]
        if not candidates:
            return None
        authorized = [p for p in candidates if p.authorized]
        if authorized:
            return authorized[0]
        return candidates[0]

    def _emit_event(self, raw: dict) -> str:
        identifier = raw.get("eventID")
        if not identifier:
            identifier = self._next_id("event", "urn:uuid:00000000-0000-4000-8000-{:012d}")
            raw = dict(raw)
            raw["eventID"] = identifier
        event = _construct_event_static(raw, self._now_iso())
        self.config.epcis_events[event.event_id] = event
        if event.error_declaration is not None:
            for epc in event.epc_list:
                item = self._find_item(epc)
                if item is not None:
                    item.status = "error_declared"
                    item.last_event_id = event.event_id
        return event.event_id

    def _validate_event(self, raw: dict) -> EpcisEvent:
        if not isinstance(raw, dict):
            raise _Refusal(_err("ValidationException", "Invalid event", 400, "each event must be a JSON object", "/epcis/capture"))
        event_type = raw.get("type") or raw.get("eventType")
        if event_type not in EVENT_TYPES:
            raise _Refusal(_err("ValidationException", "Invalid event type", 400, "event type {!r} is not an EPCIS 2.0 event type".format(event_type), "/epcis/capture"))
        event_time = raw.get("eventTime")
        if _parse_dt(event_time) is None:
            raise _Refusal(_err("ValidationException", "Invalid eventTime", 400, "eventTime {!r} is not an ISO 8601 timestamp".format(event_time), "/epcis/capture"))
        offset = raw.get("eventTimeZoneOffset")
        if not isinstance(offset, str) or re.match(r"^[+-]\d{2}:\d{2}$", offset) is None:
            raise _Refusal(_err("ValidationException", "Missing eventTimeZoneOffset", 400, "eventTimeZoneOffset is mandatory and must be +/-HH:MM", "/epcis/capture"))
        action = raw.get("action")
        if event_type == "TransformationEvent":
            if action is not None and action not in ACTIONS:
                raise _Refusal(_err("ValidationException", "Invalid action", 400, "action {!r} is not ADD, OBSERVE or DELETE".format(action), "/epcis/capture"))
        elif action not in ACTIONS:
            raise _Refusal(_err("ValidationException", "Invalid action", 400, "action {!r} is not ADD, OBSERVE or DELETE".format(action), "/epcis/capture"))
        for key, label in (("epcList", "epcList"), ("inputEPCList", "inputEPCList"), ("outputEPCList", "outputEPCList")):
            value = raw.get(key)
            if value is not None and not isinstance(value, list):
                raise _Refusal(_err("ValidationException", "Invalid {}".format(label), 400, "{} must be an array".format(label), "/epcis/capture"))
        for key in ("quantityList", "sourceList", "destinationList", "bizTransactionList", "sensorElementList"):
            value = raw.get(key)
            if value is not None and not isinstance(value, list):
                raise _Refusal(_err("ValidationException", "Invalid {}".format(key), 400, "{} must be an array".format(key), "/epcis/capture"))
        ilmd = raw.get("ilmd")
        if ilmd is not None and not isinstance(ilmd, dict):
            raise _Refusal(_err("ValidationException", "Invalid ilmd", 400, "ilmd must be an object", "/epcis/capture"))
        error_declaration = raw.get("errorDeclaration")
        if error_declaration is not None and not isinstance(error_declaration, dict):
            raise _Refusal(_err("ValidationException", "Invalid errorDeclaration", 400, "errorDeclaration must be an object", "/epcis/capture"))
        return _construct_event_static(raw, self._now_iso())

    def _extract_events(self, document) -> List[dict]:
        if isinstance(document, list):
            return list(document)
        if not isinstance(document, dict):
            raise _Refusal(_err("ValidationException", "Invalid EPCIS document", 400, "the body must be an EPCISDocument, a bare event or an array of events", "/epcis/capture"))
        if document.get("type") in EVENT_TYPES:
            return [document]
        body = document.get("epcisBody")
        if isinstance(body, dict):
            if isinstance(body.get("eventList"), list):
                return list(body["eventList"])
            query_results = body.get("queryResults")
            if isinstance(query_results, dict):
                results_body = query_results.get("resultsBody")
                if isinstance(results_body, dict) and isinstance(results_body.get("eventList"), list):
                    return list(results_body["eventList"])
        if isinstance(document.get("eventList"), list):
            return list(document["eventList"])
        raise _Refusal(_err("ValidationException", "Invalid EPCIS document", 400, "no eventList found in the supplied document", "/epcis/capture"))

    def _capture(self, raw_events: List[dict]) -> dict:
        if not raw_events:
            raise _Refusal(_err("ValidationException", "Empty capture document", 400, "at least one event is required", "/epcis/capture"))
        owned = set(self._owned_glns())
        for raw in raw_events:
            if not isinstance(raw, dict):
                continue
            location = raw.get("bizLocation")
            if isinstance(location, dict) and location.get("id"):
                if str(location["id"]) not in owned:
                    raise _Refusal(
                        _err(
                            "SecurityException",
                            "bizLocation not owned by the desk",
                            401,
                            "bizLocation {} is not a Meridian facility GLN".format(location["id"]),
                            "/epcis/capture",
                        )
                    )
        errors: List[str] = []
        events: List[EpcisEvent] = []
        for index, raw in enumerate(raw_events):
            try:
                events.append(self._validate_event(raw))
            except _Refusal as refusal:
                errors.append("event[{}]: {}".format(index, refusal.envelope.get("detail", "invalid event")))
        if errors:
            envelope = _err(
                "ValidationException",
                "Event validation failed",
                400,
                "{} of {} events failed GS1 EPCIS 2.0 validation".format(len(errors), len(raw_events)),
                "/epcis/capture",
            )
            envelope["errors"] = errors
            raise _Refusal(envelope)
        captured = 0
        for event in events:
            if event.event_id in self.config.epcis_events:
                continue
            self.config.epcis_events[event.event_id] = event
            captured += 1
            if event.error_declaration is not None:
                for epc in event.epc_list:
                    item = self._find_item(epc)
                    if item is not None:
                        item.status = "error_declared"
                        item.last_event_id = event.event_id
        if captured:
            job_id = self._next_id("capture_job", "{:024x}")
        else:
            job_id = "{:024x}".format(self.config.counters.capture_job)
        return {
            "captureJobId": job_id,
            "status": "success",
            "eventCount": len(events),
            "capturedCount": captured,
            "errors": [],
        }

    def _new_investigation(self, case_type, product_id, gtin14, serials, trigger, quarantine_gln,
                           opened_at, items, source_notes=None, investigation_id=None):
        if investigation_id is None:
            investigation_id = self._alloc_id(
                "investigation", "INV-{}-{{:04d}}".format(self._today().year), "investigations"
            )
        investigation = SuspectInvestigation(
            investigation_id=investigation_id,
            case_type=case_type,
            trigger=trigger,
            product_id=product_id,
            gtin14=gtin14,
            serials=list(serials),
            quarantine_gln=quarantine_gln,
            status="open",
            opened_at=opened_at,
            verification_request_id=None,
            finding_notes=source_notes,
            concluded_at=None,
            records_retention_until=None,
        )
        self.config.investigations[investigation_id] = investigation
        for item in items:
            item.status = "quarantined"
            item.investigation_id = investigation_id
            item.location_gln = quarantine_gln
        if items:
            event_id = self._emit_event(
                {
                    "type": "ObjectEvent",
                    "eventTime": opened_at,
                    "eventTimeZoneOffset": _offset_of(opened_at),
                    "action": "OBSERVE",
                    "bizStep": "urn:epcglobal:cbv:bizstep:inspecting",
                    "disposition": "urn:epcglobal:cbv:disp:non_conformant",
                    "epcList": [item.sgtin for item in items],
                    "readPoint": {"id": quarantine_gln},
                    "bizLocation": {"id": quarantine_gln},
                    "bizTransactionList": [{"type": "inv", "bizTransaction": investigation_id}],
                }
            )
            for item in items:
                item.last_event_id = event_id
        return investigation

    def _make_verification_request(self, counterparty_partner_id, item, requested_at,
                                   investigation_id=None, return_id=None, direction="outbound"):
        product = self._product_for_gtin(item.gtin14)
        request_id = self._alloc_id(
            "verification_request", "VR-{}-{{:04d}}".format(self._today().year), "verification_requests"
        )
        start = _parse_dt(requested_at) or self._now()
        request = VerificationRequest(
            request_id=request_id,
            investigation_id=investigation_id,
            return_id=return_id,
            direction=direction,
            counterparty_partner_id=counterparty_partner_id,
            sgtin=item.sgtin,
            ndc_11=product.ndc_11 if product else "",
            serial_number=item.serial_number,
            lot_number=item.lot_number,
            expiration_date=item.expiration_date,
            requested_at=_fmt_dt(start),
            response_due_at=_fmt_dt(start + timedelta(hours=24)),
            responded_at=None,
            response=None,
            status="sent",
            linked_investigation_id=None,
        )
        self.config.verification_requests[request_id] = request
        return request

    def _ensure_item(self, gtin14, serial, lot_number, expiration_date, created_at):
        existing = self._item_by_serial_gtin(serial, gtin14)
        if existing is not None:
            if not existing.lot_number and lot_number:
                existing.lot_number = lot_number
            if not existing.expiration_date and expiration_date:
                existing.expiration_date = expiration_date
            return existing
        gcp_len = len(self.config.distributor_profile.gcp) or 7
        item = SerializedItem(
            item_id=self._next_id("item", "ITM-{:06d}"),
            sgtin=_sgtin_from_gtin14(gtin14, serial, gcp_len),
            gtin14=gtin14,
            serial_number=serial,
            lot_number=lot_number,
            expiration_date=expiration_date,
            status="in_transit",
            location_gln=None,
            custody_partner_id=None,
            last_event_id=None,
            persistent_dispositions=[],
            investigation_id=None,
            retained_sample=False,
            created_at=created_at,
        )
        self.config.serialized_items[item.item_id] = item
        return item

    def _regulator_due(self, received_at: str) -> str:
        start = _parse_dt(received_at) or self._now()
        due = _add_business_days(start, 1, self._holidays())
        cap = start + timedelta(hours=48)
        if due > cap:
            due = cap
        return _fmt_dt(due)

    def _deadline_status(self, due, met, now) -> str:
        if met:
            return "met"
        if due is None:
            return "open"
        if now > due:
            return "overdue"
        if (due - now) <= timedelta(hours=24):
            return "due_soon"
        return "open"

    def _compose_deadlines(self) -> List[dict]:
        now = self._now()
        today = self._today()
        rows: List[dict] = []

        for request_id in sorted(self.config.verification_requests):
            request = self.config.verification_requests[request_id]
            due = _parse_dt(request.response_due_at)
            answered = _parse_dt(request.responded_at) if request.responded_at else None
            met = request.status in ("responded", "withdrawn") and (answered is None or (due is not None and answered <= due))
            rows.append(
                {
                    "deadline_id": "DL-{}".format(request_id),
                    "type": "verification_response_due" if request.direction == "outbound" else "inbound_verification_response_due",
                    "subject_type": "verification_request",
                    "subject_id": request_id,
                    "due_at": request.response_due_at,
                    "status": self._deadline_status(due, met, now),
                    "basis_citation": CITATION_VERIFICATION,
                }
            )
            if request.response == "illegitimate_belief" and answered is not None:
                belief_due = answered + timedelta(hours=24)
                linked = request.linked_investigation_id or request.investigation_id
                notification = None
                for notification_id in sorted(self.config.illegitimate_notifications):
                    candidate = self.config.illegitimate_notifications[notification_id]
                    if linked and candidate.investigation_id == linked:
                        notification = candidate
                        break
                belief_met = notification is not None and notification.fda_submission is not None
                rows.append(
                    {
                        "deadline_id": "DL-NOT-{}".format(request_id),
                        "type": "illegitimate_fda_notification_due",
                        "subject_type": "verification_request",
                        "subject_id": request_id,
                        "due_at": _fmt_dt(belief_due),
                        "status": self._deadline_status(belief_due, belief_met, now),
                        "basis_citation": CITATION_NOTIFICATION,
                    }
                )

        for notification_id in sorted(self.config.illegitimate_notifications):
            notification = self.config.illegitimate_notifications[notification_id]
            submitted = _parse_dt((notification.fda_submission or {}).get("submitted_at"))
            fda_due = _parse_dt(notification.fda_notification_due_at)
            partner_due = _parse_dt(notification.partner_notification_due_at)
            fda_met = submitted is not None and fda_due is not None and submitted <= fda_due
            partners_met = bool(notification.partners_notified) and partner_due is not None
            if partners_met:
                first = _parse_dt(notification.partners_notified[0].get("notified_at"))
                partners_met = first is not None and first <= partner_due
            rows.append(
                {
                    "deadline_id": "DL-FDA-{}".format(notification_id),
                    "type": "illegitimate_fda_notification_due",
                    "subject_type": "illegitimate_notification",
                    "subject_id": notification_id,
                    "due_at": notification.fda_notification_due_at,
                    "status": self._deadline_status(fda_due, fda_met, now),
                    "basis_citation": CITATION_NOTIFICATION,
                }
            )
            rows.append(
                {
                    "deadline_id": "DL-PTR-{}".format(notification_id),
                    "type": "illegitimate_partner_notification_due",
                    "subject_type": "illegitimate_notification",
                    "subject_id": notification_id,
                    "due_at": notification.partner_notification_due_at,
                    "status": self._deadline_status(partner_due, partners_met, now),
                    "basis_citation": CITATION_NOTIFICATION,
                }
            )

        for request_id in sorted(self.config.regulator_requests):
            request = self.config.regulator_requests[request_id]
            due = _parse_dt(request.due_at)
            answered = _parse_dt(request.responded_at) if request.responded_at else None
            met = answered is not None and due is not None and answered <= due
            rows.append(
                {
                    "deadline_id": "DL-{}".format(request_id),
                    "type": "regulator_request_due",
                    "subject_type": "regulator_request",
                    "subject_id": request_id,
                    "due_at": request.due_at,
                    "status": self._deadline_status(due, met, now),
                    "basis_citation": CITATION_REGULATOR,
                }
            )

        for license_id in sorted(self.config.licenses):
            license_row = self.config.licenses[license_id]
            expiry = _parse_date(license_row.expires_on)
            if expiry is None:
                continue
            if expiry < today:
                status = "overdue"
            elif (expiry - today).days <= 30:
                status = "due_soon"
            else:
                status = "open"
            rows.append(
                {
                    "deadline_id": "DL-{}".format(license_id),
                    "type": "license_expiry",
                    "subject_type": "trading_partner_license",
                    "subject_id": license_id,
                    "due_at": license_row.expires_on,
                    "status": status,
                    "basis_citation": CITATION_LICENSE,
                }
            )

        year = today.year
        if today > date(year, 3, 31):
            year += 1
        window_closes = date(year, 3, 31)
        filed = [
            report
            for report in self.config.annual_licensure_reports.values()
            if report.reporting_year == year and report.status in ("submitted", "updated")
        ]
        last_summary = self.config.distributor_profile.annual_report_last_submitted
        if last_summary is not None and last_summary.reporting_year == year:
            filed = filed + [last_summary]
        rows.append(
            {
                "deadline_id": "DL-ALR-{}".format(year),
                "type": "annual_licensure_report_window",
                "subject_type": "annual_licensure_report",
                "subject_id": "ALR-{}".format(year),
                "due_at": window_closes.isoformat(),
                "status": self._deadline_status(
                    datetime(window_closes.year, window_closes.month, window_closes.day, 23, 59, 59, tzinfo=timezone.utc),
                    bool(filed),
                    now,
                ),
                "basis_citation": CITATION_ANNUAL,
            }
        )

        for return_id in sorted(self.config.customer_returns):
            row = self.config.customer_returns[return_id]
            if row.status not in ("received", "verification_pending"):
                continue
            if not any(line.saleable for line in row.lines):
                continue
            received = _parse_dt(row.received_at) or now
            due = received + timedelta(hours=24)
            rows.append(
                {
                    "deadline_id": "DL-VRET-{}".format(return_id),
                    "type": "saleable_return_verification_due",
                    "subject_type": "customer_return",
                    "subject_id": return_id,
                    "due_at": _fmt_dt(due),
                    "status": self._deadline_status(due, False, now),
                    "basis_citation": CITATION_SALEABLE_RETURN,
                }
            )

        for investigation_id in sorted(self.config.investigations):
            row = self.config.investigations[investigation_id]
            retention = _parse_date(row.records_retention_until) if row.records_retention_until else None
            if retention is None:
                continue
            rows.append(
                {
                    "deadline_id": "DL-RET-{}".format(investigation_id[4:]) if investigation_id.startswith("INV-") else "DL-RET-{}".format(investigation_id),
                    "type": "record_retention_expiry",
                    "subject_type": "suspect_investigation",
                    "subject_id": investigation_id,
                    "due_at": retention.isoformat(),
                    "status": "open" if retention >= today else "overdue",
                    "basis_citation": CITATION_RETENTION,
                }
            )

        return sorted(rows, key=lambda item: (str(item["due_at"]), item["deadline_id"]))

    # ------------------------------------------------------------------
    # Profile & reference
    # ------------------------------------------------------------------
    @tool
    def get_distributor_profile(self) -> dict:
        """Read the singleton desk profile: identity, facilities, own licenses, EPCIS endpoint and today.

        Returns:
            Dictionary with the distributor profile document including nested facilities and licenses.
        """
        profile = self.config.distributor_profile
        data = profile.model_dump()
        data["licenses"] = [lic.model_dump() for lic in self._licenses_for(profile.distributor_id)]
        return data

    # ------------------------------------------------------------------
    # Authorized trading partners
    # ------------------------------------------------------------------
    @tool
    def list_trading_partners(self, role: Optional[str] = None, authorized: Optional[bool] = None,
                              state: Optional[str] = None, q: Optional[str] = None,
                              limit: int = 50, offset: int = 0) -> dict:
        """List trading partners with their derived authorization flag.

        Args:
            role: Restrict to one partner role.
            authorized: Restrict to authorized (true) or unauthorized (false) partners.
            state: Two-letter facility_state filter.
            q: Free-text match over name, partner_id and gln.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with partners, total, limit and offset, or a ValidationException envelope.
        """
        try:
            if role is not None and role not in ROLES:
                raise _Refusal(_err("ValidationException", "Unknown partner role", 400,
                                    "role must be one of {}".format(", ".join(ROLES)), "/trading-partners"))
            if authorized is not None and not isinstance(authorized, bool):
                raise _Refusal(_err("ValidationException", "Invalid authorized filter", 400,
                                    "authorized must be a boolean when provided", "/trading-partners"))
            if state is not None and (not isinstance(state, str) or len(state) != 2 or not state.isalpha()):
                raise _Refusal(_err("ValidationException", "Unknown facility state", 400,
                                    "state must be a two-letter state code", "/trading-partners"))
            if q is not None and not isinstance(q, str):
                raise _Refusal(_err("ValidationException", "Invalid q", 400,
                                    "q must be a string", "/trading-partners"))
            if not _is_valid_paging(limit, offset):
                raise _Refusal(_err("ValidationException", "Invalid paging", 400,
                                    "limit and offset must be non-negative integers", "/trading-partners"))
            needle = q.lower() if isinstance(q, str) else None
            rows = []
            for partner_id in sorted(self.config.trading_partners):
                partner = self.config.trading_partners[partner_id]
                if role is not None and partner.role != role:
                    continue
                if authorized is not None and bool(partner.authorized) != bool(authorized):
                    continue
                if state is not None and partner.facility_state.upper() != state.upper():
                    continue
                if needle:
                    haystack = " ".join([partner.name, partner.partner_id, partner.gln]).lower()
                    if needle not in haystack:
                        continue
                rows.append(self._partner_payload(partner))
            page, total = _page(rows, limit, offset)
            return {"partners": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def register_trading_partner(self, name: Optional[str] = None, role: Optional[str] = None,
                                 gln: Optional[str] = None, facility_state: Optional[str] = None,
                                 dea_number: Optional[str] = None, licenses: Optional[list] = None,
                                 exempt_small_dispenser: bool = False, notes: Optional[str] = None) -> dict:
        """Register a counterparty record so it can later be verified and used in transactions.

        Args:
            name: Legal name of the partner.
            role: manufacturer | repackager | wholesale_distributor | third_party_logistics_provider | dispenser | returns_processor.
            gln: GS1 Location Number in urn:epc:id:sgln: form.
            facility_state: Two-letter state of the facility.
            dea_number: DEA registration, required for controlled substances.
            licenses: Initial [{state, license_type, license_number, issued_on, expires_on, status}] rows.
            exempt_small_dispenser: Small-business-dispenser exemption flag.
            notes: Free-text note.

        Returns:
            Dictionary with the created partner, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            if not _is_nonempty_str(name):
                raise _Refusal(_err("ValidationException", "Missing partner name", 400,
                                    "name is required", "/trading-partners"))
            if role not in ROLES:
                raise _Refusal(_err("ValidationException", "Unknown partner role", 400,
                                    "role must be one of {}".format(", ".join(ROLES)), "/trading-partners"))
            if not isinstance(gln, str) or re.match(r"^urn:epc:id:sgln:\d{4,12}\.\d+\.\d+$", gln) is None:
                raise _Refusal(_err("ValidationException", "Invalid GLN", 400,
                                    "gln must be a urn:epc:id:sgln: identifier", "/trading-partners"))
            if not isinstance(facility_state, str) or len(facility_state) != 2 or not facility_state.isalpha():
                raise _Refusal(_err("ValidationException", "Invalid facility state", 400,
                                    "facility_state must be a two-letter state code", "/trading-partners"))
            if not _is_optional_str(dea_number):
                raise _Refusal(_err("ValidationException", "Invalid dea_number", 400,
                                    "dea_number must be a string when provided", "/trading-partners"))
            if not _is_optional_str(notes):
                raise _Refusal(_err("ValidationException", "Invalid notes", 400,
                                    "notes must be a string when provided", "/trading-partners"))
            if not isinstance(exempt_small_dispenser, bool):
                raise _Refusal(_err("ValidationException", "Invalid exempt_small_dispenser", 400,
                                    "exempt_small_dispenser must be a boolean", "/trading-partners"))
            for partner_id in sorted(self.config.trading_partners):
                if self.config.trading_partners[partner_id].gln == gln:
                    raise _Refusal(_err("ValidationException", "Duplicate GLN", 409,
                                        "GLN {} is already registered to {}".format(gln, partner_id),
                                        "/trading-partners"))
            prepared_licenses = []
            if licenses is not None:
                if not isinstance(licenses, list):
                    raise _Refusal(_err("ValidationException", "Invalid licenses", 400,
                                        "licenses must be an array", "/trading-partners"))
                for index, entry in enumerate(licenses):
                    if not isinstance(entry, dict):
                        raise _Refusal(_err("ValidationException", "Invalid license entry", 400,
                                            "licenses[{}] must be an object".format(index), "/trading-partners"))
                    for field in ("state", "license_type", "license_number", "issued_on", "expires_on"):
                        if not _is_nonempty_str(entry.get(field)):
                            raise _Refusal(_err("ValidationException", "Invalid license entry", 400,
                                                "licenses[{}].{} is required".format(index, field), "/trading-partners"))
                    if len(entry["state"]) != 2 or not entry["state"].isalpha():
                        raise _Refusal(_err("ValidationException", "Invalid license state", 400,
                                            "licenses[{}].state must be a two-letter code".format(index), "/trading-partners"))
                    if entry["license_type"] not in LICENSE_TYPES:
                        raise _Refusal(_err("ValidationException", "Unknown license type", 400,
                                            "licenses[{}].license_type must be one of {}".format(index, ", ".join(LICENSE_TYPES)),
                                            "/trading-partners"))
                    if _parse_date(entry["issued_on"]) is None or _parse_date(entry["expires_on"]) is None:
                        raise _Refusal(_err("ValidationException", "Invalid license dates", 400,
                                            "licenses[{}] issued_on/expires_on must be ISO dates".format(index), "/trading-partners"))
                    status = entry.get("status") or "unverified"
                    if status not in LICENSE_STATUSES:
                        raise _Refusal(_err("ValidationException", "Unknown license status", 400,
                                            "licenses[{}].status must be one of {}".format(index, ", ".join(LICENSE_STATUSES)),
                                            "/trading-partners"))
                    prepared_licenses.append(
                        {
                            "state": entry["state"].upper(),
                            "license_type": entry["license_type"],
                            "license_number": entry["license_number"],
                            "issued_on": entry["issued_on"],
                            "expires_on": entry["expires_on"],
                            "status": status,
                        }
                    )
            suffix = role[:3].upper()
            partner_id = self._alloc_id("partner", "TP-{}-{{:06d}}".format(suffix), "trading_partners")
            partner = TradingPartner(
                partner_id=partner_id,
                name=name.strip(),
                role=role,
                gln=gln,
                dea_number=dea_number,
                facility_state=facility_state.upper(),
                fda_annual_report_filed=False,
                fda_report_verified_at=None,
                disciplinary_actions=[],
                authorized=False,
                authorization_checked_at=self._now_iso(),
                exempt_small_dispenser=bool(exempt_small_dispenser),
                notes=notes,
            )
            self.config.trading_partners[partner_id] = partner
            for entry in prepared_licenses:
                license_id = self._alloc_id("license", "LIC-{}-{{:06d}}".format(entry["state"]), "licenses")
                self.config.licenses[license_id] = TradingPartnerLicense(
                    license_id=license_id,
                    partner_id=partner_id,
                    state=entry["state"],
                    license_type=entry["license_type"],
                    license_number=entry["license_number"],
                    issued_on=entry["issued_on"],
                    expires_on=entry["expires_on"],
                    status=entry["status"],
                    verification_source=None,
                    verified_at=None,
                )
            return self._partner_payload(partner)
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/trading-partners", exc)

    @tool
    def verify_trading_partner_authorization(self, partner_id: Optional[str] = None,
                                             verification_source: Optional[str] = None,
                                             license_checks: Optional[list] = None,
                                             fda_report_filed: Optional[bool] = None) -> dict:
        """Record an authorization audit check and recompute the partner's derived authorized flag.

        Args:
            partner_id: Partner to verify, from list_trading_partners.
            verification_source: state_board_lookup | fda_reporting_database | partner_attestation.
            license_checks: [{license_id, state_lookup_status, expires_on?}] captured from the source.
            fda_report_filed: Whether the FDA annual licensure report is on file (WDD/3PL only).

        Returns:
            Dictionary with the recomputed authorization, licenses and deadlines, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            partner = self.config.trading_partners.get(partner_id) if isinstance(partner_id, str) else None
            if partner is None:
                raise _Refusal(_err("NoSuchPartnerException", "Unknown trading partner", 404,
                                    "{} does not exist".format(partner_id),
                                    "/trading-partners/{}/authorization".format(partner_id)))
            if verification_source not in VERIFICATION_SOURCES:
                raise _Refusal(_err("ValidationException", "Unknown verification source", 400,
                                    "verification_source must be one of {}".format(", ".join(VERIFICATION_SOURCES)),
                                    "/trading-partners/{}/authorization".format(partner_id)))
            if not isinstance(license_checks, list) or not license_checks:
                raise _Refusal(_err("ValidationException", "Missing license checks", 400,
                                    "license_checks must be a non-empty array",
                                    "/trading-partners/{}/authorization".format(partner_id)))
            prepared = []
            for index, check in enumerate(license_checks):
                if not isinstance(check, dict):
                    raise _Refusal(_err("ValidationException", "Invalid license check", 400,
                                        "license_checks[{}] must be an object".format(index),
                                        "/trading-partners/{}/authorization".format(partner_id)))
                license_id = check.get("license_id")
                license_row = self.config.licenses.get(license_id) if isinstance(license_id, str) else None
                if license_row is None or license_row.partner_id != partner_id:
                    raise _Refusal(_err("ValidationException", "Unknown license", 400,
                                        "license_checks[{}].license_id {} is not held by {}".format(index, license_id, partner_id),
                                        "/trading-partners/{}/authorization".format(partner_id)))
                lookup = check.get("state_lookup_status")
                if lookup not in LICENSE_STATUSES:
                    raise _Refusal(_err("ValidationException", "Unknown license status", 400,
                                        "license_checks[{}].state_lookup_status must be one of {}".format(index, ", ".join(LICENSE_STATUSES)),
                                        "/trading-partners/{}/authorization".format(partner_id)))
                expires_on = check.get("expires_on")
                if expires_on is not None and _parse_date(expires_on) is None:
                    raise _Refusal(_err("ValidationException", "Invalid expiry", 400,
                                        "license_checks[{}].expires_on must be an ISO date".format(index),
                                        "/trading-partners/{}/authorization".format(partner_id)))
                prepared.append((license_row, lookup, expires_on))
            if fda_report_filed is not None and not isinstance(fda_report_filed, bool):
                raise _Refusal(_err("ValidationException", "Invalid fda_report_filed", 400,
                                    "fda_report_filed must be a boolean",
                                    "/trading-partners/{}/authorization".format(partner_id)))
            checked_at = self._now_iso()
            for license_row, lookup, expires_on in prepared:
                license_row.status = lookup
                license_row.verification_source = verification_source
                license_row.verified_at = checked_at
                if expires_on is not None:
                    license_row.expires_on = expires_on
            if fda_report_filed is not None:
                partner.fda_annual_report_filed = bool(fda_report_filed)
                partner.fda_report_verified_at = checked_at
            partner.authorization_checked_at = checked_at
            is_authorized, reason = self._recompute_authorized(partner)
            today = self._today()
            deadlines_created = []
            for license_row in self._licenses_for(partner_id):
                expiry = _parse_date(license_row.expires_on)
                if expiry is not None and expiry >= today:
                    deadlines_created.append(
                        {
                            "type": "license_expiry",
                            "subject_id": license_row.license_id,
                            "due_at": license_row.expires_on,
                            "basis_citation": CITATION_LICENSE,
                        }
                    )
            return {
                "partner_id": partner_id,
                "authorized": is_authorized,
                "authorization_checked_at": checked_at,
                "licenses": [lic.model_dump() for lic in self._licenses_for(partner_id)],
                "deadlines_created": deadlines_created,
                "reason": reason,
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/trading-partners/authorization", exc)

    # ------------------------------------------------------------------
    # Products & serialized inventory
    # ------------------------------------------------------------------
    @tool
    def list_products(self, brand_name: Optional[str] = None, labeler: Optional[str] = None,
                      ndc_prefix: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List product master records with their derived NDC-11 and GTIN-14.

        Args:
            brand_name: Brand-name filter.
            labeler: Labeler filter.
            ndc_prefix: Leading digits matched against ndc_10 and ndc_11.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with products, total, limit and offset.
        """
        try:
            if not _is_valid_paging(limit, offset):
                raise _Refusal(_err("ValidationException", "Invalid paging", 400,
                                    "limit and offset must be non-negative integers", "/products"))
            for filter_name, filter_value in (("brand_name", brand_name), ("labeler", labeler),
                                              ("ndc_prefix", ndc_prefix)):
                if filter_value is not None and not isinstance(filter_value, str):
                    raise _Refusal(_err("ValidationException", "Invalid {}".format(filter_name), 400,
                                        "{} must be a string when provided".format(filter_name), "/products"))
            rows = []
            for product_id in sorted(self.config.products):
                product = self.config.products[product_id]
                if isinstance(brand_name, str) and brand_name.lower() not in product.brand_name.lower():
                    continue
                if isinstance(labeler, str) and labeler.lower() not in product.labeler.lower():
                    continue
                if isinstance(ndc_prefix, str) and ndc_prefix:
                    compact = product.ndc_10.replace("-", "")
                    if not (product.ndc_11.startswith(ndc_prefix) or product.ndc_10.startswith(ndc_prefix)
                            or compact.startswith(ndc_prefix)):
                        continue
                rows.append(product.model_dump())
            page, total = _page(rows, limit, offset)
            return {"products": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def register_product(self, ndc_10: Optional[str] = None, labeler: Optional[str] = None,
                         brand_name: Optional[str] = None, strength: Optional[str] = None,
                         dosage_form: Optional[str] = None, package_description: Optional[str] = None,
                         is_homogeneous_case: bool = False, product_identifier_required: bool = True,
                         exemption_reference: Optional[str] = None, is_controlled_substance: bool = False) -> dict:
        """Register a drug package configuration and derive its NDC-11 and GTIN-14.

        Args:
            ndc_10: Labeler-product-package as printed (4-4-2, 5-3-2 or 5-4-1).
            labeler: Labeler name.
            brand_name: Brand name.
            strength: Strength, e.g. 100 mg/mL.
            dosage_form: Dosage form.
            package_description: Package description.
            is_homogeneous_case: Case-level identifier rule flag.
            product_identifier_required: False only under a recorded waiver/exception/exemption.
            exemption_reference: Reference of the waiver/exception/exemption.
            is_controlled_substance: Requires DEA numbers on both sides.

        Returns:
            Dictionary with the created product, or a ValidationException envelope.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(ndc_10, str) or re.match(r"^\d{4,5}-\d{3,4}-\d{1,2}$", ndc_10) is None:
                raise _Refusal(_err("ValidationException", "Invalid NDC", 400,
                                    "{} is not one of the allowed printed NDC segmentations 4-4-2, 5-3-2 or 5-4-1".format(ndc_10),
                                    "/products"))
            ndc_11 = _ndc10_to_ndc11(ndc_10)
            if ndc_11 is None:
                raise _Refusal(_err("ValidationException", "Invalid NDC segmentation", 400,
                                    "{} is not one of the allowed printed NDC segmentations 4-4-2, 5-3-2 or 5-4-1".format(ndc_10),
                                    "/products"))
            if not _is_nonempty_str(labeler):
                raise _Refusal(_err("ValidationException", "Missing labeler", 400, "labeler is required", "/products"))
            if not _is_nonempty_str(brand_name):
                raise _Refusal(_err("ValidationException", "Missing brand name", 400, "brand_name is required", "/products"))
            for field_name, value in (("strength", strength), ("dosage_form", dosage_form),
                                      ("package_description", package_description)):
                if not isinstance(value, str):
                    raise _Refusal(_err("ValidationException", "Invalid {}".format(field_name), 400,
                                        "{} must be a string".format(field_name), "/products"))
            if not isinstance(is_homogeneous_case, bool) or not isinstance(product_identifier_required, bool) \
                    or not isinstance(is_controlled_substance, bool):
                raise _Refusal(_err("ValidationException", "Invalid boolean flag", 400,
                                    "is_homogeneous_case, product_identifier_required and is_controlled_substance must be booleans",
                                    "/products"))
            if not _is_optional_str(exemption_reference):
                raise _Refusal(_err("ValidationException", "Invalid exemption_reference", 400,
                                    "exemption_reference must be a string when provided", "/products"))
            if product_identifier_required is False and not _is_nonempty_str(exemption_reference):
                raise _Refusal(_err("ValidationException", "Missing exemption reference", 400,
                                    "exemption_reference is required when product_identifier_required is false",
                                    "/products"))
            gtin14 = _gtin14_from_ndc11(ndc_11)
            for existing_id in sorted(self.config.products):
                existing = self.config.products[existing_id]
                if existing.gtin14 == gtin14 or existing.ndc_10 == ndc_10:
                    raise _Refusal(_err("ValidationException", "Duplicate product", 409,
                                        "GTIN-14 {} / NDC {} is already registered to {}".format(gtin14, ndc_10, existing_id),
                                        "/products"))
            product_id = self._alloc_id("product", "PRD-{:04d}", "products")
            product = Product(
                product_id=product_id,
                ndc_10=ndc_10,
                ndc_11=ndc_11,
                gtin14=gtin14,
                labeler=labeler,
                brand_name=brand_name,
                strength=strength,
                dosage_form=dosage_form,
                package_description=package_description,
                is_homogeneous_case=bool(is_homogeneous_case),
                product_identifier_required=bool(product_identifier_required),
                exemption_reference=exemption_reference,
                is_controlled_substance=bool(is_controlled_substance),
            )
            self.config.products[product_id] = product
            return product.model_dump()
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/products", exc)

    @tool
    def list_serialized_items(self, gtin14: Optional[str] = None, lot_number: Optional[str] = None,
                              serial_number: Optional[str] = None, status: Optional[str] = None,
                              location_gln: Optional[str] = None, expires_before: Optional[str] = None,
                              limit: int = 100, offset: int = 0) -> dict:
        """Search serialized packages by product, lot, status, location or expiry.

        Args:
            gtin14: GTIN-14 filter.
            lot_number: Lot filter.
            serial_number: Serial filter.
            status: Lifecycle status filter.
            location_gln: Current holding GLN filter.
            expires_before: ISO date; returns items expiring strictly before it.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with items, total, limit and offset, or a ValidationException envelope.
        """
        try:
            if status is not None and status not in ITEM_STATUSES:
                raise _Refusal(_err("ValidationException", "Unknown item status", 400,
                                    "status {!r} is not a serialized_item status".format(status), "/serialized-items"))
            for filter_name, filter_value in (("gtin14", gtin14), ("lot_number", lot_number),
                                              ("serial_number", serial_number), ("location_gln", location_gln)):
                if filter_value is not None and not isinstance(filter_value, str):
                    raise _Refusal(_err("ValidationException", "Invalid {}".format(filter_name), 400,
                                        "{} must be a string when provided".format(filter_name),
                                        "/serialized-items"))
            if not _is_valid_paging(limit, offset):
                raise _Refusal(_err("ValidationException", "Invalid paging", 400,
                                    "limit and offset must be non-negative integers", "/serialized-items"))
            cutoff = _parse_date(expires_before) if isinstance(expires_before, str) else None
            if isinstance(expires_before, str) and cutoff is None:
                raise _Refusal(_err("ValidationException", "Invalid expires_before", 400,
                                    "expires_before must be an ISO date", "/serialized-items"))
            rows = []
            for item_id in sorted(self.config.serialized_items):
                item = self.config.serialized_items[item_id]
                if gtin14 is not None and item.gtin14 != gtin14:
                    continue
                if lot_number is not None and item.lot_number != lot_number:
                    continue
                if serial_number is not None and item.serial_number != serial_number:
                    continue
                if status is not None and item.status != status:
                    continue
                if location_gln is not None and item.location_gln != location_gln:
                    continue
                if cutoff is not None:
                    expiry = _parse_date(item.expiration_date)
                    if expiry is None or not expiry < cutoff:
                        continue
                rows.append(item.model_dump())
            page, total = _page(rows, limit, offset)
            return {"items": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def get_serialized_item(self, item_id: Optional[str] = None, sgtin: Optional[str] = None) -> dict:
        """Inspect one package: current status, persistent dispositions and full EPCIS history.

        Args:
            item_id: Internal item id.
            sgtin: Instance EPC URN.

        Returns:
            Dictionary with the item and its events newest-first, or a refusal envelope.
        """
        try:
            if (item_id is None) == (sgtin is None):
                raise _Refusal(_err("ValidationException", "Ambiguous item lookup", 400,
                                    "provide exactly one of item_id or sgtin", "/serialized-items"))
            item = None
            if item_id is not None:
                if isinstance(item_id, str):
                    item = self.config.serialized_items.get(item_id)
            else:
                item = self._find_item(sgtin)
            if item is None:
                identifier = item_id if item_id is not None else sgtin
                raise _Refusal(_err("NoSuchEventException", "Serialized item not found", 404,
                                    "No serialized item matches {}".format(identifier), "/serialized-items"))
            data = item.model_dump()
            events = [
                self.config.epcis_events[event_id].model_dump()
                for event_id in sorted(self.config.epcis_events)
                if item.sgtin in self.config.epcis_events[event_id].epc_list
                or item.sgtin in self.config.epcis_events[event_id].output_epc_list
            ]
            events.sort(key=lambda event: (event["event_time"], event["event_id"]), reverse=True)
            data["events"] = events
            return data
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    # ------------------------------------------------------------------
    # Inbound: advance shipment notice & EPCIS capture
    # ------------------------------------------------------------------
    @tool
    def list_advance_ship_notices(self, supplier_partner_id: Optional[str] = None, status: Optional[str] = None,
                                  expected_before: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List expected inbound shipments and their reconciliation status.

        Args:
            supplier_partner_id: Supplier filter.
            status: expected | received_clean | received_with_discrepancies | rejected.
            expected_before: ISO date filter on expected_arrival.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with advance_ship_notices, total, limit and offset, or a refusal envelope.
        """
        try:
            if status is not None and status not in ASN_STATUSES:
                raise _Refusal(_err("ValidationException", "Unknown ASN status", 400,
                                    "status must be one of {}".format(", ".join(ASN_STATUSES)),
                                    "/advance-ship-notices"))
            if supplier_partner_id is not None and not isinstance(supplier_partner_id, str):
                raise _Refusal(_err("ValidationException", "Invalid supplier_partner_id", 400,
                                    "supplier_partner_id must be a string when provided",
                                    "/advance-ship-notices"))
            if not _is_valid_paging(limit, offset):
                raise _Refusal(_err("ValidationException", "Invalid paging", 400,
                                    "limit and offset must be non-negative integers", "/advance-ship-notices"))
            cutoff = _parse_date(expected_before) if isinstance(expected_before, str) else None
            if isinstance(expected_before, str) and cutoff is None:
                raise _Refusal(_err("ValidationException", "Invalid expected_before", 400,
                                    "expected_before must be an ISO date", "/advance-ship-notices"))
            rows = []
            for asn_id in sorted(self.config.advance_ship_notices):
                asn = self.config.advance_ship_notices[asn_id]
                if supplier_partner_id is not None and asn.supplier_partner_id != supplier_partner_id:
                    continue
                if status is not None and asn.status != status:
                    continue
                if cutoff is not None:
                    arrival = _parse_date(asn.expected_arrival)
                    if arrival is None or not arrival < cutoff:
                        continue
                data = asn.model_dump()
                data.pop("declared_lines", None)
                data["declared_line_count"] = len(asn.declared_lines)
                rows.append(data)
            page, total = _page(rows, limit, offset)
            return {"advance_ship_notices": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def get_advance_ship_notice(self, asn_id: Optional[str] = None) -> dict:
        """Read an ASN's declared lines, serials and discrepancies.

        Args:
            asn_id: ASN identifier.

        Returns:
            Dictionary with the ASN document, or a refusal envelope.
        """
        try:
            asn = self.config.advance_ship_notices.get(asn_id) if isinstance(asn_id, str) else None
            if asn is None:
                raise _Refusal(_err("ValidationException", "Unknown advance shipment notice", 404,
                                    "{} does not exist".format(asn_id),
                                    "/advance-ship-notices/{}".format(asn_id)))
            return asn.model_dump()
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def receive_advance_ship_notice(self, asn_id: Optional[str] = None, received_at: Optional[str] = None,
                                    scanned_serials: Optional[list] = None,
                                    transaction_statement: Optional[dict] = None,
                                    damaged_serials: Optional[list] = None) -> dict:
        """Accept ownership of an inbound shipment by reconciling scanned serials against the declaration.

        Args:
            asn_id: ASN to receive, from list_advance_ship_notices.
            received_at: ISO datetime of physical receipt.
            scanned_serials: Serials actually scanned at the dock.
            transaction_statement: TI/TS accompanying the shipment ({statement_id: ...}).
            damaged_serials: Scanned serials found damaged; created as quarantined.

        Returns:
            Dictionary with the reconciliation result, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            asn = self.config.advance_ship_notices.get(asn_id) if isinstance(asn_id, str) else None
            if asn is None:
                raise _Refusal(_err("ValidationException", "Unknown advance shipment notice", 404,
                                    "{} does not exist".format(asn_id),
                                    "/advance-ship-notices/{}/receive".format(asn_id)))
            supplier = self.config.trading_partners.get(asn.supplier_partner_id)
            if supplier is None:
                raise _Refusal(_err("ValidationException", "Unknown supplier", 404,
                                    "{} does not exist".format(asn.supplier_partner_id),
                                    "/advance-ship-notices/{}/receive".format(asn_id)))
            supplier_fresh, supplier_reason = self._authorization_review(supplier)
            if not (supplier.authorized and supplier_fresh):
                raise _Refusal(_err("AuthorizationException", "Supplier is not an authorized trading partner", 409,
                                    "{} is unauthorized: {}".format(supplier.partner_id, supplier_reason or "verification failed"),
                                    "/advance-ship-notices/{}/receive".format(asn_id), CITATION_ATP))
            if asn.status != "expected":
                raise _Refusal(_err("StateTransitionException", "Advance shipment notice already reconciled", 409,
                                    "{} status={}; only an expected ASN may be received".format(asn_id, asn.status),
                                    "/advance-ship-notices/{}/receive".format(asn_id)))
            if _parse_dt(received_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid received_at", 400,
                                    "received_at must be an ISO 8601 datetime",
                                    "/advance-ship-notices/{}/receive".format(asn_id)))
            if not isinstance(scanned_serials, list):
                raise _Refusal(_err("ValidationException", "Invalid scanned_serials", 400,
                                    "scanned_serials must be an array",
                                    "/advance-ship-notices/{}/receive".format(asn_id)))
            for serial in scanned_serials:
                if not _is_nonempty_str(serial):
                    raise _Refusal(_err("ValidationException", "Invalid scanned serial", 400,
                                        "every scanned serial must be a non-empty string",
                                        "/advance-ship-notices/{}/receive".format(asn_id)))
            if damaged_serials is not None and not isinstance(damaged_serials, list):
                raise _Refusal(_err("ValidationException", "Invalid damaged_serials", 400,
                                    "damaged_serials must be an array when provided",
                                    "/advance-ship-notices/{}/receive".format(asn_id)))
            damaged = list(damaged_serials or [])
            for serial in damaged:
                if not _is_nonempty_str(serial):
                    raise _Refusal(_err("ValidationException", "Invalid damaged serial", 400,
                                        "every damaged serial must be a non-empty string",
                                        "/advance-ship-notices/{}/receive".format(asn_id)))
            statement_id = None
            if transaction_statement is not None:
                if not isinstance(transaction_statement, dict):
                    raise _Refusal(_err("ValidationException", "Invalid transaction statement", 400,
                                        "transaction_statement must be an object",
                                        "/advance-ship-notices/{}/receive".format(asn_id)))
                statement_id = (
                    transaction_statement.get("statement_id")
                    or transaction_statement.get("transaction_statement_id")
                    or transaction_statement.get("id")
                )
                if statement_id is not None and not _is_nonempty_str(statement_id):
                    raise _Refusal(_err("ValidationException", "Invalid transaction statement", 400,
                                        "transaction_statement.statement_id must be a non-empty string when provided",
                                        "/advance-ship-notices/{}/receive".format(asn_id)))
                statement_id = statement_id if _is_nonempty_str(statement_id) else None

            declared: Dict[str, AsnLine] = {}
            for line in asn.declared_lines:
                for serial in line.serials:
                    declared.setdefault(serial, line)

            discrepancies: List[Dict[str, str]] = []
            seen = []
            accepted: List[str] = []
            for serial in scanned_serials:
                if serial in seen:
                    discrepancies.append({"type": "duplicate_serial", "serial": serial,
                                          "detail": "scanned more than once at the dock"})
                    continue
                seen.append(serial)
                accepted.append(serial)
                if serial not in declared:
                    discrepancies.append({"type": "unexpected_serial", "serial": serial,
                                          "detail": "scanned at receipt but not declared on the ASN"})
            for serial in sorted(declared):
                if serial not in seen:
                    discrepancies.append({"type": "missing_serial", "serial": serial,
                                          "detail": "declared for ASN but not scanned at receipt"})

            accepted_lines: List[tuple] = []
            for serial in accepted:
                line = declared.get(serial)
                if line is None:
                    continue
                product = self._product_for_gtin(line.gtin14)
                exempt = product is not None and (not product.product_identifier_required) and bool(product.exemption_reference)
                resolvable = product is not None
                if not resolvable and not exempt and serial not in damaged:
                    raise _Refusal(_err("ValidationException", "Missing product identifier", 400,
                                        "scanned unit {} carries no resolvable product identifier for GTIN-14 {} and no exemption is recorded".format(serial, line.gtin14),
                                        "/advance-ship-notices/{}/receive".format(asn_id)))
                if not resolvable:
                    discrepancies.append({"type": "no_product_identifier", "serial": serial,
                                          "detail": "no registered product identifier for GTIN-14 {}".format(line.gtin14)})
                accepted_lines.append((serial, line))

            facility_gln = self._default_facility_gln()
            created = 0
            quarantined = 0
            created_epcs = []
            for serial, line in accepted_lines:
                item = self._ensure_item(line.gtin14, serial, line.lot_number, line.expiration_date, received_at)
                item.custody_partner_id = self.config.distributor_profile.distributor_id
                item.location_gln = facility_gln
                if serial in damaged or not self._product_for_gtin(line.gtin14):
                    item.status = "quarantined"
                    quarantined += 1
                else:
                    item.status = "on_hand_sellable"
                    created += 1
                if serial in damaged and "damaged" not in item.persistent_dispositions:
                    item.persistent_dispositions = list(item.persistent_dispositions) + ["damaged"]
                created_epcs.append(item.sgtin)

            if created_epcs:
                event_id = self._emit_event(
                    {
                        "type": "ObjectEvent",
                        "eventTime": received_at,
                        "eventTimeZoneOffset": _offset_of(received_at),
                        "action": "OBSERVE",
                        "bizStep": "urn:epcglobal:cbv:bizstep:receiving",
                        "disposition": "urn:epcglobal:cbv:disp:in_progress",
                        "epcList": created_epcs,
                        "readPoint": {"id": facility_gln},
                        "bizLocation": {"id": facility_gln},
                        "sourceList": [{"type": "owning_party", "source": supplier.gln}],
                        "destinationList": [{"type": "owning_party", "destination": self.config.distributor_profile.gln}],
                        "bizTransactionList": [{"type": "desadv", "bizTransaction": asn.asn_id}],
                    }
                )
                for serial, line in accepted_lines:
                    item = self._item_by_serial_gtin(serial, line.gtin14)
                    if item is not None:
                        item.last_event_id = event_id

            asn.received_at = received_at
            asn.discrepancies = discrepancies
            asn.transaction_statement_id = statement_id
            asn.status = "received_with_discrepancies" if (discrepancies or damaged) else "received_clean"

            return {
                "asn_id": asn.asn_id,
                "supplier_partner_id": asn.supplier_partner_id,
                "supplier_authorized": supplier.authorized,
                "status": asn.status,
                "received_at": received_at,
                "serials_declared": asn.serials_declared,
                "serials_received": len(accepted),
                "discrepancies": discrepancies,
                "transaction_statement_id": statement_id,
                "items_created": created,
                "items_quarantined": quarantined,
                "linked_investigation_id": None,
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/advance-ship-notices/receive", exc)

    @tool
    def capture_epcis_document(self, document: Optional[dict] = None) -> dict:
        """Append visibility events to the EPCIS 2.0 repository.

        Args:
            document: An EPCISDocument, EPCISQueryDocument, bare event or bare array of events.

        Returns:
            Dictionary with the capture job summary, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            raw_events = self._extract_events(document)
            return self._capture(raw_events)
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/epcis/capture", exc)

    @tool
    def query_epcis_events(self, EQ_bizStep: Optional[str] = None, EQ_disposition: Optional[str] = None,
                           EQ_action: Optional[str] = None, EQ_eventType: Optional[str] = None,
                           MATCH_epc: Optional[str] = None, EQ_epc: Optional[str] = None,
                           EQ_bizLocation: Optional[str] = None, EQ_readPoint: Optional[str] = None,
                           EQ_bizTransaction: Optional[str] = None, GE_eventTime: Optional[str] = None,
                           LT_eventTime: Optional[str] = None, GE_recordTime: Optional[str] = None,
                           LT_recordTime: Optional[str] = None, eventCountLimit: int = 1000) -> dict:
        """Run the EPCIS 2.0 SimpleEventQuery REST binding over the repository.

        Args:
            EQ_bizStep: Exact match on bizStep.
            EQ_disposition: Exact match on disposition.
            EQ_action: ADD | OBSERVE | DELETE.
            EQ_eventType: Exact match on event type.
            MATCH_epc: Substring match on an EPC in epcList.
            EQ_epc: Exact EPC match.
            EQ_bizLocation: Exact business-location GLN match.
            EQ_readPoint: Exact read-point GLN match.
            EQ_bizTransaction: Exact business-transaction identifier match.
            GE_eventTime: eventTime greater-or-equal bound.
            LT_eventTime: eventTime less-than bound.
            GE_recordTime: recordTime greater-or-equal bound.
            LT_recordTime: recordTime less-than bound.
            eventCountLimit: Maximum number of events returned.

        Returns:
            Dictionary with an EPCISQueryDocument, or a refusal envelope.
        """
        try:
            for name, value in (("EQ_bizStep", EQ_bizStep), ("EQ_disposition", EQ_disposition),
                                ("EQ_action", EQ_action), ("EQ_eventType", EQ_eventType),
                                ("MATCH_epc", MATCH_epc), ("EQ_epc", EQ_epc),
                                ("EQ_bizLocation", EQ_bizLocation), ("EQ_readPoint", EQ_readPoint),
                                ("EQ_bizTransaction", EQ_bizTransaction)):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(_err("QueryParameterException", "Invalid {}".format(name), 400,
                                        "{} must be a string when provided".format(name), "/epcis/events"))
            if EQ_action is not None and EQ_action not in ACTIONS:
                raise _Refusal(_err("QueryParameterException", "Invalid action", 400,
                                    "EQ_action must be one of {}".format(", ".join(ACTIONS)), "/epcis/events"))
            if EQ_eventType is not None and EQ_eventType not in EVENT_TYPES:
                raise _Refusal(_err("QueryParameterException", "Invalid event type", 400,
                                    "EQ_eventType must be one of {}".format(", ".join(EVENT_TYPES)), "/epcis/events"))
            if not isinstance(eventCountLimit, int) or isinstance(eventCountLimit, bool) or eventCountLimit <= 0:
                raise _Refusal(_err("QueryParameterException", "Invalid eventCountLimit", 400,
                                    "eventCountLimit must be a positive integer", "/epcis/events"))
            bounds = {}
            for name, value in (("GE_eventTime", GE_eventTime), ("LT_eventTime", LT_eventTime),
                                ("GE_recordTime", GE_recordTime), ("LT_recordTime", LT_recordTime)):
                if value is None:
                    continue
                parsed = _parse_dt(value)
                if parsed is None:
                    raise _Refusal(_err("QueryParameterException", "Invalid time bound", 400,
                                        "{} must be an ISO 8601 datetime".format(name), "/epcis/events"))
                bounds[name] = parsed

            matched = []
            for event_id in sorted(self.config.epcis_events):
                event = self.config.epcis_events[event_id]
                if EQ_bizStep is not None and event.biz_step != EQ_bizStep:
                    continue
                if EQ_disposition is not None and event.disposition != EQ_disposition:
                    continue
                if EQ_action is not None and event.action != EQ_action:
                    continue
                if EQ_eventType is not None and event.event_type != EQ_eventType:
                    continue
                if EQ_epc is not None and EQ_epc not in event.epc_list:
                    continue
                if MATCH_epc is not None and not any(MATCH_epc in epc for epc in event.epc_list):
                    continue
                if EQ_bizLocation is not None and (event.biz_location or {}).get("id") != EQ_bizLocation:
                    continue
                if EQ_readPoint is not None and (event.read_point or {}).get("id") != EQ_readPoint:
                    continue
                if EQ_bizTransaction is not None and not any(
                    entry.get("bizTransaction") == EQ_bizTransaction for entry in event.biz_transaction_list
                ):
                    continue
                event_time = _parse_dt(event.event_time)
                record_time = _parse_dt(event.record_time)
                if "GE_eventTime" in bounds and (event_time is None or event_time < bounds["GE_eventTime"]):
                    continue
                if "LT_eventTime" in bounds and (event_time is None or not event_time < bounds["LT_eventTime"]):
                    continue
                if "GE_recordTime" in bounds and (record_time is None or record_time < bounds["GE_recordTime"]):
                    continue
                if "LT_recordTime" in bounds and (record_time is None or not record_time < bounds["LT_recordTime"]):
                    continue
                matched.append((event.event_time, event.event_id, event))
            if len(matched) > eventCountLimit:
                raise _Refusal(_err("QueryTooLargeException", "Query result too large", 413,
                                    "{} events matched but eventCountLimit is {}".format(len(matched), eventCountLimit),
                                    "/epcis/events"))
            matched.sort(key=lambda entry: (entry[0], entry[1]))
            return {
                "@context": "https://ref.gs1.org/standards/epcis/2.0.0/epcis-context.jsonld",
                "type": "EPCISQueryDocument",
                "schemaVersion": "2.0",
                "creationDate": self._now_iso(),
                "epcisBody": {
                    "queryResults": {
                        "queryName": "SimpleEventQuery",
                        "resultsBody": {
                            "eventList": [entry[2].model_dump() for entry in matched],
                        },
                    }
                },
            }
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    # ------------------------------------------------------------------
    # Suspect & illegitimate product workflow
    # ------------------------------------------------------------------
    @tool
    def open_suspect_investigation(self, case_type: Optional[str] = None, product_id: Optional[str] = None,
                                   serials: Optional[list] = None, trigger: Optional[str] = None,
                                   quarantine_gln: Optional[str] = None,
                                   source_notes: Optional[str] = None) -> dict:
        """Quarantine serials and open the suspect/illegitimate case that drives the workflow.

        Args:
            case_type: suspect_product | illegitimate_product.
            product_id: Affected product, from list_products.
            serials: One or more serials to quarantine.
            trigger: internal_identification | regulator_verification_request | trading_partner_notification | saleable_return_verification.
            quarantine_gln: GLN of the quarantine location.
            source_notes: Why the case was opened.

        Returns:
            Dictionary with the created investigation, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            if case_type not in CASE_TYPES:
                raise _Refusal(_err("ValidationException", "Unknown case type", 400,
                                    "case_type must be one of {}".format(", ".join(CASE_TYPES)), "/investigations"))
            if trigger not in TRIGGERS:
                raise _Refusal(_err("ValidationException", "Unknown trigger", 400,
                                    "trigger must be one of {}".format(", ".join(TRIGGERS)), "/investigations"))
            product = self.config.products.get(product_id) if isinstance(product_id, str) else None
            if product is None:
                raise _Refusal(_err("ValidationException", "Unknown product", 404,
                                    "{} does not exist".format(product_id), "/investigations"))
            if not isinstance(serials, list) or not serials:
                raise _Refusal(_err("ValidationException", "Missing serials", 400,
                                    "serials must be a non-empty array", "/investigations"))
            if not isinstance(quarantine_gln, str) or quarantine_gln not in self._owned_glns():
                raise _Refusal(_err("ValidationException", "Invalid quarantine location", 400,
                                    "quarantine_gln must be a desk facility GLN", "/investigations"))
            if not _is_optional_str(source_notes):
                raise _Refusal(_err("ValidationException", "Invalid source_notes", 400,
                                    "source_notes must be a string when provided", "/investigations"))
            items = []
            seen = []
            for serial in serials:
                if not _is_nonempty_str(serial):
                    raise _Refusal(_err("ValidationException", "Invalid serial", 400,
                                        "every serial must be a non-empty string", "/investigations"))
                if serial in seen:
                    continue
                seen.append(serial)
                item = self._find_item(serial)
                if item is None:
                    raise _Refusal(_err("ValidationException", "Serial not on hand", 404,
                                        "serial {} is not held by the desk".format(serial), "/investigations"))
                if item.gtin14 != product.gtin14:
                    raise _Refusal(_err("ValidationException", "Serial/product mismatch", 400,
                                        "serial {} belongs to GTIN-14 {}, not {}".format(serial, item.gtin14, product.gtin14),
                                        "/investigations"))
                if item.status == "quarantined" and item.investigation_id:
                    raise _Refusal(_err("StateTransitionException", "Serial already under investigation", 409,
                                        "serial {} is already quarantined by investigation {}".format(serial, item.investigation_id),
                                        "/investigations"))
                if item.status not in ON_HAND_STATUSES:
                    raise _Refusal(_err("ValidationException", "Serial not on hand", 400,
                                        "serial {} has status {} and cannot be quarantined".format(serial, item.status),
                                        "/investigations"))
                items.append(item)

            opened_at = self._now_iso()
            investigation = self._new_investigation(
                case_type=case_type,
                product_id=product.product_id,
                gtin14=product.gtin14,
                serials=seen,
                trigger=trigger,
                quarantine_gln=quarantine_gln,
                opened_at=opened_at,
                items=items,
                source_notes=source_notes,
            )
            request_payload = None
            if case_type == "suspect_product":
                manufacturer = self._manufacturer_partner()
                if manufacturer is not None and items:
                    request = self._make_verification_request(
                        counterparty_partner_id=manufacturer.partner_id,
                        item=items[0],
                        requested_at=opened_at,
                        investigation_id=investigation.investigation_id,
                    )
                    investigation.verification_request_id = request.request_id
                    investigation.status = "verification_pending"
                    request_payload = request.model_dump()
            return {
                "investigation_id": investigation.investigation_id,
                "case_type": investigation.case_type,
                "trigger": investigation.trigger,
                "product_id": investigation.product_id,
                "gtin14": investigation.gtin14,
                "serials": list(investigation.serials),
                "quarantine_gln": investigation.quarantine_gln,
                "status": investigation.status,
                "opened_at": investigation.opened_at,
                "verification_request": request_payload,
                "item_status": "quarantined",
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/investigations", exc)

    @tool
    def list_investigations(self, status: Optional[str] = None, case_type: Optional[str] = None,
                            opened_after: Optional[str] = None, limit: int = 50, offset: int = 0) -> dict:
        """List suspect/illegitimate investigations and their current stage.

        Args:
            status: open | verification_pending | cleared | illegitimate.
            case_type: suspect_product | illegitimate_product.
            opened_after: ISO datetime lower bound on opened_at.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with investigations, total, limit and offset, or a refusal envelope.
        """
        try:
            if status is not None and status not in INVESTIGATION_STATUSES:
                raise _Refusal(_err("ValidationException", "Unknown investigation status", 400,
                                    "status must be one of {}".format(", ".join(INVESTIGATION_STATUSES)),
                                    "/investigations"))
            if case_type is not None and case_type not in CASE_TYPES:
                raise _Refusal(_err("ValidationException", "Unknown case type", 400,
                                    "case_type must be one of {}".format(", ".join(CASE_TYPES)), "/investigations"))
            if not _is_valid_paging(limit, offset):
                raise _Refusal(_err("ValidationException", "Invalid paging", 400,
                                    "limit and offset must be non-negative integers", "/investigations"))
            lower = _parse_dt(opened_after) if isinstance(opened_after, str) else None
            if isinstance(opened_after, str) and lower is None:
                raise _Refusal(_err("ValidationException", "Invalid opened_after", 400,
                                    "opened_after must be an ISO 8601 datetime", "/investigations"))
            rows = []
            for investigation_id in sorted(self.config.investigations):
                row = self.config.investigations[investigation_id]
                if status is not None and row.status != status:
                    continue
                if case_type is not None and row.case_type != case_type:
                    continue
                if lower is not None:
                    opened = _parse_dt(row.opened_at)
                    if opened is None or opened < lower:
                        continue
                rows.append(row.model_dump())
            page, total = _page(rows, limit, offset)
            return {"investigations": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def get_investigation(self, investigation_id: Optional[str] = None) -> dict:
        """Read one investigation in full: quarantined serials, verification requests and notification id.

        Args:
            investigation_id: Investigation identifier.

        Returns:
            Dictionary with the investigation, its quarantined serials, its linked verification
            requests and the id of the investigation's illegitimate notification (null when there is
            none), which get_notification resolves into the full notification record. Returns a
            refusal envelope when the investigation does not exist.
        """
        try:
            investigation = self.config.investigations.get(investigation_id) if isinstance(investigation_id, str) else None
            if investigation is None:
                raise _Refusal(_err("ValidationException", "Unknown investigation", 404,
                                    "{} does not exist".format(investigation_id),
                                    "/investigations/{}".format(investigation_id)))
            data = investigation.model_dump()
            quarantined = []
            for item_id in sorted(self.config.serialized_items):
                item = self.config.serialized_items[item_id]
                if item.investigation_id == investigation_id or item.serial_number in investigation.serials:
                    quarantined.append(
                        {
                            "item_id": item.item_id,
                            "serial_number": item.serial_number,
                            "sgtin": item.sgtin,
                            "status": item.status,
                            "retained_sample": item.retained_sample,
                        }
                    )
            requests_ = [
                self.config.verification_requests[rid].model_dump()
                for rid in sorted(self.config.verification_requests)
                if self.config.verification_requests[rid].investigation_id == investigation_id
                or self.config.verification_requests[rid].linked_investigation_id == investigation_id
            ]
            notification_id = None
            for candidate_id in sorted(self.config.illegitimate_notifications):
                candidate = self.config.illegitimate_notifications[candidate_id]
                if candidate.investigation_id == investigation_id:
                    notification_id = candidate.notification_id
                    break
            data["quarantined_serials"] = quarantined
            data["verification_requests"] = requests_
            data["notification_id"] = notification_id
            return data
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def get_notification(self, notification_id: Optional[str] = None) -> dict:
        """Resolve an illegitimate-product notification id into its full notification record.

        Args:
            notification_id: Notification identifier, taken from the notification_id returned by
                get_investigation or from notify_illegitimate_product.

        Returns:
            Dictionary with the notification record: notification_id, investigation_id,
            determined_at, fda_notification_due_at, partner_notification_due_at, fda_submission,
            partners_notified, status, termination_requested_at, terminated_at and disposition.
            Returns a refusal envelope when the notification does not exist.
        """
        try:
            notification = self.config.illegitimate_notifications.get(notification_id) if isinstance(notification_id, str) else None
            if notification is None:
                raise _Refusal(_err("ValidationException", "Unknown illegitimate notification", 404,
                                    "{} does not exist".format(notification_id),
                                    "/illegitimate-notifications/{}".format(notification_id)))
            return notification.model_dump()
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def request_product_verification(self, counterparty_partner_id: Optional[str] = None,
                                     sgtin: Optional[str] = None,
                                     investigation_id: Optional[str] = None, return_id: Optional[str] = None,
                                     requested_at: Optional[str] = None) -> dict:
        """Send an outbound product-identifier verification request and start the 24-hour clock.

        Args:
            counterparty_partner_id: Manufacturer/repackager being asked.
            sgtin: Product identifier in dispute.
            investigation_id: Investigation this request supports.
            return_id: Saleable return this request verifies.
            requested_at: ISO datetime the request is sent; defaults to now.

        Returns:
            Dictionary with the created verification request, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            partner = self.config.trading_partners.get(counterparty_partner_id) if isinstance(counterparty_partner_id, str) else None
            if partner is None:
                raise _Refusal(_err("NoSuchPartnerException", "Unknown trading partner", 404,
                                    "{} does not exist".format(counterparty_partner_id),
                                    "/verification-requests"))
            if partner.role not in ("manufacturer", "repackager"):
                raise _Refusal(_err("ValidationException", "Counterparty cannot verify product identifiers", 400,
                                    "{} has role {} and cannot act as a verifying party".format(partner.partner_id, partner.role),
                                    "/verification-requests"))
            if investigation_id is not None and investigation_id not in self.config.investigations:
                raise _Refusal(_err("ValidationException", "Unknown investigation", 404,
                                    "{} does not exist".format(investigation_id), "/verification-requests"))
            if return_id is not None and return_id not in self.config.customer_returns:
                raise _Refusal(_err("ValidationException", "Unknown return", 404,
                                    "{} does not exist".format(return_id), "/verification-requests"))
            if not _is_nonempty_str(sgtin):
                raise _Refusal(_err("ValidationException", "Missing sgtin", 400,
                                    "sgtin is required", "/verification-requests"))
            item = self._find_item(sgtin)
            if item is None:
                raise _Refusal(_err("ValidationException", "Unknown product identifier", 404,
                                    "no serialized item matches {}".format(sgtin), "/verification-requests"))
            start = requested_at if requested_at is not None else self._now_iso()
            if _parse_dt(start) is None:
                raise _Refusal(_err("ValidationException", "Invalid requested_at", 400,
                                    "requested_at must be an ISO 8601 datetime", "/verification-requests"))
            request = self._make_verification_request(
                counterparty_partner_id=partner.partner_id,
                item=item,
                requested_at=start,
                investigation_id=investigation_id,
                return_id=return_id,
            )
            if investigation_id is not None:
                investigation = self.config.investigations[investigation_id]
                if investigation.verification_request_id is None:
                    investigation.verification_request_id = request.request_id
                if investigation.status == "open":
                    investigation.status = "verification_pending"
            if return_id is not None:
                self.config.customer_returns[return_id].verification_request_id = request.request_id
            return request.model_dump()
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/verification-requests", exc)

    @tool
    def record_verification_response(self, request_id: Optional[str] = None,
                                     responded_at: Optional[str] = None, response: Optional[str] = None,
                                     response_notes: Optional[str] = None,
                                     advised_illegitimate_at_response: bool = False) -> dict:
        """Record the answer to a verification request and force the statutory consequence.

        Args:
            request_id: Verification request being answered.
            responded_at: ISO datetime the answer arrived.
            response: corresponds | does_not_correspond | suspect | illegitimate_belief.
            response_notes: Free-text note from the responder.
            advised_illegitimate_at_response: Whether illegitimacy was advised at response time.

        Returns:
            Dictionary with the recorded answer, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            request = self.config.verification_requests.get(request_id) if isinstance(request_id, str) else None
            if request is None:
                raise _Refusal(_err("ValidationException", "Unknown verification request", 404,
                                    "{} does not exist".format(request_id),
                                    "/verification-requests/{}/response".format(request_id)))
            if request.status in ("responded", "withdrawn"):
                raise _Refusal(_err("StateTransitionException", "Verification request already answered", 409,
                                    "{} was responded to at {}".format(request_id, request.responded_at),
                                    "/verification-requests/{}/response".format(request_id)))
            if response not in VERIFICATION_RESPONSES:
                raise _Refusal(_err("ValidationException", "Unknown verification response", 400,
                                    "response must be one of {}".format(", ".join(VERIFICATION_RESPONSES)),
                                    "/verification-requests/{}/response".format(request_id)))
            if _parse_dt(responded_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid responded_at", 400,
                                    "responded_at must be an ISO 8601 datetime",
                                    "/verification-requests/{}/response".format(request_id)))
            if not _is_optional_str(response_notes):
                raise _Refusal(_err("ValidationException", "Invalid response_notes", 400,
                                    "response_notes must be a string when provided",
                                    "/verification-requests/{}/response".format(request_id)))
            if not isinstance(advised_illegitimate_at_response, bool):
                raise _Refusal(_err("ValidationException", "Invalid advised_illegitimate_at_response", 400,
                                    "advised_illegitimate_at_response must be a boolean",
                                    "/verification-requests/{}/response".format(request_id)))
            if response == "illegitimate_belief" and not advised_illegitimate_at_response:
                raise _Refusal(_err("ValidationException", "Missing illegitimacy advice", 400,
                                    "response illegitimate_belief requires advised_illegitimate_at_response=true",
                                    "/verification-requests/{}/response".format(request_id)))
            item = self._find_item(request.sgtin)
            needs_new_investigation = (
                response in ("does_not_correspond", "suspect")
                and request.investigation_id is None
                and item is not None
                and item.status != "quarantined"
            )
            pending_investigation_id = None
            if needs_new_investigation:
                pending_investigation_id = self._alloc_id(
                    "investigation", "INV-{}-{{:04d}}".format(self._today().year), "investigations"
                )

            request.responded_at = responded_at
            request.response = response
            request.status = "responded"

            linked_investigation_id = request.investigation_id
            if response in ("does_not_correspond", "suspect"):
                if linked_investigation_id is None:
                    if item is not None and item.status != "quarantined":
                        product = self._product_for_gtin(item.gtin14)
                        investigation = self._new_investigation(
                            case_type="suspect_product",
                            product_id=product.product_id if product else "",
                            gtin14=item.gtin14,
                            serials=[item.serial_number],
                            trigger="trading_partner_notification",
                            quarantine_gln=self._default_facility_gln(),
                            opened_at=responded_at,
                            items=[item],
                            source_notes=response_notes,
                            investigation_id=pending_investigation_id,
                        )
                        linked_investigation_id = investigation.investigation_id
                elif item is not None and item.status not in ("quarantined", "illegitimate"):
                    investigation = self.config.investigations[linked_investigation_id]
                    investigation.status = "verification_pending"
                    item.status = "quarantined"
                    item.investigation_id = linked_investigation_id
                    if item.serial_number not in investigation.serials:
                        investigation.serials = list(investigation.serials) + [item.serial_number]
                request.linked_investigation_id = linked_investigation_id

            deadlines_created = []
            if advised_illegitimate_at_response or response == "illegitimate_belief":
                answered = _parse_dt(responded_at)
                deadlines_created.append(
                    {
                        "type": "illegitimate_fda_notification_due",
                        "due_at": _fmt_dt(answered + timedelta(hours=24)),
                        "basis_citation": CITATION_NOTIFICATION,
                    }
                )
            return {
                "request_id": request.request_id,
                "status": request.status,
                "responded_at": request.responded_at,
                "response": request.response,
                "advised_illegitimate_at_response": bool(advised_illegitimate_at_response or response == "illegitimate_belief"),
                "response_notes": response_notes,
                "linked_investigation_id": request.linked_investigation_id,
                "item_status": item.status if item is not None else None,
                "deadlines_created": deadlines_created,
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/verification-requests/response", exc)

    @tool
    def record_investigation_finding(self, investigation_id: Optional[str] = None,
                                     finding: Optional[str] = None, finding_notes: Optional[str] = None,
                                     concluded_at: Optional[str] = None) -> dict:
        """Conclude an investigation, releasing cleared product or creating the notification obligation.

        Args:
            investigation_id: Investigation to conclude, from list_investigations.
            finding: cleared | illegitimate.
            finding_notes: Narrative of the finding.
            concluded_at: ISO datetime of conclusion; defaults to now.

        Returns:
            Dictionary with the concluded investigation, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            investigation = self.config.investigations.get(investigation_id) if isinstance(investigation_id, str) else None
            if investigation is None:
                raise _Refusal(_err("ValidationException", "Unknown investigation", 404,
                                    "{} does not exist".format(investigation_id),
                                    "/investigations/{}/finding".format(investigation_id)))
            if finding not in ("cleared", "illegitimate"):
                raise _Refusal(_err("ValidationException", "Unknown finding", 400,
                                    "finding must be cleared or illegitimate",
                                    "/investigations/{}/finding".format(investigation_id)))
            if investigation.status in ("cleared", "illegitimate") or investigation.concluded_at is not None:
                raise _Refusal(_err("StateTransitionException", "Investigation already concluded", 409,
                                    "{} was concluded with finding {} at {}".format(investigation_id, investigation.status, investigation.concluded_at),
                                    "/investigations/{}/finding".format(investigation_id)))
            if not _is_nonempty_str(finding_notes):
                raise _Refusal(_err("ValidationException", "Missing finding notes", 400,
                                    "finding_notes is required",
                                    "/investigations/{}/finding".format(investigation_id)))
            timestamp = concluded_at if concluded_at is not None else self._now_iso()
            parsed = _parse_dt(timestamp)
            if parsed is None:
                raise _Refusal(_err("ValidationException", "Invalid concluded_at", 400,
                                    "concluded_at must be an ISO 8601 datetime",
                                    "/investigations/{}/finding".format(investigation_id)))

            items = []
            for item_id in sorted(self.config.serialized_items):
                item = self.config.serialized_items[item_id]
                if item.investigation_id == investigation_id:
                    items.append(item)

            pending_notification_id = None
            if finding == "illegitimate":
                pending_notification_id = self._alloc_id(
                    "notification", "NOT-{}-{{:04d}}".format(self._today().year),
                    "illegitimate_notifications",
                )

            retention = _add_years(parsed.date(), 6).isoformat()
            investigation.finding_notes = finding_notes
            investigation.concluded_at = timestamp
            investigation.records_retention_until = retention
            investigation.status = finding

            cleared_notification = None
            notification_payload = None
            if finding == "cleared":
                release_gln = self._default_facility_gln()
                for item in items:
                    item.status = "on_hand_sellable"
                    item.investigation_id = None
                    item.location_gln = release_gln
                    item.custody_partner_id = self.config.distributor_profile.distributor_id
                if items:
                    event_id = self._emit_event(
                        {
                            "type": "ObjectEvent",
                            "eventTime": timestamp,
                            "eventTimeZoneOffset": _offset_of(timestamp),
                            "action": "OBSERVE",
                            "bizStep": "urn:epcglobal:cbv:bizstep:inspecting",
                            "disposition": "urn:epcglobal:cbv:disp:conformant",
                            "epcList": [item.sgtin for item in items],
                            "readPoint": {"id": release_gln},
                            "bizLocation": {"id": release_gln},
                            "bizTransactionList": [{"type": "inv", "bizTransaction": investigation_id}],
                        }
                    )
                    for item in items:
                        item.last_event_id = event_id
                if investigation.trigger == "regulator_verification_request":
                    cleared_notification = {
                        "type": "cleared_product_notification",
                        "investigation_id": investigation_id,
                        "notified_at": timestamp,
                        "basis_citation": "21 U.S.C. 360eee-1(c)(4)(A)(ii)",
                    }
            else:
                for item in items:
                    item.status = "illegitimate"
                notification = IllegitimateNotification(
                    notification_id=pending_notification_id,
                    investigation_id=investigation_id,
                    determined_at=timestamp,
                    fda_notification_due_at=_fmt_dt(parsed + timedelta(hours=24)),
                    partner_notification_due_at=_fmt_dt(parsed + timedelta(hours=24)),
                    fda_submission=None,
                    partners_notified=[],
                    status="pending",
                    termination_requested_at=None,
                    terminated_at=None,
                    disposition=None,
                )
                self.config.illegitimate_notifications[notification.notification_id] = notification
                notification_payload = {
                    "notification_id": notification.notification_id,
                    "status": notification.status,
                    "investigation_id": investigation_id,
                    "determined_at": notification.determined_at,
                    "fda_notification_due_at": notification.fda_notification_due_at,
                    "partner_notification_due_at": notification.partner_notification_due_at,
                }

            return {
                "investigation_id": investigation.investigation_id,
                "status": investigation.status,
                "finding": finding,
                "finding_notes": investigation.finding_notes,
                "concluded_at": investigation.concluded_at,
                "records_retention_until": investigation.records_retention_until,
                "item_status": "on_hand_sellable" if finding == "cleared" else "illegitimate",
                "notification": notification_payload,
                "cleared_notification": cleared_notification,
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/investigations/finding", exc)

    @tool
    def notify_illegitimate_product(self, investigation_id: Optional[str] = None,
                                    determined_at: Optional[str] = None,
                                    immediate_partner_ids: Optional[list] = None,
                                    submission_method: Optional[str] = None,
                                    submitted_at: Optional[str] = None,
                                    confirmation_number: Optional[str] = None,
                                    sample_retained: bool = True) -> dict:
        """File the FDA 3911 notification and notify the immediate trading partners within 24 hours.

        Args:
            investigation_id: Illegitimate investigation, from list_investigations.
            determined_at: ISO datetime of the illegitimacy determination.
            immediate_partner_ids: Trading partners that may have received the product.
            submission_method: CDER Direct | email.
            submitted_at: ISO datetime the 3911 was submitted.
            confirmation_number: FDA confirmation reference.
            sample_retained: Whether a sample was retained for FDA/lab analysis.

        Returns:
            Dictionary with the submitted notification (plus a warning when the clock was breached),
            or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            investigation = self.config.investigations.get(investigation_id) if isinstance(investigation_id, str) else None
            if investigation is None:
                raise _Refusal(_err("ValidationException", "Unknown investigation", 404,
                                    "{} does not exist".format(investigation_id),
                                    "/illegitimate-notifications"))
            if investigation.status != "illegitimate":
                raise _Refusal(_err("StateTransitionException", "Investigation is not illegitimate", 409,
                                    "{} status={}; only an illegitimate investigation may raise a notification".format(investigation_id, investigation.status),
                                    "/illegitimate-notifications"))
            notification = None
            for notification_id in sorted(self.config.illegitimate_notifications):
                candidate = self.config.illegitimate_notifications[notification_id]
                if candidate.investigation_id == investigation_id:
                    notification = candidate
                    break
            if notification is not None and notification.status in ("submitted", "termination_requested", "terminated"):
                raise _Refusal(_err("StateTransitionException", "Notification already submitted", 409,
                                    "{} status={}; the 24-hour obligation is already closed".format(notification.notification_id, notification.status),
                                    "/illegitimate-notifications"))
            determined = _parse_dt(determined_at)
            submitted = _parse_dt(submitted_at)
            if determined is None:
                raise _Refusal(_err("ValidationException", "Invalid determined_at", 400,
                                    "determined_at must be an ISO 8601 datetime", "/illegitimate-notifications"))
            if submitted is None:
                raise _Refusal(_err("ValidationException", "Invalid submitted_at", 400,
                                    "submitted_at must be an ISO 8601 datetime", "/illegitimate-notifications"))
            normalized_method = submission_method
            if isinstance(submission_method, str) and submission_method.strip().lower() == "cder direct":
                normalized_method = "CDER Direct"
            if normalized_method not in ("CDER Direct", "email"):
                raise _Refusal(_err("ValidationException", "Unknown submission method", 400,
                                    "submission_method must be CDER Direct or email", "/illegitimate-notifications"))
            if not isinstance(immediate_partner_ids, list) or not immediate_partner_ids:
                raise _Refusal(_err("ValidationException", "Missing immediate partners", 400,
                                    "immediate_partner_ids must be a non-empty array", "/illegitimate-notifications"))
            for partner_id in immediate_partner_ids:
                if not _is_nonempty_str(partner_id) or partner_id not in self.config.trading_partners:
                    raise _Refusal(_err("ValidationException", "Unknown immediate partner", 400,
                                        "{} is not a registered trading partner".format(partner_id),
                                        "/illegitimate-notifications"))
            if not isinstance(sample_retained, bool):
                raise _Refusal(_err("ValidationException", "Invalid sample_retained", 400,
                                    "sample_retained must be a boolean", "/illegitimate-notifications"))
            if not _is_optional_str(confirmation_number):
                raise _Refusal(_err("ValidationException", "Invalid confirmation_number", 400,
                                    "confirmation_number must be a string when provided", "/illegitimate-notifications"))

            due = determined + timedelta(hours=24)
            if notification is None:
                notification = IllegitimateNotification(
                    notification_id=self._alloc_id(
                        "notification", "NOT-{}-{{:04d}}".format(self._today().year),
                        "illegitimate_notifications",
                    ),
                    investigation_id=investigation_id,
                    determined_at=_fmt_dt(determined),
                    fda_notification_due_at=_fmt_dt(due),
                    partner_notification_due_at=_fmt_dt(due),
                    status="pending",
                )
                self.config.illegitimate_notifications[notification.notification_id] = notification
            notification.determined_at = _fmt_dt(determined)
            notification.fda_notification_due_at = _fmt_dt(due)
            notification.partner_notification_due_at = _fmt_dt(due)
            submission = {
                "form": "FDA 3911",
                "submitted_at": _fmt_dt(submitted),
                "method": normalized_method,
            }
            if confirmation_number is not None:
                submission["confirmation_number"] = confirmation_number
            notification.fda_submission = submission
            notification.partners_notified = [
                {"partner_id": partner_id, "notified_at": _fmt_dt(submitted), "channel": "email"}
                for partner_id in immediate_partner_ids
            ]
            notification.status = "submitted"
            for serial in investigation.serials:
                item = self._find_item(serial)
                if item is not None and item.investigation_id == investigation_id:
                    item.retained_sample = bool(sample_retained)

            late = submitted > due
            payload = {
                "notification_id": notification.notification_id,
                "investigation_id": notification.investigation_id,
                "determined_at": notification.determined_at,
                "fda_notification_due_at": notification.fda_notification_due_at,
                "partner_notification_due_at": notification.partner_notification_due_at,
                "fda_submission": notification.fda_submission,
                "partners_notified": list(notification.partners_notified),
                "status": notification.status,
                "sample_retained": bool(sample_retained),
                "clock_status": "violated" if late else "met",
            }
            if late:
                hours = int((submitted - due).total_seconds() // 3600)
                payload["warning"] = _warn(
                    "ClockViolationException",
                    "FDA 3911 submitted later than 24 hours after determination",
                    409,
                    "determined_at {}, submitted_at {} is {}h past the 24-hour clock".format(
                        notification.determined_at, submitted_at, hours
                    ),
                    "/illegitimate-notifications",
                    CITATION_NOTIFICATION,
                )
            return payload
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/illegitimate-notifications", exc)

    @tool
    def terminate_illegitimate_notification(self, notification_id: Optional[str] = None,
                                            termination_requested_at: Optional[str] = None,
                                            consulted_fda: bool = True, terminated_at: Optional[str] = None,
                                            partner_ids_notified: Optional[list] = None) -> dict:
        """Request and record termination of an illegitimate-product notification in consultation with FDA.

        Args:
            notification_id: Notification to terminate.
            termination_requested_at: ISO datetime termination was requested.
            consulted_fda: Termination must be done in consultation with FDA.
            terminated_at: ISO datetime termination took effect; when omitted the notification stays requested.
            partner_ids_notified: Partners notified of the termination.

        Returns:
            Dictionary with the terminated notification, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            notification = self.config.illegitimate_notifications.get(notification_id) if isinstance(notification_id, str) else None
            if notification is None:
                raise _Refusal(_err("ValidationException", "Unknown illegitimate notification", 404,
                                    "{} does not exist".format(notification_id),
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            if not isinstance(consulted_fda, bool):
                raise _Refusal(_err("ValidationException", "Invalid consulted_fda", 400,
                                    "consulted_fda must be a boolean",
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            if not consulted_fda:
                raise _Refusal(_err("ValidationException", "Termination requires FDA consultation", 400,
                                    "termination must be done in consultation with FDA",
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            if notification.status != "submitted":
                raise _Refusal(_err("StateTransitionException", "Notification is not in submitted status", 409,
                                    "{} status={}; only a submitted notification may be terminated".format(notification_id, notification.status),
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            if _parse_dt(termination_requested_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid termination_requested_at", 400,
                                    "termination_requested_at must be an ISO 8601 datetime",
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            if terminated_at is not None and _parse_dt(terminated_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid terminated_at", 400,
                                    "terminated_at must be an ISO 8601 datetime",
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            if partner_ids_notified is not None and not isinstance(partner_ids_notified, list):
                raise _Refusal(_err("ValidationException", "Invalid partner_ids_notified", 400,
                                    "partner_ids_notified must be an array when provided",
                                    "/illegitimate-notifications/{}/termination".format(notification_id)))
            partner_ids = list(partner_ids_notified or [])
            for partner_id in partner_ids:
                if not _is_nonempty_str(partner_id) or partner_id not in self.config.trading_partners:
                    raise _Refusal(_err("ValidationException", "Unknown partner", 400,
                                        "{} is not a registered trading partner".format(partner_id),
                                        "/illegitimate-notifications/{}/termination".format(notification_id)))
            notification.termination_requested_at = termination_requested_at
            notification.status = "termination_requested"
            notified = list(notification.partners_notified)
            if terminated_at is not None:
                notification.terminated_at = terminated_at
                notification.status = "terminated"
                for partner_id in partner_ids:
                    notified.append({"partner_id": partner_id, "notified_at": terminated_at, "channel": "email"})
                notification.partners_notified = notified
            return {
                "notification_id": notification.notification_id,
                "status": notification.status,
                "termination_requested_at": notification.termination_requested_at,
                "terminated_at": notification.terminated_at,
                "partners_notified": list(notification.partners_notified),
                "disposition": notification.disposition,
                "consulted_fda": True,
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/illegitimate-notifications/termination", exc)

    # ------------------------------------------------------------------
    # Returns
    # ------------------------------------------------------------------
    @tool
    def receive_customer_return(self, returning_partner_id: Optional[str] = None,
                                received_at: Optional[str] = None, lines: Optional[list] = None,
                                association_with_ti_ts: Optional[bool] = None,
                                transaction_statement_id: Optional[str] = None) -> dict:
        """Accept a return from a dispenser or repackager and route saleable lines to verification.

        Args:
            returning_partner_id: Dispenser/repackager returning product.
            received_at: ISO datetime the return was received.
            lines: [{gtin14, lot_number, expiration_date, serials[], quantity, saleable}].
            association_with_ti_ts: Whether the returned product can be associated with the TI/TS.
            transaction_statement_id: Transaction statement associated with the return.

        Returns:
            Dictionary with the created return, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            partner = self.config.trading_partners.get(returning_partner_id) if isinstance(returning_partner_id, str) else None
            if partner is None:
                raise _Refusal(_err("ValidationException", "Unknown returning partner", 404,
                                    "{} does not exist".format(returning_partner_id), "/customer-returns"))
            if partner.role not in ("dispenser", "repackager"):
                raise _Refusal(_err("ValidationException", "Returning partner cannot return product", 400,
                                    "{} has role {}; returns are accepted from a dispenser or repackager".format(partner.partner_id, partner.role),
                                    "/customer-returns"))
            if _parse_dt(received_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid received_at", 400,
                                    "received_at must be an ISO 8601 datetime", "/customer-returns"))
            if not isinstance(association_with_ti_ts, bool):
                raise _Refusal(_err("ValidationException", "Invalid association_with_ti_ts", 400,
                                    "association_with_ti_ts must be a boolean", "/customer-returns"))
            if not _is_optional_str(transaction_statement_id):
                raise _Refusal(_err("ValidationException", "Invalid transaction_statement_id", 400,
                                    "transaction_statement_id must be a string when provided", "/customer-returns"))
            if not isinstance(lines, list) or not lines:
                raise _Refusal(_err("ValidationException", "Missing return lines", 400,
                                    "lines must be a non-empty array", "/customer-returns"))
            prepared = []
            for index, line in enumerate(lines):
                if not isinstance(line, dict):
                    raise _Refusal(_err("ValidationException", "Invalid return line", 400,
                                        "lines[{}] must be an object".format(index), "/customer-returns"))
                gtin14 = line.get("gtin14")
                serials = line.get("serials")
                if not _is_nonempty_str(gtin14):
                    raise _Refusal(_err("ValidationException", "Invalid return line", 400,
                                        "lines[{}].gtin14 is required".format(index), "/customer-returns"))
                if not isinstance(serials, list) or not serials:
                    raise _Refusal(_err("ValidationException", "Invalid return line", 400,
                                        "lines[{}].serials must be a non-empty array".format(index), "/customer-returns"))
                for serial in serials:
                    if not _is_nonempty_str(serial):
                        raise _Refusal(_err("ValidationException", "Invalid serial", 400,
                                            "lines[{}] serials must be non-empty strings".format(index),
                                            "/customer-returns"))
                quantity = line.get("quantity", len(serials))
                if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
                    raise _Refusal(_err("ValidationException", "Invalid quantity", 400,
                                        "lines[{}].quantity must be a non-negative integer".format(index),
                                        "/customer-returns"))
                saleable = line.get("saleable", False)
                if not isinstance(saleable, bool):
                    raise _Refusal(_err("ValidationException", "Invalid saleable flag", 400,
                                        "lines[{}].saleable must be a boolean".format(index),
                                        "/customer-returns"))
                if saleable and not association_with_ti_ts:
                    raise _Refusal(_err("ValidationException", "Saleable return without TI/TS association", 400,
                                        "line gtin14 {} is marked saleable but association_with_ti_ts is false".format(gtin14),
                                        "/customer-returns", "21 U.S.C. 360eee-1(c)(1)(B)(i)(II)"))
                lot_number = line.get("lot_number")
                expiration_date = line.get("expiration_date")
                if not _is_optional_str(lot_number) or not _is_optional_str(expiration_date):
                    raise _Refusal(_err("ValidationException", "Invalid return line", 400,
                                        "lines[{}].lot_number/expiration_date must be strings when provided".format(index),
                                        "/customer-returns"))
                prepared.append(
                    ReturnLine(
                        gtin14=gtin14,
                        lot_number=lot_number if isinstance(lot_number, str) else "",
                        expiration_date=expiration_date if isinstance(expiration_date, str) else "",
                        serials=list(serials),
                        quantity=quantity,
                        saleable=saleable,
                    )
                )
            has_saleable = any(line.saleable for line in prepared)
            return_id = self._alloc_id(
                "customer_return", "RET-{}-{{:04d}}".format(self._today().year), "customer_returns"
            )
            record = CustomerReturn(
                return_id=return_id,
                returning_partner_id=partner.partner_id,
                received_at=received_at,
                lines=prepared,
                association_with_ti_ts=bool(association_with_ti_ts),
                transaction_statement_id=transaction_statement_id,
                history_begins_with_partner_id=self.config.distributor_profile.distributor_id,
                status="verification_pending" if has_saleable else "received",
                verification_request_id=None,
            )
            self.config.customer_returns[return_id] = record

            line_results = []
            first_saleable_item = None
            for line in prepared:
                statuses = []
                for serial in line.serials:
                    item = self._ensure_item(line.gtin14, serial, line.lot_number, line.expiration_date, received_at)
                    if line.saleable:
                        item.status = "returned_pending_verification"
                        item.location_gln = self._default_facility_gln()
                        item.custody_partner_id = self.config.distributor_profile.distributor_id
                        if first_saleable_item is None:
                            first_saleable_item = item
                    else:
                        item.status = "nonsaleable"
                        item.location_gln = self._default_facility_gln()
                        item.custody_partner_id = self.config.distributor_profile.distributor_id
                    statuses.append(item.status)
                line_results.append(
                    {
                        "gtin14": line.gtin14,
                        "lot_number": line.lot_number,
                        "expiration_date": line.expiration_date,
                        "serials": list(line.serials),
                        "quantity": line.quantity,
                        "saleable": line.saleable,
                        "item_status": statuses[0] if statuses else "",
                    }
                )

            if has_saleable and first_saleable_item is not None:
                manufacturer = self._manufacturer_partner()
                if manufacturer is not None:
                    request = self._make_verification_request(
                        counterparty_partner_id=manufacturer.partner_id,
                        item=first_saleable_item,
                        requested_at=received_at,
                        return_id=return_id,
                    )
                    record.verification_request_id = request.request_id

            payload = record.model_dump()
            payload["lines"] = line_results
            return payload
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/customer-returns", exc)

    @tool
    def verify_saleable_return(self, return_id: Optional[str] = None, outcome: Optional[str] = None,
                               verified_at: Optional[str] = None, sgtin: Optional[str] = None,
                               verification_request_id: Optional[str] = None) -> dict:
        """Record that returned product identifiers were verified before further distribution.

        Args:
            return_id: Return being verified, from receive_customer_return.
            outcome: verified | not_verified.
            verified_at: ISO datetime the verification was completed.
            sgtin: Specific item to verify; when omitted the outcome applies to all pending lines.
            verification_request_id: Verification request used for the check.

        Returns:
            Dictionary with the per-line outcomes, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            record = self.config.customer_returns.get(return_id) if isinstance(return_id, str) else None
            if record is None:
                raise _Refusal(_err("ValidationException", "Unknown customer return", 404,
                                    "{} does not exist".format(return_id),
                                    "/customer-returns/{}/verification".format(return_id)))
            if record.status in ("verified_saleable", "illegitimate"):
                raise _Refusal(_err("StateTransitionException", "Return already verified", 409,
                                    "{} status={}".format(return_id, record.status),
                                    "/customer-returns/{}/verification".format(return_id)))
            if outcome not in ("verified", "not_verified"):
                raise _Refusal(_err("ValidationException", "Unknown verification outcome", 400,
                                    "outcome must be verified or not_verified",
                                    "/customer-returns/{}/verification".format(return_id)))
            if _parse_dt(verified_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid verified_at", 400,
                                    "verified_at must be an ISO 8601 datetime",
                                    "/customer-returns/{}/verification".format(return_id)))
            if verification_request_id is not None and verification_request_id not in self.config.verification_requests:
                raise _Refusal(_err("ValidationException", "Unknown verification request", 404,
                                    "{} does not exist".format(verification_request_id),
                                    "/customer-returns/{}/verification".format(return_id)))
            target_serials = None
            if sgtin is not None:
                if not _is_nonempty_str(sgtin):
                    raise _Refusal(_err("ValidationException", "Invalid sgtin", 400,
                                        "sgtin must be a non-empty identifier",
                                        "/customer-returns/{}/verification".format(return_id)))
                matched_serial = None
                item = self._find_item(sgtin)
                if item is not None:
                    matched_serial = item.serial_number
                elif sgtin in [serial for line in record.lines for serial in line.serials]:
                    matched_serial = sgtin
                if matched_serial is None:
                    raise _Refusal(_err("ValidationException", "Unknown product identifier", 404,
                                        "{} is not part of return {}".format(sgtin, return_id),
                                        "/customer-returns/{}/verification".format(return_id)))
                target_serials = [matched_serial]

            results = []
            for line in record.lines:
                if not line.saleable:
                    results.append(
                        {
                            "gtin14": line.gtin14,
                            "serials": list(line.serials),
                            "outcome": "nonsaleable",
                            "item_status": "nonsaleable",
                        }
                    )
                    continue
                serials = list(line.serials)
                if target_serials is not None and not any(s in target_serials for s in serials):
                    results.append(
                        {
                            "gtin14": line.gtin14,
                            "serials": serials,
                            "outcome": "pending",
                            "item_status": "returned_pending_verification",
                        }
                    )
                    continue
                linked_investigation_id = None
                status_after = "on_hand_sellable" if outcome == "verified" else "quarantined"
                for serial in serials:
                    if target_serials is not None and serial not in target_serials:
                        continue
                    item = self._item_by_serial_gtin(serial, line.gtin14)
                    if item is None:
                        item = self._ensure_item(line.gtin14, serial, line.lot_number, line.expiration_date, verified_at)
                    if outcome == "verified":
                        item.status = "on_hand_sellable"
                        item.investigation_id = None
                        item.location_gln = self._default_facility_gln()
                        item.custody_partner_id = self.config.distributor_profile.distributor_id
                    else:
                        item.status = "quarantined"
                        item.location_gln = self._default_facility_gln()
                        item.custody_partner_id = self.config.distributor_profile.distributor_id
                if outcome == "not_verified":
                    product = self._product_for_gtin(line.gtin14)
                    items = [
                        self._item_by_serial_gtin(serial, line.gtin14) for serial in serials
                        if target_serials is None or serial in target_serials
                    ]
                    items = [item for item in items if item is not None]
                    investigation = self._new_investigation(
                        case_type="suspect_product",
                        product_id=product.product_id if product else "",
                        gtin14=line.gtin14,
                        serials=list(serials),
                        trigger="saleable_return_verification",
                        quarantine_gln=self._default_facility_gln(),
                        opened_at=verified_at,
                        items=items,
                        source_notes="saleable return {} product identifier not verified".format(return_id),
                    )
                    linked_investigation_id = investigation.investigation_id
                results.append(
                    {
                        "gtin14": line.gtin14,
                        "serials": serials,
                        "outcome": outcome,
                        "item_status": status_after,
                        "linked_investigation_id": linked_investigation_id,
                    }
                )

            record.history_begins_with_partner_id = self.config.distributor_profile.distributor_id
            if verification_request_id is not None:
                record.verification_request_id = verification_request_id
            record.status = "verified_saleable" if any(line.saleable for line in record.lines) else "nonsaleable"
            return {
                "return_id": record.return_id,
                "status": record.status,
                "verified_at": verified_at,
                "lines": results,
                "history_begins_with_partner_id": record.history_begins_with_partner_id,
                "basis_citation": CITATION_SALEABLE_RETURN,
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/customer-returns/verification", exc)

    # ------------------------------------------------------------------
    # Outbound
    # ------------------------------------------------------------------
    @tool
    def create_shipment(self, consignee_partner_id: Optional[str] = None, ship_from_gln: Optional[str] = None,
                        ship_to_gln: Optional[str] = None, parent_sscc: Optional[str] = None,
                        lines: Optional[list] = None, ship_date: Optional[str] = None) -> dict:
        """Build a draft outbound shipment with its TI/TS and reserve only sellable serials.

        Args:
            consignee_partner_id: Consignee, from list_trading_partners.
            ship_from_gln: Originating facility GLN.
            ship_to_gln: Destination GLN.
            parent_sscc: 18-digit logistic-unit identifier.
            lines: [{product_id, gtin14, lot_number, expiration_date, quantity, serials[]}].
            ship_date: Planned dispatch date.

        Returns:
            Dictionary with the draft shipment, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            consignee = self.config.trading_partners.get(consignee_partner_id) if isinstance(consignee_partner_id, str) else None
            if consignee is None:
                raise _Refusal(_err("NoSuchPartnerException", "Unknown trading partner", 404,
                                    "{} does not exist".format(consignee_partner_id), "/shipments"))
            consignee_fresh, consignee_reason = self._authorization_review(consignee)
            if not (consignee.authorized and consignee_fresh):
                raise _Refusal(_err("AuthorizationException", "Counterparty is not an authorized trading partner", 409,
                                    "{} is unauthorized: {}".format(consignee.partner_id, consignee_reason or "verification failed"),
                                    "/shipments", CITATION_ATP))
            if not isinstance(ship_from_gln, str) or ship_from_gln not in self._owned_glns():
                raise _Refusal(_err("ValidationException", "Invalid ship_from_gln", 400,
                                    "ship_from_gln must be a desk facility GLN", "/shipments"))
            if not _is_nonempty_str(ship_to_gln):
                raise _Refusal(_err("ValidationException", "Invalid ship_to_gln", 400,
                                    "ship_to_gln is required", "/shipments"))
            if not isinstance(parent_sscc, str) or re.match(r"^\d{18}$", parent_sscc) is None:
                raise _Refusal(_err("ValidationException", "Invalid parent SSCC", 400,
                                    "parent_sscc must be an 18-digit logistic-unit identifier", "/shipments"))
            if not isinstance(lines, list) or not lines:
                raise _Refusal(_err("ValidationException", "Missing shipment lines", 400,
                                    "lines must be a non-empty array", "/shipments"))
            prepared = []
            claimed = []
            for index, line in enumerate(lines):
                if not isinstance(line, dict):
                    raise _Refusal(_err("ValidationException", "Invalid shipment line", 400,
                                        "lines[{}] must be an object".format(index), "/shipments"))
                gtin14 = line.get("gtin14")
                serials = line.get("serials")
                if not _is_nonempty_str(gtin14):
                    raise _Refusal(_err("ValidationException", "Invalid shipment line", 400,
                                        "lines[{}].gtin14 is required".format(index), "/shipments"))
                if not isinstance(serials, list) or not serials:
                    raise _Refusal(_err("ValidationException", "Invalid shipment line", 400,
                                        "lines[{}].serials must be a non-empty array".format(index), "/shipments"))
                quantity = line.get("quantity", len(serials))
                if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 0:
                    raise _Refusal(_err("ValidationException", "Invalid quantity", 400,
                                        "lines[{}].quantity must be a non-negative integer".format(index), "/shipments"))
                for serial in serials:
                    if not _is_nonempty_str(serial):
                        raise _Refusal(_err("ValidationException", "Invalid serial", 400,
                                            "lines[{}] serials must be non-empty strings".format(index), "/shipments"))
                    if serial in claimed:
                        raise _Refusal(_err("ValidationException", "Duplicate serial", 400,
                                            "serial {} appears more than once in the shipment".format(serial), "/shipments"))
                    claimed.append(serial)
                prepared.append(
                    ShipmentLine(
                        product_id=line.get("product_id") if isinstance(line.get("product_id"), str) else "",
                        gtin14=gtin14,
                        lot_number=line.get("lot_number") if isinstance(line.get("lot_number"), str) else "",
                        expiration_date=line.get("expiration_date") if isinstance(line.get("expiration_date"), str) else "",
                        quantity=quantity,
                        serials=list(serials),
                    )
                )
            for serial in claimed:
                item = self._find_item(serial)
                if item is None:
                    raise _Refusal(_err("StateTransitionException", "Serial not held by the desk", 409,
                                        "serial {} is not in inventory".format(serial), "/shipments"))
                if item.status != "on_hand_sellable":
                    raise _Refusal(_err("StateTransitionException", "Serial is not sellable", 409,
                                        "serial {} has status {} and cannot be shipped".format(serial, item.status),
                                        "/shipments", CITATION_QUARANTINE))
                if item.gtin14 not in [line.gtin14 for line in prepared]:
                    raise _Refusal(_err("ValidationException", "Serial/product mismatch", 400,
                                        "serial {} belongs to GTIN-14 {}, not present in the lines".format(serial, item.gtin14),
                                        "/shipments"))
            if ship_date is not None and _parse_date(ship_date) is None:
                raise _Refusal(_err("ValidationException", "Invalid ship_date", 400,
                                    "ship_date must be an ISO date", "/shipments"))
            statement_date = ship_date if isinstance(ship_date, str) and ship_date else self._today().isoformat()
            shipment_id = self._alloc_id(
                "shipment", "SHIP-{}-{{:04d}}".format(self._today().year), "shipments"
            )
            statement = TransactionStatement(
                statement_id="TS-{}-{}".format(statement_date.replace("-", ""), shipment_id.split("-")[-1]),
                statement_date=statement_date,
                seller=self.config.distributor_profile.distributor_id,
                purchaser=consignee.partner_id,
                ti_fields={
                    "lot_number": prepared[0].lot_number,
                    "expiration_date": prepared[0].expiration_date,
                },
            )
            shipment = Shipment(
                shipment_id=shipment_id,
                consignee_partner_id=consignee.partner_id,
                ship_from_gln=ship_from_gln,
                ship_to_gln=ship_to_gln,
                parent_sscc=parent_sscc,
                lines=prepared,
                serial_count=len(claimed),
                transaction_statement=statement,
                status="draft",
                dispatched_at=None,
                epcis_document_id=None,
            )
            self.config.shipments[shipment_id] = shipment
            return shipment.model_dump()
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/shipments", exc)

    @tool
    def dispatch_shipment(self, shipment_id: Optional[str] = None, dispatched_at: Optional[str] = None,
                          capture_document: bool = True) -> dict:
        """Execute a draft shipment: move serials to shipped and capture the EPCIS events.

        Args:
            shipment_id: Draft shipment, from create_shipment.
            dispatched_at: ISO datetime of dispatch.
            capture_document: Whether to capture the EPCIS shipping/aggregation document.

        Returns:
            Dictionary with the dispatched shipment and capture summary, or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            shipment = self.config.shipments.get(shipment_id) if isinstance(shipment_id, str) else None
            if shipment is None:
                raise _Refusal(_err("ValidationException", "Unknown shipment", 404,
                                    "{} does not exist".format(shipment_id),
                                    "/shipments/{}/dispatch".format(shipment_id)))
            if shipment.status != "draft":
                raise _Refusal(_err("StateTransitionException", "Shipment is not in draft", 409,
                                    "{} status={}; only a draft shipment can be dispatched".format(shipment_id, shipment.status),
                                    "/shipments/{}/dispatch".format(shipment_id)))
            if _parse_dt(dispatched_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid dispatched_at", 400,
                                    "dispatched_at must be an ISO 8601 datetime",
                                    "/shipments/{}/dispatch".format(shipment_id)))
            if not isinstance(capture_document, bool):
                raise _Refusal(_err("ValidationException", "Invalid capture_document", 400,
                                    "capture_document must be a boolean",
                                    "/shipments/{}/dispatch".format(shipment_id)))
            consignee = self.config.trading_partners.get(shipment.consignee_partner_id)
            consignee_fresh, consignee_reason = (False, "unknown consignee") if consignee is None else self._authorization_review(consignee)
            if consignee is None or not (consignee.authorized and consignee_fresh):
                raise _Refusal(_err("AuthorizationException", "Counterparty is not an authorized trading partner", 409,
                                    "{} is unauthorized: {}".format(shipment.consignee_partner_id, consignee_reason or "verification failed"),
                                    "/shipments/{}/dispatch".format(shipment_id), CITATION_ATP))
            serials = [serial for line in shipment.lines for serial in line.serials]
            items = []
            for serial in serials:
                item = self._find_item(serial)
                if item is None or item.status != "on_hand_sellable":
                    raise _Refusal(_err("StateTransitionException", "Serial is not sellable", 409,
                                        "serial {} cannot be dispatched".format(serial),
                                        "/shipments/{}/dispatch".format(shipment_id), CITATION_QUARANTINE))
                items.append(item)
            offset = _offset_of(dispatched_at)
            capture = None
            document_id = None
            if capture_document:
                document_id = "DOC-{}-{}".format(
                    dispatched_at[:10].replace("-", ""), shipment.shipment_id.split("-")[-1]
                )
                raw_events = [
                    {
                        "type": "ObjectEvent",
                        "eventTime": dispatched_at,
                        "eventTimeZoneOffset": offset,
                        "action": "OBSERVE",
                        "bizStep": "urn:epcglobal:cbv:bizstep:shipping",
                        "disposition": "urn:epcglobal:cbv:disp:in_transit",
                        "epcList": [item.sgtin for item in items],
                        "readPoint": {"id": shipment.ship_from_gln},
                        "bizLocation": {"id": shipment.ship_from_gln},
                        "sourceList": [{"type": "owning_party", "source": self.config.distributor_profile.gln}],
                        "destinationList": [{"type": "owning_party", "destination": consignee.gln}],
                        "bizTransactionList": [
                            {"type": "inv", "bizTransaction": shipment.transaction_statement.statement_id},
                            {"type": "desadv", "bizTransaction": shipment.shipment_id},
                        ],
                    },
                    {
                        "type": "AggregationEvent",
                        "eventTime": dispatched_at,
                        "eventTimeZoneOffset": offset,
                        "action": "ADD",
                        "bizStep": "urn:epcglobal:cbv:bizstep:packing",
                        "disposition": "urn:epcglobal:cbv:disp:container_closed",
                        "parentID": shipment.parent_sscc,
                        "epcList": [item.sgtin for item in items],
                        "readPoint": {"id": shipment.ship_from_gln},
                        "bizLocation": {"id": shipment.ship_from_gln},
                        "bizTransactionList": [{"type": "inv", "bizTransaction": shipment.transaction_statement.statement_id}],
                    },
                ]
                capture = self._capture(raw_events)
            for item in items:
                item.status = "shipped"
                item.location_gln = shipment.ship_to_gln
                item.custody_partner_id = consignee.partner_id
                if capture_document:
                    for event_id in sorted(self.config.epcis_events):
                        event = self.config.epcis_events[event_id]
                        if event.event_time == dispatched_at and item.sgtin in event.epc_list:
                            item.last_event_id = event_id
            shipment.status = "dispatched"
            shipment.dispatched_at = dispatched_at
            shipment.epcis_document_id = document_id
            return {
                "shipment_id": shipment.shipment_id,
                "status": shipment.status,
                "dispatched_at": shipment.dispatched_at,
                "epcis_document_id": shipment.epcis_document_id,
                "capture": capture,
                "transaction_document": {
                    "format": "TI/TH/TS-export",
                    "record_count": len(shipment.lines),
                    "document_id": shipment.transaction_statement.statement_id,
                },
                "items_shipped": len(items),
            }
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/shipments/dispatch", exc)

    # ------------------------------------------------------------------
    # Regulator & annual reporting
    # ------------------------------------------------------------------
    @tool
    def list_regulator_requests(self, status: Optional[str] = None, agency: Optional[str] = None,
                                limit: int = 50, offset: int = 0) -> dict:
        """List inbound requests for information from FDA or a state board of pharmacy.

        Args:
            status: open | responded | overdue.
            agency: FDA | state_board_of_pharmacy.
            limit: Page size.
            offset: Page offset.

        Returns:
            Dictionary with regulator_requests, total, limit and offset, or a refusal envelope.
        """
        try:
            if status is not None and status not in REGULATOR_STATUSES:
                raise _Refusal(_err("ValidationException", "Unknown regulator request status", 400,
                                    "status must be one of {}".format(", ".join(REGULATOR_STATUSES)),
                                    "/regulator-requests"))
            if agency is not None and agency not in AGENCIES:
                raise _Refusal(_err("ValidationException", "Unknown agency", 400,
                                    "agency must be one of {}".format(", ".join(AGENCIES)), "/regulator-requests"))
            if not _is_valid_paging(limit, offset):
                raise _Refusal(_err("ValidationException", "Invalid paging", 400,
                                    "limit and offset must be non-negative integers", "/regulator-requests"))
            now = self._now()
            rows = []
            for request_id in sorted(self.config.regulator_requests):
                row = self.config.regulator_requests[request_id]
                effective = row.status
                due = _parse_dt(row.due_at)
                if effective == "open" and due is not None and now > due:
                    effective = "overdue"
                if status is not None and effective != status:
                    continue
                if agency is not None and row.agency != agency:
                    continue
                data = row.model_dump()
                data["status"] = effective
                rows.append(data)
            page, total = _page(rows, limit, offset)
            return {"regulator_requests": page, "total": total, "limit": limit, "offset": offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def respond_to_regulator_request(self, request_id: Optional[str] = None,
                                     responded_at: Optional[str] = None,
                                     document: Optional[dict] = None) -> dict:
        """File the TI/TH/TS export answering a regulator's request for information.

        Args:
            request_id: Regulator request being answered.
            responded_at: ISO datetime the response was filed.
            document: The TI/TH/TS export payload ({record_count, document_id, records[]}).

        Returns:
            Dictionary with the filed response (plus a warning when the clock was breached),
            or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            request = self.config.regulator_requests.get(request_id) if isinstance(request_id, str) else None
            if request is None:
                raise _Refusal(_err("ValidationException", "Unknown regulator request", 404,
                                    "{} does not exist".format(request_id),
                                    "/regulator-requests/{}/response".format(request_id)))
            if request.status == "responded":
                raise _Refusal(_err("StateTransitionException", "Regulator request already answered", 409,
                                    "{} was responded to at {}".format(request_id, request.responded_at),
                                    "/regulator-requests/{}/response".format(request_id)))
            if _parse_dt(responded_at) is None:
                raise _Refusal(_err("ValidationException", "Invalid responded_at", 400,
                                    "responded_at must be an ISO 8601 datetime",
                                    "/regulator-requests/{}/response".format(request_id)))
            if not isinstance(document, dict):
                raise _Refusal(_err("ValidationException", "Invalid response document", 400,
                                    "document must be an object with record_count and document_id",
                                    "/regulator-requests/{}/response".format(request_id)))
            record_count = document.get("record_count")
            document_id = document.get("document_id")
            if not isinstance(record_count, int) or isinstance(record_count, bool) or record_count < 0 \
                    or not _is_nonempty_str(document_id):
                raise _Refusal(_err("ValidationException", "Invalid response document", 400,
                                    "document.record_count must be a non-negative integer and document.document_id a string",
                                    "/regulator-requests/{}/response".format(request_id)))
            request.responded_at = responded_at
            request.response_document = ResponseDocument(
                format="TI/TH/TS-export", record_count=record_count, document_id=document_id
            )
            request.status = "responded"
            due = _parse_dt(request.due_at)
            late = due is not None and _parse_dt(responded_at) > due
            payload = {
                "request_id": request.request_id,
                "status": request.status,
                "responded_at": request.responded_at,
                "due_at": request.due_at,
                "response_document": request.response_document.model_dump(),
                "clock_status": "violated" if late else "met",
            }
            if late:
                payload["warning"] = _warn(
                    "ClockViolationException",
                    "Regulator response filed after the 1-business-day clock",
                    409,
                    "received_at {}, due_at {}, responded_at {}".format(request.received_at, request.due_at, responded_at),
                    "/regulator-requests/{}/response".format(request_id),
                    CITATION_REGULATOR,
                )
            return payload
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/regulator-requests/response", exc)

    @tool
    def file_annual_licensure_report(self, reporting_year: Optional[int] = None,
                                     facility_id: Optional[str] = None, license_lines: Optional[list] = None,
                                     disciplinary_action_disclosed: bool = False,
                                     submitted_at: Optional[str] = None,
                                     cder_direct_confirmation_number: Optional[str] = None,
                                     withdraw: bool = False) -> dict:
        """Submit, re-submit or withdraw the desk's annual licensure report for a facility.

        Args:
            reporting_year: Year being reported.
            facility_id: Facility being reported, from get_distributor_profile.
            license_lines: [{state, license_type, license_number, issued_on, expires_on}].
            disciplinary_action_disclosed: Whether significant disciplinary actions are disclosed.
            submitted_at: ISO datetime of the filing.
            cder_direct_confirmation_number: CDER Direct confirmation reference.
            withdraw: When true, withdraw the existing report instead of filing it.

        Returns:
            Dictionary with the report (plus a warning when filed outside the window), or a refusal envelope.
        """
        snapshot = self._snapshot()
        try:
            if not isinstance(reporting_year, int) or isinstance(reporting_year, bool) \
                    or reporting_year < 2000 or reporting_year > 2200:
                raise _Refusal(_err("ValidationException", "Invalid reporting year", 400,
                                    "reporting_year must be a plausible four-digit year", "/annual-licensure-reports"))
            if not isinstance(disciplinary_action_disclosed, bool) or not isinstance(withdraw, bool):
                raise _Refusal(_err("ValidationException", "Invalid boolean flag", 400,
                                    "disciplinary_action_disclosed and withdraw must be booleans",
                                    "/annual-licensure-reports"))
            if not _is_optional_str(cder_direct_confirmation_number):
                raise _Refusal(_err("ValidationException", "Invalid confirmation number", 400,
                                    "cder_direct_confirmation_number must be a string when provided",
                                    "/annual-licensure-reports"))
            facility = None
            for candidate in self.config.distributor_profile.facilities:
                if candidate.facility_id == facility_id:
                    facility = candidate
                    break
            if facility is None:
                raise _Refusal(_err("ValidationException", "Unknown facility", 404,
                                    "{} is not a desk facility".format(facility_id), "/annual-licensure-reports"))
            report_id = "ALR-{}-{}".format(reporting_year, facility_id)
            existing = self.config.annual_licensure_reports.get(report_id)
            window_opens = "{}-01-01".format(reporting_year)
            window_closes = "{}-03-31".format(reporting_year)
            if withdraw:
                if existing is None:
                    raise _Refusal(_err("ValidationException", "Unknown report", 404,
                                        "{} does not exist".format(report_id), "/annual-licensure-reports"))
                existing.status = "withdrawn"
                payload = existing.model_dump()
                payload["clock_status"] = "met"
                return payload
            if not isinstance(license_lines, list) or not license_lines:
                raise _Refusal(_err("ValidationException", "Missing license lines", 400,
                                    "license_lines must be a non-empty array", "/annual-licensure-reports"))
            prepared = []
            for index, line in enumerate(license_lines):
                if not isinstance(line, dict):
                    raise _Refusal(_err("ValidationException", "Invalid license line", 400,
                                        "license_lines[{}] must be an object".format(index), "/annual-licensure-reports"))
                for field in ("state", "license_type", "license_number", "issued_on", "expires_on"):
                    if not _is_nonempty_str(line.get(field)):
                        raise _Refusal(_err("ValidationException", "Invalid license line", 400,
                                            "license_lines[{}].{} is required".format(index, field), "/annual-licensure-reports"))
                if _parse_date(line["issued_on"]) is None or _parse_date(line["expires_on"]) is None:
                    raise _Refusal(_err("ValidationException", "Invalid license line dates", 400,
                                        "license_lines[{}] issued_on/expires_on must be ISO dates".format(index),
                                        "/annual-licensure-reports"))
                prepared.append(
                    LicenseLine(
                        state=line["state"],
                        license_type=line["license_type"],
                        license_number=line["license_number"],
                        issued_on=line["issued_on"],
                        expires_on=line["expires_on"],
                    )
                )
            stamp = submitted_at if submitted_at is not None else self._now_iso()
            parsed = _parse_dt(stamp)
            if parsed is None:
                raise _Refusal(_err("ValidationException", "Invalid submitted_at", 400,
                                    "submitted_at must be an ISO 8601 datetime", "/annual-licensure-reports"))
            if existing is None:
                existing = AnnualLicensureReport(
                    report_id=report_id,
                    reporting_year=reporting_year,
                    facility_id=facility_id,
                    license_lines=prepared,
                    disciplinary_action_disclosed=bool(disciplinary_action_disclosed),
                    window_opens=window_opens,
                    window_closes=window_closes,
                    status="submitted",
                    submitted_at=stamp,
                    cder_direct_confirmation_number=cder_direct_confirmation_number,
                )
                self.config.annual_licensure_reports[report_id] = existing
            else:
                existing.license_lines = prepared
                existing.disciplinary_action_disclosed = bool(disciplinary_action_disclosed)
                existing.window_opens = window_opens
                existing.window_closes = window_closes
                existing.status = "updated"
                existing.submitted_at = stamp
                existing.cder_direct_confirmation_number = cder_direct_confirmation_number
            opens = _parse_date(window_opens)
            closes = _parse_date(window_closes)
            late = parsed.date() < opens or parsed.date() > closes
            if not late:
                summary = self.config.distributor_profile.annual_report_last_submitted
                if summary is None or reporting_year >= summary.reporting_year:
                    self.config.distributor_profile.annual_report_last_submitted = AnnualReportSummary(
                        reporting_year=reporting_year,
                        submitted_at=stamp,
                        cder_direct_confirmation_number=cder_direct_confirmation_number or "",
                    )
            payload = existing.model_dump()
            payload["clock_status"] = "violated" if late else "met"
            payload["overdue"] = bool(late and parsed.date() > closes)
            if late:
                payload["warning"] = _warn(
                    "ClockViolationException",
                    "Annual licensure report filed outside the submission window",
                    409,
                    "window {}..{}, submitted_at {}".format(window_opens, window_closes, stamp),
                    "/annual-licensure-reports",
                    CITATION_ANNUAL,
                )
            return payload
        except _Refusal as refusal:
            self._restore(snapshot)
            return refusal.envelope
        except Exception as exc:
            self._restore(snapshot)
            return self._internal_error("/annual-licensure-reports", exc)

    # ------------------------------------------------------------------
    # Derived compliance
    # ------------------------------------------------------------------
    @tool
    def list_deadlines(self, include_met: bool = False, due_before: Optional[str] = None,
                       type: Optional[str] = None) -> dict:
        """Inspect the derived obligation inventory of every statutory clock.

        Args:
            include_met: Include deadlines already met.
            due_before: ISO datetime upper bound on due_at.
            type: Restrict to one deadline type.

        Returns:
            Dictionary with today and the sorted deadlines, or a refusal envelope.
        """
        try:
            if type is not None and type not in DEADLINE_TYPES:
                raise _Refusal(_err("ValidationException", "Unknown deadline type", 400,
                                    "type must be one of {}".format(", ".join(DEADLINE_TYPES)), "/deadlines"))
            if not isinstance(include_met, bool):
                raise _Refusal(_err("ValidationException", "Invalid include_met", 400,
                                    "include_met must be a boolean", "/deadlines"))
            cutoff = None
            if due_before is not None:
                if not isinstance(due_before, str):
                    raise _Refusal(_err("ValidationException", "Invalid due_before", 400,
                                        "due_before must be an ISO datetime or date", "/deadlines"))
                parsed = _parse_dt(due_before) or _parse_date(due_before)
                if parsed is None:
                    raise _Refusal(_err("ValidationException", "Invalid due_before", 400,
                                        "due_before must be an ISO datetime or date", "/deadlines"))
                if isinstance(parsed, date) and not isinstance(parsed, datetime):
                    cutoff = datetime(parsed.year, parsed.month, parsed.day, 23, 59, 59, tzinfo=timezone.utc)
                else:
                    cutoff = parsed
            rows = []
            for row in self._compose_deadlines():
                if type is not None and row["type"] != type:
                    continue
                if not include_met and row["status"] == "met":
                    continue
                if cutoff is not None:
                    due = _parse_dt(row["due_at"]) or _parse_date(row["due_at"])
                    if due is None:
                        continue
                    if isinstance(due, date) and not isinstance(due, datetime):
                        due = datetime(due.year, due.month, due.day, 23, 59, 59, tzinfo=timezone.utc)
                    if due > cutoff:
                        continue
                rows.append(row)
            return {"today": self.config.distributor_profile.today, "deadlines": rows}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return self._internal_error("/request", exc)

    @tool
    def check_compliance(self) -> dict:
        """Aggregate read-back of every DSCSA violation, open obligation and state summary.

        Returns:
            Dictionary with status, violations, open deadline count, retention gaps and a summary.
        """
        now = self._now()
        today = self._today()
        violations: List[dict] = []

        for shipment_id in sorted(self.config.shipments):
            shipment = self.config.shipments[shipment_id]
            if shipment.status == "cancelled":
                continue
            consignee = self.config.trading_partners.get(shipment.consignee_partner_id)
            if consignee is None or not consignee.authorized:
                violations.append(
                    {
                        "code": "unauthorized_partner_transaction",
                        "subject": "shipment {}".format(shipment_id),
                        "detail": "consignee {} is not an authorized trading partner".format(shipment.consignee_partner_id),
                        "basis_citation": CITATION_ATP,
                    }
                )
        for asn_id in sorted(self.config.advance_ship_notices):
            asn = self.config.advance_ship_notices[asn_id]
            if asn.status == "expected":
                continue
            supplier = self.config.trading_partners.get(asn.supplier_partner_id)
            if supplier is None or not supplier.authorized:
                violations.append(
                    {
                        "code": "unauthorized_partner_transaction",
                        "subject": "advance_ship_notice {}".format(asn_id),
                        "detail": "ownership accepted from unauthorized supplier {}".format(asn.supplier_partner_id),
                        "basis_citation": CITATION_ATP,
                    }
                )
            if asn.transaction_statement_id is None:
                violations.append(
                    {
                        "code": "accept_without_transaction_statement",
                        "subject": "advance_ship_notice {}".format(asn_id),
                        "detail": "ownership accepted without an associated transaction statement",
                        "basis_citation": "21 U.S.C. 360eee-1(c)(1)(A)(i)",
                    }
                )

        flagged_gtins = []
        for item_id in sorted(self.config.serialized_items):
            item = self.config.serialized_items[item_id]
            if item.status != "shipped" or item.gtin14 in flagged_gtins:
                continue
            product = self._product_for_gtin(item.gtin14)
            if product is None:
                flagged_gtins.append(item.gtin14)
                violations.append(
                    {
                        "code": "product_without_identifier_distributed",
                        "subject": "gtin14 {}".format(item.gtin14),
                        "detail": "shipped package carries no registered product identifier",
                        "basis_citation": "21 U.S.C. 360eee-1(c)(2)",
                    }
                )
            elif not product.product_identifier_required and not product.exemption_reference:
                flagged_gtins.append(item.gtin14)
                violations.append(
                    {
                        "code": "product_without_identifier_distributed",
                        "subject": "gtin14 {}".format(item.gtin14),
                        "detail": "product is exempt from the product identifier without a recorded exemption reference",
                        "basis_citation": "21 U.S.C. 360eee-1(c)(2)",
                    }
                )

        for return_id in sorted(self.config.customer_returns):
            row = self.config.customer_returns[return_id]
            if row.status not in ("received", "verification_pending"):
                continue
            for line in row.lines:
                if not line.saleable:
                    continue
                leaked = 0
                for serial in line.serials:
                    item = self._item_by_serial_gtin(serial, line.gtin14)
                    if item is not None and item.status == "on_hand_sellable":
                        leaked += 1
                if leaked:
                    violations.append(
                        {
                            "code": "return_distributed_without_verification",
                            "subject": "customer_return {}".format(return_id),
                            "detail": "{} serial(s) moved to on_hand_sellable before product-identifier verification".format(leaked),
                            "basis_citation": CITATION_SALEABLE_RETURN,
                        }
                    )

        for notification_id in sorted(self.config.illegitimate_notifications):
            notification = self.config.illegitimate_notifications[notification_id]
            submission = _parse_dt((notification.fda_submission or {}).get("submitted_at"))
            due = _parse_dt(notification.fda_notification_due_at)
            if due is None:
                continue
            if submission is not None and submission > due:
                violations.append(
                    {
                        "code": "illegitimate_notification_late",
                        "subject": "illegitimate_notification {}".format(notification_id),
                        "detail": "FDA 3911 submitted at {} against a {} clock".format(
                            notification.fda_submission.get("submitted_at"), notification.fda_notification_due_at
                        ),
                        "basis_citation": CITATION_NOTIFICATION,
                    }
                )
            elif submission is None and now > due:
                violations.append(
                    {
                        "code": "illegitimate_notification_late",
                        "subject": "illegitimate_notification {}".format(notification_id),
                        "detail": "24-hour FDA notification clock expired at {} with no submission".format(
                            notification.fda_notification_due_at
                        ),
                        "basis_citation": CITATION_NOTIFICATION,
                    }
                )

        for request_id in sorted(self.config.verification_requests):
            request = self.config.verification_requests[request_id]
            due = _parse_dt(request.response_due_at)
            if request.status == "sent" and due is not None and now > due:
                violations.append(
                    {
                        "code": "verification_response_overdue",
                        "subject": "verification_request {}".format(request_id),
                        "detail": "no answer recorded before {}".format(request.response_due_at),
                        "basis_citation": CITATION_VERIFICATION,
                    }
                )

        for request_id in sorted(self.config.regulator_requests):
            request = self.config.regulator_requests[request_id]
            if request.status != "responded":
                due = _parse_dt(request.due_at)
                if due is not None and now > due:
                    violations.append(
                        {
                            "code": "regulator_response_overdue",
                            "subject": "regulator_request {}".format(request_id),
                            "detail": "request due {} is unanswered".format(request.due_at),
                            "basis_citation": CITATION_REGULATOR,
                        }
                    )
            else:
                answered = _parse_dt(request.responded_at)
                due = _parse_dt(request.due_at)
                if answered is not None and due is not None and answered > due:
                    violations.append(
                        {
                            "code": "regulator_response_overdue",
                            "subject": "regulator_request {}".format(request_id),
                            "detail": "answered at {} against a {} clock".format(request.responded_at, request.due_at),
                            "basis_citation": CITATION_REGULATOR,
                        }
                    )

        for facility in self.config.distributor_profile.facilities:
            window_close = date(today.year, 3, 31)
            filed = [
                report
                for report in self.config.annual_licensure_reports.values()
                if report.facility_id == facility.facility_id
                and report.reporting_year == today.year
                and report.status in ("submitted", "updated")
            ]
            summary = self.config.distributor_profile.annual_report_last_submitted
            covered = bool(filed) or (summary is not None and summary.reporting_year == today.year)
            if today > window_close and not covered:
                violations.append(
                    {
                        "code": "annual_licensure_report_missing",
                        "subject": "facility {}".format(facility.facility_id),
                        "detail": "no annual licensure report on file for {}".format(today.year),
                        "basis_citation": CITATION_ANNUAL,
                    }
                )

        retention_gaps = 0
        for investigation_id in sorted(self.config.investigations):
            row = self.config.investigations[investigation_id]
            if not row.records_retention_until:
                continue
            retention = _parse_date(row.records_retention_until)
            if retention is not None and retention < today and not row.finding_notes:
                retention_gaps += 1
                violations.append(
                    {
                        "code": "records_retention_missing",
                        "subject": "suspect_investigation {}".format(investigation_id),
                        "detail": "retention window passed on {} without the underlying record".format(
                            row.records_retention_until
                        ),
                        "basis_citation": CITATION_RETENTION,
                    }
                )

        for event_id in sorted(self.config.epcis_events):
            event = self.config.epcis_events[event_id]
            if not event.biz_step or "shipping" not in event.biz_step:
                continue
            for epc in event.epc_list:
                item = self._find_item(epc)
                if item is not None and item.status in ("quarantined", "illegitimate", "returned_pending_verification"):
                    violations.append(
                        {
                            "code": "quarantined_product_dispatched",
                            "subject": "epcis_event {}".format(event_id),
                            "detail": "item {} included in a shipping event while {}".format(
                                item.serial_number, item.status
                            ),
                            "basis_citation": CITATION_QUARANTINE,
                        }
                    )
                    break

        for event_id in sorted(self.config.epcis_events):
            event = self.config.epcis_events[event_id]
            recorded = _parse_dt(event.record_time)
            happened = _parse_dt(event.event_time)
            if recorded is None or happened is None:
                continue
            if (recorded - happened) > timedelta(hours=CAPTURE_LATENCY_THRESHOLD_HOURS):
                violations.append(
                    {
                        "code": "capture_latency_warning",
                        "subject": "epcis_event {}".format(event_id),
                        "detail": "record_time {} lags event_time {} by more than {} hours".format(
                            event.record_time, event.event_time, CAPTURE_LATENCY_THRESHOLD_HOURS
                        ),
                        "basis_citation": "GS1 EPCIS 2.0 recordTime semantics",
                    }
                )

        violations.sort(key=lambda row: (row["code"], row["subject"], row["detail"]))
        deadlines = self._compose_deadlines()
        open_deadlines = [row for row in deadlines if row["status"] != "met"]
        unauthorized = 0
        for partner_id in sorted(self.config.trading_partners):
            partner = self.config.trading_partners[partner_id]
            if not partner.authorized or not self._authorization_review(partner)[0]:
                unauthorized += 1
        open_investigations = 0
        for investigation_id in sorted(self.config.investigations):
            if self.config.investigations[investigation_id].status in ("open", "verification_pending"):
                open_investigations += 1
        active_notifications = 0
        for notification_id in sorted(self.config.illegitimate_notifications):
            if self.config.illegitimate_notifications[notification_id].status in ("pending", "submitted", "termination_requested"):
                active_notifications += 1
        recent_events = 0
        window_start = now - timedelta(days=30)
        for event_id in sorted(self.config.epcis_events):
            happened = _parse_dt(self.config.epcis_events[event_id].event_time)
            if happened is not None and happened >= window_start:
                recent_events += 1

        return {
            "status": "violations_found" if violations else "compliant",
            "generated_at": self._now_iso(),
            "today": self.config.distributor_profile.today,
            "violations": violations,
            "open_deadlines": len(open_deadlines),
            "records_retention_gaps": retention_gaps,
            "summary": {
                "trading_partners": len(self.config.trading_partners),
                "unauthorized_partners": unauthorized,
                "serialized_items": len(self.config.serialized_items),
                "open_investigations": open_investigations,
                "active_notifications": active_notifications,
                "captured_events_30d": recent_events,
            },
        }


TOOL_CLASS = WholesaleDrugTraceabilityDesk
