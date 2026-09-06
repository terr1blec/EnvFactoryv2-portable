"""BurbankCommunityClinicCareCoordinator environment.

A pre-visit care-coordination sandbox for a Type 2 diabetes follow-up visit.
It reproduces a read-only FHIR R4 patient chart, writable FHIR scheduling
resources (Slot/Appointment), RxNorm terminology, openFDA drug labeling, and
ClinicalTrials.gov v2 trial search, plus two deterministic advisories.
"""

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

BASE_URL = "https://fhir.example.org/baseR4"

OPENFDA_META = {
    "disclaimer": "openFDA is a beta research project and not for clinical use. While we make every effort to ensure that data is accurate, you should assume all results are unvalidated.",
    "terms": "https://open.fda.gov/terms/",
    "license": "https://open.fda.gov/license/",
    "last_updated": "2026-05-01",
}


# ---------------------------------------------------------------------------
# Seed data factories (deterministic, pure functions of fixed dates)
# ---------------------------------------------------------------------------
def _seed_patients_data() -> Dict[str, dict]:
    return {
        "pat-alvarez": {
            "resourceType": "Patient",
            "id": "pat-alvarez",
            "identifier": [{
                "use": "usual",
                "type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0203", "code": "MR"}]},
                "system": "urn:oid:1.2.36.146.595.217.0.1",
                "value": "MRN-88231",
                "assigner": {"display": "Verdugo Community Health Center"},
            }],
            "active": True,
            "name": [{"use": "official", "family": "Alvarez", "given": ["Margarita", "Rosa"]}],
            "telecom": [
                {"system": "phone", "value": "(818) 555-0147", "use": "mobile", "rank": 1},
                {"system": "email", "value": "m.alvarez@example.net", "use": "home"},
            ],
            "gender": "female",
            "birthDate": "1968-03-14",
            "deceasedBoolean": False,
            "address": [{"use": "home", "line": ["1221 N Verdugo Rd"], "city": "Burbank", "state": "CA", "postalCode": "91504", "country": "US"}],
            "contact": [{
                "relationship": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0131", "code": "N"}]}],
                "name": {"family": "Alvarez", "given": ["Jorge"]},
                "telecom": [{"system": "phone", "value": "(818) 555-0198"}],
                "gender": "male",
            }],
            "managingOrganization": {"reference": "Organization/org-verdugo"},
            "language": "en",
        }
    }


def _seed_practitioners_data() -> Dict[str, dict]:
    return {
        "prac-delgado": {
            "resourceType": "Practitioner",
            "id": "prac-delgado",
            "name": [{"use": "official", "family": "Delgado", "given": ["Rosa"], "prefix": ["RN"]}],
            "telecom": [{"system": "phone", "value": "(818) 555-0100", "use": "work"}],
            "qualification": [{"code": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0360", "code": "RN"}]}}],
        },
        "prac-oyama": {
            "resourceType": "Practitioner",
            "id": "prac-oyama",
            "name": [{"use": "official", "family": "Oyama", "given": ["Ken"], "prefix": ["Dr"]}],
            "telecom": [{"system": "phone", "value": "(818) 555-0101", "use": "work"}],
            "qualification": [{"code": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0360", "code": "MD"}]}}],
        },
    }


def _seed_organizations_data() -> Dict[str, dict]:
    return {
        "org-verdugo": {
            "resourceType": "Organization",
            "id": "org-verdugo",
            "identifier": [{"system": "urn:oid:2.16.840.1.113883.4.7", "value": "1234567890"}],
            "active": True,
            "name": "Verdugo Community Health Center",
            "telecom": [{"system": "phone", "value": "(818) 555-0100", "use": "work"}],
            "address": [{"use": "work", "line": ["1811 W Verdugo Ave"], "city": "Burbank", "state": "CA", "postalCode": "91506", "country": "US"}],
            "type": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/organization-type", "code": "prov", "display": "Healthcare Provider"}]}],
        }
    }


def _seed_encounters_data() -> Dict[str, dict]:
    return {
        "enc-2026-05-20": {
            "resourceType": "Encounter",
            "id": "enc-2026-05-20",
            "status": "finished",
            "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AMB", "display": "ambulatory"},
            "type": [{"coding": [{"system": "http://snomed.info/sct", "code": "185345009", "display": "Outpatient procedure"}]}],
            "subject": {"reference": "Patient/pat-alvarez"},
            "period": {"start": "2026-05-20T09:00:00-07:00", "end": "2026-05-20T09:30:00-07:00"},
            "serviceProvider": {"reference": "Organization/org-verdugo"},
            "reasonCode": [{"coding": [{"system": "http://snomed.info/sct", "code": "44054006", "display": "Type 2 diabetes mellitus"}]}],
            "diagnosis": [],
        }
    }


def _seed_conditions_data() -> Dict[str, dict]:
    return {
        "cond-t2dm": {
            "resourceType": "Condition",
            "id": "cond-t2dm",
            "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
            "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "confirmed"}]},
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-category", "code": "problem-list-item", "display": "Problem List Item"}]}],
            "code": {"coding": [{"system": "http://snomed.info/sct", "code": "44054006", "display": "Type 2 diabetes mellitus"}], "text": "Type 2 diabetes"},
            "subject": {"reference": "Patient/pat-alvarez"},
            "onsetDateTime": "2016-06-01",
            "recordedDate": "2016-06-10",
        },
        "cond-htn": {
            "resourceType": "Condition",
            "id": "cond-htn",
            "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-clinical", "code": "active"}]},
            "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-ver-status", "code": "confirmed"}]},
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/condition-category", "code": "problem-list-item", "display": "Problem List Item"}]}],
            "code": {"coding": [{"system": "http://snomed.info/sct", "code": "59621000", "display": "Essential hypertension"}], "text": "Hypertension"},
            "subject": {"reference": "Patient/pat-alvarez"},
            "onsetDateTime": "2018-09-15",
            "recordedDate": "2018-09-20",
        },
    }


def _seed_observations_data() -> Dict[str, dict]:
    return {
        "obs-bp-20260520": {
            "resourceType": "Observation",
            "id": "obs-bp-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs", "display": "Vital Signs"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "85354-9", "display": "Blood pressure panel"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "component": [
                {"code": {"coding": [{"system": "http://loinc.org", "code": "8480-6", "display": "Systolic blood pressure"}]}, "valueQuantity": {"value": 138, "unit": "mm[Hg]", "system": "http://unitsofmeasure.org", "code": "mm[Hg]"}},
                {"code": {"coding": [{"system": "http://loinc.org", "code": "8462-4", "display": "Diastolic blood pressure"}]}, "valueQuantity": {"value": 86, "unit": "mm[Hg]", "system": "http://unitsofmeasure.org", "code": "mm[Hg]"}},
            ],
        },
        "obs-hr-20260520": {
            "resourceType": "Observation",
            "id": "obs-hr-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs", "display": "Vital Signs"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "8867-4", "display": "Heart rate"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "valueQuantity": {"value": 78, "unit": "/min", "system": "http://unitsofmeasure.org", "code": "/min"},
            "referenceRange": [{"low": {"value": 60, "unit": "/min"}, "high": {"value": 100, "unit": "/min"}}],
        },
        "obs-bmi-20260520": {
            "resourceType": "Observation",
            "id": "obs-bmi-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs", "display": "Vital Signs"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "39156-5", "display": "Body mass index (BMI)"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "valueQuantity": {"value": 31.2, "unit": "kg/m2", "system": "http://unitsofmeasure.org", "code": "kg/m2"},
            "referenceRange": [{"low": {"value": 18.5, "unit": "kg/m2"}, "high": {"value": 24.9, "unit": "kg/m2"}}],
        },
        "obs-weight-20260520": {
            "resourceType": "Observation",
            "id": "obs-weight-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs", "display": "Vital Signs"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "29463-7", "display": "Body weight"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "valueQuantity": {"value": 178, "unit": "[lb_av]", "system": "http://unitsofmeasure.org", "code": "[lb_av]"},
        },
        "obs-height-20260520": {
            "resourceType": "Observation",
            "id": "obs-height-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs", "display": "Vital Signs"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "8302-2", "display": "Body height"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "valueQuantity": {"value": 64, "unit": "[in_i]", "system": "http://unitsofmeasure.org", "code": "[in_i]"},
        },
        "obs-a1c-20260520": {
            "resourceType": "Observation",
            "id": "obs-a1c-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory", "display": "Laboratory"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "4548-4", "display": "Hemoglobin A1c/Hemoglobin.total in Blood"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "valueQuantity": {"value": 8.1, "unit": "%", "system": "http://unitsofmeasure.org", "code": "%"},
            "referenceRange": [{"low": {"value": 4.0, "unit": "%"}, "high": {"value": 5.6, "unit": "%"}, "text": "Non-diabetic range"}],
        },
        "obs-glucose-20260520": {
            "resourceType": "Observation",
            "id": "obs-glucose-20260520",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory", "display": "Laboratory"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "2345-7", "display": "Glucose [Mass/volume] in Serum or Plasma"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "encounter": {"reference": "Encounter/enc-2026-05-20"},
            "effectiveDateTime": "2026-05-20",
            "valueQuantity": {"value": 142, "unit": "mg/dL", "system": "http://unitsofmeasure.org", "code": "mg/dL"},
            "referenceRange": [{"low": {"value": 70, "unit": "mg/dL"}, "high": {"value": 130, "unit": "mg/dL"}}],
        },
    }


def _seed_diagnostic_reports_data() -> Dict[str, dict]:
    return {
        "dr-a1c-2026-05-20": {
            "resourceType": "DiagnosticReport",
            "id": "dr-a1c-2026-05-20",
            "status": "final",
            "category": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory"}]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": "24322-0", "display": "Hemoglobin A1c panel"}]},
            "subject": {"reference": "Patient/pat-alvarez"},
            "effectiveDateTime": "2026-05-20",
            "issued": "2026-05-20T14:00:00-07:00",
            "performer": [{"reference": "Practitioner/prac-oyama", "display": "Dr Ken Oyama"}],
            "conclusion": "A1c elevated",
            "conclusionCode": [],
            "result": [{"reference": "Observation/obs-a1c-20260520"}],
        }
    }


def _seed_medication_requests_data() -> Dict[str, dict]:
    return {
        "medreq-metformin": {
            "resourceType": "MedicationRequest",
            "id": "medreq-metformin",
            "status": "active",
            "intent": "order",
            "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "861007", "display": "metformin hydrochloride 500 MG Oral Tablet"}]},
            "subject": {"reference": "Patient/pat-alvarez", "display": "Margarita Alvarez"},
            "authoredOn": "2026-01-12",
            "requester": {"reference": "Practitioner/prac-oyama", "display": "Dr Ken Oyama"},
            "dosageInstruction": [{
                "sequence": 1,
                "text": "Take 1 tablet by mouth twice daily with meals",
                "timing": {"repeat": {"frequency": 2, "period": 1, "periodUnit": "d"}},
                "route": {"coding": [{"system": "http://snomed.info/sct", "code": "26643006", "display": "Oral route"}]},
                "doseAndRate": [{"doseQuantity": {"value": 1, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "1"}}],
            }],
            "dispenseRequest": {
                "numberOfRepeatsAllowed": 3,
                "quantity": {"value": 60, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "1"},
                "expectedSupplyDuration": {"value": 30, "unit": "days", "system": "http://unitsofmeasure.org", "code": "d"},
            },
            "substitution": {"allowedBoolean": True},
        },
        "medreq-lisinopril": {
            "resourceType": "MedicationRequest",
            "id": "medreq-lisinopril",
            "status": "active",
            "intent": "order",
            "medicationCodeableConcept": {"coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm", "code": "314076", "display": "lisinopril 10 MG Oral Tablet"}]},
            "subject": {"reference": "Patient/pat-alvarez", "display": "Margarita Alvarez"},
            "authoredOn": "2026-01-12",
            "requester": {"reference": "Practitioner/prac-oyama", "display": "Dr Ken Oyama"},
            "dosageInstruction": [{
                "sequence": 1,
                "text": "Take 1 tablet by mouth once daily",
                "timing": {"repeat": {"frequency": 1, "period": 1, "periodUnit": "d"}},
                "route": {"coding": [{"system": "http://snomed.info/sct", "code": "26643006", "display": "Oral route"}]},
                "doseAndRate": [{"doseQuantity": {"value": 1, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "1"}}],
            }],
            "dispenseRequest": {
                "numberOfRepeatsAllowed": 3,
                "quantity": {"value": 30, "unit": "tablet", "system": "http://unitsofmeasure.org", "code": "1"},
                "expectedSupplyDuration": {"value": 30, "unit": "days", "system": "http://unitsofmeasure.org", "code": "d"},
            },
            "substitution": {"allowedBoolean": True},
        },
    }


def _seed_allergies_data() -> Dict[str, dict]:
    return {
        "all-sulfa": {
            "resourceType": "AllergyIntolerance",
            "id": "all-sulfa",
            "clinicalStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", "code": "active", "display": "Active"}]},
            "verificationStatus": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/allergyintolerance-verification", "code": "confirmed", "display": "Confirmed"}]},
            "type": "allergy",
            "category": ["medication"],
            "criticality": "high",
            "code": {"coding": [{"system": "http://snomed.info/sct", "code": "91935009", "display": "Allergy to sulfonamide"}]},
            "patient": {"reference": "Patient/pat-alvarez"},
            "onsetDateTime": "2019-02-11",
            "recordedDate": "2019-02-14",
            "reaction": [{
                "manifestation": [{"coding": [{"system": "http://snomed.info/sct", "code": "39579001", "display": "Anaphylactic reaction"}]}],
                "severity": "severe",
                "exposureRoute": {"coding": [{"system": "http://snomed.info/sct", "code": "26643006", "display": "Oral route"}]},
            }],
        }
    }


def _seed_schedules_data() -> Dict[str, dict]:
    return {
        "sched-diabetes-followup": {
            "resourceType": "Schedule",
            "id": "sched-diabetes-followup",
            "active": True,
            "serviceType": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/service-type", "code": "121", "display": "Diabetes education"}]}],
            "actor": [{"reference": "Practitioner/prac-oyama", "display": "Dr Ken Oyama"}],
            "planningHorizon": {"start": "2026-05-25T08:00:00-07:00", "end": "2026-06-05T17:00:00-07:00"},
        }
    }


def _seed_slots_data() -> Dict[str, dict]:
    slots: Dict[str, dict] = {}
    tz = timezone(timedelta(hours=-7))
    day = date(2026, 5, 25)
    last = date(2026, 6, 5)
    while day <= last:
        if day.weekday() < 5:
            start = datetime.combine(day, time(8, 0), tzinfo=tz)
            day_end = datetime.combine(day, time(17, 0), tzinfo=tz)
            while start < day_end:
                stop = start + timedelta(minutes=20)
                slot_id = "slot-" + day.strftime("%Y%m%d") + "-" + start.strftime("%H%M")
                slots[slot_id] = {
                    "resourceType": "Slot",
                    "id": slot_id,
                    "appointmentType": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0276", "code": "FOLLOWUP", "display": "A follow up visit from a previous appointment"}]},
                    "schedule": {"reference": "Schedule/sched-diabetes-followup"},
                    "status": "free",
                    "start": start.isoformat(),
                    "end": stop.isoformat(),
                }
                start = stop
        day += timedelta(days=1)
    return slots


def _seed_rxnorm_drugs_data() -> Dict[str, dict]:
    metformin = {
        "name": None,
        "conceptGroup": [
            {"tty": "SBD", "conceptProperties": [
                {"rxcui": "860977", "name": "24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet [Glucophage]", "synonym": "24 HR Glucophage 500 MG Extended Release Oral Tablet", "tty": "SBD", "language": "ENG", "suppress": "N", "umlscui": ""},
                {"rxcui": "861008", "name": "metformin hydrochloride 500 MG Oral Tablet [Glucophage]", "synonym": "Glucophage 500 MG Oral Tablet", "tty": "SBD", "language": "ENG", "suppress": "N", "umlscui": ""},
                {"rxcui": "861821", "name": "metformin hydrochloride 500 MG / sitagliptin phosphate 50 MG Oral Tablet [Janumet]", "synonym": "Janumet 50 mg/500 mg Oral Tablet", "tty": "SBD", "language": "ENG", "suppress": "N", "umlscui": ""},
            ]},
            {"tty": "SCD", "conceptProperties": [
                {"rxcui": "861007", "name": "metformin hydrochloride 500 MG Oral Tablet", "synonym": "", "tty": "SCD", "language": "ENG", "suppress": "N", "umlscui": ""},
                {"rxcui": "861012", "name": "metformin hydrochloride 850 MG Oral Tablet", "synonym": "", "tty": "SCD", "language": "ENG", "suppress": "N", "umlscui": ""},
                {"rxcui": "861006", "name": "metformin hydrochloride 1000 MG Oral Tablet", "synonym": "metformin HCl 1 GM Oral Tablet", "tty": "SCD", "language": "ENG", "suppress": "N", "umlscui": ""},
            ]},
        ],
    }

    def _simple(name: str, rxcui: str, tty: str) -> dict:
        return {
            "name": None,
            "conceptGroup": [{"tty": tty, "conceptProperties": [
                {"rxcui": rxcui, "name": name, "synonym": "", "tty": tty, "language": "ENG", "suppress": "N", "umlscui": ""},
            ]}],
        }

    return {
        "metformin": metformin,
        "lisinopril": _simple("lisinopril", "29046", "IN"),
        "atorvastatin": _simple("atorvastatin", "83367", "IN"),
        "empagliflozin": _simple("empagliflozin", "1296908", "IN"),
        "insulin glargine": _simple("insulin glargine", "1098659", "SCD"),
        "aspirin": _simple("aspirin", "1191", "IN"),
        "metoprolol tartrate": _simple("metoprolol tartrate", "6887", "SCD"),
        "glipizide": _simple("glipizide", "4493", "IN"),
    }


def _seed_rxnorm_properties_data() -> Dict[str, dict]:
    def _props(rxcui: str, name: str, tty: str) -> dict:
        return {"properties": {
            "rxcui": rxcui, "name": name, "synonym": "", "tty": tty,
            "language": "ENG", "suppress": "N", "umlscui": "",
        }}

    return {
        "6809": _props("6809", "metformin", "IN"),
        "861007": _props("861007", "metformin hydrochloride 500 MG Oral Tablet", "SCD"),
        "861012": _props("861012", "metformin hydrochloride 850 MG Oral Tablet", "SCD"),
        "861006": _props("861006", "metformin hydrochloride 1000 MG Oral Tablet", "SCD"),
        "861008": _props("861008", "metformin hydrochloride 500 MG Oral Tablet [Glucophage]", "SBD"),
        "861821": _props("861821", "metformin hydrochloride 500 MG / sitagliptin phosphate 50 MG Oral Tablet [Janumet]", "SBD"),
        "860977": _props("860977", "24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet [Glucophage]", "SBD"),
        "29046": _props("29046", "lisinopril", "IN"),
        "314076": _props("314076", "lisinopril 10 MG Oral Tablet", "SCD"),
        "83367": _props("83367", "atorvastatin", "IN"),
        "1296908": _props("1296908", "empagliflozin", "IN"),
        "1098659": _props("1098659", "insulin glargine", "SCD"),
        "1191": _props("1191", "aspirin", "IN"),
        "6887": _props("6887", "metoprolol tartrate", "SCD"),
        "4493": _props("4493", "glipizide", "IN"),
    }


def _seed_drug_labels_data() -> Dict[str, dict]:
    metformin_2024 = {
        "effective_time": "20240101",
        "boxed_warning": ["LACTIC ACIDOSIS: Postmarketing cases of metformin-associated lactic acidosis have resulted in death, hypothermia, hypotension, and resistant bradyarrhythmias. If metabolic acidosis is suspected, discontinue metformin and hospitalize the patient immediately. Discontinue metformin at the time of or prior to the procedure for iodinated contrast imaging in patients with eGFR between 30 and 60 mL/min/1.73 m2."],
        "contraindications": ["Severe renal impairment (eGFR below 30 mL/min/1.73 m2)", "Hypersensitivity to metformin", "Acute or chronic metabolic acidosis, including diabetic ketoacidosis"],
        "warnings": ["Lactic acidosis: Lactic acidosis is a rare but serious complication that can occur due to metformin accumulation.", "Metformin does not increase the risk of hypoglycemia when used as monotherapy."],
        "drug_interactions": ["Carbonic anhydrase inhibitors may increase the risk of lactic acidosis.", "Alcohol is known to potentiate the effect of metformin on lactate metabolism.", "Drugs that reduce renal function may increase the risk of metformin accumulation."],
        "indications_and_usage": ["Metformin hydrochloride tablets are indicated as an adjunct to diet and exercise to improve glycemic control in adults with type 2 diabetes mellitus."],
        "dosage_and_administration": ["Start at 500 mg twice a day or 850 mg once a day with meals. Titrate gradually."],
        "adverse_reactions": ["Gastrointestinal symptoms such as diarrhea, nausea, and abdominal discomfort are the most common adverse reactions."],
        "pregnancy": ["Limited data on the use of metformin in pregnant women are not sufficient to determine a drug-associated risk of major birth defects or miscarriage."],
        "openfda": {
            "brand_name": ["GLUCOPHAGE"], "generic_name": ["METFORMIN HYDROCHLORIDE"],
            "product_ndc": ["0003-xxxx"], "rxcui": ["6809", "861007", "861012", "861006", "861008", "861821", "860977"], "spl_set_id": ["xxxx-xxxx-xxxx-xxxx"],
            "product_type": ["HUMAN PRESCRIPTION DRUG"], "route": ["ORAL"],
            "substance_name": ["METFORMIN HYDROCHLORIDE"], "manufacturer_name": ["Verdugo Pharma"], "effective_time": "20240101",
        },
    }
    metformin_2022 = {
        "effective_time": "20220101",
        "boxed_warning": ["LACTIC ACIDOSIS: Postmarketing cases of metformin-associated lactic acidosis have resulted in death. Discontinue metformin at the time of or prior to iodinated contrast procedures when eGFR is between 30 and 60 mL/min/1.73 m2."],
        "contraindications": ["Severe renal impairment (eGFR below 30 mL/min/1.73 m2)", "Hypersensitivity to metformin"],
        "warnings": ["Lactic acidosis: Lactic acidosis is a rare but serious complication that can occur due to metformin accumulation."],
        "drug_interactions": ["Carbonic anhydrase inhibitors may increase the risk of lactic acidosis.", "Alcohol is known to potentiate the effect of metformin on lactate metabolism."],
        "indications_and_usage": ["Metformin hydrochloride tablets are indicated as an adjunct to diet and exercise to improve glycemic control in adults with type 2 diabetes mellitus."],
        "dosage_and_administration": ["Start at 500 mg twice a day or 850 mg once a day with meals."],
        "adverse_reactions": ["Diarrhea, nausea, and abdominal discomfort are the most common adverse reactions."],
        "pregnancy": ["Limited data are available regarding metformin use in pregnancy."],
        "openfda": {
            "brand_name": ["METFORMIN HYDROCHLORIDE"], "generic_name": ["METFORMIN HYDROCHLORIDE"],
            "product_ndc": ["xxxx-xxxx"], "rxcui": ["6809", "861007", "861012", "861006", "861008", "861821", "860977"], "spl_set_id": ["yyyy-yyyy-yyyy-yyyy"],
            "product_type": ["HUMAN PRESCRIPTION DRUG"], "route": ["ORAL"],
            "substance_name": ["METFORMIN HYDROCHLORIDE"], "manufacturer_name": ["Burbank Generics"], "effective_time": "20220101",
        },
    }
    lisinopril = {
        "effective_time": "20231101",
        "boxed_warning": [],
        "contraindications": ["History of angioedema related to previous treatment with an ACE inhibitor.", "Hypersensitivity to lisinopril."],
        "warnings": ["Angioedema: Angioedema of the face, extremities, lips, tongue, glottis, and larynx has been reported.", "Pregnancy: Drugs that act directly on the renin-angiotensin system can cause injury and death to the developing fetus.", "Hypotension: Symptomatic hypotension may occur in patients who are volume depleted."],
        "drug_interactions": ["Potassium supplements and potassium-sparing diuretics may increase the risk of hyperkalemia.", "NSAIDs may reduce the antihypertensive effect of lisinopril."],
        "indications_and_usage": ["Lisinopril tablets are indicated for the treatment of hypertension."],
        "dosage_and_administration": ["Start at 10 mg once daily."],
        "adverse_reactions": ["Headache, dizziness, and cough."],
        "pregnancy": ["When pregnancy is detected, discontinue lisinopril as soon as possible."],
        "openfda": {
            "brand_name": ["ZESTRIL"], "generic_name": ["LISINOPRIL"],
            "product_ndc": ["xxxx-xxxx"], "rxcui": ["29046", "314076"], "spl_set_id": ["zzzz-zzzz-zzzz-zzzz"],
            "product_type": ["HUMAN PRESCRIPTION DRUG"], "route": ["ORAL"],
            "substance_name": ["LISINOPRIL"], "manufacturer_name": ["Burbank Generics"], "effective_time": "20231101",
        },
    }
    return {
        "label-metformin-20240101": metformin_2024,
        "label-metformin-20220101": metformin_2022,
        "label-lisinopril-20231101": lisinopril,
    }


def _trial_dict(
    nct_id: str,
    brief_title: str,
    official_title: str,
    overall_status: str,
    phase: Optional[str],
    conditions: List[str],
    enrollment: int,
    lead_sponsor: str,
    lead_class: str,
    org_full: str,
    brief_summary: str,
    start_date: str,
    primary_completion: str,
    first_post: str,
    last_update: str,
    intervention_type: Optional[str],
    intervention_name: Optional[str],
    intervention_desc: str,
) -> dict:
    phases: List[str] = [] if phase is None or phase == "NA" else [phase]
    interventional = intervention_type is not None and intervention_name is not None
    return {
        "protocolSection": {
            "identificationModule": {
                "nctId": nct_id,
                "briefTitle": brief_title,
                "officialTitle": official_title,
                "organization": {"fullName": org_full, "class": "OTHER"},
            },
            "statusModule": {
                "overallStatus": overall_status,
                "startDateStruct": {"date": start_date, "type": "ACTUAL"},
                "primaryCompletionDateStruct": {"date": primary_completion, "type": "ANTICIPATED"},
                "studyFirstPostDateStruct": {"date": first_post, "type": "ACTUAL"},
                "lastUpdatePostDateStruct": {"date": last_update, "type": "ACTUAL"},
            },
            "sponsorCollaboratorsModule": {"leadSponsor": {"name": lead_sponsor, "class": lead_class}, "collaborators": []},
            "descriptionModule": {"briefSummary": brief_summary},
            "conditionsModule": {"conditions": conditions},
            "designModule": {
                "studyType": "INTERVENTIONAL" if interventional else "OBSERVATIONAL",
                "phases": phases,
                "enrollmentInfo": {"count": enrollment, "type": "ANTICIPATED"},
                "designInfo": {
                    "allocation": "RANDOMIZED" if interventional else "NA",
                    "interventionModel": "PARALLEL" if interventional else "SINGLE_GROUP",
                    "primaryPurpose": "TREATMENT",
                    "masking": "QUADRUPLE" if interventional else "NONE",
                },
            },
            "armsInterventionsModule": {
                "armGroups": [],
                "interventions": [] if not interventional else [
                    {"interventionType": intervention_type, "interventionName": intervention_name, "description": intervention_desc},
                ],
            },
            "outcomesModule": {
                "primaryOutcomes": [{"measure": "Change from baseline in primary endpoint", "timeFrame": "At study completion"}],
                "secondaryOutcomes": [],
            },
            "eligibilityModule": {
                "sex": "ALL", "minimumAge": "18 Years", "maximumAge": "75 Years", "healthyVolunteers": False,
                "eligibilityCriteria": {"text": "Inclusion Criteria: Adults with the study condition.  Exclusion Criteria: As defined by the protocol."},
            },
            "contactsLocationsModule": {
                "overallContacts": [{"name": "Clinical Trials Information", "role": "CONTACT"}],
                "locations": [{"facility": "Verdugo Community Health Center", "city": "Burbank", "state": "CA", "country": "United States", "zip": "91504"}],
            },
        },
        "derivedSection": {
            "miscInfoModule": {"versionHolder": "2026-05-01"},
            "conditionBrowseModule": {"meshes": [{"term": "Diabetes Mellitus, Type 2", "id": "D003924"}]},
        },
        "hasResults": False,
    }


def _seed_clinical_trials_data() -> Dict[str, dict]:
    return {
        "NCT04550104": _trial_dict(
            "NCT04550104", "A Study of Dapagliflozin in Adults With Type 2 Diabetes",
            "A Phase 3, Randomized, Double-Blind Study of Dapagliflozin in Adults With Type 2 Diabetes Mellitus",
            "RECRUITING", "PHASE3", ["Type 2 Diabetes Mellitus"], 220,
            "Nova Diabetes Therapeutics", "INDUSTRY", "Verdugo Clinical Research Network",
            "This study evaluates the efficacy and safety of dapagliflozin compared with placebo in adults with type 2 diabetes.",
            "2025-09-01", "2027-03-01", "2025-08-15", "2026-05-15",
            "DRUG", "Dapagliflozin", "10 mg oral tablet daily",
        ),
        "NCT05106829": _trial_dict(
            "NCT05106829", "Semaglutide vs. Insulin Glargine in Type 2 Diabetes",
            "A Randomized Trial Comparing Semaglutide and Insulin Glargine in Type 2 Diabetes Mellitus",
            "RECRUITING", "PHASE3", ["Type 2 Diabetes Mellitus"], 180,
            "Verdugo Metabolic Research", "INDUSTRY", "Verdugo Clinical Research Network",
            "This study compares glycemic control with semaglutide versus insulin glargine in adults with type 2 diabetes.",
            "2025-10-01", "2027-06-01", "2025-09-10", "2026-05-01",
            "DRUG", "Semaglutide", "Once-weekly subcutaneous injection",
        ),
        "NCT05371786": _trial_dict(
            "NCT05371786", "Digital Diabetes Self-Management Program",
            "A Pragmatic Study of a Digital Diabetes Self-Management Program",
            "RECRUITING", "NA", ["Type 2 Diabetes Mellitus"], 400,
            "Burbank Digital Health", "OTHER", "Verdugo Community Health Center",
            "This study evaluates a digital self-management program for adults with type 2 diabetes.",
            "2026-01-15", "2027-12-01", "2026-01-01", "2026-04-20",
            None, None, "",
        ),
        "NCT04757987": _trial_dict(
            "NCT04757987", "Remote Blood Pressure Monitoring in Diabetes",
            "Remote Blood Pressure Monitoring in Patients With Diabetes",
            "RECRUITING", "NA", ["Hypertension; Diabetes Mellitus, Type 2"], 150,
            "Verdugo Cardiovascular Group", "OTHER", "Verdugo Community Health Center",
            "This study evaluates remote blood pressure monitoring in adults with diabetes and hypertension.",
            "2025-08-01", "2026-11-01", "2025-07-20", "2026-04-10",
            None, None, "",
        ),
        "NCT04852770": _trial_dict(
            "NCT04852770", "Biomarker-Guided Therapy in Type 2 Diabetes",
            "A Phase 2 Biomarker-Guided Study in Type 2 Diabetes Mellitus",
            "ACTIVE_NOT_RECRUITING", "PHASE2", ["Type 2 Diabetes Mellitus"], 90,
            "Verdugo Clinical Research Network", "INDUSTRY", "Verdugo Clinical Research Network",
            "This study evaluates biomarker-guided therapy in type 2 diabetes.",
            "2024-06-01", "2026-09-01", "2024-05-15", "2026-03-01",
            "DRUG", "Metformin", "500 mg oral tablet twice daily",
        ),
        "NCT04923412": _trial_dict(
            "NCT04923412", "GLP-1 Receptor Agonist Adherence Study",
            "A Study of GLP-1 Receptor Agonist Adherence in Type 2 Diabetes",
            "NOT_YET_RECRUITING", "PHASE4", ["Type 2 Diabetes Mellitus"], 260,
            "Burbank Health Systems", "OTHER", "Verdugo Clinical Research Network",
            "This study measures adherence to GLP-1 receptor agonists in type 2 diabetes.",
            "2026-07-01", "2028-01-01", "2026-06-15", "2026-02-15",
            "DRUG", "GLP-1 receptor agonist", "Once-weekly injection",
        ),
        "NCT04432610": _trial_dict(
            "NCT04432610", "Continuous Glucose Monitoring in Primary Care",
            "Continuous Glucose Monitoring in Primary Care for Type 2 Diabetes",
            "RECRUITING", "NA", ["Diabetes Mellitus, Type 2"], 320,
            "Verdugo Community Health Center", "OTHER", "Verdugo Community Health Center",
            "This study evaluates continuous glucose monitoring in primary care.",
            "2025-06-01", "2026-12-01", "2025-05-20", "2026-03-25",
            None, None, "",
        ),
        "NCT05061745": _trial_dict(
            "NCT05061745", "Lifestyle Intervention for Prediabetes",
            "A Lifestyle Intervention for Adults With Prediabetes",
            "RECRUITING", "NA", ["Prediabetes"], 500,
            "Verdugo Wellness Institute", "OTHER", "Verdugo Community Health Center",
            "This study evaluates a lifestyle intervention for prediabetes.",
            "2025-09-15", "2027-09-01", "2025-09-01", "2026-04-05",
            None, None, "",
        ),
        "NCT05209216": _trial_dict(
            "NCT05209216", "SGLT2 Inhibitor Cardiovascular Outcomes",
            "SGLT2 Inhibitor Cardiovascular Outcomes in Type 2 Diabetes and Heart Failure",
            "ACTIVE_NOT_RECRUITING", "PHASE3", ["Type 2 Diabetes Mellitus; Heart Failure"], 700,
            "Verdugo Cardiovascular Group", "INDUSTRY", "Verdugo Clinical Research Network",
            "This study evaluates cardiovascular outcomes with SGLT2 inhibitors.",
            "2024-03-01", "2027-05-01", "2024-02-15", "2026-01-15",
            "DRUG", "Empagliflozin", "10 mg oral tablet daily",
        ),
    }


# ---------------------------------------------------------------------------
# FHIR primitives
# ---------------------------------------------------------------------------
class Coding(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    system: Optional[str] = Field(default=None, description="Coding system URI")
    code: Optional[str] = Field(default=None, description="Symbol in the system")
    display: Optional[str] = Field(default=None, description="Human-readable representation")
    version: Optional[str] = Field(default=None, description="Version of the system")


class CodeableConcept(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    coding: List[Coding] = Field(default_factory=list, description="Codings for the concept")
    text: Optional[str] = Field(default=None, description="Plain-text representation")


class Reference(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    reference: str = Field(..., description="Resource reference, e.g. Patient/pat-alvarez")
    display: Optional[str] = Field(default=None, description="Text alternative for the resource")


class Identifier(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    use: Optional[str] = Field(default=None, description="usual | official | temp | secondary")
    type: Optional[CodeableConcept] = Field(default=None, description="Identifier type")
    system: Optional[str] = Field(default=None, description="Namespace for the identifier")
    value: Optional[str] = Field(default=None, description="Identifier value")
    assigner: Optional[Dict[str, str]] = Field(default=None, description="Organization that issued the identifier")


class HumanName(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    use: Optional[str] = Field(default=None, description="usual | official | temp | nickname | maiden")
    family: Optional[str] = Field(default=None, description="Family name")
    given: List[str] = Field(default_factory=list, description="Given names")
    prefix: List[str] = Field(default_factory=list, description="Name prefixes")
    suffix: List[str] = Field(default_factory=list, description="Name suffixes")


class ContactPoint(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    system: Optional[str] = Field(default=None, description="phone | fax | email | pager | url | sms")
    value: Optional[str] = Field(default=None, description="Contact value")
    use: Optional[str] = Field(default=None, description="home | work | temp | old | mobile")
    rank: Optional[int] = Field(default=None, ge=1, description="Preferred order of use")


class Address(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    use: Optional[str] = Field(default=None, description="home | work | temp | old | billing")
    line: List[str] = Field(default_factory=list, description="Street lines")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="State or province")
    postalCode: Optional[str] = Field(default=None, description="Postal code")
    country: Optional[str] = Field(default=None, description="Country")


class PatientContact(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    relationship: List[CodeableConcept] = Field(default_factory=list, description="Relationship codings")
    name: Optional[HumanName] = Field(default=None, description="Contact name")
    telecom: List[ContactPoint] = Field(default_factory=list, description="Contact telecom details")
    gender: Optional[str] = Field(default=None, description="male | female | other | unknown")


class Period(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    start: Optional[str] = Field(default=None, description="Start time (ISO 8601)")
    end: Optional[str] = Field(default=None, description="End time (ISO 8601)")


class Quantity(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    value: Optional[Union[int, float]] = Field(default=None, description="Numeric value")
    unit: Optional[str] = Field(default=None, description="Unit representation")
    system: Optional[str] = Field(default=None, description="Unit system URI (UCUM)")
    code: Optional[str] = Field(default=None, description="Coded form of the unit")


class Range(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    low: Optional[Quantity] = Field(default=None, description="Low limit")
    high: Optional[Quantity] = Field(default=None, description="High limit")
    text: Optional[str] = Field(default=None, description="Text representation of the range")


# ---------------------------------------------------------------------------
# FHIR resources
# ---------------------------------------------------------------------------
class Patient(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Patient"] = "Patient"
    id: str = Field(..., description="Server-assigned logical id")
    identifier: List[Identifier] = Field(default_factory=list, description="Business identifiers")
    active: bool = Field(default=True, description="Whether the record is active")
    name: List[HumanName] = Field(default_factory=list, description="Patient names")
    telecom: List[ContactPoint] = Field(default_factory=list, description="Contact details")
    gender: Optional[str] = Field(default=None, description="male | female | other | unknown")
    birthDate: Optional[str] = Field(default=None, description="Birth date YYYY-MM-DD")
    deceasedBoolean: bool = Field(default=False, description="Whether the patient is deceased")
    address: List[Address] = Field(default_factory=list, description="Postal addresses")
    contact: List[PatientContact] = Field(default_factory=list, description="Emergency contacts")
    managingOrganization: Optional[Reference] = Field(default=None, description="Managing organization reference")
    language: Optional[str] = Field(default="en", description="Default communication language")


class PractitionerQualification(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    code: Optional[CodeableConcept] = Field(default=None, description="Qualification code")


class Practitioner(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Practitioner"] = "Practitioner"
    id: str = Field(..., description="Server-assigned logical id")
    name: List[HumanName] = Field(default_factory=list, description="Practitioner names")
    telecom: List[ContactPoint] = Field(default_factory=list, description="Contact details")
    qualification: List[PractitionerQualification] = Field(default_factory=list, description="Qualifications")


class Organization(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Organization"] = "Organization"
    id: str = Field(..., description="Server-assigned logical id")
    identifier: List[Identifier] = Field(default_factory=list, description="Business identifiers")
    active: bool = Field(default=True, description="Whether the organization is active")
    name: Optional[str] = Field(default=None, description="Organization name")
    telecom: List[ContactPoint] = Field(default_factory=list, description="Contact details")
    address: List[Address] = Field(default_factory=list, description="Postal addresses")
    type: List[CodeableConcept] = Field(default_factory=list, description="Organization types")


class Encounter(BaseModel):
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True, exclude_none=True)

    resourceType: Literal["Encounter"] = "Encounter"
    id: str = Field(..., description="Server-assigned logical id")
    status: str = Field(default="finished", description="planned|arrived|triaged|in-progress|onleave|finished|cancelled|entered-in-error")
    encounterClass: Optional[CodeableConcept] = Field(default=None, alias="class", description="ActCode class, e.g. AMB")
    type: List[CodeableConcept] = Field(default_factory=list, description="Encounter type codings")
    subject: Optional[Reference] = Field(default=None, description="Patient reference")
    period: Optional[Period] = Field(default=None, description="Encounter period")
    serviceProvider: Optional[Reference] = Field(default=None, description="Organization reference")
    reasonCode: List[CodeableConcept] = Field(default_factory=list, description="Reasons for the encounter")
    diagnosis: List[Dict[str, str]] = Field(default_factory=list, description="Diagnosis references")


class Condition(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Condition"] = "Condition"
    id: str = Field(..., description="Server-assigned logical id")
    clinicalStatus: Optional[CodeableConcept] = Field(default=None, description="Clinical status coding")
    verificationStatus: Optional[CodeableConcept] = Field(default=None, description="Verification status coding")
    category: List[CodeableConcept] = Field(default_factory=list, description="Condition categories")
    code: Optional[CodeableConcept] = Field(default=None, description="SNOMED CT code")
    severity: Optional[CodeableConcept] = Field(default=None, description="Severity coding")
    subject: Optional[Reference] = Field(default=None, description="Patient reference")
    onsetDateTime: Optional[str] = Field(default=None, description="When the condition began")
    recordedDate: Optional[str] = Field(default=None, description="When the condition was recorded")
    recorder: Optional[Reference] = Field(default=None, description="Who recorded the condition")
    asserter: Optional[Reference] = Field(default=None, description="Who asserted the condition")


class ObservationComponent(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    code: Optional[CodeableConcept] = Field(default=None, description="Component LOINC code")
    valueQuantity: Optional[Quantity] = Field(default=None, description="Component value")


class Observation(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Observation"] = "Observation"
    id: str = Field(..., description="Server-assigned logical id")
    status: str = Field(default="final", description="registered|preliminary|final|amended|corrected|cancelled|entered-in-error")
    category: List[CodeableConcept] = Field(default_factory=list, description="Observation categories")
    code: Optional[CodeableConcept] = Field(default=None, description="LOINC code")
    subject: Optional[Reference] = Field(default=None, description="Patient reference")
    encounter: Optional[Reference] = Field(default=None, description="Encounter reference")
    effectiveDateTime: Optional[str] = Field(default=None, description="When the observation was taken")
    valueQuantity: Optional[Quantity] = Field(default=None, description="Numeric value with UCUM unit")
    component: Optional[List[ObservationComponent]] = Field(default=None, description="Panel components")
    referenceRange: Optional[List[Range]] = Field(default=None, description="Reference ranges")


class DiagnosticReport(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["DiagnosticReport"] = "DiagnosticReport"
    id: str = Field(..., description="Server-assigned logical id")
    status: str = Field(default="final", description="registered|partial|preliminary|final|amended|corrected|appended|cancelled|entered-in-error")
    category: List[CodeableConcept] = Field(default_factory=list, description="Report categories")
    code: Optional[CodeableConcept] = Field(default=None, description="LOINC code")
    subject: Optional[Reference] = Field(default=None, description="Patient reference")
    effectiveDateTime: Optional[str] = Field(default=None, description="Clinical date of the report")
    issued: Optional[str] = Field(default=None, description="When the report was issued")
    performer: List[Reference] = Field(default_factory=list, description="Performer references")
    conclusion: Optional[str] = Field(default=None, description="Narrative conclusion")
    conclusionCode: List[CodeableConcept] = Field(default_factory=list, description="Conclusion codes")
    result: List[Reference] = Field(default_factory=list, description="Observation references")


class TimingRepeat(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    frequency: Optional[int] = Field(default=None, ge=1, description="Number of repetitions")
    period: Optional[Union[int, float]] = Field(default=None, ge=0, description="Period between repetitions")
    periodUnit: Optional[str] = Field(default=None, description="s | min | h | d | wk | mo | a")


class Timing(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    repeat: Optional[TimingRepeat] = Field(default=None, description="Repeat rules")


class DoseAndRate(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    doseQuantity: Optional[Quantity] = Field(default=None, description="Dose quantity")


class DosageInstruction(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    sequence: Optional[int] = Field(default=None, description="Order of dosage instructions")
    text: Optional[str] = Field(default=None, description="Free-text dosage instruction")
    timing: Optional[Timing] = Field(default=None, description="Timing of administration")
    route: Optional[CodeableConcept] = Field(default=None, description="Route of administration")
    doseAndRate: List[DoseAndRate] = Field(default_factory=list, description="Dose and rate")


class DispenseRequest(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    numberOfRepeatsAllowed: Optional[int] = Field(default=None, ge=0, description="Number of refills")
    quantity: Optional[Quantity] = Field(default=None, description="Quantity dispensed")
    expectedSupplyDuration: Optional[Quantity] = Field(default=None, description="Expected supply duration")


class Substitution(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    allowedBoolean: Optional[bool] = Field(default=None, description="Whether substitution is allowed")


class MedicationRequest(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["MedicationRequest"] = "MedicationRequest"
    id: str = Field(..., description="Server-assigned logical id")
    status: str = Field(default="active", description="active|on-hold|cancelled|completed|stopped|draft|entered-in-error")
    intent: str = Field(default="order", description="proposal|plan|order|original-order|reflex-order|filler-order|instance-order")
    medicationCodeableConcept: Optional[CodeableConcept] = Field(default=None, description="RxNorm-coded medication")
    subject: Optional[Reference] = Field(default=None, description="Patient reference")
    authoredOn: Optional[str] = Field(default=None, description="When the order was written")
    requester: Optional[Reference] = Field(default=None, description="Practitioner reference")
    dosageInstruction: List[DosageInstruction] = Field(default_factory=list, description="Dosage instructions")
    dispenseRequest: Optional[DispenseRequest] = Field(default=None, description="Dispense request")
    substitution: Optional[Substitution] = Field(default=None, description="Substitution rules")


class Reaction(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    manifestation: List[CodeableConcept] = Field(default_factory=list, description="Manifestation codings")
    severity: Optional[str] = Field(default=None, description="mild | moderate | severe")
    exposureRoute: Optional[CodeableConcept] = Field(default=None, description="Route of exposure")


class AllergyIntolerance(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["AllergyIntolerance"] = "AllergyIntolerance"
    id: str = Field(..., description="Server-assigned logical id")
    clinicalStatus: Optional[CodeableConcept] = Field(default=None, description="active|inactive|resolved")
    verificationStatus: Optional[CodeableConcept] = Field(default=None, description="unconfirmed|confirmed|refuted|entered-in-error")
    type: Optional[str] = Field(default=None, description="allergy | intolerance")
    category: List[str] = Field(default_factory=list, description="food|medication|environment|biologic")
    criticality: Optional[str] = Field(default=None, description="low | high | unable-to-assess")
    code: Optional[CodeableConcept] = Field(default=None, description="SNOMED CT code")
    patient: Optional[Reference] = Field(default=None, description="Patient reference")
    onsetDateTime: Optional[str] = Field(default=None, description="When the allergy began")
    recordedDate: Optional[str] = Field(default=None, description="When the allergy was recorded")
    recorder: Optional[Reference] = Field(default=None, description="Who recorded the allergy")
    asserter: Optional[Reference] = Field(default=None, description="Who asserted the allergy")
    lastOccurrence: Optional[str] = Field(default=None, description="Date of the last reaction")
    reaction: List[Reaction] = Field(default_factory=list, description="Reactions")


class Schedule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Schedule"] = "Schedule"
    id: str = Field(..., description="Server-assigned logical id")
    active: bool = Field(default=True, description="Whether the schedule is active")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="Service types")
    actor: List[Reference] = Field(default_factory=list, description="Practitioner references")
    planningHorizon: Optional[Period] = Field(default=None, description="Period of availability")


class Slot(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Slot"] = "Slot"
    id: str = Field(..., description="Server-assigned logical id")
    serviceCategory: List[CodeableConcept] = Field(default_factory=list, description="Service categories")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="Service types")
    specialty: List[CodeableConcept] = Field(default_factory=list, description="Clinical specialties")
    appointmentType: Optional[CodeableConcept] = Field(default=None, description="Appointment type coding")
    schedule: Optional[Reference] = Field(default=None, description="Schedule reference")
    status: str = Field(default="free", description="free|busy|busy-unavailable|busy-tentative|entered-in-error")
    start: str = Field(..., description="ISO 8601 start datetime")
    end: str = Field(..., description="ISO 8601 end datetime")
    comment: Optional[str] = Field(default=None, description="Free-text comment")


class AppointmentParticipant(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    type: List[CodeableConcept] = Field(default_factory=list, description="Participation type codings")
    actor: Optional[Reference] = Field(default=None, description="Actor reference")
    required: Optional[str] = Field(default=None, description="required | optional | information-only")
    status: Optional[str] = Field(default=None, description="accepted|declined|tentative|needs-action")


class Appointment(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Appointment"] = "Appointment"
    id: str = Field(..., description="Server-assigned logical id")
    status: str = Field(default="booked", description="proposed|pending|booked|arrived|fulfilled|cancelled|noshow|entered-in-error")
    serviceCategory: List[CodeableConcept] = Field(default_factory=list, description="Service categories")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="Service types")
    specialty: List[CodeableConcept] = Field(default_factory=list, description="Clinical specialties")
    appointmentType: Optional[CodeableConcept] = Field(default=None, description="Appointment type coding")
    reasonReference: List[Reference] = Field(default_factory=list, description="Condition references")
    priority: Optional[int] = Field(default=None, description="Appointment priority")
    description: Optional[str] = Field(default=None, description="Free-text description")
    start: Optional[str] = Field(default=None, description="ISO 8601 start")
    end: Optional[str] = Field(default=None, description="ISO 8601 end")
    created: Optional[str] = Field(default=None, description="ISO 8601 creation timestamp")
    comment: Optional[str] = Field(default=None, description="Free-text comment")
    slot: List[Reference] = Field(default_factory=list, description="Slot references")
    participant: List[AppointmentParticipant] = Field(default_factory=list, description="Participants")


FhirResource = Union[
    Patient, Practitioner, Organization, Encounter, Condition, Observation,
    DiagnosticReport, MedicationRequest, AllergyIntolerance, Schedule, Slot, Appointment,
]


class BundleEntry(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    fullUrl: Optional[str] = Field(default=None, description="Absolute URL of the resource")
    search: Optional[Dict[str, str]] = Field(default=None, description="Search metadata")
    resource: Optional[FhirResource] = Field(default=None, description="The contained resource")


class Bundle(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    resourceType: Literal["Bundle"] = "Bundle"
    type: str = Field(default="searchset", description="Bundle type")
    total: int = Field(default=0, ge=0, description="Number of matching resources")
    link: List[Dict[str, str]] = Field(default_factory=list, description="Pagination links")
    entry: List[BundleEntry] = Field(default_factory=list, description="Bundle entries")


# ---------------------------------------------------------------------------
# External knowledge service records
# ---------------------------------------------------------------------------
class ConceptProperty(BaseModel):
    rxcui: Optional[str] = Field(default=None, description="RxNorm concept identifier")
    name: Optional[str] = Field(default=None, description="RxNorm display name")
    synonym: Optional[str] = Field(default=None, description="Synonym or empty string")
    tty: Optional[str] = Field(default=None, description="Term type, e.g. IN, SCD, SBD")
    language: Optional[str] = Field(default=None, description="Language, typically ENG")
    suppress: Optional[str] = Field(default=None, description="Suppression flag, typically N")
    umlscui: Optional[str] = Field(default=None, description="UMLS CUI or empty string")


class ConceptGroup(BaseModel):
    tty: Optional[str] = Field(default=None, description="Term type of the group")
    conceptProperties: List[ConceptProperty] = Field(default_factory=list, description="Concepts in the group")


class DrugGroup(BaseModel):
    name: Optional[str] = Field(default=None, description="Drug name searched (null in verbatim responses)")
    conceptGroup: List[ConceptGroup] = Field(default_factory=list, description="Concept groups")


class RxProperties(BaseModel):
    properties: ConceptProperty = Field(..., description="Verbatim RxNorm properties object")


class OpenFDA(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    brand_name: List[str] = Field(default_factory=list, description="Brand names")
    generic_name: List[str] = Field(default_factory=list, description="Generic names")
    product_ndc: List[str] = Field(default_factory=list, description="Product NDC codes")
    rxcui: List[str] = Field(default_factory=list, description="RxNorm cross-reference identifiers")
    spl_set_id: List[str] = Field(default_factory=list, description="SPL set identifiers")
    product_type: List[str] = Field(default_factory=list, description="Product types")
    route: List[str] = Field(default_factory=list, description="Routes of administration")
    substance_name: List[str] = Field(default_factory=list, description="Substance names")
    manufacturer_name: List[str] = Field(default_factory=list, description="Manufacturer names")
    effective_time: Optional[str] = Field(default=None, description="Effective time YYYYMMDD")


class DrugLabelResult(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    effective_time: Optional[str] = Field(default=None, description="Label effective time YYYYMMDD")
    boxed_warning: List[str] = Field(default_factory=list, description="Boxed warning sections")
    warnings: List[str] = Field(default_factory=list, description="Warning sections")
    contraindications: List[str] = Field(default_factory=list, description="Contraindication sections")
    drug_interactions: List[str] = Field(default_factory=list, description="Drug interaction sections")
    indications_and_usage: List[str] = Field(default_factory=list, description="Indications and usage")
    dosage_and_administration: List[str] = Field(default_factory=list, description="Dosage and administration")
    adverse_reactions: List[str] = Field(default_factory=list, description="Adverse reactions")
    pregnancy: List[str] = Field(default_factory=list, description="Pregnancy sections")
    openfda: OpenFDA = Field(default_factory=OpenFDA, description="openFDA cross-reference object")


class DrugLabel(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    meta: Dict[str, str] = Field(default_factory=dict, description="openFDA metadata")
    results: List[DrugLabelResult] = Field(default_factory=list, description="SPL label records")


# ---------------------------------------------------------------------------
# ClinicalTrials.gov v2 records
# ---------------------------------------------------------------------------
class DateStruct(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    date: Optional[str] = Field(default=None, description="ISO date")
    type: Optional[str] = Field(default=None, description="ACTUAL | ANTICIPATED")


class OrganizationInfo(BaseModel):
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True, exclude_none=True)

    fullName: Optional[str] = Field(default=None, description="Organization full name")
    orgClass: Optional[str] = Field(default=None, alias="class", description="Organization class")


class IdentificationModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    nctId: Optional[str] = Field(default=None, description="NCT identifier")
    orgStudyId: Optional[str] = Field(default=None, description="Organization study id")
    briefTitle: Optional[str] = Field(default=None, description="Brief title")
    officialTitle: Optional[str] = Field(default=None, description="Official title")
    secondaryIdInfos: List[Dict[str, str]] = Field(default_factory=list, description="Secondary identifiers")
    organization: Optional[OrganizationInfo] = Field(default=None, description="Sponsor organization")


class StatusModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    statusVerifiedDate: Optional[str] = Field(default=None, description="Status verified date")
    overallStatus: Optional[str] = Field(default=None, description="Overall recruitment status")
    startDateStruct: Optional[DateStruct] = Field(default=None, description="Study start date")
    primaryCompletionDateStruct: Optional[DateStruct] = Field(default=None, description="Primary completion date")
    completionDateStruct: Optional[DateStruct] = Field(default=None, description="Completion date")
    studyFirstPostDateStruct: Optional[DateStruct] = Field(default=None, description="First posted date")
    lastUpdatePostDateStruct: Optional[DateStruct] = Field(default=None, description="Last update posted date")


class LeadSponsor(BaseModel):
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True, exclude_none=True)

    name: Optional[str] = Field(default=None, description="Lead sponsor name")
    sponsorClass: Optional[str] = Field(default=None, alias="class", description="Sponsor class")


class SponsorCollaboratorsModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    leadSponsor: Optional[LeadSponsor] = Field(default=None, description="Lead sponsor")
    collaborators: List[Dict[str, str]] = Field(default_factory=list, description="Collaborators")


class DescriptionModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    briefSummary: Optional[str] = Field(default=None, description="Brief summary")
    detailedDescription: Optional[str] = Field(default=None, description="Detailed description")


class ConditionsModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    conditions: List[str] = Field(default_factory=list, description="Study conditions")


class EnrollmentInfo(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    count: Optional[int] = Field(default=None, ge=0, description="Enrollment count")
    type: Optional[str] = Field(default=None, description="ANTICIPATED | ACTUAL")


class DesignInfo(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    allocation: Optional[str] = Field(default=None, description="Allocation type")
    interventionModel: Optional[str] = Field(default=None, description="Intervention model")
    primaryPurpose: Optional[str] = Field(default=None, description="Primary purpose")
    masking: Optional[str] = Field(default=None, description="Masking type")


class DesignModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    studyType: Optional[str] = Field(default=None, description="Study type")
    phases: List[str] = Field(default_factory=list, description="Study phases")
    enrollmentInfo: Optional[EnrollmentInfo] = Field(default=None, description="Enrollment information")
    designInfo: Optional[DesignInfo] = Field(default=None, description="Design information")


class Intervention(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    interventionType: Optional[str] = Field(default=None, description="Intervention type")
    interventionName: Optional[str] = Field(default=None, description="Intervention name")
    description: Optional[str] = Field(default=None, description="Intervention description")


class ArmsInterventionsModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    armGroups: List[Dict[str, str]] = Field(default_factory=list, description="Arm groups")
    interventions: List[Intervention] = Field(default_factory=list, description="Interventions")


class Outcome(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    measure: Optional[str] = Field(default=None, description="Outcome measure")
    timeFrame: Optional[str] = Field(default=None, description="Outcome time frame")


class OutcomesModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    primaryOutcomes: List[Outcome] = Field(default_factory=list, description="Primary outcomes")
    secondaryOutcomes: List[Outcome] = Field(default_factory=list, description="Secondary outcomes")


class EligibilityCriteria(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    text: Optional[str] = Field(default=None, description="Eligibility criteria text")


class EligibilityModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    sex: Optional[str] = Field(default=None, description="Eligible sex")
    minimumAge: Optional[str] = Field(default=None, description="Minimum age")
    maximumAge: Optional[str] = Field(default=None, description="Maximum age")
    healthyVolunteers: Optional[bool] = Field(default=None, description="Healthy volunteers accepted")
    stdAges: List[str] = Field(default_factory=list, description="Standard ages")
    eligibilityCriteria: Optional[EligibilityCriteria] = Field(default=None, description="Eligibility criteria")


class OverallContact(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    name: Optional[str] = Field(default=None, description="Contact name")
    role: Optional[str] = Field(default=None, description="Contact role")


class TrialLocation(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    facility: Optional[str] = Field(default=None, description="Facility name")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="State")
    country: Optional[str] = Field(default=None, description="Country")
    zip: Optional[str] = Field(default=None, description="Postal code")


class ContactsLocationsModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    overallContacts: List[OverallContact] = Field(default_factory=list, description="Overall contacts")
    locations: List[TrialLocation] = Field(default_factory=list, description="Locations")


class ProtocolSection(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    identificationModule: Optional[IdentificationModule] = Field(default=None, description="Identification module")
    statusModule: Optional[StatusModule] = Field(default=None, description="Status module")
    sponsorCollaboratorsModule: Optional[SponsorCollaboratorsModule] = Field(default=None, description="Sponsor module")
    descriptionModule: Optional[DescriptionModule] = Field(default=None, description="Description module")
    conditionsModule: Optional[ConditionsModule] = Field(default=None, description="Conditions module")
    designModule: Optional[DesignModule] = Field(default=None, description="Design module")
    armsInterventionsModule: Optional[ArmsInterventionsModule] = Field(default=None, description="Arms and interventions module")
    outcomesModule: Optional[OutcomesModule] = Field(default=None, description="Outcomes module")
    eligibilityModule: Optional[EligibilityModule] = Field(default=None, description="Eligibility module")
    contactsLocationsModule: Optional[ContactsLocationsModule] = Field(default=None, description="Contacts and locations module")


class MiscInfoModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    versionHolder: Optional[str] = Field(default=None, description="Version holder")


class MeSHTerm(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    term: Optional[str] = Field(default=None, description="MeSH term")
    id: Optional[str] = Field(default=None, description="MeSH identifier")


class ConditionBrowseModule(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    meshes: List[MeSHTerm] = Field(default_factory=list, description="MeSH browse terms")


class DerivedSection(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    miscInfoModule: Optional[MiscInfoModule] = Field(default=None, description="Misc info module")
    conditionBrowseModule: Optional[ConditionBrowseModule] = Field(default=None, description="Condition browse module")


class ClinicalTrial(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    protocolSection: Optional[ProtocolSection] = Field(default=None, description="Protocol section modules")
    derivedSection: Optional[DerivedSection] = Field(default=None, description="Derived modules")
    hasResults: bool = Field(default=False, description="Whether results are posted")


# ---------------------------------------------------------------------------
# Advisory output records
# ---------------------------------------------------------------------------
class PatientSummary(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    id: str = Field(..., description="Patient id")
    name: str = Field(..., description="Patient display name")
    age: int = Field(..., ge=0, description="Patient age")
    gender: str = Field(..., description="Patient gender")


class ConditionSummary(BaseModel):
    code: str = Field(..., description="SNOMED code")
    display: str = Field(..., description="SNOMED display")


class LabSummary(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    loinc: str = Field(..., description="LOINC code")
    display: str = Field(..., description="Lab display name")
    value: str = Field(..., description="Formatted lab value")
    target: Optional[str] = Field(default=None, description="Target range for the lab")
    reference_range: Optional[str] = Field(default=None, description="Reference range for the lab")
    at_target: bool = Field(..., description="Whether the lab is at target")


class MedicationSummary(BaseModel):
    id: str = Field(..., description="MedicationRequest id")
    display: str = Field(..., description="Medication display name")
    rxcui: str = Field(..., description="RxNorm identifier")
    resolved: bool = Field(..., description="Whether the concept resolved through RxNorm")


class BoxedWarningFlag(BaseModel):
    rxcui: str = Field(..., description="RxNorm identifier from the label")
    display: str = Field(..., description="Drug display name")
    label: str = Field(..., description="Boxed warning text")


class AllergyConflict(BaseModel):
    medication: str = Field(..., description="Medication display name")
    allergy: str = Field(..., description="Allergy display name")
    detail: str = Field(..., description="Conflict detail")


class RecruitingTrialSummary(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    nct_id: str = Field(..., description="NCT identifier")
    brief_title: str = Field(..., description="Brief title")
    status: str = Field(..., description="Overall status")
    phase: Optional[str] = Field(default=None, description="Study phase")


class FreeSlotSummary(BaseModel):
    model_config = ConfigDict(exclude_none=True)

    slot_id: str = Field(..., description="Slot id")
    start: str = Field(..., description="Slot start datetime")
    practitioner: Optional[str] = Field(default=None, description="Practitioner display name")


class VisitPrepSummary(BaseModel):
    patient: PatientSummary = Field(..., description="Patient summary")
    active_conditions: List[ConditionSummary] = Field(default_factory=list, description="Active conditions")
    latest_vitals: Dict[str, str] = Field(default_factory=dict, description="Latest vital-sign displays")
    latest_labs: List[LabSummary] = Field(default_factory=list, description="Latest laboratory displays")
    active_medications: List[MedicationSummary] = Field(default_factory=list, description="Active medications")
    boxed_warning_flags: List[BoxedWarningFlag] = Field(default_factory=list, description="Boxed-warning flags")
    allergy_conflicts: List[AllergyConflict] = Field(default_factory=list, description="Allergy conflicts")
    recruiting_trials: List[RecruitingTrialSummary] = Field(default_factory=list, description="Recruiting trials")
    next_free_slots: List[FreeSlotSummary] = Field(default_factory=list, description="Next free slots")
    verdict: str = Field(..., description="green|yellow|red")
    note: str = Field(default="suggestion", description="Fixed advisory label")


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------
# Typed seed wrappers: every default_factory must produce the declared model
# type (model instances), not plain dicts.
def seed_patients() -> Dict[str, Patient]:
    return {pid: Patient(**data) for pid, data in _seed_patients_data().items()}


def seed_practitioners() -> Dict[str, Practitioner]:
    return {pid: Practitioner(**data) for pid, data in _seed_practitioners_data().items()}


def seed_organizations() -> Dict[str, Organization]:
    return {pid: Organization(**data) for pid, data in _seed_organizations_data().items()}


def seed_encounters() -> Dict[str, Encounter]:
    return {pid: Encounter(**data) for pid, data in _seed_encounters_data().items()}


def seed_conditions() -> Dict[str, Condition]:
    return {pid: Condition(**data) for pid, data in _seed_conditions_data().items()}


def seed_observations() -> Dict[str, Observation]:
    return {pid: Observation(**data) for pid, data in _seed_observations_data().items()}


def seed_diagnostic_reports() -> Dict[str, DiagnosticReport]:
    return {pid: DiagnosticReport(**data) for pid, data in _seed_diagnostic_reports_data().items()}


def seed_medication_requests() -> Dict[str, MedicationRequest]:
    return {pid: MedicationRequest(**data) for pid, data in _seed_medication_requests_data().items()}


def seed_allergies() -> Dict[str, AllergyIntolerance]:
    return {pid: AllergyIntolerance(**data) for pid, data in _seed_allergies_data().items()}


def seed_schedules() -> Dict[str, Schedule]:
    return {pid: Schedule(**data) for pid, data in _seed_schedules_data().items()}


def seed_slots() -> Dict[str, Slot]:
    return {pid: Slot(**data) for pid, data in _seed_slots_data().items()}


def seed_rxnorm_drugs() -> Dict[str, DrugGroup]:
    return {pid: DrugGroup(**data) for pid, data in _seed_rxnorm_drugs_data().items()}


def seed_rxnorm_properties() -> Dict[str, RxProperties]:
    return {pid: RxProperties(**data) for pid, data in _seed_rxnorm_properties_data().items()}


def seed_drug_labels() -> Dict[str, DrugLabel]:
    return {
        pid: DrugLabel(meta=dict(OPENFDA_META), results=[DrugLabelResult(**data)])
        for pid, data in _seed_drug_labels_data().items()
    }


def seed_clinical_trials() -> Dict[str, ClinicalTrial]:
    return {pid: ClinicalTrial(**data) for pid, data in _seed_clinical_trials_data().items()}


class BurbankCommunityClinicScenario(BaseModel):
    current_time: str = Field(default="2026-05-27T10:00:00-07:00", description="Current time as an ISO-8601 string")
    demo_date: str = Field(default="2026-05-27", description="Demo date used for age and horizon calculations")
    patients: Dict[str, Patient] = Field(default_factory=seed_patients, description="Patients keyed by id")
    practitioners: Dict[str, Practitioner] = Field(default_factory=seed_practitioners, description="Practitioners keyed by id")
    organizations: Dict[str, Organization] = Field(default_factory=seed_organizations, description="Organizations keyed by id")
    encounters: Dict[str, Encounter] = Field(default_factory=seed_encounters, description="Encounters keyed by id")
    conditions: Dict[str, Condition] = Field(default_factory=seed_conditions, description="Conditions keyed by id")
    observations: Dict[str, Observation] = Field(default_factory=seed_observations, description="Observations keyed by id")
    diagnostic_reports: Dict[str, DiagnosticReport] = Field(default_factory=seed_diagnostic_reports, description="DiagnosticReports keyed by id")
    medication_requests: Dict[str, MedicationRequest] = Field(default_factory=seed_medication_requests, description="MedicationRequests keyed by id")
    allergies: Dict[str, AllergyIntolerance] = Field(default_factory=seed_allergies, description="AllergyIntolerance resources keyed by id")
    schedules: Dict[str, Schedule] = Field(default_factory=seed_schedules, description="Schedules keyed by id")
    slots: Dict[str, Slot] = Field(default_factory=seed_slots, description="Slots keyed by id")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments keyed by id")
    default_location: Dict[str, str] = Field(default_factory=lambda: {
        "reference": "Location/loc-clinic-3",
        "display": "Exam Room 3, Verdugo Community Health Center",
    }, description="Default Location participant for bookings")
    rxnorm_drugs: Dict[str, DrugGroup] = Field(default_factory=seed_rxnorm_drugs, description="RxNorm drug search dictionary keyed by normalized name")
    rxnorm_properties: Dict[str, RxProperties] = Field(default_factory=seed_rxnorm_properties, description="RxNorm concept properties keyed by RXCUI")
    drug_labels: Dict[str, DrugLabel] = Field(default_factory=seed_drug_labels, description="openFDA drug labels keyed by label id")
    clinical_trials: Dict[str, ClinicalTrial] = Field(default_factory=seed_clinical_trials, description="ClinicalTrials.gov studies keyed by NCT id")
    appointment_counter: int = Field(default=0, ge=0, description="Counter used to disambiguate appointment ids")


DATABASE_SCHEMA = [
    Coding, CodeableConcept, Reference, Identifier, HumanName, ContactPoint, Address,
    PatientContact, Period, Quantity, Range,
    Patient, PractitionerQualification, Practitioner, Organization, Encounter, Condition,
    ObservationComponent, Observation, DiagnosticReport, TimingRepeat, Timing, DoseAndRate,
    DosageInstruction, DispenseRequest, Substitution, MedicationRequest, Reaction,
    AllergyIntolerance, Schedule, Slot, AppointmentParticipant, Appointment, BundleEntry, Bundle,
    ConceptProperty, ConceptGroup, DrugGroup, RxProperties, OpenFDA, DrugLabelResult, DrugLabel,
    DateStruct, OrganizationInfo, IdentificationModule, StatusModule, LeadSponsor,
    SponsorCollaboratorsModule, DescriptionModule, ConditionsModule, EnrollmentInfo, DesignInfo,
    DesignModule, Intervention, ArmsInterventionsModule, Outcome, OutcomesModule,
    EligibilityCriteria, EligibilityModule, OverallContact, TrialLocation, ContactsLocationsModule,
    ProtocolSection, MiscInfoModule, MeSHTerm, ConditionBrowseModule, DerivedSection, ClinicalTrial,
    PatientSummary, ConditionSummary, LabSummary, MedicationSummary, BoxedWarningFlag,
    AllergyConflict, RecruitingTrialSummary, FreeSlotSummary, VisitPrepSummary,
    BurbankCommunityClinicScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class BurbankCommunityClinicCareCoordinator:
    """Pre-visit care-coordination environment for a Type 2 diabetes follow-up visit."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BurbankCommunityClinicScenario(**config)

    # -- helpers ------------------------------------------------------------
    def _op_outcome(self, code: str, diagnostics: str) -> dict:
        return {
            "resourceType": "OperationOutcome",
            "issue": [{"severity": "error", "code": code, "diagnostics": diagnostics}],
        }

    def _bundle(self, resources) -> dict:
        entries = []
        for r in resources:
            d = r.model_dump()
            entries.append({
                "fullUrl": f"{BASE_URL}/{d.get('resourceType', 'Resource')}/{d.get('id')}",
                "search": {"mode": "match"},
                "resource": d,
            })
        return {"resourceType": "Bundle", "type": "searchset", "total": len(entries), "entry": entries}

    def _patient_display_name(self, patient: Patient) -> str:
        for n in patient.name:
            parts = ([n.given[0]] if n.given else []) + ([n.family] if n.family else [])
            if n.use == "official" and parts:
                return " ".join(parts)
        if patient.name:
            n = patient.name[0]
            parts = ([n.given[0]] if n.given else []) + ([n.family] if n.family else [])
            return " ".join(parts) if parts else patient.id
        return patient.id

    def _practitioner_display_name(self, practitioner: Practitioner) -> str:
        for n in practitioner.name:
            parts = list(n.prefix) + ([n.given[0]] if n.given else []) + ([n.family] if n.family else [])
            if parts:
                return " ".join(parts)
        return practitioner.id

    def _patient_identifier_matches(self, patient: Patient, identifier: str) -> bool:
        for ident in patient.identifier:
            if ident.value == identifier:
                return True
            if ident.system and ident.system + "|" + (ident.value or "") == identifier:
                return True
        return False

    def _drug_properties(self, rxcui: Optional[str]) -> dict:
        if not rxcui:
            return {}
        entry = self.config.rxnorm_properties.get(rxcui)
        if entry is None:
            return {}
        return entry.model_dump()

    def _labels_for_rxcui(self, rxcui: Optional[str]) -> List:
        if not rxcui:
            return []
        matches = []
        for label_id, label in self.config.drug_labels.items():
            for result in label.results:
                if rxcui in result.openfda.rxcui:
                    matches.append((label_id, result))
                    break
        matches.sort(key=lambda item: (item[1].effective_time or "", item[0]), reverse=True)
        return matches

    def _substance_names(self, allergy: AllergyIntolerance) -> List[str]:
        display = ""
        if allergy.code and allergy.code.coding and allergy.code.coding[0].display:
            display = allergy.code.coding[0].display
        lower = display.lower()
        prefix = "allergy to "
        if lower.startswith(prefix):
            return [lower[len(prefix):].strip()]
        return []

    def _latest_observation(self, patient_id: str, loinc: str) -> Optional[Observation]:
        matches = []
        for o in self.config.observations.values():
            if (
                o.subject and o.subject.reference == f"Patient/{patient_id}"
                and o.code and o.code.coding and o.code.coding[0].code == loinc
            ):
                matches.append(o)
        if not matches:
            return None
        return max(matches, key=lambda o: (o.effectiveDateTime or "", o.id))

    def _format_quantity(self, q: Optional[Quantity]) -> str:
        if q is None or q.value is None:
            return "N/A"
        if isinstance(q.value, float) and q.value.is_integer():
            return str(int(q.value))
        return str(q.value)

    def _quantity_str(self, obs: Optional[Observation]) -> str:
        if obs is None or obs.valueQuantity is None:
            return "N/A"
        q = obs.valueQuantity
        unit = q.unit or q.code or ""
        return f"{self._format_quantity(q)} {unit}".strip()

    def _age(self, birth_date: Optional[str], on_date: str) -> int:
        if not birth_date:
            return 0
        try:
            b = date.fromisoformat(birth_date)
            d = date.fromisoformat(on_date)
        except ValueError:
            return 0
        return d.year - b.year - ((d.month, d.day) < (b.month, b.day))

    def _within_next_7_days(self, iso: str) -> bool:
        try:
            dt = datetime.fromisoformat(iso)
            current = datetime.fromisoformat(self.config.current_time)
        except ValueError:
            return False
        return current <= dt <= current + timedelta(days=7)

    def _schedule_practitioner_display(self, schedule_ref: Optional[str]) -> Optional[str]:
        if not schedule_ref:
            return None
        schedule_id = schedule_ref.split("/")[-1]
        schedule = self.config.schedules.get(schedule_id)
        if schedule is None or not schedule.actor:
            return None
        actor = schedule.actor[0]
        if actor.display:
            return actor.display
        prac_id = actor.reference.split("/")[-1] if actor.reference else None
        prac = self.config.practitioners.get(prac_id) if prac_id else None
        return self._practitioner_display_name(prac) if prac else None

    def _appointment_has_practitioner(self, appt: Appointment, practitioner_id: str) -> bool:
        for p in appt.participant:
            if p.actor and p.actor.reference == f"Practitioner/{practitioner_id}":
                return True
        return False

    def _trial_last_update(self, trial: ClinicalTrial) -> str:
        ps = trial.protocolSection
        if ps and ps.statusModule:
            if ps.statusModule.lastUpdatePostDateStruct and ps.statusModule.lastUpdatePostDateStruct.date:
                return ps.statusModule.lastUpdatePostDateStruct.date
            if ps.statusModule.studyFirstPostDateStruct and ps.statusModule.studyFirstPostDateStruct.date:
                return ps.statusModule.studyFirstPostDateStruct.date
        return ""

    def _trial_sort_key(self, trial_id: str, trial: ClinicalTrial, field: str):
        ps = trial.protocolSection
        if field == "NctId":
            return trial_id
        if field == "LastUpdatePostDate":
            return self._trial_last_update(trial)
        if field == "EnrollmentCount":
            if ps and ps.designModule and ps.designModule.enrollmentInfo and ps.designModule.enrollmentInfo.count is not None:
                return ps.designModule.enrollmentInfo.count
            return 0
        if field == "BriefTitle":
            if ps and ps.identificationModule and ps.identificationModule.briefTitle:
                return ps.identificationModule.briefTitle
            return ""
        return ""

    def _parse_sort(self, sort: Optional[str]) -> Optional[List]:
        if not sort:
            return [("LastUpdatePostDate", True)]
        specs = []
        for part in sort.split(","):
            part = part.strip()
            if not part:
                continue
            if ":" in part:
                field, direction = part.split(":", 1)
            else:
                field, direction = part, "asc"
            field = field.strip()
            direction = direction.strip().lower()
            if field not in ("LastUpdatePostDate", "NctId", "EnrollmentCount", "BriefTitle") or direction not in ("asc", "desc"):
                return None
            specs.append((field, direction == "desc"))
        return specs

    # -- FHIR chart tools ---------------------------------------------------
    @tool
    def search_patients(self, family: Optional[str] = None, given: Optional[str] = None, birthdate: Optional[str] = None, gender: Optional[str] = None, identifier: Optional[str] = None, _count: int = 10) -> dict:
        """Search FHIR Patient resources by demographic filters.

        Args:
            family: Family name to match (case-insensitive).
            given: Given name to match (case-insensitive).
            birthdate: Birth date filter in YYYY-MM-DD.
            gender: Gender filter.
            identifier: Identifier value filter.
            _count: Maximum number of results to return.

        Returns:
            A searchset Bundle of matching Patient resources.
        """
        matches = []
        for patient in self.config.patients.values():
            if family and not any((n.family or "").lower() == family.lower() for n in patient.name):
                continue
            if given and not any(g.lower() == given.lower() for n in patient.name for g in n.given):
                continue
            if birthdate and patient.birthDate != birthdate:
                continue
            if gender and patient.gender != gender:
                continue
            if identifier and not self._patient_identifier_matches(patient, identifier):
                continue
            matches.append(patient)
        matches.sort(key=lambda p: p.id)
        return self._bundle(matches[:max(0, _count)])

    @tool
    def get_patient(self, patient_id: str) -> dict:
        """Fetch a single FHIR Patient resource by id.

        Args:
            patient_id: Patient logical id.

        Returns:
            The Patient resource, or a 404 OperationOutcome if unknown.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._op_outcome("not-found", f"Patient/{patient_id} not found")
        return patient.model_dump()

    @tool
    def get_practitioner(self, practitioner_id: str) -> dict:
        """Fetch a single FHIR Practitioner resource by id.

        Args:
            practitioner_id: Practitioner logical id.

        Returns:
            The Practitioner resource, or a 404 OperationOutcome if unknown.
        """
        practitioner = self.config.practitioners.get(practitioner_id)
        if practitioner is None:
            return self._op_outcome("not-found", f"Practitioner/{practitioner_id} not found")
        return practitioner.model_dump()

    @tool
    def get_organization(self, organization_id: str) -> dict:
        """Fetch a single FHIR Organization resource by id.

        Args:
            organization_id: Organization logical id.

        Returns:
            The Organization resource, or a 404 OperationOutcome if unknown.
        """
        organization = self.config.organizations.get(organization_id)
        if organization is None:
            return self._op_outcome("not-found", f"Organization/{organization_id} not found")
        return organization.model_dump()

    @tool
    def list_encounters(self, patient_id: str) -> dict:
        """List FHIR Encounters for a patient, newest first.

        Args:
            patient_id: Patient logical id.

        Returns:
            A searchset Bundle of Encounters, newest by start date first.
        """
        matches = [e for e in self.config.encounters.values() if e.subject and e.subject.reference == f"Patient/{patient_id}"]
        matches.sort(key=lambda e: ((e.period.start if e.period else "") or ""), reverse=True)
        return self._bundle(matches)

    @tool
    def list_conditions(self, patient_id: str, clinical_status: str = "active") -> dict:
        """List FHIR Conditions for a patient filtered by clinical status.

        Args:
            patient_id: Patient logical id.
            clinical_status: Condition clinical status filter (default active).

        Returns:
            A searchset Bundle of Conditions.
        """
        matches = []
        for c in self.config.conditions.values():
            if not (c.subject and c.subject.reference == f"Patient/{patient_id}"):
                continue
            status_code = c.clinicalStatus.coding[0].code if c.clinicalStatus and c.clinicalStatus.coding else None
            if status_code != clinical_status:
                continue
            matches.append(c)
        return self._bundle(matches)

    @tool
    def list_observations(self, patient_id: str, category: str = "vital-signs", code: Optional[str] = None, _count: int = 50) -> dict:
        """List FHIR Observations for a patient by category and optional LOINC code.

        Args:
            patient_id: Patient logical id.
            category: Observation category: vital-signs, laboratory, or social-history.
            code: Comma-separated LOINC codes to filter.
            _count: Maximum number of results.

        Returns:
            A searchset Bundle of Observations, newest first.
        """
        loinc_codes = [c.strip() for c in code.split(",") if c.strip()] if code else None
        matches = []
        for o in self.config.observations.values():
            if not (o.subject and o.subject.reference == f"Patient/{patient_id}"):
                continue
            cats = [cc.coding[0].code for cc in o.category if cc.coding] if o.category else []
            if category and category not in cats:
                continue
            obs_code = o.code.coding[0].code if o.code and o.code.coding else None
            if loinc_codes is not None and obs_code not in loinc_codes:
                continue
            matches.append(o)
        matches.sort(key=lambda o: o.effectiveDateTime or "", reverse=True)
        return self._bundle(matches[:max(0, _count)])

    @tool
    def get_observation(self, observation_id: str) -> dict:
        """Fetch a single FHIR Observation resource by id.

        Args:
            observation_id: Observation logical id.

        Returns:
            The Observation resource, or a 404 OperationOutcome if unknown.
        """
        observation = self.config.observations.get(observation_id)
        if observation is None:
            return self._op_outcome("not-found", f"Observation/{observation_id} not found")
        return observation.model_dump()

    @tool
    def get_diagnostic_report(self, report_id: str) -> dict:
        """Fetch a single FHIR DiagnosticReport resource by id.

        Args:
            report_id: DiagnosticReport logical id.

        Returns:
            The DiagnosticReport resource, or a 404 OperationOutcome if unknown.
        """
        report = self.config.diagnostic_reports.get(report_id)
        if report is None:
            return self._op_outcome("not-found", f"DiagnosticReport/{report_id} not found")
        return report.model_dump()

    @tool
    def list_medication_requests(self, patient_id: str, status: str = "active") -> dict:
        """List FHIR MedicationRequests for a patient filtered by status.

        Args:
            patient_id: Patient logical id.
            status: MedicationRequest status filter (default active).

        Returns:
            A searchset Bundle of MedicationRequests.
        """
        matches = [
            m for m in self.config.medication_requests.values()
            if m.subject and m.subject.reference == f"Patient/{patient_id}" and m.status == status
        ]
        return self._bundle(matches)

    @tool
    def list_allergies(self, patient_id: str) -> dict:
        """List FHIR AllergyIntolerance resources for a patient.

        Args:
            patient_id: Patient logical id.

        Returns:
            A searchset Bundle of AllergyIntolerance resources.
        """
        matches = [a for a in self.config.allergies.values() if a.patient and a.patient.reference == f"Patient/{patient_id}"]
        return self._bundle(matches)

    # -- FHIR scheduling tools ----------------------------------------------
    @tool
    def search_slots(self, schedule_id: Optional[str] = None, status: str = "free", start_ge: Optional[str] = None, start_le: Optional[str] = None, _count: int = 20) -> dict:
        """Search FHIR Slots by schedule, status, and start window.

        Args:
            schedule_id: Schedule logical id filter.
            status: Slot status filter (default free).
            start_ge: Include slots whose start is >= this ISO datetime.
            start_le: Include slots whose start is <= this ISO datetime.
            _count: Maximum number of results.

        Returns:
            A searchset Bundle of Slots sorted by start ascending.
        """
        matches = []
        for s in self.config.slots.values():
            if status and s.status != status:
                continue
            if schedule_id and s.schedule and s.schedule.reference != f"Schedule/{schedule_id}":
                continue
            if start_ge and s.start < start_ge:
                continue
            if start_le and s.start > start_le:
                continue
            matches.append(s)
        matches.sort(key=lambda s: (s.start, s.id))
        return self._bundle(matches[:max(0, _count)])

    @tool
    def book_appointment(self, slot_id: str, patient_id: str, practitioner_id: str, reason_condition_id: Optional[str] = None, description: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None) -> dict:
        """Book a FOLLOWUP Appointment on a free Slot.

        Args:
            slot_id: Slot logical id to book.
            patient_id: Patient logical id for the Patient participant.
            practitioner_id: Practitioner logical id for the ATND participant.
            reason_condition_id: Optional Condition logical id for reasonReference.
            description: Optional appointment description.
            start: Optional ISO 8601 start; defaults to the Slot start.
            end: Optional ISO 8601 end; defaults to the Slot end.

        Returns:
            The created Appointment and marks the Slot busy, or an OperationOutcome on refusal.
        """
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return self._op_outcome("not-found", f"Slot/{slot_id} not found")
        if slot.status != "free":
            return self._op_outcome("conflict", "slot_conflict")
        if patient_id not in self.config.patients:
            return self._op_outcome("invalid", f"Required participant Patient/{patient_id} not found")
        if practitioner_id not in self.config.practitioners:
            return self._op_outcome("invalid", f"Required participant Practitioner/{practitioner_id} not found")
        if reason_condition_id is not None and reason_condition_id not in self.config.conditions:
            return self._op_outcome("invalid", f"Reason Condition/{reason_condition_id} not found")

        appt_start = start if start is not None else slot.start
        appt_end = end if end is not None else slot.end
        try:
            slot_start = datetime.fromisoformat(slot.start)
            slot_end = datetime.fromisoformat(slot.end)
            a_start = datetime.fromisoformat(appt_start)
            a_end = datetime.fromisoformat(appt_end)
        except ValueError:
            return self._op_outcome("invalid", "Invalid start or end datetime")
        if a_start < slot_start or a_end > slot_end or a_start >= a_end:
            return self._op_outcome("invalid", "Appointment start/end must fall within the Slot")

        for appt in self.config.appointments.values():
            if appt.status not in ("booked", "arrived"):
                continue
            if not self._appointment_has_practitioner(appt, practitioner_id):
                continue
            if appt.start and appt.end:
                try:
                    other_start = datetime.fromisoformat(appt.start)
                    other_end = datetime.fromisoformat(appt.end)
                except ValueError:
                    continue
                if a_start < other_end and other_start < a_end:
                    return self._op_outcome("conflict", "slot_conflict")

        patient = self.config.patients[patient_id]
        practitioner = self.config.practitioners[practitioner_id]
        appointment_id = "appt-" + slot_id[len("slot-"):] if slot_id.startswith("slot-") else "appt-" + slot_id
        if appointment_id in self.config.appointments:
            appointment_id = f"{appointment_id}-{self.config.appointment_counter}"

        reason_reference = []
        if reason_condition_id is not None:
            cond = self.config.conditions[reason_condition_id]
            condition_display = cond.code.coding[0].display if cond.code and cond.code.coding else None
            reason_reference = [{"reference": f"Condition/{reason_condition_id}", "display": condition_display}]

        appt = Appointment(
            id=appointment_id,
            status="booked",
            appointmentType={"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v2-0276", "code": "FOLLOWUP", "display": "A follow up visit from a previous appointment"}]},
            reasonReference=reason_reference,
            description=description if description is not None else "Diabetes follow-up: review A1c, medications, trial discussion",
            start=appt_start,
            end=appt_end,
            created=self.config.current_time,
            slot=[{"reference": f"Slot/{slot_id}"}],
            participant=[
                {"actor": {"reference": f"Patient/{patient_id}", "display": self._patient_display_name(patient)}, "required": "required", "status": "accepted"},
                {"type": [{"coding": [{"system": "http://terminology.hl7.org/CodeSystem/v3-ParticipationType", "code": "ATND"}]}], "actor": {"reference": f"Practitioner/{practitioner_id}", "display": self._practitioner_display_name(practitioner)}, "required": "required", "status": "accepted"},
                {"actor": {"reference": self.config.default_location["reference"], "display": self.config.default_location["display"]}, "required": "required", "status": "accepted"},
            ],
        )
        self.config.appointments[appointment_id] = appt
        slot.status = "busy"
        self.config.appointment_counter += 1
        return appt.model_dump()

    @tool
    def cancel_appointment(self, appointment_id: str) -> dict:
        """Cancel a booked Appointment and restore its Slot to free.

        Args:
            appointment_id: Appointment logical id to cancel.

        Returns:
            The updated Appointment with status cancelled, or an OperationOutcome.
        """
        appt = self.config.appointments.get(appointment_id)
        if appt is None:
            return self._op_outcome("not-found", f"Appointment/{appointment_id} not found")
        if appt.status != "booked":
            return self._op_outcome("invalid", "Appointment is not bookable")
        appt.status = "cancelled"
        for slot_ref in appt.slot:
            slot_id = slot_ref.reference.split("/")[-1] if slot_ref.reference else None
            if slot_id in self.config.slots:
                self.config.slots[slot_id].status = "free"
        return appt.model_dump()

    @tool
    def update_appointment_status(self, appointment_id: str, status: str) -> dict:
        """Transition a booked or arrived Appointment to arrived, fulfilled, or noshow.

        Args:
            appointment_id: Appointment logical id.
            status: Target status: arrived, fulfilled, or noshow.

        Returns:
            The updated Appointment, or an OperationOutcome on invalid transition.
        """
        appt = self.config.appointments.get(appointment_id)
        if appt is None:
            return self._op_outcome("not-found", f"Appointment/{appointment_id} not found")
        valid_targets = ("arrived", "fulfilled", "noshow")
        if status not in valid_targets:
            return self._op_outcome("invalid", "Invalid appointment status transition")
        if appt.status == "booked":
            pass
        elif appt.status == "arrived":
            if status not in ("fulfilled", "noshow"):
                return self._op_outcome("invalid", "Invalid appointment status transition")
        else:
            return self._op_outcome("invalid", "Invalid appointment status transition")
        appt.status = status
        return appt.model_dump()

    # -- RxNorm tools -------------------------------------------------------
    @tool
    def search_drug(self, name: str, search_type: Optional[str] = None) -> dict:
        """Search RxNorm drug terminology by name.

        Args:
            name: Drug name to search, e.g. metformin.
            search_type: Optional RxNorm term type (tty) filter, e.g. IN, SCD, SBD.

        Returns:
            The verbatim drugGroup envelope, or an empty drugGroup when unmatched.
        """
        key = (name or "").strip().lower()
        if not key:
            return {"drugGroup": {"name": None, "conceptGroup": []}}
        group = self.config.rxnorm_drugs.get(key)
        if group is None:
            for dict_key in sorted(self.config.rxnorm_drugs.keys()):
                candidate = self.config.rxnorm_drugs[dict_key]
                for cg in candidate.conceptGroup:
                    for prop in cg.conceptProperties:
                        if (prop.name or "").lower() == key or (prop.synonym or "").lower() == key:
                            group = candidate
                            break
                    if group is not None:
                        break
                if group is not None:
                    break
        if group is None:
            return {"drugGroup": {"name": None, "conceptGroup": []}}
        if search_type is not None and search_type.strip():
            tty_filter = search_type.strip().upper()
            filtered_groups = []
            for cg in group.conceptGroup:
                filtered_props = [p for p in cg.conceptProperties if (p.tty or "").upper() == tty_filter]
                if filtered_props:
                    filtered_groups.append({
                        "tty": cg.tty,
                        "conceptProperties": [p.model_dump() for p in filtered_props],
                    })
            return {"drugGroup": {"name": None, "conceptGroup": filtered_groups}}
        return group.model_dump()

    @tool
    def get_drug_properties(self, rxcui: str) -> dict:
        """Fetch RxNorm concept properties for an RXCUI.

        Args:
            rxcui: RxNorm concept identifier.

        Returns:
            The verbatim properties object, or an empty response when unmatched.
        """
        entry = self.config.rxnorm_properties.get(rxcui)
        if entry is None:
            return {}
        return entry.model_dump()

    # -- openFDA tools ------------------------------------------------------
    @tool
    def get_drug_label(self, rxcui: str, limit: int = 1) -> dict:
        """Fetch the most recent openFDA drug label for an RXCUI.

        Args:
            rxcui: RxNorm identifier in the openfda cross-reference.
            limit: Maximum number of label results.

        Returns:
            The openFDA envelope with meta and results, or a NOT_FOUND error.
        """
        labels = self._labels_for_rxcui(rxcui)
        if not labels:
            return {"error": {"code": "NOT_FOUND", "message": "No matching record found"}}
        results = [result.model_dump() for _, result in labels[:max(0, limit)]]
        return {"meta": dict(OPENFDA_META), "results": results}

    @tool
    def search_drug_labels(self, generic_name: Optional[str] = None, brand_name: Optional[str] = None, limit: int = 5) -> dict:
        """Search openFDA drug labels by generic or brand name.

        Args:
            generic_name: Generic name filter (case-insensitive substring).
            brand_name: Brand name filter (case-insensitive substring).
            limit: Maximum number of label results.

        Returns:
            The openFDA envelope with meta and results, or a NOT_FOUND error.
        """
        matches = []
        for label_id, label in self.config.drug_labels.items():
            for result in label.results:
                gens = " ".join(result.openfda.generic_name).lower()
                brands = " ".join(result.openfda.brand_name).lower()
                if generic_name and generic_name.lower() in gens:
                    matches.append((label_id, result))
                elif brand_name and brand_name.lower() in brands:
                    matches.append((label_id, result))
        matches.sort(key=lambda item: (item[1].effective_time or "", item[0]), reverse=True)
        if not matches:
            return {"error": {"code": "NOT_FOUND", "message": "No matching record found"}}
        results = [result.model_dump() for _, result in matches[:max(0, limit)]]
        return {"meta": dict(OPENFDA_META), "results": results}

    # -- ClinicalTrials.gov tools -------------------------------------------
    @tool
    def search_clinical_trials(self, condition: Optional[str] = None, intervention: Optional[str] = None, status: str = "RECRUITING", phase: Optional[str] = None, location: Optional[str] = None, page_size: int = 10, sort: str = "LastUpdatePostDate:desc") -> dict:
        """Search ClinicalTrials.gov v2 studies.

        Args:
            condition: Condition query, e.g. type 2 diabetes.
            intervention: Intervention query.
            status: Overall status filter.
            phase: Phase filter, e.g. PHASE3.
            location: Location query.
            page_size: Page size; max 1000.
            sort: Sort expression, e.g. "LastUpdatePostDate:desc". Supported fields:
                LastUpdatePostDate, NctId, EnrollmentCount, BriefTitle with asc or desc.

        Returns:
            A dict with studies, totalCount, and pageToken, or a 400 error body.
        """
        valid_statuses = {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION", "ACTIVE_NOT_RECRUITING", "SUSPENDED", "TERMINATED", "COMPLETED", "WITHDRAWN"}
        valid_phases = {"EARLY_PHASE1", "PHASE1", "PHASE2", "PHASE3", "PHASE4", "NA"}
        if status not in valid_statuses:
            return {"error": {"code": 400, "message": f"Invalid parameter: {status}"}}
        if phase is not None and phase not in valid_phases:
            return {"error": {"code": 400, "message": f"Invalid parameter: {phase}"}}
        if page_size <= 0 or page_size > 1000:
            return {"error": {"code": 400, "message": "Invalid parameter: pageSize"}}

        matches = []
        for trial_id, trial in self.config.clinical_trials.items():
            ps = trial.protocolSection
            if ps is None:
                continue
            if ps.statusModule is None or ps.statusModule.overallStatus != status:
                continue
            if condition:
                conds = ps.conditionsModule.conditions if ps.conditionsModule else []
                if not any(condition.lower() in c.lower() for c in conds):
                    continue
            if intervention:
                ints = ps.armsInterventionsModule.interventions if ps.armsInterventionsModule else []
                if not any(intervention.lower() in (i.interventionName or "").lower() for i in ints):
                    continue
            if location:
                locs = ps.contactsLocationsModule.locations if ps.contactsLocationsModule else []
                if not any(location.lower() in " ".join([l.facility or "", l.city or "", l.state or ""]).lower() for l in locs):
                    continue
            if phase:
                phases = ps.designModule.phases if ps.designModule else []
                if phase not in phases:
                    continue
            matches.append((trial_id, trial))

        sort_specs = self._parse_sort(sort)
        if sort_specs is None:
            return {"error": {"code": 400, "message": f"Invalid parameter: {sort}"}}
        if not any(field == "NctId" for field, _ in sort_specs):
            sort_specs.append(("NctId", True))
        for field, desc in reversed(sort_specs):
            matches.sort(key=lambda item, f=field: self._trial_sort_key(item[0], item[1], f), reverse=desc)
        studies = [trial.model_dump() for _, trial in matches[:max(0, page_size)]]
        return {"studies": studies, "totalCount": len(matches), "pageToken": None}

    @tool
    def get_clinical_trial(self, nct_id: str) -> dict:
        """Fetch a single ClinicalTrials.gov v2 study by NCT id.

        Args:
            nct_id: NCT identifier, e.g. NCT04550104.

        Returns:
            The study dict, or a 404 error body.
        """
        trial = self.config.clinical_trials.get(nct_id)
        if trial is None:
            return {"error": {"code": "NOT_FOUND", "message": "Study not found"}}
        return trial.model_dump()

    # -- Deterministic advisories -------------------------------------------
    @tool
    def reconcile_medication(self, medication_request_id: str) -> dict:
        """Resolve a MedicationRequest against RxNorm and its FDA label.

        Args:
            medication_request_id: MedicationRequest logical id to reconcile.

        Returns:
            A dict with medication, rxcui, resolved, boxed_warning, boxed_warning_text,
            allergy_conflict, conflict_detail, and label_effective_time.
        """
        med = self.config.medication_requests.get(medication_request_id)
        if med is None:
            return self._op_outcome("not-found", f"MedicationRequest/{medication_request_id} not found")
        coding = med.medicationCodeableConcept.coding[0] if med.medicationCodeableConcept and med.medicationCodeableConcept.coding else None
        rxcui = coding.code if coding else ""
        display = coding.display if coding else med.id
        props = self._drug_properties(rxcui)
        resolved = bool(props)
        result = {
            "medication": display,
            "rxcui": rxcui,
            "resolved": resolved,
            "boxed_warning": False,
            "boxed_warning_text": None,
            "allergy_conflict": False,
            "conflict_detail": None,
            "label_effective_time": None,
        }
        labels = self._labels_for_rxcui(rxcui)
        if labels:
            lbl = labels[0][1]
            result["label_effective_time"] = lbl.effective_time
            if lbl.boxed_warning:
                result["boxed_warning"] = True
                result["boxed_warning_text"] = lbl.boxed_warning[0]
            patient_id = med.subject.reference.split("/")[-1] if med.subject and med.subject.reference else None
            text = " ".join(lbl.contraindications + lbl.warnings).lower()
            for a in self.config.allergies.values():
                if not (a.patient and a.patient.reference == f"Patient/{patient_id}"):
                    continue
                allergy_display = a.code.coding[0].display if a.code and a.code.coding else a.id
                for substance in self._substance_names(a):
                    if substance and substance in text:
                        result["allergy_conflict"] = True
                        result["conflict_detail"] = f"{allergy_display}: label mentions '{substance}'"
                        break
                if result["allergy_conflict"]:
                    break
        return result

    def _latest_vitals(self, patient_id: str) -> Dict[str, str]:
        blood_pressure = "N/A"
        bp_obs = self._latest_observation(patient_id, "85354-9")
        if bp_obs:
            sys = next((c for c in (bp_obs.component or []) if c.code and c.code.coding and c.code.coding[0].code == "8480-6"), None)
            dia = next((c for c in (bp_obs.component or []) if c.code and c.code.coding and c.code.coding[0].code == "8462-4"), None)
            if sys and dia and sys.valueQuantity and dia.valueQuantity:
                blood_pressure = f"{self._format_quantity(sys.valueQuantity)}/{self._format_quantity(dia.valueQuantity)} mmHg ({bp_obs.effectiveDateTime})"
        heart_rate = self._quantity_str(self._latest_observation(patient_id, "8867-4"))
        bmi = self._quantity_str(self._latest_observation(patient_id, "39156-5"))
        weight = self._quantity_str(self._latest_observation(patient_id, "29463-7"))
        return {"blood_pressure": blood_pressure, "heart_rate": heart_rate, "bmi": bmi, "weight": weight}

    def _latest_labs(self, patient_id: str) -> List[dict]:
        labs = []
        a1c_obs = self._latest_observation(patient_id, "4548-4")
        if a1c_obs and a1c_obs.valueQuantity:
            value = a1c_obs.valueQuantity.value
            labs.append({
                "loinc": "4548-4",
                "display": "Hemoglobin A1c",
                "value": f"{self._format_quantity(a1c_obs.valueQuantity)} %",
                "target": "< 7.0 %",
                "at_target": bool(value is not None and value < 7.0),
            })
        glucose_obs = self._latest_observation(patient_id, "2345-7")
        if glucose_obs and glucose_obs.valueQuantity:
            value = glucose_obs.valueQuantity.value
            labs.append({
                "loinc": "2345-7",
                "display": "Glucose [Mass/volume] in Serum or Plasma",
                "value": f"{self._format_quantity(glucose_obs.valueQuantity)} mg/dL",
                "reference_range": "70-130",
                "at_target": bool(value is not None and 70 <= value <= 130),
            })
        return labs

    @tool
    def get_visit_prep_summary(self, patient_id: str) -> dict:
        """Build a deterministic pre-visit preparation summary for a patient.

        Args:
            patient_id: Patient logical id.

        Returns:
            A VisitPrepSummary dict with a verdict (green/yellow/red) and note suggestion.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._op_outcome("not-found", f"Patient/{patient_id} not found")

        name = self._patient_display_name(patient)
        age = self._age(patient.birthDate, self.config.demo_date)

        active_conditions = []
        for c in self.config.conditions.values():
            if not (c.subject and c.subject.reference == f"Patient/{patient_id}"):
                continue
            status_code = c.clinicalStatus.coding[0].code if c.clinicalStatus and c.clinicalStatus.coding else None
            if status_code != "active":
                continue
            code = c.code.coding[0].code if c.code and c.code.coding else None
            display = c.code.coding[0].display if c.code and c.code.coding else None
            if code:
                active_conditions.append({"code": code, "display": display or code})

        latest_vitals = self._latest_vitals(patient_id)
        labs = self._latest_labs(patient_id)

        meds = [
            m for m in self.config.medication_requests.values()
            if m.subject and m.subject.reference == f"Patient/{patient_id}" and m.status == "active"
        ]
        allergies = [a for a in self.config.allergies.values() if a.patient and a.patient.reference == f"Patient/{patient_id}"]

        active_medications = []
        boxed_warning_flags = []
        allergy_conflicts = []
        for m in meds:
            coding = m.medicationCodeableConcept.coding[0] if m.medicationCodeableConcept and m.medicationCodeableConcept.coding else None
            rxcui = coding.code if coding else ""
            display = coding.display if coding else m.id
            props = self._drug_properties(rxcui)
            active_medications.append({"id": m.id, "display": display, "rxcui": rxcui, "resolved": bool(props)})
            labels = self._labels_for_rxcui(rxcui)
            if not labels:
                continue
            lbl = labels[0][1]
            if lbl.boxed_warning:
                label_rxcui = lbl.openfda.rxcui[0] if lbl.openfda.rxcui else rxcui
                p2 = self._drug_properties(label_rxcui)
                flag_display = p2["properties"]["name"] if p2 and "properties" in p2 else display
                boxed_warning_flags.append({"rxcui": label_rxcui, "display": flag_display, "label": lbl.boxed_warning[0]})
            text = " ".join(lbl.contraindications + lbl.warnings).lower()
            for a in allergies:
                allergy_display = a.code.coding[0].display if a.code and a.code.coding else a.id
                for substance in self._substance_names(a):
                    if substance and substance in text:
                        allergy_conflicts.append({"medication": display, "allergy": allergy_display, "detail": f"Label mentions '{substance}'"})
                        break

        recruiting_trials = []
        if active_conditions:
            primary_display = active_conditions[0]["display"]
            trial_result = self.search_clinical_trials(condition=primary_display, status="RECRUITING", page_size=10)
            for s in trial_result.get("studies", []):
                ps = s.get("protocolSection") or {}
                idm = ps.get("identificationModule") or {}
                sm = ps.get("statusModule") or {}
                dm = ps.get("designModule") or {}
                phases = dm.get("phases") or []
                recruiting_trials.append({
                    "nct_id": idm.get("nctId"),
                    "brief_title": idm.get("briefTitle"),
                    "status": sm.get("overallStatus"),
                    "phase": phases[0] if phases else None,
                })

        free_slots = []
        for s in self.config.slots.values():
            if s.status != "free":
                continue
            if not self._within_next_7_days(s.start):
                continue
            free_slots.append(s)
        free_slots.sort(key=lambda s: (s.start, s.id))
        free_slots = free_slots[:5]
        next_free_slots = []
        for s in free_slots:
            practitioner = self._schedule_practitioner_display(s.schedule.reference) if s.schedule else None
            next_free_slots.append({"slot_id": s.id, "start": s.start, "practitioner": practitioner})

        if allergy_conflicts or not free_slots:
            verdict = "red"
        elif any(lab.get("loinc") == "4548-4" and not lab.get("at_target") for lab in labs) or boxed_warning_flags:
            verdict = "yellow"
        else:
            verdict = "green"

        summary = VisitPrepSummary(
            patient=PatientSummary(id=patient.id, name=name, age=age, gender=patient.gender or "unknown"),
            active_conditions=[ConditionSummary(**c) for c in active_conditions],
            latest_vitals=latest_vitals,
            latest_labs=[LabSummary(**lab) for lab in labs],
            active_medications=[MedicationSummary(**m) for m in active_medications],
            boxed_warning_flags=[BoxedWarningFlag(**f) for f in boxed_warning_flags],
            allergy_conflicts=[AllergyConflict(**c) for c in allergy_conflicts],
            recruiting_trials=[RecruitingTrialSummary(**t) for t in recruiting_trials],
            next_free_slots=[FreeSlotSummary(**s) for s in next_free_slots],
            verdict=verdict,
        )
        return summary.model_dump()


TOOL_CLASS = BurbankCommunityClinicCareCoordinator
