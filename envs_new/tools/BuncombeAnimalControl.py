"""Buncombe County Animal Control field-and-quarantine console.

BlueRidgeAnimalAlliance member: BCAC owns stray/surrender/seized impounds, bite
(rabies-exposure) incidents, 10-day confinement orders, owner reclaims and rabies
test submissions. It exports versioned impound and rabies test-order wires and
imports versioned rabies laboratory results from Mountain Public Health Laboratory.
"""

import math
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

NY = ZoneInfo("America/New_York")

SITES = ("BCAC-HQ", "BRAS-MAIN", "FBVC-CLINIC", "MPHL-LAB")
SPECIES = ("DOG", "CAT", "OTHER", "BAT")
SEXES = ("MALE", "FEMALE", "UNKNOWN")
INTAKE_REASONS = ("STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER")
HOLD_TYPES = ("STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED")
PRIORITIES = ("ROUTINE", "PRIORITY")
RECORD_STATUSES = ("ACTIVE", "VOID")
RABIES_RESULTS = ("NEGATIVE", "POSITIVE", "UNSATISFACTORY")
VACCINATION_STATUSES = ("CURRENT", "EXPIRED", "NONE", "UNKNOWN")
CONFINEMENT_LOCATIONS = ("OWNER_PROPERTY", "BCAC_HQ", "VETERINARY_FACILITY")
REPORTING_SOURCES = ("VICTIM", "OWNER", "PHYSICIAN", "HOSPITAL", "LAW_ENFORCEMENT", "OTHER")
OWNER_SEARCH_STATUSES = ("PENDING", "IDENTIFIED", "NOT_FOUND", "NOT_APPLICABLE")
BODY_SITES = ("HEAD_NECK", "OTHER")
LIFE_STATUSES = ("ALIVE", "DECEASED")
CUSTODY_STATUSES = ("BCAC_CUSTODY", "RECLAIMED", "DECEASED")
INCIDENT_STATUSES = ("OPEN", "CLOSED_NO_RABIES", "CLOSED_RABIES_CONFIRMED", "UNRESOLVED", "VOID")
QUARANTINE_STATUSES = ("ACTIVE", "RELEASED", "ILL_OR_DIED", "TESTED", "VOID")

HANDLING_FEE = Decimal("25.00")
RABIES_NONCOMPLIANCE_FEE = Decimal("100.00")
VACCINATION_FEE = Decimal("5.00")

IMPOUND_WIRE_FIELDS = (
    "impound_id",
    "version",
    "animal_id",
    "species",
    "sex",
    "breed",
    "color",
    "weight_lb",
    "age_weeks",
    "microchip_id",
    "intake_reason",
    "hold_type",
    "intake_location",
    "intake_at",
    "held_until",
    "status",
)
TEST_ORDER_WIRE_FIELDS = (
    "test_order_id",
    "version",
    "incident_id",
    "animal_id",
    "species",
    "specimen_type",
    "collected_at",
    "submitted_by",
    "priority",
    "status",
)
TEST_RESULT_WIRE_FIELDS = (
    "test_result_id",
    "version",
    "test_order_id",
    "test_order_version",
    "animal_id",
    "result",
    "completed_at",
    "status",
)

SpeciesCode = Literal["DOG", "CAT", "OTHER", "BAT"]
SexCode = Literal["MALE", "FEMALE", "UNKNOWN"]
IntakeReasonCode = Literal["STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER"]
HoldTypeCode = Literal["STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED"]
PriorityCode = Literal["ROUTINE", "PRIORITY"]
RecordStatusCode = Literal["ACTIVE", "VOID"]
RabiesResultCode = Literal["NEGATIVE", "POSITIVE", "UNSATISFACTORY"]
VaccinationStatusCode = Literal["CURRENT", "EXPIRED", "NONE", "UNKNOWN"]
ConfinementLocationCode = Literal["OWNER_PROPERTY", "BCAC_HQ", "VETERINARY_FACILITY"]
ReportingSourceCode = Literal["VICTIM", "OWNER", "PHYSICIAN", "HOSPITAL", "LAW_ENFORCEMENT", "OTHER"]
OwnerSearchStatusCode = Literal["PENDING", "IDENTIFIED", "NOT_FOUND", "NOT_APPLICABLE"]
BodySiteCode = Literal["HEAD_NECK", "OTHER"]
LifeStatusCode = Literal["ALIVE", "DECEASED"]
CustodyStatusCode = Literal["BCAC_CUSTODY", "RECLAIMED", "DECEASED"]
IncidentStatusCode = Literal["OPEN", "CLOSED_NO_RABIES", "CLOSED_RABIES_CONFIRMED", "UNRESOLVED", "VOID"]
QuarantineStatusCode = Literal["ACTIVE", "RELEASED", "ILL_OR_DIED", "TESTED", "VOID"]
SpecimenTypeCode = Literal["BRAIN"]
SubmittedByCode = Literal["BCAC"]


class _Refusal(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


def _text(value, field: str, upper: bool = False, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a string", field)
    txt = value.strip()
    if not txt and not allow_empty:
        raise _Refusal("VALIDATION_ERROR", f"{field} must not be empty", field)
    return txt.upper() if upper else txt


def _enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        listed = ", ".join(allowed)
        raise _Refusal("VALIDATION_ERROR", f"{field} must be one of {listed}", field)
    return value


def _number(value, field: str, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a number", field)
    num = float(value)
    if not math.isfinite(num):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a finite number", field)
    if positive and num <= 0:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be greater than zero", field)
    return num


def _integer(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be at least {minimum}", field)
    return value


def _boolean(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be true or false", field)
    return value


def _microchip(value) -> str:
    txt = _text(value, "microchip_id")
    if txt.upper() == "NONE":
        return "NONE"
    if not txt.isdigit():
        raise _Refusal("VALIDATION_ERROR", "microchip_id must be microchip digits or the literal NONE", "microchip_id")
    return txt


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an ISO 8601 UTC timestamp string", field)
    txt = value.strip()
    if txt.endswith("Z") or txt.endswith("z"):
        txt = txt[:-1] + "+00:00"
    parsed = None
    try:
        parsed = datetime.fromisoformat(txt)
    except ValueError:
        parsed = None
    if parsed is None or parsed.tzinfo is None:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} must be an ISO 8601 timestamp with a UTC offset such as 2026-06-15T13:30:00Z",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _calendar_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD calendar date", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD calendar date", field)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date(moment: datetime) -> date:
    return moment.astimezone(NY).date()


def _wire(record: BaseModel, fields) -> dict:
    dumped = record.model_dump()
    return {name: dumped[name] for name in fields}


def _filter_value(value):
    if value is None:
        return None
    if isinstance(value, str):
        txt = value.strip()
        if not txt or txt.lower() == "null":
            return None
        return txt
    return str(value)


class Animal(BaseModel):
    """BCAC-local animal identity and physical attributes used on both wires."""

    animal_id: str = Field(..., description="BCAC business identifier ANI-2026-####.")
    species: SpeciesCode = Field(..., description="DOG, CAT, OTHER or BAT.")
    sex: SexCode = Field(..., description="MALE, FEMALE or UNKNOWN.")
    breed: str = Field(..., description="Free-text uppercase breed label.")
    color: str = Field(..., description="Free-text uppercase color label.")
    weight_lb: float = Field(..., gt=0, description="Decimal pounds.")
    age_weeks: int = Field(..., ge=0, description="Age in whole weeks.")
    microchip_id: str = Field(..., description="Microchip digits, or NONE when absent.")
    life_status: LifeStatusCode = Field("ALIVE", description="ALIVE or DECEASED.")
    died_at: str = Field("NONE", description="ISO 8601 UTC death time when DECEASED, otherwise NONE.")
    specimen_collected_at: str = Field(
        "NONE", description="ISO 8601 UTC time of the latest brain specimen collection, otherwise NONE."
    )
    custody_status: CustodyStatusCode = Field(
        "BCAC_CUSTODY", description="BCAC_CUSTODY, RECLAIMED or DECEASED."
    )


class ImpoundRecord(BaseModel):
    """One version of the BCAC impound wire exported to BlueRidgeShelter."""

    impound_id: str = Field(..., description="Business identifier IMP-2026-####.")
    version: int = Field(..., ge=1, description="Integer starting at 1; the highest version is current.")
    animal_id: str = Field(..., description="Animal copied from the BCAC Animal record.")
    species: SpeciesCode = Field(..., description="Species code copied from the Animal record.")
    sex: SexCode = Field(..., description="Sex code copied from the Animal record.")
    breed: str = Field(..., description="Uppercase breed label copied from the Animal record.")
    color: str = Field(..., description="Uppercase color label copied from the Animal record.")
    weight_lb: float = Field(..., gt=0, description="Decimal pounds copied from the Animal record.")
    age_weeks: int = Field(..., ge=0, description="Whole weeks copied from the Animal record.")
    microchip_id: str = Field(..., description="Microchip digits or NONE copied from the Animal record.")
    intake_reason: IntakeReasonCode = Field(..., description="STRAY, OWNER_SURRENDER, SEIZED or TRANSFER.")
    hold_type: HoldTypeCode = Field(..., description="STRAY_HOLD, BITE_QUARANTINE, OWNER_SURRENDER or SEIZED.")
    intake_location: str = Field(..., description="Shared site identifier, normally BCAC-HQ.")
    intake_at: str = Field(..., description="ISO 8601 UTC impound event time.")
    held_until: str = Field(..., description="America/New_York calendar date YYYY-MM-DD through which the hold runs.")
    status: RecordStatusCode = Field(..., description="ACTIVE or VOID record validity.")
    exported_versions: List[int] = Field(
        default_factory=list, description="Local list of versions already emitted through export_impound_record."
    )


class BiteIncident(BaseModel):
    """BCAC-local rabies-exposure report driving quarantine, testing and resolution."""

    incident_id: str = Field(..., description="Business identifier BITE-2026-####.")
    animal_id: str = Field(..., description="BCAC Animal involved in the exposure.")
    bite_at: str = Field(..., description="ISO 8601 UTC bite/exposure event time.")
    bite_body_site: BodySiteCode = Field(..., description="HEAD_NECK or OTHER.")
    incident_address: str = Field(..., description="Free-text incident address in Buncombe County.")
    reporting_source: ReportingSourceCode = Field(
        ..., description="VICTIM, OWNER, PHYSICIAN, HOSPITAL, LAW_ENFORCEMENT or OTHER."
    )
    owner_party_id: str = Field(..., description="Local owner identifier entered from the report, or UNKNOWN.")
    owner_name: str = Field(..., description="Owner display name, or UNKNOWN.")
    animal_vaccination_status: VaccinationStatusCode = Field(
        ..., description="CURRENT, EXPIRED, NONE or UNKNOWN."
    )
    owner_search_status: OwnerSearchStatusCode = Field(
        ..., description="PENDING, IDENTIFIED, NOT_FOUND or NOT_APPLICABLE."
    )
    owner_search_deadline_at: str = Field(
        ..., description="ISO 8601 UTC owner-identification cut-off when applicable, otherwise NONE."
    )
    status: IncidentStatusCode = Field(
        ...,
        description="OPEN, CLOSED_NO_RABIES, CLOSED_RABIES_CONFIRMED, UNRESOLVED or VOID.",
    )


class QuarantineOrder(BaseModel):
    """BCAC-owned 10-day bite-confinement order."""

    quarantine_id: str = Field(..., description="Business identifier QRN-2026-####.")
    incident_id: str = Field(..., description="Bite incident being confined for.")
    animal_id: str = Field(..., description="Animal under confinement.")
    owner_party_id: str = Field(..., description="Identified owner at order placement.")
    confinement_location: ConfinementLocationCode = Field(
        ..., description="OWNER_PROPERTY, BCAC_HQ or VETERINARY_FACILITY."
    )
    start_date: str = Field(..., description="America/New_York calendar date of the bite.")
    end_date: str = Field(..., description="start_date plus 10 calendar days in America/New_York.")
    status: QuarantineStatusCode = Field(..., description="ACTIVE, RELEASED, ILL_OR_DIED, TESTED or VOID.")
    seizure_at_owner_expense: bool = Field(
        False, description="True after an owner refusal is escalated to BCAC_HQ seizure at owner expense."
    )
    release_observed_well: bool = Field(
        False, description="True only when release is backed by an observed-well observation."
    )
    released_at: str = Field("NONE", description="ISO 8601 UTC release time, otherwise NONE.")


class RabiesTestOrder(BaseModel):
    """One version of the BCAC rabies test-order wire exported to MPHL."""

    test_order_id: str = Field(..., description="Business identifier RTO-2026-####.")
    version: int = Field(..., ge=1, description="Integer starting at 1; the highest version is current.")
    incident_id: str = Field(..., description="Bite incident authorizing the submission.")
    animal_id: str = Field(..., description="Animal whose brain specimen is submitted.")
    species: SpeciesCode = Field(..., description="Species code copied from the Animal record.")
    specimen_type: SpecimenTypeCode = Field(..., description="Specimen code, always BRAIN.")
    collected_at: str = Field(..., description="ISO 8601 UTC specimen collection time.")
    submitted_by: SubmittedByCode = Field(..., description="Submitting institution, always BCAC.")
    priority: PriorityCode = Field(..., description="ROUTINE or PRIORITY.")
    status: RecordStatusCode = Field(..., description="ACTIVE or VOID record validity.")
    exported_versions: List[int] = Field(
        default_factory=list, description="Local list of versions emitted through export_rabies_test_order."
    )


class RabiesTestResult(BaseModel):
    """Imported MPHL rabies result retained verbatim."""

    test_result_id: str = Field(..., description="MPHL business identifier RTR-2026-####.")
    version: int = Field(..., ge=1, description="Integer starting at 1; the highest version is current.")
    test_order_id: str = Field(..., description="Rabies test-order business identifier named by the result.")
    test_order_version: int = Field(..., ge=1, description="Exact test-order version authorized by this result.")
    animal_id: str = Field(..., description="Animal identifier supplied by MPHL.")
    result: RabiesResultCode = Field(..., description="NEGATIVE, POSITIVE or UNSATISFACTORY.")
    completed_at: str = Field(..., description="ISO 8601 UTC laboratory completion time.")
    status: RecordStatusCode = Field(..., description="ACTIVE or VOID record validity.")
    received_at: str = Field(..., description="ISO 8601 UTC local import time; local audit field.")


class ReclaimRecord(BaseModel):
    """BCAC owner-reclaim release that ends BCAC custody."""

    reclaim_id: str = Field(..., description="Business identifier RCL-2026-####.")
    impound_id: str = Field(..., description="Impound record being released.")
    owner_party_id: str = Field(..., description="Identified owner receiving the animal.")
    owner_name: str = Field(..., description="Owner display name.")
    proof_of_ownership: str = Field(..., description="Uppercase evidence label such as MICROCHIP_MATCH.")
    rabies_vaccination_status: VaccinationStatusCode = Field(
        ..., description="CURRENT, EXPIRED, NONE or UNKNOWN at reclaim."
    )
    vaccination_administered: bool = Field(
        ..., description="True when rabies vaccination was administered at reclaim."
    )
    fee_amount: float = Field(..., ge=0, description="USD amount computed from the local schedule, rounded half-up.")
    released_at: str = Field(..., description="ISO 8601 UTC release time.")


def _opening_animals() -> Dict[str, Animal]:
    dog = Animal(
        animal_id="ANI-2026-0188",
        species="DOG",
        sex="FEMALE",
        breed="MIXED",
        color="BROWN_WHITE",
        weight_lb=38.5,
        age_weeks=104,
        microchip_id="NONE",
    )
    bat = Animal(
        animal_id="ANI-2026-0180",
        species="BAT",
        sex="UNKNOWN",
        breed="UNKNOWN",
        color="UNKNOWN",
        weight_lb=0.03,
        age_weeks=52,
        microchip_id="NONE",
        life_status="DECEASED",
        died_at="2026-06-15T10:00:00Z",
        specimen_collected_at="2026-06-15T12:30:00Z",
        custody_status="DECEASED",
    )
    return {dog.animal_id: dog, bat.animal_id: bat}


def _opening_impounds() -> Dict[str, List[ImpoundRecord]]:
    record = ImpoundRecord(
        impound_id="IMP-2026-0041",
        version=1,
        animal_id="ANI-2026-0188",
        species="DOG",
        sex="FEMALE",
        breed="MIXED",
        color="BROWN_WHITE",
        weight_lb=38.5,
        age_weeks=104,
        microchip_id="NONE",
        intake_reason="STRAY",
        hold_type="STRAY_HOLD",
        intake_location="BCAC-HQ",
        intake_at="2026-06-15T12:10:00Z",
        held_until="2026-06-22",
        status="ACTIVE",
        exported_versions=[1],
    )
    return {record.impound_id: [record]}


def _opening_incidents() -> Dict[str, BiteIncident]:
    incident = BiteIncident(
        incident_id="BITE-2026-0021",
        animal_id="ANI-2026-0180",
        bite_at="2026-06-14T22:15:00Z",
        bite_body_site="OTHER",
        incident_address="ASHEVILLE, NC",
        reporting_source="LAW_ENFORCEMENT",
        owner_party_id="UNKNOWN",
        owner_name="UNKNOWN",
        animal_vaccination_status="UNKNOWN",
        owner_search_status="NOT_APPLICABLE",
        owner_search_deadline_at="NONE",
        status="OPEN",
    )
    return {incident.incident_id: incident}


def _opening_test_orders() -> Dict[str, List[RabiesTestOrder]]:
    order = RabiesTestOrder(
        test_order_id="RTO-2026-0005",
        version=1,
        incident_id="BITE-2026-0021",
        animal_id="ANI-2026-0180",
        species="BAT",
        specimen_type="BRAIN",
        collected_at="2026-06-15T12:30:00Z",
        submitted_by="BCAC",
        priority="PRIORITY",
        status="ACTIVE",
        exported_versions=[1],
    )
    return {order.test_order_id: [order]}


class BuncombeAnimalControlState(BaseModel):
    """Complete BCAC console state."""

    current_time: str = Field(
        "2026-06-15T13:00:00+00:00", description="Console clock, ISO 8601 UTC; the runtime advances it."
    )
    animals: Dict[str, Animal] = Field(default_factory=_opening_animals, description="BCAC Animal records by animal_id.")
    impound_records: Dict[str, List[ImpoundRecord]] = Field(
        default_factory=_opening_impounds, description="Impound version history by impound_id."
    )
    bite_incidents: Dict[str, BiteIncident] = Field(
        default_factory=_opening_incidents, description="Bite incidents by incident_id."
    )
    quarantine_orders: Dict[str, QuarantineOrder] = Field(
        default_factory=dict, description="Confinement orders by quarantine_id."
    )
    rabies_test_orders: Dict[str, List[RabiesTestOrder]] = Field(
        default_factory=_opening_test_orders, description="Rabies test-order version history by test_order_id."
    )
    rabies_test_results: Dict[str, List[RabiesTestResult]] = Field(
        default_factory=dict, description="Imported MPHL result version history by test_result_id."
    )
    reclaims: Dict[str, ReclaimRecord] = Field(default_factory=dict, description="Owner reclaims by reclaim_id.")
    animal_seq: int = Field(188, ge=0, description="Last issued ANI-2026-#### number.")
    impound_seq: int = Field(41, ge=0, description="Last issued IMP-2026-#### number.")
    incident_seq: int = Field(21, ge=0, description="Last issued BITE-2026-#### number.")
    quarantine_seq: int = Field(0, ge=0, description="Last issued QRN-2026-#### number.")
    test_order_seq: int = Field(5, ge=0, description="Last issued RTO-2026-#### number.")
    reclaim_seq: int = Field(0, ge=0, description="Last issued RCL-2026-#### number.")


DATABASE_SCHEMA = [
    Animal,
    ImpoundRecord,
    BiteIncident,
    QuarantineOrder,
    RabiesTestOrder,
    RabiesTestResult,
    ReclaimRecord,
    BuncombeAnimalControlState,
]


AUTHORING_POLICY = {
    "seed": [
        "/animals",
        "/impound_records",
        "/bite_incidents",
        "/quarantine_orders",
        "/rabies_test_orders",
        "/rabies_test_results",
        "/reclaims",
        "/animal_seq",
        "/impound_seq",
        "/incident_seq",
        "/quarantine_seq",
        "/test_order_seq",
        "/reclaim_seq",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/animals/*/animal_id",
        "/bite_incidents/*/incident_id",
        "/quarantine_orders/*/quarantine_id",
        "/reclaims/*/reclaim_id",
    ],
    "collections": {
        "/animals": {"key": "animal_id", "counter": "/animal_seq", "counter_prefix": "ANI-2026-"},
        "/bite_incidents": {"key": "incident_id", "counter": "/incident_seq", "counter_prefix": "BITE-2026-"},
        "/quarantine_orders": {
            "key": "quarantine_id",
            "counter": "/quarantine_seq",
            "counter_prefix": "QRN-2026-",
        },
        "/reclaims": {"key": "reclaim_id", "counter": "/reclaim_seq", "counter_prefix": "RCL-2026-"},
    },
}


def _g(record, key):
    if isinstance(record, dict):
        return record.get(key)
    return getattr(record, key, None)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check BCAC domain links and copied identity values for authored state.

    Args:
        before: State dict before the authoring edit.
        after: Candidate state dict after the authoring edit.
        mode: 'seed' or 'advance'.

    Returns:
        None. Raises ValueError naming the offending record, field and accepted values.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")

    animals = after.get("animals") or {}
    impounds = after.get("impound_records") or {}
    incidents = after.get("bite_incidents") or {}
    quarantines = after.get("quarantine_orders") or {}
    test_orders = after.get("rabies_test_orders") or {}
    test_results = after.get("rabies_test_results") or {}
    reclaims = after.get("reclaims") or {}

    for animal_id, animal in animals.items():
        if _g(animal, "animal_id") != animal_id:
            raise ValueError(
                f"animal {animal_id} field animal_id is {_g(animal, 'animal_id')!r}; the key must equal the animal_id"
            )
        if _g(animal, "life_status") == "DECEASED" and _g(animal, "custody_status") != "DECEASED":
            raise ValueError(
                f"animal {animal_id} field custody_status is {_g(animal, 'custody_status')!r} while life_status is "
                f"'DECEASED'; accepted value: 'DECEASED'"
            )

    for impound_id, versions in impounds.items():
        rows = list(versions or [])
        if not rows:
            raise ValueError(f"impound {impound_id} has no versions; a versioned impound needs at least version 1")
        animal_ids = sorted({_g(row, "animal_id") for row in rows})
        if len(animal_ids) != 1:
            raise ValueError(
                f"impound {impound_id} field animal_id varies across versions {animal_ids}; animal_id is immutable, "
                f"so VOID the current version and issue a fresh impound_id"
            )
        animal_id = animal_ids[0]
        animal = animals.get(animal_id)
        if animal is None:
            raise ValueError(
                f"impound {impound_id} field animal_id references animal {animal_id}, which does not exist in the "
                f"candidate state; seed the Animal record first"
            )
        current = max(rows, key=lambda row: _g(row, "version"))
        for field in ("species", "sex", "breed", "color", "weight_lb", "age_weeks", "microchip_id"):
            want = _g(animal, field)
            got = _g(current, field)
            if field == "weight_lb":
                same = want is not None and got is not None and abs(float(want) - float(got)) < 1e-9
            else:
                same = want == got
            if not same:
                raise ValueError(
                    f"impound {impound_id} v{_g(current, 'version')} field {field} is {got!r} but animal {animal_id} "
                    f"field {field} is {want!r}; the current version copies the Animal attributes"
                )

    for incident_id, incident in incidents.items():
        animal_id = _g(incident, "animal_id")
        if animal_id not in animals:
            raise ValueError(
                f"bite incident {incident_id} field animal_id references animal {animal_id}, which does not exist in "
                f"the candidate state"
            )

    for quarantine_id, order in quarantines.items():
        incident_id = _g(order, "incident_id")
        incident = incidents.get(incident_id)
        if incident is None:
            raise ValueError(
                f"quarantine order {quarantine_id} field incident_id references bite incident {incident_id}, which "
                f"does not exist in the candidate state"
            )
        if _g(order, "animal_id") != _g(incident, "animal_id"):
            raise ValueError(
                f"quarantine order {quarantine_id} field animal_id is {_g(order, 'animal_id')!r} but bite incident "
                f"{incident_id} field animal_id is {_g(incident, 'animal_id')!r}"
            )

    for order_id, versions in test_orders.items():
        for order in list(versions or []):
            incident_id = _g(order, "incident_id")
            incident = incidents.get(incident_id)
            if incident is None:
                raise ValueError(
                    f"rabies test order {order_id} v{_g(order, 'version')} field incident_id references bite incident "
                    f"{incident_id}, which does not exist in the candidate state"
                )
            animal_id = _g(order, "animal_id")
            if animal_id != _g(incident, "animal_id"):
                raise ValueError(
                    f"rabies test order {order_id} v{_g(order, 'version')} field animal_id is {animal_id!r} but bite "
                    f"incident {incident_id} field animal_id is {_g(incident, 'animal_id')!r}"
                )
            animal = animals.get(animal_id)
            if animal is None:
                raise ValueError(
                    f"rabies test order {order_id} v{_g(order, 'version')} field animal_id references animal "
                    f"{animal_id}, which does not exist in the candidate state"
                )
            if _g(order, "species") != _g(animal, "species"):
                raise ValueError(
                    f"rabies test order {order_id} v{_g(order, 'version')} field species is {_g(order, 'species')!r} "
                    f"but animal {animal_id} field species is {_g(animal, 'species')!r}"
                )

    for result_id, versions in test_results.items():
        for result in list(versions or []):
            order_id = _g(result, "test_order_id")
            order_version = _g(result, "test_order_version")
            known = [_g(order, "version") for order in list(test_orders.get(order_id) or [])]
            if order_version not in known:
                raise ValueError(
                    f"rabies test result {result_id} v{_g(result, 'version')} field test_order_id/test_order_version "
                    f"references rabies test order {order_id} v{order_version}, which does not exist in the candidate "
                    f"state; known versions: {sorted(v for v in known if v is not None)}"
                )

    seen_reclaims = {}
    for reclaim_id, reclaim in reclaims.items():
        impound_id = _g(reclaim, "impound_id")
        if impound_id not in impounds:
            raise ValueError(
                f"reclaim {reclaim_id} field impound_id references impound {impound_id}, which does not exist in the "
                f"candidate state"
            )
        if impound_id in seen_reclaims:
            raise ValueError(
                f"impound {impound_id} already has terminal reclaim {seen_reclaims[impound_id]}; a second reclaim "
                f"{reclaim_id} would release the animal twice"
            )
        seen_reclaims[impound_id] = reclaim_id
        status = _g(reclaim, "rabies_vaccination_status")
        expected = HANDLING_FEE
        if status != "CURRENT":
            expected += RABIES_NONCOMPLIANCE_FEE
        if _g(reclaim, "vaccination_administered"):
            expected += VACCINATION_FEE
        expected = expected.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        got = _g(reclaim, "fee_amount")
        if got is None or Decimal(str(got)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) != expected:
            raise ValueError(
                f"reclaim {reclaim_id} field fee_amount is {got!r}; the local schedule for "
                f"rabies_vaccination_status {status!r} and vaccination_administered "
                f"{_g(reclaim, 'vaccination_administered')!r} yields {expected}"
            )


class BuncombeAnimalControl:
    """Buncombe County Animal Control field-and-quarantine console."""

    def __init__(self, config: dict):
        self.config = BuncombeAnimalControlState(**config)

    # ------------------------------------------------------------------ helpers

    def _now(self) -> datetime:
        try:
            return _instant(self.config.current_time, "current_time")
        except _Refusal:
            return datetime(2026, 6, 15, 13, 0, tzinfo=timezone.utc)

    def _alloc(self, counter_field: str, prefix: str, taken) -> str:
        number = getattr(self.config, counter_field) + 1
        while True:
            candidate = f"{prefix}{number:04d}"
            if not taken(candidate):
                setattr(self.config, counter_field, number)
                return candidate
            number += 1

    def _impound_versions(self, impound_id: str) -> List[ImpoundRecord]:
        versions = self.config.impound_records.get(impound_id)
        if not versions:
            raise _Refusal(
                "NOT_FOUND",
                f"impound {impound_id} does not exist; use an impound_id returned by create_impound_record or "
                f"list_impound_records",
                "impound_id",
            )
        return versions

    def _current_impound(self, impound_id: str) -> ImpoundRecord:
        return max(self._impound_versions(impound_id), key=lambda row: row.version)

    def _current_order(self, test_order_id: str) -> RabiesTestOrder:
        versions = self.config.rabies_test_orders.get(test_order_id)
        if not versions:
            raise _Refusal(
                "NOT_FOUND",
                f"rabies test order {test_order_id} does not exist; use a test_order_id returned by "
                f"create_rabies_test_order or list_rabies_test_orders",
                "test_order_id",
            )
        return max(versions, key=lambda row: row.version)

    def _reclaim_for_impound(self, impound_id: str) -> Optional[ReclaimRecord]:
        matches = [rec for rec in self.config.reclaims.values() if rec.impound_id == impound_id]
        if not matches:
            return None
        return sorted(matches, key=lambda rec: rec.reclaim_id)[0]

    def _animal_copy_conflict(self, animal_id: str, exclude_impound_id: str, values: dict) -> Optional[str]:
        """Return a description of another impound version that disagrees with the candidate animal values."""
        for other_id in sorted(self.config.impound_records):
            if other_id == exclude_impound_id:
                continue
            versions = self.config.impound_records[other_id]
            if not versions:
                continue
            other = max(versions, key=lambda row: row.version)
            if other.animal_id != animal_id:
                continue
            for field in ("species", "sex", "breed", "color", "weight_lb", "age_weeks", "microchip_id"):
                mine = values.get(field)
                theirs = getattr(other, field)
                if field == "weight_lb":
                    if mine is None or theirs is None or abs(float(mine) - float(theirs)) > 1e-9:
                        return f"impound {other_id} v{other.version} field weight_lb is {theirs!r}"
                elif mine != theirs:
                    return f"impound {other_id} v{other.version} field {field} is {theirs!r}"
        return None

    def _quarantines_for(self, incident_id: Optional[str] = None, animal_id: Optional[str] = None,
                         statuses=None) -> List[QuarantineOrder]:
        found = []
        for order in sorted(self.config.quarantine_orders.values(), key=lambda row: row.quarantine_id):
            if incident_id is not None and order.incident_id != incident_id:
                continue
            if animal_id is not None and order.animal_id != animal_id:
                continue
            if statuses is not None and order.status not in statuses:
                continue
            found.append(order)
        return found

    def _orders_for(self, incident_id: Optional[str] = None, animal_id: Optional[str] = None) -> List[RabiesTestOrder]:
        found = []
        for order_id in sorted(self.config.rabies_test_orders):
            versions = self.config.rabies_test_orders[order_id]
            if not versions:
                continue
            current = max(versions, key=lambda row: row.version)
            if incident_id is not None and current.incident_id != incident_id:
                continue
            if animal_id is not None and current.animal_id != animal_id:
                continue
            found.append(current)
        return found

    def _authoritative_result(self, order: RabiesTestOrder) -> Optional[RabiesTestResult]:
        matches = []
        for result_id in sorted(self.config.rabies_test_results):
            versions = self.config.rabies_test_results[result_id]
            if not versions:
                continue
            top = max(versions, key=lambda row: row.version)
            if (
                top.test_order_id == order.test_order_id
                and top.test_order_version == order.version
                and top.status == "ACTIVE"
            ):
                matches.append(top)
        if not matches:
            return None
        matches.sort(key=lambda row: (_instant(row.completed_at, "completed_at"), row.test_result_id))
        return matches[-1]

    # -------------------------------------------------------------- animal tools

    @tool
    def create_animal(
        self,
        species: Literal["DOG", "CAT", "OTHER", "BAT"],
        sex: Literal["MALE", "FEMALE", "UNKNOWN"],
        breed: str,
        color: str,
        weight_lb: float,
        age_weeks: int,
        microchip_id: str,
    ) -> dict:
        """Create the BCAC Animal business record that impound, bite and rabies workflows reference.

        Args:
            species: DOG, CAT, OTHER or BAT.
            sex: MALE, FEMALE or UNKNOWN.
            breed: Free-text breed label; stored uppercase.
            color: Free-text color label; stored uppercase.
            weight_lb: Decimal pounds greater than zero.
            age_weeks: Whole weeks, zero or more.
            microchip_id: Microchip digits, or the literal NONE.

        Returns:
            The created Animal with animal_id, life_status ALIVE, died_at and specimen_collected_at NONE and
            custody_status BCAC_CUSTODY; otherwise an error envelope with no write.
        """
        try:
            code_species = _enum(species, "species", SPECIES)
            code_sex = _enum(sex, "sex", SEXES)
            label_breed = _text(breed, "breed", upper=True)
            label_color = _text(color, "color", upper=True)
            pounds = _number(weight_lb, "weight_lb", positive=True)
            weeks = _integer(age_weeks, "age_weeks", minimum=0)
            chip = _microchip(microchip_id)
            animal_id = self._alloc("animal_seq", "ANI-2026-", lambda cand: cand in self.config.animals)
            animal = Animal(
                animal_id=animal_id,
                species=code_species,
                sex=code_sex,
                breed=label_breed,
                color=label_color,
                weight_lb=pounds,
                age_weeks=weeks,
                microchip_id=chip,
            )
            self.config.animals[animal_id] = animal
            return animal.model_dump()
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_animal_death_and_specimen(
        self,
        animal_id: str,
        collected_at: str,
        died_at: Optional[str] = None,
    ) -> dict:
        """Record an animal's death and the latest brain specimen collection needed for a rabies test order.

        Preconditions: the animal must not be in RECLAIMED custody; a living animal requires died_at; collected_at
        may not be after current_time, may not precede the death, and a later specimen must be later than the
        previous one. One ACTIVE quarantine for the animal becomes ILL_OR_DIED.

        Args:
            animal_id: Animal identifier returned by create_animal.
            collected_at: ISO 8601 UTC brain specimen collection time.
            died_at: ISO 8601 UTC death time; required only when the animal is still ALIVE.

        Returns:
            The Animal with life_status DECEASED, the death and specimen times and custody_status DECEASED, or an
            error envelope with no write.
        """
        try:
            aid = _text(animal_id, "animal_id")
            animal = self.config.animals.get(aid)
            if animal is None:
                raise _Refusal("NOT_FOUND", f"animal {aid} does not exist; create it with create_animal first", "animal_id")
            if animal.custody_status == "RECLAIMED":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {aid} was released to its owner and is in RECLAIMED custody; a reclaimed animal cannot "
                    f"enter the rabies testing workflow",
                    "animal_id",
                )
            now = self._now()
            collected_dt = _instant(collected_at, "collected_at")
            if collected_dt > now:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"collected_at {collected_at} is after current_time {_iso(now)}",
                    "collected_at",
                )

            if animal.life_status == "ALIVE":
                if died_at is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"died_at is required because animal {aid} is ALIVE",
                        "died_at",
                    )
                died_dt = _instant(died_at, "died_at")
                if died_dt > now:
                    raise _Refusal("VALIDATION_ERROR", f"died_at {died_at} is after current_time {_iso(now)}", "died_at")
                for impound_id in sorted(self.config.impound_records):
                    versions = self.config.impound_records[impound_id]
                    if not versions:
                        continue
                    current = max(versions, key=lambda row: row.version)
                    if current.animal_id != aid:
                        continue
                    intake_dt = _instant(current.intake_at, "intake_at")
                    if died_dt < intake_dt:
                        raise _Refusal(
                            "CONFLICT",
                            f"died_at {died_at} precedes the impound intake_at {current.intake_at} of {impound_id}",
                            "died_at",
                        )
                for incident in self.config.bite_incidents.values():
                    if incident.animal_id != aid:
                        continue
                    bite_dt = _instant(incident.bite_at, "bite_at")
                    if died_dt < bite_dt:
                        raise _Refusal(
                            "CONFLICT",
                            f"died_at {died_at} precedes the bite_at {incident.bite_at} of incident "
                            f"{incident.incident_id}",
                            "died_at",
                        )
                effective_died = died_at.strip()
            else:
                if died_at is not None:
                    died_dt = _instant(died_at, "died_at")
                    if animal.died_at == "NONE" or died_dt != _instant(animal.died_at, "died_at"):
                        raise _Refusal(
                            "CONFLICT",
                            f"animal {aid} is already DECEASED at {animal.died_at}; died_at must be omitted so the "
                            f"existing death time is kept",
                            "died_at",
                        )
                effective_died = animal.died_at

            died_effective_dt = _instant(effective_died, "died_at")
            if collected_dt < died_effective_dt:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"collected_at {collected_at} precedes the death time {effective_died}",
                    "collected_at",
                )
            if animal.specimen_collected_at != "NONE":
                previous = _instant(animal.specimen_collected_at, "specimen_collected_at")
                if collected_dt <= previous:
                    raise _Refusal(
                        "CONFLICT",
                        f"collected_at {collected_at} must be later than the existing specimen collection "
                        f"{animal.specimen_collected_at}",
                        "collected_at",
                    )

            animal.life_status = "DECEASED"
            animal.died_at = effective_died
            animal.specimen_collected_at = collected_at.strip()
            animal.custody_status = "DECEASED"

            active = self._quarantines_for(animal_id=aid, statuses=("ACTIVE",))
            if len(active) == 1:
                active[0].status = "ILL_OR_DIED"
            return animal.model_dump()
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------- impound tools

    @tool
    def create_impound_record(
        self,
        animal_id: str,
        intake_reason: Literal["STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER"],
        hold_type: Literal["STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED"],
        intake_location: str,
        intake_at: str,
        held_until: str,
    ) -> dict:
        """Open a BCAC impound hold for an existing living Animal and prepare the versioned impound wire for BRAS.

        Preconditions: one shared site identifier; intake_at not after current_time; held_until on or after the
        America/New_York intake date; no other ACTIVE impound for the animal unless it was reclaimed; a
        BITE_QUARANTINE hold requires an ACTIVE quarantine order and an ACTIVE quarantine forbids any other hold type.

        Args:
            animal_id: Animal identifier returned by create_animal.
            intake_reason: STRAY, OWNER_SURRENDER, SEIZED or TRANSFER.
            hold_type: STRAY_HOLD, BITE_QUARANTINE, OWNER_SURRENDER or SEIZED.
            intake_location: Shared site identifier, normally BCAC-HQ.
            intake_at: ISO 8601 UTC impound event time, not after current_time.
            held_until: America/New_York calendar date YYYY-MM-DD, preserved as the authoritative hold value.

        Returns:
            The new ImpoundRecord version 1 with exported_versions [], the nested animal and an empty reclaims list,
            or an error envelope with no write.
        """
        try:
            aid = _text(animal_id, "animal_id")
            animal = self.config.animals.get(aid)
            if animal is None:
                raise _Refusal("NOT_FOUND", f"animal {aid} does not exist; create it with create_animal first", "animal_id")
            if animal.life_status != "ALIVE":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {aid} life_status is {animal.life_status}; only an ALIVE animal can be newly impounded",
                    "animal_id",
                )
            reason = _enum(intake_reason, "intake_reason", INTAKE_REASONS)
            hold = _enum(hold_type, "hold_type", HOLD_TYPES)
            location = _enum(intake_location, "intake_location", SITES)
            intake_dt = _instant(intake_at, "intake_at")
            now = self._now()
            if intake_dt > now:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"intake_at {intake_at} is after current_time {_iso(now)}",
                    "intake_at",
                )
            hold_date = _calendar_date(held_until, "held_until")
            if hold_date < _local_date(intake_dt):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"held_until {held_until} is before the America/New_York intake date "
                    f"{_local_date(intake_dt).isoformat()} of intake_at {intake_at}",
                    "held_until",
                )

            for impound_id in sorted(self.config.impound_records):
                versions = self.config.impound_records[impound_id]
                if not versions:
                    continue
                current = max(versions, key=lambda row: row.version)
                if current.animal_id != aid or current.status != "ACTIVE":
                    continue
                if self._reclaim_for_impound(impound_id) is None:
                    raise _Refusal(
                        "CONFLICT",
                        f"animal {aid} already has ACTIVE current impound {impound_id} v{current.version}; version "
                        f"that record with version_impound_record instead of opening a second impound",
                        "animal_id",
                    )

            active_quarantine = self._quarantines_for(animal_id=aid, statuses=("ACTIVE",))
            if active_quarantine and hold != "BITE_QUARANTINE":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {aid} is under ACTIVE quarantine {active_quarantine[0].quarantine_id}; hold_type must "
                    f"be BITE_QUARANTINE",
                    "hold_type",
                )
            if hold == "BITE_QUARANTINE" and not active_quarantine:
                raise _Refusal(
                    "CONFLICT",
                    f"hold_type BITE_QUARANTINE requires an ACTIVE quarantine order for animal {aid}; place one with "
                    f"place_bite_quarantine first",
                    "hold_type",
                )

            impound_id = self._alloc(
                "impound_seq", "IMP-2026-", lambda cand: cand in self.config.impound_records
            )
            record = ImpoundRecord(
                impound_id=impound_id,
                version=1,
                animal_id=animal.animal_id,
                species=animal.species,
                sex=animal.sex,
                breed=animal.breed,
                color=animal.color,
                weight_lb=animal.weight_lb,
                age_weeks=animal.age_weeks,
                microchip_id=animal.microchip_id,
                intake_reason=reason,
                hold_type=hold,
                intake_location=location,
                intake_at=intake_at.strip(),
                held_until=held_until.strip(),
                status="ACTIVE",
                exported_versions=[],
            )
            self.config.impound_records[impound_id] = [record]
            animal.custody_status = "BCAC_CUSTODY"
            return {
                **_wire(record, IMPOUND_WIRE_FIELDS),
                "exported_versions": [],
                "animal": animal.model_dump(),
                "reclaims": [],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def version_impound_record(
        self,
        impound_id: str,
        status: Literal["ACTIVE", "VOID"],
        species: Optional[Literal["DOG", "CAT", "OTHER", "BAT"]] = None,
        sex: Optional[Literal["MALE", "FEMALE", "UNKNOWN"]] = None,
        breed: Optional[str] = None,
        color: Optional[str] = None,
        weight_lb: Optional[float] = None,
        age_weeks: Optional[int] = None,
        microchip_id: Optional[str] = None,
        intake_reason: Optional[Literal["STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER"]] = None,
        hold_type: Optional[Literal["STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED"]] = None,
        held_until: Optional[str] = None,
    ) -> dict:
        """Correct or retire an impound record with a higher version under the same impound_id.

        Corrections keep the original intake_at; animal_id, intake_at and intake_location are immutable, so a wrong
        animal, location or event time needs status VOID plus a fresh impound_id. Species, sex, breed, color,
        weight_lb, age_weeks and microchip_id also update the source Animal and are copied into the new version; they
        are refused while another impound of the same animal holds different values, and a species change is refused
        while a quarantine on the animal is ACTIVE or ILL_OR_DIED or while a test order on the animal is ACTIVE. A
        reclaimed impound accepts only those seven measurements. BITE_QUARANTINE must match an ACTIVE quarantine
        order.

        Args:
            impound_id: Impound identifier to version.
            status: ACTIVE to correct, VOID to retire.
            species: Corrected DOG, CAT, OTHER or BAT; omit to keep.
            sex: Corrected MALE, FEMALE or UNKNOWN; omit to keep.
            breed: Corrected uppercase breed; omit to keep.
            color: Corrected uppercase color; omit to keep.
            weight_lb: Corrected decimal pounds greater than zero; omit to keep.
            age_weeks: Corrected whole weeks, zero or more; omit to keep.
            microchip_id: Corrected microchip digits or NONE; omit to keep.
            intake_reason: Corrected STRAY, OWNER_SURRENDER, SEIZED or TRANSFER; omit to keep.
            hold_type: Corrected STRAY_HOLD, BITE_QUARANTINE, OWNER_SURRENDER or SEIZED; omit to keep.
            held_until: Corrected America/New_York calendar date YYYY-MM-DD; omit to keep.

        Returns:
            The new current ImpoundRecord wire object with its exported_versions, or an error envelope with no write.
        """
        try:
            iid = _text(impound_id, "impound_id")
            versions = self._impound_versions(iid)
            current = max(versions, key=lambda row: row.version)
            if current.status == "VOID":
                raise _Refusal(
                    "CONFLICT",
                    f"impound {iid} v{current.version} is VOID; a retired impound cannot be versioned again, so open "
                    f"a fresh impound_id if a new impound is needed",
                    "impound_id",
                )
            target = _enum(status, "status", RECORD_STATUSES)
            reclaim = self._reclaim_for_impound(iid)
            supplied = any(
                value is not None
                for value in (
                    species,
                    sex,
                    breed,
                    color,
                    weight_lb,
                    age_weeks,
                    microchip_id,
                    intake_reason,
                    hold_type,
                    held_until,
                )
            )

            if target == "VOID":
                if supplied:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "status VOID retires the current version and cannot be combined with corrections; send "
                        "corrections as a separate ACTIVE version",
                        "status",
                    )
                if reclaim is not None:
                    raise _Refusal(
                        "CONFLICT",
                        f"impound {iid} has terminal reclaim {reclaim.reclaim_id}; a reclaimed impound cannot be "
                        f"retired",
                        "impound_id",
                    )
                new = current.model_copy(deep=True)
                new.version = current.version + 1
                new.status = "VOID"
                versions.append(new)
                return {**_wire(new, IMPOUND_WIRE_FIELDS), "exported_versions": list(new.exported_versions)}

            if reclaim is not None and (intake_reason is not None or hold_type is not None or held_until is not None):
                raise _Refusal(
                    "CONFLICT",
                    f"impound {iid} has terminal reclaim {reclaim.reclaim_id}; only sex, breed, color, weight_lb, "
                    f"age_weeks and microchip_id may still be corrected",
                    "impound_id",
                )

            final = _wire(current, IMPOUND_WIRE_FIELDS)
            if species is not None:
                final["species"] = _enum(species, "species", SPECIES)
            if sex is not None:
                final["sex"] = _enum(sex, "sex", SEXES)
            if breed is not None:
                final["breed"] = _text(breed, "breed", upper=True)
            if color is not None:
                final["color"] = _text(color, "color", upper=True)
            if weight_lb is not None:
                final["weight_lb"] = _number(weight_lb, "weight_lb", positive=True)
            if age_weeks is not None:
                final["age_weeks"] = _integer(age_weeks, "age_weeks", minimum=0)
            if microchip_id is not None:
                final["microchip_id"] = _microchip(microchip_id)
            if intake_reason is not None:
                final["intake_reason"] = _enum(intake_reason, "intake_reason", INTAKE_REASONS)
            if hold_type is not None:
                final["hold_type"] = _enum(hold_type, "hold_type", HOLD_TYPES)
            if held_until is not None:
                hold_date = _calendar_date(held_until, "held_until")
                if hold_date < _local_date(_instant(current.intake_at, "intake_at")):
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"held_until {held_until} is before the America/New_York intake date of intake_at "
                        f"{current.intake_at}",
                        "held_until",
                    )
                final["held_until"] = held_until.strip()

            active_quarantine = self._quarantines_for(animal_id=current.animal_id, statuses=("ACTIVE",))
            if final["hold_type"] == "BITE_QUARANTINE" and not active_quarantine:
                raise _Refusal(
                    "CONFLICT",
                    f"hold_type BITE_QUARANTINE requires an ACTIVE quarantine order for animal {current.animal_id}; "
                    f"place one with place_bite_quarantine first",
                    "hold_type",
                )
            if final["hold_type"] != "BITE_QUARANTINE" and active_quarantine:
                raise _Refusal(
                    "CONFLICT",
                    f"animal {current.animal_id} is under ACTIVE quarantine "
                    f"{active_quarantine[0].quarantine_id}; dropping BITE_QUARANTINE requires retiring that "
                    f"quarantine order first",
                    "hold_type",
                )

            if final == _wire(current, IMPOUND_WIRE_FIELDS):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"no field would change; impound {iid} v{current.version + 1} must differ from "
                    f"v{current.version}",
                    "status",
                )

            if final["species"] != current.species:
                blocking_quarantine = self._quarantines_for(
                    animal_id=current.animal_id, statuses=("ACTIVE", "ILL_OR_DIED")
                )
                if blocking_quarantine:
                    raise _Refusal(
                        "CONFLICT",
                        f"animal {current.animal_id} species cannot change from {current.species} to "
                        f"{final['species']} while quarantine {blocking_quarantine[0].quarantine_id} is "
                        f"{blocking_quarantine[0].status}; retire or complete that confinement order first",
                        "species",
                    )
                active_orders = [
                    order
                    for order in self._orders_for(animal_id=current.animal_id)
                    if order.status == "ACTIVE"
                ]
                if active_orders:
                    raise _Refusal(
                        "CONFLICT",
                        f"animal {current.animal_id} species cannot change from {current.species} to "
                        f"{final['species']} while ACTIVE rabies test order {active_orders[0].test_order_id} "
                        f"v{active_orders[0].version} covers the animal; only that order's VOID version fixes it",
                        "species",
                    )

            conflict = self._animal_copy_conflict(current.animal_id, iid, final)
            if conflict is not None:
                raise _Refusal(
                    "CONFLICT",
                    f"correcting the animal attributes of impound {iid} would contradict {conflict}, the current "
                    f"version of another impound of animal {current.animal_id}; those values are copied from the "
                    f"Animal record, so correct the animal's governing impound instead",
                    "animal_id",
                )

            payload = dict(final)
            payload["version"] = current.version + 1
            new = ImpoundRecord(**payload, exported_versions=list(current.exported_versions))
            versions.append(new)

            animal = self.config.animals.get(new.animal_id)
            if animal is not None:
                animal.species = new.species
                animal.sex = new.sex
                animal.breed = new.breed
                animal.color = new.color
                animal.weight_lb = new.weight_lb
                animal.age_weeks = new.age_weeks
                animal.microchip_id = new.microchip_id
            return {**_wire(new, IMPOUND_WIRE_FIELDS), "exported_versions": list(new.exported_versions)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def export_impound_record(self, impound_id: str) -> dict:
        """Emit the current impound wire to BlueRidgeShelter, including a VOID retirement when one is due.

        Emits only the highest version under impound_id and records it in exported_versions. It does not move
        physical or legal custody: custody passes only when BRAS intakes the animal.

        Args:
            impound_id: Impound identifier whose current version is emitted.

        Returns:
            The exact current wire object (impound_id, version, animal_id, species, sex, breed, color, weight_lb,
            age_weeks, microchip_id, intake_reason, hold_type, intake_location, intake_at, held_until, status), or
            an error envelope with no write.
        """
        try:
            iid = _text(impound_id, "impound_id")
            current = self._current_impound(iid)
            if current.status == "VOID" and not current.exported_versions:
                raise _Refusal(
                    "CONFLICT",
                    f"impound {iid} v{current.version} is VOID and no earlier version was ever exported; nothing has "
                    f"been sent to BlueRidgeShelter, so there is no retirement to emit",
                    "impound_id",
                )
            if current.version not in current.exported_versions:
                current.exported_versions.append(current.version)
            return _wire(current, IMPOUND_WIRE_FIELDS)
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------- incident tools

    @tool
    def record_bite_incident(
        self,
        animal_id: str,
        bite_at: str,
        bite_body_site: Literal["HEAD_NECK", "OTHER"],
        incident_address: str,
        reporting_source: Literal["VICTIM", "OWNER", "PHYSICIAN", "HOSPITAL", "LAW_ENFORCEMENT", "OTHER"],
        owner_party_id: str,
        owner_name: str,
        animal_vaccination_status: Literal["CURRENT", "EXPIRED", "NONE", "UNKNOWN"],
        state_holiday: bool,
    ) -> dict:
        """Record a rabies-exposure incident and start the owner-identification clock when required.

        bite_at may not be after current_time. owner_party_id and owner_name must both be UNKNOWN or both identify
        the owner. An UNKNOWN owner on a DOG or CAT becomes owner_search_status PENDING with a deadline of bite_at
        plus 72 hours, plus 24 hours when the America/New_York bite date is a weekend or state_holiday is true.

        Args:
            animal_id: Animal involved in the bite.
            bite_at: ISO 8601 UTC bite/exposure time, not after current_time.
            bite_body_site: HEAD_NECK or OTHER.
            incident_address: Free-text incident address in Buncombe County.
            reporting_source: VICTIM, OWNER, PHYSICIAN, HOSPITAL, LAW_ENFORCEMENT or OTHER.
            owner_party_id: Local owner identifier, or UNKNOWN.
            owner_name: Owner display name, or UNKNOWN.
            animal_vaccination_status: CURRENT, EXPIRED, NONE or UNKNOWN.
            state_holiday: True only when the America/New_York bite date is a declared NC state holiday.

        Returns:
            The new BITE-2026-#### incident, status OPEN, with its owner_search_status and owner_search_deadline_at
            plus the nested animal, or an error envelope with no write.
        """
        try:
            aid = _text(animal_id, "animal_id")
            animal = self.config.animals.get(aid)
            if animal is None:
                raise _Refusal("NOT_FOUND", f"animal {aid} does not exist; create it with create_animal first", "animal_id")
            bite_dt = _instant(bite_at, "bite_at")
            now = self._now()
            if bite_dt > now:
                raise _Refusal("VALIDATION_ERROR", f"bite_at {bite_at} is after current_time {_iso(now)}", "bite_at")
            body_site = _enum(bite_body_site, "bite_body_site", BODY_SITES)
            address = _text(incident_address, "incident_address")
            source = _enum(reporting_source, "reporting_source", REPORTING_SOURCES)
            owner_id = _text(owner_party_id, "owner_party_id")
            owner_display = _text(owner_name, "owner_name")
            unknown_id = owner_id.upper() == "UNKNOWN"
            unknown_name = owner_display.upper() == "UNKNOWN"
            if unknown_id != unknown_name:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "owner_party_id and owner_name must both be UNKNOWN or both identify the same owner",
                    "owner_party_id",
                )
            if unknown_id:
                owner_id = "UNKNOWN"
                owner_display = "UNKNOWN"
            vaccination = _enum(animal_vaccination_status, "animal_vaccination_status", VACCINATION_STATUSES)
            holiday = _boolean(state_holiday, "state_holiday")

            if unknown_id and animal.species in ("DOG", "CAT"):
                search_status = "PENDING"
                hours = 72
                if _local_date(bite_dt).weekday() >= 5 or holiday:
                    hours += 24
                deadline = _iso(bite_dt + timedelta(hours=hours))
            elif unknown_id:
                search_status = "NOT_APPLICABLE"
                deadline = "NONE"
            else:
                search_status = "IDENTIFIED"
                deadline = "NONE"

            incident_id = self._alloc(
                "incident_seq", "BITE-2026-", lambda cand: cand in self.config.bite_incidents
            )
            incident = BiteIncident(
                incident_id=incident_id,
                animal_id=animal.animal_id,
                bite_at=bite_at.strip(),
                bite_body_site=body_site,
                incident_address=address,
                reporting_source=source,
                owner_party_id=owner_id,
                owner_name=owner_display,
                animal_vaccination_status=vaccination,
                owner_search_status=search_status,
                owner_search_deadline_at=deadline,
                status="OPEN",
            )
            self.config.bite_incidents[incident_id] = incident
            return {**incident.model_dump(), "animal": animal.model_dump()}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def update_bite_incident(
        self,
        incident_id: str,
        status: Literal["OPEN", "VOID"],
        owner_party_id: Optional[str] = None,
        owner_name: Optional[str] = None,
        animal_vaccination_status: Optional[Literal["CURRENT", "EXPIRED", "NONE", "UNKNOWN"]] = None,
        bite_body_site: Optional[Literal["HEAD_NECK", "OTHER"]] = None,
        reporting_source: Optional[Literal["VICTIM", "OWNER", "PHYSICIAN", "HOSPITAL", "LAW_ENFORCEMENT", "OTHER"]] = None,
        owner_search_status: Optional[Literal["PENDING", "IDENTIFIED", "NOT_FOUND", "NOT_APPLICABLE"]] = None,
    ) -> dict:
        """Amend an open bite incident's owner, vaccination, body-site or owner-search facts, or retire it.

        status OPEN requires an OPEN incident and applies the supplied amendments; owner_search_status IDENTIFIED
        needs an identified owner, PENDING needs a DOG/CAT with an UNKNOWN owner, NOT_FOUND needs a DOG/CAT at or
        after owner_search_deadline_at, and NOT_APPLICABLE applies only to OTHER/BAT. status VOID requires an OPEN
        or UNRESOLVED incident with no non-VOID quarantine or test order and cannot be combined with amendments.

        Args:
            incident_id: Incident to amend or retire.
            status: OPEN to amend, VOID to retire.
            owner_party_id: Corrected local owner identifier, or UNKNOWN; omit to keep.
            owner_name: Corrected owner display name, or UNKNOWN; omit to keep.
            animal_vaccination_status: Corrected CURRENT, EXPIRED, NONE or UNKNOWN; omit to keep.
            bite_body_site: Corrected HEAD_NECK or OTHER; omit to keep.
            reporting_source: Corrected reporting source code; omit to keep.
            owner_search_status: Corrected PENDING, IDENTIFIED, NOT_FOUND or NOT_APPLICABLE; omit to keep.

        Returns:
            The updated incident with its owner_search_status, owner_search_deadline_at and status, or an error
            envelope with no write.
        """
        try:
            iid = _text(incident_id, "incident_id")
            incident = self.config.bite_incidents.get(iid)
            if incident is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"bite incident {iid} does not exist; use an incident_id returned by record_bite_incident or "
                    f"list_bite_incidents",
                    "incident_id",
                )
            target = _enum(status, "status", ("OPEN", "VOID"))
            supplied = any(
                value is not None
                for value in (
                    owner_party_id,
                    owner_name,
                    animal_vaccination_status,
                    bite_body_site,
                    reporting_source,
                    owner_search_status,
                )
            )

            if target == "VOID":
                if supplied:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "status VOID retires the incident and cannot be combined with amendments",
                        "status",
                    )
                if incident.status not in ("OPEN", "UNRESOLVED"):
                    raise _Refusal(
                        "CONFLICT",
                        f"incident {iid} status is {incident.status}; only OPEN or UNRESOLVED incidents can be retired",
                        "incident_id",
                    )
                quarantines = self._quarantines_for(incident_id=iid)
                live_quarantine = [q for q in quarantines if q.status != "VOID"]
                if live_quarantine:
                    raise _Refusal(
                        "CONFLICT",
                        f"incident {iid} has non-VOID quarantine order {live_quarantine[0].quarantine_id}; retire it "
                        f"with record_quarantine_event before retiring the incident",
                        "incident_id",
                    )
                live_orders = [o for o in self._orders_for(incident_id=iid) if o.status != "VOID"]
                if live_orders:
                    raise _Refusal(
                        "CONFLICT",
                        f"incident {iid} has non-VOID rabies test order {live_orders[0].test_order_id}; retire it with "
                        f"version_rabies_test_order before retiring the incident",
                        "incident_id",
                    )
                incident.status = "VOID"
                return incident.model_dump()

            if incident.status != "OPEN":
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} status is {incident.status}; only an OPEN incident can be amended",
                    "incident_id",
                )

            updated = incident.model_dump()
            if owner_party_id is not None or owner_name is not None:
                new_id = updated["owner_party_id"] if owner_party_id is None else _text(owner_party_id, "owner_party_id")
                new_name = updated["owner_name"] if owner_name is None else _text(owner_name, "owner_name")
                unknown_id = new_id.upper() == "UNKNOWN"
                unknown_name = new_name.upper() == "UNKNOWN"
                if unknown_id != unknown_name:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "owner_party_id and owner_name must both be UNKNOWN or both identify the same owner",
                        "owner_party_id",
                    )
                updated["owner_party_id"] = "UNKNOWN" if unknown_id else new_id
                updated["owner_name"] = "UNKNOWN" if unknown_name else new_name
            if animal_vaccination_status is not None:
                updated["animal_vaccination_status"] = _enum(
                    animal_vaccination_status, "animal_vaccination_status", VACCINATION_STATUSES
                )
            if bite_body_site is not None:
                updated["bite_body_site"] = _enum(bite_body_site, "bite_body_site", BODY_SITES)
            if reporting_source is not None:
                updated["reporting_source"] = _enum(reporting_source, "reporting_source", REPORTING_SOURCES)
            if owner_search_status is not None:
                updated["owner_search_status"] = _enum(
                    owner_search_status, "owner_search_status", OWNER_SEARCH_STATUSES
                )

            animal = self.config.animals.get(updated["animal_id"])
            species = animal.species if animal is not None else "DOG"
            search = updated["owner_search_status"]
            owner_unknown = updated["owner_party_id"] == "UNKNOWN"
            if search == "PENDING":
                if species not in ("DOG", "CAT") or not owner_unknown:
                    raise _Refusal(
                        "CONFLICT",
                        f"owner_search_status PENDING requires a DOG or CAT with an UNKNOWN owner; animal "
                        f"{updated['animal_id']} is {species} with owner {updated['owner_party_id']}",
                        "owner_search_status",
                    )
            elif search == "IDENTIFIED":
                if owner_unknown:
                    raise _Refusal(
                        "CONFLICT",
                        "owner_search_status IDENTIFIED requires a non-UNKNOWN owner_party_id and owner_name",
                        "owner_search_status",
                    )
            elif search == "NOT_FOUND":
                if species not in ("DOG", "CAT"):
                    raise _Refusal(
                        "CONFLICT",
                        f"owner_search_status NOT_FOUND requires a DOG or CAT; animal {updated['animal_id']} is "
                        f"{species}",
                        "owner_search_status",
                    )
                deadline = updated["owner_search_deadline_at"]
                if deadline == "NONE":
                    raise _Refusal(
                        "CONFLICT",
                        f"incident {iid} has no owner_search_deadline_at, so NOT_FOUND cannot be recorded",
                        "owner_search_status",
                    )
                now = self._now()
                if now < _instant(deadline, "owner_search_deadline_at"):
                    raise _Refusal(
                        "CONFLICT",
                        f"owner_search_status NOT_FOUND may be recorded only at or after owner_search_deadline_at "
                        f"{deadline}; current_time is {_iso(now)}",
                        "owner_search_status",
                    )
            elif search == "NOT_APPLICABLE":
                if species in ("DOG", "CAT"):
                    raise _Refusal(
                        "CONFLICT",
                        f"owner_search_status NOT_APPLICABLE requires an OTHER or BAT animal; animal "
                        f"{updated['animal_id']} is {species}, so use PENDING, IDENTIFIED or NOT_FOUND",
                        "owner_search_status",
                    )

            self.config.bite_incidents[iid] = BiteIncident(**updated)
            return self.config.bite_incidents[iid].model_dump()
        except _Refusal as exc:
            return exc.payload()

    # ----------------------------------------------------------- quarantine tools

    @tool
    def place_bite_quarantine(
        self,
        incident_id: str,
        confinement_location: Literal["OWNER_PROPERTY", "BCAC_HQ", "VETERINARY_FACILITY"],
    ) -> dict:
        """Place the statutory 10-day confinement order for a biting DOG or CAT with an identified owner.

        Requires an OPEN incident, a DOG or CAT, a non-UNKNOWN owner, a living animal, and no non-VOID quarantine
        order or test order for the incident. start_date is the America/New_York date of bite_at and end_date is
        start_date plus 10 calendar days.

        Args:
            incident_id: OPEN bite incident authorizing confinement.
            confinement_location: OWNER_PROPERTY, BCAC_HQ or VETERINARY_FACILITY.

        Returns:
            The new QRN-2026-#### order with start_date, end_date, status ACTIVE, seizure_at_owner_expense false and
            released_at NONE, or an error envelope with no write.
        """
        try:
            iid = _text(incident_id, "incident_id")
            incident = self.config.bite_incidents.get(iid)
            if incident is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"bite incident {iid} does not exist; record it with record_bite_incident first",
                    "incident_id",
                )
            if incident.status != "OPEN":
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} status is {incident.status}; only an OPEN incident can be confined for",
                    "incident_id",
                )
            animal = self.config.animals.get(incident.animal_id)
            if animal is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"incident {iid} references animal {incident.animal_id}, which does not exist",
                    "incident_id",
                )
            if animal.species not in ("DOG", "CAT"):
                raise _Refusal(
                    "CONFLICT",
                    f"animal {animal.animal_id} species is {animal.species}; a 10-day confinement applies only to DOG "
                    f"or CAT",
                    "incident_id",
                )
            if incident.owner_party_id == "UNKNOWN":
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} owner is UNKNOWN; a confinement order requires an identified owner, so update the "
                    f"incident first",
                    "incident_id",
                )
            if animal.life_status != "ALIVE":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {animal.animal_id} life_status is {animal.life_status}; a confinement order requires a "
                    f"living animal",
                    "incident_id",
                )
            existing = [q for q in self._quarantines_for(incident_id=iid) if q.status != "VOID"]
            if existing:
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} already has quarantine order {existing[0].quarantine_id} with status "
                    f"{existing[0].status}",
                    "incident_id",
                )
            existing_orders = [o for o in self._orders_for(incident_id=iid) if o.status != "VOID"]
            if existing_orders:
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} already has non-VOID rabies test order "
                    f"{existing_orders[0].test_order_id}; a confinement order cannot follow a test submission",
                    "incident_id",
                )
            location = _enum(confinement_location, "confinement_location", CONFINEMENT_LOCATIONS)
            start = _local_date(_instant(incident.bite_at, "bite_at"))
            end = start + timedelta(days=10)
            quarantine_id = self._alloc(
                "quarantine_seq", "QRN-2026-", lambda cand: cand in self.config.quarantine_orders
            )
            order = QuarantineOrder(
                quarantine_id=quarantine_id,
                incident_id=iid,
                animal_id=animal.animal_id,
                owner_party_id=incident.owner_party_id,
                confinement_location=location,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                status="ACTIVE",
                seizure_at_owner_expense=False,
                release_observed_well=False,
                released_at="NONE",
            )
            self.config.quarantine_orders[quarantine_id] = order
            return order.model_dump()
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_quarantine_event(
        self,
        quarantine_id: str,
        event: Literal["OWNER_REFUSED_SEIZED", "RELEASED_WELL", "ILL_OR_DIED", "VOID"],
        observed_well: Optional[bool] = None,
    ) -> dict:
        """Record an owner refusal/seizure escalation, a well release, illness or death, or retire a mistaken order.

        OWNER_REFUSED_SEIZED, RELEASED_WELL and ILL_OR_DIED apply only to ACTIVE orders. RELEASED_WELL needs the
        current America/New_York date on or after end_date, a living animal and observed_well true; it closes the
        linked OPEN or UNRESOLVED incident as CLOSED_NO_RABIES because a surviving animal is not submitted for
        testing. VOID applies to ACTIVE, ILL_OR_DIED or RELEASED orders and only when no non-VOID test order exists
        for the incident; voiding a RELEASED order reopens its CLOSED_NO_RABIES incident as OPEN.

        Args:
            quarantine_id: Quarantine order to update.
            event: OWNER_REFUSED_SEIZED, RELEASED_WELL, ILL_OR_DIED or VOID.
            observed_well: Must be true for RELEASED_WELL; omit for other events.

        Returns:
            The updated quarantine order with its status, confinement_location, release_observed_well and
            released_at, or an error envelope with no write.
        """
        try:
            qid = _text(quarantine_id, "quarantine_id")
            order = self.config.quarantine_orders.get(qid)
            if order is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"quarantine order {qid} does not exist; place one with place_bite_quarantine first",
                    "quarantine_id",
                )
            choice = _enum(event, "event", ("OWNER_REFUSED_SEIZED", "RELEASED_WELL", "ILL_OR_DIED", "VOID"))
            now = self._now()

            if choice == "OWNER_REFUSED_SEIZED":
                if order.status != "ACTIVE":
                    raise _Refusal(
                        "CONFLICT",
                        f"quarantine {qid} status is {order.status}; only an ACTIVE order can be escalated to seizure",
                        "quarantine_id",
                    )
                order.confinement_location = "BCAC_HQ"
                order.seizure_at_owner_expense = True
                order.release_observed_well = False
                return order.model_dump()

            if choice == "RELEASED_WELL":
                if order.status != "ACTIVE":
                    raise _Refusal(
                        "CONFLICT",
                        f"quarantine {qid} status is {order.status}; only an ACTIVE order can be released",
                        "quarantine_id",
                    )
                if observed_well is not True:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "observed_well must be true for RELEASED_WELL; a release requires a documented absence of "
                        "rabies signs",
                        "observed_well",
                    )
                animal = self.config.animals.get(order.animal_id)
                if animal is None or animal.life_status != "ALIVE":
                    raise _Refusal(
                        "CONFLICT",
                        f"animal {order.animal_id} is not living; an animal that did not survive confinement must be "
                        f"submitted for rabies testing rather than released",
                        "quarantine_id",
                    )
                end = _calendar_date(order.end_date, "end_date")
                if _local_date(now) < end:
                    raise _Refusal(
                        "CONFLICT",
                        f"quarantine {qid} ends {order.end_date}; release requires the America/New_York date on or "
                        f"after that date (current_time {_iso(now)} is {_local_date(now).isoformat()} locally)",
                        "quarantine_id",
                    )
                order.status = "RELEASED"
                order.release_observed_well = True
                order.released_at = _iso(now)
                incident = self.config.bite_incidents.get(order.incident_id)
                if incident is not None and incident.status in ("OPEN", "UNRESOLVED"):
                    incident.status = "CLOSED_NO_RABIES"
                return order.model_dump()

            if choice == "ILL_OR_DIED":
                if order.status != "ACTIVE":
                    raise _Refusal(
                        "CONFLICT",
                        f"quarantine {qid} status is {order.status}; only an ACTIVE order can be marked ILL_OR_DIED",
                        "quarantine_id",
                    )
                order.status = "ILL_OR_DIED"
                order.release_observed_well = False
                return order.model_dump()

            if order.status not in ("ACTIVE", "ILL_OR_DIED", "RELEASED"):
                raise _Refusal(
                    "CONFLICT",
                    f"quarantine {qid} status is {order.status}; only an ACTIVE, ILL_OR_DIED or RELEASED order can "
                    f"be retired",
                    "quarantine_id",
                )
            was_released = order.status == "RELEASED"
            live_orders = [
                o
                for o in self._orders_for(incident_id=order.incident_id, animal_id=order.animal_id)
                if o.status != "VOID"
            ]
            if live_orders:
                raise _Refusal(
                    "CONFLICT",
                    f"quarantine {qid} cannot be retired while non-VOID rabies test order "
                    f"{live_orders[0].test_order_id} exists for the incident",
                    "quarantine_id",
                )
            order.status = "VOID"
            order.release_observed_well = False
            if was_released:
                incident = self.config.bite_incidents.get(order.incident_id)
                if incident is not None and incident.status == "CLOSED_NO_RABIES":
                    incident.status = "OPEN"
            return order.model_dump()
        except _Refusal as exc:
            return exc.payload()

    # -------------------------------------------------------- rabies test tools

    @tool
    def create_rabies_test_order(
        self,
        incident_id: str,
        priority: Literal["ROUTINE", "PRIORITY"],
    ) -> dict:
        """Create a BCAC rabies test order for an eligible dead animal with a collected brain specimen.

        Requires an OPEN or UNRESOLVED incident and a DECEASED animal with specimen_collected_at set. A prior order
        for the incident blocks a new one unless its current result is UNSATISFACTORY, and then the specimen must be
        newer. A DOG or CAT needs a quarantine in ILL_OR_DIED, a TESTED quarantine justified by an UNSATISFACTORY
        result, or no quarantine with owner_search_status NOT_FOUND at or after the owner-search deadline.

        Args:
            incident_id: OPEN or UNRESOLVED bite incident authorizing submission.
            priority: ROUTINE or PRIORITY.

        Returns:
            The new RTO-2026-#### version 1 ACTIVE order with collected_at, exported_versions [] and status ACTIVE,
            or an error envelope with no write.
        """
        try:
            iid = _text(incident_id, "incident_id")
            incident = self.config.bite_incidents.get(iid)
            if incident is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"bite incident {iid} does not exist; record it with record_bite_incident first",
                    "incident_id",
                )
            if incident.status not in ("OPEN", "UNRESOLVED"):
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} status is {incident.status}; only an OPEN or UNRESOLVED incident can authorize a "
                    f"rabies test order",
                    "incident_id",
                )
            animal = self.config.animals.get(incident.animal_id)
            if animal is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"incident {iid} references animal {incident.animal_id}, which does not exist",
                    "incident_id",
                )
            if animal.life_status != "DECEASED" or animal.specimen_collected_at == "NONE":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {animal.animal_id} has life_status {animal.life_status} and specimen_collected_at "
                    f"{animal.specimen_collected_at}; record the death and brain specimen with "
                    f"record_animal_death_and_specimen first",
                    "incident_id",
                )
            chosen_priority = _enum(priority, "priority", PRIORITIES)
            now = self._now()

            prior = self._orders_for(incident_id=iid, animal_id=animal.animal_id)
            unsatisfactory = []
            for order in prior:
                if order.status == "VOID":
                    continue
                result = self._authoritative_result(order)
                if result is None:
                    raise _Refusal(
                        "CONFLICT",
                        f"rabies test order {order.test_order_id} v{order.version} is awaiting a result from Mountain "
                        f"Public Health Laboratory; a second order cannot be submitted for the same submission",
                        "incident_id",
                    )
                if result.result in ("NEGATIVE", "POSITIVE"):
                    raise _Refusal(
                        "CONFLICT",
                        f"rabies test order {order.test_order_id} v{order.version} already has result "
                        f"{result.result}; resolve the incident with resolve_rabies_incident instead of submitting "
                        f"another specimen",
                        "incident_id",
                    )
                unsatisfactory.append(order.collected_at)
            if unsatisfactory:
                latest = max(_instant(stamp, "collected_at") for stamp in unsatisfactory)
                if _instant(animal.specimen_collected_at, "specimen_collected_at") <= latest:
                    raise _Refusal(
                        "CONFLICT",
                        f"a fresh order after UNSATISFACTORY requires specimen_collected_at later than "
                        f"{_iso(latest)}; animal {animal.animal_id} has {animal.specimen_collected_at}",
                        "incident_id",
                    )

            if animal.species in ("DOG", "CAT"):
                quarantines = [
                    q for q in self._quarantines_for(incident_id=iid, animal_id=animal.animal_id) if q.status != "VOID"
                ]
                quarantine = quarantines[-1] if quarantines else None
                if quarantine is None:
                    if incident.owner_search_status != "NOT_FOUND":
                        raise _Refusal(
                            "CONFLICT",
                            f"animal {animal.animal_id} is a {animal.species} with no quarantine order; testing needs "
                            f"owner_search_status NOT_FOUND (or an ILL_OR_DIED quarantine). Current owner_search_status "
                            f"is {incident.owner_search_status}",
                            "incident_id",
                        )
                    deadline = incident.owner_search_deadline_at
                    if deadline == "NONE":
                        raise _Refusal(
                            "CONFLICT",
                            f"incident {iid} has no owner_search_deadline_at, so the stray owner-search route is not "
                            f"available",
                            "incident_id",
                        )
                    if now < _instant(deadline, "owner_search_deadline_at"):
                        raise _Refusal(
                            "CONFLICT",
                            f"the owner-identification period for incident {iid} ends {deadline}; a stray animal "
                            f"cannot be submitted for testing before then (current_time {_iso(now)})",
                            "incident_id",
                        )
                elif quarantine.status == "ILL_OR_DIED":
                    pass
                elif quarantine.status == "TESTED":
                    if not unsatisfactory:
                        raise _Refusal(
                            "CONFLICT",
                            f"quarantine {quarantine.quarantine_id} is TESTED but no current UNSATISFACTORY result "
                            f"justifies a fresh submission",
                            "incident_id",
                        )
                else:
                    raise _Refusal(
                        "CONFLICT",
                        f"quarantine {quarantine.quarantine_id} status is {quarantine.status}; an ACTIVE or RELEASED "
                        f"quarantine blocks rabies testing for animal {animal.animal_id}",
                        "incident_id",
                    )

            test_order_id = self._alloc(
                "test_order_seq", "RTO-2026-", lambda cand: cand in self.config.rabies_test_orders
            )
            order = RabiesTestOrder(
                test_order_id=test_order_id,
                version=1,
                incident_id=iid,
                animal_id=animal.animal_id,
                species=animal.species,
                specimen_type="BRAIN",
                collected_at=animal.specimen_collected_at,
                submitted_by="BCAC",
                priority=chosen_priority,
                status="ACTIVE",
                exported_versions=[],
            )
            self.config.rabies_test_orders[test_order_id] = [order]
            if incident.status == "UNRESOLVED":
                incident.status = "OPEN"
            return {**_wire(order, TEST_ORDER_WIRE_FIELDS), "exported_versions": []}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def version_rabies_test_order(
        self,
        test_order_id: str,
        status: Literal["ACTIVE", "VOID"],
        priority: Optional[Literal["ROUTINE", "PRIORITY"]] = None,
    ) -> dict:
        """Correct a test-order priority or retire an order with a higher version under the same test_order_id.

        Refused when the current version is VOID or any imported result exists for the order. incident_id,
        animal_id, species, specimen_type and collected_at are immutable, so those repairs need VOID plus a fresh
        test_order_id. An ACTIVE version must actually change priority and takes no other correction.

        Args:
            test_order_id: Rabies test order to version.
            status: ACTIVE to correct priority, VOID to retire.
            priority: Corrected ROUTINE or PRIORITY; required for ACTIVE and omitted for VOID.

        Returns:
            The new current test-order wire object with its exported_versions, or an error envelope with no write.
        """
        try:
            tid = _text(test_order_id, "test_order_id")
            versions = self.config.rabies_test_orders.get(tid)
            if not versions:
                raise _Refusal(
                    "NOT_FOUND",
                    f"rabies test order {tid} does not exist; use a test_order_id returned by "
                    f"create_rabies_test_order or list_rabies_test_orders",
                    "test_order_id",
                )
            current = max(versions, key=lambda row: row.version)
            if current.status == "VOID":
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {tid} v{current.version} is VOID; a retired order cannot be versioned again",
                    "test_order_id",
                )
            imported = [
                result
                for result_id in sorted(self.config.rabies_test_results)
                for result in self.config.rabies_test_results[result_id]
                if result.test_order_id == tid
            ]
            if imported:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {tid} already has imported result {imported[0].test_result_id} "
                    f"v{imported[0].version}; only Mountain Public Health Laboratory can issue a later result version "
                    f"or VOID",
                    "test_order_id",
                )
            target = _enum(status, "status", RECORD_STATUSES)

            if target == "VOID":
                if priority is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "priority must be omitted when status is VOID; a retirement copies the current wire values",
                        "priority",
                    )
                new = current.model_copy(deep=True)
                new.version = current.version + 1
                new.status = "VOID"
                versions.append(new)
                return {**_wire(new, TEST_ORDER_WIRE_FIELDS), "exported_versions": list(new.exported_versions)}

            if priority is None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "priority is required for an ACTIVE correction; it is the only field an ACTIVE version may change",
                    "priority",
                )
            chosen = _enum(priority, "priority", PRIORITIES)
            if chosen == current.priority:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {tid} v{current.version} priority is already {chosen}; an ACTIVE version must "
                    f"change priority",
                    "priority",
                )
            new = current.model_copy(deep=True)
            new.version = current.version + 1
            new.priority = chosen
            new.status = "ACTIVE"
            versions.append(new)
            return {**_wire(new, TEST_ORDER_WIRE_FIELDS), "exported_versions": list(new.exported_versions)}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def export_rabies_test_order(self, test_order_id: str) -> dict:
        """Emit the current rabies test-order wire to Mountain Public Health Laboratory.

        Emits only the highest version under test_order_id and records it in exported_versions. Emitting an ACTIVE
        version for an ILL_OR_DIED quarantine moves that quarantine order to TESTED.

        Args:
            test_order_id: Rabies test order whose current version is emitted.

        Returns:
            The exact current wire object (test_order_id, version, incident_id, animal_id, species, specimen_type,
            collected_at, submitted_by, priority, status), or an error envelope with no write.
        """
        try:
            tid = _text(test_order_id, "test_order_id")
            current = self._current_order(tid)
            if current.status == "VOID" and not current.exported_versions:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {tid} v{current.version} is VOID and no earlier version was ever exported; "
                    f"there is no retirement to emit",
                    "test_order_id",
                )
            if current.version not in current.exported_versions:
                current.exported_versions.append(current.version)
            if current.status == "ACTIVE":
                for quarantine in self._quarantines_for(
                    incident_id=current.incident_id, animal_id=current.animal_id, statuses=("ILL_OR_DIED",)
                ):
                    quarantine.status = "TESTED"
            return _wire(current, TEST_ORDER_WIRE_FIELDS)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def import_rabies_test_result(
        self,
        test_result_id: str,
        version: int,
        test_order_id: str,
        test_order_version: int,
        animal_id: str,
        result: Literal["NEGATIVE", "POSITIVE", "UNSATISFACTORY"],
        completed_at: str,
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Import an MPHL rabies-result wire, retaining every field and version.

        Accepts later versions and VOID under the same test_result_id; the highest version is current and prior
        versions stay in history. An exact duplicate, or the same test_result_id and version with different values,
        is refused with no write. The wire animal_id must equal the named test-order version's animal_id.
        completed_at may not be after current_time or precede the named order's collected_at. The tool never closes
        an incident; a highest ACTIVE or VOID version naming the current test-order version reopens a closed or
        unresolved incident so the evidence must be re-resolved.

        Args:
            test_result_id: MPHL RTR-2026-#### identifier.
            version: Result version starting at 1; the highest version is current.
            test_order_id: Rabies test-order identifier named by the result.
            test_order_version: Exact authorized test-order version.
            animal_id: Animal identifier supplied by MPHL.
            result: NEGATIVE, POSITIVE or UNSATISFACTORY.
            completed_at: ISO 8601 UTC laboratory completion time.
            status: ACTIVE or VOID record validity.

        Returns:
            The exact received wire record with its result and status; use list_rabies_test_results or
            resolve_rabies_incident next. Errors return an envelope with no write.
        """
        try:
            rid = _text(test_result_id, "test_result_id")
            number = _integer(version, "version", minimum=1)
            oid = _text(test_order_id, "test_order_id")
            order_version = _integer(test_order_version, "test_order_version", minimum=1)
            aid = _text(animal_id, "animal_id")
            outcome = _enum(result, "result", RABIES_RESULTS)
            completion_raw = _text(completed_at, "completed_at")
            completion = _instant(completion_raw, "completed_at")
            record_status = _enum(status, "status", RECORD_STATUSES)
            now = self._now()
            if completion > now:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"completed_at {completion_raw} is after current_time {_iso(now)}",
                    "completed_at",
                )
            versions = self.config.rabies_test_orders.get(oid)
            if not versions:
                raise _Refusal(
                    "NOT_FOUND",
                    f"rabies test order {oid} does not exist; the result must name an order created and exported by "
                    f"this console",
                    "test_order_id",
                )
            named = [row for row in versions if row.version == order_version]
            if not named:
                raise _Refusal(
                    "NOT_FOUND",
                    f"rabies test order {oid} has no version {order_version}; known versions: "
                    f"{sorted(row.version for row in versions)}",
                    "test_order_version",
                )
            if named[0].animal_id != aid:
                raise _Refusal(
                    "CONFLICT",
                    f"animal_id {aid} does not match test order {oid} version {order_version} animal "
                    f"{named[0].animal_id}",
                    "animal_id",
                )
            collected = _instant(named[0].collected_at, "collected_at")
            if completion < collected:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"completed_at {completion_raw} precedes the specimen collected_at {named[0].collected_at} of "
                    f"rabies test order {oid} v{order_version}",
                    "completed_at",
                )

            stored = self.config.rabies_test_results.setdefault(rid, [])
            for existing in stored:
                if existing.version != number:
                    continue
                same = (
                    existing.test_order_id == oid
                    and existing.test_order_version == order_version
                    and existing.animal_id == aid
                    and existing.result == outcome
                    and existing.completed_at == completion_raw
                    and existing.status == record_status
                )
                if same:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"rabies test result {rid} v{number} was already imported at {existing.received_at}; an "
                        f"exact duplicate is refused and nothing was written",
                        "test_result_id",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"rabies test result {rid} v{number} already exists with different values "
                    f"(test_order_id {existing.test_order_id}, test_order_version {existing.test_order_version}, "
                    f"animal_id {existing.animal_id}, result {existing.result}, completed_at "
                    f"{existing.completed_at}, status {existing.status}); a correction needs a higher version",
                    "version",
                )

            record = RabiesTestResult(
                test_result_id=rid,
                version=number,
                test_order_id=oid,
                test_order_version=order_version,
                animal_id=aid,
                result=outcome,
                completed_at=completion_raw,
                status=record_status,
                received_at=_iso(now),
            )
            stored.append(record)

            highest = max(stored, key=lambda row: row.version)
            if highest.version == number:
                current_order = max(versions, key=lambda row: row.version)
                if order_version == current_order.version:
                    incident = self.config.bite_incidents.get(current_order.incident_id)
                    if incident is not None and incident.status in (
                        "CLOSED_NO_RABIES",
                        "CLOSED_RABIES_CONFIRMED",
                        "UNRESOLVED",
                    ):
                        incident.status = "OPEN"
            return _wire(record, TEST_RESULT_WIRE_FIELDS)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def resolve_rabies_incident(
        self,
        incident_id: str,
        test_result_id: str,
        test_result_version: int,
    ) -> dict:
        """Resolve a bite incident from the currently authoritative imported rabies result.

        The result must be the highest version for test_result_id, ACTIVE, and name the current ACTIVE version of its
        test order, whose incident_id and animal_id must match the incident. NEGATIVE closes the incident as
        CLOSED_NO_RABIES, POSITIVE as CLOSED_RABIES_CONFIRMED and UNSATISFACTORY sets UNRESOLVED; the caller cannot
        select the outcome.

        Args:
            incident_id: OPEN or UNRESOLVED incident being resolved.
            test_result_id: Imported result identifier to apply.
            test_result_version: Must equal the highest version for test_result_id.

        Returns:
            The incident with the derived status (CLOSED_NO_RABIES, CLOSED_RABIES_CONFIRMED or UNRESOLVED), or an
            error envelope with no write.
        """
        try:
            iid = _text(incident_id, "incident_id")
            incident = self.config.bite_incidents.get(iid)
            if incident is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"bite incident {iid} does not exist; use an incident_id returned by record_bite_incident or "
                    f"list_bite_incidents",
                    "incident_id",
                )
            if incident.status not in ("OPEN", "UNRESOLVED"):
                raise _Refusal(
                    "CONFLICT",
                    f"incident {iid} status is {incident.status}; only an OPEN or UNRESOLVED incident can be resolved",
                    "incident_id",
                )
            rid = _text(test_result_id, "test_result_id")
            number = _integer(test_result_version, "test_result_version", minimum=1)
            versions = self.config.rabies_test_results.get(rid)
            if not versions:
                raise _Refusal(
                    "NOT_FOUND",
                    f"rabies test result {rid} has not been imported; import it with import_rabies_test_result first",
                    "test_result_id",
                )
            highest = max(versions, key=lambda row: row.version)
            if number != highest.version:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test result {rid} v{number} is not current; the highest version is v{highest.version}",
                    "test_result_version",
                )
            record = highest
            if record.status != "ACTIVE":
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test result {rid} v{number} is VOID and cannot resolve the incident",
                    "test_result_id",
                )
            order_versions = self.config.rabies_test_orders.get(record.test_order_id)
            if not order_versions:
                raise _Refusal(
                    "NOT_FOUND",
                    f"rabies test result {rid} names test order {record.test_order_id}, which does not exist",
                    "test_result_id",
                )
            current_order = max(order_versions, key=lambda row: row.version)
            if current_order.version != record.test_order_version:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test result {rid} v{number} authorizes test order {record.test_order_id} "
                    f"v{record.test_order_version}, but the current version is v{current_order.version}",
                    "test_result_id",
                )
            if current_order.status != "ACTIVE":
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {record.test_order_id} v{current_order.version} is VOID and cannot carry a "
                    f"resolving result",
                    "test_result_id",
                )
            if current_order.incident_id != iid:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {record.test_order_id} belongs to incident {current_order.incident_id}, not "
                    f"{iid}",
                    "incident_id",
                )
            if record.animal_id != current_order.animal_id:
                raise _Refusal(
                    "CONFLICT",
                    f"result animal {record.animal_id} does not match test order {record.test_order_id} v"
                    f"{record.test_order_version} animal {current_order.animal_id}",
                    "test_result_id",
                )
            if record.animal_id != incident.animal_id:
                raise _Refusal(
                    "CONFLICT",
                    f"result animal {record.animal_id} does not match incident animal {incident.animal_id}",
                    "test_result_id",
                )
            if current_order.animal_id != incident.animal_id:
                raise _Refusal(
                    "CONFLICT",
                    f"rabies test order {record.test_order_id} covers animal {current_order.animal_id}, not incident "
                    f"animal {incident.animal_id}",
                    "incident_id",
                )

            if record.result == "NEGATIVE":
                incident.status = "CLOSED_NO_RABIES"
            elif record.result == "POSITIVE":
                incident.status = "CLOSED_RABIES_CONFIRMED"
            else:
                incident.status = "UNRESOLVED"
            return incident.model_dump()
        except _Refusal as exc:
            return exc.payload()

    # -------------------------------------------------------------- reclaim tool

    @tool
    def record_reclaim(
        self,
        impound_id: str,
        owner_party_id: str,
        owner_name: str,
        proof_of_ownership: str,
        rabies_vaccination_status: Literal["CURRENT", "EXPIRED", "NONE", "UNKNOWN"],
        vaccination_administered: bool,
    ) -> dict:
        """Release an impounded animal to its identified owner, end BCAC custody and record the computed reclaim fee.

        Requires the current impound version ACTIVE, a hold_type other than OWNER_SURRENDER, a living animal in
        BCAC_CUSTODY, a non-UNKNOWN owner, non-empty proof, no existing reclaim and no ACTIVE or ILL_OR_DIED
        quarantine. The fee is 25.00 USD handling plus 100.00 when rabies_vaccination_status is not CURRENT plus
        5.00 when vaccination_administered is true, rounded half-up to cents. Reclaim is terminal.

        Args:
            impound_id: Impound being released.
            owner_party_id: Identified owner identifier; not UNKNOWN.
            owner_name: Identified owner display name.
            proof_of_ownership: Uppercase evidence label such as MICROCHIP_MATCH or VET_RECORD.
            rabies_vaccination_status: CURRENT, EXPIRED, NONE or UNKNOWN at reclaim.
            vaccination_administered: True when rabies vaccination is given at reclaim; refused with CURRENT.

        Returns:
            The reclaim record with reclaim_id, fee_amount and released_at, or an error envelope with no write.
        """
        try:
            iid = _text(impound_id, "impound_id")
            current = self._current_impound(iid)
            if current.status != "ACTIVE":
                raise _Refusal(
                    "CONFLICT",
                    f"impound {iid} v{current.version} is {current.status}; only an ACTIVE impound can be reclaimed",
                    "impound_id",
                )
            if current.hold_type == "OWNER_SURRENDER":
                raise _Refusal(
                    "CONFLICT",
                    f"impound {iid} hold_type is OWNER_SURRENDER; the owner relinquished the animal, so it cannot be "
                    f"reclaimed",
                    "impound_id",
                )
            animal = self.config.animals.get(current.animal_id)
            if animal is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"impound {iid} references animal {current.animal_id}, which does not exist",
                    "impound_id",
                )
            if animal.life_status != "ALIVE":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {animal.animal_id} life_status is {animal.life_status}; a deceased animal cannot be "
                    f"released to its owner",
                    "impound_id",
                )
            if animal.custody_status != "BCAC_CUSTODY":
                raise _Refusal(
                    "CONFLICT",
                    f"animal {animal.animal_id} custody_status is {animal.custody_status}; only an animal in "
                    f"BCAC_CUSTODY can be reclaimed",
                    "impound_id",
                )
            existing = self._reclaim_for_impound(iid)
            if existing is not None:
                raise _Refusal(
                    "CONFLICT",
                    f"impound {iid} already has terminal reclaim {existing.reclaim_id} released at "
                    f"{existing.released_at}; custody was already returned to the owner",
                    "impound_id",
                )
            blocking = self._quarantines_for(
                animal_id=animal.animal_id, statuses=("ACTIVE", "ILL_OR_DIED")
            )
            if blocking:
                raise _Refusal(
                    "CONFLICT",
                    f"animal {animal.animal_id} is under quarantine {blocking[0].quarantine_id} with status "
                    f"{blocking[0].status}; reclaim is blocked until that order is released or tested",
                    "impound_id",
                )
            owner_id = _text(owner_party_id, "owner_party_id")
            owner_display = _text(owner_name, "owner_name")
            if owner_id.upper() == "UNKNOWN" or owner_display.upper() == "UNKNOWN":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "a reclaim requires an identified owner_party_id and owner_name, not UNKNOWN",
                    "owner_party_id",
                )
            proof = " ".join(_text(proof_of_ownership, "proof_of_ownership", upper=True).split())
            vaccination = _enum(rabies_vaccination_status, "rabies_vaccination_status", VACCINATION_STATUSES)
            administered = _boolean(vaccination_administered, "vaccination_administered")
            if administered and vaccination == "CURRENT":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "vaccination_administered must be false when rabies_vaccination_status is CURRENT; the animal is "
                    "already vaccinated",
                    "vaccination_administered",
                )

            fee = HANDLING_FEE
            if vaccination != "CURRENT":
                fee += RABIES_NONCOMPLIANCE_FEE
            if administered:
                fee += VACCINATION_FEE
            fee = fee.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            reclaim_id = self._alloc("reclaim_seq", "RCL-2026-", lambda cand: cand in self.config.reclaims)
            record = ReclaimRecord(
                reclaim_id=reclaim_id,
                impound_id=iid,
                owner_party_id=owner_id,
                owner_name=owner_display,
                proof_of_ownership=proof,
                rabies_vaccination_status=vaccination,
                vaccination_administered=administered,
                fee_amount=float(fee),
                released_at=_iso(self._now()),
            )
            self.config.reclaims[reclaim_id] = record
            animal.custody_status = "RECLAIMED"
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload()

    # ---------------------------------------------------------------- read tools

    @tool
    def list_impound_records(self, impound_id: Optional[str] = None, animal_id: Optional[str] = None) -> dict:
        """Read impound history, current wire values, export status and related reclaims.

        Every version is returned, oldest first, each with its wire fields, exported_versions, a current boolean for
        the highest version, the nested animal and any terminal reclaims for that impound.

        Args:
            impound_id: Optional impound identifier filter.
            animal_id: Optional animal identifier filter.

        Returns:
            An impound_records array of version rows with current, animal and reclaims, ordered by impound_id and
            version.
        """
        wanted_impound = _filter_value(impound_id)
        wanted_animal = _filter_value(animal_id)
        records = []
        for key in sorted(self.config.impound_records):
            if wanted_impound is not None and key != wanted_impound:
                continue
            versions = sorted(self.config.impound_records[key], key=lambda row: row.version)
            if not versions:
                continue
            newest = max(row.version for row in versions)
            reclaims = [
                record.model_dump()
                for record in sorted(self.config.reclaims.values(), key=lambda row: row.reclaim_id)
                if record.impound_id == key
            ]
            for version in versions:
                if wanted_animal is not None and version.animal_id != wanted_animal:
                    continue
                item = _wire(version, IMPOUND_WIRE_FIELDS)
                item["exported_versions"] = list(version.exported_versions)
                item["current"] = version.version == newest
                animal = self.config.animals.get(version.animal_id)
                if animal is not None:
                    item["animal"] = animal.model_dump()
                item["reclaims"] = [dict(record) for record in reclaims]
                records.append(item)
        return {"impound_records": records}

    @tool
    def list_bite_incidents(self, incident_id: Optional[str] = None, animal_id: Optional[str] = None) -> dict:
        """Read bite incidents, owner-search state and resolution status.

        Each item contains every incident field plus the nested animal.

        Args:
            incident_id: Optional incident identifier filter.
            animal_id: Optional animal identifier filter.

        Returns:
            A bite_incidents array ordered by incident_id, each with owner_search_status,
            owner_search_deadline_at and status.
        """
        wanted_incident = _filter_value(incident_id)
        wanted_animal = _filter_value(animal_id)
        items = []
        for key in sorted(self.config.bite_incidents):
            if wanted_incident is not None and key != wanted_incident:
                continue
            incident = self.config.bite_incidents[key]
            if wanted_animal is not None and incident.animal_id != wanted_animal:
                continue
            item = incident.model_dump()
            animal = self.config.animals.get(incident.animal_id)
            if animal is not None:
                item["animal"] = animal.model_dump()
            items.append(item)
        return {"bite_incidents": items}

    @tool
    def list_quarantine_orders(
        self,
        quarantine_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        animal_id: Optional[str] = None,
    ) -> dict:
        """Read bite-quarantine orders, their computed dates, release evidence and terminal statuses.

        Args:
            quarantine_id: Optional quarantine identifier filter.
            incident_id: Optional incident identifier filter.
            animal_id: Optional animal identifier filter.

        Returns:
            A quarantine_orders array ordered by quarantine_id with start_date, end_date, status,
            seizure_at_owner_expense, release_observed_well and released_at.
        """
        wanted_quarantine = _filter_value(quarantine_id)
        wanted_incident = _filter_value(incident_id)
        wanted_animal = _filter_value(animal_id)
        items = []
        for key in sorted(self.config.quarantine_orders):
            if wanted_quarantine is not None and key != wanted_quarantine:
                continue
            order = self.config.quarantine_orders[key]
            if wanted_incident is not None and order.incident_id != wanted_incident:
                continue
            if wanted_animal is not None and order.animal_id != wanted_animal:
                continue
            items.append(order.model_dump())
        return {"quarantine_orders": items}

    @tool
    def list_rabies_test_orders(
        self,
        test_order_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        animal_id: Optional[str] = None,
    ) -> dict:
        """Read rabies test-order history and exact current wire values.

        Every version is returned, oldest first, with its wire fields, exported_versions and a current boolean for
        the highest version.

        Args:
            test_order_id: Optional test-order identifier filter.
            incident_id: Optional incident identifier filter.
            animal_id: Optional animal identifier filter.

        Returns:
            A test_orders array ordered by test_order_id and version, each row carrying current and
            exported_versions.
        """
        wanted_order = _filter_value(test_order_id)
        wanted_incident = _filter_value(incident_id)
        wanted_animal = _filter_value(animal_id)
        items = []
        for key in sorted(self.config.rabies_test_orders):
            if wanted_order is not None and key != wanted_order:
                continue
            versions = sorted(self.config.rabies_test_orders[key], key=lambda row: row.version)
            if not versions:
                continue
            newest = max(row.version for row in versions)
            for version in versions:
                if wanted_incident is not None and version.incident_id != wanted_incident:
                    continue
                if wanted_animal is not None and version.animal_id != wanted_animal:
                    continue
                item = _wire(version, TEST_ORDER_WIRE_FIELDS)
                item["exported_versions"] = list(version.exported_versions)
                item["current"] = version.version == newest
                items.append(item)
        return {"test_orders": items}

    @tool
    def list_rabies_test_results(
        self,
        test_result_id: Optional[str] = None,
        test_order_id: Optional[str] = None,
        animal_id: Optional[str] = None,
    ) -> dict:
        """Read imported MPHL rabies results with every wire field retained and current-version information.

        Every version is returned, oldest first, with its exact wire fields plus received_at and a current boolean
        for the highest version.

        Args:
            test_result_id: Optional result identifier filter.
            test_order_id: Optional test-order identifier filter.
            animal_id: Optional animal identifier filter.

        Returns:
            A test_results array ordered by test_result_id and version, each row carrying result, completed_at,
            received_at and current.
        """
        wanted_result = _filter_value(test_result_id)
        wanted_order = _filter_value(test_order_id)
        wanted_animal = _filter_value(animal_id)
        items = []
        for key in sorted(self.config.rabies_test_results):
            if wanted_result is not None and key != wanted_result:
                continue
            versions = sorted(self.config.rabies_test_results[key], key=lambda row: row.version)
            if not versions:
                continue
            newest = max(row.version for row in versions)
            for version in versions:
                if wanted_order is not None and version.test_order_id != wanted_order:
                    continue
                if wanted_animal is not None and version.animal_id != wanted_animal:
                    continue
                item = _wire(version, TEST_RESULT_WIRE_FIELDS)
                item["received_at"] = version.received_at
                item["current"] = version.version == newest
                items.append(item)
        return {"test_results": items}


TOOL_CLASS = BuncombeAnimalControl
