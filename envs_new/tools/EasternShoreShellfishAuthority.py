"""EasternShoreShellfishAuthority — district shellfish-sanitation decision desk.

Virginia district shellfish sanitation officer console for the 2026 seaside oyster
season on growing area GA-ES-0142 (Machipongo / Cape Charles, Northampton County).
The officer imports farm harvest applications and laboratory results, owns the
growing-area classification record and the water/tissue sample orders, and exports
versioned harvest decisions. No custody, delivery or manifest state exists here.
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo is available on modern CPython
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


# --------------------------------------------------------------------------------------
# Constants and calendar helpers
# --------------------------------------------------------------------------------------

EASTERN_TZ_NAME = "America/New_York"
SEASON_START = "2026-03-01"
SEASON_END = "2026-11-30"
EVIDENCE_WINDOW_DAYS = 30
SAMPLE_DATE_HORIZON_DAYS = 31
FECAL_COLIFORM_LIMIT = 14
OPENING_INSTANT = "2026-04-15T13:00:00+00:00"

APPROVED_CLASSES = ("APPROVED", "CONDITIONALLY_APPROVED")
SPECIES_VALUE = "CRASSOSTREA_VIRGINICA"


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(weeks=n - 1)


def _eastern_offset_hours(instant_utc: datetime) -> int:
    """US Eastern standard/daylight offset (second Sunday of March .. first Sunday of November)."""
    year = instant_utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    return -4 if dst_start <= instant_utc < dst_end else -5


def _to_zone(instant_utc: datetime, tz_name: str) -> datetime:
    if ZoneInfo is not None:
        try:
            return instant_utc.astimezone(ZoneInfo(tz_name))
        except Exception:  # pragma: no cover - tzdata missing
            pass
    return instant_utc.astimezone(timezone(timedelta(hours=_eastern_offset_hours(instant_utc))))


def _parse_instant(value: str) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _parse_date(value) -> Optional[date]:
    """Strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str)


def _refusal(code: str, message: str, field) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# --------------------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------------------

Classification = Literal["APPROVED", "CONDITIONALLY_APPROVED", "RESTRICTED", "PROHIBITED"]
OperationalStatus = Literal["OPEN", "CLOSED"]
ConditionalTrigger = Literal["RAINFALL_24H_8PM_8PM", "SEASONAL_WINDOW"]
SampleType = Literal["WATER", "TISSUE"]
SampleOrderStatus = Literal["REQUESTED", "COLLECTED", "CANCELLED"]
LabResultStatus = Literal["PRELIMINARY", "FINAL", "CORRECTED", "VOID"]
ApplicationStatus = Literal["SUBMITTED", "UNDER_REVIEW", "WITHDRAWN"]
ReviewStatus = Literal["PENDING", "IN_REVIEW", "REVIEWED"]
DecisionKind = Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"]
DecisionStatus = Literal["ACTIVE", "VOID"]

LAB_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    "PRELIMINARY": ("FINAL", "CORRECTED", "VOID"),
    "FINAL": ("CORRECTED", "VOID"),
    "CORRECTED": ("CORRECTED", "VOID"),
    "VOID": (),
}


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class GrowingAreaClassification(BaseModel):
    growing_area_id: str = Field(
        "", description="Growing-area identifier; GA-ES-0142 is Seaside Growing Area 0142."
    )
    area_name: str = Field("", description="Human-readable area name, Seaside Growing Area 0142.")
    locality: str = Field("", description="Locality text, Northampton County, VA.")
    classification: Classification = Field(
        "APPROVED",
        description=(
            "APPROVED, CONDITIONALLY_APPROVED, RESTRICTED or PROHIBITED; APPROVED and "
            "CONDITIONALLY_APPROVED/OPEN permit an approved harvest decision."
        ),
    )
    operational_status: OperationalStatus = Field(
        "OPEN",
        description=(
            "OPEN or CLOSED. APPROVED requires OPEN, RESTRICTED and PROHIBITED require CLOSED, "
            "CONDITIONALLY_APPROVED may be either."
        ),
    )
    effective_date: str = Field(
        "", description="America/New_York calendar date this classification/status took effect."
    )
    expiry_date: Optional[str] = Field(
        None, description="Optional last date the record is in force; null means no stated expiry."
    )
    condemnation_number: Optional[str] = Field(
        None,
        description="VDH-style condemnation number preserved verbatim; required for PROHIBITED.",
    )
    conditional_trigger: Optional[ConditionalTrigger] = Field(
        None,
        description=(
            "RAINFALL_24H_8PM_8PM or SEASONAL_WINDOW for CONDITIONALLY_APPROVED; null otherwise."
        ),
    )


class WaterSampleOrder(BaseModel):
    sample_order_id: str = Field("", description="Business identifier, e.g. SAMPLE-2026-0031.")
    version: int = Field(1, ge=1, description="Positive version; highest version is current.")
    predecessor_version: Optional[int] = Field(
        None, ge=1, description="Null only for version 1; otherwise the immediately preceding version."
    )
    growing_area_id: str = Field("", description="Growing area ordered for sampling, e.g. GA-ES-0142.")
    sample_date: str = Field("", description="America/New_York calendar date of planned collection.")
    sample_type: SampleType = Field("WATER", description="WATER or TISSUE.")
    status: SampleOrderStatus = Field(
        "REQUESTED",
        description="REQUESTED for a new order, CANCELLED for a cancellation version; COLLECTED is shared-enum only.",
    )


class LabResult(BaseModel):
    lab_result_id: str = Field("", description="Lab business identifier, e.g. LAB-2026-0113.")
    sample_order_id: str = Field("", description="Sample order the result is tied to.")
    version: int = Field(1, ge=1, description="Positive version; highest version is current.")
    predecessor_version: Optional[int] = Field(
        None, ge=1, description="Null only for version 1; otherwise the immediately preceding version."
    )
    replaces_lab_result_id: Optional[str] = Field(
        None,
        description="Null unless this is a new lab_result_id replacing an older identity; names the old id.",
    )
    growing_area_id: str = Field("", description="Growing area reported by the lab.")
    sample_date: str = Field("", description="America/New_York calendar date the sample was taken.")
    fecal_coliform_mpn: int = Field(
        0, ge=0, description="Fecal coliform MPN per 100 mL, integer, used without rounding."
    )
    vibrio_parahaemolyticus_present: bool = Field(
        False, description="True when Vibrio parahaemolyticus is present."
    )
    result_date: str = Field("", description="America/New_York calendar date of the result.")
    status: LabResultStatus = Field(
        "PRELIMINARY", description="PRELIMINARY, FINAL, CORRECTED or VOID."
    )


class HarvestApplication(BaseModel):
    application_id: str = Field("", description="Farm business identifier, e.g. HARV-APP-2026-0007.")
    version: int = Field(1, ge=1, description="Positive version; highest version is current.")
    predecessor_version: Optional[int] = Field(
        None, ge=1, description="Null only for version 1; otherwise the immediately preceding version."
    )
    farm_lease_id: str = Field("", description="Farm lease identifier supplied by the farm.")
    growing_area_id: str = Field("", description="Growing area named by the application.")
    harvest_lot_id: str = Field("", description="Farm harvest-lot identifier.")
    species: str = Field(SPECIES_VALUE, description="Always CRASSOSTREA_VIRGINICA.")
    quantity_bushels: float = Field(
        0.0, ge=0, description="Decimal bushels with at most one decimal place; stored unrounded."
    )
    harvest_date: str = Field("", description="America/New_York calendar date of planned harvest.")
    status: ApplicationStatus = Field(
        "SUBMITTED", description="SUBMITTED, UNDER_REVIEW or WITHDRAWN; WITHDRAWN retires the application."
    )
    review_status: ReviewStatus = Field(
        "PENDING", description="Authority-local PENDING, IN_REVIEW or REVIEWED; reset to PENDING per new version."
    )


class HarvestDecision(BaseModel):
    decision_id: str = Field("", description="Decision business identifier, e.g. HARV-DEC-2026-0088.")
    application_id: str = Field("", description="The farm application being decided.")
    application_version: int = Field(
        1, ge=1, description="Exact application version authorized by this decision version."
    )
    version: int = Field(1, ge=1, description="Decision version; highest version for the id is current.")
    predecessor_version: Optional[int] = Field(
        None, ge=1, description="Null only for version 1; otherwise the immediately preceding decision version."
    )
    growing_area_id: str = Field("", description="Growing area derived from the named application version.")
    decision: DecisionKind = Field(
        "APPROVED", description="APPROVED, CONDITIONAL, DENIED or WITHDRAWN."
    )
    valid_from: str = Field("", description="America/New_York calendar date the decision window begins.")
    valid_through: str = Field("", description="America/New_York calendar date the decision window ends.")
    status: DecisionStatus = Field("ACTIVE", description="ACTIVE for normal decisions; VOID for a withdrawn one.")
    condition_note: Optional[str] = Field(
        None,
        description="Authority-local note required for CONDITIONAL and never emitted in the wire.",
    )


def _default_growing_areas() -> Dict[str, GrowingAreaClassification]:
    record = GrowingAreaClassification(
        growing_area_id="GA-ES-0142",
        area_name="Seaside Growing Area 0142",
        locality="Northampton County, VA",
        classification="CONDITIONALLY_APPROVED",
        operational_status="OPEN",
        effective_date="2026-03-01",
        expiry_date=None,
        condemnation_number=None,
        conditional_trigger="RAINFALL_24H_8PM_8PM",
    )
    return {"GA-ES-0142": record}


def _default_sample_orders() -> Dict[str, WaterSampleOrder]:
    record = WaterSampleOrder(
        sample_order_id="SAMPLE-2026-0031",
        version=1,
        predecessor_version=None,
        growing_area_id="GA-ES-0142",
        sample_date="2026-04-14",
        sample_type="WATER",
        status="REQUESTED",
    )
    return {"SAMPLE-2026-0031#v1": record}


def _default_applications() -> Dict[str, HarvestApplication]:
    record = HarvestApplication(
        application_id="HARV-APP-2026-0007",
        version=1,
        predecessor_version=None,
        farm_lease_id="VA-ES-0142",
        growing_area_id="GA-ES-0142",
        harvest_lot_id="HARV-LOT-2026-0011",
        species=SPECIES_VALUE,
        quantity_bushels=18.5,
        harvest_date="2026-04-22",
        status="SUBMITTED",
        review_status="PENDING",
    )
    return {"HARV-APP-2026-0007#v1": record}


class EasternShoreShellfishAuthorityState(BaseModel):
    current_time: str = Field(
        OPENING_INSTANT, description="Current instant as an ISO 8601 UTC timestamp; tools read 'now' from it."
    )
    time_zone: str = Field(
        EASTERN_TZ_NAME,
        description="IANA time zone in which every calendar date, season window and validity date is evaluated.",
    )
    season_start: str = Field(SEASON_START, description="First date of the 2026 program season.")
    season_end: str = Field(SEASON_END, description="Last date of the 2026 program season.")
    growing_areas: Dict[str, GrowingAreaClassification] = Field(
        default_factory=_default_growing_areas,
        description="Authority growing-area classification records keyed by growing_area_id.",
    )
    sample_orders: Dict[str, WaterSampleOrder] = Field(
        default_factory=_default_sample_orders,
        description="Every exported sample-order version, keyed '<sample_order_id>#v<version>'.",
    )
    lab_results: Dict[str, LabResult] = Field(
        default_factory=dict,
        description="Every imported lab-result version, keyed '<lab_result_id>#v<version>'.",
    )
    harvest_applications: Dict[str, HarvestApplication] = Field(
        default_factory=_default_applications,
        description="Every imported harvest-application version, keyed '<application_id>#v<version>'.",
    )
    harvest_decisions: Dict[str, HarvestDecision] = Field(
        default_factory=dict,
        description="Every issued harvest-decision version, keyed '<decision_id>#v<version>'.",
    )
    sample_order_seq: int = Field(
        31, ge=0, description="Counter used to allocate SAMPLE-2026-NNNN identifiers."
    )
    decision_seq: int = Field(
        0, ge=0, description="Counter used to allocate HARV-DEC-2026-NNNN identifiers."
    )


DATABASE_SCHEMA = [
    GrowingAreaClassification,
    WaterSampleOrder,
    LabResult,
    HarvestApplication,
    HarvestDecision,
    EasternShoreShellfishAuthorityState,
]


# --------------------------------------------------------------------------------------
# Authoring policy and domain validator
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/growing_areas",
        "/sample_orders",
        "/lab_results",
        "/harvest_applications",
        "/harvest_decisions",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/growing_areas": {"key": "growing_area_id"},
    },
}


def _split_version_key(key: str) -> Tuple[str, Optional[int]]:
    if "#v" not in key:
        return key, None
    base, _, raw = key.rpartition("#v")
    try:
        return base, int(raw)
    except ValueError:
        return base, None


def _check_versioned_collection(before: dict, after: dict, collection: str, id_field: str) -> None:
    rows = after.get(collection) or {}
    grouped: Dict[str, List[dict]] = {}
    for key, row in rows.items():
        base, version = _split_version_key(key)
        if version is None or key != "%s#v%d" % (base, version):
            raise ValueError(
                "%s[%r]: keys must be '<%s>#v<version>' (e.g. %s#v1)."
                % (collection, key, id_field, base)
            )
        if row.get(id_field) != base:
            raise ValueError(
                "%s[%r]: stored %s must equal the key base %r."
                % (collection, key, id_field, base)
            )
        if row.get("version") != version:
            raise ValueError(
                "%s[%r]: stored version %r must equal the key version %d."
                % (collection, key, row.get("version"), version)
            )
        grouped.setdefault(base, []).append(row)

    for base, versions in grouped.items():
        versions.sort(key=lambda r: r["version"])
        numbers = [r["version"] for r in versions]
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                "%s[%r]: versions must be contiguous starting at 1, found %r." % (collection, base, numbers)
            )
        for row in versions:
            expected = None if row["version"] == 1 else row["version"] - 1
            if row.get("predecessor_version") != expected:
                raise ValueError(
                    "%s[%r v%d]: predecessor_version must be %r, got %r."
                    % (collection, base, row["version"], expected, row.get("predecessor_version"))
                )

    before_rows = before.get(collection) or {}
    for key, row in before_rows.items():
        if key not in rows:
            raise ValueError(
                "%s[%r]: a committed version cannot be removed; add a new version instead." % (collection, key)
            )
        if collection == "harvest_applications":
            old = {k: v for k, v in row.items() if k != "review_status"}
            new = {k: v for k, v in rows[key].items() if k != "review_status"}
            if old != new:
                raise ValueError(
                    "%s[%r]: only review_status may change on a committed application version." % (collection, key)
                )
        elif row != rows[key]:
            raise ValueError(
                "%s[%r]: committed wire values are read-only; issue a new version instead." % (collection, key)
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authoring edits that would break versioning, identity or area-status invariants."""
    before_areas = before.get("growing_areas") or {}
    after_areas = after.get("growing_areas") or {}

    for key, area in after_areas.items():
        gid = area.get("growing_area_id")
        if key != gid:
            raise ValueError("growing_areas[%r]: key must equal growing_area_id %r." % (key, gid))
        classification = area.get("classification")
        status = area.get("operational_status")
        if classification == "APPROVED" and status != "OPEN":
            raise ValueError(
                "growing_areas[%r].operational_status: APPROVED requires OPEN, got %r." % (key, status)
            )
        if classification in ("RESTRICTED", "PROHIBITED") and status != "CLOSED":
            raise ValueError(
                "growing_areas[%r].operational_status: %s requires CLOSED, got %r."
                % (key, classification, status)
            )
        number = area.get("condemnation_number")
        if classification == "PROHIBITED" and not number:
            raise ValueError(
                "growing_areas[%r].condemnation_number: PROHIBITED requires a condemnation number." % key
            )
        if classification != "PROHIBITED" and number:
            raise ValueError(
                "growing_areas[%r].condemnation_number: must be null unless classification is PROHIBITED." % key
            )
        trigger = area.get("conditional_trigger")
        if classification == "CONDITIONALLY_APPROVED" and not trigger:
            raise ValueError(
                "growing_areas[%r].conditional_trigger: CONDITIONALLY_APPROVED requires "
                "RAINFALL_24H_8PM_8PM or SEASONAL_WINDOW." % key
            )
        if classification != "CONDITIONALLY_APPROVED" and trigger:
            raise ValueError(
                "growing_areas[%r].conditional_trigger: must be null unless classification is "
                "CONDITIONALLY_APPROVED." % key
            )

    for key, area in before_areas.items():
        if key not in after_areas:
            raise ValueError("growing_areas[%r]: a published growing-area record cannot be removed." % key)
        for field in ("growing_area_id", "area_name", "locality"):
            if before_areas[key].get(field) != after_areas[key].get(field):
                raise ValueError(
                    "growing_areas[%r].%s: identity is immutable (was %r, would become %r)."
                    % (key, field, before_areas[key].get(field), after_areas[key].get(field))
                )

    _check_versioned_collection(before, after, "sample_orders", "sample_order_id")
    _check_versioned_collection(before, after, "lab_results", "lab_result_id")
    _check_versioned_collection(before, after, "harvest_applications", "application_id")
    _check_versioned_collection(before, after, "harvest_decisions", "decision_id")

    lab_by_id: Dict[str, List[dict]] = {}
    for row in (after.get("lab_results") or {}).values():
        lab_by_id.setdefault(row["lab_result_id"], []).append(row)
    for lid, versions in lab_by_id.items():
        versions.sort(key=lambda r: r["version"])
        first = versions[0]
        for row in versions[1:]:
            for field in ("sample_order_id", "sample_date", "growing_area_id"):
                if row.get(field) != first.get(field):
                    raise ValueError(
                        "lab_results[%r v%d].%s: same lab_result_id versions must keep %s=%r; use a new "
                        "lab_result_id with replaces_lab_result_id for identity or date corrections."
                        % (lid, row["version"], field, field, first.get(field))
                    )
            if row.get("replaces_lab_result_id"):
                raise ValueError(
                    "lab_results[%r v%d].replaces_lab_result_id: must be null after version 1."
                    % (lid, row["version"])
                )
    replaced: Dict[str, str] = {}
    for lid, versions in lab_by_id.items():
        target = versions[0].get("replaces_lab_result_id")
        if not target:
            continue
        if target == lid:
            raise ValueError("lab_results[%r].replaces_lab_result_id: cannot replace itself." % lid)
        if target not in lab_by_id:
            raise ValueError(
                "lab_results[%r].replaces_lab_result_id: %r is not a stored lab_result_id." % (lid, target)
            )
        if target in replaced:
            raise ValueError(
                "lab_results[%r].replaces_lab_result_id: %r is already replaced by %r."
                % (lid, target, replaced[target])
            )
        replaced[target] = lid
    for start in list(replaced):
        node = start
        for _ in range(len(replaced) + 1):
            if node not in replaced:
                break
            node = replaced[node]
            if node == start:
                raise ValueError(
                    "lab_results[%r].replaces_lab_result_id: replacement chain must be acyclic." % start
                )

    application_area: Dict[Tuple[str, int], str] = {}
    for row in (after.get("harvest_applications") or {}).values():
        application_area[(row["application_id"], row["version"])] = row["growing_area_id"]
    for key, row in (after.get("harvest_decisions") or {}).items():
        expected_area = application_area.get((row.get("application_id"), row.get("application_version")))
        if expected_area is not None and row.get("growing_area_id") != expected_area:
            raise ValueError(
                "harvest_decisions[%r].growing_area_id: must match application %r v%s (%r), got %r."
                % (
                    key,
                    row.get("application_id"),
                    row.get("application_version"),
                    expected_area,
                    row.get("growing_area_id"),
                )
            )
        if row.get("status") == "VOID" and row.get("decision") != "WITHDRAWN":
            raise ValueError(
                "harvest_decisions[%r].status: VOID requires decision WITHDRAWN." % key
            )
        if row.get("status") == "ACTIVE" and row.get("decision") == "WITHDRAWN":
            raise ValueError(
                "harvest_decisions[%r].status: a WITHDRAWN decision version must be VOID." % key
            )
        note = row.get("condition_note")
        if row.get("decision") == "CONDITIONAL" and not note:
            raise ValueError(
                "harvest_decisions[%r].condition_note: CONDITIONAL requires a non-empty local note." % key
            )
        if row.get("decision") in ("APPROVED", "DENIED", "WITHDRAWN") and note:
            raise ValueError(
                "harvest_decisions[%r].condition_note: must be null for %s."
                % (key, row.get("decision"))
            )
        vf = _parse_date(row.get("valid_from"))
        vt = _parse_date(row.get("valid_through"))
        if vf is None or vt is None or vf > vt:
            raise ValueError(
                "harvest_decisions[%r]: valid_from %r must be a YYYY-MM-DD date on or before valid_through %r."
                % (key, row.get("valid_from"), row.get("valid_through"))
            )


# --------------------------------------------------------------------------------------
# Wire serializers
# --------------------------------------------------------------------------------------


def _wire_sample_order(row: WaterSampleOrder) -> dict:
    return {
        "sample_order_id": row.sample_order_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "growing_area_id": row.growing_area_id,
        "sample_date": row.sample_date,
        "sample_type": row.sample_type,
        "status": row.status,
    }


def _wire_lab_result(row: LabResult) -> dict:
    return {
        "lab_result_id": row.lab_result_id,
        "sample_order_id": row.sample_order_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "replaces_lab_result_id": row.replaces_lab_result_id,
        "growing_area_id": row.growing_area_id,
        "sample_date": row.sample_date,
        "fecal_coliform_mpn": row.fecal_coliform_mpn,
        "vibrio_parahaemolyticus_present": row.vibrio_parahaemolyticus_present,
        "result_date": row.result_date,
        "status": row.status,
    }


def _wire_application(row: HarvestApplication) -> dict:
    return {
        "application_id": row.application_id,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "farm_lease_id": row.farm_lease_id,
        "growing_area_id": row.growing_area_id,
        "harvest_lot_id": row.harvest_lot_id,
        "species": row.species,
        "quantity_bushels": row.quantity_bushels,
        "harvest_date": row.harvest_date,
        "status": row.status,
    }


def _wire_decision(row: HarvestDecision) -> dict:
    return {
        "decision_id": row.decision_id,
        "application_id": row.application_id,
        "application_version": row.application_version,
        "version": row.version,
        "predecessor_version": row.predecessor_version,
        "growing_area_id": row.growing_area_id,
        "decision": row.decision,
        "valid_from": row.valid_from,
        "valid_through": row.valid_through,
        "status": row.status,
    }


def _check_page(limit, offset) -> Optional[dict]:
    if not _is_int(limit) or limit < 0:
        return _refusal("INVALID_LIMIT", "limit must be a non-negative integer.", "limit")
    if not _is_int(offset) or offset < 0:
        return _refusal("INVALID_OFFSET", "offset must be a non-negative integer.", "offset")
    return None


BLOCKER_MESSAGES = {
    "APPLICATION_NOT_FOUND": "No harvest application with that application_id has been imported.",
    "APPLICATION_VERSION_NOT_FOUND": "That application version has not been imported.",
    "APPLICATION_NOT_CURRENT": "Only the current (highest) application version can be authorized; name the current version.",
    "APPLICATION_WITHDRAWN": "The named application version is WITHDRAWN and cannot be authorized.",
    "APPLICATION_NOT_REVIEWED": "Call review_harvest_application and set review_status REVIEWED before exporting a decision.",
    "INVALID_VALIDITY_WINDOW": "valid_from and valid_through must be YYYY-MM-DD dates with valid_from on or before valid_through.",
    "HARVEST_DATE_OUTSIDE_WINDOW": "The validity window must contain the application's harvest_date.",
    "HARVEST_DATE_OUTSIDE_SEASON": "The harvest date falls outside the 2026-03-01..2026-11-30 program season.",
    "VALIDITY_OUTSIDE_SEASON": "Both validity dates must fall inside the 2026-03-01..2026-11-30 program season.",
    "GROWING_AREA_NOT_FOUND": "The application names a growing area this authority does not maintain.",
    "AREA_RECORD_NOT_IN_FORCE": "The growing-area record is not in force on the harvest date; publish a new status with update_growing_area_status.",
    "AREA_NOT_OPEN_FOR_HARVEST": "The growing area is not APPROVED or CONDITIONALLY_APPROVED with OPEN operational status.",
    "NO_USABLE_WATER_EVIDENCE": "No current linked WATER result sampled within 30 days before the harvest date is at or below 14 MPN per 100 mL.",
    "WATER_EVIDENCE_EXCEEDS_LIMIT": "A current usable WATER result for the area exceeds 14 MPN per 100 mL, whatever its sample age; correct, void or replace it.",
    "VIBRIO_POSITIVE": "A current usable TISSUE result for the area reports Vibrio parahaemolyticus present, whatever its sample age; correct, void or replace it.",
    "CONDITION_NOTE_REQUIRED": "CONDITIONAL requires a non-empty local condition_note.",
    "CONDITION_NOTE_NOT_ALLOWED": "condition_note must be null for APPROVED, DENIED and WITHDRAWN decisions.",
}

BLOCKER_FIELDS = {
    "APPLICATION_NOT_FOUND": "application_id",
    "APPLICATION_VERSION_NOT_FOUND": "application_version",
    "APPLICATION_NOT_CURRENT": "application_version",
    "APPLICATION_WITHDRAWN": "application_version",
    "APPLICATION_NOT_REVIEWED": "application_id",
    "INVALID_VALIDITY_WINDOW": "valid_from",
    "HARVEST_DATE_OUTSIDE_WINDOW": "valid_through",
    "HARVEST_DATE_OUTSIDE_SEASON": "valid_from",
    "VALIDITY_OUTSIDE_SEASON": "valid_from",
    "GROWING_AREA_NOT_FOUND": "application_id",
    "AREA_RECORD_NOT_IN_FORCE": "decision",
    "AREA_NOT_OPEN_FOR_HARVEST": "decision",
    "NO_USABLE_WATER_EVIDENCE": "decision",
    "WATER_EVIDENCE_EXCEEDS_LIMIT": "decision",
    "VIBRIO_POSITIVE": "decision",
    "CONDITION_NOTE_REQUIRED": "condition_note",
    "CONDITION_NOTE_NOT_ALLOWED": "condition_note",
}


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------


class EasternShoreShellfishAuthority:
    """District shellfish-sanitation decision desk for growing area GA-ES-0142."""

    def __init__(self, config: dict):
        self.config = EasternShoreShellfishAuthorityState(**config)

    # ---------------- internal helpers ----------------

    def _local_today(self) -> date:
        instant = _parse_instant(self.config.current_time)
        if instant is None:
            instant = _parse_instant(OPENING_INSTANT)
        return _to_zone(instant, self.config.time_zone or EASTERN_TZ_NAME).date()

    def _season(self) -> Tuple[date, date]:
        start = _parse_date(self.config.season_start) or _parse_date(SEASON_START)
        end = _parse_date(self.config.season_end) or _parse_date(SEASON_END)
        return start, end

    def _commit(self, candidate: EasternShoreShellfishAuthorityState) -> None:
        payload = candidate.model_dump()
        self.config = EasternShoreShellfishAuthorityState(**payload)

    def _current_sample_orders(self) -> Dict[str, WaterSampleOrder]:
        out: Dict[str, WaterSampleOrder] = {}
        for row in self.config.sample_orders.values():
            current = out.get(row.sample_order_id)
            if current is None or row.version > current.version:
                out[row.sample_order_id] = row
        return out

    def _current_lab_results(self) -> Dict[str, LabResult]:
        out: Dict[str, LabResult] = {}
        for row in self.config.lab_results.values():
            current = out.get(row.lab_result_id)
            if current is None or row.version > current.version:
                out[row.lab_result_id] = row
        return out

    def _current_applications(self) -> Dict[str, HarvestApplication]:
        out: Dict[str, HarvestApplication] = {}
        for row in self.config.harvest_applications.values():
            current = out.get(row.application_id)
            if current is None or row.version > current.version:
                out[row.application_id] = row
        return out

    def _current_decisions(self) -> Dict[str, HarvestDecision]:
        out: Dict[str, HarvestDecision] = {}
        for row in self.config.harvest_decisions.values():
            current = out.get(row.decision_id)
            if current is None or row.version > current.version:
                out[row.decision_id] = row
        return out

    def _replaced_lab_results(self) -> Dict[str, str]:
        """old lab_result_id -> newer lab_result_id that cites it through replaces_lab_result_id."""
        out: Dict[str, str] = {}
        for row in self.config.lab_results.values():
            target = row.replaces_lab_result_id
            if target and target != row.lab_result_id:
                out.setdefault(target, row.lab_result_id)
        return out

    def _usable_evidence(self, growing_area_id: str) -> List[Tuple[LabResult, WaterSampleOrder]]:
        current_orders = self._current_sample_orders()
        replaced = self._replaced_lab_results()
        today = self._local_today()
        out: List[Tuple[LabResult, WaterSampleOrder]] = []
        for lab_result_id, row in self._current_lab_results().items():
            if row.growing_area_id != growing_area_id:
                continue
            if row.status not in ("FINAL", "CORRECTED"):
                continue
            if lab_result_id in replaced:
                continue
            order = current_orders.get(row.sample_order_id)
            if order is None or order.status == "CANCELLED":
                continue
            if order.growing_area_id != row.growing_area_id or order.sample_date != row.sample_date:
                continue
            result_date = _parse_date(row.result_date)
            if result_date is None or result_date > today:
                continue
            out.append((row, order))
        out.sort(key=lambda pair: (pair[0].sample_date, pair[0].lab_result_id))
        return out

    def _evaluate(
        self,
        application_id,
        application_version,
        decision,
        valid_from,
        valid_through,
        condition_note,
    ) -> dict:
        result = {
            "eligible": False,
            "blockers": [],
            "application_current": False,
            "review_status": None,
            "area_classification": None,
            "area_operational_status": None,
            "usable_lab_result_ids": [],
            "water_evidence_ok": False,
            "vibrio_clear": True,
            "window_ok": False,
            "season_ok": False,
        }
        blockers: List[str] = []

        apps = [r for r in self.config.harvest_applications.values() if r.application_id == application_id]
        if not apps:
            result["blockers"] = ["APPLICATION_NOT_FOUND"]
            return result
        current_version = max(r.version for r in apps)
        row = next((r for r in apps if r.version == application_version), None)
        if row is None:
            result["blockers"] = ["APPLICATION_VERSION_NOT_FOUND"]
            return result

        result["application_current"] = row.version == current_version
        result["review_status"] = row.review_status
        if not result["application_current"]:
            blockers.append("APPLICATION_NOT_CURRENT")
        if row.status == "WITHDRAWN":
            blockers.append("APPLICATION_WITHDRAWN")
        if row.review_status != "REVIEWED":
            blockers.append("APPLICATION_NOT_REVIEWED")

        harvest_date = _parse_date(row.harvest_date)
        vf = _parse_date(valid_from)
        vt = _parse_date(valid_through)
        if vf is None or vt is None or vf > vt:
            blockers.append("INVALID_VALIDITY_WINDOW")
        elif harvest_date is not None and vf <= harvest_date <= vt:
            result["window_ok"] = True
        else:
            blockers.append("HARVEST_DATE_OUTSIDE_WINDOW")

        season_start, season_end = self._season()
        result["season_ok"] = harvest_date is not None and season_start <= harvest_date <= season_end

        area = self.config.growing_areas.get(row.growing_area_id)
        if area is not None:
            result["area_classification"] = area.classification
            result["area_operational_status"] = area.operational_status

        if decision in ("APPROVED", "CONDITIONAL"):
            if not result["season_ok"]:
                blockers.append("HARVEST_DATE_OUTSIDE_SEASON")
            if vf is None or vt is None or not (season_start <= vf <= season_end and season_start <= vt <= season_end):
                blockers.append("VALIDITY_OUTSIDE_SEASON")
            if area is None:
                blockers.append("GROWING_AREA_NOT_FOUND")
            else:
                effective = _parse_date(area.effective_date)
                expiry = _parse_date(area.expiry_date) if area.expiry_date else None
                in_force = (
                    harvest_date is not None
                    and effective is not None
                    and effective <= harvest_date
                    and (expiry is None or harvest_date <= expiry)
                )
                if not in_force:
                    blockers.append("AREA_RECORD_NOT_IN_FORCE")
                if not (
                    area.classification in APPROVED_CLASSES and area.operational_status == "OPEN"
                ):
                    blockers.append("AREA_NOT_OPEN_FOR_HARVEST")

            if harvest_date is not None:
                window_start = harvest_date - timedelta(days=EVIDENCE_WINDOW_DAYS)
                in_window: List[Tuple[LabResult, WaterSampleOrder]] = []
                excessive: List[LabResult] = []
                vibrio_bad: List[LabResult] = []
                for lab_row, order in self._usable_evidence(row.growing_area_id):
                    sample_date = _parse_date(lab_row.sample_date)
                    if (
                        sample_date is not None
                        and window_start <= sample_date <= harvest_date
                    ):
                        in_window.append((lab_row, order))
                    # Adverse evidence blocks regardless of sample age: only a correction,
                    # void or replacement retires it.
                    if (
                        order.sample_type == "WATER"
                        and lab_row.fecal_coliform_mpn > FECAL_COLIFORM_LIMIT
                    ):
                        excessive.append(lab_row)
                    if (
                        order.sample_type == "TISSUE"
                        and lab_row.vibrio_parahaemolyticus_present
                    ):
                        vibrio_bad.append(lab_row)
                considered = [r for r, _ in in_window] + excessive + vibrio_bad
                result["usable_lab_result_ids"] = sorted(
                    {r.lab_result_id for r in considered}
                )
                water = [r for r, order in in_window if order.sample_type == "WATER"]
                acceptable = [r for r in water if r.fecal_coliform_mpn <= FECAL_COLIFORM_LIMIT]
                if not acceptable:
                    blockers.append("NO_USABLE_WATER_EVIDENCE")
                if excessive:
                    blockers.append("WATER_EVIDENCE_EXCEEDS_LIMIT")
                result["water_evidence_ok"] = bool(acceptable) and not excessive
                result["vibrio_clear"] = not vibrio_bad
                if vibrio_bad:
                    blockers.append("VIBRIO_POSITIVE")

        if decision == "CONDITIONAL":
            if not _is_text(condition_note) or not condition_note.strip():
                blockers.append("CONDITION_NOTE_REQUIRED")
        elif decision in ("APPROVED", "DENIED"):
            if condition_note is not None:
                blockers.append("CONDITION_NOTE_NOT_ALLOWED")

        result["blockers"] = blockers
        result["eligible"] = not blockers
        return result

    def _next_sample_order_id(self, candidate: EasternShoreShellfishAuthorityState) -> str:
        taken = {r.sample_order_id for r in candidate.sample_orders.values()}
        seq = candidate.sample_order_seq
        for _ in range(len(taken) + 1):
            seq += 1
            new_id = "SAMPLE-2026-%04d" % seq
            if new_id not in taken:
                candidate.sample_order_seq = seq
                return new_id
        candidate.sample_order_seq = seq + 1
        return "SAMPLE-2026-%04d" % candidate.sample_order_seq

    def _next_decision_id(self, candidate: EasternShoreShellfishAuthorityState) -> str:
        taken = {r.decision_id for r in candidate.harvest_decisions.values()}
        seq = candidate.decision_seq
        for _ in range(len(taken) + 1):
            seq += 1
            new_id = "HARV-DEC-2026-%04d" % seq
            if new_id not in taken:
                candidate.decision_seq = seq
                return new_id
        candidate.decision_seq = seq + 1
        return "HARV-DEC-2026-%04d" % candidate.decision_seq

    # ---------------- receiving wires ----------------

    @tool
    def import_harvest_application(
        self,
        application_id: str,
        version: int,
        predecessor_version: Optional[int],
        farm_lease_id: str,
        growing_area_id: str,
        harvest_lot_id: str,
        species: str,
        quantity_bushels: float,
        harvest_date: str,
        status: Literal["SUBMITTED", "UNDER_REVIEW", "WITHDRAWN"],
    ) -> dict:
        """Receive one farm harvest-application version verbatim into the district register.

        The highest version becomes the current application and is the only version a new
        ACTIVE decision may authorize. A new application_id must arrive as version 1 with a
        null predecessor_version; a later version must be exactly one above the current
        version and must name that current version as predecessor_version. Each version
        starts with local review_status PENDING and existing versions are never modified.
        An exact duplicate, a version gap or a predecessor mismatch is refused with no write.

        Args:
            application_id: Farm business identifier, e.g. HARV-APP-2026-0007.
            version: Positive application version; the highest version is current.
            predecessor_version: Null only for version 1; otherwise the immediately preceding version.
            farm_lease_id: Farm lease identifier supplied by the farm, e.g. VA-ES-0142.
            growing_area_id: Growing area named by the application, e.g. GA-ES-0142.
            harvest_lot_id: Farm harvest-lot identifier, e.g. HARV-LOT-2026-0011.
            species: Must be CRASSOSTREA_VIRGINICA.
            quantity_bushels: Decimal bushels with at most one decimal place, e.g. 18.5; stored unrounded.
            harvest_date: Planned harvest date in America/New_York, format YYYY-MM-DD.
            status: SUBMITTED, UNDER_REVIEW or WITHDRAWN; stored verbatim.

        Returns:
            The stored wire object (application_id, version, predecessor_version, farm_lease_id,
            growing_area_id, harvest_lot_id, species, quantity_bushels, harvest_date, status);
            a refusal returns an error envelope with code, message and field.
        """
        if not _is_text(application_id) or not application_id:
            return _refusal(
                "INVALID_APPLICATION_ID", "application_id must be a non-empty string.", "application_id"
            )
        if not _is_int(version) or version < 1:
            return _refusal("INVALID_VERSION", "version must be a positive integer.", "version")
        if predecessor_version is not None and (
            not _is_int(predecessor_version) or predecessor_version < 1
        ):
            return _refusal(
                "INVALID_PREDECESSOR_VERSION",
                "predecessor_version must be null or a positive integer.",
                "predecessor_version",
            )
        if not _is_text(farm_lease_id) or not farm_lease_id:
            return _refusal(
                "INVALID_FARM_LEASE_ID", "farm_lease_id must be a non-empty string.", "farm_lease_id"
            )
        if not _is_text(growing_area_id) or not growing_area_id:
            return _refusal(
                "INVALID_GROWING_AREA_ID",
                "growing_area_id must be a non-empty string.",
                "growing_area_id",
            )
        if not _is_text(harvest_lot_id) or not harvest_lot_id:
            return _refusal(
                "INVALID_HARVEST_LOT_ID",
                "harvest_lot_id must be a non-empty string.",
                "harvest_lot_id",
            )
        if species != SPECIES_VALUE:
            return _refusal(
                "INVALID_SPECIES", "species must be CRASSOSTREA_VIRGINICA.", "species"
            )
        if not _is_number(quantity_bushels):
            return _refusal(
                "INVALID_QUANTITY", "quantity_bushels must be a number of bushels.", "quantity_bushels"
            )
        try:
            quantity = Decimal(str(quantity_bushels))
        except (InvalidOperation, ValueError):
            return _refusal(
                "INVALID_QUANTITY", "quantity_bushels must be a finite decimal number.", "quantity_bushels"
            )
        if not quantity.is_finite():
            return _refusal(
                "INVALID_QUANTITY", "quantity_bushels must be finite.", "quantity_bushels"
            )
        if quantity < 0:
            return _refusal(
                "INVALID_QUANTITY", "quantity_bushels must not be negative.", "quantity_bushels"
            )
        if quantity.as_tuple().exponent < -1:
            return _refusal(
                "INVALID_QUANTITY",
                "quantity_bushels accepts at most one decimal place, e.g. 18.5.",
                "quantity_bushels",
            )
        if _parse_date(harvest_date) is None:
            return _refusal(
                "INVALID_HARVEST_DATE",
                "harvest_date must be a YYYY-MM-DD calendar date.",
                "harvest_date",
            )
        if status not in ("SUBMITTED", "UNDER_REVIEW", "WITHDRAWN"):
            return _refusal(
                "INVALID_STATUS",
                "status must be SUBMITTED, UNDER_REVIEW or WITHDRAWN.",
                "status",
            )

        existing = [
            r for r in self.config.harvest_applications.values() if r.application_id == application_id
        ]
        if not existing:
            if version != 1:
                return _refusal(
                    "VERSION_SEQUENCE",
                    "A new application_id must be imported as version 1.",
                    "version",
                )
            if predecessor_version is not None:
                return _refusal(
                    "PREDECESSOR_MISMATCH",
                    "predecessor_version must be null for version 1.",
                    "predecessor_version",
                )
        else:
            current_version = max(r.version for r in existing)
            if any(r.version == version for r in existing):
                return _refusal(
                    "DUPLICATE_IMPORT",
                    "Harvest application %s version %d already exists." % (application_id, version),
                    "version",
                )
            if version != current_version + 1:
                return _refusal(
                    "VERSION_SEQUENCE",
                    "Next version for %s must be %d, got %d."
                    % (application_id, current_version + 1, version),
                    "version",
                )
            if predecessor_version != current_version:
                return _refusal(
                    "PREDECESSOR_MISMATCH",
                    "predecessor_version must name the immediately preceding version %d, got %r."
                    % (current_version, predecessor_version),
                    "predecessor_version",
                )

        try:
            row = HarvestApplication(
                application_id=application_id,
                version=version,
                predecessor_version=predecessor_version,
                farm_lease_id=farm_lease_id,
                growing_area_id=growing_area_id,
                harvest_lot_id=harvest_lot_id,
                species=species,
                quantity_bushels=float(quantity),
                harvest_date=harvest_date,
                status=status,
                review_status="PENDING",
            )
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("INVALID_APPLICATION", str(exc), "application_id")

        candidate = self.config.model_copy(deep=True)
        candidate.harvest_applications["%s#v%d" % (application_id, version)] = row
        try:
            self._commit(candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("STATE_VALIDATION_FAILED", str(exc), "application_id")
        return _wire_application(row)

    @tool
    def review_harvest_application(
        self,
        application_id: str,
        version: int,
        review_status: Literal["IN_REVIEW", "REVIEWED"],
    ) -> dict:
        """Record the authority-local review state on the current imported application version.

        The application must exist, `version` must be the current highest version for that
        application_id, and the current wire status must not be WITHDRAWN. Only the local
        review_status changes; every wire value and every prior version stays untouched.
        A REVIEWED current version is a prerequisite for exporting an ACTIVE harvest decision.

        Args:
            application_id: Application identifier from list_harvest_applications or import_harvest_application.
            version: Current application version to review.
            review_status: IN_REVIEW or REVIEWED.

        Returns:
            The wire fields of the reviewed application version plus review_status; a refusal
            returns an error envelope with code, message and field.
        """
        if not _is_text(application_id) or not application_id:
            return _refusal(
                "INVALID_APPLICATION_ID", "application_id must be a non-empty string.", "application_id"
            )
        if not _is_int(version) or version < 1:
            return _refusal("INVALID_VERSION", "version must be a positive integer.", "version")
        if review_status not in ("IN_REVIEW", "REVIEWED"):
            return _refusal(
                "INVALID_REVIEW_STATUS", "review_status must be IN_REVIEW or REVIEWED.", "review_status"
            )

        rows = [r for r in self.config.harvest_applications.values() if r.application_id == application_id]
        if not rows:
            return _refusal(
                "APPLICATION_NOT_FOUND",
                "No harvest application %s has been imported." % application_id,
                "application_id",
            )
        current_version = max(r.version for r in rows)
        if version != current_version:
            return _refusal(
                "NOT_CURRENT_VERSION",
                "Only the current application version (%d) can be reviewed." % current_version,
                "version",
            )
        row = next(r for r in rows if r.version == version)
        if row.status == "WITHDRAWN":
            return _refusal(
                "APPLICATION_WITHDRAWN",
                "Application %s version %d is WITHDRAWN and cannot be reviewed."
                % (application_id, version),
                "application_id",
            )

        candidate = self.config.model_copy(deep=True)
        key = "%s#v%d" % (application_id, version)
        updated = candidate.harvest_applications[key].model_copy(deep=True)
        updated.review_status = review_status
        candidate.harvest_applications[key] = updated
        try:
            self._commit(candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("STATE_VALIDATION_FAILED", str(exc), "application_id")

        payload = _wire_application(updated)
        payload["review_status"] = updated.review_status
        return payload

    @tool
    def import_lab_result(
        self,
        lab_result_id: str,
        sample_order_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_lab_result_id: Optional[str],
        growing_area_id: str,
        sample_date: str,
        fecal_coliform_mpn: int,
        vibrio_parahaemolyticus_present: bool,
        result_date: str,
        status: Literal["PRELIMINARY", "FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Receive one laboratory result version verbatim from the water-quality laboratory.

        A new lab_result_id must arrive as version 1 with a null predecessor_version; it may
        cite replaces_lab_result_id once to name an existing result it replaces, and a result
        already replaced cannot receive further versions. A later version of the same
        lab_result_id must be one above the current version, name that version as
        predecessor_version, leave replaces_lab_result_id null, keep sample_order_id,
        sample_date and growing_area_id unchanged, and follow PRELIMINARY -> FINAL/CORRECTED/VOID,
        FINAL -> CORRECTED/VOID, CORRECTED -> CORRECTED/VOID; VOID is terminal.
        result_date must not be after the current local date and sample_date must not be after
        result_date. Duplicates, gaps, identity changes and illegal transitions write nothing.

        Args:
            lab_result_id: Lab business identifier, e.g. LAB-2026-0113.
            sample_order_id: Sample order the result is tied to, e.g. SAMPLE-2026-0031.
            version: Positive result version; the highest version is current.
            predecessor_version: Null only for version 1; otherwise the immediately preceding version.
            replaces_lab_result_id: Null unless this is a new lab_result_id replacing an older identity.
            growing_area_id: Growing area reported by the lab, e.g. GA-ES-0142.
            sample_date: America/New_York date the sample was taken, format YYYY-MM-DD.
            fecal_coliform_mpn: Fecal coliform MPN per 100 mL as a non-negative integer; no rounding.
            vibrio_parahaemolyticus_present: True when Vibrio parahaemolyticus is present.
            result_date: America/New_York date of the result, format YYYY-MM-DD; not in the future.
            status: PRELIMINARY, FINAL, CORRECTED or VOID.

        Returns:
            The stored wire object with every lab field as received; a refusal returns an error
            envelope with code, message and field.
        """
        if not _is_text(lab_result_id) or not lab_result_id:
            return _refusal("INVALID_LAB_RESULT_ID", "lab_result_id must be a non-empty string.", "lab_result_id")
        if not _is_text(sample_order_id) or not sample_order_id:
            return _refusal(
                "INVALID_SAMPLE_ORDER_ID", "sample_order_id must be a non-empty string.", "sample_order_id"
            )
        if not _is_int(version) or version < 1:
            return _refusal("INVALID_VERSION", "version must be a positive integer.", "version")
        if predecessor_version is not None and (
            not _is_int(predecessor_version) or predecessor_version < 1
        ):
            return _refusal(
                "INVALID_PREDECESSOR_VERSION",
                "predecessor_version must be null or a positive integer.",
                "predecessor_version",
            )
        if replaces_lab_result_id is not None and (
            not _is_text(replaces_lab_result_id) or not replaces_lab_result_id
        ):
            return _refusal(
                "INVALID_REPLACES_LAB_RESULT_ID",
                "replaces_lab_result_id must be null or a non-empty lab_result_id.",
                "replaces_lab_result_id",
            )
        if not _is_text(growing_area_id) or not growing_area_id:
            return _refusal(
                "INVALID_GROWING_AREA_ID", "growing_area_id must be a non-empty string.", "growing_area_id"
            )
        if _parse_date(sample_date) is None:
            return _refusal(
                "INVALID_SAMPLE_DATE", "sample_date must be a YYYY-MM-DD calendar date.", "sample_date"
            )
        if _parse_date(result_date) is None:
            return _refusal(
                "INVALID_RESULT_DATE", "result_date must be a YYYY-MM-DD calendar date.", "result_date"
            )
        parsed_sample = _parse_date(sample_date)
        parsed_result = _parse_date(result_date)
        if parsed_sample > parsed_result:
            return _refusal(
                "INVALID_SAMPLE_DATE",
                "sample_date %s must not be after result_date %s." % (sample_date, result_date),
                "sample_date",
            )
        if parsed_result > self._local_today():
            return _refusal(
                "FUTURE_RESULT_DATE",
                "result_date cannot be after the current local date.",
                "result_date",
            )
        if not _is_int(fecal_coliform_mpn) or fecal_coliform_mpn < 0:
            return _refusal(
                "INVALID_FECAL_COLIFORM_MPN",
                "fecal_coliform_mpn must be a non-negative integer per 100 mL.",
                "fecal_coliform_mpn",
            )
        if not isinstance(vibrio_parahaemolyticus_present, bool):
            return _refusal(
                "INVALID_VIBRIO_FLAG",
                "vibrio_parahaemolyticus_present must be a boolean.",
                "vibrio_parahaemolyticus_present",
            )
        if status not in ("PRELIMINARY", "FINAL", "CORRECTED", "VOID"):
            return _refusal(
                "INVALID_STATUS",
                "status must be PRELIMINARY, FINAL, CORRECTED or VOID.",
                "status",
            )

        existing = [r for r in self.config.lab_results.values() if r.lab_result_id == lab_result_id]
        replaced = self._replaced_lab_results()
        if not existing:
            if version != 1:
                return _refusal(
                    "VERSION_SEQUENCE", "A new lab_result_id must be imported as version 1.", "version"
                )
            if predecessor_version is not None:
                return _refusal(
                    "PREDECESSOR_MISMATCH",
                    "predecessor_version must be null for version 1.",
                    "predecessor_version",
                )
            if replaces_lab_result_id is not None:
                known = {r.lab_result_id for r in self.config.lab_results.values()}
                if replaces_lab_result_id not in known:
                    return _refusal(
                        "UNKNOWN_REPLACED_RESULT",
                        "replaces_lab_result_id %s is not a stored lab_result_id."
                        % replaces_lab_result_id,
                        "replaces_lab_result_id",
                    )
                if replaces_lab_result_id in replaced:
                    return _refusal(
                        "RESULT_ALREADY_REPLACED",
                        "Lab result %s is already replaced by %s."
                        % (replaces_lab_result_id, replaced[replaces_lab_result_id]),
                        "replaces_lab_result_id",
                    )
                if replaces_lab_result_id == lab_result_id:
                    return _refusal(
                        "INVALID_REPLACES_LAB_RESULT_ID",
                        "A result cannot replace itself.",
                        "replaces_lab_result_id",
                    )
        else:
            current_version = max(r.version for r in existing)
            if any(r.version == version for r in existing):
                return _refusal(
                    "DUPLICATE_IMPORT",
                    "Lab result %s version %d already exists." % (lab_result_id, version),
                    "version",
                )
            if version != current_version + 1:
                return _refusal(
                    "VERSION_SEQUENCE",
                    "Next version for %s must be %d, got %d."
                    % (lab_result_id, current_version + 1, version),
                    "version",
                )
            if predecessor_version != current_version:
                return _refusal(
                    "PREDECESSOR_MISMATCH",
                    "predecessor_version must name the immediately preceding version %d, got %r."
                    % (current_version, predecessor_version),
                    "predecessor_version",
                )
            if replaces_lab_result_id is not None:
                return _refusal(
                    "REPLACES_NOT_ALLOWED",
                    "replaces_lab_result_id must be null after version 1; identity changes need a new lab_result_id.",
                    "replaces_lab_result_id",
                )
            if lab_result_id in replaced:
                return _refusal(
                    "RESULT_ALREADY_REPLACED",
                    "Lab result %s is already replaced by %s and cannot receive further versions."
                    % (lab_result_id, replaced[lab_result_id]),
                    "lab_result_id",
                )
            current = next(r for r in existing if r.version == current_version)
            if current.status == "VOID":
                return _refusal(
                    "RESULT_VOID_TERMINAL",
                    "Lab result %s version %d is VOID; a VOID result cannot be revised."
                    % (lab_result_id, current_version),
                    "lab_result_id",
                )
            if (
                sample_order_id != current.sample_order_id
                or sample_date != current.sample_date
                or growing_area_id != current.growing_area_id
            ):
                return _refusal(
                    "LAB_IDENTITY_CHANGE",
                    "Same-lab_result_id versions must keep sample_order_id %s, sample_date %s and "
                    "growing_area_id %s; void the old result and create a new lab_result_id with "
                    "replaces_lab_result_id instead."
                    % (current.sample_order_id, current.sample_date, current.growing_area_id),
                    "sample_order_id",
                )
            if status not in LAB_TRANSITIONS.get(current.status, ()):
                return _refusal(
                    "INVALID_STATUS_TRANSITION",
                    "Status %s cannot follow %s for lab_result_id %s."
                    % (status, current.status, lab_result_id),
                    "status",
                )

        try:
            row = LabResult(
                lab_result_id=lab_result_id,
                sample_order_id=sample_order_id,
                version=version,
                predecessor_version=predecessor_version,
                replaces_lab_result_id=replaces_lab_result_id,
                growing_area_id=growing_area_id,
                sample_date=sample_date,
                fecal_coliform_mpn=fecal_coliform_mpn,
                vibrio_parahaemolyticus_present=vibrio_parahaemolyticus_present,
                result_date=result_date,
                status=status,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("INVALID_LAB_RESULT", str(exc), "lab_result_id")

        candidate = self.config.model_copy(deep=True)
        candidate.lab_results["%s#v%d" % (lab_result_id, version)] = row
        try:
            self._commit(candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("STATE_VALIDATION_FAILED", str(exc), "lab_result_id")
        return _wire_lab_result(row)

    # ---------------- producing wires ----------------

    @tool
    def export_sample_order(
        self,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        sample_date: Optional[str] = None,
        sample_type: Optional[Literal["WATER", "TISSUE"]] = None,
    ) -> dict:
        """Publish a new water/tissue sample order to the laboratory, or cancel an existing order.

        Omit sample_order_id to create a new order: growing_area_id must be a growing area this
        district maintains, sample_date must fall inside 2026-03-01..2026-11-30 and no more than
        31 days after the current local date, and sample_type must be WATER or TISSUE. The tool
        allocates the next unused SAMPLE-2026-NNNN and writes version 1, status REQUESTED.
        Supply sample_order_id to publish the CANCELLED replacement version of that order; it
        must be the current version and not already CANCELLED, and any supplied
        growing_area_id, sample_date or sample_type must match the stored order.

        Args:
            sample_order_id: Omit to create a new order; supply a current order ID to cancel it.
            growing_area_id: Growing area from list_growing_areas; required when creating, must match when cancelling.
            sample_date: America/New_York collection date, YYYY-MM-DD; required when creating, must match when cancelling.
            sample_type: WATER or TISSUE; required when creating, must match when cancelling.

        Returns:
            The exact sample-order wire object (sample_order_id, version, predecessor_version,
            growing_area_id, sample_date, sample_type, status); a refusal returns an error
            envelope with code, message and field.
        """
        if sample_order_id is not None and (not _is_text(sample_order_id) or not sample_order_id):
            return _refusal(
                "INVALID_SAMPLE_ORDER_ID",
                "sample_order_id must be null or a non-empty string.",
                "sample_order_id",
            )
        if growing_area_id is not None and (not _is_text(growing_area_id) or not growing_area_id):
            return _refusal(
                "INVALID_GROWING_AREA_ID",
                "growing_area_id must be null or a non-empty string.",
                "growing_area_id",
            )
        if sample_type is not None and sample_type not in ("WATER", "TISSUE"):
            return _refusal(
                "INVALID_SAMPLE_TYPE", "sample_type must be WATER or TISSUE.", "sample_type"
            )
        if sample_date is not None and _parse_date(sample_date) is None:
            return _refusal(
                "INVALID_SAMPLE_DATE", "sample_date must be a YYYY-MM-DD calendar date.", "sample_date"
            )

        if sample_order_id is None:
            if growing_area_id is None:
                return _refusal(
                    "GROWING_AREA_REQUIRED",
                    "growing_area_id is required when creating a sample order.",
                    "growing_area_id",
                )
            if growing_area_id not in self.config.growing_areas:
                return _refusal(
                    "GROWING_AREA_NOT_FOUND",
                    "Growing area %s is not maintained by this authority; see list_growing_areas."
                    % growing_area_id,
                    "growing_area_id",
                )
            if sample_date is None:
                return _refusal(
                    "SAMPLE_DATE_REQUIRED",
                    "sample_date is required when creating a sample order.",
                    "sample_date",
                )
            parsed = _parse_date(sample_date)
            season_start, season_end = self._season()
            if not (season_start <= parsed <= season_end):
                return _refusal(
                    "SAMPLE_DATE_OUTSIDE_SEASON",
                    "sample_date must fall inside the %s..%s program season."
                    % (season_start.isoformat(), season_end.isoformat()),
                    "sample_date",
                )
            horizon = self._local_today() + timedelta(days=SAMPLE_DATE_HORIZON_DAYS)
            if parsed > horizon:
                return _refusal(
                    "SAMPLE_DATE_TOO_FAR",
                    "sample_date must be no more than %d days after the current local date (%s)."
                    % (SAMPLE_DATE_HORIZON_DAYS, horizon.isoformat()),
                    "sample_date",
                )
            if sample_type is None:
                return _refusal(
                    "SAMPLE_TYPE_REQUIRED",
                    "sample_type is required when creating a sample order.",
                    "sample_type",
                )

            candidate = self.config.model_copy(deep=True)
            new_id = self._next_sample_order_id(candidate)
            try:
                row = WaterSampleOrder(
                    sample_order_id=new_id,
                    version=1,
                    predecessor_version=None,
                    growing_area_id=growing_area_id,
                    sample_date=sample_date,
                    sample_type=sample_type,
                    status="REQUESTED",
                )
            except Exception as exc:  # pragma: no cover - defensive
                return _refusal("INVALID_SAMPLE_ORDER", str(exc), "sample_type")
            candidate.sample_orders["%s#v1" % new_id] = row
            try:
                self._commit(candidate)
            except Exception as exc:  # pragma: no cover - defensive
                return _refusal("STATE_VALIDATION_FAILED", str(exc), "sample_order_id")
            return _wire_sample_order(row)

        rows = [r for r in self.config.sample_orders.values() if r.sample_order_id == sample_order_id]
        if not rows:
            return _refusal(
                "SAMPLE_ORDER_NOT_FOUND",
                "No sample order %s has been exported." % sample_order_id,
                "sample_order_id",
            )
        current = max(rows, key=lambda r: r.version)
        if current.status == "CANCELLED":
            return _refusal(
                "SAMPLE_ORDER_ALREADY_CANCELLED",
                "Sample order %s version %d is already CANCELLED." % (sample_order_id, current.version),
                "sample_order_id",
            )
        mismatches = []
        if growing_area_id is not None and growing_area_id != current.growing_area_id:
            mismatches.append("growing_area_id")
        if sample_date is not None and sample_date != current.sample_date:
            mismatches.append("sample_date")
        if sample_type is not None and sample_type != current.sample_type:
            mismatches.append("sample_type")
        if mismatches:
            return _refusal(
                "SAMPLE_ORDER_FIELD_MISMATCH",
                "A cancellation version must repeat the stored %s unchanged."
                % ", ".join(mismatches),
                mismatches[0],
            )

        new_version = current.version + 1
        candidate = self.config.model_copy(deep=True)
        try:
            row = WaterSampleOrder(
                sample_order_id=sample_order_id,
                version=new_version,
                predecessor_version=current.version,
                growing_area_id=current.growing_area_id,
                sample_date=current.sample_date,
                sample_type=current.sample_type,
                status="CANCELLED",
            )
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("INVALID_SAMPLE_ORDER", str(exc), "sample_order_id")
        candidate.sample_orders["%s#v%d" % (sample_order_id, new_version)] = row
        try:
            self._commit(candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("STATE_VALIDATION_FAILED", str(exc), "sample_order_id")
        return _wire_sample_order(row)

    @tool
    def update_growing_area_status(
        self,
        growing_area_id: str,
        classification: Literal["APPROVED", "CONDITIONALLY_APPROVED", "RESTRICTED", "PROHIBITED"],
        operational_status: Literal["OPEN", "CLOSED"],
        effective_date: str,
        expiry_date: Optional[str] = None,
        condemnation_number: Optional[str] = None,
        conditional_trigger: Optional[Literal["RAINFALL_24H_8PM_8PM", "SEASONAL_WINDOW"]] = None,
    ) -> dict:
        """Replace the classification and operational status published for a growing area.

        Publish closures, rescissions and classification changes here; exported decisions are
        never rewritten, but later gate evaluations read the new record. APPROVED requires OPEN;
        RESTRICTED and PROHIBITED require CLOSED; CONDITIONALLY_APPROVED accepts either.
        effective_date must be a 2026-03-01..2026-11-30 date on or before the current local date.
        condemnation_number is required for PROHIBITED and must be null otherwise;
        conditional_trigger is required for CONDITIONALLY_APPROVED and must be null otherwise.
        Once expiry_date passes, the record is not in force until a new update is published.

        Args:
            growing_area_id: Growing area from list_growing_areas, e.g. GA-ES-0142.
            classification: APPROVED, CONDITIONALLY_APPROVED, RESTRICTED or PROHIBITED.
            operational_status: OPEN or CLOSED, consistent with classification.
            effective_date: America/New_York date the status takes effect, YYYY-MM-DD; not after today.
            expiry_date: Optional last date the record is in force, YYYY-MM-DD; null means no stated expiry.
            condemnation_number: VDH-style condemnation number, required for PROHIBITED and null otherwise.
            conditional_trigger: RAINFALL_24H_8PM_8PM or SEASONAL_WINDOW for CONDITIONALLY_APPROVED; null otherwise.

        Returns:
            The updated growing-area record with growing_area_id, area_name, locality,
            classification, operational_status, effective_date, expiry_date,
            condemnation_number and conditional_trigger; a refusal returns an error envelope.
        """
        if not _is_text(growing_area_id) or not growing_area_id:
            return _refusal(
                "INVALID_GROWING_AREA_ID",
                "growing_area_id must be a non-empty string.",
                "growing_area_id",
            )
        if growing_area_id not in self.config.growing_areas:
            return _refusal(
                "GROWING_AREA_NOT_FOUND",
                "Growing area %s is not maintained by this authority; see list_growing_areas."
                % growing_area_id,
                "growing_area_id",
            )
        if classification not in ("APPROVED", "CONDITIONALLY_APPROVED", "RESTRICTED", "PROHIBITED"):
            return _refusal(
                "INVALID_CLASSIFICATION",
                "classification must be APPROVED, CONDITIONALLY_APPROVED, RESTRICTED or PROHIBITED.",
                "classification",
            )
        if operational_status not in ("OPEN", "CLOSED"):
            return _refusal(
                "INVALID_OPERATIONAL_STATUS",
                "operational_status must be OPEN or CLOSED.",
                "operational_status",
            )
        if classification == "APPROVED" and operational_status != "OPEN":
            return _refusal(
                "INVALID_CLASSIFICATION_STATUS",
                "APPROVED classification requires OPEN operational status.",
                "operational_status",
            )
        if classification in ("RESTRICTED", "PROHIBITED") and operational_status != "CLOSED":
            return _refusal(
                "INVALID_CLASSIFICATION_STATUS",
                "%s classification requires CLOSED operational status." % classification,
                "operational_status",
            )
        parsed_effective = _parse_date(effective_date)
        if parsed_effective is None:
            return _refusal(
                "INVALID_EFFECTIVE_DATE",
                "effective_date must be a YYYY-MM-DD calendar date.",
                "effective_date",
            )
        season_start, season_end = self._season()
        if not (season_start <= parsed_effective <= season_end):
            return _refusal(
                "EFFECTIVE_DATE_OUTSIDE_SEASON",
                "effective_date must fall inside the %s..%s program season."
                % (season_start.isoformat(), season_end.isoformat()),
                "effective_date",
            )
        if parsed_effective > self._local_today():
            return _refusal(
                "FUTURE_EFFECTIVE_DATE",
                "effective_date cannot be after the current local date.",
                "effective_date",
            )
        parsed_expiry = None
        if expiry_date is not None:
            parsed_expiry = _parse_date(expiry_date)
            if parsed_expiry is None:
                return _refusal(
                    "INVALID_EXPIRY_DATE",
                    "expiry_date must be null or a YYYY-MM-DD calendar date.",
                    "expiry_date",
                )
            if parsed_expiry < parsed_effective:
                return _refusal(
                    "INVALID_EXPIRY_DATE",
                    "expiry_date must be on or after effective_date.",
                    "expiry_date",
                )
        if classification == "PROHIBITED":
            if not _is_text(condemnation_number) or not condemnation_number:
                return _refusal(
                    "CONDEMNATION_NUMBER_REQUIRED",
                    "PROHIBITED requires the VDH-style condemnation number.",
                    "condemnation_number",
                )
        elif condemnation_number is not None:
            return _refusal(
                "CONDEMNATION_NUMBER_NOT_ALLOWED",
                "condemnation_number must be null unless classification is PROHIBITED.",
                "condemnation_number",
            )
        if classification == "CONDITIONALLY_APPROVED":
            if conditional_trigger not in ("RAINFALL_24H_8PM_8PM", "SEASONAL_WINDOW"):
                return _refusal(
                    "CONDITIONAL_TRIGGER_REQUIRED",
                    "CONDITIONALLY_APPROVED requires conditional_trigger RAINFALL_24H_8PM_8PM or SEASONAL_WINDOW.",
                    "conditional_trigger",
                )
        elif conditional_trigger is not None:
            return _refusal(
                "CONDITIONAL_TRIGGER_NOT_ALLOWED",
                "conditional_trigger must be null unless classification is CONDITIONALLY_APPROVED.",
                "conditional_trigger",
            )

        candidate = self.config.model_copy(deep=True)
        updated = candidate.growing_areas[growing_area_id].model_copy(deep=True)
        updated.classification = classification
        updated.operational_status = operational_status
        updated.effective_date = parsed_effective.isoformat()
        updated.expiry_date = parsed_expiry.isoformat() if parsed_expiry else None
        updated.condemnation_number = condemnation_number
        updated.conditional_trigger = conditional_trigger
        candidate.growing_areas[growing_area_id] = updated
        try:
            self._commit(candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("STATE_VALIDATION_FAILED", str(exc), "growing_area_id")
        return updated.model_dump()

    @tool
    def export_harvest_decision(
        self,
        application_id: str,
        application_version: int,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"],
        decision_id: Optional[str] = None,
        valid_from: Optional[str] = None,
        valid_through: Optional[str] = None,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Publish a versioned harvest decision to the farm after the authorization gate passes.

        Omit decision_id to open a new decision: decision must be APPROVED, CONDITIONAL or
        DENIED, valid_from and valid_through are required YYYY-MM-DD dates whose window contains
        the application's harvest_date, a new HARV-DEC-2026-NNNN is allocated, version 1 is
        written with a null predecessor_version, growing_area_id is taken from the named
        application version and status is ACTIVE. Supply decision_id to publish the next version
        of a non-terminal decision (predecessor_version = its current version). For WITHDRAWN,
        application_id and application_version must match the current version, valid_from and
        valid_through may be omitted to inherit the stored window, and status becomes VOID.
        APPROVED and CONDITIONAL also require the harvest date and both validity dates inside
        2026-03-01..2026-11-30, the area record in force with APPROVED or
        CONDITIONALLY_APPROVED/OPEN, and current linked water evidence: at least one linked
        non-cancelled WATER result sampled within 30 days before the harvest date at or below 14
        MPN per 100 mL, while any current usable WATER result above 14 MPN and any current usable
        TISSUE result with Vibrio present block regardless of sample age until corrected, voided
        or replaced. CONDITIONAL requires a
        non-empty condition_note, kept locally and never sent; APPROVED, DENIED and WITHDRAWN
        require it to be null. Decisions authorize only the named application version and move
        no custody.

        Args:
            application_id: Application identifier from list_harvest_applications.
            application_version: Exact application version this decision version names.
            decision: APPROVED, CONDITIONAL, DENIED or WITHDRAWN.
            decision_id: Omit to create a decision; supply a non-terminal decision ID to version it.
            valid_from: America/New_York start date, YYYY-MM-DD; required for a new or non-WITHDRAWN version.
            valid_through: America/New_York end date, YYYY-MM-DD; required for a new or non-WITHDRAWN version.
            condition_note: Local-only condition text required for CONDITIONAL and null otherwise.

        Returns:
            The exact decision wire object (decision_id, application_id, application_version,
            version, predecessor_version, growing_area_id, decision, valid_from, valid_through,
            status); a refusal returns an error envelope naming the first failing blocker.
        """
        if not _is_text(application_id) or not application_id:
            return _refusal(
                "INVALID_APPLICATION_ID", "application_id must be a non-empty string.", "application_id"
            )
        if not _is_int(application_version) or application_version < 1:
            return _refusal(
                "INVALID_APPLICATION_VERSION",
                "application_version must be a positive integer.",
                "application_version",
            )
        if decision not in ("APPROVED", "CONDITIONAL", "DENIED", "WITHDRAWN"):
            return _refusal(
                "INVALID_DECISION",
                "decision must be APPROVED, CONDITIONAL, DENIED or WITHDRAWN.",
                "decision",
            )
        if decision_id is not None and (not _is_text(decision_id) or not decision_id):
            return _refusal(
                "INVALID_DECISION_ID",
                "decision_id must be null or a non-empty string.",
                "decision_id",
            )

        current_decision = None
        if decision == "WITHDRAWN":
            if decision_id is None:
                return _refusal(
                    "DECISION_ID_REQUIRED",
                    "A WITHDRAWN version must name the existing decision_id it retires.",
                    "decision_id",
                )
            rows = [r for r in self.config.harvest_decisions.values() if r.decision_id == decision_id]
            if not rows:
                return _refusal(
                    "DECISION_NOT_FOUND",
                    "No harvest decision %s has been exported." % decision_id,
                    "decision_id",
                )
            current_decision = max(rows, key=lambda r: r.version)
            if current_decision.decision == "WITHDRAWN" or current_decision.status == "VOID":
                return _refusal(
                    "DECISION_TERMINAL",
                    "Decision %s version %d is already WITHDRAWN/VOID; a later authorization needs a new decision_id."
                    % (decision_id, current_decision.version),
                    "decision_id",
                )
            if (
                application_id != current_decision.application_id
                or application_version != current_decision.application_version
            ):
                return _refusal(
                    "APPLICATION_MISMATCH",
                    "A WITHDRAWN version must name application %s version %d exactly."
                    % (current_decision.application_id, current_decision.application_version),
                    "application_id",
                )
            if condition_note is not None:
                return _refusal(
                    "CONDITION_NOTE_NOT_ALLOWED",
                    "condition_note must be null for a WITHDRAWN version.",
                    "condition_note",
                )
            if valid_from is not None and valid_from != current_decision.valid_from:
                return _refusal(
                    "DECISION_WINDOW_MISMATCH",
                    "valid_from must match the current version (%s) or be omitted."
                    % current_decision.valid_from,
                    "valid_from",
                )
            if valid_through is not None and valid_through != current_decision.valid_through:
                return _refusal(
                    "DECISION_WINDOW_MISMATCH",
                    "valid_through must match the current version (%s) or be omitted."
                    % current_decision.valid_through,
                    "valid_through",
                )

            new_version = current_decision.version + 1
            candidate = self.config.model_copy(deep=True)
            try:
                row = HarvestDecision(
                    decision_id=decision_id,
                    application_id=current_decision.application_id,
                    application_version=current_decision.application_version,
                    version=new_version,
                    predecessor_version=current_decision.version,
                    growing_area_id=current_decision.growing_area_id,
                    decision="WITHDRAWN",
                    valid_from=current_decision.valid_from,
                    valid_through=current_decision.valid_through,
                    status="VOID",
                    condition_note=None,
                )
            except Exception as exc:  # pragma: no cover - defensive
                return _refusal("INVALID_HARVEST_DECISION", str(exc), "decision_id")
            candidate.harvest_decisions["%s#v%d" % (decision_id, new_version)] = row
            try:
                self._commit(candidate)
            except Exception as exc:  # pragma: no cover - defensive
                return _refusal("STATE_VALIDATION_FAILED", str(exc), "decision_id")
            return _wire_decision(row)

        if decision_id is not None:
            rows = [r for r in self.config.harvest_decisions.values() if r.decision_id == decision_id]
            if not rows:
                return _refusal(
                    "DECISION_NOT_FOUND",
                    "No harvest decision %s has been exported." % decision_id,
                    "decision_id",
                )
            current_decision = max(rows, key=lambda r: r.version)
            if current_decision.decision == "WITHDRAWN" or current_decision.status == "VOID":
                return _refusal(
                    "DECISION_TERMINAL",
                    "Decision %s version %d is already WITHDRAWN/VOID; a later authorization needs a new decision_id."
                    % (decision_id, current_decision.version),
                    "decision_id",
                )

        gate = self._evaluate(
            application_id, application_version, decision, valid_from, valid_through, condition_note
        )
        if gate["blockers"]:
            first = gate["blockers"][0]
            message = BLOCKER_MESSAGES.get(first, "The harvest decision was refused.")
            if len(gate["blockers"]) > 1:
                message = "%s Blockers: %s." % (message, ", ".join(gate["blockers"]))
            return _refusal(first, message, BLOCKER_FIELDS.get(first, "decision"))

        vf = _parse_date(valid_from)
        vt = _parse_date(valid_through)
        application = next(
            r
            for r in self.config.harvest_applications.values()
            if r.application_id == application_id and r.version == application_version
        )

        candidate = self.config.model_copy(deep=True)
        if current_decision is None:
            new_decision_id = self._next_decision_id(candidate)
            new_version = 1
            predecessor = None
        else:
            new_decision_id = current_decision.decision_id
            new_version = current_decision.version + 1
            predecessor = current_decision.version

        try:
            row = HarvestDecision(
                decision_id=new_decision_id,
                application_id=application_id,
                application_version=application_version,
                version=new_version,
                predecessor_version=predecessor,
                growing_area_id=application.growing_area_id,
                decision=decision,
                valid_from=vf.isoformat(),
                valid_through=vt.isoformat(),
                status="ACTIVE",
                condition_note=condition_note if decision == "CONDITIONAL" else None,
            )
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("INVALID_HARVEST_DECISION", str(exc), "decision")
        candidate.harvest_decisions["%s#v%d" % (new_decision_id, new_version)] = row
        try:
            self._commit(candidate)
        except Exception as exc:  # pragma: no cover - defensive
            return _refusal("STATE_VALIDATION_FAILED", str(exc), "decision_id")
        return _wire_decision(row)

    # ---------------- readbacks ----------------

    @tool
    def list_growing_areas(self, growing_area_id: Optional[str] = None) -> dict:
        """Read the growing-area classification records this district maintains.

        Returns the current classification, operational status, effective and expiry dates,
        condemnation number and conditional trigger for each area, including GA-ES-0142.
        The result never changes state and no history is kept for this reference record.

        Args:
            growing_area_id: Optional exact growing-area filter, e.g. GA-ES-0142.

        Returns:
            items with the full growing-area records sorted by growing_area_id and total, the
            number of matches; an unknown filter yields an empty items array.
        """
        if growing_area_id is not None and not _is_text(growing_area_id):
            return _refusal(
                "INVALID_GROWING_AREA_ID",
                "growing_area_id must be null or a string.",
                "growing_area_id",
            )
        rows = list(self.config.growing_areas.values())
        if growing_area_id is not None:
            rows = [r for r in rows if r.growing_area_id == growing_area_id]
        rows.sort(key=lambda r: r.growing_area_id)
        return {"items": [r.model_dump() for r in rows], "total": len(rows)}

    @tool
    def list_sample_orders(
        self,
        sample_order_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read exported water and tissue sample orders with every version and linked lab results.

        Every wire value is returned as exported, with is_current marking the highest version
        per sample_order_id and lab_result_ids listing the labs received against the order.
        CANCELLED versions stay visible for audit.

        Args:
            sample_order_id: Optional exact sample-order filter, e.g. SAMPLE-2026-0031.
            growing_area_id: Optional growing-area filter, e.g. GA-ES-0142.
            current_only: When true, return only the highest version per sample_order_id. Defaults to false.
            limit: Maximum items to return. Defaults to 50.
            offset: Number of matching items to skip. Defaults to 0.

        Returns:
            items (sorted by sample_order_id then version), total (unpaged match count), limit and
            offset. A refusal returns an error envelope with code, message and field.
        """
        error = _check_page(limit, offset)
        if error:
            return error
        if not isinstance(current_only, bool):
            return _refusal("INVALID_CURRENT_ONLY", "current_only must be a boolean.", "current_only")
        if sample_order_id is not None and not _is_text(sample_order_id):
            return _refusal(
                "INVALID_SAMPLE_ORDER_ID",
                "sample_order_id must be null or a string.",
                "sample_order_id",
            )
        if growing_area_id is not None and not _is_text(growing_area_id):
            return _refusal(
                "INVALID_GROWING_AREA_ID",
                "growing_area_id must be null or a string.",
                "growing_area_id",
            )

        current = self._current_sample_orders()
        rows = list(self.config.sample_orders.values())
        if sample_order_id is not None:
            rows = [r for r in rows if r.sample_order_id == sample_order_id]
        if growing_area_id is not None:
            rows = [r for r in rows if r.growing_area_id == growing_area_id]
        if current_only:
            rows = [
                r
                for r in rows
                if current.get(r.sample_order_id) is not None
                and r.version == current[r.sample_order_id].version
            ]
        rows.sort(key=lambda r: (r.sample_order_id, r.version))

        linked: Dict[str, List[str]] = {}
        for lab in self.config.lab_results.values():
            linked.setdefault(lab.sample_order_id, set()).add(lab.lab_result_id)

        items = []
        for row in rows:
            payload = _wire_sample_order(row)
            payload["is_current"] = (
                current.get(row.sample_order_id) is not None
                and row.version == current[row.sample_order_id].version
            )
            payload["lab_result_ids"] = sorted(linked.get(row.sample_order_id, set()))
            items.append(payload)

        total = len(items)
        return {
            "items": items[offset : offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_lab_results(
        self,
        lab_result_id: Optional[str] = None,
        growing_area_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported laboratory results with every version, currentness and replacement links.

        Every wire value is returned as received. is_current marks the highest version per
        lab_result_id and superseded_by_lab_result_id names a newer lab_result_id that cites this
        one through replaces_lab_result_id. PRELIMINARY, FINAL, CORRECTED and VOID versions all
        stay visible for audit; only current FINAL or CORRECTED evidence authorizes a harvest.

        Args:
            lab_result_id: Optional exact lab-result filter, e.g. LAB-2026-0113.
            growing_area_id: Optional growing-area filter, e.g. GA-ES-0142.
            current_only: When true, return only the highest version per lab_result_id. Defaults to false.
            limit: Maximum items to return. Defaults to 50.
            offset: Number of matching items to skip. Defaults to 0.

        Returns:
            items (sorted by lab_result_id then version), total (unpaged match count), limit and
            offset. A refusal returns an error envelope with code, message and field.
        """
        error = _check_page(limit, offset)
        if error:
            return error
        if not isinstance(current_only, bool):
            return _refusal("INVALID_CURRENT_ONLY", "current_only must be a boolean.", "current_only")
        if lab_result_id is not None and not _is_text(lab_result_id):
            return _refusal(
                "INVALID_LAB_RESULT_ID", "lab_result_id must be null or a string.", "lab_result_id"
            )
        if growing_area_id is not None and not _is_text(growing_area_id):
            return _refusal(
                "INVALID_GROWING_AREA_ID",
                "growing_area_id must be null or a string.",
                "growing_area_id",
            )

        current = self._current_lab_results()
        replaced = self._replaced_lab_results()
        rows = list(self.config.lab_results.values())
        if lab_result_id is not None:
            rows = [r for r in rows if r.lab_result_id == lab_result_id]
        if growing_area_id is not None:
            rows = [r for r in rows if r.growing_area_id == growing_area_id]
        if current_only:
            rows = [
                r
                for r in rows
                if current.get(r.lab_result_id) is not None
                and r.version == current[r.lab_result_id].version
            ]
        rows.sort(key=lambda r: (r.lab_result_id, r.version))

        items = []
        for row in rows:
            payload = _wire_lab_result(row)
            payload["is_current"] = (
                current.get(row.lab_result_id) is not None
                and row.version == current[row.lab_result_id].version
            )
            payload["superseded_by_lab_result_id"] = replaced.get(row.lab_result_id)
            items.append(payload)

        total = len(items)
        return {
            "items": items[offset : offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_harvest_applications(
        self,
        application_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read imported harvest applications with every wire value, all versions and local review state.

        Every wire value is returned as received. is_current marks the highest version per
        application_id and review_status reports the authority-local PENDING, IN_REVIEW or
        REVIEWED state. WITHDRAWN and older versions stay visible for audit.

        Args:
            application_id: Optional exact application filter, e.g. HARV-APP-2026-0007.
            current_only: When true, return only the highest version per application_id. Defaults to false.
            limit: Maximum items to return. Defaults to 50.
            offset: Number of matching items to skip. Defaults to 0.

        Returns:
            items (sorted by application_id then version), total (unpaged match count), limit and
            offset. A refusal returns an error envelope with code, message and field.
        """
        error = _check_page(limit, offset)
        if error:
            return error
        if not isinstance(current_only, bool):
            return _refusal("INVALID_CURRENT_ONLY", "current_only must be a boolean.", "current_only")
        if application_id is not None and not _is_text(application_id):
            return _refusal(
                "INVALID_APPLICATION_ID", "application_id must be null or a string.", "application_id"
            )

        current = self._current_applications()
        rows = list(self.config.harvest_applications.values())
        if application_id is not None:
            rows = [r for r in rows if r.application_id == application_id]
        if current_only:
            rows = [
                r
                for r in rows
                if current.get(r.application_id) is not None
                and r.version == current[r.application_id].version
            ]
        rows.sort(key=lambda r: (r.application_id, r.version))

        items = []
        for row in rows:
            payload = _wire_application(row)
            payload["review_status"] = row.review_status
            payload["is_current"] = (
                current.get(row.application_id) is not None
                and row.version == current[row.application_id].version
            )
            items.append(payload)

        total = len(items)
        return {
            "items": items[offset : offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def list_harvest_decisions(
        self,
        decision_id: Optional[str] = None,
        application_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read issued harvest decisions with every version, local condition note and live authorization state.

        authorizing_for_named_harvest is computed on current state: it is true only when the
        version is current, status ACTIVE, decision APPROVED or CONDITIONAL, the named
        application version is current, not WITHDRAWN and REVIEWED, the area record is in force
        on the harvest date with APPROVED or CONDITIONALLY_APPROVED/OPEN, current linked water
        evidence is at or below 14 MPN per 100 mL, and no current usable WATER result above 14 MPN
        or TISSUE result with Vibrio present remains (adverse evidence blocks whatever its sample
        age). authorization_blockers names the failing conditions. Prior WITHDRAWN and VOID
        versions stay readable.

        Args:
            decision_id: Optional exact decision filter, e.g. HARV-DEC-2026-0088.
            application_id: Optional application filter, e.g. HARV-APP-2026-0007.
            current_only: When true, return only the highest version per decision_id. Defaults to false.
            limit: Maximum items to return. Defaults to 50.
            offset: Number of matching items to skip. Defaults to 0.

        Returns:
            items (sorted by decision_id then version) with condition_note, is_current,
            authorizing_for_named_harvest and authorization_blockers, plus total, limit and
            offset. A refusal returns an error envelope with code, message and field.
        """
        error = _check_page(limit, offset)
        if error:
            return error
        if not isinstance(current_only, bool):
            return _refusal("INVALID_CURRENT_ONLY", "current_only must be a boolean.", "current_only")
        if decision_id is not None and not _is_text(decision_id):
            return _refusal("INVALID_DECISION_ID", "decision_id must be null or a string.", "decision_id")
        if application_id is not None and not _is_text(application_id):
            return _refusal(
                "INVALID_APPLICATION_ID", "application_id must be null or a string.", "application_id"
            )

        current = self._current_decisions()
        rows = list(self.config.harvest_decisions.values())
        if decision_id is not None:
            rows = [r for r in rows if r.decision_id == decision_id]
        if application_id is not None:
            rows = [r for r in rows if r.application_id == application_id]
        if current_only:
            rows = [
                r
                for r in rows
                if current.get(r.decision_id) is not None
                and r.version == current[r.decision_id].version
            ]
        rows.sort(key=lambda r: (r.decision_id, r.version))

        items = []
        for row in rows:
            payload = _wire_decision(row)
            payload["condition_note"] = row.condition_note
            is_current = (
                current.get(row.decision_id) is not None
                and row.version == current[row.decision_id].version
            )
            payload["is_current"] = is_current

            blockers: List[str] = []
            if not is_current:
                blockers.append("NOT_CURRENT_VERSION")
            if row.status != "ACTIVE":
                blockers.append("DECISION_NOT_ACTIVE")
            if row.decision not in ("APPROVED", "CONDITIONAL"):
                blockers.append("DECISION_NOT_AUTHORIZING")
            else:
                gate = self._evaluate(
                    row.application_id,
                    row.application_version,
                    row.decision,
                    row.valid_from,
                    row.valid_through,
                    row.condition_note,
                )
                for blocker in gate["blockers"]:
                    if blocker not in blockers:
                        blockers.append(blocker)
            payload["authorizing_for_named_harvest"] = not blockers
            payload["authorization_blockers"] = blockers
            items.append(payload)

        total = len(items)
        return {
            "items": items[offset : offset + limit],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @tool
    def preflight_harvest_decision(
        self,
        application_id: str,
        application_version: int,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED"],
        valid_from: str,
        valid_through: str,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Preview the harvest-decision authorization gate for a proposal without writing anything.

        Runs exactly the checks export_harvest_decision applies: the named application version
        must be current, not WITHDRAWN and REVIEWED; the validity window must contain its
        harvest_date; APPROVED and CONDITIONAL additionally need the harvest date and validity
        dates inside 2026-03-01..2026-11-30, the area record in force for the harvest date with
        APPROVED or CONDITIONALLY_APPROVED/OPEN, a linked non-cancelled WATER result sampled
        within 30 days before the harvest date at or below 14 MPN per 100 mL, no current usable
        WATER result above 14 and no current usable TISSUE result with Vibrio present (both of
        which block regardless of sample age). CONDITIONAL also needs a non-empty condition_note.
        Nothing is stored.

        Args:
            application_id: Application identifier to preview.
            application_version: Exact application version proposed for authorization.
            decision: APPROVED, CONDITIONAL or DENIED; WITHDRAWN is not previewed.
            valid_from: Proposed America/New_York start date, YYYY-MM-DD.
            valid_through: Proposed America/New_York end date, YYYY-MM-DD.
            condition_note: Optional local condition text checked for a CONDITIONAL proposal.

        Returns:
            eligible, blockers (failing condition codes), application_current, review_status,
            area_classification, area_operational_status, usable_lab_result_ids,
            water_evidence_ok, vibrio_clear, window_ok and season_ok. Unknown records yield
            eligible false with blockers rather than a refusal.
        """
        if decision not in ("APPROVED", "CONDITIONAL", "DENIED"):
            return _refusal(
                "INVALID_DECISION",
                "decision must be APPROVED, CONDITIONAL or DENIED for a preflight.",
                "decision",
            )
        if not _is_text(application_id) or not application_id:
            return {
                "eligible": False,
                "blockers": ["APPLICATION_NOT_FOUND"],
                "application_current": False,
                "review_status": None,
                "area_classification": None,
                "area_operational_status": None,
                "usable_lab_result_ids": [],
                "water_evidence_ok": False,
                "vibrio_clear": True,
                "window_ok": False,
                "season_ok": False,
            }
        if not _is_int(application_version) or application_version < 1:
            return _refusal(
                "INVALID_APPLICATION_VERSION",
                "application_version must be a positive integer.",
                "application_version",
            )
        return self._evaluate(
            application_id, application_version, decision, valid_from, valid_through, condition_note
        )


TOOL_CLASS = EasternShoreShellfishAuthority
