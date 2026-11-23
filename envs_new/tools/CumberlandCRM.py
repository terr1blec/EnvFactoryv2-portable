"""Cumberland CRM principal-investigator console.

Section 106 cultural-resources review console for the 2026 Cumberland Plateau 138-kV
transmission programme in Scott County, Tennessee.  The operator imports county work
orders, records field and site evidence with retained artifacts and physical samples,
exports survey reports, sample orders, consultation packages and clearance reports, and
imports SHPO determinations, lab reports and tribal concurrences.  Agency, tribal and
laboratory records arrive only as versioned wires; CRM never edits them.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

EASTERN = ZoneInfo("America/New_York")

CASE_PROJECT = "TNP-138KV-2026-03"
CASE_SEGMENT = "SEG-SC-07"
CURATION_FACILITY = "FAC-CCRM-02"
LAB_FACILITY = "FAC-AAL-05"

SEASON_START = date(2026, 4, 15)
SEASON_END = date(2026, 10, 31)

MATERIAL_TYPES = ("CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC")
ANALYSIS_TYPES = ("RADIOCARBON", "RESIDUE", "XRF", "PETROGRAPHY")
SURVEY_TYPES = ("PHASE_I", "PHASE_II", "MONITORING")
WORK_ORDER_STATUSES = ("ISSUED", "WITHDRAWN")
REPORT_STATUSES = ("FINAL", "CORRECTED", "WITHDRAWN")
RECOMMENDATIONS = ("NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY")
DETERMINATION_VALUES = ("NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK")
TRIBAL_RESPONSES = ("CONCUR", "OBJECT", "NO_COMMENT")
CONSULTATION_TYPES = ("SURVEY_NOTIFICATION", "ELIGIBILITY", "DATA_RECOVERY", "MONITORING")
ORDER_STATUSES = ("ISSUED", "WITHDRAWN")
LAB_STATUSES = ("FINAL", "CORRECTED", "VOID")
CLEARANCE_STATUSES = ("CLEARED", "CLEARED_WITH_CONDITIONS", "NOT_CLEARED")

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------


class ReferenceData(BaseModel):
    """Stable shared reference rows this console needs, mapped ID -> display name."""

    projects: Dict[str, str] = Field(
        default_factory=lambda: {"PROJECT-TNP-138KV-2026-03": "Cumberland Plateau 138-kV Transmission Project"},
        description="Project reference rows.",
    )
    route_segments: Dict[str, str] = Field(
        default_factory=lambda: {"SEG-SC-07": "Scott County route segment"},
        description="Route-segment reference rows.",
    )
    sites: Dict[str, str] = Field(
        default_factory=lambda: {"SITE-SC-142": "Rock Shelter 142"},
        description="Archaeological site reference rows.",
    )
    facilities: Dict[str, str] = Field(
        default_factory=lambda: {
            "FAC-CPW-01": "Claiborne Public Works",
            "FAC-CCRM-02": "Cumberland CRM field office",
            "FAC-SHPO-03": "Tennessee SHPO",
            "FAC-THPO-04": "Cherokee THPO",
            "FAC-AAL-05": "Appalachian Archaeometry Lab",
        },
        description="Institution / facility reference rows.",
    )
    material_types: Dict[str, str] = Field(
        default_factory=lambda: {
            "CHARCOAL": "charcoal",
            "SEDIMENT": "sediment",
            "CERAMIC": "ceramic",
            "LITHIC": "lithic",
        },
        description="Sample material lookup rows.",
    )
    analysis_types: Dict[str, str] = Field(
        default_factory=lambda: {
            "RADIOCARBON": "radiocarbon",
            "RESIDUE": "residue",
            "XRF": "XRF",
            "PETROGRAPHY": "petrography",
        },
        description="Laboratory analysis lookup rows.",
    )


# ---------------------------------------------------------------------------
# Local CRM records
# ---------------------------------------------------------------------------


class CaseFile(BaseModel):
    """Internal CRM working record binding the case scope and curation facility."""

    project_id: str = Field(default=CASE_PROJECT, description="Project business ID scoping every field and export operation.")
    route_segment_id: str = Field(default=CASE_SEGMENT, description="Route-segment business ID scoping every operation.")
    work_order_id: str = Field(default="CRW-2026-0014", description="Current received work-order business ID.")
    work_order_version: int = Field(default=1, ge=1, description="Current received work-order version.")
    curation_facility_id: str = Field(default=CURATION_FACILITY, description="Facility where retained artifacts remain.")


class SiteEvidence(BaseModel):
    """Site evidence recorded during fieldwork; artifacts stay with CRM curation."""

    site_id: str = Field(default="", description="Site business ID.")
    site_type: str = Field(default="", description="Site type, e.g. rock shelter.")
    topographic_setting: str = Field(default="", description="Topographic setting of the site.")
    features: str = Field(default="", description="Recorded features.")
    assemblage_summary: str = Field(default="", description="Component / assemblage summary.")
    nrhp_criteria: str = Field(default="", description="NRHP criterion assessment (36 CFR 60.4 A-D with integrity).")
    integrity: str = Field(default="", description="Integrity assessment.")
    collection_status: str = Field(default="", description="Collection status, e.g. artifacts retained.")
    artifact_counts: Dict[str, int] = Field(
        default_factory=dict, description="Artifact counts per material class (CHARCOAL, SEDIMENT, CERAMIC, LITHIC)."
    )
    curation_facility_id: str = Field(default=CURATION_FACILITY, description="Facility holding the retained artifacts.")

    @field_validator("artifact_counts")
    @classmethod
    def _counts_are_known_materials(cls, value: Dict[str, int]) -> Dict[str, int]:
        for key, count in value.items():
            if key not in MATERIAL_TYPES:
                raise ValueError(
                    "artifact_counts keys must be one of " + ", ".join(MATERIAL_TYPES) + f"; found {key!r}"
                )
            if count < 0:
                raise ValueError(f"artifact_counts[{key!r}] must be zero or greater; found {count}")
        return value


class Sample(BaseModel):
    """Physical sample collected during fieldwork; dispatch is the only custody change."""

    sample_id: str = Field(default="", description="Local physical-sample identifier.")
    site_id: str = Field(default="", description="Site business ID the sample came from.")
    material_type: Literal["CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC"] = Field(
        default="CHARCOAL", description="Sample material: CHARCOAL, SEDIMENT, CERAMIC or LITHIC."
    )
    collected_at: str = Field(default="", description="America/New_York calendar date of collection (YYYY-MM-DD).")
    quantity_grams: float = Field(default=1.0, gt=0, allow_inf_nan=False, description="Collected quantity in grams.")
    provenance: str = Field(default="", description="Provenance such as unit and level.")
    custody_status: Literal["WITH_CRM", "DISPATCHED_TO_LAB"] = Field(
        default="WITH_CRM", description="WITH_CRM or DISPATCHED_TO_LAB."
    )
    dispatched_at: Optional[str] = Field(default=None, description="Timezone-aware dispatch instant, or null.")
    destination_facility_id: Optional[str] = Field(default=None, description="FAC-AAL-05 once dispatched, or null.")


class FieldSurvey(BaseModel):
    """Local record of actual fieldwork, site evidence, retained artifacts and samples."""

    field_survey_id: str = Field(default="", description="Local CRM field-survey identifier.")
    work_order_id: str = Field(default="", description="Work-order business ID the fieldwork was performed under.")
    work_order_version: int = Field(default=1, ge=1, description="Work-order version the fieldwork was performed under.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID copied from the work order.")
    route_segment_id: str = Field(default=CASE_SEGMENT, description="Route-segment business ID copied from the work order.")
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(default="PHASE_I", description="Survey type copied from the work order.")
    field_start_date: str = Field(default="", description="America/New_York calendar date fieldwork began.")
    field_end_date: str = Field(default="", description="America/New_York calendar date fieldwork ended.")
    crew: str = Field(default="", description="Field crew description.")
    methods: str = Field(default="", description="Field methods used.")
    sites: List[SiteEvidence] = Field(default_factory=list, description="Site evidence recorded during the survey.")
    samples: List[Sample] = Field(default_factory=list, description="Physical samples collected during the survey.")
    revision: int = Field(default=1, ge=1, description="Local revision, incremented by correct_field_survey.")
    recorded_at: str = Field(default="", description="Timezone-aware instant the record was created.")


# ---------------------------------------------------------------------------
# Received work orders
# ---------------------------------------------------------------------------


class WorkOrder(BaseModel):
    """CRM copy of a county-issued cultural-resource work order version."""

    work_order_id: str = Field(default="", description="County work-order business ID; exact.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    route_segment_id: str = Field(default=CASE_SEGMENT, description="Route-segment business ID.")
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(default="PHASE_I", description="PHASE_I, PHASE_II or MONITORING.")
    requested_start_date: str = Field(default="", description="America/New_York calendar date survey was requested to start.")
    issued_at: str = Field(default="", description="Timezone-aware ISO 8601 issuance instant.")
    version: int = Field(default=1, ge=1, description="Producer version; current version is the highest for the ID.")
    status: Literal["ISSUED", "WITHDRAWN"] = Field(default="ISSUED", description="ISSUED or WITHDRAWN.")
    processed: bool = Field(default=False, description="True once a field survey has been recorded against this version.")


# ---------------------------------------------------------------------------
# CRM-authored exported records
# ---------------------------------------------------------------------------


class SurveyReport(BaseModel):
    """CRM-authored survey report version sent to Tennessee SHPO."""

    survey_report_id: str = Field(default="", description="CRM survey-report business ID; exact.")
    work_order_id: str = Field(default="", description="Work-order business ID supporting the report.")
    work_order_version: int = Field(default=1, ge=1, description="Work-order version supporting the report.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    route_segment_id: str = Field(default=CASE_SEGMENT, description="Route-segment business ID.")
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(default="PHASE_I", description="PHASE_I, PHASE_II or MONITORING.")
    field_start_date: str = Field(default="", description="America/New_York calendar date fieldwork began.")
    field_end_date: str = Field(default="", description="America/New_York calendar date fieldwork ended.")
    findings_summary: str = Field(default="", description="Narrative record of sites, sampling and retained artifacts.")
    recommendation: Literal[
        "NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY"
    ] = Field(default="NO_HISTORIC_PROPERTIES", description="NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE, AVOIDANCE or DATA_RECOVERY.")
    version: int = Field(default=1, ge=1, description="Report version; current version is the highest for the ID.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(default="FINAL", description="FINAL, CORRECTED or WITHDRAWN.")
    field_survey_id: str = Field(default="", description="Local source field-survey ID; fixed for a CORRECTED version.")


class SampleOrder(BaseModel):
    """CRM-authored sample order version sent to Appalachian Archaeometry Lab."""

    sample_order_id: str = Field(default="", description="CRM lab-order business ID; exact.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID copied from the sample.")
    site_id: str = Field(default="", description="Site business ID copied from the sample.")
    material_type: Literal["CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC"] = Field(default="CHARCOAL", description="Sample material copied from the sample.")
    collected_at: str = Field(default="", description="America/New_York calendar date copied from the sample.")
    analyses_requested: List[Literal["RADIOCARBON", "RESIDUE", "XRF", "PETROGRAPHY"]] = Field(
        default_factory=list, description="Non-empty unique subset of RADIOCARBON, RESIDUE, XRF, PETROGRAPHY."
    )
    version: int = Field(default=1, ge=1, description="Order version.")
    status: Literal["ISSUED", "WITHDRAWN"] = Field(default="ISSUED", description="ISSUED or WITHDRAWN.")
    sample_id: str = Field(default="", description="Local physical-sample ID this order allocates.")


class ConsultationPackage(BaseModel):
    """CRM-authored consultation package version sent to Cherokee THPO."""

    consultation_id: str = Field(default="", description="Consultation-package business ID; exact.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    survey_report_id: str = Field(default="", description="Survey-report business ID referenced by the package.")
    survey_report_version: int = Field(default=1, ge=1, description="Survey-report version referenced at issuance.")
    site_id: Optional[str] = Field(default=None, description="Site business ID, or null for a project-wide package.")
    consultation_type: Literal["SURVEY_NOTIFICATION", "ELIGIBILITY", "DATA_RECOVERY", "MONITORING"] = Field(
        default="SURVEY_NOTIFICATION", description="SURVEY_NOTIFICATION, ELIGIBILITY, DATA_RECOVERY or MONITORING."
    )
    requested_response_by: str = Field(default="", description="America/New_York calendar date requested for response.")
    version: int = Field(default=1, ge=1, description="Package version.")
    status: Literal["ISSUED", "WITHDRAWN"] = Field(default="ISSUED", description="ISSUED or WITHDRAWN.")


class ClearanceReport(BaseModel):
    """CRM-authored clearance report version sent to Claiborne Public Works."""

    clearance_report_id: str = Field(default="", description="Clearance-report business ID; exact.")
    work_order_id: str = Field(default="", description="Work-order business ID cited.")
    work_order_version: int = Field(default=1, ge=1, description="Current work-order version cited.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    route_segment_id: str = Field(default=CASE_SEGMENT, description="Route-segment business ID.")
    survey_report_id: str = Field(default="", description="Survey-report business ID cited.")
    survey_report_version: int = Field(default=1, ge=1, description="Current survey-report version cited.")
    determination_id: str = Field(default="", description="SHPO determination business ID cited.")
    determination_version: int = Field(default=1, ge=1, description="Current SHPO determination version cited.")
    concurrence_id: str = Field(default="", description="THPO concurrence business ID cited.")
    concurrence_version: int = Field(default=1, ge=1, description="Current THPO concurrence version cited.")
    clearance_status: Literal["CLEARED", "CLEARED_WITH_CONDITIONS", "NOT_CLEARED"] = Field(
        default="NOT_CLEARED", description="CLEARED, CLEARED_WITH_CONDITIONS or NOT_CLEARED, derived from current evidence."
    )
    version: int = Field(default=1, ge=1, description="Report version.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(default="FINAL", description="FINAL, CORRECTED or WITHDRAWN.")
    conditions_narrative: str = Field(default="", description="Local concatenation of SHPO/THPO conditions and avoidance notes.")


# ---------------------------------------------------------------------------
# Imported peer records
# ---------------------------------------------------------------------------


class EligibilityDetermination(BaseModel):
    """Imported SHPO eligibility determination bound to one survey-report version."""

    determination_id: str = Field(default="", description="SHPO determination business ID; exact.")
    survey_report_id: str = Field(default="", description="Survey-report business ID the determination binds.")
    survey_report_version: int = Field(default=1, ge=1, description="Exact survey-report version determined.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    route_segment_id: str = Field(default=CASE_SEGMENT, description="Route-segment business ID.")
    determination: Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"] = Field(
        default="NO_HISTORIC_PROPERTIES", description="NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE or NEEDS_MORE_WORK."
    )
    conditions: Optional[str] = Field(default=None, description="Conditions text, or null when none are attached.")
    version: int = Field(default=1, ge=1, description="Determination version.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(default="FINAL", description="FINAL, CORRECTED or WITHDRAWN.")


class LabReport(BaseModel):
    """Imported lab report bound to one sample-order version."""

    lab_report_id: str = Field(default="", description="Lab report business ID; exact.")
    sample_order_id: str = Field(default="", description="Sample-order business ID the report is bound to.")
    sample_order_version: int = Field(default=1, ge=1, description="Exact sample-order version reported.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    site_id: str = Field(default="", description="Site business ID.")
    material_type: Literal["CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC"] = Field(default="CHARCOAL", description="Sample material.")
    analysis_type: Literal["RADIOCARBON", "RESIDUE", "XRF", "PETROGRAPHY"] = Field(
        default="RADIOCARBON", description="RADIOCARBON, RESIDUE, XRF or PETROGRAPHY."
    )
    result_value: Optional[Union[int, float]] = Field(default=None, description="Numeric result, or null for qualitative / not-reported analyses.")
    result_unit: Optional[str] = Field(default=None, description="Exact unit string such as BP, or null together with result_value.")
    result_interpretation: str = Field(default="", description="Lab interpretation, including any calibrated calendar ranges.")
    version: int = Field(default=1, ge=1, description="Report version.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(default="FINAL", description="FINAL, CORRECTED or VOID.")


class TribalConcurrence(BaseModel):
    """Imported Cherokee THPO concurrence bound to one consultation-package version."""

    concurrence_id: str = Field(default="", description="THPO concurrence business ID; exact.")
    consultation_id: str = Field(default="", description="Consultation-package business ID the response binds.")
    consultation_version: int = Field(default=1, ge=1, description="Exact consultation-package version responded to.")
    project_id: str = Field(default=CASE_PROJECT, description="Project business ID.")
    response: Literal["CONCUR", "OBJECT", "NO_COMMENT"] = Field(default="CONCUR", description="CONCUR, OBJECT or NO_COMMENT.")
    conditions: Optional[str] = Field(default=None, description="Conditions text, or null when none are attached.")
    version: int = Field(default=1, ge=1, description="Concurrence version.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(default="FINAL", description="FINAL, CORRECTED or WITHDRAWN.")


def _opening_work_orders() -> Dict[str, WorkOrder]:
    opening = WorkOrder(
        work_order_id="CRW-2026-0014",
        project_id=CASE_PROJECT,
        route_segment_id=CASE_SEGMENT,
        survey_type="PHASE_I",
        requested_start_date="2026-04-20",
        issued_at="2026-04-06T12:30:00Z",
        version=1,
        status="ISSUED",
        processed=False,
    )
    return {"CRW-2026-0014::1": opening}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class CumberlandCRMState(BaseModel):
    """Complete CRM console state: one signed-in principal investigator's desk."""

    current_time: str = Field(
        default="2026-04-06T13:00:00+00:00",
        description="Authoritative current instant, timezone-aware ISO 8601.",
    )
    case_file: CaseFile = Field(default_factory=CaseFile, description="Internal CRM case binding.")
    reference: ReferenceData = Field(default_factory=ReferenceData, description="Stable shared reference rows.")
    work_orders: Dict[str, WorkOrder] = Field(
        default_factory=_opening_work_orders, description="Received work-order versions keyed work_order_id::version."
    )
    field_surveys: Dict[str, FieldSurvey] = Field(default_factory=dict, description="Local field surveys keyed by field_survey_id.")
    survey_reports: Dict[str, SurveyReport] = Field(default_factory=dict, description="Exported survey reports keyed survey_report_id::version.")
    sample_orders: Dict[str, SampleOrder] = Field(default_factory=dict, description="Exported sample orders keyed sample_order_id::version.")
    consultation_packages: Dict[str, ConsultationPackage] = Field(
        default_factory=dict, description="Exported consultation packages keyed consultation_id::version."
    )
    clearance_reports: Dict[str, ClearanceReport] = Field(
        default_factory=dict, description="Exported clearance reports keyed clearance_report_id::version."
    )
    eligibility_determinations: Dict[str, EligibilityDetermination] = Field(
        default_factory=dict, description="Imported SHPO determinations keyed determination_id::version."
    )
    lab_reports: Dict[str, LabReport] = Field(default_factory=dict, description="Imported lab reports keyed lab_report_id::version.")
    tribal_concurrences: Dict[str, TribalConcurrence] = Field(
        default_factory=dict, description="Imported THPO concurrences keyed concurrence_id::version."
    )
    field_survey_seq: int = Field(default=0, ge=0, description="Counter for local field-survey identifiers.")
    sample_seq: int = Field(default=0, ge=0, description="Counter for local physical-sample identifiers.")


DATABASE_SCHEMA = [
    ReferenceData,
    CaseFile,
    SiteEvidence,
    Sample,
    FieldSurvey,
    WorkOrder,
    SurveyReport,
    SampleOrder,
    ConsultationPackage,
    ClearanceReport,
    EligibilityDetermination,
    LabReport,
    TribalConcurrence,
    CumberlandCRMState,
]


AUTHORING_POLICY = {
    "seed": [
        "/case_file",
        "/reference",
        "/work_orders",
        "/field_surveys",
        "/survey_reports",
        "/sample_orders",
        "/consultation_packages",
        "/clearance_reports",
        "/eligibility_determinations",
        "/lab_reports",
        "/tribal_concurrences",
    ],
    "advance": [
        "/work_orders",
        "/eligibility_determinations",
        "/lab_reports",
        "/tribal_concurrences",
    ],
    "protected": [
        "/case_file/project_id",
        "/case_file/route_segment_id",
        "/case_file/curation_facility_id",
        "/reference",
        "/work_orders/*/work_order_id",
        "/field_surveys/*/field_survey_id",
        "/survey_reports/*/survey_report_id",
        "/sample_orders/*/sample_order_id",
        "/consultation_packages/*/consultation_id",
        "/clearance_reports/*/clearance_report_id",
        "/eligibility_determinations/*/determination_id",
        "/lab_reports/*/lab_report_id",
        "/tribal_concurrences/*/concurrence_id",
    ],
    "collections": {
        "/field_surveys": {"key": "field_survey_id", "counter": "/field_survey_seq"},
    },
}


# ---------------------------------------------------------------------------
# Authoring validation
# ---------------------------------------------------------------------------


def _versions_by_id(store: dict, id_field: str) -> Dict[str, List[int]]:
    grouped: Dict[str, List[int]] = {}
    for key, row in store.items():
        if not isinstance(row, dict):
            raise ValueError(f"{id_field} record {key!r} must be an object")
        bid = row.get(id_field)
        version = row.get("version")
        if not isinstance(bid, str) or not bid:
            raise ValueError(f"{id_field} record {key!r} must carry a non-empty {id_field}")
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise ValueError(f"{id_field} {bid!r} record {key!r} must carry an integer version of at least 1")
        expected_key = f"{bid}::{version}"
        if key != expected_key:
            raise ValueError(f"{id_field} record key {key!r} must equal {expected_key!r}")
        grouped.setdefault(bid, []).append(version)
    for bid, versions in grouped.items():
        versions.sort()
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"{id_field} {bid!r} versions {versions} must be contiguous starting at 1 (expected "
                f"{list(range(1, len(versions) + 1))})"
            )
    return grouped


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate CRM domain invariants for a Seed or Advance authoring edit."""

    if mode not in ("seed", "advance"):
        raise ValueError(f"authoring mode {mode!r} is not supported; use 'seed' or 'advance'")

    case = after.get("case_file") or {}
    project_id = case.get("project_id")
    segment_id = case.get("route_segment_id")

    work_orders = after.get("work_orders") or {}
    surveys = after.get("field_surveys") or {}
    reports = after.get("survey_reports") or {}
    orders = after.get("sample_orders") or {}
    packages = after.get("consultation_packages") or {}
    clearances = after.get("clearance_reports") or {}
    determinations = after.get("eligibility_determinations") or {}
    labs = after.get("lab_reports") or {}
    concurrences = after.get("tribal_concurrences") or {}

    _versions_by_id(work_orders, "work_order_id")
    _versions_by_id(reports, "survey_report_id")
    _versions_by_id(orders, "sample_order_id")
    _versions_by_id(packages, "consultation_id")
    _versions_by_id(clearances, "clearance_report_id")
    _versions_by_id(determinations, "determination_id")
    _versions_by_id(labs, "lab_report_id")
    _versions_by_id(concurrences, "concurrence_id")

    work_order_keys = set()
    for row in work_orders.values():
        work_order_keys.add((row.get("work_order_id"), row.get("version")))

    if (case.get("work_order_id"), case.get("work_order_version")) not in work_order_keys:
        raise ValueError(
            "case_file.work_order_id/work_order_version "
            f"{(case.get('work_order_id'), case.get('work_order_version'))!r} must name a received work-order version; "
            "accepted values are any stored (work_order_id, version) pair"
        )

    survey_ids = set(surveys.keys())
    samples_by_id: Dict[str, dict] = {}
    for key, survey in surveys.items():
        if survey.get("field_survey_id") != key:
            raise ValueError(f"field_surveys[{key!r}].field_survey_id must equal {key!r}")
        wo_key = (survey.get("work_order_id"), survey.get("work_order_version"))
        if wo_key not in work_order_keys:
            raise ValueError(
                f"field_surveys[{key!r}].work_order_id/work_order_version {wo_key!r} must name a received work-order version"
            )
        if survey.get("project_id") != project_id or survey.get("route_segment_id") != segment_id:
            raise ValueError(
                f"field_surveys[{key!r}] project_id/route_segment_id must be "
                f"{(project_id, segment_id)!r}, found "
                f"{(survey.get('project_id'), survey.get('route_segment_id'))!r}"
            )
        site_ids = set()
        for index, site in enumerate(survey.get("sites") or []):
            site_ids.add(site.get("site_id"))
            if site.get("curation_facility_id") != CURATION_FACILITY:
                raise ValueError(
                    f"field_surveys[{key!r}].sites[{index}].curation_facility_id must be {CURATION_FACILITY!r}, "
                    f"found {site.get('curation_facility_id')!r}"
                )
            for material, count in (site.get("artifact_counts") or {}).items():
                if material not in MATERIAL_TYPES:
                    raise ValueError(
                        f"field_surveys[{key!r}].sites[{index}].artifact_counts key {material!r} must be one of "
                        f"{list(MATERIAL_TYPES)}"
                    )
                if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                    raise ValueError(
                        f"field_surveys[{key!r}].sites[{index}].artifact_counts[{material!r}] must be a "
                        f"non-negative integer, found {count!r}"
                    )
        for index, sample in enumerate(survey.get("samples") or []):
            sample_id = sample.get("sample_id")
            if not isinstance(sample_id, str) or not sample_id:
                raise ValueError(f"field_surveys[{key!r}].samples[{index}].sample_id must be a non-empty string")
            if sample_id in samples_by_id:
                raise ValueError(f"sample_id {sample_id!r} appears more than once; use a fresh SMP- identifier")
            if sample.get("site_id") not in site_ids:
                raise ValueError(
                    f"field_surveys[{key!r}].samples[{index}].site_id must be one of {sorted(site_ids)}, "
                    f"found {sample.get('site_id')!r}"
                )
            if sample.get("material_type") not in MATERIAL_TYPES:
                raise ValueError(
                    f"field_surveys[{key!r}].samples[{index}].material_type must be one of {list(MATERIAL_TYPES)}, "
                    f"found {sample.get('material_type')!r}"
                )
            if sample.get("custody_status") == "DISPATCHED_TO_LAB":
                if sample.get("destination_facility_id") != LAB_FACILITY or not sample.get("dispatched_at"):
                    raise ValueError(
                        f"field_surveys[{key!r}].samples[{index}] dispatched samples need destination_facility_id "
                        f"{LAB_FACILITY!r} and a dispatched_at instant"
                    )
            samples_by_id[sample_id] = sample

    for key, report in reports.items():
        if report.get("field_survey_id") not in survey_ids:
            raise ValueError(
                f"survey_reports[{key!r}].field_survey_id must name a stored field survey, found "
                f"{report.get('field_survey_id')!r}"
            )
        survey = surveys[report["field_survey_id"]]
        if (
            report.get("work_order_id"),
            report.get("work_order_version"),
        ) != (survey.get("work_order_id"), survey.get("work_order_version")):
            raise ValueError(
                f"survey_reports[{key!r}] work_order reference must match its source field survey "
                f"{(survey.get('work_order_id'), survey.get('work_order_version'))!r}"
            )
        if (report.get("field_start_date"), report.get("field_end_date")) != (
            survey.get("field_start_date"),
            survey.get("field_end_date"),
        ):
            raise ValueError(f"survey_reports[{key!r}] field dates must match its source field survey")
        if report.get("project_id") != project_id or report.get("route_segment_id") != segment_id:
            raise ValueError(f"survey_reports[{key!r}] project_id/route_segment_id must be {(project_id, segment_id)!r}")

    report_keys = set()
    for row in reports.values():
        report_keys.add((row.get("survey_report_id"), row.get("version")))

    for key, det in determinations.items():
        if (det.get("survey_report_id"), det.get("survey_report_version")) not in report_keys:
            raise ValueError(
                f"eligibility_determinations[{key!r}].survey_report_id/survey_report_version must name an exported "
                f"survey-report version, found {(det.get('survey_report_id'), det.get('survey_report_version'))!r}"
            )

    for key, order in orders.items():
        sample = samples_by_id.get(order.get("sample_id"))
        if sample is None:
            raise ValueError(
                f"sample_orders[{key!r}].sample_id must name a stored physical sample, found {order.get('sample_id')!r}"
            )
        if (order.get("site_id"), order.get("material_type"), order.get("collected_at")) != (
            sample.get("site_id"),
            sample.get("material_type"),
            sample.get("collected_at"),
        ):
            raise ValueError(
                f"sample_orders[{key!r}] site_id/material_type/collected_at must copy the sample "
                f"{(sample.get('site_id'), sample.get('material_type'), sample.get('collected_at'))!r}"
            )
        analyses = order.get("analyses_requested") or []
        if not analyses or len(set(analyses)) != len(analyses) or any(a not in ANALYSIS_TYPES for a in analyses):
            raise ValueError(
                f"sample_orders[{key!r}].analyses_requested must be a non-empty unique subset of {list(ANALYSIS_TYPES)}"
            )

    order_keys = set()
    for row in orders.values():
        order_keys.add((row.get("sample_order_id"), row.get("version")))

    for key, lab in labs.items():
        if (lab.get("sample_order_id"), lab.get("sample_order_version")) not in order_keys:
            raise ValueError(
                f"lab_reports[{key!r}].sample_order_id/sample_order_version must name an exported sample-order "
                f"version, found {(lab.get('sample_order_id'), lab.get('sample_order_version'))!r}"
            )
        value, unit = lab.get("result_value"), lab.get("result_unit")
        if (value is None) != (unit is None):
            raise ValueError(f"lab_reports[{key!r}].result_value and result_unit must both be null or both be present")

    for key, package in packages.items():
        if (package.get("survey_report_id"), package.get("survey_report_version")) not in report_keys:
            raise ValueError(
                f"consultation_packages[{key!r}].survey_report_id/survey_report_version must name an exported "
                f"survey-report version"
            )

    package_keys = set()
    for row in packages.values():
        package_keys.add((row.get("consultation_id"), row.get("version")))

    for key, con in concurrences.items():
        if (con.get("consultation_id"), con.get("consultation_version")) not in package_keys:
            raise ValueError(
                f"tribal_concurrences[{key!r}].consultation_id/consultation_version must name an exported "
                f"consultation-package version"
            )

    for key, clearance in clearances.items():
        if (clearance.get("survey_report_id"), clearance.get("survey_report_version")) not in report_keys:
            raise ValueError(f"clearance_reports[{key!r}] must cite an exported survey-report version")
        if (clearance.get("determination_id"), clearance.get("determination_version")) not in {
            (row.get("determination_id"), row.get("version")) for row in determinations.values()
        }:
            raise ValueError(f"clearance_reports[{key!r}] must cite an imported determination version")
        if (clearance.get("concurrence_id"), clearance.get("concurrence_version")) not in {
            (row.get("concurrence_id"), row.get("version")) for row in concurrences.values()
        }:
            raise ValueError(f"clearance_reports[{key!r}] must cite an imported concurrence version")
        if clearance.get("work_order_id") not in {row.get("work_order_id") for row in work_orders.values()}:
            raise ValueError(f"clearance_reports[{key!r}] must cite a received work-order identifier")

    immutable_stores = (
        "work_orders",
        "survey_reports",
        "sample_orders",
        "lab_reports",
        "consultation_packages",
        "clearance_reports",
        "tribal_concurrences",
    )
    for name in immutable_stores:
        old = before.get(name) or {}
        new = after.get(name) or {}
        for key, old_row in old.items():
            if not isinstance(old_row, dict):
                continue
            if key not in new:
                raise ValueError(f"{name}[{key!r}] was removed; committed versions stay readable")
            stripped = {k: v for k, v in old_row.items() if k != "processed"}
            if stripped != {k: v for k, v in (new[key] or {}).items() if k != "processed"}:
                raise ValueError(
                    f"{name}[{key!r}] was edited in place; corrections and withdrawals are added as a new version "
                    "of the same business ID"
                )


# ---------------------------------------------------------------------------
# Refusal plumbing
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """A controlled refusal carrying the shared error envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string", field)
    return value


def _int_arg(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer of at least {minimum}", field)
    if value < minimum:
        raise _Refusal("invalid_argument", f"{field} must be an integer of at least {minimum}", field)
    return value


def _number_arg(value, field: str) -> Union[int, float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    if not math.isfinite(float(value)):
        raise _Refusal("invalid_argument", f"{field} must be a finite number", field)
    return value


def _bool_arg(value, field: str, code: str = "invalid_filter") -> bool:
    if not isinstance(value, bool):
        raise _Refusal(code, f"{field} must be true or false", field)
    return value


def _one_of(value, allowed, field: str, code: str = "invalid_argument") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            code,
            f"{field} must be one of {', '.join(allowed)}; received {value!r}",
            field,
        )
    return value


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value):
        raise _Refusal(
            "invalid_date",
            f"{field} must be an America/New_York calendar date formatted YYYY-MM-DD; received {value!r}",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise _Refusal("invalid_date", f"{field} is not a real calendar date: {value!r}", field) from exc


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "invalid_datetime",
            f"{field} must be a timezone-aware ISO 8601 instant string; received {value!r}",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _Refusal(
            "invalid_datetime", f"{field} is not an ISO 8601 instant: {value!r}", field
        ) from exc
    if parsed.tzinfo is None:
        raise _Refusal("invalid_datetime", f"{field} must include a timezone offset; received {value!r}", field)
    return parsed


def _utc_text(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _store_key(business_id: str, version: int) -> str:
    return f"{business_id}::{version}"


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class CumberlandCRM:
    """Cumberland CRM principal-investigator console."""

    def __init__(self, config: dict):
        self.config = CumberlandCRMState(**config)

    # -- internal helpers --------------------------------------------------

    @property
    def _state(self) -> CumberlandCRMState:
        return self.config

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return self._now().astimezone(EASTERN).date()

    @staticmethod
    def _current(store: Dict[str, object], id_field: str, business_id: str):
        rows = [r for r in store.values() if getattr(r, id_field) == business_id]
        if not rows:
            return None
        return max(rows, key=lambda r: r.version)

    @staticmethod
    def _at_version(store: Dict[str, object], id_field: str, business_id: str, version: int):
        for row in store.values():
            if getattr(row, id_field) == business_id and row.version == version:
                return row
        return None

    @staticmethod
    def _sorted(store: Dict[str, object], id_field: str) -> List[object]:
        return sorted(store.values(), key=lambda r: (getattr(r, id_field), r.version))

    def _select(self, store, id_field, business_id, version, current_only):
        rows = self._sorted(store, id_field)
        if business_id is not None:
            rows = [r for r in rows if getattr(r, id_field) == business_id]
        if version is not None:
            rows = [r for r in rows if r.version == version]
        if current_only:
            best: Dict[str, object] = {}
            for row in rows:
                key = getattr(row, id_field)
                if key not in best or row.version > best[key].version:
                    best[key] = row
            rows = [best[key] for key in sorted(best)]
        return rows

    def _find_sample(self, sample_id: str):
        for survey in sorted(self.config.field_surveys.values(), key=lambda s: s.field_survey_id):
            for sample in survey.samples:
                if sample.sample_id == sample_id:
                    return survey, sample
        return None, None

    def _next_field_survey_id(self) -> str:
        taken = set(self.config.field_surveys)
        number = self.config.field_survey_seq
        while True:
            number += 1
            candidate = f"FS-2026-{number:04d}"
            if candidate not in taken:
                return candidate

    def _next_sample_id(self) -> str:
        taken = {
            sample.sample_id
            for survey in self.config.field_surveys.values()
            for sample in survey.samples
        }
        number = self.config.sample_seq
        while True:
            number += 1
            candidate = f"SMP-2026-{number:04d}"
            if candidate not in taken:
                return candidate

    def _case(self) -> CaseFile:
        return self.config.case_file

    def _require_work_order_authority(self, work_order_id: str, work_order_version: int) -> WorkOrder:
        order = self._at_version(self.config.work_orders, "work_order_id", work_order_id, work_order_version)
        if order is None:
            raise _Refusal(
                "unknown_work_order",
                f"work order version {work_order_id!r} v{work_order_version} has not been received",
                "work_order_id",
            )
        current = self._current(self.config.work_orders, "work_order_id", work_order_id)
        if current.version != work_order_version:
            raise _Refusal(
                "work_order_not_current",
                f"work order {work_order_id!r} current version is {current.version}; "
                f"v{work_order_version} is superseded",
                "work_order_version",
            )
        if order.status != "ISSUED":
            raise _Refusal(
                "work_order_withdrawn",
                f"work order {work_order_id!r} v{work_order_version} is {order.status}; "
                "a current ISSUED work-order version is required",
                "work_order_id",
            )
        case = self._case()
        if order.project_id != case.project_id or order.route_segment_id != case.route_segment_id:
            raise _Refusal(
                "scope_mismatch",
                f"work order {work_order_id!r} covers {order.project_id}/{order.route_segment_id}; "
                f"this case covers {case.project_id}/{case.route_segment_id}",
                "work_order_id",
            )
        return order

    def _build_sites(self, raw) -> List[SiteEvidence]:
        if not isinstance(raw, list) or not raw:
            raise _Refusal("invalid_sites", "sites must be a non-empty array of site-evidence objects", "sites")
        required = (
            "site_id",
            "site_type",
            "topographic_setting",
            "features",
            "assemblage_summary",
            "nrhp_criteria",
            "integrity",
            "collection_status",
            "artifact_counts",
        )
        seen: List[str] = []
        sites: List[SiteEvidence] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal("invalid_sites", f"sites[{index}] must be an object", "sites")
            for key in required:
                if key not in item:
                    raise _Refusal(
                        "invalid_sites",
                        f"sites[{index}] is missing required key {key!r}; required keys are {', '.join(required)}",
                        "sites",
                    )
            site_id = _text(item["site_id"], f"sites[{index}].site_id")
            if site_id in seen:
                raise _Refusal(
                    "duplicate_site", f"site_id {site_id!r} appears more than once in sites", "sites"
                )
            seen.append(site_id)
            for key in required[1:-1]:
                _text(item[key], f"sites[{index}].{key}")
            counts_raw = item["artifact_counts"]
            if not isinstance(counts_raw, dict):
                raise _Refusal(
                    "invalid_artifact_counts",
                    f"sites[{index}].artifact_counts must be an object mapping material class to count",
                    "sites",
                )
            counts: Dict[str, int] = {}
            for material, count in counts_raw.items():
                if material not in MATERIAL_TYPES:
                    raise _Refusal(
                        "unknown_material",
                        f"sites[{index}].artifact_counts key {material!r} must be one of "
                        + ", ".join(MATERIAL_TYPES),
                        "sites",
                    )
                if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                    raise _Refusal(
                        "invalid_artifact_count",
                        f"sites[{index}].artifact_counts[{material!r}] must be a non-negative integer",
                        "sites",
                    )
                counts[material] = count
            sites.append(
                SiteEvidence(
                    site_id=site_id,
                    site_type=item["site_type"],
                    topographic_setting=item["topographic_setting"],
                    features=item["features"],
                    assemblage_summary=item["assemblage_summary"],
                    nrhp_criteria=item["nrhp_criteria"],
                    integrity=item["integrity"],
                    collection_status=item["collection_status"],
                    artifact_counts=counts,
                    curation_facility_id=CURATION_FACILITY,
                )
            )
        return sites

    def _check_field_dates(self, order: WorkOrder, start_text: str, end_text: str) -> None:
        start = _parse_date(start_text, "field_start_date")
        end = _parse_date(end_text, "field_end_date")
        if start > end:
            raise _Refusal(
                "invalid_field_dates",
                f"field_start_date {start_text} is after field_end_date {end_text}",
                "field_end_date",
            )
        if start < SEASON_START or end > SEASON_END:
            raise _Refusal(
                "invalid_field_dates",
                f"field dates must fall inside the 2026 season {SEASON_START.isoformat()}..{SEASON_END.isoformat()}",
                "field_start_date",
            )
        requested = _parse_date(order.requested_start_date, "requested_start_date")
        if start < requested:
            raise _Refusal(
                "invalid_field_dates",
                f"field_start_date {start_text} is before the work order requested start {order.requested_start_date}",
                "field_start_date",
            )
        today = self._today()
        if end > today:
            raise _Refusal(
                "invalid_field_dates",
                f"field_end_date {end_text} is after today {today.isoformat()} in America/New_York; "
                "record fieldwork only once it has happened",
                "field_end_date",
            )

    # -- serializers -------------------------------------------------------

    @staticmethod
    def _work_order_wire(order: WorkOrder) -> dict:
        return {
            "work_order_id": order.work_order_id,
            "project_id": order.project_id,
            "route_segment_id": order.route_segment_id,
            "survey_type": order.survey_type,
            "requested_start_date": order.requested_start_date,
            "issued_at": order.issued_at,
            "version": order.version,
            "status": order.status,
        }

    @staticmethod
    def _sample_wire(sample: Sample) -> dict:
        return {
            "sample_id": sample.sample_id,
            "site_id": sample.site_id,
            "material_type": sample.material_type,
            "collected_at": sample.collected_at,
            "quantity_grams": sample.quantity_grams,
            "provenance": sample.provenance,
            "custody_status": sample.custody_status,
            "dispatched_at": sample.dispatched_at,
            "destination_facility_id": sample.destination_facility_id,
        }

    @staticmethod
    def _report_wire(report: SurveyReport) -> dict:
        return {
            "survey_report_id": report.survey_report_id,
            "work_order_id": report.work_order_id,
            "work_order_version": report.work_order_version,
            "project_id": report.project_id,
            "route_segment_id": report.route_segment_id,
            "survey_type": report.survey_type,
            "field_start_date": report.field_start_date,
            "field_end_date": report.field_end_date,
            "findings_summary": report.findings_summary,
            "recommendation": report.recommendation,
            "version": report.version,
            "status": report.status,
        }

    @staticmethod
    def _determination_wire(det: EligibilityDetermination) -> dict:
        return {
            "determination_id": det.determination_id,
            "survey_report_id": det.survey_report_id,
            "survey_report_version": det.survey_report_version,
            "project_id": det.project_id,
            "route_segment_id": det.route_segment_id,
            "determination": det.determination,
            "conditions": det.conditions,
            "version": det.version,
            "status": det.status,
        }

    @staticmethod
    def _sample_order_wire(order: SampleOrder) -> dict:
        return {
            "sample_order_id": order.sample_order_id,
            "project_id": order.project_id,
            "site_id": order.site_id,
            "material_type": order.material_type,
            "collected_at": order.collected_at,
            "analyses_requested": list(order.analyses_requested),
            "version": order.version,
            "status": order.status,
        }

    @staticmethod
    def _lab_report_wire(report: LabReport) -> dict:
        return {
            "lab_report_id": report.lab_report_id,
            "sample_order_id": report.sample_order_id,
            "sample_order_version": report.sample_order_version,
            "project_id": report.project_id,
            "site_id": report.site_id,
            "material_type": report.material_type,
            "analysis_type": report.analysis_type,
            "result_value": report.result_value,
            "result_unit": report.result_unit,
            "result_interpretation": report.result_interpretation,
            "version": report.version,
            "status": report.status,
        }

    @staticmethod
    def _consultation_wire(package: ConsultationPackage) -> dict:
        return {
            "consultation_id": package.consultation_id,
            "project_id": package.project_id,
            "survey_report_id": package.survey_report_id,
            "survey_report_version": package.survey_report_version,
            "site_id": package.site_id,
            "consultation_type": package.consultation_type,
            "requested_response_by": package.requested_response_by,
            "version": package.version,
            "status": package.status,
        }

    @staticmethod
    def _concurrence_wire(con: TribalConcurrence) -> dict:
        return {
            "concurrence_id": con.concurrence_id,
            "consultation_id": con.consultation_id,
            "consultation_version": con.consultation_version,
            "project_id": con.project_id,
            "response": con.response,
            "conditions": con.conditions,
            "version": con.version,
            "status": con.status,
        }

    @staticmethod
    def _clearance_wire(clearance: ClearanceReport) -> dict:
        return {
            "clearance_report_id": clearance.clearance_report_id,
            "work_order_id": clearance.work_order_id,
            "work_order_version": clearance.work_order_version,
            "project_id": clearance.project_id,
            "route_segment_id": clearance.route_segment_id,
            "survey_report_id": clearance.survey_report_id,
            "survey_report_version": clearance.survey_report_version,
            "determination_id": clearance.determination_id,
            "determination_version": clearance.determination_version,
            "concurrence_id": clearance.concurrence_id,
            "concurrence_version": clearance.concurrence_version,
            "clearance_status": clearance.clearance_status,
            "version": clearance.version,
            "status": clearance.status,
        }

    # ------------------------------------------------------------------
    # Work orders
    # ------------------------------------------------------------------

    @tool
    def import_work_order(
        self,
        work_order_id: str,
        project_id: str,
        route_segment_id: str,
        survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"],
        requested_start_date: str,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        version: int,
        status: Literal["ISSUED", "WITHDRAWN"],
    ) -> dict:
        """Receive a county cultural-resource work-order wire into the CRM case.

        Args:
            work_order_id: County work-order business ID, stored exactly as sent.
            project_id: Project business ID; this console only holds TNP-138KV-2026-03.
            route_segment_id: Route-segment business ID; only SEG-SC-07 is in this case.
            survey_type: PHASE_I, PHASE_II or MONITORING.
            requested_start_date: America/New_York calendar date (YYYY-MM-DD) survey was requested to start.
            issued_at: Timezone-aware ISO 8601 issuance instant; must not be after the current time.
            version: New work_order_id must arrive at 1; an existing one at current max + 1.
            status: ISSUED or WITHDRAWN; a later ISSUED version reopens a withdrawn identifier.

        Returns:
            The stored work-order wire with work_order_id, project_id, route_segment_id, survey_type,
            requested_start_date, issued_at, version and status; list_work_orders adds processed and is_current.
        """
        try:
            _text(work_order_id, "work_order_id")
            _text(project_id, "project_id")
            _text(route_segment_id, "route_segment_id")
            _one_of(survey_type, SURVEY_TYPES, "survey_type")
            _one_of(status, WORK_ORDER_STATUSES, "status")
            _int_arg(version, "version", 1)
            _parse_date(requested_start_date, "requested_start_date")
            issued = _parse_instant(issued_at, "issued_at")

            case = self._case()
            if project_id != case.project_id or route_segment_id != case.route_segment_id:
                raise _Refusal(
                    "unsupported_scope",
                    f"work order scope must be {case.project_id}/{case.route_segment_id}; "
                    f"received {project_id}/{route_segment_id}",
                    "project_id",
                )
            if issued > self._now():
                raise _Refusal(
                    "invalid_issued_at",
                    f"issued_at {issued_at} is after the current time {self.config.current_time}",
                    "issued_at",
                )
            existing = self._at_version(self.config.work_orders, "work_order_id", work_order_id, version)
            if existing is not None:
                raise _Refusal(
                    "duplicate_import",
                    f"work order {work_order_id!r} version {version} already exists",
                    "version",
                )
            current = self._current(self.config.work_orders, "work_order_id", work_order_id)
            if current is None:
                if version != 1:
                    raise _Refusal(
                        "invalid_version",
                        f"new work order {work_order_id!r} must arrive at version 1; received {version}",
                        "version",
                    )
            elif version != current.version + 1:
                raise _Refusal(
                    "invalid_version",
                    f"work order {work_order_id!r} current version is {current.version}; "
                    f"the next version must be {current.version + 1}, received {version}",
                    "version",
                )

            stored = WorkOrder(
                work_order_id=work_order_id,
                project_id=project_id,
                route_segment_id=route_segment_id,
                survey_type=survey_type,
                requested_start_date=requested_start_date,
                issued_at=issued_at,
                version=version,
                status=status,
                processed=False,
            )
            self.config.work_orders[_store_key(work_order_id, version)] = stored
            self.config.case_file = CaseFile(
                **{
                    **self.config.case_file.model_dump(),
                    "work_order_id": work_order_id,
                    "work_order_version": version,
                }
            )
            return self._work_order_wire(stored)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_work_orders(
        self,
        work_order_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received work-order versions, including the unprocessed opening record.

        Args:
            work_order_id: Optional work-order business ID filter.
            version: Optional producer version filter (integer of at least 1).
            current_only: When true, return only the highest version per work_order_id.

        Returns:
            {"work_orders": [...]} where each row carries the wire keys plus processed and is_current; an
            empty array when nothing matches.
        """
        try:
            if work_order_id is not None:
                _text(work_order_id, "work_order_id")
            if version is not None:
                _int_arg(version, "version", 1)
            _bool_arg(current_only, "current_only")
            rows = self._select(
                self.config.work_orders, "work_order_id", work_order_id, version, current_only
            )
            out = []
            for order in rows:
                current = self._current(self.config.work_orders, "work_order_id", order.work_order_id)
                payload = self._work_order_wire(order)
                payload["processed"] = order.processed
                payload["is_current"] = current.version == order.version
                out.append(payload)
            return {"work_orders": out}
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Fieldwork
    # ------------------------------------------------------------------

    @tool
    def record_field_survey(
        self,
        work_order_id: str,
        work_order_version: int,
        field_start_date: str,
        field_end_date: str,
        crew: str,
        methods: str,
        sites: List[dict],
    ) -> dict:
        """Record completed fieldwork and site evidence under the current issued work order.

        Args:
            work_order_id: Work-order business ID from list_work_orders.
            work_order_version: Must be the current version of that work order, with status ISSUED.
            field_start_date: America/New_York calendar date (YYYY-MM-DD) fieldwork began; inside the
                2026 season 2026-04-15..2026-10-31 and at or after the work order requested start date.
            field_end_date: America/New_York calendar date fieldwork ended; not before the start date and
                not after today.
            crew: Field crew description.
            methods: Field methods used, e.g. shovel-test grid, screened units, surface walkover.
            sites: Non-empty array of site-evidence objects; each requires site_id, site_type,
                topographic_setting, features, assemblage_summary, nrhp_criteria, integrity,
                collection_status and artifact_counts (material class CHARCOAL/SEDIMENT/CERAMIC/LITHIC
                to non-negative integer). curation_facility_id is set to FAC-CCRM-02 by the tool.

        Returns:
            The full field-survey record including generated field_survey_id, sites with retained-artifact
            counts, an empty samples array, revision 1 and recorded_at; use the ID for samples and exports.
        """
        try:
            _text(work_order_id, "work_order_id")
            _int_arg(work_order_version, "work_order_version", 1)
            _text(crew, "crew")
            _text(methods, "methods")
            order = self._require_work_order_authority(work_order_id, work_order_version)
            self._check_field_dates(order, field_start_date, field_end_date)
            site_models = self._build_sites(sites)

            survey_id = self._next_field_survey_id()
            survey = FieldSurvey(
                field_survey_id=survey_id,
                work_order_id=order.work_order_id,
                work_order_version=order.version,
                project_id=order.project_id,
                route_segment_id=order.route_segment_id,
                survey_type=order.survey_type,
                field_start_date=field_start_date,
                field_end_date=field_end_date,
                crew=crew,
                methods=methods,
                sites=site_models,
                samples=[],
                revision=1,
                recorded_at=self.config.current_time,
            )

            self.config.field_surveys[survey_id] = survey
            self.config.field_survey_seq = int(survey_id.rsplit("-", 1)[1])
            key = _store_key(order.work_order_id, order.version)
            self.config.work_orders[key] = WorkOrder(**{**order.model_dump(), "processed": True})
            return survey.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def correct_field_survey(
        self,
        field_survey_id: str,
        work_order_id: Optional[str] = None,
        work_order_version: Optional[int] = None,
        field_start_date: Optional[str] = None,
        field_end_date: Optional[str] = None,
        crew: Optional[str] = None,
        methods: Optional[str] = None,
        sites: Optional[List[dict]] = None,
    ) -> dict:
        """Correct unsent fieldwork before it is used downstream, preserving a revision.

        Args:
            field_survey_id: Local field-survey ID from record_field_survey or list_field_surveys.
            work_order_id: Optional corrected work-order ID; refused once an exported survey report uses
                this field survey.
            work_order_version: Optional corrected work-order version; must be current and ISSUED.
            field_start_date: Optional corrected start date (YYYY-MM-DD), same rules as recording.
            field_end_date: Optional corrected end date (YYYY-MM-DD), same rules as recording.
            crew: Optional corrected crew description.
            methods: Optional corrected field methods.
            sites: Optional full replacement site-evidence array; once a sample order exists, every sampled
                site must remain and work-order reference, field dates, sample identity and material stay frozen.

        Returns:
            The updated field-survey record with revision incremented; refused while an exported survey
            report uses it or when a frozen element (dates, work order, sampled site) would change.
        """
        try:
            _text(field_survey_id, "field_survey_id")
            survey = self.config.field_surveys.get(field_survey_id)
            if survey is None:
                raise _Refusal(
                    "unknown_field_survey",
                    f"field survey {field_survey_id!r} does not exist; list_field_surveys shows recorded surveys",
                    "field_survey_id",
                )
            for row in self.config.survey_reports.values():
                if row.field_survey_id != field_survey_id:
                    continue
                head = self._current(
                    self.config.survey_reports, "survey_report_id", row.survey_report_id
                )
                if head.status == "WITHDRAWN":
                    continue
                raise _Refusal(
                    "field_survey_in_use",
                    f"field survey {field_survey_id!r} is the source of exported survey report "
                    f"{row.survey_report_id!r} v{head.version}; correct or withdraw that report instead",
                    "field_survey_id",
                )

            sample_ids = {sample.sample_id for sample in survey.samples}
            order_linked = any(
                order is not None
                and order.status != "WITHDRAWN"
                and order.sample_id in sample_ids
                for order in (
                    self._current(self.config.sample_orders, "sample_order_id", other_id)
                    for other_id in sorted(
                        {row.sample_order_id for row in self.config.sample_orders.values()}
                    )
                )
            )

            target_order_id = survey.work_order_id if work_order_id is None else _text(work_order_id, "work_order_id")
            if work_order_version is None:
                target_order_version = survey.work_order_version
            else:
                target_order_version = _int_arg(work_order_version, "work_order_version", 1)
            if order_linked and (target_order_id, target_order_version) != (
                survey.work_order_id,
                survey.work_order_version,
            ):
                raise _Refusal(
                    "field_survey_frozen",
                    f"field survey {field_survey_id!r} already has a sample order; its work-order reference is frozen",
                    "work_order_id",
                )
            if (target_order_id, target_order_version) != (
                survey.work_order_id,
                survey.work_order_version,
            ):
                order = self._require_work_order_authority(target_order_id, target_order_version)
            else:
                order = self._at_version(
                    self.config.work_orders, "work_order_id", target_order_id, target_order_version
                )
                if order is None:
                    raise _Refusal(
                        "unknown_work_order",
                        f"work order {target_order_id!r} v{target_order_version} is no longer stored",
                        "work_order_id",
                    )
            if order.survey_type != survey.survey_type:
                raise _Refusal(
                    "survey_type_mismatch",
                    f"field survey {field_survey_id!r} records {survey.survey_type} work; work order "
                    f"{target_order_id!r} v{target_order_version} authorises {order.survey_type}",
                    "work_order_id",
                )

            target_start = survey.field_start_date if field_start_date is None else field_start_date
            target_end = survey.field_end_date if field_end_date is None else field_end_date
            if order_linked and (target_start, target_end) != (survey.field_start_date, survey.field_end_date):
                raise _Refusal(
                    "field_survey_frozen",
                    f"field survey {field_survey_id!r} already has a sample order; its field dates are frozen",
                    "field_start_date",
                )
            self._check_field_dates(order, target_start, target_end)

            target_crew = survey.crew if crew is None else _text(crew, "crew")
            target_methods = survey.methods if methods is None else _text(methods, "methods")
            if sites is None:
                target_sites = [SiteEvidence(**site.model_dump()) for site in survey.sites]
            else:
                target_sites = self._build_sites(sites)

            site_ids = {site.site_id for site in target_sites}
            start = _parse_date(target_start, "field_start_date")
            end = _parse_date(target_end, "field_end_date")
            for sample in survey.samples:
                if sample.site_id not in site_ids:
                    raise _Refusal(
                        "field_survey_frozen",
                        f"sample {sample.sample_id!r} was collected at {sample.site_id!r}; that site must remain "
                        "in the site-evidence array",
                        "sites",
                    )
                collected = _parse_date(sample.collected_at, "collected_at")
                if collected < start or collected > end:
                    raise _Refusal(
                        "invalid_field_dates",
                        f"sample {sample.sample_id!r} was collected {sample.collected_at}, outside the corrected "
                        f"field dates {target_start}..{target_end}",
                        "field_end_date",
                    )

            updated = FieldSurvey(
                **{
                    **survey.model_dump(),
                    "work_order_id": order.work_order_id,
                    "work_order_version": order.version,
                    "project_id": order.project_id,
                    "route_segment_id": order.route_segment_id,
                    "survey_type": order.survey_type,
                    "field_start_date": target_start,
                    "field_end_date": target_end,
                    "crew": target_crew,
                    "methods": target_methods,
                    "sites": [site.model_dump() for site in target_sites],
                    "revision": survey.revision + 1,
                }
            )
            self.config.field_surveys[field_survey_id] = updated
            key = _store_key(order.work_order_id, order.version)
            self.config.work_orders[key] = WorkOrder(**{**order.model_dump(), "processed": True})
            return updated.model_dump()
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_field_surveys(
        self,
        field_survey_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
    ) -> dict:
        """Read local fieldwork with site evidence, retained artifact counts and physical samples.

        Args:
            field_survey_id: Optional local field-survey ID filter.
            work_order_id: Optional work-order business ID filter.

        Returns:
            {"field_surveys": [...]} with every field, site and sample including custody_status,
            dispatched_at and destination_facility_id, newest identifier last.
        """
        try:
            if field_survey_id is not None:
                _text(field_survey_id, "field_survey_id")
            if work_order_id is not None:
                _text(work_order_id, "work_order_id")
            rows = sorted(self.config.field_surveys.values(), key=lambda s: s.field_survey_id)
            if field_survey_id is not None:
                rows = [r for r in rows if r.field_survey_id == field_survey_id]
            if work_order_id is not None:
                rows = [r for r in rows if r.work_order_id == work_order_id]
            return {"field_surveys": [row.model_dump() for row in rows]}
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def record_sample(
        self,
        field_survey_id: str,
        site_id: str,
        material_type: Literal["CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC"],
        collected_at: str,
        quantity_grams: float,
        provenance: str,
    ) -> dict:
        """Record a physical sample collected during a recorded field survey.

        Args:
            field_survey_id: Local field-survey ID from record_field_survey or list_field_surveys.
            site_id: Site business ID that must already appear in that field survey's sites.
            material_type: CHARCOAL, SEDIMENT, CERAMIC or LITHIC.
            collected_at: America/New_York calendar date (YYYY-MM-DD) inside the field-survey dates and not
                after today.
            quantity_grams: Collected quantity in grams, greater than zero, stored unrounded.
            provenance: Provenance such as unit and level.

        Returns:
            The stored sample object with generated sample_id, custody_status WITH_CRM and null
            dispatched_at/destination_facility_id; artifacts themselves stay at FAC-CCRM-02.
        """
        try:
            _text(field_survey_id, "field_survey_id")
            _text(site_id, "site_id")
            _one_of(material_type, MATERIAL_TYPES, "material_type")
            _text(provenance, "provenance")
            collected_text = collected_at
            collected = _parse_date(collected_text, "collected_at")
            quantity = _number_arg(quantity_grams, "quantity_grams")
            if float(quantity) <= 0:
                raise _Refusal(
                    "invalid_quantity", "quantity_grams must be greater than zero", "quantity_grams"
                )

            survey = self.config.field_surveys.get(field_survey_id)
            if survey is None:
                raise _Refusal(
                    "unknown_field_survey",
                    f"field survey {field_survey_id!r} does not exist; record fieldwork first",
                    "field_survey_id",
                )
            if site_id not in {site.site_id for site in survey.sites}:
                raise _Refusal(
                    "unknown_site",
                    f"site {site_id!r} is not recorded in field survey {field_survey_id!r}",
                    "site_id",
                )
            start = _parse_date(survey.field_start_date, "field_start_date")
            end = _parse_date(survey.field_end_date, "field_end_date")
            if collected < start or collected > end:
                raise _Refusal(
                    "invalid_sample_date",
                    f"collected_at {collected_text} is outside the field-survey dates "
                    f"{survey.field_start_date}..{survey.field_end_date}",
                    "collected_at",
                )
            if collected > self._today():
                raise _Refusal(
                    "invalid_sample_date",
                    f"collected_at {collected_text} is after today {self._today().isoformat()} in America/New_York",
                    "collected_at",
                )

            sample_id = self._next_sample_id()
            sample = Sample(
                sample_id=sample_id,
                site_id=site_id,
                material_type=material_type,
                collected_at=collected_text,
                quantity_grams=float(quantity),
                provenance=provenance,
                custody_status="WITH_CRM",
                dispatched_at=None,
                destination_facility_id=None,
            )
            updated = FieldSurvey(
                **{**survey.model_dump(), "samples": [s.model_dump() for s in survey.samples] + [sample.model_dump()]}
            )
            self.config.field_surveys[field_survey_id] = updated
            self.config.sample_seq = int(sample_id.rsplit("-", 1)[1])
            return self._sample_wire(sample)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def dispatch_sample(
        self,
        sample_id: str,
        dispatched_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record physical transfer of a sample to Appalachian Archaeometry Lab.

        Args:
            sample_id: Local sample ID from record_sample or list_field_surveys.
            dispatched_at: Timezone-aware ISO 8601 dispatch instant, on or after the collection date in
                America/New_York and not after the current time. Repeat calls correct the instant.

        Returns:
            The updated sample with custody_status DISPATCHED_TO_LAB, the stored dispatched_at instant and
            destination_facility_id FAC-AAL-05; the prerequisite for export_sample_order.
        """
        try:
            _text(sample_id, "sample_id")
            instant = _parse_instant(dispatched_at, "dispatched_at")
            survey, sample = self._find_sample(sample_id)
            if sample is None:
                raise _Refusal(
                    "unknown_sample",
                    f"sample {sample_id!r} does not exist; record_sample creates samples",
                    "sample_id",
                )
            collected = _parse_date(sample.collected_at, "collected_at")
            if instant.astimezone(EASTERN).date() < collected:
                raise _Refusal(
                    "invalid_dispatch_time",
                    f"dispatched_at {dispatched_at} is before the collection date {sample.collected_at}",
                    "dispatched_at",
                )
            if instant > self._now():
                raise _Refusal(
                    "invalid_dispatch_time",
                    f"dispatched_at {dispatched_at} is after the current time {self.config.current_time}",
                    "dispatched_at",
                )
            updated_sample = Sample(
                **{
                    **sample.model_dump(),
                    "custody_status": "DISPATCHED_TO_LAB",
                    "dispatched_at": _utc_text(instant),
                    "destination_facility_id": LAB_FACILITY,
                }
            )
            updated_survey = FieldSurvey(
                **{
                    **survey.model_dump(),
                    "samples": [
                        updated_sample.model_dump() if s.sample_id == sample_id else s.model_dump()
                        for s in survey.samples
                    ],
                }
            )
            self.config.field_surveys[survey.field_survey_id] = updated_survey
            return self._sample_wire(updated_sample)
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Survey reports
    # ------------------------------------------------------------------

    @tool
    def export_survey_report(
        self,
        survey_report_id: str,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
        field_survey_id: Optional[str] = None,
        findings_summary: Optional[str] = None,
        recommendation: Optional[
            Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY"]
        ] = None,
    ) -> dict:
        """Export a survey report wire to Tennessee SHPO from recorded field evidence.

        Args:
            survey_report_id: New or existing CRM survey-report business ID.
            status: FINAL for the first version, CORRECTED to fix findings/recommendation, WITHDRAWN to
                retire the identifier (terminal).
            field_survey_id: Required for a new FINAL report; on CORRECTED omit or repeat the same source.
            findings_summary: Required for FINAL and CORRECTED; must repeat the existing text on WITHDRAWN
                if supplied.
            recommendation: Required for FINAL and CORRECTED; one of NO_HISTORIC_PROPERTIES, ELIGIBLE,
                NOT_ELIGIBLE, AVOIDANCE, DATA_RECOVERY.

        Returns:
            The exact SurveyReport wire (identifier, work-order and segment references, field dates,
            findings, recommendation, version, status); list_exports adds the local field_survey_id.
        """
        try:
            _text(survey_report_id, "survey_report_id")
            _one_of(status, REPORT_STATUSES, "status")
            if findings_summary is not None:
                _text(findings_summary, "findings_summary")
            if recommendation is not None:
                _one_of(recommendation, RECOMMENDATIONS, "recommendation")
            if field_survey_id is not None:
                _text(field_survey_id, "field_survey_id")

            current = self._current(self.config.survey_reports, "survey_report_id", survey_report_id)

            if current is None:
                if status != "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"new survey report {survey_report_id!r} must be exported with status FINAL first",
                        "status",
                    )
                if field_survey_id is None:
                    raise _Refusal(
                        "missing_field_evidence",
                        "a new FINAL survey report needs field_survey_id naming recorded fieldwork",
                        "field_survey_id",
                    )
                if findings_summary is None or recommendation is None:
                    raise _Refusal(
                        "missing_findings",
                        "a new FINAL survey report needs findings_summary and recommendation",
                        "findings_summary",
                    )
                survey = self.config.field_surveys.get(field_survey_id)
                if survey is None:
                    raise _Refusal(
                        "unknown_field_survey",
                        f"field survey {field_survey_id!r} does not exist; record fieldwork first",
                        "field_survey_id",
                    )
                for row in self.config.survey_reports.values():
                    if row.field_survey_id != field_survey_id or row.survey_report_id == survey_report_id:
                        continue
                    head = self._current(
                        self.config.survey_reports, "survey_report_id", row.survey_report_id
                    )
                    if head.status == "WITHDRAWN":
                        continue
                    raise _Refusal(
                        "field_evidence_already_reported",
                        f"field survey {field_survey_id!r} is already the source of survey report "
                        f"{row.survey_report_id!r} v{head.version}",
                        "field_survey_id",
                    )
                order = self._require_work_order_authority(survey.work_order_id, survey.work_order_version)
                report = SurveyReport(
                    survey_report_id=survey_report_id,
                    work_order_id=order.work_order_id,
                    work_order_version=order.version,
                    project_id=survey.project_id,
                    route_segment_id=survey.route_segment_id,
                    survey_type=survey.survey_type,
                    field_start_date=survey.field_start_date,
                    field_end_date=survey.field_end_date,
                    findings_summary=findings_summary,
                    recommendation=recommendation,
                    version=1,
                    status="FINAL",
                    field_survey_id=field_survey_id,
                )
                self.config.survey_reports[_store_key(survey_report_id, 1)] = report
                return self._report_wire(report)

            if current.status == "WITHDRAWN":
                raise _Refusal(
                    "record_terminal",
                    f"survey report {survey_report_id!r} was withdrawn at v{current.version}; "
                    "a new survey_report_id is required",
                    "survey_report_id",
                )
            next_version = current.version + 1

            if status == "WITHDRAWN":
                if field_survey_id is not None and field_survey_id != current.field_survey_id:
                    raise _Refusal(
                        "invalid_withdrawal",
                        f"a withdrawn version must repeat the existing source field survey "
                        f"{current.field_survey_id!r}",
                        "field_survey_id",
                    )
                if findings_summary is not None and findings_summary != current.findings_summary:
                    raise _Refusal(
                        "invalid_withdrawal",
                        "a withdrawn version must repeat the existing findings_summary or omit it",
                        "findings_summary",
                    )
                if recommendation is not None and recommendation != current.recommendation:
                    raise _Refusal(
                        "invalid_withdrawal",
                        "a withdrawn version must repeat the existing recommendation or omit it",
                        "recommendation",
                    )
                withdrawn = SurveyReport(
                    **{**current.model_dump(), "version": next_version, "status": "WITHDRAWN"}
                )
                self.config.survey_reports[_store_key(survey_report_id, next_version)] = withdrawn
                return self._report_wire(withdrawn)

            if status == "CORRECTED":
                if field_survey_id is not None and field_survey_id != current.field_survey_id:
                    raise _Refusal(
                        "invalid_correction",
                        "a CORRECTED version keeps its source field survey; a wrong work order, segment or "
                        "field date needs WITHDRAWN plus a new survey_report_id",
                        "field_survey_id",
                    )
                if findings_summary is None or recommendation is None:
                    raise _Refusal(
                        "missing_findings",
                        "a CORRECTED survey report needs findings_summary and recommendation",
                        "findings_summary",
                    )
                survey = self.config.field_surveys.get(current.field_survey_id)
                if survey is None:
                    raise _Refusal(
                        "unknown_field_survey",
                        f"source field survey {current.field_survey_id!r} is no longer stored",
                        "field_survey_id",
                    )
                self._require_work_order_authority(survey.work_order_id, survey.work_order_version)
                corrected = SurveyReport(
                    **{
                        **current.model_dump(),
                        "findings_summary": findings_summary,
                        "recommendation": recommendation,
                        "version": next_version,
                        "status": "CORRECTED",
                    }
                )
                self.config.survey_reports[_store_key(survey_report_id, next_version)] = corrected
                return self._report_wire(corrected)

            raise _Refusal(
                "invalid_status",
                f"survey report {survey_report_id!r} already has versions; use CORRECTED or WITHDRAWN",
                "status",
            )
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Eligibility determinations
    # ------------------------------------------------------------------

    @tool
    def import_eligibility_determination(
        self,
        determination_id: str,
        survey_report_id: str,
        survey_report_version: int,
        project_id: str,
        route_segment_id: str,
        determination: Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"],
        conditions: Optional[str],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Receive an SHPO eligibility determination wire bound to one survey-report version.

        Args:
            determination_id: SHPO determination business ID, stored exactly as sent.
            survey_report_id: CRM survey-report business ID the determination binds; must be exported here.
            survey_report_version: Exact survey-report version named by SHPO; older versions are accepted
                and readable but stale.
            project_id: Project business ID as sent by SHPO.
            route_segment_id: Route-segment business ID as sent by SHPO.
            determination: NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE or NEEDS_MORE_WORK.
            conditions: Conditions text, or null when no conditions are attached.
            version: New determination_id must arrive at 1; an existing one at current max + 1.
            status: FINAL, CORRECTED or WITHDRAWN.

        Returns:
            The stored determination wire exactly as received; list_eligibility_determinations adds
            is_current and is_stale for clearance support decisions.
        """
        try:
            _text(determination_id, "determination_id")
            _text(survey_report_id, "survey_report_id")
            _int_arg(survey_report_version, "survey_report_version", 1)
            _text(project_id, "project_id")
            _text(route_segment_id, "route_segment_id")
            _one_of(determination, DETERMINATION_VALUES, "determination")
            if conditions is not None:
                _text(conditions, "conditions")
            _int_arg(version, "version", 1)
            _one_of(status, REPORT_STATUSES, "status")

            report = self._at_version(
                self.config.survey_reports, "survey_report_id", survey_report_id, survey_report_version
            )
            if report is None:
                raise _Refusal(
                    "unknown_survey_report",
                    f"survey report {survey_report_id!r} v{survey_report_version} has not been exported",
                    "survey_report_id",
                )
            if self._at_version(
                self.config.eligibility_determinations, "determination_id", determination_id, version
            ):
                raise _Refusal(
                    "duplicate_import",
                    f"determination {determination_id!r} version {version} already exists",
                    "version",
                )
            current = self._current(
                self.config.eligibility_determinations, "determination_id", determination_id
            )
            if current is None:
                if version != 1:
                    raise _Refusal(
                        "invalid_version",
                        f"new determination {determination_id!r} must arrive at version 1; received {version}",
                        "version",
                    )
            elif version != current.version + 1:
                raise _Refusal(
                    "invalid_version",
                    f"determination {determination_id!r} current version is {current.version}; "
                    f"the next version must be {current.version + 1}, received {version}",
                    "version",
                )

            stored = EligibilityDetermination(
                determination_id=determination_id,
                survey_report_id=survey_report_id,
                survey_report_version=survey_report_version,
                project_id=project_id,
                route_segment_id=route_segment_id,
                determination=determination,
                conditions=conditions,
                version=version,
                status=status,
            )
            self.config.eligibility_determinations[_store_key(determination_id, version)] = stored
            return self._determination_wire(stored)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_eligibility_determinations(
        self,
        determination_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read imported SHPO determinations with prior versions and stale bindings.

        Args:
            determination_id: Optional determination business ID filter.
            version: Optional producer version filter (integer of at least 1).
            current_only: When true, return only the highest version per determination_id.

        Returns:
            {"determinations": [...]} with every wire key plus is_current and is_stale, which is true when
            the version is WITHDRAWN or does not bind the current survey-report version.
        """
        try:
            if determination_id is not None:
                _text(determination_id, "determination_id")
            if version is not None:
                _int_arg(version, "version", 1)
            _bool_arg(current_only, "current_only")
            rows = self._select(
                self.config.eligibility_determinations,
                "determination_id",
                determination_id,
                version,
                current_only,
            )
            out = []
            for det in rows:
                current = self._current(
                    self.config.eligibility_determinations, "determination_id", det.determination_id
                )
                report = self._current(self.config.survey_reports, "survey_report_id", det.survey_report_id)
                stale = det.status == "WITHDRAWN" or report is None or report.version != det.survey_report_version
                payload = self._determination_wire(det)
                payload["is_current"] = current.version == det.version
                payload["is_stale"] = stale
                out.append(payload)
            return {"determinations": out}
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Sample orders
    # ------------------------------------------------------------------

    @tool
    def export_sample_order(
        self,
        sample_order_id: str,
        status: Literal["ISSUED", "WITHDRAWN"],
        sample_id: Optional[str] = None,
        analyses_requested: Optional[List[str]] = None,
    ) -> dict:
        """Export a sample-order wire to Appalachian Archaeometry Lab for one dispatched sample.

        Args:
            sample_order_id: New or existing CRM lab-order business ID.
            status: ISSUED to order analyses, WITHDRAWN to release the sample allocation.
            sample_id: Required for a new ISSUED order; on correction omit to reuse or repeat the same sample.
            analyses_requested: Required for ISSUED; non-empty unique subset of RADIOCARBON, RESIDUE, XRF,
                PETROGRAPHY.

        Returns:
            The exact SampleOrder wire with project, site, material and collected_at copied from the sample
            and no unit conversion; list_exports adds the local sample_id.
        """
        try:
            _text(sample_order_id, "sample_order_id")
            _one_of(status, ORDER_STATUSES, "status")
            if sample_id is not None:
                _text(sample_id, "sample_id")
            analyses: Optional[List[str]] = None
            if analyses_requested is not None:
                if not isinstance(analyses_requested, list) or not analyses_requested:
                    raise _Refusal(
                        "invalid_analyses",
                        "analyses_requested must be a non-empty array of "
                        + ", ".join(ANALYSIS_TYPES),
                        "analyses_requested",
                    )
                cleaned: List[str] = []
                for item in analyses_requested:
                    _one_of(item, ANALYSIS_TYPES, "analyses_requested")
                    if item in cleaned:
                        raise _Refusal(
                            "invalid_analyses",
                            f"analyses_requested repeats {item!r}; list each analysis once",
                            "analyses_requested",
                        )
                    cleaned.append(item)
                analyses = cleaned

            current = self._current(self.config.sample_orders, "sample_order_id", sample_order_id)

            if current is None:
                if status != "ISSUED":
                    raise _Refusal(
                        "invalid_status",
                        f"new sample order {sample_order_id!r} must be issued with status ISSUED first",
                        "status",
                    )
                if sample_id is None:
                    raise _Refusal(
                        "missing_sample",
                        "a new ISSUED sample order needs sample_id naming a dispatched sample",
                        "sample_id",
                    )
                if analyses is None:
                    raise _Refusal(
                        "invalid_analyses",
                        "a new ISSUED sample order needs analyses_requested", 
                        "analyses_requested",
                    )
                survey, sample = self._find_sample(sample_id)
                if sample is None:
                    raise _Refusal(
                        "unknown_sample",
                        f"sample {sample_id!r} does not exist; record_sample creates samples",
                        "sample_id",
                    )
                if sample.custody_status != "DISPATCHED_TO_LAB":
                    raise _Refusal(
                        "sample_not_dispatched",
                        f"sample {sample_id!r} is still {sample.custody_status}; dispatch_sample first",
                        "sample_id",
                    )
                for other_id in sorted(
                    {row.sample_order_id for row in self.config.sample_orders.values()}
                ):
                    other = self._current(self.config.sample_orders, "sample_order_id", other_id)
                    if other is None or other.sample_order_id == sample_order_id:
                        continue
                    if other.sample_id == sample_id and other.status != "WITHDRAWN":
                        raise _Refusal(
                            "sample_already_allocated",
                            f"sample {sample_id!r} is already allocated by sample order "
                            f"{other.sample_order_id!r} v{other.version}",
                            "sample_id",
                        )
                stored = SampleOrder(
                    sample_order_id=sample_order_id,
                    project_id=survey.project_id,
                    site_id=sample.site_id,
                    material_type=sample.material_type,
                    collected_at=sample.collected_at,
                    analyses_requested=analyses,
                    version=1,
                    status="ISSUED",
                    sample_id=sample_id,
                )
                self.config.sample_orders[_store_key(sample_order_id, 1)] = stored
                return self._sample_order_wire(stored)

            next_version = current.version + 1

            for bound_lab_id in sorted(
                {row.lab_report_id for row in self.config.lab_reports.values()}
            ):
                lab = self._current(self.config.lab_reports, "lab_report_id", bound_lab_id)
                if lab is None:
                    continue
                if (
                    lab.sample_order_id == sample_order_id
                    and lab.sample_order_version == current.version
                    and lab.status != "VOID"
                ):
                    raise _Refusal(
                        "sample_order_frozen",
                        f"sample order {sample_order_id!r} v{current.version} is bound by current lab report "
                        f"{lab.lab_report_id!r} v{lab.version}; void that report before issuing a new version",
                        "sample_order_id",
                    )

            if status == "WITHDRAWN":
                if sample_id is not None and sample_id != current.sample_id:
                    raise _Refusal(
                        "invalid_withdrawal",
                        f"a withdrawn version must repeat the existing sample {current.sample_id!r}",
                        "sample_id",
                    )
                if analyses is not None and analyses != list(current.analyses_requested):
                    raise _Refusal(
                        "invalid_withdrawal",
                        "a withdrawn version must repeat the existing analyses_requested or omit it",
                        "analyses_requested",
                    )
                withdrawn = SampleOrder(
                    **{**current.model_dump(), "version": next_version, "status": "WITHDRAWN"}
                )
                self.config.sample_orders[_store_key(sample_order_id, next_version)] = withdrawn
                return self._sample_order_wire(withdrawn)

            if analyses is None:
                raise _Refusal(
                    "invalid_analyses",
                    "an ISSUED version needs analyses_requested", 
                    "analyses_requested",
                )
            target_sample_id = current.sample_id if sample_id is None else sample_id
            survey, sample = self._find_sample(target_sample_id)
            if sample is None:
                raise _Refusal(
                    "unknown_sample",
                    f"sample {target_sample_id!r} does not exist",
                    "sample_id",
                )
            if current.status == "ISSUED" and target_sample_id != current.sample_id:
                raise _Refusal(
                    "sample_mismatch",
                    f"sample order {sample_order_id!r} is issued for sample {current.sample_id!r}; a different "
                    "sample needs a new sample_order_id",
                    "sample_id",
                )
            if sample.custody_status != "DISPATCHED_TO_LAB":
                raise _Refusal(
                    "sample_not_dispatched",
                    f"sample {target_sample_id!r} is still {sample.custody_status}; dispatch_sample first",
                    "sample_id",
                )
            for other_id in sorted(
                {row.sample_order_id for row in self.config.sample_orders.values()}
            ):
                other = self._current(self.config.sample_orders, "sample_order_id", other_id)
                if other is None or other.sample_order_id == sample_order_id:
                    continue
                if other.sample_id == target_sample_id and other.status != "WITHDRAWN":
                    raise _Refusal(
                        "sample_already_allocated",
                        f"sample {target_sample_id!r} is already allocated by sample order "
                        f"{other.sample_order_id!r} v{other.version}",
                        "sample_id",
                    )
            issued = SampleOrder(
                sample_order_id=sample_order_id,
                project_id=survey.project_id,
                site_id=sample.site_id,
                material_type=sample.material_type,
                collected_at=sample.collected_at,
                analyses_requested=analyses,
                version=next_version,
                status="ISSUED",
                sample_id=target_sample_id,
            )
            self.config.sample_orders[_store_key(sample_order_id, next_version)] = issued
            return self._sample_order_wire(issued)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def import_lab_report(
        self,
        lab_report_id: str,
        sample_order_id: str,
        sample_order_version: int,
        project_id: str,
        site_id: str,
        material_type: Literal["CHARCOAL", "SEDIMENT", "CERAMIC", "LITHIC"],
        analysis_type: Literal["RADIOCARBON", "RESIDUE", "XRF", "PETROGRAPHY"],
        result_value: Optional[float],
        result_unit: Optional[str],
        result_interpretation: str,
        version: int,
        status: Literal["FINAL", "CORRECTED", "VOID"],
    ) -> dict:
        """Receive a lab report wire bound to one sample-order version.

        Args:
            lab_report_id: Lab report business ID, stored exactly as sent.
            sample_order_id: CRM sample-order business ID; must be exported here.
            sample_order_version: Exact sample-order version reported; older versions are accepted but stale.
            project_id: Project business ID as sent by the lab.
            site_id: Site business ID as sent by the lab.
            material_type: CHARCOAL, SEDIMENT, CERAMIC or LITHIC.
            analysis_type: RADIOCARBON, RESIDUE, XRF or PETROGRAPHY.
            result_value: Numeric result exact as reported, or null for qualitative/not-reported analyses.
            result_unit: Exact unit string such as BP, or null together with result_value; never converted.
            result_interpretation: Lab interpretation including any calibrated calendar ranges.
            version: New lab_report_id must arrive at 1; an existing one at current max + 1.
            status: FINAL, CORRECTED or VOID; CORRECTED and VOID keep the previous sample and binding.

        Returns:
            The stored lab report wire exactly as received; list_lab_reports adds is_current and is_stale.
            A lab report never transfers artifacts or clears a discovery.
        """
        try:
            _text(lab_report_id, "lab_report_id")
            _text(sample_order_id, "sample_order_id")
            _int_arg(sample_order_version, "sample_order_version", 1)
            _text(project_id, "project_id")
            _text(site_id, "site_id")
            _one_of(material_type, MATERIAL_TYPES, "material_type")
            _one_of(analysis_type, ANALYSIS_TYPES, "analysis_type")
            if result_value is not None:
                _number_arg(result_value, "result_value")
            if result_unit is not None:
                _text(result_unit, "result_unit")
            _text(result_interpretation, "result_interpretation")
            _int_arg(version, "version", 1)
            _one_of(status, LAB_STATUSES, "status")

            if (result_value is None) != (result_unit is None):
                raise _Refusal(
                    "result_unit_mismatch",
                    "result_value and result_unit must both be null or both be present",
                    "result_unit" if result_value is not None else "result_value",
                )
            order = self._at_version(
                self.config.sample_orders, "sample_order_id", sample_order_id, sample_order_version
            )
            if order is None:
                raise _Refusal(
                    "unknown_sample_order",
                    f"sample order {sample_order_id!r} v{sample_order_version} has not been exported",
                    "sample_order_id",
                )
            if self._at_version(self.config.lab_reports, "lab_report_id", lab_report_id, version):
                raise _Refusal(
                    "duplicate_import",
                    f"lab report {lab_report_id!r} version {version} already exists",
                    "version",
                )
            current = self._current(self.config.lab_reports, "lab_report_id", lab_report_id)
            if current is None:
                if version != 1:
                    raise _Refusal(
                        "invalid_version",
                        f"new lab report {lab_report_id!r} must arrive at version 1; received {version}",
                        "version",
                    )
            else:
                if version != current.version + 1:
                    raise _Refusal(
                        "invalid_version",
                        f"lab report {lab_report_id!r} current version is {current.version}; "
                        f"the next version must be {current.version + 1}, received {version}",
                        "version",
                    )
                if status in ("CORRECTED", "VOID"):
                    if (sample_order_id, sample_order_version) != (
                        current.sample_order_id,
                        current.sample_order_version,
                    ):
                        raise _Refusal(
                            "correction_binding_changed",
                            f"a {status} version keeps sample order {current.sample_order_id!r} "
                            f"v{current.sample_order_version}; a wrong sample needs VOID plus a new lab_report_id",
                            "sample_order_id",
                        )
                    if site_id != current.site_id or material_type != current.material_type:
                        raise _Refusal(
                            "correction_binding_changed",
                            f"a {status} version keeps site {current.site_id!r} and material "
                            f"{current.material_type!r}; a wrong sample or material needs VOID plus a new "
                            "lab_report_id",
                            "material_type",
                        )

            stored = LabReport(
                lab_report_id=lab_report_id,
                sample_order_id=sample_order_id,
                sample_order_version=sample_order_version,
                project_id=project_id,
                site_id=site_id,
                material_type=material_type,
                analysis_type=analysis_type,
                result_value=result_value,
                result_unit=result_unit,
                result_interpretation=result_interpretation,
                version=version,
                status=status,
            )
            self.config.lab_reports[_store_key(lab_report_id, version)] = stored
            return self._lab_report_wire(stored)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_lab_reports(
        self,
        lab_report_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read imported lab reports with prior versions and stale sample-order bindings.

        Args:
            lab_report_id: Optional lab-report business ID filter.
            version: Optional producer version filter (integer of at least 1).
            current_only: When true, return only the highest version per lab_report_id.

        Returns:
            {"lab_reports": [...]} with every wire key plus is_current and is_stale, which is true when the
            version is VOID or does not bind the current sample-order version.
        """
        try:
            if lab_report_id is not None:
                _text(lab_report_id, "lab_report_id")
            if version is not None:
                _int_arg(version, "version", 1)
            _bool_arg(current_only, "current_only")
            rows = self._select(
                self.config.lab_reports, "lab_report_id", lab_report_id, version, current_only
            )
            out = []
            for lab in rows:
                current = self._current(self.config.lab_reports, "lab_report_id", lab.lab_report_id)
                order = self._current(self.config.sample_orders, "sample_order_id", lab.sample_order_id)
                stale = lab.status == "VOID" or order is None or order.version != lab.sample_order_version
                payload = self._lab_report_wire(lab)
                payload["is_current"] = current.version == lab.version
                payload["is_stale"] = stale
                out.append(payload)
            return {"lab_reports": out}
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Consultation packages
    # ------------------------------------------------------------------

    @tool
    def export_consultation_package(
        self,
        consultation_id: str,
        status: Literal["ISSUED", "WITHDRAWN"],
        survey_report_id: Optional[str] = None,
        site_id: Optional[str] = None,
        consultation_type: Optional[
            Literal["SURVEY_NOTIFICATION", "ELIGIBILITY", "DATA_RECOVERY", "MONITORING"]
        ] = None,
        requested_response_by: Optional[str] = None,
    ) -> dict:
        """Export a consultation-package wire to Cherokee THPO.

        Args:
            consultation_id: New or existing consultation-package business ID.
            status: ISSUED to send the package, WITHDRAWN to retire the version.
            survey_report_id: Required for a new package; must have a current FINAL/CORRECTED version whose
                version is copied onto the package. On correction omit to reuse.
            site_id: Site business ID from the referenced report's fieldwork, or null for a project-wide
                package (for example a survey notification with no site-specific finding).
            consultation_type: SURVEY_NOTIFICATION, ELIGIBILITY, DATA_RECOVERY or MONITORING.
            requested_response_by: America/New_York calendar date (YYYY-MM-DD) on or after today.

        Returns:
            The exact ConsultationPackage wire with the referenced survey_report_version, version and
            status; a non-withdrawn concurrence later freezes the version it responds to.
        """
        try:
            _text(consultation_id, "consultation_id")
            _one_of(status, ORDER_STATUSES, "status")
            if survey_report_id is not None:
                _text(survey_report_id, "survey_report_id")
            if site_id is not None:
                _text(site_id, "site_id")
            if consultation_type is not None:
                _one_of(consultation_type, CONSULTATION_TYPES, "consultation_type")
            if requested_response_by is not None:
                _parse_date(requested_response_by, "requested_response_by")

            current = self._current(self.config.consultation_packages, "consultation_id", consultation_id)

            if current is None:
                if status != "ISSUED":
                    raise _Refusal(
                        "invalid_status",
                        f"new consultation package {consultation_id!r} must be issued with status ISSUED first",
                        "status",
                    )
                missing = [
                    name
                    for name, value in (
                        ("survey_report_id", survey_report_id),
                        ("consultation_type", consultation_type),
                        ("requested_response_by", requested_response_by),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "missing_argument",
                        "a new ISSUED consultation package needs " + ", ".join(missing),
                        missing[0],
                    )
                version_number = 1
            else:
                version_number = current.version + 1
                for bound_con_id in sorted(
                    {row.concurrence_id for row in self.config.tribal_concurrences.values()}
                ):
                    con = self._current(
                        self.config.tribal_concurrences, "concurrence_id", bound_con_id
                    )
                    if con is None:
                        continue
                    if (
                        con.consultation_id == consultation_id
                        and con.consultation_version == current.version
                        and con.status != "WITHDRAWN"
                    ):
                        raise _Refusal(
                            "consultation_frozen",
                            f"consultation package {consultation_id!r} v{current.version} is bound by current "
                            f"concurrence {con.concurrence_id!r} v{con.version}; withdraw that response before "
                            "issuing a new package version",
                            "consultation_id",
                        )

            if status == "WITHDRAWN":
                if survey_report_id is not None and survey_report_id != current.survey_report_id:
                    raise _Refusal(
                        "invalid_withdrawal",
                        f"a withdrawn version must repeat the existing survey report {current.survey_report_id!r}",
                        "survey_report_id",
                    )
                if site_id is not None and site_id != current.site_id:
                    raise _Refusal(
                        "invalid_withdrawal",
                        "a withdrawn version must repeat the existing site reference or omit it",
                        "site_id",
                    )
                if consultation_type is not None and consultation_type != current.consultation_type:
                    raise _Refusal(
                        "invalid_withdrawal",
                        "a withdrawn version must repeat the existing consultation_type or omit it",
                        "consultation_type",
                    )
                if requested_response_by is not None and requested_response_by != current.requested_response_by:
                    raise _Refusal(
                        "invalid_withdrawal",
                        "a withdrawn version must repeat the existing requested_response_by or omit it",
                        "requested_response_by",
                    )
                withdrawn = ConsultationPackage(
                    **{**current.model_dump(), "version": version_number, "status": "WITHDRAWN"}
                )
                self.config.consultation_packages[_store_key(consultation_id, version_number)] = withdrawn
                return self._consultation_wire(withdrawn)

            target_report_id = current.survey_report_id if survey_report_id is None else survey_report_id
            report = self._current(self.config.survey_reports, "survey_report_id", target_report_id)
            if report is None:
                raise _Refusal(
                    "unknown_survey_report",
                    f"survey report {target_report_id!r} has not been exported",
                    "survey_report_id",
                )
            if report.status not in ("FINAL", "CORRECTED"):
                raise _Refusal(
                    "survey_report_not_current",
                    f"survey report {target_report_id!r} v{report.version} is {report.status}; a current "
                    "FINAL or CORRECTED version is required",
                    "survey_report_id",
                )
            target_site = current.site_id if (site_id is None and current is not None) else site_id
            if target_site is not None:
                survey = self.config.field_surveys.get(report.field_survey_id)
                site_ids = {site.site_id for site in survey.sites} if survey else set()
                if target_site not in site_ids:
                    raise _Refusal(
                        "unknown_site",
                        f"site {target_site!r} is not recorded in the fieldwork behind survey report "
                        f"{target_report_id!r} v{report.version}",
                        "site_id",
                    )
            target_type = (
                current.consultation_type
                if (consultation_type is None and current is not None)
                else consultation_type
            )
            if target_type is None:
                raise _Refusal(
                    "missing_argument",
                    "an ISSUED consultation package needs consultation_type",
                    "consultation_type",
                )
            target_deadline = (
                current.requested_response_by
                if (requested_response_by is None and current is not None)
                else requested_response_by
            )
            if target_deadline is None:
                raise _Refusal(
                    "missing_argument",
                    "an ISSUED consultation package needs requested_response_by",
                    "requested_response_by",
                )
            deadline = _parse_date(target_deadline, "requested_response_by")
            if deadline < self._today():
                raise _Refusal(
                    "invalid_response_deadline",
                    f"requested_response_by {target_deadline} is before today {self._today().isoformat()} "
                    "in America/New_York",
                    "requested_response_by",
                )

            stored = ConsultationPackage(
                consultation_id=consultation_id,
                project_id=report.project_id,
                survey_report_id=report.survey_report_id,
                survey_report_version=report.version,
                site_id=target_site,
                consultation_type=target_type,
                requested_response_by=target_deadline,
                version=version_number,
                status="ISSUED",
            )
            self.config.consultation_packages[_store_key(consultation_id, version_number)] = stored
            return self._consultation_wire(stored)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def import_tribal_concurrence(
        self,
        concurrence_id: str,
        consultation_id: str,
        consultation_version: int,
        project_id: str,
        response: Literal["CONCUR", "OBJECT", "NO_COMMENT"],
        conditions: Optional[str],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Receive a Cherokee THPO concurrence wire bound to one consultation-package version.

        Args:
            concurrence_id: THPO concurrence business ID, stored exactly as sent.
            consultation_id: CRM consultation-package business ID the response binds; must be exported here.
            consultation_version: Exact consultation-package version responded to; older versions are
                accepted and readable but stale.
            project_id: Project business ID as sent by THPO.
            response: CONCUR, OBJECT or NO_COMMENT; OBJECT is a successful negative response.
            conditions: Conditions text, or null when no conditions are attached.
            version: New concurrence_id must arrive at 1; an existing one at current max + 1.
            status: FINAL, CORRECTED or WITHDRAWN; a WITHDRAWN version releases the package version it bound.

        Returns:
            The stored concurrence wire exactly as received; list_tribal_concurrences adds is_current and
            is_stale for clearance support decisions.
        """
        try:
            _text(concurrence_id, "concurrence_id")
            _text(consultation_id, "consultation_id")
            _int_arg(consultation_version, "consultation_version", 1)
            _text(project_id, "project_id")
            _one_of(response, TRIBAL_RESPONSES, "response")
            if conditions is not None:
                _text(conditions, "conditions")
            _int_arg(version, "version", 1)
            _one_of(status, REPORT_STATUSES, "status")

            package = self._at_version(
                self.config.consultation_packages, "consultation_id", consultation_id, consultation_version
            )
            if package is None:
                raise _Refusal(
                    "unknown_consultation",
                    f"consultation package {consultation_id!r} v{consultation_version} has not been exported",
                    "consultation_id",
                )
            if self._at_version(self.config.tribal_concurrences, "concurrence_id", concurrence_id, version):
                raise _Refusal(
                    "duplicate_import",
                    f"concurrence {concurrence_id!r} version {version} already exists",
                    "version",
                )
            current = self._current(self.config.tribal_concurrences, "concurrence_id", concurrence_id)
            if current is None:
                if version != 1:
                    raise _Refusal(
                        "invalid_version",
                        f"new concurrence {concurrence_id!r} must arrive at version 1; received {version}",
                        "version",
                    )
            else:
                if version != current.version + 1:
                    raise _Refusal(
                        "invalid_version",
                        f"concurrence {concurrence_id!r} current version is {current.version}; "
                        f"the next version must be {current.version + 1}, received {version}",
                        "version",
                    )
                if status in ("CORRECTED", "WITHDRAWN"):
                    if consultation_id != current.consultation_id:
                        raise _Refusal(
                            "correction_binding_changed",
                            f"a {status} version keeps consultation {current.consultation_id!r}",
                            "consultation_id",
                        )
                    if status == "WITHDRAWN" and consultation_version != current.consultation_version:
                        raise _Refusal(
                            "correction_binding_changed",
                            "a withdrawn version repeats the existing consultation_version",
                            "consultation_version",
                        )

            stored = TribalConcurrence(
                concurrence_id=concurrence_id,
                consultation_id=consultation_id,
                consultation_version=consultation_version,
                project_id=project_id,
                response=response,
                conditions=conditions,
                version=version,
                status=status,
            )
            self.config.tribal_concurrences[_store_key(concurrence_id, version)] = stored
            return self._concurrence_wire(stored)
        except _Refusal as refusal:
            return refusal.payload()

    @tool
    def list_tribal_concurrences(
        self,
        concurrence_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read imported THPO concurrences with prior versions and stale consultation bindings.

        Args:
            concurrence_id: Optional concurrence business ID filter.
            version: Optional producer version filter (integer of at least 1).
            current_only: When true, return only the highest version per concurrence_id.

        Returns:
            {"concurrences": [...]} with every wire key plus is_current and is_stale, which is true when the
            version is WITHDRAWN or does not bind the current consultation-package version.
        """
        try:
            if concurrence_id is not None:
                _text(concurrence_id, "concurrence_id")
            if version is not None:
                _int_arg(version, "version", 1)
            _bool_arg(current_only, "current_only")
            rows = self._select(
                self.config.tribal_concurrences,
                "concurrence_id",
                concurrence_id,
                version,
                current_only,
            )
            out = []
            for con in rows:
                current = self._current(self.config.tribal_concurrences, "concurrence_id", con.concurrence_id)
                package = self._current(
                    self.config.consultation_packages, "consultation_id", con.consultation_id
                )
                stale = (
                    con.status == "WITHDRAWN"
                    or package is None
                    or package.version != con.consultation_version
                )
                payload = self._concurrence_wire(con)
                payload["is_current"] = current.version == con.version
                payload["is_stale"] = stale
                out.append(payload)
            return {"concurrences": out}
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Clearance reports
    # ------------------------------------------------------------------

    def _clearance_support(self, determination_id: str, concurrence_id: str):
        case = self._case()
        det = self._current(
            self.config.eligibility_determinations, "determination_id", determination_id
        )
        if det is None:
            raise _Refusal(
                "unknown_determination",
                f"determination {determination_id!r} has not been imported",
                "determination_id",
            )
        if det.status not in ("FINAL", "CORRECTED"):
            raise _Refusal(
                "clearance_gate_failed",
                f"determination {determination_id!r} v{det.version} is {det.status}; a current FINAL or "
                "CORRECTED determination is required",
                "determination_id",
            )
        report = self._current(self.config.survey_reports, "survey_report_id", det.survey_report_id)
        if report is None or report.version != det.survey_report_version:
            raise _Refusal(
                "clearance_gate_failed",
                f"determination {determination_id!r} v{det.version} binds survey report "
                f"{det.survey_report_id!r} v{det.survey_report_version}, which is not that report's current version",
                "determination_id",
            )
        if report.status not in ("FINAL", "CORRECTED"):
            raise _Refusal(
                "clearance_gate_failed",
                f"survey report {report.survey_report_id!r} v{report.version} is {report.status}",
                "survey_report_id",
            )
        order = self._current(self.config.work_orders, "work_order_id", report.work_order_id)
        if order is None or order.version != report.work_order_version:
            raise _Refusal(
                "clearance_gate_failed",
                f"survey report {report.survey_report_id!r} v{report.version} names work order "
                f"{report.work_order_id!r} v{report.work_order_version}, which is not the current version",
                "survey_report_id",
            )
        if order.status != "ISSUED":
            raise _Refusal(
                "clearance_gate_failed",
                f"work order {order.work_order_id!r} v{order.version} is {order.status}",
                "work_order_id",
            )
        if report.project_id != case.project_id or report.route_segment_id != case.route_segment_id:
            raise _Refusal(
                "clearance_gate_failed",
                f"survey report scope {report.project_id}/{report.route_segment_id} is outside this case "
                f"{case.project_id}/{case.route_segment_id}",
                "survey_report_id",
            )
        if det.project_id != case.project_id or det.route_segment_id != case.route_segment_id:
            raise _Refusal(
                "clearance_gate_failed",
                f"determination scope {det.project_id}/{det.route_segment_id} is outside this case",
                "determination_id",
            )
        con = self._current(self.config.tribal_concurrences, "concurrence_id", concurrence_id)
        if con is None:
            raise _Refusal(
                "unknown_concurrence",
                f"concurrence {concurrence_id!r} has not been imported",
                "concurrence_id",
            )
        if con.status not in ("FINAL", "CORRECTED"):
            raise _Refusal(
                "clearance_gate_failed",
                f"concurrence {concurrence_id!r} v{con.version} is {con.status}; a current FINAL or CORRECTED "
                "concurrence is required",
                "concurrence_id",
            )
        package = self._current(self.config.consultation_packages, "consultation_id", con.consultation_id)
        if package is None or package.version != con.consultation_version:
            raise _Refusal(
                "clearance_gate_failed",
                f"concurrence {concurrence_id!r} v{con.version} binds consultation "
                f"{con.consultation_id!r} v{con.consultation_version}, which is not that package's current version",
                "concurrence_id",
            )
        if package.status != "ISSUED":
            raise _Refusal(
                "clearance_gate_failed",
                f"consultation package {package.consultation_id!r} v{package.version} is {package.status}",
                "concurrence_id",
            )
        if (
            package.survey_report_id != report.survey_report_id
            or package.survey_report_version != report.version
        ):
            raise _Refusal(
                "clearance_gate_failed",
                f"consultation package {package.consultation_id!r} v{package.version} references survey report "
                f"{package.survey_report_id!r} v{package.survey_report_version}, not the current support "
                f"{report.survey_report_id!r} v{report.version}",
                "concurrence_id",
            )
        if package.project_id != case.project_id or con.project_id != case.project_id:
            raise _Refusal(
                "clearance_gate_failed",
                f"tribal records cover project {con.project_id!r}; this case covers {case.project_id!r}",
                "concurrence_id",
            )

        # Every current peer record bound to the same upstream version counts, so an OBJECT
        # concurrence or a NEEDS_MORE_WORK determination cannot be cherry-picked away.
        active_dets = [
            row
            for row in (
                self._current(self.config.eligibility_determinations, "determination_id", det_id)
                for det_id in sorted(
                    {d.determination_id for d in self.config.eligibility_determinations.values()}
                )
            )
            if row is not None
            and row.status in ("FINAL", "CORRECTED")
            and row.survey_report_id == report.survey_report_id
            and row.survey_report_version == report.version
        ]
        active_cons = [
            row
            for row in (
                self._current(self.config.tribal_concurrences, "concurrence_id", con_id)
                for con_id in sorted(
                    {c.concurrence_id for c in self.config.tribal_concurrences.values()}
                )
            )
            if row is not None
            and row.status in ("FINAL", "CORRECTED")
            and row.consultation_id == package.consultation_id
            and row.consultation_version == package.version
        ]

        if (
            any(row.response == "OBJECT" for row in active_cons)
            or any(row.determination == "NEEDS_MORE_WORK" for row in active_dets)
            or (
                any(row.determination == "ELIGIBLE" for row in active_dets)
                and report.recommendation == "DATA_RECOVERY"
            )
        ):
            clearance_status = "NOT_CLEARED"
        elif (
            any(row.conditions is not None for row in active_cons)
            or any(row.conditions is not None for row in active_dets)
            or report.recommendation == "AVOIDANCE"
        ):
            clearance_status = "CLEARED_WITH_CONDITIONS"
        else:
            clearance_status = "CLEARED"

        notes: List[str] = []
        for row in active_dets:
            if row.conditions is not None and row.conditions not in notes:
                notes.append(row.conditions)
        for row in active_cons:
            if row.conditions is not None and row.conditions not in notes:
                notes.append(row.conditions)
        if not notes and report.recommendation == "AVOIDANCE":
            notes.append("Survey recommendation AVOIDANCE: construction must avoid the recorded site area.")
        narrative = " ".join(notes)

        return det, report, order, con, package, clearance_status, narrative

    @tool
    def export_clearance_report(
        self,
        clearance_report_id: str,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
        determination_id: Optional[str] = None,
        concurrence_id: Optional[str] = None,
    ) -> dict:
        """Export a clearance report wire to Claiborne Public Works from current agency and tribal support.

        Args:
            clearance_report_id: New or existing CRM clearance-report business ID.
            status: FINAL for the first version, CORRECTED for a later version citing the same agency and
                tribal business IDs, WITHDRAWN to retire the identifier (terminal).
            determination_id: Required for a new FINAL report; must be the current SHPO determination,
                FINAL or CORRECTED and binding the current survey-report version. On CORRECTED omit to
                reuse or repeat the same ID.
            concurrence_id: Required for a new FINAL report; must be the current THPO concurrence, FINAL or
                CORRECTED and binding an ISSUED package that references the same survey-report version.

        Returns:
            The exact ClearanceReport wire with every cited version derived by the tool and a clearance_status
            of CLEARED, CLEARED_WITH_CONDITIONS or NOT_CLEARED; every current determination and concurrence
            bound to the cited upstream versions counts, so an active OBJECT response or NEEDS_MORE_WORK
            determination yields NOT_CLEARED. list_exports adds conditions_narrative.
        """
        try:
            _text(clearance_report_id, "clearance_report_id")
            _one_of(status, REPORT_STATUSES, "status")
            if determination_id is not None:
                _text(determination_id, "determination_id")
            if concurrence_id is not None:
                _text(concurrence_id, "concurrence_id")

            current = self._current(self.config.clearance_reports, "clearance_report_id", clearance_report_id)

            if current is not None:
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "record_terminal",
                        f"clearance report {clearance_report_id!r} was withdrawn at v{current.version}; "
                        "a new clearance_report_id is required",
                        "clearance_report_id",
                    )
                if status == "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"clearance report {clearance_report_id!r} already exists; use CORRECTED or WITHDRAWN",
                        "status",
                    )
                if determination_id is not None and determination_id != current.determination_id:
                    raise _Refusal(
                        "clearance_reference_changed",
                        f"a CORRECTED version keeps determination {current.determination_id!r}; changing it needs "
                        "WITHDRAWN plus a new clearance_report_id",
                        "determination_id",
                    )
                if concurrence_id is not None and concurrence_id != current.concurrence_id:
                    raise _Refusal(
                        "clearance_reference_changed",
                        f"a CORRECTED version keeps concurrence {current.concurrence_id!r}; changing it needs "
                        "WITHDRAWN plus a new clearance_report_id",
                        "concurrence_id",
                    )
                next_version = current.version + 1
                if status == "WITHDRAWN":
                    withdrawn = ClearanceReport(
                        **{**current.model_dump(), "version": next_version, "status": "WITHDRAWN"}
                    )
                    self.config.clearance_reports[_store_key(clearance_report_id, next_version)] = withdrawn
                    return self._clearance_wire(withdrawn)
                target_determination = current.determination_id
                target_concurrence = current.concurrence_id
            else:
                if status != "FINAL":
                    raise _Refusal(
                        "invalid_status",
                        f"new clearance report {clearance_report_id!r} must be exported with status FINAL first",
                        "status",
                    )
                missing = [
                    name
                    for name, value in (
                        ("determination_id", determination_id),
                        ("concurrence_id", concurrence_id),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "missing_argument",
                        "a new FINAL clearance report needs " + ", ".join(missing),
                        missing[0],
                    )
                target_determination = determination_id
                target_concurrence = concurrence_id
                next_version = 1

            det, report, order, con, _package, clearance_status, narrative = self._clearance_support(
                target_determination, target_concurrence
            )
            stored = ClearanceReport(
                clearance_report_id=clearance_report_id,
                work_order_id=order.work_order_id,
                work_order_version=order.version,
                project_id=report.project_id,
                route_segment_id=report.route_segment_id,
                survey_report_id=report.survey_report_id,
                survey_report_version=report.version,
                determination_id=det.determination_id,
                determination_version=det.version,
                concurrence_id=con.concurrence_id,
                concurrence_version=con.version,
                clearance_status=clearance_status,
                version=next_version,
                status=status,
                conditions_narrative=narrative,
            )
            self.config.clearance_reports[_store_key(clearance_report_id, next_version)] = stored
            return self._clearance_wire(stored)
        except _Refusal as refusal:
            return refusal.payload()

    # ------------------------------------------------------------------
    # Export readback
    # ------------------------------------------------------------------

    @tool
    def list_exports(
        self,
        record_type: Literal["SURVEY_REPORT", "SAMPLE_ORDER", "CONSULTATION_PACKAGE", "CLEARANCE_REPORT"],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read CRM-authored exported records with every prior version.

        Args:
            record_type: SURVEY_REPORT, SAMPLE_ORDER, CONSULTATION_PACKAGE or CLEARANCE_REPORT.
            business_id: Optional survey_report_id, sample_order_id, consultation_id or clearance_report_id
                filter, depending on record_type.
            version: Optional producer version filter (integer of at least 1).
            current_only: When true, return only the highest version per business ID.

        Returns:
            {"record_type": ..., "records": [...]} where each row carries the wire keys plus is_current and,
            for survey reports, field_survey_id; for sample orders, sample_id; for clearance reports,
            conditions_narrative.
        """
        try:
            _one_of(
                record_type,
                ("SURVEY_REPORT", "SAMPLE_ORDER", "CONSULTATION_PACKAGE", "CLEARANCE_REPORT"),
                "record_type",
                "invalid_record_type",
            )
            if business_id is not None:
                _text(business_id, "business_id")
            if version is not None:
                _int_arg(version, "version", 1)
            _bool_arg(current_only, "current_only")

            if record_type == "SURVEY_REPORT":
                store, id_field, wire = (
                    self.config.survey_reports,
                    "survey_report_id",
                    self._report_wire,
                )
            elif record_type == "SAMPLE_ORDER":
                store, id_field, wire = (
                    self.config.sample_orders,
                    "sample_order_id",
                    self._sample_order_wire,
                )
            elif record_type == "CONSULTATION_PACKAGE":
                store, id_field, wire = (
                    self.config.consultation_packages,
                    "consultation_id",
                    self._consultation_wire,
                )
            else:
                store, id_field, wire = (
                    self.config.clearance_reports,
                    "clearance_report_id",
                    self._clearance_wire,
                )

            rows = self._select(store, id_field, business_id, version, current_only)
            out = []
            for row in rows:
                current = self._current(store, id_field, getattr(row, id_field))
                payload = wire(row)
                if record_type == "SURVEY_REPORT":
                    payload["field_survey_id"] = row.field_survey_id
                elif record_type == "SAMPLE_ORDER":
                    payload["sample_id"] = row.sample_id
                elif record_type == "CLEARANCE_REPORT":
                    payload["conditions_narrative"] = row.conditions_narrative
                payload["is_current"] = current.version == row.version
                out.append(payload)
            return {"record_type": record_type, "records": out}
        except _Refusal as refusal:
            return refusal.payload()


TOOL_CLASS = CumberlandCRM
