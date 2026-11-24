"""Larkspur Community Pharmacy (PHM-014) pharmacist-manager console.

State module plus agent tools for the Larkspur, Indiana 2026 summer fill cycle:
prescription intake, claim submission, dispensing, replenishment and courier
delivery coordination for one pharmacy operator.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared network constants
# ---------------------------------------------------------------------------

PHARMACY_ID = "PHM-014"
PLAN_ID = "PBM-441"
WHOLESALER_ACCOUNT_ID = "WHL-118"
COURIER_ACCOUNT_ID = "CRL-032"
PRESCRIBER_ID = "PRS-2207"
LOCAL_TIME_ZONE = "America/Indiana/Indianapolis"
INITIAL_TIME = "2026-08-03T13:00:00+00:00"

QuantityUnit = Literal["tablet", "capsule", "ml", "gram", "patch", "vial"]
QUANTITY_UNITS = ["tablet", "capsule", "ml", "gram", "patch", "vial"]


# ---------------------------------------------------------------------------
# Small deterministic helpers (time, money, conversion)
# ---------------------------------------------------------------------------


def _refusal(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


class _ToolError(Exception):
    """Internal refusal raised inside a tool body."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def response(self) -> dict:
        return _refusal(self.code, self.message, self.field)


def _parse_ts(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an ISO 8601 UTC instant.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an ISO 8601 UTC instant; got {value!r}.", field)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return date(year, month, first_sunday + 7 * (n - 1))


def _local_dt(moment: datetime) -> datetime:
    """America/Indiana/Indianapolis wall clock for a UTC instant (US DST rules)."""
    utc = moment.astimezone(timezone.utc)
    year = utc.year
    start = datetime(_nth_sunday(year, 3, 2).year, 3, _nth_sunday(year, 3, 2).day, 7, 0, tzinfo=timezone.utc)
    end_day = _nth_sunday(year, 11, 1)
    end = datetime(end_day.year, 11, end_day.day, 6, 0, tzinfo=timezone.utc)
    offset = -4 if start <= utc < end else -5
    return utc + timedelta(hours=offset)


def _local_date_of(moment: datetime) -> date:
    return _local_dt(moment).date()


def _as_date(value: object, field: str) -> date:
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD calendar date.", field)
    text = value.strip()
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD calendar date; got {value!r}.", field)
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a real calendar date in YYYY-MM-DD form; got {value!r}.", field)


def _as_int(value: object, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be at least {minimum}; got {value}.", field)
    if maximum is not None and value > maximum:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be at most {maximum}; got {value}.", field)
    return value


def _as_text(value: object, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a string.", field)
    if not allow_empty and not value.strip():
        raise _ToolError("VALIDATION_ERROR", f"{field} must not be empty.", field)
    return value


def _as_optional_text(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _as_text(value, field, allow_empty=True)


def _as_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a boolean.", field)
    return value


def _as_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a finite number.", field)
    return number


def _as_optional_number(value: object, field: str) -> Optional[float]:
    if value is None:
        return None
    return _as_number(value, field)


def _to_cents(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a USD amount (number with at most two decimals).", field)
    if isinstance(value, float) and not math.isfinite(value):
        raise _ToolError("VALIDATION_ERROR", f"{field} must be a finite USD amount.", field)
    amount = Decimal(str(value))
    if amount != amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP):
        raise _ToolError(
            "VALIDATION_ERROR",
            f"{field} must be a USD amount with at most two decimal places; got {value!r}.",
            field,
        )
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def _nonneg_cents(value: object, field: str) -> int:
    cents = _to_cents(value, field)
    if cents < 0:
        raise _ToolError("VALIDATION_ERROR", f"{field} must be zero or greater; got {value!r}.", field)
    return cents


def _usd(cents: int) -> float:
    return float(Decimal(cents).scaleb(-2))


def _rx_key(prescription_id: str, prescription_version: int) -> str:
    return f"{prescription_id}::{prescription_version}"


def _rr_key(renewal_request_id: str, renewal_request_version: int) -> str:
    return f"{renewal_request_id}::{renewal_request_version}"


def _rrd_key(renewal_request_id: str, renewal_request_version: int, decision_version: int) -> str:
    return f"{renewal_request_id}::{renewal_request_version}::{decision_version}"


def _claim_key(claim_id: str, claim_version: int) -> str:
    return f"{claim_id}::{claim_version}"


def _claimd_key(claim_id: str, claim_version: int, decision_version: int) -> str:
    return f"{claim_id}::{claim_version}::{decision_version}"


def _po_key(purchase_order_id: str, order_version: int) -> str:
    return f"{purchase_order_id}::{order_version}"


def _ship_key(shipment_id: str, shipment_version: int) -> str:
    return f"{shipment_id}::{shipment_version}"


def _del_key(delivery_id: str, request_version: int) -> str:
    return f"{delivery_id}::{request_version}"


def _conf_key(delivery_id: str, request_version: int, confirmation_version: int) -> str:
    return f"{delivery_id}::{request_version}::{confirmation_version}"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class PharmacyRef(BaseModel):
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Pharmacy identifier carried on every pharmacy wire.")
    name: str = Field(default="Larkspur Community Pharmacy", description="Pharmacy trading name.")
    city: str = Field(default="Larkspur", description="City of the pharmacy.")
    state: str = Field(default="IN", description="Two-letter state of the pharmacy.")
    time_zone: str = Field(default=LOCAL_TIME_ZONE, description="IANA time zone used for every local calendar value.")


class PartyRef(BaseModel):
    party_id: str = Field(default="", description="Business identifier of the trading partner.")
    name: str = Field(default="", description="Trading partner name.")


class DrugRef(BaseModel):
    drug_ndc: str = Field(default="", description="11-digit NDC stored verbatim.")
    drug_name: str = Field(default="", description="Labeled drug name.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Unit in which the drug is counted.")
    unit_cost_cents: int = Field(default=0, ge=0, description="Acquisition cost in integer cents per unit.")
    dispensing_fee_cents: int = Field(default=0, ge=0, description="Local dispensing fee in integer cents.")


class AddressRef(BaseModel):
    delivery_address_id: str = Field(default="", description="Address file key cited on delivery requests.")
    patient_id: str = Field(default="", description="Pseudonymous patient owning the address.")
    line1: str = Field(default="", description="Street line.")
    city: str = Field(default="", description="City.")
    state: str = Field(default="", description="Two-letter state.")
    postal_code: str = Field(default="", description="Postal code.")


class RejectCodeRef(BaseModel):
    reject_code: str = Field(default="", description="NCPDP-style claim reject code.")
    description: str = Field(default="", description="Published description of the reject code.")


class ReferenceCatalog(BaseModel):
    pharmacy: PharmacyRef = Field(
        default_factory=PharmacyRef, description="PHM-014 Larkspur Community Pharmacy identity and local time zone."
    )
    plan: PartyRef = Field(
        default_factory=lambda: PartyRef(party_id=PLAN_ID, name="Wabash Standard 2026"),
        description="PBM-441 benefit plan adjudicating pharmacy claims.",
    )
    wholesaler_account: PartyRef = Field(
        default_factory=lambda: PartyRef(party_id=WHOLESALER_ACCOUNT_ID, name="Kettle Wholesale Drug"),
        description="WHL-118 wholesale account receiving purchase orders.",
    )
    courier_account: PartyRef = Field(
        default_factory=lambda: PartyRef(party_id=COURIER_ACCOUNT_ID, name="Blue River Courier"),
        description="CRL-032 courier account receiving delivery requests.",
    )
    prescriber: PartyRef = Field(
        default_factory=lambda: PartyRef(party_id=PRESCRIBER_ID, name="Larkspur Family Practice"),
        description="PRS-2207 clinic that authors prescriptions and renewal decisions.",
    )
    drugs: List[DrugRef] = Field(
        default_factory=lambda: [
            DrugRef(
                drug_ndc="00093-7180-56",
                drug_name="Metformin HCl 500 mg tablet",
                quantity_unit="tablet",
                unit_cost_cents=8,
                dispensing_fee_cents=125,
            )
        ],
        description="Drug file rows keyed by NDC; supply acquisition cost and dispensing fee.",
    )
    addresses: List[AddressRef] = Field(
        default_factory=lambda: [
            AddressRef(
                delivery_address_id="ADDR-008431-01",
                patient_id="PT-008431",
                line1="1427 Wren Street",
                city="Larkspur",
                state="IN",
                postal_code="46077",
            )
        ],
        description="Delivery address rows keyed by address identifier.",
    )
    reject_codes: List[RejectCodeRef] = Field(
        default_factory=lambda: [
            RejectCodeRef(reject_code="70", description="Product/Service Not Covered"),
            RejectCodeRef(reject_code="75", description="Prior Authorization Required"),
            RejectCodeRef(reject_code="76", description="Plan Limitations Exceeded"),
            RejectCodeRef(reject_code="79", description="Refill-Too-Soon"),
            RejectCodeRef(reject_code="82", description="Claim is Post-Dated"),
            RejectCodeRef(reject_code="83", description="Duplicate Paid/Captured Claim"),
            RejectCodeRef(reject_code="85", description="Claim Not Processed"),
            RejectCodeRef(reject_code="88", description="DUR Reject Error"),
        ],
        description="Display-only catalogue of standard reject codes; any code received is retained verbatim.",
    )
    quantity_units: List[str] = Field(
        default_factory=lambda: list(QUANTITY_UNITS),
        description="Closed vocabulary of quantity units.",
    )


class PrescriptionVersion(BaseModel):
    prescription_id: str = Field(default="", description="Clinic business identifier of the prescription.")
    prescription_version: int = Field(default=1, ge=1, description="Version number; highest stored version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior version replaced; null only for version 1."
    )
    patient_id: str = Field(default="", description="Pseudonymous patient identifier.")
    prescriber_id: str = Field(default=PRESCRIBER_ID, description="Prescriber reference carried on the wire.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Receiving pharmacy; must be PHM-014.")
    drug_ndc: str = Field(default="", description="11-digit NDC stored verbatim, never re-punctuated.")
    drug_name: str = Field(default="", description="Labeled drug name carried verbatim.")
    quantity: int = Field(default=1, ge=1, description="Prescribed quantity in quantity_unit.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Closed unit vocabulary.")
    directions: str = Field(default="", description="Sig text carried verbatim.")
    refills_authorized: int = Field(default=0, ge=0, description="Refills beyond the original fill.")
    written_date: str = Field(default="", description="Local written date, YYYY-MM-DD.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(default="ACTIVE", description="CANCELLED ends the prescription_id.")
    priority: Literal["ROUTINE", "URGENT"] = Field(default="ROUTINE", description="Fill priority.")
    notes: Optional[str] = Field(default=None, description="Clinic note carried verbatim; null means none.")
    received_at: str = Field(default=INITIAL_TIME, description="UTC instant the pharmacy stored this version.")


class RenewalRequest(BaseModel):
    renewal_request_id: str = Field(default="", description="Pharmacy business identifier of the renewal request.")
    renewal_request_version: int = Field(default=1, ge=1, description="Highest stored version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior request version; null only for version 1.")
    prescription_id: str = Field(default="", description="Prescription the request concerns.")
    prescription_version: int = Field(default=1, ge=1, description="Exact prescription version cited.")
    patient_id: str = Field(default="", description="Patient derived from the cited prescription version.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    prescriber_id: str = Field(default=PRESCRIBER_ID, description="Prescriber derived from the prescription version.")
    reason: Literal["NO_REFILLS_REMAINING", "CLARIFY_DIRECTIONS", "DOSE_CHANGE_REQUEST", "LOST_PRESCRIPTION"] = Field(
        default="NO_REFILLS_REMAINING", description="Closed renewal reason vocabulary."
    )
    requested_refills: int = Field(default=1, ge=1, description="Refills asked for; at least 1.")
    requested_at: str = Field(default=INITIAL_TIME, description="UTC instant this request version was exported.")
    status: Literal["OPEN", "CANCELLED"] = Field(default="OPEN", description="A CANCELLED request grants nothing.")
    notes: Optional[str] = Field(default=None, description="Free-text note; null means none.")


class RenewalDecision(BaseModel):
    renewal_request_id: str = Field(default="", description="Request answered.")
    renewal_request_version: int = Field(default=1, ge=1, description="Exact request version answered.")
    decision_version: int = Field(default=1, ge=1, description="Highest version is the current decision.")
    supersedes_decision_version: Optional[int] = Field(
        default=None, description="Prior decision version; null only for decision version 1."
    )
    prescription_id: str = Field(default="", description="Prescription named by the decision.")
    prescription_version: int = Field(default=1, ge=1, description="Prescription version named by the decision.")
    patient_id: str = Field(default="", description="Patient named by the decision.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    prescriber_id: str = Field(default=PRESCRIBER_ID, description="Prescriber named by the decision.")
    decision: Literal["APPROVED", "DENIED", "CHANGE_REQUIRED"] = Field(
        default="DENIED", description="Renewal decision outcome."
    )
    authorized_refills: int = Field(default=0, ge=0, description="Refills granted; zero unless APPROVED.")
    expires_on: Optional[str] = Field(default=None, description="Local expiry date for APPROVED; null otherwise.")
    denial_reason: Optional[str] = Field(default=None, description="Reason text for DENIED or CHANGE_REQUIRED.")
    decided_at: str = Field(default=INITIAL_TIME, description="UTC decision instant.")
    received_at: str = Field(default=INITIAL_TIME, description="UTC instant the pharmacy stored the decision.")

    @model_validator(mode="after")
    def _check_outcome(self) -> "RenewalDecision":
        if self.decision == "APPROVED":
            if self.expires_on is None:
                raise ValueError("APPROVED renewal decision requires expires_on")
            if self.denial_reason is not None:
                raise ValueError("APPROVED renewal decision requires a null denial_reason")
        else:
            if self.authorized_refills != 0:
                raise ValueError("DENIED or CHANGE_REQUIRED renewal decision requires authorized_refills 0")
            if self.expires_on is not None:
                raise ValueError("DENIED or CHANGE_REQUIRED renewal decision requires a null expires_on")
            if not self.denial_reason:
                raise ValueError("DENIED or CHANGE_REQUIRED renewal decision requires a denial_reason")
        return self


class DispenseRecord(BaseModel):
    dispense_id: str = Field(default="", description="Local dispense identifier.")
    prescription_id: str = Field(default="", description="Prescription filled.")
    prescription_version: int = Field(default=1, ge=1, description="Exact prescription version filled.")
    patient_id: str = Field(default="", description="Patient from the prescription version.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    drug_ndc: str = Field(default="", description="NDC of the consumed lot.")
    drug_name: str = Field(default="", description="Drug name of the consumed lot.")
    quantity_dispensed: int = Field(default=1, ge=1, description="Integer quantity taken from the lot.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Unit from the prescription version.")
    days_supply: int = Field(default=1, ge=1, description="Integer days supplied; matches the applied claim.")
    fill_number: int = Field(default=0, ge=0, le=99, description="0 for the original fill, 1-99 for refills.")
    fill_date: str = Field(default="", description="Local fill date; matches the applied claim.")
    dispensed_at: str = Field(default=INITIAL_TIME, description="UTC instant the fill was recorded.")
    lot_id: str = Field(default="", description="Inventory lot consumed.")
    lot_number: str = Field(default="", description="Manufacturer lot number of the consumed lot.")
    expiration_date: str = Field(default="", description="Expiration date of the consumed lot.")
    ingredient_cost_cents: int = Field(default=0, ge=0, description="Lot unit cost times quantity, in integer cents.")
    dispensing_fee_cents: int = Field(default=0, ge=0, description="Local dispensing fee in integer cents.")
    patient_pay_collected_cents: int = Field(default=0, ge=0, description="Patient pay copied from the PAID decision.")
    claim_id: str = Field(default="", description="Claim applied.")
    claim_version: int = Field(default=1, ge=1, description="Claim version applied.")
    decision_version: int = Field(default=1, ge=1, description="Decision version applied.")
    status: Literal["DISPENSED", "VOIDED"] = Field(default="DISPENSED", description="Voiding restores stock and the fill slot.")
    voided_reason: Optional[str] = Field(default=None, description="Reason supplied when voided.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant of voiding.")


class PharmacyClaim(BaseModel):
    claim_id: str = Field(default="", description="Pharmacy business identifier of the claim.")
    claim_version: int = Field(default=1, ge=1, description="A resubmission is a higher claim_version.")
    supersedes_claim_version: Optional[int] = Field(default=None, description="Prior claim version; null only for version 1.")
    prescription_id: str = Field(default="", description="Prescription being billed.")
    prescription_version: int = Field(default=1, ge=1, description="Exact prescription version billed.")
    patient_id: str = Field(default="", description="Patient from the prescription version.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    plan_id: str = Field(default=PLAN_ID, description="Always PBM-441.")
    drug_ndc: str = Field(default="", description="NDC submitted, stored verbatim.")
    quantity: int = Field(default=1, ge=1, description="Planned fill quantity; a dispense must match it.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Unit from the prescription version.")
    days_supply: int = Field(default=1, ge=1, description="Planned days supply; a dispense must match it.")
    fill_date: str = Field(default="", description="Local fill date assigned at submission.")
    ingredient_cost_cents: int = Field(default=0, ge=0, description="Drug file unit cost times quantity, in cents.")
    dispensing_fee_cents: int = Field(default=0, ge=0, description="Local dispensing fee in cents.")
    submitted_charge_cents: int = Field(default=0, ge=0, description="Ingredient cost plus dispensing fee, in cents.")
    submitted_at: str = Field(default=INITIAL_TIME, description="UTC instant of submission.")


class ClaimDecision(BaseModel):
    claim_id: str = Field(default="", description="Claim being decided.")
    claim_version: int = Field(default=1, ge=1, description="Exact claim version decided.")
    decision_version: int = Field(default=1, ge=1, description="Highest version is current for that claim version.")
    supersedes_decision_version: Optional[int] = Field(
        default=None, description="Prior decision version; null only for decision version 1."
    )
    patient_id: str = Field(default="", description="Patient named by the decision; must match the claim.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    plan_id: str = Field(default=PLAN_ID, description="Always PBM-441.")
    status: Literal["PAID", "REJECTED"] = Field(default="REJECTED", description="Benefit outcome.")
    plan_pay_cents: int = Field(default=0, ge=0, description="Plan payment in integer cents, recorded verbatim.")
    patient_pay_cents: int = Field(default=0, ge=0, description="Patient pay in integer cents, recorded verbatim.")
    reject_code: Optional[str] = Field(default=None, description="PBM reject code retained verbatim; null for PAID.")
    reject_reason: Optional[str] = Field(default=None, description="PBM reject description; null for PAID.")
    payment_reference: Optional[str] = Field(default=None, description="Payer payment reference; null for REJECTED.")
    adjudicated_at: str = Field(default=INITIAL_TIME, description="UTC adjudication instant.")
    received_at: str = Field(default=INITIAL_TIME, description="UTC instant the pharmacy stored the decision.")

    @model_validator(mode="after")
    def _check_outcome(self) -> "ClaimDecision":
        if self.status == "PAID":
            if not self.payment_reference:
                raise ValueError("PAID claim decision requires a payment_reference")
            if self.reject_code is not None or self.reject_reason is not None:
                raise ValueError("PAID claim decision requires null reject_code and reject_reason")
        else:
            if self.plan_pay_cents != 0 or self.patient_pay_cents != 0:
                raise ValueError("REJECTED claim decision requires plan_pay 0 and patient_pay 0")
            if not self.reject_code or not self.reject_reason:
                raise ValueError("REJECTED claim decision requires reject_code and reject_reason")
            if self.payment_reference is not None:
                raise ValueError("REJECTED claim decision requires a null payment_reference")
        return self


class PurchaseOrderLine(BaseModel):
    line_number: int = Field(default=1, ge=1, description="Line position assigned 1..n.")
    drug_ndc: str = Field(default="", description="NDC ordered.")
    drug_name: str = Field(default="", description="Drug name from the drug file.")
    quantity_ordered: int = Field(default=1, ge=1, description="Integer quantity ordered.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Unit from the drug file.")
    unit_cost_cents: int = Field(default=0, ge=0, description="Unit cost in integer cents from the drug file.")


class PurchaseOrder(BaseModel):
    purchase_order_id: str = Field(default="", description="Pharmacy business identifier of the order.")
    order_version: int = Field(default=1, ge=1, description="Each correction or cancellation is a higher version.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior order version; null only for version 1.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    distributor_account_id: str = Field(default=WHOLESALER_ACCOUNT_ID, description="Always WHL-118.")
    line_items: List[PurchaseOrderLine] = Field(default_factory=list, description="Order lines (>= 1 when SUBMITTED).")
    order_total_cents: int = Field(default=0, ge=0, description="Sum of quantity times unit cost, in integer cents.")
    requested_delivery_date: str = Field(default="", description="Local requested delivery date, YYYY-MM-DD.")
    submitted_at: str = Field(default=INITIAL_TIME, description="UTC instant of submission.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(default="SUBMITTED", description="CANCELLED retires the order.")
    notes: Optional[str] = Field(default=None, description="Free-text note; null means none.")


class ShipmentLine(BaseModel):
    line_number: int = Field(default=1, ge=1, description="Order line this shipment line fulfils.")
    drug_ndc: str = Field(default="", description="NDC shipped.")
    quantity_shipped: int = Field(default=0, ge=0, description="Integer quantity shipped.")
    quantity_backordered: int = Field(default=0, ge=0, description="Integer quantity backordered.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Unit of the shipped quantity.")
    lot_number: Optional[str] = Field(default=None, description="Manufacturer lot; null only when quantity_shipped is 0.")
    expiration_date: Optional[str] = Field(default=None, description="Lot expiry; null only when quantity_shipped is 0.")


class ShipmentConfirmation(BaseModel):
    purchase_order_id: str = Field(default="", description="Order this shipment fulfils.")
    order_version: int = Field(default=1, ge=1, description="Exact order version cited.")
    shipment_id: str = Field(default="", description="Wholesaler shipment identifier.")
    shipment_version: int = Field(default=1, ge=1, description="Highest version is current for the shipment_id.")
    supersedes_shipment_version: Optional[int] = Field(
        default=None, description="Prior shipment version; null only for version 1."
    )
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    distributor_account_id: str = Field(default=WHOLESALER_ACCOUNT_ID, description="Always WHL-118.")
    carrier: str = Field(default="", description="Named physical carrier taking custody at shipped_at.")
    tracking_number: str = Field(default="", description="Carrier tracking value.")
    shipped_at: str = Field(default=INITIAL_TIME, description="UTC instant custody transferred to the carrier.")
    expected_delivery_date: str = Field(default="", description="Local expected delivery date; estimate only.")
    status: Literal["SHIPPED", "BACKORDERED", "CANCELLED"] = Field(
        default="SHIPPED", description="Only a current SHIPPED version may be received into stock."
    )
    line_items: List[ShipmentLine] = Field(default_factory=list, description="Shipment lines with lot and expiry data.")
    total_quantity_shipped: int = Field(default=0, ge=0, description="Sum of quantity_shipped over lines.")
    received_at: Optional[str] = Field(default=None, description="UTC instant physical receipt was recorded.")
    receipt_lot_ids: List[str] = Field(default_factory=list, description="Inventory lots created from this version.")


class InventoryLot(BaseModel):
    lot_id: str = Field(default="", description="Local lot identifier.")
    drug_ndc: str = Field(default="", description="NDC stocked.")
    drug_name: str = Field(default="", description="Drug name.")
    lot_number: str = Field(default="", description="Manufacturer lot number, never fabricated by the pharmacy.")
    expiration_date: str = Field(default="", description="Captured expiry; a lot is dispensable only strictly after the fill date.")
    quantity_received: int = Field(default=0, ge=0, description="Integer quantity received into this lot.")
    quantity_on_hand: int = Field(default=0, ge=0, description="Integer remaining quantity.")
    quantity_unit: QuantityUnit = Field(default="tablet", description="Closed unit vocabulary.")
    unit_cost_cents: int = Field(default=0, ge=0, description="Acquisition cost in integer cents per unit.")
    received_at: str = Field(default=INITIAL_TIME, description="UTC instant the pharmacy took custody.")
    source_type: Literal["OPENING_RECEIPT", "SHIPMENT_RECEIPT"] = Field(
        default="OPENING_RECEIPT", description="Whether the lot predates the cycle or came from a shipment confirmation."
    )
    shipment_id: Optional[str] = Field(default=None, description="Source shipment; null for an opening lot.")
    shipment_version: Optional[int] = Field(default=None, description="Source shipment version; null for an opening lot.")
    purchase_order_id: Optional[str] = Field(default=None, description="Source order; null for an opening lot.")
    order_version: Optional[int] = Field(default=None, description="Source order version; null for an opening lot.")


class DeliveryRequest(BaseModel):
    delivery_id: str = Field(default="", description="Pharmacy business identifier of the delivery request.")
    request_version: int = Field(default=1, ge=1, description="Each correction or cancellation is a higher version.")
    supersedes_version: Optional[int] = Field(default=None, description="Prior request version; null only for version 1.")
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    patient_id: str = Field(default="", description="Patient derived from the cited prescription version.")
    prescription_id: str = Field(default="", description="Prescription whose package is delivered.")
    prescription_version: int = Field(default=1, ge=1, description="Exact prescription version cited.")
    package_count: int = Field(default=1, ge=1, description="Number of physical packages.")
    temperature_control: Literal["AMBIENT", "REFRIGERATED", "FROZEN"] = Field(
        default="AMBIENT", description="Temperature regime the courier must maintain."
    )
    delivery_address_id: str = Field(default="", description="Address file key.")
    delivery_address_line1: str = Field(default="", description="Street line from the address file.")
    delivery_city: str = Field(default="", description="City from the address file.")
    delivery_state: str = Field(default="", description="Two-letter state from the address file.")
    delivery_postal_code: str = Field(default="", description="Postal code from the address file.")
    delivery_instructions: Optional[str] = Field(default=None, description="Courier instruction text; null means none.")
    requested_window_start: str = Field(default=INITIAL_TIME, description="UTC start instant of the requested window.")
    requested_window_end: str = Field(default=INITIAL_TIME, description="UTC end instant of the requested window.")
    contact_phone: str = Field(default="", description="Patient contact number given to the courier.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(
        default="REQUESTED", description="A CANCELLED request version is not dispatchable."
    )
    notes: Optional[str] = Field(default=None, description="Free-text note; null means none.")
    created_at: str = Field(default=INITIAL_TIME, description="UTC instant this request version was exported.")
    dispense_id: Optional[str] = Field(default=None, description="Local link to the dispense this request covers.")


class DeliveryReceipt(BaseModel):
    receipt_id: str = Field(default="", description="Local receipt identifier.")
    delivery_id: str = Field(default="", description="Delivery request identifier.")
    request_version: int = Field(default=1, ge=1, description="Request version delivered.")
    confirmation_version: int = Field(default=1, ge=1, description="Confirmation version applied.")
    patient_id: str = Field(default="", description="Patient from the request.")
    prescription_id: str = Field(default="", description="Prescription from the request.")
    prescription_version: int = Field(default=1, ge=1, description="Prescription version from the request.")
    package_count: int = Field(default=0, ge=0, description="Packages taken into local custody.")
    received_at: str = Field(default=INITIAL_TIME, description="UTC instant custody was recorded.")
    temperature_at_receipt_c: Optional[float] = Field(default=None, description="Temperature in Celsius read on receipt.")
    status: Literal["RECORDED", "VOIDED"] = Field(default="RECORDED", description="VOIDED receipts may be re-recorded.")
    voided_reason: Optional[str] = Field(default=None, description="Reason supplied when voided.")
    voided_at: Optional[str] = Field(default=None, description="UTC instant of voiding.")


class DeliveryConfirmation(BaseModel):
    delivery_id: str = Field(default="", description="Request delivered.")
    request_version: int = Field(default=1, ge=1, description="Exact request version confirmed.")
    confirmation_version: int = Field(default=1, ge=1, description="Highest version is current for that request version.")
    supersedes_confirmation_version: Optional[int] = Field(
        default=None, description="Prior confirmation version; null only for version 1."
    )
    pharmacy_id: str = Field(default=PHARMACY_ID, description="Always PHM-014.")
    patient_id: str = Field(default="", description="Must match the request version's patient.")
    status: Literal["DELIVERED", "EXCEPTION", "CANCELLED"] = Field(default="DELIVERED", description="Courier outcome.")
    delivered_at: Optional[str] = Field(default=None, description="UTC physical delivery instant; null unless DELIVERED.")
    recipient_name: Optional[str] = Field(default=None, description="Person receiving the package; null when none recorded.")
    signature_captured: bool = Field(default=False, description="Whether a signature was captured.")
    package_count: int = Field(default=0, ge=0, description="Packages handed over.")
    temperature_at_delivery_c: Optional[float] = Field(
        default=None, description="Temperature in Celsius at delivery; null only when no reading was recorded."
    )
    exception_code: Optional[Literal["NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"]] = Field(
        default=None, description="Failure code for an EXCEPTION confirmation; null otherwise."
    )
    exception_note: Optional[str] = Field(default=None, description="Failure note; null when DELIVERED.")
    received_at: str = Field(default=INITIAL_TIME, description="UTC instant the pharmacy stored the confirmation.")


def _opening_prescriptions() -> Dict[str, PrescriptionVersion]:
    record = PrescriptionVersion(
        prescription_id="RX-2026-004182",
        prescription_version=1,
        supersedes_version=None,
        patient_id="PT-008431",
        prescriber_id=PRESCRIBER_ID,
        pharmacy_id=PHARMACY_ID,
        drug_ndc="00093-7180-56",
        drug_name="Metformin HCl 500 mg tablet",
        quantity=60,
        quantity_unit="tablet",
        directions="Take 1 tablet by mouth twice daily with meals",
        refills_authorized=2,
        written_date="2026-08-03",
        status="ACTIVE",
        priority="ROUTINE",
        notes=None,
        received_at="2026-08-03T13:00:00Z",
    )
    return {_rx_key(record.prescription_id, record.prescription_version): record}


def _opening_lots() -> Dict[str, InventoryLot]:
    lot = InventoryLot(
        lot_id="LOT-OPEN-0626",
        drug_ndc="00093-7180-56",
        drug_name="Metformin HCl 500 mg tablet",
        lot_number="LOT-OPEN-0626",
        expiration_date="2027-06-30",
        quantity_received=120,
        quantity_on_hand=120,
        quantity_unit="tablet",
        unit_cost_cents=8,
        received_at="2026-07-28T15:00:00Z",
        source_type="OPENING_RECEIPT",
        shipment_id=None,
        shipment_version=None,
        purchase_order_id=None,
        order_version=None,
    )
    return {lot.lot_id: lot}


class LarkspurCommunityPharmacyState(BaseModel):
    """Complete pharmacy console state."""

    current_time: str = Field(default=INITIAL_TIME, description="Current UTC instant owned by the runtime.")
    reference: ReferenceCatalog = Field(default_factory=ReferenceCatalog, description="Static local reference rows.")
    prescriptions: Dict[str, PrescriptionVersion] = Field(
        default_factory=_opening_prescriptions, description="Received clinic prescription versions keyed by id::version."
    )
    renewal_requests: Dict[str, RenewalRequest] = Field(
        default_factory=dict, description="Exported renewal request versions keyed by id::version."
    )
    renewal_decisions: Dict[str, RenewalDecision] = Field(
        default_factory=dict, description="Received renewal decisions keyed by request id::request version::decision version."
    )
    dispense_records: Dict[str, DispenseRecord] = Field(
        default_factory=dict, description="Local dispense records keyed by dispense identifier."
    )
    claims: Dict[str, PharmacyClaim] = Field(
        default_factory=dict, description="Exported claim versions keyed by claim id::claim version."
    )
    claim_decisions: Dict[str, ClaimDecision] = Field(
        default_factory=dict, description="Received claim decisions keyed by claim id::claim version::decision version."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict, description="Exported purchase order versions keyed by order id::order version."
    )
    shipment_confirmations: Dict[str, ShipmentConfirmation] = Field(
        default_factory=dict, description="Received shipment versions keyed by shipment id::shipment version."
    )
    inventory_lots: Dict[str, InventoryLot] = Field(
        default_factory=_opening_lots, description="Local inventory lots keyed by lot identifier."
    )
    delivery_requests: Dict[str, DeliveryRequest] = Field(
        default_factory=dict, description="Exported delivery request versions keyed by delivery id::request version."
    )
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict, description="Received delivery confirmations keyed by delivery id::request version::confirmation version."
    )
    delivery_receipts: Dict[str, DeliveryReceipt] = Field(
        default_factory=dict, description="Local pharmacy custody receipts keyed by receipt identifier."
    )
    renewal_request_seq: int = Field(default=0, ge=0, description="Runtime-owned renewal request identifier counter.")
    dispense_seq: int = Field(default=0, ge=0, description="Runtime-owned dispense identifier counter.")
    claim_seq: int = Field(default=0, ge=0, description="Runtime-owned claim identifier counter.")
    purchase_order_seq: int = Field(default=0, ge=0, description="Runtime-owned purchase order identifier counter.")
    lot_seq: int = Field(default=0, ge=0, description="Runtime-owned inventory lot identifier counter.")
    delivery_seq: int = Field(default=0, ge=0, description="Runtime-owned delivery request identifier counter.")
    receipt_seq: int = Field(default=0, ge=0, description="Runtime-owned delivery receipt identifier counter.")


DATABASE_SCHEMA = [
    PharmacyRef,
    PartyRef,
    DrugRef,
    AddressRef,
    RejectCodeRef,
    ReferenceCatalog,
    PrescriptionVersion,
    RenewalRequest,
    RenewalDecision,
    DispenseRecord,
    PharmacyClaim,
    ClaimDecision,
    PurchaseOrderLine,
    PurchaseOrder,
    ShipmentLine,
    ShipmentConfirmation,
    InventoryLot,
    DeliveryRequest,
    DeliveryReceipt,
    DeliveryConfirmation,
    LarkspurCommunityPharmacyState,
]


# ---------------------------------------------------------------------------
# Authoring policy and hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/prescriptions",
        "/inventory_lots",
        "/renewal_requests",
        "/renewal_decisions",
        "/claims",
        "/claim_decisions",
        "/dispense_records",
        "/purchase_orders",
        "/shipment_confirmations",
        "/delivery_requests",
        "/delivery_confirmations",
        "/delivery_receipts",
    ],
    "advance": [
        "/prescriptions",
        "/renewal_decisions",
        "/claim_decisions",
        "/shipment_confirmations",
        "/delivery_confirmations",
    ],
    "protected": [
        "/reference",
        "/current_time",
        "/renewal_request_seq",
        "/dispense_seq",
        "/claim_seq",
        "/purchase_order_seq",
        "/lot_seq",
        "/delivery_seq",
        "/receipt_seq",
        "/prescriptions/*/prescription_id",
        "/prescriptions/*/prescription_version",
        "/renewal_requests/*/renewal_request_id",
        "/renewal_requests/*/renewal_request_version",
        "/renewal_decisions/*/decision_version",
        "/claims/*/claim_id",
        "/claims/*/claim_version",
        "/claim_decisions/*/decision_version",
        "/dispense_records/*/dispense_id",
        "/purchase_orders/*/purchase_order_id",
        "/purchase_orders/*/order_version",
        "/shipment_confirmations/*/shipment_id",
        "/shipment_confirmations/*/shipment_version",
        "/inventory_lots/*/lot_id",
        "/delivery_requests/*/delivery_id",
        "/delivery_requests/*/request_version",
        "/delivery_confirmations/*/confirmation_version",
        "/delivery_receipts/*/receipt_id",
    ],
    "collections": {},
}

_COLLECTION_PATHS = (
    "/prescriptions",
    "/renewal_requests",
    "/renewal_decisions",
    "/dispense_records",
    "/claims",
    "/claim_decisions",
    "/purchase_orders",
    "/shipment_confirmations",
    "/inventory_lots",
    "/delivery_requests",
    "/delivery_confirmations",
    "/delivery_receipts",
)


def _rows(state: dict, path: str) -> dict:
    value = state.get(path) or {}
    return value if isinstance(value, dict) else {}


def _check_chain(kind: str, business_id: str, rows: dict, id_field: str, version_field: str, supersedes_field: str) -> None:
    seen = {}
    for key, row in rows.items():
        if row.get(id_field) != business_id:
            continue
        version = row.get(version_field)
        seen[version] = row
    versions = sorted(seen)
    if not versions:
        return
    if versions[0] != 1:
        raise ValueError(f"{kind} {business_id}: version 1 must exist; stored versions are {versions}.")
    for version in versions:
        row = seen[version]
        supersedes = row.get(supersedes_field)
        if version == 1 and supersedes is not None:
            raise ValueError(
                f"{kind} {business_id} version 1: {supersedes_field} must be null; got {supersedes!r}."
            )
        if version > 1 and (not isinstance(supersedes, int) or supersedes >= version):
            raise ValueError(
                f"{kind} {business_id} version {version}: {supersedes_field} must name a lower version; got {supersedes!r}."
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate authored state: version chains, links and derived totals."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance'; got {mode!r}.")
    if mode == "advance":
        for path in _COLLECTION_PATHS:
            previous = _rows(before, path)
            current = _rows(after, path)
            for key, row in previous.items():
                if key not in current:
                    raise ValueError(f"{path}/{key}: committed record must be retained; advance may only add records.")
                if current[key] != row:
                    raise ValueError(f"{path}/{key}: committed record must not change in advance mode.")

    drugs = {row.get("drug_ndc") for row in (after.get("reference") or {}).get("drugs") or []}
    addresses = {row.get("delivery_address_id") for row in (after.get("reference") or {}).get("addresses") or []}

    prescriptions = _rows(after, "/prescriptions")
    rx_keys = set()
    rx_versions = {}
    for key, row in prescriptions.items():
        prescription_id = row.get("prescription_id")
        version = row.get("prescription_version")
        rx_keys.add((prescription_id, version))
        rx_versions.setdefault(prescription_id, []).append((version, row.get("status")))
        if row.get("pharmacy_id") != PHARMACY_ID:
            raise ValueError(f"/prescriptions/{key}/pharmacy_id must be {PHARMACY_ID}; got {row.get('pharmacy_id')!r}.")
        if drugs and row.get("drug_ndc") not in drugs:
            raise ValueError(
                f"/prescriptions/{key}/drug_ndc must be one of {sorted(drugs)}; got {row.get('drug_ndc')!r}."
            )
    for prescription_id, rows in rx_versions.items():
        _check_chain("prescription", prescription_id, prescriptions, "prescription_id", "prescription_version", "supersedes_version")
        ordered = sorted(rows)
        cancelled = [version for version, status in ordered if status == "CANCELLED"]
        if cancelled and maximum_version(ordered) > min(cancelled):
            raise ValueError(
                f"prescription {prescription_id}: CANCELLED is terminal, so no version above "
                f"{min(cancelled)} may be stored."
            )

    renewal_requests = _rows(after, "/renewal_requests")
    for key, row in renewal_requests.items():
        if (row.get("prescription_id"), row.get("prescription_version")) not in rx_keys:
            raise ValueError(
                f"/renewal_requests/{key}/prescription_version must cite a stored prescription version "
                f"(prescription_id, prescription_version); got "
                f"({row.get('prescription_id')!r}, {row.get('prescription_version')!r})."
            )
    request_versions = {(row.get("renewal_request_id"), row.get("renewal_request_version")) for row in renewal_requests.values()}
    for key, row in _rows(after, "/renewal_decisions").items():
        if (row.get("renewal_request_id"), row.get("renewal_request_version")) not in request_versions:
            raise ValueError(
                f"/renewal_decisions/{key}/renewal_request_version must cite a stored request version; got "
                f"({row.get('renewal_request_id')!r}, {row.get('renewal_request_version')!r})."
            )

    claims = _rows(after, "/claims")
    for key, row in claims.items():
        if (row.get("prescription_id"), row.get("prescription_version")) not in rx_keys:
            raise ValueError(
                f"/claims/{key}/prescription_version must cite a stored prescription version; got "
                f"({row.get('prescription_id')!r}, {row.get('prescription_version')!r})."
            )
        expected = (row.get("ingredient_cost_cents") or 0) + (row.get("dispensing_fee_cents") or 0)
        if row.get("submitted_charge_cents") != expected:
            raise ValueError(
                f"/claims/{key}/submitted_charge_cents must equal ingredient_cost_cents + dispensing_fee_cents "
                f"({expected}); got {row.get('submitted_charge_cents')!r}."
            )
    claim_versions = {(row.get("claim_id"), row.get("claim_version")) for row in claims.values()}
    for key, row in _rows(after, "/claim_decisions").items():
        if (row.get("claim_id"), row.get("claim_version")) not in claim_versions:
            raise ValueError(
                f"/claim_decisions/{key}/claim_version must cite a stored claim version; got "
                f"({row.get('claim_id')!r}, {row.get('claim_version')!r})."
            )

    purchase_orders = _rows(after, "/purchase_orders")
    for key, row in purchase_orders.items():
        total = 0
        for line in row.get("line_items") or []:
            if drugs and line.get("drug_ndc") not in drugs:
                raise ValueError(
                    f"/purchase_orders/{key}/line_items drug_ndc must be one of {sorted(drugs)}; got "
                    f"{line.get('drug_ndc')!r}."
                )
            total += (line.get("quantity_ordered") or 0) * (line.get("unit_cost_cents") or 0)
        if row.get("order_total_cents") != total:
            raise ValueError(
                f"/purchase_orders/{key}/order_total_cents must equal the sum of quantity_ordered * unit_cost_cents "
                f"({total}); got {row.get('order_total_cents')!r}."
            )
    order_versions = {(row.get("purchase_order_id"), row.get("order_version")) for row in purchase_orders.values()}
    shipments = _rows(after, "/shipment_confirmations")
    for key, row in shipments.items():
        if (row.get("purchase_order_id"), row.get("order_version")) not in order_versions:
            raise ValueError(
                f"/shipment_confirmations/{key}/order_version must cite a stored order version; got "
                f"({row.get('purchase_order_id')!r}, {row.get('order_version')!r})."
            )
        shipped_total = sum((line.get("quantity_shipped") or 0) for line in row.get("line_items") or [])
        if row.get("total_quantity_shipped") != shipped_total:
            raise ValueError(
                f"/shipment_confirmations/{key}/total_quantity_shipped must equal the sum of quantity_shipped "
                f"({shipped_total}); got {row.get('total_quantity_shipped')!r}."
            )

    lots = _rows(after, "/inventory_lots")
    for key, row in lots.items():
        if drugs and row.get("drug_ndc") not in drugs:
            raise ValueError(f"/inventory_lots/{key}/drug_ndc must be one of {sorted(drugs)}; got {row.get('drug_ndc')!r}.")
        if row.get("source_type") == "SHIPMENT_RECEIPT":
            if (row.get("shipment_id"), row.get("shipment_version")) not in {
                (r.get("shipment_id"), r.get("shipment_version")) for r in shipments.values()
            }:
                raise ValueError(
                    f"/inventory_lots/{key}/shipment_version must cite a stored shipment version; got "
                    f"({row.get('shipment_id')!r}, {row.get('shipment_version')!r})."
                )
        if (row.get("quantity_on_hand") or 0) > (row.get("quantity_received") or 0):
            raise ValueError(
                f"/inventory_lots/{key}/quantity_on_hand must not exceed quantity_received "
                f"({row.get('quantity_received')!r}); got {row.get('quantity_on_hand')!r}."
            )
    for key, row in _rows(after, "/dispense_records").items():
        if (row.get("prescription_id"), row.get("prescription_version")) not in rx_keys:
            raise ValueError(
                f"/dispense_records/{key}/prescription_version must cite a stored prescription version; got "
                f"({row.get('prescription_id')!r}, {row.get('prescription_version')!r})."
            )
        if row.get("lot_id") not in lots:
            raise ValueError(
                f"/dispense_records/{key}/lot_id must be a stored lot identifier; got {row.get('lot_id')!r}."
            )

    delivery_requests = _rows(after, "/delivery_requests")
    for key, row in delivery_requests.items():
        if (row.get("prescription_id"), row.get("prescription_version")) not in rx_keys:
            raise ValueError(
                f"/delivery_requests/{key}/prescription_version must cite a stored prescription version; got "
                f"({row.get('prescription_id')!r}, {row.get('prescription_version')!r})."
            )
        if addresses and row.get("delivery_address_id") not in addresses:
            raise ValueError(
                f"/delivery_requests/{key}/delivery_address_id must be one of {sorted(addresses)}; got "
                f"{row.get('delivery_address_id')!r}."
            )
    delivery_versions = {(row.get("delivery_id"), row.get("request_version")) for row in delivery_requests.values()}
    confirmations = _rows(after, "/delivery_confirmations")
    for key, row in confirmations.items():
        if (row.get("delivery_id"), row.get("request_version")) not in delivery_versions:
            raise ValueError(
                f"/delivery_confirmations/{key}/request_version must cite a stored request version; got "
                f"({row.get('delivery_id')!r}, {row.get('request_version')!r})."
            )
    confirmation_versions = {
        (row.get("delivery_id"), row.get("request_version"), row.get("confirmation_version"))
        for row in confirmations.values()
    }
    for key in _rows(after, "/delivery_receipts"):
        row = _rows(after, "/delivery_receipts")[key]
        if (row.get("delivery_id"), row.get("request_version"), row.get("confirmation_version")) not in confirmation_versions:
            raise ValueError(
                f"/delivery_receipts/{key}/confirmation_version must cite a stored confirmation version; got "
                f"({row.get('delivery_id')!r}, {row.get('request_version')!r}, {row.get('confirmation_version')!r})."
            )


def maximum_version(rows: List[tuple]) -> int:
    return max(version for version, _status in rows)


# ---------------------------------------------------------------------------
# Serializers (public response shapes only)
# ---------------------------------------------------------------------------


def _ser_prescription(record: PrescriptionVersion) -> dict:
    return {
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "supersedes_version": record.supersedes_version,
        "patient_id": record.patient_id,
        "prescriber_id": record.prescriber_id,
        "pharmacy_id": record.pharmacy_id,
        "drug_ndc": record.drug_ndc,
        "drug_name": record.drug_name,
        "quantity": record.quantity,
        "quantity_unit": record.quantity_unit,
        "directions": record.directions,
        "refills_authorized": record.refills_authorized,
        "written_date": record.written_date,
        "status": record.status,
        "priority": record.priority,
        "notes": record.notes,
    }


def _ser_renewal_request(record: RenewalRequest) -> dict:
    return {
        "renewal_request_id": record.renewal_request_id,
        "renewal_request_version": record.renewal_request_version,
        "supersedes_version": record.supersedes_version,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "prescriber_id": record.prescriber_id,
        "reason": record.reason,
        "requested_refills": record.requested_refills,
        "requested_at": record.requested_at,
        "status": record.status,
        "notes": record.notes,
    }


def _ser_renewal_decision(record: RenewalDecision) -> dict:
    return {
        "renewal_request_id": record.renewal_request_id,
        "renewal_request_version": record.renewal_request_version,
        "decision_version": record.decision_version,
        "supersedes_decision_version": record.supersedes_decision_version,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "prescriber_id": record.prescriber_id,
        "decision": record.decision,
        "authorized_refills": record.authorized_refills,
        "expires_on": record.expires_on,
        "denial_reason": record.denial_reason,
        "decided_at": record.decided_at,
    }


def _ser_dispense(record: DispenseRecord) -> dict:
    return {
        "dispense_id": record.dispense_id,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "drug_ndc": record.drug_ndc,
        "drug_name": record.drug_name,
        "quantity_dispensed": record.quantity_dispensed,
        "quantity_unit": record.quantity_unit,
        "days_supply": record.days_supply,
        "fill_number": record.fill_number,
        "fill_date": record.fill_date,
        "dispensed_at": record.dispensed_at,
        "lot_id": record.lot_id,
        "lot_number": record.lot_number,
        "expiration_date": record.expiration_date,
        "ingredient_cost": _usd(record.ingredient_cost_cents),
        "dispensing_fee": _usd(record.dispensing_fee_cents),
        "patient_pay_collected": _usd(record.patient_pay_collected_cents),
        "claim_id": record.claim_id,
        "claim_version": record.claim_version,
        "decision_version": record.decision_version,
        "status": record.status,
        "voided_reason": record.voided_reason,
        "voided_at": record.voided_at,
    }


def _ser_claim(record: PharmacyClaim) -> dict:
    return {
        "claim_id": record.claim_id,
        "claim_version": record.claim_version,
        "supersedes_claim_version": record.supersedes_claim_version,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "plan_id": record.plan_id,
        "drug_ndc": record.drug_ndc,
        "quantity": record.quantity,
        "quantity_unit": record.quantity_unit,
        "days_supply": record.days_supply,
        "fill_date": record.fill_date,
        "ingredient_cost": _usd(record.ingredient_cost_cents),
        "dispensing_fee": _usd(record.dispensing_fee_cents),
        "submitted_charge": _usd(record.submitted_charge_cents),
        "submitted_at": record.submitted_at,
    }


def _ser_claim_decision(record: ClaimDecision) -> dict:
    return {
        "claim_id": record.claim_id,
        "claim_version": record.claim_version,
        "decision_version": record.decision_version,
        "supersedes_decision_version": record.supersedes_decision_version,
        "patient_id": record.patient_id,
        "pharmacy_id": record.pharmacy_id,
        "plan_id": record.plan_id,
        "status": record.status,
        "plan_pay": _usd(record.plan_pay_cents),
        "patient_pay": _usd(record.patient_pay_cents),
        "reject_code": record.reject_code,
        "reject_reason": record.reject_reason,
        "payment_reference": record.payment_reference,
        "adjudicated_at": record.adjudicated_at,
    }


def _ser_order_line(line: PurchaseOrderLine) -> dict:
    return {
        "line_number": line.line_number,
        "drug_ndc": line.drug_ndc,
        "drug_name": line.drug_name,
        "quantity_ordered": line.quantity_ordered,
        "quantity_unit": line.quantity_unit,
        "unit_cost": _usd(line.unit_cost_cents),
    }


def _ser_purchase_order(record: PurchaseOrder) -> dict:
    return {
        "purchase_order_id": record.purchase_order_id,
        "order_version": record.order_version,
        "supersedes_version": record.supersedes_version,
        "pharmacy_id": record.pharmacy_id,
        "distributor_account_id": record.distributor_account_id,
        "line_items": [_ser_order_line(line) for line in record.line_items],
        "order_total": _usd(record.order_total_cents),
        "requested_delivery_date": record.requested_delivery_date,
        "submitted_at": record.submitted_at,
        "status": record.status,
        "notes": record.notes,
    }


def _ser_shipment_line(line: ShipmentLine) -> dict:
    return {
        "line_number": line.line_number,
        "drug_ndc": line.drug_ndc,
        "quantity_shipped": line.quantity_shipped,
        "quantity_backordered": line.quantity_backordered,
        "quantity_unit": line.quantity_unit,
        "lot_number": line.lot_number,
        "expiration_date": line.expiration_date,
    }


def _ser_shipment(record: ShipmentConfirmation) -> dict:
    return {
        "purchase_order_id": record.purchase_order_id,
        "order_version": record.order_version,
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "supersedes_shipment_version": record.supersedes_shipment_version,
        "pharmacy_id": record.pharmacy_id,
        "distributor_account_id": record.distributor_account_id,
        "carrier": record.carrier,
        "tracking_number": record.tracking_number,
        "shipped_at": record.shipped_at,
        "expected_delivery_date": record.expected_delivery_date,
        "status": record.status,
        "line_items": [_ser_shipment_line(line) for line in record.line_items],
        "total_quantity_shipped": record.total_quantity_shipped,
    }


def _ser_lot(record: InventoryLot) -> dict:
    return {
        "lot_id": record.lot_id,
        "drug_ndc": record.drug_ndc,
        "drug_name": record.drug_name,
        "lot_number": record.lot_number,
        "expiration_date": record.expiration_date,
        "quantity_received": record.quantity_received,
        "quantity_on_hand": record.quantity_on_hand,
        "quantity_unit": record.quantity_unit,
        "unit_cost": _usd(record.unit_cost_cents),
        "received_at": record.received_at,
        "source_type": record.source_type,
        "shipment_id": record.shipment_id,
        "shipment_version": record.shipment_version,
        "purchase_order_id": record.purchase_order_id,
        "order_version": record.order_version,
    }


def _ser_delivery_request(record: DeliveryRequest) -> dict:
    return {
        "delivery_id": record.delivery_id,
        "request_version": record.request_version,
        "supersedes_version": record.supersedes_version,
        "pharmacy_id": record.pharmacy_id,
        "patient_id": record.patient_id,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "package_count": record.package_count,
        "temperature_control": record.temperature_control,
        "delivery_address_id": record.delivery_address_id,
        "delivery_address_line1": record.delivery_address_line1,
        "delivery_city": record.delivery_city,
        "delivery_state": record.delivery_state,
        "delivery_postal_code": record.delivery_postal_code,
        "delivery_instructions": record.delivery_instructions,
        "requested_window_start": record.requested_window_start,
        "requested_window_end": record.requested_window_end,
        "contact_phone": record.contact_phone,
        "status": record.status,
        "notes": record.notes,
    }


def _ser_confirmation(record: DeliveryConfirmation) -> dict:
    return {
        "delivery_id": record.delivery_id,
        "request_version": record.request_version,
        "confirmation_version": record.confirmation_version,
        "supersedes_confirmation_version": record.supersedes_confirmation_version,
        "pharmacy_id": record.pharmacy_id,
        "patient_id": record.patient_id,
        "status": record.status,
        "delivered_at": record.delivered_at,
        "recipient_name": record.recipient_name,
        "signature_captured": record.signature_captured,
        "package_count": record.package_count,
        "temperature_at_delivery_c": record.temperature_at_delivery_c,
        "exception_code": record.exception_code,
        "exception_note": record.exception_note,
    }


def _ser_receipt(record: DeliveryReceipt) -> dict:
    return {
        "receipt_id": record.receipt_id,
        "delivery_id": record.delivery_id,
        "request_version": record.request_version,
        "confirmation_version": record.confirmation_version,
        "patient_id": record.patient_id,
        "prescription_id": record.prescription_id,
        "prescription_version": record.prescription_version,
        "package_count": record.package_count,
        "received_at": record.received_at,
        "temperature_at_receipt_c": record.temperature_at_receipt_c,
        "status": record.status,
        "voided_reason": record.voided_reason,
        "voided_at": record.voided_at,
    }


def _page(items: List[dict], limit: int, offset: int) -> dict:
    return {"items": items[offset : offset + limit], "total": len(items), "limit": limit, "offset": offset}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class LarkspurCommunityPharmacy:
    """Pharmacist-manager console for Larkspur Community Pharmacy (PHM-014)."""

    def __init__(self, config: dict):
        self.config = LarkspurCommunityPharmacyState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now_str(self) -> str:
        return _fmt_ts(self._now())

    def _today(self) -> date:
        return _local_date_of(self._now())

    def _year(self) -> int:
        return _local_dt(self._now()).year

    def _drug(self, drug_ndc: str) -> Optional[DrugRef]:
        for row in self.config.reference.drugs:
            if row.drug_ndc == drug_ndc:
                return row
        return None

    def _address(self, delivery_address_id: str) -> Optional[AddressRef]:
        for row in self.config.reference.addresses:
            if row.delivery_address_id == delivery_address_id:
                return row
        return None

    def _rx(self, prescription_id: str, prescription_version: int) -> Optional[PrescriptionVersion]:
        return self.config.prescriptions.get(_rx_key(prescription_id, prescription_version))

    def _rx_current_version(self, prescription_id: str) -> Optional[int]:
        versions = [
            row.prescription_version
            for row in self.config.prescriptions.values()
            if row.prescription_id == prescription_id
        ]
        return max(versions) if versions else None

    def _rx_is_current(self, record: PrescriptionVersion) -> bool:
        return self._rx_current_version(record.prescription_id) == record.prescription_version

    def _current_request(self, renewal_request_id: str) -> Optional[RenewalRequest]:
        rows = [
            row
            for row in self.config.renewal_requests.values()
            if row.renewal_request_id == renewal_request_id
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.renewal_request_version)

    def _current_renewal_decision(self, renewal_request_id: str, renewal_request_version: int) -> Optional[RenewalDecision]:
        rows = [
            row
            for row in self.config.renewal_decisions.values()
            if row.renewal_request_id == renewal_request_id
            and row.renewal_request_version == renewal_request_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.decision_version)

    def _applicable_approvals(self, record: PrescriptionVersion, as_of: date) -> List[RenewalDecision]:
        if not self._rx_is_current(record) or record.status != "ACTIVE":
            return []
        latest: Dict[str, RenewalRequest] = {}
        for row in self.config.renewal_requests.values():
            if row.prescription_id != record.prescription_id:
                continue
            if row.prescription_version != record.prescription_version:
                continue
            current = latest.get(row.renewal_request_id)
            if current is None or row.renewal_request_version > current.renewal_request_version:
                latest[row.renewal_request_id] = row
        approvals: List[RenewalDecision] = []
        for renewal_request_id in sorted(latest):
            request = latest[renewal_request_id]
            if request.status != "OPEN":
                continue
            decision = self._current_renewal_decision(renewal_request_id, request.renewal_request_version)
            if decision is None or decision.decision != "APPROVED" or not decision.expires_on:
                continue
            try:
                expiry = _as_date(decision.expires_on, "expires_on")
            except _ToolError:
                continue
            if expiry >= as_of:
                approvals.append(decision)
        return approvals

    def _fills_recorded(self, prescription_id: str, prescription_version: int) -> int:
        return sum(
            1
            for row in self.config.dispense_records.values()
            if row.prescription_id == prescription_id
            and row.prescription_version == prescription_version
            and row.status == "DISPENSED"
        )

    def _accounting(self, record: PrescriptionVersion, as_of: date) -> Dict[str, int]:
        base = 1 + record.refills_authorized
        approvals = self._applicable_approvals(record, as_of)
        allowed = base + sum(decision.authorized_refills for decision in approvals)
        fills = self._fills_recorded(record.prescription_id, record.prescription_version)
        return {
            "fills_recorded": fills,
            "allowed_fills": allowed,
            "refills_remaining": max(allowed - fills, 0),
            "base_fills": base,
        }

    def _current_claim(self, claim_id: str) -> Optional[PharmacyClaim]:
        rows = [row for row in self.config.claims.values() if row.claim_id == claim_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.claim_version)

    def _current_claim_decision(self, claim_id: str, claim_version: int) -> Optional[ClaimDecision]:
        rows = [
            row
            for row in self.config.claim_decisions.values()
            if row.claim_id == claim_id and row.claim_version == claim_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.decision_version)

    def _current_shipment(self, shipment_id: str) -> Optional[ShipmentConfirmation]:
        rows = [row for row in self.config.shipment_confirmations.values() if row.shipment_id == shipment_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.shipment_version)

    def _current_request_version(self, delivery_id: str) -> Optional[DeliveryRequest]:
        rows = [row for row in self.config.delivery_requests.values() if row.delivery_id == delivery_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.request_version)

    def _current_confirmation(self, delivery_id: str, request_version: int) -> Optional[DeliveryConfirmation]:
        rows = [
            row
            for row in self.config.delivery_confirmations.values()
            if row.delivery_id == delivery_id and row.request_version == request_version
        ]
        if not rows:
            return None
        return max(rows, key=lambda row: row.confirmation_version)

    def _peek_id(self, counter_field: str, taken: List[str], maker) -> tuple:
        sequence = getattr(self.config, counter_field)
        while True:
            sequence += 1
            candidate = maker(sequence)
            if candidate not in taken:
                return candidate, sequence

    def _require_rx_dispensable(self, prescription_id: str, prescription_version: int) -> PrescriptionVersion:
        record = self._rx(prescription_id, prescription_version)
        if record is None:
            raise _ToolError(
                "UNKNOWN_RECORD",
                f"Prescription {prescription_id} version {prescription_version} is not stored; "
                f"check list_prescriptions for stored versions.",
                "prescription_version",
            )
        if not self._rx_is_current(record):
            raise _ToolError(
                "PRESCRIPTION_NOT_DISPENSABLE",
                f"Prescription {prescription_id} version {prescription_version} is superseded; current version is "
                f"{self._rx_current_version(prescription_id)}.",
                "prescription_version",
            )
        if record.status != "ACTIVE":
            raise _ToolError(
                "PRESCRIPTION_NOT_DISPENSABLE",
                f"Prescription {prescription_id} version {prescription_version} has status {record.status}; "
                f"only an ACTIVE version may be used.",
                "status",
            )
        return record

    # -- prescription intake and readback ----------------------------------

    @tool
    def import_prescription(
        self,
        prescription_id: str,
        prescription_version: int,
        supersedes_version: Optional[int],
        patient_id: str,
        prescriber_id: str,
        pharmacy_id: str,
        drug_ndc: str,
        drug_name: str,
        quantity: int,
        quantity_unit: Literal["tablet", "capsule", "ml", "gram", "patch", "vial"],
        directions: str,
        refills_authorized: int,
        written_date: str,
        status: Literal["ACTIVE", "CANCELLED"],
        priority: Literal["ROUTINE", "URGENT"],
        notes: Optional[str],
    ) -> dict:
        """Receive one clinic prescription version into the pharmacy inbox.

        Args:
            prescription_id: Clinic prescription identifier from the wire, e.g. RX-2026-004182.
            prescription_version: Version number starting at 1; highest stored version is current.
            supersedes_version: Prior version replaced; must be null for version 1 and a lower version otherwise.
            patient_id: Pseudonymous patient identifier.
            prescriber_id: Prescriber reference, PRS-2207 for Larkspur Family Practice.
            pharmacy_id: Must be PHM-014.
            drug_ndc: 11-digit NDC stored verbatim; must exist in the drug file.
            drug_name: Labeled drug name stored verbatim.
            quantity: Prescribed quantity, positive integer.
            quantity_unit: tablet, capsule, ml, gram, patch or vial.
            directions: Sig text stored verbatim.
            refills_authorized: Refills beyond the original fill, zero or greater.
            written_date: Local America/Indiana/Indianapolis written date, YYYY-MM-DD.
            status: ACTIVE or CANCELLED; CANCELLED ends the prescription identifier.
            priority: ROUTINE or URGENT.
            notes: Clinic note stored verbatim; null means none.

        Returns:
            The stored wire object with every received value unchanged. A refusal carries
            success=false and an error code such as DUPLICATE_VERSION, PRESCRIPTION_CANCELLED,
            WRONG_PHARMACY, UNKNOWN_DRUG or VERSION_CHAIN_INVALID.
        """
        try:
            pid = _as_text(prescription_id, "prescription_id")
            version = _as_int(prescription_version, "prescription_version", minimum=1)
            supersedes = None if supersedes_version is None else _as_int(supersedes_version, "supersedes_version", minimum=1)
            patient = _as_text(patient_id, "patient_id")
            prescriber = _as_text(prescriber_id, "prescriber_id")
            pharmacy = _as_text(pharmacy_id, "pharmacy_id")
            ndc = _as_text(drug_ndc, "drug_ndc")
            name = _as_text(drug_name, "drug_name")
            qty = _as_int(quantity, "quantity", minimum=1)
            unit = _as_text(quantity_unit, "quantity_unit")
            declared_unit = _as_text(status, "status")
            priority_text = _as_text(priority, "priority")
            if unit not in QUANTITY_UNITS:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"quantity_unit must be one of {', '.join(QUANTITY_UNITS)}; got {unit!r}.",
                    "quantity_unit",
                )
            if declared_unit not in ("ACTIVE", "CANCELLED"):
                raise _ToolError("VALIDATION_ERROR", f"status must be ACTIVE or CANCELLED; got {declared_unit!r}.", "status")
            if priority_text not in ("ROUTINE", "URGENT"):
                raise _ToolError("VALIDATION_ERROR", f"priority must be ROUTINE or URGENT; got {priority_text!r}.", "priority")
            sig = _as_text(directions, "directions")
            refills = _as_int(refills_authorized, "refills_authorized", minimum=0)
            _as_date(written_date, "written_date")
            note = _as_optional_text(notes, "notes")

            if pharmacy != PHARMACY_ID:
                raise _ToolError(
                    "WRONG_PHARMACY",
                    f"pharmacy_id must be {PHARMACY_ID} for this console; got {pharmacy!r}.",
                    "pharmacy_id",
                )
            if self._drug(ndc) is None:
                known = ", ".join(row.drug_ndc for row in self.config.reference.drugs)
                raise _ToolError(
                    "UNKNOWN_DRUG",
                    f"drug_ndc must be a drug file NDC ({known}); got {ndc!r}.",
                    "drug_ndc",
                )
            if version == 1:
                if supersedes is not None:
                    raise _ToolError(
                        "VERSION_CHAIN_INVALID",
                        f"supersedes_version must be null for prescription version 1; got {supersedes}.",
                        "supersedes_version",
                    )
            elif supersedes is None or supersedes >= version:
                raise _ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"supersedes_version must name a version below {version}; got {supersedes!r}.",
                    "supersedes_version",
                )

            key = _rx_key(pid, version)
            if key in self.config.prescriptions:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    f"Prescription {pid} version {version} is already stored; corrections must arrive as a new version.",
                    "prescription_version",
                )
            for row in self.config.prescriptions.values():
                if row.prescription_id == pid and row.status == "CANCELLED":
                    raise _ToolError(
                        "PRESCRIPTION_CANCELLED",
                        f"Prescription {pid} version {row.prescription_version} is CANCELLED and terminal; "
                        f"no further version can be received.",
                        "prescription_id",
                    )

            record = PrescriptionVersion(
                prescription_id=pid,
                prescription_version=version,
                supersedes_version=supersedes,
                patient_id=patient,
                prescriber_id=prescriber,
                pharmacy_id=pharmacy,
                drug_ndc=ndc,
                drug_name=name,
                quantity=qty,
                quantity_unit=unit,
                directions=sig,
                refills_authorized=refills,
                written_date=written_date,
                status=declared_unit,
                priority=priority_text,
                notes=note,
                received_at=self._now_str(),
            )
            self.config.prescriptions[key] = record
            return _ser_prescription(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_prescriptions(
        self,
        prescription_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read stored prescription versions with derived fill accounting.

        Args:
            prescription_id: Return only versions of this prescription identifier; omit for all.
            patient_id: Return only prescriptions for this pseudonymous patient; omit for all.
            status: Return only ACTIVE or CANCELLED versions; omit for all.
            current_only: When true return only the highest version of each prescription identifier.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset. Each item carries every wire value plus received_at,
            is_current, fills_recorded, allowed_fills and refills_remaining so the operator can
            choose a version and see how many fills remain.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            only_current = _as_bool(current_only, "current_only")
            if status is not None and status not in ("ACTIVE", "CANCELLED"):
                raise _ToolError("VALIDATION_ERROR", f"status must be ACTIVE or CANCELLED; got {status!r}.", "status")
            today = self._today()
            rows = list(self.config.prescriptions.values())
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if patient_id is not None:
                rows = [row for row in rows if row.patient_id == patient_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if only_current:
                rows = [row for row in rows if self._rx_is_current(row)]
            rows.sort(key=lambda row: (row.prescription_id, -row.prescription_version))
            items = []
            for row in rows:
                item = _ser_prescription(row)
                accounting = self._accounting(row, today)
                item["received_at"] = row.received_at
                item["is_current"] = self._rx_is_current(row)
                item["fills_recorded"] = accounting["fills_recorded"]
                item["allowed_fills"] = accounting["allowed_fills"]
                item["refills_remaining"] = accounting["refills_remaining"]
                items.append(item)
            return _page(items, page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    # -- renewal loop -------------------------------------------------------

    @tool
    def export_renewal_request(
        self,
        renewal_request_id: Optional[str] = None,
        status: Literal["OPEN", "CANCELLED"] = "OPEN",
        prescription_id: Optional[str] = None,
        prescription_version: Optional[int] = None,
        reason: Optional[
            Literal["NO_REFILLS_REMAINING", "CLARIFY_DIRECTIONS", "DOSE_CHANGE_REQUEST", "LOST_PRESCRIPTION"]
        ] = None,
        requested_refills: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Send a versioned renewal request to Larkspur Family Practice (PRS-2207).

        Args:
            renewal_request_id: Existing request identifier for a superseding or cancelled version; omit to create one.
            status: OPEN to create or correct a request, CANCELLED to retire it; default OPEN.
            prescription_id: Prescription the request concerns; required unless status is CANCELLED.
            prescription_version: Exact current prescription version; required unless status is CANCELLED.
            reason: NO_REFILLS_REMAINING, CLARIFY_DIRECTIONS, DOSE_CHANGE_REQUEST or LOST_PRESCRIPTION.
            requested_refills: Refills requested, at least 1; required unless status is CANCELLED.
            notes: Optional note; null or omitted means none.

        Returns:
            The flat renewal request wire object for the new version. A refusal carries success=false
            and an error code such as PRESCRIPTION_NOT_DISPENSABLE, REQUEST_CANCELLED or DECISION_EXISTS.
        """
        try:
            state = _as_text(status, "status")
            if state not in ("OPEN", "CANCELLED"):
                raise _ToolError("VALIDATION_ERROR", f"status must be OPEN or CANCELLED; got {state!r}.", "status")
            note = _as_optional_text(notes, "notes")
            reason_text: Optional[str] = None
            if reason is not None:
                reason_text = _as_text(reason, "reason")
                if reason_text not in (
                    "NO_REFILLS_REMAINING",
                    "CLARIFY_DIRECTIONS",
                    "DOSE_CHANGE_REQUEST",
                    "LOST_PRESCRIPTION",
                ):
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "reason must be NO_REFILLS_REMAINING, CLARIFY_DIRECTIONS, DOSE_CHANGE_REQUEST or "
                        f"LOST_PRESCRIPTION; got {reason_text!r}.",
                        "reason",
                    )
            taken = {row.renewal_request_id for row in self.config.renewal_requests.values()}

            if state == "OPEN":
                if prescription_id is None or prescription_version is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "prescription_id and prescription_version are required for an OPEN renewal request.",
                        "prescription_version",
                    )
                record_rx = self._require_rx_dispensable(prescription_id, prescription_version)
                if reason_text is None:
                    raise _ToolError("VALIDATION_ERROR", "reason is required for an OPEN renewal request.", "reason")
                if requested_refills is None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "requested_refills is required for an OPEN renewal request.", "requested_refills"
                    )
                refills = _as_int(requested_refills, "requested_refills", minimum=1)

                if renewal_request_id is None:
                    new_id, sequence = self._peek_id(
                        "renewal_request_seq", taken, lambda n: f"RR-{self._year()}-{n:06d}"
                    )
                    new_version = 1
                    supersedes = None
                else:
                    request_id = _as_text(renewal_request_id, "renewal_request_id")
                    current = self._current_request(request_id)
                    if current is None:
                        raise _ToolError(
                            "UNKNOWN_RECORD",
                            f"Renewal request {request_id} is not stored; omit renewal_request_id to create a new request.",
                            "renewal_request_id",
                        )
                    if current.status == "CANCELLED":
                        raise _ToolError(
                            "REQUEST_CANCELLED",
                            f"Renewal request {request_id} version {current.renewal_request_version} is CANCELLED and "
                            f"terminal; a new request must use a new identifier.",
                            "renewal_request_id",
                        )
                    new_id = request_id
                    new_version = current.renewal_request_version + 1
                    supersedes = current.renewal_request_version
                    sequence = None

                record = RenewalRequest(
                    renewal_request_id=new_id,
                    renewal_request_version=new_version,
                    supersedes_version=supersedes,
                    prescription_id=record_rx.prescription_id,
                    prescription_version=record_rx.prescription_version,
                    patient_id=record_rx.patient_id,
                    pharmacy_id=PHARMACY_ID,
                    prescriber_id=record_rx.prescriber_id,
                    reason=reason_text,
                    requested_refills=refills,
                    requested_at=self._now_str(),
                    status="OPEN",
                    notes=note,
                )
                key = _rr_key(new_id, new_version)
                self.config.renewal_requests[key] = record
                if sequence is not None:
                    self.config.renewal_request_seq = sequence
                return _ser_renewal_request(record)

            if renewal_request_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR", "renewal_request_id is required to cancel a renewal request.", "renewal_request_id"
                )
            request_id = _as_text(renewal_request_id, "renewal_request_id")
            current = self._current_request(request_id)
            if current is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Renewal request {request_id} is not stored; check list_renewal_requests.",
                    "renewal_request_id",
                )
            if current.status == "CANCELLED":
                raise _ToolError(
                    "REQUEST_CANCELLED",
                    f"Renewal request {request_id} version {current.renewal_request_version} is already CANCELLED.",
                    "renewal_request_id",
                )
            if self._current_renewal_decision(request_id, current.renewal_request_version) is not None:
                raise _ToolError(
                    "DECISION_EXISTS",
                    f"Renewal request {request_id} version {current.renewal_request_version} already carries a clinic "
                    f"decision, so it cannot be cancelled.",
                    "renewal_request_id",
                )
            record = RenewalRequest(
                renewal_request_id=request_id,
                renewal_request_version=current.renewal_request_version + 1,
                supersedes_version=current.renewal_request_version,
                prescription_id=current.prescription_id,
                prescription_version=current.prescription_version,
                patient_id=current.patient_id,
                pharmacy_id=current.pharmacy_id,
                prescriber_id=current.prescriber_id,
                reason=current.reason,
                requested_refills=current.requested_refills,
                requested_at=self._now_str(),
                status="CANCELLED",
                notes=note if note is not None else current.notes,
            )
            self.config.renewal_requests[_rr_key(record.renewal_request_id, record.renewal_request_version)] = record
            return _ser_renewal_request(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def import_renewal_decision(
        self,
        renewal_request_id: str,
        renewal_request_version: int,
        decision_version: int,
        supersedes_decision_version: Optional[int],
        prescription_id: str,
        prescription_version: int,
        patient_id: str,
        pharmacy_id: str,
        prescriber_id: str,
        decision: Literal["APPROVED", "DENIED", "CHANGE_REQUIRED"],
        authorized_refills: int,
        expires_on: Optional[str],
        denial_reason: Optional[str],
        decided_at: str,
    ) -> dict:
        """Receive one clinic renewal decision version against a stored renewal request version.

        Args:
            renewal_request_id: Request being answered; must already be stored.
            renewal_request_version: Exact request version the decision answers.
            decision_version: Starts at 1 for this request version; highest stored version is current.
            supersedes_decision_version: Prior decision version; null only for decision version 1.
            prescription_id: Prescription named by the decision; must match the request.
            prescription_version: Prescription version named by the decision; must match the request.
            patient_id: Patient named by the decision; must match the request.
            pharmacy_id: Must be PHM-014.
            prescriber_id: Prescriber named by the decision; must match the request.
            decision: APPROVED, DENIED or CHANGE_REQUIRED.
            authorized_refills: Refills granted; at least 0 for APPROVED and exactly 0 otherwise.
            expires_on: Local expiry date YYYY-MM-DD for APPROVED; null otherwise.
            denial_reason: Reason text for DENIED or CHANGE_REQUIRED; null for APPROVED.
            decided_at: UTC decision instant, at or after requested_at and not after the current instant.

        Returns:
            The stored wire object with every received value unchanged. A refusal carries success=false
            and an error code such as DUPLICATE_VERSION, REQUEST_CANCELLED, MISMATCH or TIMESTAMP_INVALID.
        """
        try:
            request_id = _as_text(renewal_request_id, "renewal_request_id")
            request_version = _as_int(renewal_request_version, "renewal_request_version", minimum=1)
            decision_no = _as_int(decision_version, "decision_version", minimum=1)
            supersedes = (
                None
                if supersedes_decision_version is None
                else _as_int(supersedes_decision_version, "supersedes_decision_version", minimum=1)
            )
            rx_id = _as_text(prescription_id, "prescription_id")
            rx_version = _as_int(prescription_version, "prescription_version", minimum=1)
            patient = _as_text(patient_id, "patient_id")
            pharmacy = _as_text(pharmacy_id, "pharmacy_id")
            prescriber = _as_text(prescriber_id, "prescriber_id")
            outcome = _as_text(decision, "decision")
            if outcome not in ("APPROVED", "DENIED", "CHANGE_REQUIRED"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"decision must be APPROVED, DENIED or CHANGE_REQUIRED; got {outcome!r}.",
                    "decision",
                )
            refills = _as_int(authorized_refills, "authorized_refills", minimum=0)
            denial = _as_optional_text(denial_reason, "denial_reason")
            decided = _parse_ts(decided_at, "decided_at")

            request = self.config.renewal_requests.get(_rr_key(request_id, request_version))
            if request is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Renewal request {request_id} version {request_version} is not stored; import only answers "
                    f"stored request versions.",
                    "renewal_request_version",
                )
            if request.status != "OPEN":
                raise _ToolError(
                    "REQUEST_CANCELLED",
                    f"Renewal request {request_id} version {request_version} has status {request.status} and is not "
                    f"reviewable; a decision may only answer an OPEN request version.",
                    "renewal_request_version",
                )
            if (
                pharmacy != PHARMACY_ID
                or request.pharmacy_id != pharmacy
                or request.prescriber_id != prescriber
                or request.patient_id != patient
                or request.prescription_id != rx_id
                or request.prescription_version != rx_version
            ):
                raise _ToolError(
                    "MISMATCH",
                    f"Decision identities must match request {request_id} version {request_version}: "
                    f"pharmacy {PHARMACY_ID}, prescriber {request.prescriber_id}, patient {request.patient_id}, "
                    f"prescription {request.prescription_id} version {request.prescription_version}.",
                    "prescription_version",
                )
            requested_moment = _parse_ts(request.requested_at, "requested_at")
            if decided < requested_moment or decided > self._now():
                raise _ToolError(
                    "TIMESTAMP_INVALID",
                    f"decided_at {decided_at} must be at or after requested_at {request.requested_at} and not later "
                    f"than the current instant {self._now_str()}.",
                    "decided_at",
                )
            if decision_no == 1:
                if supersedes is not None:
                    raise _ToolError(
                        "VERSION_CHAIN_INVALID",
                        f"supersedes_decision_version must be null for decision version 1; got {supersedes}.",
                        "supersedes_decision_version",
                    )
            elif supersedes is None or supersedes >= decision_no:
                raise _ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"supersedes_decision_version must name a version below {decision_no}; got {supersedes!r}.",
                    "supersedes_decision_version",
                )
            if outcome == "APPROVED":
                if expires_on is None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "APPROVED requires expires_on as a YYYY-MM-DD date.", "expires_on"
                    )
                expiry = _as_date(expires_on, "expires_on")
                if expiry < _local_date_of(decided):
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"expires_on {expires_on} must be on or after the local date of decided_at "
                        f"({_local_date_of(decided).isoformat()}).",
                        "expires_on",
                    )
                if denial is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "APPROVED requires a null denial_reason.", "denial_reason"
                    )
            else:
                if refills != 0:
                    raise _ToolError(
                        "VALIDATION_ERROR", f"{outcome} requires authorized_refills 0; got {refills}.", "authorized_refills"
                    )
                if expires_on is not None:
                    raise _ToolError("VALIDATION_ERROR", f"{outcome} requires a null expires_on.", "expires_on")
                if denial is None or not denial.strip():
                    raise _ToolError(
                        "VALIDATION_ERROR", f"{outcome} requires a non-null denial_reason.", "denial_reason"
                    )
            key = _rrd_key(request_id, request_version, decision_no)
            if key in self.config.renewal_decisions:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    f"Decision version {decision_no} already exists for request {request_id} version {request_version}.",
                    "decision_version",
                )
            record = RenewalDecision(
                renewal_request_id=request_id,
                renewal_request_version=request_version,
                decision_version=decision_no,
                supersedes_decision_version=supersedes,
                prescription_id=rx_id,
                prescription_version=rx_version,
                patient_id=patient,
                pharmacy_id=pharmacy,
                prescriber_id=prescriber,
                decision=outcome,
                authorized_refills=refills,
                expires_on=expires_on,
                denial_reason=denial,
                decided_at=_fmt_ts(decided),
                received_at=self._now_str(),
            )
            self.config.renewal_decisions[key] = record
            return _ser_renewal_decision(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_renewal_requests(
        self,
        renewal_request_id: Optional[str] = None,
        prescription_id: Optional[str] = None,
        status: Optional[Literal["OPEN", "CANCELLED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read stored renewal request versions with their decision versions and applicability.

        Args:
            renewal_request_id: Return only this request identifier; omit for all.
            prescription_id: Return only requests citing this prescription; omit for all.
            status: Return only OPEN or CANCELLED request versions; omit for all.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset. Each item carries the wire values plus is_current and a
            decisions array; each decision adds received_at, is_current_decision and applicable so the
            operator can see which approval currently extends the prescription's fill allowance.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            if status is not None and status not in ("OPEN", "CANCELLED"):
                raise _ToolError("VALIDATION_ERROR", f"status must be OPEN or CANCELLED; got {status!r}.", "status")
            today = self._today()
            rows = list(self.config.renewal_requests.values())
            if renewal_request_id is not None:
                rows = [row for row in rows if row.renewal_request_id == renewal_request_id]
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            rows.sort(key=lambda row: (row.renewal_request_id, -row.renewal_request_version))
            items = []
            for row in rows:
                item = _ser_renewal_request(row)
                current = self._current_request(row.renewal_request_id)
                item["is_current"] = bool(current and current.renewal_request_version == row.renewal_request_version)
                decisions = []
                row_decisions = [
                    decision
                    for decision in self.config.renewal_decisions.values()
                    if decision.renewal_request_id == row.renewal_request_id
                    and decision.renewal_request_version == row.renewal_request_version
                ]
                row_decisions.sort(key=lambda decision: decision.decision_version)
                current_decision = self._current_renewal_decision(row.renewal_request_id, row.renewal_request_version)
                prescription = self._rx(row.prescription_id, row.prescription_version)
                prescription_usable = bool(
                    prescription is not None and self._rx_is_current(prescription) and prescription.status == "ACTIVE"
                )
                for decision in row_decisions:
                    entry = _ser_renewal_decision(decision)
                    entry["received_at"] = decision.received_at
                    entry["is_current_decision"] = bool(
                        current_decision is not None and current_decision.decision_version == decision.decision_version
                    )
                    applicable = (
                        entry["is_current_decision"]
                        and decision.decision == "APPROVED"
                        and row.status == "OPEN"
                        and item["is_current"]
                        and prescription_usable
                        and decision.expires_on is not None
                        and _as_date(decision.expires_on, "expires_on") >= today
                    )
                    entry["applicable"] = bool(applicable)
                    decisions.append(entry)
                item["decisions"] = decisions
                items.append(item)
            return _page(items, page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    # -- dispensing ---------------------------------------------------------

    @tool
    def create_dispense_record(
        self,
        prescription_id: str,
        prescription_version: int,
        quantity_dispensed: int,
        days_supply: int,
        claim_id: str,
        claim_version: int,
        decision_version: int,
        lot_id: Optional[str] = None,
    ) -> dict:
        """Record a fill that consumes an unexpired lot under the exact current PAID claim decision.

        Args:
            prescription_id: Prescription being filled, from list_prescriptions.
            prescription_version: Exact current ACTIVE prescription version being filled.
            quantity_dispensed: Positive integer quantity consumed; must equal the claim quantity.
            days_supply: Positive integer days supply; must equal the claim days_supply.
            claim_id: Claim being applied, from list_claims.
            claim_version: Exact claim version; must be the current version for that claim identifier.
            decision_version: Exact decision version; must be the current PAID decision for that claim version.
            lot_id: Lot to consume from list_inventory_lots; omit to pick the earliest-expiring sufficient lot.

        Returns:
            The DISPENSED record with fill_number, fill_date, lot, ingredient_cost, dispensing_fee and
            patient_pay_collected. A refusal carries success=false with a code such as CLAIM_MISMATCH,
            CLAIM_NOT_PAYABLE, REFILLS_EXHAUSTED, INSUFFICIENT_STOCK or LOT_EXPIRED.
        """
        try:
            pid = _as_text(prescription_id, "prescription_id")
            version = _as_int(prescription_version, "prescription_version", minimum=1)
            quantity = _as_int(quantity_dispensed, "quantity_dispensed", minimum=1)
            days = _as_int(days_supply, "days_supply", minimum=1)
            claim_ref = _as_text(claim_id, "claim_id")
            claim_ver = _as_int(claim_version, "claim_version", minimum=1)
            decision_no = _as_int(decision_version, "decision_version", minimum=1)
            chosen_lot_id = None if lot_id is None else _as_text(lot_id, "lot_id")

            record_rx = self._require_rx_dispensable(pid, version)
            today = self._today()
            fill_date = today.isoformat()
            now_text = self._now_str()

            claim = self.config.claims.get(_claim_key(claim_ref, claim_ver))
            if claim is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Claim {claim_ref} version {claim_ver} is not stored; check list_claims.",
                    "claim_version",
                )
            current_claim = self._current_claim(claim_ref)
            if (
                current_claim is None
                or current_claim.claim_version != claim_ver
                or claim.prescription_id != pid
                or claim.prescription_version != version
                or claim.patient_id != record_rx.patient_id
                or claim.quantity != quantity
                or claim.quantity_unit != record_rx.quantity_unit
                or claim.days_supply != days
                or claim.fill_date != fill_date
            ):
                raise _ToolError(
                    "CLAIM_MISMATCH",
                    f"Claim {claim_ref} version {claim_ver} must be the current claim version citing prescription "
                    f"{pid} version {version} with quantity {quantity}, unit {record_rx.quantity_unit}, days supply "
                    f"{days} and fill date {fill_date}.",
                    "claim_version",
                )
            decision = self._current_claim_decision(claim_ref, claim_ver)
            if decision is None or decision.decision_version != decision_no or decision.status != "PAID":
                raise _ToolError(
                    "CLAIM_NOT_PAYABLE",
                    f"Decision version {decision_no} is not the current PAID decision for claim {claim_ref} version "
                    f"{claim_ver}; only the current PAID decision authorizes a fill.",
                    "decision_version",
                )
            for row in self.config.dispense_records.values():
                if (
                    row.status == "DISPENSED"
                    and row.claim_id == claim_ref
                    and row.claim_version == claim_ver
                ):
                    raise _ToolError(
                        "CLAIM_ALREADY_APPLIED",
                        f"Claim {claim_ref} version {claim_ver} already authorizes dispense {row.dispense_id}; submit a "
                        f"new claim version for another fill.",
                        "claim_version",
                    )

            accounting = self._accounting(record_rx, today)
            approvals = self._applicable_approvals(record_rx, today)
            approved_capacity = accounting["base_fills"] + sum(d.authorized_refills for d in approvals)
            if accounting["fills_recorded"] >= approved_capacity or (
                accounting["fills_recorded"] >= accounting["base_fills"] and not approvals
            ):
                raise _ToolError(
                    "REFILLS_EXHAUSTED",
                    f"Prescription {pid} version {version} has {accounting['fills_recorded']} fill(s) recorded against "
                    f"{approved_capacity} allowed; a current applicable APPROVED renewal decision with expires_on on "
                    f"or after {fill_date} is required before another fill.",
                    "prescription_version",
                )
            fill_number = accounting["fills_recorded"]
            if fill_number > 99:
                raise _ToolError(
                    "REFILLS_EXHAUSTED",
                    f"fill_number would be {fill_number}; the NCPDP refill range is 0-99.",
                    "prescription_version",
                )

            lots = list(self.config.inventory_lots.values())
            unexpired = [
                lot
                for lot in lots
                if lot.drug_ndc == record_rx.drug_ndc
                and _as_date(lot.expiration_date, "expiration_date") > today
            ]
            if chosen_lot_id is not None:
                lot = self.config.inventory_lots.get(chosen_lot_id)
                if lot is None:
                    raise _ToolError(
                        "UNKNOWN_RECORD",
                        f"Lot {chosen_lot_id} is not stored; check list_inventory_lots.",
                        "lot_id",
                    )
                if lot.drug_ndc != record_rx.drug_ndc:
                    raise _ToolError(
                        "LOT_MISMATCH",
                        f"Lot {chosen_lot_id} holds NDC {lot.drug_ndc}; prescription {pid} requires "
                        f"{record_rx.drug_ndc}.",
                        "lot_id",
                    )
                if _as_date(lot.expiration_date, "expiration_date") <= today:
                    raise _ToolError(
                        "LOT_EXPIRED",
                        f"Lot {chosen_lot_id} expired on {lot.expiration_date}; only a lot expiring after "
                        f"{fill_date} may be dispensed.",
                        "lot_id",
                    )
                if lot.quantity_on_hand < quantity:
                    raise _ToolError(
                        "INSUFFICIENT_STOCK",
                        f"Lot {chosen_lot_id} holds {lot.quantity_on_hand} {lot.quantity_unit}; "
                        f"{quantity} needed.",
                        "lot_id",
                    )
            else:
                usable = [lot for lot in unexpired if lot.quantity_on_hand >= quantity]
                if not usable:
                    expired_with_stock = [
                        lot
                        for lot in lots
                        if lot.drug_ndc == record_rx.drug_ndc
                        and lot.quantity_on_hand >= quantity
                        and _as_date(lot.expiration_date, "expiration_date") <= today
                    ]
                    if expired_with_stock:
                        raise _ToolError(
                            "LOT_EXPIRED",
                            f"Only expired lots of {record_rx.drug_ndc} hold {quantity} "
                            f"{record_rx.quantity_unit}; record a fresh receipt first.",
                            "lot_id",
                        )
                    raise _ToolError(
                        "INSUFFICIENT_STOCK",
                        f"No unexpired lot of {record_rx.drug_ndc} holds {quantity} {record_rx.quantity_unit}; "
                        f"record an inventory receipt first.",
                        "lot_id",
                    )
                usable.sort(key=lambda row: (_as_date(row.expiration_date, "expiration_date"), row.lot_id))
                lot = usable[0]

            drug = self._drug(record_rx.drug_ndc)
            if drug is None:
                raise _ToolError(
                    "UNKNOWN_DRUG",
                    f"drug_ndc {record_rx.drug_ndc} is not in the drug file.",
                    "drug_ndc",
                )

            taken = set(self.config.dispense_records)
            dispense_id, sequence = self._peek_id("dispense_seq", list(taken), lambda n: f"DSP-{self._year()}-{n:06d}")

            record = DispenseRecord(
                dispense_id=dispense_id,
                prescription_id=pid,
                prescription_version=version,
                patient_id=record_rx.patient_id,
                pharmacy_id=PHARMACY_ID,
                drug_ndc=lot.drug_ndc,
                drug_name=record_rx.drug_name,
                quantity_dispensed=quantity,
                quantity_unit=record_rx.quantity_unit,
                days_supply=days,
                fill_number=fill_number,
                fill_date=fill_date,
                dispensed_at=now_text,
                lot_id=lot.lot_id,
                lot_number=lot.lot_number,
                expiration_date=lot.expiration_date,
                ingredient_cost_cents=lot.unit_cost_cents * quantity,
                dispensing_fee_cents=drug.dispensing_fee_cents,
                patient_pay_collected_cents=decision.patient_pay_cents,
                claim_id=claim_ref,
                claim_version=claim_ver,
                decision_version=decision_no,
                status="DISPENSED",
                voided_reason=None,
                voided_at=None,
            )
            lot.quantity_on_hand = lot.quantity_on_hand - quantity
            self.config.dispense_records[dispense_id] = record
            self.config.dispense_seq = sequence
            return _ser_dispense(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def void_dispense_record(self, dispense_id: str, voided_reason: str) -> dict:
        """Void a mistaken local fill, restoring its lot quantity and fill slot.

        Args:
            dispense_id: Dispense record to void, from the create_dispense_record result.
            voided_reason: Reason recorded on the voided dispense and later returned by list_dispenses.

        Returns:
            The voided record's identity, status VOIDED, voided_reason, voided_at, restored lot_id and
            quantity_dispensed, and the applied claim and decision versions. A refusal carries
            success=false with code DELIVERY_EXISTS, INVALID_STATE or UNKNOWN_RECORD.
        """
        try:
            reference = _as_text(dispense_id, "dispense_id")
            reason = _as_text(voided_reason, "voided_reason")
            record = self.config.dispense_records.get(reference)
            if record is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Dispense {reference} is not stored; use the dispense_id returned by create_dispense_record.",
                    "dispense_id",
                )
            if record.status != "DISPENSED":
                raise _ToolError(
                    "INVALID_STATE",
                    f"Dispense {reference} already has status {record.status}.",
                    "dispense_id",
                )
            citing = [
                row
                for row in self.config.delivery_requests.values()
                if row.dispense_id == reference
            ]
            blocking_requests = []
            for row in citing:
                current_request = self._current_request_version(row.delivery_id)
                if (
                    current_request is not None
                    and current_request.request_version == row.request_version
                    and current_request.dispense_id == reference
                    and current_request.status == "REQUESTED"
                ):
                    blocking_requests.append(current_request)
            if blocking_requests:
                raise _ToolError(
                    "DELIVERY_EXISTS",
                    f"Delivery request {blocking_requests[0].delivery_id} version "
                    f"{blocking_requests[0].request_version} already cites dispense {reference}; cancel or await "
                    f"delivery before voiding.",
                    "dispense_id",
                )
            citing_versions = {(row.delivery_id, row.request_version) for row in citing}
            for confirmation in self.config.delivery_confirmations.values():
                if (confirmation.delivery_id, confirmation.request_version) in citing_versions:
                    raise _ToolError(
                        "DELIVERY_EXISTS",
                        f"Courier confirmation {confirmation.delivery_id} version {confirmation.request_version} "
                        f"confirmation {confirmation.confirmation_version} exists for dispense {reference}.",
                        "dispense_id",
                    )
            lot = self.config.inventory_lots.get(record.lot_id)
            if lot is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Lot {record.lot_id} consumed by dispense {reference} is not stored.",
                    "lot_id",
                )
            lot.quantity_on_hand = lot.quantity_on_hand + record.quantity_dispensed
            record.status = "VOIDED"
            record.voided_reason = reason
            record.voided_at = self._now_str()
            return {
                "dispense_id": record.dispense_id,
                "status": record.status,
                "voided_reason": record.voided_reason,
                "voided_at": record.voided_at,
                "lot_id": record.lot_id,
                "quantity_dispensed": record.quantity_dispensed,
                "claim_id": record.claim_id,
                "claim_version": record.claim_version,
                "decision_version": record.decision_version,
            }
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_dispenses(
        self,
        dispense_id: Optional[str] = None,
        prescription_id: Optional[str] = None,
        prescription_version: Optional[int] = None,
        patient_id: Optional[str] = None,
        status: Optional[Literal["DISPENSED", "VOIDED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read local dispense records with every stored field, including voided reasons.

        Args:
            dispense_id: Return only this local dispense identifier; omit for all.
            prescription_id: Return only dispenses of this prescription; omit for all.
            prescription_version: Return only dispenses of this exact prescription version; omit for all.
            patient_id: Return only dispenses for this pseudonymous patient; omit for all.
            status: Return only DISPENSED or VOIDED records; omit for all.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset, ordered by dispensed_at then dispense_id. Each item carries every
            stored field: prescription and patient identity, quantity, days_supply, fill_number, fill_date,
            dispensed_at, lot_id, lot_number, expiration_date, ingredient_cost, dispensing_fee,
            patient_pay_collected, applied claim and decision versions, status, voided_reason and voided_at.
            Voided records remain returned unless a status filter excludes them.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            if status is not None and status not in ("DISPENSED", "VOIDED"):
                raise _ToolError(
                    "VALIDATION_ERROR", f"status must be DISPENSED or VOIDED; got {status!r}.", "status"
                )
            version = (
                None
                if prescription_version is None
                else _as_int(prescription_version, "prescription_version", minimum=1)
            )
            rows = list(self.config.dispense_records.values())
            if dispense_id is not None:
                rows = [row for row in rows if row.dispense_id == dispense_id]
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if version is not None:
                rows = [row for row in rows if row.prescription_version == version]
            if patient_id is not None:
                rows = [row for row in rows if row.patient_id == patient_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            rows.sort(key=lambda row: (row.dispensed_at, row.dispense_id))
            return _page([_ser_dispense(row) for row in rows], page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    # -- claims -------------------------------------------------------------

    @tool
    def export_pharmacy_claim(
        self,
        prescription_id: str,
        prescription_version: int,
        quantity: int,
        days_supply: int,
        claim_id: Optional[str] = None,
    ) -> dict:
        """Submit a versioned pharmacy claim to Wabash Prescription Benefits (PBM-441).

        Args:
            prescription_id: Prescription being billed, from list_prescriptions.
            prescription_version: Exact current ACTIVE prescription version.
            quantity: Planned fill quantity, positive integer.
            days_supply: Planned days supply, positive integer.
            claim_id: Existing claim identifier for a resubmission; omit to create a new claim.

        Returns:
            The flat claim wire object for the new claim version, priced from the drug file. A refusal
            carries success=false with an error code such as PRESCRIPTION_NOT_DISPENSABLE, UNKNOWN_RECORD,
            MISMATCH or VERSION_CHAIN_INVALID.
        """
        try:
            pid = _as_text(prescription_id, "prescription_id")
            version = _as_int(prescription_version, "prescription_version", minimum=1)
            qty = _as_int(quantity, "quantity", minimum=1)
            days = _as_int(days_supply, "days_supply", minimum=1)
            record_rx = self._require_rx_dispensable(pid, version)
            drug = self._drug(record_rx.drug_ndc)
            if drug is None:
                raise _ToolError(
                    "UNKNOWN_DRUG", f"drug_ndc {record_rx.drug_ndc} is not in the drug file.", "drug_ndc"
                )

            if claim_id is None:
                taken = {row.claim_id for row in self.config.claims.values()}
                local = _local_dt(self._now())
                new_id, sequence = self._peek_id(
                    "claim_seq",
                    list(taken),
                    lambda n: f"CLM-{local.year}-{local.month:02d}{local.day:02d}-{n:04d}",
                )
                new_version = 1
                supersedes = None
            else:
                reference = _as_text(claim_id, "claim_id")
                current = self._current_claim(reference)
                if current is None:
                    raise _ToolError(
                        "UNKNOWN_RECORD",
                        f"Claim {reference} is not stored; omit claim_id to submit a new claim.",
                        "claim_id",
                    )
                if current.prescription_id != pid or current.prescription_version != version:
                    raise _ToolError(
                        "MISMATCH",
                        f"A resubmission of claim {reference} must keep prescription {current.prescription_id} "
                        f"version {current.prescription_version}.",
                        "prescription_id",
                    )
                new_id = reference
                new_version = current.claim_version + 1
                supersedes = current.claim_version
                sequence = None

            ingredient = drug.unit_cost_cents * qty
            fee = drug.dispensing_fee_cents
            record = PharmacyClaim(
                claim_id=new_id,
                claim_version=new_version,
                supersedes_claim_version=supersedes,
                prescription_id=pid,
                prescription_version=version,
                patient_id=record_rx.patient_id,
                pharmacy_id=PHARMACY_ID,
                plan_id=PLAN_ID,
                drug_ndc=record_rx.drug_ndc,
                quantity=qty,
                quantity_unit=record_rx.quantity_unit,
                days_supply=days,
                fill_date=self._today().isoformat(),
                ingredient_cost_cents=ingredient,
                dispensing_fee_cents=fee,
                submitted_charge_cents=ingredient + fee,
                submitted_at=self._now_str(),
            )
            self.config.claims[_claim_key(new_id, new_version)] = record
            if sequence is not None:
                self.config.claim_seq = sequence
            return _ser_claim(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def import_claim_decision(
        self,
        claim_id: str,
        claim_version: int,
        decision_version: int,
        supersedes_decision_version: Optional[int],
        patient_id: str,
        pharmacy_id: str,
        plan_id: str,
        status: Literal["PAID", "REJECTED"],
        plan_pay: float,
        patient_pay: float,
        reject_code: Optional[str],
        reject_reason: Optional[str],
        payment_reference: Optional[str],
        adjudicated_at: str,
    ) -> dict:
        """Receive one PBM claim decision version for a stored claim version.

        Args:
            claim_id: Claim being decided; must already be stored.
            claim_version: Exact claim version decided.
            decision_version: Starts at 1 for this claim version; highest stored version is current.
            supersedes_decision_version: Prior decision version; null only for decision version 1.
            patient_id: Must match the claim's patient.
            pharmacy_id: Must be PHM-014.
            plan_id: Must be PBM-441.
            status: PAID or REJECTED.
            plan_pay: Decimal USD plan payment, zero or greater when PAID and exactly 0 when REJECTED.
            patient_pay: Decimal USD patient pay, zero or greater when PAID and exactly 0 when REJECTED.
            reject_code: PBM reject code stored verbatim, e.g. 75; null for PAID.
            reject_reason: PBM reject description stored verbatim; null for PAID.
            payment_reference: Payer payment reference, required for PAID and null for REJECTED.
            adjudicated_at: UTC adjudication instant, at or after submitted_at and not after the current instant.

        Returns:
            The stored wire object with every received value unchanged, including the payment split.
            A refusal carries success=false with a code such as DUPLICATE_VERSION, MISMATCH,
            TIMESTAMP_INVALID or VERSION_CHAIN_INVALID.
        """
        try:
            reference = _as_text(claim_id, "claim_id")
            claim_ver = _as_int(claim_version, "claim_version", minimum=1)
            decision_no = _as_int(decision_version, "decision_version", minimum=1)
            supersedes = (
                None
                if supersedes_decision_version is None
                else _as_int(supersedes_decision_version, "supersedes_decision_version", minimum=1)
            )
            patient = _as_text(patient_id, "patient_id")
            pharmacy = _as_text(pharmacy_id, "pharmacy_id")
            plan = _as_text(plan_id, "plan_id")
            outcome = _as_text(status, "status")
            if outcome not in ("PAID", "REJECTED"):
                raise _ToolError("VALIDATION_ERROR", f"status must be PAID or REJECTED; got {outcome!r}.", "status")
            plan_cents = _nonneg_cents(plan_pay, "plan_pay")
            patient_cents = _nonneg_cents(patient_pay, "patient_pay")
            code = _as_optional_text(reject_code, "reject_code")
            reason = _as_optional_text(reject_reason, "reject_reason")
            payment_ref = _as_optional_text(payment_reference, "payment_reference")
            adjudicated = _parse_ts(adjudicated_at, "adjudicated_at")

            claim = self.config.claims.get(_claim_key(reference, claim_ver))
            if claim is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Claim {reference} version {claim_ver} is not stored; decisions may only answer stored claim "
                    f"versions.",
                    "claim_version",
                )
            if pharmacy != PHARMACY_ID or plan != PLAN_ID or patient != claim.patient_id or claim.pharmacy_id != pharmacy:
                raise _ToolError(
                    "MISMATCH",
                    f"Decision identities must match claim {reference} version {claim_ver}: pharmacy {PHARMACY_ID}, "
                    f"plan {PLAN_ID}, patient {claim.patient_id}.",
                    "patient_id",
                )
            submitted = _parse_ts(claim.submitted_at, "submitted_at")
            if adjudicated < submitted or adjudicated > self._now():
                raise _ToolError(
                    "TIMESTAMP_INVALID",
                    f"adjudicated_at {adjudicated_at} must be at or after submitted_at {claim.submitted_at} and not "
                    f"later than the current instant {self._now_str()}.",
                    "adjudicated_at",
                )
            if decision_no == 1:
                if supersedes is not None:
                    raise _ToolError(
                        "VERSION_CHAIN_INVALID",
                        f"supersedes_decision_version must be null for decision version 1; got {supersedes}.",
                        "supersedes_decision_version",
                    )
            elif supersedes is None or supersedes >= decision_no:
                raise _ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"supersedes_decision_version must name a version below {decision_no}; got {supersedes!r}.",
                    "supersedes_decision_version",
                )
            if outcome == "PAID":
                if plan_cents < 0 or patient_cents < 0:
                    raise _ToolError(
                        "VALIDATION_ERROR", "PAID requires plan_pay and patient_pay of zero or greater.", "plan_pay"
                    )
                if not payment_ref:
                    raise _ToolError(
                        "VALIDATION_ERROR", "PAID requires a non-null payment_reference.", "payment_reference"
                    )
                if code is not None or reason is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "PAID requires null reject_code and reject_reason.", "reject_code"
                    )
            else:
                if plan_cents != 0 or patient_cents != 0:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "REJECTED requires plan_pay 0 and patient_pay 0.",
                        "plan_pay",
                    )
                if not code or not reason:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "REJECTED requires a non-null reject_code and reject_reason.",
                        "reject_code",
                    )
                if payment_ref is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "REJECTED requires a null payment_reference.", "payment_reference"
                    )
            key = _claimd_key(reference, claim_ver, decision_no)
            if key in self.config.claim_decisions:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    f"Decision version {decision_no} already exists for claim {reference} version {claim_ver}.",
                    "decision_version",
                )
            record = ClaimDecision(
                claim_id=reference,
                claim_version=claim_ver,
                decision_version=decision_no,
                supersedes_decision_version=supersedes,
                patient_id=patient,
                pharmacy_id=pharmacy,
                plan_id=plan,
                status=outcome,
                plan_pay_cents=plan_cents,
                patient_pay_cents=patient_cents,
                reject_code=code,
                reject_reason=reason,
                payment_reference=payment_ref,
                adjudicated_at=_fmt_ts(adjudicated),
                received_at=self._now_str(),
            )
            self.config.claim_decisions[key] = record
            return _ser_claim_decision(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_claims(
        self,
        claim_id: Optional[str] = None,
        prescription_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read stored claim versions with their decision versions and current decision.

        Args:
            claim_id: Return only this claim identifier; omit for all.
            prescription_id: Return only claims for this prescription; omit for all.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset. Each item carries the claim wire values plus is_current and a
            decisions array; each decision adds received_at and is_current_decision so the operator can cite
            the exact claim and decision version a fill will apply.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            rows = list(self.config.claims.values())
            if claim_id is not None:
                rows = [row for row in rows if row.claim_id == claim_id]
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            rows.sort(key=lambda row: (row.claim_id, -row.claim_version))
            items = []
            for row in rows:
                item = _ser_claim(row)
                current = self._current_claim(row.claim_id)
                item["is_current"] = bool(current and current.claim_version == row.claim_version)
                decisions = []
                row_decisions = [
                    decision
                    for decision in self.config.claim_decisions.values()
                    if decision.claim_id == row.claim_id and decision.claim_version == row.claim_version
                ]
                row_decisions.sort(key=lambda decision: decision.decision_version)
                current_decision = self._current_claim_decision(row.claim_id, row.claim_version)
                for decision in row_decisions:
                    entry = _ser_claim_decision(decision)
                    entry["received_at"] = decision.received_at
                    entry["is_current_decision"] = bool(
                        current_decision is not None and current_decision.decision_version == decision.decision_version
                    )
                    decisions.append(entry)
                item["decisions"] = decisions
                items.append(item)
            return _page(items, page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    # -- replenishment ------------------------------------------------------

    @tool
    def export_purchase_order(
        self,
        purchase_order_id: Optional[str] = None,
        status: Literal["SUBMITTED", "CANCELLED"] = "SUBMITTED",
        line_items: Optional[List[Dict[str, Optional[Union[str, int]]]]] = None,
        requested_delivery_date: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Submit a versioned replenishment order to Kettle Wholesale Drug (WHL-118).

        Args:
            purchase_order_id: Existing order identifier for a superseding or cancelled version; omit to create one.
            status: SUBMITTED to create or correct an order, CANCELLED to retire it; default SUBMITTED.
            line_items: Order lines required for SUBMITTED; each item carries drug_ndc (string) and
                quantity_ordered (positive integer). Prices come from the drug file, never from the caller.
            requested_delivery_date: Local requested delivery date YYYY-MM-DD, on or after today, for SUBMITTED.
            notes: Optional note; null or omitted means none.

        Returns:
            The flat purchase order wire object for the new version with line numbers, unit costs and
            order_total. A refusal carries success=false with a code such as UNKNOWN_DRUG,
            REQUEST_CANCELLED or SHIPMENT_EXISTS.
        """
        try:
            state = _as_text(status, "status")
            if state not in ("SUBMITTED", "CANCELLED"):
                raise _ToolError(
                    "VALIDATION_ERROR", f"status must be SUBMITTED or CANCELLED; got {state!r}.", "status"
                )
            note = _as_optional_text(notes, "notes")
            taken = {row.purchase_order_id for row in self.config.purchase_orders.values()}

            if state == "SUBMITTED":
                if not isinstance(line_items, list) or not line_items:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "line_items must be a non-empty list of objects with drug_ndc and quantity_ordered.",
                        "line_items",
                    )
                lines: List[PurchaseOrderLine] = []
                for index, entry in enumerate(line_items, start=1):
                    if not isinstance(entry, dict):
                        raise _ToolError(
                            "VALIDATION_ERROR", f"line_items[{index}] must be an object.", "line_items"
                        )
                    if "drug_ndc" not in entry or "quantity_ordered" not in entry:
                        raise _ToolError(
                            "VALIDATION_ERROR",
                            f"line_items[{index}] requires drug_ndc and quantity_ordered.",
                            "line_items",
                        )
                    ndc = _as_text(entry.get("drug_ndc"), f"line_items[{index}].drug_ndc")
                    qty = _as_int(entry.get("quantity_ordered"), f"line_items[{index}].quantity_ordered", minimum=1)
                    drug = self._drug(ndc)
                    if drug is None:
                        known = ", ".join(row.drug_ndc for row in self.config.reference.drugs)
                        raise _ToolError(
                            "UNKNOWN_DRUG",
                            f"line_items[{index}].drug_ndc must be a drug file NDC ({known}); got {ndc!r}.",
                            "line_items",
                        )
                    lines.append(
                        PurchaseOrderLine(
                            line_number=index,
                            drug_ndc=drug.drug_ndc,
                            drug_name=drug.drug_name,
                            quantity_ordered=qty,
                            quantity_unit=drug.quantity_unit,
                            unit_cost_cents=drug.unit_cost_cents,
                        )
                    )
                if requested_delivery_date is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "requested_delivery_date is required for a SUBMITTED order.",
                        "requested_delivery_date",
                    )
                delivery_date = _as_date(requested_delivery_date, "requested_delivery_date")
                if delivery_date < self._today():
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"requested_delivery_date {requested_delivery_date} must be on or after "
                        f"{self._today().isoformat()}.",
                        "requested_delivery_date",
                    )
                if purchase_order_id is None:
                    new_id, sequence = self._peek_id(
                        "purchase_order_seq", list(taken), lambda n: f"PO-{self._year()}-{n:05d}"
                    )
                    new_version = 1
                    supersedes = None
                else:
                    reference = _as_text(purchase_order_id, "purchase_order_id")
                    current = self._current_order(reference)
                    if current is None:
                        raise _ToolError(
                            "UNKNOWN_RECORD",
                            f"Purchase order {reference} is not stored; omit purchase_order_id to create a new order.",
                            "purchase_order_id",
                        )
                    if current.status == "CANCELLED":
                        raise _ToolError(
                            "REQUEST_CANCELLED",
                            f"Purchase order {reference} version {current.order_version} is CANCELLED and terminal.",
                            "purchase_order_id",
                        )
                    new_id = reference
                    new_version = current.order_version + 1
                    supersedes = current.order_version
                    sequence = None
                total = sum(line.quantity_ordered * line.unit_cost_cents for line in lines)
                record = PurchaseOrder(
                    purchase_order_id=new_id,
                    order_version=new_version,
                    supersedes_version=supersedes,
                    pharmacy_id=PHARMACY_ID,
                    distributor_account_id=WHOLESALER_ACCOUNT_ID,
                    line_items=lines,
                    order_total_cents=total,
                    requested_delivery_date=delivery_date.isoformat(),
                    submitted_at=self._now_str(),
                    status="SUBMITTED",
                    notes=note,
                )
                self.config.purchase_orders[_po_key(new_id, new_version)] = record
                if sequence is not None:
                    self.config.purchase_order_seq = sequence
                return _ser_purchase_order(record)

            if purchase_order_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    "purchase_order_id is required to cancel a purchase order.",
                    "purchase_order_id",
                )
            reference = _as_text(purchase_order_id, "purchase_order_id")
            current = self._current_order(reference)
            if current is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Purchase order {reference} is not stored; check list_purchase_orders.",
                    "purchase_order_id",
                )
            if current.status == "CANCELLED":
                raise _ToolError(
                    "REQUEST_CANCELLED",
                    f"Purchase order {reference} version {current.order_version} is already CANCELLED.",
                    "purchase_order_id",
                )
            for shipment in self.config.shipment_confirmations.values():
                if (
                    shipment.purchase_order_id == reference
                    and shipment.order_version == current.order_version
                    and (shipment.status != "CANCELLED" or shipment.received_at is not None)
                ):
                    raise _ToolError(
                        "SHIPMENT_EXISTS",
                        f"Shipment {shipment.shipment_id} version {shipment.shipment_version} already cites purchase "
                        f"order {reference} version {current.order_version}, so it cannot be cancelled.",
                        "purchase_order_id",
                    )
            record = PurchaseOrder(
                purchase_order_id=reference,
                order_version=current.order_version + 1,
                supersedes_version=current.order_version,
                pharmacy_id=current.pharmacy_id,
                distributor_account_id=current.distributor_account_id,
                line_items=[line.model_copy() for line in current.line_items],
                order_total_cents=current.order_total_cents,
                requested_delivery_date=current.requested_delivery_date,
                submitted_at=self._now_str(),
                status="CANCELLED",
                notes=note if note is not None else current.notes,
            )
            self.config.purchase_orders[_po_key(reference, record.order_version)] = record
            return _ser_purchase_order(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    def _current_order(self, purchase_order_id: str) -> Optional[PurchaseOrder]:
        rows = [row for row in self.config.purchase_orders.values() if row.purchase_order_id == purchase_order_id]
        if not rows:
            return None
        return max(rows, key=lambda row: row.order_version)

    @tool
    def import_shipment_confirmation(
        self,
        purchase_order_id: str,
        order_version: int,
        shipment_id: str,
        shipment_version: int,
        supersedes_shipment_version: Optional[int],
        pharmacy_id: str,
        distributor_account_id: str,
        carrier: str,
        tracking_number: str,
        shipped_at: str,
        expected_delivery_date: str,
        status: Literal["SHIPPED", "BACKORDERED", "CANCELLED"],
        line_items: List[Dict[str, Optional[Union[str, int]]]],
        total_quantity_shipped: int,
    ) -> dict:
        """Receive one wholesaler shipment confirmation version citing an exact order version.

        Args:
            purchase_order_id: Order this shipment fulfils; must already be stored and not CANCELLED.
            order_version: Exact order version cited.
            shipment_id: Wholesaler shipment identifier.
            shipment_version: Starts at 1 for this shipment identifier; highest stored version is current.
            supersedes_shipment_version: Prior shipment version; null only for version 1.
            pharmacy_id: Must be PHM-014.
            distributor_account_id: Must be WHL-118.
            carrier: Named physical carrier taking custody at shipped_at.
            tracking_number: Carrier tracking value.
            shipped_at: UTC custody-transfer instant, at or after the order's submitted_at.
            expected_delivery_date: Local expected delivery date YYYY-MM-DD, on or after the shipped local date.
            status: SHIPPED, BACKORDERED or CANCELLED.
            line_items: Each item carries line_number, drug_ndc, quantity_shipped, quantity_backordered,
                quantity_unit, lot_number and expiration_date; lot and expiry are null only when
                quantity_shipped is 0.
            total_quantity_shipped: Must equal the sum of quantity_shipped over lines.

        Returns:
            The stored wire object with every received value unchanged. A refusal carries success=false
            with a code such as DUPLICATE_VERSION, ORDER_RETIRED, SHIPMENT_CANCELLED, MISMATCH,
            TIMESTAMP_INVALID, VERSION_CHAIN_INVALID or VALIDATION_ERROR.
        """
        try:
            order_id = _as_text(purchase_order_id, "purchase_order_id")
            order_ver = _as_int(order_version, "order_version", minimum=1)
            ship_id = _as_text(shipment_id, "shipment_id")
            ship_ver = _as_int(shipment_version, "shipment_version", minimum=1)
            supersedes = (
                None
                if supersedes_shipment_version is None
                else _as_int(supersedes_shipment_version, "supersedes_shipment_version", minimum=1)
            )
            pharmacy = _as_text(pharmacy_id, "pharmacy_id")
            distributor = _as_text(distributor_account_id, "distributor_account_id")
            carrier_text = _as_text(carrier, "carrier")
            tracking = _as_text(tracking_number, "tracking_number")
            shipped = _parse_ts(shipped_at, "shipped_at")
            expected = _as_date(expected_delivery_date, "expected_delivery_date")
            state = _as_text(status, "status")
            if state not in ("SHIPPED", "BACKORDERED", "CANCELLED"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"status must be SHIPPED, BACKORDERED or CANCELLED; got {state!r}.",
                    "status",
                )
            total = _as_int(total_quantity_shipped, "total_quantity_shipped", minimum=0)
            if not isinstance(line_items, list) or not line_items:
                raise _ToolError(
                    "VALIDATION_ERROR", "line_items must be a non-empty list of shipment line objects.", "line_items"
                )

            order = self.config.purchase_orders.get(_po_key(order_id, order_ver))
            if order is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Purchase order {order_id} version {order_ver} is not stored; shipments must cite a stored "
                    f"order version.",
                    "order_version",
                )
            current_order = self._current_order(order_id)
            if current_order is None or current_order.order_version != order_ver or order.status != "SUBMITTED":
                raise _ToolError(
                    "ORDER_RETIRED",
                    f"Purchase order {order_id} version {order_ver} is not the current SUBMITTED order version "
                    f"(current: {current_order.order_version if current_order else 'none'} "
                    f"{current_order.status if current_order else ''}); a superseded or CANCELLED order version "
                    f"cannot be shipped.",
                    "order_version",
                )
            if pharmacy != PHARMACY_ID or distributor != WHOLESALER_ACCOUNT_ID or order.pharmacy_id != pharmacy:
                raise _ToolError(
                    "MISMATCH",
                    f"Shipment identities must be pharmacy {PHARMACY_ID} and distributor {WHOLESALER_ACCOUNT_ID}; "
                    f"got {pharmacy!r} and {distributor!r}.",
                    "distributor_account_id",
                )
            for row in self.config.shipment_confirmations.values():
                if row.shipment_id == ship_id and row.status == "CANCELLED":
                    raise _ToolError(
                        "SHIPMENT_CANCELLED",
                        f"Shipment {ship_id} version {row.shipment_version} is CANCELLED and terminal for that "
                        f"shipment identifier.",
                        "shipment_id",
                    )
            if ship_ver == 1:
                if supersedes is not None:
                    raise _ToolError(
                        "VERSION_CHAIN_INVALID",
                        f"supersedes_shipment_version must be null for shipment version 1; got {supersedes}.",
                        "supersedes_shipment_version",
                    )
            elif supersedes is None or supersedes >= ship_ver:
                raise _ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"supersedes_shipment_version must name a version below {ship_ver}; got {supersedes!r}.",
                    "supersedes_shipment_version",
                )
            submitted = _parse_ts(order.submitted_at, "submitted_at")
            if shipped < submitted:
                raise _ToolError(
                    "TIMESTAMP_INVALID",
                    f"shipped_at {shipped_at} must be at or after the order submitted_at {order.submitted_at}.",
                    "shipped_at",
                )
            shipped_local = _local_date_of(shipped)
            if expected < shipped_local:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"expected_delivery_date {expected_delivery_date} must be on or after the shipped local date "
                    f"{shipped_local.isoformat()}.",
                    "expected_delivery_date",
                )
            order_lines = {line.line_number: line for line in order.line_items}
            parsed_lines: List[ShipmentLine] = []
            shipped_sum = 0
            for index, entry in enumerate(line_items, start=1):
                if not isinstance(entry, dict):
                    raise _ToolError("VALIDATION_ERROR", f"line_items[{index}] must be an object.", "line_items")
                for required in ("line_number", "drug_ndc", "quantity_shipped", "quantity_backordered", "quantity_unit"):
                    if required not in entry:
                        raise _ToolError(
                            "VALIDATION_ERROR",
                            f"line_items[{index}] requires {required}.",
                            "line_items",
                        )
                number = _as_int(entry.get("line_number"), f"line_items[{index}].line_number", minimum=1)
                ndc = _as_text(entry.get("drug_ndc"), f"line_items[{index}].drug_ndc")
                shipped_qty = _as_int(entry.get("quantity_shipped"), f"line_items[{index}].quantity_shipped", minimum=0)
                backordered = _as_int(
                    entry.get("quantity_backordered"), f"line_items[{index}].quantity_backordered", minimum=0
                )
                unit = _as_text(entry.get("quantity_unit"), f"line_items[{index}].quantity_unit")
                if unit not in QUANTITY_UNITS:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"line_items[{index}].quantity_unit must be one of {', '.join(QUANTITY_UNITS)}; got {unit!r}.",
                        "line_items",
                    )
                order_line = order_lines.get(number)
                if order_line is None or order_line.drug_ndc != ndc:
                    raise _ToolError(
                        "MISMATCH",
                        f"line_items[{index}] must match order line {number} of purchase order {order_id} version "
                        f"{order_ver} (drug_ndc {order_line.drug_ndc if order_line else 'no such line'}).",
                        "line_items",
                    )
                lot_number = entry.get("lot_number")
                expiration = entry.get("expiration_date")
                if shipped_qty > 0:
                    lot_text = _as_text(lot_number, f"line_items[{index}].lot_number")
                    expiry = _as_date(expiration, f"line_items[{index}].expiration_date")
                    if expiry <= shipped_local:
                        raise _ToolError(
                            "VALIDATION_ERROR",
                            f"line_items[{index}].expiration_date {expiration} must be after the shipped local date "
                            f"{shipped_local.isoformat()}.",
                            "line_items",
                        )
                    expiration_text = expiry.isoformat()
                else:
                    if lot_number is not None or expiration is not None:
                        raise _ToolError(
                            "VALIDATION_ERROR",
                            f"line_items[{index}] carries quantity_shipped 0, so lot_number and expiration_date must "
                            f"be null.",
                            "line_items",
                        )
                    lot_text = None
                    expiration_text = None
                shipped_sum += shipped_qty
                parsed_lines.append(
                    ShipmentLine(
                        line_number=number,
                        drug_ndc=ndc,
                        quantity_shipped=shipped_qty,
                        quantity_backordered=backordered,
                        quantity_unit=unit,
                        lot_number=lot_text,
                        expiration_date=expiration_text,
                    )
                )
            if shipped_sum != total:
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"total_quantity_shipped must equal the sum of quantity_shipped ({shipped_sum}); got {total}.",
                    "total_quantity_shipped",
                )
            key = _ship_key(ship_id, ship_ver)
            if key in self.config.shipment_confirmations:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    f"Shipment {ship_id} version {ship_ver} is already stored.",
                    "shipment_version",
                )
            record = ShipmentConfirmation(
                purchase_order_id=order_id,
                order_version=order_ver,
                shipment_id=ship_id,
                shipment_version=ship_ver,
                supersedes_shipment_version=supersedes,
                pharmacy_id=pharmacy,
                distributor_account_id=distributor,
                carrier=carrier_text,
                tracking_number=tracking,
                shipped_at=_fmt_ts(shipped),
                expected_delivery_date=expected.isoformat(),
                status=state,
                line_items=parsed_lines,
                total_quantity_shipped=total,
                received_at=None,
                receipt_lot_ids=[],
            )
            self.config.shipment_confirmations[key] = record
            return _ser_shipment(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def record_inventory_receipt(self, shipment_id: str, shipment_version: int) -> dict:
        """Record physical arrival of a current SHIPPED shipment into local inventory lots.

        Args:
            shipment_id: Shipment to receive, from list_purchase_orders.
            shipment_version: Exact current shipment version to receive.

        Returns:
            shipment_id, shipment_version, received_at and the created lots with lot number, expiration
            date, quantity on hand and unit cost. A refusal carries success=false with a code such as
            NOT_CURRENT, SHIPMENT_NOT_RECEIVABLE, GOODS_IN_TRANSIT, ORDER_RETIRED, RECEIPT_ALREADY_RECORDED,
            SHIPMENT_ALREADY_RECEIVED or NOTHING_TO_RECEIVE.
        """
        try:
            ship_id = _as_text(shipment_id, "shipment_id")
            ship_ver = _as_int(shipment_version, "shipment_version", minimum=1)
            record = self.config.shipment_confirmations.get(_ship_key(ship_id, ship_ver))
            if record is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Shipment {ship_id} version {ship_ver} is not stored; check list_purchase_orders.",
                    "shipment_version",
                )
            current = self._current_shipment(ship_id)
            if current is None or current.shipment_version != ship_ver:
                raise _ToolError(
                    "NOT_CURRENT",
                    f"Shipment {ship_id} version {ship_ver} is superseded; current version is "
                    f"{current.shipment_version if current else 'none'}.",
                    "shipment_version",
                )
            if record.status != "SHIPPED":
                raise _ToolError(
                    "SHIPMENT_NOT_RECEIVABLE",
                    f"Shipment {ship_id} version {ship_ver} has status {record.status}; only a SHIPPED version "
                    f"creates stock.",
                    "status",
                )
            shipped = _parse_ts(record.shipped_at, "shipped_at")
            if shipped > self._now():
                raise _ToolError(
                    "GOODS_IN_TRANSIT",
                    f"Shipment {ship_id} version {ship_ver} shipped at {record.shipped_at}, later than the current "
                    f"instant {self._now_str()}; receipt waits for physical arrival.",
                    "shipped_at",
                )
            if record.received_at is not None:
                raise _ToolError(
                    "RECEIPT_ALREADY_RECORDED",
                    f"Shipment {ship_id} version {ship_ver} was already received at {record.received_at}.",
                    "shipment_version",
                )
            for other in self.config.shipment_confirmations.values():
                if (
                    other.shipment_id == ship_id
                    and other.shipment_version != ship_ver
                    and other.received_at is not None
                ):
                    raise _ToolError(
                        "SHIPMENT_ALREADY_RECEIVED",
                        f"Shipment {ship_id} version {other.shipment_version} was already received at "
                        f"{other.received_at}; a later correction version cannot create stock for the same "
                        f"physical shipment.",
                        "shipment_version",
                    )
            current_order = self._current_order(record.purchase_order_id)
            cited_order = self.config.purchase_orders.get(_po_key(record.purchase_order_id, record.order_version))
            if (
                cited_order is None
                or current_order is None
                or current_order.order_version != record.order_version
                or cited_order.status != "SUBMITTED"
            ):
                raise _ToolError(
                    "ORDER_RETIRED",
                    f"Shipment {ship_id} version {ship_ver} cites purchase order {record.purchase_order_id} "
                    f"version {record.order_version}, which is not the current SUBMITTED order version "
                    f"(current: {current_order.order_version if current_order else 'none'} "
                    f"{current_order.status if current_order else ''}); no stock is created.",
                    "shipment_version",
                )
            positive = [line for line in record.line_items if line.quantity_shipped > 0]
            if not positive:
                raise _ToolError(
                    "NOTHING_TO_RECEIVE",
                    f"Shipment {ship_id} version {ship_ver} has no positive-quantity line to receive.",
                    "line_items",
                )
            order = self.config.purchase_orders.get(_po_key(record.purchase_order_id, record.order_version))
            order_lines = {line.line_number: line for line in order.line_items} if order else {}
            now_text = self._now_str()
            taken = list(self.config.inventory_lots)
            planned: List[InventoryLot] = []
            sequence = getattr(self.config, "lot_seq")
            for line in positive:
                order_line = order_lines.get(line.line_number)
                drug = self._drug(line.drug_ndc)
                lot_id, sequence = self._peek_id(
                    "lot_seq", list(taken) + [row.lot_id for row in planned], lambda n: f"LOT-{n:04d}"
                )
                lot = InventoryLot(
                    lot_id=lot_id,
                    drug_ndc=line.drug_ndc,
                    drug_name=order_line.drug_name if order_line else (drug.drug_name if drug else line.drug_ndc),
                    lot_number=line.lot_number or "",
                    expiration_date=line.expiration_date or "",
                    quantity_received=line.quantity_shipped,
                    quantity_on_hand=line.quantity_shipped,
                    quantity_unit=line.quantity_unit,
                    unit_cost_cents=order_line.unit_cost_cents if order_line else (drug.unit_cost_cents if drug else 0),
                    received_at=now_text,
                    source_type="SHIPMENT_RECEIPT",
                    shipment_id=record.shipment_id,
                    shipment_version=record.shipment_version,
                    purchase_order_id=record.purchase_order_id,
                    order_version=record.order_version,
                )
                planned.append(lot)
            for lot in planned:
                self.config.inventory_lots[lot.lot_id] = lot
            self.config.lot_seq = sequence
            record.received_at = now_text
            record.receipt_lot_ids = [lot.lot_id for lot in planned]
            return {
                "shipment_id": record.shipment_id,
                "shipment_version": record.shipment_version,
                "received_at": now_text,
                "lots": [_ser_lot(lot) for lot in planned],
            }
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_purchase_orders(
        self,
        purchase_order_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read stored purchase order versions with the shipment versions citing each order version.

        Args:
            purchase_order_id: Return only this order identifier; omit for all.
            status: Return only SUBMITTED or CANCELLED order versions; omit for all.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset. Each item carries the order wire values plus is_current and a
            shipments array; each shipment adds received_at, receipt_lot_ids, is_current_shipment, received
            and same_shipment_received_version so the operator can choose a shipment to receive.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            if status is not None and status not in ("SUBMITTED", "CANCELLED"):
                raise _ToolError(
                    "VALIDATION_ERROR", f"status must be SUBMITTED or CANCELLED; got {status!r}.", "status"
                )
            rows = list(self.config.purchase_orders.values())
            if purchase_order_id is not None:
                rows = [row for row in rows if row.purchase_order_id == purchase_order_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            rows.sort(key=lambda row: (row.purchase_order_id, -row.order_version))
            items = []
            for row in rows:
                item = _ser_purchase_order(row)
                current = self._current_order(row.purchase_order_id)
                item["is_current"] = bool(current and current.order_version == row.order_version)
                shipments = []
                citing = [
                    shipment
                    for shipment in self.config.shipment_confirmations.values()
                    if shipment.purchase_order_id == row.purchase_order_id
                    and shipment.order_version == row.order_version
                ]
                citing.sort(key=lambda shipment: (shipment.shipment_id, shipment.shipment_version))
                for shipment in citing:
                    entry = _ser_shipment(shipment)
                    latest = self._current_shipment(shipment.shipment_id)
                    entry["received_at"] = shipment.received_at
                    entry["receipt_lot_ids"] = list(shipment.receipt_lot_ids)
                    entry["is_current_shipment"] = bool(
                        latest and latest.shipment_version == shipment.shipment_version
                    )
                    entry["received"] = shipment.received_at is not None
                    received_version: Optional[int] = None
                    for other in self.config.shipment_confirmations.values():
                        if other.shipment_id != shipment.shipment_id or other.received_at is None:
                            continue
                        if received_version is None or other.shipment_version < received_version:
                            received_version = other.shipment_version
                    entry["same_shipment_received_version"] = received_version
                    shipments.append(entry)
                item["shipments"] = shipments
                items.append(item)
            return _page(items, page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_inventory_lots(
        self,
        drug_ndc: Optional[str] = None,
        lot_id: Optional[str] = None,
        include_depleted: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read local lot stock ordered by expiration date.

        Args:
            drug_ndc: Return only lots of this NDC; omit for all.
            lot_id: Return only this lot identifier; omit for all.
            include_depleted: When true also return lots with zero quantity_on_hand; default false.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset. Each item carries lot_id, lot_number, expiration_date,
            quantity_received, quantity_on_hand, unit_cost and the source shipment or opening receipt so
            the operator can choose a lot for a fill or judge replenishment need.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            show_depleted = _as_bool(include_depleted, "include_depleted")
            rows = list(self.config.inventory_lots.values())
            if drug_ndc is not None:
                rows = [row for row in rows if row.drug_ndc == drug_ndc]
            if lot_id is not None:
                rows = [row for row in rows if row.lot_id == lot_id]
            if not show_depleted:
                rows = [row for row in rows if row.quantity_on_hand > 0]
            rows.sort(key=lambda row: (_as_date(row.expiration_date, "expiration_date"), row.lot_id))
            return _page([_ser_lot(row) for row in rows], page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    # -- delivery -----------------------------------------------------------

    @tool
    def export_delivery_request(
        self,
        delivery_id: Optional[str] = None,
        status: Literal["REQUESTED", "CANCELLED"] = "REQUESTED",
        prescription_id: Optional[str] = None,
        prescription_version: Optional[int] = None,
        package_count: Optional[int] = None,
        temperature_control: Optional[Literal["AMBIENT", "REFRIGERATED", "FROZEN"]] = None,
        delivery_address_id: Optional[str] = None,
        delivery_instructions: Optional[str] = None,
        requested_window_start: Optional[str] = None,
        requested_window_end: Optional[str] = None,
        contact_phone: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Send a versioned delivery request to Blue River Courier (CRL-032).

        Args:
            delivery_id: Existing request identifier for a superseding or cancelled version; omit to create one.
            status: REQUESTED to create or correct a request, CANCELLED to retire it; default REQUESTED.
            prescription_id: Prescription whose dispensed package is delivered; required unless CANCELLED.
            prescription_version: Exact current prescription version; required unless CANCELLED.
            package_count: Number of physical packages, at least 1; required unless CANCELLED.
            temperature_control: AMBIENT, REFRIGERATED or FROZEN; required unless CANCELLED.
            delivery_address_id: Address file key, e.g. ADDR-008431-01; required unless CANCELLED.
            delivery_instructions: Courier instruction text; null or omitted means none.
            requested_window_start: UTC start instant of the requested window, not before the current instant.
            requested_window_end: UTC end instant of the requested window, after the start.
            contact_phone: Patient contact number for the courier; required unless CANCELLED.
            notes: Optional note; null or omitted means none.

        Returns:
            The flat delivery request wire object with address text taken from the address file. A refusal
            carries success=false with a code such as PRESCRIPTION_NOT_DISPENSABLE, NOTHING_DISPENSED,
            ADDRESS_MISMATCH, WINDOW_INVALID, REQUEST_CANCELLED or CONFIRMATION_EXISTS; a request version that
            already carries a courier confirmation is terminal, so further dispatch needs a new delivery_id.
        """
        try:
            state = _as_text(status, "status")
            if state not in ("REQUESTED", "CANCELLED"):
                raise _ToolError(
                    "VALIDATION_ERROR", f"status must be REQUESTED or CANCELLED; got {state!r}.", "status"
                )
            note = _as_optional_text(notes, "notes")
            instructions = _as_optional_text(delivery_instructions, "delivery_instructions")
            regime: Optional[str] = None
            if temperature_control is not None:
                regime = _as_text(temperature_control, "temperature_control")
                if regime not in ("AMBIENT", "REFRIGERATED", "FROZEN"):
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        f"temperature_control must be AMBIENT, REFRIGERATED or FROZEN; got {regime!r}.",
                        "temperature_control",
                    )
            taken = {row.delivery_id for row in self.config.delivery_requests.values()}

            if state == "REQUESTED":
                if prescription_id is None or prescription_version is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "prescription_id and prescription_version are required for a REQUESTED delivery.",
                        "prescription_version",
                    )
                record_rx = self._require_rx_dispensable(prescription_id, prescription_version)
                if package_count is None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "package_count is required for a REQUESTED delivery.", "package_count"
                    )
                packages = _as_int(package_count, "package_count", minimum=1)
                if regime is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "temperature_control is required for a REQUESTED delivery.",
                        "temperature_control",
                    )
                if delivery_address_id is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "delivery_address_id is required for a REQUESTED delivery.",
                        "delivery_address_id",
                    )
                address_key = _as_text(delivery_address_id, "delivery_address_id")
                address = self._address(address_key)
                if address is None:
                    known = ", ".join(row.delivery_address_id for row in self.config.reference.addresses)
                    raise _ToolError(
                        "UNKNOWN_RECORD",
                        f"delivery_address_id {address_key!r} is not in the address file ({known}).",
                        "delivery_address_id",
                    )
                if address.patient_id != record_rx.patient_id:
                    raise _ToolError(
                        "ADDRESS_MISMATCH",
                        f"Address {address_key} belongs to patient {address.patient_id}; prescription "
                        f"{record_rx.prescription_id} is for {record_rx.patient_id}.",
                        "delivery_address_id",
                    )
                if requested_window_start is None or requested_window_end is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "requested_window_start and requested_window_end are required for a REQUESTED delivery.",
                        "requested_window_start",
                    )
                window_start = _parse_ts(requested_window_start, "requested_window_start")
                window_end = _parse_ts(requested_window_end, "requested_window_end")
                if window_end <= window_start:
                    raise _ToolError(
                        "WINDOW_INVALID",
                        f"requested_window_end {requested_window_end} must be after requested_window_start "
                        f"{requested_window_start}.",
                        "requested_window_end",
                    )
                if window_start < self._now():
                    raise _ToolError(
                        "WINDOW_INVALID",
                        f"requested_window_start {requested_window_start} must not precede the current instant "
                        f"{self._now_str()}.",
                        "requested_window_start",
                    )
                if contact_phone is None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "contact_phone is required for a REQUESTED delivery.", "contact_phone"
                    )
                phone = _as_text(contact_phone, "contact_phone")

                open_dispenses = [
                    row
                    for row in self.config.dispense_records.values()
                    if row.prescription_id == record_rx.prescription_id
                    and row.prescription_version == record_rx.prescription_version
                    and row.status == "DISPENSED"
                ]
                if not open_dispenses:
                    raise _ToolError(
                        "NOTHING_DISPENSED",
                        f"No non-voided dispense exists for prescription {record_rx.prescription_id} version "
                        f"{record_rx.prescription_version}; create_dispense_record must run first.",
                        "prescription_version",
                    )
                open_dispenses.sort(key=lambda row: (row.dispensed_at, row.dispense_id))
                linked_dispense = open_dispenses[-1].dispense_id

                if delivery_id is None:
                    new_id, sequence = self._peek_id(
                        "delivery_seq", list(taken), lambda n: f"DEL-{self._year()}-{n:05d}"
                    )
                    new_version = 1
                    supersedes = None
                else:
                    reference = _as_text(delivery_id, "delivery_id")
                    current = self._current_request_version(reference)
                    if current is None:
                        raise _ToolError(
                            "UNKNOWN_RECORD",
                            f"Delivery request {reference} is not stored; omit delivery_id to create a new request.",
                            "delivery_id",
                        )
                    if current.status == "CANCELLED":
                        raise _ToolError(
                            "REQUEST_CANCELLED",
                            f"Delivery request {reference} version {current.request_version} is CANCELLED and not "
                            f"dispatchable.",
                            "delivery_id",
                        )
                    existing_confirmation = self._current_confirmation(reference, current.request_version)
                    if existing_confirmation is not None:
                        raise _ToolError(
                            "CONFIRMATION_EXISTS",
                            f"Delivery request {reference} version {current.request_version} already carries courier "
                            f"confirmation version {existing_confirmation.confirmation_version} "
                            f"({existing_confirmation.status}), so that request version is terminal; a re-dispatch "
                            f"must use a new delivery_id.",
                            "delivery_id",
                        )
                    new_id = reference
                    new_version = current.request_version + 1
                    supersedes = current.request_version
                    sequence = None

                record = DeliveryRequest(
                    delivery_id=new_id,
                    request_version=new_version,
                    supersedes_version=supersedes,
                    pharmacy_id=PHARMACY_ID,
                    patient_id=record_rx.patient_id,
                    prescription_id=record_rx.prescription_id,
                    prescription_version=record_rx.prescription_version,
                    package_count=packages,
                    temperature_control=regime,
                    delivery_address_id=address.delivery_address_id,
                    delivery_address_line1=address.line1,
                    delivery_city=address.city,
                    delivery_state=address.state,
                    delivery_postal_code=address.postal_code,
                    delivery_instructions=instructions,
                    requested_window_start=_fmt_ts(window_start),
                    requested_window_end=_fmt_ts(window_end),
                    contact_phone=phone,
                    status="REQUESTED",
                    notes=note,
                    created_at=self._now_str(),
                    dispense_id=linked_dispense,
                )
                self.config.delivery_requests[_del_key(new_id, new_version)] = record
                if sequence is not None:
                    self.config.delivery_seq = sequence
                return _ser_delivery_request(record)

            if delivery_id is None:
                raise _ToolError(
                    "VALIDATION_ERROR", "delivery_id is required to cancel a delivery request.", "delivery_id"
                )
            reference = _as_text(delivery_id, "delivery_id")
            current = self._current_request_version(reference)
            if current is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Delivery request {reference} is not stored; check list_deliveries.",
                    "delivery_id",
                )
            if current.status == "CANCELLED":
                raise _ToolError(
                    "REQUEST_CANCELLED",
                    f"Delivery request {reference} version {current.request_version} is already CANCELLED.",
                    "delivery_id",
                )
            if self._current_confirmation(reference, current.request_version) is not None:
                raise _ToolError(
                    "CONFIRMATION_EXISTS",
                    f"Delivery request {reference} version {current.request_version} already carries a courier "
                    f"confirmation, so it cannot be cancelled.",
                    "delivery_id",
                )
            record = DeliveryRequest(
                delivery_id=reference,
                request_version=current.request_version + 1,
                supersedes_version=current.request_version,
                pharmacy_id=current.pharmacy_id,
                patient_id=current.patient_id,
                prescription_id=current.prescription_id,
                prescription_version=current.prescription_version,
                package_count=current.package_count,
                temperature_control=current.temperature_control,
                delivery_address_id=current.delivery_address_id,
                delivery_address_line1=current.delivery_address_line1,
                delivery_city=current.delivery_city,
                delivery_state=current.delivery_state,
                delivery_postal_code=current.delivery_postal_code,
                delivery_instructions=(
                    instructions if instructions is not None else current.delivery_instructions
                ),
                requested_window_start=current.requested_window_start,
                requested_window_end=current.requested_window_end,
                contact_phone=current.contact_phone,
                status="CANCELLED",
                notes=note if note is not None else current.notes,
                created_at=self._now_str(),
                dispense_id=current.dispense_id,
            )
            self.config.delivery_requests[_del_key(reference, record.request_version)] = record
            return _ser_delivery_request(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def import_delivery_confirmation(
        self,
        delivery_id: str,
        request_version: int,
        confirmation_version: int,
        supersedes_confirmation_version: Optional[int],
        pharmacy_id: str,
        patient_id: str,
        status: Literal["DELIVERED", "EXCEPTION", "CANCELLED"],
        delivered_at: Optional[str],
        recipient_name: Optional[str],
        signature_captured: bool,
        package_count: int,
        temperature_at_delivery_c: Optional[float],
        exception_code: Optional[Literal["NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"]],
        exception_note: Optional[str],
    ) -> dict:
        """Receive one courier delivery confirmation version against a stored request version.

        Args:
            delivery_id: Request being confirmed; must already be stored and still REQUESTED.
            request_version: Exact request version confirmed.
            confirmation_version: Starts at 1 for this request version; highest stored version is current.
            supersedes_confirmation_version: Prior confirmation version; null only for version 1.
            pharmacy_id: Must be PHM-014.
            patient_id: Must match the request version's patient.
            status: DELIVERED, EXCEPTION or CANCELLED.
            delivered_at: UTC physical delivery instant, at or after created_at and not after the current
                instant; null unless DELIVERED.
            recipient_name: Person who received the package; null when none was recorded.
            signature_captured: Whether a signature was captured.
            package_count: Packages handed over.
            temperature_at_delivery_c: Decimal degrees Celsius; null only when no reading was recorded.
            exception_code: NO_ANSWER, REFUSED, DAMAGED or WRONG_ADDRESS; null unless EXCEPTION.
            exception_note: Failure note; null when DELIVERED.

        Returns:
            The stored wire object with every received value unchanged. A refusal carries success=false
            with a code such as DUPLICATE_VERSION, REQUEST_CANCELLED, MISMATCH, TIMESTAMP_INVALID or
            VERSION_CHAIN_INVALID.
        """
        try:
            reference = _as_text(delivery_id, "delivery_id")
            request_ver = _as_int(request_version, "request_version", minimum=1)
            confirmation_ver = _as_int(confirmation_version, "confirmation_version", minimum=1)
            supersedes = (
                None
                if supersedes_confirmation_version is None
                else _as_int(supersedes_confirmation_version, "supersedes_confirmation_version", minimum=1)
            )
            pharmacy = _as_text(pharmacy_id, "pharmacy_id")
            patient = _as_text(patient_id, "patient_id")
            state = _as_text(status, "status")
            if state not in ("DELIVERED", "EXCEPTION", "CANCELLED"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"status must be DELIVERED, EXCEPTION or CANCELLED; got {state!r}.",
                    "status",
                )
            recipient = _as_optional_text(recipient_name, "recipient_name")
            signature = _as_bool(signature_captured, "signature_captured")
            packages = _as_int(package_count, "package_count", minimum=0)
            temperature = _as_optional_number(temperature_at_delivery_c, "temperature_at_delivery_c")
            code = None if exception_code is None else _as_text(exception_code, "exception_code")
            if code is not None and code not in ("NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"):
                raise _ToolError(
                    "VALIDATION_ERROR",
                    f"exception_code must be NO_ANSWER, REFUSED, DAMAGED, WRONG_ADDRESS or null; got {code!r}.",
                    "exception_code",
                )
            note = _as_optional_text(exception_note, "exception_note")

            request = self.config.delivery_requests.get(_del_key(reference, request_ver))
            if request is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Delivery request {reference} version {request_ver} is not stored; confirmations answer stored "
                    f"request versions only.",
                    "request_version",
                )
            if request.status != "REQUESTED":
                raise _ToolError(
                    "REQUEST_CANCELLED",
                    f"Delivery request {reference} version {request_ver} has status {request.status} and is not "
                    f"dispatchable.",
                    "request_version",
                )
            if pharmacy != PHARMACY_ID or request.pharmacy_id != pharmacy or request.patient_id != patient:
                raise _ToolError(
                    "MISMATCH",
                    f"Confirmation identities must be pharmacy {PHARMACY_ID} and patient {request.patient_id}; "
                    f"got {pharmacy!r} and {patient!r}.",
                    "patient_id",
                )
            if confirmation_ver == 1:
                if supersedes is not None:
                    raise _ToolError(
                        "VERSION_CHAIN_INVALID",
                        f"supersedes_confirmation_version must be null for confirmation version 1; got {supersedes}.",
                        "supersedes_confirmation_version",
                    )
            elif supersedes is None or supersedes >= confirmation_ver:
                raise _ToolError(
                    "VERSION_CHAIN_INVALID",
                    f"supersedes_confirmation_version must name a version below {confirmation_ver}; "
                    f"got {supersedes!r}.",
                    "supersedes_confirmation_version",
                )

            if state == "DELIVERED":
                if delivered_at is None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "DELIVERED requires delivered_at as an ISO 8601 UTC instant.", "delivered_at"
                    )
                delivered = _parse_ts(delivered_at, "delivered_at")
                created = _parse_ts(request.created_at, "created_at")
                if delivered < created or delivered > self._now():
                    raise _ToolError(
                        "TIMESTAMP_INVALID",
                        f"delivered_at {delivered_at} must be at or after the request created_at {request.created_at} "
                        f"and not later than the current instant {self._now_str()}.",
                        "delivered_at",
                    )
                if code is not None or note is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "DELIVERED requires a null exception_code and exception_note.",
                        "exception_code",
                    )
                delivered_text = _fmt_ts(delivered)
            elif state == "EXCEPTION":
                if code is None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "EXCEPTION requires exception_code NO_ANSWER, REFUSED, DAMAGED or WRONG_ADDRESS.",
                        "exception_code",
                    )
                if delivered_at is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR", "EXCEPTION requires a null delivered_at.", "delivered_at"
                    )
                delivered_text = None
            else:
                if delivered_at is not None or code is not None or note is not None:
                    raise _ToolError(
                        "VALIDATION_ERROR",
                        "CANCELLED requires null delivered_at, exception_code and exception_note.",
                        "status",
                    )
                delivered_text = None

            key = _conf_key(reference, request_ver, confirmation_ver)
            if key in self.config.delivery_confirmations:
                raise _ToolError(
                    "DUPLICATE_VERSION",
                    f"Confirmation version {confirmation_ver} already exists for delivery {reference} request "
                    f"version {request_ver}.",
                    "confirmation_version",
                )
            record = DeliveryConfirmation(
                delivery_id=reference,
                request_version=request_ver,
                confirmation_version=confirmation_ver,
                supersedes_confirmation_version=supersedes,
                pharmacy_id=pharmacy,
                patient_id=patient,
                status=state,
                delivered_at=delivered_text,
                recipient_name=recipient,
                signature_captured=signature,
                package_count=packages,
                temperature_at_delivery_c=temperature,
                exception_code=code,
                exception_note=note,
                received_at=self._now_str(),
            )
            self.config.delivery_confirmations[key] = record
            return _ser_confirmation(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def record_delivery_receipt(
        self,
        delivery_id: str,
        request_version: int,
        confirmation_version: int,
        temperature_at_receipt_c: Optional[float] = None,
    ) -> dict:
        """Record pharmacy custody after the courier's current DELIVERED confirmation.

        Args:
            delivery_id: Delivery request identifier, from list_deliveries.
            request_version: Exact request version delivered.
            confirmation_version: Exact current DELIVERED confirmation version.
            temperature_at_receipt_c: Decimal degrees Celsius measured on receipt; omit or null when no
                reading was taken.

        Returns:
            The created receipt with receipt_id, received_at, package_count, status RECORDED and the
            confirmation it cites; it creates no payment. A refusal carries success=false with a code such as
            NOT_CURRENT, RECEIPT_NOT_DELIVERED, DELIVERY_NOT_YET or DUPLICATE_RECEIPT, the latter when the
            delivery already has a RECORDED receipt that must be voided first.
        """
        try:
            reference = _as_text(delivery_id, "delivery_id")
            request_ver = _as_int(request_version, "request_version", minimum=1)
            confirmation_ver = _as_int(confirmation_version, "confirmation_version", minimum=1)
            temperature = _as_optional_number(temperature_at_receipt_c, "temperature_at_receipt_c")
            confirmation = self.config.delivery_confirmations.get(_conf_key(reference, request_ver, confirmation_ver))
            if confirmation is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Confirmation version {confirmation_ver} of delivery {reference} request version {request_ver} "
                    f"is not stored; check list_deliveries.",
                    "confirmation_version",
                )
            current = self._current_confirmation(reference, request_ver)
            if current is None or current.confirmation_version != confirmation_ver:
                raise _ToolError(
                    "NOT_CURRENT",
                    f"Confirmation version {confirmation_ver} is superseded; current version is "
                    f"{current.confirmation_version if current else 'none'}.",
                    "confirmation_version",
                )
            if confirmation.status != "DELIVERED":
                raise _ToolError(
                    "RECEIPT_NOT_DELIVERED",
                    f"Confirmation version {confirmation_ver} has status {confirmation.status}; only a DELIVERED "
                    f"confirmation creates custody.",
                    "confirmation_version",
                )
            if confirmation.delivered_at is None:
                raise _ToolError(
                    "RECEIPT_NOT_DELIVERED",
                    f"Confirmation version {confirmation_ver} carries no delivered_at.",
                    "confirmation_version",
                )
            if _parse_ts(confirmation.delivered_at, "delivered_at") > self._now():
                raise _ToolError(
                    "DELIVERY_NOT_YET",
                    f"Confirmation version {confirmation_ver} was delivered at {confirmation.delivered_at}, later "
                    f"than the current instant {self._now_str()}.",
                    "confirmation_version",
                )
            for row in self.config.delivery_receipts.values():
                if row.delivery_id == reference and row.status == "RECORDED":
                    raise _ToolError(
                        "DUPLICATE_RECEIPT",
                        f"Receipt {row.receipt_id} already records pharmacy custody for delivery {reference} "
                        f"(request version {row.request_version}, confirmation version {row.confirmation_version}); "
                        f"void it before recording another receipt.",
                        "confirmation_version",
                    )
            request = self.config.delivery_requests.get(_del_key(reference, request_ver))
            if request is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Delivery request {reference} version {request_ver} is not stored.",
                    "request_version",
                )
            taken = list(self.config.delivery_receipts)
            receipt_id, sequence = self._peek_id(
                "receipt_seq", taken, lambda n: f"RCP-{self._year()}-{n:06d}"
            )
            record = DeliveryReceipt(
                receipt_id=receipt_id,
                delivery_id=reference,
                request_version=request_ver,
                confirmation_version=confirmation_ver,
                patient_id=request.patient_id,
                prescription_id=request.prescription_id,
                prescription_version=request.prescription_version,
                package_count=confirmation.package_count,
                received_at=self._now_str(),
                temperature_at_receipt_c=temperature,
                status="RECORDED",
                voided_reason=None,
                voided_at=None,
            )
            self.config.delivery_receipts[receipt_id] = record
            self.config.receipt_seq = sequence
            return _ser_receipt(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def void_delivery_receipt(self, receipt_id: str, voided_reason: str) -> dict:
        """Void a mistaken local delivery receipt without retracting the courier's confirmation.

        Args:
            receipt_id: Receipt to void, from the record_delivery_receipt result.
            voided_reason: Reason recorded on the voided receipt.

        Returns:
            The updated receipt with status VOIDED, voided_reason and voided_at; the cited confirmation stays
            DELIVERED and a new receipt may be recorded afterwards. A refusal carries success=false with code
            INVALID_STATE or UNKNOWN_RECORD.
        """
        try:
            reference = _as_text(receipt_id, "receipt_id")
            reason = _as_text(voided_reason, "voided_reason")
            record = self.config.delivery_receipts.get(reference)
            if record is None:
                raise _ToolError(
                    "UNKNOWN_RECORD",
                    f"Receipt {reference} is not stored; use the receipt_id returned by record_delivery_receipt.",
                    "receipt_id",
                )
            if record.status != "RECORDED":
                raise _ToolError(
                    "INVALID_STATE",
                    f"Receipt {reference} already has status {record.status}.",
                    "receipt_id",
                )
            record.status = "VOIDED"
            record.voided_reason = reason
            record.voided_at = self._now_str()
            return _ser_receipt(record)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    @tool
    def list_deliveries(
        self,
        delivery_id: Optional[str] = None,
        prescription_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read stored delivery request versions with every confirmation and local receipt.

        Args:
            delivery_id: Return only this delivery identifier; omit for all.
            prescription_id: Return only requests citing this prescription; omit for all.
            patient_id: Return only requests for this patient; omit for all.
            limit: Maximum items returned; default 50.
            offset: Number of matching items skipped; default 0.

        Returns:
            items, total, limit and offset. Each item carries the request wire values plus created_at,
            dispense_id, is_current and a confirmations array; each confirmation adds
            is_current_confirmation, cold_chain_exception and its receipts.
        """
        try:
            page_limit = _as_int(limit, "limit", minimum=0)
            page_offset = _as_int(offset, "offset", minimum=0)
            rows = list(self.config.delivery_requests.values())
            if delivery_id is not None:
                rows = [row for row in rows if row.delivery_id == delivery_id]
            if prescription_id is not None:
                rows = [row for row in rows if row.prescription_id == prescription_id]
            if patient_id is not None:
                rows = [row for row in rows if row.patient_id == patient_id]
            rows.sort(key=lambda row: (row.delivery_id, -row.request_version))
            items = []
            for row in rows:
                item = _ser_delivery_request(row)
                current = self._current_request_version(row.delivery_id)
                item["created_at"] = row.created_at
                item["dispense_id"] = row.dispense_id
                item["is_current"] = bool(current and current.request_version == row.request_version)
                confirmations = []
                citing = [
                    confirmation
                    for confirmation in self.config.delivery_confirmations.values()
                    if confirmation.delivery_id == row.delivery_id
                    and confirmation.request_version == row.request_version
                ]
                citing.sort(key=lambda confirmation: confirmation.confirmation_version)
                current_confirmation = self._current_confirmation(row.delivery_id, row.request_version)
                for confirmation in citing:
                    entry = _ser_confirmation(confirmation)
                    entry["is_current_confirmation"] = bool(
                        current_confirmation is not None
                        and current_confirmation.confirmation_version == confirmation.confirmation_version
                    )
                    entry["cold_chain_exception"] = bool(
                        row.temperature_control in ("REFRIGERATED", "FROZEN")
                        and confirmation.status == "DELIVERED"
                        and confirmation.temperature_at_delivery_c is None
                    )
                    receipts = [
                        _ser_receipt(receipt)
                        for receipt in sorted(
                            self.config.delivery_receipts.values(), key=lambda receipt: receipt.receipt_id
                        )
                        if receipt.delivery_id == confirmation.delivery_id
                        and receipt.request_version == confirmation.request_version
                        and receipt.confirmation_version == confirmation.confirmation_version
                    ]
                    entry["receipts"] = receipts
                    confirmations.append(entry)
                item["confirmations"] = confirmations
                items.append(item)
            return _page(items, page_limit, page_offset)
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))

    # -- reference ----------------------------------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Read the static local reference rows used by every workflow.

        Returns:
            pharmacy, plan, wholesaler_account, courier_account, prescriber, the drug file with unit costs and
            dispensing fees, the delivery address file, the closed quantity unit vocabulary and the display-only
            reject code catalogue.
        """
        try:
            reference = self.config.reference
            return {
                "pharmacy": {
                    "pharmacy_id": reference.pharmacy.pharmacy_id,
                    "name": reference.pharmacy.name,
                    "city": reference.pharmacy.city,
                    "state": reference.pharmacy.state,
                    "time_zone": reference.pharmacy.time_zone,
                },
                "plan": {"plan_id": reference.plan.party_id, "name": reference.plan.name},
                "wholesaler_account": {
                    "distributor_account_id": reference.wholesaler_account.party_id,
                    "name": reference.wholesaler_account.name,
                },
                "courier_account": {
                    "courier_account_id": reference.courier_account.party_id,
                    "name": reference.courier_account.name,
                },
                "prescriber": {"prescriber_id": reference.prescriber.party_id, "name": reference.prescriber.name},
                "drugs": [
                    {
                        "drug_ndc": drug.drug_ndc,
                        "drug_name": drug.drug_name,
                        "quantity_unit": drug.quantity_unit,
                        "unit_cost": _usd(drug.unit_cost_cents),
                        "dispensing_fee": _usd(drug.dispensing_fee_cents),
                    }
                    for drug in reference.drugs
                ],
                "addresses": [
                    {
                        "delivery_address_id": address.delivery_address_id,
                        "patient_id": address.patient_id,
                        "line1": address.line1,
                        "city": address.city,
                        "state": address.state,
                        "postal_code": address.postal_code,
                    }
                    for address in reference.addresses
                ],
                "quantity_units": list(reference.quantity_units),
                "reject_codes": [
                    {"reject_code": row.reject_code, "description": row.description} for row in reference.reject_codes
                ],
            }
        except _ToolError as exc:
            return exc.response()
        except (TypeError, ValueError) as exc:
            return _refusal("VALIDATION_ERROR", str(exc))


TOOL_CLASS = LarkspurCommunityPharmacy
