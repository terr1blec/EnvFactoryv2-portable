"""
HealthBridge — Electronic Health Records and Practice Management platform
modeled on the HL7 FHIR R4 standard.
"""

import re
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Custom errors
# ---------------------------------------------------------------------------

class HealthBridgeError(Exception):
    """Base error for HealthBridge."""

class NotFoundError(HealthBridgeError):
    """Entity not found."""

class InvalidParameterError(HealthBridgeError):
    """Invalid parameter value."""

class ReferenceNotFoundError(HealthBridgeError):
    """Referenced entity does not exist."""

class ImmutableFieldError(HealthBridgeError):
    """Attempt to change an immutable field."""

class ConflictError(HealthBridgeError):
    """Request conflicts with existing state."""

class DuplicateNameError(HealthBridgeError):
    """An entity with that name already exists."""

class InvalidStateTransitionError(HealthBridgeError):
    """The requested status transition is not allowed."""

class PractitionerrOrgMismatchError(HealthBridgeError):
    """Practitioner is not associated with the given organization."""

class DEARestrictionError(HealthBridgeError):
    """DEA controlled-substance rules were violated."""

class PriorAuthorizationRequiredError(HealthBridgeError):
    """Prior authorization is required and not yet approved."""

class AllergyConflictError(HealthBridgeError):
    """Allergy conflict blocks the operation."""

class InvalidCodeError(HealthBridgeError):
    """The provided code is not valid."""

class MismatchedReferenceError(HealthBridgeError):
    """Referenced entities do not match (e.g. different patient)."""

class PrescriptionExpiredError(HealthBridgeError):
    """The prescription validity period has expired."""

class QuantityExceededError(HealthBridgeError):
    """The dispense quantity exceeds the allowed per-fill amount."""

class RefillLimitExceededError(HealthBridgeError):
    """No refills remaining."""

class ImplausibleValueError(HealthBridgeError):
    """Observation value falls outside the plausible physiological range."""

class InvalidStateError(HealthBridgeError):
    """The entity is not in the required state."""


# ---------------------------------------------------------------------------
# Reference data (module-level constants)
# ---------------------------------------------------------------------------

ICD10_CODES: Dict[str, str] = {
    "I10": "Essential (primary) hypertension",
    "E11.9": "Type 2 diabetes mellitus without complications",
    "E78.5": "Hyperlipidemia, unspecified",
    "F32.9": "Major depressive disorder, single episode, unspecified",
    "M54.5": "Low back pain",
    "J45.909": "Unspecified asthma, uncomplicated",
    "I50.9": "Heart failure, unspecified",
    "N39.0": "Urinary tract infection, site not specified",
    "J06.9": "Acute upper respiratory infection, unspecified",
    "R51": "Headache",
    "J18.9": "Pneumonia, unspecified organism",
    "E66.9": "Obesity, unspecified",
    "G47.33": "Obstructive sleep apnea (adult) (pediatric)",
    "M17.9": "Osteoarthritis of knee, unspecified",
    "F41.9": "Anxiety disorder, unspecified",
    "K21.9": "Gastro-esophageal reflux disease without esophagitis",
    "N18.9": "Chronic kidney disease, unspecified",
    "E03.9": "Hypothyroidism, unspecified",
    "D50.9": "Iron deficiency anemia, unspecified",
    "L03.90": "Cellulitis, unspecified",
    "I48.91": "Atrial fibrillation, unspecified",
    "E11.0": "Type 2 diabetes with hyperosmolarity",
    "M05.9": "Rheumatoid arthritis, unspecified",
    "G43.909": "Migraine, unspecified, not intractable",
    "R10.9": "Unspecified abdominal pain",
}

LOINC_CODES: Dict[str, Dict[str, Any]] = {
    "2339-0": {"display": "Glucose [Mass/volume] in Blood", "unit": "mg/dL", "refLow": 70, "refHigh": 110},
    "2345-7": {"display": "Glucose [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "refLow": 70, "refHigh": 110},
    "6299-2": {"display": "Urea Nitrogen [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "refLow": 7, "refHigh": 20},
    "38483-4": {"display": "Creatinine [Mass/volume] in Blood", "unit": "mg/dL", "refLow": 0.6, "refHigh": 1.2},
    "2951-2": {"display": "Sodium [Moles/volume] in Serum or Plasma", "unit": "mmol/L", "refLow": 135, "refHigh": 145},
    "2823-3": {"display": "Potassium [Moles/volume] in Serum or Plasma", "unit": "mmol/L", "refLow": 3.5, "refHigh": 5.0},
    "718-7": {"display": "Hemoglobin [Mass/volume] in Blood", "unit": "g/dL", "refLow": 12, "refHigh": 16},
    "4544-3": {"display": "Hematocrit [Volume fraction] of Blood", "unit": "%", "refLow": 36, "refHigh": 46},
    "6690-2": {"display": "Leukocytes [#/volume] in Blood", "unit": "x10^3/uL", "refLow": 4.5, "refHigh": 11.0},
    "777-3": {"display": "Platelets [#/volume] in Blood", "unit": "x10^3/uL", "refLow": 150, "refHigh": 450},
    "2093-3": {"display": "Total Cholesterol [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "refLow": 125, "refHigh": 200},
    "2089-1": {"display": "LDL Cholesterol [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "refLow": 0, "refHigh": 100},
    "2085-9": {"display": "HDL Cholesterol [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "refLow": 40, "refHigh": 60},
    "2571-8": {"display": "Triglyceride [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "refLow": 0, "refHigh": 150},
    "42757-8": {"display": "Estimated GFR (eGFR)", "unit": "mL/min/1.73m2", "refLow": 60, "refHigh": 999},
    "1751-7": {"display": "Albumin [Mass/volume] in Serum or Plasma", "unit": "g/dL", "refLow": 3.4, "refHigh": 5.4},
    "3084-1": {"display": "Alanine aminotransferase (ALT)", "unit": "U/L", "refLow": 7, "refHigh": 56},
    "1920-8": {"display": "Aspartate aminotransferase (AST)", "unit": "U/L", "refLow": 10, "refHigh": 40},
    "85354-9": {"display": "Blood pressure systolic & diastolic", "unit": "mmHg", "refLow": 0, "refHigh": 999},
    "8310-5": {"display": "Body temperature", "unit": "°C", "refLow": 36.5, "refHigh": 37.5},
    "8867-4": {"display": "Heart rate", "unit": "/min", "refLow": 60, "refHigh": 100},
    "9279-1": {"display": "Respiratory rate", "unit": "/min", "refLow": 12, "refHigh": 20},
    "2708-6": {"display": "Oxygen saturation", "unit": "%", "refLow": 95, "refHigh": 100},
    "29463-7": {"display": "Body weight", "unit": "kg", "refLow": 0, "refHigh": 500},
    "8302-2": {"display": "Body height", "unit": "cm", "refLow": 0, "refHigh": 300},
    "39156-5": {"display": "Body mass index (BMI)", "unit": "kg/m2", "refLow": 18.5, "refHigh": 24.9},
}

MEDICATIONS: Dict[str, Dict[str, Any]] = {
    "LISINOPRIL_10":  {"name": "Lisinopril", "strength": "10 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 40,   "priorAuth": False, "pregnancyCat": "D"},
    "LISINOPRIL_20":  {"name": "Lisinopril", "strength": "20 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 40,   "priorAuth": False, "pregnancyCat": "D"},
    "METFORMIN_500":  {"name": "Metformin", "strength": "500 mg", "form": "Tablet", "dea": "None", "minAge": 10, "maxDailyQty": 2550, "priorAuth": False, "pregnancyCat": "B"},
    "METFORMIN_1000": {"name": "Metformin", "strength": "1000 mg", "form": "Tablet", "dea": "None", "minAge": 10, "maxDailyQty": 2550, "priorAuth": False, "pregnancyCat": "B"},
    "AMLODIPINE_5":   {"name": "Amlodipine", "strength": "5 mg", "form": "Tablet", "dea": "None", "minAge": 6,  "maxDailyQty": 10,   "priorAuth": False, "pregnancyCat": "C"},
    "AMLODIPINE_10":  {"name": "Amlodipine", "strength": "10 mg", "form": "Tablet", "dea": "None", "minAge": 6,  "maxDailyQty": 10,   "priorAuth": False, "pregnancyCat": "C"},
    "ATORVASTATIN_10":{"name": "Atorvastatin", "strength": "10 mg", "form": "Tablet", "dea": "None", "minAge": 10, "maxDailyQty": 80,   "priorAuth": False, "pregnancyCat": "X"},
    "ATORVASTATIN_20":{"name": "Atorvastatin", "strength": "20 mg", "form": "Tablet", "dea": "None", "minAge": 10, "maxDailyQty": 80,   "priorAuth": False, "pregnancyCat": "X"},
    "OMEPRAZOLE_20":  {"name": "Omeprazole", "strength": "20 mg", "form": "Capsule", "dea": "None", "minAge": 1,  "maxDailyQty": 40,   "priorAuth": False, "pregnancyCat": "C"},
    "ALBUTEROL_90":   {"name": "Albuterol HFA", "strength": "90 mcg", "form": "Inhaler", "dea": "None", "minAge": 2,  "maxDailyQty": 12,   "priorAuth": False, "pregnancyCat": "C"},
    "LEVOTHYROXINE_50":{"name": "Levothyroxine", "strength": "50 mcg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 200,  "priorAuth": False, "pregnancyCat": "A"},
    "METOPROLOL_25":  {"name": "Metoprolol", "strength": "25 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 200,  "priorAuth": False, "pregnancyCat": "C"},
    "WARFARIN_5":     {"name": "Warfarin", "strength": "5 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 10,   "priorAuth": False, "pregnancyCat": "X"},
    "IBUPROFEN_400":  {"name": "Ibuprofen", "strength": "400 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 3200, "priorAuth": False, "pregnancyCat": "D"},
    "IBUPROFEN_600":  {"name": "Ibuprofen", "strength": "600 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 3200, "priorAuth": False, "pregnancyCat": "D"},
    "OXYCODONE_5":    {"name": "Oxycodone", "strength": "5 mg", "form": "Tablet", "dea": "CII", "minAge": 11, "maxDailyQty": 30,   "priorAuth": True,  "pregnancyCat": "B"},
    "OXYCODONE_10":   {"name": "Oxycodone", "strength": "10 mg", "form": "Tablet", "dea": "CII", "minAge": 11, "maxDailyQty": 60,   "priorAuth": True,  "pregnancyCat": "B"},
    "ALPRAZOLAM_05":  {"name": "Alprazolam", "strength": "0.5 mg", "form": "Tablet", "dea": "CIV", "minAge": 18, "maxDailyQty": 4,    "priorAuth": False, "pregnancyCat": "D"},
    "ALPRAZOLAM_1":   {"name": "Alprazolam", "strength": "1 mg", "form": "Tablet", "dea": "CIV", "minAge": 18, "maxDailyQty": 4,    "priorAuth": False, "pregnancyCat": "D"},
    "FENTANYL_25":    {"name": "Fentanyl", "strength": "25 mcg/hr", "form": "Patch", "dea": "CII", "minAge": 2,  "maxDailyQty": 100,  "priorAuth": True,  "pregnancyCat": "C"},
    "AMOXICILLIN_500": {"name": "Amoxicillin", "strength": "500 mg", "form": "Capsule", "dea": "None", "minAge": 0,  "maxDailyQty": 3000, "priorAuth": False, "pregnancyCat": "B"},
    "AZITHROMYCIN_250":{"name": "Azithromycin", "strength": "250 mg", "form": "Tablet", "dea": "None", "minAge": 0,  "maxDailyQty": 500,  "priorAuth": False, "pregnancyCat": "B"},
}

DRUG_INTERACTIONS: List[Dict[str, str]] = [
    {"medA": "WARFARIN_5", "medB": "IBUPROFEN_400", "severity": "HIGH", "desc": "Increased bleeding risk"},
    {"medA": "WARFARIN_5", "medB": "IBUPROFEN_600", "severity": "HIGH", "desc": "Increased bleeding risk"},
    {"medA": "WARFARIN_5", "medB": "AMOXICILLIN_500", "severity": "MODERATE", "desc": "Enhanced anticoagulant effect"},
    {"medA": "METFORMIN_500", "medB": "LISINOPRIL_10", "severity": "LOW", "desc": "Risk of hyperkalemia"},
    {"medA": "METFORMIN_1000", "medB": "LISINOPRIL_10", "severity": "LOW", "desc": "Risk of hyperkalemia"},
    {"medA": "METFORMIN_500", "medB": "LISINOPRIL_20", "severity": "LOW", "desc": "Risk of hyperkalemia"},
    {"medA": "METFORMIN_1000", "medB": "LISINOPRIL_20", "severity": "LOW", "desc": "Risk of hyperkalemia"},
    {"medA": "ALPRAZOLAM_05", "medB": "OXYCODONE_5", "severity": "HIGH", "desc": "Respiratory depression risk"},
    {"medA": "ALPRAZOLAM_05", "medB": "OXYCODONE_10", "severity": "HIGH", "desc": "Respiratory depression risk"},
    {"medA": "ALPRAZOLAM_1", "medB": "OXYCODONE_5", "severity": "HIGH", "desc": "Respiratory depression risk"},
    {"medA": "ALPRAZOLAM_1", "medB": "OXYCODONE_10", "severity": "HIGH", "desc": "Respiratory depression risk"},
    {"medA": "ATORVASTATIN_10", "medB": "AMLODIPINE_5", "severity": "MODERATE", "desc": "Increased statin exposure"},
    {"medA": "ATORVASTATIN_20", "medB": "AMLODIPINE_10", "severity": "MODERATE", "desc": "Increased statin exposure"},
    {"medA": "METOPROLOL_25", "medB": "AMLODIPINE_5", "severity": "LOW", "desc": "Additive bradycardia"},
    {"medA": "LISINOPRIL_10", "medB": "METOPROLOL_25", "severity": "LOW", "desc": "Additive hypotensive effect"},
    {"medA": "LISINOPRIL_20", "medB": "METOPROLOL_25", "severity": "LOW", "desc": "Additive hypotensive effect"},
    {"medA": "AMOXICILLIN_500", "medB": "WARFARIN_5", "severity": "MODERATE", "desc": "Increased INR"},
    {"medA": "AZITHROMYCIN_250", "medB": "WARFARIN_5", "severity": "HIGH", "desc": "Increased anticoagulant effect"},
]

DRUG_ALLERGY_CROSS_REACTIVITY: Dict[str, List[str]] = {
    "Penicillin": ["AMOXICILLIN_500", "AMOXICILLIN_250"],
    "Sulfa": [],
    "Aspirin": ["IBUPROFEN_400", "IBUPROFEN_600"],
    "Codeine": ["OXYCODONE_5", "OXYCODONE_10"],
    "Latex": [],
}

PLAUSIBILITY_RANGES: Dict[str, Dict[str, Optional[float]]] = {
    "2345-7": {"low": 10, "high": 1000},    # Glucose
    "2339-0": {"low": 10, "high": 1000},    # Glucose
    "718-7":  {"low": 3, "high": 20},       # Hemoglobin
    "85354-9": {"low": 30, "high": 300},    # BP (systolic)
    "8867-4":  {"low": 20, "high": 300},    # Heart rate
    "8310-5":  {"low": 30, "high": 45},     # Temperature
}

PRACTITIONER_SPECIALTIES: Dict[str, Dict[str, Any]] = {
    "Family Medicine":       {"encounterTypes": ["General examination", "Checkup", "Follow-up", "Consultation"], "surgery": False},
    "Internal Medicine":     {"encounterTypes": ["General examination", "Checkup", "Follow-up", "Consultation"], "surgery": False},
    "Cardiology":            {"encounterTypes": ["Consultation", "Follow-up", "Procedure"], "surgery": "Limited"},
    "Pediatrics":            {"encounterTypes": ["General examination", "Checkup", "Follow-up"], "surgery": False},
    "Orthopedics":           {"encounterTypes": ["Consultation", "Procedure", "Follow-up"], "surgery": True},
    "General Surgery":       {"encounterTypes": ["Procedure", "Consultation", "Follow-up"], "surgery": True},
    "Emergency Medicine":    {"encounterTypes": ["Emergency", "Consultation", "Procedure"], "surgery": "Limited"},
    "Psychiatry":            {"encounterTypes": ["Consultation", "Follow-up"], "surgery": False},
    "Neurology":             {"encounterTypes": ["Consultation", "Follow-up", "Procedure"], "surgery": "Limited"},
    "Obstetrics/Gynecology": {"encounterTypes": ["Consultation", "Procedure", "Follow-up"], "surgery": True},
    "Dermatology":           {"encounterTypes": ["Consultation", "Procedure", "Follow-up"], "surgery": True},
}

SEED_ORGANIZATIONS: List[Dict[str, Any]] = [
    {"organization_id": "ORG-1", "name": "City General Hospital", "type": "hospital", "active": True, "address_line": "100 Broadway", "city": "New York", "state": "NY", "postal_code": "10001", "phone": "2125550101", "email": "info@citygeneral.com", "npi_number": "1234567890"},
    {"organization_id": "ORG-2", "name": "Riverside Medical Center", "type": "hospital", "active": True, "address_line": "200 River Rd", "city": "Los Angeles", "state": "CA", "postal_code": "90001", "phone": "3105550102", "email": "contact@riversidemed.com", "npi_number": "1234567891"},
    {"organization_id": "ORG-3", "name": "Oakwood Family Clinic", "type": "clinic", "active": True, "address_line": "300 Oak Ave", "city": "Chicago", "state": "IL", "postal_code": "60601", "phone": "3125550103", "email": "appts@oakwoodclinic.com", "npi_number": "1234567892"},
    {"organization_id": "ORG-4", "name": "Summit Pediatrics", "type": "clinic", "active": True, "address_line": "400 Summit Blvd", "city": "Denver", "state": "CO", "postal_code": "80201", "phone": "3035550104", "email": "info@summitpeds.com", "npi_number": "1234567893"},
    {"organization_id": "ORG-5", "name": "Harbor Health Associates", "type": "clinic", "active": True, "address_line": "500 Harbor St", "city": "Boston", "state": "MA", "postal_code": "02101", "phone": "6175550105", "email": "admin@harborhealth.com", "npi_number": "1234567894"},
    {"organization_id": "ORG-6", "name": "Bayview Pharmacy", "type": "pharmacy", "active": True, "address_line": "600 Bay St", "city": "San Francisco", "state": "CA", "postal_code": "94101", "phone": "4155550106", "email": "rx@bayviewpharmacy.com", "npi_number": "1234567895"},
    {"organization_id": "ORG-7", "name": "Central Wellness Pharmacy", "type": "pharmacy", "active": True, "address_line": "700 Main St", "city": "Dallas", "state": "TX", "postal_code": "75201", "phone": "2145550107", "email": "info@centralwellness.com", "npi_number": "1234567896"},
    {"organization_id": "ORG-8", "name": "Diagnostic Lab Corp", "type": "laboratory", "active": True, "address_line": "800 Lab Dr", "city": "Atlanta", "state": "GA", "postal_code": "30301", "phone": "4045550108", "email": "results@diagnosticlab.com", "npi_number": "1234567897"},
    {"organization_id": "ORG-9", "name": "Pacific Health Labs", "type": "laboratory", "active": True, "address_line": "900 Pacific Ave", "city": "Seattle", "state": "WA", "postal_code": "98101", "phone": "2065550109", "email": "info@pacificlabs.com", "npi_number": "1234567898"},
    {"organization_id": "ORG-10", "name": "Blue Shield Health Plan", "type": "insurance", "active": True, "address_line": "1000 Insurance Way", "city": "Oakland", "state": "CA", "postal_code": "94601", "phone": "5105550110", "email": "members@blueshield.com", "npi_number": "1234567899"},
    {"organization_id": "ORG-11", "name": "Aetna Better Health", "type": "insurance", "active": True, "address_line": "1100 Health Dr", "city": "Hartford", "state": "CT", "postal_code": "06101", "phone": "8605550111", "email": "support@aetna.com", "npi_number": "2234567890"},
    {"organization_id": "ORG-12", "name": "United Medicare", "type": "insurance", "active": True, "address_line": "1200 United Pkwy", "city": "Minneapolis", "state": "MN", "postal_code": "55401", "phone": "6125550112", "email": "help@unitedmedicare.com", "npi_number": "2234567891"},
    {"organization_id": "ORG-13", "name": "Green Valley Nursing Home", "type": "nursing_home", "active": True, "address_line": "1300 Green Valley Rd", "city": "Phoenix", "state": "AZ", "postal_code": "85001", "phone": "6025550113", "email": "info@greenvalley.com", "npi_number": "2234567892"},
    {"organization_id": "ORG-14", "name": "St. Mary's Rehab Center", "type": "nursing_home", "active": True, "address_line": "1400 Rehab Blvd", "city": "Miami", "state": "FL", "postal_code": "33101", "phone": "3055550114", "email": "admissions@stmarysrehab.com", "npi_number": "2234567893"},
]

SEED_PRACTITIONERS: List[Dict[str, Any]] = [
    {"practitioner_id": "PR-1", "first_name": "Sarah", "last_name": "Chen", "specialty": "Family Medicine", "qualification": "MD", "dea_number": "AB1234567", "npi_number": "1234567890", "phone": "3125551001", "email": "schen@oakwoodclinic.com", "organization_id": "ORG-3", "active": True},
    {"practitioner_id": "PR-2", "first_name": "James", "last_name": "Wilson", "specialty": "Internal Medicine", "qualification": "MD", "dea_number": "CD2345678", "npi_number": "1234567891", "phone": "2125551002", "email": "jwilson@citygeneral.com", "organization_id": "ORG-1", "active": True},
    {"practitioner_id": "PR-3", "first_name": "Maria", "last_name": "Rodriguez", "specialty": "Cardiology", "qualification": "MD", "dea_number": "EF3456789", "npi_number": "1234567892", "phone": "3105551003", "email": "mrodriguez@riversidemed.com", "organization_id": "ORG-2", "active": True},
    {"practitioner_id": "PR-4", "first_name": "David", "last_name": "Kim", "specialty": "Pediatrics", "qualification": "MD", "dea_number": "GH4567890", "npi_number": "1234567893", "phone": "3035551004", "email": "dkim@summitpeds.com", "organization_id": "ORG-4", "active": True},
    {"practitioner_id": "PR-5", "first_name": "Emily", "last_name": "Thompson", "specialty": "Orthopedics", "qualification": "MD", "dea_number": "IJ5678901", "npi_number": "1234567894", "phone": "2125551005", "email": "ethompson@citygeneral.com", "organization_id": "ORG-1", "active": True},
    {"practitioner_id": "PR-6", "first_name": "Michael", "last_name": "Brown", "specialty": "General Surgery", "qualification": "MD", "dea_number": "KL6789012", "npi_number": "1234567895", "phone": "3105551006", "email": "mbrown@riversidemed.com", "organization_id": "ORG-2", "active": True},
    {"practitioner_id": "PR-7", "first_name": "Lisa", "last_name": "Patel", "specialty": "Emergency Medicine", "qualification": "MD", "dea_number": "MN7890123", "npi_number": "1234567896", "phone": "2125551007", "email": "lpatel@citygeneral.com", "organization_id": "ORG-1", "active": True},
    {"practitioner_id": "PR-8", "first_name": "Robert", "last_name": "Johnson", "specialty": "Psychiatry", "qualification": "MD", "dea_number": "OP8901234", "npi_number": "1234567897", "phone": "6175551008", "email": "rjohnson@harborhealth.com", "organization_id": "ORG-5", "active": True},
    {"practitioner_id": "PR-9", "first_name": "Jennifer", "last_name": "Lee", "specialty": "Family Medicine", "qualification": "PharmD", "dea_number": "QR9012345", "npi_number": "1234567898", "phone": "4155551009", "email": "jlee@bayviewpharmacy.com", "organization_id": "ORG-6", "active": True},
    {"practitioner_id": "PR-10", "first_name": "William", "last_name": "Davis", "specialty": "Neurology", "qualification": "MD", "dea_number": "ST0123456", "npi_number": "1234567899", "phone": "6175551010", "email": "wdavis@harborhealth.com", "organization_id": "ORG-5", "active": True},
    {"practitioner_id": "PR-11", "first_name": "Angela", "last_name": "Martinez", "specialty": "Obstetrics/Gynecology", "qualification": "MD", "dea_number": "UV1234567", "npi_number": "2234567890", "phone": "3105551011", "email": "amartinez@riversidemed.com", "organization_id": "ORG-2", "active": True},
    {"practitioner_id": "PR-12", "first_name": "Christopher", "last_name": "Taylor", "specialty": "Dermatology", "qualification": "MD", "dea_number": "WX2345678", "npi_number": "2234567891", "phone": "3125551012", "email": "ctaylor@oakwoodclinic.com", "organization_id": "ORG-3", "active": True},
]

# ---------------------------------------------------------------------------
# Helper: paginate a sorted list
# ---------------------------------------------------------------------------

def _paginate(items: list, page: int, per_page: int) -> dict:
    """Return paginated dict with total_count, page, per_page, and the slice."""
    total = len(items)
    start = (page - 1) * per_page
    end = start + per_page
    return {
        "total_count": total,
        "page": page,
        "per_page": per_page,
        "results": items[start:end],
    }


# ---------------------------------------------------------------------------
# Pydantic entity models
# ---------------------------------------------------------------------------

class Patient(BaseModel):
    patient_id: str = Field(..., description="Unique patient identifier (MRN)")
    identifier: Optional[str] = Field(default=None, description="External identifier (e.g., SSN)")
    active: bool = Field(default=True, description="Whether the patient record is in active use")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Family name")
    date_of_birth: str = Field(..., description="Date of birth (ISO 8601)")
    gender: str = Field(default="unknown", description="Administrative gender")
    address_line: Optional[str] = Field(default=None, description="Street address")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="2-char state code")
    postal_code: Optional[str] = Field(default=None, description="Postal code")
    phone: Optional[str] = Field(default=None, description="Phone number")
    email: Optional[str] = Field(default=None, description="Email address")
    marital_status: str = Field(default="unknown", description="Marital status")
    general_practitioner_id: Optional[str] = Field(default=None, description="Primary care provider")
    managing_organization_id: Optional[str] = Field(default=None, description="Managing organization")
    deceased: bool = Field(default=False, description="Whether the patient is deceased")
    deceased_date_time: Optional[str] = Field(default=None, description="Date/time of death")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class Practitioner(BaseModel):
    practitioner_id: str = Field(..., description="Unique practitioner identifier")
    identifier: Optional[str] = Field(default=None, description="Professional license number")
    active: bool = Field(default=True, description="Whether the practitioner is active")
    first_name: str = Field(..., description="Given name")
    last_name: str = Field(..., description="Family name")
    specialty: str = Field(..., description="Clinical specialty")
    qualification: str = Field(..., description="Professional qualification")
    dea_number: Optional[str] = Field(default=None, description="DEA registration number")
    npi_number: Optional[str] = Field(default=None, description="National Provider Identifier")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    email: Optional[str] = Field(default=None, description="Email address")
    organization_id: Optional[str] = Field(default=None, description="Primary practice organization")
    created_at: str = Field(..., description="Record creation timestamp")


class Organization(BaseModel):
    organization_id: str = Field(..., description="Unique organization identifier")
    name: str = Field(..., description="Organization name")
    type: str = Field(..., description="Type of facility")
    active: bool = Field(default=True, description="Whether the organization is active")
    address_line: Optional[str] = Field(default=None, description="Street address")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="2-char state code")
    postal_code: Optional[str] = Field(default=None, description="Postal code")
    phone: Optional[str] = Field(default=None, description="Contact phone")
    email: Optional[str] = Field(default=None, description="Email address")
    npi_number: Optional[str] = Field(default=None, description="Organizational NPI")
    created_at: str = Field(..., description="Record creation timestamp")


class Appointment(BaseModel):
    appointment_id: str = Field(..., description="Unique appointment identifier")
    status: str = Field(default="proposed", description="Current appointment status")
    patient_id: str = Field(..., description="Patient ID")
    practitioner_id: str = Field(..., description="Practitioner ID")
    organization_id: str = Field(..., description="Organization ID")
    start_time: str = Field(..., description="Scheduled start datetime")
    end_time: str = Field(..., description="Scheduled end datetime")
    minutes_duration: int = Field(default=30, description="Duration in minutes")
    appointment_type: str = Field(default="routine", description="Type of appointment")
    reason_code: Optional[str] = Field(default=None, description="Reason for appointment")
    description: str = Field(default="", description="Free-text description")
    slot_id: Optional[str] = Field(default=None, description="Reference to a time slot")
    created_at: str = Field(..., description="Creation timestamp")
    encounter_id: Optional[str] = Field(default=None, description="Linked encounter ID")


class Encounter(BaseModel):
    encounter_id: str = Field(..., description="Unique encounter identifier")
    status: str = Field(default="planned", description="Current encounter status")
    class_: str = Field(default="outpatient", description="Classification of the encounter")
    type: str = Field(default="General examination", description="Specific encounter type")
    priority: int = Field(default=3, ge=1, le=5, description="Urgency (1=highest)")
    patient_id: str = Field(..., description="Patient ID")
    practitioner_id: str = Field(..., description="Primary practitioner ID")
    organization_id: str = Field(..., description="Service provider organization ID")
    appointment_id: Optional[str] = Field(default=None, description="Appointment ID")
    actual_start_time: Optional[str] = Field(default=None, description="When encounter actually began")
    actual_end_time: Optional[str] = Field(default=None, description="When encounter actually ended")
    reason_code: Optional[str] = Field(default=None, description="ICD-10 reason code")
    diagnosis_code: Optional[str] = Field(default=None, description="Primary diagnosis ICD-10 code")
    subject_status: Optional[str] = Field(default=None, description="Patient-specific status within encounter")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class Condition_(BaseModel):
    condition_id: str = Field(..., description="Unique condition identifier")
    patient_id: str = Field(..., description="Patient ID")
    encounter_id: Optional[str] = Field(default=None, description="Encounter where diagnosed")
    code: str = Field(..., description="ICD-10 diagnosis code")
    display_name: str = Field(..., description="Human-readable diagnosis name")
    clinical_status: str = Field(default="active", description="Clinical status")
    verification_status: str = Field(default="confirmed", description="Verification level")
    severity: str = Field(default="moderate", description="Severity")
    onset_date: str = Field(..., description="When condition began")
    recorded_date: str = Field(..., description="When condition was recorded")
    abatement_date: Optional[str] = Field(default=None, description="When condition resolved")
    notes: str = Field(default="", description="Clinical notes")


class MedicationRequest(BaseModel):
    medication_request_id: str = Field(..., description="Unique identifier")
    status: str = Field(default="draft", description="Current status")
    intent: str = Field(default="order", description="Clinical intent")
    category: str = Field(default="outpatient", description="Prescribing context")
    priority: str = Field(default="routine", description="Urgency")
    medication_code: str = Field(..., description="Medication code")
    medication_name: str = Field(..., description="Human-readable medication name")
    patient_id: str = Field(..., description="Patient ID")
    practitioner_id: str = Field(..., description="Prescribing practitioner ID")
    encounter_id: Optional[str] = Field(default=None, description="Encounter context")
    organization_id: Optional[str] = Field(default=None, description="Prescribing organization ID")
    dosage_instruction: str = Field(..., description="Dosage instructions")
    dosage_quantity: float = Field(default=1, gt=0, description="Quantity per dose")
    dosage_unit: str = Field(default="tablet", description="Unit of dosage")
    dosage_frequency: str = Field(default="twice_daily", description="Frequency of administration")
    dosage_route: str = Field(default="oral", description="Route of administration")
    quantity_per_dispense: int = Field(default=30, ge=1, le=1000, description="Amount per fill")
    number_of_refills: int = Field(default=0, ge=0, le=12, description="Number of refills authorized")
    validity_period_start: str = Field(..., description="When Rx becomes valid")
    validity_period_end: str = Field(..., description="When Rx expires")
    substitution_allowed: bool = Field(default=True, description="Generic substitution permitted")
    course_of_therapy_type: str = Field(default="acute", description="Therapeutic context")
    reason_code: Optional[str] = Field(default=None, description="ICD-10 diagnosis code")
    authored_on: str = Field(..., description="When the request was authored")
    prior_prescription_id: Optional[str] = Field(default=None, description="Previous Rx being replaced")
    dea_schedule: str = Field(default="None", description="DEA controlled substance schedule")
    requires_prior_auth: bool = Field(default=False, description="Prior authorization needed")
    prior_auth_status: str = Field(default="not_required", description="Prior authorization status")
    created_at: str = Field(..., description="Creation timestamp")
    updated_at: str = Field(..., description="Last update timestamp")


class MedicationDispense(BaseModel):
    dispense_id: str = Field(..., description="Unique dispense identifier")
    status: str = Field(default="preparation", description="Current status")
    medication_request_id: str = Field(..., description="MedicationRequest being filled")
    patient_id: str = Field(..., description="Patient receiving medication")
    dispenser_organization_id: str = Field(..., description="Pharmacy organization ID")
    practitioner_id: Optional[str] = Field(default=None, description="Pharmacist who dispensed")
    quantity_dispensed: int = Field(..., ge=1, le=1000, description="Number of units dispensed")
    days_supply: int = Field(default=30, ge=1, le=90, description="Expected duration of supply")
    when_prepared: str = Field(..., description="When dispensing was prepared")
    when_handed_over: Optional[str] = Field(default=None, description="When handed to patient")
    note: str = Field(default="", description="Dispensing notes")
    substitution_performed: bool = Field(default=False, description="Generic substitution done")
    substituted_medication: Optional[str] = Field(default=None, description="Substituted medication name")
    created_at: str = Field(..., description="Creation timestamp")


class Observation(BaseModel):
    observation_id: str = Field(..., description="Unique observation identifier")
    status: str = Field(default="registered", description="Current status")
    category: str = Field(default="laboratory", description="Category of observation")
    code: str = Field(..., description="LOINC code")
    display_name: str = Field(..., description="Human-readable name")
    patient_id: str = Field(..., description="Patient ID")
    encounter_id: Optional[str] = Field(default=None, description="Encounter context")
    practitioner_id: Optional[str] = Field(default=None, description="Clinician who ordered")
    value_quantity: Optional[float] = Field(default=None, description="Numeric result value")
    value_unit: Optional[str] = Field(default=None, description="Unit of measure")
    value_string: Optional[str] = Field(default=None, description="Textual result value")
    value_code: Optional[str] = Field(default=None, description="Coded result")
    interpretation: str = Field(default="normal", description="Interpretation of result")
    reference_range_low: Optional[float] = Field(default=None, description="Lower bound of reference range")
    reference_range_high: Optional[float] = Field(default=None, description="Upper bound of reference range")
    issued_date: str = Field(..., description="When observation was issued")
    effective_date_time: str = Field(..., description="When observation was made")
    notes: str = Field(default="", description="Clinical notes")


class Coverage(BaseModel):
    coverage_id: str = Field(..., description="Unique coverage identifier")
    patient_id: str = Field(..., description="Insured patient ID")
    payer_organization_id: str = Field(..., description="Insurance company organization ID")
    relationship: str = Field(default="insured", description="Relationship to subscriber")
    subscriber_id: Optional[str] = Field(default=None, description="Member/group ID")
    subscriber_name: Optional[str] = Field(default=None, description="Name of subscriber")
    network: str = Field(default="unknown", description="Network status")
    plan_name: Optional[str] = Field(default=None, description="Insurance plan name")
    plan_type: str = Field(default="ppo", description="Type of insurance plan")
    period_start: str = Field(..., description="Coverage start date")
    period_end: str = Field(..., description="Coverage end date")
    deductible_remaining: float = Field(default=0, ge=0, description="Remaining annual deductible")
    out_of_pocket_remaining: float = Field(default=0, ge=0, description="Remaining out-of-pocket maximum")
    copay_amount: float = Field(default=0, ge=0, description="Standard copay per visit")
    active: bool = Field(default=True, description="Whether coverage is currently active")
    created_at: str = Field(..., description="Record creation timestamp")


class AllergyIntolerance(BaseModel):
    allergy_id: str = Field(..., description="Unique allergy identifier")
    patient_id: str = Field(..., description="Patient with the allergy")
    substance: str = Field(..., description="Allergen substance")
    clinical_status: str = Field(default="active", description="Clinical status")
    verification_status: str = Field(default="confirmed", description="Verification status")
    type: str = Field(default="allergy", description="Allergy or intolerance")
    category: str = Field(default="medication", description="Category of substance")
    criticality: str = Field(default="high", description="Risk of harm")
    reaction: Optional[str] = Field(default=None, description="Description of typical reaction")
    onset_date: Optional[str] = Field(default=None, description="When allergy first identified")
    recorded_date: str = Field(..., description="When allergy was recorded")
    notes: str = Field(default="", description="Clinical notes")


class Consent(BaseModel):
    consent_id: str = Field(..., description="Unique consent identifier")
    patient_id: str = Field(..., description="Patient giving/withholding consent")
    status: str = Field(default="draft", description="Current consent status")
    scope: str = Field(default="treatment", description="Scope of consent")
    category: str = Field(default="opt-in", description="Type of consent")
    policy_text: Optional[str] = Field(default=None, description="Description of what was agreed to")
    provision_type: str = Field(default="permit", description="Permit or deny")
    provision_actions: str = Field(default="all", description="Specific actions covered")
    provision_purpose: str = Field(default="treatment", description="Purpose of use")
    start_date: Optional[str] = Field(default=None, description="When consent becomes effective")
    end_date: Optional[str] = Field(default=None, description="When consent expires")
    signed_date: Optional[str] = Field(default=None, description="When patient signed")
    created_at: str = Field(..., description="Record creation timestamp")


# ---------------------------------------------------------------------------
# Main configuration model
# ---------------------------------------------------------------------------

class HealthBridgeConfig(BaseModel):
    """Top-level state for the HealthBridge EHR system."""

    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current simulation time (ISO 8601)")

    # ID counters
    next_patient_number: int = Field(default=100, ge=1)
    next_practitioner_number: int = Field(default=100, ge=1)
    next_organization_number: int = Field(default=100, ge=1)
    next_appointment_number: int = Field(default=100, ge=1)
    next_encounter_number: int = Field(default=100, ge=1)
    next_condition_number: int = Field(default=100, ge=1)
    next_medication_request_number: int = Field(default=100, ge=1)
    next_dispense_number: int = Field(default=100, ge=1)
    next_observation_number: int = Field(default=100, ge=1)
    next_coverage_number: int = Field(default=100, ge=1)
    next_allergy_number: int = Field(default=100, ge=1)
    next_consent_number: int = Field(default=100, ge=1)
    next_auth_number: int = Field(default=100, ge=1)

    # Entity stores
    patients: Dict[str, Patient] = Field(default={})
    practitioners: Dict[str, Practitioner] = Field(default={})
    organizations: Dict[str, Organization] = Field(default={})
    appointments: Dict[str, Appointment] = Field(default={})
    encounters: Dict[str, Encounter] = Field(default={})
    conditions: Dict[str, Condition_] = Field(default={})
    medication_requests: Dict[str, MedicationRequest] = Field(default={})
    medication_dispenses: Dict[str, MedicationDispense] = Field(default={})
    observations: Dict[str, Observation] = Field(default={})
    coverages: Dict[str, Coverage] = Field(default={})
    allergies: Dict[str, AllergyIntolerance] = Field(default={})
    consents: Dict[str, Consent] = Field(default={})

    # Tracking: cumulative fills per MedicationRequest
    medication_fill_counts: Dict[str, int] = Field(default={})

    # Prior authorization tracking
    prior_auth_records: Dict[str, Dict[str, Any]] = Field(default={})

    # Seed flag
    _seeded: bool = False

    @field_validator("current_time")
    @classmethod
    def _check_time_format(cls, v: str) -> str:
        if not v or not isinstance(v, str):
            raise ValueError("current_time must be a non-empty string")
        return v


DATABASE_SCHEMA = [
    Patient, Practitioner, Organization, Appointment, Encounter,
    Condition_, MedicationRequest, MedicationDispense, Observation,
    Coverage, AllergyIntolerance, Consent, HealthBridgeConfig,
]


# ===========================================================================
# Environment class
# ===========================================================================

class HealthBridge:
    """Electronic Health Records and Practice Management platform."""

    def __init__(self, config: dict):
        self.config = HealthBridgeConfig(**config)
        # Seed reference organizations and practitioners if stores are empty
        if not self.config.organizations:
            self._seed_data()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _gen_id(self, prefix: str, counter_attr: str) -> str:
        """Generate a deterministic ID and increment the counter."""
        num = getattr(self.config, counter_attr)
        setattr(self.config, counter_attr, num + 1)
        return f"{prefix}{num}"

    def _utc_str_lt(self, a: str, b: str) -> bool:
        """Compare two ISO 8601 timestamps lexicographically."""
        return a < b

    def _utc_str_le(self, a: str, b: str) -> bool:
        return a <= b

    def _utc_str_gt(self, a: str, b: str) -> bool:
        return a > b

    def _utc_str_ge(self, a: str, b: str) -> bool:
        return a >= b

    def _hours_from_now(self, hours: float) -> str:
        """Return a time string that is `hours` ahead of current_time.
        Simplified: only handles hours offset, returns same TZ format.
        """
        # Parse YYYY-MM-DDTHH:MM:SSZ
        t = self._now()
        # Very simple hour addition for the simulation
        import re as _re
        m = _re.match(r'(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z', t)
        if not m:
            return t  # fallback
        y, mo, d, h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6))
        total_minutes = int(h * 60 + mi + hours * 60)
        new_h = (total_minutes // 60) % 24
        new_mi = total_minutes % 60
        # Day rollover if hours push past midnight
        day_roll = (total_minutes // (24 * 60))
        if day_roll > 0:
            # Simple day addition (ignore month boundaries for sim)
            d += day_roll
        return f"{y:04d}-{mo:02d}-{d:02d}T{new_h:02d}:{new_mi:02d}:{s:02d}Z"

    def _date_str(self, dt_str: str) -> str:
        """Extract the date portion (YYYY-MM-DD) from a datetime string."""
        return dt_str[:10]

    def _days_between(self, later: str, earlier: str) -> int:
        """Approximate days between two date strings (YYYY-MM-DD)."""
        import datetime as _dt
        d1 = _dt.date.fromisoformat(later[:10])
        d2 = _dt.date.fromisoformat(earlier[:10])
        return (d1 - d2).days

    def _age_on(self, dob: str, reference_date: str) -> int:
        """Calculate age in years at reference_date."""
        import datetime as _dt
        born = _dt.date.fromisoformat(dob[:10])
        ref = _dt.date.fromisoformat(reference_date[:10])
        return ref.year - born.year - ((ref.month, ref.day) < (born.month, born.day))

    def _validate_email(self, email: str) -> bool:
        return '@' in email and '.' in email.split('@')[-1] and len(email) >= 5

    def _validate_dea(self, dea: str) -> bool:
        """DEA number: 2 letters + 7 digits."""
        return bool(re.match(r'^[A-Za-z]{2}\d{7}$', dea))

    def _validate_npi(self, npi: str) -> bool:
        return bool(re.match(r'^\d{10}$', npi))

    def _get_entity(self, store: str, entity_id: str):
        """Get an entity by ID or raise NotFoundError."""
        d = getattr(self.config, store)
        if entity_id not in d:
            raise NotFoundError(f"{store.rstrip('s')} '{entity_id}' not found")
        return d[entity_id]

    def _check_org_type(self, org_id: str, expected_type: str) -> Organization:
        org = self._get_entity("organizations", org_id)
        if org.type != expected_type:
            raise InvalidParameterError(f"Organization '{org_id}' must be of type '{expected_type}', got '{org.type}'")
        return org

    # ------------------------------------------------------------------
    # State transition maps
    # ------------------------------------------------------------------

    APPOINTMENT_TRANSITIONS = {
        "proposed": ["pending", "cancelled"],
        "pending": ["booked", "cancelled"],
        "booked": ["arrived", "cancelled", "noshow"],
        "arrived": ["fulfilled"],
        "fulfilled": ["entered-in-error"],
        "cancelled": [],
        "noshow": [],
        "entered-in-error": [],
    }

    ENCOUNTER_TRANSITIONS = {
        "planned": ["arrived", "cancelled", "discontinued"],
        "arrived": ["triaged", "cancelled", "discontinued"],
        "triaged": ["in-progress", "cancelled", "discontinued"],
        "in-progress": ["on-hold", "discharged", "completed", "cancelled", "discontinued"],
        "on-hold": ["in-progress", "cancelled", "discontinued"],
        "discharged": ["completed", "cancelled", "discontinued"],
        "completed": ["entered-in-error"],
        "cancelled": ["entered-in-error"],
        "discontinued": ["entered-in-error"],
        "entered-in-error": [],
    }

    MEDICATION_REQUEST_TRANSITIONS = {
        "draft": ["active", "cancelled"],
        "active": ["on-hold", "completed", "stopped", "cancelled"],
        "on-hold": ["active", "stopped", "cancelled"],
        "completed": ["entered-in-error"],
        "stopped": ["entered-in-error"],
        "cancelled": ["entered-in-error"],
        "entered-in-error": [],
        "unknown": [],
    }

    CONSENT_TRANSITIONS = {
        "draft": ["proposed", "cancelled"],
        "proposed": ["active", "rejected"],
        "active": ["rejected", "inactive"],
        "rejected": [],
        "inactive": [],
        "cancelled": [],
        "entered-in-error": [],
    }

    # ------------------------------------------------------------------
    # Seed data
    # ------------------------------------------------------------------

    def _seed_data(self):
        """Seed the environment with reference organizations and practitioners."""
        for org_data in SEED_ORGANIZATIONS:
            o = Organization(**org_data, created_at=self._now())
            self.config.organizations[o.organization_id] = o
        for prac_data in SEED_PRACTITIONERS:
            p = Practitioner(**prac_data, created_at=self._now())
            self.config.practitioners[p.practitioner_id] = p
        # Adjust counters past seed IDs
        self.config.next_organization_number = max(self.config.next_organization_number, 101)
        self.config.next_practitioner_number = max(self.config.next_practitioner_number, 101)
        self.config.next_patient_number = max(self.config.next_patient_number, 100)

    # ------------------------------------------------------------------
    # PATIENT TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_patient(
        self,
        first_name: str,
        last_name: str,
        date_of_birth: str,
        gender: str = "unknown",
        address_line: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        marital_status: str = "unknown",
        general_practitioner_id: Optional[str] = None,
        managing_organization_id: Optional[str] = None,
    ) -> dict:
        """Create a new Patient record.

        Args:
            first_name: Given name (1-100 chars).
            last_name: Family name (1-100 chars).
            date_of_birth: Date of birth in ISO 8601 (date). Must be in the past.
            gender: male, female, other, unknown.
            address_line: Street address.
            city: City.
            state: 2-character state code.
            postal_code: Postal code (5-10 chars).
            phone: Phone number (10-20 chars).
            email: Email address (valid email format).
            marital_status: never-married, married, divorced, widowed, separated, unknown.
            general_practitioner_id: Practitioner ID for primary care provider.
            managing_organization_id: Organization ID that maintains this record.

        Returns:
            Created Patient object as dict.
        """
        # Validation
        if not first_name or not isinstance(first_name, str) or len(first_name) > 100:
            raise InvalidParameterError("first_name must be 1-100 characters")
        if not last_name or not isinstance(last_name, str) or len(last_name) > 100:
            raise InvalidParameterError("last_name must be 1-100 characters")
        if not date_of_birth or date_of_birth > self._now()[:10]:
            raise InvalidParameterError("date_of_birth must be in the past")
        if gender not in ("male", "female", "other", "unknown"):
            raise InvalidParameterError(f"Invalid gender: {gender}")
        if marital_status not in ("never-married", "married", "divorced", "widowed", "separated", "unknown"):
            raise InvalidParameterError(f"Invalid marital_status: {marital_status}")
        if email and not self._validate_email(email):
            raise InvalidParameterError(f"Invalid email format: {email}")
        if state and (len(state) != 2 or not state.isalpha()):
            raise InvalidParameterError(f"Invalid state code: {state}")
        if postal_code and (len(postal_code) < 5 or len(postal_code) > 10):
            raise InvalidParameterError(f"Invalid postal_code length: {postal_code}")
        if phone and (len(phone) < 10 or len(phone) > 20):
            raise InvalidParameterError(f"Invalid phone length: {phone}")

        # Check references
        if general_practitioner_id:
            if general_practitioner_id not in self.config.practitioners:
                raise ReferenceNotFoundError(f"Practitioner '{general_practitioner_id}' not found")
        if managing_organization_id:
            if managing_organization_id not in self.config.organizations:
                raise ReferenceNotFoundError(f"Organization '{managing_organization_id}' not found")

        now = self._now()
        pid = self._gen_id("P-", "next_patient_number")
        patient = Patient(
            patient_id=pid,
            first_name=first_name,
            last_name=last_name,
            date_of_birth=date_of_birth,
            gender=gender,
            address_line=address_line or None,
            city=city or None,
            state=state or None,
            postal_code=postal_code or None,
            phone=phone or None,
            email=email or None,
            marital_status=marital_status,
            general_practitioner_id=general_practitioner_id,
            managing_organization_id=managing_organization_id,
            created_at=now,
            updated_at=now,
        )
        self.config.patients[pid] = patient
        return patient.model_dump()

    @tool
    def get_patient(self, patient_id: str) -> dict:
        """Retrieve a Patient by ID.

        Args:
            patient_id: Patient ID.

        Returns:
            Patient object as dict.
        """
        return self._get_entity("patients", patient_id).model_dump()

    @tool
    def search_patients(
        self,
        name: Optional[str] = None,
        date_of_birth: Optional[str] = None,
        phone: Optional[str] = None,
        active: Optional[bool] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search patients with filters. At least one filter required.

        Args:
            name: Partial name search (first or last).
            date_of_birth: Filter by date of birth (ISO date).
            phone: Filter by phone.
            active: Filter by active status.
            page: Page number (1-based).
            per_page: Results per page (max 100).

        Returns:
            Dict with 'results', 'total_count', 'page', 'per_page'.
        """
        if not any([name, date_of_birth, phone, active is not None]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for p in self.config.patients.values():
            if name and name.lower() not in p.first_name.lower() and name.lower() not in p.last_name.lower():
                continue
            if date_of_birth and p.date_of_birth != date_of_birth:
                continue
            if phone and p.phone != phone:
                continue
            if active is not None and p.active != active:
                continue
            results.append(p.model_dump())

        results.sort(key=lambda x: x["patient_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_patient(
        self,
        patient_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        address_line: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        marital_status: Optional[str] = None,
        active: Optional[bool] = None,
        general_practitioner_id: Optional[str] = None,
        managing_organization_id: Optional[str] = None,
        deceased: Optional[bool] = None,
        deceased_date_time: Optional[str] = None,
    ) -> dict:
        """Update mutable fields of a Patient.

        Args:
            patient_id: Patient ID to update.
            first_name: New first name.
            last_name: New last name.
            address_line: New address.
            city: New city.
            state: New state.
            postal_code: New postal code.
            phone: New phone.
            email: New email.
            marital_status: New marital status.
            active: New active status.
            general_practitioner_id: New PCP practitioner ID.
            managing_organization_id: New managing organization ID.
            deceased: Whether patient is deceased.
            deceased_date_time: Date/time of death (ISO 8601).

        Returns:
            Updated Patient object as dict.
        """
        patient = self._get_entity("patients", patient_id)

        if deceased is True and not deceased_date_time:
            raise InvalidParameterError("deceased_date_time is required when deceased=true")
        if deceased_date_time and deceased is not True:
            raise InvalidParameterError("deceased must be true when providing deceased_date_time")

        if first_name is not None:
            if not first_name or len(first_name) > 100:
                raise InvalidParameterError("Invalid first_name")
            patient.first_name = first_name
        if last_name is not None:
            if not last_name or len(last_name) > 100:
                raise InvalidParameterError("Invalid last_name")
            patient.last_name = last_name
        if address_line is not None:
            patient.address_line = address_line
        if city is not None:
            patient.city = city
        if state is not None:
            if len(state) != 2 or not state.isalpha():
                raise InvalidParameterError(f"Invalid state: {state}")
            patient.state = state
        if postal_code is not None:
            if len(postal_code) < 5 or len(postal_code) > 10:
                raise InvalidParameterError("Invalid postal_code")
            patient.postal_code = postal_code
        if phone is not None:
            if len(phone) < 10 or len(phone) > 20:
                raise InvalidParameterError("Invalid phone")
            patient.phone = phone
        if email is not None:
            if not self._validate_email(email):
                raise InvalidParameterError("Invalid email")
            patient.email = email
        if marital_status is not None:
            if marital_status not in ("never-married", "married", "divorced", "widowed", "separated", "unknown"):
                raise InvalidParameterError(f"Invalid marital_status: {marital_status}")
            patient.marital_status = marital_status
        if active is not None:
            patient.active = active
        if general_practitioner_id is not None:
            if general_practitioner_id and general_practitioner_id not in self.config.practitioners:
                raise ReferenceNotFoundError(f"Practitioner '{general_practitioner_id}' not found")
            patient.general_practitioner_id = general_practitioner_id
        if managing_organization_id is not None:
            if managing_organization_id and managing_organization_id not in self.config.organizations:
                raise ReferenceNotFoundError(f"Organization '{managing_organization_id}' not found")
            patient.managing_organization_id = managing_organization_id
        if deceased is not None:
            patient.deceased = deceased
        if deceased_date_time is not None:
            patient.deceased_date_time = deceased_date_time

        patient.updated_at = self._now()
        return patient.model_dump()

    @tool
    def delete_patient(self, patient_id: str) -> dict:
        """Soft-delete a patient (set active=false).

        Args:
            patient_id: Patient ID to delete.

        Returns:
            Dict with deleted=true and patient_id.
        """
        patient = self._get_entity("patients", patient_id)

        # Check D9: active appointments, open encounters, active medication requests
        for apt in self.config.appointments.values():
            if apt.patient_id == patient_id and apt.status in ("proposed", "pending", "booked"):
                raise ConflictError(f"Patient '{patient_id}' has active appointment '{apt.appointment_id}'")
        for enc in self.config.encounters.values():
            if enc.patient_id == patient_id and enc.status not in ("completed", "cancelled", "discontinued", "entered-in-error"):
                raise ConflictError(f"Patient '{patient_id}' has open encounter '{enc.encounter_id}'")
        for mr in self.config.medication_requests.values():
            if mr.patient_id == patient_id and mr.status == "active":
                raise ConflictError(f"Patient '{patient_id}' has active medication request '{mr.medication_request_id}'")

        patient.active = False
        patient.updated_at = self._now()
        return {"deleted": True, "patient_id": patient_id}

    # ------------------------------------------------------------------
    # PRACTITIONER TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_practitioner(
        self,
        first_name: str,
        last_name: str,
        specialty: str,
        qualification: str,
        dea_number: Optional[str] = None,
        npi_number: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        organization_id: Optional[str] = None,
    ) -> dict:
        """Create a new Practitioner.

        Args:
            first_name: Given name.
            last_name: Family name.
            specialty: Clinical specialty.
            qualification: Professional qualification.
            dea_number: DEA registration number (2 letters + 7 digits).
            npi_number: NPI (10 digits).
            phone: Contact phone.
            email: Email.
            organization_id: Primary organization ID.

        Returns:
            Created Practitioner object as dict.
        """
        if not first_name or not last_name:
            raise InvalidParameterError("first_name and last_name are required")
        if dea_number and not self._validate_dea(dea_number):
            raise InvalidParameterError(f"Invalid DEA number format: {dea_number}")
        if npi_number and not self._validate_npi(npi_number):
            raise InvalidParameterError(f"Invalid NPI format: {npi_number}")
        if email and not self._validate_email(email):
            raise InvalidParameterError(f"Invalid email: {email}")
        if organization_id and organization_id not in self.config.organizations:
            raise ReferenceNotFoundError(f"Organization '{organization_id}' not found")

        now = self._now()
        pid = self._gen_id("PR-", "next_practitioner_number")
        prac = Practitioner(
            practitioner_id=pid,
            first_name=first_name,
            last_name=last_name,
            specialty=specialty,
            qualification=qualification,
            dea_number=dea_number,
            npi_number=npi_number,
            phone=phone,
            email=email,
            organization_id=organization_id,
            created_at=now,
        )
        self.config.practitioners[pid] = prac
        return prac.model_dump()

    @tool
    def get_practitioner(self, practitioner_id: str) -> dict:
        """Retrieve a Practitioner by ID.

        Args:
            practitioner_id: Practitioner ID.

        Returns:
            Practitioner object as dict.
        """
        return self._get_entity("practitioners", practitioner_id).model_dump()

    @tool
    def search_practitioners(
        self,
        name: Optional[str] = None,
        specialty: Optional[str] = None,
        organization_id: Optional[str] = None,
        active: Optional[bool] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search practitioners with filters.

        Args:
            name: Partial name search.
            specialty: Filter by specialty.
            organization_id: Filter by organization.
            active: Filter by active status.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([name, specialty, organization_id, active is not None]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for p in self.config.practitioners.values():
            if name and name.lower() not in p.first_name.lower() and name.lower() not in p.last_name.lower():
                continue
            if specialty and p.specialty != specialty:
                continue
            if organization_id and p.organization_id != organization_id:
                continue
            if active is not None and p.active != active:
                continue
            results.append(p.model_dump())

        results.sort(key=lambda x: x["practitioner_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_practitioner(
        self,
        practitioner_id: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        specialty: Optional[str] = None,
        qualification: Optional[str] = None,
        dea_number: Optional[str] = None,
        npi_number: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        organization_id: Optional[str] = None,
        active: Optional[bool] = None,
    ) -> dict:
        """Update mutable fields of a Practitioner.

        Args:
            practitioner_id: Practitioner ID.
            first_name: New first name.
            last_name: New last name.
            specialty: New specialty.
            qualification: New qualification.
            dea_number: New DEA number.
            npi_number: New NPI.
            phone: New phone.
            email: New email.
            organization_id: New organization ID.
            active: New active status.

        Returns:
            Updated Practitioner object as dict.
        """
        prac = self._get_entity("practitioners", practitioner_id)

        if dea_number is not None and dea_number and not self._validate_dea(dea_number):
            raise InvalidParameterError(f"Invalid DEA number: {dea_number}")
        if npi_number is not None and npi_number and not self._validate_npi(npi_number):
            raise InvalidParameterError(f"Invalid NPI: {npi_number}")
        if email is not None and not self._validate_email(email):
            raise InvalidParameterError(f"Invalid email: {email}")
        if organization_id is not None and organization_id not in self.config.organizations:
            raise ReferenceNotFoundError(f"Organization '{organization_id}' not found")

        if first_name is not None:
            prac.first_name = first_name
        if last_name is not None:
            prac.last_name = last_name
        if specialty is not None:
            prac.specialty = specialty
        if qualification is not None:
            prac.qualification = qualification
        if dea_number is not None:
            prac.dea_number = dea_number
        if npi_number is not None:
            prac.npi_number = npi_number
        if phone is not None:
            prac.phone = phone
        if email is not None:
            prac.email = email
        if organization_id is not None:
            prac.organization_id = organization_id
        if active is not None:
            prac.active = active

        return prac.model_dump()

    @tool
    def delete_practitioner(self, practitioner_id: str) -> dict:
        """Soft-delete a practitioner (set active=false).

        Args:
            practitioner_id: Practitioner ID.

        Returns:
            Dict with deleted=true and practitioner_id.
        """
        prac = self._get_entity("practitioners", practitioner_id)

        # Check D9: active patients, upcoming appointments, active encounters
        for pat in self.config.patients.values():
            if pat.general_practitioner_id == practitioner_id and pat.active:
                raise ConflictError(f"Practitioner '{practitioner_id}' is general_practitioner for active patient '{pat.patient_id}'")
        for apt in self.config.appointments.values():
            if apt.practitioner_id == practitioner_id and apt.status in ("proposed", "pending", "booked"):
                raise ConflictError(f"Practitioner '{practitioner_id}' has upcoming appointment '{apt.appointment_id}'")
        for enc in self.config.encounters.values():
            if enc.practitioner_id == practitioner_id and enc.status not in ("completed", "cancelled", "discontinued", "entered-in-error"):
                raise ConflictError(f"Practitioner '{practitioner_id}' has active encounter '{enc.encounter_id}'")

        prac.active = False
        return {"deleted": True, "practitioner_id": practitioner_id}

    # ------------------------------------------------------------------
    # ORGANIZATION TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_organization(
        self,
        name: str,
        type: str,
        address_line: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        npi_number: Optional[str] = None,
    ) -> dict:
        """Create a new Organization.

        Args:
            name: Organization name (unique, 1-200 chars).
            type: clinic, hospital, pharmacy, laboratory, nursing_home, insurance.
            address_line: Street address.
            city: City.
            state: 2-char state code.
            postal_code: Postal code.
            phone: Phone.
            email: Email.
            npi_number: Organizational NPI (10 digits).

        Returns:
            Created Organization object as dict.
        """
        if not name or len(name) > 200:
            raise InvalidParameterError("name must be 1-200 characters")
        valid_types = {"clinic", "hospital", "pharmacy", "laboratory", "nursing_home", "insurance"}
        if type not in valid_types:
            raise InvalidParameterError(f"Invalid type '{type}'. Must be one of: {', '.join(sorted(valid_types))}")

        # Check unique name
        for org in self.config.organizations.values():
            if org.name.lower() == name.lower():
                raise DuplicateNameError(f"Organization with name '{name}' already exists")

        if npi_number and not self._validate_npi(npi_number):
            raise InvalidParameterError(f"Invalid NPI: {npi_number}")
        if email and not self._validate_email(email):
            raise InvalidParameterError(f"Invalid email: {email}")
        if state and (len(state) != 2 or not state.isalpha()):
            raise InvalidParameterError(f"Invalid state: {state}")

        now = self._now()
        oid = self._gen_id("ORG-", "next_organization_number")
        org = Organization(
            organization_id=oid,
            name=name,
            type=type,
            address_line=address_line,
            city=city,
            state=state,
            postal_code=postal_code,
            phone=phone,
            email=email,
            npi_number=npi_number,
            created_at=now,
        )
        self.config.organizations[oid] = org
        return org.model_dump()

    @tool
    def get_organization(self, organization_id: str) -> dict:
        """Retrieve an Organization by ID.

        Args:
            organization_id: Organization ID.

        Returns:
            Organization object as dict.
        """
        return self._get_entity("organizations", organization_id).model_dump()

    @tool
    def search_organizations(
        self,
        name: Optional[str] = None,
        type: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        active: Optional[bool] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search organizations with filters.

        Args:
            name: Partial name match.
            type: Filter by organization type.
            city: Filter by city.
            state: Filter by state.
            active: Filter by active status.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([name, type, city, state, active is not None]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for org in self.config.organizations.values():
            if name and name.lower() not in org.name.lower():
                continue
            if type and org.type != type:
                continue
            if city and org.city != city:
                continue
            if state and org.state != state:
                continue
            if active is not None and org.active != active:
                continue
            results.append(org.model_dump())

        results.sort(key=lambda x: x["organization_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_organization(
        self,
        organization_id: str,
        name: Optional[str] = None,
        type: Optional[str] = None,
        address_line: Optional[str] = None,
        city: Optional[str] = None,
        state: Optional[str] = None,
        postal_code: Optional[str] = None,
        phone: Optional[str] = None,
        email: Optional[str] = None,
        npi_number: Optional[str] = None,
        active: Optional[bool] = None,
    ) -> dict:
        """Update mutable fields of an Organization.

        Args:
            organization_id: Organization ID.
            name: New name (must be unique).
            type: New type.
            address_line: New address.
            city: New city.
            state: New state.
            postal_code: New postal code.
            phone: New phone.
            email: New email.
            npi_number: New NPI.
            active: New active status.

        Returns:
            Updated Organization object as dict.
        """
        org = self._get_entity("organizations", organization_id)

        if name is not None:
            if not name or len(name) > 200:
                raise InvalidParameterError("name must be 1-200 characters")
            for o in self.config.organizations.values():
                if o.organization_id != organization_id and o.name.lower() == name.lower():
                    raise DuplicateNameError(f"Organization with name '{name}' already exists")
            org.name = name
        if type is not None:
            valid_types = {"clinic", "hospital", "pharmacy", "laboratory", "nursing_home", "insurance"}
            if type not in valid_types:
                raise InvalidParameterError(f"Invalid type: {type}")
            org.type = type
        if address_line is not None:
            org.address_line = address_line
        if city is not None:
            org.city = city
        if state is not None:
            if len(state) != 2 or not state.isalpha():
                raise InvalidParameterError(f"Invalid state: {state}")
            org.state = state
        if postal_code is not None:
            org.postal_code = postal_code
        if phone is not None:
            org.phone = phone
        if email is not None:
            if not self._validate_email(email):
                raise InvalidParameterError(f"Invalid email: {email}")
            org.email = email
        if npi_number is not None:
            if npi_number and not self._validate_npi(npi_number):
                raise InvalidParameterError(f"Invalid NPI: {npi_number}")
            org.npi_number = npi_number
        if active is not None:
            org.active = active

        return org.model_dump()

    @tool
    def delete_organization(self, organization_id: str) -> dict:
        """Soft-delete an organization (set active=false).

        Args:
            organization_id: Organization ID.

        Returns:
            Dict with deleted=true and organization_id.
        """
        org = self._get_entity("organizations", organization_id)

        # Check D9
        for prac in self.config.practitioners.values():
            if prac.organization_id == organization_id and prac.active:
                raise ConflictError(f"Organization '{organization_id}' has active practitioner '{prac.practitioner_id}'")
        for enc in self.config.encounters.values():
            if enc.organization_id == organization_id and enc.status not in ("completed", "cancelled", "discontinued", "entered-in-error"):
                raise ConflictError(f"Organization '{organization_id}' has open encounter '{enc.encounter_id}'")
        for apt in self.config.appointments.values():
            if apt.organization_id == organization_id and apt.status in ("proposed", "pending", "booked", "arrived"):
                raise ConflictError(f"Organization '{organization_id}' has pending appointment '{apt.appointment_id}'")

        org.active = False
        return {"deleted": True, "organization_id": organization_id}

    # ------------------------------------------------------------------
    # APPOINTMENT TOOLS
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
        reason_code: Optional[str] = None,
        description: str = "",
    ) -> dict:
        """Create an Appointment in 'proposed' status.

        Args:
            patient_id: Patient ID (must exist, active).
            practitioner_id: Practitioner ID (must exist, active).
            organization_id: Organization ID (must exist, active).
            start_time: Start datetime ISO 8601, must be at least 15 min in future.
            minutes_duration: Duration in minutes (5-240).
            appointment_type: routine, followup, urgent, checkup, consultation, procedure, virtual.
            reason_code: ICD-10 code or reason text.
            description: Free text (0-500 chars).

        Returns:
            Created Appointment object as dict.
        """
        # Validate references
        patient = self._get_entity("patients", patient_id)
        if not patient.active:
            raise InvalidParameterError(f"Patient '{patient_id}' is not active")
        prac = self._get_entity("practitioners", practitioner_id)
        if not prac.active:
            raise InvalidParameterError(f"Practitioner '{practitioner_id}' is not active")
        org = self._get_entity("organizations", organization_id)
        if not org.active:
            raise InvalidParameterError(f"Organization '{organization_id}' is not active")

        # D2: practitioner must be associated with organization
        if prac.organization_id != organization_id:
            raise PractitionerrOrgMismatchError(
                f"Practitioner '{practitioner_id}' belongs to organization '{prac.organization_id}', "
                f"not '{organization_id}'"
            )

        # G10: start_time at least 15 min in future
        if self._utc_str_le(start_time, self._now()):
            raise InvalidParameterError("start_time must be at least 15 minutes in the future")

        # Duration caps (C2, G37, G38)
        if minutes_duration < 5 or minutes_duration > 240:
            raise InvalidParameterError("minutes_duration must be between 5 and 240")
        if appointment_type in ("routine", "checkup") and minutes_duration > 60:
            raise InvalidParameterError(f"Appointments of type '{appointment_type}' cannot exceed 60 minutes")
        if appointment_type == "procedure" and minutes_duration > 240:
            raise InvalidParameterError("Procedure appointments cannot exceed 240 minutes")

        # Compute end_time - simplified: just add minutes
        import re as _re
        m = _re.match(r'(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z', start_time)
        if not m:
            raise InvalidParameterError("start_time must be ISO 8601 format YYYY-MM-DDTHH:MM:SSZ")
        y, mo, d, h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6))
        total_min = h * 60 + mi + minutes_duration
        end_h = (total_min // 60) % 24
        end_mi = total_min % 60
        end_d = d + (total_min // (24 * 60))
        end_time = f"{y:04d}-{mo:02d}-{end_d:02d}T{end_h:02d}:{end_mi:02d}:{s:02d}Z"

        # G12: check for schedule conflicts (practitioner overlapping)
        for apt in self.config.appointments.values():
            if apt.practitioner_id == practitioner_id and apt.status not in ("cancelled", "noshow", "entered-in-error"):
                # Check overlap: existing appointment that starts before new ends and ends after new starts
                if apt.start_time < end_time and apt.end_time > start_time:
                    raise ConflictError(f"Practitioner '{practitioner_id}' has overlapping appointment '{apt.appointment_id}'")

        now = self._now()
        aid = self._gen_id("APT-", "next_appointment_number")
        apt = Appointment(
            appointment_id=aid,
            status="proposed",
            patient_id=patient_id,
            practitioner_id=practitioner_id,
            organization_id=organization_id,
            start_time=start_time,
            end_time=end_time,
            minutes_duration=minutes_duration,
            appointment_type=appointment_type,
            reason_code=reason_code or None,
            description=description or "",
            created_at=now,
        )
        self.config.appointments[aid] = apt
        return apt.model_dump()

    @tool
    def get_appointment(self, appointment_id: str) -> dict:
        """Retrieve an Appointment by ID.

        Args:
            appointment_id: Appointment ID.

        Returns:
            Appointment object as dict.
        """
        return self._get_entity("appointments", appointment_id).model_dump()

    @tool
    def search_appointments(
        self,
        patient_id: Optional[str] = None,
        practitioner_id: Optional[str] = None,
        organization_id: Optional[str] = None,
        status: Optional[str] = None,
        start_date_from: Optional[str] = None,
        start_date_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search appointments with filters.

        Args:
            patient_id: Filter by patient.
            practitioner_id: Filter by practitioner.
            organization_id: Filter by organization.
            status: Filter by status.
            start_date_from: Start date range (ISO date).
            start_date_to: End date range (ISO date).
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([patient_id, practitioner_id, organization_id, status, start_date_from, start_date_to]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for apt in self.config.appointments.values():
            if patient_id and apt.patient_id != patient_id:
                continue
            if practitioner_id and apt.practitioner_id != practitioner_id:
                continue
            if organization_id and apt.organization_id != organization_id:
                continue
            if status and apt.status != status:
                continue
            if start_date_from and apt.start_time[:10] < start_date_from:
                continue
            if start_date_to and apt.start_time[:10] > start_date_to:
                continue
            results.append(apt.model_dump())

        results.sort(key=lambda x: x["appointment_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_appointment_status(self, appointment_id: str, status: str) -> dict:
        """Transition appointment status.

        Args:
            appointment_id: Appointment ID.
            status: New status (pending, booked, arrived, fulfilled, cancelled, noshow, entered-in-error).

        Returns:
            Updated Appointment (and Encounter if fulfilled) as dict.
        """
        apt = self._get_entity("appointments", appointment_id)

        valid_transitions = self.APPOINTMENT_TRANSITIONS.get(apt.status, [])
        if status not in valid_transitions:
            raise InvalidStateTransitionError(
                f"Cannot transition appointment '{appointment_id}' from '{apt.status}' to '{status}'"
            )

        apt.status = status

        # G14: fulfilled -> create Encounter
        result = apt.model_dump()
        if status == "fulfilled":
            enc = self._create_encounter_from_appointment(apt)
            apt.encounter_id = enc.encounter_id
            result["encounter"] = enc.model_dump()

        return result

    def _create_encounter_from_appointment(self, apt: Appointment) -> Encounter:
        """Create an Encounter from a fulfilled appointment."""
        now = self._now()
        eid = self._gen_id("ENC-", "next_encounter_number")
        enc = Encounter(
            encounter_id=eid,
            status="planned",
            class_="outpatient",
            type="General examination",
            priority=3,
            patient_id=apt.patient_id,
            practitioner_id=apt.practitioner_id,
            organization_id=apt.organization_id,
            appointment_id=apt.appointment_id,
            reason_code=apt.reason_code,
            created_at=now,
            updated_at=now,
        )
        self.config.encounters[eid] = enc
        return enc

    @tool
    def cancel_appointment(self, appointment_id: str, reason: str = "") -> dict:
        """Cancel an appointment (set status to cancelled).

        Args:
            appointment_id: Appointment ID.
            reason: Cancellation reason.

        Returns:
            Updated Appointment object as dict.
        """
        apt = self._get_entity("appointments", appointment_id)

        if apt.status in ("fulfilled", "cancelled", "entered-in-error"):
            raise InvalidStateTransitionError(
                f"Cannot cancel appointment '{appointment_id}' in status '{apt.status}'"
            )

        # R5: cancellation window (2 hours)
        cutoff = self._hours_from_now(2)
        if self._utc_str_lt(apt.start_time, cutoff):
            raise InvalidStateTransitionError(
                f"Appointment '{appointment_id}' is within 2 hours of start time. "
                "Use 'noshow' after start time passes instead."
            )

        apt.status = "cancelled"
        return apt.model_dump()

    @tool
    def check_availability(self, practitioner_id: str, organization_id: str, date: str) -> dict:
        """Return available time slots for a practitioner on a given date.

        Args:
            practitioner_id: Practitioner ID.
            organization_id: Organization ID.
            date: Date (YYYY-MM-DD) to check.

        Returns:
            Dict with slots array.
        """
        self._get_entity("practitioners", practitioner_id)
        self._get_entity("organizations", organization_id)

        # Generate slots: 8:00-17:00 in 30-min increments
        import re as _re
        slots = []
        booked_times = set()

        for apt in self.config.appointments.values():
            if (apt.practitioner_id == practitioner_id and
                apt.status not in ("cancelled", "noshow", "entered-in-error") and
                apt.start_time[:10] == date):
                booked_times.add(apt.start_time[11:16])

        for hour in range(8, 17):
            for minute in (0, 30):
                time_str = f"{hour:02d}:{minute:02d}"
                if time_str not in booked_times:
                    start = f"{date}T{time_str}:00Z"
                    # End = start + 30 min
                    total_min = hour * 60 + minute + 30
                    end_h = (total_min // 60) % 24
                    end_m = total_min % 60
                    end = f"{date}T{end_h:02d}:{end_m:02d}:00Z"
                    slots.append({"start_time": start, "end_time": end})

        return {"slots": slots}

    # ------------------------------------------------------------------
    # ENCOUNTER TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_encounter(
        self,
        patient_id: str,
        practitioner_id: str,
        organization_id: str,
        class_: str = "outpatient",
        type: str = "General examination",
        priority: int = 3,
        reason_code: Optional[str] = None,
        appointment_id: Optional[str] = None,
    ) -> dict:
        """Create an Encounter in 'planned' status.

        Args:
            patient_id: Patient ID (must be active).
            practitioner_id: Practitioner ID.
            organization_id: Organization ID.
            class_: inpatient, outpatient, ambulatory, emergency, home-health, virtual, other.
            type: Type of encounter.
            priority: 1-5, 1 highest.
            reason_code: ICD-10 reason code.
            appointment_id: Appointment ID to link (must be in 'arrived' status).

        Returns:
            Created Encounter object as dict.
        """
        patient = self._get_entity("patients", patient_id)
        if not patient.active:
            raise InvalidParameterError(f"Patient '{patient_id}' is not active")
        self._get_entity("practitioners", practitioner_id)
        self._get_entity("organizations", organization_id)

        valid_classes = {"inpatient", "outpatient", "ambulatory", "emergency", "home-health", "virtual", "other"}
        if class_ not in valid_classes:
            raise InvalidParameterError(f"Invalid class: {class_}")
        if priority < 1 or priority > 5:
            raise InvalidParameterError("priority must be 1-5")

        # C3: max concurrent active encounter of same class
        active_same_class = 0
        for enc in self.config.encounters.values():
            if enc.patient_id == patient_id and enc.class_ == class_ and enc.status == "in-progress":
                active_same_class += 1
        if active_same_class >= 1:
            raise ConflictError(f"Patient '{patient_id}' already has an active '{class_}' encounter")

        # G15: appointment linkage
        if appointment_id:
            apt = self._get_entity("appointments", appointment_id)
            if apt.status != "arrived":
                raise InvalidParameterError(
                    f"Appointment '{appointment_id}' must be in 'arrived' status, got '{apt.status}'"
                )
            apt.status = "fulfilled"
            apt.encounter_id = None  # will be set below

        now = self._now()
        eid = self._gen_id("ENC-", "next_encounter_number")
        enc = Encounter(
            encounter_id=eid,
            status="planned",
            class_=class_,
            type=type,
            priority=priority,
            patient_id=patient_id,
            practitioner_id=practitioner_id,
            organization_id=organization_id,
            appointment_id=appointment_id,
            reason_code=reason_code,
            created_at=now,
            updated_at=now,
        )
        self.config.encounters[eid] = enc

        if appointment_id:
            apt = self.config.appointments[appointment_id]
            apt.encounter_id = eid

        return enc.model_dump()

    @tool
    def get_encounter(self, encounter_id: str) -> dict:
        """Retrieve an Encounter by ID.

        Args:
            encounter_id: Encounter ID.

        Returns:
            Encounter object as dict.
        """
        return self._get_entity("encounters", encounter_id).model_dump()

    @tool
    def search_encounters(
        self,
        patient_id: Optional[str] = None,
        practitioner_id: Optional[str] = None,
        organization_id: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search encounters with filters.

        Args:
            patient_id: Filter by patient.
            practitioner_id: Filter by practitioner.
            organization_id: Filter by organization.
            status: Filter by status.
            date_from: Start of date range (ISO date).
            date_to: End of date range (ISO date).
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([patient_id, practitioner_id, organization_id, status, date_from, date_to]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for enc in self.config.encounters.values():
            if patient_id and enc.patient_id != patient_id:
                continue
            if practitioner_id and enc.practitioner_id != practitioner_id:
                continue
            if organization_id and enc.organization_id != organization_id:
                continue
            if status and enc.status != status:
                continue
            if date_from and enc.created_at[:10] < date_from:
                continue
            if date_to and enc.created_at[:10] > date_to:
                continue
            results.append(enc.model_dump())

        results.sort(key=lambda x: x["encounter_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_encounter_status(self, encounter_id: str, status: str) -> dict:
        """Transition encounter status.

        Args:
            encounter_id: Encounter ID.
            status: New status.

        Returns:
            Updated Encounter object as dict.
        """
        enc = self._get_entity("encounters", encounter_id)

        valid_transitions = self.ENCOUNTER_TRANSITIONS.get(enc.status, [])
        if status not in valid_transitions:
            raise InvalidStateTransitionError(
                f"Cannot transition encounter '{encounter_id}' from '{enc.status}' to '{status}'"
            )

        # G17: completing requires no active inpatient MRs
        if status == "completed":
            for mr in self.config.medication_requests.values():
                if mr.encounter_id == encounter_id and mr.category == "inpatient" and mr.status in ("draft", "active"):
                    raise InvalidStateTransitionError(
                        f"Encounter '{encounter_id}' has inpatient MedicationRequest '{mr.medication_request_id}' "
                        f"in status '{mr.status}'. Cannot complete."
                    )

        # G18: record timestamps
        now = self._now()
        if status in ("arrived", "in-progress") and enc.actual_start_time is None:
            enc.actual_start_time = now
        if status in ("completed", "cancelled") and enc.actual_end_time is None:
            enc.actual_end_time = now

        # G19: auto-stop inpatient MRs on completion/cancellation
        if status in ("completed", "cancelled"):
            for mr_id, mr in list(self.config.medication_requests.items()):
                if mr.encounter_id == encounter_id and mr.category == "inpatient" and mr.status == "active":
                    mr.status = "stopped"
                    mr.updated_at = now

        enc.status = status
        enc.updated_at = now
        return enc.model_dump()

    @tool
    def add_diagnosis_to_encounter(
        self,
        encounter_id: str,
        condition_id: str,
        use: str = "billing",
    ) -> dict:
        """Associate a Condition with an Encounter as a diagnosis.

        Args:
            encounter_id: Encounter ID.
            condition_id: Condition ID to associate.
            use: admission, billing, discharge, working.

        Returns:
            Updated Encounter object as dict.
        """
        enc = self._get_entity("encounters", encounter_id)
        cond = self._get_entity("conditions", condition_id)

        if enc.status not in ("in-progress", "discharged", "completed"):
            raise InvalidStateError(
                f"Encounter '{encounter_id}' is in status '{enc.status}', "
                "must be in-progress, discharged, or completed"
            )

        if cond.patient_id != enc.patient_id:
            raise MismatchedReferenceError(
                f"Condition '{condition_id}' belongs to patient '{cond.patient_id}', "
                f"but encounter '{encounter_id}' is for patient '{enc.patient_id}'"
            )

        # Update condition's encounter if not set
        if cond.encounter_id is None:
            cond.encounter_id = encounter_id

        enc.diagnosis_code = cond.code
        enc.updated_at = self._now()
        return enc.model_dump()

    # ------------------------------------------------------------------
    # CONDITION TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_condition(
        self,
        patient_id: str,
        encounter_id: Optional[str] = None,
        code: Optional[str] = None,
        clinical_status: str = "active",
        verification_status: str = "confirmed",
        severity: str = "moderate",
        onset_date: Optional[str] = None,
        notes: str = "",
    ) -> dict:
        """Create a Condition record.

        Args:
            patient_id: Patient ID.
            encounter_id: Encounter ID where diagnosed.
            code: Valid ICD-10 code.
            clinical_status: active, recurrence, relapse, inactive, remission, resolved.
            verification_status: unconfirmed, provisional, differential, confirmed, refuted, entered-in-error.
            severity: mild, moderate, severe.
            onset_date: Date when condition began (ISO date), must be in past.
            notes: Clinical notes (0-2000 chars).

        Returns:
            Created Condition object as dict.
        """
        patient = self._get_entity("patients", patient_id)
        if not patient.active:
            raise InvalidParameterError(f"Patient '{patient_id}' is not active")

        if not code:
            raise InvalidParameterError("code is required")
        if code not in ICD10_CODES:
            raise InvalidCodeError(f"Invalid ICD-10 code: '{code}'")

        if encounter_id:
            enc = self._get_entity("encounters", encounter_id)
            if enc.patient_id != patient_id:
                raise MismatchedReferenceError(
                    f"Encounter '{encounter_id}' belongs to patient '{enc.patient_id}', "
                    f"not '{patient_id}'"
                )

        if clinical_status not in ("active", "recurrence", "relapse", "inactive", "remission", "resolved"):
            raise InvalidParameterError(f"Invalid clinical_status: {clinical_status}")
        if verification_status not in ("unconfirmed", "provisional", "differential", "confirmed", "refuted", "entered-in-error"):
            raise InvalidParameterError(f"Invalid verification_status: {verification_status}")
        if severity not in ("mild", "moderate", "severe"):
            raise InvalidParameterError(f"Invalid severity: {severity}")
        if onset_date and onset_date > self._now()[:10]:
            raise InvalidParameterError("onset_date must be in the past")

        now = self._now()
        cid = self._gen_id("CND-", "next_condition_number")
        cond = Condition_(
            condition_id=cid,
            patient_id=patient_id,
            encounter_id=encounter_id,
            code=code,
            display_name=ICD10_CODES.get(code, code),
            clinical_status=clinical_status,
            verification_status=verification_status,
            severity=severity,
            onset_date=onset_date or now[:10],
            recorded_date=now,
            notes=notes,
        )
        self.config.conditions[cid] = cond
        return cond.model_dump()

    @tool
    def search_conditions(
        self,
        patient_id: Optional[str] = None,
        encounter_id: Optional[str] = None,
        code: Optional[str] = None,
        clinical_status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search conditions with filters.

        Args:
            patient_id: Filter by patient.
            encounter_id: Filter by encounter.
            code: Filter by ICD-10 code prefix.
            clinical_status: Filter by clinical status.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([patient_id, encounter_id, code, clinical_status]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for cond in self.config.conditions.values():
            if patient_id and cond.patient_id != patient_id:
                continue
            if encounter_id and cond.encounter_id != encounter_id:
                continue
            if code and not cond.code.startswith(code):
                continue
            if clinical_status and cond.clinical_status != clinical_status:
                continue
            results.append(cond.model_dump())

        results.sort(key=lambda x: x["condition_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_condition(
        self,
        condition_id: str,
        clinical_status: Optional[str] = None,
        severity: Optional[str] = None,
        verification_status: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Update mutable fields of a Condition.

        Args:
            condition_id: Condition ID.
            clinical_status: New clinical status.
            severity: New severity.
            verification_status: New verification status.
            notes: New notes.

        Returns:
            Updated Condition object as dict.
        """
        cond = self._get_entity("conditions", condition_id)

        if clinical_status is not None:
            if clinical_status not in ("active", "recurrence", "relapse", "inactive", "remission", "resolved"):
                raise InvalidParameterError(f"Invalid clinical_status: {clinical_status}")
            cond.clinical_status = clinical_status
        if severity is not None:
            if severity not in ("mild", "moderate", "severe"):
                raise InvalidParameterError(f"Invalid severity: {severity}")
            cond.severity = severity
        if verification_status is not None:
            if verification_status not in ("unconfirmed", "provisional", "differential", "confirmed", "refuted", "entered-in-error"):
                raise InvalidParameterError(f"Invalid verification_status: {verification_status}")
            cond.verification_status = verification_status
        if notes is not None:
            cond.notes = notes

        return cond.model_dump()

    @tool
    def delete_condition(self, condition_id: str) -> dict:
        """Soft-delete a condition.

        Args:
            condition_id: Condition ID.

        Returns:
            Dict with deleted=true and condition_id.
        """
        cond = self._get_entity("conditions", condition_id)
        cond.clinical_status = "resolved"
        return {"deleted": True, "condition_id": condition_id}

    # ------------------------------------------------------------------
    # MEDICATION REQUEST TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_medication_request(
        self,
        patient_id: str,
        practitioner_id: str,
        encounter_id: Optional[str] = None,
        organization_id: Optional[str] = None,
        medication_code: Optional[str] = None,
        intent: str = "order",
        priority: str = "routine",
        dosage_instruction: Optional[str] = None,
        dosage_quantity: float = 1,
        dosage_unit: str = "tablet",
        dosage_frequency: str = "twice_daily",
        dosage_route: str = "oral",
        quantity_per_dispense: int = 30,
        number_of_refills: int = 0,
        validity_period_start: Optional[str] = None,
        validity_period_end: Optional[str] = None,
        substitution_allowed: bool = True,
        course_of_therapy_type: str = "acute",
        reason_code: Optional[str] = None,
        prior_prescription_id: Optional[str] = None,
    ) -> dict:
        """Create a MedicationRequest in 'draft' status.

        Args:
            patient_id: Patient ID.
            practitioner_id: Prescribing practitioner ID.
            encounter_id: Encounter context (required if category=inpatient).
            organization_id: Prescribing organization ID.
            medication_code: Valid medication code from reference data.
            intent: proposal, plan, order.
            priority: routine, urgent, asap, stat.
            dosage_instruction: Dosage instructions (1-500 chars).
            dosage_quantity: Quantity per dose (>0).
            dosage_unit: tablet, capsule, mg, mcg, ml.
            dosage_frequency: once_daily, twice_daily, three_times_daily, four_times_daily, every_4_hours, every_6_hours, every_8_hours, as_needed.
            dosage_route: oral, topical, intravenous, intramuscular, subcutaneous, inhalation, sublingual, rectal, ophthalmic.
            quantity_per_dispense: Amount per fill (1-1000).
            number_of_refills: Number of refills (0-12).
            validity_period_start: Date when Rx becomes valid (ISO date).
            validity_period_end: Date when Rx expires (ISO date).
            substitution_allowed: Generic substitution allowed.
            course_of_therapy_type: continuous, acute, seasonal, PRN.
            reason_code: ICD-10 diagnosis code.
            prior_prescription_id: Previous Rx being replaced.

        Returns:
            Created MedicationRequest object as dict (with warnings).
        """
        # Validate references
        patient = self._get_entity("patients", patient_id)
        if not patient.active:
            raise InvalidParameterError(f"Patient '{patient_id}' is not active")
        prac = self._get_entity("practitioners", practitioner_id)
        if not prac.active:
            raise InvalidParameterError(f"Practitioner '{practitioner_id}' is not active")
        if organization_id:
            self._get_entity("organizations", organization_id)

        # Validate medication code
        if not medication_code or medication_code not in MEDICATIONS:
            raise InvalidCodeError(f"Invalid medication code: '{medication_code}'")
        med = MEDICATIONS[medication_code]

        # C1: age check
        if validity_period_start:
            age = self._age_on(patient.date_of_birth, validity_period_start)
        else:
            age = self._age_on(patient.date_of_birth, self._now()[:10])
        if age < med["minAge"]:
            raise InvalidParameterError(
                f"Patient age {age} is below minimum age {med['minAge']} for '{medication_code}'"
            )

        # C4: validity period constraints
        if not validity_period_start:
            validity_period_start = self._now()[:10]
        if not validity_period_end:
            validity_period_end = (self._now()[:10])  # will be adjusted below

        if self._utc_str_lt(validity_period_start[:10], self._now()[:10]):
            days_past = self._days_between(self._now()[:10], validity_period_start[:10])
            if days_past > 30:
                raise InvalidParameterError("validity_period_start cannot be more than 30 days in the past")
        if self._utc_str_le(validity_period_end[:10], validity_period_start[:10]):
            raise InvalidParameterError("validity_period_end must be at least 1 day after validity_period_start")

        # DEA schedule checks (R1, G23, G24)
        dea_schedule = med["dea"]
        if dea_schedule == "CII":
            if number_of_refills != 0:
                raise DEARestrictionError("CII medications cannot have refills (number_of_refills must be 0)")
            max_days = 90
            if self._days_between(validity_period_end[:10], validity_period_start[:10]) > max_days:
                raise DEARestrictionError(f"CII validity period cannot exceed {max_days} days")
        elif dea_schedule in ("CIII", "CIV"):
            if number_of_refills > 5:
                raise DEARestrictionError(f"{dea_schedule} medications cannot exceed 5 refills")
            max_days = 180
            if self._days_between(validity_period_end[:10], validity_period_start[:10]) > max_days:
                raise DEARestrictionError(f"{dea_schedule} validity period cannot exceed {max_days} days")

        # R1: practitioner must have DEA number for controlled substances
        if dea_schedule != "None" and not prac.dea_number:
            raise DEARestrictionError(f"Practitioner '{practitioner_id}' needs a DEA number to prescribe {dea_schedule} medications")

        # Encounter check for inpatient
        category = "outpatient"
        if encounter_id:
            enc = self._get_entity("encounters", encounter_id)
            if enc.patient_id != patient_id:
                raise MismatchedReferenceError("Encounter does not belong to this patient")
            if enc.class_ == "inpatient":
                category = "inpatient"
                if enc.status != "in-progress":
                    raise InvalidStateError(f"Encounter for inpatient must be 'in-progress', got '{enc.status}'")

        # Pregnancy safety check (C8)
        warnings = []
        if patient.gender == "female" and 12 <= age <= 55:
            if med["pregnancyCat"] in ("D", "X"):
                warnings.append(
                    f"WARNING: {med['name']} is pregnancy category {med['pregnancyCat']}. "
                    "Pregnancy status acknowledgment may be required."
                )

        # Allergy check
        allergy_warnings = self._check_allergies_for_medication(patient_id, medication_code)
        if allergy_warnings:
            warnings.extend(allergy_warnings)

        # Drug interaction check
        interaction_warnings = self._check_interactions_for_medication(patient_id, medication_code)
        if interaction_warnings:
            warnings.extend(interaction_warnings)

        # Prior auth determination
        requires_prior_auth = med["priorAuth"]
        prior_auth_status = "required" if requires_prior_auth else "not_required"

        now = self._now()
        mrid = self._gen_id("MR-", "next_medication_request_number")

        # Resolve medication name
        med_name = f"{med['name']} {med['strength']}"

        mr = MedicationRequest(
            medication_request_id=mrid,
            status="draft",
            intent=intent,
            category=category,
            priority=priority,
            medication_code=medication_code,
            medication_name=med_name,
            patient_id=patient_id,
            practitioner_id=practitioner_id,
            encounter_id=encounter_id,
            organization_id=organization_id,
            dosage_instruction=dosage_instruction or f"Take {dosage_quantity} {dosage_unit} {dosage_frequency.replace('_', ' ')}",
            dosage_quantity=dosage_quantity,
            dosage_unit=dosage_unit,
            dosage_frequency=dosage_frequency,
            dosage_route=dosage_route,
            quantity_per_dispense=quantity_per_dispense,
            number_of_refills=number_of_refills,
            validity_period_start=validity_period_start,
            validity_period_end=validity_period_end,
            substitution_allowed=substitution_allowed,
            course_of_therapy_type=course_of_therapy_type,
            reason_code=reason_code,
            authored_on=now,
            prior_prescription_id=prior_prescription_id,
            dea_schedule=dea_schedule,
            requires_prior_auth=requires_prior_auth,
            prior_auth_status=prior_auth_status,
            created_at=now,
            updated_at=now,
        )
        self.config.medication_requests[mrid] = mr
        self.config.medication_fill_counts[mrid] = 0

        result = mr.model_dump()
        if warnings:
            result["warnings"] = warnings
        return result

    def _check_allergies_for_medication(self, patient_id: str, med_code: str) -> List[str]:
        """Check if patient has allergies that conflict with the medication."""
        warnings = []
        for alg in self.config.allergies.values():
            if alg.patient_id != patient_id or alg.clinical_status != "active":
                continue
            # Check direct match
            cross_reactive = DRUG_ALLERGY_CROSS_REACTIVITY.get(alg.substance, [])
            if med_code in cross_reactive or alg.substance.lower() in MEDICATIONS.get(med_code, {}).get("name", "").lower():
                warnings.append(
                    f"ALLERGY WARNING: Patient has active allergy to '{alg.substance}' "
                    f"(criticality: {alg.criticality}) that may conflict with this medication"
                )
        return warnings

    def _check_interactions_for_medication(self, patient_id: str, med_code: str) -> List[str]:
        """Check for drug-drug interactions with patient's active medications."""
        warnings = []
        for mr in self.config.medication_requests.values():
            if mr.patient_id != patient_id or mr.status != "active":
                continue
            for interaction in DRUG_INTERACTIONS:
                if {interaction["medA"], interaction["medB"]} == {med_code, mr.medication_code}:
                    warnings.append(
                        f"DRUG INTERACTION ({interaction['severity']}): "
                        f"{interaction['desc']} with {mr.medication_name}"
                    )
        return warnings

    @tool
    def get_medication_request(self, medication_request_id: str) -> dict:
        """Retrieve a MedicationRequest by ID.

        Args:
            medication_request_id: MedicationRequest ID.

        Returns:
            MedicationRequest object as dict.
        """
        return self._get_entity("medication_requests", medication_request_id).model_dump()

    @tool
    def search_medication_requests(
        self,
        patient_id: Optional[str] = None,
        practitioner_id: Optional[str] = None,
        encounter_id: Optional[str] = None,
        status: Optional[str] = None,
        medication_code: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search medication requests with filters.

        Args:
            patient_id: Filter by patient.
            practitioner_id: Filter by practitioner.
            encounter_id: Filter by encounter.
            status: Filter by status.
            medication_code: Filter by medication code.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([patient_id, practitioner_id, encounter_id, status, medication_code]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for mr in self.config.medication_requests.values():
            if patient_id and mr.patient_id != patient_id:
                continue
            if practitioner_id and mr.practitioner_id != practitioner_id:
                continue
            if encounter_id and mr.encounter_id != encounter_id:
                continue
            if status and mr.status != status:
                continue
            if medication_code and mr.medication_code != medication_code:
                continue
            results.append(mr.model_dump())

        results.sort(key=lambda x: x["medication_request_id"])
        return _paginate(results, page, per_page)

    @tool
    def update_medication_request_status(
        self,
        medication_request_id: str,
        status: str,
        status_reason: Optional[str] = None,
    ) -> dict:
        """Transition MedicationRequest status.

        Args:
            medication_request_id: MedicationRequest ID.
            status: New status (active, on-hold, completed, stopped, cancelled, entered-in-error).
            status_reason: Reason for change (optional).

        Returns:
            Updated MedicationRequest object as dict.
        """
        mr = self._get_entity("medication_requests", medication_request_id)

        valid_transitions = self.MEDICATION_REQUEST_TRANSITIONS.get(mr.status, [])
        if status not in valid_transitions:
            raise InvalidStateTransitionError(
                f"Cannot transition MedicationRequest '{medication_request_id}' from '{mr.status}' to '{status}'"
            )

        now = self._now()

        # G22: draft -> active requires checks
        if mr.status == "draft" and status == "active":
            # Allergy check
            alg_conflicts = self._check_allergies_for_medication(mr.patient_id, mr.medication_code)
            if alg_conflicts and not status_reason:
                raise AllergyConflictError(
                    f"Allergy conflict(s) prevent activation. Provide override_reason in status_reason. "
                    f"Conflicts: {'; '.join(alg_conflicts)}"
                )

            # Prior auth check (R3)
            if mr.requires_prior_auth and mr.prior_auth_status != "approved":
                raise PriorAuthorizationRequiredError(
                    f"Prior authorization is required but status is '{mr.prior_auth_status}'. "
                    "Use submit_prior_auth first."
                )

            # Encounter check for inpatient
            if mr.category == "inpatient" and mr.encounter_id:
                enc = self._get_entity("encounters", mr.encounter_id)
                if enc.status != "in-progress":
                    raise InvalidStateError(
                        f"Encounter '{mr.encounter_id}' must be 'in-progress' for inpatient prescriptions"
                    )

        mr.status = status
        mr.updated_at = now

        # If cancelled from draft, decrement the counter (no fill was expected)
        if mr.status == "cancelled" and mr.status != "active":
            pass  # no fill tracking impact

        return mr.model_dump()

    @tool
    def dispense_medication(
        self,
        medication_request_id: str,
        dispenser_organization_id: str,
        quantity_dispensed: int,
        days_supply: int = 30,
        substitution_performed: bool = False,
        substituted_medication: Optional[str] = None,
        note: str = "",
    ) -> dict:
        """Create a MedicationDispense for an active MedicationRequest.

        Args:
            medication_request_id: MedicationRequest ID to fill.
            dispenser_organization_id: Pharmacy organization ID (type=pharmacy).
            quantity_dispensed: Amount dispensed (1-1000).
            days_supply: Days supply (1-90).
            substitution_performed: Whether generic substitution was performed.
            substituted_medication: Name if substituted.
            note: Dispensing notes (0-1000 chars).

        Returns:
            Created MedicationDispense object as dict.
        """
        mr = self._get_entity("medication_requests", medication_request_id)

        # G26: must be active
        if mr.status != "active":
            raise InvalidStateError(
                f"MedicationRequest '{medication_request_id}' must be 'active', got '{mr.status}'"
            )

        # Validate pharmacy
        self._check_org_type(dispenser_organization_id, "pharmacy")

        # G27: quantity check
        if quantity_dispensed > mr.quantity_per_dispense:
            raise QuantityExceededError(
                f"Quantity dispensed ({quantity_dispensed}) exceeds per-fill limit ({mr.quantity_per_dispense})"
            )

        # G28: expiry check
        if self._utc_str_gt(self._now()[:10], mr.validity_period_end[:10]):
            raise PrescriptionExpiredError(
                f"Prescription '{medication_request_id}' expired on {mr.validity_period_end}"
            )

        # G30: substitution not allowed
        if not mr.substitution_allowed and substitution_performed:
            raise InvalidParameterError(
                "Substitution is not allowed for this prescription"
            )

        # Track fill counts
        current_fills = self.config.medication_fill_counts.get(medication_request_id, 0)

        # C5/DEA: CII only one dispense
        if mr.dea_schedule == "CII" and current_fills >= 1:
            raise RefillLimitExceededError("CII medications can only be dispensed once")

        # Check refill limit
        max_fills = mr.number_of_refills + 1
        if current_fills >= max_fills:
            raise RefillLimitExceededError(
                f"No refills remaining (used {current_fills} of {max_fills} allowed fills)"
            )

        now = self._now()
        did = self._gen_id("DSP-", "next_dispense_number")

        disp = MedicationDispense(
            dispense_id=did,
            status="completed",  # auto-complete as per spec
            medication_request_id=medication_request_id,
            patient_id=mr.patient_id,
            dispenser_organization_id=dispenser_organization_id,
            quantity_dispensed=quantity_dispensed,
            days_supply=days_supply,
            when_prepared=now,
            when_handed_over=now,
            note=note,
            substitution_performed=substitution_performed,
            substituted_medication=substituted_medication,
            created_at=now,
        )
        self.config.medication_dispenses[did] = disp

        # Update fill count
        self.config.medication_fill_counts[medication_request_id] = current_fills + 1
        new_count = current_fills + 1

        # G29: if this was the last fill, complete the request
        if new_count >= max_fills:
            mr.status = "completed"
            mr.updated_at = now

        return disp.model_dump()

    # ------------------------------------------------------------------
    # OBSERVATION TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_observation(
        self,
        patient_id: str,
        encounter_id: Optional[str] = None,
        practitioner_id: Optional[str] = None,
        category: str = "laboratory",
        code: Optional[str] = None,
        value_quantity: Optional[float] = None,
        value_unit: Optional[str] = None,
        value_string: Optional[str] = None,
        value_code: Optional[str] = None,
        interpretation: str = "normal",
        reference_range_low: Optional[float] = None,
        reference_range_high: Optional[float] = None,
        effective_date_time: Optional[str] = None,
        notes: str = "",
    ) -> dict:
        """Create an Observation in 'preliminary' status.

        Args:
            patient_id: Patient ID.
            encounter_id: Encounter context.
            practitioner_id: Ordering clinician.
            category: vital-signs, laboratory, imaging, social-history, survey, exam, therapy.
            code: LOINC code from reference data.
            value_quantity: Numeric result value.
            value_unit: Unit of measure.
            value_string: Textual result.
            value_code: Coded result.
            interpretation: normal, abnormal, high, low, critical_high, critical_low, indeterminate, not_applicable.
            reference_range_low: Lower bound of reference range.
            reference_range_high: Upper bound of reference range.
            effective_date_time: DateTime when observation was made (ISO 8601).
            notes: Clinical notes (0-2000 chars).

        Returns:
            Created Observation object as dict.
        """
        patient = self._get_entity("patients", patient_id)

        if encounter_id:
            enc = self._get_entity("encounters", encounter_id)
            if enc.patient_id != patient_id:
                raise MismatchedReferenceError("Encounter does not belong to this patient")

        if not code or code not in LOINC_CODES:
            raise InvalidCodeError(f"Invalid LOINC code: '{code}'")

        loinc = LOINC_CODES[code]
        display_name = loinc["display"]

        # G31: plausibility check
        if value_quantity is not None and code in PLAUSIBILITY_RANGES:
            prange = PLAUSIBILITY_RANGES[code]
            if prange["low"] is not None and value_quantity < prange["low"]:
                raise ImplausibleValueError(
                    f"Value {value_quantity} is below plausible range ({prange['low']}-{prange['high']}) for {code}"
                )
            if prange["high"] is not None and value_quantity > prange["high"]:
                raise ImplausibleValueError(
                    f"Value {value_quantity} is above plausible range ({prange['low']}-{prange['high']}) for {code}"
                )

        # Auto-set interpretation based on reference range
        if interpretation == "normal" and value_quantity is not None:
            ref_low = reference_range_low if reference_range_low is not None else loinc.get("refLow")
            ref_high = reference_range_high if reference_range_high is not None else loinc.get("refHigh")
            if ref_low is not None and ref_high is not None:
                if value_quantity < ref_low:
                    interpretation = "low"
                elif value_quantity > ref_high:
                    interpretation = "high"
                else:
                    interpretation = "normal"

        # Set reference range from LOINC if not provided
        if reference_range_low is None and "refLow" in loinc:
            reference_range_low = loinc["refLow"]
        if reference_range_high is None and "refHigh" in loinc:
            reference_range_high = loinc["refHigh"]

        # Set unit from LOINC if not provided and no explicit unit
        if value_unit is None and "unit" in loinc:
            value_unit = loinc["unit"]

        now = self._now()
        oid = self._gen_id("OBS-", "next_observation_number")
        obs = Observation(
            observation_id=oid,
            status="preliminary",
            category=category,
            code=code,
            display_name=display_name,
            patient_id=patient_id,
            encounter_id=encounter_id,
            practitioner_id=practitioner_id,
            value_quantity=value_quantity,
            value_unit=value_unit,
            value_string=value_string,
            value_code=value_code,
            interpretation=interpretation,
            reference_range_low=reference_range_low,
            reference_range_high=reference_range_high,
            issued_date=now,
            effective_date_time=effective_date_time or now,
            notes=notes,
        )
        self.config.observations[oid] = obs

        # G33: critical values escalate
        if interpretation in ("critical_high", "critical_low") and encounter_id:
            enc = self._get_entity("encounters", encounter_id)
            if enc.status == "in-progress":
                obs_note = f"CRITICAL RESULT: {display_name} = {value_quantity} {value_unit or ''} ({interpretation})"
                obs.notes = (obs.notes + "\n" + obs_note).strip()

        return obs.model_dump()

    @tool
    def finalize_observation(self, observation_id: str) -> dict:
        """Transition observation from 'preliminary' to 'final'.

        Args:
            observation_id: Observation ID.

        Returns:
            Updated Observation object as dict.
        """
        obs = self._get_entity("observations", observation_id)
        if obs.status != "preliminary":
            raise InvalidStateError(f"Observation '{observation_id}' must be 'preliminary', got '{obs.status}'")
        obs.status = "final"
        return obs.model_dump()

    @tool
    def search_observations(
        self,
        patient_id: Optional[str] = None,
        encounter_id: Optional[str] = None,
        category: Optional[str] = None,
        code: Optional[str] = None,
        status: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search observations with filters.

        Args:
            patient_id: Filter by patient.
            encounter_id: Filter by encounter.
            category: Filter by category.
            code: Filter by LOINC code prefix.
            status: Filter by status.
            date_from: Start of date range (ISO datetime).
            date_to: End of date range (ISO datetime).
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not any([patient_id, encounter_id, category, code, status, date_from, date_to]):
            raise InvalidParameterError("At least one filter must be provided")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for obs in self.config.observations.values():
            if patient_id and obs.patient_id != patient_id:
                continue
            if encounter_id and obs.encounter_id != encounter_id:
                continue
            if category and obs.category != category:
                continue
            if code and not obs.code.startswith(code):
                continue
            if status and obs.status != status:
                continue
            if date_from and obs.effective_date_time < date_from:
                continue
            if date_to and obs.effective_date_time > date_to:
                continue
            results.append(obs.model_dump())

        results.sort(key=lambda x: x["observation_id"])
        return _paginate(results, page, per_page)

    # ------------------------------------------------------------------
    # COVERAGE TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_coverage(
        self,
        patient_id: str,
        payer_organization_id: str,
        relationship: str = "insured",
        subscriber_id: Optional[str] = None,
        subscriber_name: Optional[str] = None,
        network: str = "unknown",
        plan_name: Optional[str] = None,
        plan_type: str = "ppo",
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
        deductible_remaining: float = 0,
        out_of_pocket_remaining: float = 0,
        copay_amount: float = 0,
    ) -> dict:
        """Create a Coverage record.

        Args:
            patient_id: Insured patient ID.
            payer_organization_id: Insurance organization ID (type must be insurance).
            relationship: insured, subscriber, dependent, other.
            subscriber_id: Member/group ID.
            subscriber_name: Name of subscriber.
            network: in-network, out-of-network, unknown.
            plan_name: Plan name.
            plan_type: hmo, ppo, pos, epo, medicaid, medicare, tricare, other.
            period_start: Coverage start date (ISO date).
            period_end: Coverage end date (ISO date).
            deductible_remaining: Remaining deductible >=0.
            out_of_pocket_remaining: Remaining out-of-pocket >=0.
            copay_amount: Copay per visit >=0.

        Returns:
            Created Coverage object as dict.
        """
        patient = self._get_entity("patients", patient_id)
        self._check_org_type(payer_organization_id, "insurance")

        if relationship not in ("insured", "subscriber", "dependent", "other"):
            raise InvalidParameterError(f"Invalid relationship: {relationship}")
        if plan_type not in ("hmo", "ppo", "pos", "epo", "medicaid", "medicare", "tricare", "other"):
            raise InvalidParameterError(f"Invalid plan_type: {plan_type}")
        if network not in ("in-network", "out-of-network", "unknown"):
            raise InvalidParameterError(f"Invalid network: {network}")
        if deductible_remaining < 0 or out_of_pocket_remaining < 0 or copay_amount < 0:
            raise InvalidParameterError("Financial fields must be non-negative")

        now = self._now()
        cid = self._gen_id("COV-", "next_coverage_number")
        cov = Coverage(
            coverage_id=cid,
            patient_id=patient_id,
            payer_organization_id=payer_organization_id,
            relationship=relationship,
            subscriber_id=subscriber_id,
            subscriber_name=subscriber_name,
            network=network,
            plan_name=plan_name,
            plan_type=plan_type,
            period_start=period_start or now[:10],
            period_end=period_end or (now[:10]),
            deductible_remaining=deductible_remaining,
            out_of_pocket_remaining=out_of_pocket_remaining,
            copay_amount=copay_amount,
            created_at=now,
        )
        self.config.coverages[cid] = cov
        return cov.model_dump()

    @tool
    def check_eligibility(self, patient_id: str, service_type: str = "office_visit") -> dict:
        """Check coverage eligibility for a service.

        Args:
            patient_id: Patient ID.
            service_type: office_visit, medication, lab, imaging, procedure, emergency.

        Returns:
            Dict with eligibility information.
        """
        self._get_entity("patients", patient_id)

        now = self._now()[:10]
        eligible = False
        best_cov = None

        for cov in self.config.coverages.values():
            if cov.patient_id != patient_id or not cov.active:
                continue
            # R8: check period with grace period
            if cov.period_start <= now <= cov.period_end:
                best_cov = cov
                eligible = True
                break
            # 30-day grace period
            if cov.period_start <= now:
                days_past = self._days_between(now, cov.period_end)
                if 0 <= days_past <= 30:
                    best_cov = cov
                    eligible = True
                    break

        if not eligible or best_cov is None:
            raise NotFoundError(f"No active coverage found for patient '{patient_id}'")

        return {
            "eligible": True,
            "coverage_id": best_cov.coverage_id,
            "plan_name": best_cov.plan_name,
            "copay": best_cov.copay_amount,
            "deductible_remaining": best_cov.deductible_remaining,
            "network": best_cov.network,
        }

    @tool
    def submit_prior_auth(
        self,
        patient_id: str,
        medication_request_id: str,
        clinical_justification: Optional[str] = None,
    ) -> dict:
        """Submit a prior authorization request for a medication.

        Args:
            patient_id: Patient ID.
            medication_request_id: MedicationRequest ID needing auth.
            clinical_justification: Supporting clinical info.

        Returns:
            Dict with authorization status.
        """
        self._get_entity("patients", patient_id)
        mr = self._get_entity("medication_requests", medication_request_id)

        if mr.patient_id != patient_id:
            raise MismatchedReferenceError("MedicationRequest does not belong to this patient")

        # G34: check active coverage
        try:
            eligibility = self.check_eligibility(patient_id, "medication")
        except NotFoundError:
            raise NotFoundError(f"No active coverage for patient '{patient_id}'")

        # Deterministic decision
        med = MEDICATIONS.get(mr.medication_code, {})
        dea = med.get("dea", "None")

        auth_id = self._gen_id("AUTH-", "next_auth_number")

        if not clinical_justification or len(clinical_justification.strip()) < 10:
            status = "denied"
            detail = "Insufficient clinical justification provided"
        elif dea == "CII":
            status = "pended"
            detail = "CII medication requires additional review"
        else:
            status = "approved"
            detail = "Prior authorization approved"

        # Update the medication request
        mr.prior_auth_status = status
        mr.updated_at = self._now()

        # Store auth record
        self.config.prior_auth_records[auth_id] = {
            "authorization_id": auth_id,
            "status": status,
            "patient_id": patient_id,
            "medication_request_id": medication_request_id,
            "clinical_justification": clinical_justification,
            "detail": detail,
        }

        return {
            "authorization_id": auth_id,
            "status": status,
            "detail": detail,
            "coverage_id": eligibility.get("coverage_id"),
        }

    # ------------------------------------------------------------------
    # ALLERGY TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_allergy(
        self,
        patient_id: str,
        substance: Optional[str] = None,
        clinical_status: str = "active",
        verification_status: str = "confirmed",
        type: str = "allergy",
        category: str = "medication",
        criticality: str = "high",
        reaction: Optional[str] = None,
        onset_date: Optional[str] = None,
        notes: str = "",
    ) -> dict:
        """Create an AllergyIntolerance record.

        Args:
            patient_id: Patient ID.
            substance: Allergen substance.
            clinical_status: active, inactive, resolved.
            verification_status: unconfirmed, confirmed, refuted, entered-in-error.
            type: allergy, intolerance.
            category: food, medication, environment, biologic.
            criticality: low, high, unable-to-assess.
            reaction: Description of typical reaction.
            onset_date: Date when allergy identified (ISO date).
            notes: Clinical notes.

        Returns:
            Created AllergyIntolerance object as dict.
        """
        self._get_entity("patients", patient_id)

        if not substance:
            raise InvalidParameterError("substance is required")
        if clinical_status not in ("active", "inactive", "resolved"):
            raise InvalidParameterError(f"Invalid clinical_status: {clinical_status}")
        if verification_status not in ("unconfirmed", "confirmed", "refuted", "entered-in-error"):
            raise InvalidParameterError(f"Invalid verification_status: {verification_status}")
        if type not in ("allergy", "intolerance"):
            raise InvalidParameterError(f"Invalid type: {type}")
        if category not in ("food", "medication", "environment", "biologic"):
            raise InvalidParameterError(f"Invalid category: {category}")
        if criticality not in ("low", "high", "unable-to-assess"):
            raise InvalidParameterError(f"Invalid criticality: {criticality}")

        now = self._now()
        aid = self._gen_id("ALG-", "next_allergy_number")
        alg = AllergyIntolerance(
            allergy_id=aid,
            patient_id=patient_id,
            substance=substance,
            clinical_status=clinical_status,
            verification_status=verification_status,
            type=type,
            category=category,
            criticality=criticality,
            reaction=reaction,
            onset_date=onset_date or now[:10],
            recorded_date=now,
            notes=notes,
        )
        self.config.allergies[aid] = alg
        return alg.model_dump()

    @tool
    def search_allergies(
        self,
        patient_id: Optional[str] = None,
        clinical_status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Search allergies for a patient.

        Args:
            patient_id: Filter by patient (required).
            clinical_status: Filter by clinical status.
            page: Page number.
            per_page: Results per page (max 100).

        Returns:
            Paginated dict with results.
        """
        if not patient_id:
            raise InvalidParameterError("patient_id filter is required")

        if per_page > 100:
            per_page = 100
        if page < 1:
            page = 1

        results = []
        for alg in self.config.allergies.values():
            if alg.patient_id != patient_id:
                continue
            if clinical_status and alg.clinical_status != clinical_status:
                continue
            results.append(alg.model_dump())

        results.sort(key=lambda x: x["allergy_id"])
        return _paginate(results, page, per_page)

    @tool
    def delete_allergy(self, allergy_id: str) -> dict:
        """Soft-delete an allergy (set clinical_status to resolved).

        Args:
            allergy_id: Allergy ID.

        Returns:
            Dict with deleted=true and allergy_id.
        """
        alg = self._get_entity("allergies", allergy_id)
        alg.clinical_status = "resolved"
        return {"deleted": True, "allergy_id": allergy_id}

    # ------------------------------------------------------------------
    # CONSENT TOOLS
    # ------------------------------------------------------------------

    @tool
    def create_consent(
        self,
        patient_id: str,
        scope: str = "treatment",
        category: str = "opt-in",
        policy_text: Optional[str] = None,
        provision_type: str = "permit",
        provision_actions: str = "all",
        provision_purpose: str = "treatment",
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        signed_date: Optional[str] = None,
    ) -> dict:
        """Create a Consent record in 'draft' status.

        Args:
            patient_id: Patient ID.
            scope: privacy, treatment, research, disclosure, all.
            category: opt-in, opt-out, consent-for-treatment, disclosure-restriction, research-authorization, hipaa-authorization.
            policy_text: Description of what was agreed to.
            provision_type: permit, deny.
            provision_actions: access, read, write, disclose, all.
            provision_purpose: treatment, payment, operations, research, marketing, all.
            start_date: When consent effective (ISO date).
            end_date: When consent expires (ISO date).
            signed_date: DateTime when signed (ISO 8601).

        Returns:
            Created Consent object as dict.
        """
        self._get_entity("patients", patient_id)

        if scope not in ("privacy", "treatment", "research", "disclosure", "all"):
            raise InvalidParameterError(f"Invalid scope: {scope}")
        if category not in ("opt-in", "opt-out", "consent-for-treatment", "disclosure-restriction", "research-authorization", "hipaa-authorization"):
            raise InvalidParameterError(f"Invalid category: {category}")
        if provision_type not in ("permit", "deny"):
            raise InvalidParameterError(f"Invalid provision_type: {provision_type}")
        if provision_actions not in ("access", "read", "write", "disclose", "all"):
            raise InvalidParameterError(f"Invalid provision_actions: {provision_actions}")
        if provision_purpose not in ("treatment", "payment", "operations", "research", "marketing", "all"):
            raise InvalidParameterError(f"Invalid provision_purpose: {provision_purpose}")

        now = self._now()
        cid = self._gen_id("CNS-", "next_consent_number")
        consent = Consent(
            consent_id=cid,
            patient_id=patient_id,
            status="draft",
            scope=scope,
            category=category,
            policy_text=policy_text,
            provision_type=provision_type,
            provision_actions=provision_actions,
            provision_purpose=provision_purpose,
            start_date=start_date or now[:10],
            end_date=end_date,
            signed_date=signed_date,
            created_at=now,
        )
        self.config.consents[cid] = consent

        # G35: auto-transition to inactive if end_date is in the past
        if consent.end_date and consent.end_date < self._now()[:10]:
            consent.status = "inactive"

        return consent.model_dump()

    @tool
    def get_consent(self, consent_id: str) -> dict:
        """Retrieve a Consent by ID.

        Args:
            consent_id: Consent ID.

        Returns:
            Consent object as dict.
        """
        consent = self._get_entity("consents", consent_id)

        # G35: auto-transition to inactive if end_date is in the past
        if consent.end_date and consent.end_date < self._now()[:10]:
            if consent.status in ("draft", "proposed", "active"):
                consent.status = "inactive"

        return consent.model_dump()

    @tool
    def update_consent_status(self, consent_id: str, status: str) -> dict:
        """Transition consent status.

        Args:
            consent_id: Consent ID.
            status: New status (draft, proposed, active, rejected, inactive, entered-in-error).

        Returns:
            Updated Consent object as dict.
        """
        consent = self._get_entity("consents", consent_id)

        valid_transitions = self.CONSENT_TRANSITIONS.get(consent.status, [])
        if status not in valid_transitions:
            raise InvalidStateTransitionError(
                f"Cannot transition consent '{consent_id}' from '{consent.status}' to '{status}'"
            )

        consent.status = status
        return consent.model_dump()

    @tool
    def delete_consent(self, consent_id: str) -> dict:
        """Delete a consent (only allowed if draft or rejected).

        Args:
            consent_id: Consent ID.

        Returns:
            Dict with deleted=true and consent_id.
        """
        consent = self._get_entity("consents", consent_id)
        if consent.status not in ("draft", "rejected"):
            raise InvalidStateError(
                f"Consent '{consent_id}' is in status '{consent.status}', "
                "can only delete if 'draft' or 'rejected'"
            )
        del self.config.consents[consent_id]
        return {"deleted": True, "consent_id": consent_id}

    # ------------------------------------------------------------------
    # CLINICAL SAFETY TOOLS
    # ------------------------------------------------------------------

    @tool
    def check_drug_interactions(self, patient_id: str, medication_code: str) -> dict:
        """Check drug interactions for a proposed medication.

        Args:
            patient_id: Patient ID.
            medication_code: Proposed medication code.

        Returns:
            Dict with interactions and allergies arrays.
        """
        self._get_entity("patients", patient_id)

        # Drug-drug interactions
        interactions = []
        for mr in self.config.medication_requests.values():
            if mr.patient_id != patient_id or mr.status != "active":
                continue
            for interaction in DRUG_INTERACTIONS:
                if {interaction["medA"], interaction["medB"]} == {medication_code, mr.medication_code}:
                    interactions.append({
                        "severity": interaction["severity"],
                        "description": interaction["desc"],
                        "interacting_medication": mr.medication_name,
                    })

        # Drug-allergy interactions
        allergies = []
        for alg in self.config.allergies.values():
            if alg.patient_id != patient_id or alg.clinical_status != "active":
                continue
            cross_reactive = DRUG_ALLERGY_CROSS_REACTIVITY.get(alg.substance, [])
            if medication_code in cross_reactive:
                allergies.append({
                    "substance": alg.substance,
                    "criticality": alg.criticality,
                })

        return {
            "interactions": interactions,
            "allergies": allergies,
        }

    @tool
    def get_patient_medication_history(
        self,
        patient_id: str,
        status: Optional[str] = None,
    ) -> dict:
        """Get medication history for a patient.

        Args:
            patient_id: Patient ID.
            status: Filter by MedicationRequest status.

        Returns:
            Dict with medication_requests and dispenses arrays.
        """
        self._get_entity("patients", patient_id)

        mrs = []
        for mr in self.config.medication_requests.values():
            if mr.patient_id != patient_id:
                continue
            if status and mr.status != status:
                continue
            mrs.append(mr.model_dump())

        disps = []
        for disp in self.config.medication_dispenses.values():
            if disp.patient_id == patient_id:
                disps.append(disp.model_dump())

        mrs.sort(key=lambda x: x["medication_request_id"])
        disps.sort(key=lambda x: x["dispense_id"])

        return {
            "medication_requests": mrs,
            "dispenses": disps,
        }


TOOL_CLASS = HealthBridge
