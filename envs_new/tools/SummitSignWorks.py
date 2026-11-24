"""Summit Sign Works signage project manager for the 2026 Mill District storefront build-out.

One Pydantic v2 state module plus one tool class. All state lives in ``self.config``.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SITE_ID = "SITE-MD-14"
PACKAGE_ID = "PKG-MD14-STOREFRONT"
OPENING_TIME = "2026-04-06T16:00:00+00:00"

_STATUS_PATTERN = r"^[A-Z][A-Z0-9_]*$"
_DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
_DECISION_STATUSES = ("APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED")
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})$")
_DATE_RE = re.compile(_DATE_PATTERN)

try:  # pragma: no cover - depends on the host tz database
    from zoneinfo import ZoneInfo

    _LA_TZ = ZoneInfo("America/Los_Angeles")
except Exception:  # pragma: no cover
    _LA_TZ = None


# --------------------------------------------------------------------------- #
# Errors and small parsing helpers
# --------------------------------------------------------------------------- #


class _Refused(Exception):
    """A controlled refusal that never changes state."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    return _Refused(code, message, field).payload()


def _rkey(business_id: str, version: int) -> str:
    return "{}#v{}".format(business_id, version)


def _to_local(moment: datetime) -> datetime:
    if _LA_TZ is not None:
        return moment.astimezone(_LA_TZ)
    if moment.year == 2026:
        dst_start = datetime(2026, 3, 8, 10, 0, tzinfo=timezone.utc)
        dst_end = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
        offset = -7 if dst_start <= moment < dst_end else -8
    else:
        offset = -8
    return moment.astimezone(timezone(timedelta(hours=offset)))


def _local_date(moment: datetime) -> date:
    return _to_local(moment).date()


def _utc_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_ts(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not _TS_RE.match(value.strip()):
        raise _Refused(
            "INVALID_TIMESTAMP",
            "{} must be an ISO 8601 timestamp carrying a UTC offset, for example 2026-04-06T15:30:00Z".format(field),
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refused("INVALID_TIMESTAMP", "{} is not a valid ISO 8601 timestamp".format(field), field)
    if parsed.tzinfo is None:
        raise _Refused("INVALID_TIMESTAMP", "{} must carry a UTC offset".format(field), field)
    return parsed.astimezone(timezone.utc)


def _req_ts(value: str, field: str) -> datetime:
    """Parse a required ISO 8601 timestamp carrying a UTC offset into an aware UTC datetime."""
    return _parse_ts(value, field)


def _req_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refused("INVALID_DATE", "{} must be a calendar date formatted YYYY-MM-DD".format(field), field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refused("INVALID_DATE", "{} is not a valid calendar date".format(field), field)


def _approval_in_effect(decision: "PermitDecision", today: date) -> bool:
    if decision.status != "APPROVED" or not decision.valid_through:
        return False
    try:
        through = date.fromisoformat(decision.valid_through)
    except ValueError:
        return False
    return today <= through


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refused("INVALID_ARGUMENT", "{} must be a non-empty string".format(field), field)
    return value


def _str_field(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refused("INVALID_ARGUMENT", "{} must be a string".format(field), field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() in ("null", "none"):
        return None
    if not isinstance(value, str):
        raise _Refused("INVALID_ARGUMENT", "{} must be a string or null".format(field), field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refused("INVALID_ARGUMENT", "{} must be an integer".format(field), field)
    if minimum is not None and value < minimum:
        raise _Refused("INVALID_ARGUMENT", "{} must be at least {}".format(field, minimum), field)
    return value


def _opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() in ("null", "none"):
        return None
    return _req_int(value, field, minimum)


def _opt_date_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    _req_date(value, field)
    return value.strip()


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refused("INVALID_ARGUMENT", "{} must be a boolean".format(field), field)
    return value


def _req_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refused("INVALID_ARGUMENT", "{} must be an array of strings".format(field), field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise _Refused("INVALID_ARGUMENT", "{} must contain non-empty strings".format(field), field)
        out.append(item)
    return out


def _req_status(value, field: str) -> str:
    text = _req_str(value, field)
    if not re.match(_STATUS_PATTERN, text):
        raise _Refused("INVALID_ARGUMENT", "{} must be an uppercase status code such as SUBMITTED".format(field), field)
    return text


def _matches(record, values) -> bool:
    for key, expected in values.items():
        if getattr(record, key) != expected:
            return False
    return True


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class SignOrder(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<sign_order_id>#v<version>'.")
    sign_order_id: str = Field(default="SO-2026-0017", description="Business identifier for the tenant's sign order.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="SUBMITTED", pattern=_STATUS_PATTERN, description="Uppercase order status; only SUBMITTED authorizes new exports.")
    store_id: str = Field(default=SITE_ID, description="Site reference; must be SITE-MD-14 in this environment.")
    sign_package_id: str = Field(default=PACKAGE_ID, description="Package reference; must be PKG-MD14-STOREFRONT.")
    sign_type: str = Field(default="ILLUMINATED_CHANNEL_LETTER", description="Sign type code supplied by the tenant.")
    width_mm: int = Field(default=8400, ge=1, description="Sign width in integer millimetres.")
    height_mm: int = Field(default=900, ge=1, description="Sign height in integer millimetres.")
    depth_mm: int = Field(default=180, ge=1, description="Sign depth in integer millimetres.")
    electrical_load_watts: int = Field(default=420, ge=0, description="Sign electrical load in integer watts.")
    mounting: str = Field(default="WALL", description="Mounting type code supplied by the tenant.")
    requested_install_date: str = Field(default="2026-05-18", pattern=_DATE_PATTERN, description="Tenant-requested install date as YYYY-MM-DD.")
    design_file_ref: str = Field(default="CRG-MD14-SIGN-A3", description="Tenant design-file reference.")
    submitted_at: str = Field(default="2026-04-06T15:30:00Z", description="ISO 8601 UTC timestamp when the order version was submitted.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior version for the same order ID, or null for version 1.")


class PermitApplication(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<permit_application_id>#v<version>'.")
    permit_application_id: str = Field(default="PA-2026-0042", description="Business identifier for the permit application.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="SUBMITTED", pattern=_STATUS_PATTERN, description="Application status; export_permit_application always writes SUBMITTED.")
    sign_order_id: str = Field(default="SO-2026-0017", description="Sign order described by this application.")
    sign_order_version: int = Field(default=1, ge=1, description="Exact sign order version described by this application.")
    site_id: str = Field(default=SITE_ID, description="Site reference; must be SITE-MD-14.")
    sign_package_id: str = Field(default=PACKAGE_ID, description="Package reference; must be PKG-MD14-STOREFRONT.")
    sign_type: str = Field(default="ILLUMINATED_CHANNEL_LETTER", description="Sign type copied from the sign order version.")
    width_mm: int = Field(default=8400, ge=1, description="Copied sign width in integer millimetres.")
    height_mm: int = Field(default=900, ge=1, description="Copied sign height in integer millimetres.")
    depth_mm: int = Field(default=180, ge=1, description="Copied sign depth in integer millimetres.")
    electrical_load_watts: int = Field(default=420, ge=0, description="Copied sign electrical load in integer watts.")
    mounting: str = Field(default="WALL", description="Copied mounting type code.")
    zoning_district: str = Field(default="MU-DT", description="Zoning district supplied by the operator and stored verbatim.")
    submitted_at: str = Field(default="2026-04-06T15:55:00Z", description="ISO 8601 UTC timestamp when Summit exported the application version.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior application version, or null for version 1.")


class PermitDecision(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<permit_decision_id>#v<version>'.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Business identifier for the City's decision.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for a decision ID is current.")
    status: Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"] = Field(default="APPROVED", description="Decision outcome; only APPROVED can authorize work.")
    permit_application_id: str = Field(default="PA-2026-0042", description="Application ID decided by this record.")
    permit_application_version: int = Field(default=1, ge=1, description="Exact application version decided by this record.")
    site_id: str = Field(default=SITE_ID, description="Site reference; must match the application and be SITE-MD-14.")
    sign_package_id: str = Field(default=PACKAGE_ID, description="Package reference; must match the application and be PKG-MD14-STOREFRONT.")
    approved_width_mm: Optional[int] = Field(default=8400, ge=1, description="Approved width in integer millimetres; present on APPROVED decisions.")
    approved_height_mm: Optional[int] = Field(default=900, ge=1, description="Approved height in integer millimetres; present on APPROVED decisions.")
    approved_electrical_load_watts: Optional[int] = Field(default=420, ge=1, description="Approved electrical load in integer watts; present on APPROVED decisions.")
    conditions: List[str] = Field(default_factory=list, description="Condition strings that must each be locally cleared before installation order or closeout.")
    denial_reason: Optional[str] = Field(default=None, description="Denial reason; null means no denial.")
    valid_through: Optional[str] = Field(default="2026-09-30", description="Inclusive final validity date as YYYY-MM-DD evaluated in America/Los_Angeles; present on APPROVED decisions.")
    decided_at: str = Field(default="2026-04-10T17:20:00Z", description="ISO 8601 UTC timestamp when the City decided.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior decision version for the same decision ID, or null for version 1.")


class ElectricalWorkOrder(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<electrical_work_order_id>#v<version>'.")
    electrical_work_order_id: str = Field(default="EW-2026-0009", description="Business identifier for the electrical work order.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="ISSUED", pattern=_STATUS_PATTERN, description="Work-order status; export_electrical_work_order always writes ISSUED.")
    sign_order_id: str = Field(default="SO-2026-0017", description="Sign order authorizing the electrical work.")
    sign_order_version: int = Field(default=1, ge=1, description="Exact sign order version used to issue the work order.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Approved permit decision authorizing the work.")
    permit_decision_version: int = Field(default=1, ge=1, description="Exact permit decision version recorded on the work order.")
    site_id: str = Field(default=SITE_ID, description="Site reference; must be SITE-MD-14.")
    scope: str = Field(default="PRIMARY_CONNECTION_AND_LOW_VOLTAGE", description="Electrical scope code.")
    electrical_load_watts: int = Field(default=420, ge=0, description="Copied sign electrical load in integer watts.")
    service_voltage: int = Field(default=120, ge=1, description="Service voltage in integer volts.")
    requested_completion_date: str = Field(default="2026-05-08", pattern=_DATE_PATTERN, description="Requested electrical completion date as YYYY-MM-DD.")
    issued_at: str = Field(default="2026-04-13T16:10:00Z", description="ISO 8601 UTC timestamp when Summit issued the work order.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior work-order version, or null for version 1.")


class ElectricalCompletion(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<electrical_completion_id>#v<version>'.")
    electrical_completion_id: str = Field(default="EC-2026-0009", description="Business identifier for the electrical completion.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="COMPLETED", pattern=_STATUS_PATTERN, description="Completion status; COMPLETED is the only status that gates exports.")
    electrical_work_order_id: str = Field(default="EW-2026-0009", description="Electrical work order completed.")
    electrical_work_order_version: int = Field(default=1, ge=1, description="Exact work-order version completed.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Permit decision named by the completion.")
    permit_decision_version: int = Field(default=1, ge=1, description="Exact permit decision version named by the completion.")
    completed_at: str = Field(default="2026-05-06T21:45:00Z", description="ISO 8601 UTC timestamp of the electrical completion event.")
    circuit_count: int = Field(default=2, ge=1, description="Number of circuits installed.")
    measured_load_watts: int = Field(default=405, ge=0, description="Measured electrical load in integer watts; peer evidence.")
    inspection_status: str = Field(default="PASSED", description="VoltLine's inspection assertion; not a Summit inspection record.")
    notes: str = Field(default="", description="VoltLine's completion notes, preserved verbatim.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior completion version for the same completion ID, or null for version 1.")


class InstallationOrder(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<installation_order_id>#v<version>'.")
    installation_order_id: str = Field(default="IO-2026-0017", description="Business identifier for the installation order.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="ISSUED", pattern=_STATUS_PATTERN, description="Installation-order status; export_installation_order always writes ISSUED.")
    sign_order_id: str = Field(default="SO-2026-0017", description="Sign order authorizing the installation.")
    sign_order_version: int = Field(default=1, ge=1, description="Exact sign order version used to issue the order.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Approved permit decision authorizing installation.")
    permit_decision_version: int = Field(default=1, ge=1, description="Exact permit decision version recorded on the order.")
    electrical_completion_id: str = Field(default="EC-2026-0009", description="Current completed electrical completion prerequisite.")
    electrical_completion_version: int = Field(default=1, ge=1, description="Exact electrical completion version referenced.")
    site_id: str = Field(default=SITE_ID, description="Site reference; must be SITE-MD-14.")
    scheduled_install_date: str = Field(default="2026-05-18", pattern=_DATE_PATTERN, description="Scheduled install date as YYYY-MM-DD.")
    crew_size: int = Field(default=3, ge=1, description="Requested installation crew size.")
    lift_required: bool = Field(default=True, description="Whether a lift is required on site.")
    site_access_contact: str = Field(default="", description="On-site access contact for the installation crew.")
    issued_at: str = Field(default="2026-05-07T15:00:00Z", description="ISO 8601 UTC timestamp when Summit issued the installation order.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior installation-order version, or null for version 1.")


class InstallationCompletion(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<installation_completion_id>#v<version>'.")
    installation_completion_id: str = Field(default="IC-2026-0017", description="Business identifier for the installation completion.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="COMPLETED", pattern=_STATUS_PATTERN, description="Completion status; COMPLETED is the only status that gates closeout.")
    installation_order_id: str = Field(default="IO-2026-0017", description="Installation order completed.")
    installation_order_version: int = Field(default=1, ge=1, description="Exact installation-order version completed.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Permit decision named by the completion.")
    permit_decision_version: int = Field(default=1, ge=1, description="Exact permit decision version named by the completion.")
    completed_at: str = Field(default="2026-05-18T19:30:00Z", description="ISO 8601 UTC timestamp of the physical installation event.")
    sign_condition: str = Field(default="INSTALLED_NO_DEFECTS", description="Installed sign condition code.")
    photo_refs: List[str] = Field(default_factory=list, description="Photo-reference strings, preserved in order.")
    punch_list: List[str] = Field(default_factory=list, description="Defect codes or descriptions; an empty list means no defects.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior completion version for the same completion ID, or null for version 1.")


class CloseoutPackage(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<closeout_package_id>#v<version>'.")
    closeout_package_id: str = Field(default="CP-2026-0017", description="Business identifier for the closeout package.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="ISSUED", pattern=_STATUS_PATTERN, description="Closeout status; export_closeout_package always writes ISSUED.")
    sign_order_id: str = Field(default="SO-2026-0017", description="Sign order closed out.")
    sign_order_version: int = Field(default=1, ge=1, description="Exact sign order version closed out.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Current approved permit decision referenced.")
    permit_decision_version: int = Field(default=1, ge=1, description="Exact permit decision version referenced.")
    electrical_completion_id: str = Field(default="EC-2026-0009", description="Current electrical completion referenced.")
    electrical_completion_version: int = Field(default=1, ge=1, description="Exact electrical completion version referenced.")
    installation_completion_id: str = Field(default="IC-2026-0017", description="Current installation completion referenced.")
    installation_completion_version: int = Field(default=1, ge=1, description="Exact installation completion version referenced.")
    warranty_start: str = Field(default="2026-05-18", pattern=_DATE_PATTERN, description="Warranty start date as YYYY-MM-DD.")
    warranty_months: int = Field(default=24, ge=1, description="Warranty duration in whole months.")
    issued_at: str = Field(default="2026-05-19T16:00:00Z", description="ISO 8601 UTC timestamp when Summit issued the closeout package.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior closeout version, or null for version 1.")


class PunchItem(BaseModel):
    item: str = Field(default="", description="Punch-list defect code or description.")
    due_date: str = Field(default="", description="Punch-list due date as YYYY-MM-DD.")


class Acceptance(BaseModel):
    record_key: str = Field(default="", description="Composite storage key '<acceptance_id>#v<version>'.")
    acceptance_id: str = Field(default="AR-2026-0017", description="Business identifier for the tenant acceptance.")
    version: int = Field(default=1, ge=1, description="Positive integer version; the highest version for an ID is current.")
    status: str = Field(default="ACCEPTED_WITH_PUNCH_LIST", pattern=_STATUS_PATTERN, description="Acceptance status; illustrative value ACCEPTED_WITH_PUNCH_LIST.")
    closeout_package_id: str = Field(default="CP-2026-0017", description="Closeout package accepted by the tenant.")
    closeout_package_version: int = Field(default=1, ge=1, description="Exact closeout package version accepted.")
    site_id: str = Field(default=SITE_ID, description="Site reference; must be SITE-MD-14.")
    accepted_at: str = Field(default="2026-05-22T18:15:00Z", description="ISO 8601 UTC timestamp of tenant acceptance.")
    punch_list: List[PunchItem] = Field(default_factory=list, description="Punch-list items with item and due_date, preserved even if a due_date precedes accepted_at.")
    notes: str = Field(default="", description="Tenant acceptance notes, preserved verbatim.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Immediately prior acceptance version for the same acceptance ID, or null for version 1.")


class PermitConditionClearance(BaseModel):
    record_key: str = Field(default="", description="Storage key; equals the clearance_id.")
    clearance_id: str = Field(default="PCC-2026-0001", description="Local clearance identifier, generated as PCC-2026-####.")
    permit_decision_id: str = Field(default="PD-2026-0042", description="Permit decision whose condition is cleared.")
    permit_decision_version: int = Field(default=1, ge=1, description="Exact permit decision version whose condition is cleared.")
    condition: str = Field(default="", description="Condition string taken from the decision's conditions array.")
    evidence_ref: str = Field(default="", description="Local reference to the evidence satisfying the condition.")
    cleared_at: str = Field(default="2026-04-06T16:00:00Z", description="ISO 8601 UTC timestamp when the evidence was recorded or corrected.")


def _opening_sign_orders() -> Dict[str, SignOrder]:
    record = SignOrder(
        record_key=_rkey("SO-2026-0017", 1),
        sign_order_id="SO-2026-0017",
        version=1,
        status="SUBMITTED",
        store_id=SITE_ID,
        sign_package_id=PACKAGE_ID,
        sign_type="ILLUMINATED_CHANNEL_LETTER",
        width_mm=8400,
        height_mm=900,
        depth_mm=180,
        electrical_load_watts=420,
        mounting="WALL",
        requested_install_date="2026-05-18",
        design_file_ref="CRG-MD14-SIGN-A3",
        submitted_at="2026-04-06T15:30:00Z",
        supersedes_version=None,
    )
    return {record.record_key: record}


def _opening_permit_applications() -> Dict[str, PermitApplication]:
    record = PermitApplication(
        record_key=_rkey("PA-2026-0042", 1),
        permit_application_id="PA-2026-0042",
        version=1,
        status="SUBMITTED",
        sign_order_id="SO-2026-0017",
        sign_order_version=1,
        site_id=SITE_ID,
        sign_package_id=PACKAGE_ID,
        sign_type="ILLUMINATED_CHANNEL_LETTER",
        width_mm=8400,
        height_mm=900,
        depth_mm=180,
        electrical_load_watts=420,
        mounting="WALL",
        zoning_district="MU-DT",
        submitted_at="2026-04-06T15:55:00Z",
        supersedes_version=None,
    )
    return {record.record_key: record}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="ISO 8601 UTC instant owned by the runtime; tools stamp new records with it.")
    sign_orders: Dict[str, SignOrder] = Field(default_factory=_opening_sign_orders, description="Tenant sign orders keyed by '<sign_order_id>#v<version>'.")
    permit_applications: Dict[str, PermitApplication] = Field(default_factory=_opening_permit_applications, description="Permit applications sent to the City, keyed by '<id>#v<version>'.")
    permit_decisions: Dict[str, PermitDecision] = Field(default_factory=dict, description="City permit decisions received, keyed by '<id>#v<version>'.")
    electrical_work_orders: Dict[str, ElectricalWorkOrder] = Field(default_factory=dict, description="Electrical work orders issued to VoltLine, keyed by '<id>#v<version>'.")
    electrical_completions: Dict[str, ElectricalCompletion] = Field(default_factory=dict, description="Electrical completions received from VoltLine, keyed by '<id>#v<version>'.")
    installation_orders: Dict[str, InstallationOrder] = Field(default_factory=dict, description="Installation orders issued to Apex, keyed by '<id>#v<version>'.")
    installation_completions: Dict[str, InstallationCompletion] = Field(default_factory=dict, description="Installation completions received from Apex, keyed by '<id>#v<version>'.")
    closeout_packages: Dict[str, CloseoutPackage] = Field(default_factory=dict, description="Closeout packages sent to the tenant, keyed by '<id>#v<version>'.")
    acceptances: Dict[str, Acceptance] = Field(default_factory=dict, description="Tenant acceptances received, keyed by '<id>#v<version>'.")
    condition_clearances: Dict[str, PermitConditionClearance] = Field(default_factory=dict, description="Local permit-condition clearances keyed by clearance_id.")


DATABASE_SCHEMA = [
    SignOrder,
    PermitApplication,
    PermitDecision,
    ElectricalWorkOrder,
    ElectricalCompletion,
    InstallationOrder,
    InstallationCompletion,
    CloseoutPackage,
    PunchItem,
    Acceptance,
    PermitConditionClearance,
    MainModel,
]


# --------------------------------------------------------------------------- #
# Authoring policy and domain validation
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/sign_orders",
        "/permit_applications",
        "/permit_decisions",
        "/electrical_work_orders",
        "/electrical_completions",
        "/installation_orders",
        "/installation_completions",
        "/closeout_packages",
        "/acceptances",
        "/condition_clearances",
    ],
    "advance": [],
    "protected": ["/current_time"],
    "collections": {
        "/sign_orders": {"key": "record_key"},
        "/permit_applications": {"key": "record_key"},
        "/permit_decisions": {"key": "record_key"},
        "/electrical_work_orders": {"key": "record_key"},
        "/electrical_completions": {"key": "record_key"},
        "/installation_orders": {"key": "record_key"},
        "/installation_completions": {"key": "record_key"},
        "/closeout_packages": {"key": "record_key"},
        "/acceptances": {"key": "record_key"},
        "/condition_clearances": {"key": "clearance_id"},
    },
}

_VERSIONED = [
    ("sign_orders", "sign_order_id"),
    ("permit_applications", "permit_application_id"),
    ("permit_decisions", "permit_decision_id"),
    ("electrical_work_orders", "electrical_work_order_id"),
    ("electrical_completions", "electrical_completion_id"),
    ("installation_orders", "installation_order_id"),
    ("installation_completions", "installation_completion_id"),
    ("closeout_packages", "closeout_package_id"),
    ("acceptances", "acceptance_id"),
]


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check version chains, storage keys and peer references an authored state must keep."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("before and after must be plain state dictionaries")
    if mode == "advance":
        return

    rows_by: Dict[str, dict] = {}
    for name, id_field in _VERSIONED:
        rows = after.get(name) or {}
        if not isinstance(rows, dict):
            raise ValueError("{} must be a mapping of record_key to record".format(name))
        grouped: Dict[str, List[int]] = {}
        for key, row in rows.items():
            business_id = row.get(id_field)
            version = row.get("version")
            if not business_id or not isinstance(version, int):
                raise ValueError("{}[{}]: {} and an integer version are required".format(name, key, id_field))
            expected = _rkey(business_id, version)
            if key != expected:
                raise ValueError("{}[{}]: rows must be stored under '{}' for {} version {}; tried to store under '{}'".format(name, key, expected, business_id, version, key))
            if row.get("record_key") != expected:
                raise ValueError("{}[{}]: record_key must be '{}'".format(name, key, expected))
            want = None if version == 1 else version - 1
            if row.get("supersedes_version") != want:
                raise ValueError("{}[{}]: supersedes_version must be {!r} for version {} of {}; got {!r}".format(name, key, want, version, business_id, row.get("supersedes_version")))
            grouped.setdefault(business_id, []).append(version)
        for business_id, versions in grouped.items():
            if sorted(versions) != list(range(1, len(versions) + 1)):
                raise ValueError("{}: versions of {} must be contiguous starting at 1; got {}".format(name, business_id, sorted(versions)))
        rows_by[name] = rows

    for name, _id_field in _VERSIONED + [("condition_clearances", "clearance_id")]:
        before_rows = before.get(name) or {}
        after_rows = after.get(name) or {}
        for key, row in before_rows.items():
            if key not in after_rows:
                raise ValueError("{}[{}]: a committed record may not be deleted by authoring".format(name, key))
            if after_rows[key] != row:
                raise ValueError("{}[{}]: a committed record may not be rewritten by authoring".format(name, key))

    def has(collection: str, business_id, version) -> bool:
        if not business_id or not isinstance(version, int):
            return False
        return _rkey(business_id, version) in rows_by.get(collection, {})

    for key, order in rows_by["sign_orders"].items():
        if order.get("store_id") != SITE_ID or order.get("sign_package_id") != PACKAGE_ID:
            raise ValueError("sign_orders[{}]: store_id must be {} and sign_package_id must be {}".format(key, SITE_ID, PACKAGE_ID))

    for key, app in rows_by["permit_applications"].items():
        if not has("sign_orders", app.get("sign_order_id"), app.get("sign_order_version")):
            raise ValueError("permit_applications[{}]: sign_order {} version {} does not exist".format(key, app.get("sign_order_id"), app.get("sign_order_version")))
        if app.get("site_id") != SITE_ID or app.get("sign_package_id") != PACKAGE_ID:
            raise ValueError("permit_applications[{}]: site_id must be {} and sign_package_id must be {}".format(key, SITE_ID, PACKAGE_ID))
        order = rows_by["sign_orders"][_rkey(app.get("sign_order_id"), app.get("sign_order_version"))]
        if app.get("site_id") != order.get("store_id"):
            raise ValueError("permit_applications[{}]: site_id must equal the sign order store_id {} but was {}".format(key, order.get("store_id"), app.get("site_id")))

    for key, decision in rows_by["permit_decisions"].items():
        if not has("permit_applications", decision.get("permit_application_id"), decision.get("permit_application_version")):
            raise ValueError("permit_decisions[{}]: permit_application {} version {} does not exist".format(key, decision.get("permit_application_id"), decision.get("permit_application_version")))
        app = rows_by["permit_applications"][_rkey(decision.get("permit_application_id"), decision.get("permit_application_version"))]
        if decision.get("site_id") != app.get("site_id") or decision.get("sign_package_id") != app.get("sign_package_id"):
            raise ValueError("permit_decisions[{}]: site_id/sign_package_id must match application {} version {} ({} / {})".format(key, app.get("permit_application_id"), app.get("version"), app.get("site_id"), app.get("sign_package_id")))

    for key, work_order in rows_by["electrical_work_orders"].items():
        if not has("sign_orders", work_order.get("sign_order_id"), work_order.get("sign_order_version")):
            raise ValueError("electrical_work_orders[{}]: sign_order {} version {} does not exist".format(key, work_order.get("sign_order_id"), work_order.get("sign_order_version")))
        if not has("permit_decisions", work_order.get("permit_decision_id"), work_order.get("permit_decision_version")):
            raise ValueError("electrical_work_orders[{}]: permit_decision {} version {} does not exist".format(key, work_order.get("permit_decision_id"), work_order.get("permit_decision_version")))

    for key, completion in rows_by["electrical_completions"].items():
        if not has("electrical_work_orders", completion.get("electrical_work_order_id"), completion.get("electrical_work_order_version")):
            raise ValueError("electrical_completions[{}]: electrical_work_order {} version {} does not exist".format(key, completion.get("electrical_work_order_id"), completion.get("electrical_work_order_version")))
        if not has("permit_decisions", completion.get("permit_decision_id"), completion.get("permit_decision_version")):
            raise ValueError("electrical_completions[{}]: permit_decision {} version {} does not exist".format(key, completion.get("permit_decision_id"), completion.get("permit_decision_version")))

    for key, order in rows_by["installation_orders"].items():
        if not has("sign_orders", order.get("sign_order_id"), order.get("sign_order_version")):
            raise ValueError("installation_orders[{}]: sign_order {} version {} does not exist".format(key, order.get("sign_order_id"), order.get("sign_order_version")))
        if not has("permit_decisions", order.get("permit_decision_id"), order.get("permit_decision_version")):
            raise ValueError("installation_orders[{}]: permit_decision {} version {} does not exist".format(key, order.get("permit_decision_id"), order.get("permit_decision_version")))
        if not has("electrical_completions", order.get("electrical_completion_id"), order.get("electrical_completion_version")):
            raise ValueError("installation_orders[{}]: electrical_completion {} version {} does not exist".format(key, order.get("electrical_completion_id"), order.get("electrical_completion_version")))

    for key, completion in rows_by["installation_completions"].items():
        if not has("installation_orders", completion.get("installation_order_id"), completion.get("installation_order_version")):
            raise ValueError("installation_completions[{}]: installation_order {} version {} does not exist".format(key, completion.get("installation_order_id"), completion.get("installation_order_version")))
        if not has("permit_decisions", completion.get("permit_decision_id"), completion.get("permit_decision_version")):
            raise ValueError("installation_completions[{}]: permit_decision {} version {} does not exist".format(key, completion.get("permit_decision_id"), completion.get("permit_decision_version")))

    for key, package in rows_by["closeout_packages"].items():
        for collection, id_key, version_key in (
            ("sign_orders", "sign_order_id", "sign_order_version"),
            ("permit_decisions", "permit_decision_id", "permit_decision_version"),
            ("electrical_completions", "electrical_completion_id", "electrical_completion_version"),
            ("installation_completions", "installation_completion_id", "installation_completion_version"),
        ):
            if not has(collection, package.get(id_key), package.get(version_key)):
                raise ValueError("closeout_packages[{}]: {} {} version {} does not exist".format(key, id_key, package.get(id_key), package.get(version_key)))

    for key, acceptance in rows_by["acceptances"].items():
        if not has("closeout_packages", acceptance.get("closeout_package_id"), acceptance.get("closeout_package_version")):
            raise ValueError("acceptances[{}]: closeout_package {} version {} does not exist".format(key, acceptance.get("closeout_package_id"), acceptance.get("closeout_package_version")))
        if acceptance.get("site_id") != SITE_ID:
            raise ValueError("acceptances[{}]: site_id must be {}".format(key, SITE_ID))

    clearances = after.get("condition_clearances") or {}
    for key, clearance in clearances.items():
        if clearance.get("clearance_id") != key:
            raise ValueError("condition_clearances[{}]: clearance_id must equal the storage key '{}'".format(key, key))
        if not has("permit_decisions", clearance.get("permit_decision_id"), clearance.get("permit_decision_version")):
            raise ValueError("condition_clearances[{}]: permit_decision {} version {} does not exist".format(key, clearance.get("permit_decision_id"), clearance.get("permit_decision_version")))
        decision = rows_by["permit_decisions"][_rkey(clearance.get("permit_decision_id"), clearance.get("permit_decision_version"))]
        if clearance.get("condition") not in (decision.get("conditions") or []):
            raise ValueError("condition_clearances[{}]: condition {!r} is not on permit_decision {} version {}".format(key, clearance.get("condition"), clearance.get("permit_decision_id"), clearance.get("permit_decision_version")))
        if not clearance.get("evidence_ref"):
            raise ValueError("condition_clearances[{}]: evidence_ref must be non-empty".format(key))


# --------------------------------------------------------------------------- #
# Wire serializers
# --------------------------------------------------------------------------- #


def _wire_sign_order(record: SignOrder) -> dict:
    return {
        "sign_order_id": record.sign_order_id,
        "version": record.version,
        "status": record.status,
        "store_id": record.store_id,
        "sign_package_id": record.sign_package_id,
        "sign_type": record.sign_type,
        "width_mm": record.width_mm,
        "height_mm": record.height_mm,
        "depth_mm": record.depth_mm,
        "electrical_load_watts": record.electrical_load_watts,
        "mounting": record.mounting,
        "requested_install_date": record.requested_install_date,
        "design_file_ref": record.design_file_ref,
        "submitted_at": record.submitted_at,
        "supersedes_version": record.supersedes_version,
    }


def _wire_permit_application(record: PermitApplication) -> dict:
    return {
        "permit_application_id": record.permit_application_id,
        "version": record.version,
        "status": record.status,
        "sign_order_id": record.sign_order_id,
        "sign_order_version": record.sign_order_version,
        "site_id": record.site_id,
        "sign_package_id": record.sign_package_id,
        "sign_type": record.sign_type,
        "width_mm": record.width_mm,
        "height_mm": record.height_mm,
        "depth_mm": record.depth_mm,
        "electrical_load_watts": record.electrical_load_watts,
        "mounting": record.mounting,
        "zoning_district": record.zoning_district,
        "submitted_at": record.submitted_at,
        "supersedes_version": record.supersedes_version,
    }


def _wire_permit_decision(record: PermitDecision) -> dict:
    wire = {
        "permit_decision_id": record.permit_decision_id,
        "version": record.version,
        "status": record.status,
        "permit_application_id": record.permit_application_id,
        "permit_application_version": record.permit_application_version,
        "site_id": record.site_id,
        "sign_package_id": record.sign_package_id,
    }
    for key, value in (
        ("approved_width_mm", record.approved_width_mm),
        ("approved_height_mm", record.approved_height_mm),
        ("approved_electrical_load_watts", record.approved_electrical_load_watts),
    ):
        if value is not None:
            wire[key] = value
    wire["conditions"] = list(record.conditions)
    wire["denial_reason"] = record.denial_reason
    if record.valid_through is not None:
        wire["valid_through"] = record.valid_through
    wire["decided_at"] = record.decided_at
    wire["supersedes_version"] = record.supersedes_version
    return wire


def _wire_electrical_work_order(record: ElectricalWorkOrder) -> dict:
    return {
        "electrical_work_order_id": record.electrical_work_order_id,
        "version": record.version,
        "status": record.status,
        "sign_order_id": record.sign_order_id,
        "sign_order_version": record.sign_order_version,
        "permit_decision_id": record.permit_decision_id,
        "permit_decision_version": record.permit_decision_version,
        "site_id": record.site_id,
        "scope": record.scope,
        "electrical_load_watts": record.electrical_load_watts,
        "service_voltage": record.service_voltage,
        "requested_completion_date": record.requested_completion_date,
        "issued_at": record.issued_at,
        "supersedes_version": record.supersedes_version,
    }


def _wire_electrical_completion(record: ElectricalCompletion) -> dict:
    return {
        "electrical_completion_id": record.electrical_completion_id,
        "version": record.version,
        "status": record.status,
        "electrical_work_order_id": record.electrical_work_order_id,
        "electrical_work_order_version": record.electrical_work_order_version,
        "permit_decision_id": record.permit_decision_id,
        "permit_decision_version": record.permit_decision_version,
        "completed_at": record.completed_at,
        "circuit_count": record.circuit_count,
        "measured_load_watts": record.measured_load_watts,
        "inspection_status": record.inspection_status,
        "notes": record.notes,
        "supersedes_version": record.supersedes_version,
    }


def _wire_installation_order(record: InstallationOrder) -> dict:
    return {
        "installation_order_id": record.installation_order_id,
        "version": record.version,
        "status": record.status,
        "sign_order_id": record.sign_order_id,
        "sign_order_version": record.sign_order_version,
        "permit_decision_id": record.permit_decision_id,
        "permit_decision_version": record.permit_decision_version,
        "electrical_completion_id": record.electrical_completion_id,
        "electrical_completion_version": record.electrical_completion_version,
        "site_id": record.site_id,
        "scheduled_install_date": record.scheduled_install_date,
        "crew_size": record.crew_size,
        "lift_required": record.lift_required,
        "site_access_contact": record.site_access_contact,
        "issued_at": record.issued_at,
        "supersedes_version": record.supersedes_version,
    }


def _wire_installation_completion(record: InstallationCompletion) -> dict:
    return {
        "installation_completion_id": record.installation_completion_id,
        "version": record.version,
        "status": record.status,
        "installation_order_id": record.installation_order_id,
        "installation_order_version": record.installation_order_version,
        "permit_decision_id": record.permit_decision_id,
        "permit_decision_version": record.permit_decision_version,
        "completed_at": record.completed_at,
        "sign_condition": record.sign_condition,
        "photo_refs": list(record.photo_refs),
        "punch_list": list(record.punch_list),
        "supersedes_version": record.supersedes_version,
    }


def _wire_closeout_package(record: CloseoutPackage) -> dict:
    return {
        "closeout_package_id": record.closeout_package_id,
        "version": record.version,
        "status": record.status,
        "sign_order_id": record.sign_order_id,
        "sign_order_version": record.sign_order_version,
        "permit_decision_id": record.permit_decision_id,
        "permit_decision_version": record.permit_decision_version,
        "electrical_completion_id": record.electrical_completion_id,
        "electrical_completion_version": record.electrical_completion_version,
        "installation_completion_id": record.installation_completion_id,
        "installation_completion_version": record.installation_completion_version,
        "warranty_start": record.warranty_start,
        "warranty_months": record.warranty_months,
        "issued_at": record.issued_at,
        "supersedes_version": record.supersedes_version,
    }


def _wire_acceptance(record: Acceptance) -> dict:
    return {
        "acceptance_id": record.acceptance_id,
        "version": record.version,
        "status": record.status,
        "closeout_package_id": record.closeout_package_id,
        "closeout_package_version": record.closeout_package_version,
        "site_id": record.site_id,
        "accepted_at": record.accepted_at,
        "punch_list": [{"item": item.item, "due_date": item.due_date} for item in record.punch_list],
        "notes": record.notes,
        "supersedes_version": record.supersedes_version,
    }


def _wire_clearance(record: PermitConditionClearance) -> dict:
    return {
        "clearance_id": record.clearance_id,
        "permit_decision_id": record.permit_decision_id,
        "permit_decision_version": record.permit_decision_version,
        "condition": record.condition,
        "evidence_ref": record.evidence_ref,
        "cleared_at": record.cleared_at,
    }


_ENTITY_SPECS = {
    "SIGN_ORDER": ("sign_orders", "sign_order_id", _wire_sign_order),
    "PERMIT_APPLICATION": ("permit_applications", "permit_application_id", _wire_permit_application),
    "PERMIT_DECISION": ("permit_decisions", "permit_decision_id", _wire_permit_decision),
    "ELECTRICAL_WORK_ORDER": ("electrical_work_orders", "electrical_work_order_id", _wire_electrical_work_order),
    "ELECTRICAL_COMPLETION": ("electrical_completions", "electrical_completion_id", _wire_electrical_completion),
    "INSTALLATION_ORDER": ("installation_orders", "installation_order_id", _wire_installation_order),
    "INSTALLATION_COMPLETION": ("installation_completions", "installation_completion_id", _wire_installation_completion),
    "CLOSEOUT_PACKAGE": ("closeout_packages", "closeout_package_id", _wire_closeout_package),
    "ACCEPTANCE": ("acceptances", "acceptance_id", _wire_acceptance),
    "CONDITION_CLEARANCE": ("condition_clearances", "clearance_id", _wire_clearance),
}

_RECORD_TYPES = (
    "SIGN_ORDER",
    "PERMIT_APPLICATION",
    "PERMIT_DECISION",
    "ELECTRICAL_WORK_ORDER",
    "ELECTRICAL_COMPLETION",
    "INSTALLATION_ORDER",
    "INSTALLATION_COMPLETION",
    "CLOSEOUT_PACKAGE",
    "ACCEPTANCE",
    "CONDITION_CLEARANCE",
)


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class SummitSignWorks:
    """Summit Sign Works signage project manager for the 2026 Mill District build-out."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------- internals ---------------------------- #

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _all_versions(self, collection: str, id_field: str, business_id: str) -> Dict[int, BaseModel]:
        rows = getattr(self.config, collection)
        out: Dict[int, BaseModel] = {}
        for record in rows.values():
            if getattr(record, id_field) == business_id:
                out[record.version] = record
        return out

    def _current(self, collection: str, id_field: str, business_id: str):
        versions = self._all_versions(collection, id_field, business_id)
        if not versions:
            return None
        return versions[max(versions)]

    def _highest_by_id(self, collection: str, id_field: str) -> Dict[str, BaseModel]:
        best: Dict[str, BaseModel] = {}
        for record in getattr(self.config, collection).values():
            business_id = getattr(record, id_field)
            current = best.get(business_id)
            if current is None or record.version > current.version:
                best[business_id] = record
        return best

    def _current_for_order(self, collection: str, id_field: str, sign_order_id: str):
        best = None
        for record in getattr(self.config, collection).values():
            if record.sign_order_id != sign_order_id:
                continue
            if best is None or (record.version, getattr(record, id_field)) > (best.version, getattr(best, id_field)):
                best = record
        return best

    def _next_id(self, collection: str, id_field: str, prefix: str, width: int) -> str:
        used = set()
        for record in getattr(self.config, collection).values():
            business_id = getattr(record, id_field)
            if business_id.startswith(prefix):
                suffix = business_id[len(prefix):]
                if suffix.isdigit():
                    used.add(int(suffix))
        number = (max(used) + 1) if used else 1
        while number in used:
            number += 1
        return "{}{:0{width}d}".format(prefix, number, width=width)

    def _next_document(self, collection: str, id_field: str, prefix: str, sign_order_id: str):
        current = self._current_for_order(collection, id_field, sign_order_id)
        if current is None:
            return self._next_id(collection, id_field, prefix, 4), 1, None
        return getattr(current, id_field), current.version + 1, current.version

    def _check_version(self, collection: str, id_field: str, business_id: str, version: int, supersedes: Optional[int], label: str):
        rows = self._all_versions(collection, id_field, business_id)
        if not rows:
            if version != 1 or supersedes is not None:
                raise _Refused("INVALID_VERSION", "{} {}: a new business ID must start at version 1 with supersedes_version null".format(label, business_id), "version")
            return rows, None
        latest = max(rows)
        if version in rows:
            return rows, rows[version]
        if version != latest + 1 or supersedes != latest:
            raise _Refused("INVALID_VERSION", "{} {}: the next version must be {} naming supersedes_version {}".format(label, business_id, latest + 1, latest), "version")
        return rows, None

    def _current_application_for_order(self, sign_order_id: str):
        best = None
        for record in self.config.permit_applications.values():
            if record.sign_order_id != sign_order_id:
                continue
            if best is None or (record.version, record.permit_application_id) > (best.version, best.permit_application_id):
                best = record
        return best

    def _current_decision_for_application(self, application_id: str, application_version: int):
        best = None
        for record in self.config.permit_decisions.values():
            if record.permit_application_id != application_id or record.permit_application_version != application_version:
                continue
            if best is None or (record.version, record.permit_decision_id) > (best.version, best.permit_decision_id):
                best = record
        return best

    def _require_sign_order(self, sign_order_id: str) -> SignOrder:
        order = self._current("sign_orders", "sign_order_id", sign_order_id)
        if order is None:
            raise _Refused("SIGN_ORDER_NOT_FOUND", "No sign order {} has been imported".format(sign_order_id), "sign_order_id")
        if order.status != "SUBMITTED":
            raise _Refused("SIGN_ORDER_NOT_ACTIVE", "Sign order {} version {} has status {}; only a SUBMITTED order authorizes new exports".format(sign_order_id, order.version, order.status), "sign_order_id")
        return order

    def _require_approval(self, order: SignOrder):
        application = self._current_application_for_order(order.sign_order_id)
        if application is None:
            raise _Refused("PERMIT_NOT_APPROVED", "No permit application exists for sign order {}".format(order.sign_order_id), "sign_order_id")
        if application.sign_order_version != order.version:
            raise _Refused("APPLICATION_STALE", "Permit application {} version {} describes sign order version {}; the current version is {}".format(application.permit_application_id, application.version, application.sign_order_version, order.version), "sign_order_id")
        decision = self._current_decision_for_application(application.permit_application_id, application.version)
        if decision is None:
            raise _Refused("PERMIT_NOT_APPROVED", "Permit application {} version {} has no imported decision".format(application.permit_application_id, application.version), "permit_decision_id")
        if decision.status != "APPROVED":
            raise _Refused("PERMIT_NOT_APPROVED", "Current permit decision {} version {} has status {}".format(decision.permit_decision_id, decision.version, decision.status), "permit_decision_id")
        if decision.site_id != order.store_id or decision.sign_package_id != order.sign_package_id:
            raise _Refused("SCOPE_MISMATCH", "Permit decision {} does not match the current sign order site/package".format(decision.permit_decision_id), "permit_decision_id")
        today = self._today()
        if not _approval_in_effect(decision, today):
            raise _Refused("PERMIT_EXPIRED", "Permit decision {} version {} is not valid on {} in America/Los_Angeles".format(decision.permit_decision_id, decision.version, today.isoformat()), "permit_decision_id")
        return application, decision

    def _require_conditions_cleared(self, decision: PermitDecision) -> None:
        for condition in decision.conditions:
            found = False
            for clearance in self.config.condition_clearances.values():
                if (
                    clearance.permit_decision_id == decision.permit_decision_id
                    and clearance.permit_decision_version == decision.version
                    and clearance.condition == condition
                ):
                    found = True
                    break
            if not found:
                raise _Refused("CONDITION_NOT_CLEARED", "Condition '{}' has no local clearance for permit decision {} version {}".format(condition, decision.permit_decision_id, decision.version), "permit_decision_id")

    def _require_current_electrical_completion(self, order: SignOrder, decision: PermitDecision) -> ElectricalCompletion:
        work_order = self._current_for_order("electrical_work_orders", "electrical_work_order_id", order.sign_order_id)
        if work_order is None:
            raise _Refused("PREREQUISITE_MISSING", "No electrical work order exists for sign order {}".format(order.sign_order_id), "sign_order_id")
        if work_order.sign_order_version != order.version:
            raise _Refused("PREREQUISITE_MISSING", "Electrical work order {} version {} describes sign order version {}; a new work order is required for version {}".format(work_order.electrical_work_order_id, work_order.version, work_order.sign_order_version, order.version), "sign_order_id")
        candidates = []
        for record in self._highest_by_id("electrical_completions", "electrical_completion_id").values():
            if record.status != "COMPLETED":
                continue
            if record.electrical_work_order_id != work_order.electrical_work_order_id or record.electrical_work_order_version != work_order.version:
                continue
            if record.permit_decision_id != decision.permit_decision_id or record.permit_decision_version != decision.version:
                continue
            candidates.append(record)
        if not candidates:
            raise _Refused("PREREQUISITE_MISSING", "No current COMPLETED electrical completion names electrical work order {} version {} and permit decision {} version {}".format(work_order.electrical_work_order_id, work_order.version, decision.permit_decision_id, decision.version), "sign_order_id")
        if len(candidates) > 1:
            names = ", ".join(sorted(record.electrical_completion_id for record in candidates))
            raise _Refused("AMBIGUOUS_COMPLETION", "More than one electrical completion is current ({}); the producer must retire the superseded completion with status SUPERSEDED".format(names), "electrical_completion_id")
        return candidates[0]

    def _require_current_installation_completion(self, order: SignOrder, decision: PermitDecision) -> InstallationCompletion:
        candidates = []
        for record in self._highest_by_id("installation_completions", "installation_completion_id").values():
            if record.status != "COMPLETED":
                continue
            order_record = self.config.installation_orders.get(_rkey(record.installation_order_id, record.installation_order_version))
            if order_record is None:
                continue
            if order_record.sign_order_id != order.sign_order_id or order_record.sign_order_version != order.version:
                continue
            if record.permit_decision_id != decision.permit_decision_id or record.permit_decision_version != decision.version:
                continue
            candidates.append(record)
        if not candidates:
            raise _Refused("PREREQUISITE_MISSING", "No current COMPLETED installation completion exists for sign order {} version {} naming permit decision {} version {}".format(order.sign_order_id, order.version, decision.permit_decision_id, decision.version), "sign_order_id")
        if len(candidates) > 1:
            names = ", ".join(sorted(record.installation_completion_id for record in candidates))
            raise _Refused("AMBIGUOUS_COMPLETION", "More than one installation completion is current ({}); the producer must retire the superseded completion with status SUPERSEDED".format(names), "installation_completion_id")
        return candidates[0]

    # ------------------------------ tools ------------------------------ #

    @tool
    def import_sign_order(
        self,
        sign_order_id: str,
        version: int,
        status: str,
        store_id: str,
        sign_package_id: str,
        sign_type: str,
        width_mm: int,
        height_mm: int,
        depth_mm: int,
        electrical_load_watts: int,
        mounting: str,
        requested_install_date: str,
        design_file_ref: str,
        submitted_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import one versioned sign order sent by Cascade Retail Group.

        Stores the wire values unchanged, makes the highest version current, and keeps all
        earlier versions readable. site must be SITE-MD-14 and package PKG-MD14-STOREFRONT.

        Args:
            sign_order_id: Tenant sign order business ID, for example SO-2026-0017.
            version: Positive version; 1 with supersedes_version null for a new ID, else current+1.
            status: Uppercase order status such as SUBMITTED; only SUBMITTED authorizes exports.
            store_id: Site reference; must be SITE-MD-14.
            sign_package_id: Package reference; must be PKG-MD14-STOREFRONT.
            sign_type: Sign type code, for example ILLUMINATED_CHANNEL_LETTER.
            width_mm: Sign width in integer millimetres.
            height_mm: Sign height in integer millimetres.
            depth_mm: Sign depth in integer millimetres.
            electrical_load_watts: Sign electrical load in integer watts.
            mounting: Mounting type code, for example WALL.
            requested_install_date: Requested install date as YYYY-MM-DD.
            design_file_ref: Tenant design-file reference.
            submitted_at: ISO 8601 UTC submission timestamp, not after current_time.
            supersedes_version: Immediately prior version for the same ID, or null for version 1.

        Returns:
            {"record": the stored wire object, "is_current": true}; refusals return
            {"error": {"code", "message", "field"}} with codes DUPLICATE_IMPORT,
            VERSION_CONFLICT, INVALID_VERSION, OUT_OF_SCOPE or INVALID_TIMESTAMP.
        """
        try:
            order_id = _req_str(sign_order_id, "sign_order_id")
            order_version = _req_int(version, "version", 1)
            order_status = _req_status(status, "status")
            site = _req_str(store_id, "store_id")
            if site != SITE_ID:
                raise _Refused("OUT_OF_SCOPE", "store_id must be {} in this environment".format(SITE_ID), "store_id")
            package = _req_str(sign_package_id, "sign_package_id")
            if package != PACKAGE_ID:
                raise _Refused("OUT_OF_SCOPE", "sign_package_id must be {} in this environment".format(PACKAGE_ID), "sign_package_id")
            sign_type_value = _req_str(sign_type, "sign_type")
            width = _req_int(width_mm, "width_mm", 1)
            height = _req_int(height_mm, "height_mm", 1)
            depth = _req_int(depth_mm, "depth_mm", 1)
            load = _req_int(electrical_load_watts, "electrical_load_watts", 0)
            mounting_value = _req_str(mounting, "mounting")
            install_date = _req_date(requested_install_date, "requested_install_date").isoformat()
            design_ref = _req_str(design_file_ref, "design_file_ref")
            submitted = _req_ts(submitted_at, "submitted_at")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            if submitted > self._now():
                raise _Refused("INVALID_TIMESTAMP", "submitted_at must not be after current_time {}".format(self.config.current_time), "submitted_at")
            values = {
                "status": order_status,
                "store_id": site,
                "sign_package_id": package,
                "sign_type": sign_type_value,
                "width_mm": width,
                "height_mm": height,
                "depth_mm": depth,
                "electrical_load_watts": load,
                "mounting": mounting_value,
                "requested_install_date": install_date,
                "design_file_ref": design_ref,
                "submitted_at": submitted_at.strip() if isinstance(submitted_at, str) else submitted_at,
                "supersedes_version": supersedes,
            }
            rows, existing = self._check_version("sign_orders", "sign_order_id", order_id, order_version, supersedes, "Sign order")
            if existing is not None:
                if _matches(existing, values):
                    raise _Refused("DUPLICATE_IMPORT", "Sign order version {} already imported for {}".format(order_version, order_id), "version")
                raise _Refused("VERSION_CONFLICT", "Sign order {} version {} already imported with different values".format(order_id, order_version), "version")
            record = SignOrder(
                record_key=_rkey(order_id, order_version),
                sign_order_id=order_id,
                version=order_version,
                status=order_status,
                store_id=site,
                sign_package_id=package,
                sign_type=sign_type_value,
                width_mm=width,
                height_mm=height,
                depth_mm=depth,
                electrical_load_watts=load,
                mounting=mounting_value,
                requested_install_date=install_date,
                design_file_ref=design_ref,
                submitted_at=values["submitted_at"],
                supersedes_version=supersedes,
            )
            self.config.sign_orders[record.record_key] = record
            return {"record": _wire_sign_order(record), "is_current": True}
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def export_permit_application(self, sign_order_id: str, zoning_district: str) -> dict:
        """Send the next versioned City of Bend sign permit application for a current sign order.

        Copies the current sign order version's dimensions, load, mounting, site, package and
        sign type, allocates the next PA-2026-#### (or the next version of the existing
        application) and stamps submitted_at with current_time. Refuses while a decision on
        the same sign order version is still pending or still approved and unexpired.

        Args:
            sign_order_id: Current sign order ID whose current version is described to the City.
            zoning_district: Zoning district supplied for the site, stored verbatim, for example MU-DT.

        Returns:
            The submitted application wire object (permit_application_id, version, status
            SUBMITTED, sign_order_version, submitted_at) that import_permit_decision then names.
        """
        try:
            order_id = _req_str(sign_order_id, "sign_order_id")
            zone = _req_str(zoning_district, "zoning_district")
            order = self._current("sign_orders", "sign_order_id", order_id)
            if order is None:
                raise _Refused("SIGN_ORDER_NOT_FOUND", "No sign order {} has been imported".format(order_id), "sign_order_id")
            if order.status != "SUBMITTED":
                raise _Refused("SIGN_ORDER_NOT_ACTIVE", "Sign order {} version {} has status {}; only a SUBMITTED order can be described to the City".format(order_id, order.version, order.status), "sign_order_id")
            prior = self._current_application_for_order(order_id)
            if prior is None:
                application_id = self._next_id("permit_applications", "permit_application_id", "PA-2026-", 4)
                application_version = 1
                supersedes = None
            else:
                if prior.sign_order_version == order.version:
                    decision = self._current_decision_for_application(prior.permit_application_id, prior.version)
                    if decision is None:
                        raise _Refused("APPLICATION_PENDING", "Permit application {} version {} has no decision yet".format(prior.permit_application_id, prior.version), "sign_order_id")
                    if decision.status == "APPROVED" and _approval_in_effect(decision, self._today()):
                        raise _Refused("ALREADY_APPROVED", "Permit decision {} version {} still approves sign order version {}".format(decision.permit_decision_id, decision.version, order.version), "sign_order_id")
                application_id = prior.permit_application_id
                application_version = prior.version + 1
                supersedes = prior.version
            record = PermitApplication(
                record_key=_rkey(application_id, application_version),
                permit_application_id=application_id,
                version=application_version,
                status="SUBMITTED",
                sign_order_id=order.sign_order_id,
                sign_order_version=order.version,
                site_id=order.store_id,
                sign_package_id=order.sign_package_id,
                sign_type=order.sign_type,
                width_mm=order.width_mm,
                height_mm=order.height_mm,
                depth_mm=order.depth_mm,
                electrical_load_watts=order.electrical_load_watts,
                mounting=order.mounting,
                zoning_district=zone,
                submitted_at=_utc_z(self._now()),
                supersedes_version=supersedes,
            )
            self.config.permit_applications[record.record_key] = record
            return _wire_permit_application(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def import_permit_decision(
        self,
        permit_decision_id: str,
        version: int,
        status: Literal["APPROVED", "DENIED", "REVISION_REQUIRED", "EXPIRED"],
        permit_application_id: str,
        permit_application_version: int,
        site_id: str,
        sign_package_id: str,
        conditions: List[str],
        denial_reason: Optional[str],
        decided_at: str,
        supersedes_version: Optional[int],
        approved_width_mm: Optional[int] = None,
        approved_height_mm: Optional[int] = None,
        approved_electrical_load_watts: Optional[int] = None,
        valid_through: Optional[str] = None,
    ) -> dict:
        """Import the City of Bend's versioned decision on a named permit application version.

        Values are stored unchanged. An APPROVED decision requires approved dimensions, an
        approved load and valid_through, and must carry denial_reason null; DENIED requires a
        denial reason. Only a current APPROVED decision authorizes Summit's later exports.

        Args:
            permit_decision_id: City decision business ID, for example PD-2026-0042.
            version: Positive version; 1 with supersedes_version null for a new ID, else current+1.
            status: APPROVED, DENIED, REVISION_REQUIRED or EXPIRED.
            permit_application_id: Application ID decided; must already exist locally.
            permit_application_version: Exact application version decided; must already exist.
            site_id: Site reference; must match the application and be SITE-MD-14.
            sign_package_id: Package reference; must match the application.
            conditions: Condition strings; each needs a local clearance before installation or closeout.
            denial_reason: Denial reason; null means no denial, non-empty for DENIED.
            decided_at: ISO 8601 UTC decision timestamp, not after current_time nor before submission.
            supersedes_version: Immediately prior decision version, or null for version 1.
            approved_width_mm: Approved width in millimetres; required when APPROVED.
            approved_height_mm: Approved height in millimetres; required when APPROVED.
            approved_electrical_load_watts: Approved load in watts; required when APPROVED.
            valid_through: Inclusive final validity date YYYY-MM-DD; required when APPROVED.

        Returns:
            The stored decision wire object; refusals return {"error": {"code", "message",
            "field"}} with codes DUPLICATE_IMPORT, CONFLICTING_DECISION, INVALID_DECISION,
            VERSION_CONFLICT or SCOPE_MISMATCH and leave state unchanged.
        """
        try:
            decision_id = _req_str(permit_decision_id, "permit_decision_id")
            decision_version = _req_int(version, "version", 1)
            if status not in _DECISION_STATUSES:
                raise _Refused("INVALID_STATUS", "status must be one of {}".format(", ".join(_DECISION_STATUSES)), "status")
            application_id = _req_str(permit_application_id, "permit_application_id")
            application_version = _req_int(permit_application_version, "permit_application_version", 1)
            site = _req_str(site_id, "site_id")
            package = _req_str(sign_package_id, "sign_package_id")
            condition_values = _req_str_list(conditions, "conditions")
            denial = _opt_str(denial_reason, "denial_reason")
            width = _opt_int(approved_width_mm, "approved_width_mm", 1)
            height = _opt_int(approved_height_mm, "approved_height_mm", 1)
            load = _opt_int(approved_electrical_load_watts, "approved_electrical_load_watts", 1)
            through = _opt_date_str(valid_through, "valid_through")
            decided = _req_ts(decided_at, "decided_at")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            application = self.config.permit_applications.get(_rkey(application_id, application_version))
            if application is None:
                raise _Refused("APPLICATION_NOT_FOUND", "Permit application {} version {} does not exist locally".format(application_id, application_version), "permit_application_id")
            if site != application.site_id or package != application.sign_package_id:
                raise _Refused("SCOPE_MISMATCH", "Decision site/package must match application {} version {} ({} / {})".format(application_id, application_version, application.site_id, application.sign_package_id), "site_id")
            if decided > self._now():
                raise _Refused("INVALID_TIMESTAMP", "decided_at must not be after current_time {}".format(self.config.current_time), "decided_at")
            if decided < _parse_ts(application.submitted_at, "submitted_at"):
                raise _Refused("INVALID_TIMESTAMP", "decided_at must not precede the application submitted_at {}".format(application.submitted_at), "decided_at")
            if status == "APPROVED":
                if width is None or height is None or load is None or through is None:
                    raise _Refused("INVALID_DECISION", "APPROVED decisions require approved_width_mm, approved_height_mm, approved_electrical_load_watts and valid_through", "status")
                if denial is not None:
                    raise _Refused("INVALID_DECISION", "APPROVED decisions must carry denial_reason null", "denial_reason")
            if status == "DENIED" and not denial:
                raise _Refused("INVALID_DECISION", "DENIED decisions require a non-empty denial_reason", "denial_reason")
            values = {
                "status": status,
                "permit_application_id": application_id,
                "permit_application_version": application_version,
                "site_id": site,
                "sign_package_id": package,
                "approved_width_mm": width,
                "approved_height_mm": height,
                "approved_electrical_load_watts": load,
                "conditions": condition_values,
                "denial_reason": denial,
                "valid_through": through,
                "decided_at": decided_at.strip() if isinstance(decided_at, str) else decided_at,
                "supersedes_version": supersedes,
            }
            rows, existing = self._check_version("permit_decisions", "permit_decision_id", decision_id, decision_version, supersedes, "Permit decision")
            if existing is not None:
                if _matches(existing, values):
                    raise _Refused("DUPLICATE_IMPORT", "Permit decision version {} already imported for {}".format(decision_version, decision_id), "version")
                raise _Refused("VERSION_CONFLICT", "Permit decision {} version {} already imported with different values".format(decision_id, decision_version), "version")
            for other in self.config.permit_decisions.values():
                if other.permit_decision_id == decision_id:
                    continue
                if other.permit_application_id == application_id and other.permit_application_version == application_version:
                    raise _Refused("CONFLICTING_DECISION", "Permit application {} version {} is already decided by {}".format(application_id, application_version, other.permit_decision_id), "permit_application_id")
            record = PermitDecision(
                record_key=_rkey(decision_id, decision_version),
                permit_decision_id=decision_id,
                version=decision_version,
                status=status,
                permit_application_id=application_id,
                permit_application_version=application_version,
                site_id=site,
                sign_package_id=package,
                approved_width_mm=width,
                approved_height_mm=height,
                approved_electrical_load_watts=load,
                conditions=condition_values,
                denial_reason=denial,
                valid_through=through,
                decided_at=values["decided_at"],
                supersedes_version=supersedes,
            )
            self.config.permit_decisions[record.record_key] = record
            return _wire_permit_decision(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def export_electrical_work_order(self, sign_order_id: str, scope: str, service_voltage: int, requested_completion_date: str) -> dict:
        """Issue the next versioned electrical work order to VoltLine Electrical for a current sign order.

        Requires a current SUBMITTED sign order, a current permit application describing that
        order version and a current APPROVED decision on it that is still valid today in
        America/Los_Angeles. Allocates the next EW-2026-#### or the next version of the existing
        work order and stamps issued_at with current_time.

        Args:
            sign_order_id: Current sign order authorizing the electrical work.
            scope: Electrical scope code, for example PRIMARY_CONNECTION_AND_LOW_VOLTAGE.
            service_voltage: Service voltage in positive integer volts, for example 120.
            requested_completion_date: Requested completion date as YYYY-MM-DD, not before today locally.

        Returns:
            The issued work-order wire object (electrical_work_order_id, version, ISSUED,
            permit_decision_id/version, issued_at) that import_electrical_completion then names.
        """
        try:
            order_id = _req_str(sign_order_id, "sign_order_id")
            scope_value = _req_str(scope, "scope")
            voltage = _req_int(service_voltage, "service_voltage", 1)
            completion_date = _req_date(requested_completion_date, "requested_completion_date")
            if completion_date < self._today():
                raise _Refused("INVALID_DATE", "requested_completion_date must not precede today's date {} in America/Los_Angeles".format(self._today().isoformat()), "requested_completion_date")
            order = self._require_sign_order(order_id)
            _, decision = self._require_approval(order)
            work_order_id, work_order_version, supersedes = self._next_document("electrical_work_orders", "electrical_work_order_id", "EW-2026-", order.sign_order_id)
            record = ElectricalWorkOrder(
                record_key=_rkey(work_order_id, work_order_version),
                electrical_work_order_id=work_order_id,
                version=work_order_version,
                status="ISSUED",
                sign_order_id=order.sign_order_id,
                sign_order_version=order.version,
                permit_decision_id=decision.permit_decision_id,
                permit_decision_version=decision.version,
                site_id=order.store_id,
                scope=scope_value,
                electrical_load_watts=order.electrical_load_watts,
                service_voltage=voltage,
                requested_completion_date=completion_date.isoformat(),
                issued_at=_utc_z(self._now()),
                supersedes_version=supersedes,
            )
            self.config.electrical_work_orders[record.record_key] = record
            return _wire_electrical_work_order(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def import_electrical_completion(
        self,
        electrical_completion_id: str,
        version: int,
        status: str,
        electrical_work_order_id: str,
        electrical_work_order_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        completed_at: str,
        circuit_count: int,
        measured_load_watts: int,
        inspection_status: str,
        notes: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import VoltLine Electrical's versioned electrical completion exactly as received.

        The named work order and permit decision must already exist, and completed_at must be
        at or after both their events and not after current_time. A correction keeps the same
        completion ID and completed_at; a changed completed_at requires a new completion ID.

        Args:
            electrical_completion_id: Completion business ID, for example EC-2026-0009.
            version: Positive version; 1 with supersedes_version null for a new ID, else current+1.
            status: Completion status; only COMPLETED gates downstream exports.
            electrical_work_order_id: Work order completed; must exist locally.
            electrical_work_order_version: Exact work-order version completed; must exist.
            permit_decision_id: Permit decision named by the completion; must exist locally.
            permit_decision_version: Exact permit decision version named; must exist.
            completed_at: ISO 8601 UTC completion timestamp; must equal the prior version's event time.
            circuit_count: Number of circuits installed, positive.
            measured_load_watts: Measured load in integer watts; peer evidence, not required to match approval.
            inspection_status: VoltLine's inspection assertion, for example PASSED.
            notes: VoltLine's notes, preserved verbatim.
            supersedes_version: Immediately prior completion version, or null for version 1.

        Returns:
            The stored completion wire object; refusals return {"error": {"code", "message",
            "field"}} with codes DUPLICATE_IMPORT, VERSION_CONFLICT, WRONG_EVENT_TIME_NEW_ID_REQUIRED
            or WORK_ORDER_NOT_FOUND and leave state unchanged.
        """
        try:
            completion_id = _req_str(electrical_completion_id, "electrical_completion_id")
            completion_version = _req_int(version, "version", 1)
            completion_status = _req_status(status, "status")
            work_order_id = _req_str(electrical_work_order_id, "electrical_work_order_id")
            work_order_version = _req_int(electrical_work_order_version, "electrical_work_order_version", 1)
            decision_id = _req_str(permit_decision_id, "permit_decision_id")
            decision_version = _req_int(permit_decision_version, "permit_decision_version", 1)
            completed = _req_ts(completed_at, "completed_at")
            circuits = _req_int(circuit_count, "circuit_count", 1)
            measured = _req_int(measured_load_watts, "measured_load_watts", 0)
            inspection = _req_str(inspection_status, "inspection_status")
            note_text = _str_field(notes, "notes")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            work_order = self.config.electrical_work_orders.get(_rkey(work_order_id, work_order_version))
            if work_order is None:
                raise _Refused("WORK_ORDER_NOT_FOUND", "Electrical work order {} version {} does not exist locally".format(work_order_id, work_order_version), "electrical_work_order_id")
            decision = self.config.permit_decisions.get(_rkey(decision_id, decision_version))
            if decision is None:
                raise _Refused("DECISION_NOT_FOUND", "Permit decision {} version {} does not exist locally".format(decision_id, decision_version), "permit_decision_id")
            if completed > self._now():
                raise _Refused("INVALID_TIMESTAMP", "completed_at must not be after current_time {}".format(self.config.current_time), "completed_at")
            if completed < _parse_ts(work_order.issued_at, "issued_at"):
                raise _Refused("INVALID_TIMESTAMP", "completed_at must not precede the work order issued_at {}".format(work_order.issued_at), "completed_at")
            if completed < _parse_ts(decision.decided_at, "decided_at"):
                raise _Refused("INVALID_TIMESTAMP", "completed_at must not precede the decision decided_at {}".format(decision.decided_at), "completed_at")
            values = {
                "status": completion_status,
                "electrical_work_order_id": work_order_id,
                "electrical_work_order_version": work_order_version,
                "permit_decision_id": decision_id,
                "permit_decision_version": decision_version,
                "completed_at": completed_at.strip() if isinstance(completed_at, str) else completed_at,
                "circuit_count": circuits,
                "measured_load_watts": measured,
                "inspection_status": inspection,
                "notes": note_text,
                "supersedes_version": supersedes,
            }
            rows, existing = self._check_version("electrical_completions", "electrical_completion_id", completion_id, completion_version, supersedes, "Electrical completion")
            if existing is not None:
                if _matches(existing, values):
                    raise _Refused("DUPLICATE_IMPORT", "Electrical completion version {} already imported for {}".format(completion_version, completion_id), "version")
                raise _Refused("VERSION_CONFLICT", "Electrical completion {} version {} already imported with different values".format(completion_id, completion_version), "version")
            if rows:
                prior = rows[max(rows)]
                if _parse_ts(prior.completed_at, "completed_at") != completed:
                    raise _Refused("WRONG_EVENT_TIME_NEW_ID_REQUIRED", "Electrical completion {} version {} recorded completed_at {}; a changed event time requires a new completion ID with the old one retired as SUPERSEDED".format(completion_id, prior.version, prior.completed_at), "completed_at")
            record = ElectricalCompletion(
                record_key=_rkey(completion_id, completion_version),
                electrical_completion_id=completion_id,
                version=completion_version,
                status=completion_status,
                electrical_work_order_id=work_order_id,
                electrical_work_order_version=work_order_version,
                permit_decision_id=decision_id,
                permit_decision_version=decision_version,
                completed_at=values["completed_at"],
                circuit_count=circuits,
                measured_load_watts=measured,
                inspection_status=inspection,
                notes=note_text,
                supersedes_version=supersedes,
            )
            self.config.electrical_completions[record.record_key] = record
            return _wire_electrical_completion(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def export_installation_order(
        self,
        sign_order_id: str,
        scheduled_install_date: str,
        crew_size: int,
        lift_required: bool,
        site_access_contact: str,
    ) -> dict:
        """Issue the next versioned installation order to Apex Sign Install for a current sign order.

        Requires a current SUBMITTED sign order, a current APPROVED and unexpired decision on
        the application describing that order version, one current COMPLETED electrical
        completion naming that decision and the current work order, and a stored local
        clearance for every condition on that decision.

        Args:
            sign_order_id: Current sign order authorizing installation.
            scheduled_install_date: Scheduled install date as YYYY-MM-DD, not before today locally.
            crew_size: Requested crew size, positive integer.
            lift_required: Whether a lift is required on site.
            site_access_contact: On-site access contact for the crew; non-empty.

        Returns:
            The issued order wire object (installation_order_id, version, ISSUED, permit and
            electrical completion references, issued_at) that import_installation_completion names.
        """
        try:
            order_id = _req_str(sign_order_id, "sign_order_id")
            install_date = _req_date(scheduled_install_date, "scheduled_install_date")
            if install_date < self._today():
                raise _Refused("INVALID_DATE", "scheduled_install_date must not precede today's date {} in America/Los_Angeles".format(self._today().isoformat()), "scheduled_install_date")
            crew = _req_int(crew_size, "crew_size", 1)
            lift = _req_bool(lift_required, "lift_required")
            contact = _req_str(site_access_contact, "site_access_contact")
            order = self._require_sign_order(order_id)
            _, decision = self._require_approval(order)
            self._require_conditions_cleared(decision)
            completion = self._require_current_electrical_completion(order, decision)
            install_order_id, install_order_version, supersedes = self._next_document("installation_orders", "installation_order_id", "IO-2026-", order.sign_order_id)
            record = InstallationOrder(
                record_key=_rkey(install_order_id, install_order_version),
                installation_order_id=install_order_id,
                version=install_order_version,
                status="ISSUED",
                sign_order_id=order.sign_order_id,
                sign_order_version=order.version,
                permit_decision_id=decision.permit_decision_id,
                permit_decision_version=decision.version,
                electrical_completion_id=completion.electrical_completion_id,
                electrical_completion_version=completion.version,
                site_id=order.store_id,
                scheduled_install_date=install_date.isoformat(),
                crew_size=crew,
                lift_required=lift,
                site_access_contact=contact,
                issued_at=_utc_z(self._now()),
                supersedes_version=supersedes,
            )
            self.config.installation_orders[record.record_key] = record
            return _wire_installation_order(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def import_installation_completion(
        self,
        installation_completion_id: str,
        version: int,
        status: str,
        installation_order_id: str,
        installation_order_version: int,
        permit_decision_id: str,
        permit_decision_version: int,
        completed_at: str,
        sign_condition: str,
        photo_refs: List[str],
        punch_list: List[str],
        supersedes_version: Optional[int],
    ) -> dict:
        """Import Apex Sign Install's versioned physical installation completion as received.

        This is the physical installation event, not a City inspection. The named installation
        order and permit decision must exist, and completed_at must be at or after both their
        events and not after current_time. An empty punch_list means no defects.

        Args:
            installation_completion_id: Completion business ID, for example IC-2026-0017.
            version: Positive version; 1 with supersedes_version null for a new ID, else current+1.
            status: Completion status; only COMPLETED gates closeout.
            installation_order_id: Installation order completed; must exist locally.
            installation_order_version: Exact installation-order version completed; must exist.
            permit_decision_id: Permit decision named by the completion; must exist locally.
            permit_decision_version: Exact permit decision version named; must exist.
            completed_at: ISO 8601 UTC installation timestamp; must equal the prior version's event time.
            sign_condition: Installed condition code, for example INSTALLED_NO_DEFECTS.
            photo_refs: Photo-reference strings, preserved in order.
            punch_list: Defect codes or descriptions; empty means no defects.
            supersedes_version: Immediately prior completion version, or null for version 1.

        Returns:
            The stored completion wire object; refusals return {"error": {"code", "message",
            "field"}} with codes DUPLICATE_IMPORT, VERSION_CONFLICT, WRONG_EVENT_TIME_NEW_ID_REQUIRED
            or ORDER_NOT_FOUND and leave state unchanged.
        """
        try:
            completion_id = _req_str(installation_completion_id, "installation_completion_id")
            completion_version = _req_int(version, "version", 1)
            completion_status = _req_status(status, "status")
            order_id = _req_str(installation_order_id, "installation_order_id")
            order_version = _req_int(installation_order_version, "installation_order_version", 1)
            decision_id = _req_str(permit_decision_id, "permit_decision_id")
            decision_version = _req_int(permit_decision_version, "permit_decision_version", 1)
            completed = _req_ts(completed_at, "completed_at")
            condition = _req_str(sign_condition, "sign_condition")
            photos = _req_str_list(photo_refs, "photo_refs") if photo_refs else []
            if not isinstance(photo_refs, list):
                raise _Refused("INVALID_ARGUMENT", "photo_refs must be an array of strings", "photo_refs")
            punch: List[str] = []
            if not isinstance(punch_list, list):
                raise _Refused("INVALID_ARGUMENT", "punch_list must be an array of strings", "punch_list")
            for item in punch_list:
                if not isinstance(item, str) or not item.strip():
                    raise _Refused("INVALID_ARGUMENT", "punch_list must contain non-empty strings", "punch_list")
                punch.append(item)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            install_order = self.config.installation_orders.get(_rkey(order_id, order_version))
            if install_order is None:
                raise _Refused("ORDER_NOT_FOUND", "Installation order {} version {} does not exist locally".format(order_id, order_version), "installation_order_id")
            decision = self.config.permit_decisions.get(_rkey(decision_id, decision_version))
            if decision is None:
                raise _Refused("DECISION_NOT_FOUND", "Permit decision {} version {} does not exist locally".format(decision_id, decision_version), "permit_decision_id")
            if completed > self._now():
                raise _Refused("INVALID_TIMESTAMP", "completed_at must not be after current_time {}".format(self.config.current_time), "completed_at")
            if completed < _parse_ts(install_order.issued_at, "issued_at"):
                raise _Refused("INVALID_TIMESTAMP", "completed_at must not precede the installation order issued_at {}".format(install_order.issued_at), "completed_at")
            if completed < _parse_ts(decision.decided_at, "decided_at"):
                raise _Refused("INVALID_TIMESTAMP", "completed_at must not precede the decision decided_at {}".format(decision.decided_at), "completed_at")
            values = {
                "status": completion_status,
                "installation_order_id": order_id,
                "installation_order_version": order_version,
                "permit_decision_id": decision_id,
                "permit_decision_version": decision_version,
                "completed_at": completed_at.strip() if isinstance(completed_at, str) else completed_at,
                "sign_condition": condition,
                "photo_refs": photos,
                "punch_list": punch,
                "supersedes_version": supersedes,
            }
            rows, existing = self._check_version("installation_completions", "installation_completion_id", completion_id, completion_version, supersedes, "Installation completion")
            if existing is not None:
                if _matches(existing, values):
                    raise _Refused("DUPLICATE_IMPORT", "Installation completion version {} already imported for {}".format(completion_version, completion_id), "version")
                raise _Refused("VERSION_CONFLICT", "Installation completion {} version {} already imported with different values".format(completion_id, completion_version), "version")
            if rows:
                prior = rows[max(rows)]
                if _parse_ts(prior.completed_at, "completed_at") != completed:
                    raise _Refused("WRONG_EVENT_TIME_NEW_ID_REQUIRED", "Installation completion {} version {} recorded completed_at {}; a changed event time or subject requires a new completion ID with the old one retired as SUPERSEDED".format(completion_id, prior.version, prior.completed_at), "completed_at")
            record = InstallationCompletion(
                record_key=_rkey(completion_id, completion_version),
                installation_completion_id=completion_id,
                version=completion_version,
                status=completion_status,
                installation_order_id=order_id,
                installation_order_version=order_version,
                permit_decision_id=decision_id,
                permit_decision_version=decision_version,
                completed_at=values["completed_at"],
                sign_condition=condition,
                photo_refs=photos,
                punch_list=punch,
                supersedes_version=supersedes,
            )
            self.config.installation_completions[record.record_key] = record
            return _wire_installation_completion(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def export_closeout_package(self, sign_order_id: str, warranty_start: str, warranty_months: int) -> dict:
        """Issue the next versioned closeout package for a current sign order to the tenant.

        Requires a current SUBMITTED sign order, a current APPROVED and unexpired decision on
        the application describing that order version, all its conditions locally cleared, one
        current COMPLETED electrical completion and one current COMPLETED installation
        completion naming that decision. The package references those exact versions.

        Args:
            sign_order_id: Current sign order being closed out.
            warranty_start: Warranty start date as YYYY-MM-DD, not before the installation completion's local date.
            warranty_months: Warranty duration in whole months, positive integer.

        Returns:
            The issued package wire object (closeout_package_id, version, ISSUED, exact decision
            and completion references, issued_at) that import_acceptance then names.
        """
        try:
            order_id = _req_str(sign_order_id, "sign_order_id")
            start = _req_date(warranty_start, "warranty_start")
            months = _req_int(warranty_months, "warranty_months", 1)
            order = self._require_sign_order(order_id)
            _, decision = self._require_approval(order)
            self._require_conditions_cleared(decision)
            electrical = self._require_current_electrical_completion(order, decision)
            installation = self._require_current_installation_completion(order, decision)
            installed_local = _local_date(_parse_ts(installation.completed_at, "completed_at"))
            if start < installed_local:
                raise _Refused("INVALID_DATE", "warranty_start must not precede the installation completion's local date {}".format(installed_local.isoformat()), "warranty_start")
            package_id, package_version, supersedes = self._next_document("closeout_packages", "closeout_package_id", "CP-2026-", order.sign_order_id)
            record = CloseoutPackage(
                record_key=_rkey(package_id, package_version),
                closeout_package_id=package_id,
                version=package_version,
                status="ISSUED",
                sign_order_id=order.sign_order_id,
                sign_order_version=order.version,
                permit_decision_id=decision.permit_decision_id,
                permit_decision_version=decision.version,
                electrical_completion_id=electrical.electrical_completion_id,
                electrical_completion_version=electrical.version,
                installation_completion_id=installation.installation_completion_id,
                installation_completion_version=installation.version,
                warranty_start=start.isoformat(),
                warranty_months=months,
                issued_at=_utc_z(self._now()),
                supersedes_version=supersedes,
            )
            self.config.closeout_packages[record.record_key] = record
            return _wire_closeout_package(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def import_acceptance(
        self,
        acceptance_id: str,
        version: int,
        status: str,
        closeout_package_id: str,
        closeout_package_version: int,
        site_id: str,
        accepted_at: str,
        punch_list: List[dict],
        notes: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Import Cascade Retail Group's versioned local acceptance of a named closeout package.

        The acceptance is a local record only: it is not payment and does not authorize work.
        The closeout version must exist, accepted_at must be at or after its issued_at and not
        after current_time, and punch-list dates are retained even when they precede acceptance.

        Args:
            acceptance_id: Acceptance business ID, for example AR-2026-0017.
            version: Positive version; 1 with supersedes_version null for a new ID, else current+1.
            status: Uppercase acceptance status, for example ACCEPTED_WITH_PUNCH_LIST.
            closeout_package_id: Closeout package accepted; must exist locally.
            closeout_package_version: Exact closeout version accepted; must exist.
            site_id: Site reference; must be SITE-MD-14.
            accepted_at: ISO 8601 UTC acceptance timestamp, not before closeout issuance.
            punch_list: Objects with string item and YYYY-MM-DD due_date keys; may be empty.
            notes: Tenant notes, preserved verbatim.
            supersedes_version: Immediately prior acceptance version, or null for version 1.

        Returns:
            The stored acceptance wire object; refusals return {"error": {"code", "message",
            "field"}} with codes DUPLICATE_IMPORT, CONFLICTING_ACCEPTANCE, VERSION_CONFLICT,
            CLOSEOUT_NOT_FOUND or OUT_OF_SCOPE and leave state unchanged.
        """
        try:
            acceptance_key = _req_str(acceptance_id, "acceptance_id")
            acceptance_version = _req_int(version, "version", 1)
            acceptance_status = _req_status(status, "status")
            package_id = _req_str(closeout_package_id, "closeout_package_id")
            package_version = _req_int(closeout_package_version, "closeout_package_version", 1)
            site = _req_str(site_id, "site_id")
            if site != SITE_ID:
                raise _Refused("OUT_OF_SCOPE", "site_id must be {} in this environment".format(SITE_ID), "site_id")
            accepted = _req_ts(accepted_at, "accepted_at")
            note_text = _str_field(notes, "notes")
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            if not isinstance(punch_list, list):
                raise _Refused("INVALID_ARGUMENT", "punch_list must be an array of objects with item and due_date", "punch_list")
            items: List[PunchItem] = []
            for entry in punch_list:
                if not isinstance(entry, dict):
                    raise _Refused("INVALID_ARGUMENT", "punch_list entries must be objects with item and due_date", "punch_list")
                item_text = entry.get("item")
                due_text = entry.get("due_date")
                if not isinstance(item_text, str) or not item_text.strip():
                    raise _Refused("INVALID_ARGUMENT", "punch_list item must be a non-empty string", "punch_list")
                _req_date(due_text, "due_date")
                items.append(PunchItem(item=item_text, due_date=due_text.strip()))
            package = self.config.closeout_packages.get(_rkey(package_id, package_version))
            if package is None:
                raise _Refused("CLOSEOUT_NOT_FOUND", "Closeout package {} version {} does not exist locally".format(package_id, package_version), "closeout_package_id")
            if accepted > self._now():
                raise _Refused("INVALID_TIMESTAMP", "accepted_at must not be after current_time {}".format(self.config.current_time), "accepted_at")
            if accepted < _parse_ts(package.issued_at, "issued_at"):
                raise _Refused("INVALID_TIMESTAMP", "accepted_at must not precede the closeout issued_at {}".format(package.issued_at), "accepted_at")
            values = {
                "status": acceptance_status,
                "closeout_package_id": package_id,
                "closeout_package_version": package_version,
                "site_id": site,
                "accepted_at": accepted_at.strip() if isinstance(accepted_at, str) else accepted_at,
                "punch_list": [{"item": item.item, "due_date": item.due_date} for item in items],
                "notes": note_text,
                "supersedes_version": supersedes,
            }
            rows, existing = self._check_version("acceptances", "acceptance_id", acceptance_key, acceptance_version, supersedes, "Acceptance")
            if existing is not None:
                stored = _wire_acceptance(existing)
                if all(stored.get(key) == expected for key, expected in values.items()):
                    raise _Refused("DUPLICATE_IMPORT", "Acceptance version {} already imported for {}".format(acceptance_version, acceptance_key), "version")
                raise _Refused("VERSION_CONFLICT", "Acceptance {} version {} already imported with different values".format(acceptance_key, acceptance_version), "version")
            for other in self.config.acceptances.values():
                if other.acceptance_id == acceptance_key:
                    continue
                if other.closeout_package_id == package_id and other.closeout_package_version == package_version:
                    raise _Refused("CONFLICTING_ACCEPTANCE", "Closeout package {} version {} is already accepted by {}".format(package_id, package_version, other.acceptance_id), "closeout_package_id")
            record = Acceptance(
                record_key=_rkey(acceptance_key, acceptance_version),
                acceptance_id=acceptance_key,
                version=acceptance_version,
                status=acceptance_status,
                closeout_package_id=package_id,
                closeout_package_version=package_version,
                site_id=site,
                accepted_at=values["accepted_at"],
                punch_list=items,
                notes=note_text,
                supersedes_version=supersedes,
            )
            self.config.acceptances[record.record_key] = record
            return _wire_acceptance(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def record_permit_condition_clearance(
        self,
        permit_decision_id: str,
        permit_decision_version: int,
        condition: str,
        evidence_ref: str,
    ) -> dict:
        """Record or correct local evidence that one condition on a permit decision version is satisfied.

        Creates a new PCC-2026-#### clearance stamped with current_time, or updates the existing
        clearance for the same decision ID, decision version and condition. Clearances are local
        controls only; the City's decision wire is never modified, and a clearance for one
        decision version never clears another.

        Args:
            permit_decision_id: Approved permit decision whose condition is being cleared.
            permit_decision_version: Exact permit decision version whose condition is being cleared.
            condition: Condition string that must appear in that version's conditions array.
            evidence_ref: Local reference to the evidence satisfying the condition; non-empty.

        Returns:
            The clearance object with clearance_id, permit_decision_id/version, condition,
            evidence_ref and cleared_at; export_installation_order and export_closeout_package
            consume it.
        """
        try:
            decision_id = _req_str(permit_decision_id, "permit_decision_id")
            decision_version = _req_int(permit_decision_version, "permit_decision_version", 1)
            condition_text = _req_str(condition, "condition")
            evidence = _req_str(evidence_ref, "evidence_ref")
            decision = self.config.permit_decisions.get(_rkey(decision_id, decision_version))
            if decision is None:
                raise _Refused("DECISION_NOT_FOUND", "Permit decision {} version {} does not exist locally".format(decision_id, decision_version), "permit_decision_id")
            if decision.status != "APPROVED":
                raise _Refused("CONDITION_NOT_FOUND", "Permit decision {} version {} has status {}; only an APPROVED decision carries clearable conditions".format(decision_id, decision_version, decision.status), "permit_decision_id")
            if condition_text not in decision.conditions:
                raise _Refused("CONDITION_NOT_FOUND", "Condition '{}' is not on permit decision {} version {}; accepted conditions are {}".format(condition_text, decision_id, decision_version, list(decision.conditions)), "condition")
            cleared_at = _utc_z(self._now())
            for clearance in self.config.condition_clearances.values():
                if (
                    clearance.permit_decision_id == decision_id
                    and clearance.permit_decision_version == decision_version
                    and clearance.condition == condition_text
                ):
                    clearance.evidence_ref = evidence
                    clearance.cleared_at = cleared_at
                    return _wire_clearance(clearance)
            clearance_id = self._next_id("condition_clearances", "clearance_id", "PCC-2026-", 4)
            record = PermitConditionClearance(
                record_key=clearance_id,
                clearance_id=clearance_id,
                permit_decision_id=decision_id,
                permit_decision_version=decision_version,
                condition=condition_text,
                evidence_ref=evidence,
                cleared_at=cleared_at,
            )
            self.config.condition_clearances[record.clearance_id] = record
            return _wire_clearance(record)
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def list_records(
        self,
        record_type: Literal[
            "SIGN_ORDER",
            "PERMIT_APPLICATION",
            "PERMIT_DECISION",
            "ELECTRICAL_WORK_ORDER",
            "ELECTRICAL_COMPLETION",
            "INSTALLATION_ORDER",
            "INSTALLATION_COMPLETION",
            "CLOSEOUT_PACKAGE",
            "ACCEPTANCE",
            "CONDITION_CLEARANCE",
        ],
        current_only: bool = False,
    ) -> dict:
        """List stored records of one type, every version included, for discovery and readback.

        Records are sorted by business ID then version ascending and each carries every wire
        field plus is_current, which is true only for the highest version of that business ID.
        This is a pure read and never changes state.

        Args:
            record_type: One of SIGN_ORDER, PERMIT_APPLICATION, PERMIT_DECISION, ELECTRICAL_WORK_ORDER,
                ELECTRICAL_COMPLETION, INSTALLATION_ORDER, INSTALLATION_COMPLETION, CLOSEOUT_PACKAGE,
                ACCEPTANCE, CONDITION_CLEARANCE.
            current_only: When true return only current records; default false returns every version.

        Returns:
            {"records": [...]} with each record's wire fields and is_current; the business IDs and
            versions feed get_record and the export tools. Unknown record_type returns
            {"error": {"code": "INVALID_RECORD_TYPE", ...}}.
        """
        try:
            if record_type not in _ENTITY_SPECS:
                raise _Refused("INVALID_RECORD_TYPE", "Unsupported record_type; expected one of {}".format(", ".join(_RECORD_TYPES)), "record_type")
            if current_only is None:
                current_only = False
            if not isinstance(current_only, bool):
                raise _Refused("INVALID_ARGUMENT", "current_only must be a boolean", "current_only")
            collection, id_field, wire = _ENTITY_SPECS[record_type]
            rows = getattr(self.config, collection)
            if record_type == "CONDITION_CLEARANCE":
                records = []
                for clearance in sorted(rows.values(), key=lambda record: record.clearance_id):
                    entry = wire(clearance)
                    entry["is_current"] = True
                    records.append(entry)
                return {"records": records}
            highest: Dict[str, int] = {}
            for record in rows.values():
                business_id = getattr(record, id_field)
                if business_id not in highest or record.version > highest[business_id]:
                    highest[business_id] = record.version
            records = []
            for record in sorted(rows.values(), key=lambda item: (getattr(item, id_field), item.version)):
                is_current = record.version == highest[getattr(record, id_field)]
                if current_only and not is_current:
                    continue
                entry = wire(record)
                entry["is_current"] = is_current
                records.append(entry)
            return {"records": records}
        except _Refused as refusal:
            return refusal.payload()

    @tool
    def get_record(
        self,
        record_type: Literal[
            "SIGN_ORDER",
            "PERMIT_APPLICATION",
            "PERMIT_DECISION",
            "ELECTRICAL_WORK_ORDER",
            "ELECTRICAL_COMPLETION",
            "INSTALLATION_ORDER",
            "INSTALLATION_COMPLETION",
            "CLOSEOUT_PACKAGE",
            "ACCEPTANCE",
            "CONDITION_CLEARANCE",
        ],
        business_id: str,
        version: Optional[int] = None,
    ) -> dict:
        """Read one stored record by business ID and optional version, with every wire field.

        Omitting version returns the highest version for the business ID; supplying a version
        returns exactly that version so corrected and superseded records stay readable. This is
        a pure read and never changes state.

        Args:
            record_type: One of SIGN_ORDER, PERMIT_APPLICATION, PERMIT_DECISION, ELECTRICAL_WORK_ORDER,
                ELECTRICAL_COMPLETION, INSTALLATION_ORDER, INSTALLATION_COMPLETION, CLOSEOUT_PACKAGE,
                ACCEPTANCE, CONDITION_CLEARANCE.
            business_id: The wire business ID to retrieve; for CONDITION_CLEARANCE the clearance_id.
            version: Exact version to retrieve; omit to retrieve the highest version.

        Returns:
            The flat record object with every wire field plus is_current. Unknown type, unknown
            business ID or unknown version returns {"error": {"code": "NOT_FOUND", ...}}.
        """
        try:
            if record_type not in _ENTITY_SPECS:
                raise _Refused("INVALID_RECORD_TYPE", "Unsupported record_type; expected one of {}".format(", ".join(_RECORD_TYPES)), "record_type")
            key = _req_str(business_id, "business_id")
            wanted = _opt_int(version, "version", 1)
            collection, id_field, wire = _ENTITY_SPECS[record_type]
            if record_type == "CONDITION_CLEARANCE":
                record = getattr(self.config, collection).get(key)
                if record is None:
                    raise _Refused("NOT_FOUND", "No {} with id {} exists".format(record_type, key), "business_id")
                entry = wire(record)
                entry["is_current"] = True
                return entry
            rows = self._all_versions(collection, id_field, key)
            if not rows:
                raise _Refused("NOT_FOUND", "No {} with business id {} exists".format(record_type, key), "business_id")
            chosen = max(rows) if wanted is None else wanted
            record = rows.get(chosen)
            if record is None:
                raise _Refused("NOT_FOUND", "{} {} has no version {}; stored versions are {}".format(record_type, key, chosen, sorted(rows)), "version")
            entry = wire(record)
            entry["is_current"] = chosen == max(rows)
            return entry
        except _Refused as refusal:
            return refusal.payload()


TOOL_CLASS = SummitSignWorks
