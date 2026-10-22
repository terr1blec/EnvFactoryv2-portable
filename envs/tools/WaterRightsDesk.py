from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------
USE_TYPES = [
    "irrigation", "municipal", "industrial", "domestic", "stock_watering",
    "commercial", "power_generation", "recreation", "environmental_flow",
    "augmentation", "exchange", "reservoir_storage",
]
STRUCTURE_TYPES = [
    "headgate", "well", "pump", "reservoir", "ditch_screen", "tunnel",
    "direct_diversion",
]
WATER_DISTRICTS = [
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12",
    "13", "14", "15", "16", "17", "18", "19", "20", "21",
]
RIGHT_TYPES = ["conditional", "absolute", "changed", "abandoned", "dismissed"]
PETITION_TYPES = [
    "change_of_place", "change_of_use", "change_of_point", "exchange", "augmentation",
]
APPLICATION_STATUSES = [
    "draft", "filed", "noticed", "under_opposition", "under_review",
    "recommend_issuance", "denied", "dismissed", "withdrawn",
]
PROCEEDING_RULINGS = ["abandoned", "forfeited", "not_abandoned"]
DEADLINE_CATEGORIES = [
    "diligence", "completion", "report", "notice_response", "nonuse_forfeiture",
]
HOLDER_TYPES = [
    "individual", "entity", "municipality", "ditch_company",
    "irrigation_district", "state", "federal",
]
SOURCE_TYPES = ["stream", "reservoir", "underground", "lake", "spring"]


# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------
class DivisionProfile(BaseModel):
    """Singleton identity and clock of the desk."""

    division_profile_id: str = Field(..., description="Primary key of the profile.")
    division_number: str = Field(..., description="DWR division number.")
    division_name: str = Field(..., description="Division name.")
    division_engineer: str = Field(..., description="Engineer name.")
    state_code: str = Field(..., description="State code.")
    max_cfs_preference: float = Field(..., ge=0, description="Maximum cfs for preference.")
    policy_windows: Dict[str, Union[int, str]] = Field(
        ..., description="Statutory intervals: diligence_interval_years, notice_period_days, "
        "completion_grace_years, nonuse_forfeiture_years, report_due_day_mm_dd."
    )


class WaterSource(BaseModel):
    """Reference record for the water source from which a right is diverted."""

    water_source_id: str = Field(..., description="Primary key.")
    name: str = Field(..., description="Display name.")
    river_basin: str = Field(..., description="Basin name.")
    water_district_code: str = Field(..., description="Water district code.")
    source_type: str = Field(..., description="One of: stream, reservoir, underground, lake, spring.")
    admin_unit: str = Field(..., description="Administrative unit.")
    is_fully_appropriated: bool = Field(..., description="True if new applications are rejected.")

    @field_validator("source_type")
    @classmethod
    def _check_source_type(cls, v: str) -> str:
        if v not in SOURCE_TYPES:
            raise ValueError(f"source_type must be one of {SOURCE_TYPES}")
        return v


class RightHolder(BaseModel):
    """Party who may own a water right."""

    right_holder_id: str = Field(..., description="Primary key.")
    legal_name: str = Field(..., description="Legal name.")
    holder_type: str = Field(..., description="Validated holder type.")
    address: str = Field(..., description="Street address.")
    contact_email: str = Field(..., description="Email address.")
    is_applicant: bool = Field(default=False, description="Whether this holder is the initial applicant.")
    active: bool = Field(default=True, description="Whether the holder may hold rights or file oppositions.")

    @field_validator("holder_type")
    @classmethod
    def _check_holder_type(cls, v: str) -> str:
        if v not in HOLDER_TYPES:
            raise ValueError(f"holder_type must be one of {HOLDER_TYPES}")
        return v


class PointOfDiversion(BaseModel):
    """Where and by what structure the water is diverted."""

    point_id: str = Field(..., description="Primary key.")
    application_id: str = Field("", description="Owning application.")
    structure_type: str = Field(..., description="Validated structure type.")
    stream_mile: float = Field(default=0.0, ge=0, description="Stream mile location.")
    latitude: float = Field(default=0.0, description="Latitude.")
    longitude: float = Field(default=0.0, description="Longitude.")
    structures_geographic_name: str = Field(default="", description="Geographic name.")
    well_permit_number: Optional[str] = Field(default=None, description="Permit number for wells.")

    @field_validator("structure_type")
    @classmethod
    def _check_structure_type(cls, v: str) -> str:
        if v not in STRUCTURE_TYPES:
            raise ValueError(f"structure_type must be one of {STRUCTURE_TYPES}")
        return v


class WaterRightApplication(BaseModel):
    """Root state machine for a new direct appropriation."""

    application_id: str = Field(..., description="Primary key.")
    right_holder_id: str = Field(..., description="Applicant; immutable.")
    water_source_id: str = Field(..., description="Source; immutable.")
    case_number: str = Field(..., description="Water court case number.")
    water_division: str = Field(..., description="Water division.")
    application_date: str = Field(..., description="Date of filing; sets priority_date.")
    priority_date: str = Field(..., description="Preserved at filing and never re-set.")
    requested_amount_cfs: float = Field(..., ge=0, description="Requested flow in cfs.")
    requested_amount_af: float = Field(..., ge=0, description="Requested volume in acre-feet.")
    use_type: str = Field(..., description="Validated use type.")
    purpose_of_use: str = Field(default="", description="Free text purpose.")
    points_of_diversion: List[PointOfDiversion] = Field(default=[], description="Points of diversion.")
    places_of_use: List[str] = Field(default=[], description="Place-of-use strings.")
    status: str = Field(default="filed", description="Current application status.")
    statement_of_opposition_ids: List[str] = Field(default=[], description="Opposition ids.")
    diligence_interval_years: int = Field(default=6, ge=1, description="Statutory diligence interval.")
    created_at: str = Field(..., description="ISO timestamp.")
    updated_at: str = Field(..., description="ISO timestamp of last change.")

    @field_validator("use_type")
    @classmethod
    def _check_use_type(cls, v: str) -> str:
        if v not in USE_TYPES:
            raise ValueError(f"use_type must be one of {USE_TYPES}")
        return v

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in APPLICATION_STATUSES:
            raise ValueError(f"status must be one of {APPLICATION_STATUSES}")
        return v


class Opposition(BaseModel):
    """Third-party statement of opposition to a noticed application."""

    opposition_id: str = Field(..., description="Primary key.")
    application_id: str = Field(..., description="Owning application.")
    opponent_id: str = Field(..., description="RightHolder id of the opponent.")
    filed_date: str = Field(..., description="Date of filing.")
    grounds: str = Field(default="", description="Grounds text.")
    status: str = Field(default="pending", description="pending or resolved.")
    resolution_note: str = Field(default="", description="Note entered by resolve_opposition.")
    resolved_date: Optional[str] = Field(default=None, description="Date of resolution.")

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("pending", "resolved"):
            raise ValueError("status must be pending or resolved")
        return v


class WaterRight(BaseModel):
    """Aggregated decree record, entering as conditional and perfected to absolute."""

    decree_id: str = Field(..., description="Primary key.")
    application_id: str = Field(..., description="Originating application.")
    right_holder_id: str = Field(..., description="Owner.")
    water_source_id: str = Field(..., description="Source.")
    case_number: str = Field(..., description="Court case number.")
    amount_cfs: float = Field(..., ge=0, description="Decreed cfs amount.")
    amount_af: float = Field(..., ge=0, description="Decreed acre-feet amount.")
    use_type: str = Field(..., description="Validated use type.")
    decree_date: str = Field(..., description="Date of issuance.")
    priority_date: str = Field(..., description="Preserved from application and never re-set.")
    right_type: str = Field(default="conditional", description="conditional, absolute, changed, abandoned, dismissed.")
    diligence_due_date: Optional[str] = Field(default=None, description="Next diligence due date.")
    diligence_last_filed: Optional[str] = Field(default=None, description="Date of last accepted diligence filing.")
    completion_deadline: Optional[str] = Field(default=None, description="Derived from the diligence ladder.")
    points_of_diversion: List[PointOfDiversion] = Field(default=[], description="Points of diversion.")
    place_of_use: str = Field(default="", description="Amended by change petitions.")
    status: str = Field(default="active", description="active, abandoned, forfeited, dismissed.")
    is_ongoing: bool = Field(default=True, description="Whether the right remains in good standing.")
    abandonment_proceeding_id: Optional[str] = Field(default=None, description="Set when a proceeding is opened.")
    created_at: str = Field(..., description="ISO timestamp.")
    updated_at: str = Field(..., description="ISO timestamp of last change.")

    @field_validator("use_type")
    @classmethod
    def _check_use_type(cls, v: str) -> str:
        if v not in USE_TYPES:
            raise ValueError(f"use_type must be one of {USE_TYPES}")
        return v

    @field_validator("right_type")
    @classmethod
    def _check_right_type(cls, v: str) -> str:
        if v not in RIGHT_TYPES:
            raise ValueError(f"right_type must be one of {RIGHT_TYPES}")
        return v

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("active", "abandoned", "forfeited", "dismissed"):
            raise ValueError("status must be active, abandoned, forfeited, or dismissed")
        return v


class DiligenceReport(BaseModel):
    """Evidence a conditional right remains viable."""

    diligence_id: str = Field(..., description="Primary key.")
    decree_id: str = Field(..., description="Owning decree.")
    filed_date: str = Field(..., description="Date filed.")
    period_ending: str = Field(..., description="End of diligence period covered.")
    substantial_progress: bool = Field(..., description="Whether substantial progress was shown.")
    progress_toward_construction: str = Field(default="", description="Free text.")
    documents: List[str] = Field(default=[], description="Supporting documents.")
    status: str = Field(default="submitted", description="submitted, accepted, found_insufficient.")
    ruling_date: Optional[str] = Field(default=None, description="Date ruled.")
    next_diligence_due: Optional[str] = Field(default=None, description="Next diligence due date after acceptance.")

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("submitted", "accepted", "found_insufficient"):
            raise ValueError("status must be submitted, accepted, or found_insufficient")
        return v


class ProofOfCompletion(BaseModel):
    """Filing that provokes verification of construction and beneficial use."""

    completion_id: str = Field(..., description="Primary key.")
    decree_id: str = Field(..., description="Owning decree.")
    filed_date: str = Field(..., description="Date filed.")
    construction_completed_date: str = Field(..., description="Date of construction completion.")
    water_first_applied_date: str = Field(..., description="Date of first beneficial application.")
    evidence: str = Field(default="", description="Supporting evidence text.")
    status: str = Field(default="submitted", description="submitted, verified, rejected.")
    ruling_date: Optional[str] = Field(default=None, description="Date of verification ruling.")
    absolute_decree_date: Optional[str] = Field(default=None, description="Date of issuance of absolute decree.")

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("submitted", "verified", "rejected"):
            raise ValueError("status must be submitted, verified, or rejected")
        return v


class WaterUseReport(BaseModel):
    """Annual reported diversion and use of an absolute right."""

    report_id: str = Field(..., description="Primary key.")
    decree_id: str = Field(..., description="Owning decree.")
    report_year: int = Field(..., description="Calendar year reported.")
    diversion_amount_af: float = Field(..., ge=0, description="Volume diverted in acre-feet.")
    consumptive_use_amount_af: float = Field(..., ge=0, description="Consumptive use in acre-feet.")
    use_type: str = Field(..., description="Validated use type.")
    diversion_days: int = Field(..., ge=0, description="Number of diversion days.")
    due_date: str = Field(..., description="Derived as March 1 following report year.")
    status: str = Field(default="filed", description="due, filed, late, waived.")
    filed_date: str = Field(..., description="Date filed.")

    @field_validator("use_type")
    @classmethod
    def _check_use_type(cls, v: str) -> str:
        if v not in USE_TYPES:
            raise ValueError(f"use_type must be one of {USE_TYPES}")
        return v

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("due", "filed", "late", "waived"):
            raise ValueError("status must be due, filed, late, or waived")
        return v


class ChangePetition(BaseModel):
    """Change of place, type, or point of diversion preserving priority."""

    petition_id: str = Field(..., description="Primary key.")
    decree_id: str = Field(..., description="Owning decree.")
    case_number: str = Field(..., description="Court case number.")
    petition_type: str = Field(..., description="Validated petition type.")
    old_diversion_point_id: Optional[str] = Field(default=None, description="Source point.")
    new_diversion_point_id: Optional[str] = Field(default=None, description="New point.")
    old_use_type: Optional[str] = Field(default=None, description="Previous use.")
    new_use_type: Optional[str] = Field(default=None, description="Requested use.")
    old_place_of_use: Optional[str] = Field(default=None, description="Previous place.")
    new_place_of_use: Optional[str] = Field(default=None, description="Requested place.")
    filed_date: str = Field(..., description="Date filed.")
    status: str = Field(default="filed", description="filed, noticed, hearing, decreed, denied.")
    decree_amended_date: Optional[str] = Field(default=None, description="Date of approval.")
    priority_preserved: bool = Field(default=True, description="True when decreed; priority never changes.")

    @field_validator("petition_type")
    @classmethod
    def _check_petition_type(cls, v: str) -> str:
        if v not in PETITION_TYPES:
            raise ValueError(f"petition_type must be one of {PETITION_TYPES}")
        return v

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("filed", "noticed", "hearing", "decreed", "denied"):
            raise ValueError("status must be filed, noticed, hearing, decreed, or denied")
        return v

    @field_validator("new_use_type")
    @classmethod
    def _check_new_use(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in USE_TYPES:
            raise ValueError(f"new_use_type must be one of {USE_TYPES}")
        return v


class AbandonmentProceeding(BaseModel):
    """Determination that a right was abandoned or forfeited for prolonged non-use."""

    proceeding_id: str = Field(..., description="Primary key.")
    decree_id: str = Field(..., description="Owning decree.")
    basis_date: str = Field(..., description="Last date of beneficial use.")
    non_use_years_trigger: int = Field(..., ge=0, description="Years of non-use triggering the proceeding.")
    proceeding_date: str = Field(..., description="Date opened.")
    evidence: str = Field(default="", description="Supporting evidence text.")
    status: str = Field(default="opened", description="opened, under_review, ruling_issued.")
    ruling: Optional[str] = Field(default=None, description="abandoned, forfeited, not_abandoned.")
    effective_date: Optional[str] = Field(default=None, description="Date the ruling takes effect.")
    reinstatement_note: Optional[str] = Field(default=None, description="Note for a not_abandoned ruling.")

    @field_validator("status")
    @classmethod
    def _check_status(cls, v: str) -> str:
        if v not in ("opened", "under_review", "ruling_issued"):
            raise ValueError("status must be opened, under_review, or ruling_issued")
        return v

    @field_validator("ruling")
    @classmethod
    def _check_ruling(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in PROCEEDING_RULINGS:
            raise ValueError(f"ruling must be one of {PROCEEDING_RULINGS}")
        return v


def _default_division_profile() -> DivisionProfile:
    """Return the seeded singleton profile used when no profile is supplied."""
    return DivisionProfile(
        division_profile_id="DP-1",
        division_number="1",
        division_name="South Platte",
        division_engineer="E. Smith",
        state_code="CO",
        max_cfs_preference=0.8,
        policy_windows={
            "diligence_interval_years": 6,
            "notice_period_days": 60,
            "completion_grace_years": 2,
            "nonuse_forfeiture_years": 10,
            "report_due_day_mm_dd": "03-01",
        },
    )


class WaterRightsDeskState(BaseModel):
    """Top-level model holding the complete water-rights desk state."""

    current_time: str = Field(default="2025-05-01T08:00:00Z", description="Current time as ISO-8601 string.")
    division_profile: DivisionProfile = Field(default_factory=_default_division_profile, description="Singleton identity and clock of the desk.")
    water_sources: Dict[str, WaterSource] = Field(default={}, description="Water sources keyed by id.")
    right_holders: Dict[str, RightHolder] = Field(default={}, description="Right holders keyed by id.")
    applications: Dict[str, WaterRightApplication] = Field(default={}, description="Applications keyed by id.")
    oppositions: Dict[str, Opposition] = Field(default={}, description="Oppositions keyed by id.")
    decrees: Dict[str, WaterRight] = Field(default={}, description="Water rights keyed by decree id.")
    diligence_reports: Dict[str, DiligenceReport] = Field(default={}, description="Diligence reports keyed by id.")
    completion_proofs: Dict[str, ProofOfCompletion] = Field(default={}, description="Proofs of completion keyed by id.")
    water_use_reports: Dict[str, WaterUseReport] = Field(default={}, description="Water use reports keyed by id.")
    change_petitions: Dict[str, ChangePetition] = Field(default={}, description="Change petitions keyed by id.")
    abandonment_proceedings: Dict[str, AbandonmentProceeding] = Field(default={}, description="Abandonment proceedings keyed by id.")
    # ID counters
    holder_seq: int = Field(default=1000, description="Next RightHolder id number.")
    app_seq: int = Field(default=100, description="Next Application id number.")
    decree_seq: int = Field(default=100, description="Next Decree id number.")
    opposition_seq: int = Field(default=100, description="Next Opposition id number.")
    diligence_seq: int = Field(default=100, description="Next Diligence id number.")
    completion_seq: int = Field(default=100, description="Next Completion id number.")
    report_seq: int = Field(default=100, description="Next Report id number.")
    petition_seq: int = Field(default=100, description="Next Petition id number.")
    proceeding_seq: int = Field(default=100, description="Next Proceeding id number.")
    pod_seq: int = Field(default=100, description="Next PointOfDiversion id number.")
    case_seq: int = Field(default=1000, description="Running counter for case numbers.")
    petition_case_seq: int = Field(default=1000, description="Running counter for petition case numbers.")


DATABASE_SCHEMA = [
    DivisionProfile,
    WaterSource,
    RightHolder,
    PointOfDiversion,
    WaterRightApplication,
    Opposition,
    WaterRight,
    DiligenceReport,
    ProofOfCompletion,
    WaterUseReport,
    ChangePetition,
    AbandonmentProceeding,
    WaterRightsDeskState,
]

AUTHORING_POLICY = {
    "seed": [
        "/division_profile",
        "/water_sources",
        "/right_holders",
        "/applications",
        "/oppositions",
        "/decrees",
        "/diligence_reports",
        "/completion_proofs",
        "/water_use_reports",
        "/change_petitions",
        "/abandonment_proceedings",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/applications/*/priority_date",
        "/decrees/*/priority_date",
        "/applications/*/right_holder_id",
        "/applications/*/water_source_id",
    ],
    "collections": {
        "/applications": {"key": "application_id", "counter": "/app_seq"},
        "/decrees": {"key": "decree_id", "counter": "/decree_seq"},
        "/oppositions": {"key": "opposition_id", "counter": "/opposition_seq"},
        "/diligence_reports": {"key": "diligence_id", "counter": "/diligence_seq"},
        "/completion_proofs": {"key": "completion_id", "counter": "/completion_seq"},
        "/water_use_reports": {"key": "report_id", "counter": "/report_seq"},
        "/change_petitions": {"key": "petition_id", "counter": "/petition_seq"},
        "/abandonment_proceedings": {"key": "proceeding_id", "counter": "/proceeding_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants when the host author rewrites state.

    Priority dates are immutable; application/holder/source binding is fixed.
    Counters and clocks are runtime-owned and excluded from audit.
    """
    before_apps = before.get("applications", {}) or {}
    after_apps = after.get("applications", {}) or {}
    for app_id, app in after_apps.items():
        old = before_apps.get(app_id)
        if old is None:
            continue
        if old.get("priority_date") != app.get("priority_date"):
            raise ValueError(
                f"Application {app_id} priority_date is immutable: "
                f"expected {old.get('priority_date')}, got {app.get('priority_date')}."
            )
        if old.get("right_holder_id") != app.get("right_holder_id"):
            raise ValueError(
                f"Application {app_id} right_holder_id is immutable: "
                f"expected {old.get('right_holder_id')}, got {app.get('right_holder_id')}."
            )
        if old.get("water_source_id") != app.get("water_source_id"):
            raise ValueError(
                f"Application {app_id} water_source_id is immutable: "
                f"expected {old.get('water_source_id')}, got {app.get('water_source_id')}."
            )

    before_decrees = before.get("decrees", {}) or {}
    after_decrees = after.get("decrees", {}) or {}
    for dec_id, dec in after_decrees.items():
        old = before_decrees.get(dec_id)
        if old is None:
            continue
        if old.get("priority_date") != dec.get("priority_date"):
            raise ValueError(
                f"Decree {dec_id} priority_date is immutable: "
                f"expected {old.get('priority_date')}, got {dec.get('priority_date')}."
            )
        if old.get("application_id") != dec.get("application_id"):
            raise ValueError(
                f"Decree {dec_id} application_id is immutable: "
                f"expected {old.get('application_id')}, got {dec.get('application_id')}."
            )


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------
class WaterRightsDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        if "division_profile" not in config:
            config = dict(config)
            config["division_profile"] = {
                "division_profile_id": "DP-1",
                "division_number": "1",
                "division_name": "South Platte",
                "division_engineer": "E. Smith",
                "state_code": "CO",
                "max_cfs_preference": 0.8,
                "policy_windows": {
                    "diligence_interval_years": 6,
                    "notice_period_days": 60,
                    "completion_grace_years": 2,
                    "nonuse_forfeiture_years": 10,
                    "report_due_day_mm_dd": "03-01",
                },
            }
        # Seed reference water sources if absent.
        if "water_sources" not in config or not config["water_sources"]:
            config = dict(config)
            sources = config.setdefault("water_sources", {})
            sources.setdefault("WS-AR2", {
                "water_source_id": "WS-AR2", "name": "Arkansas River",
                "river_basin": "Arkansas", "water_district_code": "5",
                "source_type": "stream", "admin_unit": "Div 2",
                "is_fully_appropriated": False,
            })
            sources.setdefault("WS-PLT4", {
                "water_source_id": "WS-PLT4", "name": "South Platte River",
                "river_basin": "South Platte", "water_district_code": "2",
                "source_type": "stream", "admin_unit": "Div 1",
                "is_fully_appropriated": True,
            })
        # Seed a default operator/plant holder and a seeded application+decree so
        # every public tool has a legitimate target from an empty config.
        if "right_holders" not in config or not config["right_holders"]:
            config = dict(config)
            holders = config.setdefault("right_holders", {})
            holders.setdefault("RH-0001", {
                "right_holder_id": "RH-0001", "legal_name": "Mesa Irrigation District",
                "holder_type": "irrigation_district", "address": "101 Mesa Rd",
                "contact_email": "ops@mesaid.org", "is_applicant": True, "active": True,
            })
            config.setdefault("holder_seq", 1000)
        source_id = next(iter(config.get("water_sources", {})), "WS-AR2")
        if "applications" not in config or not config["applications"]:
            config = dict(config)
            apps = config.setdefault("applications", {})
            apps.setdefault("APP-2023-0001", {
                "application_id": "APP-2023-0001",
                "right_holder_id": "RH-0001",
                "water_source_id": source_id,
                "case_number": "23CW1000",
                "water_division": "5",
                "application_date": "2023-02-14",
                "priority_date": "2023-02-14",
                "requested_amount_cfs": 2.5,
                "requested_amount_af": 350.0,
                "use_type": "irrigation",
                "purpose_of_use": "Irrigate 40 acres of hay.",
                "points_of_diversion": [
                    {"point_id": "POD-1", "application_id": "APP-2023-0001",
                     "structure_type": "headgate", "stream_mile": 12.5,
                     "latitude": 0.0, "longitude": 0.0,
                     "structures_geographic_name": "Mesa Headgate", "well_permit_number": None}
                ],
                "places_of_use": ["Tracts 12-15, Mesa Basin"],
                "status": "under_review",
                "statement_of_opposition_ids": [],
                "diligence_interval_years": 6,
                "created_at": "2023-02-14T09:00:00Z",
                "updated_at": "2024-11-01T09:00:00Z",
            })
            config.setdefault("app_seq", 100)
        if "decrees" not in config or not config["decrees"]:
            config["decrees"] = {
                "DR-2024-00100": {
                    "decree_id": "DR-2024-00100",
                    "application_id": "APP-2023-0001",
                    "right_holder_id": "RH-0001",
                    "water_source_id": source_id,
                    "case_number": "23CW1000",
                    "amount_cfs": 2.5,
                    "amount_af": 350.0,
                    "use_type": "irrigation",
                    "decree_date": "2024-11-15",
                    "priority_date": "2023-02-14",
                    "right_type": "conditional",
                    "diligence_due_date": "2030-11-15",
                    "diligence_last_filed": None,
                    "completion_deadline": "2032-11-15",
                    "points_of_diversion": [
                        {"point_id": "POD-1", "application_id": "APP-2023-0001",
                         "structure_type": "headgate", "stream_mile": 12.5,
                         "latitude": 0.0, "longitude": 0.0,
                         "structures_geographic_name": "Mesa Headgate", "well_permit_number": None}
                    ],
                    "place_of_use": "Tracts 12-15, Mesa Basin",
                    "status": "active",
                    "is_ongoing": True,
                    "abandonment_proceeding_id": None,
                    "created_at": "2024-11-15T09:00:00Z",
                    "updated_at": "2024-11-15T09:00:00Z",
                }
            }
            config.setdefault("decree_seq", 100)
        self.config = WaterRightsDeskState(**config)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _today(self) -> str:
        # Derived from the single runtime clock; never stored separately.
        return self.config.current_time[:10]

    def _parse(self, d: str) -> date:
        if d is None:
            raise ValueError("date required")
        return date.fromisoformat(d)

    def _policy_int(self, key: str) -> int:
        return int(self.config.division_profile.policy_windows.get(key, 0))

    def _add_years(self, d: date, years: int) -> date:
        try:
            return d.replace(year=d.year + years)
        except ValueError:
            return d.replace(year=d.year + years, day=28)

    def _add_days(self, d: date, days: int) -> date:
        return d + timedelta(days=days)

    def _next_holder(self) -> str:
        n = self.config.holder_seq
        self.config.holder_seq += 1
        return f"RH-{n:04d}"

    def _next_app_id(self, year: int) -> str:
        n = self.config.app_seq
        self.config.app_seq += 1
        return f"APP-{year}-{n:04d}"

    def _next_decree(self) -> str:
        year = self._parse(self._today()).year
        n = self.config.decree_seq
        self.config.decree_seq += 1
        return f"DR-{year}-{n:05d}"

    def _next_case(self, year_prefix: int) -> str:
        seq = self.config.case_seq
        self.config.case_seq += 1
        short = str(year_prefix)
        if len(short) == 4:
            short = short[2:]
        return f"{short}CW{seq:04d}"

    def _next_petition_case(self) -> str:
        seq = self.config.petition_case_seq
        self.config.petition_case_seq += 1
        return f"25CW{seq:04d}"

    def _next_pod(self) -> str:
        n = self.config.pod_seq
        self.config.pod_seq += 1
        return f"POD-{n}"

    def _new_opposition_id(self) -> str:
        n = self.config.opposition_seq
        self.config.opposition_seq += 1
        return f"OP-{n}"

    def _new_diligence_id(self) -> str:
        n = self.config.diligence_seq
        self.config.diligence_seq += 1
        return f"DIL-{n}"

    def _new_completion_id(self) -> str:
        n = self.config.completion_seq
        self.config.completion_seq += 1
        return f"CPL-{n}"

    def _new_report_id(self) -> str:
        n = self.config.report_seq
        self.config.report_seq += 1
        return f"RPT-{n}"

    def _new_petition_id(self) -> str:
        n = self.config.petition_seq
        self.config.petition_seq += 1
        return f"CHG-{n}"

    def _new_proceeding_id(self) -> str:
        n = self.config.proceeding_seq
        self.config.proceeding_seq += 1
        return f"AB-{n}"

    def _err(self, code: str, message: str, details: Optional[dict] = None) -> dict:
        body = {"code": code, "message": message}
        if details:
            body["details"] = details
        return {"error": body}

    def _report_due_date(self, report_year: int) -> str:
        mm_dd = self.config.division_profile.policy_windows.get("report_due_day_mm_dd", "03-01")
        mm, dd = str(mm_dd).split("-")
        return f"{report_year + 1}-{mm}-{dd}"

    def _deadline_status(self, days_remaining: int) -> str:
        if days_remaining < 0:
            return "overdue"
        if days_remaining <= 30:
            return "due_soon"
        return "open"

    def _consequence(self, category: str) -> str:
        return {
            "diligence": "Failure risks lapse/dismissal of priority.",
            "completion": "Failure risks conditional right lapse.",
            "report": "Late/missed reports feed non-use evidence.",
            "notice_response": "Failure to respond may result in dismissal.",
            "nonuse_forfeiture": "Non-use supports abandonment/forfeiture ruling.",
        }.get(category, "")

    def _dl(self, deadline_id, category, subject_type, subject_id, obligation,
            basis_date, due_date, days_remaining, statute) -> dict:
        return {
            "deadline_id": deadline_id,
            "category": category,
            "subject_type": subject_type,
            "subject_id": subject_id,
            "obligation": obligation,
            "basis_date": basis_date,
            "due_date": due_date,
            "days_remaining": days_remaining,
            "status": self._deadline_status(days_remaining),
            "consequence": self._consequence(category),
            "statute": statute,
        }

    def _notice_due(self, app) -> date:
        return self._add_days(self._parse(app.application_date), self._policy_int("notice_period_days"))

    def _all_deadlines(self, today_str: Optional[str] = None) -> List[dict]:
        today = self._parse(today_str or self._today())
        rows: List[dict] = []
        notice_period = self._policy_int("notice_period_days")

        # Notice response deadlines for applications in noticed/under_opposition
        for app in self.config.applications.values():
            if app.status in ("noticed", "under_opposition"):
                notice_due = self._notice_due(app)
                days = (notice_due - today).days
                rows.append(self._dl(
                    f"DL-NR-{app.application_id}", "notice_response", "application",
                    app.application_id, "Respond to public notice", app.application_date,
                    notice_due.isoformat(), days, "CRS 37-92-302",
                ))

        # Diligence + completion for conditional decrees
        for dec in self.config.decrees.values():
            if dec.right_type == "conditional":
                if dec.diligence_due_date:
                    due = self._parse(dec.diligence_due_date)
                    days = (due - today).days
                    rows.append(self._dl(
                        f"DL-DIL-{dec.decree_id}", "diligence", "decree", dec.decree_id,
                        "File due-diligence showing by statutory interval",
                        dec.diligence_last_filed or dec.decree_date, due.isoformat(),
                        days, "CRS 37-92-301(4)",
                    ))
                if dec.completion_deadline:
                    due = self._parse(dec.completion_deadline)
                    days = (due - today).days
                    rows.append(self._dl(
                        f"DL-CPL-{dec.decree_id}", "completion", "decree", dec.decree_id,
                        "Complete construction and apply water to beneficial use",
                        dec.decree_date, due.isoformat(), days,
                        "Colo. Const. Art. XVI Sec. 5",
                    ))

        # Annual water-use reports for absolute rights
        for dec in self.config.decrees.values():
            if dec.right_type not in ("absolute", "changed"):
                continue
            reports = sorted(
                [r for r in self.config.water_use_reports.values() if r.decree_id == dec.decree_id],
                key=lambda r: r.report_year,
            )
            if reports:
                latest = reports[-1]
                due = self._parse(latest.due_date)
                days = (due - today).days
                rows.append(self._dl(
                    f"DL-RPT-{dec.decree_id}-{latest.report_year}", "report", "decree",
                    dec.decree_id, f"File annual water-use report for {latest.report_year}",
                    f"{latest.report_year}-12-31", due.isoformat(), days, "DWR reporting rule",
                ))
            else:
                # no report yet; the first report is due March 1 following decree year
                first_year = self._parse(dec.decree_date).year
                due = self._parse(self._report_due_date(first_year))
                days = (due - today).days
                rows.append(self._dl(
                    f"DL-RPT-{dec.decree_id}-{first_year}", "report", "decree", dec.decree_id,
                    f"File annual water-use report for {first_year}",
                    f"{first_year}-12-31", due.isoformat(), days, "DWR reporting rule",
                ))

        # Ruling-due for open abandonment proceedings
        for proc in self.config.abandonment_proceedings.values():
            if proc.status in ("opened", "under_review"):
                ruling_due = self._add_days(self._parse(proc.proceeding_date), 180)
                days = (ruling_due - today).days
                rows.append(self._dl(
                    f"DL-AB-{proc.proceeding_id}", "nonuse_forfeiture", "decree", proc.decree_id,
                    "Enter ruling on abandonment proceeding", proc.proceeding_date,
                    ruling_due.isoformat(), days, "CRS 37-92-402",
                ))

        return rows

    def _water_source_dict(self, src: WaterSource) -> dict:
        return {
            "water_source_id": src.water_source_id,
            "name": src.name,
            "river_basin": src.river_basin,
            "water_district_code": src.water_district_code,
            "source_type": src.source_type,
            "admin_unit": src.admin_unit,
            "is_fully_appropriated": src.is_fully_appropriated,
        }

    def _holder_dict(self, rh: RightHolder) -> dict:
        return {
            "right_holder_id": rh.right_holder_id,
            "legal_name": rh.legal_name,
            "holder_type": rh.holder_type,
            "address": rh.address,
            "contact_email": rh.contact_email,
            "is_applicant": rh.is_applicant,
            "active": rh.active,
        }

    def _app_dict(self, app: WaterRightApplication) -> dict:
        return {
            "application_id": app.application_id,
            "right_holder_id": app.right_holder_id,
            "water_source_id": app.water_source_id,
            "case_number": app.case_number,
            "water_division": app.water_division,
            "application_date": app.application_date,
            "priority_date": app.priority_date,
            "requested_amount_cfs": app.requested_amount_cfs,
            "requested_amount_af": app.requested_amount_af,
            "use_type": app.use_type,
            "purpose_of_use": app.purpose_of_use,
            "points_of_diversion": [p.model_dump() for p in app.points_of_diversion],
            "places_of_use": list(app.places_of_use),
            "status": app.status,
            "statement_of_opposition_ids": list(app.statement_of_opposition_ids),
            "diligence_interval_years": app.diligence_interval_years,
            "created_at": app.created_at,
            "updated_at": app.updated_at,
        }

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------
    @tool
    def get_division_profile(self) -> dict:
        """Read the singleton profile providing today and policy windows.

        Returns:
            The DivisionProfile with today and all policy windows.
        """
        p = self.config.division_profile
        return {
            "division_profile_id": p.division_profile_id,
            "division_number": p.division_number,
            "division_name": p.division_name,
            "division_engineer": p.division_engineer,
            "state_code": p.state_code,
            "max_cfs_preference": p.max_cfs_preference,
            "today": self._today(),
            "policy_windows": dict(p.policy_windows),
        }

    @tool
    def get_reference_data(self, table: str, limit: int = 100) -> dict:
        """Return validated enums and codes.

        Args:
            table: Reference table name: use_types, structure_types, water_districts,
                right_types, petition_types, statuses, deadline_categories.
            limit: Maximum rows returned.

        Returns:
            The requested reference table values.
        """
        tables = {
            "use_types": USE_TYPES,
            "structure_types": STRUCTURE_TYPES,
            "water_districts": WATER_DISTRICTS,
            "right_types": RIGHT_TYPES,
            "petition_types": PETITION_TYPES,
            "statuses": sorted(set(APPLICATION_STATUSES + ["active", "abandoned", "forfeited", "dismissed"])),
            "deadline_categories": DEADLINE_CATEGORIES,
        }
        if table not in tables:
            valid_tables = [
                "use_types", "structure_types", "water_districts", "right_types",
                "petition_types", "statuses", "deadline_categories",
            ]
            return self._err(
                "INVALID_TABLE",
                "Unknown table parameter. Valid tables: " + ", ".join(valid_tables) + ".",
                {"table": table},
            )
        return {"table": table, "values": tables[table][:limit]}

    @tool
    def search_water_sources(self, name_query: Optional[str] = None, river_basin: Optional[str] = None,
                             water_district: Optional[str] = None, limit: int = 50) -> dict:
        """Discover water_source_id for new applications.

        Args:
            name_query: Substring match on source name.
            river_basin: Exact river basin.
            water_district: Exact water district.
            limit: Maximum rows.

        Returns:
            Matching WaterSource records sorted by name.
        """
        results = []
        for src in self.config.water_sources.values():
            if name_query and name_query.lower() not in src.name.lower():
                continue
            if river_basin and src.river_basin != river_basin:
                continue
            if water_district and src.water_district_code != water_district:
                continue
            results.append(self._water_source_dict(src))
        results.sort(key=lambda r: r["name"])
        results = results[:limit]
        return {"data": results, "next_cursor": None, "total": len(results)}

    @tool
    def get_water_source(self, water_source_id: str) -> dict:
        """Read one water source record.

        Args:
            water_source_id: Source id.

        Returns:
            The WaterSource record.
        """
        src = self.config.water_sources.get(water_source_id)
        if src is None:
            return self._err("NOT_FOUND", "Water source not found.", {"water_source_id": water_source_id})
        return self._water_source_dict(src)

    @tool
    def list_right_holders(self, holder_type: Optional[str] = None, name_query: Optional[str] = None,
                           limit: int = 50) -> dict:
        """Discover right_holder_id for applicants and opponents.

        Args:
            holder_type: Filter by holder type.
            name_query: Substring on legal_name.
            limit: Maximum rows.

        Returns:
            Active RightHolders matching the filters.
        """
        results = []
        for rh in self.config.right_holders.values():
            if not rh.active:
                continue
            if holder_type and rh.holder_type != holder_type:
                continue
            if name_query and name_query.lower() not in rh.legal_name.lower():
                continue
            results.append(self._holder_dict(rh))
        results.sort(key=lambda r: r["right_holder_id"])
        results = results[:limit]
        return {"data": results, "next_cursor": None, "total": len(results)}

    @tool
    def get_right_holder(self, right_holder_id: str) -> dict:
        """Read a single RightHolder.

        Args:
            right_holder_id: Holder id.

        Returns:
            The RightHolder record.
        """
        rh = self.config.right_holders.get(right_holder_id)
        if rh is None:
            return self._err("NOT_FOUND", "Right holder not found.", {"right_holder_id": right_holder_id})
        return self._holder_dict(rh)

    @tool
    def create_right_holder(self, legal_name: str, holder_type: str = "entity",
                            address: Optional[str] = None, contact_email: Optional[str] = None,
                            is_applicant: bool = False) -> dict:
        """Create a RightHolder for an applicant or opponent.

        Args:
            legal_name: Legal name.
            holder_type: Validated holder type.
            address: Street address.
            contact_email: Email address.
            is_applicant: Whether this holder is the applicant.

        Returns:
            The new RightHolder record.
        """
        if not legal_name or not str(legal_name).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "legal_name", "reason": "required"})
        if holder_type not in HOLDER_TYPES:
            return self._err("VALIDATION", "Validation failed.", {"field": "holder_type", "reason": f"must be one of {HOLDER_TYPES}"})
        if not address or not str(address).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "address", "reason": "required"})
        if not contact_email or "@" not in contact_email or "." not in contact_email.split("@")[-1]:
            return self._err("VALIDATION", "Validation failed.", {"field": "contact_email", "reason": "invalid email format"})
        hid = self._next_holder()
        rh = RightHolder(
            right_holder_id=hid, legal_name=legal_name, holder_type=holder_type,
            address=address, contact_email=contact_email,
            is_applicant=is_applicant, active=True,
        )
        self.config.right_holders[hid] = rh
        return self._holder_dict(rh)

    @tool
    def file_water_right_application(self, right_holder_id: str, water_source_id: str,
                                     requested_amount_cfs: float, requested_amount_af: float,
                                     use_type: str, purpose_of_use: str, application_date: str,
                                     augmentation_source: bool = False) -> dict:
        """Open an application to appropriate water from a source.

        Args:
            right_holder_id: Applicant holder id (must exist).
            water_source_id: Source id (must exist).
            requested_amount_cfs: Requested cfs (> 0).
            requested_amount_af: Requested acre-feet (> 0).
            use_type: Validated use type.
            purpose_of_use: Purpose text.
            application_date: Filing date; becomes priority_date.
            augmentation_source: Whether the filing demonstrates a senior augmentation.

        Returns:
            application_id, case_number, priority_date, status.
        """
        rh = self.config.right_holders.get(right_holder_id)
        if rh is None or not rh.active:
            return self._err("VALIDATION", "Validation failed.", {"field": "right_holder_id", "reason": "unknown or inactive holder"})
        src = self.config.water_sources.get(water_source_id)
        if src is None:
            return self._err("VALIDATION", "Validation failed.", {"field": "water_source_id", "reason": "unknown source"})
        try:
            app_date = self._parse(application_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "application_date", "reason": "invalid or impossible date"})
        if requested_amount_cfs is None or requested_amount_cfs <= 0:
            return self._err("VALIDATION", "Validation failed.", {"field": "requested_amount_cfs", "reason": "must be > 0"})
        if requested_amount_af is None or requested_amount_af <= 0:
            return self._err("VALIDATION", "Validation failed.", {"field": "requested_amount_af", "reason": "must be > 0"})
        if use_type not in USE_TYPES:
            return self._err("VALIDATION", "Validation failed.", {"field": "use_type", "reason": f"must be one of {USE_TYPES}"})
        if not purpose_of_use or not str(purpose_of_use).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "purpose_of_use", "reason": "required"})
        if src.is_fully_appropriated and not augmentation_source:
            return self._err(
                "SOURCE_FULLY_APPROPRIATED",
                f"Water source {water_source_id} is fully appropriated; new applications require a senior augmentation plan.",
                {"water_source_id": water_source_id, "is_fully_appropriated": True,
                 "remedy": "file_water_right_application with an augmentation source"},
            )
        app_id = self._next_app_id(app_date.year)
        case_number = self._next_case(app_date.year)
        now = self.config.current_time
        app = WaterRightApplication(
            application_id=app_id, right_holder_id=right_holder_id,
            water_source_id=water_source_id, case_number=case_number,
            water_division=src.water_district_code,
            application_date=app_date.isoformat(), priority_date=app_date.isoformat(),
            requested_amount_cfs=requested_amount_cfs, requested_amount_af=requested_amount_af,
            use_type=use_type, purpose_of_use=purpose_of_use,
            status="filed", created_at=now, updated_at=now,
        )
        self.config.applications[app_id] = app
        return {
            "application_id": app_id, "case_number": case_number,
            "priority_date": app.priority_date, "status": app.status,
        }

    @tool
    def get_application(self, application_id: str) -> dict:
        """Read one application.

        Args:
            application_id: Application id.

        Returns:
            The full application record.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        return self._app_dict(app)

    @tool
    def list_applications(self, status: Optional[str] = None, water_district: Optional[str] = None,
                          use_type: Optional[str] = None, due_before: Optional[str] = None,
                          limit: int = 50) -> dict:
        """List applications with filters, sorted by priority date.

        Args:
            status: Filter by status.
            water_district: Filter by water district.
            use_type: Filter by use type.
            due_before: Return those with a notice deadline due before this date.
            limit: Maximum rows.

        Returns:
            Matching applications.
        """
        today = self._today()
        deadline_map = {}
        for row in self._all_deadlines(today):
            if row["category"] == "notice_response":
                deadline_map[row["subject_id"]] = row["due_date"]
        results = []
        for app in self.config.applications.values():
            if status and app.status != status:
                continue
            if use_type and app.use_type != use_type:
                continue
            if water_district:
                src = self.config.water_sources.get(app.water_source_id)
                if src is None or src.water_district_code != water_district:
                    continue
            if due_before:
                due = deadline_map.get(app.application_id)
                if due is None or due > due_before:
                    continue
            results.append({
                "application_id": app.application_id,
                "case_number": app.case_number,
                "water_source_id": app.water_source_id,
                "use_type": app.use_type,
                "priority_date": app.priority_date,
                "status": app.status,
            })
        results.sort(key=lambda r: r["priority_date"])
        results = results[:limit]
        return {"data": results, "next_cursor": None, "total": len(results)}

    @tool
    def set_application_details(self, application_id: str, points_of_diversion: Optional[list] = None,
                                places_of_use: Optional[list] = None) -> dict:
        """Write points of diversion and places of use onto an application.

        Args:
            application_id: Application id.
            points_of_diversion: List of PointOfDiversion dicts.
            places_of_use: List of place strings.

        Returns:
            The updated application's point/place summary.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if app.status not in ("draft", "filed"):
            return self._err("VALIDATION", "Validation failed.", {"field": "status", "reason": "details may only be set while draft or filed"})
        pods = points_of_diversion or []
        places = places_of_use or []
        new_pods = []
        for pod in pods:
            if not isinstance(pod, dict):
                return self._err("VALIDATION", "Validation failed.", {"field": "points_of_diversion", "reason": "each entry must be a dict"})
            st = pod.get("structure_type")
            if st not in STRUCTURE_TYPES:
                return self._err("VALIDATION", "Validation failed.", {"field": "structure_type", "reason": f"must be one of {STRUCTURE_TYPES}"})
            if st == "well" and not pod.get("well_permit_number"):
                return self._err("VALIDATION", "Validation failed.", {"field": "well_permit_number", "reason": "required for wells"})
            point_id = pod.get("point_id") or self._next_pod()
            new_pods.append(PointOfDiversion(
                point_id=point_id, application_id=application_id,
                structure_type=st,
                stream_mile=pod.get("stream_mile", 0.0),
                latitude=pod.get("latitude", 0.0),
                longitude=pod.get("longitude", 0.0),
                structures_geographic_name=pod.get("structures_geographic_name", ""),
                well_permit_number=pod.get("well_permit_number"),
            ))
        app.points_of_diversion = new_pods
        app.places_of_use = list(places)
        app.updated_at = self.config.current_time
        return {
            "application_id": application_id,
            "points_of_diversion": [p.model_dump() for p in new_pods],
            "places_of_use": list(app.places_of_use),
            "status": app.status,
        }

    @tool
    def publish_application_notice(self, application_id: str) -> dict:
        """Advance an application from filed to noticed.

        Args:
            application_id: Application id.

        Returns:
            The new status and notice deadline.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if app.status != "filed":
            return self._err("NOT_FILED", "Application must be filed before notice.",
                             {"application_id": application_id, "status": app.status})
        app.status = "noticed"
        app.updated_at = self.config.current_time
        # Deterministic notice deadline anchored on application_date so list_deadlines
        # derives exactly the same value on demand.
        notice_due = self._notice_due(app)
        return {
            "application_id": application_id,
            "status": "noticed",
            "notice_deadline": notice_due.isoformat(),
        }

    @tool
    def record_opposition(self, application_id: str, opponent_id: str, grounds: str, filed_date: str) -> dict:
        """Record a third party's statement of opposition.

        Args:
            application_id: Application id.
            opponent_id: Active RightHolder id.
            grounds: Grounds text.
            filed_date: Date of filing.

        Returns:
            The new Opposition record.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if app.status not in ("noticed", "under_opposition"):
            return self._err("NOT_IN_NOTICE", "Opposition requires the notice window.",
                             {"application_id": application_id, "status": app.status})
        opp_h = self.config.right_holders.get(opponent_id)
        if opp_h is None or not opp_h.active:
            return self._err("VALIDATION", "Validation failed.", {"field": "opponent_id", "reason": "unknown or inactive holder"})
        if opponent_id == app.right_holder_id:
            return self._err("VALIDATION", "Validation failed.", {"field": "opponent_id", "reason": "opponent cannot be the applicant"})
        if not grounds or not str(grounds).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "grounds", "reason": "required"})
        try:
            self._parse(filed_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "filed_date", "reason": "invalid or impossible date"})
        oid = self._new_opposition_id()
        opp = Opposition(
            opposition_id=oid, application_id=application_id, opponent_id=opponent_id,
            filed_date=filed_date, grounds=grounds, status="pending",
        )
        self.config.oppositions[oid] = opp
        if app.status == "noticed":
            app.status = "under_opposition"
        if oid not in app.statement_of_opposition_ids:
            app.statement_of_opposition_ids.append(oid)
        app.updated_at = self.config.current_time
        return {
            "opposition_id": oid, "application_id": application_id,
            "opponent_id": opponent_id, "grounds": grounds,
            "filed_date": filed_date, "status": "pending",
            "application_status": app.status,
        }

    @tool
    def resolve_opposition(self, application_id: str, opposition_id: str, resolution_note: str, outcome: str) -> dict:
        """Settle/deny an opposition.

        Args:
            application_id: Application id.
            opposition_id: Opposition id.
            resolution_note: Note of resolution.
            outcome: denied or settled.

        Returns:
            The resolved opposition and application status.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if opposition_id not in app.statement_of_opposition_ids:
            return self._err("NOT_FOUND", "Opposition not found.", {"opposition_id": opposition_id, "application_id": application_id})
        opp = self.config.oppositions.get(opposition_id)
        if opp is None:
            return self._err("NOT_FOUND", "Opposition not found.", {"opposition_id": opposition_id})
        if opp.status != "pending":
            return self._err("NOT_PENDING", "Opposition is not pending.", {"opposition_id": opposition_id, "status": opp.status})
        if outcome not in ("denied", "settled"):
            return self._err("VALIDATION", "Validation failed.", {"field": "outcome", "reason": "must be denied or settled"})
        opp.status = "resolved"
        opp.resolution_note = resolution_note or ""
        opp.resolved_date = self._today()
        pending = [oid for oid in app.statement_of_opposition_ids
                   if self.config.oppositions[oid].status == "pending"]
        if not pending and app.status == "under_opposition":
            app.status = "under_review"
        app.updated_at = self.config.current_time
        return {
            "opposition_id": opposition_id,
            "status": "resolved",
            "application_status": app.status,
            "resolution_note": opp.resolution_note,
        }

    @tool
    def close_notice_window(self, application_id: str) -> dict:
        """Close the public notice window, advancing a no-opposition noticed application.

        Once the notice period (notice_period_days from application_date) has elapsed,
        a noticed application with no pending oppositions moves to under_review so it
        can proceed to issuance.

        Args:
            application_id: Application id.

        Returns:
            The application's new status and the notice deadline.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if app.status not in ("noticed", "under_opposition"):
            return self._err(
                "NOT_IN_NOTICE",
                "Application must be noticed or under opposition to close the notice window.",
                {"application_id": application_id, "status": app.status},
            )
        pending = [oid for oid in app.statement_of_opposition_ids
                   if self.config.oppositions.get(oid) is not None and
                   self.config.oppositions[oid].status == "pending"]
        if pending:
            return self._err(
                "OPPOSITIONS_PENDING",
                "Notice window cannot close while oppositions are pending.",
                {"application_id": application_id, "pending_oppositions": pending},
            )
        notice_due = self._notice_due(app)
        if self._parse(self._today()) < notice_due:
            return self._err(
                "NOTICE_NOT_EXPIRED",
                "Notice window has not yet closed.",
                {"application_id": application_id, "notice_deadline": notice_due.isoformat()},
            )
        app.status = "under_review"
        app.updated_at = self.config.current_time
        return {
            "application_id": application_id,
            "status": "under_review",
            "notice_deadline": notice_due.isoformat(),
        }

    @tool
    def disposition_application(self, application_id: str, action: str, reason: str = "",
                                action_date: str = None) -> dict:
        """Deny, dismiss, or withdraw an application, terminating the matter.

        Args:
            application_id: Application id.
            action: denied, dismissed, or withdrawn.
            reason: Explanation recorded with the disposition.
            action_date: Date of disposition; defaults to today.

        Returns:
            The application's new terminal status.
        """
        if action_date is None:
            action_date = self._today()
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if action not in ("denied", "dismissed", "withdrawn"):
            return self._err("VALIDATION", "Validation failed.", {"field": "action", "reason": "must be denied, dismissed, or withdrawn"})
        try:
            self._parse(action_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "action_date", "reason": "invalid or impossible date"})
        terminal = {"denied", "dismissed", "withdrawn"}
        if app.status in terminal:
            return self._err(
                "ALREADY_TERMINAL", "Application is already in a terminal state.",
                {"application_id": application_id, "status": app.status},
            )
        if any(d.application_id == application_id for d in self.config.decrees.values()):
            return self._err(
                "DECREE_ISSUED",
                "A decree has been issued for this application; it cannot be disposed.",
                {"application_id": application_id},
            )
        reason = reason or ""
        if not reason.strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "reason", "reason": "required"})
        app.status = action
        app.updated_at = self.config.current_time
        return {
            "application_id": application_id,
            "status": action,
            "action_date": action_date,
            "reason": reason,
        }

    @tool
    def issue_conditional_decree(self, application_id: str, decree_date: str, diligence_interval_years: int = 6) -> dict:
        """Perfect a priority date into a conditional WaterRight.

        Args:
            application_id: Application id.
            decree_date: Issuance date.
            diligence_interval_years: Statutory interval in years; defaults to profile policy.

        Returns:
            decree_id, case_number, priority_date, right_type, diligence due date, status.
        """
        app = self.config.applications.get(application_id)
        if app is None:
            return self._err("NOT_FOUND", "Application not found.", {"application_id": application_id})
        if app.status not in ("under_review", "recommend_issuance"):
            return self._err("NOT_READY", "Application is not ready for issuance.",
                             {"application_id": application_id, "status": app.status})
        if any(d.application_id == application_id for d in self.config.decrees.values()):
            return self._err(
                "ALREADY_ISSUED", "A decree already exists for this application.",
                {"application_id": application_id},
            )
        pending = [oid for oid in app.statement_of_opposition_ids
                   if self.config.oppositions.get(oid) is not None and
                   self.config.oppositions[oid].status == "pending"]
        if pending:
            return self._err("NOT_READY", "Application is not ready for issuance; oppositions pending.",
                             {"application_id": application_id, "pending_oppositions": pending})
        if diligence_interval_years is None or diligence_interval_years < 1:
            return self._err("VALIDATION", "Validation failed.", {"field": "diligence_interval_years", "reason": "must be >= 1"})
        try:
            dec_date = self._parse(decree_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "decree_date", "reason": "invalid or impossible date"})
        if diligence_interval_years is None or diligence_interval_years <= 0:
            diligence_interval_years = self._policy_int("diligence_interval_years")
        pods = list(app.points_of_diversion)
        if not pods:
            default_pod = PointOfDiversion(
                point_id=self._next_pod(), application_id=application_id,
                structure_type="headgate", stream_mile=0.0,
            )
            app.points_of_diversion = [default_pod]
            pods = app.points_of_diversion
        place = app.places_of_use[0] if app.places_of_use else "Unspecified place of use"
        diligence_due = self._add_years(dec_date, diligence_interval_years)
        completion_grace = self._policy_int("completion_grace_years")
        completion_deadline = self._add_years(diligence_due, completion_grace)
        dec_id = self._next_decree()
        now = self.config.current_time
        dec = WaterRight(
            decree_id=dec_id, application_id=application_id,
            right_holder_id=app.right_holder_id, water_source_id=app.water_source_id,
            case_number=app.case_number, amount_cfs=app.requested_amount_cfs,
            amount_af=app.requested_amount_af, use_type=app.use_type,
            decree_date=decree_date, priority_date=app.priority_date,
            right_type="conditional", diligence_due_date=diligence_due.isoformat(),
            diligence_last_filed=None, completion_deadline=completion_deadline.isoformat(),
            points_of_diversion=pods, place_of_use=place,
            status="active", is_ongoing=True, created_at=now, updated_at=now,
        )
        self.config.decrees[dec_id] = dec
        app.status = "recommend_issuance"
        app.diligence_interval_years = diligence_interval_years
        app.updated_at = now
        return {
            "application_id": application_id,
            "decree_id": dec_id,
            "case_number": app.case_number,
            "priority_date": app.priority_date,
            "right_type": "conditional",
            "diligence_due_date": dec.diligence_due_date,
            "completion_deadline": dec.completion_deadline,
            "status": "active",
        }

    @tool
    def record_diligence_report(self, decree_id: str, filed_date: str, substantial_progress: bool,
                                progress_toward_construction: str, documents: Optional[list] = None) -> dict:
        """File evidence of diligence for a conditional right.

        Args:
            decree_id: Decree id of a conditional right.
            filed_date: Date of filing.
            substantial_progress: Whether substantial progress was shown.
            progress_toward_construction: Progress text.
            documents: Supporting documents.

        Returns:
            The diligence report result with next due date.
        """
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if dec.right_type != "conditional" or not dec.is_ongoing:
            return self._err("CONDITIONAL_REQUIRED", "Diligence applies to conditional rights only.",
                             {"decree_id": decree_id, "right_type": dec.right_type})
        try:
            filed = self._parse(filed_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "filed_date", "reason": "invalid or impossible date"})
        if not progress_toward_construction or not str(progress_toward_construction).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "progress_toward_construction", "reason": "required"})
        did = self._new_diligence_id()
        next_due = None
        interval = self._policy_int("diligence_interval_years")
        if dec.diligence_due_date:
            due = self._parse(dec.diligence_due_date)
            lapse_cutoff = self._add_years(due, interval)
            if filed > lapse_cutoff:
                # Dismissed priority: a completed negative outcome, not a refusal.
                report = DiligenceReport(
                    diligence_id=did, decree_id=decree_id, filed_date=filed_date,
                    period_ending=filed_date, substantial_progress=bool(substantial_progress),
                    progress_toward_construction=progress_toward_construction,
                    documents=list(documents) if documents else [],
                    status="found_insufficient", ruling_date=filed_date,
                    next_diligence_due=None,
                )
                self.config.diligence_reports[did] = report
                dec.right_type = "dismissed"
                dec.status = "dismissed"
                dec.is_ongoing = False
                dec.updated_at = self.config.current_time
                return {
                    "diligence_id": did, "decree_id": decree_id,
                    "status": "dismissed",
                    "next_diligence_due": None,
                    "diligence_due_date": dec.diligence_due_date,
                }
        status = "found_insufficient"
        if substantial_progress:
            status = "accepted"
            next_due = self._add_years(filed, interval)
            dec.diligence_last_filed = filed_date
            dec.diligence_due_date = next_due.isoformat()
            dec.updated_at = self.config.current_time
        report = DiligenceReport(
            diligence_id=did, decree_id=decree_id, filed_date=filed_date,
            period_ending=filed_date, substantial_progress=bool(substantial_progress),
            progress_toward_construction=progress_toward_construction,
            documents=list(documents) if documents else [],
            status=status, ruling_date=filed_date,
            next_diligence_due=next_due.isoformat() if next_due else None,
        )
        self.config.diligence_reports[did] = report
        return {
            "diligence_id": did, "decree_id": decree_id,
            "status": status,
            "next_diligence_due": report.next_diligence_due,
            "diligence_due_date": dec.diligence_due_date,
        }

    @tool
    def get_diligence_status(self, decree_id: str) -> dict:
        """Read the latest diligence state of a decree.

        Args:
            decree_id: Decree id.

        Returns:
            The decree's diligence fields.
        """
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if dec.right_type != "conditional":
            status = "not_applicable"
        else:
            if not dec.is_ongoing:
                status = "dismissed"
            elif dec.diligence_due_date and self._parse(dec.diligence_due_date) < self._parse(self._today()):
                status = "overdue"
            else:
                status = "current"
        return {
            "decree_id": decree_id,
            "diligence_last_filed": dec.diligence_last_filed,
            "diligence_due_date": dec.diligence_due_date,
            "status": status,
        }

    @tool
    def file_proof_of_completion(self, decree_id: str, filed_date: str, construction_completed_date: str,
                                 water_first_applied_date: str, evidence: str) -> dict:
        """File evidence of completion and beneficial use.

        Args:
            decree_id: Decree id.
            filed_date: Filing date.
            construction_completed_date: Date of construction completion.
            water_first_applied_date: Date of first beneficial application.
            evidence: Evidence text.

        Returns:
            The new ProofOfCompletion record.
        """
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if dec.right_type != "conditional" or not dec.is_ongoing:
            return self._err("CONDITIONAL_REQUIRED", "Proof of completion requires a conditional right.",
                             {"decree_id": decree_id, "right_type": dec.right_type})
        try:
            self._parse(filed_date)
            self._parse(construction_completed_date)
            self._parse(water_first_applied_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "date", "reason": "invalid or impossible date"})
        if not evidence or not str(evidence).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "evidence", "reason": "required"})
        cid = self._new_completion_id()
        proof = ProofOfCompletion(
            completion_id=cid, decree_id=decree_id, filed_date=filed_date,
            construction_completed_date=construction_completed_date,
            water_first_applied_date=water_first_applied_date,
            evidence=evidence, status="submitted",
        )
        self.config.completion_proofs[cid] = proof
        return {
            "completion_id": cid, "decree_id": decree_id,
            "status": "submitted", "ruling_date": None,
        }

    @tool
    def issue_absolute_decree(self, decree_id: str, decree_date: str) -> dict:
        """Verify completion and convert a conditional right to absolute.

        Args:
            decree_id: Decree id.
            decree_date: Issuance date of absolute decree.

        Returns:
            The absolute decree result.
        """
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if dec.right_type != "conditional":
            return self._err("COMPLETION_NOT_VERIFIED", "No verified proof of completion on file.",
                             {"decree_id": decree_id})
        try:
            self._parse(decree_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "decree_date", "reason": "invalid or impossible date"})
        submitted = [p for p in self.config.completion_proofs.values()
                     if p.decree_id == decree_id and p.status == "submitted"]
        if not submitted:
            return self._err("COMPLETION_NOT_VERIFIED", "No verified proof of completion on file.",
                             {"decree_id": decree_id})
        proof = max(submitted, key=lambda p: p.filed_date)
        proof.status = "verified"
        proof.ruling_date = decree_date
        proof.absolute_decree_date = decree_date
        dec.right_type = "absolute"
        dec.diligence_due_date = None
        dec.diligence_last_filed = None
        dec.completion_deadline = None
        dec.updated_at = self.config.current_time
        return {
            "decree_id": decree_id,
            "right_type": "absolute",
            "absolute_decree_date": decree_date,
            "status": "active",
            "diligence_due_date": None,
        }

    @tool
    def record_water_use_report(self, decree_id: str, report_year: int, diversion_amount_af: float,
                                consumptive_use_amount_af: float, use_type: str, diversion_days: int,
                                filed_date: str) -> dict:
        """File an annual diversion/use report for an absolute right.

        Args:
            decree_id: Decree id.
            report_year: Calendar year.
            diversion_amount_af: Volume diverted in af.
            consumptive_use_amount_af: Consumptive use in af.
            use_type: Validated use type.
            diversion_days: Days of diversion.
            filed_date: Filing date.

        Returns:
            The new report with due date and status.
        """
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if dec.right_type not in ("absolute", "changed") or not dec.is_ongoing:
            return self._err("ABSOLUTE_REQUIRED", "Use reports require an absolute right.",
                             {"decree_id": decree_id, "right_type": dec.right_type})
        try:
            self._parse(filed_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "filed_date", "reason": "invalid or impossible date"})
        if report_year is None or report_year < 1900:
            return self._err("VALIDATION", "Validation failed.", {"field": "report_year", "reason": "must be a calendar year"})
        if diversion_amount_af is None or diversion_amount_af < 0:
            return self._err("VALIDATION", "Validation failed.", {"field": "diversion_amount_af", "reason": "must be >= 0"})
        if consumptive_use_amount_af is None or consumptive_use_amount_af < 0:
            return self._err("VALIDATION", "Validation failed.", {"field": "consumptive_use_amount_af", "reason": "must be >= 0"})
        if use_type not in USE_TYPES:
            return self._err("VALIDATION", "Validation failed.", {"field": "use_type", "reason": f"must be one of {USE_TYPES}"})
        if diversion_days is None or diversion_days < 0:
            return self._err("VALIDATION", "Validation failed.", {"field": "diversion_days", "reason": "must be >= 0"})
        due = self._report_due_date(report_year)
        status = "filed" if filed_date <= due else "late"
        rid = self._new_report_id()
        report = WaterUseReport(
            report_id=rid, decree_id=decree_id, report_year=report_year,
            diversion_amount_af=diversion_amount_af, consumptive_use_amount_af=consumptive_use_amount_af,
            use_type=use_type, diversion_days=diversion_days,
            due_date=due, status=status, filed_date=filed_date,
        )
        self.config.water_use_reports[rid] = report
        return {
            "report_id": rid, "decree_id": decree_id, "report_year": report_year,
            "due_date": due, "filed_date": filed_date, "status": status,
        }

    @tool
    def list_water_use_reports(self, decree_id: str, report_year: Optional[int] = None, limit: int = 50) -> dict:
        """Read the annual reports of a decree.

        Args:
            decree_id: Decree id.
            report_year: Filter by year.
            limit: Maximum rows.

        Returns:
            Matching reports sorted descending by year.
        """
        results = []
        for r in self.config.water_use_reports.values():
            if r.decree_id != decree_id:
                continue
            if report_year is not None and r.report_year != report_year:
                continue
            results.append(r.model_dump())
        results.sort(key=lambda r: r["report_year"], reverse=True)
        results = results[:limit]
        return {"data": results, "next_cursor": None, "total": len(results)}

    @tool
    def file_change_petition(self, decree_id: str, petition_type: str,
                             old_diversion_point_id: Optional[str] = None, new_diversion_point_id: Optional[str] = None,
                             old_use_type: Optional[str] = None, new_use_type: Optional[str] = None,
                             old_place_of_use: Optional[str] = None, new_place_of_use: Optional[str] = None,
                             filed_date: str = None) -> dict:
        """Open a change/conversion petition preserving priority.

        Args:
            decree_id: Decree id.
            petition_type: Validated petition type.
            old_diversion_point_id: Existing point.
            new_diversion_point_id: New point.
            old_use_type: Existing use.
            new_use_type: Requested use.
            old_place_of_use: Existing place.
            new_place_of_use: Requested place.
            filed_date: Filing date.

        Returns:
            The new petition.
        """
        if filed_date is None:
            return self._err("VALIDATION", "Validation failed.", {"field": "filed_date", "reason": "required"})
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if not dec.is_ongoing:
            return self._err("VALIDATION", "Validation failed.", {"field": "decree_id", "reason": "right is not in good standing"})
        if petition_type not in PETITION_TYPES:
            return self._err("VALIDATION", "Validation failed.", {"field": "petition_type", "reason": f"must be one of {PETITION_TYPES}"})
        try:
            self._parse(filed_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "filed_date", "reason": "invalid or impossible date"})
        if dec.right_type == "conditional":
            if dec.diligence_due_date and self._parse(dec.diligence_due_date) < self._parse(self._today()):
                return self._err(
                    "CONDITIONAL_DILIGENCE_PENDING",
                    "Conditional right in default cannot be changed.",
                    {"decree_id": decree_id, "diligence_due_date": dec.diligence_due_date},
                )
        if dec.right_type not in ("conditional", "absolute", "changed"):
            return self._err("VALIDATION", "Validation failed.", {"field": "decree_id", "reason": "right cannot be changed"})
        if old_place_of_use is not None and old_place_of_use != dec.place_of_use:
            return self._err("VALIDATION", "Validation failed.", {"field": "old_place_of_use", "reason": "does not match the right's current place of use"})
        if old_use_type is not None and old_use_type != dec.use_type:
            return self._err("VALIDATION", "Validation failed.", {"field": "old_use_type", "reason": "does not match the right's current use type"})
        if old_diversion_point_id is not None:
            point_ids = {p.point_id for p in dec.points_of_diversion}
            if old_diversion_point_id not in point_ids:
                return self._err("VALIDATION", "Validation failed.", {"field": "old_diversion_point_id", "reason": "does not exist on the right"})
        if new_use_type is not None and new_use_type not in USE_TYPES:
            return self._err("VALIDATION", "Validation failed.", {"field": "new_use_type", "reason": f"must be one of {USE_TYPES}"})
        pid = self._new_petition_id()
        case = self._next_petition_case()
        petition = ChangePetition(
            petition_id=pid, decree_id=decree_id, case_number=case,
            petition_type=petition_type,
            old_diversion_point_id=old_diversion_point_id,
            new_diversion_point_id=new_diversion_point_id,
            old_use_type=old_use_type, new_use_type=new_use_type,
            old_place_of_use=old_place_of_use, new_place_of_use=new_place_of_use,
            filed_date=filed_date, status="filed", priority_preserved=True,
        )
        self.config.change_petitions[pid] = petition
        return {
            "petition_id": pid, "decree_id": decree_id, "case_number": case,
            "petition_type": petition_type, "filed_date": filed_date,
            "status": "filed", "priority_preserved": True,
        }

    @tool
    def record_change_adjudication(self, petition_id: str, outcome: str, decree_amended_date: str) -> dict:
        """Enter the change decree, amending the right while preserving priority.

        Args:
            petition_id: Petition id.
            outcome: decreed or denied.
            decree_amended_date: Date of adjudication.

        Returns:
            The adjudication result.
        """
        petition = self.config.change_petitions.get(petition_id)
        if petition is None:
            return self._err("NOT_FOUND", "Petition not found.", {"petition_id": petition_id})
        if petition.status != "filed":
            return self._err("NOT_FILED", "Petition must be filed before adjudication.",
                             {"petition_id": petition_id, "status": petition.status})
        if outcome not in ("decreed", "denied"):
            return self._err("VALIDATION", "Validation failed.", {"field": "outcome", "reason": "must be decreed or denied"})
        try:
            self._parse(decree_amended_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "decree_amended_date", "reason": "invalid or impossible date"})
        dec = self.config.decrees.get(petition.decree_id)
        if outcome == "decreed":
            petition.status = "decreed"
            petition.decree_amended_date = decree_amended_date
            petition.priority_preserved = True
            if dec is not None:
                if petition.new_use_type:
                    dec.use_type = petition.new_use_type
                if petition.new_place_of_use:
                    dec.place_of_use = petition.new_place_of_use
                if petition.new_diversion_point_id:
                    existing = {p.point_id for p in dec.points_of_diversion}
                    if petition.new_diversion_point_id not in existing:
                        dec.points_of_diversion.append(PointOfDiversion(
                            point_id=petition.new_diversion_point_id,
                            application_id=dec.application_id,
                            structure_type="headgate",
                        ))
                dec.right_type = "changed"
                dec.updated_at = self.config.current_time
            return {
                "petition_id": petition_id, "status": "decreed",
                "decree_amended_date": decree_amended_date,
                "decree_id": petition.decree_id,
                "right_type": dec.right_type if dec else None,
                "priority_preserved": True,
                "new_use_type": petition.new_use_type,
            }
        else:
            petition.status = "denied"
            petition.priority_preserved = False
            return {
                "petition_id": petition_id, "status": "denied",
                "decree_amended_date": None,
                "decree_id": petition.decree_id,
                "right_type": dec.right_type if dec else None,
                "priority_preserved": False,
                "new_use_type": None,
            }

    @tool
    def commence_abandonment_proceeding(self, decree_id: str, proceeding_date: str, evidence: str) -> dict:
        """Open a non-use proceeding against an absolute right.

        Args:
            decree_id: Decree id.
            proceeding_date: Date the proceeding is opened.
            evidence: Evidence of non-use.

        Returns:
            The new proceeding and ruling due date.
        """
        dec = self.config.decrees.get(decree_id)
        if dec is None:
            return self._err("NOT_FOUND", "Decree not found.", {"decree_id": decree_id})
        if dec.right_type not in ("absolute", "changed") or not dec.is_ongoing:
            return self._err("NOT_ABSOLUTE", "Abandonment requires an absolute right.",
                             {"decree_id": decree_id, "right_type": dec.right_type})
        try:
            pdate = self._parse(proceeding_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "proceeding_date", "reason": "invalid or impossible date"})
        if not evidence or not str(evidence).strip():
            return self._err("VALIDATION", "Validation failed.", {"field": "evidence", "reason": "required"})
        window = self._policy_int("nonuse_forfeiture_years")
        reports = [r for r in self.config.water_use_reports.values() if r.decree_id == decree_id]
        reports.sort(key=lambda r: r.report_year)
        cutoff = self._add_years(pdate, -window)
        recent = None
        for r in reports:
            use_date = self._parse(f"{r.report_year}-12-31")
            if use_date >= cutoff:
                recent = r
                break
        if recent is not None:
            return self._err(
                "USE_RECENT", "Use reported within the non-use window.",
                {"decree_id": decree_id, "last_use_date": f"{recent.report_year}-12-31"},
            )
        if reports:
            basis = f"{reports[-1].report_year}-12-31"
        else:
            basis = dec.decree_date
        pid = self._new_proceeding_id()
        proc = AbandonmentProceeding(
            proceeding_id=pid, decree_id=decree_id, basis_date=basis,
            non_use_years_trigger=window, proceeding_date=proceeding_date,
            evidence=evidence, status="opened",
        )
        self.config.abandonment_proceedings[pid] = proc
        dec.abandonment_proceeding_id = pid
        dec.updated_at = self.config.current_time
        ruling_due = self._add_days(pdate, 180)
        return {
            "proceeding_id": pid, "decree_id": decree_id, "basis_date": basis,
            "non_use_years_trigger": window, "proceeding_date": proceeding_date,
            "status": "opened", "ruling_due_date": ruling_due.isoformat(),
        }

    @tool
    def record_abandonment_ruling(self, proceeding_id: str, ruling: str, effective_date: str,
                                  reinstatement_note: Optional[str] = None) -> dict:
        """Record the ruling and, on abandonment/forfeiture, close the right.

        Args:
            proceeding_id: Proceeding id.
            ruling: abandoned, forfeited, not_abandoned.
            effective_date: Effective date.
            reinstatement_note: Note when not_abandoned.

        Returns:
            The ruling result.
        """
        proc = self.config.abandonment_proceedings.get(proceeding_id)
        if proc is None:
            return self._err("NOT_FOUND", "Proceeding not found.", {"proceeding_id": proceeding_id})
        if proc.status != "opened":
            return self._err("NOT_OPEN", "Proceeding is not open.",
                             {"proceeding_id": proceeding_id, "status": proc.status})
        if ruling not in PROCEEDING_RULINGS:
            return self._err("VALIDATION", "Validation failed.", {"field": "ruling", "reason": f"must be one of {PROCEEDING_RULINGS}"})
        try:
            self._parse(effective_date)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "effective_date", "reason": "invalid or impossible date"})
        proc.status = "ruling_issued"
        proc.ruling = ruling
        proc.effective_date = effective_date
        dec = self.config.decrees.get(proc.decree_id)
        decree_status = dec.status if dec else None
        if ruling in ("abandoned", "forfeited"):
            proc.reinstatement_note = None
            if dec is not None:
                dec.right_type = ruling
                dec.status = ruling
                dec.is_ongoing = False
                dec.updated_at = self.config.current_time
                decree_status = dec.status
        else:
            proc.reinstatement_note = reinstatement_note or "Right remains active"
            if dec is not None:
                dec.is_ongoing = True
                dec.updated_at = self.config.current_time
                decree_status = dec.status
        return {
            "proceeding_id": proceeding_id, "status": "ruling_issued",
            "ruling": ruling, "effective_date": effective_date,
            "decree_id": proc.decree_id, "decree_status": decree_status,
            "is_ongoing": dec.is_ongoing if dec else None,
        }

    @tool
    def list_deadlines(self, category: Optional[str] = None, subject_id: Optional[str] = None,
                       horizon_days: Optional[int] = None, include_overdue: bool = True) -> dict:
        """Return the derived dated obligations computed against today.

        Args:
            category: Filter by deadline category.
            subject_id: Filter by subject id.
            horizon_days: Only include deadlines due within this many days.
            include_overdue: Include overdue deadlines.

        Returns:
            The derived deadline rows.
        """
        today = self._today()
        rows = self._all_deadlines(today)
        results = []
        for row in rows:
            if category and row["category"] != category:
                continue
            if subject_id and row["subject_id"] != subject_id:
                continue
            if not include_overdue and row["days_remaining"] < 0:
                continue
            if horizon_days is not None:
                if row["days_remaining"] > horizon_days:
                    continue
                if row["days_remaining"] < 0 and not include_overdue:
                    continue
            results.append(row)
        return {"data": results, "next_cursor": None, "total": len(results)}

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, subject_id: Optional[str] = None) -> dict:
        """Run an audit sweep returning violations and warnings.

        Args:
            as_of_date: Date to compute as-of; defaults to today.
            subject_id: Subject id, or all subjects if omitted.

        Returns:
            The violations and warnings.
        """
        as_of = as_of_date or self._today()
        try:
            as_d = self._parse(as_of)
        except (ValueError, TypeError):
            return self._err("VALIDATION", "Validation failed.", {"field": "as_of_date", "reason": "invalid or impossible date"})
        violations = []
        warnings = []

        def in_scope(sid: str, app_id: str = None) -> bool:
            if subject_id is None:
                return True
            if sid == subject_id:
                return True
            if app_id and app_id == subject_id:
                return True
            return False

        for dec in self.config.decrees.values():
            if not in_scope(dec.decree_id, dec.application_id):
                continue
            if dec.right_type == "conditional" and dec.diligence_due_date:
                due = self._parse(dec.diligence_due_date)
                days = (due - as_d).days
                if days < 0:
                    violations.append({
                        "subject_id": dec.decree_id, "category": "diligence",
                        "severity": "violation",
                        "message": f"Diligence report overdue as of {due.isoformat()}.",
                        "citation": "CRS 37-92-301(4)",
                        "remedy": "record_diligence_report",
                    })
                elif days <= 30:
                    warnings.append({
                        "subject_id": dec.decree_id, "category": "diligence",
                        "severity": "warning",
                        "message": f"Diligence due in {days} days.",
                        "citation": "CRS 37-92-301(4)",
                        "remedy": "record_diligence_report",
                    })
            if dec.right_type == "conditional" and dec.completion_deadline:
                due = self._parse(dec.completion_deadline)
                if due < as_d:
                    violations.append({
                        "subject_id": dec.decree_id, "category": "completion",
                        "severity": "violation",
                        "message": f"Completion deadline {due.isoformat()} passed.",
                        "citation": "Colo. Const. Art. XVI Sec. 5",
                        "remedy": "file_proof_of_completion",
                    })
            if dec.right_type in ("absolute", "changed"):
                reports = [r for r in self.config.water_use_reports.values() if r.decree_id == dec.decree_id]
                latest_use = None
                if reports:
                    latest = max(reports, key=lambda r: r.report_year)
                    due = self._parse(latest.due_date)
                    if due < as_d and latest.status == "late":
                        violations.append({
                            "subject_id": dec.decree_id, "category": "report",
                            "severity": "violation",
                            "message": f"Annual water-use report for {latest.report_year} is overdue.",
                            "citation": "DWR reporting rule",
                            "remedy": "record_water_use_report",
                        })
                if reports:
                    latest_use = self._parse(f"{max(r.report_year for r in reports)}-12-31")
                else:
                    latest_use = self._parse(dec.decree_date)
                cutoff = self._add_years(as_d, -self._policy_int("nonuse_forfeiture_years"))
                if latest_use is not None and latest_use < cutoff:
                    warnings.append({
                        "subject_id": dec.decree_id, "category": "nonuse_forfeiture",
                        "severity": "warning",
                        "message": "No reported use within the non-use window; abandonment proceeding may be warranted.",
                        "citation": "CRS 37-92-402",
                        "remedy": "commence_abandonment_proceeding",
                    })

        for app in self.config.applications.values():
            if not in_scope(app.application_id):
                continue
            if app.status in ("noticed", "under_opposition"):
                notice_due = self._add_days(self._parse(app.application_date), self._policy_int("notice_period_days"))
                if notice_due < as_d:
                    warnings.append({
                        "subject_id": app.application_id, "category": "notice_response",
                        "severity": "warning",
                        "message": "Notice response window has closed without resolution.",
                        "citation": "CRS 37-92-302",
                        "remedy": "close_notice_window",
                    })

        for petition in self.config.change_petitions.values():
            if not in_scope(petition.petition_id, petition.decree_id):
                continue
            if petition.status == "filed":
                filed = self._parse(petition.filed_date)
                if self._add_years(filed, 1) < as_d:
                    violations.append({
                        "subject_id": petition.petition_id, "category": "petition",
                        "severity": "violation",
                        "message": "Change petition pending beyond one year.",
                        "citation": "CRS 37-92-302",
                        "remedy": "record_change_adjudication",
                    })

        violations.sort(key=lambda v: v["subject_id"])
        warnings.sort(key=lambda v: v["subject_id"])
        return {"as_of_date": as_of, "violations": violations, "warnings": warnings}


TOOL_CLASS = WaterRightsDesk