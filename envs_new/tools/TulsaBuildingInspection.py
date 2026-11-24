"""City of Tulsa building-inspection desk for the Crosstown Arena foundation permit.

The inspector imports the contractor's versioned placement records and the structural
engineer's versioned acceptance determinations, then issues or voids versioned inspection
results against permit TUL-BP-2026-0451.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/Chicago")
PROJECT_ID = "TUL-ARENA-2026"
PERMIT_ID = "TUL-BP-2026-0451"
INITIAL_TIME = "2026-06-15T13:00:00+00:00"

PLACEMENT_STATUSES = ("SUBMITTED", "VOID")
DECISIONS = ("ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED")
INSPECTION_STATUSES = ("APPROVED", "CORRECTION_REQUIRED", "REJECTED", "VOID")
_STATUS_BY_DECISION = {
    "ACCEPTED": "APPROVED",
    "ACCEPTED_WITH_CONDITIONS": "CORRECTION_REQUIRED",
    "REJECTED": "REJECTED",
}

AUTHORING_POLICY = {
    "seed": ["/projects", "/permits", "/reference_entries"],
    "advance": [],
    "protected": [
        "/current_time",
        "/inspection_seq",
        "/placement_records",
        "/acceptance_determinations",
        "/inspection_results",
        "/projects/*/project_id",
        "/permits/*/permit_id",
    ],
    "collections": {
        "/projects": {"key": "project_id"},
        "/permits": {"key": "permit_id"},
        "/reference_entries": {"key": "reference_id"},
    },
}


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_utc(value: object, field_name: str) -> datetime:
    """Parse an ISO 8601 UTC timestamp; raise ValueError with an actionable message."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"{field_name} must be an ISO 8601 UTC timestamp such as 2026-07-16T16:00:00Z"
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"{field_name} received {value!r} is not a valid ISO 8601 UTC timestamp; "
            "use a UTC form such as 2026-07-16T16:00:00Z"
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ValueError(
            f"{field_name} received {value!r} must carry the UTC offset +00:00 or the Z designator"
        )
    return parsed.astimezone(timezone.utc)


def _error(code: str, message: str, field: Optional[str] = None, **extra: object) -> dict:
    error: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    error.update(extra)
    return {"success": False, "error": error}


def _placement_key(placement_id: str, placement_version: int) -> str:
    return f"{placement_id}@{placement_version}"


def _determination_key(determination_id: str, determination_version: int) -> str:
    return f"{determination_id}@{determination_version}"


def _inspection_key(inspection_id: str, inspection_version: int) -> str:
    return f"{inspection_id}@{inspection_version}"


def _placement_wire(rec: "PlacementRecord") -> dict:
    return {
        "placement_id": rec.placement_id,
        "placement_version": rec.placement_version,
        "placement_status": rec.placement_status,
        "project_id": rec.project_id,
        "permit_id": rec.permit_id,
        "mix_id": rec.mix_id,
        "pour_location": rec.pour_location,
        "placed_volume": rec.placed_volume,
        "unit": rec.unit,
        "placed_at": rec.placed_at,
        "acceptance_determination_id": rec.acceptance_determination_id,
        "acceptance_determination_version": rec.acceptance_determination_version,
        "current": rec.current,
    }


def _determination_wire(rec: "AcceptanceDetermination") -> dict:
    return {
        "determination_id": rec.determination_id,
        "determination_version": rec.determination_version,
        "project_id": rec.project_id,
        "report_id": rec.report_id,
        "report_version": rec.report_version,
        "pour_location": rec.pour_location,
        "decision": rec.decision,
        "conditions": rec.conditions,
        "effective_at": rec.effective_at,
        "current": rec.current,
    }


def _inspection_wire(rec: "InspectionResult") -> dict:
    return {
        "inspection_id": rec.inspection_id,
        "inspection_version": rec.inspection_version,
        "inspection_status": rec.inspection_status,
        "placement_id": rec.placement_id,
        "placement_version": rec.placement_version,
        "permit_id": rec.permit_id,
        "inspected_at": rec.inspected_at,
        "correction_due_date": rec.correction_due_date,
    }


def _wire_equal(existing: BaseModel, candidate: BaseModel, ignore: tuple) -> bool:
    left = existing.model_dump()
    right = candidate.model_dump()
    for field_name in ignore:
        left.pop(field_name, None)
        right.pop(field_name, None)
    return left == right


# --------------------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------------------
class Project(BaseModel):
    project_id: str = Field(default="", description="Project business identifier; fixed as TUL-ARENA-2026.")
    name: str = Field(default="", description="Project display name; fixed as Crosstown Arena Foundation.")
    city: str = Field(default="Tulsa", description="Project city; fixed as Tulsa.")
    state: str = Field(default="Oklahoma", description="Project state; fixed as Oklahoma.")
    country: str = Field(default="United States", description="Project country; fixed as United States.")
    time_zone: str = Field(default="America/Chicago", description="IANA time zone for calendar decisions; America/Chicago.")


class Permit(BaseModel):
    permit_id: str = Field(default="", description="Permit business identifier; fixed as TUL-BP-2026-0451.")
    project_id: str = Field(default="", description="Project this permit authorizes; fixed as TUL-ARENA-2026.")
    description: str = Field(default="", description="Permit description; fixed as City of Tulsa foundation permit.")
    work_type: str = Field(default="FOUNDATION", description="Permitted work category; FOUNDATION for this permit.")
    status: Literal["OPEN", "CLOSED"] = Field(default="OPEN", description="Permit state; OPEN for this reference record.")


class ReferenceAttributes(BaseModel):
    required_strength_psi: int = Field(default=0, ge=0, description="Required compressive strength in psi; 4000 for the foundation threshold.")
    break_age_days: int = Field(default=0, ge=0, description="Cylinder break age in whole days; 28 for the foundation threshold.")
    unit: str = Field(default="", description="Unit of the reported strength; psi.")


class ReferenceEntry(BaseModel):
    kind: Literal["MIX_DESIGN", "POUR_LOCATION", "TESTING_STANDARD", "ACCEPTANCE_THRESHOLD"] = Field(
        default="MIX_DESIGN", description="Reference category."
    )
    reference_id: str = Field(default="", description="Business identifier such as MD-17-2500 or ASTM-C39.")
    name: str = Field(default="", description="Human-readable reference name; empty string when none exists.")
    attributes: Optional[ReferenceAttributes] = Field(
        default=None, description="Category-specific values; only ACCEPTANCE_THRESHOLD carries attributes, null means an empty object."
    )


class PlacementRecord(BaseModel):
    placement_id: str = Field(default="", description="Contractor placement business identifier, preserved verbatim from the import wire.")
    placement_version: int = Field(default=1, ge=1, description="Immutable version number; the highest version per placement_id is current.")
    placement_status: Literal["SUBMITTED", "VOID"] = Field(default="SUBMITTED", description="SUBMITTED or VOID; a current VOID placement cannot support a non-void inspection result.")
    project_id: str = Field(default="", description="Project the placement belongs to.")
    permit_id: str = Field(default="", description="Permit the placement is submitted under.")
    mix_id: str = Field(default="", description="Ready-mix design identifier; preserved and read back.")
    pour_location: str = Field(default="", description="Placement location identifier; must match the cited determination.")
    placed_volume: float = Field(default=0.0, ge=0.0, description="Placed concrete volume in cubic yards; stored without conversion or rounding.")
    unit: str = Field(default="yd3", description="Volume unit; must be yd3.")
    placed_at: str = Field(default="", description="Placement event time as ISO 8601 UTC.")
    acceptance_determination_id: str = Field(default="", description="Exact engineer determination identifier the contractor relies on.")
    acceptance_determination_version: int = Field(default=1, ge=1, description="Exact determination version cited by the contractor.")
    current: bool = Field(default=False, description="Derived flag; true only for the highest placement_version of this placement_id.")


class AcceptanceDetermination(BaseModel):
    determination_id: str = Field(default="", description="Engineer determination business identifier, preserved verbatim from the import wire.")
    determination_version: int = Field(default=1, ge=1, description="Immutable version number; the highest version per determination_id is current.")
    project_id: str = Field(default="", description="Project the determination applies to.")
    report_id: str = Field(default="", description="Opaque strength-report identifier echoed by the engineer; not validated by the city.")
    report_version: int = Field(default=1, ge=1, description="Opaque strength-report version echoed by the engineer; not validated by the city.")
    pour_location: str = Field(default="", description="Determination pour location; must match the inspected placement.")
    decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"] = Field(
        default="ACCEPTED", description="ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED, or REVOKED; drives the inspection status mapping."
    )
    conditions: Optional[str] = Field(default=None, description="Condition text or null; null means no conditions are stated.")
    effective_at: str = Field(default="", description="Determination effective time as ISO 8601 UTC.")
    current: bool = Field(default=False, description="Derived flag; true only for the highest determination_version of this determination_id.")


class InspectionResult(BaseModel):
    inspection_id: str = Field(default="", description="City inspection business identifier in the IN-2026-#### form.")
    inspection_version: int = Field(default=1, ge=1, description="Immutable version number; the highest version per inspection_id is current.")
    inspection_status: Literal["APPROVED", "CORRECTION_REQUIRED", "REJECTED", "VOID"] = Field(
        default="APPROVED", description="APPROVED, CORRECTION_REQUIRED, REJECTED, or VOID; derived from the cited determination decision."
    )
    placement_id: str = Field(default="", description="Placement business identifier this inspection result applies to.")
    placement_version: int = Field(default=1, ge=1, description="Exact placement version inspected.")
    permit_id: str = Field(default="", description="Permit identifier derived from the city permit record.")
    inspected_at: str = Field(default="", description="Inspection event time as ISO 8601 UTC.")
    correction_due_date: Optional[str] = Field(default=None, description="America/Chicago calendar date (YYYY-MM-DD) when CORRECTION_REQUIRED; null otherwise.")
    relied_determination_id: str = Field(default="", description="Local linkage to the determination identifier used; not part of the wire.")
    relied_determination_version: int = Field(default=0, ge=0, description="Local linkage to the determination version used; not part of the wire.")
    local_correction_note: Optional[str] = Field(default=None, description="Local copy of the determination conditions for CORRECTION_REQUIRED; otherwise null and never on the wire.")
    current: bool = Field(default=False, description="Derived flag; true only for the highest inspection_version of this inspection_id.")


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Runtime clock as an ISO 8601 UTC timestamp; the only source of 'now'.")
    inspection_seq: int = Field(default=0, ge=0, description="Highest inspection sequence number issued for IN-2026-#### identifiers.")
    projects: Dict[str, Project] = Field(default_factory=dict, description="Seeded project reference rows keyed by project_id.")
    permits: Dict[str, Permit] = Field(default_factory=dict, description="Seeded city permit rows keyed by permit_id.")
    reference_entries: Dict[str, ReferenceEntry] = Field(default_factory=dict, description="Mix design, pour location, testing standard and threshold rows keyed by reference_id.")
    placement_records: Dict[str, PlacementRecord] = Field(default_factory=dict, description="Received placement-record versions keyed by placement_id@version.")
    acceptance_determinations: Dict[str, AcceptanceDetermination] = Field(default_factory=dict, description="Received determination versions keyed by determination_id@version.")
    inspection_results: Dict[str, InspectionResult] = Field(default_factory=dict, description="City inspection-result versions keyed by inspection_id@version.")


DATABASE_SCHEMA = [
    Project,
    Permit,
    ReferenceAttributes,
    ReferenceEntry,
    PlacementRecord,
    AcceptanceDetermination,
    InspectionResult,
    MainModel,
]


# --------------------------------------------------------------------------------------
# authoring hook
# --------------------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for seed/advance authoring. Pure; never mutates its inputs."""
    before = before or {}
    after = after or {}

    if mode == "advance":
        for path, label in (
            ("placement_records", "received placement records"),
            ("acceptance_determinations", "received acceptance determinations"),
            ("inspection_results", "issued inspection results"),
        ):
            if before.get(path) != after.get(path):
                raise ValueError(
                    f"advance mode may not write /{path}: {label} are created only by the public "
                    "import/export tools, never by an external effect"
                )

    projects = after.get("projects") or {}
    permits = after.get("permits") or {}

    for permit in permits.values():
        project_id = permit.get("project_id")
        if project_id not in projects:
            raise ValueError(
                f"permit {permit.get('permit_id')!r} references unknown project_id {project_id!r}; "
                f"seed a project row first, accepted project_ids: {sorted(projects) or [PROJECT_ID]!r}"
            )

    # Received peer records are stored verbatim: their project_id and permit_id are
    # contractor/engineer-supplied values that the city never rewrites at import time and
    # adjudicates at the inspection evidence gate (PROJECT_MISMATCH / PERMIT_MISMATCH).
    # Only the closed vocabularies this environment controls are checked here.
    for key, rec in (after.get("placement_records") or {}).items():
        label = f"placement {rec.get('placement_id')!r} version {rec.get('placement_version')}"
        if rec.get("unit") != "yd3":
            raise ValueError(
                f"{label} has unit {rec.get('unit')!r}; the only accepted unit is 'yd3'"
            )
        if rec.get("placement_status") not in PLACEMENT_STATUSES:
            raise ValueError(
                f"{label} has placement_status {rec.get('placement_status')!r}; "
                f"accepted: {list(PLACEMENT_STATUSES)!r}"
            )

    for key, det in (after.get("acceptance_determinations") or {}).items():
        label = f"determination {det.get('determination_id')!r} version {det.get('determination_version')}"
        if det.get("decision") not in DECISIONS:
            raise ValueError(
                f"{label} has decision {det.get('decision')!r}; accepted: {list(DECISIONS)!r}"
            )

    placements = after.get("placement_records") or {}
    for key, insp in (after.get("inspection_results") or {}).items():
        label = f"inspection {insp.get('inspection_id')!r} version {insp.get('inspection_version')}"
        linked = _placement_key(insp.get("placement_id"), insp.get("placement_version"))
        if linked not in placements:
            raise ValueError(
                f"{label} links to placement {linked!r}, which is not stored; the placement version must be "
                "received through import_placement_record before an inspection result references it"
            )
        if insp.get("permit_id") not in permits:
            raise ValueError(
                f"{label} references unknown permit_id {insp.get('permit_id')!r}; accepted permit_ids: "
                f"{sorted(permits) or [PERMIT_ID]!r}"
            )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class TulsaBuildingInspection:
    """City of Tulsa building-inspection desk for permit TUL-BP-2026-0451."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._seed_reference_data()

    # -- reference data -----------------------------------------------------------------
    def _seed_reference_data(self) -> None:
        if PROJECT_ID not in self.config.projects:
            self.config.projects[PROJECT_ID] = Project(
                project_id=PROJECT_ID,
                name="Crosstown Arena Foundation",
                city="Tulsa",
                state="Oklahoma",
                country="United States",
                time_zone="America/Chicago",
            )
        if PERMIT_ID not in self.config.permits:
            self.config.permits[PERMIT_ID] = Permit(
                permit_id=PERMIT_ID,
                project_id=PROJECT_ID,
                description="City of Tulsa foundation permit",
                work_type="FOUNDATION",
                status="OPEN",
            )
        defaults = [
            ReferenceEntry(kind="MIX_DESIGN", reference_id="MD-17-2500", name="4000 psi foundation mix"),
            ReferenceEntry(
                kind="POUR_LOCATION",
                reference_id="FOUNDATION-ZONE-B-TEST-PANEL",
                name="Arena foundation test panel B",
            ),
            ReferenceEntry(kind="TESTING_STANDARD", reference_id="ASTM-C39", name=""),
            ReferenceEntry(
                kind="ACCEPTANCE_THRESHOLD",
                reference_id="4000-PSI-28-DAY",
                name="",
                attributes=ReferenceAttributes(required_strength_psi=4000, break_age_days=28, unit="psi"),
            ),
        ]
        for entry in defaults:
            if entry.reference_id not in self.config.reference_entries:
                self.config.reference_entries[entry.reference_id] = entry

    # -- internal lookups ----------------------------------------------------------------
    def _permit(self) -> Optional[Permit]:
        permit = self.config.permits.get(PERMIT_ID)
        if permit is not None:
            return permit
        if not self.config.permits:
            return None
        return self.config.permits[sorted(self.config.permits)[0]]

    def _current_placement(self, placement_id: str) -> Optional[PlacementRecord]:
        best: Optional[PlacementRecord] = None
        for rec in self.config.placement_records.values():
            if rec.placement_id != placement_id:
                continue
            if best is None or rec.placement_version > best.placement_version:
                best = rec
        return best

    def _current_determination(self, determination_id: str) -> Optional[AcceptanceDetermination]:
        best: Optional[AcceptanceDetermination] = None
        for rec in self.config.acceptance_determinations.values():
            if rec.determination_id != determination_id:
                continue
            if best is None or rec.determination_version > best.determination_version:
                best = rec
        return best

    def _current_inspection(self, inspection_id: str) -> Optional[InspectionResult]:
        best: Optional[InspectionResult] = None
        for rec in self.config.inspection_results.values():
            if rec.inspection_id != inspection_id:
                continue
            if best is None or rec.inspection_version > best.inspection_version:
                best = rec
        return best

    def _commit(self, candidate: MainModel) -> None:
        self.config = MainModel(**candidate.model_dump())

    @staticmethod
    def _current_versions(records, id_attr: str, version_attr: str) -> Dict[str, int]:
        latest: Dict[str, int] = {}
        for rec in records:
            record_id = getattr(rec, id_attr)
            version = getattr(rec, version_attr)
            if record_id not in latest or version > latest[record_id]:
                latest[record_id] = version
        return latest

    # -- evidence gate -------------------------------------------------------------------
    def _gate(self, placement_id: str, placement_version: int, inspected_at: datetime) -> dict:
        checks: Dict[str, bool] = {
            "placement_current_submitted": False,
            "determination_held": False,
            "determination_current": False,
            "decision_supported": False,
            "project_match": False,
            "pour_location_match": False,
            "permit_match": False,
            "inspected_at_after_placement": False,
            "inspected_at_after_determination": False,
            "inspected_at_not_future": False,
        }
        blockers: List[dict] = []
        permit = self._permit()
        placement = self.config.placement_records.get(_placement_key(placement_id, placement_version))
        determination: Optional[AcceptanceDetermination] = None

        if placement is None:
            current = self._current_placement(placement_id)
            message = f"Placement record {placement_id} version {placement_version} is not held."
            if current is not None:
                message += f" The current version of {placement_id} is {current.placement_version}."
            blockers.append({"code": "PLACEMENT_MISSING", "field": "placement_id", "message": message})
        else:
            current = self._current_placement(placement_id)
            if current is not None and current.placement_version == placement_version:
                if placement.placement_status == "SUBMITTED":
                    checks["placement_current_submitted"] = True
                else:
                    blockers.append(
                        {
                            "code": "PLACEMENT_VOID",
                            "field": "placement_status",
                            "message": (
                                f"Placement record {placement_id} version {placement_version} is VOID and cannot "
                                "support a non-void inspection result; a current SUBMITTED placement version is required."
                            ),
                        }
                    )
            else:
                current_version = current.placement_version if current is not None else None
                blockers.append(
                    {
                        "code": "PLACEMENT_SUPERSEDED",
                        "field": "placement_version",
                        "message": (
                            f"Placement record {placement_id} version {placement_version} is not current"
                            + (f" (version {current_version} is current)" if current_version is not None else "")
                            + "; wait for a re-export citing the current determination version."
                        ),
                    }
                )

            determination = self.config.acceptance_determinations.get(
                _determination_key(
                    placement.acceptance_determination_id,
                    placement.acceptance_determination_version,
                )
            )
            current_determination = self._current_determination(placement.acceptance_determination_id)
            if determination is None:
                message = (
                    f"Acceptance determination {placement.acceptance_determination_id} version "
                    f"{placement.acceptance_determination_version} cited by placement {placement_id} version "
                    f"{placement_version} is not held."
                )
                if current_determination is not None:
                    message += (
                        f" The current version of {placement.acceptance_determination_id} is "
                        f"{current_determination.determination_version}."
                    )
                blockers.append(
                    {"code": "DETERMINATION_MISSING", "field": "acceptance_determination_id", "message": message}
                )
            elif (
                current_determination is not None
                and current_determination.determination_version == determination.determination_version
            ):
                checks["determination_held"] = True
                checks["determination_current"] = True
            else:
                checks["determination_held"] = True
                current_version = (
                    current_determination.determination_version if current_determination is not None else None
                )
                blockers.append(
                    {
                        "code": "DETERMINATION_SUPERSEDED",
                        "field": "acceptance_determination_version",
                        "message": (
                            f"Acceptance determination {determination.determination_id} version "
                            f"{determination.determination_version} is not current"
                            + (f" (version {current_version} is current)" if current_version is not None else "")
                            + "; a current placement version must cite the current determination version."
                        ),
                    }
                )

            if determination is not None:
                if determination.decision == "REVOKED":
                    blockers.append(
                        {
                            "code": "DETERMINATION_REVOKED",
                            "field": "decision",
                            "message": (
                                f"Acceptance determination {determination.determination_id} version "
                                f"{determination.determination_version} is REVOKED and cannot support an inspection result."
                            ),
                        }
                    )
                else:
                    checks["decision_supported"] = True

                if determination.pour_location == placement.pour_location:
                    checks["pour_location_match"] = True
                else:
                    blockers.append(
                        {
                            "code": "POUR_LOCATION_MISMATCH",
                            "field": "pour_location",
                            "message": (
                                f"Placement pour_location {placement.pour_location!r} does not match determination "
                                f"{determination.determination_id} version {determination.determination_version} "
                                f"pour_location {determination.pour_location!r}; the city cannot decide which peer record is correct."
                            ),
                        }
                    )

                expected_project = permit.project_id if permit is not None else PROJECT_ID
                if placement.project_id == expected_project == determination.project_id:
                    checks["project_match"] = True
                else:
                    blockers.append(
                        {
                            "code": "PROJECT_MISMATCH",
                            "field": "project_id",
                            "message": (
                                f"Placement project_id {placement.project_id!r} and determination project_id "
                                f"{determination.project_id!r} must both equal the permitted project {expected_project!r}."
                            ),
                        }
                    )

            if permit is None:
                blockers.append(
                    {
                        "code": "PERMIT_NOT_FOUND",
                        "field": "permit_id",
                        "message": f"The city permit record {PERMIT_ID!r} is not held, so no inspection result can be issued.",
                    }
                )
            elif placement.permit_id == permit.permit_id:
                checks["permit_match"] = True
            else:
                blockers.append(
                    {
                        "code": "PERMIT_MISMATCH",
                        "field": "permit_id",
                        "message": (
                            f"Placement permit_id {placement.permit_id!r} does not match the city permit "
                            f"{permit.permit_id!r}; the placement must be re-exported under the correct permit."
                        ),
                    }
                )

            try:
                placed_at = _parse_utc(placement.placed_at, "placed_at")
            except ValueError:
                placed_at = None
                blockers.append(
                    {
                        "code": "INVALID_STORED_TIMESTAMP",
                        "field": "placed_at",
                        "message": f"Placement {placement_id} version {placement_version} has an unparseable placed_at {placement.placed_at!r}.",
                    }
                )
            if placed_at is not None:
                if inspected_at >= placed_at:
                    checks["inspected_at_after_placement"] = True
                else:
                    blockers.append(
                        {
                            "code": "INSPECTED_BEFORE_PLACEMENT",
                            "field": "inspected_at",
                            "message": (
                                f"inspected_at is earlier than the placement placed_at {placement.placed_at}; "
                                "an inspection cannot precede the placement it inspects."
                            ),
                        }
                    )

            if determination is not None:
                try:
                    effective_at = _parse_utc(determination.effective_at, "effective_at")
                except ValueError:
                    effective_at = None
                    blockers.append(
                        {
                            "code": "INVALID_STORED_TIMESTAMP",
                            "field": "effective_at",
                            "message": (
                                f"Determination {determination.determination_id} version "
                                f"{determination.determination_version} has an unparseable effective_at."
                            ),
                        }
                    )
                if effective_at is not None:
                    if inspected_at >= effective_at:
                        checks["inspected_at_after_determination"] = True
                    else:
                        blockers.append(
                            {
                                "code": "INSPECTED_BEFORE_DETERMINATION",
                                "field": "inspected_at",
                                "message": (
                                    f"inspected_at is earlier than the relied determination effective_at "
                                    f"{determination.effective_at}; the engineer's determination must already exist."
                                ),
                            }
                        )

        try:
            now = _parse_utc(self.config.current_time, "current_time")
        except ValueError:
            now = None
            blockers.append(
                {
                    "code": "INVALID_STORED_TIMESTAMP",
                    "field": "current_time",
                    "message": f"current_time {self.config.current_time!r} is not an ISO 8601 UTC timestamp.",
                }
            )
        if now is not None:
            if inspected_at <= now:
                checks["inspected_at_not_future"] = True
            else:
                blockers.append(
                    {
                        "code": "INSPECTED_IN_FUTURE",
                        "field": "inspected_at",
                        "message": (
                            f"inspected_at is later than current_time {self.config.current_time}; "
                            "an inspection cannot be recorded before that time arrives."
                        ),
                    }
                )

        expected = _STATUS_BY_DECISION.get(determination.decision) if determination is not None else None
        return {
            "checks": checks,
            "blockers": blockers,
            "expected_inspection_status": expected,
            "requires_correction_due_date": expected == "CORRECTION_REQUIRED",
            "placement": placement,
            "determination": determination,
        }

    def _void_blocker(self, current: InspectionResult) -> Optional[str]:
        placement = self._current_placement(current.placement_id)
        if placement is not None:
            if placement.placement_status == "VOID":
                return None
            cited_current = self._current_determination(placement.acceptance_determination_id)
            if cited_current is not None and cited_current.decision in ("REJECTED", "REVOKED"):
                return None
            cited_exact = self.config.acceptance_determinations.get(
                _determination_key(
                    placement.acceptance_determination_id,
                    placement.acceptance_determination_version,
                )
            )
            if cited_exact is not None and cited_exact.decision in ("REJECTED", "REVOKED"):
                return None
        relied_current = self._current_determination(current.relied_determination_id)
        if relied_current is not None and relied_current.decision in ("REJECTED", "REVOKED"):
            return None
        return (
            f"Inspection {current.inspection_id} version {current.inspection_version} can be voided only when current "
            f"peer evidence for placement {current.placement_id!r} is non-authorizing: the current placement version is "
            "VOID, or the current acceptance determination cited by the placement or relied on by this inspection is "
            "REJECTED or REVOKED. The currently held evidence is still authorizing or unverifiable."
        )

    def _allocate_inspection_id(self) -> tuple:
        taken = {rec.inspection_id for rec in self.config.inspection_results.values()}
        number = self.config.inspection_seq + 1
        while f"IN-2026-{number:04d}" in taken:
            number += 1
        return number, f"IN-2026-{number:04d}"

    # -- imports -------------------------------------------------------------------------
    @tool
    def import_placement_record(
        self,
        placement_id: str,
        placement_version: int,
        placement_status: str,
        project_id: str,
        permit_id: str,
        mix_id: str,
        pour_location: str,
        placed_volume: float,
        unit: str,
        placed_at: str,
        acceptance_determination_id: str,
        acceptance_determination_version: int,
    ) -> dict:
        """Store one immutable version of the contractor's placement record exactly as exported.

        Receives the flat CrosstownBuilders placement payload with no wrapper and keeps every wire
        value verbatim; no local edit, delete or field substitution is possible. A higher
        placement_version supersedes earlier versions, a lower out-of-order version is stored as
        historical, and an identical re-import is refused without a write.

        Args:
            placement_id: Contractor placement business identifier from the wire.
            placement_version: Immutable version number for the placement_id; integer >= 1.
            placement_status: SUBMITTED or VOID.
            project_id: Project identifier from the wire; checked during inspection against TUL-ARENA-2026.
            permit_id: Permit identifier from the wire; checked during inspection against TUL-BP-2026-0451.
            mix_id: Ready-mix design identifier; stored and read back verbatim.
            pour_location: Placement location from the wire; must match the cited determination location.
            placed_volume: Placed volume in cubic yards as a JSON number; stored without rounding.
            unit: Volume unit; must be exactly yd3.
            placed_at: Placement event time as an ISO 8601 UTC timestamp.
            acceptance_determination_id: Exact engineer determination identifier cited by the contractor.
            acceptance_determination_version: Exact determination version cited; integer >= 1.

        Returns:
            The stored wire record plus current, or an error envelope with code DUPLICATE_IMPORT or
            VERSION_CONFLICT when that placement_id/version pair already exists.
        """
        if not isinstance(placement_id, str) or not placement_id.strip():
            return _error("INVALID_ARGUMENTS", "placement_id must be a non-empty string.", "placement_id")
        if not _is_int(placement_version) or placement_version < 1:
            return _error("INVALID_ARGUMENTS", "placement_version must be an integer >= 1.", "placement_version")
        if placement_status not in PLACEMENT_STATUSES:
            return _error(
                "INVALID_ARGUMENTS",
                f"placement_status must be one of {list(PLACEMENT_STATUSES)!r}.",
                "placement_status",
            )
        for field_name, value in (
            ("project_id", project_id),
            ("permit_id", permit_id),
            ("mix_id", mix_id),
            ("pour_location", pour_location),
            ("acceptance_determination_id", acceptance_determination_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("INVALID_ARGUMENTS", f"{field_name} must be a non-empty string.", field_name)
        if not isinstance(placed_volume, (int, float)) or isinstance(placed_volume, bool):
            return _error("INVALID_ARGUMENTS", "placed_volume must be a JSON number in cubic yards.", "placed_volume")
        volume = float(placed_volume)
        if volume != volume or volume in (float("inf"), float("-inf")):
            return _error("INVALID_ARGUMENTS", "placed_volume must be a finite number of cubic yards.", "placed_volume")
        if volume < 0:
            return _error("INVALID_ARGUMENTS", "placed_volume must not be negative.", "placed_volume")
        if unit != "yd3":
            return _error("INVALID_ARGUMENTS", f"unit must be exactly 'yd3'; received {unit!r}.", "unit")
        try:
            _parse_utc(placed_at, "placed_at")
        except ValueError as exc:
            return _error("INVALID_TIMESTAMP", str(exc), "placed_at")
        if not _is_int(acceptance_determination_version) or acceptance_determination_version < 1:
            return _error(
                "INVALID_ARGUMENTS",
                "acceptance_determination_version must be an integer >= 1.",
                "acceptance_determination_version",
            )

        candidate_rec = PlacementRecord(
            placement_id=placement_id,
            placement_version=placement_version,
            placement_status=placement_status,
            project_id=project_id,
            permit_id=permit_id,
            mix_id=mix_id,
            pour_location=pour_location,
            placed_volume=volume,
            unit=unit,
            placed_at=placed_at,
            acceptance_determination_id=acceptance_determination_id,
            acceptance_determination_version=acceptance_determination_version,
            current=False,
        )
        key = _placement_key(placement_id, placement_version)
        existing = self.config.placement_records.get(key)
        if existing is not None:
            if _wire_equal(existing, candidate_rec, ("current",)):
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Placement record {placement_id} version {placement_version} is already stored with identical values.",
                    "placement_version",
                )
            return _error(
                "VERSION_CONFLICT",
                (
                    f"Placement record {placement_id} version {placement_version} is already stored with different "
                    "values; a version number is never reused. Export the correction as a new version."
                ),
                "placement_version",
            )

        candidate = self.config.model_copy(deep=True)
        candidate.placement_records[key] = candidate_rec
        current_version = max(
            rec.placement_version
            for rec in candidate.placement_records.values()
            if rec.placement_id == placement_id
        )
        for rec in candidate.placement_records.values():
            if rec.placement_id == placement_id:
                rec.current = rec.placement_version == current_version
        self._commit(candidate)
        return _placement_wire(self.config.placement_records[key])

    @tool
    def import_acceptance_determination(
        self,
        determination_id: str,
        determination_version: int,
        project_id: str,
        report_id: str,
        report_version: int,
        pour_location: str,
        decision: Literal["ACCEPTED", "ACCEPTED_WITH_CONDITIONS", "REJECTED", "REVOKED"],
        conditions: Optional[str],
        effective_at: str,
    ) -> dict:
        """Store one immutable version of the structural engineer's acceptance determination.

        Receives the flat ArkansasRiverEngineering payload with no wrapper and keeps every wire
        value verbatim; report_id and report_version are opaque references the city cannot
        validate. ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED and REVOKED versions are all
        accepted, including a revocation or re-acceptance that arrives after an inspection result
        already exists, and out-of-order versions are stored as historical.

        Args:
            determination_id: Engineer determination business identifier from the wire.
            determination_version: Immutable version number for the determination_id; integer >= 1.
            project_id: Project identifier from the wire; checked during inspection against the placement.
            report_id: Opaque strength-report identifier echoed by the engineer; stored, not validated.
            report_version: Opaque strength-report version echoed by the engineer; integer >= 1.
            pour_location: Determination location; must match the inspected placement pour_location.
            decision: ACCEPTED, ACCEPTED_WITH_CONDITIONS, REJECTED, or REVOKED.
            conditions: Condition text, or null when no conditions are stated.
            effective_at: Determination effective time as an ISO 8601 UTC timestamp.

        Returns:
            The stored wire record plus current, or an error envelope with code DUPLICATE_IMPORT or
            VERSION_CONFLICT when that determination_id/version pair already exists.
        """
        if not isinstance(determination_id, str) or not determination_id.strip():
            return _error("INVALID_ARGUMENTS", "determination_id must be a non-empty string.", "determination_id")
        if not _is_int(determination_version) or determination_version < 1:
            return _error("INVALID_ARGUMENTS", "determination_version must be an integer >= 1.", "determination_version")
        for field_name, value in (
            ("project_id", project_id),
            ("report_id", report_id),
            ("pour_location", pour_location),
        ):
            if not isinstance(value, str) or not value.strip():
                return _error("INVALID_ARGUMENTS", f"{field_name} must be a non-empty string.", field_name)
        if not _is_int(report_version) or report_version < 1:
            return _error("INVALID_ARGUMENTS", "report_version must be an integer >= 1.", "report_version")
        if decision not in DECISIONS:
            return _error("INVALID_ARGUMENTS", f"decision must be one of {list(DECISIONS)!r}.", "decision")
        if conditions is not None and not isinstance(conditions, str):
            return _error("INVALID_ARGUMENTS", "conditions must be a string, or null when no conditions are stated.", "conditions")
        try:
            _parse_utc(effective_at, "effective_at")
        except ValueError as exc:
            return _error("INVALID_TIMESTAMP", str(exc), "effective_at")

        candidate_rec = AcceptanceDetermination(
            determination_id=determination_id,
            determination_version=determination_version,
            project_id=project_id,
            report_id=report_id,
            report_version=report_version,
            pour_location=pour_location,
            decision=decision,
            conditions=conditions,
            effective_at=effective_at,
            current=False,
        )
        key = _determination_key(determination_id, determination_version)
        existing = self.config.acceptance_determinations.get(key)
        if existing is not None:
            if _wire_equal(existing, candidate_rec, ("current",)):
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Acceptance determination {determination_id} version {determination_version} is already stored with identical values.",
                    "determination_version",
                )
            return _error(
                "VERSION_CONFLICT",
                (
                    f"Acceptance determination {determination_id} version {determination_version} is already stored "
                    "with different values; a version number is never reused. Export the correction as a new version."
                ),
                "determination_version",
            )

        candidate = self.config.model_copy(deep=True)
        candidate.acceptance_determinations[key] = candidate_rec
        current_version = max(
            rec.determination_version
            for rec in candidate.acceptance_determinations.values()
            if rec.determination_id == determination_id
        )
        for rec in candidate.acceptance_determinations.values():
            if rec.determination_id == determination_id:
                rec.current = rec.determination_version == current_version
        self._commit(candidate)
        return _determination_wire(self.config.acceptance_determinations[key])

    # -- preflight -----------------------------------------------------------------------
    @tool
    def preview_inspection_result(
        self,
        placement_id: str,
        placement_version: int,
        inspected_at: Optional[str] = None,
    ) -> dict:
        """Check, without writing, whether the peer evidence allows an inspection result.

        Evaluates the named placement version and the exact acceptance determination it cites:
        currentness of both, the placement being SUBMITTED, the determination decision being
        authorizing, permit/project/pour-location consistency, and the proposed inspection time
        being no earlier than placed_at and effective_at and no later than current_time.

        Args:
            placement_id: Placement business identifier to evaluate; from list_placement_records.
            placement_version: Exact placement version to evaluate; must be the current version for eligibility.
            inspected_at: Proposed inspection time as an ISO 8601 UTC timestamp; omit to evaluate at current_time.

        Returns:
            A read-only report with eligible, the expected_inspection_status (APPROVED,
            CORRECTION_REQUIRED or REJECTED), requires_correction_due_date, a checks object of
            booleans, and blockers naming the missing or stale peer record to recover from.
        """
        if not isinstance(placement_id, str) or not placement_id.strip():
            return _error("INVALID_ARGUMENTS", "placement_id must be a non-empty string.", "placement_id")
        if not _is_int(placement_version) or placement_version < 1:
            return _error("INVALID_ARGUMENTS", "placement_version must be an integer >= 1.", "placement_version")
        if inspected_at is None:
            evaluated_at = self.config.current_time
            try:
                inspected_dt = _parse_utc(evaluated_at, "current_time")
            except ValueError:
                return _error(
                    "INVALID_STATE",
                    f"current_time {self.config.current_time!r} is not an ISO 8601 UTC timestamp.",
                    "current_time",
                )
        else:
            if not isinstance(inspected_at, str):
                return _error("INVALID_TIMESTAMP", "inspected_at must be an ISO 8601 UTC timestamp string.", "inspected_at")
            evaluated_at = inspected_at
            try:
                inspected_dt = _parse_utc(inspected_at, "inspected_at")
            except ValueError as exc:
                return _error("INVALID_TIMESTAMP", str(exc), "inspected_at")

        gate = self._gate(placement_id, placement_version, inspected_dt)
        placement = gate["placement"]
        determination = gate["determination"]
        return {
            "eligible": not gate["blockers"],
            "placement_id": placement_id,
            "placement_version": placement_version,
            "determination_id": placement.acceptance_determination_id if placement is not None else None,
            "determination_version": placement.acceptance_determination_version if placement is not None else None,
            "decision": determination.decision if determination is not None else None,
            "expected_inspection_status": gate["expected_inspection_status"],
            "requires_correction_due_date": gate["requires_correction_due_date"],
            "inspected_at": evaluated_at,
            "checks": gate["checks"],
            "blockers": gate["blockers"],
        }

    # -- export --------------------------------------------------------------------------
    @tool
    def export_inspection_result(
        self,
        inspection_id: Optional[str] = None,
        placement_id: Optional[str] = None,
        placement_version: Optional[int] = None,
        inspected_at: Optional[str] = None,
        correction_due_date: Optional[str] = None,
        void: bool = False,
    ) -> dict:
        """Issue the next versioned inspection result to CrosstownBuilders, or void a current one.

        With void=false the exact current SUBMITTED placement and the exact current acceptance
        determination it cites must be held, mutually consistent (permit, project, pour location)
        and effective before inspected_at, which may not be later than current_time. The status is
        derived, never caller-supplied: ACCEPTED maps to APPROVED, ACCEPTED_WITH_CONDITIONS to
        CORRECTION_REQUIRED (which requires correction_due_date), REJECTED to REJECTED; REVOKED
        cannot support a non-void result. Supplying inspection_id issues a correction version of
        that lineage and may not move into or out of REJECTED; the evidence gate alone governs its
        inspected_at, so a wrongly recorded too-late time is repaired by an earlier truthful time.
        With void=true the current peer
        evidence must be non-authorizing and the new VOID version terminates the lineage.

        Args:
            inspection_id: Omit to create a new IN-2026-#### lineage at version 1; supply an existing, non-VOID inspection_id to add a correction version or, with void=true, the VOID version.
            placement_id: Placement to inspect; required when void=false and omitted when void=true.
            placement_version: Exact placement version to inspect; required when void=false and omitted when void=true.
            inspected_at: Inspection event time as an ISO 8601 UTC timestamp; required when void=false and omitted when void=true. On a correction version it may be earlier or later than an earlier version's time provided it is not before placed_at or effective_at and not after current_time; earlier versions stay readable.
            correction_due_date: America/Chicago calendar date (YYYY-MM-DD) strictly after the local inspected_at date; required only for CORRECTION_REQUIRED, otherwise null or omitted.
            void: Default false. Set true to retire the current version of inspection_id as VOID.

        Returns:
            The eight-key inspection-result wire record (inspection_id, inspection_version,
            inspection_status, placement_id, placement_version, permit_id, inspected_at,
            correction_due_date), or an atomic error envelope naming the blocker to resolve.
        """
        if not isinstance(void, bool):
            return _error(
                "INVALID_ARGUMENTS",
                "void must be a boolean; pass true to retire an inspection result and keep the default false to issue one.",
                "void",
            )

        if void:
            if not isinstance(inspection_id, str) or not inspection_id.strip():
                return _error(
                    "REQUIRED_FIELD",
                    "inspection_id is required when void=true; use list_inspection_results to find the current lineage.",
                    "inspection_id",
                )
            supplied = [
                name
                for name, value in (
                    ("placement_id", placement_id),
                    ("placement_version", placement_version),
                    ("inspected_at", inspected_at),
                    ("correction_due_date", correction_due_date),
                )
                if value is not None
            ]
            if supplied:
                return _error(
                    "INVALID_ARGUMENTS",
                    f"omit {', '.join(supplied)} when void=true; a VOID version copies the current version values.",
                    supplied[0],
                )
            current = self._current_inspection(inspection_id)
            if current is None:
                held = sorted({rec.inspection_id for rec in self.config.inspection_results.values()})
                return _error(
                    "INSPECTION_NOT_FOUND",
                    f"No inspection result with inspection_id {inspection_id!r} is held; held inspection_ids: {held!r}.",
                    "inspection_id",
                )
            if current.inspection_status == "VOID":
                return _error(
                    "INSPECTION_VOID",
                    (
                        f"Inspection {inspection_id} version {current.inspection_version} is already VOID; "
                        "a VOID version is terminal for that inspection_id."
                    ),
                    "inspection_id",
                )
            blocker = self._void_blocker(current)
            if blocker is not None:
                return _error("VOID_NOT_ALLOWED", blocker, "inspection_id")

            candidate = self.config.model_copy(deep=True)
            for rec in candidate.inspection_results.values():
                if rec.inspection_id == inspection_id:
                    rec.current = False
            new_rec = InspectionResult(
                inspection_id=inspection_id,
                inspection_version=current.inspection_version + 1,
                inspection_status="VOID",
                placement_id=current.placement_id,
                placement_version=current.placement_version,
                permit_id=current.permit_id,
                inspected_at=current.inspected_at,
                correction_due_date=None,
                relied_determination_id=current.relied_determination_id,
                relied_determination_version=current.relied_determination_version,
                local_correction_note=None,
                current=True,
            )
            key = _inspection_key(inspection_id, new_rec.inspection_version)
            candidate.inspection_results[key] = new_rec
            self._commit(candidate)
            return _inspection_wire(self.config.inspection_results[key])

        # ---- issuing (or correcting) a non-void result ---------------------------------
        missing = [
            name
            for name, value in (
                ("placement_id", placement_id),
                ("placement_version", placement_version),
                ("inspected_at", inspected_at),
            )
            if value is None
        ]
        if missing:
            return _error(
                "REQUIRED_FIELD",
                f"{', '.join(missing)} required when void=false; use list_placement_records to find the current placement version.",
                missing[0],
            )
        if not isinstance(placement_id, str) or not placement_id.strip():
            return _error("INVALID_ARGUMENTS", "placement_id must be a non-empty string.", "placement_id")
        if not _is_int(placement_version) or placement_version < 1:
            return _error("INVALID_ARGUMENTS", "placement_version must be an integer >= 1.", "placement_version")
        if not isinstance(inspected_at, str):
            return _error("INVALID_TIMESTAMP", "inspected_at must be an ISO 8601 UTC timestamp string.", "inspected_at")
        try:
            inspected_dt = _parse_utc(inspected_at, "inspected_at")
        except ValueError as exc:
            return _error("INVALID_TIMESTAMP", str(exc), "inspected_at")
        if inspection_id is not None and (not isinstance(inspection_id, str) or not inspection_id.strip()):
            return _error("INVALID_ARGUMENTS", "inspection_id must be a non-empty string when supplied.", "inspection_id")

        gate = self._gate(placement_id, placement_version, inspected_dt)
        if gate["blockers"]:
            first = gate["blockers"][0]
            return _error(
                first["code"],
                first["message"],
                first.get("field"),
                blockers=gate["blockers"],
            )

        placement = gate["placement"]
        determination = gate["determination"]
        expected = gate["expected_inspection_status"]
        if expected is None or placement is None or determination is None:
            return _error(
                "EVIDENCE_UNAVAILABLE",
                "The cited acceptance determination does not map to an inspection status; a held, current, authorizing determination is required.",
                "decision",
                blockers=gate["blockers"],
            )

        local_date = inspected_dt.astimezone(LOCAL_TZ).date()
        if expected == "CORRECTION_REQUIRED":
            if correction_due_date is None:
                return _error(
                    "CORRECTION_DUE_DATE_REQUIRED",
                    (
                        f"Determination {determination.determination_id} version {determination.determination_version} "
                        "is ACCEPTED_WITH_CONDITIONS, so the inspection status is CORRECTION_REQUIRED and "
                        "correction_due_date must be an America/Chicago calendar date (YYYY-MM-DD) strictly after the "
                        f"local inspection date {local_date.isoformat()}."
                    ),
                    "correction_due_date",
                )
            if not isinstance(correction_due_date, str):
                return _error(
                    "INVALID_CORRECTION_DUE_DATE",
                    "correction_due_date must be an America/Chicago calendar date in YYYY-MM-DD form.",
                    "correction_due_date",
                )
            try:
                due = date.fromisoformat(correction_due_date.strip())
            except ValueError:
                return _error(
                    "INVALID_CORRECTION_DUE_DATE",
                    (
                        f"correction_due_date received {correction_due_date!r} is not a calendar date in YYYY-MM-DD "
                        f"form; an example accepted value is a date strictly after {local_date.isoformat()}."
                    ),
                    "correction_due_date",
                )
            if due <= local_date:
                return _error(
                    "INVALID_CORRECTION_DUE_DATE",
                    (
                        f"correction_due_date must be strictly after the America/Chicago calendar date of inspected_at "
                        f"({local_date.isoformat()}); received {correction_due_date!r}."
                    ),
                    "correction_due_date",
                )
            due_value: Optional[str] = due.isoformat()
        else:
            if correction_due_date is not None:
                return _error(
                    "UNEXPECTED_CORRECTION_DUE_DATE",
                    (
                        f"correction_due_date must be null when the mapped inspection status is {expected}; only "
                        "CORRECTION_REQUIRED sets a correction date."
                    ),
                    "correction_due_date",
                )
            due_value = None

        permit = self._permit()
        permit_id = permit.permit_id if permit is not None else placement.permit_id
        note = determination.conditions if expected == "CORRECTION_REQUIRED" else None

        candidate = self.config.model_copy(deep=True)
        if inspection_id is None:
            number, new_id = self._allocate_inspection_id()
            version = 1
            candidate.inspection_seq = number
        else:
            current = self._current_inspection(inspection_id)
            if current is None:
                held = sorted({rec.inspection_id for rec in self.config.inspection_results.values()})
                return _error(
                    "INSPECTION_NOT_FOUND",
                    f"No inspection result with inspection_id {inspection_id!r} is held; held inspection_ids: {held!r}.",
                    "inspection_id",
                )
            if current.inspection_status == "VOID":
                return _error(
                    "INSPECTION_VOID",
                    (
                        f"Inspection {inspection_id} version {current.inspection_version} is VOID, which is terminal "
                        "for that inspection_id; issue a new inspection_id instead."
                    ),
                    "inspection_id",
                )
            if (current.inspection_status == "REJECTED") != (expected == "REJECTED"):
                return _error(
                    "DISPOSITION_CONFLICT",
                    (
                        f"Inspection {inspection_id} version {current.inspection_version} is "
                        f"{current.inspection_status}; APPROVED and CORRECTION_REQUIRED may correct each other, but "
                        "moving into or out of REJECTED requires a new inspection_id (omit inspection_id)."
                    ),
                    "inspection_id",
                )
            version = current.inspection_version + 1
            new_id = inspection_id
            for rec in candidate.inspection_results.values():
                if rec.inspection_id == inspection_id:
                    rec.current = False

        new_rec = InspectionResult(
            inspection_id=new_id,
            inspection_version=version,
            inspection_status=expected,
            placement_id=placement.placement_id,
            placement_version=placement.placement_version,
            permit_id=permit_id,
            inspected_at=inspected_at,
            correction_due_date=due_value,
            relied_determination_id=determination.determination_id,
            relied_determination_version=determination.determination_version,
            local_correction_note=note,
            current=True,
        )
        key = _inspection_key(new_id, version)
        candidate.inspection_results[key] = new_rec
        self._commit(candidate)
        return _inspection_wire(self.config.inspection_results[key])

    # -- readback ------------------------------------------------------------------------
    @staticmethod
    def _page(limit: object, offset: object) -> tuple:
        if not _is_int(limit) or limit < 1:
            return None, None, _error(
                "INVALID_ARGUMENTS", "limit must be an integer >= 1; it defaults to 50 and is capped at 200.", "limit"
            )
        if not _is_int(offset) or offset < 0:
            return None, None, _error("INVALID_ARGUMENTS", "offset must be an integer >= 0.", "offset")
        return min(limit, 200), offset, None

    @tool
    def list_placement_records(
        self,
        placement_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every received placement-record version with all wire values preserved.

        Read-only. Order is placement_id ascending, then placement_version ascending; each item
        carries every imported wire key plus current.

        Args:
            placement_id: Optional placement business identifier filter; omit to list all placements.
            current_only: When true, return only the highest version of each placement_id; default false returns history too.
            limit: Maximum rows to return; default 50, capped at 200.
            offset: Number of matching rows to skip; default 0.

        Returns:
            An object with items (wire records plus current) and the total matching the filter
            before pagination, plus the limit and offset applied.
        """
        if placement_id is not None and (not isinstance(placement_id, str) or not placement_id.strip()):
            return _error("INVALID_ARGUMENTS", "placement_id must be a non-empty string when supplied.", "placement_id")
        if not isinstance(current_only, bool):
            return _error("INVALID_ARGUMENTS", "current_only must be a boolean.", "current_only")
        page_limit, page_offset, failure = self._page(limit, offset)
        if failure is not None:
            return failure

        latest = self._current_versions(
            self.config.placement_records.values(), "placement_id", "placement_version"
        )
        rows = [
            rec
            for rec in self.config.placement_records.values()
            if placement_id is None or rec.placement_id == placement_id
        ]
        if current_only:
            rows = [rec for rec in rows if latest.get(rec.placement_id) == rec.placement_version]
        rows.sort(key=lambda rec: (rec.placement_id, rec.placement_version))
        total = len(rows)
        items = []
        for rec in rows[page_offset : page_offset + page_limit]:
            item = _placement_wire(rec)
            item["current"] = latest.get(rec.placement_id) == rec.placement_version
            items.append(item)
        return {
            "items": items,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def list_acceptance_determinations(
        self,
        determination_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every received acceptance-determination version with all wire values preserved.

        Read-only. Order is determination_id ascending, then determination_version ascending;
        each item carries every imported wire key plus current, so exact cited versions,
        decisions, conditions and effective times can be verified.

        Args:
            determination_id: Optional determination business identifier filter; omit to list all determinations.
            current_only: When true, return only the highest version of each determination_id; default false returns history too.
            limit: Maximum rows to return; default 50, capped at 200.
            offset: Number of matching rows to skip; default 0.

        Returns:
            An object with items (wire records plus current) and the total matching the filter
            before pagination, plus the limit and offset applied.
        """
        if determination_id is not None and (
            not isinstance(determination_id, str) or not determination_id.strip()
        ):
            return _error(
                "INVALID_ARGUMENTS", "determination_id must be a non-empty string when supplied.", "determination_id"
            )
        if not isinstance(current_only, bool):
            return _error("INVALID_ARGUMENTS", "current_only must be a boolean.", "current_only")
        page_limit, page_offset, failure = self._page(limit, offset)
        if failure is not None:
            return failure

        latest = self._current_versions(
            self.config.acceptance_determinations.values(), "determination_id", "determination_version"
        )
        rows = [
            rec
            for rec in self.config.acceptance_determinations.values()
            if determination_id is None or rec.determination_id == determination_id
        ]
        if current_only:
            rows = [rec for rec in rows if latest.get(rec.determination_id) == rec.determination_version]
        rows.sort(key=lambda rec: (rec.determination_id, rec.determination_version))
        total = len(rows)
        items = []
        for rec in rows[page_offset : page_offset + page_limit]:
            item = _determination_wire(rec)
            item["current"] = latest.get(rec.determination_id) == rec.determination_version
            items.append(item)
        return {
            "items": items,
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
        }

    def _evidence_state(self, rec: InspectionResult) -> tuple:
        """Derive evidence_current and stale_reason for one stored inspection version.

        The documented precedence is applied literally: a current REVOKED or REJECTED decision
        on the relied determination_id is reported as DETERMINATION_REVOKED or
        DETERMINATION_REJECTED even when the relied version has been superseded, and
        DETERMINATION_SUPERSEDED applies only when the relied version is no longer current and the
        current decision is ACCEPTED or ACCEPTED_WITH_CONDITIONS.
        """
        if rec.inspection_status == "VOID":
            return False, "INSPECTION_VOID"
        placement = self.config.placement_records.get(_placement_key(rec.placement_id, rec.placement_version))
        if placement is None:
            return False, "PLACEMENT_MISSING"
        current_placement = self._current_placement(rec.placement_id)
        if current_placement is not None and current_placement.placement_status == "VOID":
            return False, "PLACEMENT_VOID"
        if current_placement is None or current_placement.placement_version != rec.placement_version:
            return False, "PLACEMENT_SUPERSEDED"
        determination = self.config.acceptance_determinations.get(
            _determination_key(rec.relied_determination_id, rec.relied_determination_version)
        )
        if determination is None:
            return False, "DETERMINATION_MISSING"
        current_determination = self._current_determination(rec.relied_determination_id)
        if current_determination is not None and current_determination.decision == "REVOKED":
            return False, "DETERMINATION_REVOKED"
        relied_is_current = (
            current_determination is not None
            and current_determination.determination_version == rec.relied_determination_version
        )
        if (
            current_determination is not None
            and current_determination.decision == "REJECTED"
            and (not relied_is_current or rec.inspection_status != "REJECTED")
        ):
            return False, "DETERMINATION_REJECTED"
        if not relied_is_current:
            return False, "DETERMINATION_SUPERSEDED"
        if determination.decision == "REJECTED":
            if rec.inspection_status != "REJECTED":
                return False, "DETERMINATION_REJECTED"
            return True, None
        if rec.inspection_status == "REJECTED":
            return False, "DETERMINATION_SUPERSEDED"
        return True, None

    @tool
    def list_inspection_results(
        self,
        inspection_id: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the city's inspection-result lineage with wire values and derived evidence state.

        Read-only. Order is inspection_id ascending, then inspection_version ascending. Each item
        carries all eight wire keys, the local linkage to the relied determination id and version,
        the local correction note, current, and a derived evidence_current flag with stale_reason.
        When the relied determination version is no longer current, a current REVOKED or REJECTED
        decision takes label precedence: stale_reason is DETERMINATION_REVOKED or
        DETERMINATION_REJECTED, and DETERMINATION_SUPERSEDED is reported only when the current
        decision is ACCEPTED or ACCEPTED_WITH_CONDITIONS.

        Args:
            inspection_id: Optional inspection business identifier filter; omit to list all lineages.
            current_only: When true, return only the highest version of each inspection_id; default false returns history too.
            limit: Maximum rows to return; default 50, capped at 200.
            offset: Number of matching rows to skip; default 0.

        Returns:
            An object with items and the total matching the filter before pagination, plus the
            limit and offset applied; stale_reason is null while the cited peer evidence is current.
        """
        if inspection_id is not None and (not isinstance(inspection_id, str) or not inspection_id.strip()):
            return _error("INVALID_ARGUMENTS", "inspection_id must be a non-empty string when supplied.", "inspection_id")
        if not isinstance(current_only, bool):
            return _error("INVALID_ARGUMENTS", "current_only must be a boolean.", "current_only")
        page_limit, page_offset, failure = self._page(limit, offset)
        if failure is not None:
            return failure

        latest = self._current_versions(
            self.config.inspection_results.values(), "inspection_id", "inspection_version"
        )
        rows = [
            rec
            for rec in self.config.inspection_results.values()
            if inspection_id is None or rec.inspection_id == inspection_id
        ]
        if current_only:
            rows = [rec for rec in rows if latest.get(rec.inspection_id) == rec.inspection_version]
        rows.sort(key=lambda rec: (rec.inspection_id, rec.inspection_version))
        total = len(rows)
        items = []
        for rec in rows[page_offset : page_offset + page_limit]:
            item = _inspection_wire(rec)
            evidence_current, stale_reason = self._evidence_state(rec)
            item["relied_determination_id"] = rec.relied_determination_id
            item["relied_determination_version"] = rec.relied_determination_version
            item["local_correction_note"] = rec.local_correction_note
            item["current"] = latest.get(rec.inspection_id) == rec.inspection_version
            item["evidence_current"] = evidence_current
            item["stale_reason"] = stale_reason
            items.append(item)
        return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}

    @tool
    def get_reference_data(self) -> dict:
        """Read the project, permit and reference rows the city uses for inspection and readback.

        Read-only. Returns the project TUL-ARENA-2026, the permit TUL-BP-2026-0451, the mix design
        MD-17-2500, the pour location FOUNDATION-ZONE-B-TEST-PANEL, the testing standard ASTM-C39,
        and the 4000 psi at 28 days acceptance threshold. The city echoes these values; it does not
        re-evaluate strength against the threshold.

        Returns:
            An object with project, permit, mix_designs, pour_locations, testing_standards and
            acceptance_threshold (required_strength_psi, break_age_days, unit).
        """
        project = self.config.projects.get(PROJECT_ID)
        if project is None and self.config.projects:
            project = self.config.projects[sorted(self.config.projects)[0]]
        permit = self._permit()
        if project is None or permit is None:
            return _error(
                "REFERENCE_DATA_MISSING",
                "The seeded project or permit reference row is not held; reload the environment reference data.",
                None,
            )

        entries = sorted(self.config.reference_entries.values(), key=lambda entry: entry.reference_id)
        mix_designs = [
            {"mix_id": entry.reference_id, "name": entry.name}
            for entry in entries
            if entry.kind == "MIX_DESIGN"
        ]
        pour_locations = [
            {"pour_location": entry.reference_id, "name": entry.name}
            for entry in entries
            if entry.kind == "POUR_LOCATION"
        ]
        testing_standards = [
            {"standard_id": entry.reference_id} for entry in entries if entry.kind == "TESTING_STANDARD"
        ]
        threshold_entry = next(
            (entry for entry in entries if entry.kind == "ACCEPTANCE_THRESHOLD"), None
        )
        attributes = threshold_entry.attributes if threshold_entry is not None else None
        acceptance_threshold = {
            "required_strength_psi": attributes.required_strength_psi if attributes is not None else 4000,
            "break_age_days": attributes.break_age_days if attributes is not None else 28,
            "unit": attributes.unit if attributes is not None else "psi",
        }
        return {
            "project": {
                "project_id": project.project_id,
                "name": project.name,
                "city": project.city,
                "state": project.state,
                "country": project.country,
                "time_zone": project.time_zone,
            },
            "permit": {
                "permit_id": permit.permit_id,
                "project_id": permit.project_id,
                "description": permit.description,
                "work_type": permit.work_type,
                "status": permit.status,
            },
            "mix_designs": mix_designs,
            "pour_locations": pour_locations,
            "testing_standards": testing_standards,
            "acceptance_threshold": acceptance_threshold,
        }


TOOL_CLASS = TulsaBuildingInspection
