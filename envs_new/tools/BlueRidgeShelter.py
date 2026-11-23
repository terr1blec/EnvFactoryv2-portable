"""Blue Ridge Animal Shelter (BRAS) operations console, Buncombe County, North Carolina."""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - depends on host tzdata
    from zoneinfo import ZoneInfo

    _EASTERN_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN_TZ = None

SPECIES = ("DOG", "CAT", "OTHER", "BAT")
SEXES = ("MALE", "FEMALE", "UNKNOWN")
INTAKE_REASONS = ("STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER")
HOLD_TYPES = ("STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED")
PRIORITIES = ("ROUTINE", "PRIORITY")
REQUESTED_SERVICES = ("SPAY_NEUTER", "VACCINATION", "HEALTH_CERTIFICATE", "DENTAL", "TREATMENT")
PROCEDURES = ("SPAY", "NEUTER", "VACCINATION", "DENTAL", "TREATMENT")
FINDINGS = ("HEALTHY", "NEEDS_TREATMENT", "UNFIT")
TRANSFER_REASONS = ("BEHAVIOR", "MEDICAL", "CAPACITY", "OTHER")
DECISIONS = ("ACCEPTED", "DECLINED")
STATUSES = ("ACTIVE", "VOID")
PLACEMENT_TYPES = ("FOSTER", "ADOPTION")
SITES = ("BCAC-HQ", "BRAS-MAIN", "FBVC-CLINIC", "MPHL-LAB")
SHELTER_ID = "BRAS"
SETTLE_IN_CUSTODY = timedelta(hours=72)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_CLEARANCE_ORDER = (
    "NO_ACTIVE_INTAKE",
    "IMPOUND_NOT_CURRENT_ACTIVE",
    "HOLD_NOT_RELEASED",
    "NO_CURRENT_EXAM_REQUEST",
    "NO_CURRENT_EXAM_REPORT",
    "EXAM_NOT_FIT",
    "EXAM_UNFIT",
    "ADOPTION_NEEDS_TREATMENT",
    "ACTIVE_PLACEMENT",
    "TRANSFER_ACCEPTED",
    "RESCUE_CUSTODY_PASSED",
)


# --------------------------------------------------------------------------- time helpers
def _parse_ts(value) -> datetime:
    """Parse an ISO 8601 timestamp that must carry a UTC offset; return an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 string")
    text = value.strip()
    if not text:
        raise ValueError("timestamp must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset, e.g. 2026-06-15T13:00:00Z")
    return dt.astimezone(timezone.utc)


def _parse_date(value) -> date:
    """Parse a local America/New_York calendar date in YYYY-MM-DD form."""
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    return datetime.strptime(value.strip(), "%Y-%m-%d").date()


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _fallback_offset(dt_utc: datetime) -> timedelta:
    year = dt_utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0)).replace(tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0)).replace(tzinfo=timezone.utc)
    if dst_start <= dt_utc < dst_end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _eastern_offset(dt_utc: datetime) -> timedelta:
    if _EASTERN_TZ is not None:
        offset = dt_utc.astimezone(_EASTERN_TZ).utcoffset()
        return offset if offset is not None else timedelta(0)
    return _fallback_offset(dt_utc)


def _local_date(dt_utc: datetime) -> date:
    return (dt_utc + _eastern_offset(dt_utc)).date()


def _local_midnight_utc(d: date) -> datetime:
    probe = datetime(d.year, d.month, d.day, 12, 0, tzinfo=timezone.utc)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc) - _eastern_offset(probe)


def _deadline_end(d: date) -> datetime:
    """UTC instant at which a local calendar date deadline has fully expired."""
    return _local_midnight_utc(d + timedelta(days=1))


def _safe_ts(value) -> datetime:
    try:
        return _parse_ts(value)
    except Exception:
        return _EPOCH


def _numeric_suffix(business_id: str) -> int:
    match = re.search(r"(\d+)$", business_id or "")
    return int(match.group(1)) if match else 0


def _first_available_date(hold_type: str, intake_at: str, held_until: str) -> date:
    """First local date on which the animal may lawfully be placed or offered for transfer."""
    if hold_type == "OWNER_SURRENDER":
        return _local_date(_parse_ts(intake_at))
    return _parse_date(held_until) + timedelta(days=1)


# --------------------------------------------------------------------------- schema
class SaferResponses(BaseModel):
    restraint_touch: Literal["COMFORTABLE", "TOLERANT", "STRESSED"] = Field(
        default="TOLERANT", description="SAFER item 1: comfort with restraint and touch.")
    new_experience: Literal["COMFORTABLE", "TOLERANT", "STRESSED"] = Field(
        default="TOLERANT", description="SAFER item 2: reaction to new experiences.")
    movement_sound: Literal["COMFORTABLE", "TOLERANT", "STRESSED"] = Field(
        default="TOLERANT", description="SAFER item 3: reaction to movement and sound.")
    bite_inhibition: Literal["APPROPRIATE", "GUARDED", "POOR"] = Field(
        default="APPROPRIATE", description="SAFER item 4: bite inhibition.")
    food_behavior: Literal["RELAXED", "GUARDED", "RESOURCE_GUARDS"] = Field(
        default="RELAXED", description="SAFER item 5: behavior around food.")
    toy_behavior: Literal["RELAXED", "GUARDED", "RESOURCE_GUARDS"] = Field(
        default="RELAXED", description="SAFER item 6: behavior around toys.")
    dog_arousal: Literal["LOW", "MODERATE", "HIGH"] = Field(
        default="LOW", description="SAFER item 7: arousal toward other dogs.")


class ReceivedImpoundRecord(BaseModel):
    """Verbatim BCAC impound wire stored at BRAS."""

    impound_id: str = Field(default="", description="BCAC business ID, e.g. IMP-2026-0041.")
    version: int = Field(default=1, ge=1, description="Integer starting at 1; highest version is current.")
    animal_id: str = Field(default="", description="BCAC animal business ID, e.g. ANI-2026-0188.")
    species: Literal["DOG", "CAT", "OTHER", "BAT"] = Field(default="DOG", description="Species code.")
    sex: Literal["MALE", "FEMALE", "UNKNOWN"] = Field(default="UNKNOWN", description="Sex code.")
    breed: str = Field(default="", description="Free-text uppercase breed label.")
    color: str = Field(default="", description="Free-text uppercase color label.")
    weight_lb: float = Field(default=0.0, ge=0, description="Decimal pounds as received; never rounded.")
    age_weeks: int = Field(default=0, ge=0, description="Integer weeks of age.")
    microchip_id: str = Field(default="NONE", description="Microchip string, or NONE when absent.")
    intake_reason: Literal["STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER"] = Field(
        default="STRAY", description="Intake reason code.")
    hold_type: Literal["STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED"] = Field(
        default="STRAY_HOLD", description="Hold type code.")
    intake_location: Literal["BCAC-HQ", "BRAS-MAIN", "FBVC-CLINIC", "MPHL-LAB"] = Field(
        default="BCAC-HQ", description="Site ID where animal control took the animal in.")
    intake_at: str = Field(default="", description="ISO 8601 UTC timestamp of BCAC intake.")
    held_until: str = Field(default="", description="Local date; hold inclusive through 23:59:59 local.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity, not custody.")


class KennelIntake(BaseModel):
    """BRAS custody and kennel record opened from a current BCAC impound wire."""

    intake_id: str = Field(default="", description="Local BRAS ID, e.g. KIN-2026-0003.")
    animal_id: str = Field(default="", description="Animal business ID copied from the impound wire.")
    impound_id: str = Field(default="", description="Impound business ID used to open this intake.")
    impound_version: int = Field(default=1, ge=1, description="Impound version used to open this intake.")
    species: Literal["DOG", "CAT", "OTHER", "BAT"] = Field(default="DOG", description="Copied species code.")
    sex: Literal["MALE", "FEMALE", "UNKNOWN"] = Field(default="UNKNOWN", description="Copied sex code.")
    breed: str = Field(default="", description="Copied uppercase breed label.")
    color: str = Field(default="", description="Copied uppercase color label.")
    weight_lb: float = Field(default=0.0, ge=0, description="Decimal pounds copied from the impound.")
    age_weeks: int = Field(default=0, ge=0, description="Integer weeks copied from the impound.")
    microchip_id: str = Field(default="NONE", description="Copied microchip string or NONE.")
    intake_reason: Literal["STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER"] = Field(
        default="STRAY", description="Copied intake reason code.")
    hold_type: Literal["STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED"] = Field(
        default="STRAY_HOLD", description="Hold type as of intake; current hold gates use the current impound.")
    held_until: str = Field(default="", description="Hold-release date as of intake.")
    intake_at: str = Field(default="", description="ISO 8601 UTC timestamp when BRAS custody starts.")
    kennel_unit: str = Field(default="", description="Local BRAS-MAIN kennel or ward assignment.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity, not custody.")


class BehavioralEvaluation(BaseModel):
    """Local SAFER-based behavioral assessment of an animal in BRAS custody."""

    evaluation_id: str = Field(default="", description="Local BRAS ID, e.g. BEH-2026-0004.")
    version: int = Field(default=1, ge=1, description="Integer starting at 1; highest version is current.")
    animal_id: str = Field(default="", description="Animal evaluated.")
    intake_id: str = Field(default="", description="KennelIntake under which the evaluation was recorded.")
    evaluation_at: str = Field(default="", description="ISO 8601 UTC timestamp, at least 72 hours after intake.")
    assessor: str = Field(default="", description="BRAS staff name or initials.")
    safer_responses: SaferResponses = Field(default_factory=SaferResponses, description="Seven SAFER item responses.")
    disposition: Literal["LOW_RISK", "MODERATE_RISK", "HIGH_RISK"] = Field(
        default="LOW_RISK", description="Overall behavioral disposition.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity.")


class ExamRequest(BaseModel):
    """Versioned outbound wire BRAS sends to FBVC."""

    exam_request_id: str = Field(default="", description="BRAS business ID, e.g. EXR-2026-0016.")
    version: int = Field(default=1, ge=1, description="Integer starting at 1; highest version is current.")
    animal_id: str = Field(default="", description="Animal to be examined.")
    shelter_id: str = Field(default=SHELTER_ID, description="Always BRAS.")
    species: Literal["DOG", "CAT", "OTHER", "BAT"] = Field(default="DOG", description="Derived from the impound.")
    requested_services: List[Literal["SPAY_NEUTER", "VACCINATION", "HEALTH_CERTIFICATE", "DENTAL", "TREATMENT"]] = Field(
        default_factory=list, description="Requested service codes from the shared closed set.")
    bite_quarantine: bool = Field(default=False, description="True iff current impound hold is BITE_QUARANTINE.")
    requested_at: str = Field(default="", description="ISO 8601 UTC request time; preserved on correction.")
    priority: Literal["ROUTINE", "PRIORITY"] = Field(default="ROUTINE", description="Priority code.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity.")


class ReceivedExamReport(BaseModel):
    """Verbatim FBVC exam report stored at BRAS."""

    exam_report_id: str = Field(default="", description="FBVC business ID, e.g. EXRPT-2026-0019.")
    version: int = Field(default=1, ge=1, description="Integer starting at 1; highest version is current.")
    exam_request_id: str = Field(default="", description="ExamRequest business ID this report answers.")
    exam_request_version: int = Field(default=1, ge=1, description="Exact ExamRequest version answered.")
    animal_id: str = Field(default="", description="Animal examined; must match the named request.")
    exam_at: str = Field(default="", description="ISO 8601 UTC exam time; preserved on correction.")
    procedures: List[Literal["SPAY", "NEUTER", "VACCINATION", "DENTAL", "TREATMENT"]] = Field(
        default_factory=list, description="Procedure codes performed from the shared closed set.")
    findings: Literal["HEALTHY", "NEEDS_TREATMENT", "UNFIT"] = Field(
        default="HEALTHY", description="Clinical finding code.")
    weight_lb: float = Field(default=0.0, ge=0, description="Decimal pounds measured at exam; never rounded.")
    fit_for_adoption: bool = Field(default=False, description="Clinical opinion, not adoption approval.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity.")


class TransferOffer(BaseModel):
    """Versioned outbound wire BRAS sends to WNCRP."""

    transfer_offer_id: str = Field(default="", description="BRAS business ID, e.g. TRO-2026-0009.")
    version: int = Field(default=1, ge=1, description="Integer starting at 1; highest version is current.")
    animal_id: str = Field(default="", description="Animal offered.")
    shelter_id: str = Field(default=SHELTER_ID, description="Always BRAS.")
    species: Literal["DOG", "CAT", "OTHER", "BAT"] = Field(default="DOG", description="Derived from the impound.")
    sex: Literal["MALE", "FEMALE", "UNKNOWN"] = Field(default="UNKNOWN", description="Derived from the impound.")
    breed: str = Field(default="", description="Derived uppercase breed label.")
    age_weeks: int = Field(default=0, ge=0, description="Derived integer weeks.")
    weight_lb: float = Field(default=0.0, ge=0, description="Exam weight when current, otherwise impound weight.")
    reason: Literal["BEHAVIOR", "MEDICAL", "CAPACITY", "OTHER"] = Field(
        default="CAPACITY", description="Transfer reason code.")
    available_at: str = Field(default="", description="Local date on or after first lawful availability.")
    expires_at: str = Field(default="", description="Local date after available_at, inclusive through 23:59:59.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity.")


class ReceivedTransferAcceptance(BaseModel):
    """Verbatim WNCRP transfer decision stored at BRAS."""

    transfer_acceptance_id: str = Field(default="", description="WNCRP business ID, e.g. TRA-2026-0012.")
    version: int = Field(default=1, ge=1, description="Integer starting at 1; highest version is current.")
    transfer_offer_id: str = Field(default="", description="TransferOffer business ID answered.")
    transfer_offer_version: int = Field(default=1, ge=1, description="Exact TransferOffer version answered.")
    animal_id: str = Field(default="", description="Animal covered; must match the named offer.")
    decision: Literal["ACCEPTED", "DECLINED"] = Field(default="DECLINED", description="Decision code.")
    custody_effective_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC custody instant for ACTIVE ACCEPTED; null otherwise.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity.")


class PlacementRecord(BaseModel):
    """Local foster or adoption placement recorded against clinical clearance evidence."""

    placement_id: str = Field(default="", description="Local BRAS ID, e.g. PLC-2026-0001.")
    animal_id: str = Field(default="", description="Animal placed.")
    intake_id: str = Field(default="", description="Open KennelIntake used for clearance.")
    placement_type: Literal["FOSTER", "ADOPTION"] = Field(default="FOSTER", description="Placement type.")
    counterparty: str = Field(default="", description="Local foster household or adopter name.")
    placement_date: str = Field(default="", description="Local America/New_York date of placement.")
    exam_request_id: str = Field(default="", description="ExamRequest business ID used for clearance.")
    exam_request_version: int = Field(default=1, ge=1, description="Exact ExamRequest version used.")
    exam_report_id: str = Field(default="", description="ReceivedExamReport business ID used for clearance.")
    exam_report_version: int = Field(default=1, ge=1, description="Exact exam report version used.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="Record validity.")


# --------------------------------------------------------------------------- opening fixtures
def _opening_impounds() -> Dict[str, ReceivedImpoundRecord]:
    rows = [
        dict(impound_id="IMP-2026-0028", version=1, animal_id="ANI-2026-0175", species="DOG", sex="FEMALE",
             breed="LABRADOR_MIX", color="YELLOW", weight_lb=55.0, age_weeks=130, microchip_id="985141000123111",
             intake_reason="OWNER_SURRENDER", hold_type="OWNER_SURRENDER", intake_location="BCAC-HQ",
             intake_at="2026-06-11T16:20:00Z", held_until="2026-06-11", status="ACTIVE"),
        dict(impound_id="IMP-2026-0030", version=1, animal_id="ANI-2026-0162", species="DOG", sex="MALE",
             breed="HOUND_MIX", color="TRICOLOR", weight_lb=48.0, age_weeks=156, microchip_id="NONE",
             intake_reason="STRAY", hold_type="STRAY_HOLD", intake_location="BCAC-HQ",
             intake_at="2026-06-02T15:40:00Z", held_until="2026-06-09", status="ACTIVE"),
        dict(impound_id="IMP-2026-0041", version=1, animal_id="ANI-2026-0188", species="DOG", sex="FEMALE",
             breed="MIXED", color="BROWN_WHITE", weight_lb=38.5, age_weeks=104, microchip_id="NONE",
             intake_reason="STRAY", hold_type="STRAY_HOLD", intake_location="BCAC-HQ",
             intake_at="2026-06-15T12:10:00Z", held_until="2026-06-22", status="ACTIVE"),
    ]
    return {f"{row['impound_id']}@{row['version']}": ReceivedImpoundRecord(**row) for row in rows}


def _opening_intakes() -> Dict[str, KennelIntake]:
    rows = [
        dict(intake_id="KIN-2026-0001", animal_id="ANI-2026-0175", impound_id="IMP-2026-0028", impound_version=1,
             species="DOG", sex="FEMALE", breed="LABRADOR_MIX", color="YELLOW", weight_lb=55.0, age_weeks=130,
             microchip_id="985141000123111", intake_reason="OWNER_SURRENDER", hold_type="OWNER_SURRENDER",
             held_until="2026-06-11", intake_at="2026-06-12T14:05:00Z", kennel_unit="BRAS-MAIN-K01",
             status="ACTIVE"),
        dict(intake_id="KIN-2026-0002", animal_id="ANI-2026-0162", impound_id="IMP-2026-0030", impound_version=1,
             species="DOG", sex="MALE", breed="HOUND_MIX", color="TRICOLOR", weight_lb=48.0, age_weeks=156,
             microchip_id="NONE", intake_reason="STRAY", hold_type="STRAY_HOLD", held_until="2026-06-09",
             intake_at="2026-06-02T18:15:00Z", kennel_unit="BRAS-MAIN-K04", status="ACTIVE"),
    ]
    return {row["intake_id"]: KennelIntake(**row) for row in rows}


def _opening_evaluations() -> Dict[str, BehavioralEvaluation]:
    rows = [
        dict(evaluation_id="BEH-2026-0001", version=1, animal_id="ANI-2026-0162", intake_id="KIN-2026-0002",
             evaluation_at="2026-06-08T15:30:00Z", assessor="J. HAMMOND",
             safer_responses=dict(restraint_touch="TOLERANT", new_experience="STRESSED",
                                  movement_sound="TOLERANT", bite_inhibition="GUARDED",
                                  food_behavior="RELAXED", toy_behavior="GUARDED", dog_arousal="MODERATE"),
             disposition="MODERATE_RISK", status="ACTIVE"),
    ]
    return {f"{row['evaluation_id']}@{row['version']}": BehavioralEvaluation(**row) for row in rows}


def _opening_exam_requests() -> Dict[str, ExamRequest]:
    rows = [
        dict(exam_request_id="EXR-2026-0016", version=1, animal_id="ANI-2026-0175", shelter_id="BRAS",
             species="DOG", requested_services=["SPAY_NEUTER", "HEALTH_CERTIFICATE"], bite_quarantine=False,
             requested_at="2026-06-15T12:45:00Z", priority="ROUTINE", status="ACTIVE"),
    ]
    return {f"{row['exam_request_id']}@{row['version']}": ExamRequest(**row) for row in rows}


def _opening_transfer_offers() -> Dict[str, TransferOffer]:
    rows = [
        dict(transfer_offer_id="TRO-2026-0009", version=2, animal_id="ANI-2026-0162", shelter_id="BRAS",
             species="DOG", sex="MALE", breed="HOUND_MIX", age_weeks=156, weight_lb=48.0, reason="BEHAVIOR",
             available_at="2026-06-16", expires_at="2026-06-23", status="ACTIVE"),
    ]
    return {f"{row['transfer_offer_id']}@{row['version']}": TransferOffer(**row) for row in rows}


class MainModel(BaseModel):
    """Complete Blue Ridge Animal Shelter console state."""

    current_time: str = Field(default="2026-06-15T13:00:00+00:00",
                              description="ISO 8601 UTC clock owned by the runtime; tools never advance it.")
    received_impounds: Dict[str, ReceivedImpoundRecord] = Field(
        default_factory=_opening_impounds, description="BCAC impound wires keyed by impound_id@version.")
    kennel_intakes: Dict[str, KennelIntake] = Field(
        default_factory=_opening_intakes, description="BRAS kennel intakes keyed by intake_id.")
    behavioral_evaluations: Dict[str, BehavioralEvaluation] = Field(
        default_factory=_opening_evaluations, description="SAFER evaluations keyed by evaluation_id@version.")
    exam_requests: Dict[str, ExamRequest] = Field(
        default_factory=_opening_exam_requests, description="Sent FBVC exam requests keyed by exam_request_id@version.")
    received_exam_reports: Dict[str, ReceivedExamReport] = Field(
        default_factory=dict, description="FBVC exam reports keyed by exam_report_id@version.")
    transfer_offers: Dict[str, TransferOffer] = Field(
        default_factory=_opening_transfer_offers, description="Sent WNCRP offers keyed by transfer_offer_id@version.")
    transfer_acceptances: Dict[str, ReceivedTransferAcceptance] = Field(
        default_factory=dict, description="WNCRP decisions keyed by transfer_acceptance_id@version.")
    placements: Dict[str, PlacementRecord] = Field(
        default_factory=dict, description="Local foster/adoption placements keyed by placement_id.")
    kennel_intake_seq: int = Field(default=2, ge=0, description="Last issued KIN-2026-#### number.")
    placement_seq: int = Field(default=0, ge=0, description="Last issued PLC-2026-#### number.")


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/received_impounds",
        "/kennel_intakes",
        "/behavioral_evaluations",
        "/exam_requests",
        "/received_exam_reports",
        "/transfer_offers",
        "/transfer_acceptances",
        "/placements",
        "/kennel_intake_seq",
        "/placement_seq",
    ],
    "advance": [],
    "protected": [
        "/received_impounds/*/impound_id",
        "/received_impounds/*/version",
        "/kennel_intakes/*/intake_id",
        "/behavioral_evaluations/*/evaluation_id",
        "/exam_requests/*/exam_request_id",
        "/received_exam_reports/*/exam_report_id",
        "/transfer_offers/*/transfer_offer_id",
        "/transfer_acceptances/*/transfer_acceptance_id",
        "/placements/*/placement_id",
    ],
    "collections": {
        "/kennel_intakes": {"key": "intake_id", "counter": "/kennel_intake_seq", "counter_prefix": "KIN-2026-"},
        "/placements": {"key": "placement_id", "counter": "/placement_seq", "counter_prefix": "PLC-2026-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Verify the record links a Seed/Advance edit could break; never mutates its inputs."""
    impounds = after.get("received_impounds") or {}
    intakes = after.get("kennel_intakes") or {}
    evaluations = after.get("behavioral_evaluations") or {}
    exam_requests = after.get("exam_requests") or {}
    exam_reports = after.get("received_exam_reports") or {}
    offers = after.get("transfer_offers") or {}
    acceptances = after.get("transfer_acceptances") or {}
    placements = after.get("placements") or {}

    def find(collection: dict, id_field: str, business_id, version=None):
        for record in collection.values():
            if record.get(id_field) != business_id:
                continue
            if version is not None and record.get("version") != version:
                continue
            return record
        return None

    for intake in intakes.values():
        impound = find(impounds, "impound_id", intake.get("impound_id"), intake.get("impound_version"))
        if impound is None:
            raise ValueError(
                "KennelIntake {0} cites impound {1} version {2}, which is not stored; seed that received "
                "impound version first.".format(intake.get("intake_id"), intake.get("impound_id"),
                                                intake.get("impound_version")))
        if intake.get("animal_id") != impound.get("animal_id"):
            raise ValueError(
                "KennelIntake {0} animal_id {1} must equal impound {2} version {3} animal_id {4}.".format(
                    intake.get("intake_id"), intake.get("animal_id"), impound.get("impound_id"),
                    impound.get("version"), impound.get("animal_id")))
        if _parse_ts(intake.get("intake_at")) < _parse_ts(impound.get("intake_at")):
            raise ValueError(
                "KennelIntake {0} intake_at {1} must be at or after impound intake_at {2}.".format(
                    intake.get("intake_id"), intake.get("intake_at"), impound.get("intake_at")))

    for evaluation in evaluations.values():
        intake = intakes.get(evaluation.get("intake_id"))
        if intake is None:
            raise ValueError(
                "BehavioralEvaluation {0} version {1} cites kennel intake {2}, which is not stored.".format(
                    evaluation.get("evaluation_id"), evaluation.get("version"), evaluation.get("intake_id")))
        if evaluation.get("animal_id") != intake.get("animal_id"):
            raise ValueError(
                "BehavioralEvaluation {0} animal_id {1} must equal KennelIntake {2} animal_id {3}.".format(
                    evaluation.get("evaluation_id"), evaluation.get("animal_id"), intake.get("intake_id"),
                    intake.get("animal_id")))
        earliest = _parse_ts(intake.get("intake_at")) + SETTLE_IN_CUSTODY
        if _parse_ts(evaluation.get("evaluation_at")) < earliest:
            raise ValueError(
                "BehavioralEvaluation {0} evaluation_at {1} must be at least 72 hours after KennelIntake {2} "
                "intake_at {3}.".format(evaluation.get("evaluation_id"), evaluation.get("evaluation_at"),
                                        intake.get("intake_id"), intake.get("intake_at")))

    intake_animals = {intake.get("animal_id") for intake in intakes.values()}

    for request in exam_requests.values():
        if request.get("shelter_id") != SHELTER_ID:
            raise ValueError(
                "ExamRequest {0} version {1} shelter_id must be BRAS.".format(request.get("exam_request_id"),
                                                                            request.get("version")))
        if request.get("animal_id") not in intake_animals:
            raise ValueError(
                "ExamRequest {0} animal_id {1} has no kennel intake; seed the intake that authorised it.".format(
                    request.get("exam_request_id"), request.get("animal_id")))
        if not request.get("requested_services"):
            raise ValueError(
                "ExamRequest {0} version {1} needs at least one requested service.".format(
                    request.get("exam_request_id"), request.get("version")))

    for report in exam_reports.values():
        request = find(exam_requests, "exam_request_id", report.get("exam_request_id"),
                       report.get("exam_request_version"))
        if request is None:
            raise ValueError(
                "ExamReport {0} version {1} answers exam request {2} version {3}, which BRAS never sent.".format(
                    report.get("exam_report_id"), report.get("version"), report.get("exam_request_id"),
                    report.get("exam_request_version")))
        if report.get("animal_id") != request.get("animal_id"):
            raise ValueError(
                "ExamReport {0} animal_id {1} must equal exam request {2} animal_id {3}.".format(
                    report.get("exam_report_id"), report.get("animal_id"), request.get("exam_request_id"),
                    request.get("animal_id")))

    for offer in offers.values():
        if offer.get("animal_id") not in intake_animals:
            raise ValueError(
                "TransferOffer {0} version {1} animal_id {2} has no kennel intake.".format(
                    offer.get("transfer_offer_id"), offer.get("version"), offer.get("animal_id")))
        if _parse_date(offer.get("expires_at")) <= _parse_date(offer.get("available_at")):
            raise ValueError(
                "TransferOffer {0} version {1} expires_at {2} must be after available_at {3}.".format(
                    offer.get("transfer_offer_id"), offer.get("version"), offer.get("expires_at"),
                    offer.get("available_at")))

    for acceptance in acceptances.values():
        offer = find(offers, "transfer_offer_id", acceptance.get("transfer_offer_id"),
                     acceptance.get("transfer_offer_version"))
        if offer is None:
            raise ValueError(
                "TransferAcceptance {0} version {1} answers transfer offer {2} version {3}, which BRAS never "
                "sent.".format(acceptance.get("transfer_acceptance_id"), acceptance.get("version"),
                               acceptance.get("transfer_offer_id"), acceptance.get("transfer_offer_version")))
        if acceptance.get("animal_id") != offer.get("animal_id"):
            raise ValueError(
                "TransferAcceptance {0} animal_id {1} must equal transfer offer {2} animal_id {3}.".format(
                    acceptance.get("transfer_acceptance_id"), acceptance.get("animal_id"),
                    offer.get("transfer_offer_id"), offer.get("animal_id")))
        custody = acceptance.get("custody_effective_at")
        if acceptance.get("status") == "ACTIVE" and acceptance.get("decision") == "ACCEPTED":
            if not custody:
                raise ValueError(
                    "TransferAcceptance {0} version {1} is ACTIVE ACCEPTED and needs custody_effective_at; "
                    "use null only for DECLINED or VOID.".format(acceptance.get("transfer_acceptance_id"),
                                                                 acceptance.get("version")))
        elif custody is not None:
            raise ValueError(
                "TransferAcceptance {0} version {1} carries decision {2} / status {3} and must have "
                "custody_effective_at null.".format(acceptance.get("transfer_acceptance_id"),
                                                    acceptance.get("version"), acceptance.get("decision"),
                                                    acceptance.get("status")))

    for placement in placements.values():
        intake = intakes.get(placement.get("intake_id"))
        if intake is None:
            raise ValueError(
                "PlacementRecord {0} cites kennel intake {1}, which is not stored.".format(
                    placement.get("placement_id"), placement.get("intake_id")))
        if placement.get("animal_id") != intake.get("animal_id"):
            raise ValueError(
                "PlacementRecord {0} animal_id {1} must equal KennelIntake {2} animal_id {3}.".format(
                    placement.get("placement_id"), placement.get("animal_id"), intake.get("intake_id"),
                    intake.get("animal_id")))
        report = find(exam_reports, "exam_report_id", placement.get("exam_report_id"),
                      placement.get("exam_report_version"))
        if report is None:
            raise ValueError(
                "PlacementRecord {0} cites exam report {1} version {2}, which is not stored.".format(
                    placement.get("placement_id"), placement.get("exam_report_id"),
                    placement.get("exam_report_version")))


class _Refusal(Exception):
    """Internal control-flow exception carrying a native refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


# --------------------------------------------------------------------------- environment
class BlueRidgeShelter:
    """Blue Ridge Animal Shelter's intake-and-placement console for Buncombe County, North Carolina."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- input guards
    @staticmethod
    def _need_str(value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("VALIDATION_ERROR", "{0} must be a non-empty string.".format(field), field)
        return value

    @staticmethod
    def _need_enum(value, field: str, allowed) -> str:
        if not isinstance(value, str) or value not in allowed:
            raise _Refusal("VALIDATION_ERROR", "{0} must be one of {1}.".format(field, ", ".join(allowed)), field)
        return value

    @staticmethod
    def _need_int(value, field: str, minimum: int = 1) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("VALIDATION_ERROR", "{0} must be an integer, not {1!r}.".format(field, value), field)
        if value < minimum:
            raise _Refusal("VALIDATION_ERROR", "{0} must be at least {1}.".format(field, minimum), field)
        return value

    @staticmethod
    def _need_number(value, field: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refusal("VALIDATION_ERROR",
                           "{0} must be a number of decimal pounds, not {1!r}.".format(field, value), field)
        number = float(value)
        if not math.isfinite(number):
            raise _Refusal("VALIDATION_ERROR", "{0} must be a finite number.".format(field), field)
        if number < 0:
            raise _Refusal("VALIDATION_ERROR", "{0} must not be negative.".format(field), field)
        return number

    @staticmethod
    def _need_bool(value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("VALIDATION_ERROR", "{0} must be true or false.".format(field), field)
        return value

    @staticmethod
    def _need_ts(value, field: str) -> datetime:
        try:
            return _parse_ts(value)
        except Exception:
            raise _Refusal("VALIDATION_ERROR",
                           "{0} must be an ISO 8601 UTC timestamp such as 2026-06-15T13:00:00Z.".format(field),
                           field)

    @staticmethod
    def _need_date(value, field: str) -> date:
        try:
            return _parse_date(value)
        except Exception:
            raise _Refusal("VALIDATION_ERROR",
                           "{0} must be a local America/New_York date in YYYY-MM-DD form.".format(field), field)

    @staticmethod
    def _need_codes(value, field: str, allowed, allow_empty: bool = False) -> List[str]:
        if not isinstance(value, list):
            raise _Refusal("VALIDATION_ERROR",
                           "{0} must be a list of codes from {1}.".format(field, ", ".join(allowed)), field)
        codes: List[str] = []
        for item in value:
            if not isinstance(item, str) or item not in allowed:
                raise _Refusal("VALIDATION_ERROR",
                               "{0} items must be codes from {1}; {2!r} is not accepted.".format(
                                   field, ", ".join(allowed), item), field)
            if item in codes:
                raise _Refusal("VALIDATION_ERROR", "{0} must not repeat {1}.".format(field, item), field)
            codes.append(item)
        if not codes and not allow_empty:
            raise _Refusal("VALIDATION_ERROR",
                           "{0} must contain at least one of {1}.".format(field, ", ".join(allowed)), field)
        return codes

    def _build(self, model_cls, **kwargs):
        try:
            return model_cls(**kwargs)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "record"
            raise _Refusal("VALIDATION_ERROR",
                           "Request was refused; no state changed. {0}: {1}".format(location, first.get("msg")),
                           location)

    def _install(self, data: dict) -> None:
        try:
            self.config = MainModel(**data)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "record"
            raise _Refusal("VALIDATION_ERROR",
                           "Request was refused; no state changed. {0}: {1}".format(location, first.get("msg")),
                           location)

    # ---------------------------------------------------------------- state helpers
    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _local_today(self) -> date:
        return _local_date(self._now())

    @staticmethod
    def _current_version(collection, id_field: str, business_id: str):
        best = None
        for record in collection.values():
            if getattr(record, id_field) != business_id:
                continue
            if best is None or record.version > best.version:
                best = record
        return best

    @staticmethod
    def _current_records(collection, id_field: str) -> list:
        latest = {}
        for record in collection.values():
            business_id = getattr(record, id_field)
            if business_id not in latest or record.version > latest[business_id].version:
                latest[business_id] = record
        return list(latest.values())

    def _next_business_id(self, collection, id_field: str, code: str) -> str:
        year = self._local_today().year
        highest = 0
        existing = set()
        for record in collection.values():
            business_id = getattr(record, id_field)
            existing.add(business_id)
            match = re.match(r"^{0}-\d{{4}}-(\d+)$".format(re.escape(code)), business_id)
            if match:
                highest = max(highest, int(match.group(1)))
        candidate = highest + 1
        while "{0}-{1}-{2:04d}".format(code, year, candidate) in existing:
            candidate += 1
        return "{0}-{1}-{2:04d}".format(code, year, candidate)

    def _next_kennel_intake_id(self) -> tuple:
        year = self._local_today().year
        sequence = self.config.kennel_intake_seq
        while True:
            sequence += 1
            candidate = "KIN-{0}-{1:04d}".format(year, sequence)
            if candidate not in self.config.kennel_intakes:
                return candidate, sequence

    def _next_placement_id(self) -> tuple:
        year = self._local_today().year
        sequence = self.config.placement_seq
        while True:
            sequence += 1
            candidate = "PLC-{0}-{1:04d}".format(year, sequence)
            if candidate not in self.config.placements:
                return candidate, sequence

    def _intake_impound(self, intake: KennelIntake):
        return self._current_version(self.config.received_impounds, "impound_id", intake.impound_id)

    def _active_placements(self, animal_id: str) -> List[PlacementRecord]:
        return [p for p in self.config.placements.values()
                if p.animal_id == animal_id and p.status == "ACTIVE"]

    def _active_accepted(self, animal_id: str) -> List[ReceivedTransferAcceptance]:
        records = [a for a in self._current_records(self.config.transfer_acceptances, "transfer_acceptance_id")
                   if a.animal_id == animal_id and a.status == "ACTIVE" and a.decision == "ACCEPTED"]
        records.sort(key=lambda a: (_safe_ts(a.custody_effective_at), _numeric_suffix(a.transfer_acceptance_id)))
        return records

    def _intake_rescue_closed(self, intake: KennelIntake) -> bool:
        """True only when rescue custody passed under this intake's own custody episode."""
        now = self._now()
        intake_at = _safe_ts(intake.intake_at)
        for acceptance in self._active_accepted(intake.animal_id):
            if not acceptance.custody_effective_at:
                continue
            custody_at = _safe_ts(acceptance.custody_effective_at)
            if custody_at <= now and intake_at <= custody_at:
                return True
        return False

    def _intake_adoption_closed(self, intake: KennelIntake) -> bool:
        for placement in self._active_placements(intake.animal_id):
            if placement.placement_type == "ADOPTION" and placement.intake_id == intake.intake_id:
                return True
        return False

    def _intake_closed(self, intake: KennelIntake) -> bool:
        return self._intake_rescue_closed(intake) or self._intake_adoption_closed(intake)

    def _latest_active_intake(self, animal_id: str):
        candidates = [ki for ki in self.config.kennel_intakes.values()
                      if ki.animal_id == animal_id and ki.status == "ACTIVE"]
        if not candidates:
            return None
        candidates.sort(key=lambda ki: (_safe_ts(ki.intake_at), ki.intake_id))
        return candidates[-1]

    def _open_intake(self, animal_id: str):
        intake = self._latest_active_intake(animal_id)
        if intake is None or self._intake_closed(intake):
            return None
        return intake

    def _current_exam_request(self, animal_id: str):
        candidates = [r for r in self._current_records(self.config.exam_requests, "exam_request_id")
                      if r.animal_id == animal_id and r.status == "ACTIVE"]
        if not candidates:
            return None
        candidates.sort(key=lambda r: (_safe_ts(r.requested_at), _numeric_suffix(r.exam_request_id)))
        return candidates[-1]

    def _current_report_for(self, exam_request_id: str, version: int):
        candidates = [r for r in self._current_records(self.config.received_exam_reports, "exam_report_id")
                      if r.status == "ACTIVE" and r.exam_request_id == exam_request_id
                      and r.exam_request_version == version]
        if not candidates:
            return None
        candidates.sort(key=lambda r: (_safe_ts(r.exam_at), _numeric_suffix(r.exam_report_id)))
        return candidates[-1]

    def _exam_evidence(self, animal_id: str):
        request = self._current_exam_request(animal_id)
        if request is None:
            return None, None
        return request, self._current_report_for(request.exam_request_id, request.version)

    def _latest_evaluation(self, intake_id: str):
        candidates = [e for e in self._current_records(self.config.behavioral_evaluations, "evaluation_id")
                      if e.status == "ACTIVE" and e.intake_id == intake_id]
        if not candidates:
            return None
        candidates.sort(key=lambda e: (_safe_ts(e.evaluation_at), _numeric_suffix(e.evaluation_id)))
        return candidates[-1]

    def _offer_weight(self, animal_id: str, impound: ReceivedImpoundRecord) -> float:
        request, report = self._exam_evidence(animal_id)
        if request is not None and report is not None:
            return report.weight_lb
        return impound.weight_lb

    def _prerequisites(self, animal_id: str, block_adoption: bool = True):
        """Resolve the open intake and current ACTIVE impound or raise the native refusal."""
        intake = self._open_intake(animal_id)
        if intake is None:
            closed = self._latest_active_intake(animal_id)
            if closed is not None and self._intake_rescue_closed(closed):
                raise _Refusal("RESCUE_CUSTODY_PASSED",
                               "Rescue custody under kennel intake {0} of animal {1} has passed to WNCRP; only a "
                               "new BCAC impound and a new kennel intake can reopen work on this "
                               "animal.".format(closed.intake_id, animal_id), "animal_id")
            if closed is not None and self._intake_adoption_closed(closed):
                raise _Refusal("ANIMAL_PLACED",
                               "Animal {0} is under ACTIVE adoption placement from kennel intake {1}; no further "
                               "wiring is allowed.".format(animal_id, closed.intake_id), "animal_id")
            raise _Refusal("NO_ACTIVE_INTAKE",
                           "Animal {0} has no open kennel intake; import the current BCAC impound and create a "
                           "kennel intake first.".format(animal_id), "animal_id")
        impound = self._intake_impound(intake)
        if impound is None or impound.status != "ACTIVE":
            raise _Refusal("IMPOUND_NOT_CURRENT_ACTIVE",
                           "Animal {0} has no current ACTIVE impound wire for {1}; BRAS has no custody basis while "
                           "the impound is withdrawn.".format(animal_id, intake.impound_id), "animal_id")
        if block_adoption:
            for placement in self._active_placements(animal_id):
                if placement.placement_type == "ADOPTION":
                    raise _Refusal("ANIMAL_PLACED",
                                   "Animal {0} has ACTIVE adoption placement {1}; no further wiring is allowed.".format(
                                       animal_id, placement.placement_id), "animal_id")
        return intake, impound

    # ---------------------------------------------------------------- impound wires
    @tool
    def import_impound_record(
        self,
        impound_id: str,
        version: int,
        animal_id: str,
        species: Literal["DOG", "CAT", "OTHER", "BAT"],
        sex: Literal["MALE", "FEMALE", "UNKNOWN"],
        breed: str,
        color: str,
        weight_lb: float,
        age_weeks: int,
        microchip_id: str,
        intake_reason: Literal["STRAY", "OWNER_SURRENDER", "SEIZED", "TRANSFER"],
        hold_type: Literal["STRAY_HOLD", "BITE_QUARANTINE", "OWNER_SURRENDER", "SEIZED"],
        intake_location: Literal["BCAC-HQ", "BRAS-MAIN", "FBVC-CLINIC", "MPHL-LAB"],
        intake_at: str,
        held_until: str,
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Import one BCAC impound wire version verbatim and make it the basis for kennel intake.

        Args:
            impound_id: BCAC impound business ID, e.g. IMP-2026-0041.
            version: Wire version starting at 1; it must be higher than every stored version of the impound.
            animal_id: BCAC animal business ID; it may not change between versions.
            species: DOG, CAT, OTHER or BAT.
            sex: MALE, FEMALE or UNKNOWN.
            breed: Free-text uppercase breed label.
            color: Free-text uppercase color label.
            weight_lb: Decimal pounds as received; never rounded.
            age_weeks: Integer weeks of age.
            microchip_id: Microchip string, or NONE when absent.
            intake_reason: STRAY, OWNER_SURRENDER, SEIZED or TRANSFER.
            hold_type: STRAY_HOLD, BITE_QUARANTINE, OWNER_SURRENDER or SEIZED.
            intake_location: BCAC site ID where the animal was taken in.
            intake_at: ISO 8601 UTC intake timestamp; it may not change between versions.
            held_until: Local America/New_York hold date, inclusive through 23:59:59 local.
            status: ACTIVE, or VOID to retire the impound and any ACTIVE BRAS intake opened from it.

        Returns:
            The stored ReceivedImpoundRecord with all wire fields unchanged; refusals use code DUPLICATE_RECORD
            for a repeated impound_id+version and STALE_VERSION or IMMUTABLE_FIELD_CHANGED for rejected edits.
        """
        try:
            iid = self._need_str(impound_id, "impound_id")
            ver = self._need_int(version, "version", 1)
            aid = self._need_str(animal_id, "animal_id")
            spc = self._need_enum(species, "species", SPECIES)
            sx = self._need_enum(sex, "sex", SEXES)
            brd = self._need_str(breed, "breed")
            col = self._need_str(color, "color")
            weight = self._need_number(weight_lb, "weight_lb")
            weeks = self._need_int(age_weeks, "age_weeks", 0)
            chip = self._need_str(microchip_id, "microchip_id")
            reason = self._need_enum(intake_reason, "intake_reason", INTAKE_REASONS)
            hold = self._need_enum(hold_type, "hold_type", HOLD_TYPES)
            location = self._need_enum(intake_location, "intake_location", SITES)
            taken_at = self._need_ts(intake_at, "intake_at")
            hold_date = self._need_date(held_until, "held_until")
            st = self._need_enum(status, "status", STATUSES)

            key = "{0}@{1}".format(iid, ver)
            if key in self.config.received_impounds:
                raise _Refusal("DUPLICATE_RECORD",
                               "Impound record already exists for impound_id {0} and version {1}.".format(iid, ver),
                               "impound_id")
            current = self._current_version(self.config.received_impounds, "impound_id", iid)
            if current is not None and ver <= current.version:
                raise _Refusal("STALE_VERSION",
                               "Impound {0} already holds version {1}; a new version must be higher than "
                               "{1}.".format(iid, current.version), "version")
            if current is not None:
                if aid != current.animal_id:
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Impound {0} belongs to animal {1}; animal_id must stay {1}, a different animal "
                                   "needs a fresh impound_id.".format(iid, current.animal_id), "animal_id")
                if taken_at != _parse_ts(current.intake_at):
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Impound {0} preserves intake_at {1}; a wrong intake time needs a VOID version "
                                   "and a fresh impound_id.".format(iid, current.intake_at), "intake_at")
                if location != current.intake_location:
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Impound {0} preserves intake_location {1}; a wrong location needs a VOID "
                                   "version and a fresh impound_id.".format(iid, current.intake_location),
                                   "intake_location")

            record = self._build(
                ReceivedImpoundRecord,
                impound_id=iid, version=ver, animal_id=aid, species=spc, sex=sx, breed=brd, color=col,
                weight_lb=weight, age_weeks=weeks, microchip_id=chip, intake_reason=reason, hold_type=hold,
                intake_location=location, intake_at=intake_at, held_until=hold_date.isoformat(), status=st,
            )
            data = self.config.model_dump()
            data["received_impounds"][key] = record.model_dump()
            if st == "VOID":
                for intake_key, intake in data["kennel_intakes"].items():
                    if intake["impound_id"] == iid and intake["status"] == "ACTIVE":
                        intake["status"] = "VOID"
            self._install(data)
            return self.config.received_impounds[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_received_impounds(
        self,
        impound_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        version: Optional[int] = None,
        include_history: bool = True,
    ) -> dict:
        """List imported BCAC impound wires, including superseded versions, with every wire field intact.

        Args:
            impound_id: Optional BCAC impound business ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            version: Optional exact version filter.
            include_history: True returns every stored version; False reduces to the highest version per
                impound_id before filtering.

        Returns:
            records: array of ReceivedImpoundRecord objects with all 16 wire fields, and count. Use impound_id
            plus version from a record as the arguments of create_kennel_intake.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if version is not None:
                self._need_int(version, "version", 1)
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be true or false.", "include_history")
            if include_history:
                records = list(self.config.received_impounds.values())
            else:
                records = self._current_records(self.config.received_impounds, "impound_id")
            if impound_id is not None:
                records = [r for r in records if r.impound_id == impound_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            if version is not None:
                records = [r for r in records if r.version == version]
            records.sort(key=lambda r: (r.impound_id, r.version))
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- kennel intakes
    @tool
    def create_kennel_intake(
        self,
        impound_id: str,
        impound_version: int,
        intake_at: str,
        kennel_unit: str,
    ) -> dict:
        """Open the BRAS kennel intake once the current ACTIVE impound wire and the physical animal are in custody.

        Args:
            impound_id: Received impound business ID to open the intake from.
            impound_version: Exact impound version; it must be the current highest version for that impound_id.
            intake_at: ISO 8601 UTC timestamp when BRAS custody starts, at or after the impound intake_at and
                not after the current time.
            kennel_unit: Local BRAS-MAIN kennel or ward assignment; must not be blank.

        Returns:
            The KennelIntake with intake_id, copied impound identity and hold values, kennel_unit and status.
            Refusals cover a superseded or VOID impound, an animal that already has an open intake or a live
            intake for the same impound, and an animal under an ACTIVE adoption placement.
        """
        try:
            iid = self._need_str(impound_id, "impound_id")
            ver = self._need_int(impound_version, "impound_version", 1)
            taken_at = self._need_ts(intake_at, "intake_at")
            unit = self._need_str(kennel_unit, "kennel_unit")

            record = self.config.received_impounds.get("{0}@{1}".format(iid, ver))
            if record is None:
                raise _Refusal("UNKNOWN_IMPOUND",
                               "BRAS holds no impound {0} version {1}; import the BCAC wire first.".format(iid, ver),
                               "impound_id")
            current = self._current_version(self.config.received_impounds, "impound_id", iid)
            if current is None or current.version != ver:
                raise _Refusal("IMPOUND_SUPERSEDED",
                               "Impound {0} version {1} is no longer current; the current version is {2}.".format(
                                   iid, ver, current.version if current else "none"), "impound_version")
            if record.status != "ACTIVE":
                raise _Refusal("IMPOUND_VOID",
                               "Impound {0} version {1} is VOID; BRAS cannot open custody from a withdrawn "
                               "impound.".format(iid, ver), "impound_id")
            if taken_at < _parse_ts(record.intake_at):
                raise _Refusal("VALIDATION_ERROR",
                               "intake_at must be at or after impound intake_at {0}.".format(record.intake_at),
                               "intake_at")
            if taken_at > self._now():
                raise _Refusal("VALIDATION_ERROR", "intake_at must not be after the current time.", "intake_at")
            existing = self._open_intake(record.animal_id)
            if existing is not None:
                raise _Refusal("INTAKE_ALREADY_OPEN",
                               "Animal {0} already has open kennel intake {1}; close it before opening "
                               "another.".format(record.animal_id, existing.intake_id), "impound_id")
            for prior in self.config.kennel_intakes.values():
                if (prior.animal_id == record.animal_id and prior.impound_id == record.impound_id
                        and prior.status == "ACTIVE"):
                    raise _Refusal("INTAKE_ALREADY_OPEN",
                                   "Kennel intake {0} already holds BRAS custody for animal {1} from impound {2}; "
                                   "one impound episode takes exactly one intake.".format(
                                       prior.intake_id, record.animal_id, record.impound_id), "impound_id")
            for placement in self._active_placements(record.animal_id):
                if placement.placement_type == "ADOPTION":
                    raise _Refusal("ANIMAL_PLACED",
                                   "Animal {0} has ACTIVE adoption placement {1}; void that placement before a new "
                                   "intake.".format(record.animal_id, placement.placement_id), "impound_id")

            intake_id, sequence = self._next_kennel_intake_id()
            intake = self._build(
                KennelIntake,
                intake_id=intake_id, animal_id=record.animal_id, impound_id=record.impound_id,
                impound_version=record.version, species=record.species, sex=record.sex, breed=record.breed,
                color=record.color, weight_lb=record.weight_lb, age_weeks=record.age_weeks,
                microchip_id=record.microchip_id, intake_reason=record.intake_reason, hold_type=record.hold_type,
                held_until=record.held_until, intake_at=intake_at, kennel_unit=unit, status="ACTIVE",
            )
            data = self.config.model_dump()
            data["kennel_intakes"][intake_id] = intake.model_dump()
            data["kennel_intake_seq"] = sequence
            self._install(data)
            return self.config.kennel_intakes[intake_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_kennel_intake(self, intake_id: str) -> dict:
        """Retire a still-open BRAS kennel intake, for example after a mistaken intake or a peer impound withdrawal.

        Args:
            intake_id: Local KennelIntake ID to retire.

        Returns:
            The updated KennelIntake with status VOID. Refusals cover an unknown or already VOID intake, an
            animal under an ACTIVE placement, and custody already closed by rescue pickup or adoption.
        """
        try:
            kid = self._need_str(intake_id, "intake_id")
            intake = self.config.kennel_intakes.get(kid)
            if intake is None:
                raise _Refusal("NOT_FOUND", "No kennel intake {0} exists.".format(kid), "intake_id")
            if intake.status == "VOID":
                raise _Refusal("ALREADY_VOID", "Kennel intake {0} is already VOID.".format(kid), "intake_id")
            if self._intake_rescue_closed(intake):
                raise _Refusal("RESCUE_CUSTODY_PASSED",
                               "Rescue custody under kennel intake {0} has passed to WNCRP; that closed intake can "
                               "no longer be retired. Only a new BCAC impound and a new intake allow further work "
                               "on animal {1}.".format(kid, intake.animal_id), "intake_id")
            for placement in self._active_placements(intake.animal_id):
                if placement.intake_id != kid:
                    continue
                raise _Refusal("PLACEMENT_ACTIVE",
                               "Kennel intake {0} carries ACTIVE placement {1}; void that placement before "
                               "retiring the intake.".format(kid, placement.placement_id), "intake_id")
            data = self.config.model_dump()
            data["kennel_intakes"][kid]["status"] = "VOID"
            self._install(data)
            return self.config.kennel_intakes[kid].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_kennel_intakes(
        self,
        intake_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        impound_id: Optional[str] = None,
    ) -> dict:
        """List BRAS kennel intakes with their copied impound identity, hold values and validity.

        Args:
            intake_id: Optional local KennelIntake ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            impound_id: Optional impound business ID filter.

        Returns:
            records: array of KennelIntake objects with every stored field including intake_id, animal_id,
            impound_id, impound_version, hold_type, held_until, intake_at, kennel_unit and status; plus count.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            records = list(self.config.kennel_intakes.values())
            if intake_id is not None:
                records = [r for r in records if r.intake_id == intake_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            if impound_id is not None:
                records = [r for r in records if r.impound_id == impound_id]
            records.sort(key=lambda r: r.intake_id)
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- behavioral evaluation
    @tool
    def record_behavioral_evaluation(
        self,
        animal_id: str,
        evaluation_at: str,
        assessor: str,
        safer_responses: dict,
        disposition: Literal["LOW_RISK", "MODERATE_RISK", "HIGH_RISK"],
        status: Literal["ACTIVE", "VOID"],
        evaluation_id: Optional[str] = None,
    ) -> dict:
        """Record or correct a SAFER behavioral evaluation for an animal in open BRAS custody.

        Args:
            animal_id: Animal evaluated; must have an open kennel intake for a new evaluation.
            evaluation_at: ISO 8601 UTC evaluation time, at least 72 hours after the intake's intake_at and not
                after the current time; preserved on correction.
            assessor: BRAS staff name or initials.
            safer_responses: Object with exactly the keys restraint_touch, new_experience, movement_sound
                (COMFORTABLE|TOLERANT|STRESSED), bite_inhibition (APPROPRIATE|GUARDED|POOR), food_behavior and
                toy_behavior (RELAXED|GUARDED|RESOURCE_GUARDS), dog_arousal (LOW|MODERATE|HIGH).
            disposition: LOW_RISK, MODERATE_RISK or HIGH_RISK.
            status: ACTIVE for a new or corrected evaluation, VOID to retire it (VOID is terminal).
            evaluation_id: Omit to create a new BEH-YYYY-####; supply an existing ID to append the next version.

        Returns:
            The BehavioralEvaluation version with evaluation_id, version, intake_id, responses, disposition and
            status. A BEHAVIOR transfer offer requires the latest ACTIVE evaluation for the open intake.
        """
        try:
            aid = self._need_str(animal_id, "animal_id")
            evaluated_at = self._need_ts(evaluation_at, "evaluation_at")
            who = self._need_str(assessor, "assessor")
            if not isinstance(safer_responses, dict):
                raise _Refusal("VALIDATION_ERROR",
                               "safer_responses must be an object with the seven SAFER item keys.", "safer_responses")
            expected = {"restraint_touch", "new_experience", "movement_sound", "bite_inhibition",
                        "food_behavior", "toy_behavior", "dog_arousal"}
            missing = sorted(expected - set(safer_responses.keys()))
            extra = sorted(set(safer_responses.keys()) - expected)
            if missing or extra:
                raise _Refusal("VALIDATION_ERROR",
                               "safer_responses needs exactly the seven SAFER keys; missing {0}, unexpected "
                               "{1}.".format(missing, extra), "safer_responses")
            responses = self._build(SaferResponses, **safer_responses)
            disp = self._need_enum(disposition, "disposition",
                                   ("LOW_RISK", "MODERATE_RISK", "HIGH_RISK"))
            st = self._need_enum(status, "status", STATUSES)
            data = self.config.model_dump()

            if evaluation_id is None:
                if st != "ACTIVE":
                    raise _Refusal("VALIDATION_ERROR",
                                   "A new evaluation is created with status ACTIVE; correct or VOID an existing "
                                   "evaluation_id instead.", "status")
                intake = self._open_intake(aid)
                if intake is None:
                    raise _Refusal("NO_ACTIVE_INTAKE",
                                   "Animal {0} has no open kennel intake; an evaluation needs an intake in "
                                   "custody.".format(aid), "animal_id")
                earliest = _parse_ts(intake.intake_at) + SETTLE_IN_CUSTODY
                if evaluated_at < earliest:
                    raise _Refusal("EVALUATION_TOO_EARLY",
                                   "evaluation_at {0} is before the 72-hour settling point {1} of intake "
                                   "{2}.".format(intake.intake_at, earliest.isoformat(), intake.intake_id),
                                   "evaluation_at")
                if evaluated_at > self._now():
                    raise _Refusal("VALIDATION_ERROR",
                                   "evaluation_at must not be after the current time.", "evaluation_at")
                new_id = self._next_business_id(self.config.behavioral_evaluations, "evaluation_id", "BEH")
                record = self._build(
                    BehavioralEvaluation, evaluation_id=new_id, version=1, animal_id=aid, intake_id=intake.intake_id,
                    evaluation_at=evaluation_at, assessor=who, safer_responses=responses, disposition=disp,
                    status="ACTIVE",
                )
                key = "{0}@1".format(new_id)
            else:
                eid = self._need_str(evaluation_id, "evaluation_id")
                current = self._current_version(self.config.behavioral_evaluations, "evaluation_id", eid)
                if current is None:
                    raise _Refusal("NOT_FOUND", "No behavioral evaluation {0} exists.".format(eid), "evaluation_id")
                if current.status == "VOID":
                    raise _Refusal("EVALUATION_VOID",
                                   "Evaluation {0} version {1} is VOID and terminal; record a fresh evaluation "
                                   "instead.".format(eid, current.version), "evaluation_id")
                if current.animal_id != aid:
                    raise _Refusal("ANIMAL_MISMATCH",
                                   "Evaluation {0} is for animal {1}, not {2}; a wrong animal needs a VOID plus a "
                                   "fresh evaluation.".format(eid, current.animal_id, aid), "animal_id")
                if evaluated_at != _parse_ts(current.evaluation_at):
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Evaluation {0} preserves evaluation_at {1}; a wrong evaluation time needs a VOID "
                                   "plus a fresh evaluation_id.".format(eid, current.evaluation_at), "evaluation_at")
                intake = self.config.kennel_intakes.get(current.intake_id)
                if intake is None or intake.status != "ACTIVE":
                    raise _Refusal("NO_ACTIVE_INTAKE",
                                   "Evaluation {0} is attached to kennel intake {1}, which is not an ACTIVE "
                                   "record.".format(eid, current.intake_id), "animal_id")
                if st == "VOID":
                    same_items = responses.model_dump() == current.safer_responses.model_dump()
                    if not same_items or disp != current.disposition:
                        raise _Refusal("VALIDATION_ERROR",
                                       "Retiring evaluation {0} requires the current responses and disposition "
                                       "{1}.".format(eid, current.disposition), "safer_responses")
                record = self._build(
                    BehavioralEvaluation, evaluation_id=eid, version=current.version + 1, animal_id=aid,
                    intake_id=current.intake_id, evaluation_at=current.evaluation_at, assessor=who,
                    safer_responses=responses, disposition=disp, status=st,
                )
                key = "{0}@{1}".format(eid, record.version)

            data["behavioral_evaluations"][key] = record.model_dump()
            self._install(data)
            return self.config.behavioral_evaluations[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_behavioral_evaluations(
        self,
        evaluation_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List behavioral evaluations, including corrected and voided versions, for transfer and placement review.

        Args:
            evaluation_id: Optional local BehavioralEvaluation ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            include_history: True returns every version; False returns only the highest version per evaluation_id.

        Returns:
            records: array of BehavioralEvaluation objects with evaluation_id, version, animal_id, intake_id,
            evaluation_at, assessor, safer_responses, disposition and status; plus count.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be true or false.", "include_history")
            if include_history:
                records = list(self.config.behavioral_evaluations.values())
            else:
                records = self._current_records(self.config.behavioral_evaluations, "evaluation_id")
            if evaluation_id is not None:
                records = [r for r in records if r.evaluation_id == evaluation_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.evaluation_id, r.version))
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- exam requests
    @tool
    def export_exam_request(
        self,
        animal_id: str,
        requested_services: list,
        requested_at: str,
        priority: Literal["ROUTINE", "PRIORITY"],
        status: Literal["ACTIVE", "VOID"],
        exam_request_id: Optional[str] = None,
    ) -> dict:
        """Create, correct or withdraw the versioned exam request BRAS sends to French Broad Veterinary Clinic.

        Args:
            animal_id: Animal to be examined; must have an open kennel intake and a current ACTIVE impound.
            requested_services: Non-empty unique subset of SPAY_NEUTER, VACCINATION, HEALTH_CERTIFICATE, DENTAL,
                TREATMENT.
            requested_at: ISO 8601 UTC request time, at or after the intake's intake_at and not after the current
                time; preserved on correction.
            priority: ROUTINE or PRIORITY.
            status: ACTIVE for a new or corrected request, VOID to retire it (VOID is terminal).
            exam_request_id: Omit to create a new EXR-YYYY-####; supply an existing ID to append the next version.

        Returns:
            The exact sent wire with exam_request_id, version, animal_id, shelter_id BRAS, species,
            requested_services, bite_quarantine derived from the current hold, requested_at, priority and status.
        """
        try:
            aid = self._need_str(animal_id, "animal_id")
            services = self._need_codes(requested_services, "requested_services", REQUESTED_SERVICES)
            asked_at = self._need_ts(requested_at, "requested_at")
            prio = self._need_enum(priority, "priority", PRIORITIES)
            st = self._need_enum(status, "status", STATUSES)
            erid = self._need_str(exam_request_id, "exam_request_id") if exam_request_id is not None else None

            intake, impound = self._prerequisites(aid)
            data = self.config.model_dump()

            if erid is None:
                if st != "ACTIVE":
                    raise _Refusal("VALIDATION_ERROR",
                                   "A new exam request is created with status ACTIVE; retire an existing "
                                   "exam_request_id instead.", "status")
                if asked_at < _parse_ts(intake.intake_at):
                    raise _Refusal("VALIDATION_ERROR",
                                   "requested_at must be at or after the intake intake_at {0}.".format(
                                       intake.intake_at), "requested_at")
                if asked_at > self._now():
                    raise _Refusal("VALIDATION_ERROR", "requested_at must not be after the current time.",
                                   "requested_at")
                new_id = self._next_business_id(self.config.exam_requests, "exam_request_id", "EXR")
                wire = self._build(
                    ExamRequest, exam_request_id=new_id, version=1, animal_id=aid, shelter_id=SHELTER_ID,
                    species=impound.species, requested_services=services,
                    bite_quarantine=(impound.hold_type == "BITE_QUARANTINE"), requested_at=requested_at,
                    priority=prio, status="ACTIVE",
                )
            else:
                current = self._current_version(self.config.exam_requests, "exam_request_id", erid)
                if current is None:
                    raise _Refusal("NOT_FOUND", "Exam request {0} was never sent by BRAS.".format(erid),
                                   "exam_request_id")
                if current.animal_id != aid:
                    raise _Refusal("ANIMAL_MISMATCH",
                                   "Exam request {0} is for animal {1}, not {2}.".format(erid, current.animal_id, aid),
                                   "animal_id")
                if current.status == "VOID":
                    raise _Refusal("EXAM_REQUEST_VOID",
                                   "Exam request {0} version {1} is VOID and terminal; a fresh exam_request_id is "
                                   "required.".format(erid, current.version), "exam_request_id")
                if asked_at != _parse_ts(current.requested_at):
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Exam request {0} preserves requested_at {1}; a wrong request time needs a VOID "
                                   "version and a fresh exam_request_id.".format(erid, current.requested_at),
                                   "requested_at")
                if st == "VOID":
                    if set(services) != set(current.requested_services) or prio != current.priority:
                        raise _Refusal("VALIDATION_ERROR",
                                       "Retiring exam request {0} requires its current requested_services {1} and "
                                       "priority {2}.".format(erid, current.requested_services, current.priority),
                                       "requested_services")
                    wire = self._build(
                        ExamRequest, exam_request_id=erid, version=current.version + 1, animal_id=current.animal_id,
                        shelter_id=SHELTER_ID, species=current.species,
                        requested_services=list(current.requested_services),
                        bite_quarantine=current.bite_quarantine, requested_at=current.requested_at,
                        priority=current.priority, status="VOID",
                    )
                else:
                    wire = self._build(
                        ExamRequest, exam_request_id=erid, version=current.version + 1, animal_id=aid,
                        shelter_id=SHELTER_ID, species=impound.species, requested_services=services,
                        bite_quarantine=(impound.hold_type == "BITE_QUARANTINE"),
                        requested_at=current.requested_at, priority=prio, status="ACTIVE",
                    )

            key = "{0}@{1}".format(wire.exam_request_id, wire.version)
            data["exam_requests"][key] = wire.model_dump()
            self._install(data)
            return self.config.exam_requests[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_exam_requests(
        self,
        exam_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List sent exam requests, including corrected and voided versions, with every wire field intact.

        Args:
            exam_request_id: Optional ExamRequest business ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            include_history: True returns every version; False returns the highest version per exam_request_id.

        Returns:
            records: array of the exact sent wire objects with exam_request_id, version, animal_id, shelter_id,
            species, requested_services, bite_quarantine, requested_at, priority and status; plus count.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be true or false.", "include_history")
            if include_history:
                records = list(self.config.exam_requests.values())
            else:
                records = self._current_records(self.config.exam_requests, "exam_request_id")
            if exam_request_id is not None:
                records = [r for r in records if r.exam_request_id == exam_request_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.exam_request_id, r.version))
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- exam reports
    @tool
    def import_exam_report(
        self,
        exam_report_id: str,
        version: int,
        exam_request_id: str,
        exam_request_version: int,
        animal_id: str,
        exam_at: str,
        procedures: list,
        findings: Literal["HEALTHY", "NEEDS_TREATMENT", "UNFIT"],
        weight_lb: float,
        fit_for_adoption: bool,
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Import FBVC's versioned exam report verbatim as clinical evidence for the named exam request version.

        Args:
            exam_report_id: FBVC business ID, e.g. EXRPT-2026-0019.
            version: Report version starting at 1; it must be higher than every stored version.
            exam_request_id: Exam request business ID this report answers; it must have been sent by BRAS.
            exam_request_version: Exact exam request version answered.
            animal_id: Animal examined; must match the named request.
            exam_at: ISO 8601 UTC exam time, at or after the request's requested_at and not after the current
                time; preserved on correction.
            procedures: Subset of SPAY, NEUTER, VACCINATION, DENTAL, TREATMENT.
            findings: HEALTHY, NEEDS_TREATMENT or UNFIT.
            weight_lb: Decimal pounds measured at exam; never rounded.
            fit_for_adoption: Clinical opinion only, not adoption approval or custody.
            status: ACTIVE, or VOID to retire the report (VOID is terminal).

        Returns:
            The stored report with exam_report_id, version, exam_request_id, exam_request_version, animal_id,
            exam_at, procedures, findings, weight_lb, fit_for_adoption and status.
        """
        try:
            rid = self._need_str(exam_report_id, "exam_report_id")
            ver = self._need_int(version, "version", 1)
            erid = self._need_str(exam_request_id, "exam_request_id")
            erv = self._need_int(exam_request_version, "exam_request_version", 1)
            aid = self._need_str(animal_id, "animal_id")
            examined_at = self._need_ts(exam_at, "exam_at")
            performed = self._need_codes(procedures, "procedures", PROCEDURES, allow_empty=True)
            finding = self._need_enum(findings, "findings", FINDINGS)
            weight = self._need_number(weight_lb, "weight_lb")
            fit = self._need_bool(fit_for_adoption, "fit_for_adoption")
            st = self._need_enum(status, "status", STATUSES)

            request = self.config.exam_requests.get("{0}@{1}".format(erid, erv))
            if request is None:
                raise _Refusal("UNKNOWN_EXAM_REQUEST",
                               "BRAS never sent exam request {0} version {1}.".format(erid, erv),
                               "exam_request_id")
            if request.animal_id != aid:
                raise _Refusal("ANIMAL_MISMATCH",
                               "Exam request {0} version {1} is for animal {2}, not {3}.".format(
                                   erid, erv, request.animal_id, aid), "animal_id")
            if examined_at < _parse_ts(request.requested_at):
                raise _Refusal("VALIDATION_ERROR",
                               "exam_at must be at or after the request's requested_at {0}.".format(
                                   request.requested_at), "exam_at")
            if examined_at > self._now():
                raise _Refusal("VALIDATION_ERROR", "exam_at must not be after the current time.", "exam_at")

            key = "{0}@{1}".format(rid, ver)
            if key in self.config.received_exam_reports:
                raise _Refusal("DUPLICATE_RECORD",
                               "Exam report already exists for exam_report_id {0} and version {1}.".format(rid, ver),
                               "exam_report_id")
            current = self._current_version(self.config.received_exam_reports, "exam_report_id", rid)
            if current is not None and ver <= current.version:
                raise _Refusal("STALE_VERSION",
                               "Exam report {0} already holds version {1}; a new version must be higher.".format(
                                   rid, current.version), "version")
            if current is not None:
                if current.status == "VOID":
                    raise _Refusal("REPORT_VOID",
                                   "Exam report {0} version {1} is VOID and terminal; a fresh exam_report_id is "
                                   "required.".format(rid, current.version), "exam_report_id")
                if current.exam_request_id != erid or current.exam_request_version != erv:
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Exam report {0} answers exam request {1} version {2}; that link cannot "
                                   "change.".format(rid, current.exam_request_id, current.exam_request_version),
                                   "exam_request_id")
                if current.animal_id != aid:
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Exam report {0} covers animal {1}; a wrong animal needs a VOID version and a "
                                   "fresh exam_report_id.".format(rid, current.animal_id), "animal_id")
                if examined_at != _parse_ts(current.exam_at):
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Exam report {0} preserves exam_at {1}; a wrong exam time needs a VOID version and "
                                   "a fresh exam_report_id.".format(rid, current.exam_at), "exam_at")
                if st == "VOID":
                    same = (set(performed) == set(current.procedures) and finding == current.findings
                            and float(weight) == float(current.weight_lb) and fit == current.fit_for_adoption)
                    if not same:
                        raise _Refusal("VALIDATION_ERROR",
                                       "Retiring exam report {0} requires its current procedures, findings, "
                                       "weight_lb and fit_for_adoption.".format(rid), "findings")
            if st == "ACTIVE":
                for other in self.config.received_exam_reports.values():
                    if other.exam_report_id == rid:
                        continue
                    if (other.status == "ACTIVE" and other.exam_request_id == erid
                            and other.exam_request_version == erv):
                        raise _Refusal("ACTIVE_REPORT_EXISTS",
                                       "Exam request {0} version {1} is already answered by ACTIVE report {2}; VOID "
                                       "that report before importing another.".format(erid, erv,
                                                                                      other.exam_report_id),
                                       "exam_request_id")

            report = self._build(
                ReceivedExamReport, exam_report_id=rid, version=ver, exam_request_id=erid,
                exam_request_version=erv, animal_id=aid, exam_at=exam_at, procedures=performed, findings=finding,
                weight_lb=weight, fit_for_adoption=fit, status=st,
            )
            data = self.config.model_dump()
            data["received_exam_reports"][key] = report.model_dump()
            self._install(data)
            return self.config.received_exam_reports[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_exam_reports(
        self,
        exam_report_id: Optional[str] = None,
        exam_request_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List imported FBVC exam reports, including superseded and voided versions, with every wire field intact.

        Args:
            exam_report_id: Optional exam report business ID filter.
            exam_request_id: Optional answered exam request business ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            include_history: True returns every version; False returns the highest version per exam_report_id.

        Returns:
            records: array of the exact report objects with exam_report_id, version, exam_request_id,
            exam_request_version, animal_id, exam_at, procedures, findings, weight_lb, fit_for_adoption and status.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be true or false.", "include_history")
            if include_history:
                records = list(self.config.received_exam_reports.values())
            else:
                records = self._current_records(self.config.received_exam_reports, "exam_report_id")
            if exam_report_id is not None:
                records = [r for r in records if r.exam_report_id == exam_report_id]
            if exam_request_id is not None:
                records = [r for r in records if r.exam_request_id == exam_request_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.exam_report_id, r.version))
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- transfer offers
    @tool
    def export_transfer_offer(
        self,
        animal_id: str,
        reason: Literal["BEHAVIOR", "MEDICAL", "CAPACITY", "OTHER"],
        available_at: str,
        expires_at: str,
        status: Literal["ACTIVE", "VOID"],
        transfer_offer_id: Optional[str] = None,
    ) -> dict:
        """Create, correct or withdraw the versioned rescue transfer offer BRAS sends to WNC Rescue Partners.

        Args:
            animal_id: Animal offered; must have an open kennel intake and a current ACTIVE impound.
            reason: BEHAVIOR, MEDICAL, CAPACITY or OTHER; BEHAVIOR needs a current ACTIVE behavioral evaluation
                for the open intake.
            available_at: Local America/New_York date (YYYY-MM-DD) on or after the first lawful availability date
                from the current impound.
            expires_at: Local date after available_at and not already past; the deadline is inclusive through
                23:59:59 local.
            status: ACTIVE for a new or corrected offer, VOID to withdraw it (VOID is terminal).
            transfer_offer_id: Omit to create a new TRO-YYYY-####; supply an existing ID to append the next version.

        Returns:
            The exact sent wire with transfer_offer_id, version, animal, shelter_id BRAS, derived identity and
            weight, reason, available_at, expires_at and status.
        """
        try:
            aid = self._need_str(animal_id, "animal_id")
            rsn = self._need_enum(reason, "reason", TRANSFER_REASONS)
            available = self._need_date(available_at, "available_at")
            expires = self._need_date(expires_at, "expires_at")
            st = self._need_enum(status, "status", STATUSES)
            toid = self._need_str(transfer_offer_id, "transfer_offer_id") if transfer_offer_id is not None else None
            now = self._now()

            intake, impound = self._prerequisites(aid)
            data = self.config.model_dump()

            if toid is None:
                if st != "ACTIVE":
                    raise _Refusal("VALIDATION_ERROR",
                                   "A new transfer offer is created with status ACTIVE; withdraw an existing "
                                   "transfer_offer_id instead.", "status")
                first_available = _first_available_date(impound.hold_type, impound.intake_at, impound.held_until)
                if available < first_available:
                    raise _Refusal("AVAILABLE_TOO_EARLY",
                                   "available_at {0} is before the first lawful availability date {1} for impound "
                                   "{2}.".format(available.isoformat(), first_available.isoformat(),
                                                 impound.impound_id), "available_at")
                if expires <= available:
                    raise _Refusal("VALIDATION_ERROR",
                                   "expires_at must be after available_at {0}.".format(available.isoformat()),
                                   "expires_at")
                if now >= _deadline_end(expires):
                    raise _Refusal("VALIDATION_ERROR",
                                   "expires_at {0} has already passed.".format(expires.isoformat()), "expires_at")
                if rsn == "BEHAVIOR" and self._latest_evaluation(intake.intake_id) is None:
                    raise _Refusal("NO_BEHAVIORAL_EVALUATION",
                                   "A BEHAVIOR offer needs the latest ACTIVE behavioral evaluation for kennel intake "
                                   "{0}.".format(intake.intake_id), "reason")
                new_id = self._next_business_id(self.config.transfer_offers, "transfer_offer_id", "TRO")
                wire = self._build(
                    TransferOffer, transfer_offer_id=new_id, version=1, animal_id=aid, shelter_id=SHELTER_ID,
                    species=impound.species, sex=impound.sex, breed=impound.breed, age_weeks=impound.age_weeks,
                    weight_lb=self._offer_weight(aid, impound), reason=rsn, available_at=available.isoformat(),
                    expires_at=expires.isoformat(), status="ACTIVE",
                )
            else:
                current = self._current_version(self.config.transfer_offers, "transfer_offer_id", toid)
                if current is None:
                    raise _Refusal("NOT_FOUND", "Transfer offer {0} was never sent by BRAS.".format(toid),
                                   "transfer_offer_id")
                if current.animal_id != aid:
                    raise _Refusal("ANIMAL_MISMATCH",
                                   "Transfer offer {0} is for animal {1}, not {2}.".format(toid, current.animal_id,
                                                                                            aid), "animal_id")
                if current.status == "VOID":
                    raise _Refusal("OFFER_VOID",
                                   "Transfer offer {0} version {1} is VOID and terminal; a fresh transfer_offer_id is "
                                   "required.".format(toid, current.version), "transfer_offer_id")
                if now >= _deadline_end(_parse_date(current.expires_at)):
                    raise _Refusal("OFFER_EXPIRED",
                                   "Transfer offer {0} expired on {1}; a fresh offer needs a new "
                                   "transfer_offer_id.".format(toid, current.expires_at), "transfer_offer_id")
                for acceptance in self._current_records(self.config.transfer_acceptances,
                                                        "transfer_acceptance_id"):
                    if acceptance.transfer_offer_id == toid and acceptance.status == "ACTIVE":
                        raise _Refusal("OFFER_ANSWERED",
                                       "Transfer offer {0} has ACTIVE acceptance {1}; the offer is locked and a new "
                                       "offer needs a fresh transfer_offer_id.".format(
                                           toid, acceptance.transfer_acceptance_id), "transfer_offer_id")
                if st == "VOID":
                    if (rsn != current.reason or available.isoformat() != current.available_at
                            or expires.isoformat() != current.expires_at):
                        raise _Refusal("VALIDATION_ERROR",
                                       "Withdrawing transfer offer {0} requires its current reason {1}, available_at "
                                       "{2} and expires_at {3}.".format(toid, current.reason, current.available_at,
                                                                        current.expires_at), "reason")
                    wire = self._build(
                        TransferOffer, transfer_offer_id=toid, version=current.version + 1,
                        animal_id=current.animal_id, shelter_id=SHELTER_ID, species=current.species,
                        sex=current.sex, breed=current.breed, age_weeks=current.age_weeks,
                        weight_lb=current.weight_lb, reason=current.reason, available_at=current.available_at,
                        expires_at=current.expires_at, status="VOID",
                    )
                else:
                    first_available = _first_available_date(impound.hold_type, impound.intake_at,
                                                            impound.held_until)
                    if available < first_available:
                        raise _Refusal("AVAILABLE_TOO_EARLY",
                                       "available_at {0} is before the first lawful availability date {1} for "
                                       "impound {2}.".format(available.isoformat(), first_available.isoformat(),
                                                             impound.impound_id), "available_at")
                    if expires <= available:
                        raise _Refusal("VALIDATION_ERROR",
                                       "expires_at must be after available_at {0}.".format(available.isoformat()),
                                       "expires_at")
                    if now >= _deadline_end(expires):
                        raise _Refusal("VALIDATION_ERROR",
                                       "expires_at {0} has already passed.".format(expires.isoformat()),
                                       "expires_at")
                    if rsn == "BEHAVIOR" and self._latest_evaluation(intake.intake_id) is None:
                        raise _Refusal("NO_BEHAVIORAL_EVALUATION",
                                       "A BEHAVIOR offer needs the latest ACTIVE behavioral evaluation for kennel "
                                       "intake {0}.".format(intake.intake_id), "reason")
                    wire = self._build(
                        TransferOffer, transfer_offer_id=toid, version=current.version + 1, animal_id=aid,
                        shelter_id=SHELTER_ID, species=impound.species, sex=impound.sex, breed=impound.breed,
                        age_weeks=impound.age_weeks, weight_lb=self._offer_weight(aid, impound), reason=rsn,
                        available_at=available.isoformat(), expires_at=expires.isoformat(), status="ACTIVE",
                    )

            key = "{0}@{1}".format(wire.transfer_offer_id, wire.version)
            data["transfer_offers"][key] = wire.model_dump()
            self._install(data)
            return self.config.transfer_offers[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_transfer_offers(
        self,
        transfer_offer_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List sent transfer offers, including corrected and voided versions, with every wire field intact.

        Args:
            transfer_offer_id: Optional TransferOffer business ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            include_history: True returns every version; False returns the highest version per transfer_offer_id.

        Returns:
            records: array of the exact offer objects with transfer_offer_id, version, animal_id, shelter_id,
            species, sex, breed, age_weeks, weight_lb, reason, available_at, expires_at and status; plus count.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be true or false.", "include_history")
            if include_history:
                records = list(self.config.transfer_offers.values())
            else:
                records = self._current_records(self.config.transfer_offers, "transfer_offer_id")
            if transfer_offer_id is not None:
                records = [r for r in records if r.transfer_offer_id == transfer_offer_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.transfer_offer_id, r.version))
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- transfer acceptances
    @tool
    def import_transfer_acceptance(
        self,
        transfer_acceptance_id: str,
        version: int,
        transfer_offer_id: str,
        transfer_offer_version: int,
        animal_id: str,
        decision: Literal["ACCEPTED", "DECLINED"],
        custody_effective_at: Optional[str],
        status: Literal["ACTIVE", "VOID"],
    ) -> dict:
        """Import WNC Rescue Partners' versioned transfer decision verbatim, including DECLINED and withdrawals.

        The animal must still have an open kennel intake with a current ACTIVE impound, so custody cannot pass
        while animal control has withdrawn the impound.

        Args:
            transfer_acceptance_id: WNCRP business ID, e.g. TRA-2026-0012.
            version: Decision version starting at 1; it must be higher than every stored version.
            transfer_offer_id: Transfer offer business ID answered.
            transfer_offer_version: Exact transfer offer version answered; it must be the current version.
            animal_id: Animal covered; must match the named offer.
            decision: ACCEPTED or DECLINED.
            custody_effective_at: ISO 8601 UTC custody instant for an ACTIVE ACCEPTED decision, within
                available_at 00:00 to expires_at 23:59:59 America/New_York; null for DECLINED or VOID.
            status: ACTIVE, or VOID to withdraw the decision before custody passes (VOID is terminal).

        Returns:
            The stored decision with transfer_acceptance_id, version, transfer_offer_id, transfer_offer_version,
            animal_id, decision, custody_effective_at and status. Custody passes when the clock reaches an ACTIVE
            ACCEPTED custody_effective_at.
        """
        try:
            tid = self._need_str(transfer_acceptance_id, "transfer_acceptance_id")
            ver = self._need_int(version, "version", 1)
            oid = self._need_str(transfer_offer_id, "transfer_offer_id")
            over = self._need_int(transfer_offer_version, "transfer_offer_version", 1)
            aid = self._need_str(animal_id, "animal_id")
            dec = self._need_enum(decision, "decision", DECISIONS)
            st = self._need_enum(status, "status", STATUSES)
            custody_value: Optional[str] = None
            custody_dt: Optional[datetime] = None
            if custody_effective_at is not None:
                custody_dt = self._need_ts(custody_effective_at, "custody_effective_at")
                custody_value = custody_effective_at

            offer = self.config.transfer_offers.get("{0}@{1}".format(oid, over))
            if offer is None:
                raise _Refusal("UNKNOWN_TRANSFER_OFFER",
                               "BRAS never sent transfer offer {0} version {1}.".format(oid, over),
                               "transfer_offer_id")
            current_offer = self._current_version(self.config.transfer_offers, "transfer_offer_id", oid)
            if current_offer is None or current_offer.version != over:
                raise _Refusal("OFFER_SUPERSEDED",
                               "Transfer offer {0} version {1} is no longer current; the current version is "
                               "{2}.".format(oid, over, current_offer.version if current_offer else "none"),
                               "transfer_offer_version")
            if offer.status != "ACTIVE":
                raise _Refusal("OFFER_VOID",
                               "Transfer offer {0} version {1} is VOID; no decision can be recorded against it.".format(
                                   oid, over), "transfer_offer_id")
            if offer.animal_id != aid:
                raise _Refusal("ANIMAL_MISMATCH",
                               "Transfer offer {0} version {1} is for animal {2}, not {3}.".format(
                                   oid, over, offer.animal_id, aid), "animal_id")
            now = self._now()
            available = _parse_date(offer.available_at)
            expires = _parse_date(offer.expires_at)
            if now >= _deadline_end(expires):
                raise _Refusal("OFFER_EXPIRED",
                               "Transfer offer {0} version {1} expired on {2}.".format(oid, over, offer.expires_at),
                               "transfer_offer_id")
            if st == "ACTIVE" and dec == "ACCEPTED":
                if custody_dt is None:
                    raise _Refusal("VALIDATION_ERROR",
                                   "An ACTIVE ACCEPTED decision needs custody_effective_at; null is only for DECLINED "
                                   "or VOID.", "custody_effective_at")
                if custody_dt < _local_midnight_utc(available) or custody_dt >= _deadline_end(expires):
                    raise _Refusal("VALIDATION_ERROR",
                                   "custody_effective_at must fall between {0} 00:00 and {1} 23:59:59 "
                                   "America/New_York.".format(offer.available_at, offer.expires_at),
                                   "custody_effective_at")
            elif custody_value is not None:
                raise _Refusal("VALIDATION_ERROR",
                               "custody_effective_at must be null for decision {0} with status {1}.".format(dec, st),
                               "custody_effective_at")

            key = "{0}@{1}".format(tid, ver)
            if key in self.config.transfer_acceptances:
                raise _Refusal("DUPLICATE_RECORD",
                               "Transfer acceptance already exists for transfer_acceptance_id {0} and version "
                               "{1}.".format(tid, ver), "transfer_acceptance_id")
            current = self._current_version(self.config.transfer_acceptances, "transfer_acceptance_id", tid)
            if current is not None and ver <= current.version:
                raise _Refusal("STALE_VERSION",
                               "Transfer acceptance {0} already holds version {1}; a new version must be "
                               "higher.".format(tid, current.version), "version")
            if current is not None:
                if current.status == "VOID":
                    raise _Refusal("ACCEPTANCE_VOID",
                                   "Transfer acceptance {0} version {1} is VOID and terminal.".format(tid,
                                                                                                    current.version),
                                   "transfer_acceptance_id")
                if current.decision == "ACCEPTED" and current.status == "ACTIVE" and current.custody_effective_at:
                    if _safe_ts(current.custody_effective_at) <= now:
                        raise _Refusal("CUSTODY_TERMINAL",
                                       "Rescue custody under acceptance {0} passed at {1}; the acceptance is terminal "
                                       "and cannot be corrected or voided.".format(
                                           tid, current.custody_effective_at), "transfer_acceptance_id")
                if (current.transfer_offer_id != oid or current.transfer_offer_version != over
                        or current.animal_id != aid):
                    raise _Refusal("IMMUTABLE_FIELD_CHANGED",
                                   "Transfer acceptance {0} answers offer {1} version {2} for animal {3}; that link "
                                   "cannot change.".format(tid, current.transfer_offer_id,
                                                           current.transfer_offer_version, current.animal_id),
                                   "transfer_offer_id")
            self._prerequisites(aid)
            if st == "ACTIVE":
                for other in self._current_records(self.config.transfer_acceptances, "transfer_acceptance_id"):
                    if other.transfer_acceptance_id == tid:
                        continue
                    if (other.status == "ACTIVE" and other.transfer_offer_id == oid
                            and other.transfer_offer_version == over):
                        raise _Refusal("ACTIVE_ACCEPTANCE_EXISTS",
                                       "Transfer offer {0} version {1} is already answered by ACTIVE acceptance "
                                       "{2}.".format(oid, over, other.transfer_acceptance_id),
                                       "transfer_acceptance_id")

            acceptance = self._build(
                ReceivedTransferAcceptance, transfer_acceptance_id=tid, version=ver, transfer_offer_id=oid,
                transfer_offer_version=over, animal_id=aid, decision=dec,
                custody_effective_at=custody_value, status=st,
            )
            data = self.config.model_dump()
            data["transfer_acceptances"][key] = acceptance.model_dump()
            self._install(data)
            return self.config.transfer_acceptances[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_transfer_acceptances(
        self,
        transfer_acceptance_id: Optional[str] = None,
        transfer_offer_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: bool = True,
    ) -> dict:
        """List imported WNCRP decisions, including corrected and voided versions, with every wire field intact.

        Args:
            transfer_acceptance_id: Optional decision business ID filter.
            transfer_offer_id: Optional answered transfer offer business ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            include_history: True returns every version; False returns the highest version per acceptance ID.

        Returns:
            records: array of the exact decision objects with transfer_acceptance_id, version, transfer_offer_id,
            transfer_offer_version, animal_id, decision, custody_effective_at and status; plus count.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if not isinstance(include_history, bool):
                raise _Refusal("VALIDATION_ERROR", "include_history must be true or false.", "include_history")
            if include_history:
                records = list(self.config.transfer_acceptances.values())
            else:
                records = self._current_records(self.config.transfer_acceptances, "transfer_acceptance_id")
            if transfer_acceptance_id is not None:
                records = [r for r in records if r.transfer_acceptance_id == transfer_acceptance_id]
            if transfer_offer_id is not None:
                records = [r for r in records if r.transfer_offer_id == transfer_offer_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            records.sort(key=lambda r: (r.transfer_acceptance_id, r.version))
            return {"records": [r.model_dump() for r in records], "count": len(records)}
        except _Refusal as exc:
            return exc.envelope()

    # ---------------------------------------------------------------- placements
    @tool
    def create_placement(
        self,
        animal_id: str,
        placement_type: Literal["FOSTER", "ADOPTION"],
        counterparty: str,
        placement_date: str,
    ) -> dict:
        """Record a foster or adoption placement only when open custody and current clinical evidence support it.

        Args:
            animal_id: Animal placed; must have an open kennel intake and a current ACTIVE impound.
            placement_type: FOSTER or ADOPTION; NEEDS_TREATMENT permits FOSTER only and UNFIT blocks both.
            counterparty: Local foster household or adopter name; must not be blank.
            placement_date: Local America/New_York date (YYYY-MM-DD) on or after the first lawful availability
                date and not after the current local date.

        Returns:
            The PlacementRecord with placement_id, animal_id, intake_id, placement_type, counterparty,
            placement_date, the exam_request_id/version and exam_report_id/version used, and status.
        """
        try:
            aid = self._need_str(animal_id, "animal_id")
            ptype = self._need_enum(placement_type, "placement_type", PLACEMENT_TYPES)
            other = self._need_str(counterparty, "counterparty")
            placed_on = self._need_date(placement_date, "placement_date")

            intake, impound = self._prerequisites(aid)
            for active in self._active_placements(aid):
                raise _Refusal("ACTIVE_PLACEMENT",
                               "Animal {0} already has ACTIVE placement {1}; void it first.".format(
                                   aid, active.placement_id), "animal_id")
            for acceptance in self._active_accepted(aid):
                raise _Refusal("TRANSFER_ACCEPTED",
                               "Animal {0} has ACTIVE ACCEPTED transfer acceptance {1}; rescue custody governs this "
                               "animal.".format(aid, acceptance.transfer_acceptance_id), "animal_id")

            first_available = _first_available_date(impound.hold_type, impound.intake_at, impound.held_until)
            if placed_on < first_available:
                raise _Refusal("HOLD_NOT_RELEASED",
                               "placement_date {0} is before the first lawful availability date {1} for impound "
                               "{2}.".format(placed_on.isoformat(), first_available.isoformat(),
                                             impound.impound_id), "placement_date")
            if placed_on > self._local_today():
                raise _Refusal("VALIDATION_ERROR", "placement_date must not be after the current local date.",
                               "placement_date")

            request, report = self._exam_evidence(aid)
            if request is None:
                raise _Refusal("NO_CURRENT_EXAM_REQUEST",
                               "Animal {0} has no ACTIVE exam request; export one to FBVC first.".format(aid),
                               "animal_id")
            if report is None:
                raise _Refusal("NO_CURRENT_EXAM_REPORT",
                               "Exam request {0} version {1} has no current ACTIVE exam report.".format(
                                   request.exam_request_id, request.version), "animal_id")
            if not report.fit_for_adoption:
                raise _Refusal("EXAM_NOT_FIT",
                               "Exam report {0} version {1} does not record fit_for_adoption.".format(
                                   report.exam_report_id, report.version), "animal_id")
            if report.findings == "UNFIT":
                raise _Refusal("EXAM_UNFIT",
                               "Exam report {0} finds the animal UNFIT; neither foster nor adoption is "
                               "allowed.".format(report.exam_report_id), "placement_type")
            if report.findings == "NEEDS_TREATMENT" and ptype == "ADOPTION":
                raise _Refusal("ADOPTION_NEEDS_TREATMENT",
                               "Findings NEEDS_TREATMENT permit FOSTER only; adoption needs HEALTHY findings.",
                               "placement_type")

            placement_id, sequence = self._next_placement_id()
            placement = self._build(
                PlacementRecord, placement_id=placement_id, animal_id=aid, intake_id=intake.intake_id,
                placement_type=ptype, counterparty=other, placement_date=placed_on.isoformat(),
                exam_request_id=request.exam_request_id, exam_request_version=request.version,
                exam_report_id=report.exam_report_id, exam_report_version=report.version, status="ACTIVE",
            )
            data = self.config.model_dump()
            data["placements"][placement_id] = placement.model_dump()
            data["placement_seq"] = sequence
            self._install(data)
            return self.config.placements[placement_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_placement(self, placement_id: str) -> dict:
        """Retire a local foster or adoption placement that was recorded in error or must be replaced.

        Args:
            placement_id: Local PlacementRecord ID to retire.

        Returns:
            The updated PlacementRecord with status VOID; kennel intake, exam and transfer records are untouched.
            Refusals cover an unknown or already VOID placement.
        """
        try:
            pid = self._need_str(placement_id, "placement_id")
            placement = self.config.placements.get(pid)
            if placement is None:
                raise _Refusal("NOT_FOUND", "No placement {0} exists.".format(pid), "placement_id")
            if placement.status == "VOID":
                raise _Refusal("ALREADY_VOID", "Placement {0} is already VOID.".format(pid), "placement_id")
            data = self.config.model_dump()
            data["placements"][pid]["status"] = "VOID"
            self._install(data)
            return self.config.placements[pid].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_placements(
        self,
        placement_id: Optional[str] = None,
        animal_id: Optional[str] = None,
        status: Optional[str] = None,
        placement_type: Optional[str] = None,
    ) -> dict:
        """List local foster and adoption placements with the exam evidence used and whether it is still current.

        Args:
            placement_id: Optional local PlacementRecord ID filter.
            animal_id: Optional animal business ID filter.
            status: Optional ACTIVE or VOID filter.
            placement_type: Optional FOSTER or ADOPTION filter.

        Returns:
            records: array of PlacementRecord objects with every stored field plus evidence_current, which is true
            only while the cited report is still the current ACTIVE report for the current exam request; plus count.
        """
        try:
            if status is not None:
                self._need_enum(status, "status", STATUSES)
            if placement_type is not None:
                self._need_enum(placement_type, "placement_type", PLACEMENT_TYPES)
            records = list(self.config.placements.values())
            if placement_id is not None:
                records = [r for r in records if r.placement_id == placement_id]
            if animal_id is not None:
                records = [r for r in records if r.animal_id == animal_id]
            if status is not None:
                records = [r for r in records if r.status == status]
            if placement_type is not None:
                records = [r for r in records if r.placement_type == placement_type]
            records.sort(key=lambda r: r.placement_id)
            output = []
            for record in records:
                payload = record.model_dump()
                payload["evidence_current"] = self._evidence_current(record)
                output.append(payload)
            return {"records": output, "count": len(output)}
        except _Refusal as exc:
            return exc.envelope()

    def _evidence_current(self, placement: PlacementRecord) -> bool:
        request = self._current_exam_request(placement.animal_id)
        if request is None:
            return False
        if request.exam_request_id != placement.exam_request_id or request.version != placement.exam_request_version:
            return False
        report = self._current_version(self.config.received_exam_reports, "exam_report_id",
                                       placement.exam_report_id)
        if report is None or report.status != "ACTIVE" or report.version != placement.exam_report_version:
            return False
        return (report.exam_request_id == placement.exam_request_id
                and report.exam_request_version == placement.exam_request_version)

    # ---------------------------------------------------------------- clearance
    @tool
    def get_placement_clearance(self, animal_id: str) -> dict:
        """Report read-only whether an animal may today be fostered or adopted, naming evidence and blockers.

        Args:
            animal_id: Animal business ID to evaluate.

        Returns:
            The resolved intake, current impound and hold state, first_available_date and hold_released, the current
            exam request and report with findings and fit_for_adoption, any active accepted transfer acceptance or
            passed rescue custody, plus foster_allowed, adoption_allowed and blocking_reasons codes.
        """
        try:
            aid = self._need_str(animal_id, "animal_id")
            now = self._now()
            outcome = {
                "animal_id": aid,
                "intake_id": None,
                "intake_status": None,
                "impound_id": None,
                "impound_version": None,
                "impound_status": None,
                "hold_type": None,
                "held_until": None,
                "first_available_date": None,
                "hold_released": False,
                "current_exam_request_id": None,
                "current_exam_request_version": None,
                "current_exam_report_id": None,
                "current_exam_report_version": None,
                "findings": None,
                "fit_for_adoption": None,
                "active_accepted_transfer_acceptance_id": None,
                "rescue_custody_effective_at": None,
                "foster_allowed": False,
                "adoption_allowed": False,
                "blocking_reasons": [],
            }
            flags = {code: False for code in _CLEARANCE_ORDER}
            intake = self._open_intake(aid)
            if intake is None:
                intake = self._latest_active_intake(aid)
                if intake is None:
                    flags["NO_ACTIVE_INTAKE"] = True
            if intake is not None:
                outcome["intake_id"] = intake.intake_id
                outcome["intake_status"] = intake.status
                impound = self._intake_impound(intake)
                if impound is None or impound.status != "ACTIVE":
                    flags["IMPOUND_NOT_CURRENT_ACTIVE"] = True
                else:
                    outcome["impound_id"] = impound.impound_id
                    outcome["impound_version"] = impound.version
                    outcome["impound_status"] = impound.status
                    outcome["hold_type"] = impound.hold_type
                    outcome["held_until"] = impound.held_until
                    first_available = _first_available_date(impound.hold_type, impound.intake_at,
                                                            impound.held_until)
                    outcome["first_available_date"] = first_available.isoformat()
                    released = now >= _local_midnight_utc(first_available)
                    outcome["hold_released"] = released
                    if not released:
                        flags["HOLD_NOT_RELEASED"] = True
                request, report = self._exam_evidence(aid)
                if request is None:
                    flags["NO_CURRENT_EXAM_REQUEST"] = True
                else:
                    outcome["current_exam_request_id"] = request.exam_request_id
                    outcome["current_exam_request_version"] = request.version
                    if report is None:
                        flags["NO_CURRENT_EXAM_REPORT"] = True
                    else:
                        outcome["current_exam_report_id"] = report.exam_report_id
                        outcome["current_exam_report_version"] = report.version
                        outcome["findings"] = report.findings
                        outcome["fit_for_adoption"] = report.fit_for_adoption
                        if not report.fit_for_adoption:
                            flags["EXAM_NOT_FIT"] = True
                        if report.findings == "UNFIT":
                            flags["EXAM_UNFIT"] = True
                        if report.findings == "NEEDS_TREATMENT":
                            flags["ADOPTION_NEEDS_TREATMENT"] = True
                if self._active_placements(aid):
                    flags["ACTIVE_PLACEMENT"] = True
                accepted = self._active_accepted(aid)
                custody_passed = self._intake_rescue_closed(intake)
                if accepted:
                    outcome["active_accepted_transfer_acceptance_id"] = accepted[-1].transfer_acceptance_id
                    outcome["rescue_custody_effective_at"] = accepted[-1].custody_effective_at
                    if not custody_passed:
                        flags["TRANSFER_ACCEPTED"] = True
                if custody_passed:
                    flags["RESCUE_CUSTODY_PASSED"] = True

                evidence_ok = (report is not None and report.fit_for_adoption and report.findings != "UNFIT")
                custody_block = bool(accepted) or custody_passed or self._intake_closed(intake)
                outcome["foster_allowed"] = bool(
                    evidence_ok and outcome["hold_released"] and not flags["IMPOUND_NOT_CURRENT_ACTIVE"]
                    and not flags["ACTIVE_PLACEMENT"] and not custody_block)
                outcome["adoption_allowed"] = bool(
                    outcome["foster_allowed"] and report is not None and report.findings == "HEALTHY")
            outcome["blocking_reasons"] = [code for code in _CLEARANCE_ORDER if flags[code]]
            return outcome
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    SaferResponses,
    ReceivedImpoundRecord,
    KennelIntake,
    BehavioralEvaluation,
    ExamRequest,
    ReceivedExamReport,
    TransferOffer,
    ReceivedTransferAcceptance,
    PlacementRecord,
    MainModel,
]

TOOL_CLASS = BlueRidgeShelter
