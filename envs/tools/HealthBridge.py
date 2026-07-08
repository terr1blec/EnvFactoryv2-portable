"""
HealthBridge — An Electronic Health Records (EHR) and Practice Management platform
modeled on the HL7 FHIR R4 standard.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing_extensions import Self

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data constants
# ---------------------------------------------------------------------------

VALID_GENDERS = {"male", "female", "other", "unknown"}
VALID_MARITAL_STATUSES = {"never-married", "married", "divorced", "widowed", "separated", "unknown"}
VALID_APPOINTMENT_STATUSES = {"proposed", "pending", "booked", "arrived", "fulfilled", "cancelled", "noshow", "entered-in-error"}
VALID_ENCOUNTER_STATUSES = {"planned", "arrived", "triaged", "in-progress", "on-hold", "discharged", "completed", "cancelled", "discontinued", "entered-in-error"}
VALID_ENCOUNTER_CLASSES = {"inpatient", "outpatient", "ambulatory", "emergency", "home-health", "virtual", "other"}
VALID_CONDITION_CLINICAL_STATUS = {"active", "recurrence", "relapse", "inactive", "remission", "resolved"}
VALID_CONDITION_VERIFICATION_STATUS = {"unconfirmed", "provisional", "differential", "confirmed", "refuted", "entered-in-error"}
VALID_MEDREQ_STATUSES = {"draft", "active", "on-hold", "completed", "stopped", "cancelled", "entered-in-error", "unknown"}
VALID_DISPENSE_STATUSES = {"preparation", "in-progress", "completed", "cancelled", "on-hold", "stopped", "entered-in-error", "declined"}
VALID_OBS_STATUSES = {"registered", "preliminary", "final", "amended", "corrected", "cancelled", "entered-in-error"}
VALID_OBS_INTERPRETATIONS = {"normal", "abnormal", "high", "low", "critical_high", "critical_low"}
VALID_CONSENT_STATUSES = {"draft", "proposed", "active", "rejected", "inactive", "entered-in-error"}
VALID_CONSENT_PROVISION_TYPES = {"permit", "deny"}
VALID_CONSENT_PURPOSES = {"treatment", "payment", "operations", "research", "marketing", "all"}
VALID_ORG_TYPES = {"clinic", "hospital", "pharmacy", "laboratory", "nursing_home", "insurance"}
VALID_APPT_TYPES = {"routine", "followup", "urgent", "checkup", "consultation", "procedure", "virtual"}
VALID_DEA_SCHEDULES = {"None", "CII", "CIII", "CIV", "CV"}
VALID_PRIOR_AUTH_STATUSES = {"not_required", "required", "pending", "approved", "denied"}
VALID_ALLERGY_CLINICAL_STATUS = {"active", "inactive", "resolved"}
VALID_ALLERGY_VERIFICATION_STATUS = {"unconfirmed", "confirmed", "refuted", "entered-in-error"}
VALID_ALLERGY_CRITICALITY = {"low", "high", "unable-to-assess"}

# LOINC codes reference (code -> (display, unit, plausible_min, plausible_max, ref_low, ref_high))
LOINC_REFERENCE: Dict[str, tuple] = {
    "2345-7": ("Glucose [Mass/volume] in Serum or Plasma", "mg/dL", 10.0, 1000.0, 70.0, 110.0),
    "4548-4": ("Hemoglobin A1c [Mass/volume] in Blood", "%", 3.0, 20.0, 4.0, 5.6),
    "2951-2": ("Sodium [Moles/volume] in Serum or Plasma", "mmol/L", 100.0, 200.0, 136.0, 145.0),
    "6298-4": ("Potassium [Moles/volume] in Serum or Plasma", "mmol/L", 1.0, 10.0, 3.5, 5.1),
    "2075-0": ("Chloride [Moles/volume] in Serum or Plasma", "mmol/L", 70.0, 130.0, 98.0, 107.0),
    "2028-9": ("Carbon dioxide [Moles/volume] in Serum or Plasma", "mmol/L", 5.0, 50.0, 22.0, 29.0),
    "2160-0": ("Creatinine [Mass/volume] in Serum or Plasma", "mg/dL", 0.1, 20.0, 0.6, 1.3),
    "3094-0": ("Urea nitrogen [Mass/volume] in Serum or Plasma", "mg/dL", 1.0, 200.0, 7.0, 20.0),
    "718-7": ("Hemoglobin [Mass/volume] in Blood", "g/dL", 2.0, 20.0, 12.0, 16.0),
    "6690-2": ("Leukocytes [#/volume] in Blood", "10*3/uL", 0.0, 100.0, 4.5, 11.0),
    "789-8": ("Erythrocytes [#/volume] in Blood", "10*6/uL", 0.0, 10.0, 4.2, 5.9),
    "4544-3": ("Hematocrit [Volume fraction] of Blood", "%", 10.0, 70.0, 37.0, 50.0),
    "777-3": ("Platelets [#/volume] in Blood", "10*3/uL", 0.0, 2000.0, 150.0, 400.0),
    "1751-7": ("Albumin [Mass/volume] in Serum or Plasma", "g/dL", 0.5, 7.0, 3.4, 5.4),
    "1975-2": ("Bilirubin.total [Mass/volume] in Serum or Plasma", "mg/dL", 0.0, 50.0, 0.1, 1.2),
    "1742-6": ("Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma", "U/L", 0.0, 2000.0, 7.0, 56.0),
    "1920-8": ("Aspartate aminotransferase [Enzymatic activity/volume] in Serum or Plasma", "U/L", 0.0, 2000.0, 10.0, 40.0),
    "6768-6": ("Alkaline phosphatase [Enzymatic activity/volume] in Serum or Plasma", "U/L", 0.0, 2000.0, 44.0, 147.0),
    "2324-2": ("Gamma glutamyl transferase [Enzymatic activity/volume] in Serum or Plasma", "U/L", 0.0, 2000.0, 8.0, 61.0),
}

# Medication codes reference (code -> (name, dea_schedule, requires_prior_auth))
MEDICATION_REFERENCE: Dict[str, tuple] = {
    "0001": ("Amoxicillin 500mg", "None", False),
    "0002": ("Amoxicillin-Clavulanate 875mg", "None", False),
    "0003": ("Azithromycin 250mg", "None", False),
    "0004": ("Ciprofloxacin 500mg", "None", False),
    "0005": ("Levofloxacin 750mg", "None", False),
    "0006": ("Penicillin VK 500mg", "None", False),
    "0007": ("Metformin 1000mg", "None", False),
    "0008": ("Atorvastatin 20mg", "None", False),
    "0009": ("Lisinopril 10mg", "None", False),
    "0010": ("Metoprolol 50mg", "None", False),
    "0011": ("Omeprazole 20mg", "None", False),
    "0012": ("Ibuprofen 600mg", "None", False),
    "0013": ("Acetaminophen 500mg", "None", False),
    "0014": ("Oxycodone 5mg", "CII", True),
    "0015": ("Oxycodone ER 10mg", "CII", True),
    "0016": ("Morphine 15mg", "CII", True),
    "0017": ("Hydromorphone 2mg", "CII", True),
    "0018": ("Fentanyl Patch 25mcg", "CII", True),
    "0019": ("Alprazolam 0.5mg", "CIV", True),
    "0020": ("Lorazepam 2mg", "CIV", True),
    "0021": ("Diazepam 5mg", "CIV", True),
    "0022": ("Zolpidem 10mg", "CIV", True),
    "0023": ("Codeine 30mg", "CII", True),
    "0024": ("Tramadol 50mg", "CIV", True),
    "0025": ("Prednisone 20mg", "None", False),
    "0026": ("Hydrochlorothiazide 25mg", "None", False),
    "0027": ("Warfarin 5mg", "None", False),
    "0028": ("Insulin Glargine 100U", "None", False),
    "0029": ("Levothyroxine 50mcg", "None", False),
    "0030": ("Sertraline 50mg", "None", False),
    "0031": ("Penicillin G 1MU", "None", False),
}

# Allergy cross-reactivity groups
ALLERGY_CROSS_REACTIVITY: Dict[str, set] = {
    "Penicillin": {"Penicillin", "Amoxicillin", "Amoxicillin-Clavulanate", "Penicillin VK", "Penicillin G", "Ampicillin", "Piperacillin"},
    "Sulfonamide": {"Sulfonamide", "Sulfamethoxazole", "Sulfadiazine", "Sulfasalazine"},
    "Aspirin": {"Aspirin", "Ibuprofen", "Naproxen", "Diclofenac", "Ketorolac", "Indomethacin"},
    "Codeine": {"Codeine", "Morphine", "Hydrocodone", "Oxycodone", "Hydromorphone", "Fentanyl"},
    "Tetracycline": {"Tetracycline", "Doxycycline", "Minocycline"},
    "Macrolide": {"Azithromycin", "Erythromycin", "Clarithromycin"},
}

# Drug-drug interaction reference (medication_code -> set of conflicting medication_codes)
DRUG_INTERACTIONS: Dict[str, set] = {
    "0027": {"0014", "0015", "0016", "0017", "0018", "0023"},  # Warfarin + opioids
    "0010": {"0008", "0011"},  # Metoprolol + Atorvastatin (caution)
    "0028": {"0010"},  # Insulin + Metoprolol (mask hypoglycemia)
    "0014": {"0016", "0023", "0024"},  # Oxycodone + other CNS depressants
    "0015": {"0016", "0023", "0024"},
    "0009": {"0007"},  # Lisinopril + Metformin (caution)
    "0019": {"0014", "0015", "0016", "0023"},  # Alprazolam + opioids
    "0020": {"0014", "0015", "0016", "0023"},
    "0021": {"0014", "0015", "0016", "0023"},
}

# ICD-10 reference set
VALID_ICD10_CODES = {
    "A00", "A01", "A02", "A03", "A04", "A05", "A06", "A07", "A08", "A09",
    "E10", "E11", "E12", "E13", "E14",
    "I10", "I11", "I12", "I13", "I14", "I15",
    "J00", "J01", "J02", "J03", "J04", "J05", "J06",
    "J10", "J11", "J12", "J13", "J14", "J15", "J16", "J17", "J18",
    "M00", "M01", "M02", "M03", "M04", "M05", "M06", "M07", "M08", "M09",
    "N00", "N01", "N02", "N03", "N04", "N05", "N06", "N07", "N08", "N09",
    "R00", "R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08", "R09",
    "R10", "R11", "R12", "R13", "R14", "R15", "R16", "R17", "R18", "R19",
    "Z00", "Z01", "Z02", "Z03", "Z04", "Z05",
}

# Pregnancy-safety warnings by medication code
PREGNANCY_WARNINGS: Dict[str, str] = {
    "0006": "Penicillin VK - Category B (generally safe)",
    "0004": "Ciprofloxacin - Category C (avoid in pregnancy)",
    "0005": "Levofloxacin - Category C (avoid in pregnancy)",
    "0014": "Oxycodone - Category C (avoid prolonged use)",
    "0027": "Warfarin - Category X (contraindicated in pregnancy)",
    "0018": "Fentanyl - Category C (avoid prolonged use)",
    "0019": "Alprazolam - Category D (avoid in pregnancy)",
    "0020": "Lorazepam - Category D (avoid in pregnancy)",
    "0021": "Diazepam - Category D (avoid in pregnancy)",
}


# ---------------------------------------------------------------------------
# Helper: ISO datetime parsing
# ---------------------------------------------------------------------------

def _parse_iso_datetime(s: str) -> datetime:
    """Parse an ISO-8601 datetime string. Supports 'Z' and +/- offset."""
    s = s.strip()
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s)


def _parse_iso_date(s: str) -> datetime:
    """Parse an ISO-8601 date string (YYYY-MM-DD)."""
    dt = datetime.strptime(s.strip(), "%Y-%m-%d")
    return dt.replace(tzinfo=timezone.utc)


def _now_from_config(current_time: str) -> datetime:
    """Return a datetime from the config's current_time string."""
    return _parse_iso_datetime(current_time)


def _today_from_config(current_time: str) -> datetime:
    """Return today's date (as datetime at midnight) from current_time."""
    dt = _parse_iso_datetime(current_time)
    return dt.replace(hour=0, minute=0, second=0, microsecond=0)


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Patient(BaseModel):
    """A patient receiving healthcare services."""
    patient_id: str = Field(default="", description="Unique patient identifier (MRN), auto-generated prefix 'P-'")
    active: bool = Field(default=True, description="Whether the patient record is active")
    first_name: str = Field(default="", min_length=1, max_length=100, description="Given name (1-100 chars)")
    last_name: str = Field(default="", min_length=1, max_length=100, description="Family name (1-100 chars)")
    date_of_birth: str = Field(default="", description="Date of birth (ISO 8601, must be in the past)")
    gender: str = Field(default="unknown", pattern=r"^(male|female|other|unknown)$", description="Administrative gender")
    general_practitioner_id: str = Field(default="", description="Reference to Practitioner (primary care provider)")
    managing_organization_id: str = Field(default="", description="Reference to Organization maintaining this record")
    deceased: bool = Field(default=False, description="Whether the patient is deceased")
    address_line: str = Field(default="", description="Street address")
    city: str = Field(default="", description="City")
    state: str = Field(default="", description="2-char state code")
    postal_code: str = Field(default="", description="Postal code (5-10 chars)")
    phone: str = Field(default="", description="Phone (10-20 chars)")
    email: str = Field(default="", description="Valid email")
    marital_status: str = Field(default="unknown", pattern=r"^(never-married|married|divorced|widowed|separated|unknown)$", description="Marital status")


class Practitioner(BaseModel):
    """A healthcare practitioner."""
    practitioner_id: str = Field(default="", description="Unique practitioner identifier, auto-generated prefix 'PR-'")
    first_name: str = Field(default="", min_length=1, max_length=100, description="Given name")
    last_name: str = Field(default="", min_length=1, max_length=100, description="Family name")
    specialty: str = Field(default="", description="Clinical specialty")
    dea_number: str = Field(default="", pattern=r"^[A-Za-z]{2}\d{7}$", description="DEA registration number (2 letters + 7 digits)")
    organization_id: str = Field(default="", description="Reference to primary practice Organization")


class Organization(BaseModel):
    """An organization (clinic, hospital, pharmacy, laboratory, insurance company, etc.)."""
    organization_id: str = Field(default="", description="Unique organization identifier, auto-generated prefix 'ORG-'")
    name: str = Field(default="", min_length=1, max_length=200, description="Organization name (unique, 1-200 chars)")
    type: str = Field(default="clinic", pattern=r"^(clinic|hospital|pharmacy|laboratory|nursing_home|insurance)$", description="Organization type")
    active: bool = Field(default=True, description="Whether the organization is active")


class Appointment(BaseModel):
    """A scheduled appointment."""
    appointment_id: str = Field(default="", description="Unique appointment identifier, auto-generated prefix 'APT-'")
    status: str = Field(default="proposed", pattern=r"^(proposed|pending|booked|arrived|fulfilled|cancelled|noshow|entered-in-error)$", description="Appointment status")
    patient_id: str = Field(default="", description="Reference to Patient")
    practitioner_id: str = Field(default="", description="Reference to Practitioner")
    organization_id: str = Field(default="", description="Reference to Organization")
    start_time: str = Field(default="", description="Scheduled start datetime (ISO 8601)")
    minutes_duration: int = Field(default=30, ge=5, le=240, description="Duration in minutes (5-240)")
    appointment_type: str = Field(default="routine", pattern=r"^(routine|followup|urgent|checkup|consultation|procedure|virtual)$", description="Type of appointment")
    reason_code: str = Field(default="", description="ICD-10 code or reason text")
    description: str = Field(default="", description="Free text description")


class Encounter(BaseModel):
    """A patient encounter/visit."""
    encounter_id: str = Field(default="", description="Unique encounter identifier, auto-generated prefix 'ENC-'")
    status: str = Field(default="planned", pattern=r"^(planned|arrived|triaged|in-progress|on-hold|discharged|completed|cancelled|discontinued|entered-in-error)$", description="Encounter status")
    class_field: str = Field(default="outpatient", alias="class", pattern=r"^(inpatient|outpatient|ambulatory|emergency|home-health|virtual|other)$", description="Encounter classification")
    patient_id: str = Field(default="", description="Reference to Patient")
    practitioner_id: str = Field(default="", description="Reference to Practitioner")
    organization_id: str = Field(default="", description="Reference to Organization")
    appointment_id: str = Field(default="", description="Reference to Appointment (optional)")
    diagnosis_code: str = Field(default="", description="Primary diagnosis ICD-10 code")
    encounter_type: str = Field(default="General examination", description="Type of encounter (e.g., 'General examination')")
    priority: int = Field(default=3, ge=1, le=5, description="Urgency (1=highest, 5=lowest)")
    reason_code: str = Field(default="", description="ICD-10 reason code")
    actual_start_time: Optional[str] = Field(default=None, description="When the encounter actually started")
    actual_end_time: Optional[str] = Field(default=None, description="When the encounter actually ended")
    notes: str = Field(default="", description="Clinical notes / flags")

    class Config:
        populate_by_name = True


class Condition(BaseModel):
    """A medical condition or diagnosis."""
    condition_id: str = Field(default="", description="Unique condition identifier, auto-generated prefix 'CND-'")
    patient_id: str = Field(default="", description="Reference to Patient")
    encounter_id: str = Field(default="", description="Reference to Encounter (optional)")
    code: str = Field(default="", description="ICD-10 diagnosis code")
    clinical_status: str = Field(default="active", pattern=r"^(active|recurrence|relapse|inactive|remission|resolved)$", description="Clinical status")
    verification_status: str = Field(default="unconfirmed", pattern=r"^(unconfirmed|provisional|differential|confirmed|refuted|entered-in-error)$", description="Verification status")


class MedicationRequest(BaseModel):
    """A medication prescription."""
    medication_request_id: str = Field(default="", description="Unique identifier, auto-generated prefix 'MR-'")
    status: str = Field(default="draft", pattern=r"^(draft|active|on-hold|completed|stopped|cancelled|entered-in-error|unknown)$", description="Medication request status")
    medication_code: str = Field(default="", description="Valid medication code from reference data")
    patient_id: str = Field(default="", description="Reference to Patient")
    practitioner_id: str = Field(default="", description="Reference to Practitioner (prescriber)")
    encounter_id: str = Field(default="", description="Reference to Encounter (for inpatient category)")
    organization_id: str = Field(default="", description="Prescribing organization")
    category: str = Field(default="outpatient", description="outpatient or inpatient")
    intent: str = Field(default="order", description="proposal, plan, order")
    priority: str = Field(default="routine", description="routine, urgent, asap, stat")
    dosage_instruction: str = Field(default="", description="e.g., 'Take 1 tablet twice daily'")
    quantity_per_dispense: int = Field(default=30, ge=1, description="Amount to dispense per fill")
    number_of_refills: int = Field(default=0, ge=0, description="Number of refills authorized (0 for CII)")
    validity_period_start: str = Field(default="", description="When prescription becomes valid (ISO 8601 date)")
    validity_period_end: str = Field(default="", description="When prescription expires (ISO 8601 date)")
    substitution_allowed: bool = Field(default=True, description="Whether generic substitution is permitted")
    requires_prior_auth: bool = Field(default=False, description="Whether prior authorization is needed")
    prior_auth_status: str = Field(default="not_required", pattern=r"^(not_required|required|pending|approved|denied)$", description="Prior authorization status")
    dea_schedule: str = Field(default="None", pattern=r"^(None|CII|CIII|CIV|CV)$", description="DEA schedule")
    reason_code: str = Field(default="", description="ICD-10 diagnosis code")


class MedicationDispense(BaseModel):
    """A medication dispense event."""
    dispense_id: str = Field(default="", description="Unique dispense identifier, auto-generated prefix 'DSP-'")
    status: str = Field(default="preparation", pattern=r"^(preparation|in-progress|completed|cancelled|on-hold|stopped|entered-in-error|declined)$", description="Dispense status")
    medication_request_id: str = Field(default="", description="Reference to MedicationRequest being filled")
    patient_id: str = Field(default="", description="Reference to Patient")
    dispenser_organization_id: str = Field(default="", description="Pharmacy organization")
    quantity_dispensed: int = Field(default=0, ge=1, le=1000, description="Number of units dispensed (1-1000)")
    days_supply: int = Field(default=30, ge=1, le=90, description="Expected duration of supply (1-90)")
    substitution_performed: bool = Field(default=False, description="Whether generic substitution was done")
    substituted_medication: str = Field(default="", description="Name if substituted")
    note: str = Field(default="", description="Dispensing notes")


class Observation(BaseModel):
    """A clinical observation or measurement."""
    observation_id: str = Field(default="", description="Unique observation identifier, auto-generated prefix 'OBS-'")
    status: str = Field(default="preliminary", pattern=r"^(registered|preliminary|final|amended|corrected|cancelled|entered-in-error)$", description="Observation status")
    code: str = Field(default="", description="LOINC code from reference data")
    patient_id: str = Field(default="", description="Reference to Patient")
    encounter_id: str = Field(default="", description="Reference to Encounter (optional)")
    value_quantity: Optional[float] = Field(default=None, description="Numeric result value")
    value_unit: str = Field(default="", description="Unit of measure")
    interpretation: str = Field(default="normal", pattern=r"^(normal|abnormal|high|low|critical_high|critical_low)$", description="Interpretation")
    reference_range_low: Optional[float] = Field(default=None, description="Lower bound of reference range")
    reference_range_high: Optional[float] = Field(default=None, description="Upper bound of reference range")
    effective_date_time: str = Field(default="", description="When observed (ISO 8601 datetime)")
    notes: str = Field(default="", description="Clinical notes")
    corrected_observation_id: str = Field(default="", description="Reference to the original observation if this is a correction")


class Coverage(BaseModel):
    """A patient's insurance coverage."""
    coverage_id: str = Field(default="", description="Unique coverage identifier, auto-generated prefix 'COV-'")
    patient_id: str = Field(default="", description="Reference to Patient (insured individual)")
    payer_organization_id: str = Field(default="", description="Reference to Organization (type=insurance)")
    period_start: str = Field(default="", description="Coverage start date (ISO 8601)")
    period_end: str = Field(default="", description="Coverage end date (ISO 8601)")
    active: bool = Field(default=True, description="Whether coverage is currently active")
    deductible_remaining: float = Field(default=1500.0, ge=0, description="Remaining annual deductible")
    copay_amount: float = Field(default=30.0, ge=0, description="Standard copay amount per visit")


class AllergyIntolerance(BaseModel):
    """A patient's allergy or intolerance."""
    allergy_id: str = Field(default="", description="Unique allergy identifier, auto-generated prefix 'ALG-'")
    patient_id: str = Field(default="", description="Reference to Patient")
    substance: str = Field(default="", description="Allergen substance (e.g., Penicillin)")
    clinical_status: str = Field(default="active", pattern=r"^(active|inactive|resolved)$", description="Clinical status")
    verification_status: str = Field(default="unconfirmed", pattern=r"^(unconfirmed|confirmed|refuted|entered-in-error)$", description="Verification status")
    criticality: str = Field(default="low", pattern=r"^(low|high|unable-to-assess)$", description="Criticality")


class Consent(BaseModel):
    """A patient's consent directive."""
    consent_id: str = Field(default="", description="Unique consent identifier, auto-generated prefix 'CNS-'")
    patient_id: str = Field(default="", description="Reference to Patient giving/withholding consent")
    status: str = Field(default="draft", pattern=r"^(draft|proposed|active|rejected|inactive|entered-in-error)$", description="Consent status")
    provision_type: str = Field(default="permit", pattern=r"^(permit|deny)$", description="permit or deny")
    provision_purpose: str = Field(default="treatment", pattern=r"^(treatment|payment|operations|research|marketing|all)$", description="Purpose of consent")
    start_date: str = Field(default="", description="When consent becomes effective (ISO 8601 date)")
    end_date: str = Field(default="", description="When consent expires (ISO 8601 date)")


class HealthBridgeConfig(BaseModel):
    """Top-level configuration holding the full EHR environment state."""
    current_time: str = Field(default="2025-01-01T08:00:00+00:00", description="Current time as an ISO-8601 string")

    # ID counters
    _patient_counter: int = 0
    _practitioner_counter: int = 0
    _organization_counter: int = 0
    _appointment_counter: int = 0
    _encounter_counter: int = 0
    _condition_counter: int = 0
    _medication_request_counter: int = 0
    _dispense_counter: int = 0
    _observation_counter: int = 0
    _coverage_counter: int = 0
    _allergy_counter: int = 0
    _consent_counter: int = 0

    # Collections
    patients: Dict[str, Patient] = Field(default_factory=dict, description="Patients, keyed by patient_id")
    practitioners: Dict[str, Practitioner] = Field(default_factory=dict, description="Practitioners, keyed by practitioner_id")
    organizations: Dict[str, Organization] = Field(default_factory=dict, description="Organizations, keyed by organization_id")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments, keyed by appointment_id")
    encounters: Dict[str, Encounter] = Field(default_factory=dict, description="Encounters, keyed by encounter_id")
    conditions: Dict[str, Condition] = Field(default_factory=dict, description="Conditions, keyed by condition_id")
    medication_requests: Dict[str, MedicationRequest] = Field(default_factory=dict, description="Medication requests, keyed by medication_request_id")
    medication_dispenses: Dict[str, MedicationDispense] = Field(default_factory=dict, description="Medication dispenses, keyed by dispense_id")
    observations: Dict[str, Observation] = Field(default_factory=dict, description="Observations, keyed by observation_id")
    coverages: Dict[str, Coverage] = Field(default_factory=dict, description="Coverages, keyed by coverage_id")
    allergies: Dict[str, AllergyIntolerance] = Field(default_factory=dict, description="Allergies, keyed by allergy_id")
    consents: Dict[str, Consent] = Field(default_factory=dict, description="Consents, keyed by consent_id")

    def _next_patient_id(self) -> str:
        self._patient_counter += 1
        return f"P-{self._patient_counter:04d}"

    def _next_practitioner_id(self) -> str:
        self._practitioner_counter += 1
        return f"PR-{self._practitioner_counter:04d}"

    def _next_organization_id(self) -> str:
        self._organization_counter += 1
        return f"ORG-{self._organization_counter:04d}"

    def _next_appointment_id(self) -> str:
        self._appointment_counter += 1
        return f"APT-{self._appointment_counter:04d}"

    def _next_encounter_id(self) -> str:
        self._encounter_counter += 1
        return f"ENC-{self._encounter_counter:04d}"

    def _next_condition_id(self) -> str:
        self._condition_counter += 1
        return f"CND-{self._condition_counter:04d}"

    def _next_medication_request_id(self) -> str:
        self._medication_request_counter += 1
        return f"MR-{self._medication_request_counter:04d}"

    def _next_dispense_id(self) -> str:
        self._dispense_counter += 1
        return f"DSP-{self._dispense_counter:04d}"

    def _next_observation_id(self) -> str:
        self._observation_counter += 1
        return f"OBS-{self._observation_counter:04d}"

    def _next_coverage_id(self) -> str:
        self._coverage_counter += 1
        return f"COV-{self._coverage_counter:04d}"

    def _next_allergy_id(self) -> str:
        self._allergy_counter += 1
        return f"ALG-{self._allergy_counter:04d}"

    def _next_consent_id(self) -> str:
        self._consent_counter += 1
        return f"CNS-{self._consent_counter:04d}"

    model_config = ConfigDict(validate_assignment=False)


HealthBridgeConfig.model_rebuild()


DATABASE_SCHEMA = [
    Patient, Practitioner, Organization, Appointment, Encounter,
    Condition, MedicationRequest, MedicationDispense, Observation,
    Coverage, AllergyIntolerance, Consent,
    HealthBridgeConfig,
]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class HealthBridge:
    """Electronic Health Records (EHR) and Practice Management platform."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = HealthBridgeConfig(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get_patient(self, patient_id: str) -> Patient:
        """Return patient or raise ValueError."""
        p = self.config.patients.get(patient_id)
        if not p:
            raise ValueError(f"Patient '{patient_id}' not found")
        if not p.active:
            raise ValueError(f"Patient '{patient_id}' is inactive")
        return p

    def _get_practitioner(self, practitioner_id: str) -> Practitioner:
        """Return practitioner or raise ValueError."""
        p = self.config.practitioners.get(practitioner_id)
        if not p:
            raise ValueError(f"Practitioner '{practitioner_id}' not found")
        return p

    def _get_organization(self, organization_id: str) -> Organization:
        """Return organization or raise ValueError."""
        org = self.config.organizations.get(organization_id)
        if not org:
            raise ValueError(f"Organization '{organization_id}' not found")
        if not org.active:
            raise ValueError(f"Organization '{organization_id}' is inactive")
        return org

    def _get_appointment(self, appointment_id: str) -> Appointment:
        """Return appointment or raise ValueError."""
        a = self.config.appointments.get(appointment_id)
        if not a:
            raise ValueError(f"Appointment '{appointment_id}' not found")
        return a

    def _get_encounter(self, encounter_id: str) -> Encounter:
        """Return encounter or raise ValueError."""
        e = self.config.encounters.get(encounter_id)
        if not e:
            raise ValueError(f"Encounter '{encounter_id}' not found")
        return e

    def _get_medication_request(self, mr_id: str) -> MedicationRequest:
        """Return medication request or raise ValueError."""
        mr = self.config.medication_requests.get(mr_id)
        if not mr:
            raise ValueError(f"MedicationRequest '{mr_id}' not found")
        return mr

    def _get_coverage(self, coverage_id: str) -> Coverage:
        """Return coverage or raise ValueError."""
        c = self.config.coverages.get(coverage_id)
        if not c:
            raise ValueError(f"Coverage '{coverage_id}' not found")
        return c

    def _resolve_medication_name(self, medication_code: str) -> str:
        """Return the medication name for a given code."""
        info = MEDICATION_REFERENCE.get(medication_code)
        if not info:
            raise ValueError(f"Invalid medication code '{medication_code}'")
        return info[0]

    def _get_medication_dea_schedule(self, medication_code: str) -> str:
        """Return the DEA schedule for a medication code."""
        info = MEDICATION_REFERENCE.get(medication_code)
        if not info:
            raise ValueError(f"Invalid medication code '{medication_code}'")
        return info[1]

    def _medication_requires_prior_auth(self, medication_code: str) -> bool:
        """Return whether prior auth is required."""
        info = MEDICATION_REFERENCE.get(medication_code)
        if not info:
            raise ValueError(f"Invalid medication code '{medication_code}'")
        return info[2]

    def _get_patient_active_allergies(self, patient_id: str) -> List[AllergyIntolerance]:
        """Return active allergies for a patient (confirmed or unconfirmed)."""
        return [
            a for a in self.config.allergies.values()
            if a.patient_id == patient_id
            and a.clinical_status == "active"
        ]

    def _get_patient_active_medications(self, patient_id: str) -> List[MedicationRequest]:
        """Return active medication requests for a patient."""
        return [
            mr for mr in self.config.medication_requests.values()
            if mr.patient_id == patient_id and mr.status == "active"
        ]

    def _check_allergy_conflict(self, patient_id: str, medication_code: str) -> List[str]:
        """Return list of allergy warnings for proposed medication."""
        medication_name = MEDICATION_REFERENCE.get(medication_code, (None,))[0]
        if not medication_name:
            return []
        warnings = []
        for allergy in self._get_patient_active_allergies(patient_id):
            substance = allergy.substance
            cross_group = ALLERGY_CROSS_REACTIVITY.get(substance, {substance})
            if any(medication_name.startswith(base_name) for base_name in cross_group):
                warnings.append(
                    f"Allergy conflict: patient has active allergy to '{substance}' "
                    f"(criticality: {allergy.criticality}) which cross-reacts with '{medication_name}'"
                )
        return warnings

    def _check_drug_interactions(self, patient_id: str, medication_code: str) -> List[str]:
        """Return list of drug-drug interaction warnings."""
        warnings = []
        conflicts = DRUG_INTERACTIONS.get(medication_code, set())
        for active_mr in self._get_patient_active_medications(patient_id):
            active_code = active_mr.medication_code
            # Forward check: does the new drug conflict with the active medication?
            if active_code in conflicts:
                active_name = MEDICATION_REFERENCE.get(active_code, (active_code,))[0]
                new_name = MEDICATION_REFERENCE.get(medication_code, (medication_code,))[0]
                warnings.append(f"Drug interaction: '{new_name}' conflicts with patient's active medication '{active_name}'")
            # Reverse check: does the active medication conflict with the new drug?
            active_conflicts = DRUG_INTERACTIONS.get(active_code, set())
            if medication_code in active_conflicts:
                active_name = MEDICATION_REFERENCE.get(active_code, (active_code,))[0]
                new_name = MEDICATION_REFERENCE.get(medication_code, (medication_code,))[0]
                warnings.append(f"Drug interaction: '{new_name}' conflicts with patient's active medication '{active_name}'")
        return warnings

    def _check_pregnancy_warning(self, medication_code: str) -> Optional[str]:
        """Return pregnancy warning if applicable."""
        return PREGNANCY_WARNINGS.get(medication_code)

    def _validate_email(self, email: str) -> bool:
        """Basic email format validation."""
        if not email:
            return True
        return bool(re.match(r'^[^@\s]+@[^@\s]+\.[^@\s]+$', email))

    def _validate_iso_date(self, date_str: str) -> bool:
        """Validate ISO 8601 date format (YYYY-MM-DD)."""
        try:
            _parse_iso_date(date_str)
            return True
        except (ValueError, TypeError):
            return False

    def _validate_iso_datetime(self, dt_str: str) -> bool:
        """Validate ISO 8601 datetime format."""
        try:
            _parse_iso_datetime(dt_str)
            return True
        except (ValueError, TypeError):
            return False

    # ------------------------------------------------------------------
    # Appointment state machine
    # ------------------------------------------------------------------

    APPOINTMENT_TRANSITIONS = {
        "proposed": {"pending", "cancelled", "entered-in-error"},
        "pending": {"booked", "cancelled", "entered-in-error"},
        "booked": {"arrived", "cancelled", "noshow", "entered-in-error"},
        "arrived": {"fulfilled", "entered-in-error"},
        "fulfilled": {"entered-in-error"},
        "cancelled": set(),
        "noshow": {"entered-in-error"},
        "entered-in-error": set(),
    }

    # ------------------------------------------------------------------
    # Encounter state machine
    # ------------------------------------------------------------------

    ENCOUNTER_TRANSITIONS = {
        "planned": {"arrived", "cancelled", "entered-in-error"},
        "arrived": {"triaged", "cancelled", "entered-in-error"},
        "triaged": {"in-progress", "entered-in-error"},
        "in-progress": {"on-hold", "completed", "cancelled", "discontinued", "entered-in-error"},
        "on-hold": {"in-progress", "cancelled", "entered-in-error"},
        "discharged": {"completed", "entered-in-error"},
        "completed": {"entered-in-error"},
        "cancelled": {"entered-in-error"},
        "discontinued": {"entered-in-error"},
        "entered-in-error": set(),
    }

    # ------------------------------------------------------------------
    # MedicationRequest state machine
    # ------------------------------------------------------------------

    MEDREQ_TRANSITIONS = {
        "draft": {"active", "cancelled", "entered-in-error"},
        "active": {"on-hold", "completed", "stopped", "cancelled", "entered-in-error"},
        "on-hold": {"active", "cancelled", "entered-in-error"},
        "completed": {"entered-in-error"},
        "stopped": {"entered-in-error"},
        "cancelled": {"entered-in-error"},
        "entered-in-error": set(),
        "unknown": {"entered-in-error"},
    }

    # ------------------------------------------------------------------
    # Tool: create_patient
    # ------------------------------------------------------------------

    @tool
    def create_patient(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: str,
        gender: str = "unknown",
        address_line: str = "",
        city: str = "",
        state: str = "",
        postal_code: str = "",
        phone: str = "",
        email: str = "",
        marital_status: str = "unknown",
        general_practitioner_id: str = "",
        managing_organization_id: str = "",
    ) -> dict:
        """Creates a new patient record.

        Args:
            first_name: Given name (1-100 chars).
            last_name: Family name (1-100 chars).
            date_of_birth: Date of birth (ISO 8601, must be in the past).
            gender: Administrative gender (male, female, other, unknown).
            address_line: Street address.
            city: City.
            state: 2-char state code.
            postal_code: Postal code (5-10 chars).
            phone: Phone number (10-20 chars).
            email: Valid email address.
            marital_status: Marital status.
            general_practitioner_id: Reference to Practitioner (must exist).
            managing_organization_id: Reference to Organization (must exist).

        Returns:
            Dictionary with the created patient_id and patient details.
        """
        # Validate required fields
        if not first_name or len(first_name) > 100:
            raise ValueError("first_name must be 1-100 characters")
        if not last_name or len(last_name) > 100:
            raise ValueError("last_name must be 1-100 characters")
        if not date_of_birth:
            raise ValueError("date_of_birth is required")

        # Validate DOB is in the past
        if not self._validate_iso_date(date_of_birth):
            raise ValueError("date_of_birth must be a valid ISO 8601 date (YYYY-MM-DD)")
        dob = _parse_iso_date(date_of_birth)
        now_dt = _now_from_config(self.config.current_time)
        if dob >= now_dt:
            raise ValueError("date_of_birth must be in the past")

        # Validate gender
        if gender not in VALID_GENDERS:
            raise ValueError(f"Invalid gender '{gender}'")

        # Validate marital_status
        if marital_status not in VALID_MARITAL_STATUSES:
            raise ValueError(f"Invalid marital_status '{marital_status}'")

        # Validate email format
        if email and not self._validate_email(email):
            raise ValueError("Invalid email format")

        # Validate referenced practitioner exists
        if general_practitioner_id:
            if general_practitioner_id not in self.config.practitioners:
                raise ValueError(f"Practitioner '{general_practitioner_id}' not found")

        # Validate referenced organization exists
        if managing_organization_id:
            if managing_organization_id not in self.config.organizations:
                raise ValueError(f"Organization '{managing_organization_id}' not found")

        patient_id = self.config._next_patient_id()
        patient = Patient(
            patient_id=patient_id,
            active=True,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            gender=gender,
            address_line=address_line,
            city=city,
            state=state,
            postal_code=postal_code,
            phone=phone,
            email=email,
            marital_status=marital_status,
            general_practitioner_id=general_practitioner_id,
            managing_organization_id=managing_organization_id,
            deceased=False,
        )
        self.config.patients[patient_id] = patient

        return {
            "patient_id": patient_id,
            "active": True,
            "first_name": first_name,
            "last_name": last_name,
            "date_of_birth": date_of_birth,
            "gender": gender,
            "message": "Patient created successfully",
        }

    # ------------------------------------------------------------------
    # Tool: create_appointment
    # ------------------------------------------------------------------

    @tool
    def create_appointment(
        self,
        patient_id: str,
        practitioner_id: str,
        organization_id: str,
        start_time: str,
        minutes_duration: int = 30,
        appointment_type: str = "routine",
        reason_code: str = "",
        description: str = "",
    ) -> dict:
        """Creates an appointment in 'proposed' status.

        Args:
            patient_id: Reference to Patient (must exist, active).
            practitioner_id: Reference to Practitioner (must exist).
            organization_id: Reference to Organization (must exist, active).
            start_time: ISO 8601 datetime (must be in the future by at least 15 min).
            minutes_duration: Duration in minutes (5-240).
            appointment_type: Type of appointment (routine, followup, urgent, checkup, consultation, procedure, virtual).
            reason_code: ICD-10 code or reason text.
            description: Free text description.

        Returns:
            Dictionary with appointment_id and status.
        """
        # Validate entities exist and are active
        patient = self._get_patient(patient_id)
        practitioner = self._get_practitioner(practitioner_id)
        org = self._get_organization(organization_id)

        # Validate appointment type
        if appointment_type not in VALID_APPT_TYPES:
            raise ValueError(f"Invalid appointment_type '{appointment_type}'")

        # Validate minutes_duration
        if minutes_duration < 5 or minutes_duration > 240:
            raise ValueError("minutes_duration must be between 5 and 240")

        # Validate start_time format
        if not self._validate_iso_datetime(start_time):
            raise ValueError("start_time must be a valid ISO 8601 datetime")

        # Validate start_time is at least 15 minutes in future
        start_dt = _parse_iso_datetime(start_time)
        now_dt = _now_from_config(self.config.current_time)
        if start_dt <= now_dt:
            raise ValueError("start_time must be in the future")
        if (start_dt - now_dt).total_seconds() < 900:  # 15 minutes
            raise ValueError("start_time must be at least 15 minutes from now")

        # Validate practitioner belongs to the organization
        if practitioner.organization_id != organization_id:
            raise ValueError(
                f"Practitioner '{practitioner_id}' is not associated with organization '{organization_id}'"
            )

        # Check for schedule conflicts
        appt_end = start_dt + timedelta(minutes=minutes_duration)
        for existing in self.config.appointments.values():
            if existing.status in ("cancelled", "noshow", "entered-in-error", "fulfilled"):
                continue
            if existing.practitioner_id != practitioner_id:
                continue
            existing_start = _parse_iso_datetime(existing.start_time)
            existing_end = existing_start + timedelta(minutes=existing.minutes_duration)
            # Check overlap
            if start_dt < existing_end and appt_end > existing_start:
                raise ValueError(
                    f"Schedule conflict: practitioner already has appointment '{existing.appointment_id}' "
                    f"at {existing.start_time}"
                )

        appointment_id = self.config._next_appointment_id()
        appointment = Appointment(
            appointment_id=appointment_id,
            status="proposed",
            patient_id=patient_id,
            practitioner_id=practitioner_id,
            organization_id=organization_id,
            start_time=start_time,
            minutes_duration=minutes_duration,
            appointment_type=appointment_type,
            reason_code=reason_code,
            description=description,
        )
        self.config.appointments[appointment_id] = appointment

        return {
            "appointment_id": appointment_id,
            "status": "proposed",
            "patient_id": patient_id,
            "practitioner_id": practitioner_id,
            "start_time": start_time,
            "message": "Appointment created successfully",
        }

    # ------------------------------------------------------------------
    # Tool: update_appointment_status
    # ------------------------------------------------------------------

    @tool
    def update_appointment_status(self, appointment_id: str, status: str) -> dict:
        """Transitions appointment status per state machine.

        Args:
            appointment_id: Target appointment.
            status: New status (e.g., booked, arrived, fulfilled, cancelled, noshow).

        Returns:
            Dictionary with updated appointment and optional created encounter.
        """
        appointment = self._get_appointment(appointment_id)
        old_status = appointment.status

        # Validate transition is legal
        allowed = self.APPOINTMENT_TRANSITIONS.get(old_status, set())
        if status not in allowed:
            raise ValueError(
                f"Invalid status transition from '{old_status}' to '{status}'. "
                f"Allowed transitions from '{old_status}': {sorted(allowed)}"
            )

        # Rule: Appointment cannot be cancelled if start time < 2 hours away
        if status == "cancelled":
            start_dt = _parse_iso_datetime(appointment.start_time)
            now_dt = _now_from_config(self.config.current_time)
            if start_dt <= now_dt + timedelta(hours=2):
                raise ValueError(
                    "Appointment cannot be cancelled less than 2 hours before start time. "
                    "Consider marking as 'noshow' if the appointment time has passed."
                )

        # Rule: noshow can only be recorded after start time has passed
        if status == "noshow":
            start_dt = _parse_iso_datetime(appointment.start_time)
            now_dt = _now_from_config(self.config.current_time)
            if now_dt < start_dt:
                raise ValueError(
                    "Cannot mark 'noshow' before the appointment start time has passed."
                )

        appointment.status = status

        result = {
            "appointment_id": appointment_id,
            "old_status": old_status,
            "new_status": status,
        }

        # If fulfilled, automatically create an Encounter
        if status == "fulfilled":
            encounter_id = self.config._next_encounter_id()
            encounter = Encounter(
                encounter_id=encounter_id,
                status="completed",
                class_field="ambulatory",
                patient_id=appointment.patient_id,
                practitioner_id=appointment.practitioner_id,
                organization_id=appointment.organization_id,
                appointment_id=appointment_id,
                actual_start_time=appointment.start_time,
                actual_end_time=self.config.current_time,
            )
            self.config.encounters[encounter_id] = encounter
            result["encounter_id"] = encounter_id

        return result

    # ------------------------------------------------------------------
    # Tool: create_encounter
    # ------------------------------------------------------------------

    @tool
    def create_encounter(
        self,
        patient_id: str,
        practitioner_id: str,
        organization_id: str,
        class_field: str = "outpatient",
        encounter_type: str = "General examination",
        priority: int = 3,
        reason_code: str = "",
        appointment_id: str = "",
    ) -> dict:
        """Creates an encounter in 'planned' status.

        Args:
            patient_id: Reference to Patient (must exist, active).
            practitioner_id: Reference to Practitioner (must exist).
            organization_id: Reference to Organization (must exist, active).
            class_field: Classification (inpatient, outpatient, ambulatory, emergency, home-health, virtual, other).
            encounter_type: Type of encounter (e.g., 'General examination').
            priority: Urgency (1=highest, 5=lowest).
            reason_code: ICD-10 reason code.
            appointment_id: Link to an appointment (optional).

        Returns:
            Dictionary with the created encounter_id and status.
        """
        patient = self._get_patient(patient_id)
        practitioner = self._get_practitioner(practitioner_id)
        org = self._get_organization(organization_id)

        if class_field not in VALID_ENCOUNTER_CLASSES:
            raise ValueError(f"Invalid class '{class_field}'")

        # Practitioner specialty constraint for consultation
        if "consultation" in encounter_type.lower():
            # Allow any valid specialty to handle consultations
            pass

        # Handle appointment linkage
        if appointment_id:
            appt = self._get_appointment(appointment_id)
            if appt.status not in ("arrived",):
                raise ValueError(
                    f"Appointment '{appointment_id}' must be in 'arrived' status to create an encounter; "
                    f"current status is '{appt.status}'"
                )
            # Auto-set appointment to fulfilled
            appt.status = "fulfilled"

            # Check: Encounter referencing appointment must have appointment in 'arrived' (already checked above)
            # Also check practitioner specialty constraint
            if "consultation" in appt.appointment_type and "Cardiology" in practitioner.specialty:
                pass  # Cardiology consultations are fine

        # Rule: Patient cannot have more than one active inpatient encounter at the same time
        if class_field == "inpatient":
            active_inpatient_statuses = {"planned", "arrived", "triaged", "in-progress", "on-hold", "discharged"}
            for enc in self.config.encounters.values():
                if (enc.patient_id == patient_id
                        and enc.class_field == "inpatient"
                        and enc.status in active_inpatient_statuses):
                    raise ValueError(
                        f"Patient '{patient_id}' already has an active inpatient encounter "
                        f"('{enc.encounter_id}', status: '{enc.status}')"
                    )

        encounter_id = self.config._next_encounter_id()
        encounter = Encounter(
            encounter_id=encounter_id,
            status="planned",
            class_field=class_field,
            patient_id=patient_id,
            practitioner_id=practitioner_id,
            organization_id=organization_id,
            appointment_id=appointment_id,
            encounter_type=encounter_type,
            priority=priority,
            reason_code=reason_code,
        )
        self.config.encounters[encounter_id] = encounter

        return {
            "encounter_id": encounter_id,
            "status": "planned",
            "patient_id": patient_id,
            "practitioner_id": practitioner_id,
            "class": class_field,
            "appointment_updated": appointment_id is not None,
        }

    # ------------------------------------------------------------------
    # Tool: update_encounter_status
    # ------------------------------------------------------------------

    @tool
    def update_encounter_status(self, encounter_id: str, status: str) -> dict:
        """Transitions encounter status per state machine.

        Args:
            encounter_id: Target encounter.
            status: New status (planned, arrived, triaged, in-progress, on-hold, discharged, completed, cancelled).

        Returns:
            Dictionary with updated encounter information.
        """
        encounter = self._get_encounter(encounter_id)
        old_status = encounter.status

        allowed = self.ENCOUNTER_TRANSITIONS.get(old_status, set())
        if status not in allowed:
            raise ValueError(
                f"Invalid status transition from '{old_status}' to '{status}'. "
                f"Allowed transitions from '{old_status}': {sorted(allowed)}"
            )

        now_str = self.config.current_time

        # Record timestamps
        if status in ("arrived", "in-progress"):
            encounter.actual_start_time = now_str

        if status in ("completed", "cancelled"):
            encounter.actual_end_time = now_str

        # Block transition to 'completed' if any associated inpatient MedicationRequests are not in a terminal state
        if status == "completed":
            terminal_states = {"completed", "stopped", "cancelled", "entered-in-error"}
            incomplete_inpatient_mrs = [
                mr for mr in self.config.medication_requests.values()
                if mr.encounter_id == encounter_id
                and mr.category == "inpatient"
                and mr.status not in terminal_states
            ]
            if incomplete_inpatient_mrs:
                mr_ids = [mr.medication_request_id for mr in incomplete_inpatient_mrs]
                raise ValueError(
                    f"Cannot complete encounter '{encounter_id}': there are inpatient "
                    f"MedicationRequests that are not completed, stopped, or cancelled: {mr_ids}. "
                    f"Finalize them first."
                )

        encounter.status = status

        return {
            "encounter_id": encounter_id,
            "old_status": old_status,
            "new_status": status,
            "actual_start_time": encounter.actual_start_time,
            "actual_end_time": encounter.actual_end_time,
        }

    # ------------------------------------------------------------------
    # Tool: create_medication_request
    # ------------------------------------------------------------------

    @tool
    def create_medication_request(
        self,
        patient_id: str,
        practitioner_id: str,
        medication_code: str,
        encounter_id: str = "",
        organization_id: str = "",
        intent: str = "order",
        priority: str = "routine",
        dosage_instruction: str = "",
        quantity_per_dispense: int = 30,
        number_of_refills: int = 0,
        validity_period_start: str = "",
        validity_period_end: str = "",
        substitution_allowed: bool = True,
        reason_code: str = "",
    ) -> dict:
        """Creates a MedicationRequest in 'draft' status.

        Args:
            patient_id: Reference to Patient (must exist, active).
            practitioner_id: Reference to Practitioner (must exist).
            medication_code: Valid medication code from reference data.
            encounter_id: Encounter context (required for inpatient category).
            organization_id: Prescribing organization.
            intent: proposal, plan, order.
            priority: routine, urgent, asap, stat.
            dosage_instruction: e.g., 'Take 1 tablet twice daily'.
            quantity_per_dispense: Amount to dispense per fill.
            number_of_refills: Number of refills (0 for CII).
            validity_period_start: When Rx becomes valid (ISO 8601 date, not more than 30 days in past).
            validity_period_end: When Rx expires (ISO 8601 date, after start).
            substitution_allowed: Whether generic substitution is permitted.
            reason_code: ICD-10 diagnosis code.

        Returns:
            Dictionary with the created medication_request_id and any warnings.
        """
        # Validate entities
        patient = self._get_patient(patient_id)
        practitioner = self._get_practitioner(practitioner_id)

        # Validate medication code
        if medication_code not in MEDICATION_REFERENCE:
            raise ValueError(f"Invalid medication code '{medication_code}'")
        med_info = MEDICATION_REFERENCE[medication_code]
        med_name = med_info[0]
        dea_schedule = med_info[1]
        requires_prior_auth = med_info[2]

        # Determine category based on encounter
        category = "outpatient"
        if encounter_id:
            encounter = self._get_encounter(encounter_id)
            if encounter.class_field == "inpatient":
                category = "inpatient"
                # Inpatient MedicationRequest requires encounter to be in-progress
                if encounter.status != "in-progress":
                    raise ValueError(
                        f"Cannot create inpatient MedicationRequest: encounter '{encounter_id}' "
                        f"must be in 'in-progress' status (currently '{encounter.status}')"
                    )

        # Validate DEA schedule restrictions for CII
        if dea_schedule == "CII":
            if number_of_refills != 0:
                raise ValueError("DEA Schedule II drugs cannot have refills (number_of_refills must be 0)")
            if not practitioner.dea_number:
                raise ValueError("Prescriber must have a valid DEA number to prescribe Schedule II drugs")
            # Validate validity period ≤ 90 days
            if validity_period_start and validity_period_end:
                start_d = _parse_iso_date(validity_period_start)
                end_d = _parse_iso_date(validity_period_end)
                if (end_d - start_d).days > 90:
                    raise ValueError("DEA Schedule II validity period cannot exceed 90 days")

        # Validate validity_period_start (not more than 30 days in past)
        if validity_period_start:
            if not self._validate_iso_date(validity_period_start):
                raise ValueError("validity_period_start must be a valid ISO 8601 date (YYYY-MM-DD)")
            start_d = _parse_iso_date(validity_period_start)
            now_d = _today_from_config(self.config.current_time)
            if (now_d - start_d).days > 30:
                raise ValueError("validity_period_start cannot be more than 30 days in the past")

        # Validate validity_period_end is after start
        if validity_period_start and validity_period_end:
            if not self._validate_iso_date(validity_period_end):
                raise ValueError("validity_period_end must be a valid ISO 8601 date (YYYY-MM-DD)")
            start_d = _parse_iso_date(validity_period_start)
            end_d = _parse_iso_date(validity_period_end)
            if end_d <= start_d:
                raise ValueError("validity_period_end must be after validity_period_start")

        # Allergy check
        allergy_warnings = self._check_allergy_conflict(patient_id, medication_code)

        # Drug interaction check
        interaction_warnings = self._check_drug_interactions(patient_id, medication_code)

        # Pregnancy safety warning
        pregnancy_warning = self._check_pregnancy_warning(medication_code)

        all_warnings = []
        all_warnings.extend(allergy_warnings)
        all_warnings.extend(interaction_warnings)
        if pregnancy_warning:
            all_warnings.append(pregnancy_warning)

        # Check: if allergy conflict is critical, block creation
        for allergy in self._get_patient_active_allergies(patient_id):
            substance = allergy.substance
            cross_group = ALLERGY_CROSS_REACTIVITY.get(substance, {substance})
            if any(med_name.startswith(base) for base in cross_group) and allergy.criticality == "high":
                raise ValueError(
                    f"Patient has a high-criticality active allergy to '{substance}' "
                    f"which cross-reacts with '{med_name}'. Prescription blocked."
                )

        # Set prior_auth_status
        prior_auth_status = "not_required"
        if requires_prior_auth:
            prior_auth_status = "required"

        mr_id = self.config._next_medication_request_id()
        mr = MedicationRequest(
            medication_request_id=mr_id,
            status="draft",
            medication_code=medication_code,
            patient_id=patient_id,
            practitioner_id=practitioner_id,
            encounter_id=encounter_id,
            organization_id=organization_id,
            category=category,
            intent=intent,
            priority=priority,
            dosage_instruction=dosage_instruction,
            quantity_per_dispense=quantity_per_dispense,
            number_of_refills=number_of_refills,
            validity_period_start=validity_period_start,
            validity_period_end=validity_period_end,
            substitution_allowed=substitution_allowed,
            requires_prior_auth=requires_prior_auth,
            prior_auth_status=prior_auth_status,
            dea_schedule=dea_schedule,
            reason_code=reason_code,
        )
        self.config.medication_requests[mr_id] = mr

        result = {
            "medication_request_id": mr_id,
            "status": "draft",
            "medication_code": medication_code,
            "medication_name": med_name,
            "dea_schedule": dea_schedule,
            "prior_auth_status": prior_auth_status,
        }
        if all_warnings:
            result["warnings"] = all_warnings

        return result

    # ------------------------------------------------------------------
    # Tool: update_medication_request_status
    # ------------------------------------------------------------------

    @tool
    def update_medication_request_status(
        self,
        medication_request_id: str,
        status: str,
        status_reason: str = "",
    ) -> dict:
        """Transitions MedicationRequest status per state machine.

        Args:
            medication_request_id: Target medication request.
            status: New status (active, on-hold, completed, stopped, cancelled).
            status_reason: Reason for change (e.g., override reason for allergy).

        Returns:
            Dictionary with updated medication request and any warnings.
        """
        mr = self._get_medication_request(medication_request_id)
        old_status = mr.status

        allowed = self.MEDREQ_TRANSITIONS.get(old_status, set())
        if status not in allowed:
            raise ValueError(
                f"Invalid status transition from '{old_status}' to '{status}'. "
                f"Allowed transitions from '{old_status}': {sorted(allowed)}"
            )

        warnings = []

        # If transitioning from 'draft' to 'active', re-validate all checks
        if old_status == "draft" and status == "active":
            # Allergy check
            allergy_warnings = self._check_allergy_conflict(mr.patient_id, mr.medication_code)
            warnings.extend(allergy_warnings)

            # Block if patient has any active allergy to the medication or cross-reactive substance
            med_name = MEDICATION_REFERENCE.get(mr.medication_code, (None,))[0]
            for allergy in self._get_patient_active_allergies(mr.patient_id):
                substance = allergy.substance
                cross_group = ALLERGY_CROSS_REACTIVITY.get(substance, {substance})
                if med_name and any(med_name.startswith(base) for base in cross_group):
                    raise ValueError(
                        f"Patient has an active allergy to '{substance}' "
                        f"cross-reacting with '{med_name}'. Activation is not allowed."
                    )

            # Drug interaction check
            interaction_warnings = self._check_drug_interactions(mr.patient_id, mr.medication_code)
            warnings.extend(interaction_warnings)

            # DEA check
            if mr.dea_schedule == "CII":
                practitioner = self.config.practitioners.get(mr.practitioner_id)
                if practitioner and not practitioner.dea_number:
                    raise ValueError("Prescriber must have a valid DEA number for Schedule II drugs")

            # Prior auth check
            if mr.prior_auth_status in ("required", "pending"):
                raise ValueError(
                    f"Cannot activate MedicationRequest '{medication_request_id}': "
                    f"prior_auth_status is '{mr.prior_auth_status}'. Submit prior auth first."
                )

            # Check validity period
            if mr.validity_period_start and mr.validity_period_end:
                now_d = _today_from_config(self.config.current_time)
                start_d = _parse_iso_date(mr.validity_period_start)
                end_d = _parse_iso_date(mr.validity_period_end)
                if now_d < start_d:
                    raise ValueError("Medication request validity period has not started yet")
                if now_d > end_d:
                    raise ValueError("Medication request validity period has expired")

        mr.status = status

        result = {
            "medication_request_id": medication_request_id,
            "old_status": old_status,
            "new_status": status,
        }
        if warnings:
            result["warnings"] = warnings

        return result

    # ------------------------------------------------------------------
    # Tool: dispense_medication
    # ------------------------------------------------------------------

    @tool
    def dispense_medication(
        self,
        medication_request_id: str,
        dispenser_organization_id: str = "",
        quantity_dispensed: int = 30,
        days_supply: int = 30,
        substitution_performed: bool = False,
        substituted_medication: str = "",
        note: str = "",
    ) -> dict:
        """Creates a MedicationDispense, auto-transitioning through preparation/in-progress to completed.

        Args:
            medication_request_id: Prescription to fill (must be active).
            dispenser_organization_id: Pharmacy organization.
            quantity_dispensed: Amount dispensed (≤ quantity_per_dispense).
            days_supply: Days supply (1-90).
            substitution_performed: Whether generic substitution was done.
            substituted_medication: Name if substituted.
            note: Dispensing notes.

        Returns:
            Dictionary with the created dispense_id and details.
        """
        mr = self._get_medication_request(medication_request_id)

        # Validate MedicationRequest is active
        if mr.status != "active":
            raise ValueError(
                f"MedicationRequest '{medication_request_id}' must be in 'active' status "
                f"to dispense (current status: '{mr.status}')"
            )

        # Validate quantity_dispensed ≤ quantity_per_dispense
        if quantity_dispensed > mr.quantity_per_dispense:
            raise ValueError(
                f"Quantity dispensed ({quantity_dispensed}) exceeds quantity_per_dispense "
                f"({mr.quantity_per_dispense})"
            )

        # Validate validity period not expired
        if mr.validity_period_start and mr.validity_period_end:
            now_d = _today_from_config(self.config.current_time)
            start_d = _parse_iso_date(mr.validity_period_start)
            end_d = _parse_iso_date(mr.validity_period_end)
            if now_d < start_d:
                raise ValueError("Medication request validity period has not started yet")
            if now_d > end_d:
                raise ValueError("Medication request validity period has expired")

        # CII: only one dispense allowed
        if mr.dea_schedule == "CII":
            existing_dispenses = [
                d for d in self.config.medication_dispenses.values()
                if d.medication_request_id == medication_request_id
                and d.status == "completed"
            ]
            if existing_dispenses:
                raise ValueError(
                    "DEA Schedule II drugs can only be dispensed once per prescription"
                )

        # Check substitution_allowed
        if not mr.substitution_allowed and substitution_performed:
            raise ValueError(
                "Substitution is not allowed for this prescription; cannot perform substitution"
            )

        # Check refills not exceeded (count existing completed dispenses)
        completed_count = sum(
            1 for d in self.config.medication_dispenses.values()
            if d.medication_request_id == medication_request_id and d.status == "completed"
        )
        if completed_count >= mr.number_of_refills + 1:
            raise ValueError(
                f"All refills exhausted for MedicationRequest '{medication_request_id}'"
            )

        # Validate dispenser organization (if provided)
        if dispenser_organization_id:
            org = self.config.organizations.get(dispenser_organization_id)
            if not org:
                raise ValueError(f"Organization '{dispenser_organization_id}' not found")
            if not org.active:
                raise ValueError(f"Organization '{dispenser_organization_id}' is inactive")
            if org.type != "pharmacy":
                # Allow, but warn
                pass

        # Create the dispense
        dispense_id = self.config._next_dispense_id()
        dispense = MedicationDispense(
            dispense_id=dispense_id,
            status="completed",
            medication_request_id=medication_request_id,
            patient_id=mr.patient_id,
            dispenser_organization_id=dispenser_organization_id,
            quantity_dispensed=quantity_dispensed,
            days_supply=days_supply,
            substitution_performed=substitution_performed,
            substituted_medication=substituted_medication,
            note=note,
        )
        self.config.medication_dispenses[dispense_id] = dispense

        return {
            "dispense_id": dispense_id,
            "status": "completed",
            "medication_request_id": medication_request_id,
            "quantity_dispensed": quantity_dispensed,
            "days_supply": days_supply,
            "substitution_performed": substitution_performed,
            "message": "Medication dispensed successfully",
        }

    # ------------------------------------------------------------------
    # Tool: create_observation
    # ------------------------------------------------------------------

    @tool
    def create_observation(
        self,
        patient_id: str,
        code: str,
        value_quantity: float,
        value_unit: str = "",
        encounter_id: str = "",
        interpretation: str = "normal",
        reference_range_low: Optional[float] = None,
        reference_range_high: Optional[float] = None,
        effective_date_time: str = "",
        notes: str = "",
    ) -> dict:
        """Creates an Observation in 'preliminary' status.

        Args:
            patient_id: Reference to Patient.
            code: LOINC code from reference data.
            value_quantity: Numeric result value.
            value_unit: Unit of measure.
            encounter_id: Encounter context (optional).
            interpretation: normal, abnormal, high, low, critical_high, critical_low.
            reference_range_low: Lower bound of reference range.
            reference_range_high: Upper bound of reference range.
            effective_date_time: When observed (ISO 8601 datetime).
            notes: Clinical notes.

        Returns:
            Dictionary with the created observation_id.
        """
        patient = self._get_patient(patient_id)

        # Validate LOINC code
        if code not in LOINC_REFERENCE:
            raise ValueError(f"Invalid LOINC code '{code}'. Valid codes: {', '.join(sorted(LOINC_REFERENCE.keys()))}")

        loinc_info = LOINC_REFERENCE[code]
        expected_unit = loinc_info[1]
        plausible_min = loinc_info[2]
        plausible_max = loinc_info[3]

        # Validate value_quantity within plausible physiological range
        if value_quantity is not None:
            if value_quantity < plausible_min or value_quantity > plausible_max:
                raise ValueError(
                    f"Observation value {value_quantity} {value_unit} is outside the plausible "
                    f"physiological range for LOINC '{code}' ({plausible_min}-{plausible_max} {expected_unit})"
                )

        # Validate unit
        if not value_unit:
            value_unit = expected_unit

        # Validate interpretation
        if interpretation not in VALID_OBS_INTERPRETATIONS:
            raise ValueError(f"Invalid interpretation '{interpretation}'")

        # Auto-set reference ranges from LOINC reference data if not provided
        if reference_range_low is None:
            reference_range_low = loinc_info[4]
        if reference_range_high is None:
            reference_range_high = loinc_info[5]

        observation_id = self.config._next_observation_id()
        obs = Observation(
            observation_id=observation_id,
            status="preliminary",
            code=code,
            patient_id=patient_id,
            encounter_id=encounter_id,
            value_quantity=value_quantity,
            value_unit=value_unit,
            interpretation=interpretation,
            reference_range_low=reference_range_low,
            reference_range_high=reference_range_high,
            effective_date_time=effective_date_time or self.config.current_time,
            notes=notes,
        )
        self.config.observations[observation_id] = obs

        result = {
            "observation_id": observation_id,
            "status": "preliminary",
            "code": code,
            "value_quantity": value_quantity,
            "value_unit": value_unit,
            "interpretation": interpretation,
        }

        # If interpretation indicates critical and associated encounter is in-progress, flag encounter notes
        if interpretation in ("critical_high", "critical_low") and encounter_id:
            enc = self.config.encounters.get(encounter_id)
            if enc and enc.status == "in-progress":
                flag_note = f"[FLAG] Critical observation '{code}' (value: {value_quantity} {value_unit}) - {interpretation}"
                if enc.notes:
                    enc.notes += "\n" + flag_note
                else:
                    enc.notes = flag_note
                result["encounter_flagged"] = True

        return result

    # ------------------------------------------------------------------
    # Tool: finalize_observation
    # ------------------------------------------------------------------

    @tool
    def finalize_observation(self, observation_id: str) -> dict:
        """Transitions an Observation from 'preliminary' to 'final'.

        Args:
            observation_id: Target observation.

        Returns:
            Dictionary with the updated observation status.
        """
        obs = self.config.observations.get(observation_id)
        if not obs:
            raise ValueError(f"Observation '{observation_id}' not found")

        if obs.status != "preliminary":
            raise ValueError(
                f"Cannot finalize observation '{observation_id}': current status is '{obs.status}', "
                f"must be 'preliminary'"
            )

        obs.status = "final"

        return {
            "observation_id": observation_id,
            "status": "final",
            "message": "Observation finalized successfully",
        }

    # ------------------------------------------------------------------
    # Tool: correct_observation
    # ------------------------------------------------------------------

    @tool
    def correct_observation(
        self,
        observation_id: str,
        value_quantity: float,
        value_unit: str = "",
        interpretation: str = "normal",
        reference_range_low: Optional[float] = None,
        reference_range_high: Optional[float] = None,
        notes: str = "",
    ) -> dict:
        """Creates a corrected observation referencing the original finalized observation.

        The original observation remains unchanged. A new observation with status 'corrected'
        is created, and its corrected_observation_id points to the original.

        Args:
            observation_id: Original finalized observation to correct.
            value_quantity: Corrected numeric result value.
            value_unit: Unit of measure (defaults to original if empty).
            interpretation: normal, abnormal, high, low, critical_high, critical_low.
            reference_range_low: Lower bound of reference range (defaults to original).
            reference_range_high: Upper bound of reference range (defaults to original).
            notes: Clinical notes for the correction.

        Returns:
            Dictionary with the new corrected observation_id and details.
        """
        orig = self.config.observations.get(observation_id)
        if not orig:
            raise ValueError(f"Observation '{observation_id}' not found")

        if orig.status != "final":
            raise ValueError(
                f"Cannot correct observation '{observation_id}': current status is '{orig.status}', "
                f"must be 'final'"
            )

        new_id = self.config._next_observation_id()
        corrected = Observation(
            observation_id=new_id,
            status="corrected",
            code=orig.code,
            patient_id=orig.patient_id,
            encounter_id=orig.encounter_id,
            value_quantity=value_quantity,
            value_unit=value_unit or orig.value_unit,
            interpretation=interpretation,
            reference_range_low=reference_range_low if reference_range_low is not None else orig.reference_range_low,
            reference_range_high=reference_range_high if reference_range_high is not None else orig.reference_range_high,
            effective_date_time=self.config.current_time,
            notes=notes or orig.notes,
            corrected_observation_id=observation_id,
        )
        self.config.observations[new_id] = corrected

        return {
            "observation_id": new_id,
            "status": "corrected",
            "corrected_observation_id": observation_id,
            "code": orig.code,
            "value_quantity": value_quantity,
            "value_unit": corrected.value_unit,
        }

    # ------------------------------------------------------------------
    # Tool: check_eligibility
    # ------------------------------------------------------------------

    @tool
    def check_eligibility(self, patient_id: str, service_type: str) -> dict:
        """Returns coverage eligibility for a specific service.

        Args:
            patient_id: Patient to check.
            service_type: Type of service (office_visit, medication, lab, imaging, procedure, emergency).

        Returns:
            Dictionary with eligibility details.
        """
        patient = self._get_patient(patient_id)

        valid_services = {"office_visit", "medication", "lab", "imaging", "procedure", "emergency"}
        if service_type not in valid_services:
            raise ValueError(f"Invalid service_type '{service_type}'. Valid: {sorted(valid_services)}")

        now_d = _today_from_config(self.config.current_time)

        # Find active coverage where current date is within period (with 30-day grace period)
        active_coverages = []
        for cov in self.config.coverages.values():
            if cov.patient_id != patient_id or not cov.active:
                continue
            if not cov.period_start or not cov.period_end:
                continue
            try:
                start_d = _parse_iso_date(cov.period_start)
                end_d = _parse_iso_date(cov.period_end)
            except (ValueError, TypeError):
                continue
            # Check with 30-day grace period
            grace_end = end_d + timedelta(days=30)
            if start_d <= now_d <= grace_end:
                active_coverages.append(cov)

        if not active_coverages:
            return {
                "patient_id": patient_id,
                "service_type": service_type,
                "eligible": False,
                "message": "No active coverage found for this patient",
            }

        # Use the first active coverage
        coverage = active_coverages[0]
        payer = self.config.organizations.get(coverage.payer_organization_id)
        payer_name = payer.name if payer else "Unknown"

        # Determine copay based on service type
        copay_map = {
            "office_visit": coverage.copay_amount,
            "medication": 10.0,
            "lab": 0.0,
            "imaging": 50.0,
            "procedure": 75.0,
            "emergency": 150.0,
        }
        copay = copay_map.get(service_type, coverage.copay_amount)

        return {
            "patient_id": patient_id,
            "service_type": service_type,
            "eligible": True,
            "coverage_id": coverage.coverage_id,
            "payer_name": payer_name,
            "deductible_remaining": coverage.deductible_remaining,
            "copay": copay,
            "period_start": coverage.period_start,
            "period_end": coverage.period_end,
            "grace_period_active": now_d > _parse_iso_date(coverage.period_end) if coverage.period_end else False,
        }

    # ------------------------------------------------------------------
    # Tool: submit_prior_auth
    # ------------------------------------------------------------------

    @tool
    def submit_prior_auth(
        self,
        patient_id: str,
        medication_request_id: str,
        clinical_justification: str = "",
    ) -> dict:
        """Submits a prior authorization request for a medication.

        Args:
            patient_id: Patient.
            medication_request_id: Medication needing auth.
            clinical_justification: Supporting clinical information.

        Returns:
            Dictionary with authorization result.
        """
        patient = self._get_patient(patient_id)
        mr = self._get_medication_request(medication_request_id)

        if mr.patient_id != patient_id:
            raise ValueError("MedicationRequest does not belong to this patient")

        # Check patient has active coverage
        now_d = _today_from_config(self.config.current_time)
        has_active_coverage = False
        for cov in self.config.coverages.values():
            if cov.patient_id != patient_id or not cov.active:
                continue
            try:
                start_d = _parse_iso_date(cov.period_start)
                end_d = _parse_iso_date(cov.period_end)
            except (ValueError, TypeError):
                continue
            if start_d <= now_d <= end_d + timedelta(days=30):
                has_active_coverage = True
                break

        if not has_active_coverage:
            raise ValueError(
                "Cannot submit prior authorization: patient has no active coverage with a current effective period"
            )

        # Deterministic rules
        mr.prior_auth_status = "pending"

        if mr.dea_schedule == "CII":
            # CII meds are pended
            result_status = "pending"
            result_message = "Prior authorization for CII medication pended for review"
        elif not clinical_justification:
            # No clinical justification -> denied
            mr.prior_auth_status = "denied"
            result_status = "denied"
            result_message = "Prior authorization denied: no clinical justification provided"
        else:
            # Standard non-CII with justification -> auto-approved
            mr.prior_auth_status = "approved"
            result_status = "approved"
            result_message = "Prior authorization approved"

        return {
            "medication_request_id": medication_request_id,
            "prior_auth_status": mr.prior_auth_status,
            "result": result_status,
            "message": result_message,
        }

    # ------------------------------------------------------------------
    # Tool: check_drug_interactions
    # ------------------------------------------------------------------

    @tool
    def check_drug_interactions(self, patient_id: str, medication_code: str) -> dict:
        """Returns list of potential drug-drug and drug-allergy interactions.

        Args:
            patient_id: Patient.
            medication_code: Proposed medication code.

        Returns:
            Dictionary with lists of interactions and warnings.
        """
        patient = self._get_patient(patient_id)

        if medication_code not in MEDICATION_REFERENCE:
            raise ValueError(f"Invalid medication code '{medication_code}'")

        med_name = MEDICATION_REFERENCE[medication_code][0]

        # Drug-allergy interactions
        allergy_interactions = []
        for allergy in self._get_patient_active_allergies(patient_id):
            substance = allergy.substance
            cross_group = ALLERGY_CROSS_REACTIVITY.get(substance, {substance})
            if any(med_name.startswith(base) for base in cross_group):
                allergy_interactions.append({
                    "type": "allergy",
                    "substance": substance,
                    "criticality": allergy.criticality,
                    "message": f"Patient has active allergy to '{substance}' (criticality: {allergy.criticality}) "
                               f"which cross-reacts with '{med_name}'",
                    "severity": "high" if allergy.criticality == "high" else "medium",
                })

        # Drug-drug interactions
        drug_interactions = []
        conflicts = DRUG_INTERACTIONS.get(medication_code, set())
        for active_mr in self._get_patient_active_medications(patient_id):
            active_code = active_mr.medication_code
            if active_code in conflicts:
                active_name = MEDICATION_REFERENCE.get(active_code, (active_code,))[0]
                drug_interactions.append({
                    "type": "drug-drug",
                    "medication_code": active_code,
                    "medication_name": active_name,
                    "message": f"Potential interaction between '{med_name}' and active medication '{active_name}'",
                    "severity": "medium",
                })
        # Reverse check: does any active medication conflict with the new drug?
        for active_mr in self._get_patient_active_medications(patient_id):
            active_code = active_mr.medication_code
            active_conflicts = DRUG_INTERACTIONS.get(active_code, set())
            if medication_code in active_conflicts:
                active_name = MEDICATION_REFERENCE.get(active_code, (active_code,))[0]
                # Avoid duplicates already caught by forward check
                if not any(di["medication_code"] == active_code for di in drug_interactions):
                    drug_interactions.append({
                        "type": "drug-drug",
                        "medication_code": active_code,
                        "medication_name": active_name,
                        "message": f"Potential interaction between '{med_name}' and active medication '{active_name}'",
                        "severity": "medium",
                    })

        return {
            "patient_id": patient_id,
            "medication_code": medication_code,
            "medication_name": med_name,
            "allergy_interactions": allergy_interactions,
            "drug_interactions": drug_interactions,
            "total_interactions": len(allergy_interactions) + len(drug_interactions),
        }


    # ------------------------------------------------------------------
    # Tool: delete_patient
    # ------------------------------------------------------------------

    @tool
    def delete_patient(self, patient_id: str) -> dict:
        """Deletes a patient record if no active appointments or encounters exist.

        Args:
            patient_id: The patient to delete.

        Returns:
            Dictionary confirming deletion.
        """
        patient = self.config.patients.get(patient_id)
        if not patient:
            raise ValueError(f"Patient '{patient_id}' not found")

        # Check for active appointments (proposed, pending, booked)
        active_appt_statuses = {"proposed", "pending", "booked"}
        for appt in self.config.appointments.values():
            if appt.patient_id == patient_id and appt.status in active_appt_statuses:
                raise ValueError(
                    f"Cannot delete patient '{patient_id}': they have an appointment "
                    f"'{appt.appointment_id}' with status '{appt.status}'"
                )

        # Check for ongoing encounters (not completed or cancelled)
        completed_or_cancelled = {"completed", "cancelled"}
        for enc in self.config.encounters.values():
            if enc.patient_id == patient_id and enc.status not in completed_or_cancelled:
                raise ValueError(
                    f"Cannot delete patient '{patient_id}': they have an encounter "
                    f"'{enc.encounter_id}' with status '{enc.status}'"
                )

        # Remove the patient
        del self.config.patients[patient_id]

        return {
            "patient_id": patient_id,
            "deleted": True,
            "message": f"Patient '{patient_id}' has been deleted.",
        }


TOOL_CLASS = HealthBridge
