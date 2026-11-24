"""Cascade Animal Hospital (SP-002) - FrontRangeVet specialty & emergency hospital workspace.

The hospital's intake desk owns: received primary-care referral wires, local triage, closed-loop
outcomes back to the primary clinic, outbound lab orders, prescriptions and insurance claims, and
the received laboratory results, dispensing confirmations and claim decisions that close each loop.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

DENVER = ZoneInfo("America/Denver")
HOSPITAL_ID = "SP-002"
HOSPITAL_NAME = "Cascade Animal Hospital"
DEFAULT_TIME = "2026-07-20T14:00:00+00:00"

REFERRAL_STATUSES = ("PENDING", "ACCEPTED", "DECLINED", "COMPLETED", "WITHDRAWN")
URGENCIES = ("ROUTINE", "URGENT", "EMERGENCY")
LAB_TEST_CODES = ("CBC", "CHEM17", "UA", "TSH")
DRUG_CODES = ("CARPROFEN", "AMOXI")
SERVICE_CODE_VALUES = ("EXAM", "LAB", "RX", "PROCEDURE")
TERMINAL_STATUSES = ("VOID", "WITHDRAWN", "CANCELLED")


# --------------------------------------------------------------------------------------------
# refusals and scalar helpers
# --------------------------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.envelope = {"error": {"code": code, "message": message}, "success": False}
        if field:
            self.envelope["error"]["field"] = field


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    envelope = {"error": {"code": code, "message": message}, "success": False}
    if field:
        envelope["error"]["field"] = field
    return envelope


def _unexpected(exc: Exception) -> dict:
    message = str(exc) or exc.__class__.__name__
    if len(message) > 300:
        message = message[:297] + "..."
    return _err("invalid_argument", f"Request was refused without changing state: {message}")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string when supplied", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if not _is_int(value):
        raise _Refusal("invalid_argument", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be at least {minimum}", field)
    if maximum is not None and value > maximum:
        raise _Refusal("invalid_argument", f"{field} must be at most {maximum}", field)
    return value


def _opt_int(value, field: str) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field)


def _opt_num(value, field: str) -> Optional[float]:
    if value is None:
        return None
    if not _is_num(value):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    return float(value)


def _req_num(value, field: str) -> float:
    if not _is_num(value):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    return float(value)


def _req_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("invalid_argument", f"{field} must be a string", field)
    if value not in allowed:
        raise _Refusal(
            "invalid_value",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}",
            field,
        )
    return value


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be an ISO 8601 UTC timestamp string", field)
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal("invalid_timestamp", f"{field} must be an ISO 8601 UTC timestamp; got {value!r}", field)
    if parsed.tzinfo is None:
        raise _Refusal("invalid_timestamp", f"{field} must carry a UTC offset (for example ...Z); got {value!r}", field)
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form; got {value!r}", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("invalid_date", f"{field} must be a real calendar date in YYYY-MM-DD form; got {value!r}", field)


def _fmt_ts(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _denver_date(moment: datetime) -> date:
    return moment.astimezone(DENVER).date()


def _denver_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=DENVER).astimezone(timezone.utc)


def _money(value, field: str) -> Decimal:
    if not _is_num(value):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    amount = Decimal(str(value))
    if amount.as_tuple().exponent < -2:
        raise _Refusal("invalid_amount", f"{field} must be a USD amount with at most two decimal places; got {value!r}", field)
    if amount < 0:
        raise _Refusal("invalid_amount", f"{field} must not be negative; got {value!r}", field)
    try:
        return amount.quantize(Decimal("0.01"))
    except Exception:
        raise _Refusal(
            "invalid_amount",
            f"{field} must be a USD amount representable to two decimal places; got {value!r}",
            field,
        )


def _wire(model: BaseModel, exclude) -> dict:
    return model.model_dump(exclude=set(exclude))


# --------------------------------------------------------------------------------------------
# entity models
# --------------------------------------------------------------------------------------------
class ReceivedReferral(BaseModel):
    record_key: str = Field(description="Local storage key referral_id#revision.")
    referral_id: str = Field(description="WillowCreekVet referral business ID, fixed across corrections.")
    revision: int = Field(description="Integer revision within referral_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior received revision replaced by this one; null for an original.")
    status: Literal["PENDING", "ACCEPTED", "DECLINED", "COMPLETED", "WITHDRAWN"] = Field(description="Referral status exactly as received.")
    patient_id: str = Field(description="Patient business ID from the referral wire.")
    patient_name: str = Field(description="Patient name from the referral wire.")
    species: str = Field(description="Species code from the referral wire.")
    breed: str = Field(description="Breed text from the referral wire.")
    sex: str = Field(description="Sex code from the referral wire.")
    age_years: int = Field(description="Patient age in whole years as sent.", ge=0)
    weight_kg: float = Field(description="Patient weight in decimal kilograms as sent.")
    owner_id: str = Field(description="Owner business ID from the referral wire.")
    owner_name: str = Field(description="Owner name from the referral wire.")
    referring_clinic_id: str = Field(description="Referring clinic ID, normally PC-014.")
    referring_clinic_name: str = Field(description="Referring clinic name.")
    referring_veterinarian: str = Field(description="Referring veterinarian peer value.")
    receiving_hospital_id: str = Field(description="Receiving hospital ID, normally SP-002.")
    urgency: Literal["ROUTINE", "URGENT", "EMERGENCY"] = Field(description="Referral urgency as received.")
    reason: str = Field(description="Clinical reason from the referral wire.")
    requested_service: str = Field(description="Requested service from the referral wire.")
    submitted_at: str = Field(description="ISO 8601 UTC submission timestamp from the referring clinic.")
    triage_decision: Optional[Literal["ACCEPTED", "DECLINED"]] = Field(default=None, description="Local hospital triage decision; not on any wire.")
    triage_note: Optional[str] = Field(default=None, description="Local triage note; not on any wire.")
    triaged_at: Optional[str] = Field(default=None, description="ISO 8601 UTC time the local triage decision was last written.")


class ReferralOutcome(BaseModel):
    record_key: str = Field(description="Local storage key outcome_id#revision.")
    outcome_id: str = Field(description="Hospital outcome business ID, fixed across corrections.")
    revision: int = Field(description="Outcome revision within outcome_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior outcome revision replaced by this one; null for an original.")
    status: Literal["COMPLETED"] = Field(default="COMPLETED", description="Outcome status; always COMPLETED.")
    referral_id: str = Field(description="Received referral business ID this outcome answers.")
    referral_revision: int = Field(description="Specific received referral revision evaluated.", ge=1)
    patient_id: str = Field(description="Patient ID derived from the named referral revision.")
    hospital_id: str = Field(description="Producing hospital ID, always SP-002.")
    primary_clinic_id: str = Field(description="Primary clinic ID derived from the named referral revision.")
    visit_date: str = Field(description="Denver calendar date YYYY-MM-DD of the hospital visit.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    diagnosis: str = Field(description="Diagnosis text for this outcome revision.")
    treatment_summary: str = Field(description="Treatment summary for this outcome revision.")
    discharge_instructions: str = Field(description="Discharge instructions for this outcome revision.")
    outcome_at: str = Field(description="ISO 8601 UTC outcome timestamp.")


class LabOrder(BaseModel):
    record_key: str = Field(description="Local storage key lab_order_id#revision.")
    lab_order_id: str = Field(description="Hospital lab-order business ID, fixed across revisions.")
    revision: int = Field(description="Integer order revision within lab_order_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior order revision replaced by this one; null for an original.")
    status: Literal["ORDERED", "CANCELLED"] = Field(description="Produced order status; CANCELLED is terminal.")
    patient_id: str = Field(description="Patient ID from the hospital chart.")
    patient_name: str = Field(description="Patient name derived from the hospital chart.")
    species: str = Field(description="Species derived from the hospital chart.")
    weight_kg: float = Field(description="Patient weight in decimal kilograms copied from the chart.")
    ordering_hospital_id: str = Field(description="Ordering hospital ID, always SP-002.")
    ordering_veterinarian: str = Field(description="Hospital veterinarian name from the reference catalog.")
    tests: List[Literal["CBC", "CHEM17", "UA", "TSH"]] = Field(default_factory=list, description="Ordered lab test codes.")
    sample_type: str = Field(description="Specimen description supplied for the order.")
    collected_at: str = Field(description="ISO 8601 UTC specimen collection timestamp.")
    priority: Literal["ROUTINE", "URGENT", "EMERGENCY"] = Field(description="Order priority.")
    clinical_notes: str = Field(description="Clinical notes on this order revision.")
    submitted_at: str = Field(description="ISO 8601 UTC transmission timestamp for this revision.")


class LabResultValue(BaseModel):
    test_code: Literal["CBC", "CHEM17", "UA", "TSH"] = Field(description="Lab test code the analyte belongs to.")
    analyte: str = Field(description="Analyte name as reported, for example WBC.")
    value: float = Field(description="Reported numeric value, stored as received.")
    unit: str = Field(description="Reported unit, stored as received.")
    reference_range: str = Field(description="Reported reference range text, stored as received.")
    flag: str = Field(description="Reported abnormal flag, stored as received.")


class ReceivedLabResult(BaseModel):
    record_key: str = Field(description="Local storage key lab_result_id#revision.")
    lab_result_id: str = Field(description="Laboratory result business ID, fixed across result corrections.")
    revision: int = Field(description="Integer result revision within lab_result_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior result revision replaced by this one; null for an original.")
    status: Literal["FINAL", "AMENDED", "VOID"] = Field(description="Result status; VOID is terminal for the chain.")
    lab_order_id: str = Field(description="Cascade lab-order ID named by the laboratory.")
    lab_order_revision: int = Field(description="Specific Cascade lab-order revision the result evaluates.", ge=1)
    patient_id: str = Field(description="Patient ID required to match the named lab-order revision.")
    collected_at: str = Field(description="ISO 8601 UTC collection timestamp required to match the named order revision.")
    received_at: str = Field(description="ISO 8601 UTC laboratory specimen receipt timestamp.")
    reported_at: str = Field(description="ISO 8601 UTC report timestamp.")
    results: List[LabResultValue] = Field(default_factory=list, description="Analyte rows exactly as reported; empty only for VOID.")
    interpretation: str = Field(description="Laboratory interpretation stored verbatim.")
    pathologist: str = Field(description="Reporting pathologist stored verbatim.")


class Prescription(BaseModel):
    record_key: str = Field(description="Local storage key prescription_id#revision.")
    prescription_id: str = Field(description="Prescription business ID, fixed for one patient for its lifetime.")
    revision: int = Field(description="Integer prescription revision within prescription_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior prescription revision replaced by this one; null for an original.")
    status: Literal["PRESCRIBED", "CANCELLED"] = Field(description="Hospital prescription status on the wire; CANCELLED is terminal.")
    patient_id: str = Field(description="Patient ID from the hospital chart.")
    patient_name: str = Field(description="Patient name derived from the hospital chart.")
    species: str = Field(description="Species derived from the hospital chart.")
    weight_kg: float = Field(description="Patient weight in decimal kilograms copied from the chart.")
    owner_id: str = Field(description="Owner ID derived from the hospital chart.")
    prescriber_id: str = Field(description="Prescriber organization ID, always SP-002.")
    prescriber_name: str = Field(description="Hospital veterinarian name from the reference catalog.")
    drug_code: Literal["CARPROFEN", "AMOXI"] = Field(description="Catalog drug code.")
    drug_name: str = Field(description="Drug name derived from the catalog.")
    dose: str = Field(description="Dose string, for example 2.2 mg/kg.")
    route: Optional[str] = Field(default=None, description="Administration route; null on an unsent draft.")
    frequency: Optional[str] = Field(default=None, description="Dosing frequency text; null on an unsent draft.")
    quantity: float = Field(description="Dispensed quantity in the stated unit, positive.")
    quantity_unit: str = Field(description="Quantity unit, mL for CARPROFEN.")
    refills: Optional[int] = Field(default=None, description="Integer refill count, zero or greater; null on an unsent draft.")
    instructions: Optional[str] = Field(default=None, description="Administration and monitoring instructions.")
    prescribed_at: Optional[str] = Field(default=None, description="ISO 8601 UTC prescribing event time; null until first send.")
    sent_at: Optional[str] = Field(default=None, description="Local ISO 8601 UTC time this revision was exported; null on an unsent draft.")


class ReceivedDispensingConfirmation(BaseModel):
    record_key: str = Field(description="Local storage key dispensing_id#revision.")
    dispensing_id: str = Field(description="Pharmacy confirmation business ID, fixed across revisions.")
    revision: int = Field(description="Integer confirmation revision within dispensing_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior confirmation revision replaced by this one; null for an original.")
    status: Literal["DISPENSED", "PARTIAL", "CANCELLED"] = Field(description="Dispensing status as reported.")
    prescription_id: str = Field(description="Hospital prescription ID the pharmacy acted on.")
    prescription_revision: int = Field(description="Specific sent prescription revision authorized by this confirmation.", ge=1)
    patient_id: str = Field(description="Patient ID required to match the named prescription revision.")
    drug_code: Literal["CARPROFEN", "AMOXI"] = Field(description="Dispensed drug code required to match the named prescription revision.")
    quantity_dispensed: float = Field(description="Decimal quantity dispensed.")
    quantity_unit: str = Field(description="Unit of quantity_dispensed.")
    lot_number: str = Field(description="Pharmacy lot number stored verbatim.")
    expiration_date: str = Field(description="Lot expiration date YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    dispensed_at: str = Field(description="ISO 8601 UTC dispensing timestamp.")
    pharmacist: str = Field(description="Dispensing pharmacist name stored as a wire value.")


class ClaimServiceLine(BaseModel):
    service_code: Literal["EXAM", "LAB", "RX", "PROCEDURE"] = Field(description="Billing service code from the catalog.")
    description: str = Field(description="Human readable line description.")
    amount: float = Field(description="Line amount in USD with at most two decimal places.")


class Claim(BaseModel):
    record_key: str = Field(description="Local storage key claim_id#revision.")
    claim_id: str = Field(description="Claim business ID, fixed for one patient and policy for its lifetime.")
    revision: int = Field(description="Integer claim revision within claim_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior claim revision replaced by this one; null for an original.")
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"] = Field(description="Hospital claim status; WITHDRAWN is terminal.")
    policy_id: str = Field(description="Policy ID derived from the hospital chart.")
    patient_id: str = Field(description="Patient ID from the hospital chart.")
    patient_name: str = Field(description="Patient name derived from the hospital chart.")
    owner_id: str = Field(description="Owner ID derived from the hospital chart.")
    provider_id: str = Field(description="Provider hospital ID, always SP-002.")
    provider_name: str = Field(description="Provider name, always Cascade Animal Hospital.")
    service_date: Optional[str] = Field(default=None, description="Treatment date YYYY-MM-DD in America/Denver; null on an unsent draft.", pattern=r"^\d{4}-\d{2}-\d{2}$")
    service_lines: List[ClaimServiceLine] = Field(default_factory=list, description="Billing lines with catalog service codes.")
    total_amount: float = Field(default=0.0, description="Exact two-decimal USD sum of the service-line amounts.")
    currency: Literal["USD"] = Field(default="USD", description="Currency, always USD.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC submission time for this sent revision; null on an unsent draft.")


class ReceivedClaimDecision(BaseModel):
    record_key: str = Field(description="Local storage key decision_id#revision.")
    decision_id: str = Field(description="Insurer decision business ID, fixed across corrections.")
    revision: int = Field(description="Integer decision revision within decision_id.", ge=1)
    supersedes_revision: Optional[int] = Field(default=None, description="Prior decision revision replaced by this one; null for an original.")
    status: Literal["APPROVED", "PARTIAL", "DENIED"] = Field(description="Decision status as reported.")
    claim_id: str = Field(description="Cascade claim ID evaluated by the decision.")
    claim_revision: int = Field(description="Specific sent claim revision evaluated by the decision.", ge=1)
    policy_id: str = Field(description="Policy ID required to match the named claim revision.")
    approved_amount: float = Field(description="Approved amount in USD.")
    deductible_applied: float = Field(description="Deductible applied in USD.")
    currency: Literal["USD"] = Field(default="USD", description="Currency, always USD.")
    reason: str = Field(description="Insurer reason text stored verbatim.")
    decided_at: str = Field(description="ISO 8601 UTC decision timestamp.")


class PatientChart(BaseModel):
    patient_id: str = Field(description="Hospital patient ID.")
    name: str = Field(description="Patient name.")
    species: str = Field(description="Species code.")
    breed: str = Field(description="Breed.")
    sex: str = Field(description="Sex code.")
    age_years: int = Field(description="Age in whole years.", ge=0)
    weight_kg: float = Field(description="Recorded decimal kilogram weight.")
    owner_id: str = Field(description="Owner ID.")
    owner_name: str = Field(description="Owner name.")
    policy_id: str = Field(description="Insurance policy ID.")


class Organisation(BaseModel):
    organization_id: str = Field(description="Shared organization ID.")
    name: str = Field(description="Organization display name.")
    city: str = Field(description="Colorado city.")
    role: str = Field(description="Role in the referral network.")


class Veterinarian(BaseModel):
    name: str = Field(description="Hospital veterinarian name.")
    hospital_id: str = Field(description="Hospital the veterinarian practises at.")
    role: str = Field(description="Clinical role.")


class LabTest(BaseModel):
    test_code: Literal["CBC", "CHEM17", "UA", "TSH"] = Field(description="Laboratory test code.")
    name: str = Field(description="Test display name.")


class Drug(BaseModel):
    drug_code: Literal["CARPROFEN", "AMOXI"] = Field(description="Catalog drug code.")
    drug_name: str = Field(description="Catalog drug display name.")
    species: str = Field(description="Target species.")
    route: str = Field(description="Usual administration route.")
    concentration_mg_per_ml: Optional[float] = Field(default=None, description="Concentration in mg/mL when the product is liquid.")
    unit: Optional[str] = Field(default=None, description="Dispensing unit when the concentration rule applies.")


class ServiceCode(BaseModel):
    service_code: Literal["EXAM", "LAB", "RX", "PROCEDURE"] = Field(description="Billing service code.")
    description: str = Field(description="Service description.")


# --------------------------------------------------------------------------------------------
# opening fixtures (facts at 2026-07-20T14:00:00Z)
# --------------------------------------------------------------------------------------------
def _seed_received_referrals() -> Dict[str, ReceivedReferral]:
    row = ReceivedReferral(
        record_key="REF-2026-0007#1",
        referral_id="REF-2026-0007",
        revision=1,
        supersedes_revision=None,
        status="PENDING",
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        species="DOG",
        breed="Labrador retriever mix",
        sex="M",
        age_years=6,
        weight_kg=28.4,
        owner_id="OWN-2026-0456",
        owner_name="Morgan Ellis",
        referring_clinic_id="PC-014",
        referring_clinic_name="Willow Creek Veterinary Clinic",
        referring_veterinarian="Dr. Priya Raman",
        receiving_hospital_id="SP-002",
        urgency="URGENT",
        reason="Acute vomiting and lethargy for 36 hours",
        requested_service="Internal medicine consultation and abdominal ultrasound",
        submitted_at="2026-07-20T13:45:00Z",
    )
    return {row.record_key: row}


def _seed_lab_orders() -> Dict[str, LabOrder]:
    row = LabOrder(
        record_key="LO-2026-0042#1",
        lab_order_id="LO-2026-0042",
        revision=1,
        supersedes_revision=None,
        status="ORDERED",
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        species="DOG",
        weight_kg=28.4,
        ordering_hospital_id="SP-002",
        ordering_veterinarian="Dr. Elena Voss",
        tests=["CBC", "CHEM17"],
        sample_type="EDTA whole blood",
        collected_at="2026-07-20T13:30:00Z",
        priority="URGENT",
        clinical_notes="Acute vomiting and lethargy; rule out pancreatitis and electrolyte disturbance",
        submitted_at="2026-07-20T13:55:00Z",
    )
    return {row.record_key: row}


def _seed_prescriptions() -> Dict[str, Prescription]:
    row = Prescription(
        record_key="RX-2026-0114#1",
        prescription_id="RX-2026-0114",
        revision=1,
        supersedes_revision=None,
        status="PRESCRIBED",
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        species="DOG",
        weight_kg=28.4,
        owner_id="OWN-2026-0456",
        prescriber_id="SP-002",
        prescriber_name="Dr. Elena Voss",
        drug_code="CARPROFEN",
        drug_name="Carprofen 50 mg/mL injectable",
        dose="2.2 mg/kg",
        route=None,
        frequency=None,
        quantity=1.25,
        quantity_unit="mL",
        refills=None,
        instructions=None,
        prescribed_at=None,
        sent_at=None,
    )
    return {row.record_key: row}


def _seed_claims() -> Dict[str, Claim]:
    row = Claim(
        record_key="CLM-2026-0033#1",
        claim_id="CLM-2026-0033",
        revision=1,
        supersedes_revision=None,
        status="DRAFT",
        policy_id="POL-2026-7781",
        patient_id="PAT-2026-0456",
        patient_name="Biscuit",
        owner_id="OWN-2026-0456",
        provider_id="SP-002",
        provider_name="Cascade Animal Hospital",
        service_date=None,
        service_lines=[
            ClaimServiceLine(service_code="EXAM", description="Examination and consultation", amount=95.0),
            ClaimServiceLine(service_code="LAB", description="Laboratory diagnostics", amount=150.0),
        ],
        total_amount=245.0,
        currency="USD",
        submitted_at=None,
    )
    return {row.record_key: row}


def _seed_patients() -> Dict[str, PatientChart]:
    row = PatientChart(
        patient_id="PAT-2026-0456",
        name="Biscuit",
        species="DOG",
        breed="Labrador retriever mix",
        sex="M",
        age_years=6,
        weight_kg=28.4,
        owner_id="OWN-2026-0456",
        owner_name="Morgan Ellis",
        policy_id="POL-2026-7781",
    )
    return {row.patient_id: row}


def _seed_organisations() -> Dict[str, Organisation]:
    rows = [
        Organisation(organization_id="PC-014", name="Willow Creek Veterinary Clinic", city="Longmont", role="primary care clinic"),
        Organisation(organization_id="SP-002", name="Cascade Animal Hospital", city="Boulder", role="specialty and emergency animal hospital"),
        Organisation(organization_id="LAB-031", name="Summit Veterinary Reference Lab", city="Denver", role="reference laboratory"),
        Organisation(organization_id="PHM-118", name="Riverton Pet Pharmacy", city="Boulder", role="pet pharmacy"),
        Organisation(organization_id="INS-207", name="PawSecure Pet Insurance", city="Denver", role="pet insurer"),
    ]
    return {row.organization_id: row for row in rows}


def _seed_veterinarians() -> Dict[str, Veterinarian]:
    row = Veterinarian(name="Dr. Elena Voss", hospital_id="SP-002", role="emergency and internal medicine veterinarian")
    return {row.name: row}


def _seed_lab_tests() -> Dict[str, LabTest]:
    rows = [
        LabTest(test_code="CBC", name="Complete blood count"),
        LabTest(test_code="CHEM17", name="17-analyte chemistry panel"),
        LabTest(test_code="UA", name="Urinalysis"),
        LabTest(test_code="TSH", name="Canine thyroid-stimulating hormone"),
    ]
    return {row.test_code: row for row in rows}


def _seed_drugs() -> Dict[str, Drug]:
    rows = [
        Drug(
            drug_code="CARPROFEN",
            drug_name="Carprofen 50 mg/mL injectable",
            species="DOG",
            route="SC",
            concentration_mg_per_ml=50.0,
            unit="mL",
        ),
        Drug(
            drug_code="AMOXI",
            drug_name="Amoxicillin",
            species="DOG",
            route="PO",
            concentration_mg_per_ml=None,
            unit=None,
        ),
    ]
    return {row.drug_code: row for row in rows}


def _seed_service_codes() -> Dict[str, ServiceCode]:
    rows = [
        ServiceCode(service_code="EXAM", description="Examination and consultation"),
        ServiceCode(service_code="LAB", description="Laboratory diagnostics"),
        ServiceCode(service_code="RX", description="Prescription and pharmacy"),
        ServiceCode(service_code="PROCEDURE", description="Procedure"),
    ]
    return {row.service_code: row for row in rows}


# --------------------------------------------------------------------------------------------
# main state model
# --------------------------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(default=DEFAULT_TIME, description="Runtime-owned ISO 8601 current instant for this workspace.")
    received_referrals: Dict[str, ReceivedReferral] = Field(default_factory=_seed_received_referrals, description="Received referral wires keyed by referral_id#revision.")
    referral_outcomes: Dict[str, ReferralOutcome] = Field(default_factory=dict, description="Hospital referral outcome wires keyed by outcome_id#revision.")
    lab_orders: Dict[str, LabOrder] = Field(default_factory=_seed_lab_orders, description="Hospital lab order revisions keyed by lab_order_id#revision.")
    received_lab_results: Dict[str, ReceivedLabResult] = Field(default_factory=dict, description="Received laboratory result wires keyed by lab_result_id#revision.")
    prescriptions: Dict[str, Prescription] = Field(default_factory=_seed_prescriptions, description="Hospital prescription revisions keyed by prescription_id#revision.")
    dispensing_confirmations: Dict[str, ReceivedDispensingConfirmation] = Field(default_factory=dict, description="Received dispensing confirmations keyed by dispensing_id#revision.")
    claims: Dict[str, Claim] = Field(default_factory=_seed_claims, description="Hospital claim revisions keyed by claim_id#revision.")
    claim_decisions: Dict[str, ReceivedClaimDecision] = Field(default_factory=dict, description="Received claim decisions keyed by decision_id#revision.")
    patients: Dict[str, PatientChart] = Field(default_factory=_seed_patients, description="Hospital patient chart rows keyed by patient_id.")
    organizations: Dict[str, Organisation] = Field(default_factory=_seed_organisations, description="Shared organization reference rows keyed by organization_id.")
    veterinarians: Dict[str, Veterinarian] = Field(default_factory=_seed_veterinarians, description="Hospital veterinarian roster keyed by name.")
    lab_tests: Dict[str, LabTest] = Field(default_factory=_seed_lab_tests, description="Laboratory test catalog keyed by test_code.")
    drugs: Dict[str, Drug] = Field(default_factory=_seed_drugs, description="Drug catalog keyed by drug_code.")
    service_codes: Dict[str, ServiceCode] = Field(default_factory=_seed_service_codes, description="Billing service catalog keyed by service_code.")
    referral_outcome_seq: int = Field(default=0, description="Last allocated RFO-2026- numeric suffix.", ge=0)
    lab_order_seq: int = Field(default=42, description="Last allocated LO-2026- numeric suffix.", ge=0)
    prescription_seq: int = Field(default=114, description="Last allocated RX-2026- numeric suffix.", ge=0)
    claim_seq: int = Field(default=33, description="Last allocated CLM-2026- numeric suffix.", ge=0)


DATABASE_SCHEMA = [
    ReceivedReferral,
    ReferralOutcome,
    LabOrder,
    LabResultValue,
    ReceivedLabResult,
    Prescription,
    ReceivedDispensingConfirmation,
    ClaimServiceLine,
    Claim,
    ReceivedClaimDecision,
    PatientChart,
    Organisation,
    Veterinarian,
    LabTest,
    Drug,
    ServiceCode,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_referrals",
        "/referral_outcomes",
        "/lab_orders",
        "/received_lab_results",
        "/prescriptions",
        "/dispensing_confirmations",
        "/claims",
        "/claim_decisions",
        "/patients",
        "/organizations",
        "/veterinarians",
        "/lab_tests",
        "/drugs",
        "/service_codes",
    ],
    "advance": [
        "/received_referrals",
        "/received_lab_results",
        "/dispensing_confirmations",
        "/claim_decisions",
    ],
    "protected": [
        "/received_referrals/*/referral_id",
        "/received_referrals/*/revision",
        "/received_referrals/*/patient_id",
        "/received_referrals/*/submitted_at",
        "/received_lab_results/*/lab_result_id",
        "/received_lab_results/*/lab_order_id",
        "/received_lab_results/*/patient_id",
        "/dispensing_confirmations/*/dispensing_id",
        "/dispensing_confirmations/*/prescription_id",
        "/claim_decisions/*/decision_id",
        "/claim_decisions/*/claim_id",
        "/lab_orders/*/lab_order_id",
        "/prescriptions/*/prescription_id",
        "/claims/*/claim_id",
        "/referral_outcomes/*/outcome_id",
    ],
    "collections": {
        "/received_referrals": {"key": "record_key"},
        "/referral_outcomes": {"key": "record_key", "counter": "/referral_outcome_seq", "counter_prefix": "RFO-2026-", "counter_offset": 0},
        "/lab_orders": {"key": "record_key", "counter": "/lab_order_seq", "counter_prefix": "LO-2026-", "counter_offset": 0},
        "/received_lab_results": {"key": "record_key"},
        "/prescriptions": {"key": "record_key", "counter": "/prescription_seq", "counter_prefix": "RX-2026-", "counter_offset": 0},
        "/dispensing_confirmations": {"key": "record_key"},
        "/claims": {"key": "record_key", "counter": "/claim_seq", "counter_prefix": "CLM-2026-", "counter_offset": 0},
        "/claim_decisions": {"key": "record_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring. Pure: never mutates its inputs."""

    def rows(name: str):
        collection = after.get(name) or {}
        if not isinstance(collection, dict):
            raise ValueError(f"{name} must be a mapping of record_key to record")
        for key, row in collection.items():
            if not isinstance(row, dict):
                raise ValueError(f"{name}[{key}] must be a record object")
            yield key, row

    referrals = after.get("received_referrals") or {}
    orders = after.get("lab_orders") or {}
    prescriptions = after.get("prescriptions") or {}
    claims = after.get("claims") or {}
    patients = after.get("patients") or {}
    drugs = after.get("drugs") or {}
    lab_tests = after.get("lab_tests") or {}

    for key, row in rows("received_referrals"):
        if key != f"{row.get('referral_id')}#{row.get('revision')}":
            raise ValueError(f"received_referrals[{key}] must be keyed by referral_id#revision")
        supersedes = row.get("supersedes_revision")
        if supersedes is not None and f"{row.get('referral_id')}#{supersedes}" not in referrals:
            raise ValueError(
                f"received_referrals[{key}].supersedes_revision {supersedes} is not held; "
                f"a correction must supersede the highest held revision of {row.get('referral_id')}"
            )
        if row.get("status") == "WITHDRAWN" and supersedes is None:
            raise ValueError(
                f"received_referrals[{key}] has status WITHDRAWN with no supersedes_revision; a withdrawal must be a "
                f"later revision that supersedes the held current revision of {row.get('referral_id')}"
            )

    for key, row in rows("referral_outcomes"):
        if key != f"{row.get('outcome_id')}#{row.get('revision')}":
            raise ValueError(f"referral_outcomes[{key}] must be keyed by outcome_id#revision")
        ref = referrals.get(f"{row.get('referral_id')}#{row.get('referral_revision')}")
        if ref is None:
            raise ValueError(
                f"referral_outcomes[{key}] names referral {row.get('referral_id')} revision "
                f"{row.get('referral_revision')} which is not held; accepted outcomes must name a received referral revision"
            )
        if row.get("patient_id") != ref.get("patient_id"):
            raise ValueError(
                f"referral_outcomes[{key}].patient_id {row.get('patient_id')} must equal the referral patient "
                f"{ref.get('patient_id')}"
            )
        if row.get("primary_clinic_id") != ref.get("referring_clinic_id"):
            raise ValueError(
                f"referral_outcomes[{key}].primary_clinic_id {row.get('primary_clinic_id')} must equal the referral clinic "
                f"{ref.get('referring_clinic_id')}"
            )
        if row.get("hospital_id") != HOSPITAL_ID:
            raise ValueError(f"referral_outcomes[{key}].hospital_id must be {HOSPITAL_ID}")

    for key, row in rows("lab_orders"):
        if key != f"{row.get('lab_order_id')}#{row.get('revision')}":
            raise ValueError(f"lab_orders[{key}] must be keyed by lab_order_id#revision")
        if row.get("patient_id") not in patients:
            raise ValueError(f"lab_orders[{key}].patient_id {row.get('patient_id')} is not on the hospital chart")
        tests = row.get("tests") or []
        if not tests:
            raise ValueError(f"lab_orders[{key}].tests must list at least one catalog test code")
        for code in tests:
            if code not in lab_tests:
                raise ValueError(f"lab_orders[{key}].tests contains unknown test code {code!r}")

    for key, row in rows("received_lab_results"):
        if key != f"{row.get('lab_result_id')}#{row.get('revision')}":
            raise ValueError(f"received_lab_results[{key}] must be keyed by lab_result_id#revision")
        order = orders.get(f"{row.get('lab_order_id')}#{row.get('lab_order_revision')}")
        if order is None:
            raise ValueError(
                f"received_lab_results[{key}] names order {row.get('lab_order_id')} revision "
                f"{row.get('lab_order_revision')} which Cascade never sent"
            )
        if row.get("patient_id") != order.get("patient_id"):
            raise ValueError(
                f"received_lab_results[{key}].patient_id {row.get('patient_id')} must equal the order patient "
                f"{order.get('patient_id')}"
            )
        for item in row.get("results") or []:
            if item.get("test_code") not in (order.get("tests") or []):
                raise ValueError(
                    f"received_lab_results[{key}] reports test {item.get('test_code')!r} which was not ordered on "
                    f"{row.get('lab_order_id')} revision {row.get('lab_order_revision')}"
                )

    for key, row in rows("prescriptions"):
        if key != f"{row.get('prescription_id')}#{row.get('revision')}":
            raise ValueError(f"prescriptions[{key}] must be keyed by prescription_id#revision")
        if row.get("patient_id") not in patients:
            raise ValueError(f"prescriptions[{key}].patient_id {row.get('patient_id')} is not on the hospital chart")
        if row.get("drug_code") not in drugs:
            raise ValueError(f"prescriptions[{key}].drug_code {row.get('drug_code')!r} is not in the drug catalog")

    for key, row in rows("dispensing_confirmations"):
        if key != f"{row.get('dispensing_id')}#{row.get('revision')}":
            raise ValueError(f"dispensing_confirmations[{key}] must be keyed by dispensing_id#revision")
        prescription = prescriptions.get(f"{row.get('prescription_id')}#{row.get('prescription_revision')}")
        if prescription is None:
            raise ValueError(
                f"dispensing_confirmations[{key}] names prescription {row.get('prescription_id')} revision "
                f"{row.get('prescription_revision')} which Cascade never sent"
            )
        if row.get("patient_id") != prescription.get("patient_id"):
            raise ValueError(
                f"dispensing_confirmations[{key}].patient_id {row.get('patient_id')} must equal the prescription patient "
                f"{prescription.get('patient_id')}"
            )
        if row.get("drug_code") != prescription.get("drug_code"):
            raise ValueError(
                f"dispensing_confirmations[{key}].drug_code {row.get('drug_code')!r} must equal the prescribed drug "
                f"{prescription.get('drug_code')!r}"
            )

    for key, row in rows("claims"):
        if key != f"{row.get('claim_id')}#{row.get('revision')}":
            raise ValueError(f"claims[{key}] must be keyed by claim_id#revision")
        if row.get("patient_id") not in patients:
            raise ValueError(f"claims[{key}].patient_id {row.get('patient_id')} is not on the hospital chart")
        lines = row.get("service_lines") or []
        if not lines:
            raise ValueError(f"claims[{key}].service_lines must contain at least one billing line")
        total = Decimal("0.00")
        for index, line in enumerate(lines):
            try:
                amount = _money(line.get("amount"), f"claims[{key}].service_lines[{index}].amount")
            except _Refusal as refusal:
                raise ValueError(refusal.envelope["error"]["message"])
            total += amount
        total = total.quantize(Decimal("0.01"))
        if Decimal(str(row.get("total_amount"))) != total:
            raise ValueError(
                f"claims[{key}].total_amount {row.get('total_amount')} must equal the exact sum of its service-line "
                f"amounts {total}"
            )

    for key, row in rows("claim_decisions"):
        if key != f"{row.get('decision_id')}#{row.get('revision')}":
            raise ValueError(f"claim_decisions[{key}] must be keyed by decision_id#revision")
        claim = claims.get(f"{row.get('claim_id')}#{row.get('claim_revision')}")
        if claim is None:
            raise ValueError(
                f"claim_decisions[{key}] names claim {row.get('claim_id')} revision {row.get('claim_revision')} "
                f"which Cascade never submitted"
            )
        if row.get("policy_id") != claim.get("policy_id"):
            raise ValueError(
                f"claim_decisions[{key}].policy_id {row.get('policy_id')} must equal the claim policy "
                f"{claim.get('policy_id')}"
            )
        approved = Decimal(str(row.get("approved_amount")))
        deductible = Decimal(str(row.get("deductible_applied")))
        total = Decimal(str(claim.get("total_amount")))
        if approved < 0 or deductible < 0:
            raise ValueError(f"claim_decisions[{key}] amounts must not be negative")
        if approved + deductible > total:
            raise ValueError(
                f"claim_decisions[{key}] approved_amount {approved} plus deductible_applied {deductible} must not exceed "
                f"the claim total_amount {total}"
            )


# --------------------------------------------------------------------------------------------
# tool class
# --------------------------------------------------------------------------------------------
class CascadeAnimalHospital:
    """Boulder specialty and emergency animal hospital intake desk for the FrontRangeVet network."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- internal helpers
    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _now_str(self) -> str:
        return _fmt_ts(self._now())

    def _peek_id(self, prefix: str, counter_attr: str, taken) -> tuple:
        number = int(getattr(self.config, counter_attr))
        for value in taken:
            if isinstance(value, str) and value.startswith(prefix):
                suffix = value[len(prefix):]
                if suffix.isdigit():
                    number = max(number, int(suffix))
        number += 1
        while f"{prefix}{number:04d}" in taken:
            number += 1
        return f"{prefix}{number:04d}", number

    def _vet_names(self):
        return {row.name for row in self.config.veterinarians.values()}

    # ---- upstream currentness helpers (single source of truth for readback and writes)
    def _referral_current_key(self, referral_id: str) -> Optional[str]:
        rows = [r for r in self.config.received_referrals.values() if r.referral_id == referral_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        if top.status == "WITHDRAWN":
            return None
        return top.record_key

    def _outcome_current_key(self, outcome_id: str) -> Optional[str]:
        rows = [r for r in self.config.referral_outcomes.values() if r.outcome_id == outcome_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        referral = self.config.received_referrals.get(f"{top.referral_id}#{top.referral_revision}")
        if referral is None:
            return None
        if self._referral_current_key(top.referral_id) != referral.record_key:
            return None
        if referral.status != "PENDING" or referral.triage_decision != "ACCEPTED":
            return None
        return top.record_key

    def _lab_order_current_key(self, lab_order_id: str) -> Optional[str]:
        rows = [r for r in self.config.lab_orders.values() if r.lab_order_id == lab_order_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        if top.status == "CANCELLED":
            return None
        return top.record_key

    def _lab_result_current_key(self, lab_result_id: str) -> Optional[str]:
        rows = [r for r in self.config.received_lab_results.values() if r.lab_result_id == lab_result_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        if top.status == "VOID":
            return None
        if self._lab_order_current_key(top.lab_order_id) != f"{top.lab_order_id}#{top.lab_order_revision}":
            return None
        return top.record_key

    def _prescription_current_key(self, prescription_id: str) -> Optional[str]:
        rows = [r for r in self.config.prescriptions.values() if r.prescription_id == prescription_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        if top.status == "CANCELLED":
            return None
        return top.record_key

    def _dispensing_current_key(self, dispensing_id: str) -> Optional[str]:
        rows = [r for r in self.config.dispensing_confirmations.values() if r.dispensing_id == dispensing_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        if top.status == "CANCELLED":
            return None
        named = f"{top.prescription_id}#{top.prescription_revision}"
        if self._prescription_current_key(top.prescription_id) != named:
            return None
        return top.record_key

    def _claim_current_key(self, claim_id: str) -> Optional[str]:
        rows = [r for r in self.config.claims.values() if r.claim_id == claim_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        if top.status == "WITHDRAWN":
            return None
        return top.record_key

    def _decision_current_key(self, decision_id: str) -> Optional[str]:
        rows = [r for r in self.config.claim_decisions.values() if r.decision_id == decision_id]
        if not rows:
            return None
        top = max(rows, key=lambda r: r.revision)
        named = f"{top.claim_id}#{top.claim_revision}"
        if self._claim_current_key(top.claim_id) != named:
            return None
        return top.record_key

    # ---------------------------------------------------------------- referral intake
    @tool
    def import_referral(
        self,
        referral_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: Literal["PENDING", "ACCEPTED", "DECLINED", "COMPLETED", "WITHDRAWN"],
        patient_id: str,
        patient_name: str,
        species: str,
        breed: str,
        sex: str,
        age_years: int,
        weight_kg: float,
        owner_id: str,
        owner_name: str,
        referring_clinic_id: str,
        referring_clinic_name: str,
        referring_veterinarian: str,
        receiving_hospital_id: str,
        urgency: Literal["ROUTINE", "URGENT", "EMERGENCY"],
        reason: str,
        requested_service: str,
        submitted_at: str,
    ) -> dict:
        """Receive one WillowCreekVet referral wire into Cascade's received-referral ledger.

        Flat receiving contract: pass every wire key at the top level, exactly as sent. The first
        revision held for a referral_id must be revision 1 with supersedes_revision null; a later
        revision must increase the revision and name the highest revision already held as
        supersedes_revision, and that highest revision must not be WITHDRAWN (a withdrawal is
        terminal). A WITHDRAWN revision can therefore only be a later revision that supersedes a
        held current revision; a referral_id cannot open with status WITHDRAWN. submitted_at is an
        ISO 8601 UTC timestamp not later than current_time.

        Args:
            referral_id: WillowCreekVet business ID, for example REF-2026-0007.
            revision: Integer revision, positive; the first held revision is 1.
            supersedes_revision: Prior received revision replaced by this one; null for an original.
            status: PENDING, ACCEPTED, DECLINED, COMPLETED or WITHDRAWN. WITHDRAWN is terminal.
            patient_id: Patient business ID from the wire.
            patient_name: Patient name from the wire.
            species: Species code, for example DOG.
            breed: Breed text from the wire.
            sex: Sex code from the wire.
            age_years: Age in whole years from the wire.
            weight_kg: Weight in decimal kilograms from the wire.
            owner_id: Owner business ID from the wire.
            owner_name: Owner name from the wire.
            referring_clinic_id: Referring clinic ID, normally PC-014.
            referring_clinic_name: Referring clinic name.
            referring_veterinarian: Referring veterinarian name.
            receiving_hospital_id: Receiving hospital ID, normally SP-002.
            urgency: ROUTINE, URGENT or EMERGENCY.
            reason: Clinical reason from the wire.
            requested_service: Requested service from the wire.
            submitted_at: ISO 8601 UTC source submission timestamp, not later than current_time.

        Returns:
            The stored referral wire (all received values verbatim) on success; otherwise
            {"error": {"code", "message", "field"}, "success": false} and no write.
        """
        try:
            rid = _req_str(referral_id, "referral_id")
            rev = _req_int(revision, "revision", minimum=1)
            supersedes = _opt_int(supersedes_revision, "supersedes_revision")
            st = _req_enum(status, REFERRAL_STATUSES, "status")
            pid = _req_str(patient_id, "patient_id")
            pname = _req_str(patient_name, "patient_name")
            spc = _req_str(species, "species")
            brd = _req_str(breed, "breed")
            sx = _req_str(sex, "sex")
            age = _req_int(age_years, "age_years", minimum=0)
            weight = _req_num(weight_kg, "weight_kg")
            oid = _req_str(owner_id, "owner_id")
            oname = _req_str(owner_name, "owner_name")
            clinic_id = _req_str(referring_clinic_id, "referring_clinic_id")
            clinic_name = _req_str(referring_clinic_name, "referring_clinic_name")
            ref_vet = _req_str(referring_veterinarian, "referring_veterinarian")
            recv = _req_str(receiving_hospital_id, "receiving_hospital_id")
            urg = _req_enum(urgency, URGENCIES, "urgency")
            rsn = _req_str(reason, "reason")
            requested = _req_str(requested_service, "requested_service")
            submitted = _parse_ts(submitted_at, "submitted_at")
            now = self._now()

            if submitted > now:
                raise _Refusal(
                    "future_timestamp",
                    f"submitted_at {submitted_at} is later than current_time {self.config.current_time}",
                    "submitted_at",
                )

            existing = [r for r in self.config.received_referrals.values() if r.referral_id == rid]
            if existing:
                revisions = {r.revision for r in existing}
                if rev in revisions:
                    raise _Refusal(
                        "duplicate_import",
                        f"Referral {rid} revision {rev} is already held",
                        "revision",
                    )
                max_rev = max(revisions)
                top = next(r for r in existing if r.revision == max_rev)
                if top.status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_referral",
                        f"Referral {rid} revision {max_rev} is WITHDRAWN; a withdrawn referral is terminal and accepts no later revision",
                        "referral_id",
                    )
                if supersedes is None:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of referral {rid} must set supersedes_revision to {max_rev}, the highest revision held",
                        "supersedes_revision",
                    )
                if supersedes != max_rev:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of referral {rid} must supersede {max_rev}, the highest revision held; got {supersedes}",
                        "supersedes_revision",
                    )
                if rev <= max_rev:
                    raise _Refusal(
                        "non_increasing_revision",
                        f"Revision {rev} of referral {rid} must exceed the highest revision held ({max_rev})",
                        "revision",
                    )
                prior = _parse_ts(top.submitted_at, "submitted_at")
                if submitted < prior:
                    raise _Refusal(
                        "invalid_timestamps",
                        f"submitted_at {submitted_at} of revision {rev} precedes superseded revision {max_rev} "
                        f"submitted at {top.submitted_at}",
                        "submitted_at",
                    )
            else:
                if st == "WITHDRAWN":
                    raise _Refusal(
                        "withdrawn_without_predecessor",
                        f"Referral {rid} is not yet held; a WITHDRAWN revision must supersede the held current "
                        f"revision, so the first received revision cannot be WITHDRAWN",
                        "status",
                    )
                if supersedes is not None:
                    raise _Refusal(
                        "broken_chain",
                        f"Referral {rid} is not yet held, so revision {rev} must set supersedes_revision to null",
                        "supersedes_revision",
                    )
                if rev != 1:
                    raise _Refusal(
                        "broken_chain",
                        f"Referral {rid} is not yet held; the first received revision must be 1, got {rev}",
                        "revision",
                    )

            row = ReceivedReferral(
                record_key=f"{rid}#{rev}",
                referral_id=rid,
                revision=rev,
                supersedes_revision=supersedes,
                status=st,
                patient_id=pid,
                patient_name=pname,
                species=spc,
                breed=brd,
                sex=sx,
                age_years=age,
                weight_kg=weight,
                owner_id=oid,
                owner_name=oname,
                referring_clinic_id=clinic_id,
                referring_clinic_name=clinic_name,
                referring_veterinarian=ref_vet,
                receiving_hospital_id=recv,
                urgency=urg,
                reason=rsn,
                requested_service=requested,
                submitted_at=submitted_at,
            )
            collection = dict(self.config.received_referrals)
            collection[row.record_key] = row
            self.config.received_referrals = collection
            return _wire(row, ("record_key", "triage_decision", "triage_note", "triaged_at"))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    @tool
    def triage_referral(
        self,
        referral_id: str,
        referral_revision: int,
        decision: Literal["ACCEPTED", "DECLINED"],
        note: Optional[str] = None,
    ) -> dict:
        """Record Cascade's local accept-or-decline triage for a current received referral revision.

        The named revision must be the referral's current revision with status PENDING, and no
        current outcome may already answer it. Triage writes only the local overlay
        (triage_decision, triage_note, triaged_at) and never alters the received wire; repeating the
        call on the same revision replaces the local decision and note.

        Args:
            referral_id: Received referral business ID from list_records.
            referral_revision: Specific received referral revision to triage; must be current.
            decision: ACCEPTED or DECLINED. DECLINED produces no referral outcome.
            note: Optional local triage note stored verbatim and returned by readback.

        Returns:
            {"referral_id", "revision", "status", "triage_decision", "triage_note", "triaged_at"} on
            success; otherwise an error envelope with success false and no write.
        """
        try:
            rid = _req_str(referral_id, "referral_id")
            rev = _req_int(referral_revision, "referral_revision", minimum=1)
            dec = _req_enum(decision, ("ACCEPTED", "DECLINED"), "decision")
            note_value = _opt_str(note, "note")

            row = self.config.received_referrals.get(f"{rid}#{rev}")
            if row is None:
                raise _Refusal(
                    "unknown_referral",
                    f"Referral {rid} revision {rev} has not been received",
                    "referral_revision",
                )
            if self._referral_current_key(rid) != row.record_key:
                raise _Refusal(
                    "superseded_referral",
                    f"Referral {rid} revision {rev} is not the current revision; only the current revision can be triaged",
                    "referral_revision",
                )
            if row.status == "WITHDRAWN":
                raise _Refusal(
                    "withdrawn_referral",
                    f"Referral {rid} revision {rev} is WITHDRAWN; a withdrawal is terminal and cannot be triaged",
                    "referral_revision",
                )
            if row.status != "PENDING":
                raise _Refusal(
                    "invalid_status",
                    f"Referral {rid} revision {rev} has status {row.status}; only a PENDING referral can be triaged",
                    "referral_revision",
                )
            for outcome in self.config.referral_outcomes.values():
                if outcome.referral_id == rid and outcome.referral_revision == rev:
                    if self._outcome_current_key(outcome.outcome_id) == outcome.record_key:
                        raise _Refusal(
                            "outcome_exists",
                            f"Referral {rid} revision {rev} already has current outcome {outcome.outcome_id} "
                            f"revision {outcome.revision}; triage is frozen",
                            "referral_id",
                        )

            triaged_at = self._now_str()
            updated = row.model_copy(
                update={"triage_decision": dec, "triage_note": note_value, "triaged_at": triaged_at}
            )
            collection = dict(self.config.received_referrals)
            collection[updated.record_key] = updated
            self.config.received_referrals = collection
            return {
                "referral_id": rid,
                "revision": rev,
                "status": updated.status,
                "triage_decision": dec,
                "triage_note": note_value,
                "triaged_at": triaged_at,
            }
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    @tool
    def export_referral_outcome(
        self,
        referral_id: str,
        referral_revision: int,
        visit_date: str,
        diagnosis: str,
        treatment_summary: str,
        discharge_instructions: str,
        outcome_at: str,
        outcome_id: Optional[str] = None,
    ) -> dict:
        """Issue or correct the hospital's closed-loop outcome wire answering one received referral revision.

        The named referral revision must be the current revision of its referral_id, must not be
        WITHDRAWN, and must carry a local ACCEPTED triage. Omit outcome_id only to create the
        referral's first outcome; supply the existing outcome_id to create the next revision (which
        may answer a newer referral revision). patient_id, hospital_id and primary_clinic_id are
        derived from the referral. visit_date is a Denver calendar date not earlier than the
        referral submission's Denver date, and outcome_at is UTC, not before the referral
        submission or the Denver start of visit_date, and not after current_time.

        Args:
            referral_id: Received referral business ID from list_records.
            referral_revision: Specific received referral revision being answered; must be current and locally ACCEPTED.
            visit_date: Hospital visit date YYYY-MM-DD in America/Denver.
            diagnosis: Diagnosis for this outcome revision.
            treatment_summary: Treatment summary for this outcome revision.
            discharge_instructions: Discharge instructions for this outcome revision.
            outcome_at: ISO 8601 UTC outcome time, not after current_time.
            outcome_id: Existing outcome ID from list_records when correcting or reissuing; omit for the first outcome.

        Returns:
            The exact outcome wire with outcome_id, revision, supersedes_revision and the derived
            referral ids on success; otherwise an error envelope with success false and no write.
        """
        try:
            rid = _req_str(referral_id, "referral_id")
            rev = _req_int(referral_revision, "referral_revision", minimum=1)
            visited = _parse_date(visit_date, "visit_date")
            diag = _req_str(diagnosis, "diagnosis")
            treatment = _req_str(treatment_summary, "treatment_summary")
            discharge = _req_str(discharge_instructions, "discharge_instructions")
            outcome_moment = _parse_ts(outcome_at, "outcome_at")
            now = self._now()

            referral = self.config.received_referrals.get(f"{rid}#{rev}")
            if referral is None:
                raise _Refusal(
                    "unknown_referral",
                    f"Referral {rid} revision {rev} has not been received",
                    "referral_revision",
                )
            if self._referral_current_key(rid) != referral.record_key:
                raise _Refusal(
                    "superseded_referral",
                    f"Referral {rid} revision {rev} is not the current revision; an outcome may only answer the "
                    f"current received revision",
                    "referral_revision",
                )
            if referral.status == "WITHDRAWN":
                raise _Refusal(
                    "withdrawn_referral",
                    f"Referral {rid} revision {rev} is WITHDRAWN; a withdrawn referral accepts no outcome",
                    "referral_revision",
                )
            if referral.status != "PENDING":
                raise _Refusal(
                    "invalid_status",
                    f"Referral {rid} revision {rev} has status {referral.status}; only a PENDING referral with an "
                    f"ACCEPTED triage can be answered",
                    "referral_revision",
                )
            if referral.triage_decision != "ACCEPTED":
                raise _Refusal(
                    "triage_required",
                    f"Referral {rid} revision {rev} has no local ACCEPTED triage; call triage_referral first",
                    "referral_revision",
                )

            submitted = _parse_ts(referral.submitted_at, "submitted_at")
            if visited < _denver_date(submitted):
                raise _Refusal(
                    "invalid_visit_date",
                    f"visit_date {visit_date} precedes the referral submission date "
                    f"{_denver_date(submitted).isoformat()} in America/Denver",
                    "visit_date",
                )
            if outcome_moment < submitted:
                raise _Refusal(
                    "invalid_timestamps",
                    f"outcome_at {outcome_at} precedes the referral submission {referral.submitted_at}",
                    "outcome_at",
                )
            if outcome_moment < _denver_start(visited):
                raise _Refusal(
                    "invalid_timestamps",
                    f"outcome_at {outcome_at} precedes the start of visit_date {visit_date} in America/Denver",
                    "outcome_at",
                )
            if outcome_moment > now:
                raise _Refusal(
                    "future_timestamp",
                    f"outcome_at {outcome_at} is later than current_time {self.config.current_time}",
                    "outcome_at",
                )

            for_referral = [o for o in self.config.referral_outcomes.values() if o.referral_id == rid]
            if outcome_id is None:
                if for_referral:
                    top = max(for_referral, key=lambda o: o.revision)
                    raise _Refusal(
                        "outcome_exists",
                        f"Referral {rid} already has outcome {top.outcome_id}; supply that outcome_id to issue the "
                        f"next revision",
                        "outcome_id",
                    )
                candidate_id, counter = self._peek_id(
                    "RFO-2026-",
                    "referral_outcome_seq",
                    {o.outcome_id for o in self.config.referral_outcomes.values()},
                )
                new_revision = 1
                supersedes = None
            else:
                candidate_id = _req_str(outcome_id, "outcome_id")
                chain = [o for o in self.config.referral_outcomes.values() if o.outcome_id == candidate_id]
                for existing in chain:
                    if existing.referral_id != rid:
                        raise _Refusal(
                            "outcome_referral_mismatch",
                            f"Outcome {candidate_id} answers referral {existing.referral_id}, not {rid}",
                            "outcome_id",
                        )
                if chain:
                    top = max(chain, key=lambda o: o.revision)
                    new_revision = top.revision + 1
                    supersedes = top.revision
                    counter = None
                else:
                    if for_referral:
                        top = max(for_referral, key=lambda o: o.revision)
                        raise _Refusal(
                            "outcome_exists",
                            f"Referral {rid} already has outcome {top.outcome_id}; a different outcome_id cannot be "
                            f"opened for the same referral",
                            "outcome_id",
                        )
                    new_revision = 1
                    supersedes = None
                    counter = None

            row = ReferralOutcome(
                record_key=f"{candidate_id}#{new_revision}",
                outcome_id=candidate_id,
                revision=new_revision,
                supersedes_revision=supersedes,
                status="COMPLETED",
                referral_id=rid,
                referral_revision=rev,
                patient_id=referral.patient_id,
                hospital_id=HOSPITAL_ID,
                primary_clinic_id=referral.referring_clinic_id,
                visit_date=visit_date,
                diagnosis=diag,
                treatment_summary=treatment,
                discharge_instructions=discharge,
                outcome_at=outcome_at,
            )
            if counter is not None:
                self.config.referral_outcome_seq = counter
            collection = dict(self.config.referral_outcomes)
            collection[row.record_key] = row
            self.config.referral_outcomes = collection
            return _wire(row, ("record_key",))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    # ---------------------------------------------------------------- diagnostics
    @tool
    def export_lab_order(
        self,
        status: Literal["ORDERED", "CANCELLED"],
        lab_order_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        tests: Optional[List[Literal["CBC", "CHEM17", "UA", "TSH"]]] = None,
        sample_type: Optional[str] = None,
        collected_at: Optional[str] = None,
        priority: Optional[Literal["ROUTINE", "URGENT", "EMERGENCY"]] = None,
        ordering_veterinarian: Optional[str] = None,
        clinical_notes: Optional[str] = None,
    ) -> dict:
        """Create, correct or cancel the hospital's diagnostic order sent to Summit Veterinary Reference Lab.

        With no lab_order_id and status ORDERED a new lab_order_id is allocated, and patient_id,
        tests, sample_type, collected_at, priority, ordering_veterinarian and clinical_notes are
        required. With an existing lab_order_id and status ORDERED the current non-CANCELLED
        revision is superseded by the next revision; omitted clinical parameters carry forward and
        submitted_at becomes current_time. status CANCELLED copies the current clinical values into
        a terminal CANCELLED revision and is refused when the current revision is already
        CANCELLED. collected_at must not be after submitted_at or later than current_time; tests
        must be catalog codes; no tube-per-test or turnaround rule is applied.

        Args:
            status: ORDERED for a new or corrected order, CANCELLED for a terminal cancellation revision.
            lab_order_id: Existing order ID from list_records when correcting or cancelling; omit to allocate one.
            patient_id: Patient chart ID; required for a new order and validated on correction.
            tests: Non-empty array of test codes from CBC, CHEM17, UA and TSH; required for a new order.
            sample_type: Specimen description, for example EDTA whole blood; required for a new order.
            collected_at: ISO 8601 UTC collection time, not after submitted_at; required for a new order.
            priority: ROUTINE, URGENT or EMERGENCY; required for a new order.
            ordering_veterinarian: Hospital veterinarian name from list_reference_data; required for a new order.
            clinical_notes: Clinical notes for the order; required for a new order.

        Returns:
            The exact lab-order wire with lab_order_id, revision and supersedes_revision on success;
            otherwise an error envelope with success false and no write.
        """
        try:
            st = _req_enum(status, ("ORDERED", "CANCELLED"), "status")
            now = self._now()
            now_str = _fmt_ts(now)
            vets = self._vet_names()

            def check_tests(value):
                if not isinstance(value, list) or not value:
                    raise _Refusal("invalid_tests", "tests must be a non-empty array of lab test codes", "tests")
                ordered = []
                for code in value:
                    if not isinstance(code, str) or code not in LAB_TEST_CODES:
                        raise _Refusal(
                            "unknown_test_code",
                            f"Unknown lab test code {code!r}; accepted codes are CBC, CHEM17, UA and TSH",
                            "tests",
                        )
                    if code not in ordered:
                        ordered.append(code)
                return ordered

            def check_vet(value):
                name = _req_str(value, "ordering_veterinarian")
                if name not in vets:
                    raise _Refusal(
                        "unknown_veterinarian",
                        f"{name} is not on the Cascade Animal Hospital veterinarian roster",
                        "ordering_veterinarian",
                    )
                return name

            # Supplied optional arguments are validated before branching so that closed
            # vocabularies, timestamps and test codes are refused even on the cancellation path.
            if lab_order_id is not None:
                _opt_str(lab_order_id, "lab_order_id")
            if patient_id is not None:
                _opt_str(patient_id, "patient_id")
            if tests is not None:
                check_tests(tests)
            if sample_type is not None:
                _opt_str(sample_type, "sample_type")
            if collected_at is not None:
                _parse_ts(collected_at, "collected_at")
            if priority is not None:
                _req_enum(priority, URGENCIES, "priority")
            if ordering_veterinarian is not None:
                _opt_str(ordering_veterinarian, "ordering_veterinarian")
            if clinical_notes is not None:
                _opt_str(clinical_notes, "clinical_notes")

            counter = None
            if lab_order_id is None:
                if st != "ORDERED":
                    raise _Refusal(
                        "unknown_lab_order",
                        "status CANCELLED requires an existing lab_order_id",
                        "lab_order_id",
                    )
                if patient_id is None:
                    raise _Refusal("invalid_argument", "patient_id is required for a new lab order", "patient_id")
                chart = self.config.patients.get(_req_str(patient_id, "patient_id"))
                if chart is None:
                    raise _Refusal("unknown_patient", f"Patient {patient_id} is not on the hospital chart", "patient_id")
                if tests is None:
                    raise _Refusal("invalid_tests", "tests is required for a new lab order", "tests")
                ordered_tests = check_tests(tests)
                if sample_type is None:
                    raise _Refusal("invalid_argument", "sample_type is required for a new lab order", "sample_type")
                sample = _req_str(sample_type, "sample_type")
                if collected_at is None:
                    raise _Refusal("invalid_argument", "collected_at is required for a new lab order", "collected_at")
                collected = _parse_ts(collected_at, "collected_at")
                if priority is None:
                    raise _Refusal("invalid_argument", "priority is required for a new lab order", "priority")
                prio = _req_enum(priority, URGENCIES, "priority")
                if ordering_veterinarian is None:
                    raise _Refusal(
                        "invalid_argument",
                        "ordering_veterinarian is required for a new lab order",
                        "ordering_veterinarian",
                    )
                vet = check_vet(ordering_veterinarian)
                notes = "" if clinical_notes is None else _opt_str(clinical_notes, "clinical_notes")
                if collected > now:
                    raise _Refusal(
                        "future_timestamp",
                        f"collected_at {collected_at} is later than current_time {self.config.current_time}",
                        "collected_at",
                    )
                new_id, counter = self._peek_id(
                    "LO-2026-", "lab_order_seq", {o.lab_order_id for o in self.config.lab_orders.values()}
                )
                new_revision = 1
                supersedes = None
                existing = None
                collected_text = collected_at
            else:
                new_id = _req_str(lab_order_id, "lab_order_id")
                chain = [o for o in self.config.lab_orders.values() if o.lab_order_id == new_id]
                if not chain:
                    raise _Refusal("unknown_lab_order", f"Lab order {new_id} is not on file", "lab_order_id")
                max_rev = max(o.revision for o in chain)
                existing = next(o for o in chain if o.revision == max_rev)
                if existing.status == "CANCELLED":
                    raise _Refusal(
                        "terminal_lab_order",
                        f"Lab order {new_id} revision {max_rev} is CANCELLED; a cancelled order accepts no later revision",
                        "lab_order_id",
                    )
                if st == "CANCELLED":
                    chart = self.config.patients.get(existing.patient_id)
                    if chart is None:
                        raise _Refusal(
                            "unknown_patient",
                            f"Patient {existing.patient_id} of order {new_id} is not on the hospital chart",
                            "patient_id",
                        )
                    ordered_tests = list(existing.tests)
                    sample = existing.sample_type
                    collected = _parse_ts(existing.collected_at, "collected_at")
                    collected_text = existing.collected_at
                    prio = existing.priority
                    vet = existing.ordering_veterinarian
                    notes = existing.clinical_notes
                else:
                    target_patient = existing.patient_id if patient_id is None else _req_str(patient_id, "patient_id")
                    chart = self.config.patients.get(target_patient)
                    if chart is None:
                        raise _Refusal(
                            "unknown_patient",
                            f"Patient {target_patient} is not on the hospital chart",
                            "patient_id",
                        )
                    ordered_tests = check_tests(tests) if tests is not None else list(existing.tests)
                    sample = _req_str(sample_type, "sample_type") if sample_type is not None else existing.sample_type
                    collected = (
                        _parse_ts(collected_at, "collected_at")
                        if collected_at is not None
                        else _parse_ts(existing.collected_at, "collected_at")
                    )
                    collected_text = collected_at if collected_at is not None else existing.collected_at
                    prio = (
                        _req_enum(priority, URGENCIES, "priority") if priority is not None else existing.priority
                    )
                    vet = (
                        check_vet(ordering_veterinarian)
                        if ordering_veterinarian is not None
                        else existing.ordering_veterinarian
                    )
                    notes = (
                        _opt_str(clinical_notes, "clinical_notes")
                        if clinical_notes is not None
                        else existing.clinical_notes
                    )
                if collected > now:
                    raise _Refusal(
                        "future_timestamp",
                        f"collected_at must not be later than current_time {self.config.current_time}",
                        "collected_at",
                    )
                new_revision = max_rev + 1
                supersedes = max_rev

            if vet not in vets:
                raise _Refusal(
                    "unknown_veterinarian",
                    f"{vet} is not on the Cascade Animal Hospital veterinarian roster",
                    "ordering_veterinarian",
                )

            row = LabOrder(
                record_key=f"{new_id}#{new_revision}",
                lab_order_id=new_id,
                revision=new_revision,
                supersedes_revision=supersedes,
                status=st,
                patient_id=chart.patient_id,
                patient_name=chart.name,
                species=chart.species,
                weight_kg=chart.weight_kg,
                ordering_hospital_id=HOSPITAL_ID,
                ordering_veterinarian=vet,
                tests=ordered_tests,
                sample_type=sample,
                collected_at=collected_text,
                priority=prio,
                clinical_notes=notes,
                submitted_at=now_str,
            )
            if counter is not None:
                self.config.lab_order_seq = counter
            collection = dict(self.config.lab_orders)
            collection[row.record_key] = row
            self.config.lab_orders = collection
            return _wire(row, ("record_key",))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    @tool
    def import_lab_result(
        self,
        lab_result_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: Literal["FINAL", "AMENDED", "VOID"],
        lab_order_id: str,
        lab_order_revision: int,
        patient_id: str,
        collected_at: str,
        received_at: str,
        reported_at: str,
        results: List[dict],
        interpretation: str,
        pathologist: str,
    ) -> dict:
        """Receive one Summit Veterinary Reference Lab result wire naming a specific sent lab-order revision.

        Flat receiving contract: every wire key is retained verbatim. lab_order_id and
        lab_order_revision must be a revision Cascade actually sent, and patient_id and
        collected_at must equal that revision. Timestamps must satisfy collected_at <= received_at
        <= reported_at and none may be later than current_time. Every results test_code must be one
        of the tests ordered on the named revision. FINAL and AMENDED need a non-empty results array
        and pathologist; the first revision must be FINAL or VOID and later revisions AMENDED or
        VOID. AMENDED must supersede the current non-VOID revision and preserve patient_id,
        collected_at, lab_order_id and lab_order_revision. VOID is terminal for the result chain.
        Units, ranges, flags and interpretations are stored exactly as received.

        Args:
            lab_result_id: Laboratory result business ID from the wire.
            revision: Integer result revision.
            supersedes_revision: Prior result revision; null for an original.
            status: FINAL, AMENDED or VOID.
            lab_order_id: Cascade lab-order ID named by the result.
            lab_order_revision: Specific sent Cascade lab-order revision evaluated.
            patient_id: Patient ID; must match the named order revision.
            collected_at: ISO 8601 UTC collection timestamp; must match the named order revision.
            received_at: ISO 8601 UTC laboratory specimen receipt timestamp.
            reported_at: ISO 8601 UTC report timestamp, not before received_at or current_time.
            results: Array of objects with test_code, analyte, value, unit, reference_range and flag.
            interpretation: Laboratory interpretation stored verbatim.
            pathologist: Reporting pathologist; non-empty for FINAL and AMENDED.

        Returns:
            The stored result wire (all received values verbatim) on success; otherwise an error
            envelope with success false and no write.
        """
        try:
            lrid = _req_str(lab_result_id, "lab_result_id")
            rev = _req_int(revision, "revision", minimum=1)
            supersedes = _opt_int(supersedes_revision, "supersedes_revision")
            st = _req_enum(status, ("FINAL", "AMENDED", "VOID"), "status")
            loid = _req_str(lab_order_id, "lab_order_id")
            lo_rev = _req_int(lab_order_revision, "lab_order_revision", minimum=1)
            pid = _req_str(patient_id, "patient_id")
            collected_text = _req_str(collected_at, "collected_at")
            collected = _parse_ts(collected_text, "collected_at")
            received = _parse_ts(received_at, "received_at")
            reported = _parse_ts(reported_at, "reported_at")
            interpretation_text = _opt_str(interpretation, "interpretation") or ""
            pathologist_text = _opt_str(pathologist, "pathologist") or ""
            now = self._now()

            order = self.config.lab_orders.get(f"{loid}#{lo_rev}")
            if order is None:
                raise _Refusal(
                    "unknown_lab_order_revision",
                    f"Lab order {loid} revision {lo_rev} was never sent by Cascade Animal Hospital",
                    "lab_order_revision",
                )
            if order.patient_id != pid:
                raise _Refusal(
                    "patient_mismatch",
                    f"Result patient {pid} must equal order {loid} revision {lo_rev} patient {order.patient_id}",
                    "patient_id",
                )
            if _parse_ts(order.collected_at, "collected_at") != collected:
                raise _Refusal(
                    "collection_mismatch",
                    f"Result collected_at {collected_text} must equal order {loid} revision {lo_rev} "
                    f"collected_at {order.collected_at}",
                    "collected_at",
                )
            if received < collected:
                raise _Refusal(
                    "invalid_timestamps",
                    f"received_at {received_at} precedes collected_at {collected_text}",
                    "received_at",
                )
            if reported < received:
                raise _Refusal(
                    "invalid_timestamps",
                    f"reported_at {reported_at} precedes received_at {received_at}",
                    "reported_at",
                )
            if reported > now:
                raise _Refusal(
                    "future_timestamp",
                    f"reported_at {reported_at} is later than current_time {self.config.current_time}",
                    "reported_at",
                )

            if not isinstance(results, list):
                raise _Refusal("invalid_results", "results must be an array of result objects", "results")
            parsed_results = []
            for index, item in enumerate(results):
                if not isinstance(item, dict):
                    raise _Refusal(
                        "invalid_results", f"results[{index}] must be an object", "results"
                    )
                code = item.get("test_code")
                if not isinstance(code, str) or code not in LAB_TEST_CODES:
                    raise _Refusal(
                        "unknown_test_code",
                        f"results[{index}].test_code {code!r} is not a catalog test code (CBC, CHEM17, UA, TSH)",
                        "results",
                    )
                if code not in order.tests:
                    raise _Refusal(
                        "unlisted_test_code",
                        f"results[{index}].test_code {code} was not ordered on {loid} revision {lo_rev} "
                        f"(ordered: {', '.join(order.tests)})",
                        "results",
                    )
                analyte = item.get("analyte")
                if not isinstance(analyte, str) or not analyte.strip():
                    raise _Refusal(
                        "invalid_results", f"results[{index}].analyte must be a non-empty string", "results"
                    )
                value = item.get("value")
                if not _is_num(value):
                    raise _Refusal(
                        "invalid_results", f"results[{index}].value must be a finite number", "results"
                    )
                unit = item.get("unit")
                if not isinstance(unit, str) or not unit.strip():
                    raise _Refusal(
                        "invalid_results", f"results[{index}].unit must be a non-empty string", "results"
                    )
                reference = item.get("reference_range")
                if not isinstance(reference, str) or not reference.strip():
                    raise _Refusal(
                        "invalid_results",
                        f"results[{index}].reference_range must be a non-empty string",
                        "results",
                    )
                flag = item.get("flag")
                if not isinstance(flag, str) or not flag.strip():
                    raise _Refusal(
                        "invalid_results", f"results[{index}].flag must be a non-empty string", "results"
                    )
                parsed_results.append(
                    LabResultValue(
                        test_code=code,
                        analyte=analyte,
                        value=float(value),
                        unit=unit,
                        reference_range=reference,
                        flag=flag,
                    )
                )

            if st in ("FINAL", "AMENDED"):
                if not parsed_results:
                    raise _Refusal(
                        "invalid_results", f"status {st} requires a non-empty results array", "results"
                    )
                if not pathologist_text.strip():
                    raise _Refusal(
                        "invalid_argument", f"status {st} requires a non-empty pathologist", "pathologist"
                    )

            chain = [r for r in self.config.received_lab_results.values() if r.lab_result_id == lrid]
            if chain:
                revisions = {r.revision for r in chain}
                if rev in revisions:
                    raise _Refusal(
                        "duplicate_import",
                        f"Lab result {lrid} revision {rev} is already held",
                        "revision",
                    )
                max_rev = max(revisions)
                top = next(r for r in chain if r.revision == max_rev)
                if top.status == "VOID":
                    raise _Refusal(
                        "terminal_result",
                        f"Lab result {lrid} revision {max_rev} is VOID; a voided result chain accepts no later revision",
                        "lab_result_id",
                    )
                if supersedes is None:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of lab result {lrid} must set supersedes_revision to {max_rev}",
                        "supersedes_revision",
                    )
                if supersedes != max_rev:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of lab result {lrid} must supersede {max_rev}; got {supersedes}",
                        "supersedes_revision",
                    )
                if rev <= max_rev:
                    raise _Refusal(
                        "non_increasing_revision",
                        f"Revision {rev} of lab result {lrid} must exceed the highest revision held ({max_rev})",
                        "revision",
                    )
                if st == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"Revision {rev} of lab result {lrid} must be AMENDED or VOID; FINAL is only valid as the "
                        f"first revision",
                        "status",
                    )
                if st == "AMENDED":
                    if (
                        top.patient_id != pid
                        or _parse_ts(top.collected_at, "collected_at") != collected
                        or top.lab_order_id != loid
                        or top.lab_order_revision != lo_rev
                    ):
                        raise _Refusal(
                            "amendment_identity_change",
                            f"AMENDED revision {rev} of lab result {lrid} must preserve patient_id {top.patient_id}, "
                            f"collected_at {top.collected_at}, lab_order_id {top.lab_order_id} and lab_order_revision "
                            f"{top.lab_order_revision}; void the result and issue a new order revision instead",
                            "lab_result_id",
                        )
            else:
                if supersedes is not None:
                    raise _Refusal(
                        "broken_chain",
                        f"Lab result {lrid} is not yet held; revision {rev} must set supersedes_revision to null",
                        "supersedes_revision",
                    )
                if rev != 1:
                    raise _Refusal(
                        "broken_chain",
                        f"Lab result {lrid} is not yet held; the first received revision must be 1, got {rev}",
                        "revision",
                    )
                if st == "AMENDED":
                    raise _Refusal(
                        "invalid_status",
                        f"Lab result {lrid} is not yet held; the first revision must be FINAL or VOID",
                        "status",
                    )

            row = ReceivedLabResult(
                record_key=f"{lrid}#{rev}",
                lab_result_id=lrid,
                revision=rev,
                supersedes_revision=supersedes,
                status=st,
                lab_order_id=loid,
                lab_order_revision=lo_rev,
                patient_id=pid,
                collected_at=collected_text,
                received_at=received_at,
                reported_at=reported_at,
                results=parsed_results,
                interpretation=interpretation_text,
                pathologist=pathologist_text,
            )
            collection = dict(self.config.received_lab_results)
            collection[row.record_key] = row
            self.config.received_lab_results = collection
            return _wire(row, ("record_key",))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    # ---------------------------------------------------------------- pharmacy
    @tool
    def export_prescription(
        self,
        status: Literal["PRESCRIBED", "CANCELLED"],
        prescription_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        prescriber_name: Optional[str] = None,
        drug_code: Optional[Literal["CARPROFEN", "AMOXI"]] = None,
        dose: Optional[str] = None,
        route: Optional[str] = None,
        frequency: Optional[str] = None,
        quantity: Optional[float] = None,
        quantity_unit: Optional[str] = None,
        refills: Optional[int] = None,
        instructions: Optional[str] = None,
        prescribed_at: Optional[str] = None,
    ) -> dict:
        """Send the hospital's prescription draft or a new prescription to Riverton Pet Pharmacy.

        status PRESCRIBED with no prescription_id allocates a new ID and sends revision 1; with an
        unsent draft (such as RX-2026-0114 revision 1) it completes and sends revision 1; with a sent
        PRESCRIBED revision it issues the next revision. Omitted clinical fields carry forward from
        the current revision and patient_id can never change for an existing ID. status CANCELLED
        requires an already-sent PRESCRIBED revision and creates a terminal CANCELLED revision after
        which no later revision is accepted. CARPROFEN derives route SC, unit mL and quantity =
        chart weight x mg/kg dose / 50 mg/mL rounded HALF_UP to two decimals (a supplied quantity or
        unit must match); AMOXI needs caller route, quantity and quantity_unit. prescribed_at
        defaults to current_time on first send, is retained across corrections, and is never future.

        Args:
            status: PRESCRIBED for a new or corrected prescription, CANCELLED for a terminal cancellation.
            prescription_id: Existing prescription ID from list_records; omit to allocate a new prescription.
            patient_id: Patient chart ID; required for a new prescription, must match an existing one.
            prescriber_name: Hospital veterinarian name from list_reference_data.
            drug_code: CARPROFEN or AMOXI from the drug catalog.
            dose: Dose text; CARPROFEN needs a positive mg/kg expression such as 2.2 mg/kg.
            route: Administration route; CARPROFEN must be SC.
            frequency: Dosing frequency text, for example once.
            quantity: Positive quantity; for CARPROFEN omit to derive it, or supply the derived mL value.
            quantity_unit: mL for CARPROFEN; required with an AMOXI quantity.
            refills: Refill count, zero or greater.
            instructions: Administration and monitoring instructions.
            prescribed_at: ISO 8601 UTC prescribing event time, not later than current_time.

        Returns:
            The exact prescription wire with prescription_id, revision and supersedes_revision on
            success; otherwise an error envelope with success false and no write.
        """
        try:
            st = _req_enum(status, ("PRESCRIBED", "CANCELLED"), "status")
            now = self._now()
            now_str = _fmt_ts(now)
            vets = self._vet_names()

            # Every supplied optional argument is validated before the operation branches, so a
            # closed vocabulary or a non-finite number is refused even on the cancellation path
            # that only copies the current revision.
            if patient_id is not None:
                _opt_str(patient_id, "patient_id")
            if prescriber_name is not None:
                _opt_str(prescriber_name, "prescriber_name")
            if drug_code is not None:
                _req_enum(drug_code, DRUG_CODES, "drug_code")
            if dose is not None:
                _opt_str(dose, "dose")
            if route is not None:
                _opt_str(route, "route")
            if frequency is not None:
                _opt_str(frequency, "frequency")
            if quantity is not None:
                _req_num(quantity, "quantity")
            if quantity_unit is not None:
                _opt_str(quantity_unit, "quantity_unit")
            if refills is not None:
                _req_int(refills, "refills", minimum=0)
            if instructions is not None:
                _opt_str(instructions, "instructions")
            if prescribed_at is not None:
                _parse_ts(prescribed_at, "prescribed_at")

            current = None
            if prescription_id is not None:
                pid = _req_str(prescription_id, "prescription_id")
                chain = [p for p in self.config.prescriptions.values() if p.prescription_id == pid]
                if not chain:
                    raise _Refusal("unknown_prescription", f"Prescription {pid} is not on file", "prescription_id")
                max_rev = max(p.revision for p in chain)
                current = next(p for p in chain if p.revision == max_rev)
                if current.status == "CANCELLED":
                    raise _Refusal(
                        "terminal_prescription",
                        f"Prescription {pid} revision {max_rev} is CANCELLED; a cancelled prescription accepts no later revision",
                        "prescription_id",
                    )
            elif st == "CANCELLED":
                raise _Refusal(
                    "unknown_prescription", "status CANCELLED requires an existing prescription_id", "prescription_id"
                )

            if st == "CANCELLED":
                if current.sent_at is None:
                    raise _Refusal(
                        "unsent_draft",
                        f"Prescription {current.prescription_id} revision {current.revision} has not been sent, so it "
                        f"cannot be cancelled",
                        "prescription_id",
                    )
                if current.status != "PRESCRIBED":
                    raise _Refusal(
                        "invalid_status",
                        f"Prescription {current.prescription_id} revision {current.revision} has status {current.status}; "
                        f"only a sent PRESCRIBED revision can be cancelled",
                        "prescription_id",
                    )
                new_revision = current.revision + 1
                row = current.model_copy(
                    update={
                        "record_key": f"{current.prescription_id}#{new_revision}",
                        "revision": new_revision,
                        "supersedes_revision": current.revision,
                        "status": "CANCELLED",
                        "sent_at": now_str,
                    }
                )
                collection = dict(self.config.prescriptions)
                collection[row.record_key] = row
                self.config.prescriptions = collection
                return _wire(row, ("record_key", "sent_at"))

            if current is None:
                chart_pid = _req_str(patient_id, "patient_id")
            else:
                if patient_id is not None:
                    given = _req_str(patient_id, "patient_id")
                    if given != current.patient_id:
                        raise _Refusal(
                            "patient_mismatch",
                            f"Prescription {current.prescription_id} belongs to patient {current.patient_id}; "
                            f"patient_id cannot change",
                            "patient_id",
                        )
                chart_pid = current.patient_id
            chart = self.config.patients.get(chart_pid)
            if chart is None:
                raise _Refusal("unknown_patient", f"Patient {chart_pid} is not on the hospital chart", "patient_id")

            prescriber = (
                _req_str(prescriber_name, "prescriber_name")
                if prescriber_name is not None
                else (current.prescriber_name if current is not None else None)
            )
            if not prescriber:
                raise _Refusal(
                    "invalid_argument", "prescriber_name is required to send a PRESCRIBED revision", "prescriber_name"
                )
            if prescriber not in vets:
                raise _Refusal(
                    "unknown_veterinarian",
                    f"{prescriber} is not on the Cascade Animal Hospital veterinarian roster",
                    "prescriber_name",
                )

            drug = (
                _req_str(drug_code, "drug_code")
                if drug_code is not None
                else (current.drug_code if current is not None else None)
            )
            if not drug:
                raise _Refusal("invalid_argument", "drug_code is required to send a PRESCRIBED revision", "drug_code")
            if drug not in DRUG_CODES:
                raise _Refusal(
                    "unknown_drug", f"Drug {drug!r} is not in the catalog; accepted codes are CARPROFEN and AMOXI", "drug_code"
                )
            catalog_drug = self.config.drugs[drug]

            dose_text = (
                _req_str(dose, "dose") if dose is not None else (current.dose if current is not None else None)
            )
            if not dose_text:
                raise _Refusal("invalid_argument", "dose is required to send a PRESCRIBED revision", "dose")
            route_text = (
                _req_str(route, "route") if route is not None else (current.route if current is not None else None)
            )
            if not route_text:
                raise _Refusal("invalid_argument", "route is required to send a PRESCRIBED revision", "route")
            frequency_text = (
                _req_str(frequency, "frequency")
                if frequency is not None
                else (current.frequency if current is not None else None)
            )
            if not frequency_text:
                raise _Refusal(
                    "invalid_argument", "frequency is required to send a PRESCRIBED revision", "frequency"
                )
            instructions_text = (
                _req_str(instructions, "instructions")
                if instructions is not None
                else (current.instructions if current is not None else None)
            )
            if not instructions_text:
                raise _Refusal(
                    "invalid_argument", "instructions are required to send a PRESCRIBED revision", "instructions"
                )
            if refills is not None:
                refills_value = _req_int(refills, "refills", minimum=0)
            else:
                refills_value = current.refills if current is not None else None
            if refills_value is None:
                raise _Refusal(
                    "invalid_argument", "refills is required to send a PRESCRIBED revision", "refills"
                )

            if drug == "CARPROFEN":
                match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*mg\s*/\s*kg\s*", dose_text, re.IGNORECASE)
                if not match or Decimal(match.group(1)) <= 0:
                    raise _Refusal(
                        "invalid_dose",
                        f"CARPROFEN dose must be a positive mg/kg expression such as '2.2 mg/kg'; got {dose_text!r}",
                        "dose",
                    )
                mg_per_kg = Decimal(match.group(1))
                concentration = Decimal(str(catalog_drug.concentration_mg_per_ml))
                if concentration <= 0:
                    raise _Refusal("invalid_drug", f"CARPROFEN catalog concentration is not usable", "drug_code")
                derived = (Decimal(str(chart.weight_kg)) * mg_per_kg / concentration).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
                if derived <= 0:
                    raise _Refusal("invalid_dose", "CARPROFEN derived quantity must be greater than zero", "dose")
                if quantity is not None:
                    supplied = _req_num(quantity, "quantity")
                    if Decimal(str(supplied)) != derived:
                        raise _Refusal(
                            "quantity_mismatch",
                            f"CARPROFEN quantity must be {derived} mL for {chart.weight_kg} kg at {mg_per_kg} mg/kg with "
                            f"{concentration} mg/mL; got {supplied}",
                            "quantity",
                        )
                if quantity_unit is not None:
                    unit_given = _req_str(quantity_unit, "quantity_unit")
                    if unit_given != "mL":
                        raise _Refusal(
                            "quantity_unit_mismatch", f"CARPROFEN quantity_unit must be mL; got {unit_given!r}", "quantity_unit"
                        )
                if route_text != "SC":
                    raise _Refusal(
                        "invalid_route", f"CARPROFEN must be prescribed by the SC route; got {route_text!r}", "route"
                    )
                quantity_value = float(derived)
                unit_value = "mL"
            else:
                if quantity is not None:
                    quantity_value = _req_num(quantity, "quantity")
                else:
                    quantity_value = current.quantity if current is not None else None
                if quantity_value is None or quantity_value <= 0:
                    raise _Refusal(
                        "invalid_quantity", "quantity must be a positive number for AMOXI", "quantity"
                    )
                if quantity_unit is not None:
                    unit_value = _req_str(quantity_unit, "quantity_unit")
                else:
                    unit_value = current.quantity_unit if current is not None else None
                if not unit_value:
                    raise _Refusal(
                        "invalid_argument", "quantity_unit is required for AMOXI", "quantity_unit"
                    )

            if prescribed_at is not None:
                prescribed_moment = _parse_ts(prescribed_at, "prescribed_at")
                if prescribed_moment > now:
                    raise _Refusal(
                        "future_timestamp",
                        f"prescribed_at {prescribed_at} is later than current_time {self.config.current_time}",
                        "prescribed_at",
                    )
                prescribed_text = prescribed_at
            elif current is not None and current.prescribed_at:
                prescribed_text = current.prescribed_at
            else:
                prescribed_text = now_str

            counter = None
            if current is None:
                new_id, counter = self._peek_id(
                    "RX-2026-", "prescription_seq", {p.prescription_id for p in self.config.prescriptions.values()}
                )
                new_revision = 1
                supersedes = None
            elif current.sent_at is None:
                new_id = current.prescription_id
                new_revision = current.revision
                supersedes = current.supersedes_revision
            else:
                new_id = current.prescription_id
                new_revision = current.revision + 1
                supersedes = current.revision

            row = Prescription(
                record_key=f"{new_id}#{new_revision}",
                prescription_id=new_id,
                revision=new_revision,
                supersedes_revision=supersedes,
                status="PRESCRIBED",
                patient_id=chart.patient_id,
                patient_name=chart.name,
                species=chart.species,
                weight_kg=chart.weight_kg,
                owner_id=chart.owner_id,
                prescriber_id=HOSPITAL_ID,
                prescriber_name=prescriber,
                drug_code=drug,
                drug_name=catalog_drug.drug_name,
                dose=dose_text,
                route=route_text,
                frequency=frequency_text,
                quantity=quantity_value,
                quantity_unit=unit_value,
                refills=refills_value,
                instructions=instructions_text,
                prescribed_at=prescribed_text,
                sent_at=now_str,
            )
            if counter is not None:
                self.config.prescription_seq = counter
            collection = dict(self.config.prescriptions)
            collection[row.record_key] = row
            self.config.prescriptions = collection
            return _wire(row, ("record_key", "sent_at"))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    @tool
    def import_dispensing_confirmation(
        self,
        dispensing_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: Literal["DISPENSED", "PARTIAL", "CANCELLED"],
        prescription_id: str,
        prescription_revision: int,
        patient_id: str,
        drug_code: Literal["CARPROFEN", "AMOXI"],
        quantity_dispensed: float,
        quantity_unit: str,
        lot_number: str,
        expiration_date: str,
        dispensed_at: str,
        pharmacist: str,
    ) -> dict:
        """Receive a Riverton Pet Pharmacy dispensing confirmation for one sent prescription revision.

        Flat receiving contract: every wire key is retained verbatim. prescription_id and
        prescription_revision must identify a prescription revision Cascade actually sent, and
        patient_id and drug_code must match that revision. dispensed_at must not precede the named
        revision's prescribed_at or current_time. DISPENSED and PARTIAL require a positive
        quantity_dispensed; CANCELLED may be zero. expiration_date's Denver date must not precede
        dispensed_at's Denver date. The confirmation never edits the prescription; it stops being
        current evidence once the prescription revision it names is no longer current.

        Args:
            dispensing_id: Pharmacy confirmation business ID from the wire.
            revision: Integer confirmation revision.
            supersedes_revision: Prior confirmation revision; null for an original.
            status: DISPENSED, PARTIAL or CANCELLED.
            prescription_id: Sent Cascade prescription ID from list_records.
            prescription_revision: Specific sent prescription revision the pharmacy acted on.
            patient_id: Patient ID; must match the named prescription revision.
            drug_code: Dispensed drug code; must match the named prescription revision.
            quantity_dispensed: Decimal quantity dispensed; positive for DISPENSED and PARTIAL.
            quantity_unit: Unit of quantity_dispensed, for example mL.
            lot_number: Pharmacy lot number.
            expiration_date: Lot expiration date YYYY-MM-DD, not before dispensed_at's Denver date.
            dispensed_at: ISO 8601 UTC dispensing time, not before prescribed_at and not after current_time.
            pharmacist: Dispensing pharmacist name.

        Returns:
            The stored dispensing wire (all received values verbatim) on success; otherwise an error
            envelope with success false and no write.
        """
        try:
            did = _req_str(dispensing_id, "dispensing_id")
            rev = _req_int(revision, "revision", minimum=1)
            supersedes = _opt_int(supersedes_revision, "supersedes_revision")
            st = _req_enum(status, ("DISPENSED", "PARTIAL", "CANCELLED"), "status")
            pid = _req_str(prescription_id, "prescription_id")
            pre_rev = _req_int(prescription_revision, "prescription_revision", minimum=1)
            patient = _req_str(patient_id, "patient_id")
            drug = _req_enum(drug_code, DRUG_CODES, "drug_code")
            qty = _req_num(quantity_dispensed, "quantity_dispensed")
            unit = _req_str(quantity_unit, "quantity_unit")
            lot = _req_str(lot_number, "lot_number")
            expires = _parse_date(expiration_date, "expiration_date")
            dispensed_moment = _parse_ts(dispensed_at, "dispensed_at")
            pharmacist_name = _req_str(pharmacist, "pharmacist")
            now = self._now()

            prescription = self.config.prescriptions.get(f"{pid}#{pre_rev}")
            if prescription is None:
                raise _Refusal(
                    "unknown_prescription_revision",
                    f"Prescription {pid} revision {pre_rev} was never sent by Cascade Animal Hospital",
                    "prescription_revision",
                )
            if prescription.sent_at is None:
                raise _Refusal(
                    "unknown_prescription_revision",
                    f"Prescription {pid} revision {pre_rev} is an unsent draft and was never transmitted",
                    "prescription_revision",
                )
            if prescription.patient_id != patient:
                raise _Refusal(
                    "patient_mismatch",
                    f"Confirmation patient {patient} must equal prescription {pid} revision {pre_rev} patient "
                    f"{prescription.patient_id}",
                    "patient_id",
                )
            if prescription.drug_code != drug:
                raise _Refusal(
                    "drug_mismatch",
                    f"Confirmation drug {drug} must equal prescription {pid} revision {pre_rev} drug "
                    f"{prescription.drug_code}",
                    "drug_code",
                )
            if st in ("DISPENSED", "PARTIAL") and qty <= 0:
                raise _Refusal(
                    "invalid_quantity",
                    f"quantity_dispensed must be greater than zero for status {st}",
                    "quantity_dispensed",
                )
            if qty < 0:
                raise _Refusal("invalid_quantity", "quantity_dispensed must not be negative", "quantity_dispensed")
            prescribed_moment = _parse_ts(prescription.prescribed_at, "prescribed_at")
            if dispensed_moment < prescribed_moment:
                raise _Refusal(
                    "invalid_timestamps",
                    f"dispensed_at {dispensed_at} precedes prescribed_at {prescription.prescribed_at}",
                    "dispensed_at",
                )
            if dispensed_moment > now:
                raise _Refusal(
                    "future_timestamp",
                    f"dispensed_at {dispensed_at} is later than current_time {self.config.current_time}",
                    "dispensed_at",
                )
            if expires < _denver_date(dispensed_moment):
                raise _Refusal(
                    "expired_lot",
                    f"expiration_date {expiration_date} precedes the dispensing date "
                    f"{_denver_date(dispensed_moment).isoformat()} in America/Denver",
                    "expiration_date",
                )

            chain = [d for d in self.config.dispensing_confirmations.values() if d.dispensing_id == did]
            if chain:
                revisions = {d.revision for d in chain}
                if rev in revisions:
                    raise _Refusal(
                        "duplicate_import", f"Dispensing confirmation {did} revision {rev} is already held", "revision"
                    )
                max_rev = max(revisions)
                if supersedes is None:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of dispensing {did} must set supersedes_revision to {max_rev}",
                        "supersedes_revision",
                    )
                if supersedes != max_rev:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of dispensing {did} must supersede {max_rev}; got {supersedes}",
                        "supersedes_revision",
                    )
                if rev <= max_rev:
                    raise _Refusal(
                        "non_increasing_revision",
                        f"Revision {rev} of dispensing {did} must exceed the highest revision held ({max_rev})",
                        "revision",
                    )
            else:
                if supersedes is not None:
                    raise _Refusal(
                        "broken_chain",
                        f"Dispensing {did} is not yet held; revision {rev} must set supersedes_revision to null",
                        "supersedes_revision",
                    )
                if rev != 1:
                    raise _Refusal(
                        "broken_chain",
                        f"Dispensing {did} is not yet held; the first received revision must be 1, got {rev}",
                        "revision",
                    )

            row = ReceivedDispensingConfirmation(
                record_key=f"{did}#{rev}",
                dispensing_id=did,
                revision=rev,
                supersedes_revision=supersedes,
                status=st,
                prescription_id=pid,
                prescription_revision=pre_rev,
                patient_id=patient,
                drug_code=drug,
                quantity_dispensed=qty,
                quantity_unit=unit,
                lot_number=lot,
                expiration_date=expiration_date,
                dispensed_at=dispensed_at,
                pharmacist=pharmacist_name,
            )
            collection = dict(self.config.dispensing_confirmations)
            collection[row.record_key] = row
            self.config.dispensing_confirmations = collection
            return _wire(row, ("record_key",))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    # ---------------------------------------------------------------- insurance
    @tool
    def export_claim(
        self,
        status: Literal["SUBMITTED", "WITHDRAWN"],
        claim_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        service_date: Optional[str] = None,
        service_lines: Optional[List[dict]] = None,
    ) -> dict:
        """Submit the hospital's claim draft or a new claim to PawSecure, correct it, or withdraw it.

        status SUBMITTED with no claim_id allocates a new ID and sends revision 1; with an unsent
        draft (such as CLM-2026-0033 revision 1) it completes and sends revision 1; with a sent
        SUBMITTED revision it issues the next revision. Omitted service fields carry forward and
        patient_id can never change for an existing ID. status WITHDRAWN requires an already-sent
        SUBMITTED revision and creates a terminal WITHDRAWN revision after which no later revision
        is accepted. Each service line needs a catalog service_code (EXAM, LAB, RX, PROCEDURE), a
        description and a non-negative USD amount with at most two decimals; total_amount is derived
        as their exact sum. policy, patient name, owner, provider and USD currency come from the
        chart. service_date is a Denver calendar date not after current_time's Denver date.

        Args:
            status: SUBMITTED for a new or corrected claim, WITHDRAWN for a terminal withdrawal of a sent claim.
            claim_id: Existing claim ID from list_records; omit to allocate a new claim.
            patient_id: Patient chart ID; required for a new claim, must match an existing one.
            service_date: Treatment date YYYY-MM-DD in America/Denver; required when the stored draft has none.
            service_lines: Array of objects with service_code, description and amount; required for a new claim.

        Returns:
            The exact claim wire with claim_id, revision, supersedes_revision and derived total_amount
            on success; otherwise an error envelope with success false and no write.
        """
        try:
            st = _req_enum(status, ("SUBMITTED", "WITHDRAWN"), "status")
            now = self._now()
            now_str = _fmt_ts(now)
            today = _denver_date(now)

            def check_lines(value):
                if not isinstance(value, list) or not value:
                    raise _Refusal(
                        "invalid_service_lines",
                        "service_lines must be a non-empty array of billing line objects",
                        "service_lines",
                    )
                lines = []
                total = Decimal("0.00")
                for index, item in enumerate(value):
                    if not isinstance(item, dict):
                        raise _Refusal(
                            "invalid_service_lines",
                            f"service_lines[{index}] must be an object with service_code, description and amount",
                            "service_lines",
                        )
                    code = item.get("service_code")
                    if not isinstance(code, str) or code not in SERVICE_CODE_VALUES:
                        raise _Refusal(
                            "unknown_service_code",
                            f"service_lines[{index}].service_code {code!r} is not a catalog code "
                            f"(EXAM, LAB, RX, PROCEDURE)",
                            "service_lines",
                        )
                    description = item.get("description")
                    if not isinstance(description, str) or not description.strip():
                        raise _Refusal(
                            "invalid_service_lines",
                            f"service_lines[{index}].description must be a non-empty string",
                            "service_lines",
                        )
                    amount = _money(item.get("amount"), f"service_lines[{index}].amount")
                    total += amount
                    lines.append(
                        ClaimServiceLine(service_code=code, description=description, amount=float(amount))
                    )
                total_amount = total.quantize(Decimal("0.01"))
                total_float = float(total_amount)
                if not math.isfinite(total_float):
                    raise _Refusal(
                        "invalid_amount",
                        "service-line amounts do not produce a finite USD total_amount",
                        "service_lines",
                    )
                return lines, total_float

            # Supplied optional arguments are validated before branching so that unusable dates,
            # malformed lines and non-finite amounts are refused even on the withdrawal path.
            if claim_id is not None:
                _opt_str(claim_id, "claim_id")
            if patient_id is not None:
                _opt_str(patient_id, "patient_id")
            if service_date is not None:
                _parse_date(service_date, "service_date")
            if service_lines is not None:
                check_lines(service_lines)

            current = None
            if claim_id is not None:
                cid = _req_str(claim_id, "claim_id")
                chain = [c for c in self.config.claims.values() if c.claim_id == cid]
                if not chain:
                    raise _Refusal("unknown_claim", f"Claim {cid} is not on file", "claim_id")
                max_rev = max(c.revision for c in chain)
                current = next(c for c in chain if c.revision == max_rev)
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "terminal_claim",
                        f"Claim {cid} revision {max_rev} is WITHDRAWN; a withdrawn claim accepts no later revision",
                        "claim_id",
                    )
            elif st == "WITHDRAWN":
                raise _Refusal("unknown_claim", "status WITHDRAWN requires an existing claim_id", "claim_id")

            if st == "WITHDRAWN":
                if current.submitted_at is None:
                    raise _Refusal(
                        "unsent_draft",
                        f"Claim {current.claim_id} revision {current.revision} has not been submitted, so it cannot "
                        f"be withdrawn",
                        "claim_id",
                    )
                if current.status != "SUBMITTED":
                    raise _Refusal(
                        "invalid_status",
                        f"Claim {current.claim_id} revision {current.revision} has status {current.status}; only a sent "
                        f"SUBMITTED revision can be withdrawn",
                        "claim_id",
                    )
                new_revision = current.revision + 1
                row = current.model_copy(
                    update={
                        "record_key": f"{current.claim_id}#{new_revision}",
                        "revision": new_revision,
                        "supersedes_revision": current.revision,
                        "status": "WITHDRAWN",
                        "submitted_at": now_str,
                    }
                )
                collection = dict(self.config.claims)
                collection[row.record_key] = row
                self.config.claims = collection
                return _wire(row, ("record_key",))

            if current is None:
                chart_pid = _req_str(patient_id, "patient_id")
            else:
                if patient_id is not None:
                    given = _req_str(patient_id, "patient_id")
                    if given != current.patient_id:
                        raise _Refusal(
                            "patient_mismatch",
                            f"Claim {current.claim_id} belongs to patient {current.patient_id}; patient_id cannot change",
                            "patient_id",
                        )
                chart_pid = current.patient_id
            chart = self.config.patients.get(chart_pid)
            if chart is None:
                raise _Refusal("unknown_patient", f"Patient {chart_pid} is not on the hospital chart", "patient_id")

            if service_date is not None:
                visit = _parse_date(service_date, "service_date")
                service_date_text = service_date
            elif current is not None and current.service_date:
                visit = _parse_date(current.service_date, "service_date")
                service_date_text = current.service_date
            else:
                raise _Refusal(
                    "invalid_argument",
                    "service_date is required to submit a claim that has no stored treatment date",
                    "service_date",
                )
            if visit > today:
                raise _Refusal(
                    "invalid_service_date",
                    f"service_date {service_date_text} is later than the Denver date of current_time "
                    f"({today.isoformat()})",
                    "service_date",
                )

            if service_lines is not None:
                lines, total = check_lines(service_lines)
            elif current is not None and current.service_lines:
                lines = [line.model_copy() for line in current.service_lines]
                total = float(
                    sum((Decimal(str(line.amount)) for line in lines), Decimal("0.00")).quantize(Decimal("0.01"))
                )
            else:
                raise _Refusal(
                    "invalid_service_lines", "service_lines is required to submit a claim", "service_lines"
                )

            counter = None
            if current is None:
                new_id, counter = self._peek_id(
                    "CLM-2026-", "claim_seq", {c.claim_id for c in self.config.claims.values()}
                )
                new_revision = 1
                supersedes = None
            elif current.submitted_at is None:
                new_id = current.claim_id
                new_revision = current.revision
                supersedes = current.supersedes_revision
            else:
                new_id = current.claim_id
                new_revision = current.revision + 1
                supersedes = current.revision

            row = Claim(
                record_key=f"{new_id}#{new_revision}",
                claim_id=new_id,
                revision=new_revision,
                supersedes_revision=supersedes,
                status="SUBMITTED",
                policy_id=chart.policy_id,
                patient_id=chart.patient_id,
                patient_name=chart.name,
                owner_id=chart.owner_id,
                provider_id=HOSPITAL_ID,
                provider_name=HOSPITAL_NAME,
                service_date=service_date_text,
                service_lines=lines,
                total_amount=total,
                currency="USD",
                submitted_at=now_str,
            )
            if counter is not None:
                self.config.claim_seq = counter
            collection = dict(self.config.claims)
            collection[row.record_key] = row
            self.config.claims = collection
            return _wire(row, ("record_key",))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    @tool
    def import_claim_decision(
        self,
        decision_id: str,
        revision: int,
        supersedes_revision: Optional[int],
        status: Literal["APPROVED", "PARTIAL", "DENIED"],
        claim_id: str,
        claim_revision: int,
        policy_id: str,
        approved_amount: float,
        deductible_applied: float,
        currency: str,
        reason: str,
        decided_at: str,
    ) -> dict:
        """Receive a PawSecure claim decision naming a specific sent claim revision.

        Flat receiving contract: every wire key is retained verbatim. claim_id and claim_revision
        must identify a sent SUBMITTED claim revision; drafts, withdrawn revisions and revisions the
        hospital never sent are refused. policy_id and currency must match that revision. Both
        amounts are non-negative two-decimal USD values, approved_amount must not exceed the claim
        total_amount, and approved_amount plus deductible_applied must not exceed it. decided_at must
        be at least the claim revision's submitted_at and not later than current_time. A decision
        naming a revision that is superseded by a later claim revision stays readable history only.

        Args:
            decision_id: Insurer decision business ID from the wire.
            revision: Integer decision revision.
            supersedes_revision: Prior decision revision; null for an original.
            status: APPROVED, PARTIAL or DENIED.
            claim_id: Sent Cascade claim ID from list_records.
            claim_revision: Specific sent SUBMITTED claim revision evaluated.
            policy_id: Policy ID; must match the named claim revision.
            approved_amount: Non-negative approved USD amount, at most the claim total.
            deductible_applied: Non-negative deductible USD amount.
            currency: Currency code; must be USD and match the claim.
            reason: Insurer reason text stored verbatim.
            decided_at: ISO 8601 UTC decision time, not before claim submission or after current_time.

        Returns:
            The stored decision wire (all received values verbatim) on success; otherwise an error
            envelope with success false and no write.
        """
        try:
            did = _req_str(decision_id, "decision_id")
            rev = _req_int(revision, "revision", minimum=1)
            supersedes = _opt_int(supersedes_revision, "supersedes_revision")
            st = _req_enum(status, ("APPROVED", "PARTIAL", "DENIED"), "status")
            cid = _req_str(claim_id, "claim_id")
            c_rev = _req_int(claim_revision, "claim_revision", minimum=1)
            policy = _req_str(policy_id, "policy_id")
            approved = _money(approved_amount, "approved_amount")
            deductible = _money(deductible_applied, "deductible_applied")
            currency_code = _req_str(currency, "currency")
            reason_text = _req_str(reason, "reason")
            decided_moment = _parse_ts(decided_at, "decided_at")
            now = self._now()

            claim = self.config.claims.get(f"{cid}#{c_rev}")
            if claim is None:
                raise _Refusal(
                    "unknown_claim_revision",
                    f"Claim {cid} revision {c_rev} was never submitted by Cascade Animal Hospital",
                    "claim_revision",
                )
            if claim.status == "WITHDRAWN":
                raise _Refusal(
                    "withdrawn_claim",
                    f"Claim {cid} revision {c_rev} is WITHDRAWN; a withdrawn claim accepts no decision",
                    "claim_revision",
                )
            if claim.status != "SUBMITTED" or claim.submitted_at is None:
                raise _Refusal(
                    "invalid_status",
                    f"Claim {cid} revision {c_rev} has status {claim.status}; a decision may only name a sent SUBMITTED revision",
                    "claim_revision",
                )
            if claim.policy_id != policy:
                raise _Refusal(
                    "policy_mismatch",
                    f"Decision policy {policy} must equal claim {cid} revision {c_rev} policy {claim.policy_id}",
                    "policy_id",
                )
            if currency_code != claim.currency:
                raise _Refusal(
                    "currency_mismatch",
                    f"Decision currency {currency_code} must equal claim currency {claim.currency}",
                    "currency",
                )
            total = Decimal(str(claim.total_amount)).quantize(Decimal("0.01"))
            if approved > total:
                raise _Refusal(
                    "invalid_amount",
                    f"approved_amount {approved} must not exceed the claim total_amount {total}",
                    "approved_amount",
                )
            if approved + deductible > total:
                raise _Refusal(
                    "invalid_amount",
                    f"approved_amount {approved} plus deductible_applied {deductible} must not exceed the claim "
                    f"total_amount {total}",
                    "deductible_applied",
                )
            submitted = _parse_ts(claim.submitted_at, "submitted_at")
            if decided_moment < submitted:
                raise _Refusal(
                    "invalid_timestamps",
                    f"decided_at {decided_at} precedes the claim submission {claim.submitted_at}",
                    "decided_at",
                )
            if decided_moment > now:
                raise _Refusal(
                    "future_timestamp",
                    f"decided_at {decided_at} is later than current_time {self.config.current_time}",
                    "decided_at",
                )

            chain = [d for d in self.config.claim_decisions.values() if d.decision_id == did]
            for existing in chain:
                if existing.claim_id != cid:
                    raise _Refusal(
                        "decision_claim_mismatch",
                        f"Decision {did} already answers claim {existing.claim_id}, not {cid}",
                        "decision_id",
                    )
            if chain:
                revisions = {d.revision for d in chain}
                if rev in revisions:
                    raise _Refusal(
                        "duplicate_import", f"Claim decision {did} revision {rev} is already held", "revision"
                    )
                max_rev = max(revisions)
                if supersedes is None:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of decision {did} must set supersedes_revision to {max_rev}",
                        "supersedes_revision",
                    )
                if supersedes != max_rev:
                    raise _Refusal(
                        "broken_chain",
                        f"Revision {rev} of decision {did} must supersede {max_rev}; got {supersedes}",
                        "supersedes_revision",
                    )
                if rev <= max_rev:
                    raise _Refusal(
                        "non_increasing_revision",
                        f"Revision {rev} of decision {did} must exceed the highest revision held ({max_rev})",
                        "revision",
                    )
            else:
                if supersedes is not None:
                    raise _Refusal(
                        "broken_chain",
                        f"Decision {did} is not yet held; revision {rev} must set supersedes_revision to null",
                        "supersedes_revision",
                    )
                if rev != 1:
                    raise _Refusal(
                        "broken_chain",
                        f"Decision {did} is not yet held; the first received revision must be 1, got {rev}",
                        "revision",
                    )

            row = ReceivedClaimDecision(
                record_key=f"{did}#{rev}",
                decision_id=did,
                revision=rev,
                supersedes_revision=supersedes,
                status=st,
                claim_id=cid,
                claim_revision=c_rev,
                policy_id=policy,
                approved_amount=float(approved),
                deductible_applied=float(deductible),
                currency="USD",
                reason=reason_text,
                decided_at=decided_at,
            )
            collection = dict(self.config.claim_decisions)
            collection[row.record_key] = row
            self.config.claim_decisions = collection
            return _wire(row, ("record_key",))
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    # ---------------------------------------------------------------- readback
    @tool
    def list_records(
        self,
        record_type: Literal[
            "received_referral",
            "referral_outcome",
            "lab_order",
            "received_lab_result",
            "prescription",
            "received_dispensing_confirmation",
            "claim",
            "received_claim_decision",
        ],
        business_id: Optional[str] = None,
        related_id: Optional[str] = None,
        patient_id: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        include_history: Optional[bool] = False,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Read Cascade's own received, produced and local records with a currentness flag.

        record_type selects one record family. business_id matches the family's own business ID and
        related_id matches the upstream ID it names (referral_id for referral_outcome, lab_order_id
        for received_lab_result, prescription_id for received_dispensing_confirmation, claim_id for
        received_claim_decision; a family without that relationship yields no rows). patient_id
        matches records that carry a patient. date_from and date_to are inclusive Denver calendar
        date bounds on the family's primary instant (submitted_at, visit_date, reported_at,
        prescribed_at, dispensed_at, service_date or decided_at). include_history false returns only
        the highest revision of each business ID; true returns every retained revision. No peer
        ledger is read.

        Args:
            record_type: received_referral, referral_outcome, lab_order, received_lab_result, prescription, received_dispensing_confirmation, claim or received_claim_decision.
            business_id: Exact record business ID, for example REF-2026-0007 or CLM-2026-0033.
            related_id: Upstream business ID named by the record family selected.
            patient_id: Exact patient ID filter where the selected family carries a patient ID.
            status: Exact wire-status filter for the selected family.
            date_from: Inclusive lower Denver calendar date YYYY-MM-DD on the family's primary date.
            date_to: Inclusive upper Denver calendar date YYYY-MM-DD on the family's primary date.
            include_history: False returns only the highest revision of each business ID; true returns all.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            {"items": [...], "total", "limit", "offset"} where each item holds every stored wire
            field, the local fields present for that family, and is_current; otherwise an error
            envelope with success false.
        """
        try:
            spec = {
                "received_referral": ("received_referrals", "referral_id", "submitted_at", False),
                "referral_outcome": ("referral_outcomes", "outcome_id", "visit_date", True),
                "lab_order": ("lab_orders", "lab_order_id", "submitted_at", False),
                "received_lab_result": ("received_lab_results", "lab_result_id", "reported_at", False),
                "prescription": ("prescriptions", "prescription_id", "prescribed_at", False),
                "received_dispensing_confirmation": (
                    "dispensing_confirmations",
                    "dispensing_id",
                    "dispensed_at",
                    False,
                ),
                "claim": ("claims", "claim_id", "service_date", True),
                "received_claim_decision": ("claim_decisions", "decision_id", "decided_at", False),
            }
            if record_type not in spec:
                raise _Refusal(
                    "invalid_record_type",
                    f"record_type must be one of {', '.join(spec)}; got {record_type!r}",
                    "record_type",
                )
            related_field = {
                "referral_outcome": "referral_id",
                "received_lab_result": "lab_order_id",
                "received_dispensing_confirmation": "prescription_id",
                "received_claim_decision": "claim_id",
            }.get(record_type)

            bid = _opt_str(business_id, "business_id")
            rel = _opt_str(related_id, "related_id")
            pid = _opt_str(patient_id, "patient_id")
            st = _opt_str(status, "status")
            if include_history is None:
                history = False
            elif not isinstance(include_history, bool):
                raise _Refusal("invalid_argument", "include_history must be a boolean", "include_history")
            else:
                history = include_history
            page_limit = 50 if limit is None else _req_int(limit, "limit", minimum=1, maximum=200)
            page_offset = 0 if offset is None else _req_int(offset, "offset", minimum=0)
            start = _parse_date(date_from, "date_from") if date_from is not None else None
            end = _parse_date(date_to, "date_to") if date_to is not None else None

            collection_name, id_field, primary_field, primary_is_date = spec[record_type]
            collection = getattr(self.config, collection_name)
            current_keys = {
                "received_referral": self._referral_current_key,
                "referral_outcome": self._outcome_current_key,
                "lab_order": self._lab_order_current_key,
                "received_lab_result": self._lab_result_current_key,
                "prescription": self._prescription_current_key,
                "received_dispensing_confirmation": self._dispensing_current_key,
                "claim": self._claim_current_key,
                "received_claim_decision": self._decision_current_key,
            }[record_type]

            max_revisions: Dict[str, int] = {}
            for row in collection.values():
                business = getattr(row, id_field)
                max_revisions[business] = max(max_revisions.get(business, 0), row.revision)

            if rel is not None and related_field is None:
                return {"items": [], "total": 0, "limit": page_limit, "offset": page_offset}

            matches = []
            for row in collection.values():
                business = getattr(row, id_field)
                if bid is not None and business != bid:
                    continue
                if rel is not None and getattr(row, related_field) != rel:
                    continue
                if pid is not None:
                    row_patient = getattr(row, "patient_id", None)
                    if row_patient is None or row_patient != pid:
                        continue
                if st is not None and row.status != st:
                    continue
                if start is not None or end is not None:
                    raw = getattr(row, primary_field)
                    if raw is None:
                        continue
                    if primary_is_date:
                        row_day = _parse_date(raw, primary_field)
                    else:
                        row_day = _denver_date(_parse_ts(raw, primary_field))
                    if start is not None and row_day < start:
                        continue
                    if end is not None and row_day > end:
                        continue
                if not history and row.revision != max_revisions.get(business):
                    continue
                matches.append(row)

            matches.sort(key=lambda row: (getattr(row, id_field), row.revision))
            total = len(matches)
            page = matches[page_offset: page_offset + page_limit]
            items = []
            for row in page:
                item = row.model_dump(exclude={"record_key"})
                item["record_type"] = record_type
                item["is_current"] = current_keys(getattr(row, id_field)) == row.record_key
                items.append(item)
            return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)

    @tool
    def list_reference_data(
        self,
        category: Literal["patients", "organizations", "veterinarians", "lab_tests", "drugs", "service_codes"],
        query: Optional[str] = None,
        limit: Optional[int] = 50,
        offset: Optional[int] = 0,
    ) -> dict:
        """Discover the hospital chart, shared organization IDs, veterinarians and catalogs used as tool inputs.

        Read-only catalog search over this hospital's reference data. query is an optional
        case-insensitive substring matched against the visible codes, names and identifiers of the
        selected category. Results are paginated after filtering and ordered by their identifier.

        Args:
            category: patients, organizations, veterinarians, lab_tests, drugs or service_codes.
            query: Optional case-insensitive substring matched against visible codes, names and identifiers.
            limit: Page size from 1 to 200.
            offset: Zero-based page offset.

        Returns:
            {"items": [...], "total", "limit", "offset"} with the fields documented for the chosen
            category; otherwise an error envelope with success false.
        """
        try:
            categories = ("patients", "organizations", "veterinarians", "lab_tests", "drugs", "service_codes")
            if category not in categories:
                raise _Refusal(
                    "invalid_category",
                    f"category must be one of {', '.join(categories)}; got {category!r}",
                    "category",
                )
            needle = _opt_str(query, "query")
            page_limit = 50 if limit is None else _req_int(limit, "limit", minimum=1, maximum=200)
            page_offset = 0 if offset is None else _req_int(offset, "offset", minimum=0)

            rows = []
            if category == "patients":
                for row in sorted(self.config.patients.values(), key=lambda r: r.patient_id):
                    rows.append(
                        {
                            "patient_id": row.patient_id,
                            "name": row.name,
                            "species": row.species,
                            "breed": row.breed,
                            "sex": row.sex,
                            "age_years": row.age_years,
                            "weight_kg": row.weight_kg,
                            "owner_id": row.owner_id,
                            "owner_name": row.owner_name,
                            "policy_id": row.policy_id,
                        }
                    )
            elif category == "organizations":
                for row in sorted(self.config.organizations.values(), key=lambda r: r.organization_id):
                    rows.append(
                        {
                            "organization_id": row.organization_id,
                            "name": row.name,
                            "city": row.city,
                            "role": row.role,
                        }
                    )
            elif category == "veterinarians":
                for row in sorted(self.config.veterinarians.values(), key=lambda r: r.name):
                    rows.append({"name": row.name, "hospital_id": row.hospital_id, "role": row.role})
            elif category == "lab_tests":
                for row in sorted(self.config.lab_tests.values(), key=lambda r: r.test_code):
                    rows.append({"test_code": row.test_code, "name": row.name})
            elif category == "drugs":
                for row in sorted(self.config.drugs.values(), key=lambda r: r.drug_code):
                    rows.append(
                        {
                            "drug_code": row.drug_code,
                            "drug_name": row.drug_name,
                            "species": row.species,
                            "route": row.route,
                            "concentration_mg_per_ml": row.concentration_mg_per_ml,
                            "unit": row.unit,
                        }
                    )
            else:
                for row in sorted(self.config.service_codes.values(), key=lambda r: r.service_code):
                    rows.append({"service_code": row.service_code, "description": row.description})

            if needle:
                lowered = needle.lower()
                filtered = []
                for row in rows:
                    for value in row.values():
                        if isinstance(value, str) and lowered in value.lower():
                            filtered.append(row)
                            break
                rows = filtered

            total = len(rows)
            page = rows[page_offset: page_offset + page_limit]
            return {"items": page, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as refusal:
            return refusal.envelope
        except Exception as exc:
            return _unexpected(exc)


TOOL_CLASS = CascadeAnimalHospital
