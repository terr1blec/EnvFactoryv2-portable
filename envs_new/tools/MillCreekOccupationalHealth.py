"""MillCreekOccupationalHealth — occupational health nurse console state module.

Mill Creek Occupational Health in Walla Walla, Washington receives versioned Juniper
Works LLC (JW-0142) post-offer exam orders, records confidential physical-capacity and
drug-screen evidence, and exports versioned fitness determinations.
"""

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


EMPLOYER_ID = "JW-0142"
TIME_ZONE = "America/Los_Angeles"
CURRENCY = "USD"

EXAM_TYPES = ("PHYSICAL", "DRUG_SCREEN", "PHYSICAL_AND_DRUG")
DRUG_PANELS = ("NON_DOT_5", "DOT_5", "NONE")
PHYSICAL_PROTOCOLS = (
    "WAREHOUSE_MATERIAL_HANDLER",
    "MAINTENANCE_TECHNICIAN",
    "OFFICE",
    "CDL_DRIVER",
)
POSITION_CODES = ("MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2")
SITE_CODES = ("PLNT-01", "WHSE-02", "OFC-03")
ORDER_STATUSES = ("SUBMITTED", "CANCELLED")
DETERMINATION_RESULTS = ("FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN")
DETERMINATION_STATUSES = ("FINAL", "CORRECTED", "WITHDRAWN")
DRUG_TEST_RESULTS = ("NEGATIVE", "POSITIVE", "PENDING", "NOT_APPLICABLE")
LAB_RESULTS = ("NEGATIVE", "POSITIVE", "PENDING", "INVALID")
SPLIT_STATUSES = ("NOT_APPLICABLE", "AVAILABLE", "REQUESTED", "COMPLETED")
DRUG_EXAM_TYPES = ("DRUG_SCREEN", "PHYSICAL_AND_DRUG")
PHYSICAL_EXAM_TYPES = ("PHYSICAL", "PHYSICAL_AND_DRUG")
FINDING_KEYS = ("vitals", "vision", "hearing", "musculoskeletal", "lift_carry")

VISIT_PREFIX = "VIS-2026-"
EVALUATION_PREFIX = "PCE-2026-"
COLLECTION_PREFIX = "DSC-2026-"
DRAFT_PREFIX = "DFD-2026-"
DETERMINATION_PREFIX = "FIT-2026-"

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
DateStr = Annotated[str, Field(json_schema_extra={"format": "date"})]


class _Refusal(Exception):
    """A controlled refusal that leaves the state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, extra: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra or {}

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        error.update(self.extra)
        return {"success": False, "error": error}


# ----------------------------------------------------------------------------------
# calendar / instant helpers (no wall clock, no host time zone assumptions)
# ----------------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _nth_sunday(year: int, month: int, index: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (index - 1))


def _pacific_offset(utc_dt: datetime) -> timedelta:
    year = utc_dt.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2).day, 10, 0, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1).day, 9, 0, tzinfo=timezone.utc)
    return timedelta(hours=-7) if dst_start <= utc_dt < dst_end else timedelta(hours=-8)


def _local_date(instant: datetime) -> date:
    utc = instant.astimezone(timezone.utc)
    return (utc + _pacific_offset(utc)).date()


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _to_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-08-12T18:30:00Z.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} is not an ISO 8601 instant; accepted form is 2026-08-12T18:30:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} has no timezone offset; a timezone-aware instant is required.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _to_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a calendar date formatted YYYY-MM-DD in America/Los_Angeles.",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} value {value!r} is not a real calendar date; accepted form is YYYY-MM-DD.",
            field,
        )


def _add_months(value: date, months: int) -> date:
    total = value.month - 1 + months
    year = value.year + total // 12
    month = total % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


# ----------------------------------------------------------------------------------
# argument guards
# ----------------------------------------------------------------------------------


def _req_str(value: object, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; received {type(value).__name__}.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _opt_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_str(value, field)


def _req_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer; received {type(value).__name__}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}; received {value}.", field)
    return value


def _req_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean; received {type(value).__name__}.", field)
    return value


def _req_enum(value: object, field: str, allowed) -> str:
    _req_str(value, field)
    if value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _opt_number(value: object, field: str, minimum: Optional[float] = None, maximum: Optional[float] = None):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number; received {type(value).__name__}.", field)
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if minimum is not None and amount < Decimal(str(minimum)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}; received {value}.", field)
    if maximum is not None and amount > Decimal(str(maximum)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at most {maximum}; received {value}.", field)
    return float(amount)


def _req_str_list(value: object, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of strings; received {type(value).__name__}.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str):
            raise _Refusal("INVALID_ARGUMENT", f"{field} entries must be strings; received {type(item).__name__}.", field)
        if not item.strip():
            raise _Refusal("INVALID_ARGUMENT", f"{field} entries must be non-empty strings.", field)
        out.append(item)
    return out


def _req_findings(value: object, field: str, required_keys) -> Dict[str, str]:
    if not isinstance(value, dict):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an object of clinician-entered strings; received {type(value).__name__}.", field)
    out: Dict[str, str] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not key.strip():
            raise _Refusal("INVALID_ARGUMENT", f"{field} keys must be non-empty strings.", field)
        if not isinstance(item, str) or not item.strip():
            raise _Refusal("INVALID_ARGUMENT", f"{field}.{key} must be a non-empty clinician-entered string.", field)
        out[key] = item
    missing = [key for key in required_keys if key not in out]
    if missing:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} is missing required protocol components: {', '.join(missing)}.",
            field,
        )
    return out


def _validate_order_scope(exam_type: str, drug_panel: str, physical_protocol: Optional[str]) -> None:
    if exam_type == "PHYSICAL":
        if drug_panel != "NONE":
            raise _Refusal(
                "ORDER_SCOPE_INVALID",
                f"A PHYSICAL order carries drug_panel NONE; received {drug_panel!r}.",
                "drug_panel",
            )
        if physical_protocol is None:
            raise _Refusal(
                "ORDER_SCOPE_INVALID",
                "physical_protocol is required for PHYSICAL and PHYSICAL_AND_DRUG orders.",
                "physical_protocol",
            )
        return
    if exam_type == "DRUG_SCREEN":
        if drug_panel == "NONE":
            raise _Refusal(
                "ORDER_SCOPE_INVALID",
                "A DRUG_SCREEN order must carry NON_DOT_5 or DOT_5; drug_panel NONE adds no drug screen.",
                "drug_panel",
            )
        if physical_protocol is not None:
            raise _Refusal(
                "ORDER_SCOPE_INVALID",
                "physical_protocol must be null for a DRUG_SCREEN order.",
                "physical_protocol",
            )
        return
    if drug_panel == "NONE":
        raise _Refusal(
            "ORDER_SCOPE_INVALID",
            "A PHYSICAL_AND_DRUG order must carry NON_DOT_5 or DOT_5; drug_panel NONE adds no drug screen.",
            "drug_panel",
        )
    if physical_protocol is None:
        raise _Refusal(
            "ORDER_SCOPE_INVALID",
            "physical_protocol is required for PHYSICAL_AND_DRUG orders.",
            "physical_protocol",
        )


# ----------------------------------------------------------------------------------
# reference data
# ----------------------------------------------------------------------------------


class EmployerRef(BaseModel):
    employer_id: Literal["JW-0142"] = Field(default="JW-0142", description="Shared employer identifier.")
    name: str = Field(default="Juniper Works LLC", description="Employer legal name.")
    city: str = Field(default="Walla Walla", description="Employer city.")
    state: str = Field(default="WA", description="Employer state code.")
    country: str = Field(default="United States", description="Employer country.")
    time_zone: Literal["America/Los_Angeles"] = Field(default="America/Los_Angeles", description="IANA time zone for the employer's calendar dates.")
    currency: Literal["USD"] = Field(default="USD", description="Currency for monetary amounts.")


class SiteRef(BaseModel):
    site_code: Literal["PLNT-01", "WHSE-02", "OFC-03"] = Field(default="PLNT-01", description="Shared site code.")
    name: str = Field(default="Walla Walla Plant", description="Site name.")


class ExamTemplate(BaseModel):
    position_code: Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"] = Field(default="MAINT-TECH-2", description="Shared position code.")
    position_name: str = Field(default="Maintenance Technician II", description="Human readable position name.")
    default_exam_type: Literal["PHYSICAL", "DRUG_SCREEN", "PHYSICAL_AND_DRUG"] = Field(default="PHYSICAL_AND_DRUG", description="Clinic default exam type for the position.")
    default_drug_panel: Literal["NON_DOT_5", "DOT_5", "NONE"] = Field(default="NON_DOT_5", description="Clinic default drug panel for the position.")
    default_physical_protocol: Literal["WAREHOUSE_MATERIAL_HANDLER", "MAINTENANCE_TECHNICIAN", "OFFICE", "CDL_DRIVER"] = Field(default="MAINTENANCE_TECHNICIAN", description="Clinic default physical protocol for the position.")
    max_validity_months: int = Field(default=12, ge=1, le=24, description="Maximum reliance window in months; shorter clinician windows are permitted.")
    dot_required: bool = Field(default=False, description="Whether the position uses DOT drug testing and driver certification.")


class DrugPanelRef(BaseModel):
    drug_panel: Literal["NON_DOT_5", "DOT_5", "NONE"] = Field(default="NON_DOT_5", description="Panel code used on the wire.")
    description: str = Field(default="", description="What the panel collects.")
    split_specimen_required: bool = Field(default=False, description="Whether the panel is collected as a DOT split specimen.")


class PhysicalProtocolRef(BaseModel):
    physical_protocol: Literal["WAREHOUSE_MATERIAL_HANDLER", "MAINTENANCE_TECHNICIAN", "OFFICE", "CDL_DRIVER"] = Field(default="OFFICE", description="Protocol code used on the wire.")
    description: str = Field(default="", description="What the protocol evaluates.")
    max_validity_months: int = Field(default=12, ge=1, le=24, description="Maximum reliance window in months for a determination under this protocol.")


class ClinicClinician(BaseModel):
    clinician_id: str = Field(default="CLN-001", description="Local clinician, collector or MRO identifier.")
    name: str = Field(default="", description="Clinician display name.")
    credentials: str = Field(default="MD", description="Clinical credential, for example MD, DO, PA-C or ARNP.")
    roles: List[Literal["EXAMINER", "COLLECTOR", "MRO"]] = Field(default_factory=list, description="Clinic roles this person may fill.")
    fmcsa_examiner_number: Optional[str] = Field(default=None, description="FMCSA National Registry examiner number for CDL exams, or null.")
    dot_collector_trained: bool = Field(default=False, description="Whether the person is qualified for DOT urine collection.")
    mro_qualified: bool = Field(default=False, description="Whether the person is qualified as a DOT medical review officer.")
    active: bool = Field(default=True, description="Whether the person may be selected for new visits, collections or verification.")


def _default_sites() -> Dict[str, SiteRef]:
    rows = [
        SiteRef(site_code="PLNT-01", name="Walla Walla Plant"),
        SiteRef(site_code="WHSE-02", name="Eastgate Warehouse"),
        SiteRef(site_code="OFC-03", name="Administrative Office"),
    ]
    return {row.site_code: row for row in rows}


def _default_exam_templates() -> Dict[str, ExamTemplate]:
    rows = [
        ExamTemplate(
            position_code="MAINT-TECH-2",
            position_name="Maintenance Technician II",
            default_exam_type="PHYSICAL_AND_DRUG",
            default_drug_panel="NON_DOT_5",
            default_physical_protocol="MAINTENANCE_TECHNICIAN",
            max_validity_months=12,
            dot_required=False,
        ),
        ExamTemplate(
            position_code="PROD-ASSOC-1",
            position_name="Production Associate I",
            default_exam_type="PHYSICAL_AND_DRUG",
            default_drug_panel="NON_DOT_5",
            default_physical_protocol="WAREHOUSE_MATERIAL_HANDLER",
            max_validity_months=12,
            dot_required=False,
        ),
        ExamTemplate(
            position_code="CDL-DRIVER-1",
            position_name="Delivery Driver",
            default_exam_type="PHYSICAL_AND_DRUG",
            default_drug_panel="DOT_5",
            default_physical_protocol="CDL_DRIVER",
            max_validity_months=24,
            dot_required=True,
        ),
        ExamTemplate(
            position_code="OFFICE-ADMIN-2",
            position_name="Office Administrator",
            default_exam_type="PHYSICAL",
            default_drug_panel="NONE",
            default_physical_protocol="OFFICE",
            max_validity_months=12,
            dot_required=False,
        ),
    ]
    return {row.position_code: row for row in rows}


def _default_drug_panels() -> Dict[str, DrugPanelRef]:
    rows = [
        DrugPanelRef(
            drug_panel="DOT_5",
            description="Federal DOT five-panel split-specimen collection under a federal custody-and-control form.",
            split_specimen_required=True,
        ),
        DrugPanelRef(
            drug_panel="NON_DOT_5",
            description="Non-federal five-panel urine collection under a non-federal custody form.",
            split_specimen_required=False,
        ),
        DrugPanelRef(
            drug_panel="NONE",
            description="No drug screen ordered; physical examination only.",
            split_specimen_required=False,
        ),
    ]
    return {row.drug_panel: row for row in rows}


def _default_physical_protocols() -> Dict[str, PhysicalProtocolRef]:
    rows = [
        PhysicalProtocolRef(
            physical_protocol="WAREHOUSE_MATERIAL_HANDLER",
            description="Warehouse and material-handling capacity protocol: vitals, vision, hearing, musculoskeletal and lift-carry.",
            max_validity_months=12,
        ),
        PhysicalProtocolRef(
            physical_protocol="MAINTENANCE_TECHNICIAN",
            description="Maintenance technician capacity protocol for plant equipment work.",
            max_validity_months=12,
        ),
        PhysicalProtocolRef(
            physical_protocol="OFFICE",
            description="Office administrative capacity protocol.",
            max_validity_months=12,
        ),
        PhysicalProtocolRef(
            physical_protocol="CDL_DRIVER",
            description="DOT driver medical certification protocol performed by an FMCSA National Registry examiner.",
            max_validity_months=24,
        ),
    ]
    return {row.physical_protocol: row for row in rows}


def _default_restrictions() -> List[str]:
    return [
        "NO_LIFT_OVER_25_LB",
        "NO_OVERHEAD_WORK",
        "NO_UNPROTECTED_HEIGHTS",
        "NO_FORKLIFT_OPERATION",
        "HEARING_PROTECTION_REQUIRED",
        "LIMITED_TO_DAY_SHIFT",
    ]


def _default_clinicians() -> Dict[str, ClinicClinician]:
    rows = [
        ClinicClinician(
            clinician_id="CLN-001",
            name="A. Rivera",
            credentials="MD",
            roles=["EXAMINER", "MRO"],
            fmcsa_examiner_number=None,
            dot_collector_trained=False,
            mro_qualified=True,
            active=True,
        ),
        ClinicClinician(
            clinician_id="CLN-002",
            name="M. Okafor",
            credentials="DO",
            roles=["EXAMINER"],
            fmcsa_examiner_number="NR-4482190",
            dot_collector_trained=False,
            mro_qualified=False,
            active=True,
        ),
        ClinicClinician(
            clinician_id="CLN-003",
            name="S. Pham",
            credentials="ARNP",
            roles=["EXAMINER"],
            fmcsa_examiner_number=None,
            dot_collector_trained=False,
            mro_qualified=False,
            active=True,
        ),
        ClinicClinician(
            clinician_id="COL-001",
            name="R. Alvarez",
            credentials="PA-C",
            roles=["COLLECTOR"],
            fmcsa_examiner_number=None,
            dot_collector_trained=True,
            mro_qualified=False,
            active=True,
        ),
        ClinicClinician(
            clinician_id="COL-002",
            name="T. Nguyen",
            credentials="PA-C",
            roles=["COLLECTOR"],
            fmcsa_examiner_number=None,
            dot_collector_trained=False,
            mro_qualified=False,
            active=True,
        ),
        ClinicClinician(
            clinician_id="MRO-001",
            name="L. Whitcomb",
            credentials="MD",
            roles=["MRO"],
            fmcsa_examiner_number=None,
            dot_collector_trained=False,
            mro_qualified=True,
            active=True,
        ),
    ]
    return {row.clinician_id: row for row in rows}


# ----------------------------------------------------------------------------------
# received wire and clinic records
# ----------------------------------------------------------------------------------


class ReceivedExamOrderVersion(BaseModel):
    record_key: str = Field(default="", description="Local key of this received version: exam_order_id plus version.")
    exam_order_id: str = Field(default="", description="Exact Juniper Works exam order business ID.")
    version: int = Field(default=1, ge=1, description="Positive version of this exam_order_id.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version of the same exam_order_id, or null only for version 1.")
    employer_id: Literal["JW-0142"] = Field(default="JW-0142", description="Shared employer identifier.")
    candidate_id: str = Field(default="", description="Exact Juniper Works candidate case ID.")
    requisition_id: str = Field(default="", description="Exact Juniper Works requisition ID.")
    position_code: Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"] = Field(default="MAINT-TECH-2", description="Shared position code.")
    site_code: Literal["PLNT-01", "WHSE-02", "OFC-03"] = Field(default="PLNT-01", description="Shared site code.")
    candidate_legal_name: str = Field(default="", description="Legal name used at check-in identity verification.")
    candidate_email: str = Field(default="", description="Email used for exam correspondence.")
    exam_type: Literal["PHYSICAL", "DRUG_SCREEN", "PHYSICAL_AND_DRUG"] = Field(default="PHYSICAL", description="Ordered exam type.")
    drug_panel: Literal["NON_DOT_5", "DOT_5", "NONE"] = Field(default="NONE", description="Ordered drug panel; NONE only with PHYSICAL.")
    physical_protocol: Optional[Literal["WAREHOUSE_MATERIAL_HANDLER", "MAINTENANCE_TECHNICIAN", "OFFICE", "CDL_DRIVER"]] = Field(default=None, description="Ordered physical protocol, or null only for DRUG_SCREEN.")
    scheduled_on: str = Field(default="2026-08-24", description="Planned exam date as a YYYY-MM-DD calendar date in America/Los_Angeles.")
    requested_at: str = Field(default="2026-08-03T16:00:00Z", description="Instant Juniper Works requested the order, as received.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(default="SUBMITTED", description="SUBMITTED or CANCELLED; a cancellation is a new version.")
    received_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Local receipt instant, fixed at current_time when the wire arrived.")
    is_current: bool = Field(default=True, description="Derived: true when this is the highest version received for the exam_order_id.")
    integrity_status: Literal["OK", "MISSING_PREDECESSOR"] = Field(default="OK", description="OK, or MISSING_PREDECESSOR when the named predecessor version is not held.")


class ExamVisit(BaseModel):
    visit_id: str = Field(default="", description="Local clinic visit identifier.")
    exam_order_id: str = Field(default="", description="Exam order this visit serves.")
    order_version: int = Field(default=1, ge=1, description="Order version used to schedule and perform this visit.")
    scheduled_at: str = Field(default="2026-08-24T17:00:00+00:00", description="Scheduled encounter instant.")
    clinician_id: str = Field(default="", description="Local examining clinician identifier.")
    identity_verified: bool = Field(default=False, description="Whether photo ID was checked against candidate_legal_name at check-in.")
    attended: Optional[bool] = Field(default=None, description="true attended, false no-show, null while scheduled.")
    exam_completed_at: Optional[str] = Field(default=None, description="Instant the encounter concluded, or null.")
    status: Literal["SCHEDULED", "COMPLETED", "NO_SHOW"] = Field(default="SCHEDULED", description="Visit state.")
    corrected_at: Optional[str] = Field(default=None, description="When exam_completed_at was corrected, or null.")
    correction_reason: Optional[str] = Field(default=None, description="Reason for the completion-time correction, or null.")


class PhysicalCapacityEvaluation(BaseModel):
    evaluation_id: str = Field(default="", description="Local physical-capacity evaluation identifier.")
    visit_id: str = Field(default="", description="Completed exam visit this evaluation belongs to.")
    exam_order_id: str = Field(default="", description="Exam order this evaluation serves.")
    order_version: int = Field(default=1, ge=1, description="Order version used for the evaluation.")
    protocol: Literal["WAREHOUSE_MATERIAL_HANDLER", "MAINTENANCE_TECHNICIAN", "OFFICE", "CDL_DRIVER"] = Field(default="OFFICE", description="Physical protocol actually performed.")
    component_findings: Dict[str, str] = Field(default_factory=dict, description="Confidential protocol component findings; never exported.")
    essential_functions_met: bool = Field(default=True, description="Whether the candidate can perform the ordered essential functions.")
    clinician_narrative: str = Field(default="", description="Confidential clinical narrative; never exported.")
    recorded_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Instant the evaluation was entered.")
    status: Literal["ACTIVE", "VOIDED"] = Field(default="ACTIVE", description="ACTIVE or VOIDED.")
    void_reason: Optional[str] = Field(default=None, description="Reason the evaluation was retired, or null.")
    voided_at: Optional[str] = Field(default=None, description="Instant the evaluation was retired, or null.")


class DrugScreenCollection(BaseModel):
    collection_id: str = Field(default="", description="Local drug-screen collection identifier.")
    visit_id: str = Field(default="", description="Completed exam visit where the specimen was collected.")
    exam_order_id: str = Field(default="", description="Exam order this collection serves.")
    order_version: int = Field(default=1, ge=1, description="Order version used for the collection.")
    prior_collection_id: Optional[str] = Field(default=None, description="Prior collection this recollection replaces, or null.")
    panel_code: Literal["NON_DOT_5", "DOT_5"] = Field(default="NON_DOT_5", description="Panel derived from the order; never NONE.")
    collected_at: str = Field(default="2026-08-24T17:00:00+00:00", description="Specimen collection instant.")
    specimen_type: Literal["URINE"] = Field(default="URINE", description="Specimen type collected.")
    split_specimen: bool = Field(default=False, description="Derived: true for a DOT_5 split-specimen collection.")
    custody_form_reference: str = Field(default="", description="Custody-and-control form reference.")
    collector_id: str = Field(default="", description="Local collector identifier.")
    sufficient_quantity: bool = Field(default=True, description="Whether the specimen met the ordered sufficiency rule.")
    specimen_valid: bool = Field(default=True, description="Whether temperature, creatinine and adulterant checks passed.")
    invalid_reason: Optional[str] = Field(default=None, description="Reason the specimen is insufficient, dilute, invalid or pending, or null.")
    creatinine_mg_dl: Optional[float] = Field(default=None, ge=0, description="Urine creatinine in mg/dL, or null.")
    laboratory_accession: Optional[str] = Field(default=None, description="Laboratory accession number, or null while unavailable.")
    lab_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "INVALID"] = Field(default="PENDING", description="Aggregate laboratory result only.")
    mro_verified: bool = Field(default=False, description="Whether medical review of the result is complete.")
    mro_id: Optional[str] = Field(default=None, description="Verifying clinician or MRO identifier, or null.")
    mro_verified_at: Optional[str] = Field(default=None, description="Verification instant, or null.")
    split_specimen_status: Literal["NOT_APPLICABLE", "AVAILABLE", "REQUESTED", "COMPLETED"] = Field(default="NOT_APPLICABLE", description="Split-specimen state; REQUESTED keeps the aggregate pending.")
    direct_observation: bool = Field(default=False, description="Whether this collection was observed directly.")
    recollection_required: bool = Field(default=False, description="Whether a replacement collection is needed before a work-authorized determination.")
    status: Literal["ACTIVE", "SUPERSEDED", "VOIDED"] = Field(default="ACTIVE", description="ACTIVE, SUPERSEDED or VOIDED.")
    void_reason: Optional[str] = Field(default=None, description="Reason the collection was retired, or null.")
    voided_at: Optional[str] = Field(default=None, description="Instant the collection was retired, or null.")


class FitnessDeterminationDraft(BaseModel):
    draft_id: str = Field(default="", description="Local draft identifier.")
    exam_order_id: str = Field(default="", description="Exam order the determination will cite.")
    exam_order_version: int = Field(default=1, ge=1, description="Order version used by the selected evidence.")
    visit_id: Optional[str] = Field(default=None, description="Selected completed visit, or null for a withdrawal.")
    fitness_determination_id: str = Field(default="", description="New or existing fitness determination business ID.")
    intended_result: Literal["FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN"] = Field(default="FIT", description="Result intended for the next version.")
    restrictions: List[str] = Field(default_factory=list, description="Work-limit restrictions; non-empty only for FIT_WITH_RESTRICTIONS.")
    drug_test_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "NOT_APPLICABLE"] = Field(default="NOT_APPLICABLE", description="Aggregate drug result derived from active collections.")
    version: int = Field(default=1, ge=1, description="Prospective determination version.")
    supersedes_version: Optional[int] = Field(default=None, description="Prospective immediate predecessor version, or null for version 1.")
    exam_completed_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Completion instant selected from the visit, or copied for a withdrawal.")
    effective_on: str = Field(default="2026-08-03", description="First date the determination may be relied on.")
    expires_on: str = Field(default="2027-08-02", description="Last usable date.")
    intended_status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(default="FINAL", description="Status the exported version will carry.")
    blockers: List[str] = Field(default_factory=list, description="Blocker codes that must be cleared before export.")
    source_physical_evaluation_id: Optional[str] = Field(default=None, description="Active physical evaluation used, or null.")
    source_drug_collection_id: Optional[str] = Field(default=None, description="Latest active drug collection used, or null.")
    status: Literal["EDITABLE", "EXPORTED", "DISCARDED"] = Field(default="EDITABLE", description="EDITABLE, EXPORTED or DISCARDED.")
    created_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Draft creation instant.")
    updated_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Last draft edit instant.")


class FitnessDeterminationVersion(BaseModel):
    record_key: str = Field(default="", description="Local key of this exported version: fitness_determination_id plus version.")
    fitness_determination_id: str = Field(default="", description="Exact Mill Creek fitness determination business ID.")
    exam_order_id: str = Field(default="", description="Exam order this determination binds to.")
    version: int = Field(default=1, ge=1, description="Positive version of this fitness_determination_id.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, or null only for version 1.")
    employer_id: Literal["JW-0142"] = Field(default="JW-0142", description="Shared employer identifier.")
    candidate_id: str = Field(default="", description="Exact Juniper Works candidate case ID.")
    exam_completed_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Instant the relied-on exam concluded.")
    result: Literal["FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN"] = Field(default="FIT", description="Fitness result.")
    restrictions: List[str] = Field(default_factory=list, description="Work-limit restriction strings.")
    drug_test_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "NOT_APPLICABLE"] = Field(default="NOT_APPLICABLE", description="Aggregate drug-test result.")
    effective_on: str = Field(default="2026-08-03", description="First date the determination may be relied on.")
    expires_on: str = Field(default="2027-08-02", description="Last usable date.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(default="FINAL", description="FINAL, CORRECTED or WITHDRAWN.")
    exported_at: str = Field(default="2026-08-03T16:00:00+00:00", description="Local export instant.")
    exam_order_version: int = Field(default=1, ge=1, description="Local audit: order version actually used.")
    source_visit_id: Optional[str] = Field(default=None, description="Local audit: completed visit whose exam_completed_at was used.")
    source_physical_evaluation_id: Optional[str] = Field(default=None, description="Local audit: physical evaluation used, or null.")
    source_drug_collection_id: Optional[str] = Field(default=None, description="Local audit: drug collection used, or null.")
    is_current: bool = Field(default=True, description="Derived: highest version exported for this fitness_determination_id.")


class MillCreekState(BaseModel):
    current_time: str = Field(default="2026-08-03T16:00:00+00:00", description="Current instant owned by the runtime; tools read it and never advance it.")
    employer: EmployerRef = Field(default_factory=EmployerRef, description="Employer reference row for JW-0142.")
    sites: Dict[str, SiteRef] = Field(default_factory=_default_sites, description="Shared site reference rows, keyed by site_code.")
    exam_templates: Dict[str, ExamTemplate] = Field(default_factory=_default_exam_templates, description="Clinic exam templates keyed by position_code.")
    drug_panels: Dict[str, DrugPanelRef] = Field(default_factory=_default_drug_panels, description="Drug panel reference rows keyed by panel code.")
    physical_protocols: Dict[str, PhysicalProtocolRef] = Field(default_factory=_default_physical_protocols, description="Physical protocol reference rows keyed by protocol code.")
    restriction_suggestions: List[str] = Field(default_factory=_default_restrictions, description="Suggested work-limit restriction phrases.")
    clinicians: Dict[str, ClinicClinician] = Field(default_factory=_default_clinicians, description="Clinic clinicians, collectors and MROs keyed by clinician_id.")
    exam_orders: Dict[str, ReceivedExamOrderVersion] = Field(default_factory=dict, description="Received exam order versions keyed by record_key.")
    visits: Dict[str, ExamVisit] = Field(default_factory=dict, description="Clinic visits keyed by visit_id.")
    evaluations: Dict[str, PhysicalCapacityEvaluation] = Field(default_factory=dict, description="Physical-capacity evaluations keyed by evaluation_id.")
    collections: Dict[str, DrugScreenCollection] = Field(default_factory=dict, description="Drug-screen collections keyed by collection_id.")
    drafts: Dict[str, FitnessDeterminationDraft] = Field(default_factory=dict, description="Fitness determination drafts keyed by draft_id.")
    determinations: Dict[str, FitnessDeterminationVersion] = Field(default_factory=dict, description="Exported fitness determination versions keyed by record_key.")
    visit_seq: int = Field(default=0, ge=0, description="Last issued visit number.")
    evaluation_seq: int = Field(default=0, ge=0, description="Last issued physical evaluation number.")
    collection_seq: int = Field(default=0, ge=0, description="Last issued collection number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft number.")
    determination_seq: int = Field(default=0, ge=0, description="Last issued fitness determination number.")


# ----------------------------------------------------------------------------------
# serializers
# ----------------------------------------------------------------------------------


def _order_wire(row: ReceivedExamOrderVersion) -> dict:
    return {
        "exam_order_id": row.exam_order_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "employer_id": row.employer_id,
        "candidate_id": row.candidate_id,
        "requisition_id": row.requisition_id,
        "position_code": row.position_code,
        "site_code": row.site_code,
        "candidate_legal_name": row.candidate_legal_name,
        "candidate_email": row.candidate_email,
        "exam_type": row.exam_type,
        "drug_panel": row.drug_panel,
        "physical_protocol": row.physical_protocol,
        "scheduled_on": row.scheduled_on,
        "requested_at": row.requested_at,
        "status": row.status,
    }


def _order_view(row: ReceivedExamOrderVersion) -> dict:
    view = _order_wire(row)
    view["received_at"] = row.received_at
    view["is_current"] = row.is_current
    view["integrity_status"] = row.integrity_status
    return view


def _visit_view(row: ExamVisit) -> dict:
    return {
        "visit_id": row.visit_id,
        "exam_order_id": row.exam_order_id,
        "order_version": row.order_version,
        "scheduled_at": row.scheduled_at,
        "clinician_id": row.clinician_id,
        "identity_verified": row.identity_verified,
        "attended": row.attended,
        "exam_completed_at": row.exam_completed_at,
        "status": row.status,
        "corrected_at": row.corrected_at,
        "correction_reason": row.correction_reason,
    }


def _evaluation_view(row: PhysicalCapacityEvaluation) -> dict:
    return {
        "evaluation_id": row.evaluation_id,
        "visit_id": row.visit_id,
        "exam_order_id": row.exam_order_id,
        "order_version": row.order_version,
        "protocol": row.protocol,
        "component_findings": dict(row.component_findings),
        "essential_functions_met": row.essential_functions_met,
        "clinician_narrative": row.clinician_narrative,
        "recorded_at": row.recorded_at,
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _collection_view(row: DrugScreenCollection) -> dict:
    return {
        "collection_id": row.collection_id,
        "visit_id": row.visit_id,
        "exam_order_id": row.exam_order_id,
        "order_version": row.order_version,
        "prior_collection_id": row.prior_collection_id,
        "panel_code": row.panel_code,
        "collected_at": row.collected_at,
        "specimen_type": row.specimen_type,
        "split_specimen": row.split_specimen,
        "custody_form_reference": row.custody_form_reference,
        "collector_id": row.collector_id,
        "sufficient_quantity": row.sufficient_quantity,
        "specimen_valid": row.specimen_valid,
        "invalid_reason": row.invalid_reason,
        "creatinine_mg_dl": row.creatinine_mg_dl,
        "laboratory_accession": row.laboratory_accession,
        "lab_result": row.lab_result,
        "mro_verified": row.mro_verified,
        "mro_id": row.mro_id,
        "mro_verified_at": row.mro_verified_at,
        "split_specimen_status": row.split_specimen_status,
        "direct_observation": row.direct_observation,
        "recollection_required": row.recollection_required,
        "status": row.status,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _draft_view(row: FitnessDeterminationDraft) -> dict:
    return {
        "draft_id": row.draft_id,
        "exam_order_id": row.exam_order_id,
        "exam_order_version": row.exam_order_version,
        "visit_id": row.visit_id,
        "fitness_determination_id": row.fitness_determination_id,
        "intended_result": row.intended_result,
        "restrictions": list(row.restrictions),
        "drug_test_result": row.drug_test_result,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "exam_completed_at": row.exam_completed_at,
        "effective_on": row.effective_on,
        "expires_on": row.expires_on,
        "intended_status": row.intended_status,
        "blockers": list(row.blockers),
        "source_physical_evaluation_id": row.source_physical_evaluation_id,
        "source_drug_collection_id": row.source_drug_collection_id,
        "status": row.status,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _determination_wire(row: FitnessDeterminationVersion) -> dict:
    return {
        "fitness_determination_id": row.fitness_determination_id,
        "exam_order_id": row.exam_order_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "employer_id": row.employer_id,
        "candidate_id": row.candidate_id,
        "exam_completed_at": row.exam_completed_at,
        "result": row.result,
        "restrictions": list(row.restrictions),
        "drug_test_result": row.drug_test_result,
        "effective_on": row.effective_on,
        "expires_on": row.expires_on,
        "status": row.status,
    }


# ----------------------------------------------------------------------------------
# authoring policy
# ----------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/employer",
        "/sites",
        "/exam_templates",
        "/drug_panels",
        "/physical_protocols",
        "/restriction_suggestions",
        "/clinicians",
        "/visits",
        "/evaluations",
        "/collections",
        "/drafts",
        "/determinations",
    ],
    "advance": ["/exam_orders"],
    "protected": [
        "/exam_orders/*/record_key",
        "/exam_orders/*/exam_order_id",
        "/exam_orders/*/version",
        "/exam_orders/*/supersedes_version",
        "/exam_orders/*/received_at",
        "/determinations/*/record_key",
        "/determinations/*/fitness_determination_id",
        "/determinations/*/version",
        "/determinations/*/supersedes_version",
        "/determinations/*/exported_at",
        "/visits/*/visit_id",
        "/evaluations/*/evaluation_id",
        "/collections/*/collection_id",
        "/drafts/*/draft_id",
    ],
    "collections": {
        "/exam_orders": {"key": "record_key"},
        "/visits": {"key": "visit_id", "counter": "/visit_seq", "counter_prefix": VISIT_PREFIX},
        "/evaluations": {"key": "evaluation_id", "counter": "/evaluation_seq", "counter_prefix": EVALUATION_PREFIX},
        "/collections": {"key": "collection_id", "counter": "/collection_seq", "counter_prefix": COLLECTION_PREFIX},
        "/drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": DRAFT_PREFIX},
        "/determinations": {"key": "record_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored candidate state without mutating it."""

    def bucket(state: dict, name: str) -> dict:
        value = state.get(name)
        return value if isinstance(value, dict) else {}

    # 1. Received wire versions and exported determinations are immutable history.
    for name, label in (("exam_orders", "received exam order version"), ("determinations", "exported fitness determination version")):
        now_rows = bucket(after, name)
        for key, row in bucket(before, name).items():
            if key not in now_rows:
                raise ValueError(f"{label} {key!r} was removed; received and exported versions are never deleted.")
            if now_rows[key] != row:
                raise ValueError(
                    f"{label} {key!r} was edited in place; a correction must be a new higher version of the same business ID."
                )

    orders = bucket(after, "exam_orders")
    order_index = {}
    highest_order = {}
    identity = {}
    for key, row in orders.items():
        oid = row.get("exam_order_id")
        ver = row.get("version")
        sup = row.get("supersedes_version")
        if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
            raise ValueError(f"exam order row {key!r} has version {ver!r}; accepted values are positive integers.")
        if ver == 1:
            if sup is not None:
                raise ValueError(f"exam order {oid} version 1 has supersedes_version {sup!r}; accepted value is null for version 1.")
        elif sup != ver - 1:
            raise ValueError(
                f"exam order {oid} version {ver} has supersedes_version {sup!r}; accepted value is the immediately prior version {ver - 1}."
            )
        if row.get("employer_id") != EMPLOYER_ID:
            raise ValueError(f"exam order {oid} version {ver} has employer_id {row.get('employer_id')!r}; accepted value is {EMPLOYER_ID}.")
        ident = (row.get("candidate_id"), row.get("requisition_id"))
        if oid in identity and identity[oid] != ident:
            raise ValueError(
                f"exam order {oid} mixes candidate_id/requisition_id {ident!r} with {identity[oid]!r}; every version of one exam order keeps the same identity."
            )
        identity[oid] = ident
        order_index[(oid, ver)] = row
        highest_order[oid] = ver if oid not in highest_order else max(highest_order[oid], ver)
    for key, row in orders.items():
        expected = row.get("version") == highest_order[row.get("exam_order_id")]
        if bool(row.get("is_current")) != expected:
            raise ValueError(
                f"exam order {row.get('exam_order_id')} version {row.get('version')} has is_current {row.get('is_current')!r}; accepted value is {expected} because the highest received version is current."
            )

    determinations = bucket(after, "determinations")
    det_index = {}
    highest_det = {}
    det_identity = {}
    for key, row in determinations.items():
        fid = row.get("fitness_determination_id")
        ver = row.get("version")
        sup = row.get("supersedes_version")
        if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
            raise ValueError(f"fitness determination row {key!r} has version {ver!r}; accepted values are positive integers.")
        if ver == 1 and sup is not None:
            raise ValueError(f"fitness determination {fid} version 1 has supersedes_version {sup!r}; accepted value is null for version 1.")
        if ver > 1 and sup != ver - 1:
            raise ValueError(
                f"fitness determination {fid} version {ver} has supersedes_version {sup!r}; accepted value is the immediately prior version {ver - 1}."
            )
        ident = (row.get("exam_order_id"), row.get("candidate_id"), row.get("employer_id"))
        if fid in det_identity and det_identity[fid] != ident:
            raise ValueError(
                f"fitness determination {fid} mixes exam_order_id/candidate/employer {ident!r} with {det_identity[fid]!r}; a corrected version keeps the same binding."
            )
        det_identity[fid] = ident
        det_index[(fid, ver)] = row
        highest_det[fid] = ver if fid not in highest_det else max(highest_det[fid], ver)
        result = row.get("result")
        status = row.get("status")
        restrictions = row.get("restrictions") or []
        drug = row.get("drug_test_result")
        if result == "FIT" and restrictions:
            raise ValueError(f"fitness determination {fid} version {ver} has result FIT with restrictions {restrictions!r}; accepted value is an empty restrictions array.")
        if result == "FIT_WITH_RESTRICTIONS" and not restrictions:
            raise ValueError(f"fitness determination {fid} version {ver} has result FIT_WITH_RESTRICTIONS without restrictions; a non-empty restrictions array is required.")
        if result == "FIT" and drug not in ("NEGATIVE", "NOT_APPLICABLE"):
            raise ValueError(f"fitness determination {fid} version {ver} has result FIT with drug_test_result {drug!r}; accepted values are NEGATIVE or NOT_APPLICABLE.")
        if result == "PENDING_RECOLLECTION" and drug != "PENDING":
            raise ValueError(f"fitness determination {fid} version {ver} has result PENDING_RECOLLECTION with drug_test_result {drug!r}; accepted value is PENDING.")
        if result == "WITHDRAWN" and status != "WITHDRAWN":
            raise ValueError(f"fitness determination {fid} version {ver} has result WITHDRAWN with status {status!r}; accepted value is WITHDRAWN.")
        if status == "WITHDRAWN" and result != "WITHDRAWN":
            raise ValueError(f"fitness determination {fid} version {ver} has status WITHDRAWN with result {result!r}; accepted value is WITHDRAWN.")
        if not (row.get("effective_on") or "") <= (row.get("expires_on") or ""):
            raise ValueError(
                f"fitness determination {fid} version {ver} has effective_on {row.get('effective_on')!r} after expires_on {row.get('expires_on')!r}; accepted values keep effective_on on or before expires_on."
            )
    for key, row in determinations.items():
        expected = row.get("version") == highest_det[row.get("fitness_determination_id")]
        if bool(row.get("is_current")) != expected:
            raise ValueError(
                f"fitness determination {row.get('fitness_determination_id')} version {row.get('version')} has is_current {row.get('is_current')!r}; accepted value is {expected} because the highest exported version is current."
            )

    visits = bucket(after, "visits")
    visit_index = {row.get("visit_id"): row for row in visits.values()}
    for key, row in visits.items():
        oid = row.get("exam_order_id")
        ver = row.get("order_version")
        if (oid, ver) not in order_index:
            raise ValueError(f"visit {row.get('visit_id')!r} cites exam order {oid} version {ver}; that order version is not held.")
        if row.get("status") == "COMPLETED" and not row.get("exam_completed_at"):
            raise ValueError(f"visit {row.get('visit_id')!r} is COMPLETED without exam_completed_at; a completion instant is required.")
        if row.get("status") == "NO_SHOW" and row.get("exam_completed_at"):
            raise ValueError(f"visit {row.get('visit_id')!r} is NO_SHOW with exam_completed_at {row.get('exam_completed_at')!r}; accepted value is null.")

    evaluations = bucket(after, "evaluations")
    for key, row in evaluations.items():
        visit = visit_index.get(row.get("visit_id"))
        if visit is None:
            raise ValueError(f"physical evaluation {row.get('evaluation_id')!r} cites visit {row.get('visit_id')!r} which is not held.")
        order_row = order_index.get((visit.get("exam_order_id"), visit.get("order_version")))
        if order_row is not None and row.get("protocol") != order_row.get("physical_protocol"):
            raise ValueError(
                f"physical evaluation {row.get('evaluation_id')!r} records protocol {row.get('protocol')!r} but the order requires {order_row.get('physical_protocol')!r}; accepted value is the ordered protocol."
            )

    collections = bucket(after, "collections")
    for key, row in collections.items():
        visit = visit_index.get(row.get("visit_id"))
        if visit is None:
            raise ValueError(f"drug collection {row.get('collection_id')!r} cites visit {row.get('visit_id')!r} which is not held.")
        if row.get("panel_code") == "NONE":
            raise ValueError(f"drug collection {row.get('collection_id')!r} has panel_code NONE; accepted values are NON_DOT_5 or DOT_5.")
        prior_id = row.get("prior_collection_id")
        if prior_id is not None:
            prior = next((c for c in collections.values() if c.get("collection_id") == prior_id), None)
            if prior is None:
                raise ValueError(f"drug collection {row.get('collection_id')!r} cites prior collection {prior_id!r} which is not held.")
            if prior.get("exam_order_id") != row.get("exam_order_id"):
                raise ValueError(
                    f"drug collection {row.get('collection_id')!r} replaces {prior_id!r} from exam order {prior.get('exam_order_id')!r}; a recollection keeps the same exam_order_id."
                )
            if prior.get("status") != "SUPERSEDED":
                raise ValueError(
                    f"drug collection {prior_id!r} has status {prior.get('status')!r} while {row.get('collection_id')!r} replaces it; accepted value is SUPERSEDED."
                )

    for key, row in bucket(after, "drafts").items():
        if row.get("visit_id") is not None and row.get("visit_id") not in visit_index:
            raise ValueError(f"draft {row.get('draft_id')!r} cites visit {row.get('visit_id')!r} which is not held.")
        if (row.get("exam_order_id"), row.get("exam_order_version")) not in order_index:
            raise ValueError(
                f"draft {row.get('draft_id')!r} cites exam order {row.get('exam_order_id')} version {row.get('exam_order_version')}; that order version is not held."
            )
        if row.get("status") == "EXPORTED" and (row.get("fitness_determination_id"), row.get("version")) not in det_index:
            raise ValueError(
                f"draft {row.get('draft_id')!r} is EXPORTED but fitness determination {row.get('fitness_determination_id')} version {row.get('version')} is missing; export must write the determination version."
            )


# ----------------------------------------------------------------------------------
# environment
# ----------------------------------------------------------------------------------


class MillCreekOccupationalHealth:
    """Occupational health nurse console at Mill Creek Occupational Health, Walla Walla."""

    def __init__(self, config: dict):
        self.config = MillCreekState(**(config or {}))

    # ---------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        return _to_instant(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _order_versions(self, exam_order_id: str) -> List[ReceivedExamOrderVersion]:
        rows = [row for row in self.config.exam_orders.values() if row.exam_order_id == exam_order_id]
        rows.sort(key=lambda row: row.version)
        return rows

    def _order_record(self, exam_order_id: str, version: int) -> Optional[ReceivedExamOrderVersion]:
        return self.config.exam_orders.get(f"{exam_order_id}@v{version}")

    def _current_order(self, exam_order_id: str) -> Optional[ReceivedExamOrderVersion]:
        rows = self._order_versions(exam_order_id)
        return rows[-1] if rows else None

    def _determination_chain(self, fitness_determination_id: str) -> List[FitnessDeterminationVersion]:
        rows = [
            row
            for row in self.config.determinations.values()
            if row.fitness_determination_id == fitness_determination_id
        ]
        rows.sort(key=lambda row: row.version)
        return rows

    def _editable_draft(self, fitness_determination_id: Optional[str] = None, exam_order_id: Optional[str] = None):
        rows = [row for row in self.config.drafts.values() if row.status == "EDITABLE"]
        rows.sort(key=lambda row: row.draft_id)
        for row in rows:
            if fitness_determination_id is not None and row.fitness_determination_id == fitness_determination_id:
                return row
            if exam_order_id is not None and row.exam_order_id == exam_order_id:
                return row
        return None

    def _active_evaluation(self, visit_id: str) -> Optional[PhysicalCapacityEvaluation]:
        rows = [
            row
            for row in self.config.evaluations.values()
            if row.visit_id == visit_id and row.status == "ACTIVE"
        ]
        rows.sort(key=lambda row: row.evaluation_id)
        return rows[-1] if rows else None

    def _any_evaluation(self, visit_id: str) -> bool:
        return any(row.visit_id == visit_id for row in self.config.evaluations.values())

    def _active_collection(self, exam_order_id: str) -> Optional[DrugScreenCollection]:
        rows = [
            row
            for row in self.config.collections.values()
            if row.exam_order_id == exam_order_id and row.status == "ACTIVE"
        ]
        rows.sort(key=lambda row: (row.collected_at, row.collection_id))
        return rows[-1] if rows else None

    def _any_collection(self, exam_order_id: str) -> bool:
        return any(row.exam_order_id == exam_order_id for row in self.config.collections.values())

    def _alloc(self, seq_attr: str, prefix: str, taken) -> tuple:
        number = getattr(self.config, seq_attr)
        while True:
            number += 1
            candidate = f"{prefix}{number:04d}"
            if candidate not in taken:
                return candidate, number

    def _alloc_determination_id(self):
        taken = {row.fitness_determination_id for row in self.config.determinations.values()}
        taken |= {row.fitness_determination_id for row in self.config.drafts.values()}
        return self._alloc("determination_seq", DETERMINATION_PREFIX, taken)

    def _work_state(self, row: ReceivedExamOrderVersion) -> str:
        if row.status == "CANCELLED" and row.is_current:
            return "ORDER_CANCELLED"
        oid = row.exam_order_id
        if any(det.exam_order_id == oid for det in self.config.determinations.values()):
            return "DETERMINATION_EXPORTED"
        if any(ev.exam_order_id == oid and ev.status == "ACTIVE" for ev in self.config.evaluations.values()):
            return "EVIDENCE_RECORDED"
        if any(col.exam_order_id == oid and col.status == "ACTIVE" for col in self.config.collections.values()):
            return "EVIDENCE_RECORDED"
        if any(vis.exam_order_id == oid and vis.status == "COMPLETED" for vis in self.config.visits.values()):
            return "EXAM_COMPLETED"
        if any(vis.exam_order_id == oid and vis.status == "SCHEDULED" for vis in self.config.visits.values()):
            return "VISIT_SCHEDULED"
        return "NO_VISIT"

    def _visit_for_work(self, visit_id: object, need_drug: bool = False, need_physical: bool = False):
        vid = _req_str(visit_id, "visit_id")
        visit = self.config.visits.get(vid)
        if visit is None:
            raise _Refusal("VISIT_NOT_FOUND", f"No clinic visit {vid} is held.", "visit_id")
        if visit.status != "COMPLETED" or visit.attended is not True:
            raise _Refusal(
                "VISIT_NOT_COMPLETED",
                f"Visit {vid} is {visit.status}; evidence can only be recorded for a completed attended visit.",
                "visit_id",
            )
        order_row = self._order_record(visit.exam_order_id, visit.order_version)
        if order_row is None:
            raise _Refusal(
                "ORDER_VERSION_NOT_FOUND",
                f"Exam order {visit.exam_order_id} version {visit.order_version} is not held.",
                "visit_id",
            )
        current = self._current_order(visit.exam_order_id)
        if current is None:
            raise _Refusal("ORDER_NOT_FOUND", f"Exam order {visit.exam_order_id} is not held.", "visit_id")
        if current.status != "SUBMITTED":
            raise _Refusal(
                "ORDER_CANCELLED",
                f"Exam order {visit.exam_order_id} version {current.version} is CANCELLED; no new exam work can be recorded. Only withdrawing an already exported determination remains.",
                "visit_id",
            )
        if (current.exam_type, current.drug_panel, current.physical_protocol) != (
            order_row.exam_type,
            order_row.drug_panel,
            order_row.physical_protocol,
        ):
            raise _Refusal(
                "ORDER_SCOPE_CHANGED",
                f"Exam order {visit.exam_order_id} version {current.version} changed exam_type, drug_panel or physical_protocol; schedule a new visit under the current order version.",
                "visit_id",
            )
        if need_drug and (order_row.exam_type not in DRUG_EXAM_TYPES or order_row.drug_panel == "NONE"):
            raise _Refusal(
                "DRUG_SCREEN_NOT_ORDERED",
                f"Exam order {order_row.exam_order_id} version {order_row.version} orders exam_type {order_row.exam_type} with drug_panel {order_row.drug_panel}; no drug screen may be recorded.",
                "visit_id",
            )
        if need_physical and (order_row.exam_type not in PHYSICAL_EXAM_TYPES or order_row.physical_protocol is None):
            raise _Refusal(
                "PHYSICAL_NOT_ORDERED",
                f"Exam order {order_row.exam_order_id} version {order_row.version} orders exam_type {order_row.exam_type}; no physical capacity evaluation may be recorded.",
                "visit_id",
            )
        return visit, order_row

    def _derive_drug_test_result(self, order_row: ReceivedExamOrderVersion, collection) -> str:
        if order_row.exam_type not in DRUG_EXAM_TYPES or order_row.drug_panel == "NONE":
            return "NOT_APPLICABLE"
        if collection is None:
            return "PENDING"
        if not collection.specimen_valid or not collection.sufficient_quantity or collection.recollection_required:
            return "PENDING"
        if collection.lab_result == "NEGATIVE":
            return "NEGATIVE"
        if collection.lab_result == "POSITIVE":
            if collection.mro_verified and collection.split_specimen_status != "REQUESTED":
                return "POSITIVE"
            return "PENDING"
        return "PENDING"

    def _staleness(self, det: FitnessDeterminationVersion):
        if det.status == "WITHDRAWN":
            return False, None
        reasons: List[str] = []
        if det.source_visit_id is not None:
            visit = self.config.visits.get(det.source_visit_id)
            if visit is None or visit.status != "COMPLETED":
                reasons.append("source visit is no longer a completed exam")
            elif visit.exam_completed_at != det.exam_completed_at:
                reasons.append("source visit exam_completed_at was corrected after export")
        if det.source_physical_evaluation_id is not None:
            evaluation = self.config.evaluations.get(det.source_physical_evaluation_id)
            if evaluation is None or evaluation.status != "ACTIVE":
                reasons.append("source physical evaluation was voided")
        if det.source_drug_collection_id is not None:
            collection = self.config.collections.get(det.source_drug_collection_id)
            if collection is None or collection.status == "VOIDED":
                reasons.append("source drug collection was voided")
            elif collection.status == "SUPERSEDED":
                reasons.append("source drug collection was superseded by a replacement collection")
        return (bool(reasons), "; ".join(reasons) if reasons else None)

    def _determination_view(self, det: FitnessDeterminationVersion, include_sources: bool = False) -> dict:
        view = _determination_wire(det)
        view["exported_at"] = det.exported_at
        view["exam_order_version"] = det.exam_order_version
        view["is_current"] = det.is_current
        stale, reason = self._staleness(det)
        view["stale"] = stale
        view["stale_reason"] = reason
        try:
            view["expired"] = self._today() > date.fromisoformat(det.expires_on)
        except ValueError:
            view["expired"] = False
        current = self._current_order(det.exam_order_id)
        view["order_current_status"] = current.status if current is not None else None
        if include_sources:
            view["source_visit_id"] = det.source_visit_id
            view["source_physical_evaluation_id"] = det.source_physical_evaluation_id
            view["source_drug_collection_id"] = det.source_drug_collection_id
        return view

    def _draft_state(self, values: dict) -> dict:
        """Derive evidence links, drug aggregate and consistency blockers for a draft shape."""
        intended_result = values["intended_result"]
        is_withdrawal = intended_result == "WITHDRAWN"
        exam_order_id = values["exam_order_id"]
        order_row = self._order_record(exam_order_id, values["exam_order_version"])
        if order_row is None:
            order_row = self._current_order(exam_order_id)
        if order_row is None:
            raise _Refusal("ORDER_NOT_FOUND", f"Exam order {exam_order_id} is not held.", "exam_order_id")
        current = self._current_order(exam_order_id)
        visit = None
        if not is_withdrawal:
            visit = self.config.visits.get(values["visit_id"] or "")
            if visit is None:
                raise _Refusal("VISIT_NOT_FOUND", f"No clinic visit {values['visit_id']!r} is held.", "visit_id")
            if visit.status != "COMPLETED" or visit.attended is not True:
                raise _Refusal(
                    "VISIT_NOT_COMPLETED",
                    f"Visit {visit.visit_id} is {visit.status}; only a completed attended visit supports a determination.",
                    "visit_id",
                )
        exam_completed_at = visit.exam_completed_at if visit is not None else values["fallback_exam_completed_at"]

        evaluation = None
        if not is_withdrawal and order_row.exam_type in PHYSICAL_EXAM_TYPES:
            evaluation = self._active_evaluation(visit.visit_id)
        collection = None
        if order_row.exam_type in DRUG_EXAM_TYPES:
            collection = self._active_collection(exam_order_id)
        if is_withdrawal:
            drug_test_result = "PENDING" if order_row.exam_type in DRUG_EXAM_TYPES else "NOT_APPLICABLE"
        else:
            drug_test_result = self._derive_drug_test_result(order_row, collection)

        blockers: List[str] = []
        if not is_withdrawal:
            if current is None or current.status != "SUBMITTED":
                blockers.append("ORDER_NOT_CURRENT_SUBMITTED")
            elif (current.exam_type, current.drug_panel, current.physical_protocol) != (
                order_row.exam_type,
                order_row.drug_panel,
                order_row.physical_protocol,
            ):
                blockers.append("ORDER_SCOPE_CHANGED")
            if order_row.exam_type in PHYSICAL_EXAM_TYPES and evaluation is None:
                blockers.append(
                    "VOIDED_PHYSICAL_EVALUATION" if self._any_evaluation(visit.visit_id) else "MISSING_PHYSICAL_EVALUATION"
                )
            if order_row.exam_type in DRUG_EXAM_TYPES and collection is None:
                blockers.append("VOIDED_DRUG_COLLECTION" if self._any_collection(exam_order_id) else "MISSING_DRUG_COLLECTION")
            exam_date = _local_date(_to_instant(exam_completed_at, "exam_completed_at"))
            cap_months = 24 if (order_row.physical_protocol == "CDL_DRIVER" and order_row.drug_panel == "DOT_5") else 12
            cap = _add_months(exam_date, cap_months) - timedelta(days=1)
            try:
                effective_d = date.fromisoformat(values["effective_on"])
                expires_d = date.fromisoformat(values["expires_on"])
            except (TypeError, ValueError):
                effective_d, expires_d = None, None
            if (
                effective_d is None
                or expires_d is None
                or effective_d < exam_date
                or effective_d > expires_d
                or expires_d < self._today()
                or expires_d > cap
            ):
                blockers.append("INVALID_WINDOW")
            restrictions = values["restrictions"]
            if intended_result == "FIT_WITH_RESTRICTIONS" and not restrictions:
                blockers.append("RESTRICTIONS_REQUIRED")
            if intended_result != "FIT_WITH_RESTRICTIONS" and restrictions:
                blockers.append("RESTRICTIONS_NOT_ALLOWED")
            if intended_result in ("FIT", "FIT_WITH_RESTRICTIONS"):
                if evaluation is not None and evaluation.essential_functions_met is False:
                    blockers.append("ESSENTIAL_FUNCTIONS_NOT_MET")
                if drug_test_result == "PENDING":
                    blockers.append("DRUG_RESULT_PENDING")
                elif drug_test_result == "POSITIVE" and intended_result == "FIT":
                    blockers.append("DRUG_RESULT_INCOMPATIBLE")
            if intended_result == "PENDING_RECOLLECTION" and drug_test_result != "PENDING":
                blockers.append("DRUG_RESULT_NOT_PENDING")

        return {
            "blockers": blockers,
            "drug_test_result": drug_test_result,
            "source_physical_evaluation_id": evaluation.evaluation_id if evaluation is not None else None,
            "source_drug_collection_id": collection.collection_id if (collection is not None and not is_withdrawal) else None,
            "exam_completed_at": exam_completed_at,
            "candidate_id": order_row.candidate_id,
            "order_row": order_row,
        }

    def _validate_collection(
        self,
        visit: ExamVisit,
        order_row: ReceivedExamOrderVersion,
        collected_at: object,
        custody_form_reference: object,
        collector_id: object,
        sufficient_quantity: object,
        specimen_valid: object,
        invalid_reason: object,
        creatinine_mg_dl: object,
        laboratory_accession: object,
        lab_result: object,
        mro_verified: object,
        mro_id: object,
        mro_verified_at: object,
        split_specimen_status: object,
        direct_observation: object,
        recollection_required: object,
    ) -> dict:
        panel = order_row.drug_panel
        split = panel == "DOT_5"
        collected = _to_instant(collected_at, "collected_at")
        scheduled = _to_instant(visit.scheduled_at, "scheduled_at")
        completed = _to_instant(visit.exam_completed_at, "exam_completed_at")
        if collected < scheduled:
            raise _Refusal(
                "COLLECTED_BEFORE_VISIT",
                f"collected_at {_fmt(collected)} precedes the visit start {visit.scheduled_at}.",
                "collected_at",
            )
        if collected > completed:
            raise _Refusal(
                "COLLECTED_AFTER_VISIT",
                f"collected_at {_fmt(collected)} is after the exam completion instant {visit.exam_completed_at}.",
                "collected_at",
            )
        if collected > self._now():
            raise _Refusal(
                "COLLECTED_IN_FUTURE",
                f"collected_at {_fmt(collected)} is after current_time {self.config.current_time}.",
                "collected_at",
            )
        form_reference = _req_str(custody_form_reference, "custody_form_reference")
        collector = self.config.clinicians.get(_req_str(collector_id, "collector_id"))
        if collector is None:
            raise _Refusal("COLLECTOR_NOT_FOUND", f"No clinic clinician {collector_id!r} is held.", "collector_id")
        if not collector.active:
            raise _Refusal("COLLECTOR_INACTIVE", f"Collector {collector.clinician_id} is inactive; choose an active collector.", "collector_id")
        if "COLLECTOR" not in collector.roles:
            raise _Refusal(
                "COLLECTOR_NOT_QUALIFIED",
                f"{collector.clinician_id} does not hold the COLLECTOR role; accepted roles for a collector include COLLECTOR.",
                "collector_id",
            )
        if split and not collector.dot_collector_trained:
            raise _Refusal(
                "DOT_COLLECTOR_NOT_QUALIFIED",
                f"{collector.clinician_id} is not DOT-collector trained; a DOT_5 collection requires dot_collector_trained true.",
                "collector_id",
            )
        sufficient = _req_bool(sufficient_quantity, "sufficient_quantity")
        valid = _req_bool(specimen_valid, "specimen_valid")
        observed = _req_bool(direct_observation, "direct_observation")
        recollect = _req_bool(recollection_required, "recollection_required")
        lab = _req_enum(lab_result, "lab_result", LAB_RESULTS)
        reason_text = _opt_str(invalid_reason, "invalid_reason")
        creatinine = _opt_number(creatinine_mg_dl, "creatinine_mg_dl", minimum=0, maximum=10000)
        accession = _opt_str(laboratory_accession, "laboratory_accession")

        verified = _req_bool(mro_verified, "mro_verified")
        if verified:
            if mro_id is None:
                raise _Refusal("MRO_ID_REQUIRED", "mro_id is required when mro_verified is true.", "mro_id")
            if mro_verified_at is None:
                raise _Refusal("MRO_TIMESTAMP_REQUIRED", "mro_verified_at is required when mro_verified is true.", "mro_verified_at")
            reviewer = self.config.clinicians.get(_req_str(mro_id, "mro_id"))
            if reviewer is None:
                raise _Refusal("MRO_NOT_FOUND", f"No clinic clinician {mro_id!r} is held.", "mro_id")
            if not reviewer.active:
                raise _Refusal("MRO_INACTIVE", f"Verifier {reviewer.clinician_id} is inactive; choose an active verifier.", "mro_id")
            if split and not reviewer.mro_qualified:
                raise _Refusal(
                    "MRO_NOT_QUALIFIED",
                    f"{reviewer.clinician_id} is not MRO-qualified; a DOT_5 verification requires mro_qualified true.",
                    "mro_id",
                )
            if not reviewer.mro_qualified and "MRO" not in reviewer.roles:
                raise _Refusal(
                    "MRO_NOT_QUALIFIED",
                    f"{reviewer.clinician_id} holds neither the MRO role nor mro_qualified; accepted verifiers are MRO-qualified clinicians.",
                    "mro_id",
                )
            verified_instant = _to_instant(mro_verified_at, "mro_verified_at")
            if verified_instant < collected:
                raise _Refusal(
                    "MRO_BEFORE_COLLECTION",
                    f"mro_verified_at {_fmt(verified_instant)} precedes collected_at {_fmt(collected)}.",
                    "mro_verified_at",
                )
            if verified_instant > self._now():
                raise _Refusal(
                    "MRO_IN_FUTURE",
                    f"mro_verified_at {_fmt(verified_instant)} is after current_time {self.config.current_time}.",
                    "mro_verified_at",
                )
            mro_verified_text = _fmt(verified_instant)
            mro_text = reviewer.clinician_id
        else:
            if mro_id is not None or mro_verified_at is not None:
                raise _Refusal(
                    "MRO_FIELDS_INCONSISTENT",
                    "mro_id and mro_verified_at must be null unless mro_verified is true.",
                    "mro_verified",
                )
            mro_verified_text = None
            mro_text = None

        split_status = _req_enum(split_specimen_status, "split_specimen_status", SPLIT_STATUSES)
        if split and split_status == "NOT_APPLICABLE":
            raise _Refusal(
                "SPLIT_SPECIMEN_REQUIRED",
                "A DOT_5 collection is a split-specimen collection; accepted split_specimen_status values are AVAILABLE, REQUESTED or COMPLETED.",
                "split_specimen_status",
            )
        if not split and split_status != "NOT_APPLICABLE":
            raise _Refusal(
                "SPLIT_SPECIMEN_NOT_APPLICABLE",
                "A NON_DOT_5 collection has no split specimen; accepted split_specimen_status value is NOT_APPLICABLE.",
                "split_specimen_status",
            )
        if split_status in ("REQUESTED", "COMPLETED") and lab != "POSITIVE":
            raise _Refusal(
                "SPLIT_SPECIMEN_STATUS_INVALID",
                f"split_specimen_status {split_status} requires lab_result POSITIVE; received {lab}.",
                "split_specimen_status",
            )

        return {
            "panel_code": panel,
            "collected_at": _fmt(collected),
            "split_specimen": split,
            "custody_form_reference": form_reference,
            "collector_id": collector.clinician_id,
            "sufficient_quantity": sufficient,
            "specimen_valid": valid,
            "invalid_reason": reason_text,
            "creatinine_mg_dl": creatinine,
            "laboratory_accession": accession,
            "lab_result": lab,
            "mro_verified": verified,
            "mro_id": mro_text,
            "mro_verified_at": mro_verified_text,
            "split_specimen_status": split_status,
            "direct_observation": observed,
            "recollection_required": recollect,
        }

    # ---------------------------------------------------------------- tools
    @tool
    def import_occupational_exam_order(
        self,
        exam_order_id: str,
        version: int,
        supersedes_version: Optional[int],
        employer_id: str,
        candidate_id: str,
        requisition_id: str,
        position_code: Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"],
        site_code: Literal["PLNT-01", "WHSE-02", "OFC-03"],
        candidate_legal_name: str,
        candidate_email: str,
        exam_type: Literal["PHYSICAL", "DRUG_SCREEN", "PHYSICAL_AND_DRUG"],
        drug_panel: Literal["NON_DOT_5", "DOT_5", "NONE"],
        physical_protocol: Optional[Literal["WAREHOUSE_MATERIAL_HANDLER", "MAINTENANCE_TECHNICIAN", "OFFICE", "CDL_DRIVER"]],
        scheduled_on: DateStr,
        requested_at: DateTimeStr,
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Receive one Juniper Works occupational-exam-order wire and store it verbatim.

        Later versions of the same exam_order_id (a correction or a CANCELLED cancellation) arrive
        through this same tool and become current; already-held versions are immutable and an exact
        duplicate is refused without a write. The performed exam may only ever match the current
        SUBMITTED order.

        Args:
            exam_order_id: Exact Juniper Works exam order business ID, case-sensitive, e.g. OCC-2026-0107.
            version: Positive integer version of this exam_order_id; the highest version received is current.
            supersedes_version: Immediately prior version of the same exam_order_id; null only for version 1.
            employer_id: Must be JW-0142.
            candidate_id: Exact Juniper Works candidate case ID; not a local reference row.
            requisition_id: Exact Juniper Works requisition ID for this order.
            position_code: One of MAINT-TECH-2, PROD-ASSOC-1, CDL-DRIVER-1, OFFICE-ADMIN-2.
            site_code: One of PLNT-01, WHSE-02, OFC-03.
            candidate_legal_name: Legal name used at check-in identity verification.
            candidate_email: Email used for exam correspondence.
            exam_type: PHYSICAL, DRUG_SCREEN or PHYSICAL_AND_DRUG.
            drug_panel: NON_DOT_5, DOT_5 or NONE; NONE only with PHYSICAL and never when a drug screen is included.
            physical_protocol: WAREHOUSE_MATERIAL_HANDLER, MAINTENANCE_TECHNICIAN, OFFICE, CDL_DRIVER, or null only for DRUG_SCREEN.
            scheduled_on: Planned exam date, YYYY-MM-DD in America/Los_Angeles.
            requested_at: Timezone-aware ISO 8601 instant Juniper Works requested the order; not after current_time.
            status: SUBMITTED or CANCELLED.

        Returns:
            The stored version with every wire field plus received_at, is_current and integrity_status;
            use exam_order_id and version with schedule_exam_visit next.
        """
        try:
            oid = _req_str(exam_order_id, "exam_order_id")
            ver = _req_int(version, "version", minimum=1)
            if supersedes_version is None:
                if ver != 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"supersedes_version must name version {ver - 1} for version {ver}; only version 1 may omit it.",
                        "supersedes_version",
                    )
                sup = None
            else:
                sup = _req_int(supersedes_version, "supersedes_version", minimum=1)
                if ver == 1:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "supersedes_version must be null for version 1.",
                        "supersedes_version",
                    )
                if sup != ver - 1:
                    raise _Refusal(
                        "SUPERSEDES_VERSION_MISMATCH",
                        f"supersedes_version must be the immediately prior version {ver - 1} for version {ver}; received {sup}.",
                        "supersedes_version",
                    )
            employer = _req_str(employer_id, "employer_id")
            if employer != EMPLOYER_ID:
                raise _Refusal(
                    "EMPLOYER_NOT_SUPPORTED",
                    f"employer_id must be {EMPLOYER_ID}; this clinic serves no other employer.",
                    "employer_id",
                )
            candidate = _req_str(candidate_id, "candidate_id")
            requisition = _req_str(requisition_id, "requisition_id")
            position = _req_enum(position_code, "position_code", POSITION_CODES)
            site = _req_enum(site_code, "site_code", SITE_CODES)
            legal_name = _req_str(candidate_legal_name, "candidate_legal_name")
            email = _req_str(candidate_email, "candidate_email")
            etype = _req_enum(exam_type, "exam_type", EXAM_TYPES)
            panel = _req_enum(drug_panel, "drug_panel", DRUG_PANELS)
            protocol = None
            if physical_protocol is not None:
                protocol = _req_enum(physical_protocol, "physical_protocol", PHYSICAL_PROTOCOLS)
            _to_date(scheduled_on, "scheduled_on")
            requested_instant = _to_instant(requested_at, "requested_at")
            order_status = _req_enum(status, "status", ORDER_STATUSES)
            _validate_order_scope(etype, panel, protocol)
            if requested_instant > self._now():
                raise _Refusal(
                    "REQUESTED_AT_IN_FUTURE",
                    f"requested_at {requested_at} is after current_time {self.config.current_time}; an order cannot be received before it is requested.",
                    "requested_at",
                )

            payload = {
                "exam_order_id": oid,
                "version": ver,
                "supersedes_version": sup,
                "employer_id": employer,
                "candidate_id": candidate,
                "requisition_id": requisition,
                "position_code": position,
                "site_code": site,
                "candidate_legal_name": legal_name,
                "candidate_email": email,
                "exam_type": etype,
                "drug_panel": panel,
                "physical_protocol": protocol,
                "scheduled_on": scheduled_on,
                "requested_at": requested_at,
                "status": order_status,
            }
            record_key = f"{oid}@v{ver}"
            held = self.config.exam_orders.get(record_key)
            if held is not None:
                if _order_wire(held) == payload:
                    raise _Refusal(
                        "DUPLICATE_EXAM_ORDER_VERSION",
                        f"Exam order {oid} version {ver} has already been received.",
                        "version",
                    )
                raise _Refusal(
                    "EXAM_ORDER_VERSION_CONFLICT",
                    f"Exam order {oid} version {ver} is already held with different values; a correction must be a higher version.",
                    "version",
                )
            for row in self._order_versions(oid):
                if (row.candidate_id, row.requisition_id) != (candidate, requisition):
                    raise _Refusal(
                        "ORDER_IDENTITY_MISMATCH",
                        f"Exam order {oid} versions keep candidate_id {row.candidate_id} and requisition_id {row.requisition_id}; received {candidate} / {requisition}.",
                        "candidate_id",
                    )

            integrity = "OK"
            if ver > 1 and self.config.exam_orders.get(f"{oid}@v{ver - 1}") is None:
                integrity = "MISSING_PREDECESSOR"
            versions = [row.version for row in self._order_versions(oid)] + [ver]
            highest = max(versions)
            record = ReceivedExamOrderVersion(
                record_key=record_key,
                exam_order_id=oid,
                version=ver,
                supersedes_version=sup,
                employer_id=employer,
                candidate_id=candidate,
                requisition_id=requisition,
                position_code=position,
                site_code=site,
                candidate_legal_name=legal_name,
                candidate_email=email,
                exam_type=etype,
                drug_panel=panel,
                physical_protocol=protocol,
                scheduled_on=scheduled_on,
                requested_at=requested_at,
                status=order_status,
                received_at=self.config.current_time,
                is_current=(ver == highest),
                integrity_status=integrity,
            )
            updates = {}
            for row in self._order_versions(oid):
                flag = row.version == highest
                if row.is_current != flag:
                    updates[row.record_key] = row.model_copy(update={"is_current": flag})
            for key, row in updates.items():
                self.config.exam_orders[key] = row
            self.config.exam_orders[record_key] = record
            return _order_view(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_exam_orders(
        self,
        exam_order_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        employer_id: Optional[str] = None,
        status: Optional[Literal["SUBMITTED", "CANCELLED"]] = None,
        position_code: Optional[Literal["MAINT-TECH-2", "PROD-ASSOC-1", "CDL-DRIVER-1", "OFFICE-ADMIN-2"]] = None,
        site_code: Optional[Literal["PLNT-01", "WHSE-02", "OFC-03"]] = None,
        current_only: bool = True,
    ) -> dict:
        """List received exam order versions with every wire value and the derived work state.

        Read-only. Filters are exact and case-sensitive; current_only keeps only the highest version
        received per exam_order_id, so a correction or cancellation is visible as the current row.

        Args:
            exam_order_id: Exact exam order ID to filter.
            candidate_id: Exact candidate case ID to filter.
            employer_id: Employer ID to filter; normally JW-0142.
            status: SUBMITTED or CANCELLED.
            position_code: MAINT-TECH-2, PROD-ASSOC-1, CDL-DRIVER-1 or OFFICE-ADMIN-2.
            site_code: PLNT-01, WHSE-02 or OFC-03.
            current_only: When true (default) return only the highest received version per exam_order_id.

        Returns:
            {"orders": [...], "count": n}; each row carries the wire fields plus received_at,
            is_current, integrity_status and work_state (NO_VISIT, VISIT_SCHEDULED, EXAM_COMPLETED,
            EVIDENCE_RECORDED, DETERMINATION_EXPORTED or ORDER_CANCELLED).
        """
        try:
            only_current = True if current_only is None else _req_bool(current_only, "current_only")
            filters = {}
            if exam_order_id is not None:
                filters["exam_order_id"] = _req_str(exam_order_id, "exam_order_id")
            if candidate_id is not None:
                filters["candidate_id"] = _req_str(candidate_id, "candidate_id")
            if employer_id is not None:
                filters["employer_id"] = _req_str(employer_id, "employer_id")
            if status is not None:
                filters["status"] = _req_enum(status, "status", ORDER_STATUSES)
            if position_code is not None:
                filters["position_code"] = _req_enum(position_code, "position_code", POSITION_CODES)
            if site_code is not None:
                filters["site_code"] = _req_enum(site_code, "site_code", SITE_CODES)
            rows = sorted(
                self.config.exam_orders.values(), key=lambda row: (row.exam_order_id, row.version)
            )
            out = []
            for row in rows:
                if only_current and not row.is_current:
                    continue
                if any(getattr(row, name) != value for name, value in filters.items()):
                    continue
                view = _order_view(row)
                view["work_state"] = self._work_state(row)
                out.append(view)
            return {"orders": out, "count": len(out)}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def get_exam_order_workbench(self, exam_order_id: str, order_version: Optional[int] = None) -> dict:
        """Read one exam order version with its visits, local evidence, drafts and determination history.

        Read-only clinic workbench. Corporate clinical narrative and component findings stay local
        and are returned here, never on a wire.

        Args:
            exam_order_id: Exact exam order ID whose workbench is requested.
            order_version: Specific order version; omit to use the current highest version received.

        Returns:
            {"order": {...}, "visits": [...], "physical_evaluations": [...], "drug_screen_collections": [...],
            "drafts": [...], "fitness_determinations": [...]}; determination rows add exported_at,
            is_current, stale, stale_reason, expired, order_current_status and local source ids.
        """
        try:
            oid = _req_str(exam_order_id, "exam_order_id")
            versions = self._order_versions(oid)
            if not versions:
                raise _Refusal("ORDER_NOT_FOUND", f"No exam order {oid} is held.", "exam_order_id")
            if order_version is None:
                row = versions[-1]
            else:
                ver = _req_int(order_version, "order_version", minimum=1)
                row = next((item for item in versions if item.version == ver), None)
                if row is None:
                    raise _Refusal(
                        "ORDER_VERSION_NOT_FOUND",
                        f"Exam order {oid} version {ver} is not held; received versions are {[item.version for item in versions]}.",
                        "order_version",
                    )
            visits = sorted(
                (item for item in self.config.visits.values() if item.exam_order_id == oid),
                key=lambda item: item.visit_id,
            )
            evaluations = sorted(
                (item for item in self.config.evaluations.values() if item.exam_order_id == oid),
                key=lambda item: item.evaluation_id,
            )
            collections = sorted(
                (item for item in self.config.collections.values() if item.exam_order_id == oid),
                key=lambda item: (item.collected_at, item.collection_id),
            )
            drafts = sorted(
                (item for item in self.config.drafts.values() if item.exam_order_id == oid),
                key=lambda item: item.draft_id,
            )
            determinations = sorted(
                (item for item in self.config.determinations.values() if item.exam_order_id == oid),
                key=lambda item: (item.fitness_determination_id, item.version),
            )
            return {
                "order": _order_view(row),
                "visits": [_visit_view(item) for item in visits],
                "physical_evaluations": [_evaluation_view(item) for item in evaluations],
                "drug_screen_collections": [_collection_view(item) for item in collections],
                "drafts": [_draft_view(item) for item in drafts],
                "fitness_determinations": [
                    self._determination_view(item, include_sources=True) for item in determinations
                ],
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def read_reference_data(self) -> dict:
        """Read the clinic's fixed employer, site, position-template, panel, protocol, restriction and clinician rows.

        Read-only. The received wire always wins over a position template; a wire business ID never
        creates a reference row.

        Returns:
            {"employer": {...}, "sites": [...], "positions": [...], "drug_panels": [...],
            "physical_protocols": [...], "restriction_suggestions": [...], "clinicians": [...]}; use
            clinician_id values and max_validity_months to plan visits and reliance windows.
        """
        try:
            sites = [self.config.sites[code] for code in SITE_CODES if code in self.config.sites]
            positions = [
                self.config.exam_templates[code] for code in POSITION_CODES if code in self.config.exam_templates
            ]
            panels = [
                self.config.drug_panels[code] for code in ("DOT_5", "NON_DOT_5", "NONE") if code in self.config.drug_panels
            ]
            protocols = [
                self.config.physical_protocols[code]
                for code in PHYSICAL_PROTOCOLS
                if code in self.config.physical_protocols
            ]
            clinicians = sorted(self.config.clinicians.values(), key=lambda row: row.clinician_id)
            return {
                "employer": self.config.employer.model_dump(),
                "sites": [row.model_dump() for row in sites],
                "positions": [row.model_dump() for row in positions],
                "drug_panels": [row.model_dump() for row in panels],
                "physical_protocols": [row.model_dump() for row in protocols],
                "restriction_suggestions": list(self.config.restriction_suggestions),
                "clinicians": [row.model_dump() for row in clinicians],
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def schedule_exam_visit(
        self,
        exam_order_id: str,
        order_version: int,
        scheduled_at: DateTimeStr,
        clinician_id: str,
    ) -> dict:
        """Schedule a clinic encounter for the current SUBMITTED exam order version.

        The order version must be the highest received version and still SUBMITTED; scheduled_at
        must fall on or after the order's scheduled_on date and at or after requested_at. A
        CDL_DRIVER protocol needs an FMCSA National Registry examiner.

        Args:
            exam_order_id: Exact exam order ID being scheduled.
            order_version: Current order version being scheduled.
            scheduled_at: Timezone-aware scheduled encounter instant.
            clinician_id: Active EXAMINER clinician_id from read_reference_data.

        Returns:
            The SCHEDULED visit with visit_id, clinician_id, identity_verified false, attended null;
            pass visit_id to complete_exam_visit after the encounter.
        """
        try:
            oid = _req_str(exam_order_id, "exam_order_id")
            ver = _req_int(order_version, "order_version", minimum=1)
            scheduled = _to_instant(scheduled_at, "scheduled_at")
            row = self._order_record(oid, ver)
            if row is None:
                raise _Refusal(
                    "ORDER_VERSION_NOT_FOUND",
                    f"Exam order {oid} version {ver} is not held.",
                    "order_version",
                )
            current = self._current_order(oid)
            if current.version != ver:
                raise _Refusal(
                    "ORDER_VERSION_NOT_CURRENT",
                    f"Exam order {oid} version {ver} is superseded by version {current.version}; schedule the current version.",
                    "order_version",
                )
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "ORDER_CANCELLED",
                    f"Exam order {oid} version {ver} is CANCELLED; no visit can be scheduled.",
                    "order_version",
                )
            requested = _to_instant(row.requested_at, "requested_at")
            if scheduled < requested:
                raise _Refusal(
                    "SCHEDULED_BEFORE_REQUEST",
                    f"scheduled_at {_fmt(scheduled)} precedes requested_at {row.requested_at}.",
                    "scheduled_at",
                )
            plan_date = _to_date(row.scheduled_on, "scheduled_on")
            if _local_date(scheduled) < plan_date:
                raise _Refusal(
                    "SCHEDULED_BEFORE_PLANNED_DATE",
                    f"scheduled_at {_fmt(scheduled)} falls before the ordered exam date {row.scheduled_on} (America/Los_Angeles).",
                    "scheduled_at",
                )
            clinician = self.config.clinicians.get(_req_str(clinician_id, "clinician_id"))
            if clinician is None:
                raise _Refusal("CLINICIAN_NOT_FOUND", f"No clinic clinician {clinician_id!r} is held.", "clinician_id")
            if not clinician.active:
                raise _Refusal("CLINICIAN_INACTIVE", f"Clinician {clinician.clinician_id} is inactive; choose an active examiner.", "clinician_id")
            if "EXAMINER" not in clinician.roles:
                raise _Refusal(
                    "CLINICIAN_NOT_EXAMINER",
                    f"{clinician.clinician_id} does not hold the EXAMINER role; accepted examiners carry EXAMINER.",
                    "clinician_id",
                )
            if row.physical_protocol == "CDL_DRIVER" and not clinician.fmcsa_examiner_number:
                raise _Refusal(
                    "EXAMINER_NOT_FMCSA_QUALIFIED",
                    f"{clinician.clinician_id} has no FMCSA National Registry examiner number; a CDL_DRIVER exam requires one.",
                    "clinician_id",
                )
            visit_id, number = self._alloc("visit_seq", VISIT_PREFIX, set(self.config.visits))
            visit = ExamVisit(
                visit_id=visit_id,
                exam_order_id=oid,
                order_version=ver,
                scheduled_at=_fmt(scheduled),
                clinician_id=clinician.clinician_id,
                identity_verified=False,
                attended=None,
                exam_completed_at=None,
                status="SCHEDULED",
                corrected_at=None,
                correction_reason=None,
            )
            self.config.visits[visit_id] = visit
            self.config.visit_seq = number
            return _visit_view(visit)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def complete_exam_visit(
        self,
        visit_id: str,
        attended: bool,
        identity_verified: bool,
        exam_completed_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record check-in identity verification, attendance and the actual exam completion instant.

        Only a SCHEDULED visit whose order is still current and SUBMITTED with unchanged exam_type,
        drug_panel and physical_protocol can be completed. An attended visit requires identity
        verification and a completion instant at or after the scheduled instant and not after
        current_time; a no-show records no completion instant.

        Args:
            visit_id: Local scheduled visit ID.
            attended: true for attended, false for no-show.
            identity_verified: Whether photo ID was checked against candidate_legal_name; must be true when attended.
            exam_completed_at: Timezone-aware instant the encounter concluded; required when attended, otherwise null or omitted.

        Returns:
            The visit with status COMPLETED or NO_SHOW, attended, identity_verified and
            exam_completed_at; a COMPLETED visit is the prerequisite for recording evidence.
        """
        try:
            vid = _req_str(visit_id, "visit_id")
            visit = self.config.visits.get(vid)
            if visit is None:
                raise _Refusal("VISIT_NOT_FOUND", f"No clinic visit {vid} is held.", "visit_id")
            if visit.status != "SCHEDULED":
                raise _Refusal(
                    "VISIT_NOT_SCHEDULED",
                    f"Visit {vid} is {visit.status}; only a SCHEDULED visit can be completed.",
                    "visit_id",
                )
            did_attend = _req_bool(attended, "attended")
            verified = _req_bool(identity_verified, "identity_verified")
            row = self._order_record(visit.exam_order_id, visit.order_version)
            current = self._current_order(visit.exam_order_id)
            if row is None or current is None:
                raise _Refusal(
                    "ORDER_NOT_FOUND",
                    f"Exam order {visit.exam_order_id} version {visit.order_version} is not held.",
                    "visit_id",
                )
            if current.status != "SUBMITTED":
                raise _Refusal(
                    "ORDER_CANCELLED",
                    f"Exam order {visit.exam_order_id} version {current.version} is CANCELLED; the visit cannot be completed.",
                    "visit_id",
                )
            if (current.exam_type, current.drug_panel, current.physical_protocol) != (
                row.exam_type,
                row.drug_panel,
                row.physical_protocol,
            ):
                raise _Refusal(
                    "ORDER_SCOPE_CHANGED",
                    f"Exam order {visit.exam_order_id} version {current.version} changed exam_type, drug_panel or physical_protocol; schedule a new visit under the current version.",
                    "visit_id",
                )
            if did_attend:
                if not verified:
                    raise _Refusal(
                        "IDENTITY_NOT_VERIFIED",
                        "Check-in identity verification against candidate_legal_name must be true before a visit can be completed.",
                        "identity_verified",
                    )
                if exam_completed_at is None:
                    raise _Refusal(
                        "COMPLETION_TIME_REQUIRED",
                        "exam_completed_at is required when attended is true.",
                        "exam_completed_at",
                    )
                completed = _to_instant(exam_completed_at, "exam_completed_at")
                if completed < _to_instant(visit.scheduled_at, "scheduled_at"):
                    raise _Refusal(
                        "COMPLETION_BEFORE_SCHEDULE",
                        f"exam_completed_at {_fmt(completed)} precedes scheduled_at {visit.scheduled_at}.",
                        "exam_completed_at",
                    )
                if completed > self._now():
                    raise _Refusal(
                        "COMPLETION_IN_FUTURE",
                        f"exam_completed_at {_fmt(completed)} is after current_time {self.config.current_time}.",
                        "exam_completed_at",
                    )
                updated = visit.model_copy(
                    update={
                        "attended": True,
                        "identity_verified": True,
                        "exam_completed_at": _fmt(completed),
                        "status": "COMPLETED",
                    }
                )
            else:
                if exam_completed_at is not None:
                    raise _Refusal(
                        "UNEXPECTED_COMPLETION_TIME",
                        "A no-show records no exam_completed_at; omit it or pass null.",
                        "exam_completed_at",
                    )
                updated = visit.model_copy(
                    update={
                        "attended": False,
                        "identity_verified": verified,
                        "exam_completed_at": None,
                        "status": "NO_SHOW",
                    }
                )
            self.config.visits[vid] = updated
            return _visit_view(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def correct_exam_visit(self, visit_id: str, exam_completed_at: DateTimeStr, reason: str) -> dict:
        """Correct the recorded completion instant of a completed visit when the event time was wrong.

        The corrected instant must be at or after the scheduled instant, not before any recorded
        collection for the visit and not after current_time. Exported determinations that used this
        visit read back as stale until a new determination version or withdrawal is exported;
        exported wires are never edited.

        Args:
            visit_id: Completed local visit whose completion instant is being corrected.
            exam_completed_at: Corrected timezone-aware encounter completion instant.
            reason: Why the previously recorded completion instant was wrong.

        Returns:
            The visit with the corrected exam_completed_at plus corrected_at and correction_reason.
        """
        try:
            vid = _req_str(visit_id, "visit_id")
            visit = self.config.visits.get(vid)
            if visit is None:
                raise _Refusal("VISIT_NOT_FOUND", f"No clinic visit {vid} is held.", "visit_id")
            if visit.status != "COMPLETED":
                raise _Refusal(
                    "VISIT_NOT_COMPLETED",
                    f"Visit {vid} is {visit.status}; only a COMPLETED visit has a completion instant to correct.",
                    "visit_id",
                )
            reason_text = _req_str(reason, "reason")
            completed = _to_instant(exam_completed_at, "exam_completed_at")
            if completed < _to_instant(visit.scheduled_at, "scheduled_at"):
                raise _Refusal(
                    "COMPLETION_BEFORE_SCHEDULE",
                    f"exam_completed_at {_fmt(completed)} precedes scheduled_at {visit.scheduled_at}.",
                    "exam_completed_at",
                )
            if completed > self._now():
                raise _Refusal(
                    "COMPLETION_IN_FUTURE",
                    f"exam_completed_at {_fmt(completed)} is after current_time {self.config.current_time}.",
                    "exam_completed_at",
                )
            if _fmt(completed) == visit.exam_completed_at:
                raise _Refusal(
                    "COMPLETION_UNCHANGED",
                    f"exam_completed_at already equals {visit.exam_completed_at}; no correction is required.",
                    "exam_completed_at",
                )
            for collection in self.config.collections.values():
                if collection.visit_id != vid or collection.status == "VOIDED":
                    continue
                if _to_instant(collection.collected_at, "collected_at") > completed:
                    raise _Refusal(
                        "COMPLETION_BEFORE_EVIDENCE",
                        f"Collection {collection.collection_id} was collected at {collection.collected_at}; the corrected completion instant {_fmt(completed)} must not precede recorded evidence.",
                        "exam_completed_at",
                    )
            updated = visit.model_copy(
                update={
                    "exam_completed_at": _fmt(completed),
                    "corrected_at": self.config.current_time,
                    "correction_reason": reason_text,
                }
            )
            self.config.visits[vid] = updated
            return _visit_view(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_physical_capacity_evaluation(
        self,
        visit_id: str,
        component_findings: dict,
        essential_functions_met: bool,
        clinician_narrative: str,
    ) -> dict:
        """Record the ordered physical-capacity protocol and essential-function assessment for a visit.

        Requires a completed attended visit under a current SUBMITTED order whose exam_type is
        PHYSICAL or PHYSICAL_AND_DRUG. The evaluation is confidential clinic evidence: it supports
        the fitness result and is never exported. One ACTIVE evaluation per visit.

        Args:
            visit_id: Completed visit for the physical evaluation.
            component_findings: Object of clinician-entered strings; must contain vitals, vision, hearing, musculoskeletal and lift_carry, plus cdl_qualification for CDL_DRIVER.
            essential_functions_met: Whether the candidate can perform the ordered essential functions under the recorded findings.
            clinician_narrative: Confidential clinical narrative; readable in the clinic workbench, never exported.

        Returns:
            The ACTIVE evaluation with evaluation_id, protocol, component_findings, recorded_at and
            status; void_exam_evidence can retire it before recording a replacement.
        """
        try:
            visit, order_row = self._visit_for_work(visit_id, need_physical=True)
            required = list(FINDING_KEYS)
            if order_row.physical_protocol == "CDL_DRIVER":
                required.append("cdl_qualification")
            findings = _req_findings(component_findings, "component_findings", required)
            met = _req_bool(essential_functions_met, "essential_functions_met")
            narrative = _req_str(clinician_narrative, "clinician_narrative")
            if self._active_evaluation(visit.visit_id) is not None:
                raise _Refusal(
                    "ACTIVE_EVALUATION_EXISTS",
                    f"Visit {visit.visit_id} already has an ACTIVE physical evaluation; void it with void_exam_evidence before recording a replacement.",
                    "visit_id",
                )
            evaluation_id, number = self._alloc(
                "evaluation_seq", EVALUATION_PREFIX, set(self.config.evaluations)
            )
            record = PhysicalCapacityEvaluation(
                evaluation_id=evaluation_id,
                visit_id=visit.visit_id,
                exam_order_id=order_row.exam_order_id,
                order_version=order_row.version,
                protocol=order_row.physical_protocol,
                component_findings=findings,
                essential_functions_met=met,
                clinician_narrative=narrative,
                recorded_at=self.config.current_time,
                status="ACTIVE",
                void_reason=None,
                voided_at=None,
            )
            self.config.evaluations[evaluation_id] = record
            self.config.evaluation_seq = number
            return _evaluation_view(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_drug_screen_collection(
        self,
        visit_id: str,
        collected_at: DateTimeStr,
        custody_form_reference: str,
        collector_id: str,
        sufficient_quantity: bool,
        specimen_valid: bool,
        lab_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "INVALID"],
        mro_verified: bool,
        split_specimen_status: Literal["NOT_APPLICABLE", "AVAILABLE", "REQUESTED", "COMPLETED"],
        direct_observation: bool,
        recollection_required: bool,
        invalid_reason: Optional[str] = None,
        creatinine_mg_dl: Optional[float] = None,
        laboratory_accession: Optional[str] = None,
        mro_id: Optional[str] = None,
        mro_verified_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record the initial urine collection, custody, validity, laboratory result and review state.

        Requires a completed attended visit under a current SUBMITTED order whose exam_type is
        DRUG_SCREEN or PHYSICAL_AND_DRUG. panel_code and split_specimen are derived from the order;
        DOT_5 needs a DOT-trained collector and a split status other than NOT_APPLICABLE. Only the
        aggregate laboratory result is stored, and a positive counts as reportable only after
        verification with any DOT split request closed.

        Args:
            visit_id: Completed visit where the specimen was collected.
            collected_at: Timezone-aware collection instant, between the scheduled instant and the exam completion instant.
            custody_form_reference: Federal CCF reference for DOT_5 or non-federal custody form reference for NON_DOT_5.
            collector_id: COLLECTOR clinician_id from read_reference_data; must be dot_collector_trained for DOT_5.
            sufficient_quantity: Whether the specimen met the ordered sufficiency rule.
            specimen_valid: Whether temperature, creatinine and adulterant/substitution checks passed.
            lab_result: NEGATIVE, POSITIVE, PENDING or INVALID; aggregate only, no analyte breakdown.
            mro_verified: Whether medical review of the result is complete.
            split_specimen_status: NOT_APPLICABLE, AVAILABLE, REQUESTED or COMPLETED; REQUESTED/COMPLETED require a POSITIVE result.
            direct_observation: Whether the collection was directly observed.
            recollection_required: Whether a replacement collection is needed before a work-authorized determination.
            invalid_reason: Reason the specimen is insufficient, dilute or invalid, or null.
            creatinine_mg_dl: Urine creatinine in mg/dL, or null; 2 through 5 inclusive triggers direct-observation recollection.
            laboratory_accession: Laboratory accession number, or null while unavailable.
            mro_id: Verifying MRO clinician_id; required when mro_verified is true.
            mro_verified_at: Timezone-aware verification instant; required when mro_verified is true.

        Returns:
            The ACTIVE collection with collection_id, panel_code, split_specimen, lab_result and all
            custody, validity and review fields; pass collection_id to record_collection_verification
            when further review arrives.
        """
        try:
            visit, order_row = self._visit_for_work(visit_id, need_drug=True)
            if self._active_collection(order_row.exam_order_id) is not None:
                raise _Refusal(
                    "ACTIVE_COLLECTION_EXISTS",
                    f"Exam order {order_row.exam_order_id} already has an ACTIVE collection; record a replacement with record_recollection_collection.",
                    "visit_id",
                )
            values = self._validate_collection(
                visit=visit,
                order_row=order_row,
                collected_at=collected_at,
                custody_form_reference=custody_form_reference,
                collector_id=collector_id,
                sufficient_quantity=sufficient_quantity,
                specimen_valid=specimen_valid,
                invalid_reason=invalid_reason,
                creatinine_mg_dl=creatinine_mg_dl,
                laboratory_accession=laboratory_accession,
                lab_result=lab_result,
                mro_verified=mro_verified,
                mro_id=mro_id,
                mro_verified_at=mro_verified_at,
                split_specimen_status=split_specimen_status,
                direct_observation=direct_observation,
                recollection_required=recollection_required,
            )
            collection_id, number = self._alloc(
                "collection_seq", COLLECTION_PREFIX, set(self.config.collections)
            )
            record = DrugScreenCollection(
                collection_id=collection_id,
                visit_id=visit.visit_id,
                exam_order_id=order_row.exam_order_id,
                order_version=order_row.version,
                prior_collection_id=None,
                specimen_type="URINE",
                status="ACTIVE",
                void_reason=None,
                voided_at=None,
                **values,
            )
            self.config.collections[collection_id] = record
            self.config.collection_seq = number
            return _collection_view(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_recollection_collection(
        self,
        visit_id: str,
        prior_collection_id: str,
        collected_at: DateTimeStr,
        custody_form_reference: str,
        collector_id: str,
        sufficient_quantity: bool,
        specimen_valid: bool,
        lab_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "INVALID"],
        mro_verified: bool,
        split_specimen_status: Literal["NOT_APPLICABLE", "AVAILABLE", "REQUESTED", "COMPLETED"],
        direct_observation: bool,
        recollection_required: bool,
        invalid_reason: Optional[str] = None,
        creatinine_mg_dl: Optional[float] = None,
        laboratory_accession: Optional[str] = None,
        mro_id: Optional[str] = None,
        mro_verified_at: Optional[DateTimeStr] = None,
    ) -> dict:
        """Record a linked replacement collection after an insufficient, invalid or dilute specimen.

        The prior collection must be ACTIVE, belong to the same exam_order_id and still need a
        replacement; it becomes SUPERSEDED and the replacement cites it as prior_collection_id. A
        prior negative dilute with creatinine from 2 through 5 mg/dL inclusive requires
        direct_observation true. The order must still be current SUBMITTED.

        Args:
            visit_id: Completed visit where the replacement specimen was collected.
            prior_collection_id: ACTIVE collection_id being replaced.
            collected_at: Timezone-aware replacement collection instant, after the prior collection.
            custody_form_reference: Federal CCF reference for DOT_5 or non-federal custody form reference for NON_DOT_5.
            collector_id: COLLECTOR clinician_id; must be dot_collector_trained for DOT_5.
            sufficient_quantity: Whether the replacement specimen met the ordered sufficiency rule.
            specimen_valid: Whether temperature, creatinine and adulterant/substitution checks passed.
            lab_result: NEGATIVE, POSITIVE, PENDING or INVALID; aggregate only.
            mro_verified: Whether medical review of the result is complete.
            split_specimen_status: NOT_APPLICABLE, AVAILABLE, REQUESTED or COMPLETED.
            direct_observation: Whether the replacement collection was directly observed.
            recollection_required: Whether yet another replacement collection is still needed.
            invalid_reason: Reason the specimen is insufficient, dilute or invalid, or null.
            creatinine_mg_dl: Urine creatinine in mg/dL, or null.
            laboratory_accession: Laboratory accession number, or null while unavailable.
            mro_id: Verifying MRO clinician_id; required when mro_verified is true.
            mro_verified_at: Timezone-aware verification instant; required when mro_verified is true.

        Returns:
            {"collection": {...}, "superseded_collection_id": "..."} where collection is the new
            ACTIVE record; prepare a new determination version once the replacement result is final.
        """
        try:
            visit, order_row = self._visit_for_work(visit_id, need_drug=True)
            prior_id = _req_str(prior_collection_id, "prior_collection_id")
            prior = self.config.collections.get(prior_id)
            if prior is None:
                raise _Refusal(
                    "COLLECTION_NOT_FOUND",
                    f"No drug collection {prior_id} is held.",
                    "prior_collection_id",
                )
            if prior.status != "ACTIVE":
                raise _Refusal(
                    "COLLECTION_NOT_ACTIVE",
                    f"Collection {prior_id} is {prior.status}; only an ACTIVE collection can be replaced.",
                    "prior_collection_id",
                )
            if prior.exam_order_id != order_row.exam_order_id:
                raise _Refusal(
                    "COLLECTION_ORDER_MISMATCH",
                    f"Collection {prior_id} belongs to exam order {prior.exam_order_id}; a recollection keeps exam order {order_row.exam_order_id}.",
                    "prior_collection_id",
                )
            needs_replacement = (
                prior.recollection_required
                or not prior.specimen_valid
                or not prior.sufficient_quantity
                or prior.lab_result in ("INVALID", "PENDING")
            )
            if not needs_replacement:
                raise _Refusal(
                    "RECOLLECTION_NOT_REQUIRED",
                    f"Collection {prior_id} has a final {prior.lab_result} result with valid, sufficient specimen; no replacement is required.",
                    "prior_collection_id",
                )
            values = self._validate_collection(
                visit=visit,
                order_row=order_row,
                collected_at=collected_at,
                custody_form_reference=custody_form_reference,
                collector_id=collector_id,
                sufficient_quantity=sufficient_quantity,
                specimen_valid=specimen_valid,
                invalid_reason=invalid_reason,
                creatinine_mg_dl=creatinine_mg_dl,
                laboratory_accession=laboratory_accession,
                lab_result=lab_result,
                mro_verified=mro_verified,
                mro_id=mro_id,
                mro_verified_at=mro_verified_at,
                split_specimen_status=split_specimen_status,
                direct_observation=direct_observation,
                recollection_required=recollection_required,
            )
            if _to_instant(values["collected_at"], "collected_at") <= _to_instant(prior.collected_at, "collected_at"):
                raise _Refusal(
                    "COLLECTED_BEFORE_PRIOR",
                    f"collected_at {values['collected_at']} must be after the prior collection instant {prior.collected_at}.",
                    "collected_at",
                )
            if (
                prior.lab_result == "NEGATIVE"
                and prior.specimen_valid
                and prior.creatinine_mg_dl is not None
                and Decimal("2") <= Decimal(str(prior.creatinine_mg_dl)) <= Decimal("5")
                and not values["direct_observation"]
            ):
                raise _Refusal(
                    "DIRECT_OBSERVATION_REQUIRED",
                    f"Prior collection {prior_id} was a negative dilute with creatinine {prior.creatinine_mg_dl} mg/dL; direct_observation true is required for the replacement.",
                    "direct_observation",
                )
            collection_id, number = self._alloc(
                "collection_seq", COLLECTION_PREFIX, set(self.config.collections)
            )
            record = DrugScreenCollection(
                collection_id=collection_id,
                visit_id=visit.visit_id,
                exam_order_id=order_row.exam_order_id,
                order_version=order_row.version,
                prior_collection_id=prior_id,
                specimen_type="URINE",
                status="ACTIVE",
                void_reason=None,
                voided_at=None,
                **values,
            )
            superseded = prior.model_copy(update={"status": "SUPERSEDED"})
            self.config.collections[prior_id] = superseded
            self.config.collections[collection_id] = record
            self.config.collection_seq = number
            return {"collection": _collection_view(record), "superseded_collection_id": prior_id}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_collection_verification(
        self,
        collection_id: str,
        lab_result: Literal["NEGATIVE", "POSITIVE", "PENDING", "INVALID"],
        mro_verified: bool,
        split_specimen_status: Literal["NOT_APPLICABLE", "AVAILABLE", "REQUESTED", "COMPLETED"],
        recollection_required: bool,
        mro_id: Optional[str] = None,
        mro_verified_at: Optional[DateTimeStr] = None,
        invalid_reason: Optional[str] = None,
    ) -> dict:
        """Update laboratory, review and split-specimen state on an ACTIVE collection.

        Custody and collection facts stay unchanged. A POSITIVE result is recorded only after
        verification; a DOT_5 verification needs an MRO-qualified verifier, and a REQUESTED split
        test keeps the aggregate result pending.

        Args:
            collection_id: ACTIVE collection_id being verified.
            lab_result: NEGATIVE, POSITIVE, PENDING or INVALID; aggregate only.
            mro_verified: Whether medical review of the result is complete.
            split_specimen_status: NOT_APPLICABLE, AVAILABLE, REQUESTED or COMPLETED; REQUESTED/COMPLETED require a POSITIVE result.
            recollection_required: Whether a replacement collection is needed before a work-authorized determination.
            mro_id: Verifying MRO clinician_id; required when mro_verified is true, null otherwise.
            mro_verified_at: Timezone-aware verification instant; required when mro_verified is true, null otherwise.
            invalid_reason: Reason the specimen is invalid or pending, or null.

        Returns:
            The updated ACTIVE collection with lab_result, mro_verified, mro_id, mro_verified_at,
            split_specimen_status and recollection_required; the derived drug aggregate follows it.
        """
        try:
            cid = _req_str(collection_id, "collection_id")
            record = self.config.collections.get(cid)
            if record is None:
                raise _Refusal("COLLECTION_NOT_FOUND", f"No drug collection {cid} is held.", "collection_id")
            if record.status != "ACTIVE":
                raise _Refusal(
                    "COLLECTION_NOT_ACTIVE",
                    f"Collection {cid} is {record.status}; only an ACTIVE collection can be verified.",
                    "collection_id",
                )
            visit = self.config.visits.get(record.visit_id)
            order_row = self._order_record(record.exam_order_id, record.order_version)
            if visit is None or order_row is None:
                raise _Refusal(
                    "RECORD_INCOMPLETE",
                    f"Collection {cid} cites visit {record.visit_id} or order {record.exam_order_id} version {record.order_version}, which is not held.",
                    "collection_id",
                )
            values = self._validate_collection(
                visit=visit,
                order_row=order_row,
                collected_at=record.collected_at,
                custody_form_reference=record.custody_form_reference,
                collector_id=record.collector_id,
                sufficient_quantity=record.sufficient_quantity,
                specimen_valid=record.specimen_valid,
                invalid_reason=invalid_reason,
                creatinine_mg_dl=record.creatinine_mg_dl,
                laboratory_accession=record.laboratory_accession,
                lab_result=lab_result,
                mro_verified=mro_verified,
                mro_id=mro_id,
                mro_verified_at=mro_verified_at,
                split_specimen_status=split_specimen_status,
                direct_observation=record.direct_observation,
                recollection_required=recollection_required,
            )
            updated = record.model_copy(
                update={
                    "lab_result": values["lab_result"],
                    "mro_verified": values["mro_verified"],
                    "mro_id": values["mro_id"],
                    "mro_verified_at": values["mro_verified_at"],
                    "split_specimen_status": values["split_specimen_status"],
                    "recollection_required": values["recollection_required"],
                    "invalid_reason": values["invalid_reason"],
                }
            )
            self.config.collections[cid] = updated
            return _collection_view(updated)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_exam_evidence(
        self,
        evidence_type: Literal["PHYSICAL_EVALUATION", "DRUG_COLLECTION"],
        evidence_id: str,
        reason: str,
    ) -> dict:
        """Retire a mistaken or invalidated physical evaluation or drug collection while keeping it for audit.

        The evidence becomes VOIDED with the reason and current_time. Any exported determination
        whose local audit cites it reads back as stale but is not edited or auto-withdrawn; prepare a
        corrected or withdrawn determination version. A linked replacement collection stays ACTIVE.

        Args:
            evidence_type: PHYSICAL_EVALUATION or DRUG_COLLECTION.
            evidence_id: Local evaluation_id or collection_id being retired.
            reason: Why the evidence cannot be used.

        Returns:
            {"evidence_type", "evidence_id", "status", "void_reason", "voided_at",
            "stale_determination_ids"}; reissue each listed determination with a new version.
        """
        try:
            etype = _req_enum(evidence_type, "evidence_type", ("PHYSICAL_EVALUATION", "DRUG_COLLECTION"))
            eid = _req_str(evidence_id, "evidence_id")
            reason_text = _req_str(reason, "reason")
            if etype == "PHYSICAL_EVALUATION":
                record = self.config.evaluations.get(eid)
                if record is None:
                    raise _Refusal("EVIDENCE_NOT_FOUND", f"No physical evaluation {eid} is held.", "evidence_id")
                if record.status != "ACTIVE":
                    raise _Refusal(
                        "EVIDENCE_NOT_ACTIVE",
                        f"Physical evaluation {eid} is {record.status}; only ACTIVE evidence can be voided.",
                        "evidence_id",
                    )
                updated = record.model_copy(
                    update={"status": "VOIDED", "void_reason": reason_text, "voided_at": self.config.current_time}
                )
                stale_ids = self._stale_ids(evaluation_id=eid)
                self.config.evaluations[eid] = updated
                return {
                    "evidence_type": etype,
                    "evidence_id": eid,
                    "status": "VOIDED",
                    "void_reason": reason_text,
                    "voided_at": self.config.current_time,
                    "stale_determination_ids": stale_ids,
                }
            record = self.config.collections.get(eid)
            if record is None:
                raise _Refusal("EVIDENCE_NOT_FOUND", f"No drug collection {eid} is held.", "evidence_id")
            if record.status == "VOIDED":
                raise _Refusal(
                    "EVIDENCE_NOT_ACTIVE",
                    f"Drug collection {eid} is already VOIDED.",
                    "evidence_id",
                )
            updated = record.model_copy(
                update={"status": "VOIDED", "void_reason": reason_text, "voided_at": self.config.current_time}
            )
            stale_ids = self._stale_ids(collection_id=eid)
            self.config.collections[eid] = updated
            return {
                "evidence_type": etype,
                "evidence_id": eid,
                "status": "VOIDED",
                "void_reason": reason_text,
                "voided_at": self.config.current_time,
                "stale_determination_ids": stale_ids,
            }
        except _Refusal as exc:
            return exc.envelope()

    def _stale_ids(self, evaluation_id: Optional[str] = None, collection_id: Optional[str] = None) -> List[str]:
        out: List[str] = []
        rows = sorted(
            self.config.determinations.values(),
            key=lambda row: (row.fitness_determination_id, row.version),
        )
        for row in rows:
            if not row.is_current or row.status == "WITHDRAWN":
                continue
            if evaluation_id is not None and row.source_physical_evaluation_id == evaluation_id:
                out.append(row.fitness_determination_id)
            elif collection_id is not None and row.source_drug_collection_id == collection_id:
                out.append(row.fitness_determination_id)
        return out

    @tool
    def prepare_fitness_determination_draft(
        self,
        intended_result: Literal["FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN"],
        restrictions: List[str],
        visit_id: Optional[str] = None,
        fitness_determination_id: Optional[str] = None,
        effective_on: Optional[DateStr] = None,
        expires_on: Optional[DateStr] = None,
    ) -> dict:
        """Create or update the unsent next fitness-determination version with its evidence links and blockers.

        Nothing is exported and no work is authorized. Omit fitness_determination_id to issue a new
        determination from a completed visit (version 1); supply an existing FINAL or CORRECTED ID to
        prepare the next version of the same determination. A WITHDRAWN latest version cannot be
        revived. Consistency problems (order no longer current SUBMITTED, changed exam scope, missing
        or voided evidence, essential functions not met, a pending drug result on a work-authorized
        result, a POSITIVE result with an unrestricted FIT, out-of-range reliance window) are recorded
        as blockers that block export; a withdrawn latest version or a missing referenced record is
        refused outright. A verified POSITIVE result is reportable evidence that does not by itself
        bar a restricted fit, and this clinic records no employment consequence from it.

        Args:
            intended_result: FIT, FIT_WITH_RESTRICTIONS, NOT_FIT, PENDING_RECOLLECTION or WITHDRAWN.
            restrictions: Work-limit strings; requires a non-empty array for FIT_WITH_RESTRICTIONS and an empty array otherwise.
            visit_id: Completed visit whose completion instant and physical evaluation are used; required for issue and correction, omitted for withdrawal.
            fitness_determination_id: Existing FINAL or CORRECTED determination ID for a correction or withdrawal; omit to allocate a new one.
            effective_on: First reliance date YYYY-MM-DD; required unless WITHDRAWN, and not before the local exam date.
            expires_on: Last usable date YYYY-MM-DD; required unless WITHDRAWN, not before today and capped at the day before the 12-month anniversary (24 months for CDL_DRIVER with DOT_5).

        Returns:
            The EDITABLE draft with draft_id, prospective version and supersedes_version, derived
            drug_test_result, evidence source ids and blockers; export_fitness_determination emits it
            once blockers are empty.
        """
        try:
            result = _req_enum(intended_result, "intended_result", DETERMINATION_RESULTS)
            restriction_list = _req_str_list(restrictions, "restrictions")
            is_withdrawal = result == "WITHDRAWN"
            if is_withdrawal:
                restriction_list = []
                if visit_id is not None:
                    raise _Refusal(
                        "UNEXPECTED_VISIT_ID",
                        "A withdrawal is prepared from the existing determination; omit visit_id.",
                        "visit_id",
                    )
                if fitness_determination_id is None:
                    raise _Refusal(
                        "DETERMINATION_ID_REQUIRED",
                        "A withdrawal needs the existing fitness_determination_id.",
                        "fitness_determination_id",
                    )
            else:
                if visit_id is None:
                    raise _Refusal(
                        "VISIT_ID_REQUIRED",
                        "visit_id is required for a first issue or a correction.",
                        "visit_id",
                    )
                if effective_on is None or expires_on is None:
                    raise _Refusal(
                        "EFFECTIVE_WINDOW_REQUIRED",
                        "effective_on and expires_on are required unless intended_result is WITHDRAWN.",
                        "effective_on",
                    )

            visit = None
            latest = None
            det_number = None
            if is_withdrawal:
                fid = _req_str(fitness_determination_id, "fitness_determination_id")
                chain = self._determination_chain(fid)
                if not chain:
                    raise _Refusal(
                        "DETERMINATION_NOT_FOUND",
                        f"No fitness determination {fid} has been exported.",
                        "fitness_determination_id",
                    )
                latest = chain[-1]
                if latest.status == "WITHDRAWN":
                    raise _Refusal(
                        "DETERMINATION_WITHDRAWN",
                        f"Fitness determination {fid} version {latest.version} is WITHDRAWN; a withdrawn determination is terminal.",
                        "fitness_determination_id",
                    )
                exam_order_id = latest.exam_order_id
                exam_order_version = latest.exam_order_version
                exam_completed_at = latest.exam_completed_at
                effective_text = latest.effective_on
                expires_text = latest.expires_on
                editable = self._editable_draft(fitness_determination_id=fid)
            else:
                visit = self.config.visits.get(_req_str(visit_id, "visit_id"))
                if visit is None:
                    raise _Refusal("VISIT_NOT_FOUND", f"No clinic visit {visit_id!r} is held.", "visit_id")
                if visit.status != "COMPLETED" or visit.attended is not True:
                    raise _Refusal(
                        "VISIT_NOT_COMPLETED",
                        f"Visit {visit.visit_id} is {visit.status}; only a completed attended visit supports a determination.",
                        "visit_id",
                    )
                exam_order_id = visit.exam_order_id
                exam_order_version = visit.order_version
                exam_completed_at = visit.exam_completed_at
                effective_text = _to_date(effective_on, "effective_on").isoformat()
                expires_text = _to_date(expires_on, "expires_on").isoformat()
                if fitness_determination_id is not None:
                    fid = _req_str(fitness_determination_id, "fitness_determination_id")
                    chain = self._determination_chain(fid)
                    if not chain:
                        raise _Refusal(
                            "DETERMINATION_NOT_FOUND",
                            f"No fitness determination {fid} has been exported.",
                            "fitness_determination_id",
                        )
                    latest = chain[-1]
                    if latest.status == "WITHDRAWN":
                        raise _Refusal(
                            "DETERMINATION_WITHDRAWN",
                            f"Fitness determination {fid} version {latest.version} is WITHDRAWN; a withdrawn determination is terminal.",
                            "fitness_determination_id",
                        )
                    if latest.exam_order_id != exam_order_id:
                        raise _Refusal(
                            "EXAM_ORDER_MISMATCH",
                            f"Fitness determination {fid} binds exam order {latest.exam_order_id}; a materially new exam needs a new exam_order_id and a new fitness_determination_id.",
                            "fitness_determination_id",
                        )
                    editable = self._editable_draft(fitness_determination_id=fid)
                else:
                    editable = self._editable_draft(exam_order_id=exam_order_id)
                    if editable is not None:
                        fid = editable.fitness_determination_id
                    else:
                        fid, det_number = self._alloc_determination_id()
                    chain = self._determination_chain(fid)
                    latest = chain[-1] if chain else None

            chain = self._determination_chain(fid)
            latest = chain[-1] if chain else None
            next_version = latest.version + 1 if latest is not None else 1
            supersedes = latest.version if latest is not None else None

            derived = self._draft_state(
                {
                    "exam_order_id": exam_order_id,
                    "exam_order_version": exam_order_version,
                    "visit_id": visit.visit_id if visit is not None else None,
                    "intended_result": result,
                    "restrictions": restriction_list,
                    "effective_on": effective_text,
                    "expires_on": expires_text,
                    "fallback_exam_completed_at": exam_completed_at,
                }
            )
            if editable is not None:
                draft_id = editable.draft_id
                created_at = editable.created_at
                number = None
            else:
                draft_id, number = self._alloc("draft_seq", DRAFT_PREFIX, set(self.config.drafts))
                created_at = self.config.current_time
            intended_status = "WITHDRAWN" if is_withdrawal else ("FINAL" if next_version == 1 else "CORRECTED")
            draft = FitnessDeterminationDraft(
                draft_id=draft_id,
                exam_order_id=exam_order_id,
                exam_order_version=exam_order_version,
                visit_id=visit.visit_id if visit is not None else None,
                fitness_determination_id=fid,
                intended_result=result,
                restrictions=list(restriction_list),
                drug_test_result=derived["drug_test_result"],
                version=next_version,
                supersedes_version=supersedes,
                exam_completed_at=derived["exam_completed_at"],
                effective_on=effective_text,
                expires_on=expires_text,
                intended_status=intended_status,
                blockers=list(derived["blockers"]),
                source_physical_evaluation_id=derived["source_physical_evaluation_id"],
                source_drug_collection_id=derived["source_drug_collection_id"],
                status="EDITABLE",
                created_at=created_at,
                updated_at=self.config.current_time,
            )
            self.config.drafts[draft_id] = draft
            if number is not None:
                self.config.draft_seq = number
            if det_number is not None:
                self.config.determination_seq = det_number
            return _draft_view(draft)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_fitness_draft(self, draft_id: str) -> dict:
        """Discard an unsent editable draft without exporting any wire.

        Only an EDITABLE draft can be discarded; an EXPORTED or already DISCARDED draft is refused
        and no determination version is created.

        Args:
            draft_id: Editable local draft ID.

        Returns:
            {"draft_id", "status", "updated_at"} with status DISCARDED; prepare a new draft to continue.
        """
        try:
            did = _req_str(draft_id, "draft_id")
            draft = self.config.drafts.get(did)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", f"No fitness determination draft {did} is held.", "draft_id")
            if draft.status != "EDITABLE":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"Draft {did} is {draft.status}; only an EDITABLE draft can be discarded.",
                    "draft_id",
                )
            updated = draft.model_copy(update={"status": "DISCARDED", "updated_at": self.config.current_time})
            self.config.drafts[did] = updated
            return {"draft_id": did, "status": "DISCARDED", "updated_at": updated.updated_at}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_fitness_determination(self, draft_id: str) -> dict:
        """Export the current editable draft as a versioned fitness-determination wire.

        Blockers are recomputed against current state and the export is refused while any remain.
        A first issue is version 1 with status FINAL, a correction reuses the same
        fitness_determination_id and exam_order_id with a higher version naming its predecessor and
        status CORRECTED, and a withdrawal writes result and status WITHDRAWN terminally. Exported
        versions are immutable.

        Args:
            draft_id: Editable prepared draft to export.

        Returns:
            Exactly the 13 fitness-determination wire keys; Juniper Works reads result, restrictions,
            drug_test_result, effective_on and expires_on, and version tracking follows the same ID.
        """
        try:
            did = _req_str(draft_id, "draft_id")
            draft = self.config.drafts.get(did)
            if draft is None:
                raise _Refusal("DRAFT_NOT_FOUND", f"No fitness determination draft {did} is held.", "draft_id")
            if draft.status != "EDITABLE":
                raise _Refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"Draft {did} is {draft.status}; only an EDITABLE draft can be exported.",
                    "draft_id",
                )
            derived = self._draft_state(
                {
                    "exam_order_id": draft.exam_order_id,
                    "exam_order_version": draft.exam_order_version,
                    "visit_id": draft.visit_id,
                    "intended_result": draft.intended_result,
                    "restrictions": list(draft.restrictions),
                    "effective_on": draft.effective_on,
                    "expires_on": draft.expires_on,
                    "fallback_exam_completed_at": draft.exam_completed_at,
                }
            )
            blockers = derived["blockers"]
            if blockers:
                raise _Refusal(
                    "DRAFT_HAS_BLOCKERS",
                    f"Draft {did} still has unresolved blockers: {', '.join(blockers)}.",
                    "blockers",
                    {"blockers": blockers},
                )
            fid = draft.fitness_determination_id
            chain = self._determination_chain(fid)
            if chain and chain[-1].status == "WITHDRAWN":
                raise _Refusal(
                    "DETERMINATION_WITHDRAWN",
                    f"Fitness determination {fid} version {chain[-1].version} is WITHDRAWN; a withdrawn determination is terminal.",
                    "draft_id",
                )
            expected_version = chain[-1].version + 1 if chain else 1
            if draft.version != expected_version:
                raise _Refusal(
                    "STALE_DRAFT",
                    f"Draft {did} was prepared for version {draft.version} but the current chain expects version {expected_version}; prepare the draft again.",
                    "draft_id",
                )
            record_key = f"{fid}@v{draft.version}"
            if record_key in self.config.determinations:
                raise _Refusal(
                    "DUPLICATE_DETERMINATION_VERSION",
                    f"Fitness determination {fid} version {draft.version} has already been exported.",
                    "draft_id",
                )
            result = draft.intended_result
            drug_test_result = derived["drug_test_result"]
            restrictions = list(draft.restrictions)
            if result == "FIT" and restrictions:
                raise _Refusal(
                    "WIRE_INCONSISTENT",
                    "Result FIT requires an empty restrictions array.",
                    "draft_id",
                )
            if result == "FIT_WITH_RESTRICTIONS" and not restrictions:
                raise _Refusal(
                    "WIRE_INCONSISTENT",
                    "Result FIT_WITH_RESTRICTIONS requires a non-empty restrictions array.",
                    "draft_id",
                )
            if result == "FIT" and drug_test_result not in ("NEGATIVE", "NOT_APPLICABLE"):
                raise _Refusal(
                    "WIRE_INCONSISTENT",
                    f"Result FIT requires drug_test_result NEGATIVE or NOT_APPLICABLE; derived value is {drug_test_result}.",
                    "draft_id",
                )
            if result == "PENDING_RECOLLECTION" and drug_test_result != "PENDING":
                raise _Refusal(
                    "WIRE_INCONSISTENT",
                    f"Result PENDING_RECOLLECTION requires drug_test_result PENDING; derived value is {drug_test_result}.",
                    "draft_id",
                )
            status = "WITHDRAWN" if result == "WITHDRAWN" else ("FINAL" if draft.version == 1 else "CORRECTED")
            record = FitnessDeterminationVersion(
                record_key=record_key,
                fitness_determination_id=fid,
                exam_order_id=draft.exam_order_id,
                version=draft.version,
                supersedes_version=chain[-1].version if chain else None,
                employer_id=EMPLOYER_ID,
                candidate_id=derived["candidate_id"],
                exam_completed_at=derived["exam_completed_at"],
                result=result,
                restrictions=restrictions,
                drug_test_result=drug_test_result,
                effective_on=draft.effective_on,
                expires_on=draft.expires_on,
                status=status,
                exported_at=self.config.current_time,
                exam_order_version=draft.exam_order_version,
                source_visit_id=draft.visit_id,
                source_physical_evaluation_id=derived["source_physical_evaluation_id"],
                source_drug_collection_id=derived["source_drug_collection_id"],
                is_current=True,
            )
            superseded_updates = {}
            for row in chain:
                if row.is_current:
                    superseded_updates[row.record_key] = row.model_copy(update={"is_current": False})
            exported_draft = draft.model_copy(
                update={
                    "status": "EXPORTED",
                    "drug_test_result": drug_test_result,
                    "blockers": [],
                    "updated_at": self.config.current_time,
                }
            )
            for key, row in superseded_updates.items():
                self.config.determinations[key] = row
            self.config.determinations[record_key] = record
            self.config.drafts[did] = exported_draft
            return _determination_wire(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_fitness_determinations(
        self,
        fitness_determination_id: Optional[str] = None,
        exam_order_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        result: Optional[
            Literal["FIT", "FIT_WITH_RESTRICTIONS", "NOT_FIT", "PENDING_RECOLLECTION", "WITHDRAWN"]
        ] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "WITHDRAWN"]] = None,
        current_only: bool = True,
    ) -> dict:
        """List exported fitness determinations with every wire field and local readback status.

        Read-only. current_only keeps the highest exported version per fitness_determination_id;
        superseded, corrected and withdrawn history stays readable when it is false. expired is
        computed from current_time, so a determination past expires_on needs a new exam order.

        Args:
            fitness_determination_id: Exact determination ID to filter.
            exam_order_id: Exact exam order ID to filter.
            candidate_id: Exact candidate case ID to filter.
            result: FIT, FIT_WITH_RESTRICTIONS, NOT_FIT, PENDING_RECOLLECTION or WITHDRAWN.
            status: FINAL, CORRECTED or WITHDRAWN.
            current_only: When true (default) return only the highest exported version per determination ID.

        Returns:
            {"determinations": [...], "count": n}; each row carries the 13 wire keys plus exported_at,
            exam_order_version, is_current, stale, stale_reason, expired and order_current_status.
        """
        try:
            only_current = True if current_only is None else _req_bool(current_only, "current_only")
            filters = {}
            if fitness_determination_id is not None:
                filters["fitness_determination_id"] = _req_str(fitness_determination_id, "fitness_determination_id")
            if exam_order_id is not None:
                filters["exam_order_id"] = _req_str(exam_order_id, "exam_order_id")
            if candidate_id is not None:
                filters["candidate_id"] = _req_str(candidate_id, "candidate_id")
            if result is not None:
                filters["result"] = _req_enum(result, "result", DETERMINATION_RESULTS)
            if status is not None:
                filters["status"] = _req_enum(status, "status", DETERMINATION_STATUSES)
            rows = sorted(
                self.config.determinations.values(),
                key=lambda row: (row.fitness_determination_id, row.version),
            )
            out = []
            for row in rows:
                if only_current and not row.is_current:
                    continue
                if any(getattr(row, name) != value for name, value in filters.items()):
                    continue
                out.append(self._determination_view(row))
            return {"determinations": out, "count": len(out)}
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    EmployerRef,
    SiteRef,
    ExamTemplate,
    DrugPanelRef,
    PhysicalProtocolRef,
    ClinicClinician,
    ReceivedExamOrderVersion,
    ExamVisit,
    PhysicalCapacityEvaluation,
    DrugScreenCollection,
    FitnessDeterminationDraft,
    FitnessDeterminationVersion,
    MillCreekState,
]

TOOL_CLASS = MillCreekOccupationalHealth
