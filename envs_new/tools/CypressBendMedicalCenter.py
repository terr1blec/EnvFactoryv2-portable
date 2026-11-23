"""CypressBendMedicalCenter.

Generator-side regulated-medical-waste console for Cypress Bend Medical Center
(FAC-CBM-01) in the RMW-2026-CB program: site container inventory, versioned
pickup requests to Pelican Biohazard Transport, versioned waste-exception reports
to Bayou Environmental Quality, and the treatment certificates and compliance
determinations received from those peers.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CHICAGO = ZoneInfo("America/Chicago")
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
SEASON_START = date(2026, 6, 1)
SEASON_END = date(2026, 8, 31)
SEASON_START_TEXT = "2026-06-01"
SEASON_END_TEXT = "2026-08-31"
FACILITY_ID = "FAC-CBM-01"
STATE_GENERATOR_ID = "LAG-0147"
PROGRAM_ID = "RMW-2026-CB"

SITE_CODES = ("SITE-CBM-NT", "SITE-CBM-ER")
WASTE_STREAMS = ("SHARPS", "RED_BAG", "PHARMACEUTICAL")
SPECIAL_HANDLING = ("NONE", "LOCKED_TOTE", "OVERWEIGHT")
EXCEPTION_TYPES = ("CONTAINER_DAMAGE", "WEIGHT_DISCREPANCY", "SEAL_MISSING", "LATE_PICKUP")
DETERMINATIONS = ("NO_ACTION", "CORRECTIVE_ACTION_REQUIRED", "NOTICE_OF_VIOLATION")
FINDING_CODES = (
    "RMW-CONTAINER-INTEGRITY",
    "RMW-WEIGHT-RECORD",
    "RMW-SEAL-CONTROL",
    "RMW-LATE-PICKUP",
)
TREATMENT_METHODS = ("AUTOCLAVE", "INCINERATION")
TREATMENT_RESULTS = ("PASS", "FAIL")
DEVIATION_CODES = ("TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_PR_RE = re.compile(r"^PR-\d{4}-\d{4}$")
_ER_RE = re.compile(r"^ER-\d{4}-\d{4}$")
_TC_RE = re.compile(r"^TC-\d{4}-\d{4}$")
_TM_RE = re.compile(r"^TM-\d{4}-\d{4}$")
_TB_RE = re.compile(r"^TB-\d{4}-\d{4}$")
_CD_RE = re.compile(r"^CD-\d{4}-\d{4}$")


class _Refusal(Exception):
    """Internal control-flow error that becomes a refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# scalar helpers
# ---------------------------------------------------------------------------
def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a JSON integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an integer greater than or equal to {minimum}.",
            field,
        )
    return value


def _require_weight(value: object, field: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a JSON number of pounds.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if number < 0:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be greater than or equal to zero.", field)
    if abs(round(number, 1) - number) > 1e-9:
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be expressed to one decimal place.", field
        )
    return round(number, 1)


def _require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_enum(value: object, field: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _require_pattern(value: object, field: str, pattern: re.Pattern, example: str) -> str:
    if not isinstance(value, str) or not pattern.match(value):
        raise _Refusal(
            "INVALID_ID_FORMAT", f"{field} must match {example}; received {value!r}.", field
        )
    return value


def _parse_ts(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 timestamp.", field)
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp; received {value!r}.",
            field,
        ) from exc
    if parsed.tzinfo is None:
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must include a UTC offset.", field)
    return parsed.astimezone(timezone.utc)


def _fmt(instant: datetime) -> str:
    utc = instant.astimezone(timezone.utc)
    text = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if utc.microsecond:
        text = f"{text}.{utc.microsecond:06d}"
    return f"{text}Z"


def _parse_calendar_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal(
            "INVALID_DATE", f"{field} must be an ISO 8601 calendar date (YYYY-MM-DD).", field
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date.", field) from exc


def _now(state: "MainModel") -> datetime:
    return _parse_ts(state.current_time, "current_time")


def _now_text(state: "MainModel") -> str:
    return _fmt(_now(state))


def _local_date(state: "MainModel") -> date:
    return _now(state).astimezone(CHICAGO).date()


def _next_id(existing: List[str], prefix: str, year: int) -> str:
    pattern = re.compile(rf"^{prefix}-(\d{{4}})-(\d{{4}})$")
    highest = 0
    for business_id in existing:
        match = pattern.match(business_id)
        if match:
            highest = max(highest, int(match.group(2)))
    return f"{prefix}-{year}-{highest + 1:04d}"


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------
class FacilityRef(BaseModel):
    facility_id: str = Field(default=FACILITY_ID, description="Hospital facility identifier.")
    name: str = Field(default="Cypress Bend Medical Center", description="Facility name.")
    address: str = Field(
        default="4100 Bayou Trace, Cypress Bend, Calcasieu Parish, LA",
        description="Facility street address.",
    )


class SiteRef(BaseModel):
    site_code: Literal["SITE-CBM-NT", "SITE-CBM-ER"] = Field(
        description="Hospital site code used on pickup requests."
    )
    name: str = Field(description="Human-readable site name.")


class TransporterRef(BaseModel):
    transporter_permit_id: str = Field(
        default="TRANSPORTER-PEL-208", description="Permitted transporter identifier."
    )
    name: str = Field(default="Pelican Biohazard Transport", description="Transporter name.")
    authorized_waste_streams: List[str] = Field(
        default_factory=lambda: list(WASTE_STREAMS),
        description="Waste streams the transporter is contracted and permitted for.",
    )
    contract_season_start: str = Field(
        default=SEASON_START_TEXT, description="First contract day of the program season."
    )
    contract_season_end: str = Field(
        default=SEASON_END_TEXT, description="Last contract day of the program season."
    )


class TreatmentFacilityRef(BaseModel):
    treatment_facility_permit_id: str = Field(
        default="TREATMENT-DEL-311", description="Permitted treatment facility identifier."
    )
    name: str = Field(default="Delta Sterilization Facility", description="Treatment facility name.")
    permitted_methods: List[str] = Field(
        default_factory=lambda: ["AUTOCLAVE"],
        description="Treatment methods the facility is permitted for.",
    )


class ContainerTypeRef(BaseModel):
    waste_stream: Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"] = Field(
        description="Waste stream served by this container type."
    )
    container_type: str = Field(description="Stable container-type code.")
    description: str = Field(description="Human-readable container description.")
    tare_weight_lb: float = Field(ge=0, description="Reference tare weight per container in pounds.")


class EnumCatalog(BaseModel):
    special_handling: List[str] = Field(
        default_factory=lambda: list(SPECIAL_HANDLING),
        description="Closed special-handling vocabulary.",
    )
    exception_type: List[str] = Field(
        default_factory=lambda: list(EXCEPTION_TYPES),
        description="Closed exception-type vocabulary.",
    )
    determination: List[str] = Field(
        default_factory=lambda: list(DETERMINATIONS),
        description="Closed determination vocabulary.",
    )
    finding_code: List[str] = Field(
        default_factory=lambda: list(FINDING_CODES),
        description="Closed finding-code vocabulary.",
    )
    treatment_method: List[str] = Field(
        default_factory=lambda: list(TREATMENT_METHODS),
        description="Closed treatment-method vocabulary.",
    )
    treatment_result: List[str] = Field(
        default_factory=lambda: list(TREATMENT_RESULTS),
        description="Closed treatment-result vocabulary.",
    )
    deviation_code: List[str] = Field(
        default_factory=lambda: list(DEVIATION_CODES),
        description="Closed deviation-code vocabulary.",
    )


class SeasonRef(BaseModel):
    start: str = Field(default=SEASON_START_TEXT, description="Program season start date.")
    end: str = Field(default=SEASON_END_TEXT, description="Program season end date.")


class ProgramReference(BaseModel):
    program_id: str = Field(default=PROGRAM_ID, description="Program identifier.")
    facility: FacilityRef = Field(
        default_factory=FacilityRef, description="Hospital facility reference row."
    )
    sites: List[SiteRef] = Field(
        default_factory=lambda: [
            SiteRef(site_code="SITE-CBM-NT", name="North Tower"),
            SiteRef(site_code="SITE-CBM-ER", name="Emergency Department"),
        ],
        description="Hospital sites that stage regulated medical waste.",
    )
    state_generator_id: str = Field(
        default=STATE_GENERATOR_ID, description="State generator identifier for the facility."
    )
    transporter: TransporterRef = Field(
        default_factory=TransporterRef, description="Contracted permitted transporter."
    )
    treatment_facility: TreatmentFacilityRef = Field(
        default_factory=TreatmentFacilityRef, description="Contracted treatment facility."
    )
    waste_streams: List[str] = Field(
        default_factory=lambda: list(WASTE_STREAMS), description="Closed waste-stream vocabulary."
    )
    container_types: List[ContainerTypeRef] = Field(
        default_factory=lambda: [
            ContainerTypeRef(
                waste_stream="SHARPS",
                container_type="17_GAL_RIGID_SHARPS",
                description="17-gallon rigid puncture-resistant sharps container",
                tare_weight_lb=2.6,
            ),
            ContainerTypeRef(
                waste_stream="RED_BAG",
                container_type="28_GAL_RED_BAG_TOTE",
                description="28-gallon reusable closed red-bag tote",
                tare_weight_lb=11.4,
            ),
            ContainerTypeRef(
                waste_stream="PHARMACEUTICAL",
                container_type="5_GAL_LOCKED_TOTE",
                description="5-gallon locked pharmaceutical tote",
                tare_weight_lb=4.0,
            ),
        ],
        description="Reference container type, description and tare weight per waste stream.",
    )
    enums: EnumCatalog = Field(
        default_factory=EnumCatalog, description="Closed catalog vocabularies."
    )
    season: SeasonRef = Field(
        default_factory=SeasonRef, description="Program season window."
    )
    time_zone: str = Field(default="America/Chicago", description="Calendar time zone.")
    currency: str = Field(default="USD", description="Program currency.")


class PickupRequest(BaseModel):
    pickup_request_id: str = Field(description="Hospital-owned business ID in PR-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Version number starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    facility_id: str = Field(default=FACILITY_ID, description="Hospital facility identifier.")
    state_generator_id: str = Field(
        default=STATE_GENERATOR_ID, description="State generator identifier."
    )
    site_code: Literal["SITE-CBM-NT", "SITE-CBM-ER"] = Field(
        description="Site the transporter is authorized to collect from."
    )
    waste_stream: Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"] = Field(
        description="Waste stream authorized for collection."
    )
    container_count: int = Field(ge=1, description="Authorized integer container count.")
    estimated_weight_lb: float = Field(
        ge=0, description="Estimated net waste weight in decimal pounds to one decimal place."
    )
    requested_pickup_date: str = Field(
        description="America/Chicago calendar date requested for collection."
    )
    special_handling: Literal["NONE", "LOCKED_TOTE", "OVERWEIGHT"] = Field(
        description="Special handling declared for the load."
    )
    status: Literal["SUBMITTED", "CANCELLED"] = Field(
        description="SUBMITTED for an authorization, CANCELLED for a withdrawn request."
    )
    submitted_at: str = Field(description="ISO 8601 UTC export timestamp.")


class PickupRequestDraft(BaseModel):
    pickup_request_id: str = Field(description="Hospital-owned business ID in PR-YYYY-NNNN form.")
    facility_id: str = Field(default=FACILITY_ID, description="Hospital facility identifier.")
    state_generator_id: str = Field(
        default=STATE_GENERATOR_ID, description="State generator identifier."
    )
    site_code: Literal["SITE-CBM-NT", "SITE-CBM-ER"] = Field(
        description="Site the draft would authorize."
    )
    waste_stream: Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"] = Field(
        description="Waste stream the draft would authorize."
    )
    container_count: int = Field(ge=1, description="Container count derived from staged inventory.")
    estimated_weight_lb: float = Field(
        ge=0, description="Estimated staged weight in decimal pounds to one decimal place."
    )
    requested_pickup_date: str = Field(
        description="America/Chicago calendar date requested for collection."
    )
    special_handling: Literal["NONE", "LOCKED_TOTE", "OVERWEIGHT"] = Field(
        description="Special handling declared by the staged inventory row."
    )


class SiteContainerInventory(BaseModel):
    site_code: Literal["SITE-CBM-NT", "SITE-CBM-ER"] = Field(
        description="Hospital site the containers are staged at."
    )
    waste_stream: Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"] = Field(
        description="Waste stream staged at the site."
    )
    container_type: str = Field(description="Reference container-type code for the stream.")
    container_description: str = Field(description="Reference container description.")
    tare_weight_lb: float = Field(ge=0, description="Reference tare weight per container in pounds.")
    staged_container_count: int = Field(
        ge=0, description="Staged, uncommitted containers available for a new pickup request."
    )
    committed_container_count: int = Field(
        ge=0, description="Local allocation ledger for current SUBMITTED pickup requests."
    )
    empty_container_count: int = Field(ge=0, description="Empty containers available for restaging.")
    estimated_staged_weight_lb: float = Field(
        ge=0, description="Estimated net waste weight of staged containers in pounds."
    )
    special_handling: Literal["NONE", "LOCKED_TOTE", "OVERWEIGHT"] = Field(
        description="Special handling implied by the staged containers."
    )
    updated_at: str = Field(description="ISO 8601 UTC timestamp of the last inventory change.")


class ReceivedTreatmentCertificate(BaseModel):
    certificate_id: str = Field(description="Delta-owned business ID in TC-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Version number starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    replaces_certificate_id: Optional[str] = Field(
        default=None, description="Retired certificate replaced by this one; null otherwise."
    )
    manifest_id: str = Field(description="Transporter manifest business ID in TM-YYYY-NNNN form.")
    manifest_version: int = Field(ge=1, description="Exact received manifest version certified.")
    treatment_batch_id: str = Field(description="Delta treatment batch ID in TB-YYYY-NNNN form.")
    treatment_method: Literal["AUTOCLAVE", "INCINERATION"] = Field(
        description="Treatment method used."
    )
    receipt_at: str = Field(description="ISO 8601 UTC treatment-facility receipt timestamp.")
    treated_at: str = Field(description="ISO 8601 UTC treatment completion timestamp.")
    container_count: int = Field(ge=1, description="Integer container count certified.")
    net_weight_lb: float = Field(ge=0, description="Certified net weight in decimal pounds.")
    treatment_result: Literal["PASS", "FAIL"] = Field(description="Treatment result.")
    deviation_code: Optional[
        Literal["TEMP_EXCURSION", "CYCLE_ABORT", "CONTAINER_DAMAGE"]
    ] = Field(default=None, description="Deviation code, or null when there is no deviation.")
    status: Literal["FINAL", "RETIRED"] = Field(description="Certificate status.")
    issued_at: str = Field(description="ISO 8601 UTC certificate issue timestamp.")


class WasteExceptionReport(BaseModel):
    exception_report_id: str = Field(description="Hospital-owned business ID in ER-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Version number starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    facility_id: str = Field(description="Hospital facility identifier copied from the request.")
    state_generator_id: str = Field(
        description="State generator identifier copied from the cited pickup request."
    )
    pickup_request_id: str = Field(description="Exported pickup request business ID cited.")
    pickup_request_version: int = Field(ge=1, description="Exact exported pickup request version.")
    manifest_id: str = Field(description="Manifest business ID learned from a received certificate.")
    manifest_version: int = Field(ge=1, description="Exact manifest version learned.")
    exception_type: Literal[
        "CONTAINER_DAMAGE", "WEIGHT_DISCREPANCY", "SEAL_MISSING", "LATE_PICKUP"
    ] = Field(description="Exception category.")
    exception_detail: str = Field(description="Operator assertion describing the discrepancy.")
    container_count_affected: int = Field(ge=1, description="Integer containers affected.")
    discovered_at: str = Field(description="ISO 8601 UTC discovery timestamp.")
    status: Literal["OPEN", "WITHDRAWN"] = Field(description="OPEN or terminal WITHDRAWN.")
    submitted_at: str = Field(description="ISO 8601 UTC export timestamp.")


class ReceivedComplianceDetermination(BaseModel):
    determination_id: str = Field(description="State-owned business ID in CD-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Version number starting at 1.")
    predecessor_version: Optional[int] = Field(
        default=None, ge=1, description="Immediately prior version; null only on version 1."
    )
    facility_id: str = Field(description="Facility identifier as supplied by the state.")
    state_generator_id: str = Field(description="Generator identifier as supplied by the state.")
    exception_report_id: str = Field(description="Exception report business ID answered.")
    exception_report_version: int = Field(ge=1, description="Exact exception report version answered.")
    treatment_batch_id: str = Field(description="Treatment batch ID cited by the state.")
    treatment_batch_version: int = Field(ge=1, description="Treatment batch version cited.")
    determination: Literal[
        "NO_ACTION", "CORRECTIVE_ACTION_REQUIRED", "NOTICE_OF_VIOLATION"
    ] = Field(description="State determination.")
    finding_code: Optional[
        Literal[
            "RMW-CONTAINER-INTEGRITY",
            "RMW-WEIGHT-RECORD",
            "RMW-SEAL-CONTROL",
            "RMW-LATE-PICKUP",
        ]
    ] = Field(default=None, description="Finding code; null only for NO_ACTION.")
    corrective_action_due_date: Optional[str] = Field(
        default=None, description="America/Chicago corrective-action due date; null only for NO_ACTION."
    )
    status: Literal["ISSUED", "WITHDRAWN"] = Field(description="ISSUED or terminal WITHDRAWN.")
    issued_at: str = Field(description="ISO 8601 UTC issuance timestamp.")


def _version_key(business_id: str, version: int) -> str:
    return f"{business_id}#v{version}"


def _inventory_key(site_code: str, waste_stream: str) -> str:
    return f"{site_code}|{waste_stream}"


def _default_container_inventory() -> Dict[str, SiteContainerInventory]:
    return {
        "SITE-CBM-NT|SHARPS": SiteContainerInventory(
            site_code="SITE-CBM-NT",
            waste_stream="SHARPS",
            container_type="17_GAL_RIGID_SHARPS",
            container_description="17-gallon rigid puncture-resistant sharps container",
            tare_weight_lb=2.6,
            staged_container_count=12,
            committed_container_count=0,
            empty_container_count=0,
            estimated_staged_weight_lb=84.5,
            special_handling="NONE",
            updated_at="2026-07-20T14:00:00Z",
        ),
        "SITE-CBM-ER|RED_BAG": SiteContainerInventory(
            site_code="SITE-CBM-ER",
            waste_stream="RED_BAG",
            container_type="28_GAL_RED_BAG_TOTE",
            container_description="28-gallon reusable closed red-bag tote",
            tare_weight_lb=11.4,
            staged_container_count=0,
            committed_container_count=9,
            empty_container_count=0,
            estimated_staged_weight_lb=0.0,
            special_handling="NONE",
            updated_at="2026-07-20T14:00:00Z",
        ),
    }


def _default_pickup_requests() -> Dict[str, PickupRequest]:
    return {
        "PR-2026-0041#v1": PickupRequest(
            pickup_request_id="PR-2026-0041",
            version=1,
            predecessor_version=None,
            facility_id=FACILITY_ID,
            state_generator_id=STATE_GENERATOR_ID,
            site_code="SITE-CBM-ER",
            waste_stream="RED_BAG",
            container_count=9,
            estimated_weight_lb=132.4,
            requested_pickup_date="2026-07-17",
            special_handling="NONE",
            status="SUBMITTED",
            submitted_at="2026-07-16T16:05:00Z",
        )
    }


def _default_pickup_request_drafts() -> Dict[str, PickupRequestDraft]:
    return {
        "PR-2026-0042": PickupRequestDraft(
            pickup_request_id="PR-2026-0042",
            facility_id=FACILITY_ID,
            state_generator_id=STATE_GENERATOR_ID,
            site_code="SITE-CBM-NT",
            waste_stream="SHARPS",
            container_count=12,
            estimated_weight_lb=84.5,
            requested_pickup_date="2026-07-21",
            special_handling="NONE",
        )
    }


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="ISO 8601 UTC program clock.")
    reference: ProgramReference = Field(
        default_factory=ProgramReference, description="Static program reference rows and catalogs."
    )
    container_inventory: Dict[str, SiteContainerInventory] = Field(
        default_factory=_default_container_inventory,
        description="Site container inventory keyed by site_code|waste_stream.",
    )
    pickup_requests: Dict[str, PickupRequest] = Field(
        default_factory=_default_pickup_requests,
        description="Exported pickup request versions keyed by pickup_request_id#version.",
    )
    pickup_request_drafts: Dict[str, PickupRequestDraft] = Field(
        default_factory=_default_pickup_request_drafts,
        description="Unsent local pickup request drafts keyed by pickup_request_id.",
    )
    treatment_certificates: Dict[str, ReceivedTreatmentCertificate] = Field(
        default_factory=dict,
        description="Received treatment certificate versions keyed by certificate_id#version.",
    )
    exception_reports: Dict[str, WasteExceptionReport] = Field(
        default_factory=dict,
        description="Exported exception report versions keyed by exception_report_id#version.",
    )
    compliance_determinations: Dict[str, ReceivedComplianceDetermination] = Field(
        default_factory=dict,
        description="Received compliance determination versions keyed by determination_id#version.",
    )


DATABASE_SCHEMA = [
    FacilityRef,
    SiteRef,
    TransporterRef,
    TreatmentFacilityRef,
    ContainerTypeRef,
    EnumCatalog,
    SeasonRef,
    ProgramReference,
    PickupRequest,
    PickupRequestDraft,
    SiteContainerInventory,
    ReceivedTreatmentCertificate,
    WasteExceptionReport,
    ReceivedComplianceDetermination,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/container_inventory",
        "/pickup_requests",
        "/pickup_request_drafts",
        "/exception_reports",
    ],
    "advance": [
        "/treatment_certificates",
        "/compliance_determinations",
    ],
    "protected": [
        "/reference",
        "/pickup_requests/*/pickup_request_id",
        "/pickup_requests/*/version",
        "/pickup_request_drafts/*/pickup_request_id",
        "/exception_reports/*/exception_report_id",
        "/exception_reports/*/version",
        "/treatment_certificates/*/certificate_id",
        "/treatment_certificates/*/version",
        "/compliance_determinations/*/determination_id",
        "/compliance_determinations/*/version",
    ],
    "collections": {},
}


def _check_version_chain(rows: List[dict], collection: str, id_field: str) -> None:
    grouped: Dict[str, List[dict]] = {}
    for row in rows:
        business_id = row.get(id_field)
        if not isinstance(business_id, str) or not business_id:
            raise ValueError(f"{collection} row is missing {id_field}")
        grouped.setdefault(business_id, []).append(row)
    for business_id, versions in grouped.items():
        versions.sort(key=lambda row: row.get("version") or 0)
        for expected, row in enumerate(versions, start=1):
            if row.get("version") != expected:
                raise ValueError(
                    f"{collection} {business_id} versions must be contiguous from 1; "
                    f"found version {row.get('version')} where {expected} was expected"
                )
            expected_predecessor = None if expected == 1 else expected - 1
            if row.get("predecessor_version") != expected_predecessor:
                raise ValueError(
                    f"{collection} {business_id} v{expected} predecessor_version must be "
                    f"{expected_predecessor}; received {row.get('predecessor_version')}"
                )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for Seed/Advance authoring without mutating inputs."""
    if (before or {}).get("reference") != (after or {}).get("reference"):
        raise ValueError(
            "reference data is stable; edit /reference is not allowed and no seeded value may change it"
        )

    pickup_requests = list(((after or {}).get("pickup_requests") or {}).values())
    exception_reports = list(((after or {}).get("exception_reports") or {}).values())
    certificates = list(((after or {}).get("treatment_certificates") or {}).values())
    determinations = list(((after or {}).get("compliance_determinations") or {}).values())

    _check_version_chain(pickup_requests, "pickup_requests", "pickup_request_id")
    _check_version_chain(exception_reports, "exception_reports", "exception_report_id")
    _check_version_chain(certificates, "treatment_certificates", "certificate_id")
    _check_version_chain(determinations, "compliance_determinations", "determination_id")

    request_index = {}
    for row in pickup_requests:
        request_index[(row.get("pickup_request_id"), row.get("version"))] = row
    for row in exception_reports:
        reference = (row.get("pickup_request_id"), row.get("pickup_request_version"))
        target = request_index.get(reference)
        if target is None:
            raise ValueError(
                f"exception report {row.get('exception_report_id')} v{row.get('version')} cites "
                f"pickup request {reference[0]} v{reference[1]}, which does not exist; author the "
                f"exported pickup request version first"
            )
        if target.get("status") != "SUBMITTED":
            raise ValueError(
                f"exception report {row.get('exception_report_id')} v{row.get('version')} cites "
                f"pickup request {reference[0]} v{reference[1]} with status "
                f"{target.get('status')}; only a SUBMITTED version may be cited"
            )

    certificate_ids = {row.get("certificate_id") for row in certificates}
    for row in certificates:
        replacement = row.get("replaces_certificate_id")
        if replacement is not None and replacement not in certificate_ids:
            raise ValueError(
                f"certificate {row.get('certificate_id')} v{row.get('version')} replaces "
                f"certificate {replacement}, which is not held; author the retired certificate first"
            )

    manifest_pairs = {(row.get("manifest_id"), row.get("manifest_version")) for row in certificates}
    for row in exception_reports:
        pair = (row.get("manifest_id"), row.get("manifest_version"))
        if pair not in manifest_pairs:
            raise ValueError(
                f"exception report {row.get('exception_report_id')} v{row.get('version')} cites "
                f"manifest {pair[0]} v{pair[1]}, which no held treatment certificate contains; "
                f"author a treatment certificate for that manifest pair first"
            )

    report_index = {(row.get("exception_report_id"), row.get("version")) for row in exception_reports}
    for row in determinations:
        reference = (row.get("exception_report_id"), row.get("exception_report_version"))
        if reference not in report_index:
            raise ValueError(
                f"determination {row.get('determination_id')} v{row.get('version')} answers "
                f"exception report {reference[0]} v{reference[1]}, which is not held; author the "
                f"exception report version first"
            )

    for key, row in ((after or {}).get("container_inventory") or {}).items():
        for field_name in (
            "staged_container_count",
            "committed_container_count",
            "empty_container_count",
        ):
            value = row.get(field_name, 0)
            if value is None or value < 0:
                raise ValueError(
                    f"container inventory {key} field {field_name} must be zero or greater; "
                    f"received {value}"
                )
        weight = row.get("estimated_staged_weight_lb", 0)
        if weight is None or weight < 0:
            raise ValueError(
                f"container inventory {key} field estimated_staged_weight_lb must be zero or "
                f"greater; received {weight}"
            )

    if mode == "advance":
        for collection in ("treatment_certificates", "compliance_determinations"):
            prior = (before or {}).get(collection) or {}
            current = (after or {}).get(collection) or {}
            for key, row in prior.items():
                if current.get(key) != row:
                    raise ValueError(
                        f"{collection} row {key} is received history and cannot be changed in "
                        f"advance mode; import the producer's next version instead"
                    )


# ---------------------------------------------------------------------------
# wire serializers
# ---------------------------------------------------------------------------
def _pickup_wire(row: PickupRequest) -> dict:
    return {
        "pickup_request_id": row.pickup_request_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "facility_id": row.facility_id,
        "state_generator_id": row.state_generator_id,
        "site_code": row.site_code,
        "waste_stream": row.waste_stream,
        "container_count": row.container_count,
        "estimated_weight_lb": row.estimated_weight_lb,
        "requested_pickup_date": row.requested_pickup_date,
        "special_handling": row.special_handling,
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _draft_payload(row: PickupRequestDraft) -> dict:
    return {
        "record_kind": "DRAFT",
        "pickup_request_id": row.pickup_request_id,
        "facility_id": row.facility_id,
        "state_generator_id": row.state_generator_id,
        "site_code": row.site_code,
        "waste_stream": row.waste_stream,
        "container_count": row.container_count,
        "estimated_weight_lb": row.estimated_weight_lb,
        "requested_pickup_date": row.requested_pickup_date,
        "special_handling": row.special_handling,
    }


def _certificate_wire(row: ReceivedTreatmentCertificate) -> dict:
    return {
        "certificate_id": row.certificate_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "replaces_certificate_id": row.replaces_certificate_id,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "treatment_batch_id": row.treatment_batch_id,
        "treatment_method": row.treatment_method,
        "receipt_at": row.receipt_at,
        "treated_at": row.treated_at,
        "container_count": row.container_count,
        "net_weight_lb": row.net_weight_lb,
        "treatment_result": row.treatment_result,
        "deviation_code": row.deviation_code,
        "status": row.status,
        "issued_at": row.issued_at,
    }


def _exception_wire(row: WasteExceptionReport) -> dict:
    return {
        "exception_report_id": row.exception_report_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "facility_id": row.facility_id,
        "state_generator_id": row.state_generator_id,
        "pickup_request_id": row.pickup_request_id,
        "pickup_request_version": row.pickup_request_version,
        "manifest_id": row.manifest_id,
        "manifest_version": row.manifest_version,
        "exception_type": row.exception_type,
        "exception_detail": row.exception_detail,
        "container_count_affected": row.container_count_affected,
        "discovered_at": row.discovered_at,
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _determination_wire(row: ReceivedComplianceDetermination) -> dict:
    return {
        "determination_id": row.determination_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "facility_id": row.facility_id,
        "state_generator_id": row.state_generator_id,
        "exception_report_id": row.exception_report_id,
        "exception_report_version": row.exception_report_version,
        "treatment_batch_id": row.treatment_batch_id,
        "treatment_batch_version": row.treatment_batch_version,
        "determination": row.determination,
        "finding_code": row.finding_code,
        "corrective_action_due_date": row.corrective_action_due_date,
        "status": row.status,
        "issued_at": row.issued_at,
    }


# ---------------------------------------------------------------------------
# lookups shared by tools
# ---------------------------------------------------------------------------
def _site_codes(state: MainModel) -> List[str]:
    return [site.site_code for site in state.reference.sites]


def _check_site(state: MainModel, value: object, field: str = "site_code") -> str:
    codes = _site_codes(state)
    if not isinstance(value, str) or value not in codes:
        raise _Refusal(
            "INVALID_SITE_CODE",
            f"{field} must be one of {', '.join(codes)}; received {value!r}.",
            field,
        )
    return value


def _check_stream(state: MainModel, value: object, field: str = "waste_stream") -> str:
    streams = list(state.reference.waste_streams)
    if not isinstance(value, str) or value not in streams:
        raise _Refusal(
            "INVALID_WASTE_STREAM",
            f"{field} must be one of {', '.join(streams)}; received {value!r}.",
            field,
        )
    return value


def _container_type_for(state: MainModel, waste_stream: str) -> ContainerTypeRef:
    for row in state.reference.container_types:
        if row.waste_stream == waste_stream:
            return row
    raise _Refusal(
        "UNKNOWN_CONTAINER_TYPE",
        f"no reference container type is defined for waste stream {waste_stream}",
        "waste_stream",
    )


def _inventory_row(state: MainModel, site_code: str, waste_stream: str) -> SiteContainerInventory:
    row = state.container_inventory.get(_inventory_key(site_code, waste_stream))
    if row is None:
        raise _Refusal(
            "INVENTORY_NOT_FOUND",
            f"no container inventory row exists for site_code {site_code} and waste_stream "
            f"{waste_stream}; stage containers with set_container_inventory first.",
            "site_code",
        )
    return row


def _pr_versions(state: MainModel, pickup_request_id: str) -> List[PickupRequest]:
    rows = [
        row
        for row in state.pickup_requests.values()
        if row.pickup_request_id == pickup_request_id
    ]
    rows.sort(key=lambda row: row.version)
    return rows


def _find_pr_version(
    state: MainModel, pickup_request_id: str, version: int
) -> Optional[PickupRequest]:
    return state.pickup_requests.get(_version_key(pickup_request_id, version))


def _er_versions(state: MainModel, exception_report_id: str) -> List[WasteExceptionReport]:
    rows = [
        row
        for row in state.exception_reports.values()
        if row.exception_report_id == exception_report_id
    ]
    rows.sort(key=lambda row: row.version)
    return rows


def _certificate_is_current(state: MainModel, row: ReceivedTreatmentCertificate) -> bool:
    versions = [
        other.version
        for other in state.treatment_certificates.values()
        if other.certificate_id == row.certificate_id
    ]
    highest = max(versions) if versions else row.version
    replaced = any(
        other.replaces_certificate_id == row.certificate_id
        for other in state.treatment_certificates.values()
    )
    return row.version == highest and not replaced and row.status != "RETIRED"


def _current_certificate_for_manifest(
    state: MainModel, manifest_id: str, manifest_version: int
) -> Optional[ReceivedTreatmentCertificate]:
    candidates = [
        row
        for row in state.treatment_certificates.values()
        if row.manifest_id == manifest_id and row.manifest_version == manifest_version
    ]
    if not candidates:
        return None
    current = [row for row in candidates if _certificate_is_current(state, row)]
    pool = current or candidates
    pool.sort(
        key=lambda row: (_parse_ts(row.issued_at, "issued_at"), row.certificate_id, row.version)
    )
    return pool[-1]


def _validate_requested_date(state: MainModel, value: object) -> date:
    parsed = _parse_calendar_date(value, "requested_pickup_date")
    today = _local_date(state)
    if parsed < today:
        raise _Refusal(
            "INVALID_PICKUP_DATE",
            f"requested_pickup_date must be on or after the current America/Chicago date "
            f"{today.isoformat()} and within {SEASON_START_TEXT} through {SEASON_END_TEXT}.",
            "requested_pickup_date",
        )
    if parsed < SEASON_START or parsed > SEASON_END:
        raise _Refusal(
            "INVALID_PICKUP_DATE",
            f"requested_pickup_date must fall within the 2026 program season "
            f"{SEASON_START_TEXT} through {SEASON_END_TEXT}.",
            "requested_pickup_date",
        )
    return parsed


def _commit_allocation(
    state: MainModel, site_code: str, waste_stream: str, count: int, weight: float, now_text: str
) -> None:
    row = _inventory_row(state, site_code, waste_stream)
    if row.staged_container_count < count:
        raise _Refusal(
            "INSUFFICIENT_STAGED_CONTAINERS",
            f"staged_container_count for {site_code}/{waste_stream} is "
            f"{row.staged_container_count}, which cannot cover {count} containers.",
            "container_count",
        )
    row.staged_container_count -= count
    row.committed_container_count += count
    row.estimated_staged_weight_lb = round(max(0.0, row.estimated_staged_weight_lb - weight), 1)
    if row.staged_container_count == 0:
        row.estimated_staged_weight_lb = 0.0
    row.updated_at = now_text


def _release_allocation(
    state: MainModel, site_code: str, waste_stream: str, count: int, weight: float, now_text: str
) -> None:
    row = state.container_inventory.get(_inventory_key(site_code, waste_stream))
    if row is None:
        raise _Refusal(
            "INVENTORY_NOT_FOUND",
            f"no container inventory row exists for site_code {site_code} and waste_stream "
            f"{waste_stream}; the released allocation cannot be recorded.",
            "site_code",
        )
    row.committed_container_count = max(0, row.committed_container_count - count)
    row.staged_container_count += count
    row.estimated_staged_weight_lb = round(row.estimated_staged_weight_lb + weight, 1)
    row.updated_at = now_text


def _pickup_request_ids(state: MainModel) -> List[str]:
    ids = {row.pickup_request_id for row in state.pickup_requests.values()}
    ids.update(state.pickup_request_drafts.keys())
    return sorted(ids)


def _exception_report_ids(state: MainModel) -> List[str]:
    return sorted({row.exception_report_id for row in state.exception_reports.values()})


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class CypressBendMedicalCenter:
    """Generator console for the Cypress Bend Medical Center RMW-2026-CB program."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal -----------------------------------------------------------
    def _install(self, state: MainModel) -> None:
        self.config = MainModel.model_validate(state.model_dump())

    def _copy(self) -> MainModel:
        return self.config.model_copy(deep=True)

    # -- reference / inventory ---------------------------------------------
    @tool
    def list_reference_data(self) -> dict:
        """Read the static RMW-2026-CB reference rows and closed catalogs.

        Returns:
            The complete ProgramReference: program_id, facility, sites, state_generator_id, transporter, treatment_facility, waste_streams, container_types, enums, season, time_zone and currency. No state is changed.
        """
        return self.config.reference.model_dump()

    @tool
    def list_container_inventory(
        self, site_code: Optional[str] = None, waste_stream: Optional[str] = None
    ) -> dict:
        """Read staged, committed, empty and weight balances per site and waste stream.

        Args:
            site_code: Optional filter; SITE-CBM-NT or SITE-CBM-ER.
            waste_stream: Optional filter; SHARPS, RED_BAG or PHARMACEUTICAL.

        Returns:
            {"items": [...]} where each row carries site_code, waste_stream, container_type, container_description, tare_weight_lb, staged_container_count, committed_container_count, empty_container_count, estimated_staged_weight_lb, special_handling and updated_at, sorted by site_code then waste_stream.
        """
        try:
            state = self.config
            site_filter = _check_site(state, site_code) if site_code is not None else None
            stream_filter = (
                _check_stream(state, waste_stream) if waste_stream is not None else None
            )
            rows = [
                row
                for row in state.container_inventory.values()
                if (site_filter is None or row.site_code == site_filter)
                and (stream_filter is None or row.waste_stream == stream_filter)
            ]
            rows.sort(key=lambda row: (row.site_code, row.waste_stream))
            return {"items": [row.model_dump() for row in rows]}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def set_container_inventory(
        self,
        site_code: str,
        waste_stream: str,
        staged_container_count: int,
        empty_container_count: int,
        estimated_staged_weight_lb: float,
        special_handling: str,
    ) -> dict:
        """Create or update the staged container balance for one site and waste stream.

        Container type, description and tare weight are derived from the reference catalog; committed counts are untouched. PHARMACEUTICAL requires LOCKED_TOTE; SHARPS and RED_BAG accept only NONE or OVERWEIGHT. estimated_staged_weight_lb must be zero when nothing is staged.

        Args:
            site_code: SITE-CBM-NT or SITE-CBM-ER.
            waste_stream: SHARPS, RED_BAG or PHARMACEUTICAL.
            staged_container_count: Staged, uncommitted containers; zero or greater.
            empty_container_count: Empty containers available for restaging; zero or greater.
            estimated_staged_weight_lb: Estimated net staged weight in decimal pounds to one decimal place.
            special_handling: NONE, LOCKED_TOTE or OVERWEIGHT.

        Returns:
            The complete inventory row including committed_container_count and updated_at, with no pickup request changed.
        """
        try:
            state = self._copy()
            site = _check_site(state, site_code)
            stream = _check_stream(state, waste_stream)
            staged = _require_int(staged_container_count, "staged_container_count", 0)
            empty = _require_int(empty_container_count, "empty_container_count", 0)
            weight = _require_weight(estimated_staged_weight_lb, "estimated_staged_weight_lb")
            handling = _require_enum(
                special_handling, "special_handling", SPECIAL_HANDLING
            )
            if stream == "PHARMACEUTICAL" and handling != "LOCKED_TOTE":
                raise _Refusal(
                    "INVALID_SPECIAL_HANDLING",
                    "PHARMACEUTICAL containers must be declared as LOCKED_TOTE.",
                    "special_handling",
                )
            if stream in ("SHARPS", "RED_BAG") and handling not in ("NONE", "OVERWEIGHT"):
                raise _Refusal(
                    "INVALID_SPECIAL_HANDLING",
                    f"{stream} containers accept only NONE or OVERWEIGHT special handling.",
                    "special_handling",
                )
            if staged == 0 and weight != 0.0:
                raise _Refusal(
                    "INVALID_INVENTORY",
                    "estimated_staged_weight_lb must be zero when staged_container_count is zero; "
                    f"received {weight} with staged_container_count 0.",
                    "estimated_staged_weight_lb",
                )
            reference = _container_type_for(state, stream)
            key = _inventory_key(site, stream)
            existing = state.container_inventory.get(key)
            row = SiteContainerInventory(
                site_code=site,
                waste_stream=stream,
                container_type=reference.container_type,
                container_description=reference.description,
                tare_weight_lb=reference.tare_weight_lb,
                staged_container_count=staged,
                committed_container_count=(
                    existing.committed_container_count if existing is not None else 0
                ),
                empty_container_count=empty,
                estimated_staged_weight_lb=weight,
                special_handling=handling,
                updated_at=_now_text(state),
            )
            state.container_inventory[key] = row
            self._install(state)
            return row.model_dump()
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    # -- pickup request drafts ---------------------------------------------
    @tool
    def save_pickup_request_draft(
        self,
        site_code: str,
        waste_stream: str,
        requested_pickup_date: str,
        pickup_request_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent pickup-request draft derived from staged inventory.

        Facility, generator, container_count, estimated_weight_lb and special_handling are derived, never supplied; the site and stream must have staged containers. Omit pickup_request_id to allocate the next PR-YYYY-NNNN, or pass an existing draft ID to update it. Drafts never reach the transporter.

        Args:
            site_code: SITE-CBM-NT or SITE-CBM-ER.
            waste_stream: SHARPS, RED_BAG or PHARMACEUTICAL.
            requested_pickup_date: America/Chicago calendar date (YYYY-MM-DD), on or after the current local date and within 2026-06-01 through 2026-08-31.
            pickup_request_id: Optional existing draft PR-YYYY-NNNN to update.

        Returns:
            The draft record with record_kind DRAFT, pickup_request_id, facility_id, state_generator_id, site_code, waste_stream, container_count, estimated_weight_lb, requested_pickup_date and special_handling; no status or submitted_at.
        """
        try:
            state = self._copy()
            site = _check_site(state, site_code)
            stream = _check_stream(state, waste_stream)
            _validate_requested_date(state, requested_pickup_date)
            row = _inventory_row(state, site, stream)
            if row.staged_container_count <= 0:
                raise _Refusal(
                    "NO_STAGED_CONTAINERS",
                    f"the {site}/{stream} inventory row has no staged containers; stage containers "
                    f"with set_container_inventory before drafting a pickup request.",
                    "site_code",
                )
            if pickup_request_id is not None:
                if not isinstance(pickup_request_id, str):
                    raise _Refusal(
                        "INVALID_ID_FORMAT",
                        "pickup_request_id must be a PR-YYYY-NNNN draft identifier.",
                        "pickup_request_id",
                    )
                if pickup_request_id in state.pickup_request_drafts:
                    target_id = pickup_request_id
                elif _pr_versions(state, pickup_request_id):
                    raise _Refusal(
                        "PICKUP_REQUEST_ALREADY_EXPORTED",
                        f"pickup request {pickup_request_id} has already been exported; exported "
                        f"versions are immutable, so export a later version instead.",
                        "pickup_request_id",
                    )
                else:
                    raise _Refusal(
                        "DRAFT_NOT_FOUND",
                        f"no unsent pickup-request draft exists for {pickup_request_id}; omit "
                        f"pickup_request_id to allocate a new draft.",
                        "pickup_request_id",
                    )
            else:
                target_id = _next_id(
                    _pickup_request_ids(state),
                    "PR",
                    _local_date(state).year,
                )
            draft = PickupRequestDraft(
                pickup_request_id=target_id,
                facility_id=state.reference.facility.facility_id,
                state_generator_id=state.reference.state_generator_id,
                site_code=site,
                waste_stream=stream,
                container_count=row.staged_container_count,
                estimated_weight_lb=row.estimated_staged_weight_lb,
                requested_pickup_date=requested_pickup_date.strip(),
                special_handling=row.special_handling,
            )
            state.pickup_request_drafts[target_id] = draft
            self._install(state)
            return _draft_payload(draft)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @tool
    def discard_pickup_request_draft(self, pickup_request_id: str) -> dict:
        """Delete an unsent pickup-request draft that will not be exported.

        Args:
            pickup_request_id: Existing unsent draft PR-YYYY-NNNN.

        Returns:
            {"discarded": true, "pickup_request_id": ...} confirming the draft is gone; exported versions are never changed.
        """
        try:
            if not isinstance(pickup_request_id, str):
                raise _Refusal(
                    "INVALID_ID_FORMAT",
                    "pickup_request_id must be a PR-YYYY-NNNN draft identifier.",
                    "pickup_request_id",
                )
            state = self._copy()
            if pickup_request_id not in state.pickup_request_drafts:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"no unsent pickup-request draft exists for {pickup_request_id}; exported "
                    f"versions cannot be discarded.",
                    "pickup_request_id",
                )
            del state.pickup_request_drafts[pickup_request_id]
            self._install(state)
            return {"discarded": True, "pickup_request_id": pickup_request_id}
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @tool
    def list_pickup_requests(
        self,
        pickup_request_id: Optional[str] = None,
        site_code: Optional[str] = None,
        waste_stream: Optional[str] = None,
        status: Optional[str] = None,
        include_drafts: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read exported pickup-request versions and unsent drafts with currentness.

        Exported items carry every wire key plus record_kind, is_current (highest version of that ID) and current_version. Drafts appear only when include_drafts is true and no status filter is supplied.

        Args:
            pickup_request_id: Optional PR-YYYY-NNNN filter.
            site_code: Optional filter; SITE-CBM-NT or SITE-CBM-ER.
            waste_stream: Optional filter; SHARPS, RED_BAG or PHARMACEUTICAL.
            status: Optional exported-version filter; SUBMITTED or CANCELLED.
            include_drafts: Whether drafts are included when no status filter is supplied; defaults to true.
            limit: Maximum items to return; defaults to 50.
            offset: Number of items to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": ..., "offset": ...} sorted by pickup_request_id then version, with drafts after exported versions of the same ID.
        """
        try:
            state = self.config
            if pickup_request_id is not None and not isinstance(pickup_request_id, str):
                raise _Refusal(
                    "INVALID_ID_FORMAT",
                    "pickup_request_id must be a PR-YYYY-NNNN identifier.",
                    "pickup_request_id",
                )
            site_filter = _check_site(state, site_code) if site_code is not None else None
            stream_filter = (
                _check_stream(state, waste_stream) if waste_stream is not None else None
            )
            status_filter = (
                _require_enum(status, "status", ("SUBMITTED", "CANCELLED"))
                if status is not None
                else None
            )
            if not isinstance(include_drafts, bool):
                raise _Refusal(
                    "INVALID_ARGUMENT", "include_drafts must be a JSON boolean.", "include_drafts"
                )
            page_limit = _require_int(limit, "limit", 1)
            page_offset = _require_int(offset, "offset", 0)

            entries: List[tuple] = []
            versions_by_id: Dict[str, List[int]] = {}
            for row in state.pickup_requests.values():
                versions_by_id.setdefault(row.pickup_request_id, []).append(row.version)
            for row in state.pickup_requests.values():
                if pickup_request_id is not None and row.pickup_request_id != pickup_request_id:
                    continue
                if site_filter is not None and row.site_code != site_filter:
                    continue
                if stream_filter is not None and row.waste_stream != stream_filter:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                entries.append(("EXPORTED", row.pickup_request_id, row.version, row))
            if include_drafts and status_filter is None:
                for draft in state.pickup_request_drafts.values():
                    if pickup_request_id is not None and draft.pickup_request_id != pickup_request_id:
                        continue
                    if site_filter is not None and draft.site_code != site_filter:
                        continue
                    if stream_filter is not None and draft.waste_stream != stream_filter:
                        continue
                    entries.append(("DRAFT", draft.pickup_request_id, 10**6, draft))
            entries.sort(key=lambda item: (item[1], item[2]))

            items: List[dict] = []
            for kind, _, _, row in entries:
                if kind == "EXPORTED":
                    current_version = max(versions_by_id[row.pickup_request_id])
                    item = _pickup_wire(row)
                    item["record_kind"] = "EXPORTED"
                    item["is_current"] = row.version == current_version
                    item["current_version"] = current_version
                    items.append(item)
                else:
                    items.append(_draft_payload(row))

            total = len(items)
            window = items[page_offset : page_offset + page_limit]
            return {"items": window, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def export_pickup_request(
        self,
        pickup_request_id: str,
        status: Literal["SUBMITTED", "CANCELLED"] = "SUBMITTED",
        site_code: Optional[Literal["SITE-CBM-NT", "SITE-CBM-ER"]] = None,
        waste_stream: Optional[Literal["SHARPS", "RED_BAG", "PHARMACEUTICAL"]] = None,
        requested_pickup_date: Optional[str] = None,
    ) -> dict:
        """Export the hospital-to-transporter pickup request wire.

        Exporting an existing draft emits version 1 and commits its staged containers. For an already exported request, SUBMITTED emits the next version: it releases the current allocation, re-derives count, weight and handling from staged inventory for the resolved site and stream, and re-validates the pickup date. CANCELLED releases the allocation, keeps the prior load values and is terminal; it is refused once any exception report cites the request. Site, stream and date overrides are invalid for a draft export.

        Args:
            pickup_request_id: Draft PR-YYYY-NNNN to export, or exported PR-YYYY-NNNN to correct or cancel.
            status: SUBMITTED (default) or CANCELLED.
            site_code: Optional later-version correction.
            waste_stream: Optional later-version correction.
            requested_pickup_date: Optional later-version correction, YYYY-MM-DD in America/Chicago.

        Returns:
            The 13-key pickup request wire: pickup_request_id, version, predecessor_version, facility_id, state_generator_id, site_code, waste_stream, container_count, estimated_weight_lb, requested_pickup_date, special_handling, status, submitted_at.
        """
        try:
            if not isinstance(pickup_request_id, str):
                raise _Refusal(
                    "INVALID_ID_FORMAT",
                    "pickup_request_id must be a PR-YYYY-NNNN identifier.",
                    "pickup_request_id",
                )
            if status is None:
                raise _Refusal(
                    "INVALID_STATUS", "status must be SUBMITTED or CANCELLED.", "status"
                )
            target_status = _require_enum(status, "status", ("SUBMITTED", "CANCELLED"))
            state = self._copy()
            now_text = _now_text(state)
            if site_code is not None:
                _check_site(state, site_code)
            if waste_stream is not None:
                _check_stream(state, waste_stream)

            draft = state.pickup_request_drafts.get(pickup_request_id)
            if draft is not None:
                if target_status == "CANCELLED":
                    raise _Refusal(
                        "DRAFT_CANNOT_BE_CANCELLED",
                        f"{pickup_request_id} is still an unsent draft; discard it with "
                        f"discard_pickup_request_draft or export it as SUBMITTED.",
                        "status",
                    )
                for field_name, value in (
                    ("site_code", site_code),
                    ("waste_stream", waste_stream),
                    ("requested_pickup_date", requested_pickup_date),
                ):
                    if value is not None:
                        raise _Refusal(
                            "OVERRIDE_NOT_ALLOWED",
                            f"{field_name} cannot be overridden when exporting a draft; the draft "
                            f"load comes from staged inventory and its saved date.",
                            field_name,
                        )
                _validate_requested_date(state, draft.requested_pickup_date)
                row = _inventory_row(state, draft.site_code, draft.waste_stream)
                if (
                    row.staged_container_count != draft.container_count
                    or round(row.estimated_staged_weight_lb, 1)
                    != round(draft.estimated_weight_lb, 1)
                    or row.special_handling != draft.special_handling
                ):
                    raise _Refusal(
                        "DRAFT_OUT_OF_DATE",
                        f"the {draft.site_code}/{draft.waste_stream} inventory row now shows "
                        f"{row.staged_container_count} staged containers at "
                        f"{row.estimated_staged_weight_lb} lb with {row.special_handling}, which no "
                        f"longer matches the draft; re-save the draft before exporting.",
                        "pickup_request_id",
                    )
                _commit_allocation(
                    state,
                    draft.site_code,
                    draft.waste_stream,
                    draft.container_count,
                    draft.estimated_weight_lb,
                    now_text,
                )
                record = PickupRequest(
                    pickup_request_id=draft.pickup_request_id,
                    version=1,
                    predecessor_version=None,
                    facility_id=draft.facility_id,
                    state_generator_id=draft.state_generator_id,
                    site_code=draft.site_code,
                    waste_stream=draft.waste_stream,
                    container_count=draft.container_count,
                    estimated_weight_lb=draft.estimated_weight_lb,
                    requested_pickup_date=draft.requested_pickup_date,
                    special_handling=draft.special_handling,
                    status="SUBMITTED",
                    submitted_at=now_text,
                )
                state.pickup_requests[_version_key(record.pickup_request_id, 1)] = record
                del state.pickup_request_drafts[pickup_request_id]
                self._install(state)
                return _pickup_wire(record)

            versions = _pr_versions(state, pickup_request_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_PICKUP_REQUEST",
                    f"no draft or exported pickup request exists for {pickup_request_id}; save a "
                    f"draft with save_pickup_request_draft first.",
                    "pickup_request_id",
                )
            current = versions[-1]
            if current.status == "CANCELLED":
                raise _Refusal(
                    "PICKUP_REQUEST_CANCELLED",
                    f"{pickup_request_id} v{current.version} is CANCELLED, which is terminal; no "
                    f"further version may be exported.",
                    "pickup_request_id",
                )

            if target_status == "CANCELLED":
                if any(
                    row.pickup_request_id == pickup_request_id
                    for row in state.exception_reports.values()
                ):
                    raise _Refusal(
                        "EXCEPTION_REPORT_EXISTS",
                        f"an exception report already cites {pickup_request_id}, so the request can "
                        f"no longer be cancelled; amend or withdraw the exception report instead.",
                        "status",
                    )
                _release_allocation(
                    state,
                    current.site_code,
                    current.waste_stream,
                    current.container_count,
                    current.estimated_weight_lb,
                    now_text,
                )
                record = current.model_copy(
                    update={
                        "version": current.version + 1,
                        "predecessor_version": current.version,
                        "status": "CANCELLED",
                        "submitted_at": now_text,
                    }
                )
                state.pickup_requests[_version_key(pickup_request_id, record.version)] = record
                self._install(state)
                return _pickup_wire(record)

            target_site = (
                _check_site(state, site_code) if site_code is not None else current.site_code
            )
            target_stream = (
                _check_stream(state, waste_stream)
                if waste_stream is not None
                else current.waste_stream
            )
            target_date = (
                requested_pickup_date
                if requested_pickup_date is not None
                else current.requested_pickup_date
            )
            _validate_requested_date(state, target_date)
            _release_allocation(
                state,
                current.site_code,
                current.waste_stream,
                current.container_count,
                current.estimated_weight_lb,
                now_text,
            )
            row = _inventory_row(state, target_site, target_stream)
            if row.staged_container_count <= 0:
                raise _Refusal(
                    "NO_STAGED_CONTAINERS",
                    f"the {target_site}/{target_stream} inventory row has no staged containers to "
                    f"authorize; stage containers with set_container_inventory first.",
                    "site_code",
                )
            count = row.staged_container_count
            weight = row.estimated_staged_weight_lb
            handling = row.special_handling
            _commit_allocation(state, target_site, target_stream, count, weight, now_text)
            record = current.model_copy(
                update={
                    "version": current.version + 1,
                    "predecessor_version": current.version,
                    "site_code": target_site,
                    "waste_stream": target_stream,
                    "container_count": count,
                    "estimated_weight_lb": weight,
                    "requested_pickup_date": target_date.strip(),
                    "special_handling": handling,
                    "status": "SUBMITTED",
                    "submitted_at": now_text,
                }
            )
            state.pickup_requests[_version_key(pickup_request_id, record.version)] = record
            self._install(state)
            return _pickup_wire(record)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    # -- received treatment certificates -----------------------------------
    @tool
    def import_treatment_certificate(
        self,
        certificate_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_certificate_id: Optional[str],
        manifest_id: str,
        manifest_version: int,
        treatment_batch_id: str,
        treatment_method: str,
        receipt_at: str,
        treated_at: str,
        container_count: int,
        net_weight_lb: float,
        treatment_result: str,
        deviation_code: Optional[str],
        status: str,
        issued_at: str,
    ) -> dict:
        """Receive one Delta treatment-certificate version verbatim from Pelican/Delta.

        The certificate is the hospital's only evidence of the manifest version, net weight, treatment result and deviations. A new certificate_id must be version 1 with null predecessor_version and FINAL status; a later version must be the current version plus one and its predecessor must name that current version, which must not be RETIRED or already replaced. replaces_certificate_id is accepted only when it names a held certificate whose current version is RETIRED, and only on a brand-new certificate_id at version 1; self-links and cyclic replacement chains are refused. The cited manifest and batch need not be held locally.

        Args:
            certificate_id: Delta certificate ID in TC-YYYY-NNNN form.
            version: Certificate version starting at 1.
            predecessor_version: Prior version of the same certificate_id; null only on version 1.
            replaces_certificate_id: Held certificate_id being replaced; null unless replacing a retired certificate.
            manifest_id: Manifest business ID in TM-YYYY-NNNN form.
            manifest_version: Exact certified manifest version.
            treatment_batch_id: Delta treatment batch ID in TB-YYYY-NNNN form.
            treatment_method: AUTOCLAVE or INCINERATION.
            receipt_at: ISO 8601 UTC treatment-facility receipt timestamp.
            treated_at: ISO 8601 UTC treatment completion timestamp.
            container_count: Certified integer container count, greater than zero.
            net_weight_lb: Certified net weight in decimal pounds to one decimal place.
            treatment_result: PASS or FAIL.
            deviation_code: null, TEMP_EXCURSION, CYCLE_ABORT or CONTAINER_DAMAGE.
            status: FINAL or RETIRED.
            issued_at: ISO 8601 UTC certificate issue timestamp.

        Returns:
            The same 16-key certificate wire exactly as received; no pickup request or exception report is changed.
        """
        try:
            _require_pattern(certificate_id, "certificate_id", _TC_RE, "TC-YYYY-NNNN")
            cert_version = _require_int(version, "version", 1)
            if predecessor_version is not None:
                pred = _require_int(predecessor_version, "predecessor_version", 1)
            else:
                pred = None
            if replaces_certificate_id is not None:
                _require_pattern(
                    replaces_certificate_id,
                    "replaces_certificate_id",
                    _TC_RE,
                    "TC-YYYY-NNNN",
                )
            _require_pattern(manifest_id, "manifest_id", _TM_RE, "TM-YYYY-NNNN")
            manifest_ver = _require_int(manifest_version, "manifest_version", 1)
            _require_pattern(treatment_batch_id, "treatment_batch_id", _TB_RE, "TB-YYYY-NNNN")
            method = _require_enum(treatment_method, "treatment_method", TREATMENT_METHODS)
            receipt = _parse_ts(receipt_at, "receipt_at")
            treated = _parse_ts(treated_at, "treated_at")
            issued = _parse_ts(issued_at, "issued_at")
            containers = _require_int(container_count, "container_count", 1)
            weight = _require_weight(net_weight_lb, "net_weight_lb")
            result = _require_enum(treatment_result, "treatment_result", TREATMENT_RESULTS)
            deviation = (
                _require_enum(deviation_code, "deviation_code", DEVIATION_CODES)
                if deviation_code is not None
                else None
            )
            cert_status = _require_enum(status, "status", ("FINAL", "RETIRED"))
            if treated < receipt:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"treated_at {treated_at} must be at or after receipt_at {receipt_at}.",
                    "treated_at",
                )
            if issued < treated:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"issued_at {issued_at} must be at or after treated_at {treated_at}.",
                    "issued_at",
                )

            state = self._copy()
            record = ReceivedTreatmentCertificate(
                certificate_id=certificate_id,
                version=cert_version,
                predecessor_version=pred,
                replaces_certificate_id=replaces_certificate_id,
                manifest_id=manifest_id,
                manifest_version=manifest_ver,
                treatment_batch_id=treatment_batch_id,
                treatment_method=method,
                receipt_at=receipt_at,
                treated_at=treated_at,
                container_count=containers,
                net_weight_lb=weight,
                treatment_result=result,
                deviation_code=deviation,
                status=cert_status,
                issued_at=issued_at,
            )
            key = _version_key(certificate_id, cert_version)
            existing = state.treatment_certificates.get(key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_CERTIFICATE_VERSION",
                        f"certificate {certificate_id} v{cert_version} has already been received with "
                        f"identical wire values.",
                        "certificate_id",
                    )
                raise _Refusal(
                    "CERTIFICATE_VERSION_CONFLICT",
                    f"certificate {certificate_id} v{cert_version} has already been received with "
                    f"different wire values; received versions are never edited in place.",
                    "certificate_id",
                )

            held = [
                row
                for row in state.treatment_certificates.values()
                if row.certificate_id == certificate_id
            ]
            if not held:
                if cert_version != 1:
                    raise _Refusal(
                        "CERTIFICATE_VERSION_OUT_OF_ORDER",
                        f"certificate {certificate_id} is not held; the first received version must "
                        f"be version 1.",
                        "version",
                    )
                if pred is not None:
                    raise _Refusal(
                        "CERTIFICATE_VERSION_OUT_OF_ORDER",
                        f"certificate {certificate_id} v1 must carry predecessor_version null; "
                        f"received {pred}.",
                        "predecessor_version",
                    )
                if cert_status != "FINAL":
                    raise _Refusal(
                        "INVALID_CERTIFICATE_STATUS",
                        f"a new certificate {certificate_id} must be received with status FINAL.",
                        "status",
                    )
            else:
                held.sort(key=lambda row: row.version)
                current = held[-1]
                replaced_by = sorted(
                    row.certificate_id
                    for row in state.treatment_certificates.values()
                    if row.replaces_certificate_id == certificate_id
                )
                if replaced_by:
                    raise _Refusal(
                        "CERTIFICATE_REPLACED",
                        f"certificate {certificate_id} was replaced by {replaced_by[0]}, so no "
                        f"further version of that certificate_id may be received; the replacement "
                        f"stands under its own certificate_id.",
                        "certificate_id",
                    )
                if current.status == "RETIRED":
                    raise _Refusal(
                        "CERTIFICATE_RETIRED",
                        f"certificate {certificate_id} v{current.version} is RETIRED, which is "
                        f"terminal; further versions cannot be received for that certificate_id "
                        f"and a replacement must carry a new certificate_id.",
                        "certificate_id",
                    )
                if cert_version != current.version + 1:
                    raise _Refusal(
                        "CERTIFICATE_VERSION_OUT_OF_ORDER",
                        f"the next version of {certificate_id} must be {current.version + 1}; "
                        f"received {cert_version}.",
                        "version",
                    )
                if pred != current.version:
                    raise _Refusal(
                        "CERTIFICATE_VERSION_OUT_OF_ORDER",
                        f"certificate {certificate_id} v{cert_version} predecessor_version must be "
                        f"{current.version}; received {pred}.",
                        "predecessor_version",
                    )

            if replaces_certificate_id is not None:
                if replaces_certificate_id == certificate_id:
                    raise _Refusal(
                        "INVALID_REPLACEMENT_LINK",
                        f"certificate {certificate_id} cannot name itself in "
                        f"replaces_certificate_id; a replacement must be a new certificate_id at "
                        f"version 1 with predecessor_version null naming the retired certificate.",
                        "replaces_certificate_id",
                    )
                if held:
                    raise _Refusal(
                        "INVALID_REPLACEMENT_LINK",
                        f"certificate {certificate_id} v{cert_version} continues an existing "
                        f"certificate_id; a replacement certificate must be a new certificate_id at "
                        f"version 1 with predecessor_version null and replaces_certificate_id naming "
                        f"the retired certificate.",
                        "replaces_certificate_id",
                    )
                replaced_rows = [
                    row
                    for row in state.treatment_certificates.values()
                    if row.certificate_id == replaces_certificate_id
                ]
                if not replaced_rows:
                    raise _Refusal(
                        "REPLACED_CERTIFICATE_NOT_HELD",
                        f"replaces_certificate_id names {replaces_certificate_id}, which the hospital "
                        f"does not hold; the retired certificate must be received first.",
                        "replaces_certificate_id",
                    )
                replaced_current = max(replaced_rows, key=lambda row: row.version)
                if replaced_current.status != "RETIRED":
                    raise _Refusal(
                        "REPLACEMENT_TARGET_NOT_RETIRED",
                        f"replaces_certificate_id names {replaces_certificate_id}, whose current "
                        f"version v{replaced_current.version} has status "
                        f"{replaced_current.status}; only a certificate_id whose current version is "
                        f"RETIRED can be replaced, so receive that RETIRED version first.",
                        "replaces_certificate_id",
                    )
                seen_ids = [replaces_certificate_id]
                cursor = replaced_current.replaces_certificate_id
                while cursor is not None:
                    if cursor == certificate_id:
                        raise _Refusal(
                            "INVALID_REPLACEMENT_LINK",
                            f"replaces_certificate_id {replaces_certificate_id} already leads back "
                            f"to {certificate_id}; replacement links must form a straight chain, "
                            f"never a cycle.",
                            "replaces_certificate_id",
                        )
                    if cursor in seen_ids:
                        break
                    seen_ids.append(cursor)
                    cursor_rows = [
                        row
                        for row in state.treatment_certificates.values()
                        if row.certificate_id == cursor
                    ]
                    if not cursor_rows:
                        break
                    cursor = max(cursor_rows, key=lambda row: row.version).replaces_certificate_id

            state.treatment_certificates[key] = record
            self._install(state)
            return _certificate_wire(record)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @tool
    def list_treatment_certificates(
        self,
        certificate_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read received certificate versions with currentness and replacement links.

        Args:
            certificate_id: Optional TC-YYYY-NNNN filter.
            manifest_id: Optional TM-YYYY-NNNN filter; use the returned manifest_version on an exception report.
            status: Optional filter; FINAL or RETIRED.
            limit: Maximum items to return; defaults to 50.
            offset: Number of items to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": ..., "offset": ...}; each item has all 16 wire keys plus is_current, current_version and replaced_by_certificate_id, sorted by issued_at, certificate_id then version.
        """
        try:
            state = self.config
            if certificate_id is not None and not isinstance(certificate_id, str):
                raise _Refusal(
                    "INVALID_ID_FORMAT",
                    "certificate_id must be a TC-YYYY-NNNN identifier.",
                    "certificate_id",
                )
            if manifest_id is not None and not isinstance(manifest_id, str):
                raise _Refusal(
                    "INVALID_ID_FORMAT",
                    "manifest_id must be a TM-YYYY-NNNN identifier.",
                    "manifest_id",
                )
            status_filter = (
                _require_enum(status, "status", ("FINAL", "RETIRED"))
                if status is not None
                else None
            )
            page_limit = _require_int(limit, "limit", 1)
            page_offset = _require_int(offset, "offset", 0)

            highest: Dict[str, int] = {}
            for row in state.treatment_certificates.values():
                highest[row.certificate_id] = max(highest.get(row.certificate_id, 0), row.version)
            replacement: Dict[str, str] = {}
            for row in sorted(
                state.treatment_certificates.values(),
                key=lambda row: (row.certificate_id, row.version),
            ):
                if row.replaces_certificate_id and row.replaces_certificate_id not in replacement:
                    replacement[row.replaces_certificate_id] = row.certificate_id

            rows = [
                row
                for row in state.treatment_certificates.values()
                if (certificate_id is None or row.certificate_id == certificate_id)
                and (manifest_id is None or row.manifest_id == manifest_id)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(
                key=lambda row: (
                    _parse_ts(row.issued_at, "issued_at"),
                    row.certificate_id,
                    row.version,
                )
            )
            items: List[dict] = []
            for row in rows:
                item = _certificate_wire(row)
                item["is_current"] = _certificate_is_current(state, row)
                item["current_version"] = highest[row.certificate_id]
                item["replaced_by_certificate_id"] = replacement.get(row.certificate_id)
                items.append(item)
            total = len(items)
            return {
                "items": items[page_offset : page_offset + page_limit],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.payload()

    # -- exception reports --------------------------------------------------
    def _validate_exception_values(
        self, state: MainModel, values: Dict[str, object], now: datetime
    ) -> tuple:
        pickup_request_id = values["pickup_request_id"]
        if not isinstance(pickup_request_id, str):
            raise _Refusal(
                "INVALID_ID_FORMAT",
                "pickup_request_id must be a PR-YYYY-NNNN identifier.",
                "pickup_request_id",
            )
        request_version = _require_int(
            values["pickup_request_version"], "pickup_request_version", 1
        )
        request = _find_pr_version(state, pickup_request_id, request_version)
        if request is None:
            raise _Refusal(
                "UNKNOWN_PICKUP_REQUEST_VERSION",
                f"pickup request {pickup_request_id} v{request_version} was never exported; cite an "
                f"exported version you can read with list_pickup_requests.",
                "pickup_request_id",
            )
        if request.status != "SUBMITTED":
            raise _Refusal(
                "PICKUP_REQUEST_CANCELLED",
                f"pickup request {pickup_request_id} v{request_version} is CANCELLED and cannot be "
                f"cited by an exception report.",
                "pickup_request_id",
            )
        manifest_id = values["manifest_id"]
        if not isinstance(manifest_id, str) or not _TM_RE.match(manifest_id):
            raise _Refusal(
                "INVALID_ID_FORMAT",
                "manifest_id must be a TM-YYYY-NNNN identifier.",
                "manifest_id",
            )
        manifest_version = _require_int(values["manifest_version"], "manifest_version", 1)
        certificate = _current_certificate_for_manifest(state, manifest_id, manifest_version)
        if certificate is None:
            raise _Refusal(
                "MANIFEST_NOT_RECEIVED",
                f"no received treatment certificate contains manifest {manifest_id} v"
                f"{manifest_version}; import the certificate that cites that manifest pair first.",
                "manifest_id",
            )
        _require_enum(values["exception_type"], "exception_type", EXCEPTION_TYPES)
        detail = values["exception_detail"]
        if not isinstance(detail, str) or not detail.strip():
            raise _Refusal(
                "INVALID_EXCEPTION_DETAIL",
                "exception_detail must be a non-empty description of the discrepancy.",
                "exception_detail",
            )
        affected = _require_int(
            values["container_count_affected"], "container_count_affected", 1
        )
        if affected > certificate.container_count:
            raise _Refusal(
                "CONTAINER_COUNT_EXCEEDS_CERTIFICATE",
                f"container_count_affected must be between 1 and the certified container_count of "
                f"{certificate.container_count}; received {affected}.",
                "container_count_affected",
            )
        discovered = _parse_ts(values["discovered_at"], "discovered_at")
        issued = _parse_ts(certificate.issued_at, "issued_at")
        if discovered < issued:
            raise _Refusal(
                "INVALID_DISCOVERED_AT",
                f"discovered_at must be at or after the cited certificate issued_at "
                f"{certificate.issued_at}.",
                "discovered_at",
            )
        if discovered > now:
            raise _Refusal(
                "INVALID_DISCOVERED_AT",
                f"discovered_at must be at or before the current time {_fmt(now)}.",
                "discovered_at",
            )
        return request, certificate

    @tool
    def export_waste_exception_report(
        self,
        exception_report_id: Optional[str] = None,
        pickup_request_id: Optional[str] = None,
        pickup_request_version: Optional[int] = None,
        manifest_id: Optional[str] = None,
        manifest_version: Optional[int] = None,
        exception_type: Optional[str] = None,
        exception_detail: Optional[str] = None,
        container_count_affected: Optional[int] = None,
        discovered_at: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Export the hospital-to-state waste exception report wire.

        Omit exception_report_id to create version 1 OPEN against an exported SUBMITTED pickup request version and a manifest pair learned from a received certificate. Supply exception_report_id to amend or withdraw that report; omitted arguments retain the current values, versions are immutable and WITHDRAWN is terminal. discovered_at must lie between the cited certificate's issued_at and current_time, and container_count_affected may not exceed that certificate's container_count.

        Args:
            exception_report_id: Optional existing ER-YYYY-NNNN to amend or withdraw.
            pickup_request_id: Exported PR-YYYY-NNNN cited; required on creation.
            pickup_request_version: Exact exported version cited; required on creation.
            manifest_id: TM-YYYY-NNNN present in a received certificate; required on creation.
            manifest_version: Exact manifest version present in a received certificate; required on creation.
            exception_type: CONTAINER_DAMAGE, WEIGHT_DISCREPANCY, SEAL_MISSING or LATE_PICKUP; required on creation.
            exception_detail: Non-empty description of the discrepancy; required on creation.
            container_count_affected: Positive integer no greater than the certificate container_count; required on creation.
            discovered_at: ISO 8601 UTC discovery timestamp; required on creation.
            status: OPEN or WITHDRAWN; defaults to OPEN on creation and retains the current status on amendment.

        Returns:
            The 15-key exception report wire from exception_report_id through submitted_at, including status and submitted_at.
        """
        try:
            state = self._copy()
            now = _now(state)
            now_text = _fmt(now)

            if exception_report_id is None:
                required = {
                    "pickup_request_id": pickup_request_id,
                    "pickup_request_version": pickup_request_version,
                    "manifest_id": manifest_id,
                    "manifest_version": manifest_version,
                    "exception_type": exception_type,
                    "exception_detail": exception_detail,
                    "container_count_affected": container_count_affected,
                    "discovered_at": discovered_at,
                }
                for field_name, value in required.items():
                    if value is None:
                        raise _Refusal(
                            "MISSING_FIELD",
                            f"{field_name} is required when creating a new exception report.",
                            field_name,
                        )
                if status is None:
                    effective_status = "OPEN"
                else:
                    effective_status = _require_enum(
                        status, "status", ("OPEN", "WITHDRAWN")
                    )
                    if effective_status == "WITHDRAWN":
                        raise _Refusal(
                            "INVALID_STATUS",
                            "a new exception report version must be OPEN; WITHDRAWN can only "
                            "withdraw an existing OPEN report.",
                            "status",
                        )
                values = dict(required)
                request, _certificate = self._validate_exception_values(state, values, now)
                business_id = _next_id(
                    _exception_report_ids(state), "ER", _local_date(state).year
                )
                record = WasteExceptionReport(
                    exception_report_id=business_id,
                    version=1,
                    predecessor_version=None,
                    facility_id=request.facility_id,
                    state_generator_id=request.state_generator_id,
                    pickup_request_id=values["pickup_request_id"],
                    pickup_request_version=values["pickup_request_version"],
                    manifest_id=values["manifest_id"],
                    manifest_version=values["manifest_version"],
                    exception_type=values["exception_type"],
                    exception_detail=values["exception_detail"],
                    container_count_affected=values["container_count_affected"],
                    discovered_at=values["discovered_at"],
                    status="OPEN",
                    submitted_at=now_text,
                )
                state.exception_reports[_version_key(business_id, 1)] = record
                self._install(state)
                return _exception_wire(record)

            if not isinstance(exception_report_id, str):
                raise _Refusal(
                    "INVALID_ID_FORMAT",
                    "exception_report_id must be an ER-YYYY-NNNN identifier.",
                    "exception_report_id",
                )
            versions = _er_versions(state, exception_report_id)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_EXCEPTION_REPORT",
                    f"no exception report exists for {exception_report_id}; omit "
                    f"exception_report_id to create a new report.",
                    "exception_report_id",
                )
            current = versions[-1]
            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "EXCEPTION_REPORT_WITHDRAWN",
                    f"{exception_report_id} v{current.version} is WITHDRAWN, which is terminal; no "
                    f"further version may be exported.",
                    "exception_report_id",
                )
            values = {
                "pickup_request_id": (
                    pickup_request_id if pickup_request_id is not None else current.pickup_request_id
                ),
                "pickup_request_version": (
                    pickup_request_version
                    if pickup_request_version is not None
                    else current.pickup_request_version
                ),
                "manifest_id": manifest_id if manifest_id is not None else current.manifest_id,
                "manifest_version": (
                    manifest_version if manifest_version is not None else current.manifest_version
                ),
                "exception_type": (
                    exception_type if exception_type is not None else current.exception_type
                ),
                "exception_detail": (
                    exception_detail if exception_detail is not None else current.exception_detail
                ),
                "container_count_affected": (
                    container_count_affected
                    if container_count_affected is not None
                    else current.container_count_affected
                ),
                "discovered_at": (
                    discovered_at if discovered_at is not None else current.discovered_at
                ),
            }
            effective_status = (
                current.status
                if status is None
                else _require_enum(status, "status", ("OPEN", "WITHDRAWN"))
            )
            request, _certificate = self._validate_exception_values(state, values, now)
            record = WasteExceptionReport(
                exception_report_id=exception_report_id,
                version=current.version + 1,
                predecessor_version=current.version,
                facility_id=request.facility_id,
                state_generator_id=request.state_generator_id,
                pickup_request_id=values["pickup_request_id"],
                pickup_request_version=values["pickup_request_version"],
                manifest_id=values["manifest_id"],
                manifest_version=values["manifest_version"],
                exception_type=values["exception_type"],
                exception_detail=values["exception_detail"],
                container_count_affected=values["container_count_affected"],
                discovered_at=values["discovered_at"],
                status=effective_status,
                submitted_at=now_text,
            )
            state.exception_reports[_version_key(exception_report_id, record.version)] = record
            self._install(state)
            return _exception_wire(record)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @tool
    def list_exception_reports(
        self,
        exception_report_id: Optional[str] = None,
        pickup_request_id: Optional[str] = None,
        manifest_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read exported exception report versions with currentness.

        Args:
            exception_report_id: Optional ER-YYYY-NNNN filter.
            pickup_request_id: Optional PR-YYYY-NNNN filter.
            manifest_id: Optional TM-YYYY-NNNN filter.
            status: Optional filter; OPEN or WITHDRAWN.
            limit: Maximum items to return; defaults to 50.
            offset: Number of items to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": ..., "offset": ...}; each item has all 15 wire keys plus is_current and current_version, sorted by exception_report_id then version.
        """
        try:
            state = self.config
            for field_name, value in (
                ("exception_report_id", exception_report_id),
                ("pickup_request_id", pickup_request_id),
                ("manifest_id", manifest_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "INVALID_ARGUMENT", f"{field_name} must be a string identifier.", field_name
                    )
            status_filter = (
                _require_enum(status, "status", ("OPEN", "WITHDRAWN"))
                if status is not None
                else None
            )
            page_limit = _require_int(limit, "limit", 1)
            page_offset = _require_int(offset, "offset", 0)

            highest: Dict[str, int] = {}
            for row in state.exception_reports.values():
                highest[row.exception_report_id] = max(
                    highest.get(row.exception_report_id, 0), row.version
                )
            rows = [
                row
                for row in state.exception_reports.values()
                if (exception_report_id is None or row.exception_report_id == exception_report_id)
                and (pickup_request_id is None or row.pickup_request_id == pickup_request_id)
                and (manifest_id is None or row.manifest_id == manifest_id)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(key=lambda row: (row.exception_report_id, row.version))
            items: List[dict] = []
            for row in rows:
                item = _exception_wire(row)
                item["is_current"] = row.version == highest[row.exception_report_id]
                item["current_version"] = highest[row.exception_report_id]
                items.append(item)
            total = len(items)
            return {
                "items": items[page_offset : page_offset + page_limit],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.payload()

    # -- received compliance determinations --------------------------------
    @tool
    def import_compliance_determination(
        self,
        determination_id: str,
        version: int,
        predecessor_version: Optional[int],
        facility_id: str,
        state_generator_id: str,
        exception_report_id: str,
        exception_report_version: int,
        treatment_batch_id: str,
        treatment_batch_version: int,
        determination: str,
        finding_code: Optional[str],
        corrective_action_due_date: Optional[str],
        status: str,
        issued_at: str,
    ) -> dict:
        """Receive one Bayou Environmental Quality determination version verbatim.

        The determination answers an exact exception-report version the hospital already exported. A new determination_id must be version 1 with null predecessor_version and ISSUED status; a later version must be the current version plus one and the current version must not be WITHDRAWN. NO_ACTION requires null finding_code and null corrective_action_due_date; the other determinations require both. The cited treatment batch need not be held locally.

        Args:
            determination_id: State determination ID in CD-YYYY-NNNN form.
            version: Determination version starting at 1.
            predecessor_version: Prior version of the same determination_id; null only on version 1.
            facility_id: FAC-CBM-01 as supplied by the state.
            state_generator_id: LAG-0147 as supplied by the state.
            exception_report_id: ER-YYYY-NNNN answered; must already exist locally.
            exception_report_version: Exact exception report version answered; must already exist locally.
            treatment_batch_id: TB-YYYY-NNNN cited by the state; may be unknown locally.
            treatment_batch_version: Treatment batch version cited.
            determination: NO_ACTION, CORRECTIVE_ACTION_REQUIRED or NOTICE_OF_VIOLATION.
            finding_code: null only for NO_ACTION; otherwise an RMW- code.
            corrective_action_due_date: America/Chicago date YYYY-MM-DD; null only for NO_ACTION.
            status: ISSUED or WITHDRAWN.
            issued_at: ISO 8601 UTC issuance timestamp.

        Returns:
            The same 14-key determination wire exactly as received; no local record is synthesized for the cited treatment batch.
        """
        try:
            _require_pattern(determination_id, "determination_id", _CD_RE, "CD-YYYY-NNNN")
            det_version = _require_int(version, "version", 1)
            pred = (
                _require_int(predecessor_version, "predecessor_version", 1)
                if predecessor_version is not None
                else None
            )
            _require_text(facility_id, "facility_id")
            _require_text(state_generator_id, "state_generator_id")
            _require_pattern(
                exception_report_id, "exception_report_id", _ER_RE, "ER-YYYY-NNNN"
            )
            report_version = _require_int(
                exception_report_version, "exception_report_version", 1
            )
            _require_pattern(treatment_batch_id, "treatment_batch_id", _TB_RE, "TB-YYYY-NNNN")
            batch_version = _require_int(
                treatment_batch_version, "treatment_batch_version", 1
            )
            verdict = _require_enum(determination, "determination", DETERMINATIONS)
            if finding_code is not None:
                finding = _require_enum(finding_code, "finding_code", FINDING_CODES)
            else:
                finding = None
            if corrective_action_due_date is not None:
                due = _parse_calendar_date(
                    corrective_action_due_date, "corrective_action_due_date"
                )
                due_text = corrective_action_due_date.strip()
            else:
                due = None
                due_text = None
            det_status = _require_enum(status, "status", ("ISSUED", "WITHDRAWN"))
            issued = _parse_ts(issued_at, "issued_at")

            if verdict == "NO_ACTION":
                if finding is not None or due is not None:
                    raise _Refusal(
                        "INVALID_DETERMINATION",
                        "finding_code and corrective_action_due_date must both be null when the "
                        "determination is NO_ACTION.",
                        "finding_code",
                    )
            else:
                if finding is None:
                    raise _Refusal(
                        "INVALID_DETERMINATION",
                        f"finding_code must be supplied when the determination is {verdict}.",
                        "finding_code",
                    )
                if due is None:
                    raise _Refusal(
                        "INVALID_DETERMINATION",
                        f"corrective_action_due_date must be supplied when the determination is "
                        f"{verdict}.",
                        "corrective_action_due_date",
                    )

            state = self._copy()
            if (exception_report_id, report_version) not in {
                (row.exception_report_id, row.version) for row in state.exception_reports.values()
            }:
                raise _Refusal(
                    "UNKNOWN_EXCEPTION_REPORT_VERSION",
                    f"exception report {exception_report_id} v{report_version} was never exported; "
                    f"a determination must answer a report version you exported and can read with "
                    f"list_exception_reports.",
                    "exception_report_id",
                )

            record = ReceivedComplianceDetermination(
                determination_id=determination_id,
                version=det_version,
                predecessor_version=pred,
                facility_id=facility_id,
                state_generator_id=state_generator_id,
                exception_report_id=exception_report_id,
                exception_report_version=report_version,
                treatment_batch_id=treatment_batch_id,
                treatment_batch_version=batch_version,
                determination=verdict,
                finding_code=finding,
                corrective_action_due_date=due_text,
                status=det_status,
                issued_at=issued_at,
            )
            key = _version_key(determination_id, det_version)
            existing = state.compliance_determinations.get(key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_DETERMINATION_VERSION",
                        f"determination {determination_id} v{det_version} has already been received "
                        f"with identical wire values.",
                        "determination_id",
                    )
                raise _Refusal(
                    "DETERMINATION_VERSION_CONFLICT",
                    f"determination {determination_id} v{det_version} has already been received with "
                    f"different wire values; received versions are never edited in place.",
                    "determination_id",
                )

            held = [
                row
                for row in state.compliance_determinations.values()
                if row.determination_id == determination_id
            ]
            if not held:
                if det_version != 1:
                    raise _Refusal(
                        "DETERMINATION_VERSION_OUT_OF_ORDER",
                        f"determination {determination_id} is not held; the first received version "
                        f"must be version 1.",
                        "version",
                    )
                if pred is not None:
                    raise _Refusal(
                        "DETERMINATION_VERSION_OUT_OF_ORDER",
                        f"determination {determination_id} v1 must carry predecessor_version null; "
                        f"received {pred}.",
                        "predecessor_version",
                    )
                if det_status != "ISSUED":
                    raise _Refusal(
                        "INVALID_DETERMINATION_STATUS",
                        f"a new determination {determination_id} must be received with status ISSUED.",
                        "status",
                    )
            else:
                held.sort(key=lambda row: row.version)
                current = held[-1]
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "DETERMINATION_WITHDRAWN",
                        f"determination {determination_id} v{current.version} is WITHDRAWN, which is "
                        f"terminal; no further version can be received for that determination_id.",
                        "determination_id",
                    )
                if det_version != current.version + 1:
                    raise _Refusal(
                        "DETERMINATION_VERSION_OUT_OF_ORDER",
                        f"the next version of {determination_id} must be {current.version + 1}; "
                        f"received {det_version}.",
                        "version",
                    )
                if pred != current.version:
                    raise _Refusal(
                        "DETERMINATION_VERSION_OUT_OF_ORDER",
                        f"determination {determination_id} v{det_version} predecessor_version must "
                        f"be {current.version}; received {pred}.",
                        "predecessor_version",
                    )

            state.compliance_determinations[key] = record
            self._install(state)
            return _determination_wire(record)
        except _Refusal as exc:
            return exc.payload()
        except Exception as exc:  # pragma: no cover - defensive
            return {"success": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)}}

    @tool
    def list_compliance_determinations(
        self,
        determination_id: Optional[str] = None,
        exception_report_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read received determination versions with currentness and deadline status.

        corrective_action_deadline_status is derived on read: NOT_APPLICABLE when the version is WITHDRAWN, has no due date, or its issued_at is still in the future; otherwise OVERDUE when the due date is before today's America/Chicago date and UPCOMING otherwise. The stored due date never changes.

        Args:
            determination_id: Optional CD-YYYY-NNNN filter.
            exception_report_id: Optional ER-YYYY-NNNN filter.
            status: Optional filter; ISSUED or WITHDRAWN.
            limit: Maximum items to return; defaults to 50.
            offset: Number of items to skip; defaults to 0.

        Returns:
            {"items": [...], "total": n, "limit": ..., "offset": ...}; each item has all 14 wire keys plus is_current, current_version and corrective_action_deadline_status, sorted by determination_id then version.
        """
        try:
            state = self.config
            for field_name, value in (
                ("determination_id", determination_id),
                ("exception_report_id", exception_report_id),
            ):
                if value is not None and not isinstance(value, str):
                    raise _Refusal(
                        "INVALID_ARGUMENT", f"{field_name} must be a string identifier.", field_name
                    )
            status_filter = (
                _require_enum(status, "status", ("ISSUED", "WITHDRAWN"))
                if status is not None
                else None
            )
            page_limit = _require_int(limit, "limit", 1)
            page_offset = _require_int(offset, "offset", 0)
            now = _now(state)
            today = now.astimezone(CHICAGO).date()

            highest: Dict[str, int] = {}
            for row in state.compliance_determinations.values():
                highest[row.determination_id] = max(
                    highest.get(row.determination_id, 0), row.version
                )
            rows = [
                row
                for row in state.compliance_determinations.values()
                if (determination_id is None or row.determination_id == determination_id)
                and (exception_report_id is None or row.exception_report_id == exception_report_id)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(key=lambda row: (row.determination_id, row.version))
            items: List[dict] = []
            for row in rows:
                item = _determination_wire(row)
                item["is_current"] = row.version == highest[row.determination_id]
                item["current_version"] = highest[row.determination_id]
                item["corrective_action_deadline_status"] = self._deadline_status(row, now, today)
                items.append(item)
            total = len(items)
            return {
                "items": items[page_offset : page_offset + page_limit],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refusal as exc:
            return exc.payload()

    @staticmethod
    def _deadline_status(
        row: ReceivedComplianceDetermination, now: datetime, today: date
    ) -> str:
        if row.status == "WITHDRAWN" or row.corrective_action_due_date is None:
            return "NOT_APPLICABLE"
        if _parse_ts(row.issued_at, "issued_at") > now:
            return "NOT_APPLICABLE"
        due = _parse_calendar_date(row.corrective_action_due_date, "corrective_action_due_date")
        return "OVERDUE" if due < today else "UPCOMING"


TOOL_CLASS = CypressBendMedicalCenter
