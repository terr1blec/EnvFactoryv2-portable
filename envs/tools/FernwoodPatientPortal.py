"""FHIR R4 patient-portal environment for Fernwood Clinic.

The environment models one community clinic exposing the FHIR R4 REST API at
``https://fhir.fernwoodclinic.org/R4``.  The seeded portal user is Amy Shaw
(``Patient/pat-amy-shaw``).  All resources follow the FHIR R4 canonical shapes
and status machines; every refusal returns an ``OperationOutcome`` envelope.
The simulated clock lives in ``current_time`` and only changes when a tool
advances it, keeping every transition deterministic.
"""

import base64
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data (read-only lookup tables, deterministic)
# ---------------------------------------------------------------------------

LOINC_CATALOG: Dict[str, Dict[str, Union[str, float, int, None]]] = {
    "2339-0": {"display": "Glucose Bld-mCnc", "unit": "mg/dL", "low": 40.0, "high": 109.0, "plausible_low": 10.0, "plausible_high": 600.0, "turnaround_days": 1},
    "4548-4": {"display": "Hemoglobin A1c/Hemoglobin.total in Blood", "unit": "%", "low": 4.0, "high": 5.6, "plausible_low": 3.0, "plausible_high": 20.0, "turnaround_days": 1},
    "59261-8": {"display": "Hemoglobin A1c/Hemoglobin.total standardized (IFCC)", "unit": "mmol/mol", "low": 20, "high": 42, "plausible_low": 10, "plausible_high": 150, "turnaround_days": 1},
    "2093-3": {"display": "Cholesterol [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "low": None, "high": 200, "plausible_low": 50, "plausible_high": 500, "turnaround_days": 2},
    "2951-2": {"display": "Sodium [Moles/volume] in Serum or Plasma", "unit": "mmol/L", "low": 135, "high": 145, "plausible_low": 100, "plausible_high": 180, "turnaround_days": 1},
    "2823-3": {"display": "Potassium [Moles/volume] in Serum or Plasma", "unit": "mmol/L", "low": 3.5, "high": 5.0, "plausible_low": 1.5, "plausible_high": 8.0, "turnaround_days": 1},
    "2160-0": {"display": "Creatinine [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "low": 0.6, "high": 1.2, "plausible_low": 0.1, "plausible_high": 15.0, "turnaround_days": 2},
    "3094-0": {"display": "Urea nitrogen [Mass/volume] in Serum or Plasma", "unit": "mg/dL", "low": 7, "high": 20, "plausible_low": 1, "plausible_high": 200, "turnaround_days": 2},
    "1742-6": {"display": "Alanine aminotransferase [Enzymatic activity/volume] in Serum or Plasma", "unit": "U/L", "low": 7, "high": 56, "plausible_low": 1, "plausible_high": 1000, "turnaround_days": 1},
    "1920-8": {"display": "Aspartate aminotransferase [Enzymatic activity/volume] in Serum or Plasma", "unit": "U/L", "low": 10, "high": 40, "plausible_low": 1, "plausible_high": 1000, "turnaround_days": 1},
    "718-7": {"display": "Hemoglobin [Mass/volume] in Blood", "unit": "g/L", "low": 135, "high": 180, "plausible_low": 30, "plausible_high": 250, "turnaround_days": 1},
    "4544-3": {"display": "Hematocrit [Volume fraction] of Blood", "unit": "%", "low": 38, "high": 52, "plausible_low": 10, "plausible_high": 70, "turnaround_days": 1},
    "6690-2": {"display": "Leukocytes [#/volume] in Blood", "unit": "10*9/L", "low": 4.0, "high": 11.0, "plausible_low": 0.1, "plausible_high": 100.0, "turnaround_days": 1},
    "777-3": {"display": "Platelets [#/volume] in Blood", "unit": "10*9/L", "low": 150, "high": 450, "plausible_low": 5, "plausible_high": 1000, "turnaround_days": 1},
    "58410-2": {"display": "Complete blood count (hemogram) panel - Blood by Automated count", "unit": None, "low": None, "high": None, "plausible_low": None, "plausible_high": None, "turnaround_days": 1},
    "29463-7": {"display": "Body Weight", "unit": "lb_av", "low": None, "high": None, "plausible_low": 1, "plausible_high": 500, "turnaround_days": 1},
    "8867-4": {"display": "Heart rate", "unit": "/min", "low": 60, "high": 100, "plausible_low": 10, "plausible_high": 300, "turnaround_days": 1},
    "8480-6": {"display": "Systolic blood pressure", "unit": "mm[Hg]", "low": 90, "high": 120, "plausible_low": 30, "plausible_high": 300, "turnaround_days": 1},
}

RXNORM_CATALOG: Dict[str, str] = {
    "6809": "metformin",
    "29046": "lisinopril",
    "83367": "atorvastatin",
    "7646": "omeprazole",
    "966221": "levothyroxine sodium 0.05 MG Oral Tablet",
    "197361": "amlodipine 5 MG Oral Tablet",
    "582620": "Nizatidine 15 MG/ML Oral Solution [Axid]",
    "860977": "24 HR metformin hydrochloride 500 MG Extended Release Oral Tablet",
    "161": "acetaminophen",
    "1191": "aspirin",
    "5640": "ibuprofen",
    "723": "amoxicillin",
    "8640": "prednisone",
}

ICD10_CATALOG: Dict[str, str] = {
    "E11.9": "Type 2 diabetes mellitus without complications",
    "I10": "Essential (primary) hypertension",
    "E78.5": "Hyperlipidemia, unspecified",
    "E66.9": "Obesity, unspecified",
    "I25.10": "Atherosclerotic heart disease of native coronary artery without angina pectoris",
    "J06.9": "Acute upper respiratory infection, unspecified",
    "M54.5": "Low back pain",
    "F41.9": "Anxiety disorder, unspecified",
    "F32.9": "Major depressive disorder, single episode, unspecified",
    "K21.9": "Gastro-esophageal reflux disease without esophagitis",
    "J45.909": "Unspecified asthma, uncomplicated",
    "E03.9": "Hypothyroidism, unspecified",
    "N39.0": "Urinary tract infection, site not specified",
    "D64.9": "Anemia, unspecified",
}

SNOMED_ALLERGY_CATALOG: Dict[str, str] = {
    "91936005": "Allergy to penicillin (finding)",
    "91935009": "Allergy to peanut (finding)",
    "419199007": "Allergy to latex (finding)",
    "416098002": "Allergy to drug (finding)",
}

SEVERITY_CODES: Dict[str, str] = {"24484000": "Severe"}
BODY_SITE_CODES: Dict[str, str] = {"49521004": "Left external ear structure"}

APPOINTMENT_TYPE_DISPLAYS: Dict[str, str] = {
    "WALKIN": "A previously unscheduled walk-in visit",
    "ROUTINE": "Routine visit - return to the clinician",
    "FOLLOWUP": "A follow up visit from a previous appointment",
    "EMERGENCY": "Emergency appointment",
}

CONDITION_CATEGORY_DISPLAYS: Dict[str, str] = {
    "encounter-diagnosis": "Encounter Diagnosis",
    "problem-list-item": "Problem List Item",
}

CBC_CODES: tuple = ("58410-2", "718-7", "4544-3", "6690-2", "777-3")

FHIR_BASE = "https://fhir.fernwoodclinic.org/R4"


# ---------------------------------------------------------------------------
# Database schema -- FHIR R4 resource models
# ---------------------------------------------------------------------------

class Coding(BaseModel):
    """FHIR Coding: a reference to a code defined by a terminology system."""
    system: Optional[str] = Field(default=None, description="Identity of the terminology system.")
    code: Optional[str] = Field(default=None, description="Symbol in syntax defined by the system.")
    display: Optional[str] = Field(default=None, description="Representation defined by the system.")


class CodeableConcept(BaseModel):
    """FHIR CodeableConcept: a concept that may be defined by a formal reference to a terminology."""
    coding: List[Coding] = Field(default_factory=list, description="Code defined by a terminology system.")
    text: Optional[str] = Field(default=None, description="Plain text representation of the concept.")


class Quantity(BaseModel):
    """FHIR Quantity: a measured amount (or the amount of an ingredient)."""
    value: Optional[float] = Field(default=None, description="Numerical value (with implicit precision).")
    unit: Optional[str] = Field(default=None, description="Unit representation.")
    system: Optional[str] = Field(default=None, description="System that defines coded unit form.")
    code: Optional[str] = Field(default=None, description="Coded form of the unit.")


class Reference(BaseModel):
    """FHIR Reference: a reference from one resource to another."""
    reference: Optional[str] = Field(default=None, description="Literal reference, Relative or absolute URL.")
    type: Optional[str] = Field(default=None, description="Type the reference aims to point to.")
    display: Optional[str] = Field(default=None, description="Text alternative for the resource.")


class Period(BaseModel):
    """FHIR Period: a time range defined by a start and end."""
    start: Optional[str] = Field(default=None, description="Starting time with inclusive boundary.")
    end: Optional[str] = Field(default=None, description="End time with inclusive boundary, if not ongoing.")


class Identifier(BaseModel):
    """FHIR Identifier: an identifier intended for computation."""
    use: Optional[str] = Field(default=None, description="usual | official | temp | secondary | old.")
    type: Optional[CodeableConcept] = Field(default=None, description="Description of identifier.")
    system: Optional[str] = Field(default=None, description="The namespace for the identifier value.")
    value: Optional[str] = Field(default=None, description="The value that is unique.")
    period: Optional[Period] = Field(default=None, description="Time period when id is/was valid for use.")
    assigner: Optional[Reference] = Field(default=None, description="Organization that issued id.")


class HumanName(BaseModel):
    """FHIR HumanName: a human's name with the ability to identify parts and usage."""
    use: Optional[str] = Field(default=None, description="usual | official | temp | nickname | anonymous | old | maiden.")
    text: Optional[str] = Field(default=None, description="Text representation of the full name.")
    family: Optional[str] = Field(default=None, description="Family name (often called 'Surname').")
    given: List[str] = Field(default_factory=list, description="Given names (not always 'first'). Includes middle names.")
    prefix: List[str] = Field(default_factory=list, description="Parts that come before the name.")
    suffix: List[str] = Field(default_factory=list, description="Parts that come after the name.")


class ContactPoint(BaseModel):
    """FHIR ContactPoint: details for all kinds of technology-mediated contact points."""
    system: Optional[str] = Field(default=None, description="phone | fax | email | pager | url | sms | other.")
    value: Optional[str] = Field(default=None, description="The actual contact point details.")
    use: Optional[str] = Field(default=None, description="home | work | temp | old | mobile.")
    rank: Optional[int] = Field(default=None, ge=0, description="Specify preferred order of use (1 = highest).")


class Address(BaseModel):
    """FHIR Address: an address expressed using postal conventions."""
    use: Optional[str] = Field(default=None, description="home | work | temp | old | billing.")
    type: Optional[str] = Field(default=None, description="postal | physical | both.")
    text: Optional[str] = Field(default=None, description="Text representation of the address.")
    line: List[str] = Field(default_factory=list, description="Street name, number, direction & P.O. Box etc.")
    city: Optional[str] = Field(default=None, description="Name of city, town etc.")
    district: Optional[str] = Field(default=None, description="District name (aka county).")
    state: Optional[str] = Field(default=None, description="Sub-unit of country (abbreviations ok).")
    postalCode: Optional[str] = Field(default=None, description="Postal code for area.")
    country: Optional[str] = Field(default=None, description="Country (e.g. can be ISO 3166 2 or 3 letter code).")
    period: Optional[Period] = Field(default=None, description="Time period when address was/is in use.")


class Annotation(BaseModel):
    """FHIR Annotation: text note with optional author and time."""
    text: Optional[str] = Field(default=None, description="The annotation - text content.")
    authorReference: Optional[Reference] = Field(default=None, description="Individual responsible for the annotation.")
    time: Optional[str] = Field(default=None, description="When the annotation was made.")


class PractitionerQualification(BaseModel):
    """FHIR Practitioner.qualification BackboneElement."""
    identifier: List[Identifier] = Field(default_factory=list, description="An identifier for this qualification.")
    code: Optional[CodeableConcept] = Field(default=None, description="Coded representation of the qualification.")
    period: Optional[Period] = Field(default=None, description="Period during which the qualification is valid.")
    issuer: Optional[Reference] = Field(default=None, description="Organization that regulates and issues the qualification.")


class AvailableTime(BaseModel):
    """FHIR HealthcareService.availableTime BackboneElement."""
    daysOfWeek: List[str] = Field(default_factory=list, description="mon | tue | wed | thu | fri | sat | sun.")
    availableStartTime: Optional[str] = Field(default=None, description="Always available in this time range.")
    availableEndTime: Optional[str] = Field(default=None, description="Not available in this time range.")


class Patient(BaseModel):
    """FHIR Patient -- information about an individual receiving health care services."""
    resourceType: str = Field(default="Patient", description="Discriminator, always Patient.")
    id: str = Field(default="", description="Logical id of this artifact.")
    identifier: List[Identifier] = Field(default_factory=list, description="An identifier for this patient.")
    active: bool = Field(default=True, description="Whether this patient's record is in active use.")
    name: List[HumanName] = Field(default_factory=list, description="A name associated with the patient.")
    telecom: List[ContactPoint] = Field(default_factory=list, description="A contact detail for the individual.")
    gender: Optional[str] = Field(default=None, description="male | female | other | unknown.")
    birthDate: Optional[str] = Field(default=None, description="The date of birth for the individual.")
    deceasedBoolean: bool = Field(default=False, description="Indicates if the individual is deceased or not.")
    address: List[Address] = Field(default_factory=list, description="An address for the individual.")
    managingOrganization: Optional[Reference] = Field(default=None, description="Organization that is the custodian of the patient record.")
    portal_user: bool = Field(default=False, description="Environment flag: true only for the seeded portal user Amy Shaw.")


class Practitioner(BaseModel):
    """FHIR Practitioner -- a person who is directly or indirectly involved in the provision of healthcare."""
    resourceType: str = Field(default="Practitioner", description="Discriminator, always Practitioner.")
    id: str = Field(default="", description="Logical id of this artifact.")
    identifier: List[Identifier] = Field(default_factory=list, description="An identifier for the person as this practitioner.")
    name: List[HumanName] = Field(default_factory=list, description="The name(s) associated with the practitioner.")
    telecom: List[ContactPoint] = Field(default_factory=list, description="A contact detail for the practitioner.")
    gender: Optional[str] = Field(default=None, description="male | female | other | unknown.")
    qualification: List[PractitionerQualification] = Field(default_factory=list, description="Qualifications obtained by the clinician.")


class Organization(BaseModel):
    """FHIR Organization -- a formally or informally recognized grouping of people or organizations."""
    resourceType: str = Field(default="Organization", description="Discriminator, always Organization.")
    id: str = Field(default="", description="Logical id of this artifact.")
    active: bool = Field(default=True, description="Whether the organization's record is still in active use.")
    type: List[CodeableConcept] = Field(default_factory=list, description="Kind of organization.")
    name: Optional[str] = Field(default=None, description="Name used for the organization.")
    telecom: List[ContactPoint] = Field(default_factory=list, description="A contact detail for the organization.")
    address: List[Address] = Field(default_factory=list, description="An address for the organization.")


class HealthcareService(BaseModel):
    """FHIR HealthcareService -- the details of a healthcare service available at a location."""
    resourceType: str = Field(default="HealthcareService", description="Discriminator, always HealthcareService.")
    id: str = Field(default="", description="Logical id of this artifact.")
    providedBy: Optional[Reference] = Field(default=None, description="Organization that provides this service.")
    category: List[CodeableConcept] = Field(default_factory=list, description="Broad category of service being performed or delivered.")
    type: List[CodeableConcept] = Field(default_factory=list, description="Type of service that may be delivered or performed.")
    specialty: List[CodeableConcept] = Field(default_factory=list, description="Specialties handled by this service.")
    location: List[Reference] = Field(default_factory=list, description="Location(s) where service may be provided.")
    availableTime: List[AvailableTime] = Field(default_factory=list, description="Times the Service Site is available.")


class Location(BaseModel):
    """FHIR Location -- details and position information for a physical place."""
    resourceType: str = Field(default="Location", description="Discriminator, always Location.")
    id: str = Field(default="", description="Logical id of this artifact.")
    name: Optional[str] = Field(default=None, description="Name of the location as used by humans.")
    address: Optional[Address] = Field(default=None, description="Physical address of the location.")
    physicalType: Optional[CodeableConcept] = Field(default=None, description="Physical form of the location.")
    telecom: List[ContactPoint] = Field(default_factory=list, description="Contact details of the location.")


class Schedule(BaseModel):
    """FHIR Schedule -- a container for slots of time that may be booked for particular types of services."""
    resourceType: str = Field(default="Schedule", description="Discriminator, always Schedule.")
    id: str = Field(default="", description="Logical id of this artifact.")
    active: bool = Field(default=True, description="Whether this schedule is in active use.")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="The specific service that is being offered or performed.")
    specialty: List[CodeableConcept] = Field(default_factory=list, description="The specialty of a practitioner that would be performing the service.")
    actor: List[Reference] = Field(default_factory=list, description="The resource this Schedule resource is providing availability for.")
    planningHorizon: Optional[Period] = Field(default=None, description="The period of time that the slots that are attached to this Schedule resource cover.")


class Slot(BaseModel):
    """FHIR Slot -- a slot of time on a schedule that may be available for booking appointments."""
    resourceType: str = Field(default="Slot", description="Discriminator, always Slot.")
    id: str = Field(default="", description="Logical id of this artifact.")
    serviceCategory: List[CodeableConcept] = Field(default_factory=list, description="A broad categorization of the service that is to be performed.")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="The type of appointments that can be booked into this slot.")
    specialty: List[CodeableConcept] = Field(default_factory=list, description="The specialty of a practitioner that would be performing the service.")
    appointmentType: List[CodeableConcept] = Field(default_factory=list, description="The style of appointment or patient that may be booked.")
    schedule: Optional[Reference] = Field(default=None, description="The schedule resource that this slot defines an interval of status information.")
    status: str = Field(default="free", description="busy | free | busy-unavailable | busy-tentative | entered-in-error.")
    start: Optional[str] = Field(default=None, description="Date/Time that the slot is to begin.")
    end: Optional[str] = Field(default=None, description="Date/Time that the slot is to conclude.")
    comment: Optional[str] = Field(default=None, description="Comments on the slot to describe any extended information.")


class AppointmentParticipant(BaseModel):
    """FHIR Appointment.participant BackboneElement."""
    type: List[CodeableConcept] = Field(default_factory=list, description="Role of participant in the appointment.")
    actor: Optional[Reference] = Field(default=None, description="A Person, Location, HealthcareService, or Device that is participating.")
    required: Optional[bool] = Field(default=None, description="required | optional | information-only.")
    status: Optional[str] = Field(default=None, description="accepted | declined | tentative | needs-action.")


class CodeableReference(BaseModel):
    """FHIR CodeableReference -- a reference to a resource or a codeable concept."""
    reference: Optional[Reference] = Field(default=None, description="Reference to a resource.")
    concept: Optional[CodeableConcept] = Field(default=None, description="Reference to a concept.")


class Appointment(BaseModel):
    """FHIR Appointment -- a booking of a healthcare event among patient(s), practitioner(s), related person(s) and/or device(s)."""
    model_config = ConfigDict(populate_by_name=True)
    resourceType: str = Field(default="Appointment", description="Discriminator, always Appointment.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="proposed | pending | booked | arrived | fulfilled | cancelled | noshow | entered-in-error.")
    class_: Optional[CodeableConcept] = Field(default=None, alias="class", description="A broad categorization of the service that is to be performed.")
    serviceCategory: List[CodeableConcept] = Field(default_factory=list, description="A broad categorization of the service that is to be performed.")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="The specific service that is to be performed.")
    specialty: List[CodeableConcept] = Field(default_factory=list, description="The specialty of a practitioner that would be performing the service.")
    appointmentType: Optional[CodeableConcept] = Field(default=None, description="The style of appointment or patient that has been booked.")
    reason: List[CodeableReference] = Field(default_factory=list, description="Reason the appointment is to take place.")
    description: Optional[str] = Field(default=None, description="Shown as a 'subject' line in a meeting request.")
    start: Optional[str] = Field(default=None, description="Date/Time that the appointment is to take place.")
    end: Optional[str] = Field(default=None, description="Date/Time that the appointment is to conclude.")
    created: Optional[str] = Field(default=None, description="The date that this appointment was initially created.")
    note: List[Annotation] = Field(default_factory=list, description="Additional comments about the appointment.")
    patientInstruction: List[CodeableReference] = Field(default_factory=list, description="Detailed information and instructions for the patient.")
    basedOn: List[Reference] = Field(default_factory=list, description="The service request this appointment is allocated to assess.")
    subject: Optional[Reference] = Field(default=None, description="The patient or group associated with the appointment.")
    participant: List[AppointmentParticipant] = Field(default_factory=list, description="List of participants involved in the appointment.")


class EncounterParticipant(BaseModel):
    """FHIR Encounter.participant BackboneElement."""
    type: List[CodeableConcept] = Field(default_factory=list, description="Role of participant in encounter.")
    individual: Optional[Reference] = Field(default=None, description="Persons involved in the encounter other than the patient.")
    period: Optional[Period] = Field(default=None, description="Period of time during the encounter that the participant participated.")


class EncounterDiagnosis(BaseModel):
    """FHIR Encounter.diagnosis BackboneElement."""
    condition: Optional[Reference] = Field(default=None, description="The diagnosis or procedure relevant to the encounter.")
    use: Optional[CodeableConcept] = Field(default=None, description="Role that this diagnosis has within the encounter.")
    rank: Optional[int] = Field(default=None, ge=0, description="Ranking of the diagnosis (for each role type).")


class Encounter(BaseModel):
    """FHIR Encounter -- an interaction between a patient and healthcare provider(s) for the purpose of providing healthcare service(s)."""
    model_config = ConfigDict(populate_by_name=True)
    resourceType: str = Field(default="Encounter", description="Discriminator, always Encounter.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="planned | arrived | triaged | in-progress | onleave | finished | cancelled +.")
    class_: Optional[CodeableConcept] = Field(default=None, alias="class", description="Classification of patient encounter.")
    type: List[CodeableConcept] = Field(default_factory=list, description="Specific type of encounter.")
    serviceType: List[CodeableConcept] = Field(default_factory=list, description="Specific type of service.")
    subject: Optional[Reference] = Field(default=None, description="The patient or group present at the encounter.")
    participant: List[EncounterParticipant] = Field(default_factory=list, description="List of participants involved in the encounter.")
    period: Optional[Period] = Field(default=None, description="The start and end time of the encounter.")
    reasonCode: List[CodeableConcept] = Field(default_factory=list, description="Reason the encounter takes place.")
    diagnosis: List[EncounterDiagnosis] = Field(default_factory=list, description="The list of diagnosis relevant to this encounter.")
    appointment: Optional[Reference] = Field(default=None, description="The appointment that scheduled this encounter.")


class Condition(BaseModel):
    """FHIR Condition -- a clinical condition, problem, diagnosis, or other event, situation, issue, or clinical concept."""
    resourceType: str = Field(default="Condition", description="Discriminator, always Condition.")
    id: str = Field(default="", description="Logical id of this artifact.")
    clinicalStatus: Optional[CodeableConcept] = Field(default=None, description="active | recurrence | relapse | inactive | remission | resolved.")
    verificationStatus: Optional[CodeableConcept] = Field(default=None, description="unconfirmed | provisional | differential | confirmed | refuted | entered-in-error.")
    category: List[CodeableConcept] = Field(default_factory=list, description="problem-list-item | encounter-diagnosis.")
    severity: Optional[CodeableConcept] = Field(default=None, description="Subjective severity of the condition.")
    code: Optional[CodeableConcept] = Field(default=None, description="Identification of the condition, problem or diagnosis.")
    bodySite: List[CodeableConcept] = Field(default_factory=list, description="Anatomical location, if relevant.")
    subject: Optional[Reference] = Field(default=None, description="Who has the condition.")
    encounter: Optional[Reference] = Field(default=None, description="The Encounter during which this Condition was created.")
    onsetDateTime: Optional[str] = Field(default=None, description="Estimated or actual date, date-time, or age when condition began.")
    recordedDate: Optional[str] = Field(default=None, description="The recordedDate represents when this particular Condition record was created.")
    recorder: Optional[Reference] = Field(default=None, description="Individual who recorded the record.")
    asserter: Optional[Reference] = Field(default=None, description="Person who asserts this condition.")


class ReferenceRange(BaseModel):
    """FHIR Observation.referenceRange BackboneElement."""
    low: Optional[Quantity] = Field(default=None, description="Low value of the reference range.")
    high: Optional[Quantity] = Field(default=None, description="High value of the reference range.")
    type: Optional[CodeableConcept] = Field(default=None, description="Reference range qualifier.")


class Observation(BaseModel):
    """FHIR Observation -- measurements and simple assertions made about a patient, device or other subject."""
    resourceType: str = Field(default="Observation", description="Discriminator, always Observation.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="registered | preliminary | final | amended +.")
    category: List[CodeableConcept] = Field(default_factory=list, description="Classification of type of observation.")
    code: Optional[CodeableConcept] = Field(default=None, description="Type of observation (code / type).")
    subject: Optional[Reference] = Field(default=None, description="Who and/or what the observation is about.")
    encounter: Optional[Reference] = Field(default=None, description="Healthcare event during which this observation is made.")
    effectiveDateTime: Optional[str] = Field(default=None, description="Clinically relevant time/time-period for observation.")
    issued: Optional[str] = Field(default=None, description="Date/Time this version was made available.")
    performer: List[Reference] = Field(default_factory=list, description="Who is responsible for the observation.")
    valueQuantity: Optional[Quantity] = Field(default=None, description="Actual result.")
    referenceRange: List[ReferenceRange] = Field(default_factory=list, description="Provides guide for interpreting the observation result.")
    interpretation: List[CodeableConcept] = Field(default_factory=list, description="High, low, normal, etc.")
    basedOn: List[Reference] = Field(default_factory=list, description="Fulfills plan, proposal or order.")


class PresentedForm(BaseModel):
    """FHIR DiagnosticReport.presentedForm BackboneElement."""
    contentType: Optional[str] = Field(default=None, description="Mime type of the content.")
    language: Optional[str] = Field(default=None, description="Human language of the content.")
    data: Optional[str] = Field(default=None, description="Actual data.")


class DiagnosticReport(BaseModel):
    """FHIR DiagnosticReport -- the findings and interpretation of diagnostic tests performed on patients."""
    resourceType: str = Field(default="DiagnosticReport", description="Discriminator, always DiagnosticReport.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="registered | partial | preliminary | final +.")
    category: List[CodeableConcept] = Field(default_factory=list, description="Service category.")
    code: Optional[CodeableConcept] = Field(default=None, description="Name/Code for this diagnostic report.")
    subject: Optional[Reference] = Field(default=None, description="The subject of the report.")
    encounter: Optional[Reference] = Field(default=None, description="The Encounter when this test was ordered.")
    effectiveDateTime: Optional[str] = Field(default=None, description="Clinically relevant time/time-period for report.")
    issued: Optional[str] = Field(default=None, description="DateTime this version was made.")
    performer: List[Reference] = Field(default_factory=list, description="Participants in producing the report.")
    result: List[Reference] = Field(default_factory=list, description="Observations that are part of this diagnostic report.")
    conclusion: Optional[str] = Field(default=None, description="Clinical conclusion (interpretation) of tests.")
    presentedForm: List[PresentedForm] = Field(default_factory=list, description="Entire report as issued.")
    basedOn: List[Reference] = Field(default_factory=list, description="What was requested.")


class ServiceRequest(BaseModel):
    """FHIR ServiceRequest -- a record of a request for service such as diagnostic investigations, treatments, or operations."""
    resourceType: str = Field(default="ServiceRequest", description="Discriminator, always ServiceRequest.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="draft | active | on-hold | revoked | completed +.")
    intent: Optional[str] = Field(default=None, description="proposal | plan | order | original-order | reflex-order | filler-order | instance-order | option.")
    category: List[CodeableConcept] = Field(default_factory=list, description="Classification of service.")
    code: Optional[CodeableConcept] = Field(default=None, description="What is being requested/ordered.")
    subject: Optional[Reference] = Field(default=None, description="Individual or Entity the service is ordered for.")
    encounter: Optional[Reference] = Field(default=None, description="An encounter that provides additional information.")
    occurrenceDateTime: Optional[str] = Field(default=None, description="When service should occur.")
    authoredOn: Optional[str] = Field(default=None, description="Date request signed.")
    requester: Optional[Reference] = Field(default=None, description="Who is requesting the service.")
    performer: List[Reference] = Field(default_factory=list, description="Performer role or type.")
    reasonCode: List[CodeableConcept] = Field(default_factory=list, description="Explanation/Justification for service or service.")


class TimingRepeat(BaseModel):
    """FHIR Timing.repeat BackboneElement."""
    boundsPeriod: Optional[Period] = Field(default=None, description="Length/Range of lengths, or (Start and/or end) limits.")
    frequency: Optional[int] = Field(default=None, ge=0, description="Event occurs frequency times per period.")
    period: Optional[float] = Field(default=None, ge=0, description="Event occurs frequency times per period.")
    periodUnit: Optional[str] = Field(default=None, description="s | min | h | d | wk | mo | a - unit of time (UCUM).")


class Timing(BaseModel):
    """FHIR Timing -- a timing schedule that specifies an event that may occur multiple times."""
    repeat: Optional[TimingRepeat] = Field(default=None, description="When the event is to occur.")
    code: Optional[CodeableConcept] = Field(default=None, description="BID | TID | QID | AM | PM | QD | QOD +.")


class DoseAndRate(BaseModel):
    """FHIR Dosage.doseAndRate BackboneElement."""
    doseQuantity: Optional[Quantity] = Field(default=None, description="Amount of medication per dose.")


class Dosage(BaseModel):
    """FHIR Dosage -- how the medication is/was taken or should be taken."""
    text: Optional[str] = Field(default=None, description="Free text dosage instructions.")
    timing: Optional[Timing] = Field(default=None, description="When medication should be administered.")
    route: Optional[CodeableConcept] = Field(default=None, description="How drug should enter body.")
    doseAndRate: List[DoseAndRate] = Field(default_factory=list, description="Amount of medication per dose.")


class DispenseRequest(BaseModel):
    """FHIR MedicationRequest.dispenseRequest BackboneElement."""
    numberOfRepeatsAllowed: Optional[int] = Field(default=None, ge=0, description="Number of refills authorized.")
    quantity: Optional[Quantity] = Field(default=None, description="Amount of medication to supply per dispense.")
    expectedSupplyDuration: Optional[Quantity] = Field(default=None, description="Number of days supply per dispense.")


class MedicationRequest(BaseModel):
    """FHIR MedicationRequest -- an order or request for both supply of the medication and the instructions for administration."""
    resourceType: str = Field(default="MedicationRequest", description="Discriminator, always MedicationRequest.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="active | on-hold | cancelled | completed | entered-in-error | stopped | draft | unknown.")
    intent: Optional[str] = Field(default=None, description="proposal | plan | order | original-order | reflex-order | filler-order | instance-order | option.")
    medicationCodeableConcept: Optional[CodeableConcept] = Field(default=None, description="Medication to be taken.")
    subject: Optional[Reference] = Field(default=None, description="Who or group medication request is for.")
    encounter: Optional[Reference] = Field(default=None, description="Encounter created as part of encounter/admission/stay.")
    authoredOn: Optional[str] = Field(default=None, description="When request was initially authored.")
    requester: Optional[Reference] = Field(default=None, description="Who/What requested the Request.")
    dosageInstruction: List[Dosage] = Field(default_factory=list, description="How the medication should be taken.")
    dispenseRequest: Optional[DispenseRequest] = Field(default=None, description="Medication supply authorization.")
    priorPrescription: Optional[Reference] = Field(default=None, description="An order/prescription that this supersedes.")


class MedicationIngredient(BaseModel):
    """FHIR Medication.ingredient BackboneElement."""
    itemCodeableConcept: Optional[CodeableConcept] = Field(default=None, description="The actual ingredient or content.")
    strength: Optional[Quantity] = Field(default=None, description="Quantity of ingredient present.")


class Medication(BaseModel):
    """FHIR Medication -- the medication resource represents a medication or product that is being used or is available for use."""
    resourceType: str = Field(default="Medication", description="Discriminator, always Medication.")
    id: str = Field(default="", description="Logical id of this artifact.")
    code: Optional[CodeableConcept] = Field(default=None, description="Codes that identify this medication.")
    status: Optional[str] = Field(default="active", description="active | inactive | entered-in-error.")
    form: Optional[CodeableConcept] = Field(default=None, description="powder | tablets | capsule +.")
    ingredient: List[MedicationIngredient] = Field(default_factory=list, description="Active or inactive ingredient.")


class Reaction(BaseModel):
    """FHIR AllergyIntolerance.reaction BackboneElement."""
    manifestation: List[CodeableConcept] = Field(default_factory=list, description="Clinical symptoms/signs associated with the Event.")
    severity: Optional[str] = Field(default=None, description="mild | moderate | severe (of event as a whole).")
    onset: Optional[str] = Field(default=None, description="Date(/time) when manifestations showed.")


class AllergyIntolerance(BaseModel):
    """FHIR AllergyIntolerance -- allergy or intolerance of a defined substance or class."""
    resourceType: str = Field(default="AllergyIntolerance", description="Discriminator, always AllergyIntolerance.")
    id: str = Field(default="", description="Logical id of this artifact.")
    clinicalStatus: Optional[CodeableConcept] = Field(default=None, description="active | inactive | resolved.")
    verificationStatus: Optional[CodeableConcept] = Field(default=None, description="unconfirmed | confirmed | refuted | entered-in-error.")
    type: Optional[str] = Field(default="allergy", description="allergy | intolerance.")
    category: List[str] = Field(default_factory=list, description="food | medication | environment | biologic.")
    criticality: Optional[str] = Field(default=None, description="low | high | unable-to-assess.")
    code: Optional[CodeableConcept] = Field(default=None, description="Code that identifies the allergy or intolerance.")
    patient: Optional[Reference] = Field(default=None, description="Who the sensitivity is for.")
    recordedDate: Optional[str] = Field(default=None, description="Date record was believed accurate.")
    recorder: Optional[Reference] = Field(default=None, description="Who recorded the sensitivity.")
    asserter: Optional[Reference] = Field(default=None, description="Source of the information about the allergy.")
    reaction: List[Reaction] = Field(default_factory=list, description="Adverse Reaction Events linked to exposure to substance.")


class CoverageClass(BaseModel):
    """FHIR Coverage.class BackboneElement."""
    type: Optional[CodeableConcept] = Field(default=None, description="Type of class such as 'group' or 'plan'.")
    value: Optional[str] = Field(default=None, description="Value associated with the type.")
    name: Optional[str] = Field(default=None, description="Human readable description of the type and value.")


class Coverage(BaseModel):
    """FHIR Coverage -- financial instrument which may be used to pay for or reimburse health care products and services."""
    model_config = ConfigDict(populate_by_name=True)
    resourceType: str = Field(default="Coverage", description="Discriminator, always Coverage.")
    id: str = Field(default="", description="Logical id of this artifact.")
    identifier: List[Identifier] = Field(default_factory=list, description="Business Identifier for the coverage.")
    status: Optional[str] = Field(default="active", description="active | cancelled | draft | entered-in-error.")
    type: Optional[CodeableConcept] = Field(default=None, description="Coverage category such as medical or accident.")
    policyHolder: Optional[Reference] = Field(default=None, description="Owner of the policy.")
    subscriber: Optional[Reference] = Field(default=None, description="Subscriber to the policy.")
    beneficiary: Optional[Reference] = Field(default=None, description="Covered party.")
    dependent: Optional[str] = Field(default=None, description="Dependent number.")
    relationship: Optional[CodeableConcept] = Field(default=None, description="Beneficiary relationship to the subscriber.")
    period: Optional[Period] = Field(default=None, description="Coverage start and end dates.")
    payor: List[Reference] = Field(default_factory=list, description="Issuer of the policy.")
    class_: List[CoverageClass] = Field(default_factory=list, alias="class", description="Additional coverage classifications.")


class CommunicationPayload(BaseModel):
    """FHIR Communication.payload BackboneElement."""
    contentString: Optional[str] = Field(default=None, description="Message part content.")


class Communication(BaseModel):
    """FHIR Communication -- an occurrence of information being transmitted."""
    resourceType: str = Field(default="Communication", description="Discriminator, always Communication.")
    id: str = Field(default="", description="Logical id of this artifact.")
    status: Optional[str] = Field(default=None, description="preparation | in-progress | not-done | on-hold | stopped | completed | entered-in-error.")
    category: List[CodeableConcept] = Field(default_factory=list, description="Message category.")
    subject: Optional[Reference] = Field(default=None, description="Focus of message.")
    sent: Optional[str] = Field(default=None, description="When sent.")
    sender: List[Reference] = Field(default_factory=list, description="Message sender.")
    recipient: List[Reference] = Field(default_factory=list, description="Message recipient.")
    payload: List[CommunicationPayload] = Field(default_factory=list, description="Message payload.")
    read: bool = Field(default=False, description="Portal-only read flag; not part of the FHIR resource.")


class DashboardPatient(BaseModel):
    """Portal dashboard patient summary."""
    id: str = Field(default="", description="Patient logical id.")
    display: str = Field(default="", description="Patient display name.")
    birthDate: Optional[str] = Field(default=None, description="Patient birth date.")
    gender: Optional[str] = Field(default=None, description="Administrative gender.")


class DashboardAppointment(BaseModel):
    """Portal dashboard upcoming appointment summary."""
    id: str = Field(default="", description="Appointment id.")
    status: str = Field(default="", description="Appointment status.")
    start: str = Field(default="", description="Appointment start.")
    end: str = Field(default="", description="Appointment end.")
    practitioner: Optional[str] = Field(default=None, description="Attending practitioner display.")
    location: Optional[str] = Field(default=None, description="Location display.")


class DashboardMedication(BaseModel):
    """Portal dashboard active medication summary."""
    id: str = Field(default="", description="MedicationRequest id.")
    medication: str = Field(default="", description="Medication display.")
    rxnorm: str = Field(default="", description="RxNorm RXCUI.")
    dosage: Optional[str] = Field(default=None, description="Dosage instruction text.")
    refills_remaining: Optional[int] = Field(default=None, ge=0, description="Refills remaining.")


class DashboardLabOrder(BaseModel):
    """Portal dashboard pending lab order summary."""
    id: str = Field(default="", description="ServiceRequest id.")
    code: str = Field(default="", description="LOINC code.")
    display: Optional[str] = Field(default=None, description="LOINC display.")
    status: str = Field(default="", description="ServiceRequest status.")
    ordered: Optional[str] = Field(default=None, description="Date the test was ordered.")


class DashboardResult(BaseModel):
    """Portal dashboard recent result summary."""
    id: str = Field(default="", description="DiagnosticReport id.")
    code: str = Field(default="", description="Report code.")
    display: Optional[str] = Field(default=None, description="Report display.")
    status: str = Field(default="", description="Report status.")
    issued: Optional[str] = Field(default=None, description="When the report was issued.")
    result_count: int = Field(default=0, ge=0, description="Number of results in the report.")
    conclusion: Optional[str] = Field(default=None, description="Report conclusion.")


class DashboardAllergy(BaseModel):
    """Portal dashboard active allergy summary."""
    id: str = Field(default="", description="AllergyIntolerance id.")
    code: str = Field(default="", description="SNOMED allergy code.")
    display: Optional[str] = Field(default=None, description="Allergy display.")
    criticality: Optional[str] = Field(default=None, description="Allergy criticality.")


class DashboardCoverage(BaseModel):
    """Portal dashboard coverage summary."""
    id: str = Field(default="", description="Coverage id.")
    status: str = Field(default="", description="Coverage status.")
    period: Optional[Period] = Field(default=None, description="Coverage period.")
    plan: Optional[str] = Field(default=None, description="Coverage plan name.")


class DashboardMessage(BaseModel):
    """Portal dashboard unread message summary."""
    id: str = Field(default="", description="Communication id.")
    category: Optional[str] = Field(default=None, description="Message category code.")
    sent: Optional[str] = Field(default=None, description="When the message was sent.")
    content: Optional[str] = Field(default=None, description="Message content.")


class DashboardRefill(BaseModel):
    """Portal dashboard refill request summary."""
    id: str = Field(default="", description="MedicationRequest id.")
    medication: Optional[str] = Field(default=None, description="Medication display.")
    status: str = Field(default="", description="MedicationRequest status.")
    prior_prescription: Optional[str] = Field(default=None, description="Original prescription id.")
    refills_remaining: Optional[int] = Field(default=None, ge=0, description="Refills remaining on the refill.")


class PortalDashboard(BaseModel):
    """Portal read-model composed deterministically from the patient's FHIR resources."""
    patient: DashboardPatient = Field(default_factory=DashboardPatient, description="Portal patient summary.")
    upcoming_appointments: List[DashboardAppointment] = Field(default_factory=list, description="Booked or arrived future appointments.")
    active_medications: List[DashboardMedication] = Field(default_factory=list, description="Active medication requests.")
    pending_lab_orders: List[DashboardLabOrder] = Field(default_factory=list, description="Active service requests.")
    recent_results: List[DashboardResult] = Field(default_factory=list, description="Final diagnostic reports, newest first.")
    allergies: List[DashboardAllergy] = Field(default_factory=list, description="Active allergies.")
    coverage: Optional[DashboardCoverage] = Field(default=None, description="Active beneficiary coverage.")
    unread_messages: List[DashboardMessage] = Field(default_factory=list, description="Unread portal messages.")
    refill_requests: List[DashboardRefill] = Field(default_factory=list, description="Medication requests created via request_refill.")


class FernwoodPatientPortalState(BaseModel):
    """Top-level scenario model holding the complete FHIR state for Fernwood Clinic."""
    current_time: str = Field(default="2026-06-10T08:00:00Z", description="Simulated clinic clock (ISO-8601 instant).")
    id_counters: Dict[str, int] = Field(default_factory=dict, description="Deterministic id counters per resource type.")
    patients: Dict[str, Patient] = Field(default_factory=dict, description="Patients keyed by logical id.")
    practitioners: Dict[str, Practitioner] = Field(default_factory=dict, description="Practitioners keyed by logical id.")
    organizations: Dict[str, Organization] = Field(default_factory=dict, description="Organizations keyed by logical id.")
    healthcare_services: Dict[str, HealthcareService] = Field(default_factory=dict, description="Healthcare services keyed by logical id.")
    locations: Dict[str, Location] = Field(default_factory=dict, description="Locations keyed by logical id.")
    schedules: Dict[str, Schedule] = Field(default_factory=dict, description="Schedules keyed by logical id.")
    slots: Dict[str, Slot] = Field(default_factory=dict, description="Slots keyed by logical id.")
    appointments: Dict[str, Appointment] = Field(default_factory=dict, description="Appointments keyed by logical id.")
    encounters: Dict[str, Encounter] = Field(default_factory=dict, description="Encounters keyed by logical id.")
    conditions: Dict[str, Condition] = Field(default_factory=dict, description="Conditions keyed by logical id.")
    observations: Dict[str, Observation] = Field(default_factory=dict, description="Observations keyed by logical id.")
    diagnostic_reports: Dict[str, DiagnosticReport] = Field(default_factory=dict, description="DiagnosticReports keyed by logical id.")
    service_requests: Dict[str, ServiceRequest] = Field(default_factory=dict, description="ServiceRequests keyed by logical id.")
    medication_requests: Dict[str, MedicationRequest] = Field(default_factory=dict, description="MedicationRequests keyed by logical id.")
    medications: Dict[str, Medication] = Field(default_factory=dict, description="Medications keyed by logical id.")
    allergies: Dict[str, AllergyIntolerance] = Field(default_factory=dict, description="Allergies keyed by logical id.")
    coverages: Dict[str, Coverage] = Field(default_factory=dict, description="Coverages keyed by logical id.")
    communications: Dict[str, Communication] = Field(default_factory=dict, description="Communications keyed by logical id.")


DATABASE_SCHEMA = [
    Coding,
    CodeableConcept,
    Quantity,
    Reference,
    Period,
    Identifier,
    HumanName,
    ContactPoint,
    Address,
    Annotation,
    PractitionerQualification,
    AvailableTime,
    Patient,
    Practitioner,
    Organization,
    HealthcareService,
    Location,
    Schedule,
    Slot,
    AppointmentParticipant,
    CodeableReference,
    Appointment,
    EncounterParticipant,
    EncounterDiagnosis,
    Encounter,
    Condition,
    ReferenceRange,
    Observation,
    PresentedForm,
    DiagnosticReport,
    ServiceRequest,
    TimingRepeat,
    Timing,
    DoseAndRate,
    Dosage,
    DispenseRequest,
    MedicationRequest,
    MedicationIngredient,
    Medication,
    Reaction,
    AllergyIntolerance,
    CoverageClass,
    Coverage,
    CommunicationPayload,
    Communication,
    DashboardPatient,
    DashboardAppointment,
    DashboardMedication,
    DashboardLabOrder,
    DashboardResult,
    DashboardAllergy,
    DashboardCoverage,
    DashboardMessage,
    DashboardRefill,
    PortalDashboard,
    FernwoodPatientPortalState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class FernwoodPatientPortal:
    """A faithful FHIR R4 patient-portal workflow environment for Fernwood Clinic."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL mutable state lives in self.config."""
        self.config = FernwoodPatientPortalState(**config)
        self._seed()

    # -- helpers ------------------------------------------------------------

    def _seed(self) -> None:
        """Seed the clinic directory and slot grid once (idempotent)."""
        if self.config.patients:
            return

        self.config.patients["example"] = Patient(
            id="example",
            identifier=[Identifier(
                use="usual",
                type=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v2-0203", code="MR")]),
                system="urn:oid:1.2.36.146.595.217.0.1",
                value="12345",
                period=Period(start="2001-05-06"),
                assigner=Reference(display="Acme Healthcare"),
            )],
            active=True,
            name=[HumanName(use="official", family="Chalmers", given=["Peter", "James"]), HumanName(use="usual", given=["Jim"])],
            telecom=[
                ContactPoint(system="phone", value="(03) 5555 6473", use="work", rank=1),
                ContactPoint(system="phone", value="(03) 3410 5613", use="mobile", rank=2),
            ],
            gender="male",
            birthDate="1974-12-25",
            deceasedBoolean=False,
            address=[Address(
                use="home", type="both", text="534 Erewhon St PeasantVille, Rainbow, Vic 3999",
                line=["534 Erewhon St"], city="PleasantVille", district="Rainbow",
                state="Vic", postalCode="3999", period=Period(start="1974-12-25"),
            )],
            managingOrganization=Reference(reference="Organization/1"),
            portal_user=False,
        )
        self.config.patients["pat-amy-shaw"] = Patient(
            id="pat-amy-shaw",
            identifier=[Identifier(system="http://hospital.smarthealthit.org", value="1032702")],
            active=True,
            name=[HumanName(use="official", family="Shaw", given=["Amy"], prefix=["Ms."])],
            telecom=[
                ContactPoint(system="phone", value="555-555-5555", use="home"),
                ContactPoint(system="email", value="amy.shaw@example.com", use="home"),
            ],
            gender="female",
            birthDate="1987-02-20",
            deceasedBoolean=False,
            address=[Address(line=["49 Meadow St"], city="Mounds", state="OK", postalCode="74047", country="USA")],
            managingOrganization=Reference(reference="Organization/acme-healthcare"),
            portal_user=True,
        )

        self.config.practitioners["example"] = Practitioner(
            id="example",
            name=[HumanName(use="official", family="Careful", given=["Adam"], prefix=["Dr"])],
            qualification=[PractitionerQualification(
                identifier=[Identifier(system="http://example.org/UniversityHealthSystem", value="12345")],
                code=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v2-0360", code="MD")]),
                period=Period(start="1995"),
            )],
        )
        self.config.practitioners["practitioner-1"] = Practitioner(
            id="practitioner-1",
            identifier=[Identifier(system="http://hl7.org/fhir/sid/us-npi", value="9941339108")],
            name=[HumanName(use="official", family="Bone", given=["Ronald"], suffix=["MD"])],
            gender="male",
            qualification=[PractitionerQualification(
                code=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v2-0360", code="MD")]),
            )],
        )

        self.config.organizations["1"] = Organization(
            id="1", active=True,
            type=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-OrgType", code="prov", display="Healthcare provider")])],
            name="Gastroenterology",
        )
        self.config.organizations["acme-healthcare"] = Organization(id="acme-healthcare", active=True, name="Acme Healthcare")
        self.config.organizations["acme-lab"] = Organization(
            id="acme-lab", active=True,
            type=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-OrgType", code="prov", display="Healthcare provider")])],
            name="Acme Laboratory, Inc",
        )
        self.config.organizations["2"] = Organization(id="2", active=True, name="Benefits Inc")

        self.config.locations["1"] = Location(
            id="1",
            name="South Wing, second floor",
            physicalType=CodeableConcept(coding=[Coding(code="wi", display="Wing")]),
        )

        self.config.schedules["schedule-drbone"] = Schedule(
            id="schedule-drbone",
            active=True,
            actor=[Reference(reference="Practitioner/practitioner-1"), Reference(reference="Location/1")],
            planningHorizon=Period(start="2026-01-01", end="2026-12-31"),
        )

        self.config.healthcare_services["hs-gp"] = HealthcareService(
            id="hs-gp",
            providedBy=Reference(reference="Organization/1"),
            category=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/service-category", code="27", display="General Practice")])],
            specialty=[CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code="394814009", display="General practice")])],
        )

        self.config.coverages["9876B1"] = Coverage(
            id="9876B1",
            identifier=[Identifier(system="http://benefitsinc.com/certificate", value="12345")],
            status="active",
            type=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ActCode", code="EHCPOL", display="extended healthcare")]),
            policyHolder=Reference(reference="http://benefitsinc.com/FHIR/Organization/CBI35"),
            subscriber=Reference(reference="Patient/pat-amy-shaw"),
            beneficiary=Reference(reference="Patient/pat-amy-shaw"),
            dependent="0",
            relationship=CodeableConcept(coding=[Coding(code="self")]),
            period=Period(start="2025-05-23", end="2026-05-23"),
            payor=[Reference(reference="Organization/2")],
            class_=[CoverageClass(
                type=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/coverage-class", code="plan")]),
                value="B37FC",
                name="Full Coverage: Medical, Dental, Pharmacy, Vision, EHC",
            )],
        )

        self.config.medication_requests["medreq-0001"] = MedicationRequest(
            id="medreq-0001",
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[Coding(system="http://www.nlm.nih.gov/research/umls/rxnorm", code="6809", display="metformin")],
                text="metformin",
            ),
            subject=Reference(reference="Patient/pat-amy-shaw", display="Amy Shaw"),
            authoredOn="2026-06-01T09:00:00Z",
            requester=Reference(reference="Practitioner/practitioner-1", display="Ronald Bone, MD"),
            dosageInstruction=[Dosage(
                text="500 mg PO twice daily",
                timing=Timing(repeat=TimingRepeat(boundsPeriod=Period(start="2026-06-01T09:00:00Z"))),
                route=CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code="26643006", display="Oral route")]),
            )],
            dispenseRequest=DispenseRequest(
                numberOfRepeatsAllowed=11,
                quantity=Quantity(value=60, unit="tablet", system="http://unitsofmeasure.org", code="{tablet}"),
                expectedSupplyDuration=Quantity(value=30, unit="days", system="http://unitsofmeasure.org", code="d"),
            ),
        )
        self.config.id_counters["medication_request"] = 1

        self.config.allergies["all-0001"] = AllergyIntolerance(
            id="all-0001",
            clinicalStatus=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", code="active", display="Active")]),
            verificationStatus=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/allergyintolerance-verification", code="confirmed", display="Confirmed")]),
            type="allergy",
            category=["medication"],
            criticality="high",
            code=CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code="91936005", display="Allergy to penicillin (finding)")]),
            patient=Reference(reference="Patient/pat-amy-shaw"),
            recordedDate="2026-06-01T09:05:00Z",
            recorder=Reference(reference="Practitioner/practitioner-1"),
        )
        self.config.id_counters["allergy"] = 1

        self.config.communications["com-0009"] = Communication(
            id="com-0009",
            status="completed",
            category=[CodeableConcept(coding=[Coding(system="http://example.org/portal-message-category", code="test-results", display="test results")])],
            subject=Reference(reference="Patient/pat-amy-shaw"),
            sent="2026-06-09T15:31:00Z",
            sender=[Reference(reference="Organization/2")],
            recipient=[Reference(reference="Patient/pat-amy-shaw")],
            payload=[CommunicationPayload(contentString="Your lab results are ready to view in the portal.")],
            read=False,
        )
        self.config.id_counters["communication"] = 9

        self._seed_slots()

    def _seed_slots(self) -> None:
        """Seed clinic slots over the next 14 days, Mon-Fri 09:00-17:00, 30 minute increments."""
        if self.config.slots:
            return
        now_dt = self._dt(self.config.current_time)
        base_date = now_dt.date()
        for day_offset in range(14):
            day = base_date + timedelta(days=day_offset)
            if day.weekday() >= 5:  # Saturday or Sunday
                continue
            for hour in range(9, 17):
                for minute in (0, 30):
                    start = datetime(day.year, day.month, day.day, hour, minute, 0)
                    if start < now_dt:
                        continue
                    end = start + timedelta(minutes=30)
                    slot_id = f"slot-{day:%Y-%m-%d}-{start:%H%M}"
                    self.config.slots[slot_id] = Slot(
                        id=slot_id,
                        serviceCategory=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/service-category", code="27", display="General Practice")])],
                        specialty=[CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code="394814009", display="General practice")])],
                        appointmentType=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v2-0276", code="ROUTINE", display="Routine visit - return to the clinician")])],
                        schedule=Reference(reference="Schedule/schedule-drbone"),
                        status="free",
                        start=self._fmt(start),
                        end=self._fmt(end),
                    )

    def _dt(self, value: Optional[str]) -> datetime:
        """Parse an ISO-8601 date/dateTime string into a naive UTC datetime."""
        if not value:
            return datetime.min
        s = value.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(s)
        except ValueError:
            return datetime.min
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        return parsed

    def _fmt(self, value: datetime) -> str:
        """Format a naive datetime as an ISO-8601 UTC instant string."""
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _error(self, code: str, diagnostics: str) -> dict:
        """Build a FHIR OperationOutcome refusal."""
        return {
            "resourceType": "OperationOutcome",
            "issue": [{"severity": "error", "code": code, "diagnostics": diagnostics}],
        }

    def _bundle(self, resource_type: str, resources: list, max_results: int) -> dict:
        """Build a FHIR searchset Bundle from an ordered list of resource models."""
        entries = []
        for resource in resources[:max_results]:
            entries.append({
                "fullUrl": f"{FHIR_BASE}/{resource_type}/{resource.id}",
                "resource": resource.model_dump(by_alias=True),
                "search": {"mode": "match"},
            })
        return {
            "resourceType": "Bundle",
            "type": "searchset",
            "total": len(resources),
            "entry": entries,
        }

    def _next_id(self, key: str, prefix: str, width: int = 4) -> str:
        """Deterministically allocate the next server-assigned id for a resource type."""
        n = self.config.id_counters.get(key, 0) + 1
        self.config.id_counters[key] = n
        return f"{prefix}{n:0{width}d}"

    def _ref_tail(self, ref: Optional[Reference]) -> str:
        """Return the trailing id of a FHIR Reference, e.g. Practitioner/practitioner-1 -> practitioner-1."""
        if ref is None or not ref.reference:
            return ""
        return ref.reference.split("/")[-1]

    def _patient_display(self, patient_id: str) -> str:
        patient = self.config.patients.get(patient_id)
        if patient is None or not patient.name:
            return patient_id
        official = next((n for n in patient.name if n.use == "official"), patient.name[0])
        parts = []
        if official.prefix:
            parts.extend(official.prefix)
        if official.given:
            parts.extend(official.given)
        if official.family:
            parts.append(official.family)
        return " ".join(parts) if parts else patient_id

    def _practitioner_display(self, practitioner_id: str) -> str:
        practitioner = self.config.practitioners.get(practitioner_id)
        if practitioner is None or not practitioner.name:
            return practitioner_id
        name = practitioner.name[0]
        parts = []
        if name.prefix:
            parts.extend(name.prefix)
        if name.given:
            parts.extend(name.given)
        if name.family:
            parts.append(name.family)
        base = " ".join(parts)
        if name.suffix:
            base = base + ", " + ", ".join(name.suffix)
        return base if base else practitioner_id

    def _location_display(self, location_id: str) -> str:
        location = self.config.locations.get(location_id)
        return location.name if location and location.name else location_id

    def _org_display(self, organization_id: str) -> str:
        organization = self.config.organizations.get(organization_id)
        return organization.name if organization and organization.name else organization_id

    def _norm_human_name(self, data) -> dict:
        """Normalize a HumanName input so given/prefix/suffix can be a single string."""
        if isinstance(data, str):
            data = {"family": data}
        out = dict(data)
        for key in ("given", "prefix", "suffix"):
            if isinstance(out.get(key), str):
                out[key] = [out[key]]
        return out

    def _coerce_list_field(self, data: dict, key: str) -> dict:
        if isinstance(data.get(key), str):
            data[key] = [data[key]]
        return data

    def _obs_code(self, obs: Observation) -> str:
        if obs.code and obs.code.coding:
            return obs.code.coding[0].code or ""
        return ""

    def _service_request_for_observation(self, obs: Observation) -> Optional[ServiceRequest]:
        for based in obs.basedOn:
            if based.reference and based.reference.startswith("ServiceRequest/"):
                return self.config.service_requests.get(based.reference.split("/")[-1])
        return None

    def _reference_range(self, info: dict) -> List[ReferenceRange]:
        low = info.get("low")
        high = info.get("high")
        if low is None and high is None:
            return []
        unit = info.get("unit") or ""
        return [ReferenceRange(
            low=Quantity(value=low, unit=unit, system="http://unitsofmeasure.org", code=unit) if low is not None else None,
            high=Quantity(value=high, unit=unit, system="http://unitsofmeasure.org", code=unit) if high is not None else None,
            type=CodeableConcept(
                coding=[Coding(system="http://terminology.hl7.org/CodeSystem/referencerange-meaning", code="normal", display="Normal Range")],
                text="Normal Range",
            ),
        )]

    def _interpretation(self, info: dict, value: float) -> List[CodeableConcept]:
        low = info.get("low")
        high = info.get("high")
        if low is not None and value < low:
            return [CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", code="L", display="Low")])]
        if high is not None and value > high:
            return [CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation", code="H", display="High")])]
        return []

    def _encounter_for_appointment(self, appointment_id: str) -> Optional[Encounter]:
        """Return any Encounter linked to the given appointment, if one exists."""
        for enc in self.config.encounters.values():
            if enc.appointment and enc.appointment.reference == f"Appointment/{appointment_id}":
                return enc
        return None

    def _has_finished_encounter(self, appointment_id: str) -> bool:
        enc = self._encounter_for_appointment(appointment_id)
        return enc is not None and enc.status == "finished"

    def _slot_for_appointment(self, appt: Appointment) -> Optional[Slot]:
        for slot in self.config.slots.values():
            if slot.start == appt.start and slot.end == appt.end and slot.status == "busy":
                return slot
        return None

    def _finalize_lab_results(self) -> None:
        """Auto-transition registered/preliminary observations as simulated time passes."""
        for obs in list(self.config.observations.values()):
            if obs.status not in ("registered", "preliminary"):
                continue
            sr = self._service_request_for_observation(obs)
            if sr is None or not sr.authoredOn:
                continue
            elapsed = (self._dt(self.config.current_time) - self._dt(sr.authoredOn)).total_seconds() / 86400.0
            info = LOINC_CATALOG.get(self._obs_code(obs), {})
            turnaround = info.get("turnaround_days", 1)
            if elapsed >= turnaround:
                obs.status = "final"
                obs.issued = self.config.current_time
            elif obs.status == "registered" and elapsed >= 1:
                obs.status = "preliminary"

    # -- Directory & patient tools ------------------------------------------

    @tool
    def get_patient(self, patient_id: str) -> dict:
        """Read a Patient resource by logical id.

        Args:
            patient_id: Logical id of the Patient to read.

        Returns:
            The Patient resource, or an OperationOutcome refusal.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._error("not-found", "Patient not found.")
        return patient.model_dump(by_alias=True)

    @tool
    def search_patients(self, name: Optional[str] = None, birthdate: Optional[str] = None, gender: Optional[str] = None, max_results: int = 10) -> dict:
        """Search Patient resources with optional name, birthdate, and gender filters.

        Args:
            name: Token matched against given and family names.
            birthdate: Exact birth date in YYYY-MM-DD.
            gender: Administrative gender filter.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching Patient resources.
        """
        matches = []
        for patient in self.config.patients.values():
            if name:
                name_l = name.lower()
                if not any(
                    name_l in part.lower()
                    for human in patient.name
                    for part in ([*human.given, human.family or ""])
                ):
                    continue
            if birthdate and patient.birthDate != birthdate:
                continue
            if gender and patient.gender != gender:
                continue
            matches.append(patient)
        matches.sort(key=lambda p: p.id)
        return self._bundle("Patient", matches, max_results)

    @tool
    def create_patient(self, name: list, gender: str, birthDate: str, telecom: Optional[list] = None, address: Optional[list] = None, identifier: Optional[list] = None) -> dict:
        """Create a new Patient resource with a server-assigned id.

        Args:
            name: List of HumanName dicts; at least one name with given and family is required.
            gender: Administrative gender: male, female, other, or unknown.
            birthDate: Birth date in YYYY-MM-DD.
            telecom: Optional list of ContactPoint dicts.
            address: Optional list of Address dicts.
            identifier: Optional list of Identifier dicts.

        Returns:
            The created Patient resource, or an OperationOutcome refusal.
        """
        if not name or not gender or not birthDate:
            return self._error("invalid", "Patient name, gender, and birth date are required.")
        pid = self._next_id("patient", "pat-")
        patient = Patient(
            id=pid,
            name=[HumanName(**self._norm_human_name(n)) for n in name],
            gender=gender,
            birthDate=birthDate,
            active=True,
            telecom=[ContactPoint(**n) for n in (telecom or [])],
            address=[Address(**self._coerce_list_field(dict(n), "line")) for n in (address or [])],
            identifier=[Identifier(**n) for n in (identifier or [])],
            portal_user=False,
        )
        self.config.patients[pid] = patient
        return patient.model_dump(by_alias=True)

    @tool
    def update_patient(self, patient_id: str, fields: dict) -> dict:
        """Update editable fields on an existing Patient.

        Args:
            patient_id: Logical id of the Patient to update.
            fields: Dict of editable fields (name, telecom, address, gender, active, deceasedBoolean).

        Returns:
            The updated Patient resource, or an OperationOutcome refusal.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._error("not-found", "Patient not found.")
        for key, value in fields.items():
            if key == "name":
                patient.name = [HumanName(**self._norm_human_name(n)) for n in value]
            elif key == "telecom":
                patient.telecom = [ContactPoint(**n) for n in value]
            elif key == "address":
                patient.address = [Address(**self._coerce_list_field(dict(n), "line")) for n in value]
            elif key in ("gender", "active", "deceasedBoolean"):
                setattr(patient, key, value)
        return patient.model_dump(by_alias=True)

    @tool
    def get_practitioner(self, practitioner_id: str) -> dict:
        """Read a Practitioner resource by logical id.

        Args:
            practitioner_id: Logical id of the Practitioner to read.

        Returns:
            The Practitioner resource, or an OperationOutcome refusal.
        """
        practitioner = self.config.practitioners.get(practitioner_id)
        if practitioner is None:
            return self._error("not-found", "Practitioner not found.")
        return practitioner.model_dump(by_alias=True)

    @tool
    def search_practitioners(self, name: Optional[str] = None, max_results: int = 10) -> dict:
        """Search Practitioner resources by name.

        Args:
            name: Token matched against given and family names.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching Practitioner resources.
        """
        matches = []
        for practitioner in self.config.practitioners.values():
            if name:
                name_l = name.lower()
                if not any(
                    name_l in part.lower()
                    for human in practitioner.name
                    for part in ([*human.given, human.family or ""])
                ):
                    continue
            matches.append(practitioner)
        matches.sort(key=lambda p: p.id)
        return self._bundle("Practitioner", matches, max_results)

    @tool
    def get_organization(self, organization_id: str) -> dict:
        """Read an Organization resource by logical id.

        Args:
            organization_id: Logical id of the Organization to read.

        Returns:
            The Organization resource, or an OperationOutcome refusal.
        """
        organization = self.config.organizations.get(organization_id)
        if organization is None:
            return self._error("not-found", "Organization not found.")
        return organization.model_dump(by_alias=True)

    @tool
    def search_healthcare_services(self, organization_id: Optional[str] = None, category: Optional[str] = None, max_results: int = 10) -> dict:
        """Search HealthcareService resources by organization and/or service category.

        Args:
            organization_id: Filter by providedBy Organization reference.
            category: Filter by service category code.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching HealthcareService resources.
        """
        matches = []
        for service in self.config.healthcare_services.values():
            if organization_id and (service.providedBy is None or service.providedBy.reference != f"Organization/{organization_id}"):
                continue
            if category and not any(
                c.code == category for cc in service.category for c in cc.coding
            ):
                continue
            matches.append(service)
        matches.sort(key=lambda s: s.id)
        return self._bundle("HealthcareService", matches, max_results)

    # -- Scheduling tools ---------------------------------------------------

    @tool
    def search_schedules(self, practitioner_id: Optional[str] = None, location_id: Optional[str] = None) -> dict:
        """Search Schedule resources by practitioner and/or location actor.

        Args:
            practitioner_id: Filter by a Practitioner actor on the Schedule.
            location_id: Filter by a Location actor on the Schedule.

        Returns:
            A Bundle searchset of matching Schedule resources.
        """
        matches = []
        for schedule in self.config.schedules.values():
            actor_refs = [a.reference for a in schedule.actor]
            if practitioner_id and f"Practitioner/{practitioner_id}" not in actor_refs:
                continue
            if location_id and f"Location/{location_id}" not in actor_refs:
                continue
            matches.append(schedule)
        matches.sort(key=lambda s: s.id)
        return self._bundle("Schedule", matches, 100)

    @tool
    def get_schedule(self, schedule_id: str) -> dict:
        """Read a Schedule resource by logical id.

        Args:
            schedule_id: Logical id of the Schedule to read.

        Returns:
            The Schedule resource, or an OperationOutcome refusal.
        """
        schedule = self.config.schedules.get(schedule_id)
        if schedule is None:
            return self._error("not-found", "Schedule not found.")
        return schedule.model_dump(by_alias=True)

    @tool
    def search_slots(self, schedule_id: str, status: Optional[str] = "free", start: Optional[str] = None, max_results: int = 20) -> dict:
        """Search Slot resources for a Schedule, ordered by start.

        Args:
            schedule_id: Schedule id to filter slots by.
            status: Slot status filter (default free); None matches all statuses.
            start: Start date filter; slots at or after this date. Default is the next 14 days.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching Slot resources.
        """
        if not schedule_id:
            return self._error("invalid", "schedule_id is required.")
        lo = self._dt(self.config.current_time)
        hi = lo + timedelta(days=14)
        if start:
            lo = self._dt(start)
            hi = None
        matches = []
        for slot in self.config.slots.values():
            if slot.schedule is None or slot.schedule.reference != f"Schedule/{schedule_id}":
                continue
            if status is not None and slot.status != status:
                continue
            slot_dt = self._dt(slot.start)
            if slot_dt < lo:
                continue
            if hi is not None and slot_dt >= hi:
                continue
            matches.append(slot)
        matches.sort(key=lambda s: s.start or "")
        return self._bundle("Slot", matches, max_results)

    @tool
    def get_slot(self, slot_id: str) -> dict:
        """Read a Slot resource by logical id.

        Args:
            slot_id: Logical id of the Slot to read.

        Returns:
            The Slot resource, or an OperationOutcome refusal.
        """
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return self._error("not-found", "Slot not found.")
        return slot.model_dump(by_alias=True)

    @tool
    def book_appointment(self, patient_id: str, slot_id: str, appointment_type: str = "FOLLOWUP", reason: Optional[str] = None, description: Optional[str] = None, patient_instruction: Optional[str] = None, service_type: str = "394814009", practitioner_id: Optional[str] = None) -> dict:
        """Book a free Slot for a patient, creating a booked Appointment.

        Args:
            patient_id: Patient who books the appointment.
            slot_id: Free Slot to book.
            appointment_type: v2-0276 appointment type.
            reason: Optional reason text.
            description: Optional appointment description.
            patient_instruction: Optional patient instruction.
            service_type: SNOMED service type code for the appointment.
            practitioner_id: Attending practitioner; defaults to the Schedule actor.

        Returns:
            The created Appointment resource, or an OperationOutcome refusal.
        """
        slot = self.config.slots.get(slot_id)
        if slot is None:
            return self._error("not-found", "Slot not found.")
        if patient_id not in self.config.patients:
            return self._error("not-found", "Patient not found.")
        if slot.status != "free":
            return self._error("conflict", "This slot is no longer available.")
        if self._dt(slot.start) <= self._dt(self.config.current_time):
            return self._error("invalid", "Cannot book an appointment in the past.")

        schedule = None
        if slot.schedule and slot.schedule.reference:
            schedule = self.config.schedules.get(slot.schedule.reference.split("/")[-1])
        practitioner = practitioner_id
        location = None
        if schedule is not None:
            for actor in schedule.actor:
                if actor.reference and actor.reference.startswith("Practitioner/"):
                    if practitioner is None:
                        practitioner = actor.reference.split("/")[-1]
                elif actor.reference and actor.reference.startswith("Location/"):
                    if location is None:
                        location = actor.reference.split("/")[-1]
        if practitioner is None:
            practitioner = "practitioner-1"
        if practitioner_id is not None and (schedule is None or not any(
            actor.reference == f"Practitioner/{practitioner_id}" for actor in schedule.actor
        )):
            return self._error("invalid", "Selected practitioner is not available on this schedule.")
        if location is None:
            location = "1"

        appt_id = self._next_id("appointment", "appt-")
        now = self.config.current_time
        appointment = Appointment(
            id=appt_id,
            status="booked",
            class_=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ActCode", code="AMB", display="ambulatory")]),
            specialty=[CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code=service_type, display="General practice")])],
            appointmentType=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v2-0276", code=appointment_type, display=APPOINTMENT_TYPE_DISPLAYS.get(appointment_type, appointment_type))]),
            reason=[CodeableReference(concept=CodeableConcept(text=reason))] if reason else [],
            description=description,
            start=slot.start,
            end=slot.end,
            created=now,
            patientInstruction=[CodeableReference(concept=CodeableConcept(text=patient_instruction))] if patient_instruction else [],
            subject=Reference(reference=f"Patient/{patient_id}", display=self._patient_display(patient_id)),
            participant=[
                AppointmentParticipant(actor=Reference(reference=f"Patient/{patient_id}", display=self._patient_display(patient_id)), required=True, status="accepted"),
                AppointmentParticipant(
                    type=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ParticipationType", code="ATND")])],
                    actor=Reference(reference=f"Practitioner/{practitioner}", display=self._practitioner_display(practitioner)),
                    required=True,
                    status="accepted",
                ),
                AppointmentParticipant(actor=Reference(reference=f"Location/{location}", display=self._location_display(location)), required=True, status="accepted"),
            ],
        )
        self.config.appointments[appt_id] = appointment
        slot.status = "busy"
        return appointment.model_dump(by_alias=True)

    @tool
    def get_appointment(self, appointment_id: str) -> dict:
        """Read an Appointment resource by logical id.

        Args:
            appointment_id: Logical id of the Appointment to read.

        Returns:
            The Appointment resource, or an OperationOutcome refusal.
        """
        appointment = self.config.appointments.get(appointment_id)
        if appointment is None:
            return self._error("not-found", "Appointment not found.")
        return appointment.model_dump(by_alias=True)

    @tool
    def search_appointments(self, patient_id: Optional[str] = None, date: Optional[str] = None, status: Optional[str] = None, max_results: int = 10) -> dict:
        """Search Appointment resources by patient, date, and/or status.

        Args:
            patient_id: Patient to filter by.
            date: Appointment date filter.
            status: Appointment status filter.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching Appointment resources.
        """
        matches = []
        for appointment in self.config.appointments.values():
            if patient_id and (appointment.subject is None or appointment.subject.reference != f"Patient/{patient_id}"):
                continue
            if status and appointment.status != status:
                continue
            if date and appointment.start and not appointment.start.startswith(date):
                continue
            matches.append(appointment)
        matches.sort(key=lambda a: a.start or "")
        return self._bundle("Appointment", matches, max_results)

    @tool
    def update_appointment_status(self, appointment_id: str, status: str) -> dict:
        """Change an Appointment status enforcing the R4 AppointmentStatus machine.

        Args:
            appointment_id: Appointment to update.
            status: Target status: arrived, fulfilled, cancelled, or noshow.

        Returns:
            The updated Appointment resource, or an OperationOutcome refusal.
        """
        appointment = self.config.appointments.get(appointment_id)
        if appointment is None:
            return self._error("not-found", "Appointment not found.")
        current = appointment.status
        now = self._dt(self.config.current_time)
        start = self._dt(appointment.start)
        if status == "arrived":
            if current != "booked":
                return self._error("invalid", "Illegal appointment status transition.")
            if start > now:
                return self._error("conflict", "Appointment has not started yet.")
            appointment.status = "arrived"
        elif status == "fulfilled":
            if current not in ("booked", "arrived"):
                return self._error("invalid", "Illegal appointment status transition.")
            if not self._has_finished_encounter(appointment_id):
                return self._error("conflict", "Cannot fulfill an appointment before the linked encounter is finished.")
            appointment.status = "fulfilled"
        elif status == "cancelled":
            if current != "booked":
                return self._error("invalid", "Illegal appointment status transition.")
            if start <= now:
                return self._error("conflict", "Appointments cannot be cancelled after the start time.")
            appointment.status = "cancelled"
            slot = self._slot_for_appointment(appointment)
            if slot is not None:
                slot.status = "free"
        elif status == "noshow":
            if current != "booked":
                return self._error("invalid", "Illegal appointment status transition.")
            if start > now:
                return self._error("conflict", "Appointment has not started yet.")
            appointment.status = "noshow"
        else:
            return self._error("invalid", "Illegal appointment status transition.")
        return appointment.model_dump(by_alias=True)

    @tool
    def cancel_appointment(self, appointment_id: str) -> dict:
        """Cancel a booked Appointment before its start time and free its Slot.

        Args:
            appointment_id: Appointment to cancel.

        Returns:
            The updated Appointment resource, or an OperationOutcome refusal.
        """
        return self.update_appointment_status(appointment_id, "cancelled")

    # -- Encounter tools ----------------------------------------------------

    @tool
    def start_encounter(self, appointment_id: str) -> dict:
        """Start an Encounter for a booked or arrived Appointment at or after its start.

        Args:
            appointment_id: Booked or arrived Appointment to start.

        Returns:
            The created Encounter resource, or an OperationOutcome refusal.
        """
        appointment = self.config.appointments.get(appointment_id)
        if appointment is None:
            return self._error("not-found", "Appointment not found.")
        if appointment.status not in ("booked", "arrived"):
            return self._error("conflict", "Appointment is not booked.")
        if self._dt(appointment.start) > self._dt(self.config.current_time):
            return self._error("invalid", "Encounter cannot start before the appointment start.")
        if self._encounter_for_appointment(appointment_id) is not None:
            return self._error("conflict", "An encounter already exists for this appointment.")
        if appointment.status == "booked":
            appointment.status = "arrived"
        enc_id = self._next_id("encounter", "enc-")
        patient_id = self._ref_tail(appointment.subject)
        practitioner = "practitioner-1"
        for participant in appointment.participant:
            if any(c.code == "ATND" for t in participant.type for c in t.coding):
                practitioner = self._ref_tail(participant.actor) or practitioner
        encounter = Encounter(
            id=enc_id,
            status="arrived",
            class_=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ActCode", code="AMB", display="ambulatory")]),
            subject=Reference(reference=f"Patient/{patient_id}", display=self._patient_display(patient_id)),
            appointment=Reference(reference=f"Appointment/{appointment_id}"),
            participant=[EncounterParticipant(
                type=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v3-ParticipationType", code="ATND")])],
                individual=Reference(reference=f"Practitioner/{practitioner}", display=self._practitioner_display(practitioner)),
            )],
            period=Period(start=self.config.current_time),
        )
        self.config.encounters[enc_id] = encounter
        return encounter.model_dump(by_alias=True)

    @tool
    def update_encounter_status(self, encounter_id: str, status: str) -> dict:
        """Change an Encounter status enforcing the R4 EncounterStatus machine.

        Args:
            encounter_id: Encounter to update.
            status: Target status: in-progress, finished, or cancelled.

        Returns:
            The updated Encounter resource, or an OperationOutcome refusal.
        """
        encounter = self.config.encounters.get(encounter_id)
        if encounter is None:
            return self._error("not-found", "Encounter not found.")
        current = encounter.status
        if status == "in-progress":
            if current != "arrived":
                return self._error("invalid", "Illegal encounter status transition.")
            encounter.status = "in-progress"
        elif status == "finished":
            if current != "in-progress":
                return self._error("invalid", "Illegal encounter status transition.")
            encounter.status = "finished"
            period = encounter.period if encounter.period is not None else Period()
            period.end = self.config.current_time
            encounter.period = period
        elif status == "cancelled":
            if current == "finished":
                return self._error("conflict", "Cannot cancel a finished encounter.")
            encounter.status = "cancelled"
        else:
            return self._error("invalid", "Illegal encounter status transition.")
        return encounter.model_dump(by_alias=True)

    @tool
    def get_encounter(self, encounter_id: str) -> dict:
        """Read an Encounter resource by logical id.

        Args:
            encounter_id: Logical id of the Encounter to read.

        Returns:
            The Encounter resource, or an OperationOutcome refusal.
        """
        encounter = self.config.encounters.get(encounter_id)
        if encounter is None:
            return self._error("not-found", "Encounter not found.")
        return encounter.model_dump(by_alias=True)

    @tool
    def search_encounters(self, patient_id: str, date: Optional[str] = None, max_results: int = 10) -> dict:
        """Search Encounter resources by patient and/or date.

        Args:
            patient_id: Patient to filter by.
            date: Encounter date filter.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching Encounter resources.
        """
        matches = []
        for encounter in self.config.encounters.values():
            if encounter.subject is None or encounter.subject.reference != f"Patient/{patient_id}":
                continue
            if date:
                start = encounter.period.start if encounter.period else None
                if not start or not start.startswith(date):
                    continue
            matches.append(encounter)
        matches.sort(key=lambda e: (e.period.start if e.period else "") or "")
        return self._bundle("Encounter", matches, max_results)

    # -- Clinical tools -----------------------------------------------------

    @tool
    def add_condition(self, patient_id: str, code: str, category: str = "encounter-diagnosis", clinical_status: str = "active", severity: Optional[str] = None, body_site: Optional[str] = None, onset_date: Optional[str] = None, encounter_id: Optional[str] = None) -> dict:
        """Add a Condition for a patient using an ICD-10-CM code from the catalogue.

        Args:
            patient_id: Patient who has the condition.
            code: ICD-10-CM code from the catalogue, e.g. E11.9.
            category: Condition category code, default encounter-diagnosis.
            clinical_status: condition-clinical status, default active.
            severity: Optional SNOMED severity code.
            body_site: Optional SNOMED body site code.
            onset_date: Optional onset date.
            encounter_id: Optional originating Encounter reference.

        Returns:
            The created Condition resource, or an OperationOutcome refusal.
        """
        if patient_id not in self.config.patients:
            return self._error("not-found", "Patient not found.")
        if code not in ICD10_CATALOG:
            return self._error("invalid", "Unknown condition code.")
        cond_id = self._next_id("condition", "cond-")
        condition = Condition(
            id=cond_id,
            clinicalStatus=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/condition-clinical", code=clinical_status, display=clinical_status)]),
            verificationStatus=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/condition-ver-status", code="confirmed", display="Confirmed")]),
            category=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/condition-category", code=category, display=CONDITION_CATEGORY_DISPLAYS.get(category, category))])],
            severity=CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code=severity, display=SEVERITY_CODES.get(severity))]) if severity else None,
            code=CodeableConcept(coding=[Coding(system="http://hl7.org/fhir/sid/icd-10-cm", code=code, display=ICD10_CATALOG[code])]),
            bodySite=[CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code=body_site, display=BODY_SITE_CODES.get(body_site))])] if body_site else [],
            subject=Reference(reference=f"Patient/{patient_id}"),
            encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
            onsetDateTime=onset_date,
            recordedDate=self.config.current_time,
            recorder=Reference(reference="Practitioner/practitioner-1"),
        )
        self.config.conditions[cond_id] = condition
        return condition.model_dump(by_alias=True)

    @tool
    def update_condition_status(self, condition_id: str, clinical_status: str) -> dict:
        """Change a Condition clinicalStatus enforcing the condition clinical state machine.

        Args:
            condition_id: Condition to update.
            clinical_status: Target clinical status.

        Returns:
            The updated Condition resource, or an OperationOutcome refusal.
        """
        condition = self.config.conditions.get(condition_id)
        if condition is None:
            return self._error("not-found", "Condition not found.")
        current = condition.clinicalStatus.coding[0].code if condition.clinicalStatus and condition.clinicalStatus.coding else None
        allowed = {
            "active": ["inactive", "remission", "resolved"],
            "inactive": ["active"],
            "remission": ["recurrence", "relapse"],
            "resolved": ["recurrence", "relapse"],
        }
        if clinical_status not in allowed.get(current, []):
            return self._error("invalid", "Illegal condition status transition.")
        condition.clinicalStatus = CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/condition-clinical", code=clinical_status, display=clinical_status)])
        return condition.model_dump(by_alias=True)

    @tool
    def search_conditions(self, patient_id: str, clinical_status: Optional[str] = None) -> dict:
        """Search Condition resources by patient and optional clinical status.

        Args:
            patient_id: Patient to filter by.
            clinical_status: Optional clinical status filter.

        Returns:
            A Bundle searchset of matching Condition resources.
        """
        matches = []
        for condition in self.config.conditions.values():
            if condition.subject is None or condition.subject.reference != f"Patient/{patient_id}":
                continue
            if clinical_status:
                code = condition.clinicalStatus.coding[0].code if condition.clinicalStatus and condition.clinicalStatus.coding else None
                if code != clinical_status:
                    continue
            matches.append(condition)
        matches.sort(key=lambda c: c.id)
        return self._bundle("Condition", matches, 1000)

    @tool
    def order_lab(self, patient_id: str, code: str, encounter_id: Optional[str] = None, reason_code: Optional[str] = None, performer_id: str = "acme-lab") -> dict:
        """Order a laboratory ServiceRequest for a LOINC code from the catalogue.

        Args:
            patient_id: Patient for whom the test is ordered.
            code: LOINC code from the catalogue, e.g. 4548-4.
            encounter_id: Optional originating Encounter reference.
            reason_code: Optional ICD-10 reason code.
            performer_id: Performing lab Organization id.

        Returns:
            The created ServiceRequest resource, or an OperationOutcome refusal.
        """
        if patient_id not in self.config.patients:
            return self._error("not-found", "Patient not found.")
        if code not in LOINC_CATALOG:
            return self._error("invalid", "Unknown LOINC code.")
        sr_id = self._next_id("service_request", "sr-")
        now = self.config.current_time
        service_request = ServiceRequest(
            id=sr_id,
            status="active",
            intent="order",
            category=[CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code="108252007", display="Laboratory procedure")])],
            code=CodeableConcept(coding=[Coding(system="http://loinc.org", code=code, display=LOINC_CATALOG[code]["display"])]),
            subject=Reference(reference=f"Patient/{patient_id}"),
            encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
            occurrenceDateTime=now,
            authoredOn=now,
            requester=Reference(reference="Practitioner/practitioner-1"),
            performer=[Reference(reference=f"Organization/{performer_id}", display=self._org_display(performer_id))],
            reasonCode=[CodeableConcept(coding=[Coding(system="http://hl7.org/fhir/sid/icd-10-cm", code=reason_code, display=ICD10_CATALOG.get(reason_code))])] if reason_code else [],
        )
        self.config.service_requests[sr_id] = service_request
        return service_request.model_dump(by_alias=True)

    @tool
    def get_service_request(self, service_request_id: str) -> dict:
        """Read a ServiceRequest resource by logical id.

        Args:
            service_request_id: Logical id of the ServiceRequest to read.

        Returns:
            The ServiceRequest resource, or an OperationOutcome refusal.
        """
        service_request = self.config.service_requests.get(service_request_id)
        if service_request is None:
            return self._error("not-found", "ServiceRequest not found.")
        return service_request.model_dump(by_alias=True)

    @tool
    def search_service_requests(self, patient_id: str, status: Optional[str] = None) -> dict:
        """Search ServiceRequest resources by patient and optional status.

        Args:
            patient_id: Patient to filter by.
            status: Optional status filter.

        Returns:
            A Bundle searchset of matching ServiceRequest resources.
        """
        matches = []
        for service_request in self.config.service_requests.values():
            if service_request.subject is None or service_request.subject.reference != f"Patient/{patient_id}":
                continue
            if status and service_request.status != status:
                continue
            matches.append(service_request)
        matches.sort(key=lambda s: s.id)
        return self._bundle("ServiceRequest", matches, 1000)

    @tool
    def post_lab_result(self, service_request_id: str, value: float, unit: Optional[str] = None, status: str = "final", effective_date: Optional[str] = None) -> dict:
        """Post an Observation result for a ServiceRequest.

        Args:
            service_request_id: ServiceRequest the result belongs to.
            value: Numeric result value in the code UCUM unit.
            unit: UCUM unit; defaults to the code catalogue unit.
            status: Observation status, default final; preliminary and registered are accepted.
            effective_date: Collection dateTime; defaults to now.

        Returns:
            The created Observation resource, or an OperationOutcome refusal.
        """
        service_request = self.config.service_requests.get(service_request_id)
        if service_request is None:
            return self._error("not-found", "ServiceRequest not found.")
        code = ""
        if service_request.code and service_request.code.coding:
            code = service_request.code.coding[0].code or ""
        if status not in ("final", "preliminary", "registered"):
            return self._error("invalid", "Invalid observation status.")
        for obs in self.config.observations.values():
            if obs.status in ("cancelled", "entered-in-error"):
                continue
            if self._obs_code(obs) == code and any(b.reference == f"ServiceRequest/{service_request_id}" for b in obs.basedOn):
                return self._error("conflict", "Result already posted for this request.")
        info = LOINC_CATALOG.get(code, {})
        plow = info.get("plausible_low")
        phigh = info.get("plausible_high")
        if plow is not None and value < plow:
            return self._error("invalid", "Value out of plausible range for this test.")
        if phigh is not None and value > phigh:
            return self._error("invalid", "Value out of plausible range for this test.")
        final_unit = unit if unit is not None else info.get("unit")
        if final_unit is None:
            final_unit = ""
        obs_id = self._next_id("observation", "obs-")
        now = self.config.current_time
        observation = Observation(
            id=obs_id,
            status=status,
            category=[CodeableConcept(
                coding=[Coding(system="http://terminology.hl7.org/CodeSystem/observation-category", code="laboratory", display="Laboratory")],
                text="Laboratory",
            )],
            code=CodeableConcept(coding=[Coding(system="http://loinc.org", code=code, display=info.get("display", code))], text=info.get("display", code)),
            subject=service_request.subject,
            encounter=service_request.encounter,
            effectiveDateTime=effective_date or now,
            issued=now if status == "final" else None,
            performer=[Reference(reference="Organization/acme-lab", display=self._org_display("acme-lab"))],
            valueQuantity=Quantity(value=value, unit=final_unit, system="http://unitsofmeasure.org", code=final_unit),
            referenceRange=self._reference_range(info),
            interpretation=self._interpretation(info, value),
            basedOn=[Reference(reference=f"ServiceRequest/{service_request_id}")],
        )
        self.config.observations[obs_id] = observation
        return observation.model_dump(by_alias=True)

    @tool
    def update_observation_status(self, observation_id: str, status: str) -> dict:
        """Change an Observation status enforcing the R4 ObservationStatus machine.

        Args:
            observation_id: Observation to update.
            status: Target status: amended, corrected, cancelled, or entered-in-error.

        Returns:
            The updated Observation resource, or an OperationOutcome refusal.
        """
        observation = self.config.observations.get(observation_id)
        if observation is None:
            return self._error("not-found", "Observation not found.")
        current = observation.status
        if status in ("amended", "corrected"):
            if current != "final":
                return self._error("invalid", "Illegal observation status transition.")
            observation.status = status
        elif status in ("cancelled", "entered-in-error"):
            observation.status = status
        else:
            return self._error("invalid", "Illegal observation status transition.")
        return observation.model_dump(by_alias=True)

    @tool
    def get_observation(self, observation_id: str) -> dict:
        """Read an Observation resource by logical id.

        Args:
            observation_id: Logical id of the Observation to read.

        Returns:
            The Observation resource, or an OperationOutcome refusal.
        """
        observation = self.config.observations.get(observation_id)
        if observation is None:
            return self._error("not-found", "Observation not found.")
        return observation.model_dump(by_alias=True)

    @tool
    def search_observations(self, patient_id: str, code: Optional[str] = None, date: Optional[str] = None, max_results: int = 20) -> dict:
        """Search Observation resources by patient, optional LOINC code, and date.

        Args:
            patient_id: Patient to filter by.
            code: Optional LOINC code filter.
            date: Optional date filter.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset ordered by effectiveDateTime descending.
        """
        matches = []
        for observation in self.config.observations.values():
            if observation.subject is None or observation.subject.reference != f"Patient/{patient_id}":
                continue
            if code and self._obs_code(observation) != code:
                continue
            if date and observation.effectiveDateTime and not observation.effectiveDateTime.startswith(date):
                continue
            matches.append(observation)
        matches.sort(key=lambda o: self._dt(o.effectiveDateTime or ""), reverse=True)
        return self._bundle("Observation", matches, max_results)

    @tool
    def publish_diagnostic_report(self, service_request_id: str, conclusion: Optional[str] = None) -> dict:
        """Publish a final DiagnosticReport for a ServiceRequest with final results.

        Args:
            service_request_id: ServiceRequest whose final results are reported.
            conclusion: Optional conclusion text.

        Returns:
            The created DiagnosticReport resource, or an OperationOutcome refusal.
        """
        service_request = self.config.service_requests.get(service_request_id)
        if service_request is None:
            return self._error("not-found", "ServiceRequest not found.")
        for report in self.config.diagnostic_reports.values():
            if any(b.reference == f"ServiceRequest/{service_request_id}" for b in report.basedOn):
                return self._error("invalid", "A diagnostic report already exists for this service request.")
        final_obs = []
        for obs in self.config.observations.values():
            if obs.status == "final" and any(b.reference == f"ServiceRequest/{service_request_id}" for b in obs.basedOn):
                final_obs.append(obs)
        if not final_obs:
            return self._error("conflict", "No final results to report.")
        final_obs.sort(key=lambda o: o.id)
        code = ""
        if service_request.code and service_request.code.coding:
            code = service_request.code.coding[0].code or ""
        if code == "58410-2":
            report_code = CodeableConcept(coding=[
                Coding(system="http://loinc.org", code="58410-2", display="Complete blood count (hemogram) panel - Blood by Automated count"),
                Coding(code="CBC", display="MASTER FULL BLOOD COUNT"),
            ], text="Complete Blood Count")
        else:
            info = LOINC_CATALOG.get(code, {})
            report_code = CodeableConcept(coding=[Coding(system="http://loinc.org", code=code, display=info.get("display", code))])
        cat_code = "HM" if code in CBC_CODES else "LAB"
        dr_id = self._next_id("diagnostic_report", "dr-")
        now = self.config.current_time
        pdf_text = (
            f"Fernwood Clinic Diagnostic Report\n"
            f"Report: {dr_id}\n"
            f"ServiceRequest: {service_request_id}\n"
            f"Generated: {now}\n"
            f"Conclusion: {conclusion or ''}"
        )
        pdf_data = base64.b64encode(pdf_text.encode("utf-8")).decode("ascii")
        report = DiagnosticReport(
            id=dr_id,
            status="final",
            category=[CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/v2-0074", code=cat_code)])],
            code=report_code,
            subject=service_request.subject,
            encounter=service_request.encounter,
            effectiveDateTime=now,
            issued=now,
            performer=[Reference(reference="Organization/acme-lab", display=self._org_display("acme-lab"))],
            result=[Reference(reference=f"Observation/{o.id}") for o in final_obs],
            conclusion=conclusion,
            presentedForm=[PresentedForm(contentType="application/pdf", language="en-US", data=pdf_data)],
            basedOn=[Reference(reference=f"ServiceRequest/{service_request_id}")],
        )
        self.config.diagnostic_reports[dr_id] = report
        service_request.status = "completed"
        return report.model_dump(by_alias=True)

    @tool
    def get_diagnostic_report(self, diagnostic_report_id: str) -> dict:
        """Read a DiagnosticReport resource by logical id.

        Args:
            diagnostic_report_id: Logical id of the DiagnosticReport to read.

        Returns:
            The DiagnosticReport resource, or an OperationOutcome refusal.
        """
        report = self.config.diagnostic_reports.get(diagnostic_report_id)
        if report is None:
            return self._error("not-found", "DiagnosticReport not found.")
        return report.model_dump(by_alias=True)

    @tool
    def search_diagnostic_reports(self, patient_id: str, date: Optional[str] = None, max_results: int = 10) -> dict:
        """Search DiagnosticReport resources by patient and/or date.

        Args:
            patient_id: Patient to filter by.
            date: Optional report date filter.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching DiagnosticReport resources.
        """
        matches = []
        for report in self.config.diagnostic_reports.values():
            if report.subject is None or report.subject.reference != f"Patient/{patient_id}":
                continue
            if date:
                issued = report.issued or report.effectiveDateTime or ""
                if not issued.startswith(date):
                    continue
            matches.append(report)
        matches.sort(key=lambda r: r.issued or r.effectiveDateTime or "", reverse=True)
        return self._bundle("DiagnosticReport", matches, max_results)

    @tool
    def prescribe_medication(self, patient_id: str, medication_code: str, dosage_text: str, quantity: int = 30, quantity_unit: str = "tablet", days_supply: int = 30, refills: int = 11, encounter_id: Optional[str] = None, practitioner_id: Optional[str] = None) -> dict:
        """Prescribe a MedicationRequest for an RxNorm medication from the catalogue.

        Args:
            patient_id: Patient receiving the medication.
            medication_code: RxNorm RXCUI from the catalogue, e.g. 6809 for metformin.
            dosage_text: Dosage instruction text, e.g. 500 mg PO twice daily.
            quantity: Dispense quantity.
            quantity_unit: Dispense unit, e.g. tablet.
            days_supply: Expected supply duration in days.
            refills: Number of repeats allowed, at least 0.
            encounter_id: Optional originating Encounter reference.
            practitioner_id: Prescribing Practitioner; defaults to the acting practitioner.

        Returns:
            The created MedicationRequest resource, or an OperationOutcome refusal.
        """
        if patient_id not in self.config.patients:
            return self._error("not-found", "Patient not found.")
        if medication_code not in RXNORM_CATALOG:
            return self._error("invalid", "Unknown RxNorm code.")
        if refills < 0:
            return self._error("invalid", "refills must be non-negative.")
        med_id = self._next_id("medication_request", "medreq-")
        now = self.config.current_time
        practitioner = practitioner_id or "practitioner-1"
        unit_code = "{tablet}" if quantity_unit in ("tablet", "tablets") else quantity_unit
        request = MedicationRequest(
            id=med_id,
            status="active",
            intent="order",
            medicationCodeableConcept=CodeableConcept(
                coding=[Coding(system="http://www.nlm.nih.gov/research/umls/rxnorm", code=medication_code, display=RXNORM_CATALOG[medication_code])],
                text=RXNORM_CATALOG[medication_code],
            ),
            subject=Reference(reference=f"Patient/{patient_id}", display=self._patient_display(patient_id)),
            encounter=Reference(reference=f"Encounter/{encounter_id}") if encounter_id else None,
            authoredOn=now,
            requester=Reference(reference=f"Practitioner/{practitioner}", display=self._practitioner_display(practitioner)),
            dosageInstruction=[Dosage(
                text=dosage_text,
                timing=Timing(repeat=TimingRepeat(boundsPeriod=Period(start=now))),
                route=CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code="26643006", display="Oral route")]),
            )],
            dispenseRequest=DispenseRequest(
                numberOfRepeatsAllowed=refills,
                quantity=Quantity(value=quantity, unit=quantity_unit, system="http://unitsofmeasure.org", code=unit_code),
                expectedSupplyDuration=Quantity(value=days_supply, unit="days", system="http://unitsofmeasure.org", code="d"),
            ),
        )
        self.config.medication_requests[med_id] = request
        return request.model_dump(by_alias=True)

    @tool
    def update_medication_status(self, medication_request_id: str, status: str) -> dict:
        """Change a MedicationRequest status enforcing the R4 MedicationRequestStatus machine.

        Args:
            medication_request_id: MedicationRequest to update.
            status: Target status: on-hold, active, completed, stopped, or cancelled.

        Returns:
            The updated MedicationRequest resource, or an OperationOutcome refusal.
        """
        request = self.config.medication_requests.get(medication_request_id)
        if request is None:
            return self._error("not-found", "MedicationRequest not found.")
        current = request.status
        allowed = {
            "active": ["on-hold", "completed", "stopped", "cancelled"],
            "on-hold": ["active"],
        }
        if status not in allowed.get(current, []):
            return self._error("invalid", "Illegal medication request status transition.")
        request.status = status
        return request.model_dump(by_alias=True)

    @tool
    def request_refill(self, medication_request_id: str) -> dict:
        """Create a refill MedicationRequest for an active prescription with refills remaining.

        Args:
            medication_request_id: Original active MedicationRequest to refill.

        Returns:
            The new refill MedicationRequest, or an OperationOutcome refusal.
        """
        original = self.config.medication_requests.get(medication_request_id)
        if original is None:
            return self._error("not-found", "MedicationRequest not found.")
        if original.status != "active":
            return self._error("conflict", "Prescription is not active; request a new prescription.")
        repeats = original.dispenseRequest.numberOfRepeatsAllowed if original.dispenseRequest else 0
        if repeats is None or repeats <= 0:
            return self._error("conflict", "No refills remain on this prescription.")
        new_id = self._next_id("medication_request_refill", "medreq-refill-", width=3)
        new_request = MedicationRequest(
            id=new_id,
            status="active",
            intent="order",
            medicationCodeableConcept=original.medicationCodeableConcept.model_copy(deep=True),
            subject=original.subject.model_copy(deep=True) if original.subject else None,
            encounter=original.encounter.model_copy(deep=True) if original.encounter else None,
            authoredOn=self.config.current_time,
            requester=original.requester.model_copy(deep=True) if original.requester else None,
            priorPrescription=Reference(reference=f"MedicationRequest/{medication_request_id}"),
            dosageInstruction=[d.model_copy(deep=True) for d in original.dosageInstruction],
            dispenseRequest=DispenseRequest(
                numberOfRepeatsAllowed=repeats - 1,
                quantity=original.dispenseRequest.quantity.model_copy(deep=True) if original.dispenseRequest.quantity else None,
                expectedSupplyDuration=original.dispenseRequest.expectedSupplyDuration.model_copy(deep=True) if original.dispenseRequest.expectedSupplyDuration else None,
            ),
        )
        self.config.medication_requests[new_id] = new_request
        return new_request.model_dump(by_alias=True)

    @tool
    def get_medication_request(self, medication_request_id: str) -> dict:
        """Read a MedicationRequest resource by logical id.

        Args:
            medication_request_id: Logical id of the MedicationRequest to read.

        Returns:
            The MedicationRequest resource, or an OperationOutcome refusal.
        """
        request = self.config.medication_requests.get(medication_request_id)
        if request is None:
            return self._error("not-found", "MedicationRequest not found.")
        return request.model_dump(by_alias=True)

    @tool
    def search_medication_requests(self, patient_id: str, status: Optional[str] = None) -> dict:
        """Search MedicationRequest resources by patient and optional status.

        Args:
            patient_id: Patient to filter by.
            status: MedicationRequest status filter.

        Returns:
            A Bundle searchset of matching MedicationRequest resources.
        """
        matches = []
        for request in self.config.medication_requests.values():
            if request.subject is None or request.subject.reference != f"Patient/{patient_id}":
                continue
            if status and request.status != status:
                continue
            matches.append(request)
        matches.sort(key=lambda r: r.id)
        return self._bundle("MedicationRequest", matches, 1000)

    @tool
    def add_allergy(self, patient_id: str, code: str, category: str = "medication", criticality: str = "high", type: str = "allergy", reaction: Optional[dict] = None) -> dict:
        """Add an AllergyIntolerance for a patient using a SNOMED allergy code.

        Args:
            patient_id: Patient with the allergy.
            code: SNOMED allergy code from the catalogue, e.g. 91936005.
            category: Allergy category, default medication.
            criticality: low, high, or unable-to-assess; default high.
            type: allergy or intolerance; default allergy.
            reaction: Optional reaction dict with manifestation and severity.

        Returns:
            The created AllergyIntolerance resource, or an OperationOutcome refusal.
        """
        if patient_id not in self.config.patients:
            return self._error("not-found", "Patient not found.")
        if code not in SNOMED_ALLERGY_CATALOG:
            return self._error("invalid", "Unknown allergy code.")
        all_id = self._next_id("allergy", "all-")
        reaction_list: List[Reaction] = []
        if reaction:
            manifestations = reaction.get("manifestation", [])
            reaction_list = [Reaction(
                manifestation=[CodeableConcept(**m) if isinstance(m, dict) else CodeableConcept(text=str(m)) for m in manifestations],
                severity=reaction.get("severity"),
                onset=reaction.get("onset"),
            )]
        allergy = AllergyIntolerance(
            id=all_id,
            clinicalStatus=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", code="active", display="Active")]),
            verificationStatus=CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/allergyintolerance-verification", code="confirmed", display="Confirmed")]),
            type=type,
            category=[category],
            criticality=criticality,
            code=CodeableConcept(coding=[Coding(system="http://snomed.info/sct", code=code, display=SNOMED_ALLERGY_CATALOG[code])]),
            patient=Reference(reference=f"Patient/{patient_id}"),
            recordedDate=self.config.current_time,
            recorder=Reference(reference="Practitioner/practitioner-1"),
            reaction=reaction_list,
        )
        self.config.allergies[all_id] = allergy
        return allergy.model_dump(by_alias=True)

    @tool
    def update_allergy_status(self, allergy_id: str, clinical_status: str) -> dict:
        """Change an AllergyIntolerance clinicalStatus.

        Args:
            allergy_id: AllergyIntolerance to update.
            clinical_status: Target clinical status: active, inactive, or resolved.

        Returns:
            The updated AllergyIntolerance resource, or an OperationOutcome refusal.
        """
        allergy = self.config.allergies.get(allergy_id)
        if allergy is None:
            return self._error("not-found", "AllergyIntolerance not found.")
        if clinical_status not in ("active", "inactive", "resolved"):
            return self._error("invalid", "Illegal allergy status.")
        allergy.clinicalStatus = CodeableConcept(coding=[Coding(system="http://terminology.hl7.org/CodeSystem/allergyintolerance-clinical", code=clinical_status, display=clinical_status)])
        return allergy.model_dump(by_alias=True)

    @tool
    def search_allergies(self, patient_id: str, clinical_status: Optional[str] = None) -> dict:
        """Search AllergyIntolerance resources by patient and optional clinical status.

        Args:
            patient_id: Patient to filter by.
            clinical_status: Optional clinical status filter.

        Returns:
            A Bundle searchset of matching AllergyIntolerance resources.
        """
        matches = []
        for allergy in self.config.allergies.values():
            if allergy.patient is None or allergy.patient.reference != f"Patient/{patient_id}":
                continue
            if clinical_status:
                code = allergy.clinicalStatus.coding[0].code if allergy.clinicalStatus and allergy.clinicalStatus.coding else None
                if code != clinical_status:
                    continue
            matches.append(allergy)
        matches.sort(key=lambda a: a.id)
        return self._bundle("AllergyIntolerance", matches, 1000)

    # -- Coverage tools -----------------------------------------------------

    @tool
    def get_coverage(self, coverage_id: str) -> dict:
        """Read a Coverage resource by logical id.

        Args:
            coverage_id: Logical id of the Coverage to read.

        Returns:
            The Coverage resource, or an OperationOutcome refusal.
        """
        coverage = self.config.coverages.get(coverage_id)
        if coverage is None:
            return self._error("not-found", "Coverage not found.")
        return coverage.model_dump(by_alias=True)

    @tool
    def search_coverage(self, patient_id: str) -> dict:
        """Search Coverage resources by beneficiary patient.

        Args:
            patient_id: Patient to filter by beneficiary.

        Returns:
            A Bundle searchset of matching Coverage resources.
        """
        matches = []
        for coverage in self.config.coverages.values():
            if coverage.beneficiary is None or coverage.beneficiary.reference != f"Patient/{patient_id}":
                continue
            matches.append(coverage)
        matches.sort(key=lambda c: c.id)
        return self._bundle("Coverage", matches, 1000)

    # -- Portal tools -------------------------------------------------------

    @tool
    def send_message(self, patient_id: str, category: str = "general", content: Optional[str] = None, recipient_id: Optional[str] = None) -> dict:
        """Send a Communication from the patient to an optional practitioner.

        Args:
            patient_id: Sending patient.
            category: Portal message category: appointment-reminder, test-results, or general.
            content: Message body; must be non-empty.
            recipient_id: Optional Practitioner recipient.

        Returns:
            The created Communication resource, or an OperationOutcome refusal.
        """
        if patient_id not in self.config.patients:
            return self._error("not-found", "Patient not found.")
        if recipient_id is not None and recipient_id not in self.config.practitioners:
            return self._error("not-found", "Practitioner not found.")
        if content is None or not content.strip():
            return self._error("invalid", "Message content cannot be empty.")
        com_id = self._next_id("communication", "com-")
        communication = Communication(
            id=com_id,
            status="completed",
            category=[CodeableConcept(coding=[Coding(system="http://example.org/portal-message-category", code=category, display=category)])],
            subject=Reference(reference=f"Patient/{patient_id}"),
            sent=self.config.current_time,
            sender=[Reference(reference=f"Patient/{patient_id}")],
            recipient=[Reference(reference=f"Practitioner/{recipient_id}", display=self._practitioner_display(recipient_id))] if recipient_id else [],
            payload=[CommunicationPayload(contentString=content)],
            read=False,
        )
        self.config.communications[com_id] = communication
        return communication.model_dump(by_alias=True)

    @tool
    def list_messages(self, patient_id: str, max_results: int = 20) -> dict:
        """List Communications sent by or to a portal patient, newest first.

        Args:
            patient_id: Portal patient whose messages are listed.
            max_results: Maximum entries in the returned Bundle.

        Returns:
            A Bundle searchset of matching Communication resources.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._error("not-found", "Patient not found.")
        if not patient.portal_user:
            return self._error("forbidden", "Portal messaging is only available for the portal user.")
        matches = []
        for communication in self.config.communications.values():
            involved = any(s.reference == f"Patient/{patient_id}" for s in communication.sender) or any(
                r.reference == f"Patient/{patient_id}" for r in communication.recipient
            )
            if involved:
                matches.append(communication)
        matches.sort(key=lambda c: self._dt(c.sent or ""), reverse=True)
        return self._bundle("Communication", matches, max_results)

    @tool
    def mark_message_read(self, communication_id: str, read: bool) -> dict:
        """Set the portal read flag on a Communication.

        Args:
            communication_id: Communication whose read flag is updated.
            read: Target read flag value.

        Returns:
            The updated Communication resource, or an OperationOutcome refusal.
        """
        communication = self.config.communications.get(communication_id)
        if communication is None:
            return self._error("not-found", "Communication not found.")
        communication.read = read
        return communication.model_dump(by_alias=True)

    @tool
    def get_portal_dashboard(self, patient_id: str) -> dict:
        """Compose the portal dashboard for the seeded portal patient Amy Shaw.

        Args:
            patient_id: Portal patient id; only pat-amy-shaw is permitted.

        Returns:
            A PortalDashboard read-model, or an OperationOutcome refusal.
        """
        patient = self.config.patients.get(patient_id)
        if patient is None:
            return self._error("not-found", "Patient not found.")
        if not patient.portal_user:
            return self._error("forbidden", "Portal dashboard is only available for the portal user.")
        now = self._dt(self.config.current_time)

        upcoming = []
        for appointment in self.config.appointments.values():
            if appointment.subject is None or appointment.subject.reference != f"Patient/{patient_id}":
                continue
            if appointment.status not in ("booked", "arrived"):
                continue
            if appointment.start is None or self._dt(appointment.start) < now:
                continue
            upcoming.append(appointment)
        upcoming.sort(key=lambda a: a.start or "")
        upcoming_dash: List[DashboardAppointment] = []
        for appointment in upcoming:
            practitioner = None
            location = None
            for participant in appointment.participant:
                if any(c.code == "ATND" for t in participant.type for c in t.coding):
                    practitioner = self._practitioner_display(self._ref_tail(participant.actor))
                if participant.actor and participant.actor.reference and participant.actor.reference.startswith("Location/"):
                    location = self._location_display(self._ref_tail(participant.actor))
            upcoming_dash.append(DashboardAppointment(
                id=appointment.id,
                status=appointment.status,
                start=appointment.start or "",
                end=appointment.end or "",
                practitioner=practitioner,
                location=location,
            ))

        active_meds: List[DashboardMedication] = []
        for request in self.config.medication_requests.values():
            if request.subject is None or request.subject.reference != f"Patient/{patient_id}":
                continue
            if request.status != "active":
                continue
            med_name = ""
            rxnorm = ""
            if request.medicationCodeableConcept:
                if request.medicationCodeableConcept.coding:
                    med_name = request.medicationCodeableConcept.coding[0].display or ""
                    rxnorm = request.medicationCodeableConcept.coding[0].code or ""
                else:
                    med_name = request.medicationCodeableConcept.text or ""
            dosage = request.dosageInstruction[0].text if request.dosageInstruction else None
            refills = request.dispenseRequest.numberOfRepeatsAllowed if request.dispenseRequest else None
            active_meds.append(DashboardMedication(
                id=request.id,
                medication=med_name,
                rxnorm=rxnorm,
                dosage=dosage,
                refills_remaining=refills,
            ))
        active_meds.sort(key=lambda x: x.id)

        pending: List[DashboardLabOrder] = []
        for service_request in self.config.service_requests.values():
            if service_request.subject is None or service_request.subject.reference != f"Patient/{patient_id}":
                continue
            if service_request.status != "active":
                continue
            code = ""
            display = ""
            if service_request.code and service_request.code.coding:
                code = service_request.code.coding[0].code or ""
                display = service_request.code.coding[0].display or ""
            ordered = (service_request.authoredOn or "")[:10]
            pending.append(DashboardLabOrder(
                id=service_request.id,
                code=code,
                display=display,
                status=service_request.status,
                ordered=ordered,
            ))
        pending.sort(key=lambda x: x.id)

        results: List[DashboardResult] = []
        for report in self.config.diagnostic_reports.values():
            if report.subject is None or report.subject.reference != f"Patient/{patient_id}":
                continue
            if report.status != "final":
                continue
            code = ""
            display = ""
            if report.code and report.code.coding:
                code = report.code.coding[0].code or ""
                display = report.code.coding[0].display or ""
            results.append(DashboardResult(
                id=report.id,
                code=code,
                display=display,
                status=report.status,
                issued=report.issued,
                result_count=len(report.result),
                conclusion=report.conclusion,
            ))
        results.sort(key=lambda x: self._dt(x.issued or ""), reverse=True)

        allergies: List[DashboardAllergy] = []
        for allergy in self.config.allergies.values():
            if allergy.patient is None or allergy.patient.reference != f"Patient/{patient_id}":
                continue
            if allergy.clinicalStatus and allergy.clinicalStatus.coding and allergy.clinicalStatus.coding[0].code != "active":
                continue
            code = ""
            display = ""
            if allergy.code and allergy.code.coding:
                code = allergy.code.coding[0].code or ""
                display = allergy.code.coding[0].display or ""
            allergies.append(DashboardAllergy(id=allergy.id, code=code, display=display, criticality=allergy.criticality))
        allergies.sort(key=lambda x: x.id)

        coverage = None
        coverage_candidates = []
        for cov in self.config.coverages.values():
            if cov.beneficiary is None or cov.beneficiary.reference != f"Patient/{patient_id}":
                continue
            if cov.status != "active":
                continue
            coverage_candidates.append(cov)
        coverage_candidates.sort(key=lambda c: c.id)
        if coverage_candidates:
            cov = coverage_candidates[0]
            plan = None
            for cls in cov.class_:
                if cls.type and cls.type.coding and cls.type.coding[0].code == "plan":
                    plan = cls.name
                    break
            if plan is None and cov.class_:
                plan = cov.class_[0].name
            coverage = DashboardCoverage(id=cov.id, status=cov.status, period=cov.period, plan=plan)

        unread: List[DashboardMessage] = []
        for communication in self.config.communications.values():
            if not any(r.reference == f"Patient/{patient_id}" for r in communication.recipient):
                continue
            if communication.read:
                continue
            cat = communication.category[0].coding[0].code if communication.category and communication.category[0].coding else None
            content = communication.payload[0].contentString if communication.payload else None
            unread.append(DashboardMessage(id=communication.id, category=cat, sent=communication.sent, content=content))
        unread.sort(key=lambda x: self._dt(x.sent or ""), reverse=True)

        refill_requests: List[DashboardRefill] = []
        for request in self.config.medication_requests.values():
            if request.subject is None or request.subject.reference != f"Patient/{patient_id}":
                continue
            if request.priorPrescription is None:
                continue
            med_name = ""
            if request.medicationCodeableConcept:
                if request.medicationCodeableConcept.coding:
                    med_name = request.medicationCodeableConcept.coding[0].display or ""
                else:
                    med_name = request.medicationCodeableConcept.text or ""
            refills = request.dispenseRequest.numberOfRepeatsAllowed if request.dispenseRequest else None
            refill_requests.append(DashboardRefill(
                id=request.id,
                medication=med_name,
                status=request.status,
                prior_prescription=self._ref_tail(request.priorPrescription),
                refills_remaining=refills,
            ))
        refill_requests.sort(key=lambda x: x.id)

        dashboard = PortalDashboard(
            patient=DashboardPatient(
                id=patient.id,
                display=self._patient_display(patient_id),
                birthDate=patient.birthDate,
                gender=patient.gender,
            ),
            upcoming_appointments=upcoming_dash,
            active_medications=active_meds,
            pending_lab_orders=pending,
            recent_results=results,
            allergies=allergies,
            coverage=coverage,
            unread_messages=unread,
            refill_requests=refill_requests,
        )
        return dashboard.model_dump()

    # -- Simulated clock ----------------------------------------------------

    @tool
    def advance_time(self, days: int = 0, hours: int = 0) -> dict:
        """Advance the simulated clinic clock by whole days and hours.

        Args:
            days: Number of whole days to advance (>= 0).
            hours: Number of hours to advance (>= 0).

        Returns:
            Dictionary with the new current time.
        """
        if days < 0 or hours < 0:
            return self._error("invalid", "Cannot advance time backwards.")
        new_dt = self._dt(self.config.current_time) + timedelta(days=days, hours=hours)
        self.config.current_time = self._fmt(new_dt)
        self._finalize_lab_results()
        return {"current_time": self.config.current_time}


TOOL_CLASS = FernwoodPatientPortal
